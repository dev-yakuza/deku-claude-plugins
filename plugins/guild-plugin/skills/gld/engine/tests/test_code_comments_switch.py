"""1.3.0 C1: features.code-comments (design/guild/24-redesign/v130/c1-code-comments-design.md §1, §2, §4).

Texts    policy.comments.expand fills {{code-comments:<key>}} from data/policy/code-comments.json: on with the switch
         among a text's switches, else empty — the work frame's last rule (the research draft (a) word for word plus
         its ninth line) and the v2 review-design task's check `code-comments` (research (b)).
Checks   data/switches/code-comments.json: review-design's checks are role-text-v2's plus `code-comments` (the plan
         takes the innermost switch: instructions.template_switch); a step without the check reads no check text.
Golden   every instruction text test_role_text_v2 builds, with role-text-v2 and code-comments among the switches (the
         templates as the plan makes them with code-comments' block), has the sha256 of tests/fixtures/instructions/code-comments-golden.json `on`; with role-text-v2 alone the texts are
         role-text-v2-golden.json's `on` (test_role_text_v2) — the switch changes only the developer's work frame and
         review-design.

Facts / DoneGate   review-design's brief fact `code comments`, the summary's `comments` and the done-gate paragraph
         only with the switch.
DriverWiring / Run   in effect from stage 3 with disclosure and role-text-v2 (all on by default): the plan's review-design
         has the check, the developer's session the rule; written false, the sessions of role-text-v2.

Regenerate the fixture (only when a text change is meant):  python3 -B -m tests.test_code_comments_switch --write
"""
import json
import os
import re
import sys
import unittest

from gxengine import comments, instructions
from gxengine.policy import comments as policycomments
from tests import test_role_text_v2 as RT

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "instructions", "code-comments-golden.json")
CC = policycomments.SWITCH
ON = RT.ON + (CC,)

DRAFT_A = (
    "Make the code explain what and how; use comments only for what code cannot say.",
    "Before writing an implementation comment, try a better name, an extracted function, a named condition or "
    "constant, or a stronger type. If that removes the need, drop the comment.",
    "Keep comments that state why: business rules, external constraints (API/OS/library quirks, regulations), "
    "non-obvious invariants, workarounds with a link to the upstream bug, and why a tempting simpler version is wrong.",
    "Document public/exported APIs per the repo style (TSDoc/JSDoc, Dart `///`): contract, units, bounds, null/error "
    "behavior. Never just restate the name or type.",
    "Never put task IDs, issue numbers, spec/plan paths, dates, or change history (\"fixed\", \"previously\", \"now\") "
    "in code comments; that belongs in commits and PRs.",
    "Never leave commented-out code, question comments, or narration of your reasoning.",
    "TODO and lint/type suppressions follow the repo format and always carry a reason or link.",
    "When you change code, update or delete every comment it touches; a wrong comment is worse than none.",
)
"""Research v130/code-comments-research.md (a), word for word (the user agreed the draft)."""
DRAFT_B = (
    "1. Does any new implementation comment restate what the code does? If so, would a rename, extraction, or named "
    "constant make it unnecessary?",
    "2. Is every remaining comment a why/contract/constraint that the code cannot express, and is it still true for "
    "the changed code?",
    "3. Do new or changed public/exported APIs have doc comments that add information beyond the name and signature?",
    "4. Are there task/issue IDs, spec paths, dates, change-history notes, commented-out code, or AI reasoning "
    "narration in comments?",
    "5. Do TODOs, workarounds, and lint/type suppressions carry a reason and (where applicable) an issue link in the "
    "repo's format?",
)
"""Research (b), word for word."""


def golden():
    return {k: RT._sha(v) for k, v in sorted(RT.golden_texts(ON).items())}


def _fixture():
    with open(FIXTURE, encoding="utf-8") as f:
        return json.load(f)


class Texts(unittest.TestCase):
    def test_off_is_empty_and_on_is_the_draft(self):
        for key in (policycomments.WORK, policycomments.REVIEW_DESIGN, policycomments.DONE_GATE):
            with self.subTest(key=key):
                self.assertEqual(policycomments.text(key, False), "")
                self.assertTrue(policycomments.text(key, True))
        work = policycomments.text(policycomments.WORK, True)
        self.assertTrue(work.startswith("\n- **Comments.** " + DRAFT_A[0] + "\n"))
        self.assertEqual(work.split("\n")[2:9], ["  - " + line for line in DRAFT_A[1:]])
        self.assertEqual(work.split("\n")[-1], "  - Where this repository's standards or lint rules set their own "
                                               "comment rules, follow them; these lines fill only what they leave "
                                               "open.")
        review = policycomments.text(policycomments.REVIEW_DESIGN, True)
        self.assertEqual(review.split("\n")[3:8], list(DRAFT_B))
        with self.assertRaises(ValueError):
            policycomments.text("nothing", True)
        with self.assertRaises(ValueError):
            policycomments.expand("{{code-comments:nothing}}", ON)

    def test_the_work_frame_ends_with_the_rule_only_on(self):
        off = instructions.frame("work", "developer", "work", 4, RT.ON)
        on = instructions.frame("work", "developer", "work", 4, ON)
        self.assertNotIn("**Comments.**", off)
        self.assertEqual(on.replace(policycomments.text(policycomments.WORK, True), "", 1), off)
        self.assertIn("leave open.\n" + instructions.COMMIT_MESSAGE_RULE, on)
        self.assertEqual(instructions._read_text("frames/work.md"),
                         instructions._read_data("frames/work.md").replace("{{code-comments:work}}", ""))

    def test_the_review_design_task_ends_with_the_check_only_on(self):
        off = instructions._read_text("tasks/review-design.md", RT.ON)
        on = instructions._read_text("tasks/review-design.md", ON)
        self.assertTrue(on.startswith(off.rstrip("\n")))
        self.assertIn("\n\nCheck id `code-comments`:", on)
        self.assertNotIn("code-comments", off)

    def test_no_token_reaches_a_session(self):
        for key, text in RT.golden_texts(ON).items():
            with self.subTest(key=key):
                self.assertNotIn("{{code-comments:", text)


class Golden(unittest.TestCase):
    def test_on(self):
        want, got = _fixture()["on"], golden()
        self.assertEqual(sorted(got), sorted(want))
        self.assertEqual([k for k in want if got[k] != want[k]], [])

    def test_only_the_work_frame_and_review_design_change(self):
        """Against role-text-v2 alone: a developer step (its work frame), the work frame itself, and review-design."""
        before, after = RT._fixture()["on"], golden()
        changed = sorted(k for k in after if after[k] != before[k])
        self.assertTrue(changed)
        for key in changed:
            with self.subTest(key=key):
                self.assertTrue(key.endswith("/frame/work") or "/review-design" in key
                                or key.split("/")[2] in DEVELOPER_STEPS, key)


DEVELOPER_STEPS = ("implement", "reproduce", "fix", "safety-net", "transform", "fix-discovery")


class Checks(unittest.TestCase):
    """data/switches/code-comments.json: review-design's checks are role-text-v2's plus `code-comments` in all four
    templates; the plan takes the innermost switch's block; a step without the check reads no check text."""

    def test_the_block_is_role_text_v2_s_plus_code_comments(self):
        rt = instructions._switch_block("review-design", RT.ROLE_TEXT_V2)["templates"]
        cc = instructions._switch_block("review-design", CC)["templates"]
        self.assertEqual(sorted(cc), ["bug", "feature", "refactor", "refactor-net"])
        self.assertEqual(sorted(cc), sorted(rt))
        for name in cc:
            with self.subTest(template=name):
                self.assertEqual(cc[name]["checks"], rt[name]["checks"] + [CC])
        self.assertEqual(instructions.check_meta(CC), {
            "covers_diff": False, "reuse_scope": "code",
            "summary": "comments say only what the code cannot — why, contract, external constraint; none restates "
                       "the code, carries task/issue/spec/history, or is commented-out code"})

    def test_the_innermost_template_switch(self):
        self.assertEqual(instructions.template_switch(ON), CC)
        self.assertEqual(instructions.template_switch((CC, RT.ROLE_TEXT_V2)), CC)
        self.assertEqual(instructions.template_switch(RT.ON), RT.ROLE_TEXT_V2)
        self.assertIsNone(instructions.template_switch(("allow-test-change",)))
        for stage in (3, 4):
            for name in ("bug", "feature", "refactor", "refactor-net"):
                raw = instructions.load_default_template(name, stage)
                got = instructions.switched_template(raw, stage, CC)
                step = next(s for s in got["steps"] if s["id"] == "review-design")
                self.assertEqual(step["checks"][-1], CC, (stage, name))
                self.assertEqual(step["checks"][:-1], next(
                    s for s in instructions.switched_template(raw, stage)["steps"] if s["id"] == "review-design")[
                    "checks"])

    def test_a_step_without_the_check_reads_no_check_text(self):
        self.assertEqual(instructions._task_switches("review-design", ["simplicity-consistency"], ON), RT.ON)
        self.assertEqual(instructions._task_switches("review-design", ["simplicity-consistency", CC], ON), ON)
        self.assertEqual(instructions._task_switches("review-design", ["design-conformance"], ON), ())
        self.assertEqual(instructions._task_switches("implement", [], ON), ON)
        own = instructions.instruction_head("review-design", "tech-lead", "judge", ["simplicity-consistency"], [],
                                            4, ON)
        self.assertNotIn("Check id `code-comments`", own)
        self.assertEqual(own, instructions.instruction_head("review-design", "tech-lead", "judge",
                                                            ["simplicity-consistency"], [], 4, RT.ON))
        with_check = instructions.instruction_head("review-design", "tech-lead", "judge",
                                                   ["simplicity-consistency", CC], [], 4, ON)
        self.assertIn("Check id `code-comments`", with_check)


class DriverWiring(unittest.TestCase):
    """driver._code_comments / _template_switch / _text_switches: in effect from stage 3 with disclosure and
    role-text-v2 (all three on by default), off when the repository writes any of them false."""

    CASES = ((None, 4, True), (None, 3, True), (None, 2, False), ({}, 4, True), ({CC: False}, 4, False),
             ({RT.ROLE_TEXT_V2: False}, 4, False), ({"disclosure": False}, 4, False))

    def test_in_effect(self):
        from gxengine import driver
        from tests.test_test_change_switch import env_of
        for features, stage, on in self.CASES:
            with self.subTest(features=features, stage=stage):
                env = env_of(features, stage, pin=False)
                self.assertIs(driver._code_comments(env), on)
                self.assertEqual(driver._text_switches(env)[-1:] == (CC,), on)
                self.assertEqual(driver._template_switch(env),
                                 CC if on else (RT.ROLE_TEXT_V2 if driver._role_text_v2(env) else None))
        env = env_of({"disclosure": True, RT.ROLE_TEXT_V2: True, CC: True}, 4)
        self.assertEqual(driver._text_switches(env), (RT.ROLE_TEXT_V2, CC))
        self.assertEqual(driver._text_switches(env_of({"disclosure": True, RT.ROLE_TEXT_V2: True}, 4)), RT.ON)

    def test_the_plan_s_templates(self):
        import types
        from unittest import mock
        from gxengine import driver
        from tests.test_test_change_switch import env_of
        for features, cc, v2 in ((None, True, True), ({CC: False}, False, True), ({RT.ROLE_TEXT_V2: False}, False, False)):
            env = env_of(features, 4, pin=False)
            env.ctx = types.SimpleNamespace(base_sha="b" * 40)
            env.issue, env.commands, env._templates = 7, {}, None
            env.units.procedure = types.SimpleNamespace(template_problems=lambda *a, **k: [])
            with self.subTest(features=features), \
                    mock.patch.object(driver, "_load_template",
                                      side_effect=lambda ctx, sha, stage, name, mod: instructions.load_default_template(
                                          name, stage)), \
                    mock.patch.object(driver, "_evidence_problems", return_value=[]), \
                    mock.patch.object(driver, "_role_problems", return_value=[]):
                driver._assemble_templates(env, env.ctx, env.ctx.base_sha)
                usable, unusable = env._templates
                self.assertEqual(unusable, [])
                for name in ("feature", "bug", "refactor", "refactor-net"):
                    step = [s for s in usable[name]["steps"] if s["id"] == "review-design"][0]
                    self.assertEqual((step["checks"][-1] == CC, "simplicity-consistency" in step["checks"]),
                                     (cc, v2), name)


def _bare(text):
    """An instruction without its run's temporary folder name."""
    return re.sub(r"/tmp[A-Za-z0-9_]{6,}/", "/<tmp>/", text)


class Run(unittest.TestCase):
    """A stage-4 run of the test world (analyze, design, implement, review): with the defaults the developer's
    session reads the comment rule in its work frame; with code-comments written false, the text of role-text-v2."""

    @classmethod
    def setUpClass(cls):
        cls.default = RT._sessions_of(None, pin=False)
        cls.off = RT._sessions_of({CC: False}, pin=False)

    def test_the_developer_reads_the_rule(self):
        rule = policycomments.text(policycomments.WORK, True)
        self.assertIn(rule, self.default["implement"][0].instruction)
        self.assertNotIn("**Comments.**", self.off["implement"][0].instruction)
        self.assertEqual(_bare(self.default["implement"][0].instruction.replace(rule, "", 1)),
                         _bare(self.off["implement"][0].instruction))

    def test_only_the_developer_s_session_changes(self):
        self.assertEqual(sorted(self.default), sorted(self.off))
        for step in self.default:
            if step != "implement":
                with self.subTest(step=step):
                    self.assertEqual([_bare(i.instruction) for i in self.default[step]],
                                     [_bare(i.instruction) for i in self.off[step]])


ROW = comments.row("diff --git a/lib/a.ts b/lib/a.ts\n--- a/lib/a.ts\n+++ b/lib/a.ts\n@@ -1,0 +1,4 @@\n"
                   "+// see #12\n+// const old = f();\n+// @ts-ignore\n+const x = 1;\n", None, "acme/app")


class Facts(unittest.TestCase):
    """1.3.0 C1 commit 7: review-design's brief fact `code comments` (driver._comment_facts, comments.fact_text) and
    the branch's summary with its `comments` only when the switch is in effect (driver._disclosure_summary)."""

    def test_the_fact_text(self):
        text = comments.fact_text(ROW)
        self.assertIn("Expected 0: task-tracking metadata 1, commented-out code 1.", text)
        self.assertIn("Suppressions without a reason 1", text)
        self.assertIn("Look at: [tracking issue-number] lib/a.ts:1 `see #12`; [commented-out code-shaped] lib/a.ts:2 "
                      "`const old = f();`; [no reason ts] lib/a.ts:3 `@ts-ignore`", text)
        self.assertIsNone(comments.fact_text(comments.row("", rule={"format": 1})))
        self.assertIsNone(comments.fact_text(None))
        many = comments.row("diff --git a/a.ts b/a.ts\n--- a/a.ts\n+++ b/a.ts\n@@ -1,0 +1,40 @@\n"
                            + "".join(f"+// see #{n} {'x' * 70}\n+// const v{n} = f();\n" for n in range(20)))
        self.assertLessEqual(len(comments.fact_text(many)), instructions.FACT_VALUE_MAX)
        self.assertEqual(comments.fact_text(many).count("[tracking"), comments.SHOWN_MAX)

    def _env(self, features, stage=4):
        from tests.test_test_change_switch import env_of
        return env_of(features, stage, pin=False)

    def test_only_a_session_with_the_check(self):
        from unittest import mock
        from gxengine import driver
        summ = {"status": "ok", "comments": ROW}
        with mock.patch.object(driver, "_disclosure_summary", return_value=summ):
            self.assertEqual(driver._comment_facts(self._env(None), ["simplicity-consistency", CC]),
                             {driver.COMMENT_FACT: comments.fact_text(ROW)})
            self.assertEqual(driver._comment_facts(self._env(None), ["simplicity-consistency"]), {})
            self.assertEqual(driver._comment_facts(self._env({CC: False}), ["simplicity-consistency", CC]), {})
            self.assertEqual(driver._comment_facts(self._env(None, 2), [CC]), {})
        for got in ({"status": "missing"}, {"status": "ok"}, {"status": "ok", "comments": {"status": "failed"}}):
            with self.subTest(summary=got), mock.patch.object(driver, "_disclosure_summary", return_value=got):
                self.assertEqual(driver._comment_facts(self._env(None), [CC]), {})

    def test_the_summary_carries_comments_only_on(self):
        import types
        from unittest import mock
        from gxengine import codes, driver
        from gxengine.policy import disclosure
        rep = {"format": 1, "issue": 7, "step": "implement", "attempt": 1, "status": "ok", "base": "a" * 40,
               "head": "b" * 40, "files": 1, "items": [], "truncated": False, "counts": {}, "undeclared": 0,
               "declared": [], "not_found": [], "unknown": [], "comments": ROW}
        for features, on in ((None, True), ({CC: False}, False)):
            env = self._env(features)
            env.proc = types.SimpleNamespace(steps=[types.SimpleNamespace(
                id="implement", role_class=codes.RoleClass.WORK.value)])
            env.state = {"steps": [{"id": "implement", "latest_attempt": 1}]}
            env.paths = types.SimpleNamespace(attempt_file=lambda *a: "x")
            with self.subTest(features=features), mock.patch.object(driver.store, "read_record", return_value=rep):
                got = driver._disclosure_summary(env)
                self.assertEqual("comments" in got, on)
                self.assertEqual(got, disclosure.summary(rep, comments=on))


class DoneGate(unittest.TestCase):
    """1.3.0 C1 commit 7: the done-gate leader's disclosure section ends with the comments paragraph, only on."""

    def test_the_paragraph(self):
        para = policycomments.text(policycomments.DONE_GATE, True)
        on, off = instructions.disclosure_review_section(True), instructions.disclosure_review_section()
        self.assertEqual(on, off + "\n\n" + para)
        for word in ("`tracking.strong`", "`commented_out`", "`rerun`", "`real-defect`", "`note`", "`escalate`"):
            self.assertIn(word, para)

    def test_the_leader_instruction(self):
        f = {"issue": 7, "step": "done-gate", "attempt": 1, "in_dir": None, "in_files": [], "docs": []}
        on = instructions.build_leader_instruction("done-gate", f, stage=4, disclosure=True, comments=True)
        off = instructions.build_leader_instruction("done-gate", f, stage=4, disclosure=True)
        self.assertEqual(on.replace("\n\n" + policycomments.text(policycomments.DONE_GATE, True), "", 1), off)
        both = instructions.build_leader_instruction("done-gate", f, stage=4, disclosure=True, comments=True,
                                                     test_change=True)
        self.assertLess(both.index("`comments`, when there"), both.index(instructions.TEST_CHANGE_REVIEW_HEADING))
        with self.assertRaises(ValueError):
            instructions.build_leader_instruction("done-gate", f, stage=4, comments=True)

    def test_the_leader_asks_for_it_with_the_switch(self):
        import types
        from gxengine import leader, repoconfig
        from tests.test_test_change_switch import CONFIG
        for features, stage, on in ((None, 4, True), ({CC: False}, 4, False), (None, 2, False)):
            cfg = repoconfig.RepoConfig(dict(CONFIG, **({"features": features} if features is not None else {})))
            with self.subTest(features=features, stage=stage):
                self.assertIs(leader._code_comments_on(types.SimpleNamespace(stage=stage, config=cfg)), on)

    def test_the_input_schema_holds_the_record_s_row(self):
        from gxengine import schema
        lead = schema.load_schema("leader-input")["properties"]["done_gate"]["anyOf"][1]["properties"]
        self.assertEqual(lead["disclosure"]["properties"]["comments"],
                         schema.load_schema("disclosure")["$defs"]["comments"], "one shape in both schemas")


class PrBody(unittest.TestCase):
    """1.3.0 C1 commit 8: the PR's 「신고·대조」 line of the summary's comments, and a `comment-trace` item of rank 2 when
    tracking metadata or commented-out code was counted; a summary without `comments` (the switch off): no byte."""

    def summ(self, row=ROW):
        from gxengine.policy import disclosure
        rep = {"format": 1, "issue": 7, "step": "implement", "attempt": 1, "status": "ok", "base": "a" * 40,
               "head": "b" * 40, "files": 1, "items": [], "truncated": False, "counts": {}, "undeclared": 0,
               "declared": [], "not_found": [], "unknown": []}
        return disclosure.summary(dict(rep, **({"comments": row} if row is not None else {})), comments=True)

    def test_the_line_and_the_item(self):
        from gxengine import prbody
        summ = self.summ()
        self.assertIn("- 주석 (엔진 근사): 제품 코드에 문서 0·구현 3줄 추가(추가한 코드·주석 줄의 75.0%) · 지운 주석 0줄 · "
                      "추적 정보 1 · 주석 처리된 코드 1", prbody._disclosure_section(summ))
        items = prbody._disclosure_items(summ)
        self.assertEqual([(d.kind, d.rank, d.listed, d.paths) for d in items],
                         [("comment-trace", 2, True, ("lib/a.ts",))])
        self.assertEqual(items[0].line, "- 주석에 추적 정보 1 · 주석 처리된 코드 1 (엔진 근사): `lib/a.ts:1`, "
                                        "`lib/a.ts:2` — 지워야 할 주석인지 봐 주세요")

    def test_clean_failed_and_off(self):
        from gxengine import prbody
        clean = comments.row("diff --git a/a.ts b/a.ts\n--- a/a.ts\n+++ b/a.ts\n@@ -1,0 +1,1 @@\n+const x = 1;\n")
        self.assertEqual(prbody._disclosure_items(self.summ(clean)), [])
        self.assertIn("- 주석 (엔진 근사): 제품 코드에 문서 0·구현 0줄 추가(추가한 코드·주석 줄의 0.0%) · 지운 주석 0줄 · "
                      "추적 정보 0 · 주석 처리된 코드 0", prbody._disclosure_section(self.summ(clean)))
        failed = comments.row("", rule={"format": 1})
        self.assertEqual(prbody._disclosure_items(self.summ(failed)), [])
        self.assertTrue(any(line.startswith("- 주석: 세지 못함 — RuleError") for line in
                            prbody._disclosure_section(self.summ(failed))))
        off = self.summ(None)
        self.assertFalse(any("주석" in line for line in prbody._disclosure_section(off)))
        self.assertEqual(prbody._disclosure_items(off), [])


class Variant(unittest.TestCase):
    """1.3.0 C1 commit 9: replay_variants `code-comments` on a recorded review-design session — byte for byte the
    instruction the engine with the switch writes (the v2 texts, code-comments' checks, the brief fact)."""

    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def run_variant(self, brief, row=ROW):
        import tempfile
        from gxengine import replay_variants
        d = tempfile.mkdtemp(dir=self._tmp.name)
        in_dir = os.path.join(d, "in")
        os.makedirs(in_dir)
        if row is not False:
            with open(os.path.join(d, replay_variants.SUMMARY_FILE), "w", encoding="utf-8") as f:
                json.dump({"status": "ok", **({"comments": row} if row is not None else {})}, f)
        return replay_variants.get(CC)(json.loads(json.dumps(brief)), in_dir)[0]

    def test_review_design_is_the_engine_s(self):
        for src in ("feature", "bug"):
            for rich in (False, True):
                with self.subTest(template=src, rich=rich):
                    brief, step, f = RT.Variant.brief(None, src, "review-design", 4, rich)
                    got = self.run_variant(brief)
                    on = instructions.switched_checks("review-design", step["checks"], 4, switch=CC) + (
                        ["test-change-review"] if rich else [])
                    self.assertEqual(got["checks"], on)
                    facts = dict(f["facts"], **{instructions.COMMENT_FACT: comments.fact_text(ROW)})
                    self.assertEqual(got["facts"], facts)
                    self.assertEqual(got["instruction"], instructions.build_instruction(
                        {"id": "review-design"}, dict(f, checks=on, facts=facts), stage=4, switches=ON))

    def test_not_applicable(self):
        from gxengine import replay_variants
        V = replay_variants.VariantError
        brief, _, _ = RT.Variant.brief(None, "feature", "review-design", 4)
        for row in (False, None, comments.row("", rule={"format": 1})):
            with self.subTest(row=row), self.assertRaises(V):
                self.run_variant(brief, row)                 # no summary, no row, a failed row
        brief, _, _ = RT.Variant.brief(None, "feature", "review-tests", 4)
        with self.assertRaises(V):
            self.run_variant(brief)                          # a session the switch gives no check
        self.assertIn(CC, replay_variants.names())
        self.assertIn(CC, replay_variants.REBUILT)
        self.assertIn(CC, replay_variants.NEEDS_SUMMARY)
        self.assertEqual(replay_variants.COMMENTS_SUMMARY, {CC})


from tests import test_disclosure_public as DP          # noqa: E402 — the done-gate session machinery of disclosure-on


class VariantDoneGate(DP.L3.Stage3Case):
    """replay_variants `code-comments` on a recorded done-gate session: disclosure-on's input and section with the
    comments row and paragraph — or, recorded with the disclosure on, its own input with today's row added."""

    engine = DP.ReplayVariant.engine
    session = DP.ReplayVariant.session

    def test_recorded_without_the_disclosure(self):
        from gxengine import replay_variants
        from gxengine.policy import disclosure
        summ = disclosure.summary(dict(DP.report(), comments=ROW), comments=True)
        _, off, off_text = self.engine(4, None)
        _, on, on_text = self.engine(4, summ)
        brief, in_dir = self.session(off, off_text, summ)
        got, _ = replay_variants.get(CC)(brief, in_dir)
        self.assertEqual(got["instruction"], on_text.replace(instructions.disclosure_review_section(),
                                                             instructions.disclosure_review_section(True), 1))
        with open(os.path.join(in_dir, "leader-input.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["done_gate"]["disclosure"]["comments"], ROW)

    def test_the_replay_s_summary(self):
        """replay.disclosure_summary(comments=True): the report's comments row and the summary with it — for a role
        session too (no leader input: labelled with the session's own step); without, the summary of before."""
        from gxengine import leader, replay
        w, off, _ = self.engine(3, None)
        brief = {"start_head": leader.gitops.head(w.lay.ctx), "base_sha": w.lay.base_sha}
        plain = replay.disclosure_summary(w.lay.repo.path, brief, off, None, 42)
        on = replay.disclosure_summary(w.lay.repo.path, brief, off, None, 42, comments=True)
        self.assertNotIn("comments", plain)
        self.assertEqual((on["comments"]["kind"], on["comments"]["status"]), ("comments", "ok"))
        self.assertEqual({k: v for k, v in on.items() if k != "comments"}, plain)
        role = replay.disclosure_summary(w.lay.repo.path, dict(brief, step="review-design", attempt=1), None, None,
                                         42, comments=True)
        self.assertEqual((role["status"], role["step"], role["comments"]), ("ok", "review-design", on["comments"]))
        self.assertEqual(replay.disclosure_summary(w.lay.repo.path, dict(brief, step="review-design", attempt=1),
                                                   None, None, 42)["status"], "missing")

    def test_recorded_with_the_disclosure(self):
        from gxengine import replay_variants
        from gxengine.policy import disclosure
        recorded = disclosure.summary(DP.report())
        _, rec, rec_text = self.engine(4, recorded)
        brief, in_dir = self.session(rec, rec_text, disclosure.summary(dict(DP.report(), comments=ROW),
                                                                       comments=True))
        got, _ = replay_variants.get(CC)(brief, in_dir)
        self.assertEqual(got["instruction"], rec_text.replace(instructions.disclosure_review_section(),
                                                              instructions.disclosure_review_section(True), 1))
        with open(os.path.join(in_dir, "leader-input.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["done_gate"]["disclosure"], dict(recorded, comments=ROW))


if __name__ == "__main__":
    if "--write" in sys.argv:
        with open(FIXTURE, "w", encoding="utf-8") as f:
            json.dump({"on": golden()}, f, indent=1, sort_keys=True)
            f.write("\n")
        print("wrote", FIXTURE)
    else:
        unittest.main()
