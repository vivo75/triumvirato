import json
import os
import socket
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

from triumvirato import backends
from triumvirato.server import App, make_handler

FAKE = os.path.join(os.path.dirname(__file__), "fake_backend.py")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        lock = os.path.join(self.tmp.name, "lock")
        models = []
        for name, api in (("A", "openai"), ("B", "anthropic"), ("C", "openai")):
            port = free_port()
            models.append({"name": name, "api": api, "startup_timeout": 20,
                           "base_url": f"http://127.0.0.1:{port}",
                           "command": [sys.executable, FAKE, name, str(port), lock]})
        self.lock = lock
        self.app = App({"model": models, "log_dir": self.tmp.name, "unload_delay": 0})
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.app))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.app.pool.unload()
        self.tmp.cleanup()

    def post(self, path, **extra):
        body = {"model": "triumvirato", "max_tokens": 100,
                "messages": [{"role": "user", "content": "ciao"}], **extra}
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.srv.server_port}{path}", json.dumps(body).encode(),
            {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.read().decode()

    def trace(self):
        name = next(f for f in os.listdir(self.tmp.name) if f.endswith(".json"))
        with open(os.path.join(self.tmp.name, name)) as f:
            return json.load(f)["trace"]

    def test_openai_sequence(self):
        r = json.loads(self.post("/v1/chat/completions"))
        self.assertEqual(r["choices"][0]["message"]["content"], "risposta-B migliorata")
        steps = [f"{t['model']} {t['step']}" for t in self.trace() if "output" in t]
        self.assertEqual(steps[:13], [
            "A genera", "B genera", "B verifica A", "C genera", "C verifica A",
            "C verifica B", "C migliora", "A verifica B", "A verifica C", "A migliora",
            "B verifica C", "B migliora", "C migliora"])
        self.assertEqual(sorted(steps[13:]),
                         [f"{v} vota {c}" for v in "ABC" for c in "ABC"])
        self.assertTrue(steps[13].startswith("C vota"))  # già caricato: nessuno scambio
        self.assertFalse(os.path.exists(self.lock))

    def test_rounds(self):
        self.app.cfg["sequence"] = "rounds"
        prompts = {}
        for i, b in enumerate(self.app.backends):
            def chat(system, messages, *a, _chat=b.chat, _i=i, **kw):
                prompts.setdefault(_i, []).append(messages[-1]["content"])
                return _chat(system, messages, *a, **kw)
            b.chat = chat
        r = json.loads(self.post("/v1/chat/completions"))
        # Con i tool (test_tools) dopo il testo c'è il diff.
        self.assertTrue(r["choices"][0]["message"]["content"].startswith("risposta-B migliorata"))
        steps = [f"{t['model']} {t['step']}" for t in self.trace() if "output" in t]
        self.assertEqual(steps[:12], [
            "A genera", "B genera", "C genera", "C verifica A", "C verifica B",
            "A verifica B", "A verifica C", "B verifica A", "B verifica C",
            "B migliora", "C migliora", "A migliora"])
        self.assertTrue(steps[12].startswith("A vota"))
        for i, others in enumerate(("BC", "AC", "AB")):
            [prompt] = [p for p in prompts[i] if "Improve your answer" in p]
            for o in others:
                self.assertIn(f"risposta-{o}", prompt)
                self.assertIn(f"critica-{o}", prompt)
            # Solo originali: nessun miglioramento altrui.
            self.assertNotIn("migliorata", prompt)

    def test_unknown_sequence(self):
        with self.assertRaises(SystemExit):
            App({"model": [{"name": n} for n in "ABC"], "sequence": "giri"})

    def test_every_model_gets_both_critiques(self):
        prompts = {}
        for i, b in enumerate(self.app.backends):
            def chat(system, messages, *a, _chat=b.chat, _i=i, **kw):
                prompts.setdefault(_i, []).append(messages[-1]["content"])
                return _chat(system, messages, *a, **kw)
            b.chat = chat
        self.post("/v1/chat/completions")
        for i, others in enumerate(("BC", "AC", "AB")):
            last = [p for p in prompts[i] if "Improve your answer" in p][-1]
            for o in others:
                self.assertIn(f"critica-{o}", last)

    def test_scores(self):
        self.post("/v1/chat/completions")
        with open(os.path.join(self.tmp.name, "votes.jsonl")) as f:
            [entry] = [json.loads(line) for line in f]
        self.assertEqual((entry["winner"], entry["criteria"]), ("B", "text"))
        self.assertEqual(len(entry["ballots"]), 9)
        self.assertEqual(sum(b["self"] for b in entry["ballots"]), 3)
        self.assertEqual({b["candidate"]: round(b["score"], 2) for b in entry["ballots"]},
                         {"A": 0.37, "B": 1.0, "C": 0.37})
        self.assertIsNone(entry["human_choice"])

    def test_extra_judge(self):
        mark = "print('CORRECT: yes\\nCOMPLETENESS: 4\\nCLARITY: 4')"
        app = App({"model": [{"name": n} for n in "ABC"], "log_dir": self.tmp.name,
                   "extra_judge": [{"name": "esterno", "command": [sys.executable, "-c", mark]},
                                   {"name": "assente", "command": ["/nonesiste"]}]})
        app.backends[:3] = self.app.backends
        self.app.backends, self.app.extra = app.backends, app.extra
        self.post("/v1/chat/completions")
        with open(os.path.join(self.tmp.name, "votes.jsonl")) as f:
            [entry] = [json.loads(line) for line in f]
        external = [b for b in entry["ballots"] if b["external"]]
        self.assertEqual([(b["judge"], b["valid"]) for b in external],
                         [("esterno", True)] * 3 + [("assente", False)] * 3)
        self.assertEqual(entry["winner"], "B")

    def test_extra_judge_breaks_ties(self):
        # I tre modelli danno a tutti lo stesso voto; l'esterno preferisce C.
        mark = ("import sys; n = 18 if 'risposta-C' in sys.stdin.read() else 16;"
                "print(f'CORRECT: yes\\nCOMPLETENESS: {n}\\nCLARITY: {n}')")
        app = App({"model": [{"name": n} for n in "ABC"], "log_dir": self.tmp.name,
                   "extra_judge": [{"name": "esterno", "command": [sys.executable, "-c", mark]}]})
        app.backends[:3] = self.app.backends
        self.app.backends, self.app.extra = app.backends, app.extra
        for b in self.app.backends[:3]:
            original = b.chat

            def chat(system, messages, *a, _chat=original, **kw):
                if "CORRECT:" in messages[-1]["content"]:
                    return "CORRECT: yes\nCOMPLETENESS: 14\nCLARITY: 14"
                return _chat(system, messages, *a, **kw)
            b.chat = chat
        # Anche con i tool (test_tools) si votano i criteri "text".
        self.app.cfg["judge"] = {"criteria": "text"}
        self.post("/v1/chat/completions")
        with open(os.path.join(self.tmp.name, "votes.jsonl")) as f:
            [entry] = [json.loads(line) for line in f]
        self.assertEqual((entry["preference"][0], entry["winner"]), ("C", "C"))

    def test_phase_body(self):
        sent = []
        original = backends.http_json

        def spy(url, body=None, *a, **kw):
            if body:
                sent.append(body)
            return original(url, body, *a, **kw)

        for b in self.app.backends:
            b.extra_body = {"budget": 8}
            b.phase_body = {"vote": {"budget": 2}}
        backends.http_json = spy
        try:
            self.post("/v1/chat/completions")
        finally:
            backends.http_json = original
        budgets = ["CORRECT:" in x["messages"][-1]["content"] for x in sent]
        self.assertEqual([x["budget"] for x in sent], [2 if v else 8 for v in budgets])
        self.assertEqual(sum(budgets), 9)

    def test_peers_voting(self):
        self.app.cfg["judge"] = {"type": "peers"}
        r = json.loads(self.post("/v1/chat/completions"))
        self.assertEqual(r["choices"][0]["message"]["content"], "risposta-B migliorata")

    def test_anthropic_stream(self):
        out = self.post("/v1/messages", stream=True)
        self.assertIn("event: message_start", out)
        self.assertIn("risposta-B migliorata", out)
        self.assertIn("event: message_stop", out)

    def test_openai_stream(self):
        out = self.post("/v1/chat/completions", stream=True)
        self.assertIn("risposta-B migliorata", out)
        self.assertTrue(out.rstrip().endswith("data: [DONE]"))

    def test_one_model_broken(self):
        self.app.backends[1].command = ["/bin/false"]
        r = json.loads(self.post("/v1/messages"))
        self.assertIn(r["content"][0]["text"], ("risposta-A migliorata", "risposta-C migliorata"))

    def test_cli_backend(self):
        b = self.app.backends[2]
        b.mode, b.command = "cli", [sys.executable, "-c", "print('VOTE: 1')"]
        self.post("/v1/chat/completions")
        self.assertIn("C genera", [f"{t['model']} {t['step']}"
                                   for t in self.trace() if "output" in t])

    def test_tools_rejected(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.post("/v1/messages", tools=[{"name": "x"}])
        self.assertEqual(e.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
