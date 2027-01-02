"""Facciata HTTP: API OpenAI (chat completions) e Anthropic (messages)."""
import argparse
import hmac
import json
import logging
import os
import shutil
import signal
import sys
import threading
import time
import tomllib
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import solo
from .backends import SHUTDOWN, Backend, BackendError, Pool, http_json
from .pipeline import SEQUENCES, Run
from .solo import BadRequest
from .tools import Sandbox

log = logging.getLogger("triumvirato")
KEEPALIVE = 10
UNLOAD_DELAY = 3600   # secondi di inattività prima dello scarico


def text_of(content):
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if not all(isinstance(b, dict) and b.get("type") == "text" for b in content):
        raise BadRequest("sono supportati solo contenuti testuali")
    return "\n".join(b["text"] for b in content)


def parse(body, anthropic):
    if body.get("tools") or body.get("functions"):
        raise BadRequest("il tool use non è supportato")
    if body.get("n", 1) != 1:
        raise BadRequest("n > 1 non è supportato")
    system = [text_of(body.get("system"))] if anthropic and body.get("system") else []
    messages = []
    for m in body.get("messages") or []:
        role, text = m.get("role"), text_of(m.get("content"))
        if role in ("system", "developer"):
            system.append(text)
        elif role in ("user", "assistant"):
            messages.append({"role": role, "content": text})
        else:
            raise BadRequest(f"ruolo non supportato: {role}")
    if not messages:
        raise BadRequest("messages è vuoto")
    limit = body.get("max_completion_tokens") or body.get("max_tokens")
    return "\n\n".join(system), messages, limit, body.get("temperature")


class App:
    def __init__(self, cfg):
        self.cfg = cfg
        models = cfg.get("model", [])
        if len(models) != 3:
            raise SystemExit("servono esattamente tre sezioni [[model]]")
        log_dir = cfg.get("log_dir", "logs")
        if "tools" in cfg:
            missing = [x for x in ("bwrap", "git") if not shutil.which(x)]
            if missing:
                raise SystemExit(f"per i tool servono: {', '.join(missing)}")
            if not os.path.isdir(cfg["tools"].get("project", "")):
                raise SystemExit("[tools] project deve essere una cartella esistente")
            if any(m.get("mode") == "cli" for m in models):
                raise SystemExit('con [tools] i tre modelli devono avere mode = "server"')
        self.backends = [Backend(m, log_dir) for m in models]
        if cfg.get("sequence", "cascade") not in SEQUENCES:
            raise SystemExit(f"sequence deve essere una tra: {', '.join(SEQUENCES)}")
        judge = cfg.get("judge", {})
        if judge.get("criteria", "auto") not in ("auto", "code", "text"):
            raise SystemExit('[judge] criteria deve essere "auto", "code" o "text"')
        delay = cfg.get("unload_delay", UNLOAD_DELAY)
        if not isinstance(delay, (int, float)) or not 0 <= delay <= threading.TIMEOUT_MAX:
            raise SystemExit("unload_delay deve essere un numero di secondi, zero o più")
        scale = judge.get("scale", 20)
        if not isinstance(scale, int) or scale < 2:
            raise SystemExit("[judge] scale deve essere un intero, almeno 2")
        if judge.get("type") == "llm":
            judge["index"] = len(self.backends)
            self.backends.append(Backend({"name": "giudice", **judge}, log_dir))
        # Giudici esterni: votano soltanto e non occupano la memoria dei tre.
        self.extra = []
        for m in cfg.get("extra_judge", []):
            if m.get("name") in [b.name for b in self.backends]:
                raise SystemExit(f"[[extra_judge]]: nome duplicato: {m.get('name')}")
            self.extra.append(len(self.backends))
            self.backends.append(Backend({"mode": "cli", **m}, log_dir))
        self.pool = Pool()
        self.timer, self.uses = None, 0   # scarico rimandato del modello rimasto in memoria
        self.lock = threading.Lock()   # una richiesta alla volta: la memoria è una sola
        self.name = cfg.get("name", "triumvirato")
        self.log_dir = log_dir

    def solo_index(self, model):
        """L'indice del modello chiesto per nome; None per la sequenza completa."""
        return next((i for i, b in enumerate(self.backends[:3]) if b.name == model), None)

    def claim(self):
        """All'inizio di una richiesta, con il lock: sospende lo scarico rimandato."""
        self.uses += 1
        if self.timer:
            self.timer.cancel()
            self.timer = None
        # Il processo rimasto in memoria può essere morto nel frattempo: si riavvia.
        current = self.pool.current
        if current and current.started and not current._healthy():
            self.pool.unload()

    def release(self):
        """Alla fine di una richiesta, con il lock: scarica subito o dopo unload_delay."""
        if not self.cfg.get("unload_after_request", True):
            return
        delay = self.cfg.get("unload_delay", UNLOAD_DELAY)
        if not delay:
            return self.pool.unload()
        self.timer = threading.Timer(delay, self.expire, (self.uses,))
        self.timer.daemon = True
        self.timer.start()

    def expire(self, uses):
        with self.lock:
            # Il timer può scattare mentre una richiesta nuova aspettava il lock.
            if uses == self.uses and self.pool.current:
                log.info("%s scaricato dopo l'inattività", self.pool.current.name)
                self.pool.unload()

    def run(self, rid, system, messages, max_tokens, temperature, cancelled, only=None):
        with self.lock:
            if cancelled.is_set():
                return ""
            self.claim()
            sandbox = Sandbox(self.cfg["tools"]) if "tools" in self.cfg else None
            run = Run(self.backends, self.pool, self.cfg, system, messages, max_tokens,
                      temperature, sandbox, self.extra)
            try:
                return run.execute() if only is None else run.solo(only)
            finally:
                if sandbox and not self.cfg["tools"].get("keep_workspaces", False):
                    sandbox.close()
                self.release()
                if self.cfg.get("save_traces", True):
                    os.makedirs(self.log_dir, mode=0o700, exist_ok=True)
                    run.dump(os.path.join(self.log_dir, f"{rid}.json"))
                if run.record and "winner" in run.record and self.cfg.get("save_votes", True):
                    self.log_vote(rid, run)

    def forward(self, rid, i, request, cancelled):
        """Una chiamata a un solo modello con i tool del client, che li esegue lui."""
        backend = self.backends[i]
        with self.lock:
            if cancelled.is_set():
                return solo.reply_of()
            self.claim()
            started, response = time.monotonic(), None
            try:
                self.pool.use(backend)
                path = "/v1/messages" if backend.api == "anthropic" else "/v1/chat/completions"
                headers = {"anthropic-version": "2023-06-01"} if backend.api == "anthropic" else {}
                if backend.api_key:
                    if backend.api == "anthropic":
                        headers["x-api-key"] = backend.api_key
                    else:
                        headers["Authorization"] = f"Bearer {backend.api_key}"
                response = http_json(backend.base_url + path, request, headers,
                                     backend.request_timeout)
                try:
                    reply = solo.parse_response(backend, response)
                except (KeyError, IndexError, TypeError, AttributeError, ValueError) as e:
                    raise BackendError(f"{backend.name}: risposta inattesa: {response}") from e
                if not (reply["text"] or reply["calls"]):
                    raise BackendError(f"{backend.name}: risposta vuota")
                log.info("%s inoltro (%.1fs)", backend.name, time.monotonic() - started)
                return reply
            finally:
                self.release()
                if self.cfg.get("save_traces", True):
                    os.makedirs(self.log_dir, mode=0o700, exist_ok=True)
                    with open(os.path.join(self.log_dir, f"{rid}.json"), "w",
                              errors="backslashreplace") as f:
                        json.dump({"request": request, "trace": [
                            {"model": backend.name, "step": "inoltro", "output": response}]},
                            f, ensure_ascii=False, indent=2)

    def log_vote(self, rid, run):
        """Una riga per richiesta in votes.jsonl, per affinare il voto in futuro."""
        keys = ("max_tokens", "review_max_tokens", "vote_max_tokens", "tie_break")
        entry = {
            "id": rid, "date": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "models": [{"name": b.name, "command": b.command, "extra_body": b.extra_body,
                        "phase_body": b.phase_body} for b in self.backends],
            "config": {k: self.cfg[k] for k in keys if k in self.cfg},
            "temperature": run.temperature,
            "sequence": self.cfg.get("sequence", "cascade"),
            **run.record,
            "human_choice": None,   # da compilare a mano se la scelta non convince
        }
        os.makedirs(self.log_dir, mode=0o700, exist_ok=True)
        path = os.path.join(self.log_dir, "votes.jsonl")
        with open(path, "a", encoding="utf-8", errors="backslashreplace") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


STOP_REASON = {"stop": "end_turn", "tool": "tool_use", "length": "max_tokens"}
FINISH_REASON = {"stop": "stop", "tool": "tool_calls", "length": "length"}


def blocks(reply):
    """I blocchi di contenuto Anthropic; argomenti non validi fanno fallire la richiesta."""
    out = [{"type": "text", "text": reply["text"]}] if reply["text"] or not reply["calls"] else []
    return out + [{"type": "tool_use", "id": c["id"], "name": c["name"],
                   "input": json.loads(c["arguments"])} for c in reply["calls"]]


def openai_calls(reply):
    return [{"id": c["id"], "type": "function",
             "function": {"name": c["name"], "arguments": c["arguments"]}} for c in reply["calls"]]


def anthropic_usage(reply):
    return {"input_tokens": reply["usage"]["input"], "output_tokens": reply["usage"]["output"]}


def openai_usage(reply):
    used, made = reply["usage"]["input"], reply["usage"]["output"]
    return {"prompt_tokens": used, "completion_tokens": made, "total_tokens": used + made}


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        def send_json(self, code, obj):
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def fail(self, code, msg, kind="invalid_request_error"):
            self.send_json(code, {"type": "error", "error": {"type": kind, "message": msg}})

        def authorized(self):
            key = os.environ.get("TRIUMVIRATO_API_KEY")
            if not key:
                return True
            got = self.headers.get("x-api-key") or \
                (self.headers.get("Authorization") or "").removeprefix("Bearer ")
            return hmac.compare_digest(got.encode(), key.encode())

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/health":
                return self.send_json(200, {"status": "ok"})
            if not self.authorized():
                return self.fail(401, "chiave non valida", "authentication_error")
            if path == "/v1/models":
                return self.send_json(200, {"object": "list", "data": [
                    {"id": name, "object": "model", "type": "model",
                     "display_name": name, "owned_by": "local"}
                    for name in [app.name] + [b.name for b in app.backends[:3]]]})
            self.fail(404, "non trovato", "not_found_error")

        def do_POST(self):
            path = self.path.split("?")[0]
            if path not in ("/v1/chat/completions", "/v1/messages"):
                return self.fail(404, "non trovato", "not_found_error")
            if not self.authorized():
                return self.fail(401, "chiave non valida", "authentication_error")
            anthropic = path == "/v1/messages"
            # Blocca le richieste "semplici" che una pagina web potrebbe fare a localhost.
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                return self.fail(415, "serve Content-Type: application/json")
            rid = ("msg_" if anthropic else "chatcmpl-") + uuid.uuid4().hex
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                only = app.solo_index(body.get("model"))
                model = app.name if only is None else app.backends[only].name
                if only is not None and solo.uses_client_tools(body):
                    request = solo.request_for(app.backends[only], body, anthropic,
                                               app.cfg.get("max_tokens", 4096))
                    job = lambda c: app.forward(rid, only, request, c)
                else:
                    args = parse(body, anthropic)
                    job = lambda c: solo.reply_of(app.run(rid, *args, c, only))
            except (ValueError, KeyError, TypeError, AttributeError, BadRequest) as e:
                return self.fail(400, str(e))
            cancelled, result = threading.Event(), {}

            def work():
                try:
                    result["reply"] = job(cancelled)
                except Exception as e:
                    log.exception("richiesta fallita")
                    result["error"] = str(e)

            worker = threading.Thread(target=work)
            worker.start()
            try:
                if body.get("stream"):
                    self.stream(rid, model, anthropic, worker, result)
                else:
                    worker.join()
                    self.reply(rid, model, anthropic, result)
            except (BrokenPipeError, ConnectionResetError):
                cancelled.set()   # in streaming: se era ancora in coda, non viene eseguita

        def reply(self, rid, model, anthropic, result):
            if "error" in result:
                return self.fail(502, result["error"], "api_error")
            r = result["reply"]
            if anthropic:
                return self.send_json(200, {
                    "id": rid, "type": "message", "role": "assistant", "model": model,
                    "content": blocks(r), "stop_reason": STOP_REASON[r["finish"]],
                    "stop_sequence": None, "usage": anthropic_usage(r)})
            message = {"role": "assistant", "content": r["text"]}
            if r["calls"]:
                message["tool_calls"] = openai_calls(r)
            self.send_json(200, {
                "id": rid, "object": "chat.completion", "created": int(time.time()),
                "model": model,
                "choices": [{"index": 0, "finish_reason": FINISH_REASON[r["finish"]],
                             "message": message}],
                "usage": openai_usage(r)})

        def event(self, data, name=None):
            head = f"event: {name}\n" if name else ""
            self.wfile.write(f"{head}data: {json.dumps(data)}\n\n".encode())
            self.wfile.flush()

        def stream(self, rid, model, anthropic, worker, result):
            # La risposta richiede minuti: teniamo viva la connessione, arriva tutta alla fine.
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            chunk = {"id": rid, "object": "chat.completion.chunk",
                     "created": int(time.time()), "model": model}

            def delta(d, finish=None, **more):
                self.event({**chunk, **more,
                            "choices": [{"index": 0, "delta": d, "finish_reason": finish}]})

            def ev(type_, **kw):
                self.event({"type": type_, **kw}, type_)

            if anthropic:
                ev("message_start", message={
                    "id": rid, "type": "message", "role": "assistant", "model": model,
                    "content": [], "stop_reason": None, "stop_sequence": None,
                    "usage": {"input_tokens": 0, "output_tokens": 0}})
            else:
                delta({"role": "assistant", "content": ""})
            while worker.is_alive():
                worker.join(KEEPALIVE)
                if worker.is_alive():
                    if anthropic:
                        ev("ping")
                    else:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
            if "error" in result:
                err = {"type": "api_error", "message": result["error"]}
                return self.event({"type": "error", "error": err}, "error" if anthropic else None)
            r = result["reply"]
            if anthropic:
                for i, block in enumerate(blocks(r)):
                    if block["type"] == "text":
                        start = {**block, "text": ""}
                        part = {"type": "text_delta", "text": block["text"]}
                    else:
                        start = {**block, "input": {}}
                        part = {"type": "input_json_delta",
                                "partial_json": json.dumps(block["input"])}
                    ev("content_block_start", index=i, content_block=start)
                    ev("content_block_delta", index=i, delta=part)
                    ev("content_block_stop", index=i)
                ev("message_delta", usage=anthropic_usage(r),
                   delta={"stop_reason": STOP_REASON[r["finish"]], "stop_sequence": None})
                ev("message_stop")
            else:
                if r["text"]:
                    delta({"content": r["text"]})
                if r["calls"]:
                    delta({"tool_calls": [{"index": i, **c}
                                          for i, c in enumerate(openai_calls(r))]})
                delta({}, FINISH_REASON[r["finish"]], usage=openai_usage(r))
                self.wfile.write(b"data: [DONE]\n\n")

        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

    return Handler


def main():
    p = argparse.ArgumentParser(prog="triumvirato")
    p.add_argument("config")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8800)
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    with open(a.config, "rb") as f:
        app = App(tomllib.load(f))
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(app))
    srv.daemon_threads = True
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    log.info("in ascolto su http://%s:%s", a.host, a.port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        SHUTDOWN.set()
        app.pool.unload()
        for i in app.extra:
            app.backends[i].stop()


if __name__ == "__main__":
    main()
