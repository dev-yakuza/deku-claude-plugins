"""1.0.4 (audit B4): the driver hands the `test` step the single-file command of the last passed repro-red run
(runner.run_step `repro_check`) — the same files, the same command, after the fix. No LLM, no run."""

import types
import unittest
from unittest import mock

from gxengine import driver, procedure, repoconfig, runner

ISSUE = 7
SPEC = {"command": "flutter test test/a_test.dart", "files": ["test/a_test.dart"], "source": "auto:flutter",
        "no_tests_exit": [79]}
CONFIG = {"format": 1, "commands": {"test": {"cmd": "flutter test"}, "repro-red": {"plugin": "repro-red"},
                                    "lint": {"cmd": "true"}},
          "path_rules": [{"kind": "test-code", "globs": ["test/**/*_test.dart"]}]}
STEPS = [
    {"id": "reproduce", "role": "developer", "outputs": ["test/**/*_test.dart"]},
    {"id": "repro-red", "run": "repro-red", "on_fail": {"back_to": "reproduce", "max": 2}},
    {"id": "fix", "role": "developer", "outputs": []},
    {"id": "lint", "run": "lint"},
    {"id": "test", "run": "test", "on_fail": {"back_to": "fix", "max": 2}},
]


def facts(status="done", targeted=SPEC):
    ev = {"kind": "repro-red"}
    if targeted is not ...:
        ev["targeted"] = targeted
    return {"outcome": {"status": status, "code": None, "detail": None, "stop": None} if status else None,
            "run": {"name": "repro-red", "exit_code": 0, "evidence": ev}}


class ReproCheckArgument(unittest.TestCase):
    def env(self, latest=1):
        proc = procedure.Procedure({"format": 1, "issue": ISSUE, "revision": 1,
                                    "origin": {"template": "bug", "version": "1", "start": "1"}, "steps": STEPS})
        return types.SimpleNamespace(
            proc=proc, config=repoconfig.RepoConfig(CONFIG), stage=3, paths=object(),
            state={"steps": [{"id": s["id"], "latest_attempt": latest if s["id"] == "repro-red" else None}
                             for s in STEPS]},
            units=types.SimpleNamespace(runner=runner))

    def kw(self, env, step_id, read):
        with mock.patch.object(driver.store, "read_facts", side_effect=read):
            return driver._run_kw(env, env.proc.step(step_id), env.config.command(env.proc.step(step_id).name))

    def test_the_test_step_gets_the_targeted_spec_of_the_passed_repro_red(self):
        env = self.env()
        self.assertEqual(self.kw(env, "test", lambda *a: facts())["repro_check"], SPEC)

    def test_no_check_without_a_targeted_run_or_a_passed_repro_red_or_for_another_command(self):
        for name, read in (("whole command ran", lambda *a: facts(targeted=None)),
                           ("older engine facts", lambda *a: facts(targeted=...)),
                           ("not passed", lambda *a: facts(status="failed")),
                           ("no outcome", lambda *a: facts(status=None)),
                           ("no facts", mock.Mock(side_effect=FileNotFoundError))):
            with self.subTest(name):
                self.assertNotIn("repro_check", self.kw(self.env(), "test", read))
        self.assertNotIn("repro_check", self.kw(self.env(), "lint", lambda *a: facts()))
        self.assertNotIn("repro_check", self.kw(self.env(latest=None), "test", lambda *a: facts()))


if __name__ == "__main__":
    unittest.main()
