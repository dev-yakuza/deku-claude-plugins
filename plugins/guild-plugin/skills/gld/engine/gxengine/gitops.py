"""The engine's git layer (design §7.6 git row, commit and push, §7.12 S4 S5, §4.4-3) — U10.

Every engine git call:
  - pins GIT_DIR=<common>/worktrees/<own>, GIT_COMMON_DIR=<common>, GIT_WORK_TREE=<wt>
    recorded at Issue start (absolute paths, state.json `git`) — a gitfile/commondir
    tampered with by a role cannot redirect it (S4, scenario E6);
  - adds `-c core.hooksPath=/dev/null -c core.fsmonitor=false -c maintenance.auto=false`;
  - runs outside the sandbox (engine side), never with a shell.
Ranges never use ref names: merge-base(<recorded base SHA>, <HEAD SHA>)..<HEAD SHA> (S5).
Push: recorded URL + explicit refspec `<HEAD SHA>:refs/heads/<branch>`, always
`--no-verify`, never force; a non-fast-forward refusal is RemoteDiverged → needs_human.
Engine commits of judge outputs: `commit --no-verify` after the file is checked to be a
regular file inside the step's outputs (§7.6).

Hardening beyond the list above (all fail-closed):
  - before every call the worktree's link files (`<git_dir>/commondir`, `<wt>/.git`) must
    still point where they did at Issue start, else Tampered — git reads the commondir FILE
    for refs even when GIT_COMMON_DIR is set, so pinning alone does not cover it (E6);
  - every revision argument must be a full hex SHA — a ref name is refused before git runs;
  - every path argument must be a plain repository-relative path, and pathspecs are literal
    (GIT_LITERAL_PATHSPECS=1) so `:(glob)`-style magic cannot widen a commit;
  - inherited GIT_* variables are dropped except identity / ssh / global-config ones, so a
    stray GIT_INDEX_FILE / GIT_CONFIG_PARAMETERS in the engine's env cannot redirect a call;
  - diffs run with `--no-ext-diff --no-textconv` (no configured program runs on a diff);
  - `protocol.ext.allow=never` (the `ext::` transport runs commands).

Shared git writes (1.0.1 — engines of other Issues of one repository run at the same time): every
call that changes the checkout's shared git state — `worktree add` / `remove` / `prune` and `fetch` —
runs under `shared_git(<common dir>)`, a short flock `<common dir>/gld-git.lock` (in the checkout, so
engines of other engine homes see it too; git ignores the file). The wait is bounded by
NETWORK_TIMEOUT_S, then GitError. Such a call that fails on git's own lock files (another git — a
human's IDE — held one) is tried once more after SHARED_GIT_RETRY_S. Roles' git (inside srt) is never
under it: roles cannot write the common dir.
"""

import contextlib
import fcntl
import json
import os
import re
import stat as _stat_mod
import subprocess
import sys
import threading
import time

from . import features as featuresmod, globs

SAFE_CONFIG = (
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.fsmonitor=false",
    "-c", "protocol.ext.allow=never",
    # 1.5.6: no detached `git maintenance run --auto` after an engine commit / merge — it outlived the call (git 2.54
    # starts one after every commit) and wrote into a tree the engine (or a test) was removing; the user's own git
    # keeps maintaining the repository
    "-c", "maintenance.auto=false",
)
# Inherited GIT_* variables the engine keeps (who commits, how ssh authenticates, which
# global config file). Every other GIT_* is dropped before the pinned ones are set.
ENV_KEEP = (
    "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM",
    "GIT_SSH", "GIT_SSH_COMMAND", "GIT_SSH_VARIANT", "GIT_ASKPASS",
    "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
)
TIMEOUT_S = 300            # local calls
NETWORK_TIMEOUT_S = 600    # push / fetch
# `fetch` destination: remote-tracking refs under the conventional name. The engine never
# reads them for a range (S5); they are for roles that read remote state locally (§7.6).
FETCH_REFSPEC = "+refs/heads/*:refs/remotes/origin/*"

SHARED_GIT_LOCK = "gld-git.lock"
SHARED_GIT_POLL_S = 0.2
SHARED_GIT_RETRY_S = 5
_GIT_LOCK_ERR = re.compile(r"cannot lock ref|Unable to create '[^']*\.lock': File exists")

_SHA_RE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")
_SCP_RE = re.compile(r"^(?:[^@/\s]+@)?[^:/\s]+:[^\s]+$")
_REGULAR_MODES = ("100644", "100755")


_REMOTE_COMMANDS = ("fetch", "push", "ls-remote")
_REMOTE_TRANSIENT_RE = re.compile(
    r"Could(?:n't| not) resolve host|Temporary failure in name resolution|Failed to connect to|Connection timed out"
    r"|Operation timed out|Connection refused|Connection reset by peer|Network is unreachable|No route to host"
    r"|The remote end hung up unexpectedly|early EOF|unexpected disconnect|RPC failed|returned error: 5[0-9][0-9]"
    r"|HTTP/2 stream [0-9]+ was not closed cleanly|SSL_ERROR_SYSCALL|ssh: connect to host|kex_exchange_identification"
    r"|Connection closed by remote host", re.IGNORECASE)
_REMOTE_NEVER_RE = re.compile(
    r"Permission denied|Authentication failed|could not read (?:Username|Password)|Repository not found"
    r"|returned error: 4[0-9][0-9]|protected branch|hook declined|push refused", re.IGNORECASE)


class GitError(Exception):
    """A git call failed. `.args_`, `.returncode`, `.stderr`. Judgment-fact failures → infra (§9.3)."""

    def __init__(self, message, args_=(), returncode=None, stderr=""):
        super().__init__(message)
        self.args_ = tuple(args_)
        self.returncode = returncode
        self.stderr = stderr

    @property
    def outside_transient(self):
        """1.5.7 E P8: codes.TransientKind.GIT_REMOTE when a fetch / push / ls-remote failed because the remote did not
        answer (remote_transient), else None."""
        return "git-remote" if remote_transient(self) else None


def remote_transient(e):
    """1.5.7 E P8: True when GitError `e` is a network command (fetch, push, ls-remote) the remote did not answer — a
    name that did not resolve, a refused / reset / timed-out connection, a hung-up remote, an HTTP 5xx, git killed
    after its time limit. Never an authentication or permission refusal, a missing repository, a 4xx, a protected
    branch or a declined hook (those stay what they are), nor any other git command."""
    if not isinstance(e, GitError) or isinstance(e, (UnsafePath,)):
        return False
    args = [a for a in e.args_ if isinstance(a, str)]
    if not any(a in _REMOTE_COMMANDS for a in args[:len(SAFE_CONFIG) + 2]):
        return False
    text = e.stderr or ""
    if e.returncode is None and text == "timeout":
        return True
    if _REMOTE_NEVER_RE.search(text) or _REMOTE_NEVER_RE.search(str(e)):
        return False
    return bool(_REMOTE_TRANSIENT_RE.search(text))


class RemoteDiverged(Exception):
    """Push refused as non-fast-forward (§7.6 — "원격 브랜치가 갈라짐")."""

    def __init__(self, message, stderr=""):
        super().__init__(message)
        self.stderr = stderr


class UnsafePath(GitError):
    """A path handed to the engine's git layer is not a plain regular file / relative path
    (symlink, `..`, absolute, outside the worktree). → unsafe-path stop, never a commit."""


class Tampered(UnsafePath):
    """The worktree's git link files no longer match what was recorded at Issue start
    (`<git_dir>/commondir`, `<wt>/.git`, an appeared `config.worktree`, a symlinked admin
    dir). Raised BEFORE the git call. Roles cannot write these (render deny, S4); seeing
    one changed is a boundary failure → stop, never "follow the new link".

    Why a check and not only the pinned variables: git 2.50 still reads the `commondir`
    FILE for the refs store even when GIT_COMMON_DIR is set (objects and config follow the
    variable, refs do not) — a tampered commondir would make refs resolve elsewhere.
    """


def _read_link_file(path, what):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        raise Tampered(f"{what} {path} is missing") from None
    import stat as _stat
    if not _stat.S_ISREG(st.st_mode):
        raise Tampered(f"{what} {path} is not a regular file")
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        return f.read().strip()


def verify_pins(ctx):
    """Refuse (Tampered) unless the worktree's link files still point where they did at Issue start."""
    if ctx.git_dir == ctx.common_dir:
        return
    if os.path.realpath(ctx.git_dir) != ctx.git_dir:
        raise Tampered(f"worktree admin dir {ctx.git_dir} is reached through a link")
    target = _read_link_file(os.path.join(ctx.git_dir, "commondir"), "commondir")
    if os.path.realpath(os.path.join(ctx.git_dir, target)) != os.path.realpath(ctx.common_dir):
        raise Tampered(f"commondir of {ctx.git_dir} no longer points to {ctx.common_dir}")
    line = _read_link_file(os.path.join(ctx.work_tree, ".git"), "gitfile")
    if not line.startswith("gitdir: ") or os.path.realpath(
            os.path.join(ctx.work_tree, line[len("gitdir: "):])) != os.path.realpath(ctx.git_dir):
        raise Tampered(f"gitfile of {ctx.work_tree} no longer points to {ctx.git_dir}")
    if os.path.lexists(os.path.join(ctx.git_dir, "config.worktree")):
        raise Tampered(f"{ctx.git_dir}/config.worktree appeared (per-worktree config is never engine-made)")


def _is_sha(value):
    return isinstance(value, str) and bool(_SHA_RE.match(value))


def _need_sha(value, what):
    if not _is_sha(value):
        raise GitError(f"{what} must be a full hex commit SHA, got {value!r} (S5: no ref names)")
    return value


def _need_branch(branch):
    if not isinstance(branch, str) or not branch or branch.startswith("-") or branch.startswith("refs/") \
            or any(c.isspace() for c in branch):
        raise GitError(f"not a plain branch name: {branch!r}")
    return branch


def _need_relpath(path):
    """A plain repository-relative path: no absolute, no `..`/`.` segment, no empty segment."""
    if not isinstance(path, str) or not path or "\0" in path or "\\" in path:
        raise UnsafePath(f"not a repository-relative path: {path!r}")
    if path.startswith("/") or path.endswith("/"):
        raise UnsafePath(f"not a repository-relative path: {path!r}")
    parts = path.split("/")
    if any(p in ("", ".", "..") for p in parts) or parts[0] == ".git":
        raise UnsafePath(f"not a repository-relative path: {path!r}")
    return path


def _abspath(value, what):
    if not isinstance(value, str) or not os.path.isabs(value):
        raise GitError(f"{what} must be an absolute path, got {value!r} (S4)")
    return os.path.normpath(value)


def _decode(b):
    return b.decode("utf-8", "surrogateescape")


def is_fixed_url(url):
    """A URL, an absolute path or an scp-style `[user@]host:path` — never a remote NAME (S4)."""
    if not isinstance(url, str) or not url or url.startswith("-") or any(c.isspace() for c in url):
        return False
    if url.lower().startswith("ext::"):
        return False
    if "://" in url or os.path.isabs(url):
        return True
    return bool(_SCP_RE.match(url))


def _base_env(base_env):
    src = os.environ if base_env is None else base_env
    env = {k: v for k, v in src.items() if not k.startswith("GIT_") or k in ENV_KEEP}
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_LITERAL_PATHSPECS": "1"})
    return env


class GitContext:
    """The pinned git environment of one Issue.

    Attributes: git_dir, common_dir, work_tree, main_checkout, base_sha, remote_url, branch,
    recorded_base.
    `base_sha` is the EFFECTIVE base every comparison uses (1.0.4 P1): the recorded base, or — after
    the base branch was merged into the Issue branch ("Update branch", sprint sync) — the
    merge-base of that branch's tip and HEAD (state.json `effective_base`, effective_base()).
    `recorded_base` is the base the Issue started from (state.json `base_sha`, never changed).
    `base_env` (optional, default os.environ at call time) is the engine's own environment
    the pinned variables are laid over — tests pass an isolated one.
    """

    def __init__(self, git_dir, common_dir, work_tree, main_checkout, base_sha, remote_url, branch,
                 base_env=None, recorded_base=None):
        self.git_dir = _abspath(git_dir, "git_dir")
        self.common_dir = _abspath(common_dir, "common_dir")
        self.work_tree = _abspath(work_tree, "work_tree")
        self.main_checkout = _abspath(main_checkout, "main_checkout")
        self.base_sha = _need_sha(base_sha, "base_sha")
        self.recorded_base = _need_sha(recorded_base, "recorded_base") if recorded_base else self.base_sha
        self.remote_url = remote_url
        self.branch = branch
        self.base_env = base_env

    @classmethod
    def from_state(cls, state, base_env=None):
        g = state.get("git") or {}
        try:
            recorded = state["base_sha"]
            return cls(g["git_dir"], g["common_dir"], g["work_tree"], g["main_checkout"],
                       state.get("effective_base") or recorded, state.get("remote_url"), state.get("branch"),
                       base_env=base_env, recorded_base=recorded)
        except KeyError as e:
            raise GitError(f"state.json lacks the recorded git field {e}") from None

    def state_fields(self):
        """The state.json fields this context was built from (`git` object + top-level keys). `base_sha` is
        the recorded base; the effective one is state.json `effective_base` (driver._refresh_base)."""
        return {
            "git": {"git_dir": self.git_dir, "common_dir": self.common_dir,
                    "work_tree": self.work_tree, "main_checkout": self.main_checkout},
            "base_sha": self.recorded_base, "remote_url": self.remote_url, "branch": self.branch,
        }

    def env(self):
        env = _base_env(self.base_env)
        env.update({"GIT_DIR": self.git_dir, "GIT_COMMON_DIR": self.common_dir,
                    "GIT_WORK_TREE": self.work_tree})
        return env

    def __repr__(self):
        return f"GitContext(work_tree={self.work_tree!r}, base_sha={self.base_sha[:12]}…, branch={self.branch!r})"


def _spawn(argv, env, cwd, input, timeout):
    if isinstance(input, str):
        input = input.encode("utf-8", "surrogateescape")
    try:
        return subprocess.run(argv, env=env, cwd=cwd, input=input,
                              stdin=None if input is not None else subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise GitError(f"git {' '.join(argv[len(SAFE_CONFIG) + 1:])}: timed out after {timeout}s",
                       argv, None, "timeout") from None
    except OSError as e:
        raise GitError(f"git could not start: {e}", argv, None, str(e)) from None


def _run(ctx, args, input=None, check=True, timeout=TIMEOUT_S):
    """One pinned git call → CompletedProcess (bytes). Raises GitError when check and rc != 0,
    Tampered (before running) when the worktree's link files moved."""
    verify_pins(ctx)
    argv = ["git", *SAFE_CONFIG, *args]
    p = _spawn(argv, ctx.env(), ctx.work_tree, input, timeout)
    if check and p.returncode != 0:
        err = _decode(p.stderr).strip()
        raise GitError(f"git {' '.join(args)}: rc={p.returncode}: {err[:500]}", args, p.returncode, err)
    return p


def git(ctx, *args, input=None, check=True):
    """Run one pinned git command; return stdout (str). Raises GitError when check and rc != 0."""
    return _decode(_run(ctx, args, input=input, check=check).stdout)


def _git_bytes(ctx, *args, input=None):
    return _run(ctx, args, input=input).stdout


def _plain_git(cwd, args, base_env=None, timeout=TIMEOUT_S):
    """A git call before any GitContext exists (Issue start, trusted state). Hooks off."""
    env = _base_env(base_env)
    p = _spawn(["git", *SAFE_CONFIG, *args], env, cwd, None, timeout)
    if p.returncode != 0:
        err = _decode(p.stderr).strip()
        raise GitError(f"git {' '.join(args)}: rc={p.returncode}: {err[:500]}", args, p.returncode, err)
    return _decode(p.stdout).strip()


def read_only(cwd, args, input=None, base_env=None, timeout=TIMEOUT_S):
    """1.2.0 M6: one reading git call in a repository the engine runs no Issue in (engine.py metrics complexity) →
    stdout bytes, unstripped. Hooks off (SAFE_CONFIG), no optional lock or index refresh (GIT_OPTIONAL_LOCKS=0),
    paths unquoted (core.quotePath=false). The caller passes only reading commands; nothing here checks that."""
    env = _base_env(base_env)
    env["GIT_OPTIONAL_LOCKS"] = "0"
    p = _spawn(["git", *SAFE_CONFIG, "-c", "core.quotePath=false", *args], env, cwd, input, timeout)
    if p.returncode != 0:
        err = _decode(p.stderr).strip()
        raise GitError(f"git {' '.join(args)}: rc={p.returncode}: {err[:500]}", args, p.returncode, err)
    return p.stdout


# --- 1.5.6 E6: the default line — the one place every reader of a repository's committed settings resolves it --------

DEFAULT_LINE_REFS = ("origin/HEAD", "origin/main", "origin/master", "main", "master", "HEAD")
"""The repository's default line in a person's checkout: the first of these that resolves. What a run starting now
reads is the default branch's commit; the working folder's files never count — a switch changes from the next run
after its merge (README). measure (`--ref` default), knowledge ingest, contracts check, goals, health, evolve signals,
watch and the dashboard all resolve it here."""
REMOTE_LINE_REFS = DEFAULT_LINE_REFS[:3]
"""Only the remote's lines (maintenance: the lockfiles and commands Dependabot's alerts are about — never a local
branch or the checkout's HEAD)."""


def default_line(cwd, ref=None, base_env=None, refs=DEFAULT_LINE_REFS):
    """(ref, sha) of the repository at `cwd`: `ref` when given, else the first of `refs` that resolves to a commit.
    GitError when none does (no repository, no such line)."""
    for r in ([ref] if ref else refs):
        try:
            sha = _decode(read_only(cwd, ["rev-parse", "--verify", "--quiet", "--end-of-options", r + "^{commit}"],
                                    base_env=base_env)).strip()
        except GitError:
            continue
        if sha:
            return r, sha
    raise GitError(f"{cwd}: no line {ref or ' / '.join(refs)} resolves", ("rev-parse",), 1, "")


def default_line_file(cwd, path, ref=None, base_env=None):
    """(ref, sha, bytes or None) — `path` of the default line's commit (default_line); None when it is not there or
    is no regular file (a symlink, a folder, a submodule: as `blob` reads control files). GitError when no line."""
    _need_relpath(path)
    ref, sha = default_line(cwd, ref, base_env)
    raw = _decode(read_only(cwd, ["ls-tree", "-z", "--full-tree", sha, "--", path], base_env=base_env))
    for e in (x for x in raw.split("\0") if x):
        meta, _, name = e.partition("\t")
        mode, typ, obj = (meta.split() + ["", "", ""])[:3]
        if name == path and typ == "blob" and is_regular_mode(mode):
            return ref, sha, read_only(cwd, ["cat-file", "blob", obj], base_env=base_env)
    return ref, sha, None


def default_line_settings(cwd, ref=None, base_env=None):
    """(ref, sha, raw) — the engine settings (.claude/guild/config.json) committed on the default line, raw = the JSON
    object or None (no file, not JSON, not an object: every switch at its default). GitError when no line."""
    ref, sha, data = default_line_file(cwd, featuresmod.SETTINGS_FILE, ref, base_env)
    try:
        raw = json.loads(data.decode("utf-8")) if data is not None else None
    except (UnicodeDecodeError, ValueError):
        raw = None
    return ref, sha, raw if isinstance(raw, dict) else None


def default_line_switch(cwd, name, base_env=None):
    """features.<name> in effect on the default line's settings — False when the line or the file cannot be read
    (the default of an unreadable setting is off, whatever the switch's own default: nothing turns on by accident)."""
    try:
        _ref, _sha, raw = default_line_settings(cwd, None, base_env)
    except (GitError, OSError):
        return False
    return raw is not None and featuresmod.enabled(raw, name)


_held = {}                 # (lock path, thread) → [fd, depth]: re-entry in one thread never waits for itself
_held_guard = threading.Lock()


def _say_wait(path):
    try:
        print(f"waiting for the shared git lock {path} (another engine changes worktrees or fetches)",
              file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass


@contextlib.contextmanager
def shared_git(common_dir, wait=None):
    """Hold the checkout's shared git lock `<common_dir>/gld-git.lock` (flock, the file stays) for one
    worktree add / remove / prune or fetch. Waits at most `wait` seconds (default NETWORK_TIMEOUT_S), then
    GitError. Re-entrant in one thread. The lock belongs to the process: it is gone when that dies."""
    common_dir = _abspath(common_dir, "common_dir")
    path = os.path.join(common_dir, SHARED_GIT_LOCK)
    key = (path, threading.get_ident())
    with _held_guard:
        mine = _held.get(key)
        if mine is not None:
            mine[1] += 1
    if mine is not None:
        try:
            yield path
        finally:
            with _held_guard:
                mine[1] -= 1
        return
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0), 0o644)
    except OSError as e:
        raise GitError(f"shared git lock {path} could not be opened: {e}") from e
    try:
        if not _stat_mod.S_ISREG(os.fstat(fd).st_mode):
            raise GitError(f"shared git lock {path} is not a regular file")
        deadline = time.monotonic() + (NETWORK_TIMEOUT_S if wait is None else wait)
        said = False
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                pass
            except OSError as e:
                raise GitError(f"shared git lock {path} could not be taken: {e}") from e
            if time.monotonic() >= deadline:
                raise GitError(f"shared git lock {path}: still held by another engine after "
                               f"{NETWORK_TIMEOUT_S if wait is None else wait}s")
            if not said:
                _say_wait(path)
                said = True
            time.sleep(SHARED_GIT_POLL_S)
        with _held_guard:
            _held[key] = [fd, 1]
        try:
            yield path
        finally:
            with _held_guard:
                _held.pop(key, None)
    finally:
        os.close(fd)             # closing the only descriptor releases the flock


def is_git_lock_error(err):
    """True when a GitError is another git holding one of git's own lock files (`cannot lock ref`,
    `Unable to create '….lock': File exists`) — worth one more try."""
    return bool(_GIT_LOCK_ERR.search(err.stderr or "") or _GIT_LOCK_ERR.search(str(err)))


def _shared(common_dir, fn, retry_ok=lambda: True):
    """fn() under shared_git; once more after SHARED_GIT_RETRY_S when it failed on a git lock file and
    `retry_ok()` (e.g. nothing half-made is left). The second failure is the error."""
    try:
        with shared_git(common_dir):
            return fn()
    except GitError as e:
        if not is_git_lock_error(e) or not retry_ok():
            raise
    time.sleep(SHARED_GIT_RETRY_S)
    with shared_git(common_dir):
        return fn()


def prune_worktrees(ctx, check=True):
    """`git worktree prune` under the shared git lock (prune is the one call that can touch another
    engine's worktree admin dir)."""
    with shared_git(ctx.common_dir):
        return git(ctx, "worktree", "prune", check=check)


def drop_worktree(ctx, path, check=False):
    """`git worktree remove --force --force <path>` under the shared git lock, no checks on `path` (a left-over
    temporary tree of a dead run). Prefer remove_worktree."""
    return _shared(ctx.common_dir, lambda: git(ctx, "worktree", "remove", "--force", "--force", path, check=check))


def _resolve_admin(path, common_dir):
    """The admin dir `<common>/worktrees/<name>` of a worktree the engine has JUST created
    (its gitfile has not been exposed to any role yet). Refuses anything outside."""
    gitfile = os.path.join(path, ".git")
    st = os.lstat(gitfile)
    import stat as _stat
    if not _stat.S_ISREG(st.st_mode):
        raise UnsafePath(f"{gitfile} is not a regular gitfile")
    with open(gitfile, encoding="utf-8") as f:
        line = f.read().strip()
    if not line.startswith("gitdir: "):
        raise GitError(f"{gitfile}: unexpected content")
    admin = line[len("gitdir: "):]
    if not os.path.isabs(admin):
        admin = os.path.join(path, admin)
    admin = os.path.realpath(admin)
    if os.path.dirname(admin) != os.path.join(common_dir, "worktrees"):
        raise GitError(f"worktree admin dir {admin} is not under {common_dir}/worktrees")
    return admin


def create_issue_worktree(main_checkout, worktree, branch, base_sha, remote="origin", base_env=None):
    """`git worktree add -b <branch> <worktree> <base_sha>` (hooks off) and return a GitContext.

    Also records, at this trusted moment, the absolute common dir, the new worktree's admin
    dir and the push URL of `remote` (state.json `git`, `remote_url` — S4). A missing remote
    or an unresolvable URL is an error, not a default.
    """
    _need_sha(base_sha, "base_sha")
    _need_branch(branch)
    main_checkout = os.path.realpath(_abspath(main_checkout, "main_checkout"))
    worktree = _abspath(worktree, "worktree")
    if os.path.lexists(worktree):
        raise GitError(f"worktree path already exists: {worktree}")
    common = _plain_git(main_checkout, ["rev-parse", "--path-format=absolute", "--git-common-dir"], base_env)
    common = os.path.realpath(common)
    got = _plain_git(main_checkout, ["rev-parse", "--verify", "--quiet", base_sha + "^{commit}"], base_env)
    if got != base_sha:
        raise GitError(f"base {base_sha} is not a commit of {main_checkout}")
    _plain_git(main_checkout, ["check-ref-format", "refs/heads/" + branch], base_env)
    url = _plain_git(main_checkout, ["remote", "get-url", "--push", remote], base_env)
    if not is_fixed_url(url):
        raise GitError(f"push URL of {remote!r} is not a fixed URL: {url!r}")
    _shared(common, lambda: _plain_git(main_checkout, ["worktree", "add", "-q", "-b", branch, worktree, base_sha],
                                       base_env), retry_ok=lambda: not os.path.lexists(worktree))
    worktree = os.path.realpath(worktree)
    admin = _resolve_admin(worktree, common)
    ctx = GitContext(admin, common, worktree, main_checkout, base_sha, url, branch, base_env=base_env)
    if head(ctx) != base_sha:
        raise GitError("new worktree HEAD is not the base SHA")
    return ctx


def restore_issue_worktree(ctx):
    """1.5.9 W6: re-add an Issue worktree the engine itself removed after its PR ended (worktrees.after_pr, or a
    person's `records worktrees --apply --pick`) — `git worktree remove` (no --force: it was clean) + prune leave
    neither the worktree nor its admin dir, while state.json still pins both, so verify_pins would call the resume
    tampering. Only when BOTH are gone and the branch still exists: `git worktree add <work_tree> <branch>` (hooks
    off, under the shared git lock); the re-made admin dir must be the pinned one, else the fresh clean tree is
    removed again and GitError says so. False (nothing done) in every other case — verify_pins then judges as
    before. GitError when the add fails (the branch is checked out elsewhere, …)."""
    if ctx.git_dir == ctx.common_dir or os.path.lexists(ctx.work_tree) or os.path.lexists(ctx.git_dir):
        return False
    branch = _need_branch(ctx.branch)
    main = ctx.main_checkout
    try:
        _plain_git(main, ["rev-parse", "--verify", "--quiet", "refs/heads/" + branch], ctx.base_env)
    except GitError:
        return False
    _shared(ctx.common_dir, lambda: _plain_git(main, ["worktree", "add", "-q", ctx.work_tree, branch], ctx.base_env),
            retry_ok=lambda: not os.path.lexists(ctx.work_tree))
    admin = _resolve_admin(os.path.realpath(ctx.work_tree), os.path.realpath(ctx.common_dir))
    if admin != os.path.realpath(ctx.git_dir):
        _shared(ctx.common_dir, lambda: _plain_git(main, ["worktree", "remove", ctx.work_tree], ctx.base_env))
        raise GitError(f"re-made {ctx.work_tree} got the admin dir {admin}, not the pinned {ctx.git_dir}")
    return True


def head(ctx):
    """HEAD SHA of the worktree."""
    sha = git(ctx, "rev-parse", "--verify", "HEAD^{commit}").strip()
    return _need_sha(sha, "HEAD")


def merge_base(ctx, head_sha):
    """merge-base(base_sha, head_sha) (S5)."""
    _need_sha(head_sha, "head_sha")
    sha = git(ctx, "merge-base", ctx.base_sha, head_sha).strip()
    return _need_sha(sha, "merge-base")


def _status_entries(ctx):
    """`status --porcelain=v1 -z` → [(xy, path, orig_path_or_None)], untracked included."""
    raw = _decode(_git_bytes(ctx, "-c", "status.relativePaths=false", "status", "--porcelain=v1", "-z",
                             "--untracked-files=all", "--ignore-submodules=none", "--no-renames"))
    out = []
    fields = raw.split("\0")
    i = 0
    while i < len(fields):
        f = fields[i]
        i += 1
        if not f:
            continue
        xy, path = f[:2], f[3:]
        orig = None
        if xy[0] in "RC" or xy[1] in "RC":
            orig = fields[i]
            i += 1
        out.append((xy, path, orig))
    return out


def tree_state(ctx):
    """{"clean": bool, "dirty_files": [...]} — tracked changes + untracked non-ignored files."""
    files = sorted({p for _, p, _ in _status_entries(ctx)})
    return {"clean": not files, "dirty_files": files}


_CHANGE = {"A": "added", "M": "modified", "D": "deleted", "R": "renamed", "C": "copied", "T": "type-changed"}


NAME_STATUS_ARGS = ("diff", "--no-ext-diff", "--no-textconv", "--name-status", "-z", "-M", "--ignore-submodules=none")


def _name_status(ctx, *args):
    """`diff --name-status -z -M` → [(change, path, from)]. Unknown status letters → GitError."""
    return parse_name_status(_decode(_git_bytes(ctx, *NAME_STATUS_ARGS, *args)))


def parse_name_status(raw):
    """The decoded output of NAME_STATUS_ARGS → [(change, path, from)] (1.2.0 D4: replay reads a checkout without a
    GitContext). Unknown status letters → GitError."""
    fields = raw.split("\0")
    out = []
    i = 0
    while i < len(fields):
        st = fields[i]
        i += 1
        if not st:
            continue
        letter = st[0]
        if letter not in _CHANGE:
            raise GitError(f"unexpected diff status {st!r}")
        if letter in "RC":
            src, dst = fields[i], fields[i + 1]
            i += 2
            out.append((_CHANGE[letter], dst, src))
        else:
            out.append((_CHANGE[letter], fields[i], None))
            i += 1
    return out


def name_status(ctx, base_sha, head_sha):
    """1.1.6: [(change, path, from)] of base_sha..head_sha (`diff --name-status -M`, the committed change only)."""
    _need_sha(base_sha, "base_sha")
    _need_sha(head_sha, "head_sha")
    return _name_status(ctx, base_sha, head_sha)


def changed_files(ctx, head_sha):
    """facts.json `changed_files`: merge-base..HEAD (renames: both paths) + worktree + untracked."""
    mb = merge_base(ctx, head_sha)
    out = [{"path": p, "change": c, "from": f, "where": "committed"}
           for c, p, f in _name_status(ctx, mb, head_sha)]
    out += [{"path": p, "change": c, "from": f, "where": "worktree"}
            for c, p, f in _name_status(ctx, head_sha)]
    raw = _decode(_git_bytes(ctx, "ls-files", "-z", "--others", "--exclude-standard"))
    out += [{"path": p, "change": "added", "from": None, "where": "untracked"}
            for p in sorted(x for x in raw.split("\0") if x)]
    return out


def changed_between(ctx, old_sha, new_sha):
    """Paths changed between two commits (both rename paths) — §4.4-3 re-verification input."""
    _need_sha(old_sha, "old_sha")
    _need_sha(new_sha, "new_sha")
    paths = set()
    for _, p, f in _name_status(ctx, old_sha, new_sha):
        paths.add(p)
        if f:
            paths.add(f)
    return sorted(paths)


def numstat_since(ctx, old_sha):
    """1.1.12: {path: lines added + deleted, None for a binary file} of the tracked files changed between the commit
    `old_sha` and the working tree (committed and dirty; no rename detection — both sides are listed, as in
    changed_between). Untracked files are not in it."""
    _need_sha(old_sha, "old_sha")
    raw = _decode(_git_bytes(ctx, "diff", "--no-ext-diff", "--no-textconv", "--numstat", "-z", "--no-renames",
                             "--ignore-submodules=none", old_sha))
    out = {}
    for rec in raw.split("\0"):
        if not rec:
            continue
        parts = rec.split("\t", 2)
        if len(parts) != 3 or not parts[2]:
            raise GitError(f"unexpected numstat record {rec!r}")
        a, d, path = parts
        out[path] = int(a) + int(d) if a.isdigit() and d.isdigit() else None
    return out


def binary_between(ctx, old_sha, new_sha):
    """1.4.3: the paths git calls binary in the diff old..new — `--numstat` gives `-` for them (a NUL byte in the
    first bytes, or `.gitattributes` `binary` / `-diff`); `--no-textconv` as in REVIEW_DIFF_ARGS, so this is exactly
    what the review diff shows as one "Binary files … differ" line. No rename detection (both sides), sorted."""
    _need_sha(old_sha, "old_sha")
    _need_sha(new_sha, "new_sha")
    raw = _decode(_git_bytes(ctx, "diff", "--no-ext-diff", "--no-textconv", "--numstat", "-z", "--no-renames",
                             "--ignore-submodules=none", old_sha, new_sha))
    out = set()
    for rec in raw.split("\0"):
        if not rec:
            continue
        parts = rec.split("\t", 2)
        if len(parts) != 3 or not parts[2]:
            raise GitError(f"unexpected numstat record {rec!r}")
        if parts[0] == "-" and parts[1] == "-":
            out.add(parts[2])
    return sorted(out)


def binary_changes(ctx, old_sha, new_sha):
    """1.5.1 RA-D1 (word_app #2335): {path: {"change", "other"?}} of the changes old..new that bring no new content —
    `deleted`; `moved` (the old path of a rename, `other` its new path); `moved-here` (the new path of a rename with
    the same bytes, `other` the old path); `mode` (same bytes, only the mode changed, `other` "old → new"). numstat
    calls each of them binary (`-`) when the file is (binary_between), but there is nothing new in it to open. Any
    other change (added, modified, a rename's new path with new bytes, a type change) is not in it. Rename detection
    is git's default (-M)."""
    _need_sha(old_sha, "old_sha")
    _need_sha(new_sha, "new_sha")
    raw = _decode(_git_bytes(ctx, "diff", "--no-ext-diff", "--raw", "-z", "-M", "--no-abbrev",
                             "--ignore-submodules=none", old_sha, new_sha))
    fields, out, i = raw.split("\0"), {}, 0
    while i < len(fields):
        meta = fields[i]
        i += 1
        if not meta:
            continue
        parts = meta.lstrip(":").split(" ")
        if len(parts) != 5 or not parts[4]:
            raise GitError(f"unexpected raw diff record {meta!r}")
        src_mode, dst_mode, src_sha, dst_sha, status = parts
        if status[0] in "RC":
            src, dst = fields[i], fields[i + 1]
            i += 2
            if status[0] == "R":
                out[src] = {"change": "moved", "other": dst}
                if src_sha == dst_sha:
                    out[dst] = {"change": "moved-here", "other": src}
            continue
        path = fields[i]
        i += 1
        if status == "D":
            out[path] = {"change": "deleted"}
        elif status == "M" and src_sha == dst_sha and src_mode != dst_mode:
            out[path] = {"change": "mode", "other": f"{src_mode} → {dst_mode}"}
    return out


_HUNK_RE = re.compile(r"^@@ -[0-9,]+ \+([0-9]+)(?:,[0-9]+)? @@")


def added_lines(ctx, old_sha, new_sha):
    """1.5.2 A: the lines `old_sha..new_sha` adds — [(path, line number in new_sha, text)], text files only (a binary
    file has no lines), renames as the new path with only their changed lines. A line the old tree had is never
    listed. Same sha → []."""
    if old_sha == new_sha:
        return []
    raw = git(ctx, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "-U0", "--find-renames",
              "--ignore-submodules=none", f"{_need_sha(old_sha, 'old sha')}..{_need_sha(new_sha, 'new sha')}")
    out, path, n, header = [], None, 0, False
    for line in raw.splitlines():
        if line.startswith("diff --git "):
            header, path = True, None
        elif header and line.startswith("+++ "):      # in the header only: an added "++ x" line reads "+++ x"
            t = line[4:].strip('"')
            path = t[2:] if t.startswith("b/") else None
        elif line.startswith("@@"):
            header = False
            m = _HUNK_RE.match(line)
            n = int(m.group(1)) if m else 0
        elif not header and line.startswith("+") and path is not None:
            out.append((path, n, line[1:]))
            n += 1
    return out


def diff_lines(ctx, old_sha, new_sha):
    """1.5.7 D2 P1b: the lines `old_sha..new_sha` adds and removes — [(path, sign, text)], sign "+" (the new path of the
    file) or "-" (its old path), text files only (a binary file has no lines), renames with only their changed lines.
    Same sha → []."""
    if old_sha == new_sha:
        return []
    raw = git(ctx, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "-U0", "--find-renames",
              "--ignore-submodules=none", f"{_need_sha(old_sha, 'old sha')}..{_need_sha(new_sha, 'new sha')}")
    out, old, new, header = [], None, None, False
    for line in raw.splitlines():
        if line.startswith("diff --git "):
            header, old, new = True, None, None
        elif header and line.startswith("--- "):      # in the header only (as added_lines)
            t = line[4:].strip('"')
            old = t[2:] if t.startswith("a/") else None
        elif header and line.startswith("+++ "):
            t = line[4:].strip('"')
            new = t[2:] if t.startswith("b/") else None
        elif line.startswith("@@"):
            header = False
        elif not header and line.startswith("+") and new is not None:
            out.append((new, "+", line[1:]))
        elif not header and line.startswith("-") and old is not None:
            out.append((old, "-", line[1:]))
    return out


def commits_between(ctx, old_sha, new_sha):
    """[{sha, subject}] of old..new, oldest first."""
    return [{"sha": sha, "subject": msg.split("\n", 1)[0]} for sha, msg in _messages(ctx, old_sha, new_sha)]


def _messages(ctx, old_sha, new_sha):
    _need_sha(old_sha, "old_sha")
    _need_sha(new_sha, "new_sha")
    raw = _decode(_git_bytes(ctx, "log", "--no-color", "--reverse", "-z", "--format=%H%x00%B",
                             f"{old_sha}..{new_sha}"))
    fields = raw.split("\0")
    out = []
    for i in range(0, len(fields) - 1, 2):
        sha = fields[i].strip()
        if not sha:
            continue
        out.append((_need_sha(sha, "log sha"), fields[i + 1]))
    return out


def commit_messages(ctx, head_sha):
    """[(sha, full message)] of merge-base..HEAD, oldest first — the close-keyword input (S10)."""
    return _messages(ctx, merge_base(ctx, head_sha), head_sha)


def is_ignored(ctx, path):
    """1.1.6 (F8): True when the file at `path` (relative, existing) in the Issue worktree is one git ignores — not
    tracked, so the engine may write it without making the tree dirty. Asked of `git status --ignored` (check-ignore
    refuses the pinned literal pathspecs)."""
    _need_relpath(path)
    out = _run(ctx, ("status", "--porcelain=v1", "-z", "--ignored=matching", "--untracked-files=all", "--", path)).stdout
    return any(e[:3] == b"!! " for e in out.split(b"\0") if e)


def is_forward(ctx, old_sha, new_sha):
    """True when new_sha descends from old_sha (I7 re-entry fact)."""
    _need_sha(old_sha, "old_sha")
    _need_sha(new_sha, "new_sha")
    p = _run(ctx, ("merge-base", "--is-ancestor", old_sha, new_sha), check=False)
    if p.returncode == 0:
        return True
    if p.returncode == 1:
        return False
    raise GitError(f"merge-base --is-ancestor: rc={p.returncode}: {_decode(p.stderr).strip()}",
                   ("merge-base",), p.returncode, _decode(p.stderr))


def first_parent_chain(ctx, old_sha, new_sha):
    """The commits on new_sha's first-parent line after old_sha (`rev-list --first-parent old..new`) — the
    Issue branch's own line: a merge of the base branch INTO it has the Issue commit as its first parent."""
    _need_sha(old_sha, "old_sha")
    _need_sha(new_sha, "new_sha")
    return [_need_sha(x, "rev-list") for x in git(ctx, "rev-list", "--first-parent", f"{old_sha}..{new_sha}").split()]


def effective_base(ctx, tip_refs, head_sha):
    """1.0.4 P1: (sha, ref) of a newer effective base, or None. After the base branch was merged into the Issue
    branch (GitHub "Update branch", `sprint sync`, a local `git merge main`), its commits are base, not this
    Issue's change: the candidate is merge-base(tip, HEAD) for each tip ref that exists (the local base branch,
    its remote-tracking ref). It is taken only when it strictly descends from the current effective base
    (ctx.base_sha — the base never moves back) and is not on HEAD's first-parent line after it (a commit of the
    Issue branch itself is never base: a merge the other way round, or a base branch that took the Issue's own
    commits, keeps the current base — fail-closed). The newest candidate wins."""
    _need_sha(head_sha, "head_sha")
    current = ctx.base_sha
    own = set(first_parent_chain(ctx, current, head_sha)) if current != head_sha else set()
    best = None
    for ref in tip_refs:
        p = _run(ctx, ("rev-parse", "--verify", "--quiet", ref + "^{commit}"), check=False)
        if p.returncode != 0:
            continue
        tip = _need_sha(_decode(p.stdout).strip(), ref)
        p = _run(ctx, ("merge-base", tip, head_sha), check=False)
        if p.returncode != 0:
            continue                      # unrelated histories
        mb = _need_sha(_decode(p.stdout).strip(), "merge-base")
        if mb == current or mb in own or not is_forward(ctx, current, mb):
            continue
        if best is None or is_forward(ctx, best[0], mb):
            best = (mb, ref)
    return best


def blob(ctx, rev, path):
    """(mode, sha, bytes) of `path` at `rev` via ls-tree + cat-file; None if absent.

    Control files (repo config, templates, role files, CLAUDE.md) are read ONLY this way
    from the recorded base SHA (S3); judge outputs only from the engine's commit (§7.6).
    `rev` must be a full SHA. A non-blob entry (directory, submodule) returns its mode and
    sha with `None` for the bytes; a symlink returns its target as bytes — callers check
    `is_regular_mode` before using the content.
    """
    _need_sha(rev, "rev")
    _need_relpath(path)
    raw = _decode(_git_bytes(ctx, "ls-tree", "-z", "--full-tree", rev, "--", path))
    entries = [e for e in raw.split("\0") if e]
    for e in entries:
        meta, _, name = e.partition("\t")
        if name != path:
            continue
        mode, typ, sha = meta.split()
        if typ != "blob":
            return (mode, sha, None)
        return (mode, sha, _git_bytes(ctx, "cat-file", "blob", sha))
    return None


def is_regular_mode(mode):
    """True for 100644 / 100755."""
    return mode in _REGULAR_MODES


ORPHAN_PREFIX_MIN = 6
"""1.5.0 features.delete-orphan-goldens: the shortest stem prefix orphan_facts looks a computed name up by (`stats_`)."""


def files_naming(ctx, rev, needle, skip=(), prefix=False, whole=True):
    """1.5.0 (features.delete-orphan-goldens): the tracked text files at `rev` whose content names `needle` (case
    kept; binary files skipped), sorted — the paths under a `skip` prefix left out (the engine's own working
    documents). 1.5.13 W2: named as a whole name (globs.names_path, any folder before it; `prefix`: a stem, anything
    after it) — `data.png` does not name `a.png`: `git grep -I -F` finds the lines holding the string, each line is
    then judged. `whole` False: any line holding the string (the fail-closed side — a reference at HEAD keeps the
    golden). GitError when git fails (rc other than 0 / 1 — 1 is "none") or prints a row it cannot read."""
    _need_sha(rev, "rev")
    p = _run(ctx, ("grep", "-z", "-I", "-F", "--no-textconv", "--no-color", "-e", needle, rev), check=False)
    if p.returncode == 1:
        return []
    if p.returncode != 0:
        err = _decode(p.stderr).strip()
        raise GitError(f"git grep {rev[:12]}: rc={p.returncode}: {err[:500]}", ("grep",), p.returncode, err)
    out, text, pos = set(), _decode(p.stdout), 0
    while pos < len(text):                       # rows `<rev>:<path>\0<line>\n`; a path may hold a newline
        nul = text.find("\0", pos)
        if nul == -1 or not text.startswith(rev + ":", pos):
            raise GitError(f"git grep {rev[:12]}: a row it cannot read: {text[pos:pos + 200]!r}", ("grep",), 0, "")
        end = text.find("\n", nul + 1)
        end = len(text) if end == -1 else end
        path, line, pos = text[pos + len(rev) + 1:nul], text[nul + 1:end], end + 1
        if path and not any(path.startswith(x) for x in skip) and (
                not whole or globs.names_path(line, needle, dirs=True, prefix=prefix)):
            out.add(path)
    return sorted(out)


def _tree_entries(ctx, rev, paths):
    """{path: (mode, sha)} of the given paths at `rev` (absent ones left out) — one ls-tree."""
    if not paths:
        return {}
    raw = _decode(_git_bytes(ctx, "ls-tree", "-z", "--full-tree", rev, "--", *paths))
    out = {}
    for e in raw.split("\0"):
        meta, _, name = e.partition("\t")
        if name:
            mode, _typ, sha = meta.split()
            out[name] = (mode, sha)
    return out


def orphan_facts(ctx, base_sha, head_sha, path, skip=()):
    """1.5.0 (features.delete-orphan-goldens, design v143/delete-dead-tests-design.md §3 A): who names the file `path`
    by its file name, at the recorded base and at `head_sha` — git facts only, the judgment is policy.allowance.orphaned.

    `names`: the file name (`stats_mixed.png`); when no file of the base names it, also its stem cut at the last `_` /
    `-` (`stats_times_` of `stats_times_dark.png`, at least ORPHAN_PREFIX_MIN long) — a name a test computes
    (`'stats_times_${mode}.png'`). `head_refs`: the files at `head_sha` that hold any of the names; `base_refs`:
    [{path, change}] the files at the base that held them, `change` what `head_sha` did to that file (deleted /
    modified / unchanged). The path itself and the paths under a `skip` prefix (the engine's working documents
    docs/specs/: an Issue's analysis names the files it deletes) are no reference. 1.5.13 W2: a name counts as a whole
    name at the base (files_naming — `data.png` does not name `a.png`; the stem only on its left), any holding of
    the string at HEAD (a reference left there refuses: the fail-closed side stays as wide as before). GitError
    propagates (the caller fails closed)."""
    name = path.rsplit("/", 1)[-1]
    names = [name]
    base = [p for p in files_naming(ctx, base_sha, name, skip) if p != path]
    if not base:
        stem = name.rsplit(".", 1)[0] if "." in name[1:] else name
        cut = max(stem.rfind("_"), stem.rfind("-"))
        if cut > 0 and cut + 1 >= ORPHAN_PREFIX_MIN:
            names.append(stem[:cut + 1])
            base = [p for p in files_naming(ctx, base_sha, names[1], skip, prefix=True) if p != path]
    head = sorted({p for n in names for p in files_naming(ctx, head_sha, n, skip, whole=False) if p != path})
    at_base, at_head = _tree_entries(ctx, base_sha, base), _tree_entries(ctx, head_sha, base)
    refs = [{"path": p, "change": "deleted" if p not in at_head else
             ("unchanged" if at_head[p] == at_base.get(p) else "modified")} for p in base]
    return {"path": path, "names": names, "head_refs": head, "base_refs": refs}


IMPORT_LINE_RE = re.compile(rb"^\s*(?:import\b|from\s+[\w.]+\s+import\b|export\b[^\n]*\bfrom\b|export\s+['\"])")
"""1.1.6 (F10): a module import / re-export line (JS / TS `import …`, `export … from`, Dart `import '…'` /
`export '…'`, Python `import …` / `from x import …`) — no assertion, no behaviour of a test."""


def removed_only(ctx, path, head_sha):
    """1.1.4 (jli #274; the runner's safety-net path checks, the leader's stopped.test_moves): True when `head_sha`
    holds `path` at the same path and mode as the recorded base, a regular file that changed, and apart from import
    lines its lines are the base's with some taken out and none added or changed (HEAD's other lines are a
    subsequence of the base's). 1.1.6 (F10): an import line may change, go or come (`import { t, withBase }` →
    `import { t }` when the removed tests took the last use of withBase — the commit gate and verification-frozen
    took that edit, this check alone refused it). Deleted, renamed, another type or mode, any other added or changed
    line → False."""
    b, h = blob(ctx, ctx.base_sha, path), blob(ctx, head_sha, path)
    if b is None or h is None or b[2] is None or h[2] is None or b[0] != h[0] or not is_regular_mode(h[0]):
        return False
    if b[2] == h[2]:
        return False
    base_lines = [x for x in b[2].splitlines() if not IMPORT_LINE_RE.match(x)]
    head_lines = [x for x in h[2].splitlines() if not IMPORT_LINE_RE.match(x)]
    if len(head_lines) > len(base_lines):
        return False
    it = iter(base_lines)
    return all(any(line == x for x in it) for line in head_lines)


def _check_regular_in_tree(ctx, path):
    """`path` (relative) is a regular file in the worktree, reached through real directories only."""
    _need_relpath(path)
    import stat as _stat
    cur = ctx.work_tree
    parts = path.split("/")
    for i, part in enumerate(parts):
        cur = os.path.join(cur, part)
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            raise UnsafePath(f"{path}: does not exist in the worktree") from None
        last = i == len(parts) - 1
        if last and not _stat.S_ISREG(st.st_mode):
            raise UnsafePath(f"{path}: not a regular file")
        if not last and not _stat.S_ISDIR(st.st_mode):
            raise UnsafePath(f"{path}: parent {part!r} is not a real directory")


def commit_paths(ctx, paths, message):
    """Engine commit of exactly `paths` (`--no-verify`, hooksPath=/dev/null). Returns the new SHA.

    Each path must be a regular file in the worktree reached through real directories
    (UnsafePath otherwise). Other staged changes stay out of the commit (`--only`). When the
    files already equal HEAD, nothing is committed and the current HEAD is returned. The
    commit is re-read: touching any path outside `paths` is a GitError.
    """
    paths = list(paths)
    if not paths:
        raise GitError("commit_paths: no paths")
    for p in paths:
        _check_regular_in_tree(ctx, p)
    if not isinstance(message, str) or not message.strip():
        raise GitError("commit_paths: empty message")
    before = head(ctx)
    git(ctx, "add", "--", *paths)
    if _run(ctx, ("diff", "--cached", "--quiet", before, "--", *paths), check=False).returncode == 0:
        return before
    git(ctx, "commit", "-q", "--no-verify", "--only", "-m", message, "--", *paths)
    after = head(ctx)
    touched = [x for x in _decode(_git_bytes(ctx, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z",
                                             "--no-renames", before, after)).split("\0") if x]
    extra = sorted(set(touched) - set(paths))
    if extra:
        raise GitError(f"engine commit {after} touched paths outside the list: {extra}")
    return after


def _check_push_target(ctx):
    if not is_fixed_url(ctx.remote_url):
        raise GitError(f"recorded remote URL is not a fixed URL: {ctx.remote_url!r} (S4)")
    _need_branch(ctx.branch)
    git(ctx, "check-ref-format", "refs/heads/" + ctx.branch)


def push(ctx, head_sha):
    """Push `<head_sha>:refs/heads/<branch>` to the recorded URL with --no-verify, no force.

    Raises RemoteDiverged on a non-fast-forward refusal. The caller runs the §4.4-3 check
    and outbound.check_push_range first. Any other refusal (hook declined, protected
    branch) is a GitError. Returns the porcelain status flag (` ` fast-forward, `*` new
    branch, `=` already up to date).
    """
    _need_sha(head_sha, "head_sha")
    _check_push_target(ctx)
    ref = "refs/heads/" + ctx.branch
    p = _run(ctx, ("push", "--no-verify", "--porcelain", "--no-recurse-submodules", ctx.remote_url,
                   f"{head_sha}:{ref}"), check=False, timeout=NETWORK_TIMEOUT_S)
    out, err = _decode(p.stdout), _decode(p.stderr)
    flag = None
    for line in out.splitlines():
        cols = line.split("\t")
        if len(cols) >= 3 and cols[1].endswith(":" + ref):
            flag, summary = cols[0], cols[2]
            break
    if flag == "!":
        if "non-fast-forward" in summary or "fetch first" in summary:
            raise RemoteDiverged(f"push of {head_sha[:12]} to {ref} refused: {summary}", err)
        raise GitError(f"push refused: {summary}: {err.strip()[:500]}", ("push",), p.returncode, err)
    if p.returncode != 0 or flag not in (" ", "*", "="):
        if "non-fast-forward" in err or "(fetch first)" in err:
            raise RemoteDiverged(f"push of {head_sha[:12]} to {ref} refused as non-fast-forward", err)
        raise GitError(f"push failed: rc={p.returncode} flag={flag!r}: {err.strip()[:500]}",
                       ("push",), p.returncode, err)
    return flag


def fetch(ctx):
    """`git fetch` from the recorded URL before a step that needs remote info (§7.6)."""
    _check_push_target(ctx)
    _shared(ctx.common_dir, lambda: _run(ctx, ("fetch", "--quiet", "--no-tags", "--no-recurse-submodules",
                                               "--no-write-fetch-head", ctx.remote_url, FETCH_REFSPEC),
                                         timeout=NETWORK_TIMEOUT_S))


class Diverged(GitError):
    """Stage 3 (E31): the remote Issue branch and the local one have both moved — `remote-diverged`."""


def fast_forward(ctx):
    """`resume --pr-review` (E31): fetch the recorded URL, then fast-forward the Issue worktree to the
    remote branch when the remote is strictly ahead (a human's commits). Returns
    {from, to, commits} or None (remote equal, behind, or missing). Never merges, never rewrites:
    both moved → Diverged; a dirty worktree → GitError (the engine never discards files). Hooks are
    off like every engine call (S4).
    """
    fetch(ctx)
    ref = "refs/remotes/origin/" + _need_branch(ctx.branch)
    p = _run(ctx, ("rev-parse", "--verify", "--quiet", ref + "^{commit}"), check=False)
    if p.returncode != 0:
        return None
    remote = _need_sha(_decode(p.stdout).strip(), "remote head")
    local = head(ctx)
    if remote == local or is_forward(ctx, remote, local):
        return None
    if not is_forward(ctx, local, remote):
        raise Diverged(f"remote {ctx.branch} {remote[:12]} and local {local[:12]} have diverged")
    if not tree_state(ctx)["clean"]:
        raise GitError("the Issue worktree is not clean — no fast-forward over uncommitted files")
    commits = len(_messages(ctx, local, remote))
    git(ctx, "merge", "--ff-only", "-q", "--no-edit", remote)
    if head(ctx) != remote:
        raise GitError("fast-forward did not reach the remote head")
    return {"from": local, "to": remote, "commits": commits}


def merge_base_tip(ctx, tip, message):
    """1.0.7 (word_app #1620): merge the base branch commit `tip` into the Issue worktree's HEAD — `--no-ff`, so the
    first parent stays the Issue's own line (effective_base takes `tip` as the new base, P1). Hooks are off (S4,
    `--no-verify` too). A conflict or a local file the merge would overwrite → the merge is aborted, HEAD unchanged,
    GitError. Returns the merge commit."""
    _need_sha(tip, "tip")
    if not isinstance(message, str) or not message.strip():
        raise GitError("merge_base_tip: empty message")
    before = head(ctx)
    p = _run(ctx, ("merge", "--no-ff", "--no-verify", "--no-edit", "-q", "-m", message, tip), check=False)
    if p.returncode != 0:
        if _run(ctx, ("rev-parse", "--verify", "--quiet", "MERGE_HEAD"), check=False).returncode == 0:
            _run(ctx, ("merge", "--abort"), check=False)
        err = _decode(p.stderr).strip() or _decode(p.stdout).strip()
        raise GitError(f"git merge {tip[:12]}: rc={p.returncode}: {err[:500]}", ("merge",), p.returncode, err)
    after = head(ctx)
    parents = git(ctx, "rev-list", "--parents", "-n", "1", after).split()
    if parents != [after, before, tip]:
        raise GitError(f"the merge of {tip[:12]} did not make a merge commit on {before[:12]} (got {parents})")
    return after


# --- stage 4: the base of a sprint member (H6, H10, D1) ---------------------------------------------

def checkout_common_dir(checkout, base_env=None):
    """1.5.1 MS-D1: (top, common dir) of a person's checkout — the main one or a linked worktree, whose `.git` is a
    gitfile (never `<checkout>/.git` as the git dir) —, both real paths. GitError unless `checkout` is the top of a git
    checkout."""
    checkout = os.path.realpath(_abspath(checkout, "checkout"))
    top = _plain_git(checkout, ["rev-parse", "--show-toplevel"], base_env)
    if os.path.realpath(top) != checkout:
        raise GitError(f"{checkout} is not the top of a git checkout (top: {top})")
    common = os.path.realpath(_plain_git(checkout, ["rev-parse", "--path-format=absolute", "--git-common-dir"], base_env))
    return checkout, common


def read_context(checkout, sha, base_env=None):
    """1.5.1 MS-D1: a GitContext of the repository of a person's checkout (main or linked worktree): its common dir,
    and as the work tree its MAIN checkout (the common dir's folder) — an engine worktree made from it lives under
    `<common>/worktrees/`, inside that main checkout, as the render expects. `sha` the commit read."""
    _top, common = checkout_common_dir(checkout, base_env)
    main = os.path.dirname(common)
    if os.path.basename(common) != ".git" or not os.path.isdir(main):
        raise GitError(f"{checkout}: its repository {common} has no main checkout (a bare repository)")
    return GitContext(common, common, main, main, sha, None, None, base_env=base_env)


def main_context(checkout, remote="origin", base_env=None):
    """A GitContext of a main checkout (no Issue worktree): its common dir, HEAD as the base, the push URL of
    `remote`. For the sprint supervisor, which reads objects and updates remote-tracking refs only."""
    checkout, common = checkout_common_dir(checkout, base_env)
    sha = _need_sha(_plain_git(checkout, ["rev-parse", "--verify", "HEAD^{commit}"], base_env), "HEAD")
    url = _plain_git(checkout, ["remote", "get-url", "--push", remote], base_env)
    if not is_fixed_url(url):
        raise GitError(f"push URL of {remote!r} is not a fixed URL: {url!r}")
    return GitContext(common, common, checkout, checkout, sha, url, None, base_env=base_env)


def fetch_branches(ctx, branches):
    """{branch: sha}: fetch exactly these branches into `refs/remotes/origin/<branch>` and read what arrived.
    No local branch, HEAD or FETCH_HEAD is touched. A missing branch or a failed fetch is a GitError."""
    if not is_fixed_url(ctx.remote_url):
        raise GitError(f"recorded remote URL is not a fixed URL: {ctx.remote_url!r} (S4)")
    for b in branches:
        _need_branch(b)
        git(ctx, "check-ref-format", "refs/heads/" + b)
    _shared(ctx.common_dir, lambda: _run(ctx, (
        "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", ctx.remote_url,
        *(f"+refs/heads/{b}:refs/remotes/origin/{b}" for b in branches)), timeout=NETWORK_TIMEOUT_S))
    return {b: _need_sha(git(ctx, "rev-parse", "--verify", f"refs/remotes/origin/{b}^{{commit}}").strip(), b)
            for b in branches}


TAG_FETCH_BATCH = 200      # explicit tag refspecs per `git fetch`
TAG_DIFFER_MAX = 20        # tags that differ between here and the remote, listed with their objects
ERR_TAIL_LINES = 8         # last lines of git's error output kept in a GitError of a network call
_BAD_TAG_RE = re.compile(r"[\x00-\x20\x7f:*?\[\\^~]|\.\.|@\{|^[./-]|[./]$|\.lock$|//|/\.")


def _err_tail(p):
    """The last ERR_TAIL_LINES non-empty lines of a failed call's stderr (else stdout) — git prints the reason
    (a `! [rejected]` line, `fatal: …`) last; at most 600 characters, the end kept."""
    text = _decode(p.stderr or b"").strip() or _decode(p.stdout or b"").strip()
    tail = " | ".join([l.strip() for l in text.splitlines() if l.strip()][-ERR_TAIL_LINES:])
    return ("…" + tail[-599:]) if len(tail) > 600 else (tail or "(git printed nothing)")


def remote_tags(ctx):
    """{name: (object, commit)} of the recorded URL's tags (`git ls-remote --tags`; `commit` = the peeled `^{}` sha,
    the object itself for a lightweight tag). Writes nothing. A failed call is a GitError with git's last lines."""
    if not is_fixed_url(ctx.remote_url):
        raise GitError(f"recorded remote URL is not a fixed URL: {ctx.remote_url!r} (S4)")
    p = _run(ctx, ("ls-remote", "--tags", ctx.remote_url), check=False, timeout=NETWORK_TIMEOUT_S)
    if p.returncode != 0:
        raise GitError(f"git ls-remote --tags {ctx.remote_url}: rc={p.returncode}: {_err_tail(p)}",
                       ("ls-remote",), p.returncode, _decode(p.stderr))
    objs, peeled = {}, {}
    for line in _decode(p.stdout).splitlines():
        sha, _, ref = line.partition("\t")
        if not _SHA_RE.match(sha) or not ref.startswith("refs/tags/"):
            continue
        name = ref[len("refs/tags/"):]
        if name.endswith("^{}"):
            peeled[name[:-3]] = sha
        else:
            objs[name] = sha
    return {n: (o, peeled.get(n, o)) for n, o in objs.items()}


def _local_tags(ctx):
    out = {}
    for line in git(ctx, "for-each-ref", "--format=%(objectname) %(refname)", "refs/tags").splitlines():
        sha, _, ref = line.partition(" ")
        if _SHA_RE.match(sha) and ref.startswith("refs/tags/"):
            out[ref[len("refs/tags/"):]] = sha
    return out


def _peeled(ctx, obj):
    p = _run(ctx, ("rev-parse", "--verify", "--quiet", obj + "^{}"), check=False)
    got = _decode(p.stdout).strip()
    return got if p.returncode == 0 and _SHA_RE.match(got) else None


def fetch_tags(ctx):
    """1.1.13 (word_app #2142): bring the recorded URL's tags that this checkout has not got into its own tag refs —
    for the read-only repository facts (history.repo_facts_md). Returns a report:
      {remote: number of remote tags, fetched: [names fetched now], failed: [git's reason per failed batch],
       not_fetched: [names of the failed batches], skipped: [remote names that are not plain tag names],
       differ: [{name, local, remote, local_commit, remote_commit}] (at most TAG_DIFFER_MAX), differ_total}.

    1.1.10 fetched `refs/tags/*:refs/tags/*` (never forced) in one call: a tag the remote re-made (same name, another
    annotated tag object — word_app v6.18.0, v6.17.3 …) was refused (`would clobber existing tag`), the whole call
    ended rc=1, and `--quiet` dropped the refusal line, so the facts said `FAILED (…: rc=1: )` on every run. Now:
    `git ls-remote --tags` lists the remote's tags; only the names this checkout has NO tag of are fetched, each by
    an explicit, never-forced refspec `refs/tags/<name>:refs/tags/<name>` (TAG_FETCH_BATCH per call, under the
    shared git lock, without `--quiet` so a failure keeps git's reason); a local tag is never written over (the
    checkout's refs/tags are the human's) — a tag whose object differs is reported in `differ` instead. No branch,
    HEAD or FETCH_HEAD is touched. GitError only when the remote cannot be listed; a failed batch is in `failed`."""
    remote = remote_tags(ctx)
    local = _local_tags(ctx)
    missing, skipped, differ = [], [], []
    for name in sorted(remote):
        obj, commit = remote[name]
        if name not in local:
            (skipped if _BAD_TAG_RE.search(name) else missing).append(name)
        elif local[name] != obj:
            differ.append(name)
    rep = {"remote": len(remote), "fetched": [], "failed": [], "not_fetched": [], "skipped": skipped,
           "differ": [], "differ_total": len(differ)}
    for name in differ[:TAG_DIFFER_MAX]:
        obj, commit = remote[name]
        rep["differ"].append({"name": name, "local": local[name], "remote": obj,
                              "local_commit": _peeled(ctx, local[name]), "remote_commit": commit})
    for i in range(0, len(missing), TAG_FETCH_BATCH):
        batch = missing[i:i + TAG_FETCH_BATCH]
        args = ("fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", ctx.remote_url,
                *(f"refs/tags/{n}:refs/tags/{n}" for n in batch))
        p = _shared(ctx.common_dir, lambda a=args: _run(ctx, a, check=False, timeout=NETWORK_TIMEOUT_S))
        if p.returncode == 0:
            rep["fetched"] += batch
            continue
        rep["failed"].append(f"rc={p.returncode}: {_err_tail(p)}")
        now = _local_tags(ctx)
        rep["fetched"] += [n for n in batch if now.get(n) == remote[n][0]]
        rep["not_fetched"] += [n for n in batch if now.get(n) != remote[n][0]]
    return rep


def remote_branch_sha(ctx, branch):
    """The sha of `branch` at the recorded URL, or None when it is not there (H10). Writes nothing."""
    if not is_fixed_url(ctx.remote_url):
        raise GitError(f"recorded remote URL is not a fixed URL: {ctx.remote_url!r} (S4)")
    ref = "refs/heads/" + _need_branch(branch)
    out = _decode(_run(ctx, ("ls-remote", "--heads", ctx.remote_url, ref), timeout=NETWORK_TIMEOUT_S).stdout)
    for line in out.splitlines():
        sha, _, name = line.partition("\t")
        if name == ref:
            return _need_sha(sha, "ls-remote")
    return None


def local_branch_sha(ctx, branch):
    """The sha of the local `branch` (refs/heads/, shared by every worktree of the repository), or None when there
    is no such branch. Writes nothing."""
    ref = "refs/heads/" + _need_branch(branch)
    p = _run(ctx, ("rev-parse", "--verify", "--quiet", ref + "^{commit}"), check=False)
    if p.returncode != 0:
        return None
    return _need_sha(_decode(p.stdout).strip(), ref)


def control_changes(ctx, base_sha, head_sha, issue):
    """D1: the control files (§7.6, for Issue `issue`) that differ between merge-base(base, head) and head — a
    stack base is read as trusted settings (S3), so there may be none. Sorted paths."""
    _need_sha(base_sha, "base_sha")
    _need_sha(head_sha, "head_sha")
    mb = _need_sha(git(ctx, "merge-base", base_sha, head_sha).strip(), "merge-base")
    out = set()
    for _, path, old in _name_status(ctx, mb, head_sha):
        for p in (path, old):
            try:
                if p and globs.is_control_file(p, issue):
                    out.add(p)
            except ValueError:
                out.add(p)                  # a path the rules cannot judge is never "unchanged"
    return sorted(out)


def diff_text(ctx, head_sha):
    """`git diff -a merge-base..HEAD` — the push scan input.

    `--no-renames` so a renamed file shows its whole content (the scan must see every line
    that leaves), `--no-ext-diff --no-textconv --no-color` so no configured program runs.
    """
    mb = merge_base(ctx, head_sha)
    return git(ctx, "diff", "-a", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames",
               "--ignore-submodules=none", f"{mb}..{head_sha}")


REVIEW_DIFF_ARGS = ("diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames", "--ignore-submodules=none")


def review_diff_text(ctx, head_sha):
    """The review diff (in:review.diff): `diff_text` without `-a`, so a binary file is one
    "Binary files … differ" line (P5 real run: golden PNGs filled the review input with bytes).
    The push scan keeps `diff_text` (it must see every byte that leaves)."""
    mb = merge_base(ctx, head_sha)
    return git(ctx, *REVIEW_DIFF_ARGS, f"{mb}..{head_sha}")


def interdiff_text(ctx, from_sha, head_sha):
    """1.2.0 L9: in/review.interdiff — the review diff's form (REVIEW_DIFF_ARGS) from the commit a review passed at to
    `head_sha` (replay reads a checkout with the same arguments)."""
    _need_sha(from_sha, "from_sha")
    _need_sha(head_sha, "head_sha")
    return git(ctx, *REVIEW_DIFF_ARGS, f"{from_sha}..{head_sha}")


def log_text(ctx, head_sha):
    """`git log --format=%an%n%ae%n%B merge-base..HEAD` — the push scan input (§7.6)."""
    mb = merge_base(ctx, head_sha)
    return git(ctx, "log", "--no-color", "--format=%an%n%ae%n%B", f"{mb}..{head_sha}")


def detached_worktree(ctx, path, sha):
    """`worktree add --detach <path> <sha>` and a GitContext pinned to it (same base, no push
    target). For the verify-gate temp tree and the I8 base run."""
    _need_sha(sha, "sha")
    path = _abspath(path, "path")
    if os.path.lexists(path):
        raise GitError(f"temporary worktree path already exists: {path}")
    _shared(ctx.common_dir, lambda: git(ctx, "worktree", "add", "-q", "--detach", path, sha),
            retry_ok=lambda: not os.path.lexists(path))
    path = os.path.realpath(path)
    admin = _resolve_admin(path, os.path.realpath(ctx.common_dir))
    return GitContext(admin, ctx.common_dir, path, ctx.main_checkout, ctx.base_sha, None, None,
                      base_env=ctx.base_env, recorded_base=ctx.recorded_base)


def temp_tree_for_gate(ctx, head_sha, path):
    """verify-gate (§2.1, F5): `worktree add --detach <path> <base>` + `read-tree -m -u <base> <head>`.

    <base> is merge-base(recorded base, head) (S5). Afterwards the temp tree's HEAD is the
    base, its index and files are `head_sha`'s tree, so `diff --cached` = base..head.
    Returns the GitContext of the temp tree (remove it with remove_worktree).
    """
    mb = merge_base(ctx, head_sha)
    tmp = detached_worktree(ctx, path, mb)
    try:
        git(tmp, "read-tree", "-m", "-u", mb, head_sha)
    except Exception:
        remove_worktree(ctx, tmp.work_tree)
        raise
    return tmp


def remove_worktree(ctx, path):
    """Remove a temporary worktree (verify-gate, I8 base run). Never the Issue worktree or the main checkout."""
    path = os.path.realpath(_abspath(path, "path"))
    if path in (os.path.realpath(ctx.work_tree), os.path.realpath(ctx.main_checkout)):
        raise GitError(f"refusing to remove {path}: it is the Issue worktree or the main checkout")
    _shared(ctx.common_dir, lambda: git(ctx, "worktree", "remove", "--force", "--force", path))
