"""1.5.3 N6 (omc #706): a defect in the test code itself — an existing test's own wait, isolation or order, production
behaviour right — is not a bug the bug template can finish: its only reproduction is the file the fix changes, and
repro-red runs that file as it is at HEAD, so after the fix it is never red (omc: reproduce 5 times, the leader's
escalate, a human's `rerun analyze` as `type: refactor`).

Rule     stage-4 analyze: such a defect is `type: refactor`, `safety_net: none`, `changes: tests-only` — the content
         decides, not the label; a defect in production code or in a shared helper a new test shows stays `bug`.
Signal   the plan gate's templates_note says so for a `type: bug` + `changes: tests-only` analysis next to an offered
         template with repro-red — before any reproduce attempt — where a tests-only refactor can run (stage 4, or
         allow-test-change on); reproduce stops at once with `category: defect-in-test-code`; the leader's blocked
         task answers it with `rerun analyze`, not another reproduce.

1.5.6 A — the two cases N6's table left at medium risk:
A1       an expected value, golden or snapshot that is out of date (production right) is the same kind: the analyze rule
         decides the side from the Issue and what it cites only (out of date → refactor, today's output the defect →
         bug, an intended change → feature, nothing says → blocked ambiguous); the note names it with that condition;
         diagnose says so; reproduce stops at once; the leader checks the evidence before `rerun analyze`.
A2       a bug only time shows: diagnose names a deterministic count or says only a measured time shows it;
         reproduce never asserts a time and without a count stops at once (`category: timing-only`); the leader
         escalates at once unless a count is named.
"""

import copy
import unittest

from gxengine import instructions, leader, schema
from tests import test_leader as TL
from tests import test_leader_stage3 as S3
from tests.helpers.switches import pinned

NOTE = leader.TEST_CODE_DEFECT_NOTE
BUG_TESTS_ONLY = {"type": "bug", "safety_net": "none", "changes": "tests-only"}


class Signal(unittest.TestCase):
    def note(self, analysis=BUG_TESTS_ONLY, offered=(S3.BUG,), stage=4, test_change=False):
        return leader.templates_note(dict(analysis), [copy.deepcopy(t) for t in offered], [], None, stage=stage,
                                     test_change=test_change)

    def test_a_tests_only_bug_gets_the_line(self):
        self.assertEqual(self.note(), [NOTE])
        self.assertIn("rerun analyze naming type: refactor, safety_net: none", NOTE)
        self.assertIn("keeps bug", NOTE)                                  # a production or shared-helper defect
        # 1.5.6 A1: an out-of-date expectation, only with the Issue's evidence; otherwise a human's
        self.assertIn("an expected value, golden or snapshot out of date", NOTE)
        self.assertIn("only when the Issue or what it cites says today's output is the intended one, otherwise which "
                      "side to change is a human's decision (escalate)", NOTE)
        self.assertEqual(self.note(stage=3, test_change=True), [NOTE])   # the switch keeps refactor offered in 3

    def test_no_line_otherwise(self):
        self.assertEqual(self.note(dict(BUG_TESTS_ONLY, changes="production")), [])
        self.assertEqual(self.note({"type": "bug", "safety_net": "none"}), [])          # an earlier analysis
        self.assertNotIn(NOTE, self.note(dict(BUG_TESTS_ONLY, type="refactor"), offered=(S3.REFACTOR,)))
        self.assertNotIn(NOTE, self.note(dict(BUG_TESTS_ONLY, type="feature"), offered=(S3.FEATURE,)))
        # stage 3 without the switch takes a tests-only refactor out (tests-only-frozen): no advice into a dead end
        self.assertEqual(self.note(stage=3), [])
        # the bug template without repro-red (a repository copy that cannot prove it) — nothing to say
        self.assertEqual(self.note(offered=(dict(S3.BUG, steps=[s for s in S3.BUG["steps"] if s != "repro-red"]),)),
                         [])
        self.assertNotIn(NOTE, self.note(offered=()))


class PlanGateInput(S3.Stage3Case):
    """omc #706's first plan gate: analysis `type: bug`, `changes: tests-only` — the input says it."""

    def world(self, changes="tests-only"):
        w = S3.World3(self.tmp, procedure=TL.START, analysis=S3.analysis_text(type="bug").replace(
            "safety_net: none\n", f"safety_net: none\nchanges: {changes}\n"))
        w.done_upto("ac-format")
        w.set("plan", "running", attempts=0)
        return w

    def test_the_first_plan_gate_says_it(self):
        off = dict(TL.CONFIG, features=pinned())
        inp, al = self.build(S3.plan_request(self.world(), templates=copy.deepcopy(S3.ALL_TEMPLATES), stage=4,
                                             config=off))
        self.assertIn("plan", al.answers)                     # a signal, no narrowing: the leader decides
        self.assertIn("rerun", al.answers)
        self.assertIn("analyze", al.rerun_steps)
        self.assertEqual(inp["plan_gate"]["templates_note"], [NOTE])
        schema.validate(inp, "leader-input")

    def test_a_production_bug_has_no_line(self):
        inp, _ = self.build(S3.plan_request(self.world("production"), templates=copy.deepcopy(S3.ALL_TEMPLATES),
                                            stage=4, config=dict(TL.CONFIG, features=pinned())))
        self.assertEqual(inp["plan_gate"]["templates_note"], [])


class Texts(unittest.TestCase):
    def test_analyze_rule_from_stage_4(self):
        an = instructions.task_text("analyze", stage=4)
        self.assertIn("**A defect in the test code itself is `refactor`** (1.5.3 N6, omc #706)", an)
        self.assertIn("write `type: refactor`, `safety_net: none`, `changes: tests-only`, also when the Issue's label "
                      "or title says bug: the content decides, not the label", an)
        self.assertIn("stays `type: bug` even when a later commit seems to have fixed it (a defect in the test code "
                      "itself is not a bug of that kind — below)", an)
        self.assertIn("in a shared test helper that a new reproduction test can show, stays `type: bug`", an)
        # stage 3 runs no tests-only refactor without the switch: the rule is not there
        self.assertNotIn("defect in the test code itself", instructions.task_text("analyze", stage=3))

    def test_reproduce_stops_at_once(self):
        for stage in (3, 4):
            t = instructions.task_text("reproduce", stage=stage)
            self.assertIn("`category: defect-in-test-code`", t)
            self.assertIn("Say so at once, also on a later attempt; do not try again first.", t)
            self.assertIn("a fix reverted", t)

    def test_the_leader_reclassifies(self):
        t = instructions.leader_task_text("blocked", stage=4)
        i = t.index("`category: defect-in-test-code`")
        self.assertLess(i, t.index("`fix` says the regression test itself is wrong"))
        self.assertIn("`rerun analyze` (`analysis-gap`) naming `type: refactor`, `safety_net: none`, "
                      "`changes: tests-only` (1.5.3 N6)", t)



class OutOfDateExpectation(unittest.TestCase):
    """1.5.6 A1: a stale expected value, golden or snapshot — the side is decided by evidence, never by ease."""

    def test_analyze_tells_the_four_cases_apart(self):
        an = instructions.task_text("analyze", stage=4)
        i = an.index("**An expected value that is out of date** (1.5.6 A1)")
        self.assertGreater(i, an.index("**A defect in the test code itself is `refactor`**"))
        rule = an[i:]
        self.assertIn("decided by the Issue and what it cites only — never by which side is easier to change", rule)
        self.assertIn("names a merged change that changed that output on purpose", rule)
        self.assertIn("the Issue asks for no production change. That is a defect in the test code itself, as above: "
                      "`type: refactor`, `safety_net: none`, `changes: tests-only`", rule)
        self.assertIn("today's output is the defect (the expectation states what should happen): `type: bug`", rule)
        self.assertIn("`type: feature`, `changes: mixed`", rule)
        self.assertIn("`status: blocked`, `blocked_by.kind: ambiguous`, naming the test, both outputs and the choice "
                      "— never pick the side that makes the test pass", rule)
        self.assertNotIn("An expected value that is out of date", instructions.task_text("analyze", stage=3))

    def test_diagnose_reproduce_and_the_leader(self):
        for stage in (3, 4):
            r = instructions.task_text("reproduce", stage=stage)
            self.assertIn("or its expected value, golden image or snapshot that is out of date, and production code "
                          "stays as it is", r)
            self.assertIn("return `blocked_by.kind: ambiguous` instead, naming the test and both outputs", r)
            d = instructions.task_text("diagnose", stage=stage)
            self.assertIn("When the failing test's own expected value, golden or snapshot is out of date and "
                          "production is right, say so plainly too", d)
        t = instructions.leader_task_text("blocked", stage=4)
        self.assertIn("for an out-of-date expectation, also that the Issue or what it cites says today's output is the "
                      "intended one (1.5.6 A1) — when nothing does, which side to change is a product decision: "
                      "`escalate` (`needs-human-decision`)", t)

    def test_a_stale_golden_bug_gets_the_line_at_the_plan_gate(self):
        # the same machine fields as #706 (a golden is tests-only): the line, no narrowing
        self.assertEqual(Signal().note(), [NOTE])


class TimingOnly(unittest.TestCase):
    """1.5.6 A2: a slowness bug — a deterministic count, or one stop at once; never a timing test."""

    def test_reproduce_never_asserts_a_time(self):
        for stage in (3, 4):
            r = instructions.task_text("reproduce", stage=stage)
            self.assertIn("**A bug only time shows** (1.5.6 A2)", r)
            self.assertIn("Never assert a wall-clock time, a timeout or a ratio of timings", r)
            self.assertIn("`category: timing-only`", r)
            self.assertIn("do not write a timing test and do not try one first", r)
            self.assertIn("Say so at once, also on a later attempt.", r[r.index("(1.5.6 A2)"):])

    def test_diagnose_names_the_count(self):
        for stage in (3, 4):
            d = instructions.task_text("diagnose", stage=stage)
            self.assertIn("never by a measured time: name that count, or say plainly that only a measured time shows "
                          "it (1.5.6 A2)", d)

    def test_the_leader_escalates_at_once(self):
        t = instructions.leader_task_text("blocked", stage=4)
        i = t.index("`category: timing-only`")
        self.assertGreater(i, t.index("`category: defect-in-test-code`"))
        self.assertLess(i, t.index("`fix` says the regression test itself is wrong"))
        rule = t[i:t.index("`fix` says the regression test itself is wrong")]
        self.assertIn("`rerun reproduce` only when `diagnosis.md` or the note names a count", rule)
        self.assertIn("Otherwise `escalate` (`needs-human-decision`) at once (1.5.6 A2)", rule)
        self.assertIn("`recommendation` `rerun`, `step: analyze`", rule)


if __name__ == "__main__":
    unittest.main()
