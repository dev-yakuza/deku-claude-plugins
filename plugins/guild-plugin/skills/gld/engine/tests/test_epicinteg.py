"""1.1.0 E5 — the epic's integration check (epicinteg.run_check) with a double for the two judge sessions."""

import os
import tempfile
import unittest

from gxengine import epicinteg, paths as pathsmod, schema

REQ = {"repo": "acme/app", "parent": 500, "attempt": 1, "default_branch": "main", "sha": "a" * 40,
       "issue": {"title": "Export", "body": "- [ ] AC1 export csv\n- [ ] AC2 export json\n"},
       "children": [{"issue": 11, "outcome": "closed", "merged": True, "pr": 911, "siblings": []},
                    {"issue": 12, "outcome": "closed", "merged": True, "pr": 912, "siblings": [11]}],
       "bodies": {11: "Parent Issue: #500\ncsv", 12: "Parent Issue: #500\nDepends on: #11\njson"}}

REVIEW = {"rows": [{"ac": "AC1 export csv", "children": [11], "status": "met", "evidence": "the csv writer"},
                   {"ac": "AC2 export json", "children": [12], "status": "met", "evidence": "the json writer"}],
          "seams": [], "gaps": [], "note": ""}
GAP_REVIEW = {"rows": [{"ac": "AC1 export csv", "children": [11], "status": "met", "evidence": "the csv writer"},
                       {"ac": "AC2 export json", "children": [12], "status": "gap", "evidence": "no writer"}],
              "seams": ["#12 calls the old csv helper"],
              "gaps": [{"key": "json-writer", "title": "JSON writer", "body": "write json", "depends": [12]}], "note": ""}


class Seats:
    """run_seat double: answers[seat] = list of {end, structured, cost_usd, boundary_ok} per call."""

    def __init__(self, **answers):
        self.answers, self.calls = {k: list(v) for k, v in answers.items()}, []

    def __call__(self, seat, n, instruction_fn, system_prompt_text, schema_obj, input_text):
        self.calls.append((seat, n, instruction_fn("/in"), schema_obj, input_text))
        seq = self.answers[seat.replace("-", "_")]
        got = seq.pop(0) if len(seq) > 1 else seq[0]
        return dict({"end": "completed", "cost_usd": 0.5, "boundary_ok": True}, **got)


def ok(structured, **over):
    return dict({"structured": structured}, **over)


class Check(unittest.TestCase):
    def test_pass(self):
        seats = Seats(tech_lead=[ok(REVIEW)], leader=[ok({"verdict": "pass", "reason": "all met", "recommendation": None})])
        got = epicinteg.run_check(REQ, seats)
        self.assertEqual((got["verdict"], got["failed"], got["cost_usd"]), ("pass", None, 1.0))
        self.assertEqual([c[0] for c in seats.calls], ["tech-lead", "leader"])
        self.assertIn("integration-input.json", seats.calls[0][2])
        self.assertIn('"body": "Parent Issue: #500\\ncsv"', seats.calls[0][4])
        self.assertIn('"review"', seats.calls[1][4])                    # the leader reads the review
        self.assertEqual(seats.calls[0][3]["properties"]["rows"]["items"]["properties"]["children"]["items"]["enum"],
                         [11, 12])

    def test_gap_keeps_the_gaps_and_a_pass_drops_them(self):
        seats = Seats(tech_lead=[ok(GAP_REVIEW)], leader=[ok({"verdict": "gap", "reason": "AC2", "recommendation": "do it"})])
        got = epicinteg.run_check(REQ, seats)
        self.assertEqual((got["verdict"], got["recommendation"]), ("gap", "do it"))
        self.assertEqual([g["key"] for g in got["gaps"]], ["json-writer"])
        seats = Seats(tech_lead=[ok(GAP_REVIEW)], leader=[ok({"verdict": "pass", "reason": "AC2 not asked", "recommendation": None})])
        self.assertEqual(epicinteg.run_check(REQ, seats)["gaps"], [])

    def test_a_refused_review_is_asked_again_once(self):
        bad = dict(REVIEW, rows=[dict(REVIEW["rows"][0], children=[99])])
        seats = Seats(tech_lead=[ok(bad), ok(REVIEW)], leader=[ok({"verdict": "pass", "reason": "r", "recommendation": None})])
        self.assertEqual(epicinteg.run_check(REQ, seats)["verdict"], "pass")
        self.assertIn("previous answer was refused", seats.calls[1][2])
        seats = Seats(tech_lead=[ok(bad)], leader=[ok({"verdict": "pass", "reason": "r", "recommendation": None})])
        got = epicinteg.run_check(REQ, seats)
        self.assertEqual((got["verdict"], got["failed"]), (None, "format"))

    def test_review_rules(self):
        inp = epicinteg.build_input(REQ)
        self.assertEqual(epicinteg.check_review(REVIEW, inp), [])
        no_gap = dict(GAP_REVIEW, gaps=[])
        self.assertEqual([c for c, _ in epicinteg.check_review(no_gap, inp)], ["gap"])
        twice = dict(GAP_REVIEW, gaps=GAP_REVIEW["gaps"] * 2)
        self.assertIn("two gaps with one key", " ".join(d for _, d in epicinteg.check_review(twice, inp)))
        self.assertEqual([c for c, _ in epicinteg.check_review(dict(REVIEW, rows=[]), inp)], ["rows"])
        self.assertEqual(epicinteg.check_verdict({"verdict": "maybe", "reason": "x"})[0][0], "verdict")

    def test_failures_give_no_verdict(self):
        for answer, code in (({"end": "budget"}, "session"), ({"boundary_ok": False}, "boundary")):
            with self.subTest(code=code):
                seats = Seats(tech_lead=[ok(REVIEW, **answer)], leader=[ok({})])
                got = epicinteg.run_check(REQ, seats)
                self.assertEqual((got["verdict"], got["failed"]), (None, code))
        got = epicinteg.run_check(REQ, Seats(tech_lead=[ok(REVIEW)], leader=[ok({})]), max_usd=0.5)
        self.assertEqual(got["failed"], "budget")

        def broken(*a):
            raise OSError("no render")
        self.assertEqual(epicinteg.run_check(REQ, broken)["failed"], "session-start")

    def test_the_schemas_and_task_texts(self):
        for seat in (epicinteg.TECH_LEAD, epicinteg.LEADER):
            self.assertTrue(epicinteg.system_prompt(seat))
            self.assertIn("Write nothing", epicinteg.instruction(seat, epicinteg.build_input(REQ), in_dir="/in", session=1))
        schema.check_schema(epicinteg.review_schema(epicinteg.build_input(REQ)))
        schema.check_schema(epicinteg.verdict_schema())

    def test_no_canary_record_is_a_session_start_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.realpath(tmp)

            class Git:
                def main_context(self, checkout, base_env=None):
                    return "ctx"

                def fetch_branches(self, ctx, names):
                    return {n: "b" * 40 for n in names}
            check = epicinteg.make_check(checkout=home, environ={"HOME": home}, plugin_root=home, config_raw={},
                                         cli_version=lambda *a: "2.0.0", git=Git())
            got = check(dict(REQ, paths=pathsmod.EnginePaths(home, "acme/app", 500), out=None))
        self.assertEqual((got["verdict"], got["failed"]), (None, "session-start"))
        self.assertIn("canary", got["note"])


if __name__ == "__main__":
    unittest.main()
