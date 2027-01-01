"""Running one member engine (1.1.0 E3, epic.md §4.3) — taken out of sprint.py unchanged, shared by the sprint
supervisor and the epic supervisor (E4).

A member is a CHILD engine process (`engine.py dev|resume --foreground --mode unattended …`, H1), judged by its exit
code, its state.json, the named codes of its log and the lock file (D3). This module imports no driver on purpose.

MemberRunner is the part of a supervisor that looks at one member once: the wait for another engine's Issue lock (H5),
the continue command of an Issue with engine state (quota, H8 rerun, D24), the start on a base (H10, H6, TS3, D1), the
child run with its heartbeat, the engine-file check (R8) and the judgment. The supervisor (sprint._Run, epic) holds the
record (`self.s`: state, quota_reset_at, engine_sha256), the options `self.o` (repo, checkout, plugin_root, environ,
engine_home), the units `self.u` (spawn_member, tracker, git, now, sleep), `self.gh`, `self.ctx`,
`self.default_branch`, `self.spent`, and these methods:
  say / warn / log(event, **fields) / save / beat(force=False) / check() / sleep()
  attempt(row) → True | the live lock holder | None      (its own facts and dependency rule)
  record(row)                                            (the row's log line and output)
  member_flags() → the argv tail that names the run (`--sprint T`, `--epic P …`)
  member_waiting(waiting) / member_returned()            (the record's state while a member waits for quota)
  engine_changed() → the exception that ends the run (R8)

1.4.0 F1-2: Supervisor — the pieces a repository supervisor (sprint._Run, the flow) shares beside one member: the
output line, the heartbeat of its tracker marker, the signals, the base check, the window wait and the incident of an
uncaught exception — moved out of sprint._Run unchanged (the sprint's output byte for byte). A supervisor names its
codes (ST: its state enum, HALT: its halt enum — the values the pieces use are the same words in both), and gives
log / save / write_marker(); `self.sp` is its paths (SprintPaths or FlowPaths). Halt is the exception that ends it.

1.5.7 B (features.board-cards): the sprint board's cards — MemberRunner calls card(row, column) at a member's start
and its end and card_tick() before it (no-ops: the epic's children have no card, 03-sprint-board.md D8); Supervisor
gives them boardcards.Cards, opened once after the base's settings were read. They never raise.

1.5.7 E (features.triage-auto): the automatic triage meeting's count and call, moved out of sprint._Run (1.5.7 M) so
the flow holds the same one after its items — member_counted (a member and the follow-up Issues it made) and
hold_triage(trigger, sprint) through the optional unit `meetings` (the triage module the caller passes; neither
supervisor imports it). It never raises.
"""

import hashlib
import json
import os
import socket
import subprocess
import threading
import time

from . import (basecheck, boardcards, codes, defaults, fsafe, gitops, github, incidents, instructions, lifecycle, outbound,
               paths as pathsmod, repoconfig, sprintdag, sprinttracker, store)

MEMBER_OK, MEMBER_LOCKED, MEMBER_REFUSED, MEMBER_STOPPED = 0, 3, 4, (10, 11)      # driver.EXIT_* of a member engine
CODE_ROOTS = (os.path.join("skills", "gld", "engine"), os.path.join("skills", "gld", "gates"), ".claude-plugin")
CODE_SKIP = ("tests", "__pycache__", "out")
DONE_STATUSES = (codes.StepStatus.DONE.value, codes.StepStatus.SKIPPED.value)
UNREADABLE = (store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath)

B, O, EV = codes.MemberBlock, codes.MemberOutcome, codes.SprintEvent


def engine_sha256(plugin_root):
    """R8: sha256 over the engine's code files (sorted relative paths + contents) of the plugin root."""
    files = []
    for base in CODE_ROOTS:
        for d, dirs, names in os.walk(os.path.join(plugin_root, base)):
            dirs[:] = [x for x in dirs if x not in CODE_SKIP]
            files += [os.path.join(d, n) for n in names if not n.endswith(".pyc")]
    if not files:
        raise ValueError(f"no engine files under {plugin_root!r}")
    h = hashlib.sha256()
    for path in sorted(files):
        rel = os.path.relpath(path, plugin_root).encode("utf-8", "surrogateescape")
        if os.path.islink(path):
            data = b"-> " + os.fsencode(os.readlink(path))
        else:
            with open(path, "rb") as f:
                data = f.read()
        h.update(b"%d:%s%d:" % (len(rel), rel, len(data)))
        h.update(data)
    return h.hexdigest()


def plugin_version(plugin_root):
    try:
        with open(os.path.join(plugin_root, ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
            v = json.load(f).get("version")
    except (OSError, ValueError, AttributeError):
        v = None
    return v if isinstance(v, str) and v else "unknown"


def spawn_member(argv, *, log_file, rc_file, env, cwd, on_tick):
    """SprintUnits.spawn_member (D5)."""
    try:
        os.unlink(rc_file)
    except FileNotFoundError:
        pass
    log = lifecycle._open_log(log_file)
    try:
        try:
            p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=dict(env), cwd=cwd,
                                 close_fds=True, start_new_session=True)
        except OSError as e:
            os.write(log, f"engine could not start: {e}\n".encode())
            rc = 127
        else:
            while True:
                try:
                    rc = p.wait(timeout=defaults.SPRINT_POLL_S)
                    break
                except subprocess.TimeoutExpired:
                    on_tick()
    finally:
        os.close(log)
    fsafe.write_text(rc_file, f"{rc}\n", root=os.path.dirname(rc_file), mode=0o600)
    return rc


def finished(state):
    """Every step of the Issue is done (or skipped), nothing waits, and its pull request exists."""
    return (state is not None and not state.get("stop") and not state.get("closed")
            and all(s["status"] in DONE_STATUSES for s in state["steps"])
            and bool((state.get("github") or {}).get("pr_number")))


def _total_cost(state):
    """totals.cost_usd of a state.json object, or None."""
    cost = ((state or {}).get("totals") or {}).get("cost_usd")
    return cost if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None


def _cost_split(state):
    """EV1: {"role", "leader"} of a state.json's totals (budget.refresh), or None (an older record)."""
    t = (state or {}).get("totals") or {}
    role, leader = t.get("cost_role_usd"), t.get("cost_leader_usd")
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (role, leader)):
        return None
    return {"role": role, "leader": leader}


def local_facts(state):
    """sprintdag.DepFacts.local of a state.json object (None = there is none on this machine)."""
    if state is None:
        return None
    return {"finished": finished(state), "stopped": bool(state.get("stop")),
            "pr_number": (state.get("github") or {}).get("pr_number")}


def judge(rc, state):
    """(MemberOutcome value, MemberBlock value or None) of a member engine's exit code and the state.json it left
    (§2.2; exit 3 is not judged here). Anything that does not fit is `failed` — never a pass."""
    stop = (state or {}).get("stop")
    if rc == MEMBER_OK and state is not None and not stop:
        if state.get("closed"):
            return O.CLOSED.value, None
        if finished(state):
            return O.DONE.value, None
    if rc in MEMBER_STOPPED and stop:
        if stop.get("detail") == codes.SPRINT_RERUN_DETAIL:
            return O.BLOCKED.value, B.QUOTA.value
        return O.STOPPED.value, None
    if rc == MEMBER_REFUSED:
        return O.REFUSED.value, None
    return O.FAILED.value, None


def _refused_code(lines):
    """The StopReason code of the last `data.refused` log line (D3), or None."""
    code = None
    for line in lines:
        if (line.get("data") or {}).get("refused") is True:
            code = line.get("code")
    return code if code in codes.StopReason.values() else None


class MemberRunner:
    """One member at a time (see the module text)."""

    def in_thread(self, fn):
        """Run `fn` beside the heartbeat. A signal waits for its end (nothing is killed)."""
        box = {}

        def body():
            try:
                box["value"] = fn()
            except BaseException as e:  # noqa: BLE001 — re-raised in the caller
                box["error"] = e
        t = threading.Thread(target=body, daemon=True)
        t.start()
        while t.is_alive():
            t.join(timeout=defaults.SPRINT_POLL_S)
            self.beat()
        if "error" in box:
            raise box["error"]
        return box["value"]

    def paths(self, issue):
        return pathsmod.EnginePaths(self.o.engine_home, self.o.repo, issue)

    def state(self, issue):
        return store.load_state(self.paths(issue))

    def end(self, row, outcome, block=None, cause=None, stop_reason=None, stop_detail=None, stop_status=None,
            stop_escalated=False):
        row.update(outcome=outcome.value, block=block, cause=cause, stop_reason=stop_reason, stop_detail=stop_detail)
        self.set_stop_status(row, stop_status, stop_escalated)
        return True

    def set_stop_status(self, row, status, escalated=False):
        """1.5.10 M: what stop_status(row) answers until the row's next end (an outcome set without end() — the
        epic's dropped child — sets None). 1.5.13 D: and stop_escalated(row)."""
        self.__dict__.setdefault("_stop_status", {})[row["issue"]] = status
        self.__dict__.setdefault("_stop_escalated", {})[row["issue"]] = escalated is True

    def stop_escalated(self, row):
        """1.5.13 D: the stop the row's last end() named is an epic's stop a person escalated (epic.json
        stop.escalated) — member-end data `stop_escalated: true` (only then): it waits for a person even when its
        reason is epic-waiting (codes.ended_waiting_for_person)."""
        return self.__dict__.get("_stop_escalated", {}).get(row["issue"], False)

    def stop_status(self, row):
        """1.5.10 M (D §6-3): the status of the stop (needs_human / needs_leader) the row's last end() named — the
        member-end / member-blocked data's `stop_status` (not a row field: the rows' schemas are closed), None
        without a stop. `flow facts` reads it: a member that ended needs_leader asked no person."""
        return self.__dict__.get("_stop_status", {}).get(row["issue"])

    def judged_stop(self, issue, stop):
        """1.5.10 M: the stop a judge_member read where state.json has none (the sprint's / flow's epic member: its
        epic record's stop) — run_member takes its status."""
        self.__dict__.setdefault("_judged_stop", {})[issue] = stop

    def blocked(self, row, block, cause=None):
        return self.end(row, O.BLOCKED, getattr(block, "value", block), cause)

    def fill(self, row, state):
        """The facts of the Issue's state.json that belong to its row."""
        if state is None:
            return
        row["pr"] = (state.get("github") or {}).get("pr_number")
        row["cost_usd"] = _total_cost(state)
        row["draft"] = bool(state.get("draft"))
        branch, sha = state.get("base_branch") or self.default_branch, state.get("base_sha")
        if branch and sha:
            num = branch[len(sprinttracker.BRANCH_PREFIX):] if branch.startswith(sprinttracker.BRANCH_PREFIX) else ""
            row["base"] = {"branch": branch, "sha": sha, "stacked_on": int(num) if num.isdigit() else None}

    def member(self, issue):
        """Look at one member once (§2.2). Waits (H5) start over from fresh facts."""
        row, deadline, quick = self.rows[issue], None, False
        self.card_tick()                                    # 1.5.7 B: the cards' writes that failed, the merged sweep
        while True:
            try:
                got = self.attempt(row)
            except UNREADABLE as e:
                self.warn(f"#{issue}: {type(e).__name__}: {e}")
                got = self.end(row, O.FAILED)
            if got is True:
                break
            # another engine holds this member's Issue lock (H5, 1.0.1); got = its live holder, or None (already gone)
            now = self.u.now()
            if deadline is None:
                deadline = now + defaults.SPRINT_REPO_BUSY_MAX_S
                self.say(f"#{issue}: another engine is developing #{issue} (a human's dev/resume) — waiting")
                self.log(EV.WAIT, issue=issue, data={"for": "issue-lock", "until": store.now_ts(deadline),
                                                     "pid": (got or {}).get("pid")})
            if now >= deadline:
                self.blocked(row, B.REPO_BUSY)
                break
            if got is not None or quick:
                self.sleep()
            quick = got is None
        self.card(row)                                      # 1.5.7 B: what its outcome comes to (boardcards.column_of)
        self.record(row)

    def stopped_without_change(self, issue, dep):
        """1.0.4 (jli #222 → #226): True when the dependency `dep` stopped (its state.json has a stop and no engine
        holds its lock) and its branch holds no change outside its own docs/specs/<dep>/ — nothing for `issue` to
        build on (an Issue already settled, a close-as-decided candidate, a reproduction that could not run): `issue`
        starts on the default branch instead of waiting. A dependency that left any other change (a commit of code
        or a test), or whose change cannot be read, keeps it waiting (dep-stopped, as before).

        The change is read up to the tip of the dependency's branch (state.branch), not last_head: last_head is the
        HEAD the stopping attempt STARTED on, so a commit that attempt made before it stopped (transform committed
        code, then blocked) would not be seen. No such branch → waiting.

        1.0.6 (word_app epic #1405: #1619 stopped at the plan-gate, #1620..#1623 each started on main): only a stop
        after the plan counts (past_plan) — a dependency that stopped in its start procedure (analyze · ac-format ·
        plan) has not begun its work yet, so of course it changed nothing; it keeps its dependants waiting. Except a
        stop the leader recommended closing (recommendation.answer close-as-decided: an Issue already settled)."""
        state = self.state(dep)
        stop = (state or {}).get("stop")
        if not stop or lifecycle.lock_holder(self.paths(dep)) is not None:
            return False
        rec = stop.get("recommendation")
        settled = isinstance(rec, dict) and rec.get("answer") == codes.LeaderAnswer.CLOSE_AS_DECIDED.value
        if not settled and not self.past_plan(state, stop):
            return False
        base = state.get("effective_base") or state.get("base_sha")
        branch = state.get("branch")
        if not (isinstance(base, str) and isinstance(branch, str)):
            return False
        try:
            head = self.u.git.local_branch_sha(self.ctx, branch)
            if head is None:
                raise gitops.GitError(f"no branch {branch}")
            changed = sorted(self.u.git.changed_between(self.ctx, base, head))
        except (gitops.GitError, ValueError) as e:
            self.warn(f"#{issue}: dependency #{dep}: its change is not readable ({e}) — waiting for it")
            return False
        own = pathsmod.specs_dir(dep) + "/"
        others = [p for p in changed if not p.startswith(own)]
        if others:
            return False
        why = ", recommended close-as-decided" if settled else ""
        self.warn(f"#{issue}: dependency #{dep} stopped at {stop.get('step')} ({stop.get('reason')}{why}) without a "
                  f"change outside {own} — #{issue} starts on {self.default_branch} instead of waiting for it")
        return True

    def past_plan(self, state, stop):
        """1.0.6: True when the stop came after the plan — its step is not one of the start procedure (analyze ·
        ac-format · plan) and the plan step is done, so a procedure was chosen and its work began. A stop without a
        step, a state without a procedure, or a plan step not done is before the plan (waiting, the safe side)."""
        start = [s["id"] for s in instructions.load_start_procedure(self.o.stage)["steps"]]
        step = stop.get("step")
        if not isinstance(step, str) or step in start or not isinstance(state.get("procedure"), dict):
            return False
        steps = state.get("steps") if isinstance(state.get("steps"), list) else []
        return any(isinstance(s, dict) and s.get("id") == start[-1] and s.get("status") == codes.StepStatus.DONE.value
                   for s in steps)

    def quota_waits(self):
        """§2.5: the whole account waits — no new member before the reset (or, unknown, in this run)."""
        reset = self.s["quota_reset_at"]
        return self.quota_unknown or (reset is not None and self.u.now() < reset)

    def note_quota(self, stop):
        reset = stop.get("reset_at")
        if isinstance(reset, (int, float)) and not isinstance(reset, bool):
            self.s["quota_reset_at"] = max(self.s["quota_reset_at"] or 0, reset)
        else:
            self.quota_unknown = True

    def continue_argv(self, row, state):
        """The command that continues an Issue with engine state, or None (the row has its outcome)."""
        issue, stop = row["issue"], state.get("stop")
        if stop and stop.get("detail") == codes.SPRINT_RERUN_DETAIL:
            reset = stop.get("reset_at")
            if isinstance(reset, (int, float)) and self.u.now() < reset:                                 # TQ4
                self.note_quota(stop)
                self.end(row, O.BLOCKED, B.QUOTA.value, stop_reason=stop["reason"], stop_detail=stop["detail"],
                         stop_status=stop.get("status"))
                return None
        if stop and stop.get("reason") in codes.WAITING_STOPS:
            # 1.5.7 P5: no answer — the engine looks at the prerequisites itself (analyze again, a person's plan gate,
            # or the same wait: the member is stopped again, at no LLM cost). No seat flag: --sprint / --epic answer
            return ["resume", "--repo", self.o.repo, "--issue", str(issue), "--foreground"]
        if stop and stop["status"] == codes.StepStatus.NEEDS_HUMAN.value:
            if lifecycle.sprint_rerun_problem(state, codes.LeaderAnswer.RERUN.value, self.u.now()) is None:
                return ["resume", "--repo", self.o.repo, "--issue", str(issue), "--foreground",
                        "--answer", codes.LeaderAnswer.RERUN.value] + self.member_flags()            # H8, D6
            self.end(row, O.STOPPED, stop_reason=stop["reason"], stop_detail=stop.get("detail"),
                     stop_status=stop["status"])
            return None
        return self.dev_argv(issue)           # crashed mid-step (S9), or the leader is called again (D24)

    def dev_argv(self, issue):
        return ["dev", "--repo", self.o.repo, "--issue", str(issue), "--mode", codes.RunMode.UNATTENDED.value,
                "--checkout", self.o.checkout, "--foreground"]

    def start_on(self, row, choice, pr_head_sha, dep):
        """The command that starts a new Issue on `choice` (a sprintdag.BaseChoice), or None (the row has its
        outcome): no engine branch / closing pull request on the remote (H10), the base fetched (H6), a stack
        base at the head its pull request names (TS3) that changes no control file (D1). `dep` = the cause of a
        base-unresolved block."""
        issue, u = row["issue"], self.u
        try:
            remote = u.tracker.remote_state(self.gh, issue)                                              # H10
            if remote["branch"] or remote["open_pr"] is not None:
                self.blocked(row, B.REMOTE_BRANCH_EXISTS)
                return None
            got = u.git.fetch_branches(self.ctx, sorted({self.default_branch, choice.branch}))           # H6
            sha = got[choice.branch]
            if choice.stacked_on is not None:
                if sha != pr_head_sha:                                                        # TS3
                    raise gitops.GitError(f"{choice.branch} is {sha[:12]}, its pull request says {pr_head_sha[:12]}")
                moved = u.git.control_changes(self.ctx, got[self.default_branch], sha, issue)            # D1
                if moved:
                    raise gitops.GitError(f"{choice.branch} changes control files: {', '.join(moved)}")
        except (github.GhError, gitops.GitError, OSError) as e:
            self.warn(f"#{issue}: {e}")
            self.blocked(row, B.BASE_UNRESOLVED, dep)
            return None
        row["base"] = {"branch": choice.branch, "sha": sha, "stacked_on": choice.stacked_on}
        row["draft"] = choice.draft
        return (self.dev_argv(issue) + ["--base-sha", sha, "--base-branch", choice.branch]
                + (["--draft"] if choice.draft else []) + self.member_flags())

    def run_member(self, row, paths, argv, extra):
        self.check()
        if engine_sha256(self.o.plugin_root) != self.s["engine_sha256"]:                                 # R8
            raise self.engine_changed()
        issue, first = row["issue"], row["started"] is None
        if first:
            row["started"] = store.now_ts()
            self.save()
        base = row["base"]
        self.log(EV.MEMBER_START, issue=issue, data=dict(
            {"base": None if base is None else dict(base), "draft": row["draft"]}, **extra))
        self.say(f"#{issue}: {argv[0]}" + (f" on {base['branch']}@{base['sha'][:12]}" if base else ""))
        self.beat(force=first)
        self.card(row, boardcards.IN_PROGRESS)              # 1.5.7 B (P1)
        fsafe.make_dirs(paths.issue_dir, root=store._root(paths))
        seen = sum(1 for _ in store.read_log(paths))
        before = _total_cost(self.state(issue)) or 0.0
        rc = self.u.spawn_member(lifecycle.engine_argv(self.o.plugin_root, argv), log_file=paths.engine_log,
                                 rc_file=paths.engine_rc, env=self.o.environ, cwd=self.o.checkout,
                                 on_tick=lambda: self.tick(paths))
        self.member_returned()
        if rc == MEMBER_LOCKED:                            # another engine took the Issue lock first: nothing ran,
            row["started"] = None                          # the same wait as before a start (H5, 1.0.1)
            return lifecycle.lock_holder(paths)
        row["rc"] = rc
        state = self.state(issue)
        self.fill(row, state)
        after = _total_cost(state)
        if after is not None:                  # this run's spend only: a re-run never counts an earlier run again
            self.spent[issue] = round((self.spent.get(issue) or 0.0) + max(0.0, after - before), 6)
        outcome, block = self.judge_member(rc, state, issue)
        stop = (state or {}).get("stop") or {}
        judged = self.__dict__.get("_judged_stop", {}).pop(issue, None) or {}
        code, detail, status = None, None, None
        if outcome == O.STOPPED.value or block == B.QUOTA.value:
            code, detail = stop.get("reason") or row.get("stop_reason"), stop.get("detail")
            status = judged.get("status") or stop.get("status")     # 1.5.10 M: member-end data.stop_status — the
            #                                                           stop the member was judged on (an epic's first)
        elif outcome == O.REFUSED.value:
            code = _refused_code(list(store.read_log(paths))[seen:])
        if block == B.QUOTA.value:
            self.note_quota(stop)
        return self.end(row, O(outcome), block, stop_reason=code, stop_detail=detail, stop_status=status,
                        stop_escalated=judged.get("escalated") is True)

    def judge_member(self, rc, state, issue):
        """(MemberOutcome value, MemberBlock value or None) of a member that ran — judge() unless the supervisor
        judges some members its own way (the sprint's epic members, E6)."""
        return judge(rc, state)

    # -- 1.5.7 B: the sprint board's cards (Supervisor's; none for an epic's children) --
    def card(self, row, column=None):
        pass

    def card_tick(self, force=False):
        pass

    def tick(self, paths):
        """While a member runs: the heartbeat; `waiting-for-quota` is shown while its last log line is a wait."""
        try:
            last = None
            for last in store.read_log(paths):
                pass
            self.member_waiting(last is not None and last.get("event") == codes.LogEvent.WAIT.value)
        except UNREADABLE + (OSError,):
            pass                                            # a line being written; the next tick sees it
        self.beat()


# --- 1.4.0 F1-2: what a repository supervisor shares (moved from sprint._Run, unchanged) ---------------------------

MARKER_ERRORS = (github.GhError, outbound.ScanError, outbound.SecretDetected)


def host_name():
    """This machine's name as it is written to the marker (no character the outgoing text layer would change)."""
    name = "".join(c if c.isascii() and (c.isalnum() or c in "._-") else "-" for c in socket.gethostname())
    return name or "unknown-host"


def marker_running(run, ended=codes.SPRINT_ENDED):
    """The tracker's run marker ({"id", "data"} or None) says a run has not ended — an unreadable one counts as
    running. `ended` = the supervisor's ended states (the first word of the marker's `state`)."""
    if run is None:
        return False
    state = (run["data"] or {}).get("state")
    return not (isinstance(state, str) and state.split(":", 1)[0] in ended)


def raw_config(got):
    """The base commit's config.json as a dict for the feature switches (features.py), None when unreadable — the
    base check refuses a bad file itself."""
    if got is None or got[2] is None:
        return None
    try:
        raw = json.loads(got[2].decode("utf-8", "surrogateescape"))
    except ValueError:
        return None
    return raw if isinstance(raw, dict) else None


class Halt(Exception):
    """The run ends before its last member: a halt code value (the supervisor's halt enum) + a text for its log."""

    def __init__(self, halt, note=""):
        self.halt, self.note = halt.value, note
        super().__init__(f"{self.halt}: {note}")


class Supervisor(MemberRunner):
    """The shared pieces (see the module text). The subclass sets ST / HALT and gives log, save and write_marker()
    (→ the marker comment's id); it holds `self.o` (out, window inputs, the base-check inputs), `self.u` (tracker,
    git, base_check, self_check, now, sleep), `self.s` (state, halt, window, allow_red_base, base_check),
    comment_id, marker_fails, marker_max, last_beat, pending."""

    ST, HALT = codes.SprintState, codes.SprintHalt

    # -- output and records --
    def say(self, text):
        self.o.out.write(f"[{store.now_ts()}] {text}\n")
        self.o.out.flush()

    def warn(self, text):
        self.say("warning: " + text)
        self.log(EV.WARNING, note=text[:1000])

    def set_state(self, state, halt=None):
        self.s["state"], self.s["halt"] = state.value, halt
        self.save()
        self.beat(force=True)

    def beat(self, force=False):
        """Refresh the tracker marker (at least every SPRINT_MARKER_EVERY_S). Never raises: too many failures in a row
        end the run at the next check() — a running member is not left behind (§2.2)."""
        now = self.u.now()
        if not force and self.last_beat is not None and now - self.last_beat < defaults.SPRINT_MARKER_EVERY_S:
            return
        self.last_beat = now
        try:
            self.comment_id = self.write_marker()
            self.marker_fails = 0
        except MARKER_ERRORS as e:
            self.marker_fails += 1
            self.warn(f"run marker not written ({self.marker_fails}): {e}")
            if self.marker_fails >= self.marker_max and self.pending is None:
                self.pending = Halt(self.HALT.MARKER_UNWRITABLE, f"{self.marker_fails} failed writes in a row")

    def on_signal(self, signum, frame):
        if self.pending is None:
            self.pending = Halt(self.HALT.SIGNAL, f"signal {signum}")

    def check(self):
        if self.pending is not None:
            raise self.pending

    def sleep(self):
        self.check()
        self.u.sleep(defaults.SPRINT_POLL_S)
        self.beat()
        self.check()

    # -- before the first member --
    def boundary(self):
        """D3: srt and the gate hook, once — the next member would fail at the same place."""
        ok, message = self.u.self_check()
        if not ok:
            raise Halt(self.HALT.BOUNDARY, message)

    def read_base(self):
        """(sha, blob of the settings or None) of the fetched default branch; sets default_branch and ctx. Halt
        base-red when it cannot be read."""
        o = self.o
        try:
            self.default_branch = self.u.tracker.default_branch(self.gh)
            self.ctx = self.u.git.main_context(o.checkout, base_env=o.environ)
            sha = self.u.git.fetch_branches(self.ctx, [self.default_branch])[self.default_branch]
            got = self.u.git.blob(self.ctx, sha, repoconfig.CONFIG_PATH)
        except (github.GhError, gitops.GitError, OSError) as e:
            raise Halt(self.HALT.BASE_RED, f"the base could not be read: {e}") from None
        return sha, got

    def run_base_check(self, sha, got):
        """§2.7 (H12): the named commands of `sha` (its settings blob `got`) — (ok, red command names, problem or
        None). Records s.base_check, logs base-check and says it."""
        o = self.o
        red, problem, res = [], None, None
        if got is None or not self.u.git.is_regular_mode(got[0]) or got[2] is None:
            problem = "config"
        else:
            res = self.in_thread(lambda: self.u.base_check(basecheck.BaseCheckRequest(
                repo=o.repo, checkout=o.checkout, sha=sha, config_text=got[2].decode("utf-8", "surrogateescape"),
                engine_home=o.engine_home, plugin_root=o.plugin_root, environ=o.environ, srt=o.srt, user_tmp=o.user_tmp,
                force=False, out=o.out)))
            red, problem = list(res.red), res.problem
            self.s["base_check"] = {"sha": sha, "config_sha256": hashlib.sha256(got[2]).hexdigest(), "ok": res.ok,
                                    "record": os.path.basename(res.record or "")}
            self.save()
        ok = res is not None and res.ok
        self.log(EV.BASE_CHECK, data={"sha": sha, "ok": ok, "red": red, "flaky": list(res.flaky) if res else []},
                 note=problem)
        self.say(f"base check {sha[:12]}: {'green' if ok else 'red ' + ', '.join(red)}{' ' + problem if problem else ''}")
        return ok, red, problem

    # -- the window --
    def clock(self):
        return time.strftime("%H:%M", time.localtime(self.u.now()))

    def wait_window(self):
        """§2.6: only before a new member. A member that runs is never cut."""
        window = self.s["window"]
        if sprintdag.in_window(window, self.clock()):
            return
        self.say(f"outside the window {window} — waiting")
        self.log(EV.WAIT, data={"for": "window", "until": window[:5]})
        self.marker_fails, self.marker_max = 0, defaults.SPRINT_MARKER_FAILS_MAX_WINDOW
        self.set_state(self.ST.WAITING_FOR_WINDOW)
        while not sprintdag.in_window(window, self.clock()):
            self.sleep()
        self.check()
        self.marker_fails, self.marker_max = 0, defaults.SPRINT_MARKER_FAILS_MAX
        self.set_state(self.ST.RUNNING)

    # -- 1.5.7 B: the sprint board's cards (boardcards; features.board-cards) --
    _cards = False                        # not opened yet; None = no card in this run

    def cards(self):
        """The run's boardcards.Cards — opened once, after the base's settings were read (s.base_check), with their
        switches (feature_config) — or None."""
        if self._cards is False:
            if self.s is None or self.s.get("base_check") is None:
                return None
            self._cards = boardcards.open_cards(self.gh, self.sp, self.o.checkout, getattr(self, "feature_config", None),
                                                now=self.u.now, say=self.say)
        return self._cards

    def card(self, row, column=None):
        """Move the card of `row`: to `column`, or to what its outcome comes to (boardcards.column_of; None = no
        write). Never raises — the board is a view (an unexpected error turns the cards off for the run)."""
        try:
            c = self.cards()
            got = (column, None) if column is not None else boardcards.column_of(row, self.stop_status(row),
                                                                                           self.stop_escalated(row))
            if c is not None and got is not None:
                c.want(row["issue"], got[0], got[1], pr=row.get("pr"))
        except Exception as e:  # noqa: BLE001
            self.card_failed(e)

    def card_tick(self, force=False):
        """The writes that failed before, and the merged sweep (In review → Done; every BOARD_SWEEP_S unless
        `force` — the run's end). Never raises."""
        try:
            c = self.cards()
            if c is not None:
                c.sweep(force)
        except Exception as e:  # noqa: BLE001
            self.card_failed(e)

    def card_failed(self, e):
        self._cards = None
        self.say(f"warning: board: {type(e).__name__}: {e} — no card is moved in the rest of this run"[:300])

    # -- 1.5.7 M / E: the automatic triage meetings (readiness/v110/triage.md §2.3; features.triage-auto) --
    triage_new = 0                       # follow-up Issues the members made since this run's last numbered meeting
    triage_tries = 0                     # 1.5.7 E: the meetings this run asked triage.auto for that it did not skip

    def triage_made(self, issue):
        """triage.waiting_made of the Issue's state.json now — 0 without the `meetings` unit or a readable state."""
        if getattr(self.u, "meetings", None) is None:
            return 0
        try:
            return self.u.meetings.waiting_made(self.state(issue))
        except UNREADABLE:
            return 0

    def member_counted(self, issue):
        """member(issue), and the follow-up Issues it made (waiting_made after minus before) added to triage_new — even
        when the member ends the run (a halt): the run's end takes them."""
        before = self.triage_made(issue)
        try:
            self.member(issue)
        finally:
            self.triage_new += max(0, self.triage_made(issue) - before)

    def hold_triage(self, trigger, sprint=None):
        """One triage.auto meeting of the `meetings` unit (it reads nothing with the switch off) beside the heartbeat, for
        the follow-ups counted in triage_new; `sprint` = the sprint facts (R1 / R2) or None (a flow). A meeting that was
        numbered (its sessions looked at the queue, held or not — e.g. over its cap) or found nothing waiting starts
        the count again: the next one opens only for follow-ups made after it, never again for the same queue alone.
        One that failed before any session (lock-busy, a GitHub read, an error) keeps the count for the next trigger.
        No meeting while the account waits for its quota (its sessions would not run). Logged (`triage`) when one
        opened. Never raises: a meeting never changes the run (§2.3). → auto's report, or None (none asked)."""
        t = getattr(self.u, "meetings", None)
        if t is None or not self.triage_new or self.s is None or self.quota_waits():
            return None
        try:
            rep = self.in_thread(lambda: t.auto(
                self.gh, pathsmod.TriagePaths(self.o.engine_home, self.o.repo), trigger=trigger,
                config=getattr(self, "feature_config", None), new=self.triage_new, environ=self.o.environ,
                plugin_root=self.o.plugin_root, sprint=sprint, say=self.say))
        except Exception as e:  # noqa: BLE001 — auto never raises; a unit that does changes nothing either
            self.warn(f"triage ({trigger}) not held: {type(e).__name__}: {e} (the follow-ups keep waiting)"[:500])
            return None
        if rep["skipped"] is not None:
            return rep
        self.triage_tries += 1
        if rep["meeting"] is not None or rep["failure"] is None:
            self.triage_new = 0
        self.log(EV.TRIAGE, note=(rep["failure"] or {}).get("detail"), data={
            k: rep[k] for k in ("trigger", "meeting", "held", "failure", "candidates", "decisions", "cost_usd")})
        return rep

    # -- the end --
    def uncaught(self, e, transient_on):
        """(Halt, defect) of an exception the run did not catch: engine-error and a defect incident — 1.5.7 E P8
        (features.transient-infra-stop, `transient_on` = the switch in the base's settings): an outside transient one
        (codes.outside_transient: GitHub still failing after its retries, srt that did not start the command, the git
        remote) halts infra-stop with what failed outside, and no incident (no engine defect)."""
        kind = codes.outside_transient(e) if transient_on else None
        if kind is not None:
            return Halt(self.HALT.INFRA_STOP, f"{codes.TRANSIENT_WHAT[kind]} — {type(e).__name__}: {e}"), False
        return Halt(self.HALT.ENGINE_ERROR, f"{type(e).__name__}: {e}"), True

    def incident(self, tb, note):
        """Readiness R1: the uncaught exception becomes a defect incident; a failure here changes nothing."""
        try:
            sl = incidents.record_sprint_halt(self.sp, tb, note, plugin_root=self.o.plugin_root, environ=self.o.environ)
            if sl:
                self.say(f"engine incident recorded: {sl}")
        except Exception as e:  # noqa: BLE001
            try:
                self.o.out.write(f"engine incident not recorded: {type(e).__name__}: {e}\n"[:1000])
            except Exception:  # noqa: BLE001
                pass
