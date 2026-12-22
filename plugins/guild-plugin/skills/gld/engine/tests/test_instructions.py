"""instructions (U15): the work-instruction frames, the system prompt, the data loaders.

Also pins the formats the role files and task texts prescribe to the parser that reads them
(`acparse`): what the requirements-engineer is told to write must parse, what the tester is
told to write must be counted."""

import json
import os
import re
import unittest
from unittest import mock

from gxengine import acparse, codes, defaults, instructions, roles


def fenced_blocks(text):
    return re.findall(r"```[a-z]*\n(.*?)```", text, re.S)


def role_step(step_id="design", role="tech-lead", **kw):
    d = {"id": step_id, "kind": "role", "name": role, "checks": []}
    d.update(kw)
    return d


def fields(**kw):
    d = {"issue": 7, "attempt": 1, "role": "tech-lead", "inputs": ["docs/specs/7/analysis.md"],
         "in_dir": None, "in_files": [], "outputs": ["docs/specs/7/skeleton.md"], "checks": [],
         "rule_checks": [], "facts": {}, "returned": None, "reentry": None}
    d.update(kw)
    return d


class Frames(unittest.TestCase):
    def test_every_kind_has_the_common_rules(self):
        for kind, cls in (("work", "work"), ("judge", "judge"), ("review", "judge")):
            with self.subTest(kind=kind):
                text = instructions.frame(kind, "developer" if kind == "work" else "tester", cls)
                self.assertIn("These rules win over your role file", text)          # I4
                self.assertIn("status lines", text)
                self.assertIn("Leave no background process", text)
                self.assertIn("Do not merge the base branch and do not rewrite pushed history", text)   # I7
                self.assertIn("`docs/standards/`", text)                             # preflight
                self.assertIn("status:", text)
                self.assertIn("index.md", text)
                self.assertIn("Inputs are paths", text)
                self.assertTrue(text.endswith("\n"))

    def test_stage3_frame_rules(self):
        """E16 (V6): from stage 3 the frame says requests name catalog steps and lists them; before, nothing changes."""
        for kind, role, cls in (("work", "developer", "work"), ("judge", "tester", "judge"), ("review", "tester", "judge")):
            with self.subTest(kind=kind):
                two, three = (instructions.frame(kind, role, cls, stage=s) for s in (2, 3))
                self.assertEqual(two, instructions.frame(kind, role, cls, stage=1))
                self.assertNotIn("Stage-3", two)
                self.assertIn("10. **Step requests.**", three)
                self.assertNotIn("{catalog}", three)
                for e in instructions.load_catalog_data()["entries"]:
                    if e["class"] == "fix":
                        self.assertNotIn(f"`{e['id']}`", three)
                    else:
                        self.assertIn(f"`{e['id']}` ({e['role']}, {e['class']})", three)
                self.assertTrue(three.startswith(instructions.frame(kind, role, cls, stage=2).split("\n\n## ")[0]))
                acparse.parse_test_case_refs(three)
        self.assertEqual(instructions.frame("work", "developer", "work"),
                         instructions.frame("work", "developer", "work", stage=defaults.ENGINE_STAGE))
        step = role_step("design", "tech-lead")
        self.assertIn("10. **Step requests.**", instructions.build_instruction(step, fields(), stage=3))
        self.assertNotIn("10. **Step requests.**", instructions.build_instruction(step, fields(), stage=2))
        self.assertIn("plan gate decides", instructions.default_role_file("requirements-engineer"))

    def test_stage3_frame_names_every_irreversible_code(self):
        """E22 (V9): the codes a role reports, grouped as the categories they map to; the analysis reports too."""
        three = instructions.frame("judge", "requirements-engineer", "judge", stage=3)
        rule = three.split("13. **Irreversible changes.**")[1]
        for code, category in codes.IRREVERSIBLE_CODE_CATEGORY.items():
            self.assertIn(f"`{code}`", rule)
        self.assertNotIn("Irreversible", instructions.frame("judge", "requirements-engineer", "judge", stage=2))
        body = instructions.default_role_file("requirements-engineer")
        self.assertIn("`irreversible`", body)
        self.assertIn("before any work starts", body)                    # TI3: analyze stops before the plan gate

    def test_stage3_work_frame_golden_reasons(self):
        """E33 (V14, P2): only the work frame of stage 3 asks for golden_reasons, with every reason code."""
        three = instructions.frame("work", "developer", "work", stage=3)
        self.assertIn("**Golden reasons.**", three)
        for v in codes.GoldenReason.values():
            self.assertIn(f"`{v}`", three)
        self.assertLess(three.index(instructions.SANDBOX_LIMITS_RULE), three.index("**Golden reasons.**"))
        self.assertNotIn("Golden reasons", instructions.frame("work", "developer", "work", stage=2))
        for kind, role in (("judge", "tester"), ("review", "tester")):
            self.assertNotIn("Golden reasons", instructions.frame(kind, role, "judge", stage=3))

    def test_work_frame_has_the_developer_rules(self):
        text = instructions.frame("work", "developer", "work")
        self.assertIn("full suite is run by the engine's `run` steps", text)        # I13
        self.assertIn("Golden rule", text)                                           # §2.1
        self.assertIn("Never weaken verification", text)
        self.assertNotIn("Golden rule", instructions.frame("judge", "tester", "judge"))

    def test_work_frame_forbids_issue_references_in_commit_messages(self):
        # P3-A (P2 session 3): the push-range close-keyword check stops even on `fix: x (#42)`
        text = instructions.frame("work", "developer", "work")
        self.assertIn(instructions.COMMIT_MESSAGE_RULE, text)
        self.assertIn("`fix: x (#42)`", text)
        self.assertIn("closing keyword", text)
        for kind, role, cls in (("judge", "tester", "judge"), ("review", "tester", "judge")):
            self.assertNotIn(instructions.COMMIT_MESSAGE_RULE, instructions.frame(kind, role, cls))

    def test_review_frame_has_the_severity_core_and_the_result_rules(self):
        text = instructions.frame("review", "tester", "judge")
        for must in ("blocker", "major", "minor", "`reviewed`", "`checks`", "`verdict`",
                     "weakening verification", "may not be `n/a`", "rejected"):
            self.assertIn(must, text)

    def test_frame_is_deterministic(self):
        self.assertEqual(instructions.frame("work", "developer", "work"), instructions.frame("work", "developer", "work"))

    def test_bad_arguments_fail_closed(self):
        for args in (("nope", "tester", "judge"), ("work", "tester", "judge"), ("judge", "developer", "work"),
                     ("review", "tester", "weird"), ("review", "Tester!", "judge")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                instructions.frame(*args)


class TaskTexts(unittest.TestCase):
    def test_every_role_step_of_the_data_files_has_a_task(self):
        steps = instructions.load_start_procedure()["steps"] + instructions.load_default_template("feature")["steps"]
        for s in steps:
            if "role" in s:
                with self.subTest(step=s["id"]):
                    self.assertTrue(instructions.task_text(s["id"]).strip())

    def test_stage3_texts_are_read_from_stage_3_only(self):
        """E36: the stage-3 part (tasks/stage3/) never reaches a stage 1–2 session."""
        for step in ("analyze", "test-cases", "design", "implement", "review-design", "review-tests",
                     "review-audit", "qa"):
            with self.subTest(step=step):
                self.assertEqual(instructions.task_text(step, stage=1), instructions.task_text(step, stage=2))
                self.assertTrue(instructions.task_text(step, stage=3).startswith(instructions.task_text(step, stage=2).rstrip()))
        self.assertEqual(instructions.task_text("security-review", stage=2), "")      # the stage-2 gate had no task
        self.assertIn("`security-review`", instructions.task_text("security-review", stage=3))
        self.assertEqual(instructions.task_text("analyze"), instructions.task_text("analyze", stage=defaults.ENGINE_STAGE))
        for bad in (0, "3", True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                instructions.task_text("analyze", stage=bad)

    def test_stage3_template_step_texts(self):
        """V4 / V5: the new steps exist from stage 3 only, follow the document rules and parse."""
        new = {"diagnose": ("diagnosis.md", "Reproduction", "Root cause", "Blast radius", "square brackets"),
               "reproduce": ("repro-scope", "twice", "`repro:`", "blocked_by.kind: other", "`fix` step may not change"),
               "fix": ("repro-evidence.md", "root-cause-addressed", "Never change, move or delete a file the reproduce step wrote",
                       "blocking-discoveries.md"),
               "transform": ("verification-frozen", "Never touch an existing verification file", "Safety-net files are frozen",
                             "blocked_by.kind: other", "skeleton.md"),
               "safety-net": ("New files only", "net-scope", "must not write a snapshot", "Public behaviour only",
                              "`kind: bug`", "Frozen afterwards", "`(safety net)`")}
        for step, musts in new.items():
            with self.subTest(step=step):
                self.assertEqual(instructions.task_text(step, stage=2), "")
                text = instructions.task_text(step, stage=3)
                for m in musts:
                    self.assertIn(m, text)
                self.assertIsNone(re.search(r"\[(?:AC[ #]|must\]|should\])", text, re.I))
                acparse.parse_test_case_refs(text)
        tc = instructions.task_text("test-cases", stage=3)
        example = re.search(r"`(- C1: [^`]*\(regression\) \(AC #1\))`", tc).group(1)
        self.assertEqual(acparse.parse_test_case_refs(example), {1})              # the tag form still counts
        self.assertIn("blocking-discoveries.md", instructions.task_text("implement", stage=3))
        self.assertIn("**Refactor Issues**", tc)
        for step, check in (("review-design", "root-cause-addressed"), ("review-tests", "regression-proof"),
                            ("review-design", "structure-improved"), ("review-design", "behavior-preserved"),
                            ("review-tests", "net-public-behavior")):
            self.assertIn(f"`{check}`", instructions.task_text(step, stage=3))
            self.assertIn(check, instructions.CHECK_CATALOG)
            self.assertFalse(instructions.CHECK_CATALOG[check]["covers_diff"])

    def test_build_instruction_passes_the_stage(self):
        step = role_step("security-review", "security", checks=["security-review"])
        f = fields(role="security", outputs=[], checks=["security-review"], inputs=["in:review.diff"])
        two, three = (instructions.build_instruction(step, f, stage=s) for s in (2, 3))
        self.assertNotIn("## Task — step `security-review`", two)
        self.assertIn("## Task — step `security-review`", three)
        self.assertEqual(instructions.build_instruction(step, f), instructions.build_instruction(step, f, stage=defaults.ENGINE_STAGE))

    def test_unknown_step_has_no_task_and_bad_ids_raise(self):
        self.assertEqual(instructions.task_text("custom-step"), "")
        for bad in ("../x", "A", ""):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                instructions.task_text(bad)

    def test_tester_reference_form_is_counted_by_the_parser(self):
        """The reference form the test-cases task fixes (I6) is exactly what ac-coverage reads."""
        task = instructions.task_text("test-cases")
        examples = re.findall(r"`((?:(?:[-|]|#{1,6}) [^`\n]*)?\(AC #[^`\n]*\)[^`\n]*)`", task)
        self.assertGreaterEqual(len(examples), 4, examples)
        for ex in examples:
            with self.subTest(example=ex):
                self.assertTrue(acparse.parse_test_case_refs(ex if ex.startswith(("-", "#", "|")) else "- case " + ex),
                                ex)
        self.assertEqual(acparse.parse_test_case_refs("- C3: tapping the row opens the sheet. (AC #2)"), {2})
        self.assertEqual(acparse.parse_test_case_refs("- c (AC #2, #5)"), {2, 5})
        # the prose-mention advice of the same text is indeed not counted
        self.assertEqual(acparse.parse_test_case_refs("- C9: same limit as AC #4 here."), set())

    def test_written_forms_carry_no_square_bracket_tags(self):
        """P5 (app_a #1964): `[AC #2]` / `[must]` are undefined references to markdown lint
        (remark-lint-no-undefined-references) and the repository lint failed on the spec
        files. The texts that tell roles how to write them use parentheses only."""
        texts = {"role requirements-engineer": instructions.default_role_file("requirements-engineer")}
        for step in ("analyze", "test-cases", "design", "implement", "review-design", "review-tests",
                     "review-audit", "qa"):
            texts["task " + step] = instructions.task_text(step)
        for name, text in texts.items():
            with self.subTest(text=name):
                self.assertIsNone(re.search(r"\[(?:AC[ #]|must\]|should\])", text, re.I), name)
        role = texts["role requirements-engineer"]
        self.assertIn("(must)", role)
        self.assertIn("(should)", role)

    def test_task_texts_do_not_carry_unparseable_ac_tokens(self):
        """A model copying an example from a task text must not produce a token the parser rejects."""
        for step in ("analyze", "test-cases", "design", "implement", "review-design", "review-tests",
                     "review-audit", "qa"):
            with self.subTest(step=step):
                acparse.parse_test_case_refs(instructions.task_text(step))


class RoleFiles(unittest.TestCase):
    def test_paths(self):
        self.assertEqual(instructions.role_file_path("requirements-engineer"), ".claude/guild/roles/requirements-engineer.md")
        self.assertEqual(instructions.role_file_path("auditor"), ".claude/guild/roles/auditor.md")
        self.assertEqual(instructions.role_file_path("tech-lead"), ".claude/agents/tech-lead.md")
        for bad in ("../x", "Tech", "", None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                instructions.role_file_path(bad)

    def test_default_role_files(self):
        for role in instructions.PLUGIN_ROLES:
            with self.subTest(role=role):
                text = instructions.default_role_file(role)
                self.assertTrue(text.startswith("---\n"))
                body = instructions.strip_frontmatter(text)
                self.assertNotIn("name:", body.split("\n", 1)[0])
                self.assertNotIn("{{", text, "an unfilled placeholder would reach the model")
                self.assertIn("guild:persona:start", body)
        with self.assertRaises(KeyError):
            instructions.default_role_file("tech-lead")

    def test_requirements_engineer_example_parses(self):
        """The analysis.md shape the role file prescribes is the shape the parser accepts."""
        body = instructions.default_role_file("requirements-engineer")
        block = next(b for b in fenced_blocks(body) if "## Acceptance criteria" in b)
        a = acparse.parse_analysis(block.replace("#<issue>", "#5"))
        self.assertEqual(a["acs"], [1, 2])
        self.assertEqual(a["requirement_map"][0][1], [1, 2])
        self.assertEqual(acparse.check_analysis(a), [])
        self.assertEqual(len(a["assumptions"]), 1)

    def test_requirements_engineer_names_every_machine_field_value(self):
        body = instructions.default_role_file("requirements-engineer")
        for value in (codes.AnalysisType.values() + codes.Size.values() + codes.Risk.values()
                      + list(acparse.SPLIT_VALUES) + list(acparse.PREREQUISITE_VALUES)):
            self.assertIn(value, body)
        for hard in ("Depends on", "prerequisite: open", "ambiguous", "narrowest", "<!-- guild:plan-decision -->"):
            self.assertIn(hard, body)

    def test_requirements_engineer_risk_scope_and_external_values(self):
        """1.0.4 (audit C): risk_scope (word_app #2039) and a value a person makes in an external console (#1965) —
        a test value or placeholder, the person's work reported with by human-after-merge, never a secret."""
        body = instructions.default_role_file("requirements-engineer")
        for value in acparse.RISK_SCOPE_VALUES:
            self.assertIn(f"`risk_scope: {value}`", body)
        for hard in ("ad unit ID", "documented test value", "placeholder", "`by: human-after-merge`",
                     "`external-api-effect`", "A secret itself is never written anywhere"):
            self.assertIn(hard, body)
        self.assertNotIn("risk_scope", next(b for b in fenced_blocks(body) if "## Acceptance criteria" in b),
                         "the example stays risk low: the field is optional")

    def test_requirements_engineer_writes_safety_net(self):
        """V3 (E3): the stage-3 machine field, its markers and the refactor-only rule."""
        import inspect
        body = instructions.default_role_file("requirements-engineer")
        for value in codes.SafetyNet.values():
            self.assertIn(value, body)
        for marker in ("<!-- guild:safety-net -->", "<!-- guild:safety-net-only -->", "only with `type: refactor`"):
            self.assertIn(marker, body)
        block = next(b for b in fenced_blocks(body) if "## Acceptance criteria" in b)
        self.assertIn("\nsafety_net: none\n", block)
        a = acparse.parse_analysis(block.replace("#<issue>", "#5"))          # a stage-2 reader ignores the line
        self.assertEqual(acparse.check_analysis(a), [])
        if "stage" in inspect.signature(acparse.parse_analysis).parameters:   # session B1 (V3)
            a3 = acparse.parse_analysis(block.replace("#<issue>", "#5"), stage=3)
            self.assertEqual(a3["safety_net"], "none")
            self.assertEqual(acparse.check_analysis(a3, stage=3), [])

    def test_review_texts_say_an_allowed_removal_is_no_weakening(self):              # 1.1.5 (jli #283)
        self.assertIn("a removal exactly within one of them is not a weakening; anything beyond it still is",
                      instructions.default_role_file("auditor"))
        for step in ("review-tests", "review-audit", "qa"):
            with self.subTest(step=step):
                four = instructions.task_text(step, stage=4)
                self.assertIn("Test-change allowances of this Issue", four)
                self.assertIn("whatever `leader-decision.md` says", four)
                self.assertNotIn("Test-change allowances", instructions.task_text(step, stage=3))
                self.assertTrue(four.startswith(instructions.task_text(step, stage=3).rstrip("\n")))

    def test_auditor_carries_the_severity_core_and_the_reading_discipline(self):
        body = instructions.default_role_file("auditor")
        for must in ("blocker", "major", "minor", "[spec]", "[standards]", "weakened or vacuous tests",
                     "2000 lines", "reviewed", "test-change-review", "read-only", "blast radius"):
            self.assertIn(must, body)


LEADER_INPUT_SECTIONS = {"plan-gate": "plan_gate", "done-gate": "done_gate", "blocked": "stopped",
                         "output-format-twice": "stopped", "session-limit": "stopped",
                         "on-fail-exceeded": "stopped", "soft-budget": "budget",
                         "new-collaborator-comment": "comments"}
NEEDS_LEADER_SITUATIONS = [s for s in LEADER_INPUT_SECTIONS if s not in ("plan-gate", "done-gate")]


class LeaderFiles(unittest.TestCase):
    """Stage 2 V10: the leader role file, the frame and the three task files."""

    def test_the_leader_is_a_plugin_role_read_from_guild_exp_roles(self):
        self.assertIn("leader", instructions.PLUGIN_ROLES)
        self.assertEqual(instructions.role_file_path("leader"), ".claude/guild/roles/leader.md")
        self.assertEqual(roles.role_class("leader"), "judge")           # D10: the judge canary key and tools

    def test_role_file_shape(self):
        text = instructions.default_role_file("leader")
        body = instructions.strip_frontmatter(text)
        self.assertTrue(text.startswith("---\n"))
        self.assertNotIn("{{", text)
        self.assertIn("guild:persona:start", body)
        self.assertIn("guild:persona:end", body)
        self.assertNotIn(">>> RESULT", body)

    def test_role_file_says_the_engine_branches_on_enum_fields_only(self):
        body = instructions.default_role_file("leader")
        for must in ("branches only on the enum and boolean fields", "`note`", "`evidence`",
                     "never reads them to decide", "Binary, not hedged", "guild:plan-decision",
                     "CLOSED", "COMPLETED", "`partial`", "`unclear`", "blocker", "mandatory rule",
                     "`completed`", "`not-planned`", "no memory of earlier calls"):
            with self.subTest(must=must):
                self.assertIn(must, body)

    def test_frame_rules(self):
        frame = instructions.leader_frame()
        self.assertEqual(frame, instructions.leader_frame())
        for must in ("leader-input.json", "enum and boolean fields only", "read-only view", "no shell",
                     "`confirmed` standards bind", "2000 lines", "Untrusted text", "no secrets"):
            with self.subTest(must=must):
                self.assertIn(must, frame)
        self.assertNotIn("discoveries", frame, "the leader has no work-result fields")

    def test_every_situation_has_a_task_and_the_d9_ones_do_not(self):
        for situation in codes.LEADER_ANSWER_SCHEMAS:
            with self.subTest(situation=situation):
                self.assertTrue(instructions.leader_task_text(situation).strip())
        self.assertEqual(set(LEADER_INPUT_SECTIONS), set(codes.LEADER_ANSWER_SCHEMAS))
        for none in (codes.StopReason.RULE_UNFILLABLE.value, codes.StopReason.BASE_RED.value, "control-file", "x"):
            with self.subTest(none=none), self.assertRaises(ValueError):
                instructions.leader_task_text(none)

    def test_needs_leader_tasks_carry_the_common_part_and_only_their_own_situation(self):
        for s in NEEDS_LEADER_SITUATIONS:
            with self.subTest(situation=s):
                text = instructions.leader_task_text(s)
                self.assertIn("**Reason codes**", text)
                self.assertEqual(text.count("## Situation: "), 1)
                self.assertIn("## Situation: " + s, text)

    def test_tasks_name_the_leader_input_sections_that_exist(self):
        import json, os
        with open(os.path.join(os.path.dirname(instructions.DATA_DIR), "schemas", "leader-input.schema.json")) as f:
            props = json.load(f)["properties"]
        for situation, key in LEADER_INPUT_SECTIONS.items():
            with self.subTest(situation=situation):
                self.assertIn(key, props)
                self.assertIn(f"`{key}`", instructions.leader_task_text(situation))

    def test_reason_codes_in_the_needs_leader_table_are_real(self):
        table = instructions.leader_task_text("blocked").split("**Reason codes**")[1].split("The engine allows")[0]
        found = re.findall(r"`([a-z]+(?:-[a-z]+)+|other)`", table)
        self.assertTrue(found)
        for tok in found:
            self.assertIn(tok, codes.LeaderReason.values())

    def test_tasks_teach_only_answers_of_their_row(self):
        for situation in codes.LEADER_ANSWER_SCHEMAS:
            row = set(codes.STAGE2_ALLOWED_ANSWERS[situation])
            text = instructions.leader_task_text(situation)
            if situation in ("plan-gate", "done-gate"):
                taught = set(re.findall(r"^- `([a-z-]+)`", text, re.M)) & set(codes.LeaderAnswer.values())
                with self.subTest(situation=situation):
                    self.assertEqual(taught, row)

    def test_plan_gate_leaves_risk_to_the_engine_and_asks_for_the_row_check(self):
        text = instructions.leader_task_text("plan-gate")
        # D4 conservative: risk high goes to a human — from stage 3 except a person's work after the merge (1.0.4 audit C)
        self.assertIn("never reaches you", instructions.leader_task_text("plan-gate", stage=2))
        self.assertIn("reaches you only with `risk_scope: human-after-merge`", text)
        self.assertIn("any other `risk: high` goes to a human", text)
        self.assertIn("<!-- guild:plan-decision -->", text)
        for must in ("missing_requirements", "requirements", "covered", "analyze", "close.reason", "prerequisite"):
            self.assertIn(must, text)

    def test_done_gate_teaches_the_ac_and_discovery_codes(self):
        text = instructions.leader_task_text("done-gate")
        for v in codes.AcVerdict.values() + list(codes.STAGE2_DISPOSITIONS):      # `duplicate`: session A (E19)
            self.assertIn(f"`{v}`", text)
        self.assertIn("manual-test-checklist.md", text)

    def test_new_comment_task_teaches_every_effect(self):
        text = instructions.leader_task_text("new-collaborator-comment")
        for v in codes.CommentEffect.values():
            self.assertIn(f"`{v}`", text)

    def test_leader_texts_do_not_carry_unparseable_ac_tokens(self):
        for situation in codes.LEADER_ANSWER_SCHEMAS:
            with self.subTest(situation=situation):
                acparse.parse_test_case_refs(instructions.leader_task_text(situation))

    def test_leader_instruction(self):
        f = {"issue": 7, "step": "plan", "attempt": 1, "in_dir": "/h/in", "docs": ["docs/specs/7/analysis.md"],
             "in_files": ["leader-input.json", "issue.md"], "format_retry": 0, "errors": []}
        text = instructions.build_leader_instruction("plan-gate", f)
        self.assertTrue(text.startswith(instructions.leader_frame().rstrip()))
        self.assertLess(text.index("## Task — situation `plan-gate`"), text.index("## This call"))
        self.assertIn("Issue #7 · situation `plan-gate` · step `plan` · call 1 · role `leader`", text)
        self.assertIn("- `leader-input.json`", text)
        self.assertIn("- `docs/specs/7/analysis.md`", text)
        self.assertNotIn("rejected", text)
        self.assertEqual(text, instructions.build_leader_instruction("plan-gate", dict(f)))
        again = instructions.build_leader_instruction(
            "plan-gate", dict(f, format_retry=1, errors=["requirements-not-covering: R2 is missing"]))
        self.assertIn("Your previous answer was rejected", again)
        self.assertIn("- requirements-not-covering: R2 is missing", again)
        with self.assertRaises(ValueError):
            instructions.build_leader_instruction("base-red", f)

    def test_stage3_leader_texts_never_reach_a_stage2_call(self):
        """E36: below stage 3 the leader texts are the stage-2 files, byte for byte."""
        import os
        for situation in codes.LEADER_ANSWER_SCHEMAS:
            with self.subTest(situation=situation):
                self.assertEqual(instructions.leader_task_text(situation, stage=2),
                                 instructions.leader_task_text(situation, stage=1))
        # 1.5.6 G5 (E20): the file as _read_text fills it — its {{limit-times:plan-gate-rerun}} is the cap's word
        self.assertEqual(instructions.leader_task_text("plan-gate", stage=2),
                         instructions._read_text("tasks/plan-gate.md").rstrip() + "\n")
        with open(os.path.join(instructions.DATA_DIR, "tasks", "plan-gate.md"), encoding="utf-8") as f:
            self.assertIn("{{limit-times:plan-gate-rerun}}", f.read())
        self.assertEqual(instructions.leader_task_text("plan-gate"), instructions.leader_task_text("plan-gate", stage=defaults.ENGINE_STAGE))
        for s3 in sorted(set(codes.STAGE3_LEADER_ANSWER_SCHEMAS) - set(codes.LEADER_ANSWER_SCHEMAS)):
            with self.subTest(stage3_situation=s3), self.assertRaises(ValueError):
                instructions.leader_task_text(s3, stage=2)
        for none in ("irreversible-change", "rule-unfillable", "base-red"):
            with self.subTest(none=none), self.assertRaises(ValueError):
                instructions.leader_task_text(none, stage=3)
        f = {"issue": 7, "step": "plan", "attempt": 1}
        self.assertNotEqual(instructions.build_leader_instruction("plan-gate", f, stage=3),
                            instructions.build_leader_instruction("plan-gate", f, stage=2))

    def test_stage3_needs_leader_texts(self):
        """The stage-3 needs-leader file: one common addition, situation sections replace / add (E7)."""
        for s in NEEDS_LEADER_SITUATIONS:
            with self.subTest(situation=s):
                three = instructions.leader_task_text(s, stage=3)
                self.assertEqual(three.count("## Situation: "), 1)
                self.assertIn("## Situation: " + s, three)
                self.assertIn("**Reason codes**", three)
                self.assertIn("**Stage 3 additions**", three)
                self.assertNotIn("**Stage 3 additions**", instructions.leader_task_text(s, stage=2))
                acparse.parse_test_case_refs(three)
        blocked = instructions.leader_task_text("blocked", stage=3)
        for must in ("`repro:`", "rerun reproduce", "rerun diagnose", "`replan`", "`fix`", "`implement`", "`transform`"):
            self.assertIn(must, blocked)
        table = blocked.split("**Reason codes**")[1].split("The engine allows")[0]
        for tok in re.findall(r"`([a-z]+(?:-[a-z]+)+|other)`", table):
            self.assertIn(tok, codes.LeaderReason.values())

    def test_stage3_done_gate(self):
        """E18 (V7), E19–E21 (V8): the stage-3 done-gate text replaces the stage-2 one from stage 3."""
        import json, os
        text = instructions.leader_task_text("done-gate", stage=3)
        self.assertNotEqual(text, instructions.leader_task_text("done-gate", stage=2))
        for must in ("`included_fixes`", "`F1 … Fn`", "`keep`", "`out-of-scope`", "every included fix is `keep`",
                     "There is no `replan` here", "`blocks_current_ac`", "manual-test-checklist.md"):
            with self.subTest(must=must):
                self.assertIn(must, text)
        for v in codes.AcVerdict.values() + list(codes.DiscoveryDisposition.values()) + list(codes.FixVerdict.values()):
            if v in codes.STAGE2_DISPOSITIONS or v in codes.FixVerdict.values() or v in codes.AcVerdict.values():
                self.assertIn(f"`{v}`", text)
        taught = set(re.findall(r"^- `([a-z-]+)`", text.split("**Choosing the answer**")[1], re.M)) & set(codes.LeaderAnswer.values())
        self.assertEqual(taught, set(codes.STAGE3_ALLOWED_ANSWERS["done-gate"]))
        with open(os.path.join(os.path.dirname(instructions.DATA_DIR), "schemas", "leader-input.schema.json")) as fh:
            done = next(a for a in json.load(fh)["properties"]["done_gate"]["anyOf"] if a.get("type") == "object")
        for key in ("included_fixes", "discoveries", "requests", "runs", "reviews"):
            self.assertIn(key, done["properties"])
            self.assertIn(f"`{key}`", text)
        acparse.parse_test_case_refs(text)
        frame = instructions.frame("review", "tester", "judge", stage=3)
        self.assertIn("11. **Blocking discoveries.**", frame)

    def test_stage3_done_gate_followups(self):
        """E19–E21 (V8): four dispositions with title / duplicate_of, the candidates, the security path."""
        text = instructions.leader_task_text("done-gate", stage=3)
        for v in codes.DiscoveryDisposition.values():
            self.assertIn(f"`{v}`", text)
        for must in ("`title`", "`duplicate_of`", "`followup_candidates`", "At most five", "Offered only when there are candidates",
                     "`security` discovery is never written into the pull request", "`ignore`, with the Issue number"):
            with self.subTest(must=must):
                self.assertIn(must, text)
        import json, os
        with open(os.path.join(os.path.dirname(instructions.DATA_DIR), "schemas", "leader-input.schema.json")) as fh:
            done = next(a for a in json.load(fh)["properties"]["done_gate"]["anyOf"] if a.get("type") == "object")
        self.assertIn("followup_candidates", done["properties"])
        self.assertIn("12. **Security discoveries.**", instructions.frame("work", "developer", "work", stage=3))

    def test_stage3_rerun_session(self):
        """E28 (V11): layer 5 — `session` with rerun, its reason codes, the allowed lists."""
        text = instructions.leader_task_text("on-fail-exceeded", stage=3)
        for must in ("`session`", "allowed.models", "allowed.efforts", "`step-too-large`", "`repeated-failure`", "`other`"):
            self.assertIn(must, text)
        self.assertNotIn("`session`", instructions.leader_task_text("on-fail-exceeded", stage=2))

    def test_stage3_replan_defer(self):
        """E30 (V12, P2): `defer` with replan, its limits; the analysis' deferred section."""
        import json, os
        for s in ("blocked", "on-fail-exceeded", "soft-budget", "session-limit", "output-format-twice"):
            with self.subTest(situation=s):
                text = instructions.leader_task_text(s, stage=3)
                for must in ("`defer`", "`defer.requirement_rows`", "never every row", "once per Issue", "back to `analyze`"):
                    self.assertIn(must, text)
                self.assertNotIn("`defer`", instructions.leader_task_text(s, stage=2))
        with open(os.path.join(os.path.dirname(instructions.DATA_DIR), "schemas", "leader-input.schema.json")) as fh:
            defer = next(a for a in json.load(fh)["properties"]["defer"]["anyOf"] if a.get("type") == "object")
        self.assertIn("requirement_rows", defer["properties"])
        body = instructions.default_role_file("requirements-engineer")
        self.assertIn("## Deferred requirements", body)
        self.assertIn("(deferred R3)", body)

    def test_stage3_situations_have_their_tasks(self):
        """E13, E15 (V6): step-add-limit / step-removal-request — their leader-input section and only their row's answers."""
        import json, os
        with open(os.path.join(os.path.dirname(instructions.DATA_DIR), "schemas", "leader-input.schema.json")) as fh:
            props = json.load(fh)["properties"]
        for situation, section in (("step-add-limit", "add_limit"), ("step-removal-request", "removal")):
            with self.subTest(situation=situation):
                text = instructions.leader_task_text(situation, stage=3)
                self.assertIn(section, props)
                self.assertIn(f"`{section}`", text)
                self.assertEqual(text.count("## Situation: "), 1)
                own = text.split("## Situation: " + situation)[1]
                taught = set(re.findall(r"^- `([a-z-]+)`", own, re.M)) & set(codes.LeaderAnswer.values())
                self.assertEqual(taught, set(codes.STAGE3_ALLOWED_ANSWERS[situation]))
                acparse.parse_test_case_refs(text)
        self.assertIn("`skip_step`", instructions.leader_task_text("step-removal-request", stage=3))

    def test_every_stage3_situation_has_a_task(self):
        """With V13 every leader situation of stage 3 has its text; the human-only and D9 ones have none."""
        for situation in codes.STAGE3_LEADER_ANSWER_SCHEMAS:
            with self.subTest(situation=situation):
                self.assertTrue(instructions.leader_task_text(situation, stage=3).strip())
                instructions.build_leader_instruction(situation, {"issue": 3, "step": "pr", "attempt": 1}, stage=3)
        text = instructions.leader_task_text("pr-review", stage=3)
        self.assertIn("`pr_review`", text)
        self.assertIn("pr-review.md", text)
        for v in codes.ReviewEffect.values():
            self.assertIn(f"`{v}`", text)
        own = text.split("## Situation: pr-review")[1]
        taught = set(re.findall(r"^- `([a-z-]+)`", own, re.M)) & set(codes.LeaderAnswer.values())
        self.assertEqual(taught, set(codes.STAGE3_ALLOWED_ANSWERS["pr-review"]))
        for tok in re.findall(r"`(comment-no-effect|real-defect|upstream-gap|analysis-gap|needs-human-decision)`", own):
            self.assertIn(tok, codes.LeaderReason.values())
        self.assertIn("`skippable_steps`", instructions.leader_task_text("step-removal-request", stage=3))

    def test_stage3_plan_gate_teaches_templates_adjust_and_models(self):
        """V3 (E1–E4, E12, E28): the stage-3 plan-gate text names the answer's new fields and inputs."""
        import json, os
        text = instructions.leader_task_text("plan-gate", stage=3)
        for must in ("`adjust`", "`models`", "`new_template_candidate`", "`requested_steps`", "`templates_unusable`",
                     "`catalog`", "`safety_net`", "allowed.models", "allowed.efforts", "catalog_adds_max",
                     "any other `risk: high` goes to a human", "<!-- guild:plan-decision -->", "missing_requirements"):
            with self.subTest(must=must):
                self.assertIn(must, text)
        for name in codes.STAGE3_TEMPLATES:
            self.assertIn(f"`{name}`", text)
        for (typ, net), names in codes.TYPE_TEMPLATES.items():
            self.assertIn(f"`{typ}`", text)
        for value in ("`safety_net: none`", "`with-refactor`", "`only`"):
            self.assertIn(value, text)
        taught = set(re.findall(r"^- `([a-z-]+)`", text, re.M)) & set(codes.LeaderAnswer.values())
        self.assertEqual(taught, set(codes.STAGE3_ALLOWED_ANSWERS["plan-gate"]))
        with open(os.path.join(os.path.dirname(instructions.DATA_DIR), "schemas", "leader-input.schema.json")) as fh:
            plan_gate = next(a for a in json.load(fh)["properties"]["plan_gate"]["anyOf"] if a.get("type") == "object")
        for key in ("requested_steps", "catalog", "templates_unusable", "templates"):
            self.assertIn(key, plan_gate["properties"])
        for e in instructions.load_catalog_data()["entries"]:
            if e["class"] != "fix":
                self.assertIn(f"`{e['id']}`", text)
        acparse.parse_test_case_refs(text)

    def test_leader_instruction_for_a_needs_leader_call_has_no_other_situation(self):
        text = instructions.build_leader_instruction("soft-budget", {"issue": 3, "step": "test", "attempt": 2})
        self.assertIn("## Situation: soft-budget", text)
        self.assertNotIn("## Situation: blocked", text)
        self.assertIn("(none)", text)


class Instruction(unittest.TestCase):
    def test_judge_instruction(self):
        text = instructions.build_instruction(role_step(), fields(in_files=["issue.md"], in_dir="/h/in"))
        self.assertIn("Judge step rules", text)
        self.assertIn("## Task — step `design`", text)
        self.assertIn("Issue #7 · step `design` · attempt 1 · role `tech-lead`", text)
        self.assertIn("- `docs/specs/7/analysis.md`", text)
        self.assertIn("### Outputs — write exactly these paths and nothing else", text)
        self.assertIn("- `docs/specs/7/skeleton.md`", text)
        self.assertIn("`/h/in`", text)
        self.assertNotIn("Required checks", text)
        self.assertLess(text.index("Judge step rules"), text.index("## Task"))      # variable part last
        self.assertLess(text.index("## Task"), text.index("## This attempt"))

    def test_review_instruction_lists_checks_and_rule_marks(self):
        checks = ["diff-review", "test-change-review"]
        text = instructions.build_instruction(
            role_step("review-audit", "auditor", checks=checks),
            fields(role="auditor", checks=checks, rule_checks=["test-change-review"], outputs=[],
                   inputs=["in:review.diff"], in_files=["review.diff"], in_dir="/h/in"))
        self.assertIn("Review step rules", text)
        self.assertIn("### Required checks", text)
        self.assertIn("`diff-review`", text)
        self.assertIn("`reviewed` must cover every changed file", text)
        self.assertRegex(text, r"(?m)^- `test-change-review`[^\n]*may not be `n/a`")
        self.assertNotRegex(text, r"(?m)^- `diff-review`[^\n]*may not be `n/a`")
        self.assertIn("None: you write no file.", text)
        self.assertNotIn("in:review.diff", text)                       # engine files are not repo paths

    def test_optional_outputs_have_their_own_section(self):
        """1.1.8 (word_app #1621 / #1622): qa's optional qa-report.md is named apart from its declared outputs; the
        qa task tells when to write it, the done-gate task what to do when a project rule's file is missing."""
        step = role_step("qa", "qa", checks=["qa-acceptance"])
        kw = dict(role="qa", checks=["qa-acceptance"], outputs=["docs/specs/7/manual-test-checklist.md"])
        for stage in (2, 3, 4):
            text = instructions.build_instruction(step, fields(optional_outputs=["docs/specs/7/qa-report.md"], **kw),
                                                  stage=stage)
            head = "### Optional outputs — you may also write these paths"
            self.assertIn(head, text)
            self.assertIn("- `docs/specs/7/qa-report.md`", text[text.index(head):])
            self.assertIn("leaving one out is no failure", text)
            self.assertIn("write it to `docs/specs/<issue>/qa-report.md`, the optional output of this step", text)
            plain = instructions.build_instruction(step, fields(**kw), stage=stage)
            self.assertNotIn("Optional outputs", plain)
            dg = instructions.leader_task_text(codes.StopReason.DONE_GATE.value, stage=stage)
            self.assertIn("**A file or change the project's rules require**", dg)
            self.assertIn("`qa` for the QA record `docs/specs/<issue>/qa-report.md`", dg)
            self.assertIn("and `qa-report.md` when the QA step wrote one", dg)

    def test_command_output_evidence_comes_from_the_engine_s_repo_facts(self):
        """1.1.10 (word_app #2136): qa has no shell — it copies a rule's read-only git output from repo-facts.md and
        names what is missing; the done gate reruns qa for evidence repo-facts.md holds and escalates "no shell" only
        when the file does not hold it."""
        step = role_step("qa", "qa", checks=["qa-acceptance"])
        kw = dict(role="qa", checks=["qa-acceptance"], outputs=["docs/specs/7/manual-test-checklist.md"],
                  in_files=["review.diff", "repo-facts.md"])
        for stage in (2, 3, 4):
            text = instructions.build_instruction(step, fields(**kw), stage=stage)
            self.assertIn("- `repo-facts.md`", text)                       # listed with the engine files
            self.assertIn("**Command output as evidence**: you have no shell", text)
            self.assertIn("take it from `repo-facts.md` (engine folder)", text)
            self.assertIn("copy the `$ git …` line and the output under it as is", text)
            self.assertIn("Never retype or invent output; when the command the rule asks for is not in "
                          "`repo-facts.md`, write exactly which one is missing", text)
            dg = instructions.leader_task_text(codes.StopReason.DONE_GATE.value, stage=stage)
            self.assertIn("**Command output a project rule requires as evidence**", dg)
            self.assertIn("is a `rerun` of the step that writes the record (`qa` for `qa-report.md`)", dg)
            self.assertIn("not an `escalate` because a role \"has no shell\"", dg)
            self.assertIn("`escalate` for missing command output only when `repo-facts.md` does not hold it", dg)
            self.assertIn("`repo-facts.md` holds the raw output of read-only git commands the engine ran", dg)

    def test_a_project_rule_s_file_and_command_output_belong_to_the_step_with_a_shell(self):
        """1.1.11 (rule-coverage #3 / #4 / #31): a rule that wants release notes changed and a script's raw output
        pasted "in the QA step" — the developer does both (the only shell, the only repository writer), qa copies,
        the done gate reruns the step that CAN produce it even when the repository's leader text names another, a
        judge or reviewer never invents a command's output."""
        dev = role_step("implement", "developer")
        for stage in (2, 3, 4):
            work = instructions.build_instruction(dev, fields(role="developer", in_files=["repo-facts.md"]), stage=stage)
            self.assertIn("**What the project's rules require of this change is yours** — whichever step the rule "
                          "names", work)
            self.assertIn("even when the rule says \"the QA step\" or another role", work)
            self.assertIn("into `docs/specs/<issue>/execute-evidence.md` (or the file the rule names)", work)
            self.assertIn("Run the command again after your last edit of the file it checks", work)
            self.assertIn("- `repo-facts.md` — raw output of read-only git commands the engine ran", work)
            judge = instructions.build_instruction(role_step("test-cases", "tester"),
                                                   fields(role="tester", outputs=["docs/specs/7/test-cases.md"]),
                                                   stage=stage)
            self.assertIn("**Commands you cannot run.**", judge)
            qa = instructions.build_instruction(role_step("qa", "qa", checks=["qa-acceptance"]),
                                                fields(role="qa", checks=["qa-acceptance"],
                                                       outputs=["docs/specs/7/manual-test-checklist.md"]), stage=stage)
            self.assertIn("**Commands you cannot run.**", qa)
            self.assertIn("is not yours even when the rule says \"in the QA step\"", qa)
            self.assertIn("`<command>: developer step — not produced`", qa)
            self.assertIn("pastes the command and its raw output into `docs/specs/<issue>/execute-evidence.md`", qa)
            dg = instructions.leader_task_text(codes.StopReason.DONE_GATE.value, stage=stage)
            self.assertIn("**This holds over this repository's own leader text**", dg)
            self.assertIn("(for example \"`rerun qa`\" for release notes) that cannot write that path or run that "
                          "command, rerun the step that can instead", dg)
            self.assertIn("is a `rerun` of the developer step, with `note` naming the command", dg)
            self.assertIn("even when the rule says \"the QA step\": qa writes only its record", dg)
            self.assertIn("`execute-evidence.md` (when the branch has it)", dg)

    def test_cost_is_no_reason_to_escalate_and_a_narrow_fix_is_a_narrow_rerun(self):
        """1.1.12 (word_app #2134): the done-gate leader escalated a one-line release-note fix as
        needs-human-decision because a rerun had cost about $10 and the Issue was at $26.43 of $36.88. From stage 3 the
        done gate and every needs-leader situation say: a fix a step can make is a rerun whatever the cost, the engine
        stops at the absolute budget by itself, needs-human-decision is the human's list only, a used-up rerun count
        is repeated-failure; the done gate and soft-budget texts say a narrow fix reruns narrowly. Stage 2 unchanged."""
        human = ("leaving out a requirement without a follow-up Issue; a product decision the Issue does not make "
                 "(behaviour, policy, wording, a user interface with several right answers)")
        for stage in (3, 4):
            dg = instructions.leader_task_text(codes.StopReason.DONE_GATE.value, stage=stage)
            self.assertIn("- **Cost is not a reason to stop.** A defect a step of the procedure can fix is a `rerun` "
                          "whatever the Issue has cost so far — a one-line fix included.", dg)
            self.assertIn("Never `escalate` because a rerun might reach it — a forecast is not a human decision", dg)
            self.assertIn("the engine stops by itself when the absolute budget is reached", dg)
            self.assertIn("`needs-human-decision` when the answer needs one of: " + human, dg)
            self.assertIn("something hard to reverse (a database or data migration, an external publication, a merge); "
                          "weakening security or breaking a public API; deleting a test without a basis.", dg)
            self.assertIn("A mechanical fix — wording that must match a rule, a source text or a label, a length "
                          "limit, a missing file or record a step can write — is none of these: it is a `rerun`", dg)
            self.assertIn("when it is gone, `escalate` with reason `repeated-failure` and the `rerun` you would answer "
                          "as `recommendation`", dg)
            self.assertIn("So a narrow fix is a narrow rerun: when the developer changes only prose documents — at "
                          "most 20 lines outside `docs/specs/<issue>/`", dg)
            self.assertIn("To have one review look again at something that did not change, `rerun` from that review.",
                          dg)
            self.assertNotIn("when it is gone, `escalate`.", dg)
            for situation in ("soft-budget", "blocked", "on-fail-exceeded", "session-limit", "step-add-limit"):
                t = instructions.leader_task_text(situation, stage=stage)
                self.assertIn("- **Cost and counts are not a human decision.** `needs-human-decision` is for what "
                              "only a human may decide: " + human, t)
                self.assertIn("A rerun count the engine set that is used up is `repeated-failure`, not "
                              "`needs-human-decision`.", t)
            soft = instructions.leader_task_text("soft-budget", stage=stage)
            self.assertIn("— also when the remaining steps may cost as much again: the absolute budget is not in your "
                          "hands", soft)
            self.assertIn("a forecast that it will be reached is no reason to stop earlier", soft)
            self.assertNotIn("or the remaining work is as large as what was spent", soft)
        from gxengine import reviewreuse
        self.assertEqual(reviewreuse.PROSE_LINES_MAX, 20)          # the number the done-gate text names
        dg2 = instructions.leader_task_text(codes.StopReason.DONE_GATE.value, stage=2)
        soft2 = instructions.leader_task_text("soft-budget", stage=2)
        self.assertNotIn("Cost is not a reason to stop", dg2)
        self.assertIn("or the remaining work is as large as what was spent", soft2)

    def test_no_template_for_the_kind_of_work_is_no_reason_to_escalate(self):
        """1.1.14 (jli #263): an Issue that changed only docs/specs/185/ux.md, its AC forbidding code and test
        changes, was analysed as `type: feature`; the plan-gate leader escalated needs-human-decision because docs has
        no template ("a bypass the leader cannot decide alone") while recommending plan itself. From stage 3 the plan
        gate says: plan the closest template, the exception and the AC to keep in `note`, escalate only for the
        human's list; "the work type has no template" is no escalate reason. Stage 4 analyze asks for the reason in
        the assumptions. Stage 2 texts unchanged."""
        for stage in (3, 4):
            pg = instructions.leader_task_text(codes.StopReason.PLAN_GATE.value, stage=stage)
            self.assertIn("**No template for the kind of work is not a reason to stop** (1.1.14, jli #263). When no "
                          "template matches the Issue's kind of work — for example an Issue that changes only "
                          "documents or configuration — plan the closest offered template (`feature` for those", pg)
            self.assertIn("Write in `note` the exception and the acceptance criteria the steps must keep", pg)
            self.assertIn("A template that does not fit is not by itself a reason to `escalate`: escalate only when "
                          "the answer needs what only a human may decide — leaving out a requirement without a "
                          "follow-up Issue; a product decision the Issue does not make; something hard to reverse; "
                          "weakening security or breaking a public API; deleting a test without a basis.", pg)
            self.assertIn("— a template that does not fit the kind of work is not one (plan the closest, above)", pg)
            self.assertIn("For a type without a template, `rerun analyze` naming the closest type that has one", pg)
            self.assertNotIn("the work type has no template", pg)
            self.assertNotIn("the answer is `rerun analyze`, `close-as-decided` or `escalate`", pg)
        an4 = instructions.task_text("analyze", stage=4)
        self.assertIn("When no type's template matches the kind of work (an Issue that changes only documents or "
                      "configuration), choose the closest type — `feature` — and say why in `## Assumptions`", an4)
        for stage in (2, 3):
            self.assertNotIn("closest type", instructions.task_text("analyze", stage=stage))
        pg2 = instructions.leader_task_text(codes.StopReason.PLAN_GATE.value, stage=2)
        self.assertNotIn("closest", pg2)
        self.assertNotIn("No template for the kind of work", pg2)

    def test_test_change_allowances_reach_the_judges_of_stage_4(self):
        """1.1.5 (jli #283): the Issue's applied allowances are listed in a stage-4 judge / review instruction with
        the rule they carry, and the weakening checks' lines point at them; none → no section; never before stage 4
        or for the developer."""
        checks = ["diff-review", "test-change-review"]
        allow = [{"path": "apps/x/utils.test.ts", "by": "leader", "basis": "issue-requires", "ac": 1,
                  "reason": "AC 1 deletes the duplicated cases"},
                 {"path": "test/h_test.py", "by": "human", "basis": None, "ac": None, "reason": None}]
        step = role_step("review-audit", "auditor", checks=checks)

        def build(stage, **kw):
            return instructions.build_instruction(step, fields(role="auditor", checks=checks, outputs=[], **kw),
                                                  stage=stage)
        text = build(4, test_change_allowances=allow)
        self.assertIn(instructions.ALLOWANCES_HEAD, text)
        self.assertIn("- `apps/x/utils.test.ts` — by the leader, basis issue-requires, AC #1: AC 1 deletes the "
                      "duplicated cases", text)
        self.assertIn("- `test/h_test.py` — by a human", text)
        self.assertIn("is not a weakening for `test-quality`, `test-change-review` or `diff-review`. Anything beyond "
                      "it still is", text)
        self.assertIn("- `test-change-review` — every change to a test, snapshot, baseline image or verification "
                      "config keeps or strengthens what it verifies — a removal exactly within the Issue's test-change "
                      "allowances (below) is not a weakening", text)
        for plain in (build(4), build(3)):
            self.assertNotIn(instructions.ALLOWANCES_HEAD, plain)
            self.assertNotIn("test-change allowances", plain)
        self.assertEqual(build(4, test_change_allowances=[]), build(4))
        with self.assertRaises(ValueError):
            build(3, test_change_allowances=allow)
        with self.assertRaises(ValueError):
            instructions.build_instruction(role_step("transform", "developer"),
                                           fields(role="developer", test_change_allowances=allow), stage=4)

    def test_work_instruction(self):
        text = instructions.build_instruction(
            role_step("implement", "developer"),
            fields(role="developer", outputs=[], inputs=["docs/specs/7/skeleton.md"]))
        self.assertIn("Work step rules (developer)", text)
        self.assertIn("the committed change on this branch", text)
        self.assertIn("Sandbox and toolchain", text)
        self.assertNotIn("### Repository commands", text)

    def test_work_instruction_shows_the_repository_toolchain(self):
        """P5 F2: the developer sees the named commands' text (their PATH / HOME prefix) and
        the variable names the engine set; a judge never gets the section."""
        cmd = 'export PATH="$GLD_FLUTTER_ROOT/bin:$PATH"; export HOME="$GLD_HOME"; flutter test'
        tc = {"commands": {"test": cmd, "lint": "flutter analyze"}, "env_names": ["GLD_FLUTTER_ROOT", "GLD_HOME"]}
        text = instructions.build_instruction(role_step("implement", "developer"),
                                              fields(role="developer", outputs=[]), toolchain=tc)
        self.assertIn("### Repository commands", text)
        self.assertIn(cmd, text)
        self.assertIn("`GLD_FLUTTER_ROOT`, `GLD_HOME`", text)
        self.assertLess(text.index("Sandbox and toolchain"), text.index("### Repository commands"))
        with self.assertRaises(ValueError):
            instructions.build_instruction(role_step(), fields(), toolchain=tc)
        self.assertEqual(instructions.toolchain_section({"commands": {}, "env_names": []}), "")

    def test_returned_and_reentry_and_facts(self):
        text = instructions.build_instruction(
            role_step("implement", "developer"),
            fields(role="developer", outputs=[], facts={"b": 2, "a": "x" * 5000, "flaky": ["test"]},
                   returned={"from_step": "test", "from_attempt": 1, "code": "check-failed",
                             "detail": "run-nonzero", "errors": ["e1", "e2"]},
                   reentry={"forward_only": False, "dirty_files": ["src/a.py", "src/b.py"]}))
        self.assertIn("comes back from step `test` (attempt 1), failure code `check-failed`", text)
        self.assertIn("- e1\n- e2", text)
        self.assertIn("NO — check the history", text)
        self.assertIn("- `src/a.py`\n- `src/b.py`", text)
        self.assertLess(text.index("- a:"), text.index("- b:"))        # sorted facts
        self.assertIn("more characters]", text)                          # long facts are clipped
        self.assertIn('- flaky: ["test"]', text)

    def test_clean_reentry(self):
        text = instructions.build_instruction(
            role_step("implement", "developer"),
            fields(role="developer", outputs=[], reentry={"forward_only": True, "dirty_files": []}))
        self.assertIn("The tree was clean when this attempt started.", text)

    def test_deterministic(self):
        a = instructions.build_instruction(role_step(), fields(facts={"x": 1, "y": 2}))
        b = instructions.build_instruction(role_step(), fields(facts={"y": 2, "x": 1}))
        self.assertEqual(a, b)

    def test_custom_step_without_a_task_still_gets_the_frame(self):
        text = instructions.build_instruction(role_step("custom-step"), fields(step="custom-step"))
        self.assertIn("These rules win over your role file", text)
        self.assertNotIn("## Task", text)

    def test_only_role_steps_and_valid_roles(self):
        with self.assertRaises(ValueError):
            instructions.build_instruction({"id": "test", "kind": "run", "name": "test"}, fields())
        with self.assertRaises(ValueError):
            instructions.build_instruction({"id": "x", "kind": "role"}, fields(role=None))

    def test_accepts_objects_with_attributes(self):
        class S:
            id = "design"
            kind = "role"
            name = "tech-lead"
            checks = []
        self.assertIn("step `design`", instructions.build_instruction(S(), fields()))


class SystemPrompt(unittest.TestCase):
    def test_order_and_frontmatter(self):
        text = instructions.system_prompt("ROOT", "DOT", "---\nname: x\n---\nBODY")
        self.assertLess(text.index("ROOT"), text.index("DOT"))
        self.assertLess(text.index("DOT"), text.index("BODY"))
        self.assertNotIn("name: x", text)
        self.assertIn("# Repository instructions — CLAUDE.md", text)
        self.assertIn("# Your role file", text)

    def test_missing_parts_are_skipped(self):
        self.assertEqual(instructions.system_prompt(None, "", "BODY"), "# Your role file\n\nBODY\n")
        self.assertEqual(instructions.system_prompt("ROOT", None, None), "# Repository instructions — CLAUDE.md\n\nROOT\n")
        self.assertEqual(instructions.system_prompt(None, None, None), "")
        self.assertEqual(instructions.system_prompt("  \n", "", ""), "")

    def test_claude_md_is_not_frontmatter_stripped(self):
        self.assertIn("---\nkeep: me\n---", instructions.system_prompt("---\nkeep: me\n---\nrules", None, "B"))

    def test_strip_frontmatter(self):
        s = instructions.strip_frontmatter
        self.assertEqual(s("---\na: b\n---\nbody\n"), "body\n")
        self.assertEqual(s("---\r\na: b\r\n---\r\n\r\nbody"), "body")
        self.assertEqual(s("﻿---\na: 1\n...\nbody"), "body")
        self.assertEqual(s("no frontmatter\n---\nrule\n"), "no frontmatter\n---\nrule\n")
        self.assertEqual(s("---\n---\nempty header"), "empty header")
        with self.assertRaises(ValueError):
            s("---\na: b\nnever closed")


class DataLoaders(unittest.TestCase):
    def test_start_procedure_and_templates_load(self):
        start = instructions.load_start_procedure()
        self.assertEqual([s["id"] for s in start["steps"]], ["analyze", "ac-format", "plan"])
        # the default is defaults.ENGINE_STAGE (3 since Q4): every template; stages 1-2 know only feature
        self.assertEqual(instructions.default_template_names(), sorted(codes.STAGE3_TEMPLATES))
        self.assertEqual(instructions.load_default_template("bug")["template"], "bug")
        for stage in (1, 2):
            self.assertEqual(instructions.default_template_names(stage), ["feature"])
            self.assertEqual(instructions.load_default_template("feature", stage)["template"], "feature")
            with self.assertRaises(KeyError):
                instructions.load_default_template("bug", stage)
        with self.assertRaises(KeyError):
            instructions.load_default_template("../start")

    def test_catalog_has_every_required_check(self):
        for rc in codes.RequiredCheck.values():
            self.assertIn(rc, instructions.CHECK_CATALOG)

    def test_slim_review_diff_by_checks(self):
        """1.2.0 D6s: decided by the checks alone (no step id) — catalog checks without `slim_diff: False`; an
        unknown check, or none, keeps the whole diff."""
        S = instructions.slim_review_diff
        self.assertTrue(S(["design-conformance"]))
        self.assertTrue(S(["test-quality", "test-change-review"]))
        self.assertFalse(S([]))
        self.assertFalse(S(None))
        self.assertFalse(S(["design-conformance", "repo-own-check"]))
        with mock.patch.dict(instructions.CHECK_CATALOG,
                             {"test-quality": dict(instructions.CHECK_CATALOG["test-quality"], slim_diff=False)}):
            self.assertFalse(S(["design-conformance", "test-quality"]))
        self.assertEqual({c for c, m in instructions.CHECK_CATALOG.items() if m.get("slim_diff", True) is False},
                         set(), "no catalog check judges a change to the Issue's own documents today")

    def test_slim_review_diff_of_every_step_that_reads_the_review_diff(self):
        """1.2.0 D6s, the table of the report: every step contract (data/steps) and catalog step whose reads have
        in:review.diff, per template, with what slim_review_diff says of its checks. The done-gate is the leader's
        check step — its review diff (driver._done_gate_request) is not a role's and is never slimmed."""
        got = {}
        for name in sorted(os.listdir(os.path.join(instructions.DATA_DIR, "steps"))):
            with open(os.path.join(instructions.DATA_DIR, "steps", name), encoding="utf-8") as f:
                c = json.load(f)
            if c.get("kind") != codes.StepKind.ROLE.value:
                continue
            forms = [("-", c)] + sorted((c.get("templates") or {}).items())
            for tpl, form in forms:
                reads = [r["path"] for r in form.get("reads") or ()]
                if "in:review.diff" in reads:
                    checks = list(form.get("checks") or c.get("checks") or ())
                    got[f"{c['id']}/{tpl}"] = (sorted(checks), instructions.slim_review_diff(checks))
        self.assertEqual({k: v[1] for k, v in got.items()}, {k: True for k in got}, got)
        self.assertEqual(sorted({k.split("/")[0] for k in got}),
                         ["data-review", "i18n-review", "infra-review", "performance-review", "qa", "review-audit",
                          "review-design", "review-tests", "security-review", "ux-review"])

    def test_every_template_role_has_model_and_effort_defaults(self):
        steps = instructions.load_start_procedure()["steps"] + instructions.load_default_template("feature")["steps"]
        for s in steps:
            role = s.get("role")
            if role:
                with self.subTest(role=role):
                    self.assertTrue(role in roles.model_effort_table(1) or any(k.startswith(role + "/") for k in roles.model_effort_table(1)))


class Contract(unittest.TestCase):
    """1.4.0 P5: a repository's `task:<step>` overrides — one section after the task text; none, the text of before."""

    def test_the_section(self):
        self.assertEqual(instructions.contract_section([]), "")
        self.assertEqual(instructions.contract_section([("ov-1", "  \n")]), "")
        sec = instructions.contract_section([("ov-1", "- a\n"), ("ov-2", "- b\n")])
        self.assertTrue(sec.startswith("## Repository guidance (repository contract ov-1, ov-2)\n\n"))
        self.assertIn(instructions.CONTRACT_LEAD, sec)
        self.assertTrue(sec.endswith("- a\n\n- b"))

    def test_its_place_and_the_default(self):
        step = role_step()
        before = instructions.build_instruction(step, fields(), stage=4)
        self.assertEqual(instructions.build_instruction(step, fields(), stage=4, contract=()), before)
        got = instructions.build_instruction(step, fields(), stage=4, contract=[("ov-1", "- golden\n")])
        sec = instructions.contract_section([("ov-1", "- golden\n")])
        self.assertEqual(got.replace(sec + "\n\n", ""), before)
        self.assertLess(got.index("## Task — step `design`"), got.index(sec))
        self.assertLess(got.index(sec), got.index("## This attempt"))


if __name__ == "__main__":
    unittest.main()
