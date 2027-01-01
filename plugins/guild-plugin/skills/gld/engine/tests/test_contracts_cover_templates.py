"""1.2.0 S2: the step contracts (data/steps/<id>.json, tools/gen_contracts.py) cover today's templates.

The engine still reads data/start.json, data/templates/*.json and data/catalog.json. These tests hold that the
contracts say the same, so a later bundle can read the contracts instead without a behaviour change:

- every template × engine stage 1-4: the template the contracts give back equals the engine's view
  (instructions.load_default_template) as JSON text, and the procedure built from it equals the procedure built
  from the engine's view byte for byte (procedure.dump) — stage 1 `build`, stage 2 `build_start` +
  `attach_template`, stage 3-4 `build_start` + `attach_plan`; a stage without the template has none either way;
- the start procedure per stage, the catalog (file text) and, for stage 3-4, every template with every catalog
  step a plan may add (procedure bytes or the same refusal);
- at the last stage the contracts give every source file back as its exact text;
- the generated copies of engine code (task files, tools, plugin commands) equal what the engine reads.
"""

import importlib.util
import json
import os
import unittest

from gxengine import catalog as catmod, codes, defaults, instructions, procedure as procmod, roles, schema
from gxengine.policy import allowance, lean, stages
from gxengine.policy import limits

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("gen_contracts", os.path.join(ENGINE, "tools", "gen_contracts.py"))
G = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(G)

ISSUE = 42
PATH_GLOBS = {codes.PathRuleKind.TEST_CODE.value: ["test/**/*_test.dart"],
              codes.PathRuleKind.SAFETY_NET.value: ["test/safety_net/**/*_test.dart"]}
TEMPLATES = ("bug", "feature", "refactor", "refactor-net", "safety-net")   # plan-1-2 §3.2 S2


def load_contracts():
    """{step id: contract} of the committed data/steps files (hand-written ones too)."""
    out = {}
    for f in sorted(os.listdir(G.STEPS_DIR)):
        if f.endswith(".json"):
            with open(os.path.join(G.STEPS_DIR, f), encoding="utf-8") as fh:
                out[f[:-len(".json")]] = json.load(fh)
    return out


def text(doc):
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def commands():
    """Every `run` name of the sources — the repository settings of these builds."""
    names = set()
    for n in G.source_names():
        names |= {s["run"] for s in json.loads(G._read(G.source_file(n)))["steps"] if "run" in s}
    return sorted(names)


def outcome(fn):
    """procedure.dump of what `fn` builds, or ("refused", errors)."""
    try:
        return procmod.dump(fn())
    except procmod.ProcedureError as e:
        return ("refused", e.errors)


def build(start, template, stage, adjust=(), catalog=None):
    """The procedure an engine of `stage` writes from `start` + `template` (driver.start_engine, the plan answer)."""
    cmds = commands()
    if stage == 1:
        return procmod.build(start, template, ISSUE, cmds, stage=1)
    first = procmod.build_start(start, ISSUE, cmds, stage=stage)
    if stage == 2:
        return procmod.attach_template(first, template, cmds, stage=2)
    return procmod.attach_plan(first, template, cmds, path_globs=PATH_GLOBS, catalog=catalog or {},
                               adjust=list(adjust), stage=stage)[0]


class ContractsGiveTheTemplatesBack(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.contracts = load_contracts()

    def test_the_templates_are_the_five(self):
        self.assertEqual(sorted(G.template_names()), sorted(TEMPLATES))

    def test_template_view_and_procedure_per_stage(self):
        """5 templates × stages 1-4: the template text and the procedure bytes are the same."""
        built = absent = 0
        for name in TEMPLATES:
            for stage in G.STAGES:
                with self.subTest(template=name, stage=stage):
                    try:
                        want = instructions.load_default_template(name, stage)
                    except KeyError:
                        want = None
                    got = G.assemble_template(self.contracts, name, stage, G.header(name))
                    self.assertEqual(None if got is None else text(got), None if want is None else text(want))
                    if want is None:
                        absent += 1
                        continue
                    start_want = instructions.load_start_procedure(stage)
                    start_got = G.assemble_template(self.contracts, G.START, stage, G.header(G.START))
                    a = outcome(lambda: build(start_want, want, stage))
                    b = outcome(lambda: build(start_got, got, stage))
                    self.assertIsInstance(a, str, a)          # the engine's own view builds
                    self.assertEqual(b, a)
                    built += 1
        # stages 1-2 offer the feature template only (instructions.STAGE1_2_TEMPLATES)
        self.assertEqual((built, absent), (4 + 2 * (len(TEMPLATES) - 1), 2 * (len(TEMPLATES) - 1)))   # 12, 8

    def test_start_procedure_per_stage(self):
        for stage in G.STAGES:
            with self.subTest(stage=stage):
                want = instructions.load_start_procedure(stage)
                got = G.assemble_template(self.contracts, G.START, stage, G.header(G.START))
                self.assertEqual(text(got), text(want))
                if stage >= 2:
                    self.assertEqual(procmod.dump(procmod.build_start(got, ISSUE, commands(), stage=stage)),
                                     procmod.dump(procmod.build_start(want, ISSUE, commands(), stage=stage)))

    def test_every_source_file_text_at_the_last_stage(self):
        for name in G.source_names():
            with self.subTest(source=name):
                got = G.assemble_template(self.contracts, name, G.STAGES[-1], G.header(name))
                self.assertEqual(text(got), G._read(G.source_file(name)))

    def test_catalog_file_text(self):
        got = G.assemble_catalog(self.contracts, G.catalog_header())
        self.assertEqual(text(got), G._read(G.CATALOG_FILE))

    def test_catalog_adds_per_template_and_stage(self):
        """Stage 3-4: every template + each catalog step a plan may add — same procedure or same refusal."""
        want_cat = catmod.load()
        got_cat = {e["id"]: catmod.Entry(e) for e in G.assemble_catalog(self.contracts, G.catalog_header())["entries"]}
        ids = catmod.requestable_ids(want_cat)
        self.assertEqual(catmod.requestable_ids(got_cat), ids)
        n = 0
        for stage in (3, codes.STAGE4):
            start_want = instructions.load_start_procedure(stage)
            start_got = G.assemble_template(self.contracts, G.START, stage, G.header(G.START))
            for name in TEMPLATES:
                want = instructions.load_default_template(name, stage)
                got = G.assemble_template(self.contracts, name, stage, G.header(name))
                for sid in ids:
                    adjust = [{"op": codes.RequestOp.ADD.value, "step": sid}]
                    with self.subTest(stage=stage, template=name, step=sid):
                        self.assertEqual(outcome(lambda: build(start_got, got, stage, adjust, got_cat)),
                                         outcome(lambda: build(start_want, want, stage, adjust, want_cat)))
                        n += 1
        self.assertEqual(n, 2 * len(TEMPLATES) * len(ids))

    def test_every_step_of_every_source_has_a_contract(self):
        """target-design §6 R5 (first part): every id the sources name has data/steps/<id>.json."""
        ids = {s["id"] for n in G.source_names() for s in json.loads(G._read(G.source_file(n)))["steps"]}
        ids |= set(catmod.load())
        self.assertEqual(ids - set(self.contracts), set())


class GeneratedFilesAreFresh(unittest.TestCase):
    """A change to a template, the start procedure, the catalog, a task file or defaults.TOOLS without a new
    generation fails here: the committed data/steps files equal what the tool makes now."""

    def test_committed_equals_a_new_generation(self):
        diff = G.differences()
        self.assertEqual(diff, [], "data/steps is not what the sources give — run "
                                   "`python3 -I -B tools/gen_contracts.py` in the engine folder and commit data/steps")

    def test_differences_name_missing_stale_and_extra_files(self):
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            steps = os.path.join(d, "steps")
            shutil.copytree(G.STEPS_DIR, steps)
            self.assertEqual(G.differences(steps), [])
            os.remove(os.path.join(steps, "lint.json"))
            with open(os.path.join(steps, "qa.json"), "a", encoding="utf-8") as f:
                f.write(" ")
            with open(os.path.join(steps, "gone.json"), "w", encoding="utf-8") as f:
                f.write(G.dumps({"format": 1, "id": "gone", "generated_from": [G.CATALOG_FILE]}))
            with open(os.path.join(steps, "by-hand.json"), "w", encoding="utf-8") as f:
                f.write(G.dumps({"format": 1, "id": "by-hand", "kind": "run", "judgment": 0}))
            self.assertEqual(G.differences(steps), [("lint.json", "missing"), ("qa.json", "stale"),
                                                    ("gone.json", "extra")])
            G.write(steps)
            self.assertEqual(G.differences(steps), [])
            self.assertTrue(os.path.isfile(os.path.join(steps, "by-hand.json")))     # a hand-written contract stays
            self.assertFalse(os.path.exists(os.path.join(steps, "gone.json")))

    def test_check_mode_exit_code(self):
        self.assertEqual(G.main(["--check"]), 0)


class GeneratedCopiesOfEngineCode(unittest.TestCase):
    """The contract fields the engine still takes from code equal that code."""

    @classmethod
    def setUpClass(cls):
        cls.contracts = load_contracts()

    def test_schema_and_file_name(self):
        for sid, c in self.contracts.items():
            with self.subTest(step=sid):
                schema.validate(c, "step-contract")
                self.assertEqual(c["id"], sid)

    def test_task_files_give_the_task_text(self):
        for sid, c in self.contracts.items():
            for stage in G.STAGES:
                parts = G.task_parts(c, stage)
                # 1.5.6 G5: a leader text's allowance sentences by its stage (E23), every text's {{limit…}} counts (E20)
                ctx = {"stage": stage} if c["kind"] == codes.StepKind.CHECK.value else None
                joined = "\n\n".join(limits.expand(lean.expand(stages.expand(allowance.expand(
                    G._read(os.path.join("data", p)), ctx)))).rstrip() for p in parts) + "\n" if parts else ""
                # 1.2.0 A4, L6, 1.4.1: filled
                with self.subTest(step=sid, stage=stage):
                    if c["kind"] == codes.StepKind.ROLE.value:
                        self.assertEqual(joined, instructions.task_text(sid, stage))
                    elif c["kind"] == codes.StepKind.CHECK.value and stage >= 2:
                        self.assertEqual(joined, instructions.leader_task_text(c["check"], stage))
                    else:
                        self.assertEqual(parts, [])

    def test_tools_and_commands(self):
        for sid, c in self.contracts.items():
            with self.subTest(step=sid):
                if c["kind"] == codes.StepKind.ROLE.value:
                    self.assertEqual(c["tools"], list(defaults.TOOLS[roles.role_class(c["role"])]))
                else:
                    self.assertNotIn("tools", c)
                if c["kind"] == codes.StepKind.RUN.value and "checker" in c:
                    self.assertNotIn("command", c)          # 1.2.0 D3: an engine module judges it, no command
                elif c["kind"] == codes.StepKind.RUN.value:
                    plugin = G.kind_value(c) in codes.PluginCommand.values()
                    self.assertEqual(set(c["command"]), {"plugin" if plugin else "named"})



class SwitchedChecks(unittest.TestCase):
    """1.2.0 L7: data/switches/role-text-v2.json gives review-design its `simplicity-consistency` check under
    `switches.role-text-v2`; without switch files the generation is what it was (off = byte for byte)."""

    STEP = "review-design"
    SWITCH = "role-text-v2"
    CHECK = "simplicity-consistency"

    @classmethod
    def setUpClass(cls):
        cls.contracts = load_contracts()

    def test_off_is_the_generation_without_switch_files(self):
        from unittest import mock
        with mock.patch.object(G, "SWITCHES_DIR", os.path.join(ENGINE, "no-such-dir")):
            plain = G.build_contracts()
        for sid, c in self.contracts.items():
            if "generated_from" not in c:
                continue
            want = dict(c)
            if "switches" in c:
                want.pop("switches")
                want["generated_from"] = [f for f in c["generated_from"] if not f.startswith("data/switches/")]
            with self.subTest(step=sid):
                self.assertEqual(G.dumps(plain[sid]), G.dumps(want))

    def test_review_design_on(self):
        c = self.contracts[self.STEP]
        on = c["switches"][self.SWITCH]
        self.assertEqual(set(on["templates"]), set(c["templates"]))
        for t, entry in on["templates"].items():
            off = c["templates"][t].get("checks", c.get("checks"))
            with self.subTest(template=t):
                self.assertIn(self.CHECK, entry["checks"])
                self.assertNotIn("design-conformance", entry["checks"])
                self.assertEqual([x for x in off if x != "design-conformance"],
                                 [x for x in entry["checks"] if x != self.CHECK])
        self.assertEqual(set(on["check_catalog"]), {self.CHECK})
        self.assertNotIn(self.CHECK, instructions.CHECK_CATALOG)

    def test_refusals(self):
        from unittest import mock
        described = {"covers_diff": False, "summary": "s"}
        bad = {
            "no step": {"no-such-step": {"templates": {"feature": {"checks": ["design-conformance"]}}}},
            "not its template": {self.STEP: {"templates": {"safety-net": {"checks": ["design-conformance"]}}}},
            "not described": {self.STEP: {"templates": {"feature": {"checks": ["new-check"]}}}},
            "described twice": {self.STEP: {"templates": {"feature": {"checks": ["design-conformance"]}},
                                            "check_catalog": {"design-conformance": described}}},
            "described, not named": {self.STEP: {"templates": {"feature": {"checks": ["design-conformance"]}},
                                                 "check_catalog": {"new-check": described}}},
        }
        for why, steps in bad.items():
            with self.subTest(why), mock.patch.object(G, "switch_files", return_value=[("x", steps)]):
                with self.assertRaises(G.GenError):
                    G.build_contracts()

    def test_schema_refuses_a_block_without_templates(self):
        c = dict(self.contracts[self.STEP], switches={self.SWITCH: {"checks": [self.CHECK]}})
        self.assertTrue(schema.errors(c, schema.load_schema("step-contract")))


if __name__ == "__main__":
    unittest.main()
