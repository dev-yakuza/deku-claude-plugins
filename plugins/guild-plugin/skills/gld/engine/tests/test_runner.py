"""U9 runner: named commands under the REAL srt in a temporary git repository (scope §5.2 O6, S14).

Green · red · timeout · dirty tree (O6) · moved HEAD · flaky · base red (S14: a red base never turns
green; 1.1.6: a red-then-green run passes only when the Issue touched no test file) · the srt empty-cwd rule · plugin check scripts · verify-gate (read-tree
temp tree, the real 0.98.7 gate, writes only in the temp tree, control-file pre-check) ·
toolchain prepare (outside srt, cache env + run_env, scrubbed env).

No LLM, no network. srt is looked up like tests/test_render.py; unlike there, a missing
srt is a FAILURE here (scope §6.2: srt is a stage-1 start condition).
"""

import fcntl
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from gxengine import codes, gitops, procedure, render, repoconfig, runner
from tests.helpers.gitrepo import GitRepo
from tests.test_render import find_srt

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(ENGINE)))
FIX_AC = os.path.join(ENGINE, "tests", "fixtures", "ac")
SRT = find_srt()
ISSUE = 42

COMMANDS = {
    "setup": {"cmd": "echo setup-ran > \"$TMPDIR/setup-ran\""},
    "green": {"cmd": "true"},
    "red": {"cmd": "echo boom; exit 3"},
    "dirty": {"cmd": "echo x > new-file.txt"},
    "idea": {"cmd": "mkdir -p .idea && echo x > .idea/workspace.xml"},
    "commits": {"cmd": "git -c user.name=r -c user.email=r@x.invalid commit -q --allow-empty -m sneaky"},
    # red only where marker.txt exists (the Issue branch), green on the recorded base
    "only-here": {"cmd": "test ! -f marker.txt"},
    # red everywhere
    "base-red": {"cmd": "test -f absent-everywhere"},
    # red on the first call in this attempt's TMPDIR, green on the second; green on the base (no marker)
    "flaky": {"cmd": "[ -f marker.txt ] || exit 0; if [ -f \"$TMPDIR/seen\" ]; then exit 0; fi; "
                     "touch \"$TMPDIR/seen\"; exit 1"},
    # 1.1.6: red once naming a test file in its output, green the second time (the file named in $FLAKY_NAMES)
    "flaky-named": {"cmd": "[ -f marker.txt ] || exit 0; if [ -f \"$TMPDIR/seen\" ]; then exit 0; fi; "
                           "touch \"$TMPDIR/seen\"; cat names.txt; exit 1"},
    # 1.1.6 (F6): red on the Issue branch; on the base red the first time in its TMPDIR, green the second
    "base-flaky": {"cmd": "[ -f marker.txt ] && exit 1; if [ -f \"$TMPDIR/bseen\" ]; then exit 0; fi; "
                          "touch \"$TMPDIR/bseen\"; exit 1"},
    "slow": {"cmd": "[ -f marker.txt ] || exit 0; sleep 30.137"},
    "slow-everywhere": {"cmd": "sleep 31"},
    "env": {"cmd": "printf '%s|%s|%s' \"$GLD_RUN_FLAG\" \"${GH_TOKEN:-none}\" \"$npm_config_cache\" > \"$TMPDIR/env.txt\""},
    # P3-Z decision 6: control-named files under a gitignored folder may be written by a run ...
    "unpack": {"cmd": "mkdir -p node_modules/x && printf 'rules\\n' > node_modules/x/AGENTS.md"},
    # ... but never a tracked one, nor a new one in a folder git does not ignore
    "tracked-agents": {"cmd": "printf 'x\\n' >> pkg/AGENTS.md"},
    "new-agents": {"cmd": "printf 'x\\n' > CLAUDE.md"},
    "node": {"cmd": "node -e 'console.log(\"node-ok\")'"},
    "ac-format": {"plugin": "ac-format"},
    "verify-gate": {"plugin": "verify-gate"},
    # VB6: two of these must not overlap; and one with a short limit (_ShortLimits) that is quick itself
    "order": {"cmd": "mkdir -p \"$npm_config_cache\"; echo start >> \"$npm_config_cache/order\"; sleep 0.7; "
                     "echo end >> \"$npm_config_cache/order\""},
    "slow-limit-quick": {"cmd": "true"},
}
CONFIG = {"format": 1, "commands": COMMANDS, "registry_hosts": ["registry.npmjs.org"],
          "cache_env": {"npm_config_cache": "{cache}/npm"}, "run_env": {"GLD_RUN_FLAG": "on"}}


SHORT_S = 10


class _ShortLimits(repoconfig.RepoConfig):
    """The schema's smallest limit is one minute; the timeout test needs seconds."""

    def command(self, name):
        c = super().command(name)
        if name.startswith("slow"):
            c["timeout_s"] = SHORT_S      # 1.5.6: well under `sleep 30.137`; the quick path (no marker → exit 0) must fit on a loaded machine
        return c


def steps_procedure():
    steps = [{"id": n, "run": n} for n in COMMANDS]
    return procedure.Procedure({"format": 1, "issue": ISSUE, "revision": 1,
                                "origin": {"template": "t", "version": "1", "start": "1"}, "steps": steps})


class Base(unittest.TestCase):
    def setUp(self):
        if SRT is None:
            self.fail("srt not found (GLD_TEST_SRT / ~/.gld/srt / PATH) — a stage-1 start condition (scope §6.2)")
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="gx-run-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = GitRepo.create(self.root, files={
            "README.md": "init\n", ".gitignore": ".idea/\n*.log\nnode_modules/\n", "pkg/AGENTS.md": "pkg rules\n",
            "tests/test_a.py": "def test_a():\n    assert 1 == 1\n    assert 2 == 2\n"})
        self.base = self.repo.head()
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(self.root, ".gld-repo-42"),
                                                "gld/42", self.base, base_env=self.repo.env)
        self.wt = self.ctx.work_tree
        self.repo.write("marker.txt", "issue branch\n", cwd=self.wt)
        self.repo.commit("issue work", cwd=self.wt)
        home = self.root + "/home"
        eng = self.root + "/eng"
        os.makedirs(home + "/.claude-gx")
        self.records = eng + "/records"
        self.cache = eng + "/cache/acme/repo"
        for d in (self.records, self.cache):
            os.makedirs(d)
        self.srt_tmp = "/tmp/gx-s" + os.urandom(6).hex()
        self.addCleanup(shutil.rmtree, self.srt_tmp, True)
        self.home = home
        self.eng = eng
        self.procedure = steps_procedure()
        self.base_env = {"PATH": os.environ.get("PATH", render.DEFAULT_PATH), "HOME": home,
                         "LANG": "en_US.UTF-8", "GH_TOKEN": "secret-token"}

    def paths(self, step, attempt=1):
        return {
            "home": self.home, "claude_config_dir": self.home + "/.claude-gx", "worktree": self.wt,
            "main_checkout": self.repo.path, "git_common_dir": self.ctx.common_dir,
            "own_worktree": self.ctx.git_dir, "engine_records": self.records,
            "run_tmp": f"{self.eng}/tmp/acme/repo/{ISSUE}/{step}-{attempt}", "cache": self.cache,
            "plugin_root": PLUGIN_ROOT, "issue": ISSUE, "srt_tmpdir": self.srt_tmp,
            "other_worktrees": [], "other_repo_roots": [],
        }

    def attempt_dir(self, step, attempt=1):
        return f"{self.records}/acme/repo/{ISSUE}/runs/{step}/{attempt}"

    def run_step(self, name, attempt=1, config=None, **kw):
        cfg = config or repoconfig.RepoConfig(json.loads(json.dumps(CONFIG)))
        return runner.run_step(self.ctx, cfg, self.procedure, self.procedure.step(name),
                               self.attempt_dir(name, attempt), self.base_env, SRT, PLUGIN_ROOT,
                               issue=ISSUE, attempt=attempt, paths=self.paths(name, attempt), **kw)

    def log(self, name, file="run.log", attempt=1):
        with open(os.path.join(self.attempt_dir(name, attempt), file), encoding="utf-8") as f:
            return f.read()

    def worktrees(self):
        return self.repo.git("worktree", "list", "--porcelain")


class NamedCommands(Base):
    def test_green(self):
        r = self.run_step("green")
        self.assertEqual(r.outcome, {"status": "done", "code": None, "detail": None, "stop": None})
        self.assertEqual(r.run, {"name": "green", "exit_code": 0, "timed_out": False, "log_file": "run.log",
                                 "rerun": None, "base_run": None})
        self.assertTrue(r.end_tree["clean"])
        with open(os.path.join(self.attempt_dir("green"), "srt.json"), encoding="utf-8") as f:
            srt = json.load(f)
        render.check_srt_settings(srt)
        self.assertFalse(os.path.exists(self.srt_tmp), "srt's own TMPDIR is removed after the run")

    def test_red_has_both_i8_extras_and_stays_red(self):
        r = self.run_step("only-here")
        self.assertEqual(r.outcome["detail"], codes.CheckFailedReason.RUN_NONZERO.value)
        self.assertEqual(r.outcome["code"], codes.FailureCode.CHECK_FAILED.value)
        self.assertEqual(r.run["exit_code"], 1)
        self.assertEqual(r.run["rerun"], {"exit_code": 1, "timed_out": False, "log_file": "run-rerun.log"})
        self.assertEqual(r.run["base_run"], {"exit_code": 0, "timed_out": False, "log_file": "run-base.log"})
        self.assertFalse(r.flaky)
        self.assertNotIn("base-tree", self.worktrees(), "the base worktree is removed")
        # the base run installs first (`setup`) on the fresh tree
        self.assertTrue(os.path.isfile(os.path.join(self.attempt_dir("only-here"), "run-base-setup.log")))

    def test_output_goes_to_the_log(self):
        r = self.run_step("red")
        self.assertEqual(r.run["exit_code"], 3)
        self.assertIn("boom", self.log("red"))

    def test_flaky_is_marked_and_passes(self):
        """1.1.6 (F6, word_app #2070: a timing test red once sent the Issue back to implement): red, then green on the
        same tree passes like an evidence run (K8-2, VW4 O1) — marked head_flaky, no base run, listed in the PR."""
        r = self.run_step("flaky")
        self.assertEqual(r.run["exit_code"], 1)
        self.assertEqual(r.run["rerun"]["exit_code"], 0)
        self.assertTrue(r.flaky)
        self.assertTrue(runner.is_flaky(r.run))
        self.assertIs(r.run["head_flaky"], True)
        self.assertIsNone(r.run["base_run"], "a passed run needs no base")
        self.assertEqual(r.outcome, {"status": "done", "code": None, "detail": None, "stop": None})
        self.assertTrue(any("flaky" in n and "passed" in n for n in r.notes))
        self.assertEqual(runner.outcome_of(dict(r.run, repro_check={"exit_code": 1, "timed_out": False}),
                                           r.end_tree)["detail"], codes.CheckFailedReason.REPRO_NOT_GREEN.value)

    def test_flaky_naming_a_test_the_issue_added_stays_red(self):
        """1.1.6 (coordinator decision): red, then green passes only when the failure names no test file this Issue
        added or changed — an Issue's own test that is red, then green may be one the Issue made flaky."""
        self.repo.write("tests/test_new.py", "def test_new():\n    assert 1\n", cwd=self.wt)
        self.repo.write("names.txt", "FAILED tests/test_new.py::test_new\n", cwd=self.wt)
        self.repo.commit("the Issue's test", cwd=self.wt)
        r = self.run_step("flaky-named")
        self.assertEqual((r.run["exit_code"], r.run["rerun"]["exit_code"]), (1, 0))
        self.assertNotIn("head_flaky", r.run)
        self.assertEqual(r.run["flaky_issue_tests"], ["tests/test_new.py"])
        self.assertEqual(r.outcome["detail"], codes.CheckFailedReason.RUN_NONZERO.value)
        self.assertIsNotNone(r.run["base_run"], "it goes on like any red run")
        self.assertTrue(any("this Issue added or changed" in n for n in r.notes))
        # a changed base test is the Issue's too
        self.repo.write("tests/test_a.py", "def test_a():\n    assert 1 == 1\n", cwd=self.wt)
        self.repo.write("names.txt", "FAILED test_a.py::test_a\n", cwd=self.wt)
        self.repo.commit("the Issue changes a base test", cwd=self.wt)
        r = self.run_step("flaky-named", attempt=2)
        self.assertEqual(r.run["flaky_issue_tests"], ["tests/test_a.py"])

    def test_flaky_naming_only_an_untouched_test_stays_red_while_the_issue_touched_tests(self):
        """Coordinator decision 2: the log names a test the Issue did not touch, but the Issue added one — not
        attributed to the Issue's test, and that is not enough: red."""
        self.repo.write("tests/test_new.py", "def test_new():\n    assert 1\n", cwd=self.wt)
        self.repo.write("names.txt", "FAILED tests/test_a.py::test_a (timing)\n", cwd=self.wt)
        self.repo.commit("an Issue test the failure does not name", cwd=self.wt)
        r = self.run_step("flaky-named")
        self.assertNotIn("head_flaky", r.run)
        self.assertEqual(r.run["flaky_issue_tests"], ["tests/test_new.py"])
        self.assertEqual(r.outcome["detail"], codes.CheckFailedReason.RUN_NONZERO.value)

    def test_unattributable_flaky_with_issue_tests_is_red(self):
        """Coordinator decision 2: the log names no test file at all and the Issue added a test file — red."""
        self.repo.write("tests/test_new.py", "def test_new():\n    assert 1\n", cwd=self.wt)
        self.repo.write("names.txt", "1 failed (timeout)\n", cwd=self.wt)
        self.repo.commit("an Issue test, an unattributable failure", cwd=self.wt)
        r = self.run_step("flaky-named")
        self.assertNotIn("head_flaky", r.run)
        self.assertEqual(r.run["flaky_issue_tests"], ["tests/test_new.py"])
        self.assertTrue(any("names none of this Issue's test files" in n for n in r.notes))

    def test_unattributable_flaky_without_issue_tests_passes(self):
        """Only an Issue that touched no test file may pass an unattributable red-then-green."""
        self.repo.write("names.txt", "1 failed (timeout)\n", cwd=self.wt)
        self.repo.commit("no test file touched", cwd=self.wt)
        r = self.run_step("flaky-named")
        self.assertIs(r.run["head_flaky"], True)
        self.assertNotIn("flaky_issue_tests", r.run)
        self.assertEqual(r.outcome["status"], "done")

    def test_a_base_red_once_runs_again_before_base_red(self):
        """1.1.6 (F6, word_app #2016: one red base run stopped the Issue for a human): the base is run twice on the
        same tree when red (K8-2) — red then green is no base-red; the Issue's own red goes back to the developer."""
        r = self.run_step("base-flaky")
        self.assertEqual((r.run["exit_code"], r.run["rerun"]["exit_code"]), (1, 1))
        self.assertEqual((r.run["base_run"]["exit_code"], r.run["base_rerun"]["exit_code"]), (1, 0))
        self.assertFalse(runner.is_base_red(r.run))
        self.assertEqual(r.outcome["detail"], codes.CheckFailedReason.RUN_NONZERO.value)
        self.assertTrue(any("base flaky" in n for n in r.notes))

    def test_base_red_stops_for_a_human(self):
        """S14: red on the recorded base → stop base-red (needs_human), never green."""
        r = self.run_step("base-red")
        self.assertEqual(r.run["base_run"]["exit_code"], 1)
        self.assertEqual(r.run["base_rerun"]["exit_code"], 1, "1.1.6 (F6): red twice on the base")
        self.assertEqual(r.outcome, {"status": "needs_human", "code": None, "detail": None,
                                     "stop": codes.StopReason.BASE_RED.value})
        args, kw = runner.to_outcome_args(r.outcome)
        self.assertEqual((args, kw), (("stop",), {"stop": "base-red"}))

    def test_timeout_kills_the_group(self):
        """Only the process groups THIS test starts are looked at (never a machine-wide pgrep, so
        another session's `sleep` neither fails nor hides anything — Q4 report): every group the
        runner spawns is recorded, its `sleep` is seen inside it while the run is going, and after
        the run neither that pid nor any process of those groups is left."""
        groups, seen, stop = [], set(), threading.Event()
        real_popen = subprocess.Popen

        def spawn(*a, **kw):
            p = real_popen(*a, **kw)
            if kw.get("start_new_session"):
                groups.append(p.pid)              # start_new_session: the child leads its own group
            return p

        def in_groups(pattern=None):
            if not groups:
                return set()
            argv = ["pgrep", "-g", ",".join(str(g) for g in groups)] + (["-f", pattern] if pattern else [])
            return {int(x) for x in subprocess.run(argv, capture_output=True, text=True).stdout.split()}

        def watch():
            while not stop.wait(0.1):
                seen.update(in_groups("sleep 30.137"))

        cfg = _ShortLimits(json.loads(json.dumps(CONFIG)))
        th = threading.Thread(target=watch, daemon=True)
        th.start()
        try:
            with mock.patch.object(runner.subprocess, "Popen", side_effect=spawn):
                r = self.run_step("slow", config=cfg)
        finally:
            stop.set()
            th.join()
        self.assertTrue(r.run["timed_out"])
        self.assertIsNone(r.run["exit_code"])
        self.assertTrue(r.run["rerun"]["timed_out"])
        self.assertEqual(r.run["base_run"]["exit_code"], 0)
        self.assertEqual(r.outcome["detail"], codes.CheckFailedReason.RUN_TIMEOUT.value)
        self.assertTrue(groups, "the runner started its runs in their own process groups")
        self.assertTrue(seen, "the sleep ran inside a group the runner started (else this test proves nothing)")
        self.assertEqual(in_groups(), set(), "no process of the run's groups is left behind")
        for pid in seen:
            with self.assertRaises(ProcessLookupError, msg=f"sleep {pid} is still alive"):
                os.kill(pid, 0)

    def test_timeout_on_the_base_too_is_base_red(self):
        cfg = _ShortLimits(json.loads(json.dumps(CONFIG)))
        r = self.run_step("slow-everywhere", config=cfg)
        self.assertTrue(r.run["base_run"]["timed_out"])
        self.assertEqual(r.outcome["stop"], codes.StopReason.BASE_RED.value)

    def test_dirty_tree_is_run_dirty_tree_without_extras(self):
        """O6: a run that leaves a new file → check-failed run-dirty-tree, the engine does not revert."""
        r = self.run_step("dirty")
        self.assertEqual(r.run["exit_code"], 0)
        self.assertEqual(r.outcome["detail"], codes.CheckFailedReason.RUN_DIRTY_TREE.value)
        self.assertEqual(r.end_tree["dirty_files"], ["new-file.txt"])
        self.assertIsNone(r.run["rerun"])
        self.assertTrue(os.path.exists(os.path.join(self.wt, "new-file.txt")), "not reverted (§4.4-2)")

    def test_a_run_that_commits_is_run_dirty_tree(self):
        start = gitops.head(self.ctx)
        r = self.run_step("commits")
        self.assertNotEqual(r.end_head, start)
        self.assertEqual(r.outcome["detail"], codes.CheckFailedReason.RUN_DIRTY_TREE.value)

    def test_srt_starts_in_an_empty_folder_so_its_builtin_denies_miss_the_worktree(self):
        """Session 5: started in the worktree, srt refuses `.idea/` writes there (pnpm unpacking)."""
        r = self.run_step("idea")
        self.assertEqual(r.run["exit_code"], 0, self.log("idea"))
        self.assertEqual(r.outcome["status"], "done")
        cwd = os.path.join(self.paths("idea")["run_tmp"], runner.srt_cwd_name("main"))
        self.assertEqual(os.listdir(cwd), [])
        self.assertEqual([n for n in os.listdir(self.paths("idea")["run_tmp"]) if n.startswith(runner.SRT_CWD_PREFIX)],
                         [os.path.basename(cwd)])

    def test_c_no_label_in_srt_s_start_folder(self):
        """1.5.4 C: srt's start folder was `srt-cwd-<label>` — a base check's label is the command's name
        (`srt-cwd-test`), a toolchain entry's `prepare-<name>`. Now `srt-cwd-<8 hex>`: one folder per label, none named."""
        labels = ["main", "rerun", "gate", "repro", "base", "base-setup", "overlay-collect", "test", "lint", "docs",
                  "lib", "spec", "src", "prepare-flutter-sdk", "test-setup"]
        names = [runner.srt_cwd_name(x) for x in labels]
        self.assertEqual(len(set(names)), len(labels))
        for n in names:
            self.assertRegex(n, r"\Asrt-cwd-[0-9a-f]{8}\Z")
            for word in ("test", "lint", "docs", "lib", "spec", "src", "main", "prepare"):
                self.assertNotIn(word, n)
        self.assertEqual(runner.srt_cwd_name("test"), runner.srt_cwd_name("test"))
        for bad in ("", None):
            with self.assertRaises(runner.RunnerError):
                runner.srt_cwd_name(bad)
        # the contrast: srt started IN the worktree refuses the same write
        srt_json = os.path.join(self.attempt_dir("idea"), "srt.json")
        os.makedirs(self.srt_tmp, exist_ok=True)
        env = dict(self.base_env, TMPDIR=self.srt_tmp)
        env.pop("GH_TOKEN")
        p = subprocess.run([SRT, "--settings", srt_json, "-c", "mkdir -p .idea && echo y > .idea/other.xml"],
                           cwd=self.wt, env=env, capture_output=True, text=True, timeout=120)
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_env_cache_run_env_and_scrub(self):
        r = self.run_step("env")
        self.assertEqual(r.outcome["status"], "done", self.log("env"))
        with open(os.path.join(self.paths("env")["run_tmp"], "env.txt")) as f:
            self.assertEqual(f.read(), f"on|none|{self.cache}/npm")

    def test_refusals(self):
        with self.assertRaises(runner.RunnerError):        # not a named command
            runner.run_step(self.ctx, CONFIG, None, {"id": "x", "run": "nope"}, self.attempt_dir("x"),
                            self.base_env, SRT, PLUGIN_ROOT, issue=ISSUE, attempt=1, paths=self.paths("x"))
        with self.assertRaises(runner.RunnerError):        # a role step
            runner.run_step(self.ctx, CONFIG, None, {"id": "d", "role": "developer", "outputs": []},
                            self.attempt_dir("d"), self.base_env, SRT, PLUGIN_ROOT, issue=ISSUE, attempt=1,
                            paths=self.paths("d"))
        with self.assertRaises(runner.RunnerError):        # srt must be an absolute executable
            runner.run_step(self.ctx, CONFIG, self.procedure, self.procedure.step("green"),
                            self.attempt_dir("green"), self.base_env, "srt", PLUGIN_ROOT, issue=ISSUE,
                            attempt=1, paths=self.paths("green"))
        self.repo.write("stray.txt", "x\n", cwd=self.wt)
        with self.assertRaises(runner.RunnerError):        # I7: a run starts only on a clean tree
            self.run_step("green")

    def test_attempt_folder_is_never_reused(self):
        self.run_step("green")
        with self.assertRaises(runner.RunnerError):
            self.run_step("green")


class PluginCommands(Base):
    def test_ac_format_runs_the_install_path_script(self):
        r = self.run_step("ac-format")
        self.assertEqual(r.run["exit_code"], 1, self.log("ac-format"))   # no analysis.md yet → fail
        self.assertIsNone(r.run["rerun"], "no I8 extras for plugin check scripts")
        self.assertEqual(r.outcome["detail"], codes.CheckFailedReason.RUN_NONZERO.value)
        with open(os.path.join(FIX_AC, "analysis-ok.md"), encoding="utf-8") as f:
            self.repo.write(f"docs/specs/{ISSUE}/analysis.md", f.read(), cwd=self.wt)
        self.repo.commit("analysis", cwd=self.wt)
        r = self.run_step("ac-format", attempt=2)
        self.assertEqual(r.outcome["status"], "done", self.log("ac-format", attempt=2))

    def test_plugin_line_refuses_unknown_names(self):
        with self.assertRaises(runner.RunnerError):
            runner.plugin_command_line("rm-rf", PLUGIN_ROOT, ISSUE)
        with self.assertRaises(runner.RunnerError):
            runner.plugin_command_line("ac-format", "/nonexistent/plugin", ISSUE)


class VerifyGate(Base):
    def ok_check(self, head):
        self.checked = head
        return {"ok": True, "changed": []}

    def test_clean_range_passes(self):
        self.repo.write("README.md", "init\nmore\n", cwd=self.wt)
        head = self.repo.commit("docs", cwd=self.wt)
        r = self.run_step("verify-gate", control_check=self.ok_check)
        self.assertEqual(self.checked, head, "the control-file check runs on the HEAD the gate judges")
        self.assertEqual(r.outcome["status"], "done", self.log("verify-gate"))
        self.assertNotIn("gate-tree", self.worktrees(), "the temp tree is thrown away")
        self.assertTrue(r.end_tree["clean"])

    def test_deleted_test_is_blocked_by_the_real_gate(self):
        self.repo.git("rm", "-q", "tests/test_a.py", cwd=self.wt)
        self.repo.commit("drop the test", cwd=self.wt)
        r = self.run_step("verify-gate", control_check=self.ok_check)
        self.assertEqual(r.run["exit_code"], 1, self.log("verify-gate"))
        self.assertIn("tests/test_a.py", self.log("verify-gate"))
        self.assertEqual(r.outcome["detail"], codes.CheckFailedReason.RUN_NONZERO.value)
        self.assertIsNone(r.run["rerun"])
        self.assertTrue(r.end_tree["clean"], "the gate wrote nothing into the Issue worktree")
        self.assertNotIn("gate-tree", self.worktrees())

    def test_the_issue_allowance_reaches_the_gate(self):
        """1.1.5 (jli #283): the Issue's allowance reaches the gate verify-gate runs, as it reaches the role sessions'
        hook — an assertion removal in that base test file is the gate's engine-allowance line (left out of INV2),
        for that path only (below the gate's drop threshold here, so the run passes either way)."""
        self.repo.write("tests/test_a.py", "def test_a():\n    assert 1 == 1\n", cwd=self.wt)
        self.repo.commit("drop a duplicated assertion", cwd=self.wt)
        for attempt, allowed, said in ((1, (), False), (2, ("tests/test_b.py",), False), (3, ("tests/test_a.py",), True)):
            with self.subTest(allowed=allowed):
                r = self.run_step("verify-gate", attempt=attempt, control_check=self.ok_check,
                                  allowed_test_changes=allowed)
                log = self.log("verify-gate", attempt=attempt)
                self.assertEqual(r.outcome["status"], "done", log)
                self.assertEqual("engine allowance" in log, said, log)

    def test_writes_are_narrowed_to_the_temp_tree(self):
        self.run_step("verify-gate", control_check=self.ok_check)
        with open(os.path.join(self.attempt_dir("verify-gate"), "srt.json"), encoding="utf-8") as f:
            srt = json.load(f)
        tmp = self.paths("verify-gate")["run_tmp"]
        aw = srt["filesystem"]["allowWrite"]
        self.assertEqual(len(aw), 3, aw)
        self.assertTrue(all(p.startswith(tmp + "/") or "/worktrees/gate-tree" in p for p in aw), aw)
        self.assertNotIn(self.wt, aw)
        self.assertNotIn(self.cache, aw)

    def test_control_check_is_required_and_decides(self):
        with self.assertRaises(runner.RunnerError):
            self.run_step("verify-gate")
        r = self.run_step("verify-gate", attempt=2,
                          control_check=lambda h: {"ok": False, "changed": [".claude/x.md"]})
        self.assertIsNone(r.run)
        self.assertEqual(r.outcome["stop"], codes.StopReason.CONTROL_FILE.value)
        self.assertEqual(r.control_files, {"ok": False, "changed": [".claude/x.md"]})
        self.assertFalse(os.path.exists(os.path.join(self.attempt_dir("verify-gate", 2), "run.log")))


class OutputThroughAPipe(Base):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_node_starts_although_the_log_is_in_the_read_denied_records(self):
        # P3-Z base-green finding: with stdout = a file in the (read-denied) engine records, node
        # cannot fstat its stdio under srt and aborts at start-up; the runner pipes the output
        r = self.run_step("node")
        self.assertEqual(r.run["exit_code"], 0, self.log("node"))
        self.assertIn("node-ok", self.log("node"))


# A stand-in for srt that does what srt (node) does once it has handled a sandbox event: it turns its own
# stdout — the open file description it shares with the command — non-blocking, then runs the command.
_NONBLOCKING_SRT = r"""
import os, subprocess, sys
os.set_blocking(1, False)
os.set_blocking(2, False)
cmd = sys.argv[sys.argv.index("-c") + 1]
sys.exit(subprocess.run(["/bin/sh", "-c", cmd]).returncode)
"""

BIG_BYTES = 5_000_000
BIG_CMD = f"head -c {BIG_BYTES} /dev/zero | tr '\\0' x && echo big-done"


class OutputNotOnSrtsPipe(Base):
    """1.1.7 (word_app #1621 / #1622, base-red that was not): srt turned the output pipe it shares with the command
    non-blocking (after a network block), the command's large write met a full pipe with EAGAIN and the flutter tool
    died (exit 255) on the base and the Issue tree alike. The command's output now goes to a plain file in its run
    tmp (the `-c` string's `exec >file 2>&1`), which the engine appends to the log after the run."""

    def slow_copier(self, late_s):
        real = runner._copy_pipe

        def late(*a, **kw):
            time.sleep(late_s)              # the engine reads late: the pipe fills while the command writes
            return real(*a, **kw)
        return mock.patch.object(runner, "_copy_pipe", late)

    def run_big(self, srt_bin, cmd=BIG_CMD, label="big", late_s=1.5):
        raw = json.loads(json.dumps(CONFIG))
        paths = runner._with_dirs(self.paths(label), self.ctx)
        inp = runner._run_input(raw, label, 1, ISSUE, paths, cmd, 120)
        with self.slow_copier(late_s):
            r = runner.run_named(inp, self.attempt_dir(label), self.base_env, srt_bin, 120)
        with open(r.log_file, "rb") as f:
            return r, f.read(), paths

    def test_a_non_blocking_srt_pipe_loses_no_output(self):
        fake = os.path.join(self.root, "fake-srt")
        with open(fake, "w") as f:
            f.write(f"#!{sys.executable} -I\n" + _NONBLOCKING_SRT)
        os.chmod(fake, 0o755)
        r, log, paths = self.run_big(fake)
        self.assertEqual((r.exit_code, r.timed_out), (0, False), log[-2000:])
        self.assertEqual(log.count(b"x"), BIG_BYTES)
        self.assertTrue(log.endswith(b"big-done\n"), log[-200:])
        self.assertNotIn(runner.OUTPUT_FILE_PREFIX, " ".join(os.listdir(paths["run_tmp"])),
                         "the output file is removed once it is in the log")

    def test_real_srt_after_a_network_block(self):
        """The coordinator's measurement (srt 0.0.83): a blocked connection first, then a large write."""
        if not shutil.which("curl"):
            self.skipTest("curl is not installed")
        cmd = "curl -s -m 3 https://example.com >/dev/null; sleep 2; " + BIG_CMD
        r, log, _ = self.run_big(SRT, cmd=cmd, label="big-srt", late_s=8)
        self.assertEqual((r.exit_code, r.timed_out), (0, False), log[-2000:])
        self.assertEqual(log.count(b"x"), BIG_BYTES)
        self.assertIn(b"big-done\n", log)

    def test_the_exit_code_and_a_timeout_stay_the_commands(self):
        r = self.run_step("red")
        self.assertEqual(r.run["exit_code"], 3)
        self.assertTrue(self.log("red").endswith("boom\n"), self.log("red"))
        raw = json.loads(json.dumps(CONFIG))
        paths = runner._with_dirs(self.paths("limit"), self.ctx)
        # 1.5.9: SHORT_S, not 2 s — the echo must come before the limit, after srt's start (1.8-2.1 s at load 40-77)
        inp = runner._run_input(raw, "limit", 1, ISSUE, paths, "echo before-the-limit; sleep 30", SHORT_S)
        r = runner.run_named(inp, self.attempt_dir("limit"), self.base_env, SRT, SHORT_S)
        self.assertEqual((r.exit_code, r.timed_out), (None, True))
        with open(r.log_file, encoding="utf-8") as f:
            self.assertIn("before-the-limit\n", f.read(), "a timed-out command's output reaches the log")
        self.assertEqual([n for n in os.listdir(paths["run_tmp"]) if n.startswith(runner.OUTPUT_FILE_PREFIX)], [])

    def test_a_command_that_removes_its_output_file_keeps_its_log(self):
        raw = json.loads(json.dumps(CONFIG))
        paths = runner._with_dirs(self.paths("rm"), self.ctx)
        cmd = f"echo before; rm -f \"$TMPDIR\"/{runner.OUTPUT_FILE_PREFIX}*; echo after"
        r = runner.run_named(runner._run_input(raw, "rm", 1, ISSUE, paths, cmd, 60), self.attempt_dir("rm"),
                             self.base_env, SRT, 60)
        with open(r.log_file, encoding="utf-8") as f:
            self.assertEqual(f.read(), "before\nafter\n")

    def test_an_output_file_that_cannot_be_opened_is_red(self):
        p = subprocess.run(["/bin/sh", "-c", runner.output_to_file("echo ran", "/nonexistent-gld/out.log")],
                           capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertNotIn("ran", p.stdout)


class ControlFilesInRuns(Base):
    """P3-Z decision 6, real srt: the run's deny is per folder git does not ignore."""

    def test_gitignored_agents_md_may_be_unpacked(self):
        r = self.run_step("unpack")
        self.assertEqual(r.outcome["status"], "done", self.log("unpack"))
        self.assertTrue(os.path.isfile(os.path.join(self.wt, "node_modules", "x", "AGENTS.md")))
        self.assertTrue(r.end_tree["clean"])

    def test_tracked_agents_md_is_refused(self):
        r = self.run_step("tracked-agents")
        self.assertNotEqual(r.run["exit_code"], 0, self.log("tracked-agents"))
        with open(os.path.join(self.wt, "pkg", "AGENTS.md")) as f:
            self.assertEqual(f.read(), "pkg rules\n")

    def test_new_claude_md_in_a_tracked_folder_is_refused(self):
        r = self.run_step("new-agents")
        self.assertNotEqual(r.run["exit_code"], 0, self.log("new-agents"))
        self.assertFalse(os.path.exists(os.path.join(self.wt, "CLAUDE.md")))

    def test_rendered_denies_name_the_tracked_folders(self):
        self.run_step("green")
        with open(os.path.join(self.attempt_dir("green"), "srt.json"), encoding="utf-8") as f:
            deny = json.load(f)["filesystem"]["denyWrite"]
        for d in (self.wt, self.wt + "/pkg", self.wt + "/tests"):
            self.assertIn(d + "/AGENTS.md", deny)
            self.assertIn(d + "/CLAUDE.md", deny)
        self.assertNotIn(self.wt + "/**/AGENTS.md", deny)
        self.assertIn(self.wt + "/**/.claude", deny)                  # .claude stays denied everywhere
        self.assertIn(self.repo.path + "/**/AGENTS.md", deny)         # the main checkout keeps the glob


class ToolchainPrepare(Base):
    """P3-Z decision 4: outside srt only a file copy from a trusted source; commands run in srt."""

    def setUp(self):
        super().setUp()
        self.src = self.root + "/sdk-src"
        os.makedirs(self.src + "/bin")
        os.makedirs(self.src + "/lib/deep")
        self._w(self.src + "/bin/tool", "#!/bin/sh\necho tool-ran > \"$TMPDIR/tool-ran\"\n", 0o755)
        self._w(self.src + "/lib/a.txt", "a\n")
        self._w(self.src + "/lib/deep/b.txt", "b\n")
        os.symlink("lib/a.txt", self.src + "/link")
        self.elsewhere = self.root + "/elsewhere"
        os.makedirs(self.elsewhere)
        self._w(self.elsewhere + "/keep.txt", "keep\n")
        # the temp-area rule would refuse a source under /tmp (this test's root): lifted for the test
        patcher = mock.patch.object(repoconfig, "TEMP_AREAS", ())
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def _w(path, text, mode=0o644):
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, mode)

    def cfg(self, entries):
        raw = json.loads(json.dumps(CONFIG))
        raw["toolchain_prepare"] = entries
        raw["cache_env"]["GLD_SDK"] = "{cache}/sdk"
        return repoconfig.RepoConfig(raw)

    def prepare(self, cfg, attempt=1, others_running=None):
        return runner.toolchain_prepare(self.ctx, cfg, self.base_env, SRT, paths=self.paths("prep", attempt),
                                        attempt_dir=self.attempt_dir("prep", attempt), step_id="prep",
                                        attempt=attempt, issue=ISSUE, others_running=others_running)

    def tree(self, root):
        out = {}
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            for n in dirnames + filenames:
                full = os.path.join(dirpath, n)
                rel = os.path.relpath(full, root)
                if os.path.islink(full):
                    out[rel] = ("link", os.readlink(full))
                elif os.path.isdir(full):
                    out[rel] = ("dir", None)
                else:
                    with open(full, "rb") as f:
                        out[rel] = ("file", f.read(), os.stat(full).st_mode & 0o777)
        return out

    def test_copy_then_command_in_srt_and_nothing_runs_outside(self):
        cfg = self.cfg([{"name": "sdk", "sync": {"from": ["/nonexistent-sdk", self.src], "to": "sdk"}},
                        {"name": "precache", "cmd": "\"$GLD_SDK/bin/tool\""}])
        spawned = []
        real_popen = subprocess.Popen

        def spy(argv, *a, **kw):
            spawned.append(list(argv))
            return real_popen(argv, *a, **kw)
        with mock.patch.object(subprocess, "Popen", spy):
            got = self.prepare(cfg)
        self.assertEqual([(r["name"], r["kind"], r["ok"]) for r in got], [("sdk", "sync", True), ("precache", "cmd", True)])
        self.assertEqual(self.tree(self.cache + "/sdk"), self.tree(self.src))
        self.assertTrue(os.path.isfile(self.paths("prep")["run_tmp"] + "/tool-ran"), "the command ran (inside srt)")
        for argv in spawned:                     # only git (the engine's) and srt; never a cache file
            self.assertIn(os.path.basename(argv[0]), ("git", "srt"), argv)
            self.assertFalse(any(str(x).startswith(self.cache) for x in argv[:1]), argv)
        self.assertEqual([a[0] for a in spawned if os.path.basename(a[0]) == "srt"], [SRT])

    def test_a_tampered_copy_is_restored_before_anything_runs(self):
        cfg = self.cfg([{"name": "sdk", "sync": {"from": [self.src], "to": "sdk"}},
                        {"name": "precache", "cmd": "\"$GLD_SDK/bin/tool\""}])
        self.prepare(cfg)
        dst = self.cache + "/sdk"
        # an earlier Issue's role / run (the cache is writable for them) plants things
        self._w(dst + "/bin/tool", "#!/bin/sh\ntouch " + self.root + "/planted\n", 0o755)
        self._w(dst + "/extra.sh", "#!/bin/sh\n", 0o755)
        os.unlink(dst + "/link")
        os.symlink(self.elsewhere + "/keep.txt", dst + "/link")
        shutil.rmtree(dst + "/lib")
        os.symlink(self.elsewhere, dst + "/lib")                       # a folder swapped for a link
        os.chmod(dst + "/bin", 0o555)
        got = self.prepare(cfg, attempt=2)
        self.assertTrue(all(r["ok"] for r in got), got)
        self.assertEqual(self.tree(dst), self.tree(self.src))
        self.assertFalse(os.path.exists(self.root + "/planted"), "the planted binary never ran")
        self.assertEqual(self.tree(self.elsewhere), {"keep.txt": ("file", b"keep\n", 0o644)}, "links were not followed")

    def test_d2_a_copy_in_use_is_never_changed_in_place(self):
        """1.0.4 (D2): a changed source makes a new copy renamed into place; the old one is set aside while
        another engine of the repository runs, and removed by a later sync once none does."""
        cfg = self.cfg([{"name": "sdk", "sync": {"from": [self.src], "to": "sdk"}}])
        dst = self.cache + "/sdk"
        self.prepare(cfg)
        ino = os.stat(dst + "/bin/tool").st_ino
        same_ino = os.stat(dst + "/lib/a.txt").st_ino
        got = self.prepare(cfg, attempt=2)                                     # unchanged: nothing is made
        self.assertIn("written 0", got[0]["note"])
        self.assertEqual(os.stat(dst + "/bin/tool").st_ino, ino)
        self.assertEqual(os.listdir(self.cache), ["sdk"])
        self._w(self.src + "/bin/tool", "#!/bin/sh\necho v2\n", 0o755)
        got = self.prepare(cfg, attempt=3, others_running=lambda: True)
        self.assertTrue(got[0]["ok"], got)
        self.assertIn("kept 1", got[0]["note"])
        self.assertEqual(self.tree(dst), self.tree(self.src))
        self.assertNotEqual(os.stat(dst + "/bin/tool").st_ino, ino, "a new file, not the one in use rewritten")
        self.assertEqual(os.stat(dst + "/lib/a.txt").st_ino, same_ino, "an unchanged file is linked, not copied")
        old = [n for n in os.listdir(self.cache) if n.startswith("sdk" + runner.SYNC_OLD)]
        self.assertEqual(len(old), 1)
        with open(os.path.join(self.cache, old[0], "bin/tool")) as f:
            self.assertIn("tool-ran", f.read(), "the engine running from the old copy keeps it")
        got = self.prepare(cfg, attempt=4)                                     # not asked: kept
        self.assertIn("kept 1", got[0]["note"])
        got = self.prepare(cfg, attempt=5, others_running=lambda: False)       # no other engine: cleared
        self.assertIn("cleared 1", got[0]["note"])
        self.assertEqual(os.listdir(self.cache), ["sdk"])
        self.assertEqual(self.tree(dst), self.tree(self.src))

    @unittest.skipUnless(sys.platform == "darwin" and runner._fclonefileat(), "APFS clones: macOS")
    def test_e2_an_apfs_clone_is_made_and_writing_it_never_reaches_the_source(self):
        """1.5.6 E2 (omc: the 4.1G SDK copied byte by byte per repository): a file of a new copy is an APFS clone —
        copy-on-write, so a role writing the cache copy never changes the source (a hard link would)."""
        os.chmod(self.src + "/bin/tool", 0o4755)
        cfg = self.cfg([{"name": "sdk", "sync": {"from": [self.src], "to": "sdk"}}])
        got = self.prepare(cfg)
        self.assertIn("cloned 3", got[0]["note"], "bin/tool, lib/a.txt, lib/deep/b.txt — the link stays a link")
        dst = self.cache + "/sdk"
        self.assertEqual(os.stat(dst + "/bin/tool").st_mode & 0o7777, 0o755, "never setuid")
        self.assertNotEqual(os.stat(dst + "/lib/a.txt").st_ino, os.stat(self.src + "/lib/a.txt").st_ino)
        with open(dst + "/lib/a.txt", "a") as f:
            f.write("planted\n")
        with open(self.src + "/lib/a.txt") as f:
            self.assertEqual(f.read(), "a\n", "copy-on-write: the source is untouched")
        got = self.prepare(cfg, attempt=2, others_running=lambda: False)
        self.assertIn("cloned 1", got[0]["note"], "only the changed file is made again; the rest are linked")
        os.chmod(self.src + "/bin/tool", 0o755)
        self.assertEqual(self.tree(dst), self.tree(self.src))

    def test_e2_without_a_clone_the_bytes_are_copied(self):
        """Not APFS, another volume (EXDEV) or no clone call: a byte copy, as before — asked once per copy."""
        import ctypes
        import errno as errno_mod
        calls = []

        def refuse(err):
            def fn(fs, at, dst, flags):
                calls.append(dst)
                ctypes.set_errno(err)
                return -1
            return fn
        cfg = self.cfg([{"name": "sdk", "sync": {"from": [self.src], "to": "sdk"}}])
        for n, fn in enumerate((refuse(errno_mod.EXDEV), refuse(errno_mod.ENOTSUP), None)):
            with self.subTest(n=n), mock.patch.object(runner, "_fclonefileat", lambda: fn):
                calls.clear()
                shutil.rmtree(self.cache + "/sdk", ignore_errors=True)
                got = self.prepare(cfg, attempt=n + 1, others_running=lambda: False)
                self.assertTrue(got[0]["ok"], got)
                self.assertNotIn("cloned", got[0]["note"])
                self.assertEqual(self.tree(self.cache + "/sdk"), self.tree(self.src))
                self.assertEqual(len(calls), 1 if fn else 0, "an error that holds for every file is not asked again")

    def test_d2_other_engines_are_the_live_issue_locks_of_the_repository(self):
        import types
        from gxengine import driver, lifecycle
        repo = os.path.join(self.records, "acme", "repo")
        env = types.SimpleNamespace(paths=types.SimpleNamespace(issue_dir=os.path.join(repo, str(ISSUE))))
        self.assertFalse(driver._other_engines_running(env))
        lock = os.path.join(repo, "77", "lock")
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        mine = {"pid": os.getpid(), "started": lifecycle.process_start(os.getpid()), "issue": 77}
        with open(lock, "w") as f:
            json.dump(mine, f)
        self.assertFalse(driver._other_engines_running(env), "this engine's own lock")
        other = {"pid": os.getppid(), "started": lifecycle.process_start(os.getppid()), "issue": 77}
        with open(lock, "w") as f:
            json.dump(other, f)
        self.assertTrue(driver._other_engines_running(env))
        self.assertEqual([h["issue"] for h in lifecycle.live_issue_engines(repo, exclude_pid=os.getpid())], [77])
        os.unlink(lock)
        os.symlink("/nonexistent", lock)                                       # unreadable: counts as live
        self.assertTrue(driver._other_engines_running(env))

    def test_a_command_is_confined_and_stops_the_rest(self):
        cfg = self.cfg([{"name": "escape", "cmd": f"touch {self.root}/outside"},
                        {"name": "never", "cmd": f"touch {self.cache}/never"}])
        got = self.prepare(cfg)
        self.assertEqual([(r["name"], r["ok"]) for r in got], [("escape", False)])
        self.assertFalse(os.path.exists(self.root + "/outside"), "srt refused the write outside the run boundary")
        self.assertFalse(os.path.exists(self.cache + "/never"))

    def test_sources_inside_writable_folders_or_missing(self):
        for src in (self.cache, self.wt + "/tests", self.eng, self.records):
            with self.subTest(src=src), self.assertRaises(runner.RunnerError):
                self.prepare(self.cfg([{"name": "sdk", "sync": {"from": [src], "to": "sdk"}}]))
        got = self.prepare(self.cfg([{"name": "sdk", "sync": {"from": ["/nonexistent-a", "/nonexistent-b"], "to": "sdk"}}]))
        self.assertEqual([(r["name"], r["ok"]) for r in got], [("sdk", False)])
        self.assertIn("no source folder", got[0]["note"])


# The group leader forks a child that leaves the run's process group (setsid) and keeps the
# output pipe open until `stop` exists (bounded at 60 s). The leader waits until the child has
# left the group and written its line, then ends (argv[3] = "exit") or sleeps past the time
# limit ("sleep"). No machine-wide process search: the child's pid comes back in a file.
_ESCAPE = r"""
import os, sys, time
stop, pid_file, mode = sys.argv[1], sys.argv[2], sys.argv[3]
os.write(1, b"leader-out\n")
r, w = os.pipe()
if os.fork() == 0:
    os.close(r)
    os.setsid()
    os.write(1, b"escaped-before-cut\n")
    with open(pid_file, "w") as f:
        f.write(str(os.getpid()))
    os.write(w, b"x")
    os.close(w)
    end = time.monotonic() + 60
    while time.monotonic() < end and not os.path.exists(stop):
        time.sleep(0.05)
    os._exit(0)
os.close(w)
os.read(r, 1)
if mode == "sleep":
    time.sleep(30)
os._exit(0)
"""


class OutputPipeHeldOutsideTheGroup(unittest.TestCase):
    """Q5 measured, Q6 fixed: a process outside the run's group that holds the output pipe
    no longer keeps `_spawn_group` waiting past DRAIN_S; the log keeps what was read and is
    marked as cut."""

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="gx-drain-"))
        self.stop = os.path.join(self.dir, "stop")
        self.pid_file = os.path.join(self.dir, "escaped.pid")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.addCleanup(lambda: open(self.stop, "w").close())   # lets the escaped child end

    def spawn(self, mode, timeout_s=30):
        argv = [sys.executable, "-I", "-B", "-c", _ESCAPE, self.stop, self.pid_file, mode]
        log = os.path.join(self.dir, "run.log")
        with mock.patch.object(runner, "DRAIN_S", 0.5):
            t = time.monotonic()
            rc, timed_out, secs = runner._spawn_group(argv, self.dir, dict(os.environ), timeout_s, log, self.dir)
            elapsed = time.monotonic() - t
        with open(log, "rb") as f:
            return rc, timed_out, elapsed, f.read().decode()

    def assert_escaped_child_still_running(self):
        with open(self.pid_file) as f:
            pid = int(f.read())
        os.kill(pid, 0)          # still alive (it waits for `stop`): the pipe really was held open

    def assert_cut_log(self, text):
        mark = runner.OUTPUT_CUT_MARK.format(s=0.5)
        self.assertIn("leader-out\n", text)
        self.assertIn("escaped-before-cut\n", text)
        self.assertTrue(text.endswith(mark), text)
        self.assertEqual(text.count(mark), 1)

    def test_returns_after_drain_when_the_leader_exits(self):
        rc, timed_out, elapsed, text = self.spawn("exit")
        self.assertEqual((rc, timed_out), (0, False))
        self.assertLess(elapsed, 8.0, "waited for the escaped child instead of DRAIN_S")
        self.assert_escaped_child_still_running()
        self.assert_cut_log(text)

    def test_returns_after_the_time_limit_and_drain(self):
        # 1.5.9: 5 s, not 1 — the leader's start, its output and the escaped child's must come before the limit
        rc, timed_out, elapsed, text = self.spawn("sleep", timeout_s=5)
        self.assertEqual((rc, timed_out), (None, True))
        self.assertLess(elapsed, 13.0, "waited for the escaped child instead of the limit + DRAIN_S")
        self.assert_escaped_child_still_running()
        self.assert_cut_log(text)

    def test_a_closed_pipe_leaves_the_log_unmarked(self):
        argv = [sys.executable, "-I", "-c", "import sys; sys.stdout.write('a\\n'); sys.stderr.write('b\\n')"]
        log = os.path.join(self.dir, "run.log")
        rc, timed_out, _ = runner._spawn_group(argv, self.dir, dict(os.environ), 30, log, self.dir)
        self.assertEqual((rc, timed_out), (0, False))
        with open(log) as f:
            self.assertEqual(sorted(f.read().splitlines()), ["a", "b"])


HOLDER = ("import fcntl, os, sys\n"
          "fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)\n"
          "fcntl.flock(fd, fcntl.LOCK_EX)\n"
          "print('held', flush=True)\n"
          "sys.stdin.read()\n")


class SrtNotStarted(Base):
    """1.5.6 B: srt that ends before it starts the command — `Error: Shell 'bash' not found in PATH` (srt 0.0.83's
    `which` has 1 s; 12 test processes at once met it in 3–4 of 12) — is started again, never read as the command's
    exit 1. Here an srt in front of the real one ends so its first `fails` starts."""

    def setUp(self):
        super().setUp()
        self.count = os.path.join(self.eng, "srt-starts")
        self.patch = mock.patch.object(runner, "SRT_START_RETRY_S", 0.01)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def front(self, fails, line="Error: Shell 'bash' not found in PATH"):
        path = os.path.join(self.eng, "srt-front")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"#!/bin/sh\nn=$(cat {shlex.quote(self.count)} 2>/dev/null || echo 0); n=$((n+1))\n"
                    f"echo $n > {shlex.quote(self.count)}\n"
                    f"if [ $n -le {fails} ]; then echo {shlex.quote(line)} >&2; exit 1; fi\n"
                    f"exec {shlex.quote(SRT)} \"$@\"\n")
        os.chmod(path, 0o755)
        return path

    def run_with(self, srt, name):
        cfg = repoconfig.RepoConfig(json.loads(json.dumps(CONFIG)))
        return runner.run_step(self.ctx, cfg, self.procedure, self.procedure.step(name), self.attempt_dir(name),
                               self.base_env, srt, PLUGIN_ROOT, issue=ISSUE, attempt=1, paths=self.paths(name, 1))

    def starts(self):
        with open(self.count, encoding="utf-8") as f:
            return int(f.read())

    def test_a_start_that_did_not_start_the_command_is_started_again(self):
        r = self.run_with(self.front(1), "green")
        self.assertEqual(r.outcome, {"status": "done", "code": None, "detail": None, "stop": None})
        self.assertEqual(r.run["exit_code"], 0)
        self.assertEqual(self.starts(), 2)
        with open(os.path.join(self.attempt_dir("green"), "run.log.srt-not-started-1"), encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), "Error: Shell 'bash' not found in PATH")
        self.assertIn("srt ended before it started the command 1 time(s) (Error: Shell 'bash' not found in PATH) — "
                      "started again", self.log("green"))

    def test_a_red_command_is_red_once(self):
        """A command that ran and failed is never started again by this (its own output, or its exit, differs)."""
        r = self.run_with(self.front(0), "only-here")
        self.assertEqual(r.run["exit_code"], 1)
        logs = sorted(f for f in os.listdir(self.attempt_dir("only-here")) if f.endswith(".log"))
        self.assertEqual(logs, ["run-base-setup.log", "run-base.log", "run-rerun.log", "run.log"])
        self.assertEqual(self.starts(), len(logs), "one start of srt per run — nothing more")
        self.assertFalse([f for f in os.listdir(self.attempt_dir("only-here")) if "srt-not-started" in f])

    def test_a_spawn_failure_is_such_an_end_too(self):
        r = self.run_with(self.front(2, "Failed to execute command: spawn /bin/sh EAGAIN"), "green")
        self.assertEqual(r.run["exit_code"], 0)
        self.assertEqual(self.starts(), 3)

    def test_never_started_is_an_infra_stop_not_a_red_run(self):
        """1.5.7 E P8: SrtNotStarted (a RunnerError — every RunnerError catch still takes it) carries the outside
        transient kind `srt`: the driver's catch-all stops it infra-stop, not engine-error."""
        with self.assertRaises(runner.SrtNotStarted) as cm:
            self.run_with(self.front(9), "green")
        self.assertIsInstance(cm.exception, runner.RunnerError)
        self.assertEqual(cm.exception.outside_transient, "srt")
        self.assertIn(f"srt ended before it started the command, {runner.SRT_START_TRIES} times "
                      "(Error: Shell 'bash' not found in PATH)", str(cm.exception))
        self.assertEqual(self.starts(), runner.SRT_START_TRIES)
        self.assertEqual(sorted(f for f in os.listdir(self.attempt_dir("green")) if "srt-not-started" in f),
                         [f"run.log.srt-not-started-{n}" for n in range(1, runner.SRT_START_TRIES + 1)])

    def test_the_line_alone(self):
        for text, want in (("Error: Shell 'bash' not found in PATH", True),
                           ("Failed to execute command: spawn /bin/sh EAGAIN", True),
                           ("Error: Shell 'bash' not found in PATH\nsomething else", False),
                           ("Error: listen EPERM: operation not permitted 0.0.0.0:3000", False),
                           ("Failed to execute command: boom", False)):
            with self.subTest(text):
                self.assertEqual(bool(runner.SRT_NOT_STARTED.match(text)), want)


class HeavyRuns(Base):
    """Stage 4 (H22, VB6): one repository command at a time on this machine — TH1–TH4."""

    def setUp(self):
        super().setUp()
        self.lock = os.path.join(self.eng, "heavy-run.lock")
        self.done = []

    def hold(self):
        """Another engine's process that holds the lock until its stdin closes."""
        p = subprocess.Popen([sys.executable, "-I", "-B", "-c", HOLDER, self.lock], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(self.end, p)
        self.assertEqual(p.stdout.readline(), "held\n")
        return p

    def end(self, p, kill=False):
        if p.poll() is None and kill:
            p.kill()
        if not p.stdin.closed:
            p.stdin.close()
        p.wait()
        p.stdout.close()

    def start(self, name, **kw):
        out = []
        th = threading.Thread(target=lambda: out.append(self.run_step(name, heavy_lock=self.lock, stage=4, **kw)))
        th.start()
        self.addCleanup(th.join)
        return th, out

    def waiting(self):
        """1.5.6 B: an Event set when the run asks for the lock (runner's flock(LOCK_EX)) — a test holds the lock
        that long AFTER it, not after the thread's start: on a loaded machine the step's own work before the lock
        took more than the 0.7 s / 1.5 s of margin the fixed sleeps left."""
        entered, real, lock = threading.Event(), fcntl.flock, os.stat(self.lock).st_ino   # hold() made the file

        def flock(fd, op):
            if op == fcntl.LOCK_EX and os.fstat(fd).st_ino == lock:      # not a git lock (gitops) on the way
                entered.set()
            return real(fd, op)
        patcher = mock.patch.object(runner.fcntl, "flock", flock)
        patcher.start()
        self.addCleanup(patcher.stop)
        return entered

    def test_th1_a_command_waits_for_the_other_engine(self):
        p = self.hold()
        entered = self.waiting()
        th, out = self.start("green")
        self.assertTrue(entered.wait(300), "the run never asked for the lock")
        time.sleep(1.5)
        self.assertTrue(th.is_alive(), "it must not start while the other engine holds the lock")
        self.assertFalse(os.path.exists(os.path.join(self.attempt_dir("green"), "run.log")))
        self.end(p)
        th.join(60)
        self.assertEqual(out[0].outcome["status"], "done")
        self.assertGreater(out[0].run["queue_wait_s"], 0.8)

    def test_th1_two_commands_never_overlap(self):
        cfg = repoconfig.RepoConfig(json.loads(json.dumps(CONFIG)))
        res = []

        def one(n):
            paths = dict(self.paths("order", n), srt_tmpdir=self.srt_tmp + str(n))
            inp = runner._run_input(cfg.raw, "order", n, ISSUE, runner._with_dirs(paths, self.ctx), COMMANDS["order"]["cmd"], 60)
            res.append(runner.run_named(inp, self.attempt_dir("order", n), self.base_env, SRT, 60, heavy_lock=self.lock))
        ths = [threading.Thread(target=one, args=(n,)) for n in (1, 2, 3)]
        for t in ths:
            t.start()
        for t in ths:
            t.join()
        self.assertEqual([r.exit_code for r in res], [0, 0, 0])
        with open(os.path.join(self.cache, "npm", "order")) as f:
            self.assertEqual(f.read().split(), ["start", "end"] * 3)

    def test_th2_the_wait_is_not_in_the_time_limit(self):
        p = self.hold()
        entered = self.waiting()
        th, out = self.start("slow-limit-quick", config=_ShortLimits(json.loads(json.dumps(CONFIG))))    # limit: SHORT_S
        self.assertTrue(entered.wait(300), "the run never asked for the lock")
        time.sleep(SHORT_S + 1.5)                                   # the wait is longer than the limit
        self.end(p)
        th.join(60)
        self.assertEqual((out[0].outcome["status"], out[0].run["timed_out"]), ("done", False))
        self.assertGreater(out[0].run["queue_wait_s"], SHORT_S)
        self.assertLess(out[0].duration_s, out[0].run["queue_wait_s"], "the duration is the command's own")

    def test_th3_a_dead_holder_frees_the_lock(self):
        p = self.hold()
        th, out = self.start("green")
        time.sleep(0.5)
        self.end(p, kill=True)
        th.join(60)
        self.assertEqual(out[0].outcome["status"], "done")

    def test_th4_a_plugin_check_does_not_wait(self):
        p = self.hold()
        th, out = self.start("ac-format")
        th.join(60)
        self.assertFalse(th.is_alive())
        self.assertIsNotNone(out[0].run)
        self.assertNotIn("queue_wait_s", out[0].run)
        self.assertIsNone(p.poll(), "the other engine still holds the lock")

    def test_the_i8_extras_wait_too_and_every_wait_is_summed(self):
        seen = []
        real = runner.run_named

        def spy(*a, heavy_lock=None, **kw):
            seen.append((kw.get("label", "main"), heavy_lock))
            return real(*a, heavy_lock=heavy_lock, **kw)
        with mock.patch.object(runner, "run_named", spy):
            r = self.run_step("only-here", heavy_lock=self.lock, stage=4)
        self.assertEqual([n for n, _ in seen], ["main", "rerun", "base-setup", "base"])
        self.assertEqual(len({id(q) for _, q in seen}), 1)
        self.assertIsInstance(seen[0][1], runner.HeavyQueue)
        self.assertEqual(r.run["queue_wait_s"], round(seen[0][1].waited, 3))

    def test_without_a_lock_nothing_changes(self):
        r = self.run_step("green")
        self.assertNotIn("queue_wait_s", r.run)
        self.assertFalse(os.path.exists(self.lock))

    def test_a_lock_that_is_no_plain_file_is_refused(self):
        os.symlink(self.root + "/elsewhere.lock", self.lock)
        with self.assertRaises(runner.RunnerError):
            self.run_step("green", heavy_lock=self.lock, stage=4)
        self.assertFalse(os.path.exists(self.root + "/elsewhere.lock"))

    def test_the_toolchain_commands_wait(self):
        raw = json.loads(json.dumps(CONFIG))
        raw["toolchain_prepare"] = [{"name": "warm", "cmd": "true"}]
        p = self.hold()
        out = []
        th = threading.Thread(target=lambda: out.append(runner.toolchain_prepare(
            self.ctx, repoconfig.RepoConfig(raw), self.base_env, SRT, paths=self.paths("prep"), attempt_dir=self.attempt_dir("prep"),
            step_id="prep", attempt=1, issue=ISSUE, heavy_lock=self.lock)))
        th.start()
        time.sleep(1.0)
        self.assertTrue(th.is_alive())
        self.end(p)
        th.join(60)
        self.assertEqual([e["ok"] for e in out[0]], [True])

    def test_t4_a_sync_copy_waits_too(self):
        """1.0.1 T4 (repo-lock §2 #4): another engine of the same repository may be running a command over the same
        cache folder — a `sync` mirror waits for the heavy-run lock, then copies; the waits add up in one queue."""
        src = self.root + "/sdk-src"
        os.makedirs(src + "/bin")
        with open(src + "/bin/tool", "w") as f:
            f.write("tool\n")
        raw = json.loads(json.dumps(CONFIG))
        raw["toolchain_prepare"] = [{"name": "sdk", "sync": {"from": [src], "to": "sdk"}}]
        queue = runner.HeavyQueue(self.lock)
        p = self.hold()
        out = []
        with mock.patch.object(repoconfig, "TEMP_AREAS", ()):          # the source lies under /tmp in a test
            th = threading.Thread(target=lambda: out.append(runner.toolchain_prepare(
                self.ctx, repoconfig.RepoConfig(raw), self.base_env, SRT, paths=self.paths("prep"),
                attempt_dir=self.attempt_dir("prep"), step_id="prep", attempt=1, issue=ISSUE, heavy_lock=queue)))
            th.start()
            time.sleep(1.0)
            self.assertTrue(th.is_alive(), "the copy must not start while the other engine holds the lock")
            self.assertFalse(os.path.exists(os.path.join(self.cache, "sdk", "bin", "tool")))
            self.end(p)
            th.join(60)
        self.assertEqual([(e["kind"], e["ok"]) for e in out[0]], [("sync", True)])
        self.assertTrue(os.path.isfile(os.path.join(self.cache, "sdk", "bin", "tool")))
        self.assertGreater(queue.waited, 0.8)


class Judgment(unittest.TestCase):
    def test_outcome_precedence(self):
        clean, dirty = {"clean": True, "dirty_files": []}, {"clean": False, "dirty_files": ["x"]}
        red = {"exit_code": 1, "timed_out": False}
        run = dict(name="t", exit_code=1, timed_out=False, log_file="run.log", rerun=red, base_run=red)
        self.assertEqual(runner.outcome_of(run, dirty)["stop"], "base-red")
        run["base_run"] = {"exit_code": 0, "timed_out": False}
        self.assertEqual(runner.outcome_of(run, dirty)["detail"], "run-dirty-tree")
        self.assertEqual(runner.outcome_of(run, clean, head_moved=True)["detail"], "run-dirty-tree")
        self.assertEqual(runner.outcome_of(dict(run, timed_out=True, exit_code=None), clean)["detail"], "run-timeout")
        self.assertEqual(runner.outcome_of(run, clean)["detail"], "run-nonzero")
        green = dict(run, exit_code=0, rerun=None, base_run=None)
        self.assertEqual(runner.outcome_of(green, clean)["status"], "done")
        self.assertTrue(runner.is_red({"exit_code": 0, "timed_out": True}))

    def test_outcome_args_build_a_statemachine_outcome(self):
        from gxengine import statemachine
        for o in ({"status": "done", "code": None, "detail": None, "stop": None},
                  {"status": "failed", "code": "check-failed", "detail": "run-timeout", "stop": None},
                  {"status": "needs_human", "code": None, "detail": None, "stop": "base-red"}):
            args, kw = runner.to_outcome_args(o)
            statemachine.Outcome(*args, **kw)


class HeavyWait(unittest.TestCase):
    def test_hold_waits_at_most_wait_s(self):
        """1.5.6 L2 A4: runner.HeavyQueue.hold(wait_s) — HeavyBusy after the wait; free → held at once; no wait_s →
        the old blocking hold."""
        with tempfile.TemporaryDirectory() as tmp:
            q = runner.HeavyQueue(os.path.join(tmp, "heavy-run.lock"))
            with q.hold(wait_s=0.2):
                other = runner.HeavyQueue(q.path)
                with self.assertRaises(runner.HeavyBusy):
                    with other.hold(wait_s=0.2):
                        pass
                self.assertGreaterEqual(other.waited, 0.2)
            with other.hold(wait_s=0.2):
                pass
            with other.hold():
                pass


if __name__ == "__main__":
    unittest.main()
