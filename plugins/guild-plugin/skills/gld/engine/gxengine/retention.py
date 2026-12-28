"""Engine records cleanup (readiness R1 — design/guild/24-redesign/readiness/incidents.md §7).

  - `prune_members` (retro): a sprint member whose pull requests are all merged or closed (at least one, none
    open) loses records/<owner>/<repo>/<N>/ and its tmp folders — tmp/r-<repo hash>/<N>/ and, when a 1.5.3 or
    older engine left one, tmp/<owner>/<repo>/<N>/ (paths.EnginePaths.tmp_roots, 1.5.4 A). A records folder an
    incident names is kept (its tmp goes). An Issue an engine runs on, or whose pull requests could not be read, is
    not touched. 1.5.9 W: with features.worktree-cleanup in effect on the default line of the member's checkout, its
    Issue worktree `.gld-<repo>-<N>` is removed first (worktrees.remove — its safeguards; the branch stays); the row's
    `worktree` says what happened (a worktree kept does not keep the records).
  - `stale` / `remove_stale` (`/gld status`): Issue records whose last activity (state.json, log.jsonl, engine.rc)
    is older than `days` are listed; only the ones a human picked are removed, each checked again right before.
Sprint records (sprints/, base-green/), the summary ledger digest.jsonl (1.2.0 EV2), the knowledge store knowledge/
(1.3.0 K1), canary/ and init/ are never removed here. Nothing is removed without
`apply`.

1.3.0 K1 (design §3.1): an Issue's records are collected into the knowledge store right before they are removed
(knowingest.ingest_issue; already collected — nothing to do). When that fails the records are kept, the row says
`knowledge-ingest-failed`.
"""

import os
import re
import stat
import time

from . import (fsafe, gitops, incidents, knowingest, knowledge as knowledgemod, lifecycle, paths as pathsmod, store,
               worktrees as worktreesmod)

STALE_DAYS = 90
ACTIVITY_FILES = ("state.json", "log.jsonl", "engine.rc")
_PICK = re.compile(r"\A([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#([1-9][0-9]*)\Z")

PR_MERGED, PR_CLOSED = "MERGED", "CLOSED"      # GitHub's words (sprinttracker.PR_STATES)


class Refused(Exception):
    """The command cannot run (no sprint record here)."""


def _size(path):
    total = 0
    for d, dirs, names in os.walk(path):
        dirs[:] = [x for x in dirs if not os.path.islink(os.path.join(d, x))]
        for n in names:
            try:
                st = os.lstat(os.path.join(d, n))
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                total += st.st_size
    return total


def _exists_dir(path):
    st = fsafe._lstat(path)
    return st is not None and stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode)


def _running(paths):
    holder = lifecycle.lock_holder(paths)
    return holder is not None and holder.get("issue") == paths.issue


def _collect_first(paths, which):
    """None when the records may go (collected now, collected before, or only tmp goes); else why they stay."""
    if "records" not in which:
        return None
    try:
        home, repo = paths.engine_home, paths.repo
        sync = knowledgemod.read_sync(home, repo)
        row = knowingest.ingest_issue(home, repo, paths.issue, sync=sync)
        if row["skipped"] is None:
            with knowledgemod.locked(home, repo):
                fresh = knowledgemod.read_sync(home, repo)
                fresh.setdefault("issues", {})[str(paths.issue)] = sync["issues"].get(str(paths.issue))
                knowledgemod.write_sync(home, repo, fresh)
    except Exception as e:  # noqa: BLE001 — a store that cannot take the Issue keeps its records (fail-closed)
        return f"knowledge-ingest-failed: {type(e).__name__}: {e}"[:300]
    return None


def _tmp_dirs(paths):
    """The Issue's tmp folders that exist: the current one and the one a 1.5.3 or older engine made (1.5.4 A)."""
    return [p for p in paths.tmp_roots if _exists_dir(p)]


def _tmp_bytes(paths):
    return sum(_size(p) for p in _tmp_dirs(paths))


def _remove(paths, which):
    """Remove the Issue's records and / or tmp folders ("records", "tmp"). Returns {name: bytes removed}."""
    done = {}
    for name in which:
        found = _tmp_dirs(paths) if name == "tmp" else [p for p in (paths.issue_dir,) if _exists_dir(p)]
        for path in found:
            size = _size(path)
            incidents.remove_tree(path, paths.engine_home)
            done[name] = done.get(name, 0) + size
    return done


def _worktree(engine_home, repo, issue, apply, environ):
    """1.5.9 W: the member's Issue worktree through worktrees.remove when features.worktree-cleanup is in effect on the
    default line of its records' main checkout — {action, why, detail} (action `off` with the switch off or no
    checkout recorded: nothing looked at)."""
    t, why = worktreesmod.target(engine_home, repo, issue, None, environ)
    if t is None:
        return {"action": "off" if why == worktreesmod.NO_CHECKOUT else worktreesmod.KEPT, "why": why, "detail": None}
    if not gitops.default_line_switch(t.main, worktreesmod.SWITCH, environ):
        return {"action": "off", "why": None, "detail": None}
    try:
        row = worktreesmod.remove(t, base_env=environ, apply=apply)
    except Exception as e:  # noqa: BLE001 — a worktree that cannot be looked at is kept; the records go on
        row = {"action": worktreesmod.KEPT, "why": worktreesmod.GIT_FAILED, "detail": f"{type(e).__name__}: {e}"[:300]}
    return {k: row.get(k) for k in ("action", "why", "detail")}


def prune_members(engine_home, repo, tracker, pr_facts, apply=False, only=None, environ=None):
    """Retro: one row per sprint member {issue, action (removed / would-remove / kept), why, prs, records_bytes,
    tmp_bytes, removed, worktree}. `pr_facts(issue, state)` → [{"number", "state" MERGED/CLOSED/OPEN}] of its pull
    requests (raises on a read failure → kept, `pr-unknown`). `only` = the member numbers a human approved (None =
    all). Refused when this sprint was not run on this machine, or `only` names a non-member. 1.5.9 W: `worktree` =
    _worktree's row for a member whose records would go / went (None otherwise); `environ` the git calls'."""
    sp = pathsmod.SprintPaths(engine_home, repo, tracker)
    sprint = store.load_sprint(sp)
    if sprint is None:
        raise Refused("this sprint was not run on this machine")
    members = [m["issue"] for m in sprint["members"]]
    if only is not None and set(only) - set(members):
        raise Refused(f"not a member of sprint {tracker}: {sorted(set(only) - set(members))}")
    keep_refs = incidents.referenced_records(engine_home)
    rows = []
    for issue in members:
        if only is not None and issue not in only:
            continue
        paths = pathsmod.EnginePaths(engine_home, repo, issue)
        row = {"issue": issue, "action": "kept", "why": None, "prs": [],
               "records_bytes": _size(paths.issue_dir) if _exists_dir(paths.issue_dir) else 0,
               "tmp_bytes": _tmp_bytes(paths), "removed": {}, "worktree": None}
        rows.append(row)
        if not _exists_dir(paths.issue_dir) and not _tmp_dirs(paths):
            row["why"] = "nothing-here"
            continue
        if _running(paths):
            row["why"] = "running"
            continue
        try:
            state = store.load_state(paths)
        except (store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath):
            state = None
        try:
            prs = [{"number": p["number"], "state": p["state"]} for p in pr_facts(issue, state)]
        except Exception as e:  # noqa: BLE001 — a fact that cannot be read keeps the records (fail-closed)
            row["why"] = "pr-unknown"
            row["note"] = f"{type(e).__name__}: {e}"[:300]
            continue
        row["prs"] = prs
        if not prs:
            row["why"] = "no-pr"
            continue
        if any(p["state"] not in (PR_MERGED, PR_CLOSED) for p in prs):
            row["why"] = "open-pr"
            continue
        referenced = os.path.realpath(paths.issue_dir) in keep_refs
        which = ("tmp",) if referenced else ("records", "tmp")
        row["why"] = "incident" if referenced else "pr-done"
        if referenced and not row["tmp_bytes"]:
            continue
        row["action"] = "would-remove"
        if "records" in which:
            row["worktree"] = _worktree(engine_home, repo, issue, apply, environ)   # before the records name it no more
        if apply:
            kept = _collect_first(paths, which)
            if kept:
                row.update({"action": "kept", "why": "knowledge-ingest-failed", "note": kept})
                continue
            row["removed"] = _remove(paths, which)
            row["action"] = "removed"
    return rows


def _issue_dirs(engine_home):
    """(repo, issue) of every records/<owner>/<repo>/<N>/ folder (numbers only — sprints/ and base-green/ are not)."""
    records = os.path.join(engine_home, "records")
    out = []
    for owner in sorted(os.listdir(records)) if _exists_dir(records) else ():
        od = os.path.join(records, owner)
        if not _exists_dir(od):
            continue
        for name in sorted(os.listdir(od)):
            rd = os.path.join(od, name)
            if not _exists_dir(rd):
                continue
            for n in sorted(os.listdir(rd)):
                if n.isdigit() and n == str(int(n)) and int(n) >= 1 and _exists_dir(os.path.join(rd, n)):
                    try:
                        pathsmod.split_repo(f"{owner}/{name}")
                    except ValueError:
                        continue
                    out.append((f"{owner}/{name}", int(n)))
    return out


def last_activity(paths):
    """Epoch seconds of the Issue's last engine write (the newest of state.json, log.jsonl, engine.rc; the folder
    itself when none of them exists)."""
    times = []
    for name in ACTIVITY_FILES:
        st = fsafe._lstat(os.path.join(paths.issue_dir, name))
        if st is not None and stat.S_ISREG(st.st_mode):
            times.append(st.st_mtime)
    if not times:
        times.append(os.lstat(paths.issue_dir).st_mtime)
    return max(times)


def _judge_stale(paths, keep_refs, days, now):
    """(stale?, why-kept or None, last activity)."""
    last = last_activity(paths)
    if now - last <= days * 86400:
        return False, None, last
    if os.path.realpath(paths.issue_dir) in keep_refs:
        return False, "incident", last
    if _running(paths):
        return False, "running", last
    return True, None, last


def stale(engine_home, days=STALE_DAYS, now=None):
    """`/gld status`: {"days", "items": [{pick, repo, issue, last_activity, age_days, records_bytes, tmp_bytes}],
    "kept": [{pick, why}]} — the items oldest first. Nothing is removed."""
    now = time.time() if now is None else now
    keep_refs = incidents.referenced_records(engine_home)
    items, kept = [], []
    for repo, issue in _issue_dirs(engine_home):
        paths = pathsmod.EnginePaths(engine_home, repo, issue)
        ok, why, last = _judge_stale(paths, keep_refs, days, now)
        pick = f"{repo}#{issue}"
        if why:
            kept.append({"pick": pick, "why": why})
        if not ok:
            continue
        items.append({"pick": pick, "repo": repo, "issue": issue, "last_activity": store.now_ts(last),
                      "age_days": int((now - last) // 86400), "records_bytes": _size(paths.issue_dir),
                      "tmp_bytes": _tmp_bytes(paths)})
    items.sort(key=lambda r: r["last_activity"])
    return {"days": days, "items": items, "kept": kept}


def remove_stale(engine_home, picks, days=STALE_DAYS, now=None):
    """Remove the records (and tmp) of the picked `owner/repo#N`, each judged again right before. One row per pick
    {pick, action (removed / refused), why, removed}."""
    now = time.time() if now is None else now
    keep_refs = incidents.referenced_records(engine_home)
    rows = []
    for pick in picks:
        m = _PICK.match(pick or "")
        if not m:
            rows.append({"pick": pick, "action": "refused", "why": "not owner/repo#N", "removed": {}})
            continue
        try:
            paths = pathsmod.EnginePaths(engine_home, m.group(1), int(m.group(2)))
        except ValueError as e:
            rows.append({"pick": pick, "action": "refused", "why": str(e)[:200], "removed": {}})
            continue
        if not _exists_dir(paths.issue_dir):
            rows.append({"pick": pick, "action": "refused", "why": "no records", "removed": {}})
            continue
        ok, why, _last = _judge_stale(paths, keep_refs, days, now)
        if not ok:
            rows.append({"pick": pick, "action": "refused", "why": why or f"active within {days} days", "removed": {}})
            continue
        kept = _collect_first(paths, ("records", "tmp"))
        if kept:
            rows.append({"pick": pick, "action": "refused", "why": kept, "removed": {}})
            continue
        rows.append({"pick": pick, "action": "removed", "why": None, "removed": _remove(paths, ("records", "tmp"))})
    return rows
