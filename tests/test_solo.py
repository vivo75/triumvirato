import json
import os
import time
import unittest
import urllib.error

from tests.test_pipeline import PipelineTest
from triumvirato import solo

TOOL = {"name": "shell", "description": "esegue", "input_schema": {"type": "object"}}
OPENAI_TOOL = {"type": "function", "function": {"name": "shell",
                                                "parameters": {"type": "object"}}}


def events(stream):
    return [json.loads(line[6:]) for line in stream.splitlines()
            if line.startswith("data: {")]


class SoloTest(unittest.TestCase):
    # I modelli finti: A e C parlano OpenAI, B Anthropic.
    setUp, tearDown, post, trace = (PipelineTest.setUp, PipelineTest.tearDown,
                                    PipelineTest.post, PipelineTest.trace)

    def json(self, path, **extra):
        return json.loads(self.post(path, **extra))

    def test_one_model_answers(self):
        r = self.json("/v1/chat/completions", model="C")
        self.assertEqual((r["model"], r["choices"][0]["message"]["content"]), ("C", "risposta-C"))
        self.assertEqual([t["step"] for t in self.trace()], ["genera"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "votes.jsonl")))
        self.assertFalse(os.path.exists(self.lock))

    def test_unknown_name_runs_the_sequence(self):
        r = self.json("/v1/chat/completions", model="claude-qualcosa")
        self.assertEqual(r["model"], "triumvirato")
        self.assertEqual(r["choices"][0]["message"]["content"], "risposta-B migliorata")

    def test_anthropic_client_openai_model(self):
        r = self.json("/v1/messages", model="A", tools=[TOOL])
        self.assertEqual(r["stop_reason"], "tool_use")
        [use] = r["content"]
        self.assertEqual((use["type"], use["name"]), ("tool_use", "shell"))
        self.assertIn("command", use["input"])
        history = [{"role": "user", "content": "ciao"},
                   {"role": "assistant", "content": r["content"]},
                   {"role": "user", "content": [
                       {"type": "tool_result", "tool_use_id": use["id"], "content": "fatto"}]}]
        r = self.json("/v1/messages", model="A", tools=[TOOL], messages=history)
        self.assertEqual((r["stop_reason"], r["content"][0]["text"]), ("end_turn", "risposta-A"))

    def test_anthropic_passthrough(self):
        r = self.json("/v1/messages", model="B", tools=[TOOL])
        self.assertEqual(r["content"][0]["name"], "shell")

    def test_openai_client(self):
        r = self.json("/v1/chat/completions", model="A", tools=[OPENAI_TOOL])
        choice = r["choices"][0]
        self.assertEqual(choice["finish_reason"], "tool_calls")
        self.assertEqual(choice["message"]["tool_calls"][0]["function"]["name"], "shell")

    def test_streams(self):
        got = events(self.post("/v1/messages", model="A", tools=[TOOL], stream=True))
        delta = next(e for e in got if e["type"] == "content_block_delta")
        self.assertIn("command", json.loads(delta["delta"]["partial_json"]))
        stop = next(e for e in got if e["type"] == "message_delta")
        self.assertEqual(stop["delta"]["stop_reason"], "tool_use")
        got = events(self.post("/v1/chat/completions", model="A", tools=[OPENAI_TOOL],
                               stream=True))
        calls = next(c for e in got for c in [e["choices"][0]["delta"].get("tool_calls")] if c)
        self.assertEqual((calls[0]["index"], calls[0]["function"]["name"]), (0, "shell"))
        self.assertEqual(got[-1]["choices"][0]["finish_reason"], "tool_calls")

    def test_model_stays_loaded_if_asked(self):
        self.app.cfg["unload_after_request"] = False
        self.json("/v1/chat/completions", model="A", tools=[OPENAI_TOOL])
        self.assertTrue(os.path.exists(self.lock))

    def wait_unloaded(self):
        deadline = time.monotonic() + 20
        while os.path.exists(self.lock) and time.monotonic() < deadline:
            time.sleep(0.1)
        return not os.path.exists(self.lock)

    def test_delayed_unload(self):
        self.app.cfg["unload_delay"] = 2
        self.json("/v1/chat/completions", model="A")
        self.assertTrue(os.path.exists(self.lock))
        proc = self.app.backends[0].proc
        self.json("/v1/chat/completions", model="A")
        self.assertIs(self.app.backends[0].proc, proc)   # nessun ricaricamento
        self.assertTrue(self.wait_unloaded())
        with self.app.lock:   # lo scarico finisce prima che il lock sia libero
            self.assertIsNone(self.app.pool.current)

    def test_dead_model_is_restarted(self):
        self.app.cfg["unload_delay"] = 3600
        self.json("/v1/chat/completions", model="A")
        self.app.backends[0].proc.terminate()
        self.app.backends[0].proc.wait()
        r = self.json("/v1/chat/completions", model="A")
        self.assertEqual(r["choices"][0]["message"]["content"], "risposta-A")

    def test_bad_requests(self):
        for path, extra in (("/v1/chat/completions", {"model": "B", "tools": [OPENAI_TOOL]}),
                            ("/v1/messages", {"model": "triumvirato", "tools": [TOOL]})):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.post(path, **extra)
            self.assertEqual(e.exception.code, 400)

    def test_models_list(self):
        self.assertEqual(self.app.solo_index("B"), 1)
        self.assertIsNone(self.app.solo_index("giudice"))


class ConversionTest(unittest.TestCase):
    def test_anthropic_to_openai(self):
        out = solo.anthropic_to_openai({
            "system": [{"type": "text", "text": "sei utile", "cache_control": {}}],
            "max_tokens": 5, "stop_sequences": ["FINE"], "thinking": {"type": "enabled"},
            "tools": [TOOL, {"type": "web_search_20250305", "name": "web_search"}],
            "tool_choice": {"type": "any", "disable_parallel_tool_use": True},
            "messages": [
                {"role": "assistant", "content": [
                    {"type": "thinking", "thinking": "..."}, {"type": "text", "text": "leggo"},
                    {"type": "tool_use", "id": "1", "name": "shell", "input": {"a": 1}}]},
                {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "1", "is_error": True,
                     "content": [{"type": "text", "text": "no"}]},
                    {"type": "text", "text": "riprova"}]}]})
        self.assertEqual([m["role"] for m in out["messages"]],
                         ["system", "assistant", "tool", "user"])
        self.assertEqual(out["messages"][1]["tool_calls"][0]["function"]["arguments"], '{"a": 1}')
        self.assertEqual(out["messages"][2], {"role": "tool", "tool_call_id": "1",
                                              "content": "[error] no"})
        self.assertEqual([t["function"]["name"] for t in out["tools"]], ["shell"])
        self.assertEqual((out["tool_choice"], out["parallel_tool_calls"], out["stop"]),
                         ("required", False, ["FINE"]))
        self.assertNotIn("thinking", out)


if __name__ == "__main__":
    unittest.main()
