"""1.2.0 W0 (plan-4-5 §2, §3 W0): the edition switch of the instruction texts — role-text-v2.

Golden   every instruction text the engine builds (each role step of the start procedure, every plugin template and
         the catalog, at every stage; the frames; the plugin role bodies; the leader task texts) has the sha256 of
         tests/fixtures/instructions/role-text-v2-golden.json — `off` with no switch (the texts of before W0, byte for
         byte), `on` with role-text-v2 among the switches (stages 3–4: the switch needs disclosure).
Edition  on, a text the plugin has a v2 file of is that file (A4 tokens filled), every other is the one of before; the
         frames' {{engine-checks}} is filled in every step instruction; no `{{` reaches a session.
Checks   review-design gets its switched checks at the plan (switched_template, data/switches/role-text-v2.json) and its
         v2 task only with them; a repository's own checks keep the task of before.

Regenerate the fixture (only when a text change is meant):  python3 -B -m tests.test_role_text_v2 --write
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

from gxengine import codes, instructions, replay, replay_variants, roles

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "instructions", "role-text-v2-golden.json")
ROLE_TEXT_V2 = "role-text-v2"
STAGES = (1, 2, 3, 4)
ON_STAGES = (3, 4)
ON = (ROLE_TEXT_V2,)


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _role_steps(stage, switches=()):
    """(source, raw step) of every role step the engine of `stage` can run: the start procedure, every plugin
    template (with role-text-v2: as the plan makes it — instructions.switched_template), and (stage 3+) every catalog
    entry."""
    out = [("start", s) for s in instructions.load_start_procedure(stage)["steps"]]
    for name in instructions.default_template_names(stage):
        raw = instructions.load_default_template(name, stage)
        if ROLE_TEXT_V2 in switches:                       # 1.3.0 C1: the innermost template switch's block
            raw = instructions.switched_template(raw, stage, instructions.template_switch(switches))
        out += [(name, s) for s in raw["steps"]]
    if stage >= 3:
        out += [("catalog", dict(e, outputs=e.get("outputs") or [], checks=e.get("checks") or []))
                for e in instructions.load_catalog_data()["entries"]]
    return [(src, s) for src, s in out if s.get("role")]


def _fields(step, stage, rich):
    """The brief fields of one attempt: `rich` adds an engine-rule check, facts, a return and (stage 4, judges) an
    allowance — every section after the task text."""
    role = step["role"]
    rc = roles.role_class(role)
    inputs = list(step.get("inputs") or [])
    f = {"issue": 42, "attempt": 2 if rich else 1, "role": role, "role_class": rc,
         "inputs": inputs, "in_dir": "/records/42/runs/x/2/in",
         "in_files": [i[len(codes.IN_PREFIX):] for i in inputs if i.startswith(codes.IN_PREFIX)],
         "outputs": list(step.get("outputs") or []), "checks": list(step.get("checks") or []),
         "rule_checks": [], "facts": {}, "returned": None, "reentry": None}
    if rich:
        if f["checks"]:
            f["rule_checks"] = [f["checks"][0]]
        f["facts"] = {"changed_files": ["lib/a.dart"]}
        f["returned"] = {"from_step": "review-audit", "from_attempt": 1, "code": "check-failed",
                         "detail": "verdict-block", "errors": ["major: lib/a.dart: x"]}
        if stage >= codes.STAGE4 and rc != codes.RoleClass.WORK.value:
            f["test_change_allowances"] = [{"path": "test/a_test.dart", "by": "leader", "basis": "ac", "ac": 1,
                                            "reason": "AC 1 changes the pinned behaviour"}]
    return f


def golden_texts(switches=()):
    """{key: text} of every instruction text above, built with `switches`."""
    out = {}
    for stage in STAGES if ROLE_TEXT_V2 not in switches else ON_STAGES:
        for src, step in _role_steps(stage, switches):
            for rich in (False, True):
                key = f"s{stage}/{src}/{step['id']}" + ("/rich" if rich else "")
                out[key] = instructions.build_instruction({"id": step["id"]}, _fields(step, stage, rich),
                                                          stage=stage, switches=switches)
        for kind, rc in (("work", "work"), ("judge", "judge"), ("review", "judge")):
            role = "developer" if kind == "work" else "tester"
            out[f"s{stage}/frame/{kind}"] = instructions.frame(kind, role, rc, stage, switches)
        if stage >= 2:
            known = codes.leader_answer_schemas(stage) if stage >= 3 else codes.LEADER_ANSWER_SCHEMAS
            for sit in sorted(set(known) | set(instructions.LEADER_TASK_FILES)):
                try:
                    out[f"s{stage}/leader/{sit}"] = instructions.leader_task_text(sit, stage, switches)
                except ValueError:
                    continue
    for role in instructions.PLUGIN_ROLES:
        out[f"role/{role}"] = instructions.default_role_file(role, switches)
    return out


def golden(switches=()):
    return {k: _sha(v) for k, v in sorted(golden_texts(switches).items())}


def _fixture():
    with open(FIXTURE, encoding="utf-8") as f:
        return json.load(f)


class Golden(unittest.TestCase):
    def test_off_is_the_texts_of_before(self):
        """No switch: every text is the one of before W0, byte for byte."""
        want, got = _fixture()["off"], golden()
        self.assertEqual(sorted(got), sorted(want))
        self.assertEqual([k for k in want if got[k] != want[k]], [])

    def test_on(self):
        want, got = _fixture()["on"], golden(ON)
        self.assertEqual(sorted(got), sorted(want))
        self.assertEqual([k for k in want if got[k] != want[k]], [])

    def test_on_below_stage_3_is_refused(self):
        step = instructions.load_default_template("feature", 2)["steps"][0]
        with self.assertRaises(ValueError):
            instructions.build_instruction({"id": step["id"]}, _fields(step, 2, False), stage=2, switches=ON)


def _v2(rel):
    return os.path.isfile(os.path.join(instructions.DATA_DIR, rel.replace("/", "/v2/", 1)))


class Edition(unittest.TestCase):
    def test_a_v2_file_is_read_with_the_switch_only(self):
        for rel in ("tasks/review-tests.md", "tasks/stage3/fix.md", "frames/review.md", "frames/common.md",
                    "roles/auditor.md"):
            with self.subTest(rel=rel):
                self.assertTrue(_v2(rel))
                v2 = rel.replace("/", "/v2/", 1)
                self.assertEqual(instructions._edition(rel), rel)
                self.assertEqual(instructions._edition(rel, ("allow-test-change",)), rel)
                self.assertEqual(instructions._edition(rel, ON), v2)
                self.assertEqual(instructions._read_text(rel, ON),               # 1.3.0 K1: its {{knowledge:…}} off
                                 instructions.policyknowledge.expand(
                                     instructions.allowance.expand(instructions._read_data(v2), {"switches": ON}), ON))
        for rel in ("frames/work.md", "tasks/stage3/review-tests.md", "roles/leader.md"):
            with self.subTest(rel=rel):
                self.assertFalse(_v2(rel))
                self.assertEqual(instructions._edition(rel, ON), rel)

    def test_the_plugin_role_file_named_in_the_brief(self):
        self.assertEqual(instructions.plugin_role_file("auditor"), "data/roles/auditor.md")
        self.assertEqual(instructions.plugin_role_file("auditor", ON), "data/roles/v2/auditor.md")
        self.assertEqual(instructions.plugin_role_file("leader", ON), "data/roles/leader.md")

    def test_on_only_v2_steps_change(self):
        """A text changes with the switch only where a v2 file is read: the common frame (1.2.0 R9: every step and
        every frame — its rule 7 names the blocker kinds), the frames judge / review, a task with a v2 file, a role
        body with one. The leader texts and a role body with no v2 file stay."""
        off, on = golden_texts(), golden_texts(ON)
        self.assertTrue(_v2("frames/common.md"))
        for key, text in on.items():
            parts = key.split("/")
            with self.subTest(key=key):
                if parts[1] == "leader" or key in ("role/leader", "role/requirements-engineer"):
                    self.assertEqual(text, off[key])
                elif parts[0] != "role":
                    self.assertNotEqual(text, off[key])

    def test_no_token_reaches_a_session(self):
        for key, text in golden_texts(ON).items():
            if "/frame/" in key:
                continue                   # frame() alone keeps {{engine-checks}} for build_instruction to fill
            with self.subTest(key=key):
                self.assertNotIn("{{", text)

    def test_engine_checks_once_in_each_writer_and_review(self):
        for key, text in golden_texts(ON).items():
            if "/frame/" in key or key.startswith("role/") or "/leader/" in key:
                continue
            with self.subTest(key=key):
                judge = "## Judge step rules" in text or "## Review step rules" in text
                self.assertEqual(text.count(instructions.ENGINE_CHECKS_HEAD), 1 if judge else 0)

    def test_the_closest_type_is_stage_4_s(self):
        """1.2.0 W0 risk 2: the closest-type rule (1.1.14, jli #263) is stage 4's (tasks/stage4/analyze.md) — the v2
        analyze task does not bring it to stage 3; stage 4 reads it once, from the stage-4 part of before (it has no v2
        file: the only difference was that rule)."""
        rule = "choose the closest type"
        for stage, sw in ((3, ()), (3, ON), (4, ()), (4, ON)):
            with self.subTest(stage=stage, on=bool(sw)):
                self.assertEqual(instructions.task_text("analyze", stage, sw).count(rule), 1 if stage == 4 else 0)
        self.assertEqual(instructions.task_text("analyze", 4, ON),
                         "\n\n".join(instructions._read_text(r, ON).rstrip()
                                      for r in ("tasks/analyze.md", "tasks/stage4/analyze.md")) + "\n")
        self.assertTrue(_v2("tasks/analyze.md"))
        self.assertFalse(_v2("tasks/stage4/analyze.md"))


class Writers(unittest.TestCase):
    def test_a_writer_is_told_the_run_steps_that_return_to_it(self):
        self.assertEqual(instructions._returning_runs("analyze", 4), [("ac-format", 2)])
        self.assertEqual(instructions._returning_runs("test-cases", 4), [("ac-coverage", 2)])
        self.assertEqual(instructions._returning_runs("design", 4), [])
        text = instructions.engine_checks_section("judge", "analyze", ["docs/specs/{issue}/analysis.md"], 4)
        self.assertIn("run step `ac-format`", text)
        self.assertIn("(at most 2 times)", text)

    def test_the_issue_procedure_and_the_repository_cap(self):
        """1.5.6 G5 (E20): "at most N times" is this Issue's — its procedure's run steps (a repository's procedure copy)
        with the repository's `limit:on-fail` override — through the brief field `returning_runs`, which the driver
        writes only when that differs from the plugin's (so the instruction of before stays byte for byte)."""
        from gxengine import defaults, driver, procedure
        self.addCleanup(defaults.set_limit_overlay, {})

        def run(rid, back, most):
            return procedure.Step({"id": rid, "run": rid, "on_fail": {"back_to": back, "max": most}})
        analyze = types.SimpleNamespace(id="analyze", role_class="judge")
        env = types.SimpleNamespace(stage=4, proc=types.SimpleNamespace(steps=[run("ac-format", "analyze", 2)]))
        self.assertIsNone(driver._returning_runs_field(env, analyze, []), "the plugin's: no field")
        defaults.set_limit_overlay({"on-fail": 1})
        self.assertEqual(driver._returning_runs_field(env, analyze, []), [{"step": "ac-format", "max": 1}])
        defaults.set_limit_overlay({})
        env.proc.steps = [run("ac-format", "analyze", 3), run("lint-ac", "analyze", 1)]
        field = driver._returning_runs_field(env, analyze, [])
        self.assertEqual(field, [{"step": "ac-format", "max": 3}, {"step": "lint-ac", "max": 1}])
        self.assertIsNone(driver._returning_runs_field(env, analyze, ["diff-review"]), "a review: no such line")
        self.assertIsNone(driver._returning_runs_field(env, types.SimpleNamespace(id="implement", role_class="work"),
                                                       []))
        step = next(s for s in instructions.load_start_procedure(4)["steps"] if s["id"] == "analyze")
        f = _fields(step, 4, False)
        before = instructions.build_instruction({"id": "analyze"}, f, stage=4, switches=ON)
        self.assertIn("(at most 2 times).", before)
        text = instructions.build_instruction({"id": "analyze"}, dict(f, returning_runs=field), stage=4, switches=ON)
        self.assertIn("run step `ac-format` checks what you wrote; when it fails, this step runs again with its "
                      "failure (at most 3 times).", text)
        self.assertIn("run step `lint-ac`", text)
        self.assertNotIn("(at most 2 times)", text)
        none = instructions.build_instruction({"id": "analyze"}, dict(f, returning_runs=[]), stage=4, switches=ON)
        self.assertNotIn("run step", none)
        self.assertEqual(instructions.build_instruction({"id": "analyze"}, dict(f, returning_runs=[
            {"step": "ac-format", "max": 2}]), stage=4, switches=ON), before)

    def test_a_review_section(self):
        text = instructions.engine_checks_section("review", "qa", ["docs/specs/{issue}/manual-test-checklist.md"], 4)
        self.assertIn("`reviewed` holds at least one file", text)
        self.assertIn("each output file declared below exists", text)
        self.assertNotIn("each output file", instructions.engine_checks_section("review", "review-tests", [], 4))
        with self.assertRaises(ValueError):
            instructions.engine_checks_section("work", "implement", [], 4)


class Checks(unittest.TestCase):
    SWITCHED = {"feature": ["simplicity-consistency"], "bug": ["root-cause-addressed", "simplicity-consistency"],
                "refactor": ["structure-improved", "behavior-preserved", "simplicity-consistency"],
                "refactor-net": ["structure-improved", "behavior-preserved", "simplicity-consistency"]}

    def test_the_plan_gets_the_switched_checks(self):
        for name, want in self.SWITCHED.items():
            with self.subTest(template=name):
                raw = instructions.load_default_template(name, 4)
                got = instructions.switched_template(raw, 4)
                step = [s for s in got["steps"] if s["id"] == "review-design"][0]
                self.assertEqual(step["checks"], want)
                self.assertEqual([s for s in got["steps"] if s["id"] != "review-design"],
                                 [s for s in raw["steps"] if s["id"] != "review-design"])
                self.assertNotEqual(raw, got)                          # a copy: the loaded template is unchanged
        raw = instructions.load_default_template("safety-net", 4)
        self.assertIs(instructions.switched_template(raw, 4), raw)

    def test_a_repository_s_own_checks_stay_and_keep_the_task_of_before(self):
        raw = instructions.load_default_template("feature", 4)
        own = dict(raw, steps=[dict(s, checks=["design-conformance", "ux-conformance"]) if s["id"] == "review-design"
                               else s for s in raw["steps"]])
        self.assertIs(instructions.switched_template(own, 4), own)
        step = [s for s in own["steps"] if s["id"] == "review-design"][0]
        on = instructions.build_instruction({"id": "review-design"}, _fields(step, 4, False), stage=4, switches=ON)
        self.assertIn(instructions.task_text("review-design", 4).rstrip(), on)
        self.assertIn("## Review step rules", on)
        self.assertIn(instructions.ENGINE_CHECKS_HEAD, on)            # the frame is still v2

    def test_switched_checks_by_the_recorded_ones(self):
        self.assertEqual(instructions.switched_checks("review-design", ["design-conformance"], 4),
                         ["simplicity-consistency"])
        self.assertEqual(instructions.switched_checks("review-design", ["structure-improved", "behavior-preserved"], 4),
                         self.SWITCHED["refactor"])
        self.assertIsNone(instructions.switched_checks("review-design", ["ux-conformance"], 4))
        self.assertIsNone(instructions.switched_checks("review-tests", ["test-quality"], 4))

    def test_check_meta(self):
        self.assertIs(instructions.check_meta("design-conformance"), instructions.CHECK_CATALOG["design-conformance"])
        meta = instructions.check_meta("simplicity-consistency")
        self.assertEqual((meta["covers_diff"], meta["reuse_scope"]), (False, "code"))
        self.assertNotIn("simplicity-consistency", instructions.CHECK_CATALOG)     # gen_contracts: one description
        self.assertIsNone(instructions.check_meta("no-such-check"))
        self.assertTrue(instructions.slim_review_diff(["simplicity-consistency"]))


class DriverWiring(unittest.TestCase):
    CASES = ((None, 4, False), ({}, 4, False), ({ROLE_TEXT_V2: True}, 4, False), ({"disclosure": True}, 4, False),
             ({"disclosure": True, ROLE_TEXT_V2: True}, 2, False), ({"disclosure": True, ROLE_TEXT_V2: True}, 3, True),
             ({"disclosure": True, ROLE_TEXT_V2: True}, 4, True))

    def test_in_effect_with_disclosure_from_stage_3(self):
        from gxengine import driver
        from tests.test_test_change_switch import env_of
        for features, stage, on in self.CASES:
            with self.subTest(features=features, stage=stage):
                env = env_of(features, stage)
                self.assertIs(driver._role_text_v2(env), on)
                self.assertEqual(driver._text_switches(env), driver._rule_switches(env) + (ON if on else ()))
        env = env_of({"disclosure": True, ROLE_TEXT_V2: True, "allow-test-change": True}, 4)
        self.assertEqual(driver._text_switches(env), ("allow-test-change", ROLE_TEXT_V2))
        self.assertEqual(driver._rule_switches(env), ("allow-test-change",))      # every other caller: as before

    def test_on_by_default(self):
        """1.2.0 K1: role-text-v2 and disclosure are on by default — in effect from stage 3 with no settings (env_of
        pin=False), off again when the repository writes either false."""
        from gxengine import driver
        from tests.test_test_change_switch import env_of
        for features, stage, on in ((None, 4, True), (None, 3, True), (None, 2, False), ({}, 4, True),
                                    ({ROLE_TEXT_V2: False}, 4, False), ({"disclosure": False}, 4, False)):
            with self.subTest(features=features, stage=stage):
                env = env_of(features, stage, pin=False)
                self.assertIs(driver._role_text_v2(env), on)
                self.assertEqual(ROLE_TEXT_V2 in driver._text_switches(env), on)     # 1.3.0: code-comments after it


def _sessions_of(features, pin=True):
    """{step: [RenderInput]} of a stage-4 feature run with `features` (the stage-4 world of test_stage4_wiring).
    1.2.0 K1: the switches `features` does not name are written off (tests.helpers.switches); pin=False: the settings
    as given (None: no `features`, the defaults)."""
    from tests import s3_world as S
    from tests import test_stage4_wiring as T4
    from tests.helpers.switches import pinned
    feats = pinned(features) if pin else features

    class Spy(S.FakeSession):
        def run_session(self, inp, attempt_dir, base_env, **kw):
            got = super().run_session(inp, attempt_dir, base_env, **kw)
            self.calls[-1]["inp"] = inp
            return got

    class World(T4.Stage4World):
        def runTest(self):
            pass

        def setUp(self):
            self.cfg = S.config(**({"features": feats} if feats is not None else {}))
            super().setUp()

    w = World()
    w.setUp()
    try:
        sess = Spy(w.w, w.actions())
        w.ok(w.run4(w.leader(), session=sess))
        out = {}
        for c in sess.calls:
            if "inp" in c:
                out.setdefault(c["inp"].step, []).append(c["inp"])
        return out
    finally:
        w.doCleanups()


class Run(unittest.TestCase):
    """A stage-4 run of the test world (its own feature template: analyze, design, implement, review) with
    role-text-v2 and disclosure on: every role session reads the v2 texts the plugin has — analyze's and implement's
    tasks, the writer and review frames with their generated section; with the switch off, the texts of before."""

    @classmethod
    def setUpClass(cls):
        cls.off = _sessions_of({"disclosure": True})
        cls.on = _sessions_of({"disclosure": True, ROLE_TEXT_V2: True})
        cls.default = _sessions_of(None, pin=False)                   # 1.2.0 K1: no `features`

    def test_the_default_reads_the_v2_texts(self):
        """1.2.0 K1: role-text-v2 is on by default — every session reads the v2 texts, with the allowance sentences of
        the rule switches that are on by default too (allow-test-change, allow-foreign-file: driver._text_switches)."""
        default_switches = ("allow-test-change", "allow-foreign-file") + ON
        self.assertEqual(sorted(self.default), sorted(self.on))
        for step in ("analyze", "implement"):
            with self.subTest(step=step):
                self.assertIn(instructions.task_text(step, 4, default_switches).rstrip(),
                              self.default[step][0].instruction)
        for step in ("analyze", "design", "review"):
            with self.subTest(step=step):
                self.assertEqual(self.default[step][0].instruction.count(instructions.ENGINE_CHECKS_HEAD), 1)

    def test_the_v2_texts(self):
        for step in ("analyze", "implement"):
            with self.subTest(step=step):
                self.assertIn(instructions.task_text(step, 4, ON).rstrip(), self.on[step][0].instruction)
                self.assertIn(instructions.task_text(step, 4).rstrip(), self.off[step][0].instruction)
        for step in ("analyze", "design", "review"):
            with self.subTest(step=step):
                self.assertEqual(self.on[step][0].instruction.count(instructions.ENGINE_CHECKS_HEAD), 1)
                self.assertNotIn(instructions.ENGINE_CHECKS_HEAD, self.off[step][0].instruction)
        self.assertNotIn(instructions.ENGINE_CHECKS_HEAD, self.on["implement"][0].instruction)

    def test_no_token_and_the_same_sessions(self):
        self.assertEqual(sorted(self.on), sorted(self.off))
        for step, inps in self.on.items():
            with self.subTest(step=step):
                self.assertNotIn("{{", inps[0].instruction)
                self.assertEqual(inps[0].system_prompt, self.off[step][0].system_prompt)   # no plugin role here


class DriverParts(unittest.TestCase):
    """The two driver parts the test world does not reach: a plugin role's default body (the auditor) and the plan's
    templates (the plugin's own feature template)."""

    def env(self, features):
        from tests.test_test_change_switch import env_of
        env = env_of(features, 4)
        env.ctx = types.SimpleNamespace(base_sha="b" * 40)
        return env

    def test_the_auditor_s_body_and_its_record(self):
        from gxengine import driver
        for features, sw in (({"disclosure": True, ROLE_TEXT_V2: True}, ON), ({"disclosure": True}, ())):
            with self.subTest(on=bool(sw)), mock.patch.object(driver, "_blob_text", return_value=None):
                text, sources, record = driver._system_prompt(self.env(features), "auditor")
                self.assertIn(instructions.strip_frontmatter(instructions.default_role_file("auditor", sw)).strip(),
                              text)
                self.assertEqual(sources, [])
                self.assertEqual(record["plugin_role_file"]["path"],
                                 "data/roles/v2/auditor.md" if sw else "data/roles/auditor.md")

    def test_the_plan_s_templates(self):
        from gxengine import driver
        for features, want in (({"disclosure": True, ROLE_TEXT_V2: True}, ["simplicity-consistency"]),
                               ({ROLE_TEXT_V2: True}, ["design-conformance"]),
                               ({"disclosure": True}, ["design-conformance"])):
            env = self.env(features)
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
                step = [s for s in usable["feature"]["steps"] if s["id"] == "review-design"][0]
                self.assertEqual(step["checks"], want)


class Variant(unittest.TestCase):
    """replay_variants.role-text-v2: a recorded role session's instruction becomes, byte for byte, what the engine with
    the switch writes for the same brief (the frame and the task; review-design's switched checks)."""

    def brief(self, src, step_id, stage=4, rich=False):
        raw = (instructions.load_start_procedure(stage) if src == "start"
               else instructions.load_default_template(src, stage))
        step = [s for s in raw["steps"] if s["id"] == step_id][0]
        f = _fields(step, stage, rich)
        if rich and f["checks"]:
            f["rule_checks"] = ["test-change-review"]
            f["checks"] = f["checks"] + ["test-change-review"]
        text = instructions.build_instruction({"id": step_id}, f, stage=stage)
        return dict(f, kind="role", step=step_id, instruction=text), step, f

    def run_variant(self, brief):
        return replay_variants.get(ROLE_TEXT_V2)(json.loads(json.dumps(brief)), "/replay/in")[0]

    def test_the_engine_s_text_with_the_switch(self):
        for src, step_id in (("start", "analyze"), ("feature", "design"), ("feature", "test-cases"),
                             ("feature", "review-tests"), ("feature", "review-audit"), ("feature", "qa"),
                             ("bug", "diagnose"), ("bug", "review-tests")):
            for stage in (3, 4):
                for rich in (False, True):
                    with self.subTest(step=step_id, stage=stage, rich=rich):
                        brief, step, f = self.brief(src, step_id, stage, rich)
                        got = self.run_variant(brief)
                        self.assertEqual(got["instruction"],
                                         instructions.build_instruction({"id": step_id}, f, stage=stage, switches=ON))
                        self.assertEqual(got["checks"], f["checks"])

    def test_review_design_gets_the_switched_checks(self):
        for src, want in (("feature", ["simplicity-consistency"]), ("bug", ["root-cause-addressed",
                                                                             "simplicity-consistency"])):
            for rich in (False, True):
                with self.subTest(template=src, rich=rich):
                    brief, step, f = self.brief(src, "review-design", 4, rich)
                    got = self.run_variant(brief)
                    on = want + (["test-change-review"] if rich else [])
                    self.assertEqual(got["checks"], on)
                    engine = dict(f, checks=on)
                    self.assertEqual(got["instruction"],
                                     instructions.build_instruction({"id": "review-design"}, engine, stage=4,
                                                                    switches=ON))

    def test_not_applicable(self):
        V = replay_variants.VariantError
        brief, step, f = self.brief("feature", "implement")
        with self.assertRaises(V):
            self.run_variant(brief)                                          # the developer
        brief, step, f = self.brief("feature", "review-tests", 2)
        with self.assertRaises(V):
            self.run_variant(brief)                                          # stage 2
        brief, step, f = self.brief("feature", "review-tests")
        brief["instruction"] = brief["instruction"].replace("## Review step rules", "## Review rules", 1)
        with self.assertRaises(V):
            self.run_variant(brief)                                          # an older engine's frame
        brief, step, f = self.brief("feature", "review-tests")
        brief["instruction"] = instructions.build_instruction({"id": "review-tests"}, f, stage=4,
                                                              switches=("allow-test-change",))
        with self.assertRaises(V):
            self.run_variant(brief)                                          # recorded with a ③ switch on
        self.assertIn(ROLE_TEXT_V2, replay_variants.NEEDS_ROLE_FILE)
        self.assertIn(ROLE_TEXT_V2, replay_variants.names())


class DesignSections(unittest.TestCase):
    """1.2.0 R7 (A wiring 3): tasks/v2/design.md's {{design-sections}} — the sections the Issue's analysis asks for
    beyond the always ones (policy.designdoc.explain), filled by instruction_head from the parsed analysis the driver
    passes (driver._design_analysis) and the replay variant reads beside in/ (replay.analysis_of)."""

    MEDIUM = {"size": "medium"}
    LARGE = {"size": "large", "risk_kinds": ["data-migration"]}

    def test_filled_by_the_analysis(self):
        self.assertEqual(instructions.design_sections("design", None), "")
        self.assertEqual(instructions.design_sections("design", {"size": "small"}), "")
        self.assertEqual(instructions.design_sections("analyze", self.LARGE), "")            # no document
        medium = instructions.design_sections("design", self.MEDIUM)
        self.assertEqual([l.split("`")[1] for l in medium.splitlines()], ["## Interfaces"])
        large = instructions.design_sections("design", self.LARGE)
        self.assertEqual([l.split("`")[1] for l in large.splitlines()],
                         ["## Components", "## Interfaces", "## Data and API contracts"])
        for analysis, sections in ((None, ""), (self.MEDIUM, medium), (self.LARGE, large)):
            with self.subTest(analysis=analysis):
                head = instructions.instruction_head("design", "tech-lead", "judge", [], ["docs/specs/{issue}/skeleton.md"],
                                                     4, ON, analysis)
                self.assertNotIn("{{", head)
                self.assertIn("`Decision: <value>`" , head)
                self.assertIn("same line.\n" + sections + "\n**Context**", head)
        off = instructions.instruction_head("design", "tech-lead", "judge", [], [], 4)
        self.assertEqual(instructions.instruction_head("design", "tech-lead", "judge", [], [], 4, (), self.LARGE), off)

    def test_wants_analysis(self):
        self.assertTrue(instructions.wants_analysis("design", [], 3, ON))
        self.assertTrue(instructions.wants_analysis("design", [], 4, ON))
        for step, sw in (("design", ()), ("analyze", ON), ("diagnose", ON), ("review-design", ON)):
            with self.subTest(step=step, on=bool(sw)):
                self.assertFalse(instructions.wants_analysis(step, [], 4, sw))

    def test_the_driver_passes_the_analysis(self):
        from gxengine import acparse, driver
        env = types.SimpleNamespace(stage=4)
        step = types.SimpleNamespace(id="design")
        with mock.patch.object(driver, "_analysis", return_value=self.LARGE) as read:
            self.assertEqual(driver._design_analysis(env, step, [], "h" * 40, ON), self.LARGE)
            self.assertIsNone(driver._design_analysis(env, step, [], "h" * 40, ()))
            self.assertIsNone(driver._design_analysis(env, types.SimpleNamespace(id="analyze"), [], "h" * 40, ON))
            self.assertEqual(read.call_count, 1)
        with mock.patch.object(driver, "_analysis", side_effect=acparse.AcError("not committed")):
            self.assertIsNone(driver._design_analysis(env, step, [], "h" * 40, ON))

    def test_the_variant_reads_it_beside_in(self):
        brief, step, f = Variant().brief("feature", "design", 4)
        tmp = tempfile.mkdtemp(prefix="gx-r7-")
        self.addCleanup(shutil.rmtree, tmp, True)
        in_dir = os.path.join(tmp, "in")
        os.makedirs(in_dir)
        run = lambda: replay_variants.get(ROLE_TEXT_V2)(json.loads(json.dumps(brief)), in_dir)[0]["instruction"]
        self.assertEqual(run(), instructions.build_instruction({"id": "design"}, f, stage=4, switches=ON))
        with open(os.path.join(tmp, replay_variants.ANALYSIS_FILE), "w", encoding="utf-8") as fh:
            json.dump(self.LARGE, fh)
        self.assertEqual(run(), instructions.build_instruction({"id": "design"}, f, stage=4, switches=ON,
                                                               analysis=self.LARGE))
        self.assertIn(ROLE_TEXT_V2, replay_variants.NEEDS_ANALYSIS)

    def test_replay_parses_the_committed_analysis(self):
        from tests.helpers.gitrepo import GitRepo
        from tests.test_leader_stage3 import analysis_text
        tmp = tempfile.mkdtemp(prefix="gx-r7-")
        self.addCleanup(shutil.rmtree, tmp, True)
        repo = GitRepo.create(tmp, with_remote=False, files={"a.py": "x = 1\n"})
        bare = repo.head()
        repo.write("docs/specs/7/analysis.md",
                   analysis_text(type="feature", net="none").replace("size: small", "size: large"))
        repo.commit("analysis")
        got = replay.analysis_of(repo.path, {"start_head": repo.head()}, 7, repo.env)
        self.assertEqual((got["type"], got["size"]), ("feature", "large"))
        self.assertIsNone(replay.analysis_of(repo.path, {"start_head": bare}, 7, repo.env))
        self.assertEqual(json.loads(json.dumps(got))["size"], "large")


class ReplayRunnerParts(unittest.TestCase):
    """replay: the auditor's body in the variant's edition (or the one its record names), and compare judging the
    replayed result by the checks the variant gave it."""

    def test_the_system_prompt(self):
        from gxengine import replay, render
        body = lambda sw: instructions.strip_frontmatter(instructions.default_role_file("auditor", sw)).strip()
        rb = replay.Rebuilt()
        text = replay._system_prompt({"role": "auditor"}, None, rb, {}, ON)
        self.assertIn(body(ON), text)
        self.assertEqual(rb.differences, ["system prompt: the plugin default role file as role-text-v2 reads it "
                                          "(data/roles/v2/auditor.md, the variant)"])
        for path, sw in (("data/roles/v2/auditor.md", ON), ("data/roles/auditor.md", ())):
            with self.subTest(recorded=path):
                rec = {"sha256": None, "plugin_role_file": {
                    "path": path, "sha256": render.text_sha256(instructions.default_role_file("auditor", sw))}}
                rb = replay.Rebuilt()
                self.assertIn(body(sw), replay._system_prompt({"role": "auditor", "system_prompt": rec}, None, rb, {}))
                self.assertEqual(rb.differences, [])

    def test_compare_by_the_variant_s_checks(self):
        from gxengine import replay
        result = {"status": "done", "verdict": "pass", "reviewed": ["src/a.py"], "findings": [],
                  "checks": [{"id": "simplicity-consistency", "result": "pass", "note": "ok"}]}
        orig = dict(result, checks=[{"id": "design-conformance", "result": "pass", "note": "ok"}])
        brief = {"issue": 7, "checks": ["design-conformance"], "rule_checks": []}
        self.assertEqual(replay._with_checks(brief, None), brief)
        other = replay._with_checks(brief, ["simplicity-consistency"])
        self.assertEqual(other["checks"], ["simplicity-consistency"])
        self.assertEqual(brief["checks"], ["design-conformance"])
        m = replay.compare_session("judge", orig, result, brief=brief, other_brief=other)
        self.assertEqual(m["decision"], ["pass", "pass"])
        m = replay.compare_session("judge", orig, result, brief=brief)
        self.assertEqual(m["decision"][1], "output-format:missing-check")


def _write():
    data = {"off": golden(), "on": golden(ON)}
    os.makedirs(os.path.dirname(FIXTURE), exist_ok=True)
    with open(FIXTURE, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        _write()
    else:
        unittest.main()
