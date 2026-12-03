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
stop ENGINE_ERROR (I14).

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
  - the absolute attempt cap is procedure steps × defaults.TOTAL_ATTEMPTS_PER_STEP.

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

from . import (acparse, budget, canary, canaryrun, catalog as catalogmod, codes, defaults, digest as digestmod,
               epic as epicmod, epicgraph, epicinteg as epicintegmod, facts as factsmod,
               features as featuresmod, fsafe, ghfacts,
               github, gitops, globs, history, incidents as incidentsmod, instructions, ladder as laddermod,
               leader as leadermod, lifecycle,
               mutation as mutationmod, outbound, paths as pathsmod, prbody as prbodymod, procedure as procmod,
               render, repoconfig, results as resultsmod, reviewreuse, rules, runner as runnermod,
               session as sessionmod, statemachine, store, testchange as testchangemod)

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


def default_canary_ok(env, role_class, cli_version):
    """(ok, key): a passing canary record `<engine home>/canary/<key>.json` must exist (I9).

    The record is written by `engine.py canary` (P4, paid); without it no role session starts.
    The work-role key includes the repository's sandbox exceptions (P5 F2, canaryrun.role_key).

    Stage 3 (K8-1): a missing record makes the engine run the paid canary itself
    (canaryrun.ensure_role_canary — for any CLI version: no list of known versions since FC
    decision D). Its cost is a `canary` log line, never Issue cost. Why not ok: env.canary_note."""
    store._root(env.paths)
    home = env.paths.engine_home
    if env.stage < 3:
        key = canaryrun.role_key(cli_version, role_class, env.config.raw, environ=env.environ)
        return canaryrun.record_ok(home, key), key
    work = role_class == codes.RoleClass.WORK.value
    got = canaryrun.ensure_role_canary(
        role_class, env.environ, env.plugin_root, home, env.config.raw, cli_version, spent_before=env.canary_spent,
        user_tmp=_with_user_tmp(env, {}).get("user_tmp") if work else None, out=env.out,
        run_canary=env.units.role_canary)
    if got.ran is not None:
        cost = got.ran.get("cost_usd")
        env.canary_spent += float(cost or 0.0)
        env.log(codes.LogEvent.CANARY.value, note=got.note[:1000] or None, data={
            "key": got.key, "role_class": role_class, "cli_version": cli_version, "ok": got.ok, "cost_usd": cost,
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
        self.default_branch = None       # 1.0.4 P1: read once when the base branch is a stack (gld/<D>)
        self.canary_spent = 0.0          # K8-1: this engine's own canaries (never Issue cost)
        self.canary_note = None
        self._catalog = None
        self._templates = None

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
    start = instructions.load_start_procedure(env.stage)
    usable, unusable = {}, []
    for name in codes.STAGE3_TEMPLATES:
        try:
            raw = _load_template(ctx, base_sha, env.stage, name, env.units.procedure)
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
        if line.get("event") == codes.LogEvent.ANSWER.value and line.get("who") == lifecycle.HUMAN \
                and d.get("answer") == codes.LeaderAnswer.RERUN.value and d.get("target") == target:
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
    if env.stage < 3 or not isinstance(plan, dict):
        return None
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


def _evidence_problems(env, raw):
    """An evidence run (repro-red / safety-net-proof) runs the repository's `test` command (E6, E10): a
    template with one is unusable without that command (C's note - found at start, not as a RunnerError
    mid-Issue)."""
    names = {s.get("run") for s in raw["steps"] if s.get("run")}
    evidence = [n for n in names if n in env.commands and env.config.command(n).get("plugin") in codes.EVIDENCE_COMMANDS]
    test = "test" in env.commands and env.config.command("test").get("cmd")
    return [f"run {evidence[0]!r} needs the repository's `test` command"] if evidence and not test else []


def _role_body(ctx, base_sha, role):
    """(text, path, blob sha) of a role file from the base SHA (plugin default for plugin roles)."""
    path = instructions.role_file_path(role)
    text = _blob_text(ctx, base_sha, path)
    if text is not None:
        return text, path, _blob_sha(ctx, base_sha, path)
    if role in instructions.PLUGIN_ROLES:
        return instructions.default_role_file(role), None, None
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


def _session_choice(env, step, returns=0):
    """Stage 3 (V11): {"model", "effort", "escalation"} of a role step - layers 1, 4, 5 and the
    retry raise (units.ladder). LadderError = no such choice in this repository."""
    ladder = env.units.ladder
    base = ladder.base_choice(step, env.stage, (env.state or {}).get("model_overrides") or {})
    return ladder.raised(base, returns if ladder.raisable(step) else 0,
                         env.config.allowed_models(), env.config.allowed_efforts())


def _model_effort(step):
    keys = ([f"{step.name}/review"] if step.is_review else [f"{step.name}/{step.id}"]) + [step.name]
    for k in keys:
        if k in defaults.MODEL_EFFORT:
            return defaults.MODEL_EFFORT[k]
    raise Refused(f"no §7.9 model/effort default for role {step.name!r} (step {step.id!r})")


def _role_problems(ctx, base_sha, steps, stage=1, env=None):
    """What keeps the role steps of `steps` from running: a session budget, a §7.9 choice (stage 3:
    on the repository's ladders - units.ladder) and a role file at the base SHA."""
    problems = []
    for s in steps:
        if s.kind != ROLE:
            continue
        if _budget_key(s.name) not in defaults.session_budget_table(stage):
            problems.append(f"role {s.name!r} has no session budget (defaults.SESSION_MAX_BUDGET_USD)")
        try:
            if stage >= 3:
                _session_choice(env, s)
            else:
                _model_effort(s)
        except (Refused, laddermod.LadderError) as e:
            problems.append(str(e))
        body, path, _ = _role_body(ctx, base_sha, s.name)
        if body is None:
            problems.append(f"role file {path} is missing at the base SHA")
    return problems


def _check_roles(ctx, base_sha, proc, stage=1, env=None):
    """Every role step can run (_role_problems); from stage 2 also the leader (budget,
    model/effort, its plugin role file — D10, D11)."""
    problems = _role_problems(ctx, base_sha, proc.steps, stage, env)
    if any(s.kind == CHECK for s in proc.steps) and stage >= 2:
        role = leadermod.LEADER_ROLE
        if role not in defaults.SESSION_MAX_BUDGET_USD:
            problems.append(f"the leader has no session budget (defaults.SESSION_MAX_BUDGET_USD[{role!r}])")
        if role not in defaults.MODEL_EFFORT:
            problems.append(f"the leader has no §7.9 model/effort default ({role!r})")
        # D11: the leader's role file is the plugin's (`.claude/guild/roles/leader.md` or the
        # plugin default) once it is a plugin role; the stable `.claude/agents/leader.md` is never read.
        if role in instructions.PLUGIN_ROLES:
            body, path, _ = _role_body(ctx, base_sha, role)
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
    for role in defaults.session_budget_table(env.stage if stage3 else 1):
        if role == defaults.FORMAT_REPAIR_BUDGET_KEY:
            continue
        if stage3 and not _catalog_choices_ok(env, role):
            continue
        try:
            body, _, _ = _role_body(ctx, base_sha, role)
        except (ValueError, gitops.GitError):
            continue
        if body is not None:
            out.add(role)
    return out


def _catalog_choices_ok(env, role):
    """A layer-1 choice exists for every catalog entry of `role` (False: the role has none)."""
    entries = [e for e in env.catalog.values() if e.role == role]
    try:
        for e in entries:
            step = procmod.Step(env.units.catalog.expand(e, env.issue, e.id))
            env.units.ladder.raised(env.units.ladder.base_choice(step, env.stage, {}), 0,
                                    env.config.allowed_models(), env.config.allowed_efforts())
    except laddermod.LadderError:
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
    data = github.read_issue(env.gh, env.issue)
    if data.get("state") != "OPEN":
        raise Refused(f"the Issue is {data.get('state')!r}, not open")
    if env.stage >= codes.STAGE4:
        _closing_pr_guard(env)
        _done_label_guard(env, data)
    env.issue_data = data

    checkout = os.path.realpath(checkout)
    top = os.path.realpath(_git_plain(checkout, "rev-parse", "--show-toplevel", environ=env.environ))
    if top != checkout:
        raise Refused(f"{checkout} is not the top of a git checkout (top: {top})")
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
    if env.stage >= codes.STAGE4:
        _epic_guard(env, data)              # 1.1.0 E1: after the settings — the base commit's features.epics counts
        if getattr(env, "epic_run", None):
            raise Refused(f"--epic-run is a sprint's run of an epic, and #{env.issue} is no epic with features.epics on")
    unusable = None
    try:
        start = instructions.load_start_procedure(env.stage)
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
        **({"sprint": env.start.sprint} if env.start and env.start.sprint is not None else {}),
        **({"epic": env.start.epic} if env.start and env.start.epic is not None else {}),
        totals={"attempts": 0, "cost_usd": 0.0, "leader_calls": 0, "warnings": 0},
        stop=None, created_at=now, updated_at=now, **env.ctx.state_fields())
    if copied:
        env.state["prepared"] = _prepared_hashes(env, copied)       # 1.1.6 (F8): what _refresh_prepared compares
    env.save()
    env.log(codes.LogEvent.ISSUE_START.value,
            data=dict({"base_sha": base_sha, "base_branch": base_branch, "branch": branch, "worktree": env.ctx.work_tree,
                       "copied": copied}, **({"templates_unusable": unusable} if unusable else {})))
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
    if featuresmod.enabled(config, "epics") and parent is not None and env.state is None and env.start is None:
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


def _start_base(env, checkout, default):
    """(base branch = the PR base, base sha). A human's dev (1.0.4): the default branch as the remote has it — fetched
    from the push URL of origin into refs/remotes/origin/<default> now (as the sprint supervisor does, H6), never
    the local branch (word_app #1965 started 30 s after #2048 merged, on a local main that had not pulled it); a
    failed fetch refuses the start (fail-closed). A sprint member (stage 4, H6): the start input — the default
    branch or a member's branch, at a commit the supervisor has fetched."""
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
    gitops.verify_pins(env.ctx)
    env.config = _load_config(env.ctx, env.ctx.base_sha, env.units.repoconfig, _env_catalog(env))
    pinfo = st.get("procedure") or {}
    text = _blob_text(env.ctx, pinfo["commit"], pinfo["path"]) if pinfo.get("commit") else None
    if text is None:
        raise Refused("the engine's procedure.yaml commit is missing")
    env.proc = env.units.procedure.parse_procedure(text, commands=env.config.command_names(), stage=env.stage)
    if env.proc.revision != st["revision"] or env.proc.step_ids != [s["id"] for s in st["steps"]]:
        raise Refused("state.json does not follow the committed procedure.yaml")
    env.gh = env.units.make_gh(env.repo, env.environ, env.plugin_root)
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
    _refresh_base(env)
    if _refresh_prepared(env, "resume"):                          # 1.1.6 (F8)
        env.save()


def _base_tips(env):
    """1.0.4 P1: the refs whose commits are base, not this Issue's: the base branch (the PR base) — local and
    remote-tracking — and, for a stacked member (base gld/<D>), the default branch too (`sprint sync` merges it
    into the stacked PRs after the lower one was squashed)."""
    names = [env.base_branch] if env.base_branch else []
    if env.base_branch and env.base_branch.startswith(BRANCH_PREFIX):
        if env.default_branch is None:
            try:
                env.default_branch = _default_branch(env)
            except (Refused, github.GhError) as e:
                env.default_branch = ""
                env.log(codes.LogEvent.WARNING.value, note=f"default branch not read for the effective base: {e}"[:500])
        if env.default_branch:
            names.append(env.default_branch)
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


def _done_gate_discoveries(env):
    """The engine-numbered discoveries (D1…Dn) of the latest done-gate call — its
    in/leader-input.json `done_gate.discoveries` (the numbering lives in leader.py), or None."""
    st = next((s for s in env.proc.steps if s.kind == CHECK and s.name == codes.CheckKind.DONE_GATE.value), None)
    n = _sstate(env, st.id).get("latest_attempt") if st is not None else None
    if not n:
        return None
    try:
        raw = fsafe.read_bytes(os.path.join(env.paths.in_dir(st.id, n), codes.InFile.LEADER_INPUT.value),
                               root=store._root(env.paths), max_bytes=store.MAX_RECORD_BYTES)
        disc = (json.loads(raw.decode("utf-8")).get("done_gate") or {}).get("discoveries")
    except (FileNotFoundError, ValueError, UnicodeDecodeError, AttributeError):
        return None
    return disc if isinstance(disc, list) else None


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
                                _summary_body(env))
    if env.gstate.get("summary_comment_id") != cid:
        env.gstate["summary_comment_id"] = cid
        _engine_comment(env, cid)
        env.log(codes.LogEvent.COMMENT.value, data={"id": cid, "kind": "summary"})


def _stopped(env):
    stop = env.state["stop"]
    env.say(f"stopped: {stop['status']} — {stop['reason']} at {stop.get('step')}")
    q = lifecycle.pending_question(env.state, env.stage, lifecycle.soft_budget_answered(env.paths, env.state),
                                   env.proc)
    posted = any(l.get("event") == codes.LogEvent.COMMENT.value
                 and (l.get("data") or {}).get("stop_at") == stop.get("at") for l in store.read_log(env.paths))
    if env.gh is not None and not posted:
        rec = stop.get("recommendation")
        failed = stop.get("leader_failed")
        leader_turn = stop["status"] == codes.StepStatus.NEEDS_LEADER.value
        body = (f"**Guild (gld) stopped — {stop['status']}**\n\n- reason: `{stop['reason']}`\n"
                f"- step: `{stop.get('step') or '—'}`\n"
                + (f"- note: {stop['note']}\n" if stop.get("note") else "")
                + (f"- leader recommendation: `{rec['answer']}`" + (f" `{rec['step']}`" if rec.get("step") else "")
                   + f" (reason `{rec['reason']}`)" + (f" — {rec['note']}" if rec.get("note") else "") + "\n"
                   if rec else "")
                + (f"- the leader could not answer: `{failed['code']}`"
                   + (f" / `{failed['detail']}`" if failed.get("detail") else "") + "\n" if failed else "")
                + (f"- answers: {', '.join(q['allowed_answers']) if q else '—'}\n\n" if not leader_turn else
                   "- waiting for the leader: resume calls the leader again (no answer needed)\n\n")
                + f"Continue with `/gld resume {env.issue}` in the repository's conversation.\n")
        try:
            cid = github.post_comment(env.gh, env.issue, body, marker="needs-human")
            _engine_comment(env, cid)
            env.log(codes.LogEvent.COMMENT.value, data={"id": cid, "kind": "needs-human", "stop_at": stop.get("at")})
            _publish(env, stop.get("step") or env.proc.step_ids[0])
        except (github.GhError, outbound.ScanError, outbound.SecretDetected) as e:
            env.log(codes.LogEvent.WARNING.value, note=f"stop comment not posted: {e}")
        env.save()
    if stop["status"] == codes.StepStatus.NEEDS_HUMAN.value:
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
        digestmod.record_issue(env.paths, env.state, incident=getattr(env, "incident_slug", None))
    except Exception as e:  # noqa: BLE001 — the ledger must never become a second failure
        try:
            env.out.write(f"digest line not recorded: {type(e).__name__}: {e}\n"[:1000])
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
                       f"{d['category']} {d['code'] or d['path']} (step {d['step']})" for d in asked))[:1000])
        return True
    for situation in (SR.STEP_ADD_LIMIT.value, SR.STEP_REMOVAL_REQUEST.value):
        wait = lifecycle.pending_requests(env.state, situation)
        if wait:
            issue_stop(env, situation, wait[0]["from_step"],
                       note="requests: " + ", ".join(f"{q['op']} {q['step']} ({q['trigger']})" for q in wait),
                       data={"requests": [{"op": q["op"], "step": q["step"], "trigger": q["trigger"]} for q in wait]})
            return True
    return False


def _pre_step(env, step_id):
    """§7.4 checks at a step transition. True when the Issue stopped."""
    try:
        _publish(env, step_id)
        data = github.read_issue(env.gh, env.issue)
    except (github.GhError, outbound.ScanError) as e:
        issue_stop(env, SR.INFRA_STOP.value, step_id, note=f"GitHub: {e}"[:500], detail=OP_FAILED)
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
        reason = budget.check(env.state, env.mode, lifecycle.soft_budget_answered(env.paths, env.state))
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
    errs = env.units.procedure.check(proc, env.commands, stage=env.stage)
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
    _apply_requests(env, step, attempt, res.get("requests") or [])
    for d in res.get("discoveries") or []:
        if d.get("blocks_current_ac") is True:
            _include_discovery(env, step, attempt, d)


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
    if entry is None or entry.role not in _roles(env) or len(added) >= defaults.CATALOG_ADDS_MAX:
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


def _apply_requests(env, step, attempt, requests):
    """V6: decide every request of one finished role step (catalog.evaluate_requests), write at most
    ONE procedure revision for all of them, record every end in state.requests."""
    if not requests:
        return
    decisions, steps = env.units.catalog.evaluate_requests(
        env.catalog, env.proc, _statuses(env), step.id, requests, roles_available=_roles(env),
        adds_used=len(env.state.get("catalog_adds") or ()), added=_catalog_added(env),
        start_steps=tuple(_start_step_ids(env.stage)), limit=defaults.CATALOG_ADDS_MAX)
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


def _detect(env, category, level, code, path, step_id, attempt, note=None, item=None):
    """One irreversible change (E22) → state.irreversible.detected, once per (category, code, path).
    `item` (a role code): the role's {"where", "note", "by"}. 1.0.4: a human-decision role code is not asked when
    the role says a person does it by hand after the merge (by human-after-merge), or when a human already
    answered `continue` for the same category and the same target (_same_target) — it is approved by the
    engine with that reason and the pull request lists it as the human's work (prbody "머지 뒤 사람이 할 작업").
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
    source = "role-code" if code is not None else "path-rule"
    entry = {"category": category, "level": value, "default_level": default, "lowered": bool(lowered),
             "source": source, "code": code, "path": path, "step": step_id, "attempt": attempt}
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


def _detect_codes(env, step, attempt, items):
    """E22-2: the codes a role reported (its level = the category's, whatever the path rules say)."""
    for i in items:
        category = codes.IRREVERSIBLE_CODE_CATEGORY[i["code"]]
        _detect(env, category, env.config.irreversible_level(category), i["code"], None, step.id, attempt,
                note=f"{i.get('where') or ''}: {i.get('note') or ''}"[:1000], item=i)


def _detect_paths(env, step_id):
    """E22-1: the `irreversible` path rules on the cumulative changed files (the strictest level of the
    rules of one category); a path that is no longer changed is no longer detected."""
    if env.stage < 3:
        return
    _, changed = _changed_now(env)
    order = defaults.IRREVERSIBLE_LEVEL_ORDER
    hits = {}
    for rule in env.config.path_rules(codes.PathRuleKind.IRREVERSIBLE.value):
        level = env.config.irreversible_level(rule["category"], rule)
        for p in changed:
            key = (rule["category"], p)
            if globs.match_any(rule["globs"], p) is not None and \
                    (key not in hits or order.index(level[0]) > order.index(hits[key][0])):
                hits[key] = level
    irr = env.state.get("irreversible")
    if irr:
        irr["detected"] = [d for d in irr["detected"] if d["path"] is None or (d["category"], d["path"]) in hits]
    attempt = _sstate(env, step_id).get("latest_attempt")
    for (category, path), level in sorted(hits.items()):
        _detect(env, category, level, None, path, step_id, attempt)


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
    new_proc, events = env.units.rules.apply(env.proc, env.state, sup, commands=env.config.command_names(),
                                             stage=env.stage)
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
    changed_since = {}
    for s in env.state["steps"]:
        p = env.proc.step(s["id"])
        if not (p.is_review or p.kind == RUN) or s["status"] != codes.StepStatus.DONE.value:
            continue
        sh = s.get("start_head")
        if sh:
            changed_since[s["id"]] = sorted(set(gitops.changed_between(env.ctx, sh, head)) | set(dirty))
    reset = statemachine.reverify(env.state, env.proc, changed_since)
    for sid in reset:
        env.log(codes.LogEvent.REVERIFY.value, step=sid, note="changed after this step's start HEAD (§4.4-3)",
                data={"paths": changed_since.get(sid)})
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
                 env.config.command(s.name).get("plugin") == codes.PluginCommand.REPRO_RED.value), None)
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


def _write_in_files(env, step, attempt, head):
    names = []
    # 1.1.10 / 1.1.11: + the role's engine inputs (defaults.role_engine_inputs — never written into procedure.yaml)
    extra = [n for n in defaults.role_engine_inputs(step.name) if n not in step.engine_inputs()]
    for name in step.engine_inputs() + extra:
        if name == codes.InFile.ISSUE.value:
            text = env.issue_md or github.build_issue_md(env.gh, env.issue_data, env.gstate.get("engine_comment_ids") or [],
                                                             **_issue_md_kw(env))
        elif name == codes.InFile.LEADER_DECISION.value:
            text = lifecycle.read_leader_decision(env.paths)
        elif name == codes.InFile.FAILURE_SUMMARY.value:
            text = _failure_summary(env, step.id, attempt)
        elif name == codes.InFile.REVIEW_DIFF.value:
            text = gitops.review_diff_text(env.ctx, head)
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
        else:
            raise ValueError(f"unknown engine input {name!r}")
        store.write_in_file(env.paths, step.id, attempt, name, text)
        names.append(name)
    return names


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
    base = env.ctx.base_sha
    sources = []
    parts = []
    for path in ("CLAUDE.md", ".claude/CLAUDE.md"):
        text = _blob_text(env.ctx, base, path)
        parts.append(text)
        if text is not None:
            sources.append({"path": path, "blob": _blob_sha(env.ctx, base, path)})
    body, path, sha = _role_body(env.ctx, base, role)
    if sha is not None:
        sources.append({"path": path, "blob": sha})
    return instructions.system_prompt(parts[0], parts[1], body), sources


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


def _run_role(env, step, attempt, head, prior_head):
    """One role attempt in the P3-A call order (P3-Z decision 1): specs dir → start facts
    (requested model/effort, developer re-entry) → session → finish facts → boundary facts
    ONCE (results.add_boundary_facts: control files, ownership against the owners' recorded
    outputs, judge writes on the per-attempt change set) → judge_role (quota reset) → when
    done, the engine commit of a judge's outputs (facts.outputs read back)."""
    u = env.units
    s = _sstate(env, step.id)
    _ensure_specs_dir(env)
    in_files = _write_in_files(env, step, attempt, head)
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
    if env.stage >= 3:
        choice = _session_choice(env, step, s.get("returns", 0))
        model, effort, escalation = choice["model"], choice["effort"], choice["escalation"]
    else:
        model, effort = _model_effort(step)
    tools = list(defaults.TOOLS[step.role_class])
    max_usd = defaults.session_budget_table(env.stage)[_budget_key(step.name)]
    resume = None
    account = canary.account_tag(canary.claude_config_dir(env.environ))
    if (work and returned and s.get("session_id") and s.get("resume_count", 0) < defaults.DEVELOPER_RESUME_MAX
            and s.get("session_account") == account):     # a session another account made is not there to resume
        resume = s["session_id"]
        if env.stage >= 3:
            prev = _previous_choice(env, step.id, attempt)
            if prev is None or not env.units.ladder.may_resume(prev, {"model": model, "effort": effort}):
                resume = None                                     # E27: another model (effort) = a new session
    cli_version = u.session.cli_version("claude", env.environ)
    ok, key = u.canary_ok(env, step.role_class, cli_version)
    if not ok:
        env.plan_note = env.canary_note                       # the stop's note (step_once)
        return statemachine.Outcome("stop", stop=SR.CANARY_FAILED.value), None
    in_dir = env.paths.in_dir(step.id, attempt)
    fields = {"issue": env.issue, "attempt": attempt, "role": step.name, "role_class": step.role_class,
              "inputs": _resolved_inputs(env, step, attempt), "in_dir": in_dir, "in_files": in_files,
              "outputs": step.declared_outputs, "checks": checks, "rule_checks": rule_checks, "facts": {},
              "returned": returned, "reentry": brief_reentry}
    if step.optional_outputs:          # 1.1.8: the instruction says when to write them; the write scope has them
        fields["optional_outputs"] = list(step.optional_outputs)
    if env.stage >= codes.STAGE4 and step.role_class != codes.RoleClass.WORK.value:
        allow = testchangemod.allowances(env.state)
        if allow:          # 1.1.5 (jli #283): the judges see the applied allowances, not only leader-decision.md
            fields["test_change_allowances"] = allow
    outside = _outside_checks(env) if env.stage >= 3 else []
    instruction = instructions.build_instruction(step, fields, toolchain=_toolchain_hint(env) if work else None,
                                             stage=env.stage, **({"outside_checks": outside} if outside else {}))
    sysprompt, sources = _system_prompt(env, step.name)
    limits = _session_limits(step.name)
    brief = dict(fields)
    brief.update({"format": defaults.FORMAT, "step": step.id, "kind": ROLE, "base_sha": env.ctx.base_sha,
                  "start_head": head, "created_at": store.now_ts(), "result_kind": result_kind,
                  "instruction": instruction, "system_prompt_sources": sources,
                  "session": {"model": model, "effort": effort, "tools": tools, "max_budget_usd": max_usd,
                              "wall_clock_s": limits["wall_clock_s"], "no_output_s": limits["no_output_s"],
                              "resume": resume, "cli_version": cli_version, "canary_key": key},
                  "run": None})
    s3 = {}
    json_schema = codes.RESULT_SCHEMAS[result_kind]
    if env.stage >= 3:
        brief["session"]["escalation"] = escalation
        if any(escalation["raised"].values()) or escalation["capped"]:
            env.log(codes.LogEvent.MODEL_RAISED.value, step=step.id, attempt=attempt, data=escalation)
        s3 = {"stage": env.stage, "catalog_steps": env.units.catalog.requestable_ids(env.catalog),
              "outside_checks": [e["name"] for e in outside]}
        json_schema = u.results.result_schema(result_kind, env.stage, s3["catalog_steps"],     # E16
                                              s3["outside_checks"])
    store.write_brief(env.paths, step.id, attempt, brief)
    rpaths = render_paths(env, step.id, attempt, "role")
    if work:   # P5 F2: the developer gets the repository's sandbox exceptions (allow_write {user_tmp})
        rpaths = _with_user_tmp(env, rpaths)

    def role_input(resume_id):
        return render.RenderInput(
            kind="role", role=step.name, role_class=step.role_class, step=step.id, attempt=attempt,
            issue=env.issue, outputs=list(step.outputs), paths=rpaths,
            config=env.config.raw, model=model, effort=effort, tools=tools, max_budget_usd=max_usd,
            json_schema=json_schema, instruction=instruction,
            system_prompt=sysprompt, resume=resume_id,
            bash_timeout_ms=defaults.RUN_TIMEOUT_MIN * 60 * 1000)

    inp = role_input(resume)
    start = u.facts.start_facts(env.ctx, step.id, attempt, env.issue, ROLE)
    start["requested"] = {"model": model, "effort": effort}
    if reentry is not None:
        start["reentry"] = reentry

    def run(i):
        return u.session.run_session(i, env.paths.attempt_dir(step.id, attempt), env.environ, limits=limits,
                                     version=cli_version, **({"stage": env.stage} if env.stage >= 3 else {}))

    sres = run(inp)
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
    own = _owned_kw(env)
    u.results.add_boundary_facts(env.ctx, env.proc, env.state, step, facts, env.state["procedure"]["commit"],
                                 u.results.owner_facts(env.paths, env.state), **own)
    outcome = u.results.judge_role(env.proc, step, brief, structured, facts,
                                   quota_reset_at=getattr(sres, "quota_reset_at", None), **s3, **own)
    if outcome.status == "done" and step.is_judge and step.outputs:
        sha = u.results.commit_judge_outputs(env.ctx, env.proc, step, env.issue, facts)
        env.log(codes.LogEvent.COMMIT.value, step=step.id, attempt=attempt, data={"sha": sha, "kind": "judge-outputs"})
    return outcome, facts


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


def _owned_kw(env):
    """Stage 3 (review-q0 D2, K2): `owned=` of results.add_boundary_facts / judge_role — the files each
    work step really changed (results.owned_files), read before this attempt's facts are written."""
    return {"owned": env.units.results.owned_files(env.paths, env.proc)} if env.stage >= 3 else {}


def _facts_kw(env):
    """The stage-3 arguments of facts.finish_facts. `paths` too: without it the baseline-image reasons of
    earlier attempts are never carried over (E33 golden_history) and the attempt windows never reach back
    (1.0.4 N4) — word_app #2037 was asked the 162 reasons it had given again after every return."""
    return {"config": env.config, "stage": env.stage, "paths": env.paths} if env.stage >= 3 else {}


def _run_kw(env, step, entry):
    """Stage 3: the extra arguments of runner.run_step (interfaces.md §3.2) - the path globs, the
    evidence run's own test files (D2: the work step it goes back to, else the nearest earlier
    work step with outputs) and ac-format's arguments."""
    if env.stage < 3:
        return {}
    kw = {"stage": env.stage, "path_globs": _path_globs(env.config)}
    if entry.get("plugin") in codes.EVIDENCE_COMMANDS:
        try:
            author = env.proc.step(env.units.runner.evidence_author(env.proc, step.id))
        except runnermod.RunnerError:
            author = None                         # run_step refuses an evidence run without step_files
        kw["step_files"] = env.units.facts.step_files(env.paths, author.id, list(author.outputs)) if author else None
        replaced = factsmod.replaced_step_files(env.paths, env.proc) if kw["step_files"] else {}
        if replaced:                                                    # 1.0.5: a replaced procedure's files
            kw["step_files"] = factsmod.release_replaced(env.ctx, kw["step_files"], replaced)
    if entry.get("plugin") == codes.PluginCommand.NO_PRODUCTION_CHANGE.value:
        replaced = factsmod.replaced_step_files(env.paths, env.proc)
        if replaced:
            kw["replaced_paths"] = {p: v[0] for p, v in sorted(replaced.items())}     # 1.0.5: named in the log
    if entry.get("cmd") and step.name == runnermod.TEST_COMMAND:
        spec = _repro_targeted(env, step)
        if spec is not None:
            kw["repro_check"] = spec                              # B4: the repro files alone, after the fix
    if entry.get("plugin") == codes.PluginCommand.AC_FORMAT.value:
        args = ["--stage", str(env.stage)]
        rows = [r["row"] for r in env.state.get("deferred_rows") or ()]
        if rows:
            args += ["--deferred", ",".join(rows)]                # E30: analysis.md must defer exactly these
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


REMOVAL_CHECKS = (codes.PluginCommand.SAFETY_NET_PROOF.value, codes.PluginCommand.NO_PRODUCTION_CHANGE.value)
"""1.1.4 (jli #274): the path checks of a safety net that leave out a base test file an allowance of this Issue
covers while the branch only removes lines from it (runner.run_step `allowed_test_removals`). verification-frozen
needs nothing new: it already lets an allowed file's content change (E9-2)."""


def _test_removal_allowances(env):
    """1.1.4 (jli #274): testchange.removal_allowances of this Issue's state — a `moved` allowance re-asked of the
    commit gate's --test-removals at the HEAD the check judges (no verdict = not held), so a later step that removed
    more than it moved loses it. () when nothing is allowed (the gate is not asked). 1.1.6 (F4): a human's too."""
    if not env.state.get("allowed_test_changes"):
        return ()
    grants = testchangemod.leader_grants(env.state)
    removals = {}
    if any(g["basis"] == codes.TestChangeBasis.MOVED.value for g in grants):
        try:
            removals = env.units.testchange.test_removals(env.ctx, env.plugin_root)
        except testchangemod.Refused:
            removals = {}
    return tuple(testchangemod.removal_allowances(env.state, removals))


def _repro_targeted(env, step):
    """1.0.4 (B4): the `evidence.targeted` spec of the last passed repro-red run before `step`, or None (no
    repro-red step, not passed, or it ran the whole `test` command)."""
    for s in env.proc.steps[:env.proc.index(step.id)]:
        if s.kind != RUN or env.config.command(s.name).get("plugin") != codes.PluginCommand.REPRO_RED.value:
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
    """macOS `getconf DARWIN_USER_TEMP_DIR` (realpath) — render paths.user_tmp, or None."""
    try:
        p = subprocess.run(["/usr/bin/getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True, text=True,
                           timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    v = p.stdout.strip()
    return os.path.realpath(v) if p.returncode == 0 and v and os.path.isabs(v) else None


def _with_user_tmp(env, p):
    """`paths.user_tmp` only when an allow_write exception names the token (unresolvable →
    absent → render refuses the run / developer session, fail-closed)."""
    exc = env.config.sandbox_exceptions()
    if defaults.USER_TMP_TOKEN in (exc.get("allow_write") or []):
        ut = _user_tmp()
        if ut is not None:
            p["user_tmp"] = ut
    return p


def _run_paths(env, step, attempt):
    """Run render paths (+ user_tmp, see _with_user_tmp)."""
    return _with_user_tmp(env, render_paths(env, step.id, attempt, "run"))


def _toolchain_hint(env):
    """What the work frame tells the developer about the repository's toolchain (P5 F2): the
    named shell commands (their text sets PATH / HOME the way the runs do) and the names of
    the cache / run variables the engine put into its environment."""
    raw = env.config.raw
    return {"commands": {n: e["cmd"] for n, e in (raw.get("commands") or {}).items() if e.get("cmd")},
            "env_names": sorted(set(raw.get("cache_env") or {}) | set(raw.get("run_env") or {}))}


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
    entry = env.config.command(step.name)
    brief = {"format": defaults.FORMAT, "issue": env.issue, "step": step.id, "attempt": attempt, "kind": RUN,
             "base_sha": env.ctx.base_sha, "start_head": head, "created_at": store.now_ts(),
             "role": None, "role_class": None, "result_kind": None, "instruction": None,
             "inputs": list(step.inputs), "outputs": [], "checks": [], "rule_checks": [], "facts": {},
             "returned": returned_for(env, step.id, attempt), "reentry": None, "session": None,
             "run": {"name": step.name, "cmd": entry.get("cmd"), "plugin": entry.get("plugin"),
                     "timeout_s": entry["timeout_s"]}}
    store.write_brief(env.paths, step.id, attempt, brief)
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
    sr = u.runner.run_step(
        env.ctx, env.config, env.proc, step, env.paths.attempt_dir(step.id, attempt), env.environ, srt,
        env.plugin_root, issue=env.issue, attempt=attempt, paths=paths,
        prepare_tree=lambda tree: _prepare_worktree(env, tree),
        control_check=lambda h: u.results.check_control_files(env.ctx, pcommit, env.issue, h),
        **_run_kw(env, step, entry))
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
    (no file named, an owner unknown, git or a log unreadable)."""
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
    owner = env.units.results.run_failure_owner(env.proc, step, texts, changed, owned=owned,
                                                start_steps=_start_step_ids(env.stage))
    if owner is None:
        return None
    named = env.units.results.named_files(texts, changed)
    return owner, named


def _analysis(env, head):
    rel = f"{_specs(env.issue)}/analysis.md"
    text = _blob_text(env.ctx, head, rel)
    if text is None:
        raise acparse.AcError(f"{rel} is not committed")
    if env.stage >= 3:
        return env.units.acparse.parse_analysis(text, stage=env.stage)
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
    cid = github.post_comment(env.gh, env.issue, body, marker="assumptions")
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
    state.json only."""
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
        if env.state.get("epic") is not None:
            extra["stage4"]["epic"] = env.state["epic"]                                     # 1.1.0 E4
    fn = env.units.prbody.work_log if log else env.units.prbody.build
    return fn(env.proc, env.state, _latest_facts(env), _latest_results(env), env.config,
              _qa_checklist(env, head), _analysis(env, head), **extra)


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
                              marker="done")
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
    (§9.3, fail-closed). Follow-ups past FOLLOWUPS_MAX for this Issue (a PR re-entry) are left out."""
    at = _done_gate_call(env)
    answer = None
    if at is not None:
        answer = _read_result(env, *at)
        if answer is None:
            raise factsmod.FactMissing("done-gate answer", f"runs/{at[0]}/{at[1]}/result.json is not readable")
    index = _done_gate_discoveries(env) or []
    human = answer is not None and answer.get("answer") == codes.LeaderAnswer.ESCALATE.value

    def work(ans):
        return env.units.prbody.followup_items(env.issue, env.gstate.get("pr_number"), index, ans,
                                               is_private=env.gstate.get("is_private"),
                                               deferred_rows=env.state.get("deferred_rows") or None)
    try:
        items = work(answer)
    except prbodymod.PrBodyError as e:
        if not human:
            raise factsmod.FactMissing("done-gate dispositions", str(e)[:500]) from None
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                note=f"a human approved after the leader's escalate, whose dispositions cannot be used: {e}"[:500])
        answer, items = None, work(None)
    if human and any(it.get("key", "").startswith("D") for it in items):
        env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                note="a human approved the done-gate after the leader's escalate: the leader's follow-up / duplicate "
                     "dispositions of that answer are carried out (1.1.6)")
    F = codes.DiscoveryDisposition.FOLLOWUP.value
    done = {f["key"] for f in env.state.get("followups") or ()}
    used = sum(1 for f in env.state.get("followups") or () if f["disposition"] == F and f["key"].startswith("D"))
    out = []
    for it in items:
        if it["disposition"] == F and it["key"].startswith("D") and it["key"] not in done \
                and not it.get("private_path"):
            if used >= defaults.FOLLOWUPS_MAX:
                env.log(codes.LogEvent.WARNING.value, step=step.id, attempt=attempt,
                        note=f"follow-up {it['key']} not created: {defaults.FOLLOWUPS_MAX} already for this Issue (cap)")
                continue
            used += 1
        out.append(it)
    return out, index, answer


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
    store.write_facts(env.paths, step_id, attempt, facts)
    n = len(facts.get("warnings") or ())
    if n:
        env.state["totals"]["warnings"] = env.state["totals"].get("warnings", 0) + n
        for w in facts["warnings"]:
            env.log(codes.LogEvent.WARNING.value, step=step_id, attempt=attempt, note=f"{w.get('fact')}: {w.get('note')}")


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

    def judge_owned(path):
        owner = env.proc.owner_of(path)
        return owner is not None and env.proc.step(owner).is_judge

    v = reviewreuse.decide(
        step, checks, prev_brief=brief, prev_result=_read_result(env, step.id, n), prev_status=status,
        returned=bool(env.returned.get(step.id) or s.get("return_sources")), base_sha=env.ctx.base_sha,
        in_now=in_now, in_prev=in_prev, changed=changed,
        specs_dir=defaults.SPECS_DIR.replace("{issue}", str(env.issue)) + "/", judge_owned=judge_owned,
        is_test_code=lambda p: bool(test_code) and bool(env.config.matches(codes.PathRuleKind.TEST_CODE.value, p)),
        prose=prose)
    v.data.setdefault("from_head", from_head)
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
    prior_head = env.state.get("last_head")
    attempt = store.new_attempt(env.paths, env.state, step_id)
    if env.stage >= 3 and step.kind == ROLE and step.role_class == codes.RoleClass.WORK.value:
        env.state["developer_started"] = True            # K8-3: saved before the session starts, never unset
    started = statemachine.mark_running(env.state, step_id, attempt, head)
    if rerun is not None:
        for event, fields in started:
            if event == codes.LogEvent.ATTEMPT_START.value:
                fields["data"].update(rerun_reason=rerun.reason, **({"rerun_detail": rerun.data} if rerun.data else {}))
    env.log_events(started)
    env.save()
    env.say(f"step {step_id} attempt {attempt}")
    facts = None
    F = codes.FailureCode
    env.plan_note = None
    try:
        if step.kind == ROLE:
            outcome, facts = _run_role(env, step, attempt, head, prior_head)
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
        env.log(codes.LogEvent.WARNING.value, step=step_id, attempt=attempt, note=f"outside call failed: {e}"[:1000])
        outcome = statemachine.Outcome("failed", code=F.INFRA.value, detail=codes.InfraReason.OP_FAILED.value)
    except outbound.SecretDetected as e:
        env.log(codes.LogEvent.WARNING.value, step=step_id, attempt=attempt, note=str(e)[:1000])
        outcome = statemachine.Outcome("stop", stop=SR.SECRET_DETECTED.value)
    except gitops.GitError as e:
        if step.kind != OP:
            raise
        env.log(codes.LogEvent.WARNING.value, step=step_id, attempt=attempt, note=f"git: {e}"[:1000])
        outcome = statemachine.Outcome("failed", code=F.INFRA.value, detail=codes.InfraReason.OP_FAILED.value)
    decision = statemachine.apply(env.state, env.proc, step_id, outcome, stage=env.stage, now=env.units.now())
    if decision.action == "back-to" and env.stage >= 3:
        env.units.ladder.count_return(_sstate(env, decision.target), codes.ReturnCause.ON_FAIL.value,
                                      [(step_id, attempt)])
    if decision.action == "stop" and env.plan_note:
        env.state["stop"]["note"] = env.plan_note
    status = _sstate(env, step_id)["status"]
    _record_facts(env, step_id, attempt, facts, outcome, status)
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
    if step_id and n:
        try:
            out = store.read_facts(env.paths, step_id, n).get("outcome") or {}
        except (FileNotFoundError, store.CorruptFile, store.FormatMismatch, ValueError):
            out = {}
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
    return "\n".join(lines) + "\n"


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
    """E2: the TYPE_TEMPLATES row of the committed analysis. FactMissing when it cannot be read."""
    try:
        an = _analysis(env, gitops.head(env.ctx))
    except acparse.AcError as e:
        raise factsmod.FactMissing("analysis", str(e)[:500]) from e
    return codes.templates_for(an.get("type"), an.get("safety_net") or codes.SafetyNet.NONE.value)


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
            len(_catalog_added(env)) + len(ids) > defaults.CATALOG_ADDS_MAX:
        raise lifecycle.AnswerRefused(f"plan adjust {ids} cannot be used (a step twice, a role this repository "
                                      "cannot run, or over the cap)")
    candidate = bool(plan.get("new_template_candidate")) or len(adjust) >= 2
    try:
        return env.units.procedure.attach_plan(
            base_proc, usable[name], env.commands, path_globs=_path_globs(env.config), catalog=env.catalog,
            adjust=adjust, candidate=candidate)
    except (procmod.ProcedureError, catalogmod.CatalogError) as e:
        raise lifecycle.AnswerRefused(f"the planned procedure does not pass its checks: {e}") from None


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
    not already a step of `template`, within CATALOG_ADDS_MAX. AnswerRefused (nothing applied) otherwise. The
    trigger / note come from the matching deferred-to-plan request, else `other` and a human note."""
    known = set(env.units.catalog.requestable_ids(env.catalog))
    can = set(env.units.catalog.usable_ids(env.catalog, _roles(env)))
    usable, _unusable = _template_candidates(env)
    have = {s["id"] for s in (usable.get(template) or {}).get("steps") or ()}
    bad = [f"{i!r} is not a catalog step a plan may add" for i in ids if i not in known]
    bad += [f"{i!r} needs a role this repository cannot run" for i in ids if i in known and i not in can]
    bad += [f"{i!r} is named twice" for i in sorted({i for i in ids if ids.count(i) > 1})]
    bad += [f"template {template!r} already has {i!r}" for i in ids if i in have]
    used = len(_catalog_added(env))
    if used + len(ids) > defaults.CATALOG_ADDS_MAX:
        bad.append(f"{len(ids)} step(s) to add; {used} of at most {defaults.CATALOG_ADDS_MAX} catalog steps are "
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
        issue_stop(env, SR.INFRA_STOP.value, nxt, note=f"assumptions comment not posted — GitHub: {e}"[:500], detail=OP_FAILED)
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
        cid = github.post_comment(env.gh, env.issue, body, marker="closed-as-decided")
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
        plan = _human_plan(env, template, adds or ()) if plan is None else plan
        new_proc, added = _plan_procedure_s3(env, plan)
        _check_models(env, new_proc or env.proc, plan.get("models") or ())
    elif answer == codes.LeaderAnswer.PLAN.value:
        new_proc = _plan_procedure(env)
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
    try:
        return env.units.testchange.apply(
            env.state, paths, answer.get("note") or "", step=answer.get("step"),
            procedure=proc, config=env.config, ctx=env.ctx, now=store.now_ts(), **owned, **kw)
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
                          who=codes.Actor.LEADER.value, grants=grants, removals=removals, acs=acs, **owned)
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


SESSION_REASONS = (codes.LeaderReason.HIGH_COMPLEXITY.value, codes.LeaderReason.REPEATED_FAILURE.value,
                   codes.LeaderReason.OTHER.value)


def _check_session(env, answer, target, reason, session):
    """E28 layer 5: `rerun.session` of a role step, inside the allow-list, with a raise reason."""
    if answer != codes.LeaderAnswer.RERUN.value or target is None or env.proc.step(target).kind != ROLE \
            or reason not in SESSION_REASONS or session.get("model") not in env.config.allowed_models() \
            or session.get("effort") not in env.config.allowed_efforts():
        raise lifecycle.AnswerRefused(f"session {session} does not fit answer {answer!r} of step {target!r} "
                                      f"(reason {reason!r}): models-invalid")


def _done_gate_facts(env):
    """Stage 3: what the done-gate leader also judges (E18, E19, E15 outcomes, E30)."""
    return {"requests": list(env.state.get("requests") or ()),
            "included_fixes": list(env.state.get("included_fixes") or ()),
            "followup_candidates": env.units.github.followup_candidates(env.gh, defaults.FOLLOWUP_CANDIDATES_MAX),
            "deferred_rows": list(env.state.get("deferred_rows") or ()),
            **({"mutations": env.units.mutation.load(env.paths, gitops.head(env.ctx))}
               if env.stage >= codes.STAGE4 else {})}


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
    if not items and ff is None:
        return "nothing"
    for i in items:
        kind, _, n = i["id"].partition(":")
        seen[kind] = max(int(n), seen[kind] or 0)
    old = env.state.get("pr_review") or {}
    budget.refresh(env.paths, env.state)
    t = env.state.get("totals") or {}
    env.state["pr_review"] = {"last_seen_ids": seen, "rounds": old.get("rounds", 0) + 1,
                              "budget_base": {"cost_usd": t.get("cost_usd", 0.0), "attempts": t.get("attempts", 0),
                                              "leader_calls": t.get("leader_calls", 0), "since": store.now_ts()}}
    statemachine.new_counter_round(env.state)       # 1.1.6 (F2): on_fail counts and rerun caps per round too
    text = env.units.github.build_pr_review_md(items)
    fsafe.write_bytes(pr_review_file(env.paths), text.encode("utf-8", "surrogateescape"), root=store._root(env.paths))
    if ff is not None:
        env.state["last_head"] = ff["to"]
        _refresh_base(env)                                       # P1: an "Update branch" merge came with them
        _refresh_prepared(env, "pull-request fast-forward")      # 1.1.6 (F8)
        _record_human_commits(env, ff)                           # P2: no step's work
        _reverify(env)                                           # the humans' commits are judged like any other
    issue_stop(env, SR.PR_REVIEW.value, step, note=f"{len(items)} new review item(s)"
               + (f", {ff['commits']} commit(s) fast-forwarded" if ff else ""),
               data={"fast_forward": ff, "items": [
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
            "from_step": wait[0]["from_step"], "limit": defaults.CATALOG_ADDS_MAX,
            "used": len(env.state.get("catalog_adds") or ()),
            "requests": [{"step": q["step"], "trigger": q["trigger"], "note": q["note"],
                          "summary": env.catalog[q["step"]].summary} for q in wait]}}
    return {"removal": {"from_step": wait[0]["from_step"], "skippable_steps": _skippable(env),
                        "requests": [{k: q[k] for k in ("op", "step", "trigger", "note")} for q in wait]}}


def _situation_facts(env, situation, step_id, stop):
    """The LeaderRequest fields only the driver knows, per situation (None where none)."""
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
    fields.update(_situation_facts(env, situation, step_id, stop))
    if env.stage >= codes.STAGE4 and situation in codes.TEST_CHANGE_SITUATIONS:
        fields["test_change_check"] = lambda value: _leader_test_change_problem(env, value)     # 1.1.6 (F9)
    if situation == SR.PR_REVIEW.value:
        fields["pr_review_md"] = _pr_review_text(env)    # in/pr-review.md (LeaderRequest.pr_review_md, Q4)
    # a test double of the leader may bring its own request class (the stage-3 situations)
    req = getattr(env.units.leader, "LeaderRequest", leadermod.LeaderRequest)(**fields)
    return req, cli_version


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


def _is_not_reproduced(env, situation, step_id):
    """Readiness E4 rule 2: this needs_leader stop is a repro-red run that was not red twice on the code before
    the fix, after every retry of its authoring step (on-fail-exceeded, last failure repro-not-red)."""
    if env.stage < 3 or situation != SR.ON_FAIL_EXCEEDED.value or env.mode not in defaults.BUG_GUARD_MODES:
        return False
    if step_id is None or step_id not in env.proc.step_ids:
        return False
    st = env.proc.step(step_id)
    return st.kind == RUN and _is_repro_run(env, st.name) and \
        _sstate(env, step_id).get("detail") == codes.CheckFailedReason.REPRO_NOT_RED.value


def _hand_not_reproduced(env, step_id):
    """Rule 2: collect the facts (history.not_reproduced_facts — never a verdict), write them to the Issue's
    records (defaults.NOT_REPRODUCED_FILE) and stop not-reproduced for a human. A fact git cannot give is
    written down as not collected; the stop goes to the human either way."""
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
        history.write_text(os.path.join(env.paths.issue_dir, defaults.NOT_REPRODUCED_FILE),
                           history.not_reproduced_md(facts, env.issue), store._root(env.paths))
        note = history.not_reproduced_note(facts, hint)
    except (gitops.GitError, history.HistoryError) as e:
        note = (f"{codes.CheckFailedReason.REPRO_NOT_RED.value} after every reproduce retry — the engine does not "
                f"conclude \"already fixed\". The facts could not be collected: {e}"[:1000])
    _hand_to_human(env, reason=SR.NOT_REPRODUCED.value, note=note)


def _leader_turn(env):
    """Stage 2: the Issue stopped at needs_leader — call the leader (or do not: D9, D14, the
    absolute caps) and apply its answer through lifecycle.apply_answer(…, who=leader).

    Returns "exit" when the stop stays needs_leader (exit 11; resume calls the leader again —
    D12 infra, D24), else None (the loop goes on: answered, or the stop is now needs_human)."""
    stop = env.state["stop"]
    situation, step_id = stop["reason"], stop.get("step")
    kind = CHECK if situation in CHECK_SITUATIONS else LEADER_KIND
    if _is_not_reproduced(env, situation, step_id):
        _hand_not_reproduced(env, step_id)          # readiness E4 rule 2: no leader decision, a human's
        return None
    if statemachine.escalate_only(situation, env.stage) or situation not in codes.leader_answer_schemas(env.stage):
        _hand_to_human(env, note="only escalate is left for the leader — no leader call (D9)")
        return None
    counted = situation in codes.LEADER_CALL_COUNTED
    used = (env.state.get("totals") or {}).get("leader_calls", 0) - statemachine.round_base(env.state)["leader_calls"]
    if counted and used >= defaults.LEADER_CALLS_MAX:
        # 1.1.6 (F5, word_app #1946): the cap limits leader SESSIONS — the human keeps the situation's own answers
        # (blocked: rerun / replan / an allowance …), not absolute-limit's escalate only. The budget and attempt caps
        # below stay absolute-limit: a human rerun would hit them again at once.
        prev = env.state["stop"].get("note")
        _hand_to_human(env, note=(f"{used} leader calls reached the cap {defaults.LEADER_CALLS_MAX} (D14) — no leader "
                                  f"call; the {situation} stop is a human's" + (f". {prev}" if prev else ""))[:1000])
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
    try:
        action = apply_answer(env, res.answer, step=res.step, reason=res.reason, note=res.note,
                              who=lifecycle.LEADER, recommendation=res.recommendation, log_data=log_data,
                              close_reason=close_reason, **_answer_fields(env, situation, res, log_data))
    except lifecycle.AnswerRefused as e:
        # A checked answer the engine still cannot apply: the leader failed (D12), fail-closed.
        _hand_to_human(env, note=f"leader answer {res.answer!r} refused: {e}"[:1000],
                       leader_failed={"code": codes.FailureCode.OUTPUT_FORMAT.value, "detail": None})
        return None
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
                                                _summary_body(env))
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

def _engine_error(env, paths, exc):
    tb = traceback.format_exc()
    env.out.write(tb)                     # engine.log when detached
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


def run_issue(repo, issue, mode, plugin_root, environ, checkout=None, units=None, stage=1, out=None,
              answer=None, start=None, epic_run=None):
    """Run (or continue) one Issue until it finishes or stops. Returns the exit status code.

    Stage 4: `start` = StartOptions of a sprint member (H6; None = today's start). `answer` may carry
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
    env.start = start
    env.epic_run = epic_run
    rc = EXIT_NEEDS_HUMAN
    guard = _interruptible()
    try:
        guard.__enter__()
        for r in lock["released"]:
            env.log(codes.LogEvent.WARNING.value, note=f"released the dead lock {r['path']} (pid {r['pid']})")
        env.log(codes.LogEvent.ENGINE_START.value, data={"pid": os.getpid(), "mode": mode, "answer": answer})
        problem = start.problem(mode, stage) if start is not None else None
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
            elif answer is not None:
                # a plan's allowance is checked against the procedure the plan makes (inside apply_answer)
                planned = answer["answer"] == codes.LeaderAnswer.PLAN.value
                events = _allow_test_changes(env, answer) if answer.get("allow_test_change") and not planned else []
                action = apply_answer(env, answer["answer"], step=answer.get("step"), reason=answer.get("reason"),
                                      note=answer.get("note") or "", close_reason=answer.get("close_reason"),
                                      template=answer.get("template"), adds=answer.get("add"),
                                      test_changes=answer.get("allow_test_change") if planned else None,
                                      **({"who": lifecycle.SPRINT} if answer.get("sprint") or answer.get("epic")
                                         else {}))
                env.log_events(events)
                if action == "stopped":
                    rc = _stopped(env)
                    return rc
                if answer["answer"] == codes.LeaderAnswer.RERUN.value and not (answer.get("sprint") or answer.get("epic")):
                    _supersede_mutation_proof(env)
        if (env.state.get("stop") or {}).get("status") != codes.StepStatus.NEEDS_HUMAN.value:
            _needs_human_label(env, False)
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
    except Exception as e:  # noqa: BLE001 — I14: every uncaught exception stops as engine-error
        out.write(f"engine error: {type(e).__name__}: {e}\n")
        rc = _engine_error(env, paths, e)
        return rc
    finally:
        _record_digest(env, rc)
        try:
            env.log(codes.LogEvent.ENGINE_EXIT.value, data={"rc": rc})
        except Exception:  # noqa: BLE001
            pass
        lifecycle.release_lock(paths)
        guard.__exit__(None, None, None)
