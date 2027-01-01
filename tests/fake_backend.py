"""Backend finto: risponde in base al tipo di prompt e segnala sovrapposizioni."""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

name, port, lock = sys.argv[1], int(sys.argv[2]), sys.argv[3]
# Il file di lock esclusivo fallisce se un altro backend è ancora vivo.
try:
    fd = os.open(lock, os.O_CREAT | os.O_EXCL)
except FileExistsError:
    sys.exit(3)
import signal


def bye(*_):
    os.unlink(lock)
    os._exit(0)


signal.signal(signal.SIGTERM, bye)


def prompt_of(body):
    """L'ultimo messaggio scritto dall'orchestratore, non un risultato di tool."""
    return [m["content"] for m in body["messages"]
            if m["role"] == "user" and isinstance(m["content"], str)][-1]


class H(BaseHTTPRequestHandler):
    def out(self, obj):
        data = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.out({})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = prompt_of(body)
        if '<answer number="' in prompt:
            # Tutti preferiscono la risposta di B, se è tra i candidati.
            blocks = prompt.split('<answer number="')[1:]
            n = next((b[0] for b in blocks if "risposta-B" in b), blocks[0][0])
            text = f"VOTE: {n}"
        elif "CORRECT:" in prompt:
            mark = 20 if "risposta-B" in prompt else 8
            labels = [line.split(":")[0] for line in prompt.splitlines()
                      if line.endswith("<a number from 1 to 20>")]
            text = "CORRECT: yes\n" + "\n".join(f"{x}: {mark}" for x in labels)
        elif "You are checking" in prompt:
            text = f"critica-{name}"
        elif "Improve your answer" in prompt:
            text = f"<think>x</think>risposta-{name} migliorata"
        else:
            text = f"risposta-{name}"
        works = "You are checking" not in prompt_of(body)
        done = any(m["role"] == "tool" or (isinstance(m["content"], list) and
                   any(c.get("type") == "tool_result" for c in m["content"]))
                   for m in body["messages"])
        if body.get("tools") and works and not done:
            args = {"command": f"echo {name} >> modifiche.txt"}
            if self.path == "/v1/messages":
                self.out({"content": [{"type": "tool_use", "id": "t1", "name": "shell",
                                       "input": args}]})
            else:
                self.out({"choices": [{"message": {"role": "assistant", "content": None,
                    "tool_calls": [{"id": "t1", "type": "function", "function": {
                        "name": "shell", "arguments": json.dumps(args)}}]}}]})
        elif self.path == "/v1/messages":
            self.out({"content": [{"type": "text", "text": text}]})
        else:
            self.out({"choices": [{"message": {"content": text}}]})

    def log_message(self, *a):
        pass


HTTPServer(("127.0.0.1", port), H).serve_forever()
