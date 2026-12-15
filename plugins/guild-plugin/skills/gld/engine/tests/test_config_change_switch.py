"""1.2.0 B2 — the switch `allow-config-change` (plan-e-3 §2.2 ③-b): the engine side of what it moves.

With `features.allow-config-change` in effect (features.enabled: with features.disclosure on) from stage 3:
verification-frozen discloses a golden / CI / runner / comparison-config file instead of failing (run_step
`disclose_config_changes` — runner: test_runner_stage3.FrozenConfigDisclosed); the disclosure report computes
`config-loosening` (Context.loosening — policy: test_disclosure.Loosening) and the developer's result schema offers it;
an allowance path counts as declared for golden / CI / config items (not a loosening); the developer and the done-gate
leader get the section the allowance table holds. Off — no switch, the switch without disclosure, stage 2 — nothing of
B2 happens."""

import types
import unittest
from unittest import mock

from gxengine import codes, driver, instructions, leader
from gxengine.policy import allowance, disclosure
from tests import s3_world as S
from tests import test_disclosure_switch as DS
from tests import test_stage4_wiring as T4
from tests.helpers.switches import pinned
from tests.test_test_change_switch import env_of           # 1.2.0 K1: the switches it is not given written off

ON = {"disclosure": True, "allow-config-change": True}
BOTH = {"disclosure": True, "allow-test-change": True, "allow-config-change": True}
CASES = ((None, 4, ()), ({}, 4, ()), ({"allow-config-change": True}, 4, ()), ({"disclosure": True}, 4, ()),
         (ON, 2, ()), (ON, 3, (allowance.CONFIG_CHANGE,)), (ON, 4, (allowance.CONFIG_CHANGE,)),
         (BOTH, 4, (allowance.TEST_CHANGE, allowance.CONFIG_CHANGE)),
         ({"disclosure": True, "allow-test-change": True}, 4, (allowance.TEST_CHANGE,)))
SECTION = allowance.explain(instructions.CONFIG_CHANGE_SECTION, {"switches": (allowance.CONFIG_CHANGE,)})
REVIEW = allowance.explain(instructions.CONFIG_CHANGE_REVIEW_SECTION, {"switches": (allowance.CONFIG_CHANGE,)})


class DriverWiring(unittest.TestCase):
    def test_the_switches_in_effect(self):
        for features, stage, want in CASES:
            with self.subTest(features=features, stage=stage):
                self.assertEqual(driver._rule_switches(env_of(features, stage)), want)

    def test_off_by_default(self):
        """1.2.0 K1: allow-config-change stays off by default (B2 replay below the bar) — no settings, nothing of B2;
        written true it is in effect (disclosure is on by default)."""
        for features, want in ((None, False), ({}, False), ({"allow-config-change": True}, True),
                               ({"allow-config-change": True, "disclosure": False}, False)):
            env = env_of(features, 4, pin=False)
            with self.subTest(features=features):
                self.assertIs(allowance.CONFIG_CHANGE in driver._rule_switches(env), want)
                self.assertIs(allowance.CONFIG_CHANGE in leader._rule_switches(
                    types.SimpleNamespace(stage=4, config=env.config)), want)

    def test_verification_frozen_alone_takes_the_run_argument(self):
        for features, stage, want in CASES:
            env = env_of(features, stage)
            with mock.patch.object(driver, "_heavy_kw", return_value={}), \
                    mock.patch.object(driver.factsmod, "human_ranges", return_value=False), \
                    mock.patch.object(driver.factsmod, "replaced_step_files", return_value={}), \
                    mock.patch.object(driver, "_test_removal_allowances", return_value=()):
                kw = {s: driver._run_kw(env, env.proc.step(s), env.config.command(env.proc.step(s).name))
                      for s in ("verify-gate", "verification-frozen", "no-production-change", "test")}
            with self.subTest(features=features, stage=stage):
                on = allowance.CONFIG_CHANGE in want
                self.assertEqual(kw["verification-frozen"].get("disclose_config_changes"), True if on else None)
                for s in ("verify-gate", "no-production-change", "test"):
                    self.assertNotIn("disclose_config_changes", kw[s], s)

    def test_the_report_computes_loosening_with_the_switch_only(self):
        """driver._disclosure_report: Context.loosening = disclosure on for the step and allow-config-change in effect."""
        step = types.SimpleNamespace(id="implement", role_class=codes.RoleClass.WORK.value)
        for features, stage, want in CASES:
            if stage < 3:
                continue
            env = env_of(features, stage)
            env.issue, env.repo, env.ctx = 7, "o/n", object()
            got = {}

            def report(changes, ctx, **kw):
                got["ctx"] = ctx
                return {}
            with mock.patch.object(driver.gitops, "merge_base", return_value="b"), \
                    mock.patch.object(driver.gitops, "git", return_value=""), \
                    mock.patch.object(driver.gitops, "name_status", return_value=[]), \
                    mock.patch.object(driver, "_disclosure_repro", return_value=(False, None)), \
                    mock.patch.object(driver, "_disclosure_owners", return_value={}), \
                    mock.patch.object(driver, "_disclosure_cost", return_value=None), \
                    mock.patch.object(driver, "_read_result", return_value={}), \
                    mock.patch.object(driver.complexitymod, "row", return_value=None), \
                    mock.patch.object(driver.disclosure, "report", side_effect=report):
                driver._disclosure_report(env, step, 1, {"end_head": "h", "attempt_files": []})
            with self.subTest(features=features, stage=stage):
                on = bool((features or {}).get("disclosure"))
                self.assertEqual(bool(got["ctx"].loosening), on and allowance.CONFIG_CHANGE in want)
                self.assertEqual(bool(got["ctx"].extended), on)


class AllowedIsDeclared(unittest.TestCase):
    """R: a golden / CI / config item on an allowed path counts as declared; a config-loosening item does not (the
    allowance lets the content change, the loosening still needs its reason)."""

    def test_allowance_and_loosening(self):
        rep = {"status": "ok", "items": [
            {"kind": disclosure.CI_CHANGE, "path": "ci.yml", "status": disclosure.UNDECLARED},
            {"kind": disclosure.CONFIG_LOOSENING, "path": "pubspec.yaml", "status": disclosure.UNDECLARED},
            {"kind": disclosure.GOLDEN_CHANGE, "path": "g.png", "status": disclosure.UNDECLARED}]}
        kinds = disclosure.SWITCH_KINDS[allowance.CONFIG_CHANGE]
        self.assertEqual(disclosure.undeclared_of(rep, kinds, granted=["ci.yml", "pubspec.yaml"]),
                         [{"kind": disclosure.CONFIG_LOOSENING, "path": "pubspec.yaml"},
                          {"kind": disclosure.GOLDEN_CHANGE, "path": "g.png"}])
        self.assertEqual(len(disclosure.undeclared_of(rep, kinds)), 3)


class Instruction(unittest.TestCase):
    """The developer's section and the done-gate leader's — the allowance table's `section` rules, "" without the
    switch."""

    STEP = DS.Instruction.STEP
    FIELDS = DS.Instruction.FIELDS

    def text(self, stage=4, **kw):
        return instructions.build_instruction(self.STEP, dict(self.FIELDS), stage=stage, **kw)

    def test_off_is_the_text_of_before(self):
        self.assertEqual(allowance.explain(instructions.CONFIG_CHANGE_SECTION), "")
        self.assertEqual(allowance.explain(instructions.CONFIG_CHANGE_REVIEW_SECTION,
                                           {"switches": (allowance.TEST_CHANGE,)}), "")
        for kw in ({}, {"exceptions": True}):
            self.assertEqual(self.text(switches=(allowance.TEST_CHANGE,), **kw).count("allow-config-change"), 0)

    def test_on_appends_the_section_after_the_exceptions_sections(self):
        sw = (allowance.CONFIG_CHANGE,)
        for stage in (3, 4):
            off, on = self.text(stage, exceptions=True), self.text(stage, exceptions=True, switches=sw)
            self.assertEqual(on, off.replace(instructions.exceptions_section(),
                                             instructions.exceptions_section() + "\n\n" + SECTION, 1))
            both = self.text(stage, exceptions=True, test_change=True,
                             switches=(allowance.TEST_CHANGE, allowance.CONFIG_CHANGE))
            self.assertIn(instructions.test_change_section() + "\n\n" + SECTION, both)
        self.assertNotIn(SECTION, self.text(4, switches=sw))                 # no exceptions section: no developer
        self.assertTrue(SECTION.startswith("### CI, configuration and golden changes this repository allows"))
        for words in ("`golden-change`, `ci-change`, `config-change`", "`config-loosening`", "`golden_reasons` stays",
                      "a control file", "the gate wiring", "a secret file", "`continue-on-error`"):
            self.assertIn(words, SECTION)

    def test_the_done_gate_section(self):
        f = {"issue": 7, "step": "done-gate", "attempt": 1}
        dg = codes.StopReason.DONE_GATE.value
        off = instructions.build_leader_instruction(dg, f, 4, disclosure=True)
        on = instructions.build_leader_instruction(dg, f, 4, disclosure=True, switches=(allowance.CONFIG_CHANGE,))
        sec = instructions.disclosure_review_section()
        self.assertEqual(on.replace(sec + "\n\n" + REVIEW, sec), off.replace(
            allowance.explain("leader.grant-done-gate"),
            allowance.explain("leader.grant-done-gate", {"switches": (allowance.CONFIG_CHANGE,)})))
        self.assertNotIn(REVIEW, instructions.build_leader_instruction(dg, f, 4, switches=(allowance.CONFIG_CHANGE,)))
        both = instructions.build_leader_instruction(dg, f, 4, disclosure=True, test_change=True,
                                                     switches=(allowance.TEST_CHANGE, allowance.CONFIG_CHANGE))
        self.assertIn(instructions.test_change_review_section() + "\n\n" + REVIEW, both)
        for words in ("`config-loosening`", "`rerun` the developer step", "`review.diff`",
                      "`golden-change`, `ci-change`, `config-change`"):
            self.assertIn(words, REVIEW)

    def test_the_sentences_the_switch_turns(self):
        sw = {"switches": (allowance.CONFIG_CHANGE,)}
        for rule in ("leader.grant", "leader.grant-done-gate", "leader.transform-blocked",
                     "work.allowed-files-transform"):
            with self.subTest(rule=rule):
                self.assertNotEqual(allowance.explain(rule, sw), allowance.explain(rule))
                self.assertIn("allow-config-change", allowance.explain(rule, sw))
                self.assertTrue(allowance.explain(rule, sw).startswith(allowance.explain(rule)))

    def test_the_leader_s_switches(self):
        for features, stage, want in CASES:
            r = types.SimpleNamespace(stage=stage, config=env_of(features, stage).config)
            with self.subTest(features=features, stage=stage):
                self.assertEqual(leader._rule_switches(r), want)


class _Developer(T4.Stage4World):
    features = ON

    def setUp(self):
        self.cfg = S.config(features=pinned(self.features))          # 1.2.0 K1: the rest written off
        super().setUp()

    def golden(self):
        sess = DS.ArgvSpy(self.w, self.actions())
        self.ok(self.run4(self.leader(), session=sess))
        calls = [c for c in sess.calls if "argv" in c]
        return DS.golden_of(calls[0]["argv"], self._tmp.name)


class DeveloperSession(_Developer):
    """The developer session of a stage-4 run with allow-config-change on: the D2 golden plus the generated section,
    the frame's sentences as the switch reads them, a result schema whose exceptions kinds add config-loosening."""

    def test_on_is_the_disclosure_golden_plus_the_section(self):
        got, want = self.golden(), DS.load("developer-stage4-on.json")
        self.assertEqual(got["argv"], want["argv"])
        import json

        def kinds(sch):
            sch = json.loads(sch) if isinstance(sch, str) else sch
            return sch["properties"]["exceptions"]["items"]["properties"]["kind"]["enum"]
        self.assertEqual(kinds(got["json_schema"]),                     # 1.5.0: golden-orphaned only with its switch
                         [k for k in disclosure.DECLARABLE if k != disclosure.GOLDEN_ORPHANED])
        self.assertEqual([k for k in kinds(got["json_schema"]) if k != disclosure.CONFIG_LOOSENING],
                         kinds(want["json_schema"]))
        on = "\n".join(want["instruction"]).replace(instructions.exceptions_section(), instructions.exceptions_section()
                                                    + "\n\n" + SECTION, 1)
        from gxengine import replay_variants
        on, _ = replay_variants.explain_on(on, (allowance.CONFIG_CHANGE,))
        self.assertEqual("\n".join(got["instruction"]), on)


class DeveloperSessionSwitchAlone(_Developer):
    """The switch without features.disclosure: the developer session of before (D2's off golden)."""
    features = {"allow-config-change": True}

    def test_the_switch_alone_is_the_golden_of_before(self):
        self.assertEqual(DS.argv_of(self.golden()), DS.argv_of(DS.load("developer-stage4-off.json")))


if __name__ == "__main__":
    unittest.main()
