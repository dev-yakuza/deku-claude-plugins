"""1.2.0 R9 (plan-4-5 §3.1, the R9 row) — the blocker kinds, split out of `other`.

word_app's roles stopped `blocked_by.kind: other` 12 times in 6 Issues (evolve #33's proposal box): a frozen test
against the AC, a procedure check against the work (rule conflicts), a file too large to Read (a tool), a missing
input. R9 records the kind — the output format only; how the engine acts on a blocker does not change (direction 3-E):

  Schemas   every result schema (work, review, their stage-3 forms) and the leader input take exactly
            codes.BlockedKind, and an optional `category` string — never required (a role text of before sends none)
  Frame     the role-text-v2 common frame (frames/v2/common.md) names every kind and asks `other` for its category;
            the frame of before is not touched
  Leader    the leader input carries the role's category as written (cut like the note), and nothing when none
  Metrics   data/measure/stop-classes.json gives every kind a class (test_measure: the keys)
"""

import os
import re
import tempfile
import unittest

from gxengine import codes, instructions, schema
from tests import test_leader as TL             # the module, not its TestCase classes (they would run here too)

RESULT_SCHEMAS = ("result-work", "result-review", "result-work-s3", "result-review-s3")
NEW = ("missing-input-file", "rule-conflict", "tool-missing", "out-of-scope")


def _read(rel):
    with open(os.path.join(instructions.DATA_DIR, rel), encoding="utf-8") as f:
        return f.read()


def _leader_blocked(s):
    return (s["properties"]["stopped"]["anyOf"][1]["properties"]["blocked"]["anyOf"][1]
            if "stopped" in s["properties"] else None)


class Schemas(unittest.TestCase):
    def test_every_result_schema_takes_the_kinds_and_an_optional_category(self):
        self.assertTrue(set(NEW) < set(codes.BlockedKind.values()))
        for name in RESULT_SCHEMAS:
            b = schema.load_schema(name)["properties"]["blocked_by"]
            with self.subTest(name=name):
                self.assertEqual(b["properties"]["kind"]["enum"], list(codes.BlockedKind.values()))
                self.assertEqual(b["properties"]["category"]["type"], "string")
                self.assertEqual(b["required"], ["kind", "note"])

    def test_the_leader_input_takes_them_too(self):
        text = _read(os.path.join("..", "schemas", "leader-input.schema.json"))
        enums = re.findall(r'"blocked": \{.*?"kind": \{"enum": (\[[^\]]*\])\}, "note": \{"type": "string"\}, '
                           r'"category": \{"type": "string"', text, re.S)
        self.assertEqual(len(enums), 1, "the leader input's blocked object")
        self.assertEqual(enums[0], "[" + ", ".join(f'"{k}"' for k in codes.BlockedKind.values()) + "]")


class Frame(unittest.TestCase):
    def test_the_v2_common_frame_names_every_kind_and_the_category(self):
        v2 = _read("frames/v2/common.md")
        for kind in codes.BlockedKind.values():
            self.assertIn(f"`{kind}` (", v2.replace("`other` with", "`other` ("), kind)
        self.assertIn("`other` with `category`, a short name of the cause, when none fits", v2)

    def test_only_rule_7_differs_and_the_frame_of_before_is_untouched(self):
        old, v2 = _read("frames/common.md").split("\n"), _read("frames/v2/common.md").split("\n")
        self.assertEqual(len(old), len(v2))
        self.assertEqual([i for i, (a, b) in enumerate(zip(old, v2)) if a != b], [10])
        self.assertIn("(`missing-input`, `ambiguous`, `env`, `other`)", old[10])
        self.assertFalse(any(k in "\n".join(old) for k in NEW))


class Leader(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def build(self, w, step):
        return TL.LeaderInput.build(self, w, TL.SR.BLOCKED.value, "leader", step)

    def test_the_role_s_category_reaches_the_leader_as_written(self):
        w = TL.blocked_world(self.tmp)
        w.write_role("design", 2, TL.work_result(status="blocked", blocked_by={
            "kind": "other", "note": "split needed", "category": "split"}))
        w.set("design", "needs_leader", attempts=2)
        inp, _, _ = self.build(w, "design")
        schema.validate(inp, "leader-input")
        self.assertEqual(inp["stopped"]["blocked"], {"kind": "other", "note": "split needed", "category": "split"})
        w.write_role("design", 3, TL.work_result(status="blocked", blocked_by={"kind": "rule-conflict", "note": "x"}))
        w.set("design", "needs_leader", attempts=3)
        inp, _, _ = self.build(w, "design")
        schema.validate(inp, "leader-input")
        self.assertEqual(inp["stopped"]["blocked"], {"kind": "rule-conflict", "note": "x"})     # no category key


if __name__ == "__main__":
    unittest.main()
