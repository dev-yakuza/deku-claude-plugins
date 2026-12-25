"""Stage-4 role texts (VB9): the mutation declaration (developer) and the mutation facts (done-gate leader).

Additions only, read from engine stage 4 (H23); the example in the developer's text is a valid declaration
and the leader's text names every status and refusal code the engine can write.
"""

import json
import re
import unittest

from gxengine import codes, defaults, instructions, schema


def work(stage):
    return instructions.frame("work", "developer", "work", stage)


class Texts(unittest.TestCase):
    def test_below_stage_4_nothing_is_added(self):
        for stage in (1, 2, 3):
            self.assertNotIn(defaults.MUTATIONS_NAME, work(stage))
            self.assertNotIn("killed", instructions.leader_task_text("done-gate", stage) if stage >= 2 else "")
        self.assertTrue(work(4).startswith(work(3).rstrip("\n")))
        self.assertTrue(instructions.leader_task_text("done-gate", 4).startswith(
            instructions.leader_task_text("done-gate", 3).rstrip("\n")))

    def test_only_the_developer_gets_it(self):
        self.assertNotIn(defaults.MUTATIONS_NAME, instructions.frame("review", "auditor", "judge", 4))

    def test_the_example_is_a_valid_declaration(self):
        line = [x for x in work(4).splitlines() if x.strip().startswith('`{"format"')][0]
        obj = json.loads(line.strip().strip("`"))
        schema.validate(obj, "mutations")

    def test_the_numbers_are_the_engines(self):
        self.assertIn(f"At most {defaults.MUTATIONS_MAX} entries", work(4))

    def test_the_leader_knows_every_code(self):
        text = instructions.leader_task_text("done-gate", 4).split("Mutation facts and commit messages")[1]
        for code in codes.MutationStatus.values() + codes.MutationRefusal.values():
            self.assertIn(code, text)
        self.assertIn("done_gate.commits", text)
        self.assertIn("evidence", text)

    def test_f1_risk_kinds_are_told_from_stage_4(self):
        """1.1.6 (F1): analyze writes `risk_kinds`, the plan-gate leader plans a high risk without a human kind."""
        an, an3 = instructions.task_text("analyze", 4), instructions.task_text("analyze", 3)
        switched = {codes.RiskKind.ADDITIVE_SCHEMA.value}    # 1.5.7 D2 P1b: told only with features.additive-schema
        for kind in codes.RiskKind.values():
            if kind in switched:
                self.assertNotIn(f"`{kind}`", an)
                self.assertIn(f"`{kind}`", instructions.task_text("analyze", 4, switches=("additive-schema",)))
                continue
            self.assertIn(f"`{kind}`", an)
        self.assertNotIn("risk_kinds", an3)
        self.assertIn("stacked on", an)
        pg = instructions.leader_task_text("plan-gate", 4)
        self.assertNotIn("risk_kinds", instructions.leader_task_text("plan-gate", 3))
        risk = pg.split("**Risk** (1.1.6)")[1]
        for kind in codes.HUMAN_RISK_KINDS - switched:
            self.assertIn(f"`{kind}`", risk)
        on = instructions.leader_task_text("plan-gate", 4, switches=("additive-schema",)).split("**Risk** (1.1.6)")[1]
        self.assertIn("`additive-schema`", on)
        self.assertNotIn("`additive-schema`", risk)
        self.assertIn("rerun analyze", risk)

    def test_f11_every_work_step_knows_an_allowance(self):
        """1.1.6 (F11, jli #274: the safety-net step reverted an allowed removal): the work frame names the leader's
        and the human's allowance and the variable; the safety-net task has the exception to "never change"."""
        allowed = work(4).split("**Allowed test files** (1.1.6)")[1]
        for must in ("by the leader", "by a human", "GLD_ALLOWED_TEST_CHANGES", "never delete, rename or move the file",
                     "Never revert an allowed change"):
            self.assertIn(must, allowed)
        self.assertNotIn("GLD_ALLOWED_TEST_CHANGES", work(3))
        net4, net3 = instructions.task_text("safety-net", 4), instructions.task_text("safety-net", 3)
        self.assertTrue(net4.startswith(net3.rstrip("\n")))
        self.assertIn("GLD_ALLOWED_TEST_CHANGES", net4[len(net3.rstrip("\n")):])
        self.assertIn("never restore what an earlier attempt removed", net4)

    def test_f3_f9_the_leader_texts_say_what_an_allowance_covers(self):
        for sit in ("plan-gate", "done-gate"):
            text = instructions.leader_task_text(sit, 4)
            self.assertIn("a plan gate before any developer step ran offers `issue-requires` only", text)
            self.assertIn("golden, a test or CI configuration or a runner file", text)
            self.assertIn("No allowance covers deleting a whole base file — a test, a golden or any other "
                          "verification file", text)          # 1.4.3 (word_app #2149): not the test file alone
        self.assertIn("At the done gate use it only with `rerun`", instructions.leader_task_text("done-gate", 4))
        an = instructions.task_text("analyze", 4)
        self.assertIn("**Configuration and CI are `feature`** (1.1.6)", an)

    def test_no_control_file_or_secret_path_is_named_as_a_place_to_write(self):
        text = work(4)[len(work(3).rstrip("\n")):]
        self.assertFalse(re.search(r"\.claude|CLAUDE\.md|procedure\.yaml", text))


if __name__ == "__main__":
    unittest.main()
