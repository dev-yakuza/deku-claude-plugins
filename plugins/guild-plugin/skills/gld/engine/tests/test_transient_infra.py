"""1.5.7 E P8 (ops/v157-q-report.md P8, features.transient-infra-stop): an outside failure that may pass — GitHub still
failing after the engine's retries (word_app #1918: a 503 at the start, longer than RETRY_WAITS_S), srt that did not
start the command SRT_START_TRIES times on a loaded machine (word_app #2515), a git remote that did not answer — is no
engine error: the catch-alls stop the Issue infra-stop / op-failed (driver), the epic infra-stop, and halt a sprint or a
flow infra-stop (no defect incident). The switch off (a repository's `false`) brings engine-error back; any other
exception stays engine-error."""

import io
import json
import os
import tempfile
import unittest
from unittest import mock

from gxengine import basecheck, codes, driver, epic, features, github, gitops, incidents, runner
from tests import c_world as W
from tests import test_epic as TE
from tests import test_flow as TF
from tests import test_sprint as TS

GH_503 = ("gh: No server is currently available to service your request. Sorry about that. Please try resubmitting "
          "your request and contact us if the problem persists. (HTTP 503)")
SRT_LINE = "Error: Shell 'bash' not found in PATH"


def gh_error(stderr, rc=1):
    return github.GhError(f"gh api repos/acme/app/issues/7: rc={rc}: {stderr}", ("api",), rc, stderr)


def srt_not_started():
    return runner.SrtNotStarted(f"srt ended before it started the command, {runner.SRT_START_TRIES} times ({SRT_LINE}) "
                                "— a loaded machine (srt looks its shell up under a 1 s limit); the logs are beside "
                                "run.log")


def events(log, name):
    return [x for x in log if x["event"] == name]


class Kinds(unittest.TestCase):
    """codes.outside_transient: what each exception carries."""

    def test_github(self):
        K = codes.outside_transient
        self.assertEqual(K(gh_error(GH_503)), "github")
        self.assertEqual(K(github.GhError("gh: timed out", (), None, "timeout")), "github", "gh killed after TIMEOUT_S")
        self.assertEqual(K(gh_error("error connecting to api.github.com\ncheck your internet connection")), "github")
        for never in ("HTTP 404: Not Found", "HTTP 403: API rate limit exceeded", "gh auth login",
                      "GraphQL: Could not resolve to a Repository with the name 'acme/app'. (repository)"):
            with self.subTest(never=never):
                self.assertIsNone(K(gh_error(never)), "a refusal is no hiccup — engine-error as before")

    def test_srt(self):
        self.assertEqual(codes.outside_transient(srt_not_started()), "srt")
        self.assertTrue(issubclass(runner.SrtNotStarted, runner.RunnerError), "every RunnerError catch still takes it")
        self.assertIsNone(codes.outside_transient(runner.RunnerError("unknown command lint")))

    def test_git_remote(self):
        def err(args, stderr, rc=128):
            return gitops.GitError(f"git {' '.join(args)}: rc={rc}: {stderr}", args, rc, stderr)
        K = codes.outside_transient
        self.assertEqual(K(err(("fetch", "--quiet", "https://github.com/acme/app.git"),
                               "fatal: unable to access 'https://github.com/acme/app.git/': Could not resolve host: "
                               "github.com")), "git-remote")
        self.assertEqual(K(err(("push",), "error: RPC failed; HTTP 502 curl 22 The requested URL returned error: 502\n"
                                          "fatal: the remote end hung up unexpectedly")), "git-remote")
        self.assertEqual(K(gitops.GitError("git fetch: timed out after 120s",
                                           ["git", *gitops.SAFE_CONFIG, "fetch", "--quiet"], None, "timeout")),
                         "git-remote", "git killed after its time limit on a network command")
        for args, stderr in ((("fetch",), "remote: Repository not found.\nfatal: repository not found"),
                             (("push",), "remote: Permission to acme/app.git denied to bot.\nfatal: unable to access: "
                                         "The requested URL returned error: 403"),
                             (("push",), "push refused: [remote rejected] (protected branch hook declined)"),
                             (("commit", "-m", "x"), "fatal: Connection reset by peer"),
                             (("rev-parse", "HEAD"), "timeout")):
            with self.subTest(args=args, stderr=stderr):
                self.assertIsNone(K(err(args, stderr)))
        self.assertIsNone(K(gitops.UnsafePath("a link in the way")))

    def test_anything_else(self):
        for e in (ValueError("x"), OSError(28, "No space left on device"), RuntimeError("boom"), None):
            self.assertIsNone(codes.outside_transient(e))

        class Liar(Exception):
            outside_transient = "made-up"
        self.assertIsNone(codes.outside_transient(Liar()), "only a TransientKind value counts")

    def test_the_switch(self):
        spec = features.KNOWN[codes.TRANSIENT_SWITCH]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (True, True, None))
        self.assertTrue(features.enabled(None, codes.TRANSIENT_SWITCH))
        self.assertFalse(features.enabled({"features": {codes.TRANSIENT_SWITCH: False}}, codes.TRANSIENT_SWITCH))
        self.assertEqual(set(codes.TRANSIENT_WHAT), set(codes.TransientKind.values()))
        self.assertIn("srt-not-started", basecheck.PROBLEMS)


class IssueRun(unittest.TestCase):
    """The driver's catch-all (run_issue → _engine_error)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def world(self, cfg=None, body=None):
        w = W.World(self._tmp.name, cfg=cfg)
        if body is not None:
            rules = W.gh_rules()
            rules["rules"][1]["json"]["body"] = body
            w.set_gh(rules)
        return w

    def boom(self, exc, step="test"):
        class Boom(W.FakeResults):
            def judge_run(self, s, facts, run_outcome=None):
                if s.id == step and not getattr(self, "fired", False):
                    self.fired = True
                    raise exc
                return super().judge_run(s, facts, run_outcome)
        return Boom()

    def test_stage4_detail(self):
        """Stage 4 (H8): the infra stop names its detail, op-failed — as every GitHub infra stop."""
        w = self.world()
        rules = W.gh_rules()
        rules["rules"][1]["json"]["body"] = "Depends on #7."
        rules["rules"].insert(0, {"args": ["api", "repos/acme/app/issues/7"], "exit_code": 1, "stderr": GH_503})
        w.set_gh(rules)
        self.assertEqual(w.run(W.units(w), stage=4, mode="unattended"), driver.EXIT_NEEDS_HUMAN, w.out.getvalue())
        self.assertEqual((w.state()["stop"]["reason"], w.state()["stop"]["detail"]), ("infra-stop", "op-failed"))

    def test_1918_a_github_outage_at_the_start_is_infra_stop(self):
        """#1918: the start's issue.md reads a referenced Issue; GitHub answers 503 past the retries → infra-stop (the
        state exists: the start made it), step states untouched, the log's error line code `infra`, the incident
        infra-stop @ start (stage 1); the person's rerun once GitHub answers goes on to the PR."""
        w = self.world(body="Please show the quiz type. Depends on #7.")
        rules = W.gh_rules()
        rules["rules"][1]["json"]["body"] = "Please show the quiz type. Depends on #7."
        good = json.loads(json.dumps(rules))
        rules["rules"].insert(0, {"args": ["api", "repos/acme/app/issues/7"], "exit_code": 1, "stderr": GH_503})
        w.set_gh(rules)
        rc = w.run(W.units(w))
        self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN, w.out.getvalue())
        st = w.state()
        self.assertEqual((st["stop"]["reason"], st["stop"]["step"]), ("infra-stop", None))
        self.assertTrue(st["stop"]["note"].startswith("GitHub did not answer (still failing after the engine's retries) "
                                                      "— GhError: "), st["stop"]["note"])
        log = w.log()
        err = events(log, "error")
        self.assertEqual((err[-1]["code"], err[-1]["data"]["transient"]), ("infra", "github"))
        self.assertIn("Traceback", err[-1]["data"]["traceback"])
        stop = events(log, "stop")[-1]
        self.assertEqual((stop["code"], stop["data"]["transient"], stop["data"]["gh"]["attempts"]),
                         ("infra-stop", "github", 1), "github.failure_data as every GitHub infra stop")
        self.assertNotIn("engine error:", w.out.getvalue())
        self.assertIn("infra-stop: GitHub did not answer", w.out.getvalue())
        rows = incidents.summaries(os.path.realpath(w.engine_home), [])
        self.assertEqual([r["signature"] for r in rows], ["infra-stop @ start"], "stage 1: no detail (H8 is stage 4)")
        good["rules"].insert(0, {"args": ["api", "repos/acme/app/issues/7"],
                                 "json": {"number": 7, "state": "closed", "state_reason": "completed", "labels": [],
                                          "title": "dep"}})
        w.set_gh(good)
        self.assertEqual(w.run(W.units(w), answer={"answer": "rerun"}), driver.EXIT_OK, w.out.getvalue())

    def test_2515_srt_not_started_in_a_run_step_is_infra_stop(self):
        w = self.world()
        res = self.boom(srt_not_started())
        self.assertEqual(w.run(W.units(w, results=res)), driver.EXIT_NEEDS_HUMAN)
        st = w.state()
        self.assertEqual((st["stop"]["reason"], st["stop"]["step"]), ("infra-stop", "test"))
        self.assertEqual({s["id"]: s["status"] for s in st["steps"]}["test"], "running", "untouched, as engine-error")
        self.assertTrue(st["stop"]["note"].startswith("the sandbox (srt) did not start the command — a loaded machine "
                                                      "— SrtNotStarted: srt ended before it started the command"))
        self.assertEqual(events(w.log(), "error")[-1]["data"]["transient"], "srt")
        self.assertEqual(w.run(W.units(w, results=res), answer={"answer": "rerun"}), driver.EXIT_OK, w.out.getvalue())

    def test_a_git_remote_that_did_not_answer_is_infra_stop(self):
        w = self.world()
        e = gitops.GitError("push failed: rc=128", ("push",), 128,
                            "fatal: unable to access 'https://github.com/acme/app.git/': Could not resolve host")
        self.assertEqual(w.run(W.units(w, results=self.boom(e))), driver.EXIT_NEEDS_HUMAN)
        self.assertEqual(w.state()["stop"]["reason"], "infra-stop")
        self.assertTrue(w.state()["stop"]["note"].startswith("the git remote did not answer — GitError: push failed"))

    def test_anything_else_and_the_switch_off_stay_engine_error(self):
        w = self.world()
        self.assertEqual(w.run(W.units(w, results=self.boom(OSError(28, "No space left on device")))),
                         driver.EXIT_NEEDS_HUMAN)
        self.assertEqual(w.state()["stop"]["reason"], "engine-error", "no outside transient failure")
        self.assertEqual(events(w.log(), "error")[-1]["code"], "engine-error")
        self.assertIn("engine error: OSError", w.out.getvalue())
        self._tmp.cleanup()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        w = self.world(cfg=W.config({"features": {codes.TRANSIENT_SWITCH: False}}))
        self.assertEqual(w.run(W.units(w, results=self.boom(srt_not_started()))), driver.EXIT_NEEDS_HUMAN)
        self.assertEqual(w.state()["stop"]["reason"], "engine-error", "the repository turned the switch off")
        rows = incidents.summaries(os.path.realpath(w.engine_home), [])
        self.assertRegex(rows[0]["signature"], r"^engine-error @ ")


class Supervisors(unittest.TestCase):
    """memberrun.Supervisor.uncaught — the sprint's and the flow's catch-all — and basecheck's `srt-not-started` problem."""

    def test_the_flow_halts_infra_stop_without_an_incident(self):
        case = TF.Case("run")
        case.setUp()
        self.addCleanup(case.doCleanups)

        def facts(gh, home, repo, *, own, answered, now):
            raise gh_error(GH_503)
        case.run_flow(case.units(facts=facts))
        s = case.s
        self.assertEqual((s["state"], s["halt"]), ("halted", "infra-stop"), case.out.getvalue())
        halt = case.log("halt")[-1]
        self.assertTrue(halt["note"].startswith("GitHub did not answer (still failing after the engine's retries) — "
                                                "GhError: "), halt["note"])
        self.assertEqual(incidents.summaries(case.home, []), [], "an outage is no engine defect")
        self.assertNotIn("engine incident recorded", case.out.getvalue())

    def test_the_flow_with_the_switch_off_or_another_exception_halts_engine_error(self):
        for cfg, exc in ((dict(TF.ON, features={"flow": True, codes.TRANSIENT_SWITCH: False}), gh_error(GH_503)),
                         (TF.ON, RuntimeError("boom"))):
            with self.subTest(exc=exc):
                case = TF.Case("run")
                case.setUp()
                self.addCleanup(case.doCleanups)
                case.git.config = ("100644", "x", json.dumps(dict(cfg, commands={"test": {"cmd": "true"}})).encode())

                def facts(gh, home, repo, *, own, answered, now, exc=exc):
                    raise exc
                case.run_flow(case.units(facts=facts))
                self.assertEqual((case.s["state"], case.s["halt"]), ("halted", "engine-error"))
                self.assertEqual(len(incidents.summaries(case.home, [])), 1, "a defect incident as before")

    def test_the_flow_base_check_srt_not_started_halts_infra_stop(self):
        case = TF.Case("run")
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.base = basecheck.BaseCheckResult(False, problem="srt-not-started", record="/x/r.json")
        case.run_flow()
        self.assertEqual((case.s["state"], case.s["halt"]), ("halted", "infra-stop"))
        self.assertEqual(case.log("halt")[-1]["note"],
                         "base check: the sandbox (srt) did not start the command — a loaded machine")
        self.assertEqual(case.started(), [])

    def test_the_sprint_halts_infra_stop(self):
        case = TS.Case("run_sprint")
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.script[101] = [lambda on_tick: (_ for _ in ()).throw(srt_not_started())]
        case.run_sprint()
        case.halted("infra-stop")
        self.assertTrue(case.log("halt")[-1]["note"].startswith("the sandbox (srt) did not start the command"))
        self.assertEqual(incidents.summaries(case.home, []), [])

    def test_the_sprint_base_check_infra_halts_infra_stop(self):
        case = TS.Case("run_sprint")
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.base = basecheck.BaseCheckResult(False, problem="srt-not-started", record="/x/r.json")
        case.run_sprint()
        case.halted("infra-stop")

    def test_basecheck_names_srt_not_started_infra(self):
        """basecheck._run: runner.SrtNotStarted is the problem `srt-not-started`, any other RunnerError engine-error."""
        req = basecheck.BaseCheckRequest(repo="acme/app", checkout="/nonexistent", sha="0" * 40, config_text="{}",
                                         engine_home="/nonexistent", plugin_root="/nonexistent", environ={},
                                         srt="/usr/bin/true", user_tmp=None, force=False, out=io.StringIO())
        for exc, want in ((srt_not_started(), "srt-not-started"), (runner.RunnerError("render refused"), "engine-error")):
            with self.subTest(want=want), mock.patch.object(basecheck, "_load_config", side_effect=exc):
                chk, problem = basecheck._run(req, "/nonexistent/r.json")
                self.assertEqual((chk, problem), (None, want))
        self.assertIn("base check srt-not-started: srt ended before it started the command", req.out.getvalue())


class Epic(unittest.TestCase):
    """epic's catch-all: the epic record stops infra-stop (rerun / escalate), the exception goes on to the driver."""

    def run_epic(self, exc):
        case = TE.Case("go")
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.hub.child(11)

        def act(on_tick):
            raise exc
        case.script[11] = [act]
        with self.assertRaises(type(exc)):
            case.go()
        return case.rec()["stop"]

    def test_an_outside_transient_failure(self):
        stop = self.run_epic(gh_error(GH_503))
        self.assertEqual(stop["reason"], "infra-stop")
        self.assertTrue(stop["note"].startswith("GitHub did not answer (still failing after the engine's retries) — "))
        self.assertEqual(epic.allowed_answers(stop), ("rerun", "escalate"))

    def test_anything_else(self):
        self.assertEqual(self.run_epic(RuntimeError("boom"))["reason"], "engine-error")


if __name__ == "__main__":
    unittest.main()
