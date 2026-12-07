"""1.2.0 R8b: the `## Methods` section of analysis.md (acparse.parse_analysis `methods`) — read only when the caller
gives policy.methods' {id: kind}; off, the parse of before."""

import unittest

from gxengine import acparse
from gxengine.policy import methods

HEAD = ("# Analysis — #7\ntype: feature\nsize: small\nrisk: low\nsplit: none\nprerequisite: none\nsafety_net: none\n\n"
        "## Acceptance criteria\n\n- AC #1: it works\n\n## Requirement map\n\n| requirement | AC |\n|---|---|\n"
        "| it works | AC #1 |\n")
IDS = {m["id"]: kind for kind, t in methods.table().items() for m in t["methods"]}


def parse(section, **kw):
    return acparse.parse_analysis(HEAD + section, stage=3, methods=IDS, **kw)


class Off(unittest.TestCase):

    def test_off_has_no_key_and_reads_no_section(self):
        an = acparse.parse_analysis(HEAD + "\n## Methods\n\nanything at all\n", stage=3)
        self.assertNotIn("methods", an)

    def test_stage_2_refused(self):
        with self.assertRaises(ValueError):
            acparse.parse_analysis(HEAD, stage=2, methods=IDS)


class On(unittest.TestCase):

    def test_absent_is_none(self):
        self.assertIsNone(parse("")["methods"])

    def test_items(self):
        an = parse("\n## Methods\n\n- `golden`: the screens have goldens\n- state-transition — a flow of\n"
                   "  three screens\n")
        self.assertEqual(an["methods"], [
            {"id": "golden", "kind": "test", "why": "the screens have goldens"},
            {"id": "state-transition", "kind": "design", "why": "a flow of three screens"}])

    def test_korean_heading(self):
        self.assertEqual(parse("\n## 방법\n\n- tdd: 기본\n")["methods"][0]["id"], "tdd")

    def test_refusals(self):
        for section, what in (
                ("\n## Methods\n\n- goldn: x\n", "the method one of"),
                ("\n## Methods\n\n- tdd: x\n- golden: y\n", "one method per kind"),
                ("\n## Methods\n\n- golden:\n", "has no why"),
                ("\n## Methods\n\nwe use goldens\n", "list items"),
                ("\n## Methods\n\n", "names no method"),
                ("\n## Methods\n\n- tdd: x\n\n## Methods\n\n- repro-first: y\n", "twice")):
            with self.subTest(section=section):
                with self.assertRaises(acparse.AcError) as e:
                    parse(section)
                self.assertIn(what, e.exception.message)

    def test_check_format_passes_it(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "docs", "specs", "7"))
            with open(os.path.join(d, "docs", "specs", "7", "analysis.md"), "w", encoding="utf-8") as f:
                f.write(HEAD + "\n## Methods\n\n- nope: x\n")
            self.assertEqual(acparse.check_format(d, 7, stage=3)[0], acparse.EXIT_PASS)
            self.assertEqual(acparse.check_format(d, 7, stage=3, methods=IDS)[0], acparse.EXIT_FAIL)


if __name__ == "__main__":
    unittest.main()
