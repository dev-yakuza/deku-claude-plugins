"""1.0.1 T12, T13 (repo-lock §6): engines of one repository at the same time, as separate PROCESSES (fork), in the fake
world of the stage-4 driver tests (role sessions, leader, GitHub faked; git, records, the Issue lock and the heavy-run
flock real).

T12: two `run_issue` (#42, #43) of one repository and one engine home — both reach the pull request; their heavy
     commands never overlap (the machine's heavy-run lock), their role steps may; neither touches the other's records.
T13: a sprint supervisor (members 101, 102) and a human's `dev` of a non-member Issue of the same repository — the
     supervisor never waits; all three finish.
"""

import json
import os
import time
import unittest

from gxengine import driver, lifecycle, paths as pathsmod, runner as runnermod, sprint, store
from tests import c_world as W
from tests import s3_world as S
from tests import test_sprint as TS
from tests.test_stage4_wiring import Prbody4, Runner4, Stage4World

HOLD_S = 0.4


class HeavyRunner(Runner4):
    """The runner double that really takes the heavy-run flock around each command and records the hold."""

    def __init__(self, record):
        super().__init__()
        self.record = record

    def run_step(self, *a, heavy_lock="absent", **kw):
        if heavy_lock not in (None, "absent"):
            with runnermod.HeavyQueue(heavy_lock).hold():
                start = time.time()
                time.sleep(HOLD_S)
                end = time.time()
            with open(self.record, "a", encoding="utf-8") as f:
                f.write(json.dumps({"pid": os.getpid(), "issue": kw.get("issue"), "start": start, "end": end}) + "\n")
        return super().run_step(*a, heavy_lock=heavy_lock, **kw)


def fork(fn):
    """Run fn() in a child process; returns its pid. The child writes nothing to the parent's objects."""
    pid = os.fork()
    if pid == 0:
        code = 1
        try:
            fn()
            code = 0
        except BaseException:      # noqa: BLE001 — the child reports through its result file
            import traceback
            traceback.print_exc()
        finally:
            os._exit(code)
    return pid


def wait_all(pids, timeout=300):
    end, codes = time.time() + timeout, {}
    while pids and time.time() < end:
        for p in list(pids):
            got, status = os.waitpid(p, os.WNOHANG)
            if got:
                codes[p] = os.waitstatus_to_exitcode(status)
                pids.remove(p)
        time.sleep(0.05)
    for p in pids:
        os.kill(p, 9)
        os.waitpid(p, 0)
        codes[p] = "timeout"
    return codes


class TwoIssues(Stage4World):
    def actions_for(self, issue):
        specs = f"docs/specs/{issue}"
        return {"analyze": [{"write": {f"{specs}/analysis.md": S.analysis()}, "structured": S.result()}],
                "design": [{"write": {f"{specs}/skeleton.md": "s\n"}, "structured": S.result()}],
                "implement": [{"write": {f"src/app_{issue}.py": "x = 2\n"}, "commit": f"feat: {issue}",
                               "structured": S.result()}],
                "review": [{"structured": S.result()}]}

    def engine(self, issue, record, result):
        def go():
            W.ISSUE, W.SPECS, S.SPECS = issue, f"docs/specs/{issue}", f"docs/specs/{issue}"   # this child's Issue
            self.w.worktree = os.path.join(self.w.tmp, f".gld-app-{issue}")                  # the fakes commit there
            self.w.set_gh(W.gh_rules())
            self.runner = HeavyRunner(record)
            self.prbody = Prbody4()
            session = S.FakeSession(self.w, self.actions_for(issue))
            start = time.time()
            rc = driver.run_issue(W.REPO, issue, "attended", W.PLUGIN_ROOT, self.w.environ, checkout=self.w.repo.path,
                                  units=self.units(self.leader(), session=session), out=self.w.out, stage=4)
            with open(result, "w", encoding="utf-8") as f:
                json.dump({"issue": issue, "rc": rc, "pid": os.getpid(), "start": start, "end": time.time(),
                           "out": self.w.out.getvalue()[-3000:]}, f)
        return go

    def test_t12_two_issues_of_one_repository_at_once(self):
        record = os.path.join(self.w.tmp, "heavy.jsonl")
        results = {n: os.path.join(self.w.tmp, f"result-{n}.json") for n in (42, 43)}
        pids = []
        for n in (42, 43):                       # each child its own gh rules file (the rules name the Issue)
            self.w.gh_file = os.path.join(self.w.tmp, f"gh-{n}.json")
            self.w.gh_log = os.path.join(self.w.tmp, f"ghlog-{n}")
            self.w.environ = dict(self.w.environ, GLD_FAKE_GH_FIXTURES=self.w.gh_file, GLD_FAKE_GH_LOG=self.w.gh_log)
            pids.append(fork(self.engine(n, record, results[n])))
        codes = wait_all(pids)
        self.assertEqual(sorted(codes.values()), [0, 0], codes)
        got = {}
        for n, path in results.items():
            with open(path, encoding="utf-8") as f:
                got[n] = json.load(f)
        home = os.path.realpath(self.w.engine_home)
        for n in (42, 43):
            self.assertEqual(got[n]["rc"], 0, got[n]["out"])
            st = store.load_state(pathsmod.EnginePaths(home, W.REPO, n))
            self.assertTrue(st["github"]["pr_number"], n)
            self.assertIsNone(st.get("stop"), n)
            self.assertEqual(st["issue"], n)
            self.assertIsNone(lifecycle.lock_holder(pathsmod.EnginePaths(home, W.REPO, n)), "both locks released")
            other = {42: 43, 43: 42}[n]
            for line in store.read_log(pathsmod.EnginePaths(home, W.REPO, n)):
                self.assertNotIn(f"/{W.REPO}/{other}/", json.dumps(line), "no line names the other Issue's records")
        overlap = min(got[42]["end"], got[43]["end"]) - max(got[42]["start"], got[43]["start"])
        self.assertGreater(overlap, 0, "the two engines ran at the same time")
        with open(record, encoding="utf-8") as f:
            holds = sorted((json.loads(l) for l in f), key=lambda h: h["start"])
        self.assertEqual({h["issue"] for h in holds}, {42, 43})
        for a, b in zip(holds, holds[1:]):
            self.assertLessEqual(a["end"], b["start"] + 0.01, f"heavy commands overlapped: {a} {b}")
        waited = sum(max(0.0, b["start"] - a["end"]) for a, b in zip(holds, holds[1:]) if a["pid"] != b["pid"])
        print(f"\nT12: {len(holds)} heavy commands, engines overlapped {overlap:.1f}s, gaps between engines {waited:.1f}s")
        branches = self.w.repo.git("branch", "--list", "gld/*").split()
        self.assertTrue({"gld/42", "gld/43"} <= set(branches), branches)


class SprintAndHuman(TS.Case):
    """T13: the supervisor's member engines and a human's engine of a non-member Issue at the same time."""

    def test_t13_a_sprint_and_a_humans_dev(self):
        ready = os.path.join(self.tmp, "human-started")
        done = os.path.join(self.tmp, "human-done")

        def human():
            paths = pathsmod.EnginePaths(self.home, TS.REPO, 55)
            lifecycle.acquire_lock(paths)
            with open(ready, "w") as f:
                f.write("1")
            time.sleep(1.0)                      # the human's engine works while the sprint runs
            store.save_state(paths, TS.state(55, pr=955))
            lifecycle.release_lock(paths)
            with open(done, "w") as f:
                f.write("1")

        pid = fork(human)
        deadline = time.monotonic() + 120        # 1.5.6 B: a bound, not 4 s (the child takes the lock first)
        while not os.path.exists(ready) and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIsNotNone(lifecycle.lock_holder(pathsmod.EnginePaths(self.home, TS.REPO, 55)))

        self.tracker.body = TS.table(TS.rows(101, (102, 101)))
        self.run_sprint()
        codes = wait_all([pid])
        self.finished_ok()
        self.assertEqual(self.outcomes(), {101: "done", 102: "done"})
        self.assertEqual((self.slept, self.log("wait")), ([], []), "the supervisor never waited")
        self.assertEqual(list(codes.values()), [0])
        self.assertTrue(os.path.exists(done))
        st = store.load_state(pathsmod.EnginePaths(self.home, TS.REPO, 55))
        self.assertEqual(st["github"]["pr_number"], 955)


if __name__ == "__main__":
    unittest.main()
