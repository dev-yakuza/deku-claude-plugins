"""1.1.0 cost lever 1 — a pending review keeps its previous pass only when nothing in its scope changed
(gxengine/reviewreuse.py, statemachine.mark_reused, driver._review_reuse / _keep_review).

The decision table (module doc of reviewreuse): every rule has a case here that keeps the verdict and the case one
fact away that runs the review again — the doubt always goes to a new session. The end-to-end worlds are in
test_return_edges (a test-only return keeps review-design, a done-gate rerun runs every review)."""

import json
import os
import unittest

from gxengine import codes, instructions, procedure as PR, reviewreuse as RR, statemachine as SM, store

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ENGINE, "tests", "fixtures")
SPECS = "docs/specs/42/"
H0, H1, H2, B = "0" * 40, "1" * 40, "2" * 40, "b" * 40
IN_DIR = "/rec/runs/review-design/1/in"

DESIGN = PR.Step({"id": "review-design", "role": "tech-lead",
                  "inputs": ["in:review.diff", f"{SPECS}diagnosis.md", f"{SPECS}analysis.md", "in:repro-evidence.md",
                             "in:leader-decision.md"],
                  "outputs": [], "checks": ["root-cause-addressed"], "on_fail": {"back_to": "fix", "max": 2}})
TESTS = PR.Step({"id": "review-tests", "role": "tester",
                 "inputs": ["in:review.diff", f"{SPECS}test-cases.md", f"{SPECS}analysis.md", "in:repro-evidence.md",
                            "in:leader-decision.md"],
                 "outputs": [], "checks": ["test-quality", "regression-proof"], "on_fail": {"back_to": "fix", "max": 2}})
AUDIT = PR.Step({"id": "review-audit", "role": "auditor",
                 "inputs": ["in:review.diff", f"{SPECS}analysis.md", "in:leader-decision.md"],
                 "outputs": [], "checks": ["diff-review"], "on_fail": {"back_to": "fix", "max": 2}})
QA = PR.Step({"id": "qa", "role": "qa", "inputs": ["in:review.diff", "in:leader-decision.md"],
              "outputs": [f"{SPECS}manual-test-checklist.md"], "checks": ["qa-acceptance"],
              "on_fail": {"back_to": "fix", "max": 2}})
JUDGE_DOCS = {f"{SPECS}{n}" for n in ("analysis.md", "test-cases.md", "diagnosis.md", "manual-test-checklist.md")}


def brief_of(step, checks=None, base=B, head=H0, in_dir=IN_DIR):
    return {"role": step.name, "checks": list(checks if checks is not None else step.checks), "base_sha": base,
            "start_head": head, "in_dir": in_dir,
            "inputs": [os.path.join(in_dir, i[3:]) if i.startswith("in:") else i for i in step.inputs]}


def texts(step, **over):
    t = {"leader-decision.md": "Leader decisions\n\nplan: bug\n", "repro-evidence.md": "red twice\n"}
    t.update(over)
    return {k: v for k, v in t.items() if k in step.engine_inputs()}


def decide(step, changed=(), checks=None, prev=None, result=None, status="done", returned=False, base=B,
           in_now=None, in_prev=None, test_globs=("tests/",)):
    checks = list(checks if checks is not None else step.checks)
    return RR.decide(step, checks, prev_brief=brief_of(step) if prev is None else prev,
                     prev_result={"verdict": "pass", "status": "done"} if result is None else result,
                     prev_status=status, returned=returned, base_sha=base,
                     in_now=texts(step) if in_now is None else in_now, in_prev=texts(step) if in_prev is None else in_prev,
                     changed=None if changed is None else list(changed), specs_dir=SPECS,
                     judge_owned=lambda p: p in JUDGE_DOCS,
                     is_test_code=lambda p: any(p.startswith(g) for g in test_globs))


class Scope(unittest.TestCase):
    def test_code_scope_only_when_every_check_is_a_code_check(self):
        self.assertEqual(RR.scope_of(["root-cause-addressed"]), RR.SCOPE_CODE)
        self.assertEqual(RR.scope_of(["design-conformance", "security-review"]), RR.SCOPE_CODE)
        # a rule-added test-change-review (verification paths) makes the review the whole diff
        self.assertEqual(RR.scope_of(["design-conformance", codes.RequiredCheck.TEST_CHANGE_REVIEW.value]), RR.SCOPE_DIFF)
        for whole in (["diff-review"], ["test-quality"], ["regression-proof"], ["behavior-preserved"],
                      ["structure-improved", "behavior-preserved"], ["qa-acceptance"], ["infra-safety"],
                      ["net-public-behavior"], ["no-such-check"], []):
            self.assertEqual(RR.scope_of(whole), RR.SCOPE_DIFF, whole)

    def test_the_catalog_marks_production_checks_only(self):
        code = sorted(c for c, m in instructions.CHECK_CATALOG.items() if m.get("reuse_scope") == "code")
        self.assertEqual(code, ["data-integrity", "design-conformance", "i18n-completeness", "performance-regression",
                                "root-cause-addressed", "security-review", "ux-conformance"])
        for c, m in instructions.CHECK_CATALOG.items():
            self.assertIn(m.get("reuse_scope", "diff"), ("code", "diff"), c)
            if m.get("covers_diff"):                       # a check that must cover the whole diff is never code
                self.assertNotEqual(m.get("reuse_scope"), "code", c)


class Keep(unittest.TestCase):
    def test_a_test_only_change_keeps_a_code_review(self):
        # word_app #2052 / jli #223: review-tests blocked, reproduce strengthened the test, the fix stayed —
        # review-design (root cause) read the same production change again
        v = decide(DESIGN, ["tests/test_bug.py"], in_now=texts(DESIGN, **{"repro-evidence.md": "red twice (new)\n"}))
        self.assertTrue(v.reuse, v)
        self.assertEqual((v.reason, v.data["scope"], v.data["outside"]), (RR.REUSED, "code", ["tests/test_bug.py"]))

    def test_nothing_changed_keeps_any_review(self):
        for step in (DESIGN, TESTS, AUDIT):
            self.assertTrue(decide(step, []).reuse, step.id)

    def test_a_judgment_document_the_review_does_not_read_keeps_it(self):
        v = decide(AUDIT, [f"{SPECS}manual-test-checklist.md", f"{SPECS}test-cases.md"])
        self.assertTrue(v.reuse, v)
        self.assertEqual(v.data["scope"], "diff")


class RunAgain(unittest.TestCase):
    def check(self, v, reason):
        self.assertFalse(v.reuse, v)
        self.assertEqual(v.reason, reason, v)

    def test_a_production_change_runs_every_review(self):
        for step in (DESIGN, TESTS, AUDIT):
            self.check(decide(step, ["src/app.py", "tests/test_bug.py"]), RR.R_SCOPE)

    def test_a_test_change_runs_the_whole_diff_reviews(self):
        self.check(decide(TESTS, ["tests/test_bug.py"]), RR.R_SCOPE)
        self.check(decide(AUDIT, ["tests/test_bug.py"]), RR.R_SCOPE)
        # and a code review too when the repository has no test-code rule (the engine cannot tell a test)
        self.check(decide(DESIGN, ["tests/test_bug.py"], test_globs=()), RR.R_SCOPE)

    def test_a_rule_added_check_makes_the_code_review_whole(self):
        checks = ["root-cause-addressed", "test-change-review"]
        self.check(decide(DESIGN, ["tests/test_bug.py"], checks=checks, prev=brief_of(DESIGN, checks)), RR.R_SCOPE)

    def test_an_input_document_of_the_review_runs_it(self):
        self.check(decide(DESIGN, [f"{SPECS}diagnosis.md"]), RR.R_INPUT)
        self.check(decide(TESTS, [f"{SPECS}test-cases.md"]), RR.R_INPUT)

    def test_a_specs_file_no_judge_owns_runs_it(self):
        # word_app #2039: the developer committed a check script and evidence files under docs/specs/<N>/ —
        # and procedure.yaml (a new revision) is not a judgment document either
        for p in (f"{SPECS}execute-evidence.md", f"{SPECS}verify_db_change.py", f"{SPECS}procedure.yaml"):
            self.check(decide(AUDIT, [p]), RR.R_SCOPE)
            self.check(decide(DESIGN, [p]), RR.R_SCOPE)

    def test_any_leader_or_human_answer_since_runs_every_review(self):
        # a done-gate rerun (or a rerun / continue after a stop) appends to leader-decision.md: the engine cannot
        # read which review the free text aims at
        later = "Leader decisions\n\nplan: bug\n\ndone-gate rerun from fix: the null case\n"
        for step in (DESIGN, TESTS, AUDIT):
            v = decide(step, [], in_now=texts(step, **{"leader-decision.md": later}))
            self.check(v, RR.R_IN_FILE)
            self.assertEqual(v.data["file"], "leader-decision.md")

    def test_new_repro_evidence_runs_a_whole_diff_review(self):
        v = decide(TESTS, [], in_now=texts(TESTS, **{"repro-evidence.md": "red twice (new)\n"}))
        self.check(v, RR.R_IN_FILE)

    def test_a_missing_input_copy_runs_it(self):
        self.check(decide(DESIGN, [], in_prev={"leader-decision.md": None}), RR.R_IN_FILE)

    def test_no_previous_pass(self):
        self.check(decide(DESIGN, [], result={"verdict": "block", "status": "done"}), RR.R_NO_PREVIOUS)
        self.check(decide(DESIGN, [], status="failed"), RR.R_NO_PREVIOUS)
        self.check(decide(DESIGN, [], status=None), RR.R_NO_PREVIOUS)
        self.check(RR.decide(DESIGN, list(DESIGN.checks), prev_brief=None, prev_result=None, prev_status=None,
                             returned=False, base_sha=B, in_now={}, in_prev={}, changed=[], specs_dir=SPECS,
                             judge_owned=lambda p: False, is_test_code=lambda p: False), RR.R_NO_PREVIOUS)

    def test_the_target_of_a_return_runs(self):
        self.check(decide(DESIGN, [], returned=True), RR.R_RETURNED)

    def test_another_step_definition_runs(self):
        self.check(decide(DESIGN, [], prev=brief_of(DESIGN, ["design-conformance"])), RR.R_SAME)
        other = dict(brief_of(DESIGN), role="tester")
        self.check(decide(DESIGN, [], prev=other), RR.R_SAME)
        fewer = dict(brief_of(DESIGN))
        fewer["inputs"] = fewer["inputs"][:-1]
        self.check(decide(DESIGN, [], prev=fewer), RR.R_SAME)

    def test_a_moved_base_runs(self):
        self.check(decide(DESIGN, [], base="c" * 40), RR.R_BASE)
        self.check(decide(DESIGN, [], base=None), RR.R_BASE)

    def test_unknown_changes_run(self):
        self.check(decide(DESIGN, None), RR.R_CHANGES_UNKNOWN)

    def test_a_review_with_outputs_or_an_unknown_engine_input_runs(self):
        self.check(decide(QA, []), RR.R_OUTPUTS)
        odd = PR.Step({"id": "review-design", "role": "tech-lead", "inputs": ["in:review.diff", "in:failure-summary.md"],
                       "outputs": [], "checks": ["design-conformance"]})
        self.assertIsNone(RR.compared_in_files(odd, odd.checks))
        self.check(decide(odd, [], in_now={}, in_prev={}), RR.R_UNKNOWN_IN)


class MarkReused(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(FIX, "procedure", "feature-42.procedure.json"), encoding="utf-8") as f:
            raw = json.load(f)
        for s in raw["steps"]:
            if s["id"] in ("review", "review-tests"):
                s["outputs"] = []
        self.proc = PR.Procedure(raw)
        self.state = store.new_state(42, 1, self.proc.step_ids, H0)
        for s in self.state["steps"]:
            if self.proc.index(s["id"]) < self.proc.index("review"):
                s["status"] = "done"
        self.review = next(s for s in self.state["steps"] if s["id"] == "review")

    def test_the_review_goes_done_at_the_new_head_without_an_attempt(self):
        self.review.update(latest_attempt=1, start_head=H1, output_format_retries=1)
        totals = json.dumps(self.state.get("totals"))
        events = SM.mark_reused(self.state, self.proc, "review", H2)
        self.assertEqual((self.review["status"], self.review["start_head"], self.review["latest_attempt"]),
                         ("done", H2, 1))
        self.assertEqual(self.review["output_format_retries"], 0)
        self.assertEqual(json.dumps(self.state.get("totals")), totals)          # no attempt counted
        self.assertEqual([e for e, _ in events], ["status"])
        self.assertEqual((events[0][1]["from"], events[0][1]["to"]), ("pending", "done"))
        self.assertEqual(SM.next_runnable(self.state, self.proc), "review-tests")

    def test_refused_without_a_previous_attempt_or_out_of_order(self):
        with self.assertRaises(SM.StateError):
            SM.mark_reused(self.state, self.proc, "review", H2)                   # never ran
        self.review["latest_attempt"] = 1
        nxt = next(s for s in self.state["steps"] if s["id"] == "review-tests")
        nxt["latest_attempt"] = 1
        with self.assertRaises(SM.StateError):
            SM.mark_reused(self.state, self.proc, "review-tests", H2)             # review is first
        with self.assertRaises(SM.StateError):
            SM.mark_reused(self.state, self.proc, "test", H2)                     # not a review


if __name__ == "__main__":
    unittest.main()
