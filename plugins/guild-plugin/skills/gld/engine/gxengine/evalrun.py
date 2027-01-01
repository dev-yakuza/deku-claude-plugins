"""1.2.0 M10b: the evaluation set runner — `engine.py evalset run` plays each case's Issue end to end with an engine
tree, offline from GitHub, and writes one evalset-result per case (design/guild/24-redesign/v120/plan-1-2.md §3.1
M10, §9-5).

    engine.py evalset run [--cases DIR] [--case ID …] [--checkout O/N=PATH …] [--records DIR] [--engine DIR]
                          [--max-total-usd USD] [--yes] [--run-id ID [--resume]] [--config-patch FILE] [--repeat K]
                          [--override [O/N=]FILE …] [--seed-knowledge [--seed-knowledge-from [O/N=]DIR …]]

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
    resume with another file is refused. 1.5.6 E12: a patch that sets one repository's own settings (anything but
    PATCH_ARM_KEYS — commands, paths, hosts, …) is refused when the cases are of several repositories
    (check_patch_repos: it would go into every case's base).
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
 1.5.6 E8: (a) the human answers a case took are written to <case>/human.json before each is handed over — a
    runner killed before row.json continues them from there, not from the first; (b) every `evalset run` (dry run
    too) names the temp folders cut cases of other runs keep (kept_cut); (d) see --seed-knowledge-from.
 1.5.0 oe6: a case cut short — interrupted (SIGTERM …) or left `running` by a killed runner — goes on where it was
    on `--resume` when its folders are there (Runner.continuable: the case folder with the engine's state and the fake
    GitHub, the temp folder with the clone and the bare origin — an interrupted case's temp folder is kept for it):
    the engine is started on it again (`dev` continues an Issue with state), the human answers from where they were,
    the minutes of the segments added up, the cost the larger of the totals and the sessions' sum; row and result
    `resumed: k`, run.json's resume entry `continued`. Without its folders it runs from the start as before
    (`restarted` with the reason). `--case-wall-min N` (default 480 = CASE_WALL_S) bounds one case's engine calls.
 5. stops: the account's usage limit (a `wait` log line with a reset time, or an infra-stop for quota) → the
    engine is stopped, the case is `quota`, the cases after it `not-started: quota`, exit 4 with the --resume
    line; a case whose expected cost would pass --max-total-usd is `not-started: max-total-usd` (and so are the
    rest); a running case whose cost passes it is stopped (`infra-failed`). `--run-id ID --resume` runs again the
    run's `quota` and `not-started` cases only (the same cases in the same order), the earlier attempt's folder
    kept as `<n>-<id>.attempt-<k>`.

1.5.0 oe7 — `--detach` (OE-4): the runner started by the engine in a session of its own (lifecycle.spawn_detached, the
supervisor sprint run / flow run use; log runs/<id>/runner.log, exit code runner.rc) and this command back at once;
every runner writes runs/<id>/runner.pid {pid, its start time}. `evalset wait --run-id X [--until case|done]
[--timeout-min 100]` reads run.json and the runner every minute (no session): 0 a case / the run ended, 3 timed out,
4 the runner is gone and the run unfinished (→ --resume --detach). `evalset stop --run-id X` sends SIGTERM to that one
pid. The dry run adds each case's expected minutes (the original's × 1.2), ⚠ past half the case wall, and says
--detach for a run past two hours.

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
import errno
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
    lifecycle, replay as replaymod, repoconfig, runner as runnermod, streamjson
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
ENV_CASES_LOCKED, ENV_DISK_FULL, ENV_RUNNER, ENV_COLLECT = "cases-locked", "disk-full", "runner-broken", \
    "collect-failed"
"""1.5.0 M2: a row's `env` {kind} — the case failed for the machine, not for the engine under evaluation: the cases
folder held by another run (M2-D1), a full disk (M2-D4), the runner's own python broken (M2-D3: a module gone), the
result not collected (M2-D3). The result says infra-failed; --resume runs the case again (resumable) — a collect
failure whose folders are there is collected again (no engine call)."""
ENV_STOPS = (ENV_CASES_LOCKED, ENV_DISK_FULL, ENV_RUNNER)
"""The env kinds that stop the run (report `stopped` {reason: kind}): every later case would fail the same way within
seconds (the m2-C run: ten cases infra-failed in a minute). The rest are `not-started: <kind>` (resumable)."""
DISK_FULL = re.compile(r"No space left on device|\[Errno 28\]|ENOSPC|Disk quota exceeded", re.I)
MIN_FREE_GB = 10.0
"""1.5.0 M2-D4: the free space a case needs on the run's disk (a word_app case left ≈4.7 GB of engine cache) — checked
before the run and before each case (`--min-free-gb`; 0: no check)."""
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


def expected_s(case):
    """1.5.0 oe7: the original's duration_s × DURATION_FACTOR, or None."""
    d = (case.get("baseline") or {}).get("duration_s")
    return round(d * DURATION_FACTOR, 1) if isinstance(d, (int, float)) else None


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


PATCH_ARM_KEYS = frozenset({"format", "features", "allowed_models", "allowed_efforts", "run_timeout_min",
                            "irreversible_levels", "followups_dry_run"})
"""1.5.6 E12: the config keys a patch may set for cases of several repositories — an arm's condition (a switch, a
model or effort list, a limit, a level), the same for every case. Every other key (commands, toolchain_prepare,
path_rules, pr_title, registry_hosts, cache_env, run_env, secret_paths, worktree_prepare, sandbox_exceptions,
quarantine, not_checked_locally, outside_checks, source) names one repository's commands, paths or hosts."""


def patch_repo_keys(patch):
    """1.5.6 E12: the top-level keys of a config patch that are one repository's settings (not PATCH_ARM_KEYS)."""
    return sorted(k for k in patch if k not in PATCH_ARM_KEYS)


def check_patch_repos(patch, repos, name):
    """1.5.6 E12 (v150-m1fix §2.2): a config patch goes into every case's base — one that sets a repository's own
    settings while the cases are of several repositories would put them into the other repositories' cases (a
    command, a path, a host that is not theirs). Refused (EvalRunError) naming the keys; one repository: no check."""
    keys = patch_repo_keys(patch)
    if keys and len(repos) > 1:
        raise EvalRunError(f"--config-patch {name}: {', '.join(keys)} {'is' if len(keys) == 1 else 'are'} one "
                           f"repository's settings and the cases are of {', '.join(repos)} — it would go into every "
                           f"one; patch only {', '.join(sorted(PATCH_ARM_KEYS - {'format'}))} for cases of several "
                           "repositories, or run each repository's cases apart (--case) and compare them apart")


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
    `message` the commit's subject. 1.5.6 E8(d): a file whose text is None is taken out in that commit."""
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
            if body is None:                                             # 1.5.6 E8(d): a file the commit takes out
                _git_patch(origin, "update-index", "--index-info", environ=env,     # a bare origin: no work tree
                           input=f"0 {'0' * 40}\t{rel}\n")
                continue
            fb = _out(_git_patch(origin, "hash-object", "-w", "--stdin", environ=env, input=body))
            _git_patch(origin, "update-index", "--add", "--cacheinfo", f"100644,{fb},{rel}", environ=env)
        tree = _out(_git_patch(origin, "write-tree", environ=env))
        return _out(_git_patch(origin, "commit-tree", tree, "-p", base_sha, "-m",
                               message or ("chore: evalset config patch (1.3.0 V7)" if not files else
                                           "chore: evalset contract overrides (1.4.0 P11)"), environ=env))
    finally:
        if os.path.exists(index):
            os.unlink(index)


def prepare_repository(checkout, base_sha, name, tmp, environ, patch=None, override=None, variant=None,
                       seed_files=None):
    """(1) → (main checkout, bare origin, default branch, the base the engine starts from). Read only over `checkout`
    (rev-parse, for-each-ref, cat-file; its objects borrowed through alternates). 1.3.0 V7: with `patch` the default
    branch is pinned at one config commit over the base (commit_config_patch) — that commit is the run's base. 1.4.0
    P11: `override` (replay.read_override_file) — its files and features.repo-contracts on go into that commit too.
    1.4.1 lean ④: `variant` (VARIANTS) — its persona files (variant_files) go into that commit too (alone: a commit of
    those files only). 1.5.0 sw3: `seed_files` ({repository path: text} — --seed-knowledge-from DIR's facts) go into
    that commit too; 1.5.6 E8(d): in place of the base's — a base facts file the seed has not is taken out in that
    commit (seed_left_out), so the case starts with the seed's facts and no others."""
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
    if seed_files:                                     # 1.5.0 sw3 · 1.5.6 E8(d): the seed is the facts folder
        files.update({rel: None for rel in seed_left_out(origin, base_sha, seed_files, environ)})
    files.update(seed_files or {})
    start = commit_config_patch(origin, base_sha, patch, environ, files=files,
                                message=None if patch else (f"chore: evalset variant {variant} (1.4.1)" if variant
                                                            else "chore: evalset knowledge seed (1.5.0)")) \
        if patch or variant or seed_files else base_sha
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


# --- 1.5.6 G1 N6: the machine's heavy job --------------------------------------------------------------------------------

def heavy_job(user_home, environ, who):
    """Hold the machine's heavy-job lock of `user_home` (paths.heavy_job_lock) → the fd to close at the end; None when
    the job that started this run holds it (paths.HEAVY_JOB_ENV names the same file). Another holder (run_all, an
    end-to-end test module, another evaluation run) → EvalRunError naming it, nothing started."""
    path = pathsmod.heavy_job_lock(user_home)
    if environ.get(pathsmod.HEAVY_JOB_ENV) == path:
        return None
    try:
        return pathsmod.take_heavy_job(path, who)
    except pathsmod.HeavyJobBusy as e:
        raise EvalRunError(f"{e}: wait for it to end, then start this one") from None


def heavy_job_busy(user_home, environ):
    """heavy_job's refusal text, or None — a probe (nothing held after it); for --detach, said before it starts."""
    path = pathsmod.heavy_job_lock(user_home)
    if environ.get(pathsmod.HEAVY_JOB_ENV) == path:
        return None
    try:
        fd = heavy_job(user_home, environ, "a probe of evalset run --detach")
    except EvalRunError as e:
        return str(e)
    os.close(fd)
    return None


# --- 1.5.0 M2: failures of the machine, not of the engine ---------------------------------------------------------------

def env_failure(e, cases_dir):
    """1.5.0 M2: the ENV_* kind of an exception the runner met in a case, or None (a failure of that case): the cases
    folder held by another process (CasesBusy, or a PermissionError on a path in it — M2-D1), a full disk (ENOSPC, or
    a git / engine message saying it — M2-D4), the runner's python broken (an ImportError — M2-D3)."""
    if isinstance(e, evalsetmod.CasesBusy):
        return ENV_CASES_LOCKED
    if isinstance(e, PermissionError) and isinstance(e.filename, str) and _under(e.filename, cases_dir):
        return ENV_CASES_LOCKED
    if isinstance(e, OSError) and e.errno == errno.ENOSPC or DISK_FULL.search(str(e)):
        return ENV_DISK_FULL
    if isinstance(e, ImportError):
        return ENV_RUNNER
    return None


def _under(path, root):
    """`path` is `root` or in it — as given and resolved (a path in a mode-0 folder does not resolve)."""
    r = [os.path.abspath(root), os.path.realpath(root)]
    p = os.path.abspath(path)
    return any(p == x or p.startswith(x.rstrip(os.sep) + os.sep) for x in r)


def env_of_row(row, cases_dir, state=None):
    """1.5.0 M2: the ENV_* kind of a row an earlier runner wrote, or None — its `env`, else read from what it left
    (rows before M2): infra-failed for a PermissionError in the cases folder (the m2-C rows), a full disk or an
    ImportError named in its reason; `ran` with no outcome (the runner died collecting it — m2-C3); `ran` whose engine
    stopped on a full disk (`state`, its engine's state.json: the stop note — m2-C2: an engine error recorded as
    needs_human)."""
    env = row.get("env")
    if isinstance(env, dict) and env.get("kind"):
        return env["kind"]
    st, why = row.get("status"), str(row.get("reason") or "")
    if st == INFRA:
        m = re.match(r"PermissionError: \[Errno 13\] [^:]*: '([^']+)'", why)
        if m and _under(m.group(1), cases_dir):
            return ENV_CASES_LOCKED
        if DISK_FULL.search(why):
            return ENV_DISK_FULL
        if why.startswith(("ModuleNotFoundError", "ImportError")):
            return ENV_RUNNER
        return None
    if st == RAN and row.get("outcome") is None:
        return ENV_COLLECT
    if st == RAN and disk_full_stop(state):
        return ENV_DISK_FULL
    return None


def disk_full_stop(state):
    """1.5.0 M2-D4: the engine's stop names a full disk (an engine error's note: `[Errno 28] No space left on device` —
    the engine records it as needs_human / engine-error, which is no answer of the engine under evaluation)."""
    stop = (state or {}).get("stop") or {}
    return isinstance(stop, dict) and bool(DISK_FULL.search(" ".join(str(stop.get(k) or "") for k in
                                                                     ("note", "detail", "reason"))))


def _read_from(path, offset, limit=1 << 20):
    """The text of `path` from `offset` (at most the last `limit` bytes of it), '' when unreadable."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            end = f.tell()
            f.seek(max(offset, end - limit))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def free_gb(path):
    """The free space (GB) of the disk `path` is on (its nearest existing folder)."""
    p = os.path.abspath(path)
    while not os.path.exists(p) and os.path.dirname(p) != p:
        p = os.path.dirname(p)
    return shutil.disk_usage(p).free / 1e9


def disk_short(paths, need_gb):
    """1.5.0 M2-D4: None, or why the disk of one of `paths` has less than `need_gb` free (0: no check)."""
    if not need_gb:
        return None
    for p in paths:
        free = free_gb(p)
        if free < need_gb:
            return f"{free:.1f} GB free on the disk of {p}, less than --min-free-gb {need_gb:g}"
    return None


CACHE_DIRS = (("gld", "cache"), ("hidden", "gld", "cache"))
"""1.5.0 M2-D4: the engine caches of a case folder — the engine home's (toolchain copies: a flutter SDK ≈4.7 GB) and
the after-run checks' — removed when the case ends; its records, engine output and fake GitHub (what is measured)
stay."""


def remove_caches(cdir):
    """1.5.0 M2-D4: the case folder's engine caches removed → [the ones removed, relative]."""
    out = []
    for parts in CACHE_DIRS:
        d = os.path.join(cdir, *parts)
        if os.path.lexists(d) and _rmtree(d):
            out.append("/".join(parts))
    return out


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


SEED_FACTS_DIR = defaults.KNOWLEDGE_DIR + "/facts"


def seed_left_out(git_dir, base_sha, seed_files, environ=None):
    """1.5.6 E8(d) (v150-e-impl §6 (d)): the base's facts files (`*.md` directly in SEED_FACTS_DIR, as
    load_seed_facts reads a seed) the seed has not — the seed commit takes them out: the seed is a repository's facts
    folder today, and a file deleted since the base would otherwise stay beside it. Read only (`git_dir`: the user's
    checkout, or the bare origin borrowing its objects)."""
    p = _git(git_dir, "ls-tree", "--name-only", f"{base_sha}:{SEED_FACTS_DIR}", environ=environ, check=False)
    have = {f"{SEED_FACTS_DIR}/{n}" for n in _out(p).split("\n") if n.endswith(".md")} if p.returncode == 0 else set()
    return sorted(have - set(seed_files))


def load_seed_facts(folder):
    """1.5.0 sw3: ({repository path: text}, sha256) of `--seed-knowledge-from DIR` — every regular `*.md` of DIR (a
    repository's ⑥ facts folder today, with its Applies lines) as `.claude/guild/knowledge/facts/<name>.md`."""
    d = os.path.realpath(os.path.expanduser(folder))
    names = sorted(n for n in os.listdir(d) if n.endswith(".md") and os.path.isfile(os.path.join(d, n))
                   and not os.path.islink(os.path.join(d, n))) if os.path.isdir(d) else []
    if not names:
        raise EvalRunError(f"--seed-knowledge-from {folder}: no *.md file (a ⑥ facts folder)")
    files, h = {}, hashlib.sha256()
    for n in names:
        with open(os.path.join(d, n), encoding="utf-8") as f:
            text = f.read()
        files[f"{SEED_FACTS_DIR}/{n}"] = text
        h.update(f"{n}\0{text}\0".encode("utf-8"))
    return files, h.hexdigest()


# --- 1.5.0 M1-D2: a repository's file for the cases of that repository only (replay.per_repo) ---------------------------

origin_repo, _split_repo_value, _repo_values = replaymod.origin_repo, replaymod._split_repo_value, replaymod._repo_values


def per_repo(flag, values, repos, load, environ=None):
    """replay.per_repo — its refusal an EvalRunError."""
    try:
        return replaymod.per_repo(flag, values, repos, load, environ)
    except replaymod.ReplayError as e:
        raise EvalRunError(str(e)) from None


def _by_repo(flag, value, repos, is_one):
    """A Runner's {repository: value} of `value` — None ({}), {repository: value} (per_repo's) or one value (`is_one`:
    the cases' one repository's; refused when they are of several)."""
    if not value:
        return {}
    if is_one(value):
        if len(repos) > 1:
            raise EvalRunError(f"{flag}: the cases are of {', '.join(repos)} — give one O/N=PATH for each")
        return {r: value for r in repos}
    return dict(value)


def _one_sha(shas):
    """{repository: sha256} → one sha256: None (none), the one (one repository — the key of before), else the sha256 of
    every `repository=sha256` in order."""
    if len(shas) < 2:
        return next(iter(shas.values()), None)
    return hashlib.sha256(";".join(f"{r}={s}" for r, s in sorted(shas.items())).encode("utf-8")).hexdigest()


def seed_mismatch(checkout, base_sha, files, environ=None):
    """1.5.0 M1-D2: why seed facts (load_seed_facts' files) are not the case's repository's, or None — the base has a
    facts folder and no file of the seed is named as one of it (another repository's facts). A base with no facts
    folder tells nothing (the seed is how an old base gets today's facts). Read only."""
    p = _git(checkout, "ls-tree", "--name-only", f"{base_sha}:{SEED_FACTS_DIR}", environ=environ, check=False)
    have = {n for n in _out(p).split("\n") if n.endswith(".md")} if p.returncode == 0 else set()
    seed = {f.rsplit("/", 1)[-1] for f in files}
    if not have or have & seed:
        return None
    return (f"no file of the seed ({', '.join(sorted(seed))[:200]}) is a facts file of the base "
            f"{base_sha[:12]} ({', '.join(sorted(have))[:200]}) — another repository's facts?")


def seed_knowledge(engine, stage, case_home, repo, clone, ref, env):
    """1.5.0 sw3 (S8: a case's engine home is new, so the knowledge switches had no store): the ⑥ facts of the case's
    clone at `ref` (its base — with --seed-knowledge-from, the seed commit) put into the case's engine home with the
    engine tree under evaluation (`knowledge ingest --checkout CLONE --ref REF`) once, before the engine runs. Its
    output goes to <case>/knowledge-seed.out; a refusal is the case's infra failure (EvalRunError) — a knowledge arm
    without its store would measure nothing."""
    os.makedirs(pathsmod.repo_records(case_home, repo), exist_ok=True)
    out_path = os.path.join(os.path.dirname(case_home), "knowledge-seed.out")
    argv = engine_argv(engine, stage, "knowledge", "ingest", "--repo", repo, "--checkout", clone, "--ref", ref)
    with open(out_path, "wb") as out:
        p = subprocess.run(argv, cwd=clone, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                           timeout=600)
    if p.returncode != 0:
        raise EvalRunError(f"--seed-knowledge: knowledge ingest exit {p.returncode}: {_tail(out_path, 300)}")
    return _tail(out_path, 300)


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
    stop = (state or {}).get("stop")
    stop = stop if isinstance(stop, dict) else {}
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
    git = state.get("git") if isinstance(state.get("git"), dict) else {}    # 1.5.0 M2-D2: a stop before git is set
    wt = git.get("work_tree")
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
    stop = state.get("stop") if isinstance(state.get("stop"), dict) else {}
    dg = evalsetmod.last_done_gate(sessions)
    return {"outcome": outcome if outcome in OUTCOMES else None, "head": head,
            "merge_ready": merge_ready_of(runs, sessions, dg),             # 1.3.0 V6
            "stop_step": stop.get("step") if outcome != digestmod.OUTCOME_DONE else None,
            "changed_paths": changed, "runs": runs, "done_gate": dg,
            "done_gate_reruns": evalsetmod.done_gate_reruns(sessions),      # 1.5.0 oe1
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
    did not (scope); 1.5.0 oe1: without `hidden`, `outside_pr` — the changed paths outside the case's must_change,
    tests and docs/specs/ left out (evalset.outside_pr)."""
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
    else:                                       # 1.5.0 oe1 (OE-2): no hidden — against the case's must_change
        out["outside_pr"] = evalsetmod.outside_pr(case, got.get("changed_paths") or ())
    return out


def _spent(case_home, repo, issue):
    st = _state(case_home, repo, issue) or {}
    c = (st.get("totals") or {}).get("cost_usd")
    return float(c) if isinstance(c, (int, float)) else 0.0


STREAM_FILE, FACTS_FILE = "stream.jsonl", "facts.json"


def _session_cost(folder):
    """One recorded session's cost: its facts.json session.cost_usd, else the last `result` event of its stream (a
    resumed call: model_usage_since_last_result — streamjson.call_cost), else None (cut before any result: unpriced)."""
    fx = replaymod._read_json(os.path.join(folder, FACTS_FILE))
    c = ((fx or {}).get("session") or {}).get("cost_usd") if isinstance(fx, dict) else None
    if isinstance(c, (int, float)) and not isinstance(c, bool):
        return float(c)
    path = os.path.join(folder, STREAM_FILE)
    if not os.path.isfile(path) or os.path.islink(path):
        return None
    try:
        res = streamjson.result_event(streamjson.read_file(path))
    except OSError:
        return None
    if not isinstance(res, dict):
        return None
    got = streamjson.call_cost(res, resumed=isinstance(res.get("model_usage_since_last_result"), dict))
    return float(got) if got is not None else None


def partial_cost(case_home):
    """1.5.0 oe5 (O4): (USD, sessions unpriced) of every session recorded under the case's engine home — what a cut
    case spent though state.json totals (written at a session's end) do not hold it yet. Read only."""
    root = os.path.join(case_home, "records")
    total, unpriced = 0.0, 0
    for d, dirs, files in os.walk(root) if os.path.isdir(root) else ():
        dirs[:] = sorted(x for x in dirs if not os.path.islink(os.path.join(d, x)))
        if STREAM_FILE in files or FACTS_FILE in files:
            c = _session_cost(d)
            if c is None:
                unpriced += STREAM_FILE in files
            else:
                total += c
    return round(total, 6), unpriced


def cut_cost(case_home, repo, issue):
    """1.5.0 oe5: (cost, partial) of a case cut short — partial = partial_cost's sum, cost = the larger of it and
    state.json totals (None, None: no engine home)."""
    if not os.path.isdir(case_home):
        return None, None
    partial = partial_cost(case_home)[0]
    return max(_spent(case_home, repo, issue), partial), partial


# --- one run -----------------------------------------------------------------------------------------------------------

class Runner:
    """One evaluation run (sequential cases). `poll_s` / `wall_s` are the watcher's (tests shorten them)."""

    def __init__(self, environ, cases_dir, cases, max_total_usd, engine_dir=None, stage=None, run_id=None,
                 checkouts=None, records=None, out=None, poll_s=POLL_S, wall_s=CASE_WALL_S, hidden_run=None,
                 config_patch=None, repeat=1, override=None, variant=None, seed_knowledge=False, seed_from=None,
                 min_free_gb=None):
        self.environ = dict(environ)
        self.min_free_gb = MIN_FREE_GB if min_free_gb is None else float(min_free_gb)     # 1.5.0 M2-D4
        if repeat < 1:
            raise EvalRunError("--repeat must be 1 or more")
        self.repeat = repeat                 # 1.3.0 V8: every case `repeat` times, repeat by repeat (A1 then A2)
        self.repeats = [r for r in range(1, repeat + 1) for _ in cases]
        cases = [c for _ in range(repeat) for c in cases]
        self.patch, self.patch_sha256 = config_patch[:2] if config_patch else (None, None)    # 1.3.0 V7
        self.patch_file = config_patch[2] if config_patch and len(config_patch) > 2 else None   # 1.5.0 oe2
        repos = sorted({c["repo"] for c in cases})
        # 1.4.0 P11: replay.read_override_file of --override FILE; 1.5.0 M1-D2: {repository: it} (per_repo)
        self.overrides = _by_repo("--override", override, repos, lambda x: "sha256" in x)
        if variant is not None and variant not in VARIANTS:
            raise EvalRunError(f"--variant {variant}: not one of {', '.join(VARIANTS)}")
        self.variant = variant               # 1.4.1 lean ④: --variant NAME, or None
        # 1.5.0 sw3: (files, sha256, folder) of --seed-knowledge-from; 1.5.0 M1-D2: {repository: it} (per_repo)
        self.seeds = _by_repo("--seed-knowledge-from", seed_from, repos, lambda x: isinstance(x, tuple))
        self.seed_knowledge = bool(seed_knowledge or self.seeds)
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
        if self.overrides:
            key = hashlib.sha256(f"{key}:{self.override_sha()}".encode("utf-8")).hexdigest()
        if self.variant:
            key = hashlib.sha256(f"{key}:variant:{self.variant}".encode("utf-8")).hexdigest()
        if self.seed_knowledge:                                              # 1.5.0 sw3
            key = hashlib.sha256(f"{key}:seed:{self.seed_sha()}".encode("utf-8")).hexdigest()
        return key

    def override_sha(self):
        """1.5.0 M1-D2: the sha256 of the --override files (_one_sha: one repository's — the key of before), or None."""
        return _one_sha({r: o["sha256"] for r, o in self.overrides.items()})

    def seed_sha(self):
        """1.5.0 M1-D2: the sha256 of the --seed-knowledge-from folders (_one_sha), or None."""
        return _one_sha({r: s[1] for r, s in self.seeds.items()})

    def override_report(self):
        """run.json `overrides` {sha256, file} (1.4.0 P11); 1.5.0 M1-D2: of several repositories file null and
        `repos` {repository: {sha256, file}}."""
        one = len(self.overrides) == 1
        return dict({"sha256": self.override_sha(), "file": next(iter(self.overrides.values()))["path"] if one else None},
                    **({} if one else {"repos": {r: {"sha256": o["sha256"], "file": o["path"]}
                                                 for r, o in sorted(self.overrides.items())}}))

    def seed_mismatch(self, case, checkout):
        """1.5.0 M1-D2: seed_mismatch of the case's seed over its base in `checkout`, or None (no seed, no base)."""
        seed = self.seeds.get(case["repo"])
        if not seed or not checkout or not replaymod._reachable(checkout, case["base_sha"], self.environ):
            return None
        why = seed_mismatch(checkout, case["base_sha"], seed[0], self.environ)
        return f"--seed-knowledge-from {seed[2]} for {case['id']} ({case['repo']}): {why}" if why else None

    def seed_report(self, repo=None):
        """1.5.0 sw3: run.json / result `seed_knowledge` — {from: the folder, sha256} (from null: the base's own ⑥); a
        result with --seed-knowledge-from adds `commit` (the one commit over the base its facts were written in).
        1.5.0 M1-D2: a result's is its repository's (`repo`); run.json's of several repositories has from null, the
        sha256 of all (seed_sha) and `repos` {repository: {from, sha256}}."""
        if repo is not None or len(self.seeds) < 2:
            seed = self.seeds.get(repo) if repo is not None else next(iter(self.seeds.values()), None)
            return {"from": seed[2] if seed else None, "sha256": seed[1] if seed else None}
        return {"from": None, "sha256": self.seed_sha(),
                "repos": {r: {"from": s[2], "sha256": s[1]} for r, s in sorted(self.seeds.items())}}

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
                         "review": (case.get("review") or {}).get("status"), "expected_usd": expected_usd(case),
                         "expected_s": expected_s(case)})                                       # 1.5.0 oe7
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
        if (rep.get("overrides") or {}).get("sha256") != self.override_sha() \
                and not rep.get("rebuilt"):                                                                 # 1.4.0 P11
            raise EvalRunError(f"evaluation run {self.run_id}: not the same --override (give the same file)")
        if rep.get("variant") != self.variant and not rep.get("rebuilt"):                                 # 1.4.1 lean ④
            raise EvalRunError(f"evaluation run {self.run_id}: not the same --variant (give the same name)")
        if ((rep.get("seed_knowledge") or {}).get("sha256"), bool(rep.get("seed_knowledge"))) != \
                (self.seed_sha(), self.seed_knowledge) and not rep.get("rebuilt"):                     # 1.5.0 sw3
            raise EvalRunError(f"evaluation run {self.run_id}: not the same --seed-knowledge / --seed-knowledge-from")
        taken, lost = [], 0.0
        for i, r in enumerate(rep["rows"]):
            if r.get("status") == INTERRUPTED:                                  # 1.5.0 oe6
                rep["rows"][i] = self._mark_continue(r, self.cases[r["n"] - 1], r.get("cost_usd") or 0.0)
                continue
            if r.get("status") not in (NOT_STARTED_PENDING, RUNNING):
                continue
            case = self.cases[r["n"] - 1]
            got = replaymod._read_json(os.path.join(self._case_dir(r["n"], case), "row.json"))
            if isinstance(got, dict) and got.get("status") and got.get("case") == r.get("case"):
                rep["rows"][i] = got
                lost += got.get("cost_usd") or 0.0
                taken.append(r["n"])
                if got.get("status") == INTERRUPTED:                             # 1.5.0 oe6
                    rep["rows"][i] = self._mark_continue(got, case, got.get("cost_usd") or 0.0)
            elif r.get("status") == RUNNING or os.path.isdir(self._case_dir(r["n"], case)):
                pid = r.get("engine_pid")                # (a rebuilt run's started case has no pid: not checked)
                if engine_alive(pid):
                    raise EvalRunError(f"evaluation run {self.run_id}: case {r['n']}'s engine (process group {pid}) "
                                       f"still runs — wait for it or stop it (kill -TERM -{pid}), then --resume")
                home = os.path.join(self._case_dir(r["n"], case), "gld")
                c, partial = cut_cost(home, case["repo"], case["issue"]["number"])          # 1.5.0 oe5
                if c:
                    lost += c
                    rep["rows"][i] = dict(r, killed_cost_usd=c, cost_usd_partial=partial)
                rep["rows"][i] = self._mark_continue(rep["rows"][i], case, c or 0.0)      # 1.5.0 oe6
        if taken or lost:
            rep["spent_usd"] = round(float(rep.get("spent_usd") or 0.0) + lost, 6)
        if taken:
            rep.setdefault("recovered", []).append({"at": _now(), "cases": taken, "from": "cases/<n>-<id>/row.json"})
        for i, r in enumerate(rep["rows"]):                                    # 1.5.0 M2: the machine's failures
            rep["rows"][i] = self._mark_env(r, self.cases[r["n"] - 1], rep.get("cases_dir") or self.cases_dir)
        todo = {r["n"] for r in rep["rows"] if resumable(r)}
        return rep, [(n, c) for n, c in enumerate(self.cases, 1) if n in todo]

    def tmp_of(self, n):
        return os.path.join(self.tmp, str(n))

    def continuable(self, n, case):
        """1.5.0 oe6: None when case n's attempt can go on where it was cut — its case folder (engine home with the
        Issue's state, the fake GitHub) and its temp folder (the clone and the bare origin) are there — else why not."""
        cdir, name = self._case_dir(n, case), case["repo"].split("/")[1]
        need = (("the engine's state", pathsmod.EnginePaths(os.path.join(cdir, "gld"), case["repo"],
                                                             case["issue"]["number"]).state),
                ("the fake GitHub", os.path.join(cdir, "bin", "gh")),
                ("the clone", os.path.join(self.tmp_of(n), name, ".git")),
                ("the bare origin", os.path.join(self.tmp_of(n), name + ".git")))
        gone = [what for what, path in need if not os.path.exists(path)]
        return f"no {', '.join(gone)} left — run again from the start" if gone else None

    def recollectable(self, n, case):
        """1.5.0 M2-D3: None when case n's result can be collected again — its engine's state and its clone are there
        (a collect failure keeps the temp folder) — else why not."""
        cdir, name = self._case_dir(n, case), case["repo"].split("/")[1]
        need = (("the engine's state", pathsmod.EnginePaths(os.path.join(cdir, "gld"), case["repo"],
                                                             case["issue"]["number"]).state),
                ("the clone", os.path.join(self.tmp_of(n), name, ".git")))
        gone = [what for what, path in need if not os.path.exists(path)]
        return f"no {', '.join(gone)} left to collect from — run again from the start" if gone else None

    def _mark_env(self, row, case, cases_dir):
        """1.5.0 M2: an ended row that failed for the machine (env_of_row — also a row an earlier runner wrote) gets
        `env` and is resumable; a collect failure (or a `ran` row with no outcome) whose folders are there is planned
        to be collected again — `continue` {counted, recollect} — else it runs from the start (`restart_reason`)."""
        if row.get("status") not in (INFRA, RAN) or row.get("continue"):
            return row
        st = _state(os.path.join(self._case_dir(row["n"], case), "gld"), case["repo"], case["issue"]["number"]) \
            if row.get("status") == RAN and row.get("outcome") not in (None, digestmod.OUTCOME_DONE) else None
        kind = env_of_row(row, cases_dir, st)
        if kind is None:
            return row
        row = dict({k: v for k, v in row.items() if k != "restart_reason"},
                   env=row["env"] if isinstance(row.get("env"), dict) else {"kind": kind, "from": "the earlier row"})
        if row.get("recollect") or kind == ENV_COLLECT:
            why = self.recollectable(row["n"], case)
            if why is None:
                row["continue"] = {"counted": round(row.get("cost_usd") or 0.0, 6), "recollect": True}
            else:
                row["restart_reason"] = why
        return row

    def _mark_continue(self, row, case, counted):
        """1.5.0 oe6 (OE-5): a cut row's plan for --resume — `continue` {counted: its cost already in the spend} when
        continuable, else `restart_reason` (it runs from the start, its folder set aside, as before)."""
        row = {k: v for k, v in row.items() if k not in ("continue", "restart_reason")}
        why = self.continuable(row["n"], case)
        if why is None:
            row["continue"] = {"counted": round(counted, 6)}
        else:
            row["restart_reason"] = why
        return row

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
        evalsetmod.mark_engine(self.cases_dir, pid)   # 1.5.6 E9: the lock stays while this engine lives (an orphan)

    def run(self, resume=False):
        """Every case in order → the run report (also run.json). 1.2.0 RR1: run.json is written at the start (every
        row pending), before each case (`running`, then its engine's process group) and after; the run holds
        replay's run.lock while it runs; a dead run's temp folder (its clones) is removed first. 1.5.0 M2-D1: the run
        holds the cases folder's run lease (evalset.lease_cases) from before it writes anything to its end — a second
        run of the same folder is refused (CasesBusy). 1.5.0 M2-D4: refused when the disk has less than --min-free-gb.
        1.5.6 G1 N6: and holds the machine's heavy-job lock (heavy_job) to its end — refused while run_all, an
        end-to-end test module or another evaluation run holds it."""
        if self.cap is None:
            raise EvalRunError("a run needs --max-total-usd")
        lock = lease = job = None
        try:
            lease = evalsetmod.lease_cases(self.cases_dir, f"evaluation run {self.run_id}")
            job = heavy_job(self.user_home, self.environ, f"evalset run {self.run_id}")
            short = disk_short((self.run_dir, self.tmp), self.min_free_gb)
            if short:
                raise EvalRunError(f"evaluation run {self.run_id}: {short} — a case's engine caches take several GB "
                                   "(free some, or give a lower --min-free-gb)")
            if resume:
                if os.path.isdir(self.run_dir):
                    lock = _lock(self.run_dir, self.run_id)
                report, todo = self.remaining()
                rows = {r["n"]: r for r in report["rows"]}
                cont = sorted(r["n"] for r in report["rows"] if r.get("continue") and r["n"] in {n for n, _ in todo})
                report.setdefault("resumes", []).append(dict({"at": _now(), "cases": [n for n, _ in todo],
                                                              "max_total_usd": self.cap},
                                                             **({"continued": cont} if cont else {}),
                                                             **({"restarted": {str(r["n"]): r["restart_reason"]
                                                                               for r in report["rows"]
                                                                               if r.get("restart_reason")}}
                                                                if any(r.get("restart_reason") for r in report["rows"])
                                                                else {})))
                for n, case in todo:
                    if n not in cont:                                  # 1.5.0 oe6: a continued case keeps its folder
                        _set_aside(self._case_dir(n, case))
            elif os.path.lexists(self.run_dir) and set(os.listdir(self.run_dir)) - set(DETACH_FILES):
                raise EvalRunError(f"evaluation run {self.run_id} exists already")
            else:                                  # (1.5.0 oe7: --detach made the folder for its log)
                todo = list(enumerate(self.cases, 1))
                os.makedirs(self.run_dir, exist_ok=True)
                lock = _lock(self.run_dir, self.run_id)
                rows = {n: dict({"n": n, "case": c["id"], "status": NOT_STARTED_PENDING},
                                **({"repeat": self.repeats[n - 1]} if self.repeat > 1 else {})) for n, c in todo}
                report = {"format": 1, "run_id": self.run_id, "engine": self.engine, "engine_version": self.version,
                          "engine_stage": self.stage, "cases_dir": self.cases_dir,
                          "cases": [c["id"] for c in self.cases], "max_total_usd": self.cap, "created_at": _now(),
                          "rows": []}
                if self.patch_sha256:                                  # 1.3.0 V7 (1.5.0 oe2: its file, shown)
                    report["config_patch"] = dict({"sha256": self.patch_sha256},
                                                  **({"file": self.patch_file} if self.patch_file else {}))
                if self.overrides:                                     # 1.4.0 P11
                    report["overrides"] = self.override_report()
                if self.variant:                                       # 1.4.1 lean ④
                    report["variant"] = self.variant
                if self.seed_knowledge:                                # 1.5.0 sw3
                    report["seed_knowledge"] = self.seed_report()
                if self.repeat > 1 or self.commit:                     # 1.3.0 V8
                    report.update(self.v8_report())
            os.makedirs(os.path.join(self.run_dir, RESULTS), exist_ok=True)
            report["max_total_usd"] = self.cap
            report.pop("stopped", None)
            report.pop("ended_at", None)
            write_runner_pid(self.run_dir)                     # 1.5.0 oe7: evalset wait / stop find this runner
            self._report, self._rows, self._running = report, rows, None
            self._spent = float(report.get("spent_usd") or 0.0)
            self._save()
            self._clean_tmp(keep={n for n, r in rows.items() if r.get("continue")})     # 1.2.0 RR1 · 1.5.0 oe6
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
                self._clean_tmp(keep={n for n, r in rows.items()
                                      if r.get("status") == INTERRUPTED or r.get("recollect")})   # oe6 · M2-D3
                evalsetmod.unlock_stale(self.cases_dir)        # 1.5.0 M2-D1: never left at mode 0 by this run
            return report
        finally:
            if lock is not None:
                os.close(lock)
            if job is not None:
                os.close(job)
            if lease is not None:
                os.close(lease)

    def _clean_tmp(self, keep=()):
        """The run's temp folder (clones, worktrees) removed — 1.5.0 oe6: but the folders of the cases in `keep` (an
        interrupted case to continue, a continued one to go on), so --resume finds its clone."""
        names = {str(n) for n in keep}
        if not names:
            _rmtree(self.tmp)
            return
        for x in os.listdir(self.tmp) if os.path.isdir(self.tmp) else ():
            if x not in names:
                _rmtree(os.path.join(self.tmp, x))

    def _cases(self, todo):
        report, rows = self._report, self._rows
        capped = False
        for n, case in todo:
            spent = self._spent
            prev = rows.get(n) if (rows.get(n) or {}).get("continue") else None     # 1.5.0 oe6 · M2-D3
            short = None if report.get("stopped") or (prev and prev["continue"].get("recollect")) else \
                disk_short((self.run_dir, self.tmp), self.min_free_gb)                  # 1.5.0 M2-D4
            if short:
                report["stopped"] = {"reason": ENV_DISK_FULL, "case": n, "detail": short}
                self.say(f"[{n}] {case['id']}: not started — {short}")
            if report.get("stopped"):                  # quota · 1.5.0 M2: the machine (the rest would fail alike)
                why = report["stopped"]["reason"]
                rows[n] = self._not_started(n, case, NOT_STARTED_QUOTA if why == QUOTA else f"{NOT_STARTED}: {why}")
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
            recollect = bool(prev and prev["continue"].get("recollect"))
            self.say(f"[{n}] {case['id']}: " + ("collecting its result again" if recollect else
                                               f"running ({case['repo']} #{case['issue']['number']}, "
                                               f"expected ${expected_usd(case):.2f})"))
            counted = prev["continue"]["counted"] if prev else 0.0
            rows[n] = dict({"n": n, "case": case["id"], "status": RUNNING, "started_at": _now(), "pid": os.getpid()},
                           **({"continue": prev["continue"]} if prev else {}))
            self._running = n
            self._save()
            try:
                row = self.one(n, case, spent - counted, cont=prev is not None and not recollect, recollect=recollect)
            except replaymod.Interrupted:
                got = replaymod._read_json(os.path.join(self._case_dir(n, case), "row.json"))
                if isinstance(got, dict) and got.get("case") == case["id"]:
                    rows[n] = got
                    self._spent = spent + max(0.0, (got.get("cost_usd") or 0.0) - counted)
                raise
            except Exception as e:                   # 1.5.0 M2-D3: one case's exception never ends the run
                kind = env_failure(e, self.cases_dir) or ENV_RUNNER
                row = dict({"n": n, "case": case["id"], "status": INFRA, "reason": f"{type(e).__name__}: {e}"[:800],
                            "outcome": None, "cost_usd": cut_cost(os.path.join(self._case_dir(n, case), "gld"),
                                                                  case["repo"], case["issue"]["number"])[0],
                            "ended_at": _now(), "env": {"kind": kind}},
                           **({"repeat": self.repeats[n - 1]} if self.repeat > 1 else {}))
            self._running = None
            rows[n] = row
            self._spent = spent + max(0.0, (row.get("cost_usd") or 0.0) - counted)
            self.say(f"[{n}] {case['id']}: {row['status']}" + (f" {row['outcome']}" if row.get("outcome") else "")
                     + (f" ${row['cost_usd']:.2f}" if row.get("cost_usd") is not None else "")
                     + (f" — {row['reason']}" if row.get("reason") else ""))
            if row["status"] == QUOTA:
                report["stopped"] = {"reason": QUOTA, "case": n, "reset_at": row.get("quota_reset_at")}
            kind = (row.get("env") or {}).get("kind")
            if kind in ENV_STOPS:                                                 # 1.5.0 M2
                report["stopped"] = {"reason": kind, "case": n, "detail": row.get("reason")}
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
        if status == RAN and got.get("done_gate_reruns") is not None:      # 1.5.0 oe1
            res["done_gate_reruns"] = got["done_gate_reruns"]
        if status == RAN and got.get("hidden") is not None:                # 1.3.0 V5: only a case with hidden
            res["hidden"] = got["hidden"]
        for k in ("merge_ready", "fit"):                                   # 1.3.0 V6
            if status == RAN and got.get(k) is not None:
                res[k] = got[k]
        if self.patch_sha256:                                              # 1.3.0 V7
            res["config_patch"] = {"sha256": self.patch_sha256, "commit": (got or {}).get("patch_commit")}
        ov = self.overrides.get(case["repo"])                              # 1.5.0 M1-D2: its repository's
        if ov:                                                             # 1.4.0 P11
            res["overrides"] = {"sha256": ov["sha256"], "commit": (got or {}).get("patch_commit"),
                                "blob": git_blob_sha(ov["files"][overridesmod.MANIFEST_PATH])}
        if self.variant:                                                   # 1.4.1 lean ④
            res["variant"] = {"name": self.variant, "commit": (got or {}).get("patch_commit")}
        if self.seed_knowledge:                                            # 1.5.0 sw3
            res["seed_knowledge"] = dict(self.seed_report(case["repo"]),
                                         **({"commit": (got or {}).get("patch_commit")}
                                            if case["repo"] in self.seeds else {}))
        return evalsetmod.check_result(res, f"result of {case['id']}")

    def one(self, n, case, spent_before, cont=False, recollect=False):
        """One case. 1.5.0 oe6: `cont` — the attempt a cut left goes on in its own folders (the engine's state, the
        clone, the fake GitHub): no new clone, the engine started on it again (`dev` continues an Issue with state, as
        a sprint's member runner continues a crashed one), the human answers from where they were, the segments'
        minutes added up; the row and the result say `resumed`. 1.5.0 M2-D3: `recollect` — an attempt whose engine
        ended but whose result was not collected (an exception collecting it; its temp folder kept): no engine call,
        the result collected again from its folders (row `recollected`). Any exception is the case's (infra-failed,
        `env` when the machine's — env_failure), never the run's; a collect failure keeps the temp folder and sets
        `recollect`. 1.5.0 M2-D4: an engine stopped on a full disk is infra-failed (env disk-full), not its stop; the
        case's engine caches are removed when it ends (remove_caches — not while it can go on)."""
        cdir = self._case_dir(n, case)
        tmp = self.tmp_of(n)
        again = cont or recollect
        prev = (replaymod._read_json(os.path.join(cdir, "row.json")) or {}) if again else {}
        prev = prev if isinstance(prev, dict) else {}
        if not again:
            os.makedirs(cdir)
            os.makedirs(tmp)
        row = {"n": n, "case": case["id"], "dir": os.path.relpath(cdir, self.run_dir), "started_at": _now()}
        start = time.monotonic()
        repo, num = case["repo"], case["issue"]["number"]
        case_home = os.path.join(cdir, "gld")
        clone = None
        got, status, reason, human, quota_at = None, INFRA, None, {"given": 0, "skipped": [], "left": None}, None
        env_kind = None
        before_s = 0.0
        if again:
            human, src = human_of(prev, cdir, recollect)                       # 1.5.6 E8(a)
            if src == HUMAN_FILE:
                row["human_answers_from"] = HUMAN_FILE
            res0 = replaymod._read_json(self._result_path(case, n)) or {}
            before_s = float((res0 if res0.get("status") != NOT_STARTED else {}).get("duration_s") or 0.0)
            if recollect:                                                              # 1.5.0 M2-D3
                row["recollected"] = int(prev.get("recollected") or 0) + 1
                if prev.get("resumed"):
                    row["resumed"] = prev["resumed"]
            else:
                row["resumed"] = int(prev.get("resumed") or 0) + 1
        try:
            checkout = checkout_of(case, self.checkouts, self.records)
            if checkout is None:                       # (_cases does not start such a case: DC4)
                raise EvalRunError(no_checkout_reason(case))
            if again:                                                                  # 1.5.0 oe6 · M2-D3
                name = repo.split("/")[1]
                clone = os.path.realpath(os.path.join(tmp, name))
                run_base = (prev.get("config_patch") or {}).get("commit") or case["base_sha"]
                if run_base != case["base_sha"]:
                    row["config_patch"] = {"sha256": self.patch_sha256, "commit": run_base}
                    case = dict(case, base_sha=run_base)
                row["notes"] = list(prev.get("notes") or ())
                for k in ("prepare",):
                    if k in prev:
                        row[k] = prev[k]
                gh_state = os.path.join(cdir, "github")
                self.say(f"[{n}] {case['id']}: " + (f"collecting the ended attempt's result again ({row['recollected']})"
                                                    if recollect else "continuing the cut attempt in its own folders "
                                                    f"(resume {row['resumed']})"))
            else:
                why = self.seed_mismatch(case, checkout)                       # 1.5.0 M1-D2
                if why:
                    raise EvalRunError(why)
                clone, origin, branch, run_base = prepare_repository(checkout, case["base_sha"], repo.split("/")[1],
                                                                     tmp, self.environ, patch=self.patch,
                                                                     override=self.overrides.get(repo),
                                                                     variant=self.variant,
                                                                     seed_files=(self.seeds.get(repo) or ({},))[0])
                gone = seed_left_out(origin, case["base_sha"], self.seeds[repo][0], self.environ) \
                    if repo in self.seeds else []                                        # 1.5.6 E8(d)
                if run_base != case["base_sha"]:               # 1.3.0 V7: the config commit is the run's base
                    row["config_patch"] = {"sha256": self.patch_sha256, "commit": run_base}
                    case = dict(case, base_sha=run_base)
                notes = self._prepare(n, case, checkout, clone, row)
                with open(os.path.join(self.cases_dir, case["issue"]["snapshot_file"]), encoding="utf-8") as f:
                    snapshot = f.read()
                gh_state = os.path.join(cdir, "github")
                evalgh.install(os.path.join(cdir, "bin"), gh_state, evalgh.new_state(repo, branch, origin, snapshot))
                os.makedirs(os.path.join(cdir, "gh-config"))
                row["notes"] = notes + seed_engine_home(case_home, self.user_home) + (
                    [f"knowledge seed: the base's {', '.join(g.rsplit('/', 1)[-1] for g in gone)} taken out (not in "
                     f"{self.seeds[repo][2]})"] if gone else [])
            env = engine_environ(self.environ, os.path.join(cdir, "bin"), case_home, os.path.join(cdir, "gh-config"),
                                 self.user_home)
            if self.seed_knowledge and not again:                                  # 1.5.0 sw3
                row["knowledge_seed"] = seed_knowledge(self.engine, self.stage, case_home, repo, clone,
                                                       case["base_sha"], env)
                self.say(f"[{n}] {case['id']}: knowledge seeded from the clone at {case['base_sha'][:12]}")
            if recollect:                                       # 1.5.0 M2-D3: the engine had ended (ran)
                status = RAN
            else:
                mode = evalsetmod.lock_cases(self.cases_dir)    # 1.3.0 V10: no session of the engine reads the cases
                try:
                    status, reason, quota_at = self._play(case, clone, env, case_home, cdir, spent_before, start,
                                                          human, used=human["given"] + len(human["skipped"]))
                finally:
                    evalsetmod.unlock_cases(self.cases_dir, mode)
                if status == INFRA and DISK_FULL.search(reason or ""):                # 1.5.0 M2-D4
                    env_kind = ENV_DISK_FULL
            if status == RAN:
                try:
                    got = collect(case, case_home, clone, self.environ)
                except Exception as e:                      # 1.5.0 M2-D3: collected again on --resume
                    got = None
                    status, reason = INFRA, f"collecting the result: {type(e).__name__}: {e}"[:800]
                    env_kind = env_failure(e, self.cases_dir) or ENV_COLLECT
                    row["recollect"] = True
                    self.say(f"[{n}] {case['id']}: {reason} — the folders are kept; --resume collects it again")
                else:
                    got["patch_commit"] = (row.get("config_patch") or {}).get("commit")
                    if got["outcome"] is None:
                        status, reason = INFRA, "the engine ended with no outcome in its records"
                    else:                                                      # 1.3.0 V5 · V6: after the engine
                        self._after_run(n, case, checkout, clone, got, cdir, tmp)
                        if got.get("after_run_error"):                         # 1.5.0 M2-D2: said, kept
                            row["after_run_error"] = got["after_run_error"]
            try:
                row["github"] = _gh_summary(gh_state)
            except Exception as e:                          # 1.5.0 M2-D2: what the fake GitHub kept, if anything
                row["github"] = {"error": f"{type(e).__name__}: {e}"[:300]}
        except replaymod.Interrupted as e:                 # 1.2.0 RR1: the engine was stopped (_engine's finally)
            status, reason, got = INTERRUPTED, f"interrupted (signal {e.signum})", None
            raise
        except Exception as e:                             # 1.5.0 M2: the case's, never the run's
            status, reason, got = INFRA, f"{type(e).__name__}: {e}"[:800], None
            env_kind = env_failure(e, self.cases_dir)
        finally:
            duration = time.monotonic() - start + before_s
            partial = None
            if got:
                cost = got["cost_usd"]
                if again:                           # 1.5.0 oe6: a cut segment's sessions the totals may not hold
                    c2, p2 = cut_cost(case_home, repo, num)
                    if p2 is not None and p2 > (cost or 0.0):
                        cost, partial = c2, p2
            else:                                   # 1.5.0 oe5: a cut case — the sessions' costs, not only totals
                cost, partial = cut_cost(case_home, repo, num)
            res = self._result(case, INFRA if status == INTERRUPTED else status, got if status == RAN else None,
                               human=human["given"], duration=duration, cost=cost, n=n)
            if partial is not None:
                res["cost_usd_partial"] = row["cost_usd_partial"] = partial
            if row.get("resumed"):                                         # 1.5.0 oe6
                res["resumed"] = row["resumed"]
                if got:
                    res["cost_usd"] = cost
            _write_json(self._result_path(case, n), res)
            if self.repeat > 1:
                row["repeat"] = self.repeats[n - 1]
            if env_kind:                                                   # 1.5.0 M2
                row["env"] = {"kind": env_kind}
            keep = status == INTERRUPTED or bool(row.get("recollect"))     # 1.5.0 oe6 · M2-D3: kept to go on
            row.update({"status": status, "reason": reason, "outcome": res["outcome"], "cost_usd": res["cost_usd"],
                        "human_answers": human, "quota_reset_at": quota_at, "ended_at": _now(),
                        "tmp_removed": not keep and _rmtree(tmp)})
            if not keep:                                                   # 1.5.0 M2-D4: the engine caches
                row["caches_removed"] = remove_caches(cdir)
            _write_json(os.path.join(cdir, "row.json"), row)
        return row

    def _after_run(self, n, case, checkout, clone, got, cdir, tmp):
        """1.3.0 V5 · V6, after the engine ended — one detached worktree of the clone at the branch head with the
        prepare files: (1) the merge-ready checks the run had no run step for, run once when the base's settings name
        them (`setup` first) → merge_ready `after-run`; (2) a case with `hidden`: _hidden in the same tree; then
        `fit` (fit_of). A failure here never makes the case an infra failure. 1.5.0 M2-D2: nor ends the run — any
        exception (a run render refused: RunnerError; a tree the stop left half made) is said and the check left out;
        the hidden tests `not-run` with it."""
        tctx, run = None, None
        mr = got.get("merge_ready") if isinstance(got.get("merge_ready"), dict) else None
        need = [c for c in score_rules()["merge_ready_checks"] if c not in ((mr or {}).get("checks") or {})] \
            if mr is not None else []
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
                    mr.setdefault("checks", {})
                    mr["checks"].update({c: {"exit_code": e, "from": "after-run"} for c, e in after.items()})
                    mr["checks"] = {c: mr["checks"][c] for c in score_rules()["merge_ready_checks"] if c in mr["checks"]}
                    mr["checks_ok"] = all(c["exit_code"] == 0 for c in mr["checks"].values())
            if case.get("hidden"):
                got["hidden"] = self._hidden(n, case, got, tctx, run)
        except Exception as e:                    # 1.5.0 M2-D2: was (HiddenError, GitError, …) — a RunnerError ended the run
            self.say(f"[{n}] {case['id']}: after the run: {type(e).__name__}: {e}"[:500])
            got.setdefault("after_run_error", f"{type(e).__name__}: {e}"[:500])
            if case.get("hidden") and "hidden" not in got:
                got["hidden"] = self._hidden(n, case, got, None, None, why=f"{type(e).__name__}: {e}")
        finally:
            if tctx is not None:
                try:
                    gitops.remove_worktree(tctx, tctx.work_tree)
                except Exception:                        # 1.5.0 M2-D2: the temp folder goes with the case anyway
                    pass
        try:
            got["fit"] = fit_of(case, clone, got, self.environ)
        except Exception as e:                           # 1.5.0 M2-D2
            self.say(f"[{n}] {case['id']}: fit not measured: {type(e).__name__}: {e}"[:300])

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
        setup = cfg.command(runnermod.SETUP_COMMAND)["cmd"] if runnermod.SETUP_COMMAND in named else None
        if isinstance(setup, str) and setup.strip():
            r = run(tctx, cfg, setup, "after-setup")
            if not _ok(r):
                self.say(f"[{n}] {case['id']}: setup red after the run — the checks are not run")
                return {}
        for c in names:
            cmd = cfg.command(c)["cmd"]
            if not isinstance(cmd, str) or not cmd.strip():      # 1.5.0 M2-D2: a plugin command has no shell line
                self.say(f"[{n}] {case['id']}: after the run: {c} has no shell command — not run")
                continue
            r = run(tctx, cfg, cmd, f"after-{c}")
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
        except Exception as e:                      # 1.5.0 M2-D2: was (HiddenError, GitError, …) — not RunnerError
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

    def _play(self, case, clone, env, case_home, cdir, spent_before, start, human, used=0):
        """Run the engine on the case until it ends → (status, reason, quota reset). 1.5.0 oe6: `used` — the human
        answers a cut attempt had already taken (continued)."""
        repo, num = case["repo"], case["issue"]["number"]
        answers = list(case.get("human_answers") or ())
        leader_resumes = 0
        tail = ["--repo", repo, "--issue", str(num), "--foreground"]
        argv = engine_argv(self.engine, self.stage, "dev", *tail, "--mode", codes.RunMode.UNATTENDED.value,
                           "--checkout", clone)
        log_path = pathsmod.EnginePaths(case_home, repo, num).log
        out_path = os.path.join(cdir, "engine.out")
        while True:
            seg = _size(out_path)
            rc, why = self._engine(argv, clone, env, out_path, log_path, case_home, repo, num, spent_before, start)
            if why is not None:
                return (QUOTA, "the account's usage limit (the engine waited)", why[1]) if why[0] == QUOTA \
                    else (INFRA, why[1], None)
            state = _state(case_home, repo, num) or {}
            if rc == EXIT_OK:
                return RAN, None, None
            q = quota_stop(state)
            if q is not None:
                return QUOTA, "the account's usage limit (infra-stop)", q if q is not True else None
            stop = state.get("stop") if isinstance(state.get("stop"), dict) else {}
            full = DISK_FULL.search(_read_from(out_path, seg)) if not disk_full_stop(state) else True
            if full:                       # 1.5.0 M2-D4: the machine's disk, not a stop of the engine under evaluation
                note = str(stop.get("note") or "") if disk_full_stop(state) else \
                    f"engine exit {rc}: {_tail(out_path)}"
                return INFRA, f"the disk is full (No space left on device) — {note}"[:800], None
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
                _write_json(os.path.join(cdir, HUMAN_FILE), human)                  # 1.5.6 E8(a)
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
    """A row --resume runs (again): quota, running (a dead runner's), interrupted, not started — 1.5.0 M2: and a case
    that failed for the machine (`env`: the cases folder held, a full disk, the runner broken, the result not
    collected)."""
    st = str(row.get("status") or "")
    return st in (QUOTA, RUNNING, INTERRUPTED) or st.startswith(NOT_STARTED) \
        or (st in (INFRA, RAN) and isinstance(row.get("env"), dict))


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
    # 1.5.0 M2-D1: --write writes the case files — not while an evaluation run uses the folder (nor two at once)
    lease = evalsetmod.lease_cases(cases_dir, "evalset hidden verify --write") if args.write else None
    try:
        return _verify_rows(args, environ, out, run_factory, cases_dir, allc, ids, home, records, overrides, version)
    finally:
        if lease is not None:
            os.close(lease)


def _verify_rows(args, environ, out, run_factory, cases_dir, allc, ids, home, records, overrides, version):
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
            except Exception as e:          # 1.5.0 M2-D2: a refused run render (RunnerError) too — one case's, not all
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


# --- 1.5.0 oe7: a detached runner, evalset wait / stop -----------------------------------------------------------------

RUNNER_PID, RUNNER_LOG, RUNNER_RC = "runner.pid", "runner.log", "runner.rc"
HUMAN_FILE = "human.json"
"""1.5.6 E8(a): <case folder>/human.json — the human answers a case has taken ({given, skipped, left}), written before
each answer is handed to the engine: a runner killed (SIGKILL) before row.json leaves where its answers were."""
DETACH_FILES = (RUNNER_PID, RUNNER_LOG, RUNNER_RC)
EXIT_LIVE = 3
"""1.5.0 oe7: `evalset run --detach` when a runner of the run id lives, `evalset wait` past --timeout-min,
`evalset stop` with no live runner."""
EXIT_DEAD = 4
"""1.5.0 oe7: `evalset wait` — the runner is gone and the run has not ended (→ --resume --detach)."""
WAIT_POLL_S = 60
UNTIL_CASE, UNTIL_DONE = "case", "done"


def _pid_file(run_dir):
    return os.path.join(run_dir, RUNNER_PID)


def read_runner_pid(run_dir):
    got = replaymod._read_json(_pid_file(run_dir))
    return got if isinstance(got, dict) else {}


def write_runner_pid(run_dir, **extra):
    """runner.pid — {pid, started (lifecycle.process_start: a reused pid is not this runner), at} of this process,
    merged with what is there (the detaching command's `supervisor`); `extra` instead of this process's when given."""
    info = read_runner_pid(run_dir)
    if extra:
        info.update(extra)
    else:
        info.update(pid=os.getpid(), started=lifecycle.process_start(os.getpid()), at=_now())
    _write_json(_pid_file(run_dir), info)
    return info


def runner_alive(run_dir):
    """(alive, pid): the run's runner lives — its runner.pid pid with the same start time — or, before it wrote one,
    the supervisor that starts it (spawn_detached's, alive until the runner ends and its rc is written)."""
    info = read_runner_pid(run_dir)
    pid = info.get("pid")
    if isinstance(pid, int) and lifecycle.is_alive(pid, info.get("started")):
        return True, pid
    sup = info.get("supervisor")
    if isinstance(sup, int) and not os.path.exists(os.path.join(run_dir, RUNNER_RC)) \
            and lifecycle.is_alive(sup, info.get("supervisor_started")):
        return True, sup
    return False, pid if isinstance(pid, int) else None


def human_of(prev, cdir, recollect=False):
    """1.5.6 E8(a): (the human answers a cut attempt had taken {given, skipped, left}, where they were read) — its
    row.json's (`prev`), else, when the runner was killed before writing one, the case folder's HUMAN_FILE, else
    none taken (from the first answer, as before). `left` only for a result collected again."""
    ph, src = prev.get("human_answers") if isinstance(prev, dict) else None, "row.json"
    if not isinstance(ph, dict):
        ph, src = replaymod._read_json(os.path.join(cdir, HUMAN_FILE)), HUMAN_FILE
        if not isinstance(ph, dict):
            ph, src = {}, None
    return {"given": int(ph.get("given") or 0), "skipped": list(ph.get("skipped") or ()),
            "left": ph.get("left") if recollect else None}, src


def kept_cut(user_home, skip=None):
    """1.5.6 E8(b) (v150-e-impl §6 (b)): [(run id, [case n], folder)] — the temp folders cut cases keep for --resume
    (an interrupted case's clone and bare origin, one to collect again, a killed runner's) under <engine home>/tmp/
    evalset/<run>/<n>, of the runs whose runner is gone (`skip`: a run id left out — the one resuming now). Nothing
    removes them but that run's --resume (which continues them) — a cut case never resumed keeps its clone; this
    names them. Read only."""
    root = os.path.join(user_home, *TMP_DIR)
    out = []
    for rid in sorted(os.listdir(root)) if os.path.isdir(root) else ():
        d = os.path.join(root, rid)
        run_dir = os.path.join(user_home, *RUNS_DIR, rid)
        if rid == skip or not _RUN_ID.match(rid) or not os.path.isdir(d) or not os.path.isdir(run_dir):
            continue
        ns = sorted(int(x) for x in os.listdir(d) if x.isdigit() and os.path.isdir(os.path.join(d, x)))
        if ns and not runner_alive(run_dir)[0]:
            out.append((rid, ns, d))
    return out


def run_argv(args, run_id):
    """The `evalset run` arguments of `args` again (absolute paths), with the run id and without --detach — what the
    detached runner is started with."""
    ab = lambda v: os.path.abspath(os.path.expanduser(v))
    out = ["evalset", "run", "--run-id", run_id, "--yes", "--max-total-usd", f"{args.max_total_usd:g}"]
    for flag, v in (("--cases", args.cases), ("--records", args.records), ("--engine", args.engine),
                    ("--config-patch", args.config_patch)):
        if v:
            out += [flag, ab(v)]
    for flag, vs in (("--override", args.override), ("--seed-knowledge-from", getattr(args, "seed_knowledge_from", None))):
        for v in _repo_values(vs):                                             # 1.5.0 M1-D2: [O/N=]PATH, each
            repo, path = _split_repo_value(v)
            out += [flag, (f"{repo}=" if repo else "") + ab(path)]
    for c in args.case or ():
        out += ["--case", c]
    for c in args.checkout or ():
        repo, _, path = c.partition("=")
        out += ["--checkout", f"{repo}={ab(path)}"]
    if args.variant:
        out += ["--variant", args.variant]
    if args.repeat != 1:
        out += ["--repeat", str(args.repeat)]
    if args.case_wall_min is not None:
        out += ["--case-wall-min", f"{args.case_wall_min:g}"]
    if getattr(args, "min_free_gb", None) is not None:                         # 1.5.0 M2-D4
        out += ["--min-free-gb", f"{args.min_free_gb:g}"]
    for flag, on in (("--resume", args.resume), ("--seed-knowledge", getattr(args, "seed_knowledge", False))):
        if on:
            out.append(flag)
    if args.engine_stage is not None:
        out += ["--engine-stage", str(args.engine_stage)]
    if args.poll:
        out += ["--poll", f"{args.poll:g}"]
    return out


def detach(args, runner, environ, out, spawn=None):
    """1.5.0 oe7 (OE-4): `evalset run … --detach` — the runner started by the engine in a session of its own
    (lifecycle.spawn_detached: the supervisor sprint run / flow run use; log runs/<id>/runner.log, exit code runner.rc),
    this command back at once with the run id, pid and log. EXIT_LIVE when a runner of the run id lives. The runner
    writes runner.pid itself (evalset wait / stop read it); it holds the heavy-run lock per case as before (1.5.6 G1 N6:
    and the machine's heavy-job lock for the run — a holder refused here first, heavy_job_busy)."""
    alive, pid = runner_alive(runner.run_dir)
    if alive:
        out.write(f"evaluation run {runner.run_id}: a runner lives (pid {pid}) — engine.py evalset wait --run-id "
                  f"{runner.run_id}, or engine.py evalset stop --run-id {runner.run_id}\n")
        return EXIT_LIVE
    if not args.resume and os.path.isdir(runner.run_dir) and set(os.listdir(runner.run_dir)) - set(DETACH_FILES):
        raise EvalRunError(f"evaluation run {runner.run_id} exists already — --resume --detach continues it")
    busy = evalsetmod.cases_busy(runner.cases_dir)          # 1.5.0 M2-D1: said here, not in the runner's log only
    if busy:
        raise evalsetmod.CasesBusy(busy)
    job = heavy_job_busy(runner.user_home, runner.environ)  # 1.5.6 G1 N6: the same
    if job:
        raise EvalRunError(job)
    short = disk_short((runner.run_dir, runner.tmp), runner.min_free_gb)       # 1.5.0 M2-D4
    if short:
        raise EvalRunError(f"evaluation run {runner.run_id}: {short} — free some, or give a lower --min-free-gb")
    os.makedirs(runner.run_dir, exist_ok=True)
    for f in (RUNNER_PID, RUNNER_RC):
        if os.path.lexists(os.path.join(runner.run_dir, f)):
            os.unlink(os.path.join(runner.run_dir, f))
    log, rc = os.path.join(runner.run_dir, RUNNER_LOG), os.path.join(runner.run_dir, RUNNER_RC)
    argv = [sys.executable, "-I", "-B", os.path.join(THIS_ENGINE, "engine.py"), *run_argv(args, runner.run_id)]
    sup = (spawn or lifecycle.spawn_detached)(argv, log, rc, env=dict(environ), cwd=os.getcwd())
    write_runner_pid(runner.run_dir, supervisor=sup, supervisor_started=lifecycle.process_start(sup),
                     detached_at=_now())
    rid = runner.run_id
    out.write(f"evalset run {rid}: detached (supervisor pid {sup})\nlog: {log}\n"
              f"wait: engine.py evalset wait --run-id {rid} --until case --timeout-min 110\n"
              f"stop: engine.py evalset stop --run-id {rid}\n")
    return EXIT_OK


def _run_dir_of(run_id, environ):
    if not _RUN_ID.match(run_id or ""):
        raise EvalRunError(f"bad run id {run_id!r}")
    d = os.path.join(pathsmod.engine_home(environ), *RUNS_DIR, run_id)
    if not os.path.isdir(d):
        raise EvalRunError(f"no evaluation run {run_id} under {os.path.dirname(d)}")
    return d


def _ended_rows(rep):
    return {r.get("n"): (r.get("status"), r.get("ended_at")) for r in (rep or {}).get("rows") or ()
            if isinstance(r, dict) and r.get("status") not in (NOT_STARTED_PENDING, RUNNING)}


def _row_line(r):
    return (f"[{r.get('n')}] {r.get('case')}: {r.get('status')}" + (f" {r['outcome']}" if r.get("outcome") else "")
            + (f" ${r['cost_usd']:.2f}" if isinstance(r.get("cost_usd"), (int, float)) else ""))


def wait_cli(args, environ, out, sleep=time.sleep, clock=time.monotonic):
    """1.5.0 oe7: `evalset wait --run-id X [--timeout-min 100] [--until case|done]` — run.json and the runner read every
    --poll-s (60) seconds, no session, no token. Exit 0: `case` a case ended since the wait began (one line each), or
    the run ended; `done` the run ended (its rows' count and spend). EXIT_LIVE past --timeout-min, EXIT_DEAD when the
    runner is gone and the run has not ended (→ --resume --detach)."""
    run_dir = _run_dir_of(args.run_id, environ)
    if args.timeout_min <= 0:
        raise EvalRunError("--timeout-min must be more than 0")
    rf = os.path.join(run_dir, RUN_FILE)
    start = _ended_rows(replaymod._read_json(rf))
    deadline = clock() + args.timeout_min * 60
    while True:
        rep = replaymod._read_json(rf)
        rep = rep if isinstance(rep, dict) else {}
        alive, pid = runner_alive(run_dir)
        now = _ended_rows(rep)
        if args.until == UNTIL_CASE:
            new = [r for r in rep.get("rows") or () if r.get("n") in now and start.get(r.get("n")) != now[r.get("n")]]
            if new:
                out.write("".join(_row_line(r) + "\n" for r in new))
                return EXIT_OK
        if rep.get("ended_at") and not alive:
            left = [r for r in rep.get("rows") or () if resumable(r)]
            out.write(f"evaluation run {args.run_id} ended: {len(rep.get('rows') or ()) - len(left)} case(s) ended, "
                      f"{len(left)} left, spent ${float(rep.get('spent_usd') or 0):.2f}"
                      + (f" — stopped: {rep['stopped'].get('reason')}" if rep.get("stopped") else "") + "\n")
            return EXIT_OK
        if not alive:
            out.write(f"evaluation run {args.run_id}: no runner lives and the run has not ended — continue it: "
                      f"engine.py evalset run --run-id {args.run_id} --resume --detach (with its arguments)\n")
            return EXIT_DEAD
        if clock() >= deadline:
            running = [r for r in rep.get("rows") or () if r.get("status") == RUNNING]
            out.write(f"evaluation run {args.run_id}: still running after {args.timeout_min:g} min (runner pid {pid})"
                      + (f", case {running[0].get('n')} {running[0].get('case')}" if running else "") + "\n")
            return EXIT_LIVE
        sleep(args.poll_s)


def stop_cli(args, environ, out, kill=os.kill):
    """1.5.0 oe7: `evalset stop --run-id X` — SIGTERM to the one pid of runner.pid when that process (its start time
    too) lives: the runner stops cleanly (the running case interrupted, oe5's cost, oe6's continue). No process group,
    no name match. EXIT_LIVE (3) when no runner lives."""
    run_dir = _run_dir_of(args.run_id, environ)
    info = read_runner_pid(run_dir)
    pid = info.get("pid")
    if not (isinstance(pid, int) and lifecycle.is_alive(pid, info.get("started"))):
        out.write(f"evaluation run {args.run_id}: no live runner (runner.pid {pid if pid else 'none'})\n")
        return EXIT_LIVE
    kill(pid, signal.SIGTERM)
    out.write(f"evaluation run {args.run_id}: SIGTERM sent to the runner (pid {pid}) — the running case stops and "
              "can go on with --resume\n")
    return EXIT_OK


# --- the command -------------------------------------------------------------------------------------------------------

def _usd(x):
    return "—" if x is None else f"${x:.2f}"


DURATION_FACTOR = 1.2
"""1.5.0 oe7: a case's expected minutes in the dry run — the original's baseline.duration_s × this."""
DETACH_HINT_MIN = 120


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
    patch = load_config_patch(os.path.abspath(os.path.expanduser(args.config_patch))) + (args.config_patch,) \
        if args.config_patch else None
    repos = sorted({allc[i]["repo"] for i in ids})
    if patch:
        check_patch_repos(patch[0], repos, args.config_patch)                  # 1.5.6 E12

    def read_override(full):
        try:
            return replaymod.read_override_file(full)                          # 1.4.0 P11
        except replaymod.ReplayError as e:
            raise EvalRunError(str(e)) from None
    # 1.5.0 M1-D2: a repository's contracts file / facts folder for that repository's cases only (per_repo)
    overrides = per_repo("--override", args.override, repos, read_override, environ)
    if args.case_wall_min is not None and args.case_wall_min <= 0:
        raise EvalRunError("--case-wall-min must be more than 0")
    seeds = per_repo("--seed-knowledge-from", args.seed_knowledge_from, repos,                      # 1.5.0 sw3
                     lambda full: load_seed_facts(full) + (full,), environ)
    runner = Runner(environ, cases_dir, [allc[i] for i in ids], args.max_total_usd, engine_dir=args.engine,
                    stage=args.engine_stage, run_id=args.run_id, checkouts=_checkouts(args.checkout), records=records,
                    out=out, poll_s=args.poll if args.poll else POLL_S, config_patch=patch, repeat=args.repeat,
                    override=overrides, variant=args.variant,
                    wall_s=args.case_wall_min * 60 if args.case_wall_min is not None else CASE_WALL_S,   # 1.5.0 oe6
                    seed_knowledge=args.seed_knowledge, seed_from=seeds,                               # 1.5.0 sw3
                    min_free_gb=args.min_free_gb)                                                     # 1.5.0 M2-D4
    if args.min_free_gb is not None and args.min_free_gb < 0:
        raise EvalRunError("--min-free-gb must be 0 or more")
    bad = [w for w in dict.fromkeys(runner.seed_mismatch(c, checkout_of(c, runner.checkouts, records))
                                    for c in [allc[i] for i in ids]) if w]                        # 1.5.0 M1-D2
    if bad:
        raise EvalRunError("; ".join(bad))
    todo = runner.remaining()[1] if args.resume else list(enumerate(runner.cases, 1))
    usd = round(sum(expected_usd(c) for _, c in todo), 4)
    out.write(f"evalset run {runner.run_id}: {len(todo)} case(s)" + (f" of {len(ids)} (resume)" if args.resume else "")
              + f", engine {runner.version} ({runner.engine}), expected {_usd(usd)}, cap {_usd(runner.cap)}\n")
    for rid, ns, folder in kept_cut(runner.user_home, skip=runner.run_id if args.resume else None):    # 1.5.6 E8(b)
        out.write(f"kept for --resume: run {rid} case(s) {', '.join(map(str, ns))} — {folder} (the clones a cut "
                  f"left); `evalset run --run-id {rid} --resume` continues them; removing the folder gives them up "
                  "(a later --resume runs them from the start)\n")
    if patch:                                                                  # 1.3.0 V7
        out.write(f"config patch {args.config_patch} (sha256 {patch[1][:12]}): one settings commit over each base, "
                  "in the clone only\n")
    for repo, ov in sorted(overrides.items()):                                 # 1.4.0 P11
        out.write(f"contract overrides {ov['path']} (sha256 {ov['sha256'][:12]}, "
                  f"{len(ov['entries'])} applied): the files and features.repo-contracts on in one commit over "
                  f"each base of {repo}, in the clone only\n")
    if args.variant:                                                           # 1.4.1 lean ④
        out.write(f"variant {args.variant}: the developer / tech-lead personas of each base with 1.4.1 lean ①'s lines "
                  + ("put in" if args.variant == PERSONA_LEAN else "taken out") + " in one commit over it, in the clone "
                  "only\n")
    if runner.seed_knowledge:                                                  # 1.5.0 sw3
        out.write("knowledge seed: each case's engine home gets the ⑥ facts of its clone at the base (knowledge ingest)"
                  + "".join(f", the facts of {seed[2]} (sha256 {seed[1][:12]}) in place of the base's of {repo} in "
                            "the one commit over it" for repo, seed in sorted(seeds.items()))
                  + " — turn features.knowledge on with --config-patch in both arms\n")
    if args.repeat > 1 or runner.commit:                                       # 1.3.0 V8
        key = runner.v8_report()["control_key"]
        cached = evalcompare.cached_runs(key, environ, exclude=runner.run_id)
        out.write(f"repeat {args.repeat} · engine commit {runner.commit[:12] if runner.commit else 'none'} · "
                  f"control key {(key or 'none')[:12]}"
                  + (f" · a finished run with this key: {', '.join(f'{r} (×{k})' for r, k in cached)} — compare "
                     "against it instead of running the control again" if cached else "") + "\n")
    busy = evalsetmod.cases_busy(cases_dir)                                    # 1.5.0 M2-D1
    if busy:
        out.write(f"⚠ {busy}\n")
    short = disk_short((runner.run_dir, runner.tmp), runner.min_free_gb)       # 1.5.0 M2-D4
    if short:
        out.write(f"⚠ {short} — the run is refused until there is more\n")
    if not (args.yes and args.max_total_usd is not None):
        need = [x for x, ok in (("--yes", args.yes), ("--max-total-usd", args.max_total_usd is not None)) if not ok]
        out.write(f"dry run (no session, no clone, nothing written) — add {' and '.join(need)} to run"
                  + (" (--detach starts nothing in a dry run)" if args.detach else "") + "\n")
        out.write("| # | 사례 | 저장소 | base | 체크아웃 | base 있음 | 사람 답 | 검토 | 예상 | 예상 시간(분) |\n"
                  "|---|---|---|---|---|---|---|---|---|---|\n")
        keep = {n for n, _ in todo}
        half = runner.wall_s / 2
        minutes, risky = 0.0, []
        for r in runner.plan_rows():
            if r["n"] in keep:
                there = "—" if r["base_there"] is None else ("예" if r["base_there"] else "아니오")
                es = r["expected_s"]
                minutes += (es or 0) / 60
                if es is not None and es > half:
                    risky.append(r["case"])
                tcell = "—" if es is None else f"{es / 60:.0f}" + (" ⚠" if es > half else "")
                out.write(f"| {r['n']} | {r['case']} | {r['repo']} | {r['base_sha'][:12]} | {r['checkout'] or '없음'} "
                          f"| {there} | {r['human_answers']} | {r['review']} | {_usd(r['expected_usd'])} | {tcell} |\n")
        out.write(f"| | 합 | | | | | | | {_usd(usd)} | {minutes:.0f} |\n")
        if risky:                                                             # 1.5.0 oe7
            out.write(f"⚠ = 예상 시간이 사례 벽시계(--case-wall-min {runner.wall_s / 60:g})의 절반 넘음 — 끊길 위험: "
                      f"{', '.join(dict.fromkeys(risky))}\n")
        if minutes > DETACH_HINT_MIN:
            out.write(f"예상 {minutes:.0f}분 — 2시간 넘는 run: --detach 권장 (evalset wait 로 기다림)\n")
        return 0
    if args.detach:                                                            # 1.5.0 oe7
        return detach(args, runner, environ, out)
    rep = runner.run(resume=args.resume)
    left = [r for r in rep["rows"] if resumable(r)]
    again = ["engine.py", "evalset", "run", "--run-id", runner.run_id, "--resume", "--yes", "--max-total-usd",
             f"{runner.cap:g}"] + (["--cases", cases_dir] if args.cases else []) \
        + [x for i in (args.case or ()) for x in ("--case", i)] \
        + (["--config-patch", args.config_patch] if args.config_patch else []) \
        + [x for v in _repo_values(args.override) for x in ("--override", v)] \
        + (["--variant", args.variant] if args.variant else []) \
        + (["--repeat", str(args.repeat)] if args.repeat > 1 else []) \
        + (["--case-wall-min", f"{args.case_wall_min:g}"] if args.case_wall_min is not None else []) \
        + (["--min-free-gb", f"{args.min_free_gb:g}"] if args.min_free_gb is not None else []) \
        + (["--seed-knowledge"] if args.seed_knowledge else []) \
        + [x for v in _repo_values(args.seed_knowledge_from) for x in ("--seed-knowledge-from", v)]
    stop = rep.get("stopped")
    if stop and stop["reason"] == INTERRUPTED:                 # 1.2.0 RR1
        out.write(f"interrupted (signal {stop['signal']}) — {len(left)} case(s) not run, spent ${rep['spent_usd']:.2f}\n"
                  f"continue (only those run): {' '.join(again)}\n")
        return 128 + int(stop["signal"])
    if stop and stop["reason"] != QUOTA:                       # 1.5.0 M2: the machine — the rest not started
        out.write(f"stopped: {stop['reason']} at case {stop['case']} — {stop.get('detail') or ''}"[:900]
                  + f"\n{len(left)} case(s) to run again, spent ${rep['spent_usd']:.2f}\ncontinue when it is fixed "
                    f"(only those run): {' '.join(again)}\n")
        return EXIT_REFUSED
    if stop:
        out.write(f"stopped: the account's usage limit at case {stop['case']} (resets "
                  f"{replaymod._iso(stop['reset_at']) if stop.get('reset_at') else '?'}) — {len(left)} case(s) not "
                  f"run, spent ${rep['spent_usd']:.2f}\ncontinue after the reset (only those run): {' '.join(again)}\n")
        return EXIT_REFUSED
    nock = [r for r in left if r.get("status") == NOT_STARTED_CHECKOUT]       # 1.2.0 DC4
    envl = [r for r in left if isinstance(r.get("env"), dict)]                 # 1.5.0 M2: e.g. a failed collect
    capl = [r for r in left if r.get("status") != NOT_STARTED_CHECKOUT and r not in envl]
    out.write(f"done: {runner.run_dir} — spent ${rep['spent_usd']:.2f}; results in {RESULTS}/"
              + (f"; {len(capl)} case(s) not started (cap) — continue with a higher cap: {' '.join(again)}"
                 if capl else "")
              + (f"; {len(envl)} case(s) failed for the machine ("
                 + ", ".join(sorted({r['env']['kind'] for r in envl})) + f") — run again: {' '.join(again)}"
                 if envl else "")
              + (f"; {len(nock)} case(s) not started (no checkout) — continue with --checkout O/N=PATH: "
                 f"{' '.join(again)}" if nock else "") + "\n")
    return 0


def add_parsers(ep, parser_class=None):
    """engine.py evalset run | hidden verify | compare | wait | stop (ep = the evalset subparsers, evalset.add_parsers)."""
    import argparse
    evalcompare.add_parsers(ep)                                          # 1.3.0 V8
    w = ep.add_parser("wait", allow_abbrev=False,
                      help="1.5.0 oe7: wait for an evaluation run (run.json and its runner, read every minute; no "
                           "session) — exit 0 a case / the run ended, 3 timed out, 4 the runner is gone unfinished")
    w.add_argument("--run-id", required=True)
    w.add_argument("--timeout-min", type=float, default=100, help="give up after this many minutes (default 100)")
    w.add_argument("--until", choices=(UNTIL_CASE, UNTIL_DONE), default=UNTIL_DONE,
                   help="case: a case ended (or the run); done: the run ended (default)")
    w.add_argument("--poll-s", type=float, default=WAIT_POLL_S, help=argparse.SUPPRESS)
    st = ep.add_parser("stop", allow_abbrev=False,
                       help="1.5.0 oe7: SIGTERM to the run's runner (the one pid in runs/<id>/runner.pid) — it stops "
                            "cleanly; exit 3 when no runner lives")
    st.add_argument("--run-id", required=True)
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
                   help="continue the run --run-id: only its quota / not-started cases (the same cases); 1.5.0 oe6: a "
                        "cut case (interrupted, or its runner killed) goes on in its own folders when they are there")
    x.add_argument("--config-patch", metavar="FILE",
                   help="1.3.0 V7: a JSON object merged into each base's .claude/guild/config.json as one commit in the "
                        "clone (a switch to try: {\"features\": {\"x\": true}}); the results carry its sha256. "
                        "1.5.6: cases of several repositories — only features, allowed_models, allowed_efforts, "
                        "run_timeout_min, irreversible_levels, followups_dry_run (one repository's own keys refused)")
    x.add_argument("--override", action="append", metavar="[O/N=]FILE",
                   help="1.4.0 P11: a repository contract overrides file (its texts beside it, checked as the engine "
                        "checks it) — written with features.repo-contracts on as one commit over each base in the "
                        "clone (with --config-patch: the same commit); the results carry its sha256 and blob. 1.5.0 "
                        "M1-D2: for the cases of its repository only — O/N, else its checkout's origin, else the "
                        "cases' one repository; cases of several repositories need one each")
    x.add_argument("--variant", choices=VARIANTS, default=None,
                   help="1.4.1 lean ④: persona-lean puts 1.4.1 lean ①'s lines into each base's developer / tech-lead "
                        "persona, persona-lean-off takes them out — one commit over the base in the clone (with "
                        "--config-patch / --override: the same commit); the results carry the name and commit")
    x.add_argument("--repeat", type=int, default=1, metavar="K",
                   help="1.3.0 V8: every case K times, repeat by repeat (a control or a variant: 2 — the noise of "
                        "`evalset compare`)")
    x.add_argument("--detach", action="store_true",
                   help="1.5.0 oe7: start the runner in a session of its own (the engine's detached supervisor) and "
                        "return at once — log runs/<id>/runner.log; then `evalset wait` / `evalset stop`")
    x.add_argument("--seed-knowledge", action="store_true",
                   help="1.5.0 sw3: put each base's ⑥ facts into the case's engine home (knowledge ingest of the clone "
                        "at the base) before the engine runs — the knowledge switches need a store")
    x.add_argument("--seed-knowledge-from", action="append", metavar="[O/N=]DIR",
                   help="1.5.0 sw3: with --seed-knowledge, the *.md of DIR (a repository's facts folder today, with "
                        "its Applies lines) in place of the base's facts in the one commit over each base (1.5.6: a "
                        "base facts file the folder has not is taken out). 1.5.0 "
                        "M1-D2: of its repository's cases only (as --override); refused when no file of DIR is a "
                        "facts file of a base that has some (another repository's facts)")
    x.add_argument("--case-wall-min", type=float, default=None, metavar="N",
                   help="1.5.0 oe6: one case's wall-clock limit in minutes (default 480); a case past it is stopped")
    x.add_argument("--min-free-gb", type=float, default=None, metavar="GB",
                   help="1.5.0 M2-D4: the free disk space the run needs, checked before it and before each case "
                        "(default 10; 0: no check) — short: refused / the rest not started (resumable)")
    x.add_argument("--engine-stage", type=int, default=None, help=argparse.SUPPRESS)
    x.add_argument("--poll", type=float, default=None, help=argparse.SUPPRESS)
    return x
