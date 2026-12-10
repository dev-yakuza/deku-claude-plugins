"""1.2.0 M10b: the evaluation set runner — `engine.py evalset run` plays each case's Issue end to end with an engine
tree, offline from GitHub, and writes one evalset-result per case (design/guild/24-redesign/v120/plan-1-2.md §3.1
M10, §9-5).

    engine.py evalset run [--cases DIR] [--case ID …] [--checkout O/N=PATH …] [--records DIR] [--engine DIR]
                          [--max-total-usd USD] [--yes] [--run-id ID [--resume]] [--config-patch FILE] [--repeat K]
                          [--override FILE]

Without both --yes and --max-total-usd it is a dry run: the cases, where their repository is read from, whether the
base SHA is there, the expected cost (the original's × replay.COST_FACTOR; DEFAULT_CASE_USD when the original has
none) — nothing written, no session. The cases run one after another (never two engines at once), each:

 1. the repository, read only. A local clone in <engine home>/tmp/evalset/<run-id>/<n>/: a bare `<name>.git`
    (the engine knows a local origin by its folder name) whose only branch is the default branch pinned at the case's base SHA (plus the tags that base reaches), its
    objects borrowed from the user's checkout through git alternates (nothing is written there — no ref, no
    worktree, no object), and the main checkout `<name>/` cloned from it. The engine under evaluation makes its own
    worktree (`.gld-<name>-<N>`) and branch `gld/<N>` in that clone and pushes to that bare origin — never to the
    user's repository or its real origin. Why not `git worktree add` on the user's checkout as replay does: a whole
    engine run creates a branch and pushes it, and a worktree of the user's checkout would put the branch in the
    user's repository and push to its real origin.
    1.2.0 DC4: the repository's worktree_prepare files (the settings at the base — generated files git ignores, so
    the clone has none) are copied from the user's checkout into the clone, read only (prepare_files: the function
    basecheck.prepare_tree copies with, repoconfig.prepare_copy, as `base-check --prepare-from`); a glob that finds
    no file there is a warning (printed, row.json / run.json `notes`, `prepare`). A case whose checkout is unknown
    is not started (`not-started: no checkout`, the reason printed; --resume with --checkout runs it).
 2. a fake GitHub (evalgh): `<case>/bin/gh` first on the engine's PATH, answering from the case's issue.md snapshot,
    keeping every write in `<case>/github/`. github.Gh resolves `gh` on that PATH — every engine GitHub call lands
    there with no engine change, whatever engine tree runs. The engine's environment also loses every GH_* /
    GITHUB_* variable and gets an empty GH_CONFIG_DIR, so even a real `gh` found by another path has no login.
 3. the engine tree (--engine, default this one): `engine.py dev --mode unattended --foreground` on the clone with
    its own engine home `<case>/gld/` (the user's records are never written; the canary records are copied in from
    the user's engine home, the machine's heavy-run lock is shared by a hard link when it can be). A needs_human
    stop is answered from the case's human answers, in order: the first not yet used whose (step, code) is the
    stop's (step, reason) → `engine.py resume --answer …`; none → the run ends there (outcome needs_human). A
    needs_leader stop is resumed with no answer, up to MAX_LEADER_RESUMES times.
 4. the result (`<run dir>/results/<id>.json`, schemas/evalset-result.schema.json), read from the case's engine
    home and clone: outcome (measure.issue_facts), changed paths (base_sha..the branch head), every run step's last
    exit code, the last done-gate answer, the writing roles' last outputs, cost, turns, the human answers given.
    1.3.0 V5: a case with `hidden` — after the engine ended (never while it runs: the clone has no hidden test), a
    detached worktree of the clone at the branch head with the prepare files, the hidden files written over it
    (evalhidden.overlay; a path the branch changed too is listed `overlaid_branch_file`), the behavior files' command
    (Solved = exit 0) and the api files' (reported) through the run boundary (evalhidden.SrtRun; logs under
    `<case>/hidden/`) → the result's `hidden` {status, solved, verified (the case's F2P record), behavior, api, …};
    a failure there is `not-run` with its reason. A case without `hidden`: the result is as before, byte for byte.
    1.3.0 V7: `--config-patch FILE` (a JSON object, merged into the base's .claude/guild/config.json as a JSON merge
    patch — null deletes) — the bare origin's default branch is pinned at ONE commit over the base whose only change
    is that file (commit_config_patch: written into the origin, fixed author and date, the patched settings checked);
    that commit is the run's base (changed paths, prepare files, fit, after-run checks are read from it). The user's
    checkout gets no ref and no object. run.json `config_patch` {sha256}, the row and the result {sha256, commit}; a
    resume with another file is refused.
    1.4.0 P11: `--override FILE` (a repository contract overrides file, its texts beside it — replay.read_override_file,
    checked as the engine checks it) — its files and features.repo-contracts on go into that one commit (with or without
    a config patch); run.json `overrides` {sha256, file}, the result {sha256, commit, blob}; the control key holds it.
    1.3.0 V10 (§3.4): while each case's engine runs, the cases folder is unreadable (evalset.lock_cases: mode 0, a
    marker beside it so a later command undoes a lock a killed run left); the run starts with cases_canary — the
    folder locked and read as this user (the sessions' user): readable → the run is refused.
    1.3.0 V8: `--repeat K` runs every case K times, repeat by repeat (the n-th row is case (n-1) mod cases of repeat
    1 + (n-1) // cases); the results of repeat k ≥ 2 are results/<id>.r<k>.json and carry `repeat` k; run.json
    `repeat`, `engine_commit` (engine_commit: the tree's HEAD when nothing under it is uncommitted, else null) and
    `control_key` (evalcompare.control_key) — written when K > 1 or the tree has a commit; the dry run names the
    finished runs with the same key (a control already paid for).
    1.3.0 V6: every ran case also gets `merge_ready` (merge_ready_of: the run steps named in data/evalset/score.json
    `merge_ready_checks` — lint, typecheck, build — else the command run once after the run in the same after-run
    worktree, setup first; the last verdict of every review step and the last done-gate answer) and `fit` (fit_of:
    complexity numbers of base..head and, with hidden, of the merged PR; new files, base tests removed, outside the
    PR, comment facts).
 5. stops: the account's usage limit (a `wait` log line with a reset time, or an infra-stop for quota) → the
    engine is stopped, the case is `quota`, the cases after it `not-started: quota`, exit 4 with the --resume
    line; a case whose expected cost would pass --max-total-usd is `not-started: max-total-usd` (and so are the
    rest); a running case whose cost passes it is stopped (`infra-failed`). `--run-id ID --resume` runs again the
    run's `quota` and `not-started` cases only (the same cases in the same order), the earlier attempt's folder
    kept as `<n>-<id>.attempt-<k>`.

<run dir> = <engine home>/evalset/runs/<run-id>/ (run.json: the rows, spent, stops, resumes). The clone and the
engine's worktree are removed after each case; the case folder (fake GitHub state and calls, the engine's
output, its engine home with the records) is kept.

1.2.0 RR1 — a killed runner resumes: run.json is written at the start (every row `not-started: pending`), before each
case (`running`, then the engine's process group `engine_pid`) and after it, under replay's run.lock (a second process
of the run is refused). `--resume` after a kill: a running case whose engine still runs is refused (the engine is a
session of its own — a SIGKILL of the runner leaves it running); else that case runs again (its folder set aside) and
the dead attempt's spend (its engine home's state.json) stays in the run's spend; a case whose row.json is there ended
(that row is taken); a run with no run.json is rebuilt from cases/<n>-<id>/row.json; the run's leftover temp folder
(the dead attempt's clone and worktree) is removed first. SIGTERM / SIGINT / SIGHUP stop the run cleanly
(replay.interruptible): the engine stopped (_stop), the case `interrupted` with its spend, run.json written, exit
128 + the signal with the continue command.

1.3.0 V4 — `engine.py evalset hidden verify [--cases DIR] [--case ID …] [--checkout O/N=PATH …] [--runs 3] [--write]`
checks a case's hidden tests are a fail-to-pass pair (F2P, v130/v1-eval-evolve-design.md §1.1): a clone of the user's
checkout pinned at the base (prepare_repository, read only there), a detached worktree of it with the worktree_prepare
files, the hidden files written over the base (evalhidden.overlay) and the behavior files' command run once — it must
fail; the worktree moved to the merged commit and the command run --runs times — it must pass every time (a mixed
answer is `flaky`: not verified). The api files are run beside, reported only. Every command runs through the run
boundary (evalhidden.SrtRun: runner.run_named — srt, the heavy-run lock). A table; with --write each case file's
`hidden.verified` = {at, base_fail, merge_pass, merge_runs, flaky, engine} (nothing else of the file changes). No
session, no cost; the clone is removed.

Layer: apps (L4): evalset (cases, results), evalgh (the fake GitHub), evalhidden (the hidden tests), replay (git and
record readers), measure (the Issue's facts); digest (the outcome names). cli registers and dispatches it; no engine
module imports it.
"""

import datetime
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

from . import codes, comments as commentsmod, complexity as complexitymod, digest as digestmod, evalcompare, evalgh, \
    evalhidden, \
    evalset as evalsetmod, fsafe, gitops, measure as measuremod, overrides as overridesmod, paths as pathsmod, \
    replay as replaymod, repoconfig, runner as runnermod
from . import defaults, instructions
from .policy import paths as policypaths

RUNS_DIR = ("evalset", "runs")
TMP_DIR = ("tmp", "evalset")
RESULTS = "results"
CASES = "cases"
RUN_FILE = "run.json"
DEFAULT_CASE_USD = 30.0         # a case whose original cost is unknown
POLL_S = 2.0
CASE_WALL_S = 8 * 3600          # one case, every engine call of it
KILL_GRACE_S = 60
MAX_LEADER_RESUMES = 3
EXIT_OK, EXIT_REFUSED, EXIT_NEEDS_HUMAN, EXIT_NEEDS_LEADER = 0, 4, 10, 11     # driver's (the engine's exit codes)
RAN, INFRA, QUOTA, NOT_STARTED = "ran", "infra-failed", "quota", "not-started"
NOT_STARTED_CAP = NOT_STARTED + ": max-total-usd"
NOT_STARTED_QUOTA = NOT_STARTED + ": quota"
NOT_STARTED_CHECKOUT = NOT_STARTED + ": no checkout"
"""1.2.0 DC4: a case whose repository has no known checkout (no --checkout O/N=PATH, and the original's state.json
names none that is there) is not started — the clone's objects and its worktree_prepare files come from that
checkout. Resumable: --resume with the --checkout runs it."""
NOT_STARTED_PENDING = NOT_STARTED + ": pending"
"""1.2.0 RR1: run.json's row of a case the run has not reached yet (run.json is written at the start, before and
after each case — replay's rule)."""
INTERRUPTED = replaymod.STATUS_INTERRUPTED
"""1.2.0 RR1: the case a SIGTERM / SIGINT / SIGHUP stopped (the engine stopped as the cap stops it — _stop, TERM then
KILL —, row.json and the result written; the result file says infra-failed, the schema's nearest). Resumable."""
RUNNING = "running"
"""1.2.0 RR1: run.json's row of the case running now (with the engine's process group `engine_pid` once it starts).
Left by a run that died: --resume refuses while that engine still runs, else runs the case again — its row.json,
when there, is its row (the case ended, the run died before run.json); the dead attempt's spend (its engine home's
state.json) stays in the run's spend."""
OUTCOMES = tuple(o for o in evalsetmod.OUTCOMES)
SCRUB_PREFIXES = ("GH_", "GITHUB_")
_RUN_ID = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_LAUNCHER = ("import sys; sys.path.insert(0, sys.argv[1]); from gxengine import cli; "
             "sys.exit(cli.main(sys.argv[3:], stage=int(sys.argv[2])))")
THIS_ENGINE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


class EvalRunError(evalsetmod.EvalsetError):
    pass


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def _git_patch(cwd, *args, environ, input=None):
    """1.3.0 V7: one git call of the config patch commit — replay's safe call, keeping GIT_DIR, GIT_INDEX_FILE and the
    fixed author (replay's call drops every GIT_* variable) and taking stdin."""
    env = {k: v for k, v in environ.items() if not k.startswith("GIT_") or k in gitops.ENV_KEEP or k in PATCH_ENV}
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        p = subprocess.run(["git", *gitops.SAFE_CONFIG, *args], cwd=cwd, env=env,
                           input=(input or "").encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=gitops.TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise EvalRunError(f"git {' '.join(args)}: {e}") from None
    if p.returncode != 0:
        raise EvalRunError(f"git {' '.join(args)}: rc={p.returncode}: {p.stderr.decode('utf-8', 'replace')[:300]}")
    return p


def _git(cwd, *args, environ=None, check=True):
    try:
        return replaymod._git(cwd, *args, environ=environ, check=check)
    except replaymod.ReplayError as e:
        raise EvalRunError(str(e)) from None


def _out(p):
    return p.stdout.decode("utf-8", "replace").strip()


def expected_usd(case):
    c = (case.get("baseline") or {}).get("cost_usd")
    return round(c * replaymod.COST_FACTOR, 4) if isinstance(c, (int, float)) else DEFAULT_CASE_USD


# --- the engine tree under evaluation ----------------------------------------------------------------------------------

def engine_tree(path):
    d = os.path.realpath(os.path.expanduser(path or THIS_ENGINE))
    if not (os.path.isfile(os.path.join(d, "engine.py")) and os.path.isfile(os.path.join(d, "gxengine", "cli.py"))):
        raise EvalRunError(f"--engine {d}: not an engine tree (engine.py and gxengine/cli.py)")
    return d


def engine_version(engine_dir):
    """The version of the plugin the engine tree belongs to (<plugin root>/.claude-plugin/plugin.json)."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(engine_dir)))
    return replaymod._plugin_version(root) or "unknown"


def engine_commit(engine_dir, environ=None):
    """1.3.0 V8: the engine tree's commit when the tree is a git work tree with nothing uncommitted under it, else None
    (a dirty tree is no cacheable control)."""
    p = replaymod._git(engine_dir, "rev-parse", "HEAD", environ=environ, check=False)
    if p.returncode != 0:
        return None
    st = replaymod._git(engine_dir, "status", "--porcelain", "--untracked-files=normal", "--", ".", environ=environ,
                        check=False)
    if st.returncode != 0 or st.stdout.strip():
        return None
    return p.stdout.decode("ascii", "replace").strip() or None


def engine_argv(engine_dir, stage, *args):
    """argv of `engine.py <args>` of the tree; `stage` (tests) runs cli.main with that engine stage."""
    if stage is None:
        return [sys.executable, "-I", "-B", os.path.join(engine_dir, "engine.py"), *args]
    return [sys.executable, "-I", "-B", "-c", _LAUNCHER, engine_dir, str(int(stage)), *args]


# --- where the repository is read from ---------------------------------------------------------------------------------

def checkout_of(case, overrides, records):
    """The user's checkout of the case's repository: --checkout, else the original's state.json git.main_checkout
    (read only)."""
    if case["repo"] in overrides:
        return overrides[case["repo"]]
    rel = (case.get("source") or {}).get("records") or ""
    parts = rel.split("/")
    if len(parts) == 3 and all(parts) and ".." not in parts:
        st = replaymod._read_json(os.path.join(records, *parts, "state.json"))
        mc = ((st or {}).get("git") or {}).get("main_checkout") if isinstance(st, dict) else None
        if isinstance(mc, str) and os.path.isdir(mc):
            return os.path.realpath(mc)
    return None


def no_checkout_reason(case):
    """1.2.0 DC4: why checkout_of found none — the line a not-started case says."""
    rel = (case.get("source") or {}).get("records") or "?"
    return (f"no checkout of {case['repo']}: give --checkout {case['repo']}=PATH (the user's checkout: the base's "
            f"objects and the worktree_prepare files are read from it; the original's state.json under {rel} names "
            "no main checkout that is there)")


def _checkouts(values):
    out = {}
    for v in values or ():
        repo, sep, path = v.partition("=")
        if not sep or repo.count("/") != 1 or not path:
            raise EvalRunError(f"--checkout {v!r}: want O/N=PATH")
        out[repo] = os.path.realpath(os.path.expanduser(path))
    return out


def default_branch(checkout, environ):
    p = _git(checkout, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", environ=environ, check=False)
    name = _out(p)
    return name.split("/", 1)[1] if p.returncode == 0 and "/" in name else "main"


PATCH_AUTHOR = {"GIT_AUTHOR_NAME": "gld-evalset", "GIT_AUTHOR_EMAIL": "evalset@gld.invalid",
                "GIT_COMMITTER_NAME": "gld-evalset", "GIT_COMMITTER_EMAIL": "evalset@gld.invalid",
                "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z"}
"""1.3.0 V7: the config patch commit's author and dates — fixed, so the same patch over the same base is the same
commit in every run."""
PATCH_ENV = ("GIT_DIR", "GIT_INDEX_FILE") + tuple(PATCH_AUTHOR)


def load_config_patch(path):
    """1.3.0 V7: (patch object, sha256 of the file) — a JSON object merged into the base's .claude/guild/config.json."""
    try:
        with open(path, "rb") as f:
            data = f.read(1024 * 1024 + 1)
        obj = json.loads(data.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise EvalRunError(f"--config-patch {path}: {e}") from None
    if not isinstance(obj, dict) or not obj:
        raise EvalRunError(f"--config-patch {path}: not a non-empty JSON object")
    return obj, hashlib.sha256(data).hexdigest()


def merge_patch(base, patch):
    """`patch` merged into `base` (JSON merge patch, RFC 7386): an object merges key by key, null deletes, anything
    else replaces."""
    if not isinstance(patch, dict):
        return patch
    out = dict(base) if isinstance(base, dict) else {}
    for k, v in patch.items():
        if v is None:
            out.pop(k, None)
        else:
            out[k] = merge_patch(out.get(k), v)
    return out


OVERRIDE_PATCH = {"features": {"repo-contracts": True}}
"""1.4.0 P11: what `--override FILE` merges into the settings besides its files — the engine reads the overrides only
with the switch on."""


def git_blob_sha(text):
    """The git blob id of `text` (what `git hash-object` gives) — state.overrides.manifest_blob's form."""
    data = text.encode("utf-8")
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


PERSONA_LEAN, PERSONA_LEAN_OFF = "persona-lean", "persona-lean-off"
PERSONA_LEAN_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "evalset",
                                 "persona-lean.json")
with open(PERSONA_LEAN_FILE, encoding="utf-8") as _f:
    PERSONA_LEAN_LINES = {r: tuple((tuple(old), tuple(new)) for old, new in pairs)
                          for r, pairs in json.load(_f)["roles"].items()}
"""1.4.1 lean ④: data/evalset/persona-lean.json — per role, (lines of before, lines of after) of the persona lines
1.4.1 lean ① changed, in the order they stand in templates/agents/<role>.md (tests/test_evalrun holds them equal)."""
VARIANTS = (PERSONA_LEAN, PERSONA_LEAN_OFF)
"""1.4.1 lean ④: `evalset run --variant NAME` — persona-lean puts ①'s lines into each base's developer / tech-lead
persona (a repository /gld update has not refreshed yet: the control is the base as it is), persona-lean-off takes
them out (a repository that has them)."""
PERSONA_START = defaults.MARKER_PREFIX + "persona:start -->"
PERSONA_END = defaults.MARKER_PREFIX + "persona:end -->"


def persona_variant(name, role, text):
    """1.4.1 lean ④: `text` (a role file) with the variant's lines swapped inside its persona region — each line group
    of before (persona-lean; of after for persona-lean-off) must stand there exactly once, else EvalRunError (the
    base has them already, or its persona was edited: no such variant of it)."""
    pairs = PERSONA_LEAN_LINES[role] if name == PERSONA_LEAN else \
        tuple((new, old) for old, new in PERSONA_LEAN_LINES[role])
    lines = text.split("\n")
    bare = [line.rstrip("\r") for line in lines]
    if bare.count(PERSONA_START) != 1 or bare.count(PERSONA_END) != 1:
        raise EvalRunError(f"--variant {name}: the {role} role file has no single persona region")
    a, b = bare.index(PERSONA_START), bare.index(PERSONA_END)
    for old, new in pairs:
        at = [i for i in range(a + 1, b - len(old) + 1) if tuple(bare[i:i + len(old)]) == old]
        if len(at) != 1:
            raise EvalRunError(f"--variant {name}: the {role} persona does not hold {old[0][:40]!r} once (it has "
                               "the lines already, or the persona was edited)")
        eol = "\r" if lines[at[0]].endswith("\r") else ""
        lines[at[0]:at[0] + len(old)] = [x + eol for x in new]
        bare[at[0]:at[0] + len(old)] = list(new)
        b += len(new) - len(old)
    return "\n".join(lines)


def variant_files(origin, base_sha, name, environ):
    """1.4.1 lean ④: {repository path: text} of the variant `name` over `base_sha` — each persona role's file
    (instructions.role_file_path: what the engine reads as that role's session body) with persona_variant."""
    out = {}
    for role in PERSONA_LEAN_LINES:
        path = instructions.role_file_path(role)
        p = _git(origin, "cat-file", "blob", f"{base_sha}:{path}", environ=environ, check=False)
        if p.returncode != 0:
            raise EvalRunError(f"--variant {name}: the base has no {path}")
        out[path] = persona_variant(name, role, p.stdout.decode("utf-8"))
    return out


def commit_config_patch(origin, base_sha, patch, environ, files=None, message=None):
    """1.3.0 V7: one commit over `base_sha` in the bare `origin` whose only change is .claude/guild/config.json with
    `patch` merged in (checked as settings) → its sha. Every object is written into the origin (the user's checkout is
    only read through alternates). 1.4.0 P11: `files` ({repository path: text} — `--override FILE`'s contracts) are
    written in the same commit. 1.4.1 lean ④: `patch` None — the files alone (a --variant without a settings change),
    `message` the commit's subject."""
    if patch is not None:
        p = _git(origin, "cat-file", "blob", f"{base_sha}:{repoconfig.CONFIG_PATH}", environ=environ, check=False)
        try:
            cur = json.loads(p.stdout.decode("utf-8")) if p.returncode == 0 else {}
        except (UnicodeDecodeError, ValueError) as e:
            raise EvalRunError(f"the base's {repoconfig.CONFIG_PATH} is not JSON: {e}") from None
        text = json.dumps(merge_patch(cur, patch), ensure_ascii=False, indent=2) + "\n"
        try:
            repoconfig.RepoConfig.from_text(text)
        except repoconfig.ConfigError as e:
            raise EvalRunError(f"--config-patch: the patched settings are refused: {e}") from None
    index = os.path.join(origin, "gld-patch.index")
    env = dict(environ, GIT_DIR=origin, GIT_INDEX_FILE=index, **PATCH_AUTHOR)
    try:
        _git_patch(origin, "read-tree", base_sha, environ=env)
        if patch is not None:
            blob = _out(_git_patch(origin, "hash-object", "-w", "--stdin", environ=env, input=text))
            _git_patch(origin, "update-index", "--add", "--cacheinfo", f"100644,{blob},{repoconfig.CONFIG_PATH}",
                       environ=env)
        for rel, body in sorted((files or {}).items()):                  # 1.4.0 P11
            fb = _out(_git_patch(origin, "hash-object", "-w", "--stdin", environ=env, input=body))
            _git_patch(origin, "update-index", "--add", "--cacheinfo", f"100644,{fb},{rel}", environ=env)
        tree = _out(_git_patch(origin, "write-tree", environ=env))
        return _out(_git_patch(origin, "commit-tree", tree, "-p", base_sha, "-m",
                               message or ("chore: evalset config patch (1.3.0 V7)" if not files else
                                           "chore: evalset contract overrides (1.4.0 P11)"), environ=env))
    finally:
        if os.path.exists(index):
            os.unlink(index)


def prepare_repository(checkout, base_sha, name, tmp, environ, patch=None, override=None, variant=None):
    """(1) → (main checkout, bare origin, default branch, the base the engine starts from). Read only over `checkout`
    (rev-parse, for-each-ref, cat-file; its objects borrowed through alternates). 1.3.0 V7: with `patch` the default
    branch is pinned at one config commit over the base (commit_config_patch) — that commit is the run's base. 1.4.0
    P11: `override` (replay.read_override_file) — its files and features.repo-contracts on go into that commit too.
    1.4.1 lean ④: `variant` (VARIANTS) — its persona files (variant_files) go into that commit too (alone: a commit of
    those files only)."""
    if not replaymod._reachable(checkout, base_sha, environ):
        raise EvalRunError(f"base {base_sha} is not a commit of {checkout}")
    branch = default_branch(checkout, environ)
    common = os.path.realpath(os.path.join(checkout, _out(_git(checkout, "rev-parse", "--git-common-dir",
                                                                 environ=environ))))
    origin = os.path.join(tmp, name + ".git")     # a local origin names the repository by its folder (driver)
    _git(tmp, "init", "-q", "--bare", origin, environ=environ)
    with open(os.path.join(origin, "objects", "info", "alternates"), "w", encoding="utf-8") as f:
        f.write(os.path.join(common, "objects") + "\n")
    if override:
        patch = merge_patch(patch or {}, OVERRIDE_PATCH)
    files = dict((override or {}).get("files") or {})
    if variant:                                                                  # 1.4.1 lean ④
        files.update(variant_files(origin, base_sha, variant, environ))
    start = commit_config_patch(origin, base_sha, patch, environ, files=files,
                                message=None if patch else f"chore: evalset variant {variant} (1.4.1)") \
        if patch or variant else base_sha
    _git(origin, "update-ref", f"refs/heads/{branch}", start, environ=environ)
    _git(origin, "symbolic-ref", "HEAD", f"refs/heads/{branch}", environ=environ)
    tags = _out(_git(checkout, "for-each-ref", "--merged", base_sha, "--format=%(refname) %(objectname)",
                     "refs/tags/", environ=environ))
    for line in tags.splitlines():
        ref, _, sha = line.partition(" ")
        _git(origin, "update-ref", ref, sha, environ=environ)
    main = os.path.join(tmp, name)
    env = dict(environ, GIT_LFS_SKIP_SMUDGE="1")
    _git(tmp, "clone", "-q", "--shared", "--no-tags", origin, main, environ=env)
    return os.path.realpath(main), os.path.realpath(origin), branch, start


def _ignored(tree, rel, environ):
    """Does git ignore `rel` (an existing file) in `tree`? (gitops.is_ignored's question, through replay's git.)"""
    p = _git(tree, "status", "--porcelain=v1", "-z", "--ignored=matching", "--untracked-files=all", "--",
             ":(literal)" + rel, environ=environ, check=False)
    return p.returncode == 0 and any(e[:3] == b"!! " for e in p.stdout.split(b"\0") if e)


def prepare_files(checkout, clone, base_sha, issue, environ):
    """1.2.0 DC4 (v120-ev2 D1): the case's worktree_prepare files — the generated files git keeps out of the
    repository (word_app `lib/env/env.dart`, `assets/data.db` …) — copied from the user's checkout into the clone the
    engine takes as its main checkout, since the engine copies them from there into the Issue worktree and a fresh
    clone holds none (lint was red on the base, silently). repoconfig.prepare_copy — basecheck.prepare_tree's copy, as
    `base-check --prepare-from` does it:
    the settings at the base, regular files only, no control file, no secret path, never over a file of the base, and
    only where git ignores the path in the clone (the clone stays clean). The checkout is only read.
    → (copied, missing globs, number of globs, problem or None)."""
    p = _git(clone, "cat-file", "blob", f"{base_sha}:{repoconfig.CONFIG_PATH}", environ=environ, check=False)
    if p.returncode != 0:
        return [], [], 0, None                   # no settings at the base: the engine says so itself
    try:
        cfg = repoconfig.RepoConfig.from_text(p.stdout.decode("utf-8"))
    except (repoconfig.ConfigError, UnicodeDecodeError) as e:
        return [], [], 0, f"the base's {repoconfig.CONFIG_PATH} is refused, nothing copied: {e}"[:500]
    total = len(cfg.worktree_prepare())
    try:
        copied, missing = repoconfig.prepare_copy(checkout, clone, cfg, issue,
                                                  keep=lambda rel: _ignored(clone, rel, environ))
    except (OSError, fsafe.UnsafePath) as e:
        return [], [], total, f"worktree_prepare stopped: {e}"[:500]
    return copied, missing, total, None


def _rmtree(path):
    subprocess.run(["chmod", "-R", "u+w", path], capture_output=True)
    shutil.rmtree(path, ignore_errors=True)
    return not os.path.lexists(path)


# --- the engine's environment ------------------------------------------------------------------------------------------

def engine_environ(environ, bin_dir, case_home, gh_config, user_home):
    env = {k: v for k, v in environ.items() if not k.startswith(SCRUB_PREFIXES)}
    env["GH_CONFIG_DIR"] = gh_config
    env["PATH"] = bin_dir + os.pathsep + (environ.get("PATH") or "/usr/bin:/bin")
    env[pathsmod.ENV_ENGINE_HOME] = case_home
    if not env.get("GLD_SRT_BIN"):
        srt = os.path.join(user_home, "srt", "node_modules", ".bin", "srt")
        if os.path.isfile(srt):
            env["GLD_SRT_BIN"] = srt
    return env


def seed_engine_home(case_home, user_home):
    """The canary records (the engine refuses to start without a passed one) and the machine's heavy-run lock (a
    hard link: the same flock as the user's engines) of the user's engine home → notes."""
    notes = []
    os.makedirs(os.path.join(case_home, "canary"), exist_ok=True)
    src = os.path.join(user_home, "canary")
    n = 0
    for f in sorted(os.listdir(src)) if os.path.isdir(src) else ():
        p = os.path.join(src, f)
        if f.endswith(".json") and os.path.isfile(p) and not os.path.islink(p):
            shutil.copyfile(p, os.path.join(case_home, "canary", f))
            n += 1
    if not n:
        notes.append("no canary record in the engine home — the engine will refuse to start")
    lock = pathsmod.heavy_run_lock(user_home)
    try:
        os.link(lock, pathsmod.heavy_run_lock(case_home))
    except OSError as e:
        notes.append(f"heavy-run lock not shared ({type(e).__name__}) — the case's repository commands do not "
                     "queue behind the user's engines")
    return notes


# --- reading what the run left -----------------------------------------------------------------------------------------

def _state(case_home, repo, issue):
    st = replaymod._read_json(pathsmod.EnginePaths(case_home, repo, issue).state)
    return st if isinstance(st, dict) else None


def _log_lines(path, start=0):
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return 0, []
    out = []
    for ln in lines[start:]:
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return len(lines), out


def quota_wait(lines):
    """The reset time of a quota wait among engine log lines (driver: role or leader session, `wait` + reset_at)."""
    for ln in lines:
        d = ln.get("data") if isinstance(ln.get("data"), dict) else {}
        if ln.get("event") == codes.LogEvent.WAIT.value and d.get("reset_at") is not None:
            return d["reset_at"]
    return None


def quota_stop(state):
    stop = (state or {}).get("stop") or {}
    if stop.get("reason") == codes.StopReason.INFRA_STOP.value and stop.get("detail") == codes.InfraReason.QUOTA.value:
        return stop.get("reset_at") or True
    return None


def collect(case, case_home, clone, environ):
    """The result fields a finished run left (records of the case's engine home, git of the clone)."""
    repo, n = case["repo"], case["issue"]["number"]
    paths = pathsmod.EnginePaths(case_home, repo, n)
    state = _state(case_home, repo, n) or {}
    f = measuremod.issue_facts(paths.issue_dir, repo, n, measuremod.load_classes()) if state else None
    sessions = evalsetmod._sessions(paths.issue_dir) if os.path.isdir(paths.issue_dir) else []
    head = None
    wt = (state.get("git") or {}).get("work_tree")
    if isinstance(wt, str) and os.path.isdir(wt):
        p = _git(wt, "rev-parse", "HEAD", environ=environ, check=False)
        head = _out(p) if p.returncode == 0 else None
    head = head or (state.get("last_head") if isinstance(state.get("last_head"), str) else None)
    changed = []
    if head:
        p = _git(clone, "diff", "--name-only", "--no-renames", "-z", case["base_sha"], head, environ=environ,
                 check=False)
        changed = sorted(x for x in p.stdout.decode("utf-8", "surrogateescape").split("\0") if x) \
            if p.returncode == 0 else []
    runs = [{"step": st, "exit_code": s[3]["run"].get("exit_code")} for st, s in
            sorted(evalsetmod._last_by_step(sessions, lambda s: isinstance(s[3].get("run"), dict)).items())]
    writers = {}
    wsess = evalsetmod._last_by_step(sessions, lambda s: (replaymod.candidate(repo, n, s[1], s[2], state) or {})
                                     .get("kind") == replaymod.KIND_WRITER)
    for _, s in sorted(wsess.items()):
        for o in s[3].get("outputs") or ():
            if isinstance(o, dict) and isinstance(o.get("path"), str) and o.get("blob"):
                text = replaymod._blob_text(clone, o["blob"], environ)
                if text is not None:
                    writers[o["path"]] = text
    outcome = (f or {}).get("outcome")
    stop = state.get("stop") or {}
    dg = evalsetmod.last_done_gate(sessions)
    return {"outcome": outcome if outcome in OUTCOMES else None, "head": head,
            "merge_ready": merge_ready_of(runs, sessions, dg),             # 1.3.0 V6
            "stop_step": stop.get("step") if outcome != digestmod.OUTCOME_DONE else None,
            "changed_paths": changed, "runs": runs, "done_gate": dg,
            "writer_outputs": writers,
            "cost_usd": ((f or {}).get("cost") or {}).get("total") if f else None,
            "turns": sum(t for _, t in f["turns"]) if f and f["turns"] else None}


SCORE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "evalset", "score.json")
SPECS = re.compile(r"\Adocs/specs/\d+/")


def score_rules():
    """1.3.0 V6: data/evalset/score.json — the merge-ready checks and the fit numbers (names are data, not code)."""
    with open(SCORE_FILE, encoding="utf-8") as f:
        return json.load(f)


def merge_ready_of(runs, sessions, done_gate, after=None):
    """1.3.0 V6: the result's `merge_ready` — (a) each of score.json's checks: the run step of that name's last exit
    (run-step), else `after` {name: exit} (run once after the run); (b) the last verdict of every review step (a brief
    result_kind review whose answer the engine acted on) and the last done-gate answer. No new session."""
    last = {r["step"]: r["exit_code"] for r in runs}
    checks = {}
    for name in score_rules()["merge_ready_checks"]:
        if name in last:
            checks[name] = {"exit_code": last[name], "from": "run-step"}
        elif after and name in after:
            checks[name] = {"exit_code": after[name], "from": "after-run"}
    reviews = {}
    for s in sessions:
        b, r = s[4] if isinstance(s[4], dict) else {}, s[5] if isinstance(s[5], dict) else {}
        if s[1].startswith("runs/") and b.get("result_kind") == codes.ResultKind.REVIEW.value \
                and isinstance(r.get("verdict"), str) and evalsetmod._accepted(s[3]):
            reviews[b.get("step")] = r["verdict"]
    return {"checks": checks, "checks_ok": all(c["exit_code"] == 0 for c in checks.values()) if checks else None,
            "review_pass": all(v == "pass" for v in reviews.values()) if reviews else None, "reviews": reviews,
            "done_gate_approve": (done_gate["answer"] == "approve") if done_gate else None}


def _diff(clone, a, b, environ):
    p = _git(clone, "-c", "core.quotePath=false", "diff", "--no-ext-diff", "--no-textconv", "--no-color", "-M",
             "--src-prefix=a/", "--dst-prefix=b/", a, b, environ=environ, check=False)
    return p.stdout.decode("utf-8", "replace") if p.returncode == 0 else None


def _numbers(diff, is_test):
    if diff is None:
        return None
    s = complexitymod.summary(complexitymod.measure(diff, is_test))
    return {k: s.get(k) for k in score_rules()["fit_numbers"]}


def fit_of(case, clone, got, environ):
    """1.3.0 V6: the result's `fit` (codebase-fit, reported only) — the complexity numbers of the run's change
    (base..head, the Issue's docs/specs/<N>/ left out of the paths), its new files, the base test files it deleted,
    the comment facts (C1: tracking metadata, commented-out code); with `hidden`, the merged PR's numbers (merged^1..
    merged — its own change as merged), the ratio of production lines added, the paths the run changed that the PR
    did not (scope)."""
    head, base = got.get("head"), case["base_sha"]
    if not head:
        return None
    is_test = lambda p: policypaths.classify(p).name_test
    diff = _diff(clone, base, head, environ)
    run = _numbers(diff, is_test)
    st = _git(clone, "diff", "--name-status", "--no-renames", "-z", base, head, environ=environ, check=False)
    parts = st.stdout.decode("utf-8", "surrogateescape").split("\0") if st.returncode == 0 else []
    pairs = [(parts[i][:1], parts[i + 1]) for i in range(0, len(parts) - 1, 2) if parts[i]]
    own = [(k, p) for k, p in pairs if not SPECS.match(p)]
    c = commentsmod.row(diff or "", is_test, case["repo"])
    out = {"run": run, "new_files": sum(1 for k, _ in own if k == "A"),
           "tests_removed": sorted(p for k, p in own if k == "D" and is_test(p)),
           "comments": ({"tracking": c["prod"]["tracking"]["strong"] + c["test"]["tracking"]["strong"],
                         "commented_out": c["prod"]["commented_out"] + c["test"]["commented_out"]}
                        if c.get("status") == commentsmod.OK else None)}
    h = case.get("hidden")
    if h and replaymod._reachable(clone, h["merged_sha"], environ):
        merged = _numbers(_diff(clone, h["merged_sha"] + "^1", h["merged_sha"], environ), is_test)
        out["merged"] = merged
        a, b = (run or {}).get("prod_added"), (merged or {}).get("prod_added")
        out["added_ratio"] = round(a / b, 4) if isinstance(a, int) and b else None
        pr = {p for _, p in evalhidden.pr_changes(clone, h["merged_sha"] + "^1", h["merged_sha"], environ)}
        out["outside"] = sorted(p for _, p in own if p not in pr)
    return out


def _spent(case_home, repo, issue):
    st = _state(case_home, repo, issue) or {}
    c = (st.get("totals") or {}).get("cost_usd")
    return float(c) if isinstance(c, (int, float)) else 0.0


# --- one run -----------------------------------------------------------------------------------------------------------

class Runner:
    """One evaluation run (sequential cases). `poll_s` / `wall_s` are the watcher's (tests shorten them)."""

    def __init__(self, environ, cases_dir, cases, max_total_usd, engine_dir=None, stage=None, run_id=None,
                 checkouts=None, records=None, out=None, poll_s=POLL_S, wall_s=CASE_WALL_S, hidden_run=None,
                 config_patch=None, repeat=1, override=None, variant=None):
        self.environ = dict(environ)
        if repeat < 1:
            raise EvalRunError("--repeat must be 1 or more")
        self.repeat = repeat                 # 1.3.0 V8: every case `repeat` times, repeat by repeat (A1 then A2)
        self.repeats = [r for r in range(1, repeat + 1) for _ in cases]
        cases = [c for _ in range(repeat) for c in cases]
        self.patch, self.patch_sha256 = config_patch if config_patch else (None, None)    # 1.3.0 V7
        self.override = override             # 1.4.0 P11: replay.read_override_file of --override FILE, or None
        if variant is not None and variant not in VARIANTS:
            raise EvalRunError(f"--variant {variant}: not one of {', '.join(VARIANTS)}")
        self.variant = variant               # 1.4.1 lean ④: --variant NAME, or None
        self.hidden_run = hidden_run         # 1.3.0 V5: (work folder, case) → a runner (default evalhidden.SrtRun)
        self.user_home = pathsmod.engine_home(self.environ)
        self.cases_dir, self.cases = cases_dir, cases
        self.cap = float(max_total_usd) if max_total_usd is not None else None
        self.engine = engine_tree(engine_dir)
        self.stage = stage
        self.version = engine_version(self.engine)
        self.commit = engine_commit(self.engine, self.environ)
        self.run_id = run_id or datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        if not _RUN_ID.match(self.run_id):
            raise EvalRunError(f"bad run id {self.run_id!r}")
        self.run_dir = os.path.join(self.user_home, *RUNS_DIR, self.run_id)
        self.tmp = os.path.join(self.user_home, *TMP_DIR, self.run_id)
        self.checkouts = checkouts or {}
        self.records = records or os.path.join(self.user_home, "records")
        self.out = out
        self.poll_s, self.wall_s = poll_s, wall_s
        if replaymod._inside(self.run_dir, self.records) or replaymod._inside(self.tmp, self.records):
            raise EvalRunError("the evaluation folders may not be under the records")

    def v8_report(self):
        """1.3.0 V8: run.json's repeat, engine commit and control key (evalcompare.control_key)."""
        return {"repeat": self.repeat, "engine_commit": self.commit,
                "control_key": evalcompare.control_key(self.commit, self.patch_key(),
                                                       sorted({c["id"] for c in self.cases}))}

    def patch_key(self):
        """The control key's patch: --config-patch's sha256 (1.3.0 V7), with --override FILE's too (1.4.0 P11 — a run
        with other contracts is no control of one without). 1.4.1 lean ④: with --variant's name too."""
        key = self.patch_sha256
        if self.override:
            key = hashlib.sha256(f"{key}:{self.override['sha256']}".encode("utf-8")).hexdigest()
        if self.variant:
            key = hashlib.sha256(f"{key}:variant:{self.variant}".encode("utf-8")).hexdigest()
        return key

    def say(self, text):
        if self.out is not None:
            self.out.write(text + "\n")

    # -- dry run --------------------------------------------------------------------------------------------------

    def plan_rows(self):
        rows = []
        for n, case in enumerate(self.cases, 1):
            co = checkout_of(case, self.checkouts, self.records)
            rows.append({"n": n, "case": case["id"], "repo": case["repo"], "base_sha": case["base_sha"],
                         "checkout": co, "base_there": replaymod._reachable(co, case["base_sha"], self.environ)
                         if co else None, "human_answers": len(case.get("human_answers") or ()),
                         "review": (case.get("review") or {}).get("status"), "expected_usd": expected_usd(case)})
        return rows

    # -- run ------------------------------------------------------------------------------------------------------

    def remaining(self):
        """--resume: (run.json, [(n, case)] still to run). Read only. 1.2.0 RR1: a row the run never wrote the end of
        (pending / running) takes its case's row.json when there (and its cost goes into the spend); a running row
        whose engine still runs is refused (`engine_alive`); a running row's dead attempt adds what its engine home
        says it spent; a run with no run.json (killed before RR1) is rebuilt from cases/<n>-<id>/row.json."""
        rep = replaymod._read_json(os.path.join(self.run_dir, RUN_FILE))
        if not isinstance(rep, dict) or not isinstance(rep.get("rows"), list):
            rep = self.rebuild_report()
        if [r.get("case") for r in sorted(rep["rows"], key=lambda r: r.get("n") or 0)] != [c["id"] for c in self.cases]:
            raise EvalRunError(f"evaluation run {self.run_id}: not the same cases in the same order (give the same "
                               "--cases / --case)")
        if (rep.get("config_patch") or {}).get("sha256") != self.patch_sha256 and not rep.get("rebuilt"):   # 1.3.0 V7
            raise EvalRunError(f"evaluation run {self.run_id}: not the same --config-patch (give the same file)")
        if (rep.get("overrides") or {}).get("sha256") != (self.override or {}).get("sha256") \
                and not rep.get("rebuilt"):                                                                 # 1.4.0 P11
            raise EvalRunError(f"evaluation run {self.run_id}: not the same --override (give the same file)")
        if rep.get("variant") != self.variant and not rep.get("rebuilt"):                                 # 1.4.1 lean ④
            raise EvalRunError(f"evaluation run {self.run_id}: not the same --variant (give the same name)")
        taken, lost = [], 0.0
        for i, r in enumerate(rep["rows"]):
            if r.get("status") not in (NOT_STARTED_PENDING, RUNNING):
                continue
            case = self.cases[r["n"] - 1]
            got = replaymod._read_json(os.path.join(self._case_dir(r["n"], case), "row.json"))
            if isinstance(got, dict) and got.get("status") and got.get("case") == r.get("case"):
                rep["rows"][i] = got
                lost += got.get("cost_usd") or 0.0
                taken.append(r["n"])
            elif r.get("status") == RUNNING or os.path.isdir(self._case_dir(r["n"], case)):
                pid = r.get("engine_pid")                # (a rebuilt run's started case has no pid: not checked)
                if engine_alive(pid):
                    raise EvalRunError(f"evaluation run {self.run_id}: case {r['n']}'s engine (process group {pid}) "
                                       f"still runs — wait for it or stop it (kill -TERM -{pid}), then --resume")
                home = os.path.join(self._case_dir(r["n"], case), "gld")
                c = _spent(home, case["repo"], case["issue"]["number"]) if os.path.isdir(home) else 0.0
                if c:
                    lost += c
                    rep["rows"][i] = dict(r, killed_cost_usd=c)
        if taken or lost:
            rep["spent_usd"] = round(float(rep.get("spent_usd") or 0.0) + lost, 6)
        if taken:
            rep.setdefault("recovered", []).append({"at": _now(), "cases": taken, "from": "cases/<n>-<id>/row.json"})
        todo = {r["n"] for r in rep["rows"] if resumable(r)}
        return rep, [(n, c) for n, c in enumerate(self.cases, 1) if n in todo]

    def rebuild_report(self):
        """1.2.0 RR1: the run.json of a run that died before it wrote one — every case pending (remaining then takes
        each row.json). EvalRunError when there is no run folder or a case folder is not of these cases."""
        croot = os.path.join(self.run_dir, CASES)
        if not os.path.isdir(self.run_dir):
            raise EvalRunError(f"evaluation run {self.run_id}: no {RUN_FILE} to resume")
        known = {f"{n}-{c['id']}" for n, c in enumerate(self.cases, 1)}
        extra = sorted(d for d in (os.listdir(croot) if os.path.isdir(croot) else ())
                       if ".attempt-" not in d and d not in known)
        if extra:
            raise EvalRunError(f"evaluation run {self.run_id}: case folder(s) {', '.join(extra)} are not of these "
                               "cases (give the same --cases / --case)")
        return {"format": 1, "run_id": self.run_id, "engine": self.engine, "engine_version": self.version,
                "engine_stage": self.stage, "cases_dir": self.cases_dir, "cases": [c["id"] for c in self.cases],
                "max_total_usd": self.cap, "created_at": None, "spent_usd": 0.0,
                "rebuilt": {"at": _now(), "why": f"no {RUN_FILE} (the run died before it wrote one)",
                            "from": "cases/<n>-<id>/row.json"},
                "rows": [{"n": n, "case": c["id"], "status": NOT_STARTED_PENDING} for n, c in enumerate(self.cases, 1)]}

    def _save(self):
        rep, rows = self._report, self._rows
        rep["rows"] = [rows[n] for n in sorted(rows)]
        rep["spent_usd"] = round(self._spent, 6)
        rep["updated_at"] = _now()
        _write_json(os.path.join(self.run_dir, RUN_FILE), rep)

    def _engine_started(self, pid):
        """1.2.0 RR1: the running case's row names its engine's process group (a resume refuses while it lives)."""
        row = (getattr(self, "_rows", None) or {}).get(getattr(self, "_running", None))
        if row is not None and row.get("status") == RUNNING:
            row["engine_pid"] = pid
            self._save()

    def run(self, resume=False):
        """Every case in order → the run report (also run.json). 1.2.0 RR1: run.json is written at the start (every
        row pending), before each case (`running`, then its engine's process group) and after; the run holds
        replay's run.lock while it runs; a dead run's temp folder (its clones) is removed first."""
        if self.cap is None:
            raise EvalRunError("a run needs --max-total-usd")
        lock = None
        try:
            if resume:
                if os.path.isdir(self.run_dir):
                    lock = _lock(self.run_dir, self.run_id)
                report, todo = self.remaining()
                rows = {r["n"]: r for r in report["rows"]}
                report.setdefault("resumes", []).append({"at": _now(), "cases": [n for n, _ in todo],
                                                         "max_total_usd": self.cap})
                for n, case in todo:
                    _set_aside(self._case_dir(n, case))
            elif os.path.lexists(self.run_dir):
                raise EvalRunError(f"evaluation run {self.run_id} exists already")
            else:
                todo = list(enumerate(self.cases, 1))
                os.makedirs(self.run_dir)
                lock = _lock(self.run_dir, self.run_id)
                rows = {n: dict({"n": n, "case": c["id"], "status": NOT_STARTED_PENDING},
                                **({"repeat": self.repeats[n - 1]} if self.repeat > 1 else {})) for n, c in todo}
                report = {"format": 1, "run_id": self.run_id, "engine": self.engine, "engine_version": self.version,
                          "engine_stage": self.stage, "cases_dir": self.cases_dir,
                          "cases": [c["id"] for c in self.cases], "max_total_usd": self.cap, "created_at": _now(),
                          "rows": []}
                if self.patch_sha256:                                  # 1.3.0 V7
                    report["config_patch"] = {"sha256": self.patch_sha256}
                if self.override:                                      # 1.4.0 P11
                    report["overrides"] = {"sha256": self.override["sha256"], "file": self.override["path"]}
                if self.variant:                                       # 1.4.1 lean ④
                    report["variant"] = self.variant
                if self.repeat > 1 or self.commit:                     # 1.3.0 V8
                    report.update(self.v8_report())
            os.makedirs(os.path.join(self.run_dir, RESULTS), exist_ok=True)
            report["max_total_usd"] = self.cap
            report.pop("stopped", None)
            report.pop("ended_at", None)
            self._report, self._rows, self._running = report, rows, None
            self._spent = float(report.get("spent_usd") or 0.0)
            self._save()
            _rmtree(self.tmp)                                  # 1.2.0 RR1: a dead run's clones (this run's own)
            cases_canary(self.cases_dir)                       # 1.3.0 V10: refused when the lock does not hold
            try:
                with replaymod.interruptible():
                    self._cases(todo)
            except replaymod.Interrupted as e:                 # 1.2.0 RR1: kill <pid> → a clean stop
                report["stopped"] = {"reason": INTERRUPTED, "case": self._running, "signal": e.signum}
                self.say(f"interrupted (signal {e.signum})" + (f" at case {self._running}" if self._running else ""))
            finally:
                self._running = None
                report["ended_at"] = _now()
                self._save()
                shutil.rmtree(self.tmp, ignore_errors=True)
            return report
        finally:
            if lock is not None:
                os.close(lock)

    def _cases(self, todo):
        report, rows = self._report, self._rows
        capped = False
        for n, case in todo:
            spent = self._spent
            if report.get("stopped"):
                rows[n] = self._not_started(n, case, NOT_STARTED_QUOTA)
                self._save()
                continue
            if checkout_of(case, self.checkouts, self.records) is None:      # 1.2.0 DC4: not started, said why
                why = no_checkout_reason(case)
                rows[n] = dict(self._not_started(n, case, NOT_STARTED_CHECKOUT), reason=why)
                self.say(f"[{n}] {case['id']}: {NOT_STARTED_CHECKOUT} — {why}")
                self._save()
                continue
            if capped or spent + expected_usd(case) > self.cap:
                capped = True
                rows[n] = self._not_started(n, case, NOT_STARTED_CAP)
                self.say(f"[{n}] {case['id']}: {NOT_STARTED_CAP} (spent ${spent:.2f} of ${self.cap:.2f})")
                self._save()
                continue
            self.say(f"[{n}] {case['id']}: running ({case['repo']} #{case['issue']['number']}, "
                     f"expected ${expected_usd(case):.2f})")
            rows[n] = {"n": n, "case": case["id"], "status": RUNNING, "started_at": _now(), "pid": os.getpid()}
            self._running = n
            self._save()
            try:
                row = self.one(n, case, spent)
            except replaymod.Interrupted:
                got = replaymod._read_json(os.path.join(self._case_dir(n, case), "row.json"))
                if isinstance(got, dict) and got.get("case") == case["id"]:
                    rows[n] = got
                    self._spent = spent + (got.get("cost_usd") or 0.0)
                raise
            self._running = None
            rows[n] = row
            self._spent = spent + (row.get("cost_usd") or 0.0)
            self.say(f"[{n}] {case['id']}: {row['status']}" + (f" {row['outcome']}" if row.get("outcome") else "")
                     + (f" ${row['cost_usd']:.2f}" if row.get("cost_usd") is not None else "")
                     + (f" — {row['reason']}" if row.get("reason") else ""))
            if row["status"] == QUOTA:
                report["stopped"] = {"reason": QUOTA, "case": n, "reset_at": row.get("quota_reset_at")}
            self._save()

    def _case_dir(self, n, case):
        return os.path.join(self.run_dir, CASES, f"{n}-{case['id']}")

    def _result_path(self, case, n):
        """results/<id>.json — 1.3.0 V8: the second and later repeats results/<id>.r<k>.json."""
        k = self.repeats[n - 1]
        return os.path.join(self.run_dir, RESULTS, case["id"] + (".json" if k == 1 else f".r{k}.json"))

    def _not_started(self, n, case, status):
        res = self._result(case, NOT_STARTED, None, n=n)
        _write_json(self._result_path(case, n), res)
        return dict({"n": n, "case": case["id"], "status": status, "cost_usd": None},
                    **({"repeat": self.repeats[n - 1]} if self.repeat > 1 else {}))

    def _result(self, case, status, got, human=0, duration=None, cost=None, n=1):
        got = got or {}
        res = {"format": 1, "case": case["id"], "engine_version": self.version, "run_id": self.run_id,
               "repeat": self.repeats[n - 1],
               "status": status, "outcome": got.get("outcome") if status == RAN else None,
               "stop_step": got.get("stop_step") if status == RAN else None,
               "changed_paths": got.get("changed_paths") or [] if status == RAN else [],
               "runs": got.get("runs") or [] if status == RAN else [],
               "done_gate": got.get("done_gate") if status == RAN else None,
               "writer_outputs": got.get("writer_outputs") or {} if status == RAN else {},
               "human_answers": human, "cost_usd": got.get("cost_usd", cost) if got else cost,
               "turns": got.get("turns") if got else None,
               "duration_s": round(duration, 3) if duration is not None else None}
        if status == RAN and got.get("hidden") is not None:                # 1.3.0 V5: only a case with hidden
            res["hidden"] = got["hidden"]
        for k in ("merge_ready", "fit"):                                   # 1.3.0 V6
            if status == RAN and got.get(k) is not None:
                res[k] = got[k]
        if self.patch_sha256:                                              # 1.3.0 V7
            res["config_patch"] = {"sha256": self.patch_sha256, "commit": (got or {}).get("patch_commit")}
        if self.override:                                                  # 1.4.0 P11
            res["overrides"] = {"sha256": self.override["sha256"], "commit": (got or {}).get("patch_commit"),
                                "blob": git_blob_sha(self.override["files"][overridesmod.MANIFEST_PATH])}
        if self.variant:                                                   # 1.4.1 lean ④
            res["variant"] = {"name": self.variant, "commit": (got or {}).get("patch_commit")}
        return evalsetmod.check_result(res, f"result of {case['id']}")

    def one(self, n, case, spent_before):
        cdir = self._case_dir(n, case)
        tmp = os.path.join(self.tmp, str(n))
        os.makedirs(cdir)
        os.makedirs(tmp)
        row = {"n": n, "case": case["id"], "dir": os.path.relpath(cdir, self.run_dir), "started_at": _now()}
        start = time.monotonic()
        repo, num = case["repo"], case["issue"]["number"]
        case_home = os.path.join(cdir, "gld")
        clone = None
        got, status, reason, human, quota_at = None, INFRA, None, {"given": 0, "skipped": [], "left": None}, None
        try:
            checkout = checkout_of(case, self.checkouts, self.records)
            if checkout is None:                       # (_cases does not start such a case: DC4)
                raise EvalRunError(no_checkout_reason(case))
            clone, origin, branch, run_base = prepare_repository(checkout, case["base_sha"], repo.split("/")[1],
                                                                 tmp, self.environ, patch=self.patch,
                                                                 override=self.override, variant=self.variant)
            if run_base != case["base_sha"]:               # 1.3.0 V7: the config commit is the run's base
                row["config_patch"] = {"sha256": self.patch_sha256, "commit": run_base}
                case = dict(case, base_sha=run_base)
            notes = self._prepare(n, case, checkout, clone, row)
            with open(os.path.join(self.cases_dir, case["issue"]["snapshot_file"]), encoding="utf-8") as f:
                snapshot = f.read()
            gh_state = os.path.join(cdir, "github")
            evalgh.install(os.path.join(cdir, "bin"), gh_state, evalgh.new_state(repo, branch, origin, snapshot))
            os.makedirs(os.path.join(cdir, "gh-config"))
            row["notes"] = notes + seed_engine_home(case_home, self.user_home)
            env = engine_environ(self.environ, os.path.join(cdir, "bin"), case_home, os.path.join(cdir, "gh-config"),
                                 self.user_home)
            mode = evalsetmod.lock_cases(self.cases_dir)    # 1.3.0 V10: no session of the engine reads the cases
            try:
                status, reason, quota_at = self._play(case, clone, env, case_home, cdir, spent_before, start, human)
            finally:
                evalsetmod.unlock_cases(self.cases_dir, mode)
            if status == RAN:
                got = collect(case, case_home, clone, self.environ)
                got["patch_commit"] = (row.get("config_patch") or {}).get("commit")
                if got["outcome"] is None:
                    status, reason = INFRA, "the engine ended with no outcome in its records"
                else:                                                      # 1.3.0 V5 · V6: after the engine
                    self._after_run(n, case, checkout, clone, got, cdir, tmp)
            row["github"] = _gh_summary(gh_state)
        except (EvalRunError, OSError, ValueError) as e:
            status, reason = INFRA, f"{type(e).__name__}: {e}"[:800]
        except replaymod.Interrupted as e:                 # 1.2.0 RR1: the engine was stopped (_engine's finally)
            status, reason, got = INTERRUPTED, f"interrupted (signal {e.signum})", None
            raise
        finally:
            duration = time.monotonic() - start
            cost = got["cost_usd"] if got else (_spent(case_home, repo, num) if os.path.isdir(case_home) else None)
            res = self._result(case, INFRA if status == INTERRUPTED else status, got if status == RAN else None,
                               human=human["given"], duration=duration, cost=cost, n=n)
            _write_json(self._result_path(case, n), res)
            if self.repeat > 1:
                row["repeat"] = self.repeats[n - 1]
            row.update({"status": status, "reason": reason, "outcome": res["outcome"], "cost_usd": res["cost_usd"],
                        "human_answers": human, "quota_reset_at": quota_at, "ended_at": _now(),
                        "tmp_removed": _rmtree(tmp)})
            _write_json(os.path.join(cdir, "row.json"), row)
        return row

    def _after_run(self, n, case, checkout, clone, got, cdir, tmp):
        """1.3.0 V5 · V6, after the engine ended — one detached worktree of the clone at the branch head with the
        prepare files: (1) the merge-ready checks the run had no run step for, run once when the base's settings name
        them (`setup` first) → merge_ready `after-run`; (2) a case with `hidden`: _hidden in the same tree; then
        `fit` (fit_of). A failure here never makes the case an infra failure."""
        tctx, run = None, None
        need = [c for c in score_rules()["merge_ready_checks"] if c not in got["merge_ready"]["checks"]]
        try:
            if got.get("head") and (case.get("hidden") or need):
                tctx = evalhidden.work_tree(clone, got["head"], os.path.join(tmp, "after-tree"), self.environ)
                prepare_files(checkout, tctx.work_tree, case["base_sha"], case["issue"]["number"], self.environ)
                run = (self.hidden_run or (lambda w, c: evalhidden.SrtRun(
                    self.environ, self.user_home, w, c["repo"], srt_bin_of(self.environ, self.user_home),
                    evalsetmod.PLUGIN_ROOT)))(os.path.join(cdir, "hidden"), case)
            if tctx is not None and need:
                after = self._after_checks(n, case, tctx, run, need)
                if after:
                    mr = got["merge_ready"]
                    mr["checks"].update({c: {"exit_code": e, "from": "after-run"} for c, e in after.items()})
                    mr["checks"] = {c: mr["checks"][c] for c in score_rules()["merge_ready_checks"] if c in mr["checks"]}
                    mr["checks_ok"] = all(c["exit_code"] == 0 for c in mr["checks"].values())
            if case.get("hidden"):
                got["hidden"] = self._hidden(n, case, got, tctx, run)
        except (evalhidden.HiddenError, gitops.GitError, EvalRunError, OSError, ValueError) as e:
            self.say(f"[{n}] {case['id']}: after the run: {type(e).__name__}: {e}"[:500])
            if case.get("hidden") and "hidden" not in got:
                got["hidden"] = self._hidden(n, case, got, None, None, why=f"{type(e).__name__}: {e}")
        finally:
            if tctx is not None:
                try:
                    gitops.remove_worktree(tctx, tctx.work_tree)
                except gitops.GitError:
                    pass
        try:
            got["fit"] = fit_of(case, clone, got, self.environ)
        except (gitops.GitError, EvalRunError, OSError, ValueError) as e:
            self.say(f"[{n}] {case['id']}: fit not measured: {e}"[:300])

    def _after_checks(self, n, case, tctx, run, need):
        """{name: exit} of the merge-ready checks the base's settings name and the run did not run (setup first)."""
        p = _git(tctx.work_tree, "cat-file", "blob", f"{case['base_sha']}:{repoconfig.CONFIG_PATH}",
                 environ=self.environ, check=False)
        if p.returncode != 0:
            return {}
        try:
            cfg = repoconfig.RepoConfig.from_text(p.stdout.decode("utf-8"))
        except (repoconfig.ConfigError, UnicodeDecodeError):
            return {}
        named = set((cfg.raw.get("commands") or {}))
        names = [c for c in need if c in named]
        if not names:
            return {}
        out = {}
        if runnermod.SETUP_COMMAND in named:
            r = run(tctx, cfg, cfg.command(runnermod.SETUP_COMMAND)["cmd"], "after-setup")
            if not _ok(r):
                self.say(f"[{n}] {case['id']}: setup red after the run — the checks are not run")
                return {}
        for c in names:
            r = run(tctx, cfg, cfg.command(c)["cmd"], f"after-{c}")
            out[c] = None if r["timed_out"] else r["exit_code"]
        self.say(f"[{n}] {case['id']}: after the run: " + ", ".join(f"{c} {e}" for c, e in out.items()))
        return out

    def _hidden(self, n, case, got, tctx, run, why=None):
        """1.3.0 V5: the case's hidden tests written over the run's branch head (`tctx`: the after-run worktree) and
        run — the behavior files (Solved) and the api files (reported) — through the run boundary. → the result's
        `hidden`. A failure to write or run them is `not-run` with the reason, never an infra failure of the case."""
        h = case["hidden"]
        v = h.get("verified") or {}
        verified = bool(v.get("base_fail") and v.get("merge_pass") == v.get("merge_runs") and v.get("merge_runs"))
        out = {"status": "not-run", "reason": why, "solved": None, "verified": verified, "behavior": None,
               "api": None, "overlaid_branch_file": [], "head": got.get("head")}
        if not got.get("head"):
            return dict(out, reason="the run left no branch head")
        if tctx is None:
            return out
        behavior, api = evalhidden.split_kinds(h)
        try:
            out["overlaid_branch_file"] = evalhidden.overlay(tctx.work_tree, h, self.environ, got["changed_paths"])
            cfg = evalhidden.config_or_empty(tctx.work_tree, got["head"], self.environ)
            for kind, paths in (("behavior", behavior), ("api", api)):
                if not paths:
                    continue
                r = run(tctx, cfg, evalhidden.command_line(h, paths), f"hidden-{kind}")
                out[kind] = {"files": paths, "exit_code": r["exit_code"], "timed_out": r["timed_out"],
                             "duration_s": r["duration_s"],
                             "log": os.path.relpath(r["log"], self.run_dir) if r.get("log") else None}
            out["status"] = "ran"
            out["solved"] = _ok(out["behavior"]) if behavior else None
        except (evalhidden.HiddenError, gitops.GitError, EvalRunError, OSError, ValueError) as e:
            out["reason"] = f"{type(e).__name__}: {e}"[:500]
        self.say(f"[{n}] {case['id']}: hidden tests {out['status']}"
                 + (f", solved {out['solved']}" if out["status"] == "ran" else f" — {out['reason']}")
                 + ("" if verified else " (not F2P-verified: not counted)"))
        return out

    def _prepare(self, n, case, checkout, clone, row):
        """1.2.0 DC4: prepare_files into the case's clone → its warning notes (also printed); row["prepare"] keeps
        where from, what was copied and the globs that found no file."""
        copied, missing, total, problem = prepare_files(checkout, clone, case["base_sha"], case["issue"]["number"],
                                                        self.environ)
        if not total and problem is None:
            return []
        row["prepare"] = {"from": checkout, "copied": copied, "missing": missing}
        notes = [problem] if problem else []
        if missing:
            notes.append(repoconfig.prepare_missing_note(missing, total, checkout))
        self.say(f"[{n}] {case['id']}: worktree_prepare from {checkout}: {len(copied)} file(s) copied into the clone")
        for note in notes:
            self.say(f"[{n}] {case['id']}: warning: {note}")
        return notes

    def _play(self, case, clone, env, case_home, cdir, spent_before, start, human):
        """Run the engine on the case until it ends → (status, reason, quota reset)."""
        repo, num = case["repo"], case["issue"]["number"]
        answers = list(case.get("human_answers") or ())
        used = 0
        leader_resumes = 0
        tail = ["--repo", repo, "--issue", str(num), "--foreground"]
        argv = engine_argv(self.engine, self.stage, "dev", *tail, "--mode", codes.RunMode.UNATTENDED.value,
                           "--checkout", clone)
        log_path = pathsmod.EnginePaths(case_home, repo, num).log
        while True:
            rc, why = self._engine(argv, clone, env, os.path.join(cdir, "engine.out"), log_path, case_home, repo, num,
                                   spent_before, start)
            if why is not None:
                return (QUOTA, "the account's usage limit (the engine waited)", why[1]) if why[0] == QUOTA \
                    else (INFRA, why[1], None)
            state = _state(case_home, repo, num) or {}
            if rc == EXIT_OK:
                return RAN, None, None
            q = quota_stop(state)
            if q is not None:
                return QUOTA, "the account's usage limit (infra-stop)", q if q is not True else None
            stop = state.get("stop") or {}
            if rc == EXIT_NEEDS_HUMAN:
                j = next((k for k in range(used, len(answers)) if (answers[k].get("step"), answers[k].get("code"))
                          == (stop.get("step"), stop.get("reason"))), None)
                if j is None:
                    human["left"] = {"step": stop.get("step"), "reason": stop.get("reason")}
                    return RAN, None, None
                human["skipped"] += list(range(used, j))
                a = answers[j]
                used = j + 1
                human["given"] += 1
                args = ["resume", *tail, "--answer", a["answer"]]
                if a.get("target") and a["answer"] in (codes.LeaderAnswer.RERUN.value, codes.LeaderAnswer.SKIP.value):
                    args += ["--step", a["target"]]
                if a.get("reason"):
                    args += ["--reason", codes.leader_reason(a["reason"])]     # 1.2.0 R6a: resume takes today's name
                if a.get("note"):
                    note = os.path.join(cdir, f"answer-{human['given']}.md")
                    with open(note, "w", encoding="utf-8") as f:
                        f.write(a["note"])
                    args += ["--note-file", note]
                argv = engine_argv(self.engine, self.stage, *args)
                continue
            if rc == EXIT_NEEDS_LEADER and leader_resumes < MAX_LEADER_RESUMES:
                leader_resumes += 1
                argv = engine_argv(self.engine, self.stage, "resume", *tail)
                continue
            if rc == EXIT_NEEDS_LEADER:
                return RAN, None, None
            return INFRA, f"engine exit {rc}: {_tail(os.path.join(cdir, 'engine.out'))}", None

    def _engine(self, argv, cwd, env, out_path, log_path, case_home, repo, num, spent_before, start):
        """One engine process, watched → (rc, None) or (None, (QUOTA, reset) | (INFRA, why)) when it was stopped."""
        seen, _ = _log_lines(log_path)
        with open(out_path, "ab") as out:
            out.write(f"\n$ {' '.join(argv[-12:])}\n".encode())
            out.flush()
            p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                 stderr=subprocess.STDOUT, start_new_session=True)
        try:
            self._engine_started(p.pid)
            while True:
                try:
                    return p.wait(timeout=self.poll_s), None
                except subprocess.TimeoutExpired:
                    pass
                seen2, new = _log_lines(log_path, seen)
                reset = quota_wait(new)
                if reset is not None:
                    _stop(p)
                    return None, (QUOTA, reset)
                seen = seen2
                cost = _spent(case_home, repo, num)
                if spent_before + cost > self.cap:
                    _stop(p)
                    return None, (INFRA, f"stopped: --max-total-usd {self.cap:.2f} passed during the case "
                                         f"(${spent_before:.2f} + ${cost:.2f})")
                if time.monotonic() - start > self.wall_s:
                    _stop(p)
                    return None, (INFRA, f"stopped: the case ran past {self.wall_s:.0f}s")
        finally:
            if p.poll() is None:
                _stop(p)


def _stop(p):
    """SIGTERM to the engine's process group (the engine cleans up: driver._interruptible), SIGKILL after the grace."""
    for sig, wait in ((signal.SIGTERM, KILL_GRACE_S), (signal.SIGKILL, 10)):
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            p.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue


def _tail(path, n=600):
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - n))
            return " ".join(f.read().decode("utf-8", "replace").split())
    except OSError:
        return ""


def _gh_summary(state_dir):
    calls = evalgh.calls(state_dir)
    kinds = {}
    for c in calls:
        kinds[c["kind"]] = kinds.get(c["kind"], 0) + 1
    unsupported = sorted({" ".join(c["argv"][:4]) for c in calls
                          if c["kind"] in (evalgh.UNSUPPORTED, evalgh.UNSUPPORTED_WRITE)})
    st = evalgh.load(state_dir)
    return {"calls": kinds, "unsupported": unsupported[:20],
            "pulls": [{"number": p["number"], "head": p["head"], "draft": p["draft"]} for p in st["pulls"].values()],
            "comments_written": sum(1 for c in st["comments"] if c["login"] == evalgh.ENGINE_LOGIN)}


def resumable(row):
    st = str(row.get("status") or "")
    return st in (QUOTA, RUNNING, INTERRUPTED) or st.startswith(NOT_STARTED)


def engine_alive(pid):
    """1.2.0 RR1: does the process group `pid` (an engine the runner started with start_new_session) still have a
    member? (macOS answers EPERM for a group of only a zombie leader: gone, as session.kill_group reads it.)"""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return False
    try:
        os.killpg(pid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def _lock(run_dir, run_id):
    try:
        return replaymod.lock_run(run_dir, f"evaluation run {run_id}")
    except replaymod.ReplayError as e:
        raise EvalRunError(str(e)) from None


def _set_aside(path):
    if not os.path.lexists(path):
        return None
    k = 1
    while os.path.lexists(f"{path}.attempt-{k}"):
        k += 1
    os.rename(path, f"{path}.attempt-{k}")
    return f"{path}.attempt-{k}"


# --- 1.3.0 V10: the cases are unreadable while an engine runs ---------------------------------------------------------

def cases_canary(folder):
    """1.3.0 V10 (design §3.4 '읽기 거부 확인'): lock the cases folder (evalset.lock_cases: mode 0) and try to list it
    and read a case file as this user — the engine's sessions run as the same user, so what this process cannot read
    they cannot either, whatever tool they use. Readable → EvalRunError: the run is refused (a canary that fails). The
    folder gets its mode back either way."""
    names = sorted(n for n in os.listdir(folder) if n.endswith(evalsetmod.CASE_SUFFIX))
    mode = evalsetmod.lock_cases(folder)
    leaked = []
    try:
        for probe in (lambda: os.listdir(folder), lambda: open(os.path.join(folder, names[0]), "rb").close()):
            try:
                probe()
                leaked.append(probe)
            except PermissionError:
                pass
            except (OSError, IndexError):
                pass
    finally:
        evalsetmod.unlock_cases(folder, mode)
    if leaked:
        raise EvalRunError(f"the cases folder {folder} stays readable while it is locked (mode 0) — the engine's "
                           "sessions could read the cases and their hidden tests' names: run refused (canary)")
    return True


# --- 1.3.0 V4: evalset hidden verify (F2P) ----------------------------------------------------------------------------

HIDDEN_TMP = ("tmp", "evalset", "hidden")
MERGE_RUNS = 3


def srt_bin_of(environ, home):
    """GLD_SRT_BIN (absolute) → <engine home>/srt/node_modules/.bin/srt → `srt` on PATH, else None."""
    cand = environ.get("GLD_SRT_BIN")
    if cand:
        return cand if os.path.isabs(cand) else None
    local = os.path.join(home, "srt", "node_modules", ".bin", "srt")
    if os.path.isfile(local):
        return local
    found = shutil.which("srt", path=environ.get("PATH", ""))
    return os.path.realpath(found) if found else None


def _ok(r):
    return r is not None and r["exit_code"] == 0 and not r["timed_out"]


def verify_case(case, checkout, environ, run, tmp, runs=MERGE_RUNS, version="unknown"):
    """F2P of one case's hidden tests → {case, ok, why, verified, base, merges, api_base, api_merge}. `run(tctx, cfg,
    command, label)` runs one command in the tree (evalhidden.SrtRun; tests: ShellRun). `tmp` = a fresh folder, removed
    after."""
    h = case.get("hidden")
    if not h:
        return {"case": case["id"], "ok": False, "why": "no hidden block", "verified": None}
    behavior, api = evalhidden.split_kinds(h)
    if not behavior:
        return {"case": case["id"], "ok": False, "why": "no behavior file (only api files: Solved is never scored)",
                "verified": None}
    os.makedirs(tmp)
    tctx = clone = None
    try:
        clone, _, _, _ = prepare_repository(checkout, case["base_sha"], case["repo"].split("/")[1], tmp, environ)
        if not replaymod._reachable(clone, h["merged_sha"], environ):
            raise EvalRunError(f"merged commit {h['merged_sha']} is not a commit of {checkout}")
        tctx = evalhidden.work_tree(clone, case["base_sha"], os.path.join(tmp, "tree"), environ)
        prepare_files(checkout, tctx.work_tree, case["base_sha"], case["issue"]["number"], environ)
        cfg = evalhidden.config_or_empty(tctx.work_tree, case["base_sha"], environ)
        evalhidden.overlay(tctx.work_tree, h, environ)
        base = run(tctx, cfg, evalhidden.command_line(h, behavior), "base-behavior")
        api_base = run(tctx, cfg, evalhidden.command_line(h, api), "base-api") if api else None
        evalhidden.checkout_in(tctx, h["merged_sha"])
        cfg = evalhidden.config_or_empty(tctx.work_tree, h["merged_sha"], environ)
        merges = [run(tctx, cfg, evalhidden.command_line(h, behavior), f"merge-behavior-{i}")
                  for i in range(1, runs + 1)]
        api_merge = run(tctx, cfg, evalhidden.command_line(h, api), "merge-api") if api else None
    finally:
        if tctx is not None:
            try:
                gitops.remove_worktree(tctx, tctx.work_tree)
            except gitops.GitError:
                pass
        _rmtree(tmp)
    base_fail = base["exit_code"] not in (0, None) and not base["timed_out"]
    passes = sum(1 for m in merges if _ok(m))
    verified = {"at": _now(), "base_fail": base_fail, "merge_pass": passes, "merge_runs": runs,
                "flaky": 0 < passes < runs, "engine": version}
    why = None
    if not base_fail:
        why = "the tests do not fail on the base" + (" (timed out)" if base["timed_out"] else "")
    elif passes < runs:
        why = (f"flaky on the merged commit ({passes}/{runs} passed)" if passes else
               "the tests do not pass on the merged commit")
    return {"case": case["id"], "ok": why is None, "why": why, "verified": verified, "base": base, "merges": merges,
            "api_base": api_base, "api_merge": api_merge}


def _exit(r):
    if r is None:
        return "—"
    return "timeout" if r["timed_out"] else str(r["exit_code"])


def verify_cli(args, environ, out, run_factory=None):
    """engine.py evalset hidden verify → exit 0 (every case verified), 1 (one is not); EvalsetError → refused."""
    cases_dir = evalsetmod._cases_arg(args.cases, environ)
    allc = evalsetmod.load_cases(cases_dir)
    ids = args.case or sorted(i for i, c in allc.items() if c.get("hidden"))
    missing = [i for i in ids if i not in allc]
    if missing:
        raise EvalRunError(f"no such case in {cases_dir}: {', '.join(missing)}")
    if args.runs < 1:
        raise EvalRunError("--runs must be 1 or more")
    home = pathsmod.engine_home(environ)
    records = os.path.abspath(os.path.expanduser(args.records)) if args.records else measuremod.default_records(environ)
    overrides = _checkouts(args.checkout)
    version = engine_version(THIS_ENGINE)
    rows = []
    out.write("| 사례 | base (실패해야) | 머지 (통과해야) | api base → 머지 | 판정 |\n|---|---|---|---|---|\n")
    for i, cid in enumerate(ids, 1):
        case = allc[cid]
        co = checkout_of(case, overrides, records)
        if co is None:
            row = {"case": cid, "ok": False, "why": no_checkout_reason(case), "verified": None}
        else:
            tmp = os.path.join(home, *HIDDEN_TMP, f"{os.getpid()}-{i}")
            run = (run_factory or (lambda work: evalhidden.SrtRun(environ, home, work, case["repo"],
                                                                  srt_bin_of(environ, home), evalsetmod.PLUGIN_ROOT)))(
                tmp + ".run")
            try:
                row = verify_case(case, co, environ, run, tmp, runs=args.runs, version=version)
            except (EvalRunError, evalhidden.HiddenError, gitops.GitError, OSError) as e:
                row = {"case": cid, "ok": False, "why": f"{type(e).__name__}: {e}"[:500], "verified": None}
            finally:
                _rmtree(tmp + ".run")
        rows.append(row)
        v = row.get("verified")
        out.write(f"| {cid} | {_exit(row.get('base'))} | "
                  + (f"{v['merge_pass']}/{v['merge_runs']}" if v else "—")
                  + f" | {_exit(row.get('api_base'))} → {_exit(row.get('api_merge'))} | "
                  + ("검증됨" if row["ok"] else f"아님: {row['why']}") + " |\n")
        if args.write and v is not None:
            path = os.path.join(cases_dir, cid + evalsetmod.CASE_SUFFIX)
            got = evalsetmod._json(path)
            got["hidden"]["verified"] = v
            evalsetmod.check_case(got, path, cases_dir)
            _write_json(path, got)
    ok = sum(1 for r in rows if r["ok"])
    out.write(f"{ok}/{len(rows)} verified" + (" (written into the case files)" if args.write else "") + "\n")
    return 0 if ok == len(rows) else 1


# --- the command -------------------------------------------------------------------------------------------------------

def _usd(x):
    return "—" if x is None else f"${x:.2f}"


def run_cli(args, environ, out):
    """engine.py evalset run → exit code (0 done / dry run, 4 stopped on the usage limit; EvalsetError → refused)."""
    cases_dir = evalsetmod._cases_arg(args.cases, environ)
    allc = evalsetmod.load_cases(cases_dir)
    ids = args.case or sorted(allc)
    missing = [i for i in ids if i not in allc]
    if missing:
        raise EvalRunError(f"no such case in {cases_dir}: {', '.join(missing)}")
    if args.resume and not args.run_id:
        raise EvalRunError("--resume needs the --run-id of the run to continue")
    records = os.path.abspath(os.path.expanduser(args.records)) if args.records else measuremod.default_records(environ)
    patch = load_config_patch(os.path.abspath(os.path.expanduser(args.config_patch))) if args.config_patch else None
    try:
        override = replaymod.read_override_file(os.path.abspath(os.path.expanduser(args.override))) \
            if args.override else None                                         # 1.4.0 P11
    except replaymod.ReplayError as e:
        raise EvalRunError(str(e)) from None
    runner = Runner(environ, cases_dir, [allc[i] for i in ids], args.max_total_usd, engine_dir=args.engine,
                    stage=args.engine_stage, run_id=args.run_id, checkouts=_checkouts(args.checkout), records=records,
                    out=out, poll_s=args.poll if args.poll else POLL_S, config_patch=patch, repeat=args.repeat,
                    override=override, variant=args.variant)
    todo = runner.remaining()[1] if args.resume else list(enumerate(runner.cases, 1))
    usd = round(sum(expected_usd(c) for _, c in todo), 4)
    out.write(f"evalset run {runner.run_id}: {len(todo)} case(s)" + (f" of {len(ids)} (resume)" if args.resume else "")
              + f", engine {runner.version} ({runner.engine}), expected {_usd(usd)}, cap {_usd(runner.cap)}\n")
    if patch:                                                                  # 1.3.0 V7
        out.write(f"config patch {args.config_patch} (sha256 {patch[1][:12]}): one settings commit over each base, "
                  "in the clone only\n")
    if override:                                                               # 1.4.0 P11
        out.write(f"contract overrides {args.override} (sha256 {override['sha256'][:12]}, "
                  f"{len(override['entries'])} applied): the files and features.repo-contracts on in one commit over "
                  "each base, in the clone only\n")
    if args.variant:                                                           # 1.4.1 lean ④
        out.write(f"variant {args.variant}: the developer / tech-lead personas of each base with 1.4.1 lean ①'s lines "
                  + ("put in" if args.variant == PERSONA_LEAN else "taken out") + " in one commit over it, in the clone "
                  "only\n")
    if args.repeat > 1 or runner.commit:                                       # 1.3.0 V8
        key = runner.v8_report()["control_key"]
        cached = evalcompare.cached_runs(key, environ, exclude=runner.run_id)
        out.write(f"repeat {args.repeat} · engine commit {runner.commit[:12] if runner.commit else 'none'} · "
                  f"control key {(key or 'none')[:12]}"
                  + (f" · a finished run with this key: {', '.join(f'{r} (×{k})' for r, k in cached)} — compare "
                     "against it instead of running the control again" if cached else "") + "\n")
    if not (args.yes and args.max_total_usd is not None):
        need = [x for x, ok in (("--yes", args.yes), ("--max-total-usd", args.max_total_usd is not None)) if not ok]
        out.write(f"dry run (no session, no clone, nothing written) — add {' and '.join(need)} to run\n")
        out.write("| # | 사례 | 저장소 | base | 체크아웃 | base 있음 | 사람 답 | 검토 | 예상 |\n"
                  "|---|---|---|---|---|---|---|---|---|\n")
        keep = {n for n, _ in todo}
        for r in runner.plan_rows():
            if r["n"] in keep:
                there = "—" if r["base_there"] is None else ("예" if r["base_there"] else "아니오")
                out.write(f"| {r['n']} | {r['case']} | {r['repo']} | {r['base_sha'][:12]} | {r['checkout'] or '없음'} "
                          f"| {there} | {r['human_answers']} | {r['review']} | {_usd(r['expected_usd'])} |\n")
        out.write(f"| | 합 | | | | | | | {_usd(usd)} |\n")
        return 0
    rep = runner.run(resume=args.resume)
    left = [r for r in rep["rows"] if resumable(r)]
    again = ["engine.py", "evalset", "run", "--run-id", runner.run_id, "--resume", "--yes", "--max-total-usd",
             f"{runner.cap:g}"] + (["--cases", cases_dir] if args.cases else []) \
        + [x for i in (args.case or ()) for x in ("--case", i)] \
        + (["--config-patch", args.config_patch] if args.config_patch else []) \
        + (["--override", args.override] if args.override else []) \
        + (["--variant", args.variant] if args.variant else []) \
        + (["--repeat", str(args.repeat)] if args.repeat > 1 else [])
    stop = rep.get("stopped")
    if stop and stop["reason"] == INTERRUPTED:                 # 1.2.0 RR1
        out.write(f"interrupted (signal {stop['signal']}) — {len(left)} case(s) not run, spent ${rep['spent_usd']:.2f}\n"
                  f"continue (only those run): {' '.join(again)}\n")
        return 128 + int(stop["signal"])
    if stop:
        out.write(f"stopped: the account's usage limit at case {stop['case']} (resets "
                  f"{replaymod._iso(stop['reset_at']) if stop.get('reset_at') else '?'}) — {len(left)} case(s) not "
                  f"run, spent ${rep['spent_usd']:.2f}\ncontinue after the reset (only those run): {' '.join(again)}\n")
        return EXIT_REFUSED
    nock = [r for r in left if r.get("status") == NOT_STARTED_CHECKOUT]       # 1.2.0 DC4
    capl = [r for r in left if r.get("status") != NOT_STARTED_CHECKOUT]
    out.write(f"done: {runner.run_dir} — spent ${rep['spent_usd']:.2f}; results in {RESULTS}/"
              + (f"; {len(capl)} case(s) not started (cap) — continue with a higher cap: {' '.join(again)}"
                 if capl else "")
              + (f"; {len(nock)} case(s) not started (no checkout) — continue with --checkout O/N=PATH: "
                 f"{' '.join(again)}" if nock else "") + "\n")
    return 0


def add_parsers(ep, parser_class=None):
    """engine.py evalset run | hidden verify | compare (ep = the evalset subparsers, evalset.add_parsers)."""
    import argparse
    evalcompare.add_parsers(ep)                                          # 1.3.0 V8
    hp = ep.add_parser("hidden", help="1.3.0 V4: the cases' hidden tests").add_subparsers(
        dest="hidden_action", required=True, parser_class=parser_class or ep._parser_class)
    v = hp.add_parser("verify", allow_abbrev=False,
                      help="F2P: the hidden behavior tests fail on the base and pass on the merged commit every time "
                           "(the run boundary; no session)")
    v.add_argument("--cases", metavar="DIR", help="the cases folder (default: <engine home>/evalset/cases)")
    v.add_argument("--case", action="append", metavar="ID", help="one case (one each; default: every case with hidden)")
    v.add_argument("--checkout", action="append", metavar="O/N=PATH",
                   help="the user's checkout of a repository, read only (default: the original's main checkout)")
    v.add_argument("--records", metavar="DIR", help="where the originals' state.json are (default: <engine home>/records)")
    v.add_argument("--runs", type=int, default=MERGE_RUNS, help="runs on the merged commit (default 3; all must pass)")
    v.add_argument("--write", action="store_true", help="write hidden.verified into each case file")
    x = ep.add_parser("run", allow_abbrev=False,
                      help="run the cases with an engine tree, offline from GitHub (dry run unless --yes and "
                           "--max-total-usd)")
    x.add_argument("--cases", metavar="DIR", help="the cases folder (default: <engine home>/evalset/cases)")
    x.add_argument("--case", action="append", metavar="ID", help="one case (one each; default: every case)")
    x.add_argument("--checkout", action="append", metavar="O/N=PATH",
                   help="the user's checkout of a repository, read only (default: the original's main checkout)")
    x.add_argument("--records", metavar="DIR", help="where the originals' state.json are (default: <engine home>/records)")
    x.add_argument("--engine", metavar="DIR", help="the engine tree under evaluation (default: this one)")
    x.add_argument("--max-total-usd", type=float, default=None, help="the run's spend cap (required to run)")
    x.add_argument("--yes", action="store_true", help="really run (paid sessions)")
    x.add_argument("--run-id", default=None)
    x.add_argument("--resume", action="store_true",
                   help="continue the run --run-id: only its quota / not-started cases (the same cases)")
    x.add_argument("--config-patch", metavar="FILE",
                   help="1.3.0 V7: a JSON object merged into each base's .claude/guild/config.json as one commit in the "
                        "clone (a switch to try: {\"features\": {\"x\": true}}); the results carry its sha256")
    x.add_argument("--override", metavar="FILE",
                   help="1.4.0 P11: a repository contract overrides file (its texts beside it, checked as the engine "
                        "checks it) — written with features.repo-contracts on as one commit over each base in the "
                        "clone (with --config-patch: the same commit); the results carry its sha256 and blob")
    x.add_argument("--variant", choices=VARIANTS, default=None,
                   help="1.4.1 lean ④: persona-lean puts 1.4.1 lean ①'s lines into each base's developer / tech-lead "
                        "persona, persona-lean-off takes them out — one commit over the base in the clone (with "
                        "--config-patch / --override: the same commit); the results carry the name and commit")
    x.add_argument("--repeat", type=int, default=1, metavar="K",
                   help="1.3.0 V8: every case K times, repeat by repeat (a control or a variant: 2 — the noise of "
                        "`evalset compare`)")
    x.add_argument("--engine-stage", type=int, default=None, help=argparse.SUPPRESS)
    x.add_argument("--poll", type=float, default=None, help=argparse.SUPPRESS)
    return x
