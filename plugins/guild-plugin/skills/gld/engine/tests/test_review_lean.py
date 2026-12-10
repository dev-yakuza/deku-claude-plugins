"""1.4.1 lean ③: features.review-lean (design/guild/24-redesign/v141/lean-design.md §③).

Texts    policy.lean.expand fills {{review-lean:<key>}} from data/policy/review-lean.json: on with the switch among a
         text's switches, else empty — the audit task (both editions) reads as before, byte for byte, off.
Copies   the engine's paragraph names the same four shapes and the same evidence / shortcut rules as the
         conversation copies' `guild:lean-axis` block (commands/review.md Step 2.5, _execute_spine.md 3.5a — the
         two are held identical by tests/prompt_structure_test.sh 2b).
Driver   driver._text_switches carries it from stage 3 with the base commit's switch on.
"""
import os
import unittest

from gxengine import driver, features, instructions
from gxengine.policy import lean
from tests.test_test_change_switch import env_of

LEAN = lean.SWITCH
HEAD = "**Lean — a third axis.**"
REVIEW_MD = os.path.join(os.path.dirname(instructions.DATA_DIR), os.pardir, "commands", "review.md")


class Texts(unittest.TestCase):
    def test_off_is_the_text_of_before_and_on_ends_with_the_paragraph(self):
        for rel in ("tasks/review-audit.md", "tasks/v2/review-audit.md"):
            with self.subTest(rel=rel):
                raw = instructions._read_data(rel)
                self.assertEqual(raw.count("{{review-lean:audit}}"), 1)
                off = instructions._read_text(rel)
                self.assertNotIn("{{review-lean:", off)
                self.assertNotIn(HEAD, off)
                on = instructions._read_text(rel, (LEAN,))
                self.assertTrue(on.rstrip().endswith(lean.table()["texts"]["audit"]["on"].rstrip()))
                self.assertEqual(on.replace(lean.table()["texts"]["audit"]["on"], ""), off)
        for stage in (3, 4):
            with self.subTest(stage=stage):
                self.assertIn(HEAD, instructions.task_text("review-audit", stage, (LEAN,)))
                self.assertNotIn(HEAD, instructions.task_text("review-audit", stage))
                self.assertIn(HEAD, instructions.task_text("review-audit", stage, (instructions.ROLE_TEXT_V2, LEAN)))

    def test_no_other_text_holds_it(self):
        for root, _dirs, files in os.walk(instructions.DATA_DIR):
            for f in files:
                if f.endswith(".md"):
                    rel = os.path.relpath(os.path.join(root, f), instructions.DATA_DIR)
                    with self.subTest(rel=rel):
                        self.assertEqual("{{review-lean:" in instructions._read_data(rel),
                                         rel in ("tasks/review-audit.md", os.path.join("tasks", "v2", "review-audit.md")))

    def test_an_unknown_key_is_refused(self):
        with self.assertRaises(ValueError):
            lean.expand("{{review-lean:nothing}}", (LEAN,))
        self.assertEqual(lean.expand("no token", (LEAN,)), "no token")


class Copies(unittest.TestCase):
    """The engine's paragraph and the conversation block say the same rule."""

    SAME = ("dead code, or an option or setting nothing", "a new helper doing what this repository already has",
            "a new dependency for what the standard library, the platform or",
            "near-copies", "diff adds — never code it leaves as it was", "no such evidence, no",
            "`shortcut: <limit>, <when to revisit>` is a", "decision, not a finding")

    def test_the_same_shapes(self):
        engine = " ".join(lean.table()["texts"]["audit"]["on"].split())
        with open(REVIEW_MD, encoding="utf-8") as f:
            text = f.read()
        block = text[text.index("<!-- guild:lean-axis -->"):text.index("<!-- /guild:lean-axis -->")]
        convo = " ".join(line.lstrip(" >") for line in block.splitlines()[1:])
        for phrase in self.SAME:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, engine)
                self.assertIn(phrase, convo)


class Driver(unittest.TestCase):
    def test_in_effect_from_stage_3_with_the_switch(self):
        for feats, stage, on in (({LEAN: True}, 4, True), ({LEAN: True}, 3, True), ({LEAN: True}, 2, False),
                                 ({LEAN: False}, 4, False), (None, 4, False)):
            with self.subTest(features=feats, stage=stage):
                sw = driver._text_switches(env_of(feats, stage, pin=False))
                self.assertEqual(LEAN in sw, on)
                if on:
                    self.assertEqual(sw[-1], LEAN)

    def test_off_by_default(self):
        self.assertIs(features.enabled(None, LEAN), False)


if __name__ == "__main__":
    unittest.main()
