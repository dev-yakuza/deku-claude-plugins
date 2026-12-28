"""1.3.0 E2: `engine.py evidence run` — the helper a PERSON runs in a terminal for a human-evidence stop.

It runs the engine's tree and the request's command outside the sandbox and leaves the envelope; it never judges
(the engine does, at `resume --evidence`). The order (design §4.1 step 5):
  1. a waiting request (state.human_evidence and the human-evidence stop) — none: nothing to do;
  2. a terminal: stdin and stdout are TTYs (Claude's Bash is not one) — else refused;
  3. the request shown — every run file in full (red), the branch's `diff --stat` and the files (green), the command,
     "this code was written by a role and runs OUTSIDE the sandbox on your machine" — and the person types the
     request id, else nothing runs;
  4. under the machine-wide heavy lock (H22): a temporary worktree in <engine home>/tmp/ (never the person's
     checkout): red = the recorded base + the files (runner._overlay_apply, checked against
     humanevidence.overlay_tree), green = the Issue HEAD; `setup` then the command (runner.run_plain — no sandbox),
     the runs humanevidence.next_run gives, with the credential variables of the engine's scrub list removed;
  5. the envelope (sealed with the engine home's key) and the logs in the Issue's records; the temporary trees removed.
     1.5.9 E: tmp/he-<hex>/owner.json names the helper's pid — a helper killed with its terminal leaves its trees,
     and `records worktrees --apply --evidence-trees` removes them for a person once that pid is gone.

Only this module may call runner.run_plain (test_architecture_baseline.PlainRun).
"""

import fcntl
import fnmatch
import hashlib
import os
import platform
import secrets
import shutil
import stat
import sys

from . import codes, defaults, fsafe, gitops, humanevidence as he, paths as pathsmod, runner, store

EXIT_OK, EXIT_REFUSED = 0, 4
TMP_PREFIX = "he-"
OWNER_JSON = "owner.json"
"""1.5.9 E: <engine home>/tmp/he-<hex>/owner.json — the helper's pid, written before any tree is made, and flock-ed
(LOCK_EX) by the helper with that descriptor handed to every command it runs (runner.run_plain keep_fds): a command
runs in its own session, so it can outlive a helper killed with its terminal — the lock is free only when the
helper and all its commands are gone. A tree whose lock is free and whose pid does not run is what `records
worktrees` lists for a person (worktrees.evidence_trees)."""
SCRUB_EXTRA = ("CLAUDE_*", pathsmod.ENV_ENGINE_HOME)
"""Removed from the run's environment besides defaults.ENV_SCRUB_PATTERNS (the CLI's config dir, the engine home)."""
NOT_TTY = ("refused: the evidence helper runs only in a terminal (stdin and stdout a TTY) — run it yourself, not from "
           "the Claude conversation")
WARNING = ("This code was written by a role and runs OUTSIDE the sandbox on your machine (network, files, your "
           "credentials but the scrubbed ones). Read it first. Follow the repository's own e2e cautions (a real "
           "service URL, test accounts).")


class HelperError(Exception):
    """The helper could not run as specified (a tree, a lock, a log) — nothing was attached."""


def is_tty(stdin=None, stdout=None):
    """True when both ends are terminals (os.isatty of their descriptors)."""
    try:
        return os.isatty((stdin or sys.stdin).fileno()) and os.isatty((stdout or sys.stdout).fileno())
    except (AttributeError, OSError, ValueError):
        return False


def run_env(environ):
    """The person's environment minus the credential names the engine scrubs (defaults.ENV_SCRUB_PATTERNS +
    SCRUB_EXTRA)."""
    pats = tuple(defaults.ENV_SCRUB_PATTERNS) + SCRUB_EXTRA
    return {k: v for k, v in environ.items() if not any(fnmatch.fnmatchcase(k, p) for p in pats)}


def machine():
    """OS and architecture only — no host name, user name or home path (the pull request names it)."""
    return f"{platform.system()} {platform.machine()}".strip()[:80]


def waiting(state):
    """The waiting request of a human-evidence stop, or None."""
    stop = (state or {}).get("stop") or {}
    req = (state or {}).get("human_evidence")
    if stop.get("reason") != codes.StopReason.HUMAN_EVIDENCE.value or not isinstance(req, dict):
        return None
    return req


def _show(out, ctx, request):
    out.write(f"human evidence request {request['request']} — step `{request['step']}`, expect {request['expect']} "
              f"(outside check `{request['check']}`)\n\n{WARNING}\n\n")
    if request["expect"] == he.EXPECT_GREEN:
        out.write(f"the whole Issue branch runs (recorded base {request['base_sha'][:12]}..{request['head_sha'][:12]}):\n")
        out.write(gitops.git(ctx, "diff", "--stat", "--no-ext-diff", request["base_sha"], request["head_sha"]) + "\n")
    for f in request["files"]:
        if not f.get("blob"):
            out.write(f"--- {f['path']}: removed\n")
            continue
        got = gitops.blob(ctx, request["head_sha"], f["path"])
        text = got[2].decode("utf-8", "replace") if got and got[2] is not None else "(not readable)"
        out.write(f"--- {f['path']} ---\n{text}{'' if text.endswith(chr(10)) else chr(10)}")
    out.write(f"\nsetup: {request['setup'] or '—'}\ncommand: {request['command']}\n"
              + (f"recorded base (files that exist there): {request['base_command']}\n" if request.get("base_command")
                 else ""))


def _fresh_dir(path, root):
    """An empty folder at `path` (below `root`): an old one of the helper's is removed first (never through a link)."""
    if os.path.lexists(path):
        st = os.lstat(path)
        if not stat.S_ISDIR(st.st_mode):
            raise HelperError(f"{path} is not a folder")
        shutil.rmtree(path)
    fsafe.make_dirs(path, root=root)


def _tree(ctx, request, name, where):
    """A temporary worktree for run `name` → (GitContext, the tree id the runs must leave as it is)."""
    if name in (he.BASE_1, he.BASE_2):
        t = gitops.detached_worktree(ctx, where, request["base_sha"])
        return t, he.head_tree(ctx, request["base_sha"])
    if request["expect"] == he.EXPECT_GREEN:
        t = gitops.detached_worktree(ctx, where, request["head_sha"])
        return t, he.head_tree(ctx, request["head_sha"])
    t = gitops.detached_worktree(ctx, where, request["base_sha"])
    got = runner._overlay_apply(t, request["head_sha"], request["files"])
    want = he.overlay_tree(ctx, request["base_sha"], request["files"])
    if got != want:
        raise HelperError(f"the overlay tree {got} is not the request's {want}")
    return t, want


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def _clean(t, tree):
    st = runner._overlay_state(t, tree)
    return st["clean"]


def _fds(lock):
    """1.5.9 E: the owner.json lock a command inherits (none in a call without one)."""
    return () if lock is None else (lock,)


def _one(request, name, t, tree, ready, folder, tmp, env, records_root, lock=None):
    """`setup` (while this tree has not had a green one) then the command → (envelope entry, RunResult, ready)."""
    timeout = request["timeout_s"]
    started = store.now_ts()
    parts, ran, result = [], he.TEST, None
    if request.get("setup") and not ready:
        slog = os.path.join(tmp, f"{name}-setup.log")
        r = runner.run_plain(request["setup"], t.work_tree, env, timeout, slog, tmp, keep_fds=_fds(lock))
        parts.append(slog)
        if not r.green:
            ran, result = he.SETUP, r
        else:
            ready = True
    elif not request.get("setup"):
        ready = True
    if result is None:
        clog = os.path.join(tmp, f"{name}-command.log")
        result = runner.run_plain(he.run_command(request, name), t.work_tree, env, timeout, clog, tmp,
                                  keep_fds=_fds(lock))
        parts.append(clog)
    finished = store.now_ts()
    data = b"".join(_read(p) for p in parts)
    log = os.path.join(folder, f"{name}.log")
    fsafe.write_bytes(log, data, root=records_root, mode=0o600)
    entry = {"name": name, "ran": ran, "started_at": started, "finished_at": finished,
             "exit_code": result.exit_code, "timed_out": result.timed_out, "tree_clean": _clean(t, tree),
             "log": f"{name}.log", "log_sha256": hashlib.sha256(data).hexdigest()}
    return entry, runner.RunResult(result.exit_code, result.timed_out, log, result.duration_s), ready


def run_request(paths, ctx, request, repo, issue, environ, engine_version):
    """Steps 4-5 of the module docstring → the envelope path. The caller has checked the TTY and the typed id."""
    k = he.key(paths.engine_home, create=True)
    folder = he.request_dir(paths, request["request"])
    _fresh_dir(folder, paths.issue_dir)
    tmp_root = os.path.join(paths.engine_home, "tmp")
    tag = f"{TMP_PREFIX}{secrets.token_hex(6)}"     # 1.5.3 N5: not the request id (he-<N>-<step>-<k>: `test`, `lint` …)
    tmp = os.path.join(tmp_root, tag)
    fsafe.make_dirs(tmp, root=paths.engine_home)
    owner = os.path.join(tmp, OWNER_JSON)                                                         # 1.5.9 E
    fsafe.write_json(owner, {"pid": os.getpid(), "started_at": store.now_ts(), "repo": repo, "issue": int(issue)},
                     root=paths.engine_home)
    lock = os.open(owner, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
    fcntl.flock(lock, fcntl.LOCK_EX)
    env = run_env(environ)
    done, trees = [], {}
    queue = runner.HeavyQueue(pathsmod.heavy_run_lock(paths.engine_home))
    try:
        with queue.hold():
            while True:
                name = he.next_run(request, done)
                if name is None:
                    break
                key_ = "base" if name in (he.BASE_1, he.BASE_2) else "run"
                if key_ not in trees:
                    trees[key_] = list(_tree(ctx, request, name, os.path.join(tmp, f"tree-{key_}"))) + [False]
                t, tree, ready = trees[key_]
                entry, r, trees[key_][2] = _one(request, name, t, tree, ready, folder, tmp, env, paths.issue_dir,
                                                lock)
                done.append((entry, r))
    finally:
        for t, _, _ in trees.values():
            try:
                gitops.remove_worktree(ctx, t.work_tree)
            except gitops.GitError:
                pass
        shutil.rmtree(tmp, ignore_errors=True)
        os.close(lock)
    envelope = {"format": he.FORMAT, "kind": he.KIND, "request": request["request"], "nonce": request["nonce"],
                "repo": repo, "issue": int(issue), "step": request["step"], "expect": request["expect"],
                "base_sha": request["base_sha"], "head_sha": request["head_sha"],
                "tree": he.expected_tree(ctx, request),
                "files": [{"path": f["path"], "blob": f.get("blob")} for f in request["files"]],
                "setup": request["setup"], "command": request["command"], "runs": [e for e, _ in done],
                "end_clean": all(e["tree_clean"] for e, _ in done),
                "machine": {"os": machine(), "outside_sandbox": True},
                "helper": {"engine_version": str(engine_version)[:40], "tty": True}}
    path = he.envelope_path(paths, request["request"])
    fsafe.write_json(path, he.seal(k, envelope), root=paths.issue_dir)
    return path


def run(repo, issue, environ, out, *, stdin=None, tty=None, engine_version="unknown", attach=None):
    """`engine.py evidence run` → exit code. `tty` (tests): a callable for the terminal check (default is_tty);
    `stdin`: where the typed answers come from; `attach(path)` (None: print the resume line) — after a run, asked."""
    stdin = stdin or sys.stdin
    paths = pathsmod.EnginePaths(pathsmod.engine_home(environ), repo, issue)
    state = store.load_state(paths)
    request = waiting(state)
    if request is None:
        out.write(f"nothing waits for a person's run on {repo}#{issue} (no human-evidence stop)\n")
        return EXIT_OK
    if not (tty or is_tty)():
        out.write(NOT_TTY + "\n")
        return EXIT_REFUSED
    ctx = gitops.GitContext.from_state(state, base_env=environ)
    _show(out, ctx, request)
    out.write(f"\ntype the request id ({request['request']}) to run it outside the sandbox: ")
    out.flush()
    if stdin.readline().strip() != request["request"]:
        out.write("not run (the id was not typed)\n")
        return EXIT_REFUSED
    try:
        path = run_request(paths, ctx, request, repo, issue, environ, engine_version)
    except (HelperError, runner.RunnerError, gitops.GitError, fsafe.UnsafePath, he.Refused) as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    out.write(f"envelope: {path}\n")
    if attach is None:
        out.write(f"attach it: /gld resume {issue} --evidence {path}\n")
        return EXIT_OK
    out.write("attach now? [Y/n] ")
    out.flush()
    if stdin.readline().strip().lower() in ("", "y", "yes"):
        return attach(path)
    out.write(f"not attached — later: /gld resume {issue} --evidence {path}\n")
    return EXIT_OK
