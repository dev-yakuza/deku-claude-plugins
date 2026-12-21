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


if __name__ == "__main__":
    unittest.main()
