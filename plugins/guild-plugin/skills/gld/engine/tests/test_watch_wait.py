"""1.4.0 G1 W3: watch wait — scan only when the records change, end on a new raised finding (exit 0), end at the time
limit or when another wait holds the lock (exit 3) — design v140/g1-goal-watch-design.md §3.2. A fake clock and sleep."""

import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from gxengine import cli, dashboard, lifecycle, watchrun as R
from tests.test_watch import issue, stop_line


class Clock:
    def __init__(self):
        self.t = 1765000000.0
        self.sleeps = []
        self.on_sleep = None

    def clock(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s
        if self.on_sleep:
            self.on_sleep(len(self.sleeps))


class Wait(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())       # fsafe passes no link (macOS /var)
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = os.path.join(self.tmp, "home")
        self.env = {"GLD_ENGINE_HOME": self.home, "HOME": self.tmp}
        issue(self.home, "o/a", 1, [stop_line("2026-12-01T10:00:00Z", "session-limit", "implement")])
        self.c = Clock()
        self.scans = 0
        real = R.scan

        def counting(*a, **kw):
            self.scans += 1
            return real(*a, **kw)
        p = mock.patch.object(R, "scan", side_effect=counting)
        p.start()
        self.addCleanup(p.stop)

    def wait(self, timeout_min=5, interval=60):
        out = io.StringIO()
        rc = R.wait(self.env, out, interval=interval, timeout_min=timeout_min, sleep=self.c.sleep, clock=self.c.clock)
        return rc, out.getvalue()

    def test_no_change_no_scan_and_the_time_limit_ends_it(self):
        rc, text = self.wait(timeout_min=5)
        self.assertEqual(rc, R.EXIT_WAIT_ENDED)
        self.assertEqual(self.scans, 1)                       # the first tick only
        self.assertEqual(len(self.c.sleeps), 5)
        self.assertIn("5분 동안 새 발견 없음 (scan 1번)", text)
        self.assertFalse(os.path.exists(os.path.join(self.home, "watch", dashboard.LOCK)))   # released

    def test_a_new_raised_finding_ends_it_with_exit_0(self):
        def later(n):
            if n == 2:
                issue(self.home, "o/a", 2, [stop_line("2026-12-02T10:00:00Z", "session-limit", "implement")])
        self.c.on_sleep = later
        rc, text = self.wait(timeout_min=60)
        self.assertEqual(rc, 0)
        self.assertEqual(self.scans, 2)
        self.assertIn("NEW w:", text)
        self.assertIn("session-limit @ implement", text)

    def test_already_raised_findings_do_not_wake_it_again(self):
        issue(self.home, "o/a", 2, [stop_line("2026-12-02T10:00:00Z", "session-limit", "implement")])
        self.assertEqual(self.wait()[0], 0)
        rc, _ = self.wait(timeout_min=3)
        self.assertEqual(rc, R.EXIT_WAIT_ENDED)

    def test_a_second_wait_is_refused_while_one_holds_the_lock(self):
        d = os.path.join(self.home, "watch")
        os.makedirs(d)
        dashboard.take_lock(d)                                 # this live process holds it
        self.addCleanup(lifecycle._drop, os.path.join(d, dashboard.LOCK), os.getpid())
        rc, text = self.wait()
        self.assertEqual(rc, R.EXIT_WAIT_ENDED)
        self.assertIn("다른 wait", text)
        self.assertEqual(self.scans, 0)

    def test_a_dead_holder_s_lock_is_taken_over(self):
        d = os.path.join(self.home, "watch")
        os.makedirs(d)
        with open(os.path.join(d, dashboard.LOCK), "w", encoding="utf-8") as f:
            json.dump({"format": lifecycle.LOCK_FORMAT, "pid": 999999, "started": "x", "issue": None, "at": "x"}, f)
        self.assertEqual(self.wait(timeout_min=1)[0], R.EXIT_WAIT_ENDED)
        self.assertEqual(self.scans, 1)

    def test_the_proposals_box_counts_as_a_change(self):
        fp = R.fingerprint(self.home)
        p = os.path.join(self.home, "proposals", "o", "a", "2026-12-04-evolve-1.md")
        os.makedirs(os.path.dirname(p))
        with open(p, "w", encoding="utf-8") as f:
            f.write("## x\n")
        self.assertNotEqual(fp, R.fingerprint(self.home))

    def test_cli_arguments(self):
        out = io.StringIO()
        self.assertEqual(cli.main(["watch", "wait", "--interval", "0"], environ=self.env, out=out), 4)
        args = cli.build_parser().parse_args(["watch", "wait"])
        self.assertEqual((args.interval, args.timeout_min), (60, 720))


if __name__ == "__main__":
    unittest.main()
