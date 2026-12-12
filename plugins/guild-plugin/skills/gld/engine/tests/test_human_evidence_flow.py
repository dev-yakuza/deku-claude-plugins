"""1.3.0 E2 commits 7-11: the human evidence flow in the driver — the run arguments, the request and its stop, the
comment and the status line (commit 7); later commits add resume --evidence, the repro check after the fix, the plan
fact and the PR rows. Real git in a temporary repository, the driver functions on a small env; no run, no claude."""

import io
import json
import os
import shutil
import tempfile
import time
import types
import unittest
from unittest import mock

from gxengine import (cli, codes, driver, evidencehelper as eh, facts as factsmod, gitops, humanevidence as he,
                      lifecycle, paths as pathsmod, procedure, repoconfig, results as resultsmod, runner, store)
from tests.helpers.gitrepo import GitRepo

REPO, ISSUE = "acme/app", 230
SPEC_FILE = "e2e/header.spec.ts"
CHECK = {"name": "e2e", "what": "browser e2e", "cmd": "pnpm test:e2e", "collects": ["e2e/**"],
         "files_cmd": "pnpm exec playwright test {files}"}
STEPS = [
    {"id": "reproduce", "role": "developer", "outputs": ["e2e/**"]},
    {"id": "repro-red", "run": "repro-red", "on_fail": {"back_to": "reproduce", "max": 2}},
    {"id": "fix", "role": "developer", "outputs": []},
    {"id": "test", "run": "test", "on_fail": {"back_to": "fix", "max": 2}},
]


def config(switch=True, check=CHECK, setup=True):
    raw = {"format": 1, "commands": {"test": {"cmd": "pnpm test", "timeout_min": 9}, "repro-red": {"plugin": "repro-red"}},
           "path_rules": [{"kind": "test-code", "globs": ["e2e/**", "test/**"]}],
           "not_checked_locally": [{"name": "e2e", "note": "Playwright needs a browser; CI runs it (verification.md)"}]}
    if setup:
        raw["commands"]["setup"] = {"cmd": "pnpm install --frozen-lockfile"}
    if check is not None:
        raw["outside_checks"] = [dict(check)]
    if switch is not None:
        raw["features"] = {"human-evidence": switch}
    return repoconfig.RepoConfig(raw)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="gx-hef-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = GitRepo.create(self.root, files={"README.md": "init\n"})
        self.base = self.repo.head()
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(self.root, ".gld-app-230"), "gld/230",
                                                self.base, base_env=self.repo.env)
        self.repo.write(SPEC_FILE, "test('header', () => {});\n", cwd=self.ctx.work_tree)
        self.head = self.repo.commit("reproduce", cwd=self.ctx.work_tree)
        self.home = os.path.join(self.root, "eng")
        os.makedirs(os.path.join(self.home, "records"))
        self.paths = pathsmod.EnginePaths(self.home, REPO, ISSUE)
        os.makedirs(self.paths.issue_dir)
        self.proc = procedure.Procedure({"format": 1, "issue": ISSUE, "revision": 1,
                                         "origin": {"template": "bug", "version": "1", "start": "1"}, "steps": STEPS})
        self.logged = []

    def env(self, cfg=None, stage=3):
        return types.SimpleNamespace(
            proc=self.proc, config=cfg or config(), stage=stage, paths=self.paths, ctx=self.ctx, issue=ISSUE, repo=REPO,
            state={"steps": [{"id": s["id"], "latest_attempt": None} for s in STEPS]},
            units=types.SimpleNamespace(runner=runner, now=time.time,
                                        facts=types.SimpleNamespace(step_files=lambda *a: {"attempts": [], "net": [],
                                                                                           "owned": [], "outside": []})),
            log=lambda *a, **k: self.logged.append((a, k)))

    def red_facts(self, base_command=None, command=None):
        blob = gitops.blob(self.ctx, self.head, SPEC_FILE)[1]
        spec = {"command": command or f"pnpm exec playwright test {SPEC_FILE}", "files": [SPEC_FILE],
                "source": "config", "no_tests_exit": [], "outside_check": "e2e"}
        return {"start_head": self.head, "run": {"name": "repro-red", "exit_code": None, "evidence": {
            "kind": "repro-red", "targeted": spec, "globs": ["e2e/**"], "end_tree": None,
            "scope": {"ok": True, "step": "reproduce", "attempts": [1], "outside": []},
            "human": {"check": "e2e", "base_command": base_command, "base_files": []},
            "overlay": {"base_sha": self.base, "head_sha": self.head, "existed": [],
                        "files": [{"path": SPEC_FILE, "blob": blob, "base_blob": None}]}}}}


class RunArguments(Base):
    def kw(self, env, step_id):
        step = env.proc.step(step_id)
        return driver._run_kw(env, step, env.config.command(step.name))

    def test_repro_red_gets_the_check_only_with_the_switch_and_collects(self):
        self.assertEqual(self.kw(self.env(), "repro-red")["human_check"], CHECK)
        for cfg in (config(switch=None), config(switch=False), config(check={k: v for k, v in CHECK.items()
                                                                             if k not in ("collects", "files_cmd")})):
            with self.subTest(cfg=cfg.raw.get("features")):
                self.assertNotIn("human_check", self.kw(self.env(cfg), "repro-red"))
        self.assertNotIn("human_check", self.kw(self.env(stage=2), "repro-red"))
        self.assertNotIn("human_check", self.kw(self.env(), "test"))


class Request(Base):
    def test_the_red_request_from_the_run_facts(self):
        env = self.env()
        req = driver._human_request(env, self.proc.step("repro-red"), 3, self.red_facts())
        self.assertIs(env.state["human_evidence"], req)
        self.assertEqual(req["request"], "he-230-repro-red-3")
        self.assertEqual((req["expect"], req["base_sha"], req["head_sha"], req["check"]),
                         ("red", self.base, self.head, "e2e"))
        self.assertEqual(req["files"][0]["mode"], "100644")
        self.assertEqual((req["setup"], req["command"], req["timeout_s"]),
                         ("pnpm install --frozen-lockfile", f"pnpm exec playwright test {SPEC_FILE}", 9 * 60))
        self.assertEqual(req["why"], "Playwright needs a browser; CI runs it (verification.md)")
        self.assertEqual(he.expected_tree(self.ctx, req), he.overlay_tree(self.ctx, self.base, req["files"]))
        self.assertEqual(self.logged[-1][1]["data"]["kind"], "human-evidence-request")


class Comment(Base):
    def test_the_run_request_comment(self):
        env = self.env()
        req = driver._human_request(env, self.proc.step("repro-red"), 3, self.red_facts())
        stop = {"status": "needs_human", "reason": "human-evidence", "step": "repro-red", "attempt": 3}
        q = {"allowed_answers": ["rerun", "replan"]}
        text = lifecycle.stop_comment(ISSUE, stop, q, request=req)
        self.assertEqual(text.split("\n"), [
            "**Guild (gld) needs a run — human-evidence**", "",
            "- step: `repro-red` — expect red (twice on the same tree; the file is new, so the recorded base is not run)",
            "- why: e2e is not checked locally here: Playwright needs a browser; CI runs it (verification.md)",
            f"- request: `he-230-repro-red-3` · base `{self.base[:12]}` · file `{SPEC_FILE}`",
            f"- command: `pnpm exec playwright test {SPEC_FILE}`",
            "- this file was written by a role and runs OUTSIDE the sandbox on your machine — read it first",
            "- run it from a terminal, not from the Claude conversation: `/gld status 230` prints the helper line; the "
            "helper attaches the result",
            "- answers: evidence (the helper), rerun (the author step, with a note), replan", "",
            "Continue with `/gld resume 230` in the repository's conversation.", ""])
        self.assertNotIn(self.home, text)
        self.assertNotIn("engine.py", text)

    def test_every_other_stop_comment_is_as_before(self):
        stop = {"status": "needs_human", "reason": "base-red", "step": "repro-red", "attempt": 3}
        q = {"allowed_answers": ["rerun", "escalate"]}
        self.assertEqual(lifecycle.stop_comment(ISSUE, stop, q, request={"expect": "red"}),
                         lifecycle.stop_comment(ISSUE, stop, q))


class StatusLine(Base):
    def test_status_prints_the_helper_line(self):
        req = driver._human_request(self.env(), self.proc.step("repro-red"), 3, self.red_facts())
        rep = {"repo": REPO, "issue": ISSUE, "running": False, "rc": 10, "notices": [], "features": None,
               "epic": None, "state": {"human_evidence": req}, "last_events": [],
               "stop": {"status": "needs_human", "reason": "human-evidence", "step": "repro-red"},
               "question": {"allowed_answers": ["rerun", "replan"]}, "pr": None, "closed": None,
               "leader_calls": [], "totals": {}, "steps": [], "records": self.paths.issue_dir}
        with mock.patch.object(cli, "_stage3_lines", return_value=[]):
            text = cli._format_status(rep)
        self.assertIn("- human evidence: request he-230-repro-red-3, expect red — a person runs this in a terminal, "
                      "not in the Claude conversation (it refuses without one):", text)
        self.assertRegex(text, r"\n  python3 -I /\S+/skills/gld/engine/engine\.py evidence run --repo acme/app --issue 230")


FAKE = """#!/bin/sh
case "$1" in
  red) sed "s#e2e/red.spec.ts#{spec}#" "{fix}/pw-m2-red.txt"; exit 1 ;;
  green) sed "s#e2e/launch.spec.ts#{spec}#" "{fix}/pw-m2-green.txt"; exit 0 ;;
  eperm) cat "{fix}/pw-m2-webserver-eperm-srt.txt"; exit 1 ;;
esac
"""
FIX = os.path.join(os.path.dirname(__file__), "fixtures", "evidence")


class Attach(Base):
    """commit 8: resume --evidence — verify, the stop lifted, the person's attempt judged by the engine's table."""

    def setUp(self):
        super().setUp()
        self.fake = os.path.join(self.root, "fake-e2e.sh")
        with open(self.fake, "w", encoding="utf-8") as f:
            f.write(FAKE.replace("{spec}", SPEC_FILE).replace("{fix}", FIX))
        os.chmod(self.fake, 0o755)

    def stopped(self, mode="red"):
        env = self.env(config(setup=False))
        env.save = lambda: None
        env.plan_note = None
        env.units.facts = factsmod
        env.units.results = types.SimpleNamespace(
            add_boundary_facts=lambda ctx, proc, state, step, facts, *a, **k: facts.update(
                control_files={"ok": True, "changed": []}), owner_facts=lambda *a, **k: {},
            judge_run=resultsmod.judge_run, owned_files=lambda *a, **k: {})
        env.state = {"steps": [{"id": "reproduce", "status": "done", "latest_attempt": 1},
                               {"id": "repro-red", "status": "needs_human", "latest_attempt": 3},
                               {"id": "fix", "status": "pending", "latest_attempt": None},
                               {"id": "test", "status": "pending", "latest_attempt": None}],
                     "stop": {"status": "needs_human", "reason": "human-evidence", "step": "repro-red", "attempt": 3},
                     "procedure": {"commit": self.head}}
        self.facts = self.red_facts(command=f"{self.fake} {mode}")
        req = driver._human_request(env, self.proc.step("repro-red"), 3, self.facts)
        req["requested_at"] = store.now_ts(time.time() - 5)
        path = eh.run_request(self.paths, self.ctx, req, REPO, ISSUE, dict(self.repo.env), "1.3.0-test")
        return env, req, path

    def attempt(self, env):
        with mock.patch.object(driver.store, "read_facts", return_value={"run": self.facts["run"]}):
            return driver._human_attempt(env, self.proc.step("repro-red"), 4)

    def test_attach_then_the_persons_red_passes(self):
        env, req, path = self.stopped()
        driver.attach_evidence(env, path)
        self.assertIsNone(env.state["stop"])
        self.assertEqual(env.state["steps"][1]["status"], "pending")
        outcome, facts = self.attempt(env)
        self.assertEqual(outcome.status, "done")
        run = facts["run"]
        self.assertEqual((run["source"], run["human"]["request"], run["head"]["exit_code"],
                          run["head_rerun"]["exit_code"]), ("human", req["request"], 1, 1))
        self.assertEqual(run["human"]["machine"], eh.machine())
        from gxengine import schema
        sch = schema.load_schema("facts")
        self.assertEqual(schema.errors(run, dict(sch["properties"]["run"]["anyOf"][1], **{"$defs": sch["$defs"]})), [])
        self.assertNotIn("human_evidence", env.state)
        adir = self.paths.attempt_dir("repro-red", 4)
        self.assertEqual(sorted(os.listdir(adir)), ["human-envelope.json", "human-run-1.log", "human-run-2.log",
                                                    "run.log"])
        with open(os.path.join(adir, "run.log"), encoding="utf-8") as f:
            log = f.read()
        self.assertIn("[gld engine] repro-red: ok", log)
        self.assertIn("the engine judged the logs itself", log)
        self.assertIsNone(env.human_run)

    def test_a_refused_envelope_changes_nothing(self):
        env, req, path = self.stopped()
        before = json.loads(json.dumps(env.state))
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        data["runs"][0]["exit_code"] = 0
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        with self.assertRaises(driver.Refused) as cm:
            driver.attach_evidence(env, path)
        self.assertIn("MAC", str(cm.exception))
        self.assertEqual(env.state, before)
        env2 = self.env()
        env2.state = {"stop": {"reason": "base-red"}, "human_evidence": req}
        with self.assertRaises(driver.Refused):
            driver.attach_evidence(env2, path)

    def test_env_failed_on_the_persons_machine_keeps_the_stop_with_a_new_request(self):
        env, req, path = self.stopped("eperm")
        driver.attach_evidence(env, path)
        outcome, facts = self.attempt(env)
        self.assertEqual((outcome.status, outcome.stop), ("stop", "human-evidence"))
        self.assertEqual(env.state["human_evidence"]["request"], "he-230-repro-red-4")
        self.assertIn("listen EPERM", env.plan_note)

    def test_green_for_a_red_request_is_repro_not_red(self):
        env, req, path = self.stopped("green")
        driver.attach_evidence(env, path)
        outcome, facts = self.attempt(env)
        self.assertEqual((outcome.status, outcome.code, outcome.detail), ("failed", "check-failed", "repro-not-red"))
        self.assertNotIn("human_evidence", env.state)

    def test_a_rerun_of_the_author_step_needs_a_note(self):
        state = {"steps": [{"id": s["id"], "status": "done" if s["id"] == "reproduce" else "pending",
                            "latest_attempt": 1} for s in STEPS],
                 "stop": {"status": "needs_human", "reason": "human-evidence", "step": "repro-red", "attempt": 3}}
        with self.assertRaises(lifecycle.AnswerRefused):
            lifecycle.validate_answer(state, "rerun", step="reproduce", note="", procedure=self.proc, stage=3)
        lifecycle.validate_answer(state, "rerun", step="reproduce", note="vitest", procedure=self.proc, stage=3)
        lifecycle.validate_answer(state, "rerun", step=None, note="", procedure=self.proc, stage=3)

    def test_the_cli_takes_evidence_alone(self):
        p = cli.build_parser()
        self.assertEqual(p.parse_args(["resume", "--repo", REPO, "--issue", "230", "--evidence", "/x"]).evidence, "/x")
        for extra in (["--answer", "rerun"], ["--step", "repro-red"], ["--pr-review"], ["--note-file", "/n"]):
            with self.subTest(extra=extra):
                args = p.parse_args(["resume", "--repo", REPO, "--issue", "230", "--evidence", "/x"] + extra)
                self.assertIn("--evidence stands alone", cli._mode_problem(args, 4))
        args = p.parse_args(["resume", "--repo", REPO, "--issue", "230", "--evidence", "/x"])
        self.assertIsNone(cli._mode_problem(args, 4))
        self.assertIn("from stage 3", cli._mode_problem(args, 2))
        out = io.StringIO()
        with mock.patch.object(cli.store, "load_state", return_value={"stop": {"reason": "base-red"}}), \
                mock.patch.object(cli.lifecycle, "lock_holder", return_value=None):
            self.assertEqual(cli._check_resume(args, self.paths, out, 4), cli.EXIT_REFUSED)
        self.assertIn("none waits", out.getvalue())


class PlanFact(Base):
    """commit 10: the plan gate's evidence fact says `human` with the switch and an outside check's collects."""

    def test_the_e2e_state(self):
        on = driver._evidence_of(self.env())
        self.assertEqual((on["e2e"]["state"], on["e2e"]["collects"]), ("human", ["e2e/**"]))
        self.assertIn("is a person's run, twice per Issue (red before the fix, green after it)", on["line"])
        off = driver._evidence_of(self.env(config(switch=False)))
        self.assertEqual(off["e2e"]["state"], "not-checked-locally")
        # 1.4.3: `browser` names the registered outside checks with the switch on or off (runner.browser_facts) —
        # the evidence facts of before are the other keys
        none = driver._evidence_of(self.env(config(switch=None, check=None)))
        drop = lambda f: {k: v for k, v in f.items() if k != "browser"}
        self.assertEqual(drop(off), drop(none))
        self.assertEqual(none["browser"]["outside_checks"], [])
        self.assertEqual([c["name"] for c in off["browser"]["outside_checks"]], ["e2e"])


class Disclosure(Attach):
    """commit 11: the PR rows (source, the failing line, the envelope), the digest's human_runs, the daily's run
    request — and an engine run's rows / an Issue without a person's run as before."""

    test_a_refused_envelope_changes_nothing = None
    test_env_failed_on_the_persons_machine_keeps_the_stop_with_a_new_request = None
    test_green_for_a_red_request_is_repro_not_red = test_a_rerun_of_the_author_step_needs_a_note = None
    test_the_cli_takes_evidence_alone = None

    def test_attach_then_the_persons_red_passes(self):
        env, req, path = self.stopped()
        driver.attach_evidence(env, path)
        _, facts = self.attempt(env)
        h = facts["run"]["human"]
        self.assertTrue(h["failing_line"].startswith(f"1) [chromium] › {SPEC_FILE}:2:5"), h["failing_line"])
        self.assertLessEqual(len(h["failing_line"]), 200)
        self.assertEqual([r["name"] for r in h["runs"]], ["run-1", "run-2"])
        from gxengine import prbody
        rows = prbody._human_rows(facts["run"])
        self.assertTrue(rows[0].startswith(f"| 증거 출처 | 사람(샌드박스 밖, {eh.machine()}, "))
        self.assertIn(f"요청 {req['request']}) — 엔진이 로그를 다시 판정 |", rows[0])
        self.assertTrue(rows[1].startswith("| 파일을 가리킨 실패 줄 | `1) [chromium] › "))
        self.assertRegex(rows[2], r"^\| 사람 실행 봉투 \(he-230-repro-red-3\) \| sha256 `[0-9a-f]{16}…` · run-1 "
                                  r"\d\d:\d\d:\d\d–\d\d:\d\d:\d\dZ 종료 코드 1, run-2 ")
        engine = dict(facts["run"])
        del engine["source"], engine["human"]
        self.assertEqual(prbody._human_rows(engine), [])
        self.assertEqual(prbody._human_note(engine), "")
        test_run = {"exit_code": 0, "repro_check": {"exit_code": 0}, "source": "human", "human": h}
        self.assertIn(f"(사람, {eh.machine()}, ", prbody._human_note(test_run))

    def test_digest_counts_human_runs_apart(self):
        from gxengine import digest
        run = {"event": "warning", "data": {"kind": "human-evidence-run"}}
        self.assertEqual(digest._human_runs([run, run, {"event": "warning", "data": {"kind": "other"}}]),
                         {"human_runs": 2})
        self.assertEqual(digest._human_runs([{"event": "answer", "who": "human"}]), {})
        self.assertEqual(digest._human_answers([run]), [])

    def test_the_daily_reads_the_run_request(self):
        from gxengine import sprintfacts
        env = self.env()
        req = driver._human_request(env, self.proc.step("repro-red"), 3, self.red_facts())
        stop = {"status": "needs_human", "reason": "human-evidence", "step": "repro-red", "attempt": 3}
        body = sprintfacts.NEEDS_HUMAN_MARKER + "\n" + lifecycle.stop_comment(ISSUE, stop, {"allowed_answers": [
            "rerun", "replan"]}, request=req)
        comments = [{"body": body, "created_at": "2026-12-09T01:00:00Z"}]
        self.assertEqual(sprintfacts.cause_line(comments),
                         "사람 실행 요청 · step repro-red · expect red · request he-230-repro-red-3")
        self.assertEqual(sprintfacts.run_request(comments), {"request": "he-230-repro-red-3", "step": "repro-red",
                                                            "expect": "red", "since": "2026-12-09T01:00:00Z"})
        other = sprintfacts.NEEDS_HUMAN_MARKER + "\n" + lifecycle.stop_comment(
            ISSUE, dict(stop, reason="base-red"), {"allowed_answers": ["rerun"]})
        self.assertIsNone(sprintfacts.run_request(comments + [{"body": other}]))
        self.assertEqual(sprintfacts.cause_line([{"body": other}]), "reason base-red · step repro-red")


class AfterFix(Attach):
    """commit 9: the `test` step's repro check of a person's reproduction — kept with the switch, run in the sandbox
    without it; the green request at HEAD; the person's green passes the step, red is repro-not-green."""

    def spec(self, mode="green"):
        return {"command": f"{self.fake} {mode}", "files": [SPEC_FILE], "source": "config", "no_tests_exit": [],
                "outside_check": "e2e"}

    def test_the_test_step_keeps_the_outside_check_only_with_the_switch(self):
        for cfg, want in ((config(), True), (config(switch=False), False)):
            env = self.env(cfg)
            with mock.patch.object(driver, "_repro_targeted", return_value=self.spec()):
                kw = driver._run_kw(env, self.proc.step("test"), cfg.command("test"))
            self.assertEqual("outside_check" in kw["repro_check"], want)
            self.assertEqual(kw["repro_check"]["command"], self.spec()["command"])

    def stopped_green(self, mode):
        env, _, _ = self.stopped()
        env.state["steps"][1].update(status="done", latest_attempt=4)
        env.state["steps"][2].update(status="done", latest_attempt=1)
        env.state["steps"][3].update(status="needs_human", latest_attempt=1)
        env.state["stop"] = {"status": "needs_human", "reason": "human-evidence", "step": "test", "attempt": 1}
        self.prev = {"name": "test", "exit_code": 0, "timed_out": False, "log_file": "run.log", "rerun": None,
                     "base_run": None, "repro_check": {"exit_code": None, "timed_out": False, "log_file": "run.log",
                                                       "command": self.spec(mode)["command"], "files": [SPEC_FILE],
                                                       "outside_check": "e2e", "requested": True}}
        with mock.patch.object(driver, "_repro_targeted", return_value=self.spec(mode)):
            req = driver._human_request(env, self.proc.step("test"), 1, {"start_head": self.head, "run": self.prev},
                                        he.EXPECT_GREEN)
        req["requested_at"] = store.now_ts(time.time() - 5)
        path = eh.run_request(self.paths, self.ctx, req, REPO, ISSUE, dict(self.repo.env), "1.3.0-test")
        return env, req, path

    def green_attempt(self, env):
        with mock.patch.object(driver.store, "read_facts", return_value={"run": self.prev}):
            return driver._human_attempt(env, self.proc.step("test"), 2)

    def test_the_green_request_and_a_green_run(self):
        env, req, path = self.stopped_green("green")
        self.assertEqual((req["request"], req["expect"], req["head_sha"]), ("he-230-test-1", "green", self.head))
        self.assertEqual(he.expected_tree(self.ctx, req), he.head_tree(self.ctx, self.head))
        driver.attach_evidence(env, path)
        outcome, facts = self.green_attempt(env)
        self.assertEqual(outcome.status, "done")
        rc = facts["run"]["repro_check"]
        self.assertEqual((rc["exit_code"], rc["log_file"], facts["run"]["source"], facts["run"]["exit_code"]),
                         (0, "human-run-1.log", "human", 0))
        self.assertNotIn("requested", rc)
        from gxengine import schema
        sch = schema.load_schema("facts")
        self.assertEqual(schema.errors(facts["run"], dict(sch["properties"]["run"]["anyOf"][1],
                                                          **{"$defs": sch["$defs"]})), [])

    def test_a_red_run_after_the_fix_is_repro_not_green(self):
        env, req, path = self.stopped_green("red")
        driver.attach_evidence(env, path)
        outcome, _ = self.green_attempt(env)
        self.assertEqual((outcome.status, outcome.detail), ("failed", "repro-not-green"))

    test_attach_then_the_persons_red_passes = test_a_refused_envelope_changes_nothing = None
    test_env_failed_on_the_persons_machine_keeps_the_stop_with_a_new_request = None
    test_green_for_a_red_request_is_repro_not_red = test_a_rerun_of_the_author_step_needs_a_note = None
    test_the_cli_takes_evidence_alone = None


if __name__ == "__main__":
    unittest.main()
