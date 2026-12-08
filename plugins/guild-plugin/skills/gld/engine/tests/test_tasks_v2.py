"""1.2.0 R6a · L7 · R6b (plan-4-5 §3.1, §3.2): the second edition of the instruction texts, data/<kind>/v2/<path>.md
for the kinds tasks, frames and roles.

A v2 file rewrites the prose of data/<kind>/<path>.md for repositories with role-text-v2 on (W0 picks it; until then
no session reads it). What the engine matches against or fills in must survive the rewrite:

  Original     every v2 file has its original at the same path under data/<kind>/
  Tokens       every `code` name of the original (files, result fields, check codes, item ids) is still there, and the
               generation tokens ({…}, {{…}}) are the same — plus NEW_TOKENS where a v2 text holds one
  Fences       every fenced block of the original (a file format the engine parses) is still there, byte for byte
  Contract     the output-format lines ("Result …") are kept word for word, and the "quoted" names of the sections
               the engine appends (Returned, Re-entry) are still named
  Frontmatter  a role file keeps its frontmatter and its <!-- … --> marker lines (init and update read them)
  A4           1.2.0 A4 (lane A) puts {{allowance:<rule>}} where an allowance sentence stood; a v2 text holds the token,
               its original here may still hold the sentence (A4_SENTENCES) — the same text once filled
  Retired      the phrases v2 replaced (patch on top, hand-written engine checks) are gone
  Switched     every check a step contract gives under `switches.role-text-v2` (L7) is named in that step's v2 text
  Judge        a judge text (R6b) reads goal, done-when, context, never — in that order — and the review frame and the
               writer frame (frames/judge.md) hold the generated "what the engine checks after you" section once
               ({{engine-checks}}), the tasks none; a writer text (R6b: the writer frame, analyze, design, test-cases,
               diagnose) reads the same four parts, and a rule it moved is said once (MOVED)
  R7           design and diagnose name their document's always sections as the headings the design-format run looks
               for (data/design/artifacts.json) and every structure decision; design holds {{design-sections}} once
"""
import json
import os
import re
import unittest

from gxengine import defaults
from gxengine import history
from gxengine import instructions

KINDS = ("tasks", "frames", "roles")

CODE = re.compile(r"`([^`]+)`")
FENCE = re.compile(r"^```.*?^```[ \t]*$", re.M | re.S)
GENERATED = re.compile(r"\{\{[^}]*\}\}|\{[a-z_]+\}")
QUOTED = re.compile(r'"([^"]+)"')
MARKER = re.compile(r"^<!--.*-->$", re.M)
FRONTMATTER = re.compile(r"\A---\n.*?\n---\n", re.S)
RETIRED = ("smallest change", "unrelated to the failure", "work unrelated",
           "is rejected", "rejects a review", "the engine compares your list",
           "the engine checks that each exists", "The engine runs the check right after you")
STEPS = os.path.join(instructions.DATA_DIR, "steps")
SWITCH = "role-text-v2"

ENGINE_CHECKS = "{{engine-checks}}"
"""R6b: where lane A's generator (instructions, one place — the step contract's checks and the review rules) writes the
section "what the engine checks after you"; the v2 texts no longer say it by hand."""
DESIGN_SECTIONS = "{{design-sections}}"
"""R7: where lane A's generator (policy.designdoc.explain — the sections the Issue's analysis asks for) adds list items
to tasks/v2/design.md's section list."""
STAGE_SELECT_TOKENS = ("{{stage-select:analyze.fields}}", "{{stage-select:role.changes}}", "{{stage-select:role.format}}")
"""L5: the analysis claims' sentences (policy.stages.expand — features.stage-select), off = nothing."""
CODE_COMMENTS_TOKENS = ("{{code-comments:review-design}}",)
"""1.3.0 C1: the v2 review-design task's check `code-comments` (policy.comments.expand, features.code-comments)."""
NEW_TOKENS = (ENGINE_CHECKS, DESIGN_SECTIONS) + STAGE_SELECT_TOKENS + CODE_COMMENTS_TOKENS
R7_TEXTS = {"tasks/design.md": "skeleton", "tasks/stage3/diagnose.md": "diagnosis"}
"""R7: the v2 text of the step that writes each data/design/artifacts.json document."""

A4_SENTENCES = {
    "frames/review.md": {
        "{{allowance:review.weakening}}":
            "weakening verification — deleting a test file, net-removing assertions, adding skip/focus directives — "
            "is always a blocker",
    },
    "roles/auditor.md": {
        "{{allowance:review.weakening}}":
            "weakening verification — deleting a test file, net-removing assertions, adding skip/focus directives — "
            "is always a blocker",
        "{{allowance:review.auditor-allowances}}":
            "When the instruction lists the Issue's test-change allowances (stage 4), a removal exactly within one of "
            "them is not a weakening; anything beyond it still is.",
    },
    "tasks/stage4/analyze.md": {
        "{{allowance:analyze.tests-only}}": " — the leader allows those files at the plan gate.",
    },
    "tasks/stage3/fix.md": {
        "{{allowance:work.reproduce-files}}":
            "**The regression test is fixed.** Never change, move or delete a file the reproduce step wrote (the "
            "engine checks ownership and fails the step). Make that test green by fixing the code. If the test itself "
            "is wrong, return `status: blocked` with `blocked_by.kind: other` and say why — the leader decides.",
    },
}
"""The sentences 1.2.0 A4 (lane A, data/policy/allowance.json `explain`, switch off) turned into tokens in these
originals: a v2 text holds the token. Before the lanes meet the original here still holds the sentence and is compared
with the token in its place; after, it holds the token itself and this table changes nothing."""

JUDGE_PARTS = ("Goal", "Done when", "Context", "Never")
PART = re.compile(r"^(?:#+ |\*\*)(Goal|Done when|Context|Never)\b", re.M)
JUDGE_FRAME = "frames/review.md"
WRITER_FRAME = "frames/judge.md"
"""The frame of a document-producing step (kind `judge`: analyze, design, test-cases, diagnose, …) — the writer's."""
ENGINE_CHECK_FRAMES = (JUDGE_FRAME, WRITER_FRAME)
JUDGE_TEXTS = (JUDGE_FRAME, "tasks/review-tests.md", "tasks/review-audit.md", "roles/auditor.md",
               "tasks/qa.md")
"""R6b: the v2 texts of the judging roles (filled as they are written)."""
WRITER_TEXTS = (WRITER_FRAME, "tasks/analyze.md", "tasks/design.md", "tasks/test-cases.md", "tasks/stage3/diagnose.md")
"""R6b: the v2 texts of the writing roles — the steps of kind `judge` (no checks, document outputs)."""
POINTS = {
    JUDGE_FRAME: ("not the first attempt", "comes with this change"),
    "tasks/review-tests.md": ("`survived`", "cannot happen", "every line or field"),
    "tasks/review-audit.md": ("already fixed", "included", "follow-up", "accepted", "which step can",
                              "was there before"),
    "tasks/qa.md": ("```markdown\n## Release notes\n$ git for-each-ref", "\n$ git log -1 ",
                    "a judgement without the lines is not the record"),
    WRITER_FRAME: ("**Keep it simple.**", "**On a later attempt**", "An earlier version is not evidence"),
    "tasks/analyze.md": ("## Requirement map` with at least one", "one observable result", "`code-search.md`",
                         "which lookup failed or was skipped"),
    "tasks/design.md": ("`## Structure fit`", "(1) build it there as it is", "(2) clean that part up first",
                        "(3) a separate Issue", "(4) leave the debt, with the reason", "the alternative you dropped",
                        "A new abstraction", "needs its reason", "`Decision: <value>`", "with these headings as written",
                        "its own commit that changes no behaviour"),
    "tasks/test-cases.md": ("**Too many is a defect too.**", "cannot happen", "**A property, when the AC is one.**",
                            "for any …, …"),
    "tasks/stage3/diagnose.md": ("the reproduction first", "the reproduction above included",
                                 "When the cause is the structure of that code", "instead of patching over it",
                                 "not a fact", "`## Structure fit`", "`Decision: <value>`",
                                 "with these headings as written"),
}
"""R6b: what each judge text adds (plan-4-5 §3.1): a retry looks again, a finding fits the done gate's disposition,
review-tests weighs mutation results first and calls too many tests a defect, review-audit writes a finding the
done gate's four dispositions (L8) can take, qa shows a release-notes record with the repo-facts lines copied in
(#2135: the record held the verdict only). The writing side: the writer frame keeps it simple and reads again on a
retry, analyze closes "to be confirmed" from its inputs (the closest type stays stage 4's: tasks/stage4/analyze.md,
no v2 file since 1.2.0 R2-3 — W0 risk 2), design gives the
structure fit its four decisions (announcing R7) and a new abstraction its reason, test-cases calls too many cases a
defect and writes a property as one, diagnose reproduces first and names a structural cause."""

MOVED = {}
"""R6b: a rule a v2 text took over from another part read with it → (where it is now, where it was): said once. The
one R6b moved (the closest type, tasks/stage4/analyze.md → tasks/v2/analyze.md) went back: in tasks/v2/analyze.md a
stage-3 session read it too, which only stage 4 had (1.2.0 W0 risk 2)."""


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _with_a4_tokens(rel, orig):
    """The original as lane A's A4 has it: each sentence of A4_SENTENCES[rel] replaced by its token (once)."""
    for token, sentence in A4_SENTENCES.get(rel, {}).items():
        if token not in orig:
            if orig.count(sentence) != 1:
                raise AssertionError(f"{rel}: neither {token} nor its sentence of before (A4_SENTENCES is stale)")
            orig = orig.replace(sentence, token)
    return orig


def pairs():
    """[(kind/relative path, original text, v2 text)] of every data/<kind>/v2/**.md; the original with the A4 tokens."""
    out = []
    for kind in KINDS:
        top, v2 = os.path.join(instructions.DATA_DIR, kind), os.path.join(instructions.DATA_DIR, kind, "v2")
        for dirpath, _, files in os.walk(v2):
            for f in sorted(files):
                if f.endswith(".md"):
                    rel = os.path.relpath(os.path.join(dirpath, f), v2).replace(os.sep, "/")
                    orig = os.path.join(top, rel)
                    key = f"{kind}/{rel}"
                    out.append((key, _with_a4_tokens(key, _read(orig)) if os.path.isfile(orig) else None,
                                _read(os.path.join(dirpath, f))))
    return sorted(out)


def _codes(text):
    return set(CODE.findall(FENCE.sub("", text)))


class TasksV2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pairs = pairs()
        cls.texts = {rel: v2 for rel, _, v2 in cls.pairs}

    def test_r6a_files_are_there(self):
        self.assertTrue({"tasks/implement.md", "tasks/stage3/fix.md"} <= set(self.texts))

    def test_l7_files_are_there(self):
        self.assertTrue({"tasks/review-design.md", "tasks/stage3/review-design.md"} <= set(self.texts))

    def test_r6b_judge_files_are_there(self):
        self.assertTrue(set(JUDGE_TEXTS) <= set(self.texts))

    def test_r6b_writer_files_are_there(self):
        self.assertTrue(set(WRITER_TEXTS) <= set(self.texts))

    def test_original(self):
        for rel, orig, _ in self.pairs:
            self.assertIsNotNone(orig, f"{rel} has no original")

    def test_tokens(self):
        for rel, orig, v2 in self.pairs:
            with self.subTest(rel):
                self.assertEqual(_codes(orig) - _codes(v2), set())
                new = [t for t in GENERATED.findall(v2) if t in NEW_TOKENS]
                self.assertEqual(sorted(GENERATED.findall(orig)) + sorted(new), sorted(GENERATED.findall(v2)))

    def test_fences(self):
        for rel, orig, v2 in self.pairs:
            for block in FENCE.findall(orig):
                with self.subTest(rel):
                    self.assertIn(block, v2)

    def test_contract(self):
        for rel, orig, v2 in self.pairs:
            with self.subTest(rel):
                v2_lines = v2.splitlines()
                for line in orig.splitlines():
                    if line.startswith("Result "):
                        self.assertIn(line, v2_lines)
                self.assertEqual(set(QUOTED.findall(orig)) - set(QUOTED.findall(v2)), set())

    def test_frontmatter_and_markers(self):
        for rel, orig, v2 in self.pairs:
            if rel.startswith("roles/"):
                with self.subTest(rel):
                    self.assertEqual(FRONTMATTER.match(v2).group(0), FRONTMATTER.match(orig).group(0))
                    self.assertEqual(MARKER.findall(v2), MARKER.findall(orig))

    def test_a4_sentence_gone(self):
        for rel, sentences in A4_SENTENCES.items():
            if rel in self.texts:
                for token, sentence in sentences.items():
                    with self.subTest(rel=rel, token=token):
                        self.assertEqual(self.texts[rel].count(token), 1)
                        self.assertNotIn(sentence, self.texts[rel])

    def test_retired(self):
        for rel, _, v2 in self.pairs:
            for phrase in RETIRED:
                self.assertNotIn(phrase, v2, rel)

    def test_switched_checks_are_named(self):
        for f in sorted(os.listdir(STEPS)):
            with open(os.path.join(STEPS, f), encoding="utf-8") as fh:
                c = json.load(fh)
            on = c.get("switches", {}).get(SWITCH)
            if on is None:
                continue
            text = self.texts.get(f"tasks/{c['id']}.md", "") + self.texts.get(f"tasks/stage3/{c['id']}.md", "")
            for entry in on["templates"].values():
                for check in entry["checks"]:
                    with self.subTest(step=c["id"], check=check):
                        self.assertIn(f"`{check}`", text)

    def test_judge_and_writer_parts_in_order(self):
        for rel in JUDGE_TEXTS + WRITER_TEXTS:
            with self.subTest(rel):
                self.assertEqual(PART.findall(self.texts[rel]), list(JUDGE_PARTS))

    def test_points(self):
        for rel, phrases in POINTS.items():
            for phrase in phrases:
                with self.subTest(rel=rel, phrase=phrase):
                    self.assertIn(phrase, self.texts[rel])

    def test_qa_example_is_what_the_engine_writes(self):
        """The `$ git` lines of qa's release-notes example are the command lines repo-facts.md shows (history)."""
        tags = ["for-each-ref", "--sort=-creatordate", f"--count={defaults.REPO_FACTS_VERSION_TAGS_MAX}",
                f"--format={history.TAG_FORMAT}", "refs/tags/v[0-9]*"]
        log = ["log", "-1", f"--format={history.LOG_FORMAT}", "origin/main", "--", "docs/release-notes.md"]
        lines = self.texts["tasks/qa.md"].splitlines()
        for argv in (tags, log):
            with self.subTest(argv[0]):
                self.assertIn("$ git " + " ".join(history._q(a) for a in argv), lines)

    def test_moved_rule_said_once(self):
        for phrase, (now, was) in MOVED.items():
            with self.subTest(phrase):
                self.assertEqual(self.texts[now].count(phrase), 1)
                self.assertNotIn(phrase, self.texts[was])

    def test_r7_documents_named_as_the_engine_checks_them(self):
        """R7: each always section of a design document is a `## <title>` of its writer's v2 text, every decision value
        is named, and only design.md holds {{design-sections}} — once, alone on the line after its section list (the
        generated items continue that list)."""
        from gxengine.policy import designdoc
        for rel, doc_id in R7_TEXTS.items():
            text = self.texts[rel]
            with self.subTest(rel):
                for s in designdoc.document(doc_id)["sections"]:
                    if "when" not in s:
                        self.assertIn(f"`## {s['titles'][0]}`", text)
                for value in designdoc.table()["decision"]["values"]:
                    self.assertIn(f"`{value}`", text)
        for rel, v2 in self.texts.items():
            with self.subTest(rel):
                self.assertEqual(v2.count(DESIGN_SECTIONS), 1 if rel == "tasks/design.md" else 0)
        lines = self.texts["tasks/design.md"].splitlines()
        at = lines.index(DESIGN_SECTIONS)
        self.assertTrue(lines[at - 1].startswith("- `## "), lines[at - 1])
        self.assertTrue(lines[at + 1].startswith("**Context**"), lines[at + 1])

    def test_engine_checks_generated_once(self):
        for rel, v2 in self.texts.items():
            with self.subTest(rel):
                want = 1 if rel in ENGINE_CHECK_FRAMES else 0
                self.assertEqual(v2.count(ENGINE_CHECKS), want)


if __name__ == "__main__":
    unittest.main()
