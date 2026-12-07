"""1.2.0 M10b: the evaluation set runner — `engine.py evalset run` plays each case's Issue end to end with an engine
tree, offline from GitHub, and writes one evalset-result per case (design/guild/24-redesign/v120/plan-1-2.md §3.1
M10, §9-5).

    engine.py evalset run [--cases DIR] [--case ID …] [--checkout O/N=PATH …] [--records DIR] [--engine DIR]
                          [--max-total-usd USD] [--yes] [--run-id ID [--resume]]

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

Layer: apps (L4): evalset (cases, results), evalgh (the fake GitHub), replay (git and record readers), measure
(the Issue's facts); digest (the outcome names). cli registers and dispatches it; no engine module imports it.
"""

import datetime
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

from . import codes, digest as digestmod, evalgh, evalset as evalsetmod, fsafe, measure as measuremod, \
    paths as pathsmod, replay as replaymod, repoconfig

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


def prepare_repository(checkout, base_sha, name, tmp, environ):
    """(1) → (main checkout, bare origin, default branch). Read only over `checkout` (rev-parse, for-each-ref,
    cat-file; its objects borrowed through alternates)."""
    if not replaymod._reachable(checkout, base_sha, environ):
        raise EvalRunError(f"base {base_sha} is not a commit of {checkout}")
    branch = default_branch(checkout, environ)
    common = os.path.realpath(os.path.join(checkout, _out(_git(checkout, "rev-parse", "--git-common-dir",
                                                                 environ=environ))))
    origin = os.path.join(tmp, name + ".git")     # a local origin names the repository by its folder (driver)
    _git(tmp, "init", "-q", "--bare", origin, environ=environ)
    with open(os.path.join(origin, "objects", "info", "alternates"), "w", encoding="utf-8") as f:
        f.write(os.path.join(common, "objects") + "\n")
    _git(origin, "update-ref", f"refs/heads/{branch}", base_sha, environ=environ)
    _git(origin, "symbolic-ref", "HEAD", f"refs/heads/{branch}", environ=environ)
    tags = _out(_git(checkout, "for-each-ref", "--merged", base_sha, "--format=%(refname) %(objectname)",
                     "refs/tags/", environ=environ))
    for line in tags.splitlines():
        ref, _, sha = line.partition(" ")
        _git(origin, "update-ref", ref, sha, environ=environ)
    main = os.path.join(tmp, name)
    env = dict(environ, GIT_LFS_SKIP_SMUDGE="1")
    _git(tmp, "clone", "-q", "--shared", "--no-tags", origin, main, environ=env)
    return os.path.realpath(main), os.path.realpath(origin), branch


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
    return {"outcome": outcome if outcome in OUTCOMES else None,
            "stop_step": stop.get("step") if outcome != digestmod.OUTCOME_DONE else None,
            "changed_paths": changed, "runs": runs, "done_gate": evalsetmod.last_done_gate(sessions),
            "writer_outputs": writers,
            "cost_usd": ((f or {}).get("cost") or {}).get("total") if f else None,
            "turns": sum(t for _, t in f["turns"]) if f and f["turns"] else None}


def _spent(case_home, repo, issue):
    st = _state(case_home, repo, issue) or {}
    c = (st.get("totals") or {}).get("cost_usd")
    return float(c) if isinstance(c, (int, float)) else 0.0


# --- one run -----------------------------------------------------------------------------------------------------------

class Runner:
    """One evaluation run (sequential cases). `poll_s` / `wall_s` are the watcher's (tests shorten them)."""

    def __init__(self, environ, cases_dir, cases, max_total_usd, engine_dir=None, stage=None, run_id=None,
                 checkouts=None, records=None, out=None, poll_s=POLL_S, wall_s=CASE_WALL_S):
        self.environ = dict(environ)
        self.user_home = pathsmod.engine_home(self.environ)
        self.cases_dir, self.cases = cases_dir, cases
        self.cap = float(max_total_usd) if max_total_usd is not None else None
        self.engine = engine_tree(engine_dir)
        self.stage = stage
        self.version = engine_version(self.engine)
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
                rows = {n: {"n": n, "case": c["id"], "status": NOT_STARTED_PENDING} for n, c in todo}
                report = {"format": 1, "run_id": self.run_id, "engine": self.engine, "engine_version": self.version,
                          "engine_stage": self.stage, "cases_dir": self.cases_dir,
                          "cases": [c["id"] for c in self.cases], "max_total_usd": self.cap, "created_at": _now(),
                          "rows": []}
            os.makedirs(os.path.join(self.run_dir, RESULTS), exist_ok=True)
            report["max_total_usd"] = self.cap
            report.pop("stopped", None)
            report.pop("ended_at", None)
            self._report, self._rows, self._running = report, rows, None
            self._spent = float(report.get("spent_usd") or 0.0)
            self._save()
            _rmtree(self.tmp)                                  # 1.2.0 RR1: a dead run's clones (this run's own)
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

    def _result_path(self, case):
        return os.path.join(self.run_dir, RESULTS, case["id"] + ".json")

    def _not_started(self, n, case, status):
        res = self._result(case, NOT_STARTED, None)
        _write_json(self._result_path(case), res)
        return {"n": n, "case": case["id"], "status": status, "cost_usd": None}

    def _result(self, case, status, got, human=0, duration=None, cost=None):
        got = got or {}
        res = {"format": 1, "case": case["id"], "engine_version": self.version, "run_id": self.run_id, "repeat": 1,
               "status": status, "outcome": got.get("outcome") if status == RAN else None,
               "stop_step": got.get("stop_step") if status == RAN else None,
               "changed_paths": got.get("changed_paths") or [] if status == RAN else [],
               "runs": got.get("runs") or [] if status == RAN else [],
               "done_gate": got.get("done_gate") if status == RAN else None,
               "writer_outputs": got.get("writer_outputs") or {} if status == RAN else {},
               "human_answers": human, "cost_usd": got.get("cost_usd", cost) if got else cost,
               "turns": got.get("turns") if got else None,
               "duration_s": round(duration, 3) if duration is not None else None}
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
            clone, origin, branch = prepare_repository(checkout, case["base_sha"], repo.split("/")[1], tmp,
                                                       self.environ)
            notes = self._prepare(n, case, checkout, clone, row)
            with open(os.path.join(self.cases_dir, case["issue"]["snapshot_file"]), encoding="utf-8") as f:
                snapshot = f.read()
            gh_state = os.path.join(cdir, "github")
            evalgh.install(os.path.join(cdir, "bin"), gh_state, evalgh.new_state(repo, branch, origin, snapshot))
            os.makedirs(os.path.join(cdir, "gh-config"))
            row["notes"] = notes + seed_engine_home(case_home, self.user_home)
            env = engine_environ(self.environ, os.path.join(cdir, "bin"), case_home, os.path.join(cdir, "gh-config"),
                                 self.user_home)
            status, reason, quota_at = self._play(case, clone, env, case_home, cdir, spent_before, start, human)
            if status == RAN:
                got = collect(case, case_home, clone, self.environ)
                if got["outcome"] is None:
                    status, reason = INFRA, "the engine ended with no outcome in its records"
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
                               human=human["given"], duration=duration, cost=cost)
            _write_json(self._result_path(case), res)
            row.update({"status": status, "reason": reason, "outcome": res["outcome"], "cost_usd": res["cost_usd"],
                        "human_answers": human, "quota_reset_at": quota_at, "ended_at": _now(),
                        "tmp_removed": _rmtree(tmp)})
            _write_json(os.path.join(cdir, "row.json"), row)
        return row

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
    runner = Runner(environ, cases_dir, [allc[i] for i in ids], args.max_total_usd, engine_dir=args.engine,
                    stage=args.engine_stage, run_id=args.run_id, checkouts=_checkouts(args.checkout), records=records,
                    out=out, poll_s=args.poll if args.poll else POLL_S)
    todo = runner.remaining()[1] if args.resume else list(enumerate(runner.cases, 1))
    usd = round(sum(expected_usd(c) for _, c in todo), 4)
    out.write(f"evalset run {runner.run_id}: {len(todo)} case(s)" + (f" of {len(ids)} (resume)" if args.resume else "")
              + f", engine {runner.version} ({runner.engine}), expected {_usd(usd)}, cap {_usd(runner.cap)}\n")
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
        + [x for i in (args.case or ()) for x in ("--case", i)]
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
    """engine.py evalset run (ep = the evalset subparsers, evalset.add_parsers)."""
    import argparse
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
    x.add_argument("--engine-stage", type=int, default=None, help=argparse.SUPPRESS)
    x.add_argument("--poll", type=float, default=None, help=argparse.SUPPRESS)
    return x
