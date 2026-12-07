"""1.2.0 W0 (ops/v120-d1r-report.md, the coordinator's decision of 12-05): replay accepts a recorded result of an
earlier engine that lacks only fields a later engine made required (replay.LATER_REQUIRED) — they take the value their
engine assumed, the plan, replay.json and compare name them."""
import unittest

from gxengine import replay

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["answer", "note", "allow_test_changes"],
          "properties": {"answer": {"enum": ["plan", "escalate"]}, "note": {"type": "string"},
                         "allow_test_changes": {"type": ["array", "null"], "items": {"type": "object"}}}}


class Fill(unittest.TestCase):
    def test_a_later_required_field_alone_is_filled(self):
        self.assertEqual(replay.fill_later_required(replay.KIND_LEADER, {"answer": "plan", "note": "n"}, SCHEMA),
                         {"allow_test_changes": None})

    def test_anything_else_still_does_not_fit(self):
        for result in ({"answer": "plan"},                                       # another field missing
                       {"answer": "nope", "note": "n"},                          # a value off the schema
                       {"answer": "plan", "note": "n", "extra": 1},              # a field the schema does not have
                       None):
            with self.subTest(result=result):
                self.assertIsNone(replay.fill_later_required(replay.KIND_LEADER, result, SCHEMA))

    def test_a_fitting_result_and_the_role_kinds(self):
        whole = {"answer": "plan", "note": "n", "allow_test_changes": []}
        self.assertEqual(replay.fill_later_required(replay.KIND_LEADER, whole, SCHEMA), {})
        self.assertIsNone(replay.fill_later_required(replay.KIND_JUDGE, {"answer": "plan", "note": "n"}, SCHEMA))
        self.assertIsNone(replay.fill_later_required(None, {"answer": "plan", "note": "n"}, SCHEMA))

    def test_the_table(self):
        self.assertEqual(replay.LATER_REQUIRED, {replay.KIND_LEADER: {"allow_test_changes": ("1.1.3", None)}})

    def test_the_notes(self):
        self.assertEqual(replay._filled_note({}), "")
        self.assertEqual(replay._filled_note({"b": None, "a": 1}), " (채움: a, b)")
        self.assertIn("filled", replay.Rebuilt().to_json())


    def test_compare_names_the_filled_session(self):
        rj = {"kind": replay.KIND_LEADER, "step": "plan", "status": "done", "original_result": {"answer": "plan"},
              "result": {"answer": "plan"}, "original_outputs_text": {}, "outputs_text": {}, "source_brief": None,
              "source_facts": None, "filled": {"allow_test_changes": None}, "original": {}}
        rows = replay._rows_vs_original({"r/x#1/runs/plan/1": rj})
        self.assertEqual(rows[0]["filled"], {"allow_test_changes": None})
        rep = {"run": "r", "variant": "none", "groups": {"run-vs-original": {
            "aggregate": replay.aggregate(rows), "by_kind": {}, "by_step": {}, "sessions": rows}}}
        rep["pass"] = replay.passes(rep)
        self.assertIn("| r/x#1/runs/plan/1 (채움: allow_test_changes) | plan → plan | 예 |",
                      replay.compare_markdown(rep))


if __name__ == "__main__":
    unittest.main()
