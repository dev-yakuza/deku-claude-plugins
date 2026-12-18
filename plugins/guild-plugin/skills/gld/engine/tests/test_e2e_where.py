"""1.5.1 D6 (jli #345, 1.5.1-rc.3) — where `e2e` runs, said so no one reads it as "the engine runs the e2e suite".

jli's procedure copies have no `e2e` step: `e2e` runs here for a bug's reproduction only (repro-red and the check after
the fix). The plan gate read `evidence.line` "`e2e` runs here: a reproduction inside apps/visa-home/e2e/** runs with
`e2e`" and `evidence.browser` "a check written as an e2e test … runs there" as "a browser check runs in the engine's
e2e", planned the feature template, and told the roles so; the QA task said "E2E already ran as engine steps", so the
checklist left out the analysis' AC #8 (the whole e2e suite run, failure 0 — the repository runs it in PR CI). The done
gate then had a criterion no step can prove and escalated `env-problem`. Now:

  facts       evidence.line names the templates (plan gate) or the procedure (brief) with and without an `e2e` step;
              without one: no e2e spec, new or old, and not the whole suite runs here — CI's or a person's
  briefs      every role step after the plan gate of a procedure without an `e2e` step gets that sentence (a fact)
  texts       qa: E2E ran only where the procedure has the step; analyze: such a result is a criterion a person or
              CI checks before the merge; plan gate (evidence section): such a criterion goes to the checklist;
              done gate: it is `manual` with its checklist item (a missing item is a rerun), not `env-problem`
No paid call, no real gh.
"""

import os
import unittest

from gxengine import driver, instructions, leader, runner
from tests import s3_world as S

E2E = {"cmd": "pnpm build:e2e && CI=1 pnpm --filter visa-home test:e2e",
       "collects": ["apps/visa-home/e2e/**/*.spec.ts"]}
RAW = {"format": 1, "commands": {"test": {"cmd": "pytest"}, "e2e": E2E}}
TASKS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "tasks")

WITHOUT_FEATURE = (" No step of the feature template runs `e2e` beyond a reproduction's files (its test, lint, "
                   "typecheck, build, verify-gate and done-gate run no e2e spec): whether a new or changed e2e spec "
                   "passes, and the whole e2e suite, is not checked here — the pull request's CI or a person checks "
                   "it, and a criterion only such a run proves is an item of the manual test checklist, not one a "
                   "step proves here.")


def line(e2e_on=True, e2e_steps=None, raw=RAW):
    return runner.evidence_facts_at(raw, [], lambda p: None, e2e_on, e2e_steps=e2e_steps)["line"]


def task(rel):
    with open(os.path.join(TASKS, rel), encoding="utf-8") as f:
        return f.read()


class Line(unittest.TestCase):
    def test_jli_345_feature_without_the_step(self):
        got = line(e2e_steps={"feature": False})
        self.assertIn(" `e2e` runs here for a reproduction: the reproduce files inside apps/visa-home/e2e/**/*.spec.ts "
                      f"run with `e2e` (`{E2E['cmd']}`)", got)
        self.assertTrue(got.endswith(WITHOUT_FEATURE), got)
        self.assertNotIn("`e2e` runs here: a reproduction", got)

    def test_templates_with_and_without(self):
        got = line(e2e_steps={"refactor": True, "refactor-net": False, "safety-net": False})
        self.assertIn(" The `e2e` step of the refactor template runs the whole e2e suite.", got)
        self.assertIn(" No step of the refactor-net and safety-net templates runs `e2e` beyond", got)
        three = line(e2e_steps={"a": False, "b": False, "c": False})
        self.assertIn(" No step of the a, b and c templates runs `e2e`", three)
        self.assertNotIn("No step", line(e2e_steps={"feature": True}))

    def test_the_procedure(self):
        got = line(e2e_steps={runner.THIS_PROCEDURE: False})
        self.assertIn(" No step of this procedure runs `e2e` beyond a reproduction's files", got)
        self.assertIn(" The `e2e` step of this procedure runs the whole e2e suite.",
                      line(e2e_steps={runner.THIS_PROCEDURE: True}))

    def test_e2e_evidence_off(self):
        got = line(e2e_on=False, e2e_steps={"feature": False})
        self.assertIn(" `e2e` runs here only as a template's `e2e` step, and no evidence run uses it "
                      "(features.e2e-evidence off)", got)
        self.assertIn(" No step of the feature template runs `e2e` (its test,", got)
        self.assertNotIn("as a gate", got)

    def test_not_runnable_or_not_known(self):
        raw = {"format": 1, "commands": {"test": {"cmd": "pytest"}}}
        self.assertEqual(line(e2e_steps={"feature": False}, raw=raw), line(raw=raw))
        self.assertNotIn("No step", line())

    def test_the_browser_line(self):
        exc = dict(RAW, sandbox_exceptions={"allow_local_binding": True, "browser": "playwright-chromium@1.59.1"})
        b = runner.evidence_facts_at(exc, [], lambda p: None, True, e2e_steps={"feature": False})["browser"]["line"]
        self.assertIn("a check written as an e2e test inside apps/visa-home/e2e/**/*.spec.ts runs there only when a "
                      "step runs `e2e` (`evidence.line` says which)", b)


class Texts(unittest.TestCase):
    def test_qa_says_e2e_ran_only_with_the_step(self):
        for rel in ("qa.md", "v2/qa.md"):
            with self.subTest(rel=rel):
                text = task(rel)
                self.assertNotIn("build and E2E already ran", text)
                self.assertIn("E2E only where the procedure has an `e2e` step", text)

    def test_analyze_sends_such_a_result_to_a_person_or_ci(self):
        for rel in ("analyze.md", "v2/analyze.md"):
            with self.subTest(rel=rel):
                self.assertIn("never ask for that run's raw output here", task(rel))

    def test_plan_gate_section(self):
        sec = instructions.evidence_section()
        self.assertIn("never one a step proves here", sec)
        self.assertNotIn("is an e2e test the engine runs (inside `e2e.collects`)", sec)
        self.assertIn("only in a reproduction or a template's `e2e` step", instructions.BROWSER_PLAN_PARAGRAPH)

    def test_done_gate_manual_not_env_problem(self):
        text = task("leader-stage3/done-gate.md")
        self.assertIn("a run no step makes here", text)
        self.assertIn("not `env-problem`", text)
        self.assertIn("A run that ran here and failed is never `manual`", text)


class BriefFact(unittest.TestCase):
    """A role step after the plan gate of a procedure without an `e2e` step gets E2E_HERE_FACT; with the step, before
    the plan gate, a non-runnable `e2e`, or the evidence facts off: not."""

    STEPS = [{"id": "analyze", "role": "requirements-engineer", "outputs": ["docs/specs/7/analysis.md"]},
             {"id": "plan", "check": "plan-gate"},
             {"id": "implement", "role": "developer", "outputs": []},
             {"id": "test", "run": "test"},
             {"id": "qa", "role": "qa", "outputs": ["docs/specs/7/manual-test-checklist.md"]}]

    def env(self, steps=None, e2e=True, **features_):
        import types
        from gxengine import procedure as procmod, repoconfig
        proc = procmod.Procedure({"format": 1, "issue": 7, "revision": 1,
                                  "origin": {"template": "feature", "version": "1", "start": "1"},
                                  "steps": steps or self.STEPS})
        cmds = {"test": {"cmd": "pytest"}, **({"e2e": E2E} if e2e else {})}
        cfg = repoconfig.RepoConfig({"format": 1, "features": features_, "commands": cmds})
        return types.SimpleNamespace(stage=3, proc=proc, config=cfg, commands=cfg.command_names(),
                                     units=types.SimpleNamespace(runner=runner))

    def facts(self, env, step):
        from unittest import mock
        ev = lambda env_, e2e_steps=None: runner.evidence_facts_at(env_.config, [], lambda p: None, False,
                                                                    e2e_steps=e2e_steps)
        with mock.patch.object(driver, "_evidence_of", side_effect=ev), \
                mock.patch.object(driver, "_plan_note", return_value=""):
            return driver._evidence_facts(env, env.proc.step(step))

    def test_after_the_plan_gate(self):
        env = self.env()
        want = runner.e2e_steps_line({runner.THIS_PROCEDURE: False}).strip()
        self.assertTrue(want.startswith("No step of this procedure runs `e2e` (its test,"), want)
        for step in ("implement", "qa"):
            with self.subTest(step=step):
                self.assertEqual(self.facts(env, step), {driver.E2E_HERE_FACT: want})
        self.assertEqual(self.facts(env, "analyze"), {})

    def test_none(self):
        with_step = self.STEPS[:4] + [{"id": "e2e", "run": "e2e"}] + self.STEPS[4:]
        self.assertEqual(self.facts(self.env(steps=with_step), "qa"), {})
        self.assertEqual(self.facts(self.env(e2e=False), "qa"), {})
        self.assertEqual(self.facts(self.env(**{"evidence-facts": False}), "qa"), {})


class Driver(S.Stage3):
    """The plan gate's evidence line names the offered template without an `e2e` step (the world's copies have none)."""

    cfg = S.config(commands={"ac-format": {"plugin": "ac-format"}, "test": {"cmd": "true"},
                             "repro-red": {"plugin": "repro-red"}, "e2e": {"cmd": "true", "collects": ["e2e/**"]}})

    def test_plan_gate_and_briefs(self):
        ld = self.leader({"plan-gate": [S.plan_ok("feature")]})
        self.run3(ld, mode="unattended")
        req = [c["request"] for c in ld.calls if c["situation"] == "plan-gate"][0]
        self.assertIn(" No step of the feature template runs `e2e` (its test,", req.evidence["line"])
        self.assertIn(driver.E2E_HERE_FACT, self.brief("implement", 1)["facts"])
        self.assertNotIn(driver.E2E_HERE_FACT, self.brief("analyze", 1)["facts"])


if __name__ == "__main__":
    unittest.main()
