"""1.3.0 L1: the local model client against a fake Ollama (tests/fake_ollama.py) — never a real model.

The request body is a golden (tests/golden/llm/chat-request.json: format, think, stream, options, keep_alive);
every failure is one closed code; a non-loopback address and GLD_LLM=off send nothing.
"""

import json
import os
import socket
import unittest

from gxengine import defaults, localllm as L
from tests.fake_ollama import FakeOllama, chat_answer

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = os.path.join(HERE, "golden", "llm", "chat-request.json")
MODEL = defaults.LOCAL_LLM_MODEL
SCHEMA = {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": "llm-x", "title": "x",
          "type": "object", "additionalProperties": False, "required": ["kind", "evidence_line"],
          "properties": {"kind": {"enum": ["lint-error", "other"]}, "evidence_line": {"type": "string"}}}


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Addresses(unittest.TestCase):
    def test_loopback_only(self):
        for url, want in (("http://127.0.0.1:11434", "http://127.0.0.1:11434"), ("http://localhost:8080/",
                                                                                "http://localhost:8080"),
                          ("http://[::1]:11434", "http://[::1]:11434"), ("http://127.0.0.1", "http://127.0.0.1:11434")):
            with self.subTest(url=url):
                self.assertEqual(L.check_base_url(url), want)
        for url in ("http://10.0.0.5:11434", "http://example.com:11434", "https://127.0.0.1:11434",
                    "http://u:p@127.0.0.1:11434", "http://127.0.0.1:11434/api", "http://127.0.0.2:11434",
                    "http://127.0.0.1.example.com:1", "", None, "ftp://127.0.0.1"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    L.check_base_url(url)

    def test_a_client_of_another_host_is_refused_before_a_request(self):
        with FakeOllama() as srv:
            with self.assertRaises(ValueError):
                L.Client(srv.url.replace("127.0.0.1", "0.0.0.0"), MODEL)
            self.assertEqual(srv.requests, [])

    def test_version(self):
        self.assertTrue(L.version_ok("0.40.21"))
        self.assertTrue(L.version_ok("0.9.0"))
        self.assertTrue(L.version_ok("1.0"))
        self.assertFalse(L.version_ok("0.8.9"))
        self.assertFalse(L.version_ok("0.5.0-rc1"))
        self.assertFalse(L.version_ok("garbage"))


class Calls(unittest.TestCase):
    def setUp(self):
        self.srv = FakeOllama().__enter__()
        self.client = L.Client(self.srv.url, MODEL, call_timeout=5)

    def tearDown(self):
        self.srv.__exit__(None, None, None)

    def call(self, client=None, keep_alive="60s"):
        return (client or self.client).chat("SYSTEM", "USER", SCHEMA, 16384, 120, keep_alive)

    def code(self, client=None):
        with self.assertRaises(L.LlmError) as cm:
            self.call(client)
        return cm.exception.code

    def test_a_good_answer_and_the_request_golden(self):
        self.srv.answers.append(chat_answer({"kind": "lint-error", "evidence_line": "1 warning"}))
        r = self.call(keep_alive=0)
        self.assertEqual(r.output, {"kind": "lint-error", "evidence_line": "1 warning"})
        self.assertEqual(r.timings, {"load_ms": 12900, "prompt_ms": 1100, "eval_ms": 700, "total_ms": 14700,
                                     "prompt_tokens": 447, "eval_tokens": 28})
        self.assertGreaterEqual(r.wall_ms, 0)
        [body] = self.srv.chats()
        if os.environ.get("GLD_LLM_GOLDEN_UPDATE") == "1":
            os.makedirs(os.path.dirname(GOLDEN), exist_ok=True)
            with open(GOLDEN, "w", encoding="utf-8") as f:
                f.write(json.dumps(body, indent=1, ensure_ascii=False) + "\n")
        with open(GOLDEN, encoding="utf-8") as f:
            self.assertEqual(body, json.load(f))
        self.assertIs(body["think"], False)
        self.assertIs(body["stream"], False)
        self.assertEqual(body["options"]["temperature"], 0)
        self.assertNotIn("$schema", body["format"])

    def test_probes(self):
        self.assertEqual(self.client.version(), "0.40.21")
        self.assertEqual(self.client.model_digest(), "d" * 63 + "0")
        self.assertEqual(self.client.loaded(), [])
        self.srv.loaded.append("other:7b")
        self.assertEqual(self.client.loaded(), ["other:7b"])
        self.assertEqual(self.srv.chats(), [], "a probe generates nothing")

    def test_an_untagged_name_is_the_servers_latest(self):
        """1.5.6: Ollama lists a model made without a tag as `<name>:latest`; `llm setup --review` with the default
        `gld-review` answered no-model against a server that had `gld-review:latest`."""
        with FakeOllama(models=("gld-review:latest", "qwen4:35b-a3b-q4_K_M")) as srv:
            for name in ("gld-review", "gld-review:latest"):
                with self.subTest(name=name):
                    self.assertEqual(L.Client(srv.url, name, call_timeout=5).model_digest(), "d" * 63 + "0")
            with self.assertRaises(L.LlmError) as cm:
                L.Client(srv.url, "gld-review:7b", call_timeout=5).model_digest()
            self.assertEqual(cm.exception.code, "no-model")
            with self.assertRaises(L.LlmError) as cm:
                L.Client(srv.url, "qwen4", call_timeout=5).model_digest()
            self.assertEqual(cm.exception.code, "no-model", "an untagged name is :latest, not any tag")

    def test_same_model(self):
        for a, b, want in (("gld-review", "gld-review:latest", True), ("gld-review:latest", "gld-review", True),
                           ("a/b", "a/b:latest", True), ("host:5000/a", "host:5000/a:latest", True),
                           ("x:7b", "x:latest", False), ("x", "y", False), ("", "", False), (None, ":latest", False),
                           ("qwen4:35b-a3b-q4_K_M", "qwen4:35b-a3b-q4_K_M", True)):
            with self.subTest(a=a, b=b):
                self.assertIs(L.same_model(a, b), want)

    def test_no_model(self):
        other = L.Client(self.srv.url, "absent:1b", call_timeout=5)
        with self.assertRaises(L.LlmError) as cm:
            other.model_digest()
        self.assertEqual(cm.exception.code, "no-model")
        self.assertEqual(self.code(other), "no-model")

    def test_slow_answer_is_a_timeout(self):
        self.srv.answers.append(("sleep", 1.0, chat_answer({"kind": "other", "evidence_line": "x"})))
        self.assertEqual(self.code(L.Client(self.srv.url, MODEL, call_timeout=0.2)), "timeout")

    def test_http_error(self):
        self.srv.answers.append(("status", 500))
        self.assertEqual(self.code(), "http-500")

    def test_broken_json(self):
        self.srv.answers.append(("raw", b"{not json"))
        self.assertEqual(self.code(), "bad-json")
        self.srv.answers.append(chat_answer("the kind is lint"))
        self.assertEqual(self.code(), "bad-json")
        self.srv.answers.append(chat_answer("[1, 2]"))
        self.assertEqual(self.code(), "bad-json")

    def test_schema_mismatch(self):
        self.srv.answers.append(chat_answer({"kind": "made-up", "evidence_line": "x"}))
        self.assertEqual(self.code(), "schema")
        self.srv.answers.append(chat_answer({"kind": "other"}))
        self.assertEqual(self.code(), "schema")

    def test_answer_cut_at_num_predict(self):
        self.srv.answers.append(chat_answer({"kind": "other", "evidence_line": "x"}, done_reason="length"))
        self.assertEqual(self.code(), "too-long")

    def test_unreachable(self):
        self.assertEqual(self.code(L.Client(f"http://127.0.0.1:{free_port()}", MODEL, call_timeout=1)), "unreachable")

    def test_off_by_environment_sends_nothing(self):
        off = L.Client(self.srv.url, MODEL, environ={"GLD_LLM": "off"})
        self.assertEqual(self.code(off), "off")
        for probe in (off.version, off.tags, off.loaded, off.unload):
            with self.assertRaises(L.LlmError):
                probe()
        self.assertEqual(self.srv.requests, [])
        self.assertTrue(L.env_off({"GLD_LLM": " OFF "}))
        self.assertFalse(L.env_off({"GLD_LLM": "on"}))
        self.assertFalse(L.env_off(None))

    def test_unload(self):
        self.client.unload()
        self.assertEqual(self.srv.requests[-1], ("POST", "/api/chat", {"model": MODEL, "messages": [], "keep_alive": 0}))

    def test_every_code_is_closed(self):
        self.assertEqual(L.CODES, ("off", "unreachable", "no-model", "timeout", "bad-json", "schema", "too-long"))


if __name__ == "__main__":
    unittest.main()
