"""The epic supervisor (1.1.0 E4–E6, readiness/v110/epic.md §4) — fixed engine code, no LLM but the integration check.

`/gld dev|resume <parent>` of an epic (`guild:children`, `features.epics` on) holds the parent's Issue lock (driver)
and runs this: the children (`guild:child` + `Parent Issue: #P`, epicgraph) one after the other in their order, each
in a CHILD engine process (`engine.py dev --foreground --mode unattended … --epic P`, H1 — memberrun, the code the
sprint supervisor uses), judged by exit code and the child's state.json. The parent has no state.json: its record is
`records/<o>/<r>/<P>/epic.json` (schema epic-state) and `epic-log.jsonl` (schema epic-log-line). It imports no driver.

One run looks at every child once, in order (a later child sees what an earlier one came to in this run):
  - closed as completed → `closed` (merged, or closed as decided); closed as not planned → `dropped`;
  - an engine record that finished (its pull request exists) → `done` (not merged yet);
  - an outside dependency not closed as completed, a sibling that blocks, several unmerged siblings without one stack
    top, a stack deeper than EPIC_STACK_MAX_DEPTH → `blocked` (epicgraph.decide);
  - else the child is continued (an engine record) or started on the base the decision names.
After the last child: every child closed / dropped → the integration check (E5) and the parent's close (Q1);
otherwise the run stops `epic-waiting` (needs_human, LLM cost 0) with what it waits for (merge, answer, outside,
quota, window, halt) and the parent's summary comment shows the children. 1.5.13 D (X2): epic-waiting is one of
codes.WAITING_STOPS — it asks nobody, so the parent gets no guild:needs-human (a child waiting for an answer carries
its own); every other stop of the epic does, and so does an epic-waiting a person escalated (codes.waits_for_person). A run without progress ends at the same
stop at once — 0.98.7's empty sessions cannot happen.
"""

import os
import time
import traceback

from . import (codes, defaults, epicgraph, features as featuresmod, github, gitops, lifecycle, memberrun,
               paths as pathsmod, sprintdag, sprinttracker, store)
from .memberrun import UNREADABLE, finished, local_facts

EXIT_OK, EXIT_LOCKED, EXIT_REFUSED, EXIT_NEEDS_HUMAN = 0, 3, 4, 10
O, B, EV = codes.MemberOutcome, codes.MemberBlock, codes.SprintEvent
SR, ES, EW, IS = codes.StopReason, codes.EpicState, codes.EpicWait, codes.IntegrationStatus
DROPPED = "dropped"
"""A child closed as not planned (epic.md §4.5-2): its dependants are blocked dep-not-planned."""
UNIT_NAMES = ("spawn_member", "tracker", "git", "github", "integrate", "now", "sleep")
SUMMARY_MARKER = defaults.MARKER_PREFIX + "epic-summary -->"
INTEGRATION_MARKER = defaults.MARKER_PREFIX + "integration:output -->"      # 0.98.7's marker, the same text
DECIDED_MARKER = defaults.MARKER_PREFIX + "epic-closed-as-decided -->"
SUPPLEMENT_MARKER = "<!-- guild:epic-supplement parent={parent} gap={key} -->"


class EpicOptions:
    """repo, parent (int), mode, checkout, plugin_root, engine_home, environ, out, stage, gh, issue (the parent as
    github.read_issue gave it), default_branch, config (the base commit's settings: features), answer (resume:
    {"answer", "note", …} or None), sprint (the tracking Issue that runs the epic, or None), until (epoch seconds:
    no new child after it, or None)."""

    FIELDS = ("repo", "parent", "mode", "checkout", "plugin_root", "engine_home", "environ", "out", "stage", "gh",
              "issue", "default_branch", "config", "answer", "sprint", "until")

    def __init__(self, **fields):
        if set(fields) != set(self.FIELDS):
            raise TypeError(f"EpicOptions needs exactly {self.FIELDS}")
        for k, v in fields.items():
            setattr(self, k, v)


class EpicUnits:
    """The seams; tests pass doubles for all of them.

    spawn_member  memberrun.spawn_member
    tracker       issue_facts, dep_facts, remote_state, merge_settings, read (sprinttracker)
    git           main_context, fetch_branches, control_changes, local_branch_sha, changed_between (gitops)
    github        child_issues, upsert_marked, add_label, remove_label, close_completed, create_child (github)
    integrate(request) → {verdict: pass|gap|None, rows, seams, gaps: [{key, title, body, depends}], recommendation,
                  note, cost_usd, failed: code|None}   (E5: epicinteg.run_check)
    now() / sleep(seconds)"""

    def __init__(self, **units):
        if set(units) != set(UNIT_NAMES):
            raise TypeError(f"EpicUnits needs exactly {UNIT_NAMES}")
        for k, v in units.items():
            setattr(self, k, v)


def default_units(integrate):
    """The real units; `integrate` is the caller's (the integration check runs sessions — epicinteg)."""
    return EpicUnits(spawn_member=memberrun.spawn_member, tracker=sprinttracker, git=gitops, github=github,
                     integrate=integrate, now=time.time, sleep=time.sleep)


class _Halt(Exception):
    """The run ends before its last child (a signal — `sprint stop` —, a changed engine (R8), a boundary stop)."""

    def __init__(self, note):
        self.note = note
        super().__init__(note)


class EpicRefused(Exception):
    """Nothing is started (exit 4)."""


def epic_paths(engine_home, repo, parent):
    return pathsmod.EnginePaths(engine_home, repo, parent)


def has_record(engine_home, repo, parent):
    """This machine has an epic.json of `parent` (an unreadable one counts: it is the engine's)."""
    paths = epic_paths(engine_home, repo, parent)
    if not os.path.lexists(store.epic_file(paths)):
        return False
    try:
        return store.load_epic(paths) is not None
    except UNREADABLE:
        return True


def allowed_answers(stop):
    """The answers a human may give an epic stop (codes.EPIC_ALLOWED_ANSWERS)."""
    return codes.EPIC_ALLOWED_ANSWERS.get((stop or {}).get("reason"), ())


# --- facts: one child's start (shared by the run, `epic check` and `/gld dev <child>`) ------------------------

class Facts:
    """What one look at the epic reads from GitHub and this machine. `children` = [epicgraph.Child]; `items` = the
    child list rows ({number, state, state_reason, …}); rows = {issue: the child's row of this run} (the outcome a
    sibling came to — empty for a read-only look)."""

    def __init__(self, gh, units, engine_home, repo, parent, children, items, default_branch, stack_reason, rows=None):
        self.gh, self.u, self.home, self.repo, self.parent = gh, units, engine_home, repo, parent
        self.children = {c.issue: c for c in children}
        self.items = {it["number"]: it for it in items}
        self.default_branch, self.stack_reason = default_branch, stack_reason
        self.rows = rows if rows is not None else {}
        self._outside = {}

    def state(self, issue):
        return store.load_state(pathsmod.EnginePaths(self.home, self.repo, issue))

    def merged(self, issue):
        it = self.items.get(issue) or {}
        return it.get("state") == "CLOSED" and it.get("state_reason") == "COMPLETED"

    def outside(self, n):
        """(state, state_reason) of an outside dependency; (None, None) when it is no Issue of this repository."""
        if n not in self._outside:
            if n in self.items:
                it = self.items[n]
                self._outside[n] = (it.get("state"), it.get("state_reason"))
            else:
                try:
                    f = self.u.tracker.issue_facts(self.gh, n)
                    self._outside[n] = (f["state"], f["state_reason"])
                except github.GhError as e:
                    if not getattr(e, "not_found", False):
                        raise
                    self._outside[n] = (None, None)
        return self._outside[n]

    def chain(self):
        """{child: the unmerged sibling its engine record is stacked on, or None} (epicgraph.stack_chain)."""
        out = {}
        for n in self.children:
            st = self.state(n)
            base = (st or {}).get("base_branch") or ""
            num = base[len(sprinttracker.BRANCH_PREFIX):] if base.startswith(sprinttracker.BRANCH_PREFIX) else ""
            d = int(num) if num.isdigit() else None
            out[n] = d if d in self.children and d != n and not self.merged(d) else None
        return out

    def verdict(self, sibling, stopped_without_change=None):
        """sprintdag.member_state of one sibling (its row's outcome of this run; `dropped` is the Issue's own
        closed-as-not-planned fact). `stopped_without_change(sibling)` (the run's) turns dep-stopped into default."""
        row = self.rows.get(sibling) or {}
        outcome = row.get("outcome")
        outcome = None if outcome in (DROPPED, None) else outcome
        st = self.state(sibling)
        v = sprintdag.member_state(self.u.tracker.dep_facts(self.gh, sibling, local_facts(st), outcome=outcome))
        if v.block == B.DEP_STOPPED.value and stopped_without_change is not None and stopped_without_change(sibling):
            v = sprintdag.DepVerdict(codes.DepBase.DEFAULT.value)
        return v

    def decide(self, issue, stopped_without_change=None):
        """epicgraph.Decision of child `issue`, plus the head sha a stack base must have (TS3) or None."""
        child = self.children[issue]
        outside = {n: self.outside(n) for n in child.outside}
        verdicts = {s: self.verdict(s, stopped_without_change) for s in child.siblings}
        d = epicgraph.decide(child, outside, verdicts, self.chain(), self.default_branch, self.stack_reason)
        head = None
        if d.choice is not None and d.choice.stacked_on is not None:
            head = verdicts[d.choice.stacked_on].pr["head_sha"]
        return d, head


def read_children(gh, units, parent):
    """(children, items, order) of the parent from GitHub (every page of `guild:child`). EpicGraphError for a cycle
    or two bodies of one number."""
    items = units.github.child_issues(gh)
    children = epicgraph.children_of(parent, items)
    return children, [it for it in items if it["number"] in {c.issue for c in children}], \
        epicgraph.order(children) if children else []


def stack_reason(gh, units, sprint):
    """How the children may stack (epic.md §4.5-6): inside a sprint, its tracker's token; outside, the repository's
    merge settings (merge commits → config, squash only → squash-sync = draft stacks, U1)."""
    token = codes.StackReason.SQUASH_SYNC.value
    if sprint is not None:
        try:
            token = sprintdag.stack_reason_token(units.tracker.read(gh, sprint).body) or token
        except github.GhError:
            pass
    return sprintdag.effective_stack_reason(token, units.tracker.merge_settings(gh))


# --- the run ------------------------------------------------------------------------------------------------

class _Run(memberrun.MemberRunner):
    def __init__(self, options, units):
        o = self.o = options
        self.u = units
        self.epaths = epic_paths(o.engine_home, o.repo, o.parent)
        self.gh = o.gh
        self.s = None
        self.ctx = None
        self.default_branch = o.default_branch
        self.spent = {}
        self.quota_unknown = False
        self.pending = None
        self.rows = {}
        self.facts = None

    # -- memberrun hooks --
    def say(self, text):
        self.o.out.write(f"[{store.now_ts()}] {text}\n")
        self.o.out.flush()

    def log(self, event, **fields):
        store.append_epic_log(self.epaths, self.s["run"], getattr(event, "value", event), **fields)

    def warn(self, text):
        self.say("warning: " + text)
        self.log(EV.WARNING, note=text[:1000])

    def save(self):
        self.s["updated"] = store.now_ts()
        self.s["children"] = [self.rows[n] for n in self.s["order"] if n in self.rows]
        store.save_epic(self.epaths, self.s)

    def beat(self, force=False):
        pass                                     # the parent's lock and epic.json are the heartbeat (no marker)

    def on_signal(self, signum, frame):
        if self.pending is None:
            self.pending = _Halt(f"signal {signum} — no new child after the running one")

    def check(self):
        if self.pending is None and self.o.sprint is not None and os.path.exists(
                pathsmod.SprintPaths(self.o.engine_home, self.o.repo, self.o.sprint).stop_asked):
            self.pending = _Halt(f"sprint #{self.o.sprint} was asked to stop — no new child")   # E6 (epic.md §4.10)
        if self.pending is not None:
            raise self.pending

    def sleep(self):
        self.check()
        self.u.sleep(defaults.SPRINT_POLL_S)
        self.check()

    def member_flags(self):
        return ["--epic", str(self.o.parent)] + (["--sprint", str(self.o.sprint)] if self.o.sprint else [])

    def member_waiting(self, waiting):
        pass

    def member_returned(self):
        pass

    def engine_changed(self):
        return _Halt("the engine's files changed during the run (R8)")

    def record(self, row):
        row["ended"] = store.now_ts() if row["started"] else None
        self.save()
        data = {"rc": row["rc"], "cost_usd": self.spent.get(row["issue"]), "pr": row["pr"],
                "stop_reason": row["stop_reason"], "stop_detail": row["stop_detail"],
                "stop_status": self.stop_status(row)}                                      # 1.5.10 M
        if row["outcome"] == O.BLOCKED.value:
            self.log(EV.MEMBER_BLOCKED, issue=row["issue"], outcome=row["outcome"], block=row["block"],
                     cause=row["cause"], data=data, note=(row.get("note") or None) and row["note"][:1000])
        else:
            self.log(EV.MEMBER_END, issue=row["issue"], outcome=row["outcome"], data=data)
        self.say(f"#{row['issue']}: {row['outcome']}" + (f" ({row['block']}" + (f" by #{row['cause']}" if row["cause"]
                                                                                 else "") + ")" if row["block"] else "")
                 + (f" ({row['stop_reason']})" if row["stop_reason"] else ""))
        if row["started"] and row["stop_reason"] in codes.BOUNDARY_STOPS:                        # H11, D3
            raise _Halt(f"#{row['issue']} {row['outcome']}: {row['stop_reason']} — the next child would stop there too")

    # -- one child --
    def new_row(self, child):
        return {"issue": child.issue, "siblings": list(child.siblings), "outside": list(child.outside),
                "outcome": None, "block": None, "cause": None, "stop_reason": None, "stop_detail": None,
                "note": None, "base": None, "pr": None, "draft": False, "rc": None, "merged": False,
                "started": None, "ended": None, "cost_usd": None}

    def attempt(self, row):
        """True = the row has its outcome; else the live holder of the child's Issue lock (H5) or None (free)."""
        issue = row["issue"]
        paths = self.paths(issue)
        try:
            facts = self.u.tracker.issue_facts(self.gh, issue)
        except github.GhError as e:
            self.warn(f"#{issue}: {e}")
            return self.blocked(row, B.BASE_UNRESOLVED)
        if facts["state"] == "CLOSED" and facts["state_reason"] != "COMPLETED":
            row.update(outcome=DROPPED, block=None, cause=None)
            self.set_stop_status(row, None)                 # 1.5.10 M: no stop (member-end data.stop_status)
            return True
        holder = lifecycle.lock_holder(paths)
        if holder is not None:
            return holder
        state = self.state(issue)
        self.fill(row, state)
        if facts["state"] == "CLOSED":
            row["merged"] = True
            return self.end(row, O.CLOSED)
        if finished(state):
            return self.end(row, O.DONE)
        if state is not None and state.get("mode") == codes.RunMode.ATTENDED.value:
            return self.blocked(row, B.ATTENDED_RUN)
        try:
            decision, head = self.facts.decide(issue, lambda s: self.stopped_without_change(issue, s))
        except (github.GhError, *UNREADABLE) as e:
            self.warn(f"#{issue}: its dependencies were not read: {type(e).__name__}: {e}")
            return self.blocked(row, B.BASE_UNRESOLVED)
        if decision.block is not None:
            row["note"] = decision.note
            return self.blocked(row, decision.block, decision.cause)
        argv, extra = None, {}
        if state is not None:
            argv = self.continue_argv(row, state)
            if argv is None:
                return True
            extra = {"resumed": True, "rerun": argv[0] == "resume"}
        if self.quota_waits():
            return self.blocked(row, B.QUOTA)
        if argv is None:
            argv = self.start_on(row, decision.choice, head, decision.choice.stacked_on)
            if argv is None:
                return True
            extra = {"resumed": False, "rerun": False}
        return self.run_member(row, paths, argv, extra)

    # -- the record --
    def new_record(self, prev, children, order, chash):
        keep = prev or {}
        return {
            "format": defaults.FORMAT, "repo": self.o.repo, "parent": self.o.parent, "mode": self.o.mode,
            "sprint": self.o.sprint, "run": keep.get("run", 0) + 1, "plugin_version": memberrun.plugin_version(self.o.plugin_root),
            "engine_sha256": memberrun.engine_sha256(self.o.plugin_root), "started": keep.get("started") or store.now_ts(),
            "updated": store.now_ts(), "state": ES.RUNNING.value, "stop": None, "children_hash": chash,
            "order": list(order), "quota_reset_at": None, "children": [],
            "integration": keep.get("integration") or {"status": IS.PENDING.value, "attempts": 0, "comment_id": None,
                                                       "cost_usd": 0.0, "supplements": [], "gaps": []},
            "summary_comment_id": keep.get("summary_comment_id"), "closed": keep.get("closed"),
            "totals": {"cost_usd": float((keep.get("totals") or {}).get("cost_usd") or 0.0)}}

    def stop(self, reason, detail=(), note="", recommendation=None):
        self.s["state"] = ES.STOPPED.value if reason != SR.EPIC_WAITING.value else ES.WAITING.value
        self.s["stop"] = {"status": codes.StepStatus.NEEDS_HUMAN.value, "reason": reason, "detail": sorted(set(detail)),
                          "note": note[:1000], "at": store.now_ts(), "escalated": False,
                          "recommendation": recommendation}
        self.save()
        self.log(codes.EpicEvent.EPIC_END, note=f"{reason}: {note}"[:1000],
                 data={"state": self.s["state"], "reason": reason, "detail": self.s["stop"]["detail"]})
        self.say(f"stopped: {reason}" + (f" ({', '.join(self.s['stop']['detail'])})" if detail else "") + f" — {note}")
        self.publish(needs_human=codes.waits_for_person(self.s["stop"]))    # 1.5.13 D: epic-waiting asks nobody
        return EXIT_NEEDS_HUMAN

    # -- GitHub: the parent's summary comment and labels --
    def known_comments(self):
        """1.2.0 H2-R2: the parent's comment ids this record keeps (summary, integration) — github's `known`: a first
        write takes a landed copy of its exact text that is not one of these (died after the POST, before the save)."""
        return [c for c in (self.s.get("summary_comment_id"), (self.s.get("integration") or {}).get("comment_id"))
                if c is not None]

    def publish(self, needs_human):
        try:
            cid = self.u.github.upsert_marked(self.gh, self.o.parent, self.s.get("summary_comment_id"),
                                              summary_text(self.s), SUMMARY_MARKER, known=self.known_comments())
            if cid != self.s.get("summary_comment_id"):
                self.s["summary_comment_id"] = cid
                store.save_epic(self.epaths, self.s)
        except Exception as e:  # noqa: BLE001 — a comment never changes the result
            self.warn(f"the parent's summary comment was not written: {type(e).__name__}: {e}")
        if self.o.mode != codes.RunMode.UNATTENDED.value:
            return
        try:
            if needs_human:
                self.u.github.add_label(self.gh, self.o.parent, github.NEEDS_HUMAN_LABEL)
            else:
                self.u.github.remove_label(self.gh, self.o.parent, github.NEEDS_HUMAN_LABEL)
        except Exception as e:  # noqa: BLE001
            self.warn(f"{github.NEEDS_HUMAN_LABEL} not changed on #{self.o.parent}: {type(e).__name__}: {e}")

    # -- the answer of a human (resume) --
    def answered(self, prev):
        """None = run a round; else the exit code. A stop without an answer: epic-waiting / epic-unreadable /
        epic-no-children look again (the facts may have changed, a look costs no LLM); integration-gap and an
        escalated stop stay until a human answers."""
        ans = (self.o.answer or {}).get("answer")
        stop = (prev or {}).get("stop")
        if ans is None:
            if stop and (stop.get("escalated") or stop["reason"] == SR.INTEGRATION_GAP.value):
                self.o.out.write(f"stopped: {stop['reason']}" + (" (escalated)" if stop.get("escalated") else "")
                                 + f" — answers: {', '.join(allowed_answers(stop))}\n")
                return EXIT_NEEDS_HUMAN
            return None
        if prev is None or not stop:
            raise EpicRefused(f"epic #{self.o.parent} is not stopped — nothing to answer")
        if ans not in allowed_answers(stop):
            raise EpicRefused(f"answer {ans!r} is not allowed for {stop['reason']}; allowed: "
                              f"{', '.join(allowed_answers(stop))}")
        return None

    # -- the whole run --
    def go(self):
        prev = store.load_epic(self.epaths)
        rc = self.answered(prev)
        if rc is not None:
            return rc
        ans = (self.o.answer or {}).get("answer")
        if ans == codes.LeaderAnswer.ESCALATE.value:
            self.keep(prev)
            self.s["stop"]["escalated"] = True
            self.s["state"] = ES.STOPPED.value
            self.save()
            self.log(codes.EpicEvent.ANSWER, data={"answer": ans, "reason": prev["stop"]["reason"]})
            self.publish(needs_human=True)   # 1.5.13 D: escalated, even an epic-waiting waits for a person (the label)
            self.o.out.write(f"escalated: epic #{self.o.parent} stays stopped ({prev['stop']['reason']})\n")
            return EXIT_NEEDS_HUMAN
        try:
            return self.rounds(prev, ans)
        except _Halt as e:
            return self.stop(SR.EPIC_WAITING.value, [EW.HALT.value] + self.wait_kinds(), e.note)
        except Exception as e:  # noqa: BLE001 — the epic's record says engine-error, the driver records the incident
            self.o.out.write(traceback.format_exc())
            kind = codes.outside_transient(e) if featuresmod.enabled(self.o.config, codes.TRANSIENT_SWITCH) else None
            if self.s is not None:              # 1.5.7 E P8: an outside transient failure is infra-stop, not engine-error
                try:
                    if kind is not None:
                        self.stop(SR.INFRA_STOP.value, (), f"{codes.TRANSIENT_WHAT[kind]} — {type(e).__name__}: {e}")
                    else:
                        self.stop(SR.ENGINE_ERROR.value, (), f"{type(e).__name__}: {e}")
                except Exception:  # noqa: BLE001
                    self.o.out.write("the epic's stop could not be recorded\n")
            raise

    def keep(self, prev):
        """Go on with the last run's record as it is (an answer that runs no round: escalate, close-as-decided)."""
        self.s = prev
        self.rows = {r["issue"]: r for r in prev.get("children") or ()}

    def rounds(self, prev, ans):
        if prev is not None and ans == codes.LeaderAnswer.CLOSE_AS_DECIDED.value:
            self.keep(prev)
            self.log(codes.EpicEvent.ANSWER, data={"answer": ans, "reason": prev["stop"]["reason"]})
            return self.close(decided=True, note=(self.o.answer or {}).get("note") or "")
        for _ in range(2):                         # a second round only after the supplement children (Q2)
            rc = self.round(prev, ans)
            if rc != "again":
                return rc
            prev, ans = self.s, None
        return self.stop(SR.EPIC_WAITING.value, self.wait_kinds() or [EW.ANSWER.value],
                         "the supplement children were made — the next run starts them")

    def round(self, prev, ans):
        o, u = self.o, self.u
        try:
            children, items, order = read_children(self.gh, u, o.parent)
        except epicgraph.EpicGraphError as e:
            self.s = self.new_record(prev, [], [], None)
            self.save()
            return self.stop(SR.EPIC_UNREADABLE.value, (), str(e))
        except github.GhError as e:
            self.s = self.new_record(prev, [], [], None)
            self.save()
            return self.stop(SR.EPIC_UNREADABLE.value, (), f"the children were not read: {e}")
        chash = epicgraph.children_hash(children) if children else None
        self.s = self.new_record(prev, children, order, chash)
        self.rows = {c.issue: self.new_row(c) for c in children}
        self.save()
        self.log(codes.EpicEvent.EPIC_START, data={"order": order, "children_hash": chash, "answer": ans,
                                                   "sprint": o.sprint, "plugin_version": self.s["plugin_version"]})
        if prev is not None and prev.get("children_hash") not in (None, chash):
            self.warn(f"the children changed since the last run ({prev.get('children_hash')} → {chash})")
        roster = next((epicgraph.roster_numbers(c.get("body")) for c in (o.issue or {}).get("comments") or ()
                       if epicgraph.roster_numbers(c.get("body")) is not None), None)
        w = epicgraph.roster_warning(children, roster, o.parent)
        if w:
            self.warn(w)
        if not children:
            return self.stop(SR.EPIC_NO_CHILDREN.value, (), f"no Issue labelled {github.CHILD_LABEL} says "
                             f"`Parent Issue: #{o.parent}` — split the epic first (/gld plan {o.parent} --create)")
        self.publish(needs_human=False)
        integ = self.s["integration"]
        if integ["status"] == IS.GAP.value and ans == codes.LeaderAnswer.RERUN.value:
            integ["status"] = IS.PENDING.value                  # a human fixed the gap: check again
        self.ctx = u.git.main_context(o.checkout, base_env=o.environ)
        self.facts = Facts(self.gh, u, o.engine_home, o.repo, o.parent, children, items, self.default_branch,
                           stack_reason(self.gh, u, o.sprint), rows=self.rows)
        for issue in order:
            self.check()
            if o.until is not None and u.now() >= o.until:
                self.rows[issue]["note"] = "the sprint's window ended — not started"
                continue
            self.member(issue)
        if any(r["outcome"] is None for r in self.rows.values()):
            return self.stop(SR.EPIC_WAITING.value, [EW.WINDOW.value] + self.wait_kinds(),
                             "the sprint's window ended before every child was looked at")
        if all(r["outcome"] in (O.CLOSED.value, DROPPED) for r in self.rows.values()):
            return self.integrate()
        kinds = self.wait_kinds()
        return self.stop(SR.EPIC_WAITING.value, kinds, wait_note(self.rows))

    def wait_kinds(self):
        """What the open children wait for (EpicWait values)."""
        out = set()
        for r in self.rows.values():
            k = wait_kind(r)
            if k:
                out.add(k)
        return sorted(out)

    # -- E5: the integration check and the parent's close --
    def integrate(self):
        integ = self.s["integration"]
        self.s["state"] = ES.INTEGRATING.value
        integ["attempts"] += 1
        self.save()
        self.log(codes.EpicEvent.INTEGRATION_START, data={"attempt": integ["attempts"]})
        req = {"repo": self.o.repo, "parent": self.o.parent, "issue": self.o.issue, "children": [
                   dict(r) for r in self.s["children"]], "default_branch": self.default_branch,
               "bodies": {n: (self.facts.items.get(n) or {}).get("body") or "" for n in self.rows} if self.facts else {},
               "attempt": integ["attempts"], "paths": self.epaths, "checkout": self.o.checkout,
               "environ": self.o.environ, "plugin_root": self.o.plugin_root, "config": self.o.config,
               "gh": self.gh, "out": self.o.out}
        try:
            got = self.u.integrate(req)
        except Exception as e:  # noqa: BLE001 — the check did not run; a human decides (rerun / close-as-decided)
            got = {"verdict": None, "failed": "engine-error", "note": f"{type(e).__name__}: {e}"[:500], "cost_usd": 0.0}
        cost = float(got.get("cost_usd") or 0.0)
        integ["cost_usd"] = round(integ["cost_usd"] + cost, 6)
        self.s["totals"]["cost_usd"] = round(self.s["totals"]["cost_usd"] + cost, 6)
        integ["status"] = {"pass": IS.PASS.value, "gap": IS.GAP.value}.get(got.get("verdict"), IS.PENDING.value)
        integ["gaps"] = [{"key": g["key"], "title": g["title"]} for g in got.get("gaps") or ()][:20]
        self.save()
        self.log(codes.EpicEvent.INTEGRATION_END, data={"verdict": got.get("verdict"), "failed": got.get("failed"),
                                                        "cost_usd": cost, "gaps": len(got.get("gaps") or ())})
        if got.get("verdict") == "pass":
            self.comment_integration(got)
            return self.close(decided=False, note="")
        if got.get("verdict") != "gap":
            return self.stop(SR.INTEGRATION_GAP.value, (), "the integration check did not come to a verdict "
                             f"({got.get('failed') or 'no answer'}): {got.get('note') or ''}".strip())
        self.comment_integration(got)
        if not integ["supplements"] and got.get("gaps"):                               # Q2: once per epic
            made = self.supplements(got["gaps"])
            if made:
                integ["supplements"] = made
                integ["status"] = IS.PENDING.value
                self.save()
                return "again"
        return self.stop(SR.INTEGRATION_GAP.value, (), got.get("note") or "the integration check found gaps",
                         recommendation=got.get("recommendation"))

    def comment_integration(self, got):
        try:
            cid = self.u.github.upsert_marked(self.gh, self.o.parent, self.s["integration"].get("comment_id"),
                                              integration_text(got, self.s), INTEGRATION_MARKER,
                                              known=self.known_comments())
            self.s["integration"]["comment_id"] = cid
            self.save()
        except Exception as e:  # noqa: BLE001
            self.warn(f"the integration comment was not written: {type(e).__name__}: {e}")

    def supplements(self, gaps):
        """Q2: one supplement child per gap (guild:child, `Parent Issue: #P`, `Depends on:` the children it names) —
        the engine's marker on the first line makes a rerun find it instead of making it twice."""
        made = []
        for g in gaps[:defaults.EPIC_SUPPLEMENTS_MAX]:
            deps = [n for n in g.get("depends") or () if n in self.rows]
            body = (f"Parent Issue: #{self.o.parent}\n"
                    + (f"Depends on: {', '.join(f'#{n}' for n in deps)}\n" if deps else "Depends on: none\n")
                    + f"\n{g.get('body') or g['title']}\n\n(the integration check of epic #{self.o.parent} found this "
                      "gap; the engine made this child — epic.md §4.7, Q2)\n")
            try:
                n = self.u.github.create_child(self.gh, g["title"], body,  # 1.1.9: no `[Guild子]` mark, the label says child
                                               SUPPLEMENT_MARKER.format(parent=self.o.parent, key=g["key"]))
            except Exception as e:  # noqa: BLE001
                self.warn(f"supplement child for {g['key']} not made: {type(e).__name__}: {e}")
                continue
            made.append(n)
            self.log(codes.EpicEvent.SUPPLEMENT, issue=n, data={"key": g["key"], "depends": deps})
            self.say(f"supplement child #{n}: {g['title']}")
        return made

    def close(self, decided, note):
        """Q1: the parent gets guild:done (guild:children taken off) and is closed as completed."""
        integ = self.s["integration"]
        integ["status"] = IS.DECIDED.value if decided else IS.PASS.value
        try:
            if decided and note:
                self.u.github.upsert_marked(self.gh, self.o.parent, None, note, DECIDED_MARKER,
                                            known=self.known_comments())
            self.u.github.add_label(self.gh, self.o.parent, github.DONE_LABEL)
            self.u.github.remove_label(self.gh, self.o.parent, github.EPIC_LABEL)
            self.u.github.remove_label(self.gh, self.o.parent, github.NEEDS_HUMAN_LABEL)
            self.u.github.close_completed(self.gh, self.o.parent)
        except Exception as e:  # noqa: BLE001
            return self.stop(SR.INTEGRATION_GAP.value, (), f"the parent could not be closed: {type(e).__name__}: {e}")
        self.s["closed"] = {"at": store.now_ts(), "decided": bool(decided)}
        self.s["state"], self.s["stop"] = ES.DONE.value, None
        self.save()
        self.log(codes.EpicEvent.PARENT_CLOSED, data={"decided": bool(decided)})
        self.say(f"epic #{self.o.parent} closed" + (" as decided" if decided else " — the integration check passed"))
        try:
            self.u.github.upsert_marked(self.gh, self.o.parent, self.s.get("summary_comment_id"), summary_text(self.s),
                                        SUMMARY_MARKER, known=self.known_comments())
        except Exception:  # noqa: BLE001
            pass
        return EXIT_OK


def wait_kind(row):
    """The EpicWait value a child's row adds to the epic's wait, or None (it waits for a sibling, or nothing)."""
    out, block = row["outcome"], row["block"]
    if out is None:
        return None
    if out == O.DONE.value:
        return EW.MERGE.value
    if out in (O.STOPPED.value, O.REFUSED.value, O.FAILED.value, O.SKIPPED_LOCKED.value):
        return EW.ANSWER.value
    if out != O.BLOCKED.value:
        return None
    if block == B.QUOTA.value:
        return EW.QUOTA.value
    if block == B.DEP_UNMERGED.value:
        return EW.MERGE.value
    if block == B.DEP_NOT_DONE.value and row["cause"] in row["outside"]:
        return EW.OUTSIDE.value
    if block in (B.UPSTREAM.value, B.DEP_STOPPED.value, B.DEP_FAILED.value, B.DEP_NOT_DONE.value):
        return None                                  # a sibling's own row says what it waits for
    return EW.ANSWER.value


def wait_note(rows):
    parts = []
    for r in rows.values():
        k = wait_kind(r)
        if k == EW.MERGE.value and r["outcome"] == O.DONE.value:
            parts.append(f"#{r['issue']} PR {r['pr']} to merge")
        elif k == EW.ANSWER.value:
            parts.append(f"#{r['issue']} {r['outcome']}" + (f" ({r['stop_reason'] or r['block']})"
                                                            if r["stop_reason"] or r["block"] else ""))
        elif k == EW.OUTSIDE.value:
            parts.append(f"#{r['issue']} waits for #{r['cause']}")
    return ("waiting: " + "; ".join(parts))[:1000] if parts else "waiting"


def _child_cell(r):
    what = r["outcome"] or "—"
    if r["block"]:
        what += f" ({r['block']}" + (f" #{r['cause']}" if r["cause"] else "") + ")"
    if r["stop_reason"]:
        what += f" — {r['stop_reason']}"
    return what


def summary_text(s):
    """The parent's engine summary comment (epic.md §4.6): one row per child, what the epic waits for."""
    stop = s.get("stop") or {}
    head = {ES.DONE.value: "done — the parent is closed", ES.WAITING.value: "waiting",
            ES.STOPPED.value: "stopped", ES.INTEGRATING.value: "integration check", ES.RUNNING.value: "running"}
    lines = [f"**Epic** (engine): {head.get(s['state'], s['state'])}"
             + (f" — `{stop['reason']}`" + (f" ({', '.join(stop['detail'])})" if stop.get("detail") else "")
                if stop else ""), ""]
    if stop.get("note"):
        lines += [stop["note"], ""]
    lines += ["| # | child | state | PR | base | waits for |", "|---|---|---|---|---|---|"]
    for i, r in enumerate(s.get("children") or (), 1):
        base = r.get("base") or {}
        on = base.get("branch") or "—"
        if base.get("stacked_on"):
            on += " (stack" + (", draft" if r.get("draft") else "") + ")"
        lines.append(f"| {i} | #{r['issue']} | {_child_cell(r)} | {('#%d' % r['pr']) if r.get('pr') else '—'} | "
                     f"{on} | {wait_kind(r) or '—'} |")
    integ = s.get("integration") or {}
    lines += ["", f"integration check: {integ.get('status', 'pending')}"
              + (f" (attempts {integ['attempts']})" if integ.get("attempts") else "")
              + (", supplement children " + ", ".join(f"#{n}" for n in integ["supplements"])
                 if integ.get("supplements") else ""),
              f"run {s.get('run')} · updated {s.get('updated')}"]
    return "\n".join(lines) + "\n"


def integration_text(got, s):
    """The integration comment (0.98.7's marker): the leader's verdict, one row per AC, the seams between children."""
    lines = [f"**Integration check** (engine): `{got.get('verdict')}`", ""]
    rows = got.get("rows") or ()
    if rows:
        lines += ["| AC | children | status | evidence |", "|---|---|---|---|"]
        for r in rows:
            kids = ", ".join(f"#{n}" for n in r.get("children") or ()) or "—"
            lines.append(f"| {str(r.get('ac') or '')[:200]} | {kids} | {r.get('status')} | "
                         f"{str(r.get('evidence') or '')[:300]} |")
    if got.get("seams"):
        lines += ["", "seams between children:"] + [f"- {str(x)[:300]}" for x in got["seams"][:20]]
    if got.get("gaps"):
        lines += ["", "gaps:"] + [f"- {g['title'][:200]}" for g in got["gaps"][:20]]
    if got.get("note"):
        lines += ["", str(got["note"])[:1000]]
    return "\n".join(lines) + "\n"


def run(options, units):
    """The epic engine of one run (the driver holds the parent's Issue lock). Exit 0 closed, 10 stopped, 4 refused."""
    import signal
    import threading
    r = _Run(options, units)
    old = {}
    try:
        if threading.current_thread() is threading.main_thread():
            old = {s: signal.signal(s, r.on_signal) for s in (signal.SIGTERM, signal.SIGHUP)}
        return r.go()
    except EpicRefused as e:
        options.out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    finally:
        for s, h in old.items():
            signal.signal(s, h)


# --- read only: `engine.py epic check` (E8) and `/gld dev <child>` -------------------------------------------

def look(gh, units, engine_home, repo, parent, default_branch, sprint=None):
    """What a run would do now, without starting anything: {parent, order, children_hash, stack_reason, children:
    [{issue, siblings, outside, now: closed|dropped|done|stopped|running|blocked|startable, block, cause, note, base,
    stacked_on, draft, pr}]}. Reads GitHub and this machine's records only."""
    children, items, order = read_children(gh, units, parent)
    reason = stack_reason(gh, units, sprint)
    f = Facts(gh, units, engine_home, repo, parent, children, items, default_branch, reason)
    out = []
    by = {c.issue: c for c in children}
    for n in order:
        c, it = by[n], f.items.get(n) or {}
        row = {"issue": n, "siblings": list(c.siblings), "outside": list(c.outside), "now": None, "block": None,
               "cause": None, "note": None, "base": None, "stacked_on": None, "draft": False, "pr": None}
        st = f.state(n)
        row["pr"] = ((st or {}).get("github") or {}).get("pr_number")
        if st is not None and st.get("base_branch"):              # what its engine record started on (sync reads it)
            base = st["base_branch"]
            num = base[len(sprinttracker.BRANCH_PREFIX):] if base.startswith(sprinttracker.BRANCH_PREFIX) else ""
            row.update(base=base, stacked_on=int(num) if num.isdigit() else None, draft=bool(st.get("draft")))
        paths = pathsmod.EnginePaths(engine_home, repo, n)
        if it.get("state") == "CLOSED":
            row["now"] = "closed" if it.get("state_reason") == "COMPLETED" else DROPPED
        elif lifecycle.lock_holder(paths) is not None:
            row["now"] = "running"
        elif finished(st):
            row["now"] = "done"
        elif st is not None and st.get("stop"):
            row["now"] = "stopped"
            row["note"] = f"{st['stop'].get('reason')} at {st['stop'].get('step')}"
        else:
            try:
                d, _ = f.decide(n)
            except github.GhError as e:
                row.update(now="blocked", block=B.BASE_UNRESOLVED.value, note=str(e)[:300])
                out.append(row)
                continue
            if d.block is not None:
                row.update(now="blocked", block=d.block, cause=d.cause, note=d.note)
            else:
                row["now"] = "continue" if st is not None else "startable"
                if st is None:
                    row.update(base=d.choice.branch, stacked_on=d.choice.stacked_on, draft=d.choice.draft)
        out.append(row)
    return {"repo": repo, "parent": parent, "order": order,
            "children_hash": epicgraph.children_hash(children) if children else None,
            "stack_reason": reason, "default_branch": default_branch, "children": out}


def child_rule(gh, units, engine_home, repo, child, parent, default_branch):
    """`/gld dev <child>` by a human, switch on (epic.md §4.5 end): (ok, text). ok = the child starts on the default
    branch (text = the notice); not ok = it needs a stack or waits (text = the refusal)."""
    children, items, _ = read_children(gh, units, parent)
    if child not in {c.issue for c in children}:
        return True, (f"#{child} says `Parent Issue: #{parent}`, but the child list of #{parent} does not hold it — "
                      "it runs as a single Issue")
    f = Facts(gh, units, engine_home, repo, parent, children, items, default_branch, stack_reason(gh, units, None))
    d, _ = f.decide(child)
    if d.block is None and d.choice.stacked_on is None:
        return True, f"#{child} is a child of epic #{parent} — its dependencies are merged: it starts on {default_branch}"
    dep = d.cause if d.block is not None else d.choice.stacked_on
    if dep is not None and dep in f.children:
        return False, (f"#{child} depends on #{dep} of epic #{parent}, which is not merged — run /gld dev {parent} "
                       f"(it stacks the children) or merge #{dep} first")
    return False, (f"#{child} of epic #{parent} cannot start yet: {d.note or d.block}" +
                   (f" — run /gld dev {parent} or wait for #{dep}" if dep else f" — run /gld dev {parent}"))


def check_text(rep):
    lines = [f"epic {rep['repo']}#{rep['parent']}: {len(rep['children'])} children, order "
             + (" → ".join(f"#{n}" for n in rep["order"]) or "—")
             + f", stack reason {rep['stack_reason'] or '— (no stacks: dep-unmerged)'}"]
    for r in rep["children"]:
        what = r["now"]
        if r["block"]:
            what += f" ({r['block']}" + (f" by #{r['cause']}" if r["cause"] else "") + ")"
        if r["base"]:
            what += f" on {r['base']}" + (" (draft)" if r["draft"] else "")
        deps = ", ".join([f"#{n}" for n in r["siblings"]] + [f"#{n} (outside)" for n in r["outside"]]) or "none"
        lines.append(f"  #{r['issue']:<6} {what}  — depends on {deps}" + (f"  PR #{r['pr']}" if r["pr"] else ""))
        if r["note"]:
            lines.append(f"          {r['note']}")
    start = [r["issue"] for r in rep["children"] if r["now"] in ("startable", "continue")]
    lines.append("startable now: " + (", ".join(f"#{n}" for n in start) or "none"))
    return "\n".join(lines) + "\n"


def status_object(engine_home, repo, parent):
    """epic.json of `parent` on this machine for `status` (None = none)."""
    return store.load_epic(epic_paths(engine_home, repo, parent))


def status_text(s):
    stop = s.get("stop") or {}
    lines = [f"Epic {s['repo']}#{s['parent']}: {s['state']}"
             + (f" — {stop['reason']}" + (f" ({', '.join(stop['detail'])})" if stop.get("detail") else "")
                + (" (escalated)" if stop.get("escalated") else "") if stop else "")]
    if stop.get("note"):
        lines.append(f"- {stop['note']}")
    if stop:
        lines.append(f"- answers: {', '.join(allowed_answers(stop))} (/gld resume {s['parent']} --answer …); "
                     f"/gld resume {s['parent']} without an answer looks at the children again")
    for r in s.get("children") or ():
        base = r.get("base") or {}
        lines.append(f"  #{r['issue']:<6} {_child_cell(r)}" + (f"  PR {r['pr']}" if r.get("pr") else "")
                     + (f"  on {base['branch']}" if base.get("branch") else "") + (" (draft)" if r.get("draft") else ""))
        if r.get("outcome") == O.STOPPED.value:
            lines.append(f"          /gld resume {r['issue']} --answer … then /gld resume {s['parent']}")
    integ = s.get("integration") or {}
    lines.append(f"- integration check: {integ.get('status')}" + (f", ${integ.get('cost_usd', 0.0):.2f}"
                                                                    if integ.get("attempts") else ""))
    lines.append(f"- run {s.get('run')}, updated {s.get('updated')}, cost ${(s.get('totals') or {}).get('cost_usd', 0.0):.2f}"
                 " (the integration check; each child's own cost is in its status)")
    return "\n".join(lines) + "\n"


def features_on(config):
    return featuresmod.enabled(config, "epics")

