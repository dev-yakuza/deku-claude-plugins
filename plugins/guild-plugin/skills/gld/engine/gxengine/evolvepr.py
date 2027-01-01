"""`engine.py evolve worktree | commit | pr` — what evolve applies reaches the repository only as a pull request
(1.2.0 E5, design/guild/24-redesign/v120/plan-e-3.md §1.1 "적용은 PR", §1.2 E5).

Until 1.1.x evolve asked the human item by item and committed onto the checked-out branch with `--no-verify`. Now the
human's approval is the PR review and the merge, and the repository's own hooks run on the commit and on the push:

    evolve worktree --repo O/N --repo-dir D --run N --base B
        A fresh worktree <engine home>/evolve/<o>/<r>/run-<n>/repo on the new branch gld/evolve-<n>, made from the
        remote-tracking ref refs/remotes/origin/<B> of the main checkout D (evolve Phase 0 fetched it) the way the
        engine makes an Issue's worktree (gitops.create_issue_worktree). The checkout D itself is not touched: no
        switch, no file. Refused when run <n> is taken — a run heading `evolve #<n>` in the ledger at that base, or a
        branch gld/evolve-<n> here or on the remote (an open or closed PR of an earlier run). worktree.json beside it
        records the base, the branch, the push URL and when the run started; a second call for the same run gives the
        same worktree back. 1.2.0 E5b: the repository's worktree_prepare files (the settings at the base) are copied
        from D into it as into an Issue's worktree (basecheck.prepare_tree), only where git ignores the path there —
        the repository's hooks need them on the commit; worktree.json `prepared` names them.
    evolve apply --repo O/N --run N [--ledger] [--dry-run]
        1.2.0 E5c: writes the run's proposals into the worktree — an unattended `claude -p` session's Edit tool cannot
        write `.claude/` even when a rule allows the worktree (word_app evolve #33 stopped there). Every file entry of
        every proposal but `engine` (check.files, edits) exactly as the proposal says: `add` its whole content (none =
        a follow-up's code, not written), `edit` its `replace` in order — each `old` found exactly once — then its
        `append`, `delete` the file; then each `contribute:` line of follow-ups.md into the contribute candidates
        file. Only paths evolvesig.apply_scope allows, inside the worktree, no link followed (fsafe). A proposal is
        written whole or not at all; one written before and unchanged since (applied.json) is not written again.
        `--ledger`: appends the run folder's ledger-entry.md to the ledger (replacing what an earlier call appended)
        and runs `ledger.py where <n>` on it.
    evolve commit --repo O/N --run N [--dry-run]
        Stages everything in the worktree and checks it against the run's proposals.json before anything is
        committed: every changed path belongs to a proposal (its targets, its check files, its procedure files, the
        engine settings of a run-step) or is the ledger / contribute-candidates file — no stray file; no test, gate or
        check file deleted, losing a line it does not add back, or gaining a weakening line (evolvesig.WEAKENING —
        check-proposal's `removes` is the proposal's own word, this is the real diff); no large check code (a new file
        over LARGE_FILE_LINES lines, more than LARGE_TEST_FILES new test files in one proposal — a follow-up issue, not
        evolve's commit); the ledger entry `evolve #<n>` is in the worktree's ledger (ledger.py where). Then ONE commit
        `chore: evolve #<n> — <k> changes applied` through the repository's own hooks — a plain `git commit`
        in the worktree, never `--no-verify`, no engine hooksPath. A second call amends that one commit (hooks again).
        1.2.0 E5c: the type word follows the repository's PR title rule (the base's settings `pr_title`, the one the
        engine's Issue PRs follow — prbody.title): `chore`, or when its `pattern` refuses that, `docs`, then the
        rule's `prefix` words — the first the pattern takes. No scope: word_app's validate_pr refused
        `chore(guild): …` on PR #2178.
        Prints whether a base check is needed: the engine settings' `commands` changed.
    evolve pr --repo O/N --run N [--dry-run]
        The one commit on the base, a clean tree, and — when `commands` changed — a green base-check record of
        exactly this commit and its settings (`engine.py base-check --sha <commit>`; basecheck.read_green, never a
        word). Then a plain `git push` of the commit to gld/evolve-<n> (the repository's pre-push hook runs),
        github.create_pr (title = the commit subject; body = the proposal table, the base check, what waits for a
        green check, the follow-up issue candidates, the human's decisions, the dropped proposals, how to take one
        item out or undo the run) and every signal the applied proposals rest on — with the `resolved:` lines of
        follow-ups.md — appended to <engine home>/evolve/<o>/<r>/consumed.jsonl (`evolve signals` lists them as
        processed from then on). `--dry-run` prints the PR it would open and pushes nothing.

The run folder <engine home>/evolve/<o>/<r>/run-<n>/ is evolve's (Phase 0): proposals.json, follow-ups.md,
signals.json, rules.json are read from it; worktree.json and pr.json are written there. Exit 0 done, 1 not done (the
table or the hook's / remote's words say why — nothing was committed / pushed), 4 refused (EvolvePrError).
"""

import json
import os
import re
import subprocess
import sys

from . import basecheck, defaults, features as featuresmod, fsafe, github, gitops, globs, outbound, paths as pathsmod, \
    prbody, repoconfig, store
from . import evolvesig
from . import overrides as overridesmod                     # 1.4.0 P13: an `override` proposal
from . import methodstats                                   # 1.4.0 merge 2 H1-11: the method ledger
from . import worktrees                                     # 1.5.9 E: an ended run's worktree removed

FORMAT = 1
EVOLVE_DIR = evolvesig.EVOLVE_DIR
WORKTREE_DIR = "repo"
WORKTREE_JSON, PR_JSON = "worktree.json", "pr.json"
PROPOSALS, FOLLOW_UPS, SIGNALS, RULES = "proposals.json", "follow-ups.md", "signals.json", "rules.json"
GOALS = "goals.json"                 # 1.4.0 G1: evolve Phase 1's `goals show --json` (goal-proposals on), when there
APPLIED_JSON, LEDGER_ENTRY = "applied.json", "ledger-entry.md"     # 1.2.0 E5c: evolve apply's record and input
LEDGER_HEAD = "# Evolution Log\n\n"
CONTRIBUTE_HEAD = "# Contribute candidates (upstream-flagged flow friction — /gld contribute reads this)\n\n"
APPLY_MAX_BYTES = 8 * 1024 * 1024
BRANCH_PREFIX = "gld/evolve-"
SUBJECT = "{word}: evolve #{n} — {k} changes applied"
SUBJECT_WORDS = ("chore", "docs")    # 1.2.0 E5c: tried in order, then the pr_title rule's prefix words
# A run's commit subject, whatever its type word — `chore(guild):` of a run committed before 1.2.0 E5c too.
SUBJECT_RE = r"\A[a-z][a-z0-9-]*(?:\(guild\))?: evolve #{n} — "
LEDGER_FILES = (".claude/guild/evolution-log.md", ".claude/guild/evolution-log.archive.md")
CONTRIBUTE_FILE = ".claude/guild/overlay/contribute-candidates.md"
LEDGER_PY = os.path.join(evolvesig.SKILL_DIR, "commands", "atoms", "ledger.py")
# A run heading of the ledger (ledger.py _ANY_RUN): the number it names is taken.
RUN_HEADING = r"(?im)^ {{0,3}}##[ \t].*?\bevolve(?:[ \t]+run)?[ \t]*#{n}(?!\d)"
# 1.5.9 E: a run's own heading — no `#` before its `evolve #<n>` (`## Run — evolve #36 — redo of evolve #3` is run
# 36's, not run 3's): what clear_ended reads as "run n merged".
OWN_HEADING = r"(?im)^ {{0,3}}##[ \t][^#\n]*?\bevolve(?:[ \t]+run)?[ \t]*#{n}(?!\d)"
SIGNAL_PREFIXES = evolvesig.SIGNAL_PREFIXES      # 1.4.0 merge 3: every head evolve signals makes (its one list)
FOLLOW_UP_KINDS = ("follow-up", "decide", "dropped", "contribute", "resolved")
LARGE_FILE_LINES = 300          # a new file longer than this is a follow-up issue's code, not evolve's commit
LARGE_TEST_FILES = 1            # new test files one proposal may add
HOOK_TIMEOUT_S = 3600           # the repository's hooks (a Flutter suite) on commit / push
TAIL_LINES = 40
BODY_MAX = 60000                # GitHub keeps 65536 characters of a PR body
EXIT_NOT_DONE = 1
PROBLEM_CODES = ("stray", "weakens", "large-check", "ledger", "proposal", "override")         # 1.4.0 P13: override


class EvolvePrError(Exception):
    """Refused (exit 4): the run folder, the worktree or an input is not what this run made."""


# --- the run folder ----------------------------------------------------------------------------------------------

def run_dir(home, repo, n):
    owner, name = pathsmod.split_repo(repo)
    return os.path.join(home, EVOLVE_DIR, owner, name, f"run-{int(n)}")


def branch_of(n):
    return f"{BRANCH_PREFIX}{int(n)}"


def _read_json(path, what, required=True):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        if required:
            raise EvolvePrError(f"{what} {path} is missing") from None
        return None
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise EvolvePrError(f"{what} {path}: {e}") from None


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False, indent=1) + "\n")
    os.replace(tmp, path)


def load_meta(home, repo, n):
    """worktree.json of run n, checked against the worktree it names."""
    meta = _read_json(os.path.join(run_dir(home, repo, n), WORKTREE_JSON), "worktree.json")
    if not isinstance(meta, dict) or meta.get("format") != FORMAT or meta.get("repo") != repo or meta.get("run") != n:
        raise EvolvePrError(f"worktree.json of run {n} is not this run's ({repo})")
    wt = meta.get("worktree")
    if not isinstance(wt, str) or not os.path.isdir(wt):
        main = meta.get("main_checkout")
        main = main if isinstance(main, str) and os.path.isdir(main) else "<a checkout of the repository>"
        raise EvolvePrError(f"the worktree {wt!r} of run {n} is gone (1.5.9 E: removed after its PR ended, or by hand) "
                            f"— `engine.py evolve worktree --repo {repo} --repo-dir {main} --run {n} --base "
                            f"{meta.get('base')}` makes it again from {meta.get('branch')} (the branch stays)")
    got = _git(wt, ["rev-parse", "--abbrev-ref", "HEAD"])
    if got != meta.get("branch"):
        raise EvolvePrError(f"the worktree {wt} is on {got!r}, not {meta.get('branch')!r}")
    return meta


def base_repo(meta):
    """1.4.0 P12/P13: check-proposal's `repo` ({"switch", "read", "method", "triggers"}) of the run's base commit, read
    in its worktree — the same keys check-proposal --repo-dir gives (1.5.6 E16: `triggers`,
    features.knowledge-triggers)."""
    _rev, _sha, read, _ls = overridesmod.git_reader(meta["worktree"], meta["base_sha"])
    try:
        cfg = json.loads(read(defaults.ENGINE_SETTINGS) or "{}")
    except ValueError:
        cfg = {}
    cfg = cfg if isinstance(cfg, dict) else None
    return {"switch": overridesmod.switch_on(cfg or {}), "read": read,
            "method": featuresmod.enabled(cfg, evolvesig.METHOD_SWITCH),
            "triggers": featuresmod.enabled(cfg, evolvesig.KNOWLEDGE_TRIGGERS_SWITCH)}


def _reads_base(p):
    """1.5.6 E16: whether check-proposal needs the run's base for proposal `p` — an `override` or `method` proposal
    (1.4.0 P13), or one that writes a ⑥ facts file (its new sections' Applies lines — `fact-applies` — are checked
    when features.knowledge-triggers is on at the base)."""
    if not isinstance(p, dict):
        return False
    if p.get("kind") in ("override", evolvesig.METHOD_KIND):
        return True
    return any(isinstance(f.get("path"), str) and f["path"].startswith(evolvesig.FACTS_PREFIX)
               and f["path"].endswith(".md") and f.get("action") != "delete" for _, f in evolvesig.file_entries(p))


def load_proposals(home, repo, n, meta=None):
    """(proposals, check rows) of the run's proposals.json — check-proposal's rows, with the run's engine reads when
    they are there; 1.4.0 P13: an `override` proposal checked on the base of the run's worktree (`meta`); 1.5.6 E16:
    so is one that writes a ⑥ facts file (`fact-applies` — apply / commit / pr checked it only when a person ran
    check-proposal --repo-dir)."""
    rd = run_dir(home, repo, n)
    got = _read_json(os.path.join(rd, PROPOSALS), "proposals.json")
    props = got if isinstance(got, list) else [got]
    if not all(isinstance(p, dict) for p in props):
        raise EvolvePrError(f"{os.path.join(rd, PROPOSALS)}: not a list of proposal objects")
    sig = _read_json(os.path.join(rd, SIGNALS), "signals.json", required=False)
    rul = _read_json(os.path.join(rd, RULES), "rules.json", required=False)
    signal_ids = rules = None
    if isinstance(sig, dict) and isinstance(sig.get("signals"), list):
        processed = sig.get("processed") if isinstance(sig.get("processed"), list) else []
        signal_ids = {s.get("id") for s in sig["signals"] + processed if isinstance(s, dict)}
    if isinstance(rul, dict) and isinstance(rul.get("rules"), list):
        rules = {r["id"]: r for r in rul["rules"] if isinstance(r, dict) and isinstance(r.get("id"), str)}
    base = base_repo(meta) if meta is not None and any(_reads_base(p) for p in props) else None
    goals = _read_json(os.path.join(rd, GOALS), "goals.json", required=False)          # 1.4.0 G1
    goals = goals if isinstance(goals, dict) and goals.get("kind") == "goals" else None
    return props, evolvesig.check_proposals(props, signal_ids, rules, repo=base, goals=goals)


def read_follow_ups(home, repo, n):
    """{kind: [text]} of follow-ups.md — one line each, `follow-up:` `decide:` `dropped:` `contribute:` `resolved:`
    (a leading `- ` allowed); other lines are not read."""
    out = {k: [] for k in FOLLOW_UP_KINDS}
    try:
        with open(os.path.join(run_dir(home, repo, n), FOLLOW_UPS), encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        return out
    except (OSError, UnicodeDecodeError) as e:
        raise EvolvePrError(f"follow-ups.md: {e}") from None
    for line in lines:
        s = line.strip()
        if s.startswith(("- ", "* ")):
            s = s[2:].strip()
        kind, sep, rest = s.partition(":")
        if sep and kind in out and rest.strip():
            out[kind].append(rest.strip())
    return out


# --- git ---------------------------------------------------------------------------------------------------------

def _git(cwd, args, environ=None):
    """A reading / staging git call, hooks off (gitops._plain_git)."""
    return gitops._plain_git(cwd, args, environ)


def hook_env(environ):
    """The environment a person's own `git commit` / `git push` has: no inherited GIT_* but the identity / ssh / global
    config ones, no engine pathspec setting — the repository's hooks see what they see for a person."""
    env = {k: v for k, v in (os.environ if environ is None else environ).items()
           if not k.startswith("GIT_") or k in gitops.ENV_KEEP}
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def run_with_hooks(cwd, args, environ, timeout=HOOK_TIMEOUT_S):
    """`git <args>` in `cwd` with the repository's hooks (no `--no-verify`, no hooksPath override) → (rc, output)."""
    argv = ["git", "-c", "core.fsmonitor=false", "-c", "protocol.ext.allow=never", *args]
    try:
        p = subprocess.run(argv, cwd=cwd, env=hook_env(environ), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"git {args[0]}: the repository's hooks ran longer than {timeout}s"
    except OSError as e:
        raise EvolvePrError(f"git could not start: {e}") from None
    return p.returncode, p.stdout.decode("utf-8", "replace")


def _tail(text, n=TAIL_LINES):
    lines = [l for l in (text or "").splitlines() if l.strip()]
    return "\n".join(lines[-n:])


def blob_text(cwd, sha, path):
    """The text of `path` at `sha` exactly as committed, or None when it is not there."""
    try:
        return gitops.read_only(cwd, ["cat-file", "-p", f"{sha}:{path}"]).decode("utf-8", "replace")
    except gitops.GitError:
        return None


def number_taken(main, url, base_sha, n, environ=None):
    """Why run n is taken, or None: a ledger heading at the base, a local or remote-tracking branch, a remote branch."""
    rx = re.compile(RUN_HEADING.format(n=int(n)))
    for path in LEDGER_FILES:
        text = blob_text(main, base_sha, path)
        if text and rx.search(text):
            return f"the ledger {path} at the base already has a run `evolve #{n}`"
    branch = branch_of(n)
    for ref in (f"refs/heads/{branch}", f"refs/remotes/origin/{branch}"):
        try:
            _git(main, ["rev-parse", "--verify", "--quiet", ref], environ)
            return f"{ref} exists (an earlier run's branch)"
        except gitops.GitError:
            pass
    try:
        got = gitops._plain_git(main, ["ls-remote", "--heads", url, f"refs/heads/{branch}"], environ,
                                timeout=gitops.NETWORK_TIMEOUT_S)
    except gitops.GitError as e:
        raise EvolvePrError(f"cannot ask the remote whether {branch} exists: {e}") from None
    if got.strip():
        return f"the remote has {branch} (an open or closed PR of an earlier run)"
    return None


# --- worktree ----------------------------------------------------------------------------------------------------

def make_worktree(repo, main, n, base, home, environ=None):
    """worktree.json's object (made now, or the one this run made before)."""
    if not isinstance(n, int) or n < 1:
        raise EvolvePrError(f"run number must be ≥ 1, got {n!r}")
    rd = run_dir(home, repo, n)
    meta_path = os.path.join(rd, WORKTREE_JSON)
    main = os.path.realpath(main)
    if os.path.exists(meta_path):
        raw = _read_json(meta_path, "worktree.json")
        if (isinstance(raw, dict) and raw.get("format") == FORMAT and raw.get("repo") == repo and raw.get("run") == n
                and isinstance(raw.get("worktree"), str) and not os.path.lexists(raw["worktree"])):
            return remake_worktree(raw, repo, main, n, base, home, environ)      # 1.5.9 E
        meta = load_meta(home, repo, n)
        if not same_run_checkout(meta, main, base, environ):
            raise EvolvePrError(f"run {n} was started on {meta.get('base')!r} of {meta.get('main_checkout')} — "
                                f"not {base!r} of {main}")
        if meta.get("main_checkout") != main or not meta.get("common_dir"):
            meta = dict(meta, main_checkout=main, common_dir=run_common(meta))
            _write_json(meta_path, {k: v for k, v in meta.items() if k not in ("resumed", "remade")})
        return dict(meta, resumed=True)
    try:
        base_sha = _git(main, ["rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{base}^{{commit}}"], environ)
    except gitops.GitError:
        raise EvolvePrError(f"refs/remotes/origin/{base} is not in {main} — fetch it first "
                            f"(git fetch origin {base}:refs/remotes/origin/{base})") from None
    try:
        url = _git(main, ["remote", "get-url", "--push", "origin"], environ)
    except gitops.GitError as e:
        raise EvolvePrError(f"no remote origin in {main}: {e}") from None
    why = number_taken(main, url, base_sha, n, environ)
    if why:
        raise EvolvePrError(f"run {n} is taken: {why} — `ledger.py context` counts the evolve branches it can see; "
                            "take the next free number")
    os.makedirs(rd, exist_ok=True)
    try:
        ctx = gitops.create_issue_worktree(main, os.path.join(rd, WORKTREE_DIR), branch_of(n), base_sha,
                                           base_env=environ)
    except gitops.GitError as e:
        raise EvolvePrError(f"worktree: {e}") from None
    prepared, problem = prepare(ctx, base_sha)
    meta = {"format": FORMAT, "repo": repo, "run": n, "base": base, "base_sha": base_sha, "branch": branch_of(n),
            "worktree": ctx.work_tree, "main_checkout": main, "remote_url": ctx.remote_url,
            "common_dir": os.path.realpath(ctx.common_dir), "created_at": store.now_ts(), "prepared": prepared}
    if problem:
        meta["prepare_problem"] = problem
    _write_json(meta_path, meta)
    cleared, clear_problem = clear_ended(repo, main, n, base_sha, home, environ)       # 1.5.9 E
    return dict(meta, resumed=False, cleared=cleared, clear_problem=clear_problem)


def run_common(meta):
    """1.5.9 E: the git common dir run n's worktree belongs to — worktree.json `common_dir` (recorded since 1.5.9 E,
    and by worktrees when it removes the worktree), else the one the standing worktree's gitfile names
    (`<common>/worktrees/<name>`); None when neither can say."""
    got = meta.get("common_dir")
    if isinstance(got, str) and os.path.isabs(got):
        return os.path.realpath(got)
    wt = meta.get("worktree")
    if not isinstance(wt, str) or not os.path.isdir(wt) or os.path.islink(wt):
        return None
    try:
        with open(os.path.join(wt, ".git"), encoding="utf-8") as f:
            line = f.read(4096).strip()
    except (OSError, UnicodeDecodeError):
        return None
    if not line.startswith("gitdir: "):
        return None
    admin = os.path.realpath(os.path.join(wt, line[len("gitdir: "):]))
    return os.path.dirname(os.path.dirname(admin)) if os.path.basename(os.path.dirname(admin)) == "worktrees" else None


def same_run_checkout(meta, main, base, environ=None):
    """Whether `evolve worktree` on `main` / `base` is run n's again: the same base, and the checkout it recorded —
    or, 1.5.9 E, when that checkout is gone (a worktree a person or a session made to run evolve from, removed since:
    word_app #35 recorded `.gld-word_app-retro-2513`), a checkout of the very repository the run's worktree belongs to
    (run_common — its git common dir, never a look-alike clone with the same remote); worktree.json then names
    `main`."""
    if meta.get("base") != base:
        return False
    if meta.get("main_checkout") == main:
        return True
    old = meta.get("main_checkout")
    if not isinstance(old, str) or os.path.lexists(old):
        return False
    common = run_common(meta)
    if common is None:
        return False
    try:
        return os.path.realpath(gitops.checkout_common_dir(main, environ)[1]) == common
    except gitops.GitError:
        return False


def remake_worktree(meta, repo, main, n, base, home, environ=None):
    """1.5.9 E: run n's worktree is gone (worktrees removed it after its PR ended — `records worktrees --apply --pick
    evolve-<n>` or the next run's start — or a person did): made again at the same place from the branch
    gld/evolve-<n> (it stays: nothing removes it), under the shared git lock after a prune of the gone
    registration, and its worktree_prepare files copied again. Refused (EvolvePrError) when the run was another
    base or checkout, the folder worktree.json names is not the run's, or the branch is not here."""
    if not same_run_checkout(meta, main, base, environ):
        raise EvolvePrError(f"run {n} was started on {meta.get('base')!r} of {meta.get('main_checkout')} — "
                            f"not {base!r} of {main}")
    rd = run_dir(home, repo, n)
    wt, branch = os.path.join(rd, WORKTREE_DIR), branch_of(n)
    if os.path.realpath(meta["worktree"]) != os.path.realpath(wt) or meta.get("branch") != branch:
        raise EvolvePrError(f"worktree.json of run {n} names {meta['worktree']!r} on {meta.get('branch')!r} — not "
                            f"{wt} on {branch}")
    base_sha = meta.get("base_sha")
    if not isinstance(base_sha, str) or not gitops._is_sha(base_sha):
        raise EvolvePrError(f"worktree.json of run {n} has no base sha")
    try:
        _git(main, ["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], environ)
    except gitops.GitError:
        raise EvolvePrError(f"the worktree of run {n} is gone and so is its branch {branch} here — the run cannot "
                            "resume; start a new run") from None
    try:
        _top, common = gitops.checkout_common_dir(main, environ)

        def add():
            listed = gitops._plain_git(main, ["worktree", "list", "--porcelain"], environ).splitlines()
            if any(os.path.realpath(l[len("worktree "):]) == os.path.realpath(wt) for l in listed
                   if l.startswith("worktree ")):
                gitops._plain_git(main, ["worktree", "prune"], environ)       # only its gone registration is why
            gitops._plain_git(main, ["worktree", "add", "-q", wt, branch], environ)
        gitops._shared(common, add, retry_ok=lambda: not os.path.lexists(wt))
        real = os.path.realpath(wt)
        admin = gitops._resolve_admin(real, os.path.realpath(common))
    except (gitops.GitError, gitops.UnsafePath) as e:
        raise EvolvePrError(f"the worktree of run {n} is gone and could not be made again from {branch}: {e} — "
                            f"`git worktree add {wt} {branch}` by hand, then run again"[:900]) from None
    ctx = gitops.GitContext(admin, common, real, main, base_sha, meta.get("remote_url"), branch, base_env=environ)
    prepared, problem = prepare(ctx, base_sha)
    meta = dict(meta, prepared=prepared, remade_at=store.now_ts(), main_checkout=main,
                common_dir=os.path.realpath(common))
    meta.pop("prepare_problem", None)
    if problem:
        meta["prepare_problem"] = problem
    _write_json(os.path.join(rd, WORKTREE_JSON), meta)
    return dict(meta, resumed=True, remade=True)


def clear_ended(repo, main, n, base_sha, home, environ=None):
    """1.5.9 E: at run n's start (a fresh worktree made), the worktrees of earlier runs whose PR merged —
    worktrees.after_evolve, features.worktree-cleanup on in the base's settings (no settings there: off). Merged =
    the run's own ledger heading `evolve #<k>` (OWN_HEADING) is in the base's ledger or its archive: the entry is inside
    the run's one commit, so only its merge brings it there — no GitHub read. → (rows, problem or None); never a refusal: the
    new run goes on whatever this says."""
    try:
        text = blob_text(main, base_sha, defaults.ENGINE_SETTINGS)
        cfg = json.loads(text) if text else None
        if not isinstance(cfg, dict) or not featuresmod.enabled(cfg, worktrees.SWITCH):
            return [], None
        ledgers = [blob_text(main, base_sha, p) or "" for p in LEDGER_FILES]

        def merged(k):
            rx = re.compile(OWN_HEADING.format(n=int(k)))
            return any(rx.search(t) for t in ledgers)
        return worktrees.after_evolve(home, repo, main, merged, this_run=n, base_env=environ), None
    except Exception as e:  # noqa: BLE001 — a cleanup never stops the run that starts
        return [], f"{type(e).__name__}: {e}"[:300]


def prepare(ctx, base_sha):
    """1.2.0 E5b: (copied paths, problem or None) — the repository's worktree_prepare files (`lib/env/env.dart`,
    `assets/data.db` … that git keeps out of the repository) copied from the main checkout into the fresh evolve
    worktree the way an Issue's worktree gets them (basecheck.prepare_tree: the settings' globs, regular files only,
    no control file, no secret path, never over a file the base has), and only where git ignores the path in the
    worktree — a tracked or merely untracked path is never written, the tree stays clean and `evolve commit` never
    sees a copy. Without them the repository's own hooks (lefthook: analyze, test) fail on the evolve commit. The
    settings are the base's; none, or no worktree_prepare → nothing. A problem is named, never a refusal: the
    worktree stands, the hook will say what is missing. 1.2.0 DC4: a glob that finds no file in the main checkout is
    such a problem (repoconfig.prepare_missing_note — worktree.json `prepare_problem`, the `prepare problem:` line)."""
    text = blob_text(ctx.work_tree, base_sha, defaults.ENGINE_SETTINGS)
    if text is None:
        return [], None
    try:
        cfg = repoconfig.RepoConfig.from_text(text)
        copied, missing = basecheck.prepare_copy(ctx.main_checkout, ctx.work_tree, cfg,
                                                 keep=lambda rel: gitops.is_ignored(ctx, rel))
        return copied, (repoconfig.prepare_missing_note(missing, len(cfg.worktree_prepare()), ctx.main_checkout)
                        if missing else None)       # 1.2.0 DC4: never a silent 0 copies
    except repoconfig.ConfigError as e:
        return [], f"the base's {defaults.ENGINE_SETTINGS} is refused, nothing copied: {e}"[:500]
    except (OSError, gitops.GitError, fsafe.UnsafePath) as e:
        return [], f"worktree_prepare stopped: {e}"[:500]


# --- what the commit may hold ------------------------------------------------------------------------------------

def check_paths(p):
    """The paths of a proposal's check: its files, its procedure files, the engine settings of a run-step."""
    chk = p.get("check") if isinstance(p.get("check"), dict) else {}
    out = set()
    out.update(f["path"] for f in chk.get("files") or () if isinstance(f, dict) and isinstance(f.get("path"), str))
    out.update(l["file"] for l in chk.get("procedures") or () if isinstance(l, dict) and isinstance(l.get("file"), str))
    if p.get("kind") == "run-step" or chk.get("rung") == "run-step":
        out.add(defaults.ENGINE_SETTINGS)
    return out


def proposal_paths(p, read=None):
    """The repository paths one proposal may change: its targets, its check's paths, its edits (1.2.0 E5c); 1.4.0
    P13: an override's contracts files (with `read` — the base — the texts of the entries it removes)."""
    if evolvesig.writes_overrides(p):                       # 1.4.0 merge 2 H1-10: a method's override too
        return evolvesig.override_paths(p, read)
    out = check_paths(p)
    out.update(f["path"] for f in p.get("edits") or () if isinstance(f, dict) and isinstance(f.get("path"), str))
    for t in p.get("targets") or ():
        if isinstance(t, dict) and isinstance(t.get("at"), str):
            out.add(t["at"].rpartition(":")[0])
    return out


def staged_changes(wt, base_sha):
    """`git add -A`, then [(status letter, path)] of the index against the base (renames as delete + add)."""
    _git(wt, ["add", "-A"])
    raw = _git(wt, ["-c", "core.quotePath=false", "diff", "--cached", "--name-status", "-z", "--no-renames",
                    base_sha])
    fields = [f for f in raw.split("\0") if f]
    return [(fields[i][:1], fields[i + 1]) for i in range(0, len(fields) - 1, 2)]


def diff_lines(wt, base_sha, path):
    """(added, removed) lines of one path, the index against the base."""
    raw = _git(wt, ["diff", "--cached", "-U0", "--no-renames", "--no-color", "--no-ext-diff", base_sha, "--", path])
    added, removed = [], []
    for line in raw.splitlines():
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            added.append(line[1:])
        elif line.startswith("-"):
            removed.append(line[1:])
    return added, removed


def _norm(line):
    return line.strip().rstrip(",").strip()


def change_problems(props, changes, lines_of, base_read=None, new_read=None):
    """[(code, text)] of the staged changes against the proposals — empty = the commit may be made.
    `lines_of(path)` → (added, removed). 1.4.0 P13: `base_read` / `new_read` (rel → text: the base, the worktree)
    — the contract overrides' real diff (evolvesig.override_diff_problems) when the commit changes them."""
    out = []
    live = [p for p in props if evolvesig.is_applied(p)]
    allowed = set(LEDGER_FILES) | {CONTRIBUTE_FILE}
    checked = set()
    for p in live:
        allowed |= proposal_paths(p, base_read)
        checked |= check_paths(p)
    changed = dict((path, st) for st, path in changes)
    if LEDGER_FILES[0] not in changed:
        out.append(("ledger", f"{LEDGER_FILES[0]} 에 이번 실행 항목이 없음 — 원장 항목은 커밋 안에 들어간다"))
    for path, st in sorted(changed.items()):
        if path not in allowed:
            out.append(("stray", f"{path}: 어느 제안의 대상·검사 파일도 아님 — 되돌리거나 제안에 넣는다"))
        check_file = evolvesig._check_file(path)
        if st == "D":
            if check_file:
                out.append(("weakens", f"{path}: 검사 파일({check_file})을 지움"))
            continue
        added, removed = lines_of(path)
        if check_file:
            back = {_norm(a) for a in added}
            lost = [r for r in removed if _norm(r) and _norm(r) not in back]
            if lost:
                out.append(("weakens", f"{path}: 검사 파일({check_file})에서 줄을 뺌 — {_norm(lost[0])[:120]!r} 외 "
                                       f"{len(lost) - 1}줄"))
        if check_file or path in checked:
            out += [("weakens", f"{path}: {what}") for what in evolvesig._weakening("\n".join(added), path)]
        if st == "A" and len(added) > LARGE_FILE_LINES and path not in LEDGER_FILES:
            out.append(("large-check", f"{path}: 새 파일 {len(added)}줄 (> {LARGE_FILE_LINES}) — 큰 검사 코드는 "
                                       "follow-up: 줄(후속 이슈 후보)로"))
    if base_read is not None and any(path.startswith(overridesmod.CONTRACTS_DIR + "/") for path in changed):
        out += evolvesig.override_diff_problems(props, base_read, new_read)
    for p in live:
        new_tests = [f for f in proposal_paths(p) if changed.get(f) == "A"
                     and globs.match_any(evolvesig.TEST_PATHS, f, fold=True)]
        if len(new_tests) > LARGE_TEST_FILES:
            out.append(("large-check", f"{p.get('id')}: 새 테스트 파일 {len(new_tests)}개 — 하나를 넘는 검사 코드는 "
                                       "follow-up: 줄(후속 이슈 후보)로"))
    return out


def applied(props, changes):
    """The proposals with at least one changed path — the rest are not in the commit (listed as follow-ups)."""
    changed = {path for _, path in changes}
    return [p for p in props if evolvesig.is_applied(p) and proposal_paths(p) & changed]


def ledger_has(wt, n):
    """ledger.py where <n> in the worktree: 0 = the run entry is there in the run shape."""
    p = subprocess.run([sys.executable, "-I", "-B", LEDGER_PY, "--root", wt, "where", str(int(n))],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    return p.returncode, p.stdout.decode("utf-8", "replace").strip()


def commands_of(text):
    try:
        got = json.loads(text) if text else {}
    except ValueError:
        return None
    cmds = got.get("commands") if isinstance(got, dict) else None
    return cmds if isinstance(cmds, dict) else {}


def commands_changed(wt, base_sha, sha):
    """The `commands` names added or changed in the engine settings between the base and `sha`."""
    old = commands_of(blob_text(wt, base_sha, defaults.ENGINE_SETTINGS)) or {}
    new = commands_of(blob_text(wt, sha, defaults.ENGINE_SETTINGS))
    if new is None:
        return ["(settings not JSON)"]
    return sorted(k for k, v in new.items() if old.get(k) != v)


def title_rule(wt, base_sha):
    """The repository's PR title rule (repoconfig.pr_title) in the base's engine settings, or None."""
    text = blob_text(wt, base_sha, defaults.ENGINE_SETTINGS)
    if text is None:
        return None
    try:
        return repoconfig.RepoConfig.from_text(text).pr_title()
    except repoconfig.ConfigError:
        return None


def subject(n, k, rule=None):
    """1.2.0 E5c: (the run's commit subject = its PR title, warning or None). The type word is the first of
    SUBJECT_WORDS and then the rule's `prefix` words that the rule's `pattern` takes (no pattern: `chore`); the title
    goes through prbody.title as an Issue PR's does. None takes it → `chore` and a warning — the PR is still opened,
    as the driver's PR step does (prbody.title_misses)."""
    words = list(SUBJECT_WORDS)
    for w in ((rule or {}).get("prefix") or {}).values():
        if isinstance(w, str) and w not in words:
            words.append(w)
    for word in words:
        t = prbody.title(SUBJECT.format(word=word, n=n, k=k), n, rule=rule)
        if not prbody.title_misses(t, rule):
            return t, None
    t = prbody.title(SUBJECT.format(word=SUBJECT_WORDS[0], n=n, k=k), n, rule=rule)
    return t, f"the title {t!r} does not match the repository's pr_title.pattern — used anyway"


def base_check_command(repo, main, sha, wt):
    return (f"python3 -I <<SKILL_DIR>>/engine/engine.py base-check --repo {repo} --checkout {main} --sha {sha} "
            f"--config {os.path.join(wt, defaults.ENGINE_SETTINGS)} --json")


def green_record(home, repo, wt, sha):
    """The green base-check record of (sha, its committed settings), or None."""
    text = blob_text(wt, sha, defaults.ENGINE_SETTINGS)
    if text is None:
        return None
    digest = basecheck.config_sha256(text)
    return basecheck.read_green(pathsmod.EnginePaths(home, repo, basecheck.ISSUE),
                                pathsmod.base_green_record(home, repo, sha, digest), sha, digest)


# --- apply (1.2.0 E5c) -------------------------------------------------------------------------------------------

class _Tree:
    """The worktree's files as evolve apply reads and writes them: inside it, no link followed (fsafe)."""

    def __init__(self, wt):
        self.root = os.path.realpath(wt)

    def path(self, rel):
        why = evolvesig.apply_scope(rel)
        if why:
            raise EvolvePrError(f"{rel}: {why} — evolve apply 는 쓰지 않는다")
        full = os.path.join(self.root, *rel.split("/"))
        if os.path.commonpath([self.root, os.path.normpath(full)]) != self.root:
            raise EvolvePrError(f"{rel}: 작업 폴더 밖")
        return full

    def read(self, rel):
        """The file's text, or None when there is none."""
        try:
            data = fsafe.read_bytes(self.path(rel), root=self.root, max_bytes=APPLY_MAX_BYTES)
        except FileNotFoundError:
            return None
        except fsafe.UnsafePath as e:
            raise EvolvePrError(f"{rel}: {e}") from None
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise EvolvePrError(f"{rel}: UTF-8 글이 아님") from None

    def write(self, rel, text):
        full = self.path(rel)
        try:
            fsafe.make_dirs(os.path.dirname(full), root=self.root, mode=0o755)
            mode = 0o644
            if os.path.lexists(full):
                mode = os.lstat(full).st_mode & 0o777
            elif text.startswith("#!"):
                mode = 0o755
            fsafe.write_text(full, text, root=self.root, mode=mode)
        except fsafe.UnsafePath as e:
            raise EvolvePrError(f"{rel}: {e}") from None

    def delete(self, rel):
        full = self.path(rel)
        try:
            fsafe.check_parents(full, self.root)
            os.unlink(full)
        except FileNotFoundError:
            pass
        except fsafe.UnsafePath as e:
            raise EvolvePrError(f"{rel}: {e}") from None


def _sha(text):
    return None if text is None else basecheck.config_sha256(text)


def edit_file(text, f):
    """(the file's new text — None = deleted, problem or None) of one file entry on `text` (None = no file)."""
    path, action = f["path"], f["action"]
    if action == "add":
        if text is not None and text != f["content"]:
            return text, f"{path}: add 인데 파일이 이미 있음 — 있는 파일은 edit(replace) 로"
        return f["content"], None
    if action == "delete":
        return None, None
    if text is None:
        return None, f"{path}: edit 할 파일이 없음"
    for i, r in enumerate(f.get("replace") or (), 1):
        n = text.count(r["old"])
        if n != 1:
            return text, (f"{path}: replace {i} 의 old 가 {n}번 나옴 — 정확히 1번이어야 함: "
                          f"{evolvesig._cell(r['old'])[:80]!r}")
        text = text.replace(r["old"], r["new"], 1)
    if f.get("append"):
        text += ("" if not text or text.endswith("\n") else "\n") + f["append"]
    return text, None


def _written(f):
    """False for an `add` with no content — the check's code is a follow-up issue, nothing to write."""
    return not (f["action"] == "add" and not isinstance(f.get("content"), str))


def apply_proposals(props, tree, record, files, dry_run=False):
    """[{id, state, files, problem}] — state: applied · already · follow-up · refused. `record` (applied.json's
    `proposals`: {id: [paths]}) and `files` (its `files`: {path: sha256 | None} after the last call) are updated in
    place. A proposal is `already` when it is recorded and none of its files changed since — several proposals may
    write one file (word_app #33: three wrote developer.md), so the record is the files' state after the call, not
    after the proposal."""
    rows, touched = [], set()
    for p in props:
        if not evolvesig.is_applied(p):
            continue
        entries = [f for _, f in evolvesig.file_entries(p) if _written(f)]
        ov = evolvesig.writes_overrides(p)                     # 1.4.0 P13: the contracts files (merge 2: a method's)
        paths = sorted(evolvesig.override_paths(p)) if ov else sorted({f["path"] for f in entries})
        row = {"id": p["id"], "state": None, "files": paths, "problem": None}
        rows.append(row)
        if not entries and not ov:
            row["state"] = "follow-up"
            continue
        before = record.get(p["id"])
        if before and all(path in files and _sha(tree.read(path)) == files[path] for path in before):
            row["state"] = "already"
            continue
        texts, problem = {}, None
        try:
            if ov:
                texts = evolvesig.override_files(p, tree.read)
                row["files"] = sorted(texts)
            for f in entries:
                cur = texts[f["path"]] if f["path"] in texts else tree.read(f["path"])
                texts[f["path"]], problem = edit_file(cur, f)
                if problem:
                    break
        except EvolvePrError as e:
            problem = str(e)
        if problem:
            row.update(state="refused", problem=problem)
            continue
        if not dry_run:
            for path, text in texts.items():
                if text is None:
                    tree.delete(path)
                else:
                    tree.write(path, text)
            record[p["id"]] = sorted(texts)
            touched.update(texts)
        row["state"] = "applied"
    for path in touched:
        files[path] = _sha(tree.read(path))
    return rows


def apply_contribute(tree, lines, dry_run=False):
    """The `contribute:` lines of follow-ups.md not yet in the candidates file, appended as `- <line>` → their
    number."""
    text = tree.read(CONTRIBUTE_FILE)
    have = set((text or "").splitlines())
    new = [f"- {l}" for l in dict.fromkeys(lines) if f"- {l}" not in have]
    if new and not dry_run:
        base = text if text is not None else CONTRIBUTE_HEAD
        tree.write(CONTRIBUTE_FILE, base + ("" if not base or base.endswith("\n") else "\n") + "\n".join(new) + "\n")
    return len(new)


def apply_ledger(tree, n, entry, record, dry_run=False):
    """Append the run's ledger entry (replacing the one an earlier call appended) → problem or None."""
    if not re.search(RUN_HEADING.format(n=int(n)), entry):
        return (f"{LEDGER_ENTRY} 에 실행 제목 `## Run — evolve #{n} (<날짜>)` 이 없음 — 원장 항목은 그 제목으로 "
                "시작한다")
    entry = entry.strip("\n") + "\n"
    text = tree.read(LEDGER_FILES[0])
    old = record.get("entry")
    if text is not None and old and text.count(old) == 1:
        text = text.replace(old, entry, 1)
    elif text is not None and entry in text:
        pass
    else:
        base = text if text is not None else LEDGER_HEAD
        text = base + ("" if base.endswith("\n\n") else "\n" if base.endswith("\n") else "\n\n") + entry
    if not dry_run:
        tree.write(LEDGER_FILES[0], text)
        record["entry"] = entry
    return None


def apply(repo, n, home, ledger=False, dry_run=False):
    """{ok, rows, contribute, ledger, problems} — evolve apply."""
    meta = load_meta(home, repo, n)
    rd = run_dir(home, repo, n)
    tree = _Tree(meta["worktree"])
    rec_path = os.path.join(rd, APPLIED_JSON)
    rec = _read_json(rec_path, "applied.json", required=False) or {}
    if rec and (rec.get("format") != FORMAT or rec.get("run") != n
                or not all(isinstance(rec.get(k), dict) for k in ("proposals", "files", "ledger"))):
        raise EvolvePrError(f"applied.json of run {n} is not this run's")
    rec = rec or {"format": FORMAT, "repo": repo, "run": n, "proposals": {}, "files": {}, "ledger": {}}
    res = {"run": n, "worktree": meta["worktree"], "ok": False, "rows": [], "contribute": 0, "ledger": None,
           "problems": []}
    if ledger:
        try:
            with open(os.path.join(rd, LEDGER_ENTRY), encoding="utf-8") as f:
                entry = f.read()
        except FileNotFoundError:
            raise EvolvePrError(f"{os.path.join(rd, LEDGER_ENTRY)} is missing — write the run's ledger entry there "
                                "first") from None
        except (OSError, UnicodeDecodeError) as e:
            raise EvolvePrError(f"{LEDGER_ENTRY}: {e}") from None
        problem = apply_ledger(tree, n, entry, rec["ledger"], dry_run)
        if problem:
            res["problems"].append(("ledger", problem))
        elif not dry_run:
            rc, said = ledger_has(meta["worktree"], n)
            res["ledger"] = {"where_exit": rc, "where": said[:300]}
            if rc != 0:
                res["problems"].append(("ledger", f"ledger.py where {n} → exit {rc}: {said[:200]} — 제목은 "
                                                  f"`## Run — evolve #{n} (<날짜>)`"))
    else:
        props, rows = load_proposals(home, repo, n, meta)
        bad = [r for r in rows if r["problems"]]
        if bad:
            res["problems"] = [("proposal", f"{r['id']}: check-proposal 거부 — "
                                            + " · ".join(c for c, _ in r["problems"])) for r in bad]
            return res
        res["rows"] = apply_proposals(props, tree, rec["proposals"], rec["files"], dry_run)
        res["problems"] += [("refused", f"{r['id']}: {r['problem']}") for r in res["rows"] if r["state"] == "refused"]
        res["contribute"] = apply_contribute(tree, read_follow_ups(home, repo, n)["contribute"], dry_run)
    if not dry_run:
        _write_json(os.path.join(rd, APPLIED_JSON), rec)
    res["ok"] = not res["problems"]
    return res


# --- commit ------------------------------------------------------------------------------------------------------

def commit(repo, n, home, environ=None, dry_run=False):
    """{ok, problems, sha, subject, applied, not_applied, base_check, hook} — one commit through the hooks."""
    meta = load_meta(home, repo, n)
    wt, base_sha = meta["worktree"], meta["base_sha"]
    props, rows = load_proposals(home, repo, n, meta)
    res = {"run": n, "worktree": wt, "branch": meta["branch"], "ok": False, "problems": [], "sha": None,
           "subject": None, "title_warning": None, "applied": [], "not_applied": [], "base_check": [], "hook": None,
           "amend": False}
    bad = [r for r in rows if r["problems"]]
    if bad:
        res["problems"] = [("proposal", f"{r['id']}: check-proposal 거부 — "
                                        + " · ".join(c for c, _ in r["problems"])) for r in bad]
        return res
    head = _git(wt, ["rev-parse", "HEAD"])
    if head != base_sha:
        parent = _git(wt, ["rev-parse", "HEAD^"])
        if parent != base_sha:
            raise EvolvePrError(f"the worktree's HEAD {head[:12]} is not one commit on the base {base_sha[:12]}")
        res["amend"] = True
    changes = staged_changes(wt, base_sha)
    tree = _Tree(wt)
    res["problems"] = change_problems(props, changes, lambda p: diff_lines(wt, base_sha, p),
                                      base_read=lambda rel: blob_text(wt, base_sha, rel), new_read=tree.read)
    rc, said = ledger_has(wt, n)
    if rc != 0:
        res["problems"].append(("ledger", f"ledger.py where {n} → exit {rc}: {said[:200]} — 원장 항목 제목은 "
                                          f"`## Run — evolve #{n} (<날짜>)`"))
    done = applied(props, changes)
    res["applied"] = [p.get("id") for p in done]
    res["not_applied"] = [p.get("id") for p in props
                          if evolvesig.is_applied(p) and p not in done]
    res["subject"], res["title_warning"] = subject(n, len(done), title_rule(wt, base_sha))
    if res["problems"] or dry_run:
        res["ok"] = not res["problems"]
        return res
    rc, said = run_with_hooks(wt, ["commit", "-q", *(["--amend"] if res["amend"] else []), "-m", res["subject"]],
                              environ)
    if rc != 0:
        res["hook"] = _tail(said)
        return res
    sha = _git(wt, ["rev-parse", "HEAD"])
    if _git(wt, ["rev-parse", "HEAD^"]) != base_sha:
        raise EvolvePrError("the commit is not one commit on the base")
    dirty = _git(wt, ["status", "--porcelain", "--untracked-files=all"])
    if dirty:
        res["problems"].append(("stray", "커밋 뒤 작업 폴더가 깨끗하지 않음(훅이 파일을 고침?) — 확인한 뒤 "
                                         "`evolve commit` 을 다시 실행하면 같은 커밋에 넣는다:\n" + dirty[:500]))
    res.update(sha=sha, ok=not res["problems"], base_check=commands_changed(wt, base_sha, sha))
    return res


# --- the PR body -------------------------------------------------------------------------------------------------

KIND_WORDS = {"lint": "린트", "test": "테스트", "run-step": "실행 단계", "prose": "문장", "convert": "규칙→검사 전환",
              "shrink": "축소", "delete": "삭제", "engine": "엔진 제안", "override": "계약서 덮어쓰기",
              "method": "방법론 덮어쓰기"}                                # 1.4.0 merge 2 H1-10
PRETEST_WORDS = {"better": "좋아짐", "inconclusive": "결론 없음", "worse": "나빠짐"}


def _override_value(e):
    """The new value cell of an override entry: its text file, its value."""
    if e.get("text"):
        return f"`{e['text']}` 덧붙임"
    v = e.get("value")
    return ", ".join(f"`{x}`" for x in v) if isinstance(v, list) else f"`{json.dumps(v, ensure_ascii=False)}`"


def _plugin_cell(target):
    """The plugin's value of a limit now, `—` for any other target (an addition has nothing to replace)."""
    try:
        v = overridesmod.plugin_value(target)
    except (KeyError, ValueError):
        v = None
    return "—" if v is None else f"`{json.dumps(v, ensure_ascii=False)}`"


def method_rows(done):
    """1.4.0 merge 2 H1-11: the PR body's 「방법론 변경의 예상」 rows — one per applied `method` proposal: id · 근거 ·
    예상 · 사후 대조 (metrics methods --followup over the template's next Issues after the merge)."""
    return [f"| `{p.get('id')}` | {_cell(', '.join(p.get('evidence') or ()), 160)} | "
            f"{_cell((p.get('prediction') or {}).get('text'), 160)} | 머지 뒤 이 템플릿 10이슈 |"
            for p in done if p.get("kind") == evolvesig.METHOD_KIND and not p.get("unsupported")]


def override_rows(done):
    """1.4.0 P13: the PR body's 「계약서 덮어쓰기」 rows — one per entry an applied override proposal adds or removes:
    id · 대상 · 플러그인 값 → 새 값 · 근거 · 사전 시험 (P-8: 시험 안 함 without one)."""
    out = []
    for p in done:
        if not evolvesig.writes_overrides(p):               # 1.4.0 merge 2 H1-10: a method's entry is one too
            continue
        ov = p.get("override") or {}
        pre = ov.get("pretest")
        test = (f"{pre.get('how')} {_cell(pre.get('run'), 60)}: {PRETEST_WORDS.get(pre.get('verdict'), pre.get('verdict'))}"
                if isinstance(pre, dict) else "시험 안 함")
        for e in ov.get("entries") or ():
            out.append(f"| `{e.get('id')}` | `{e.get('target')}` {e.get('op')} | {_plugin_cell(e.get('target'))} → "
                       f"{_override_value(e)} | {_cell(e.get('why'), 160)} | {test} |")
        for rid in ov.get("remove") or ():
            why = (p.get("delete_reason") or {}).get("detail") or "redundant / unknown-target"
            out.append(f"| `{rid}` | 뺌 | — | {_cell(why, 160)} | {test} |")
    return out


def _cell(text, limit=300):
    t = evolvesig._cell(text)
    return t if len(t) <= limit else t[:limit - 1] + "…"


def signal_links(home, repo, n):
    sig = _read_json(os.path.join(run_dir(home, repo, n), SIGNALS), "signals.json", required=False)
    out = {}
    if isinstance(sig, dict):
        for s in (sig.get("signals") or []) + (sig.get("processed") or []):
            if isinstance(s, dict) and isinstance(s.get("id"), str) and s.get("links"):
                out[s["id"]] = s["links"][0]
    return out


def _evidence(ids, links):
    out = []
    for e in ids[:6]:
        link = links.get(e)
        out.append(f"[{e}]({link})" if isinstance(link, str) and link.startswith("https://") else f"`{e}`")
    return ", ".join(out) + (f" 외 {len(ids) - 6}" if len(ids) > 6 else "")


def tally_line(props):
    c = {k: 0 for k in KIND_WORDS}
    for p in props:
        c[p.get("kind")] = c.get(p.get("kind"), 0) + 1
    checks = c["lint"] + c["test"] + c["run-step"]
    return (f"검사로 막는 제안 {checks}건(lint {c['lint']} · 테스트 {c['test']} · 실행 단계 {c['run-step']}) · "
            f"문장 제안 {c['prose']}건 · 기존 규칙 전환 {c['convert']} · 축소 {c['shrink']} · 삭제 {c['delete']}"
            + (f" · 계약서 덮어쓰기 {c['override']}" if c["override"] else "")      # 1.4.0 P13: none — the line of before
            + (f" · 방법론 덮어쓰기 {c['method']}" if c["method"] else ""))          # 1.4.0 merge 2 H1-10: none — the same


def render_body(n, props, done_ids, follow, links, base_check):
    """The PR body (Korean; bold lines, no `#` headings — github.create_pr neutralises `#`)."""
    live = [p for p in props if evolvesig.is_applied(p)]
    done = [p for p in live if p.get("id") in done_ids]
    rest = [p for p in live if p.get("id") not in done_ids]
    out = [f"<!-- guild:evolve-run {n} -->",
           f"**Guild 성장 {n}회차** — 제안 {len(done)}건을 이 PR 하나로 올립니다. 머지하면 적용되고, 닫으면 아무것도 "
           "바뀌지 않습니다. 커밋과 push 는 저장소 훅을 그대로 거쳤습니다.",
           "", tally_line(done), "", "**제안**", "",
           "| id | 종류 | 무엇을 | 대상 | 근거 |", "|---|---|---|---|---|"]
    for p in done:
        where = ", ".join(sorted(proposal_paths(p)))
        out.append(f"| `{p.get('id')}` | {KIND_WORDS.get(p.get('kind'), p.get('kind'))} | {_cell(p.get('summary'))} "
                   f"| {_cell(where, 200)} | {_evidence(p.get('evidence') or [], links)} |")
    me_rows = method_rows(done)                                        # 1.4.0 merge 2 H1-11: none — the same
    ov_rows = override_rows(done)                                      # 1.4.0 P13: none — the body of before
    if ov_rows:
        out += ["", "**계약서 덮어쓰기** (`.claude/guild/contracts/overrides.json` — 엔진이 이 저장소에서 쓰는 단계 계약에 "
                "더하거나 조이기만 합니다. `features.repo-contracts` 가 켜진 저장소에서 머지 뒤 시작하는 Issue 부터)", "",
                "| id | 대상 | 플러그인 값 → 새 값 | 근거 | 사전 시험 |", "|---|---|---|---|---|"] + ov_rows
    if me_rows:
        out += ["", "**방법론 변경의 예상** (`features.evolve-method` — 방법론 통계·코드 건강 신호에서 나온 위 덮어쓰기. "
                "머지 뒤 이 템플릿의 다음 10이슈를 `engine.py metrics methods --followup` 이 예상과 대조합니다)", "",
                "| id | 근거 | 예상 | 사후 대조 |", "|---|---|---|---|"] + me_rows
    out += ["", "**검사 초록 확인 (base-check)**", ""]
    if base_check.get("names"):
        rec = base_check.get("record") or {}
        out.append(f"- 새로 바뀐 실행 명령 {', '.join(base_check['names'])} — 이 커밋에서 저장소의 모든 실행 명령이 "
                   f"초록({rec.get('at', '?')}" + (f", 흔들림 {', '.join(rec['flaky'])}" if rec.get("flaky") else "")
                   + ")")
    else:
        out.append("- 실행 명령이 바뀌지 않아 base-check 를 하지 않았습니다 (테스트·린트 검사는 이 PR 의 CI 가 돌립니다).")
    waits = []
    for p in done:
        chk = p.get("check") or {}
        if p.get("kind") == "convert":
            for t in p.get("targets") or ():
                waits.append(f"- `{t.get('rule')}` ({t.get('at')}) — 머지 뒤 기본 브랜치에서 `{chk.get('command')}` 가 "
                             "초록이면 다음 성장에서 문장을 줄입니다.")
        if p.get("kind") == "shrink":
            s = p.get("shrink") or {}
            waits.append(f"- `{p.get('id')}` — {_cell(s.get('enforced_by'), 120)} 가 강제하므로 문장을 줄였습니다 "
                         f"(초록 확인: `{s.get('green_command')}`).")
    if waits:
        out += ["", "**검사 초록 뒤 축소 (대기·완료)**", ""] + waits
    groups = (("후속 이슈 후보 (이 PR 에 넣지 않은 큰 검사 코드·도우미 스크립트)",
               [f"- {x}" for x in follow.get("follow-up", [])]
               + [f"- `{p.get('id')}` — {_cell(p.get('summary'))} (이 PR 에서 바뀐 파일 없음)" for p in rest]),
              ("사람이 정할 것", [f"- {x}" for x in follow.get("decide", [])]),
              ("뺀 제안", [f"- {x}" for x in follow.get("dropped", [])]),
              ("흐름 개선 후보 (/gld contribute)", [f"- {x}" for x in follow.get("contribute", [])]))
    for title, lines in groups:
        if lines:
            out += ["", f"**{title}**", ""] + lines
    out += ["", "**항목 빼기 · 되돌리기**", "",
            "- 머지 전에 항목 하나만 빼려면: 그 파일 변경을 되돌리고 `.claude/guild/evolution-log.md` 의 그 항목 줄을 "
            "`[applied]` 에서 `[rejected]` 로 바꾸는 커밋을 이 브랜치에 더하세요.",
            "- 전부 거절: 이 PR 을 닫으세요. 다음 성장이 이 PR 의 제안을 거절된 것으로 읽습니다.",
            "- 머지 뒤 되돌리기: `/gld rollback <이 PR 번호>` — 이 실행 커밋만 revert PR 로 되돌립니다."]
    text = "\n".join(out) + "\n"
    if len(text) > BODY_MAX:
        text = text[:BODY_MAX - 80].rsplit("\n", 1)[0] + "\n\n(본문이 길어 잘랐습니다 — 전체는 실행 폴더의 proposals.json)\n"
    return text


# --- pr ----------------------------------------------------------------------------------------------------------

def mark_consumed(home, repo, n, pr, done, follow):
    """Append the signals the applied proposals rest on, and the `resolved:` ones, to consumed.jsonl — once each."""
    have, _ = evolvesig.read_consumed(home, repo)
    rows, at = [], store.now_ts()
    for p in done:
        for e in p.get("evidence") or ():
            if e.startswith(SIGNAL_PREFIXES) and e not in have:
                have.add(e)
                rows.append({"id": e, "run": n, "pr": pr, "at": at, "why": "applied", "proposal": p.get("id")})
    for line in follow.get("resolved", []):
        sid, _, why = line.partition("—")
        sid = sid.strip().split()[0] if sid.strip() else ""
        if sid.startswith(SIGNAL_PREFIXES) and sid not in have:
            have.add(sid)
            rows.append({"id": sid, "run": n, "pr": pr, "at": at, "why": "resolved", "note": why.strip()[:300]})
    if rows:
        path = evolvesig.consumed_path(home, repo)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    return len(rows)


def push_check(wt, base_sha, sha, plugin_root, environ=None):
    """1.2.0 H2: the engine's own push checks on what `evolve pr` pushes (base..sha), as every Issue push has them
    (outbound.check_push_texts — close keywords in the message, the secret scanner on the log and `git diff -a`) —
    the repository's hooks may have no secret scan. None when clean, else the plain line why not (a scanner that
    cannot run is not clean)."""
    rng = f"{base_sha}..{sha}"
    try:
        outbound.check_push_texts(
            [(sha, _git(wt, ["log", "-1", "--format=%B", sha], environ))],
            lambda: _git(wt, ["log", "--no-color", "--format=%an%n%ae%n%B", rng], environ),
            lambda: _git(wt, ["diff", "-a", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames",
                              "--ignore-submodules=none", rng], environ),
            plugin_root)
    except (outbound.CloseKeyword, outbound.SecretDetected, outbound.ScanError) as e:
        return f"the engine's push check: {e}"[:500]
    return None


def open_pr(repo, n, home, environ=None, make_gh=None, dry_run=False):
    """{ok, why, sha, pr, url, body, consumed, base_check_command}."""
    meta = load_meta(home, repo, n)
    wt, base_sha, branch = meta["worktree"], meta["base_sha"], meta["branch"]
    res = {"run": n, "branch": branch, "base": meta["base"], "ok": False, "why": None, "sha": None, "pr": None,
           "url": None, "body": None, "consumed": 0, "base_check_command": None, "hook": None}
    sha = _git(wt, ["rev-parse", "HEAD"])
    res["sha"] = sha
    if sha == base_sha or _git(wt, ["rev-parse", "HEAD^"]) != base_sha:
        res["why"] = "no-commit"
        return res
    title = _git(wt, ["log", "-1", "--format=%s", sha])
    if not re.match(SUBJECT_RE.format(n=int(n)), title):
        raise EvolvePrError(f"the commit's subject {title!r} is not run {n}'s")
    if _git(wt, ["status", "--porcelain", "--untracked-files=all"]):
        res["why"] = "dirty"
        return res
    props, rows = load_proposals(home, repo, n, meta)     # an `override` proposal is checked on the run's base, as
                                                          # apply / commit check it (else repo-unknown)
    if any(r["problems"] for r in rows):
        res["why"] = "proposals"
        return res
    changes = [(st, p) for st, p in (l.split("\t", 1) for l in
               _git(wt, ["-c", "core.quotePath=false", "diff", "--name-status", "--no-renames", base_sha, sha])
               .splitlines() if "\t" in l)]
    done = applied(props, changes)
    names = commands_changed(wt, base_sha, sha)
    rec = None
    if names:
        rec = green_record(home, repo, wt, sha)
        if rec is None:
            res.update(why="needs-base-check", base_check_command=base_check_command(repo, meta["main_checkout"], sha,
                                                                                     wt))
            return res
    follow = read_follow_ups(home, repo, n)
    body = render_body(n, props, {p.get("id") for p in done}, follow, signal_links(home, repo, n),
                       {"names": names, "record": rec})
    res["body"] = body
    if dry_run:
        res["ok"] = True
        return res
    gh = (make_gh or (lambda r: github.Gh(r, env=environ)))(repo)
    problem = push_check(wt, base_sha, sha, gh.plugin_root, environ)
    if problem:
        res.update(why="push", hook=problem)
        return res
    rc, said = run_with_hooks(wt, ["push", "--porcelain", meta["remote_url"], f"{sha}:refs/heads/{branch}"], environ)
    if rc != 0:
        res.update(why="push", hook=_tail(said))
        return res
    try:
        pr = github.create_pr(gh, branch, meta["base"], title, body, not_before=meta["created_at"])
    except github.GhError as e:
        res.update(why="pr", hook=str(e)[:500])
        return res
    res.update(pr=pr["number"], url=pr["url"], ok=True)
    res["consumed"] = mark_consumed(home, repo, n, pr["number"], done, follow)
    res["method_ledger"] = methodstats.record_proposed(home, repo, n, pr["number"], done)     # 1.4.0 merge 2 H1-11
    _write_json(os.path.join(run_dir(home, repo, n), PR_JSON),
                {"format": FORMAT, "repo": repo, "run": n, "pr": pr["number"], "url": pr["url"], "sha": sha,
                 "branch": branch, "base": meta["base"], "at": store.now_ts(), "applied": [p.get("id") for p in done],
                 "consumed": res["consumed"]})
    return res


# --- cli ---------------------------------------------------------------------------------------------------------

def add_parsers(ev, repo_type):
    """engine.py evolve worktree | commit | pr (cli registers; `ev` = the `evolve` subparsers)."""
    w = ev.add_parser("worktree", allow_abbrev=False,
                      help="1.2.0 E5: a fresh worktree on gld/evolve-<n> from origin/<base> — evolve applies there, "
                           "never in the checkout")
    w.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    w.add_argument("--repo-dir", required=True, metavar="DIR", help="the main checkout (only its refs are read)")
    w.add_argument("--run", required=True, type=int, metavar="N", help="the run number (evolve Phase 0's <n>)")
    w.add_argument("--base", required=True, metavar="BRANCH", help="the default branch (refs/remotes/origin/BRANCH)")
    w.add_argument("--json", action="store_true")
    a = ev.add_parser("apply", allow_abbrev=False,
                      help="1.2.0 E5c: write the run's proposals (check.files, edits) and contribute lines into the "
                           "worktree exactly; --ledger: append the run's ledger entry")
    a.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    a.add_argument("--run", required=True, type=int, metavar="N")
    a.add_argument("--ledger", action="store_true",
                   help="append <run folder>/ledger-entry.md to the ledger instead, then ledger.py where N")
    a.add_argument("--dry-run", action="store_true", help="check only: write nothing")
    a.add_argument("--json", action="store_true")
    c = ev.add_parser("commit", allow_abbrev=False,
                      help="1.2.0 E5: check the worktree's changes against proposals.json, then one commit through "
                           "the repository's hooks")
    c.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    c.add_argument("--run", required=True, type=int, metavar="N")
    c.add_argument("--dry-run", action="store_true", help="check only: commit nothing")
    c.add_argument("--json", action="store_true")
    p = ev.add_parser("pr", allow_abbrev=False,
                      help="1.2.0 E5: push the run's commit through the repository's hooks and open its PR; mark the "
                           "signals it rests on consumed")
    p.add_argument("--repo", required=True, type=repo_type, help="owner/name")
    p.add_argument("--run", required=True, type=int, metavar="N")
    p.add_argument("--dry-run", action="store_true", help="print the PR it would open: push nothing, open nothing")
    p.add_argument("--json", action="store_true")
    return ev


def _cleared_line(r):
    """1.5.9 E: one line of an earlier run's worktree looked at by clear_ended."""
    if r["action"] == worktrees.REMOVED:
        return (f"cleared: run {r['run']}'s worktree (its PR merged — evolve #{r['run']} is in the base's ledger); "
                f"the branch {branch_of(r['run'])} stays\n")
    if r["action"] == worktrees.GONE:
        return ""
    return f"kept: run {r['run']}'s worktree ({r['why']}" + (f": {r['detail']}" if r.get("detail") else "") + ")\n"


def _problem_lines(problems):
    return [f"  - `{c}` {t}" for c, t in problems]


def run_cli(args, environ, out, plugin_root=None, make_gh=None):
    """engine.py evolve worktree | commit | pr → exit 0 / 1 (EXIT_NOT_DONE) / EvolvePrError (cli: refused, 4)."""
    try:
        return _run_cli(args, environ, out, plugin_root, make_gh)
    except (gitops.GitError, github.GhError) as e:
        raise EvolvePrError(str(e)[:500]) from None


def _run_cli(args, environ, out, plugin_root, make_gh):
    home = pathsmod.engine_home(environ)
    if args.action == "worktree":
        res = make_worktree(args.repo, os.path.abspath(os.path.expanduser(args.repo_dir)), args.run, args.base, home,
                            environ)
        if args.json:
            out.write(json.dumps(res, ensure_ascii=False, indent=1) + "\n")
        else:
            out.write(f"worktree: {res['worktree']}\nbranch: {res['branch']}\nbase: {res['base']} {res['base_sha']}\n"
                      + ("remade: the worktree was gone — made again from its branch\n" if res.get("remade")
                         else "resumed: the worktree this run made before\n" if res["resumed"] else "")
                      + "".join(_cleared_line(r) for r in res.get("cleared") or ())
                      + (f"earlier runs' worktrees not looked at: {res['clear_problem']}\n"
                         if res.get("clear_problem") else "")
                      + (f"prepared: {', '.join(res['prepared'])}\n" if res.get("prepared") else "")
                      + (f"prepare problem: {res['prepare_problem']}\n" if res.get("prepare_problem") else ""))
        return 0
    if args.action == "apply":
        res = apply(args.repo, args.run, home, ledger=args.ledger, dry_run=args.dry_run)
        if args.json:
            out.write(json.dumps(res, ensure_ascii=False, indent=1) + "\n")
            return 0 if res["ok"] else EXIT_NOT_DONE
        words = {"applied": "dry run: would apply" if args.dry_run else "applied", "already": "already applied",
                 "follow-up": "not written (no content — a follow-up)", "refused": "not written"}
        for r in res["rows"]:
            out.write(f"{words[r['state']]}: {r['id']}" + (f" — {', '.join(r['files'])}" if r["files"] else "")
                      + (f" — {r['problem']}" if r["problem"] else "") + "\n")
        if not args.ledger:
            out.write(f"contribute candidates: {res['contribute']} line(s) added\n")
        if res["ledger"]:
            out.write(f"ledger: where {args.run} → exit {res['ledger']['where_exit']} {res['ledger']['where']}\n")
        elif args.ledger and not res["problems"]:
            out.write("dry run: the ledger entry would be appended\n")
        if res["problems"]:
            out.write(f"not done — {len(res['problems'])} problem(s):\n" + "\n".join(_problem_lines(res["problems"]))
                      + "\n")
        return 0 if res["ok"] else EXIT_NOT_DONE
    if args.action == "commit":
        res = commit(args.repo, args.run, home, environ, dry_run=args.dry_run)
        if args.json:
            out.write(json.dumps(res, ensure_ascii=False, indent=1) + "\n")
            return 0 if res["ok"] else EXIT_NOT_DONE
        if res["problems"]:
            out.write(f"not committed — {len(res['problems'])} problem(s):\n" + "\n".join(_problem_lines(res["problems"]))
                      + "\n")
        elif res["hook"] is not None:
            out.write("not committed — the repository's hook refused the commit:\n" + res["hook"] + "\n")
        else:
            out.write(("dry run: would commit" if args.dry_run else f"committed {res['sha']}")
                      + f" — {res['subject']}\n")
            if res.get("title_warning"):
                out.write(f"warning: {res['title_warning']}\n")
            if res["not_applied"]:
                out.write("not in the commit (follow-up candidates): " + ", ".join(res["not_applied"]) + "\n")
            if res["base_check"]:
                out.write("base-check: needed — commands changed: " + ", ".join(res["base_check"]) + "\n")
            elif not args.dry_run:
                out.write("base-check: not needed\n")
        return 0 if res["ok"] else EXIT_NOT_DONE
    mk = make_gh or (lambda r: github.Gh(r, env=environ, plugin_root=plugin_root))
    res = open_pr(args.repo, args.run, home, environ, make_gh=mk, dry_run=args.dry_run)
    if args.json:
        out.write(json.dumps(res, ensure_ascii=False, indent=1) + "\n")
        return 0 if res["ok"] else EXIT_NOT_DONE
    why = res["why"]
    if why == "needs-base-check":
        out.write("not pushed — the commit changes the engine's run commands; run the base check on it first:\n  "
                  + res["base_check_command"] + "\n")
    elif why in ("push", "pr"):
        out.write(f"not {'pushed' if why == 'push' else 'opened'} — " + (res.get("hook") or "") + "\n")
    elif why:
        out.write({"no-commit": "not pushed — no run commit on the base (`evolve commit` first)",
                   "dirty": "not pushed — the worktree has changes outside the commit (`evolve commit` again)",
                   "proposals": "not pushed — proposals.json does not pass check-proposal"}[why] + "\n")
    elif args.dry_run:
        out.write(f"dry run: would push {res['sha']} to {res['branch']} and open a PR to {res['base']}:\n\n"
                  + res["body"])
    else:
        out.write(f"PR #{res['pr']} {res['url']}\nconsumed: {res['consumed']} signal(s)\n")
    return 0 if res["ok"] else EXIT_NOT_DONE
