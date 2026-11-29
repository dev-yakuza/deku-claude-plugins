"""jli #224 (1.0.3): a rerun answer keeps the findings of a return that was not worked off, the brief of the
rerun names that return, and a returned work step is told which later steps' work is still on the branch."""

import unittest
from types import SimpleNamespace
from unittest import mock

from gxengine import driver, instructions, ladder, lifecycle, schema

SR_STOP = {"reason": "infra-stop", "step": "reproduce", "attempt": 2}


def env_of(**steps):
    return SimpleNamespace(state={"steps": [dict(id=k, **v) for k, v in steps.items()]},
                           units=SimpleNamespace(ladder=ladder), returned={}, stage=3, paths=None)


class RerunKeepsTheUnworkedReturn(unittest.TestCase):
    def test_224_human_rerun_after_an_infra_stop_keeps_the_review_findings(self):
        env = env_of(reproduce={"status": "running", "latest_attempt": 2, "returns": 1,
                                "return_sources": [{"step": "review-tests", "attempt": 1, "cause": "on-fail"}]})
        driver._count_rerun(env, SR_STOP, "reproduce", "running", [("reproduce", 2)], lifecycle.HUMAN)
        s = env.state["steps"][0]
        self.assertEqual(s["returns"], 2)
        self.assertEqual(s["return_sources"], [{"step": "review-tests", "attempt": 1, "cause": "on-fail"},
                                               {"step": "reproduce", "attempt": 2, "cause": "human-rerun"}])

    def test_a_worked_off_return_is_not_carried(self):
        env = env_of(reproduce={"status": "failed", "latest_attempt": 3, "returns": 1})   # done since: popped
        driver._count_rerun(env, SR_STOP, "reproduce", "failed", [("reproduce", 3)], lifecycle.LEADER)
        self.assertEqual(env.state["steps"][0]["return_sources"],
                         [{"step": "reproduce", "attempt": 3, "cause": "leader-rerun"}])

    def test_the_same_source_is_not_listed_twice(self):
        env = env_of(fix={"status": "failed", "latest_attempt": 1, "returns": 1,
                          "return_sources": [{"step": "fix", "attempt": 1, "cause": "on-fail"}]})
        driver._count_rerun(env, {"reason": "x", "step": "fix", "attempt": 1}, "fix", "failed", [("fix", 1)],
                            lifecycle.HUMAN)
        self.assertEqual(env.state["steps"][0]["return_sources"], [{"step": "fix", "attempt": 1, "cause": "on-fail"}])

    def test_224_the_rerun_brief_names_the_unworked_return_not_the_attempt_being_briefed(self):
        sources = [{"step": "review-tests", "attempt": 1, "cause": "on-fail"},
                   {"step": "reproduce", "attempt": 2, "cause": "human-rerun"}]
        env = env_of(reproduce={"latest_attempt": 3, "return_sources": sources},
                     **{"review-tests": {"latest_attempt": 1}})
        outcome = {"outcome": {"code": "check-failed", "detail": "required-check-fail"}}
        with mock.patch.object(driver.store, "read_facts", return_value=outcome) as rf:
            r = driver._returned_from_state(env, "reproduce", "reproduce")
        rf.assert_called_once_with(None, "review-tests", 1)
        self.assertEqual((r["from_step"], r["from_attempt"], r["code"], r["detail"]),
                         ("review-tests", 1, "check-failed", "required-check-fail"))
        self.assertEqual(r["sources"], sources)

    def test_a_rerun_of_the_step_alone_names_its_stopped_attempt(self):
        env = env_of(reproduce={"latest_attempt": 3,
                                "return_sources": [{"step": "reproduce", "attempt": 2, "cause": "human-rerun"}]})
        with mock.patch.object(driver.store, "read_facts", return_value={"outcome": {"code": "infra", "detail": "api"}}):
            r = driver._returned_from_state(env, "reproduce", "reproduce")
        self.assertEqual((r["from_step"], r["from_attempt"], r["code"]), ("reproduce", 2, "infra"))


class LaterWorkInTheBrief(unittest.TestCase):
    FIELDS = {"issue": 42, "attempt": 3, "role": "developer", "role_class": "work", "inputs": [], "in_files": [],
              "outputs": ["**/*.test.tsx"], "checks": [], "rule_checks": [], "facts": {}, "returned": None}

    def test_224_the_re_entry_section_names_the_later_work(self):
        later = [{"step": "fix", "attempt": 1, "paths": ["apps/visa-home/src/components/search/SearchModal.tsx"]}]
        brief = {"format": 1, "issue": 42, "step": "reproduce", "attempt": 3, "kind": "role", "base_sha": "a" * 40,
                 "start_head": "b" * 40, "created_at": "2026-11-29T01:59:23Z",
                 "reentry": {"forward_only": True, "dirty_files": [], "later_work": later}}
        schema.validate(brief, "brief")
        text = self.re_entry({"forward_only": True, "dirty_files": [], "later_work": later})
        self.assertIn(instructions.LATER_WORK_HEAD, text)
        self.assertIn("- `fix` attempt 1: `apps/visa-home/src/components/search/SearchModal.tsx`", text)
        self.assertNotIn(instructions.LATER_WORK_HEAD, self.re_entry({"forward_only": True, "dirty_files": []}))

    def test_the_reproduce_task_says_a_returned_test_is_green_on_head(self):
        task = instructions._read_data("tasks/stage3/reproduce.md")
        self.assertIn("Coming back after `fix`", task)
        self.assertIn("never revert, reset or rewrite the fix", task)

    def re_entry(self, reentry):
        """The `### Re-entry` part of a stage-3 work instruction for these fields."""
        text = instructions.build_instruction(self.step(), dict(self.FIELDS, reentry=reentry), toolchain=None,
                                              stage=3)
        return text[text.index("### Re-entry"):]

    def step(self):
        from gxengine import procedure
        proc = procedure.Procedure({
            "format": 1, "issue": 42, "revision": 2, "origin": {"template": "bug", "version": "t", "start": "t"},
            "steps": [{"id": "reproduce", "role": "developer", "inputs": [], "outputs": ["**/*.test.tsx"],
                       "on_fail": {"back_to": "reproduce", "max": 2}}]})
        return proc.step("reproduce")


if __name__ == "__main__":
    unittest.main()
