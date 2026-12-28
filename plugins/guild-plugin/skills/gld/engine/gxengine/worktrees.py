"""1.5.9 W — the engine's Issue worktrees taken away when their work is over (features.worktree-cleanup; the user's
request of 12-28: "an engine run leaves worktrees without end").

The engine makes `<main checkout parent>/.gld-<repo>-<N>` (paths.issue_worktree, gitops.create_issue_worktree) for
every Issue it starts and, before 1.5.9, removed one only on a person's `/gld rollback`. Three callers take them away
now, every one through `remove` below (one rule, one set of safeguards):

  ① the flow's after-the-PR tick (aftercare.tick, features.worktree-cleanup on): a pull request of the flow merged or
     closed without a merge → its Issue's worktree;
  ② a person's choice: `engine.py records worktrees --checkout <dir>` lists the engine worktrees of a repository with
     what would happen to each (PR merged / closed, or no activity for --days and no open PR — the dry run), and
     `--apply --pick N` removes the picked ones; retro's `records prune` removes a pruned member's worktree before
     its records (retention.prune_members);
  ③ the temporary trees (base-tree, gate-tree, overlay-tree, mutation-tree under tmp/r-<repo hash>/<M>/, an epic's
     integration tree under tmp/r-<repo hash>/<M>-integration-<k>/) dead runs of the repository's Issues left — `clear_run_trees`, at every Issue run's start and end (driver.run_issue), then
     `git worktree prune` (not under the switch: the engine's own temporary trees in its own folder, as basecheck and
     mutation already drop theirs).

The safeguards of ① and ② (`check`) — a worktree is NOT removed when:

  1. it has a change git would lose: a tracked change or an untracked file (`git status --porcelain`; an ignored file
     is fine — build output, dependencies) → `dirty`;
  2. an engine runs on its Issue (the Issue lock is held by a live engine — lifecycle.lock_holder; the removal itself
     takes that lock when the Issue has records, so no engine starts on it meanwhile) → `running`;
  3. it is not the engine's: the path is not exactly paths.issue_worktree of the checkout (the records' main checkout,
     or the one given), it is not a registered worktree of that repository, its gitfile does not point into the
     repository's worktrees/ folder, it is a link, it is on another branch than `gld/<N>` or detached, or git has it
     locked (`git worktree lock`) → `not-engine-worktree` / `other-branch` / `locked` — a person's worktree is never
     touched;
  4. its HEAD has commits GitHub does not have: HEAD is not the pull request's head (or an ancestor of it), not the
     engine's last push (or an ancestor) and not reachable from a remote-tracking ref → `unpushed` (kept, and the
     flow says it — aftercare's `worktree-kept` notification). A merged pull request's HEAD is its head, so this
     only keeps a worktree a person committed in after the merge or after the close.

1.5.9 E — an evolve run's worktree <engine home>/evolve/<o>/<r>/run-<n>/repo (evolvepr.make_worktree; kept after the
PR for a fix pushed to gld/evolve-<n>) goes the same way, through `remove` and `check` (no Issue lock — an evolve run
has none; its pr.json sha is what GitHub has):

  ④ `records worktrees` lists it (`evolve` rows): removable when the run's PR (pr.json) merged or closed, the run
     folder has had no write for EVOLVE_QUIET_S and `check` passes; kept `no-pr` (no pr.json: the run is running or
     resumes there — never touched), `open-pr`, `recent`, `pr-unknown`, or a safeguard's code; `--apply --pick
     evolve-<n>` removes a person's pick, judged again;
  ⑤ the next evolve run's start (`evolve worktree` of run m, evolvepr, features.worktree-cleanup on at its base):
     `after_evolve` removes an earlier run's worktree whose ledger heading `evolve #<k>` is in the base — the entry is
     inside the run's commit, so only its merge brings it (no GitHub read; a closed run is left to ④).

A removed evolve worktree comes back from its branch: `evolve worktree --run <n>` again re-makes it
(evolvepr.make_worktree), and apply / commit / pr say so instead of failing on a missing folder.

1.5.9 E — an evidence run's trees tmp/he-<hex>/tree-{base,run} (evidencehelper, the helper a person runs in a terminal)
are never removed on their own — no lock says such a run is over, and it runs outside the sandbox on a person's word.
`evidence_trees` lists the ones whose helper is gone: its owner.json pid no longer runs (a pid taken again by another
process reads as alive — the tree is only kept longer) and nobody holds the flock on owner.json (the helper hands it
to every command it runs; a command outlives a killed helper in its own session), or — an older helper, no owner.json — the folder had no write
for EVIDENCE_STALE_S; `records worktrees --apply --evidence-trees` drops them for a person (`clear_evidence_trees`).

Never: the branch `gld/<N>` (local or remote) — only the folder and git's registration of it go (`git worktree remove`
without --force: git itself refuses a worktree with changes), so the work stays reachable and `git worktree add
../.gld-<repo>-<N> gld/<N>` brings the folder back. Every removal and prune runs under the shared git lock
(gitops.shared_git). Nothing here reads GitHub — the callers pass what they read (the PR's state and head).
"""

import contextlib
import fcntl
import json
import os
import re
import time

from . import codes, fsafe, gitops, lifecycle, paths as pathsmod, store

SWITCH = "worktree-cleanup"
STALE_DAYS = 14
"""`records worktrees`: an engine worktree with no activity for this many days and no open pull request is listed as
removable (a person still picks it)."""

WA, WW = codes.WorktreeAction, codes.WorktreeWhy
REMOVED, KEPT, GONE, WOULD = WA.REMOVED.value, WA.KEPT.value, WA.GONE.value, WA.WOULD.value
DIRTY, RUNNING, NOT_ENGINE, OTHER_BRANCH, LOCKED, UNPUSHED = (
    WW.DIRTY.value, WW.RUNNING.value, WW.NOT_ENGINE.value, WW.OTHER_BRANCH.value, WW.LOCKED.value, WW.UNPUSHED.value)
NO_CHECKOUT, GIT_FAILED = WW.NO_CHECKOUT.value, WW.GIT_FAILED.value
RETRY = codes.WORKTREE_RETRY

TEMP_TREES = ("base-tree", "gate-tree", "overlay-tree", "mutation-tree")
"""runner.BASE_TREE / GATE_TREE / OVERLAY_TREE and mutation.TREE — the temporary detached trees a step makes under its
run temp folder (tmp/r-<repo hash>/<N>/s-<step hash>-<attempt>/)."""

DIRTY_SHOWN = 5
REMOVE_WAIT_S = 30
"""`remove` waits at most this long for the shared git lock (another engine adding a worktree or fetching), then keeps
the worktree `git-failed` — the flow looks again at its next tick; never the 600 s of a fetch's wait."""
CLEAR_WAIT_S = 10
"""`clear_run_trees` waits at most this long for it at a run's start / end, then leaves the trees for the next run."""
INTEGRATION_TREE = "tree"
_INTEGRATION = re.compile(r"\A(?P<issue>[1-9][0-9]{0,9})-integration-[1-9][0-9]*\Z")
_NAME = re.compile(r"\A\.gld-(?P<repo>[A-Za-z0-9_.-]{1,100})-(?P<issue>[1-9][0-9]{0,9})\Z")

EVOLVE_DIR, EVOLVE_TREE, EVOLVE_META, EVOLVE_PR = "evolve", "repo", "worktree.json", "pr.json"
"""1.5.9 E: evolvepr's run folder <engine home>/evolve/<o>/<r>/run-<n>/ — the worktree `repo`, worktree.json, pr.json
(evolvepr.EVOLVE_DIR / WORKTREE_DIR / WORKTREE_JSON / PR_JSON: evolvepr imports this module, so the names are said
here too; test_worktrees holds them equal)."""
EVOLVE_BRANCH = "gld/evolve-"
EVOLVE_QUIET_S = 3600
"""An evolve run folder written within this many seconds may belong to a live evolve session — its worktree is kept
`recent` whatever its PR says."""
EVOLVE_FILES_MAX = 1024 * 1024
_RUN = re.compile(r"\Arun-(?P<run>[1-9][0-9]{0,9})\Z")

EVIDENCE_PREFIX, EVIDENCE_OWNER = "he-", "owner.json"
"""1.5.9 E: evidencehelper.TMP_PREFIX / OWNER_JSON (test_worktrees holds them equal)."""
EVIDENCE_TREES = ("tree-base", "tree-run")
EVIDENCE_STALE_S = 24 * 3600
"""An evidence folder without owner.json (an older helper) with no write for this long is a killed helper's: a live
one appends its command log in that folder."""
_EVIDENCE = re.compile(r"\Ahe-[0-9a-f]{12}\Z")


class Target:
    """One Issue worktree as the engine would have made it: `path` (paths.issue_worktree), `main` (the main checkout),
    `common` (its git common dir), `branch` gld/<N>, `paths` (EnginePaths of the records)."""

    def __init__(self, paths, main, common, path):
        self.paths, self.main, self.common, self.path = paths, main, common, path
        self.issue = paths.issue
        self.branch = f"gld/{paths.issue}"

    def row(self, action, why=None, detail=None):
        return {"issue": self.issue, "path": self.path, "action": action, "why": why, "detail": detail}


class EvolveTarget(Target):
    """1.5.9 E: an evolve run's worktree as evolvepr made it — `path` <evolve root>/run-<n>/repo, `branch`
    gld/evolve-<n>, `meta` its worktree.json, `pr` its pr.json (None: the run opened no PR). No Issue records
    (`paths` None): no Issue lock, no engine push log."""

    def __init__(self, main, common, path, run, meta, pr):
        self.paths, self.main, self.common, self.path = None, main, common, path
        self.issue, self.run = None, run
        self.branch = f"{EVOLVE_BRANCH}{run}"
        self.meta, self.pr = meta, pr

    def row(self, action, why=None, detail=None):
        return {"run": self.run, "path": self.path, "action": action, "why": why, "detail": detail}


def _state(paths):
    try:
        return store.load_state(paths)
    except (store.CorruptFile, store.FormatMismatch, ValueError, OSError, fsafe.UnsafePath):
        return None


def target(home, repo, issue, checkout=None, base_env=None):
    """(Target, None) or (None, why): the main checkout is the records' (state.json `git.main_checkout`), else
    `checkout`'s; `not-engine-worktree` when the records name another worktree than paths.issue_worktree of it."""
    paths = pathsmod.EnginePaths(home, repo, issue)
    st = _state(paths)
    g = (st or {}).get("git") or {}
    main = g.get("main_checkout") if isinstance(g.get("main_checkout"), str) else None
    if not main and checkout:
        try:
            top, common = gitops.checkout_common_dir(checkout, base_env)
        except gitops.GitError:
            return None, NO_CHECKOUT
        main = os.path.dirname(common) if os.path.basename(common) == ".git" else top
    if not main or not os.path.isabs(main) or not os.path.isdir(main):
        return None, NO_CHECKOUT
    path = pathsmod.issue_worktree(main, paths.name, issue)
    wt = g.get("work_tree")
    if isinstance(wt, str) and wt and os.path.realpath(wt) != os.path.realpath(path):
        return None, NOT_ENGINE
    try:
        _top, common = gitops.checkout_common_dir(main, base_env)
    except gitops.GitError:
        return None, NO_CHECKOUT
    return Target(paths, os.path.realpath(main), common, path), None


def listed(main, base_env=None):
    """{real path: {head, branch, detached, locked, prunable}} of `git worktree list --porcelain` of `main`."""
    raw = gitops.read_only(main, ["worktree", "list", "--porcelain"], base_env=base_env).decode("utf-8", "replace")
    out, cur = {}, None
    for line in raw.splitlines() + [""]:
        if line.startswith("worktree "):
            cur = {"head": None, "branch": None, "detached": False, "locked": False, "prunable": False}
            out[os.path.realpath(line[len("worktree "):])] = cur
        elif cur is None:
            continue
        elif line.startswith("HEAD "):
            cur["head"] = line[5:].strip()
        elif line.startswith("branch "):
            cur["branch"] = line[7:].strip()
        elif line == "detached":
            cur["detached"] = True
        elif line == "locked" or line.startswith("locked "):
            cur["locked"] = True
        elif line == "prunable" or line.startswith("prunable "):
            cur["prunable"] = True
        elif not line:
            cur = None
    return out


def last_push(paths):
    """The sha of the engine's last push of the Issue (log.jsonl `push`), or None."""
    sha = None
    try:
        for line in store.read_log(paths):
            if line.get("event") == "push":
                sha = (line.get("data") or {}).get("sha") or sha
    except (store.CorruptFile, store.FormatMismatch, ValueError, OSError, fsafe.UnsafePath):
        return None
    return sha if isinstance(sha, str) else None


class _ReadContext(gitops.GitContext):
    """A pinned GitContext whose calls take no optional lock (GIT_OPTIONAL_LOCKS=0: `git status` refreshes no index) —
    the safeguards only read, and `records worktrees` without --apply writes nothing in the repository."""

    def env(self):
        env = super().env()
        env["GIT_OPTIONAL_LOCKS"] = "0"
        return env


def _ctx(t, head):
    """A pinned GitContext of the worktree — UnsafePath / GitError when its gitfile does not point into the
    repository's worktrees/ folder (gitops._resolve_admin) or its link files moved (verify_pins at each call)."""
    admin = gitops._resolve_admin(os.path.realpath(t.path), t.common)
    return _ReadContext(admin, t.common, os.path.realpath(t.path), t.main, head, None, t.branch)


def _on_github(t, ctx, head, shas, base_env):
    """True when GitHub has HEAD: it is one of `shas` (the PR's head, the engine's last push) or an ancestor of one,
    or a remote-tracking ref reaches it."""
    for s in shas:
        if not isinstance(s, str) or not gitops._is_sha(s):
            continue
        if s == head:
            return True
        p = gitops._run(ctx, ("merge-base", "--is-ancestor", head, s), check=False)
        if p.returncode == 0:
            return True
    out = gitops.git(ctx, "rev-list", "--max-count=1", head, "--not", "--remotes").strip()
    return not out


def check(t, shas=(), base_env=None, worktrees=None, holding=False):
    """(ok, why, detail) of the safeguards (the module's 1–4) on Target `t`. ok=None: there is no worktree (`gone`;
    `detail` "registered" when git still lists it — a prune takes it). `worktrees` = listed() (read when None);
    `holding`: the caller holds the Issue lock itself (remove) — the lock is not another engine."""
    try:
        reg = listed(t.main, base_env) if worktrees is None else worktrees
    except gitops.GitError as e:
        return False, GIT_FAILED, str(e)[:300]
    real = os.path.realpath(t.path)
    entry = reg.get(real)
    if not os.path.lexists(t.path):
        return None, GONE, "registered" if entry is not None else None
    if os.path.islink(t.path) or not os.path.isdir(t.path):
        return False, NOT_ENGINE, "a link or not a folder"
    if real != os.path.join(os.path.realpath(os.path.dirname(t.path)), os.path.basename(t.path)):
        return False, NOT_ENGINE, "reached through a link"
    if entry is None:
        return False, NOT_ENGINE, "not a registered worktree of the repository"
    if entry["locked"]:
        return False, LOCKED, "locked with git worktree lock"
    if entry["detached"] or entry["branch"] != "refs/heads/" + t.branch:
        return False, OTHER_BRANCH, (entry["branch"] or "detached")[:120]
    head = entry["head"] or ""
    if not gitops._is_sha(head):
        return False, GIT_FAILED, "no HEAD in git worktree list"
    if not holding and t.paths is not None:            # 1.5.9 E: an evolve run has no Issue lock
        try:
            holder = lifecycle.lock_holder(t.paths)
        except (OSError, fsafe.UnsafePath) as e:          # W6: an unreadable lock file keeps the tree
            return False, GIT_FAILED, f"the Issue lock: {e}"[:300]
        if holder is not None:
            return False, RUNNING, f"pid {holder.get('pid')}"
    try:
        ctx = _ctx(t, head)
        tree = gitops.tree_state(ctx)
        if not tree["clean"]:
            files = tree["dirty_files"]
            return False, DIRTY, ", ".join(files[:DIRTY_SHOWN]) + (" …" if len(files) > DIRTY_SHOWN else "")
        pushed = [last_push(t.paths)] if t.paths is not None else []
        if not _on_github(t, ctx, head, list(shas or ()) + pushed, base_env):
            return False, UNPUSHED, head[:12]
    except gitops.UnsafePath as e:
        return False, NOT_ENGINE, str(e)[:300]
    except gitops.GitError as e:
        return False, GIT_FAILED, str(e)[:300]
    return True, None, None


def _prune(t, base_env):
    gitops._plain_git(t.main, ["worktree", "prune"], base_env)


def remove(t, shas=(), base_env=None, apply=True):
    """Remove Target `t`'s worktree when `check` passes, under the shared git lock and (records there) the Issue lock,
    the check made again under both. → row {issue, path, action removed / would-remove / kept / gone, why, detail}.
    `git worktree remove` without --force (git refuses a worktree with changes), then `git worktree prune`; the branch
    stays. `apply` False: the check only (would-remove)."""
    if not apply:
        ok, why, detail = check(t, shas, base_env)
        return t.row(GONE if ok is None else WOULD if ok else KEPT, None if ok else why, detail)
    locked = False
    try:
        with gitops.shared_git(t.common, wait=REMOVE_WAIT_S):
            if t.paths is not None and os.path.isdir(t.paths.issue_dir) and not os.path.islink(t.paths.issue_dir):
                try:
                    lifecycle.acquire_lock(t.paths)
                    locked = True
                except lifecycle.LockHeld as e:
                    return t.row(KEPT, RUNNING, f"pid {e.pid}")
                except (OSError, fsafe.UnsafePath) as e:
                    return t.row(KEPT, GIT_FAILED, f"the Issue lock: {e}"[:300])
            ok, why, detail = check(t, shas, base_env, holding=locked)
            if ok is None:
                if detail == "registered":
                    _prune(t, base_env)
                return t.row(GONE)
            if not ok:
                return t.row(KEPT, why, detail)
            gitops._plain_git(t.main, ["worktree", "remove", os.path.realpath(t.path)], base_env)
            _prune(t, base_env)
    except gitops.GitError as e:
        return t.row(KEPT, GIT_FAILED, str(e)[:300])
    finally:
        if locked:
            lifecycle.release_lock(t.paths)
    return t.row(REMOVED)


def engine_worktrees(main, repo_name, base_env=None):
    """[(issue, real path)] of the registered worktrees of `main`'s repository named like an Issue worktree of
    `repo_name` (`.gld-<repo>-<N>`) — a candidate list only; `check` decides."""
    out = []
    for path in sorted(listed(main, base_env)):
        m = _NAME.match(os.path.basename(path))
        if m and m.group("repo") == repo_name:
            out.append((int(m.group("issue")), path))
    return out


def last_activity(t, base_env=None):
    """Epoch seconds of the newest of: the Issue's last engine write (state.json, log.jsonl, engine.rc), the
    worktree HEAD's commit time. None when neither is there."""
    times = []
    for name in ("state.json", "log.jsonl", "engine.rc"):
        st = fsafe._lstat(os.path.join(t.paths.issue_dir, name))
        if st is not None:
            times.append(st.st_mtime)
    if os.path.isdir(t.path) and not os.path.islink(t.path):
        try:
            raw = gitops.read_only(t.main, ["log", "-1", "--format=%ct", "refs/heads/" + t.branch, "--"],
                                   base_env=base_env).decode().strip()
            if raw.isdigit():
                times.append(int(raw))
        except gitops.GitError:
            pass
    return max(times) if times else None


def survey(home, repo, checkout, pr_state, *, days=STALE_DAYS, now=None, base_env=None):
    """`records worktrees` (the dry run): {"main", "days", "items": [row + {pr, pr_state, age_days, verdict}],
    "prunable", "temp_trees"} — every `.gld-<repo>-<N>` worktree of the repository. verdict: `pr-merged` / `pr-closed`
    (its pull request ended) or `stale` (no activity for `days`, no open pull request, and its run not stopped
    waiting — a resume runs there) when `check` passes; else the row is kept with why (`open-pr`, `recent`, `waiting`,
    `pr-unknown`, or a safeguard's code). `pr_state(number)` → open / merged /
    closed (raises when GitHub does not say). Nothing is removed."""
    now = time.time() if now is None else now
    _top, common = gitops.checkout_common_dir(checkout, base_env)
    main = os.path.dirname(common) if os.path.basename(common) == ".git" else _top
    name = pathsmod.split_repo(repo)[1]
    reg = listed(main, base_env)
    items = []
    for issue, path in engine_worktrees(main, name, base_env):
        t, why = target(home, repo, issue, main, base_env)
        if t is not None and os.path.realpath(t.path) != path:
            t, why = None, NOT_ENGINE                   # the records name the worktree of another checkout
        if t is None:
            items.append({"issue": issue, "path": path, "action": KEPT, "why": why, "detail": None, "pr": None,
                          "pr_state": None, "age_days": None, "verdict": None})
            continue
        items.append(judge(t, pr_state, days=days, now=now, base_env=base_env, worktrees=reg))
    evolve = []
    for run, path in evolve_worktrees(home, repo, reg):         # 1.5.9 E: the evolve runs' worktrees
        t, why = evolve_target(home, repo, run, main, base_env)
        if t is None:
            evolve.append({"run": run, "path": path, "action": KEPT, "why": why, "detail": None, "pr": None,
                           "pr_state": None, "age_days": None, "verdict": None})
            continue
        evolve.append(evolve_judge(t, pr_state, now=now, base_env=base_env, worktrees=reg))
    prunable = sorted(p for p, e in reg.items() if e["prunable"] or not os.path.lexists(p))
    return {"main": main, "days": days, "items": items, "evolve": evolve, "prunable": prunable,
            "evidence_trees": evidence_trees(home, reg, now=now),
            "temp_trees": clear_run_trees(gitops.read_context(main, _head(main, base_env), base_env), home, repo,
                                          apply=False)}


def judge(t, pr_state, *, days=STALE_DAYS, now=None, base_env=None, worktrees=None):
    """One survey row of Target `t` (survey's verdicts) — read only."""
    now = time.time() if now is None else now
    pr = pr_of(t.paths)
    last = last_activity(t, base_env)
    row = t.row(KEPT)
    row.update(pr=pr, pr_state=None, age_days=None if last is None else int((now - last) // 86400), verdict=None)
    if pr is not None:
        try:
            row["pr_state"] = pr_state(pr)
        except Exception as e:  # noqa: BLE001 — a fact that cannot be read keeps the worktree (fail-closed)
            row.update(why="pr-unknown", detail=f"{type(e).__name__}: {e}"[:200])
            return row
    if row["pr_state"] == "open":
        row["why"] = "open-pr"
        return row
    if row["pr_state"] in ("merged", "closed"):
        verdict = "pr-" + row["pr_state"]
    elif last is not None and now - last > days * 86400:
        stop = (_state(t.paths) or {}).get("stop")
        if isinstance(stop, dict):                  # a stopped Issue resumes in this worktree — not removable for age
            row.update(why=WW.WAITING.value, detail=str(stop.get("reason") or "")[:60] or None)
            return row
        verdict = "stale"
    else:
        row["why"] = "recent"
        return row
    ok, why, detail = check(t, base_env=base_env, worktrees=worktrees)
    if ok is None:
        row.update(action=GONE)
        return row
    if not ok:
        row.update(why=why, detail=detail)
        return row
    row.update(action=WOULD, verdict=verdict)
    return row


def remove_picked(home, repo, checkout, picks, pr_state, *, days=STALE_DAYS, now=None, base_env=None):
    """`records worktrees --apply --pick N …`: each picked Issue judged again (judge) and removed only when it is
    still removable (`remove`: the safeguards once more, under the locks). One row a pick (action removed / kept /
    gone, why)."""
    rows = []
    _top, common = gitops.checkout_common_dir(checkout, base_env)
    main = os.path.dirname(common) if os.path.basename(common) == ".git" else _top
    for issue in picks:
        t, why = target(home, repo, issue, main, base_env)
        if t is not None and os.path.realpath(os.path.dirname(t.path)) != os.path.dirname(main):
            t, why = None, NOT_ENGINE                   # the records name the worktree of another checkout
        if t is None:
            rows.append({"issue": issue, "path": None, "action": KEPT, "why": why, "detail": None})
            continue
        row = judge(t, pr_state, days=days, now=now, base_env=base_env)
        if row["action"] != WOULD:
            rows.append({k: row[k] for k in ("issue", "path", "action", "why", "detail")})
            continue
        rows.append(remove(t, base_env=base_env))
    return rows


# --- 1.5.9 E: an evolve run's worktree ---------------------------------------------------------------------------

def evolve_root(home, repo):
    """<engine home>/evolve/<o>/<r> — evolvepr's run folders run-<n>/ are in it."""
    owner, name = pathsmod.split_repo(repo)
    return os.path.join(home, EVOLVE_DIR, owner, name)


def _run_json(folder, name):
    """The JSON object of `name` in the run folder (no link followed), or None when it is not there or not a JSON
    object — a file that cannot be read keeps the worktree (the caller's codes)."""
    try:
        data = fsafe.read_bytes(os.path.join(folder, name), root=folder, max_bytes=EVOLVE_FILES_MAX)
        got = json.loads(data.decode("utf-8"))
    except (OSError, ValueError, RecursionError, fsafe.UnsafePath):
        return None
    return got if isinstance(got, dict) else None


def evolve_worktrees(home, repo, reg):
    """[(run, real path)] of the registered worktrees (`reg` = listed()) exactly at <evolve root>/run-<n>/repo — a
    candidate list only; evolve_target and `check` decide."""
    root = os.path.realpath(evolve_root(home, repo)) + os.sep
    out = []
    for path in sorted(reg):
        if not path.startswith(root):
            continue
        parts = path[len(root):].split(os.sep)
        m = _RUN.match(parts[0]) if len(parts) == 2 and parts[1] == EVOLVE_TREE else None
        if m:
            out.append((int(m.group("run")), path))
    return out


def evolve_target(home, repo, run, checkout, base_env=None):
    """(EvolveTarget, None) or (None, why) of run `run`: `not-engine-worktree` when worktree.json is not this run's
    (repo, run, branch gld/evolve-<n>, worktree exactly <run folder>/repo) or pr.json is there but not this run's;
    `no-checkout` when `checkout` is not a checkout. The worktree must be one of `checkout`'s repository (`check`
    reads its registrations)."""
    folder = os.path.join(evolve_root(home, repo), f"run-{int(run)}")
    path = os.path.join(folder, EVOLVE_TREE)
    branch = f"{EVOLVE_BRANCH}{int(run)}"
    if os.path.islink(folder) or not os.path.isdir(folder):
        return None, NOT_ENGINE
    meta = _run_json(folder, EVOLVE_META)
    try:
        if (meta is None or meta.get("repo") != repo or meta.get("run") != run or meta.get("branch") != branch
                or not isinstance(meta.get("worktree"), str)
                or os.path.realpath(meta["worktree"]) != os.path.realpath(path)):
            return None, NOT_ENGINE
    except ValueError:                                  # a NUL in the path worktree.json names
        return None, NOT_ENGINE
    pr = None
    if os.path.lexists(os.path.join(folder, EVOLVE_PR)):
        pr = _run_json(folder, EVOLVE_PR)
        n = (pr or {}).get("pr")
        if (pr is None or pr.get("repo") != repo or pr.get("run") != run or pr.get("branch") != branch
                or not isinstance(n, int) or isinstance(n, bool) or n < 1):
            return None, NOT_ENGINE
    try:
        top, common = gitops.checkout_common_dir(checkout, base_env)
    except gitops.GitError:
        return None, NO_CHECKOUT
    return EvolveTarget(os.path.realpath(top), common, path, run, meta, pr), None


def evolve_activity(t):
    """Epoch seconds of the run folder's newest write (its top-level files: worktree.json, applied.json, pr.json,
    proposals.json …) — what a live evolve session touches. None when there is none."""
    folder = os.path.dirname(t.path)
    times = []
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    for name in names:
        st = fsafe._lstat(os.path.join(folder, name))
        if st is not None and not os.path.isdir(os.path.join(folder, name)):
            times.append(st.st_mtime)
    return max(times) if times else None


def evolve_judge(t, pr_state, *, now=None, base_env=None, worktrees=None):
    """One `evolve` row of `records worktrees` for EvolveTarget `t` — read only. verdict `pr-merged` / `pr-closed`
    when its PR (pr.json) ended, the run folder had no write for EVOLVE_QUIET_S and `check` passes; else kept
    `no-pr` (the run opened no PR: it runs or resumes there), `open-pr`, `pr-unknown`, `recent`, or a safeguard's
    code."""
    now = time.time() if now is None else now
    last = evolve_activity(t)
    row = t.row(KEPT)
    row.update(pr=(t.pr or {}).get("pr"), pr_state=None,
               age_days=None if last is None else int((now - last) // 86400), verdict=None)
    if t.pr is None:
        row.update(why=WW.NO_PR.value, detail="the run opened no PR — it resumes in this worktree")
        return row
    try:
        row["pr_state"] = pr_state(t.pr["pr"])
    except Exception as e:  # noqa: BLE001 — a fact that cannot be read keeps the worktree (fail-closed)
        row.update(why="pr-unknown", detail=f"{type(e).__name__}: {e}"[:200])
        return row
    if row["pr_state"] == "open":
        row["why"] = "open-pr"
        return row
    if row["pr_state"] not in ("merged", "closed"):
        row.update(why="pr-unknown", detail=str(row["pr_state"])[:60])
        return row
    if last is not None and now - last < EVOLVE_QUIET_S:
        row.update(why="recent", detail=f"the run folder was written {int(now - last)}s ago")
        return row
    ok, why, detail = check(t, shas=[t.pr.get("sha")], base_env=base_env, worktrees=worktrees)
    if ok is None:
        row.update(action=GONE)
        return row
    if not ok:
        row.update(why=why, detail=detail)
        return row
    row.update(action=WOULD, verdict="pr-" + row["pr_state"])
    return row


def _remove_evolve(t, base_env=None):
    """`remove` of an EvolveTarget; once removed, worktree.json records the repository's git common dir (when an older
    evolvepr did not) — what evolvepr.same_run_checkout needs to re-make it from another checkout of the very
    repository. A record that cannot be written changes nothing removed."""
    row = remove(t, shas=[t.pr.get("sha")], base_env=base_env)
    if row["action"] == REMOVED and not t.meta.get("common_dir"):
        folder = os.path.dirname(t.path)
        try:
            fsafe.write_json(os.path.join(folder, EVOLVE_META), dict(t.meta, common_dir=os.path.realpath(t.common)),
                             root=folder)
        except (OSError, fsafe.UnsafePath):
            pass
    return row


def remove_picked_evolve(home, repo, checkout, runs, pr_state, *, now=None, base_env=None):
    """`records worktrees --apply --pick evolve-<n> …`: each picked run judged again (evolve_judge) and removed only
    when it is still removable (`remove`: the safeguards once more, under the shared git lock). One row a pick."""
    rows = []
    main = main_of(checkout, base_env)
    for run in runs:
        t, why = evolve_target(home, repo, run, main, base_env)
        if t is None:
            rows.append({"run": run, "path": None, "action": KEPT, "why": why, "detail": None})
            continue
        row = evolve_judge(t, pr_state, now=now, base_env=base_env)
        if row["action"] != WOULD:
            rows.append({k: row[k] for k in ("run", "path", "action", "why", "detail")})
            continue
        rows.append(_remove_evolve(t, base_env))
    return rows


def after_evolve(home, repo, checkout, merged, *, this_run, now=None, base_env=None):
    """⑤ the next evolve run's start (evolvepr.make_worktree of run `this_run`, the switch on at its base): every
    other run's worktree whose run opened its PR and `merged(run)` says its ledger heading is in the base — a merge
    is the one way there — removed through `remove` when its folder had no write for EVOLVE_QUIET_S. → rows of the
    ones looked at (removed / gone / kept and why); a run whose PR did not merge is not looked at (`records
    worktrees` lists it)."""
    now = time.time() if now is None else now
    main = main_of(checkout, base_env)
    rows = []
    for run, _path in evolve_worktrees(home, repo, listed(main, base_env)):
        if run == this_run:
            continue
        t, why = evolve_target(home, repo, run, main, base_env)
        if t is None or t.pr is None or not merged(run):
            continue
        last = evolve_activity(t)
        if last is not None and now - last < EVOLVE_QUIET_S:
            rows.append(t.row(KEPT, "recent", f"the run folder was written {int(now - last)}s ago"))
            continue
        rows.append(_remove_evolve(t, base_env))
    return rows


# --- 1.5.9 E: an evidence run's trees a killed helper left -----------------------------------------------------

def _pid_runs(pid):
    """True when a process `pid` runs (or cannot be asked — kept); False only when there is none."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _owner_locked(path):
    """True when someone holds the helper's flock on owner.json `path` (the helper, or a command it ran that still
    runs — they inherit the descriptor), or it cannot be tested; False only when a shared lock is had at once (then
    released). The helper takes it once, blocking, so this moment never refuses it."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
                     | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError:
        return True
    finally:
        os.close(fd)                                  # closing it releases the shared lock
    return False


def _evidence_left(folder, now):
    """(why, pid) when the helper of tmp/he-<hex>/ `folder` and every command it ran are gone — `helper-gone`
    (owner.json's lock is free and its pid does not run) or `stale` (no owner.json — an older helper —, no write in
    the folder for EVIDENCE_STALE_S) — else (None, pid)."""
    try:
        if os.path.islink(folder) or not os.path.isdir(folder):
            return None, None
        owner_path = os.path.join(folder, EVIDENCE_OWNER)
        if os.path.lexists(owner_path):
            owner = _run_json(folder, EVIDENCE_OWNER)
            pid = (owner or {}).get("pid")
            if isinstance(pid, bool) or not isinstance(pid, int) or pid < 1:
                return None, None                     # an owner file that cannot be read keeps the trees
            if _pid_runs(pid) or _owner_locked(owner_path):
                return None, pid
            return "helper-gone", pid
        times = []
        for name in [""] + os.listdir(folder):
            st = fsafe._lstat(os.path.join(folder, name) if name else folder)
            if st is not None:
                times.append(st.st_mtime)
    except OSError:                                   # the helper's own end removed it meanwhile
        return None, None
    return ("stale", None) if times and now - max(times) > EVIDENCE_STALE_S else (None, None)


def evidence_trees(home, reg, now=None):
    """[{path, why, pid}] of the registered worktrees (`reg` = listed()) exactly at <engine home>/tmp/he-<12 hex>/
    tree-base|tree-run whose helper is gone (_evidence_left) — read only."""
    now = time.time() if now is None else now
    root = os.path.realpath(os.path.join(home, "tmp")) + os.sep
    out = []
    for path in sorted(reg):
        if not path.startswith(root):
            continue
        parts = path[len(root):].split(os.sep)
        if len(parts) != 2 or not _EVIDENCE.match(parts[0]) or parts[1] not in EVIDENCE_TREES:
            continue
        why, pid = _evidence_left(root + parts[0], now)
        if why:
            out.append({"path": path, "why": why, "pid": pid})
    return out


def clear_evidence_trees(ctx, home, apply=True, wait=CLEAR_WAIT_S, now=None):
    """`records worktrees --apply --evidence-trees` (a person's word, never on its own): the evidence trees whose
    helper is gone, judged again under the shared git lock (waited for at most `wait` seconds — GitError past it),
    each `git worktree remove --force --force` (a temporary detached tree of the engine's, as the helper's own end
    does), then `git worktree prune`. → the paths git really removed (`apply` False: the ones it would)."""
    with gitops.shared_git(ctx.common_dir, wait=wait) if apply else contextlib.nullcontext():
        rows = evidence_trees(home, listed(ctx.main_checkout, ctx.base_env), now=now)
        gone = [r["path"] for r in rows]
        if apply and gone:
            for path in gone:
                gitops.drop_worktree(ctx, path, check=False)
            gitops.prune_worktrees(ctx, check=False)
            try:
                left = listed(ctx.main_checkout, ctx.base_env)
                gone = [path for path in gone if path not in left]
            except gitops.GitError:                   # what went is still said: the folders that are gone
                gone = [path for path in gone if not os.path.lexists(path)]
    return gone


def _head(main, base_env):
    return gitops._plain_git(main, ["rev-parse", "--verify", "HEAD^{commit}"], base_env)


def main_of(checkout, base_env=None):
    """The main checkout of `checkout`'s repository (a linked worktree's too)."""
    top, common = gitops.checkout_common_dir(checkout, base_env)
    return os.path.dirname(common) if os.path.basename(common) == ".git" else top


def pr_of(paths):
    """The Issue's pull request number from its records (state.json github.pr_number), or None."""
    n = ((_state(paths) or {}).get("github") or {}).get("pr_number")
    return n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else None


def after_pr(home, repo, issue, pr, head_sha, checkout=None, base_env=None):
    """①: the flow's tick for a pull request seen merged or closed — {action, why, detail} of `remove` on the Issue's
    worktree, `head_sha` the PR's head (GitHub has it). Kept `not-the-issues-pr` when the Issue's records name another
    pull request; `checkout` (the flow's) for an Issue whose records name no main checkout."""
    try:
        named = pr_of(pathsmod.EnginePaths(home, repo, issue))
    except ValueError:
        named = None
    if named is not None and named != pr:
        return {"action": KEPT, "why": WW.NOT_THE_ISSUES_PR.value, "detail": None}
    t, why = target(home, repo, issue, checkout, base_env)
    if t is None:
        return {"action": KEPT, "why": why, "detail": None}
    row = remove(t, shas=[head_sha] if head_sha else (), base_env=base_env)
    return {k: row.get(k) for k in ("action", "why", "detail")}


def clear_run_trees(ctx, home, repo, apply=True, wait=CLEAR_WAIT_S):
    """③: the temporary trees (TEMP_TREES) dead runs of this repository's Issues left under the engine home —
    tmp/r-<repo hash>/<M>/s-*/<tree> and a 1.5.3 or older engine's tmp/<o>/<r>/<M>/…, and an epic's integration tree
    tmp/r-<repo hash>/<M>-integration-<k>/tree (the parent M's run holds M's lock) — each removed only when no
    other live engine holds Issue M's lock (a run takes it before it makes a tree; this process's own lock is no
    other's), all under the shared git lock (no tree is made meanwhile), then `git worktree prune`. Only a registered
    worktree whose path is exactly such a tree goes: the base check's (base-check/<pid>/, basecheck cleans its own),
    an evidence run's (tmp/he-*/, a person's terminal — no lock says it is over; 1.5.9 E: evidence_trees lists them
    for a person) and an Issue worktree are never looked
    at. The shared git lock is waited for at most `wait` seconds (GitError past it). `ctx` = a GitContext of
    the repository (the running Issue's). → the removed paths (`apply` False: the ones it would remove, nothing
    removed, no prune — `records worktrees`). GitError when git fails."""
    p = pathsmod.EnginePaths(home, repo, 1)
    roots = [os.path.realpath(r) + os.sep for r in (p.repo_tmp, p.legacy_repo_tmp)]
    gone = []
    with gitops.shared_git(ctx.common_dir, wait=wait) if apply else contextlib.nullcontext():
        reg = listed(ctx.main_checkout, ctx.base_env)
        for path in sorted(reg):
            root = next((r for r in roots if path.startswith(r)), None)
            if root is None:
                continue
            parts = path[len(root):].split(os.sep)
            m = _INTEGRATION.match(parts[0])
            if m and parts[1:] == [INTEGRATION_TREE]:
                issue = int(m.group("issue"))
            elif (parts[0].isdigit() and parts[0] == str(int(parts[0])) and int(parts[0]) >= 1 and len(parts) > 1
                  and parts[-1] in TEMP_TREES):
                issue = int(parts[0])
            else:
                continue
            try:
                holder = lifecycle.lock_holder(pathsmod.EnginePaths(home, repo, issue))
            except (OSError, fsafe.UnsafePath):            # W6: an unreadable lock counts as held
                continue
            if holder is not None and holder.get("pid") != os.getpid():
                continue
            if apply:
                gitops.drop_worktree(ctx, path, check=False)
            gone.append(path)
        if apply:
            gitops.prune_worktrees(ctx, check=False)
            left = listed(ctx.main_checkout, ctx.base_env)   # W6: only what git really removed is counted
            gone = [path for path in gone if path not in left]
    return gone
