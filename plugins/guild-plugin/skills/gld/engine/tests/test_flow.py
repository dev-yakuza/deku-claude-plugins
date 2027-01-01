"""1.4.0 F1-4 — the flow supervisor with doubles for every seam (v140/f1-flow-mode-design.md §2, §4, §7.3): an item's
engine is an exit code plus the state.json it leaves, the clock and the sleep are injected, git and the tracker are
doubles (test_sprint's Git), the queue's facts come from a list of Ready Issues and the real records; flow.json and
the log are real."""

import io
import json
import os
import signal
import tempfile
import time
import types
import unittest
from unittest import mock

from gxengine import (basecheck, cli, codes, defaults, flow, lifecycle, paths as pathsmod, sprinttracker, store, triage,
                      tune)
from tests import test_sprint as TS
from tests.helpers import fakes

REPO, T = "acme/app", 800
NOON = time.mktime((2026, 12, 9, 12, 0, 0, 0, 0, -1))
ON = {"format": 1, "features": {"flow": True}}


def ready(n, *labels, body=""):
    return {"number": n, "state": "OPEN", "labels": ["guild:ready", *labels], "body": body}


class Tracker:
    """FlowTracker over a dict world."""

    def __init__(self):
        self.state, self.run, self.markers, self.prs, self.comments, self.fail = "OPEN", None, [], [], [], set()

    def read(self, gh, tracker):
        return sprinttracker.Tracker(tracker, "# Flow\n", self.state, self.run)

    def write_marker(self, gh, tracker, comment_id, obj):
        if "marker" in self.fail:
            from gxengine import github
            raise github.GhError("fake marker failed")
        self.markers.append((comment_id, json.loads(json.dumps(obj))))
        return 8001

    def default_branch(self, gh):
        return "main"

    def remote_state(self, gh, n):
        return {"branch": False, "open_pr": None}

    def engine_prs(self, gh):
        prs = self.prs(self) if callable(self.prs) else self.prs
        return [{"number": n, "head": f"gld/{n}", "draft": False} for n in prs]

    def checkpoint(self, gh, tracker, body):
        self.comments.append(body)
        return 9000 + len(self.comments)

    seg_facts = None                                     # 1.5.0 item 1: {segment: its facts} or an exception

    def segment_facts(self, gh, fp, k):
        if isinstance(self.seg_facts, Exception):
            raise self.seg_facts
        return dict(tune.NO_FACTS, **(self.seg_facts or {}).get(k, {}))


class Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(self.tmp, "eng")
        self.plugin = os.path.join(self.tmp, "plugin")
        os.makedirs(os.path.join(self.plugin, "skills", "gld", "engine"))
        os.makedirs(os.path.join(self.plugin, ".claude-plugin"))
        self.write_plugin("x = 1\n")
        with open(os.path.join(self.plugin, ".claude-plugin", "plugin.json"), "w") as f:
            f.write('{"version": "9.9.9"}')
        self.env = fakes.fake_env(base={"PATH": os.environ.get("PATH", ""), "HOME": self.tmp,
                                        "CLAUDE_CONFIG_DIR": os.path.join(self.tmp, "acct-b")})
        self.tracker, self.git = Tracker(), TS.Git()
        self.fp = pathsmod.FlowPaths(self.home, REPO, T)
        self.script, self.spawned, self.slept, self.t = {}, [], [], NOON
        self.base, self.check_ok = basecheck.BaseCheckResult(True, record="/x/r.json"), (True, "")
        self.issues = [ready(101), ready(102), ready(103)]
        self.busy, self.facts_seen = [], []
        self.out = io.StringIO()
        self.on_spawn = None
        self.signals = None
        self.evolves, self.evolve_output, self.evolve_rc = [], None, 0
        self.healths, self.health_answer = [], None     # 1.4.0 merge 2: the checkpoint's health calls
        self.maints, self.maint_answer = [], None       # 1.5.0 item 2: the collector's calls

    def write_plugin(self, text):
        with open(os.path.join(self.plugin, "skills", "gld", "engine", "engine.py"), "w") as f:
            f.write(text)

    def spawn(self, argv, *, log_file, rc_file, env, cwd, on_tick):
        if argv[:2] == ["claude", "-p"]:                     # F1-11: the headless evolve (never run here)
            self.evolves.append({"argv": list(argv), "env": dict(env), "cwd": cwd, "log": log_file, "rc": rc_file})
            if self.evolve_output is not None:
                with open(log_file, "w", encoding="utf-8") as f:
                    f.write(self.evolve_output)
            self.t += 600
            return self.evolve_rc
        tail = argv[argv.index("-B") + 2:]
        issue = int(tail[tail.index("--issue") + 1])
        n = sum(1 for i, _ in self.spawned if i == issue)
        self.spawned.append((issue, tail))
        if self.on_spawn:
            self.on_spawn(issue, tail)
        seq = self.script.get(issue) or [(0, TS.state(issue, pr=900 + issue))]
        act = seq[min(n, len(seq) - 1)]
        if callable(act):
            act = act(on_tick)
        rc, st = act
        if st is not None:
            store.save_state(pathsmod.EnginePaths(self.home, REPO, st["issue"]), st)
        self.t += 600
        return rc

    def health(self, repo, checkout, environ, plugin_root, *, propose, backpressure):
        self.healths.append({"repo": repo, "checkout": checkout, "propose": propose, "backpressure": backpressure})
        return self.health_answer or {"scan": "0123456789ab", "action": "propose" if propose else "candidates",
                                      "allowed": 0 if backpressure else 1,
                                      "blocked_by": ["backpressure"] if backpressure else [],
                                      "made": [501] if propose and not backpressure else [], "error": None}

    def maintenance(self, repo, checkout, environ, plugin_root):
        self.maints.append({"repo": repo, "checkout": checkout, "started": len(self.spawned)})
        return self.maint_answer or {"made": [601], "updated": [], "security_open": 1, "deps_issue": 602,
                                     "human_issue": None, "counts": None, "error": None}

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.t += seconds

    def facts(self, gh, home, repo, *, own, answered, now):
        issues = [dict(x) for x in (self.issues(self) if callable(self.issues) else self.issues)]
        have = {x["number"] for x in issues}
        issues += [{"number": n, "state": "OPEN", "labels": [], "body": ""} for n in sorted(set(own) | set(answered))
                   if n not in have]
        local = {x["number"]: l for x in issues if (l := flow.local_of(home, repo, x["number"])) is not None}
        self.facts_seen.append({"own": list(own), "answered": list(answered)})
        return ({"issues": issues, "local": local, "own": own, "answered": answered, "busy": list(self.busy),
                 "now": now}, {"warnings": [], "reads": 3})

    def units(self, **over):
        def base_check(req):
            return self.base
        kw = dict(spawn_member=self.spawn, base_check=base_check, tracker=self.tracker, git=self.git,
                  self_check=lambda: self.check_ok, facts=self.facts,
                  evolve_open=lambda repo, checkout, environ, plugin_root: self.signals, health=self.health,
                  now=lambda: self.t, sleep=self.sleep, maintenance=self.maintenance)
        kw.update(over)
        return flow.FlowUnits(**kw)

    def run_flow(self, units=None, config=ON, **over):
        kw = dict(repo=REPO, tracker=T, checkout=self.tmp, plugin_root=self.plugin, engine_home=self.home,
                  environ=self.env, out=self.out, window=None, max_open_prs=None, max_human_waits=None, max_usd=None,
                  max_issues=None, every=None, idle_exit_s=1200.0, unattended=True, retro=False, take_over=False,
                  srt="/usr/bin/true", user_tmp=None, stage=4)
        kw.update(over)
        self.rc = flow.run(flow.FlowOptions(**kw), units or self.units(), config=config)
        self.assertIsNone(lifecycle.sprint_lock_holder(self.fp), "the supervisor locks are released")
        return self.rc

    @property
    def s(self):
        return flow.load(self.fp)

    def outcomes(self, run=None):
        return [(r["issue"], r["block"] or r["outcome"]) for r in self.s["items"] if run is None or r["run"] == run]

    def started(self):
        return [i for i, _ in self.spawned]

    def log(self, event=None):
        return [x for x in flow.read_log(self.fp) if event is None or x["event"] == event]

    def ended(self, state, why):
        s = self.s
        self.assertEqual((s["state"], s["halt"] if state == "halted" else s["finish"]), (state, why), self.out.getvalue())
        self.assertEqual(self.rc, 0 if state == "finished" else 4)


class Round(Case):
    def test_all_done_then_drained(self):
        """§2.1-10: the queue is taken from the top, one at a time; an empty queue idles, then finished:drained."""
        self.run_flow()
        self.ended("finished", "drained")
        self.assertEqual(self.started(), [101, 102, 103])
        self.assertEqual(self.outcomes(), [(101, "done"), (102, "done"), (103, "done")])
        self.assertEqual(self.spawned[0][1], ["dev", "--repo", REPO, "--issue", "101", "--mode", "unattended",
                                              "--checkout", self.tmp, "--foreground"], "the plain dev — no stack")
        s = self.s
        self.assertEqual((s["run"], s["account"], s["spent_usd"], s["failure_streak"]), (1, "acct-b", 4.5, 0))
        self.assertEqual(s["limits"], {"max_open_prs": 3, "max_human_waits": 3, "max_usd": 100.0, "max_issues": None,
                                       "every": 5, "idle_exit_s": 1200.0})
        self.assertGreaterEqual(s["waits"]["idle"], 1200.0)
        marker = flow.marker_object(self.tracker.markers[-1][1], "2026-12-09T03:00:00Z")
        self.assertEqual((marker["state"], marker["counts"]), ("finished:drained", {"done": 3}))
        self.assertNotIn("account", marker, "codes and numbers only")
        events = [x["event"] for x in self.log()]
        self.assertEqual(events[:3], ["flow-start", "base-check", "backpressure"])
        self.assertEqual(events[-1], "flow-end")
        self.assertEqual(events.count("member-start"), 3)
        self.assertTrue(all(i["config_sha256"] for i in s["items"]), "each item names the settings it started on")

    def test_switch_off_refuses(self):
        self.assertEqual(self.run_flow(config=None), 4)
        self.assertIn("refused: flow are switched off for this repository (features.flow", self.out.getvalue())
        self.assertIsNone(self.s)
        self.assertEqual(self.run_flow(config=ON, stage=3), 4)

    def test_max_issues(self):
        self.run_flow(max_issues=2)
        self.ended("finished", "max-issues")
        self.assertEqual(self.started(), [101, 102])

    def test_the_lock_is_the_sprint_lock(self):
        """§5 (FL-13): a sprint holding the repository lock keeps the flow from starting (exit 3), and back."""
        sp = pathsmod.SprintPaths(self.home, REPO, 700)
        lifecycle.acquire_sprint_lock(sp)
        try:
            opts = dict(repo=REPO, tracker=T, checkout=self.tmp, plugin_root=self.plugin, engine_home=self.home,
                        environ=self.env, out=self.out, window=None, max_open_prs=None, max_human_waits=None,
                        max_usd=None, max_issues=None, every=None, idle_exit_s=None, unattended=True, retro=False,
                        take_over=False, srt="/usr/bin/true", user_tmp=None, stage=4)
            self.assertEqual(flow.run(flow.FlowOptions(**opts), self.units(), config=ON), 3)
            self.assertIn("locked:", self.out.getvalue())
            self.assertIsNone(self.s, "nothing recorded")
        finally:
            lifecycle.release_sprint_lock(sp)
        lifecycle.acquire_sprint_lock(self.fp)
        try:
            with self.assertRaises(lifecycle.LockHeld):
                lifecycle.acquire_sprint_lock(sp)
        finally:
            lifecycle.release_sprint_lock(self.fp)

    def test_a_crashed_item_continues_first(self):
        """§4.3: an item a crash left (its row not ended, its state running) is continued first by the next run."""
        self.issues = [ready(101), ready(102)]
        crashed = TS.state(101, done=False, running=True)
        self.script[101] = [(0, crashed)]
        store.save_state(pathsmod.EnginePaths(self.home, REPO, 101), crashed)
        self.run_flow(max_issues=1)
        self.assertEqual(self.outcomes(), [(101, "failed")])
        self.spawned.clear()
        self.facts_seen.clear()
        self.issues = [ready(102)]
        self.script[101] = [(0, TS.state(101, pr=1001))]
        self.run_flow(max_issues=2)
        self.assertEqual(self.started()[0], 101, "this flow's own item first")
        self.assertEqual(self.spawned[0][1][:2], ["dev", "--repo"])
        self.assertEqual(self.s["run"], 2)
        self.assertEqual(self.outcomes(2), [(101, "done"), (102, "done")])
        self.assertEqual(self.facts_seen[0]["own"], [101])


class Waits(Case):
    def test_back_pressure_waits_then_goes_on(self):
        """§2.1-6: at max-open-prs it waits (10 min checks), and goes on when a PR is merged."""
        seen = {"n": 0}

        def prs(tr):
            seen["n"] += 1
            return [1, 2, 3] if seen["n"] <= 3 else [1, 2]
        self.tracker.prs = prs
        self.issues = [ready(101)]
        self.run_flow()
        self.ended("finished", "drained")
        self.assertEqual(self.started(), [101])
        events = self.log()
        first = next(i for i, x in enumerate(events) if x["event"] == "member-start")
        last_bp = [x for x in events[:first] if x["event"] == "backpressure"][-1]
        self.assertEqual(last_bp["data"], {"open": 2, "max": 3}, "M2: the count at the start is under the cap")
        waits = [x for x in self.log("wait") if (x.get("data") or {}).get("for") == "merge"]
        self.assertEqual(len(waits), 1, "one wait line for the whole wait")
        self.assertGreaterEqual(self.s["waits"]["merge"], 2 * defaults.FLOW_RECHECK_S)
        self.assertEqual(self.log("backpressure")[0]["data"], {"open": 3, "max": 3})

    def test_back_pressure_halts_after_a_day(self):
        self.tracker.prs = [1, 2, 3]
        self.run_flow()
        self.ended("halted", "backpressure")
        self.assertEqual(self.started(), [])
        self.assertGreaterEqual(self.t - NOON, defaults.FLOW_WAIT_MAX_S)

    def test_a_human_wait_cap(self):
        """§2.1-7: stopped items without an answer count; at the cap it waits, a day later it halts."""
        for n in (101, 102):
            self.script[n] = [(10, TS.state(n, done=False, stop={"reason": "plan-gate", "step": "plan"}))]
        self.run_flow(max_human_waits=2)
        self.ended("halted", "human-queue")
        self.assertEqual(self.started(), [101, 102])
        self.assertEqual(self.s["human_waits"], 2)
        self.assertEqual(self.s["failure_streak"], 0, "a stop the Issue demands counts no failure")

    def test_the_budget_is_never_passed(self):
        """§2.1-8 (FL-5): spent + the next item's absolute cap over --max-usd → halted before starting it."""
        self.script[101] = [(0, dict(TS.state(101, pr=1001), totals={"attempts": 1, "cost_usd": 10.0, "leader_calls": 0,
                                                                        "warnings": 0}))]
        self.run_flow(max_usd=40.0)
        self.ended("halted", "budget")
        self.assertEqual(self.started(), [101], "0 + 36.88 <= 40 starts the first; 10 + 36.88 > 40 not the second")
        self.assertEqual(self.s["spent_usd"], 10.0)

    def test_red_base_waits_for_a_new_sha(self):
        """§2.1-5: red → waits; checked again when the default branch moves; green → goes on."""
        calls = {"n": 0}

        def base_check(req):
            calls["n"] += 1
            return basecheck.BaseCheckResult(calls["n"] > 1, red=() if calls["n"] > 1 else ("test",), record="/x/r")
        self.issues = [ready(101)]
        moved = {"n": 0}
        real = self.git.fetch_branches

        def fetch(ctx, branches):
            moved["n"] += 1
            if moved["n"] == 3:
                self.git.heads["main"] = "c" * 40
            return real(ctx, branches)
        self.git.fetch_branches = fetch
        self.run_flow(units=self.units(base_check=base_check))
        self.ended("finished", "drained")
        self.assertEqual(calls["n"], 2, "the same sha is not checked twice")
        self.assertEqual(self.started(), [101])
        self.assertEqual([x["data"]["for"] for x in self.log("wait")][0], "base")

    def test_red_base_halts_after_a_day(self):
        self.base = basecheck.BaseCheckResult(False, red=("test",), record="/x/r")
        self.run_flow()
        self.ended("halted", "base-red")

    def test_quota_waits_up_to_a_day_else_halts(self):
        """§2.1-4: a quota stop → the next boundary waits for its reset and reruns it. 1.5.13 D (N2b, user decision
        01-01): a reset the engine read (the stop's reset_at — the session's rate_limit_event resetsAt) within
        FLOW_QUOTA_WAIT_MAX_S (24 h, was INFRA_WAIT_MAX_S 4 h) is waited for — waiting-for-quota, the time in status —
        then the flow goes on; further, or a reset not known, → halted quota."""
        self.assertEqual(defaults.FLOW_QUOTA_WAIT_MAX_S, 24 * 3600)
        reset = NOON + 2 * 3600
        stop = {"reason": "infra-stop", "detail": "quota", "step": "pr", "reset_at": reset}
        self.issues = [ready(101)]
        self.script[101] = [(10, TS.state(101, done=False, stop=stop)), (0, TS.state(101, pr=1001))]
        self.run_flow()
        self.ended("finished", "drained")
        self.assertEqual(self.outcomes(), [(101, "quota"), (101, "done")])
        self.assertEqual(self.spawned[1][1][:8], ["resume", "--repo", REPO, "--issue", "101", "--foreground",
                                                   "--answer", "rerun"])
        self.assertEqual(self.spawned[1][1][-2:], ["--sprint", str(T)], "the sprint seat: a quota rerun only")
        self.assertGreater(self.s["waits"]["quota"], 0)
        for hours, end in ((5, ("finished", "drained")), (23.5, ("finished", "drained")), (25, ("halted", "quota")),
                           (None, ("halted", "quota"))):
            self.spawned.clear()
            os.unlink(self.fp.state)
            stop = {"reason": "infra-stop", "detail": "quota", "step": "pr"}
            if hours is not None:
                stop["reset_at"] = self.t + hours * 3600
            self.script[101] = [(10, TS.state(101, done=False, stop=stop)), (0, TS.state(101, pr=1001))]
            store.save_state(pathsmod.EnginePaths(self.home, REPO, 101), TS.state(101, done=False, running=True))
            t0, n0 = self.t, len(self.log("wait"))
            self.run_flow()
            self.ended(*end)
            waited = [x for x in self.log("wait")[n0:] if x["data"]["for"] == "quota"]
            if end[0] == "finished":
                self.assertEqual(self.outcomes()[-2:], [(101, "quota"), (101, "done")], hours)
                self.assertGreaterEqual(self.t, stop["reset_at"], "the rerun comes after the reset")
                self.assertEqual(waited[-1]["data"]["until"], store.now_ts(stop["reset_at"]))
                self.assertGreaterEqual(self.s["waits"]["quota"], stop["reset_at"] - t0 - 3600)
            else:
                self.assertEqual(len(self.spawned), 1, f"{hours}: nothing reran")
                self.assertEqual(waited, [], f"{hours}: no wait")

    def test_the_quota_wait_shows_its_reset(self):
        """1.5.13 D (N2b): `flow status` of a flow waiting for its quota says until when (flow.json quota_reset_at)."""
        self.issues = [ready(101)]
        self.script[101] = [(0, TS.state(101, pr=1001))]
        self.run_flow()
        rep = flow.status_report(self.fp)
        self.assertNotIn("(the quota's reset)", flow.status_text(rep))
        rep["flow"].update(state="waiting-for-quota", finish=None, quota_reset_at=NOON + 20 * 3600)
        self.assertIn(f"- run 1: waiting-for-quota until {store.now_ts(NOON + 20 * 3600)} (the quota's reset)",
                      flow.status_text(rep))


class Halts(Case):
    def test_two_engine_failures_in_a_row(self):
        """§2.2 (FL-6): failed, then an engine-caused stop → halted failure-streak."""
        self.script[101] = [(1, None)]
        self.script[102] = [(10, TS.state(102, done=False, stop={"reason": "session-limit"}))]
        self.run_flow()
        self.ended("halted", "failure-streak")
        self.assertEqual(self.outcomes(), [(101, "failed"), (102, "stopped")])

    def test_a_done_item_resets_the_streak(self):
        self.script[101] = [(1, None)]
        self.script[103] = [(1, None)]
        self.run_flow()
        self.ended("finished", "drained")
        self.assertEqual(self.outcomes(), [(101, "failed"), (102, "done"), (103, "failed")])

    def test_signal_ends_after_the_running_item(self):
        def spawn_then_term(issue, tail):
            os.kill(os.getpid(), signal.SIGTERM)
        self.on_spawn = spawn_then_term
        self.run_flow()
        self.ended("halted", "signal")
        self.assertEqual(self.outcomes(), [(101, "done")])

    def test_a_changed_engine_halts(self):
        self.on_spawn = lambda issue, tail: self.write_plugin("x = 2\n")
        self.run_flow()
        self.ended("halted", "engine-error")
        self.assertEqual(self.started(), [101])

    def test_boundary_stop_halts(self):
        self.script[101] = [(10, TS.state(101, done=False, stop={"reason": "canary-failed"}))]
        self.run_flow()
        self.ended("halted", "boundary")

    def test_other_host(self):
        self.tracker.run = {"id": 8001, "data": {"host": "elsewhere", "state": "running"}}
        self.run_flow()
        self.ended("halted", "other-host")
        self.assertEqual(self.started(), [])
        self.tracker.run = {"id": 8001, "data": {"host": "elsewhere", "state": "halted:signal"}}
        self.run_flow()
        self.ended("finished", "drained")

    def test_engine_busy_waits_as_idle(self):
        """FL-9: another engine of this repository runs → nothing starts (the queue is empty, it idles)."""
        self.busy = [55]
        self.issues = lambda case: [dict(ready(101), labels=["guild:ready"])]

        def facts(gh, home, repo, *, own, answered, now):
            got, extra = Case.facts(self, gh, home, repo, own=own, answered=answered, now=now)
            if self.t - NOON > 1800:
                got["busy"] = []
            return got, extra
        self.run_flow(units=self.units(facts=facts), idle_exit_s=7200.0)
        self.ended("finished", "drained")
        self.assertEqual(self.started(), [101])
        self.assertEqual(self.log("queue")[0]["data"]["skipped"], {"101": "engine-busy"})

    def test_a_passed_item_s_retry_after_holds_nothing(self):
        """1.5.13 D (review of X2): an item this run passed (it stopped) is not picked again in the run — a skip of it
        that passes on its own (an epic-waiting's retry-after) does not hold the flow: the queue drains."""
        self.issues = [ready(101)]
        self.script[101] = [(10, TS.state(101, done=False, stop={"reason": "plan-gate"}))]

        def facts(gh, home, repo, *, own, answered, now):
            got, extra = Case.facts(self, gh, home, repo, own=own, answered=answered, now=now)
            if self.started():
                got["epics_on"] = True
                got["issues"] = [dict(x, labels=list(x.get("labels") or ()) + ["guild:children"]) for x in got["issues"]]
                got["local"][101] = dict(got["local"].get(101) or {}, epic_waiting_until=now + 600)
            return got, extra
        self.run_flow(units=self.units(facts=facts), idle_exit_s=1200.0)
        self.ended("finished", "drained")
        self.assertEqual(self.started(), [101])
        self.assertTrue(any(s["reason"] == "retry-after" for q in self.log("queue")[1:2]
                            for s in [{"reason": r} for r in q["data"]["skipped"].values()]))
        self.assertFalse([w for w in self.log("wait") if "nothing to start now" in (w.get("note") or "")])

    def busy_until(self, seconds):
        def facts(gh, home, repo, *, own, answered, now):
            got, extra = Case.facts(self, gh, home, repo, own=own, answered=answered, now=now)
            if seconds is not None and self.t - NOON > seconds:
                got["busy"] = []
            return got, extra
        return facts

    def test_engine_busy_is_not_drained(self):
        """1.4.3 (word_app flow run 2, 12-11): engine-busy is 'not now' — an empty queue of it alone idles past
        --idle-exit and the Issue is taken when the other engine ends; drained only after that."""
        self.busy, self.issues = [55], [ready(101)]
        at = []
        self.on_spawn = lambda issue, tail: at.append(self.t - NOON)
        self.run_flow(units=self.units(facts=self.busy_until(3 * 3600)), idle_exit_s=1200.0)
        self.ended("finished", "drained")
        self.assertEqual(self.started(), [101], "taken after three hours of engine-busy (idle-exit 20 min)")
        self.assertGreater(at[0], 3 * 3600)
        waits = self.log("wait")
        self.assertEqual(waits[0]["data"]["for"], "idle", "shown as idle")
        self.assertIn("#101 engine-busy", waits[0]["note"])
        self.assertGreaterEqual(self.s["waits"]["idle"], 3 * 3600 + 1200)

    def test_engine_busy_for_a_day_halts(self):
        """FL-4: the wait for a skip that passes on its own is a wait like the others — a day, then halted:idle-wait."""
        self.busy, self.issues = [55], [ready(101)]
        self.run_flow(units=self.units(facts=self.busy_until(None)), idle_exit_s=1200.0)
        self.ended("halted", "idle-wait")
        self.assertEqual(self.started(), [])
        self.assertGreaterEqual(self.t - NOON, defaults.FLOW_WAIT_MAX_S)
        self.assertLess(self.t - NOON, defaults.FLOW_WAIT_MAX_S + 2 * defaults.FLOW_RECHECK_S)

    def test_only_standing_skips_drain(self):
        """'Not for this flow' (a kind, a person's act) alone → drained after --idle-exit, as before."""
        self.issues = [ready(101, "type:docs"), ready(102, "guild:needs-human"), ready(103, body="Depends on: #9")]

        def facts(gh, home, repo, *, own, answered, now):
            got, extra = Case.facts(self, gh, home, repo, own=own, answered=answered, now=now)
            got["deps"] = {103: [9]}
            return got, extra
        self.run_flow(units=self.units(facts=facts), idle_exit_s=1200.0)
        self.ended("finished", "drained")
        self.assertEqual(self.started(), [])
        self.assertLess(self.t - NOON, 1200 + 2 * defaults.FLOW_RECHECK_S)
        self.assertEqual(self.log("queue")[0]["data"]["skipped"],
                         {"101": "excluded-kind", "102": "needs-human", "103": "dep-unmerged"})

    def test_the_drained_clock_starts_after_the_busy_wait(self):
        """Busy for two hours, then the Issue is taken elsewhere (standing): --idle-exit counts from then, not from
        the first empty queue."""
        self.busy = [55]
        self.issues = lambda case: [ready(101, *(("guild:done",) if case.t - NOON > 7200 else ()))]
        self.run_flow(units=self.units(facts=self.busy_until(None)), idle_exit_s=1200.0)
        self.ended("finished", "drained")
        self.assertEqual(self.started(), [])
        self.assertGreaterEqual(self.t - NOON, 7200 + 1200)


class Answers(Case):
    """F1-5 (§4.2): a person's answer goes to the flow's inbox; the supervisor runs it before every other new item."""

    def test_an_answered_stop_runs_first_and_its_answer_is_spent(self):
        self.issues = [ready(101), ready(102)]
        self.script[101] = [(10, TS.state(101, done=False, stop={"reason": "blocked", "step": "pr"})),
                            (0, TS.state(101, pr=1001))]

        def answer_after_first(issue, tail):
            if issue == 102 and not os.path.exists(self.fp.answer_file(101)) and tail[0] == "dev":
                flow.write_answer(self.fp, 101, {"answer": "rerun", "step": "pr", "note": "the token is back"})
        self.on_spawn = answer_after_first
        self.issues = [ready(101), ready(102), ready(103)]
        self.run_flow()
        self.ended("finished", "drained")
        self.assertEqual(self.started(), [101, 102, 101, 103], "the answered stop before #103")
        tail = self.spawned[2][1]
        self.assertEqual(tail[:8], ["resume", "--repo", REPO, "--issue", "101", "--foreground", "--answer", "rerun"])
        self.assertEqual(tail[8:10], ["--step", "pr"])
        self.assertEqual(tail[10], "--note-file")
        self.assertFalse(os.path.exists(self.fp.answer_file(101)), "the answer is spent")
        self.assertFalse(os.path.exists(tail[11]))
        self.assertEqual([r["action"] for r in self.s["items"] if r["issue"] == 101], ["dev", "answer"])
        self.assertEqual(self.log("answer")[0]["data"], {"answer": "rerun"})

    def test_an_answer_is_not_a_human_wait(self):
        self.script[101] = [(10, TS.state(101, done=False, stop={"reason": "blocked", "step": "pr"}))]
        self.issues = [ready(101)]
        self.run_flow(max_issues=1)
        self.assertEqual(self.s["human_waits"], 1)
        r = flow._Run.__new__(flow._Run)
        r.o, r.sp, r.s = type("O", (), {"engine_home": self.home, "repo": REPO})(), self.fp, self.s
        self.assertEqual(r.human_queue(), 1)
        flow.write_answer(self.fp, 101, {"answer": "rerun"})
        self.assertEqual(r.human_queue(), 0)
        self.assertEqual(flow.in_progress(pathsmod.FlowPaths(self.home, REPO)), [101])
        self.assertTrue(flow.stopped_item(pathsmod.FlowPaths(self.home, REPO), 101))
        self.assertFalse(flow.stopped_item(pathsmod.FlowPaths(self.home, REPO), 102))


class Checkpoints(Case):
    """F1-6 (§3 C1–C3): every `every` done items close a segment — its file, one tracker comment, evolve_due; the flow
    goes on."""

    def test_the_fifth_done_item(self):
        self.issues = [ready(n) for n in range(101, 108)]
        self.script[103] = [(10, TS.state(103, done=False, stop={"reason": "plan-gate", "step": "plan"}))]
        self.signals = 7
        self.run_flow()
        self.ended("finished", "drained")
        s = self.s
        self.assertEqual((s["segment"], s["until_checkpoint"], s["evolve_due"]), (2, 4, True))
        with open(self.fp.segment_file(1), encoding="utf-8") as f:
            seg = json.load(f)
        self.assertEqual(seg["counts"], {"done": 5, "stopped": 1})
        self.assertEqual([m["issue"] for m in seg["members"]], [101, 102, 103, 104, 105, 106])
        self.assertEqual((seg["evolve_signals"], seg["evolve_due"], seg["max_open_prs"]), (7, True, 0))
        self.assertEqual(set(seg["waits"]), {"window", "quota", "base", "merge", "human", "idle"})
        self.assertEqual(len(self.tracker.comments), 1, "one comment per checkpoint")
        text = self.tracker.comments[0]
        self.assertIn("**Guild (gld) flow checkpoint 1**", text)
        self.assertIn("- items: done 5 · stopped 1\n", text)
        self.assertIn("- evolve: due (`/gld evolve`) — 7 open signals\n", text)
        self.assertEqual(self.log("checkpoint")[0]["data"], {"segment": 1, "done": 5, "closed": 0, "evolve_due": True,
                                                              "evolve_signals": 7})
        self.assertEqual(self.started(), list(range(101, 108)), "the flow went on after the checkpoint")
        self.assertEqual([r["segment"] for r in s["items"]], [1] * 6 + [2])

    def test_the_segments_waits_of_people(self):
        """1.5.0 item 1 (rt2): the file's `facts` are flow facts' medians of the segment's items, read within the
        boundary's read limit; GitHub not answering is nulls and a warning, never a stop."""
        from tests.test_flowqueue import FakeGh

        def pulls(n, merged):
            return [{"number": 900 + n, "state": "closed" if merged else "open", "merged_at": merged,
                     "closed_at": merged, "created_at": "2026-12-09T04:00:00Z", "draft": False,
                     "head": {"ref": f"gld/{n}", "sha": "a" * 40}, "base": {"ref": "main"}}]
        ends = {101: "2026-12-09T05:00:00Z", 102: "2026-12-09T07:00:00Z", 103: None}
        gh = FakeGh({f"pulls?head=acme%3Agld%2F{n}&state=all": pulls(n, end) for n, end in ends.items()})
        self.tracker.segment_facts = lambda _, fp, k: flow.FlowTracker.segment_facts(gh, fp, k)
        self.run_flow(every=3)
        with open(self.fp.segment_file(1), encoding="utf-8") as f:
            seg = json.load(f)
        self.assertEqual({k: seg["facts"][k] for k in ("review_closed", "answer_wait_median_s", "answer_closed", "unread")},
                         {"review_closed": 2, "answer_wait_median_s": None, "answer_closed": 0, "unread": 0})
        self.assertGreaterEqual(seg["facts"]["review_wait_median_s"], 7200.0)
        self.setUp()
        self.tracker.seg_facts = ValueError("no answer")
        self.run_flow(every=3)
        self.ended("finished", "drained")
        with open(self.fp.segment_file(1), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["facts"], tune.NO_FACTS)
        self.assertIn("the review and answer waits were not read", self.log("warning")[0]["note"])

    def test_not_due(self):
        self.issues = [ready(n) for n in range(101, 106)]
        for signals, prs, due in ((4, [], False), (5, [9], False), (None, [], False), (5, [], True)):
            with self.subTest(signals=signals, prs=prs):
                self.setUp()
                self.issues = [ready(n) for n in range(101, 106)]
                self.signals = signals
                self.tracker.engine_prs = (lambda gh, prs=prs: [{"number": n, "head": f"gld/evolve-{n}", "draft": False}
                                                                for n in prs])
                self.run_flow(every=5)
                self.assertEqual(self.s["evolve_due"], due)

    def test_every_and_segment_survive_a_rerun(self):
        self.issues = [ready(101), ready(102)]
        self.run_flow(every=3)
        self.assertEqual((self.s["segment"], self.s["until_checkpoint"]), (1, 1))
        self.issues = [ready(103)]
        self.run_flow()
        self.assertEqual((self.s["segment"], self.s["until_checkpoint"], self.s["limits"]["every"]), (2, 3, 3))
        self.assertTrue(os.path.exists(self.fp.segment_file(1)))


class FlowEvolve(Case):
    """F1-11 (§3 C4b, FL-7): with features.flow-evolve (and flow) on the base's settings, a due checkpoint's evolve is
    the next item — a headless `claude -p` whose argv, env and cost are all that is checked (it never runs here)."""

    EVOLVE_ON = {"format": 1, "features": {"flow": True, "flow-evolve": True}}

    def setUp(self):
        super().setUp()
        self.issues = [ready(n) for n in range(101, 107)]
        self.signals = 7

    def base_settings(self, obj):
        self.git.config = ("100644", "x", (json.dumps(obj) + "\n").encode())

    def test_off_it_is_only_shown(self):
        """flow on, flow-evolve off (the default): evolve_due is shown, nothing is spawned for it."""
        self.base_settings(ON)
        self.run_flow()
        self.ended("finished", "drained")
        self.assertEqual(self.evolves, [])
        self.assertTrue(self.s["evolve_due"])
        self.assertEqual(self.log("evolve"), [])
        self.assertIn("- evolve: due (`/gld evolve`) — 7 open signals\n", self.tracker.comments[0])

    def test_on_the_flow_runs_it_once(self):
        self.base_settings(self.EVOLVE_ON)
        self.evolve_output = 'some stderr\n{"type": "result", "subtype": "success", "total_cost_usd": 3.25}\n'
        self.run_flow(config=self.EVOLVE_ON)
        self.ended("finished", "drained")
        self.assertEqual(len(self.evolves), 1, "one evolve per due checkpoint")
        ev = self.evolves[0]
        self.assertEqual(ev["argv"], ["claude", "-p", "/guild-plugin:gld evolve", "--output-format", "json",
                                      "--permission-mode", "default", "--max-budget-usd", "20.0"])
        self.assertEqual(ev["env"]["GLD_UNATTENDED"], "1")
        self.assertEqual(ev["env"]["CLAUDE_CONFIG_DIR"], self.env["CLAUDE_CONFIG_DIR"], "the run's own account")
        self.assertEqual(ev["cwd"], self.tmp)
        self.assertEqual((ev["log"], ev["rc"]), (self.fp.evolve_log(1), self.fp.evolve_rc(1)))
        self.assertNotIn("GLD_UNATTENDED", self.env, "the flow's own environment is not changed")
        self.assertEqual(self.started(), list(range(101, 107)), "the flow went on after it")
        s = self.s
        self.assertFalse(s["evolve_due"], "handled — the next checkpoint counts again")
        self.assertEqual(s["spent_usd"], round(6 * 1.5 + 3.25, 6), "its cost is the run's spend")
        self.assertEqual([x["data"] for x in self.log("evolve")],
                         [{"segment": 1, "rc": 0, "cost_usd": 3.25, "counted_usd": 3.25}])
        events = [x["event"] for x in self.log()]
        self.assertLess(events.index("checkpoint"), events.index("evolve"))
        self.assertLess(events.index("evolve"), [i for i, e in enumerate(events) if e == "member-start"][5],
                        "before the next item")
        self.assertIn("- evolve: due — the flow runs `/gld evolve` (features.flow-evolve) — 7 open signals\n",
                      self.tracker.comments[0])

    def test_an_unread_cost_counts_the_cap(self):
        self.base_settings(self.EVOLVE_ON)
        self.evolve_rc = 1
        self.run_flow(config=self.EVOLVE_ON)
        self.assertEqual(self.log("evolve")[0]["data"], {"segment": 1, "rc": 1, "cost_usd": None, "counted_usd": 20.0})
        self.assertEqual(self.s["spent_usd"], round(6 * 1.5 + 20.0, 6))
        self.assertEqual(self.s["failure_streak"], 0, "an evolve is not an Issue item: no failure streak")

    def test_not_when_it_does_not_run(self):
        for name, settings, over, prs in (
                ("needs flow on the base", {"format": 1, "features": {"flow-evolve": True}}, {}, []),
                ("a --retro conversation runs it", self.EVOLVE_ON, {"retro": True}, []),
                ("an evolve PR is open", self.EVOLVE_ON, {}, [9])):
            with self.subTest(name):
                self.setUp()
                self.base_settings(settings)
                self.tracker.engine_prs = (lambda gh, prs=prs: [{"number": n, "head": f"gld/evolve-{n}",
                                                                 "draft": False} for n in prs])
                self.run_flow(config=self.EVOLVE_ON, **over)
                self.assertEqual(self.evolves, [])

    def test_the_budget_holds_for_it(self):
        """spent + the evolve's cap over --max-usd → halted budget before it starts (never over)."""
        self.base_settings(self.EVOLVE_ON)
        totals = {"attempts": 1, "cost_usd": 18.0, "leader_calls": 0, "warnings": 0}
        self.script[101] = [(0, TS.state(101, pr=1001, totals=totals))]
        self.run_flow(config=self.EVOLVE_ON, max_usd=37.5, every=1)   # 0 + 36.88 <= 37.5, then 18 + 20 > 37.5
        self.ended("halted", "budget")
        self.assertEqual(self.evolves, [])
        self.assertIn("for the checkpoint's evolve", self.log("halt")[0]["note"])

    def test_the_argv_has_no_bypass(self):
        from gxengine import render
        argv = flow.evolve_argv()
        for bad in render.FORBIDDEN_FLAGS + ("--allowed-tools",):
            self.assertNotIn(bad, argv)
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "default")


class Tune(Case):
    """1.5.0 item 1 (v150/1-retro-tune-design.md §3, §8): with features.retro-tune (and flow) on the base's settings a
    checkpoint moves one cap by one step, the next one judges it; the ledger, flow.json's limits, the comment. Here the
    reviews are slow (72 h and more), so max_open_prs goes down."""

    TUNE_ON = {"format": 1, "features": {"flow": True, "retro-tune": True}}

    def setUp(self):
        super().setUp()
        self.issues = [ready(n) for n in range(101, 107)]
        self.settings(self.TUNE_ON)
        self.reviews(None, 80, 60)

    def settings(self, obj):
        self.git.config = ("100644", "x", (json.dumps(obj) + "\n").encode())

    def reviews(self, *hours):
        self.tracker.seg_facts = {k: {"review_wait_median_s": None if h is None else h * 3600.0, "review_closed": 2}
                                  for k, h in enumerate(hours, 1)}

    def segment(self, k):
        with open(self.fp.segment_file(k), encoding="utf-8") as f:
            return json.load(f)

    def caps(self):
        """The open-PR cap at each item start."""
        return [x["data"]["max"] for x in self.log("backpressure")][:len(self.started())]

    def ledger(self):
        return [(r["kind"], r["knob"], r.get("to")) for r in tune.read(self.fp)]

    def test_off_nothing_changes(self):
        """The switch off (the default): the caps are byte for byte what they were, no ledger, no word of it anywhere."""
        self.settings(ON)
        self.run_flow(every=2)
        self.ended("finished", "drained")
        self.assertEqual(self.s["limits"], {"max_open_prs": 3, "max_human_waits": 3, "max_usd": 100.0, "max_issues": None,
                                            "every": 2, "idle_exit_s": 1200.0})
        self.assertFalse(os.path.exists(self.fp.tune))
        self.assertNotIn("tune", self.segment(2))
        self.assertNotIn("tune", self.log("checkpoint")[1]["data"])
        self.assertNotIn("- tune:", self.tracker.comments[1])

    def test_it_needs_flow_on_the_base(self):
        self.settings({"format": 1, "features": {"retro-tune": True}})
        self.run_flow(every=2)
        self.assertFalse(os.path.exists(self.fp.tune))

    def test_a_change_holds_from_the_next_item_and_is_kept(self):
        self.run_flow(every=2)
        self.ended("finished", "drained")
        self.assertEqual(self.caps(), [3, 3, 3, 3, 2, 2], "the first segment has nothing to compare with")
        self.assertEqual(self.ledger(), [("applied", "max_open_prs", 2), ("evaluated", "max_open_prs", None)])
        self.assertEqual(tune.read(self.fp)[1]["verdict"], "kept")
        lim = self.s["limits"]
        self.assertEqual((lim["max_open_prs"], lim["source"]), (2, {
            "max_open_prs": "tune:t:2:max_open_prs", "max_human_waits": "default", "every": "flag"}))
        self.assertIn("- tune: no change\n", self.tracker.comments[0])
        self.assertIn("- tune: max_open_prs 3→2 (review_wait_h 80)\n", self.tracker.comments[1])
        self.assertIn("- tune: eval t:2:max_open_prs kept (review_wait_h 80→60)\n", self.tracker.comments[2])
        self.assertEqual(self.segment(2)["tune"][0]["id"], "t:2:max_open_prs")
        self.assertEqual(self.log("checkpoint")[1]["data"]["tune"],
                         [{"kind": "applied", "id": "t:2:max_open_prs", "knob": "max_open_prs", "from": 3, "to": 2}])
        self.issues = [ready(107)]
        self.spawned.clear()
        self.run_flow()
        self.assertEqual(self.s["limits"]["max_open_prs"], 2, "the next run goes on with it")

    def test_worse_is_taken_back_by_the_engine(self):
        self.reviews(None, 80, 100)
        self.issues = [ready(n) for n in range(101, 109)]
        self.run_flow(every=2)
        self.assertEqual(self.caps(), [3, 3, 3, 3, 2, 2, 3, 3])
        self.assertEqual(self.ledger(), [("applied", "max_open_prs", 2), ("evaluated", "max_open_prs", None),
                                         ("reverted", "max_open_prs", 3)])
        self.assertEqual(self.s["limits"]["source"]["max_open_prs"], "default")
        self.assertIn("- tune: eval t:2:max_open_prs worse (review_wait_h 80→100) · max_open_prs 2→3 taken back by the "
                      "engine\n", self.tracker.comments[2])

    def test_status_and_report_show_it(self):
        """§4: every automatic change is in the status and the report (the flow retro's table), nothing without one."""
        self.settings(ON)
        self.run_flow(every=2)
        rep = flow.status_report(self.fp)
        self.assertIsNone(rep["tune"])
        self.assertNotIn("adjusted", flow.status_text(rep))
        self.assertEqual((flow.report_object(self.fp)["tune"], flow.report_object(self.fp)["adjustments"]), (None, []))
        self.setUp()
        self.run_flow(every=2)
        tune.append(self.fp, tune.human_freeze(tune.read(self.fp), "every", at=store.now_ts(), segment=4))
        rep = flow.status_report(self.fp)
        self.assertEqual(([a["state"] for a in rep["tune"]["active"]], rep["tune"]["frozen"]), (["kept"], ["every"]))
        self.assertIn("- adjusted by the engine: max_open_prs 3→2 (t:2:max_open_prs, kept) · frozen: every\n",
                      flow.status_text(rep))
        got = flow.report_object(self.fp)
        self.assertEqual([(a["knob"], a["from"], a["to"], a["state"]) for a in got["adjustments"]],
                         [("max_open_prs", 3, 2, "kept")])
        with open(self.fp.tune, "a", encoding="utf-8") as f:
            f.write("{\n")
        self.assertIsNone(flow.status_report(self.fp)["tune"], "a broken ledger does not break the view")

    def test_a_halt_since_takes_it_back(self):
        """The flow ended halted:failure-streak after the change: the next checkpoint (a later run's) blames it."""
        for n in (105, 106):
            self.script[n] = [(1, None)]
        self.run_flow(every=2)
        self.ended("halted", "failure-streak")
        self.script.clear()
        self.issues = [ready(107), ready(108)]
        self.run_flow()
        self.assertEqual(self.ledger()[-2:], [("evaluated", "max_open_prs", None), ("reverted", "max_open_prs", 3)])
        self.assertEqual(tune.read(self.fp)[-2]["why"], "halt:failure-streak")

    def test_a_persons_flag_wins(self):
        self.run_flow(every=2, max_open_prs=3)
        self.assertEqual(self.ledger(), [], "the flagged cap is not touched in this run")
        self.setUp()
        self.run_flow(every=2)
        self.assertEqual(self.s["limits"]["max_open_prs"], 2)
        self.issues = [ready(107)]
        self.run_flow(max_open_prs=4)
        self.assertEqual((self.s["limits"]["max_open_prs"], self.s["limits"]["source"]["max_open_prs"]), (4, "flag"))
        self.assertEqual(self.ledger()[-1], ("pinned", "max_open_prs", 4))
        self.issues = [ready(108)]
        self.run_flow()
        self.assertEqual((self.s["limits"]["max_open_prs"], self.s["limits"]["source"]["max_open_prs"]), (4, "earlier"),
                         "and the adjustment of before it does not come back")

    def test_a_person_takes_it_back_while_the_flow_runs(self):
        def revert(issue, tail):
            if issue == 105:
                tune.append(self.fp, tune.human_revert(tune.read(self.fp), at=store.now_ts(), segment=3))
        self.on_spawn = revert
        self.run_flow(every=2)
        self.assertEqual(self.caps(), [3, 3, 3, 3, 2, 3], "from the next item boundary")
        self.assertEqual(self.ledger(), [("applied", "max_open_prs", 2), ("reverted", "max_open_prs", 3)],
                         "and nothing is judged any more")

    def test_switched_off_the_caps_stay_until_a_reset(self):
        self.run_flow(every=2)
        self.settings(ON)
        self.issues = [ready(107)]
        self.run_flow()
        self.assertEqual(self.s["limits"]["max_open_prs"], 2)
        self.assertNotIn("source", self.s["limits"])
        tune.append(self.fp, tune.human_reset(tune.read(self.fp), at=store.now_ts(), segment=4))
        self.issues = [ready(108)]
        self.run_flow()
        self.assertEqual(self.s["limits"]["max_open_prs"], 3)

    def test_a_ledger_that_does_not_read_changes_nothing(self):
        os.makedirs(self.fp.dir)
        with open(self.fp.tune, "w", encoding="utf-8") as f:
            f.write("{\n")
        self.run_flow(every=2)
        self.ended("finished", "drained")
        self.assertEqual(self.s["limits"]["max_open_prs"], 3)
        self.assertIn("the tune ledger was not used", self.log("warning")[0]["note"])
        with open(self.fp.tune, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{\n")


class Health(Case):
    """1.4.0 merge 2 (wiring c): with features.health-facts on the base's settings, every checkpoint calls the health
    unit (scan, then propose with health-propose, else candidates), with --backpressure when the merge queue is full;
    off, nothing is called and the segment, log and comment are as before."""

    def setUp(self):
        super().setUp()
        self.issues = [ready(n) for n in range(101, 107)]

    def base_settings(self, features):
        self.git.config = ("100644", "x", (json.dumps({"format": 1, "features": dict(features, flow=True)})
                                           + "\n").encode())

    def segment(self, k=1):
        with open(self.fp.segment_file(k), encoding="utf-8") as f:
            return json.load(f)

    def test_off_nothing_is_called(self):
        self.base_settings({})
        self.run_flow()
        self.ended("finished", "drained")
        self.assertEqual(self.healths, [])
        self.assertNotIn("health", self.segment())
        self.assertNotIn("health", self.log("checkpoint")[0]["data"])
        self.assertNotIn("- health:", self.tracker.comments[0])

    def test_facts_only_reads_the_candidates(self):
        self.base_settings({"health-facts": True})
        self.run_flow()
        self.ended("finished", "drained")
        self.assertEqual(self.healths, [{"repo": REPO, "checkout": self.tmp, "propose": False, "backpressure": False}])
        h = self.segment()["health"]
        self.assertEqual((h["scan"], h["action"], h["allowed"], h["made"], h["backpressure"]),
                         ("0123456789ab", "candidates", 1, [], False))
        self.assertEqual(self.log("checkpoint")[0]["data"]["health"], h)
        self.assertIn("- health: scan `0123456789ab` · candidates allowed 1\n", self.tracker.comments[0])
        self.assertEqual(self.started(), list(range(101, 107)), "the flow went on")

    def test_propose_makes_and_the_comment_names_it(self):
        self.base_settings({"health-facts": True, "health-propose": True})
        self.run_flow()
        self.assertEqual([h["propose"] for h in self.healths], [True])
        self.assertIn("- health: scan `0123456789ab` · propose allowed 1 · made #501\n", self.tracker.comments[0])

    def test_a_full_merge_queue_is_back_pressure(self):
        """The queue is counted again at the checkpoint: each done item leaves its PR open, so after the fifth the
        queue is full (5 >= --max-open-prs 5) → --backpressure (the device makes nothing); with room, none."""
        for cap, full in ((6, False), (5, True)):
            with self.subTest(cap=cap):
                self.setUp()
                self.base_settings({"health-facts": True, "health-propose": True})
                prs = []
                self.tracker.engine_prs = lambda gh, prs=prs: [{"number": n, "head": f"gld/{n}", "draft": False}
                                                               for n in prs]

                def done(issue, prs=prs):
                    def act(on_tick):
                        prs.append(issue)
                        return 0, TS.state(issue, pr=900 + issue)
                    return [act]
                for n in range(101, 107):
                    self.script[n] = done(n)
                self.run_flow(max_open_prs=cap)
                self.assertEqual([h["backpressure"] for h in self.healths], [full])
                self.assertEqual(self.segment()["health"]["backpressure"], full)
                if full:
                    self.assertIn("(blocked: backpressure)", self.tracker.comments[0])

    def test_the_unit_runs_scan_then_propose_or_candidates(self):
        """health_checkpoint itself: two `engine.py health` child processes in the checkout (a fake engine.py here)."""
        calls = os.path.join(self.tmp, "calls.jsonl")
        self.write_plugin("import json, sys\n"
                          f"open({calls!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                          "a = sys.argv[1:]\n"
                          "made = [{'path': 'x', 'number': 7, 'status': 'created'}, "
                          "{'path': 'y', 'number': 8, 'status': 'exists'}]\n"
                          "print(json.dumps({'sha': 'f' * 40} if a[1] == 'scan' else dict({'allowed': 1, "
                          "'blocked_by': []}, **({'created': made} if a[1] == 'propose' else {}))))\n")
        got = flow.health_checkpoint(REPO, self.tmp, self.env, self.plugin, propose=True, backpressure=True)
        self.assertEqual(got, {"scan": "f" * 12, "action": "propose", "allowed": 1, "blocked_by": [], "made": [7],
                               "error": None})
        got = flow.health_checkpoint(REPO, self.tmp, self.env, self.plugin, propose=False, backpressure=False)
        self.assertEqual((got["action"], got["made"]), ("candidates", []))
        with open(calls, encoding="utf-8") as f:
            argvs = [json.loads(x) for x in f]
        self.assertEqual(argvs, [
            ["health", "scan", "--git", self.tmp, "--repo", REPO, "--json"],
            ["health", "propose", "--git", self.tmp, "--github", "--backpressure", "--repo", REPO, "--json"],
            ["health", "scan", "--git", self.tmp, "--repo", REPO, "--json"],
            ["health", "candidates", "--github", "--repo", REPO, "--json"]])
        for args in argvs:                                 # the real parser takes each of them
            cli.build_parser().parse_args(args)
        self.write_plugin("import sys\nsys.exit(4)\n")
        self.assertEqual(flow.health_checkpoint(REPO, self.tmp, self.env, self.plugin, propose=True,
                                                backpressure=False)["error"], "scan")

    def test_requires_health_facts(self):
        """health-propose alone (without health-facts) is not enabled: nothing is called."""
        self.base_settings({"health-propose": True})
        self.run_flow()
        self.assertEqual(self.healths, [])

    def test_a_scan_that_did_not_answer(self):
        self.base_settings({"health-facts": True})
        self.health_answer = {"scan": None, "action": "candidates", "allowed": None, "blocked_by": [], "made": [],
                              "error": "scan"}
        self.run_flow()
        self.ended("finished", "drained")
        self.assertIn("- health: scan did not answer\n", self.tracker.comments[0])


class Maintenance(Case):
    """1.5.0 item 2 (v150/2-maintenance-slot-design.md §5): with features.maintenance (and flow) on the base's
    settings, the collector runs before the first item and at every checkpoint; off, it is never called."""

    def setUp(self):
        super().setUp()
        self.issues = [ready(n) for n in range(101, 107)]

    def base_settings(self, features):
        self.git.config = ("100644", "x", (json.dumps({"format": 1, "features": dict(features, flow=True)})
                                           + "\n").encode())

    def segment(self, k=1):
        with open(self.fp.segment_file(k), encoding="utf-8") as f:
            return json.load(f)

    def test_off_nothing_is_called(self):
        self.base_settings({})
        self.run_flow()
        self.ended("finished", "drained")
        self.assertEqual(self.maints, [])
        self.assertEqual(self.log("maintenance"), [])
        self.assertNotIn("maintenance", self.segment())
        self.assertNotIn("- maintenance:", self.tracker.comments[0])
        self.assertNotIn("maintenance", self.s, "mt7: flow.json as before")
        self.assertNotIn("maintenance_share", self.s["limits"], "rt7: no share cap")

    def test_at_the_start_and_every_checkpoint(self):
        self.base_settings({"maintenance": True})
        self.run_flow()
        self.ended("finished", "drained")
        self.assertEqual(self.maints, [{"repo": REPO, "checkout": self.tmp, "started": 0},
                                       {"repo": REPO, "checkout": self.tmp, "started": 5}],
                         "once before the first item, once at the checkpoint after the fifth")
        self.assertEqual([x["data"]["at"] for x in self.log("maintenance")], ["start", "checkpoint"])
        self.assertEqual(self.segment()["maintenance"]["deps_issue"], 602)
        self.assertIn("- maintenance: security open 1 · deps #602 · made #601\n", self.tracker.comments[0])
        self.assertEqual(self.started(), list(range(101, 107)), "the flow went on")

    def test_an_error_is_a_line_never_a_stop(self):
        self.base_settings({"maintenance": True})
        self.maint_answer = {"error": "refused"}
        self.run_flow()
        self.ended("finished", "drained")
        self.assertIn("- maintenance: `refused`\n", self.tracker.comments[0])

    # -- 1.5.0 rt7 / mt7: the share in the segment, flow.json's limits and maintenance --
    def share_facts(self, kinds, features=None):
        """The real facts of the share (flow.maintenance_facts over issues.json and flow.json) on the fake queue."""
        from gxengine import maintenance
        folder = pathsmod.maintenance_dir(self.home, REPO)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, maintenance.LEDGER_FILE), "w", encoding="utf-8") as f:
            json.dump({"format": 1, "issues": {str(n): k for n, k in kinds.items()}}, f)
        plain = self.facts
        cfg = {"format": 1, "features": dict(features or {}, flow=True, maintenance=True)}

        def facts(gh, home, repo, **kw):
            got, extra = plain(gh, home, repo, **kw)
            return dict(got, maintenance=flow.maintenance_facts(cfg, home, repo)), extra
        self.base_settings(cfg["features"])
        return self.units(facts=facts)

    def test_the_share_in_the_segment_and_flow_json(self):
        """Two dependency starts of two allowed: #103 waits share-full; the segment says so, the comment line too,
        flow.json keeps the cap (limits.maintenance_share, the default) and the last numbers (the feed's)."""
        units = self.share_facts({101: "deps", 102: "deps", 103: "deps"})
        self.run_flow(units)
        self.ended("finished", "drained")
        self.assertEqual(self.started(), [101, 102, 104, 105, 106])
        self.assertEqual(self.segment()["maintenance"]["share"], {"used": 2, "max": 2, "starts": 5, "skipped": [103]})
        self.assertIn("- maintenance: security open 1 · deps #602 · made #601 · deps share 2/2 of the last 5 new starts, "
                      "held back #103\n", self.tracker.comments[0])
        self.assertEqual(self.s["limits"]["maintenance_share"], 2)
        self.assertEqual(self.s["maintenance"], {"share_used": 2, "share_max": 2, "security_open": 1, "deps_issue": 602})
        self.assertFalse(os.path.exists(self.fp.tune), "retro-tune off: no ledger")
        self.assertIn({"issue": 103, "reason": "share-full", "until": None}, self.s["queue"]["skipped"])
        from gxengine import feed, schema
        doc, _ = feed.Snapshot(self.home, environ=self.env).build(now=self.t)
        schema.validate(doc, "feed-v1-snapshot")
        self.assertEqual(doc["data"]["flows"][0]["maintenance"],
                         {"share_used": 2, "share_max": 2, "security_open": 1, "deps_issue": 602}, "mt7")

    def test_the_cap_of_the_ledger_counts(self):
        """A share the ledger holds at 3 (a checkpoint of before; the switch since off) is the cap: #103 starts too."""
        tune.append(self.fp, [{"format": 1, "at": "2026-12-09T03:00:00Z", "kind": "applied", "segment": 2,
                               "knob": "maintenance_share", "id": "t:2:maintenance_share", "from": 2, "to": 3,
                               "rule": {"share_full_streak": 2},
                               "predict": {"metric": "share_full", "better": "lower", "before": 1}}])
        units = self.share_facts({101: "deps", 102: "deps", 103: "deps"})
        self.run_flow(units)
        self.assertEqual(self.started(), [101, 102, 103, 104, 105, 106])
        self.assertEqual(self.s["limits"]["maintenance_share"], 3)
        self.assertEqual(self.segment()["maintenance"]["share"], {"used": 3, "max": 3, "starts": 5, "skipped": []})

    def test_retro_tune_raises_the_share_and_keeps_it(self):
        """features.retro-tune on: held back at two checkpoints in a row → 2→3 at the second; the next checkpoint holds
        fewer back → kept; flow.json's limits.source names the adjustment."""
        self.issues = [ready(n) for n in (101, 102, 103, 104, 110, 111, 112, 113, 114, 115, 116)]
        units = self.share_facts({n: "deps" for n in (101, 102, 103, 104)}, {"retro-tune": True})
        self.run_flow(units, every=3)
        self.ended("finished", "drained")
        led = [(r["kind"], r["knob"], r.get("to"), r.get("verdict")) for r in tune.read(self.fp)]
        self.assertEqual(led, [("applied", "maintenance_share", 3, None), ("evaluated", "maintenance_share", None, "kept")])
        self.assertEqual([self.segment(k)["maintenance"]["share"]["skipped"] for k in (1, 2, 3)],
                         [[103, 104], [103, 104], [104]])
        self.assertEqual(self.started(), [101, 102, 110, 111, 112, 113, 103, 114, 115, 116])
        self.assertEqual((self.s["limits"]["maintenance_share"], self.s["limits"]["source"]["maintenance_share"]),
                         (3, "tune:t:2:maintenance_share"))
        self.assertEqual(self.s["maintenance"]["share_max"], 3)

    def test_written_false_is_off(self):
        """features.maintenance false on the base's settings (flow on): nothing is called."""
        self.base_settings({"maintenance": False})
        self.run_flow()
        self.assertEqual(self.maints, [])

    def test_the_unit_runs_maintenance_file(self):
        """maintenance_file itself: one `engine.py maintenance file` child in the checkout (a fake engine.py)."""
        calls = os.path.join(self.tmp, "calls.jsonl")
        self.write_plugin("import json, sys\n"
                          f"open({calls!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                          "print(json.dumps({'security_open': 2, 'counts': {'deps': 3}, 'done': ["
                          "{'op': 'create', 'kind': 'security', 'key': 'npm:a', 'number': 11, 'status': 'created'},"
                          "{'op': 'update', 'kind': 'deps', 'key': 'bundle', 'number': 12, 'status': 'updated'}]}))\n")
        got = flow.maintenance_file(REPO, self.tmp, self.env, self.plugin)
        self.assertEqual(got, {"made": [11], "updated": [12], "security_open": 2, "deps_issue": 12,
                               "human_issue": None, "counts": {"deps": 3}, "error": None})
        with open(calls, encoding="utf-8") as f:
            argvs = [json.loads(x) for x in f]
        self.assertEqual(argvs, [["maintenance", "file", "--repo", REPO, "--checkout", self.tmp, "--json"]])
        cli.build_parser().parse_args(argvs[0])
        self.write_plugin("import sys\nprint('refused: maintenance are switched off')\nsys.exit(4)\n")
        self.assertEqual(flow.maintenance_file(REPO, self.tmp, self.env, self.plugin), {"error": "refused"})


class ReportFacts(Case):
    """F1-7: `flow report --json [--segment K]` and `flow facts` (sprint facts' definitions, GitHub reads capped)."""

    def test_report(self):
        self.script[102] = [(10, TS.state(102, done=False, stop={"reason": "session-limit"}))]
        self.run_flow(every=1)
        rep = flow.report_object(pathsmod.FlowPaths(self.home, REPO))
        self.assertEqual((rep["tracker"], rep["counts"], rep["segments"]), (T, {"done": 2, "stopped": 1}, [1, 2]))
        self.assertEqual(rep["stop_causes"]["engine"], 1)
        by = {m["issue"]: m for m in rep["members"]}
        self.assertEqual((by[102]["stop"]["reason"], by[102]["stop_cause"]), ("session-limit", "engine"))
        self.assertNotIn("items", rep["flow"])
        seg = flow.report_object(pathsmod.FlowPaths(self.home, REPO), segment=2)
        self.assertEqual([m["issue"] for m in seg["members"]], [102, 103])
        out = io.StringIO()
        self.assertEqual(flow.report(pathsmod.FlowPaths(self.home, "acme/other"), out), 4)

    def test_facts(self):
        from tests.test_flowqueue import FakeGh

        def pulls(n, merged):
            return [{"number": 900 + n, "state": "closed" if merged else "open", "merged_at": merged,
                     "closed_at": merged, "created_at": "2026-12-09T04:00:00Z", "draft": False,
                     "head": {"ref": f"gld/{n}", "sha": "a" * 40}, "base": {"ref": "main"}}]
        self.script[102] = [(10, TS.state(102, done=False, stop={"reason": "blocked", "step": "pr"}))]
        self.run_flow()
        routes = {f"pulls?head=acme%3Agld%2F{n}&state=all": pulls(n, "2026-12-09T05:00:00Z" if n == 101 else None)
                  for n in (101, 103)}
        routes["pulls?head=acme%3Agld%2F102&state=all"] = []
        obj = flow.facts_object(FakeGh(routes), pathsmod.FlowPaths(self.home, REPO), now="2026-12-09T06:00:00Z")
        by = {i["issue"]: i for i in obj["items"]}
        self.assertEqual((by[101]["pr"], by[101]["merged_at"], by[101]["review_wait_s"]),
                         (1001, "2026-12-09T05:00:00Z", 3600.0))
        self.assertEqual((by[103]["review_open"], by[103]["review_wait_s"]), (True, 7200.0))
        self.assertTrue(by[102]["human_ongoing"])
        self.assertEqual(obj["github"]["reads"], 3)
        self.assertIn("| #101 | done | #1001 |", flow.facts_text(obj))
        self.assertEqual(set(obj["definitions"]), {"cycle_s", "review_wait_s", "human_wait_s", "waits"})


class HumanWaitFacts(unittest.TestCase):
    """1.5.8 D: `flow facts` human_wait_s — member-end stopped → the next member-start, but a stop of
    codes.WAITING_STOPS (prerequisite-wait: nobody is asked) opens none (human_queue's rule, codes.waits_for_person);
    tune's answer_wait_h reads it."""

    @staticmethod
    def end(ts, reason):
        return {"issue": 7, "ts": ts, "event": "member-end", "outcome": "stopped", "data": {"stop_reason": reason}}

    @staticmethod
    def start(ts):
        return {"issue": 7, "ts": ts, "event": "member-start"}

    def test_a_prerequisite_wait_is_no_human_wait(self):
        lines = [self.end("2026-12-09T00:00:00Z", "prerequisite-wait"), self.start("2026-12-09T05:00:00Z"),
                 self.end("2026-12-09T06:00:00Z", "plan-gate"), self.start("2026-12-09T07:00:00Z"),
                 self.end("2026-12-09T08:00:00Z", "prerequisite-wait")]
        self.assertEqual(flow._human_wait(lines, 7, "2026-12-09T10:00:00Z"), (3600.0, False))
        self.assertEqual(flow._human_wait(lines[:2], 7, "2026-12-09T10:00:00Z"), (None, False))
        self.assertEqual(flow._human_wait(lines[2:3], 7, "2026-12-09T10:00:00Z"), (4 * 3600.0, True))

    def test_the_stop_status_decides(self):
        """1.5.10 M (D §6-3): member-end data.stop_status (the state.stop status the member ended on) — a member that
        ended needs_leader (the leader is called again, nobody is asked) opens no human wait; a line without the field
        (before 1.5.10) is read as before (stop_reason alone)."""
        def end(ts, reason, status):
            return dict(self.end(ts, reason), data={"stop_reason": reason, "stop_status": status})
        lines = [end("2026-12-09T00:00:00Z", "blocked", "needs_leader"), self.start("2026-12-09T05:00:00Z"),
                 end("2026-12-09T06:00:00Z", "blocked", "needs_human"), self.start("2026-12-09T07:00:00Z"),
                 end("2026-12-09T08:00:00Z", "prerequisite-wait", "needs_human"), self.start("2026-12-09T09:00:00Z"),
                 self.end("2026-12-09T09:30:00Z", "blocked")]
        self.assertEqual(flow._human_wait(lines, 7, "2026-12-09T10:00:00Z"), (3600.0 + 1800.0, True))
        self.assertEqual(flow._human_wait(lines[:2], 7, "2026-12-09T10:00:00Z"), (None, False))
        self.assertTrue(codes.ended_waiting_for_person({"stop_reason": "blocked"}))          # a line before 1.5.10
        self.assertFalse(codes.ended_waiting_for_person({"stop_reason": "prerequisite-wait"}))
        self.assertFalse(codes.ended_waiting_for_person({"stop_reason": "blocked", "stop_status": "needs_leader"}))
        self.assertTrue(codes.ended_waiting_for_person({"stop_reason": "blocked", "stop_status": "needs_human"}))

    def test_an_epic_waiting_is_no_human_wait(self):
        """1.5.13 D (user decision 01-01, X2): an epic member that ended epic-waiting (its epic record's stop, status
        needs_human) waits for its children — codes.WAITING_STOPS, the rule of a prerequisite-wait (4de6c7c1)."""
        def end(ts, reason):
            return dict(self.end(ts, reason), data={"stop_reason": reason, "stop_status": "needs_human"})
        lines = [end("2026-12-09T00:00:00Z", "epic-waiting"), self.start("2026-12-09T05:00:00Z"),
                 end("2026-12-09T06:00:00Z", "epic-unreadable"), self.start("2026-12-09T07:00:00Z"),
                 end("2026-12-09T08:00:00Z", "epic-waiting")]
        self.assertEqual(flow._human_wait(lines, 7, "2026-12-09T10:00:00Z"), (3600.0, False))
        self.assertEqual(flow._human_wait(lines[:2], 7, "2026-12-09T10:00:00Z"), (None, False))
        self.assertFalse(codes.ended_waiting_for_person({"stop_reason": "epic-waiting", "stop_status": "needs_human"}))
        self.assertFalse(codes.ended_waiting_for_person({"stop_reason": "epic-waiting"}))     # a line before 1.5.10
        # review of X2: a person escalated it (epic.json stop.escalated → member-end data.stop_escalated) — a person's
        esc = dict(end("2026-12-09T08:00:00Z", "epic-waiting"))
        esc["data"] = dict(esc["data"], stop_escalated=True)
        self.assertEqual(flow._human_wait(lines[:4] + [esc], 7, "2026-12-09T10:00:00Z"), (3600.0 + 7200.0, True))
        self.assertTrue(codes.waits_for_person({"status": "needs_human", "reason": "epic-waiting", "escalated": True}))


class MemberEndStopStatus(Case):
    """1.5.10 M (D §6-3): the flow log's member-end data carries `stop_status` — what `flow facts` reads."""

    def test_a_member_that_ends_needs_leader(self):
        self.script[102] = [(11, TS.state(102, done=False, stop={"status": "needs_leader", "reason": "blocked"}))]
        self.run_flow()
        ends = {l["issue"]: l for l in self.log("member-end")}
        self.assertEqual((ends[102]["outcome"], ends[102]["data"]["stop_reason"], ends[102]["data"]["stop_status"]),
                         ("stopped", "blocked", "needs_leader"))
        self.assertIsNone(ends[101]["data"]["stop_status"])                                     # done: no stop
        self.assertEqual(flow._human_wait(self.log(), 102, "2026-12-31T00:00:00Z"), (None, False))


class Feed(Case):
    """F1-8 (§6): the feed snapshot's `flows` — FlowSummary from flow.json only, valid against the schema."""

    def test_snapshot_flows(self):
        from gxengine import feed, schema
        self.script[102] = [(10, TS.state(102, done=False, stop={"reason": "plan-gate", "step": "plan"}))]
        self.run_flow()
        doc, _ = feed.Snapshot(self.home, environ=self.env).build(now=self.t)
        schema.validate(doc, "feed-v1-snapshot")
        [row] = doc["data"]["flows"]
        self.assertEqual((row["repo"], row["tracker"], row["state"], row["finish"], row["running"], row["waiting_for"]),
                         (REPO, T, "finished", "drained", False, None))
        self.assertEqual(row["counts"], {"done": 2, "closed": 0, "stopped": 1, "failed": 0, "blocked": 0, "refused": 0,
                                         "skipped": 3})
        self.assertEqual((row["max_open_prs"], row["max_human_waits"], row["max_usd"], row["spent_usd"]),
                         (3, 3, 100.0, 4.5))
        self.assertEqual(row["skipped"], [{"issue": 101, "reason": "taken", "until": None},
                                          {"issue": 102, "reason": "needs-human", "until": None},
                                          {"issue": 103, "reason": "taken", "until": None}])
        self.assertEqual((row["segment"], row["until_checkpoint"], row["evolve_due"]), (1, 3, False))
        self.assertIsNone(row["maintenance"], "1.5.0 mt7: features.maintenance off")

    def test_adjustments(self):
        """1.5.0 item 1 (rt6): the tune ledger's adjustments; a person's `flow tune` alone moves the cursor; a ledger
        that does not read is a problem, not a crash."""
        from gxengine import feed, schema
        self.run_flow()

        def snap():
            doc, _ = feed.Snapshot(self.home, environ=self.env).build(now=self.t)
            schema.validate(doc, "feed-v1-snapshot")
            return doc, doc["data"]["flows"][0]["adjustments"]
        first, got = snap()
        self.assertEqual(got, [])
        line = {"format": 1, "at": "2026-12-09T03:00:00Z", "kind": "applied", "segment": 2, "knob": "every",
                "id": "t:2:every", "from": 5, "to": 6, "rule": {"not_due_streak": 2},
                "predict": {"metric": "signals_over_threshold", "better": "higher", "before": 0.4}}
        tune.append(self.fp, [line])
        second, got = snap()
        self.assertEqual(got, [{"id": "t:2:every", "knob": "every", "from": 5, "to": 6, "state": "applied",
                                "at": "2026-12-09T03:00:00Z"}])
        self.assertNotEqual(first["cursor"], second["cursor"])
        with open(self.fp.tune, "a", encoding="utf-8") as f:
            f.write("{\n")
        doc, got = snap()
        self.assertEqual(got, [])
        self.assertTrue(any("tune.jsonl" in p["where"] for p in doc["problems"]))

    def test_the_dashboard_draws_flow_html(self):
        from gxengine import dashboard
        self.run_flow(every=2)
        out = os.path.join(self.tmp, "dash")
        _, written = dashboard.Builder(self.home, out, environ=self.env, offset=0).build(now=self.t)
        self.assertIn("flow.html", written)
        with open(os.path.join(out, "flow.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertIn("finished:drained", html)
        self.assertIn("<h3>체크포인트</h3>", html)
        self.assertIn("<td>done 2</td>", html, "the closed segment's counts")
        self.assertNotIn(self.tmp, html, "no local path on the page")

    def test_no_flow_is_an_empty_list(self):
        from gxengine import feed
        os.makedirs(os.path.join(self.home, "records", "acme", "app"), exist_ok=True)
        store.save_state(pathsmod.EnginePaths(self.home, REPO, 5), TS.state(5, pr=905))
        doc, _ = feed.Snapshot(self.home, environ=self.env).build(now=self.t)
        self.assertEqual(doc["data"]["flows"], [])


class StatusStop(Case):
    def test_status_text_and_json(self):
        self.run_flow()
        out = io.StringIO()
        self.assertEqual(flow.status(pathsmod.FlowPaths(self.home, REPO), out), 0)
        text = out.getvalue()
        self.assertIn(f"Flow {REPO} (tracker #{T})\n- run 1: finished (drained)\n", text)
        self.assertIn("- open engine PRs 0/3 · waiting for a person 0/3 · spent $4.50/$100.00\n", text)
        out = io.StringIO()
        flow.status(pathsmod.FlowPaths(self.home, REPO), out, as_json=True)
        self.assertEqual(json.loads(out.getvalue())["flow"]["state"], "finished")

    def test_stop_without_a_flow(self):
        out = io.StringIO()
        self.assertEqual(flow.stop(pathsmod.FlowPaths(self.home, REPO), out), 4)
        self.assertIn("refused: no flow supervisor", out.getvalue())

    def test_a_sprint_is_not_a_flow(self):
        sp = pathsmod.SprintPaths(self.home, REPO, 700)
        lifecycle.acquire_sprint_lock(sp)
        try:
            self.assertIsNone(flow.running(pathsmod.FlowPaths(self.home, REPO)))
        finally:
            lifecycle.release_sprint_lock(sp)


class FlowTriage(Case):
    """1.5.7 E (features.triage-auto): the `flow-item` meeting — R1's rule at the flow's boundary: after an item that
    made new follow-up Issues, one meeting before the next item; none without a new one, the unit or the switch; a
    meeting not held never stops the flow, one that ran no session is asked again at the next boundary up to the cap;
    the flow's end takes what the last items made (not after a signal)."""

    def setUp(self):
        super().setUp()
        self.calls, self.reports = [], []

    def fake_auto(self, gh, tpaths, **kw):
        self.calls.append(dict(kw, repo=tpaths.repo, before=len(self.spawned)))
        rep = {"trigger": kw["trigger"], "skipped": None, "meeting": len(self.calls), "held": True, "failure": None,
               "candidates": [1], "decisions": 1, "cost_usd": 1.25}
        rep.update(self.reports.pop(0) if self.reports else {})
        return rep

    def triage_unit(self):
        return types.SimpleNamespace(waiting_made=triage.waiting_made, FLOW_ITEM=triage.FLOW_ITEM, auto=self.fake_auto)

    def met(self):
        return [(c["trigger"], c["new"], c["before"]) for c in self.calls]

    def test_an_item_that_made_follow_ups_then_one_meeting_before_the_next(self):
        self.script[101] = [(0, TS.made(101, 2))]
        self.run_flow(self.units(meetings=self.triage_unit()))
        self.ended("finished", "drained")
        self.assertEqual(self.met(), [("flow-item", 2, 1)], "after #101, before #102 starts; #102 and #103 made none")
        events = [x["event"] for x in self.log() if x["event"] in ("member-start", "member-end", "triage")]
        self.assertEqual(events, ["member-start", "member-end", "triage", "member-start", "member-end",
                                  "member-start", "member-end"])
        self.assertEqual(self.log("triage")[0]["data"], {"trigger": "flow-item", "meeting": 1, "held": True,
                                                         "failure": None, "candidates": [1], "decisions": 1,
                                                         "cost_usd": 1.25})
        c = self.calls[0]
        self.assertEqual((c["repo"], c["plugin_root"], c["sprint"]), (REPO, self.plugin, None), "no sprint facts")
        self.assertEqual(self.outcomes(), [(101, "done"), (102, "done"), (103, "done")])

    def test_no_new_follow_up_no_unit_no_meeting(self):
        self.run_flow(self.units(meetings=self.triage_unit()))
        self.ended("finished", "drained")
        self.assertEqual((self.calls, self.log("triage")), ([], []))
        self.setUp()
        self.script[101] = [(0, TS.made(101, 2))]
        self.run_flow()                                         # the default units: no meetings unit
        self.ended("finished", "drained")
        self.assertEqual(self.log("triage"), [])

    def test_a_meeting_not_held_never_stops_the_flow(self):
        """Over its cap (numbered): only later follow-ups open the next; lock-busy (no session): the next boundary asks
        again with the same count — up to started items + 1 asked meetings in the run."""
        self.script[101] = [(0, TS.made(101, 2))]
        self.script[102] = [(0, TS.made(102, 1))]
        self.reports = [{"held": False, "meeting": 1, "failure": {"code": "meeting-budget", "detail": "$3.10 spent"},
                         "decisions": 0}] + [{"held": False, "meeting": None,
                                             "failure": {"code": "lock-busy", "detail": "another meeting"}}] * 20
        self.run_flow(self.units(meetings=self.triage_unit()))
        self.ended("finished", "drained")
        self.assertEqual(self.outcomes(), [(101, "done"), (102, "done"), (103, "done")])
        self.assertEqual(self.met()[:3], [("flow-item", 2, 1), ("flow-item", 1, 2), ("flow-item", 1, 3)],
                         "meeting 1 was numbered: #102's one alone opens the next; lock-busy keeps it for the next")
        self.assertEqual(len(self.calls), 4, "3 items started: at most 4 meetings asked in the run")
        self.assertEqual([(x["data"]["held"], (x["data"]["failure"] or {}).get("code")) for x in self.log("triage")],
                         [(False, "meeting-budget")] + [(False, "lock-busy")] * 3)

    def test_a_unit_that_raises_never_stops_the_flow(self):
        self.script[101] = [(0, TS.made(101, 2))]

        def boom(gh, tpaths, **kw):
            self.calls.append(kw)
            raise RuntimeError("boom")
        self.run_flow(self.units(meetings=types.SimpleNamespace(waiting_made=triage.waiting_made,
                                                                FLOW_ITEM=triage.FLOW_ITEM, auto=boom)))
        self.ended("finished", "drained")
        self.assertEqual(self.outcomes(), [(101, "done"), (102, "done"), (103, "done")])
        self.assertTrue(self.calls)
        self.assertIn("triage (flow-item) not held: RuntimeError: boom", self.out.getvalue())

    def test_the_end_takes_the_last_items_follow_ups_but_not_after_a_signal(self):
        self.issues = [ready(101)]
        self.script[101] = [(10, TS.made(101, 1, done=False, stop={"reason": "canary-failed"}))]
        self.run_flow(self.units(meetings=self.triage_unit()))
        self.ended("halted", "boundary")
        self.assertEqual(self.met(), [("flow-item", 1, 1)], "the halting item's follow-up: at the flow's end")
        self.assertLess([x["event"] for x in self.log()].index("triage"),
                        [x["event"] for x in self.log()].index("flow-end"))
        self.setUp()
        self.script[101] = [(0, TS.made(101, 2))]

        def spawn_then_term(issue, tail):
            os.kill(os.getpid(), signal.SIGTERM)
        self.on_spawn = spawn_then_term
        self.run_flow(self.units(meetings=self.triage_unit()))
        self.ended("halted", "signal")
        self.assertEqual(self.calls, [], "a person asked the flow to stop: no meeting")

    def test_no_meeting_while_the_quota_waits(self):
        """The account waits for its quota once #101 ended: neither the boundary nor the flow's end holds one."""
        self.script[101] = [(0, TS.made(101, 2))]
        with mock.patch.object(flow._Run, "quota_waits", lambda run: bool(run.rows.get(101, {}).get("outcome"))):
            self.run_flow(self.units(meetings=self.triage_unit()))
        self.ended("halted", "quota")
        self.assertEqual(self.calls, [])

    def test_the_switch_and_the_settings_with_the_real_auto(self):
        """The real triage.auto behind the unit: the base's settings (the fetched default branch's config.json) decide;
        off, triage.run is never called and nothing is logged; on, triage.run gets `flow-item`, the settings' dry run
        and cap, no sprint facts; a meeting that raises never stops the flow (failure `error`)."""
        self.script[101] = [(0, TS.made(101, 2))]
        with mock.patch.object(triage, "run") as run:
            self.run_flow(self.units(meetings=triage))
        self.ended("finished", "drained")
        run.assert_not_called()
        self.assertEqual(self.log("triage"), [])
        for raise_it in (False, True):
            with self.subTest(raise_it=raise_it):
                self.setUp()
                self.script[101] = [(0, TS.made(101, 2))]
                self.git.config = ("100644", "x", TS.AUTO.replace(
                    b'"format": 1', b'"format": 1, "followups_dry_run": true, "triage_meeting_max_usd": 2.5'))
                rep = {"meeting": 4, "held": True, "failure": None, "candidates": [7], "applied": [{}], "prs": [],
                       "cost_usd": 2.0}
                with mock.patch.object(triage, "run", side_effect=RuntimeError("boom") if raise_it else None,
                                       return_value=rep) as run:
                    self.run_flow(self.units(meetings=triage))
                self.ended("finished", "drained")
                self.assertEqual(self.outcomes(), [(101, "done"), (102, "done"), (103, "done")])
                kw = run.call_args_list[0].kwargs
                self.assertEqual((kw["trigger"], kw["dry_run"], kw["max_usd"], kw["sprint"], kw["unattended"]),
                                 ("flow-item", True, 2.5, None, True))
                line = self.log("triage")[0]["data"]
                if raise_it:
                    self.assertEqual((line["held"], line["failure"]["code"]), (False, "error"))
                    self.assertEqual(run.call_count, 4, "no session ran: asked again at each boundary up to the cap")
                else:
                    self.assertEqual((line["meeting"], line["held"], line["decisions"]), (4, True, 1))
                    self.assertEqual(run.call_count, 1, "held: nothing left for the next boundary or the end")

    def test_cli_gives_the_flow_the_triage_module(self):
        units = flow.default_units(lambda: (True, ""), meetings=triage)
        self.assertIs(units.meetings, triage)
        self.assertIsNone(flow.default_units(lambda: (True, "")).meetings)


if __name__ == "__main__":
    unittest.main()
