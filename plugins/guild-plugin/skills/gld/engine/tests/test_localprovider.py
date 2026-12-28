"""1.5.6 L2 A1: localprovider — the local model as the server of a `claude -p` review session (values only).

v153/l2-local-llm-stage2-design.md §3.7 test table: a non-loopback address refused, the /api/show num_ctx range, the
unload request body, GLD_LLM=off — against the fake Ollama (tests/fake_ollama.py), never a real model.
"""

import json
import os
import unittest

from gxengine import codes, defaults, localllm as L, localprovider as P, roles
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


class Estimate(unittest.TestCase):
    """1.5.8 R1 (v158-l-report.md §3 R1-3): one estimate of a local session — instruction, system prompt, in/ and the
    worktree documents among its inputs (never counted before: slim-grow started at 31–39k and overflowed at 57–68k)."""

    def test_worktree_inputs(self):
        inputs = ["in:review.diff", "/rec/1/runs/qa/1/in/review.diff", "docs/specs/7/analysis.md", "{path:test-code}",
                  "docs/specs/7/evidence/", "docs/specs/7/*.md", "../x.md", "README.md", "docs/specs/7/analysis.md",
                  None, ""]
        self.assertEqual(P.worktree_inputs(inputs), ["docs/specs/7/analysis.md", "README.md"])
        self.assertEqual(P.worktree_inputs(None), [])

    def test_size_ratio(self):
        """1.5.8 R1: llm.json review.size_ratio — 0.6 by default (an older file), 0.5–0.8 allowed."""
        r, why = P.review_of({"review": {"enabled": True}})
        self.assertEqual((r["size_ratio"], why), (0.6, None))
        r, why = P.review_of({"review": {"enabled": True, "size_ratio": 0.75}})
        self.assertEqual((r["size_ratio"], why), (0.75, None))
        for bad in (0.49, 0.81, "0.7", True, None):
            with self.subTest(bad=bad):
                r, why = P.review_of({"review": {"enabled": True, "size_ratio": bad}})
                self.assertIsNone(r)
                self.assertIn("size_ratio", why)
        self.assertTrue(P.size_eligible(49152, 65536, 0.75))
        self.assertFalse(P.size_eligible(49153, 65536, 0.75))
        self.assertEqual(P.check_size_ratio(0.5), 0.5)

    def test_estimate_input(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "sub"))
            for rel, n in (("review.diff", 3000), ("sub/x.md", 200)):
                with open(os.path.join(t, rel), "w") as f:
                    f.write("x" * n)
            got = P.estimate_input("ab", "é", t)
            self.assertEqual(got, {"bytes": 3204, "tokens": P.estimate_tokens(3204), "docs": 0})
            got = P.estimate_input("ab", "é", t, doc_bytes=6400)
            self.assertEqual(got, {"bytes": 9604, "tokens": P.estimate_tokens(9604), "docs": 6400})
            self.assertEqual(got["tokens"] - P.estimate_input("ab", "é", t)["tokens"], 2000)
            for bad in (-1, True, 1.5, None):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    P.estimate_input("", "", t, doc_bytes=bad)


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

    def test_the_writer_seat_s_runaway_limit_is_its_own(self):
        """1.5.8 R3: the writer seat's Write turn carries the whole document — its limit is LOCAL_WRITER_RUNAWAY_TOKENS;
        every review seat keeps LOCAL_REVIEW_RUNAWAY_TOKENS (the default of StreamWatch)."""
        self.assertEqual(P.runaway_tokens("test-cases"), defaults.LOCAL_WRITER_RUNAWAY_TOKENS)
        for step in defaults.LOCAL_REVIEW_STEPS:
            self.assertEqual(P.runaway_tokens(step), defaults.LOCAL_REVIEW_RUNAWAY_TOKENS, step)
        self.assertGreater(defaults.LOCAL_WRITER_RUNAWAY_TOKENS, defaults.LOCAL_REVIEW_RUNAWAY_TOKENS)
        w = P.StreamWatch(65536, P.runaway_tokens("test-cases"))
        self.assertIsNone(w.feed(json.dumps(assistant("m1", inp=500, out=9000))), "a document, not a runaway")
        self.assertIsNone(w.feed(json.dumps(assistant("m2", inp=900, out=defaults.LOCAL_WRITER_RUNAWAY_TOKENS))))
        self.assertEqual(w.feed(json.dumps(assistant("m3", inp=900, out=defaults.LOCAL_WRITER_RUNAWAY_TOKENS + 1))),
                         P.CODE_RUNAWAY)
        self.assertEqual(P.watch_events([assistant("m1", out=9000)], 65536)["code"], P.CODE_RUNAWAY)
        self.assertIsNone(P.watch_events([assistant("m1", out=9000)], 65536, P.runaway_tokens("test-cases"))["code"])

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
        for steps in (["review-audit"], ["implement"], ["qa", "qa"], [], ["analyze"], ["diagnose"]):
            with self.subTest(steps=steps):
                r, why = P.review_of({"review": {"enabled": True, "steps": steps}})
                self.assertIsNone(r)
                self.assertIn("steps", why)

    def test_the_writer_seat_is_named_never_a_default(self):
        """1.5.8 R3: review.steps may name the writer seat (alone or beside review seats); the default list is the
        review seats only — a machine's block written before keeps its seats."""
        for steps in (["test-cases"], ["qa", "test-cases"], list(defaults.LOCAL_STEPS)):
            with self.subTest(steps=steps):
                r, why = P.review_of({"review": {"enabled": True, "steps": steps}})
                self.assertEqual((r["steps"], why), (steps, None))
        self.assertNotIn("test-cases", P.default_review()["steps"])
        self.assertEqual(defaults.LOCAL_STEPS, defaults.LOCAL_REVIEW_STEPS + defaults.LOCAL_WRITER_STEPS)
        self.assertFalse(set(defaults.LOCAL_REVIEW_STEPS) & set(defaults.LOCAL_WRITER_STEPS))

    def test_the_writer_seat_is_what_its_contract_says(self):
        """1.5.8 R3 drift guard: each writer seat is a judge role step of Read / Write (no Bash) whose contract writes
        exactly the one file of LOCAL_WRITER_OUTPUTS, under the spec folder; the llm.json schema's step enum is
        LOCAL_STEPS."""
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for step, one in defaults.LOCAL_WRITER_OUTPUTS.items():
            with self.subTest(step=step):
                with open(os.path.join(here, "data", "steps", f"{step}.json"), encoding="utf-8") as f:
                    c = json.load(f)
                self.assertEqual((c["kind"], sorted(c["tools"])), ("role", ["Read", "Write"]))
                self.assertEqual(roles.role_class(c["role"]), codes.RoleClass.JUDGE.value)
                self.assertEqual([w["path"] for w in c["writes"]], [one])
                self.assertTrue(one.startswith(defaults.SPECS_DIR + "/"), one)
                with open(os.path.join(here, "data", "steps", f"{defaults.LOCAL_WRITER_CHECKS[step]}.json"),
                          encoding="utf-8") as f:
                    chk = json.load(f)                  # the seat's check is the plugin run that sends back to it
                self.assertEqual((chk["kind"], chk["command"], chk["on_fail"]["back_to"]),
                                 ("run", {"plugin": defaults.LOCAL_WRITER_CHECKS[step]}, step))
                self.assertIn(one, [r["path"] for r in chk["reads"]])
        with open(os.path.join(here, "schemas", "llm-config.schema.json"), encoding="utf-8") as f:
            sch = json.load(f)
        self.assertEqual(sch["properties"]["review"]["properties"]["steps"]["items"]["enum"], list(defaults.LOCAL_STEPS))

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


class Thinking(unittest.TestCase):
    """1.5.8 R1 (v158-l-report.md §3 R1-1): llm.json review.thinking — "on" (the default, the session of before) or
    "off": one environment value of a local session (the CLI's thinking budget 0); the smoke's count of its stream."""

    URL = "http://127.0.0.1:11434"

    def test_off_adds_the_cli_value_on_adds_nothing(self):
        self.assertEqual(P.session_env(self.URL, "on"), P.session_env(self.URL))
        self.assertNotIn(P.ENV_THINKING, P.session_env(self.URL))
        off = P.session_env(self.URL, "off")
        self.assertEqual(off, dict(P.session_env(self.URL), MAX_THINKING_TOKENS="0"))
        self.assertEqual(P.ENV_THINKING, "MAX_THINKING_TOKENS")
        for bad in ("no", None, "", True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                P.session_env(self.URL, bad)

    def test_the_block_s_value(self):
        r, why = P.review_of({"review": {"enabled": True}})
        self.assertEqual((r["thinking"], why), ("on", None), "an older file without it: on")
        r, why = P.review_of({"review": {"enabled": True, "thinking": "off"}})
        self.assertEqual((r["thinking"], why), ("off", None))
        r, why = P.review_of({"review": {"enabled": True, "thinking": "low"}})
        self.assertIsNone(r)
        self.assertIn("thinking", why)

    def test_the_smoke_of_another_thinking_is_stale(self):
        ok = {"ok": True, "cli_version": "2.1.352", "model_digest": "sha256:1"}
        self.assertIsNone(P.smoke_stale({"smoke": ok, "thinking": "on"}, "2.1.352", "sha256:1"), "older smoke = on")
        self.assertEqual(P.smoke_stale({"smoke": ok, "thinking": "off"}, "2.1.352", "sha256:1"),
                         "smoke-stale: smoke with thinking on, today off")
        self.assertEqual(P.smoke_stale({"smoke": dict(ok, thinking="off"), "thinking": "off"}, "2.1.352", "sha256:1"),
                         "smoke-stale: smoke with thinking off by the env alone, today relay", "1.5.8 T: the R1 smokes")
        relayed = dict(ok, thinking="off", thinking_means="relay")
        self.assertIsNone(P.smoke_stale({"smoke": relayed, "thinking": "off"}, "2.1.352", "sha256:1"))
        self.assertIn("thinking off, today on",
                      P.smoke_stale({"smoke": relayed, "thinking": "on"}, "2.1.352", "sha256:1"))
        r, why = P.review_of({"review": {"enabled": True, "thinking": "off", "smoke": dict(
            relayed, thinking_blocks=0, thinking_chars=0, relay={"requests": 2, "disabled": 2, "errors": 0})}})
        self.assertIsNone(why, "the smoke's 1.5.8 T fields are the block's")

    def test_thinking_tokens_of_a_stream(self):
        def ev(delta, total):
            return {"type": "system", "subtype": "thinking_tokens", "estimated_tokens": total,
                    "estimated_tokens_delta": delta}
        evs = [ev(1, 1), ev(2, 3), assistant("a", inp=10), ev(5, 5), {"type": "system", "subtype": "init"},
               ev(None, 9), ev(-3, 1), ("warning", "x")]
        self.assertEqual(P.thinking_tokens(evs), 8)
        self.assertEqual(P.thinking_tokens([assistant("a", inp=10)]), 0)

    def test_thinking_seen_reads_the_blocks_too(self):
        """1.5.8 T: the thinking blocks of a stream's assistant messages and their characters, with the CLI's token
        estimate — a thinking-off stream leaks with one character or more than LOCAL_REVIEW_THINKING_OFF_MAX tokens."""
        def think(mid, text, kind="thinking"):
            return {"type": "assistant", "message": {"id": mid, "content": [dict({"type": kind}, **(
                {"thinking": text} if text is not None else {"data": "x"}))]}}
        evs = [think("a", "abc"), assistant("a", inp=10), think("b", "defgh"), think("c", None, "redacted_thinking"),
               {"type": "system", "subtype": "thinking_tokens", "estimated_tokens_delta": 7}, ("junk",),
               {"type": "assistant", "message": {"content": "text"}}]
        self.assertEqual(P.thinking_seen(evs), {"tokens": 7, "blocks": 3, "chars": 8})
        self.assertEqual(P.thinking_seen([assistant("a", inp=10)]), {"tokens": 0, "blocks": 0, "chars": 0})
        mx = defaults.LOCAL_REVIEW_THINKING_OFF_MAX
        for seen, leaked in (({"tokens": 0, "blocks": 0, "chars": 0}, False), ({"tokens": mx, "blocks": 0, "chars": 0},
                             False), ({"tokens": 0, "blocks": 1, "chars": 1}, True),
                             ({"tokens": mx + 1, "blocks": 0, "chars": 0}, True),
                             ({"tokens": 0, "blocks": 1, "chars": 0}, False), (None, None)):
            with self.subTest(seen=seen):
                self.assertIs(P.thinking_leaked(seen), leaked)

    def test_the_relay_body(self):
        """1.5.8 T: POST /v1/messages (any query) gets thinking disabled — absent (what CLI 2.1.352 sends) or any
        other value; count_tokens, other paths and methods pass; a body that is no object is not touched."""
        sent = {"model": "gld-review:latest", "max_tokens": 32000, "stream": True, "output_config": {"effort": "low"},
                "messages": []}
        out = P.thinking_off_body(sent)
        self.assertEqual(out, dict(sent, thinking={"type": "disabled"}))
        self.assertNotIn("thinking", sent, "a copy")
        self.assertEqual(P.thinking_off_body(dict(sent, thinking={"type": "enabled", "budget_tokens": 9}))["thinking"],
                         {"type": "disabled"})
        self.assertIsNone(P.thinking_off_body(["x"]))
        for method, path, yes in (("POST", "/v1/messages", True), ("POST", "/v1/messages?beta=true", True),
                                  ("POST", "/v1/messages/count_tokens", False), ("GET", "/v1/messages", False),
                                  ("POST", "/api/chat", False), ("POST", None, False)):
            with self.subTest(path=path, method=method):
                self.assertIs(P.relays_body(method, path), yes)


class Relay(unittest.TestCase):
    """1.5.8 T: localllm.ThinkingRelay against the fake Ollama — what reaches the server and what comes back."""

    def post(self, url, path, body, headers=None):
        import urllib.request
        req = urllib.request.Request(url + path, data=json.dumps(body).encode(), method="POST",
                                     headers=dict({"content-type": "application/json"}, **(headers or {})))
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.headers.get("content-type"), r.read()

    def test_the_relay_disables_thinking_and_passes_the_stream(self):
        from tests.fake_ollama import messages_answer
        body = {"model": MODEL, "max_tokens": 32000, "stream": True, "messages": []}
        with FakeOllama(models=(MODEL,)) as srv:
            st, ct, raw = self.post(srv.url, "/v1/messages?beta=true", body)
            self.assertEqual(raw, messages_answer(True), "the server thinks without the field (as Ollama does)")
            with L.ThinkingRelay(srv.url) as relay:
                self.assertRegex(relay.url, r"^http://127\.0\.0\.1:[0-9]+$")
                st, ct, raw = self.post(relay.url, "/v1/messages?beta=true", body, {"anthropic-beta": "x-1"})
                self.assertEqual((st, ct, raw), (200, "text/event-stream", messages_answer(False)))
                self.assertEqual(self.post(relay.url, "/api/show", {"model": MODEL})[0], 200)
                stats = dict(relay.stats)
            self.assertEqual(srv.requests[1], ("POST", "/v1/messages?beta=true", dict(body, thinking={"type": "disabled"})))
            self.assertEqual(srv.requests[2], ("POST", "/api/show", {"model": MODEL}), "another path: unchanged")
            self.assertEqual(stats, {"requests": 2, "disabled": 1, "errors": 0})
        with self.assertRaises(ValueError):
            L.ThinkingRelay("http://10.0.0.2:11434")

    def test_a_server_that_is_gone_is_an_api_error(self):
        import urllib.error
        with FakeOllama() as srv:
            url = srv.url
        with L.ThinkingRelay(url) as relay:
            with self.assertRaises(urllib.error.HTTPError) as cm:
                self.post(relay.url, "/v1/messages", {"messages": []})
            self.assertEqual(cm.exception.code, 502)
            with cm.exception as err:
                self.assertEqual(json.loads(err.read())["error"]["type"], "api_error")
            self.assertEqual(relay.stats["errors"], 1)

    def test_session_local(self):
        """thinking on: the local block as it is, no relay; off: with `relay` = a running relay's address."""
        loc = {"base_url": "http://127.0.0.1:11434", "model": MODEL, "num_ctx": 65536}
        for given in (loc, dict(loc, thinking="on")):
            with L.session_local(given) as (out, relay):
                self.assertEqual((out, relay), (given, None))
        with L.session_local(dict(loc, thinking="off")) as (out, relay):
            self.assertEqual(out, dict(loc, thinking="off", relay=relay.url))


if __name__ == "__main__":
    unittest.main()
