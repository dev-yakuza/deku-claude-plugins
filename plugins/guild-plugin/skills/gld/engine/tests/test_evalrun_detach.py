"""1.5.0 oe7: `evalset run --detach`, `evalset wait`, `evalset stop` — a fake spawn and hand-made run folders (exit
codes, the one pid), then one detached run of the stub engine end to end. No paid call."""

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

from gxengine import cli, evalrun, lifecycle
from tests import test_evalrun as T


def run_cli(argv, env):
    buf = io.StringIO()
    rc = cli.main(argv, environ=env, out=buf)
    return rc, buf.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gx-detach-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "gld")
        self.env = {"HOME": self.tmp, "GLD_ENGINE_HOME": self.home, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        self.run_dir = os.path.join(self.home, "evalset", "runs", "r1")

    def write(self, name, obj):
        os.makedirs(self.run_dir, exist_ok=True)
        with open(os.path.join(self.run_dir, name), "w", encoding="utf-8") as f:
            json.dump(obj, f)

    def dead_pid(self):
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        return p.pid

    def me(self):
        return {"pid": os.getpid(), "started": lifecycle.process_start(os.getpid())}


class Wait(Base):
    ROWS = [{"n": 1, "case": "app-1", "status": "ran", "outcome": "done", "cost_usd": 2.0, "ended_at": "t1"},
            {"n": 2, "case": "app-2", "status": "running"}]

    def wait(self, *extra, sleep=None, clock=None):
        args = cli.build_parser().parse_args(["evalset", "wait", "--run-id", "r1", *extra])
        buf = io.StringIO()
        ticks = iter(range(0, 10 ** 6, 30))
        rc = evalrun.wait_cli(args, self.env, buf, sleep=sleep or (lambda s: None),
                              clock=clock or (lambda: next(ticks)))
        return rc, buf.getvalue()

    def test_done_when_the_run_ended_and_its_runner_is_gone(self):
        self.write("run.json", {"rows": [dict(self.ROWS[0]), dict(self.ROWS[1], status="not-started: max-total-usd")],
                                "ended_at": "t", "spent_usd": 2.0})
        self.write("runner.pid", {"pid": self.dead_pid(), "started": "x"})
        rc, out = self.wait()
        self.assertEqual(rc, 0, out)
        self.assertIn("evaluation run r1 ended: 1 case(s) ended, 1 left, spent $2.00", out)

    def test_a_runner_gone_before_the_end_is_exit_4(self):
        self.write("run.json", {"rows": self.ROWS})
        self.write("runner.pid", {"pid": self.dead_pid(), "started": "x"})
        rc, out = self.wait()
        self.assertEqual(rc, evalrun.EXIT_DEAD, out)
        self.assertIn("--resume --detach", out)

    def test_timeout_is_exit_3_and_a_case_that_ends_is_exit_0(self):
        self.write("run.json", {"rows": self.ROWS})
        self.write("runner.pid", self.me())
        rc, out = self.wait("--timeout-min", "1")
        self.assertEqual(rc, evalrun.EXIT_LIVE, out)
        self.assertIn("still running after 1 min", out)
        self.assertIn("case 2 app-2", out)

        def case_ends(_s):
            self.write("run.json", {"rows": [self.ROWS[0], dict(self.ROWS[1], status="ran", outcome="needs_human",
                                                                  cost_usd=1.5, ended_at="t2")]})
        rc, out = self.wait("--until", "case", "--timeout-min", "5", sleep=case_ends)
        self.assertEqual((rc, out), (0, "[2] app-2: ran needs_human $1.50\n"))

    def test_an_unknown_run_is_refused(self):
        rc, out = run_cli(["evalset", "wait", "--run-id", "nope"], self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn("no evaluation run nope", out)


class Stop(Base):
    def stop(self, kill):
        args = cli.build_parser().parse_args(["evalset", "stop", "--run-id", "r1"])
        buf = io.StringIO()
        return evalrun.stop_cli(args, self.env, buf, kill=kill), buf.getvalue()

    def test_one_signal_to_the_one_pid(self):
        sent = []
        self.write("runner.pid", dict(self.me(), supervisor=1))
        rc, out = self.stop(lambda pid, sig: sent.append((pid, sig)))
        self.assertEqual((rc, sent), (0, [(os.getpid(), signal.SIGTERM)]), out)

    def test_no_live_runner_sends_nothing(self):
        sent = []
        self.write("runner.pid", {"pid": self.dead_pid(), "started": "x"})
        rc, out = self.stop(lambda pid, sig: sent.append((pid, sig)))
        self.assertEqual((rc, sent), (evalrun.EXIT_LIVE, []), out)
        self.write("runner.pid", {"pid": os.getpid(), "started": "Thu Jan  1 00:00:00 1970"})   # a reused pid
        rc, out = self.stop(lambda pid, sig: sent.append((pid, sig)))
        self.assertEqual((rc, sent), (evalrun.EXIT_LIVE, []), out)


class Detach(unittest.TestCase):
    """With the stub engine of test_evalrun: --detach with a fake spawn (the argv, the pid file, a second detach of a
    live run refused), then a real detached run waited for. (Not a subclass of test_evalrun.WithAStubEngine: its tests
    would run twice.)"""

    setUp = T.WithAStubEngine.setUp
    argv = T.WithAStubEngine.argv
    result = T.WithAStubEngine.result

    def test_detach_writes_the_pid_and_returns_and_a_live_run_is_exit_3(self):
        T.write_cases(self.cases, T.make_case(self.repo.head()))
        spawned = []

        def spawn(argv, log, rc, env=None, cwd=None):
            spawned.append((argv, log, rc))
            return os.getpid()                       # "alive": this test process
        orig = lifecycle.spawn_detached
        lifecycle.spawn_detached = spawn
        self.addCleanup(setattr, lifecycle, "spawn_detached", orig)
        rc, out = T.run_cli(self.argv("--max-total-usd", "50", "--detach", "--case-wall-min", "30"), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("evalset run r1: detached (supervisor pid", out)
        self.assertIn(f"log: {os.path.join(self.run_dir, 'runner.log')}", out)
        argv, log, rcf = spawned[0]
        self.assertEqual(argv[:4], [sys.executable, "-I", "-B", os.path.join(evalrun.THIS_ENGINE, "engine.py")])
        self.assertNotIn("--detach", argv)
        for want in (["--run-id", "r1"], ["--max-total-usd", "50"], ["--case-wall-min", "30"], ["--engine", self.eng],
                     ["--cases", self.cases]):
            i = argv.index(want[0])
            self.assertEqual(argv[i:i + 2], want)
        self.assertIn("--yes", argv)
        with open(os.path.join(self.run_dir, "runner.pid"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["supervisor"], os.getpid())
        self.assertEqual(T.stub_calls(self.eng), [], "nothing ran in this process")
        rc, out = T.run_cli(self.argv("--max-total-usd", "50", "--detach"), self.env)
        self.assertEqual(rc, evalrun.EXIT_LIVE, out)
        self.assertIn("a runner lives", out)
        rc, out = T.run_cli(self.argv("--max-total-usd", "50", "--detach", run=False), self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("--detach starts nothing in a dry run", out)

    def test_an_existing_run_detached_without_resume_is_refused(self):
        T.write_cases(self.cases, T.make_case(self.repo.head()))
        os.makedirs(self.run_dir)
        with open(os.path.join(self.run_dir, "run.json"), "w", encoding="utf-8") as f:
            f.write("{}")
        rc, out = T.run_cli(self.argv("--max-total-usd", "50", "--detach"), self.env)
        self.assertEqual(rc, cli.EXIT_REFUSED, out)
        self.assertIn("exists already — --resume --detach continues it", out)

    def test_a_detached_run_ends_and_wait_says_so(self):
        T.write_cases(self.cases, T.make_case(self.repo.head()))
        # 1.5.2 C: the detached runner is a process of its own (engine.py): T.plenty_of_disk does not reach it, so no
        # disk check there — whatever the machine running this test has free.
        rc, out = T.run_cli(self.argv("--max-total-usd", "50", "--detach", "--min-free-gb", "0"), self.env)
        self.assertEqual(rc, 0, out)
        try:
            rc, out = T.run_cli(["evalset", "wait", "--run-id", "r1", "--until", "done", "--timeout-min", "2",
                                 "--poll-s", "0.2"], self.env)
            self.assertEqual(rc, 0, out)
            self.assertIn("evaluation run r1 ended: 1 case(s) ended, 0 left, spent $1.00", out)
            self.assertEqual(self.result("app-42")["status"], "ran")
            with open(os.path.join(self.run_dir, "runner.pid"), encoding="utf-8") as f:
                info = json.load(f)
            self.assertNotEqual(info["pid"], os.getpid())
            self.assertIn("supervisor", info)
            with open(os.path.join(self.run_dir, "runner.rc"), encoding="utf-8") as f:
                self.assertEqual(f.read().strip(), "0")
        finally:
            for _ in range(100):                     # the detached runner this test started, if it still runs
                alive, pid = evalrun.runner_alive(self.run_dir)
                if not alive:
                    break
                if pid:
                    T.run_cli(["evalset", "stop", "--run-id", "r1"], self.env)
                time.sleep(0.2)


if __name__ == "__main__":
    unittest.main()
