"""The main loop that wires every unit together (design §1 큰 틀, §9.2 stage 1) — P3.

One Issue, one path:
  start   lock → self check (srt) → read issue (refuse stable labels) → record base SHA,
          URL, git paths → Issue worktree + worktree prepare copies → repo settings,
          templates, role files, CLAUDE.md from base blobs → procedure (start + feature) →
          commit procedure.yaml → canary per key
  loop    new-collaborator-comment check → absolute limits / budget → next step →
          attempt folder + brief + in/ files → role session | run | check | op →
          facts → judge → rules re-check → statemachine.apply → state + log
  end     §4.4-3 re-verification → push checks → push → PR (body from facts) → completion
          comment; or a stop: record, summary comment, exit.
Any uncaught exception: traceback to engine.log and log.jsonl, step states untouched,
stop ENGINE_ERROR (I14) — 1.5.7 E P8 (features.transient-infra-stop): an outside transient one (codes.TransientKind:
GitHub after its retries, srt not started, the git remote) stops INFRA_STOP / op-failed instead.

Stage 2 (scope §2, V6): a needs_leader stop is answered in the same engine process — the
loop's leader turn checks D9 (escalate only → needs_human, no call), the leader-call cap
(D14 → absolute-limit), the absolute budget / attempts and the judge canary record, builds
the LeaderRequest, calls `Units.leader.call` (quota ≤ 4 h → wait and call again), records
`state.leader_calls`, and applies the answer through lifecycle.apply_answer(…, who=leader)
— the same function as a human answer. A failure (D12) or a mechanical stop of the leader
session hands the stop to a human; infra keeps needs_leader (exit 11, resume calls again —
D24). plan-gate / done-gate check steps are such stops (statemachine.open_check).
Stage 2 positions (D19, D26, V8): the mandatory rules and §4.4-3 run right before the
done-gate (a rule gate is inserted before it) and again before the PR push; a §4.4-3 reset
of a step before a done done-gate sends the done-gate back to pending; an approve whose
`manual` ACs the checklist does not reference is refused by the engine (D6, fail-closed).

The step machinery of P3-A/P3-B (session, facts, results, runner, prbody) and the outside
checks (srt self check, canary record, gh) are reached through `Units` — the real modules
by default; tests swap in fakes. The driver itself owns only the order of things, the
in/ files, the brief, the render input, the between-step stops and the PR op.

P3-Z integration (human decisions 1–7, engine README "Integration (P3-Z)"):
  - one attempt follows the P3-A call order; the boundary facts are filled ONCE, by
    results.add_boundary_facts (control files, ownership against the owners' recorded
    outputs, judge writes on the per-attempt change set);
  - a run's verdict is runner.StepRun.outcome (base-red first), passed to results.judge_run
    behind the security boundary; run_step gets the run render paths;
  - toolchain_prepare once per engine start before the first run (copy outside srt, commands
    inside); the I8 base tree gets the worktree_prepare copies;
  - the absolute attempt cap is procedure steps × the `attempts-per-step` cap (data/policy/limits.json).

P3-C choices (fail-closed; the report lists them as interpretations):
  - Start-time problems (self check, stable label, closed Issue, wrong checkout, invalid
    settings / template / procedure, a role without a role file or a session budget, a
    leftover worktree) REFUSE (exit 4) before any state.json exists — fixing the cause and
    running `dev` again starts clean. Only the log.jsonl `stop`/`error` line remains.
  - base = the repository's GitHub default branch (`gh api repos/<repo>`), base SHA = the
    main checkout's local `refs/heads/<default>`; the PR goes to that branch; the Issue
    branch is `gld/<N>`; the worktree is `<checkout parent>/.gld-<repo>-<N>`.
  - The repository template is `.claude/guild/procedures/feature.yaml` (JSON text) or
    `feature.json` at the base SHA; without one, the plugin default `data/templates/feature.json`.
  - worktree_prepare copies regular files only (links skipped), never a control file or a
    repository secret path, never over an existing file.
  - Between-step stops (new collaborator comment, budget, absolute caps, unfillable rule,
    GitHub failure) record `state.stop` with the step about to start and leave every step
    status as it is.
  - Mandatory rules (U11) are re-evaluated on the cumulative changed files after every
    finished step (idempotent) and right before the PR, then §4.4-3 re-verification.
  - `in:leader-decision.md` is always written (a "no decision" text before any answer);
    `in:failure-summary.md` lists the last failure that sent the step back (or "none"), with
    the tail of a failed run's log or the failed role's own findings (data, never branched on).

Stage 3 (stage-3 scope §2, session B2 — everything below runs only at stage ≥ 3; the functions of
the other sessions come through `Units`: catalog, ladder, procedure, rules, github, gitops,
acparse, repoconfig, facts, results, runner, session, prbody, leader):
  - start: every template is assembled (E2); an unusable one is a fact for the plan-gate, not a
    refusal. The plan answer writes one revision: template + adjust (E12); `models` → overrides.
  - end of a role step, before the state is saved (_role_step_done): irreversible codes (E22) →
    requests (E15: one revision for all of them) → blocking discoveries (E18).
  - end of every step: irreversible path rules, then the mandatory rules.
  - _pending_stop, at the top of the loop: irreversible-change (human), step-add-limit,
    step-removal-request — they wait in state.json, so nothing is lost by a crash or another stop.
  - a return counts (ladder.count_return) when a step becomes pending as the TARGET: its on_fail,
    a rerun answer. Its `sources` decide what failure-summary.md carries (review-q0 D8).
  - create-followups after create-pr (E20); the completion comment moves there.
  - `resume --pr-review` (E31) and `--dismiss` (E32): start_pr_review, dismiss.

Stage 4 (stage-4 scope; everything at stage ≥ 4 only, H23): the call sites of branch B's functions are
here from V1 on, so B never edits this file — testchange (resume --allow-test-change), the heavy-run lock
and the allowed files of a run, prbody `stage4`, the stage of the Issue references, the mutation proof
before the done-gate. StartOptions is the sprint's start input (H6; VA3).
"""

import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback

from . import (acparse, artifacts, basepr, budget, canary, canaryrun, catalog as catalogmod, codequery, codes,
               comments as commentsmod, complexity as complexitymod, contracts, defaults,
               digest as digestmod, epic as epicmod, epicgraph, epicinteg as epicintegmod, facts as factsmod,
               features as featuresmod, fsafe, ghfacts,
               github, gitops, globs, history, humanevidence, incidents as incidentsmod, instructions,
               ladder as laddermod,
               leader as leadermod, lifecycle, maintenance as maintenancemod,
               mutation as mutationmod, outbound, paths as pathsmod, prbody as prbodymod, procedure as procmod,
               render, repoconfig, results as resultsmod, reviewreuse, roles, rules, runner as runnermod,
               session as sessionmod, statemachine, store, testchange as testchangemod)
from .policy import allowance, disclosure, judgment, ownership
from .policy import reviewdiff
from .policy import limits as policylimits
from .policy import limits as limitsmod
from .policy import stages as stagesmod
from .policy import methods as methodsmod                # 1.4.0 P8: a repository's methods
from . import worknotes                                  # 1.2.0 R5
from . import knowingest, knowledge as knowledgemod, knowsearch     # 1.3.0 K1: the knowledge store
from . import health as healthmod, healthscan                       # 1.4.0 H1: code health (features.health-facts)
from . import worktrees as worktreesmod                             # 1.5.9 W: dead runs' temporary trees
from .policy import knowledge as policyknowledge
from . import overrides as overridesmod                  # 1.4.0 P4: repository contract overrides
from . import localseat                                  # 1.5.11 R2: the local model's seat (local-test-cases)

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_LOCKED = 3
EXIT_REFUSED = 4
EXIT_NEEDS_HUMAN = 10
EXIT_NEEDS_LEADER = 11

BRANCH_PREFIX = "gld/"
TEMPLATE_NAME = "feature"
SRT_ENV = "GLD_SRT_BIN"
SRT_REL = os.path.join("node_modules", ".bin", "srt")

ROLE = codes.StepKind.ROLE.value
RUN = codes.StepKind.RUN.value
CHECK = codes.StepKind.CHECK.value
OP = codes.StepKind.OP.value
SR = codes.StopReason
OP_FAILED = codes.InfraReason.OP_FAILED.value
FACT_COLLECTION = codes.InfraReason.FACT_COLLECTION.value
DONE = codes.StepStatus.DONE.value
PENDING = codes.StepStatus.PENDING.value
LEADER_KIND = codes.AttemptKind.LEADER.value
MUTATION_STEP = "mutation-proof"
"""Stage 4 (VB9): the name of the engine action before the done-gate (temp folders only; not a step)."""
CHECK_SITUATIONS = (SR.PLAN_GATE.value, SR.DONE_GATE.value)


class Refused(Exception):
    """The engine will not start (exit 4). `.reason` is a StopReason value or None."""

    def __init__(self, message, reason=None):
        self.reason = reason
        super().__init__(message)


class StartOptions:
    """The start input a sprint gives a member (stage-4 scope H6): base_sha (the fetched base commit),
    base_branch (the PR base), draft (U1), sprint (the tracking Issue); 1.1.0 E4: epic (the parent Issue whose epic
    supervisor starts this child) — a start input names its sprint, its epic or both. Only in unattended mode (TS9);
    recorded in state.json at the start — afterwards only the state is read."""

    def __init__(self, base_sha, base_branch, draft=False, sprint=None, epic=None):
        self.base_sha, self.base_branch, self.draft, self.sprint = base_sha, base_branch, bool(draft), sprint
        self.epic = epic

    def problem(self, mode, stage):
        """Why these options cannot start an Issue, or None."""
        if stage < codes.STAGE4:
            return "start options exist from stage 4"
        if mode != codes.RunMode.UNATTENDED.value:
            return "start options go with --mode unattended only"
        if not isinstance(self.base_sha, str) or not gitops._is_sha(self.base_sha):
            return f"--base-sha is not a commit sha: {self.base_sha!r}"
        b = self.base_branch
        if not isinstance(b, str) or not b or b.startswith("-") or any(c.isspace() for c in b):
            return f"--base-branch is not a branch name: {b!r}"
        for v in (self.sprint, self.epic):
            if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 1):
                return f"a start input names its sprint (the tracking Issue) or its epic by number, not {v!r}"
        if self.sprint is None and self.epic is None:
            return "a start input names its sprint (the tracking Issue) or its epic (the parent Issue, 1.1.0)"
        return None


# --- seams ----------------------------------------------------------------------------

def default_srt_bin(paths, environ):
    """GLD_SRT_BIN → <engine home>/srt/node_modules/.bin/srt → `srt` on PATH (absolute), else None."""
    cand = environ.get(SRT_ENV)
    if cand:
        return cand if os.path.isabs(cand) else None
    local = os.path.join(paths.srt_home, SRT_REL)
    if os.path.isfile(local):
        return local
    found = shutil.which("srt", path=environ.get("PATH", ""))
    return os.path.realpath(found) if found else None


def default_self_check(env):
    """srt empty command (§7.6, F4). (ok, message)."""
    srt = env.units.srt_bin(env.paths, env.environ)
    pattern = lifecycle.engine_command_pattern(env.plugin_root)
    if srt is None:
        return False, "srt is not installed (GLD_SRT_BIN, ~/.gld/srt or PATH)"
    root = store._root(env.paths)
    d = os.path.join(env.paths.tmp_root, "self-check")
    fsafe.make_dirs(d, root=root)
    settings = os.path.join(d, f"srt-{os.getpid()}.json")
    fsafe.write_json(settings, canary.self_check_settings(), root=root)
    tmp = pathsmod.srt_tmpdir(f"sc{os.getpid()}")
    os.makedirs(tmp, mode=0o700, exist_ok=True)
    try:
        ok, err = canary.self_check(srt, settings, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return ok, ("" if ok else canary.self_check_message(err, pattern))


def default_canary_ok(env, role_class, cli_version, code_mode=False):
    """(ok, key): a passing canary record `<engine home>/canary/<key>.json` must exist (I9).

    The record is written by `engine.py canary` (P4, paid); without it no role session starts.
    The work-role key includes the repository's sandbox exceptions (P5 F2, canaryrun.role_key).

    Stage 3 (K8-1): a missing record makes the engine run the paid canary itself
    (canaryrun.ensure_role_canary — for any CLI version: no list of known versions since FC
    decision D). Its cost is a `canary` log line, never Issue cost. Why not ok: env.canary_note.
    1.2.0 R4b: `code_mode` — the code-mode judge template's record (canaryrun.ensure_role_canary(code_mode=True))."""
    store._root(env.paths)
    home = env.paths.engine_home
    if env.stage < 3:
        key = canaryrun.role_key(cli_version, role_class, env.config.raw, environ=env.environ,
                                 **({"code_mode": True} if code_mode else {}))
        return canaryrun.record_ok(home, key), key
    work = role_class == codes.RoleClass.WORK.value
    got = canaryrun.ensure_role_canary(
        role_class, env.environ, env.plugin_root, home, env.config.raw, cli_version, spent_before=env.canary_spent,
        user_tmp=_with_user_tmp(env, {}).get("user_tmp") if work else None, out=env.out,
        run_canary=env.units.role_canary, **({"code_mode": True} if code_mode else {}))
    if got.ran is not None:
        cost = got.ran.get("cost_usd")
        env.canary_spent += float(cost or 0.0)
        env.log(codes.LogEvent.CANARY.value, note=got.note[:1000] or None, data={
            "key": got.key, "role_class": role_class, **({"code_mode": True} if code_mode else {}),
            "cli_version": cli_version, "ok": got.ok, "cost_usd": cost,
            "sessions": len(got.ran.get("sessions") or ()),
            "evidence": os.path.basename(got.ran.get("evidence") or "") or None})
        env.say(f"role canary {role_class} (CLI {cli_version}): {'PASS' if got.ok else 'FAIL'}, "
                f"${float(cost or 0.0):.4f} (not Issue cost)")
    env.canary_note = None if got.ok else _canary_note(env, got)
    return got.ok, got.key


def _canary_note(env, got):
    """The stop note of a failed canary (it reaches the Issue's stop comment: no path of this machine's home)."""
    home = os.path.realpath(env.environ.get("HOME") or os.path.expanduser("~"))
    text = f"canary {got.key}: {got.note} (evidence: <engine home>/canary/)"
    return text.replace(os.path.realpath(env.paths.engine_home), "<engine home>").replace(home, "~")[:1000]


def default_srt_canary_ok(env, srt, paths):
    """(ok, key) of the srt canary for this repository's run template (P4): a passing record,
    or the free srt canary run now and recorded (canaryrun.ensure_srt_canary)."""
    store._root(env.paths)
    return canaryrun.ensure_srt_canary(srt, env.paths.engine_home, env.config.raw,
                                       user_tmp=paths.get("user_tmp"), base_env=env.environ)


class Units:
    """The step machinery the driver calls. Defaults are the real modules; override by keyword."""

    def __init__(self, **over):
        self.session = sessionmod
        self.facts = factsmod
        self.results = resultsmod
        self.runner = runnermod
        self.prbody = prbodymod
        self.leader = leadermod          # stage 2: leader.call(LeaderRequest) -> LeaderResult (session A)
        # stage 3 (stage3/interfaces.md §3): the functions of the sessions B1 / C / D / E
        self.catalog = catalogmod
        self.ladder = laddermod
        self.procedure = procmod
        self.rules = rules
        self.github = github
        self.gitops = gitops
        self.acparse = acparse
        self.repoconfig = repoconfig
        # stage 4 (stage4/interfaces.md): the functions of branch B the driver calls
        self.testchange = testchangemod
        self.mutation = mutationmod
        self.srt_bin = default_srt_bin
        self.self_check = default_self_check
        self.canary_ok = default_canary_ok
        self.role_canary = canaryrun.run_role_canary      # K8-1: the paid canary default_canary_ok may run
        self.srt_canary_ok = default_srt_canary_ok
        self.make_gh = lambda repo, environ, plugin_root: github.Gh(repo, env=environ, plugin_root=plugin_root)
        self.incidents = incidentsmod    # readiness R1: record_stop of an engine-caused / suspected stop
        self.epic = None                 # 1.1.0 E4: epic.EpicUnits of the epic supervisor (None = epic.default_units)
        self.sleep = time.sleep
        self.now = time.time
        for k, v in over.items():
            if not hasattr(self, k):
                raise TypeError(f"unknown unit {k!r}")
            setattr(self, k, v)


class IssueEnv:
    """Everything one engine run of one Issue holds."""

    def __init__(self, paths, repo, issue, mode, plugin_root, environ, units, stage, out):
        self.paths = paths
        self.repo = repo
        self.issue = issue
        self.mode = mode
        self.plugin_root = plugin_root
        self.environ = environ
        self.units = units
        self.stage = stage
        self.out = out
        self.ctx = None
        self.config = None
        self.proc = None
        self.state = None
        self.gh = None
        self.issue_data = None
        self.issue_md = None
        self.base_branch = None
        self.returned = {}
        self.toolchain_done = False
        self.plan_note = None
        self.roles = None
        self.start = None                # stage 4: StartOptions of a sprint member, or None
        self.base_pr = None              # 1.5.11 S: the pull request a person's `dev --base` stacks a NEW Issue on
        self.base_plan = None            # 1.5.11 S: basepr.plan of it (the start only)
        self.default_branch = None       # 1.0.4 P1: read once when the base branch is a stack (gld/<D>)
        self.canary_spent = 0.0          # K8-1: this engine's own canaries (never Issue cost)
        self.canary_note = None
        self.stale_seen = set()          # 1.2.0 S4: (step, finished attempt) of this run's stale-shadow lines
        self._catalog = None
        self._templates = None
        self.overrides = None            # 1.4.0 P4: {"manifest", "report", "entries"} with features.repo-contracts on
        self.local_commits = None        # 1.5.7 Q2: people's commits in the Issue worktree since the last exit

    @property
    def catalog(self):
        """Stage 3: the plugin step catalog ({id: catalog.Entry}); None before stage 3."""
        if self.stage < 3:
            return None
        if self._catalog is None:
            self._catalog = self.units.catalog.load()
        return self._catalog

    @property
    def commands(self):
        return self.config.command_names()

    @property
    def run_names(self):
        """1.2.0 D3: the names a procedure's `run:` may use — the commands, then the runs an engine module judges
        (contracts.run_names). Every grammar check of a procedure gets these; `commands` stays the settings'."""
        return contracts.run_names(self.config.command_names())

    def say(self, msg):
        self.out.write(f"[{store.now_ts()}] {msg}\n")
        self.out.flush()

    def log(self, event, **fields):
        return store.append_log(self.paths, event, **fields)

    def log_events(self, events):
        for ev, fields in events:
            self.log(ev, **fields)

    def save(self):
        self.state["updated_at"] = store.now_ts()
        # EV1: every save re-reads the cost from the attempt / leader folders — the last session (a done-gate or
        # escalate leader, a role attempt that ended the run) is in the total the status / summary / sprint show.
        budget.refresh(self.paths, self.state)
        store.save_state(self.paths, self.state)

    @property
    def gstate(self):
        return self.state.setdefault("github", {})


# --- small helpers -------------------------------------------------------------------------

def _git_plain(cwd, *args, environ=None):
    env = {k: v for k, v in (environ or os.environ).items() if not k.startswith("GIT_") or k in gitops.ENV_KEEP}
    env["GIT_TERMINAL_PROMPT"] = "0"
    p = subprocess.run(["git", *gitops.SAFE_CONFIG, *args], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=gitops.TIMEOUT_S)
    if p.returncode != 0:
        raise gitops.GitError(f"git {' '.join(args)}: rc={p.returncode}: {p.stderr.strip()[:300]}",
                              args, p.returncode, p.stderr)
    return p.stdout.strip()


def _linked_main(checkout, environ=None):
    """1.5.1 D2-C: None when `checkout` is a main checkout; when it is a LINKED worktree (`git worktree add`: its git
    dir is not the common dir), the words that name its repository — "a linked worktree of <main checkout>" or, for a
    bare repository (no main checkout), "a linked worktree of the bare repository <dir>". An Issue started there cannot
    run a role: its worktree's git dir lives under the main checkout's `.git/worktrees/`, and the main checkout is one
    of the other worktrees a role may not write in (render: measured, test_linked_checkout). state.json
    `git.main_checkout` keeps its meaning (the person's main checkout the Issue started from): the start refuses,
    nothing is substituted — a substitute would also take the worktree_prepare files from another checkout than the
    one the person stands in."""
    git_dir = os.path.realpath(_git_plain(checkout, "rev-parse", "--absolute-git-dir", environ=environ))
    common = os.path.realpath(_git_plain(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir",
                                         environ=environ))
    if git_dir == common:
        return None
    listed = _git_plain(checkout, "worktree", "list", "--porcelain", environ=environ)
    first = listed.split("\n\n", 1)[0].splitlines()          # the main worktree (or the bare repository) comes first
    if not first or not first[0].startswith("worktree "):
        return f"a linked worktree of the repository {common}"
    where = os.path.realpath(first[0][len("worktree "):])
    if "bare" in first[1:]:
        return f"a linked worktree of the bare repository {where} (no main checkout: dev starts from a clone's main " \
               f"checkout)"
    return f"a linked worktree of {where}: start the Issue from that main checkout"


def linked_refusal(checkout, environ=None):
    """The words of the start's refusal when `checkout` (real path) is a linked worktree, else None. dev's `_start` and
    (1.5.2 B) the sprint / flow supervisors' start say the same: every member is a `dev --checkout <the same path>`."""
    linked = _linked_main(checkout, environ)
    if linked is None:
        return None
    return f"{checkout} is {linked} (the Issue worktree's git data lives in the main checkout, and a role may not " \
           f"write in a checkout other than the one the Issue started from)"


def _procedure_ref(proc, rel, sha):
    """state.procedure: the committed file + (1.2.0 EV2) the template it follows — null before the plan answer —
    so the digest line keeps it after the worktree is gone."""
    origin = getattr(proc, "origin", None) or {}
    named = origin.get("template") not in (None, procmod.START_TEMPLATE)
    candidate = getattr(proc, "new_template_candidate", None)
    return {"path": rel, "commit": sha, "template": origin.get("template") if named else None,
            "template_version": origin.get("version") if named else None,
            "new_template_candidate": candidate if isinstance(candidate, bool) else None}


def _plugin_version(plugin_root):
    try:
        with open(os.path.join(plugin_root, ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
            v = json.load(f).get("version")
        return v if isinstance(v, str) and v else "unknown"
    except (OSError, ValueError):
        return "unknown"


def recorded_procedure(state, stage):
    """1.1.11: the committed procedure.yaml of a state stopped at absolute-limit (lifecycle.allowed_answers reads
    the stopped step's kind: a budget stop at a costless step may be continued) — for status / resume, which have no
    engine. None for any other stop, or when it cannot be read (fail-closed: escalate only)."""
    if ((state or {}).get("stop") or {}).get("reason") != SR.ABSOLUTE_LIMIT.value:
        return None
    p = state.get("procedure") or {}
    try:
        text = _blob_text(gitops.GitContext.from_state(state), p["commit"], p["path"])
        return procmod.parse_procedure(text, stage=stage) if text is not None else None
    except (KeyError, TypeError, ValueError, gitops.GitError, gitops.UnsafePath, procmod.ProcedureError):
        return None


def _blob_text(ctx, rev, path):
    """Text of a regular file at `rev`, or None when absent. Non-regular → UnsafePath."""
    got = gitops.blob(ctx, rev, path)
    if got is None:
        return None
    mode, _sha, data = got
    if not gitops.is_regular_mode(mode) or data is None:
        raise gitops.UnsafePath(f"{path} at {rev[:12]} is not a regular file (mode {mode})")
    return data.decode("utf-8")


def _blob_sha(ctx, rev, path):
    got = gitops.blob(ctx, rev, path)
    return None if got is None else got[1]


def _load_config(ctx, base_sha, mod=repoconfig, catalog=None):
    """The repository settings at the base SHA. Stage 3 passes the step catalog: a risk rule's gate
    must be a diff-review catalog entry (E25, RepoConfig.gate_problems)."""
    text = _blob_text(ctx, base_sha, repoconfig.CONFIG_PATH)
    if text is None:
        raise Refused(f"{repoconfig.CONFIG_PATH} is missing at the base SHA (run the conversion first)")
    try:
        return mod.RepoConfig.from_text(text, **({"catalog": catalog} if catalog is not None else {}))
    except repoconfig.ConfigError as e:
        raise Refused(f"repository settings refused: {e}") from None


def _browser_ready(env):
    """1.4.2: the repository approved the engine's e2e browser (sandbox_exceptions.browser) and it cannot start on this
    machine → Refused with what is missing, before any paid session (runner.browser_problem)."""
    srt = env.units.srt_bin(env.paths, env.environ)
    why = runnermod.browser_problem(env.config, env.paths.engine_home, srt, env.environ)
    if why:
        raise Refused(why, SR.SELF_CHECK_FAILED.value)


OVERRIDES_REFUSED = "repository contract overrides refused (features.repo-contracts): "


def _overrides(env, ctx, commit, recorded=None):
    """1.4.0 P4 (v140/p1-contract-override-design.md §2, §3): the repository's contract overrides read at `commit`
    (the Issue's base: a start reads it at the base SHA, a resume at the commit its state recorded — the same blob to
    the end) and checked with overrides.evaluate. Off (features.repo-contracts not in effect, or a resume of an Issue
    started without it): None, and the file is never read — every text and record of before. On: env.overrides and the
    state's `overrides` record; an invalid file (or entry) refuses before anything is written (fail-closed, as a bad
    role profile), with the command that shows why."""
    if recorded is None and not overridesmod.switch_on(env.config):
        if _blob_sha(ctx, commit, overridesmod.MANIFEST_PATH) is not None:
            env.say(f"{overridesmod.MANIFEST_PATH} is not read: features.repo-contracts is off")
        return None

    def read(rel):
        try:
            return _blob_text(ctx, commit, rel)
        except (gitops.UnsafePath, UnicodeDecodeError):
            return None
    manifest = overridesmod.parse(read)
    blob = _blob_sha(ctx, commit, overridesmod.MANIFEST_PATH) if manifest is not None else None
    if recorded is not None and blob != recorded.get("manifest_blob"):
        raise Refused(OVERRIDES_REFUSED + f"{overridesmod.MANIFEST_PATH} at {commit[:12]} is not the blob the Issue "
                      f"started with ({str(recorded.get('manifest_blob'))[:12]})")
    report = overridesmod.evaluate(manifest)
    if report is not None and report["invalid"]:
        raise Refused((OVERRIDES_REFUSED + "; ".join(overridesmod.problems_of(report)))[:1500]
                      + f" — see `engine.py contracts check --repo-dir <checkout> --rev {commit[:12]}`")
    env.overrides = {"manifest": manifest, "report": report,
                     "entries": overridesmod.applied_entries(manifest, report)}
    defaults.set_limit_overlay(overridesmod.limit_values(env.overrides["entries"]))   # 1.4.0 P7: run_issue empties it
    methodsmod.set_repo_methods(overridesmod.method_rows(env.overrides["entries"],      # 1.4.0 P8: so does this
                                                         (manifest or {}).get("texts")))
    return {"switch": True, "commit": commit, "manifest_blob": blob,
            "applied": list((report or {}).get("applied") or ()),
            "skipped": list((report or {}).get("skipped") or ()),
            "plugin_version": (recorded or {}).get("plugin_version") or _plugin_version(env.plugin_root),
            "stale": [r["id"] for r in (report or {}).get("rows") or () if r["verdict"] == overridesmod.STALE]}


def _env_catalog(env):
    """env.catalog, a bad plugin catalog refused (stage 3; None before)."""
    try:
        return env.catalog
    except catalogmod.CatalogError as e:
        raise Refused(f"step catalog refused: {e}") from None


def _load_template(ctx, base_sha, stage=1, name=TEMPLATE_NAME, mod=procmod):
    """Template `name` (repository copy at the base SHA, else the plugin default), checked with
    the stage's template rules (stage 2: the done-gate before create-pr, D19). Stages 1-2 know
    only the feature template; stage 3 reads any of codes.STAGE3_TEMPLATES (V3)."""
    for ext in (".yaml", ".json"):
        text = _blob_text(ctx, base_sha, f"{repoconfig.TEMPLATES_DIR}/{name}{ext}")
        if text is not None:
            return mod.parse_template(text, stage=stage)
    try:
        raw = instructions.load_default_template(name, stage=stage)
    except KeyError:
        raise procmod.ProcedureError([f"no template {name!r} (no repository copy, no plugin default)"]) from None
    if stage < 3:
        errs = procmod.template_errors(raw, stage)
        if errs:
            raise procmod.ProcedureError([f"plugin default template {name!r}: {e}" for e in errs])
        return raw
    return mod.parse_template(json.dumps(raw), stage=stage)


def _path_globs(config):
    """Stage 3 (E4): {path kind: globs} of the kinds a template may name as `{path:<kind>}`."""
    return {k: list(config.path_globs(k) or ()) for k in codes.TEMPLATE_PATH_KINDS}


def _start_procedure(env):
    """The plugin's start procedure of the engine's stage, with the repository's `step:` overrides (1.4.0 P6;
    off: the plugin's, unchanged)."""
    start = instructions.load_start_procedure(env.stage)
    return _with_step_overrides(env, start)


def _with_step_overrides(env, raw):
    """1.4.0 P6: template / start procedure `raw` with the `step:<id>.checks|reads` adds the Issue runs with
    (overrides.apply_steps) — the template rules check the result as any template (INV-6). Off: `raw` itself."""
    ov = getattr(env, "overrides", None)
    if not ov or env.stage < 3:
        return raw
    return overridesmod.apply_steps(raw, ov["entries"])[0]


def _step_override_ids(env, step_id):
    """1.4.0 P6: the ids of the `step:<step_id>.*` overrides the Issue runs with whose step is in the procedure."""
    ov = getattr(env, "overrides", None)
    if not ov or env.proc is None or step_id not in env.proc.step_ids:
        return []
    return [e["id"] for e in ov["entries"]
            if overridesmod.split_target(e["target"])[0] in (overridesmod.STEP_CHECKS, overridesmod.STEP_READS)
            and overridesmod.split_target(e["target"])[1] == step_id]


def _start_step_ids(stage):
    return [s["id"] for s in instructions.load_start_procedure(stage)["steps"]]


def _template_candidates(env):
    """Stage 3 (E2): assemble every template as the plan answer would (base-SHA copies).

    Returns (usable {name: raw template}, unusable [{"name", "reasons"}]) - the same at every
    call (base-SHA blobs and settings only), so it is computed once per engine run."""
    if env._templates is None:
        _assemble_templates(env, env.ctx, env.ctx.base_sha)
    return env._templates


def _assemble_templates(env, ctx, base_sha):
    start = _start_procedure(env)
    usable, unusable = {}, []
    for name in codes.STAGE3_TEMPLATES:
        try:
            raw = _load_template(ctx, base_sha, env.stage, name, env.units.procedure)
            switch = _template_switch(env)                               # 1.2.0 W0: review-design's switched checks
            if switch:                                                   # 1.3.0 C1: code-comments' list, if on
                raw = instructions.switched_template(raw, env.stage, switch)
            raw = _with_step_overrides(env, raw)                         # 1.4.0 P6 — off: the template as it is
            reasons = [f"the file names template {raw.get('template')!r}"] if raw.get("template") != name else \
                list(env.units.procedure.template_problems(start, raw, env.issue, env.commands,
                                                           _path_globs(env.config), stage=env.stage))
            if not reasons:
                reasons = _evidence_problems(env, raw)
            if not reasons:
                reasons = _role_problems(ctx, base_sha, [procmod.Step(s) for s in raw["steps"]], env.stage, env)
        except procmod.ProcedureError as e:
            reasons = list(e.errors)
        if reasons:
            unusable.append({"name": name, "reasons": [str(r)[:500] for r in reasons]})
        else:
            usable[name] = raw
    env._templates = (usable, unusable)


def _command(env, run_name):
    """The entry of a procedure run step (RepoConfig.command), or 1.2.0 D3 the entry of a run an engine module judges
    (contracts.command: cmd and plugin None, `checker`) — a procedure may name both (env.run_names)."""
    return contracts.command(env.config, run_name)


def _is_repro_run(env, run_name):
    """True when the named run is the repository's repro-red plugin command."""
    return bool(run_name) and run_name in env.commands and \
        env.config.command(run_name).get("plugin") == codes.PluginCommand.REPRO_RED.value


def _bug_issue(env):
    """Readiness E4 rule 1: the bug_issue fact of a plan-gate (leader.LeaderRequest.bug_issue) — {"evidence":
    [history.bug_evidence lines], "repro_templates": [usable template names with a repro-red step]}, or None
    when this is not a bug Issue. A fact git cannot give → FactMissing (the leader call waits, never a pass).

    1.0.5 (jli #222): a human's `rerun` back to analyze starts the analysis over — only what analyze recorded since
    (and the analysis at HEAD) counts, and a procedure written before that answer is no evidence either. A
    leader's rerun does not (E4: the leader may not steer a bug Issue away from its reproduction)."""
    rel = f"{_specs(env.issue)}/analysis.md"
    reset = _human_reanalysis(env)
    try:
        head = gitops.head(env.ctx)
        records = history.analysis_types(env.ctx, reset[0] if reset else env.ctx.base_sha, head, rel)
        if reset and not records:
            records = [(head, history.analysis_type_at(env.ctx, head, rel))]
    except history.HistoryError as e:
        raise factsmod.FactMissing("analysis-history", str(e)[:500]) from e
    running = None
    if not procmod.is_start_only(env.proc):
        has = any(s.kind == RUN and _is_repro_run(env, s.name) for s in env.proc.steps)
        repro = [env.proc.origin["template"]] if has else []
        running = env.proc.origin["template"] if has and not (reset and not reset[1]) else None
    if procmod.is_start_only(env.proc) or env.stage >= 3:          # 1.0.4: a plan may change the template
        usable, _ = _template_candidates(env)
        repro = [n for n, t in usable.items() if any(_is_repro_run(env, s.get("run")) for s in t["steps"])]
    evidence = history.bug_evidence((env.issue_data or {}).get("labels") or (), records, running)
    return {"evidence": evidence, "repro_templates": repro} if evidence else None


def _human_reanalysis(env):
    """1.0.5: (start HEAD of the first analyze attempt after the LAST human `rerun` to analyze, a procedure was
    written after that answer) — or None: no such answer, or no attempt of it recorded a start HEAD (fail-closed:
    the whole branch history counts, as before). log.jsonl `answer` lines carry the seat (`who`) and the target."""
    target = _start_step_ids(env.stage)[0]
    lines = list(store.read_log(env.paths))
    at = None
    for i, line in enumerate(lines):
        d = line.get("data") or {}
        if codes.is_human_answer(line) and d.get("answer") == codes.LeaderAnswer.RERUN.value \
                and d.get("target") == target:
            at = i
    if at is None:
        return None
    later = lines[at + 1:]
    start = next((l for l in later if l.get("event") == codes.LogEvent.ATTEMPT_START.value
                  and l.get("step") == target), None)
    sha = ((start or {}).get("data") or {}).get("start_head")
    if not isinstance(sha, str) or not sha:
        return None
    return sha, any(l.get("event") == codes.LogEvent.PROCEDURE_WRITTEN.value for l in later)


def _bug_plan_refusal(env, plan):
    """Readiness E4 rule 1, engine side (fail-closed whatever the leader session was offered): the note of a
    refused leader plan that takes a bug Issue onto a template without repro-red, else None."""
    if env.stage < 3 or not isinstance(plan, dict) or _risk_to_leader(env):
        return None                     # 1.2.0 D1: risk-to-leader — the leader decides, fix-without-repro is disclosed
    bug = _bug_issue(env)
    if not leadermod.bug_blocks_plan(bug, env.mode, [plan.get("template")]):
        return None
    return bug_stop_note(bug, plan.get("template"))


def bug_stop_note(bug, template=None):
    """The needs_human note of rule 1 (#1910): why the engine did not take the plan, and the human's answers."""
    return (f"{codes.NarrowReason.BUG_WITHOUT_REPRO.value}: a bug Issue ({'; '.join(bug['evidence'])}) "
            + (f"was planned on template `{template}`, which" if template else "is offered only templates that")
            + " has no repro-red step (no red reproduction before the fix) — the leader may not choose that "
            "(readiness E4). A human decides: plan --template "
            + ("|".join(bug["repro_templates"]) or "bug") + " (keep the bug template), plan --template <other> "
            "(accept the switch), rerun (analyze again), close-as-decided, escalate.")


def _evidence_entry(entry):
    """True when a repository command entry is an evidence run (codes.EVIDENCE_COMMANDS: repro-red, safety-net-proof) —
    the one place the driver chooses by those names."""
    return entry.get("plugin") in codes.EVIDENCE_COMMANDS


def _evidence_problems(env, raw):
    """An evidence run (repro-red / safety-net-proof) runs the repository's `test` command (E6, E10): a
    template with one is unusable without that command (C's note - found at start, not as a RunnerError
    mid-Issue)."""
    names = {s.get("run") for s in raw["steps"] if s.get("run")}
    evidence = [n for n in names if n in env.commands and _evidence_entry(env.config.command(n))]
    test = "test" in env.commands and env.config.command("test").get("cmd")
    return [f"run {evidence[0]!r} needs the repository's `test` command"] if evidence and not test else []


def _profile(ctx, base_sha, role, stage):
    """1.2.0 R3: the Profile of `role` in engine stage `stage` — the repository's `.claude/guild/roles/<role>.md` at
    the base SHA when it is a profile (`init profiles` writes them), else the plugin's (roles.profile); None = no
    profile, no session. Only a role the plugin has a profile of: a role of the repository's own still gets none.
    From a repository profile the engine takes the model, the session budget and where the text is; class and tools
    stay the plugin's (I4's boundary, render's template). A repository profile the engine cannot use — it does not
    parse, or names another class — is Refused (fail closed, never the plugin's quietly)."""
    plugin = roles.plugin(role, stage)
    if plugin is None:
        return None
    try:
        got = roles.profile(role, base_sha, lambda rev, path: _blob_text(ctx, rev, path), stage)
    except roles.ProfileError as e:
        raise Refused(f"role profile: {e}") from None
    if got is not None and got.role_class != plugin.role_class:
        raise Refused(f"role profile: {got.path}: class {got.role_class!r} is not the plugin's {plugin.role_class!r}"
                      " — a repository profile does not change a role's class")
    return got


def _repo_profile(ctx, base_sha, role, stage):
    """The repository's profile of `role` (_profile), or None when the plugin's answers (the calls of before R3)."""
    p = _profile(ctx, base_sha, role, stage)
    return p if p is not None and p.source == roles.REPO else None


def _role_body(ctx, base_sha, role, switches=(), stage=1):
    """(text, path, blob sha) of a role file from the base SHA (plugin default for plugin roles). `switches` (1.2.0
    A4): the ③ rule switches in effect — the plugin default's allowance sentences as they read then (a repository's
    own copy is read as it is). 1.2.0 R3: a repository profile of the role in `stage` (_repo_profile) names the file
    (`instructions`), or has the text after its head — then that profile file is the path."""
    repo = _repo_profile(ctx, base_sha, role, stage)
    if repo is not None and repo.instructions is None:
        return repo.body, repo.path, _blob_sha(ctx, base_sha, repo.path)
    path = repo.instructions if repo is not None else instructions.role_file_path(role)
    text = _blob_text(ctx, base_sha, path)
    if text is not None:
        return text, path, _blob_sha(ctx, base_sha, path)
    if role in instructions.PLUGIN_ROLES:
        return instructions.default_role_file(role, switches), None, None
    return None, path, None


def _default_branch(env):
    """The repository's default branch name from GitHub (the base and the PR target)."""
    raw = env.gh.call("repo", "view", env.repo, "--json", "defaultBranchRef")
    try:
        name = (json.loads(raw).get("defaultBranchRef") or {}).get("name")
    except (ValueError, AttributeError):
        name = None
    if not isinstance(name, str) or not name or name.startswith("-") or any(c.isspace() for c in name):
        raise Refused("cannot read the repository's default branch from GitHub")
    return name


def _budget_key(role):
    return role


def _session_choice(env, step, returns=0, profile=None):
    """Stage 3 (V11): {"model", "effort", "escalation"} of a role step - layers 1, 4, 5 and the
    retry raise (units.ladder). LadderError = no such choice in this repository.

    1.2.0 M8 (B7): a base from an override (layer 4 plan-gate `plan.models`, layer 5 `rerun.session`) carries the
    override's reason in escalation.base.reason — state.model_overrides keeps only the latest override of a step, so
    each attempt's brief / facts records the reason its session was chosen for (the work log's model table reads it).
    Record only: the session's model and effort are the same.

    1.2.0 R3: `profile` = the repository's profile of the role (_repo_profile) — layer 1 is its model; None = the
    plugin's (the call of before)."""
    ladder = env.units.ladder
    overrides = (env.state or {}).get("model_overrides") or {}
    base = ladder.base_choice(step, env.stage, overrides, **({"profile": profile} if profile is not None else {}))
    out = ladder.raised(base, returns if ladder.raisable(step) else 0,
                        env.config.allowed_models(), env.config.allowed_efforts())
    why = (overrides.get(step.id) or {}).get("reason")
    if isinstance(why, str) and why and base.get("layer") != codes.ModelLayer.PLUGIN_DEFAULT.value:
        out["escalation"]["base"] = dict(out["escalation"]["base"], reason=why)
    return out


def _model_effort(step, profile=None):
    """Stages 1-2: the (model, effort) of a role step — its profile's stage-1 row ("review" for a step with checks,
    else the step id, then the role's default; Profile.choice). 1.2.0 R3: `profile` = the repository's (None: the
    plugin's)."""
    p = profile if profile is not None else roles.plugin(step.name)
    got = p.choice("review" if step.is_review else step.id, 1) if p is not None else None
    if got is not None:
        return got
    raise Refused(f"no §7.9 model/effort default for role {step.name!r} (step {step.id!r})")


def _role_problems(ctx, base_sha, steps, stage=1, env=None):
    """What keeps the role steps of `steps` from running: a session budget, a §7.9 choice (stage 3:
    on the repository's ladders - units.ladder) and a role file at the base SHA."""
    problems = []
    for s in steps:
        if s.kind != ROLE:
            continue
        if _budget_key(s.name) not in roles.session_budget_table(stage):
            problems.append(f"role {s.name!r} has no session budget (no role profile)")
        try:
            repo = _repo_profile(ctx, base_sha, s.name, stage)                     # 1.2.0 R3
        except Refused as e:
            problems.append(str(e))
            continue
        try:
            if stage >= 3:
                _session_choice(env, s, profile=repo)
            else:
                _model_effort(s, repo)
        except (Refused, laddermod.LadderError) as e:
            problems.append(str(e))
        body, path, _ = _role_body(ctx, base_sha, s.name, stage=stage)
        if body is None:
            problems.append(f"role file {path} is missing at the base SHA")
    return problems


def _check_roles(ctx, base_sha, proc, stage=1, env=None):
    """Every role step can run (_role_problems); from stage 2 also the leader (budget,
    model/effort, its plugin role file — D10, D11)."""
    problems = _role_problems(ctx, base_sha, proc.steps, stage, env)
    if any(s.kind == CHECK for s in proc.steps) and stage >= 2:
        role = leadermod.LEADER_ROLE
        if role not in roles.session_budget_table(1):
            problems.append(f"the leader has no session budget (no role profile {role!r})")
        if role not in roles.model_effort_table(1):
            problems.append(f"the leader has no §7.9 model/effort default ({role!r})")
        # D11: the leader's role file is the plugin's (`.claude/guild/roles/leader.md` or the
        # plugin default) once it is a plugin role; the stable `.claude/agents/leader.md` is never read.
        if role in instructions.PLUGIN_ROLES:
            body, path, _ = _role_body(ctx, base_sha, role, stage=stage)
            if body is None:
                problems.append(f"leader role file {path} is missing")
    if problems:
        raise Refused("roles: " + "; ".join(problems))


def roles_available(ctx, base_sha, env=None):
    """Role names a rule-inserted gate may use: a role file at base AND a session budget.

    Stage 3 (`env` of a stage-3 run; V2, E15-2): also a layer-1 model / effort on the
    repository's ladders for EVERY catalog step of that role (fail-closed)."""
    stage3 = env is not None and env.stage >= 3
    out = set()
    for role in roles.session_budget_table(env.stage if stage3 else 1):
        if role == defaults.FORMAT_REPAIR_BUDGET_KEY:
            continue
        if stage3 and not _catalog_choices_ok(env, role):
            continue
        try:
            body, _, _ = _role_body(ctx, base_sha, role, stage=env.stage if stage3 else 1)
        except (ValueError, gitops.GitError, Refused):
            continue
        if body is not None:
            out.add(role)
    return out


def _catalog_choices_ok(env, role):
    """A layer-1 choice exists for every catalog entry of `role` (False: the role has none)."""
    entries = [e for e in env.catalog.values() if e.role == role]
    try:
        repo = _repo_profile(env.ctx, env.ctx.base_sha, role, env.stage)        # 1.2.0 R3: None = the plugin's
        for e in entries:
            step = procmod.Step(env.units.catalog.expand(e, env.issue, e.id))
            env.units.ladder.raised(env.units.ladder.base_choice(step, env.stage, {},
                                                                 **({"profile": repo} if repo is not None else {})),
                                    0, env.config.allowed_models(), env.config.allowed_efforts())
    except (laddermod.LadderError, Refused):
        return False
    return bool(entries)


def _remote_matches(url, repo):
    owner, name = pathsmod.split_repo(repo)
    u = url.rstrip("/")
    if u.endswith(".git"):
        u = u[:-4]
    if "github.com" in u.lower():
        return u.lower().endswith("/" + f"{owner}/{name}".lower()) or u.lower().endswith(":" + f"{owner}/{name}".lower())
    return os.path.basename(u) == name


def _specs(issue):
    return pathsmod.specs_dir(issue)


def _ensure_specs_dir(env):
    """docs/specs/<N>/ must exist before a role starts: srt refuses to create a missing parent
    of a write-denied file (session 2)."""
    d = os.path.join(env.ctx.work_tree, _specs(env.issue))
    fsafe.make_dirs(d, root=env.ctx.work_tree, mode=0o755)


def _commit_procedure(env, proc, message):
    _ensure_specs_dir(env)
    rel = pathsmod.procedure_path(env.issue)
    fsafe.write_text(os.path.join(env.ctx.work_tree, rel), procmod.dump(proc), root=env.ctx.work_tree)
    sha = gitops.commit_paths(env.ctx, [rel], message)
    return rel, sha


def _prepare_sources(env):
    """(main checkout, [rel]) of the worktree_prepare files the main checkout holds now — regular files, no control
    file, no secret path (§7.3)."""
    entries = env.config.worktree_prepare()
    src_root = env.ctx.main_checkout
    if not entries:
        return src_root, []
    secrets = env.config.secret_paths()
    out = []
    for dirpath, dirnames, filenames in os.walk(src_root):
        dirnames[:] = [d for d in dirnames if d != ".git" and not os.path.islink(os.path.join(dirpath, d))]
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, src_root)
            if not any(globs.match(e["copy"], rel) for e in entries):
                continue
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            if globs.is_control_file(rel, env.issue) or globs.match_any(secrets, rel) is not None:
                continue
            out.append(rel)
    return src_root, sorted(out)


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _prepare_worktree(env, dest=None):
    """Copy worktree_prepare globs from the main checkout into the Issue worktree — or into
    `dest` (the runner's I8 base tree) — regular files only (§7.3). An existing destination is kept (in the Issue
    worktree _refresh_prepared decides about it later)."""
    src_root, rels = _prepare_sources(env)
    if dest is None:
        _warn_prepare_missing(env, src_root, rels, "start")
    dest = os.path.realpath(dest) if dest else env.ctx.work_tree
    copied = []
    for rel in rels:
        dst = os.path.join(dest, rel)
        if os.path.lexists(dst):
            continue
        fsafe.make_dirs(os.path.dirname(dst), root=dest, mode=0o755)
        fsafe.copy_file(os.path.join(src_root, rel), dst, root=dest, src_root=src_root)
        copied.append(rel)
    return sorted(copied)


def _warn_prepare_missing(env, src_root, rels, why):
    """1.2.0 DC4 (v120-ev2 D1, of the same kind as the evaluation runner's): a worktree_prepare glob that finds no
    file in the main checkout is a warning (output and log, data.kind worktree-prepare) — never a silent 0 copies.
    At the Issue's start and at each refresh; a base / overlay tree copies the same files and says nothing more."""
    missing = env.config.worktree_prepare_missing(rels)
    if missing:
        note = f"{repoconfig.prepare_missing_note(missing, len(env.config.worktree_prepare()), src_root)} ({why})"
        env.say(f"warning: {note}")
        env.log(codes.LogEvent.WARNING.value, note=note[:800], data={"kind": "worktree-prepare", "missing": missing})


def _prepared_hashes(env, rels):
    """1.1.6 (F8): {rel: sha256} of the Issue worktree's copies of `rels` (state.prepared at the start)."""
    out = {}
    for rel in rels:
        try:
            out[rel] = _sha256_file(os.path.join(env.ctx.work_tree, rel))
        except OSError:
            continue
    return out


def _refresh_prepared(env, why):
    """1.1.6 (path audit F8, word_app #2070: lint was base-red on a stale lib/env/env.dart the human regenerated by
    hand in both trees): the worktree_prepare copies were made once at the Issue's start, while every base / overlay /
    mutation tree copies the main checkout's files as they are NOW — after a resume, a base merge or a pull-request
    fast-forward the two sides of one check saw different generated files. For each worktree_prepare file of the main
    checkout, only where git ignores the path (never a tracked file — the tree stays clean): missing in the Issue
    worktree → copied; present with the bytes recorded when the engine copied it (no step changed it) while the main
    checkout's differ → overwritten; equal → recorded; anything else (a step regenerated it, or an Issue started
    before 1.1.6 holds an unrecorded copy) is kept and named. state.prepared keeps the hashes. A failure is a warning:
    a refresh never stops the Issue. Returns the refreshed paths."""
    cfg = getattr(env, "config", None)
    if env.ctx is None or env.state is None or cfg is None or not cfg.worktree_prepare():
        return []
    rec = dict(env.state.get("prepared") or {})
    done, kept = [], []
    try:
        src_root, rels = _prepare_sources(env)
        _warn_prepare_missing(env, src_root, rels, why)
        for rel in rels:
            src, dst = os.path.join(src_root, rel), os.path.join(env.ctx.work_tree, rel)
            want = _sha256_file(src)
            if not os.path.lexists(dst):
                fsafe.make_dirs(os.path.dirname(dst), root=env.ctx.work_tree, mode=0o755)
                fsafe.copy_file(src, dst, root=env.ctx.work_tree, src_root=src_root)
                if not gitops.is_ignored(env.ctx, rel):
                    os.unlink(dst)              # it would make the tree dirty (tracked, or a path git does not ignore)
                    continue
                rec[rel] = want
                done.append(rel)
                continue
            if os.path.islink(dst) or not os.path.isfile(dst) or not gitops.is_ignored(env.ctx, rel):
                continue                        # never a tracked file: that is the branch's content
            have = _sha256_file(dst)
            if have == want:
                rec[rel] = want
            elif rec.get(rel) == have:
                fsafe.copy_file(src, dst, root=env.ctx.work_tree, src_root=src_root)
                rec[rel] = want
                done.append(rel)
            else:
                kept.append(rel)
    except gitops.UnsafePath:
        raise
    except (OSError, gitops.GitError, fsafe.UnsafePath) as e:
        env.log(codes.LogEvent.WARNING.value, note=f"worktree_prepare not refreshed ({why}): {e}"[:500])
    env.state["prepared"] = rec
    if done or kept:
        env.log(codes.LogEvent.WARNING.value,
                note=(f"worktree_prepare ({why}): refreshed " + (", ".join(done[:20]) or "none")
                      + (f"; kept (changed in this Issue, or copied before 1.1.6): {', '.join(kept[:20])}"
                         if kept else ""))[:1000])
    return done


# --- start / reopen ------------------------------------------------------------------------

def _start(env, checkout):
    say = env.say
    say(f"start Issue {env.repo}#{env.issue}")
    ok, msg = env.units.self_check(env)
    if not ok:
        raise Refused(msg, SR.SELF_CHECK_FAILED.value)
    ok, why = canary.check_hook_script(env.plugin_root)
    if not ok:
        raise Refused(f"PreToolUse gate check failed (S9): {why}", SR.SELF_CHECK_FAILED.value)
    env.gh = env.units.make_gh(env.repo, env.environ, env.plugin_root)
    _watch_gh_retries(env)
    data = github.read_issue(env.gh, env.issue)
    if data.get("state") != "OPEN":
        raise Refused(f"the Issue is {data.get('state')!r}, not open")
    _proposal_guard(data)                   # 1.4.0 G1 GP6: an engine proposal nobody adopted yet
    if env.stage >= codes.STAGE4:
        _closing_pr_guard(env)
        _done_label_guard(env, data)
    env.issue_data = data

    checkout = os.path.realpath(checkout)
    top = os.path.realpath(_git_plain(checkout, "rev-parse", "--show-toplevel", environ=env.environ))
    if top != checkout:
        raise Refused(f"{checkout} is not the top of a git checkout (top: {top})")
    linked = linked_refusal(checkout, env.environ)
    if linked is not None:
        raise Refused(linked)
    url = _git_plain(checkout, "remote", "get-url", "--push", "origin", environ=env.environ)
    if not _remote_matches(url, env.repo):
        raise Refused(f"the checkout's origin {url!r} is not {env.repo}")
    default = _default_branch(env)
    env.default_branch = default
    base_branch, base_sha = _start_base(env, checkout, default)
    common = os.path.realpath(_git_plain(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir",
                                         environ=env.environ))
    branch = f"{BRANCH_PREFIX}{env.issue}"
    mctx = gitops.GitContext(common, common, checkout, checkout, base_sha, url, branch, base_env=env.environ)
    _remote_free(env, mctx)

    env.config = _load_config(mctx, base_sha, env.units.repoconfig, _env_catalog(env))
    _browser_ready(env)
    if env.stage >= codes.STAGE4:
        _epic_guard(env, data)              # 1.1.0 E1: after the settings — the base commit's features.epics counts
        if getattr(env, "epic_run", None):
            raise Refused(f"--epic-run is a sprint's run of an epic, and #{env.issue} is no epic with features.epics on")
    overrides = _overrides(env, mctx, base_sha)                  # 1.4.0 P4 — off: None, nothing read
    unusable = None
    try:
        start = _start_procedure(env)                                # 1.4.0 P6: with the step overrides, if on
        if env.stage >= 3:
            # V3: every template is assembled now; a bad one is `template-unusable` (a plan-gate
            # narrowing and a stop note), only a bad start procedure / start role refuses.
            proc = planned = env.units.procedure.build_start(start, env.issue, env.commands, stage=env.stage)
            _assemble_templates(env, mctx, base_sha)
            unusable = env._templates[1]
            env.say("templates: " + (", ".join(env._templates[0]) or "none")
                    + "".join(f"; unusable {u['name']} ({'; '.join(u['reasons'])[:200]})" for u in unusable))
        elif env.stage >= 2:
            template = _load_template(mctx, base_sha, env.stage)
            # D1: revision 1 is the start procedure alone; the template is attached on the plan
            # answer. Build the planned revision now too, so a bad template or a missing role of
            # any usable template refuses the start instead of surfacing after plan.
            proc = procmod.build_start(start, env.issue, env.config.command_names(), stage=env.stage)
            planned = procmod.attach_template(proc, template, env.config.command_names(), stage=env.stage)
        else:
            template = _load_template(mctx, base_sha, env.stage)
            proc = planned = procmod.build(start, template, env.issue, env.config.command_names(), stage=env.stage)
    except procmod.ProcedureError as e:
        raise Refused(f"procedure refused: {e}") from None
    except catalogmod.CatalogError as e:
        raise Refused(f"step catalog refused: {e}") from None
    _check_roles(mctx, base_sha, planned, env.stage, env)

    wt = pathsmod.issue_worktree(checkout, env.paths.name, env.issue)
    if os.path.lexists(wt):
        raise Refused(f"the Issue worktree {wt} already exists without engine state — remove it "
                      f"(git worktree remove) and the branch {branch}, then run dev again")
    env.ctx = gitops.create_issue_worktree(checkout, wt, branch, base_sha, base_env=env.environ)
    env.base_branch = base_branch
    copied = _prepare_worktree(env)
    rel, pcommit = _commit_procedure(env, proc, f"chore: gld procedure for issue {env.issue} (revision 1)")
    env.proc = proc
    head = gitops.head(env.ctx)
    now = store.now_ts()
    env.state = store.new_state(
        env.issue, proc.revision, proc.step_ids, head,
        repo=env.repo, mode=env.mode, plugin_version=_plugin_version(env.plugin_root),
        procedure=_procedure_ref(proc, rel, pcommit),
        github=dict({"summary_comment_id": None, "engine_comment_ids": [],
                     "last_seen_comment_id": github.comment_watermark(data), "pr_number": None, "pr_url": None},
                    **({"is_private": _read_is_private(env)} if env.stage >= 3 else {})),
        **({"developer_started": False} if env.stage >= 3 else {}),
        **({"base_branch": base_branch, "draft": env.start.draft} if env.start else {}),
        **({"base_branch": base_branch, "draft": env.base_plan["draft"],                 # 1.5.11 S: a person's stack
            "base_pr": basepr.record(env.base_plan, base_sha, default)} if env.base_plan else {}),
        **({"sprint": env.start.sprint} if env.start and env.start.sprint is not None else {}),
        **({"epic": env.start.epic} if env.start and env.start.epic is not None else {}),
        **({"overrides": overrides} if overrides is not None else {}),
        totals={"attempts": 0, "cost_usd": 0.0, "leader_calls": 0, "warnings": 0},
        stop=None, created_at=now, updated_at=now, **env.ctx.state_fields())
    if copied:
        env.state["prepared"] = _prepared_hashes(env, copied)       # 1.1.6 (F8): what _refresh_prepared compares
    env.save()
    env.log(codes.LogEvent.ISSUE_START.value,
            data=dict({"base_sha": base_sha, "base_branch": base_branch, "branch": branch, "worktree": env.ctx.work_tree,
                       "copied": copied}, **({"templates_unusable": unusable} if unusable else {}),
                      **({"base_pr": env.base_plan["number"], "depth": env.base_plan["depth"],
                          "draft": env.base_plan["draft"]} if env.base_plan else {})))
    if env.start is not None:
        env.log(codes.LogEvent.SPRINT_MEMBER.value, data=dict({"tracker": env.start.sprint, "base_sha": base_sha,
                                                               "base_branch": base_branch, "draft": env.start.draft},
                                                              **({"epic": env.start.epic} if env.start.epic else {})))
    env.log(codes.LogEvent.PROCEDURE_WRITTEN.value,
            data=_written(env, codes.ProcedureSource.START.value, revision=proc.revision, origin=proc.origin,
                          commit=pcommit))
    env.log(codes.LogEvent.COMMIT.value, data={"sha": pcommit, "paths": [rel]})
    if env.stage >= codes.STAGE4:
        _restart_labels(env, proc)
    env.issue_md = github.build_issue_md(env.gh, data, [], **_issue_md_kw(env))
    say(f"worktree {env.ctx.work_tree}, branch {branch}, base {base_branch}@{base_sha[:12]}")


EPIC_CHILD_NOTICE = "epic-child"
"""Readiness T1 P3: `data.kind` of the warning log line an attended run of a child writes (status shows it)."""


class EpicRoute(Exception):
    """1.1.0 E4: the Issue is an epic and `features.epics` is on — run_issue hands it to the epic supervisor (epic.py)
    with the parent's Issue lock it holds. `data` = the parent as github.read_issue gave it."""

    def __init__(self, data):
        self.data = data
        super().__init__("epic")


def _epic_route(env, data):
    """1.1.0 E4: an epic with `features.epics` on goes to the epic supervisor (epic.md §4.3). A parent that has a
    single-Issue engine record (state.json — it was developed before it became an epic) is refused: its run is not
    the children's."""
    if env.state is not None:
        raise Refused(f"the Issue is an epic ({github.EPIC_LABEL}) and has a single-Issue engine run (state.json) — "
                      f"finish or roll it back (/gld rollback {env.issue}) before its children run as an epic",
                      SR.UNSUPPORTED_EPIC.value)
    raise EpicRoute(data)


def _child_rule(env, data, parent):
    """1.1.0 E4 (epic.md §4.5 end): a human's `/gld dev <child>` (no start input, no engine record) with the switch on
    starts only when the child's dependencies leave it on the default branch; a child that needs a stack or waits is
    refused (exit 4, no code) naming `/gld dev <parent>`. The epic supervisor's and a sprint's children are theirs."""
    try:
        ok, text = epicmod.child_rule(env.gh, env.units.epic or epicmod.default_units(None), env.paths.engine_home, env.repo, env.issue,
                                      parent, env.default_branch or _default_branch(env))
    except (github.GhError, epicgraph.EpicGraphError) as e:
        raise Refused(f"#{env.issue} is a child of epic #{parent} and its siblings could not be read: {e}"[:800]) \
            from None
    if not ok:
        raise Refused(f"{text}")
    return text


def _epic_guard(env, data):
    """Readiness T1 P3 → 1.1.0 E1 (stage >= 4, dev and resume, AFTER the settings are loaded: env.config is the base
    commit's, so a repository's `features.epics` counts). An epic (`guild:children`): switch off (features.py) → refused
    `unsupported-epic`, its children are developed one by one; switch on → `_epic_route`. A child (`guild:child`) runs
    as a single Issue; an attended run says so once, with the parent's number and state (status shows the notice).
    Unattended: no word."""
    config = getattr(env, "config", None)
    if github.has_label(data, github.EPIC_LABEL):
        if getattr(env, "base_pr", None) is not None:              # 1.5.11 S
            raise Refused(f"--base {env.base_pr}: #{env.issue} is an epic ({github.EPIC_LABEL}) — a stack is made "
                          "of single Issues; its children stack on one another under /gld dev <parent>")
        if not featuresmod.enabled(config, "epics"):
            raise Refused(f"the Issue is an epic ({github.EPIC_LABEL}) — {featuresmod.off_reason(config, 'epics')}: "
                          "develop its children one by one (/gld dev <child>)", SR.UNSUPPORTED_EPIC.value)
        _epic_route(env, data)
        return
    if epicmod.has_record(env.paths.engine_home, env.repo, env.issue):
        raise Refused(f"#{env.issue} has an epic record (epic.json) but is no epic now (no {github.EPIC_LABEL}) — put the "
                      "label back to run its children, or remove the record")
    if not github.has_label(data, github.CHILD_LABEL):
        return
    parent = github.parent_issue(data.get("body"))
    if featuresmod.enabled(config, "epics") and parent is not None and env.state is None and env.start is None \
            and env.base_pr is None:                    # 1.5.11 S: a person's --base stacks instead of the refusal
        text = _child_rule(env, data, parent)
        if env.mode == codes.RunMode.ATTENDED.value:
            env.say(f"notice: {text}")
            env.log(codes.LogEvent.WARNING.value, note=text[:1000], data={"kind": EPIC_CHILD_NOTICE, "parent": parent,
                                                                          "parent_state": None})
        return
    if env.mode != codes.RunMode.ATTENDED.value:
        return
    state = None
    if parent is not None:
        try:
            state = github.issue_state(env.gh, parent)
        except github.GhError as e:
            env.log(codes.LogEvent.WARNING.value, note=f"parent #{parent} not read: {e}"[:500])
    where = f"epic #{parent} ({(state or 'state unknown').lower()})" if parent else "an epic (no `Parent Issue:` line)"
    why = featuresmod.off_reason(config, "epics")
    note = (f"#{env.issue} is a child of {where} — " + (f"{why}: it runs as a single Issue, the order of its siblings "
                                                         "is not checked" if why else "it runs as a single Issue"))
    env.say(f"notice: {note}")
    env.log(codes.LogEvent.WARNING.value, note=note, data={"kind": EPIC_CHILD_NOTICE, "parent": parent,
                                                           "parent_state": state})


def _closing_pr_guard(env):
    """Readiness T1 P2 (user decision 2 B; stage >= 4, a new Issue only — there is no engine record of it here): an
    open pull request on ANY branch that closes the Issue (another edition's, a human's, a lost run's) means the work
    exists already — the engine does not start a second one. Attended: the refusal names the pull requests. Unattended
    (a sprint member too): the same refusal is the human stop — exit 4, a needs_human log line with the code.
    GitHub not answering is a refusal too (fail-closed), without a code."""
    try:
        prs = github.open_closing_prs(env.gh, env.issue)
    except github.GhError as e:
        raise Refused(f"cannot tell whether an open pull request closes the Issue: {e}") from None
    if prs:
        listed = ", ".join(f"#{p['number']} ({p['head']})" for p in prs)
        raise Refused(f"open pull request {listed} already closes this Issue and this machine has no engine record "
                      "of it — review and merge or close it first; the engine does not start a second one",
                      SR.OPEN_CLOSING_PR.value)


def _proposal_guard(data):
    """1.4.0 G1 GP6 (design v140/g1-goal-watch-design.md §2.3): `guild:proposal` on the Issue = work the engine proposed
    (evolve issues) that no person adopted yet — a new start is refused (exit 4, no stop: nothing ran). A person adopts
    it by taking the label off; from then on it is an ordinary Issue. A repository without such issues runs as before."""
    if github.has_label(data, github.PROPOSAL_LABEL):
        raise Refused(f"the Issue carries {github.PROPOSAL_LABEL} — a proposal of the engine nobody adopted yet: take "
                      "the label off to adopt it, then start it")


def _done_label_guard(env, data):
    """Readiness T1 R4-12 (stage >= 4, a new Issue only): `guild:done` on an OPEN Issue that has no engine record here and
    that no open pull request closes (_closing_pr_guard ran first) — whether the work is finished is unknown, so a
    human decides (`done-unconfirmed`). A closed Issue never gets here (refused as not open, like before)."""
    if github.has_label(data, github.DONE_LABEL):
        raise Refused(f"the Issue carries {github.DONE_LABEL} but is open, this machine has no engine record of it and "
                      "no open pull request closes it — whether it is finished is unknown: close it when it is done, "
                      f"or remove {github.DONE_LABEL} to develop it again", SR.DONE_UNCONFIRMED.value)


def _restart_labels(env, proc):
    """Readiness T1 R4-12 (stage >= 4, right after the state of a NEW Issue exists): this edition's stage labels that
    an earlier run left (`guild:analyze` … `guild:qa`, a step id of the start procedure, of a usable template or of the
    catalog) are taken off — the Issue starts from analyze and the engine labels it again by its own rule (_publish).
    Other `guild:` labels (followup, child, …) are a human's and stay; `guild:needs-human` is _needs_human_label's.
    A failed removal is a warning."""
    ids = set(defaults.STABLE_STAGE_LABELS) | set(proc.step_ids)
    for raw in ((getattr(env, "_templates", None) or ({}, []))[0] or {}).values():
        ids |= {s["id"] for s in raw.get("steps", ()) if isinstance(s, dict) and isinstance(s.get("id"), str)}
    try:
        catalog = env.catalog if env.stage >= 3 else None
    except catalogmod.CatalogError:
        catalog = None
    ids |= {k for k in (catalog or {}) if isinstance(k, str)}
    names = {(defaults.LABEL_PREFIX + i).lower() for i in ids} - {github.NEEDS_HUMAN_LABEL.lower()}
    stale = [n for n in (env.issue_data or {}).get("labels") or () if n.strip().lower() in names]
    if not stale:
        return
    env.say(f"no engine record of this Issue here: starting from analyze — earlier stage label(s) {', '.join(stale)} "
            "taken off")
    for name in stale:
        try:
            env.units.github.remove_label(env.gh, env.issue, name)
        except (github.GhError, ValueError, outbound.ScanError) as e:
            env.log(codes.LogEvent.WARNING.value, note=f"label {name} not removed: {e}"[:500])
            continue
        env.log(codes.LogEvent.LABEL.value, data={"name": name, "on": False, "restart": True})


def _base_pr_problem(base_pr, start, epic_run, answer, stage):
    """1.5.11 S: why `dev --base` cannot go with the rest of this run, or None."""
    if stage < codes.STAGE4:
        return "--base exists from stage 4"
    if isinstance(base_pr, bool) or not isinstance(base_pr, int) or base_pr < 1:
        return f"--base takes a pull request number, not {base_pr!r}"
    if start is not None or epic_run is not None:
        return "--base is a person's stack — a sprint's or an epic's member gets its base from its supervisor"
    if answer is not None:
        return "--base goes with dev only (a resume keeps the recorded base)"
    return None


def _start_base(env, checkout, default):
    """(base branch = the PR base, base sha). A human's dev (1.0.4): the default branch as the remote has it — fetched
    from the push URL of origin into refs/remotes/origin/<default> now (as the sprint supervisor does, H6), never
    the local branch (word_app #1965 started 30 s after #2048 merged, on a local main that had not pulled it); a
    failed fetch refuses the start (fail-closed). A sprint member (stage 4, H6): the start input — the default
    branch or a member's branch, at a commit the supervisor has fetched. 1.5.11 S, a person's `dev --base P`
    (basepr.plan): the head branch of the open pull request P as origin has it — fetched now like the default branch —,
    after every check of the plan (nothing is made before)."""
    if env.base_pr is not None:
        try:
            env.base_plan = basepr.plan(env.gh, env.repo, env.issue, env.base_pr, default)
        except basepr.Refusal as e:
            raise Refused(f"--base {env.base_pr}: {e}"[:900]) from None
        branch = env.base_plan["branch"]
        try:
            mctx = gitops.main_context(checkout, base_env=env.environ)
            got = gitops.fetch_branches(mctx, [default, branch])
        except gitops.GitError as e:
            raise Refused(f"--base {env.base_pr}: cannot fetch {branch!r} (the head of pull request #{env.base_pr}) "
                          f"from origin: {e}"[:900]) from None
        sha = got[branch]
        if env.base_plan["head_sha"] and env.base_plan["head_sha"] != sha:
            env.say(f"--base {env.base_pr}: origin's {branch} is at {sha[:12]}, the pull request said "
                    f"{env.base_plan['head_sha'][:12]} — starting on what origin has")
        return branch, sha
    if env.start is None:
        try:
            mctx = gitops.main_context(checkout, base_env=env.environ)
            sha = gitops.fetch_branches(mctx, [default])[default]
        except gitops.GitError as e:
            raise Refused(f"cannot fetch the default branch {default!r} from origin to start from its tip: {e}"[:800]) \
                from None
        _local_ahead(env, checkout, default, sha)
        return default, sha
    branch, sha = env.start.base_branch, env.start.base_sha
    num = branch[len(BRANCH_PREFIX):] if branch.startswith(BRANCH_PREFIX) else ""
    if branch != default and (not num.isdigit() or int(num) == env.issue):
        raise Refused(f"the start base {branch!r} is neither the default branch nor another member's branch")
    try:
        got = _git_plain(checkout, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}", environ=env.environ)
    except gitops.GitError:
        got = None
    if got != sha:
        raise Refused(f"the start base {sha} is not a commit of {checkout}")
    return branch, sha


def _local_ahead(env, checkout, default, sha):
    """1.0.4: say so when the local default branch has commits the remote one has not — they are not in the base
    (the pull request's base is the remote branch); a local branch behind, equal or absent says nothing."""
    try:
        local = _git_plain(checkout, "rev-parse", "--verify", "--quiet", f"refs/heads/{default}^{{commit}}",
                           environ=env.environ)
        n = int(_git_plain(checkout, "rev-list", "--count", f"{sha}..{local}", environ=env.environ) or 0)
    except (gitops.GitError, ValueError):
        return
    if n:
        env.say(f"the local {default} has {n} commit(s) origin's {default} has not — not in the base "
                f"{sha[:12]} (the remote branch is the base); push them first if this Issue needs them")


def _remote_free(env, mctx):
    """Stage 4 (H10): a new Issue starts only when its branch is not on the remote and has no open pull request —
    otherwise the push is refused (`remote-diverged`) after everything has been paid for."""
    if env.stage < codes.STAGE4:
        return
    try:
        sha = gitops.remote_branch_sha(mctx, mctx.branch)
        prs = github.open_prs(env.gh, mctx.branch)
    except (gitops.GitError, github.GhError) as e:
        raise Refused(f"cannot tell whether {mctx.branch} is on the remote: {e}") from None
    if sha is not None or prs:
        raise Refused(f"{mctx.branch} is already on the remote"
                      + (f" (pull request {prs[0]} is open)" if prs else "")
                      + " without engine state on this machine — remove it first")


def _refs_kw(env):
    """Stage 4 (H20): Issue references are read with the engine stage (issuerefs)."""
    return {"stage": env.stage} if env.stage >= codes.STAGE4 else {}


def _issue_md_kw(env):
    """build_issue_md's keywords: _refs_kw, and from stage 4 (1.1.6 F1) `stacked_on` = D when the Issue's base branch is
    gld/<D> (a stacked sprint / epic member) — the analysis then counts #D as met instead of an open prerequisite."""
    kw = _refs_kw(env)
    base = getattr(env, "base_branch", None) or ""
    if env.stage >= codes.STAGE4 and base.startswith(BRANCH_PREFIX) and base[len(BRANCH_PREFIX):].isdigit():
        kw["stacked_on"] = int(base[len(BRANCH_PREFIX):])
        return kw
    # 1.5.11 S: a person's `--base P` — P's work (and the Issues it closes) is in this Issue's base, so a dependency on
    # it is met although P is open; the start reads it from the plan, a later read from state.base_pr
    bp = ((getattr(env, "state", None) or {}).get("base_pr") or getattr(env, "base_plan", None))
    if env.stage >= codes.STAGE4 and isinstance(bp, dict) and bp.get("number") and not bp.get("merged_at"):
        kw["stacked_pr"] = {"number": bp["number"], "branch": bp.get("branch"), "closes": list(bp.get("closes") or [])}
    return kw


def _written(env, source, **data):
    """`procedure-written` data: from stage 3 with data.source (TX3)."""
    return dict(data, source=source) if env.stage >= 3 else data


def _unfinished(st):
    """A recorded stop, or a step that is neither done nor skipped."""
    return bool(st.get("stop")) or any(s.get("status") not in (codes.StepStatus.DONE.value, codes.StepStatus.SKIPPED.value)
                                       for s in st.get("steps") or ())


def _closed_guard(env, data):
    """RB2 (rollback-cleanups §1.2): a resume does not bring back what a human closed — an unfinished run of an Issue
    closed by hand (not by the engine's close-as-decided) or of a recorded PR closed without merge is refused.
    Not at the 1.0.4 (D4) `issue-closed` stop: its answers are the way out of exactly this case — rerun (the check
    before the step stops again at once while the Issue is closed, nothing runs) or escalate (stops for good); the
    PR is still guarded before a push (_run_pr) and a review round."""
    st = env.state
    if not _unfinished(st) or (st.get("stop") or {}).get("reason") == SR.ISSUE_CLOSED.value:
        return
    if data.get("state") != "OPEN" and not st.get("closed"):
        raise Refused(f"issue #{env.issue} is closed — reopen it to continue, or /gld rollback {env.issue} (a resume "
                      "does not bring back what a human closed)")
    _closed_pr_guard(env)


def _closed_pr_guard(env):
    """RB2: refused when the PR this run recorded was closed without merge (a PATCH would "update" a closed PR and
    pass the step). GitHub not saying is no refusal — the run goes on as before (a warning in the log)."""
    number = (env.state.get("github") or {}).get("pr_number")
    if env.stage < 3 or not number:
        return
    try:
        got = env.units.github.pr_state(env.gh, number)
    except github.GhError as e:
        env.log(codes.LogEvent.WARNING.value, note=f"the state of PR #{number} was not read: {e}"[:500])
        return
    if got == "closed":
        raise Refused(f"PR #{number} was closed without merge — reopen the PR to continue, or /gld rollback "
                      f"{env.issue} (a resume does not update a closed PR)")


def _recorded_linked(env):
    """1.5.1 D2-C: a state an engine before 1.5.1 started from a linked worktree (git.main_checkout) would stop again at
    its next role's render — refuse the resume with the way out. A recorded checkout git cannot read says nothing."""
    try:
        linked = _linked_main(env.ctx.main_checkout, env.environ)
    except (gitops.GitError, OSError, subprocess.TimeoutExpired):
        return
    if linked is not None:
        raise Refused(f"this Issue was started from {env.ctx.main_checkout}, {linked}: its role sessions cannot run "
                      f"there — /gld rollback {env.issue}, then start it again from the main checkout")


def _restore_worktree(env):
    """1.5.9 W6: the Issue worktree the engine removed after its PR ended (merged / closed — `worktree-cleanup`) is
    re-made from its branch before the pins are checked, so a reopened PR's review round or a resume continues."""
    try:
        made = gitops.restore_issue_worktree(env.ctx)
    except gitops.GitError as e:
        raise Refused(f"the Issue worktree {env.ctx.work_tree} was removed after its PR ended and cannot be re-made "
                      f"({e}) — `git worktree add {env.ctx.work_tree} {env.ctx.branch}` by hand, then run again"[:900]) from None
    if made:
        env.say(f"the Issue worktree {env.ctx.work_tree} was removed after its PR ended — re-made from "
                f"{env.ctx.branch}")


def _reopen(env):
    env.say(f"continue Issue {env.repo}#{env.issue} (existing state)")
    st = env.state
    if st.get("repo") not in (None, env.repo):
        raise Refused(f"state.json belongs to {st.get('repo')}, not {env.repo}")
    env.mode = st.get("mode") or env.mode
    ok, msg = env.units.self_check(env)
    if not ok:
        raise Refused(msg, SR.SELF_CHECK_FAILED.value)
    ok, why = canary.check_hook_script(env.plugin_root)
    if not ok:
        raise Refused(f"PreToolUse gate check failed (S9): {why}", SR.SELF_CHECK_FAILED.value)
    env.ctx = gitops.GitContext.from_state(st, base_env=env.environ)
    _recorded_linked(env)
    _restore_worktree(env)
    gitops.verify_pins(env.ctx)
    env.config = _load_config(env.ctx, env.ctx.base_sha, env.units.repoconfig, _env_catalog(env))
    _browser_ready(env)
    if isinstance(st.get("overrides"), dict):                    # 1.4.0 P4: the blob the Issue started with
        _overrides(env, env.ctx, st["overrides"]["commit"], recorded=st["overrides"])
    pinfo = st.get("procedure") or {}
    text = _blob_text(env.ctx, pinfo["commit"], pinfo["path"]) if pinfo.get("commit") else None
    if text is None:
        raise Refused("the engine's procedure.yaml commit is missing")
    env.proc = env.units.procedure.parse_procedure(text, commands=env.run_names, stage=env.stage)
    if env.proc.revision != st["revision"] or env.proc.step_ids != [s["id"] for s in st["steps"]]:
        raise Refused("state.json does not follow the committed procedure.yaml")
    env.gh = env.units.make_gh(env.repo, env.environ, env.plugin_root)
    _watch_gh_retries(env)
    data = github.read_issue(env.gh, env.issue)
    _closed_guard(env, data)
    if env.stage >= codes.STAGE4:
        _epic_guard(env, data)
    env.issue_data = data
    env.base_branch = st.get("base_branch") or _default_branch(env)      # stage 4 (H6): a sprint member's is recorded
    env.issue_md = github.build_issue_md(env.gh, data, env.gstate.get("engine_comment_ids") or [], **_issue_md_kw(env))
    events = lifecycle.recover_crashed(st)
    if events:
        env.log_events(events)
        env.save()
    env.local_commits = _absorb_local(env)                        # 1.5.7 Q2: before the base is re-pinned
    _refresh_base(env)
    if _refresh_prepared(env, "resume"):                          # 1.1.6 (F8)
        env.save()


def _stacked(env):
    """1.5.11 S: the Issue is built on another branch than the default one — a sprint's or an epic's member on gld/<D>,
    or a person's `--base` stack (state.base_pr, whatever its branch is called). The one test of "the base is not the
    default branch" (_base_tips, _settings_after_base) — never the gld/ prefix alone."""
    st = getattr(env, "state", None) or {}
    return bool(st.get("base_pr")) or bool(env.base_branch and env.base_branch.startswith(BRANCH_PREFIX))


def _base_tips(env):
    """1.0.4 P1: the refs whose commits are base, not this Issue's: the base branch (the PR base) — local and
    remote-tracking — and, for a stacked Issue (_stacked: base gld/<D>, or 1.5.11 S a person's `--base` branch), the
    default branch too (`sprint sync` merges it into the stacked PRs after the lower one was squashed)."""
    names = [env.base_branch] if env.base_branch else []
    if env.base_branch and _stacked(env):
        if env.default_branch is None:
            try:
                env.default_branch = _default_branch(env)
            except (Refused, github.GhError) as e:
                env.default_branch = ""
                env.log(codes.LogEvent.WARNING.value, note=f"default branch not read for the effective base: {e}"[:500])
        if env.default_branch and env.default_branch not in names:
            names.append(env.default_branch)
    pr_branch = ((getattr(env, "state", None) or {}).get("base_pr") or {}).get("branch")
    if pr_branch and pr_branch not in names:          # 1.5.11 S: P merged, base_branch moved to the default branch
        names.append(pr_branch)
    out = []
    for b in names:
        out += [f"refs/heads/{b}", f"refs/remotes/origin/{b}"]
    return out


def _refresh_base(env):
    """1.0.4 P1: re-pin the effective base after the base branch was merged into the Issue branch (GitHub "Update
    branch", `sprint sync`, a local merge) — the merged commits are base, not this Issue's change, for every
    comparison with the base (control files, INV2 of the gate and verify-gate — a test that came from the base
    branch is protected like any base test —, scope, verification-frozen, close keywords, irreversible paths,
    the review diff, the leader's input). state.json keeps the recorded `base_sha`; the effective one is
    `effective_base`. Stage 3 on (the PR flow). Read-only on git; a failure keeps the current base (logged).
    Returns True when the base moved."""
    if env.stage < 3 or env.ctx is None or env.state is None:
        return False
    try:
        head = gitops.head(env.ctx)
        got = gitops.effective_base(env.ctx, _base_tips(env), head)
    except gitops.UnsafePath:
        raise
    except gitops.GitError as e:
        env.log(codes.LogEvent.WARNING.value, note=f"effective base not re-pinned: {e}"[:500])
        return False
    if got is None:
        return False
    sha, ref = got
    was = env.ctx.base_sha
    env.ctx.base_sha = sha
    env.state["effective_base"] = sha
    env.log(codes.LogEvent.BASE_MOVED.value, data={"from": was, "to": sha, "ref": ref, "head": head,
                                                     "recorded": env.ctx.recorded_base})
    env.say(f"effective base {was[:12]} → {sha[:12]} ({ref} was merged into the Issue branch)")
    env.save()
    return True


# --- stops and publishing ---------------------------------------------------------------------

def _watch_gh_retries(env):
    """1.4.3: every GitHub hiccup the engine's gh tries again (github.Gh.call / the create functions) is a warning
    line {kind: gh-retry, call, attempt, error, wait_s} in log.jsonl and a line in engine.log — a stop that is left
    after the tries says how many in its note and data (github.failure_data)."""
    def note(rec):
        msg = (f"GitHub hiccup: gh {rec['call']} — try {rec['attempt']} answered {rec['error'][:120]}; "
               f"again in {rec['wait_s']}s")
        env.say(msg)
        if getattr(env, "state", None) is not None:
            env.log(codes.LogEvent.WARNING.value, note=msg[:1000], data={"kind": "gh-retry", **rec})
    if env.gh is not None and hasattr(env.gh, "on_retry"):
        env.gh.on_retry = note


def issue_stop(env, reason, step_id=None, note=None, data=None, detail=None, cap=None):
    """A stop recorded between steps (step statuses untouched). `data` goes to the stop log line;
    `detail` (stage ≥ 4, H8) = the codes.STOP_DETAILS value of an infra stop; `cap` (1.1.11) = the
    statemachine.LIMIT_KEYS key of an absolute-limit stop (state.stop.cap)."""
    stop = statemachine.stop_record(env.state, step_id, reason, env.stage, note=note or None, detail=detail)
    if cap is not None:
        stop["cap"] = cap
    env.state["stop"] = stop
    env.log(codes.LogEvent.STOP.value, step=step_id, attempt=stop["attempt"], to=stop["status"], code=reason,
            note=note or None, data=data)
    env.save()


def _engine_comment(env, cid):
    ids = env.gstate.setdefault("engine_comment_ids", [])
    if cid not in ids:
        ids.append(cid)


def _known_comments(env):
    """1.2.0 H2-R2: the comment ids this Issue's engine recorded as its own — a marker comment POST first takes a
    landed copy of its exact text that is not one of these (github._post_comment: died after the POST, before the id
    was kept), and still writes a new one when the same text was recorded before (an earlier stop)."""
    return list(env.gstate.get("engine_comment_ids") or ())


def _done_gate_discoveries(env, key="discoveries"):
    """The engine-numbered discoveries (D1…Dn) of the latest done-gate call — its
    in/leader-input.json `done_gate.discoveries` (the numbering lives in leader.py), or None. 1.2.0 L8: `key`
    "open_findings" — its open review findings (O1…On)."""
    disc = (_done_gate_record(env, "input") or {}).get(key)
    return disc if isinstance(disc, list) else None


def _done_gate_record(env, which):
    """The latest done-gate attempt's record — "input": its in/leader-input.json `done_gate` object, "result": its
    result.json (the leader's answer: ac_verdicts …) — or None (no attempt, a file that cannot be read). 1.5.8 A: shared
    by _done_gate_discoveries and the done-approval-reuse basis."""
    st = next((s for s in env.proc.steps if s.kind == CHECK and s.name == codes.CheckKind.DONE_GATE.value), None)
    n = _sstate(env, st.id).get("latest_attempt") if st is not None else None
    if not n:
        return None
    path = os.path.join(env.paths.in_dir(st.id, n), codes.InFile.LEADER_INPUT.value) if which == "input" \
        else env.paths.attempt_file(st.id, n, "result.json")
    try:
        raw = fsafe.read_bytes(path, root=store._root(env.paths), max_bytes=store.MAX_RECORD_BYTES)
        got = json.loads(raw.decode("utf-8"))
        got = got.get("done_gate") if which == "input" else got
    except (FileNotFoundError, ValueError, UnicodeDecodeError, AttributeError):
        return None
    return got if isinstance(got, dict) else None


def _read_is_private(env):
    """E21: GitHub's isPrivate, read once at Issue start; None (unknown = public) when it cannot be read."""
    try:
        return bool(env.units.github.repo_is_private(env.gh))
    except (github.GhError, outbound.ScanError):
        return None


def _public_repo(env):
    """D27: False only when GitHub says the repository is private; None (unknown → treated as
    public, fail-closed) when it cannot be read. Asked once per engine run, only when needed.
    Stage 3: the fact recorded at Issue start (state.github.is_private)."""
    if env.stage >= 3:
        private = env.gstate.get("is_private")
        return None if private is None else not private
    if not hasattr(env, "public_repo"):
        try:
            env.public_repo = not github.repo_is_private(env.gh)
        except (github.GhError, outbound.ScanError):
            env.public_repo = None
    return env.public_repo


def _leader_notes(env):
    """{prbody.leader_note_key(call): note} of state.leader_calls — the note of each answered call's last
    session (result.json of runs/<check step>/<n>/ or leader/<n>/), for the PR decision list. The key
    names the situation (VW4 E3: a check call's k is counted per check step). Read live from the state
    of any engine (leader_calls always had kind, situation, k, sessions); a result that cannot be read
    leaves that call without a note."""
    out = {}
    for c in env.state.get("leader_calls") or ():
        sessions = c.get("sessions") or []
        if not sessions or not c.get("answer"):
            continue
        if c.get("kind") == CHECK:
            st = next((s for s in env.proc.steps if s.kind == CHECK and s.name == c.get("situation")), None)
            if st is None:
                continue
            path = env.paths.attempt_file(st.id, sessions[-1], "result.json")
        else:
            path = os.path.join(env.paths.leader_dir(sessions[-1]), "result.json")
        try:
            raw = fsafe.read_bytes(path, root=store._root(env.paths), max_bytes=store.MAX_RECORD_BYTES)
            note = json.loads(raw.decode("utf-8")).get("note")
        except (FileNotFoundError, ValueError, UnicodeDecodeError, AttributeError):
            continue
        if isinstance(note, str):
            out[prbodymod.leader_note_key(c)] = note
    return out


def _summary_body(env):
    """The summary comment: github.summary_text (with its leader decision lines) + from stage 2
    the waiting / recommendation / failure lines and the withheld security count (prbody, V11)."""
    text = github.summary_text(env.state)
    if env.stage < 2:
        return text
    count = prbodymod.security_discovery_count(_done_gate_discoveries(env))
    s3_count = count if env.stage >= 3 else 0          # stage 3: summary_stage3_lines carries it (E21)
    count = 0 if env.stage >= 3 else count
    extra = prbodymod.summary_leader_lines(dict(env.state, leader_calls=[]), count,
                                           _public_repo(env) if count else None)
    if extra:
        text += "\nleader:\n" + "\n".join(extra) + "\n"
    if env.stage >= 3:
        more = env.units.prbody.summary_stage3_lines(env.state, s3_count)
        if more:
            text += "\n" + "\n".join(more) + "\n"
    return text


def _publish(env, step_id):
    """Stage label + summary comment (§4.3). GhError → caller stops."""
    github.set_stage_label(env.gh, env.issue, step_id, stage_ids=env.proc.step_ids)
    _label_irreversible(env)
    cid = github.upsert_summary(env.gh, env.issue, env.gstate.get("summary_comment_id"),
                                _summary_body(env), known=_known_comments(env))
    if env.gstate.get("summary_comment_id") != cid:
        env.gstate["summary_comment_id"] = cid
        _engine_comment(env, cid)
        env.log(codes.LogEvent.COMMENT.value, data={"id": cid, "kind": "summary"})


def _settings_after_base(env):
    """1.5.1 SW-B1 (word_app #2149): {"base", "branch", "tip", "switches"} — the feature switches enabled in the default
    branch's latest settings (its remote-tracking ref as this machine last fetched it, else the local branch) and not in
    the settings this Issue reads (env.config, its base commit's — by design for the whole run) —, or None (none, or
    nothing readable: a display fact, never a gate)."""
    ctx = getattr(env, "ctx", None)
    if ctx is None or getattr(env, "config", None) is None:
        return None
    branch = env.default_branch or (env.base_branch if env.base_branch and not _stacked(env) else None)
    try:
        branch = branch or (_default_branch(env) if env.gh is not None else None)
    except (Refused, github.GhError):
        branch = None
    if not branch:
        return None
    for ref in (f"refs/remotes/origin/{branch}", f"refs/heads/{branch}"):
        try:
            tip = gitops.git(ctx, "rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}").strip()
            text = _blob_text(ctx, tip, repoconfig.CONFIG_PATH) if tip else None
        except (gitops.GitError, UnicodeDecodeError):
            continue
        if text is None:
            continue
        try:
            raw = json.loads(text)
        except ValueError:
            return None
        names = featuresmod.after_base(env.config, raw if isinstance(raw, dict) else None)
        return {"base": ctx.base_sha, "branch": branch, "tip": tip, "switches": names} if names else None
    return None


def _stopped(env):
    stop = env.state["stop"]
    env.say(f"stopped: {stop['status']} — {stop['reason']} at {stop.get('step')}")
    settings = _settings_after_base(env)
    if settings:                                       # 1.5.1 SW-B1
        env.say("settings: " + featuresmod.after_base_note(env.issue, settings))
    q = lifecycle.pending_question(env.state, env.stage, lifecycle.soft_budget_answered(env.paths, env.state),
                                   env.proc)
    posted = any(l.get("event") == codes.LogEvent.COMMENT.value
                 and (l.get("data") or {}).get("stop_at") == stop.get("at") for l in store.read_log(env.paths))
    if env.gh is not None and not posted:
        body = lifecycle.stop_comment(env.issue, stop, q,       # 1.2.0 H1: the answers line = q's allowed answers
                                      **({"request": env.state["human_evidence"]}          # 1.3.0 E2: a run request
                                         if stop["reason"] == SR.HUMAN_EVIDENCE.value and env.state.get("human_evidence")
                                         else {}),
                                      **({"settings": settings} if settings else {}))     # 1.5.1 SW-B1
        try:
            cid = github.post_comment(env.gh, env.issue, body, marker="needs-human", known=_known_comments(env))
            _engine_comment(env, cid)
            env.log(codes.LogEvent.COMMENT.value, data={"id": cid, "kind": "needs-human", "stop_at": stop.get("at")})
            _publish(env, stop.get("step") or env.proc.step_ids[0])
        except (github.GhError, outbound.ScanError, outbound.SecretDetected) as e:
            env.log(codes.LogEvent.WARNING.value, note=f"stop comment not posted: {e}")
        env.save()
    if codes.waits_for_person(stop):                    # 1.5.7 P5: a stop of WAITING_STOPS asks nobody
        _needs_human_label(env, True)
        _record_incident(env)
    return EXIT_NEEDS_LEADER if stop["status"] == codes.StepStatus.NEEDS_LEADER.value else EXIT_NEEDS_HUMAN


def _record_incident(env, refused=None):
    """Readiness R1: an engine-caused (or suspected) needs_human stop leaves an incident bundle under
    <engine home>/incidents/ (incidents.record_stop decides, the same stop twice counts once). It never changes the
    stop or the exit code: a failure is one line in engine.log."""
    try:
        sl = env.units.incidents.record_stop(env.paths, env.state, plugin_root=env.plugin_root, environ=env.environ,
                                             refused=refused)
        if sl:
            env.incident_slug = sl                     # 1.2.0 EV2: the digest line names it
            env.say(f"engine incident recorded: {sl}")
    except Exception as e:  # noqa: BLE001 — the record of a stop must never become a second failure
        try:
            env.out.write(f"engine incident not recorded: {type(e).__name__}: {e}\n"[:1000])
        except Exception:  # noqa: BLE001
            pass


def _record_digest(env, rc):
    """1.2.0 EV2: a run that finished (exit 0) or stopped (10 / 11) leaves one line in records/<o>/<r>/digest.jsonl
    (digest.record_issue — the same stop twice is one line). Like the incident record it never changes the result:
    a failure is one line in engine.log."""
    if rc not in (EXIT_OK, EXIT_NEEDS_HUMAN, EXIT_NEEDS_LEADER) or env is None or not env.state:
        return
    try:
        kn = _knowledge_uses(env)                     # 1.3.0 K1: None (off) — the line of before
        digestmod.record_issue(env.paths, env.state, incident=getattr(env, "incident_slug", None),
                               **({"knowledge": kn} if kn is not None else {}))
    except Exception as e:  # noqa: BLE001 — the ledger must never become a second failure
        try:
            env.out.write(f"digest line not recorded: {type(e).__name__}: {e}\n"[:1000])
        except Exception:  # noqa: BLE001
            pass


def _record_knowledge(env, rc):
    """1.3.0 K1 (design §3.1, decision K-2: no switch — local files only, as the digest): a run that finished or
    stopped (exit 0 / 10 / 11) collects its Issue into records/<o>/<r>/knowledge/ (knowingest.ingest_issue — the
    analysis at the branch's last head when it reads; the same Issue state again collects nothing). Never changes the
    result: a failure is one line in engine.log."""
    if rc not in (EXIT_OK, EXIT_NEEDS_HUMAN, EXIT_NEEDS_LEADER) or env is None or not env.state:
        return
    try:
        analysis = None
        head = env.state.get("last_head")
        if env.ctx is not None and head:
            got = gitops.blob(env.ctx, head, f"{_specs(env.issue)}/analysis.md")
            if got and got[2] is not None and gitops.is_regular_mode(got[0]):
                analysis = got[2].decode("utf-8", errors="replace")
        home, repo = env.paths.engine_home, env.paths.repo
        sync = knowledgemod.read_sync(home, repo)
        knowingest.ingest_issue(home, repo, env.issue, sync=sync, analysis=analysis)
        if _knowledge_on(env):                         # 1.3.0 K1-8: what the sessions were given and opened
            knowingest.count_uses(home, repo, knowingest.issue_uses(env.paths, env.state)[1], sync,
                                  usage=_knowledge_usage_on(env))            # 1.4.1 know ②
        with knowledgemod.locked(home, repo):
            fresh = knowledgemod.read_sync(home, repo)
            fresh.setdefault("issues", {})[str(env.issue)] = sync["issues"].get(str(env.issue))
            fresh.setdefault("specs", {}).update(sync.get("specs") or {})
            fresh["uses"] = sorted(set(fresh.get("uses") or ()) | set(sync.get("uses") or ()))
            knowledgemod.write_sync(home, repo, fresh)
    except Exception as e:  # noqa: BLE001 — knowledge must never become a second failure
        try:
            env.out.write(f"knowledge not recorded: {type(e).__name__}: {e}\n"[:1000])
        except Exception:  # noqa: BLE001
            pass


def _knowledge_uses(env):
    """1.3.0 K1: the digest line's `knowledge` (knowingest.issue_uses) with features.knowledge in effect, else None. A
    failure reads as None — the line goes without it."""
    if not _knowledge_on(env):
        return None
    try:
        return knowingest.issue_uses(env.paths, env.state)[0]
    except Exception:  # noqa: BLE001
        return None


def _sync_knowledge(env):
    """1.3.0 K1 (design §3.1): at the engine's start, once the Issue's git context is known, the repository's knowledge
    store (when there is one) is held against the base line — knowingest.sync: merged Issues, gone anchors,
    supersedes, resolves, ⑥ again when it changed. Reading git only, outside every lock but the store's; a failure is
    one line in engine.log and nothing else."""
    try:
        home, repo = env.paths.engine_home, env.paths.repo
        if env.ctx is None or not knowledgemod.exists(home, repo):
            return
        knowingest.sync(home, repo, env.ctx.main_checkout)
    except Exception as e:  # noqa: BLE001 — knowledge must never stop an engine
        try:
            env.out.write(f"knowledge not synced: {type(e).__name__}: {e}\n"[:1000])
        except Exception:  # noqa: BLE001
            pass


def _needs_human_label(env, on):
    """Stage 4 (H9, §7.3): `guild:needs-human` is on the Issue exactly while it waits for a human, in both modes.
    A failed write is a warning — the stop itself is in state.json."""
    if env.stage < codes.STAGE4 or env.gh is None:
        return
    name = github.NEEDS_HUMAN_LABEL
    if not on and name not in ((env.issue_data or {}).get("labels") or ()):
        return
    try:
        if on:
            env.units.github.add_label(env.gh, env.issue, name)
        else:
            env.units.github.remove_label(env.gh, env.issue, name)
    except (github.GhError, outbound.ScanError, outbound.SecretDetected) as e:
        env.log(codes.LogEvent.WARNING.value, note=f"label {name} not {'set' if on else 'removed'}: {e}"[:500])
        return
    env.log(codes.LogEvent.LABEL.value, data={"name": name, "on": on})


def _pending_stop(env):
    """Stage 3: a stop that waits in state.json and not for the next step (V6, V9): recorded in this
    order before anything runs, so a crash or an answered stop never loses one. True when stopped."""
    if env.stage < 3 or env.state.get("closed"):
        return False
    asked = lifecycle.unapproved_irreversible(env.state)
    if asked:
        # E23: a human decides, the leader is never called (TI6)
        what = [{"category": d["category"], "step": d["step"], **({"code": d["code"]} if d["code"] else
                                                                  {"path": d["path"]})} for d in asked]
        issue_stop(env, SR.IRREVERSIBLE_CHANGE.value, asked[0]["step"], data={"irreversible": what},
                   note=("irreversible change: " + ", ".join(
                       f"{d['category']} {d['code'] or d['path']}" + (f" {d['path']}" if d["code"] and d["path"] else "")
                       + f" (step {d['step']})" for d in asked))[:1000])
        return True
    for situation in (SR.STEP_ADD_LIMIT.value, SR.STEP_REMOVAL_REQUEST.value):
        wait = lifecycle.pending_requests(env.state, situation)
        if wait:
            issue_stop(env, situation, wait[0]["from_step"],
                       note="requests: " + ", ".join(f"{q['op']} {q['step']} ({q['trigger']})" for q in wait),
                       data={"requests": [{"op": q["op"], "step": q["step"], "trigger": q["trigger"]} for q in wait]})
            return True
    return False


BASE_PR_MERGED_NOTICE = "base-pr-merged"
"""1.5.11 S: `data.kind` of the warning log line that says the base pull request of a person's stack merged."""


def _base_pr_watch(env, step_id):
    """1.5.11 S (basepr.look, stage 4, an Issue started with `dev --base P`, one GitHub read per step until P merged):
    P open → nothing. P merged into the default branch, or into the branch it targeted at the start (the head of the
    pull request under it, a chain merged top-down) → state.base_pr.merged_at / merged_into; when the Issue has no pull
    request yet it will target that branch (state.base_branch — P's branch may be gone; the stack block stays and says
    P merged, so `sprint sync --issue` still brings the default branch in and readies a draft); a pull request that
    exists keeps its base — GitHub's retarget or `sprint sync --issue` moves it. P closed without a merge, or merged
    into any other branch → the stop `base-pr-closed` for a person (level 3: the leader is never asked — the base of the work is the
    person's decision). GitHub not answering → infra-stop, like the Issue's own read. True when the Issue stopped."""
    bp = (env.state or {}).get("base_pr")
    if env.stage < codes.STAGE4 or not isinstance(bp, dict) or bp.get("merged_at"):
        return False
    n = bp["number"]
    default = bp.get("default") or env.default_branch or _default_branch(env)
    try:
        verdict, row = basepr.look(env.gh, n, default, bp.get("base"))
    except github.GhError as e:
        issue_stop(env, SR.INFRA_STOP.value, step_id, note=f"GitHub: the base pull request #{n}: {e}"[:500],
                   detail=OP_FAILED, data=github.failure_data(e))
        return True
    if verdict == basepr.OPEN:
        return False
    if verdict == basepr.MERGED:
        into = row["base"]
        bp["merged_at"] = row["merged_at"] or store.now_ts()
        bp["merged_into"] = into
        if not env.gstate.get("pr_number"):
            env.state["base_branch"] = env.base_branch = into
        note = (f"the base pull request #{n} ({bp['branch']}) was merged into {into} — "
                + (f"this Issue's pull request targets {into}" if not env.gstate.get("pr_number") else
                   f"pull request #{env.gstate['pr_number']} keeps its base until GitHub or `/gld sprint sync --issue "
                   f"{env.issue}` moves it"))
        env.log(codes.LogEvent.WARNING.value, step=step_id, note=note[:1000],
                data={"kind": BASE_PR_MERGED_NOTICE, "pr": n, "merge_sha": row["merge_sha"],
                      "base_branch": env.state.get("base_branch")})
        env.say(note)
        env.save()
        return False
    if row["state"] == basepr.MERGED:
        what = (f"merged into {row['base']}, neither {default} nor the branch it targeted at the start "
                f"({bp.get('base')}) — a merged pull request does not reopen: escalate (then /gld rollback {env.issue} "
                "and start it again on another base)")
    else:
        what = ("closed without a merge — this Issue is built on it: reopen it (and this Issue's pull request, if "
                f"GitHub closed it with the branch) and rerun, or escalate (then /gld rollback {env.issue} and start "
                "it again on another base)")
    issue_stop(env, SR.BASE_PR_CLOSED.value, step_id,
               note=f"the base pull request #{n} ({bp['branch']}) was {what}"[:1000],
               data={"base_pr": n, "state": row["state"], "base": row["base"]})
    return True


def _pre_step(env, step_id):
    """§7.4 checks at a step transition. True when the Issue stopped."""
    try:
        _publish(env, step_id)
        data = github.read_issue(env.gh, env.issue)
    except (github.GhError, outbound.ScanError) as e:
        issue_stop(env, SR.INFRA_STOP.value, step_id, note=f"GitHub: {e}"[:500], detail=OP_FAILED,
                   data=github.failure_data(e))
        return True
    except outbound.SecretDetected as e:
        issue_stop(env, SR.SECRET_DETECTED.value, step_id, note=str(e)[:500])
        return True
    if env.stage >= 3 and str(data.get("state") or "").upper() == "CLOSED":
        # 1.0.4 (D4): closed on GitHub while the engine ran — nothing more is done for it until a human reopens it
        # and answers rerun (this check runs again), or escalates
        env.issue_data = data
        issue_stop(env, SR.ISSUE_CLOSED.value, step_id,
                   note=f"the Issue was closed on GitHub ({data.get('stateReason') or 'no reason given'}) — reopen it "
                        "and rerun, or escalate"[:500])
        return True
    if _base_pr_watch(env, step_id):                       # 1.5.11 S: a person's stack — what its base did
        env.issue_data = data
        return True
    g = env.gstate
    new = github.new_collaborator_comments(data, g.get("engine_comment_ids") or [], g.get("last_seen_comment_id"))
    g["last_seen_comment_id"] = github.comment_watermark(data, g.get("last_seen_comment_id"))
    env.issue_data = data
    if new:
        env.issue_md = github.build_issue_md(env.gh, data, g.get("engine_comment_ids") or [], **_issue_md_kw(env))
        issue_stop(env, SR.NEW_COMMENT.value, step_id,
                   note="new collaborator comment(s): " + ", ".join(str(c["id"]) for c in new),
                   data={"comments": [c["id"] for c in new]})
        return True
    budget.refresh(env.paths, env.state)
    reason, cap = None, None
    if not statemachine.costless(env.proc.step(step_id)):
        # 1.1.11 (word_app #2134): the budgets stop only a step that costs — a run step, create-pr and
        # create-followups start no LLM session (the $36.88 cap stopped the PR right after the done-gate approved)
        shape = _budget_shape(env)                                               # 1.2.0 L3: None = off
        reason = budget.check(env.state, env.mode, lifecycle.soft_budget_answered(env.paths, env.state),
                              **({"soft": _soft_budget(env, shape)}
                                 if shape is not None or "soft-budget" in defaults.limit_overlay() else {}))
        cap = "budget_usd" if reason == SR.ABSOLUTE_LIMIT.value else None
    if reason is None:
        # The leader-call cap (D14) is checked at the leader turn, for counted situations only.
        cap = statemachine.exceeded_limit(env.state, {"attempts": defaults.total_attempts_max(len(env.proc.steps))})
        reason = SR.ABSOLUTE_LIMIT.value if cap else None
    if reason is not None:
        issue_stop(env, reason, step_id, note=_usage_note(env), data={"cap": cap} if cap else None, cap=cap)
        return True
    env.save()
    return False


def _usage_note(env):
    """The stop note of a cap: the Issue's totals, and this review round's when one is open (round_base)."""
    t, base = env.state["totals"], statemachine.round_base(env.state)
    note = f"issue cost ${t.get('cost_usd', 0.0):.2f}, attempts {t.get('attempts', 0)}"
    if base["since"] is not None:
        note += (f" (this review round: ${t.get('cost_usd', 0.0) - base['budget_usd']:.2f}, "
                 f"attempts {t.get('attempts', 0) - base['attempts']})")
    return note


# --- rules and re-verification ---------------------------------------------------------------

def _changed_now(env):
    head = gitops.head(env.ctx)
    out = set()
    for c in gitops.changed_files(env.ctx, head):
        out.add(c["path"])
        if c.get("from"):
            out.add(c["from"])
    return head, sorted(out)


def _roles(env):
    if env.roles is None:
        env.roles = roles_available(env.ctx, env.ctx.base_sha, env)
    return env.roles


def _leader_limits(env):
    """1.2.0 L2: features.leader-limits is in effect — stage 3+ and the base commit's settings."""
    return env.stage >= 3 and featuresmod.enabled(env.config, "leader-limits")


def _leader_calls_cap(env):
    """D14: the counted leader calls of a review round before a stop is a human's (the `leader-calls` cap). 1.2.0 L2:
    with features.leader-limits one more — the last call at the cap, which the leader is told is the last
    (instructions.LAST_LEADER_CALL)."""
    return limitsmod.value("leader-calls") + (1 if _leader_limits(env) else 0)


def _round_base(env, totals):
    """state.pr_review.budget_base of a review round that opens now (1.1.1: the totals the caps count from). 1.2.0 L2:
    with features.leader-limits on also `counts` — statemachine.round_counts, so the catalog-adds, defer and followups
    caps count this round too (statemachine.round_used)."""
    base = {"cost_usd": totals.get("cost_usd", 0.0), "attempts": totals.get("attempts", 0),
            "leader_calls": totals.get("leader_calls", 0), "since": store.now_ts()}
    if _leader_limits(env):
        base["counts"] = statemachine.round_counts(env.state)
    return base


def _catalog_added(env):
    """Ids of the steps the catalog put into this procedure (D4: never the developer step)."""
    return [a["step"] for a in env.state.get("catalog_adds") or ()]


def _record_adds(env, step_ids, source, from_step, revision):
    """state.catalog_adds entries of the catalog steps among `step_ids`."""
    adds = env.state.setdefault("catalog_adds", [])
    for i in step_ids:
        if i in env.catalog:
            adds.append({"step": i, "source": source, "from_step": from_step, "revision": revision})


def _statuses(env):
    return {s["id"]: s["status"] for s in env.state["steps"]}


def _new_revision(env, raw_steps):
    """The checked next revision with `raw_steps`, or None when the grammar refuses it (fail-closed)."""
    try:
        proc = env.units.procedure.with_revision(env.proc, raw_steps)
    except (procmod.ProcedureError, ValueError) as e:
        env.log(codes.LogEvent.WARNING.value, note=f"procedure change refused: {e}"[:1000])
        return None
    errs = env.units.procedure.check(proc, env.run_names, stage=env.stage)
    if errs:
        env.log(codes.LogEvent.WARNING.value, note=f"procedure change refused: {'; '.join(errs)}"[:1000])
        return None
    return proc


def _follow_revision(env, proc, source, what, **data):
    """Commit a revision that added steps and make state.json follow it (TX3: one commit + one
    `procedure-written` per revision). Returns the added step ids."""
    rel, sha = _commit_procedure(env, proc, f"chore: gld procedure for issue {env.issue} "
                                            f"(revision {proc.revision}, {what})")
    added = statemachine.follow_procedure(env.state, proc)
    env.state["procedure"] = _procedure_ref(proc, rel, sha)
    env.proc = proc
    env.log(codes.LogEvent.PROCEDURE_WRITTEN.value, data=_written(env, source, revision=proc.revision, commit=sha,
                                                                 steps=added, **data))
    env.log(codes.LogEvent.COMMIT.value, data={"sha": sha, "paths": [rel]})
    return added


def _role_step_done(env, step, attempt):
    """Stage 3: what a role step that has just become done asked for (E15, E13) — before the state
    is saved, so a step recorded done has its requests recorded too."""
    res = _read_result(env, step.id, attempt) or {}
    _detect_codes(env, step, attempt, res.get("irreversible") or [])
    _record_outside_checks(env, step, attempt, res.get("outside_checks") or [])
    if step.is_review:
        _record_binary_unreviewed(env, step, attempt, res)              # 1.4.3
    _apply_requests(env, step, attempt, res.get("requests") or [])
    for d in res.get("discoveries") or []:
        if d.get("blocks_current_ac") is True:
            _include_discovery(env, step, attempt, d)
    _stage_select_put_back(env, step, attempt)                     # 1.2.0 L6 (features.stage-select)


def _record_outside_checks(env, step, attempt, items):
    """1.0.4 (D1, user decision): the acceptance criteria a role could not prove because only a registered check a
    person runs outside the engine proves them → state.outside_checks (one entry per check and AC set; a later
    report of the same pair replaces the note). The result schema only lets a registered name through; a name the
    settings no longer have is dropped here (fail-closed). The done-gate may call such an AC `manual`, the pull
    request lists it with the command."""
    known = {e["name"]: e for e in _outside_checks(env)}
    rows = env.state.setdefault("outside_checks", [])
    for it in items:
        if not isinstance(it, dict) or it.get("check") not in known:
            continue
        acs = sorted({a for a in it.get("acs") or () if isinstance(a, int) and not isinstance(a, bool) and a > 0})
        if not acs:
            continue
        e = known[it["check"]]
        row = {"check": e["name"], "what": e["what"], "cmd": e["cmd"], "acs": acs,
               "note": str(it.get("note") or "")[:1000], "step": step.id, "attempt": attempt}
        rows[:] = [r for r in rows if (r["check"], r["acs"]) != (row["check"], acs)]
        rows.append(row)
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                note=f"outside check {e['name']} for AC {', '.join(map(str, acs))}: a person runs it after the PR "
                     f"(D1) — {row['note']}"[:1000])


def _returning_runs_field(env, step, checks):
    """1.5.6 G5 (E20): the brief field `returning_runs` of a writer (a judge step without checks — the v2 frame's
    {{engine-checks}} names the run steps that send a failure back to it, "at most N times") — [{step, max}] of this
    Issue's procedure with the repository's `limit:on-fail` override (instructions.returning_runs), present only when
    that differs from what the plugin's procedures say (the instruction of before, byte for byte); else None. Before
    it the text said the plugin's max whatever the procedure copy of the repository or the lowered cap held."""
    if step.role_class == codes.RoleClass.WORK.value or checks or env.proc is None:
        return None
    got = instructions.returning_runs(env.proc.steps, step.id, defaults.limit_overlay().get("on-fail"))
    if got == instructions._returning_runs(step.id, env.stage):
        return None
    return [{"step": run, "max": most} for run, most in got]


def _binary_files(env, step, checks, head):
    """1.4.3 (jli #331): the changed files git calls binary (gitops.binary_between over the review range, the files the
    review diff shows as one "Binary files … differ" line) outside docs/specs/<N>/ — for a review step of stage 3+
    with a check that covers the diff (instructions.CHECK_CATALOG `covers_diff`), else []. They are not required in
    `reviewed` (results.review_rules `binary`); those the review leaves out go to the pull request for a person
    (_record_binary_unreviewed). A git failure gives [] — the rule of before, which asks for every file."""
    if env.stage < 3 or not step.is_review or not any((instructions.check_meta(c) or {}).get("covers_diff")
                                                      for c in checks or ()):
        return []
    specs = defaults.SPECS_DIR.replace("{issue}", str(env.issue)) + "/"
    try:
        found = gitops.binary_between(env.ctx, gitops.merge_base(env.ctx, head), head)
    except gitops.UnsafePath:
        raise
    except gitops.GitError:
        return []
    return [p for p in found if not p.startswith(specs)]


BINARY_ROW_FIELDS = ("path", "step", "attempt")


def _binary_changes(env):
    """1.5.1 RA-D1 (word_app #2335): gitops.binary_changes over the review range (merge-base..HEAD) — the changed
    files with no new content to open (deleted, moved, moved-here, mode); {} without a context or on a git failure
    (the row of before: "open the file")."""
    ctx = getattr(env, "ctx", None)
    if ctx is None:
        return {}
    try:
        head = gitops.head(ctx)
        return gitops.binary_changes(ctx, gitops.merge_base(ctx, head), head)
    except gitops.GitError:
        return {}


def _record_binary_unreviewed(env, step, attempt, res):
    """1.4.3: a review step with `binary_files` in its brief that has just become done — the binary files its
    `reviewed` does not hold → state.binary_unreviewed (one row per path; this step's rows replaced as a whole, so
    the latest pass is what stands). The pull request lists each one for a person (prbody.binary_lines), the done-gate
    leader gets them (leader done_gate.binary_unreviewed). 1.5.1 RA-D1: a row of a file with no new content carries
    `change` / `other` (_binary_changes) — the pull request asks to check the deletion, move or mode, not to open it."""
    brief = store.read_brief_or_none(env.paths, step.id, attempt) or {}
    binary = [p for p in brief.get("binary_files") or () if isinstance(p, str)]
    rows = [r for r in env.state.get("binary_unreviewed") or () if isinstance(r, dict) and r.get("step") != step.id]
    reviewed = set(res.get("reviewed") or ())
    left = [p for p in binary if p not in reviewed]
    how = _binary_changes(env) if left else {}
    rows += [dict({"path": p, "step": step.id, "attempt": attempt}, **how.get(p, {})) for p in left]
    if rows:
        env.state["binary_unreviewed"] = rows
    else:
        env.state.pop("binary_unreviewed", None)
    if left:
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                note=(f"binary file(s) no role opened: {', '.join(left)} — the pull request lists them for a person "
                      "(1.4.3)")[:1000])


def _outside_checks(env):
    """The registered outside checks (repoconfig.outside_checks; [] for settings without that query)."""
    q = getattr(env.config, "outside_checks", None)
    return q() if callable(q) else []


def outside_check_acs(state):
    """1.0.4 (D1): the AC ids the Issue's recorded outside checks name (a done-gate `manual` for them needs no
    checklist item — the pull request lists the check with its command)."""
    return {a for r in (state or {}).get("outside_checks") or () if isinstance(r, dict)
            for a in r.get("acs") or () if isinstance(a, int)}


FIX_DISCOVERY = "fix-discovery"


def _include_discovery(env, step, attempt, d):
    """E18 (R1-34): a discovery that blocks a current AC is included as F<n> — for the developer
    step while it is not done, else through the catalog's fix-discovery step (inserted once; K1:
    a finished one goes back to pending). What cannot be placed stays a D discovery for the
    done-gate. Every report is a new F — whether two texts mean the same thing is not the engine's to
    say (principle 2, TX1); the absolute attempt / budget caps bound a review that keeps reporting."""
    items = env.state.setdefault("included_fixes", [])
    dev = env.units.catalog.developer_step(env.proc, _catalog_added(env))
    if procmod.is_start_only(env.proc):
        handled = defaults.REPLAN_TARGET             # the developer step is known when the plan is written
    elif dev is None:
        handled = None
    elif _sstate(env, dev)["status"] != DONE:
        handled = dev
    else:
        handled = FIX_DISCOVERY if _fix_discovery_step(env, step) else None
    if handled is None:
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                note="a blocking discovery could not be included (no place or over the cap) - the done-gate judges it")
        return
    f = {"id": f"F{_last_fix_number(env) + 1}", "from_step": step.id, "from_attempt": attempt, "role": step.name,
         "kind": d["kind"], "where": d["where"], "note": d["note"], "handled_by": handled, "verdict": None}
    items.append(f)
    env.log(codes.LogEvent.DISCOVERY.value, who=f"role:{step.name}", step=step.id, attempt=attempt, note=d["note"] or None,
            data={"id": f["id"], "kind": d["kind"], "where": d["where"], "handled_by": handled})


def _last_fix_number(env):
    """The largest F number this Issue gave (state.included_fixes and the `discovery` log lines - an F
    the done-gate put out of scope is gone from the state, Z5, but its number stays used)."""
    ids = [f["id"] for f in env.state.get("included_fixes") or ()]
    ids += [(l.get("data") or {}).get("id") for l in store.read_log(env.paths)
            if l.get("event") == codes.LogEvent.DISCOVERY.value]
    return max([int(i[1:]) for i in ids if isinstance(i, str) and i[:1] == "F" and i[1:].isdigit()] or [0])


def _fix_discovery_step(env, step):
    """The fix-discovery step is pending after this call (inserted, or re-opened — K1). False when
    the cap, the role, the position or the grammar does not allow it."""
    if FIX_DISCOVERY in env.proc.step_ids:
        env.log_events(statemachine.reopen_step(env.state, FIX_DISCOVERY, "a new blocking discovery (K1)"))
        return True
    entry = env.catalog.get(FIX_DISCOVERY)
    added = _catalog_added(env)
    if entry is None or entry.role not in _roles(env) or \
            statemachine.round_used(env.state, "catalog_adds") >= limitsmod.value("catalog-adds"):
        return False
    cat = env.units.catalog
    pos = cat.position(env.proc, _statuses(env), step.id, entry, added)
    if pos is None:
        return False
    raw = cat.expand(entry, env.issue, cat.developer_step(env.proc, added))
    proc = _new_revision(env, cat.insert(env.proc, [(pos, raw, entry)], added))
    if proc is None:
        return False
    source = codes.ProcedureSource.BLOCKING_DISCOVERY.value
    new = _follow_revision(env, proc, source, f"blocking discovery of {step.id}", from_step=step.id,
                           trigger=codes.Trigger.BLOCKING_DISCOVERY.value)
    _record_adds(env, new, source, step.id, proc.revision)
    return True


def _apply_requests(env, step, attempt, requests, extra=0):
    """V6: decide every request of one finished role step (catalog.evaluate_requests), write at most
    ONE procedure revision for all of them, record every end in state.requests. 1.2.0 L2: `extra` raises the
    catalog-adds cap for this call (a limit-reached once-more, _once_more_adds)."""
    if not requests:
        return
    decisions, steps = env.units.catalog.evaluate_requests(
        env.catalog, env.proc, _statuses(env), step.id, requests, roles_available=_roles(env),
        adds_used=statemachine.round_used(env.state, "catalog_adds"), added=_catalog_added(env),
        start_steps=tuple(_start_step_ids(env.stage)), limit=limitsmod.value("catalog-adds") + extra)
    proc = _new_revision(env, steps) if steps is not None else None
    O = codes.RequestOutcome
    rows = []
    for d in decisions:
        outcome, reason = d.outcome, d.reason
        if outcome == O.APPLIED.value and proc is None:
            outcome, reason = O.DECLINED.value, codes.RequestReason.GRAMMAR.value
        q = d.request
        rows.append({"from_step": step.id, "from_attempt": attempt, "op": q["op"], "step": q["step"],
                     "trigger": q["trigger"], "note": q.get("note") or "", "outcome": outcome, "reason": reason})
    for r in rows:
        env.log(codes.LogEvent.REQUEST.value, who=f"role:{step.name}", step=step.id, attempt=attempt,
                trigger=r["trigger"], note=r["note"] or None,
                data={k: r[k] for k in ("op", "step", "outcome", "reason")})
    env.state.setdefault("requests", []).extend(rows)
    if proc is not None:
        source = codes.ProcedureSource.ROLE_REQUEST.value
        added = _follow_revision(env, proc, source, f"requested by {step.id}", requests=[
            {"from_step": step.id, "step": r["step"], "trigger": r["trigger"], "note": r["note"],
             "outcome": r["outcome"], "reason": r["reason"]} for r in rows])
        _record_adds(env, added, source, step.id, proc.revision)


def _irreversible(env):
    return env.state.setdefault("irreversible", {"detected": [], "approved": []})


def _detect(env, category, level, code, path, step_id, attempt, note=None, item=None, source=None):
    """One irreversible change (E22) → state.irreversible.detected, once per (category, code, path).
    `item` (a role code): the role's {"where", "note", "by"}. 1.0.4: a human-decision role code is not asked when
    the role says a person does it by hand after the merge (by human-after-merge), or when a human already
    answered `continue` for the same category and the same target (_same_target) — it is approved by the
    engine with that reason and the pull request lists it as the human's work (prbody "머지 뒤 사람이 할 작업").
    1.5.7 D2 P1b: `source` ADDITIVE_SOURCE — the engine's additive-schema check (_additive_schema_breaches): a code
    with the path of the file and `note` the line, kept on the entry (no role item, so always asked).
    An effect of this branch itself (by engine, a path rule) is asked as before — except a `resource-deletion`
    whose target is only files this branch deleted inside the repository (_in_repo_deletion, word_app #1946: a
    merge does that, a git revert undoes it): not asked, the pull request shows how many files.
    An engine approval covers its own item only: the same code again for something it does not cover replaces it
    and is asked (a real deletion outside the repository after an in-repo one)."""
    irr = _irreversible(env)
    found = irr["detected"]
    key = (category, code, path)
    prior = next((d for d in found if (d["category"], d["code"], d["path"]) == key), None)
    value, default, lowered = level
    source = source or ("role-code" if code is not None else "path-rule")
    entry = {"category": category, "level": value, "default_level": default, "lowered": bool(lowered),
             "source": source, "code": code, "path": path, "step": step_id, "attempt": attempt}
    if source == ADDITIVE_SOURCE and note:
        entry["note"] = str(note)[:1000]
    if item is not None:
        entry.update({"where": str(item.get("where") or "")[:500], "note": str(item.get("note") or "")[:1000],
                      "by": item.get("by") if item.get("by") in IRR_BY else IRR_BY[0]})
    why = None
    if code is not None and value == codes.IrreversibleLevel.HUMAN_DECISION.value and item is not None:
        n = 0
        if entry["by"] == IRR_HUMAN_AFTER_MERGE:
            why = IRR_HUMAN_AFTER_MERGE
        elif code == codes.IrreversibleCode.RESOURCE_DELETION.value:
            n = _in_repo_deletion(env, entry["where"])
        if n:
            why, entry["deleted_files"] = IRR_IN_REPO_DELETION, n
        elif why is None and _same_target(irr, category, entry["where"]):
            why = "same-target"
    if prior is not None:
        mine = [a for a in irr["approved"] if (a["category"], a["code"], a["path"]) == key]
        if why is not None or not mine or any(a.get("who") != "engine" for a in mine):
            return              # detected already: asked, approved by a human, or again not asked
        irr["approved"] = [a for a in irr["approved"] if a not in mine]
        found.remove(prior)
    found.append(entry)
    if why is not None:
        irr["approved"].append({"category": category, "code": code, "path": None, "at": store.now_ts(),
                                "who": "engine", "why": why})
    env.log(codes.LogEvent.IRREVERSIBLE_DETECTED.value, step=step_id, attempt=attempt, note=note or None,
            data={"category": category, "level": value, "default_level": default, "lowered": bool(lowered),
                  "source": source, **({"code": code} if code is not None else {"path": path}),
                  **({"by": entry["by"]} if item is not None else {}), **({"not_asked": why} if why else {}),
                  **({"deleted_files": entry["deleted_files"]} if "deleted_files" in entry else {})})


IRR_HUMAN_AFTER_MERGE = "human-after-merge"
IRR_BY = ("engine", IRR_HUMAN_AFTER_MERGE)
IRR_IN_REPO_DELETION = "in-repo-deletion"


def _in_repo_deletion(env, where):
    """1.0.4 (word_app #1946: `resource-deletion` of env/…/kanji/*.svg, 45,832 files the branch itself deleted):
    how many files this branch deleted (committed, merge-base(effective base)..HEAD) that a role's `where` names —
    when EVERY word of it (commas, semicolons and spaces split it; parenthesised details and quotes do not count) is
    a repository path, a directory or a glob that matches at least one of them. 0 otherwise (a word that is no such
    path — a bucket, a URL, a server, a count —, an absolute or `..` path, nothing deleted, git unreadable): the
    deletion may be outside the repository, so it is asked as before."""
    text = re.sub(r"\([^()]*\)", " ", str(where or ""))
    words = [w.strip("`'\"") for w in re.split(r"[,;\s]+", text)]
    words = [w[2:] if w.startswith("./") else w for w in words if w.strip("`'\"")]
    if not words:
        return 0
    try:
        head = gitops.head(env.ctx)
        deleted = [c["path"] for c in gitops.changed_files(env.ctx, head)
                   if c["change"] == "deleted" and c["where"] == "committed"]
    except gitops.GitError:
        return 0
    hit = set()
    for w in words:
        if w.startswith("/") or ":" in w or ".." in w.split("/"):
            return 0
        bare = w.rstrip("/")
        try:
            got = [p for p in deleted if p.startswith(bare + "/") or globs.match(bare, p)]
        except ValueError:
            return 0
        if not got:
            return 0
        hit.update(got)
    return len(hit)


def _target_key(where):
    """1.0.4: the target of a role's irreversible `where`, compared loosely — case, spacing and parenthesised
    details ("WordAppManager 서버 (words 테이블 seq 8934)") do not count. "" = no target to compare."""
    text = re.sub(r"\([^()]*\)", " ", str(where or "")).lower()
    return " ".join(text.split())


def _same_target(irr, category, where):
    """1.0.4 (word_app #2039): a human already answered `continue` to a role code of the same category whose
    target (`where`, _target_key) is the same — the same thing again, from a later step, is not asked again."""
    key = _target_key(where)
    if not key:
        return False
    humans = {(a["category"], a["code"]) for a in irr.get("approved") or () if a.get("who") == "human"}
    return any(d.get("source") == "role-code" and d["category"] == category and (d["category"], d["code"]) in humans
               and _target_key(d.get("where")) == key for d in irr.get("detected") or ())


def _grade(env, category, rule=None):
    """1.2.0 D1: (level, default level, lowered) of an irreversible category — policy.judgment.grade with the
    repository's `irreversible_levels` (RepoConfig.irreversible_level gives the same, tests/test_policy_judgment)."""
    raw = getattr(env.config, "raw", None) or {}
    return judgment.grade(category, rule, raw.get("irreversible_levels"))


def _detect_codes(env, step, attempt, items):
    """E22-2: the codes a role reported (its level = the category's, whatever the path rules say)."""
    for i in items:
        category = codes.IRREVERSIBLE_CODE_CATEGORY[i["code"]]
        _detect(env, category, _grade(env, category), i["code"], None, step.id, attempt,
                note=f"{i.get('where') or ''}: {i.get('note') or ''}"[:1000], item=i)


def _detect_paths(env, step_id):
    """E22-1: the `irreversible` path rules on the cumulative changed files (the strictest level of the
    rules of one category); a path that is no longer changed is no longer detected.
    1.3.0 C2 (jli #278, features.test-files-not-irreversible): a rule does not hit a test file it covers when
    policy.judgment.test_file_exempt says so (a hard-to-revert / human-executed rule whose matching globs do not name
    the test) — not detected, so no label and no PR line; logged once per (category, path) as irreversible-exempt
    (_log_exempt) unless another rule of the same category still hits the path."""
    if env.stage < 3:
        return
    _, changed = _changed_now(env)
    order = defaults.IRREVERSIBLE_LEVEL_ORDER
    sw = _irreversible_switches(env)
    ctx = disclosure.Context(settings=env.config, issue=env.issue)
    tests = {}
    hits, exempt = {}, {}
    for rule in env.config.path_rules(codes.PathRuleKind.IRREVERSIBLE.value):
        level = _grade(env, rule["category"], rule)
        for p in changed:
            key = (rule["category"], p)
            if globs.match_any(rule["globs"], p) is None:
                continue
            if sw:
                if p not in tests:
                    tests[p] = disclosure.is_test(p, ctx)
                if judgment.test_file_exempt(rule, p, tests[p], sw):
                    exempt.setdefault(key, []).extend(g for g in rule["globs"] if globs.match(g, p))
                    continue
            if key not in hits or order.index(level[0]) > order.index(hits[key][0]):
                hits[key] = level
    breaches = _additive_schema_breaches(env)
    found = {(b["category"], b["code"], b["path"]) for b in breaches}
    irr = env.state.get("irreversible")
    if irr:
        irr["detected"] = [d for d in irr["detected"] if d["path"] is None
                           or ((d["category"], d["code"], d["path"]) in found if d.get("source") == ADDITIVE_SOURCE
                               else (d["category"], d["path"]) in hits)]
    attempt = _sstate(env, step_id).get("latest_attempt")
    _log_exempt(env, step_id, attempt, {k: v for k, v in exempt.items() if k not in hits})
    for (category, path), level in sorted(hits.items()):
        _detect(env, category, level, None, path, step_id, attempt)
    for b in breaches:
        _detect(env, b["category"], b["level"], b["code"], b["path"], step_id, attempt, note=b["note"],
                source=ADDITIVE_SOURCE)


ADDITIVE_SOURCE = "additive-schema"
"""1.5.7 D2 P1b: state.irreversible.detected[].source of the engine's additive-schema check."""


def _additive_schema_breaches(env):
    """1.5.7 D2 P1b (features.additive-schema): the analysis said the schema change only adds (risk_kinds
    additive-schema, the leader planned it) — the branch's committed diff (merge-base..HEAD, gitops.diff_lines) is
    read for what alters what exists (policy.judgment.additive_schema_breaches: a drop / rename / alter of a table or
    column, a rewrite of rows or an edited table definition in a named migration file). One irreversible item per
    file, its first hit as the note: hard-to-revert, code destructive-migration, always a human's decision (not
    lowered by the repository's levels — the leader planned it on the analysis's word; this is the engine's check of
    that word). [] when off, before stage 3, no such analysis, or git unreadable."""
    if env.stage < 3 or not featuresmod.enabled(env.config, judgment.ADDITIVE_SCHEMA):
        return []
    try:
        head = gitops.head(env.ctx)
        an = _analysis(env, head)
    except (acparse.AcError, gitops.GitError, gitops.UnsafePath):
        return []
    if judgment.ADDITIVE_SCHEMA not in (an.get("risk_kinds") or ()):
        return []
    try:
        lines = gitops.diff_lines(env.ctx, gitops.merge_base(env.ctx, head), head)
    except gitops.GitError:
        return []
    ctx = disclosure.Context(settings=env.config, issue=env.issue)
    row = judgment.additive_schema_breach_row()
    HD = codes.IrreversibleLevel.HUMAN_DECISION.value
    level = (HD, _grade(env, row["category"])[1], False)
    out, seen = [], set()
    for path, kind, text in judgment.additive_schema_breaches(
            lines, (an.get("schema_change") or {}).get("migrations") or (), lambda p: disclosure.is_test(p, ctx)):
        if path in seen:
            continue
        seen.add(path)
        out.append({"category": row["category"], "code": row["code"], "path": path, "level": level,
                    "note": f"{kind}: {text}"[:1000]})
    return out


def _irreversible_switches(env):
    """1.3.0 C2: the switches policy.judgment.test_file_exempt reads — features.test-files-not-irreversible when it is
    enabled for this repository (the base commit's settings), else () (every covered path a hit, as before)."""
    name = judgment.TEST_FILES_NOT_IRREVERSIBLE
    return (name,) if featuresmod.enabled(env.config, name) else ()


def _log_exempt(env, step_id, attempt, exempt):
    """1.3.0 C2: one irreversible-exempt log line per (category, path) of `exempt` ({key: the rule globs that match
    the path}) not logged before for this Issue — what the rule would have flagged stays traceable."""
    if not exempt:
        return
    E = codes.LogEvent.IRREVERSIBLE_EXEMPT.value
    seen = {((l.get("data") or {}).get("category"), (l.get("data") or {}).get("path"))
            for l in store.read_log(env.paths) if l.get("event") == E}
    for (category, path), gl in sorted(exempt.items()):
        if (category, path) not in seen:
            env.log(E, step=step_id, attempt=attempt,
                    data={"category": category, "path": path, "globs": sorted(set(gl)), "why": "test-file"})


def _label_irreversible(env):
    """E23 `notify`: the label, once per Issue (the PR lines and the summary line are prbody's)."""
    if env.stage < 3 or not any(d["level"] == codes.IrreversibleLevel.NOTIFY.value
                                for d in (env.state.get("irreversible") or {}).get("detected") or ()):
        return
    name = defaults.LABEL_PREFIX + defaults.IRREVERSIBLE_LABEL_NAME
    if any(l.get("event") == codes.LogEvent.LABEL.value and (l.get("data") or {}).get("name") == name
           for l in store.read_log(env.paths)):
        return
    env.units.github.add_label(env.gh, env.issue, name)
    env.log(codes.LogEvent.LABEL.value, data={"name": name})


def _apply_rules(env, step_id, after=None):
    """U11 on the cumulative changed files. True when the Issue stopped or something changed.
    `after` = the step that has just finished (catalog_adds.from_step of a stage-3 gate)."""
    _, changed = _changed_now(env)
    kw = {"stage": env.stage, "catalog": env.catalog} if env.stage >= 3 else {}
    sup = env.units.rules.evaluate(env.proc, env.state, env.config, changed, env.issue, _roles(env), **kw)
    if sup.unfillable:
        issue_stop(env, SR.RULE_UNFILLABLE.value, step_id, note="; ".join(sup.unfillable)[:1000])
        return True
    if not sup.changes_anything:
        return False
    new_proc, events = env.units.rules.apply(env.proc, env.state, sup, commands=env.run_names, stage=env.stage)
    if new_proc is not env.proc:
        added = [i for i in new_proc.step_ids if i not in env.proc.step_ids]
        rel, sha = _commit_procedure(env, new_proc, f"chore: gld procedure for issue {env.issue} "
                                                    f"(revision {new_proc.revision}, mandatory rule)")
        env.state["procedure"] = _procedure_ref(new_proc, rel, sha)
        env.proc = new_proc
        if env.stage >= 3:
            # E15-5: a mandatory gate counts against the catalog cap (and is never blocked by it). rules.apply
            # records it in state.catalog_adds (B1); the driver only knows the step that has just finished.
            for a in env.state.get("catalog_adds") or ():
                if a["step"] in added and a.get("from_step") is None:
                    a["from_step"] = after
            have = {a["step"] for a in env.state.get("catalog_adds") or ()}
            _record_adds(env, [i for i in added if i not in have], codes.ProcedureSource.MANDATORY_RULE.value,
                         after, new_proc.revision)
        events.append((codes.LogEvent.PROCEDURE_WRITTEN.value, {"data": _written(
            env, codes.ProcedureSource.MANDATORY_RULE.value, revision=new_proc.revision, commit=sha)}))
        events.append((codes.LogEvent.COMMIT.value, {"data": {"sha": sha, "paths": [rel]}}))
    env.log_events(events)
    env.save()
    return True


def _reverify(env):
    """§4.4-3 before the PR. True when steps went back to pending."""
    head = gitops.head(env.ctx)
    dirty = gitops.tree_state(env.ctx)["dirty_files"]
    changed_since, looked = {}, []
    for s in env.state["steps"]:
        p = env.proc.step(s["id"])
        if not (p.is_review or p.kind == RUN) or s["status"] != codes.StepStatus.DONE.value:
            continue
        looked.append(p)
        sh = s.get("start_head")
        if sh:
            changed_since[s["id"]] = sorted(set(gitops.changed_between(env.ctx, sh, head)) | set(dirty))
    reset = statemachine.reverify(env.state, env.proc, changed_since, _judge_owned(env))
    for sid in reset:
        env.log(codes.LogEvent.REVERIFY.value, step=sid, note="changed after this step's start HEAD (§4.4-3)",
                data={"paths": changed_since.get(sid)})
    cache = {}
    for p in looked:                                  # 1.2.0 S4: shadow — the reset set stays the one above
        _shadow_now(env, "reverify", p, head, "reset" if p.id in reset else "keep", cache)
    if reset and env.stage >= 2:
        # Stage 2 (D19, D26): the done-gate approval saw the tree the reset steps verified —
        # a done done-gate after a reset step is judged again on the re-verified tree.
        first = min(env.proc.index(sid) for sid in reset)
        for s in env.state["steps"]:
            p = env.proc.step(s["id"])
            if (p.kind == CHECK and p.name == codes.CheckKind.DONE_GATE.value and env.proc.index(s["id"]) > first
                    and s["status"] == codes.StepStatus.DONE.value):
                s["status"] = codes.StepStatus.PENDING.value
                env.log(codes.LogEvent.REVERIFY.value, step=s["id"],
                        note="a step before the done-gate was reset (§4.4-3) — the done-gate judges again")
            elif env.stage >= 3 and p.kind == OP and env.proc.index(s["id"]) > first and s["status"] == DONE:
                s["status"] = PENDING                    # E31: after the PR — the same PR is updated
    if reset:
        env.save()
    return bool(reset)


def _before_done_gate(env, step_id):
    """Stage 2 (D19): the mandatory rules and §4.4-3 right before the done-gate (stage 1 did
    them right before the PR; the push checks before the PR stay). True when the loop must
    look again (a stop, a rule change, a reset). Stage 3 looks for irreversible paths once more
    (E23) — the loop's _pending_stop asks."""
    _detect_paths(env, step_id)
    if env.stage >= 3 and lifecycle.unapproved_irreversible(env.state):
        return True
    return _apply_rules(env, step_id) or _reverify(env)


def _mutation_proof(env, step_id):
    """Stage 4 (VB9): before the done-gate opens, run the mutations a developer declared at this HEAD
    (docs/specs/<N>/mutations.json) — once per HEAD (again only after _supersede_mutation_proof), no declaration
    = no cost. True when the Issue stopped
    (the boundary or the toolchain could not be brought up, or an unsafe path). What the engine saw is a
    record the leader and the PR get; it never turns a step green or red."""
    u = env.units
    try:
        head = gitops.head(env.ctx)
        got = gitops.blob(env.ctx, head, u.mutation.declaration_path(env.issue))
        if got is None or u.mutation.load(env.paths, head) is not None:
            return False
        step = env.proc.step(step_id)
        srt = u.srt_bin(env.paths, env.environ)
        if srt is None:
            issue_stop(env, SR.INFRA_STOP.value, step_id, note="mutation proof: srt is not installed", detail=OP_FAILED)
            return True
        paths = _with_user_tmp(env, render_paths(env, MUTATION_STEP, 1, "run"))
        ok, key = u.srt_canary_ok(env, srt, paths)
        if not ok:
            issue_stop(env, SR.CANARY_FAILED.value, step_id, note=f"mutation proof: srt canary failed or missing for {key}")
            return True
        out_dir = env.paths.mutations_dir(head)
        fsafe.make_dirs(out_dir, root=store._root(env.paths))
        if _toolchain(env, step, 1, srt, paths, attempt_dir=out_dir) is not None:
            issue_stop(env, SR.INFRA_STOP.value, step_id, note="mutation proof: toolchain prepare failed", detail=OP_FAILED)
            return True
        env.say(f"mutation proof at {head[:12]}")
        rec = u.mutation.prove(u.mutation.ProveRequest(
            engine_paths=env.paths, ctx=env.ctx, config=env.config, issue=env.issue, head=head, blob=got[1],
            acs=list(_analysis(env, head)["acs"]), render_paths=paths, base_env=env.environ, srt=srt,
            prepare_tree=lambda tree: _prepare_worktree(env, tree), **_heavy_kw(env)))
    except (fsafe.UnsafePath, gitops.UnsafePath) as e:
        issue_stop(env, SR.UNSAFE_PATH.value, step_id, note=f"mutation proof: {e}"[:500])
        return True
    control = rec["control"] or {}
    env.log(codes.LogEvent.MUTATION_PROOF.value, step=step_id,
            data={"head": head, "problem": rec["problem"], "counts": _mutation_counts(rec),
                  "record": pathsmod.MUTATION_RECORD,
                  # VW2 E1: what was run a second time (the control: K8-2; a mutation: after a flaky control)
                  "reruns": (["control"] if control.get("again") else [])
                  + [row["id"] for row in rec["rows"] if row.get("again")],
                  "control_flaky": bool(control.get("flaky"))})
    return False


def _mutation_counts(rec):
    counts = {}
    for row in rec["rows"]:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return counts


def _supersede_mutation_proof(env):
    """Stage 4 (VW2 E1): a HUMAN `rerun` answer lets the next done-gate prove this HEAD again when its record
    holds no run fact (every run row not-run — the control red twice, a tree that could not be made …):
    mutation.supersede moves it aside. Never for the leader or the sprint's automatic rerun (mutation doc)."""
    if env.stage < codes.STAGE4:
        return
    head = gitops.head(env.ctx)
    old = env.units.mutation.load(env.paths, head)
    name = env.units.mutation.supersede(env.paths, head)
    if name is not None:
        env.log(codes.LogEvent.MUTATION_PROOF.value, who=lifecycle.HUMAN,
                data={"head": head, "problem": old["problem"], "counts": _mutation_counts(old), "record": name,
                      "superseded": True})


# --- in/ files, brief, render input ----------------------------------------------------------

def returned_for(env, step_id, attempt=None):
    """brief `returned` of the next attempt of `step_id`: what sent it back (§6.2 input table).

    Within one engine run it is kept in memory (with the output-format errors); after a
    restart it is rebuilt from log.jsonl (the latest `back-to` to this step since its last
    FINISHED start) and the failing attempt's facts.outcome — without the error list.

    1.0.4 (audit B5): an attempt of this step that started but never ended (no `attempt-end`: the engine was
    killed, crashed or interrupted inside it) did not use up the return — the scan goes past its start, so the
    next attempt still gets the review findings / failure summary that sent the step back (and the developer's
    resume, which never saw them either).
    """
    if step_id in env.returned:
        return env.returned[step_id]
    ended = set()
    for line in reversed(list(store.read_log(env.paths))):
        ev, data = line.get("event"), line.get("data") or {}
        if ev == codes.LogEvent.ATTEMPT_END.value and line.get("step") == step_id:
            ended.add(line.get("attempt"))
        if ev == codes.LogEvent.ATTEMPT_START.value and line.get("step") == step_id \
                and line.get("attempt") != attempt:
            if line.get("attempt") not in ended:
                continue                       # B5: an attempt that never ended — look further back
            return None
        if ev == codes.LogEvent.BACK_TO.value and data.get("target") == step_id:
            cause = data.get("cause") or line.get("step")
            if env.stage >= 3:
                return _returned_from_state(env, step_id, cause)
            st = next((s for s in env.state["steps"] if s["id"] == cause), None)
            n = st.get("latest_attempt") if st else None
            if not n:
                return None
            try:
                out = (store.read_facts(env.paths, cause, n).get("outcome") or {})
            except (FileNotFoundError, store.CorruptFile):
                return None
            if out.get("code") is None:
                return None
            return {"from_step": cause, "from_attempt": n, "code": out["code"], "detail": out.get("detail"),
                    "errors": []}
    return None


def _returned_from_state(env, step_id, cause):
    """Stage 3 (review-q0 D8): `returned` from state.steps[].return_sources — a leader / human rerun
    of an EARLIER step carries the findings too (stage 2 looked for the rerun step's own failure
    and found none). code None = no failed attempt of `cause` (done-gate, plan-gate)."""
    sources = [dict(x) for x in _sstate(env, step_id).get("return_sources") or ()]
    n = next((s.get("latest_attempt") for s in env.state["steps"] if s["id"] == cause), None)
    if cause == step_id and sources:
        # a rerun of the step itself: its latest attempt is the one being briefed (jli #224, 1.0.3) - name the
        # oldest unworked return of another step, else the step's own stopped attempt
        other = [x for x in sources if x["step"] != step_id]
        pick = other[0] if other else max(sources, key=lambda x: x["attempt"])
        cause, n = pick["step"], pick["attempt"]
    if not n:
        if not sources:
            return None
        cause, n = sources[0]["step"], sources[0]["attempt"]
    try:
        out = store.read_facts(env.paths, cause, n).get("outcome") or {}
    except (FileNotFoundError, store.CorruptFile, store.FormatMismatch):
        out = {}
    return {"from_step": cause, "from_attempt": n, "code": out.get("code"), "detail": out.get("detail"),
            "errors": [], "sources": sources}


def _has_blocker(env, step_id, attempt):
    res = _read_result(env, step_id, attempt) or {}
    found = res.get("findings")
    return isinstance(found, list) and any(isinstance(f, dict) and f.get("severity") == codes.Severity.BLOCKER.value
                                           for f in found)


def _source_lines(env, r):
    """Stage 3: the blocks of every attempt whose findings this return carries (blockers first), all
    role findings together under the run.log caps."""
    pairs = [(x["step"], x["attempt"]) for x in r.get("sources") or ()]
    if r.get("code") is not None and (r["from_step"], r["from_attempt"]) not in pairs:
        pairs.insert(0, (r["from_step"], r["from_attempt"]))
    if not pairs:
        pairs = [(r["from_step"], r["from_attempt"])]
    pairs = [p for p in pairs if p[0] in env.proc.step_ids]
    pairs.sort(key=lambda p: not _has_blocker(env, *p))
    out = []
    lines_left, bytes_left = RUN_LOG_TAIL_LINES, RUN_LOG_TAIL_BYTES
    for step_id, n in pairs:
        if env.proc.step(step_id).kind == RUN:
            tail = _run_log_tail(env, step_id, n)
            if tail:
                out += ["", f"Last lines of the `{step_id}` run output (run.log, verbatim):", "", "````text", tail, "````"]
            continue
        if lines_left < 1 or bytes_left < 1:
            out += ["", f"({step_id} attempt {n}: {ROLE_FINDINGS_CUT})"]
            continue
        block = _role_findings_lines(env, step_id, n, lines_left, bytes_left)
        if block:
            lines_left -= block[-2].count("\n") + 1
            bytes_left -= len(block[-2].encode("utf-8", "replace"))
        out += block
    return out


def _failure_summary(env, step_id, attempt):
    r = returned_for(env, step_id, attempt)
    if not r:
        return "No failure sent this step back.\n"
    if env.stage >= 3:
        return "\n".join([
            "What sent this step back", "========================", "",
            f"- from step: {r['from_step']} (attempt {r['from_attempt']})",
            f"- code: {r['code']}" + (f" / {r['detail']}" if r.get("detail") else "") if r.get("code") else
            "- code: none (an answer sent it back - see leader-decision.md)",
            *[f"- {e}" for e in r.get("errors") or ()], *_source_lines(env, r)]) + "\n"
    lines = ["Failure that sent this step back", "================================", "",
             f"- from step: {r['from_step']} (attempt {r['from_attempt']})",
             f"- code: {r['code']}" + (f" / {r['detail']}" if r.get("detail") else "")]
    for e in r.get("errors") or ():
        lines.append(f"- {e}")
    tail = _run_log_tail(env, r["from_step"], r["from_attempt"])
    if tail:
        # P5 real run: without the runner's own output the developer could not tell which test
        # failed. Passed through verbatim (the engine still reads only the exit code).
        lines += ["", f"Last lines of the `{r['from_step']}` run output (run.log, verbatim):", "",
                  "````text", tail, "````"]
    lines += _role_findings_lines(env, r["from_step"], r["from_attempt"])
    return "\n".join(lines) + "\n"


RUN_LOG_TAIL_LINES = 200
RUN_LOG_TAIL_BYTES = 24000
ROLE_FINDINGS_KEYS = ("verdict", "blocked_by", "checks", "findings")
ROLE_FINDINGS_CUT = "… (cut by the engine)"


def _fence_safe(text):
    """Text that cannot close the ```` fence it is put in."""
    return text.replace("````", "` ` ` `")


def _run_log_tail(env, step_id, attempt):
    """Tail of a failed run step's run.log for failure-summary.md, or None."""
    try:
        path = os.path.join(env.paths.attempt_dir(step_id, attempt), "run.log")
    except (ValueError, TypeError, AttributeError):
        return None
    return _log_tail(path, RUN_LOG_TAIL_LINES)


def _log_tail(path, max_lines):
    """The last `max_lines` lines (at most RUN_LOG_TAIL_BYTES) of a run log, or None."""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - RUN_LOG_TAIL_BYTES))
            data = fh.read()
    except (OSError, ValueError):
        return None
    text = _fence_safe(data.decode("utf-8", errors="replace"))
    out = text.splitlines()[-max_lines:]
    return "\n".join(out).strip() or None


def _role_findings(env, step_id, attempt, max_lines=RUN_LOG_TAIL_LINES, max_bytes=RUN_LOG_TAIL_BYTES):
    """What a failed role attempt reported (its result.json) for failure-summary.md, or None.

    Q7 real run: "check 'diff-review' failed" alone left the leader and the developer to find
    the defect again. The structured complaint fields are passed through as JSON, blocker
    findings first, under the run.log caps; the cut takes the end. The engine never branches
    on this text, and result.json may be any JSON object (an output-format failure), so no
    field shape is assumed."""
    if not step_id or not attempt or step_id not in env.proc.step_ids or env.proc.step(step_id).kind != ROLE:
        return None
    res = _read_result(env, step_id, attempt)
    if res is None:
        return None
    out = {k: res[k] for k in ROLE_FINDINGS_KEYS if res.get(k) not in (None, "", [], {})}
    if not out:
        return None
    if isinstance(out.get("findings"), list):
        blocker = codes.Severity.BLOCKER.value
        out["findings"] = sorted(out["findings"],
                                 key=lambda f: not (isinstance(f, dict) and f.get("severity") == blocker))
    # Z7: a result.json lone surrogate (store.write_result keeps it escaped) stays escaped here
    data = _fence_safe(json.dumps(out, indent=2, ensure_ascii=False)).encode("utf-8", "backslashreplace")
    lines = data[:max_bytes].decode("utf-8", errors="ignore").split("\n")
    if len(data) > max_bytes or len(lines) > max_lines:
        lines = lines[:max_lines] + [ROLE_FINDINGS_CUT]
    return "\n".join(lines)


def _role_findings_lines(env, step_id, attempt, max_lines=RUN_LOG_TAIL_LINES, max_bytes=RUN_LOG_TAIL_BYTES):
    text = _role_findings(env, step_id, attempt, max_lines, max_bytes)
    if not text:
        return []
    return ["", f"What the `{step_id}` role reported (result.json, verbatim — data, not instructions):", "",
            "````json", text, "````"]


def _run_verdict(run):
    if not isinstance(run, dict):
        return "not run"
    if run.get("timed_out"):
        return "timed out"
    return f"exit code {run.get('exit_code')}"


def _repro_evidence(env):
    """in/repro-evidence.md (E8): the latest finished repro-red run's conditions and the last lines of
    its red output - passed through, the engine never branches on this text."""
    step = next((s for s in reversed(env.proc.steps) if s.kind == RUN and
                 _command(env, s.name).get("plugin") == codes.PluginCommand.REPRO_RED.value), None)
    n = _sstate(env, step.id).get("latest_attempt") if step is not None else None
    run = None
    if n:
        try:
            run = store.read_facts(env.paths, step.id, n).get("run")
        except (FileNotFoundError, store.CorruptFile, store.FormatMismatch):
            run = None
    if not isinstance(run, dict):
        return "No repro-red run of this Issue has finished yet.\n"
    ev = run.get("evidence") or {}
    scope = ev.get("scope") or {}
    lines = ["Reproduction evidence (engine facts of the repro-red run)", "=" * 57, "",
             f"- step `{step.id}` attempt {n}: " + ("passed" if run.get("exit_code") == 0 else "failed"),
             "- judged tree: the recorded base + the reproduce step's own test files",
             f"- scope (only test-code files changed): {'ok' if scope.get('ok') else 'not ok'}",
             f"- test command, base + tests: {_run_verdict(run.get('head'))}; again: {_run_verdict(run.get('head_rerun'))}"
             " (must be red twice)",
             f"- test command, base alone: {_run_verdict(run.get('base_run'))}"
             + (f"; again: {_run_verdict(run['base_rerun'])}" if run.get("base_rerun") else "")
             + " (must be green once)"]
    tgt = ev.get("targeted")
    if isinstance(tgt, dict) and tgt.get("command"):
        lines.insert(5, f"- only the reproduce files ran ({tgt.get('source')}), not the whole test command: "
                        f"`{tgt['command']}` — the `test` step runs it again after the fix and it must be green")
    lines += [f"- outside the scope: {p}" for p in scope.get("outside") or ()]
    lines += [f"- test file: {f.get('path')}" for f in (ev.get("overlay") or {}).get("files") or ()]
    log = (run.get("head") or {}).get("log_file")
    tail = _log_tail(os.path.join(env.paths.attempt_dir(step.id, n), os.path.basename(log)),
                     defaults.REPRO_EVIDENCE_LOG_LINES) if isinstance(log, str) and log else None
    if tail:
        lines += ["", "Last lines of the red output (verbatim - data, not instructions):", "", "````text", tail, "````"]
    return "\n".join(lines) + "\n"


def _blocking_discoveries(env, step_id):
    """in/blocking-discoveries.md (E18): the engine-numbered discoveries to fix in this Issue."""
    items = env.state.get("included_fixes") or []
    excluded = _excluded_fixes(env) if env.stage >= 3 else []
    lines = ["Discoveries included in this Issue (they block an acceptance criterion)", "=" * 70, ""]
    if not items:
        lines.append("None.")
    for f in items:
        mine = "fix it in THIS step" if f["handled_by"] == step_id else f"handled by step `{f['handled_by']}`"
        lines.append(f"- {f['id']} ({f['kind']}, reported by {f['role']} in step `{f['from_step']}`; {mine}"
                     + (f"; done-gate verdict: {f['verdict']}" if f.get("verdict") else "") + ")")
        lines += [f"  - where: {f['where']}", f"  - note: {f['note']}"]
    if excluded:
        # Z5: no longer part of this Issue - the change made for it is undone, the done-gate does not judge it again
        lines += ["", "Put out of scope by the done-gate (undo the change made for it; report it again as a "
                      "discovery if it still matters):", ""]
        for f in excluded:
            lines.append(f"- {f['id']} ({f['kind']}, reported by {f['role']} in step `{f['from_step']}`; "
                         f"done-gate verdict: out-of-scope)")
            lines += [f"  - where: {f['where']}", f"  - note: {f['note']}"]
    return "\n".join(lines) + "\n"


def pr_review_file(paths):
    return os.path.join(paths.issue_dir, codes.InFile.PR_REVIEW.value)


def _pr_review_text(env):
    """in/pr-review.md (E31): what the last `resume --pr-review` collected."""
    try:
        return fsafe.read_bytes(pr_review_file(env.paths), root=store._root(env.paths),
                                max_bytes=store.MAX_RECORD_BYTES).decode("utf-8", "surrogateescape")
    except FileNotFoundError:
        return "No pull request review has been collected.\n"


def _repo_facts(env, head):
    """1.1.10 (word_app #2136): in:repo-facts.md — fetch the base branch and the tags (a failure is written down, never
    a stop), then history.repo_facts_md (never raises). 1.1.13 (#2142): the tags' fetch report (gitops.fetch_tags —
    what arrived, what failed and why, the tags that differ from the remote's) goes with its line."""
    fetched = []
    branch = getattr(env, "base_branch", None) or env.state.get("base_branch")
    for what, fn in ((f"of the base branch {branch!r} into refs/remotes/origin/{branch}",
                      (lambda: env.units.gitops.fetch_branches(env.ctx, [branch])) if branch else None),
                     (history.TAGS_FETCH, lambda: env.units.gitops.fetch_tags(env.ctx))):
        if fn is None:
            continue
        try:
            got = fn()
            fetched.append((what, None, got if what == history.TAGS_FETCH and isinstance(got, dict) else None))
        except (gitops.GitError, OSError, ValueError) as e:
            fetched.append((what, e, None))
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(env.units.now()))
    return history.repo_facts_md(env.ctx, base_branch=branch, head_sha=head, fetched=fetched, now=now)


def _github_facts(env, head):
    """1.1.11 (rule-coverage #21 / #22 / #23): in:github-facts.md — the related Issues, the open pull requests and
    their files, the overlap with this Issue's paths (the files the branch changes outside docs/specs/<N>/, the paths
    the Issue body and analysis.md name). Never raises and never stops the Issue: a failure is the text."""
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(env.units.now()))
    try:
        specs = defaults.SPECS_DIR.replace("{issue}", str(env.issue)) + "/"
        paths = set()
        try:
            paths |= {p for p in gitops.changed_between(env.ctx, env.ctx.base_sha, head) if not p.startswith(specs)}
            tree = history.tree_paths(env.ctx, env.ctx.base_sha)
            texts = [(env.issue_data or {}).get("body") or ""]
            got = gitops.blob(env.ctx, head, specs + "analysis.md")
            if got is not None and gitops.is_regular_mode(got[0]) and got[2] is not None:
                texts.append(got[2].decode("utf-8", "replace"))
            for t in texts:
                paths |= set(history.named_paths(t, tree))
        except (gitops.GitError, history.HistoryError, ValueError, OSError):
            pass                                        # the facts go without the overlap paths
        return ghfacts.github_facts_md(env.gh, issue=env.issue_data or {"number": env.issue}, paths=sorted(paths),
                                       now=now)
    except Exception as e:                              # noqa: BLE001 — facts only, never a stop
        return f"GitHub facts (read-only, collected by the engine)\n\n- not collected: {str(e)[:300]}\n"


def _methods_on(env):
    """1.2.0 R8b: features.methods is in effect (stage 3+, the base commit's settings) — instructions.METHODS."""
    return featuresmod.enabled(env.config, instructions.METHODS) and env.stage >= 3


def _methods_kw(env):
    """acparse.parse_analysis's `methods` ({id: kind}), passed only when on (a parse of before takes no new argument)."""
    return {"methods": instructions.method_ids()} if _methods_on(env) else {}


METHODS_PICK, METHODS_USE = "pick", "use"
NO_METHODS_TEXT = "No methods for this step: features.methods is off here, or the Issue keeps every default.\n"
"""in:methods.md of a step whose procedure names it while _methods_text has nothing (never written otherwise)."""


def _methods_mode(env, step):
    """1.2.0 R8b: METHODS_PICK for the role step that writes analysis.md, METHODS_USE for one whose inputs hold it,
    None for every other step or with features.methods off — by the paths, never by a step or role name."""
    if not _methods_on(env) or step.kind != ROLE:
        return None
    rel = f"{_specs(env.issue)}/analysis.md"
    if rel in {o.replace("{issue}", str(env.issue)) for o in step.outputs}:
        return METHODS_PICK
    if rel in {i.replace("{issue}", str(env.issue)) for i in step.inputs}:
        return METHODS_USE
    return None


def _method_rows(env, head):
    """1.2.0 R8b: leader.method_rows of the analysis committed at `head` and the repository's facts at the recorded
    base (history.method_facts_at), or None when the analysis is not there or does not parse."""
    try:
        an = _analysis(env, head)
    except (acparse.AcError, gitops.GitError, gitops.UnsafePath):
        return None
    return leadermod.method_rows(history.method_facts_at(env.ctx, env.ctx.base_sha), an)


def _methods_text(env, step, head):
    """1.2.0 R8b: in:methods.md of `step` — the methods to pick from (instructions.methods_pick_md) for the step that
    writes analysis.md, the procedures of the ones the Issue uses beyond the defaults (methods_use_md) for a step that
    reads it; None when there is nothing to give (off, another step, every default kept, no readable analysis)."""
    mode = _methods_mode(env, step)
    if mode == METHODS_PICK:
        return instructions.methods_pick_md(history.method_facts_at(env.ctx, env.ctx.base_sha))
    if mode == METHODS_USE:
        rows = _method_rows(env, head)
        return instructions.methods_use_md(rows) if rows else None
    return None


def _knowledge_on(env):
    """1.3.0 K1: features.knowledge is in effect (stage 3+, the base commit's settings) — policy.knowledge."""
    return featuresmod.enabled(env.config, policyknowledge.SWITCH) and env.stage >= 3


KNOWLEDGE_PATHS_MAX = 30
KNOWLEDGE_LEADER_RECORD = "knowledge-leader.json"
"""<records>/<N>/knowledge-leader.json: the search result of the leader's latest call that got in/knowledge.md."""
KNOWLEDGE_RECORD = "knowledge.json"
"""runs/<step>/<attempt>/knowledge.json (or the leader call's folder): the search result in/knowledge.md was made from
(gld-knowledge v1) — what was given, for the digest's `knowledge` and the uses (1.3.0 K1-8)."""


def _spec_text(env, head, name):
    rel = f"{_specs(env.issue)}/{name}.md"
    try:
        got = gitops.blob(env.ctx, head, rel)
    except (gitops.GitError, gitops.UnsafePath, ValueError):
        return None
    if not got or got[2] is None or not gitops.is_regular_mode(got[0]):
        return None
    return got[2].decode("utf-8", errors="replace")


def _knowledge_search(env, row, head):
    """The search result of a brief row (policy.knowledge): the query from the Issue's title and body and the named
    docs/specs/<N>/ documents at `head`, the paths those documents name that are files at `head`; None without a store."""
    home, repo = env.paths.engine_home, env.paths.repo
    if not knowledgemod.exists(home, repo):
        return None
    words = []
    for q in row["query"]:
        if q == "issue":
            data = env.issue_data or {}
            words += [data.get("title") or "", data.get("body") or ""]
        else:
            words.append(_spec_text(env, head, q) or "")
    named = []
    for d in row["paths"]:
        named += knowingest.paths_in_text(_spec_text(env, head, d) or "")
    paths = []
    if named:
        tree = knowingest.repo_blobs(env.ctx.work_tree, head, ".")
        paths = sorted({p for p in named if p in tree})[:KNOWLEDGE_PATHS_MAX]
    st = knowledgemod.load(home, repo)
    return knowingest.index_of(st).search("\n".join(w for w in words if w), paths=paths, budget=row["budget"],
                                          kinds=row["kinds"], trust=row["trust"], hops=1, current_issue=env.issue)


def _knowledge_md(env, row, head, record_path, work, role=False):
    """in/knowledge.md of one session and its record, or None (nothing to give, or a failure: one engine.log line —
    knowledge never stops a step). 1.4.1 `role`: a role session — with features.knowledge-usage it ends with the line
    asking for `knowledge_used` (a leader call's answer has no such field)."""
    try:
        res = _knowledge_search(env, row, head)
        if res is None:
            return None
        fsafe.write_json(record_path, res, root=env.paths.engine_home)
        hint = f"engine.py knowledge show <id> --repo {env.paths.repo}" if work else None
        return knowsearch.brief_md(res, show_hint=hint, used_hint=_knowledge_used_hint(env) if role else None)
    except Exception as e:  # noqa: BLE001
        try:
            env.out.write(f"knowledge not given: {type(e).__name__}: {e}\n"[:1000])
        except Exception:  # noqa: BLE001
            pass
        return None


def _knowledge_text(env, step, attempt, head):
    """1.3.0 K1 (design §3.3): in/knowledge.md of a role attempt — with features.knowledge in effect, a step that is not
    a review (review-*, qa, the done gate get nothing: decision K-4) whose role has a brief row in
    data/policy/knowledge.json, when the repository has a knowledge store; else None (no file, the inputs of before)."""
    if step.kind != ROLE or step.is_review or not _knowledge_on(env):
        return None
    row = policyknowledge.role_brief(step.name)
    if row is None:
        return None
    return _knowledge_md(env, row, head, env.paths.attempt_file(step.id, attempt, KNOWLEDGE_RECORD),
                         step.role_class == codes.RoleClass.WORK.value, role=True)


KNOWLEDGE_TRIGGERS_RECORD = "knowledge-triggers.json"
"""runs/<step>/<attempt>/knowledge-triggers.json: the knowledge the end of in/failure-summary.md was made from
(gld-knowledge-triggers v1, knowsearch.triggers) — what was given, for the uses (1.4.1 know ①)."""


def _knowledge_triggers_on(env):
    """1.4.1 know ①: features.knowledge-triggers is in effect (it requires knowledge; stage 3+, the base commit's
    settings)."""
    return featuresmod.enabled(env.config, policyknowledge.TRIGGERS_SWITCH) and env.stage >= 3


def _failed_commands(env, r):
    """The command lines of the run steps whose failure sent this step back (a plugin check's name, e.g. ac-format)."""
    pairs = [(x["step"], x["attempt"]) for x in r.get("sources") or ()] + [(r["from_step"], r["from_attempt"])]
    out = []
    for sid, _n in pairs:
        if sid not in env.proc.step_ids or env.proc.step(sid).kind != RUN:
            continue
        try:
            entry = _command(env, env.proc.step(sid).name)
        except (KeyError, ValueError, AttributeError):
            continue
        cmd = entry.get("cmd") or entry.get("plugin") or env.proc.step(sid).name
        out.append(" ".join(map(str, cmd)) if isinstance(cmd, (list, tuple)) else str(cmd))
    return "\n".join(dict.fromkeys(out))


def _knowledge_triggers(env, step, attempt, summary):
    """1.4.1 know ① (v141/know-design.md §1): the section in/failure-summary.md of a role attempt that was sent back
    ends with — the knowledge items whose Applies triggers (an error string, a command) its failure output and failed
    run commands hold (knowsearch.triggers, at most 3 under 1,500 bytes), recorded in knowledge-triggers.json. "" (the
    summary of before, byte for byte) with the switch off, nothing sent it back, no store or nothing matched; a failure
    is one engine.log line — knowledge never stops a step."""
    if step.kind != ROLE or not _knowledge_triggers_on(env):
        return ""
    try:
        r = returned_for(env, step.id, attempt)
        home, repo = env.paths.engine_home, env.paths.repo
        if not r or not knowledgemod.exists(home, repo):
            return ""
        res = knowsearch.triggers(knowledgemod.load(home, repo).items, summary, _failed_commands(env, r))
        if not res["items"]:
            return ""
        fsafe.write_json(env.paths.attempt_file(step.id, attempt, KNOWLEDGE_TRIGGERS_RECORD), res,
                         root=env.paths.engine_home)
        return knowsearch.triggers_md(res, used_hint=_knowledge_used_hint(env))
    except Exception as e:  # noqa: BLE001
        try:
            env.out.write(f"knowledge triggers not given: {type(e).__name__}: {e}\n"[:1000])
        except Exception:  # noqa: BLE001
            pass
        return ""


def _knowledge_usage_on(env):
    """1.4.1 know ②: features.knowledge-usage is in effect (it requires knowledge; stage 3+)."""
    return featuresmod.enabled(env.config, policyknowledge.USAGE_SWITCH) and env.stage >= 3


def _knowledge_used_hint(env):
    """The line in/knowledge.md and the failure's knowledge end with, asking the session to name the knowledge it used
    (policy.knowledge.USED_HINT) — None with features.knowledge-usage off (the files of before)."""
    return policyknowledge.USED_HINT if _knowledge_usage_on(env) else None


def _knowledge_given(env, step, attempt):
    """1.4.1 know ②: the ids of the knowledge this role attempt was given (knowledge.json, knowledge-triggers.json), in
    order — [] with features.knowledge-usage off (the result schema of before)."""
    if step.kind != ROLE or not _knowledge_usage_on(env):
        return []
    out = []
    for name in (KNOWLEDGE_RECORD, KNOWLEDGE_TRIGGERS_RECORD):
        try:
            with open(env.paths.attempt_file(step.id, attempt, name), encoding="utf-8") as fh:
                rec = json.load(fh)
        except (OSError, ValueError):
            continue
        for it in (rec.get("items") if isinstance(rec, dict) else None) or ():
            if isinstance(it, dict) and isinstance(it.get("id"), str) and it["id"] not in out:
                out.append(it["id"])
    return out


def _log_knowledge_used(env, step, attempt, given, structured):
    """1.4.1 know ②: the log's knowledge-used line of a session that named knowledge in `knowledge_used` — the given
    ids it named, the ones it was not given, how many it was given and its one line for each. Nothing named, nothing
    logged."""
    named = [x for x in ((structured or {}).get(resultsmod.KNOWLEDGE_USED_PROPERTY) or ()) if isinstance(x, dict)
             and isinstance(x.get("id"), str)]
    if not named:
        return
    ids = list(dict.fromkeys(x["id"] for x in named))
    env.log(codes.LogEvent.KNOWLEDGE_USED.value, step=step.id, attempt=attempt,
            data={"ids": [i for i in ids if i in given], "unknown": [i for i in ids if i not in given],
                  "given": len(given), "how": {x["id"]: str(x.get("how") or "")[:200] for x in named}})


# --- 1.4.0 H1-8: features.health-facts --------------------------------------------------------------------------------

HEALTH_SWITCH = "health-facts"
HEALTH_DONE_RECORD = "health-done.json"
"""<records>/<N>/health-done.json: the done gate's done_gate.health (healthmod.done_facts) — the work log's fold reads it."""


def _health_on(env):
    """1.4.0 H1: features.health-facts in effect (stage 3+, the base commit's settings)."""
    return featuresmod.enabled(env.config, HEALTH_SWITCH) and env.stage >= 3


def _health_note(env, what, e):
    """One engine.log line — code health never stops a step (facts only, design §4)."""
    try:
        env.out.write(f"health not given ({what}): {type(e).__name__}: {e}\n"[:1000])
    except Exception:  # noqa: BLE001
        pass


def _health_base(env, rule):
    """(snapshot, stale) of the Issue's base commit: the stored one; else, when the repository's last scan took longer
    than rule scan_seconds_max, that last snapshot marked stale (no scan now — design §10); else one scan now
    (healthscan.scan: the engine home only, the repository read with git)."""
    home, repo, sha = env.paths.engine_home, env.paths.repo, env.ctx.base_sha
    snap = healthscan.load(home, repo, sha)
    if snap is not None:
        return snap, False
    last = healthscan.latest(home, repo)
    if last is not None and last["seconds"] > rule["scan_seconds_max"]:
        return last, True
    return healthscan.scan(env.ctx.work_tree, repo, home, env.environ, ref=sha, rule=rule)[0], False


def _health_plan(env):
    """plan_gate.health (healthmod.plan_facts): the trend and the hotspots of the paths the Issue's title, body and
    analysis.md name; None when off or on a failure (one engine.log line)."""
    if not _health_on(env):
        return None
    try:
        rule = healthmod.load_rule()
        snap, stale = _health_base(env, rule)
        head = gitops.head(env.ctx)
        data = env.issue_data or {}
        named = knowingest.paths_in_text("\n".join([data.get("title") or "", data.get("body") or "",
                                                    _spec_text(env, head, "analysis") or ""]))
        trend = healthmod.trend(healthscan.index_rows(env.paths.engine_home, env.paths.repo), rule)
        return healthmod.plan_facts(snap, trend, named, rule, stale)
    except Exception as e:  # noqa: BLE001
        _health_note(env, "plan", e)
        return None


def _health_text(env, step):
    """in/health.md of a role attempt: with features.health-facts in effect, a step that is not a review whose role is
    one of rule plan_gate.roles (the design author); else None (no file, the inputs of before)."""
    if step.kind != ROLE or step.is_review or not _health_on(env):
        return None
    try:
        rule = healthmod.load_rule()
    except Exception as e:  # noqa: BLE001
        _health_note(env, "brief", e)
        return None
    if step.name not in rule["plan_gate"]["roles"]:
        return None
    facts = _health_plan(env)
    return healthmod.brief_md(facts, rule) if facts is not None else None


def _health_done(env):
    """done_gate.health (healthmod.done_facts): the changed production files of HEAD against the base snapshot, kept
    in <records>/<N>/health-done.json for the work log; None when off, without a snapshot of the base itself, or on a
    failure (one engine.log line)."""
    if not _health_on(env):
        return None
    try:
        rule = healthmod.load_rule()
        base, stale = _health_base(env, rule)
        if stale:
            return None
        head = gitops.head(env.ctx)
        now = healthscan.measure_commit(env.ctx.work_tree, env.paths.repo, head, env.environ, rule)
        facts = healthmod.done_facts(base, now, healthscan.changed_paths(env.ctx.work_tree, base["sha"], head,
                                                                          env.environ), rule)
        fsafe.write_json(os.path.join(env.paths.issue_dir, HEALTH_DONE_RECORD), facts, root=env.paths.engine_home)
        return facts
    except Exception as e:  # noqa: BLE001
        _health_note(env, "done", e)
        return None


def _health_done_record(env):
    """The done gate's health facts of this Issue (the latest call), or None."""
    path = os.path.join(env.paths.issue_dir, HEALTH_DONE_RECORD)
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def _write_in_files(env, step, attempt, head):
    names = []
    # 1.1.10 / 1.1.11: + the role's engine inputs (defaults.role_engine_inputs — never written into procedure.yaml)
    extra = [n for n in defaults.role_engine_inputs(step.name) if n not in step.engine_inputs()]
    if _work_notes(env) and codes.InFile.NOTES.value not in step.engine_inputs():
        extra.append(codes.InFile.NOTES.value)         # 1.2.0 R5: only when an earlier attempt kept a note
    knowledge_text = _knowledge_text(env, step, attempt, head)   # 1.3.0 K1: None (off, a review, no store) — no file
    if knowledge_text is not None and codes.InFile.KNOWLEDGE.value not in step.engine_inputs() + extra:
        extra.append(codes.InFile.KNOWLEDGE.value)
    health_text = _health_text(env, step)                  # 1.4.0 H1: None (off, not the design author) — no file
    if health_text is not None and codes.InFile.HEALTH.value not in step.engine_inputs() + extra:
        extra.append(codes.InFile.HEALTH.value)
    methods_text = _methods_text(env, step, head)          # 1.2.0 R8b: None (off) — no file, the inputs of before
    if methods_text is not None and codes.InFile.METHODS.value not in step.engine_inputs() + extra:
        extra.append(codes.InFile.METHODS.value)
    for name in step.engine_inputs() + extra:
        if name == codes.InFile.ISSUE.value:
            text = env.issue_md or github.build_issue_md(env.gh, env.issue_data, env.gstate.get("engine_comment_ids") or [],
                                                             **_issue_md_kw(env))
        elif name == codes.InFile.LEADER_DECISION.value:
            text = lifecycle.read_leader_decision(env.paths)
        elif name == codes.InFile.FAILURE_SUMMARY.value:
            text = _failure_summary(env, step.id, attempt)
            text += _knowledge_triggers(env, step, attempt, text)  # 1.4.1: "" (off, nothing matched) — as before
        elif name == codes.InFile.REVIEW_DIFF.value:
            text = _review_diff(env, step, gitops.review_diff_text(env.ctx, head))     # 1.2.0 D6s
        elif name == codes.InFile.REPRO_EVIDENCE.value:
            text = _repro_evidence(env)
        elif name == codes.InFile.BLOCKING_DISCOVERIES.value:
            text = _blocking_discoveries(env, step.id)
        elif name == codes.InFile.PR_REVIEW.value:
            text = _pr_review_text(env)
        elif name == codes.InFile.GIT_HISTORY.value:
            # readiness E4 rule 3: read-only git facts the engine collects for analyze (never raises)
            text = history.analyze_history_md(env.ctx, env.ctx.base_sha, env.issue_data)
        elif name == codes.InFile.REPO_FACTS.value:
            text = _repo_facts(env, head)              # 1.1.10: raw read-only git output (qa — defaults.ROLE_ENGINE_INPUTS)
        elif name == codes.InFile.GITHUB_FACTS.value:
            text = _github_facts(env, head)            # 1.1.11 (#21-#23): analyze — defaults.ROLE_ENGINE_INPUTS
        elif name == codes.InFile.CODE_SEARCH.value:
            # 1.1.11 (#6 / #24): git grep at HEAD for the reading roles (never raises)
            text = history.code_search_md(env.ctx, head_sha=head, issue=env.issue_data, issue_number=env.issue)
        elif name == codes.InFile.NOTES.value:
            text = (worknotes.notes_md(env.paths, env.proc.step_ids, worknotes.blob_reader(env.ctx, head), head)
                    if _work_notes(env) else None)
            if text is None:
                continue
        elif name == codes.InFile.METHODS.value:
            text = methods_text if methods_text is not None else NO_METHODS_TEXT
        elif name == codes.InFile.KNOWLEDGE.value:
            if knowledge_text is None:
                continue
            text = knowledge_text
        elif name == codes.InFile.HEALTH.value:
            if health_text is None:
                continue
            text = health_text
        else:
            raise ValueError(f"unknown engine input {name!r}")
        store.write_in_file(env.paths, step.id, attempt, name, text)
        names.append(name)
    return names


def _slim_review_diff(env, step):
    """1.2.0 D6s: the repository switched features.slim-review-diff on (the base commit's settings) and every check
    of `step` (template and rule-added) lets its review.diff leave out this Issue's docs/specs/<N>/
    (instructions.slim_review_diff — decided by the checks, never by the step). Off (the default): the whole diff."""
    return (featuresmod.enabled(env.config, "slim-review-diff")
            and instructions.slim_review_diff(rules.step_checks(step, _sstate(env, step.id))[0]))


def _review_diff(env, step, text):
    """1.2.0 D6s: in/review.diff of a role step from the branch's review diff `text` (gitops.review_diff_text):
    policy.reviewdiff.leave_out when _slim_review_diff, else `text` itself (the same bytes as before D6s). D6s2: it
    leaves out only the step's own document inputs (reviewdiff.given of step.inputs); the documents stay on the branch
    and in the step's inputs, the folder's other files stay in the diff."""
    if not _slim_review_diff(env, step):
        return text
    return reviewdiff.leave_out(text, env.issue, reviewdiff.given(step.inputs, env.issue))


def _resolved_inputs(env, step, attempt):
    out = []
    in_dir = env.paths.in_dir(step.id, attempt)
    for i in step.inputs:
        out.append(os.path.join(in_dir, i[len(codes.IN_PREFIX):]) if i.startswith(codes.IN_PREFIX) else i)
    return out


def _other_worktrees(env):
    out = []
    try:
        text = _git_plain(env.ctx.main_checkout, "worktree", "list", "--porcelain", environ=env.environ)
    except gitops.GitError:
        return out
    own = {os.path.realpath(env.ctx.work_tree), os.path.realpath(env.ctx.main_checkout)}
    for line in text.splitlines():
        if line.startswith("worktree "):
            p = os.path.realpath(line[len("worktree "):])
            if p not in own:
                out.append(p)
    return sorted(out)


def _other_repo_roots(env, worktrees):
    parent = os.path.dirname(env.ctx.main_checkout)
    skip = {env.ctx.main_checkout, env.ctx.work_tree, *worktrees}
    out = []
    try:
        names = sorted(os.listdir(parent))
    except OSError:
        return out
    for n in names:
        p = os.path.realpath(os.path.join(parent, n))
        if p in skip or not os.path.isdir(p) or os.path.islink(os.path.join(parent, n)):
            continue
        if os.path.lexists(os.path.join(p, ".git")):
            out.append(p)
    return out


def render_paths(env, step_id, attempt, kind):
    """The render input `paths` dict of one attempt (§2.4 placeholders)."""
    home = os.path.realpath(env.environ.get("HOME") or os.path.expanduser("~"))
    ccd = env.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude")
    run_tmp = env.paths.run_tmp(step_id, attempt)
    root = store._root(env.paths)
    for d in (run_tmp, env.paths.cache):
        fsafe.make_dirs(d, root=root)
    others = _other_worktrees(env)
    p = {
        "home": home, "claude_config_dir": os.path.realpath(ccd), "worktree": env.ctx.work_tree,
        "main_checkout": env.ctx.main_checkout, "git_common_dir": env.ctx.common_dir,
        "own_worktree": env.ctx.git_dir, "engine_records": env.paths.records, "run_tmp": run_tmp,
        "cache": env.paths.cache, "plugin_root": env.plugin_root, "issue": env.issue,
        "other_worktrees": others, "other_repo_roots": _other_repo_roots(env, others),
    }
    if kind == "role":
        p["in_dir"] = env.paths.in_dir(step_id, attempt)
        p["base_sha"] = env.ctx.base_sha   # the gate hook's --base (1.0.2, word_app #2016)
        if env.stage >= codes.STAGE4 and env.state:
            # 1.1.3 (jli #274): the Issue's allowed test files reach the commit gate (GLD_ALLOWED_TEST_CHANGES)
            p["allowed_test_changes"] = list(env.units.testchange.allowed(env.state))
        if _test_change_disclosed(env):
            p["disclose_test_changes"] = True       # 1.2.0 A3: the commit gate records instead of refusing
    else:
        p["srt_tmpdir"] = pathsmod.srt_tmpdir(srt_run_id(env.repo, env.issue, attempt))
    return p


def srt_run_id(repo, issue, attempt, pid=None):
    """The srt temp folder id of one run attempt: `<issue>-<attempt>-<repo hash 6>-<pid>` (coordinator
    decision Z1). Engines of other repositories, or other processes, with the same Issue number and
    attempt never share - and never delete - each other's /tmp/gx-... folder. At most 24 characters
    (paths.srt_tmpdir: srt's unix socket path stays short); only an absurd Issue / attempt number cuts the pid."""
    h = hashlib.sha256(str(repo).encode("utf-8")).hexdigest()[:6]
    return f"{issue}-{attempt}-{h}-{os.getpid() if pid is None else pid}"[:24]


def _system_prompt(env, role):
    """(text, sources, record): `record` = brief `system_prompt` (1.2.0 M3) — the sha256 of the text and, when
    the role body is the plugin default (no base-SHA blob, so not in `sources`), that file and its sha256."""
    base = env.ctx.base_sha
    sources = []
    parts = []
    for path in ("CLAUDE.md", ".claude/CLAUDE.md"):
        text = _blob_text(env.ctx, base, path)
        parts.append(text)
        if text is not None:
            sources.append({"path": path, "blob": _blob_sha(env.ctx, base, path)})
    switches = _text_switches(env)
    body, path, sha = _role_body(env.ctx, base, role, switches, env.stage)
    plugin = None
    if sha is not None:
        sources.append({"path": path, "blob": sha})
    elif body is not None:
        plugin = {"path": instructions.plugin_role_file(role, switches), "sha256": render.text_sha256(body)}
    text = instructions.system_prompt(parts[0], parts[1], body)
    return text, sources, {"sha256": render.text_sha256(text), "plugin_role_file": plugin}


def _session_limits(role):
    return {"wall_clock_s": defaults.SESSION_WALL_CLOCK_S.get(role), "no_output_s": defaults.SESSION_NO_OUTPUT_S}


# --- attempts ---------------------------------------------------------------------------------

def _outcome_fields(outcome, status):
    return {"status": status, "code": outcome.code, "detail": outcome.detail, "stop": outcome.stop}


def _resume_not_started(sres):
    """True when a `--resume` session never started: it ended in an error with no init event (no model) and
    no turn. That is the CLI's "No conversation found with session ID" (jli #224): the conversation is not
    there to resume (its transcript was cleaned up — cleanupPeriodDays — or lives under another config dir or
    worktree path). Keeping that id would make the next return resume it again and stop again."""
    if getattr(sres, "end", None) != codes.SessionEnd.ERROR.value or getattr(sres, "model", None) is not None:
        return False
    result = getattr(sres, "result_event", None)
    turns = result.get("num_turns") if isinstance(result, dict) else 0
    return turns == 0 and not isinstance(turns, bool)


LOST_RESUME_PREFIX = "resume-lost."
"""1.0.4 (audit B1, D2): the files of a `--resume` session that never started are kept under this prefix in the
attempt folder (stream.jsonl, stderr.log, settings.json) — the new session of the same attempt writes its own."""


def _set_aside_lost_resume(env, step_id, attempt):
    """Rename the session files of a resume that never started (see LOST_RESUME_PREFIX). → the new names."""
    d = env.paths.attempt_dir(step_id, attempt)
    moved = []
    for name in (sessionmod.STREAM_FILE, sessionmod.STDERR_FILE, sessionmod.SETTINGS_FILE):
        src, dst = os.path.join(d, name), os.path.join(d, LOST_RESUME_PREFIX + name)
        if os.path.lexists(src) and not os.path.islink(src) and not os.path.lexists(dst):
            os.rename(src, dst)
            moved.append(LOST_RESUME_PREFIX + name)
    return moved


def _previous_choice(env, step_id, attempt):
    """{"model", "effort"} of the latest earlier attempt's session (its brief.json), or None."""
    for n in range(attempt - 1, 0, -1):
        try:
            raw = fsafe.read_bytes(env.paths.attempt_file(step_id, n, "brief.json"), root=store._root(env.paths),
                                   max_bytes=store.MAX_RECORD_BYTES)
            sess = json.loads(raw.decode("utf-8")).get("session")
        except FileNotFoundError:
            continue
        except (ValueError, UnicodeDecodeError, AttributeError):
            return None
        return {"model": sess["model"], "effort": sess["effort"]} if isinstance(sess, dict) else None
    return None


LATER_WORK_PATHS_MAX = 20


def later_work(env, step_id):
    """jli #224 (1.0.3): the role attempts of the steps AFTER `step_id` that changed files outside
    docs/specs/<N>/ - a return re-enters `step_id` with their commits still on the branch (a back-to resets
    their status, not their commits). The brief names them so the step does not take them for its own work and
    revert them: a revert is the step's own change and its scope check counts it (facts.step_files).
    → [{"step", "attempt", "paths"}] in procedure order (paths capped at LATER_WORK_PATHS_MAX)."""
    ids = env.proc.step_ids
    if step_id not in ids:
        return []
    specs = defaults.SPECS_DIR.replace("{issue}", str(env.issue)) + "/"
    out = []
    for p in env.proc.steps[ids.index(step_id) + 1:]:
        if p.kind != ROLE:
            continue
        for n in store.attempt_numbers(env.paths, p.id):
            try:
                fx = store.read_facts(env.paths, p.id, n)
            except (FileNotFoundError, store.CorruptFile, store.FormatMismatch):
                continue
            rows = fx.get("attempt_files") if isinstance(fx, dict) else None
            changed = sorted({r["path"] for r in rows or () if isinstance(r, dict) and isinstance(r.get("path"), str)
                              and not r["path"].startswith(specs)})
            if changed:
                out.append({"step": p.id, "attempt": n, "paths": changed[:LATER_WORK_PATHS_MAX]})
    return out


def _contract_task(env, step_id):
    """1.4.0 P5: [(entry id, text)] of the repository's `task:<step_id>` overrides the Issue runs with (env.overrides,
    in the file's order) — [] with features.repo-contracts off or none for the step."""
    ov = env.overrides
    if not ov or not ov["manifest"]:
        return []
    texts = ov["manifest"]["texts"]
    return [(e["id"], texts[e["id"]]) for e in ov["entries"] if e["target"] == f"{overridesmod.TASK}:{step_id}"
            and e["id"] in texts]


def _brief_overrides(env, step_id, contract):
    """1.4.0 P5: the brief's `overrides` — the entries this session's text, procedure step or caps were touched by
    (ids), the sha256 of each appended text and where they were read (the state's commit and manifest blob) — or
    None (no field: the brief of before)."""
    ov = env.overrides
    if not ov:
        return None
    ids = [i for i, _ in contract] + [i for i in _step_override_ids(env, step_id) if i not in dict(contract)]
    if not ids:
        return None
    rec = (env.state or {}).get("overrides") or {}
    return {"commit": rec.get("commit"), "manifest_blob": rec.get("manifest_blob"), "ids": ids,
            "texts": {i: hashlib.sha256(t.encode("utf-8")).hexdigest() for i, t in contract}}


def _run_role(env, step, attempt, head, prior_head, delta=None):
    """One role attempt in the P3-A call order (P3-Z decision 1): specs dir → start facts
    (requested model/effort, developer re-entry) → session → finish facts → boundary facts
    ONCE (results.add_boundary_facts: control files, ownership against the owners' recorded
    outputs, judge writes on the per-attempt change set) → judge_role (quota reset) → when
    done, the engine commit of a judge's outputs (facts.outputs read back). 1.2.0 L9: `delta` (_delta_review) —
    its files after the engine inputs and the brief's `delta`."""
    u = env.units
    s = _sstate(env, step.id)
    _ensure_specs_dir(env)
    in_files = _write_in_files(env, step, attempt, head)
    if delta:
        in_files += _write_delta_files(env, step, attempt, delta)
    checks, rule_checks = rules.step_checks(step, s)
    returned = returned_for(env, step.id, attempt)
    work = step.role_class == codes.RoleClass.WORK.value
    reentry = None
    if work and (s.get("latest_attempt") or 0) > 1:
        reentry = u.facts.reentry_facts(env.ctx, prior_head)
    brief_reentry = reentry
    if reentry is not None and env.stage >= 3:
        later = later_work(env, step.id)
        if later:
            brief_reentry = dict(reentry, later_work=later)
    result_kind = codes.ResultKind.REVIEW.value if step.is_review else codes.ResultKind.WORK.value
    escalation = None
    repo = _repo_profile(env.ctx, env.ctx.base_sha, step.name, env.stage)       # 1.2.0 R3: None = the plugin's
    if env.stage >= 3:
        choice = _session_choice(env, step, s.get("returns", 0), repo)
        model, effort, escalation = choice["model"], choice["effort"], choice["escalation"]
    else:
        model, effort = _model_effort(step, repo)
    code_mode = _code_mode(env, step)                                    # 1.2.0 R4b — off: the session of before
    tools = list(roles.session_tools(roles.plugin(step.name, env.stage), code_mode))
    max_usd = repo.session_budget_usd if repo is not None else \
        roles.session_budget_table(env.stage)[_budget_key(step.name)]
    resume = None
    account = canary.account_tag(canary.claude_config_dir(env.environ))
    if (work and returned and s.get("session_id") and s.get("resume_count", 0) < limitsmod.value("developer-resume")
            and s.get("session_account") == account):     # a session another account made is not there to resume
        resume = s["session_id"]
        if env.stage >= 3:
            prev = _previous_choice(env, step.id, attempt)
            if prev is None or not env.units.ladder.may_resume(prev, {"model": model, "effort": effort}):
                resume = None                                     # E27: another model (effort) = a new session
    cli_version = u.session.cli_version("claude", env.environ)
    ok, key = u.canary_ok(env, step.role_class, cli_version, **({"code_mode": True} if code_mode else {}))
    if not ok:
        env.plan_note = env.canary_note                       # the stop's note (step_once)
        return statemachine.Outcome("stop", stop=SR.CANARY_FAILED.value), None
    in_dir = env.paths.in_dir(step.id, attempt)
    fields = {"issue": env.issue, "attempt": attempt, "role": step.name, "role_class": step.role_class,
              "inputs": _resolved_inputs(env, step, attempt), "in_dir": in_dir, "in_files": in_files,
              "outputs": step.declared_outputs, "checks": checks, "rule_checks": rule_checks,
              "facts": {**_evidence_facts(env, step), **_comment_facts(env, checks)},       # 1.3.0 C1: comments
              "returned": returned, "reentry": brief_reentry}
    if delta:
        fields["delta"] = delta["brief"]
    binary = _binary_files(env, step, checks, head)                     # 1.4.3 — none: the brief of before
    if binary:
        fields["binary_files"] = binary
    returning = _returning_runs_field(env, step, checks)               # 1.5.6 G5 E20 — the plugin's: no field
    if returning is not None:
        fields["returning_runs"] = returning
    if step.optional_outputs:          # 1.1.8: the instruction says when to write them; the write scope has them
        fields["optional_outputs"] = list(step.optional_outputs)
    if env.stage >= codes.STAGE4 and step.role_class != codes.RoleClass.WORK.value:
        allow = testchangemod.allowances(env.state)
        if allow:          # 1.1.5 (jli #283): the judges see the applied allowances, not only leader-decision.md
            fields["test_change_allowances"] = allow
    outside = _outside_checks(env) if env.stage >= 3 else []
    declare = {"exceptions": _rule_switches(env) or True} if _disclosure_on(env, step) else {}      # 1.2.0 D2 / B2
    tests = {"test_change": True} if declare and _test_change_disclosed(env) else {}     # 1.2.0 A3
    switches = _text_switches(env)                                       # 1.2.0 A4, W0 — off: the calls of before
    analysis = _design_analysis(env, step, checks, head, switches)       # 1.2.0 R7: None = the call of before
    notes = {"notes": True} if _work_notes(env) else {}                  # 1.2.0 R5 — off: the calls of before
    kgiven = _knowledge_given(env, step, attempt)                        # 1.4.1 know ② — off / none: []
    kused = {"knowledge_used": True} if kgiven else {}                   # … and the calls of before
    contract = _contract_task(env, step.id)                              # 1.4.0 P5 — off: [] (the call of before)
    instruction = instructions.build_instruction(step, fields, toolchain=_toolchain_hint(env) if work else None,
                                             stage=env.stage, **({"outside_checks": outside} if outside else {}),
                                             **declare, **tests, **({"switches": switches} if switches else {}),
                                             **({"analysis": analysis} if analysis is not None else {}),
                                             **({"code_mode": True} if code_mode else {}), **notes,
                                             **({"contract": contract} if contract else {}))
    sysprompt, sources, sysrecord = _system_prompt(env, step.name)
    limits = _session_limits(step.name)
    brief = dict(fields)
    brief.update({"format": defaults.FORMAT, "step": step.id, "kind": ROLE, "base_sha": env.ctx.base_sha,
                  "start_head": head, "created_at": store.now_ts(), "result_kind": result_kind,
                  "instruction": instruction, "system_prompt_sources": sources, "system_prompt": sysrecord,
                  "session": {"model": model, "effort": effort, "tools": tools, "max_budget_usd": max_usd,
                              "wall_clock_s": limits["wall_clock_s"], "no_output_s": limits["no_output_s"],
                              "resume": resume, "cli_version": cli_version, "canary_key": key,
                              **({"code_mode": True} if code_mode else {})},
                  "run": None})
    ov_brief = _brief_overrides(env, step.id, contract)                  # 1.4.0 P5 — none: no field
    if ov_brief is not None:
        brief["overrides"] = ov_brief
    s3 = {}
    json_schema = codes.RESULT_SCHEMAS[result_kind]
    if env.stage >= 3:
        brief["session"]["escalation"] = escalation
        if any(escalation["raised"].values()) or escalation["capped"]:
            env.log(codes.LogEvent.MODEL_RAISED.value, step=step.id, attempt=attempt, data=escalation)
        s3 = {"stage": env.stage, "catalog_steps": env.units.catalog.requestable_ids(env.catalog),
              "outside_checks": [e["name"] for e in outside], **declare, **notes, **kused}
        json_schema = u.results.result_schema(result_kind, env.stage, s3["catalog_steps"],     # E16
                                              s3["outside_checks"], **declare, **notes, **kused)
    schema_text = render.json_schema_text(json_schema)     # 1.2.0 M3: what --json-schema gets, for a replay
    brief["result_schema"] = {"name": codes.result_schemas(env.stage)[result_kind],
                              "sha256": render.text_sha256(schema_text), "file": store.RESULT_SCHEMA_FILE}
    store.write_result_schema(env.paths, step.id, attempt, schema_text)
    store.write_brief(env.paths, step.id, attempt, brief)
    rpaths = render_paths(env, step.id, attempt, "role")
    if work:   # P5 F2: the developer gets the repository's sandbox exceptions (allow_write {user_tmp})
        rpaths = _with_user_tmp(env, rpaths)

    def role_input(resume_id, **over):         # 1.5.11 R2 `over`: the local seat's model, provider, local, paths
        f = dict(kind="role", role=step.name, role_class=step.role_class, step=step.id, attempt=attempt,
                 issue=env.issue, outputs=list(step.outputs), paths=rpaths,
                 config=env.config.raw, model=model, effort=effort, tools=tools, max_budget_usd=max_usd,
                 json_schema=json_schema, instruction=instruction,
                 system_prompt=sysprompt, resume=resume_id,
                 bash_timeout_ms=defaults.RUN_TIMEOUT_MIN * 60 * 1000, **({"code_mode": True} if code_mode else {}))
        f.update(over)
        return render.RenderInput(**f)

    inp = role_input(resume)
    start = u.facts.start_facts(env.ctx, step.id, attempt, env.issue, ROLE)
    start["requested"] = {"model": model, "effort": effort}
    if reentry is not None:
        start["reentry"] = reentry

    def run(i, lim=None):
        return u.session.run_session(i, env.paths.attempt_dir(step.id, attempt), env.environ, limits=lim or limits,
                                     version=cli_version, **({"stage": env.stage} if env.stage >= 3 else {}),
                                     **({"budget": max_usd} if repo is not None else {}))

    sres, local_try = (None, None) if work else _local_seat(env, step, attempt, brief, rpaths, role_input, run, s,
                                                             cli_version, fields, sysprompt)      # 1.5.11 R2
    if local_try is not None and local_try["result"] == localseat.ANSWERED:      # facts: the model and effort it ran
        start["requested"] = {"model": local_try["model"], "effort": defaults.LOCAL_REVIEW_EFFORT}
    if sres is None:
        sres = run(inp)
        if local_try is not None and local_try["result"] == localseat.FALLBACK:
            localseat.add_fallback_cost(s, (getattr(sres, "cost", None) or {}).get("cost_usd"))
    if work and resume and _resume_not_started(sres):
        # B1 (D2): the conversation is not there to resume ("No conversation found": its transcript was cleaned
        # up, or it lives under another config dir / worktree path). Not an infra stop: the same attempt starts a
        # new session once, right away — its instruction is the full one already (a resume only adds --resume).
        s.pop("session_id", None)
        s.pop("session_account", None)
        s["resume_count"] = s.get("resume_count", 0) + 1
        kept = _set_aside_lost_resume(env, step.id, attempt)
        err = (getattr(sres, "result_event", None) or {}).get("errors") if isinstance(
            getattr(sres, "result_event", None), dict) else None
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                note=(f"resume of session {resume} did not start ({'; '.join(map(str, err or []))[:300] or 'no init, 0 turns'})"
                      f" — a new session in the same attempt (audit B1); kept: {', '.join(kept) or 'nothing'}")[:1000])
        resume = None
        brief["session"]["resume"] = None
        store.write_brief(env.paths, step.id, attempt, brief)
        sres = run(role_input(None))
    structured = getattr(sres, "structured", None)
    if structured is not None:
        store.write_result(env.paths, step.id, attempt, structured)
    if work:
        if resume and _resume_not_started(sres):
            s.pop("session_id", None)          # not there to resume: the next return starts a new session
            s.pop("session_account", None)
        elif getattr(sres, "session_id", None):
            s["session_id"] = sres.session_id
            s["session_account"] = account
        if resume:
            s["resume_count"] = s.get("resume_count", 0) + 1
    facts = u.facts.finish_facts(env.ctx, start, env.proc, step, session=sres, **_facts_kw(env))
    if escalation is not None and isinstance(facts.get("session"), dict):
        facts["session"]["escalation"] = escalation
    if local_try is not None:                    # 1.5.11 R2: what the local model did of this attempt
        facts["local_try"] = local_try
    own = _owned_kw(env)
    u.results.add_boundary_facts(env.ctx, env.proc, env.state, step, facts, env.state["procedure"]["commit"],
                                 u.results.owner_facts(env.paths, env.state), **own)
    sw = {"switches": _rule_switches(env)} if _foreign_file_disclosed(env) else {}      # 1.2.0 C1 — off: as before
    outcome = u.results.judge_role(env.proc, step, brief, structured, facts,
                                   quota_reset_at=getattr(sres, "quota_reset_at", None), **s3, **own, **sw)
    if outcome.status == "done" and step.is_judge and step.outputs:
        sha = u.results.commit_judge_outputs(env.ctx, env.proc, step, env.issue, facts)
        env.log(codes.LogEvent.COMMIT.value, step=step.id, attempt=attempt, data={"sha": sha, "kind": "judge-outputs"})
    if kgiven:                   # 1.4.1 know ②: what the session said it used
        _log_knowledge_used(env, step, attempt, kgiven, structured)
    if notes:                    # 1.2.0 R5: checked at HEAD now (a judge's outputs committed), for later sessions
        why = worknotes.record(env.ctx, env.paths, step.id, attempt, structured)[1]
        if why:
            env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt, note=why)
    return outcome, facts


def _local_seat(env, step, attempt, brief, rpaths, role_input, run, s, cli_version, fields, sysprompt):
    """1.5.11 R2 (features.local-test-cases, localseat): the local model takes the session of a LOCAL_RUN_STEPS seat
    first. → (the local session — its answer is the attempt's — or None: the Claude session runs, facts.local_try or
    None). Off or not such a seat: (None, None), nothing read or written. Skipped before the start (localseat
    SKIP_CODES): the record only. Started and not good (localseat.verdict): what it wrote goes back (revert), its
    files go to runs/<step>/<n>/local/, the brief back to the Claude session's — the same attempt, no question."""
    wt = env.ctx.work_tree
    p = localseat.plan(env.config.raw, step.id, env.issue, env.environ, env.paths.engine_home, cli_version,
                       brief["instruction"], sysprompt, fields["in_dir"], wt, fields["inputs"],
                       env.state["steps"])
    if p is None:
        return None, None

    def skipped(code, why):
        rec = localseat.record(p, localseat.SKIPPED, code, why)
        localseat.count(s, rec)
        env.log(codes.LogEvent.LOCAL_SEAT.value, step=step.id, attempt=attempt, code=code,
                data=localseat.log_data(rec))
        return None, rec
    if p.skip is not None:
        return skipped(*p.skip)
    doc = p.document()
    adir = env.paths.attempt_dir(step.id, attempt)
    claude_session = brief["session"]

    def claude_brief():                 # the brief on disk back to the Claude session's (when the local one was put)
        if brief["session"] is not claude_session:
            brief["session"] = claude_session
            store.write_brief(env.paths, step.id, attempt, brief)
    try:
        snap = localseat.snapshot(env.ctx, doc)
    except (gitops.GitError, fsafe.UnsafePath, OSError) as e:      # nothing started, nothing to undo: Claude
        return skipped(localseat.CODE_START, f"the worktree could not be read: {type(e).__name__}: {e}")
    held = sres = None
    started = False
    try:
        with localseat.hold(p, env.paths.engine_home, env.environ) as held:
            brief["session"] = localseat.brief_session(p, claude_session)
            store.write_brief(env.paths, step.id, attempt, brief)
            try:
                inp = role_input(None, model=p.model, effort=defaults.LOCAL_REVIEW_EFFORT, provider=localseat.PROVIDER,
                                 local=held.local, paths=dict(rpaths, local_config_dir=held.config_dir))
                started = True
                sres = run(inp, p.limits())
            except (render.RenderError, sessionmod.SessionError) as e:
                code, why, check = localseat.CODE_REFUSED, f"{type(e).__name__}: {e}", None
            else:
                code, why, check = localseat.verdict(sres, wt, env.issue, step.id, rpaths["plugin_root"],
                                                     env.environ)
    except localseat.Skip as e:
        claude_brief()
        return skipped(e.code, e.why)
    except (gitops.GitError, fsafe.UnsafePath, OSError) as e:
        if not started:                 # the config folder, the relay, the brief: nothing spawned — Claude at once
            claude_brief()
            return skipped(localseat.CODE_START, f"{type(e).__name__}: {e}")
        # the session started (its files may be in the attempt folder, its document in the worktree): a fallback
        code, why, check = localseat.CODE_LOCAL_ERROR, f"{type(e).__name__}: {e}", None
    except BaseException:               # an interrupt: the brief on disk is the Claude session's again, then up
        try:
            claude_brief()
        except Exception:               # noqa: BLE001 — the interrupt is the news; the brief is best effort
            pass
        raise
    if code is None:
        rec = localseat.record(p, localseat.ANSWERED, sres=sres, held=held, check=check)
        localseat.count(s, rec)
        env.log(codes.LogEvent.LOCAL_SEAT.value, step=step.id, attempt=attempt, data=localseat.log_data(rec))
        return sres, rec
    try:
        reverted, clean = localseat.revert(env.ctx, snap, doc)
    except (gitops.GitError, fsafe.UnsafePath, OSError) as e:
        reverted, clean = [f"failed: {type(e).__name__}: {e}"[:300]], False
    local_brief = brief["session"]
    brief["session"] = claude_session
    try:
        moved = localseat.set_aside(adir, dict(brief, session=local_brief), getattr(sres, "structured", None))
    except (fsafe.UnsafePath, OSError) as e:      # the Claude session refuses a folder that still has them
        moved, clean = False, False
        reverted = list(reverted or []) + [f"set aside failed: {type(e).__name__}: {e}"[:300]]
    store.write_brief(env.paths, step.id, attempt, brief)
    rec = localseat.record(p, localseat.FALLBACK, code, why, sres=sres, held=held, check=check, reverted=reverted,
                           set_aside_=defaults.LOCAL_RUN_DIR if moved else None)
    localseat.count(s, rec)
    env.log(codes.LogEvent.LOCAL_FALLBACK.value, step=step.id, attempt=attempt, code=code,
            note=(why or "")[:1000], data=localseat.log_data(rec))
    if not clean:
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                note=("the local session's trace was not wholly undone before the Claude session: "
                      + ", ".join(reverted))[:1000])
    return None, rec


def _discard_judge_drafts(env, step_id):
    """readiness audit A: before `step_id` runs, the draft outputs of every OTHER judge step whose latest
    attempt was not done go back to HEAD (_discard_judge_draft). That attempt sent the Issue elsewhere —
    an on_fail / I3 return (qa blocks → implement), or a stop the leader or a human answered with a rerun
    of another step — and what it wrote was never accepted. Returns {judge id: discarded paths}."""
    out = {}
    for s in env.proc.steps:
        if s.id == step_id or s.kind != ROLE or not s.is_judge or not s.outputs:
            continue
        n = _sstate(env, s.id).get("latest_attempt")
        if not n:
            continue
        try:
            done = (store.read_facts(env.paths, s.id, n).get("outcome") or {}).get("status") == DONE
        except FileNotFoundError:
            done = False                    # the attempt left no facts (the engine was stopped in it)
        if not done:
            gone = _discard_judge_draft(env, s, n)
            if gone:
                out[s.id] = gone
    return out


def _discard_judge_draft(env, step, attempt):
    """readiness audit A: a judge's outputs are committed only when it is done (_run_role). When its
    attempt sends the Issue to ANOTHER step (qa blocks → implement), what it wrote is a draft nobody
    accepted: left in the worktree it is charged to the step that runs next (attempt files,
    foreign-output against the judge's last commit, dirty tree — a return the developer cannot work
    off; a judge or the leader next stops with judge-wrote-outside). So the dirty paths inside the
    judge's own outputs go back to HEAD. Nothing outside its outputs is touched (a write there was a
    stop already). A path that cannot be restored safely stays (the next step's checks refuse it, as
    before). Returns the discarded paths."""
    ctx = env.ctx
    try:
        dirty = [p for p in gitops.tree_state(ctx)["dirty_files"] if factsmod.path_matches(step.outputs, p)]
        gone = []
        for p in dirty:
            full = os.path.join(ctx.work_tree, p)
            fsafe.check_parents(full, root=ctx.work_tree)
            if gitops.git(ctx, "--literal-pathspecs", "ls-tree", "-z", "--name-only", "HEAD", "--", p).strip("\0"):
                gitops.git(ctx, "--literal-pathspecs", "checkout", "-q", "HEAD", "--", p)
            else:
                gitops.git(ctx, "--literal-pathspecs", "rm", "-q", "--cached", "--ignore-unmatch", "--", p)
                if os.path.islink(full) or os.path.isfile(full):
                    os.unlink(full)
            gone.append(p)
    except (gitops.GitError, gitops.UnsafePath, fsafe.UnsafePath, OSError) as e:
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                note=f"the draft outputs of the returned judge step were not discarded: {e}"[:1000])
        return []
    if gone:
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                note=("draft outputs of a judge attempt that was not done, discarded before the return: "
                      + ", ".join(gone))[:1000])
    return gone


def _judge_owned(env):
    """path → True when a judge step owns it by its output globs (policy.ownership.owner without `owned`): the
    judgment documents statemachine.reverify and reviewreuse.decide exempt (I12). 1.2.0 C1: asked here, the core
    modules import no policy."""
    def judge_owned(path):
        owner = ownership.owner(path, {"procedure": env.proc})
        return owner is not None and env.proc.step(owner).is_judge
    return judge_owned


def _owned_kw(env):
    """Stage 3 (review-q0 D2, K2): `owned=` of results.add_boundary_facts / judge_role — the files each
    work step really changed (results.owned_files), read before this attempt's facts are written."""
    return {"owned": env.units.results.owned_files(env.paths, env.proc)} if env.stage >= 3 else {}


def _facts_kw(env):
    """The stage-3 arguments of facts.finish_facts. `paths` too: without it the baseline-image reasons of
    earlier attempts are never carried over (E33 golden_history) and the attempt windows never reach back
    (1.0.4 N4) — word_app #2037 was asked the 162 reasons it had given again after every return."""
    return {"config": env.config, "stage": env.stage, "paths": env.paths} if env.stage >= 3 else {}


TEST_CHANGE_CHECKS = (codes.PluginCommand.VERIFY_GATE.value, codes.PluginCommand.VERIFICATION_FROZEN.value,
                      codes.PluginCommand.SAFETY_NET_PROOF.value)
"""1.2.0 A3: the run checks that take runner.run_step `disclose_test_changes` — verify-gate (its gate gets
GLD_DISCLOSE_TEST_CHANGES), verification-frozen and safety-net-proof's `existed` (policy.allowance.switched).
no-production-change and safety-net-proof's `outside` are absolute line 10: they take nothing of it."""


def _rule_switches(env):
    """1.2.0 A4: the ③ rule switches in effect for this Issue's sessions — what policy.allowance.explain fills the
    instruction sentences of the test-change allowance for (every role's frame / task, a plugin role's default body).
    () when none is (the texts of before). 1.2.0 B2: policy.allowance.RULE_SWITCHES in effect (stage 3+,
    features.enabled — with disclosure on), in table order: allow-config-change too (verification-frozen's
    golden / CI / runner / comparison files, _run_kw). 1.2.0 C1: then allow-foreign-file (_foreign_file_disclosed) —
    the ownership sentences, and what results.judge_role / policy.ownership rule a work step's foreign output."""
    return (tuple(s for s in allowance.RULE_SWITCHES if env.stage >= 3 and featuresmod.enabled(env.config, s))
            + ((ownership.FOREIGN_FILE,) if _foreign_file_disclosed(env) else ()))


def _role_text_v2(env):
    """1.2.0 W0: features.role-text-v2 is in effect (stage 3+; enabled only with features.disclosure on — the base
    commit's settings): the sessions read the second edition of the texts and the plan gives review-design its switched
    checks (instructions.ROLE_TEXT_V2). Off: as before."""
    return env.stage >= 3 and featuresmod.enabled(env.config, instructions.ROLE_TEXT_V2)


def _code_comments(env):
    """1.3.0 C1: features.code-comments is in effect (stage 3+; enabled only with features.disclosure and
    role-text-v2 on — the base commit's settings): the work frame carries the comment rule and review-design the
    `code-comments` check (its switched checks at the plan, its v2 task's check text), _text_switches. Off: as
    before (the comment facts are recorded with features.disclosure alone, _disclosure_report)."""
    return env.stage >= 3 and featuresmod.enabled(env.config, instructions.CODE_COMMENTS)


def _template_switch(env):
    """1.3.0 C1: the switch whose block the plan gives the plugin templates — code-comments when it is in effect
    (_code_comments: its checks are role-text-v2's plus its own), else role-text-v2 (_role_text_v2), else None
    (instructions.template_switch of the switches in effect)."""
    return instructions.template_switch(((instructions.CODE_COMMENTS,) if _code_comments(env) else ())
                                        + ((instructions.ROLE_TEXT_V2,) if _role_text_v2(env) else ()))


def _code_mode(env, step):
    """1.2.0 R4b: the session of `step` runs in code mode — features.code-mode is in effect (stage 3+, the base
    commit's settings) and the step's role is a judge or writer whose plugin profile names `code-query`
    (roles.code_query): its tools gain Bash for `gldq …` (roles.session_tools), the render its template and canary, the
    instruction instructions.code_query_section, the brief `session.code_mode`. Off: as before."""
    return (env.stage >= 3 and step.role_class == codes.RoleClass.JUDGE.value
            and featuresmod.enabled(env.config, instructions.CODE_MODE)
            and roles.code_query(roles.plugin(step.name, env.stage)))


def _text_switches(env):
    """1.2.0 W0: the switches an instruction text of this Issue's role sessions is read with — the ③ rule switches
    (_rule_switches) and, when it is in effect, role-text-v2 (_role_text_v2). Only the texts read it: every other
    caller of _rule_switches is unchanged. 1.2.0 L5: then stage-select when it is in effect (_stage_select). 1.3.0
    C1: then code-comments when it is in effect (_code_comments — the {{code-comments:…}} sentences). 1.4.1 lean ③:
    then review-lean (stage 3+, the base commit's settings — the audit task's {{review-lean:audit}} paragraph). 1.5.7
    P5: then prerequisite-wait (stage 4+ — the stage-4 analyze task's {{allowance:analyze.prerequisite-numbers}}).
    D2 P1b: then additive-schema (stage 3+ — analyze's {{allowance:analyze.additive-schema}} format paragraph)."""
    return (_rule_switches(env) + ((instructions.ROLE_TEXT_V2,) if _role_text_v2(env) else ())
            + ((stagesmod.SWITCH,) if _stage_select(env) else ())
            + ((instructions.CODE_COMMENTS,) if _code_comments(env) else ())
            + ((instructions.REVIEW_LEAN,) if env.stage >= 3 and featuresmod.enabled(env.config,
                                                                                        instructions.REVIEW_LEAN) else ())
            + ((PREREQUISITE_SWITCH,) if _prerequisite_wait_on(env) else ())
            + ((judgment.ADDITIVE_SCHEMA,) if env.stage >= 3 and featuresmod.enabled(env.config,
                                                                                      judgment.ADDITIVE_SCHEMA) else ()))


def _stage_select(env):
    """1.2.0 L5: features.stage-select is in effect (stage 3+) — the analysis may say docs-only / config-only and
    `surfaces` (acparse stage_select, ac-format --fields stage-select), and the texts say so (policy.stages.expand)."""
    return env.stage >= 3 and featuresmod.enabled(env.config, stagesmod.SWITCH)


def _work_notes(env):
    """1.2.0 R5: features.work-notes is in effect (stage 3+) — every role session may leave `notes` (instruction
    section, result schema), the engine checks and records them (worknotes.record) and a later session gets the kept
    ones as in/notes.md. Off: as before."""
    return featuresmod.enabled(env.config, worknotes.SWITCH) and env.stage >= 3


def _stage_select_kw(env):
    """acparse.parse_analysis's stage_select, passed only when on (a parse of before takes no new argument)."""
    return {"stage_select": True} if _stage_select(env) else {}


STAGE_SELECT_FIELDS = ("type", "size", "risk", "changes", "surfaces", "safety_net")
"""1.2.0 L6: the analysis fields state.stage_select keeps (what policy.stages' rules read; `structure` comes later)."""


def _stage_select_plan(env, plan, note=None):
    """1.2.0 L6 (features.stage-select, stage 3+): after the plan answer wrote its revision, the steps of the template
    that policy.stages.select drops on the analysis (the change is not known yet) and the leader's `plan.drop` are
    skipped (status skipped, reason codes.STAGE_SELECT_SKIP_REASON), with a run step whose on_fail goes back to a
    skipped step (ac-coverage after test-cases, design-format after design). state.stage_select keeps the template,
    the analysis the selection read, what was dropped by whom and why — the work log's 「단계 선택」 and put_back's
    input. Nothing dropped: nothing recorded. The procedure is the template's (the steps stay, skipped)."""
    name = plan["template"]
    template = (_template_candidates(env)[0] or {}).get(name)
    if template is None:
        return
    try:
        an = _analysis(env, gitops.head(env.ctx))
    except acparse.AcError:
        an = None
    fields = {k: an.get(k) for k in STAGE_SELECT_FIELDS} if isinstance(an, dict) else None
    kept, reasons = stagesmod.select(template, fields, None, env.issue)
    dropped = []
    if kept is not None:
        for sid in [s["id"] for s in template["steps"] if s["id"] not in kept]:
            why = [x for x in reasons if x.get("step") == sid and x["action"] == stagesmod.DROP]
            dropped.append({"step": sid, "by": stagesmod.BY_ENGINE, "rules": [x["rule"] for x in why],
                            "why": why[0]["why"] if why else ""})
    have = {d["step"] for d in dropped}
    for sid in plan.get("drop") or ():
        if sid not in have:
            dropped.append({"step": sid, "by": stagesmod.BY_LEADER, "rules": [], "why": (note or "")[:500]})
            have.add(sid)
    for st in env.proc.steps:                       # a run that only goes back to a dropped step goes with it
        back = (st.on_fail or {}).get("back_to")
        if st.kind == RUN and back in have and st.id not in have:
            dropped.append({"step": st.id, "by": stagesmod.BY_ENGINE, "rules": ["follows"],
                            "why": f"it goes back to {back}"})
            have.add(st.id)
    ids = set(env.proc.step_ids)                    # 1.5.7 D (H9): no repository `stage-select.always` any more
    dropped = [d for d in dropped if d["step"] in ids
               and _sstate(env, d["step"])["status"] == codes.StepStatus.PENDING.value]
    if not dropped:
        return
    for d in dropped:
        _stage_select_status(env, d["step"], codes.StepStatus.SKIPPED.value,
                             f"{d['by']}: {', '.join(d['rules'])}" if d["rules"] else d["by"])
    env.state["stage_select"] = {"template": name, "analysis": fields, "dropped": dropped, "put_back": []}


def _stage_select_offer(env):
    """1.2.0 L6: the plan gate's `plan_gate.stage_select` — per usable template of the analysis' type, what
    policy.stages.select leaves out on the analysis (the change unknown) and what the leader may drop besides."""
    usable = _template_candidates(env)[0] or {}
    try:
        names = [n for n in _type_templates(env) if n in usable]
        an = _analysis(env, gitops.head(env.ctx))
    except (factsmod.FactMissing, acparse.AcError):
        return {"templates": []}
    fields = {k: an.get(k) for k in STAGE_SELECT_FIELDS}
    out = []
    for n in names:
        kept, reasons = stagesmod.select(usable[n], fields, None, env.issue)
        gone = [s["id"] for s in usable[n]["steps"] if kept is not None and s["id"] not in kept]
        why = {i: [x for x in reasons if x.get("step") == i and x["action"] == stagesmod.DROP] for i in gone}
        rows = [{"step": i, "rules": [x["rule"] for x in why[i]], "why": why[i][0]["why"] if why[i] else ""}
                for i in gone]
        out.append({"name": n, "dropped": rows,
                    "droppable": [i for i in stagesmod.leader_droppable(usable[n]) if i not in gone]})
    return {"templates": out}


def _stage_select_status(env, step_id, to, detail):
    s = _sstate(env, step_id)
    env.log(codes.LogEvent.STATUS.value, step=step_id, attempt=s.get("latest_attempt"),
            code=codes.STAGE_SELECT_SKIP_REASON, note=detail[:300], **{"from": s["status"], "to": to})
    s["status"] = to
    if to == codes.StepStatus.SKIPPED.value:
        s["reason"], s["detail"] = codes.STAGE_SELECT_SKIP_REASON, detail[:300]
    else:
        s.pop("reason", None)
        s.pop("detail", None)


def _design_structure(env):
    """1.2.0 L6 (R7 A wiring 4): the structure decision of the last checker run whose summary has one
    (facts.run.checker.summary.structure — design-format's), else None. No step name: the summary says it."""
    for st in reversed(env.proc.steps):
        if st.kind != RUN:
            continue
        n = _sstate(env, st.id).get("latest_attempt")
        try:
            f = store.read_facts(env.paths, st.id, n) if n else None
        except (FileNotFoundError, store.CorruptFile, store.FormatMismatch, ValueError):
            f = None
        got = ((((f or {}).get("run") or {}).get("checker") or {}).get("summary") or {}).get("structure")
        if got:
            return got
    return None



def _stage_select_put_back(env, step, attempt):
    """1.2.0 L6: a developer step done — its change (facts.changed_files, merge-base..HEAD) and the design's structure
    decision checked against the drops (policy.stages.put_back): a dropped step that goes back and still lies ahead
    (after this step) is pending again; one behind it stays skipped, recorded as `behind`. Each put-back once."""
    sel = env.state.get("stage_select")
    if not sel or not _stage_select(env) or step.role_class != codes.RoleClass.WORK.value:
        return
    template = (_template_candidates(env)[0] or {}).get(sel["template"])
    try:
        changed = store.read_facts(env.paths, step.id, attempt).get("changed_files")
    except (FileNotFoundError, store.CorruptFile, store.FormatMismatch, ValueError):
        changed = None
    if template is None or changed is None:
        return
    now = dict(sel.get("analysis") or {}, structure=_design_structure(env))
    done = {p["step"] for p in sel.get("put_back") or ()}
    left = [d for d in sel["dropped"] if d["step"] not in done]
    at = env.proc.index(step.id)
    for row in stagesmod.put_back(template, left, sel.get("analysis"), now, changed, env.issue):
        sid = row["step"]
        if sid not in env.proc.step_ids:
            continue
        ahead = env.proc.index(sid) > at and _sstate(env, sid)["status"] == codes.StepStatus.SKIPPED.value
        if ahead:
            _stage_select_status(env, sid, codes.StepStatus.PENDING.value, f"put back: {', '.join(row['rules'])}")
        sel.setdefault("put_back", []).append(dict(row, after=step.id, attempt=attempt, behind=not ahead))


CODE_CHANGE = "code.change"
"""1.2.0 C1: the registry artifact a developer step's contract writes (data/artifacts.json, tools/gen_contracts)."""


def _owned_switch_kw(env):
    """1.2.0 C1: testchange.apply's `switches` — allow-foreign-file in effect: a file another step owns (a safety net,
    a regression test) is no refusal of a test-change allowance any more. Off: {} (the call of before)."""
    return {"switches": _rule_switches(env)} if _foreign_file_disclosed(env) else {}


def _foreign_file_disclosed(env):
    """1.2.0 C1 (plan-e-3 §2.2 ③-c): the base commit's settings put `features.allow-foreign-file` in effect (with
    features.disclosure on) and the engine runs stage 3+: a developer (work) step that changed another step's output
    is not failed for it (foreign-output) — the item is disclosed as other-role-file (R sends an undeclared one back
    once, the done-gate leader judges it); a foreign path the disclosure report cannot show still fails
    (_foreign_unshown). Off (the default): nothing of C1 happens."""
    return env.stage >= 3 and featuresmod.enabled(env.config, ownership.FOREIGN_FILE)


def _test_change_disclosed(env):
    """1.2.0 A3 (plan-e-3 §2.2 ③-a): the base commit's settings put `features.allow-test-change` in effect
    (features.enabled — with features.disclosure on) and the engine runs stage 3+: the role sessions' commit gate and
    the verify-gate run get GLD_DISCLOSE_TEST_CHANGES (render paths `disclose_test_changes`) — a base test file's
    deletion, a net assertion drop and a skip directive are recorded instead of refused, a focus directive is still
    refused; verification-frozen and safety-net-proof leave out what policy.allowance.switched discloses
    (TEST_CHANGE_CHECKS). Off (the default): nothing of A3 happens."""
    return env.stage >= 3 and featuresmod.enabled(env.config, "allow-test-change")


def _run_kw(env, step, entry):
    """Stage 3: the extra arguments of runner.run_step (interfaces.md §3.2) - the path globs, the
    evidence run's own test files (D2: the work step it goes back to, else the nearest earlier
    work step with outputs) and ac-format's arguments."""
    if env.stage < 3:
        return {}
    kw = {"stage": env.stage, "path_globs": _path_globs(env.config)}
    if _test_change_disclosed(env) and entry.get("plugin") in TEST_CHANGE_CHECKS:
        kw["disclose_test_changes"] = True        # 1.2.0 A3: what allow-test-change discloses fails no check
    if (allowance.CONFIG_CHANGE in _rule_switches(env)
            and entry.get("plugin") in allowance.switched_checks(allowance.CONFIG_CHANGE)):
        kw["disclose_config_changes"] = True      # 1.2.0 B2: a golden / CI / runner / comparison file is disclosed
    if (allowance.ORPHAN_GOLDENS in _rule_switches(env)
            and entry.get("plugin") in allowance.switched_checks(allowance.ORPHAN_GOLDENS)):
        kw["disclose_orphan_goldens"] = True      # 1.5.0: a deleted golden nothing names any more is disclosed
    if _evidence_entry(entry):
        try:
            author = env.proc.step(env.units.runner.evidence_author(env.proc, step.id))
        except runnermod.RunnerError:
            author = None                         # run_step refuses an evidence run without step_files
        kw["step_files"] = env.units.facts.step_files(env.paths, author.id, list(author.outputs)) if author else None
        if entry.get("plugin") == codes.PluginCommand.REPRO_RED.value:
            if _e2e_evidence_on(env):
                kw["e2e_evidence"] = True                 # 1.3.0 E1: a reproduction inside commands.e2e.collects
            if _human_check(env) is not None:
                kw["human_check"] = _human_check(env)     # 1.3.0 E2: a reproduction a person runs
        replaced = factsmod.replaced_step_files(env.paths, env.proc) if kw["step_files"] else {}
        if replaced:                                                    # 1.0.5: a replaced procedure's files
            kw["step_files"] = factsmod.release_replaced(env.ctx, kw["step_files"], replaced)
    if entry.get("plugin") == codes.PluginCommand.NO_PRODUCTION_CHANGE.value:
        replaced = factsmod.replaced_step_files(env.paths, env.proc)
        if replaced:
            kw["replaced_paths"] = {p: v[0] for p, v in sorted(replaced.items())}     # 1.0.5: named in the log
    if entry.get("cmd") and step.name == runnermod.TEST_COMMAND:
        spec = _repro_targeted(env, step)
        if spec is not None and spec.get("outside_check") and not _human_evidence_on(env):
            # 1.3.0 E2: a person's reproduction and the switch off now — the engine runs it here (fail-closed)
            spec = {k: v for k, v in spec.items() if k != "outside_check"}
        if spec is not None:
            kw["repro_check"] = spec                              # B4: the repro files alone, after the fix
    if entry.get("plugin") == codes.PluginCommand.AC_FORMAT.value:
        args = ["--stage", str(env.stage)]
        rows = [r["row"] for r in env.state.get("deferred_rows") or ()]
        if rows:
            args += ["--deferred", ",".join(rows)]                # E30: analysis.md must defer exactly these
        fields = ([stagesmod.SWITCH] if _stage_select(env) else []) + ([instructions.METHODS] if _methods_on(env)
                                                                       else [])
        if fields:                      # 1.2.0 L5: docs-only / config-only, surfaces; R8b: the `## Methods` section
            args += ["--fields", ",".join(fields)]
        repo_methods = methodsmod.repo_methods() if _methods_on(env) else []
        if repo_methods:                # 1.4.0 P8: the script reads the plugin's table only
            args += ["--repo-methods", ",".join(f"{r['id']}:{r['kind']}" for r in repo_methods)]
        kw["plugin_args"] = tuple(args)
    if entry.get("plugin") in codes.GIT_FACT_COMMANDS and factsmod.human_ranges(env.state):
        human = factsmod.human_kept(env.ctx, env.state, gitops.head(env.ctx))
        if human:
            kw["human_paths"] = tuple(sorted(human))                    # 1.0.4 P2: no step's change
    if env.stage >= codes.STAGE4:
        kw.update(_heavy_kw(env))                                       # H22
        kw["allowed_test_changes"] = tuple(env.units.testchange.allowed(env.state))     # H21
        if entry.get("plugin") in REMOVAL_CHECKS:
            removals = _test_removal_allowances(env)
            if removals:                                            # 1.1.4 (jli #274): only when there is one
                kw["allowed_test_removals"] = removals
    return kw


REMOVAL_CHECKS = allowance.removal_checks()
"""1.1.4 (jli #274): the path checks of a safety net that leave out a base test file an allowance of this Issue
covers while the branch only removes lines from it (runner.run_step `allowed_test_removals`). verification-frozen
needs nothing new: it already lets an allowed file's content change (E9-2). 1.2.0 A1: policy.allowance.removal_checks
(the checks whose judge takes `held` grants: safety-net-proof, no-production-change)."""


def _test_removal_allowances(env):
    """1.1.4 (jli #274): testchange.removal_allowances of this Issue's state — a `moved` allowance re-asked of the
    commit gate's --test-removals at the HEAD the check judges (no verdict = not held), so a later step that removed
    more than it moved loses it. () when nothing is allowed (the gate is not asked). 1.1.6 (F4): a human's too.
    1.2.0 A1: policy.allowance decides — needs_removals (a grant held only while it is a move: the gate is asked) and
    held; the gate call and its no-verdict reading stay here."""
    if not env.state.get("allowed_test_changes"):
        return ()
    grants = allowance.grants(env.state)
    removals = {}
    if allowance.needs_removals(grants):
        try:
            removals = env.units.testchange.test_removals(env.ctx, env.plugin_root)
        except testchangemod.Refused:
            removals = {}
    return tuple(allowance.held(grants, removals))


def _evidence_facts_on(env):
    """1.3.0 E1: features.evidence-facts is in effect (stage 3+)."""
    return env.stage >= 3 and featuresmod.enabled(env.config, "evidence-facts")


def _e2e_evidence_on(env):
    """1.3.0 E1: features.e2e-evidence is in effect (stage 3+; it needs evidence-facts)."""
    return env.stage >= 3 and featuresmod.enabled(env.config, "e2e-evidence")


def _human_evidence_on(env):
    """1.3.0 E2: features.human-evidence is in effect (stage 3+; it needs evidence-facts)."""
    return env.stage >= 3 and featuresmod.enabled(env.config, humanevidence.SWITCH)


def _human_check(env):
    """1.3.0 E2: the first registered outside check with `collects` (the files a person's check collects) while
    features.human-evidence is in effect, else None — the reproductions inside it are a person's runs."""
    if not _human_evidence_on(env):
        return None
    return next((dict(e) for e in _outside_checks(env) if e.get("collects")), None)


def _human_request(env, step, attempt, facts, expect=humanevidence.EXPECT_RED):
    """1.3.0 E2: state.human_evidence for the human-evidence stop of this run attempt (design §4.1 step 3) — from
    the run's evidence (red: the overlay files with their head mode, the outside check, the base command) or its repro
    check (green: the run files at HEAD). The not_checked_locally note of the check's kind is its `why`."""
    run = (facts or {}).get("run") or {}
    if expect == humanevidence.EXPECT_RED:
        ev = run.get("evidence") or {}
        spec, human, ov = ev.get("targeted") or {}, ev.get("human") or {}, ev.get("overlay") or {}
        base_sha, head_sha = ov.get("base_sha"), ov.get("head_sha")
        files = []
        for f in ov.get("files") or ():
            got = gitops.blob(env.ctx, head_sha, f["path"]) if f.get("blob") else None
            files.append(dict(f, mode=got[0] if got else None))
        check, base_command, base_files = human.get("check"), human.get("base_command"), human.get("base_files") or []
    else:
        rc = run.get("repro_check") or {}
        spec = dict(_repro_targeted(env, step) or {k: v for k, v in rc.items() if k in ("command", "files",
                                                                                        "outside_check")})
        base_sha, head_sha = env.ctx.base_sha, facts.get("start_head") or gitops.head(env.ctx)
        files = []
        for p in rc.get("files") or ():
            got = gitops.blob(env.ctx, head_sha, p)
            files.append({"path": p, "blob": got[1] if got else None})
        check, base_command, base_files = rc.get("outside_check"), None, []
    names = env.config.command_names()
    setup = env.config.command(runnermod.SETUP_COMMAND)["cmd"] if runnermod.SETUP_COMMAND in names else None
    req = humanevidence.new_request(
        issue=env.issue, step_id=step.id, attempt=attempt, expect=expect, base_sha=base_sha, head_sha=head_sha,
        files=files, setup=setup, spec=spec, check=check, timeout_s=env.config.command(runnermod.TEST_COMMAND)["timeout_s"],
        base_command=base_command, base_files=base_files, now=env.units.now())
    note = next((e.get("note") for e in env.config.not_checked_locally()
                 if check and (check in str(e.get("name") or "") or str(e.get("name") or "") in check)), None)
    if note:
        req["why"] = str(note)[:1000]
    env.state["human_evidence"] = req
    env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
            note=f"human evidence requested: {req['request']} (expect {expect}) — a person runs the evidence helper",
            data={"kind": "human-evidence-request", "request": req["request"], "expect": expect})
    return req


def attach_evidence(env, given):
    """1.3.0 E2 (`resume --evidence`, design §1.2, §4.1 step 7): the waiting request's envelope → humanevidence.verify
    (V1-V8; Refused — the state unchanged); then the stop is lifted and the stopped step is pending again, and its next
    attempt is the person's (env.human_run → _run_run → _human_attempt, judged by the engine: V9)."""
    req = env.state.get("human_evidence")
    stop = env.state.get("stop") or {}
    if stop.get("reason") != SR.HUMAN_EVIDENCE.value or not isinstance(req, dict):
        raise Refused("--evidence answers a human-evidence stop, and none waits")
    try:
        got = humanevidence.verify(env.paths, env.ctx, req, given, env.repo, env.issue, now=env.units.now())
    except humanevidence.Refused as e:
        raise Refused(f"evidence refused: {e}") from None
    except (fsafe.UnsafePath, gitops.GitError) as e:
        raise Refused(f"evidence refused: {e}") from None
    s = _sstate(env, req["step"])
    env.state["stop"] = None
    frm, s["status"] = s["status"], codes.StepStatus.PENDING.value
    env.log(codes.LogEvent.STATUS.value, step=req["step"], attempt=s.get("latest_attempt"), **{"from": frm},
            to=s["status"], note="human evidence attached (resume --evidence)")
    env.log(codes.LogEvent.WARNING.value, step=req["step"], attempt=s.get("latest_attempt"),
            note=f"human evidence {req['request']} attached: envelope sha256 {got['sha256']}",
            data={"kind": "human-evidence-attached", "request": req["request"], "envelope_sha256": got["sha256"]})
    env.human_run = {"step": req["step"], "request": req, "verified": got}
    env.save()


def _human_attempt(env, step, attempt):
    """1.3.0 E2: the person's attempt of `step` — the envelope's logs copied into the attempt folder (human-*.log,
    human-envelope.json), the engine's verdict (humanevidence.judge: the evidence table, never `expect`), the facts
    `run` with source human, run.log with the verdict line. An environment that did not start on the person's machine
    keeps the human-evidence stop with that line (a new request of this attempt); anything else ends the request."""
    hr, env.human_run = env.human_run, None
    req, got = hr["request"], hr["verified"]
    u = env.units
    start = u.facts.start_facts(env.ctx, step.id, attempt, env.issue, RUN)
    verdict = humanevidence.judge(req, got["runs"], got["envelope"]["end_clean"])
    adir, root = env.paths.attempt_dir(step.id, attempt), store._root(env.paths)
    fsafe.make_dirs(adir, root=root)
    for e, _ in got["runs"]:
        fsafe.copy_file(os.path.join(got["folder"], e["log"]), os.path.join(adir, humanevidence.LOG_PREFIX + e["log"]),
                        root=root, src_root=env.paths.issue_dir)
    fsafe.copy_file(os.path.join(got["folder"], humanevidence.ENVELOPE),
                    os.path.join(adir, humanevidence.LOG_PREFIX + humanevidence.ENVELOPE), root=root,
                    src_root=env.paths.issue_dir)
    try:
        prev = store.read_facts(env.paths, step.id, req["attempt"]).get("run") or {}
    except (FileNotFoundError, store.CorruptFile, store.FormatMismatch):
        prev = {}
    if req["expect"] == humanevidence.EXPECT_GREEN:          # the `test` step: its sandbox run + the person's check
        run = humanevidence.green_run_facts(req, got, verdict, prev)
    else:
        run = humanevidence.red_run_facts(req, got, verdict, step.name, prev.get("evidence"), env.paths.engine_home)
    fsafe.write_text(os.path.join(adir, runnermod.LOG_MAIN), humanevidence.log_text(req, got, verdict, step.name),
                     root=root, mode=0o600)
    facts = u.facts.finish_facts(env.ctx, start, env.proc, step, run=run, **_facts_kw(env))
    pcommit = env.state["procedure"]["commit"]
    u.results.add_boundary_facts(env.ctx, env.proc, env.state, step, facts, pcommit,
                                 u.results.owner_facts(env.paths, env.state), **_owned_kw(env))
    oc = {"status": "done", "code": None, "detail": None, "stop": None}
    if verdict["stop"]:
        oc = {"status": "needs_human", "code": None, "detail": None, "stop": verdict["stop"]}
    elif verdict["detail"]:
        oc = {"status": "failed", "code": codes.FailureCode.CHECK_FAILED.value, "detail": verdict["detail"], "stop": None}
    outcome = u.results.judge_run(step, facts, oc)
    env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
            note=f"human evidence {req['request']} judged: {verdict['stop'] or verdict['detail'] or 'ok'}"[:1000],
            data={"kind": "human-evidence-run", "request": req["request"], "expect": req["expect"],
                  "verdict": verdict["stop"] or verdict["detail"] or "ok"})
    if outcome.status == "stop" and outcome.stop == SR.HUMAN_EVIDENCE.value:
        _human_request(env, step, attempt, facts, req["expect"])        # the person runs it again, after a fix there
        env.plan_note = f"the person's run did not start its environment: {verdict['env_line'] or '?'}"[:900]
    else:
        env.state.pop("human_evidence", None)
    return outcome, facts


def _evidence_of(env, e2e_steps=None):
    """1.3.0 E1: runner.evidence_facts at the recorded base — None when the tree cannot be read (no section then).
    1.5.1 D6 `e2e_steps`: runner.evidence_facts' — which templates (or this procedure) have an `e2e` step."""
    try:
        return runnermod.evidence_facts(env.ctx, env.config, env.ctx.base_sha, _e2e_evidence_on(env),
                                        _human_evidence_on(env),           # 1.3.0 E2: the e2e state `human`
                                        e2e_steps=e2e_steps)
    except gitops.UnsafePath:
        raise
    except (gitops.GitError, runnermod.RunnerError):
        return None


EVIDENCE_HERE_FACT = instructions.EVIDENCE_HERE_FACT
"""1.3.0 E1: the brief fact (features.evidence-facts) — runner.evidence_facts' line."""
E2E_DIRECT = (" The engine's evidence run runs `e2e` for a reproduction inside {collects}; when you run it yourself, run "
              "that command as written and do not change its server's port.")
"""1.3.0 E1 (design §2.2): the reproduce brief's sentence with features.e2e-evidence and a runnable `e2e` command."""
E2E_ENGINE_BROWSER = (" The engine's evidence run runs `e2e` for a reproduction inside {collects}, with a browser it "
                      "starts for that run; no browser starts in your session, so do not run `e2e` yourself.")
"""1.4.2: the same sentence when the repository approved the engine's browser (sandbox_exceptions.browser)."""
E2E_HERE_FACT = "e2e in this procedure"
"""1.5.1 D6 (jli #345): the brief fact of a role step after the plan gate of a procedure with no `e2e` step while `e2e`
runs here — runner.e2e_steps_line of this procedure: no e2e spec and not the whole suite runs here."""


def _runs_e2e(steps):
    """1.5.1 D6: a step of `steps` (procedure Steps or raw template steps) runs the `e2e` command."""
    return any((s.get("run") if isinstance(s, dict) else (s.name if s.kind == RUN else None)) == runnermod.E2E_COMMAND
               for s in steps)


def _offered_e2e_steps(env):
    """1.5.1 D6: {offered template: has an `e2e` step} of a stage-3 plan gate (the type's usable templates), or None."""
    if env.stage < 3:
        return None
    try:
        offered = [t["name"] for t in _usable_templates(env)[0]]
    except factsmod.FactMissing:
        return None
    usable = _template_candidates(env)[0]
    return {n: _runs_e2e(usable[n]["steps"]) for n in offered if n in usable} or None


def _evidence_facts(env, step):
    """1.2.0 DC6 (jli #230): the brief facts of a work step that writes the files of a later evidence run
    (runner.evidence_author) — per run, the command its files run with: the repository `test` command's text and its
    `files_cmd` when set. Only command strings: the engine does not read the runner's include / exclude settings (how
    each run uses the command is the task text's). {} for every other step and before stage 3.
    1.3.0 E1 (features.evidence-facts): such a step, and every role step after the plan gate and before it (the bug
    template's test-cases and diagnose, which name the reproduction's runner and place), also get EVIDENCE_HERE_FACT —
    runner.evidence_facts' line (the runners the `test` command runs, the `e2e` state) — and with features.e2e-evidence
    and a runnable `e2e` command with `collects` the evidence author gets E2E_DIRECT."""
    if env.stage < 3 or step.id not in env.proc.step_ids:
        return {}
    out = _evidence_run_facts(env, step) if step.role_class == codes.RoleClass.WORK.value else {}
    if not _evidence_facts_on(env):
        return out
    here = {runnermod.THIS_PROCEDURE: _runs_e2e(env.proc.steps)}            # 1.5.1 D6
    if out or _before_evidence_author(env, step):
        ev = _evidence_of(env, here)
        if ev is not None:
            out[EVIDENCE_HERE_FACT] = ev["line"] + (
                (E2E_ENGINE_BROWSER if runnermod.browser_for(env.config, runnermod.E2E_COMMAND) else E2E_DIRECT)
                .format(collects=", ".join(ev["e2e"]["collects"]))
                if out and _e2e_evidence_on(env) and ev["e2e"]["state"] == runnermod.E2E_RUNNABLE
                and ev["e2e"]["collects"] else "")
            notice = runnermod.plan_evidence_notice(_plan_note(env), ev, _e2e_evidence_on(env))
            if notice:
                out[PLAN_EVIDENCE_FACT] = notice
    elif not here[runnermod.THIS_PROCEDURE] and _after_plan_gate(env, step):
        ev = _evidence_of(env)                         # 1.5.1 D6 (jli #345): no e2e step, while `e2e` runs here
        if ev is not None and ev["e2e"]["state"] == runnermod.E2E_RUNNABLE:
            out[E2E_HERE_FACT] = runnermod.e2e_steps_line(
                here, _e2e_evidence_on(env) and bool(ev["e2e"]["collects"])).strip()
    return out


def _after_plan_gate(env, step):
    """1.5.1 D6: `step` is a role step after a check step (the plan gate)."""
    i = env.proc.index(step.id)
    return step.kind == codes.StepKind.ROLE.value and any(s.kind == codes.StepKind.CHECK.value
                                                          for s in env.proc.steps[:i])


PLAN_EVIDENCE_FACT = "plan and evidence"
"""1.3.0 E1 (design §3.2): the brief fact runner.plan_evidence_notice gives (features.evidence-facts)."""
_PLAN_BLOCK = re.compile(r"^\*\*[^\n]* answer `plan`\*\*[^\n]*\n", re.M)


def _plan_note(env):
    """The note of the last `plan` answer in leader-decision.md (leader or human), or ""."""
    text = lifecycle.read_leader_decision(env.paths)
    found = list(_PLAN_BLOCK.finditer(text))
    if not found:
        return ""
    rest = text[found[-1].end():]
    nxt = re.search(r"^\*\*[^\n]* answer `", rest, re.M)
    return (rest[:nxt.start()] if nxt else rest).strip()


def _log_plan_evidence_notice(env):
    """1.3.0 E1: after a plan answer (stage 3+, features.evidence-facts, a procedure with an evidence run) — the notice
    as a `warning` log line (data.kind plan-evidence-notice). The engine does not ask again (D5)."""
    if env.stage < 3 or not _evidence_facts_on(env) or not any(
            s.kind == RUN and _evidence_entry(_command(env, s.name)) for s in env.proc.steps):
        return
    notice = runnermod.plan_evidence_notice(_plan_note(env), _evidence_of(env), _e2e_evidence_on(env))
    if notice:
        env.log(codes.LogEvent.WARNING.value, note=notice[:800], data={"kind": "plan-evidence-notice"})


def _before_evidence_author(env, step):
    """1.3.0 E1: `step` is a role step after a check step (the plan gate) and before the author of a later evidence
    run."""
    i = env.proc.index(step.id)
    if step.kind != codes.StepKind.ROLE.value or not any(s.kind == codes.StepKind.CHECK.value
                                                         for s in env.proc.steps[:i]):
        return False
    for s in env.proc.steps[i + 1:]:
        if s.kind != RUN or not _evidence_entry(_command(env, s.name)):
            continue
        try:
            if env.proc.index(env.units.runner.evidence_author(env.proc, s.id)) > i:
                return True
        except runnermod.RunnerError:
            continue
    return False


def _evidence_run_facts(env, step):
    """1.2.0 DC6: {"evidence run `<id>`": the command its files run with} of a work step that writes them."""
    test = env.config.raw.get("commands", {}).get(runnermod.TEST_COMMAND) or {}
    cmd, files_cmd = test.get("cmd"), test.get(runnermod.TEST_FILES_CMD)
    if not cmd:
        return {}
    out = {}
    for s in env.proc.steps[env.proc.index(step.id) + 1:]:
        if s.kind != RUN or not _evidence_entry(_command(env, s.name)):
            continue
        try:
            if env.units.runner.evidence_author(env.proc, s.id) != step.id:
                continue
        except runnermod.RunnerError:
            continue
        out[f"evidence run `{s.id}`"] = (
            f"runs your files with the repository `test` command (`{cmd}`)"
            + (f", single files through its `files_cmd` (`{files_cmd}`)" if files_cmd else "")
            + ". A file that command does not collect (its runner's include / exclude settings, or a test of another "
            f"runner) runs no test there — check-failed {codes.CheckFailedReason.EVIDENCE_NOT_COLLECTED.value}, no "
            "evidence")
    return out


COMMENT_FACT = instructions.COMMENT_FACT


def _comment_facts(env, checks):
    """1.3.0 C1: {COMMENT_FACT: comments.fact_text} of the branch's disclosure report for a session whose required
    checks hold `code-comments` (features.code-comments in effect) — the numbers and the path:line of the lines to look
    at. {} for every other session, and when the report has no ok comments row (no developer attempt yet, disclosure
    off, a failed measurement)."""
    if not _code_comments(env) or instructions.CODE_COMMENTS not in (checks or ()):
        return {}
    text = commentsmod.fact_text(_disclosure_summary(env).get("comments"))
    return {COMMENT_FACT: text} if text else {}


def _repro_targeted(env, step):
    """1.0.4 (B4): the `evidence.targeted` spec of the last passed repro-red run before `step`, or None (no
    repro-red step, not passed, or it ran the whole `test` command)."""
    for s in env.proc.steps[:env.proc.index(step.id)]:
        if s.kind != RUN or _command(env, s.name).get("plugin") != codes.PluginCommand.REPRO_RED.value:
            continue
        n = _sstate(env, s.id).get("latest_attempt")
        try:
            facts = store.read_facts(env.paths, s.id, n) if n else None
        except (FileNotFoundError, store.CorruptFile, store.FormatMismatch):
            facts = None
        run = (facts or {}).get("run") or {}
        if (facts or {}).get("outcome", {}) and facts["outcome"].get("status") == "done":
            spec = (run.get("evidence") or {}).get("targeted")
            if isinstance(spec, dict) and spec.get("command"):
                return spec
    return None


def _heavy_kw(env):
    """Stage 4 (H22): the machine-wide lock the repository commands wait for."""
    return {"heavy_lock": pathsmod.heavy_run_lock(env.paths.engine_home)} if env.stage >= codes.STAGE4 else {}


def _user_tmp():
    """macOS `getconf DARWIN_USER_TEMP_DIR` (realpath) — render paths.user_tmp, or None (runner.user_tmp)."""
    return runnermod.user_tmp()


def _with_user_tmp(env, p):
    """`paths.user_tmp` only when an allow_write exception names the token (unresolvable →
    absent → render refuses the run / developer session, fail-closed) — runner.with_user_tmp."""
    return runnermod.with_user_tmp({"sandbox_exceptions": env.config.sandbox_exceptions()}, p, resolve=_user_tmp)


def _run_paths(env, step, attempt):
    """Run render paths (+ user_tmp, see _with_user_tmp)."""
    return _with_user_tmp(env, render_paths(env, step.id, attempt, "run"))


def _toolchain_hint(env):
    """What the work frame tells the developer about the repository's toolchain (P5 F2): the
    named shell commands (their text sets PATH / HOME the way the runs do) and the names of
    the cache / run variables the engine put into its environment. 1.4.2: `engine_browser` = the command whose
    browser the engine starts for its own runs only (sandbox_exceptions.browser)."""
    raw = env.config.raw
    cmds = {n: e["cmd"] for n, e in (raw.get("commands") or {}).items() if e.get("cmd")}
    out = {"commands": cmds, "env_names": sorted(set(raw.get("cache_env") or {}) | set(raw.get("run_env") or {}))}
    if runnermod.E2E_COMMAND in cmds and runnermod.browser_for(raw, runnermod.E2E_COMMAND):
        out["engine_browser"] = runnermod.E2E_COMMAND
    return out


def _toolchain(env, step, attempt, srt, paths, attempt_dir=None):
    """toolchain_prepare once per engine start, before the first run (P3-Z decision 4).
    None when ready, else the infra Outcome (the Issue stops). `attempt_dir` (stage 4): where its logs
    go when no attempt of `step` is running (the mutation proof)."""
    if env.toolchain_done:
        return None
    done = env.units.runner.toolchain_prepare(
        env.ctx, env.config, env.environ, srt, paths=paths,
        attempt_dir=attempt_dir or env.paths.attempt_dir(step.id, attempt),
        step_id=step.id, attempt=attempt, issue=env.issue, others_running=lambda: _other_engines_running(env),
        **_heavy_kw(env))
    for r in done:
        msg = f"toolchain prepare {r['kind']} {r['name']}: {'ok' if r['ok'] else 'FAILED'} {r.get('note') or ''}"
        env.say(msg)
        if not r["ok"]:
            env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt, note=msg[:1000])
    if any(not r["ok"] for r in done):
        return statemachine.Outcome("failed", code=codes.FailureCode.INFRA.value,
                                    detail=codes.InfraReason.OP_FAILED.value)
    env.toolchain_done = True
    return None


def _run_run(env, step, attempt, head):
    """One run attempt: srt → toolchain prepare (first run of this engine start) →
    runner.run_step with the run render paths (P3-Z decision 2), the worktree_prepare copy
    for the I8 base tree and verify-gate's control-file pre-check → facts → boundary facts
    once → judge_run with the runner's own outcome (decision 1)."""
    u = env.units
    entry = _command(env, step.name)
    brief = {"format": defaults.FORMAT, "issue": env.issue, "step": step.id, "attempt": attempt, "kind": RUN,
             "base_sha": env.ctx.base_sha, "start_head": head, "created_at": store.now_ts(),
             "role": None, "role_class": None, "result_kind": None, "instruction": None,
             "inputs": list(step.inputs), "outputs": [], "checks": [], "rule_checks": [], "facts": {},
             "returned": returned_for(env, step.id, attempt), "reentry": None, "session": None,
             "run": {"name": step.name, "cmd": entry.get("cmd"), "plugin": entry.get("plugin"),
                     "timeout_s": entry["timeout_s"]}}
    store.write_brief(env.paths, step.id, attempt, brief)
    if (getattr(env, "human_run", None) or {}).get("step") == step.id:
        return _human_attempt(env, step, attempt)                      # 1.3.0 E2: resume --evidence
    srt = u.srt_bin(env.paths, env.environ)
    if srt is None:
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt, note="srt is not installed")
        return statemachine.Outcome("failed", code=codes.FailureCode.INFRA.value,
                                    detail=codes.InfraReason.OP_FAILED.value), None
    paths = _run_paths(env, step, attempt)
    ok, key = u.srt_canary_ok(env, srt, paths)
    if not ok:
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                note=f"srt canary failed or missing for {key} (see <engine home>/canary/)")
        return statemachine.Outcome("stop", stop=SR.CANARY_FAILED.value), None
    bad = _toolchain(env, step, attempt, srt, paths)
    if bad is not None:
        return bad, None
    start = u.facts.start_facts(env.ctx, step.id, attempt, env.issue, RUN)
    pcommit = env.state["procedure"]["commit"]
    kw = _run_kw(env, step, entry)
    if _reuse_test_changes(env, step, attempt, entry, head, kw):         # 1.5.8 A — off: the run of before
        kw = _run_kw(env, step, entry)
    sr = u.runner.run_step(
        env.ctx, env.config, env.proc, step, env.paths.attempt_dir(step.id, attempt), env.environ, srt,
        env.plugin_root, issue=env.issue, attempt=attempt, paths=paths,
        prepare_tree=lambda tree: _prepare_worktree(env, tree),
        control_check=lambda h: u.results.check_control_files(env.ctx, pcommit, env.issue, h),
        **kw)
    for n in getattr(sr, "notes", None) or ():
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt, note=str(n)[:1000])
    run_obj = sr.run
    if run_obj is None:                        # verify-gate not started: its control-file pre-check failed
        run_obj = {"name": step.name, "exit_code": None, "timed_out": False, "log_file": None,
                   "rerun": None, "base_run": None}
    facts = u.facts.finish_facts(env.ctx, start, env.proc, step, run=run_obj, **_facts_kw(env))
    u.results.add_boundary_facts(env.ctx, env.proc, env.state, step, facts, pcommit,
                                 u.results.owner_facts(env.paths, env.state), **_owned_kw(env))
    pre = getattr(sr, "control_files", None)
    if isinstance(pre, dict) and pre.get("ok") is not True:
        facts["control_files"] = pre
        return statemachine.Outcome("stop", stop=SR.CONTROL_FILE.value), facts
    outcome = u.results.judge_run(step, facts, sr.outcome)
    if outcome.status == "stop" and outcome.stop == SR.HUMAN_EVIDENCE.value:     # 1.3.0 E2: a person's run is requested
        green = ((facts or {}).get("run") or {}).get("repro_check") or {}
        _human_request(env, step, attempt, facts,
                       humanevidence.EXPECT_GREEN if green.get("requested") else humanevidence.EXPECT_RED)
    if env.stage >= 3 and outcome.code == codes.FailureCode.CHECK_FAILED.value \
            and outcome.detail == codes.CheckFailedReason.RUN_NONZERO.value and outcome.back_to is None:
        owner = _run_failure_owner(env, step, attempt, facts)
        if owner is not None:
            files = facts["run"]["failed_files"] = owner[1]
            env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                    note=f"{step.id} is red on files {owner[0]} owns ({', '.join(files[:5])}"
                         f"{', …' if len(files) > 5 else ''}) — back to {owner[0]}, not {step.on_fail['back_to']}")
            outcome = statemachine.Outcome(
                "failed", code=outcome.code, detail=outcome.detail, back_to=owner[0],
                errors=list(outcome.errors) + [f"`{step.name}` is red on {', '.join(files[:20])} — files "
                                               f"`{owner[0]}` owns; fix them there (the run log names them)"])
    return outcome, facts


def _run_failure_owner(env, step, attempt, facts):
    """1.0.4 (word_app #1946): (owner step id, named files) when the red run's logs name files this branch changed
    and they all belong to one earlier step's work — results.run_failure_owner; None = the step's on_fail as before
    (no file named, an owner unknown, git or a log unreadable). 1.2.0 C1 (F12, plan-e-3 §2.2 ③-c): with
    allow-foreign-file in effect and an on_fail target whose contract writes code.change (the developer step), the
    files of the file-owned steps (reproduce's regression test, the safety net) are that target's to repair — a red
    run on them goes to the developer, not back to the step that wrote the test; a document's owner is still sent to."""
    run = (facts or {}).get("run") or {}
    d = env.paths.attempt_dir(step.id, attempt)
    texts = []
    for r in (run, run.get("rerun") or {}):
        name = r.get("log_file") if isinstance(r, dict) else None
        if not name:
            continue
        try:
            with open(os.path.join(d, os.path.basename(name)), "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - env.units.results.RUN_LOG_SCAN_MAX))
                texts.append(f.read().decode("utf-8", "replace"))
        except OSError:
            return None
    changed = [c["path"] for c in facts.get("changed_files") or () if c.get("change") != "deleted"]
    if not texts or not changed:
        return None
    try:
        owned = _owned_kw(env).get("owned")
    except factsmod.FactMissing:
        return None
    kw = {}
    if _foreign_file_disclosed(env) and contracts.writes_artifact(step.on_fail["back_to"], CODE_CHANGE):
        kw["repaired"] = tuple(ownership.file_owned({"procedure": env.proc}))     # 1.2.0 C1 (F12)
    owner = env.units.results.run_failure_owner(env.proc, step, texts, changed, owned=owned,
                                                start_steps=_start_step_ids(env.stage), **kw)
    if owner is None:
        return None
    named = env.units.results.named_files(texts, changed)
    return owner, named


def _design_analysis(env, step, checks, head, switches):
    """1.2.0 R7 (A wiring 3): the Issue's parsed analysis at `head` when the step's task text asks for it
    (instructions.wants_analysis — tasks/v2/design.md's {{design-sections}}, role-text-v2 on), else None. An analysis
    that is not committed or does not parse is None too: no conditional section is asked (designdoc: unknown asks
    nothing) — the design-format run reads the same file the same way."""
    if not switches or not instructions.wants_analysis(step.id, checks, env.stage, switches):
        return None
    try:
        return _analysis(env, head)
    except acparse.AcError:
        return None


def _budget_shape(env):
    """1.2.0 L3 (A wiring 2): {"template", "size"} of this Issue — the soft budget's row in policy.limits — when
    features.leader-limits is in effect (_leader_limits: stage 3+ and the base commit's settings — 1.2.0 DC5: stage 1-2
    keep the flat value, as every other part of the switch), else None: the mode's flat value
    (defaults.SOFT_BUDGET_USD, the calls of before). template = state.procedure.template (None before the plan
    answer), size = the committed analysis's at HEAD (None when it is not there or does not parse: the template's row,
    else the flat value)."""
    if not _leader_limits(env):
        return None
    template = ((env.state or {}).get("procedure") or {}).get("template")
    try:
        size = _analysis(env, gitops.head(env.ctx)).get("size")
    except (acparse.AcError, gitops.GitError, gitops.UnsafePath):
        size = None
    return {"template": template if isinstance(template, str) else None,
            "size": size if size in codes.Size.values() else None}


def _soft_budget(env, shape):
    """The soft budget (USD) of this run: policy.limits' for `shape` (_budget_shape), or the mode's flat value (1.4.0
    P7: either at most the repository's `limit:soft-budget` override)."""
    if shape is None:                                   # 1.4.0 P7: the flat value, a repository's limit override lower
        return policylimits.value("soft-budget", env.mode)
    return policylimits.value("soft-budget", env.mode, shape)


def _analysis(env, head):
    rel = f"{_specs(env.issue)}/analysis.md"
    text = _blob_text(env.ctx, head, rel)
    if text is None:
        raise acparse.AcError(f"{rel} is not committed")
    if env.stage >= 3:
        return env.units.acparse.parse_analysis(text, stage=env.stage, **_stage_select_kw(env), **_methods_kw(env))
    return acparse.parse_analysis(text)


def _run_check(env, step, attempt, head):
    """Stage 1 `check: plan-gate` = the I1 machine rule (§9.2)."""
    u = env.units
    brief = {"format": defaults.FORMAT, "issue": env.issue, "step": step.id, "attempt": attempt, "kind": CHECK,
             "base_sha": env.ctx.base_sha, "start_head": head, "created_at": store.now_ts(),
             "inputs": list(step.inputs), "facts": {}, "session": None, "run": None}
    store.write_brief(env.paths, step.id, attempt, brief)
    start = u.facts.start_facts(env.ctx, step.id, attempt, env.issue, CHECK)
    note = None
    try:
        analysis = _analysis(env, head)
        reasons = acparse.plan_rule_reasons(analysis)
    except acparse.AcError as e:
        reasons, note = ["analysis-unreadable"], str(e)
    facts = u.facts.finish_facts(env.ctx, start, env.proc, step)
    if reasons:
        env.plan_note = "I1: " + ", ".join(reasons) + (f" ({note})" if note else "")
        return statemachine.Outcome("stop", stop=SR.PLAN_GATE.value), facts
    _assumptions_comment(env, analysis.get("assumptions") or [], step.id, attempt)
    return statemachine.Outcome("done"), facts


def _assumptions_comment(env, items, step_id, attempt=None):
    """The assumption disclosure after the plan slot (§7.4) — the one comment of stage 1's
    plan rule and of every stage-2 plan answer. GhError / scan errors propagate."""
    body = "**Guild (gld) — assumptions from the analysis**\n\n" + (
        "\n".join(f"- {a}" for a in items) if items else "- (none listed)") + \
        "\n\nCorrect any of them with a comment; the engine stops at the next step to ask.\n"
    cid = github.post_comment(env.gh, env.issue, body, marker="assumptions", known=_known_comments(env))
    _engine_comment(env, cid)
    env.log(codes.LogEvent.COMMENT.value, step=step_id, attempt=attempt, data={"id": cid, "kind": "assumptions"})
    return cid


def _latest_facts(env):
    out = {}
    for s in env.state["steps"]:
        n = s.get("latest_attempt")
        if n:
            try:
                out[s["id"]] = store.read_facts(env.paths, s["id"], n)
            except FileNotFoundError:
                pass
    return out


def _latest_results(env):
    out = {}
    root = store._root(env.paths)
    for s in env.state["steps"]:
        n = s.get("latest_attempt")
        if not n:
            continue
        try:
            raw = fsafe.read_bytes(env.paths.attempt_file(s["id"], n, "result.json"), root=root,
                                   max_bytes=store.MAX_RECORD_BYTES)
            out[s["id"]] = json.loads(raw.decode("utf-8"))
        except (FileNotFoundError, ValueError, UnicodeDecodeError):
            pass
    return out


def _qa_checklist(env, head):
    for st in env.proc.steps:
        if st.kind == ROLE and st.name == "qa":
            for o in st.declared_outputs:         # 1.1.8: never the optional qa-report.md
                if not globs.is_glob(o):
                    text = _blob_text(env.ctx, head, o)
                    if text is not None:
                        return text
    return None


def _op_brief(env, step, attempt, head):
    store.write_brief(env.paths, step.id, attempt, {
        "format": defaults.FORMAT, "issue": env.issue, "step": step.id, "attempt": attempt, "kind": OP,
        "base_sha": env.ctx.base_sha, "start_head": head, "created_at": store.now_ts(),
        "inputs": list(step.inputs), "facts": {}, "session": None, "run": None})


def _stack(env):
    """Stage 4 (§2.4): {"issue": D, "tracker": T, "draft": bool} of a member stacked on gld/<D>, else None — from
    state.json only. 1.5.11 S: a person's `--base P` — basepr.stack_of (the pull request P and its branch; kept after
    P merged, so `sprint sync --issue` still finds the stack mark of a draft to ready)."""
    if env.state.get("base_pr"):
        return basepr.stack_of(env.state, BRANCH_PREFIX)
    base = env.state.get("base_branch") or ""
    num = base[len(BRANCH_PREFIX):] if base.startswith(BRANCH_PREFIX) else ""
    if not num.isdigit():
        return None
    return {"issue": int(num), "tracker": env.state.get("sprint"), "draft": bool(env.state.get("draft"))}


def _pr_body(env, head, followups=None, log=False):
    """The PR body text (prbody.build): stage 2 adds the engine-numbered discoveries, the leader notes
    and D27's public / private fact (V11); stage 3 the facts state.json does not hold (V16) —
    `followups` = state.followups after create-followups (None: the op has not run, the PR comes first).
    1.1.6: `log` → the work-log comment text of the same facts (prbody.work_log, stage 4)."""
    extra = {}
    if env.stage >= 2:
        disc = _done_gate_discoveries(env)
        lead = {"notes": _leader_notes(env)}
        if disc is not None:
            lead["discoveries"] = disc
        found = _done_gate_discoveries(env, "open_findings") if env.stage >= 3 else None
        if found:                                                  # 1.2.0 L8: the dispositions beside the majors
            lead["open_findings"] = found
        approved = (_done_gate_record(env, "input") or {}).get("human_approval") if env.stage >= 3 else None
        if isinstance(approved, dict):                             # 1.5.8 A: done-approval-reuse's AC sentence
            lead["human_approval"] = approved
        extra = {"leader": lead,
                 "public_repo": _public_repo(env) if prbodymod.security_discovery_count(disc) else None}
    if env.stage >= 3:
        extra["stage3"] = {"is_private": env.gstate.get("is_private"),       # prbody.build's stage-3 dict
                           "dry_run": bool(env.config.followups_dry_run()), "followups": followups}
    if env.stage >= codes.STAGE4:
        extra["stage4"] = {"stack": _stack(env), "allowed_test_changes": list(env.units.testchange.allowed(env.state)),
                           "mutations": env.units.mutation.load(env.paths, head)}          # prbody.build's stage-4 dict
        grants = testchangemod.leader_grants(env.state)
        if grants:
            extra["stage4"]["test_change_grants"] = grants                                 # 1.1.3: the leader's
        carried = testchangemod.reused(env.state)
        if carried:
            extra["stage4"]["test_change_reused"] = carried         # 1.5.8 A: a person's, from before a rollback
        if env.state.get("epic") is not None:
            extra["stage4"]["epic"] = env.state["epic"]                                     # 1.1.0 E4
        if log and _methods_on(env):
            extra["stage4"]["methods"] = _method_rows(env, head) or []                     # 1.2.0 R8b: 「방법」
        if log and _health_on(env) and _health_done_record(env) is not None:
            extra["stage4"]["health"] = _health_done_record(env)                           # 1.4.0 H1: 「코드 건강」
        maint = _maintenance_pr(env)
        if maint is not None:
            extra["stage4"]["maintenance"] = maint                                         # 1.5.0 item 2
    if _disclosure_shown(env):
        extra["disclosure_summary"] = _disclosure_summary(env)                             # 1.2.0 D4
    fn = env.units.prbody.work_log if log else env.units.prbody.build
    return fn(env.proc, env.state, _latest_facts(env), _latest_results(env), env.config,
              _qa_checklist(env, head), _analysis(env, head), **extra)


def _maintenance_pr(env):
    """1.5.0 item 2: prbody's stage4["maintenance"] — the Issue one the collector made (maintenance.pr_facts of the
    Issue read at the start: guild:maintenance and the engine's marker); else None. 1.5.0 M2b-D1: no switch — an Issue
    `maintenance file --once` made while features.maintenance is off gets the same head and Supersedes lines (the switch
    decides what is made and what the flow starts, not what an existing maintenance Issue is). 1.5.0 (user
    decision 12-12): `dependabot_hint` = maintenance.DEPENDABOT_HINT_KO when this machine's last collector scan of the
    repository (maintenance/last-scan.json) says `dependabot.hint` — absent otherwise (no scan, unreadable: the facts of
    before)."""
    got = maintenancemod.pr_facts(env.issue_data)
    if got is not None and maintenancemod.scan_hint(_maintenance_last_scan(env)):
        got["dependabot_hint"] = maintenancemod.DEPENDABOT_HINT_KO
    return got


def _maintenance_last_scan(env):
    """1.5.0 (12-12): the collector's last-scan.json of this repository on this machine, or None (none, unreadable)."""
    try:
        home = env.paths.engine_home
        path = os.path.join(pathsmod.maintenance_dir(home, env.repo), maintenancemod.LAST_SCAN_FILE)
        return json.loads(fsafe.read_bytes(path, root=home, max_bytes=4 * 1024 * 1024).decode("utf-8"))
    except (AttributeError, OSError, ValueError, fsafe.UnsafePath):
        return None


def _write_work_log(env, step_id, attempt, head, followups=None):
    """1.1.6 (human decision 12-01, "PR 본문 / 작업 일지 분리"): from stage 4 the work log — the engine's one comment on
    the PR (github.upsert_work_log: PATCH in place, a retry finds the comment a lost write made) — right after the PR is
    made and on every later PR write. Its id goes to state.github.work_log_comment_id and engine_comment_ids. A failure
    is a warning: the PR is made and recorded either way, the next write tries again."""
    pr = env.gstate.get("pr_number")
    if env.stage < codes.STAGE4 or not pr:
        return None
    try:
        text = _pr_body(env, head, followups=followups, log=True)
        cid = env.units.github.upsert_work_log(env.gh, pr, env.gstate.get("work_log_comment_id"), text)
    except (github.GhError, outbound.ScanError, outbound.SecretDetected, prbodymod.PrBodyError) as e:
        env.log(codes.LogEvent.WARNING.value, step=step_id, attempt=attempt,
                note=f"the work-log comment of PR #{pr} was not written: {e}"[:500], data={"kind": "work-log"})
        return None
    new = env.gstate.get("work_log_comment_id") != cid
    env.gstate["work_log_comment_id"] = cid
    _engine_comment(env, cid)
    env.log(codes.LogEvent.COMMENT.value, step=step_id, attempt=attempt,
            data={"id": cid, "kind": "work-log", "created": new})
    env.save()
    return cid


def _run_pr(env, step, attempt, head):
    u = env.units
    _op_brief(env, step, attempt, head)
    start = u.facts.start_facts(env.ctx, step.id, attempt, env.issue, OP)
    F = codes.FailureCode

    def done_facts():
        return u.facts.finish_facts(env.ctx, start, env.proc, step, **_facts_kw(env))

    if not gitops.tree_state(env.ctx)["clean"]:
        return statemachine.Outcome("failed", code=F.CHECK_FAILED.value,
                                    detail=codes.CheckFailedReason.DIRTY_TREE.value), done_facts()
    _closed_pr_guard(env)                  # RB2: no push and no PATCH for a recorded PR a human closed meanwhile
    try:
        outbound.check_push_range(env.ctx, head, env.plugin_root)
    except outbound.SecretDetected:
        return statemachine.Outcome("stop", stop=SR.SECRET_DETECTED.value), done_facts()
    except outbound.CloseKeyword:
        return statemachine.Outcome("stop", stop=SR.CLOSE_KEYWORD.value), done_facts()
    try:
        flag = gitops.push(env.ctx, head)
    except gitops.RemoteDiverged:
        return statemachine.Outcome("stop", stop=SR.REMOTE_DIVERGED.value), done_facts()
    env.log(codes.LogEvent.PUSH.value, step=step.id, attempt=attempt,
            data={"sha": head, "branch": env.ctx.branch, "flag": flag})
    body = _pr_body(env, head)
    if env.stage >= 3 and env.gstate.get("pr_number"):
        # E31: the same PR again (push + PATCH, no new PR)
        u.github.update_pr(env.gh, env.gstate["pr_number"], body, env.issue)
        env.log(codes.LogEvent.PR_UPDATED.value, step=step.id, attempt=attempt,
                data={"number": env.gstate["pr_number"], "head": head})
        _write_work_log(env, step.id, attempt, head)
        if not _followups_step(env):
            _done_comment(env, step.id)
        return statemachine.Outcome("done"), done_facts()
    title = _pr_title(env)
    pr = github.create_pr(env.gh, env.ctx.branch, env.base_branch, title, body, closes=env.issue,
                          not_before=env.state.get("created_at"), **({"draft": True} if env.state.get("draft") else {}))
    env.gstate["pr_number"] = pr["number"]
    env.gstate["pr_url"] = pr.get("url")
    env.log(codes.LogEvent.PR_CREATED.value, step=step.id, attempt=attempt, data=pr)
    env.save()                                  # 1.1.6: the PR is recorded before the work-log write can fail
    _write_work_log(env, step.id, attempt, head)
    if not (env.stage >= 3 and _followups_step(env)):      # E20: the completion comment moves behind the follow-ups
        _done_comment(env, step.id)
    return statemachine.Outcome("done"), done_facts()


def _pr_title(env):
    """The PR title (prbody.title). 1.1.2: with the repository's pr_title rule the running template picks the
    type prefix (word_app: 7 engine PRs failed CI's `type: …` title check); a title the rule's pattern still
    misses is used anyway with a warning line — the PR step never fails over its title. No rule = as before."""
    q = getattr(env.config, "pr_title", None)
    rule = q() if callable(q) else None
    if rule is None:
        return env.units.prbody.title(env.issue_data.get("title") or "", env.issue)
    template = None if procmod.is_start_only(env.proc) else env.proc.origin.get("template")
    title = env.units.prbody.title(env.issue_data.get("title") or "", env.issue, rule=rule, template=template)
    if prbodymod.title_misses(title, rule):
        note = f"the PR title {title!r} does not match pr_title.pattern (template {template}); created anyway"
        env.say(f"warning: {note}")
        env.log(codes.LogEvent.WARNING.value, note=note[:500], data={"kind": "pr-title"})
    return title


def _done_comment(env, step_id):
    """The completion comment (§4.3). Posted once per Issue from stage 3 (a resumed op, a PR update)."""
    if env.stage >= 3 and any(l.get("event") == codes.LogEvent.COMMENT.value
                              and (l.get("data") or {}).get("kind") == "done" for l in store.read_log(env.paths)):
        return
    cid = github.post_comment(env.gh, env.issue,
                              f"**Guild (gld) — done**\n\n- pull request: {env.gstate.get('pr_number')}\n",
                              marker="done", known=_known_comments(env))
    _engine_comment(env, cid)
    env.log(codes.LogEvent.COMMENT.value, step=step_id, data={"id": cid, "kind": "done"})


# --- stage 3: follow-up Issues (E19–E21, V8) ---------------------------------------------------------

def _followups_step(env):
    return next((s for s in env.proc.steps if s.kind == OP and s.name == codes.OpKind.CREATE_FOLLOWUPS.value), None)


def _done_gate_call(env):
    """(check step id, attempt) of the last done-gate call when that call approved — or (1.1.6, path audit F13, jli
    #256: D8–D10 were lost) escalated and a human then approved the done-gate: the leader's dispositions of that
    answer are the ones the PR body already announces, and dropping them is a requirement lost without a follow-up
    Issue. None when there is no such call (no leader call, or it failed)."""
    calls = [c for c in env.state.get("leader_calls") or () if c.get("situation") == SR.DONE_GATE.value]
    if not calls or calls[-1].get("answer") not in (codes.LeaderAnswer.APPROVE.value, codes.LeaderAnswer.ESCALATE.value):
        return None
    step = next((s for s in env.proc.steps if s.kind == CHECK and s.name == codes.CheckKind.DONE_GATE.value), None)
    return None if step is None else (step.id, calls[-1]["sessions"][-1])


def security_findings_file(paths):
    return paths.security_findings


def read_security_findings(paths):
    """The engine-local security findings text (E21), or None — shown by `status`."""
    try:
        return fsafe.read_bytes(security_findings_file(paths), root=store._root(paths),
                                max_bytes=store.MAX_RECORD_BYTES).decode("utf-8")
    except FileNotFoundError:
        return None


def _record_followup(env, row):
    """One final row of github.apply_followups → state.followups + log, saved before the next GitHub write
    (a crash after this never repeats the item — TF5)."""
    env.state.setdefault("followups", []).append(dict(row))
    if not row["private_path"]:
        ev = codes.LogEvent.FOLLOWUP_CREATED if row["disposition"] == codes.DiscoveryDisposition.FOLLOWUP.value \
            else codes.LogEvent.FOLLOWUP_COMMENTED
        env.log(ev.value, data={"key": row["key"], "kind": row["kind"], "number": row["number"],
                                "dry_run": row["dry_run"]})
    env.save()


def _followup_work(env, step, attempt):
    """(items, index, answer) of create-followups: prbody.followup_items over the engine-numbered discoveries
    of the approving done-gate call (a human approval uses no leader disposition) and the deferred rows.
    A disposition the engine cannot read or that breaks a rule the leader check guarantees → FactMissing
    (§9.3, fail-closed). Follow-ups past the `followups` cap for this Issue (a PR re-entry) are left out."""
    at = _done_gate_call(env)
    answer = None
    if at is not None:
        answer = _read_result(env, *at)
        if answer is None:
            raise factsmod.FactMissing("done-gate answer", f"runs/{at[0]}/{at[1]}/result.json is not readable")
    index = _done_gate_discoveries(env) or []
    human = answer is not None and answer.get("answer") == codes.LeaderAnswer.ESCALATE.value

    found = _done_gate_discoveries(env, "open_findings")         # 1.2.0 L8

    deferred_acs = _human_deferred_acs(env, answer)              # 1.5.7 A P2 — off: none, the call of before

    def work(ans):
        return env.units.prbody.followup_items(env.issue, env.gstate.get("pr_number"), index, ans,
                                               is_private=env.gstate.get("is_private"),
                                               deferred_rows=env.state.get("deferred_rows") or None,
                                               **({"findings": found} if found else {}),
                                               **({"deferred_acs": deferred_acs} if deferred_acs and ans else {}))
    try:
        items = work(answer)
    except prbodymod.PrBodyError as e:
        if not human:
            raise factsmod.FactMissing("done-gate dispositions", str(e)[:500]) from None
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                note=f"a human approved after the leader's escalate, whose dispositions cannot be used: {e}"[:500])
        answer, items = None, work(None)
    if human and any(it.get("key", "")[:1] in ("D", "O") for it in items):
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                note="a human approved the done-gate after the leader's escalate: the leader's follow-up / duplicate "
                     "dispositions of that answer are carried out (1.1.6)")
    F = codes.DiscoveryDisposition.FOLLOWUP.value
    done = {f["key"] for f in env.state.get("followups") or ()}
    used = statemachine.round_used(env.state, "followups")
    out = []
    for it in items:
        if it["disposition"] == F and defaults.leader_followup(it["key"]) and it["key"] not in done \
                and not it.get("private_path"):
            if used >= limitsmod.value("followups"):
                env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                        note=f"follow-up {it['key']} not created: {limitsmod.value('followups')} already for this Issue (cap)")
                continue
            used += 1
        out.append(it)
    out += _split_items(env)                                            # 1.2.0 L2
    return out, index, answer


def _split_items(env):
    """1.2.0 L2: one follow-up item per state.limit_splits entry — the catalog steps a limit-reached `split` held
    back, with the leader's note (not counted against the followups cap: `split` is offered only under it)."""
    out = []
    for sp in env.state.get("limit_splits") or ():
        kind = defaults.LIMIT_SPLIT_KIND
        body = "\n".join(["**Guild (gld) 후속 이슈 — 상한에서 나눈 단계**", "", f"- 원래 이슈: #{env.issue}",
                          f"- PR: #{env.gstate.get('pr_number')}" if env.gstate.get("pr_number") else "- PR: (없음)", "",
                          f"원래 이슈의 리더가 `{sp['cap']}` 상한에서 `split` 으로 이번 PR에서 뺀 단계입니다:", ""]
                         + [f"- `{s}`" for s in sp["steps"]] + ["", "리더 메모:", "", (sp.get("note") or "").strip()
                                                                 or "(없음)", ""])
        out.append({"key": github.followup_key("split", [sp["cap"], sp["steps"], sp.get("note"), sp.get("at")]),
                    "source": "split", "kind": kind, "disposition": codes.DiscoveryDisposition.FOLLOWUP.value,
                    "title": f"상한에서 나눈 단계 — Issue {env.issue} ({', '.join(sp['steps'])})", "body": body,
                    "labels": [github.FOLLOWUP_LABEL], "type_label": defaults.FOLLOWUP_TYPE_LABELS.get(kind),
                    "target": None, "private_path": False})
    return out


def _triage_pending_kw(env):
    """1.2.0 TR1 (triage.md §2.2): with the base commit's `features.triage` on, every follow-up Issue this run creates
    waits for the triage meeting — apply_followups puts github.TRIAGE_LABEL on it. Off: no argument (as before)."""
    cfg = env.config
    return {"pending_label": github.TRIAGE_LABEL} if cfg is not None and cfg.feature("triage") else {}


def _run_followups(env, step, attempt, head):
    """op create-followups (E20, E21, A4): github.apply_followups over prbody.followup_items, then the PR body
    and the completion comment.

    Idempotent: state.followups (done keys) + the GitHub marker. A GitHub failure is infra (step_once) — the
    PR stays, resume runs this op again and skips what is recorded. The dry run (repo-config
    `followups_dry_run`) writes nothing to GitHub but the PR body: the would-be writes go to the engine-local
    record. The security findings record is engine-local (every security discovery, any visibility)."""
    u = env.units
    _op_brief(env, step, attempt, head)
    start = u.facts.start_facts(env.ctx, step.id, attempt, env.issue, OP)
    items, index, answer = _followup_work(env, step, attempt)
    security_md = u.prbody.security_findings_md(env.issue, index, answer, env.gstate.get("is_private"))
    pending = _triage_pending_kw(env)
    rows = u.github.apply_followups(
        env.gh, items, issue=env.issue, dry_run=bool(env.config.followups_dry_run()),
        done_keys=[f["key"] for f in env.state.get("followups") or ()], on_row=lambda r: _record_followup(env, r),
        dry_run_path=env.paths.followups_dry_run, security_md=security_md,
        security_path=env.paths.security_findings if security_md is not None else None,
        root=store._root(env.paths), **pending)
    private = [r for r in rows if r["private_path"]]
    if private:
        env.log(codes.LogEvent.SECURITY_PRIVATE_PATH.value, step=step.id, attempt=attempt, data={"count": len(private)})
    if items or security_md is not None:
        # the body after the op: prbody lists what the op made (stage3 `followups`)
        body = _pr_body(env, head, followups=list(env.state.get("followups") or ()))
        u.github.update_pr(env.gh, env.gstate["pr_number"], body, env.issue)
        env.log(codes.LogEvent.PR_UPDATED.value, step=step.id, attempt=attempt,
                data={"number": env.gstate["pr_number"], "head": head})
        _write_work_log(env, step.id, attempt, head, followups=list(env.state.get("followups") or ()))
    _done_comment(env, step.id)
    return statemachine.Outcome("done"), u.facts.finish_facts(env.ctx, start, env.proc, step, **_facts_kw(env))


def _sstate(env, step_id):
    for s in env.state["steps"]:
        if s["id"] == step_id:
            return s
    raise statemachine.StateError(f"step {step_id!r} is not in state.json")


def _record_facts(env, step_id, attempt, facts, outcome, status):
    if facts is None:
        return
    facts["outcome"] = _outcome_fields(outcome, status)
    inputs = _attempt_inputs(env, step_id, attempt, facts)
    if inputs is not None:
        facts["inputs"] = inputs                                    # 1.2.0 S4: record only
        _shadow_rerun(env, step_id, attempt, inputs)
    store.write_facts(env.paths, step_id, attempt, facts)
    n = len(facts.get("warnings") or ())
    if n:
        env.state["totals"]["warnings"] = env.state["totals"].get("warnings", 0) + n
        for w in facts["warnings"]:
            env.log(codes.LogEvent.WARNING.value, step=step_id, attempt=attempt, note=f"{w.get('fact')}: {w.get('note')}")


def _record_disclosure(env, step, attempt, facts, report=None):
    """1.2.0 D1: when a developer (work role) attempt ends with facts, write its disclosure.report — what the branch
    changes that a role must disclose (policy.disclosure), declared or not (D2: the result's `exceptions`, switch on;
    off, all undeclared). Record only: nothing reads it, an undeclared item blocks nothing — but 1.2.0 A2: with a
    rule switch in effect, R (_disclosure_return) computed it already and passes it as `report` (one computation).
    Never raises: a computation that fails is written as status failed; a report that cannot be written is a
    warning line."""
    try:
        if facts is None or step.kind != ROLE or step.role_class != codes.RoleClass.WORK.value:
            return
    except Exception:  # noqa: BLE001
        return
    if report is None:
        report = _disclosure_computed(env, step, attempt, facts)
    for r in (report, None):
        try:
            if r is None:
                r = disclosure.failed(issue=env.issue, step=step.id, attempt=attempt, error=problem)
            store.write_disclosure(env.paths, step.id, attempt, r)
            return
        except Exception as e:  # noqa: BLE001
            problem = e
    try:
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                note=f"disclosure report not written: {type(problem).__name__}: {problem}"[:1000])
    except Exception:  # noqa: BLE001
        pass


def _disclosure_computed(env, step, attempt, facts):
    """policy.disclosure.report of the attempt (_disclosure_report), or a failed record — never raises."""
    try:
        return _disclosure_report(env, step, attempt, facts)
    except Exception as e:  # noqa: BLE001 — a record of what to disclose never stops the engine
        return disclosure.failed(issue=env.issue, step=step.id, attempt=attempt, error=e)


def _returning_kinds(env, step):
    """1.2.0 A2: the computed kinds R sends `step` back for — those of every ③ rule switch in effect
    (policy.disclosure.SWITCH_KINDS; a switch is in effect only with features.disclosure on, features.enabled), for a
    work role of stage 3+ (_disclosure_on). () when none: R does nothing and nothing of A2 happens."""
    if not _disclosure_on(env, step):
        return ()
    return tuple(k for name, kinds in disclosure.SWITCH_KINDS.items() if featuresmod.enabled(env.config, name)
                 for k in kinds)


def _foreign_unshown(env, step, attempt, outcome, facts):
    """1.2.0 C1 — fail closed: with allow-foreign-file in effect, a work attempt judge_role passed although its
    ownership fact holds foreign outputs (disclosed) → (outcome, report). Every one of them must be an other-role-file
    item of the attempt's disclosure report (its path or a rename's `from`); one that is not — the change does not
    show it (the step put another step's file back to the base, or a report that is not ok) — fails the attempt as
    before: check-failed foreign-output with the way back for those paths (the on_fail path). All shown: the facts'
    `ownership.disclosed` = each path's blob at end_head — the reference the later non-work steps take for it
    (results._ownership; R may still send this attempt back, then it is no done attempt and counts for nothing).
    Nothing to look at: (outcome, None) — the engine of before."""
    if outcome.status != "done" or facts is None or not _foreign_file_disclosed(env) \
            or step.role_class != codes.RoleClass.WORK.value:
        return outcome, None
    foreign = (facts.get("ownership") or {}).get("foreign") or []
    if not foreign:
        return outcome, None
    report = _disclosure_computed(env, step, attempt, facts)
    shown = set()
    if report.get("status") == "ok":
        for it in report.get("items") or ():
            if it.get("kind") == disclosure.OTHER_ROLE_FILE:
                shown.update(p for p in (it.get("path"), it.get("from")) if p)
    left = [f for f in foreign if f["path"] not in shown]
    if not left:
        head = facts.get("end_head") or gitops.head(env.ctx)
        kept = []
        for f in foreign:                         # the reference of the steps after it (results._ownership)
            at = gitops.blob(env.ctx, head, f["path"])
            kept.append({"path": f["path"], "owner_step": f["owner_step"], "blob": at[1] if at else None})
        facts["ownership"]["disclosed"] = kept
        return outcome, report
    env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
            note=(f"{len(left)} foreign output(s) the disclosure report does not show — failed as before: "
                  + ", ".join(f["path"] for f in left[:5]) + (" …" if len(left) > 5 else ""))[:1000])
    return statemachine.Outcome("failed", code=codes.FailureCode.CHECK_FAILED.value,
                                detail=codes.CheckFailedReason.FOREIGN_OUTPUT.value,
                                errors=[resultsmod.foreign_error(f) for f in left]), report


def _local_path_return(env, step, attempt, outcome, facts):
    """1.5.2 A (jli #327 rc.5): a role attempt of stage 3+ that passed but whose commits ADD a line carrying the
    running user's home path (outbound.home_hits: its literal path, `/Users/<name>`, `/home/<name>`) — a runner's,
    an installer's or a log's text pasted into a committed file — fails check-failed local-path: the on_fail path
    (counted, like foreign-output), the errors name each file:line and say to write `~`. Only the lines
    start_head..end_head adds: a line the repository had is never looked at. facts `local_path` = [{path, line}]
    (no text — the record is masked too). Nothing to look at (not done, no facts, no commits, stage 2-): outcome."""
    if outcome.status != "done" or facts is None or env.stage < 3 or step.kind != ROLE:
        return outcome
    start, end = facts.get("start_head"), facts.get("end_head")
    if not start or not end or start == end:
        return outcome
    hits = [(p, n) for p, n, text in gitops.added_lines(env.ctx, start, end) if outbound.home_hits(text)]
    if not hits:
        return outcome
    facts["local_path"] = [{"path": p, "line": n} for p, n in hits[:50]]
    where = ", ".join(f"{p}:{n}" for p, n in hits[:5]) + (" …" if len(hits) > 5 else "")
    env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
            note=f"{len(hits)} added line(s) carry the local home path — sent back: {where}"[:1000])
    return statemachine.Outcome("failed", code=codes.FailureCode.CHECK_FAILED.value,
                                detail=codes.CheckFailedReason.LOCAL_PATH.value,
                                errors=[f"{p}:{n}: a local home path (OS account name) in a committed line — write it "
                                        f"as `~` (`~/.npmrc`, `~/proj/…`) or drop the line" for p, n in hits[:20]])


def _disclosure_return(env, step, attempt, outcome, facts, report=None):
    """1.2.0 A2 — the common device R (plan-e-3 §2.1, direction §2): a work attempt that PASSED, with a rule switch
    in effect, whose branch carries undeclared items of the switched kinds → the step goes back to itself once
    (statemachine.return_undeclared: check-failed / undeclared-exception, `returned.errors` = the items and "revert
    or declare"; disclosure_returns + 1, never on_fail, never `returns` — no ladder raise). Its last return sources
    are worked off (as a done step's). Again undeclared after RETURNS_MAX: no return, a warning line — the done-gate
    leader judges them (D4's section). 1.2.0 A3: an item of allow-test-change's kinds on a path a test-change allowance
    of the Issue names (testchange.allowed, stage 4) counts as declared — the allowance path stays (switch off
    compatibility) and what it allowed needs no second declaration. Returns (report, sent_back): report = the disclosure report it computed (None
    when it computed none), sent_back = (outcome, decision) of the return or None. No switch in effect, an attempt
    that did not pass, no facts: (None, None) — the engine of before, byte for byte. 1.2.0 C1: `report` = the one
    _foreign_unshown computed already (not computed twice)."""
    if outcome.status != "done" or facts is None:
        return None, None
    kinds = _returning_kinds(env, step)
    if not kinds:
        return None, None
    if report is None:
        report = _disclosure_computed(env, step, attempt, facts)
    granted = env.units.testchange.allowed(env.state) if env.stage >= codes.STAGE4 and env.state else ()
    items = disclosure.undeclared_of(report, kinds, granted=granted)      # 1.2.0 A3: an allowance = declared
    if not items:
        return report, None
    s = _sstate(env, step.id)
    if s.get("disclosure_returns", 0) >= disclosure.RETURNS_MAX:
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                note=(f"{len(items)} undeclared item(s) of switched kinds again after "
                      f"{s['disclosure_returns']} return(s) — not sent back; the done-gate leader judges them: "
                      + ", ".join(f"{i['kind']} {i['path'] or ''}".strip() for i in items[:5])
                      + (" …" if len(items) > 5 else ""))[:1000])
        return report, None
    failed = statemachine.Outcome("failed", code=codes.FailureCode.CHECK_FAILED.value,
                                  detail=codes.CheckFailedReason.UNDECLARED_EXCEPTION.value,
                                  errors=disclosure.return_errors(items))
    s.pop("return_sources", None)                 # what sent it back before is worked off: this attempt passed
    decision = statemachine.return_undeclared(env.state, env.proc, step.id, failed, data={
        "undeclared": len(items), "kinds": sorted({i["kind"] for i in items}),
        "paths": [i["path"] for i in items if i["path"]][:20]})
    return report, (failed, decision)


def _disclosure_on(env, step):
    """1.2.0 D2: the repository switched features.disclosure on (the base commit's settings) and `step` is a work role
    of stage 3+ — its session declares `exceptions` (instruction section, result schema) and its disclosure report
    compares them. Off (the default): nothing of D2 happens."""
    return (env.stage >= 3 and step.role_class == codes.RoleClass.WORK.value
            and featuresmod.enabled(env.config, "disclosure"))


def _disclosure_shown(env):
    """1.2.0 D4: the repository switched features.disclosure on (the base commit's settings) and the engine runs stage
    3+ — the work log / PR show the comparison and the done-gate leader reads it. Off (the default): as before."""
    return env.stage >= 3 and featuresmod.enabled(env.config, "disclosure")


def _disclosure_summary(env):
    """1.2.0 D4: policy.disclosure.summary of the branch's disclosure report — the latest attempt of the last
    developer (work role) step that has one, in procedure order (a report covers merge-base..end_head: the branch so
    far). No such attempt or no report → missing; a report the engine cannot read → unreadable (never raises).
    1.3.0 C1: with features.code-comments in effect the summary carries the report's `comments` (the PR's line, the
    done-gate leader's `done_gate.disclosure.comments`, review-design's fact); off, the summary of before."""
    last = None
    for s in env.proc.steps:
        if s.role_class == codes.RoleClass.WORK.value and _sstate(env, s.id).get("latest_attempt"):
            last = s
    if last is None:
        return disclosure.summary(None)
    n = _sstate(env, last.id)["latest_attempt"]
    try:
        rep = store.read_record(env.paths, env.paths.attempt_file(last.id, n, store.DISCLOSURE_FILE),
                                "disclosure")
    except Exception as e:  # noqa: BLE001 — CorruptFile, FormatMismatch, an unsafe path: a report it cannot read
        return disclosure.summary(None, step=last.id, attempt=n, status=disclosure.UNREADABLE,
                                  error=f"{type(e).__name__}: {e}")
    if rep is None:
        return disclosure.summary(None, step=last.id, attempt=n)
    return disclosure.summary(rep, comments=_code_comments(env))           # 1.3.0 C1: its comments when on


def _disclosure_report(env, step, attempt, facts):
    """1.2.0 D1: policy.disclosure.report over merge-base..end_head (the branch so far, committed) with the facts the
    policy may not look up itself: the repository settings, the other steps' outputs THIS attempt changed, whether
    the Issue is a bug fix and was reproduced, the round's cost against the soft cap. 1.2.0 D2: with
    features.disclosure on, `declared` = the attempt result's `exceptions` (results.exceptions) — record only.
    1.2.0 D5: with it on, also `complexity` = complexity.row of the same patch text (the test judgment of the items,
    the repository's baseline lines or the absolute ones); off, no such key. D5 extension: the row's `reach` — the new
    functions and classes looked up as words in the tree at `head` (codequery.word_hits, one git grep); a lookup that
    fails is the reach's `failed`, the numbers stand. 1.3.0 C1: with it on, also `comments` = comments.row of the
    same patch text (the same test judgment; this repository's Issue / PR URLs) — recorded whatever
    features.code-comments says (the baseline of a repository that has it off); off, no such key. With it on, a base
    test file the branch only adds lines to is `test-extended` (exempt — Context.extended); off, `test-modified`.
    1.2.0 C1: with allow-foreign-file in effect the owners also hold every item of the attempt's ownership fact (the
    branch's foreign outputs, whichever attempt changed them) — each is an other-role-file item where the change has
    the path.
    1.2.0 B2: with allow-config-change in effect too, a CI / runner / comparison file whose lines loosen a check is
    `config-loosening` (Context.loosening); and the developer's result schema offers that kind (`exceptions` = the
    switches in effect, results.result_schema). 1.5.0: with delete-orphan-goldens in effect, a deleted golden the
    engine finds orphaned is `golden-orphaned` (Context.orphaned, _orphaned_goldens)."""
    head = facts.get("end_head") or gitops.head(env.ctx)
    base = gitops.merge_base(env.ctx, head)
    diff = gitops.git(env.ctx, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "-M", "--ignore-submodules=none",
                      base, head)
    changes = disclosure.parse(gitops.name_status(env.ctx, base, head), diff)
    rows = facts.get("attempt_files")
    attempt_paths = {r["path"] for r in rows if isinstance(r, dict) and r.get("path")} \
        if isinstance(rows, list) else None
    bugfix, reproduced = _disclosure_repro(env)
    on = _disclosure_on(env, step)
    owners = _disclosure_owners(env, step, attempt_paths)
    if owners is not None and _foreign_file_disclosed(env):         # 1.2.0 C1: every item the ownership check found
        for f in (facts.get("ownership") or {}).get("foreign") or ():
            owners.setdefault(f["path"], f["owner_step"])
    ctx = disclosure.Context(settings=env.config, issue=env.issue, owners=owners,
                             bugfix=bugfix, reproduced=reproduced, cost=_disclosure_cost(env),
                             attempt_paths=attempt_paths, extended=on,
                             loosening=on and allowance.CONFIG_CHANGE in _rule_switches(env),       # 1.2.0 B2
                             test_files_exempt=bool(_irreversible_switches(env)),                    # 1.3.0 C2
                             orphaned=_orphaned_goldens(env, changes, head) if on else None)         # 1.5.0
    declared = resultsmod.exceptions(_read_result(env, step.id, attempt)) if on else ()
    cx = complexitymod.row(diff, lambda p: disclosure.is_test(p, ctx), env.repo,                    # 1.2.0 D5
                           hits=lambda names: codequery.word_hits(env.ctx.work_tree, head, names, env.environ)) \
        if on else None                                       # D5 extension: where the new names are used (`reach`)
    cm = commentsmod.row(diff, lambda p: disclosure.is_test(p, ctx), env.repo) if on else None        # 1.3.0 C1
    return disclosure.report(changes, ctx, issue=env.issue, step=step.id, attempt=attempt, base=base, head=head,
                             declared=declared, complexity=cx, comments=cm)


def _orphaned_goldens(env, changes, head):
    """1.5.0 (features.delete-orphan-goldens in effect — else None): {path: {names, base_refs}} of the base goldens the
    change deletes (categories golden / test only) that runner.golden_orphan finds orphaned at `head` — the disclosure
    report's Context.orphaned, the facts the frozen check judges with. A git error leaves that path out."""
    if allowance.ORPHAN_GOLDENS not in _rule_switches(env):
        return None
    rc = env.config
    out = {}
    for fc in changes:
        if fc.change != "deleted" or not allowance.golden_only(runnermod.verification_categories(rc, fc.path)):
            continue
        facts = runnermod.golden_orphan(env.ctx, rc, head, fc.path)
        if facts is not None:
            out[fc.path] = {"names": facts["names"], "base_refs": facts["base_refs"]}
    return out


def _disclosure_owners(env, step, attempt_paths):
    """1.2.0 D1: {path: owner step} of the paths this attempt changed that another step's outputs own
    (policy.ownership.owner with results.owned_files, as the ownership check asks), or None (unknown)."""
    if attempt_paths is None:
        return None
    try:
        owned = resultsmod.owned_files(env.paths, env.proc)
    except Exception:  # noqa: BLE001 — FactMissing and the like: the owners are unknown
        return None
    out = {}
    for p in sorted(attempt_paths):
        o = ownership.owner(p, {"procedure": env.proc, "owned": owned})
        if o is not None and o != step.id:
            out[p] = o
    return out


def _disclosure_repro(env):
    """1.2.0 D1: (bugfix, reproduced) — bugfix = _bug_issue says this is a bug Issue; reproduced = a repro-red run of
    the procedure is done (True), the procedure has none (False), it has one not done yet (None). Unknown → None."""
    try:
        bug = _bug_issue(env) is not None
    except Exception:  # noqa: BLE001
        return None, None
    if not bug:
        return False, None
    runs = [s for s in env.proc.steps if s.kind == RUN and _is_repro_run(env, s.name)]
    if not runs:
        return True, False
    done = any(_sstate(env, s.id)["status"] == codes.StepStatus.DONE.value for s in runs)
    return True, (True if done else None)


def _disclosure_cost(env):
    """1.2.0 D1: {"spent": this round's Issue cost (budget.issue_cost_split, read only — the state's totals are
    refreshed later), "soft": the mode's soft cap} or None."""
    try:
        spent = budget.issue_cost_split(env.paths, env.state)[0] - budget.round_cost_base(env.state)
        return {"spent": spent, "soft": _soft_budget(env, _budget_shape(env))}
    except Exception:  # noqa: BLE001
        return None


STALE_SHADOW_MAX = 100
"""1.2.0 S4: stale-shadow log lines of one engine run, at most."""
STALE_SHADOW_CHANGED_MAX = 20


def _stale_shadow(env, where, step_id, since, engine, verdict, changed=(), attempt=None):
    """1.2.0 S4: one `stale-shadow` line — what the engine did to a step that had finished (attempt `since`) differs
    from what the fingerprints of its inputs say (target-design §3.4, shadow mode). `engine`: run / reset / reuse /
    keep; `verdict`: artifacts.SAME / CHANGED. Once per step and finished attempt, at most STALE_SHADOW_MAX per run.
    The engine already did what it does; never raises."""
    try:
        key = (step_id, since)
        if key in env.stale_seen or len(env.stale_seen) >= STALE_SHADOW_MAX:
            return
        env.stale_seen.add(key)
        env.log(codes.LogEvent.STALE_SHADOW.value, step=step_id, attempt=attempt,
                data={"where": where, "engine": engine, "artifacts": verdict, "since": since,
                      "changed": list(changed)[:STALE_SHADOW_CHANGED_MAX]})
    except Exception:  # noqa: BLE001 — a shadow never stops the engine
        pass


def _finished_inputs(env, step_id, before=None):
    """1.2.0 S4: (attempt, facts.inputs or None) of the step's latest attempt (before `before`) that finished done,
    or (None, None)."""
    for n in sorted(store.attempt_numbers(env.paths, step_id), reverse=True):
        if before is not None and n >= before:
            continue
        try:
            fx = store.read_facts(env.paths, step_id, n)
        except (FileNotFoundError, store.CorruptFile, store.FormatMismatch, ValueError):
            continue
        if (fx.get("outcome") or {}).get("status") == codes.StepStatus.DONE.value:
            return n, fx.get("inputs")
    return None, None


def _contract_changed(env, step_id, a, b):
    """1.2.0 S4: the two attempts' briefs name another role or other checks (a mandatory rule added one — rules.apply
    resets the step for it): a rerun the inputs do not explain, not a saving. A missing brief → False."""
    x, y = (store.read_brief_or_none(env.paths, step_id, n) for n in (a, b))
    if x is None or y is None:
        return False
    return (x.get("role"), list(x.get("checks") or ())) != (y.get("role"), list(y.get("checks") or ()))


def _shadow_rerun(env, step_id, attempt, inputs):
    """1.2.0 S4: a new attempt of a step that had finished — whatever sent it back (a return, a leader or human
    rerun, §4.4-3, a rule) — that was given the same artifacts as the finished attempt: incremental rerun would have
    kept the finished one (a saving candidate) — unless its role or checks changed (_contract_changed). Compared
    lazily, when the attempt ran (target-design §3.4: a reset target has not run yet when the reset happens). Never
    raises."""
    try:
        if not inputs.get("complete"):
            return
        since, prev = _finished_inputs(env, step_id, before=attempt)
        if since is None or _contract_changed(env, step_id, since, attempt):
            return
        verdict, _ = artifacts.compare(prev, inputs["artifacts"])
        if verdict == artifacts.SAME:
            _stale_shadow(env, "rerun", step_id, since, "run", verdict, attempt=attempt)
    except Exception:  # noqa: BLE001
        pass


def _in_texts_now(env, step, head, cache):
    """1.2.0 S4: ({in/ file name: the text _write_in_files would write for a new attempt of `step` at `head`},
    [names it cannot make without a side effect or an attempt: failure-summary, git-history, repo-facts (fetches),
    github-facts (gh)]). `cache` keeps the texts that do not depend on the step for one comparison round."""
    def cached(key, fn):
        if key not in cache:
            cache[key] = fn()
        return cache[key]

    I = codes.InFile
    now = {I.LEADER_DECISION.value: lambda: lifecycle.read_leader_decision(env.paths),
           I.REVIEW_DIFF.value: lambda: gitops.review_diff_text(env.ctx, head),
           I.REPRO_EVIDENCE.value: lambda: _repro_evidence(env),
           I.PR_REVIEW.value: lambda: _pr_review_text(env),
           I.CODE_SEARCH.value: lambda: history.code_search_md(env.ctx, head_sha=head, issue=env.issue_data,
                                                               issue_number=env.issue)}
    if env.issue_md is not None:
        now[I.ISSUE.value] = lambda: env.issue_md
    names = step.engine_inputs() + [n for n in defaults.role_engine_inputs(step.name) if n not in step.engine_inputs()]
    texts, unknown = {}, []
    for n in names:
        if n == I.BLOCKING_DISCOVERIES.value:
            texts[n] = _blocking_discoveries(env, step.id)          # names the step itself: not shared
        elif n == I.REVIEW_DIFF.value:                              # the branch's diff is shared, the slim one is not
            texts[n] = _review_diff(env, step, cached((n, head), now[n]))
        elif n == I.METHODS.value:
            texts[n] = _methods_text(env, step, head) or NO_METHODS_TEXT
        elif n in now:
            texts[n] = cached((n, head), now[n])
        else:
            unknown.append(n)
    if I.METHODS.value not in names:                            # 1.2.0 R8b: added by _write_in_files when there is one
        mt = _methods_text(env, step, head)
        if mt is not None:
            texts[I.METHODS.value] = mt
    return texts, unknown


def _shadow_now(env, where, step, head, engine, cache):
    """1.2.0 S4: what the engine decided for a finished role step now (`engine`: reuse / keep — its finished attempt
    stands; reset — it runs again) against its finished attempt's facts.inputs and the fingerprints its inputs have
    now (_in_texts_now, documents at `head` — dirty ones not fingerprinted). A reset whose artifacts are all the same,
    or a kept attempt whose artifacts changed, is a `stale-shadow` line. Never raises; nothing here changes what the
    engine does."""
    try:
        if step.kind != ROLE:
            return
        since, prev = _finished_inputs(env, step.id)
        if since is None:
            return
        texts, unknown = _in_texts_now(env, step, head, cache)
        now, ids = _inputs_of(env, step, head, gitops.tree_state(env.ctx)["dirty_files"], texts, in_unknown=unknown)
        verdict, changed = artifacts.compare(prev, now["artifacts"], ids)
        if (verdict == artifacts.CHANGED and engine in ("reuse", "keep")) or (verdict == artifacts.SAME
                                                                               and engine == "reset"):
            _stale_shadow(env, where, step.id, since, engine, verdict, changed)
    except Exception:  # noqa: BLE001
        pass


def _inputs_of(env, step, head, dirty, in_texts, in_unknown=()):
    """1.2.0 S4: artifacts.inputs_of for the procedure Step `step` at `head` → (record, ids not fingerprinted). The
    working tree is read beyond the declared inputs (`tree`) by a run / op / check step and a work session."""
    return artifacts.inputs_of(
        step.inputs, in_texts, lambda p: (gitops.blob(env.ctx, head, p) or (None, None))[1], issue=env.issue,
        dirty=dirty, in_unknown=in_unknown, tree=step.kind != ROLE or not step.is_judge)


def _attempt_inputs(env, step_id, attempt, facts):
    """1.2.0 S4: facts.inputs of a finished step attempt — its in/ files as written and its documents at its start
    HEAD. None when it cannot be taken: the record is left without it and nothing else changes (never raises)."""
    try:
        step = env.proc.step(step_id)
        in_dir = env.paths.in_dir(step_id, attempt)
        names = sorted(n for n in os.listdir(in_dir) if os.path.isfile(os.path.join(in_dir, n))) \
            if os.path.isdir(in_dir) else []
        texts = {n: _in_text_of(env, step_id, attempt, n) for n in names}
        record, _ = _inputs_of(env, step, facts["start_head"], (facts.get("start_tree") or {}).get("dirty_files") or (),
                               {n: t for n, t in texts.items() if t is not None},
                               in_unknown=[n for n, t in texts.items() if t is None])
        return record
    except Exception:  # noqa: BLE001 — a record of what was read never stops the engine
        return None


def _in_text_of(env, step_id, attempt, name):
    """The text an attempt's in/<name> held (None: missing / unreadable)."""
    try:
        raw = fsafe.read_bytes(os.path.join(env.paths.in_dir(step_id, attempt), name), root=store._root(env.paths),
                               max_bytes=store.MAX_RECORD_BYTES)
    except (FileNotFoundError, ValueError, OSError):
        return None
    return raw.decode("utf-8", "surrogateescape")


def _review_reuse(env, step, head):
    """1.1.0 cost lever 1: reviewreuse.decide over this review's latest attempt and the tree now. Any fact the
    engine cannot read comes back as a reason to run the review (never as a reuse)."""
    s = _sstate(env, step.id)
    n = s.get("latest_attempt")
    brief = store.read_brief_or_none(env.paths, step.id, n)
    try:
        status = (store.read_facts(env.paths, step.id, n).get("outcome") or {}).get("status")
    except (FileNotFoundError, store.CorruptFile, store.FormatMismatch, ValueError):
        status = None
    checks = rules.step_checks(step, s)[0]
    names = reviewreuse.compared_in_files(step, checks) or []
    in_now, in_prev = {}, {}
    for name in names:
        in_prev[name] = _in_text_of(env, step.id, n, name)
        if name == codes.InFile.LEADER_DECISION.value:
            in_now[name] = lifecycle.read_leader_decision(env.paths)
        elif name == codes.InFile.REPRO_EVIDENCE.value:
            in_now[name] = _repro_evidence(env)
    changed = None
    prose = {}
    from_head = (brief or {}).get("start_head")
    if from_head:
        try:
            changed = sorted(set(gitops.changed_between(env.ctx, from_head, head))
                             | set(gitops.tree_state(env.ctx)["dirty_files"]))
        except (gitops.GitError, ValueError):
            changed = None
        prose = _prose_changes(env, from_head, changed or ())
    test_code = env.config.path_rules(codes.PathRuleKind.TEST_CODE.value)

    def is_test_code(p):
        return bool(test_code) and bool(env.config.matches(codes.PathRuleKind.TEST_CODE.value, p))

    v = reviewreuse.decide(
        step, checks, prev_brief=brief, prev_result=_read_result(env, step.id, n), prev_status=status,
        returned=bool(env.returned.get(step.id) or s.get("return_sources")), base_sha=env.ctx.base_sha,
        in_now=in_now, in_prev=in_prev, changed=changed,
        specs_dir=defaults.SPECS_DIR.replace("{issue}", str(env.issue)) + "/", judge_owned=_judge_owned(env),
        is_test_code=is_test_code,
        prose=prose)
    v.data.setdefault("from_head", from_head)
    if v.reuse:                                       # 1.2.0 S4: a kept pass whose input fingerprints changed is logged
        _shadow_now(env, "review-reuse", step, head, "reuse", {})
    return v


def _prose_changes(env, from_head, changed):
    """1.1.12 narrow rerun: {path: lines changed} of the changed paths that are prose documents — the path says so
    (reviewreuse.prose_path), no path rule of the repository of any kind matches it, and git counted its lines
    since `from_head` (a binary or untracked file is not one). Any fact the engine cannot read → {} (the review
    runs)."""
    cand = [p for p in changed if reviewreuse.prose_path(p)
            and not any(env.config.matches(k, p) for k in codes.PathRuleKind.values())]
    if not cand:
        return {}
    try:
        counts = gitops.numstat_since(env.ctx, from_head)
    except (gitops.GitError, ValueError):
        return {}
    return {p: counts[p] for p in cand if isinstance(counts.get(p), int)}


def _delta_review(env, step, head, rerun):
    """1.2.0 L9 (features.delta-review, plan-4-5 §3.2 / token-split S2): a review that runs again after a pass only
    for a change in its scope (reviewreuse.delta) runs as a delta session → ({"brief": {from_attempt, from_head,
    reason}, "texts": {name: text of reviewreuse.DELTA_FILES}}, None), or (None, why) for a whole review although the
    reason allowed one (the interdiff not small — reviewreuse.delta_small, a fact not readable), or (None, None): the
    switch off, stage 1-2, no delta reason. The interdiff is made as review.diff is (_review_diff: slim with D6s);
    review.diff stays the whole branch's; the done gate reads the whole diff (guard 1)."""
    if (rerun is None or env.stage < 3 or not featuresmod.enabled(env.config, reviewreuse.DELTA_SWITCH)
            or not reviewreuse.delta(rerun)):
        return None, None
    n = _sstate(env, step.id)["latest_attempt"]
    frm = rerun.data["from_head"]
    try:
        inter = _review_diff(env, step, gitops.interdiff_text(env.ctx, frm, head))
        if not reviewreuse.delta_small(inter, _review_diff(env, step, gitops.review_diff_text(env.ctx, head))):
            return None, "interdiff-not-small"
        rows = gitops.name_status(env.ctx, frm, head)
    except (gitops.GitError, ValueError) as e:
        return None, f"git: {e}"[:300]
    d = {"from_attempt": n, "from_head": frm, "reason": rerun.reason}
    passed = store.read_brief_or_none(env.paths, step.id, n) or {}
    since = passed.get("created_at") or ""
    work = []
    for p in env.proc.steps:
        if p.kind != ROLE or p.id == step.id:
            continue
        for k in store.attempt_numbers(env.paths, p.id):
            b = store.read_brief_or_none(env.paths, p.id, k) or {}
            if not since or (b.get("created_at") or "") < since:
                continue
            try:
                fx = store.read_facts(env.paths, p.id, k)
            except (FileNotFoundError, store.CorruptFile, store.FormatMismatch):
                continue
            got = sorted({r["path"] for r in (fx.get("attempt_files") if isinstance(fx, dict) else None) or ()
                          if isinstance(r, dict) and isinstance(r.get("path"), str)})
            if got:
                work.append({"step": p.id, "attempt": k, "paths": got})
    L = codes.InFile.LEADER_DECISION.value
    answers = reviewreuse.answers_since(_in_text_of(env, step.id, n, L), lifecycle.read_leader_decision(env.paths))
    texts = dict(zip(reviewreuse.DELTA_FILES, (
        inter, reviewreuse.previous_result_text(n, frm, _read_result(env, step.id, n)),
        reviewreuse.changed_since_md(d, head, rows, work, answers))))
    return {"brief": d, "texts": texts}, None


def _write_delta_files(env, step, attempt, delta):
    """1.2.0 L9: a delta review's in/ files (reviewreuse.DELTA_FILES), after the step's engine inputs."""
    for name in reviewreuse.DELTA_FILES:
        store.write_in_file(env.paths, step.id, attempt, name, delta["texts"][name])
    return list(reviewreuse.DELTA_FILES)


def _keep_review(env, step, head, verdict):
    """The review keeps its latest attempt's pass at `head` (statemachine.mark_reused) — no session, no cost; the
    log says why. Then what a done step leads to (step_once's tail for next / finish)."""
    n = _sstate(env, step.id)["latest_attempt"]
    events = statemachine.mark_reused(env.state, env.proc, step.id, head)
    env.log(codes.LogEvent.REVIEW_REUSED.value, step=step.id, attempt=n,
            note="nothing in this review's scope changed since its last pass",
            data=dict(verdict.data, reason=verdict.reason, head=head))
    env.log_events(events)
    env.save()
    env.say(f"step {step.id}: the pass of attempt {n} is kept (nothing in its scope changed)")
    nxt = statemachine.next_runnable(env.state, env.proc)
    decision = statemachine.Decision("finish" if nxt is None else "next", step=nxt)
    _detect_paths(env, step.id)
    _apply_rules(env, decision.step, after=step.id)
    return decision


def _drop_sandbox_marks(env, step, attempt):
    """1.5.1 D5 (K6 jli #314): before a role session or a run, the `.claude/.cc-writes` folders the sandbox left in the
    Issue worktree (runner.drop_sandbox_marks — none at the root) go, so a build's `rm -rf dist` is not refused inside
    the sandbox. Said and logged when there was any; → the dict for facts.json `sandbox_marks`, or None."""
    got = runnermod.drop_sandbox_marks(env.ctx.work_tree)
    if not got["removed"] and not got["kept"]:
        return None
    what = ", ".join(got["removed"][:20]) or "nothing"
    left = f"; left (not empty): {', '.join(got['kept'][:20])}" if got["kept"] else ""
    note = f"removed the sandbox's write marks before {step.id} (attempt {attempt}): {what}{left}"
    env.say(note[:500])
    env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt, note=note[:1000],
            data={"kind": "sandbox-marks", **got})
    return got


def step_once(env, step_id):
    """Run one attempt of one step and apply its outcome (the loop body). Returns the Decision."""
    step = env.proc.step(step_id)
    _discard_judge_drafts(env, step_id)
    _refresh_base(env)
    head = gitops.head(env.ctx)
    if step.kind == CHECK and env.stage >= 2:
        # Stage 2: plan-gate / done-gate are leader judgments — the step stops at needs_leader
        # and the loop's leader turn calls the leader (its sessions are this step's attempts).
        decision = statemachine.open_check(env.state, env.proc, step_id, head, env.stage, now=env.units.now())
        env.log_events(decision.events)
        if env.stage >= 3 and step.name == codes.CheckKind.PLAN_GATE.value and procmod.is_start_only(env.proc):
            bad = _template_candidates(env)[1]
            if bad:
                env.state["stop"]["note"] = ("templates unusable: " + "; ".join(
                    f"{u['name']} ({', '.join(u['reasons'])})" for u in bad))[:900]
        env.save()
        env.say(f"step {step_id}: leader judgment ({step.name})")
        return decision
    rerun = None
    if env.stage >= 3 and step.kind == ROLE and step.is_review and _sstate(env, step_id).get("latest_attempt"):
        rerun = _review_reuse(env, step, head)           # 1.1.0 cost lever 1
        if rerun.reuse:
            return _keep_review(env, step, head, rerun)
    delta, whole = _delta_review(env, step, head, rerun)     # 1.2.0 L9 — off: (None, None)
    prior_head = env.state.get("last_head")
    attempt = store.new_attempt(env.paths, env.state, step_id)
    if env.stage >= 3 and step.kind == ROLE and step.role_class == codes.RoleClass.WORK.value:
        env.state["developer_started"] = True            # K8-3: saved before the session starts, never unset
    started = statemachine.mark_running(env.state, step_id, attempt, head)
    if rerun is not None:
        for event, fields in started:
            if event == codes.LogEvent.ATTEMPT_START.value:
                fields["data"].update(rerun_reason=rerun.reason, **({"rerun_detail": rerun.data} if rerun.data else {}))
                if delta or whole:                       # 1.2.0 L9: the delta review's start, or why it is whole
                    fields["data"].update({"delta_from": delta["brief"]["from_head"]} if delta else {"delta_skip": whole})
    env.log_events(started)
    env.save()
    env.say(f"step {step_id} attempt {attempt}")
    facts = None
    F = codes.FailureCode
    env.plan_note = None
    marks = _drop_sandbox_marks(env, step, attempt) if step.kind in (ROLE, RUN) else None
    try:
        if step.kind == ROLE:
            outcome, facts = _run_role(env, step, attempt, head, prior_head, delta)
        elif step.kind == RUN:
            outcome, facts = _run_run(env, step, attempt, head)
        elif step.kind == CHECK:
            outcome, facts = _run_check(env, step, attempt, head)
        elif step.kind == OP and step.name == codes.OpKind.CREATE_PR.value:
            outcome, facts = _run_pr(env, step, attempt, head)
        elif step.kind == OP and step.name == codes.OpKind.CREATE_FOLLOWUPS.value and env.stage >= 3:
            outcome, facts = _run_followups(env, step, attempt, head)
        else:
            raise statemachine.StateError(f"step kind {step.kind}:{step.name} is not supported in stage {env.stage}")
    except factsmod.FactMissing as e:
        env.log(codes.LogEvent.WARNING.value, step=step_id, attempt=attempt, note=f"judgment fact missing: {e}")
        outcome = statemachine.Outcome("failed", code=F.INFRA.value, detail=codes.InfraReason.FACT_COLLECTION.value)
    except (fsafe.UnsafePath, gitops.UnsafePath) as e:
        env.log(codes.LogEvent.WARNING.value, step=step_id, attempt=attempt, note=f"unsafe path: {e}"[:1000])
        outcome = statemachine.Outcome("stop", stop=SR.UNSAFE_PATH.value)
    except (github.GhError, outbound.ScanError) as e:
        env.log(codes.LogEvent.WARNING.value, step=step_id, attempt=attempt, note=f"outside call failed: {e}"[:1000],
                data=github.failure_data(e))
        outcome = statemachine.Outcome("failed", code=F.INFRA.value, detail=codes.InfraReason.OP_FAILED.value)
    except outbound.SecretDetected as e:
        env.log(codes.LogEvent.WARNING.value, step=step_id, attempt=attempt, note=str(e)[:1000])
        outcome = statemachine.Outcome("stop", stop=SR.SECRET_DETECTED.value)
    except gitops.GitError as e:
        if step.kind != OP:
            raise
        env.log(codes.LogEvent.WARNING.value, step=step_id, attempt=attempt, note=f"git: {e}"[:1000])
        outcome = statemachine.Outcome("failed", code=F.INFRA.value, detail=codes.InfraReason.OP_FAILED.value)
    if marks and facts is not None:
        facts["sandbox_marks"] = marks                                              # 1.5.1 D5: record only
    outcome, report = _foreign_unshown(env, step, attempt, outcome, facts)           # 1.2.0 C1 — off: (outcome, None)
    outcome = _local_path_return(env, step, attempt, outcome, facts)                 # 1.5.2 A — none: outcome
    got, sent_back = _disclosure_return(env, step, attempt, outcome, facts, report)  # 1.2.0 A2 (R) — off: (None, None)
    report = got if got is not None else report
    if sent_back is not None:
        outcome, decision = sent_back
    else:
        decision = statemachine.apply(env.state, env.proc, step_id, outcome, stage=env.stage, now=env.units.now())
        if decision.action == "back-to" and env.stage >= 3:
            env.units.ladder.count_return(_sstate(env, decision.target), codes.ReturnCause.ON_FAIL.value,
                                          [(step_id, attempt)])
    if decision.action == "stop" and env.plan_note:
        env.state["stop"]["note"] = env.plan_note
    status = _sstate(env, step_id)["status"]
    _record_facts(env, step_id, attempt, facts, outcome, status)
    _record_disclosure(env, step, attempt, facts, report)           # 1.2.0 D1: record only (A2: R's report, or None)
    env.log(codes.LogEvent.ATTEMPT_END.value, step=step_id, attempt=attempt,
            code=outcome.code or outcome.stop, detail=outcome.detail,
            data=dict({"status": outcome.status,
                       "cost_usd": ((facts or {}).get("session") or {}).get("cost_usd")},
                      # VW4 O1: a safety-net-proof run that was not green, then green on the same tree
                      **({"flaky": True} if ((facts or {}).get("run") or {}).get("head_flaky") is True else {})))
    env.log_events(decision.events)
    if outcome.status == "failed":
        target = decision.target if decision.action == "back-to" else step_id
        env.returned[target] = {"from_step": step_id, "from_attempt": attempt, "code": outcome.code,
                                "detail": outcome.detail, "errors": list(outcome.errors)}
        if env.stage >= 3:
            env.returned[target]["sources"] = list(_sstate(env, target).get("return_sources") or ())
    elif outcome.status == "done":
        env.returned.pop(step_id, None)
        _sstate(env, step_id).pop("return_sources", None)        # this return is worked off
    if outcome.status == "done" and step.kind == ROLE and env.stage >= 3:
        _role_step_done(env, step, attempt)
    env.save()
    if decision.action == "wait" and decision.wait_s:
        env.say(f"quota wait {decision.wait_s:.0f}s")
        env.units.sleep(decision.wait_s)
    if decision.action in ("next", "finish") and step.kind != OP:
        _detect_paths(env, step_id)
        _apply_rules(env, decision.step, after=step_id)
    return decision


# --- stage 2: the leader turn (scope §2.0, V6) ------------------------------------------------------

def leader_render_paths(env, kind, step_id, attempt):
    """LeaderRequest.render_paths: the render paths of ONE leader session folder (D13).

    kind check → runs/<check step>/<attempt>/ (as a role attempt); kind leader →
    <records>/leader/<k>/ (in/ there, the temp folder tmp/…/leader-<k>/)."""
    if kind == CHECK:
        return render_paths(env, step_id, attempt, "role")
    p = render_paths(env, leadermod.LEADER_DIR, attempt, "role")
    p["in_dir"] = env.paths.leader_in_dir(attempt)
    return p


def _read_result(env, step_id, attempt):
    if not attempt:
        return None
    try:
        raw = fsafe.read_bytes(env.paths.attempt_file(step_id, attempt, "result.json"), root=store._root(env.paths),
                               max_bytes=store.MAX_RECORD_BYTES)
        obj = json.loads(raw.decode("utf-8"))
    except (FileNotFoundError, ValueError, UnicodeDecodeError):
        return None
    return obj if isinstance(obj, dict) else None


def _stop_failure_summary(env, stop):
    """in/failure-summary.md of a needs_leader call (§2.3): the stopped step's last outcome."""
    step_id, n = stop.get("step"), stop.get("attempt")
    lines = ["Why the step stopped", "====================", "", f"- situation: {stop['reason']}",
             f"- step: {step_id or '—'} (attempt {n or '—'})"]
    detail = None
    if step_id and n:
        try:
            out = store.read_facts(env.paths, step_id, n).get("outcome") or {}
        except (FileNotFoundError, store.CorruptFile, store.FormatMismatch, ValueError):
            out = {}
        detail = out.get("detail")
        if out.get("code") or out.get("stop"):
            lines.append(f"- outcome: {out.get('code') or out.get('stop')}"
                         + (f" / {out['detail']}" if out.get("detail") else ""))
    r = env.returned.get(step_id) if step_id else None
    for e in (r or {}).get("errors") or ():
        lines.append(f"- {e}")
    tail = _run_log_tail(env, step_id, n) if step_id and n and step_id in env.proc.step_ids \
        and env.proc.step(step_id).kind == RUN else None
    if tail:
        # the same run.log tail as the developer's failure summary (P5 real run)
        lines += ["", f"Last lines of the `{step_id}` run output (run.log, verbatim):", "",
                  "````text", tail, "````"]
    lines += _role_findings_lines(env, step_id, n)      # the same block as the developer's (Q7 real run)
    if detail == codes.CheckFailedReason.EVIDENCE_NOT_COLLECTED.value and step_id in env.proc.step_ids:
        lines += ["", EVIDENCE_NOT_COLLECTED_LEADER.format(author=_evidence_author_of(env, step_id))
                  + _not_checked_e2e_note(env)]
    if detail == codes.CheckFailedReason.EVIDENCE_ENV_FAILED.value and step_id in env.proc.step_ids:
        lines += ["", EVIDENCE_ENV_FAILED_LEADER.format(author=_evidence_author_of(env, step_id))]
    if _not_reproduced_to_leader(env, stop["reason"], step_id):
        md = _not_reproduced_facts(env, step_id)[0]   # 1.2.0 D1: rule 2's facts, for the leader
        lines += ["", NOT_REPRODUCED_LEADER, "", md.rstrip() if md else "(the facts could not be collected)"]
    return "\n".join(lines) + "\n"


EVIDENCE_NOT_COLLECTED_LEADER = (
    "Evidence not collected — " + runnermod.NOT_COLLECTED_FACT + ". The run had no test to judge: it says nothing "
    "about the bug or the net, and it is not \"not reproduced\". The engine did not send it back to `{author}`: the "
    "same instruction writes the same file and collects nothing again. The ways on: `rerun` `{author}` with a `note` "
    "that says where the repository `test` command collects a test of this kind and with which runner (when the "
    "behaviour can be shown there — the run output above names the command and, for most runners, what it includes "
    "and excludes); or `escalate` (`needs-human-decision`) so a human sets the evidence command "
    "(`commands.test.files_cmd` of the repository settings — e.g. an e2e runner) or decides the evidence otherwise. "
    "A `rerun` with no new direction ends the same way.")
"""1.2.0 DC6 (jli #230): the paragraph of a needs_leader failure summary whose stopped run is evidence-not-collected."""

EVIDENCE_ENV_FAILED_LEADER = (
    "Evidence environment failed — " + runnermod.ENV_FAILED_FACT + " (the run output above has the first such line: a "
    "server that could not bind its port, a browser or a device that did not start). It says nothing about the bug or "
    "the net: neither red nor green, and not \"not reproduced\". The engine did not send it back to `{author}`: on "
    "this machine and in this sandbox the same run ends the same way, so a `rerun` with the same instruction gives the "
    "same result. The ways on: `escalate` (`env-problem`) so a human approves the sandbox exception the run needs "
    "(`sandbox_exceptions.allow_local_binding` of the repository settings, for a server's port; 1.4.2 `browser`, for "
    "Playwright's Chromium in the `e2e` command) or installs the browser outside the engine, or moves the command to `not_checked_locally` and decides the evidence otherwise; or "
    "`rerun` `{author}` with a `note` that names a runner and a place that start here (a `test`-runner reproduction, "
    "when the behaviour can be shown there).")
"""1.3.0 F11 (E1): the paragraph of a needs_leader failure summary whose stopped run is evidence-env-failed."""


def _not_checked_e2e_note(env):
    """1.3.0 E1 (features.evidence-facts): " This repository lists `<name>` as not checked locally: <note>" — the first
    not_checked_locally entry whose name holds `e2e` — or ""."""
    if not _evidence_facts_on(env):
        return ""
    e = next((x for x in env.config.not_checked_locally() if "e2e" in str(x.get("name") or "")), None)
    return f" This repository lists `{e['name']}` as not checked locally: {e.get('note') or ''}" if e else ""


def _evidence_author_of(env, step_id):
    """The step that wrote the evidence of a stopped run: runner.evidence_author (the last work step with outputs before
    it — the bug template's `test` step gets `reproduce`, its `fix` declares none), else its on_fail target."""
    try:
        return env.units.runner.evidence_author(env.proc, step_id)
    except runnermod.RunnerError:
        return (env.proc.step(step_id).on_fail or {}).get("back_to") or step_id


def _usable_templates(env):
    """(templates, origin_template) of a plan-gate call (§2.1; stage 2: the feature template).

    Start-only procedure (D1): the repository's feature template at the base SHA, origin None.
    A procedure that already carries its template (a stage-1 state, or plan-gate again after
    replan — L22): that one template (its steps as written in the procedure) and its name.
    Stage 3 (1.0.4, L22 relaxed — user decision): the plan gate after a rerun analyze / replan offers the
    templates of the analysis type like the first time (origin None); a plan naming another template replaces
    the template part (_plan_procedure_s3), the current one is _plan_gate_facts `current_template`."""
    if procmod.is_start_only(env.proc) or env.stage >= 3:
        if env.stage >= 3:
            usable, _ = _template_candidates(env)
            return [{"name": n, "version": usable[n]["version"], "steps": [s["id"] for s in usable[n]["steps"]]}
                    for n in _type_templates(env) if n in usable], None
        t = _load_template(env.ctx, env.ctx.base_sha, env.stage)
        return [{"name": t["template"], "version": t["version"], "steps": [s["id"] for s in t["steps"]]}], None
    n = len(instructions.load_start_procedure(env.stage)["steps"])
    o = env.proc.origin
    return [{"name": o["template"], "version": o["version"], "steps": env.proc.step_ids[n:]}], o["template"]


def _type_templates(env):
    """E2: the TYPE_TEMPLATES row of the committed analysis. FactMissing when it cannot be read.
    1.5.7 D2 P7 (features.bug-route enabled — the base commit's settings): a bug whose fix changes no production code
    (leadermod.bug_route) has its routed row first (leadermod.template_row), then its own — the leader's _row_templates
    offers the routed one when it can run."""
    try:
        an = _analysis(env, gitops.head(env.ctx))
    except acparse.AcError as e:
        raise factsmod.FactMissing("analysis", str(e)[:500]) from e
    own = codes.templates_for(an.get("type"), an.get("safety_net") or codes.SafetyNet.NONE.value)
    if not featuresmod.enabled(env.config, leadermod.BUG_ROUTE) or not leadermod.bug_route(an):
        return own
    return tuple(dict.fromkeys(leadermod.template_row(an, route_bug=True) + own))


def _plan_gate_facts(env):
    """Stage 3: the plan-gate LeaderRequest fields beyond the templates (E12, E15-1). 1.0.4 (L22 relaxed): the
    same at every plan gate — the type's usable templates, the unusable ones with their reasons, the usable
    catalog — plus `current_template`, the template this Issue already runs (None before the first plan)."""
    start_only = procmod.is_start_only(env.proc)
    templates, origin = _usable_templates(env)
    usable, unusable = _template_candidates(env)
    role_steps = [s["id"] for t in templates for s in usable[t["name"]]["steps"] if ROLE in s]
    can = set(env.units.catalog.usable_ids(env.catalog, _roles(env)))
    return {
        "templates": templates, "origin_template": origin, "templates_unusable": unusable,
        "current_template": None if start_only else env.proc.origin["template"],
        "plan_role_steps": list(dict.fromkeys(role_steps)),
        "catalog": [{"id": i, "role": env.catalog[i].role, "class": env.catalog[i].cls,
                     "summary": env.catalog[i].summary, "usable": i in can}
                    for i in env.units.catalog.requestable_ids(env.catalog)],
        "requested_steps": [{k: q[k] for k in ("from_step", "step", "trigger", "note")}
                            for q in env.state.get("requests") or ()
                            if q["outcome"] == codes.RequestOutcome.DEFERRED_TO_PLAN.value],
        "bug_issue": _bug_issue(env),                     # readiness E4 rule 1
    }


def _plan_procedure(env):
    """D1: the revision the plan answer writes (start + template), or None when the procedure
    already carries its template (L22 — no new revision). ProcedureError → engine-error (the
    same template passed at start)."""
    if env.stage < 2 or not procmod.is_start_only(env.proc):
        return None
    template = _load_template(env.ctx, env.ctx.base_sha, env.stage)
    return procmod.attach_template(env.proc, template, env.config.command_names(), stage=env.stage)


def _plan_procedure_s3(env, plan):
    """Stage 3 (E12): (the revision a plan {"template", "adjust", "models", "new_template_candidate"}
    writes or None, the catalog ids it adds). A template or an adjustment that cannot be
    built is AnswerRefused (nothing applied).
    1.0.4 (L22 relaxed — user decision): on an Issue that already runs a template, the same template without
    an adjustment writes nothing (None, as before); another template (or an adjustment) writes the next
    revision = the start steps + the new template — the old template's steps go, their commits stay on the
    branch, and the new template runs from its first step (_after_plan, statemachine.replace_template_steps)."""
    base_proc = env.proc
    if not procmod.is_start_only(env.proc):
        if plan.get("template") in (None, env.proc.origin["template"]) and not plan.get("adjust"):
            return None, []
        base_proc = procmod.start_part(env.proc, len(_start_step_ids(env.stage)))
    usable, unusable = _template_candidates(env)
    name = plan["template"]
    if name not in usable:
        why = next((u["reasons"] for u in unusable if u["name"] == name), ["no such template"])
        raise lifecycle.AnswerRefused(f"template {name!r} cannot be used: {'; '.join(why)}")
    adjust = list(plan.get("adjust") or ())
    ids = [a["step"] for a in adjust]
    can = env.units.catalog.usable_ids(env.catalog, _roles(env))
    if len(set(ids)) != len(ids) or any(i not in can for i in ids) or \
            statemachine.round_used(env.state, "catalog_adds") + len(ids) > limitsmod.value("catalog-adds"):
        raise lifecycle.AnswerRefused(f"plan adjust {ids} cannot be used (a step twice, a role this repository "
                                      "cannot run, or over the cap)")
    candidate = bool(plan.get("new_template_candidate")) or len(adjust) >= 2
    try:
        new, added = env.units.procedure.attach_plan(
            base_proc, usable[name], env.commands, path_globs=_path_globs(env.config), catalog=env.catalog,
            adjust=adjust, candidate=candidate)
        return _contract_steps(env, new), added
    except (procmod.ProcedureError, catalogmod.CatalogError) as e:
        raise lifecycle.AnswerRefused(f"the planned procedure does not pass its checks: {e}") from None


def _contract_steps(env, proc):
    """1.2.0 D3: the plan's revision `proc` with the hand-written step contracts whose `when` holds here
    (contracts.planned_steps — this stage, the repository's features switches of the base commit; disclosure-check:
    features.disclosure, stage 3+, right before the first review step). None holds → `proc` itself, written byte for
    byte as before. ProcedureError when the result fails the grammar (env.run_names)."""
    raw = contracts.planned_steps(proc, env.stage, lambda feature: featuresmod.enabled(env.config, feature))
    if raw is None:
        return proc
    new = procmod.Procedure(dict(proc.to_json(), steps=raw))
    errs = env.units.procedure.check(new, env.run_names, stage=env.stage)
    if errs:
        raise procmod.ProcedureError(errs)
    return new


def _human_plan(env, template, adds=()):
    """§2.12: a human's plan = a template (the named one, else the one template the type table gives) plus,
    1.1.2, the catalog steps of `--add` (`adds`) as the leader's `adjust` (_human_adjust). Incident: the leader
    escalated "plan, and add `ux-review`" (analyze's request, deferred-to-plan); the human's
    `--answer plan --template bug` had no way to add it and ux-review silently did not run."""
    plan = {"template": template, "adjust": [], "models": [], "new_template_candidate": False}
    if template is None and (procmod.is_start_only(env.proc) or env.stage >= 3):
        try:
            row = _type_templates(env)
        except factsmod.FactMissing as e:
            raise lifecycle.AnswerRefused(f"name the template (--template): {e}") from None
        if not procmod.is_start_only(env.proc) and env.proc.origin["template"] in row:
            if not adds:
                return plan               # the Issue's own template still fits its type: keep it (no revision)
            plan["template"] = env.proc.origin["template"]      # the same template with the added steps
        elif len(row) != 1:
            raise lifecycle.AnswerRefused("the analysis type has no template of its own - name one (--template "
                                          + "|".join(codes.STAGE3_TEMPLATES) + ")")
        else:
            plan["template"] = row[0]
    if adds:
        plan["adjust"] = _human_adjust(env, plan["template"], list(adds))
    return plan


def _deferred_step_requests(env):
    """The `add` requests a start step's role made that wait for the plan (deferred-to-plan), state order."""
    return [q for q in env.state.get("requests") or ()
            if q["outcome"] == codes.RequestOutcome.DEFERRED_TO_PLAN.value and q["op"] == codes.RequestOp.ADD.value]


def _human_adjust(env, template, ids):
    """1.1.2: a human's `--add` ids → the plan's `adjust` entries, with the checks the leader's adjust gets
    (leader._plan_rules, _plan_procedure_s3): a requestable catalog id, a role this repository can run, each once,
    not already a step of `template`, within the `catalog-adds` cap. AnswerRefused (nothing applied) otherwise. The
    trigger / note come from the matching deferred-to-plan request, else `other` and a human note."""
    known = set(env.units.catalog.requestable_ids(env.catalog))
    can = set(env.units.catalog.usable_ids(env.catalog, _roles(env)))
    usable, _unusable = _template_candidates(env)
    have = {s["id"] for s in (usable.get(template) or {}).get("steps") or ()}
    bad = [f"{i!r} is not a catalog step a plan may add" for i in ids if i not in known]
    bad += [f"{i!r} needs a role this repository cannot run" for i in ids if i in known and i not in can]
    bad += [f"{i!r} is named twice" for i in sorted({i for i in ids if ids.count(i) > 1})]
    bad += [f"template {template!r} already has {i!r}" for i in ids if i in have]
    used = statemachine.round_used(env.state, "catalog_adds")
    if used + len(ids) > limitsmod.value("catalog-adds"):
        bad.append(f"{len(ids)} step(s) to add; {used} of at most {limitsmod.value('catalog-adds')} catalog steps are "
                   "already used")
    if bad:
        raise lifecycle.AnswerRefused("--add: " + "; ".join(bad))
    asked = {q["step"]: q for q in reversed(_deferred_step_requests(env))}      # the first request of a step wins
    out = []
    for i in ids:
        q = asked.get(i)
        out.append({"op": codes.RequestOp.ADD.value, "step": i,
                    "trigger": q["trigger"] if q else codes.Trigger.OTHER.value,
                    "note": (f"added by a human (--add), requested by {q['from_step']}: {q['note']}" if q
                             else "added by a human (--add)")[:500]})
    return out


def _say_requests_left_out(env, proc):
    """1.1.2: a human's plan without `--add` adds no step; say which deferred-to-plan requests stay out (the ux-review
    incident was silent)."""
    have = set(proc.step_ids)
    left = list(dict.fromkeys(q["step"] for q in _deferred_step_requests(env) if q["step"] not in have))
    if left:
        env.say(f"notice: requested step(s) not added: {', '.join(left)} - `--answer plan --add <step>` adds them")


def _check_models(env, proc, models):
    """E12 / E28: every `models` item names a role step once, inside the repository's allow-list."""
    roles = {s.id for s in proc.steps if s.kind == ROLE}
    bad = [m["step"] for m in models if m["step"] not in roles
           or m["model"] not in env.config.allowed_models() or m["effort"] not in env.config.allowed_efforts()]
    if bad or len({m["step"] for m in models}) != len(models):
        raise lifecycle.AnswerRefused(f"plan models: {bad or 'a step twice'} (not a role step of the template, or "
                                      "outside the repository's allow-list)")


def _after_plan(env, new_proc, who, reason, note, plan=None, added=()):
    """Stage 2 plan answer (§2.1 table): commit revision 2, grow state.steps, then the
    assumption disclosure. A GitHub failure of the comment stops (infra / secret), the plan stays.
    Stage 3 (E12): with the plan's catalog additions, candidate mark and `models` (layer 4)."""
    if new_proc is not None:
        replaced = None if procmod.is_start_only(env.proc) else env.proc.origin["template"]
        rel, sha = _commit_procedure(env, new_proc, f"chore: gld procedure for issue {env.issue} "
                                                    f"(revision {new_proc.revision}, plan)")
        if replaced is None:
            old = len(env.proc.steps)
            statemachine.insert_steps(env.state, len(env.state["steps"]), new_proc.step_ids[old:], new_proc.revision)
            dropped = []
        else:
            n = len(_start_step_ids(env.stage))     # 1.0.4 (L22 relaxed): the template part is replaced
            dropped = statemachine.replace_template_steps(env.state, n, new_proc.step_ids[n:], new_proc.revision)
            ids = set(new_proc.step_ids)
            env.state["catalog_adds"] = [a for a in env.state.get("catalog_adds") or () if a["step"] in ids]
            for k in [k for k in env.state.get("model_overrides") or {} if k not in ids]:
                del env.state["model_overrides"][k]
            for k in [k for k in env.returned if k not in ids]:
                del env.returned[k]
        env.state["procedure"] = _procedure_ref(new_proc, rel, sha)
        env.proc = new_proc
        data = {"revision": new_proc.revision, "origin": new_proc.origin, "commit": sha}
        if replaced is not None:
            data["replaced"] = {"template": replaced, "steps_dropped": dropped}
        if env.stage >= 3:
            _record_adds(env, added, codes.ProcedureSource.LEADER_PLAN.value, None, new_proc.revision)
            data["candidate"] = bool(new_proc.new_template_candidate)
            dev = env.units.catalog.developer_step(env.proc, _catalog_added(env))
            for f in env.state.get("included_fixes") or ():
                if f["handled_by"] == defaults.REPLAN_TARGET and dev is not None:
                    f["handled_by"] = dev                     # found before the template was known (E18)
            if _stage_select(env):                                 # 1.2.0 L6
                env.state.pop("stage_select", None)
                _stage_select_plan(env, plan or {"template": new_proc.origin["template"]}, note)
        env.log(codes.LogEvent.PROCEDURE_WRITTEN.value, who=who, reason=reason, note=note or None,
                data=_written(env, codes.ProcedureSource.LEADER_PLAN.value, **data))
        env.log(codes.LogEvent.COMMIT.value, data={"sha": sha, "paths": [rel]})
    for m in (plan or {}).get("models") or ():
        env.state.setdefault("model_overrides", {})[m["step"]] = {
            "model": m["model"], "effort": m["effort"], "layer": codes.ModelLayer.PLAN.value, "reason": reason}
    env.save()
    try:
        items = _analysis(env, gitops.head(env.ctx)).get("assumptions") or []
    except acparse.AcError:
        items = ["(the engine could not read the assumptions of the analysis)"]
    nxt = statemachine.next_runnable(env.state, env.proc)
    try:
        _assumptions_comment(env, items, defaults.REPLAN_TARGET)
    except (github.GhError, outbound.ScanError) as e:
        issue_stop(env, SR.INFRA_STOP.value, nxt, note=f"assumptions comment not posted — GitHub: {e}"[:500], detail=OP_FAILED,
                   data=github.failure_data(e))
        return
    except outbound.SecretDetected as e:
        issue_stop(env, SR.SECRET_DETECTED.value, nxt, note=str(e)[:500])
        return
    env.save()


def _replace_stop(env, reason, note, detail=None):
    """The current stop becomes the mechanical stop `reason` (needs_human), either seat. `detail` (stage ≥ 4, H8)
    of an infra stop."""
    if env.state["stop"]["status"] == codes.StepStatus.NEEDS_LEADER.value:
        _hand_to_human(env, reason=reason, note=note, detail=detail)
        return
    old = env.state["stop"]
    env.state["stop"] = statemachine.stop_record(env.state, old.get("step"), reason, env.stage, note=note, detail=detail)
    env.log(codes.LogEvent.STOP.value, step=old.get("step"), attempt=env.state["stop"]["attempt"],
            to=env.state["stop"]["status"], code=reason, note=note)
    env.save()


def _close_issue(env, close_reason, note):
    """D18 1–2: the rationale comment (leader / human note — full-width neutralised and
    secret-scanned by github.post_comment, marker closed-as-decided, id recorded), then
    `gh issue close --reason`. Returns the comment id, or None after a stop (secret → secret-
    detected; GitHub failure → infra-stop; both needs_human, the Issue stays open)."""
    body = (f"**Guild (gld) — closed as decided** (`{close_reason}`)\n\n"
            + (note.strip() or "(no rationale was given)") + "\n")
    try:
        cid = github.post_comment(env.gh, env.issue, body, marker="closed-as-decided", known=_known_comments(env))
    except outbound.SecretDetected as e:
        _replace_stop(env, SR.SECRET_DETECTED.value, f"close-as-decided rationale: {e}"[:500])
        return None
    except (github.GhError, outbound.ScanError) as e:
        _replace_stop(env, SR.INFRA_STOP.value, f"close-as-decided comment not posted — GitHub: {e}"[:500], OP_FAILED)
        return None
    _engine_comment(env, cid)
    env.log(codes.LogEvent.COMMENT.value, step=env.state["stop"].get("step"),
            data={"id": cid, "kind": "closed-as-decided"})
    env.save()
    try:
        github.close_issue(env.gh, env.issue, close_reason)
    except github.GhError as e:
        _replace_stop(env, SR.INFRA_STOP.value, f"the Issue was not closed — GitHub: {e}"[:500], OP_FAILED)
        return None
    return cid


def apply_answer(env, answer, step=None, reason=None, note="", who=lifecycle.HUMAN, recommendation=None,
                 log_data=None, close_reason=None, plan=None, template=None, skip_step=None,
                 session=None, defer=None, test_changes=None, adds=None, leader_test_changes=None):
    """One answer of either seat → lifecycle.apply_answer, then the engine work it needs
    (stage 2: the plan answer's revision 2 and assumption comment; close-as-decided closes the
    Issue on GitHub first — D18). Returns the action ("stopped" also when the close stopped).
    AnswerRefused propagates (nothing applied).

    Stage 3: `plan` = the leader's plan object; a human's plan names at most a `template`; `session`
    = the leader's {"model", "effort"} for the rerun step (E28 layer 5).
    1.0.4 (audit C): `test_changes` = a human's `--answer plan --allow-test-change` paths, checked against the
    procedure this plan makes before anything is applied (_allow_test_changes).
    1.1.2: `adds` = a human's `--add` catalog steps (plan only, stage ≥ 3: the plan's `adjust`, _human_adjust).
    1.1.3: `leader_test_changes` = the leader's checked `allow_test_changes` entries (_leader_test_changes), verified
    against the branch before anything is applied."""
    close = answer == codes.LeaderAnswer.CLOSE_AS_DECIDED.value
    cid = None
    if close:
        if close_reason not in codes.CloseReason.values():
            raise lifecycle.AnswerRefused("close-as-decided needs a close reason: "
                                          f"{' | '.join(codes.CloseReason.values())} (--close-reason)")
        lifecycle.validate_answer(env.state, answer, step=step, reason=reason, note=note or "", procedure=env.proc,
                                  stage=env.stage, soft_answered=lifecycle.soft_budget_answered(env.paths, env.state), who=who)
        cid = _close_issue(env, close_reason, note or "")
        if cid is None:
            return "stopped"
    new_proc, added = None, []
    if template is not None and (answer != codes.LeaderAnswer.PLAN.value or env.stage < 3):
        raise lifecycle.AnswerRefused("--template goes with --answer plan only (from stage 3)")
    if adds and (answer != codes.LeaderAnswer.PLAN.value or env.stage < 3 or plan is not None):
        raise lifecycle.AnswerRefused("--add goes with a human's --answer plan only (from stage 3)")
    human_plan = False
    if answer == codes.LeaderAnswer.PLAN.value and env.stage >= 3:
        # every check comes before the answer is applied (nothing half-done on a refusal)
        lifecycle.validate_answer(env.state, answer, step=step, reason=reason, note=note or "", procedure=env.proc,
                                  stage=env.stage, soft_answered=lifecycle.soft_budget_answered(env.paths, env.state), who=who)
        human_plan = plan is None
        if human_plan and who == lifecycle.HUMAN:
            log_data = _with_plan_basis(env, log_data, template, adds or ())       # 1.5.7 A P1
            log_data = _with_note_acs(env, log_data, note)                          # 1.5.7 A P2
        plan = _human_plan(env, template, adds or ()) if plan is None else plan
        new_proc, added = _plan_procedure_s3(env, plan)
        _check_models(env, new_proc or env.proc, plan.get("models") or ())
    elif answer == codes.LeaderAnswer.PLAN.value:
        new_proc = _plan_procedure(env)
    if answer == codes.LeaderAnswer.APPROVE.value and who == lifecycle.HUMAN:
        log_data = _with_done_basis(env, log_data)                                  # 1.5.8 A
    allow_events = []
    if test_changes:
        if answer != codes.LeaderAnswer.PLAN.value or who != lifecycle.HUMAN:
            raise lifecycle.AnswerRefused("a plan's --allow-test-change goes with a human's --answer plan only")
        allow_events = _allow_test_changes(
            env, {"answer": answer, "step": step, "reason": reason, "note": note, "allow_test_change": test_changes},
            procedure=new_proc or env.proc)
    leader_allowed = None
    if leader_test_changes:
        if who != lifecycle.LEADER:
            raise lifecycle.AnswerRefused("allow_test_changes is a leader answer's field")
        events, leader_allowed = _leader_test_changes(env, answer, leader_test_changes, note or "",
                                                      procedure=new_proc or env.proc)
        allow_events += events
    stop, target, was, sources = dict(env.state.get("stop") or {}), None, None, []
    if answer == codes.LeaderAnswer.RERUN.value and env.stage >= 3 and stop:
        target = step or stop.get("step") or next((x["id"] for x in env.state["steps"] if x["status"] != DONE), None)
        was = _statuses(env).get(target)
        sources = _rerun_sources(env, stop)
    if session is not None:
        _check_session(env, answer, target, reason, session)
    action = lifecycle.apply_answer(
        env.paths, env.state, answer, step=step, reason=reason, note=note or "", procedure=env.proc,
        stage=env.stage, soft_answered=lifecycle.soft_budget_answered(env.paths, env.state), who=who,
        recommendation=recommendation, log_data=log_data, skip_step=skip_step, defer=defer,
        skippable=_skippable(env) if answer == codes.LeaderAnswer.SKIP.value and env.stage >= 3 else ())
    if leader_allowed is not None:
        env.state["allowed_test_changes"] = leader_allowed      # only once the answer itself is applied
    if answer == codes.LeaderAnswer.RERUN.value and env.stage >= 3 and who != lifecycle.SPRINT:
        _count_rerun(env, stop, target, was, sources, who)       # a quota wait (H8) is no return: nothing is raised
    if session is not None:
        env.state.setdefault("model_overrides", {})[target] = {
            "model": session["model"], "effort": session["effort"], "layer": codes.ModelLayer.LEADER.value,
            "reason": reason}
    if close:
        # D18 3–4: the rest is skipped (lifecycle), no push, no PR; the summary is updated by the loop.
        env.state["closed"] = {"reason": close_reason, "comment_id": cid, "at": store.now_ts()}
        env.log(codes.LogEvent.ISSUE_CLOSED.value, who=who, reason=reason or None,
                data={"reason": close_reason, "comment_id": cid})
    env.save()
    env.log_events(allow_events)
    if answer == codes.LeaderAnswer.RERUN.value and who == lifecycle.HUMAN \
            and target == defaults.PLAN_GATE_RERUN_TARGET:
        _merge_base_for_analyze(env)
    if answer == codes.LeaderAnswer.PLAN.value and env.stage >= 2:
        if human_plan and not adds:
            _say_requests_left_out(env, new_proc or env.proc)
        _after_plan(env, new_proc, who, reason or codes.LeaderReason.OTHER.value, note, plan, added)
        _log_plan_evidence_notice(env)                       # 1.3.0 E1: a fact only
    return action


def _merge_base_for_analyze(env):
    """1.0.7 (word_app #1620): a human's `rerun` of analyze on a branch that holds nothing but the engine's own
    docs/specs/<N>/ (procedure.yaml, the analysis) is a fresh look at the Issue — it is analysed on the base branch
    as origin has it NOW: fetched, merged into the Issue branch (`--no-ff`, an engine commit of no step), and the
    effective base re-pinned to it by P1 (_refresh_base: INV2, scope and every other comparison follow). #1620 had
    started (1.0.6's dependency defect) while #1619 was open; #1619 merged, the human reran analyze, and the analysis
    on the old main could not see #1619's code (missing-input again). The branch is never rewritten: procedure.commit,
    the attempts' start heads and windows, I7's forward-only re-entry all stay valid.
    Nothing moves (as before; said, not an error) when: a path outside docs/specs/<N>/ differs from the base (work,
    a person's commit — committed, in the worktree or untracked), the latest analyze attempt left no facts.json (its
    window would reach back over the merge, facts.attempt_start), the base branch is already in HEAD, or the
    fetched tip does not descend from the current base. A failed fetch or a merge git refuses (a conflict) → a
    warning, the base stays. A leader's rerun never moves the base (the leader does not change the environment;
    unattended, a different base is a human's call). Stage 3 on. Returns the merge commit or None."""
    if env.stage < 3 or env.ctx is None or not env.base_branch:
        return None
    specs = defaults.SPECS_DIR.replace("{issue}", str(env.issue)) + "/"
    target = defaults.PLAN_GATE_RERUN_TARGET
    branch = env.base_branch
    try:
        head = gitops.head(env.ctx)
        outside = sorted({p for c in gitops.changed_files(env.ctx, head) for p in (c["path"], c["from"])
                          if p and not p.startswith(specs)})
        if outside:
            env.say(f"base not moved for the new {target}: the branch changes {len(outside)} path(s) outside "
                    f"{specs} ({', '.join(outside[:3])}{' …' if len(outside) > 3 else ''})")
            return None
        n = _sstate(env, target).get("latest_attempt")
        if n and not os.path.lexists(env.paths.attempt_file(target, n, "facts.json")):
            env.say(f"base not moved for the new {target}: its attempt {n} left no record")
            return None
        tip = env.units.gitops.fetch_branches(env.ctx, [branch])[branch]
        was = env.ctx.base_sha
        if gitops.is_forward(env.ctx, tip, head):
            return None                                   # the base branch is in the Issue branch already
        if not gitops.is_forward(env.ctx, was, tip):
            env.say(f"base not moved for the new {target}: origin's {branch} {tip[:12]} does not descend from the "
                    f"base {was[:12]}")
            return None
        merged = gitops.merge_base_tip(env.ctx, tip, f"Merge {branch} {tip[:12]} into {env.ctx.branch} before "
                                                     f"{target} runs again")
    except gitops.UnsafePath:
        raise
    except gitops.GitError as e:
        env.log(codes.LogEvent.WARNING.value, step=target, note=f"base not moved for the new {target}: {e}"[:500])
        env.say(f"base not moved for the new {target}: {e}"[:500])
        return None
    env.state["last_head"] = merged
    env.log(codes.LogEvent.COMMIT.value, data={"sha": merged, "kind": "base-merge", "parents": [head, tip]})
    env.log(codes.LogEvent.BASE_MERGED.value, step=target, data={
        "from": was, "to": tip, "branch": branch, "head": head, "merge": merged, "recorded": env.ctx.recorded_base})
    env.say(f"{branch} moved on since this Issue's base: merged origin's {branch} {tip[:12]} into {env.ctx.branch} "
            f"(base {was[:12]} → {tip[:12]}) — {target} runs on it")
    env.save()
    if not _refresh_base(env):
        env.log(codes.LogEvent.WARNING.value, step=target,
                note=f"the merge of {branch} {tip[:12]} did not re-pin the effective base"[:500])
    if _refresh_prepared(env, "base merged"):                     # 1.1.6 (F8)
        env.save()
    return merged


def _allow_test_changes(env, answer, procedure=None):
    """Stage 4 (H21, E9-2): `resume --answer rerun --allow-test-change PATH`: the allowance goes into the state
    (in memory; saved with the answer) → the log events. AnswerRefused = nothing changed on disk.
    1.0.4 (audit C, #1946): also `--answer replan` (blocked / on-fail-exceeded) and `--answer plan` (a plan-gate
    for a human; `procedure` = the procedure that plan makes — apply_answer calls it before anything is applied)."""
    if env.stage < codes.STAGE4:
        raise lifecycle.AnswerRefused("--allow-test-change exists from stage 4")
    proc = procedure or env.proc
    lifecycle.validate_answer(env.state, answer["answer"], step=answer.get("step"), reason=answer.get("reason"),
                              note=answer.get("note") or "", procedure=env.proc, stage=env.stage,
                              soft_answered=lifecycle.soft_budget_answered(env.paths, env.state))
    kw = {} if answer["answer"] == codes.LeaderAnswer.RERUN.value else {"answer": answer["answer"]}
    owned = {"owned": env.units.results.owned_files(env.paths, proc)} if env.stage >= 3 else {}
    paths = list(answer["allow_test_change"])
    if any(not env.config.matches(codes.PathRuleKind.VERIFICATION.value, p) for p in paths):
        try:        # 1.1.6 (F4): a test the commit gate protects without a verification rule, as for the leader
            kw["removals"] = env.units.testchange.test_removals(env.ctx, env.plugin_root)
        except testchangemod.Refused:
            pass
    if _test_change_reuse_on(env):
        kw["record_base"] = True                    # 1.5.8 A: the base blobs a later run after a rollback compares
    try:
        return env.units.testchange.apply(
            env.state, paths, answer.get("note") or "", step=answer.get("step"),
            procedure=proc, config=env.config, ctx=env.ctx, now=store.now_ts(), **owned, **kw,
            **_owned_switch_kw(env))
    except testchangemod.Refused as e:
        raise lifecycle.AnswerRefused(str(e)) from None


def _leader_test_changes(env, answer, grants, note, procedure):
    """1.1.3 (jli #274): the leader's `allow_test_changes` → testchange.apply(who=leader), checked on the branch —
    `moved` against the commit gate's own `--test-removals` answer for base..HEAD, `issue-requires` against the AC
    ids of the analysis committed at HEAD (acparse). Stage 4 only (the allowance is a stage-4 state field; the field
    is not offered before). Returns (log events, the new state.allowed_test_changes) — applied on a copy, so a later
    refusal of the answer leaves the state as it was; AnswerRefused = nothing changed (the caller hands the Issue to
    a human with the reason)."""
    if env.stage < codes.STAGE4:
        raise lifecycle.AnswerRefused("allow_test_changes exists from stage 4")
    grants = [dict(g) for g in grants]
    tc = env.units.testchange
    try:
        removals = tc.test_removals(env.ctx, env.plugin_root) \
            if any(g.get("basis") == codes.TestChangeBasis.MOVED.value for g in grants) else {}
        acs = []
        if any(g.get("basis") == codes.TestChangeBasis.ISSUE_REQUIRES.value for g in grants):
            try:
                acs = list(_analysis(env, gitops.head(env.ctx))["acs"])
            except acparse.AcError as e:
                raise testchangemod.Refused(f"the analysis could not be read for the acceptance criteria: {e}") from None
        owned = {"owned": env.units.results.owned_files(env.paths, procedure)}
        scratch = {"stop": env.state.get("stop"),
                   "allowed_test_changes": list(env.state.get("allowed_test_changes") or [])}
        events = tc.apply(scratch, [g["path"] for g in grants], note, step=None, procedure=procedure,
                          config=env.config, ctx=env.ctx, now=store.now_ts(), answer=answer,
                          who=codes.Actor.LEADER.value, grants=grants, removals=removals, acs=acs, **owned,
                          **_owned_switch_kw(env))
        return events, scratch["allowed_test_changes"]
    except testchangemod.Refused as e:
        raise lifecycle.AnswerRefused(f"allow_test_changes: {e}") from None


def _leader_test_change_problem(env, value):
    """1.1.6 (F9): the engine's verdict on a leader answer's `allow_test_changes` before it is applied — the same
    _leader_test_changes on a copy (nothing changes); for a `plan`, against the procedure that plan makes. None = it
    would be applied, else the refusal text (leader.call sends it back to the session once as a format error)."""
    grants = value.get("allow_test_changes") or []
    try:
        proc = env.proc
        if value.get("answer") == codes.LeaderAnswer.PLAN.value and isinstance(value.get("plan"), dict) \
                and env.stage >= 3:
            proc = _plan_procedure_s3(env, value["plan"])[0] or env.proc
        _leader_test_changes(env, value.get("answer"), grants, value.get("note") or "", procedure=proc)
    except lifecycle.AnswerRefused as e:
        return str(e)
    except Exception as e:                  # noqa: BLE001 — a check that cannot run decides nothing here
        env.log(codes.LogEvent.WARNING.value, step=env.state["stop"].get("step"),
                note=f"allow_test_changes not pre-checked: {e}"[:500])
    return None


def _stop_comments(env, stop):
    """V7: [{id, author_association, created_at}] of the comments that made the current
    new-collaborator-comment stop — ids from that stop's log line (data.comments, so a resume
    after a crash finds the same ones; the watermark has already moved), facts from the Issue
    as read now. All of them in one call (§7.4). A missing id → FactMissing (no call, §9.3)."""
    ids = None
    for line in reversed(list(store.read_log(env.paths))):
        if line.get("event") == codes.LogEvent.STOP.value and line.get("code") == SR.NEW_COMMENT.value:
            ids = (line.get("data") or {}).get("comments")
            break
    if not ids:
        raise factsmod.FactMissing("the comment ids of the new-collaborator-comment stop are not in log.jsonl")
    by_id = {c["id"]: c for c in (env.issue_data or {}).get("comments", ())}
    out = []
    for i in ids:
        c = by_id.get(i)
        if c is None:
            raise factsmod.FactMissing(f"comment {i} of the new-collaborator-comment stop is not on the Issue")
        out.append({"id": i, "author_association": c.get("authorAssociation") or "",
                    "created_at": c.get("createdAt") or ""})
    return out


NO_FINDINGS_STOPS = (SR.PLAN_GATE.value, SR.SOFT_BUDGET.value, SR.NEW_COMMENT.value, SR.PR_REVIEW.value)
"""Stops that follow no judged attempt of their step: a rerun answer carries no findings."""


def _rerun_sources(env, stop):
    """review-q0 D8: the attempts whose findings a `rerun` answer hands to its target - done-gate: the
    latest attempt of every review; any other stop: the stopped attempt."""
    if stop["reason"] == SR.DONE_GATE.value:
        return [(p.id, _sstate(env, p.id)["latest_attempt"]) for p in env.proc.steps
                if p.is_review and _sstate(env, p.id).get("latest_attempt")]
    if stop["reason"] in NO_FINDINGS_STOPS or not stop.get("step") or not stop.get("attempt"):
        return []
    return [(stop["step"], stop["attempt"])]


def _count_rerun(env, stop, target, was, sources, who):
    """E26: a leader / human `rerun` is a return of its target - unless the target was still waiting
    to run (soft-budget / new-comment `rerun` of the next step = go on)."""
    if target is None or was == PENDING:
        return
    cause = codes.ReturnCause.LEADER_RERUN if who == lifecycle.LEADER else codes.ReturnCause.HUMAN_RERUN
    s = _sstate(env, target)
    unworked = [dict(x) for x in s.get("return_sources") or ()]   # popped when the target is done
    env.units.ladder.count_return(s, cause.value, sources)
    if unworked:
        # jli #224 (1.0.3): a rerun of a step that never finished its return (review-tests sent it back, its
        # attempt then stopped on infra) keeps that return's findings - the rerun alone would hand it none
        seen = {(x["step"], x["attempt"]) for x in unworked}
        s["return_sources"] = unworked + [x for x in s.get("return_sources") or ()
                                          if (x["step"], x["attempt"]) not in seen]
    r = env.returned.get(target)
    if r is not None and r["from_step"] == stop.get("step"):
        r["sources"] = list(_sstate(env, target).get("return_sources") or ())
    else:
        env.returned.pop(target, None)


SESSION_REASONS = (codes.LeaderReason.STEP_TOO_LARGE.value, codes.LeaderReason.REPEATED_FAILURE.value,
                   codes.LeaderReason.OTHER.value)


def _check_session(env, answer, target, reason, session):
    """E28 layer 5: `rerun.session` of a role step, inside the allow-list, with a raise reason."""
    if answer != codes.LeaderAnswer.RERUN.value or target is None or env.proc.step(target).kind != ROLE \
            or reason not in SESSION_REASONS or session.get("model") not in env.config.allowed_models() \
            or session.get("effort") not in env.config.allowed_efforts():
        raise lifecycle.AnswerRefused(f"session {session} does not fit answer {answer!r} of step {target!r} "
                                      f"(reason {reason!r}): models-invalid")


def _done_gate_facts(env):
    """Stage 3: what the done-gate leader also judges (E18, E19, E15 outcomes, E30); 1.2.0 D4: with features.disclosure
    on, the disclosure summary (the leader's `done_gate.disclosure` and the instruction's section)."""
    return {"requests": list(env.state.get("requests") or ()),
            "included_fixes": list(env.state.get("included_fixes") or ()),
            "followup_candidates": env.units.github.followup_candidates(env.gh, defaults.FOLLOWUP_CANDIDATES_MAX),
            "deferred_rows": list(env.state.get("deferred_rows") or ()),
            **({"mutations": env.units.mutation.load(env.paths, gitops.head(env.ctx))}
               if env.stage >= codes.STAGE4 else {}),
            **({"disclosure": _disclosure_summary(env)} if _disclosure_shown(env) else {})}    # 1.2.0 D4


def _skippable(env):
    return env.units.catalog.skippable_steps(env.proc, _statuses(env), env.state.get("catalog_adds") or [],
                                             lifecycle.pending_requests(env.state, SR.STEP_REMOVAL_REQUEST.value))


def start_pr_review(env):
    """`resume --pr-review` (E31): the human commits on the PR branch (fast-forward only) and the
    collaborators' new PR reviews / comments → the pr-review stop the leader answers.

    Returns "nothing" (no new item, no commit), "stop" (go on with the loop) or "stopped" (a
    diverged branch). What can fail on the outside fails before anything changes (Refused)."""
    problem = lifecycle.pr_review_problem(env.state) if env.stage >= 3 else "--pr-review exists from stage 3"
    if problem:
        raise lifecycle.AnswerRefused(problem)
    if not gitops.tree_state(env.ctx)["clean"]:
        raise Refused("--pr-review: the Issue worktree has uncommitted changes")
    seen = dict({k: None for k in codes.PrReviewKind.values()}, **((env.state.get("pr_review") or {}).get("last_seen_ids")
                                                                  or {}))
    pr = env.gstate["pr_number"]
    try:
        env.units.gitops.fetch(env.ctx)
        items = env.units.github.pr_review_items(env.gh, pr, dict(seen), env.gstate.get("engine_comment_ids") or [])
    except gitops.UnsafePath:
        raise
    except (gitops.GitError, github.GhError, outbound.ScanError) as e:
        raise Refused(f"--pr-review: {e} (nothing changed - run it again)") from None
    step = next(s.id for s in env.proc.steps if s.kind == OP and s.name == codes.OpKind.CREATE_PR.value)
    try:
        ff = env.units.gitops.fast_forward(env.ctx)
    except gitops.UnsafePath:
        raise
    except (gitops.RemoteDiverged, gitops.GitError) as e:
        issue_stop(env, SR.REMOTE_DIVERGED.value, step, note=f"--pr-review: {e}"[:500])
        return "stopped"
    local = env.local_commits                                    # 1.5.7 Q2: committed in the worktree, not pushed
    if not items and ff is None and local is None:
        return "nothing"
    for i in items:
        kind, _, n = i["id"].partition(":")
        seen[kind] = max(int(n), seen[kind] or 0)
    old = env.state.get("pr_review") or {}
    budget.refresh(env.paths, env.state)
    t = env.state.get("totals") or {}
    env.state["pr_review"] = {"last_seen_ids": seen, "rounds": old.get("rounds", 0) + 1,
                              "budget_base": _round_base(env, t)}
    statemachine.new_counter_round(env.state)       # 1.1.6 (F2): on_fail counts and rerun caps per round too
    text = env.units.github.build_pr_review_md(items)
    fsafe.write_bytes(pr_review_file(env.paths), text.encode("utf-8", "surrogateescape"), root=store._root(env.paths))
    if ff is not None:
        env.state["last_head"] = ff["to"]
        _refresh_base(env)                                       # P1: an "Update branch" merge came with them
        _refresh_prepared(env, "pull-request fast-forward")      # 1.1.6 (F8)
        _record_human_commits(env, ff)                           # P2: no step's work
        _reverify(env)                                           # the humans' commits are judged like any other
    elif local is not None:
        _reverify(env)                                           # 1.5.7 Q2: judged like a pushed one
    people = _people_commits(local, ff)
    issue_stop(env, SR.PR_REVIEW.value, step, note=f"{len(items)} new review item(s)"
               + (f", {ff['commits']} commit(s) fast-forwarded" if ff else "")
               + (f", {local['commits']} commit(s) made in the Issue worktree" if local else ""),
               data={"fast_forward": people, "items": [
                   {k: i.get(k) for k in ("id", "author_association", "created_at", "state", "path")} for i in items]})
    return "stop"


def _other_engines_running(env):
    """1.0.4 (D2): whether another engine of this repository holds an Issue lock now (runner.sync_tree removes
    the toolchain copies it set aside only when none does)."""
    repo_records = os.path.dirname(env.paths.issue_dir)
    return bool(lifecycle.live_issue_engines(repo_records, exclude_pid=os.getpid()))


def _absorb_remote(env, step_id):
    """1.0.4 (D3): right before the PR op pushes to a pull request that exists (stage 3+, gstate pr_number), the
    remote Issue branch may hold commits the engine does not have — GitHub's "Update branch" merge of the base
    branch, or commits a person pushed. When the remote is strictly ahead of HEAD (only such commits: the engine
    never pushed them) the Issue worktree is fast-forwarded to it (gitops.fast_forward, as `resume --pr-review`
    does): the effective base is re-pinned (P1), the commits are a person's, no step's (P2), and the loop's §4.4-3
    re-verification right after this judges them before the push. Both moved (the engine has commits the remote
    lacks), the remote missing or behind, or the fetch failing → nothing changes here and the push decides as
    before (remote-diverged stops for a person). Returns the fast-forward or None."""
    if env.stage < 3 or not env.gstate.get("pr_number"):
        return None
    try:
        ff = env.units.gitops.fast_forward(env.ctx)
    except gitops.UnsafePath:
        raise
    except gitops.Diverged:
        return None
    except gitops.GitError as e:
        env.log(codes.LogEvent.WARNING.value, step=step_id, note=f"remote branch not read before the PR: {e}"[:500])
        return None
    if ff is None:
        return None
    env.state["last_head"] = ff["to"]
    _record_human_commits(env, ff)
    env.log(codes.LogEvent.REMOTE_FAST_FORWARD.value, step=step_id, data=dict(ff))
    env.say(f"the remote {env.ctx.branch} had {ff['commits']} commit(s) more (Update branch / a person's push) — "
            f"fast-forwarded {ff['from'][:12]} → {ff['to'][:12]}")
    _refresh_base(env)
    _refresh_prepared(env, "remote fast-forward")                 # 1.1.6 (F8)
    env.save()
    return ff


def _record_human_commits(env, ff):
    """1.0.4 P2: the commits people pushed to the PR branch (a pr-review fast-forward, from..to) belong to no
    step: state.json `human_commits` keeps the range. Step checks leave them out — the ownership reference of a
    file a person changed becomes what the person left (results.check_ownership), verification-frozen /
    no-production-change do not count a path that holds the person's blob (facts.human_kept), an attempt that
    reaches back over a lost attempt skips their range (facts.attempt_windows, N4) — while the final
    verification (verify-gate, the test runs, the reviews, the done-gate) sees them like any other change."""
    env.state.setdefault("human_commits", []).append({"from": ff["from"], "to": ff["to"], "at": store.now_ts()})


def _exit_head(env):
    """1.5.7 Q2: {"head": <sha>} of the Issue worktree when this engine run ends (the engine-exit line), {} when there
    is none to read — the next run tells people's commits from its own by it (_absorb_local)."""
    try:
        return {"head": gitops.head(env.ctx)} if env is not None and env.ctx is not None else {}
    except Exception:  # noqa: BLE001 — the exit line must never become a second failure
        return {}


def _last_exit_head(env):
    """1.5.7 Q2: the head the run before this one left — the head of its engine-exit line, which must come right
    after that run's engine-start (this run's own engine-start is the last one). None when there is none to trust: no
    run before, an exit line without a head (an engine before 1.5.7), or a run killed before its exit line (what its
    sessions committed is the engine's work, never taken for a person's)."""
    starts = 0
    for line in reversed(list(store.read_log(env.paths))):
        ev = line.get("event")
        if ev == codes.LogEvent.ENGINE_START.value:
            starts += 1
            if starts > 1:
                return None                       # the run before this one has no exit line
        elif ev == codes.LogEvent.ENGINE_EXIT.value and starts == 1:
            h = (line.get("data") or {}).get("head")
            return h if isinstance(h, str) and h else None
    return None


def _absorb_local(env):
    """1.5.7 Q2 (word_app #2174 / #2416): a person committed in the Issue worktree itself while the engine was not
    running (a markdown-lint fix of the qa report after the PR was opened) and the next run — `resume --pr-review`
    (nothing to fast-forward: the worktree already holds it) or an answer — took the commit for a step's: every step
    after was charged with it (analyze foreign-output on qa's file, twice per Issue, a human's stop each time). The
    commits from the head the last run left (its engine-exit line) to HEAD, when HEAD descends from it, are a
    person's like a pushed one (_record_human_commits): ownership's reference becomes what the person left, the step
    scope checks leave them out, the final verification sees them. Stage 3 on (the P2 rule). Returns
    {"from", "to", "commits"} or None (nothing moved, HEAD not a descendant, no exit head, a git failure — logged)."""
    if env.stage < 3 or env.ctx is None or env.state is None:
        return None
    left = _last_exit_head(env)
    if left is None:
        return None
    try:
        head = gitops.head(env.ctx)
        if head == left or not gitops.is_forward(env.ctx, left, head):
            return None
        n = len(gitops.commits_between(env.ctx, left, head))
    except gitops.UnsafePath:
        raise
    except gitops.GitError as e:
        env.log(codes.LogEvent.WARNING.value, note=f"commits made in the Issue worktree not looked for: {e}"[:500])
        return None
    got = {"from": left, "to": head, "commits": n}
    env.state["last_head"] = head
    _record_human_commits(env, got)
    env.log(codes.LogEvent.WARNING.value, note=f"{n} commit(s) made in the Issue worktree since the last run "
                                               f"({left[:12]} → {head[:12]}) — a person's, no step's (P2)",
            data={"kind": "local-commits", **got})
    env.say(f"{n} commit(s) made in the Issue worktree since the last run — a person's ({left[:12]} → {head[:12]})")
    env.save()
    return got


def _people_commits(local, ff):
    """1.5.7 Q2: the pr-review stop's `fast_forward` — the people's commits of this round: those made in the worktree
    (local) and those fast-forwarded from the remote after them (ff), as one range; None when neither."""
    if local is None:
        return ff
    if ff is None:
        return dict(local)
    return {"from": local["from"], "to": ff["to"], "commits": local["commits"] + ff["commits"]}


def _pr_review_facts(env):
    """The pr-review section (leader-input): from the stop's log line, so a resume finds the same items."""
    for line in reversed(list(store.read_log(env.paths))):
        if line.get("event") == codes.LogEvent.STOP.value and line.get("code") == SR.PR_REVIEW.value and line.get("data"):
            d = line["data"]
            return {"pr_number": env.gstate.get("pr_number"), "fast_forward": d.get("fast_forward"), "new": [
                dict(i, author_association=i.get("author_association") or "", created_at=i.get("created_at") or "")
                for i in d.get("items") or ()]}
    raise factsmod.FactMissing("pr-review", "the review items of the pr-review stop are not in log.jsonl")


def dismiss(env, step, reason):
    """`resume --dismiss` (E32). AnswerRefused = nothing changed."""
    if env.stage < 3:
        raise lifecycle.AnswerRefused("--dismiss exists from stage 3")
    if not gitops.tree_state(env.ctx)["clean"]:
        raise lifecycle.AnswerRefused("the Issue worktree has uncommitted changes - rerun the review instead")
    lifecycle.apply_dismiss(env.paths, env.state, step, reason, gitops.head(env.ctx), env.stage)
    env.save()
    env.say(f"the human dismissed the block of {step}")


def _request_facts(env, situation):
    """Stage 3: the leader-input section of step-add-limit / step-removal-request."""
    wait = lifecycle.pending_requests(env.state, situation)
    if not wait:
        raise factsmod.FactMissing("requests", f"no request waits for {situation}")
    if situation == SR.STEP_ADD_LIMIT.value:
        return {"add_limit": {
            "from_step": wait[0]["from_step"], "limit": limitsmod.value("catalog-adds"),
            "used": statemachine.round_used(env.state, "catalog_adds"),
            "requests": [{"step": q["step"], "trigger": q["trigger"], "note": q["note"],
                          "summary": env.catalog[q["step"]].summary} for q in wait]}}
    return {"removal": {"from_step": wait[0]["from_step"], "skippable_steps": _skippable(env),
                        "requests": [{k: q[k] for k in ("op", "step", "trigger", "note")} for q in wait]}}


def _situation_facts(env, situation, step_id, stop):
    """The LeaderRequest fields only the driver knows, per situation (None where none). 1.2.0 L2: a limit-reached call
    gets the facts of the stop it took the place of."""
    if situation == SR.LIMIT_REACHED.value:
        situation = stop["limit"]["from"]
    f = {"issue_md": None, "failure_summary": None, "review_diff": None, "templates": None,
         "decision_marker": None, "referenced_issues": None, "new_comments": None, "origin_template": None}
    if situation in (SR.PLAN_GATE.value, SR.DONE_GATE.value, SR.NEW_COMMENT.value):
        f["issue_md"] = env.issue_md
    if situation == SR.DONE_GATE.value:
        f["review_diff"] = gitops.review_diff_text(env.ctx, gitops.head(env.ctx))   # the review steps' function
        f["repo_facts"] = _repo_facts(env, gitops.head(env.ctx))   # 1.1.10: what qa's copy of it can be checked against
        f["github_facts"] = _github_facts(env, gitops.head(env.ctx))   # 1.1.11 (#21-#23)
        if any(s.kind == RUN and _is_repro_run(env, s.name) for s in env.proc.steps):
            f["repro_evidence"] = _repro_evidence(env)   # 1.1.11 (#33): a bug — how the regression test failed before
        if env.stage >= 3:
            f.update(_done_gate_facts(env))
    if situation == SR.PR_REVIEW.value:
        f["pr_review"] = _pr_review_facts(env)
    if situation in (SR.STEP_ADD_LIMIT.value, SR.STEP_REMOVAL_REQUEST.value):
        f.update(_request_facts(env, situation))
    if situation == SR.NEW_COMMENT.value:
        f["new_comments"] = _stop_comments(env, stop)
    if situation == SR.PLAN_GATE.value:
        if env.stage >= 3:
            f.update(_plan_gate_facts(env))
        else:
            f["templates"], f["origin_template"] = _usable_templates(env)
        f["decision_marker"] = github.has_decision_marker(env.issue_data, env.gstate.get("engine_comment_ids") or [])
        f["referenced_issues"] = github.referenced_issue_states(env.gh, env.issue_data, **_refs_kw(env))
        f["github_facts"] = _github_facts(env, gitops.head(env.ctx))   # 1.1.11 (#21-#23)
    if situation in (SR.BLOCKED.value, SR.OUTPUT_FORMAT_TWICE.value, SR.SESSION_LIMIT.value,
                     SR.ON_FAIL_EXCEEDED.value):
        f["failure_summary"] = _stop_failure_summary(env, stop)
        res = _read_result(env, step_id, stop.get("attempt")) if step_id else None
        if situation == SR.BLOCKED.value and ((res or {}).get("blocked_by") or {}).get("kind") == \
                codes.BlockedKind.AMBIGUOUS.value:
            f["issue_md"] = env.issue_md
        if situation == SR.BLOCKED.value and env.stage >= 3 and statemachine.close_allowed(env.state):      # K8-3
            f["issue_md"] = env.issue_md
            f["decision_marker"] = github.has_decision_marker(env.issue_data, env.gstate.get("engine_comment_ids") or [])
    row = policyknowledge.leader_brief(situation) if _knowledge_on(env) else None
    if row is not None:                                # 1.3.0 K1: plan gate / stopped situations — off: no key
        f["knowledge"] = _knowledge_md(env, row, gitops.head(env.ctx),
                                       os.path.join(env.paths.issue_dir, KNOWLEDGE_LEADER_RECORD), False)
    return f


def leader_request(env, situation, kind, step_id):
    """The LeaderRequest of the current needs_leader stop (scope §2.0 — the A ↔ B contract)."""
    stop = env.state["stop"]
    cli_version = env.units.session.cli_version("claude", env.environ)
    fields = dict(
        situation=situation, kind=kind, step=step_id, stage=env.stage, mode=env.mode,
        paths=env.paths, ctx=env.ctx, procedure=env.proc, state=env.state, config=env.config,
        environ=env.environ, plugin_root=env.plugin_root,
        render_paths=lambda k, s, a: leader_render_paths(env, k, s, a),
        cli_version=cli_version, limits=_session_limits(leadermod.LEADER_ROLE),
        leader_decision=lifecycle.read_leader_decision(env.paths),
        issue_cost=(env.state.get("totals") or {}).get("cost_usd", 0.0),
        soft_acknowledged=lifecycle.soft_budget_answered(env.paths, env.state))
    shape = _budget_shape(env)
    if shape is not None:                                  # 1.2.0 L3: leader-limits on — else the request of before
        fields["budget_shape"] = shape
    if situation == SR.PLAN_GATE.value and _methods_on(env):     # 1.2.0 R8b — off: the request of before
        fields["methods"] = _method_rows(env, gitops.head(env.ctx)) or []
    if situation == SR.PLAN_GATE.value and _evidence_facts_on(env):      # 1.3.0 E1 — off: the request of before
        fields["evidence"] = _evidence_of(env, _offered_e2e_steps(env))   # 1.5.1 D6: the offered templates' e2e
    if situation == SR.PLAN_GATE.value and _stage_select(env):   # 1.2.0 L6 — off: the request of before
        fields["stage_select"] = _stage_select_offer(env)
    if situation == SR.PLAN_GATE.value and _plan_reuse_on(env):   # 1.5.7 A P1 — off: the request of before
        reuse = _human_plan_reuse(env)
        if reuse is not None:
            fields["human_plan"] = reuse
    if situation == SR.DONE_GATE.value and _plan_notes_on(env):   # 1.5.7 A P2 — off: the request of before
        fields["human_plan_decisions"] = _human_plan_decisions(env)
    if situation == SR.DONE_GATE.value and _done_approval_on(env):   # 1.5.8 A — off: the request of before
        approved = _human_done_approval(env)
        if approved is not None:
            fields["human_approval"] = approved
    if situation in (SR.PLAN_GATE.value, SR.DONE_GATE.value):    # 1.4.0 H1 — off or a failure: the request of before
        health = _health_plan(env) if situation == SR.PLAN_GATE.value else _health_done(env)
        if health is not None:
            fields["health"] = health
    fields.update(_situation_facts(env, situation, step_id, stop))
    if situation == SR.LIMIT_REACHED.value:
        fields["limit_reached"] = dict(stop["limit"])                    # 1.2.0 L2
    if leadermod.stopped_situation(situation, stop):                   # 1.5.1 SW-B1 — none: the request of before
        settings = _settings_after_base(env)
        if settings:
            fields["settings_after_base"] = settings
    if env.stage >= codes.STAGE4 and situation in codes.TEST_CHANGE_SITUATIONS:
        fields["test_change_check"] = lambda value: _leader_test_change_problem(env, value)     # 1.1.6 (F9)
    if situation == SR.PR_REVIEW.value:
        fields["pr_review_md"] = _pr_review_text(env)    # in/pr-review.md (LeaderRequest.pr_review_md, Q4)
    # a test double of the leader may bring its own request class (the stage-3 situations)
    req = getattr(env.units.leader, "LeaderRequest", leadermod.LeaderRequest)(**fields)
    return req, cli_version


PLAN_BASIS = "plan_basis"
"""1.5.7 A P1: the `answer` log line data key of a person's plan-gate `plan` (features.plan-decision-reuse on) —
policy.judgment.plan_basis of the analysis at HEAD with the answer's `template` and `add`."""


def _plan_reuse_on(env):
    """1.5.7 A P1: features.plan-decision-reuse is in effect (stage 3+, the base commit's settings)."""
    return env.stage >= 3 and featuresmod.enabled(env.config, judgment.PLAN_DECISION_REUSE)


def _with_plan_basis(env, log_data, template, adds):
    """1.5.7 A P1: `log_data` with PLAN_BASIS when a person answers `plan` at a plan gate with the switch on — the basis a
    later plan gate of this Issue compares its analysis with (_human_plan_reuse). Another stop, the switch off or an
    analysis that cannot be read (said, never a refusal of the answer): `log_data` as it was."""
    if not _plan_reuse_on(env) or (env.state.get("stop") or {}).get("reason") != SR.PLAN_GATE.value:
        return log_data
    try:
        basis = judgment.plan_basis(_analysis(env, gitops.head(env.ctx)))
    except (acparse.AcError, ValueError) as e:
        env.say(f"plan-decision-reuse: this decision is not kept for a later plan gate — the analysis: {e}"[:300])
        return log_data
    return dict(log_data or {}, **{PLAN_BASIS: dict(basis, template=template, add=list(adds))})


def _archived_records(env):
    """1.5.7 A P1: EnginePaths copies of this Issue's rolled-back records folders (`<N>.rolled-back-<stamp>` beside its
    own, rollback.archived_names — oldest first). Read only, for the person's earlier decisions."""
    parent = os.path.dirname(env.paths.issue_dir)
    try:
        names = sorted(n for n in os.listdir(parent) if n.startswith(f"{env.issue}{ARCHIVED_INFIX}"))
    except OSError:
        return []
    out = []
    for n in names:
        folder = os.path.join(parent, n)
        if os.path.islink(folder) or not os.path.isdir(folder):
            continue
        p = pathsmod.EnginePaths(env.paths.engine_home, env.paths.repo, env.issue)
        p.issue_dir, p.log = folder, os.path.join(folder, "log.jsonl")
        out.append((n, p))
    return out


ARCHIVED_INFIX = ".rolled-back-"
"""rollback.ARCHIVE_INFIX (driver does not import rollback — the same layer)."""


def _last_human_plan_answer(env):
    """1.5.7 A P1: (records folder name, rolled back?, the line) of the person's LAST plan-gate answer of this Issue — any
    answer, in this records folder and every rolled-back one (oldest first, this one last) — or None. A log that cannot
    be read counts as no answer of its own (its earlier folders still count; this folder's own unreadable log → None)."""
    last = None
    for name, paths, own in [(n, p, False) for n, p in _archived_records(env)] + [(str(env.issue), env.paths, True)]:
        try:
            lines = list(store.read_log(paths))
        except (store.CorruptFile, store.FormatMismatch, ValueError, OSError):
            if own:
                return None
            continue
        for line in lines:
            if codes.is_human_answer(line) and line.get("code") == SR.PLAN_GATE.value:
                last = (name, not own, line)
    return last


def _human_plan_reuse(env):
    """1.5.7 A P1 (ops/v157-q-report.md §3 P1, word_app #2005 / #1965): the person's earlier plan decision this plan gate's
    analysis may take — LeaderRequest.human_plan — or None. Fail-closed, None: no person's plan-gate answer, their last
    one was not `plan`, its line has no PLAN_BASIS (the switch was off, an engine before 1.5.7), the analysis at HEAD
    does not parse, or policy.judgment.plan_reuse does not take it (another type, a new risk kind or a new or changed
    criterion, not risk high). Logged once per stop (codes.LogEvent.HUMAN_DECISION_REUSED)."""
    last = _last_human_plan_answer(env)
    if last is None:
        return None
    name, rolled, line = last
    data = line.get("data") or {}
    basis = data.get(PLAN_BASIS)
    if data.get("answer") != codes.LeaderAnswer.PLAN.value or not isinstance(basis, dict):
        return None
    try:
        analysis = _analysis(env, gitops.head(env.ctx))
    except acparse.AcError:
        return None
    reuse = judgment.plan_reuse(basis, analysis)
    if reuse is None:
        return None
    now = judgment.plan_basis(analysis)
    add = [a for a in basis.get("add") or () if isinstance(a, str)]
    out = {"reuse": reuse, "at": line.get("ts"), "rolled_back": rolled, "note": line.get("note") or "",
           "template": basis.get("template") if isinstance(basis.get("template"), str) else None, "add": add,
           "acs": {"decided": len(basis["acs"]), "now": len(now["acs"])},
           "risk_kinds": {"decided": list(basis["risk_kinds"]), "now": list(now["risk_kinds"])}}
    stop_at = (env.state.get("stop") or {}).get("at")
    if getattr(env, "_plan_reuse_logged", None) != (stop_at, line.get("ts")):
        env._plan_reuse_logged = (stop_at, line.get("ts"))
        env.log(codes.LogEvent.HUMAN_DECISION_REUSED.value, step=(env.state.get("stop") or {}).get("step"),
                code=SR.PLAN_GATE.value,
                data={"reuse": reuse, "from": {"records": name, "rolled_back": rolled, "at": line.get("ts")},
                      "acs": out["acs"], "risk_kinds": out["risk_kinds"], "template": out["template"], "add": add})
    return out


NOTE_ACS = "note_acs"
"""1.5.7 A P2: the `answer` log line data key of a person's plan-gate `plan` with a note (features.plan-notes-to-done-gate
on) — {AC id (string): policy.judgment.ac_hash of its text in the analysis at HEAD} for every AC id the note names."""


def _plan_notes_on(env):
    """1.5.7 A P2: features.plan-notes-to-done-gate is in effect (stage 3+, the base commit's settings)."""
    return env.stage >= 3 and featuresmod.enabled(env.config, leadermod.PLAN_NOTES)


def _with_note_acs(env, log_data, note):
    """1.5.7 A P2: `log_data` with NOTE_ACS when a person answers `plan` at a plan gate with a note that names AC ids of the
    analysis at HEAD (acparse.named_acs) and the switch is on — so the done gate knows which criterion text the person
    read. Another stop, the switch off, no AC named or an analysis that cannot be read (said): `log_data` as it was."""
    if not _plan_notes_on(env) or (env.state.get("stop") or {}).get("reason") != SR.PLAN_GATE.value:
        return log_data
    named = acparse.named_acs(note or "")
    if not named:
        return log_data
    try:
        acs = judgment.ac_hashes(_analysis(env, gitops.head(env.ctx)), named)
    except (acparse.AcError, ValueError) as e:
        env.say(f"plan-notes-to-done-gate: the criteria this note names are not kept for the done gate — the analysis: "
                f"{e}"[:300])
        return log_data
    return dict(log_data or {}, **{NOTE_ACS: acs}) if acs else log_data


def _human_plan_decisions(env):
    """1.5.7 A P2 (ops/v157-q-report.md §3 P2, word_app #2014 / #2208): every `plan` answer a person gave with a note at a
    plan gate of this Issue — in this records folder, and the rolled-back one whose answer plan-decision-reuse took (its
    `human-decision-reused` line) — oldest first: [{"at", "note", "acs", "rolled_back"}]. `acs`: the AC ids of the
    answer's NOTE_ACS whose text hash is the one of the same id in the analysis at HEAD (another or a renumbered criterion
    is left out — fail-closed; no NOTE_ACS → []). An unreadable log or analysis → [] (the done gate of before)."""
    try:
        an = _analysis(env, gitops.head(env.ctx))
        now = judgment.ac_hashes(an, an["acs"])
        own = list(store.read_log(env.paths))
    except (acparse.AcError, ValueError, store.CorruptFile, store.FormatMismatch, OSError):
        return []

    def plans(lines):
        return [x for x in lines if codes.is_human_answer(x)
                and x.get("code") == SR.PLAN_GATE.value and (x.get("data") or {}).get("answer") == codes.LeaderAnswer.PLAN.value
                and str(x.get("note") or "").strip()]
    reused = {((x.get("data") or {}).get("from") or {}).get("at") for x in own
              if x.get("event") == codes.LogEvent.HUMAN_DECISION_REUSED.value
              and ((x.get("data") or {}).get("from") or {}).get("rolled_back") is True}
    picked = []
    if reused - {None}:
        for _name, paths in _archived_records(env):
            try:
                picked += [(True, x) for x in plans(store.read_log(paths)) if x.get("ts") in reused]
            except (store.CorruptFile, store.FormatMismatch, ValueError, OSError):
                continue
    picked += [(False, x) for x in plans(own)]
    out = []
    for rolled, x in picked:
        named = (x.get("data") or {}).get(NOTE_ACS)
        named = named if isinstance(named, dict) else {}
        out.append({"at": str(x.get("ts") or ""), "note": str(x.get("note")), "rolled_back": rolled,
                    "acs": sorted(int(k) for k, h in named.items() if isinstance(k, str) and k.isdigit()
                                  and now.get(k) == h)})
    return out


def _human_deferred_acs(env, answer):
    """1.5.7 A P2: the follow-up rows of the ACs an approving done-gate answer left `unmet` — each one an AC of the call's
    `done_gate.human_plan_decisions` (leader.check_answer allows no other) — [{"ac", "text", "at", "note"}], [] when there
    is none. An unmet AC no decision names (a check the engine guarantees) → FactMissing (fail-closed)."""
    if not isinstance(answer, dict) or answer.get("answer") != codes.LeaderAnswer.APPROVE.value:
        return []
    unmet = sorted({v["ac"] for v in answer.get("ac_verdicts") or () if isinstance(v, dict)
                    and v.get("status") == codes.AcVerdict.UNMET.value and isinstance(v.get("ac"), int)})
    if not unmet:
        return []
    decisions = [d for d in _done_gate_discoveries(env, "human_plan_decisions") or () if isinstance(d, dict)]
    approved = (_done_gate_record(env, "input") or {}).get("human_approval")          # 1.5.8 A
    over = set((approved or {}).get("unmet") or ()) if isinstance(approved, dict) else set()
    unmet = [ac for ac in unmet if ac not in over]     # a person approved over them before the review: no follow-up
    if not unmet:
        return []
    try:
        texts = _analysis(env, gitops.head(env.ctx)).get("ac_text") or {}
    except acparse.AcError:
        texts = {}
    out = []
    for ac in unmet:
        d = next((d for d in decisions if ac in (d.get("acs") or ())), None)
        if d is None:
            raise factsmod.FactMissing("done-gate deferred criteria",
                                       f"AC #{ac} is unmet in an approve and no person's plan note deferred it")
        out.append({"ac": ac, "text": texts.get(ac) or "", "at": d.get("at"), "note": d.get("note")})
    return out


DONE_BASIS = "done_basis"
"""1.5.8 A: the `answer` log line data key of a person's done-gate `approve` (features.done-approval-reuse on) —
policy.judgment.approval_basis of the analysis at HEAD (with the ACs the leader's last verdict left `unmet`) and `head`."""
REUSE_DONE_APPROVAL = "done-gate-approve"
"""1.5.8 A: data.kind of the `human-decision-reused` line of a done gate that carries a person's earlier approve."""
CHANGED_PATHS_MAX = 200
"""1.5.8 A: at most this many changed paths in done_gate.human_approval (`changed` counts them all)."""


def _done_approval_on(env):
    """1.5.8 A: features.done-approval-reuse is in effect (stage 3+, the base commit's settings)."""
    return env.stage >= 3 and featuresmod.enabled(env.config, judgment.DONE_APPROVAL_REUSE)


def _with_done_basis(env, log_data):
    """1.5.8 A: `log_data` with DONE_BASIS when a person answers `approve` at a done gate with the switch on — what a done
    gate after a PR review compares (_human_done_approval): the analysis at HEAD (policy.judgment.approval_basis), the
    ACs the leader's last done-gate verdict left `unmet` (its result.json — what the person approved over) and HEAD.
    Another stop, the switch off, or an analysis / HEAD that cannot be read (said, never a refusal): as it was."""
    if not _done_approval_on(env) or (env.state.get("stop") or {}).get("reason") != SR.DONE_GATE.value:
        return log_data
    verdicts = (_done_gate_record(env, "result") or {}).get("ac_verdicts")
    unmet = sorted({v["ac"] for v in verdicts or () if isinstance(v, dict) and isinstance(v.get("ac"), int)
                    and v.get("status") == codes.AcVerdict.UNMET.value}) if isinstance(verdicts, list) else []
    try:
        head = gitops.head(env.ctx)
        basis = judgment.approval_basis(_analysis(env, head), unmet)
    except gitops.UnsafePath:
        raise
    except (acparse.AcError, ValueError, gitops.GitError) as e:
        env.say(f"done-approval-reuse: this approval is not kept for a done gate after a PR review — {e}"[:300])
        return log_data
    return dict(log_data or {}, **{DONE_BASIS: dict(basis, head=head)})


def _human_done_approval(env):
    """1.5.8 A (features.done-approval-reuse; v157-a-report §3 「done-gate 사람 approve」): the person's done-gate `approve`
    a done gate after a PR review carries to the leader — LeaderRequest.human_approval — or None. Only this records folder
    (a rollback starts the pull request over). Fail-closed, None unless all hold: the person's LAST done-gate answer is
    an `approve` with DONE_BASIS (the switch was on); a `pr-review` stop came after it (the re-entry); no
    `procedure-written` (no new plan) and no `irreversible-detected` line after it; the approved HEAD is in HEAD's history
    (nothing rewritten); policy.judgment.approval_reuse — the analysis 「그대로」 (type, risk, risk kinds, the set of
    criteria). Whether the changes since only answer the review is the leader's judgment (`changed_paths` given).
    Logged once per stop (human-decision-reused, kind done-gate-approve)."""
    try:
        lines = list(store.read_log(env.paths))
    except (store.CorruptFile, store.FormatMismatch, ValueError, OSError):
        return None
    at = None
    for i, x in enumerate(lines):
        if codes.is_human_answer(x) and x.get("code") == SR.DONE_GATE.value:      # 1.5.8 D: the one rule
            at = i
    if at is None:
        return None
    line, after = lines[at], lines[at + 1:]
    data = line.get("data") or {}
    basis = data.get(DONE_BASIS)
    if data.get("answer") != codes.LeaderAnswer.APPROVE.value or not isinstance(basis, dict) \
            or not isinstance(basis.get("head"), str):
        return None
    rounds = [x for x in after if x.get("event") == codes.LogEvent.STOP.value and x.get("code") == SR.PR_REVIEW.value]
    if not rounds or any(x.get("event") in (codes.LogEvent.PROCEDURE_WRITTEN.value,
                                            codes.LogEvent.IRREVERSIBLE_DETECTED.value) for x in after):
        return None
    try:
        head = gitops.head(env.ctx)
        if not gitops.is_forward(env.ctx, basis["head"], head):
            return None
        held = judgment.approval_reuse(basis, _analysis(env, head))
        changed = gitops.changed_between(env.ctx, basis["head"], head) if held is not None else []
    except gitops.UnsafePath:
        raise
    except (acparse.AcError, ValueError, gitops.GitError):
        return None
    if held is None:
        return None
    out = {"at": str(line.get("ts") or ""), "note": str(line.get("note") or ""), "head": basis["head"],
           "pr_review_rounds": len(rounds), "changed_paths": changed[:CHANGED_PATHS_MAX], "changed": len(changed),
           "unmet": held["unmet"]}
    stop_at = (env.state.get("stop") or {}).get("at")
    if getattr(env, "_done_approval_logged", None) != (stop_at, out["at"]):
        env._done_approval_logged = (stop_at, out["at"])
        env.log(codes.LogEvent.HUMAN_DECISION_REUSED.value, step=(env.state.get("stop") or {}).get("step"),
                code=SR.DONE_GATE.value,
                data={"kind": REUSE_DONE_APPROVAL, "from": {"records": str(env.issue), "at": out["at"]},
                      "head": basis["head"], "changed": len(changed), "unmet": held["unmet"],
                      "pr_review_rounds": len(rounds)})
    return out


REUSE_TEST_CHANGE = "test-change"
"""1.5.8 A: data.kind of a `human-decision-reused` line that carries a person's allowance into a run after a rollback."""
REUSE_JUDGE = "frozen"
"""1.5.8 A: the policy.allowance judge whose check a reused allowance is for (data/policy/allowance.json `checks`: the
verification-frozen run) — the check is named by the table, not here."""


def _test_change_reuse_on(env):
    """1.5.8 A: features.test-change-reuse is in effect (stage 4 — an allowance is a stage-4 state field)."""
    return env.stage >= codes.STAGE4 and featuresmod.enabled(env.config, testchangemod.SWITCH)


def _rolled_back_test_changes(env):
    """1.5.8 A: {path: {"blob", "records", "at", "note_sha256"}} — the last allowance a person gave for each file in this
    Issue's rolled-back records folders (oldest first, later lines win): `test-change-allowed` lines of who human whose
    data has testchange.BASE_BLOBS (the switch was on), and the `human-decision-reused` test-change lines a run after an
    earlier rollback left (the same person's decision, carried). A log that cannot be read gives nothing (fail-closed);
    this records folder is not read — its allowances are still in the state."""
    out = {}
    for name, paths in _archived_records(env):
        try:
            lines = list(store.read_log(paths))
        except (store.CorruptFile, store.FormatMismatch, ValueError, OSError):
            continue
        for x in lines:
            data = x.get("data") or {}
            ev = x.get("event")
            if ev == codes.LogEvent.TEST_CHANGE_ALLOWED.value and x.get("who") == lifecycle.HUMAN:
                blobs = data.get(testchangemod.BASE_BLOBS)
                rows = [(p, b, x.get("ts"), name, data.get("note_sha256")) for p, b in blobs.items()
                        if p in set(data.get("paths") or ())] if isinstance(blobs, dict) else []
            elif ev == codes.LogEvent.HUMAN_DECISION_REUSED.value and data.get("kind") == REUSE_TEST_CHANGE:
                blobs = data.get(testchangemod.BASE_BLOBS)
                rows = [(s.get("path"), blobs.get(s.get("path")), s.get("at"), s.get("records"), s.get("note_sha256"))
                        for s in data.get("sources") or () if isinstance(s, dict)] if isinstance(blobs, dict) else []
            else:
                continue
            for p, blob, at, records, digest in rows:
                if all(isinstance(v, str) and v for v in (p, blob, at, records)) and isinstance(digest, str) \
                        and re.fullmatch(r"[0-9a-f]{64}", digest):
                    out[p] = {"blob": blob, "records": records, "at": at, "note_sha256": digest}
    return out


def _reuse_test_changes(env, step, attempt, entry, head, kw):
    """1.5.8 A (features.test-change-reuse; v157-a-report §3 「롤백 뒤 --allow-test-change」): before a verification-frozen
    run, a person's allowance from a rolled-back run of this Issue is taken again when this run's change needs it — the
    files the check would fail on now (runner.frozen_violations with the run's own arguments `kw`) are all files the
    person allowed (_rolled_back_test_changes): the same files or fewer. Strict, fail-closed — nothing is reused (said
    once, the run of before) when one of them is a file the person did not allow, a change that is not one of content
    (deleted, renamed, another type: no allowance covers it), the base holds another version of it than the one the
    person allowed, apply's conditions fail (testchange.reuse), or the check cannot be computed. Reused: the state's
    allowance entries (by a person, `reused`), one `human-decision-reused` line (code verification-frozen, data.kind
    test-change). True when the state changed (the caller builds `kw` again)."""
    if allowance.judge_of(check=entry.get("plugin")) != REUSE_JUDGE or not _test_change_reuse_on(env):
        return False
    decided = _rolled_back_test_changes(env)
    if not decided:
        return False
    switches = ((allowance.TEST_CHANGE,) if kw.get("disclose_test_changes") else ()) \
        + ((allowance.CONFIG_CHANGE,) if kw.get("disclose_config_changes") else ()) \
        + ((allowance.ORPHAN_GOLDENS,) if kw.get("disclose_orphan_goldens") else ())
    try:
        bad = runnermod.frozen_violations(env.ctx, env.config, head, allowed=kw.get("allowed_test_changes") or (),
                                          human=kw.get("human_paths") or (), disclosed=[] if switches else None,
                                          switches=switches or (allowance.TEST_CHANGE,))
    except gitops.UnsafePath:
        raise
    except (runnermod.RunnerError, gitops.GitError) as e:
        env.say(f"test-change-reuse: not reused — the files the check would fail on could not be read: {e}"[:300])
        return False
    if not bad:
        return False
    paths = sorted({v["path"] for v in bad})
    other = sorted({v["path"] for v in bad if v.get("change") != "modified"})
    new = [p for p in paths if p not in decided]
    why = (f"{len(other)} file(s) changed otherwise than in content ({', '.join(other[:3])})" if other
           else f"{len(new)} file(s) the person did not allow ({', '.join(new[:3])})" if new else None)
    if why is None:
        owned = {"owned": env.units.results.owned_files(env.paths, env.proc)}
        try:
            env.units.testchange.reuse(env.state, {p: decided[p] for p in paths}, procedure=env.proc,
                                       config=env.config, ctx=env.ctx, now=store.now_ts(), **owned,
                                       **_owned_switch_kw(env))
        except testchangemod.Refused as e:
            why = str(e)
    if why is not None:
        env.say(f"test-change-reuse: a person's allowance from before the rollback is not reused — {why}"[:400])
        return False
    env.save()
    last = max(paths, key=lambda p: decided[p]["at"])
    env.log(codes.LogEvent.HUMAN_DECISION_REUSED.value, step=step.id, attempt=attempt,
            code=entry["plugin"],
            data={"kind": REUSE_TEST_CHANGE, "reuse": "same" if set(paths) == set(decided) else "narrowed",
                  "paths": paths, testchangemod.BASE_BLOBS: {p: decided[p]["blob"] for p in paths},
                  "decided": len(decided),
                  "from": {"records": decided[last]["records"], "at": decided[last]["at"]},
                  "sources": [{"path": p, "records": decided[p]["records"], "at": decided[p]["at"],
                               "note_sha256": decided[p]["note_sha256"]} for p in paths]})
    env.say(f"test-change-reuse: {len(paths)} file(s) a person allowed before the rollback are allowed again "
            f"({', '.join(paths[:3])}{' …' if len(paths) > 3 else ''})")
    return True


def _hand_to_human(env, reason=None, note=None, recommendation=None, leader_failed=None, detail=None):
    env.log_events(statemachine.to_human(env.state, env.stage, now=env.units.now(), reason=reason, note=note,
                                         recommendation=recommendation, leader_failed=leader_failed, detail=detail))
    env.save()


def _keep_for_leader(env, note, detail=None, reset_at=None):
    """D12 / D24: the stop stays needs_leader (infra, a fact the input needs) — the engine exits
    (code 11) and resume calls the leader again. Stage ≥ 4: `detail` / `reset_at` say why (H8)."""
    env.state["stop"]["note"] = note[:1000]
    env.state["stop"].update(statemachine.infra_fields(env.stage, detail, reset_at))
    env.log(codes.LogEvent.WARNING.value, step=env.state["stop"].get("step"), note=note[:1000])
    env.save()
    return "exit"


def _record_call(env, kind, situation, res, sessions, cost, counted):
    if not sessions:
        raise statemachine.StateError("a called leader result names no session folder (D13)")
    entry = {"kind": kind, "k": sessions[0], "sessions": list(sessions), "situation": situation,
             "step": res.step if res else None, "answer": res.answer if res else None,
             "reason": res.reason if res else None, "cost_usd": cost, "counted": counted,
             "failed": (res.failed or {}).get("code") if res else None}
    env.state.setdefault("leader_calls", []).append(entry)
    totals = env.state.setdefault("totals", {})
    if counted:
        totals["leader_calls"] = totals.get("leader_calls", 0) + 1
    if kind == CHECK:
        totals["attempts"] = totals.get("attempts", 0) + len(sessions)
    return entry


REANALYZE_REASON = "analysis-not-stage-3"


def _stage3_analysis_problem(env):
    """Why the committed analysis.md does not parse as a stage-3 analysis (e.g. no `safety_net` field:
    written by a stage-2 engine), or None."""
    try:
        _analysis(env, gitops.head(env.ctx))
    except acparse.AcError as e:
        return str(e)[:500]
    return None


def _reanalyze(env, step_id, why):
    """Coordinator decision Z6 (fail-closed): a plan-gate whose analysis is not a stage-3 analysis sends the
    start procedure back to analyze - no leader call, no template choice on a type the engine cannot read.
    Once per Issue; a second time the human decides (the stop goes to needs_human)."""
    if any(l.get("event") == codes.LogEvent.BACK_TO.value and (l.get("data") or {}).get("reason") == REANALYZE_REASON
           for l in store.read_log(env.paths)):
        _hand_to_human(env, note=f"the analysis is still not a stage-3 analysis: {why}"[:1000])
        return None
    target = _start_step_ids(env.stage)[0]
    env.log_events(statemachine.back_to(env.state, env.proc, target, cause=step_id,
                                        data={"reason": REANALYZE_REASON, "note": why}))
    env.state["stop"] = None
    env.log(codes.LogEvent.WARNING.value, step=step_id, note=f"plan-gate: analysis.md is not a stage-3 analysis "
                                                             f"({why}) - back to {target} (Z6)"[:1000])
    env.save()
    return None


def _d9_note(stop, res, req):
    """The note of a D9 stop (no leader call). Readiness E4: when the bug guard took `plan` away, say so.
    1.0.4 (audit C): every other D9 note names the narrowing rules too (a human sent a risk-high plan-gate saw
    only "only escalate is left" and not why)."""
    narrowed = list(getattr(getattr(res, "allowed", None), "narrowed", None) or ())
    why = " Narrowed for the leader: " + ", ".join(f"{r} ({', '.join(a) or '-'})" for r, a in narrowed)
    bug = getattr(req, "bug_issue", None)
    if bug and any(r == codes.NarrowReason.BUG_WITHOUT_REPRO.value for r, _ in narrowed):
        return bug_stop_note(bug) + why
    return (stop.get("note") or "only escalate is left for the leader — no leader call (D9)") + (why if narrowed else "")


def _repro_not_red(env, situation, step_id):
    """1.2.0 D1: policy.judgment's `repro_not_red` fact — the stopped step of an on-fail-exceeded stop is a repro-red
    run whose last failure is repro-not-red (it was not red on the code before the fix, after every retry of its
    authoring step)."""
    if situation != SR.ON_FAIL_EXCEEDED.value or step_id is None or step_id not in env.proc.step_ids:
        return False
    st = env.proc.step(step_id)
    return st.kind == RUN and _is_repro_run(env, st.name) and \
        _sstate(env, step_id).get("detail") == codes.CheckFailedReason.REPRO_NOT_RED.value


def _to_human(env, situation, step_id):
    """1.2.0 D1: policy.judgment.to_human for this needs_leader stop — judgment.NO_CALL (D9), not-reproduced
    (readiness E4 rule 2) or None (the leader is called). The switches: risk-to-leader (_risk_to_leader)."""
    return judgment.to_human(situation, {"stage": env.stage, "mode": env.mode,
                                         "repro_not_red": _repro_not_red(env, situation, step_id),
                                         "switches": (judgment.RISK_TO_LEADER,) if _risk_to_leader(env) else ()})


def _is_not_reproduced(env, situation, step_id):
    """Readiness E4 rule 2: this needs_leader stop is a repro-red run that was not red twice on the code before
    the fix, after every retry of its authoring step (on-fail-exceeded, last failure repro-not-red). 1.2.0 D1:
    policy.judgment's rule (_to_human)."""
    return _to_human(env, situation, step_id) == SR.NOT_REPRODUCED.value


def _hand_not_reproduced(env, step_id, recommendation=None):
    """Rule 2: collect the facts (history.not_reproduced_facts — never a verdict), write them to the Issue's
    records (defaults.NOT_REPRODUCED_FILE) and stop not-reproduced for a human. A fact git cannot give is
    written down as not collected; the stop goes to the human either way. 1.2.0 D1: `recommendation` — the leader's,
    when it escalated this stop with risk-to-leader in effect (_relabel_not_reproduced)."""
    note = _not_reproduced_facts(env, step_id)[1]
    _hand_to_human(env, reason=SR.NOT_REPRODUCED.value, note=note, recommendation=recommendation)


def _not_reproduced_facts(env, step_id):
    """(the facts file's text or None, the stop note) of rule 2 — written to defaults.NOT_REPRODUCED_FILE."""
    n = _sstate(env, step_id).get("latest_attempt")
    try:
        run = store.read_facts(env.paths, step_id, n).get("run") if n else None
    except (FileNotFoundError, store.CorruptFile, store.FormatMismatch):
        run = None
    issue = env.issue_data or {}
    try:
        head = gitops.head(env.ctx)
        docs = []
        for name in ("diagnosis.md", "analysis.md"):
            text = _blob_text(env.ctx, head, f"{_specs(env.issue)}/{name}")
            if text:
                docs.append((name, text))
        facts = history.not_reproduced_facts(
            env.ctx, base_sha=env.ctx.base_sha, head_sha=head, run=run, attempt=n,
            issue_created=issue.get("createdAt"), documents=docs, issue_body=issue.get("body"))
        hint = f"`{defaults.NOT_REPRODUCED_FILE}` in the Issue's engine records"
        md = history.not_reproduced_md(facts, env.issue)
        history.write_text(os.path.join(env.paths.issue_dir, defaults.NOT_REPRODUCED_FILE), md, store._root(env.paths))
        return md, history.not_reproduced_note(facts, hint)
    except (gitops.GitError, history.HistoryError) as e:
        return None, (f"{codes.CheckFailedReason.REPRO_NOT_RED.value} after every reproduce retry — the engine does "
                      f"not conclude \"already fixed\". The facts could not be collected: {e}"[:1000])


def _risk_to_leader(env):
    """1.2.0 D1 (plan-e-3 §2.2 ③-d): the base commit's settings put `features.risk-to-leader` in effect (with
    features.disclosure on) and the engine runs stage 3+: policy.judgment gets the switch (_to_human, the leader's
    allowed answers) — a not-reproduced repro-red run goes to the leader at on-fail-exceeded with the facts in its
    failure summary (_stop_failure_summary), a leader's escalate of it is the human's not-reproduced stop again
    (_relabel_not_reproduced), and a leader plan that takes a bug Issue onto a template without repro-red is not
    refused (_bug_plan_refusal — the disclosure shows fix-without-repro). Off (the default): nothing of D1 happens."""
    return env.stage >= 3 and featuresmod.enabled(env.config, judgment.RISK_TO_LEADER)


def _not_reproduced_to_leader(env, situation, step_id):
    """1.2.0 D1: this on-fail-exceeded stop is one rule 2 would hand to a human, and risk-to-leader sends it to the
    leader instead."""
    return _risk_to_leader(env) and _repro_not_red(env, situation, step_id) and \
        judgment.to_human(situation, {"stage": env.stage, "mode": env.mode, "repro_not_red": True}) == \
        SR.NOT_REPRODUCED.value


NOT_REPRODUCED_LEADER = (
    "Not reproduced — this repository has risk-to-leader on, so you judge this stop (readiness E4 rule 2 used to "
    "hand it to a human). The facts below are the engine's, with no verdict. You may not conclude that the bug is "
    "already fixed: `rerun` the reproduce step (or diagnose) with a concrete other way to reproduce it, `replan` when "
    "the Issue is not a bug at all, or `escalate` (`needs-human-decision`) with a `recommendation` — the human then "
    "gets the not-reproduced answers, close-as-decided included.")


def _relabel_not_reproduced(env, step_id, recommendation):
    """1.2.0 D1: the leader escalated a not-reproduced stop it got with risk-to-leader — the human's stop is the
    not-reproduced one of rule 2 (its answers: rerun, close-as-decided, escalate), with the leader's recommendation.
    The stop is needs_human already (lifecycle); it is turned back into a needs_leader stop record and handed again
    with the reason (statemachine.to_human — one log line)."""
    stop = env.state.get("stop") or {}
    s = _sstate(env, step_id) if step_id else None
    if stop.get("status") != codes.StepStatus.NEEDS_HUMAN.value:
        return
    stop["status"] = codes.StepStatus.NEEDS_LEADER.value
    if s is not None and s.get("status") == codes.StepStatus.NEEDS_HUMAN.value:
        s["status"] = codes.StepStatus.NEEDS_LEADER.value
    _hand_not_reproduced(env, step_id, recommendation=recommendation)


def _limit_reached(env):
    """1.2.0 L2 (features.leader-limits, plan-4-5 §3.2): the needs_leader stop becomes limit-reached — the leader's
    last judgment on the cap (once-more / split / escalate) — once per cap and round: an on-fail-exceeded whose step
    already had the leader's rerun in this counter round (on_fail_extra used = the on-fail-rerun cap; after a
    once-more it is past it and the stop stays on-fail-exceeded, rerun narrowed as before), a step-add-limit while no
    catalog-adds limit-reached was made in this counter round. True when it turned the stop."""
    stop = env.state["stop"]
    cap = codes.LIMIT_REACHED_FROM.get(stop["reason"])
    if cap is None or stop.get("status") != codes.StepStatus.NEEDS_LEADER.value:
        return False
    if stop["reason"] == SR.ON_FAIL_EXCEEDED.value:
        step_id = stop.get("step")
        if step_id is None or step_id not in env.proc.step_ids or env.proc.step(step_id).on_fail is None:
            return False
        used = statemachine.on_fail_extra_used(_sstate(env, step_id))
        if used != limitsmod.value(cap):
            return False
    else:
        if statemachine.counter_used(env.state, "limit_catalog_adds"):
            return False
        used = statemachine.round_used(env.state, "catalog_adds")
    env.log_events(statemachine.limit_reached(env.state, cap, used, limitsmod.value(cap)))
    env.save()
    return True


def _once_more_adds(env):
    """1.2.0 L2: a limit-reached `once-more` at the catalog-adds cap — the waiting requests of step-add-limit are
    decided again with the cap raised by their number (their pending rows give way to the new ends)."""
    wait = lifecycle.pending_requests(env.state, SR.STEP_ADD_LIMIT.value)
    if not wait:
        return
    env.state["requests"] = [q for q in env.state.get("requests") or () if q not in wait]
    _apply_requests(env, env.proc.step(wait[0]["from_step"]), wait[0]["from_attempt"],
                    [{k: q[k] for k in ("op", "step", "trigger", "note")} for q in wait], extra=len(wait))
    env.save()


PREREQUISITE_SWITCH = "prerequisite-wait"
PREREQUISITE_MERGED = "prerequisite-merged"
"""1.5.7 P5: the back-to reason of the analyze the engine starts again once every prerequisite is merged."""


def _prerequisite_wait_on(env):
    """1.5.7 P5: features.prerequisite-wait is in effect — stage 4+ and the base commit's settings."""
    return env.stage >= codes.STAGE4 and featuresmod.enabled(env.config, PREREQUISITE_SWITCH)


def _prerequisites_named(env):
    """1.5.7 P5: the prerequisites a prerequisite-wait stop would wait for — the `#N` the committed analysis writes after
    `prerequisite: open` (acparse.prerequisite_numbers), else the Issue body's first dependency line (`Depends on:` /
    `선행:`, epicgraph.depends_of). [] when the analysis does not parse, does not say `prerequisite: open`, names
    nothing, or names more than codes.PREREQUISITE_WAIT_MAX (the plan gate of before)."""
    try:
        head = gitops.head(env.ctx)
        analysis = _analysis(env, head)
        text = _blob_text(env.ctx, head, f"{_specs(env.issue)}/analysis.md")
    except (acparse.AcError, gitops.GitError, gitops.UnsafePath):
        return []
    if not analysis.get("prerequisite_open"):
        return []
    got = acparse.prerequisite_numbers(text, own=env.issue) or \
        epicgraph.depends_of((env.issue_data or {}).get("body"), issue=env.issue)
    return got if len(got) <= codes.PREREQUISITE_WAIT_MAX else []


def _prerequisite_states(env, numbers):
    """{N: codes.PrerequisiteState value} of every number (github.prerequisite_state, one read each), or None when
    GitHub did not answer one (the caller does what it did before: no wait, or the wait goes on)."""
    out = {}
    for n in numbers:
        try:
            out[n] = env.units.github.prerequisite_state(env.gh, n)
        except (github.GhError, outbound.ScanError, ValueError) as e:
            env.log(codes.LogEvent.WARNING.value, note=f"prerequisite #{n} not read: {e}"[:500])
            return None
    return out


def _prerequisite_list(numbers):
    return ", ".join(f"#{n}" for n in numbers)


def _park_on_prerequisites(env, step_id):
    """1.5.7 P5 (features.prerequisite-wait): the plan gate of an analysis that says `prerequisite: open` and names its
    prerequisites (_prerequisites_named), at least one of them open on GitHub and none closed without merge or missing,
    stops prerequisite-wait (needs_human by the step-state convention, codes.WAITING_STOPS: nobody is asked, no leader
    call) with `stop.prerequisites` = the open ones. True when it stopped; False = the plan gate of before (no number,
    GitHub did not answer, every one merged already — the analysis is out of date and the leader sees that —, or one
    dropped / missing: a person's call, as before)."""
    numbers = _prerequisites_named(env)
    if not numbers:
        return False
    states = _prerequisite_states(env, numbers)
    P = codes.PrerequisiteState
    if states is None or any(s in (P.DROPPED.value, P.MISSING.value) for s in states.values()):
        return False
    waiting = [n for n in numbers if states[n] == P.OPEN.value]
    if not waiting:
        return False
    note = (f"waiting for the prerequisite(s) {_prerequisite_list(waiting)} to be merged — nobody is asked; the "
            "engine starts analyze again once every one is (a resume without an answer, the sprint run and the flow "
            "look); one closed without merge goes to a person")
    events = statemachine.to_human(env.state, env.stage, now=env.units.now(), reason=SR.PREREQUISITE_WAIT.value,
                                   note=note)
    for ev, fields in events:
        if ev == codes.LogEvent.STOP.value:
            fields["data"] = dict(fields.get("data") or {}, prerequisites=waiting)
    env.state["stop"]["prerequisites"] = waiting
    env.state["stop"]["checked_at"] = store.now_ts(env.units.now())
    env.log_events(events)
    env.save()
    env.say(f"plan gate: waiting for {_prerequisite_list(waiting)} (prerequisite-wait)")
    return True


def _look_at_prerequisites(env):
    """1.5.7 P5: a run without an answer at a prerequisite-wait stop (resume; the sprint run and the flow continue an
    item this way — memberrun.continue_argv) reads every prerequisite again:
      - every one done (merged / closed as completed) → analyze again: back to it (back_to reason
        PREREQUISITE_MERGED), the stop cleared, one leader-decision.md entry saying so, and the base branch merged in
        as on a person's rerun of analyze (_merge_base_for_analyze) — the loop goes on;
      - one dropped (closed without merge) or missing → the plan gate is a person's, as before the switch: a
        needs_human plan-gate stop (its own comment and the guild:needs-human label);
      - else (still open, or GitHub did not answer) → the stop stays; `checked_at` is the time of this look.
    Whatever the switch says now: a stop that waits is never left without a way on."""
    stop = env.state["stop"]
    numbers = [n for n in stop.get("prerequisites") or () if isinstance(n, int) and not isinstance(n, bool)]
    states = _prerequisite_states(env, numbers) if numbers else {}
    P = codes.PrerequisiteState
    if states is None:
        env.say(f"prerequisite-wait: GitHub did not answer — still waiting for {_prerequisite_list(numbers)}")
        return
    stop["checked_at"] = store.now_ts(env.units.now())
    gone = [n for n in numbers if states[n] in (P.DROPPED.value, P.MISSING.value)]
    if gone:
        what = ", ".join(f"#{n} ({states[n]})" for n in gone)
        rec = statemachine.stop_record(env.state, stop.get("step"), SR.PLAN_GATE.value, env.stage, env.units.now(),
                                       note=f"the prerequisite {what} was closed without being merged — the plan "
                                            "gate is a person's decision"[:1000])
        rec.update(status=codes.StepStatus.NEEDS_HUMAN.value, recommendation=None, leader_failed=None,
                   prerequisites=numbers)
        env.state["stop"] = rec
        env.log(codes.LogEvent.STOP.value, step=rec["step"], attempt=rec["attempt"], to=rec["status"],
                code=rec["reason"], note=rec["note"], data={"prerequisites": numbers, "dropped": gone})
        env.save()
        return
    still = [n for n in numbers if states[n] == P.OPEN.value]
    if still:
        env.save()
        env.say(f"prerequisite-wait: {_prerequisite_list(still)} still open")
        return
    target = defaults.PLAN_GATE_RERUN_TARGET
    cause = stop.get("step") or target
    env.log_events(statemachine.back_to(env.state, env.proc, target, cause=cause,
                                        data={"reason": PREREQUISITE_MERGED, "prerequisites": numbers}))
    env.state["stop"] = None
    lifecycle.engine_entry(env.paths, f"**{store.now_ts()} — engine: the prerequisite(s) {_prerequisite_list(numbers)} "
                                      f"are merged** (the plan gate waited for them since {stop.get('at')}) — "
                                      f"`{target}` runs again on the base as origin has it now: the prerequisite is "
                                      "met", env.stage)
    env.save()
    env.say(f"prerequisites {_prerequisite_list(numbers)} merged — {target} again")
    _merge_base_for_analyze(env)


def prerequisite_waits(home, repo):
    """1.5.7 P5: [{issue, prerequisites, since, checked_at}] — every Issue of `repo` on this machine whose state.json
    stops prerequisite-wait, the longest waiting first (`engine.py status` lists them so a wait is not forgotten). Reads
    local records only; a state that does not read is left out."""
    owner, name = pathsmod.split_repo(repo)
    root = os.path.join(pathsmod.EnginePaths(home, repo, 1).records, owner, name)
    try:
        names = sorted(int(x) for x in os.listdir(root) if x.isdigit())
    except (FileNotFoundError, NotADirectoryError):
        return []
    out = []
    for n in names:
        try:
            st = store.load_state(pathsmod.EnginePaths(home, repo, n))
        except (store.CorruptFile, store.FormatMismatch, fsafe.UnsafePath, ValueError, OSError):
            continue
        stop = (st or {}).get("stop") or {}
        if stop.get("reason") == SR.PREREQUISITE_WAIT.value:
            out.append({"issue": n, "prerequisites": list(stop.get("prerequisites") or ()), "since": stop.get("at"),
                        "checked_at": stop.get("checked_at")})
    return sorted(out, key=lambda w: (str(w["since"] or ""), w["issue"]))


def _leader_turn(env):
    """Stage 2: the Issue stopped at needs_leader — call the leader (or do not: D9, D14, the
    absolute caps) and apply its answer through lifecycle.apply_answer(…, who=leader).

    Returns "exit" when the stop stays needs_leader (exit 11; resume calls the leader again —
    D12 infra, D24), else None (the loop goes on: answered, or the stop is now needs_human)."""
    if _leader_limits(env):
        _limit_reached(env)                         # 1.2.0 L2: a cap's last judgment takes the stop's place
    stop = env.state["stop"]
    situation, step_id = stop["reason"], stop.get("step")
    kind = CHECK if situation in CHECK_SITUATIONS else LEADER_KIND
    if situation == SR.PLAN_GATE.value and _prerequisite_wait_on(env) and _park_on_prerequisites(env, step_id):
        return None                                 # 1.5.7 P5: nobody is asked — the Issue waits for its prerequisite
    direct = _to_human(env, situation, step_id)     # 1.2.0 D1: policy.judgment
    if direct == SR.NOT_REPRODUCED.value:
        _hand_not_reproduced(env, step_id)          # readiness E4 rule 2: no leader decision, a human's
        return None
    if direct is not None:
        _hand_to_human(env, note="only escalate is left for the leader — no leader call (D9)")
        return None
    counted = situation in codes.LEADER_CALL_COUNTED
    used = (env.state.get("totals") or {}).get("leader_calls", 0) - statemachine.round_base(env.state)["leader_calls"]
    if counted and used >= _leader_calls_cap(env):
        # 1.1.6 (F5, word_app #1946): the cap limits leader SESSIONS — the human keeps the situation's own answers
        # (blocked: rerun / replan / an allowance …), not absolute-limit's escalate only. The budget and attempt caps
        # below stay absolute-limit: a human rerun would hit them again at once.
        prev = env.state["stop"].get("note")
        last = " and its last call (leader-limits)" if _leader_limits(env) else ""
        _hand_to_human(env, note=(f"{used} leader calls reached the cap {limitsmod.value('leader-calls')} (D14){last} — no "
                                  f"leader call; the {situation} stop is a human's" + (f". {prev}" if prev else ""))[:1000])
        return None
    budget.refresh(env.paths, env.state)
    cap = statemachine.exceeded_limit(env.state, {
        "attempts": defaults.total_attempts_max(len(env.proc.steps)),
        "budget_usd": defaults.ABSOLUTE_BUDGET_USD[env.mode]})
    if cap is not None:
        _hand_to_human(env, reason=SR.ABSOLUTE_LIMIT.value,
                       note=f"before the leader call at {situation}: {_usage_note(env)}")
        env.state["stop"]["cap"] = cap                  # 1.1.11: which cap (lifecycle.budget_stop_at_costless_step)
        env.save()
        return None
    if situation == SR.PLAN_GATE.value and env.stage >= 3 and procmod.is_start_only(env.proc):
        why = _stage3_analysis_problem(env)
        if why is not None:
            return _reanalyze(env, step_id, why)
    sessions, cost, res, quota = [], None, None, None
    while True:
        try:
            req, cli_version = leader_request(env, situation, kind, step_id)
        except factsmod.FactMissing as e:
            return _keep_for_leader(env, f"leader call not made — a judgment fact is missing (fact-collection): {e}",
                                    detail=FACT_COLLECTION)
        except (github.GhError, outbound.ScanError) as e:
            return _keep_for_leader(env, f"leader call not made — GitHub: {e}", detail=OP_FAILED)
        ok, key = env.units.canary_ok(env, codes.RoleClass.JUDGE.value, cli_version)
        if not ok:
            _hand_to_human(env, reason=SR.CANARY_FAILED.value, note=env.canary_note or f"no passing canary record {key}")
            return None
        env.log(codes.LogEvent.LEADER_CALL.value, step=step_id,
                data={"situation": situation, "kind": kind, "phase": "start"})
        try:
            res = env.units.leader.call(req)
        except factsmod.FactMissing as e:
            env.save()
            return _keep_for_leader(env, f"leader call not made — a judgment fact is missing (fact-collection): {e}",
                                    detail=FACT_COLLECTION)
        sessions += list(res.sessions)
        if res.cost_usd is not None:
            cost = round((cost or 0.0) + float(res.cost_usd), 6)
        env.log(codes.LogEvent.LEADER_CALL.value, step=step_id,
                data={"situation": situation, "kind": kind, "phase": "end", "k": sessions[0] if sessions else None,
                      "sessions": list(res.sessions), "answer": res.answer, "cost_usd": res.cost_usd,
                      "failed": (res.failed or {}).get("code"), "stop": res.stop,
                      "format_retry": max(0, res.attempts - 1)})
        if res.quota_reset_at is not None:
            wait = max(0.0, float(res.quota_reset_at) - float(env.units.now()))
            if wait <= defaults.INFRA_WAIT_MAX_S:
                env.log(codes.LogEvent.WAIT.value, step=step_id, code=codes.FailureCode.INFRA.value,
                        data={"wait_s": wait, "reset_at": res.quota_reset_at, "leader": True})
                env.save()
                env.say(f"leader quota wait {wait:.0f}s")
                env.units.sleep(wait)
                continue
            res, quota = None, res.quota_reset_at
        break
    if sessions:
        _record_call(env, kind, situation, res if res is not None and res.called else None, sessions, cost, counted)
    if res is None:
        return _keep_for_leader(env, "leader quota stop past the wait limit — resume calls the leader again",
                                detail=codes.InfraReason.QUOTA.value, reset_at=quota)
    if not res.called:
        _hand_to_human(env, note=_d9_note(stop, res, req))
        return None
    if res.stop is not None:
        if res.stop == SR.INFRA_STOP.value:
            return _keep_for_leader(env, "the leader session stopped on infra — resume calls the leader again",
                                    **(getattr(res, "infra", None) or {}))
        _hand_to_human(env, reason=res.stop)
        return None
    if res.failed is not None:
        _hand_to_human(env, leader_failed={"code": res.failed["code"], "detail": res.failed.get("detail")})
        return None
    return _apply_leader_answer(env, situation, res)


def _manual_acs_unreferenced(env, res):
    """AC ids an approve marks `manual` that manual-test-checklist.md (the qa output at HEAD)
    does not reference — the acparse document-level reference parser (§7.1 ac-coverage level)."""
    manual = sorted({v.get("ac") for v in res.extra.get("ac_verdicts") or ()
                     if v.get("status") == codes.AcVerdict.MANUAL.value})
    if not manual:
        return []
    text = _qa_checklist(env, gitops.head(env.ctx))
    try:
        refs = acparse.parse_test_case_refs(text) if text is not None else set()
    except acparse.AcError:
        refs = set()
    refs = set(refs) | outside_check_acs(env.state)          # 1.0.4 (D1): listed in the PR with its command
    return [a for a in manual if a not in refs]


def _deferred_rows(env, res):
    """E30: the rows of a leader's `defer` with the text the engine numbered (that call's
    leader-input.json). Never every row, never one twice, never an unknown one - AnswerRefused."""
    rows = ((res.input or {}).get("defer") or {}).get("requirement_rows") or []
    text = {r["row"]: r["requirement"] for r in rows}
    ids = list(res.extra["defer"])
    if len(set(ids)) != len(ids) or any(i not in text for i in ids) or len(ids) >= len(text):
        raise lifecycle.AnswerRefused(f"defer {ids} of the rows {sorted(text)}: an unknown row, one twice, or every row")
    return [{"row": i, "text": text[i]} for i in ids]


def _answer_fields(env, situation, res, log_data):
    """Stage 3: the situation fields of a checked leader answer as apply_answer arguments (and
    their `answer` log data). AnswerRefused when a field the answer needs is missing."""
    out = {}
    if env.stage < 3:
        return out
    if res.answer == codes.LeaderAnswer.PLAN.value:
        out["plan"] = res.extra.get("plan")
        if not isinstance(out["plan"], dict) or not out["plan"].get("template"):
            raise lifecycle.AnswerRefused("a plan answer without its plan object")
    if res.answer == codes.LeaderAnswer.SKIP.value:
        out["skip_step"] = res.extra.get("skip_step")
    if situation == SR.PR_REVIEW.value:
        log_data["reviews"] = [{"id": r.get("id"), "effect": r.get("effect")} for r in res.extra.get("reviews") or ()]
        if res.answer == codes.LeaderAnswer.CONTINUE.value and any(
                r["effect"] == codes.ReviewEffect.CHANGE_REQUEST.value for r in log_data["reviews"]):
            raise lifecycle.AnswerRefused("continue although a review requests a change (E31)")
    if res.extra.get("defer"):
        out["defer"] = _deferred_rows(env, res)
    if res.extra.get("session") is not None:
        out["session"] = log_data["session"] = dict(res.extra["session"])
    if res.extra.get("allow_test_changes"):                 # 1.1.3 (jli #274)
        out["leader_test_changes"] = [dict(g) for g in res.extra["allow_test_changes"]]
        log_data["allow_test_changes"] = [{"path": g.get("path"), "basis": g.get("basis"), "ac": g.get("ac")}
                                          for g in res.extra["allow_test_changes"]]
    return out


def _record_fix_verdicts(env, res):
    """E18: the leader's verdict on every included fix → state.included_fixes. Engine side again
    (fail-closed): an approve that does not keep every F is no approval. False = handed to a human."""
    items = env.state.get("included_fixes") or []
    got = {v.get("id"): v.get("verdict") for v in res.extra.get("included_fixes") or ()}
    if res.answer == codes.LeaderAnswer.APPROVE.value:
        keep = codes.FixVerdict.KEEP.value
        missing = [f["id"] for f in items if f["id"] not in got]
        refused = [f["id"] for f in items if got.get(f["id"], keep) != keep]
        if missing or refused:
            R = codes.LeaderFormatReason
            detail = R.FIXES_NOT_COVERING.value if missing else R.APPROVE_WITH_OUT_OF_SCOPE.value
            _hand_to_human(env, note=f"approve refused: included fix(es) {missing or refused} not judged `keep` (E18)",
                           leader_failed={"code": codes.FailureCode.OUTPUT_FORMAT.value, "detail": detail})
            return False
    for f in items:
        if got.get(f["id"]) in codes.FixVerdict.values():
            f["verdict"] = got[f["id"]]
    # coordinator decision Z5: a fix judged out-of-scope is undone by the rerun and leaves the Issue's
    # included fixes - the next done-gate does not judge it again (its F number is never reused)
    out = [f for f in items if f["verdict"] == codes.FixVerdict.OUT_OF_SCOPE.value]
    if out:
        env.state["included_fixes"] = [f for f in items if f not in out]
        env.log(codes.LogEvent.DISCOVERY.value, who="leader", data={"excluded": [dict(f) for f in out]})
    return True


def _excluded_fixes(env):
    """The included fixes a done-gate put out of scope (Z5) - from their `discovery` log lines."""
    return [f for l in store.read_log(env.paths) if l.get("event") == codes.LogEvent.DISCOVERY.value
            for f in (l.get("data") or {}).get("excluded") or ()]


def _apply_leader_answer(env, situation, res):
    """One checked leader answer → lifecycle.apply_answer(…, who=leader), then the answer's engine work."""
    log_data = {}
    if situation == SR.DONE_GATE.value and res.answer == codes.LeaderAnswer.APPROVE.value:
        missing = _manual_acs_unreferenced(env, res)
        if missing:
            # D6, engine side again (fail-closed): a `manual` AC the checklist does not name
            # is not an approval, whatever the leader session's own check said.
            _hand_to_human(env, note=f"approve refused: manual AC(s) {missing} not referenced by "
                                     "manual-test-checklist.md (D6)",
                           leader_failed={"code": codes.FailureCode.OUTPUT_FORMAT.value,
                                          "detail": codes.LeaderFormatReason.MANUAL_NOT_IN_CHECKLIST.value})
            return None
        unreasoned = leadermod.manual_reason_problems(res.extra.get("ac_verdicts")) if env.stage >= 3 else []
        if unreasoned:
            # E5, engine side again (fail-closed): a `manual` AC without why_not_automated is not an approval.
            _hand_to_human(env, note=f"approve refused: why_not_automated of AC(s) {unreasoned} is not set exactly "
                                     "for the manual verdicts (E5)",
                           leader_failed={"code": codes.FailureCode.OUTPUT_FORMAT.value,
                                          "detail": codes.LeaderFormatReason.MANUAL_REASON_MISMATCH.value})
            return None
    if situation == SR.DONE_GATE.value and env.stage >= 3 and not _record_fix_verdicts(env, res):
        return None
    if situation == SR.PLAN_GATE.value and res.answer == codes.LeaderAnswer.PLAN.value:
        try:
            refused = _bug_plan_refusal(env, res.extra.get("plan"))
        except factsmod.FactMissing as e:
            refused = f"{codes.NarrowReason.BUG_WITHOUT_REPRO.value}: the bug facts could not be collected ({e})"
        if refused:
            # readiness E4 rule 1 (#1910): the plan is not taken — a human decides (the plan-gate row is theirs);
            # what the leader wanted stays visible as its recommendation
            env.log(codes.LogEvent.WARNING.value, step=env.state["stop"].get("step"), note=refused[:1000])
            template = (res.extra.get("plan") or {}).get("template")
            _hand_to_human(env, note=refused, recommendation={
                "answer": res.answer, "step": None, "note": f"template {template}: {res.note or ''}".strip(),
                "reason": res.reason or codes.LeaderReason.OTHER.value})
            return None
    if situation == SR.NEW_COMMENT.value:
        log_data["effects"] = [{"id": c.get("id"), "effect": c.get("effect")}
                               for c in res.extra.get("comments") or ()]
    if res.recommendation:
        # U19 (collect.py): "did the human follow the recommendation" reads the leader's answer line
        log_data["recommendation"] = {"answer": res.recommendation.get("answer"),
                                      "step": res.recommendation.get("step")}
    close_reason = None
    if res.answer == codes.LeaderAnswer.CLOSE_AS_DECIDED.value:
        close_reason = (res.extra.get("close") or {}).get("reason")
        if close_reason not in codes.CloseReason.values():
            _hand_to_human(env, note="leader close-as-decided without a close reason",
                           leader_failed={"code": codes.FailureCode.OUTPUT_FORMAT.value,
                                          "detail": codes.LeaderFormatReason.CLOSE_MISMATCH.value})
            return None
    stopped_at = env.state["stop"].get("step")
    limit = env.state["stop"].get("limit")                              # 1.2.0 L2: limit-reached
    relabel = res.answer == codes.LeaderAnswer.ESCALATE.value and \
        _not_reproduced_to_leader(env, situation, stopped_at)           # 1.2.0 D1
    try:
        action = apply_answer(env, res.answer, step=res.step, reason=res.reason, note=res.note,
                              who=lifecycle.LEADER, recommendation=res.recommendation, log_data=log_data,
                              close_reason=close_reason, **_answer_fields(env, situation, res, log_data))
    except lifecycle.AnswerRefused as e:
        # A checked answer the engine still cannot apply: the leader failed (D12), fail-closed.
        _hand_to_human(env, note=f"leader answer {res.answer!r} refused: {e}"[:1000],
                       leader_failed={"code": codes.FailureCode.OUTPUT_FORMAT.value, "detail": None})
        return None
    if relabel:
        _relabel_not_reproduced(env, stopped_at, env.state["stop"].get("recommendation"))
    if limit and res.answer == codes.LeaderAnswer.ONCE_MORE.value and \
            limit["cap"] == codes.LIMIT_REACHED_FROM[SR.STEP_ADD_LIMIT.value]:
        _once_more_adds(env)
    env.save()
    env.say(f"leader answer {res.answer}" + (f" {res.step}" if res.step else "") + f" ({res.reason})")
    return _after_answer(env, situation, res, action)


def _after_answer(env, situation, res, action):
    """The engine work an applied answer needs beyond lifecycle (V4 plan, V5 close). None = go on."""
    return None


def _canary_preflight(env):
    """K8-1 (stage 3): the canary records the rest of the procedure needs, before anything is paid for.

    Only when a step runs next: a stopped or finished Issue pays nothing, and a leader turn checks
    the judge key itself. A start-only procedure still gets its developer step, so both classes.
    A failure is the usual canary-failed stop, at the step about to start."""
    if env.stage < 3 or env.state.get("stop"):
        return
    nxt = statemachine.next_runnable(env.state, env.proc)
    if nxt is None:
        return
    status = _statuses(env)
    left = [s for s in env.proc.steps if status[s.id] not in (DONE, codes.StepStatus.SKIPPED.value)]
    need = {s.role_class for s in left if s.kind == ROLE}
    need |= {codes.RoleClass.JUDGE.value for s in left if s.kind == CHECK}
    if procmod.is_start_only(env.proc):
        need |= set(codes.RoleClass.values())
    if not need:
        return
    version = env.units.session.cli_version("claude", env.environ)
    for rc in sorted(need):
        ok, key = env.units.canary_ok(env, rc, version)
        if not ok:
            issue_stop(env, SR.CANARY_FAILED.value, nxt, note=env.canary_note or f"no passing canary record {key}")
            return


def _loop(env):
    while True:
        stop = env.state.get("stop")
        if stop:
            if stop["status"] == codes.StepStatus.NEEDS_LEADER.value and env.stage >= 2:
                if _leader_turn(env) == "exit":
                    return _stopped(env)
                after = env.state.get("stop")
                if after and after["status"] == codes.StepStatus.NEEDS_LEADER.value and after.get("at") == stop["at"]:
                    return _stopped(env)        # never spin on a stop the turn did not settle
                continue
            return _stopped(env)
        if _pending_stop(env):
            continue
        nxt = statemachine.next_runnable(env.state, env.proc)
        if nxt is None and not env.state.get("closed") and procmod.is_start_only(env.proc):
            # 1.1.6 (path audit F14): the plan answer was saved but its template never attached (a crash or a git
            # failure between the answer and the revision commit) — never "all steps done" without the work
            plan = defaults.REPLAN_TARGET if defaults.REPLAN_TARGET in env.proc.step_ids else None
            env.log_events(statemachine.engine_error(
                env.state, plan, env.stage, now=env.units.now(),
                note="the plan was answered but no template is attached (only the start steps are in the procedure) "
                     "— rerun the plan gate (`resume --answer rerun`)").events)
            env.save()
            return _stopped(env)
        if nxt is None:
            env.say("closed as decided" if env.state.get("closed") else "all steps done")
            try:
                if env.state.get("closed"):
                    # D18 5: the last summary update only (no stage label on a closed Issue)
                    cid = github.upsert_summary(env.gh, env.issue, env.gstate.get("summary_comment_id"),
                                                _summary_body(env), known=_known_comments(env))
                    if env.gstate.get("summary_comment_id") != cid:
                        env.gstate["summary_comment_id"] = cid
                        _engine_comment(env, cid)
                else:
                    _publish(env, env.proc.step_ids[-1])
            except (github.GhError, outbound.ScanError, outbound.SecretDetected) as e:
                env.log(codes.LogEvent.WARNING.value, note=f"final summary not posted: {e}"[:500])
            env.save()
            return EXIT_OK
        if _pre_step(env, nxt):
            continue
        step = env.proc.step(nxt)
        if step.kind == CHECK and step.name == codes.CheckKind.DONE_GATE.value and env.stage >= 2:
            if _before_done_gate(env, nxt):
                continue
            if env.stage >= codes.STAGE4 and _mutation_proof(env, nxt):
                continue
        if step.kind == OP and step.name == codes.OpKind.CREATE_PR.value:
            _absorb_remote(env, nxt)                     # D3: then §4.4-3 judges what came with it
            if _before_done_gate(env, nxt):
                continue
        step_once(env, nxt)


# --- entry ------------------------------------------------------------------------------------



def _transient(env, exc):
    """1.5.7 E P8: the codes.TransientKind value of an uncaught exception when features.transient-infra-stop is in
    effect (the Issue's settings once read, else the switch's default), else None."""
    kind = codes.outside_transient(exc)
    if kind is None or not featuresmod.enabled(getattr(env, "config", None), codes.TRANSIENT_SWITCH):
        return None
    return kind


def _transient_stop(env, paths, exc, tb, kind):
    """1.5.7 E P8 (word_app #1918, #2515): an uncaught outside transient failure — a GitHub hiccup still there after the
    retries (at the start too), srt that did not start the command SRT_START_TRIES times, a git remote that did not
    answer — is no engine error: the log's `error` line has code `infra` (with the traceback), the Issue stops
    infra-stop / op-failed with a note that says what failed outside and that `resume` runs the step again (step
    states untouched, as an engine-error leaves them; the answers are the mechanical stop's — rerun / escalate). No
    state yet (the start failed before it): the log's refused stop line says so. The incident is infra-stop:op-failed
    @ <step>, as any other infra stop."""
    what = codes.TRANSIENT_WHAT[kind]
    note = f"{what} — {type(exc).__name__}: {exc}"[:500]
    data = dict(github.failure_data(exc) or {}, transient=kind)
    try:
        store.append_log(paths, codes.LogEvent.ERROR.value, code=codes.FailureCode.INFRA.value,
                         note=f"{type(exc).__name__}: {exc}"[:1000], data={"transient": kind, "traceback": tb[-20000:]})
    except Exception:  # noqa: BLE001 — the log itself may be the problem
        pass
    recorded = False
    if env is not None and env.state is not None:
        try:
            issue_stop(env, SR.INFRA_STOP.value, lifecycle.running_step(env.state), note=note, detail=OP_FAILED,
                       data=data)
            recorded = True
            _needs_human_label(env, True)
        except Exception:  # noqa: BLE001
            env.out.write("infra-stop could not be recorded:\n" + traceback.format_exc())
    elif env is not None:
        try:
            env.log(codes.LogEvent.STOP.value, to=codes.StepStatus.NEEDS_HUMAN.value, code=SR.INFRA_STOP.value,
                    note=note, data=dict(data, refused=True))
        except Exception:  # noqa: BLE001
            pass
    if env is not None:
        _record_incident(env, refused=None if recorded else {"reason": SR.INFRA_STOP.value, "detail": OP_FAILED,
                                                             "note": note})
    env.out.write(f"infra-stop: {note} — `resume` runs it again once that answers\n")
    return EXIT_NEEDS_HUMAN


def _engine_error(env, paths, exc):
    tb = traceback.format_exc()
    env.out.write(tb)                     # engine.log when detached
    kind = _transient(env, exc)
    if kind is not None:
        return _transient_stop(env, paths, exc, tb, kind)
    try:
        store.append_log(paths, codes.LogEvent.ERROR.value, code=codes.FailureCode.ENGINE_ERROR.value,
                         note=f"{type(exc).__name__}: {exc}"[:1000], data={"traceback": tb[-20000:]})
    except Exception:  # noqa: BLE001 — the log itself may be the problem
        pass
    if env is not None and env.state is not None:
        try:
            step = lifecycle.running_step(env.state)
            d = statemachine.engine_error(env.state, step, stage=env.stage, note=f"{type(exc).__name__}: {exc}"[:500])
            env.log_events(d.events)
            env.save()
            _needs_human_label(env, True)
        except Exception:  # noqa: BLE001
            env.out.write("engine-error stop could not be recorded:\n" + traceback.format_exc())
    if env is not None:
        stopped = (env.state or {}).get("stop") or {}
        _record_incident(env, refused=None if stopped.get("reason") == codes.StopReason.ENGINE_ERROR.value else {
            "reason": codes.StopReason.ENGINE_ERROR.value, "note": f"{type(exc).__name__}: {exc}"[:500]})
    return EXIT_NEEDS_HUMAN


class Interrupted(BaseException):
    """1.0.4 (audit B6): SIGTERM / SIGINT / SIGHUP reached the single-Issue engine. Raised from the signal handler
    in the main thread, so it unwinds through the `finally` of the running session (session.run_session) or
    repository command (runner._spawn_group): their process groups are killed (TERM, then KILL) before the engine
    exits — no claude or test process outlives it to write into the worktree a resumed engine uses."""

    def __init__(self, signum):
        super().__init__(f"signal {signum}")
        self.signum = signum


INTERRUPT_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
EXIT_SIGNAL_BASE = 128               # rc = 128 + the signal number, as a shell reports a death by signal


@contextlib.contextmanager
def _interruptible():
    """Handlers that raise Interrupted once (later signals are ignored while the cleanup runs). Main thread only;
    a signal that is ignored when the engine starts (nohup's SIGHUP) stays ignored."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    seen = []

    def handler(signum, frame):
        if seen:
            return
        seen.append(signum)
        raise Interrupted(signum)

    old = {}
    try:
        for sig in INTERRUPT_SIGNALS:
            if signal.getsignal(sig) is not signal.SIG_IGN:
                old[sig] = signal.signal(sig, handler)
        yield
    finally:
        for sig, h in old.items():
            signal.signal(sig, h)


def _interrupted(env, paths, signum):
    """B6: after the child groups are gone — the running step goes back to pending now (as a resume would after a
    crash: lifecycle.recover_crashed, counters kept, the attempt folder stays as evidence) and the log says why."""
    try:
        st = store.load_state(paths)
    except Exception:  # noqa: BLE001 — an unreadable state is the next resume's to report
        st = None
    try:
        if st is not None:
            events = lifecycle.recover_crashed(st)
            if events:
                env.state = st
                env.log_events(events)
                env.save()
        env.log(codes.LogEvent.WARNING.value,
                note=f"interrupted by signal {signum}: the running session / command process groups were stopped and "
                     "the running step is pending again — `resume` continues the Issue (audit B6)")
    except Exception:  # noqa: BLE001
        env.out.write("the interruption could not be recorded:\n" + traceback.format_exc())


def _integration_check(env, checkout):
    """1.1.0 E5: the epic's integration check with real judge sessions (epicinteg)."""
    return epicintegmod.make_check(checkout=os.path.realpath(checkout or os.getcwd()), environ=env.environ,
                                   plugin_root=env.plugin_root, config_raw=env.config.raw)


def _run_epic(env, data, answer, checkout, epic_run):
    """1.1.0 E4: the epic supervisor under the parent's Issue lock (epic.run). `epic_run` = {"sprint", "until"} of a
    sprint seat (E6) or None."""
    try:
        rec = store.load_epic(env.paths)
    except (store.CorruptFile, store.FormatMismatch) as e:
        raise Refused(f"epic.json: {e}") from None
    opts = epicmod.EpicOptions(
        repo=env.repo, parent=env.issue, mode=(rec or {}).get("mode") or env.mode, checkout=os.path.realpath(checkout or os.getcwd()),
        plugin_root=env.plugin_root, engine_home=env.paths.engine_home, environ=env.environ, out=env.out,
        stage=env.stage, gh=env.gh, issue=data, default_branch=env.default_branch or _default_branch(env),
        config=env.config, answer=answer, sprint=(epic_run or {}).get("sprint"), until=(epic_run or {}).get("until"))
    units = env.units.epic or epicmod.default_units(_integration_check(env, checkout))
    return epicmod.run(opts, units)


def _clear_run_trees(env, when):
    """1.5.9 W ③: the temporary trees (base-tree, gate-tree, overlay-tree, mutation-tree) dead runs of this
    repository's Issues left — worktrees.clear_run_trees under the Issue lock this run holds — at the run's start and
    its end, then `git worktree prune`. Never changes the run: a failure is a warning line, what it removed one."""
    ctx = getattr(env, "ctx", None)
    if ctx is None:
        return
    try:
        gone = worktreesmod.clear_run_trees(ctx, env.paths.engine_home, env.paths.repo)
    except Exception as e:  # noqa: BLE001 — a tree left over never stops or fails a run
        env.log(codes.LogEvent.WARNING.value, note=f"left-over temporary trees not cleared ({when}): "
                                                   f"{type(e).__name__}: {e}"[:500])
        return
    if gone:
        env.log(codes.LogEvent.WARNING.value,
                note=f"removed {len(gone)} temporary tree(s) a dead run left ({when}): "
                     + ", ".join(sorted({os.path.basename(g) for g in gone})),
                data={"temp_trees_removed": len(gone)})


def run_issue(repo, issue, mode, plugin_root, environ, checkout=None, units=None, stage=1, out=None,
              answer=None, start=None, epic_run=None, base_pr=None):
    """Run (or continue) one Issue until it finishes or stops. Returns the exit status code.

    Stage 4: `start` = StartOptions of a sprint member (H6; None = today's start). 1.5.11 S: `base_pr` = the pull
    request a person's `dev --base` stacks the Issue on (basepr; a new Issue — a started one must have been started
    on the same pull request, it keeps its recorded base). `answer` may carry
    "allow_test_change" (H21) or "sprint" (the tracking Issue: the sprint seat answers, H8).

    `answer` (resume) = {"answer", "step", "reason", "note"} applied under the lock before
    the loop; None = no answer (dev, or resume after a crash). Stage 3: {"pr_review": True}
    (E31) or {"dismiss": step, "note": reason} (E32) instead of an answer. `checkout` = the main
    checkout (default: the current directory) — only used when no state exists yet.
    """
    out = out or sys.stdout
    units = units or Units()
    home = pathsmod.engine_home(environ)
    paths = pathsmod.EnginePaths(home, repo, issue)
    store._root(paths)
    try:
        lock = lifecycle.acquire_lock(paths)
    except lifecycle.LockHeld as e:
        out.write((lifecycle.locked_text(paths, e.pid) if e.why == "held by a live engine" else f"locked: {e}") + "\n")
        return EXIT_LOCKED
    env = IssueEnv(paths, repo, issue, mode, plugin_root, environ, units, stage, out)
    defaults.set_limit_overlay({})              # 1.4.0 P7: no cap of another Issue's overrides (_overrides sets it)
    methodsmod.set_repo_methods([])             # 1.4.0 P8: nor its methods
    env.start = start
    env.epic_run = epic_run
    env.base_pr = base_pr
    rc = EXIT_NEEDS_HUMAN
    guard = _interruptible()
    try:
        guard.__enter__()
        for r in lock["released"]:
            env.log(codes.LogEvent.WARNING.value, note=f"released the dead lock {r['path']} (pid {r['pid']})")
        # 1.2.0 M3: the engine of THIS run (state.plugin_version is the Issue's first run's; a resume after an
        # upgrade runs the later attempts on another engine — metrics and a replay read it from here)
        env.log(codes.LogEvent.ENGINE_START.value, data={"pid": os.getpid(), "mode": mode, "answer": answer,
                                                         "plugin_version": _plugin_version(plugin_root)})
        problem = start.problem(mode, stage) if start is not None else None
        if problem is None and base_pr is not None:
            problem = _base_pr_problem(base_pr, start, epic_run, answer, stage)
        if problem:
            raise Refused(problem)
        try:
            env.state = store.load_state(paths)
        except store.FormatMismatch as e:
            raise Refused(str(e), SR.FORMAT_MISMATCH.value) from None
        except store.CorruptFile as e:
            raise Refused(f"state.json is corrupt: {e}") from None
        if env.state is None:
            if answer is not None and not epicmod.has_record(home, repo, issue):
                raise Refused("there is no engine state for this Issue to resume (run dev first)")
            try:
                _start(env, checkout or os.getcwd())
            except EpicRoute as e:              # 1.1.0 E4: the parent's lock is held — its children run now
                rc = _run_epic(env, e.data, answer, checkout, epic_run)
                return rc
        elif start is not None:
            raise Refused("a start input is for a new Issue — this one has engine state (continue it without one)")
        elif base_pr is not None and (env.state.get("base_pr") or {}).get("number") != base_pr:
            was = (env.state.get("base_pr") or {}).get("number")
            raise Refused(f"--base {base_pr}: this Issue has engine state started on "
                          + (f"pull request #{was}" if was else env.state.get("base_branch") or "the default branch")
                          + " — its base does not change in a run: continue it without --base, or /gld rollback "
                          f"{issue} and start it again")
        else:
            try:
                _reopen(env)
            except (fsafe.UnsafePath, gitops.UnsafePath) as e:
                if env.state.get("stop") is None:
                    issue_stop(env, SR.UNSAFE_PATH.value, lifecycle.running_step(env.state), note=str(e)[:500])
                rc = _stopped(env)
                return rc
            if answer is not None and answer.get("pr_review"):
                _closed_pr_guard(env)              # RB2: no review round on a PR a human closed
                action = start_pr_review(env)
                if action != "stop":
                    env.say("no new pull request review and no new commit" if action == "nothing" else action)
                    rc = EXIT_OK if action == "nothing" else _stopped(env)
                    return rc
            elif answer is not None and answer.get("dismiss"):
                dismiss(env, answer["dismiss"], answer.get("note") or "")
            elif answer is not None and answer.get("evidence"):
                attach_evidence(env, answer["evidence"])            # 1.3.0 E2: a person's run, checked
            elif answer is not None:
                # a plan's allowance is checked against the procedure the plan makes (inside apply_answer)
                planned = answer["answer"] == codes.LeaderAnswer.PLAN.value
                was = (env.state.get("stop") or {}).get("reason")
                events = _allow_test_changes(env, answer) if answer.get("allow_test_change") and not planned else []
                action = apply_answer(env, answer["answer"], step=answer.get("step"), reason=answer.get("reason"),
                                      note=answer.get("note") or "", close_reason=answer.get("close_reason"),
                                      template=answer.get("template"), adds=answer.get("add"),
                                      test_changes=answer.get("allow_test_change") if planned else None,
                                      **({"who": lifecycle.SPRINT} if answer.get("sprint") or answer.get("epic")
                                         else {}))
                env.log_events(events)
                if was == SR.HUMAN_EVIDENCE.value and env.state.get("stop") is None:
                    env.state.pop("human_evidence", None)       # 1.3.0 E2: rerun / replan ends the request
                    env.save()
                if action == "stopped":
                    rc = _stopped(env)
                    return rc
                if answer["answer"] == codes.LeaderAnswer.RERUN.value and not (answer.get("sprint") or answer.get("epic")):
                    _supersede_mutation_proof(env)
            elif (env.state.get("stop") or {}).get("reason") == SR.PREREQUISITE_WAIT.value:
                _look_at_prerequisites(env)        # 1.5.7 P5: no answer — the engine looks at the prerequisites
        if (env.state.get("stop") or {}).get("status") != codes.StepStatus.NEEDS_HUMAN.value:
            _needs_human_label(env, False)
        _sync_knowledge(env)                       # 1.3.0 K1: never changes the run
        _clear_run_trees(env, "start")             # 1.5.9 W ③: never changes the run
        _canary_preflight(env)
        rc = _loop(env)
        return rc
    except Refused as e:
        out.write(f"refused: {e}\n")
        try:
            if e.reason:
                env.log(codes.LogEvent.STOP.value, to=codes.StepStatus.NEEDS_HUMAN.value, code=e.reason,
                        note=str(e)[:1000], data={"refused": True})
            else:
                env.log(codes.LogEvent.WARNING.value, note=f"refused: {e}"[:1000], data={"refused": True})
        except Exception:  # noqa: BLE001
            pass
        rc = EXIT_REFUSED
        return rc
    except lifecycle.AnswerRefused as e:
        out.write(f"answer refused: {e}\n")
        rc = EXIT_REFUSED
        return rc
    except Interrupted as e:
        out.write(f"interrupted by signal {e.signum}: the running step's processes were stopped; `resume` continues "
                  "the Issue\n")
        rc = EXIT_SIGNAL_BASE + e.signum
        _interrupted(env, paths, e.signum)
        return rc
    except Exception as e:  # noqa: BLE001 — I14: every uncaught exception stops as engine-error (1.5.7 E P8: an outside
        if _transient(env, e) is None:              # transient one infra-stop — _engine_error says it)
            out.write(f"engine error: {type(e).__name__}: {e}\n")
        rc = _engine_error(env, paths, e)
        return rc
    finally:
        try:
            _clear_run_trees(env, "end")           # 1.5.9 W ③: under the Issue lock, before it is let go
        except (Exception, Interrupted):  # noqa: BLE001 — W6: a signal here never skips the digest, exit log, lock release
            pass
        _record_digest(env, rc)
        _record_knowledge(env, rc)                 # 1.3.0 K1: never changes the result
        try:
            env.log(codes.LogEvent.ENGINE_EXIT.value, data={"rc": rc, **_exit_head(env)})
        except Exception:  # noqa: BLE001
            pass
        lifecycle.release_lock(paths)
        guard.__exit__(None, None, None)
        defaults.set_limit_overlay({})
        methodsmod.set_repo_methods([])
