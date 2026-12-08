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


class JudgeTargeted(unittest.TestCase):
    """1.3.0 E2 commit 1: runner.judge_targeted — the evidence verdict from exit, time-out and log alone (the same
    table _evidence_run and _repro_check use). The Playwright outputs are E1's measured fixtures."""

    SPEC = {"command": "pnpm exec playwright test e2e/red.spec.ts", "files": ["e2e/red.spec.ts"],
            "source": "config", "no_tests_exit": []}

    def setUp(self):
        import os
        import tempfile
        self.dir = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.dir, True)
        self.fixtures = os.path.join(os.path.dirname(__file__), "fixtures", "evidence")

    def run_of(self, exit_code, fixture=None, text=None, timed_out=False):
        import os
        path = os.path.join(self.dir, f"log-{len(os.listdir(self.dir))}.txt")
        if fixture:
            with open(os.path.join(self.fixtures, fixture), "rb") as f:
                text = f.read().decode("utf-8")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text or "")
        return runner.RunResult(None if timed_out else exit_code, timed_out, path, 1.0)

    def judge(self, runs, expect, spec=...):
        return runner.judge_targeted(runs, self.SPEC if spec is ... else spec, self.SPEC["files"], expect)

    def test_red_twice_naming_the_file_is_red(self):
        red = self.run_of(1, "pw-m2-red.txt")
        j = self.judge([("test", red), ("test", self.run_of(1, "pw-m2-red.txt"))], runner.EXPECT_RED)
        self.assertEqual((j["red"], j["quiet"], j["detail"]), (True, [], None))

    def test_red_that_names_no_file_is_not_red(self):
        j = self.judge([("test", self.run_of(1, "pw-m2-red.txt")), ("test", self.run_of(1, text="boom\n"))],
                       runner.EXPECT_RED)
        self.assertEqual((j["red"], j["quiet"], j["detail"]), (True, ["second"], "repro-not-red"))

    def test_environment_and_collection_lines_decide_before_the_colour(self):
        for fixture, detail in (("pw-m2-webserver-eperm-srt.txt", "evidence-env-failed"),
                                ("pw-m1-chromium-bootstrap.txt", "evidence-env-failed"),
                                ("pw-m2-no-tests.txt", "evidence-not-collected")):
            for expect in (runner.EXPECT_RED, runner.EXPECT_GREEN):
                with self.subTest(fixture=fixture, expect=expect):
                    j = self.judge([("test", self.run_of(1, fixture))], expect)
                    self.assertFalse(j["red"])
                    self.assertEqual(j["detail"], detail)

    def test_green_is_green_and_not_green_is_repro_not_green(self):
        self.assertIsNone(self.judge([("test", self.run_of(0, "pw-m2-green.txt"))], runner.EXPECT_GREEN)["detail"])
        self.assertEqual(self.judge([("test", self.run_of(1, "pw-m2-red.txt"))], runner.EXPECT_GREEN)["detail"],
                         "repro-not-green")
        self.assertEqual(self.judge([("test", self.run_of(None, timed_out=True))], runner.EXPECT_GREEN)["detail"],
                         "repro-not-green")
        self.assertEqual(self.judge([("test", self.run_of(0, "pw-m2-green.txt"))], runner.EXPECT_RED)["detail"],
                         "repro-not-red")

    def test_timeout_and_red_setup(self):
        j = self.judge([("test", self.run_of(None, timed_out=True))], runner.EXPECT_RED)
        self.assertEqual((j["timed_out"], j["detail"]), (True, "run-timeout"))
        j = self.judge([("setup", self.run_of(1, text="install failed\n"))], runner.EXPECT_RED)
        self.assertEqual((j["setup_red"], j["detail"]), (True, "repro-not-red"))

    def test_whole_command_has_no_collection_or_environment_lines(self):
        j = self.judge([("test", self.run_of(1, "pw-m2-webserver-eperm-srt.txt"))], None, spec=None)
        self.assertEqual((j["red"], j["env_failed"], j["detail"]), (True, [], None))
