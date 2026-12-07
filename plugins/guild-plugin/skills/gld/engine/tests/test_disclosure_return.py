"""1.2.0 A2 — the common device R in the fake world (plan-e-3 §2.1, §2.3 A2; direction §2).

A ③ rule switch in effect (features.<switch> AND features.disclosure on) + a developer attempt that passes while its
branch carries an undeclared item of the switch's kinds → the step goes back to itself ONCE (check-failed /
undeclared-exception, the items and "revert or declare" in its returned errors; state disclosure_returns, apart from
on_fail and `returns`). Declared on the second attempt → it goes on. Still undeclared → no second return, a warning
line, and the done-gate leader gets the item (D4's summary) and judges it. A rule switch without disclosure, a switch
whose kinds the branch does not carry, every switch off: the engine of before (no return, the same log and the same
session inputs)."""

import json
import os
import re
import unittest
from unittest import mock

from gxengine import driver, store
from gxengine.policy import disclosure as D
from tests import s3_world as S
from tests import test_stage4_wiring as W4
from tests.helpers.switches import pinned

TEST_FILE = "tests/test_app.py"
DECLARE = {"kind": D.TEST_MODIFIED, "what": "the test asks for the new value", "why": "AC 1 changes x",
           "evidence": "AC 1 of analysis.md", "paths": [TEST_FILE]}


class World(W4.Stage4World):
    features = None
    pin = True                 # 1.2.0 K1: the switches `features` does not name written off; False: as given

    def setUp(self):
        feats = pinned(self.features) if self.pin else self.features
        self.cfg = S.config(**({"features": feats} if feats is not None else {}))
        super().setUp()

    def implement(self, *results):
        """The developer's attempts: the first changes a base test file (and the code), every later one changes
        nothing more; each ends with the given result (the last repeats)."""
        first = {"write": {"src/app.py": "x = 2\n", TEST_FILE: "def test_x():\n    assert 2 == 2\n"},
                 "commit": "feat: x is 2"}
        acts = [dict(first, structured=results[0])]
        acts += [{"commit": "chore: declare", "structured": r} for r in results[1:]]
        return acts

    def go(self, *results, script=None):
        self.session = self.sess(implement=self.implement(*results))
        ld = self.leader(script)
        self.ok(self.run4(ld))
        return ld

    def attempts(self, step="implement"):
        return [c for c in self.session.calls if c["step"] == step]

    def report(self, attempt):
        with open(self.w.paths().attempt_file("implement", attempt, store.DISCLOSURE_FILE), encoding="utf-8") as f:
            return json.load(f)

    def gates(self, ld):
        return [c["request"] for c in ld.calls if c["situation"] == "done-gate"]


ON = {"disclosure": True, "allow-test-change": True}


class Returned(World):
    features = ON

    def test_undeclared_once_then_declared_goes_on(self):
        ld = self.go(S.result(), S.result(exceptions=[DECLARE]))
        self.assertEqual(len(self.attempts()), 2, "sent back once")
        s = self.sstep("implement")
        self.assertEqual((s["status"], s["disclosure_returns"], s.get("on_fail_count", 0), s.get("returns", 0)),
                         ("done", 1, 0, 0))
        back = [l for l in self.log("back-to") if (l.get("data") or {}).get("detail") == "undeclared-exception"]
        self.assertEqual([(l["step"], l["data"]["target"], l["data"]["undeclared"], l["data"]["kinds"],
                           l["data"]["paths"], l["data"]["disclosure_returns"]) for l in back],
                         [("implement", "implement", 1, [D.TEST_MODIFIED], [TEST_FILE], 1)])
        ends = [(l["attempt"], l.get("code"), l.get("detail")) for l in self.log("attempt-end") if l["step"] == "implement"]
        self.assertEqual(ends, [(1, "check-failed", "undeclared-exception"), (2, None, None)])
        b = self.brief("implement", 2)
        self.assertEqual((b["returned"]["from_step"], b["returned"]["from_attempt"], b["returned"]["code"],
                          b["returned"]["detail"]), ("implement", 1, "check-failed", "undeclared-exception"))
        self.assertEqual(b["returned"]["errors"], D.return_errors([{"kind": D.TEST_MODIFIED, "path": TEST_FILE}]))
        second = self.attempts()[1]["instruction"]
        self.assertIn("failure code `check-failed`", second)
        self.assertIn(f"undeclared exception: test-modified `{TEST_FILE}`", second)
        self.assertIn("revert each one, or declare it in `exceptions`", second)
        fs = self.in_file("implement", 2, "failure-summary.md")
        self.assertIn("- code: check-failed / undeclared-exception", fs)
        self.assertEqual([(i["kind"], i["status"]) for i in self.report(1)["items"] if i["kind"] == D.TEST_MODIFIED],
                         [(D.TEST_MODIFIED, D.UNDECLARED)])
        self.assertEqual([(i["kind"], i["status"]) for i in self.report(2)["items"] if i["kind"] == D.TEST_MODIFIED],
                         [(D.TEST_MODIFIED, D.DECLARED)])
        gate = self.gates(ld)
        self.assertEqual(len(gate), 1)
        self.assertEqual(gate[0].disclosure["counts"]["undeclared"], 0)
        self.assertEqual(self.state()["github"]["pr_number"], 77)
        self.assertEqual(self.log("warning") and [l for l in self.log("warning")
                                                  if "undeclared item" in (l.get("note") or "")], [])

    def test_undeclared_again_goes_to_the_done_gate_leader(self):
        ld = self.go(S.result(), S.result(), script={"done-gate": [S.approve(note="the test change follows AC 1")]})
        self.assertEqual(len(self.attempts()), 2, "no second return")
        s = self.sstep("implement")
        self.assertEqual((s["status"], s["disclosure_returns"], s.get("on_fail_count", 0)), ("done", 1, 0))
        warn = [l for l in self.log("warning") if "undeclared item" in (l.get("note") or "")]
        self.assertEqual(len(warn), 1)
        self.assertEqual((warn[0]["step"], warn[0]["attempt"]), ("implement", 2))
        self.assertIn(f"1 undeclared item(s) of switched kinds again after 1 return(s) — not sent back; the done-gate "
                      f"leader judges them: test-modified {TEST_FILE}", warn[0]["note"])
        gate = self.gates(ld)
        self.assertEqual(len(gate), 1)
        summ = gate[0].disclosure
        self.assertEqual((summ["step"], summ["attempt"], summ["counts"]["undeclared"] >= 1), ("implement", 2, True))
        self.assertIn({"kind": D.TEST_MODIFIED, "path": TEST_FILE, "status": D.UNDECLARED, "in_attempt": None},
                      summ["items"])
        self.assertEqual(self.state()["github"]["pr_number"], 77)

    def test_the_leader_s_rerun_does_not_open_a_second_return(self):
        """The done-gate leader sends the developer back (D4: "rerun … revert it or declare it"); that attempt is
        undeclared again — R has been used: no return, the leader judges again."""
        rerun = S.LA("rerun", reason="real-defect", note="test-modified tests/test_app.py: declare it",
                   step="implement")
        ld = self.go(S.result(), S.result(), S.result(),
                     script={"done-gate": [rerun, S.approve()]})
        self.assertEqual(len(self.attempts()), 3)
        self.assertEqual(self.sstep("implement")["disclosure_returns"], 1)
        self.assertEqual(len(self.gates(ld)), 2)

    def test_declared_from_the_start_is_never_sent_back(self):
        self.go(S.result(exceptions=[DECLARE]))
        self.assertEqual(len(self.attempts()), 1)
        self.assertNotIn("disclosure_returns", self.sstep("implement"))
        self.assertEqual([l for l in self.log("back-to")], [])

    def test_a_failed_comparison_sends_nothing_back(self):
        with mock.patch.object(driver, "_disclosure_report", side_effect=RuntimeError("boom")):
            self.go(S.result())
        self.assertEqual(len(self.attempts()), 1)
        self.assertEqual(self.report(1)["status"], "failed")


class Default(World):
    """1.2.0 K1: no `features` — disclosure and allow-test-change are on by default: an undeclared test change goes
    back once."""
    pin = False

    def test_undeclared_once_then_declared_goes_on(self):
        self.go(S.result(), S.result(exceptions=[DECLARE]))
        self.assertEqual(len(self.attempts()), 2, "sent back once")
        self.assertEqual(self.sstep("implement")["disclosure_returns"], 1)


class OtherKinds(World):
    """allow-config-change is on, allow-test-change is not: a test change is not its kind — no return."""
    features = {"disclosure": True, "allow-config-change": True}

    def test_not_sent_back(self):
        self.go(S.result())
        self.assertEqual(len(self.attempts()), 1)
        self.assertNotIn("disclosure_returns", self.sstep("implement"))
        self.assertEqual(self.report(1)["undeclared"] >= 1, True)


TMP_SHA = re.compile(r"\b[0-9a-f]{40}\b")


class Off(World):
    """Every switch off, disclosure alone, a rule switch without disclosure: R never runs — no return, the
    statemachine of before (apply), one report computation per developer attempt, and (rule switch without
    disclosure vs. all off) the same log events and the same session instructions."""

    def run_with(self, features):
        self.tearDown()
        self.features = features
        self.setUp()
        computed = []
        real = driver._disclosure_computed

        def spy(*a, **kw):
            computed.append(a[2])
            return real(*a, **kw)

        with mock.patch.object(driver.statemachine, "return_undeclared",
                               side_effect=AssertionError("R ran with the switch off")), \
                mock.patch.object(driver, "_disclosure_computed", side_effect=spy):
            self.go(S.result(), S.result())
        self.assertEqual(len(self.attempts()), 1, features)
        self.assertNotIn("disclosure_returns", self.sstep("implement"))
        self.assertEqual(computed, [1], "one report, written after the facts as before")
        tmp = [self.w.tmp, os.path.realpath(self.w.tmp)]
        return self.shape(tmp), self.instructions(tmp)

    def norm(self, text, tmp):
        for t in sorted(set(tmp), key=len, reverse=True):
            text = text.replace(t, "<tmp>")
        return TMP_SHA.sub("<sha>", text)

    def shape(self, tmp):
        keep = ("event", "step", "attempt", "code", "detail", "from", "to", "note")
        return [self.norm(json.dumps({k: l.get(k) for k in keep}, sort_keys=True), tmp) for l in self.log()
                if l["event"] not in ("leader-call",)]

    def instructions(self, tmp):
        return [self.norm(c["instruction"], tmp) for c in self.session.calls]

    def test_off_and_a_rule_switch_without_disclosure_are_the_engine_of_before(self):
        off = self.run_with(None)
        for features in ({"allow-test-change": True}, {"allow-test-change": True, "allow-config-change": True,
                                                       "allow-foreign-file": True, "risk-to-leader": True,
                                                       "disclosure": False}):
            with self.subTest(features=features):
                self.assertEqual(self.run_with(features), off)

    def test_disclosure_alone_never_sends_back(self):
        self.run_with({"disclosure": True})


if __name__ == "__main__":
    unittest.main()
