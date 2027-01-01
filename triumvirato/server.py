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

from .backends import SHUTDOWN, Backend, Pool
from .pipeline import Run
from .tools import Sandbox

log = logging.getLogger("triumvirato")
KEEPALIVE = 10


class BadRequest(Exception):
    pass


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
        judge = cfg.get("judge", {})
        if judge.get("criteria", "auto") not in ("auto", "code", "text"):
            raise SystemExit('[judge] criteria deve essere "auto", "code" o "text"')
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
        self.lock = threading.Lock()   # una richiesta alla volta: la memoria è una sola
        self.name = cfg.get("name", "triumvirato")
        self.log_dir = log_dir

    def run(self, rid, system, messages, max_tokens, temperature, cancelled):
        with self.lock:
            if cancelled.is_set():
                return ""
            sandbox = Sandbox(self.cfg["tools"]) if "tools" in self.cfg else None
            run = Run(self.backends, self.pool, self.cfg, system, messages, max_tokens,
                      temperature, sandbox, self.extra)
            try:
                return run.execute()
            finally:
                if sandbox and not self.cfg["tools"].get("keep_workspaces", False):
                    sandbox.close()
                if self.cfg.get("unload_after_request", True):
                    self.pool.unload()
                if self.cfg.get("save_traces", True):
                    os.makedirs(self.log_dir, mode=0o700, exist_ok=True)
                    run.dump(os.path.join(self.log_dir, f"{rid}.json"))
                if run.record and "winner" in run.record and self.cfg.get("save_votes", True):
                    self.log_vote(rid, run)

    def log_vote(self, rid, run):
        """Una riga per richiesta in votes.jsonl, per affinare il voto in futuro."""
        keys = ("max_tokens", "review_max_tokens", "vote_max_tokens", "tie_break")
        entry = {
            "id": rid, "date": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "models": [{"name": b.name, "command": b.command, "extra_body": b.extra_body,
                        "phase_body": b.phase_body} for b in self.backends],
            "config": {k: self.cfg[k] for k in keys if k in self.cfg},
            "temperature": run.temperature,
            **run.record,
            "human_choice": None,   # da compilare a mano se la scelta non convince
        }
        os.makedirs(self.log_dir, mode=0o700, exist_ok=True)
        path = os.path.join(self.log_dir, "votes.jsonl")
        with open(path, "a", encoding="utf-8", errors="backslashreplace") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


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
                    {"id": app.name, "object": "model", "type": "model",
                     "display_name": app.name, "owned_by": "local"}]})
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
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                args = parse(body, anthropic)
            except (ValueError, KeyError, TypeError, AttributeError, BadRequest) as e:
                return self.fail(400, str(e))
            rid = ("msg_" if anthropic else "chatcmpl-") + uuid.uuid4().hex
            cancelled, result = threading.Event(), {}

            def work():
                try:
                    result["text"] = app.run(rid, *args, cancelled)
                except Exception as e:
                    log.exception("richiesta fallita")
                    result["error"] = str(e)

            worker = threading.Thread(target=work)
            worker.start()
            try:
                if body.get("stream"):
                    self.stream(rid, anthropic, worker, result, body)
                else:
                    worker.join()
                    self.reply(rid, anthropic, result)
            except (BrokenPipeError, ConnectionResetError):
                cancelled.set()   # in streaming: se era ancora in coda, non viene eseguita

        def reply(self, rid, anthropic, result):
            if "error" in result:
                return self.fail(502, result["error"], "api_error")
            text = result["text"]
            if anthropic:
                return self.send_json(200, {
                    "id": rid, "type": "message", "role": "assistant", "model": app.name,
                    "content": [{"type": "text", "text": text}],
                    "stop_reason": "end_turn", "stop_sequence": None,
                    "usage": {"input_tokens": 0, "output_tokens": 0}})
            self.send_json(200, {
                "id": rid, "object": "chat.completion", "created": int(time.time()),
                "model": app.name,
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": text}}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}})

        def event(self, data, name=None):
            head = f"event: {name}\n" if name else ""
            self.wfile.write(f"{head}data: {json.dumps(data)}\n\n".encode())
            self.wfile.flush()

        def stream(self, rid, anthropic, worker, result, body):
            # La pipeline dura minuti: teniamo viva la connessione, il testo arriva alla fine.
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            chunk = {"id": rid, "object": "chat.completion.chunk",
                     "created": int(time.time()), "model": app.name}

            def delta(d, finish=None):
                self.event({**chunk, "choices": [{"index": 0, "delta": d, "finish_reason": finish}]})

            if anthropic:
                self.event({"type": "message_start", "message": {
                    "id": rid, "type": "message", "role": "assistant", "model": app.name,
                    "content": [], "stop_reason": None, "stop_sequence": None,
                    "usage": {"input_tokens": 0, "output_tokens": 0}}}, "message_start")
            else:
                delta({"role": "assistant", "content": ""})
            while worker.is_alive():
                worker.join(KEEPALIVE)
                if worker.is_alive():
                    if anthropic:
                        self.event({"type": "ping"}, "ping")
                    else:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
            if "error" in result:
                err = {"type": "api_error", "message": result["error"]}
                return self.event({"type": "error", "error": err}, "error" if anthropic else None)
            if anthropic:
                def ev(type_, **kw):
                    self.event({"type": type_, **kw}, type_)
                ev("content_block_start", index=0, content_block={"type": "text", "text": ""})
                ev("content_block_delta", index=0,
                   delta={"type": "text_delta", "text": result["text"]})
                ev("content_block_stop", index=0)
                ev("message_delta", delta={"stop_reason": "end_turn", "stop_sequence": None},
                   usage={"output_tokens": 0})
                ev("message_stop")
            else:
                delta({"content": result["text"]})
                delta({}, "stop")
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
