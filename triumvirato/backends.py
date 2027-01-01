"""Gestione dei backend: al massimo un modello caricato alla volta."""
import json
import os
import signal
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request


# Impostato all'arresto: da qui in poi non si avvia più nessun processo.
SHUTDOWN = threading.Event()


PHASES = ("generate", "review", "revise", "vote")


class BackendError(Exception):
    pass


def http_json(url, body=None, headers=None, timeout=60):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data, {"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raise BackendError(f"{url}: HTTP {e.code}: {e.read(500).decode(errors='replace')}") from e
    except OSError as e:
        raise BackendError(f"{url}: {e}") from e
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


class Backend:
    def __init__(self, cfg, log_dir="logs"):
        self.name = cfg["name"]
        self.mode = cfg.get("mode", "server")          # server | cli
        self.api = cfg.get("api", "openai")            # openai | anthropic
        self.command = cfg.get("command", [])          # vuoto = server gestito da altri
        self.stop_command = cfg.get("stop_command")
        self.base_url = cfg.get("base_url", "").rstrip("/")
        self.model = cfg.get("model", self.name)
        self.health_path = cfg.get("health_path", "/health")
        self.api_key = os.environ.get(cfg.get("api_key_env", ""), "")
        self.startup_timeout = cfg.get("startup_timeout", 900)
        self.request_timeout = cfg.get("request_timeout", 3600)
        self.stop_timeout = cfg.get("stop_timeout", 60)
        self.extra_body = cfg.get("extra_body", {})
        self.phase_body = cfg.get("phase_body", {})
        unknown = set(self.phase_body) - set(PHASES)
        if unknown:
            raise SystemExit(f"{self.name}: fasi sconosciute in phase_body: {sorted(unknown)}")
        self.log_dir = log_dir
        self.proc = None
        self.started = False
        self.cli_proc = None
        self.lock = threading.RLock()   # avvio e arresto da thread diversi

    def _healthy(self):
        try:
            http_json(self.base_url + self.health_path, timeout=5)
            return True
        except BackendError:
            return False

    def start(self):
        if self.mode == "cli" or not self.command or self.started:
            return
        # Se la porta risponde già, parleremmo con un processo che non controlliamo.
        if self._healthy():
            raise BackendError(f"{self.name}: {self.base_url} risponde prima dell'avvio")
        os.makedirs(self.log_dir, mode=0o700, exist_ok=True)
        with self.lock, open(os.path.join(self.log_dir, f"{self.name}.log"), "ab") as log:
            if SHUTDOWN.is_set():
                raise BackendError("arresto in corso")
            try:
                self.proc = subprocess.Popen(self.command, stdout=log, stderr=log,
                                             start_new_session=True)
            except OSError as e:
                raise BackendError(f"{self.name}: avvio fallito: {e}") from e
            self.started = True
        deadline = time.monotonic() + self.startup_timeout
        while time.monotonic() < deadline and not SHUTDOWN.is_set():
            # Con stop_command il comando può essere un lanciatore che termina subito.
            rc = self.proc.poll()
            if rc is not None and (rc != 0 or not self.stop_command):
                self.stop()
                raise BackendError(f"{self.name}: processo uscito con {rc}, vedi il log")
            if self._healthy():
                return
            time.sleep(0.5)
        self.stop()
        raise BackendError(f"{self.name}: non pronto entro {self.startup_timeout}s")

    def _signal_group(self, sig):
        try:
            os.killpg(self.proc.pid, sig)
            return True
        except ProcessLookupError:
            return False

    def stop(self):
        with self.lock:
            self._stop()

    def _stop(self):
        if self.cli_proc and self.cli_proc.poll() is None:
            try:
                os.killpg(self.cli_proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if not self.started:
            return
        if self.stop_command:
            subprocess.run(self.stop_command, timeout=self.stop_timeout, check=False)
        # Tutto il gruppo: i worker figli tengono la memoria quanto il padre.
        self._signal_group(signal.SIGTERM)
        deadline = time.monotonic() + self.stop_timeout
        while time.monotonic() < deadline:
            self.proc.poll()
            if not self._signal_group(0):
                break
            time.sleep(0.2)
        else:
            self._signal_group(signal.SIGKILL)
        self.proc.wait(timeout=self.stop_timeout)
        self.proc = None
        self.started = False

    def chat(self, system, messages, max_tokens, temperature=None,
             tools=None, call=None, max_rounds=20, phase=None):
        """Una conversazione; con i tool, ripete finché il modello non risponde a parole."""
        if self.mode == "cli":
            if tools:
                raise BackendError(f"{self.name}: i tool richiedono mode = \"server\"")
            return self._cli(system, messages)
        body = {"model": self.model, "max_tokens": max_tokens, **self.extra_body}
        if temperature is not None:
            body["temperature"] = temperature
        # Per ultimo: i parametri della fase prevalgono su tutto.
        body.update(self.phase_body.get(phase, {}))
        anthropic = self.api == "anthropic"
        headers = {}
        if anthropic:
            path = "/v1/messages"
            history = list(messages)
            if system:
                body["system"] = system
            headers["anthropic-version"] = "2023-06-01"
            if self.api_key:
                headers["x-api-key"] = self.api_key
            if tools:
                body["tools"] = [{"name": t["name"], "description": t["description"],
                                  "input_schema": t["parameters"]} for t in tools]
        else:
            path = "/v1/chat/completions"
            history = ([{"role": "system", "content": system}] if system else []) + messages
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            if tools:
                body["tools"] = [{"type": "function", "function": t} for t in tools]

        for turn in range(max_rounds + 2):
            if SHUTDOWN.is_set():
                raise BackendError("arresto in corso")
            body["messages"] = history
            r = http_json(self.base_url + path, body, headers, self.request_timeout)

            def run(name, args):
                if turn >= max_rounds:
                    return "limite di tool raggiunto: rispondi ora senza usarne altri"
                return call(name, args)

            try:
                if anthropic:
                    content = r.get("content", [])
                    uses = [c for c in content if c.get("type") == "tool_use"]
                    if not (tools and uses):
                        return "".join(c.get("text", "") for c in content if c.get("type") == "text")
                    history = history + [
                        {"role": "assistant", "content": content},
                        {"role": "user", "content": [
                            {"type": "tool_result", "tool_use_id": u["id"],
                             "content": run(u["name"], u.get("input"))} for u in uses]}]
                else:
                    msg = r["choices"][0]["message"]
                    uses = msg.get("tool_calls")
                    if not (tools and uses):
                        return msg.get("content") or ""
                    history = history + [msg]
                    for u in uses:
                        try:
                            result = run(u["function"]["name"],
                                         json.loads(u["function"]["arguments"]))
                        except ValueError as e:
                            result = f"argomenti JSON non validi: {e}"
                        history.append({"role": "tool", "tool_call_id": u["id"], "content": result})
            except (KeyError, IndexError, TypeError, AttributeError) as e:
                raise BackendError(f"{self.name}: risposta inattesa: {r}") from e
        raise BackendError(f"{self.name}: continua a chiamare tool oltre il limite")

    def _cli(self, system, messages):
        """Esecuzione diretta: prompt su stdin (o {prompt_file}), risposta su stdout."""
        parts = ([f"[system]\n{system}"] if system else []) + [
            f"[{m['role']}]\n{m['content']}" for m in messages]
        prompt = "\n\n".join(parts)
        with tempfile.NamedTemporaryFile("w", suffix=".txt") as f:
            f.write(prompt)
            f.flush()
            argv = [a.replace("{prompt_file}", f.name) for a in self.command]
            stdin = None if argv != self.command else prompt
            with self.lock:
                if SHUTDOWN.is_set():
                    raise BackendError("arresto in corso")
                proc = self.cli_proc = subprocess.Popen(
                    argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, text=True, start_new_session=True)
            try:
                out, err = proc.communicate(stdin, timeout=self.request_timeout)
            except BaseException as e:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                if isinstance(e, subprocess.TimeoutExpired):
                    raise BackendError(f"{self.name}: timeout") from e
                raise
        if proc.returncode:
            raise BackendError(f"{self.name}: exit {proc.returncode}: {err[-500:]}")
        return out


class Pool:
    """Tiene caricato un solo modello; lo scambia solo quando serve."""

    def __init__(self):
        self.current = None

    def use(self, backend):
        if self.current is not backend:
            self.unload()
            self.current = backend
            backend.start()
        elif not backend.started:
            backend.start()
        return backend

    def unload(self):
        if self.current:
            self.current.stop()
            self.current = None
