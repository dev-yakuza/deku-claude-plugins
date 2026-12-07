"""1.2.0 RR1 — a replay run killed mid-way goes on with --resume (gxengine/replay.py Runner.run / remaining).

12-06: the run `b2-v` was killed at session 6 — run.json was written only at the end (no --resume), and the session's
worktree stayed. Here a run is killed for real (SIGKILL of its own process while session 2 runs — no `finally`), then
resumed: only what is left runs and the spend is the sum of the sessions that ended. Records come from the stage-1
driver of c_world as in test_replay; the sessions run on the fake claude. Nothing calls the real claude."""

import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from gxengine import cli, replay
from tests import c_world as W
from tests import test_replay as TR
from tests.helpers import fakes

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

KILL_AT_SESSION = ("import os, sys; sys.path.insert(0, sys.argv[1]); from gxengine import cli, session\n"
                   "orig, seen = session.run_session, []\n"
                   "def run_session(*a, **k):\n"
                   "    seen.append(1)\n"
                   "    if len(seen) == int(sys.argv[2]):\n"
                   "        os.kill(os.getpid(), 9)\n"
                   "    return orig(*a, **k)\n"
                   "session.run_session = run_session\n"
                   "sys.exit(cli.main(sys.argv[3:]))\n")
"""The replay CLI in a process of its own that SIGKILLs itself when its N-th session starts (worktree made, the
claude not yet called): what a kill of the coordinator leaves."""

ANALYZE = {"status": "done", "outputs": [], "requests": [], "blocked_by": None, "discoveries": [], "note": "a"}


class KilledRun(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = os.path.realpath(self._tmp.name)
        self.w = W.World(self.tmp)
        sess = W.FakeSession(self.w, {"review": [{"structured": TR.ORIGINAL_REVIEW}],
                                      "analyze": [{"write": {f"{W.SPECS}/analysis.md": W.ANALYSIS},
                                                   "structured": dict(ANALYZE)}]})
        self.assertEqual(self.w.run(W.units(self.w, session=sess, prbody=W.FakePrbody())), 0, self.w.out.getvalue())
        self.records = os.path.join(self.w.engine_home, "records")
        self.runs = 0
        self.plan_file = os.path.join(self.tmp, "plan.json")
        with open(self.plan_file, "w", encoding="utf-8") as f:
            json.dump(replay.plan(self.records, environ=self.env([], "plan")), f)
        with open(self.plan_file, encoding="utf-8") as f:
            self.items = json.load(f)["items"]                     # analyze, review

    def tearDown(self):
        self._tmp.cleanup()

    def env(self, scenarios, tag=None):
        self.runs += 1
        self.log = os.path.join(self.tmp, f"fake-claude-log-{tag or self.runs}")
        e = fakes.fake_env(base=self.w.environ, claude_scenarios=list(scenarios), claude_log=self.log)
        TR.ok_canary(e)
        return e

    def argv(self, run_id, *more):
        return ["replay", "run", "--plan", self.plan_file, "--run-id", run_id, "--yes", "--claude", fakes.FAKE_CLAUDE,
                *more]

    def kill_at(self, n, run_id, scenarios):
        """The run in its own process, killed (SIGKILL) when session `n` starts → its fake-claude calls."""
        env = self.env(scenarios)
        p = subprocess.run([sys.executable, "-I", "-B", "-c", KILL_AT_SESSION, ENGINE, str(n),
                            *self.argv(run_id)], env=env, cwd=self.tmp, capture_output=True, text=True, timeout=300)
        self.assertEqual(p.returncode, -signal.SIGKILL, p.stdout + p.stderr)
        return fakes.claude_calls(self.log)

    def resume(self, run_id, scenarios):
        out = io.StringIO()
        rc = cli.main(self.argv(run_id, "--resume"), environ=self.env(scenarios), out=out)
        return rc, out.getvalue(), fakes.claude_calls(self.log)

    def run_json(self, run_id):
        with open(os.path.join(self.w.engine_home, "replay", run_id, "run.json"), encoding="utf-8") as f:
            return json.load(f)

    def wt(self, run_id, n):
        return os.path.join(self.tmp, f".gld-replay-app-{run_id}-{n}")

    def remove_wt(self, run_id, n):
        subprocess.run(["git", "worktree", "remove", "--force", self.wt(run_id, n)], cwd=self.w.repo.path,
                       check=True, capture_output=True)

    def leftovers(self):
        listed = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=self.w.repo.path, capture_output=True,
                                text=True, check=True).stdout
        return [n for n in os.listdir(self.tmp) if n.startswith(".gld-replay-")] + \
            [line for line in listed.splitlines() if ".gld-replay-" in line]

    def scenarios(self):
        return (TR.scenario(self.tmp, "s-analyze.json", dict(ANALYZE), cost=0.5),
                TR.scenario(self.tmp, "s-review.json", TR.review(), cost=0.25))

    def test_a_killed_run_resumes_only_the_session_left(self):
        s1, s2 = self.scenarios()
        self.assertEqual(len(self.kill_at(2, "k", [s1])), 1)
        # what the dead run left: run.json with session 1 done and session 2 running, the spend so far
        rep = self.run_json("k")
        self.assertEqual([r["status"] for r in rep["sessions"]], ["done", replay.STATUS_RUNNING])
        self.assertAlmostEqual(rep["spent_usd"], 0.5)
        self.assertNotIn("ended_at", rep)
        self.assertTrue(os.path.isdir(self.wt("k", 2)), "the killed session's worktree stays")
        rc, out, calls = self.resume("k", [s2])
        self.assertEqual(rc, 0, out)
        self.assertIn("replay k: 1 session(s) of 2 (resume)", out)
        self.assertEqual(len(calls), 1, "only session 2 runs again")
        rep = self.run_json("k")
        self.assertEqual([r["status"] for r in rep["sessions"]], ["done", "done"])
        self.assertAlmostEqual(rep["spent_usd"], 0.75, msg="0.5 before the kill + 0.25 after")
        self.assertEqual([x["sessions"] for x in rep["resumes"]], [[2]])
        run_dir = os.path.join(self.w.engine_home, "replay", "k")
        self.assertTrue(os.path.isdir(os.path.join(run_dir, "sessions", "2.attempt-1")), "the killed attempt is kept")
        self.assertEqual(rep["sessions"][1]["leftover_worktree_removed"], self.wt("k", 2), "clean: removed")
        self.assertEqual(self.leftovers(), [])
        self.assertFalse(os.path.exists(os.path.join(self.w.engine_home, *replay.TMP_DIR, "k")))
        self.assertEqual(replay.compare(run_dir)["groups"]["run-vs-original"]["aggregate"]["sessions"], 2)

    def test_a_leftover_worktree_with_a_change_is_left_alone(self):
        """The killed session had written into its worktree: the session is an error naming the path, the folder
        stays; once it is gone, --resume runs the session."""
        s1, s2 = self.scenarios()
        self.kill_at(2, "dirty", [s1])
        with open(os.path.join(self.wt("dirty", 2), "notes.txt"), "w", encoding="utf-8") as f:
            f.write("half written\n")
        rc, out, calls = self.resume("dirty", [s2])
        self.assertEqual((rc, len(calls)), (0, 0), out)
        row = self.run_json("dirty")["sessions"][1]
        self.assertTrue(row["status"].startswith(f"error: {self.wt('dirty', 2)} exists already with 1 change(s) "
                                                 "(notes.txt)"), row["status"])
        self.assertEqual(row["leftover_worktree"], self.wt("dirty", 2))
        self.assertTrue(os.path.isfile(os.path.join(self.wt("dirty", 2), "notes.txt")), "left alone")
        self.assertAlmostEqual(self.run_json("dirty")["spent_usd"], 0.5)
        self.remove_wt("dirty", 2)
        rc, out, calls = self.resume("dirty", [s2])
        self.assertEqual((rc, len(calls)), (0, 1), out)
        self.assertEqual([r["status"] for r in self.run_json("dirty")["sessions"]], ["done", "done"])
        self.assertAlmostEqual(self.run_json("dirty")["spent_usd"], 0.75)
        # a folder of that name that is no worktree of the checkout: left alone too
        os.makedirs(self.wt("plain", 1))
        self.assertEqual(cli.main(self.argv("plain"), environ=self.env([s1, s2]), out=io.StringIO()), 0)
        row = self.run_json("plain")["sessions"][0]
        self.assertIn("is not a worktree of", row["status"])
        self.assertEqual(self.run_json("plain")["sessions"][1]["status"], "done", "the run goes on")

    def test_sigterm_stops_the_run_cleanly(self):
        """`kill <pid>` (SIGTERM) while session 2's claude runs: its group is killed, the worktree removed, the row
        `interrupted`, exit 128 + 15 with the continue command; --resume runs session 2 only."""
        s1, s2 = self.scenarios()
        hang = TR.scenario(self.tmp, "s-hang.json", TR.review(), cost=0.25)
        with open(hang, encoding="utf-8") as f:
            obj = json.load(f)
        obj.update(hang_after=0, hang_s=120)
        with open(hang, "w", encoding="utf-8") as f:
            json.dump(obj, f)
        env = self.env([s1, hang])
        launch = "import sys; sys.path.insert(0, sys.argv[1]); from gxengine import cli; sys.exit(cli.main(sys.argv[2:]))"
        p = subprocess.Popen([sys.executable, "-I", "-B", "-c", launch, ENGINE, *self.argv("t")], env=env,
                             cwd=self.tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            deadline = time.monotonic() + 120
            while len(fakes.claude_calls(self.log)) < 2 and time.monotonic() < deadline and p.poll() is None:
                time.sleep(0.1)
            self.assertEqual(len(fakes.claude_calls(self.log)), 2, "session 2's claude started")
            t0 = time.monotonic()
            p.send_signal(signal.SIGTERM)                      # the runner this test started
            out, _ = p.communicate(timeout=120)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        self.assertEqual(p.returncode, 128 + signal.SIGTERM, out)
        self.assertLess(time.monotonic() - t0, 60, "the hanging claude did not hold the stop")
        self.assertIn("interrupted (signal 15) — 1 session(s) not run, spent $0.50", out)
        self.assertIn("engine.py replay run --run-id t --resume --yes --plan", out)
        rep = self.run_json("t")
        self.assertEqual([r["status"] for r in rep["sessions"]], ["done", replay.STATUS_INTERRUPTED])
        self.assertEqual(rep["stopped"], {"reason": "interrupted", "session": 2, "signal": 15})
        self.assertIn("ended_at", rep)
        self.assertEqual(self.leftovers(), [], "the worktree went with the session")
        rc, out, calls = self.resume("t", [s2])
        self.assertEqual((rc, len(calls)), (0, 1), out)
        self.assertEqual([r["status"] for r in self.run_json("t")["sessions"]], ["done", "done"])
        self.assertAlmostEqual(self.run_json("t")["spent_usd"], 0.75)

    def test_a_run_killed_before_run_json_resumes_from_its_sessions(self):
        """A run killed before 1.2.0 RR1 had no run.json: it is rebuilt from sessions/<n>/replay.json."""
        s1, s2 = self.scenarios()
        self.kill_at(2, "old", [s1])
        run_dir = os.path.join(self.w.engine_home, "replay", "old")
        os.unlink(os.path.join(run_dir, "run.json"))
        r = replay.Runner(self.env([]), run_id="old", records=self.records)
        rep, todo = r.remaining(self.items)
        self.assertEqual([n for n, _ in todo], [2])
        self.assertEqual(rep["rebuilt"]["from"], "sessions/<n>/replay.json")
        self.assertAlmostEqual(rep["spent_usd"], 0.5)
        rc, out, calls = self.resume("old", [s2])
        self.assertEqual((rc, len(calls)), (0, 1), out)
        rep = self.run_json("old")
        self.assertEqual([r["status"] for r in rep["sessions"]], ["done", "done"])
        self.assertAlmostEqual(rep["spent_usd"], 0.75)
        self.assertEqual(rep["cli_version"], "2.1.323", "a rebuilt run takes the resume's CLI")
        # another plan or variant is still refused
        with self.assertRaises(replay.ReplayError):
            replay.Runner(self.env([]), run_id="old", records=self.records).remaining(self.items[:1])
        os.unlink(os.path.join(run_dir, "run.json"))
        with self.assertRaises(replay.ReplayError):
            replay.Runner(self.env([]), run_id="old", records=self.records, variant="model:opus").remaining(self.items)
        with self.assertRaises(replay.ReplayError):
            replay.Runner(self.env([]), run_id="old", records=self.records).remaining(self.items[:1])
        with self.assertRaises(replay.ReplayError):
            replay.Runner(self.env([]), run_id="none-such", records=self.records).remaining(self.items)

    def test_a_session_that_ended_before_run_json_keeps_its_replay_json(self):
        """Killed between the session's replay.json and run.json: the session is not run (nor paid) again."""
        s1, s2 = self.scenarios()
        r = replay.Runner(self.env([s1, s2]), claude_bin=fakes.FAKE_CLAUDE, plugin_root=W.PLUGIN_ROOT,
                          records=self.records, run_id="late", out=io.StringIO())
        r.run(self.items)
        path = os.path.join(r.run_dir, "run.json")
        rep = self.run_json("late")
        rep["sessions"][1] = {"n": 2, "id": rep["sessions"][1]["id"], "status": replay.STATUS_RUNNING}
        rep["spent_usd"] = 0.5
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rep, f)
        rep2, todo = replay.Runner(self.env([]), run_id="late", records=self.records).remaining(self.items)
        self.assertEqual(todo, [])
        self.assertEqual(rep2["sessions"][1]["status"], "done")
        self.assertAlmostEqual(rep2["spent_usd"], 0.75)
        self.assertEqual(rep2["recovered"][0]["sessions"], [2])

    def test_a_run_still_running_is_not_resumed(self):
        s1, _ = self.scenarios()
        r = replay.Runner(self.env([s1]), claude_bin=fakes.FAKE_CLAUDE, plugin_root=W.PLUGIN_ROOT,
                          records=self.records, run_id="live", out=io.StringIO(), max_total_usd=0.7)
        r.run(self.items)
        fd = replay.lock_run(r.run_dir, "test")
        try:
            with self.assertRaises(replay.ReplayError) as cm:
                replay.Runner(self.env([]), claude_bin=fakes.FAKE_CLAUDE, plugin_root=W.PLUGIN_ROOT,
                              records=self.records, run_id="live").run(self.items, resume=True)
            self.assertIn("running in another process", str(cm.exception))
        finally:
            os.close(fd)
        self.assertEqual(len(fakes.claude_calls(self.log)), 0)


if __name__ == "__main__":
    unittest.main()
