"""U13 lock, detached run, resume answers (scope §5.2 S8 — unit part; S9/S10 in test_driver)."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

from gxengine import codes, fsafe, instructions, lifecycle, paths as pathsmod, procedure as procmod, store
from tests import c_world as W

SHA = "c" * 40
R = codes.StopReason


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid



def wait_for(cond, timeout=300):
    """1.5.6 B: poll `cond()` up to `timeout` s (a detached child starts late on a loaded machine)."""
    deadline = time.monotonic() + timeout
    while not cond():
        if time.monotonic() > deadline:
            raise AssertionError(f"not reached in {timeout} s")
        time.sleep(0.05)

class Locks(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.realpath(self._tmp.name)
        self.paths = pathsmod.EnginePaths(self.home, "acme/app", 42)
        self.other = pathsmod.EnginePaths(self.home, "acme/app", 43)
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            p.kill()
            p.wait()
        self._tmp.cleanup()

    def plant(self, path, pid, started, issue=42):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump({"format": 1, "pid": pid, "started": started, "issue": issue, "at": "x"}, f)

    def sleeper(self):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.procs.append(p)
        for _ in range(50):
            st = lifecycle.process_start(p.pid)
            if st:
                return p, st
            time.sleep(0.05)
        self.fail("no start time for the sleeper")

    def test_acquire_writes_pid_and_start_time_and_release_removes(self):
        info = lifecycle.acquire_lock(self.paths)
        self.assertEqual(info["pid"], os.getpid())
        with open(self.paths.lock) as f:
            rec = json.load(f)
        self.assertEqual(rec["pid"], os.getpid())
        self.assertEqual(rec["started"], lifecycle.process_start(os.getpid()))
        self.assertFalse(os.path.exists(self.old_repo_lock()), "1.0.1: no repository lock")
        self.assertTrue(lifecycle.release_lock(self.paths))
        self.assertFalse(os.path.exists(self.paths.lock))

    def test_s8_live_lock_is_refused(self):
        p, st = self.sleeper()
        self.plant(self.paths.lock, p.pid, st)
        with self.assertRaises(lifecycle.LockHeld) as cm:
            lifecycle.acquire_lock(self.paths)
        self.assertEqual(cm.exception.pid, p.pid)
        self.assertEqual(lifecycle.lock_holder(self.paths)["pid"], p.pid)

    def test_the_start_time_does_not_follow_the_system_time_zone(self):
        # audit B: `ps` without TZ printed the system time zone — a time zone change while an engine ran made
        # its live lock look dead (another engine took the Issue). The lock's start time is printed in UTC.
        p, st = self.sleeper()
        env = {"PATH": "/bin:/usr/bin", "LC_ALL": "C", "LANG": "C"}
        for tz in ("UTC0", "Asia/Tokyo", "America/New_York"):
            out = subprocess.run(["ps", "-o", "lstart=", "-p", str(p.pid)], capture_output=True, text=True,
                                 env=dict(env, TZ=tz)).stdout
            if tz == "UTC0":
                self.assertEqual(st, " ".join(out.split()))
            else:
                self.assertNotEqual(st, " ".join(out.split()), f"{tz} prints another string — the zone matters")
        self.plant(self.paths.lock, p.pid, st)
        with self.assertRaises(lifecycle.LockHeld):
            lifecycle.acquire_lock(self.paths)

    def test_a_lock_an_older_engine_wrote_in_the_system_time_zone_is_still_alive(self):
        # after an update the new engine must not take a live older engine's Issue
        p, _ = self.sleeper()
        legacy = lifecycle.process_start(p.pid, None)
        self.assertIsNotNone(legacy)
        self.assertTrue(lifecycle.is_alive(p.pid, legacy))
        self.plant(self.paths.lock, p.pid, legacy)
        with self.assertRaises(lifecycle.LockHeld):
            lifecycle.acquire_lock(self.paths)
        self.assertFalse(lifecycle.is_alive(p.pid, "Mon Jan  1 00:00:00 2024"))

    def test_s8_dead_pid_lock_is_released(self):
        self.plant(self.paths.lock, _dead_pid(), "Mon Jan  1 00:00:00 2024")
        info = lifecycle.acquire_lock(self.paths)
        self.assertEqual([r["path"] for r in info["released"]], [self.paths.lock])
        lifecycle.release_lock(self.paths)

    def test_reused_pid_with_another_start_time_is_dead(self):
        p, st = self.sleeper()
        self.plant(self.paths.lock, p.pid, "Mon Jan  1 00:00:00 2024")
        info = lifecycle.acquire_lock(self.paths)
        self.assertEqual(len(info["released"]), 1)
        lifecycle.release_lock(self.paths)

    def old_repo_lock(self):
        return os.path.join(self.home, "records", "acme", "app", "repo.lock")

    def test_t1_two_issues_of_one_repository_both_lock(self):
        """1.0.1 T1: two Issues of one repository each take their Issue lock; the same Issue twice is refused."""
        a = lifecycle.acquire_lock(self.paths)
        b = lifecycle.acquire_lock(self.other)
        self.assertEqual((a["released"], b["released"]), ([], []))
        self.assertEqual(lifecycle.lock_holder(self.paths)["issue"], 42)
        self.assertEqual(lifecycle.lock_holder(self.other)["issue"], 43)
        with self.assertRaises(lifecycle.LockHeld) as cm:
            lifecycle.acquire_lock(self.paths)        # held by this live process now
        self.assertEqual(cm.exception.issue, 42)
        self.assertTrue(lifecycle.release_lock(self.paths))
        self.assertIsNone(lifecycle.lock_holder(self.paths))
        self.assertEqual(lifecycle.lock_holder(self.other)["issue"], 43, "releasing one leaves the other")
        self.assertTrue(lifecycle.release_lock(self.other))

    def test_t2_an_older_engines_repo_lock_is_ignored(self):
        """1.0.1 T2: a repo.lock of a live 1.0.0 engine (another Issue) neither refuses nor shows as the holder,
        and is left as it is."""
        p, st = self.sleeper()
        self.plant(self.old_repo_lock(), p.pid, st, issue=43)
        self.assertIsNone(lifecycle.lock_holder(self.paths))
        info = lifecycle.acquire_lock(self.paths)
        self.assertEqual(info["released"], [])
        self.assertEqual(lifecycle.lock_holder(self.paths)["issue"], 42)
        self.assertTrue(lifecycle.release_lock(self.paths))
        self.assertTrue(os.path.exists(self.old_repo_lock()), "the older engine's file is not ours to remove")

    def test_t10_the_locked_line(self):
        """1.0.1 (repo-lock §5): what a human reads at exit 3 — this Issue, the holder's pid, where to look; a member
        a live sprint runs is named as the sprint's (a sprint that started it but is gone is not named)."""
        p, st = self.sleeper()
        self.plant(self.paths.lock, p.pid, st)
        with self.assertRaises(lifecycle.LockHeld) as cm:
            lifecycle.acquire_lock(self.paths)
        self.assertEqual(cm.exception.why, "held by a live engine")
        self.assertEqual(lifecycle.locked_text(self.paths, p.pid),
                         f"locked: another engine is developing #42 (pid {p.pid}) — wait for it to stop (/gld status 42)")
        from tests.test_sprint import state as member_state
        store.save_state(self.paths, dict(member_state(42), sprint=700))
        sp = pathsmod.SprintPaths(self.home, "acme/app", 700)
        self.assertIn("wait for it to stop", lifecycle.locked_text(self.paths, p.pid), "no live supervisor")
        self.plant(sp.lock, p.pid, st, issue=700)
        self.assertEqual(lifecycle.locked_text(self.paths, p.pid),
                         f"locked: another engine is developing #42 (pid {p.pid}) — sprint #700 is running it "
                         "(/gld sprint status 700)")

    def test_corrupt_lock_is_held_for_a_grace_period(self):
        os.makedirs(self.paths.issue_dir)
        with open(self.paths.lock, "w") as f:
            f.write("{")
        with self.assertRaises(lifecycle.LockHeld):
            lifecycle.acquire_lock(self.paths)
        old = time.time() - lifecycle.LOCK_CORRUPT_GRACE_S - 5
        os.utime(self.paths.lock, (old, old))
        info = lifecycle.acquire_lock(self.paths)
        self.assertEqual(len(info["released"]), 1)
        lifecycle.release_lock(self.paths)

    def test_linked_lock_is_unsafe(self):
        os.makedirs(self.paths.issue_dir)
        os.symlink("/etc/hosts", self.paths.lock)
        with self.assertRaises(fsafe.UnsafePath):
            lifecycle.acquire_lock(self.paths)

    def test_release_leaves_another_engines_lock(self):
        p, st = self.sleeper()
        self.plant(self.paths.lock, p.pid, st)
        self.assertFalse(lifecycle.release_lock(self.paths))
        self.assertTrue(os.path.exists(self.paths.lock))


class FlowAndSprint(unittest.TestCase):
    """1.4.0 F1-4 (§5, FL-13): a flow and a sprint share the repository's supervisor lock — one at a time."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = os.path.realpath(self._tmp.name)

    def test_one_supervisor_per_repository(self):
        sp, fp = pathsmod.SprintPaths(self.home, "acme/app", 700), pathsmod.FlowPaths(self.home, "acme/app", 800)
        lifecycle.acquire_sprint_lock(fp)
        try:
            with self.assertRaises(lifecycle.LockHeld):
                lifecycle.acquire_sprint_lock(sp)
            self.assertEqual(lifecycle.sprint_lock_holder(sp)["issue"], 800, "the sprint sees the flow's holder")
        finally:
            lifecycle.release_sprint_lock(fp)
        lifecycle.acquire_sprint_lock(sp)
        try:
            with self.assertRaises(lifecycle.LockHeld):
                lifecycle.acquire_sprint_lock(fp)
        finally:
            lifecycle.release_sprint_lock(sp)
        self.assertIsNone(lifecycle.sprint_lock_holder(fp))
        other = pathsmod.FlowPaths(self.home, "acme/other", 800)
        lifecycle.acquire_sprint_lock(fp)
        try:
            lifecycle.acquire_sprint_lock(other)            # another repository: its own lock
            lifecycle.release_sprint_lock(other)
        finally:
            lifecycle.release_sprint_lock(fp)


class Detached(unittest.TestCase):
    def test_spawn_detached_writes_log_and_rc(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            log, rc = os.path.join(tmp, "engine.log"), os.path.join(tmp, "engine.rc")
            with open(rc, "w") as f:
                f.write("0\n")                       # a stale rc from an earlier run goes first
            pid = lifecycle.spawn_detached([sys.executable, "-c", "print('hello'); import sys; sys.exit(3)"],
                                           log, rc)
            self.assertIsInstance(pid, int)
            wait_for(lambda: os.path.exists(rc))
            with open(rc) as f:
                self.assertEqual(f.read().strip(), "3")
            with open(log) as f:
                self.assertIn("hello", f.read())

    def test_1_5_1_a_detached_engines_lines_reach_its_log_while_it_runs(self):
        """1.5.1 M3-D2 (`evalset run --detach`, 12-15: runner.log kept 8 lines for 80 minutes, then all at the end): a
        detached engine's stdout is its log file — block-buffered, and `-I` ignores PYTHONUNBUFFERED. engine.py turns
        a stdout / stderr that is not a terminal to line buffering (lifecycle.line_buffered_output), so every detached
        runner (dev, sprint / flow supervisors, a sprint member, evalset runner and its runs, dashboard watch, llm
        worker — all engine.py under spawn_detached or a Popen to a file) writes each line as it goes."""
        engine_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(engine_dir, "engine.py"), encoding="utf-8") as f:
            self.assertIn("lifecycle.line_buffered_output()", f.read())
        for buffered in (False, True):
            with self.subTest(line_buffered=buffered), tempfile.TemporaryDirectory() as tmp:
                tmp = os.path.realpath(tmp)
                log, rc, go = (os.path.join(tmp, n) for n in ("runner.log", "runner.rc", "go"))
                code = (f"import os, sys, time; sys.path.insert(0, {engine_dir!r}); from gxengine import lifecycle\n"
                        + ("lifecycle.line_buffered_output()\n" if buffered else "")
                        + "print('started'); print('to stderr', file=sys.stderr)\n"
                        + f"deadline = time.time() + 600\nwhile not os.path.exists({go!r}) and time.time() < deadline:\n"
                        + "    time.sleep(0.05)\n")
                lifecycle.spawn_detached([sys.executable, "-I", "-B", "-c", code], log, rc)
                # 1.5.6 B: the stderr line (line-buffered either way, written after 'started') says the child has
                # printed 'started' — then the log shows whether that line went out. It was a 3 s window for the
                # supervisor and the child to start, and a 10 s child that could end (and flush) before it was read.
                seen = []

                def stderr_line_out():
                    try:
                        with open(log) as f:
                            seen[:] = [f.read()]
                    except FileNotFoundError:            # the supervisor has not opened it yet
                        return False
                    return "to stderr" in seen[0]
                wait_for(stderr_line_out)
                with open(go, "w"):
                    pass
                wait_for(lambda: os.path.exists(rc))
                self.assertEqual("started" in seen[0], buffered, seen[0])
                with open(log) as f:
                    self.assertIn("started", f.read())

    def test_line_buffered_output_leaves_a_terminal_or_a_string_alone(self):
        import io
        from unittest import mock
        s = io.StringIO()
        with mock.patch.object(sys, "stdout", s), mock.patch.object(sys, "stderr", s):
            lifecycle.line_buffered_output()             # no reconfigure: nothing to do, no error
        self.assertEqual(s.getvalue(), "")

    def test_needs_absolute_paths(self):
        with self.assertRaises(ValueError):
            lifecycle.spawn_detached(["python3"], "/tmp/x.log", "/tmp/x.rc")
        with self.assertRaises(ValueError):
            lifecycle.spawn_detached([sys.executable], "x.log", "/tmp/x.rc")

    def test_command_pattern(self):
        self.assertEqual(lifecycle.engine_command_pattern("/p"), "python3 -I /p/skills/gld/engine/engine.py:*")
        with self.assertRaises(ValueError):
            lifecycle.engine_command_pattern("p")


def _proc():
    cfg = W.config()
    return procmod.build(instructions.load_start_procedure(stage=1), W.template(), 42, list(cfg["commands"]))


class Answers(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.paths = pathsmod.EnginePaths(os.path.realpath(self._tmp.name), "acme/app", 42)
        self.proc = _proc()
        self.state = store.new_state(42, 1, self.proc.step_ids, SHA)
        for s in self.state["steps"][:3]:            # analyze, ac-format, plan
            s["status"] = "done"

    def st(self, sid):
        return next(x for x in self.state["steps"] if x["id"] == sid)

    def tearDown(self):
        self._tmp.cleanup()

    def stop(self, reason, step, status="needs_human"):
        s = next(x for x in self.state["steps"] if x["id"] == step)
        s["status"] = status
        s["latest_attempt"] = 1
        self.state["stop"] = {"status": "needs_human", "reason": reason, "step": step, "attempt": 1,
                              "at": "2026-11-23T01:00:00Z"}

    def test_allowed_answer_table(self):
        aa = lifecycle.allowed_answers
        self.assertEqual(aa(R.PLAN_GATE.value), ["plan", "escalate"])
        self.assertEqual(aa(R.BLOCKED.value), ["rerun", "escalate"])
        self.assertEqual(aa(R.NEW_COMMENT.value), ["continue", "rerun", "escalate"])
        self.assertEqual(aa(R.DONE_GATE.value), ["rerun", "escalate"])
        self.assertEqual(aa(R.CONTROL_FILE.value), ["rerun", "escalate"])
        self.assertEqual(aa(R.INFRA_STOP.value), ["rerun", "escalate"])
        for r in (R.ABSOLUTE_LIMIT, R.FORMAT_MISMATCH, R.STABLE_LABEL, R.RULE_UNFILLABLE):
            self.assertEqual(aa(r.value), ["escalate"])
        plan_done = {"steps": [{"id": "plan", "status": "done", "latest_attempt": 1}]}
        self.assertEqual(aa(R.BLOCKED.value, plan_done, stage=2), ["rerun", "replan", "escalate"])
        # D8: replan = back_to plan — not offered while plan is not done (or unknown)
        self.assertEqual(aa(R.BLOCKED.value, stage=2), ["rerun", "escalate"])
        self.assertEqual(aa(R.SOFT_BUDGET.value, soft_answered=True), ["escalate"])
        with self.assertRaises(ValueError):
            aa("nope")

    def test_pending_question(self):
        self.assertIsNone(lifecycle.pending_question(self.state))
        self.st("implement")["status"] = "running"
        q = lifecycle.pending_question(self.state)
        self.assertTrue(q["crashed"])
        self.assertEqual(q["step"], "implement")
        self.st("implement")["status"] = "pending"
        self.stop(R.BLOCKED.value, "implement")
        q = lifecycle.pending_question(self.state)
        self.assertEqual((q["reason"], q["step"], q["allowed_answers"]), ("blocked", "implement", ["rerun", "escalate"]))

    def test_recover_crashed(self):
        self.st("implement")["status"] = "running"
        events = lifecycle.recover_crashed(self.state)
        self.assertEqual(self.st("implement")["status"], "pending")
        self.assertEqual(events[0][1]["from"], "running")

    def test_rerun_back_to_and_records(self):
        self.stop(R.BLOCKED.value, "review")
        act = lifecycle.apply_answer(self.paths, self.state, "rerun", step="implement", reason="real-defect",
                                     note="fix the selector", procedure=self.proc)
        self.assertEqual(act, "continue")
        self.assertIsNone(self.state["stop"])
        st = {s["id"]: s["status"] for s in self.state["steps"]}
        self.assertEqual((st["implement"], st["test"], st["review"], st["plan"]), ("pending", "pending", "pending", "done"))
        text = lifecycle.read_leader_decision(self.paths)
        self.assertIn("answer `rerun`", text)
        self.assertIn("fix the selector", text)
        ans = [l for l in store.read_log(self.paths) if l["event"] == "answer"]
        self.assertEqual(ans[0]["who"], "human")
        self.assertEqual(ans[0]["code"], "blocked")
        self.assertEqual(ans[0]["data"], {"answer": "rerun", "target": "implement"})

    def test_rerun_cannot_skip_forward(self):
        self.stop(R.BLOCKED.value, "implement")
        with self.assertRaises(lifecycle.AnswerRefused):
            lifecycle.apply_answer(self.paths, self.state, "rerun", step="review", procedure=self.proc)
        self.assertIsNotNone(self.state["stop"])

    def test_on_fail_exceeded_human_rerun_opens_a_counter_round(self):
        # 1.1.6 (F2, #2037-rolled-back): a human's rerun is a new decision — no once-per-Issue limit, the
        # failure counts start again from here (statemachine.new_counter_round)
        self.st("test")["on_fail_count"] = 3
        self.stop(R.ON_FAIL_EXCEEDED.value, "test", status="needs_human")
        lifecycle.apply_answer(self.paths, self.state, "rerun", step="implement", procedure=self.proc)
        t = self.st("test")
        self.assertNotIn("on_fail_extra", t)
        self.assertEqual((t["on_fail_count"], t["on_fail_base"]), (3, 3))
        self.st("test")["on_fail_count"] = 6
        self.stop(R.ON_FAIL_EXCEEDED.value, "test")
        self.assertEqual(lifecycle.pending_question(self.state)["allowed_answers"], ["rerun", "escalate"])
        lifecycle.apply_answer(self.paths, self.state, "rerun", procedure=self.proc)
        self.assertEqual(self.st("test")["on_fail_base"], 6)
        store.save_state(self.paths, self.state)                     # schema-valid

    def test_on_fail_exceeded_leader_rerun_once_per_step_and_round(self):
        self.leader_stop(R.ON_FAIL_EXCEEDED.value, "test")
        lifecycle.apply_answer(self.paths, self.state, "rerun", step="implement", procedure=self.proc, stage=2,
                               who="leader", reason="real-defect")
        self.assertEqual(self.st("test")["on_fail_extra"], 1)
        self.leader_stop(R.ON_FAIL_EXCEEDED.value, "test")
        with self.assertRaises(lifecycle.AnswerRefused):
            lifecycle.apply_answer(self.paths, self.state, "rerun", step="implement", procedure=self.proc, stage=2,
                                   who="leader", reason="real-defect")
        # a leader replan opens a round: the step's own rerun is there again, the plan/done caps are not reopened
        self.state["counters"] = {"done_rerun": 2}
        for s in self.state["steps"][:3]:
            s["status"] = "done"
        lifecycle.apply_answer(self.paths, self.state, "replan", procedure=self.proc, stage=2, who="leader",
                               reason="repeated-failure")
        self.assertEqual(self.st("test")["on_fail_extra_base"], 1)
        self.assertEqual(self.state["counters"], {"done_rerun": 2})
        self.leader_stop(R.ON_FAIL_EXCEEDED.value, "test")
        lifecycle.apply_answer(self.paths, self.state, "rerun", step="implement", procedure=self.proc, stage=2,
                               who="leader", reason="real-defect")
        self.assertEqual(self.st("test")["on_fail_extra"], 2)
        store.save_state(self.paths, self.state)                     # schema-valid

    def test_escalate_keeps_the_stop(self):
        self.stop(R.SESSION_LIMIT.value, "implement")
        self.assertEqual(lifecycle.apply_answer(self.paths, self.state, "escalate", procedure=self.proc), "stopped")
        self.assertEqual(self.state["stop"]["reason"], "session-limit")

    def test_continue_and_plan(self):
        self.stop(R.NEW_COMMENT.value, "implement")
        lifecycle.apply_answer(self.paths, self.state, "continue", procedure=self.proc)
        self.assertIsNone(self.state["stop"])
        self.assertEqual(self.st("implement")["status"], "pending")
        self.st("plan")["status"] = "needs_human"
        self.state["stop"] = {"status": "needs_human", "reason": "plan-gate", "step": "plan", "attempt": 1,
                              "at": "2026-11-23T01:00:00Z"}
        lifecycle.apply_answer(self.paths, self.state, "plan", procedure=self.proc)
        self.assertEqual(self.st("plan")["status"], "done")

    def test_refusals_leave_the_state_unchanged(self):
        self.stop(R.PLAN_GATE.value, "plan")
        before = json.dumps(self.state, sort_keys=True)
        for ans, kw in (("rerun", {}), ("replan", {}), ("continue", {}), ("plan", {"reason": "bogus"})):
            with self.assertRaises(lifecycle.AnswerRefused):
                lifecycle.apply_answer(self.paths, self.state, ans, procedure=self.proc, **kw)
        self.assertEqual(json.dumps(self.state, sort_keys=True), before)
        self.assertEqual(lifecycle.read_leader_decision(self.paths), lifecycle.NO_DECISION_TEXT)
        self.state["stop"] = None
        with self.assertRaises(lifecycle.AnswerRefused):
            lifecycle.apply_answer(self.paths, self.state, "escalate", procedure=self.proc)

    # --- stage 2 (V6): one apply_answer for both seats ---------------------------------------

    def leader_stop(self, reason, step):
        self.stop(reason, step, status="needs_leader")
        self.state["stop"]["status"] = "needs_leader"

    def test_s2_a_human_cannot_answer_a_needs_leader_stop(self):
        self.leader_stop(R.BLOCKED.value, "review")
        q = lifecycle.pending_question(self.state, stage=2)
        self.assertTrue(q["leader_turn"])
        before = json.dumps(self.state, sort_keys=True)
        with self.assertRaises(lifecycle.AnswerRefused):
            lifecycle.apply_answer(self.paths, self.state, "rerun", procedure=self.proc, stage=2)
        self.assertEqual(json.dumps(self.state, sort_keys=True), before)
        # and the leader cannot answer a human's stop, nor any stop in stage 1
        self.stop(R.BLOCKED.value, "review")
        with self.assertRaises(lifecycle.AnswerRefused):
            lifecycle.apply_answer(self.paths, self.state, "rerun", procedure=self.proc, stage=2, who="leader")
        self.leader_stop(R.BLOCKED.value, "review")
        with self.assertRaises(lifecycle.AnswerRefused):
            lifecycle.apply_answer(self.paths, self.state, "rerun", procedure=self.proc, stage=1, who="leader")

    def test_s2_leader_rerun_is_logged_as_the_leader(self):
        self.leader_stop(R.BLOCKED.value, "review")
        act = lifecycle.apply_answer(self.paths, self.state, "rerun", step="review", reason="transient",
                                     note="again", procedure=self.proc, stage=2, who="leader")
        self.assertEqual(act, "continue")
        self.assertEqual(self.st("review")["status"], "pending")
        ans = [l for l in store.read_log(self.paths) if l["event"] == "answer"][0]
        self.assertEqual((ans["who"], ans["data"]["situation"], ans["data"]["step"]), ("leader", "blocked", "review"))
        self.assertIn("leader answer `rerun`", lifecycle.read_leader_decision(self.paths))

    def test_s2_leader_escalate_needs_a_recommendation_and_hands_over(self):
        self.leader_stop(R.BLOCKED.value, "review")
        with self.assertRaises(lifecycle.AnswerRefused):
            lifecycle.apply_answer(self.paths, self.state, "escalate", procedure=self.proc, stage=2, who="leader")
        act = lifecycle.apply_answer(self.paths, self.state, "escalate", reason="env-problem", procedure=self.proc,
                                     stage=2, who="leader",
                                     recommendation={"answer": "rerun", "step": "implement", "note": "base"})
        self.assertEqual(act, "stopped")
        stop = self.state["stop"]
        self.assertEqual((stop["status"], stop["reason"]), ("needs_human", "blocked"))
        self.assertEqual(stop["recommendation"], {"answer": "rerun", "step": "implement", "note": "base",
                                                  "reason": "env-problem"})
        self.assertEqual(self.st("review")["status"], "needs_human")
        store.save_state(self.paths, self.state)                     # schema-valid

    def test_s2_plan_gate_rerun_counts_and_replan_needs_a_done_plan(self):
        self.stop(R.PLAN_GATE.value, "plan")
        self.assertEqual(lifecycle.pending_question(self.state, stage=2)["allowed_answers"],
                         ["plan", "rerun", "close-as-decided", "escalate"])
        lifecycle.apply_answer(self.paths, self.state, "rerun", step="analyze", procedure=self.proc, stage=2)
        # 1.1.6 (F2): a human's rerun opens a counter round — the leader's plan-gate reruns count from here
        self.assertEqual(self.state["counters"], {"plan_rerun": 1, "plan_rerun_base": 1})
        self.assertEqual(self.st("analyze")["status"], "pending")
        # replan: back_to plan, only with a done plan (D8)
        for s in self.state["steps"][:3]:
            s["status"] = "done"
        self.stop(R.BLOCKED.value, "review")
        lifecycle.apply_answer(self.paths, self.state, "replan", procedure=self.proc, stage=2)
        st = {s["id"]: s["status"] for s in self.state["steps"]}
        self.assertEqual((st["analyze"], st["plan"], st["review"]), ("done", "pending", "pending"))
        self.st("plan")["status"] = "pending"
        self.stop(R.BLOCKED.value, "review")
        self.assertNotIn("replan", lifecycle.pending_question(self.state, stage=2)["allowed_answers"])
        with self.assertRaises(lifecycle.AnswerRefused):
            lifecycle.apply_answer(self.paths, self.state, "replan", procedure=self.proc, stage=2)

    def test_s2_close_as_decided_skips_the_rest_and_approve_is_done_gate_only(self):
        self.stop(R.PLAN_GATE.value, "plan")
        with self.assertRaises(lifecycle.AnswerRefused):
            lifecycle.apply_answer(self.paths, self.state, "approve", procedure=self.proc, stage=2)
        act = lifecycle.apply_answer(self.paths, self.state, "close-as-decided", reason="already-decided",
                                     procedure=self.proc, stage=2)
        self.assertEqual(act, "closed")
        self.assertIsNone(self.state["stop"])
        self.assertEqual(self.st("plan")["status"], "done")
        for s in self.state["steps"][3:]:
            self.assertEqual((s["status"], s["reason"]), ("skipped", "closed-as-decided"))
        store.save_state(self.paths, self.state)

    def test_l19_no_answer_turns_a_review_or_a_run_into_done(self):
        # The only path to `done` in apply_answer is the stopped CHECK step (plan / approve /
        # close) — a failed review or run is never marked done by any answer of either seat.
        for reason, step in ((R.ON_FAIL_EXCEEDED.value, "review"), (R.ON_FAIL_EXCEEDED.value, "test"),
                             (R.BLOCKED.value, "review"), (R.OUTPUT_FORMAT_TWICE.value, "review")):
            for ans in codes.LeaderAnswer.values():
                for who, status in (("human", "needs_human"), ("leader", "needs_leader")):
                    self.tearDown()
                    self.setUp()
                    self.stop(reason, step, status=status)
                    self.state["stop"]["status"] = status
                    try:
                        lifecycle.apply_answer(self.paths, self.state, ans, step=None, procedure=self.proc,
                                               stage=2, who=who,
                                               recommendation={"answer": "escalate", "step": None, "note": ""})
                    except lifecycle.AnswerRefused:
                        pass
                    self.assertNotEqual(self.st(step)["status"], "done", (reason, step, ans, who))

    def test_soft_budget_rerun_is_once(self):
        self.stop(R.SOFT_BUDGET.value, "test")
        self.assertFalse(lifecycle.soft_budget_answered(self.paths))
        lifecycle.apply_answer(self.paths, self.state, "rerun", procedure=self.proc)
        self.assertTrue(lifecycle.soft_budget_answered(self.paths))
        self.assertTrue(lifecycle.soft_budget_answered(self.paths, self.state))

    def test_a_review_round_gets_its_own_soft_budget_rerun(self):
        """1.1.1: the once-per-round rerun — an answer before the human reopened the work (`--pr-review`) is not
        this round's."""
        self.stop(R.SOFT_BUDGET.value, "test")
        lifecycle.apply_answer(self.paths, self.state, "rerun", procedure=self.proc)
        self.state["pr_review"] = {"last_seen_ids": {"review": None, "review-comment": None, "comment": None},
                                   "rounds": 1, "budget_base": {"cost_usd": 20.0, "attempts": 30, "leader_calls": 3,
                                                                "since": "9999-01-01T00:00:00Z"}}
        self.assertTrue(lifecycle.soft_budget_answered(self.paths))                   # the Issue's log
        self.assertFalse(lifecycle.soft_budget_answered(self.paths, self.state))      # this round


if __name__ == "__main__":
    unittest.main()
