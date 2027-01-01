"""The flow's work after its pull requests open — 1.5.6 G7 (v156/flow-aftercare-design.md; features.flow-aftercare,
requires flow, off by default; the user's decision of 12-22: the flow only, no resident program, three kinds of
unattended GitHub writes).

While the flow supervisor runs, `tick` looks at the pull requests of the flow's items (flow.json `items[].pr`, the ones
not settled in the ledger; AFTERCARE_PRS_MAX a tick, the longest unseen first, AFTERCARE_READS_MAX reads) and does
exactly three kinds of writes:

  ① a merged pull request that is the Issue's Guild PR (head gld/<N> of this repository) whose Issue GitHub left open,
     AFTERCARE_CLOSE_GRACE_S after the merge, the Issue open and not reopened (state_reason `reopened` = a person's) and
     not closed by the flow before: the Issue is closed (completed) and one engine comment says why (§3);
  ② the merged pull request's Issue closed (by the flow, GitHub or a person; never a reopened one): guild:ready,
     guild:needs-human and the Issue's step labels (its state.json steps) are taken off — no other label (§4);
  ③ notifications (codes.AftercareKind, §5): one flow tracker comment per tick with every new one and one desktop
     notification (macOS osascript, local; its failure changes nothing). 1.5.13 D (user decision 01-01, X7): one of
     the flow's items parked prerequisite-wait longer than PREREQUISITE_WAIT_NOTICE_S (7 days, from its stop's `at` —
     a look again keeps it) is said once (`long-prerequisite-wait`, key = the Issue and that `at`); nothing expires it
     and the engine lifts nothing: a person answers the plan gate, or waits on.

1.5.9 W (features.worktree-cleanup, worktrees.py): with that switch on too, a pull request seen merged or closed without
a merge has its Issue's worktree `.gld-<repo>-<N>` removed (local only — worktrees.remove's safeguards: no change git
would lose, no engine on the Issue, the engine's own path and branch, no commit GitHub does not have; the branch
`gld/<N>` stays). The PR's record keeps what happened (`worktree`: removed / gone / kept and why); a worktree kept for
commits GitHub does not have is said (`worktree-kept`). Kept for a reason that may pass (an engine runs on the Issue, a
git failure) it is looked at again at the next ticks; at most AFTERCARE_WORKTREES_MAX a tick.

Never: a push, a merge, a retarget, a branch deletion, a pull request comment, a review's text copied.

Reads: `pulls/<P>`; open — github.pr_review_items (reviews, review comments, conversation comments past the watermarks)
and the head's check runs and combined status (until its CI is judged); merged — github.issue_status. A stop waiting
for a person is read from the flow's local records only. Every call goes through github.Gh (READ / REPEATABLE / DELETE
retried on a hiccup — github.RETRY_WAITS_S; a comment POST looks before it tries again). A rate limit or a refusal of a
read stops the tick; a write refused is tried again at the next ticks up to AFTERCARE_WRITE_TRIES, then given up and
notified (`write-failed`). Nothing here raises into the flow but the ledger that does not read (Unreadable).

The ledger: records/<o>/<r>/flow/aftercare.json (schemas/flow-aftercare) — written whole each tick.
"""

import calendar
import os
import subprocess
import sys
import time

from . import codes, defaults, fsafe, github, outbound, paths as pathsmod, store

SWITCH = "flow-aftercare"
LEDGER_NAME = "aftercare.json"
SCHEMA = "flow-aftercare"
COMMENT_IDS_MAX = 50
K, A = codes.AftercareKind, codes.AftercareAction
RK = codes.PrReviewKind
WA, WW = codes.WorktreeAction, codes.WorktreeWhy
P = defaults.LABEL_PREFIX
CLEANED = (P + defaults.READY_LABEL_NAME, P + defaults.NEEDS_HUMAN_LABEL_NAME)
"""§4: the labels always taken off a merged Guild PR's closed Issue (with its step labels)."""
KEPT = frozenset(P + n for n in (defaults.DONE_LABEL_NAME, defaults.MAINT_LABEL_NAME, defaults.IRREVERSIBLE_LABEL_NAME,
                                 defaults.FOLLOWUP_LABEL_NAME, defaults.SECURITY_LABEL_NAME, defaults.HEALTH_LABEL_NAME,
                                 defaults.PROPOSAL_LABEL_NAME, defaults.WATCH_LABEL_NAME, defaults.CHILD_LABEL_NAME,
                                 defaults.EPIC_LABEL_NAME, defaults.TRIAGE_LABEL_NAME, defaults.NEXT_SPRINT_LABEL_NAME,
                                 defaults.BACKLOG_LABEL_NAME, defaults.FLOW_LABEL_NAME))
"""§4: never taken off, even when a step of the Issue had the same name."""
CI_FAILED_RUNS = frozenset({"failure", "timed_out", "startup_failure", "action_required"})
CI_FAILED_STATUSES = frozenset({"failure", "error"})
ENDED_ACTIONS = frozenset({A.GITHUB_CLOSED.value, A.CLOSED.value})


class Unreadable(Exception):
    """The ledger is there and does not read — the flow's after-the-PR work is off for this run (never overwritten)."""


class _Stop(Exception):
    """This tick stops here (the read budget, a rate limit, a refused read) — the ledger is still written."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class _Reads:
    """A github.Gh whose GET calls are counted and refused past `limit` (_Stop reads-max). Writes go through as they
    are; every other attribute is the Gh's (retry_waits, sleep, plugin_root — github's helpers ask them)."""

    def __init__(self, gh, limit):
        self._gh, self.limit, self.count = gh, limit, 0

    def __getattr__(self, name):
        return getattr(self._gh, name)

    def api(self, method, path, fields=None, paginate=False):
        if str(method).upper() == "GET":
            if self.count >= self.limit:
                raise _Stop("reads-max")
            self.count += 1
        return self._gh.api(method, path, fields, paginate=paginate)


def ledger_path(fp):
    """records/<o>/<r>/flow/aftercare.json of FlowPaths `fp`."""
    return os.path.join(fp.dir, LEDGER_NAME)


def empty(repo, tracker):
    return {"format": defaults.FORMAT, "repo": repo, "tracker": tracker, "last_tick": None, "ticks": 0, "prs": {},
            "notified": [], "pending": [], "recent": [], "counts": {k: 0 for k in K.values()},
            "done": dict({a: 0 for a in A.values()}, labels_removed=0, worktrees_removed=0), "errors": [],
            "desktop_failed": 0}


def _posted(led, cid):
    """1.5.6: keep the id of a comment aftercare posted (the next post's `known`; the newest COMMENT_IDS_MAX)."""
    if isinstance(cid, int) and cid > 0:
        led["comment_ids"] = (list(led.get("comment_ids") or ()) + [cid])[-COMMENT_IDS_MAX:]


def load(fp):
    """The ledger, or None when there is none. Unreadable when it is there and does not read (§8)."""
    try:
        return store.read_record(fp, ledger_path(fp), SCHEMA)
    except (store.CorruptFile, store.FormatMismatch, ValueError, OSError, fsafe.UnsafePath) as e:
        raise Unreadable(f"{LEDGER_NAME}: {e}") from None


def save(fp, led):
    fsafe.make_dirs(fp.dir, root=store._root(fp))
    return store.write_record(fp, ledger_path(fp), led, SCHEMA)


def _epoch(ts):
    try:
        return calendar.timegm(time.strptime(str(ts)[:19], "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return None


def error_code(e):
    """A short code of a failed GitHub call (the ledger's and the comment's — never the error text)."""
    if isinstance(e, (outbound.ScanError, outbound.SecretDetected)):
        return "scan-refused"
    text = str(getattr(e, "stderr", "") or e)
    low = text.lower()
    if "rate limit" in low or "http 429" in low or "abuse detection" in low:
        return "rate-limited"
    if "HTTP 403" in text:
        return "forbidden"
    if "HTTP 401" in text or "bad credentials" in low or "gh auth login" in low:
        return "unauthorized"
    if "HTTP 404" in text:
        return "not-found"
    if "HTTP 422" in text:
        return "unprocessable"
    if github.transient(e):
        return "github-unavailable"
    return "gh-error"


STOP_TICK = frozenset({"rate-limited", "forbidden", "unauthorized"})
"""A read that fails with one of these stops the tick (the next ones would fail the same way)."""


# --- the pull requests of the flow's items ---------------------------------------------------------------------------

def watched(items, led, now):
    """[(issue, pr)] of the flow's item rows with a pull request that the ledger has not settled — the ones it never saw
    only when their row ended within AFTERCARE_MAX_AGE_DAYS (§2) — the longest unseen first, then by number."""
    floor = now - defaults.AFTERCARE_MAX_AGE_DAYS * 86400
    got = {}
    for r in items or ():
        pr, issue = r.get("pr"), r.get("issue")
        if isinstance(pr, bool) or not isinstance(pr, int) or pr <= 0 or not isinstance(issue, int):
            continue
        rec = led["prs"].get(str(pr))
        if rec is not None:
            if not rec["settled"]:
                got[pr] = issue
            continue
        ended = _epoch(r.get("ended"))
        if ended is not None and ended >= floor:
            got[pr] = issue
    order = sorted(got, key=lambda pr: (led["prs"].get(str(pr), {}).get("checked_at") or "", pr))
    return [(got[pr], pr) for pr in order]


def new_record(issue, pr, now):
    return {"issue": issue, "pr": pr, "state": None, "base": None, "merged_at": None, "head_sha": None,
            "first_seen": store.now_ts(now), "checked_at": None, "settled": False, "issue_action": None,
            "labels_removed": [], "labels_done": False, "tries": {"close": 0, "labels": 0},
            "seen": {k: None for k in RK.values()}, "ci_sha": None, "ci": None}


def note(kind, *, issue=None, pr=None, key, n=None, sha=None, action=None, what=None, code=None, stop=None):
    return {"key": key, "kind": kind.value if isinstance(kind, K) else kind, "issue": issue, "pr": pr, "n": n,
            "sha": sha, "action": action, "what": what, "code": code, "stop": stop, "tries": 0}


class _Tick:
    def __init__(self, gh, fp, led, items, now, home):
        self.gh, self.r = gh, _Reads(gh, defaults.AFTERCARE_READS_MAX)     # writes through gh: never cut by the cap
        self.fp, self.led, self.items, self.now, self.home = fp, led, items, now, home
        self.notes, self.checked, self.merged, self.closed, self.labels, self.errors = [], [], [], [], {}, []
        self.wt_removed, self.wt_kept = [], {}

    def error(self, code, what, pr=None):
        self.errors.append(code)
        self.led["errors"] = (self.led["errors"] + [{"at": store.now_ts(self.now), "code": code, "pr": pr,
                                                      "what": what}])[-10:]

    def add(self, n):
        known = {x["key"] for x in self.led["pending"]} | set(self.led["notified"]) | {x["key"] for x in self.notes}
        if n["key"] not in known:
            self.notes.append(n)

    def read(self, fn, *args, pr=None):
        """fn(reader, *args) — a GhError becomes the PR's read error (None), or stops the tick (STOP_TICK)."""
        try:
            return fn(self.r, *args)
        except github.GhError as e:
            code = error_code(e)
            self.error(code, "read", pr)
            if code in STOP_TICK:
                raise _Stop(code) from None
            return None

    # -- one pull request --
    def one(self, issue, pr):
        rec = self.led["prs"].setdefault(str(pr), new_record(issue, pr, self.now))
        row = self.read(lambda g: g.api("GET", g.path("pulls", pr)), pr=pr)
        if not isinstance(row, dict) or row.get("number") != pr or row.get("state") not in ("open", "closed"):
            if row is not None:
                self.error("unexpected-answer", "read", pr)
            return
        self.checked.append(pr)
        rec["checked_at"] = store.now_ts(self.now)
        head = row.get("head") if isinstance(row.get("head"), dict) else {}
        sha = head.get("sha") if isinstance(head.get("sha"), str) and len(head.get("sha")) in (40, 64) else None
        rec["head_sha"] = sha.lower() if sha else None
        base = row.get("base") if isinstance(row.get("base"), dict) else {}
        rec["base"] = str(base.get("ref") or "")[:255] or None
        if row["state"] == "open":
            rec["state"] = "open"
            self.reviews(rec)
            self.ci(rec)
            return
        merged = row.get("merged_at") if isinstance(row.get("merged_at"), str) else None
        if merged is None:
            rec.update(state="closed", settled=True, issue_action=A.CLOSED_UNMERGED.value)
            self.led["done"][A.CLOSED_UNMERGED.value] += 1
            return
        rec.update(state="merged", merged_at=store.now_ts(_epoch(merged)) if _epoch(merged) is not None else None)
        repo = ((head.get("repo") or {}).get("full_name") or "") if isinstance(head.get("repo"), dict) else ""
        if head.get("ref") != f"gld/{issue}" or repo.lower() != self.r.repo.lower():
            self.decide(rec, A.NOT_GUILD_PR)
            return
        at = _epoch(rec["merged_at"])
        if rec["issue_action"] is None and (at is None or self.now - at < defaults.AFTERCARE_CLOSE_GRACE_S):
            return                                              # §3-3: GitHub's own close may still come
        self.merged_issue(rec)

    def decide(self, rec, action):
        """The Issue's outcome of a merged pull request — said once (`merged`), counted once."""
        rec["issue_action"] = action.value
        self.led["done"][action.value] += 1
        if action in (A.NOT_GUILD_PR, A.REOPENED_LEFT):
            rec["settled"] = True
        self.merged.append(rec["pr"])
        self.add(note(K.MERGED, issue=rec["issue"], pr=rec["pr"], key=f"merged:{rec['pr']}", action=action.value))

    def merged_issue(self, rec):
        """§3 / §4 for a merged Guild PR after the grace: close the Issue when GitHub did not, then its labels."""
        issue, pr = rec["issue"], rec["pr"]
        st = self.read(github.issue_status, issue, pr=pr)
        if st is None:
            return
        if rec["issue_action"] is None:
            if st["state"] == "closed":
                self.decide(rec, A.GITHUB_CLOSED)
            elif st["state_reason"] == "reopened":
                self.decide(rec, A.REOPENED_LEFT)
                return
            elif not self.close(rec):
                return
        elif st["state"] == "open":
            rec["settled"] = True                     # §3-6: closed (by the flow, GitHub or a person), opened again by a
            return                                    # person before its labels came off — left alone
        if rec["issue_action"] in ENDED_ACTIONS:
            self.clean(rec, st["labels"])

    def close(self, rec):
        issue, pr = rec["issue"], rec["pr"]
        try:
            github.close_followup(self.gh, issue, "completed")
        except (github.GhError, ValueError, outbound.ScanError, outbound.SecretDetected) as e:
            code = error_code(e) if not isinstance(e, ValueError) else "refused"
            self.error(code, "close", pr)
            rec["tries"]["close"] += 1
            if rec["tries"]["close"] >= defaults.AFTERCARE_WRITE_TRIES:
                self.decide(rec, A.CLOSE_FAILED)
                rec["settled"] = True
                self.add(note(K.WRITE_FAILED, issue=issue, pr=pr, key=f"failed:{pr}:close", what="close", code=code))
            return False
        self.closed.append(issue)
        self.decide(rec, A.CLOSED)
        try:
            _posted(self.led, github.post_comment(self.gh, issue, close_text(rec), marker=defaults.AFTERCARE_MARKER_NAME,
                                                  known=list(self.led.get("comment_ids") or ())))
        except (github.GhError, outbound.ScanError, outbound.SecretDetected) as e:
            self.error(error_code(e), "comment", pr)
        return True

    def step_labels(self, issue):
        """§4: guild:<id> of the Issue's state.json steps (no record: the stable stage names but done)."""
        try:
            st = store.load_state(pathsmod.EnginePaths(self.home, self.r.repo, issue))
        except (store.CorruptFile, store.FormatMismatch, ValueError, OSError, fsafe.UnsafePath):
            st = None
        ids = [s.get("id") for s in (st or {}).get("steps") or () if isinstance(s, dict)]
        if not ids:
            ids = [n for n in defaults.STABLE_STAGE_LABELS if n != defaults.DONE_LABEL_NAME]
        return {(P + i).lower() for i in ids if isinstance(i, str) and i}

    def clean(self, rec, labels):
        if rec["labels_done"]:
            rec["settled"] = True
            return
        issue, pr = rec["issue"], rec["pr"]
        take = ({x.lower() for x in CLEANED} | self.step_labels(issue)) - {x.lower() for x in KEPT}
        names = [n for n in labels if n.strip().lower() in take and n not in rec["labels_removed"]]
        failed = None
        for name in names:
            try:
                github.remove_label(self.gh, issue, name)
            except (github.GhError, ValueError) as e:
                failed = error_code(e) if not isinstance(e, ValueError) else "refused"
                self.error(failed, "labels", pr)
                break
            rec["labels_removed"].append(name)
            self.led["done"]["labels_removed"] += 1
            self.labels.setdefault(str(issue), []).append(name)
        if failed is None:
            rec["labels_done"], rec["settled"] = True, True
            return
        rec["tries"]["labels"] += 1
        if rec["tries"]["labels"] >= defaults.AFTERCARE_WRITE_TRIES:
            rec["labels_done"], rec["settled"] = True, True
            self.add(note(K.WRITE_FAILED, issue=issue, pr=pr, key=f"failed:{pr}:labels", what="labels", code=failed))

    def reviews(self, rec):
        """New collaborator review items past the watermarks: CHANGES_REQUESTED reviews → changes-requested, the rest
        (an empty approval left out) → review-comment; the watermarks move only when all three lists were read."""
        pr = rec["pr"]
        items = self.read(github.pr_review_items, pr, rec["seen"], pr=pr)
        if items is None:
            return
        rec["seen"] = github.pr_review_watermarks(items, rec["seen"])
        asks = [i for i in items if i["kind"] == RK.REVIEW.value and i["state"] == "CHANGES_REQUESTED"]
        rest = [i for i in items if i not in asks
                and not (i["kind"] == RK.REVIEW.value and i["state"] == "APPROVED" and not (i["body"] or "").strip())]
        if asks:
            self.add(note(K.CHANGES_REQUESTED, issue=rec["issue"], pr=pr, n=len(asks),
                          key=f"changes:{pr}:{asks[-1]['id']}"))
        if rest:
            self.add(note(K.REVIEW_COMMENT, issue=rec["issue"], pr=pr, n=len(rest), key=f"comments:{pr}:{rest[-1]['id']}"))

    def ci(self, rec):
        """The head's check runs and combined status, until judged for that sha: a failure → ci-failed (once a sha),
        everything completed and none failed → passed (not read again), else read again at the next tick."""
        sha, pr = rec["head_sha"], rec["pr"]
        if sha is None or (rec["ci_sha"] == sha and rec["ci"] in ("failed", "passed")):
            return
        runs = self.read(lambda g: g.api("GET", g.path("commits", sha, "check-runs?per_page=100")), pr=pr)
        status = self.read(lambda g: g.api("GET", g.path("commits", sha, "status")), pr=pr)
        if not isinstance(runs, dict) or not isinstance(status, dict):
            return
        rows = [x for x in runs.get("check_runs") or () if isinstance(x, dict)]
        statuses = [x for x in status.get("statuses") or () if isinstance(x, dict)]
        failed = (sum(1 for x in rows if x.get("conclusion") in CI_FAILED_RUNS)
                  + sum(1 for x in statuses if x.get("state") in CI_FAILED_STATUSES))
        if failed:
            rec["ci_sha"], rec["ci"] = sha, "failed"
            self.add(note(K.CI_FAILED, issue=rec["issue"], pr=pr, n=failed, sha=sha, key=f"ci:{pr}:{sha}"))
        elif ((rows or statuses) and all(x.get("status") == "completed" for x in rows)
              and (not statuses or status.get("state") == "success")):
            rec["ci_sha"], rec["ci"] = sha, "passed"                # nothing pending, nothing failed: not read again

    # -- 1.5.9 W: the ended pull requests' Issue worktrees (features.worktree-cleanup; local only) --
    def worktrees(self, remove, checkout, environ):
        """`remove` (worktrees.after_pr — the flow's, which imports it: this module stays below lifecycle) for the
        Issue of each pull request seen merged or closed whose worktree is not settled (no `worktree` yet, or kept for
        a reason in codes.WORKTREE_RETRY) — never for a merged PR that is not the Issue's Guild PR — at most
        AFTERCARE_WORKTREES_MAX a tick, the longest unseen first."""
        todo = [r for r in self.led["prs"].values() if r["state"] in ("merged", "closed")
                and (r.get("worktree") is None or (r["worktree"]["action"] == WA.KEPT.value
                                                   and r["worktree"]["why"] in codes.WORKTREE_RETRY))]
        todo.sort(key=lambda r: ((r.get("worktree") or {}).get("at") or "", r["pr"]))
        for rec in todo[:defaults.AFTERCARE_WORKTREES_MAX]:
            self.worktree(rec, remove, checkout, environ)

    def worktree(self, rec, remove, checkout, environ):
        issue, pr = rec["issue"], rec["pr"]
        tries = int((rec.get("worktree") or {}).get("tries") or 0) + 1
        if rec["issue_action"] == A.NOT_GUILD_PR.value:
            row = {"action": WA.KEPT.value, "why": WW.NOT_GUILD_PR.value, "detail": None}
        else:
            try:
                row = remove(self.home, self.r.repo, issue, pr, rec["head_sha"], checkout, environ)
            except Exception as e:  # noqa: BLE001 — a removal never stops the tick (kept, tried again)
                row = {"action": WA.KEPT.value, "why": WW.GIT_FAILED.value, "detail": f"{type(e).__name__}: {e}"[:300]}
        if row["why"] == WW.GIT_FAILED.value and tries >= defaults.AFTERCARE_WRITE_TRIES:
            row = dict(row, why=WW.GIT_FAILED_GIVEN_UP.value)
        rec["worktree"] = {"action": row["action"], "why": row["why"], "at": store.now_ts(self.now), "tries": tries,
                           "detail": str(row["detail"])[:300] if row.get("detail") else None}
        if row["action"] == WA.REMOVED.value:
            self.led["done"]["worktrees_removed"] = self.led["done"].get("worktrees_removed", 0) + 1
            self.wt_removed.append(issue)
        elif row["action"] == WA.KEPT.value:
            self.wt_kept[str(issue)] = row["why"]
            if row["why"] == WW.UNPUSHED.value:
                self.add(note(K.WORKTREE_KEPT, issue=issue, pr=pr, key=f"worktree:{pr}", code=row["why"]))

    def long_wait(self, issue, r, stop):
        """1.5.13 D (X7): a prerequisite-wait that began PREREQUISITE_WAIT_NOTICE_S ago or more — said once a wait."""
        at = _epoch(stop.get("at"))
        if at is None or self.now - at < defaults.PREREQUISITE_WAIT_NOTICE_S:
            return
        self.add(note(K.LONG_PREREQUISITE_WAIT, issue=issue, key=f"{LONG_WAIT_KEY}{issue}:{stop.get('at')}",
                      pr=r.get("pr") if isinstance(r.get("pr"), int) and not isinstance(r.get("pr"), bool) else None,
                      n=int((self.now - at) // 86400), stop=codes.StopReason.PREREQUISITE_WAIT.value))

    # -- the flow's stops waiting for a person (local records only) --
    def human(self):
        last = {}
        for r in self.items or ():
            if isinstance(r.get("issue"), int):
                last[r["issue"]] = r
        for issue, r in sorted(last.items()):
            if r.get("outcome") != codes.MemberOutcome.STOPPED.value:
                continue
            try:
                st = store.load_state(pathsmod.EnginePaths(self.home, self.r.repo, issue))
            except (store.CorruptFile, store.FormatMismatch, ValueError, OSError, fsafe.UnsafePath):
                continue
            stop = (st or {}).get("stop") or {}
            if stop.get("reason") == codes.StopReason.PREREQUISITE_WAIT.value:
                self.long_wait(issue, r, stop)       # 1.5.13 D (X7)
            if not codes.waits_for_person(stop):      # 1.5.7 P5: a prerequisite-wait asks nobody
                continue
            self.add(note(K.HUMAN_WAIT, issue=issue, pr=r.get("pr") if isinstance(r.get("pr"), int) else None,
                          key=f"human:{issue}:{stop.get('at')}", stop=str(stop.get("reason") or "")[:40] or None))


def close_text(rec):
    """§3: the Issue comment of a close the flow made — numbers and codes."""
    return (f"**Guild (gld) flow — after the pull request**\n\nPR #{rec['pr']} was merged into `{rec['base'] or '?'}` "
            f"and GitHub did not close this Issue, so the flow closed it as completed (`features.flow-aftercare`). "
            "Reopen it to keep it open — the flow does not close it again.\n")


ACTION_WORDS = {A.CLOSED.value: "the flow closed the Issue (GitHub did not)", A.GITHUB_CLOSED.value: "Issue closed",
                A.REOPENED_LEFT.value: "the Issue was reopened by a person — left open",
                A.NOT_GUILD_PR.value: "not the Issue's Guild PR — nothing done",
                A.CLOSE_FAILED.value: "the Issue could not be closed — a person closes it"}


def line(n):
    """One notification as a line of the tracker comment."""
    pr, issue = n["pr"], n["issue"]
    if n["kind"] == K.HUMAN_WAIT.value:
        return f"- waiting for a person: #{issue}" + (f" (`{n['stop']}`)" if n["stop"] else "") + f" — `/gld resume {issue}`"
    if n["kind"] == K.LONG_PREREQUISITE_WAIT.value:
        return (f"- waiting {n['n']} days for its prerequisites: #{issue} (`prerequisite-wait`) — nothing expires it; "
                f"`/gld status {issue}` names them, or answer its plan gate: `/gld resume {issue} --answer …`")
    at = f"PR #{pr} (#{issue})" if pr else f"#{issue}"
    resume = f" — `/gld resume {issue} --pr-review`"
    if n["kind"] == K.MERGED.value:
        return f"- merged: {at} — {ACTION_WORDS.get(n['action'], n['action'] or '')}"
    if n["kind"] == K.CHANGES_REQUESTED.value:
        return f"- changes requested: {at}{resume}"
    if n["kind"] == K.REVIEW_COMMENT.value:
        return f"- review comments: {at} — {n['n']} new{resume}"
    if n["kind"] == K.CI_FAILED.value:
        return f"- CI failed: {at} at `{(n['sha'] or '?')[:7]}` — {n['n']} failing"
    if n["kind"] == K.WORKTREE_KEPT.value:
        return (f"- worktree kept: {at} — its HEAD has commits GitHub does not have (`{n['code']}`); the branch "
                f"`gld/{issue}` stays — a person looks at it (`engine.py records worktrees` lists it)")
    return f"- could not {'close' if n['what'] == 'close' else 'clean the labels of'} #{issue} (`{n['code']}`) — a person does it"


SHORT = {K.MERGED.value: "merged", K.CHANGES_REQUESTED.value: "changes requested", K.REVIEW_COMMENT.value: "review",
         K.CI_FAILED.value: "CI failed", K.HUMAN_WAIT.value: "waiting", K.WRITE_FAILED.value: "could not",
         K.WORKTREE_KEPT.value: "worktree kept", K.LONG_PREREQUISITE_WAIT.value: "prerequisite 7d+"}


def comment_text(notes, at):
    """§5: the tracker comment of one tick — its time (so no two are the same text) and one line a notification."""
    shown = notes[:defaults.AFTERCARE_LINES_MAX]
    more = len(notes) - len(shown)
    return (f"**Guild (gld) flow — after the pull requests** ({at})\n\n" + "\n".join(line(n) for n in shown)
            + (f"\n- (+{more} more — `engine.py flow facts`)" if more else "") + "\n")


def desktop_text(notes):
    """The desktop notification's message: `merged #12 · CI failed #14 …` (numbers and codes, at most 200 chars)."""
    text = " · ".join(f"{SHORT.get(n['kind'], n['kind'])} #{n['pr'] or n['issue']}" for n in notes)
    return text if len(text) <= 200 else text[:199] + "…"


OSASCRIPT = "/usr/bin/osascript"
_SCRIPT = ("on run argv", "display notification (item 2 of argv) with title (item 1 of argv)", "end run")


def desktop_argv(title, message):
    """The osascript call — the texts are arguments of the script, never part of it (no quoting to break)."""
    argv = [OSASCRIPT]
    for s in _SCRIPT:
        argv += ["-e", s]
    return argv + [title, message]


def desktop_notify(title, message, environ=None):
    """A macOS notification (local; §5). False when not on macOS, no osascript, GLD_NO_DESKTOP_NOTIFY set, or it
    failed — the caller only counts it."""
    env = os.environ if environ is None else environ
    if sys.platform != "darwin" or env.get("GLD_NO_DESKTOP_NOTIFY") or not os.path.isfile(OSASCRIPT):
        return False
    try:
        p = subprocess.run(desktop_argv(title, message), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=defaults.AFTERCARE_DESKTOP_TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return p.returncode == 0


LONG_WAIT_KEY = "prerequisite:"
"""1.5.13 D (X7): the key prefix of a long-prerequisite-wait note (`prerequisite:<issue>:<the stop's at>`)."""


def keep_keys(keys):
    """The notified keys the ledger keeps: the newest AFTERCARE_NOTIFIED_MAX. 1.5.13 D (X7): the newest
    AFTERCARE_LONG_WAIT_KEYS_MAX long-prerequisite-wait keys are kept whatever came after them — such a wait lasts
    weeks, and its one notice must not come back because 200 other notes came in the meantime."""
    long_ = [k for k in keys if k.startswith(LONG_WAIT_KEY)][-defaults.AFTERCARE_LONG_WAIT_KEYS_MAX:]
    rest = [k for k in keys if not k.startswith(LONG_WAIT_KEY)]
    room = defaults.AFTERCARE_NOTIFIED_MAX - len(long_)
    return (rest[-room:] if room > 0 else []) + long_


def _deliver(t, gh, tracker, now, notify, environ):
    """Post the pending and the new notifications in one tracker comment; on success they are notified (keys kept,
    counts, recent), else each pending one's tries go up and one past AFTERCARE_WRITE_TRIES is dropped (its key kept so
    it does not come back). The desktop notification says the new ones of this tick, whatever the comment did."""
    led = t.led
    pending = led["pending"] + t.notes
    if not pending:
        return
    at = store.now_ts(now)
    try:
        _posted(led, github.post_comment(t.gh, tracker, comment_text(pending, at), marker=defaults.AFTERCARE_MARKER_NAME,
                                         known=list(led.get("comment_ids") or ())))
        ok = True
    except (github.GhError, outbound.ScanError, outbound.SecretDetected) as e:
        t.error(error_code(e), "notify")
        ok = False
    if ok:
        for n in pending:
            led["notified"].append(n["key"])
            led["counts"][n["kind"]] = led["counts"].get(n["kind"], 0) + 1     # 1.5.9: a ledger from before a kind
            led["recent"].append({"at": at, "kind": n["kind"], "issue": n["issue"], "pr": n["pr"]})
        led["pending"] = []
    else:
        keep = []
        for n in pending:
            n["tries"] += 1
            if n["tries"] >= defaults.AFTERCARE_WRITE_TRIES:
                led["notified"].append(n["key"])
            else:
                keep.append(n)
        led["pending"] = keep
    led["notified"] = keep_keys(led["notified"])
    led["recent"] = led["recent"][-10:]
    if t.notes and notify is not None:
        try:
            shown = notify(f"Guild flow · {t.r.repo}", desktop_text(t.notes), environ)
        except Exception:  # noqa: BLE001 — a desktop notification never changes the flow
            shown = False
        if not shown:
            led["desktop_failed"] += 1


def tick(gh, fp, items, *, home, now, environ=None, notify=desktop_notify, worktrees=None, checkout=None):
    """One tick (§2): the flow's pull requests (`items` = flow.json items), its stops waiting for a person, the
    notifications. Returns {log: the flow log line's data or None (nothing happened), reads, warnings: []}.
    Unreadable when the ledger does not read. 1.5.9 W: `worktrees` = worktrees.after_pr when features.worktree-cleanup
    is in effect (None: off) — the ended pull requests' Issue worktrees (`checkout`: the flow's checkout, for an Issue
    whose records name none)."""
    led = load(fp)
    if led is None:
        led = empty(fp.repo, fp.tracker)
    led["tracker"] = fp.tracker
    t = _Tick(gh, fp, led, items, now, home)
    stopped = None
    try:
        for issue, pr in watched(items, led, now)[:defaults.AFTERCARE_PRS_MAX]:
            t.one(issue, pr)
    except _Stop as e:
        stopped = e.code
        if e.code == "reads-max":
            t.errors.append("reads-max")
    if worktrees is not None:
        t.worktrees(worktrees, checkout, environ)
    t.human()
    _deliver(t, gh, fp.tracker, now, notify, environ)
    led["last_tick"], led["ticks"] = store.now_ts(now), led["ticks"] + 1
    save(fp, led)
    kinds = {}
    for n in t.notes:
        kinds[n["kind"]] = kinds.get(n["kind"], 0) + 1
    did = t.merged or t.closed or t.labels or kinds or t.errors or t.wt_removed or t.wt_kept
    log = None if not did else {"checked": t.checked, "merged": t.merged, "closed": t.closed, "labels": t.labels,
                                "notified": kinds, "errors": t.errors, "stopped": stopped, "reads": t.r.count}
    if log is not None and (t.wt_removed or t.wt_kept):
        log["worktrees"] = {"removed": t.wt_removed, "kept": t.wt_kept}
    warnings = [f"after the pull requests: stopped at `{stopped}`"] if stopped and stopped != "reads-max" else []
    return {"log": log, "reads": t.r.count, "warnings": warnings}


# --- what the flow's facts, the feed and the dashboard read (the ledger only, no GitHub) --------------------------

def facts(fp):
    """`flow facts`' aftercare block, or None without a ledger; {error} when it does not read."""
    try:
        led = load(fp)
    except Unreadable as e:
        return {"error": str(e)[:200]}
    if led is None:
        return None
    return summary(led)


def summary(led):
    """The ledger's numbers (feed FlowSummary.aftercare without `recent`)."""
    return {"last_tick": led["last_tick"], "watched": sum(1 for r in led["prs"].values() if not r["settled"]),
            "merged": sum(1 for r in led["prs"].values() if r["state"] == "merged"),
            "issues_closed": led["done"][A.CLOSED.value], "github_closed": led["done"][A.GITHUB_CLOSED.value],
            "reopened_left": led["done"][A.REOPENED_LEFT.value], "labels_removed": led["done"]["labels_removed"],
            "worktrees_removed": led["done"].get("worktrees_removed", 0),
            "notified": dict(led["counts"]), "pending": len(led["pending"]), "errors": len(led["errors"])}


def facts_lines(a):
    """The `flow facts` text lines of the aftercare block."""
    if a is None:
        return []
    if a.get("error"):
        return [f"after the PRs: ledger unreadable ({a['error']})"]
    sent = " · ".join(f"{k} {v}" for k, v in a["notified"].items() if v) or "none"
    return [f"after the PRs (last tick {a['last_tick'] or '—'}): watched {a['watched']} · merged {a['merged']} · "
            f"Issues closed by the flow {a['issues_closed']} (by GitHub {a['github_closed']}, reopened left "
            f"{a['reopened_left']}) · labels taken off {a['labels_removed']}"
            + (f" · worktrees removed {a['worktrees_removed']}" if a.get("worktrees_removed") else ""),
            f"after the PRs, notified: {sent}" + (f" · pending {a['pending']}" if a["pending"] else "")
            + (f" · errors {a['errors']}" if a["errors"] else "")]
