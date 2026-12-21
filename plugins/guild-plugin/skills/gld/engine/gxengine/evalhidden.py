"""1.3.0 V2: the hidden tests of an evaluation case — the tests the merged PR that closed the Issue added or changed
(design/guild/24-redesign/v130/v1-eval-evolve-design.md §1). They are not in the repository while the engine runs
(the case's base); after the run they are written over the run's branch and run, and the run is Solved when they
pass. This module holds what is read from git about them — no session, no network:

  pr_changes     the merged PR's change: `git diff --name-status --no-renames <base> <merged>` (read only)
  split_tests    its test files (runnable: a test by the repository's rules or the name rule — policy.paths
                 classify(...).issue_test — whose file name is a test's, TEST_FILE_RE) and the support files the tests
                 may need (other added / changed files a test rule names or a test folder holds: helpers, fixtures)
  imports_of     the paths one test file imports, statically: dart `import 'package:<pkg>/<rest>'` (→ some
                 `<…>/lib/<rest>` of the tree) and relative `import '<rel>'`; ts / js relative `import … from './x'`,
                 `import './x'`, `require('./x')`, `vi.mock` / `jest.mock('./x')` (with the usual extensions and
                 /index); python `from a.b import c` / `import a.b` (a/b.py or a/b/__init__.py at the root or under
                 src/). A package import that is no file of the tree is not followed
  kind_of        behavior — every import it resolves is a path the base has; api — one is a file the PR created
                 (another name for it would fail the test though the behaviour is right: reported, never scored); a
                 new test helper or fixture is written with the tests, so importing one is no api.
                 A symbol the PR added to an existing file is not seen (a known limit: F2P and the control decide)
  command_for    the command template by the first test's language and the nearest manifest of that language above
                 it: a dart test → pubspec.yaml → `flutter test {files}` (a package.json beside it — word_app's root
                 tooling — is not the test's: the real-record trial of 12-08); a ts / js test → package.json →
                 `pnpm --filter <name> exec vitest run {files}` (jest: `… exec jest {files}`, else
                 `pnpm --filter <name> test -- {files}`); a python test → `python3 -m pytest {files}`; cwd = the
                 manifest's folder (None: the root). None when no kind is known — a person fills it
  hidden_block   the case's `hidden` (schemas/evalset-case `hidden`) of one merged PR, `verified` null
  expand         the command with {files} filled (paths relative to cwd, shell-quoted)

1.3.0 V4 / V5 — writing and running them (evalrun's `evalset hidden verify` and the run after the engine):
  overlay        every hidden file (its blob) and support file (merged_sha:path) written into a tree, never through a
                 link or out of it; → the paths the tree's branch had changed too (overlaid_branch_file)
  ShellRun       the command in a plain shell from the tree (tests, and nothing else)
  SrtRun         the command through the run boundary: runner.run_named with a run render of the tree (srt, the
                 machine's heavy-run lock, a records folder of its own under the work folder) — the way an Issue's
                 run step and base-check run a repository command

Layer: apps (L4): replay (git), repoconfig (the settings at the merged commit), policy.paths (what a test is),
runner / gitops / fsafe (writing and running them). evalset and evalrun import it; no engine module does.
"""

import json
import os
import posixpath
import re
import shlex
import subprocess
import time

from . import fsafe, gitops, paths as pathsmod, replay as replaymod, repoconfig, runner as runnermod
from .policy import paths as policypaths

BEHAVIOR, API = "behavior", "api"
KINDS = (BEHAVIOR, API)
FILES = "{files}"
TEST_FILE_RE = re.compile(r"_test\.[A-Za-z0-9]+$|\.test\.[A-Za-z0-9]+$|\.spec\.[A-Za-z0-9]+$|\.cy\.[A-Za-z0-9]+$|"
                          r"(^|/)test_[^/]*\.py$|[A-Za-z0-9]Tests?\.(cs|swift|java|kt)$")
"""A test FILE (one a runner runs): policy.paths.NAME_TEST_RE without its folder alternative — a helper or fixture
under test/ is a test path by that rule, but no runner runs it."""
SUPPORT_DIR = re.compile(r"(^|/)(fixtures?|__fixtures__|__snapshots__|__mocks__|testdata|test_data|mocks?)/")
DART_IMPORT = re.compile(r"""^\s*(?:import|export|part)\s+['"]([^'"]+)['"]""", re.M)
TS_IMPORT = re.compile(r"""(?:^|[;\s])(?:import|export)\s+(?:[^'";]*?\sfrom\s+)?['"](\.{1,2}/[^'"]+)['"]|"""
                       r"""(?:require|import|(?:vi|jest)\.mock)\(\s*['"](\.{1,2}/[^'"]+)['"]""", re.M)
PY_IMPORT = re.compile(r"^\s*(?:from\s+([A-Za-z_][\w.]*)\s+import\b|import\s+([A-Za-z_][\w.]*))", re.M)
TS_EXT = ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", "/index.ts", "/index.tsx", "/index.js", "/index.jsx")
TS_FILE = re.compile(r"\.(?:[cm]?[jt]sx?)$")
MAX_TEXT_BYTES = 2 * 1024 * 1024
NO_COMMAND = None


class HiddenError(Exception):
    pass


# --- git (read only) ---------------------------------------------------------------------------------------------------

def _git(cwd, *args, environ=None, check=True):
    try:
        return replaymod._git(cwd, *args, environ=environ, check=check)
    except replaymod.ReplayError as e:
        raise HiddenError(str(e)) from None


def pr_changes(checkout, base, merged, environ=None):
    """[(status letter, path)] of base..merged (A added, M modified, D deleted, T type change), renames split."""
    p = _git(checkout, "diff", "--name-status", "--no-renames", "-z", base, merged, environ=environ)
    parts = [x for x in p.stdout.decode("utf-8", "surrogateescape").split("\0")]
    out = []
    for i in range(0, len(parts) - 1, 2):
        if parts[i]:
            out.append((parts[i][0], parts[i + 1]))
    return out


def tree_files(checkout, sha, environ=None):
    """Every file path of commit `sha`."""
    p = _git(checkout, "ls-tree", "-r", "-z", "--name-only", sha, environ=environ)
    return {x for x in p.stdout.decode("utf-8", "surrogateescape").split("\0") if x}


def blob_of(checkout, sha, path, environ=None):
    p = _git(checkout, "rev-parse", "--verify", "--quiet", f"{sha}:{path}", environ=environ, check=False)
    out = p.stdout.decode("ascii", "replace").strip()
    return out if p.returncode == 0 and re.match(r"\A[0-9a-f]{40}\Z", out) else None


def text_at(checkout, sha, path, environ=None):
    """The text of `path` at commit `sha`, or None (no such file, binary, too large)."""
    p = _git(checkout, "cat-file", "blob", f"{sha}:{path}", environ=environ, check=False)
    if p.returncode != 0 or len(p.stdout) > MAX_TEXT_BYTES:
        return None
    try:
        return p.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None


def config_at(checkout, sha, environ=None):
    """The repository settings at `sha` (repoconfig), or None (none there, or refused)."""
    text = text_at(checkout, sha, repoconfig.CONFIG_PATH, environ)
    if text is None:
        return None
    try:
        return repoconfig.RepoConfig.from_text(text)
    except (repoconfig.ConfigError, ValueError):
        return None


# --- what is a test ----------------------------------------------------------------------------------------------------

def is_test_file(path, cfg=None):
    return bool(policypaths.classify(path, cfg).issue_test and TEST_FILE_RE.search(path))


def split_tests(changes, cfg=None):
    """(test files, support files) of a PR's change — added or changed paths only (a deleted test hides nothing)."""
    kept = [p for s, p in changes if s in ("A", "M", "T")]
    tests = sorted(p for p in kept if is_test_file(p, cfg))
    support = sorted(p for p in kept if p not in tests
                     and (policypaths.classify(p, cfg).issue_test or SUPPORT_DIR.search(p)))
    return tests, support


# --- imports -----------------------------------------------------------------------------------------------------------

def _norm(path):
    n = posixpath.normpath(path)
    return None if n.startswith("../") or n == ".." or n.startswith("/") else n


def _dart(path, text, files):
    out = []
    for spec in DART_IMPORT.findall(text):
        if spec.startswith("dart:"):
            continue
        if spec.startswith("package:"):
            rest = spec[len("package:"):].split("/", 1)
            if len(rest) != 2:
                continue
            tail = "lib/" + rest[1]
            hits = sorted(f for f in files if f == tail or f.endswith("/" + tail))
            out.append((spec, hits[0] if len(hits) == 1 else (hits or [None])[0]))
            continue
        out.append((spec, _norm(posixpath.join(posixpath.dirname(path), spec))))
    return out


def _ts(path, text, files):
    out = []
    for a, b in TS_IMPORT.findall(text):
        spec = a or b
        base = _norm(posixpath.join(posixpath.dirname(path), spec))
        got = None
        if base is not None:
            got = next((base + ext for ext in TS_EXT if base + ext in files), None)
        out.append((spec, got or base))
    return out


def _py(path, text, files):
    out = []
    for a, b in PY_IMPORT.findall(text):
        mod = (a or b).replace(".", "/")
        got = None
        for root in ("", "src/"):
            for cand in (f"{root}{mod}.py", f"{root}{mod}/__init__.py"):
                if cand in files:
                    got = cand
                    break
            if got:
                break
        if got:
            out.append((a or b, got))
    return out


def imports_of(path, text, files):
    """[(import as written, repository path it resolves to or None)] of one test file; `files` = the paths of the
    tree the file is read from (the merged commit's)."""
    if path.endswith(".dart"):
        return _dart(path, text, files)
    if TS_FILE.search(path):
        return _ts(path, text, files)
    if path.endswith(".py"):
        return _py(path, text, files)
    return []


def _test_side(path, cfg=None):
    """A test helper or fixture (written with the hidden tests, so importing a new one is no api)."""
    return bool(policypaths.classify(path, cfg).issue_test or SUPPORT_DIR.search(path))


def kind_of(path, text, base_files, merged_files, cfg=None):
    """(kind, [imported paths the base does not have]) — api when one is a file of the merged tree the base lacks
    (a new test helper or fixture is written with the tests: not counted)."""
    new = sorted({got for _, got in imports_of(path, text or "", merged_files)
                  if got and got in merged_files and got not in base_files and got != path
                  and not _test_side(got, cfg)})
    return (API if new else BEHAVIOR), new


# --- the command -------------------------------------------------------------------------------------------------------

def _nearest(path, files, name):
    d = posixpath.dirname(path)
    while True:
        cand = posixpath.join(d, name) if d else name
        if cand in files:
            return d or None
        if not d:
            return False
        d = posixpath.dirname(d)


def command_for(tests, files, read):
    """(cmd, cwd) for the test files, or (None, None) when the repository kind is not known. `read(path)` = a
    manifest's text at the merged commit (or None)."""
    if not tests:
        return NO_COMMAND, None
    first = tests[0]
    if first.endswith(".dart"):                  # a dart test is flutter's, whatever package.json sits above it
        pub = _nearest(first, files, "pubspec.yaml")
        return (f"flutter test {FILES}", pub) if pub is not False else (NO_COMMAND, None)
    if first.endswith(".py"):
        return f"python3 -m pytest {FILES}", None
    pkg = _nearest(first, files, "package.json") if TS_FILE.search(first) else False
    if pkg is not False:
        text = read(posixpath.join(pkg, "package.json") if pkg else "package.json")
        try:
            manifest = json.loads(text) if text else {}
        except ValueError:
            manifest = {}
        name = manifest.get("name") if isinstance(manifest, dict) else None
        deps = {}
        for k in ("dependencies", "devDependencies"):
            if isinstance(manifest.get(k), dict):
                deps.update(manifest[k])
        scripts = json.dumps(manifest.get("scripts") or {})
        target = f"pnpm --filter {shlex.quote(name)}" if isinstance(name, str) and name else "pnpm"
        if "vitest" in deps or "vitest" in scripts:
            return f"{target} exec vitest run {FILES}", pkg
        if "jest" in deps or "jest" in scripts:
            return f"{target} exec jest {FILES}", pkg
        return f"{target} test -- {FILES}", pkg
    return NO_COMMAND, None


def expand(cmd, files, cwd=None):
    """`cmd` with {files} = the paths relative to `cwd` (repository-relative; None: the root), shell-quoted."""
    rel = [posixpath.relpath(f, cwd) if cwd else f for f in files]
    return cmd.replace(FILES, " ".join(shlex.quote(r) for r in rel))


# --- one merged PR -----------------------------------------------------------------------------------------------------

def hidden_block(checkout, base, merged, pr=None, environ=None, human_touched=(), change_base=None):
    """(the case's `hidden` or None, [notes]) of the PR merged as `merged` — read only. `base` = the case's base (the
    tree the engine starts from: an import of a path it lacks is api); `change_base` = where the PR's own change
    starts (a squash commit's parent, a merge's merge-base; default `base`) — only the tests the PR itself changed are
    hidden, never another PR's merged between. `human_touched` = the test paths changed after the PR at a person's
    request (preferred among equals)."""
    notes = []
    change_base = change_base or base
    for sha in {base, merged, change_base}:
        if not replaymod._reachable(checkout, sha, environ):
            return None, [f"{sha} is not a commit of {checkout}"]
    cfg = config_at(checkout, merged, environ)
    changes = pr_changes(checkout, change_base, merged, environ)
    tests, support = split_tests(changes, cfg)
    if not tests:
        return None, ["the merged PR changed no test file"]
    base_files, merged_files = tree_files(checkout, base, environ), tree_files(checkout, merged, environ)
    files = []
    for t in tests:
        blob = blob_of(checkout, merged, t, environ)
        if blob is None:
            notes.append(f"{t}: no blob at {merged[:12]}")
            continue
        kind, new = kind_of(t, text_at(checkout, merged, t, environ), base_files, merged_files, cfg)
        row = {"path": t, "blob": blob, "kind": kind}
        if t in set(human_touched):
            row["human_touched"] = True
        files.append(row)
        if new:
            notes.append(f"{t}: api — imports {', '.join(new[:3])} (new in the PR)")
    if not files:
        return None, notes
    cmd, cwd = command_for(tests, merged_files, lambda p: text_at(checkout, merged, p, environ))
    if cmd is None:
        cmd = "FILL-ME " + FILES
        notes.append("no test command known for this repository kind — fill hidden.cmd (and cwd)")
    if not any(f["kind"] == BEHAVIOR for f in files):
        notes.append("no behavior file: Solved cannot be scored for this case")
    block = {"merged_sha": merged, "pr": pr, "files": files, "support": support, "cmd": cmd, "cwd": cwd,
             "verified": None}
    return block, notes


# --- 1.3.0 V4 / V5: writing and running ------------------------------------------------------------------------------

HIDDEN_TIMEOUT_S = 1800
HIDDEN_STEP = "hidden-tests"


def _blob_bytes(tree, spec, environ):
    p = _git(tree, "cat-file", "blob", spec, environ=environ, check=False)
    if p.returncode != 0:
        raise HiddenError(f"no blob {spec} (the user's checkout must hold the merged commit)")
    return p.stdout


def overlay(tree, block, environ=None, changed=()):
    """Write the block's test files (by blob) and support files (merged_sha:path) into `tree` (a work tree whose git
    reads the user's objects); → [paths `changed` (the tree branch's own change) holds too], sorted."""
    root = os.path.realpath(tree)
    written = []
    rows = [(f["path"], f["blob"]) for f in block["files"]] + [(p, f"{block['merged_sha']}:{p}")
                                                               for p in block.get("support") or ()]
    for rel, spec in rows:
        if _norm(rel) != rel:
            raise HiddenError(f"hidden path {rel!r} is not a plain repository path")
        data = _blob_bytes(root, spec, environ)
        target = os.path.join(root, *rel.split("/"))
        try:
            fsafe.make_dirs(os.path.dirname(target), root=root, mode=0o755)
            if os.path.lexists(target) and not os.path.isfile(target) or os.path.islink(target):
                raise HiddenError(f"hidden path {rel}: not a regular file in the tree")
            fsafe.write_bytes(target, data, root=root)
        except fsafe.UnsafePath as e:
            raise HiddenError(f"hidden path {rel}: {e}") from None
        written.append(rel)
    ch = set(changed)
    return sorted(p for p in written if p in ch)


def split_kinds(block):
    """(behavior paths, api paths)."""
    return ([f["path"] for f in block["files"] if f["kind"] == BEHAVIOR],
            [f["path"] for f in block["files"] if f["kind"] == API])


def command_line(block, paths):
    cmd = expand(block["cmd"], paths, block.get("cwd"))
    return f"cd {shlex.quote(block['cwd'])} && {cmd}" if block.get("cwd") else cmd


class ShellRun:
    """The command in a plain shell from the tree's root (tests only: no boundary)."""

    def __init__(self, environ, timeout_s=HIDDEN_TIMEOUT_S, log_dir=None):
        self.environ, self.timeout_s, self.log_dir = dict(environ), timeout_s, log_dir

    def __call__(self, tctx, cfg, cmd, label):
        start = time.monotonic()
        timed_out = False
        try:
            p = subprocess.run(["/bin/sh", "-c", cmd], cwd=tctx.work_tree, env=self.environ, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=self.timeout_s)
            rc, out = p.returncode, p.stdout
        except subprocess.TimeoutExpired as e:
            rc, out, timed_out = None, e.stdout or b"", True
        log = None
        if self.log_dir:
            os.makedirs(self.log_dir, exist_ok=True)
            log = os.path.join(self.log_dir, label + ".log")
            with open(log, "wb") as f:
                f.write(out)
        return {"exit_code": rc, "timed_out": timed_out, "duration_s": round(time.monotonic() - start, 3), "log": log}


class SrtRun:
    """The command through the run boundary (runner.run_named: srt with a run render of the tree, the machine's
    heavy-run lock). `work` = a folder of its own: the render's records, run temp and cache live there; `home` = the
    user's engine home (its heavy-run lock); `plugin_root` = this plugin (the render's gate path)."""

    def __init__(self, environ, home, work, repo, srt_bin, plugin_root, timeout_s=HIDDEN_TIMEOUT_S, issue=1,
                 user_tmp=None):
        if not srt_bin:
            raise HiddenError("srt is not installed (GLD_SRT_BIN, <engine home>/srt) — the hidden tests run in it")
        self.environ, self.repo, self.srt, self.plugin_root = dict(environ), repo, srt_bin, plugin_root
        self.user_tmp = user_tmp or runnermod.user_tmp      # 1.5.0 M2-D2: () → paths.user_tmp (tests give one)
        self.timeout_s, self.issue = timeout_s, issue
        self.work = os.path.realpath(work)
        self.ep = pathsmod.EnginePaths(os.path.join(self.work, "gld"), repo, issue)
        self.heavy = pathsmod.heavy_run_lock(home)
        self.n = 0
        self.tmp_n = 0

    def paths(self, tctx, label, raw=None):
        """The run render's paths. 1.5.0 M2-D2: with `user_tmp` when the settings (`raw`) name {user_tmp} in
        sandbox_exceptions.allow_write, as the driver gives its runs (runner.with_user_tmp) — without it the render
        refuses every command of such a repository."""
        home = os.path.realpath(self.environ.get("HOME") or os.path.expanduser("~"))
        ccd = self.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude")
        self.tmp_n += 1                  # 1.5.3 N5: c-<n>, not `label` (after-test, hidden-…: a repository's names)
        run_tmp = os.path.join(self.ep.engine_home, "tmp", pathsmod.run_tmp_name(self.tmp_n))
        for d in (self.ep.records, self.ep.cache, run_tmp):
            fsafe.make_dirs(d, root=self.ep.engine_home)
        return runnermod.with_user_tmp(raw, {
            "home": home, "claude_config_dir": os.path.realpath(ccd), "worktree": tctx.work_tree,
            "main_checkout": tctx.main_checkout, "git_common_dir": tctx.common_dir, "own_worktree": tctx.git_dir,
            "engine_records": self.ep.records, "run_tmp": run_tmp, "cache": self.ep.cache,
            "plugin_root": self.plugin_root, "issue": self.issue,
            "srt_tmpdir": pathsmod.srt_tmpdir(f"hid-{os.getpid()}-{self.n}"[:24]),
            "other_worktrees": [], "other_repo_roots": []}, resolve=self.user_tmp)

    def __call__(self, tctx, cfg, cmd, label):
        self.n += 1
        os.makedirs(self.work, mode=0o700, exist_ok=True)
        fsafe.make_dirs(self.ep.engine_home, root=self.work)
        attempt = os.path.join(self.ep.issue_dir, "runs", HIDDEN_STEP, str(self.n))
        inp = runnermod._run_input(cfg.raw, HIDDEN_STEP, self.n, self.issue,
                                   runnermod._with_dirs(self.paths(tctx, label, cfg.raw), tctx), cmd, self.timeout_s)
        res = runnermod.run_named(inp, attempt, self.environ, self.srt, self.timeout_s, log_name=label + ".log",
                                  srt_name=f"srt-{label}.json", label=label, heavy_lock=self.heavy)
        return {"exit_code": res.exit_code, "timed_out": res.timed_out, "duration_s": res.duration_s,
                "log": res.log_file}


def config_or_empty(tree, sha, environ=None):
    """The settings at `sha` for the run render, or an empty one (a repository without settings still runs)."""
    return config_at(tree, sha, environ) or repoconfig.RepoConfig.from_text(json.dumps({"format": 1, "commands": {HIDDEN_STEP: {"cmd": "true"}}}))


def work_tree(clone, sha, path, environ=None):
    """A detached worktree of the clone (`clone` = its main checkout) at `sha` → its gitops context."""
    git_dir = os.path.join(clone, ".git")
    ctx = gitops.GitContext(git_dir, git_dir, clone, clone, sha, None, None, base_env=environ)
    return gitops.detached_worktree(ctx, path, sha)


def checkout_in(tctx, sha):
    """The worktree moved to `sha`, tracked changes and untracked files dropped (ignored ones — the prepare files —
    kept)."""
    gitops.git(tctx, "checkout", "-q", "--detach", "--force", sha)
    gitops.git(tctx, "clean", "-fdq")
