"""1.5.14 N10: `engine.py preflight --repo O/R` — can this machine's gh read the repository, before a flow or a dev run
starts? (ops/v1513-inventory.md N10: the judgment lived only in commands/sprint/run.md's prose, sprint only.)

Two gh calls, both reads, nothing written:
  gh-auth  `gh auth status` — its EXIT CODE only; its output is never read, kept or shown (no flag that shows a token is
           ever passed: the organisation forbids every path that reads or prints a token)
  repo     `gh repo view O/R --json name,viewerPermission` — the verdict: the repository answers with its own name →
           ok; when GitHub says the account may only read it (`READ` / `TRIAGE`) it is a warning, not a block (an app token's answer is not known yet; the engine pushes, labels, opens a
           pull request — it would stop at its first write); no permission in the answer (an app token) → ok
Without `--repo` the repository is the checkout's `origin` on github.com (`repo_of_url`) — the preflight runs when
`gh repo view --json nameWithOwner` itself failed (the commands' step 1), which is when its fix line is needed most.

The verdict is the repository's: `gh auth status` exits 1 when any account gh knows has expired, also an inactive one
beside a working active one (commands/sprint/run.md Phase 0b, measured) — so a failed gh-auth with a readable
repository is a warning, not a block. A repository gh cannot read blocks (exit 4), with one fix line:
  - gh is not installed                              → install it, `gh auth login`
  - gh did not start (not executable)                → reinstall it
  - GitHub did not answer (github.transient)         → check the network, run it again
  - GitHub's rate limit                              → wait, run it again
  - GitHub answered for another name                 → the repository was renamed or moved: use its current name
  - GH_TOKEN / GITHUB_TOKEN is set (its presence only, `name in environ` — its value is never read, not even to see
    whether it is empty) → it overrides gh's login: renew or remove it where it is set, start the session again
    (`gh auth login` does not change it)
  - `gh auth status` failed                          → `gh auth login` with an account that can read O/R
  - otherwise (logged in, the repository unreadable) → `gh auth switch` / `gh auth login` to an account with access to
    O — the active account's login named when `gh api user` says it (a read of the login, not of a credential)
A `local/<name>` repository (no GitHub, init's harness-only setup) skips both.

Each check is {id, status: ok | warn | fail | skip, detail, fix}; `report` sums them (ok = no fail) and `write` prints
one line per check (the human is told only what is not ok — commands/engine/dev.md §1). Exit 0, 4 when one fails.
"""

import json
import re

from . import github, gitops

CALL_TIMEOUT_S = 30
"""One try per gh call (Gh.call runs a call with its own timeout once): a preflight waits for a person, and a GitHub
that does not answer in 30 s says so as a failed check rather than after the retries."""

TOKEN_VARS = ("GH_TOKEN", "GITHUB_TOKEN")
"""gh's environment credentials, which override its stored login (gh help environment). Only their presence is asked."""

AUTH_ARGS = ("auth", "status")
"""The exact `gh auth status` call — no other argument is ever added (a flag that shows the token is forbidden)."""

READ_ONLY = ("READ", "TRIAGE")
"""viewerPermission values that cannot push (GitHub's RepositoryPermission: ADMIN, MAINTAIN, WRITE, TRIAGE, READ)."""

_URL_RE = re.compile(r"^(?:https?://(?:[^@/]+@)?github\.com/|ssh://(?:[^@/]+@)?github\.com(?::\d+)?/|[^@/:]+@github\.com:)"
                     r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$", re.IGNORECASE)

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"
EXIT_OK, EXIT_BLOCKED = 0, 4


def check(cid, status, detail="", fix=""):
    return {"id": cid, "status": status, "detail": detail, "fix": fix}


def _first_line(e):
    text = " ".join(str(getattr(e, "stderr", "") or e).split())
    return text[:200]


def repo_of_url(url):
    """`owner/name` of a github.com remote URL (https, ssh, scp form; `.git` optional), else None."""
    m = _URL_RE.match((url or "").strip())
    return f"{m.group(1)}/{m.group(2)}" if m else None


def origin_repo(checkout, environ):
    """(owner/name or None, why) of the checkout's `origin` — one reading git call."""
    try:
        url = gitops.read_only(checkout, ["remote", "get-url", "origin"], base_env=environ).decode("utf-8", "replace")
    except (gitops.GitError, OSError, ValueError) as e:
        return None, f"the checkout has no readable origin ({' '.join(str(e).split())[:160]})"
    repo = repo_of_url(url)
    shown = re.sub(r"//[^@/]*@", "//", url.strip())[:160]      # never a user:credential part of an https URL
    return (repo, "") if repo else (None, f"origin {shown!r} is not a github.com repository")


def _login(gh):
    """The active gh account's login, or None (a read of the login only — GitHub's `user` object, nothing else)."""
    try:
        out = gh.call("api", "user", "--jq", ".login", timeout=CALL_TIMEOUT_S).strip()
    except github.GhError:
        return None
    return out if out and len(out) <= 64 and not any(c.isspace() for c in out) else None


def github_checks(repo, environ, make_gh):
    """[gh-auth, repo] of `repo` (owner/name). `make_gh()` → a github.Gh of the repository (GhError: gh not found)."""
    if repo.startswith("local/"):
        why = f"{repo} is not a GitHub repository — nothing to ask GitHub"
        return [check("gh-auth", SKIP, why), check("repo", SKIP, why)]
    owner = repo.split("/", 1)[0]
    try:
        gh = make_gh()
    except (github.GhError, ValueError) as e:
        fix = "install the GitHub CLI (gh), then `gh auth login` with an account that can read " + repo
        return [check("gh-auth", FAIL, f"gh did not start: {_first_line(e)}", fix),
                check("repo", FAIL, f"{repo} cannot be read without gh", fix)]
    try:
        gh.call(*AUTH_ARGS, timeout=CALL_TIMEOUT_S)
        auth_rc = 0
    except github.GhError as e:                      # its output is not looked at — only the exit code
        if e.returncode is None and not github.transient(e):          # gh could not start (not a timeout)
            fix = "gh is on PATH but does not run — reinstall the GitHub CLI (gh), then `gh auth login`"
            return [check("gh-auth", FAIL, f"gh did not start: {_first_line(e)}", fix),
                    check("repo", FAIL, f"{repo} cannot be read without gh", fix)]
        auth_rc = e.returncode if e.returncode is not None else -1
    renamed, perm = None, None
    try:
        raw = gh.call("repo", "view", repo, "--json", "name,viewerPermission", timeout=CALL_TIMEOUT_S)
        try:
            obj = json.loads(raw)
        except ValueError:
            obj = None
        obj = obj if isinstance(obj, dict) else {}
        name, perm = obj.get("name"), obj.get("viewerPermission")
        if not isinstance(name, str) or name.lower() != repo.split("/", 1)[1].lower():
            renamed = name if isinstance(name, str) and name else None
            raise github.GhError(f"the repository view of {repo}: answered for {name!r}", (), 1, f"answered for {name!r}")
        repo_err = None
    except github.GhError as e:
        repo_err = e
    tokens = [v for v in TOKEN_VARS if v in environ]            # presence only
    auth_warn = check(
        "gh-auth", WARN, f"`gh auth status` exited {auth_rc} — an account gh knows is logged out or expired; the "
                         f"active one reads {repo}",
        "`gh auth status` names it — log it in again or out (nothing blocks)")
    if repo_err is None and perm in READ_ONLY:
        who = _login(gh)
        fix = (f"the gh account {'`' + who + '` ' if who else ''}may only read {repo} ({perm}) and the engine pushes "
               f"to it — `gh auth switch` (or `gh auth login`) to an account with write access to {owner}")
        return [check("gh-auth", OK) if auth_rc == 0 else auth_warn,
                check("repo", WARN, f"{repo} readable, GitHub says not writable ({perm})", fix)]
    if repo_err is None:
        return [check("gh-auth", OK) if auth_rc == 0 else auth_warn, check("repo", OK, f"{repo} readable")]
    detail = _first_line(repo_err)
    if renamed:
        fix = (f"GitHub answers for `{renamed}` — the repository was renamed or moved; use its current name (and "
               f"`git remote set-url origin` if the checkout still names the old one)")
    elif github.transient(repo_err):
        fix = "GitHub did not answer — check the network and run it again"
    elif re.search(r"rate limit|abuse detection", repo_err.stderr or "", re.IGNORECASE):
        fix = "GitHub's rate limit — wait a few minutes and run it again"
    elif tokens:
        fix = (f"{' / '.join(tokens)} is set in the environment — gh uses it instead of its login (when it is not "
               f"empty): renew or remove it where it is set (the shell profile, the Claude settings' env), then start "
               f"the session again; `gh auth login` does not change it")
    elif auth_rc != 0:
        fix = f"gh is not logged in or its login expired — `gh auth login` with an account that can read {repo}"
    else:
        who = _login(gh)
        fix = (f"the gh account {'`' + who + '` ' if who else ''}cannot read {repo} — `gh auth switch` (or "
               f"`gh auth login`) to an account with access to {owner}, or check the repository name")
    auth = check("gh-auth", OK) if auth_rc == 0 else check("gh-auth", FAIL, f"`gh auth status` exited {auth_rc}", fix)
    return [auth, check("repo", FAIL, f"{repo} cannot be read: {detail}", fix)]


def report(repo, checks):
    """`repo` None: not known (no --repo and no github.com origin) — the text says `-`."""
    return {"command": "preflight", "repo": repo, "ok": not any(c["status"] == FAIL for c in checks),
            "checks": list(checks)}


def write(rep, out, as_json=False):
    """Print the report; → EXIT_OK, or EXIT_BLOCKED when a check failed."""
    if as_json:
        out.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n")
    else:
        out.write(f"preflight {rep['repo'] or '-'}: {'ok' if rep['ok'] else 'blocked'}\n")
        for c in rep["checks"]:
            out.write(f"- {c['id']}: {c['status']}" + (f" — {c['detail']}" if c["detail"] else "") + "\n")
            if c["fix"] and c["status"] != OK:
                out.write(f"  fix: {c['fix']}\n")
    return EXIT_OK if rep["ok"] else EXIT_BLOCKED
