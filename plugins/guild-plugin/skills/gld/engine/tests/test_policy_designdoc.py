"""1.2.0 R7: policy.designdoc — the sections of a design document (data/design/artifacts.json).

  class        what is checked
  Table        the two documents and their writing steps (data/steps ids), the always sections of plan-4-5 §3.1 R7,
               the decision values the step selection's `structure` field reads (stage-select.json); a bad table is a
               ValueError
  Asked        a conditional section is asked only when its condition is true for the analysis (unknown: not asked);
               explain() names exactly those
  Documents    the rows of the steps a procedure has, KeyError for an unknown id
  (whether a written document holds its sections: tests/test_design_format.py)

No LLM, no network, no git.
"""

import copy
import json
import os
import unittest
from unittest import mock

from gxengine.policy import designdoc as D, stages

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SKELETON = """# Skeleton — #42

## Specification
- AC #1: the list shows the saved words.

## Technical direction
The repository's repository pattern.

## Decisions
- one table, not two — the query stays simple; dropped: a cache table.

## Files and boundaries
- lib/words/word_repository.dart holds the query.

## Structure fit
The list screen already reads through the repository; the place fits.

Decision: as-is
"""

DIAGNOSIS = """# Diagnosis

## Reproduction
test/a_test.dart

## Root cause
x

## Blast radius
y

## Structure fit
Decision: debt — three callers copy the guard; a rewrite is #77's.
"""


def skeleton():
    return D.document("skeleton")


class Table(unittest.TestCase):
    def test_documents_and_steps(self):
        t = D.table()
        self.assertEqual([(d["id"], d["step"], d["file"]) for d in t["documents"]],
                         [("skeleton", "design", "skeleton.md"), ("diagnosis", "diagnose", "diagnosis.md")])
        for d in t["documents"]:
            self.assertTrue(os.path.isfile(os.path.join(ENGINE, "data", "steps", d["step"] + ".json")), d["step"])

    def test_always_sections(self):
        always = {d["id"]: [s["titles"][0] for s in d["sections"] if "when" not in s] for d in D.table()["documents"]}
        self.assertEqual(always, {
            "skeleton": ["Specification", "Technical direction", "Decisions", "Files and boundaries", "Structure fit"],
            "diagnosis": ["Reproduction", "Root cause", "Blast radius", "Structure fit"]})

    def test_decision_values_are_the_step_selections(self):
        """review-design-size keeps review-design on `structure` ∈ {tidy-first, separate-issue}: values of this table."""
        self.assertEqual(list(D.table()["decision"]["values"]), ["as-is", "tidy-first", "separate-issue", "debt"])
        rule = next(r for r in stages.table()["rules"] if r["id"] == "review-design-size")
        named = [c["in"] for c in rule["keep_if"]["any"] if c.get("field") == "structure"]
        self.assertEqual(len(named), 1)
        self.assertLessEqual(set(named[0]), set(D.table()["decision"]["values"]))

    def test_bad_tables(self):
        with open(D.TABLE_FILE, encoding="utf-8") as fh:
            good = json.load(fh)
        bad = []
        t = copy.deepcopy(good); t["format"] = 2; bad.append(t)                                         # noqa: E702
        t = copy.deepcopy(good); t["decision"]["values"]["Bad"] = {"why": "x"}; bad.append(t)           # noqa: E702
        t = copy.deepcopy(good); t["documents"][1]["id"] = "skeleton"; bad.append(t)                    # noqa: E702
        t = copy.deepcopy(good); t["documents"][0]["file"] = "../x.md"; bad.append(t)                   # noqa: E702
        t = copy.deepcopy(good); t["documents"][0]["sections"][1]["id"] = "spec"; bad.append(t)         # noqa: E702
        t = copy.deepcopy(good); t["documents"][0]["sections"][0]["titles"] = []; bad.append(t)         # noqa: E702
        t = copy.deepcopy(good); t["documents"][0]["sections"][6]["when"] = {"field": "size"}           # noqa: E702
        bad.append(t)
        for i, t in enumerate(bad):
            with self.subTest(i):
                with self.assertRaises(ValueError):
                    D._check(t)


class Asked(unittest.TestCase):
    def asked(self, analysis):
        return [s["id"] for s in D.sections(skeleton(), analysis) if s["asked"]]

    def test_unknown_asks_the_always_ones(self):
        base = ["spec", "direction", "decisions", "files", "structure-fit"]
        self.assertEqual(self.asked(None), base)
        self.assertEqual(self.asked({"size": "small"}), base)
        self.assertEqual(self.asked({"size": "medium"}), base + ["interfaces"])
        self.assertEqual(self.asked({"size": "large", "surfaces": ["ui"]}),
                         base + ["components", "interfaces", "ui-ux"])
        self.assertEqual(self.asked({"size": "small", "risk_kinds": ["data-migration"]}), base + ["contracts"])
        self.assertEqual(self.asked({"size": "small", "surfaces": ["flow", "api"]}), base + ["ui-ux", "contracts"])

    def test_explain(self):
        self.assertEqual(D.explain("skeleton", {"size": "small"}), "")
        self.assertEqual(D.explain("skeleton", None), "")
        text = D.explain("skeleton", {"size": "medium", "surfaces": ["flow"]})
        self.assertEqual([x.split("`")[1] for x in text.splitlines()], ["## Interfaces", "## UI and UX"])
        self.assertTrue(all(x.startswith("- `## ") and x.endswith(".") for x in text.splitlines()), text)
        self.assertTrue(text.endswith(".\n"))
        self.assertNotIn("Structure fit", text)


class Documents(unittest.TestCase):
    def test_documents(self):
        self.assertEqual([d["id"] for d in D.documents(["analyze", "design", "implement"])], ["skeleton"])
        self.assertEqual([d["id"] for d in D.documents(["analyze", "diagnose"])], ["diagnosis"])
        self.assertEqual(D.documents(["analyze"]), [])
        with self.assertRaises(KeyError):
            D.document("nothing")


class ReadOnce(unittest.TestCase):
    def test_table_read_once(self):
        D.table()
        with mock.patch("builtins.open", side_effect=AssertionError("read again")):
            D.table()


if __name__ == "__main__":
    unittest.main()
