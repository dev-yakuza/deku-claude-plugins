"""1.5.6 L2 A1: localprovider — the local model as the server of a `claude -p` review session (values only).

v153/l2-local-llm-stage2-design.md §3.7 test table: a non-loopback address refused, the /api/show num_ctx range, the
unload request body, GLD_LLM=off — against the fake Ollama (tests/fake_ollama.py), never a real model.
"""

import json
import os
import unittest

from gxengine import defaults, localllm as L, localprovider as P
from tests.fake_ollama import FakeOllama

MODEL = defaults.LOCAL_REVIEW_MODEL


def assistant(mid, inp=0, read=0, create=0, out=0):
    return {"type": "assistant", "message": {"id": mid, "content": [{"type": "text", "text": "x"}],
                                             "usage": {"input_tokens": inp, "cache_read_input_tokens": read,
                                                       "cache_creation_input_tokens": create,
                                                       "output_tokens": out}}}


class Addresses(unittest.TestCase):
    def test_loopback_only_and_localllm_reads_the_same_check(self):
        self.assertIs(L.check_base_url, P.check_base_url)
        self.assertEqual(P.check_base_url("http://localhost:11434/"), "http://localhost:11434")
        for url in ("http://10.0.0.5:11434", "https://127.0.0.1:11434", "http://127.0.0.1:11434/v1",
                    "http://ollama.internal:11434", "", None):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    P.check_base_url(url)

    def test_the_session_env_refuses_another_host(self):
        with self.assertRaises(ValueError):
            P.session_env("http://192.168.0.2:11434")

    def test_session_env_golden(self):
        self.assertEqual(P.session_env("http://127.0.0.1:11434"), {
            "ANTHROPIC_BASE_URL": "http://127.0.0.1:11434", "ANTHROPIC_AUTH_TOKEN": "ollama",
            "ANTHROPIC_API_KEY": "", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"})
        self.assertEqual(tuple(P.session_env("http://[::1]:1")), P.SESSION_ENV)

    def test_env_off(self):
        self.assertTrue(P.env_off({"GLD_LLM": " OFF "}))
        self.assertFalse(P.env_off({"GLD_LLM": "on"}))
        self.assertFalse(P.env_off(None))
        self.assertIs(L.env_off, P.env_off)

    def test_provider_names(self):
        self.assertEqual(P.provider_of(None), "anthropic")
        self.assertEqual(P.provider_of("local"), "local")
        with self.assertRaises(ValueError):
            P.provider_of("ollama")

    def test_config_dir_is_under_the_engine_home(self):
        self.assertEqual(P.config_dir("/Users/u/.gld"), "/Users/u/.gld/llm/claude-config")
        with self.assertRaises(ValueError):
            P.config_dir("rel/home")


class NumCtx(unittest.TestCase):
    def test_from_the_show_answer(self):
        self.assertEqual(P.num_ctx_of({"parameters": "stop \"<|im_end|>\"\nnum_ctx                        65536\n"
                                                     "temperature 0.7"}), 65536)
        self.assertIsNone(P.num_ctx_of({"parameters": "temperature 0.7"}))
        self.assertIsNone(P.num_ctx_of({}))
        self.assertIsNone(P.num_ctx_of(None))

    def test_range(self):
        for n in (32768, 65536, 98304):
            self.assertEqual(P.check_num_ctx(n), n)
        for n in (32767, 98305, 131072, 16384, None, "65536", True):
            with self.subTest(n=n):
                with self.assertRaises(ValueError):
                    P.check_num_ctx(n)

    def test_show_against_the_fake_server(self):
        with FakeOllama(models=(MODEL,)) as srv:
            srv.shows[MODEL] = {"parameters": "num_ctx 65536"}
            c = L.Client(srv.url, MODEL)
            self.assertEqual(P.num_ctx_of(c.show()), 65536)
            self.assertEqual(srv.requests[-1], ("POST", "/api/show", {"model": MODEL}))
            with self.assertRaises(L.LlmError) as e:
                c.show("gone:1")
            self.assertEqual(e.exception.code, "no-model")

    def test_off_sends_nothing(self):
        with FakeOllama(models=(MODEL,)) as srv:
            c = L.Client(srv.url, MODEL, environ={"GLD_LLM": "off"})
            for call in (c.show, c.unload):
                with self.assertRaises(L.LlmError) as e:
                    call()
                self.assertEqual(e.exception.code, "off")
            self.assertEqual(srv.requests, [])


class Unload(unittest.TestCase):
    def test_body_golden_and_sent(self):
        self.assertEqual(P.unload_body(MODEL), {"model": MODEL, "messages": [], "keep_alive": 0})
        with FakeOllama(models=(MODEL,)) as srv:
            L.Client(srv.url, MODEL).unload()
            self.assertEqual(srv.requests, [("POST", "/api/chat", P.unload_body(MODEL))])


class Size(unittest.TestCase):
    def test_estimate_and_eligibility(self):
        self.assertEqual(P.estimate_tokens(0), defaults.LOCAL_REVIEW_CLI_TOKENS)
        self.assertEqual(P.estimate_tokens(32), 10 + defaults.LOCAL_REVIEW_CLI_TOKENS)
        self.assertEqual(P.estimate_tokens(33), 11 + defaults.LOCAL_REVIEW_CLI_TOKENS)
        self.assertTrue(P.size_eligible(39321, 65536))
        self.assertFalse(P.size_eligible(39322, 65536))
        with self.assertRaises(ValueError):
            P.estimate_tokens(-1)


class Watch(unittest.TestCase):
    def test_overflow_at_95_percent(self):
        w = P.StreamWatch(65536)
        self.assertEqual(P.overflow_at(65536), 62260)
        self.assertIsNone(w.feed(json.dumps(assistant("m1", inp=2000, read=40000, create=20259, out=300))))
        self.assertEqual(w.feed(json.dumps(assistant("m2", inp=1, read=62259)).encode()), P.CODE_OVERFLOW)
        self.assertEqual(w.summary(), {"num_ctx": 65536, "turns": 2, "prompt_tokens_max": 62260,
                                       "output_tokens_max": 300, "code": P.CODE_OVERFLOW})

    def test_runaway_and_repeated_blocks_of_one_message(self):
        w = P.StreamWatch(65536)
        self.assertIsNone(w.feed(json.dumps(assistant("m1", inp=500, out=8192))))
        self.assertIsNone(w.feed(json.dumps(assistant("m1", inp=500, out=8192))))     # the same turn again
        self.assertEqual(w.feed(json.dumps(assistant("m2", inp=900, out=8193))), P.CODE_RUNAWAY)
        self.assertEqual(w.summary()["turns"], 2)
        self.assertEqual(w.feed(json.dumps(assistant("m3", inp=65000))), P.CODE_RUNAWAY, "the first code stays")

    def test_other_lines(self):
        w = P.StreamWatch(32768)
        for line in ("not json", '{"type":"result","usage":{"input_tokens":999999}}', '{"type":"system"}', ""):
            self.assertIsNone(w.feed(line))
        self.assertEqual(w.summary()["turns"], 0)
        self.assertIsNone(w.summary()["prompt_tokens_max"])
        with self.assertRaises(ValueError):
            P.StreamWatch(16384)

    def test_prompt_tokens_max_of_any_stream(self):
        evs = [assistant("a", inp=10, read=100), {"type": "user"}, assistant("b", inp=5, create=300)]
        self.assertEqual(P.prompt_tokens_max(evs), 305)
        self.assertIsNone(P.prompt_tokens_max([{"type": "result"}]))
        self.assertEqual(P.watch_events(evs, 32768)["prompt_tokens_max"], 305)


class Review(unittest.TestCase):
    def test_no_block_is_off(self):
        self.assertEqual(P.review_of({"base_url": "http://127.0.0.1:11434"}), (None, None))

    def test_defaults_and_base_url(self):
        r, why = P.review_of({"base_url": "http://127.0.0.1:9", "review": {"enabled": True}})
        self.assertIsNone(why)
        self.assertEqual(r["base_url"], "http://127.0.0.1:9")
        self.assertEqual(r["steps"], list(defaults.LOCAL_REVIEW_STEPS))
        self.assertEqual(r["wall_clock_s"], 1200)
        self.assertEqual(r["model"], MODEL)

    def test_steps_narrow_never_widen(self):
        r, why = P.review_of({"review": {"enabled": True, "steps": ["qa", "review-tests"]}})
        self.assertEqual((r["steps"], why), (["qa", "review-tests"], None))
        for steps in (["review-audit"], ["implement"], ["qa", "qa"], []):
            with self.subTest(steps=steps):
                r, why = P.review_of({"review": {"enabled": True, "steps": steps}})
                self.assertIsNone(r)
                self.assertIn("steps", why)

    def test_refused_values(self):
        for bad in ({"base_url": "http://10.1.1.1:11434"}, {"num_ctx": 131072}, {"wall_clock_s": 0},
                    {"enabled": "yes"}, {"surprise": 1}, {"smoke": {"at": "x"}}):
            with self.subTest(bad=bad):
                r, why = P.review_of({"review": dict({"enabled": True}, **bad)})
                self.assertIsNone(r)
                self.assertTrue(why.startswith("llm.json "))
        self.assertEqual(P.review_of({"review": []}), (None, "llm.json review is not an object"))

    def test_smoke_stale(self):
        ok = {"ok": True, "cli_version": "2.1.352", "model_digest": "sha256:1"}
        self.assertIsNone(P.smoke_stale({"smoke": ok}, "2.1.352", "sha256:1"))
        self.assertIn("no smoke", P.smoke_stale({"smoke": None}, "2.1.352", "sha256:1"))
        self.assertIn("CLI 2.1.352, today 2.1.353", P.smoke_stale({"smoke": ok}, "2.1.353", "sha256:1"))
        self.assertIn("digest", P.smoke_stale({"smoke": ok}, "2.1.352", "sha256:2"))
        self.assertIn("failed", P.smoke_stale({"smoke": dict(ok, ok=False, code="schema")}, "2.1.352", "sha256:1"))
        for code in (P.CODE_OVERFLOW, P.CODE_RUNAWAY, P.CODE_SMOKE):
            self.assertTrue(code)


if __name__ == "__main__":
    unittest.main()
