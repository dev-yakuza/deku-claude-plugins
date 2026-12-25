"""The flow's queue — pure functions (1.4.0 F1-3, v140/f1-flow-mode-design.md §1).

What is Ready, what is skipped and why, in which order. Nothing here reads GitHub, files or the clock: the flow
supervisor and `engine.py flow queue` (flow.py) bring the facts, this module decides — the same facts give the same
queue (§7.3 결정성). No LLM picks anything (sprint plan's exclusion rules, plan.md :145 / :147, as code).

The way in (§1.1, FL-1): an open Issue labelled `guild:ready`; with features.triage on, `guild:next-sprint` too; and
this flow's own items that have engine state and did not end (a crash, a quota stop). `guild:backlog` and an Issue
without a label never come in (Backlog → Ready is G1's, never this module's).

Facts (one dict, every key optional but `issues`):
  issues          [{number, state, labels: [names], body}] — the candidates (the way in already applied by the reader)
  triage_on       features.triage of the default branch (next-sprint counts as Ready; its priority orders)
  epics_on        features.epics (an epic is one item; off → unsupported-epic)
  sprint_members  numbers of the open sprint trackers' member tables
  closing         {N: [pull requests]} — an open pull request closes N (any branch)
  branches        numbers whose gld/<N> is on the remote
  local           {N: {record, mode, stop: {status, reason, detail, reset_at} | None, finished, running,
                       epic_waiting_until[, prerequisites]}} — this machine's engine state of N (absent: none);
                  1.5.7 P5: `prerequisites` = what a prerequisite-wait stop waits for (codes.WAITING_STOPS)
  busy            numbers whose engine runs now in this repository (an Issue lock is live)
  priorities      {N: "P1" | "P2" | "P3"} — the last applied triage decision of N (local meeting records)
  own             numbers this flow started that have not ended (its ledger) — continued first
  answered        numbers with an answer in the flow's inbox (§4.2)
  deps            {N: [D]} — the `Depends on:` / `선행:` numbers of N (epicgraph.depends_of)
  dep_merged      numbers (of the deps) closed as completed — every other dependency is not merged yet
  prereq_settled  1.5.7 P5: numbers (of the local `prerequisites`) GitHub says are no longer open (merged, closed, gone)
                  — a prerequisite-wait item with one still open is skipped `prerequisite-wait`, else it goes on
                  (continue: the engine reads them again and starts analyze, or asks a person)
  prereq_dropped  1.5.7 P5: those of them closed without being merged or gone — the item goes on at once, also while
                  another is open (the engine hands the plan gate to a person)
  now             epoch seconds (a quota reset / an epic's retry time against it)
  maintenance     1.5.0 item 2 (features.maintenance): {on, kinds: {N: MaintKind} (the collector's issues.json),
                  recent: [N] (the last new starts, oldest first), share_max (optional)} — absent / off: no rank, no
                  share; a new start of a maintenance Issue the collector made is skipped `maintenance-off` (M2b-D1)

Result: {"queue": [{"issue", "rank", "action"}], "skipped": [{"issue", "reason", "until"}]} — the queue in order
(FlowRank, then the number ascending), the skips by number. `action`: dev (a new start) · continue (engine state, no
answer) · answer (the inbox answer, `resume --answer`). passing(): the skips that pass on their own — the flow waits
for them, it does not end on them (codes.FLOW_SKIP_PASSES, 1.4.3; 1.5.7 D: `dep-pr-open`, a dependency whose open pull
request closes it, is one of them — `dep-unmerged` stays for one nobody has a pull request for).
"""

from . import codes, defaults, epicgraph, maintenance

K, R, A = codes.FlowSkip, codes.FlowRank, codes.FlowAction
RANK_ORDER = R.values()

_P = defaults.LABEL_PREFIX
READY_LABEL = _P + defaults.READY_LABEL_NAME
NEXT_SPRINT_LABEL = _P + defaults.NEXT_SPRINT_LABEL_NAME
NEEDS_HUMAN_LABEL = _P + defaults.NEEDS_HUMAN_LABEL_NAME
EPIC_LABEL = _P + defaults.EPIC_LABEL_NAME
CHILD_LABEL = _P + defaults.CHILD_LABEL_NAME
DONE_LABEL = _P + defaults.DONE_LABEL_NAME
FLOW_LABEL = _P + defaults.FLOW_LABEL_NAME
SPRINT_LABEL = _P + "sprint"
PROPOSAL_LABEL = _P + defaults.PROPOSAL_LABEL_NAME   # G1 (g1 §1 ②): a goal proposal is never Ready — github.PROPOSAL_LABEL
                                                    # and the driver's GP6 refusal (1.4.0 merge 2: one name)
EXCLUDED_LABELS = ("type:docs", "type:chore", SPRINT_LABEL, FLOW_LABEL, PROPOSAL_LABEL)
"""§1.2 excluded-kind: no procedure template (docs, chore), the trackers, a goal proposal. A lone child is the other
excluded kind (CHILD_LABEL)."""


def entry_labels(triage_on):
    """The labels whose open Issues come in (§1.1): guild:ready, and guild:next-sprint with features.triage."""
    return [READY_LABEL] + ([NEXT_SPRINT_LABEL] if triage_on else [])


def _labels(issue):
    return {str(n).strip().lower() for n in issue.get("labels") or ()}


def _stop(local):
    return (local or {}).get("stop") or None


def _quota_until(stop, now):
    """The reset time of a quota stop that has not passed yet, else None."""
    if stop and _quota_stop(stop):
        reset = stop.get("reset_at")
        if isinstance(reset, (int, float)) and not isinstance(reset, bool) and now is not None and now < reset:
            return reset
    return None


def skip_reason(issue, facts):
    """(FlowSkip value, until or None) of one candidate, or (None, None) when it may start (§1.2). The checks go from
    what never changes by waiting (a kind) to what passes (a lock, a time)."""
    n, labels = issue["number"], _labels(issue)
    local = (facts.get("local") or {}).get(n)
    stop = _stop(local)
    answered = n in set(facts.get("answered") or ())
    now = facts.get("now")
    if any(lb in labels for lb in EXCLUDED_LABELS) or (CHILD_LABEL in labels and EPIC_LABEL not in labels):
        return K.EXCLUDED_KIND.value, None
    if EPIC_LABEL in labels and not facts.get("epics_on"):
        return K.UNSUPPORTED_EPIC.value, None
    if n in set(facts.get("sprint_members") or ()):
        return K.IN_SPRINT.value, None
    has_record = bool((local or {}).get("record"))
    if DONE_LABEL in labels or (local or {}).get("finished") or (facts.get("closing") or {}).get(n) or (
            not has_record and n in set(facts.get("branches") or ())):
        return K.TAKEN.value, None
    if (local or {}).get("mode") == codes.RunMode.ATTENDED.value:
        return K.ATTENDED_RUN.value, None
    until = _quota_until(stop, now)
    if until is not None:
        return K.RETRY_AFTER.value, until
    epic_until = (local or {}).get("epic_waiting_until")
    if EPIC_LABEL in labels and isinstance(epic_until, (int, float)) and now is not None and now < epic_until:
        return K.RETRY_AFTER.value, epic_until
    parked = bool(stop) and stop.get("reason") in codes.WAITING_STOPS and not answered
    mine = (local or {}).get("prerequisites") or ()
    if (parked and [d for d in mine if d not in set(facts.get("prereq_settled") or ())]
            and not [d for d in mine if d in set(facts.get("prereq_dropped") or ())]):
        return K.PREREQUISITE_WAIT.value, None  # 1.5.7 P5: once none is open (or one is dropped), it goes on — the
        #                                         engine looks itself
    waiting = codes.waits_for_person(stop) and not _quota_stop(stop)
    if not answered and (waiting or NEEDS_HUMAN_LABEL in labels):
        return K.NEEDS_HUMAN.value, None
    deps = (facts.get("deps") or {}).get(n) or ()
    merged = set(facts.get("dep_merged") or ())
    unmerged = [d for d in deps if d not in merged]
    if unmerged:                                # 1.5.7 D (H6): 'not now' only while each has an open closing PR
        closing = facts.get("closing") or {}
        return (K.DEP_PR_OPEN if all(closing.get(d) for d in unmerged) else K.DEP_UNMERGED).value, None
    if facts.get("busy"):                       # FL-9: another engine of this repository runs — any Issue
        return K.ENGINE_BUSY.value, None
    return None, None


def _quota_stop(stop):
    """A quota stop (infra-stop / quota) — the supervisor reruns it after its reset (memberrun.continue_argv)."""
    return stop.get("reason") == codes.SPRINT_RERUN_REASON and stop.get("detail") == codes.SPRINT_RERUN_DETAIL


def rank(issue, facts):
    """(FlowRank value, action) of a candidate that may start (§1.3)."""
    n, labels = issue["number"], _labels(issue)
    local = (facts.get("local") or {}).get(n)
    if n in set(facts.get("answered") or ()):
        return R.ANSWERED.value, A.ANSWER.value
    if n in set(facts.get("own") or ()) and (local or {}).get("record"):
        return R.CONTINUE.value, A.CONTINUE.value
    action = A.CONTINUE.value if (local or {}).get("record") else A.DEV.value
    p = (facts.get("priorities") or {}).get(n)
    if facts.get("triage_on") and NEXT_SPRINT_LABEL in labels and p in ("P1", "P2", "P3"):
        return {"P1": R.TRIAGE_P1, "P2": R.TRIAGE_P2, "P3": R.TRIAGE_P3}[p].value, action
    return R.READY.value, action


def build(facts):
    """{"queue", "skipped"} of the facts (see the module text). A closed candidate is left out; a number given twice
    counts once (the first row)."""
    seen, queue, skipped = set(), [], []
    for issue in facts.get("issues") or ():
        n = issue.get("number")
        if not isinstance(n, int) or isinstance(n, bool) or n in seen:
            continue
        seen.add(n)
        if str(issue.get("state") or "OPEN").upper() != "OPEN":
            continue
        reason, until = skip_reason(issue, facts)
        if reason is not None:
            skipped.append({"issue": n, "reason": reason, "until": until})
            continue
        r, action = rank(issue, facts)
        queue.append({"issue": n, "rank": r, "action": action})
    queue.sort(key=lambda q: (RANK_ORDER.index(q["rank"]), q["issue"]))
    skipped.sort(key=lambda s: s["issue"])
    return maintain({"queue": queue, "skipped": skipped}, facts)


def maintain(result, facts):
    """1.5.0 item 2 (v150/2-maintenance-slot-design.md §2, MT-4) — with facts["maintenance"] on: a security
    maintenance Issue gets the SECURITY rank (after continue / answered, before every other start — outside the
    share); a dependency one (maintenance.SHARE_KINDS) that would be a new start while the last
    FLOW_MAINT_SHARE_LAST new starts hold the share's max of them already (share()) is skipped `share-full` (the next
    boundary looks again). Nothing is reserved: with no maintenance Issue the queue is as before. Off: off_hold()."""
    sh = share(facts)
    if sh is None:
        return off_hold(result, facts)
    kinds, full = _kinds(facts), sh["used"] >= sh["max"]
    queue, skipped = [], list(result["skipped"])
    for q in result["queue"]:
        k = kinds.get(q["issue"])
        if q["rank"] in (R.CONTINUE.value, R.ANSWERED.value) or k is None:
            queue.append(q)
        elif k == codes.MaintKind.SECURITY.value:
            queue.append(dict(q, rank=R.SECURITY.value))
        elif full and q["action"] == A.DEV.value and k in maintenance.SHARE_KINDS:
            skipped.append({"issue": q["issue"], "reason": K.SHARE_FULL.value, "until": None})
        else:
            queue.append(q)
    queue.sort(key=lambda q: (RANK_ORDER.index(q["rank"]), q["issue"]))
    skipped.sort(key=lambda s: s["issue"])
    return {"queue": queue, "skipped": skipped}


def off_hold(result, facts):
    """1.5.0 M2b-D1 — features.maintenance off: a maintenance Issue the collector made (maintenance.engine_kind: its
    label and marker — made by a person's `maintenance file --once`) that would be a new start is skipped
    `maintenance-off`; the switch decides what the flow starts, a person's `/gld dev` runs it. One that goes on (engine
    state here, an answer) and every other Issue — a person's guild:maintenance one without the marker too — are as
    before: with no such Issue the queue is `result` itself."""
    made = {x["number"] for x in facts.get("issues") or ()
            if isinstance(x, dict) and isinstance(x.get("number"), int) and maintenance.engine_kind(x) is not None}
    hold = [q for q in result["queue"] if q["issue"] in made and q["action"] == A.DEV.value
            and q["rank"] not in (R.CONTINUE.value, R.ANSWERED.value)]
    if not hold:
        return result
    held = {q["issue"] for q in hold}
    skipped = list(result["skipped"]) + [{"issue": n, "reason": K.MAINTENANCE_OFF.value, "until": None} for n in held]
    skipped.sort(key=lambda s: s["issue"])
    return {"queue": [q for q in result["queue"] if q["issue"] not in held], "skipped": skipped}


def _kinds(facts):
    """{N: MaintKind value} — the collector's issues.json, then the candidates' own marker / label."""
    m = facts.get("maintenance") or {}
    kinds = {n: k for n, k in (m.get("kinds") or {}).items() if isinstance(n, int)}
    for x in facts.get("issues") or ():
        k = maintenance.issue_kind(x) if isinstance(x, dict) else None
        if k is not None and isinstance(x.get("number"), int):
            kinds[x["number"]] = k
    return kinds


def share(facts):
    """1.5.0 item 2 / item 1 rt7: the dependency share maintain() holds the queue to — {used (the share kinds among
    the last FLOW_MAINT_SHARE_LAST new starts), max (facts["maintenance"]["share_max"], the cap flow.json's
    limits.maintenance_share carries; else FLOW_MAINT_SHARE_MAX), starts (how many new starts were counted)}, or None
    with features.maintenance off. Full when used >= max."""
    m = facts.get("maintenance") or {}
    if not m.get("on"):
        return None
    kinds = _kinds(facts)
    recent = [n for n in m.get("recent") or ()][-defaults.FLOW_MAINT_SHARE_LAST:]
    cap = m.get("share_max")
    cap = cap if isinstance(cap, int) and not isinstance(cap, bool) and cap >= 0 else defaults.FLOW_MAINT_SHARE_MAX
    return {"used": sum(1 for n in recent if kinds.get(n) in maintenance.SHARE_KINDS), "max": cap,
            "starts": len(recent)}


def depends(issue):
    """The `Depends on:` / `선행:` numbers of a candidate's body (epicgraph.depends_of, the Issue itself dropped)."""
    return epicgraph.depends_of(issue.get("body") or "", issue=issue.get("number"))


def passing(result):
    """The skips of a build() that pass on their own (codes.FLOW_SKIP_PASSES: engine-busy, retry-after, dep-pr-open) — an empty queue
    with one of these is 'not now', never drained (1.4.3)."""
    return [s for s in result["skipped"] if codes.FLOW_SKIP_PASSES.get(s["reason"])]


def counts(result):
    """{"queue": n, "skipped": {reason: n}} — the one-line view of a build()."""
    by = {}
    for s in result["skipped"]:
        by[s["reason"]] = by.get(s["reason"], 0) + 1
    return {"queue": len(result["queue"]), "skipped": dict(sorted(by.items()))}
