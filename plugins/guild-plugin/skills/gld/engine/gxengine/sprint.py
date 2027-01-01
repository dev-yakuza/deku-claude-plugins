"""The sprint supervisor (stage-4 scope §2.1, §2.2, §2.5–§2.8, VA4) — owner: branch A.

Fixed engine code, no LLM: one member after the other, each in a CHILD engine process
(`engine.py dev --foreground --mode unattended …`, H1), judged by exit code, that Issue's state.json, the
named codes of its log and the lock file (D3). It imports no driver module on purpose.

One run looks at every member once, in the order of the member table (sprintdag.order). sprint.json is what this
run saw; a re-run decides again from the Issues' state.json and GitHub (only the window is inherited). Nothing here
branches on free text: outcomes, blocks, halts and stops are codes.

  - Locks (H4): the sprint locks for the whole run, never an Issue lock — a human may `dev` or `resume` any Issue
    the sprint is not running right now, other Issues of the repository at the same time (1.0.1). A member whose
    Issue lock another engine (a human's dev / resume) holds is waited for (H5, 1.0.1), then judged from fresh facts:
    a finished run is `done`, an attended stop `attended-run`; four hours → `repo-busy`. `skipped-locked` is no
    longer made (older runs' records keep it).
  - Signals: TERM / HUP end the run after the running member. A running member is never killed (its process is in
    its own session, D5).
  - A marker that cannot be written, or a changed engine (R8), ends the run before the next member.
"""

import json
import os
import signal
import subprocess
import threading
import time
import traceback

from . import (basecheck, codes, defaults, epic as epicmod, features as featuresmod, fsafe, github, gitops, incidents,
               lifecycle, memberrun, paths as pathsmod,
               repoconfig, sprintdag, sprinttracker, store)
from . import boardcards                    # 1.5.7 B: the board cards' facts of `sprint status`
from .memberrun import (CODE_ROOTS, CODE_SKIP, DONE_STATUSES, MEMBER_LOCKED, MEMBER_OK,  # noqa: F401 — E3: these
                        MEMBER_REFUSED, MEMBER_STOPPED, UNREADABLE, _cost_split, _refused_code,  # lived here
                        _total_cost, engine_sha256, finished, judge, local_facts, plugin_version, spawn_member)

EXIT_OK, EXIT_LOCKED, EXIT_REFUSED = 0, 3, 4
UNIT_NAMES = ("spawn_member", "base_check", "tracker", "git", "self_check", "now", "sleep")
OPTIONAL_UNITS = ("meetings",)
"""1.5.7 M: seams a caller may leave out — `meetings` (the triage module, the caller's like self_check: R1 / R2 hold
its meetings; None = no automatic meeting)."""

O, B, H, S, EV = codes.MemberOutcome, codes.MemberBlock, codes.SprintHalt, codes.SprintState, codes.SprintEvent
MARKER_ERRORS = memberrun.MARKER_ERRORS


class SprintOptions:
    """repo, tracker, checkout, plugin_root, engine_home, environ, out; window (text or None = not given),
    allow_red_base, take_over, srt (path), user_tmp (or None), stage."""

    FIELDS = ("repo", "tracker", "checkout", "plugin_root", "engine_home", "environ", "out", "window",
              "allow_red_base", "take_over", "srt", "user_tmp", "stage")

    def __init__(self, **fields):
        if set(fields) != set(self.FIELDS):
            raise TypeError(f"SprintOptions needs exactly {self.FIELDS}")
        for k, v in fields.items():
            setattr(self, k, v)


class SprintUnits:
    """The seams of the supervisor; tests pass doubles for all of them (§6.3).

    spawn_member(argv, *, log_file, rc_file, env, cwd, on_tick) → exit code. Runs one member engine in its own
                  session, its output appended to the Issue's engine.log, engine.rc removed before and
                  written after (D5); `on_tick` is called at least every SPRINT_MARKER_EVERY_S.
    base_check(BaseCheckRequest) → BaseCheckResult            (basecheck.check)
    tracker       the sprinttracker module (read, write_marker, merge_settings, issue_facts, dep_facts, remote_state,
                  default_branch, base_red_comment)
    git           the gitops functions of VA3 (main_context, fetch_branches, control_changes, blob, is_regular_mode;
                  1.0.4: changed_between, local_branch_sha)
    self_check()  → (ok, message): srt + gate hook once before the first member (D3)
    now() / sleep(seconds)
    meetings      1.5.7 M, optional (OPTIONAL_UNITS): the triage module (waiting_made, sprint_facts, auto, MEMBER,
                  SPRINT_END) or None — no automatic meeting"""

    def __init__(self, **units):
        if set(units) - set(OPTIONAL_UNITS) != set(UNIT_NAMES):
            raise TypeError(f"SprintUnits needs exactly {UNIT_NAMES} (and may have {OPTIONAL_UNITS})")
        self.meetings = None
        for k, v in units.items():
            setattr(self, k, v)


def default_units(self_check, meetings=None):
    """The real units; `self_check` is the caller's (it belongs to the driver, which this module never imports), and
    so is `meetings` (1.5.7 M: the triage module — its meetings are judge sessions this module never starts itself)."""
    return SprintUnits(spawn_member=spawn_member, base_check=basecheck.check, tracker=sprinttracker, git=gitops,
                       self_check=self_check, now=time.time, sleep=time.sleep, meetings=meetings)


_Halt = memberrun.Halt         # 1.4.0 F1-2: the run ends before its last member (codes.SprintHalt value + a text)


class _Refused(Exception):
    """Nothing is started and nothing is written but the output line (exit 4)."""


# --- small pieces ---------------------------------------------------------------------------------------

host_name = memberrun.host_name             # 1.4.0 F1-2: moved to memberrun (the flow writes the same host)
_marker_running = memberrun.marker_running  # the tracker's run marker says a run has not ended


# --- the run ----------------------------------------------------------------------------------------------

class _Run(memberrun.Supervisor):
    def __init__(self, options, units):
        self.o, self.u = options, units
        self.sp = pathsmod.SprintPaths(options.engine_home, options.repo, options.tracker)
        self.gh = github.Gh(options.repo, env=options.environ, plugin_root=options.plugin_root)
        self.s = None                    # the sprint.json object
        self.comment_id = None
        self.marker_fails, self.marker_max = 0, defaults.SPRINT_MARKER_FAILS_MAX
        self.last_beat = None
        self.pending = None              # a _Halt that waits for the running member to end
        self.quota_unknown = False       # a quota stop without a reset time
        self.ctx = None
        self.default_branch = None
        self.spent = {}                  # issue → what its child engines of this run cost (member-end data.cost_usd)
        self.epics = set()               # 1.1.0 E6: the members this run ran as epics (judged from epic.json)

    # -- output and records (say, warn, set_state, beat, on_signal, check, sleep: memberrun.Supervisor) --
    def log(self, event, **fields):
        store.append_sprint_log(self.sp, self.s["run"], event.value, **fields)

    def save(self):
        store.save_sprint(self.sp, self.s)

    def write_marker(self):
        return self.u.tracker.write_marker(self.gh, self.o.tracker, self.comment_id, self.s)

    # -- before the first member --
    def prepare(self):
        """The tracker, the table, the previous run → self.s. _Refused = nothing of this run is recorded."""
        o = self.o
        try:
            given = None if o.window is None else sprintdag.parse_window(o.window)
            prev = store.load_sprint(self.sp)
        except (ValueError, *UNREADABLE) as e:
            raise _Refused(str(e)) from None
        try:
            tracker = self.u.tracker.read(self.gh, o.tracker)
            members = sprintdag.parse_table(tracker.body)
            order, warnings = sprintdag.order(members)
            stored, now_hash = sprintdag.stored_plan_hash(tracker.body), sprintdag.plan_hash(tracker.body)
        except (github.GhError, sprintdag.SprintTableError) as e:
            raise _Refused(str(e)) from None
        if tracker.state != "OPEN":
            raise _Refused(f"the tracking Issue {o.tracker} is {tracker.state}, not open")
        window = given if o.window is not None else (prev or {}).get("window")
        try:
            os.unlink(self.sp.stop_asked)                  # 1.1.0 E6: an earlier run's `sprint stop` is spent
        except FileNotFoundError:
            pass
        self.members = {m.issue: m for m in members}
        self.deps = sprintdag.effective_deps(members)[0]
        self.token = sprintdag.stack_reason_token(tracker.body)
        self.comment_id = tracker.run["id"] if tracker.run else None
        self.s = {
            "format": defaults.FORMAT, "repo": o.repo, "tracker": o.tracker, "run": (prev or {}).get("run", 0) + 1,
            "plan_hash": now_hash, "state": S.STARTING.value, "halt": None, "plugin_version": plugin_version(o.plugin_root),
            "engine_sha256": engine_sha256(o.plugin_root), "host": host_name(), "pid": os.getpid(),
            "started": store.now_ts(), "ended": None, "window": window, "allow_red_base": bool(o.allow_red_base),
            "stack_reason": None, "base_check": None, "quota_reset_at": None, "order": order,
            "members": [self.new_row(self.members[n]) for n in order]}
        self.rows = {r["issue"]: r for r in self.s["members"]}
        other = tracker.run is not None and (tracker.run["data"] or {}).get("host") != self.s["host"]
        if other and _marker_running(tracker.run) and not o.take_over:
            self.comment_id = None                         # that marker is the other run's
            self.save()
            raise _Halt(H.OTHER_HOST, "another machine's run has not ended (--take-over after a human checked it)")
        self.save()
        self.log(EV.SPRINT_START, state=S.STARTING.value, data={
            "order": order, "plan_hash": now_hash, "window": window, "allow_red_base": self.s["allow_red_base"],
            "take_over": bool(o.take_over), "plugin_version": self.s["plugin_version"]})
        for w in warnings:
            self.warn(w)
        self.beat(force=True)
        if stored != now_hash:
            raise _Halt(H.PLAN_HASH_MISMATCH, f"the tracker says {stored}, its plan block is {now_hash} — run sprint plan again")

    def new_row(self, m):
        return {"issue": m.issue, "base_dep": m.base_dep, "kind": m.kind, "outcome": None, "block": None, "cause": None,
                "stop_reason": None, "stop_detail": None, "base": None, "pr": None, "draft": False, "rc": None,
                "started": None, "ended": None, "cost_usd": None}

    def base_check(self):
        """§2.7 (H12): the named commands of the fetched default branch are green — before any member and any wait."""
        self.set_state(S.CHECKING_BASE)
        sha, got = self.read_base()
        self.feature_config = _raw_config(got)
        self.s["stack_reason"] = sprintdag.effective_stack_reason(self.token, self.u.tracker.merge_settings(self.gh))
        ok, red, problem = self.run_base_check(sha, got)
        if ok:
            return
        if problem == "srt-canary":
            raise _Halt(H.BOUNDARY, "base check: the srt canary failed")
        if problem == "srt-not-started" and featuresmod.enabled(self.feature_config, codes.TRANSIENT_SWITCH):
            raise _Halt(H.INFRA_STOP, f"base check: {codes.TRANSIENT_WHAT[codes.TransientKind.SRT.value]}")  # 1.5.7 E P8
        if problem is None and self.s["allow_red_base"]:
            self.warn(f"red base allowed by a human: {', '.join(red)}")
            return
        try:
            self.u.tracker.base_red_comment(self.gh, self.o.tracker, sha, red, problem)
        except MARKER_ERRORS as e:
            self.warn(f"base-red comment not posted: {e}")
        raise _Halt(H.BASE_RED, f"red: {', '.join(red) or '—'}; problem: {problem or '—'}")

    # -- the window: memberrun.Supervisor.wait_window --
    def record(self, row):
        row["ended"] = store.now_ts() if row["started"] else None
        self.save()
        data = {"rc": row["rc"], "cost_usd": self.spent.get(row["issue"]), "pr": row["pr"], "stop_reason": row["stop_reason"],
                "stop_detail": row["stop_detail"], "stop_status": self.stop_status(row),          # 1.5.10 M
                "log_code": row["stop_reason"] if row["outcome"] == O.REFUSED.value else None}
        if self.stop_escalated(row):
            data["stop_escalated"] = True                 # 1.5.13 D: an escalated epic stop waits for a person
        if row["outcome"] == O.BLOCKED.value:
            self.log(EV.MEMBER_BLOCKED, issue=row["issue"], outcome=row["outcome"], block=row["block"], cause=row["cause"],
                     data=data)
        else:
            self.log(EV.MEMBER_END, issue=row["issue"], outcome=row["outcome"], data=data)
        self.say(f"#{row['issue']}: {row['outcome']}" + (f" ({row['block']})" if row["block"] else "")
                 + (f" ({row['stop_reason']})" if row["stop_reason"] else ""))
        self.beat(force=True)
        if row["started"] and row["stop_reason"] in codes.BOUNDARY_STOPS:                          # H11, D3
            raise _Halt(H.BOUNDARY, f"#{row['issue']} {row['outcome']}: {row['stop_reason']}")

    def attempt(self, row):
        """True = the row has its outcome; else the live holder of the member's Issue lock — another engine, a human's
        dev / resume (H5) — or None (it is free again). Waiting comes before every other fact: the run may end in a
        pull request (done) or an attended stop (attended-run), which the next attempt sees."""
        issue = row["issue"]
        paths = self.paths(issue)
        try:
            facts = self.u.tracker.issue_facts(self.gh, issue)
        except github.GhError as e:
            self.warn(f"#{issue}: {e}")
            return self.blocked(row, B.BASE_UNRESOLVED)
        if facts["state"] == "CLOSED" and facts["state_reason"] != "COMPLETED":
            return self.end(row, O.REFUSED)
        holder = lifecycle.lock_holder(paths)
        if holder is not None:
            return holder
        state = self.state(issue)
        self.fill(row, state)
        if finished(state):
            return self.end(row, O.DONE)
        if facts["state"] == "CLOSED":
            return self.end(row, O.CLOSED)
        if state is None and github.has_label(facts, github.PROPOSAL_LABEL):              # 1.4.0 G1 GP6: never started
            self.warn(f"#{issue}: {github.PROPOSAL_LABEL} — a proposal nobody adopted yet, not started (take the label "
                      "off to adopt it)")
            return self.end(row, O.REFUSED)
        if defaults.LABEL_PREFIX + defaults.EPIC_LABEL_NAME in facts["labels"]:
            if not featuresmod.enabled(getattr(self, "feature_config", None), "epics"):
                return self.blocked(row, B.UNSUPPORTED_EPIC)                      # the switch is off (features.py)
            return self.epic_member(row, paths)                                   # 1.1.0 E6
        if state is not None and state.get("mode") == codes.RunMode.ATTENDED.value:
            return self.blocked(row, B.ATTENDED_RUN)
        verdict = None
        dep = self.deps[issue]
        if dep is not None:
            try:
                verdict = sprintdag.member_state(self.u.tracker.dep_facts(
                    self.gh, dep, local_facts(self.state(dep)), outcome=self.rows[dep]["outcome"]))
            except (github.GhError, *UNREADABLE) as e:
                self.warn(f"#{issue}: dependency #{dep}: {type(e).__name__}: {e}")
                return self.blocked(row, B.BASE_UNRESOLVED, dep)
            if verdict.block == B.DEP_STOPPED.value and self.stopped_without_change(issue, dep):
                verdict = sprintdag.DepVerdict(codes.DepBase.DEFAULT.value)                # 1.0.4 (jli #222 → #226)
            if verdict.block is not None:
                root = self.rows[dep]["cause"] if verdict.block == B.UPSTREAM.value else None
                return self.blocked(row, verdict.block, root or dep)
        argv, extra = None, {}
        if state is not None:
            argv = self.continue_argv(row, state)
            if argv is None:
                return True
            extra = {"resumed": True, "rerun": argv[0] == "resume"}
        if self.quota_waits():
            return self.blocked(row, B.QUOTA)
        if argv is None:
            argv = self.start_argv(row, verdict, dep)
            if argv is None:
                return True
            extra = {"resumed": False, "rerun": False}
        return self.run_member(row, paths, argv, extra)

    def start_argv(self, row, verdict, dep):
        """The command that starts a new Issue on its base (§2.4), or None (the row has its outcome)."""
        choice = sprintdag.base_for(verdict, self.default_branch, dep, self.s["stack_reason"])
        if not isinstance(choice, sprintdag.BaseChoice):
            self.blocked(row, choice, dep)
            return None
        return self.start_on(row, choice, verdict.pr["head_sha"] if choice.stacked_on is not None else None,
                             dep)

    # -- 1.1.0 E6: an epic member (epic.md §4.10) --
    def epic_member(self, row, paths):
        """The epic's own engine runs its children (`dev --issue P … --epic-run T [--until <the window's end>]`): no
        base input (each child gets its own), judged from epic.json. A run that waits (epic-waiting) is `stopped`;
        the next supervisor run looks at the epic again (its look costs nothing when nothing moved)."""
        issue = row["issue"]
        self.epics.add(issue)
        if self.quota_waits():
            return self.blocked(row, B.QUOTA)
        until = sprintdag.window_end(self.s["window"], self.u.now())
        argv = self.dev_argv(issue) + ["--epic-run", str(self.o.tracker)] + (
            ["--until", str(int(until))] if until is not None else [])
        return self.run_member(row, paths, argv, {"resumed": False, "rerun": False})

    def judge_member(self, rc, state, issue):
        if issue not in self.epics:
            return memberrun.judge(rc, state)
        try:
            rec = store.load_epic(self.paths(issue))
        except UNREADABLE:
            rec = None
        if rc == MEMBER_OK and rec is not None and rec["state"] == codes.EpicState.DONE.value:
            return O.CLOSED.value, None                    # the parent is closed (Q1): its dependants start
        if rc in MEMBER_STOPPED and rec is not None and rec.get("stop"):
            self.rows[issue]["stop_reason"] = rec["stop"]["reason"]
            self.judged_stop(issue, rec["stop"])            # 1.5.10 M: its status → member-end data.stop_status
            return O.STOPPED.value, None
        if rc == MEMBER_REFUSED:
            return O.REFUSED.value, None
        return O.FAILED.value, None

    # -- memberrun.MemberRunner hooks --
    def member_flags(self):
        return ["--sprint", str(self.o.tracker)]

    def member_waiting(self, waiting):
        want = S.WAITING_FOR_QUOTA if waiting else S.RUNNING
        if self.s["state"] != want.value:
            self.s["state"] = want.value
            self.save()

    def member_returned(self):
        if self.s["state"] == S.WAITING_FOR_QUOTA.value:
            self.set_state(S.RUNNING)

    def engine_changed(self):
        return _Halt(H.ENGINE_ERROR, "the engine's files changed during the run")

    # -- 1.5.7 M: the automatic triage meetings R1 / R2 (readiness/v110/triage.md §2.3; features.triage-auto) --
    # (1.5.7 E: the count and the meeting itself — triage_new, triage_made, member_counted, hold_triage — are
    # memberrun.Supervisor's, shared with the flow's `flow-item` meeting)
    def member_then_triage(self, issue):
        """member(issue), then R1: when members made new follow-up Issues (a member's state.json, waiting_made after
        minus before) and another member comes after this one, inside the window, one meeting of the waiting queue
        before that member starts. What a member made counts even when it ends the run (a halt): R2 takes it."""
        self.member_counted(issue)
        order = self.s["order"]
        if self.u.meetings is not None and self.pending is None and order.index(issue) < len(order) - 1 \
                and sprintdag.in_window(self.s["window"], self.clock()):
            self.triage(self.u.meetings.MEMBER)

    def triage_at_end(self, halt):
        """R2: before the run ends — finished, past its window or halted — one meeting when follow-ups made in this
        run have not been through a held one. Not after a signal (a person asked the run to stop) or another
        machine's run."""
        if self.u.meetings is not None and (halt is None or halt.halt not in (H.SIGNAL.value, H.OTHER_HOST.value)):
            self.triage(self.u.meetings.SPRINT_END)

    def triage(self, trigger):
        """One meeting (memberrun.Supervisor.hold_triage — the count rules, the quota, the log line) with the sprint's
        facts and no capacity: this build adds no member to a running sprint (TR5), so `this-sprint` is never offered."""
        if not self.triage_new or self.s is None or self.quota_waits():
            return
        t, now = self.u.meetings, self.u.now()
        end = sprintdag.window_end(self.s["window"], now)
        sp = t.sprint_facts(self.o.tracker, [{"issue": r["issue"], "outcome": r["outcome"]} for r in self.s["members"]],
                            capacity=None, window_left_min=None if end is None else max(0, int((end - now) // 60)))
        self.hold_triage(trigger, sp)

    # -- the end --
    def finish(self, halt=None):
        self.card_tick(force=True)                         # 1.5.7 B: the board's last moves (memberrun; never raises)
        self.triage_at_end(halt)                         # 1.5.7 M: R2
        if halt is not None:
            self.log(EV.HALT, halt=halt.halt, note=halt.note[:1000] or None)
            self.say(f"halted: {halt.halt} — {halt.note}")
        self.s["ended"] = store.now_ts()
        self.s["state"], self.s["halt"] = (S.FINISHED.value, None) if halt is None else (S.HALTED.value, halt.halt)
        self.save()
        counts = {}
        for r in self.s["members"]:
            key = r["outcome"] or "not-started"
            counts[key] = counts.get(key, 0) + 1
        self.log(EV.SPRINT_END, state=self.s["state"], halt=self.s["halt"], data={"counts": counts})
        self.say(f"sprint {self.s['state']}: " + ", ".join(f"{k} {n}" for k, n in sorted(counts.items())))
        if halt is None or halt.halt != H.OTHER_HOST.value:
            self.beat(force=True)
        return EXIT_OK if halt is None else EXIT_REFUSED

    def go(self):
        try:
            try:
                self.prepare()
                self.check()
                self.boundary()
                self.base_check()
                self.check()
                self.set_state(S.RUNNING)
                for issue in self.s["order"]:
                    self.check()
                    if not self.quota_waits():           # nothing more starts in this run: no reason to wait
                        self.wait_window()
                    self.member_then_triage(issue)       # 1.5.7 M: R1 after the member
                self.check()
            except _Halt as e:
                return self.finish(e)
            return self.finish()
        except _Refused as e:
            self.o.out.write(f"refused: {e}\n")
            return EXIT_REFUSED
        except Exception as e:  # noqa: BLE001 — §2.0: an uncaught exception ends the run, never the member
            tb = traceback.format_exc()
            self.o.out.write(tb)
            if self.s is None:
                return EXIT_REFUSED
            halt, defect = self.uncaught(e, featuresmod.enabled(getattr(self, "feature_config", None),
                                                                codes.TRANSIENT_SWITCH))   # 1.5.7 E P8
            try:
                return self.finish(halt)
            except Exception:  # noqa: BLE001
                self.o.out.write("the halt could not be recorded:\n" + traceback.format_exc())
                return EXIT_REFUSED
            finally:
                if defect:
                    self.incident(tb, f"{type(e).__name__}: {e}")

    # incident(tb, note): memberrun.Supervisor


def run(options, units):
    """`engine.py sprint run` in the foreground (the detached supervisor's body). Exit 0 finished, 3 a lock is
    held, 4 refused / halted."""
    if options.stage < codes.STAGE4:
        options.out.write("refused: a sprint runs from stage 4\n")
        return EXIT_REFUSED
    try:
        r = _Run(options, units)
    except (github.GhError, ValueError) as e:
        options.out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    try:
        lifecycle.acquire_sprint_lock(r.sp)
    except lifecycle.LockHeld as e:
        options.out.write(f"locked: {e}\n")
        return EXIT_LOCKED
    old = {}
    try:
        if threading.current_thread() is threading.main_thread():
            old = {s: signal.signal(s, r.on_signal) for s in (signal.SIGTERM, signal.SIGHUP)}
        return r.go()
    finally:
        for s, h in old.items():
            signal.signal(s, h)
        lifecycle.release_sprint_lock(r.sp)


# --- status, report, check, stop --------------------------------------------------------------------------

def read_rc(sp):
    """The supervisor's exit code from supervisor.rc, or None (none, or still running)."""
    try:
        return int(fsafe.read_bytes(sp.supervisor_rc, root=store._root(sp), max_bytes=64).decode().strip())
    except (FileNotFoundError, ValueError):
        return None


def _member_view(sp, issue):
    """{engine: …} of one member's state.json on this machine (None = none, unreadable → its problem)."""
    paths = pathsmod.EnginePaths(sp.engine_home, sp.repo, issue)
    try:
        state = store.load_state(paths)
    except UNREADABLE as e:
        return paths, None, f"{type(e).__name__}"
    return paths, state, None


def status_report(sp):
    """{running, pid, rc, sprint (sprint.json or None), members [{issue, outcome, block, …, engine}]}."""
    sprint = store.load_sprint(sp)
    holder = lifecycle.sprint_lock_holder(sp)
    running = holder is not None and holder.get("issue") == sp.tracker
    out = {"repo": sp.repo, "tracker": sp.tracker, "records": sp.dir, "running": running,
           "pid": holder.get("pid") if running else None, "rc": read_rc(sp), "sprint": sprint, "members": []}
    for row in (sprint or {}).get("members") or ():
        paths, state, problem = _member_view(sp, row["issue"])
        engine = None
        if state is not None:
            stop = state.get("stop")
            current = next((s["id"] for s in state["steps"] if s["status"] not in DONE_STATUSES), None)
            lock = lifecycle.lock_holder(paths)
            engine = {"finished": finished(state), "closed": bool(state.get("closed")), "step": current,
                      "running": lock is not None and lock.get("issue") == row["issue"],
                      "stop": None if not stop else {k: stop.get(k) for k in ("status", "reason", "detail", "step")},
                      "cost_split": _cost_split(state)}
        out["members"].append(dict(row, engine=engine, engine_problem=problem))
    out["board"] = boardcards.facts(sp)          # 1.5.7 B: the board cards' ledger (None without one)
    try:                                         # readiness R1: what daily shows under "엔진 결함 의심", as it is
        out["incidents"], out["incidents_problem"] = incidents.summaries(sp.engine_home), None
    except (ValueError, OSError, fsafe.UnsafePath) as e:
        out["incidents"], out["incidents_problem"] = [], f"{type(e).__name__}: {e}"[:300]
    return out


def _status_text(rep):
    s = rep["sprint"]
    lines = [f"Sprint {rep['repo']}#{rep['tracker']}"]
    if s is None:
        lines.append("- supervisor running" if rep["running"] else "- not run on this machine")
    else:
        head = f"- run {s['run']}: {s['state']}" + (f" ({s['halt']})" if s["halt"] else "")
        if rep["running"]:
            head += f" — supervisor running (pid {rep['pid']})"
        elif s["state"] not in codes.SPRINT_ENDED:
            head += " — the supervisor died; `sprint run` again continues from the facts"
        lines.append(head)
        lines.append(f"- started {s['started']}" + (f", ended {s['ended']}" if s["ended"] else "")
                     + (f", window {s['window']}" if s["window"] else ""))
        if s["base_check"] is not None:
            lines.append(f"- base {s['base_check']['sha'][:12]}: {'green' if s['base_check']['ok'] else 'red'}"
                         + (" (allowed)" if s["allow_red_base"] else ""))
        for m in rep["members"]:
            e = m["engine"] or {}
            what = m["outcome"] or ("running" if e.get("running") else "waiting")
            if m["block"]:
                what += f" ({m['block']}" + (f" by #{m['cause']}" if m["cause"] else "") + ")"
            if m["stop_reason"]:
                what += f" — {m['stop_reason']}" + (f" / {m['stop_detail']}" if m["stop_detail"] else "")
            elif e.get("stop"):
                what += f" — stopped: {e['stop']['reason']}"
            elif e.get("running") and e.get("step"):
                what += f" — step {e['step']}"
            lines.append(f"  #{m['issue']:<6} {what}" + (f"  PR {m['pr']}" if m["pr"] else "") + (" (draft)" if m["draft"] else "")
                         + (f"  ${m['cost_usd']:.2f}" if m["cost_usd"] is not None else "")
                         + (f" (roles ${e['cost_split']['role']:.2f} · leader ${e['cost_split']['leader']:.2f})"
                            if m["cost_usd"] is not None and e.get("cost_split") else ""))
    inc = rep.get("incidents") or []
    if inc:
        kinds = {k: sum(1 for i in inc if i.get("kind") == k) for k in incidents.KINDS}
        lines.append(f"- engine incidents: {len(inc)} (defect {kinds['defect']} · suspect {kinds['suspect']}) — "
                     "engine.py incidents list")
    if rep.get("board") is not None:
        lines.append("- " + boardcards.facts_line(rep["board"]))                      # 1.5.7 B
    lines.append(f"- records: {rep['records']}")
    return "\n".join(lines) + "\n"


def status(sp, out, as_json=False):
    """`engine.py sprint status`: sprint.json + the members' states. Exit code."""
    rep = status_report(sp)
    out.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n" if as_json else _status_text(rep))
    if rep["running"]:
        return EXIT_OK
    if rep["rc"] in (EXIT_LOCKED, EXIT_REFUSED):
        return rep["rc"]                       # also a later start that was refused before it recorded anything
    s = rep["sprint"]                          # an exit 0 alone proves nothing (a wrapper may lose the real code)
    return EXIT_OK if s is None or s["state"] == S.FINISHED.value else EXIT_REFUSED


def _folder_bytes(path):
    try:
        p = subprocess.run(["du", "-sk", path], capture_output=True, text=True, timeout=300,
                           env={"PATH": "/bin:/usr/bin", "LC_ALL": "C"})
        return int(p.stdout.split()[0]) * 1024
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def _facts_files(paths):
    """Every facts.json of the Issue (attempts and leader calls), sorted."""
    out = []
    for d, dirs, names in os.walk(paths.issue_dir):
        dirs[:] = sorted(x for x in dirs if not os.path.islink(os.path.join(d, x)))
        if "facts.json" in names:
            out.append(os.path.join(d, "facts.json"))
    return sorted(out)


def report_object(sp):
    """`sprint report --json` (the retro's and evolve's input, §2.1): None when the sprint was not run here."""
    sprint = store.load_sprint(sp)
    if sprint is None:
        return None
    members, causes, total = [], {c: 0 for c in codes.StopCause.values()}, 0.0
    for row in sprint["members"]:
        paths, state, problem = _member_view(sp, row["issue"])
        stop, work = (state or {}).get("stop"), ((state or {}).get("git") or {}).get("work_tree")
        kept = work if work and os.path.isdir(work) else None
        proc = ((state or {}).get("procedure") or {}).get("path")
        reason = row["stop_reason"] or (stop or {}).get("reason")
        cause = codes.stop_cause(reason) if reason else None
        if cause:
            causes[cause] += 1
        total += row["cost_usd"] or 0.0
        members.append(dict(row, state_problem=problem, cost_split=_cost_split(state), stop=None if not stop else {
            "status": stop["status"], "reason": stop["reason"], "detail": stop.get("detail"), "step": stop.get("step"),
            "at": stop.get("at"), "cause": codes.stop_cause(stop["reason"])}, stop_cause=cause, leader_calls=[
                {k: c.get(k) for k in ("situation", "answer", "step", "reason", "failed", "cost_usd")}
                for c in (state or {}).get("leader_calls") or ()],
            paths={"records": paths.issue_dir, "log": paths.log, "state": paths.state,
                   "procedure": os.path.join(kept, proc) if kept and proc else None, "facts": _facts_files(paths)},
            worktree=None if kept is None else {"path": kept, "bytes": _folder_bytes(kept)}))
    counts = {}
    for r in sprint["members"]:
        counts[r["outcome"] or "not-started"] = counts.get(r["outcome"] or "not-started", 0) + 1
    return {"repo": sp.repo, "tracker": sp.tracker, "sprint": {k: v for k, v in sprint.items() if k != "members"},
            "log": sp.log, "counts": counts, "cost_usd": round(total, 6), "stop_causes": causes, "members": members}


def report(sp, out, as_json=True):
    """`engine.py sprint report --json`: per member outcome, cost, stop (codes.stop_cause), leader decisions, the paths of
    its procedure, log and facts, the kept worktrees. Exit code."""
    obj = report_object(sp)
    if obj is None:
        out.write("refused: this sprint was not run on this machine\n")
        return EXIT_REFUSED
    out.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    return EXIT_OK


def _has_engine_record(home, repo, issue):
    """This machine's engine has a state.json of the Issue (an unreadable one counts: it is the engine's)."""
    paths = pathsmod.EnginePaths(home, repo, issue)
    if not os.path.lexists(paths.state):
        return False                                     # looked at without creating the engine home (a read)
    try:
        return store.load_state(paths) is not None
    except (store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath):
        return True


_raw_config = memberrun.raw_config          # 1.4.0 F1-2: the base commit's config.json for the feature switches


def _epic_note(gh, home, issue):
    """`epic (k children open, j startable now)` — epic.look, read only; a look that fails says so (no block)."""
    try:
        rep = epicmod.look(gh, epicmod.default_units(None), home or pathsmod.engine_home(), gh.repo, issue,
                           sprinttracker.default_branch(gh))
    except Exception as e:  # noqa: BLE001 — a note never blocks the check
        return f"epic — its children were not read ({type(e).__name__}: {e})"[:300]
    rows = rep["children"]
    left = sum(1 for r in rows if r["now"] not in ("closed", epicmod.DROPPED))
    start = sum(1 for r in rows if r["now"] in ("startable", "continue"))
    return f"epic ({left} children open, {start} startable now) — its engine runs them, one member seat"


def _default_config(gh):
    """The engine settings committed on the default branch as a dict (the feature switches), None when not readable."""
    try:
        text = github.default_branch_file(gh, repoconfig.CONFIG_PATH)
    except github.GhError:
        return None
    if text is None:
        return None
    try:
        raw = json.loads(text)
    except ValueError:
        return None
    return raw if isinstance(raw, dict) else None


def member_blocks(gh, issues, home, config=None):
    """Readiness T1 P7: what `run` would do to members before it starts them — [(issue, blocking, text)].
    Blocking: an epic (unsupported-epic); 1.4.0 G1: guild:proposal without engine records here (a proposal nobody
    adopted); without engine records here, an open pull request on any branch that closes
    it (open-closing-pr), its gld/<N> left on the remote (remote-branch-exists) or guild:done on the open Issue
    (done-unconfirmed). Not blocking: a child of an epic (it runs alone). A closed member is the run's own case.
    Reads: each member's Issue, one pull-request list, one engine-branch list. GhError when GitHub does not answer."""
    closing, branches = github.open_closing_map(gh), set(sprinttracker.engine_branches(gh))
    out = []
    for issue in issues:
        facts = sprinttracker.issue_facts(gh, issue)
        if facts["state"] == "CLOSED":
            continue
        has = lambda name: github.has_label(facts, name)                                  # noqa: E731
        if has(github.EPIC_LABEL) and not featuresmod.enabled(config, "epics"):
            # `sprint check` reads the default branch's settings (check(); None = the switch's default)
            out.append((issue, True, f"an epic ({github.EPIC_LABEL}) — run blocks it ({B.UNSUPPORTED_EPIC.value}): "
                                     "plan its children instead"))
        elif has(github.EPIC_LABEL):
            out.append((issue, False, _epic_note(gh, home, issue)))                     # 1.1.0 E6 (epic.md §4.10)
        if has(github.PROPOSAL_LABEL) and (home is None or not _has_engine_record(home, gh.repo, issue)):
            out.append((issue, True, f"a proposal nobody adopted yet ({github.PROPOSAL_LABEL}) — run refuses it: take "
                                     "the label off to adopt it"))                # 1.4.0 G1 GP6
        if has(github.CHILD_LABEL):
            out.append((issue, False, f"a child of an epic ({github.CHILD_LABEL}) — "
                                      + ("its epic runs it" if featuresmod.enabled(config, "epics")
                                         else "it runs as a single Issue")))
        if home is None or _has_engine_record(home, gh.repo, issue):
            continue
        prs = closing.get(issue)
        if prs:
            out.append((issue, True, "open pull request " + ", ".join(f"#{p['number']} ({p['head']})" for p in prs)
                        + f" closes it — run refuses it ({codes.StopReason.OPEN_CLOSING_PR.value})"))
        if issue in branches:
            out.append((issue, True, f"{sprinttracker.BRANCH_PREFIX}{issue} is on the remote without engine records "
                                     f"here — run blocks it ({B.REMOTE_BRANCH_EXISTS.value})"))
        if has(github.DONE_LABEL) and not prs:
            out.append((issue, True, f"{github.DONE_LABEL} on the open Issue — run refuses it "
                                     f"({codes.StopReason.DONE_UNCONFIRMED.value})"))
    return out


def check(gh, tracker, out, home=None):
    """`engine.py sprint check`: member table, hash, order — no write. Exit 0 / 4.
    Readiness T1 P7: also what `run` would block or refuse among the members (member_blocks; `home` = this machine's
    engine home, whose records make an open pull request / a remote branch a member's own) — one of them → exit 4."""
    try:
        t = sprinttracker.read(gh, tracker)
        members = sprintdag.parse_table(t.body)
        order, warnings = sprintdag.order(members)
        stored, now = sprintdag.stored_plan_hash(t.body), sprintdag.plan_hash(t.body)
        blocks = member_blocks(gh, order, home, config=_default_config(gh))          # 1.1.0 E6: the switch
    except (github.GhError, sprintdag.SprintTableError) as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    by = {m.issue: m for m in members}
    out.write(f"sprint {gh.repo}#{tracker}: {len(members)} members, plan-hash {now}, "
              f"stack reason {sprintdag.stack_reason_token(t.body) or '—'}\n")
    for w in warnings:
        out.write(f"warning: {w}\n")
    for n, issue in enumerate(order, 1):
        m = by[issue]
        out.write(f"  {n}. #{issue}" + (f" on #{m.base_dep}" if m.base_dep else "") + (f" [{m.kind}]" if m.kind else "") + "\n")
    for issue, blocking, text in blocks:
        out.write(f"{'blocked' if blocking else 'note'}: #{issue}: {text}\n")
    if stored != now:
        out.write(f"refused: plan-hash mismatch (the tracker says {stored or 'nothing'})\n")
        return EXIT_REFUSED
    if any(blocking for _, blocking, _ in blocks):
        out.write("refused: members the run would not start — plan the sprint again without them "
                  "(/gld sprint plan)\n")
        return EXIT_REFUSED
    return EXIT_OK


def stop(sp, out):
    """`engine.py sprint stop`: TERM to the live supervisor (members run to their end). Exit code."""
    holder = lifecycle.sprint_lock_holder(sp)
    if holder is None or holder.get("issue") != sp.tracker or not isinstance(holder.get("pid"), int):
        out.write("refused: no supervisor of this sprint is running on this machine\n")
        return EXIT_REFUSED
    try:                                     # 1.1.0 E6: an epic member's own engine checks it between its children
        fsafe.write_text(sp.stop_asked, f"{store.now_ts()}\n", root=store._root(sp), mode=0o600)
    except (OSError, fsafe.UnsafePath) as e:
        out.write(f"warning: the stop mark for a running epic was not written: {e}\n")
    os.kill(holder["pid"], signal.SIGTERM)
    out.write(f"stop asked (pid {holder['pid']}): a waiting supervisor ends within {defaults.SPRINT_POLL_S} s, a running "
              "member is finished first\n")
    return EXIT_OK
