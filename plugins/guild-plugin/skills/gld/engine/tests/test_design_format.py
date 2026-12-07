"""1.2.0 R7: the design-format run — data/steps/design-format.json + gxengine/steps/design_format.py.

  class        what is checked
  Contract     a hand-written run contract judged by steps/design_format, judgment 0, no `when` (no procedure names it
               until lane A puts it in the templates)
  CheckDocument  check_document: headings any level, numbered, in markup or Korean; fenced code and comments do not
               count, an unclosed fence fails; an asked section missing fails, one not asked does not; the one Decision
               line (missing, twice, unknown, debt without its reason), read in its own section only
  Judges       through contracts.run_checker on a worktree folder: the skeleton after design, the diagnosis after
               diagnose; the analysis asks for more sections; a missing / unreadable document or analysis; the
               structure decision in the summary; nothing to check without a document step before it; no worktree
               raises (the runner's infra, never a pass)

No LLM, no network, no git.
"""

import os
import shutil
import tempfile
import types
import unittest

from gxengine import codes, contracts as C
from gxengine.policy import designdoc as D
from gxengine.steps import design_format as F
from tests.test_policy_designdoc import DIAGNOSIS, SKELETON

ANALYSIS = """# Analysis — #42

type: feature
size: {size}
risk: low
split: none
prerequisite: none
safety_net: none

## Acceptance criteria

- AC #1: The list shows the saved words.

## Requirement map

| Issue requirement | AC |
|---|---|
| Show the saved words | AC #1 |
"""


class Proc:
    def __init__(self, ids):
        self.step_ids = list(ids)

    def index(self, step_id):
        return self.step_ids.index(step_id)


class Contract(unittest.TestCase):
    def test_the_contract(self):
        c = C.hand_written()["design-format"]
        self.assertEqual(c, {"format": 1, "id": "design-format", "kind": "run", "judgment": 0,
                             "checker": "design_format",
                             "when": {"features": ["role-text-v2", "stage-select"], "from_stage": 3,   # 1.2.0 L6
                                      "at": "after", "after": ["design", "diagnose"], "back_max": 2}})
        self.assertEqual(C.checker("design-format"), "design_format")


class CheckDocument(unittest.TestCase):
    def check(self, text, analysis=None, doc=None):
        return F.check_document(doc or D.document("skeleton"), text, analysis)

    def test_the_whole_skeleton(self):
        r = self.check(SKELETON)
        self.assertEqual((r["status"], r["missing"], r["decision"], r["problems"]), (F.OK, [], "as-is", []))
        self.assertEqual([s["id"] for s in r["sections"] if s["found"]],
                         ["spec", "direction", "decisions", "files", "structure-fit"])

    def test_heading_forms(self):
        text = (SKELETON.replace("## Specification", "### 1. **Specification**")
                .replace("## Technical direction", "## 기술 방향 (요약)")
                .replace("## Decisions", "## Decisions:"))
        self.assertEqual(self.check(text)["status"], F.OK)
        self.assertEqual(self.check(SKELETON.replace("## Decisions", "## Decisions made"))["missing"], ["Decisions"])

    def test_fenced_and_commented_headings_do_not_count(self):
        r = self.check(SKELETON.replace("## Decisions", "```\n## Decisions\n```"))
        self.assertEqual(r["missing"], ["Decisions"])
        r = self.check(SKELETON.replace("## Decisions", "<!--\n## Decisions\n-->"))
        self.assertEqual(r["missing"], ["Decisions"])
        r = self.check(SKELETON + "\n```\nopen\n")
        self.assertEqual(r["status"], F.FAILED)
        self.assertIn("never closed", r["problems"][0])

    def test_asked_sections(self):
        r = self.check(SKELETON, {"size": "medium"})
        self.assertEqual((r["status"], r["missing"]), (F.FAILED, ["Interfaces"]))
        self.assertIn("no `## Interfaces` section — the signatures", r["problems"][0])
        r = self.check(SKELETON + "\n## Interfaces\n- WordRepository.saved()\n", {"size": "medium"})
        self.assertEqual(r["status"], F.OK)
        r = self.check(SKELETON + "\n## UI and UX\nx\n", {"size": "small"})       # written, not asked: fine
        self.assertEqual(r["status"], F.OK)

    def test_decision_line(self):
        cases = {
            "Decision: as-is": ("as-is", []),
            "- **Decision**: `tidy-first` — split the widget first": ("tidy-first", []),
            "Decision: (3) separate-issue": ("separate-issue", []),
            "decision: Debt — the old parser stays; #88 replaces it": ("debt", []),
            "Decision: debt": ("debt", ["without its reason"]),
            "Decision: maybe": (None, ["is none of"]),
            "nothing here": (None, ["no `Decision:"]),
            "Decision: as-is\nDecision: debt — x": (None, ["2 `Decision:` lines"]),
        }
        for line, (value, problems) in cases.items():
            with self.subTest(line):
                r = self.check(SKELETON.replace("Decision: as-is", line))
                self.assertEqual(r["decision"], value)
                self.assertEqual(len(r["problems"]), len(problems), r["problems"])
                for p, want in zip(r["problems"], problems):
                    self.assertIn(want, p)
                self.assertEqual(r["status"], F.FAILED if problems else F.OK)

    def test_the_decision_is_read_in_its_section_only(self):
        text = SKELETON.replace("Decision: as-is", "") + "\n## Notes\nDecision: as-is\n"
        r = self.check(text)
        self.assertEqual((r["decision"], r["status"]), (None, F.FAILED))
        nested = SKELETON.replace("Decision: as-is", "### Detail\nDecision: tidy-first — x")
        self.assertEqual(self.check(nested)["decision"], "tidy-first")

    def test_the_diagnosis(self):
        doc = D.document("diagnosis")
        r = self.check(DIAGNOSIS, doc=doc)
        self.assertEqual((r["status"], r["decision"]), (F.OK, "debt"))
        r = self.check(DIAGNOSIS.replace("## Blast radius", "## Impact"), doc=doc)
        self.assertEqual(r["missing"], ["Blast radius"])


class Judges(unittest.TestCase):
    def setUp(self):
        self.wt = tempfile.mkdtemp(prefix="gx-r7-")
        self.addCleanup(shutil.rmtree, self.wt, ignore_errors=True)
        self.specs = os.path.join(self.wt, "docs", "specs", "42")
        os.makedirs(self.specs)

    def write(self, name, text):
        with open(os.path.join(self.specs, name), "w", encoding="utf-8") as f:
            f.write(text)

    def run_it(self, ids=("analyze", "design", "design-format", "implement"), worktree=True):
        step = types.SimpleNamespace(id="design-format", name="design-format")
        return C.run_checker(C.checker("design-format"), issue=42, step=step, attempt=1, stage=3,
                             procedure=Proc(ids), records=self.wt, runs=os.path.join(self.wt, "runs"),
                             worktree=self.wt if worktree else None)

    def test_the_skeleton_passes(self):
        self.write("analysis.md", ANALYSIS.format(size="small"))
        self.write("skeleton.md", SKELETON)
        r = self.run_it()
        self.assertTrue(r.passed, r.lines)
        self.assertEqual((r.summary["structure"], r.summary["analysis"]), ("as-is", "read"))
        self.assertEqual([d["document"] for d in r.summary["documents"]], ["skeleton"])
        self.assertEqual(r.lines[0], "[gld engine] design-format: the design documents' sections (headings and the "
                                     "structure decision only)")
        self.assertIn("skeleton.md: ok — sections Specification, Technical direction, Decisions, Files and "
                      "boundaries, Structure fit; decision as-is", r.lines)

    def test_the_analysis_asks_for_more(self):
        self.write("analysis.md", ANALYSIS.format(size="medium"))
        self.write("skeleton.md", SKELETON)
        r = self.run_it()
        self.assertFalse(r.passed)
        self.assertEqual(r.detail, codes.CheckFailedReason.RUN_NONZERO.value)
        self.assertEqual(r.summary["documents"][0]["missing"], ["Interfaces"])
        self.assertIn("skeleton.md: failed — no `## Interfaces` section", "\n".join(r.lines))

    def test_without_an_analysis_the_always_sections(self):
        self.write("skeleton.md", SKELETON)
        r = self.run_it()
        self.assertTrue(r.passed)
        self.assertEqual(r.summary["analysis"], "missing")
        self.assertIn("analysis.md: missing — only the sections always asked for", r.lines)
        self.write("analysis.md", "# Analysis\n\n## Acceptance criteria\n")
        r = self.run_it()
        self.assertTrue(r.passed)
        self.assertTrue(r.summary["analysis"].startswith("unreadable: "), r.summary["analysis"])

    def test_a_missing_or_unreadable_document(self):
        r = self.run_it()
        self.assertFalse(r.passed)
        self.assertEqual(r.summary["documents"][0]["status"], "missing")
        self.assertEqual(r.summary["structure"], None)
        os.symlink(os.path.join(self.wt, "elsewhere.md"), os.path.join(self.specs, "skeleton.md"))
        r = self.run_it()
        self.assertFalse(r.passed)
        self.assertEqual(r.summary["documents"][0]["status"], "unreadable")

    def test_the_diagnosis_after_diagnose(self):
        self.write("diagnosis.md", DIAGNOSIS)
        r = self.run_it(ids=("analyze", "diagnose", "design-format", "reproduce"))
        self.assertTrue(r.passed, r.lines)
        self.assertEqual(([d["document"] for d in r.summary["documents"]], r.summary["structure"]),
                         (["diagnosis"], "debt"))

    def test_only_the_documents_before_it(self):
        r = self.run_it(ids=("analyze", "design-format", "design"), worktree=False)
        self.assertTrue(r.passed)
        self.assertEqual(r.summary, {"documents": [], "structure": None, "analysis": None})
        self.assertEqual(r.lines[-1], "no step before this one writes a design document")

    def test_no_worktree_raises(self):
        self.write("skeleton.md", SKELETON)
        with self.assertRaises(ValueError):
            self.run_it(worktree=False)


if __name__ == "__main__":
    unittest.main()
