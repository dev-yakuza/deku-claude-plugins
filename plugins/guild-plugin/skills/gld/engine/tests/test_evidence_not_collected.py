"""1.2.0 DC6 (K6 3rd, jli #230): an evidence run the repository `test` command collected no test of — the driver path.
No paid call, no real gh.

jli #230: the developer reproduced a header overflow with Playwright (`apps/visa-home/e2e/…spec.ts`); repro-red ran that
file with the `test` command's runner (vitest), whose config excludes `e2e/**` — "No test files found", exit 0 →
repro-not-red twice → the leader handed it to a human as env-problem. Now (runner side: test_runner_stage3
TargetedNotCollected) the run is check-failed `evidence-not-collected`, and here:

  no retry   the step goes to the leader at once (on-fail-exceeded, on_fail_count 1) — the authoring step's same
             instruction would write the same file and collect nothing again; never the not-reproduced stop
  leader     its failure summary says what happened and the ways on (rewrite where `test` collects → rerun the
             authoring step, or a human sets the evidence command); the stop note says so too
  brief      the step that writes an evidence run's files gets the command they run with (facts), no other step
  rerun      a leader's rerun of reproduce runs again; a second not-collected run stops again at once (leader-limits:
             the limit-reached call, the same paragraph)
"""

import types
import unittest

from gxengine import codes, driver, procedure as procmod, repoconfig, runner
from tests import c_world as W
from tests import s3_world as S
from tests import test_e4_bug_guard as E4

SR = codes.StopReason
LA = W.leader_answer
NOT_COLLECTED = codes.CheckFailedReason.EVIDENCE_NOT_COLLECTED.value
REPRO = "tests/test_header_large_font.py"
RUN_LOG = ("--- last lines of run-head.log ---\n RUN  v4.1.12 /tree/apps/visa-home\n\n"
           "No test files found, exiting with code 0\n\nexclude:  **/node_modules/**, e2e/**\n\n"
           f"[gld engine] repro-red: {NOT_COLLECTED}\n")


def dict_env(env, **over):
    return types.SimpleNamespace(**dict(vars(env), **over))


class Stop(S.Stage3):
    cfg = S.config()

    def setUp(self):
        super().setUp()
        self.w.set_gh(E4.gh())

    def session_(self):
        return self.sess(
            analyze=[{"write": {f"{S.SPECS}/analysis.md": S.analysis(type="bug")}, "structured": S.result()}],
            reproduce=[{"write": {REPRO: "def test_x():\n    assert False\n"}, "commit": "test: reproduce",
                        "structured": S.result()}])

    def runner_(self):
        ev = {"kind": "repro-red", "globs": ["tests/test_*.py"],
              "scope": {"ok": True, "step": "reproduce", "attempts": [1], "outside": []},
              "overlay": {"base_sha": "0" * 40, "head_sha": "0" * 40,
                          "files": [{"path": REPRO, "blob": "1" * 40, "base_blob": None}], "existed": []},
              "end_tree": None,
              "targeted": {"command": f"pytest {REPRO}", "files": [REPRO], "source": "auto:pytest",
                           "no_tests_exit": [5]}}
        head = {"exit_code": 5, "timed_out": False, "log_file": "run-head.log"}
        return S.FakeRunner(runs={"repro-red": [{"evidence": ev, "head": head, "head_rerun": None,
                                                 "logs": {"run.log": RUN_LOG}}]})

    def results_(self):
        return S.FakeResults(judge={"repro-red": [lambda: W.check_failed(NOT_COLLECTED)]})

    def go(self, ld, mode="unattended"):
        return self.run3(ld, mode=mode, session=self.session_(), runner=self.runner_(), results=self.results_())

    def reproduce_calls(self):
        return len([c for c in self.session.calls if c["step"] == "reproduce"])

    def test_no_on_fail_retry_the_leader_gets_the_ways_on(self):
        ld = self.leader({"plan-gate": [S.plan_ok("bug")],
                          "on-fail-exceeded": [LA("escalate", reason="needs-human-decision", note="files_cmd?")]})
        rc = self.go(ld)
        self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        self.assertEqual(self.reproduce_calls(), 1, "no return to reproduce: the same file collects nothing again")
        self.assertEqual(self.sstep("repro-red")["on_fail_count"], 1)
        calls = [c for c in ld.calls if c["situation"] == SR.ON_FAIL_EXCEEDED.value]
        self.assertEqual(len(calls), 1)
        text = calls[0]["request"].failure_summary
        self.assertIn(f"- outcome: check-failed / {NOT_COLLECTED}", text)
        self.assertIn("No test files found, exiting with code 0", text)            # the run.log tail
        self.assertIn("did not collect this file (an exclude setting of its runner, or a file of another runner)",
                      text)
        self.assertIn("`rerun` `reproduce`", text)
        self.assertIn("commands.test.files_cmd", text)
        self.assertNotIn(driver.NOT_REPRODUCED_LEADER, text)
        stop = self.state()["stop"]
        self.assertNotEqual(stop["reason"], SR.NOT_REPRODUCED.value)

    def test_the_stop_note_names_the_ways_on(self):
        ld = self.leader({"plan-gate": [S.plan_ok("bug")],
                          "on-fail-exceeded": [LA("escalate", reason="needs-human-decision", note="files_cmd?")]})
        self.go(ld, mode="attended")
        stops = [l for l in self.log("stop") if l.get("code") == SR.ON_FAIL_EXCEEDED.value]
        self.assertTrue(stops, self.log("stop"))
        note = stops[0]["note"]
        self.assertIn(f"check-failed {NOT_COLLECTED}", note)
        self.assertIn("not sent back to `reproduce`", note)
        self.assertIn("commands.test.files_cmd", note)

    def test_a_leader_rerun_runs_again_and_stops_again_at_once(self):
        ld = self.leader({"plan-gate": [S.plan_ok("bug")],
                          "on-fail-exceeded": [LA("rerun", step="reproduce", reason="upstream-gap",
                                                  note="write it as a pytest test under tests/"),
                                               LA("escalate", reason="repeated-failure", note="same again")]})
        rc = self.go(ld)
        self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        self.assertEqual(self.reproduce_calls(), 2)
        # leader-limits (on by default since K1): the second stop of the step after the leader's rerun is its
        # limit-reached call — with the same failure summary
        self.assertEqual([c["situation"] for c in ld.calls],
                         ["plan-gate", SR.ON_FAIL_EXCEEDED.value, SR.LIMIT_REACHED.value])
        self.assertIn("`rerun` `reproduce`", ld.calls[-1]["request"].failure_summary)
        self.assertEqual(self.sstep("repro-red")["on_fail_count"], 2)


ENV_FAILED = codes.CheckFailedReason.EVIDENCE_ENV_FAILED.value
ENV_RUN_LOG = ("--- last lines of run-head.log ---\n[WebServer] Error: Failed to serve: Error: listen EPERM: operation not "
               "permitted 0.0.0.0:3000\n\nError: Process from config.webServer was not able to start. Exit code: 1\n\n"
               f"[gld engine] repro-red: {ENV_FAILED}\n")


class EnvFailedStop(Stop):
    """1.3.0 F11 (E1): a targeted evidence run whose environment did not start (jli #230 rc.2's webServer, listen EPERM)
    goes to the leader at once too, with its own paragraph — before F11 its exit 1 twice passed repro-red."""

    test_a_leader_rerun_runs_again_and_stops_again_at_once = None

    def runner_(self):
        fr = super().runner_()
        run = fr.runs["repro-red"][0]
        run["head"] = {"exit_code": 1, "timed_out": False, "log_file": "run-head.log"}
        run["logs"] = {"run.log": ENV_RUN_LOG}
        return fr

    def results_(self):
        return S.FakeResults(judge={"repro-red": [lambda: W.check_failed(ENV_FAILED)]})

    def test_no_on_fail_retry_the_leader_gets_the_ways_on(self):
        ld = self.leader({"plan-gate": [S.plan_ok("bug")],
                          "on-fail-exceeded": [LA("escalate", reason="env-problem", note="allow_local_binding?")]})
        rc = self.go(ld)
        self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        self.assertEqual(self.reproduce_calls(), 1, "no return to reproduce: the same run fails the same way here")
        self.assertEqual(self.sstep("repro-red")["on_fail_count"], 1)
        calls = [c for c in ld.calls if c["situation"] == SR.ON_FAIL_EXCEEDED.value]
        self.assertEqual(len(calls), 1)
        text = calls[0]["request"].failure_summary
        self.assertIn(f"- outcome: check-failed / {ENV_FAILED}", text)
        self.assertIn("listen EPERM: operation not permitted 0.0.0.0:3000", text)          # the run.log tail
        self.assertIn("Evidence environment failed — the run's environment did not start", text)
        self.assertIn("The engine did not send it back to `reproduce`", text)
        self.assertIn("`sandbox_exceptions.allow_local_binding`", text)
        self.assertNotIn(driver.EVIDENCE_NOT_COLLECTED_LEADER.format(author="reproduce"), text)
        self.assertNotIn(driver.NOT_REPRODUCED_LEADER, text)

    def test_the_stop_note_names_the_ways_on(self):
        ld = self.leader({"plan-gate": [S.plan_ok("bug")],
                          "on-fail-exceeded": [LA("escalate", reason="env-problem", note="allow_local_binding?")]})
        self.go(ld, mode="attended")
        stops = [l for l in self.log("stop") if l.get("code") == SR.ON_FAIL_EXCEEDED.value]
        self.assertTrue(stops, self.log("stop"))
        note = stops[0]["note"]
        self.assertIn(f"check-failed {ENV_FAILED}", note)
        self.assertIn("not sent back to `reproduce`", note)
        self.assertIn("sandbox_exceptions.allow_local_binding", note)


class Brief(S.Stage3):
    """The authoring step of an evidence run gets the command its files run with, as a fact."""

    cfg = S.config()

    def setUp(self):
        super().setUp()
        self.w.set_gh(E4.gh())

    def test_reproduce_gets_the_evidence_command(self):
        ld = self.leader({"plan-gate": [S.plan_ok("bug")]})
        self.run3(ld, mode="unattended", session=Stop.session_(self))
        b = self.brief("reproduce", 1)
        fact = b["facts"]["evidence run `repro-red`"]
        self.assertIn("the repository `test` command (`true`)", fact)
        self.assertIn(NOT_COLLECTED, fact)
        self.assertIn("### Facts the engine collected", b["instruction"])
        self.assertEqual(self.brief("fix", 1)["facts"], {})

    def test_the_fact_per_evidence_run(self):
        steps = [{"id": "reproduce", "role": "developer", "outputs": ["tests/test_*.py"]},
                 {"id": "repro-red", "run": "repro-red"},
                 {"id": "safety-net", "role": "developer", "outputs": ["tests/net_*.py"]},
                 {"id": "safety-net-proof", "run": "safety-net-proof"},
                 {"id": "fix", "role": "developer", "outputs": []}]
        proc = procmod.Procedure({"format": 1, "issue": 7, "revision": 1,
                                  "origin": {"template": "bug", "version": "1", "start": "1"}, "steps": steps})
        for test, how in (({"cmd": "pnpm exec turbo run test"}, "(`pnpm exec turbo run test`). A file"),
                          ({"cmd": "pytest", "files_cmd": "pytest -q {files}"},
                           "(`pytest`), single files through its `files_cmd` (`pytest -q {files}`). A file")):
            cfg = repoconfig.RepoConfig({"format": 1, "features": {"evidence-facts": False}, "commands": {     # E1: own test
                "test": test, "repro-red": {"plugin": "repro-red"}, "safety-net-proof": {"plugin": "safety-net-proof"}}})
            env = types.SimpleNamespace(stage=3, proc=proc, config=cfg, commands=cfg.command_names(),
                                        units=types.SimpleNamespace(runner=runner))
            with self.subTest(test=test):
                f = driver._evidence_facts(env, proc.step("reproduce"))
                self.assertEqual(list(f), ["evidence run `repro-red`"])
                self.assertIn(f"runs your files with the repository `test` command {how}", f["evidence run `repro-red`"])
                g = driver._evidence_facts(env, proc.step("safety-net"))
                self.assertEqual(list(g), ["evidence run `safety-net-proof`"])
                self.assertIn(how, g["evidence run `safety-net-proof`"])
                self.assertEqual(driver._evidence_facts(env, proc.step("fix")), {})
                self.assertEqual(driver._evidence_facts(dict_env(env, stage=2), proc.step("reproduce")), {})


if __name__ == "__main__":
    unittest.main()
