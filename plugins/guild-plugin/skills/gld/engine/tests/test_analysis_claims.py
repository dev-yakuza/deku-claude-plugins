"""1.2.0 L5 (plan-4-5 §3.2 L5): what the analysis says about the change — `changes: docs-only | config-only` and
`surfaces` (acparse with stage_select) — read by the rules that wait for them, and checked against the change.

Alive     the conditions of R7 / R8a that name `surfaces` (data/design/artifacts.json components / ui-ux / contracts,
          data/methods design state-transition / refactor parallel-change — ops/v120-r8a-r7-report.md §A 6) and L4's
          qa-surfaces and docs-config-short-path rules answer from a parsed analysis, not from a hand-made dict.
Plan      before the change is known, the claims alone decide (qa leaves on `surfaces` without ui / flow; an analysis
          without the field keeps qa — unknown).
Reconcile policy.stages.reconcile: a claim the change contradicts, with the paths that do, and the steps the plan
          left out on it that come back.
"""
import unittest

from gxengine import acparse
from gxengine.policy import designdoc, methods, stages


def analysis(type_="feature", size="medium", changes=None, surfaces=None, stage_select=True):
    head = [f"type: {type_}", f"size: {size}", "risk: low", "split: none", "prerequisite: none", "safety_net: none"]
    head += [f"changes: {changes}"] if changes else []
    head += [f"surfaces: {surfaces}"] if surfaces else []
    text = ("# Analysis — #5\n\n" + "\n".join(head) + "\n\n## Acceptance criteria\n\n- AC #1: a (must)\n\n"
            "## Requirement map\n\n| Requirement | AC |\n|---|---|\n| the thing | AC #1 |\n")
    return acparse.parse_analysis(text, stage=3, stage_select=stage_select)


def template(*steps):
    return {"template": "feature", "steps": [{"id": s, "role": "x"} for s in steps] + [{"id": "verify-gate"}]}


FEATURE = template("analyze", "test-cases", "design", "review-design", "developer", "review-tests", "review-audit",
                   "qa")


class SurfacesAlive(unittest.TestCase):
    def asked(self, an):
        return {s["id"] for s in designdoc.sections(designdoc.document("skeleton"), an) if s["asked"]} - {
            s["id"] for s in designdoc.document("skeleton")["sections"] if "when" not in s}

    def test_design_sections(self):
        self.assertEqual(self.asked(analysis(surfaces="ui")), {"components", "ui-ux", "interfaces"})
        self.assertEqual(self.asked(analysis(surfaces="flow", size="small")), {"ui-ux"})
        self.assertEqual(self.asked(analysis(surfaces="api, data", size="small")), {"contracts"})
        self.assertEqual(self.asked(analysis(surfaces="none", size="small")), set())
        self.assertIn("UI and UX", designdoc.explain("skeleton", analysis(surfaces="ui")))
        off = analysis(surfaces="ui", size="small", stage_select=False)          # not read: nothing asked
        self.assertEqual(self.asked(off), set())

    def test_methods(self):
        got = methods.candidates({}, analysis(surfaces="flow"))
        self.assertIn("state-transition", got["design"]["candidates"])
        got = methods.candidates({}, analysis(type_="refactor", surfaces="data"))
        self.assertIn("parallel-change", got["refactor"]["candidates"])
        got = methods.candidates({}, analysis(surfaces="flow", stage_select=False))
        self.assertNotIn("state-transition", got["design"]["candidates"])


class PlanOnClaims(unittest.TestCase):
    def dropped(self, an, paths=None):
        steps, _ = stages.select(FEATURE, an, paths)
        return [s["id"] for s in FEATURE["steps"] if s["id"] not in steps]

    def test_qa_on_surfaces(self):
        self.assertIn("qa", self.dropped(analysis(surfaces="api")))
        self.assertIn("qa", self.dropped(analysis(surfaces="none")))
        self.assertNotIn("qa", self.dropped(analysis(surfaces="ui")))
        self.assertNotIn("qa", self.dropped(analysis()), "no surfaces written: unknown, qa stays")
        self.assertNotIn("qa", self.dropped(analysis(surfaces="api"), ["lib/screens/home.dart"]))
        self.assertIn("qa", self.dropped(analysis(), ["lib/model.dart"]), "L4: the change alone, no field")

    def test_short_path_on_changes(self):
        for value in acparse.STAGE_SELECT_CHANGES:
            with self.subTest(value=value):
                self.assertEqual(self.dropped(analysis(changes=value, size="small")),
                                 ["test-cases", "design", "review-design", "review-tests", "qa"])


class Reconcile(unittest.TestCase):
    def test_a_claim_the_change_contradicts(self):
        an = analysis(changes="docs-only", surfaces="none", size="small")
        got = stages.reconcile(FEATURE, an, ["README.md", "lib/screens/home.dart", "docs/specs/5/design.md"], 5)
        self.assertEqual([(c["claim"], c["field"], c["claimed"], c["paths"]) for c in got["claims"]],
                         [("docs-only", "changes", "docs-only", ["lib/screens/home.dart"]),
                          ("no-screen", "surfaces", ["none"], ["lib/screens/home.dart"])])
        self.assertEqual([r["step"] for r in got["restore"]], ["test-cases", "review-tests", "qa"])
        self.assertEqual(got["restore"][0]["rules"], ["docs-config-short-path"])
        self.assertEqual(got["template"], stages.KEEP)

    def test_a_test_file_cancels_the_short_path(self):
        """A test file is neither: the short path is cancelled (test-cases, review-tests back); design, review-design
        and qa stay out on their own rules (small, no screen)."""
        an = analysis(changes="config-only", surfaces="none", size="small")
        got = stages.reconcile(FEATURE, an, [".github/workflows/ci.yml", "test/ci_test.dart"])
        self.assertEqual([(c["claim"], c["paths"]) for c in got["claims"]], [("config-only", ["test/ci_test.dart"])])
        self.assertEqual([r["step"] for r in got["restore"]], ["test-cases", "review-tests"])

    def test_claims_that_hold(self):
        an = analysis(changes="docs-only", surfaces="none", size="small")
        self.assertEqual(stages.reconcile(FEATURE, an, ["README.md", "docs/guide.md"]),
                         {"claims": [], "restore": [], "template": stages.KEEP})
        self.assertEqual(stages.reconcile(FEATURE, an, [])["claims"], [], "an empty change contradicts nothing")

    def test_no_claim_no_check(self):
        for an in (analysis(), analysis(stage_select=False, surfaces="none"), None):
            got = stages.reconcile(FEATURE, an, ["lib/screens/home.dart"])
            self.assertEqual(got["claims"], [])
        with self.assertRaises(ValueError):
            stages.reconcile(FEATURE, analysis(), None)

    def test_table_claims_are_checked(self):
        bad = dict(stages.table(), claims=[{"id": "x", "when": {"field": "changes", "in": ["docs-only"]},
                                            "why": "w"}])
        with self.assertRaises(ValueError):
            stages._check(bad)



class Texts(unittest.TestCase):
    """The claims' sentences: {{stage-select:<key>}} in the v2 analyze task and the v2 requirements-engineer role file,
    filled `on` only with stages.SWITCH among the switches; off they are the texts of before, byte for byte."""
    V2 = ("role-text-v2",)
    ON = V2 + (stages.SWITCH,)

    def test_off_is_the_text_of_before(self):
        from gxengine import instructions
        self.assertEqual(instructions.default_role_file("requirements-engineer", self.V2),
                         instructions.default_role_file("requirements-engineer"))
        raw = instructions._read_data("tasks/v2/analyze.md").replace("{{stage-select:analyze.fields}}", "")
        self.assertEqual(instructions._read_text("tasks/analyze.md", self.V2), raw)

    def test_on_names_every_value(self):
        from gxengine import codes, instructions
        for text in (instructions.default_role_file("requirements-engineer", self.ON),
                     instructions.task_text("analyze", 3, self.ON)):
            self.assertNotIn("{{", text)
            for value in list(acparse.STAGE_SELECT_CHANGES) + ["`surfaces:`"] + codes.Surface.values():
                self.assertIn(value, text)
        self.assertNotIn("docs-only", instructions.task_text("analyze", 3, self.V2))
        self.assertNotIn("docs-only", instructions.task_text("analyze", 3, (stages.SWITCH,)), "v1 has no place")

    def test_unknown_key(self):
        with self.assertRaises(ValueError):
            stages.expand("{{stage-select:nope}}", self.ON)
        self.assertEqual(stages.expand("no token", self.ON), "no token")



ON_FEATURES = {"disclosure": True, "role-text-v2": True, stages.SWITCH: True}
"""1.2.0 FR1: features.stage-select with what it requires (features.KNOWN `requires`) — alone it is not in effect."""


def _built(value=True):
    """features.stage-select built or not (L6 built it; the tests pin both states)."""
    from unittest import mock
    from gxengine import features
    return mock.patch.dict(features.KNOWN[stages.SWITCH], built=value)


class Wiring(unittest.TestCase):
    """The switch check: driver (the parse, ac-format's arguments, the text switches) and the plan gate's leader
    input. Off — and on while stage-select is not built — every one is what it was before L5."""

    def test_driver(self):
        from gxengine import driver
        from tests.test_test_change_switch import env_of
        on = ON_FEATURES
        for built in (False, True):
            for features, stage, want in ((None, 4, False), (on, 2, False), (on, 3, built), (on, 4, built)):
                with self.subTest(built=built, features=features, stage=stage):
                    if built:
                        with _built():
                            env = env_of(features, stage)
                            got = (driver._stage_select(env), driver._stage_select_kw(env), driver._text_switches(env))
                    else:
                        with _built(False):
                            env = env_of(features, stage)
                            got = (driver._stage_select(env), driver._stage_select_kw(env),
                                   driver._text_switches(env))
                    self.assertIs(got[0], want)
                    self.assertEqual(got[1], {"stage_select": True} if want else {})
                    self.assertEqual(stages.SWITCH in got[2], want)

    def test_plan_gate_input(self):
        import tests.test_leader_stage3 as L3
        from gxengine import schema
        from tests import test_leader as TL

        class Case(L3.Stage3Case):
            def runTest(self):
                pass
        case = Case()
        case.setUp()
        try:
            text = L3.analysis_text().replace("safety_net: none\n", "safety_net: none\nchanges: docs-only\n"
                                                                     "surfaces: ui, flow\n")
            w = L3.World3(case.tmp, procedure=TL.START, analysis=text)
            w.done_upto("ac-format")
            w.set("plan", "running", attempts=0)
            cfg = dict(TL.CONFIG, features=ON_FEATURES)
            with _built():
                inp, _ = case.build(L3.plan_request(w, config=cfg))
            self.assertEqual({k: inp["plan_gate"]["analysis"].get(k) for k in ("changes", "surfaces")},
                             {"changes": "docs-only", "surfaces": ["ui", "flow"]})
            schema.validate(inp, "leader-input")
            with self.assertRaises(Exception), _built(False):   # not built: docs-only is refused as before
                case.build(L3.plan_request(w, config=cfg))
        finally:
            case.doCleanups()



class ReplayVariant(unittest.TestCase):
    """replay_variants `stage-select`: a recorded analyze session as the engine writes it with role-text-v2 and
    stage-select on — role-text-v2's text with the claims' sentence; every other step is not applicable."""

    def brief(self, src, step_id, stage=4):
        import tests.test_role_text_v2 as RV
        v = RV.Variant()
        return v.brief(src, step_id, stage)

    def run_variant(self, name, brief):
        import json
        from gxengine import replay_variants
        return replay_variants.get(name)(json.loads(json.dumps(brief)), "/replay/in")[0]

    def test_analyze(self):
        from gxengine import instructions
        for stage in (3, 4):
            with self.subTest(stage=stage):
                brief, _, f = self.brief("start", "analyze", stage)
                got = self.run_variant(stages.SWITCH, brief)
                self.assertEqual(got["instruction"], instructions.build_instruction(
                    {"id": "analyze"}, f, stage=stage, switches=("role-text-v2", stages.SWITCH)))
                self.assertIn("`surfaces:`", got["instruction"])
                self.assertNotIn("`surfaces:`", self.run_variant("role-text-v2", brief)["instruction"])

    def test_not_applicable_and_the_role_body(self):
        from gxengine import instructions, replay_variants
        for src, step_id in (("feature", "design"), ("feature", "review-tests"), ("feature", "implement")):
            with self.subTest(step=step_id), self.assertRaises(replay_variants.VariantError):
                self.run_variant(stages.SWITCH, self.brief(src, step_id)[0])
        self.assertIn(stages.SWITCH, replay_variants.NEEDS_ROLE_FILE)
        switches = replay_variants.SWITCHES[stages.SWITCH]
        self.assertIn("docs-only", instructions.default_role_file("requirements-engineer", switches))
        self.assertEqual(instructions.plugin_role_file("requirements-engineer", switches),
                         "data/roles/v2/requirements-engineer.md")


if __name__ == "__main__":
    unittest.main()
