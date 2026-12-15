"""1.2.0 D2 — the `disclosure` feature switch (plan-1-2 §2: every behaviour change of ② is behind it).

Golden: what the developer session of a stage-4 run really gets — the `-p` instruction, the `--json-schema` text and
the whole claude argv (render.render_claude_argv of the driver's RenderInput, the world's temporary folder written as
<tmp>) — in tests/fixtures/disclosure/. Switched off (`features.disclosure: false`, or every switch that is on by
default written false — 1.2.0 K1) it is the golden written before D2 byte for byte. 1.2.0 K1: with no `features` the
developer session is developer-stage4-default.json, the same as the eight K1 switches written true.
GLD_UPDATE_SNAPSHOT=1 rewrites the files."""

import json
import os
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gxengine import codes, instructions, render, replay, results, schema
from gxengine.policy import disclosure
from tests import s3_world as S
from tests import test_stage4_wiring as T4
from tests.helpers.switches import DEFAULT_ON, pinned

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "disclosure")
CLAUDE, SETTINGS = "/bin/claude", "/settings.json"


class ArgvSpy(S.FakeSession):
    """The stage-3 fake session, keeping the claude argv of each work-role call."""

    def run_session(self, inp, attempt_dir, base_env, **kw):
        got = super().run_session(inp, attempt_dir, base_env, **kw)
        if inp.role_class == "work":
            self.calls[-1]["argv"] = render.render_claude_argv(inp, CLAUDE, SETTINGS)
        return got


def golden_of(argv, tmp):
    """{instruction, json_schema, argv} — argv with the two long values named, the temporary folder as <tmp>."""
    real = os.path.realpath(tmp)                 # macOS: /var/folders/… is /private/var/folders/… once resolved
    argv = [a.replace(real, "<tmp>").replace(tmp, "<tmp>") for a in argv]
    p, js = argv.index("-p") + 1, argv.index("--json-schema") + 1
    rest = list(argv)
    rest[p], rest[js] = "<instruction>", "<json_schema>"
    return {"instruction": argv[p].split("\n"), "json_schema": argv[js], "argv": rest}


def argv_of(g):
    argv = list(g["argv"])
    argv[argv.index("<instruction>")] = "\n".join(g["instruction"])
    argv[argv.index("<json_schema>")] = g["json_schema"]
    return argv


def load(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


EXC = {"kind": "test-modified", "what": "the quiz test asks for three answers", "why": "AC 2 changed the count",
       "evidence": "AC 2 of analysis.md", "paths": ["test/quiz_test.dart"]}


def work_result(**kw):
    out = {"status": "done", "outputs": [], "blocked_by": None, "discoveries": [], "note": "n", "irreversible": [],
           "golden_reasons": []}
    out.update(kw)
    return out


PROC = NS(step=lambda s: NS(id=s, kind=codes.StepKind.ROLE.value, role_class=codes.RoleClass.WORK.value,
                            is_judge=False, is_review=False))
FACTS = {"session": {"end": codes.SessionEnd.COMPLETED.value}, "ownership": {"ok": True, "foreign": []},
         "control_files": {"ok": True}}


class ResultSchema(unittest.TestCase):
    """results.result_schema / validate_result with the switch (`exceptions`) off and on."""

    def test_off_is_the_schema_of_before(self):
        for stage in (3, 4):
            sch = results.result_schema("work", stage, ["fix-discovery"])
            self.assertNotIn("exceptions", sch["properties"])
            self.assertEqual(sch, results.result_schema("work", stage, ["fix-discovery"], [], False))
            want = schema.fill_enums(schema.load_schema("result-review-s3"),
                                     {"{catalog_steps}": ["fix-discovery"], "{outside_checks}": []})
            want["properties"].pop("notes")                    # 1.2.0 R5: features.work-notes (off here)
            self.assertEqual(results.result_schema("review", stage, ["fix-discovery"]), want)

    def test_on_adds_one_optional_property(self):
        off = results.result_schema("work", 4, ["fix-discovery"])
        on = results.result_schema("work", 4, ["fix-discovery"], exceptions=True)
        schema.check_schema(on)
        self.assertEqual(set(on["properties"]) - set(off["properties"]), {"exceptions"})
        self.assertEqual(on["required"], off["required"])
        item = on["properties"]["exceptions"]["items"]
        self.assertEqual(item["required"], ["kind", "what", "why", "evidence", "paths"])
        self.assertEqual(item["properties"]["kind"]["enum"],                  # 1.2.0 B2: not the switch-only kinds
                         [k for k in disclosure.DECLARABLE                    # 1.5.0: golden-orphaned too
                          if k not in (disclosure.CONFIG_LOOSENING, disclosure.GOLDEN_ORPHANED)])
        self.assertIn("design-deviation", item["properties"]["kind"]["enum"])

    def test_only_a_work_result_of_stage_3(self):
        for kind, stage in (("review", 4), ("work", 2)):
            with self.subTest(kind=kind, stage=stage), self.assertRaises(ValueError):
                results.result_schema(kind, stage, [], exceptions=True)

    def test_parsing(self):
        """Field present / absent / malformed: the existing rule — a result the schema refuses is output-format."""
        v = lambda r, on: results.validate_result(r, "work", 4, [], (), on)          # noqa: E731
        self.assertEqual(v(work_result(exceptions=[EXC]), True), [])
        self.assertEqual(v(work_result(exceptions=[]), True), [])
        self.assertEqual(v(work_result(), True), [], "optional")
        self.assertEqual(v(work_result(), False), [])
        self.assertTrue(v(work_result(exceptions=[EXC]), False), "off: an unknown field")
        self.assertTrue(v(work_result(exceptions=[]), False))
        for bad in (dict(EXC, kind="nonsense"), dict(EXC, paths="test/quiz_test.dart"), dict(EXC, extra=1),
                    {k: v for k, v in EXC.items() if k != "why"}, "test-modified"):
            with self.subTest(bad=bad):
                self.assertTrue(v(work_result(exceptions=[bad]), True))
        self.assertTrue(v(work_result(exceptions=EXC), True), "a list, not one object")

    def test_judge_role_passes_the_switch_to_the_schema_check(self):
        with mock.patch.object(results, "validate_result", return_value=["exceptions: unknown"]) as val:
            out = results.judge_role(PROC, "implement", {"result_kind": "work"}, work_result(), FACTS, stage=4,
                                     exceptions=True)
        self.assertEqual(val.call_args.args[-1], True)
        self.assertEqual((out.status, out.code, out.detail),
                         ("failed", codes.FailureCode.OUTPUT_FORMAT.value, codes.OutputFormatReason.RESULT_SCHEMA.value))


class Instruction(unittest.TestCase):
    """instructions.build_instruction(exceptions=…) — the "Exceptions you declare" section of a developer session."""

    STEP = {"id": "implement", "kind": "role", "name": "developer"}
    FIELDS = {"issue": 7, "attempt": 1, "role": "developer", "role_class": "work", "inputs": [], "outputs": []}

    def text(self, stage=4, **kw):
        return instructions.build_instruction(self.STEP, dict(self.FIELDS), stage=stage, **kw)

    def test_off_is_the_text_of_before(self):
        self.assertEqual(self.text(exceptions=False), self.text())
        self.assertNotIn(instructions.EXCEPTIONS_HEADING, self.text())

    def test_on_appends_the_section_once(self):
        for stage in (3, 4):
            off, on = self.text(stage), self.text(stage, exceptions=True)
            self.assertEqual(on.replace("\n\n" + instructions.exceptions_section(), "", 1), off)
        outside = [{"name": "apk-size", "what": "debug APK size", "cmd": "ls"}]
        on = self.text(outside_checks=outside, exceptions=True)
        self.assertLess(on.index("### Checks a person runs outside the engine"),
                        on.index(instructions.EXCEPTIONS_HEADING))
        self.assertEqual(on.count(instructions.EXCEPTIONS_HEADING), 1)

    def test_the_section_names_what_the_schema_asks(self):
        t = instructions.exceptions_section()
        for word in ("`exceptions`", "`kind`", "`what`", "`why`", "`evidence`", "`paths`", "`design-deviation`",
                     "`other`", "not into `note`, a code comment or a document", "allows nothing"):
            self.assertIn(word, t)

    def test_only_the_work_role_of_stage_3(self):
        with self.assertRaisesRegex(ValueError, "declares exceptions"):
            self.text(2, exceptions=True)
        instructions.build_instruction({"id": "review", "kind": "role", "name": "reviewer"},
                                       dict(self.FIELDS, role="reviewer", role_class="judge"), stage=4)
        with self.assertRaisesRegex(ValueError, "declares exceptions"):
            instructions.build_instruction({"id": "review", "kind": "role", "name": "reviewer"},
                                           dict(self.FIELDS, role="reviewer", role_class="judge"), stage=4,
                                           exceptions=True)

    def test_replay_recomputes_the_schema_the_session_got(self):
        brief = {"result_kind": "work", "session": {"escalation": {}},
                 "instruction": "### Requestable catalog steps\n" + self.text(exceptions=True)}
        with mock.patch.object(replay, "_catalog_from_instruction", return_value=["fix-discovery"]):
            self.assertEqual(replay.recompute_role_schema(brief),
                             results.result_schema("work", 4, ["fix-discovery"], exceptions=True))
            brief["instruction"] = self.text()
            self.assertEqual(replay.recompute_role_schema(brief), results.result_schema("work", 4, ["fix-discovery"]))


class Developer(T4.Stage4World):
    features = None

    def setUp(self):
        self.cfg = S.config(**({"features": self.features} if self.features is not None else {}))
        super().setUp()

    def developer_argv(self):
        sess = ArgvSpy(self.w, self.actions())
        self.ok(self.run4(self.leader(), session=sess))
        calls = [c for c in sess.calls if "argv" in c]
        self.assertEqual([(c["step"], c["attempt"]) for c in calls], [("implement", 1)])
        return calls[0]["argv"]

    def check(self, name):
        got = golden_of(self.developer_argv(), self._tmp.name)
        path = os.path.join(FIX, name)
        if os.environ.get("GLD_UPDATE_SNAPSHOT") == "1":
            os.makedirs(FIX, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(got, f, ensure_ascii=False, indent=1)
                f.write("\n")
        want = load(name)
        self.assertEqual(got["instruction"], want["instruction"])
        self.assertEqual(got["json_schema"], want["json_schema"])
        self.assertEqual(argv_of(got), argv_of(want))
        return got


class SwitchOff(Developer):
    features = pinned()                        # 1.2.0 K1: every switch that is on by default written false

    def test_the_developer_session_is_the_golden_of_before(self):
        self.check("developer-stage4-off.json")


class SwitchAbsent(Developer):
    """1.2.0 K1: no `features` — disclosure, the ③ rule switches and role-text-v2 are on by default."""

    def test_the_developer_session_of_the_defaults(self):
        got, on = self.check("developer-stage4-default.json"), load("developer-stage4-on.json")
        self.assertEqual(got["argv"], on["argv"])
        self.assertEqual(got["json_schema"], on["json_schema"], "the `exceptions` property, as with disclosure on")
        self.assertIn(instructions.exceptions_section(), "\n".join(got["instruction"]))
        self.assertNotEqual(got["instruction"], on["instruction"])


class SwitchK1On(Developer):
    """The eight K1 switches written true: the developer session of the defaults."""
    features = dict.fromkeys(DEFAULT_ON, True)

    def test_written_on_is_the_default(self):
        got = golden_of(self.developer_argv(), self._tmp.name)
        want = load("developer-stage4-default.json")
        self.assertEqual((got["instruction"], got["json_schema"], argv_of(got)),
                         (want["instruction"], want["json_schema"], argv_of(want)))


class SwitchFalse(Developer):
    features = {"disclosure": False}

    def test_written_false_is_the_same(self):
        got = golden_of(self.developer_argv(), self._tmp.name)
        self.assertEqual(argv_of(got), argv_of(load("developer-stage4-off.json")))


class SwitchOn(Developer):
    features = pinned({"disclosure": True})    # 1.2.0 K1: the rest written off

    def test_on_adds_the_section_and_the_field_only(self):
        """D2 on: the golden of before + the "Exceptions you declare" section + the optional `exceptions` property;
        every other argument the same. The judge gets the same switch; nothing else of the run changes."""
        on, off = self.check("developer-stage4-on.json"), load("developer-stage4-off.json")
        self.assertEqual(on["argv"], off["argv"])
        self.assertEqual("\n".join(on["instruction"]).replace("\n\n" + instructions.exceptions_section(), "", 1),
                         "\n".join(off["instruction"]))
        js_on, js_off = json.loads(on["json_schema"]), json.loads(off["json_schema"])
        self.assertIn("exceptions", js_on["properties"])
        js_on["properties"].pop("exceptions")
        self.assertEqual(json.dumps(js_on, separators=(",", ":"), ensure_ascii=False), off["json_schema"])
        judged = {j["step"]: j["exceptions"] for j in self.results.judged}
        self.assertEqual(judged["implement"], True)
        self.assertEqual({k for k, v in judged.items() if v}, {"implement"})


if __name__ == "__main__":
    unittest.main()
