"""The repository's summary ledger records/<owner>/<repo>/digest.jsonl (1.2.0 EV2·EV3 —
readiness/v110/evolve-monitoring.md §4.1–§4.2).

One line (schemas/digest-line) when an Issue engine finishes or stops, a triage meeting ends, or a rollback is
applied. Lines are built mechanically from what the engine already keeps (state.json, log.jsonl, attempt facts,
meeting.json): codes, numbers and short reason codes only — never a free-text note (the incident bundle has the
secret scrubbing; this ledger does not copy it).

  - append: one line under records/<o>/<r>/digest.lock (flock). A line whose (kind, issue, key) is already in the
    file is not written again (the same stop reported twice is one line).
  - read: every line, oldest first; a broken line is counted, never guessed.
  - prune: lines older than N days (a human-approved list in retro, never by `records prune` / `records stale`).
  - backfill: the issue line of every records/<o>/<r>/<N>/state.json that has none yet (runs before 1.2.0).

Writing the ledger never changes an engine result: the callers catch every exception (driver._record_digest).
"""

import calendar
import json
import os
import stat
import time

from . import budget, codes, fsafe, localprovider, paths as pathsmod, schema, store

FORMAT = 1
KIND_ISSUE, KIND_TRIAGE, KIND_ROLLBACK = "issue", "triage", "rollback"
KINDS = (KIND_ISSUE, KIND_TRIAGE, KIND_ROLLBACK)
OUTCOME_DONE, OUTCOME_STOPPED, OUTCOME_NEEDS_HUMAN, OUTCOME_CLOSED = "done", "stopped", "needs_human", "closed-as-decided"
ROLLED_BACK, REVERTED = "rolled-back", "reverted"
MAX_DIGEST_BYTES = 256 * 1024 * 1024


class DigestError(Exception):
    """The ledger cannot be read or written (unsafe path, a lock that is not a file)."""


def _ts_epoch(ts):
    try:
        return calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError):
        return None


def _root(engine_home):
    if not os.path.lexists(engine_home):
        os.makedirs(engine_home, mode=0o700, exist_ok=True)
    if os.path.islink(engine_home) or not os.path.isdir(engine_home):
        raise fsafe.UnsafePath(engine_home, "the engine home is not a plain directory")
    return engine_home


class _locked:
    """flock on records/<o>/<r>/digest.lock for the read-check-append (two engines of one repository end together)."""

    def __init__(self, engine_home, repo):
        self.home, self.repo, self.fd = engine_home, repo, None

    def __enter__(self):
        import fcntl
        root = _root(self.home)
        lock = pathsmod.digest_lock(self.home, self.repo)
        fsafe.make_dirs(os.path.dirname(lock), root=root)
        fsafe.check_parents(lock, root)
        self.fd = os.open(lock, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        fcntl.flock(self.fd, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        import fcntl
        if self.fd is not None:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)
            self.fd = None
        return False


# --- read ------------------------------------------------------------------------------------------------------------

def read(engine_home, repo):
    """(lines, broken): every valid line of the repository's ledger, oldest first, and the count of lines that are not
    JSON or fail schemas/digest-line. ([], 0) when there is no ledger yet."""
    path = pathsmod.digest_file(engine_home, repo)
    try:
        data = fsafe.read_bytes(path, root=_root(engine_home), max_bytes=MAX_DIGEST_BYTES)
    except FileNotFoundError:
        return [], 0
    lines, broken = [], 0
    for raw in data.decode("utf-8", errors="replace").split("\n"):
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            broken += 1
            continue
        if not schema.is_valid(obj, "digest-line"):
            broken += 1
            continue
        lines.append(obj)
    return lines, broken


def _same(a, b):
    return a.get("kind") == b.get("kind") and a.get("issue") == b.get("issue") and a.get("key") == b.get("key")


# --- write -----------------------------------------------------------------------------------------------------------

def append(engine_home, repo, line):
    """Append `line` (validated against schemas/digest-line) unless a line with the same (kind, issue, key) is there.
    Returns True when written, False when it was already recorded."""
    obj = json.loads(json.dumps(line, allow_nan=False))
    schema.validate(obj, "digest-line")
    if obj["repo"] != pathsmod.EnginePaths(engine_home, repo, 1).repo:
        raise ValueError(f"a digest line of {obj['repo']} in the ledger of {repo}")
    text = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    with _locked(engine_home, repo):
        lines, _ = read(engine_home, repo)
        if any(_same(obj, l) for l in lines):
            return False
        fsafe.append_line(pathsmod.digest_file(engine_home, repo), text, root=_root(engine_home))
    return True


def prune(engine_home, repo, older_than_days, apply=False, now=None):
    """Lines whose `at` is older than `older_than_days` days. Returns {"kept", "removed", "broken", "applied"}; the file
    is rewritten (atomically) only with `apply`. A broken line is kept (never guessed)."""
    if not isinstance(older_than_days, int) or isinstance(older_than_days, bool) or older_than_days < 1:
        raise ValueError(f"bad --older-than days: {older_than_days!r}")
    cutoff = (time.time() if now is None else now) - older_than_days * 86400
    path = pathsmod.digest_file(engine_home, repo)
    with _locked(engine_home, repo):
        try:
            data = fsafe.read_bytes(path, root=_root(engine_home), max_bytes=MAX_DIGEST_BYTES)
        except FileNotFoundError:
            return {"kept": 0, "removed": 0, "broken": 0, "applied": bool(apply)}
        keep, removed, broken = [], 0, 0
        for raw in data.decode("utf-8", errors="replace").split("\n"):
            if not raw.strip():
                continue
            try:
                at = _ts_epoch(json.loads(raw).get("at"))
            except (ValueError, AttributeError):
                at = None
            if at is None:
                broken += 1
                keep.append(raw)
            elif at < cutoff:
                removed += 1
            else:
                keep.append(raw)
        if apply and removed:
            fsafe.write_text(path, "".join(r + "\n" for r in keep), root=_root(engine_home))
    return {"kept": len(keep), "removed": removed, "broken": broken, "applied": bool(apply)}


# --- the issue line --------------------------------------------------------------------------------------------------

def outcome_of(state):
    """done | stopped (waiting for the leader; 1.5.7 P5: or for a prerequisite — codes.waits_for_person) | needs_human |
    closed-as-decided | None (still running / never ran)."""
    if state.get("closed"):
        return OUTCOME_CLOSED
    stop = state.get("stop")
    if stop:
        return OUTCOME_NEEDS_HUMAN if codes.waits_for_person(stop) else OUTCOME_STOPPED
    done = (codes.StepStatus.DONE.value, codes.StepStatus.SKIPPED.value)
    if state.get("steps") and all(s.get("status") in done for s in state["steps"]):
        return OUTCOME_DONE
    return None


def _key(state, outcome):
    if outcome == OUTCOME_CLOSED:
        at = (state.get("closed") or {}).get("at")
    elif outcome in (OUTCOME_STOPPED, OUTCOME_NEEDS_HUMAN):
        at = (state.get("stop") or {}).get("at")
    else:
        at = state.get("last_head")
    return f"{outcome}@{at}"


def _log_lines(paths):
    try:
        return list(store.read_log(paths))
    except (store.CorruptFile, store.FormatMismatch, ValueError, OSError):
        return []


def _num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0 else 0.0


def _roles(paths, state, log):
    """[{role, attempts, model_raises}] — the role of a step is the one its latest brief.json names."""
    by_step = {}
    for s in state.get("steps") or ():
        n = s.get("latest_attempt")
        if not n:
            continue
        brief = store.read_brief_or_none(paths, s["id"], n)
        if brief and brief.get("kind") == codes.StepKind.ROLE.value and brief.get("role"):
            by_step[s["id"]] = (brief["role"], n)
    raised = {}
    for l in log:
        if l.get("event") == codes.LogEvent.MODEL_RAISED.value and l.get("step"):
            raised[l["step"]] = raised.get(l["step"], 0) + 1
    out = {}
    for step, (role, n) in by_step.items():
        r = out.setdefault(role, {"role": role, "attempts": 0, "model_raises": 0})
        r["attempts"] += n
        r["model_raises"] += raised.get(step, 0)
    return [out[k] for k in sorted(out)]


LEGACY_ALLOWANCE = "allow-test-change"
"""Before 1.5.8 (D) an issue line's human_answers also held every test-change-allowed log line — of any seat — as an
entry of this answer. It was never a person's answer of its own: a person's allowance rides on their answer line (one
resume, one answer), a leader's is no person's. human_answers_of leaves such entries out of a line already written."""


def _human_answers(log):
    """A person's answers: the log's answer lines with who human (a dismissal is one). 1.5.8 (D): a test-change-allowed
    line is none — it rides on an answer line of the same seat (lifecycle.apply_answer), so a person's allowance is
    counted by that answer and a leader's never."""
    out = []
    for l in log:
        data = l.get("data") or {}
        if codes.is_human_answer(l):
            answer = "dismiss" if data.get("dismiss") else data.get("answer")
            out.append({"answer": answer if isinstance(answer, str) else None, "step": data.get("target") or l.get("step"),
                        "stop_reason": l.get("code"), "at": l.get("ts")})
    return out


def human_answers_of(line):
    """1.5.8 (D): the person's answers of a ledger issue line — its human_answers without LEGACY_ALLOWANCE entries (a
    line written before 1.5.8). Every reader of the ledger's human answers counts through this."""
    return [a for a in line.get("human_answers") or ()
            if not (isinstance(a, dict) and a.get("answer") == LEGACY_ALLOWANCE)]


def _human_runs(log):
    """1.3.0 E2: {"human_runs": n} — the person's evidence runs the engine judged (log warning lines of data.kind
    human-evidence-run), counted apart from human_answers (a run request is no question); {} when there was none, so
    the line of an Issue without one is the line of before."""
    n = sum(1 for l in log if l.get("event") == codes.LogEvent.WARNING.value
            and (l.get("data") or {}).get("kind") == "human-evidence-run")
    return {"human_runs": n} if n else {}


def _cost(paths, state):
    totals = state.get("totals") or {}
    try:
        total, _ = budget.issue_cost(paths, state)
    except Exception:  # noqa: BLE001 — a cost that cannot be re-read: the stored total (a lower bound)
        total = _num(totals.get("cost_usd"))
    if isinstance(totals.get("cost_leader_usd"), (int, float)):          # EV1 split, when this engine has it
        leader = _num(totals.get("cost_leader_usd"))
    else:
        leader = sum(_num(c.get("cost_usd")) for c in state.get("leader_calls") or ())
    leader = round(min(leader, total), 6)
    return {"total": round(total, 6), "role": round(max(total - leader, 0.0), 6), "leader": leader}


def _stop(state):
    stop = state.get("stop")
    if not stop:
        return None
    failed = stop.get("leader_failed")
    return {"status": stop.get("status"), "reason": stop.get("reason"), "step": stop.get("step"),
            "detail": stop.get("detail"), "escalate_reason": (stop.get("recommendation") or {}).get("reason"),
            "leader_failed": (failed or {}).get("code") if failed else None}


def _template(state, worktree_procedure=None):
    """(template, version, new_template_candidate) from state.procedure (EV2), else the worktree's procedure.yaml
    when it can still be read (backfill), else Nones. The start-only procedure has no template yet."""
    p = state.get("procedure") or {}
    if "template" in p:
        return p.get("template"), p.get("template_version"), p.get("new_template_candidate")
    if worktree_procedure:
        origin = worktree_procedure.get("origin") or {}
        name = origin.get("template")
        if name and name != "start":
            return name, origin.get("version"), worktree_procedure.get("new_template_candidate")
    return None, None, None


def issue_line(paths, state, *, incident=None, now=None, worktree_procedure=None, at=None, knowledge=None):
    """The issue line of a finished or stopped run (None when the run neither finished nor stopped). `at` = the line's
    time (backfill: the state's last write), default now. 1.3.0 K1: `knowledge` — knowingest.issue_uses' summary with
    features.knowledge in effect; None (off) = no `knowledge` key, the line of before."""
    outcome = outcome_of(state)
    if outcome is None:
        return None
    log = _log_lines(paths)
    template, version, candidate = _template(state, worktree_procedure)
    fu = state.get("followups") or []
    at = at if _ts_epoch(at) is not None else store.now_ts(now)
    started = _ts_epoch(state.get("created_at"))
    ended = _ts_epoch(at)
    sprint = state.get("sprint")
    return {
        "format": FORMAT, "kind": KIND_ISSUE, "key": _key(state, outcome), "repo": paths.repo, "issue": paths.issue,
        "at": at, "plugin_version": state.get("plugin_version"), "mode": state.get("mode"),
        "sprint": sprint if isinstance(sprint, int) and not isinstance(sprint, bool) else None,
        "epic": None, "outcome": outcome, "stop": _stop(state),
        "template": template, "template_version": version,
        "new_template_candidate": candidate if isinstance(candidate, bool) else None,
        "steps": [{"id": s["id"], "status": s["status"], "attempts": s.get("latest_attempt") or 0,
                   "returns": s.get("returns", 0), "on_fail_count": s.get("on_fail_count", 0)}
                  for s in state.get("steps") or ()],
        "roles": _roles(paths, state, log),
        "leader": [{"situation": c.get("situation"), "step": c.get("step"), "answer": c.get("answer"),
                    "reason": codes.leader_reason(c.get("reason")), "failed": bool(c.get("failed"))}
                   for c in state.get("leader_calls") or ()],
        "human_answers": _human_answers(log),
        "included_fixes": len(state.get("included_fixes") or ()),
        "followups": {"created": sum(1 for f in fu if f.get("disposition") == "followup"),
                      "commented": sum(1 for f in fu if f.get("disposition") == "duplicate")},
        "tests_changed_allowed": len(state.get("allowed_test_changes") or ()),
        "irreversible": len((state.get("irreversible") or {}).get("detected") or ()),
        "pr": (state.get("github") or {}).get("pr_number"),
        "cost": _cost(paths, state),
        "duration_s": max(int(ended - started), 0) if started is not None and ended is not None else None,
        "incident": incident,
        **({"knowledge": knowledge} if knowledge is not None else {}),
        **_human_runs(log),
        **_overrides(state),
        **_local(state),
    }


def _local(state):
    """1.5.11 R2: {"local": localprovider.seat_summary} — the local seat's answers, fallbacks (with their codes and the
    Claude cost that took over) and skips of this Issue (features.local-test-cases); {} when no step was tried, so the
    line of an Issue without it is the line of before."""
    got = localprovider.seat_summary(state.get("steps"))
    return {"local": got} if got is not None else {}


def _overrides(state):
    """1.4.0 P9: {"ov": the first 12 of the contract overrides' manifest blob} of an Issue that ran with
    features.repo-contracts on and an overrides file; {} otherwise (no key: the line of before)."""
    blob = (state.get("overrides") or {}).get("manifest_blob")
    return {"ov": blob[:12]} if isinstance(blob, str) and blob else {}


def record_issue(paths, state, *, incident=None, now=None, knowledge=None):
    """Build and append the issue line. Returns True (written), False (already there, or nothing to record)."""
    line = issue_line(paths, state, incident=incident, now=now, knowledge=knowledge)
    if line is None:
        return False
    return append(paths.engine_home, paths.repo, line)


# --- the triage and rollback lines -----------------------------------------------------------------------------------

def triage_line(rec, now=None):
    """The line of one triage meeting from its meeting.json record (held or failed)."""
    decisions = {}
    for d in rec.get("decisions") or ():
        t = d.get("decision") if isinstance(d, dict) else None
        if isinstance(t, str):
            decisions[t] = decisions.get(t, 0) + 1
    failure = rec.get("failure") or {}
    return {"format": FORMAT, "kind": KIND_TRIAGE, "key": f"meeting@{rec['meeting']}", "repo": rec["repo"],
            "issue": None, "at": store.now_ts(now), "meeting": rec["meeting"], "trigger": rec.get("trigger"),
            "dry_run": bool(rec.get("dry_run")), "held": bool(rec.get("held")), "failure": failure.get("code"),
            "candidates": len(rec.get("candidates") or ()), "decisions": decisions,
            "applied": len(rec.get("applied") or ()), "cost_usd": round(_num(rec.get("cost_usd")), 6)}


def rollback_line(repo, issue, action, *, archived=None, pr=None, revert_pr=None, now=None):
    """rolled-back (the engine undid an unmerged run; `archived` = the records folder's new name) or reverted (a merged
    engine PR was reverted by revert PR `revert_pr`)."""
    if action not in (ROLLED_BACK, REVERTED):
        raise ValueError(f"bad rollback action {action!r}")
    key = f"{action}@{archived or revert_pr}"
    return {"format": FORMAT, "kind": KIND_ROLLBACK, "key": key, "repo": repo, "issue": issue, "at": store.now_ts(now),
            "action": action, "archived": archived, "pr": pr, "revert_pr": revert_pr}


# --- backfill and the summary (EV3) ----------------------------------------------------------------------------------

WORKTREE_PROCEDURE_MAX = 1024 * 1024


def _issue_numbers(engine_home, repo):
    d = pathsmod.repo_records(engine_home, repo)
    try:
        names = os.listdir(d)
    except FileNotFoundError:
        return []
    out = []
    for n in names:
        full = os.path.join(d, n)
        if n.isdigit() and n == str(int(n)) and int(n) >= 1 and os.path.isdir(full) and not os.path.islink(full):
            out.append(int(n))
    return sorted(out)


def _worktree_procedure(state):
    """The committed procedure.yaml (JSON text) in the Issue worktree when it is still there, else None."""
    wt = (state.get("git") or {}).get("work_tree")
    rel = (state.get("procedure") or {}).get("path")
    if not (isinstance(wt, str) and os.path.isabs(wt) and isinstance(rel, str)) or rel.startswith("/") or ".." in rel:
        return None
    try:
        fd = os.open(os.path.join(wt, rel), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = os.read(fd, WORKTREE_PROCEDURE_MAX + 1)
    finally:
        os.close(fd)
    if len(data) > WORKTREE_PROCEDURE_MAX:
        return None
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return obj if isinstance(obj, dict) else None


def backfill(engine_home, repo):
    """EV3: the issue line of every records/<o>/<r>/<N>/state.json the ledger has no issue line of yet (runs before
    1.2.0, or a line a failure did not write). The line's time is the state's last write; the template comes from the
    worktree's procedure.yaml when it is still there. Returns {"added", "present", "skipped": [{issue, why}]}."""
    have = {l["issue"] for l in read(engine_home, repo)[0] if l["kind"] == KIND_ISSUE}
    out = {"added": [], "present": [], "skipped": []}
    for n in _issue_numbers(engine_home, repo):
        if n in have:
            out["present"].append(n)
            continue
        paths = pathsmod.EnginePaths(engine_home, repo, n)
        try:
            state = store.load_state(paths)
        except (store.CorruptFile, store.FormatMismatch, ValueError, OSError) as e:
            out["skipped"].append({"issue": n, "why": f"state.json unreadable: {type(e).__name__}"})
            continue
        if state is None:
            out["skipped"].append({"issue": n, "why": "no state.json"})
            continue
        line = issue_line(paths, state, worktree_procedure=_worktree_procedure(state), at=state.get("updated_at"))
        if line is None:
            out["skipped"].append({"issue": n, "why": "neither finished nor stopped (running, or cut off)"})
            continue
        (out["added"] if append(engine_home, repo, line) else out["present"]).append(n)
    return out


def select(lines, *, since=None, issues=None, kind=None):
    """The lines from `since` (YYYY-MM-DD, inclusive), of these Issue numbers, of this kind."""
    cut = _ts_epoch(f"{since}T00:00:00Z") if since else None
    if since and cut is None:
        raise ValueError(f"bad --since date {since!r} (YYYY-MM-DD)")
    out = []
    for l in lines:
        if cut is not None and (_ts_epoch(l.get("at")) or 0) < cut:
            continue
        if issues and l.get("issue") not in issues:
            continue
        if kind and l.get("kind") != kind:
            continue
        out.append(l)
    return out


def summary(lines):
    """{issues: {count, lines, by_outcome, stop_reasons: [[reason, n]] top 5, cost: {total, role, leader}, automated,
    human_runs}, triage: {meetings, held, cost_usd}, rollback: {rolled_back, reverted}}. The outcome, the cost and the
    human runs are the latest line's per Issue (a run's cost and its count of human runs only grow — _human_runs
    counts the whole log); every stop line counts for the stop reasons. automated = done with a pull request and no
    human answer (the N10 rate's numerator; 1.5.8 D: human_answers_of — a leader's test-change allowance in a line of
    before is no human answer). human_runs (1.5.0): the person's evidence runs, apart from the human answers; a line
    without the key has none. 1.5.11 R2: `local` (only when a line has it) — the local seat's counts summed over the
    latest line of each Issue that has them, `issues` their number."""
    latest, reasons = {}, {}
    for l in lines:
        if l["kind"] != KIND_ISSUE:
            continue
        latest[l["issue"]] = l
        reason = (l.get("stop") or {}).get("reason")
        if reason:
            reasons[reason] = reasons.get(reason, 0) + 1
    by, automated, human_runs = {}, 0, 0
    cost = {"total": 0.0, "role": 0.0, "leader": 0.0}
    local = localprovider.seat_summary([{"id": str(l["issue"]), "local": l["local"]} for l in latest.values()
                                        if isinstance(l.get("local"), dict)])        # 1.5.11 R2: the latest line's
    for l in latest.values():
        by[l["outcome"]] = by.get(l["outcome"], 0) + 1
        for k in cost:
            cost[k] += _num(l["cost"].get(k))
        if l["outcome"] == OUTCOME_DONE and l.get("pr") and not human_answers_of(l):
            automated += 1
        n = l.get("human_runs")
        human_runs += n if isinstance(n, int) and not isinstance(n, bool) else 0
    tri = [l for l in lines if l["kind"] == KIND_TRIAGE]
    rb = [l for l in lines if l["kind"] == KIND_ROLLBACK]
    top = sorted(([r, n] for r, n in reasons.items()), key=lambda x: (-x[1], x[0]))[:5]
    return {"issues": {"count": len(latest), "lines": sum(1 for l in lines if l["kind"] == KIND_ISSUE),
                       "by_outcome": by, "stop_reasons": top, "cost": {k: round(v, 2) for k, v in cost.items()},
                       "automated": automated, "human_runs": human_runs,
                       **({"local": dict(local, issues=len(local.pop("steps")))} if local else {})},
            "triage": {"meetings": len(tri), "held": sum(1 for l in tri if l["held"]),
                       "cost_usd": round(sum(_num(l["cost_usd"]) for l in tri), 2)},
            "rollback": {"rolled_back": sum(1 for l in rb if l["action"] == ROLLED_BACK),
                         "reverted": sum(1 for l in rb if l["action"] == REVERTED)}}
