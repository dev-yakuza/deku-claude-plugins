"""`engine.py rollback` — undo an engine Issue that has not been merged (1.2.0 RB1, readiness/v110/rollback-cleanups.md
§1.3; user decisions QR1 · QR2: the PR and the remote branch too, follow-ups only with --close-followups).

The engine decides the case from facts:

  | the Issue lock is held by a live engine   | exit 3, nothing                                                   |
  | no engine records here                    | refused (exit 4): nothing the engine can undo on this machine    |
  | an epic parent (epic.json)                | refused (exit 4): roll back each child, resume the parent        |
  | the engine's PR is merged                 | refused (exit 4, case `merged`): the revert-PR flow of rollback.md, |
  |                                           | then `--mark-reverted <revert PR>` leaves a digest line            |
  | anything else (stopped, PR open / closed / none) | the undo below                                             |

The undo, in this order — a dry run (the default) says what each step would do; `--apply` does it and stops at the
first step that cannot be done, saying what was done (run it again to go on — every step reads the facts again):

  1. pr             the open PR gets a comment and is closed (never merged)
  2. remote-branch  `gld/<N>` on GitHub is deleted only while it is at the engine's last push; otherwise it stops
                    (a human pushed) — `--keep-remote` leaves it and goes on. A run that never opened a PR keeps
                    `gld/<N>` (kept, dry run and --apply alike: the branch is the only copy of its commits on GitHub);
                    `--delete-remote` deletes it all the same (the coordinator's change to QR1)
  3. worktree       the Issue worktree is removed only when it is clean (a human's files stop it), then the local
                    branch `gld/<N>`
  4. labels         the stage labels `guild:<step>`, `guild:needs-human`, `guild:done` come off; `guild:irreversible`
                    stays (a warning: something irreversible happened)
  5. summary        the summary comment stays, with `rolled back at <time>` on top (the history is kept)
  6. followups      listed; `--close-followups` closes (not planned) the ones still open that no human commented on
                    and no triage meeting decided
  7. records        records/<o>/<r>/<N>/ → <N>.rolled-back-<stamp>/ (kept, never read as the Issue's — the next
                    `dev N` starts over), its tmp folders removed (tmp/r-<repo hash>/<N>/ and a 1.5.3 or
                    older engine's tmp/<o>/<r>/<N>/, 1.5.4 A), a `rolled-back` digest line

Nothing here writes to the repository's files; git runs through gitops (worktree remove, branch delete), GitHub through
github. No LLM.
"""

import os
import time

from . import codes, defaults, digest, fsafe, github, gitops, incidents, lifecycle, outbound, paths as pathsmod, store

EPIC_FILE = "epic.json"
ARCHIVE_INFIX = ".rolled-back-"
PR_COMMENT = "Guild: rolled back by /gld rollback (engine records archived)"
ROLLED_MARKER = defaults.MARKER_PREFIX + "rolled-back -->"
SUMMARY_LINE = "rolled back at {at} — engine records archived; `/gld dev {issue}` starts over"
TRIAGE_DECIDED_LABELS = ("guild:next-sprint", "guild:backlog")
TRIAGE_DECISION_PREFIX = defaults.MARKER_PREFIX + "triage meeting="

STEPS = ("pr", "remote-branch", "worktree", "labels", "summary", "followups", "records")
WOULD, DONE, NOTHING, BLOCKED, FAILED, KEPT = "would", "done", "nothing", "blocked", "failed", "kept"

CASE_UNDO, CASE_MERGED, CASE_EPIC, CASE_LOCKED, CASE_NO_RECORDS = "undo", "merged", "epic", "locked", "no-records"
EXIT_OK, EXIT_LOCKED, EXIT_REFUSED = 0, 3, 4


class _Stop(Exception):
    """A step that cannot be done (blocked: a human's work in the way) or failed (git / GitHub)."""

    def __init__(self, status, detail):
        super().__init__(detail)
        self.status, self.detail = status, detail


def archived_names(engine_home, repo, issue):
    """The `<N>.rolled-back-<stamp>` folders of this Issue (earlier rollbacks), oldest first."""
    d = pathsmod.repo_records(engine_home, repo)
    try:
        names = os.listdir(d)
    except FileNotFoundError:
        return []
    return sorted(n for n in names if n.startswith(f"{issue}{ARCHIVE_INFIX}"))


def _last_push(paths):
    sha = None
    try:
        for line in store.read_log(paths):
            if line.get("event") == codes.LogEvent.PUSH.value:
                sha = (line.get("data") or {}).get("sha") or sha
    except (store.CorruptFile, store.FormatMismatch, ValueError):
        return None
    return sha


def _branch(state, issue):
    want = f"gld/{issue}"
    got = state.get("branch") or want
    if got != want:
        raise _Stop(BLOCKED, f"state.json names branch {got!r}, not {want!r} — rollback only removes the engine's own")
    return got


class Rollback:
    """One rollback of one Issue. `gh` = github.Gh; `environ` = the engine's environment (git calls)."""

    def __init__(self, engine_home, repo, issue, gh, *, environ=None, keep_remote=False, close_followups=False,
                 delete_remote=False, now=None):
        self.paths = pathsmod.EnginePaths(engine_home, repo, issue)
        self.gh, self.environ = gh, environ
        self.keep_remote, self.close_followups = keep_remote, close_followups
        self.delete_remote = delete_remote
        self.now = now
        self.state = None
        self.report = {"repo": self.paths.repo, "issue": self.paths.issue, "case": None, "applied": False,
                       "pr": None, "steps": [], "warnings": [], "followups": [], "stopped_at": None, "archived": None,
                       "earlier": archived_names(engine_home, repo, issue), "problem": None}

    # --- the case ---------------------------------------------------------------------------------------------------
    def _case(self):
        holder = lifecycle.lock_holder(self.paths)
        if holder is not None:
            self.report["problem"] = (f"locked: a live engine holds the lock (pid {holder.get('pid')}, "
                                      f"issue {holder.get('issue')})")
            return CASE_LOCKED
        try:
            self.state = store.load_state(self.paths) if os.path.lexists(self.paths.state) else None
        except (store.CorruptFile, store.FormatMismatch) as e:
            self.report["problem"] = f"state.json cannot be read: {e}"[:500]
            return CASE_NO_RECORDS
        if self.state is None:
            self.report["problem"] = (f"no engine records of #{self.paths.issue} on this machine — nothing the engine "
                                      "can undo here" + (f" (rolled back before: {', '.join(self.report['earlier'])})"
                                                         if self.report["earlier"] else ""))
            return CASE_NO_RECORDS
        if os.path.lexists(os.path.join(self.paths.issue_dir, EPIC_FILE)):
            self.report["problem"] = (f"#{self.paths.issue} is an epic parent — roll back each child "
                                      f"(/gld rollback <child>), the parent goes on with /gld resume {self.paths.issue}")
            return CASE_EPIC
        number = (self.state.get("github") or {}).get("pr_number")
        if number:
            state = github.pr_state(self.gh, number)
            self.report["pr"] = {"number": number, "state": state}
            if state == "merged":
                self.report["problem"] = (f"PR #{number} was merged — the engine does not undo a merge: revert it "
                                          f"(/gld rollback PR #{number} — a revert pull request), then "
                                          f"engine.py rollback --issue {self.paths.issue} --mark-reverted <revert PR>")
                return CASE_MERGED
        return CASE_UNDO

    # --- the steps --------------------------------------------------------------------------------------------------
    def _pr(self, apply):
        pr = self.report["pr"]
        if not pr or pr["state"] != "open":
            return NOTHING, "no open pull request" if not pr else f"PR #{pr['number']} is {pr['state']} already"
        if not apply:
            return WOULD, f"comment and close PR #{pr['number']} (not merged)"
        github.comment_once(self.gh, pr["number"], PR_COMMENT, ROLLED_MARKER)
        github.close_pr(self.gh, pr["number"])
        pr["state"] = "closed"
        return DONE, f"closed PR #{pr['number']}"

    def _remote(self, apply):
        branch = _branch(self.state, self.paths.issue)
        head = github.branch_head(self.gh, branch)
        if head is None:
            return NOTHING, f"no {branch} on GitHub"
        if not self.report["pr"] and not self.delete_remote:
            return KEPT, (f"{branch} stays on GitHub (at {head[:12]}): no pull request keeps its commits there — "
                          "--delete-remote deletes it")
        pushed = _last_push(self.paths)
        if head != pushed:
            why = (f"{branch} on GitHub is at {head[:12]}, the engine last pushed "
                   f"{pushed[:12] if pushed else 'nothing'} — a human pushed?")
            if self.keep_remote:
                return KEPT, why + " (kept: --keep-remote)"
            raise _Stop(BLOCKED, why + " — look at it, then delete it yourself or run again with --keep-remote")
        if not self.report["pr"]:
            self.report["warnings"].append(f"no pull request keeps {branch}'s commits on GitHub — once it is deleted "
                                           f"they are gone from there (the last push was {head[:12]})")
        if not apply:
            return WOULD, f"delete {branch} on GitHub (at the engine's last push {head[:12]})"
        github.delete_branch(self.gh, branch)
        return DONE, f"deleted {branch} on GitHub"

    def _worktree(self, apply):
        branch = _branch(self.state, self.paths.issue)
        g = self.state.get("git") or {}
        wt, main = g.get("work_tree"), g.get("main_checkout")
        if not main or not os.path.isdir(main):
            raise _Stop(BLOCKED, f"the main checkout {main} is not there — remove the worktree and {branch} by hand")
        try:
            mctx = gitops.main_context(main, base_env=self.environ)
        except gitops.GitError as e:
            raise _Stop(FAILED, f"the main checkout {main} cannot be read: {e}"[:500]) from None
        has_wt = bool(wt) and os.path.lexists(wt)
        if has_wt:
            try:
                ctx = gitops.GitContext.from_state(self.state, base_env=self.environ)
                tree = gitops.tree_state(ctx)
                head = gitops.head(ctx)
            except gitops.GitError as e:
                raise _Stop(BLOCKED, f"the worktree {wt} cannot be checked ({e}) — look at it by hand"[:500]) from None
            if not tree["clean"]:
                files = ", ".join(tree["dirty_files"][:10]) + (" …" if len(tree["dirty_files"]) > 10 else "")
                raise _Stop(BLOCKED, f"the worktree {wt} has files that are not committed ({files}) — a human's work? "
                                     "commit, move or delete them, then run again")
            pushed = _last_push(self.paths)
            if head != pushed and head != self.state.get("base_sha"):
                self.report["warnings"].append(f"{branch} has commits the engine never pushed (HEAD {head[:12]}) — "
                                               "they go with the worktree")
        local = gitops.git(mctx, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", check=False).strip()
        if not has_wt and not local:
            return NOTHING, "no worktree and no local branch"
        if not apply:
            return WOULD, " and ".join(x for x in ((f"remove the worktree {wt}" if has_wt else ""),
                                                   (f"delete the local branch {branch}" if local else "")) if x)
        try:
            # 1.0.1: worktree remove and the branch delete change the checkout's shared git state — both under the
            # shared git lock (gld-git.lock), as one hold, so another Issue's engine adding a worktree waits
            with gitops.shared_git(mctx.common_dir):
                if has_wt:
                    gitops.remove_worktree(mctx, wt)
                if local:
                    gitops.git(mctx, "branch", "-D", branch)
        except gitops.GitError as e:
            raise _Stop(FAILED, f"git: {e}"[:500]) from None
        return DONE, "removed the worktree and the local branch"

    def _labels(self, apply):
        now = github.issue_now(self.gh, self.paths.issue)
        engine = {github.stage_label(s["id"]) for s in self.state.get("steps") or ()}
        engine |= {github.NEEDS_HUMAN_LABEL, github.DONE_LABEL}
        off = [n for n in now["labels"] if n in engine]
        if github.IRREVERSIBLE_LABEL in now["labels"]:
            self.report["warnings"].append(f"{github.IRREVERSIBLE_LABEL} stays: the run met an irreversible change — "
                                           "check what happened outside the repository")
        if not off:
            return NOTHING, "no engine label on the Issue"
        if not apply:
            return WOULD, "take off " + ", ".join(off)
        for n in off:
            github.remove_label(self.gh, self.paths.issue, n)
        return DONE, "took off " + ", ".join(off)

    def _summary(self, apply):
        cid = (self.state.get("github") or {}).get("summary_comment_id")
        if not cid:
            return NOTHING, "no summary comment"
        body = github.comment_body(self.gh, cid)
        first, _, rest = body.partition("\n")
        rest = rest if first.strip() == github.SUMMARY_MARKER else body
        if rest.startswith("rolled back at "):
            return NOTHING, "the summary comment says it already"
        if not apply:
            return WOULD, "put `rolled back at …` on top of the summary comment (kept)"
        line = SUMMARY_LINE.format(at=store.now_ts(self.now), issue=self.paths.issue)
        github.upsert_summary(self.gh, self.paths.issue, cid, line + "\n\n" + rest)
        return DONE, "marked the summary comment"

    def _followup_row(self, n):
        it = github.issue_now(self.gh, n)
        if it["state"] != "open":
            return "closed already"
        if any(lab in it["labels"] for lab in TRIAGE_DECIDED_LABELS):
            return "decided by a triage meeting"
        for c in github.issue_comments(self.gh, n):
            first = c["body"].split("\n", 1)[0].strip()
            if first.startswith(TRIAGE_DECISION_PREFIX):
                return "decided by a triage meeting"
            if not first.startswith(defaults.MARKER_PREFIX):
                return "a human commented"
        return None

    def _followups(self, apply):
        numbers = [f["number"] for f in self.state.get("followups") or ()
                   if f.get("disposition") == codes.DiscoveryDisposition.FOLLOWUP.value and f.get("number")]
        rows = self.report["followups"] = [{"number": n, "action": "listed", "why": None} for n in numbers]
        if not numbers:
            return NOTHING, "no follow-up Issue"
        if not self.close_followups:
            return NOTHING, "listed: " + ", ".join(f"#{n}" for n in numbers) + " (they stay — --close-followups closes "\
                            "the untouched ones)"
        closed = []
        for r in rows:
            why = self._followup_row(r["number"])
            if why:
                r.update(action="kept", why=why)
                continue
            if not apply:
                r["action"] = "would-close"
                continue
            github.comment_once(self.gh, r["number"], f"Closed: the run of #{self.paths.issue} that found it was "
                                                      "rolled back (/gld rollback).", ROLLED_MARKER)
            github.close_followup(self.gh, r["number"], "not_planned")
            r["action"] = "closed"
            closed.append(r["number"])
        if not apply:
            todo = [f"#{r['number']}" for r in rows if r["action"] == "would-close"]
            return (WOULD, "close " + ", ".join(todo)) if todo else (NOTHING, "every follow-up stays (touched)")
        return (DONE, "closed " + ", ".join(f"#{n}" for n in closed)) if closed else (NOTHING, "every follow-up stays")

    def _records(self, apply):
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(time.time() if self.now is None else self.now))
        name = f"{self.paths.issue}{ARCHIVE_INFIX}{stamp}"
        if not apply:
            return WOULD, f"move the records to {name}/, remove the tmp folder"
        target = os.path.join(pathsmod.repo_records(self.paths.engine_home, self.paths.repo), name)
        if os.path.lexists(target):
            raise _Stop(FAILED, f"{target} exists already — run again in a second")
        root = self.paths.engine_home
        fsafe.check_parents(self.paths.issue_dir, root=root)
        fsafe.check_parents(target, root=root)
        os.rename(self.paths.issue_dir, target)
        self.report["archived"] = name
        for tmp in self.paths.tmp_roots:              # 1.5.4 A: and the one a 1.5.3 or older engine made
            if os.path.isdir(tmp) and not os.path.islink(tmp):
                incidents.remove_tree(tmp, root)
        pr = (self.report["pr"] or {}).get("number")
        try:
            digest.append(root, self.paths.repo, digest.rollback_line(self.paths.repo, self.paths.issue,
                                                                      digest.ROLLED_BACK, archived=name, pr=pr,
                                                                      now=self.now))
        except Exception as e:  # noqa: BLE001 — the ledger never changes the rollback
            self.report["warnings"].append(f"digest line not recorded: {type(e).__name__}: {e}"[:300])
        return DONE, f"records moved to {name}/"

    # --- run --------------------------------------------------------------------------------------------------------
    def run(self, apply=False):
        """(exit code, report)."""
        try:
            case = self._case()
        except github.GhError as e:
            self.report.update(case=CASE_UNDO, problem=f"GitHub: {e}"[:500])
            return EXIT_REFUSED, self.report
        self.report["case"] = case
        if case == CASE_LOCKED:
            return EXIT_LOCKED, self.report
        if case != CASE_UNDO:
            return EXIT_REFUSED, self.report
        if not apply:
            return self._steps(False), self.report
        try:
            lifecycle.acquire_lock(self.paths)
        except lifecycle.LockHeld as e:
            self.report.update(case=CASE_LOCKED, problem=f"locked: {e}"[:500])
            return EXIT_LOCKED, self.report
        try:
            self.state = store.load_state(self.paths)            # again, under the lock
            if self.state is None:
                self.report.update(case=CASE_NO_RECORDS, problem="the records went away while the lock was taken")
                return EXIT_REFUSED, self.report
            self.report["applied"] = True
            return self._steps(True), self.report
        finally:
            lifecycle.release_lock(self.paths)
            if self.report["archived"]:
                lock = os.path.join(pathsmod.repo_records(self.paths.engine_home, self.paths.repo),
                                    self.report["archived"], os.path.basename(self.paths.lock))
                if os.path.isfile(lock) and not os.path.islink(lock):
                    os.remove(lock)

    def _steps(self, apply):
        for name, fn in zip(STEPS, (self._pr, self._remote, self._worktree, self._labels, self._summary,
                                    self._followups, self._records)):
            try:
                status, detail = fn(apply)
            except _Stop as e:
                status, detail = e.status, e.detail
            except (github.GhError, gitops.GitError, fsafe.UnsafePath, outbound.ScanError, outbound.SecretDetected,
                    OSError, ValueError) as e:
                status, detail = FAILED, f"{type(e).__name__}: {e}"[:500]
            self.report["steps"].append({"step": name, "status": status, "detail": detail})
            if status in (BLOCKED, FAILED):
                self.report["stopped_at"] = name
                return EXIT_REFUSED
        return EXIT_OK


def mark_reverted(engine_home, repo, issue, revert_pr, pr=None, now=None):
    """The `reverted` digest line after a merged engine PR was reverted by `revert_pr` (rollback.md's revert flow).
    Returns True (written) or False (it was there already)."""
    if pr is None:
        p = pathsmod.EnginePaths(engine_home, repo, issue)
        try:
            st = store.load_state(p) if os.path.lexists(p.state) else None
        except (store.CorruptFile, store.FormatMismatch):
            st = None
        pr = ((st or {}).get("github") or {}).get("pr_number")
    return digest.append(engine_home, repo, digest.rollback_line(repo, issue, digest.REVERTED, pr=pr,
                                                                 revert_pr=revert_pr, now=now))
