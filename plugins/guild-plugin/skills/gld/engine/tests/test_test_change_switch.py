"""1.2.0 A3 — the switch `allow-test-change` (plan-e-3 §2.2 ③-a): the engine side of each judge it moves.

With `features.allow-test-change` in effect (features.enabled: with features.disclosure on) from stage 3, the engine
tells the commit gate of its own sessions and of its verify-gate run to record test changes instead of refusing them
(render paths `disclose_test_changes` → GLD_DISCLOSE_TEST_CHANGES). Off — no switch, the switch without disclosure,
stage 2 — nothing of A3 happens. The gate itself: test_gate_base.GateDisclosure, test_policy_allowance.GateSwitched."""

import types
import unittest
from unittest import mock

from gxengine import codes, driver, instructions, procedure, repoconfig, runner
from tests import s3_world as S
from tests import test_disclosure_switch as DS
from tests import test_stage4_wiring as T4
from tests.helpers.switches import pinned

ON = {"disclosure": True, "allow-test-change": True}
STEPS = [
    {"id": "implement", "role": "developer", "outputs": []},
    {"id": "verify-gate", "run": "verify-gate"},
    {"id": "verification-frozen", "run": "verification-frozen"},
    {"id": "no-production-change", "run": "no-production-change"},
    {"id": "test", "run": "test"},
]
CONFIG = {"format": 1, "commands": {"test": {"cmd": "true"}, "verify-gate": {"plugin": "verify-gate"},
                                    "verification-frozen": {"plugin": "verification-frozen"},
                                    "no-production-change": {"plugin": "no-production-change"}},
          "path_rules": [{"kind": "verification", "category": "test", "globs": ["test/**"]},
                         {"kind": "safety-net", "globs": ["test/**/*_net_test.sh"]}]}


def env_of(features=None, stage=4, pin=True):
    """1.2.0 K1: the switches `features` does not name are written off (tests.helpers.switches) — `pin=False`: the
    settings as given (None: no `features`, the defaults)."""
    feats = pinned(features) if pin else features
    cfg = dict(CONFIG, **({"features": feats} if feats is not None else {}))
    proc = procedure.Procedure({"format": 1, "issue": 7, "revision": 1,
                                "origin": {"template": "feature", "version": "1", "start": "1"}, "steps": STEPS})
    return types.SimpleNamespace(proc=proc, config=repoconfig.RepoConfig(cfg), stage=stage, paths=object(),
                                 state={"steps": [{"id": s["id"]} for s in STEPS]},
                                 units=types.SimpleNamespace(runner=runner, testchange=types.SimpleNamespace(
                                     allowed=lambda st: [])))


class DriverWiring(unittest.TestCase):
    CASES = ((None, 4, False), ({}, 4, False), ({"allow-test-change": True}, 4, False),
             ({"disclosure": True}, 4, False), ({"disclosure": True, "allow-test-change": False}, 4, False),
             (ON, 2, False), (ON, 3, True), (ON, 4, True))

    def test_in_effect_only_with_disclosure_from_stage_3(self):
        for features, stage, want in self.CASES:
            with self.subTest(features=features, stage=stage):
                self.assertIs(driver._test_change_disclosed(env_of(features, stage)), want)

    def test_on_by_default(self):
        """1.2.0 K1: allow-test-change and disclosure are on by default — in effect from stage 3 with no settings,
        off again when the repository writes either false."""
        for features, stage, want in ((None, 4, True), (None, 3, True), (None, 2, False), ({}, 4, True),
                                      ({"allow-test-change": False}, 4, False), ({"disclosure": False}, 4, False)):
            with self.subTest(features=features, stage=stage):
                self.assertIs(driver._test_change_disclosed(env_of(features, stage, pin=False)), want)

    def test_the_checks_that_take_the_run_argument(self):
        """verify-gate, verification-frozen (and safety-net-proof — an evidence run, TEST_CHANGE_CHECKS) get it;
        no-production-change (absolute line 10) and a repository command never do."""
        P = codes.PluginCommand
        self.assertEqual(driver.TEST_CHANGE_CHECKS, (P.VERIFY_GATE.value, P.VERIFICATION_FROZEN.value,
                                                     P.SAFETY_NET_PROOF.value))
        for features, stage, want in self.CASES:
            env = env_of(features, stage)
            with mock.patch.object(driver, "_heavy_kw", return_value={}), \
                    mock.patch.object(driver.factsmod, "human_ranges", return_value=False), \
                    mock.patch.object(driver.factsmod, "replaced_step_files", return_value={}), \
                    mock.patch.object(driver, "_test_removal_allowances", return_value=()):
                kw = {s: driver._run_kw(env, env.proc.step(s), env.config.command(env.proc.step(s).name))
                      for s in ("verify-gate", "verification-frozen", "no-production-change", "test")}
            with self.subTest(features=features, stage=stage):
                for s in ("verify-gate", "verification-frozen"):
                    self.assertEqual(kw[s].get("disclose_test_changes"), True if want else None, s)
                for s in ("no-production-change", "test"):
                    self.assertNotIn("disclose_test_changes", kw[s], s)


class WhichGateRuns(unittest.TestCase):
    """Where GLD_DISCLOSE_TEST_CHANGES is read: the engine's role session commits through the PLUGIN's gate (its own
    --settings PreToolUse hook), never the repository's installed copy — the repository's .claude/settings.json hooks
    are not loaded (`--setting-sources ""`) and git's hooks (the installed pre-commit, lefthook) are off
    (core.hooksPath=/dev/null) — and verify-gate runs the plugin's gate as well. So allow-test-change needs no
    repository change in an engine session, and the repository's copy only ever judges a person's commit."""

    def test_the_role_session_runs_the_plugin_gate_only(self):
        from gxengine import defaults, render
        self.assertIn("--setting-sources", render.CLAUDE_FIXED_FLAGS)
        self.assertEqual(render.CLAUDE_FIXED_FLAGS[render.CLAUDE_FIXED_FLAGS.index("--setting-sources") + 1], "")
        self.assertEqual({k: defaults.ENV_SESSION_SET[k] for k in ("GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0")},
                         {"GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": "/dev/null"})
        from tests.test_render import build
        inp = build("work-developer.json")
        hook = render.render_settings(inp)["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        self.assertIn(inp.paths["plugin_root"] + "/" + render.GATE_HOOK_REL, hook)
        self.assertNotIn(".claude/guild/gates/scripts", hook)

    def test_verify_gate_runs_the_plugin_gate(self):
        import os
        from scripts import verify_gate
        self.assertEqual(verify_gate.GATE, os.path.join(os.path.dirname(verify_gate.ENGINE_DIR), "gates",
                                                        "gate_precommit.py"))


class AllowedIsDeclared(unittest.TestCase):
    """1.2.0 A3 (R): an undeclared allow-test-change item on a path a test-change allowance of the Issue names counts as
    declared — no return; the same item without the allowance is sent back (A2: test_disclosure_return)."""

    def test_no_return_for_an_allowed_path(self):
        from gxengine.policy import disclosure
        env = env_of(ON, 4)
        env.units.testchange = types.SimpleNamespace(allowed=lambda st: ["test/a_test.dart"])
        step = types.SimpleNamespace(id="implement", role_class=codes.RoleClass.WORK.value)
        rep = {"status": "ok", "items": [{"kind": disclosure.TEST_MODIFIED, "path": "test/a_test.dart",
                                          "status": disclosure.UNDECLARED}]}
        done = types.SimpleNamespace(status="done")
        with mock.patch.object(driver, "_disclosure_computed", return_value=rep):
            self.assertEqual(driver._disclosure_return(env, step, 1, done, {}), (rep, None))


class PathsSpy(S.FakeSession):
    """The stage-3 fake session, keeping the render paths of each role call."""

    def run_session(self, inp, attempt_dir, base_env, **kw):
        got = super().run_session(inp, attempt_dir, base_env, **kw)
        self.calls[-1]["paths"] = dict(inp.paths)
        return got


class _Sessions(T4.Stage4World):
    features = None
    pin = True                       # 1.2.0 K1: the switches `features` does not name written off; False: as given

    def setUp(self):
        feats = pinned(self.features) if self.pin else self.features
        self.cfg = S.config(**({"features": feats} if feats is not None else {}))
        super().setUp()

    def role_paths(self):
        sess = PathsSpy(self.w, self.actions())
        self.ok(self.run4(self.leader(), session=sess))
        return [c["paths"] for c in sess.calls if "paths" in c]


class SessionsOff(_Sessions):
    def test_no_role_session_gets_the_variable(self):
        got = self.role_paths()
        self.assertTrue(got)
        self.assertEqual([p for p in got if "disclose_test_changes" in p], [])


class SessionsSwitchWithoutDisclosure(SessionsOff):
    features = {"allow-test-change": True}


class SessionsOn(_Sessions):
    features = ON

    def test_every_role_session_gets_the_variable(self):
        got = self.role_paths()
        self.assertTrue(got)
        self.assertEqual({p.get("disclose_test_changes") for p in got}, {True})


class SessionsDefault(SessionsOn):
    """1.2.0 K1: settings without `features` — the switch and disclosure are on by default."""
    pin = False


class Instruction(unittest.TestCase):
    """instructions.build_instruction(test_change=…) — the developer's generated section (plan-e-3 ③-a instruction row:
    "allowed, declare it in `exceptions`" settles D2's "say why in `note`" conflict)."""

    STEP = DS.Instruction.STEP
    FIELDS = DS.Instruction.FIELDS

    def text(self, stage=4, **kw):
        return instructions.build_instruction(self.STEP, dict(self.FIELDS), stage=stage, **kw)

    def test_off_is_the_text_of_before(self):
        for kw in ({}, {"exceptions": True}):
            self.assertEqual(self.text(test_change=False, **kw), self.text(**kw))
            self.assertNotIn(instructions.TEST_CHANGE_HEADING, self.text(**kw))

    def test_on_appends_the_section_right_after_the_exceptions_section(self):
        for stage in (3, 4):
            off, on = self.text(stage, exceptions=True), self.text(stage, exceptions=True, test_change=True)
            self.assertEqual(on, off.replace(instructions.exceptions_section(),
                                             instructions.exceptions_section() + "\n\n"
                                             + instructions.test_change_section(), 1))
            self.assertEqual(on.count(instructions.TEST_CHANGE_HEADING), 1)

    def test_it_goes_with_the_exceptions_section_only(self):
        with self.assertRaisesRegex(ValueError, "goes with the exceptions section"):
            self.text(test_change=True)

    def test_the_section_says_what_d2_left_open(self):
        t = instructions.test_change_section()
        for words in ("replaces \"Never weaken verification\" and \"say why in `note`\"", "in `exceptions`, not in `note`",
                      "test-deleted", "test-modified", "assertion-decrease", "skip-added", "`evidence`",
                      "`discoveries`", "a focus directive", "`.only`", "`fit`", "goes to a human"):
            self.assertIn(words, t)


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
    """The developer session of a stage-4 run with the switch on: the D2 golden (test_disclosure_switch, disclosure
    on) plus test_change_section, the work frame's allowance sentence as policy.allowance.explain gives it with the
    switch (1.2.0 A4), every other argument the same."""

    def test_on_is_the_disclosure_golden_plus_the_section(self):
        got, want = self.golden(), DS.load("developer-stage4-on.json")
        self.assertEqual(got["argv"], want["argv"])
        self.assertEqual(got["json_schema"], want["json_schema"])
        on = "\n".join(want["instruction"]).replace(instructions.exceptions_section(), instructions.exceptions_section()
                                                    + "\n\n" + instructions.test_change_section(), 1)
        from gxengine import replay_variants             # 1.2.0 A4: the frame's allowance sentence as the switch reads it
        on, n = replay_variants.explain_on(on)
        self.assertEqual(n, 1)                          # frames/stage4-work.md "Allowed test files"
        self.assertEqual("\n".join(got["instruction"]), on)


class DeveloperSessionSwitchAlone(_Developer):
    """The switch without features.disclosure: the developer session of before (D2's off golden)."""
    features = {"allow-test-change": True}

    def test_the_switch_alone_is_the_golden_of_before(self):
        self.assertEqual(DS.argv_of(self.golden()), DS.argv_of(DS.load("developer-stage4-off.json")))

if __name__ == "__main__":
    unittest.main()
