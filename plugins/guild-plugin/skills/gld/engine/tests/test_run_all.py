"""1.5.6 G1 (B §5 4 · 6): what run_all's summary keeps of a red run — the disk's free space, a full disk said apart,
each red job's FAIL / ERROR blocks. The summary is called on made-up jobs and logs in a temp folder (no test is run)."""

import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_TESTS = os.path.realpath(os.path.join(ENGINE, "..", "..", "..", "tests"))
if PLUGIN_TESTS not in sys.path:
    sys.path.insert(0, PLUGIN_TESTS)
import run_all as RA  # noqa: E402
from tests.helpers.gitrepo import NO_MAINTENANCE_ENV  # noqa: E402

UNITTEST_LOG = """\
..F.E.
======================================================================
FAIL: test_lint_back (tests.test_return_edges.Edges.test_lint_back)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "tests/test_return_edges.py", line 10, in test_lint_back
AssertionError: 'implement' != 'lint'
======================================================================
ERROR: test_tb1 (tests.test_e2e_stage3.BugEndToEnd.test_tb1)
----------------------------------------------------------------------
OSError: [Errno 28] No space left on device: '/tmp/x'
----------------------------------------------------------------------
Ran 6 tests in 3.210s

FAILED (failures=1, errors=1)
"""


class FailureLines(unittest.TestCase):
    def test_unittest_blocks_only(self):
        got = RA.failure_lines(UNITTEST_LOG)
        self.assertEqual(got[0], "FAIL: test_lint_back (tests.test_return_edges.Edges.test_lint_back)")
        self.assertIn("AssertionError: 'implement' != 'lint'", got)
        self.assertIn("ERROR: test_tb1 (tests.test_e2e_stage3.BugEndToEnd.test_tb1)", got)
        self.assertNotIn("..F.E.", got)
        self.assertFalse(any(line.startswith(("=====", "Ran ", "FAILED (")) for line in got), got)

    def test_shell_fail_lines(self):
        log = "  ok    a\n  FAIL  ledger rows — 3 != 4\nledger: 274 passed, 1 failed\n"
        self.assertEqual(RA.failure_lines(log), ["  FAIL  ledger rows — 3 != 4"])

    def test_none_found_the_last_lines(self):
        log = "\n".join(f"line {k}" for k in range(100)) + "\nTraceback …\nKilled\n"
        got = RA.failure_lines(log)
        self.assertEqual(len(got), RA.FAIL_LINES)
        self.assertEqual(got[-1], "Killed")

    def test_at_most_the_limit(self):
        log = "\n".join(f"  FAIL  check {k}" for k in range(50))
        got = RA.failure_lines(log)
        self.assertEqual(len(got), RA.FAIL_LINES + 1)
        self.assertEqual(got[-1], "… 10 more line(s) in the log")


class Disk(unittest.TestCase):
    def test_each_file_system_once_and_missing_left_out(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        line = RA.disk_line([("work folder", tmp), ("again", tmp), ("engine home", None),
                             ("gone", os.path.join(tmp, "nope"))])
        self.assertRegex(line, r"^run_all: disk — \d+\.\d GB free on " + tmp + r" \(work folder\)$")

    def test_full_disk(self):
        self.assertIn("[Errno 28] No space left on device", RA.full_disk(UNITTEST_LOG))
        self.assertIsNone(RA.full_disk("FAIL: test_x\nAssertionError: 1 != 2\n"))
        self.assertEqual(RA.full_disk("git: fatal: write error: ENOSPC\n"), "git: fatal: write error: ENOSPC")


class Summary(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.work, True)

    def job(self, name, kind, rc, log, result=None):
        path = os.path.join(self.work, name + ".log")
        with open(path, "w") as f:
            f.write(log)
        j = {"name": name, "kind": kind, "rc": rc, "secs": 1.0, "log": path}
        if kind == "engine":
            j["out"] = os.path.join(self.work, name + ".json")
            if result is not None:
                with open(j["out"], "w") as f:
                    json.dump(result, f)
        return j

    def summary(self, done, expected=None):
        a = type("A", (), {"modules": None, "save_times": False, "keep": True})()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = RA.summary(a, self.work, {}, expected, done, 10.0)
        return rc, out.getvalue()

    def result(self, failures=0, errors=0, run=6):
        return {"tests_run": run, "skipped": 0, "failures": failures, "errors": errors, "unexpected_successes": 0,
                "failed_ids": [], "class_seconds": {}}

    def test_a_red_run_keeps_disk_enospc_and_the_blocks(self):
        done = [self.job("engine-0", "engine", 1, UNITTEST_LOG, self.result(1, 1)),
                self.job("engine-1", "engine", 0, "......\nOK\n", self.result()),
                self.job("ledger_test", "shell", 1, "  FAIL  ledger rows — 3 != 4\nledger: PASS=274 FAIL=1\n")]
        rc, out = self.summary(done, expected=12)
        self.assertEqual(rc, 1)
        self.assertRegex(out, r"\nrun_all: disk — \d+\.\d GB free on ")
        self.assertIn("run_all: ENOSPC — a full disk in the log of engine-0 (free disk space", out)
        self.assertIn("  engine-0: OSError: [Errno 28] No space left on device: '/tmp/x'", out)
        self.assertIn("--- engine-0 [ENOSPC]\n  FAIL: test_lint_back (tests.test_return_edges.Edges.test_lint_back)",
                      out)
        self.assertIn("--- ledger_test\n    FAIL  ledger rows — 3 != 4", out)
        self.assertNotIn("--- engine-1", out)

    def test_a_shard_without_its_result_file_shows_its_last_lines(self):
        done = [self.job("engine-2", "engine", -9, "....\nFatal Python error: Segmentation fault\n")]
        rc, out = self.summary(done, expected=4)
        self.assertEqual(rc, 1)
        self.assertIn("--- engine-2\n  ....\n  Fatal Python error: Segmentation fault", out)
        self.assertNotIn("ENOSPC", out)

    def test_a_green_run_has_no_failure_section(self):
        rc, out = self.summary([self.job("engine-0", "engine", 0, "OK\n", self.result())], expected=6)
        self.assertEqual(rc, 0)
        self.assertNotIn("failures (", out)
        self.assertNotIn("run_all: disk", out)


class GreenRecord(unittest.TestCase):
    """1.5.6 G1 N5: the record promote.py ship looks for — a whole green run of a clean tree at its commit only."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "plugin")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.root)
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", **NO_MAINTENANCE_ENV)
        self.git = lambda *a: subprocess.run(["git", "-C", self.root, *a], check=True, capture_output=True, env=env)
        self.git("init", "-q")
        with open(os.path.join(self.root, "a.md"), "w") as f:
            f.write("a\n")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "a")
        self.state = RA.source_state(self.root)

    def args(self, **kw):
        return type("A", (), dict({"only": None, "modules": None, "shell_tests": None}, **kw))()

    def test_a_whole_green_run_of_a_clean_tree(self):
        rev, dirty = self.state
        self.assertFalse(dirty)
        path, why = RA.green_record(self.args(), True, self.state, 5727, 3600.4, self.home, self.root)
        self.assertIsNone(why)
        self.assertEqual(path, os.path.join(self.home, "run-all", f"green-{rev}.json"))
        with open(path) as f:
            rec = json.load(f)
        self.assertEqual({k: rec[k] for k in ("commit", "ok", "full", "dirty", "tests", "wall_s", "plugin")},
                         {"commit": rev, "ok": True, "full": True, "dirty": False, "tests": 5727, "wall_s": 3600,
                          "plugin": self.root})

    def test_none_for_red_partial_dirty_or_moved(self):
        self.assertEqual(RA.green_record(self.args(), False, self.state, 1, 1, self.home, self.root), (None, "red"))
        for kw in ({"only": "engine"}, {"modules": "tests.test_paths"}, {"shell_tests": ""}):
            self.assertEqual(RA.green_record(self.args(**kw), True, self.state, 1, 1, self.home, self.root)[1],
                             "a part of the suite (--only / affected)", kw)
        with open(os.path.join(self.root, "a.md"), "a") as f:
            f.write("edit\n")
        dirty = RA.source_state(self.root)
        self.assertTrue(dirty[1])
        self.assertIn("uncommitted changes", RA.green_record(self.args(), True, dirty, 1, 1, self.home, self.root)[1])
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-am", "b")
        self.assertEqual(RA.green_record(self.args(), True, self.state, 1, 1, self.home, self.root),
                         (None, "HEAD moved during the run"))
        self.assertFalse(os.path.exists(os.path.join(self.home, "run-all")))


class NoDetachedGitMaintenance(unittest.TestCase):
    """1.5.6 run_all-3: a detached `git maintenance run --auto` (started by every commit, git 2.54) outlived a test and
    wrote into the repository its tearDown was removing — off for run_all's jobs and for the engine's own git calls."""

    def test_a_job_has_maintenance_auto_off(self):
        with tempfile.TemporaryDirectory() as work:
            with unittest.mock.patch.dict(os.environ, {"GIT_CONFIG_PARAMETERS": "'core.x'='1'"}):
                env = RA.job_env(work, "j", [])
            self.assertEqual(env["GIT_CONFIG_PARAMETERS"], "'core.x'='1' 'maintenance.auto'='false'")
            with unittest.mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("GIT_CONFIG_PARAMETERS", None)
                env = RA.job_env(work, "k", [])
            self.assertEqual(env["GIT_CONFIG_PARAMETERS"], "'maintenance.auto'='false'")

    def test_the_engines_git_calls_have_it_off(self):
        from gxengine import gitops
        i = gitops.SAFE_CONFIG.index("maintenance.auto=false")
        self.assertEqual(gitops.SAFE_CONFIG[i - 1], "-c")


STUBBORN = """
import os, signal, subprocess, sys, time
signal.signal(signal.SIGTERM, lambda *a: None)      # as a test running the engine in-process: SIGTERM -> a failure
kid = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(120)"])
open(sys.argv[1] + ".tmp", "w").write(str(kid.pid)); os.rename(sys.argv[1] + ".tmp", sys.argv[1])
end = time.monotonic() + 120
while time.monotonic() < end:
    time.sleep(0.05)
"""
POLITE = """
import os, sys, time
open(sys.argv[1], "w").close()
time.sleep(120)
"""


class StopJobs(unittest.TestCase):
    """1.5.7 K2: Ctrl-C of run_all — SIGTERM to every job's group, SIGKILL to a group SIGTERM did not end (a shard
    whose test runs the engine in-process goes on after SIGTERM: 1.5.6 G1's F)."""

    def start(self, name, code, ready):
        p = subprocess.Popen([sys.executable, "-I", "-B", "-c", code, ready], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: p.poll() is None and (os.killpg(p.pid, 9), p.wait()))
        deadline = time.monotonic() + 120                   # a bound, not a timing: the marker is the fact
        while not os.path.exists(ready) and p.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(os.path.exists(ready), f"{name} did not start")
        return {"name": name, "proc": p}

    def test_sigterm_then_sigkill_for_a_group_that_goes_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            polite = self.start("engine-0", POLITE, os.path.join(tmp, "polite"))
            stubborn = self.start("engine-1", STUBBORN, os.path.join(tmp, "stubborn"))
            with open(os.path.join(tmp, "stubborn")) as f:
                kid = int(f.read())
            self.assertEqual(RA.stop_jobs([polite, stubborn], grace=1.0), ["engine-1"])
            self.assertEqual(polite["proc"].returncode, -signal.SIGTERM)
            self.assertEqual(stubborn["proc"].returncode, -signal.SIGKILL)
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:                  # the group's other process went with it
                try:
                    os.kill(kid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.05)
            with self.assertRaises(ProcessLookupError):
                os.kill(kid, 0)


if __name__ == "__main__":
    unittest.main()
