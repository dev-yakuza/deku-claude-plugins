"""1.3.0 E1 (features.evidence-facts, on by default) — where evidence runs on this machine, as facts.

jli #230 rc.2: the plan said "red test = Playwright e2e under apps/visa-home/e2e" and diagnose named Playwright too; no
evidence run here collects that place (the `test` command is vitest through turbo, `e2e` is not checked locally: its
browser cannot start in srt). The reproduce session then found it out ($2.08, a human stop). Now:

  facts       runner.evidence_facts — the `test` command and the runners it runs (command strings and package.json
              scripts; no runner setting read), the `e2e` state (runnable / not-checked-locally with its note / absent)
              and one line
  plan gate   the leader input's plan_gate.evidence and the generated section (leader.evidence_section); off → the
              input and the instruction of before
No paid call, no real gh.
"""

import unittest

from gxengine import driver, features, leader, repoconfig, runner, schema
from tests import s3_world as S
from tests import test_runner as TR

# jli's settings as they are (`.claude/guild/config.json`, F6): no `e2e` command, its note in not_checked_locally (the
# note's path is jli's own record, split only so promote's check-excluded does not read it as a release-excluded folder)
JLI_NOTE = ("Playwright Chromium needs Mach IPC (bootstrap_check_in Permission denied) and no sandbox exception lifts "
            "it; with allow_local_binding the server starts and 144 tests pass, ~260 Chromium-project tests fail "
            "(measured 2026-11-23, tools" "/out/BASE_GREEN.md) (base-green check: cannot run inside the sandbox — human "
            "decision)")
JLI = {"format": 1, "commands": {"test": {"cmd": "pnpm exec turbo run test --env-mode=loose"}},
       "not_checked_locally": [{"name": "e2e", "note": JLI_NOTE}]}
JLI_FILES = {
    "package.json": '{"name": "visa-service", "packageManager": "pnpm@8.15.0", "scripts": {"test": "turbo run test"}}',
    "turbo.json": '{"tasks": {"test": {}}}',
    "apps/visa-home/package.json": '{"name": "visa-home", "scripts": {"test": "vitest run", "test:e2e": "playwright test"}}',
    "packages/sheets/package.json": '{"name": "sheets", "scripts": {"test": "vitest run --coverage"}}',
    "packages/types/package.json": '{"name": "types", "scripts": {"build": "tsc"}}'}
WORD_APP_TEST = ("export PATH=\"$GLD_FLUTTER_ROOT/bin:$PATH\"; export HOME=\"$GLD_HOME\"; mkdir -p \"$HOME\"; flutter test "
                 "--fail-fast --concurrency=6 $(find test -name '*_test.dart' | sort)")
WORD_APP = {"format": 1, "commands": {"test": {"cmd": WORD_APP_TEST}},
            "not_checked_locally": [{"name": "code_quality/test_all", "note": "needs sudo (CI machine setup)"},
                                    {"name": "e2e_test/e2e_test", "note": "needs an Android emulator / SDK manager"}]}


class Facts(TR.Base):
    def facts(self, raw, files=None, e2e_on=False):
        for rel, text in (files or {}).items():
            self.repo.write(rel, text)
        base = self.repo.commit("settings")
        return runner.evidence_facts(self.ctx, repoconfig.RepoConfig(raw), base, e2e_on)

    def test_jli(self):
        f = self.facts(JLI, JLI_FILES)
        self.assertEqual(f["test"], {"cmd": "pnpm exec turbo run test --env-mode=loose", "files_cmd": None,
                                     "runners": [{"dir": "apps/visa-home", "runner": "vitest"},
                                                 {"dir": "packages/sheets", "runner": "vitest"}]})
        self.assertEqual(f["e2e"], {"state": "not-checked-locally", "cmd": None, "collects": [],
                                    "note": f"e2e: {JLI_NOTE}"})
        self.assertEqual(f["line"], (
            "Evidence runs here: `test` (vitest in apps/visa-home, vitest in packages/sheets; its include / exclude "
            f"settings not read). `e2e` is not checked locally — e2e: {JLI_NOTE} — a reproduction that needs a browser "
            "or a device collects no evidence on this machine; choose a `test`-runner reproduction or escalate for "
            "human evidence."))

    def test_word_app(self):
        f = self.facts(WORD_APP)
        self.assertEqual(f["test"]["runners"], [{"dir": "", "runner": "flutter"}])
        self.assertEqual((f["e2e"]["state"], f["e2e"]["note"]),
                         ("not-checked-locally", "e2e_test/e2e_test: needs an Android emulator / SDK manager"))
        self.assertIn("Evidence runs here: `test` (flutter in the root;", f["line"])

    def test_e2e_runnable(self):
        raw = dict(JLI, commands=dict(JLI["commands"], e2e={"cmd": "pnpm --filter visa-home test:e2e",
                                                            "collects": ["apps/visa-home/e2e/**/*.spec.ts"]}))
        off = self.facts(raw, JLI_FILES)
        self.assertEqual(off["e2e"], {"state": "runnable", "cmd": "pnpm --filter visa-home test:e2e",
                                      "collects": ["apps/visa-home/e2e/**/*.spec.ts"], "note": None})
        self.assertIn("`e2e` runs here only as a template's `e2e` step, and no evidence run uses it "
                      "(features.e2e-evidence off)", off["line"])                          # 1.5.1 D6: not "as a gate"
        on = self.facts(raw, e2e_on=True)
        self.assertIn("`e2e` runs here for a reproduction: the reproduce files inside apps/visa-home/e2e/**/*.spec.ts "
                      "run with `e2e` (`pnpm --filter visa-home test:e2e`)", on["line"])

    def test_unknown_runner_and_no_e2e(self):
        f = self.facts({"format": 1, "commands": {"test": {"cmd": "make check", "files_cmd": "make t F={files}"}}})
        self.assertEqual(f["test"], {"cmd": "make check", "files_cmd": "make t F={files}",
                                     "why": "no known test runner read from the command (the engine reads flutter / "
                                            "dart test, pytest, vitest, jest, Playwright, Cypress, package scripts and "
                                            "turbo)"})
        self.assertEqual(f["e2e"]["state"], "absent")
        self.assertIn("There is no `e2e` command", f["line"])

    def test_runner_forms(self):
        for cmd, want in (("python -m pytest -q", "pytest"), ("uv run pytest", "pytest"), ("npx jest", "jest"),
                          ("fvm flutter test integration_test", "flutter-integration"), ("dart test", "dart")):
            with self.subTest(cmd=cmd):
                f = self.facts({"format": 1, "commands": {"test": {"cmd": cmd}}})
                self.assertEqual(f["test"]["runners"], [{"dir": "", "runner": want}])


class HumanState(TR.Base):
    """1.3.0 E2 (features.human-evidence): an outside check with `collects` makes the e2e state `human` and the line
    says a person runs a browser reproduction twice; the plan notice then knows the e2e runners; off, as before."""

    CHECK = {"name": "e2e", "what": "browser e2e", "cmd": "pnpm build:e2e && pnpm --filter visa-home test:e2e",
             "collects": ["apps/visa-home/e2e/**/*.spec.ts"]}

    def facts(self, raw, human_on):
        for rel, text in JLI_FILES.items():
            self.repo.write(rel, text)
        base = self.repo.commit("settings")
        return runner.evidence_facts(self.ctx, repoconfig.RepoConfig(raw), base, False, human_on)

    def test_on_with_collects(self):
        raw = dict(JLI, outside_checks=[self.CHECK])
        f = self.facts(raw, True)
        self.assertEqual(f["e2e"], {"state": "human", "cmd": self.CHECK["cmd"], "collects": self.CHECK["collects"],
                                    "note": "outside check `e2e`"})
        self.assertIn("A browser or device reproduction inside apps/visa-home/e2e/**/*.spec.ts is a person's run, "
                      "twice per Issue (red before the fix, green after it): the engine stops and a person runs its "
                      "helper outside the sandbox (outside check `e2e`: `pnpm build:e2e && pnpm --filter visa-home "
                      "test:e2e`)", f["line"])
        self.assertIsNone(runner.plan_evidence_notice("reproduce with a Playwright spec under e2e/", f))
        self.assertIsNotNone(runner.plan_evidence_notice("reproduce with pytest", f))

    def test_off_or_without_collects_as_before(self):
        # 1.4.3: `browser` names the registered outside checks (runner.browser_facts) — the evidence facts of before
        # are the other keys
        drop = lambda f: {k: v for k, v in f.items() if k != "browser"}
        before = self.facts(JLI, False)
        self.assertEqual(drop(self.facts(dict(JLI, outside_checks=[self.CHECK]), False)), drop(before))
        no_collects = {k: v for k, v in self.CHECK.items() if k != "collects"}
        got = self.facts(dict(JLI, outside_checks=[no_collects]), True)
        self.assertEqual(drop(got), drop(before))
        self.assertEqual(got["browser"]["outside_checks"], [{"name": "e2e", "what": "browser e2e"}])
        self.assertEqual(before["e2e"]["state"], "not-checked-locally")


class PlanGate(unittest.TestCase):
    """The plan gate's leader input and instruction: off (evidence None) the ones of before; on schema-valid, the
    generated section before "## Your answer"."""

    def setUp(self):
        import tests.test_leader_stage3 as L3

        class Case(L3.Stage3Case):
            def runTest(self):
                pass
        self.L3, self.case = L3, Case()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.w = L3.plan_world(self.case.tmp, type="bug")

    def instruction(self, req):
        inp, al = self.case.build(req)
        return inp, leader._instruction(req, al, "/in", ["issue.md"], [], 1, 0, [])

    def test_off(self):
        inp, text = self.instruction(self.L3.plan_request(self.w))
        self.assertNotIn("evidence", inp["plan_gate"])
        self.assertNotIn(leader.EVIDENCE_HEADING, text)

    def test_on(self):
        ev = {"test": {"cmd": "pnpm exec turbo run test --env-mode=loose", "files_cmd": None,
                       "runners": [{"dir": "apps/visa-home", "runner": "vitest"}]},
              "e2e": {"state": "not-checked-locally", "cmd": None, "collects": [], "note": f"e2e: {JLI_NOTE}"},
              "line": "Evidence runs here: …"}
        inp, text = self.instruction(self.L3.plan_request(self.w, evidence=ev))
        schema.validate(inp, "leader-input")
        self.assertEqual(inp["plan_gate"]["evidence"], ev)
        self.assertIn(leader.evidence_section(), text)
        self.assertLess(text.index(leader.EVIDENCE_HEADING), text.index("## Your answer"))


class Driver(S.Stage3):
    """The driver gives the plan-gate leader the facts with the switch on (the default), none with it off."""

    cfg = S.config()

    def plan_requests(self, ld):
        return [c["request"] for c in ld.calls if c["situation"] == "plan-gate"]

    def test_on_by_default(self):
        ld = self.leader({"plan-gate": [S.plan_ok("feature")]})
        self.run3(ld, mode="unattended")
        req = self.plan_requests(ld)[0]
        self.assertEqual(req.evidence["test"]["cmd"], self.config_raw()["commands"]["test"]["cmd"])
        self.assertIn(req.evidence["e2e"]["state"], ("runnable", "absent", "not-checked-locally"))
        self.assertTrue(req.evidence["line"])
        self.assertIs(features.enabled(self.cfg, "evidence-facts"), True)

    def config_raw(self):
        return getattr(self.cfg, "raw", self.cfg)


class DriverOff(Driver):
    cfg = S.config(features={"evidence-facts": False})

    def test_on_by_default(self):
        ld = self.leader({"plan-gate": [S.plan_ok("feature")]})
        self.run3(ld, mode="unattended")
        self.assertIsNone(self.plan_requests(ld)[0].evidence)
        self.assertIs(driver._evidence_facts_on(type("E", (), {"stage": 3, "config": self.cfg})), False)


class Brief(S.Stage3):
    """diagnose (before an evidence run) and the evidence author get the line; fix does not; off → the briefs of before.
    jli's not_checked_locally `e2e` entry is in the line, and in the evidence-not-collected leader paragraph."""

    cfg = S.config(not_checked_locally=[{"name": "e2e", "note": JLI_NOTE}])

    def setUp(self):
        super().setUp()
        from tests import test_e4_bug_guard as E4
        self.w.set_gh(E4.gh())

    def go(self):
        from tests import test_evidence_not_collected as N
        ld = self.leader({"plan-gate": [S.plan_ok("bug")]})
        self.run3(ld, mode="unattended", session=N.Stop.session_(self))

    def test_on(self):
        self.go()
        fact = self.brief("reproduce", 1)["facts"][driver.EVIDENCE_HERE_FACT]
        self.assertTrue(fact.startswith("Evidence runs here: `test` (`true` — no known test runner"), fact)
        self.assertIn(f"`e2e` is not checked locally — e2e: {JLI_NOTE}", fact)
        self.assertNotIn(driver.EVIDENCE_HERE_FACT, self.brief("fix", 1)["facts"])
        self.assertIn("evidence run `repro-red`", self.brief("reproduce", 1)["facts"])

    def test_the_not_collected_paragraph_names_the_entry(self):
        from tests import test_evidence_not_collected as N
        ld = self.leader({"plan-gate": [S.plan_ok("bug")],
                          "on-fail-exceeded": [S.W.leader_answer("escalate", reason="needs-human-decision", note="x")]})
        self.run3(ld, mode="unattended", session=N.Stop.session_(self), runner=N.Stop.runner_(self),
                  results=N.Stop.results_(self))
        text = [c for c in ld.calls if c["situation"] == "on-fail-exceeded"][0]["request"].failure_summary
        self.assertIn(f"A `rerun` with no new direction ends the same way. This repository lists `e2e` as not checked "
                      f"locally: {JLI_NOTE}", text)


class BriefSteps(unittest.TestCase):
    """Which steps get the line: diagnose before an evidence run, the evidence author (with E2E_DIRECT when e2e-evidence
    is on and `e2e` runs with `collects`), no other step, nothing before stage 3 or with the switch off."""

    STEPS = [{"id": "analyze", "role": "requirements-engineer", "outputs": ["docs/specs/7/analysis.md"]},
             {"id": "plan", "check": "plan-gate"},
             {"id": "diagnose", "role": "tech-lead", "outputs": ["docs/specs/7/diagnosis.md"]},
             {"id": "reproduce", "role": "developer", "outputs": ["tests/test_*.py"]},
             {"id": "repro-red", "run": "repro-red"},
             {"id": "fix", "role": "developer", "outputs": []}]
    EV = {"line": "Evidence runs here: L.", "e2e": {"state": "runnable", "collects": ["e2e/**"], "cmd": "x", "note": None},
          "test": {"cmd": "pytest", "files_cmd": None, "runners": [{"dir": "", "runner": "pytest"}]}}

    def env(self, steps=None, stage=3, **features_):
        import types
        from gxengine import procedure as procmod
        proc = procmod.Procedure({"format": 1, "issue": 7, "revision": 1,
                                  "origin": {"template": "bug", "version": "1", "start": "1"},
                                  "steps": steps or self.STEPS})
        cfg = repoconfig.RepoConfig({"format": 1, "features": features_, "commands": {
            "test": {"cmd": "pytest"}, "repro-red": {"plugin": "repro-red"}}})
        return types.SimpleNamespace(stage=stage, proc=proc, config=cfg, commands=cfg.command_names(),
                                     units=types.SimpleNamespace(runner=runner))

    def facts(self, env, step):
        from unittest import mock
        with mock.patch.object(driver, "_evidence_of", return_value=self.EV), \
                mock.patch.object(driver, "_plan_note", return_value=""):
            return driver._evidence_facts(env, env.proc.step(step))

    def test_steps(self):
        env = self.env()
        self.assertEqual(self.facts(env, "diagnose"), {driver.EVIDENCE_HERE_FACT: "Evidence runs here: L."})
        self.assertEqual(self.facts(env, "reproduce")[driver.EVIDENCE_HERE_FACT], "Evidence runs here: L.")
        # 1.5.1 D6: after the plan gate, no `e2e` step and `e2e` runnable — the step is told no e2e spec runs here
        self.assertEqual(self.facts(env, "fix"),
                         {driver.E2E_HERE_FACT: runner.e2e_steps_line({runner.THIS_PROCEDURE: False}).strip()})
        self.assertEqual(self.facts(env, "analyze"), {}, "before the plan gate: the leader gets it there")
        on = self.env(**{"e2e-evidence": True})
        self.assertEqual(self.facts(on, "reproduce")[driver.EVIDENCE_HERE_FACT],
                         "Evidence runs here: L." + driver.E2E_DIRECT.format(collects="e2e/**"))
        self.assertEqual(self.facts(on, "diagnose"), {driver.EVIDENCE_HERE_FACT: "Evidence runs here: L."})

    def test_the_engines_browser_is_not_the_developers(self):
        """1.4.2: with sandbox_exceptions.browser the author is told not to run `e2e` itself (no browser there)."""
        on = self.env(**{"e2e-evidence": True})
        on.config.raw["sandbox_exceptions"] = {"allow_local_binding": True, "browser": "playwright-chromium@1.59.1"}
        self.assertEqual(self.facts(on, "reproduce")[driver.EVIDENCE_HERE_FACT],
                         "Evidence runs here: L." + driver.E2E_ENGINE_BROWSER.format(collects="e2e/**"))

    def test_the_line_says_what_the_engines_browser_cannot_reach(self):
        """1.4.2 (jli #276): the leader and the author read it before a reproduction is paid for."""
        raw = {"format": 1, "commands": {"test": {"cmd": "pytest"}, "e2e": {"cmd": "x", "collects": ["e2e/**"]}}}
        line = lambda exc: runner.evidence_facts_at(dict(raw, sandbox_exceptions=exc), [], lambda p: None, True)["line"]
        plain, exc = line({}), {"allow_local_binding": True, "browser": "playwright-chromium@1.59.1"}
        self.assertEqual(line(exc), plain + runner.ENGINE_BROWSER_LINE)

    def test_none(self):
        self.assertEqual(self.facts(self.env(**{"evidence-facts": False}), "diagnose"), {})
        self.assertEqual(self.facts(self.env(stage=2), "diagnose"), {})
        self.assertNotIn(driver.EVIDENCE_HERE_FACT, self.facts(self.env(**{"evidence-facts": False}), "reproduce"))
        no_run = [s for s in self.STEPS if s["id"] != "repro-red"]
        self.assertNotIn(driver.EVIDENCE_HERE_FACT, self.facts(self.env(steps=no_run), "diagnose"))


class E2eWiring(Brief):
    """features.e2e-evidence on → repro-red's run_step gets e2e_evidence (the fake runner records it); off → not."""

    cfg = S.config(features={"e2e-evidence": True})
    want = True
    test_on = test_the_not_collected_paragraph_names_the_entry = None

    def test_repro_red_gets_it(self):
        self.go()
        calls = [c for c in self.runner.s3 if c["step"] == "repro-red"]
        self.assertTrue(calls)
        self.assertTrue(all(c["e2e_evidence"] is self.want for c in calls), calls)
        self.assertTrue(all(c["e2e_evidence"] is False for c in self.runner.s3 if c["step"] != "repro-red"))


class E2eWiringOff(E2eWiring):
    cfg = S.config()
    want = False


class BriefOff(Brief):
    cfg = S.config(not_checked_locally=[{"name": "e2e", "note": JLI_NOTE}], features={"evidence-facts": False})

    def test_on(self):
        self.go()
        for step in ("reproduce", "fix"):
            self.assertNotIn(driver.EVIDENCE_HERE_FACT, self.brief(step, 1)["facts"])

    def test_the_not_collected_paragraph_names_the_entry(self):
        from tests import test_evidence_not_collected as N
        ld = self.leader({"plan-gate": [S.plan_ok("bug")],
                          "on-fail-exceeded": [S.W.leader_answer("escalate", reason="needs-human-decision", note="x")]})
        self.run3(ld, mode="unattended", session=N.Stop.session_(self), runner=N.Stop.runner_(self),
                  results=N.Stop.results_(self))
        text = [c for c in ld.calls if c["situation"] == "on-fail-exceeded"][0]["request"].failure_summary
        self.assertNotIn("as not checked locally", text)


class ReplayVariant(PlanGate):
    """replay variant evidence-facts: a recorded plan-gate session becomes the call of the engine with the switch on (the
    input and the instruction byte for byte); an evidence author gets the fact; others are not applicable."""

    EV = {"test": {"cmd": "true", "files_cmd": None, "why": "w"},
          "e2e": {"state": "absent", "cmd": None, "collects": [], "note": None}, "line": "Evidence runs here: L."}

    def session(self, inp, text, facts=EV):
        import json
        import os
        import tempfile
        from gxengine import replay_variants
        d = tempfile.mkdtemp(dir=self.case.tmp)
        in_dir = os.path.join(d, "in")
        os.makedirs(in_dir)
        with open(os.path.join(in_dir, "leader-input.json"), "w", encoding="utf-8") as f:
            json.dump(inp, f)
        if facts is not None:
            with open(os.path.join(d, replay_variants.EVIDENCE_FILE), "w", encoding="utf-8") as f:
                json.dump(facts, f)
        return {"instruction": text, "kind": "check"}, in_dir

    def test_plan_gate(self):
        import json
        import os
        from gxengine import replay_variants
        off_inp, off = self.instruction(self.L3.plan_request(self.w))
        on_inp, on = self.instruction(self.L3.plan_request(self.w, evidence=self.EV))
        brief, in_dir = self.session(off_inp, off)
        got, _ = replay_variants.get("evidence-facts")(brief, in_dir)
        self.assertEqual(got["instruction"], on)
        with open(os.path.join(in_dir, "leader-input.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), json.loads(json.dumps(on_inp)))
        self.assertIn("evidence-facts", replay_variants.REBUILT)
        with self.assertRaises(replay_variants.VariantError):          # recorded with it already
            replay_variants.get("evidence-facts")(*self.session(on_inp, on))
        with self.assertRaises(replay_variants.VariantError):          # no facts file
            replay_variants.get("evidence-facts")(*self.session(off_inp, off, facts=None))

    def test_author_and_others(self):
        from gxengine import instructions, replay_variants
        old = {"evidence run `repro-red`": "runs your files"}
        brief = {"kind": "role", "facts": old, "instruction": "head\n\n" + instructions.facts_section(old) + "\n\ntail"}
        b, in_dir = self.session({}, "")
        got, _ = replay_variants.get("evidence-facts")(dict(brief), in_dir)
        new = dict(old, **{instructions.EVIDENCE_HERE_FACT: "Evidence runs here: L."})
        self.assertEqual(got["facts"], new)
        self.assertEqual(got["instruction"], "head\n\n" + instructions.facts_section(new) + "\n\ntail")
        for other in ({"kind": "role", "facts": {}, "instruction": "x"}, {"kind": "check", "instruction": "x"}):
            with self.subTest(other=other), self.assertRaises(replay_variants.VariantError):
                replay_variants.get("evidence-facts")(other, self.session({"situation": "done-gate", "stage": 3},
                                                                          "x")[1])

    def test_facts_of_a_checkout(self):
        import os
        from gxengine import gitops, replay
        from tests.helpers.gitrepo import GitRepo
        repo = GitRepo.create(os.path.join(self.case.tmp, "co"), files=JLI_FILES, with_remote=False)
        sha = repo.git("rev-parse", "HEAD").strip()
        git_dir = os.path.join(os.path.realpath(repo.path), ".git")
        ctx = gitops.GitContext(git_dir, git_dir, repo.path, repo.path, sha, None, None, base_env=repo.env)
        self.assertEqual(replay.evidence_of(repo.path, {"base_sha": sha}, JLI, repo.env),
                         runner.evidence_facts(ctx, repoconfig.RepoConfig(JLI), sha))


if __name__ == "__main__":
    unittest.main()
