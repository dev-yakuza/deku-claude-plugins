"""1.3.0 L7 / L8: the local model's hints beside a report — `metrics`' unclassified stops (C2 stop-class-hint) and
`evolve signals`' review items (C3 review-item-kind). Off (no llm.json, GLD_LLM=off, the switch off): the report byte
for byte as before. On: the cached checked answer, or a request the worker answers on its next turn — the command
never waits for or calls the model. Synthetic records (tests/feed_world.py), a fake Ollama."""

import io
import json
import os
import tempfile
import unittest
from unittest import mock

from gxengine import cli, llmtasks as T, llmwork as LW, measure, paths as pathsmod, store
from tests import feed_world as W
from tests.fake_ollama import FakeOllama, chat_answer

NOTE = f"the payment API key rotation needs a person, see {{home}}/records/x and {W.SECRET}"


class StopHints(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.home = os.path.join(self.root, "gld")
        W.build(self.home)
        p = pathsmod.EnginePaths(self.home, W.REPO, 2)
        store.append_log(p, "stop", ts="2026-12-08T11:40:00Z", to="needs_human", code="made-up-stop", step="implement",
                         note=NOTE.format(home=self.home))
        self.env = W.env(self.home)
        self.switches = mock.patch.object(LW, "repo_switches", lambda home, env, now: {W.REPO: True})

    def metrics(self, env=None):
        out = io.StringIO()
        rc = cli.main(["metrics", "--records", os.path.join(self.home, "records")], environ=env or self.env, out=out)
        self.assertEqual(rc, 0, out.getvalue())
        return out.getvalue().split("\n", 1)[1]                # the first line is the generation time

    def on(self, **kw):
        cfg = dict(T.default_config(), enabled=True, model_digest="d" * 63 + "0", **kw)
        cfg["tasks"] = dict(cfg["tasks"], **{"stop-class-hint": True})
        LW.write_config(self.home, cfg)
        return cfg

    def table(self, text):
        part = text.split("## 미분류 정지 목록", 1)[1].split("\n## ", 1)[0]
        return [l for l in part.split("\n") if l.startswith("|")]

    def test_off_is_the_report_as_before(self):
        before = self.metrics()
        self.assertNotIn("추정", before)
        self.on()
        self.assertEqual(self.metrics(env=dict(self.env, GLD_LLM="off")), before)
        self.assertEqual(self.metrics(), before, "the switch is off (the world's settings cannot be read)")
        self.assertFalse(os.path.exists(LW.requests_path(self.home)))

    def test_a_request_then_the_hint(self):
        cfg = self.on()
        with self.switches:
            first = self.table(self.metrics())
        self.assertEqual(first[0].split("|")[-2].strip(), "추정")
        made_up = [l for l in first if "made-up-stop" in l]
        self.assertEqual(len(made_up), 1)
        self.assertTrue(made_up[0].endswith("| 요청함 |"))
        [req] = LW.read_requests(self.home)
        self.assertEqual((req["task"], req["repo"], req["issue"]), ("stop-class-hint", W.REPO, 2))
        self.assertNotIn(W.SECRET, req["input"])
        self.assertNotIn(self.home, req["input"])
        self.assertIn("$RECORDS/x", req["input"])
        self.assertIn("- rule-candidate: 규칙 후보", req["input"])
        self.assertNotIn("- unclassified:", req["input"])
        with self.switches:
            self.metrics()
        self.assertEqual(len(LW.read_requests(self.home)), 1, "asked once")
        # the worker's next turn answers it (#1 runs: mode between)
        with FakeOllama() as srv:
            cfg = dict(cfg, base_url=srv.url, mode="between")
            LW.write_config(self.home, cfg)
            srv.answers.append(chat_answer({"class": "rule-candidate", "quote": "key rotation needs a person"}))
            rep = LW.turn(self.home, self.env, cfg, ["stop-class-hint"], W.NOW_EPOCH, repo_on=lambda r: True)
            self.assertEqual((rep["calls"], rep["ok"]), (1, 1))
            self.assertIn("payment API key rotation", srv.chats()[0]["messages"][1]["content"])
        self.assertEqual(LW.read_requests(self.home), [], "an answered request is dropped")
        with self.switches:
            text = self.metrics()
        row = next(l for l in self.table(text) if "made-up-stop" in l)
        self.assertTrue(row.endswith("| rule-candidate (규칙 후보) — “key rotation needs a person” |"), row)
        self.assertIn("| 미분류 1 | 미분류 1 | 없음 | 1 |", text, "the class itself stays unclassified")

    def test_json_report_carries_the_hint(self):
        self.on()
        out = os.path.join(self.root, "m.json")
        with self.switches:
            rc = cli.main(["metrics", "--records", os.path.join(self.home, "records"), "--json", out],
                          environ=self.env, out=io.StringIO())
        self.assertEqual(rc, 0)
        with open(out) as f:
            rep = json.load(f)
        un = rep["repos"][W.REPO]["groups"]["전체"]["rule-stops"]["unclassified"]
        self.assertIn({"status": "requested"}, [u.get("hint") for u in un])

    def test_a_hint_must_name_an_offered_class_and_quote_the_note(self):
        inp = T.stop_hint_input("c", "needs_human", "s", "the note says this", {"gate": "관문", "unclassified": "미분류"})
        self.assertEqual(T.check("stop-class-hint", {"class": "gate", "quote": "note says"}, inp), [])
        self.assertEqual(T.check("stop-class-hint", {"class": "unclassified", "quote": "note says"}, inp), ["not-closed"])
        self.assertEqual(T.check("stop-class-hint", {"class": "gate", "quote": "관문"}, inp), ["no-quote"])
        self.assertEqual(T.check("stop-class-hint", {"class": "gate", "quote": "- gate: 관문"}, inp),
                         ["quote-not-in-input"], "the class list is not the note")
        self.assertEqual(measure.hint_cell({"status": "fallback", "code": "timeout"}, {}), "대체(timeout)")
        self.assertEqual(measure.hint_cell(None, {}), "")


class ReviewKinds(unittest.TestCase):
    """C3: `evolve signals`' review items get `llm_kind` only with the machine's local model and the switch on."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.home = os.path.join(self.root, "gld")
        W.build(self.home)
        self.env = W.env(self.home)

    def rep(self):
        return {"repo": W.REPO, "signals": [
            {"id": "review-item:71:review:1", "kind": "review-item", "issue": 4, "path": None,
             "body": f"rename it, the token {W.SECRET} leaks"},
            {"id": "review-item:71:review-comment:5", "kind": "review-item", "issue": 4, "path": "lib/a.dart",
             "body": "please add a test for the empty list"},
            {"id": "stop:4:x", "kind": "stop", "issue": 4}]}

    def kinds(self, switch=True, env=None):
        from gxengine import evolvesig
        rep = self.rep()
        with mock.patch.object(LW, "repo_switches", lambda home, env, now: {W.REPO: switch}):
            evolvesig.review_kinds(rep, env or self.env, W.NOW_EPOCH)
        return rep

    def on(self):
        cfg = dict(T.default_config(), enabled=True, model_digest="d" * 63 + "0")
        cfg["tasks"] = dict(cfg["tasks"], **{"review-item-kind": True})
        LW.write_config(self.home, cfg)
        return cfg

    def test_off_adds_nothing(self):
        self.assertEqual(self.kinds(), self.rep(), "no llm.json")
        self.on()
        self.assertEqual(self.kinds(switch=False), self.rep())
        self.assertEqual(self.kinds(env=dict(self.env, GLD_LLM="off")), self.rep())
        self.assertFalse(os.path.exists(LW.requests_path(self.home)))

    def test_requested_then_the_kind(self):
        cfg = self.on()
        rep = self.kinds()
        self.assertEqual([s.get("llm_kind") for s in rep["signals"]],
                         [{"status": "requested"}, {"status": "requested"}, None])
        reqs = LW.read_requests(self.home)
        self.assertEqual(len(reqs), 2)
        self.assertNotIn(W.SECRET, json.dumps(reqs))
        self.assertTrue(reqs[1]["input"].startswith("path: lib/a.dart\nbody:\nplease add a test"))
        with FakeOllama() as srv:
            cfg = dict(cfg, base_url=srv.url, mode="between")
            LW.write_config(self.home, cfg)
            srv.responder = lambda body: chat_answer(
                {"kind": "test", "quote": "add a test"} if "add a test" in body["messages"][1]["content"]
                else {"kind": "naming", "quote": "rename it"})
            rep_ = LW.turn(self.home, self.env, cfg, ["review-item-kind"], W.NOW_EPOCH, repo_on=lambda r: True)
            self.assertEqual(rep_["ok"], 2)
        rep = self.kinds()
        self.assertEqual(sorted((s["id"], s["llm_kind"]["kind"]) for s in rep["signals"] if "llm_kind" in s),
                         [("review-item:71:review-comment:5", "test"), ("review-item:71:review:1", "naming")])

    def test_the_checks(self):
        inp = T.review_item_input("lib/a.dart", "please rename this")
        self.assertEqual(T.check("review-item-kind", {"kind": "naming", "quote": "rename"}, inp), [])
        self.assertEqual(T.check("review-item-kind", {"kind": "nit", "quote": "rename"}, inp), ["not-closed"])
        self.assertEqual(T.check("review-item-kind", {"kind": "naming", "quote": "lib/a.dart"}, inp),
                         ["quote-not-in-input"], "the path is not the body")


if __name__ == "__main__":
    unittest.main()
