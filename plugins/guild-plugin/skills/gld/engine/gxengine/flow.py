"""The flow (1.4.0 F1, v140/f1-flow-mode-design.md) — one endless queue of Ready Issues per repository, one Issue at a
time. No LLM: the queue is flowqueue's rules over the facts read here.

F1-4 (features.flow): `engine.py flow run|status|stop` — the supervisor. It is the sprint's (memberrun.Supervisor:
MemberRunner, the heartbeat, signals, window, base check) without a member table: at every item boundary it looks,
in this order (§2.1), at a stop asked (signal), a changed engine (R8), the window, the quota, the base (checked again
when the default branch's sha moved — red waits), the open engine pull requests (>= max → waits), the stopped items
waiting for a person (>= max → waits), the budget (spent + the next item's absolute cap > max → halts, so it never
spends over it), max-issues, the queue (empty → idle, then finished:drained; 1.4.3: empty with a skip that passes on
its own — engine-busy, retry-after, dep-pr-open — idles without draining, FLOW_WAIT_MAX_S → halted:idle-wait) — and starts the head
of the queue (`dev --foreground --mode unattended`, or the continue / answer command). A wait longer than
FLOW_WAIT_MAX_S halts.
After an item (§2.2): done / closed reset the failure streak, an engine-caused stop or a failure adds one (two in a row
halt), a stop the Issue demands and a refusal or block add none. It holds the repository's supervisor lock (a sprint's
too: never both), writes flow/flow.json, flow/log.jsonl and the flow tracker's run marker (codes and numbers).

F1-11 (features.flow-evolve, requires flow, off by default — the user's FL-7 decision): after a checkpoint with
evolve_due, with no `--retro` conversation to run it, the next boundary that passes the caps runs `/gld evolve` as a
headless `claude -p` session (GLD_UNATTENDED=1, the permission mode pinned to default, FLOW_EVOLVE_MAX_USD) up to its
pull request; its cost is the run's spend, the merge stays a person's (INV1).

1.4.0 merge 2 (wiring c, h1 §1 and §2.3 ①, §5.2): at every checkpoint, with features.health-facts on the base's
settings, `engine.py health scan` of the checkout's default line (a child process, as evolve signals: the flow imports
no health module), then — features.health-propose on — `health propose --github` (the guild:health issues the caps
allow, through the proposal-issue device), else `health candidates --github` (read only: how many are allowed). The
merge queue at that checkpoint (open engine pull requests >= --max-open-prs) passes `--backpressure`: nothing is made.
Off: nothing is called, the segment, the log and the comment are as before. The flow never waits for it.

1.5.0 item 2 (features.maintenance, requires flow — v150/2-maintenance-slot-design.md §2, §5): at the run's first
boundary and at every checkpoint, `engine.py maintenance file --checkout` as a child process (the flow imports no
collector) — the security Issues, the rolling dependency bundle, the person's list; its numbers are a `maintenance`
log line and the checkpoint's maintenance line. The queue's facts carry the switch, the collector's issues.json and
the last new starts (flow.json), so flowqueue ranks a security Issue SECURITY and holds a dependency one `share-full`
past its share. Off: nothing is called, nothing changes. rt7 / mt7: the share's cap is limits.maintenance_share (a cap
of a run with the switch on, default FLOW_MAINT_SHARE_MAX; features.retro-tune may move it), the segment file's
`maintenance.share` says how much of it was used and which Issues it held back, flow.json's `maintenance` keeps the
last share and collector numbers (the feed's FlowSummary.maintenance).

1.5.0 item 1 (v150/1-retro-tune-design.md; features.retro-tune, requires flow, off by default): a checkpoint moves at
most one cap (data/tune/knobs.json) by one step and judges it at the next one (tune.checkpoint); the change is a line of
flow/tune.jsonl and flow.json's limits — local records, nothing of the repository or GitHub but a line of the checkpoint
comment. Every boundary reads the ledger (tune_sync), so a person's `flow tune revert` counts while the flow runs.

F1-3: the queue's facts and `engine.py flow queue --repo R [--json]` (read only, no switch — §7.1). GitHub reads per
item boundary are bounded (defaults.FLOW_GH_READS): over it, what was not read counts against starting (a dependency
not read is not merged, a skip is never turned into a start).

Reads (all under repos/<R>/): issues?labels=guild:ready (+ guild:next-sprint with features.triage, guild:sprint for
the open trackers' members) · gh pr list (open: the closing references and the engine heads) · matching-refs gld/ ·
the default branch's settings · issues/<D> for each dependency. Local: each candidate's state.json, Issue lock and
epic.json, the triage meetings' decisions, the repository's live Issue locks.
"""

import calendar
import json
import os
import re
import signal
import threading
import time
import traceback

import subprocess

from . import (aftercare as aftercaremod, basecheck, boardcards, codes, defaults, features as featuresmod, flowqueue,
               fsafe, github, gitops, incidents, lifecycle, maintenance, memberrun, paths as pathsmod, repoconfig, schema,
               sprintdag, sprintfacts, sprinttracker, store, tune, worktrees as worktreesmod)

EXIT_OK, EXIT_LOCKED, EXIT_REFUSED = 0, 3, 4
ENGINE_HEAD = re.compile(r"\Agld/(?:evolve-)?[1-9][0-9]*\Z")
"""§2.1: a pull request whose head is gld/<N> or gld/evolve-<n> is the engine's (a sprint's, a person's dev, the
flow's, evolve's) — every one of them counts against --max-open-prs (the reviewer's load is one)."""
UNREADABLE = memberrun.UNREADABLE


class ReadLimit(Exception):
    """More GitHub reads than one item boundary may make (FLOW_GH_READS)."""


class Reads:
    """A github.Gh that counts its reads and refuses the one over `limit` (ReadLimit)."""

    def __init__(self, gh, limit=defaults.FLOW_GH_READS):
        self.gh, self.limit, self.count = gh, limit, 0
        self.repo, self.owner = gh.repo, getattr(gh, "owner", gh.repo.split("/")[0])

    def _one(self):
        if self.count >= self.limit:
            raise ReadLimit(f"more than {self.limit} GitHub reads at one item boundary")
        self.count += 1

    def path(self, *parts):
        return self.gh.path(*parts)

    def api(self, method, path, fields=None, paginate=False):
        if str(method).upper() != "GET":
            raise ValueError("the flow's reader reads only")
        self._one()
        return self.gh.api(method, path, paginate=paginate) if paginate else self.gh.api(method, path)

    def call(self, *args, **kw):
        self._one()
        return self.gh.call(*args, **kw)


# --- GitHub facts ---------------------------------------------------------------------------------------------------

def _row(r):
    """One REST issue row as flowqueue takes it, or None (a pull request, a row without a number)."""
    if not isinstance(r, dict) or "pull_request" in r or not isinstance(r.get("number"), int):
        return None
    return {"number": r["number"], "state": str(r.get("state") or "").upper(), "labels": github._label_names(r.get("labels")),
            "body": r.get("body") if isinstance(r.get("body"), str) else "",
            "state_reason": str(r.get("state_reason") or "").upper() or None}


def labelled(gh, label):
    """The open Issues carrying `label` (one page of 100, oldest first by number)."""
    rows = gh.api("GET", gh.path(f"issues?labels={github._q(label)}&state=open&per_page=100"))
    if not isinstance(rows, list):
        raise github.GhError("issues list: not a list")
    return sorted((x for x in map(_row, rows) if x), key=lambda x: x["number"])


def issue(gh, n):
    got = _row(gh.api("GET", gh.path("issues", n)))
    if got is None:
        raise github.GhError(f"issues/{n}: not an Issue")
    return got


def open_prs(gh):
    """The open pull requests [{number, head, draft}] (one `gh pr list`). GhError when the list may be cut."""
    raw = gh.call("pr", "list", "--repo", gh.repo, "--state", "open", "--limit", str(github.OPEN_PR_LIST_MAX),
                  "--json", "number,headRefName,isDraft,body,closingIssuesReferences")
    try:
        rows = json.loads(raw)
    except ValueError as e:
        raise github.GhError(f"pr list: unparsable output ({e})") from None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise github.GhError("pr list: not a list")
    if len(rows) >= github.OPEN_PR_LIST_MAX:
        raise github.GhError(f"pr list: {len(rows)} open pull requests — the list may be cut")
    return rows


def engine_prs(rows):
    """§2.1: the open engine pull requests of open_prs' rows [{number, head, draft}] by number."""
    return sorted(({"number": r.get("number"), "head": r.get("headRefName"), "draft": bool(r.get("isDraft"))}
                   for r in rows if isinstance(r.get("headRefName"), str) and ENGINE_HEAD.match(r["headRefName"])),
                  key=lambda p: p["number"])


def closing_of(rows, repo):
    """{Issue: [pull request numbers]} the open pull requests close (github's closing rules)."""
    out = {}
    for r in rows:
        refs = {x["number"] for x in r.get("closingIssuesReferences") or ()
                if isinstance(x, dict) and isinstance(x.get("number"), int) and github._reference_closes(x, repo, x["number"])}
        for n in refs | github._closed_by_body(r.get("body"), repo):
            out.setdefault(n, []).append(r.get("number"))
    return {n: sorted(v) for n, v in out.items()}


def sprint_members(gh, warnings):
    """The members of the open sprint trackers (guild:sprint). A tracker whose table does not parse is warned about
    and its members unknown — the flow does not start what a sprint may hold, so it reads the Issue numbers of every
    `| … | #N |` row instead (conservative)."""
    out = set()
    for t in labelled(gh, flowqueue.SPRINT_LABEL):
        try:
            out |= {m.issue for m in sprintdag.parse_table(t["body"])}
        except sprintdag.SprintTableError as e:
            warnings.append(f"sprint tracker #{t['number']}: {e} — its #N rows count as members")
            out |= {int(n) for n in re.findall(r"\|\s*#([1-9][0-9]*)\s*\|", t["body"])}
    return sorted(out)


def default_features(gh):
    """The default branch's settings as a dict for features.enabled (None: no file or not readable — the defaults)."""
    try:
        text = github.default_branch_file(gh, repoconfig.CONFIG_PATH)
    except github.GhError:
        return None, False
    if text is None:
        return None, True
    try:
        raw = json.loads(text)
    except ValueError:
        return None, False
    return (raw, True) if isinstance(raw, dict) else (None, False)


# --- local facts ----------------------------------------------------------------------------------------------------

def _epoch(ts):
    """Epoch seconds of an engine timestamp (store.now_ts form), None when it is not one."""
    try:
        return float(calendar.timegm(time.strptime(str(ts)[:19], "%Y-%m-%dT%H:%M:%S")))
    except (TypeError, ValueError):
        return None


def _epic_waiting_until(paths):
    """The time an epic's `epic-waiting` stop is looked at again (its `at` + FLOW_RECHECK_S), else None."""
    try:
        epic = store.load_epic(paths)
    except UNREADABLE:
        epic = None
    stop = (epic or {}).get("stop") or {}
    if stop.get("reason") == codes.StopReason.EPIC_WAITING.value and stop.get("escalated") is not True:
        at = _epoch(stop.get("at"))
        return None if at is None else at + defaults.FLOW_RECHECK_S
    return None


def local_of(home, repo, n):
    """flowqueue's `local` entry of Issue n on this machine, or None (no engine state here). 1.5.13 D (X2): an epic's
    parent has no state.json (epic.py) — with its epic.json stopped epic-waiting (not escalated) it still has an entry
    (no record: the flow starts it with `dev` as before), so a flow run looks at the wait again only after
    FLOW_RECHECK_S (flowqueue retry-after) now that the parent carries no guild:needs-human for it. The run it stopped
    in does not (the item is passed, as a prerequisite-wait's): a later flow run does."""
    paths = pathsmod.EnginePaths(home, repo, n)
    try:
        state = store.load_state(paths)
    except UNREADABLE:
        return {"record": True, "mode": None, "stop": None, "finished": False, "running": False,
                "epic_waiting_until": None, "unreadable": True}
    if state is None:
        until = _epic_waiting_until(paths)
        return None if until is None else {"record": False, "mode": None, "stop": None, "finished": False,
                                           "running": False, "epic_waiting_until": until}
    stop = state.get("stop")
    out = {"record": True, "mode": state.get("mode"), "finished": memberrun.finished(state),
           "running": lifecycle.lock_holder(paths) is not None, "epic_waiting_until": None,
           "stop": None if not stop else {k: stop.get(k) for k in ("status", "reason", "detail", "reset_at")}}
    if stop and stop.get("reason") in codes.WAITING_STOPS:       # 1.5.7 P5: what the prerequisite-wait waits for
        out["prerequisites"] = [n for n in stop.get("prerequisites") or () if isinstance(n, int)]
    out["epic_waiting_until"] = _epic_waiting_until(paths)
    return out


def priorities(home, repo):
    """{Issue: P1|P2|P3} of the last applied next-sprint decision of the local triage meetings (§1.3 순위 3)."""
    tp = pathsmod.TriagePaths(home, repo)
    try:
        names = sorted((int(x) for x in os.listdir(tp.root) if x.isdigit()))
    except FileNotFoundError:
        return {}
    out = {}
    for k in names:
        try:
            meeting = store.read_record(tp, tp.meeting_json(k), "triage-meeting")
        except (UNREADABLE + (OSError, ValueError)):
            continue
        for r in (meeting or {}).get("applied") or ():
            if not isinstance(r, dict) or not isinstance(r.get("number"), int):
                continue
            if r.get("decision") == "next-sprint" and r.get("status") == "applied" and r.get("priority") in ("P1", "P2", "P3"):
                out[r["number"]] = r["priority"]
            elif r.get("status") == "applied":
                out.pop(r["number"], None)
    return out


def busy(home, repo):
    """The Issue numbers whose engine runs now in this repository (live Issue locks)."""
    owner, name = pathsmod.split_repo(repo)
    root = os.path.join(pathsmod.EnginePaths(home, repo, 1).records, owner, name)
    return sorted({h.get("issue") for h in lifecycle.live_issue_engines(root) if isinstance(h.get("issue"), int)})


# --- the queue ------------------------------------------------------------------------------------------------------

def gather(gh, home, repo, *, own=(), answered=(), now, limit=defaults.FLOW_GH_READS):
    """(facts for flowqueue.build, extras {open_prs, features, warnings, reads}). GhError / ReadLimit of the first
    reads propagate (the caller says it could not read the queue); a dependency not read counts as not merged."""
    r = Reads(gh, limit)
    warnings = []
    config, read_ok = default_features(r)
    triage_on, epics_on = featuresmod.enabled(config, "triage"), featuresmod.enabled(config, "epics")
    if not read_ok:
        warnings.append("the default branch's settings were not read — every switch counts at its default")
    rows = {}
    for label in flowqueue.entry_labels(triage_on):
        for x in labelled(r, label):
            rows.setdefault(x["number"], x)
    for n in sorted(set(own) | set(answered)):
        if n not in rows:
            try:
                rows[n] = issue(r, n)
            except github.GhError as e:
                warnings.append(f"#{n}: not read ({e})")
    prs = open_prs(r)
    members = sprint_members(r, warnings)
    branches = sprinttracker.engine_branches(r)
    local = {n: x for n in rows if (x := local_of(home, repo, n)) is not None}
    deps = {n: flowqueue.depends(x) for n, x in rows.items()}
    merged = set()
    for d in sorted({d for ds in deps.values() for d in ds}):
        try:
            got = rows[d] if d in rows else issue(r, d)
        except ReadLimit:
            warnings.append(f"dependency #{d}: over the read limit — counted as not merged")
            continue
        except github.GhError as e:
            warnings.append(f"dependency #{d}: not read ({e}) — counted as not merged")
            continue
        if got["state"] == "CLOSED" and got.get("state_reason") in (None, "COMPLETED"):
            merged.add(d)
    settled, dropped = set(), set()
    for d in sorted({d for x in local.values() for d in x.get("prerequisites") or ()}):
        try:                                    # 1.5.7 P5: an Issue or a pull request — the engine reads it exactly
            got = github.prerequisite_state(r, d)
            if got != codes.PrerequisiteState.OPEN.value:
                settled.add(d)
            if got in (codes.PrerequisiteState.DROPPED.value, codes.PrerequisiteState.MISSING.value):
                dropped.add(d)
        except ReadLimit:
            warnings.append(f"prerequisite #{d}: over the read limit — counted as open")
        except github.GhError as e:
            warnings.append(f"prerequisite #{d}: not read ({e}) — counted as open")
    facts = {"issues": [rows[n] for n in sorted(rows)], "triage_on": triage_on, "epics_on": epics_on,
             "sprint_members": members, "closing": closing_of(prs, repo), "branches": branches, "local": local,
             "busy": busy(home, repo), "priorities": priorities(home, repo) if triage_on else {}, "own": sorted(own),
             "answered": sorted(answered), "deps": {n: d for n, d in deps.items() if d},
             "dep_merged": sorted(merged), "prereq_settled": sorted(settled),
             "prereq_dropped": sorted(dropped), "now": now, "maintenance": maintenance_facts(config, home, repo)}
    return facts, {"open_prs": engine_prs(prs), "features": {"triage_on": triage_on, "epics_on": epics_on,
                                                              "read": read_ok},
                   "warnings": warnings, "reads": r.count}


MAINT_SWITCH = "maintenance"


def maintenance_facts(config, home, repo):
    """1.5.0 item 2: flowqueue's `maintenance` fact — None when features.maintenance is off for these settings; else
    {on, kinds (the collector's issues.json), recent (the last FLOW_MAINT_SHARE_LAST new starts of this repository's
    flow.json, oldest first), share_max (rt7: flow.json's limits.maintenance_share, when it has one)}. An unreadable
    file counts as empty (the share then holds nothing back)."""
    if not featuresmod.enabled(config, MAINT_SWITCH):
        return None
    fp = pathsmod.FlowPaths(home, repo)
    try:
        raw = fsafe.read_bytes(os.path.join(pathsmod.maintenance_dir(home, repo), maintenance.LEDGER_FILE),
                               root=store._root(fp), max_bytes=1024 * 1024)
        kinds = maintenance.parse_ledger(json.loads(raw.decode("utf-8")))
    except (OSError, ValueError, fsafe.UnsafePath):
        kinds = {}
    try:
        flow = load(fp)
    except (UNREADABLE + (OSError, ValueError)):
        flow = None
    out = {"on": True, "kinds": kinds, "recent": new_starts((flow or {}).get("items"))}
    cap = ((flow or {}).get("limits") or {}).get("maintenance_share")
    if isinstance(cap, int) and not isinstance(cap, bool):
        out["share_max"] = cap
    return out


def new_starts(items):
    """The last FLOW_MAINT_SHARE_LAST new starts (action dev, started) of flow.json's items, oldest first — the share's
    window (an item going on or answered is no new start)."""
    new = [r["issue"] for r in items or () if r.get("action") == codes.FlowAction.DEV.value and r.get("started")]
    return new[-defaults.FLOW_MAINT_SHARE_LAST:]


def queue_report(gh, home, repo, *, own=(), answered=(), now):
    """`flow queue`: {repo, queue, skipped, counts, open_prs, features, warnings, reads}."""
    facts, extra = gather(gh, home, repo, own=own, answered=answered, now=now)
    got = flowqueue.build(facts)
    return dict({"repo": repo}, **got, counts=flowqueue.counts(got), **extra)


def queue_text(rep):
    f = rep["features"]
    lines = [f"flow queue {rep['repo']}: {len(rep['queue'])} ready, {len(rep['skipped'])} skipped "
             f"(triage {'on' if f['triage_on'] else 'off'}, epics {'on' if f['epics_on'] else 'off'})"]
    for i, q in enumerate(rep["queue"], 1):
        lines.append(f"  {i}. #{q['issue']} {q['rank']} ({q['action']})")
    for s in rep["skipped"]:
        lines.append(f"  skip #{s['issue']}: {s['reason']}"
                     + (f" until {store.now_ts(s['until'])}" if s["until"] is not None else ""))
    prs = rep["open_prs"]
    lines.append(f"open engine pull requests: {len(prs)}"
                 + (" — " + ", ".join(f"#{p['number']} {p['head']}" + (" (draft)" if p["draft"] else "") for p in prs)
                    if prs else ""))
    for w in rep["warnings"]:
        lines.append(f"warning: {w}")
    lines.append(f"github reads: {rep['reads']} of {defaults.FLOW_GH_READS}")
    return "\n".join(lines) + "\n"


def queue_cli(gh, home, repo, out, as_json, now):
    """`engine.py flow queue`. Exit 0, 4 when GitHub does not answer."""
    try:
        rep = queue_report(gh, home, repo, now=now)
    except (github.GhError, ReadLimit) as e:
        out.write(f"refused: the queue cannot be read: {e}\n")
        return EXIT_REFUSED
    out.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n" if as_json else queue_text(rep))
    return EXIT_OK


TUNE_ACTIONS = ("list", "revert", "freeze", "unfreeze", "reset")


def add_parsers(sub, repo_type, issue_type, parser_class):
    """`engine.py flow …` (commands/engine/flow.md)."""
    fl = sub.add_parser("flow", help="1.4.0 F1: the flow — one Ready Issue after the other").add_subparsers(
        dest="action", required=True, parser_class=parser_class)
    x = fl.add_parser("queue", allow_abbrev=False, help="the Ready queue and the skip reasons (read only, no switch)")
    x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    x.add_argument("--json", action="store_true")
    x = fl.add_parser("run", allow_abbrev=False, help="F1-4 (features.flow): start the flow supervisor (detaches)")
    x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    x.add_argument("--tracker", required=True, type=issue_type, help="the flow tracking Issue (guild:flow)")
    x.add_argument("--checkout", required=True)
    x.add_argument("--window", help="HH:MM-HH:MM or none (not given: the earlier run's)")
    x.add_argument("--max-open-prs", type=_positive_int, help=f"open engine PRs before it waits "
                                                              f"(default {defaults.FLOW_MAX_OPEN_PRS})")
    x.add_argument("--max-human-waits", type=_positive_int, help=f"stopped items waiting for a person before it waits "
                                                                 f"(default {defaults.FLOW_MAX_HUMAN_WAITS})")
    x.add_argument("--max-usd", type=_usd, help=f"this run's spend cap (default {defaults.FLOW_MAX_USD:.0f})")
    x.add_argument("--max-issues", type=_positive_int, help="end after this many items (default: none)")
    x.add_argument("--every", type=_positive_int, help=f"done items per checkpoint (default {defaults.FLOW_EVERY})")
    x.add_argument("--idle-exit", type=_positive_int, metavar="MINUTES",
                   help=f"an empty queue this long ends the flow (default {defaults.FLOW_IDLE_EXIT_S // 60})")
    x.add_argument("--unattended", action="store_true", help="nobody answers in a conversation (recorded)")
    x.add_argument("--retro", action="store_true", help="the attended conversation runs /gld flow retro at a checkpoint")
    x.add_argument("--take-over", action="store_true")
    x.add_argument("--foreground", action="store_true")
    x = fl.add_parser("status", allow_abbrev=False, help="the flow's state, caps, items and queue (read only)")
    x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    x.add_argument("--json", action="store_true")
    x.add_argument("--wait", type=float, default=0.0)
    x = fl.add_parser("stop", allow_abbrev=False, help="ask the flow to end after the running item")
    x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    x = fl.add_parser("report", allow_abbrev=False, help="F1-7: the flow's items with their stops, costs and leader "
                                                         "decisions (read only, no switch)")
    x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    x.add_argument("--json", action="store_true", required=True)
    x.add_argument("--segment", type=issue_type, metavar="K", help="only the items of checkpoint segment K")
    x = fl.add_parser("facts", allow_abbrev=False, help="F1-7: the flow's time metrics — cycle, review wait, human "
                                                        "wait, waits by reason (read only, GitHub reads capped)")
    x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    x.add_argument("--json", action="store_true")
    x.add_argument("--segment", type=issue_type, metavar="K", help="only the items of checkpoint segment K")
    x = fl.add_parser("answer", allow_abbrev=False, help="F1-5 (features.flow): answer a flow item's stop — the flow "
                                                         "runs it at its next boundary")
    x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    x.add_argument("--issue", required=True, type=issue_type)
    x.add_argument("--answer", required=True, choices=codes.LeaderAnswer.values())
    x.add_argument("--step", help="as resume --step")
    x.add_argument("--note", help="a short note (leader-decision.md) — as resume --note-file's text")
    x.add_argument("--close-reason", choices=codes.CloseReason.values(), help="close-as-decided only")
    x = fl.add_parser("tune", allow_abbrev=False, help="1.5.0: the caps the checkpoints changed by themselves "
                                                       "(features.retro-tune) — list, take back, freeze; --dry-run: what "
                                                       "they would have changed")
    x.add_argument("what", nargs="?", choices=TUNE_ACTIONS, default="list")
    x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    x.add_argument("--id", help="revert: the adjustment t:<segment>:<knob> (default: the last one in force)")
    x.add_argument("--knob", choices=tune.knob_names(), help="freeze / unfreeze: the cap")
    x.add_argument("--dry-run", action="store_true", help="list: replay the closed segments with the rules (writes "
                                                          "nothing, no switch)")
    x.add_argument("--json", action="store_true")
    return fl


def _positive_int(v):
    import argparse
    try:
        n = int(v, 10)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a positive number: {v!r}") from None
    if n < 1:
        raise argparse.ArgumentTypeError(f"not a positive number: {v!r}")
    return n


def _usd(v):
    import argparse
    try:
        x = float(v)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an amount: {v!r}") from None
    if not x > 0 or x != x or x == float("inf"):
        raise argparse.ArgumentTypeError(f"not an amount: {v!r}")
    return x


# --- F1-4: the supervisor (§2, §4, §5) — features.flow --------------------------------------------------------------
SWITCH = "flow"
EVOLVE_SWITCH = "flow-evolve"
TUNE_SWITCH = "retro-tune"
TUNE_ERRORS = (ValueError, KeyError, TypeError, OSError, schema.ValidationError, fsafe.UnsafePath)
O, B, ST, HL, FN, EV = (codes.MemberOutcome, codes.MemberBlock, codes.FlowState, codes.FlowHalt, codes.FlowFinish,
                        codes.FlowEvent)
WAIT_STATES = {"window": ST.WAITING_FOR_WINDOW, "quota": ST.WAITING_FOR_QUOTA, "base": ST.WAITING_FOR_BASE,
               "merge": ST.WAITING_FOR_MERGE, "human": ST.WAITING_FOR_HUMAN, "idle": ST.IDLE}
WAIT_HALTS = {"base": HL.BASE_RED, "merge": HL.BACKPRESSURE, "human": HL.HUMAN_QUEUE, "skip": HL.IDLE_WAIT}
WAIT_AS = {"skip": "idle"}
"""1.4.3: a wait with a clock of its own that is shown and counted as another — `skip` (an empty queue with skips that
pass on their own, flowqueue.passing) is the state idle and waits.idle, but its own FLOW_WAIT_MAX_S, and the drained
clock (`idle`) starts again after it."""
UNIT_NAMES = ("spawn_member", "base_check", "tracker", "git", "self_check", "facts", "evolve_open", "health", "now",
              "sleep", "maintenance")
OPTIONAL_UNITS = ("aftercare", "meetings")
"""1.5.6 G7: seams a caller may leave out — `aftercare` defaults to aftercare.tick (it does nothing with
features.flow-aftercare off); 1.5.7 E: `meetings` (the triage module, the caller's like self_check — the `flow-item`
meetings; None = no automatic meeting)."""
MARKER_ITEM_KEYS = ("issue", "outcome", "block", "stop_reason", "pr", "draft")


class FlowOptions:
    """repo, tracker, checkout, plugin_root, engine_home, environ, out; window (text, `none` or None = not given);
    the caps (None = not given: the earlier run's, else defaults.FLOW_*): max_open_prs, max_human_waits, max_usd,
    max_issues, every, idle_exit_s; unattended, retro, take_over (bools); srt, user_tmp, stage."""

    FIELDS = ("repo", "tracker", "checkout", "plugin_root", "engine_home", "environ", "out", "window", "max_open_prs",
              "max_human_waits", "max_usd", "max_issues", "every", "idle_exit_s", "unattended", "retro", "take_over",
              "srt", "user_tmp", "stage")

    def __init__(self, **fields):
        if set(fields) != set(self.FIELDS):
            raise TypeError(f"FlowOptions needs exactly {self.FIELDS}")
        for k, v in fields.items():
            setattr(self, k, v)


class FlowUnits:
    """The seams (sprint.SprintUnits' and two more). tracker: read / write_marker / default_branch / remote_state /
    engine_prs / checkpoint (FlowTracker); facts(gh, home, repo, *, own, answered, now) → (facts, extra) (gather);
    evolve_open(repo, checkout, environ, plugin_root) → the unprocessed evolve signals or None (F1-6, evolve_open);
    health(repo, checkout, environ, plugin_root, *, propose, backpressure) → the checkpoint's health facts (1.4.0
    merge 2, health_checkpoint); maintenance(repo, checkout, environ, plugin_root) → the collector's numbers (1.5.0
    item 2, maintenance_file); aftercare(gh, fp, items, *, home, now, environ) → {log, reads, warnings} (1.5.6 G7,
    aftercare.tick — optional, OPTIONAL_UNITS); meetings (1.5.7 E, optional): the triage module (waiting_made, auto,
    FLOW_ITEM) or None — no automatic meeting."""

    def __init__(self, **units):
        if set(units) - set(OPTIONAL_UNITS) != set(UNIT_NAMES):
            raise TypeError(f"FlowUnits needs exactly {UNIT_NAMES} (and may have {OPTIONAL_UNITS})")
        self.aftercare = aftercaremod.tick
        self.meetings = None
        for k, v in units.items():
            setattr(self, k, v)


class FlowTracker:
    """The flow tracking Issue (guild:flow, one per repository — FL-8): its run marker (defaults.FLOW_RUN_MARKER, the
    oldest collaborator comment that has it — POST once, then PATCH, codes and numbers only) and the sprint tracker's
    reads the member run needs."""

    default_branch = staticmethod(sprinttracker.default_branch)
    remote_state = staticmethod(sprinttracker.remote_state)

    @staticmethod
    def read(gh, tracker):
        """sprinttracker.Tracker of the flow tracker (its run = the flow marker)."""
        sprinttracker._issue_row(gh, tracker)
        data = github.read_issue(gh, tracker)
        run = None
        for c in github.collaborator_comments(data, ()):
            if defaults.FLOW_RUN_MARKER in c["body"]:
                rest = c["body"].split(defaults.FLOW_RUN_MARKER, 1)[1].split(defaults.FLOW_RUN_MARKER_END, 1)[0]
                rest = rest.strip().removeprefix("```json").removesuffix("```").strip()
                try:
                    obj = json.loads(rest)
                except ValueError:
                    obj = None
                run = {"id": c["id"], "data": obj if isinstance(obj, dict) else None}
                break
        return sprinttracker.Tracker(tracker, data["body"], data["state"], run)

    @staticmethod
    def write_marker(gh, tracker, comment_id, flow):
        obj = marker_object(flow, store.now_ts())
        text = github._outgoing(gh, "```json\n" + json.dumps(obj, sort_keys=True) + "\n```\n",
                                head=defaults.FLOW_RUN_MARKER + "\n", tail=defaults.FLOW_RUN_MARKER_END + "\n")
        return sprinttracker.write_comment(gh, tracker, comment_id, text)

    @staticmethod
    def engine_prs(gh):
        """§2.1-6: the open engine pull requests [{number, head, draft}] (one bounded read)."""
        return engine_prs(open_prs(Reads(gh, defaults.FLOW_GH_READS)))

    @staticmethod
    def checkpoint(gh, tracker, body):
        """F1-6: one checkpoint comment (numbers and codes, §3 C2) under defaults.FLOW_CHECKPOINT_MARKER."""
        text = github._outgoing(gh, body, head=defaults.FLOW_CHECKPOINT_MARKER + "\n")
        return github._post_comment(gh, tracker, text, known=())

    @staticmethod
    def segment_facts(gh, fp, k):
        """1.5.0 item 1: the review and answer waits of segment k's items (tune.wait_facts over `flow facts`' items) —
        read only, at most FLOW_GH_READS reads; `unread` = the items whose pull requests GitHub did not give: their
        review wait is missing, not short."""
        got = facts_object(gh, fp, segment=k, reads=defaults.FLOW_GH_READS)
        return dict(tune.wait_facts(got["items"]), unread=len(got["github"]["errors"] + got["github"]["skipped"]))


def marker_object(flow, heartbeat):
    """The flow run marker's JSON object — codes and numbers only (R11)."""
    state = flow["state"]
    if flow["halt"] is not None:
        state += ":" + flow["halt"]
    elif flow["finish"] is not None:
        state += ":" + flow["finish"]
    mine = [i for i in flow["items"] if i["run"] == flow["run"]]
    return {"host": flow["host"], "pid": flow["pid"], "state": state, "started": flow["started"],
            "heartbeat": heartbeat, "run": flow["run"], "window": flow["window"], "current": flow["current"],
            "open_prs": flow["open_prs"], "human_waits": flow["human_waits"], "spent_usd": flow["spent_usd"],
            "segment": flow["segment"], "until_checkpoint": flow["until_checkpoint"], "evolve_due": flow["evolve_due"],
            "counts": counts(mine), "items": [{k: i[k] for k in MARKER_ITEM_KEYS} for i in mine[-20:]]}


def checkpoint_text(seg, evolve_by_flow=False):
    """§3 C2: the checkpoint comment — numbers and codes, no LLM, no free text. `evolve_by_flow` (F1-11,
    features.flow-evolve): the flow runs a due evolve itself."""
    w = seg["waits"]
    due = "due — the flow runs `/gld evolve` (features.flow-evolve)" if evolve_by_flow else "due (`/gld evolve`)"
    lines = [f"**Guild (gld) flow checkpoint {seg['segment']}**", "",
             "- items: " + (" · ".join(f"{k} {n}" for k, n in seg["counts"].items()) or "—"),
             f"- cost: ${seg['cost_usd']:.2f}",
             "- waits (min): " + " · ".join(f"{k} {int(v // 60)}" for k, v in w.items()),
             f"- open engine PRs at most: {seg['max_open_prs']}",
             "- evolve: " + (due if seg["evolve_due"] else "not due")
             + (f" — {seg['evolve_signals']} open signals" if seg["evolve_signals"] is not None else ""),
             *(_health_line(seg["health"]) if "health" in seg else ()),
             *(_maintenance_line(seg["maintenance"]) if "maintenance" in seg else ()),
             *(["- tune: " + (" · ".join(map(tune.line_text, seg["tune"])) or "no change")] if "tune" in seg else ()),
             "- engine incidents: " + (", ".join(f"`{x}`" for x in seg["incidents"][:10]) or "none")
             + (f" (+{len(seg['incidents']) - 10})" if len(seg["incidents"]) > 10 else ""),
             "- old records: `engine.py records stale` lists them (nothing removed)"]
    return "\n".join(lines) + "\n"


def _health_line(h):
    """1.4.0 merge 2: the checkpoint comment's health line (features.health-facts) — codes and numbers."""
    if h.get("error") == "scan":
        return ["- health: scan did not answer"]
    made = ", ".join(f"#{n}" for n in h.get("made") or ())
    return [f"- health: scan `{h.get('scan')}` · {h.get('action')} "
            + ("did not answer" if h.get("error") else f"allowed {h.get('allowed')}")
            + (f" (blocked: {', '.join(h['blocked_by'])})" if h.get("blocked_by") else "")
            + (f" · made {made}" if made else "")]


def counts(items):
    """{outcome or not-started: n} of item rows."""
    out = {}
    for r in items:
        key = r["outcome"] or "not-started"
        out[key] = out.get(key, 0) + 1
    return dict(sorted(out.items()))


def evolve_open(repo, checkout, environ, plugin_root):
    """F1-6 (§3 C3): the open (unprocessed) evolve signals of the repository — `engine.py evolve signals --json -` as a
    child process (the flow imports no evolve module; its GitHub reads are its own, capped there). None when it did
    not answer (then no evolve_due)."""
    argv = lifecycle.engine_argv(plugin_root, ["evolve", "signals", "--repo", repo, "--repo-dir", checkout, "--json", "-"])
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=defaults.FLOW_RECHECK_S, env=dict(environ),
                           cwd=checkout, stdin=subprocess.DEVNULL)
        got = json.loads(p.stdout) if p.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    n = (got or {}).get("open") if isinstance(got, dict) else None
    return n if isinstance(n, int) and not isinstance(n, bool) else None


HEALTH_FACTS, HEALTH_PROPOSE = "health-facts", "health-propose"


def health_checkpoint(repo, checkout, environ, plugin_root, *, propose, backpressure):
    """1.4.0 merge 2 (wiring c): the code health at a checkpoint — `engine.py health scan` (the checkout's default line,
    the engine home only) then `health propose --github` (`propose`: features.health-propose — the device makes what
    the caps allow) or `health candidates --github` (read only), `--backpressure` when the merge queue is full. Child
    processes (as evolve_open). {scan: sha12 or None, action: propose | candidates, allowed, blocked_by, made: [issue
    numbers created], error: None or a short code}; a step that did not answer stops there with its error."""
    out = {"scan": None, "action": "propose" if propose else "candidates", "allowed": None, "blocked_by": [],
           "made": [], "error": None}

    def run(args):
        argv = lifecycle.engine_argv(plugin_root, ["health", *args, "--repo", repo, "--json"])
        try:
            p = subprocess.run(argv, capture_output=True, text=True, timeout=defaults.FLOW_RECHECK_S,
                               env=dict(environ), cwd=checkout, stdin=subprocess.DEVNULL)
            got = json.loads(p.stdout) if p.returncode == 0 else None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            got = None
        return got if isinstance(got, dict) else None
    snap = run(["scan", "--git", checkout])
    if snap is None:
        out["error"] = "scan"
        return out
    out["scan"] = str(snap.get("sha") or "")[:12] or None
    rest = ["--github"] + (["--backpressure"] if backpressure else [])
    got = run(["propose", "--git", checkout] + rest if propose else ["candidates"] + rest)
    if got is None:
        out["error"] = out["action"]
        return out
    out["allowed"], out["blocked_by"] = got.get("allowed"), list(got.get("blocked_by") or ())
    out["made"] = [c["number"] for c in got.get("created") or () if isinstance(c, dict)
                   and c.get("status") == "created" and isinstance(c.get("number"), int)]
    return out


def maintenance_file(repo, checkout, environ, plugin_root):
    """1.5.0 item 2 (features.maintenance): `engine.py maintenance file --checkout --json` as a child process (as
    health_checkpoint — the flow imports no collector) → maintenance.summary of its report, or {error: refused |
    no-answer} (the flow never waits for it nor stops on it)."""
    argv = lifecycle.engine_argv(plugin_root, ["maintenance", "file", "--repo", repo, "--checkout", checkout, "--json"])
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=defaults.FLOW_MAINT_TIMEOUT_S,
                           env=dict(environ), cwd=checkout, stdin=subprocess.DEVNULL)
        got = json.loads(p.stdout) if p.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {"error": "no-answer"}
    if not isinstance(got, dict):
        return {"error": "refused" if p.stdout.startswith("refused:") else "no-answer"}
    return maintenance.summary(got)


def _maintenance_line(m):
    """1.5.0 item 2: the checkpoint comment's maintenance line (features.maintenance) — codes and numbers."""
    sh = m.get("share")
    share = "" if not sh else (f" · deps share {sh['used']}/{sh['max']} of the last {sh['starts']} new starts"
                               + (f", held back {', '.join(f'#{n}' for n in sh['skipped'])}" if sh["skipped"] else ""))
    if m.get("error"):
        return [f"- maintenance: `{m['error']}`" + share]
    nums = ", ".join(f"#{n}" for n in m.get("made") or ())
    return [f"- maintenance: security open {m.get('security_open')}"
            + (f" · deps #{m['deps_issue']}" if m.get("deps_issue") else "")
            + (f" · person's list #{m['human_issue']}" if m.get("human_issue") else "")
            + (f" · made {nums}" if nums else "") + share]


def evolve_argv(cap_usd=defaults.FLOW_EVOLVE_MAX_USD):
    """F1-11 (§3 C4b): the headless evolve session — the human's `/gld evolve` as `claude -p`, its JSON result for
    the cost, the permission mode pinned to `default` (whatever the user's settings say, nothing is bypassed: in a
    `-p` session a tool the settings do not allow is denied) and its own spend cap. No role session flag (evolve is a
    command of the skill: the repository's settings and the plugin are what it needs)."""
    return ["claude", "-p", defaults.FLOW_EVOLVE_PROMPT, "--output-format", "json", "--permission-mode", "default",
            "--max-budget-usd", str(float(cap_usd))]


def evolve_cost(fp, k):
    """F1-11: total_cost_usd of the headless evolve's JSON result (the last JSON object line of its output that has
    it), or None (not readable — the caller counts the cap)."""
    try:
        data = fsafe.read_bytes(fp.evolve_log(k), root=store._root(fp), max_bytes=store.MAX_RECORD_BYTES)
    except (OSError, fsafe.UnsafePath):
        return None
    for line in reversed(data.decode("utf-8", "replace").splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        c = obj.get("total_cost_usd") if isinstance(obj, dict) else None
        if isinstance(c, (int, float)) and not isinstance(c, bool) and c >= 0:
            return float(c)
    return None


def default_units(self_check, meetings=None):
    """The real units; `self_check` is the caller's (the driver's, which this module never imports), and so is
    `meetings` (1.5.7 E: the triage module — its meetings are judge sessions this module never starts itself)."""
    return FlowUnits(spawn_member=memberrun.spawn_member, base_check=basecheck.check, tracker=FlowTracker,
                     git=gitops, self_check=self_check, facts=gather, evolve_open=evolve_open,
                     health=health_checkpoint, now=time.time,
                     sleep=time.sleep, maintenance=maintenance_file, aftercare=aftercaremod.tick, meetings=meetings)


# -- the ledger --

def load(fp):
    """flow.json or None (never run here)."""
    return store.read_record(fp, fp.state, "flow-state")


def save(fp, obj):
    if (obj["state"] == ST.HALTED.value) != (obj["halt"] is not None):
        raise ValueError("flow.json: `halt` is set exactly when state = halted")
    if (obj["state"] == ST.FINISHED.value) != (obj["finish"] is not None):
        raise ValueError("flow.json: `finish` is set exactly when state = finished")
    for m in obj["items"]:
        if (m["outcome"] == O.BLOCKED.value) != (m["block"] is not None):
            raise ValueError(f"flow.json: item {m['issue']}: `block` is set exactly when outcome = blocked")
    fsafe.make_dirs(fp.dir, root=store._root(fp))
    return store.write_record(fp, fp.state, obj, "flow-state")


def append_log(fp, tracker, run, event, **fields):
    line = {"format": defaults.FORMAT, "ts": fields.pop("ts", None) or store.now_ts(), "tracker": tracker, "run": run,
            "event": event}
    for k, v in fields.items():
        if k in line:
            raise ValueError(f"flow log field {k!r} is set by the engine")
        if v is not None:
            line[k] = v
    line = json.loads(json.dumps(line))
    schema.validate(line, "flow-log-line")
    fsafe.make_dirs(fp.dir, root=store._root(fp))
    fsafe.append_line(fp.log, json.dumps(line, ensure_ascii=False, separators=(",", ":")), root=store._root(fp))
    return line


def read_log(fp):
    try:
        data = fsafe.read_bytes(fp.log, root=store._root(fp), max_bytes=store.MAX_RECORD_BYTES)
    except FileNotFoundError:
        return []
    return [json.loads(x) for x in data.decode("utf-8").split("\n") if x.strip()]


def account_name(environ):
    """FL-14: the base name of the account folder (CLAUDE_CONFIG_DIR) — a folder name, never an address."""
    d = (environ or {}).get("CLAUDE_CONFIG_DIR")
    return os.path.basename(os.path.normpath(d)) if isinstance(d, str) and d else None


def latest(items):
    """{issue: its last item row}."""
    out = {}
    for r in items:
        out[r["issue"]] = r
    return out


def read_answer(fp, issue):
    """The flow inbox's answer to item `issue` ({answer, step, note, close_reason}) or None (F1-5)."""
    try:
        raw = fsafe.read_bytes(fp.answer_file(issue), root=store._root(fp), max_bytes=64 * 1024)
    except FileNotFoundError:
        return None
    obj = json.loads(raw.decode("utf-8"))
    return obj if isinstance(obj, dict) and isinstance(obj.get("answer"), str) else None


ANSWER_KEYS = ("answer", "step", "reason", "note", "close_reason", "template", "add", "allow_test_change")
"""F1-5: what a flow inbox answer may hold — a human's resume answer (validated by `resume`'s own checks first)."""


def write_answer(fp, issue, answer):
    """F1-5 (§4.2): put a person's answer to the flow's stopped item `issue` in the inbox; the supervisor runs
    `resume --answer` with it at its next boundary (queue rank `answered`). An earlier answer is replaced."""
    obj = {k: answer.get(k) for k in ANSWER_KEYS if answer.get(k) not in (None, "", [], ())}
    obj["at"] = store.now_ts()
    root = store._root(fp)
    fsafe.make_dirs(fp.inbox, root=root)
    fsafe.write_text(fp.answer_file(issue), json.dumps(obj, ensure_ascii=False) + "\n", root=root, mode=0o600)
    return fp.answer_file(issue)


def stopped_item(fp, issue):
    """True when `issue`'s last row in the flow ledger is `stopped` (the flow's own stop)."""
    try:
        flow = load(fp)
    except UNREADABLE:
        return False
    row = latest((flow or {}).get("items") or ()).get(issue)
    return row is not None and row["outcome"] == O.STOPPED.value


def in_progress(fp):
    """F1-5 (§5): the flow's items that are not over — the last row not done / closed / refused, and the running one
    (`taken` lists them for sprint plan)."""
    try:
        flow = load(fp)
    except UNREADABLE:
        return []
    if flow is None:
        return []
    ended = (O.DONE.value, O.CLOSED.value, O.REFUSED.value)
    out = {i for i, r in latest(flow["items"]).items() if r["outcome"] not in ended}
    if flow.get("current"):
        out.add(flow["current"])
    return sorted(out)


def answered(fp):
    """The numbers with an answer in the inbox."""
    try:
        names = os.listdir(fp.inbox)
    except FileNotFoundError:
        return []
    return sorted(int(n[:-5]) for n in names if n.endswith(".json") and n[:-5].isdigit())


class _Refused(Exception):
    """Nothing is started and nothing is written but the output line (exit 4)."""


class _Finish(Exception):
    """The flow ends on its own (codes.FlowFinish value)."""

    def __init__(self, finish):
        self.finish = finish.value
        super().__init__(self.finish)


Halt = memberrun.Halt


class _Run(memberrun.Supervisor):
    ST, HALT = codes.FlowState, codes.FlowHalt

    def __init__(self, options, units):
        self.o, self.u = options, units
        self.sp = pathsmod.FlowPaths(options.engine_home, options.repo, options.tracker)
        self.gh = github.Gh(options.repo, env=options.environ, plugin_root=options.plugin_root)
        self.s = None
        self.comment_id = None
        self.marker_fails, self.marker_max = 0, defaults.SPRINT_MARKER_FAILS_MAX
        self.last_beat = None
        self.pending = None
        self.quota_unknown = False
        self.ctx = None
        self.default_branch = None
        self.feature_config = None
        self.spent = {}
        self.rows = {}
        self.since = {}                  # wait kind → when this wait began (epoch)
        self.passed = set()              # refused / blocked items of this run — not picked again in it
        self.passing = []                # the last queue's skips that pass on their own (flowqueue.passing)
        self.started_items = 0
        self.epics = set()               # the items run as epics (judged from epic.json)
        self.epics_on, self.epic_numbers = False, set()
        self.seg_waits = None            # F1-6: the waits when this run's segment began
        self.seg_max_prs = 0             # F1-6: the most open engine PRs counted in this segment
        self.evolve_prs = 0              # F1-6: open gld/evolve-<n> pull requests last counted
        self.maint_started = False       # 1.5.0 item 2: the run's first collector call made
        self.maint_facts = None          # rt7: the last queue read's facts (the share's kinds), features.maintenance
        self.seg_share_full = set()      # rt7: the Issues skipped share-full at this segment's queue reads (this run)
        self.pinned = {k: getattr(options, k) for k in tune.knob_names() if getattr(options, k, None) is not None}
        self.pin_said = False            # 1.5.0 item 1: the person's flags of this run are in the tune ledger
        self.aftercare_next = None       # 1.5.6 G7: no tick before this time (epoch) — None: the next call ticks
        self.aftercare_off = False       # 1.5.6 G7: the ledger did not read — off for this run

    # -- records (memberrun.Supervisor's hooks) --
    def log(self, event, **fields):
        append_log(self.sp, self.o.tracker, self.s["run"], event.value, **fields)

    def save(self):
        save(self.sp, self.s)

    def write_marker(self):
        return self.u.tracker.write_marker(self.gh, self.o.tracker, self.comment_id, self.s)

    # -- before the first item --
    def prepare(self):
        o = self.o
        try:
            given = None if o.window is None else sprintdag.parse_window(o.window)
            prev = load(self.sp)
        except (ValueError, *UNREADABLE) as e:
            raise _Refused(str(e)) from None
        try:
            tracker = self.u.tracker.read(self.gh, o.tracker)
        except github.GhError as e:
            raise _Refused(str(e)) from None
        if tracker.state != "OPEN":
            raise _Refused(f"the flow tracking Issue {o.tracker} is {tracker.state}, not open")
        if prev is not None and prev["tracker"] != o.tracker:
            raise _Refused(f"this repository's flow tracker is #{prev['tracker']} (flow.json), not #{o.tracker}")
        lim = (prev or {}).get("limits") or {}

        def pick(flag, key, default):
            return flag if flag is not None else lim.get(key, default)
        limits = {"max_open_prs": pick(o.max_open_prs, "max_open_prs", defaults.FLOW_MAX_OPEN_PRS),
                  "max_human_waits": pick(o.max_human_waits, "max_human_waits", defaults.FLOW_MAX_HUMAN_WAITS),
                  "max_usd": float(pick(o.max_usd, "max_usd", defaults.FLOW_MAX_USD)),
                  "max_issues": pick(o.max_issues, "max_issues", None),
                  "every": pick(o.every, "every", defaults.FLOW_EVERY),
                  "idle_exit_s": float(pick(o.idle_exit_s, "idle_exit_s", defaults.FLOW_IDLE_EXIT_S))}
        if isinstance(lim.get("maintenance_share"), int):     # 1.5.0 rt7: inherited, no flag (tune_sync sets it)
            limits["maintenance_share"] = lim["maintenance_share"]
        window = given if o.window is not None else (prev or {}).get("window")
        try:
            os.unlink(self.sp.stop_asked)
        except FileNotFoundError:
            pass
        self.comment_id = tracker.run["id"] if tracker.run else None
        run = (prev or {}).get("run", 0) + 1
        self.s = {
            "format": defaults.FORMAT, "repo": o.repo, "tracker": o.tracker, "run": run, "state": ST.STARTING.value,
            "halt": None, "finish": None, "plugin_version": memberrun.plugin_version(o.plugin_root),
            "engine_sha256": memberrun.engine_sha256(o.plugin_root), "host": memberrun.host_name(), "pid": os.getpid(),
            "account": account_name(o.environ), "started": store.now_ts(), "ended": None, "window": window,
            "unattended": bool(o.unattended), "retro": bool(o.retro), "limits": limits, "base_check": None,
            "quota_reset_at": None, "spent_usd": 0.0, "failure_streak": 0, "open_prs": None, "human_waits": 0,
            "waiting_since": None, "waits": {k: 0.0 for k in WAIT_STATES}, "current": None,
            "segment": (prev or {}).get("segment", 1), "until_checkpoint": (prev or {}).get(
                "until_checkpoint", limits["every"]), "evolve_due": bool((prev or {}).get("evolve_due")),
            "queue": None, "items": list((prev or {}).get("items") or ())}
        other = tracker.run is not None and (tracker.run["data"] or {}).get("host") != self.s["host"]
        if other and memberrun.marker_running(tracker.run, codes.FLOW_ENDED) and not o.take_over:
            self.comment_id = None
            self.save()
            raise Halt(HL.OTHER_HOST, "another machine's flow has not ended (--take-over after a human checked it)")
        self.save()
        self.log(EV.FLOW_START, state=ST.STARTING.value, data={
            "limits": limits, "window": window, "unattended": self.s["unattended"], "take_over": bool(o.take_over),
            "plugin_version": self.s["plugin_version"]})
        self.beat(force=True)

    # -- the boundary (§2.1) --
    def hold(self, kind, note, until=None):
        """Wait for `kind` (one recheck) — its state, a wait line the first time, the time counted; past
        FLOW_WAIT_MAX_S (base / merge / human / skip) → Halt."""
        now = self.u.now()
        shown = WAIT_AS.get(kind, kind)
        for other in [k for k in self.since if k != kind]:
            del self.since[other]
        first = kind not in self.since
        if first:
            self.since[kind] = now
            self.say(f"{note} — waiting")
            self.log(EV.WAIT, data={"for": shown, "until": None if until is None else store.now_ts(until)}, note=note)
            self.s["waiting_since"] = store.now_ts(now)
            self.set_state(WAIT_STATES[shown])
        halt = WAIT_HALTS.get(kind)
        if halt is not None and now - self.since[kind] >= defaults.FLOW_WAIT_MAX_S:
            raise Halt(halt, f"{note} for {int((now - self.since[kind]) // 3600)} h")
        end = now + defaults.FLOW_RECHECK_S if until is None else min(until, now + defaults.FLOW_RECHECK_S)
        while self.u.now() < end:
            self.sleep()
        self.s["waits"][shown] = round(self.s["waits"][shown] + (self.u.now() - now), 3)
        self.save()

    def unhold(self):
        self.since.clear()
        if self.s["state"] != ST.RUNNING.value:
            self.s["waiting_since"] = None
            self.set_state(ST.RUNNING)

    def base_ok(self):
        """§2.1-5: the base checked again when the default branch's sha moved (before the first item too); red →
        False after one wait. The settings of that sha are the switches' (feature_config)."""
        sha, got = self.read_base()
        known = self.s["base_check"]
        if known is None or known["sha"] != sha:
            self.set_state(ST.CHECKING_BASE)
            self.feature_config = memberrun.raw_config(got)
            ok, red, problem = self.run_base_check(sha, got)
            if problem == "srt-canary":
                raise Halt(HL.BOUNDARY, "base check: the srt canary failed")
            if problem == "srt-not-started" and featuresmod.enabled(self.feature_config, codes.TRANSIENT_SWITCH):
                raise Halt(HL.INFRA_STOP, f"base check: {codes.TRANSIENT_WHAT[codes.TransientKind.SRT.value]}")  # E P8
            if ok:
                self.set_state(ST.RUNNING)
        if self.s["base_check"] is not None and self.s["base_check"]["sha"] == sha and self.s["base_check"]["ok"]:
            return True
        self.hold("base", f"the base {sha[:12]} is red")
        return False

    def open_engine_prs(self):
        try:
            prs = self.u.tracker.engine_prs(self.gh)
            n = len(prs)
            self.evolve_prs = sum(1 for p in prs if str(p.get("head") or "").startswith("gld/evolve-"))
        except (github.GhError, ReadLimit) as e:
            self.warn(f"the open engine pull requests were not read: {e} — counted as the cap")
            n = self.s["limits"]["max_open_prs"]           # unknown → wait, never start over the cap
            self.evolve_prs = None
        self.s["open_prs"] = n
        self.seg_max_prs = max(self.seg_max_prs, n)
        return n

    def human_queue(self):
        """§2.1-7: this flow's stopped items (their last row) still stopped needs_human here, without an inbox answer."""
        waiting = answered(self.sp)
        n = 0
        for issue, r in latest(self.s["items"]).items():
            if r["outcome"] != O.STOPPED.value or issue in waiting:
                continue
            try:
                st = self.state(issue)
            except UNREADABLE:
                continue
            if codes.waits_for_person((st or {}).get("stop")):     # 1.5.7 P5: a prerequisite-wait asks nobody
                n += 1
        self.s["human_waits"] = n
        return n

    def own(self):
        """This flow's items that may go on: the last row not done / closed / refused (its state decides the rest)."""
        ended = (O.DONE.value, O.CLOSED.value, O.REFUSED.value)
        return sorted(i for i, r in latest(self.s["items"]).items() if r["outcome"] not in ended)

    def next_item(self):
        """The head of the queue (a fresh read) that this run did not pass already, or None (empty)."""
        self.maintenance_start()
        facts, extra = self.u.facts(self.gh, self.o.engine_home, self.o.repo, own=self.own(),
                                    answered=answered(self.sp), now=self.u.now())
        got = flowqueue.build(facts)
        self.share_seen(facts, got)
        for w in extra.get("warnings") or ():
            self.warn(w)
        self.s["queue"] = {"at": store.now_ts(self.u.now()), "items": got["queue"][:defaults.FLOW_QUEUE_SHOWN],
                           "skipped": got["skipped"], "counts": flowqueue.counts(got)}
        self.save()
        self.log(EV.QUEUE, data={"items": [q["issue"] for q in got["queue"]][:defaults.FLOW_QUEUE_SHOWN],
                                 "skipped": {s["issue"]: s["reason"] for s in got["skipped"]},
                                 "counts": flowqueue.counts(got), "reads": extra.get("reads")})
        # 1.5.13 D: an item this run passed (stopped / refused / blocked) is not picked again in it — its skip that
        # passes on its own (an epic-waiting's retry-after) holds nothing; the next flow run looks at it again
        self.passing = [s for s in flowqueue.passing(got) if s["issue"] not in self.passed]
        self.epics_on = bool(facts.get("epics_on"))
        self.epic_numbers = {x["number"] for x in facts["issues"] if flowqueue.EPIC_LABEL in flowqueue._labels(x)}
        return next((q for q in got["queue"] if q["issue"] not in self.passed or q["action"] == codes.FlowAction.ANSWER.value), None)

    def boundary_once(self):
        if self.seg_waits is None:
            self.seg_waits = dict(self.s["waits"])
        """One pass of §2.1 → the queue item to start, or None after a wait."""
        self.check()
        if memberrun.engine_sha256(self.o.plugin_root) != self.s["engine_sha256"]:
            raise self.engine_changed()
        self.aftercare_tick()
        self.card_tick()                                   # 1.5.7 B: failed card writes again, the merged sweep
        self.triage_after_items()                          # 1.5.7 E: `flow-item` — the last items' new follow-ups
        if not self.quota_waits():
            t0 = self.u.now()
            self.wait_window()
            self.s["waits"]["window"] = round(self.s["waits"]["window"] + (self.u.now() - t0), 3)
        if self.quota_waits():
            # 1.5.13 D (N2b, user decision 01-01): a reset the engine read off the session's rate_limit_event (resetsAt,
            # memberrun.note_quota — never a guess) within FLOW_QUOTA_WAIT_MAX_S is waited for (waiting-for-quota, the
            # time in flow.json quota_reset_at and the wait line), then the flow goes on; unknown or further → halted
            reset = self.s["quota_reset_at"]
            if self.quota_unknown or reset is None or reset - self.u.now() > defaults.FLOW_QUOTA_WAIT_MAX_S:
                raise Halt(HL.QUOTA, "the quota resets " + ("at an unknown time" if reset is None or self.quota_unknown
                                                            else "at " + store.now_ts(reset)) + " — run flow run again then")
            self.hold("quota", f"the quota resets at {store.now_ts(reset)}", until=reset)
            return None
        if not self.base_ok():
            return None
        self.tune_sync()
        lim = self.s["limits"]
        n = self.open_engine_prs()
        self.log(EV.BACKPRESSURE, data={"open": n, "max": lim["max_open_prs"]})
        if n >= lim["max_open_prs"]:
            self.hold("merge", f"{n} open engine pull requests (max {lim['max_open_prs']})")
            return None
        h = self.human_queue()
        if h >= lim["max_human_waits"]:
            self.hold("human", f"{h} stopped items wait for a person (max {lim['max_human_waits']})")
            return None
        if self.evolve_wanted():                     # F1-11: the checkpoint's evolve is the next item (§3 C4b)
            if self.s["spent_usd"] + defaults.FLOW_EVOLVE_MAX_USD > lim["max_usd"]:
                raise Halt(HL.BUDGET, f"${self.s['spent_usd']:.2f} spent + ${defaults.FLOW_EVOLVE_MAX_USD:.2f} for "
                                      f"the checkpoint's evolve > ${lim['max_usd']:.2f}")
            self.run_evolve()
            return None                              # every check again — its pull request now counts
        if self.s["spent_usd"] + defaults.FLOW_ITEM_MAX_USD > lim["max_usd"]:
            raise Halt(HL.BUDGET, f"${self.s['spent_usd']:.2f} spent + ${defaults.FLOW_ITEM_MAX_USD:.2f} for the next "
                                  f"item > ${lim['max_usd']:.2f}")
        if lim["max_issues"] is not None and self.started_items >= lim["max_issues"]:
            raise _Finish(FN.MAX_ISSUES)
        q = self.next_item()
        if q is None and self.passing:               # 1.4.3: 'not now' (engine-busy, retry-after, dep-pr-open) is no drained
            untils = [s["until"] for s in self.passing if s["until"] is not None]
            self.hold("skip", "nothing to start now — " + ", ".join(f"#{s['issue']} {s['reason']}" for s in self.passing),
                      until=min(untils) if untils else None)
            return None
        if q is None:
            since = self.since.get("idle")
            if since is not None and self.u.now() - since >= lim["idle_exit_s"]:
                raise _Finish(FN.DRAINED)
            self.hold("idle", "the queue is empty")
            return None
        self.unhold()
        return q

    # -- one item --
    def new_row(self, q):
        return {"issue": q["issue"], "run": self.s["run"], "rank": q["rank"], "action": q["action"], "outcome": None,
                "block": None, "cause": None, "stop_reason": None, "stop_detail": None, "base": None, "pr": None,
                "draft": False, "rc": None, "started": None, "ended": None, "cost_usd": None,
                "segment": self.s["segment"], "account": self.s["account"],
                "config_sha256": (self.s["base_check"] or {}).get("config_sha256")}

    def start(self, q):
        row = self.new_row(q)
        self.s["items"].append(row)
        self.rows[row["issue"]] = row
        self.s["current"] = row["issue"]
        self.started_items += 1
        self.save()
        try:
            self.member_counted(row["issue"])        # 1.5.7 E: its new follow-ups go to the next boundary's meeting
        finally:
            self.s["current"] = None
        self.after(row)

    def attempt(self, row):
        issue = row["issue"]
        paths = self.paths(issue)
        holder = lifecycle.lock_holder(paths)
        if holder is not None:
            return holder
        state = self.state(issue)
        self.fill(row, state)
        if memberrun.finished(state):
            return self.end(row, O.DONE)
        if issue in self.epic_numbers and self.epics_on:
            self.epics.add(issue)
        argv, extra = None, {"action": row["action"], "rank": row["rank"]}
        if row["action"] == codes.FlowAction.ANSWER.value:
            argv = self.answer_argv(issue)
            if argv is None:
                return self.end(row, O.REFUSED)
            extra.update(resumed=True, rerun=False)
        elif state is not None:
            if state.get("mode") == codes.RunMode.ATTENDED.value:
                return self.blocked(row, B.ATTENDED_RUN)
            argv = self.continue_argv(row, state)
            if argv is None:
                return True
            extra.update(resumed=True, rerun=argv[0] == "resume")
        if self.quota_waits():
            return self.blocked(row, B.QUOTA)
        if argv is None:
            argv = self.dev_argv(issue)
            extra.update(resumed=False, rerun=False)
        return self.run_member(row, paths, argv, extra)

    def answer_argv(self, issue):
        """F1-5: `resume --answer A` of the inbox answer (the human seat — a person answered through the flow)."""
        try:
            got = read_answer(self.sp, issue)
        except (ValueError, OSError, fsafe.UnsafePath) as e:
            self.warn(f"#{issue}: the flow inbox answer is unreadable: {e}")
            got = None
        if got is None:
            return None
        argv = ["resume", "--repo", self.o.repo, "--issue", str(issue), "--foreground", "--answer", got["answer"]]
        for flag, key in (("--step", "step"), ("--reason", "reason"), ("--close-reason", "close_reason"),
                          ("--template", "template")):
            if isinstance(got.get(key), str) and got[key]:
                argv += [flag, got[key]]
        for flag, key in (("--add", "add"), ("--allow-test-change", "allow_test_change")):
            for v in got.get(key) or ():
                if isinstance(v, str) and v:
                    argv += [flag, v]
        if isinstance(got.get("note"), str) and got["note"]:
            note = self.sp.answer_file(issue)[:-5] + ".note.txt"
            fsafe.write_text(note, got["note"], root=store._root(self.sp), mode=0o600)
            argv += ["--note-file", note]
        self.log(EV.ANSWER, issue=issue, data={"answer": got["answer"]})
        return argv

    def judge_member(self, rc, state, issue):
        if issue not in self.epics:
            return memberrun.judge(rc, state)
        try:
            rec = store.load_epic(self.paths(issue))
        except UNREADABLE:
            rec = None
        if rc == memberrun.MEMBER_OK and rec is not None and rec["state"] == codes.EpicState.DONE.value:
            return O.CLOSED.value, None
        if rc in memberrun.MEMBER_STOPPED and rec is not None and rec.get("stop"):
            self.rows[issue]["stop_reason"] = rec["stop"]["reason"]
            self.judged_stop(issue, rec["stop"])            # 1.5.10 M: its status → member-end data.stop_status
            return O.STOPPED.value, None
        if rc == memberrun.MEMBER_REFUSED:
            return O.REFUSED.value, None
        return O.FAILED.value, None

    def record(self, row):
        row["ended"] = store.now_ts() if row["started"] else None
        if row["action"] == codes.FlowAction.ANSWER.value and row["started"]:
            for path in (self.sp.answer_file(row["issue"]), self.sp.answer_file(row["issue"])[:-5] + ".note.txt"):
                try:
                    os.unlink(path)                           # the answer is spent, whatever came of it
                except FileNotFoundError:
                    pass
        cost = self.spent.get(row["issue"])
        if row["started"] and cost is not None:
            row["cost_usd"] = cost
        self.s["spent_usd"] = round(sum(v for v in self.spent.values() if v), 6)
        self.save()
        data = {"rc": row["rc"], "cost_usd": cost, "pr": row["pr"], "stop_reason": row["stop_reason"],
                "stop_detail": row["stop_detail"], "stop_status": self.stop_status(row),
                "log_code": row["stop_reason"] if row["outcome"] == O.REFUSED.value else None}
        if self.stop_escalated(row):
            data["stop_escalated"] = True                 # 1.5.13 D: an escalated epic stop waits for a person
        if row["outcome"] == O.BLOCKED.value:
            self.log(EV.MEMBER_BLOCKED, issue=row["issue"], outcome=row["outcome"], block=row["block"],
                     cause=row["cause"], data=data)
        else:
            self.log(EV.MEMBER_END, issue=row["issue"], outcome=row["outcome"], data=data)
        self.say(f"#{row['issue']}: {row['outcome']}" + (f" ({row['block']})" if row["block"] else "")
                 + (f" ({row['stop_reason']})" if row["stop_reason"] else ""))
        self.beat(force=True)
        if row["started"] and row["stop_reason"] in codes.BOUNDARY_STOPS:
            raise Halt(HL.BOUNDARY, f"#{row['issue']} {row['outcome']}: {row['stop_reason']}")

    def after(self, row):
        """§2.2: what one item's outcome does to the flow."""
        out = row["outcome"]
        if out in (O.DONE.value, O.CLOSED.value):
            self.s["failure_streak"] = 0
            self.done_item(row)
        elif out == O.FAILED.value or (out == O.STOPPED.value and row["stop_reason"] in codes.StopReason.values()
                                       and codes.stop_cause(row["stop_reason"]) == codes.StopCause.ENGINE.value):
            self.s["failure_streak"] += 1
        if out in (O.REFUSED.value, O.BLOCKED.value) and row["block"] != B.QUOTA.value:
            self.passed.add(row["issue"])
        if out in (O.STOPPED.value, O.FAILED.value):
            self.passed.add(row["issue"])
        self.save()
        if self.s["failure_streak"] >= defaults.FLOW_FAILURE_STREAK:
            raise Halt(HL.FAILURE_STREAK, f"{self.s['failure_streak']} engine-caused stops or failures in a row")

    def done_item(self, row):
        """F1-6 (§3): a done / closed item counts toward the checkpoint; the `every`-th closes the segment."""
        self.s["until_checkpoint"] = max(0, self.s["until_checkpoint"] - 1)
        if self.s["until_checkpoint"] == 0:
            self.checkpoint()

    def checkpoint(self):
        """§3 C1–C3 — no person is asked, the flow goes on: C1 the segment file (its items as sprint report's members,
        the waits by reason since the segment began in this run, the most open engine PRs counted; 1.5.0 `facts`: the
        median review wait and answer wait of its items), C2 one comment on
        the flow tracker (numbers and codes only; this repository's engine incidents as a list), C3 evolve_due
        (unprocessed evolve signals >= FLOW_EVOLVE_SIGNALS and no gld/evolve-<n> PR open)."""
        k = self.s["segment"]
        items = [r for r in self.s["items"] if r["segment"] == k]
        waits0 = self.seg_waits or {w: 0.0 for w in self.s["waits"]}
        waits = {w: round(self.s["waits"][w] - waits0.get(w, 0.0), 3) for w in self.s["waits"]}
        signals = self.u.evolve_open(self.o.repo, self.o.checkout, self.o.environ, self.o.plugin_root)
        due = (signals is not None and signals >= defaults.FLOW_EVOLVE_SIGNALS and self.evolve_prs == 0)
        try:
            inc = [i["signature"] for i in incidents.summaries(self.o.engine_home)
                   if (i.get("last") or {}).get("repo") == self.o.repo and "signature" in i]
        except (ValueError, OSError, fsafe.UnsafePath):
            inc = []
        seg = {"format": defaults.FORMAT, "repo": self.o.repo, "tracker": self.o.tracker, "segment": k,
               "closed_at": store.now_ts(), "runs": sorted({r["run"] for r in items}), "counts": counts(items),
               "cost_usd": round(sum(r["cost_usd"] or 0.0 for r in items), 6), "waits": waits,
               "max_open_prs": self.seg_max_prs, "evolve_signals": signals, "evolve_due": due, "incidents": inc,
               "facts": self.checkpoint_facts(k), "members": items}
        health = self.checkpoint_health()
        if health is not None:                       # 1.4.0 merge 2: only with features.health-facts
            seg["health"] = health
        maint = self.maintenance("checkpoint")
        if maint is not None:                        # 1.5.0 item 2: only with features.maintenance
            share = self.share_now()
            seg["maintenance"] = maint if share is None else dict(maint, share=share)   # rt7: tune.measures reads it
        tuned = self.tune_checkpoint(seg)
        if tuned is not None:                        # 1.5.0 item 1: only with features.retro-tune
            seg["tune"] = tuned
        root = store._root(self.sp)
        fsafe.make_dirs(self.sp.segments, root=root)
        fsafe.write_text(self.sp.segment_file(k), json.dumps(seg, ensure_ascii=False, indent=2) + "\n", root=root,
                         mode=0o600)
        self.s["evolve_due"] = due
        self.s["segment"], self.s["until_checkpoint"] = k + 1, self.s["limits"]["every"]
        self.seg_waits, self.seg_max_prs = dict(self.s["waits"]), 0
        self.seg_share_full = set()
        self.save()
        data = {"segment": k, "done": seg["counts"].get(O.DONE.value, 0),
                "closed": seg["counts"].get(O.CLOSED.value, 0), "evolve_due": due, "evolve_signals": signals}
        if health is not None:
            data["health"] = health
        if tuned is not None:
            data["tune"] = [{f: r[f] for f in ("kind", "id", "knob", "from", "to", "verdict") if f in r} for r in tuned]
        self.log(EV.CHECKPOINT, data=data)
        self.say(f"checkpoint {k}: " + ", ".join(f"{a} {b}" for a, b in seg["counts"].items())
                 + f" — ${seg['cost_usd']:.2f}" + (" — evolve due" if due else ""))
        try:
            self.u.tracker.checkpoint(self.gh, self.o.tracker, checkpoint_text(seg, due and self.evolve_by_flow()))
        except memberrun.MARKER_ERRORS as e:
            self.warn(f"checkpoint comment not posted: {e}")

    def checkpoint_facts(self, k):
        """1.5.0 item 1: the segment file's `facts` (tune.wait_facts); not readable → nulls, the flow goes on."""
        try:
            return self.u.tracker.segment_facts(self.gh, self.sp, k)
        except (github.GhError, ReadLimit, ValueError, OSError, *UNREADABLE) as e:
            self.warn(f"segment {k}: the review and answer waits were not read: {e}")
            return dict(tune.NO_FACTS)

    def checkpoint_health(self):
        """1.4.0 merge 2 (wiring c): health_checkpoint with the base's switches — None when features.health-facts is
        off (nothing called). The merge queue is counted again here (open engine PRs >= --max-open-prs →
        --backpressure); a count that did not answer is the cap (as at a boundary)."""
        if not featuresmod.enabled(self.feature_config, HEALTH_FACTS):
            return None
        full = self.open_engine_prs() >= self.s["limits"]["max_open_prs"]
        got = self.u.health(self.o.repo, self.o.checkout, self.o.environ, self.o.plugin_root,
                            propose=featuresmod.enabled(self.feature_config, HEALTH_PROPOSE), backpressure=full)
        got = dict(got or {}, backpressure=full)
        self.say("health: " + (f"scan {got.get('scan')}" if got.get("scan") else "no scan")
                 + (f", {got.get('action')} allowed {got.get('allowed')}" if got.get("allowed") is not None else "")
                 + (f", made {', '.join('#%d' % n for n in got.get('made') or ())}" if got.get("made") else "")
                 + (f" — {got['error']} did not answer" if got.get("error") else ""))
        return got

    # -- 1.5.0 item 2: features.maintenance --
    def maintenance(self, at):
        """The collector (maintenance_file) with the base's switches — None when features.maintenance is off (nothing
        called); else its numbers, logged (`maintenance`, at start | checkpoint) and said."""
        if not featuresmod.enabled(self.feature_config, MAINT_SWITCH):
            return None
        got = dict(self.u.maintenance(self.o.repo, self.o.checkout, self.o.environ, self.o.plugin_root) or {},
                   at=at)
        if not got.get("error"):                     # mt7: flow.json's maintenance (saved with the next record)
            self.s["maintenance"] = dict(self.maint_state(), security_open=got.get("security_open"),
                                         deps_issue=got.get("deps_issue"))
        self.log(EV.MAINTENANCE, data=got)
        self.say("maintenance: " + (f"{got['error']}" if got.get("error") else
                                    f"security open {got.get('security_open')}"
                                    + (f", made {', '.join('#%d' % n for n in got.get('made') or ())}"
                                       if got.get("made") else "")))
        return got

    def maintenance_start(self):
        """At the run's first queue read (§10: an alert does not wait for the first checkpoint)."""
        if not self.maint_started:
            self.maint_started = True
            self.maintenance("start")

    def maint_state(self):
        return self.s.get("maintenance") or {"share_used": None, "share_max": None, "security_open": None,
                                             "deps_issue": None}

    def share_seen(self, facts, got):
        """rt7 / mt7, features.maintenance only: the share at this queue read (flowqueue.share) in flow.json's
        maintenance, and the Issues it held back share-full counted for the segment."""
        sh = flowqueue.share(facts)
        if sh is None:
            return
        self.maint_facts = facts
        self.seg_share_full |= {x["issue"] for x in got["skipped"] if x["reason"] == codes.FlowSkip.SHARE_FULL.value}
        self.s["maintenance"] = dict(self.maint_state(), share_used=sh["used"], share_max=sh["max"])

    def share_now(self):
        """rt7: the segment's `maintenance.share` {used, max, starts, skipped} at its checkpoint — the last queue read's
        kinds, the new starts and the cap as they are now; None before this run read the queue with the switch on."""
        if self.maint_facts is None:
            return None
        m = dict(self.maint_facts["maintenance"], recent=new_starts(self.s["items"]))
        if isinstance(self.s["limits"].get("maintenance_share"), int):
            m["share_max"] = self.s["limits"]["maintenance_share"]
        sh = flowqueue.share(dict(self.maint_facts, maintenance=m))
        self.s["maintenance"] = dict(self.maint_state(), share_used=sh["used"], share_max=sh["max"])
        return dict(sh, skipped=sorted(self.seg_share_full))

    # -- 1.5.0 item 1 (v150/1-retro-tune-design.md §3): features.retro-tune --
    def tune_on(self):
        return featuresmod.enabled(self.feature_config, TUNE_SWITCH)

    def tune_sync(self):
        """The caps as the tune ledger has them (a person may have taken one back since): flag of this run > ledger >
        the earlier run's > default. A flag of a cap the ledger holds is written there once (tune.pin), so the
        adjustment does not come back after this run. With the switch on limits.source names where each comes from. The
        switch off and no ledger: nothing is touched (but rt7: with features.maintenance on, limits gets
        maintenance_share once — the default share when no run had one). Returns the ledger's lines, None when it does not read (the caps
        stay as they are)."""
        lim, on = self.s["limits"], self.tune_on()
        before = json.dumps(lim, sort_keys=True)
        if featuresmod.enabled(self.feature_config, MAINT_SWITCH):    # rt7: the share is a cap of this run
            lim.setdefault("maintenance_share", defaults.FLOW_MAINT_SHARE_MAX)
        try:
            rows = tune.read(self.sp)
            if rows and not self.pin_said:
                new = tune.pin(rows, self.pinned, at=store.now_ts(), segment=self.s["segment"])
                tune.append(self.sp, new)
                rows += new
            self.pin_said = True
        except TUNE_ERRORS as e:
            self.warn(f"the tune ledger was not used: {e}")
            return None
        held = tune.values(rows)
        for knob, v in held.items():
            if knob not in self.pinned and lim.get(knob) != v["value"]:
                self.say(f"tune: {knob} {lim.get(knob)} → {v['value']}")
                lim[knob] = v["value"]
        if on:
            lim["source"] = {k["name"]: "flag" if k["name"] in self.pinned else
                             f"tune:{held[k['name']]['id']}" if (held.get(k["name"]) or {}).get("id") else
                             "default" if lim[k["name"]] == k["default"] else "earlier" for k in tune.load_tables()["knobs"]
                             if k["name"] in lim}
        else:
            lim.pop("source", None)
        if json.dumps(lim, sort_keys=True) != before:
            self.save()
        return rows

    def tune_checkpoint(self, seg):
        """At a checkpoint with the switch on: tune.checkpoint's lines for the closing segment, in the ledger and in
        force from the next boundary — at most one cap by one step, local records only. None with it off; [] when
        something of it does not read (the flow goes on with the caps it has)."""
        if not self.tune_on():
            return None
        rows = self.tune_sync()
        if rows is None:
            return []
        try:
            new = tune.checkpoint(seg, closed_segments(self.sp, seg["segment"]), self.s["limits"], rows,
                                  at=seg["closed_at"], halts=halts_of(read_log(self.sp)), pinned=tuple(self.pinned))
            tune.append(self.sp, new)
        except TUNE_ERRORS as e:
            self.warn(f"segment {seg['segment']}: no adjustment: {type(e).__name__}: {e}")
            return []
        self.tune_sync()
        return new

    # -- F1-11 (§3 C4b): features.flow-evolve --
    def evolve_by_flow(self):
        """The flow runs a due evolve itself: features.flow-evolve on the base's settings (it requires flow) and no
        attended conversation that chose `--retro` (that conversation runs it, C4a)."""
        return featuresmod.enabled(self.feature_config, EVOLVE_SWITCH) and not self.s["retro"]

    def evolve_wanted(self):
        """At a boundary: evolve is due, no gld/evolve-<n> pull request is open (counted at this boundary), the flow
        runs it."""
        return bool(self.s["evolve_due"]) and self.evolve_prs == 0 and self.evolve_by_flow()

    def run_evolve(self):
        """One headless evolve (evolve_argv) for the segment the last checkpoint closed — GLD_UNATTENDED=1, in the
        checkout (evolve writes in its own worktree), judged by nothing but its exit code: its result is a pull
        request a person merges or closes (INV1). Its cost (the JSON result's, else the whole cap) is this run's
        spend; evolve_due is cleared whatever came of it (the next checkpoint counts the signals again)."""
        self.check()
        if memberrun.engine_sha256(self.o.plugin_root) != self.s["engine_sha256"]:
            raise self.engine_changed()
        k = max(1, self.s["segment"] - 1)
        cap = defaults.FLOW_EVOLVE_MAX_USD
        root = store._root(self.sp)
        fsafe.make_dirs(self.sp.segments, root=root)
        self.say(f"segment {k}: evolve is due — /gld evolve runs headless (features.flow-evolve, at most ${cap:.2f})")
        self.beat(force=True)
        env = dict(self.o.environ, GLD_UNATTENDED="1")
        rc = self.u.spawn_member(evolve_argv(cap), log_file=self.sp.evolve_log(k), rc_file=self.sp.evolve_rc(k),
                                 env=env, cwd=self.o.checkout, on_tick=self.beat)
        cost = evolve_cost(self.sp, k)
        counted = cap if cost is None else cost
        key = f"evolve-{k}"
        self.spent[key] = round((self.spent.get(key) or 0.0) + counted, 6)
        self.s["spent_usd"] = round(sum(v for v in self.spent.values() if v), 6)
        self.s["evolve_due"] = False
        self.save()
        self.log(EV.EVOLVE, data={"segment": k, "rc": rc, "cost_usd": cost, "counted_usd": counted})
        self.say(f"segment {k}: evolve ended (exit {rc})" + (f" — ${cost:.2f}" if cost is not None
                                                             else f" — cost not read, ${cap:.2f} counted"))
        self.beat(force=True)

    # -- 1.5.6 G7 (v156/flow-aftercare-design.md): features.flow-aftercare --
    def sleep(self):
        """Supervisor.sleep (every wait's minute — the window, the quota, merge, human, idle) and then a tick after the
        pull requests when one is due: a merge or a review is seen while the flow waits for it."""
        super().sleep()
        self.aftercare_tick()

    def aftercare_tick(self):
        """aftercare.tick at most every AFTERCARE_POLL_S, with the base's switches (nothing called with
        features.flow-aftercare off, or before the base's settings were read). It never stops the flow: whatever it
        raises is a warning (the ledger that does not read turns it off for this run), what it did one `aftercare` log
        line."""
        if self.aftercare_off or self.s is None or not featuresmod.enabled(self.feature_config, aftercaremod.SWITCH):
            return
        now = self.u.now()
        if self.aftercare_next is not None and now < self.aftercare_next:
            return
        self.aftercare_next = now + defaults.AFTERCARE_POLL_S
        try:
            got = self.u.aftercare(self.gh, self.sp, self.s["items"], home=self.o.engine_home, now=now,
                                   environ=self.o.environ,
                                   # 1.5.9 W: the ended PRs' Issue worktrees (features.worktree-cleanup)
                                   worktrees=worktreesmod.after_pr
                                   if featuresmod.enabled(self.feature_config, worktreesmod.SWITCH) else None,
                                   checkout=self.o.checkout) or {}
        except aftercaremod.Unreadable as e:
            self.aftercare_off = True
            self.warn(f"after the pull requests: off for this run — {e}")
            return
        except Halt:
            raise
        except Exception as e:  # noqa: BLE001 — the flow's own work goes on (§8)
            self.warn(f"after the pull requests: {type(e).__name__}: {e}"[:500])
            return
        for w in got.get("warnings") or ():
            self.warn(w)
        data = got.get("log")
        if not data:
            return
        self.log(EV.AFTERCARE, data=data)
        said = []
        if data["merged"]:
            said.append("merged " + " ".join(f"#{n}" for n in data["merged"]))
        if data["closed"]:
            said.append("closed " + " ".join(f"#{n}" for n in data["closed"]))
        if data["labels"]:
            said.append(f"labels off {sum(len(v) for v in data['labels'].values())}")
        said += [f"{k} {v}" for k, v in data["notified"].items()]
        if data["errors"]:
            said.append("errors " + ", ".join(data["errors"]))
        wt = data.get("worktrees") or {}                  # 1.5.9 W6: a kept one retried next tick is not news
        if wt.get("removed"):
            said.append("worktrees removed " + " ".join(f"#{n}" for n in wt["removed"]))
        kept = {n: w for n, w in (wt.get("kept") or {}).items() if w not in codes.WORKTREE_RETRY}
        if kept:
            said.append("worktrees kept " + " ".join(f"#{n} ({w})" for n, w in sorted(kept.items())))
        if said:
            self.say("after the PRs: " + ", ".join(said))

    # -- 1.5.7 E: the automatic triage meeting after a flow item (readiness/v110/triage.md §2.3; features.triage-auto) --
    def triage_after_items(self, at_end=False):
        """Trigger `flow-item` — the sprint's R1 rule at the flow's boundary: when the items since the last numbered
        meeting made new follow-up Issues (triage_new — memberrun.Supervisor.member_counted), one meeting of the waiting
        queue before the next item starts, inside the window; `at_end` (the flow's end, not after a signal or another
        machine's run — finish) whatever the window, for what the last items made. At most started_items + 1 meetings
        asked a run (a meeting that ran no session keeps the count, so the next boundary would ask again — the cap ends
        that). hold_triage reads nothing with the switch off, holds none during a quota wait and never raises: a
        meeting never stops or changes the flow."""
        if self.u.meetings is None or not self.triage_new or self.s is None:
            return
        if self.triage_tries > self.started_items:
            return
        if not at_end and not sprintdag.in_window(self.s["window"], self.clock()):
            return
        self.hold_triage(self.u.meetings.FLOW_ITEM)

    # -- memberrun.MemberRunner hooks --
    def member_flags(self):
        return ["--sprint", str(self.o.tracker)]   # the sprint seat: a quota stop's `rerun` after its reset only (D6)

    def member_waiting(self, waiting):
        want = ST.WAITING_FOR_QUOTA if waiting else ST.RUNNING
        if self.s["state"] != want.value:
            self.s["state"] = want.value
            self.save()

    def member_returned(self):
        if self.s["state"] == ST.WAITING_FOR_QUOTA.value:
            self.set_state(ST.RUNNING)

    def engine_changed(self):
        return Halt(HL.ENGINE_ERROR, "the engine's files changed during the run")

    # -- the end --
    def finish(self, halt=None, finish=None):
        self.card_tick(force=True)                         # 1.5.7 B: the board's last moves (memberrun; never raises)
        if halt is None or halt.halt not in (HL.SIGNAL.value, HL.OTHER_HOST.value):
            self.triage_after_items(at_end=True)           # 1.5.7 E: what the last items made (never raises)
        if halt is not None:
            self.log(EV.HALT, halt=halt.halt, note=halt.note[:1000] or None)
            self.say(f"halted: {halt.halt} — {halt.note}")
        self.s["ended"] = store.now_ts()
        self.s["current"] = None
        if halt is not None:
            self.s["state"], self.s["halt"], self.s["finish"] = ST.HALTED.value, halt.halt, None
        else:
            self.s["state"], self.s["halt"], self.s["finish"] = ST.FINISHED.value, None, finish.finish
        self.save()
        mine = counts([i for i in self.s["items"] if i["run"] == self.s["run"]])
        self.log(EV.FLOW_END, state=self.s["state"], halt=self.s["halt"], finish=self.s["finish"],
                 data={"counts": mine, "spent_usd": self.s["spent_usd"]})
        self.say(f"flow {self.s['state']}" + (f":{self.s['finish']}" if self.s["finish"] else "") + ": "
                 + (", ".join(f"{k} {n}" for k, n in mine.items()) or "nothing started")
                 + f" — ${self.s['spent_usd']:.2f}")
        if halt is None or halt.halt != HL.OTHER_HOST.value:
            self.beat(force=True)
        return EXIT_OK if halt is None else EXIT_REFUSED

    def go(self):
        try:
            try:
                self.prepare()
                self.check()
                self.boundary()
                self.set_state(ST.RUNNING)
                while True:
                    q = self.boundary_once()
                    if q is not None:
                        self.start(q)
            except _Finish as f:
                return self.finish(finish=f)
            except Halt as e:
                return self.finish(e)
        except _Refused as e:
            self.o.out.write(f"refused: {e}\n")
            return EXIT_REFUSED
        except Exception as e:  # noqa: BLE001 — an uncaught exception ends the run, never the item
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


def switch_problem(config):
    """Why `flow run` may not start for these settings (the default branch's), or None (§7.1 features.flow)."""
    if featuresmod.enabled(config, SWITCH):
        return None
    return featuresmod.off_reason(config, SWITCH)


def run(options, units, config=None):
    """`engine.py flow run` in the foreground (the detached supervisor's body). Exit 0 finished, 3 another supervisor
    of the repository (a sprint's too), 4 refused / halted. `config` = the default branch's settings (features.flow)."""
    if options.stage < codes.STAGE4:
        options.out.write("refused: a flow runs from stage 4\n")
        return EXIT_REFUSED
    problem = switch_problem(config)
    if problem:
        options.out.write(f"refused: {problem}\n")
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


# --- status, stop -------------------------------------------------------------------------------------------------

def read_rc(fp):
    try:
        return int(fsafe.read_bytes(fp.supervisor_rc, root=store._root(fp), max_bytes=64).decode().strip())
    except (FileNotFoundError, ValueError):
        return None


def running(fp):
    """The live flow supervisor {pid, …} of this repository, or None (a sprint holding the repository lock is not)."""
    holder = lifecycle.sprint_lock_holder(fp)
    return holder if holder is not None and holder.get("path") == fp.lock else None


def tune_rows(fp):
    """The tune ledger's lines for a view — [] when it does not read (`flow tune` says why)."""
    try:
        return tune.read(fp)
    except tune.TuneError:
        return []


def status_report(fp):
    """{repo, running, pid, rc, flow (flow.json or None), tune (tune.summary, 1.5.0), records}."""
    flow = load(fp)
    holder = running(fp)
    return {"repo": fp.repo, "records": fp.dir, "running": holder is not None,
            "pid": (holder or {}).get("pid"), "rc": read_rc(fp), "flow": flow, "tune": tune.summary(tune_rows(fp))}


def status_text(rep):
    f = rep["flow"]
    lines = [f"Flow {rep['repo']}" + (f" (tracker #{f['tracker']})" if f else "")]
    if f is None:
        lines.append("- supervisor running" if rep["running"] else "- not run on this machine")
        return "\n".join(lines) + "\n"
    head = f"- run {f['run']}: {f['state']}" + (f" ({f['halt']})" if f["halt"] else "") + (
        f" ({f['finish']})" if f["finish"] else "")
    if f["state"] == ST.WAITING_FOR_QUOTA.value and isinstance(f.get("quota_reset_at"), (int, float)):
        head += f" until {store.now_ts(f['quota_reset_at'])} (the quota's reset)"       # 1.5.13 D (N2b)
    if rep["running"]:
        head += f" — supervisor running (pid {rep['pid']})"
    elif f["state"] not in codes.FLOW_ENDED:
        head += " — the supervisor died; `flow run` again continues from the ledger"
    lines.append(head)
    lim = f["limits"]
    lines.append(f"- started {f['started']}" + (f", ended {f['ended']}" if f["ended"] else "")
                 + (f", window {f['window']}" if f["window"] else "") + (" (unattended)" if f["unattended"] else ""))
    lines.append(f"- open engine PRs {f['open_prs'] if f['open_prs'] is not None else '?'}/{lim['max_open_prs']} · "
                 f"waiting for a person {f['human_waits']}/{lim['max_human_waits']} · "
                 f"spent ${f['spent_usd']:.2f}/${lim['max_usd']:.2f}"
                 + (f" · items {lim['max_issues']} at most" if lim["max_issues"] else ""))
    lines.append(f"- segment {f['segment']}: {f['until_checkpoint']} more done until the checkpoint"
                 + (" · evolve due" if f["evolve_due"] else ""))
    t = rep["tune"]
    if t is not None and (t["active"] or t["frozen"]):
        lines.append("- adjusted by the engine: " + (", ".join(
            f"{a['knob']} {a['from']}→{a['to']} ({a['id']}, {a['state']})" for a in t["active"]) or "nothing now")
            + (f" · frozen: {', '.join(t['frozen'])}" if t["frozen"] else ""))
    if f["current"]:
        lines.append(f"- running #{f['current']}")
    for r in f["items"][-10:]:
        what = r["outcome"] or ("running" if r["issue"] == f["current"] else "not ended")
        if r["block"]:
            what += f" ({r['block']})"
        if r["stop_reason"]:
            what += f" — {r['stop_reason']}" + (f" / {r['stop_detail']}" if r["stop_detail"] else "")
        lines.append(f"  #{r['issue']:<6} run {r['run']} {r['action']}: {what}" + (f"  PR {r['pr']}" if r["pr"] else "")
                     + (f"  ${r['cost_usd']:.2f}" if r["cost_usd"] is not None else ""))
    q = f["queue"]
    if q is not None:
        lines.append(f"- queue at {q['at']}: " + (", ".join(f"#{x['issue']}" for x in q["items"]) or "empty")
                     + (" · skipped " + ", ".join(f"#{s['issue']} {s['reason']}" for s in q["skipped"])
                        if q["skipped"] else ""))
    lines.append(f"- records: {rep['records']}")
    return "\n".join(lines) + "\n"


def status(fp, out, as_json=False):
    rep = status_report(fp)
    out.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n" if as_json else status_text(rep))
    if rep["running"]:
        return EXIT_OK
    if rep["rc"] in (EXIT_LOCKED, EXIT_REFUSED):
        return rep["rc"]
    f = rep["flow"]
    return EXIT_OK if f is None or f["state"] == ST.FINISHED.value else EXIT_REFUSED


def stop(fp, out):
    """`engine.py flow stop`: TERM to the live flow supervisor (the running item ends first)."""
    holder = running(fp)
    if holder is None or not isinstance(holder.get("pid"), int):
        out.write("refused: no flow supervisor of this repository is running on this machine\n")
        return EXIT_REFUSED
    try:
        fsafe.make_dirs(fp.dir, root=store._root(fp))
        fsafe.write_text(fp.stop_asked, f"{store.now_ts()}\n", root=store._root(fp), mode=0o600)
    except (OSError, fsafe.UnsafePath) as e:
        out.write(f"warning: the stop mark was not written: {e}\n")
    os.kill(holder["pid"], signal.SIGTERM)
    out.write(f"stop asked (pid {holder['pid']}): a waiting flow ends within {defaults.SPRINT_POLL_S} s, a running "
              "item is finished first\n")
    return EXIT_OK


# --- F1-7: report and facts (read only, no switch) -----------------------------------------------------------------

FACTS_READS = sprintfacts.CALLS_MAX
FACTS_DEFINITIONS = {
    "cycle_s": "항목 시작(흐름 log 의 그 이슈 첫 member-start, 없으면 장부 row.started) → gld/<N> PR 의 가장 이른 merged_at(초)",
    "review_wait_s": sprintfacts.DEFINITIONS["review_wait_s"],
    "human_wait_s": "흐름 log 의 member-end(outcome stopped) → 같은 이슈의 다음 member-start 구간 합(초). 마지막 구간이 "
                    "열려 있으면 지금까지(human_ongoing). data.stop_reason 이 codes.WAITING_STOPS(prerequisite-wait, 1.5.13 D: "
                    "epic-waiting 도)인 정지는 아무에게도 묻지 않으므로 빼고(1.5.8 D — human_queue 의 codes.waits_for_person 과 같은 기준), "
                    "data.stop_status 가 needs_human 이 아닌 정지(needs_leader — 리더를 다시 부름)도 뺌(1.5.10 M, "
                    "codes.ended_waiting_for_person; 그 필드가 없는 1.5.10 전 줄은 stop_reason 만으로)",
    "waits": "flow.json waits — 이 실행이 사유별로 기다린 초(window·quota·base·merge·human·idle)",
}


def _items(flow, segment):
    return [r for r in (flow or {}).get("items") or () if segment is None or r["segment"] == segment]


def report_object(fp, segment=None):
    """`flow report --json` (the flow retro's and watch's input): None when the flow was not run here."""
    flow = load(fp)
    if flow is None:
        return None
    members, causes, total = [], {c: 0 for c in codes.StopCause.values()}, 0.0
    for row in _items(flow, segment):
        paths = pathsmod.EnginePaths(fp.engine_home, fp.repo, row["issue"])
        try:
            state, problem = store.load_state(paths), None
        except UNREADABLE as e:
            state, problem = None, type(e).__name__
        stop = (state or {}).get("stop")
        reason = row["stop_reason"]
        cause = codes.stop_cause(reason) if reason in codes.StopReason.values() else None
        if cause:
            causes[cause] += 1
        total += row["cost_usd"] or 0.0
        members.append(dict(row, state_problem=problem, cost_split=memberrun._cost_split(state),
                            stop=None if not stop else {k: stop.get(k) for k in ("status", "reason", "detail", "step", "at")},
                            stop_cause=cause,
                            leader_calls=[{k: c.get(k) for k in ("situation", "answer", "step", "reason", "failed",
                                                                 "cost_usd")} for c in (state or {}).get("leader_calls") or ()],
                            paths={"records": paths.issue_dir, "log": paths.log, "state": paths.state}))
    segs = []
    try:
        segs = sorted(int(n[:-5]) for n in os.listdir(fp.segments) if n.endswith(".json") and n[:-5].isdigit())
    except FileNotFoundError:
        pass
    rows = tune_rows(fp)
    return {"repo": fp.repo, "tracker": flow["tracker"], "segment": segment, "tune": tune.summary(rows),
            "adjustments": tune.adjustments(rows),
            "flow": {k: v for k, v in flow.items() if k not in ("items", "queue")}, "log": fp.log,
            "segments": segs, "counts": counts(_items(flow, segment)), "cost_usd": round(total, 6),
            "stop_causes": causes, "members": members}


def report(fp, out, segment=None):
    obj = report_object(fp, segment)
    if obj is None:
        out.write("refused: the flow was not run on this machine\n")
        return EXIT_REFUSED
    out.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    return EXIT_OK


def _human_wait(lines, issue, now):
    """(seconds or None, ongoing) of member-end stopped → the issue's next member-start (FACTS_DEFINITIONS). 1.5.8 D: a
    stop of WAITING_STOPS (a prerequisite-wait, 1.5.13 D an epic member's epic-waiting: nobody is asked) opens no human wait — human_queue's rule
    (codes.waits_for_person), so tune's answer wait (answer_wait_h) is a person's wait only. 1.5.10 M: nor a member that
    ended needs_leader (data.stop_status — codes.ended_waiting_for_person; a line without it: stop_reason alone)."""
    total, opened, seen = 0.0, None, False
    for ln in lines:
        if ln.get("issue") != issue:
            continue
        if ln.get("event") == EV.MEMBER_END.value and ln.get("outcome") == O.STOPPED.value \
                and codes.ended_waiting_for_person(ln.get("data")):               # 1.5.10 M: data.stop_status
            seen = True
            opened = opened or ln.get("ts")
        elif ln.get("event") == EV.MEMBER_START.value and opened is not None:
            total += sprintfacts._span(opened, ln.get("ts")) or 0.0
            opened = None
    if not seen:
        return None, False
    if opened is None:
        return round(total, 3), False
    return round(total + (sprintfacts._span(opened, now) or 0.0), 3), True


def facts_object(gh, fp, *, segment=None, now=None, reads=FACTS_READS):
    """`flow facts`: per item (its last row) cycle, review wait (sprint facts' definitions), human wait; the waits by
    reason; GitHub reads capped at `reads` (an item past it has its PR facts null and is named in `skipped`)."""
    flow = load(fp)
    now = now or store.now_ts()
    if flow is None:
        return {"repo": fp.repo, "now": now, "flow": None, "items": [], "definitions": FACTS_DEFINITIONS}
    lines = read_log(fp)
    r = Reads(gh, reads)
    rows, skipped, errors = [], [], []
    for n, row in sorted(latest(_items(flow, segment)).items()):
        start = next((ln.get("ts") for ln in lines if ln.get("issue") == n
                      and ln.get("event") == EV.MEMBER_START.value), None) or row["started"]
        prs = None
        try:
            prs = sprinttracker.member_pr_times(r, n)
        except ReadLimit:
            skipped.append(n)
        except github.GhError as e:
            errors.append(f"#{n}: {e}"[:300])
        merged = min((p["merged_at"] for p in prs or () if p.get("merged_at")), default=None)
        pr, review, review_open = sprintfacts._review(prs or [], now)
        human, human_open = _human_wait(lines, n, now)
        rows.append({"issue": n, "outcome": row["outcome"], "runs": sorted({x["run"] for x in flow["items"]
                                                                             if x["issue"] == n}),
                     "start": start, "pr": None if pr is None else pr["number"], "merged_at": merged,
                     "cycle_s": sprintfacts._span(start, merged) if merged else None,
                     "review_wait_s": review, "review_open": review_open,
                     "human_wait_s": human, "human_ongoing": human_open, "cost_usd": row["cost_usd"]})
    return {"repo": fp.repo, "now": now, "segment": segment, "flow": {k: flow[k] for k in (
                "tracker", "run", "state", "halt", "finish", "segment", "waits", "spent_usd", "limits")},
            "items": rows, "github": {"reads": r.count, "reads_max": reads, "skipped": skipped,
                                      "errors": errors},
            "aftercare": aftercaremod.facts(fp),       # 1.5.6 G7: the ledger's numbers (None without one)
            "board": boardcards.facts(fp),              # 1.5.7 B: the board cards' ledger (None without one)
            "definitions": FACTS_DEFINITIONS}


def facts_text(obj):
    if obj["flow"] is None:
        return f"flow facts {obj['repo']}: the flow was not run on this machine\n"
    f = obj["flow"]
    lines = [f"flow facts {obj['repo']} (tracker #{f['tracker']}, run {f['run']}: {f['state']})",
             "- waits (min): " + " · ".join(f"{k} {int(v // 60)}" for k, v in f["waits"].items()),
             "| # | outcome | PR | cycle | review wait | human wait | cost |", "|---|---|---|---|---|---|---|"]

    def dur(x, open_=False):
        return "—" if x is None else f"{x / 3600:.1f}h" + (" (open)" if open_ else "")
    for i in obj["items"]:
        lines.append(f"| #{i['issue']} | {i['outcome'] or '—'} | {('#%d' % i['pr']) if i['pr'] else '—'} | "
                     f"{dur(i['cycle_s'])} | {dur(i['review_wait_s'], i['review_open'])} | "
                     f"{dur(i['human_wait_s'], i['human_ongoing'])} | "
                     + (f"${i['cost_usd']:.2f}" if i["cost_usd"] is not None else "—") + " |")
    g = obj["github"]
    lines.append(f"- github reads {g['reads']} of {g['reads_max']}" + (f", not read: {', '.join('#%d' % n for n in g['skipped'])}"
                                                                      if g["skipped"] else ""))
    lines += ["- " + x for x in aftercaremod.facts_lines(obj.get("aftercare"))]      # 1.5.6 G7
    if obj.get("board") is not None:                                                  # 1.5.7 B
        lines.append("- " + boardcards.facts_line(obj["board"]))
    return "\n".join(lines) + "\n"


# --- 1.5.0 item 1: flow tune (v150/1-retro-tune-design.md §3, §5) ----------------------------------------------------

def closed_segments(fp, before=None):
    """The segment files in order (`before`: only the ones under that number); one that does not read is left out."""
    out = []
    try:
        names = sorted(int(n[:-5]) for n in os.listdir(fp.segments) if n.endswith(".json") and n[:-5].isdigit())
    except FileNotFoundError:
        return out
    for k in names:
        if before is not None and k >= before:
            break
        try:
            seg = json.loads(fsafe.read_bytes(fp.segment_file(k), root=store._root(fp), max_bytes=store.MAX_RECORD_BYTES))
        except (OSError, ValueError, fsafe.UnsafePath):
            continue
        if isinstance(seg, dict) and seg.get("segment") == k:
            out.append(seg)
    return out


def halts_of(lines):
    """[(ts, FlowHalt)] of the flow log — what tune.judge looks at (an uncaught exception is halted:engine-error)."""
    return [(ln["ts"], ln["halt"]) for ln in lines if ln["event"] == EV.HALT.value and ln.get("halt")]


def tune_shadow(gh, fp):
    """`flow tune --dry-run`: the closed segments replayed through tune.checkpoint with an empty ledger — what
    features.retro-tune would have changed. The caps start at each run's own (the log's flow-start line), with the
    replay's own changes on top; which of them a person gave as a flag is not recorded (nothing is pinned). A segment
    file without `facts` (before 1.5.0) gets them from GitHub as they are now (read only, `facts_from` now; `unread`: the
    items whose pull requests GitHub did not give — their review wait is missing, not zero)."""
    lines, rows, seen, out = read_log(fp), [], [], []
    starts = {ln["run"]: (ln.get("data") or {}).get("limits") for ln in lines if ln["event"] == EV.FLOW_START.value}
    last = (load(fp) or {}).get("limits") or {}
    for seg in closed_segments(fp):
        source = "file" if "facts" in seg else "now"
        if source == "now":
            seg = dict(seg, facts=FlowTracker.segment_facts(gh, fp, seg["segment"]))
        mine = starts.get(max(seg.get("runs") or [0])) or last
        limits = {k["name"]: k["default"] for k in tune.load_tables()["knobs"]
                  if k["name"] != "maintenance_share" or k["name"] in mine}   # rt7: a cap only of a run that had it
        limits.update({k: mine[k] for k in limits if k in mine})
        limits.update({k: v["value"] for k, v in tune.values(rows).items()})
        new = tune.checkpoint(seg, seen, limits, rows, at=seg["closed_at"],
                              halts=[h for h in halts_of(lines) if h[0] <= seg["closed_at"]])
        out.append({"segment": seg["segment"], "closed_at": seg["closed_at"], "limits": limits, "facts_from": source, "unread": seg["facts"].get("unread"),
                    "measures": tune.measures(seg, seen), "lines": new})
        rows += new
        seen.append(seg)
    return {"repo": fp.repo, "dry_run": True, "segments": out}


def tune_shadow_text(obj):
    lines = [f"flow tune {obj['repo']} --dry-run: {len(obj['segments'])} closed segments (nothing written)"]
    for s in obj["segments"]:
        m = s["measures"]
        lines.append(f"- segment {s['segment']} ({' · '.join(f'{k} {v}' for k, v in s['limits'].items())}): "
                     + ("; ".join(tune.line_text(r) for r in s["lines"]) or "no change"))
        lines.append("    " + ", ".join(f"{k} {tune._num(v)}" for k, v in m.items())
                     + (" (people's waits as they are now)" if s["facts_from"] == "now" else "")
                     + (f" — {s['unread']} items' pull requests not read" if s["unread"] else ""))
    return "\n".join(lines) + "\n"


def tune_object(fp, flow, rows):
    """`flow tune --json`: the caps, and what the ledger says of them."""
    return {"repo": fp.repo, "segment": flow["segment"], "limits": flow["limits"], "tune": tune.summary(rows),
            "adjustments": tune.adjustments(rows)}


def tune_text(obj):
    lim, t = obj["limits"], obj["tune"]
    lines = [f"flow tune {obj['repo']}: " + " · ".join(f"{k} {lim[k]}" for k in tune.knob_names() if k in lim)
             + f" (segment {obj['segment']} is open)"]
    lines += [f"- {a['id']}: {a['knob']} {a['from']}→{a['to']} {a['state']} ({a['at']})" for a in obj["adjustments"]]
    if t is None or not obj["adjustments"]:
        lines.append("- no checkpoint changed a cap here")
    if t and t["frozen"]:
        lines.append(f"- frozen: {', '.join(t['frozen'])}")
    return "\n".join(lines) + "\n"


def tune_cli(fp, args, out, make_gh):
    """`engine.py flow tune …`: list (the default) and --dry-run read only; revert / reset / freeze / unfreeze are a
    person's word — lines of the ledger, which the flow reads at its next item boundary. Exit 0, 4 refused, 2 usage."""
    what = args.what
    if (args.id and what != "revert") or (args.dry_run and what != "list") \
            or bool(args.knob) != (what in ("freeze", "unfreeze")):
        out.write("usage: flow tune [list] [--dry-run] | revert [--id ID] | reset | freeze --knob KNOB | unfreeze --knob "
                  "KNOB\n")
        return 2
    try:
        flow, rows = load(fp), tune.read(fp)
        if flow is None:
            raise tune.TuneError("the flow was not run on this machine")
        if args.dry_run:
            obj = tune_shadow(make_gh(), fp)
            out.write(json.dumps(obj, ensure_ascii=False, indent=1) + "\n" if args.json else tune_shadow_text(obj))
            return EXIT_OK
        new, when = [], {"at": store.now_ts(), "segment": flow["segment"]}
        if what == "revert":
            new = tune.human_revert(rows, args.id, **when)
        elif what == "reset":
            new = tune.human_reset(rows, **when)
        elif what in ("freeze", "unfreeze"):
            new = getattr(tune, f"human_{what}")(rows, args.knob, **when)
        tune.append(fp, new)
    except (tune.TuneError, *UNREADABLE) as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    if what == "list":
        obj = tune_object(fp, flow, rows)
        out.write(json.dumps(obj, ensure_ascii=False, indent=1) + "\n" if args.json else tune_text(obj))
        return EXIT_OK
    if args.json:
        out.write(json.dumps({"repo": fp.repo, "lines": new}, ensure_ascii=False, indent=1) + "\n")
        return EXIT_OK
    out.write("".join(f"- {tune.line_text(r)}\n" for r in new) or "nothing to do: every cap is at its default\n")
    if new and what in ("revert", "reset"):
        out.write("the running flow takes it at its next item boundary\n" if running(fp) else
                  "the next `flow run` takes it\n")
    return EXIT_OK
