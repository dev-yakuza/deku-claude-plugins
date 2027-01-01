"""1.3.0 D1: dashboard watch and feed watch (gxengine/dashboard.py) on the synthetic world, with a fake clock."""

import io
import json
import os
import tempfile
import unittest

from gxengine import cli, dashboard as D, lifecycle
from tests import feed_world as W


class Clock:
    def __init__(self, step=5.0, on_sleep=None):
        self.t, self.step, self.on_sleep, self.sleeps = W.NOW_EPOCH, step, on_sleep, 0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += self.step
        self.sleeps += 1
        if self.on_sleep:
            self.on_sleep(self.sleeps)


class Watch(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.home = os.path.join(os.path.realpath(self.root), "gld")
        W.build(self.home)
        self.app = os.path.join(self.home, "records", "acme", "app")

    def quiet(self):
        os.unlink(os.path.join(self.app, "1", "lock"))          # nothing running

    def touch(self, n):
        """#n's state.json written again with a new updated_at (what an engine's save does)."""
        p = os.path.join(self.app, str(n), "state.json")
        with open(p, encoding="utf-8") as f:
            st = json.load(f)
        st["updated_at"] = "2026-12-08T23:59:00Z"
        with open(p, "w", encoding="utf-8") as f:
            json.dump(st, f)
        t = os.stat(p).st_mtime_ns + 10 ** 9
        os.utime(p, ns=(t, t))

    def builder(self):
        b = D.Builder(self.home, D.default_out(self.home), W.env(self.home), None, None, offset=0)
        b.rounds = []
        real = b.write

        def write(pages):
            done = real(pages)
            b.rounds.append(set(done))
            return done
        b.write = write
        return b

    def test_only_what_changed_is_drawn_again(self):
        self.quiet()
        clock = Clock(on_sleep=lambda n: self.touch(3) if n == 1 else None)
        b = self.builder()
        self.assertEqual(D.watch(b, 5, 0, None, clock.sleep, clock, max_ticks=3), 0)
        self.assertEqual(len(b.rounds), 2)                       # the third tick changed nothing: no round
        self.assertEqual(len(b.rounds[0]), 16)
        second = b.rounds[1]                                     # #3's page shows updated_at: it changed
        self.assertEqual(second, {"acme/app/3.html", "feed.json"})
        for rel in ("acme/app/2.html", "acme/app/4.html", "acme/app/5.html", "acme/app/4-review.html"):
            self.assertNotIn(rel, second)
        self.assertFalse(os.path.exists(os.path.join(D.default_out(self.home), D.LOCK)))     # released

    def test_a_running_engine_is_drawn_every_tick(self):
        from unittest import mock
        from gxengine import feed
        clock = Clock()
        b = self.builder()
        drawn, real = [], feed.issue_doc

        def issue_doc(home, repo, n, *a, **k):
            drawn.append(n)
            return real(home, repo, n, *a, **k)
        with mock.patch.object(feed, "issue_doc", issue_doc):
            D.watch(b, 5, 0, None, clock.sleep, clock, max_ticks=3)
        self.assertEqual(len(b.rounds), 3)                        # a round every tick, nothing else changed
        self.assertEqual(sorted(drawn), [1, 1, 1, 2, 3, 4, 5])     # every Issue once, the running one each round
        self.assertEqual(b.rounds[1:], [{"feed.json"}] * 2)       # pages of the same text (the minute did not turn)
                                                                   # are not written; feed.json has the time

    def test_idle_exit(self):
        self.quiet()
        clock = Clock(step=60.0)
        out = io.StringIO()
        self.assertEqual(D.watch(self.builder(), 60, 180, out, clock.sleep, clock, max_ticks=50), 0)
        self.assertEqual(clock.sleeps, 4)
        self.assertTrue(out.getvalue().endswith("idle for 3 minutes — stopped\n"), out.getvalue())

    def test_a_running_engine_keeps_it_awake(self):
        clock = Clock(step=60.0)
        D.watch(self.builder(), 60, 180, None, clock.sleep, clock, max_ticks=10)
        self.assertEqual(clock.sleeps, 9)

    def test_a_second_watcher_is_refused_by_the_lock(self):
        folder = D.default_out(self.home)
        os.makedirs(folder)
        pid = D.take_lock(folder)
        try:
            out = io.StringIO()
            rc = cli.main(["dashboard", "watch"], environ=W.env(self.home), out=out)
            self.assertEqual((rc, out.getvalue()), (D.EXIT_LOCKED, f"locked: a dashboard watcher (pid {pid}) keeps {folder}\n"))
            out = io.StringIO()
            cli.main(["dashboard", "path"], environ=W.env(self.home), out=out)
            self.assertIn(f"watcher: running (pid {pid})", out.getvalue())
        finally:
            lifecycle._drop(os.path.join(folder, D.LOCK), pid)

    def test_a_dead_watchers_lock_is_taken_over(self):
        folder = D.default_out(self.home)
        os.makedirs(folder)
        with open(os.path.join(folder, D.LOCK), "w") as f:
            json.dump({"format": 1, "pid": 999999, "started": "Thu Jan  1 00:00:00 1970", "issue": None}, f)
        self.quiet()
        clock = Clock()
        self.assertEqual(D.watch(self.builder(), 5, 0, None, clock.sleep, clock, max_ticks=1), 0)

    def test_detach_starts_one_watcher(self):
        calls = []

        def spawn(argv, log, rc, env=None, cwd=None):
            calls.append((argv, log, rc, env))
            return 4321
        folder = D.default_out(self.home)
        self.assertEqual(D.ensure_watcher(self.home, folder, W.env(self.home), "/plugin", spawn=spawn), (4321, True))
        argv, log, rc, env = calls[0]
        self.assertEqual(argv[1:], ["-I", "-B", "/plugin/skills/gld/engine/engine.py", "dashboard", "watch", "--interval", "5",
                                    "--idle-exit", "30", "--home", self.home, "--out", folder])
        self.assertEqual((log, rc, env["GLD_ENGINE_HOME"]), (os.path.join(folder, "watch.log"),
                                                             os.path.join(folder, "watch.rc"), self.home))
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        pid = D.take_lock(folder)
        try:
            self.assertEqual(D.ensure_watcher(self.home, folder, W.env(self.home), "/plugin", spawn=spawn), (pid, False))
            self.assertEqual(len(calls), 1)
        finally:
            lifecycle._drop(os.path.join(folder, D.LOCK), pid)

    def test_bad_arguments(self):
        for argv in (["dashboard", "watch", "--interval", "0"], ["dashboard", "watch", "--idle-exit", "-1"]):
            self.assertEqual(cli.main(argv, environ=W.env(self.home), out=io.StringIO()), 4)


class FeedWatch(unittest.TestCase):
    def setUp(self):
        self.home = os.path.join(os.path.realpath(tempfile.mkdtemp()), "gld")
        W.build(self.home)
        self.app = os.path.join(self.home, "records", "acme", "app")
        os.unlink(os.path.join(self.app, "1", "lock"))

    def test_first_line_whole_then_what_changed(self):
        def change(n):
            if n == 1:                                           # #3 is written again with a new updated_at
                p = os.path.join(self.app, "3", "state.json")
                with open(p, encoding="utf-8") as f:
                    st = json.load(f)
                st["updated_at"] = "2026-12-08T23:59:00Z"
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(st, f)
                t = os.stat(p).st_mtime_ns + 10 ** 9
                os.utime(p, ns=(t, t))
        clock = Clock(on_sleep=change)
        out = io.StringIO()
        self.assertEqual(D.feed_watch(self.home, W.env(self.home), True, None, 5, out, None, clock.sleep, clock,
                                      max_ticks=3), 0)
        lines = [json.loads(l) for l in out.getvalue().splitlines()]
        self.assertEqual([l["kind"] for l in lines], ["snapshot", "snapshot-delta"])
        self.assertEqual(len(lines[0]["data"]["issues"]), 6)
        self.assertEqual([i["issue"] for i in lines[1]["data"]["issues"]], [3])
        self.assertEqual(lines[1]["data"]["sprints"], [])

    def test_a_closed_pipe_ends_it(self):
        class Closed(io.StringIO):
            def write(self, s):
                raise BrokenPipeError()
        clock = Clock()
        self.assertEqual(D.feed_watch(self.home, W.env(self.home), True, None, 5, Closed(), None, clock.sleep, clock,
                                      max_ticks=3), 0)

    def test_unknown_repository_is_refused(self):
        out = io.StringIO()
        self.assertEqual(cli.main(["feed", "watch", "--repo", "other/x"], environ=W.env(self.home), out=out), 4)


class AfterStart(unittest.TestCase):
    """features.dashboard (off by default): dev / resume / sprint run started detached → a watcher and one line."""

    def setUp(self):
        from tests.helpers.gitrepo import GitRepo
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(os.path.realpath(self.tmp), "gld")
        W.build(self.home)
        self.repo = GitRepo.create(self.tmp, files={"README.md": "hi\n"}, with_remote=False)
        self.spawned = []

    def config(self, feats):
        self.repo.write(".claude/guild/config.json", json.dumps({"features": feats}))
        self.repo.commit("settings")

    def spawn(self, argv, log, rc, env=None, cwd=None):
        self.spawned.append(argv)
        return 4321

    def dev(self):
        from unittest import mock
        out = io.StringIO()
        with mock.patch.object(lifecycle, "spawn_detached", self.spawn):
            rc = cli.main(["dev", "--repo", W.REPO, "--issue", "7", "--checkout", self.repo.path],
                          environ=W.env(self.home), out=out)
        return rc, out.getvalue()

    def test_off_by_default_says_nothing_more(self):
        for feats in ({}, {"dashboard": False}):
            with self.subTest(feats=feats):
                self.config(feats)
                self.spawned.clear()
                rc, out = self.dev()
                self.assertEqual(rc, 0)
                self.assertEqual(len(self.spawned), 1)                       # the engine only
                self.assertEqual(out.splitlines()[0], "engine started (pid 4321)")
                self.assertEqual(len(out.splitlines()), 3)                   # engine started, log, rc — as before

    def test_on_starts_the_watcher_and_says_where(self):
        self.config({"dashboard": True})
        rc, out = self.dev()
        folder = D.default_out(self.home)
        self.assertEqual(rc, 0)
        self.assertEqual([a[4:6] for a in self.spawned], [["dev", "--repo"], ["dashboard", "watch"]])
        self.assertEqual(out.splitlines()[3], f"dashboard: {folder}/index.html (watcher started, pid 4321)")

    def test_on_with_a_live_watcher_starts_nothing_more(self):
        self.config({"dashboard": True})
        folder = D.default_out(self.home)
        pid = D.take_lock(folder)
        try:
            rc, out = self.dev()
        finally:
            lifecycle._drop(os.path.join(folder, D.LOCK), pid)
        self.assertEqual(len(self.spawned), 1)
        self.assertEqual(out.splitlines()[3], f"dashboard: {folder}/index.html")

    def test_resume_reads_the_states_checkout_and_no_checkout_is_off(self):
        from gxengine import paths as pathsmod, store
        self.config({"dashboard": True})
        p = pathsmod.EnginePaths(self.home, W.REPO, 4)
        st = store.load_state(p)
        out = io.StringIO()
        self.assertIsNone(D.after_start(self.home, W.env(self.home), out, "/plugin", paths=p, spawn=self.spawn))
        self.assertEqual(out.getvalue(), "")                                 # the world's checkout is not a repository
        st["git"]["main_checkout"] = self.repo.path
        store.save_state(p, st)
        self.assertEqual(D.after_start(self.home, W.env(self.home), out, "/plugin", paths=p, spawn=self.spawn), 4321)
        self.assertEqual(D.after_start(self.home, W.env(self.home), io.StringIO(), "/plugin", checkout=None,
                                       spawn=self.spawn), None)

    def test_a_failure_is_one_line(self):
        self.config({"dashboard": True})

        def broken(*a, **k):
            raise OSError("no fork")
        out = io.StringIO()
        D.after_start(self.home, W.env(self.home), out, "/plugin", checkout=self.repo.path, spawn=broken)
        self.assertEqual(out.getvalue(), "dashboard: not started (OSError: no fork)\n")


if __name__ == "__main__":
    unittest.main()
