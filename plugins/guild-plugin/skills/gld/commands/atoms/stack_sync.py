#!/usr/bin/env python3
"""stack_sync.py — keep a sprint's PR stack reviewable after a squash/rebase merge.

Design: design/guild/09-squash-stack.md. Contract: _sprint_dag.md Section G.

When a stacked member's dependency is merged WITHOUT a merge commit, the dependency's commits are
not ancestors of the default branch, so the member's PR shows them again. Merging the default
branch into the member's branch (a new merge commit — no rebase, no force: INV3) moves the merge
base past the squash commit and the diff is the member's own work again.

That is done automatically ONLY when it needs no judgment: the member already holds the
dependency's own work (what the dependency gained after the member's cut is only clean merges of
default-branch content) and that work is still intact on the default branch, so the merge brings
in nothing but reviewed, merged content. If the dependency's work changed after the member was
cut, that is a catch-up (`stale`) and stays the human's (daily.md: never auto-catch-up a stale
base).

Usage:
  python3 stack_sync.py --tracker <n> [--check] [--install-cmd <cmd>]... [--done-cards]
  python3 stack_sync.py --epic <parent> [--check] [--install-cmd <cmd>]...
  python3 stack_sync.py --issue <n> [--check] [--install-cmd <cmd>]...

`--epic` (1.1.0 E7): the stacks of an epic's children instead of a sprint's members — the children and the sibling
each is stacked on come from `engine.py epic check --json` (read only; the engine decides which children there are),
everything after that is the same.

`--issue` (1.5.11 S): a person's own stack — Issue <n> started with `/gld dev <n> --base <PR>`; the pull request <PR>
and its branch come from `engine.py status --json` (`base`). <PR> merged → the same as a member above (`#<dep>` is
<PR>), after its last head (refs/pull/<PR>/head) is merged in when the Issue's branch does not hold it yet (commits
pushed to <PR> after the last sync: `merge-parent+…`, else the member path says `stale`). <PR> still open and moved on (new commits the Issue's branch does not hold) → its head is merged into the
Issue's branch (a merge commit like the sync merge: verified in a throwaway worktree, pushed without force — never a
rebase, INV3), only when the Issue's engine finished and its pull request is open, the same gates as a sync. <PR>'s
head no longer holds the commit the Issue was cut from, or a commit an earlier merge on the Issue's branch brought in
(force-pushed, rebased, reset, amended) → `diverged … parent-rewritten`.
<PR> closed without a merge → `parent-closed` (the engine stops `base-pr-closed` at its next step too).

Run from the human's checkout. Output, one line per stacked member whose dependency merged and
whose own PR is open (`--check` omits lines with nothing to act on):

  <issue> clean #<dep> none               dep merged with a merge commit; nothing to do (a draft
                                          to retarget/ready is reported as `synced`)
  <issue> stale #<dep>                    dep's own work changed after this member was cut — human
  <issue> diverged #<dep> <reason>        the dep's work is no longer intact on the default branch
                                          (reverted, re-landed without part of it) — human
  <issue> ambiguous #<dep> <reason>       cannot tell which PR/branch — human
  <issue> needs-sync #<dep> <actions>     --check only: what a sync would do (merge,retarget,ready;
                                          `held` = it will then report draft-held)
                                          (--check applies the same skipped-gates as a sync)
  <issue> synced #<dep> <actions|none>    what this call did
  <issue> draft-held #<dep> pr=<n>        brought level by a merge this script did not make, or
                                          holds a human's edited merge: the human readies it
  <issue> skipped #<dep> <reason>         not-done | branch-checked-out | head-moved
  <issue> conflict #<dep> <paths>         the merge conflicted; nothing pushed
  <issue> verify-failed #<dep> <log>      verification failed or rewrote a file; nothing pushed
  <issue> push-rejected #<dep> <log>      nothing changed on the remote
  <issue> error #<dep> <message>          anything else; the member is left as it was
  <issue> worktree-kept #<dep> <path>     extra line: the throwaway worktree was not clean
  <issue> parent-closed #<pr>             --issue only: the base pull request was closed without a merge — human
  (--issue, the base pull request open: `clean #<pr> none` = the branch holds its head; `needs-sync #<pr>
  merge-parent` (--check) / `synced #<pr> merge-parent` = its new commits are merged in; `diverged #<pr>
  parent-rewritten`, `conflict`, `verify-failed`, `push-rejected`, `skipped`, `error` as above)

With --done-cards, one more line, always last (and printed even when no member is stacked):

  done-cards <n>,<n>… | none             members whose board card belongs in Done (done_members)
  done-cards error <message>             that read failed; the sync lines above still stand

Exit: 0 (the lines carry the outcome) · 64 usage/input error · 65 GitHub/git unavailable.
"""

import sys

# Same reason as sprint_dag.py: no __pycache__ beside a plugin file updated in place.
sys.dont_write_bytecode = True

import argparse
import json
import os
import re
import subprocess
import tempfile
import time

EXIT_USAGE = 64
EXIT_ENV = 65

PLAN_OPEN = "<!-- guild:sprint:plan -->"
PLAN_CLOSE = "<!-- /guild:sprint:plan -->"
STACK_MARKER = "<!-- guild:sprint:stack -->"
TRAILER = "Guild-Sync"
BASE_TRAILER = "Guild-Sync-Base"

# init.md:163's contract for a stored command: no substitution, chaining, redirection or newline
# (tests/stack_sync_test.sh pins this character class).
_METACHAR = re.compile(r"\$\(|`|&&|\|\||[|;<>&\n]")
_ROW = re.compile(r"^\|[^|]*\|\s*#(\d+)[^|]*\|([^|]*)\|", re.M)


class EnvError(Exception):
    pass


def die(msg, code=EXIT_USAGE):
    sys.stderr.write("stack_sync: %s\n" % msg)
    raise SystemExit(code)


def run(args, cwd=None):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True)


def git(cwd, *args):
    return run(["git", "-C", cwd] + list(args))


def git_out(cwd, *args):
    p = git(cwd, *args)
    if p.returncode != 0:
        raise EnvError("git %s: %s" % (" ".join(args[:2]), (p.stderr or p.stdout).strip()[:200]))
    return p.stdout.strip()


def gh_json(args):
    p = run(["gh"] + args)
    if p.returncode != 0:
        raise EnvError("gh %s: %s" % (" ".join(args[:2]), p.stderr.strip()[:200]))
    try:
        return json.loads(p.stdout or "null")
    except ValueError:
        raise EnvError("gh %s returned non-JSON" % " ".join(args[:2]))


def is_ancestor(cwd, a, b):
    rc = git(cwd, "merge-base", "--is-ancestor", a, b).returncode
    if rc not in (0, 1):
        raise EnvError("merge-base --is-ancestor %s %s failed" % (a[:12], b[:12]))
    return rc == 0


def has_commit(cwd, sha):
    return git(cwd, "cat-file", "-e", sha + "^{commit}").returncode == 0


# ─────────────────────────────────────────────────────────────────────────────
# Inputs
# ─────────────────────────────────────────────────────────────────────────────

def parse_members(body):
    """Member table (the immutable plan block) -> [(issue, base_dep or None)] in table order.

    The `base 의존` column is the linearized value — the only edge source at run time
    (_sprint_dag.md Section B). Columns are positional, so a localized header does not matter.
    """
    start = body.find(PLAN_OPEN)
    end = body.find(PLAN_CLOSE, start + 1)
    if start < 0 or end < 0:
        die("tracker body has no %s … %s block" % (PLAN_OPEN, PLAN_CLOSE))
    out = []
    for m in _ROW.finditer(body[start:end]):
        dep = re.search(r"#(\d+)", m.group(2))
        out.append((int(m.group(1)), int(dep.group(1)) if dep else None))
    if not out:
        die("member table in the tracker body has no rows")
    return out


def members_from_check(rep):
    """1.1.0 E7: `engine.py epic check --json` -> [(child, the sibling it is stacked on or None)] in the epic's
    order — the same shape as parse_members."""
    if not isinstance(rep, dict) or not isinstance(rep.get("children"), list):
        die("epic check gave no children list")
    out = []
    for c in rep["children"]:
        n, on = c.get("issue"), c.get("stacked_on")
        if not isinstance(n, int) or (on is not None and not isinstance(on, int)):
            die("epic check: a child row without numbers")
        out.append((n, on))
    if not out:
        die("the epic has no children")
    return out


def epic_members(repo, parent):
    p = run([sys.executable, "-I", "-B", ENGINE, "epic", "check", "--repo", repo, "--issue", str(parent), "--json"])
    try:
        rep = json.loads(p.stdout)
    except ValueError:
        raise EnvError("engine.py epic check: %s" % (p.stdout or p.stderr).strip()[:200])
    return members_from_check(rep)


def same_repo(ref, repo):
    """A closing reference of THIS repository (0.98.3 W8). A ref that carries `repository` and
    names another repo (owner/name, case-insensitive) is not; a ref without `repository` is kept
    (the pre-0.98.3 behaviour — gh's real responses always carry it)."""
    other = ref.get("repository") if isinstance(ref, dict) else None
    if not isinstance(other, dict) or not repo:
        return True
    name = "%s/%s" % (((other.get("owner") or {}).get("login") or ""), other.get("name") or "")
    return name.lower() == repo.lower()


def prs_by_issue(prs_raw, members, repo=None):
    """issue -> [pr]. Same attribution as the run supervisor's refresh_dag_input:
    same-repository closingIssuesReferences first, else a unique issue-number token in the head
    branch. `repo` is this repository's `owner/name` (`ctx["repo"]`)."""
    nums = set(members)
    out = {}
    for pr in prs_raw or []:
        state = "MERGED" if pr.get("mergedAt") else str(pr.get("state", "")).upper()
        if state not in ("MERGED", "OPEN", "CLOSED"):
            continue
        pr = dict(pr, state=state)
        issues = [int(r["number"]) for r in (pr.get("closingIssuesReferences") or [])
                  if same_repo(r, repo)]
        if not issues:
            head = pr.get("headRefName") or ""
            issues = [n for n in nums if re.search(r"(?<!\d)%d(?!\d)" % n, head)]
            if len(issues) != 1:
                continue
        for n in issues:
            if n in nums:
                out.setdefault(n, []).append(pr)
    return out


def single(prs, state, key):
    """The one PR in `state`, or (None, reason). Two with different `key` values is ambiguity,
    which this module refuses to guess (the same rule as sprint_dag.py's dep-pr-ambiguous)."""
    hits = [p for p in prs if p["state"] == state]
    if not hits:
        return None, None
    vals = set(key(p) for p in hits)
    if len(vals) > 1:
        return None, "%d-%s-prs" % (len(hits), state.lower())
    return hits[0], None


def pick_dep_pr(top, merged, m_head):
    """The dependency's merged PR this member was built on. Two MERGED PRs (a revert + re-land,
    a hotfix that also says `Closes #N`) are not ambiguity — both landed (sprint_dag.py's
    resolve_base makes the same call). Prefer those whose head the member contains, then the
    latest merge; a member containing none of them classifies as stale, which is the truth."""
    if len(merged) == 1:
        return merged[0]
    for p in merged:
        if p.get("headRefOid"):
            ensure_commit(top, p["headRefOid"], p["number"])
    anc = [p for p in merged if p.get("headRefOid") and is_ancestor(top, p["headRefOid"], m_head)]
    return sorted(anc or merged, key=lambda p: p.get("mergedAt") or "")[-1]


DECIDED_JQ = ('{state, labels: [.labels[].name], decided: ([.comments[].body | '
              'select(contains("<!-- guild:closed-as-decided -->"))] | length)}')


def done_members(ctx, members, prs):
    """Members whose board card belongs in `Done`: a MERGED PR is attributed to this member and
    the Issue is closed as `COMPLETED`. The PR attribution is `prs_by_issue`'s, the same one the
    run supervisor's P5 (`board_sweep_merged`) moves cards by; the Issue half makes this a
    subset of P5's cards, never a superset.

    ⚠ Both halves, not either. MERGED alone also matches a stacked PR merged into its base
    branch: that does not close the Issue, and the work is not on the default branch yet.
    ⚠ `stateReason`, not `state`. `CLOSED` also matches an Issue the human closed as not planned
    or as a duplicate — and the MERGED half can still hold for it (a stacked PR merged into a
    base that was then abandoned, or a branch name that merely contains the number). A merged
    closing PR sets `COMPLETED`; so does a human closing it as done by hand — and then the human
    has said it is done, which is what the `Done` column means.

    0.98.7 Z6 — the second way a member lands: **closed as decided** (the engine's answer). No
    PR is attributed to it in ANY state, and one read tells the rest: `CLOSED` · a
    `<!-- guild:closed-as-decided -->` comment — and the engine's own state says so too (it writes no
    `guild:done` label) → Done, whatever the `stateReason` (a decision not to do the work is closed
    `not planned` and still finished). ⚠ One JSON from `issue view --json comments`: a
    `gh api --paginate --jq` count prints one number PER PAGE and `gh_json` would fail on it."""
    out = []
    for n in members:
        if not prs.get(n):
            # ⚠ Per member: every PR-less member is read here (most are just not started), so one
            # failed read must not turn the whole line into `done-cards error` — that member is
            # skipped (not Done), the rest are still judged.
            try:
                got = gh_json(["issue", "view", str(n), "-R", ctx["repo"], "--json",
                               "state,labels,comments", "--jq", DECIDED_JQ]) or {}
            except EnvError as exc:
                print("stack_sync: #%d closed-as-decided read failed — skipped: %s" % (n, exc),
                      file=sys.stderr)
                continue
            if not isinstance(got, dict):
                continue
            if (str(got.get("state", "")).upper() == "CLOSED"
                    and isinstance(got.get("decided"), int) and got["decided"] >= 1):
                rep = engine_status(ctx, n)
                if engine_done(rep) and rep.get("closed"):
                    out.append(n)
            continue
        if not any(p["state"] == "MERGED" for p in prs.get(n, [])):
            continue
        st = gh_json(["issue", "view", str(n), "-R", ctx["repo"], "--json", "state,stateReason"]) or {}
        if (str(st.get("state", "")).upper() == "CLOSED"
                and str(st.get("stateReason") or "").upper() == "COMPLETED"):
            out.append(n)
    return out


def report_done(ctx, members, prs):
    """The `done-cards` line. A failed read is a line, not an exit code: the sync above it has
    already pushed, and the board is a view (03-sprint-board.md D1) — it must not turn a
    finished sync into a failure."""
    try:
        done = done_members(ctx, [n for n, _ in members], prs)
    except EnvError as exc:
        print("done-cards error %s" % exc)
        return 0
    print("done-cards %s" % (",".join(str(n) for n in done) or "none"))
    return 0


# ─────────────────────────────────────────────────────────────────────────────
# The engine's facts about a member (its state.json, on this machine)
# ─────────────────────────────────────────────────────────────────────────────

ENGINE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                      "engine", "engine.py")


def engine_status(ctx, issue):
    """`engine.py status --json` of one member, or None when it cannot be read. Its exit code is the
    member's own (10, 11 = stopped), so only the JSON counts."""
    cache = ctx.setdefault("engine", {})
    if issue not in cache:
        p = run([sys.executable, "-I", "-B", ENGINE, "status", "--repo", ctx["repo"], "--issue", str(issue), "--json"])
        try:
            rep = json.loads(p.stdout)
        except ValueError:
            rep = None
        cache[issue] = rep if isinstance(rep, dict) else None
    return cache[issue]


def engine_done(rep):
    """No stop, no running engine, every step done (or skipped). No state on this machine → False."""
    if not rep or not rep.get("state") or rep.get("stop") or rep.get("running") or not rep.get("steps"):
        return False
    return all(s.get("status") in ("done", "skipped") for s in rep["steps"])


def own_worktree(rep, path):
    """`path` is the engine's kept worktree of this member. It is never touched here: the sync pushes to
    the remote and leaves the local branch; `resume --pr-review` fast-forwards it later."""
    own = ((rep or {}).get("state") or {}).get("worktree")
    return bool(own) and os.path.realpath(own) == os.path.realpath(path)


def merge_oid(pr):
    return (pr.get("mergeCommit") or {}).get("oid") or ""


def load_verify_cmds(top):
    """config.commands test · lint · typecheck (each a string, an array of steps, or null)
    -> (commands, None) or ([], reason).

    ⚠ A reason, not an exit. It used to `die` before the tracker was even read, so a repo with
    no verification command could not run `sync` at all — not even where nothing needs a merge
    (a merge-commit repo, or no stack) and the only job left was `--done-cards`. The refusal
    now lands where it matters: a member whose sync would push a merge (`member_outcome`)."""
    path = os.path.join(top, ".claude", "guild", "harness.json")
    try:
        with open(path, encoding="utf-8") as fh:
            cmds = (json.load(fh) or {}).get("commands") or {}
    except (OSError, ValueError) as exc:
        return [], "cannot read %s (%s)" % (path, exc)
    out = []
    for key in ("test", "lint", "typecheck"):
        v = cmds.get(key)
        for c in (v if isinstance(v, list) else [v]):
            if isinstance(c, str) and c.strip():
                out.append(c)
    if not out:
        # Pushing an unverified merge is the one thing this script must not do quietly.
        return [], "config.commands has no test/lint/typecheck command — refusing to sync unverified"
    for c in out:
        if _METACHAR.search(c):
            return [], "config.commands value %r contains shell metacharacters (init.md:163)" % c
    return out, None


def check_simple(cmds, what):
    for c in cmds:
        if not c.strip():
            die("%s must not be empty" % what)
        if _METACHAR.search(c):
            die("%s %r contains shell metacharacters (init.md:163)" % (what, c))


# ─────────────────────────────────────────────────────────────────────────────
# Classification (shared by --check and apply)
# ─────────────────────────────────────────────────────────────────────────────

def ensure_commit(top, sha, pr_number):
    """GitHub keeps every PR head under refs/pull/<n>/head, even after the branch is deleted."""
    if not has_commit(top, sha):
        git(top, "fetch", "--quiet", "origin", "refs/pull/%d/head" % pr_number)
        if not has_commit(top, sha):
            raise EnvError("head %s of PR #%d not available locally or from refs/pull"
                           % (sha[:12], pr_number))


def clean_merge(top, sha, onto):
    """True for an unedited, conflict-free two-parent merge whose second parent is already in
    `onto`, with exactly the tree git itself produces. Our own sync merge and GitHub's "Update
    branch" are such merges — they bring `onto`'s content and change nothing else. A merge whose
    result was edited (a conflict resolution), an octopus, or one bringing in another branch is
    not."""
    parents = git_out(top, "show", "-s", "--format=%P", sha).split()
    if len(parents) != 2 or not is_ancestor(top, parents[1], onto):
        return False
    want = git_out(top, "rev-parse", sha + "^{tree}")
    if merge_tree(top, parents[0], parents[1]) == want:
        return True
    # Our own sync merge was built against a recorded cut point (sync_tree), which git's natural
    # base cannot reproduce after a squash. Re-derive it from that base — only a base inside the
    # first parent's history counts, so a typed trailer cannot whitelist arbitrary content.
    base = git_out(top, "show", "-s", "--format=%(trailers:key=" + BASE_TRAILER + ",valueonly)",
                   sha).strip()
    if not re.match(r"\A[0-9a-f]{40}\Z", base) or not is_ancestor(top, base, parents[0]):
        return False
    p = git(top, "merge-tree", "--write-tree", "--merge-base=" + base, parents[0], parents[1])
    return p.returncode == 0 and p.stdout.split()[:1] == [want]


def merge_tree(top, a, b):
    """Tree of a clean merge of a and b, or None (conflict, or git < 2.38 — be strict)."""
    p = git(top, "merge-tree", "--write-tree", a, b)
    return p.stdout.split()[0] if p.returncode == 0 and p.stdout.split() else None


def sync_tree(top, cut, m_head, ref_default):
    """-> (tree, conflicted paths). The sync merge, computed with the member's CUT POINT on the
    dependency as the merge base. After a squash, git's own merge base is the default branch as
    it was before the dependency landed, so every file the dependency added or touched and the
    member then edited is an add/add or overlapping-hunk conflict — the common stack shape.
    Against the cut point, "ours" is exactly the member's own work and "theirs" is what the
    default branch did since (the squashed dependency included), so the result is the default
    branch plus the member's work. Needs git >= 2.40 (`--merge-base`)."""
    p = git(top, "merge-tree", "--write-tree", "--name-only", "--no-messages",
            "--merge-base=" + cut, m_head, ref_default)
    lines = p.stdout.split("\n")
    if p.returncode == 0 and lines[0].strip():
        return lines[0].strip(), []
    if p.returncode == 1 and lines[0].strip():
        return None, sorted(set(l for l in lines[1:] if l.strip()))
    raise EnvError("git merge-tree --merge-base failed (git >= 2.40 required): %s"
                   % (p.stderr.strip() or p.stdout.strip())[:160])


def cut_point(top, h_d, m_head):
    """Where the member was cut off the dependency: the single merge base, or — with several —
    the newest commit on the dependency's own first-parent line that the member contains. Not
    git's pick among several: once both merged the default branch (the member directly, the
    dependency via "Update branch"), git may pick a default-branch commit — a default-branch commit makes the cut-point merge re-add what
    the member deleted from the dependency's files, or conflict on what it edited."""
    bases = git_out(top, "merge-base", "--all", h_d, m_head).split()
    if len(bases) == 1:
        return bases[0]
    for sha in git_out(top, "rev-list", "--first-parent", h_d).split():
        if is_ancestor(top, sha, m_head):
            return sha
    raise EnvError("member shares no commit with the dependency's own line")


def classify(top, default, dep_pr, m_head):
    """-> (status, detail). See design/guild/09-squash-stack.md §3."""
    h_d, s = dep_pr.get("headRefOid") or "", merge_oid(dep_pr)
    if not h_d or not s:
        return "ambiguous", "dep-pr-without-head-or-merge-commit"
    if dep_pr.get("baseRefName") != default:
        # Merged into another branch (out of order). Merging the default branch would not bring
        # its squash commit in, so "sync" would mean nothing — the human sorts out the order.
        return "ambiguous", "dep-merged-into-%s" % dep_pr.get("baseRefName")
    ensure_commit(top, h_d, dep_pr["number"])
    ref_default = "refs/remotes/origin/" + default
    if not has_commit(top, s) or not is_ancestor(top, s, ref_default):
        raise EnvError("merge commit %s of PR #%d is not on origin/%s (force-pushed?)"
                       % (s[:12], dep_pr["number"], default))
    if is_ancestor(top, s, m_head):
        return "synced", None
    # The dependency's own line of work after the member's cut (first parents only — what a
    # merge brought in through its second parent is not the dependency's own work). Anything
    # but clean merges of default-branch content means it changed after the member was cut —
    # also when it then landed with a merge commit.
    for sha in git_out(top, "rev-list", "--first-parent", h_d, "^" + m_head).split():
        if not clean_merge(top, sha, ref_default):
            return "stale", None
    if is_ancestor(top, h_d, ref_default):
        return "clean", None
    # The dependency's work must still be on the default branch: re-applying ALL of it (from
    # where it last met the default branch — right for squash, multi-commit and rebase merges)
    # must change nothing. A revert, or a re-land by another PR that dropped part of it, changes
    # something: the member was built on work the default branch no longer has. A conflict
    # proves nothing (later work legitimately edited those lines) — sync_tree and verification
    # then decide.
    base = git_out(top, "merge-base", h_d, ref_default)
    p = git(top, "merge-tree", "--write-tree", "--name-only", "--no-messages",
            "--merge-base=" + base, ref_default, h_d)
    lines = [l for l in p.stdout.split("\n") if l.strip()]
    if p.returncode not in (0, 1) or not lines:
        raise EnvError("git merge-tree --merge-base failed (git >= 2.40 required): %s"
                       % (p.stderr.strip() or p.stdout.strip())[:160])
    # A conflicted path proves nothing — later work may have edited those lines legitimately —
    # but it must not hide the rest: any OTHER path the re-apply would change is missing work.
    changed = git_out(top, "diff-tree", "-r", "--name-only", "--no-commit-id",
                      ref_default + "^{tree}", lines[0]).split("\n")
    if set(c for c in changed if c) - set(lines[1:]):
        return "diverged", "dep-not-intact-on-" + default
    tree, conflicts = sync_tree(top, cut_point(top, h_d, m_head), m_head, ref_default)
    if conflicts:
        return "conflict", ",".join(conflicts[:5]) + (",…" if len(conflicts) > 5 else "")
    return "needs-sync", None


def foreign_merge(top, m_head, h_d, ref_default):
    """A merge in the member's own range that is not a clean merge of the dependency or the
    default branch — a human's catch-up with a conflict edit. Its result never went through
    our verification or the auditor, so the draft is the human's to ready (`draft-held`; so is
    a draft brought level by any merge this script did not make — plan_actions)."""
    for sha in git_out(top, "rev-list", "--merges", m_head, "^" + h_d, "^" + ref_default).split():
        if not (clean_merge(top, sha, h_d) or clean_merge(top, sha, ref_default)):
            return True
    return False


def guild_synced(top, m_head, dep):
    """Did one of OUR merges bring the dependency in? Only then may a draft be marked ready —
    a human's own catch-up merge has not been re-verified (daily.md: re-enter /gld dev)."""
    log = git_out(top, "log", "--merges", "--format=%(trailers:key=" + TRAILER + ",valueonly)",
                  m_head)
    return any(l.strip() == "#%d" % dep for l in log.splitlines())


# ─────────────────────────────────────────────────────────────────────────────
# Apply
# ─────────────────────────────────────────────────────────────────────────────

def checked_out_branches(top):
    """branch -> the worktree path holding it."""
    held, path = {}, None
    for l in git_out(top, "worktree", "list", "--porcelain").splitlines():
        if l.startswith("worktree "):
            path = l[len("worktree "):]
        elif l.startswith("branch refs/heads/"):
            held[l[len("branch refs/heads/"):]] = path
    return held


def container_dir(top, tracker):
    """run.md's container: <repo-parent>/.gld-<repo-basename>-sprint-<tracker>, else $TMPDIR.
    Inside it, the run's `worktree prune` rule counts our worktree as its own."""
    name = ".gld-%s-sprint-%s" % (os.path.basename(top), tracker)
    for base in (os.path.dirname(top), tempfile.gettempdir()):
        path = os.path.join(base, name)
        try:
            os.makedirs(path, exist_ok=True)
            return path
        except OSError:
            continue
    raise EnvError("no writable container directory for %s" % name)


def rmdir_quiet(path):
    try:
        os.rmdir(path)
    except OSError:
        pass


def run_logged(cmds, cwd, log):
    with open(log, "a", encoding="utf-8") as fh:
        for c in cmds:
            fh.write("$ %s\n" % c)
            fh.flush()
            # bash -c, like the supervisor's `eval`: globs/$VAR/~ expand; chaining was refused
            # above by the same character class.
            p = subprocess.run(["bash", "-c", c], cwd=cwd, stdout=fh, stderr=subprocess.STDOUT)
            if p.returncode != 0:
                fh.write("exit %d\n" % p.returncode)
                return False
    return True


def merge_verify_push(ctx, issue, dep, branch, m_head, h_d):
    """Commit the sync merge (parents: the member's head and origin/<default>; tree: sync_tree),
    then verify it in a throwaway detached worktree and push it. -> (None, None) on success,
    else (status, detail). A merge commit like any other — never --force, never rebase (INV3)."""
    top, default = ctx["top"], ctx["default"]
    ref_default = "refs/remotes/origin/" + default
    cut = cut_point(top, h_d, m_head)
    tree, conflicts = sync_tree(top, cut, m_head, ref_default)
    if conflicts:
        return "conflict", ",".join(conflicts[:5]) + (",…" if len(conflicts) > 5 else "")
    msg = ("Merge %s into %s\n\n#%d landed on %s without a merge commit; this brings its squashed "
           "form in so the PR shows only #%d's own changes (gld sprint sync, %s).\n\n"
           "%s: #%d\n%s: %s\n" % (default, branch, dep, default, issue, ctx.get("what") or "tracker #" + ctx["tracker"],
                                   TRAILER, dep, BASE_TRAILER, cut))
    return commit_verify_push(ctx, issue, dep, branch, tree, [m_head, ref_default], msg)


def merge_parent_verify_push(ctx, issue, dep, branch, m_head, p_head, p_branch):
    """1.5.11 S (--issue, the base pull request #<dep> open): merge its head `p_head` into the Issue's branch — git's
    own merge of the two (the parent was not squashed: its commits are the Issue's base), committed, verified and
    pushed exactly like the sync merge. -> (None, None) or (status, detail)."""
    top = ctx["top"]
    p = git(top, "merge-tree", "--write-tree", "--name-only", "--no-messages", m_head, p_head)
    lines = p.stdout.split("\n")
    if p.returncode == 1 and lines[0].strip():
        conflicts = sorted(set(l for l in lines[1:] if l.strip()))
        return "conflict", ",".join(conflicts[:5]) + (",…" if len(conflicts) > 5 else "")
    if p.returncode != 0 or not lines[0].strip():
        raise EnvError("git merge-tree failed (git >= 2.38 required): %s" % (p.stderr.strip() or p.stdout.strip())[:160])
    msg = ("Merge %s into %s\n\nPull request #%d (the base of #%d) moved on; this brings its new commits in so #%d "
           "is built on what #%d is now (gld sprint sync, %s).\n\n%s: #%d\n"
           % (p_branch, branch, dep, issue, issue, dep, ctx.get("what") or "issue #%d" % issue, TRAILER, dep))
    return commit_verify_push(ctx, issue, dep, branch, lines[0].strip(), [m_head, p_head], msg)


def commit_verify_push(ctx, issue, dep, branch, tree, parents, msg):
    """commit-tree `tree` with `parents` and `msg`, verify the commit in a throwaway detached worktree, push it to
    `branch` (no force) and fast-forward the local branch when nobody holds it. -> (None, None) or (status, detail)."""
    top = ctx["top"]
    argv = ["git", "-C", top, "commit-tree", tree]
    for parent in parents:
        argv += ["-p", parent]
    p = subprocess.run(argv, input=msg, capture_output=True, text=True)
    if p.returncode != 0:
        return "error", "commit-tree failed: %s" % p.stderr.strip()[:200]
    new = p.stdout.strip()
    wt = os.path.join(container_dir(top, ctx["tracker"]), "sync-%d" % issue)
    log = os.path.join(ctx["logdir"], "sync-%d-%s.log" % (issue, time.strftime("%Y%m%d-%H%M%S")))
    listed = git_out(top, "worktree", "list", "--porcelain").splitlines()
    if "worktree " + os.path.realpath(wt) in listed or "worktree " + wt in listed:
        if git(top, "worktree", "remove", wt).returncode != 0:      # a crashed earlier sync
            return "error", "leftover worktree %s is not clean — inspect and remove it" % wt
    elif os.path.exists(wt):
        return "error", "%s exists but is not a registered worktree — remove it" % wt
    if git(top, "worktree", "add", "--quiet", "--detach", wt, new).returncode != 0:
        rmdir_quiet(os.path.dirname(wt))
        return "error", "worktree add failed at %s" % wt
    try:
        os.makedirs(ctx["logdir"], exist_ok=True)
        if not run_logged(ctx["install"] + ctx["verify"], wt, log):
            return "verify-failed", log
        # What was verified must be what is pushed: a step that rewrote a tracked file (a
        # formatter run as lint, a lockfile refresh) verified a different tree.
        if git_out(wt, "status", "--porcelain", "--untracked-files=no"):
            return "verify-failed", "verification changed tracked files — %s" % log
        p = git(wt, "push", "origin", new + ":refs/heads/" + branch)
        if p.returncode != 0:
            with open(log, "a", encoding="utf-8") as fh:
                fh.write("$ git push origin %s:refs/heads/%s\n%s%s" % (new[:12], branch, p.stdout, p.stderr))
            return "push-rejected", log
        # Advance the local branch too (fast-forward only), or a later `/gld dev` re-entry would
        # push from the pre-sync tip. ⚠ Re-check NOW: install/verify took minutes, and moving a
        # branch someone checked out meanwhile would stage a reversal in their index.
        old = git(top, "rev-parse", "--verify", "--quiet", "refs/heads/" + branch).stdout.strip()
        if old and branch not in checked_out_branches(top) and is_ancestor(top, old, new):
            git(top, "update-ref", "refs/heads/" + branch, new, old)
        return None, None
    finally:
        # Our own throwaway checkout: drop what install/verify left (coverage, junit, deps) so the
        # removal below needs no --force. Tracked changes were refused above, never cleaned here.
        git(wt, "clean", "-fdxq")
        if git(top, "worktree", "remove", wt).returncode != 0:          # never --force
            ctx["notes"].append("%d worktree-kept #%d %s" % (issue, dep, wt))
        rmdir_quiet(os.path.dirname(wt))           # the container, only if nothing else is in it


def sync_member(ctx, issue, dep, m_pr, branch, m_head, h_d, actions):
    """merge (+verify +push), then retarget, then ready — in that order, so a PR is never
    marked ready on a diff that has not been fixed. -> (status, detail)."""
    done = []
    if "merge" in actions:
        status, detail = merge_verify_push(ctx, issue, dep, branch, m_head, h_d)
        if status:
            return status, detail
        done.append("merge")
    for action, cmd in (("retarget", ["edit", str(m_pr["number"]), "--base", ctx["default"]]),
                        ("ready", ["ready", str(m_pr["number"])])):
        if action not in actions:
            continue
        p = run(["gh", "pr"] + cmd + ["-R", ctx["repo"]])
        if p.returncode != 0:
            return "error", "%s failed after %s: %s" % (
                action, "+".join(done) or "no change", p.stderr.strip()[:160])
        done.append(action)
    return "synced", "+".join(done) or "none"


def plan_actions(ctx, status, dep, m_pr, m_head, h_d):
    """-> (actions, held). `held`: a Guild stack draft this script must NOT ready — the
    dependency came in through someone else's merge (a human catch-up after `stale`), which has
    not been through our verification. The human readies it after `/gld dev <n>`."""
    actions, held = [], False
    if status == "needs-sync":
        actions.append("merge")
    if m_pr.get("baseRefName") != ctx["default"]:
        actions.append("retarget")
    if m_pr.get("isDraft"):
        body = gh_json(["pr", "view", str(m_pr["number"]), "-R", ctx["repo"], "--json", "body"])
        if STACK_MARKER in ((body or {}).get("body") or ""):
            ref_default = "refs/remotes/origin/" + ctx["default"]
            ours = status in ("needs-sync", "clean") or guild_synced(ctx["top"], m_head, dep)
            if ours and not foreign_merge(ctx["top"], m_head, h_d, ref_default):
                actions.append("ready")
            else:
                held = True
    return actions, held


def window_gap(prs, limit, member_nums):
    """The 0.98.1 completeness rule: the window is complete when it is shorter than `limit` or
    its smallest PR number is below the smallest member (one number counter; a PR is created
    after the Issue it closes; same-repo refs). Incomplete -> (window minimum, smallest member);
    complete -> None."""
    if not isinstance(prs, list) or not member_nums or len(prs) < limit:
        return None
    nums = [p["number"] for p in prs
            if isinstance(p, dict) and isinstance(p.get("number"), int)]
    if not nums or min(nums) < min(member_nums):
        return None
    return min(nums), min(member_nums)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tracker")
    ap.add_argument("--epic", help="1.1.0: an epic's children instead of a sprint's members")
    ap.add_argument("--issue", help="1.5.11: one Issue a person stacked with /gld dev <n> --base <PR>")
    ap.add_argument("--check", action="store_true", help="classify only; change nothing")
    ap.add_argument("--install-cmd", action="append", default=[])
    ap.add_argument("--done-cards", action="store_true",
                    help="also print which members' board cards belong in Done")
    args = ap.parse_args(argv)
    given = [k for k in ("tracker", "epic", "issue") if getattr(args, k) is not None]
    if len(given) != 1:
        die("give exactly one of --tracker, --epic and --issue")
    what = getattr(args, given[0])
    if not re.match(r"\A[0-9]+\Z", what):
        die("--%s must be digits only, got %r" % (given[0], what))
    if args.tracker is None and args.done_cards:
        die("--done-cards goes with --tracker only (an epic or one Issue has no board column of its own)")
    if not args.check and os.environ.get("GLD_UNATTENDED") == "1":
        die("refusing to push unattended — sync runs after a human merge (sprint/sync.md)")
    check_simple(args.install_cmd, "--install-cmd")
    if args.issue is not None:
        return issue_main(args)

    try:
        top = git_out(os.getcwd(), "rev-parse", "--show-toplevel")
        info = gh_json(["repo", "view", "--json", "nameWithOwner,defaultBranchRef"])
        repo, default = info["nameWithOwner"], info["defaultBranchRef"]["name"]
        key = args.tracker if args.tracker is not None else "epic-" + args.epic
        ctx = {"top": top, "repo": repo, "default": default, "tracker": key,
               "what": "tracker #" + args.tracker if args.tracker is not None else "epic #" + args.epic,
               "install": args.install_cmd, "notes": [],
               "logdir": os.path.join(top, ".claude", "guild", ".sprint-logs", key)}
        ctx["verify"], ctx["verify_err"] = load_verify_cmds(top)

        if args.epic is not None:
            members = epic_members(repo, args.epic)
        else:
            tracker = gh_json(["issue", "view", args.tracker, "-R", repo, "--json", "body,labels"])
            if "guild:sprint" not in [l["name"] for l in tracker.get("labels") or []]:
                die("#%s is not a sprint tracking Issue (no guild:sprint label)" % args.tracker)
            members = parse_members(tracker.get("body") or "")
        member_nums = [n for n, _ in members]
        pr_list = ["pr", "list", "-R", repo, "--state", "all", "--json",
                   "number,headRefName,headRefOid,baseRefName,state,"
                   "mergedAt,isDraft,mergeCommit,closingIssuesReferences"]
        raw = gh_json(pr_list + ["--limit", "200"])
        gap = window_gap(raw, 200, member_nums)
        if gap:
            # One run, so no cache: 200 → 1000 once. A failed wide read keeps the 200 result.
            try:
                wide = gh_json(pr_list + ["--limit", "1000"])
            except EnvError:
                wide = None
            if isinstance(wide, list):
                raw, gap = wide, window_gap(wide, 1000, member_nums)
        if gap:
            # BEFORE the work verdict and unconditionally: an empty `work` returns below
            # without ever printing a note. Not a member line — readers keep it out of theirs.
            print("window-incomplete %d %d" % gap)
            sys.stdout.flush()
        prs = prs_by_issue(raw, member_nums, ctx["repo"])

        work = []          # (issue, dep, member PR, dep's merged PRs, status, detail)
        for issue, dep in members:
            if dep is None:
                continue
            merged = [p for p in prs.get(dep, []) if p["state"] == "MERGED"]
            if not merged:
                continue                                  # dep not merged yet — still stacked
            m_pr, why = single(prs.get(issue, []), "OPEN", lambda p: p.get("headRefName"))
            if why:
                work.append((issue, dep, None, None, "ambiguous", why))
            elif m_pr is not None:
                work.append((issue, dep, m_pr, merged, None, None))
        if not work:
            return report_done(ctx, members, prs) if args.done_cards else 0

        refspecs = ["+refs/heads/%s:refs/remotes/origin/%s" % (default, default)]
        refspecs += ["+refs/heads/{0}:refs/remotes/origin/{0}".format(w[2]["headRefName"])
                     for w in work if w[3]]
        p = git(top, "fetch", "--quiet", "origin", *refspecs)
        if p.returncode != 0:
            raise EnvError("fetch failed: %s" % p.stderr.strip()[:200])
    except EnvError as exc:
        die(str(exc), EXIT_ENV)

    for issue, dep, m_pr, merged, status, detail in work:
        try:
            if merged:
                status, detail = member_outcome(ctx, args.check, issue, dep, m_pr, merged)
        except EnvError as exc:
            status, detail = "error", str(exc)
        if not (args.check and (status == "clean" and not detail or detail == "none")):
            print("%d %s #%d%s" % (issue, status, dep, " " + detail if detail else ""))
        for note in ctx["notes"]:
            print(note)
        del ctx["notes"][:]
        sys.stdout.flush()
    return report_done(ctx, members, prs) if args.done_cards else 0


# ─────────────────────────────────────────────────────────────────────────────
# 1.5.11 S: --issue — a person's own stack (/gld dev <n> --base <PR>)
# ─────────────────────────────────────────────────────────────────────────────

PR_FIELDS = "number,state,headRefName,headRefOid,baseRefName,mergedAt,isDraft,mergeCommit"


def pr_view(repo, number):
    """`gh pr view` of one pull request, its state MERGED when it has a merge time (as prs_by_issue reads it)."""
    pr = gh_json(["pr", "view", str(number), "-R", repo, "--json", PR_FIELDS])
    if not isinstance(pr, dict) or pr.get("number") != number:
        raise EnvError("gh pr view %d: no pull request in the answer" % number)
    state = "MERGED" if pr.get("mergedAt") else str(pr.get("state", "")).upper()
    return dict(pr, state=state)


def issue_base(rep, issue):
    """(the base pull request number, the commit the Issue was cut from) of `engine.py status --json`; die without a
    person's stack."""
    base = (rep or {}).get("base") or {}
    if not isinstance(base.get("pr"), int):
        die("#%d has no base pull request in its engine records on this machine — it was not started with "
            "/gld dev %d --base <PR> here (a sprint's or an epic's stack: --tracker / --epic)" % (issue, issue))
    return base["pr"], base.get("sha") or ""


def issue_main(args):
    issue = int(args.issue)
    try:
        top = git_out(os.getcwd(), "rev-parse", "--show-toplevel")
        info = gh_json(["repo", "view", "--json", "nameWithOwner,defaultBranchRef"])
        repo, default = info["nameWithOwner"], info["defaultBranchRef"]["name"]
        key = "issue-%d" % issue
        ctx = {"top": top, "repo": repo, "default": default, "tracker": key, "what": "issue #%d" % issue,
               "install": args.install_cmd, "notes": [],
               "logdir": os.path.join(top, ".claude", "guild", ".sprint-logs", key)}
        ctx["verify"], ctx["verify_err"] = load_verify_cmds(top)
        rep = engine_status(ctx, issue)
        dep, cut = issue_base(rep, issue)
        mine = (rep.get("pr") or {}).get("number")
        if not isinstance(mine, int):
            print("%d skipped #%d not-done" % (issue, dep))       # no pull request of the Issue yet: nothing to sync
            return 0
        parent, m_pr = pr_view(repo, dep), pr_view(repo, mine)
        if m_pr["state"] != "OPEN":
            if not args.check:
                print("%d clean #%d none" % (issue, dep))
            return 0
        if parent["state"] == "CLOSED":
            print("%d parent-closed #%d" % (issue, dep))
            return 0
        refspecs = ["+refs/heads/{0}:refs/remotes/origin/{0}".format(b)
                    for b in (default, m_pr["headRefName"]) + ((parent["headRefName"],) if parent["state"] == "OPEN"
                                                               else ())]
        p = git(top, "fetch", "--quiet", "origin", *refspecs)
        if p.returncode != 0:
            raise EnvError("fetch failed: %s" % p.stderr.strip()[:200])
    except EnvError as exc:
        die(str(exc), EXIT_ENV)
    try:
        if parent["state"] == "MERGED":
            status, detail = merged_catch_up(ctx, args.check, issue, dep, m_pr, parent, cut)
            if status is None or status == "synced":
                caught = detail
                status, detail = member_outcome(ctx, args.check, issue, dep, m_pr, [parent])
                if caught and status in ("synced", "clean", "draft-held"):
                    status = "synced" if status == "clean" else status
                    detail = caught + ("+" + detail if detail and detail != "none" else "")
        else:
            status, detail = parent_outcome(ctx, args.check, issue, dep, m_pr, parent, cut)
    except EnvError as exc:
        status, detail = "error", str(exc)
    if not (args.check and (status == "clean" and not detail or detail == "none")):
        print("%d %s #%d%s" % (issue, status, dep, " " + detail if detail else ""))
    for note in ctx["notes"]:
        print(note)
    return 0


def sync_gates(ctx, issue, branch, m_head, m_pr, merge):
    """The gates a sync passes before it changes anything (also in --check, so `daily` does not promise a sync that
    will refuse): the engine finished here and the Issue waits for nobody, the branch is not checked out by someone
    else, nobody pushed since the PR was read, and a merge has its verification commands. -> None or (status,
    detail)."""
    top = ctx["top"]
    labels = gh_json(["issue", "view", str(issue), "-R", ctx["repo"], "--json", "labels"])
    names = [l["name"] for l in (labels or {}).get("labels") or []]
    rep = engine_status(ctx, issue)
    if not engine_done(rep) or not rep.get("pr") or "guild:needs-human" in names:
        return "skipped", "not-done"
    holder = checked_out_branches(top).get(branch)
    if holder and not own_worktree(rep, holder):
        return "skipped", "branch-checked-out " + holder
    if m_head != m_pr.get("headRefOid"):
        return "skipped", "head-moved"
    if merge and ctx["verify_err"]:
        return "error", ctx["verify_err"]
    return None


def parent_rewritten(top, cut, m_head, p_head):
    """The parent's line no longer holds what the Issue took from it: the commit it was cut from, or a parent of any
    merge on the Issue branch's first-parent line since then (an earlier sync's parent head, the engine's rerun merge
    of the base) — the parent was force-pushed, reset or rebased since. A merge would bring the old and the new form of
    the same work (or keep work the parent dropped as the Issue's own diff) — a person sorts it out, never a rebase
    here. A person's own merge of another branch into the Issue branch reads as rewritten too (the safe side)."""
    if not cut:
        return False
    if not has_commit(top, cut) or not is_ancestor(top, cut, p_head):
        return True
    merges = git_out(top, "rev-list", "--first-parent", "--merges", "--parents", "%s..%s" % (cut, m_head))
    return any(not is_ancestor(top, other, p_head)
               for line in merges.splitlines() for other in line.split()[2:])


def merged_catch_up(ctx, check, issue, dep, m_pr, parent, cut):
    """--issue, the base pull request #<dep> merged with commits the Issue never took in (review fixes pushed after the
    last sync): its last head is merged in first (merge-parent, the head read from refs/pull/<dep>/head), so the member
    path finds the Issue on the head that was merged — else it says `stale`. -> (None, None) nothing to catch up,
    ("synced", "merge-parent") caught up (m_pr's head is the pushed merge), or (status, detail) to stop on."""
    top = ctx["top"]
    h = parent.get("headRefOid")
    if not h:
        return None, None
    branch = m_pr["headRefName"]
    m_head = git_out(top, "rev-parse", "refs/remotes/origin/" + branch)
    ensure_commit(top, h, dep)
    if is_ancestor(top, h, m_head):
        return None, None
    if parent_rewritten(top, cut, m_head, h):
        return "diverged", "parent-rewritten"
    gate = sync_gates(ctx, issue, branch, m_head, m_pr, True)
    if gate:
        return gate
    if check:
        return "needs-sync", "merge-parent"
    status, detail = merge_parent_verify_push(ctx, issue, dep, branch, m_head, h, parent["headRefName"])
    if status:
        return status, detail
    p = git(top, "fetch", "--quiet", "origin", "+refs/heads/{0}:refs/remotes/origin/{0}".format(branch))
    if p.returncode != 0:
        raise EnvError("fetch failed: %s" % p.stderr.strip()[:200])
    m_pr["headRefOid"] = git_out(top, "rev-parse", "refs/remotes/origin/" + branch)
    return "synced", "merge-parent"


def parent_outcome(ctx, check, issue, dep, m_pr, parent, cut):
    """--issue, the base pull request #<dep> open: (status, detail)."""
    top = ctx["top"]
    branch = m_pr["headRefName"]
    m_head = git_out(top, "rev-parse", "refs/remotes/origin/" + branch)
    p_head = git_out(top, "rev-parse", "refs/remotes/origin/" + parent["headRefName"])
    if parent_rewritten(top, cut, m_head, p_head):     # before "clean": a parent reset to an older head is contained
        return "diverged", "parent-rewritten"
    if is_ancestor(top, p_head, m_head):
        return "clean", "none"
    gate = sync_gates(ctx, issue, branch, m_head, m_pr, True)
    if gate:
        return gate
    if check:
        return "needs-sync", "merge-parent"
    status, detail = merge_parent_verify_push(ctx, issue, dep, branch, m_head, p_head, parent["headRefName"])
    if status:
        return status, detail
    return "synced", "merge-parent"


def member_outcome(ctx, check, issue, dep, m_pr, merged):
    top = ctx["top"]
    branch = m_pr["headRefName"]
    m_head = git_out(top, "rev-parse", "refs/remotes/origin/" + branch)
    dep_pr = pick_dep_pr(top, merged, m_head)
    status, detail = classify(top, ctx["default"], dep_pr, m_head)
    if status not in ("clean", "needs-sync", "synced"):
        return status, detail
    actions, held = plan_actions(ctx, status, dep, m_pr, m_head, dep_pr["headRefOid"])
    if actions:
        # Same gates in --check: `daily` must not send the human to a sync that will refuse.
        gate = sync_gates(ctx, issue, branch, m_head, m_pr, "merge" in actions)
        if gate:
            return gate
        if check:
            # `held`: the sync will push but leave the draft to the human — say so now.
            return "needs-sync", ",".join(actions + (["held"] if held else []))
        status, detail = sync_member(ctx, issue, dep, m_pr, branch, m_head,
                                     dep_pr["headRefOid"], actions)
        if status != "synced":
            return status, detail
    if held:
        return "draft-held", "pr=%d" % m_pr["number"]
    return ("synced", detail) if actions else (status, "none")


if __name__ == "__main__":
    sys.exit(main())
