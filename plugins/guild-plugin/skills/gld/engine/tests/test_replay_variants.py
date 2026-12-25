"""1.5.0 sw1 (v150/4-switch-defaults-ab-design.md §3): the replay variants of the 1.4.1 switches — review-lean (the audit
task's paragraph on the rebuilt text, nothing else), knowledge-triggers (the triggers section at the end of the
failure summary only; nothing matched: not applicable and the summary untouched), knowledge-usage (the USED_HINT line
and the result schema's knowledge_used). No session."""

import json
import os
import tempfile
import unittest

from gxengine import codes, instructions, knowingest, replay, replay_variants as V, results
from gxengine import knowledge as K
from gxengine.policy import knowledge as PK
from gxengine.policy import lean as PL
from tests import test_knowledge_eval as KE
from tests import test_knowledge_triggers as KT

REST = V.ATTEMPT_HEAD + "\nattempt 1\n\n" + V.STAGE3_MARK + "\n\nrules\n"


def role_brief(step, role, checks, role_class=codes.RoleClass.JUDGE.value, stage=codes.STAGE4):
    head = instructions.instruction_head(step, role, role_class, checks, [], stage)
    return {"kind": codes.StepKind.ROLE.value, "step": step, "role": role, "role_class": role_class,
            "checks": list(checks), "outputs": [], "instruction": head + REST}


class ReviewLean(unittest.TestCase):
    def test_the_audit_gets_the_paragraph_and_nothing_else_changes(self):
        with tempfile.TemporaryDirectory() as t:
            b = role_brief("review-audit", "auditor", ["diff-review"])
            before = b["instruction"]
            got, d = V.get(V.REVIEW_LEAN)(json.loads(json.dumps(b)), os.path.join(t, "in"))
            para = PL.table()["texts"]["audit"]["on"]
            self.assertTrue(para)
            self.assertEqual(got["instruction"].count(para), 1)
            self.assertEqual(got["instruction"].replace(para, ""), before, "only the paragraph is added")
            self.assertEqual(got["checks"], ["diff-review"])
            self.assertIn(V.REVIEW_LEAN, V.REBUILT)

    def test_not_applicable(self):
        with tempfile.TemporaryDirectory() as t:
            for b, why in ((role_brief("review-design", "tech-lead", ["design-conformance"]), "not the audit"),
                           (role_brief("design", "tech-lead", []), "not the audit"),
                           (role_brief("implement", "developer", [], role_class=codes.RoleClass.WORK.value),
                            "a judge or review role session only"),
                           (dict(role_brief("review-audit", "auditor", ["diff-review"]), instruction="old text\n"),
                            r"stage 3\+ only")):
                with self.subTest(why=why):
                    with self.assertRaisesRegex(V.VariantError, why):
                        V.get(V.REVIEW_LEAN)(b, os.path.join(t, "in"))


class Triggers(KE.Store):
    """The knowledge_world store with the ⑥ fact of test_knowledge_triggers (an Applies line) recorded too."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        items, edges = knowingest.fact_items(KT.FILES)
        K.record(cls.home, KE.W.REPO, items, edges)

    def session(self, t, failure):
        in_dir = os.path.join(t, "in")
        os.makedirs(in_dir)
        with open(os.path.join(in_dir, V.FAILURE_SUMMARY), "w", encoding="utf-8") as f:
            f.write(failure)
        brief = KE.Variant.brief(self)
        with open(os.path.join(t, V.KNOWLEDGE_FILE), "w", encoding="utf-8") as f:
            json.dump(knowingest.replay_result(self.home, KE.W.REPO, 13, brief, KE.Variant.docs.__get__(self)), f)
        with open(os.path.join(t, V.TRIGGERS_FILE), "w", encoding="utf-8") as f:
            json.dump(knowingest.replay_triggers(self.home, KE.W.REPO, 13, brief, failure), f)
        return brief, in_dir

    def test_the_section_ends_the_failure_summary_and_knowledge_is_on(self):
        with tempfile.TemporaryDirectory() as t:
            brief, in_dir = self.session(t, KT.FAILURE)
            got, _ = V.get(V.KNOWLEDGE_TRIGGERS)(brief, in_dir)
            with open(os.path.join(in_dir, V.FAILURE_SUMMARY), encoding="utf-8") as f:
                text = f.read()
            self.assertTrue(text.startswith(KT.FAILURE))
            self.assertIn("migrations need the generated schema first", text[len(KT.FAILURE):])
            self.assertIn("error `no such table: words`", text)
            self.assertIn("knowledge.md", got["in_files"])                  # plan A: knowledge on in both arms
            self.assertIn(PK.text("frame", True), got["instruction"])

    def test_nothing_matched_is_not_applicable_and_the_summary_stays(self):
        with tempfile.TemporaryDirectory() as t:
            plain = "What sent this step back\n\n- code: check-failed / run-nonzero\n\nall good otherwise\n"
            brief, in_dir = self.session(t, plain)
            with self.assertRaisesRegex(V.VariantError, "matches the failure"):
                V.get(V.KNOWLEDGE_TRIGGERS)(brief, in_dir)
            with open(os.path.join(in_dir, V.FAILURE_SUMMARY), "rb") as f:
                self.assertEqual(f.read(), plain.encode("utf-8"), "byte for byte")
            os.unlink(os.path.join(in_dir, V.FAILURE_SUMMARY))
            with self.assertRaisesRegex(V.VariantError, "not sent back"):
                V.get(V.KNOWLEDGE_TRIGGERS)(brief, in_dir)

    def test_the_runner_reads_the_recorded_summary(self):
        from gxengine import replay
        with tempfile.TemporaryDirectory() as t:
            brief, in_dir = self.session(t, KT.FAILURE)
            got = replay.triggers_of({"repo": KE.W.REPO, "issue": 13}, brief, in_dir, {"GLD_ENGINE_HOME": self.home})
            self.assertEqual(len(got["items"]), 1)
            os.unlink(os.path.join(in_dir, V.FAILURE_SUMMARY))
            self.assertIsNone(replay.triggers_of({"repo": KE.W.REPO, "issue": 13}, brief, in_dir,
                                                 {"GLD_ENGINE_HOME": self.home}))

    def test_a_later_issue_is_not_given_but_todays_applies_are(self):
        res = knowingest.replay_triggers(self.home, KE.W.REPO, 13, {"created_at": "2026-11-01T00:00:00Z"}, KT.FAILURE)
        self.assertEqual([x["title"] for x in res["items"]], ["migrations need the generated schema first"])
        self.assertIsNone(knowingest.replay_triggers(os.path.join(self.home, "none"), KE.W.REPO, 13, {}, KT.FAILURE))


class Usage(KE.Store):
    def test_the_hint_line_and_the_schema_property(self):
        with tempfile.TemporaryDirectory() as t:
            in_dir = os.path.join(t, "in")
            os.makedirs(in_dir)
            brief = KE.Variant.brief(self)
            with open(os.path.join(t, V.KNOWLEDGE_FILE), "w", encoding="utf-8") as f:
                json.dump(knowingest.replay_result(self.home, KE.W.REPO, 13, brief, KE.Variant.docs.__get__(self)), f)
            got, _ = V.get(V.KNOWLEDGE_USAGE)(json.loads(json.dumps(brief)), in_dir)
            with open(os.path.join(in_dir, "knowledge.md"), encoding="utf-8") as f:
                self.assertEqual(f.read().rstrip().splitlines()[-1], PK.USED_HINT)
            control, _ = V.get(V.KNOWLEDGE)(json.loads(json.dumps(brief)), in_dir)
            self.assertEqual(control["instruction"], got["instruction"], "only in/knowledge.md and the schema differ")
            sch = {"type": "object", "properties": {"verdict": {"type": "string"}}}
            on = replay.with_knowledge_used(sch)
            self.assertEqual(on["properties"][results.KNOWLEDGE_USED_PROPERTY], results.KNOWLEDGE_USED_SCHEMA)
            self.assertNotIn(results.KNOWLEDGE_USED_PROPERTY, sch["properties"])
            with self.assertRaisesRegex(V.VariantError, "already"):
                replay.with_knowledge_used(on)
            with open(os.path.join(in_dir, V.LEADER_INPUT), "w", encoding="utf-8") as f:
                f.write("{}")
            with self.assertRaisesRegex(V.VariantError, "a role session only"):
                V.get(V.KNOWLEDGE_USAGE)(json.loads(json.dumps(brief)), in_dir)
            self.assertTrue({V.KNOWLEDGE_TRIGGERS, V.KNOWLEDGE_USAGE} <= V.NEEDS_KNOWLEDGE)
            self.assertEqual(V.NEEDS_KNOWLEDGE_USED, {V.KNOWLEDGE_USAGE})


class Combination(unittest.TestCase):
    """1.5.7: `provider:local+slim-review-diff` — the only defined combination (COMBOS); its transform is its parts'
    in their order, every other name with "+" is refused."""

    DIFF = ("diff --git a/docs/specs/7/analysis.md b/docs/specs/7/analysis.md\nnew file mode 100644\n"
            "--- /dev/null\n+++ b/docs/specs/7/analysis.md\n@@ -0,0 +1,2 @@\n+AC 1\n+AC 2\n"
            "diff --git a/src/a.py b/src/a.py\n--- a/src/a.py\n+++ b/src/a.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n")
    BRIEF = {"kind": "role", "role_class": "judge", "result_kind": "review", "step": "review-tests", "issue": 7,
             "checks": ["test-quality"], "in_files": ["review.diff"], "inputs": ["docs/specs/7/analysis.md"],
             "session": {"model": "sonnet", "effort": "medium"}, "instruction": "Review."}

    def test_both_parts_in_order(self):
        self.assertEqual(V.LOCAL_SLIM, "provider:local+slim-review-diff")
        self.assertEqual(V.parts(V.LOCAL_SLIM), (V.SLIM_REVIEW_DIFF, V.LOCAL_PROVIDER))
        self.assertEqual(V.parts(V.SLIM_REVIEW_DIFF), (V.SLIM_REVIEW_DIFF,))
        self.assertIn(V.LOCAL_SLIM, V.names())
        self.assertTrue(V.is_local(V.LOCAL_SLIM))
        self.assertFalse(V.is_local(V.SLIM_REVIEW_DIFF))
        self.assertEqual(V.slug(V.LOCAL_SLIM), "provider-local-slim-review-diff")
        with tempfile.TemporaryDirectory() as t:
            in_dir = os.path.join(t, "in")
            os.makedirs(in_dir)
            with open(os.path.join(in_dir, "review.diff"), "w", encoding="utf-8") as f:
                f.write(self.DIFF)
            got, d = V.get(V.LOCAL_SLIM)(json.loads(json.dumps(self.BRIEF)), in_dir)
            self.assertEqual(d, in_dir)
            self.assertEqual((got["session"]["provider"], got["session"]["effort"]), ("local", "low"))
            with open(os.path.join(in_dir, "review.diff"), encoding="utf-8") as f:
                text = f.read()
            self.assertTrue(text.startswith("Left out of this diff"))
            self.assertNotIn("diff --git a/docs/specs/7/analysis.md", text)
            # a part that does not apply stops the whole transform (the Runner defers slim's: replay.Runner.prepare)
            with self.assertRaisesRegex(V.VariantError, "slim-review-diff: the recorded diff has none"):
                V.get(V.LOCAL_SLIM)(json.loads(json.dumps(self.BRIEF)), in_dir)
            with open(os.path.join(in_dir, "review.diff"), "w", encoding="utf-8") as f:
                f.write(self.DIFF)
            with self.assertRaisesRegex(V.VariantError, "provider:local: a review \\(judge\\) role session only"):
                V.get(V.LOCAL_SLIM)(dict(json.loads(json.dumps(self.BRIEF)), role_class="writer"), in_dir)

    def test_undefined_combinations_are_refused(self):
        for bad in ("slim-review-diff+provider:local", "provider:local+none", "none+slim-review-diff",
                    "provider:local+slim-review-diff+model:opus", "model:opus+effort:low", "provider:local+",
                    "+slim-review-diff", "provider:local+rebuilt", "provider:local+code-mode"):
            with self.subTest(bad=bad), self.assertRaisesRegex(V.VariantError, "undefined variant combination .* "
                                                                               "\\(defined: provider:local\\+slim"):
                V.get(bad)
        self.assertFalse(V.is_local("slim-review-diff+provider:local"))


if __name__ == "__main__":
    unittest.main()
