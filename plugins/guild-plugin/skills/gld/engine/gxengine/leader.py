"""Leader sessions and answer checks (stage 2 — scope §2, units V2 · V3).

Fixed by the stage-2 contract change (V1, Q2), bodies by session A (V2 · V3). Session B calls
`call()` through `driver.Units.leader` and gets a test double in its own tests (stage-1
`Units` pattern). Signatures, the LeaderRequest / LeaderResult fields and the rules in these
docstrings are the A ↔ B contract — change them only through README "Changing a contract".

Layer L3 (same layer as session / facts / results). Allowed same-layer imports:
leader → session, facts, statemachine (test_contracts.SAME_LAYER). Never imports driver,
lifecycle or cli (L4) and never writes state.json / log.jsonl / procedure.yaml itself.

What one `call()` does (scope §2.0):
  1. `allowed_answers()` — the §6.3 row (codes.STAGE2_ALLOWED_ANSWERS) minus
     codes.LEADER_REMOVED_ANSWERS minus every codes.NARROWING rule that applies (D3, D4,
     D7, D8, D14). D4 is the CONSERVATIVE variant (coordinator memo, pending A2): risk =
     high removes plan, rerun and close-as-decided, so only escalate is left — from stage 3 not when the risk
     is only a person's work after the merge (1.0.4 audit C: risk_after_merge_only).
  2. D9: when only `escalate` is left the leader is NOT called — LeaderResult(called=False).
     The caller stops at needs_human with no recommendation.
  3. `build_input()` — in/leader-input.json (schemas/leader-input, V3), plus the other in/
     files of the situation (issue.md, leader-decision.md, failure-summary.md, review.diff).
  4. `render_answer_schema()` — codes.LEADER_ANSWER_SCHEMAS[situation] filled with
     schema.fill_enums (the enum tokens of codes.LEADER_SCHEMA_TOKENS).
  5. One session through `session.run_session` with the judge render (role "leader",
     role class judge, no outputs, the leader profile's model and tools, budget key "leader" —
     D10; the judge canary key applies). Brief / result / facts / stream go to the call's
     folder (below).
  6. `check_answer()` — rendered schema → combination rules → situation rules, each
     violation a codes.LeaderFormatReason. A rejected answer is sent back with the errors
     up to defaults.leader_format_retries(situation) times (plan-gate 2, else 1 — D12);
     after that LeaderResult.failed = {"code": "output-format", "detail": <first reason>}.
  7. Failure classes (D12): no structured output / rejected → as 6; session-limit → failed
     {"code": "session-limit"} at once (no re-call); infra quota ≤ INFRA_WAIT_MAX_S →
     LeaderResult.quota_reset_at (the caller waits and calls again with the same situation);
     other infra → stop "infra-stop"; init mismatch / the leader wrote a file / a control
     file changed / an unsafe path → stop = that StopReason (a mechanical stop, needs_human).

Where a call is recorded (D13) — one folder per SESSION (a format re-call is a new session):
  * kind "check" (plan-gate, done-gate): runs/<step>/<attempt>/ — every session is the next
    attempt of the check step (store.new_attempt). This is the only state change call()
    makes: the check step's `latest_attempt`, in memory (the caller saves state).
  * kind "leader" (needs_leader situations): <records>/leader/<k>/ with the same files
    (brief.json, result.json, facts.json, stream.jsonl, stderr.log, settings.json, in/).
    k = 1 + the highest existing folder number (never reused, like store.new_attempt), so
    a re-call after an engine crash lands in leader/<k+1>/ (L21). brief.kind / facts.kind
    = "leader", brief.step / facts.step = LeaderRequest.step, attempt = k.
    Session A adds the leader/<k>/ helpers to paths.py / store.py (owned for that only).
  * budget.issue_cost (session B) sums the facts session cost of both places (D13, L25).

Session A decisions (fail-closed; the V2 · V3 report lists them):

  * The leader's security boundary is judged here, in this order: init mismatch → a
    control-file change during the session → ANY path changed during the session (the
    leader has no outputs, so every write is `judge-wrote-outside-outputs`) → the session
    end. 1.5.7 Q1: "during" is exact — a file already dirty when the session started (the
    draft a failed judge attempt left, a file a run left behind) that holds the same content
    at its end is not the leader's write (facts.dirty_snapshot / attempt_changes `before`);
    one it changed still is. `results` (L3) is not importable from here (test_contracts.SAME_LAYER), so the
    control-file fact is a before / after snapshot of every control entry on disk
    (ignored and untracked included, links never followed); HEAD / index changes show up
    as attempt changes. A contract change to use results.check_control_files is requested.
  * A leader session is judged by the engine and written by it: facts.json (kind check /
    leader, `outcome` = this session's verdict), result.json as received, brief.json.
  * The instruction = instructions.build_leader_instruction (session C: data/frames/leader.md
    + data/tasks/plan-gate.md / done-gate.md / the situation's needs-leader.md section + this
    call) + the call's allowed answers (Q4 wiring).
    The system prompt = CLAUDE.md + .claude/CLAUDE.md + the leader role file at the base SHA
    (`.claude/guild/roles/leader.md`, else the plugin default data/roles/leader.md —
    never the stable .claude/agents/leader.md, D11); no role file → LeaderError.
  * Rerun targets: plan-gate `analyze`; done-gate every role / run step before it;
    blocked / output-format-twice / session-limit / on-fail-exceeded the stopped step (when
    it is a role / run step) and the role / run steps before it; soft-budget and
    new-collaborator-comment (whose `step` is the next step to run) the role / run steps
    before it plus that step itself — rerun of it = go on from it (stage-1 lifecycle meaning).
  * R / D ids are kept stable through the Issue's earlier leader-input.json files (the only
    record of them): a requirement row (text + ACs + occurrence) or a discovery (role, kind,
    where, note, blocks_current_ac) that had an id keeps it; a new one gets max + 1.
  * Stage 3 (session D): the stage-3 values are picked by LeaderRequest.stage only — stage 2 keeps
    its schemas, rows and checks byte for byte (codes.leader_answer_schemas(stage)). plan-gate
    templates = the request's usable ones ∩ the TYPE_TEMPLATES row (E2); an Issue that already
    runs a template (origin_template) is offered neither `adjust` nor `models` (no new revision).
    Done-gate discoveries leave out the included fixes F1..Fn (they are judged as such); the
    follow-up cap counts per Issue, a discovery that already has its follow-up not twice; `session`
    names a role step only; `defer` is offered with two or more rows and once per Issue.
  * Missing driver facts the situation needs (issue.md, review.diff, failure-summary.md,
    templates, new comment ids, issue cost) are a caller bug → LeaderError. A judgment fact
    the engine collects itself (analysis / AC list / requirement map, the step table, a done
    run's exit code, a done review's result) that cannot be read → facts.FactMissing, raised
    before any folder is made or any session spawned.
"""

import hashlib
import json
import os
import re
import stat
import time

from . import (acparse, canary, catalog, codes, defaults, facts, features, fsafe, gitops, globs, instructions,
               render, repoconfig, roles, schema, session, statemachine, store, testchange)
from .policy import allowance, disclosure, judgment, ownership, stages
from .policy import limits as policylimits
from .policy import methods as policymethods
from .policy import limits as limitsmod

LEADER_ROLE = "leader"
LEADER_LIMITS = "leader-limits"         # 1.2.0 W0 switch (L2, L3) — L3: the soft budget per Issue shape, its forecast
"""The role name of every leader session (budget key, model/effort key, role file name)."""

LEADER_DIR = "leader"
"""<records>/<owner>/<repo>/<N>/leader/<k>/ — needs_leader call folders (D13)."""

CALL_KINDS = (codes.AttemptKind.CHECK.value, codes.AttemptKind.LEADER.value)

LEADER_ROLE_FILE = f"{instructions.ROLE_FILES_DIR}/{LEADER_ROLE}.md"
"""The repository copy of the leader role file, read at the base SHA (D11)."""
PLUGIN_LEADER_ROLE_FILE = os.path.join(instructions.DATA_DIR, "roles", f"{LEADER_ROLE}.md")
"""The plugin default body (session C, V10) used when the repository has no copy."""


NO_DECISION_TEXT = "No leader decision has been made for this Issue.\n"
"""in/leader-decision.md when the caller has none (the same sentence as lifecycle)."""

SR = codes.StopReason
A = codes.LeaderAnswer
_ROLE = codes.StepKind.ROLE.value
_RUN = codes.StepKind.RUN.value
_RERUNNABLE = (_ROLE, _RUN)
_NEXT_STEP_SITUATIONS = (SR.SOFT_BUDGET.value, SR.NEW_COMMENT.value)
_STOPPED_SITUATIONS = (SR.BLOCKED.value, SR.OUTPUT_FORMAT_TWICE.value, SR.SESSION_LIMIT.value,
                       SR.ON_FAIL_EXCEEDED.value)
_REQUEST_SITUATIONS = (SR.STEP_ADD_LIMIT.value, SR.STEP_REMOVAL_REQUEST.value)
_ERRORS_MAX = 20
_DONE_GATE_DOCS = ("analysis", "test-cases", "skeleton", "diagnosis", "manual-test-checklist", "qa-report",
                   "execute-evidence")
"""The judgment documents of the done gate / PR review, when the branch has them. 1.1.8: `qa-report` = the qa
step's optional record (defaults.OPTIONAL_OUTPUTS) a project rule may ask for (word_app #1621 / #1622). 1.1.11
(rule-coverage #33): `diagnosis` = the design document of the bug template, which the stage-3 done-gate text names
as the intent the change is judged against; `execute-evidence` = the developer's raw output of the commands a
project rule asks for (defaults.EXECUTE_EVIDENCE, frames/work.md)."""
_DENIED_WRITE_TOOLS = ("Write", "Edit", "NotebookEdit", "MultiEdit")
_INPUT_FILE = codes.InFile.LEADER_INPUT.value
_TC_BASES = "test_change_bases"
"""1.1.3: the id list of `{test_change_bases}` (allow_test_changes[].basis; _test_change_bases)."""
_S3_ENVELOPE = codes.STAGE3_LEADER_ANSWER_SCHEMAS[SR.BLOCKED.value]
"""The stage-3 common envelope with `defer` / `session` (needs_leader situations)."""


def _now():
    """Wall clock for the quota decision (tests replace it)."""
    return time.time()

_REQUEST_FIELDS = (
    # what and where
    "situation", "kind", "step", "stage", "mode",
    # engine objects (read-only for the leader, except the check step's latest_attempt)
    "paths", "ctx", "procedure", "state", "config", "environ", "plugin_root", "render_paths",
    "cli_version", "limits",
    # facts only the driver has (session B collects them; None where the situation has none)
    "issue_md", "leader_decision", "failure_summary", "review_diff", "templates",
    "decision_marker", "referenced_issues", "new_comments", "issue_cost", "soft_acknowledged",
    "origin_template",
    # stage 3 (contract: None = stage 2; the bodies are session D's)
    "catalog", "requested_steps", "templates_unusable", "plan_role_steps", "requests", "included_fixes",
    "followup_candidates", "deferred_rows", "removal", "add_limit", "pr_review", "pr_review_md",
    # stage 4 (VB9): mutation.rows of the HEAD's record (done-gate; None = nothing declared)
    "mutations",
    # readiness E4: plan-gate {"evidence": [lines], "repro_templates": [names]} of a bug Issue, else None
    "bug_issue",
    # 1.0.4 (L22 relaxed): plan-gate — the template the Issue already runs, None before the first plan
    "current_template",
    # 1.1.6 (F9): callable(answer dict) -> None | why the engine would refuse its allow_test_changes (driver)
    "test_change_check",
    # 1.1.10 (word_app #2136): done-gate — the text of in/repo-facts.md (history.repo_facts_md), else None
    "repo_facts",
    # 1.1.11 (rule-coverage #33): done-gate — the text of in/repro-evidence.md when the procedure has a repro-red
    # run (a bug), else None
    "repro_evidence",
    # 1.1.11 (rule-coverage #21-#23): plan-gate / done-gate — the text of in/github-facts.md, else None
    "github_facts",
    # 1.2.0 D4: done-gate of stage 3+ with features.disclosure on — policy.disclosure.summary of the branch's report;
    # None = off (the input and the instruction of before)
    "disclosure",
    # 1.2.0 L3: {"template", "size"} with features.leader-limits on (driver._budget_shape), else None
    "budget_shape",
    # 1.2.0 R8b: the plan gate with features.methods on — method_rows of the analysis (driver), else None
    "methods",
    # 1.2.0 L6: the plan gate with features.stage-select on — {"templates": [{"name", "dropped": [{"step", "rules",
    # "why"}], "droppable": [ids]}]} (driver._stage_select_offer), else None
    "stage_select",
    # 1.3.0 E1: the plan gate with features.evidence-facts on — runner.evidence_facts (driver), else None
    "evidence",
    # 1.2.0 L2: limit-reached — the stop's `limit` record {"cap", "from", "used", "max"} (statemachine.limit_reached);
    # the call collects the facts of the stop it came from (_facts_situation). None for any other situation
    "limit_reached",
    # 1.3.0 K1: plan-gate and the stopped situations with features.knowledge on and a knowledge store — the text of
    # in/knowledge.md (driver._situation_facts), else None
    "knowledge",
    # 1.4.0 H1: plan-gate / done-gate of stage 3+ with features.health-facts on — health.plan_facts / done_facts
    # (driver._health_plan / _health_done), else None
    "health",
    # 1.5.1 SW-B1: the stopped situations — {"base", "branch", "tip", "switches"} of the switches on in the default
    # branch's latest settings and not in the base's this Issue reads (driver._settings_after_base), else None
    "settings_after_base",
    # 1.5.7 A P1: the plan gate with features.plan-decision-reuse on — the person's earlier plan decision this analysis
    # may take (driver._human_plan_reuse: {"reuse", "at", "rolled_back", "note", "template", "add", "acs",
    # "risk_kinds"}), else None
    "human_plan",
    # 1.5.7 A P2: the done gate with features.plan-notes-to-done-gate on — the person's plan-gate `plan` decisions of
    # this analysis with their notes (driver._human_plan_decisions: [{"at", "note", "acs", "rolled_back"}]), else None
    "human_plan_decisions",
    # 1.5.8 A: the done gate with features.done-approval-reuse on — the person's done-gate approve before a PR review
    # this done gate may carry (driver._human_done_approval: {"at", "note", "head", "pr_review_rounds", "changed_paths",
    # "changed", "unmet"}), else None
    "human_approval",
)
_RESULT_FIELDS = (
    "situation", "called", "answer", "step", "reason", "note", "recommendation", "extra",
    "attempts", "cost_usd", "failed", "stop", "quota_reset_at", "allowed", "sessions", "input", "infra",
)


class LeaderError(Exception):
    """A leader call cannot be made as specified (nothing was spawned) → engine-error (I14)."""


def _stage3(stage):
    return isinstance(stage, int) and not isinstance(stage, bool) and stage >= 3


def _facts_situation(r):
    """The situation whose facts a call collects: a limit-reached call (1.2.0 L2) reads the stop it took the place of
    (on-fail-exceeded: the failure; step-add-limit: the requests over the cap); any other call its own."""
    if r.situation == SR.LIMIT_REACHED.value:
        if not isinstance(r.limit_reached, dict) or r.limit_reached.get("from") not in codes.LIMIT_REACHED_FROM:
            raise LeaderError(f"limit-reached needs the stop's limit record, got {r.limit_reached!r}")
        return r.limit_reached["from"]
    return r.situation


def stopped_situation(situation, stop=None):
    """1.5.1 SW-B1: True when a call of `situation` collects the `stopped` facts (a limit-reached call: those of the
    stop it took the place of — `stop` its state.stop)."""
    if situation == SR.LIMIT_REACHED.value:
        situation = ((stop or {}).get("limit") or {}).get("from")
    return situation in _STOPPED_SITUATIONS


def _situations(stage):
    """Situation → answer-schema template of the engine stage (the stage-2 table unless stage ≥ 3;
    a stage below 2 or not a number is refused where the call is checked)."""
    return codes.leader_answer_schemas(stage) if _stage3(stage) else codes.LEADER_ANSWER_SCHEMAS


class LeaderRequest:
    """Everything one leader call needs. Built by the driver (session B).

    situation       StopReason value in codes.LEADER_ANSWER_SCHEMAS (rule-unfillable /
                    base-red never come here — D9 is decided before any call).
    kind            "check" (plan-gate / done-gate) or "leader" (needs_leader).
    step            the check step id, or the step the situation is attached to (the stop's
                    step; soft-budget / new comment: the next step to run).
    stage           engine stage (≥ 2). mode: codes.RunMode value.
    paths           paths.EnginePaths of the Issue. ctx: gitops.GitContext (pinned git).
    procedure       procedure.Procedure of the current revision. state: the state dict.
    config          repoconfig settings. environ: the base env. plugin_root: plugin root.
    render_paths    dict for render.RenderInput.paths of THIS session's folder — a callable
                    `render_paths(kind, step, attempt) -> dict` (driver.render_paths with
                    kind "role"), because each re-call is a new folder.
    cli_version     the CLI version the driver checked at engine start. limits: session
                    limits dict ({"wall_clock_s", "no_output_s"}) or None (session defaults).
    issue_md        text for in/issue.md (plan-gate, done-gate, new comment — re-made for the
                    new-comment call; blocked with kind ambiguous, stage 3 blocked before any developer
                    step — K8-3), else None.
    leader_decision text for in/leader-decision.md (lifecycle.read_leader_decision).
    failure_summary text for in/failure-summary.md (§2.3), else None.
    review_diff     text for in/review.diff (done-gate), else None.
    templates       [{"name", "version", "steps": [ids]}] usable templates (plan-gate; stage 2:
                    feature only), else None.
    decision_marker True when a `<!-- guild:plan-decision -->` block exists (D18; plan-gate, K8-3 blocked).
    referenced_issues [{"number", "state", "state_reason"}] (plan-gate), else None.
    new_comments    [{"id", "author_association", "created_at"}] (new comment), else None.
    issue_cost      the Issue cost so far, leader sessions included (budget.issue_cost).
    soft_acknowledged  the soft-budget rerun was used (budget.check soft_acknowledged).
    origin_template L22: the template name already in a stage-1 state's procedure, else None
                    (then the plan enum is that one template and no new revision is written).

    Stage 3 (None before; shapes = the schemas/leader-input sections of the same name):
    catalog         plan-gate: [{"id", "role", "class", "summary", "usable"}].
    requested_steps plan-gate: the deferred-to-plan requests.
    templates_unusable plan-gate: [{"name", "reasons"}]; `templates` may then be empty.
    plan_role_steps plan-gate: role step ids of the usable templates (union).
    requests        done-gate: state.requests (with outcome / reason).
    included_fixes  done-gate: state.included_fixes.
    followup_candidates done-gate: [{"number", "title", "labels"}].
    deferred_rows   state.deferred_rows (done-gate; the needs_leader situations that offer defer).
    removal, add_limit, pr_review   the section of that situation.
    pr_review_md    pr-review: the text of in/pr-review.md (github.build_pr_review_md).
    bug_issue       readiness E4 (plan-gate): {"evidence": [why it is a bug Issue], "repro_templates": [the
                    usable template names with a repro-red step]} — None when it is not a bug Issue.
    current_template 1.0.4 (plan-gate, stage 3): the template this Issue already runs (a plan gate after a rerun
                    analyze / replan), None before the first plan. A plan naming another offered template
                    replaces it (L22 relaxed); the input says so in `templates_note`.
    test_change_check 1.1.6 (F9): None, or a callable(answer) → None | text: the engine's own verification of the
                    answer's `allow_test_changes` (driver: testchange.apply on a copy). A refusal is sent back to the
                    session as a format error (test-changes-invalid) while format retries remain, instead of costing
                    a human stop when the answer is applied.
    repo_facts      1.1.10 (word_app #2136): done-gate — the text of in/repo-facts.md (history.repo_facts_md: raw
                    output of read-only git commands the engine ran — tags, the base branch's last commit of the
                    paths the project's rules name and of the changed files), else None (no such in/ file).
    repro_evidence  1.1.11 (rule-coverage #33): done-gate — the text of in/repro-evidence.md (driver._repro_evidence:
                    how the regression test failed before the fix) when the procedure has a repro-red run, else None.
    github_facts    1.1.11 (rule-coverage #21-#23): plan-gate / done-gate — the text of in/github-facts.md
                    (ghfacts.github_facts_md: related Issues, open pull requests and their files, overlap with this
                    Issue's paths, open Issues mentioning its code tokens), else None.
    disclosure      1.2.0 D4: done-gate of stage 3+ with features.disclosure on — policy.disclosure.summary of the
                    branch's disclosure report (status ok / failed / missing / unreadable). Given: the input's
                    `done_gate.disclosure`, `verification_paths_changed` without the paths its items name (one fact
                    once), and instructions.disclosure_review_section in the task text. None (off): as before.
    budget_shape    1.2.0 L3: features.leader-limits on — {"template", "size"} of the Issue (driver._budget_shape):
                    the soft budget is policy.limits' for that shape (cost.soft_usd), the soft-budget input has
                    `budget.forecast` and its task text the generated soft-budget section. None (off): as before.
    methods         1.2.0 R8b: the plan gate (stage 3+) with features.methods on — method_rows of the committed
                    analysis and the repository's facts (driver._method_rows; [] when it cannot be read). Given: the
                    input's `plan_gate.methods` and methods_section after the task text. None (off): as before.
    human_plan      1.5.7 A P1: the plan gate (stage 3+) with features.plan-decision-reuse on, when a person's last
                    plan-gate answer of this Issue (this records folder or a rolled-back one) was `plan` and
                    policy.judgment.plan_reuse takes it for this analysis — {"reuse": same | narrowed, "at", "rolled_back",
                    "note", "template", "add", "acs": {"decided", "now"}, "risk_kinds": {"decided", "now"}}. Given: the
                    fact human_plan of allowed_answers (risk-high takes close-as-decided only), the input's
                    `plan_gate.human_decision`, the risk-high sentence's plan-decision-reuse part, and _plan_rules'
                    check that a plan keeps the person's template and added steps. None (off, or none): as before.
    human_plan_decisions  1.5.7 A P2: the done gate (stage 3+) with features.plan-notes-to-done-gate on — every `plan`
                    answer a person gave at this Issue's plan gate with a note (this records folder, and the rolled-back
                    one plan-decision-reuse took), [{"at", "note", "acs", "rolled_back"}]; `acs` = the AC ids the note
                    names whose criterion text is still the one the person read (driver._human_plan_decisions). Given:
                    the input's `done_gate.human_plan_decisions`, the done gate's human-deferral sentence when some
                    decision names an AC, and check_answer's approve with an `unmet` AC of some decision's `acs`. None
                    (off): as before.
    human_approval  1.5.8 A: the done gate (stage 3+) with features.done-approval-reuse on, when a person approved this
                    Issue's done gate, a PR review came back, and the analysis is the same since (type, risk, risk kinds,
                    criteria — policy.judgment.approval_reuse) with no new plan and no new irreversible change —
                    {"at", "note", "head", "pr_review_rounds", "changed_paths", "changed", "unmet"} (driver.
                    _human_done_approval). Given: the input's `done_gate.human_approval`, the done gate's human-approval
                    sentence, and check_answer's approve with an `unmet` AC of its `unmet`. None (off, or none): as before.
    """

    def __init__(self, **fields):
        unknown = set(fields) - set(_REQUEST_FIELDS)
        if unknown:
            raise TypeError(f"unknown LeaderRequest fields {sorted(unknown)}")
        for k in _REQUEST_FIELDS:
            setattr(self, k, fields.get(k))
        if self.situation not in _situations(self.stage):
            raise LeaderError(f"no leader call for situation {self.situation!r}")
        if self.kind not in CALL_KINDS:
            raise LeaderError(f"bad leader call kind {self.kind!r}")


class Allowed:
    """The enums of one call (rendered into the answer schema and leader-input.json).

    answers            leader answers after narrowing, in the §6.3 row order.
    rerun_steps        rerun targets (plan-gate: [defaults.PLAN_GATE_RERUN_TARGET]; done-gate:
                       every role / run step before the done-gate step, analyze included —
                       D7; needs_leader: the stopped step and the role / run steps before it).
                       Empty when rerun is not in `answers`.
    human_answers      the human's row (codes.STAGE2_ALLOWED_ANSWERS, D17 — no count narrowing of its own; the
                       HUMAN_NARROWING rules lifecycle applies to the human too do apply):
                       the choices of recommendation.answer.
    human_rerun_steps  the human's rerun targets (same rule, no rerun-count narrowing).
    narrowed           [(NarrowReason value, (removed answers…))] in codes.NARROWING order. A
                       stage-3 reason that takes away a field instead (codes.NARROWING_FIELDS)
                       has no removed answer.
    models, efforts    stage 3: the values this answer may name ([] = none); None in stage 2.
    """

    def __init__(self, answers, rerun_steps, human_answers, human_rerun_steps, narrowed, models=None, efforts=None):
        self.answers = list(answers)
        self.rerun_steps = list(rerun_steps)
        self.human_answers = list(human_answers)
        self.human_rerun_steps = list(human_rerun_steps)
        self.narrowed = [(r, tuple(a)) for r, a in narrowed]
        if (models is None) != (efforts is None):
            raise ValueError("models and efforts come together")
        self.models = None if models is None else list(models)
        self.efforts = None if efforts is None else list(efforts)
        for a in self.answers + self.human_answers:
            if a not in codes.LeaderAnswer.values():
                raise ValueError(f"unknown answer {a!r}")
        for r, _ in self.narrowed:
            if r not in codes.NarrowReason.values():
                raise ValueError(f"unknown narrow reason {r!r}")

    @property
    def escalate_only(self):
        """D9: True when the leader would have nothing to decide (no call)."""
        return self.answers == [codes.LeaderAnswer.ESCALATE.value]

    def to_json(self):
        narrowed = []
        for r, a in self.narrowed:
            n = {"reason": r, "removed": list(a)}
            if r in codes.NARROWING_FIELDS:
                n["field"] = codes.NARROWING_FIELDS[r]
            narrowed.append(n)
        out = {"answers": self.answers, "rerun_steps": self.rerun_steps,
               "human_answers": self.human_answers, "human_rerun_steps": self.human_rerun_steps,
               "narrowed": narrowed}
        if self.models is not None:
            out.update({"models": self.models, "efforts": self.efforts})
        return out


class LeaderResult:
    """What one call() produced. The caller (session B) applies it; leader never does.

    situation       the request's situation.
    called          False = D9 (escalate only), no session ran; every answer field is None.
    answer          LeaderAnswer value of the accepted answer, or None (failed / stop / quota).
    step            rerun target (answer rerun), else None.
    reason          LeaderReason value, or None.
    note            the leader's note ("" when none) — for leader-decision.md / comments only.
    recommendation  escalate only: {"answer", "step", "note"} (D15), else None.
    extra           the situation fields of the accepted answer (plan-gate: requirements,
                    missing_requirements, plan, close; done-gate: ac_verdicts, discoveries;
                    new comment: comments), a dropped empty list read as []; {} otherwise.
                    Stage 3: plan = {template, adjust, models, new_template_candidate}; done-gate
                    discoveries with title / duplicate_of + included_fixes; the leader-answer-s3
                    situations {defer, session} (+ close, blocked close-as-decided, K8-3); step-removal-request {skip_step}; pr-review
                    {reviews} — a field the call did not render reads as [] / None.
    attempts        sessions spawned by this call (0 when not called; 1 + format re-calls).
    cost_usd        the summed session cost (facts) of those sessions, or None if unknown.
    failed          None, or {"code": "output-format" | "session-limit", "detail": str|None}
                    (D12 → state.stop.leader_failed). detail = a LeaderFormatReason value.
    stop            None, or a mechanical StopReason value (judge-wrote-outside-outputs,
                    control-file, unsafe-path, infra-stop) — needs_human.
    quota_reset_at  epoch seconds of a short quota stop (≤ defaults.INFRA_WAIT_MAX_S): the
                    caller waits and calls again with the same situation (D12). Else None.
    allowed         the Allowed of the (last) session.
    sessions        [attempt or k, …] folder numbers of the sessions, in order.
    input           the leader-input.json object of the last session (None when not called).
    infra           with stop = infra-stop: {"detail": InfraReason value, "reset_at": epoch seconds (a
                    quota reset past the wait limit) or None} — state.stop.detail / reset_at from stage 4
                    (H8). None otherwise.
    Exactly one of {answer, failed, stop, quota_reset_at} is set when called is True.
    """

    def __init__(self, **fields):
        unknown = set(fields) - set(_RESULT_FIELDS)
        if unknown:
            raise TypeError(f"unknown LeaderResult fields {sorted(unknown)}")
        for k in _RESULT_FIELDS:
            setattr(self, k, fields.get(k))
        self.called = bool(self.called)
        self.note = self.note or ""
        self.extra = dict(self.extra or {})
        self.attempts = int(self.attempts or 0)
        self.sessions = list(self.sessions or [])
        outcomes = [self.answer is not None, self.failed is not None, self.stop is not None,
                    self.quota_reset_at is not None]
        if self.called and sum(outcomes) != 1:
            raise ValueError("a called LeaderResult carries exactly one of answer / failed / stop / quota_reset_at")
        if not self.called and any(outcomes):
            raise ValueError("an uncalled LeaderResult (D9) carries no outcome")
        if self.answer is not None and self.answer not in codes.LeaderAnswer.values():
            raise ValueError(f"unknown answer {self.answer!r}")
        if self.reason is not None and self.reason not in codes.LeaderReason.values():
            raise ValueError(f"unknown reason {self.reason!r}")
        if self.failed is not None and self.failed.get("code") not in codes.LEADER_FAILED_CODES:
            raise ValueError(f"bad failed code {self.failed!r}")
        if self.stop is not None and self.stop not in codes.StopReason.values():
            raise ValueError(f"unknown stop {self.stop!r}")
        if self.infra is not None and (self.stop != SR.INFRA_STOP.value or set(self.infra) != {"detail", "reset_at"}
                                       or self.infra["detail"] not in codes.STOP_DETAILS):
            raise ValueError(f"bad infra {self.infra!r} (only with stop infra-stop)")

    def __repr__(self):
        return (f"LeaderResult(situation={self.situation!r}, called={self.called}, answer={self.answer!r}, "
                f"step={self.step!r}, failed={self.failed!r}, stop={self.stop!r})")


# --- pure parts (V2) ------------------------------------------------------------------------

def rerun_targets(situation, state, procedure, step, *, human=False, stage=2):
    """Rerun target step ids of `situation` (see Allowed.rerun_steps), in procedure order.

    `step` is the request's step. Check / op steps are never targets; plan is never a done-gate
    target (that is replan). `human` gives the human's list (no count narrowing).

    The list itself never depends on counters, so `human` returns the same list; the leader's
    rerun-count narrowing happens in allowed_answers. Exception to "check / op never": for
    soft-budget and new-collaborator-comment `step` is the NEXT step to run and is itself a
    target whatever its kind (rerun of it = go on from it, the stage-1 soft-budget meaning)."""
    if situation not in _situations(stage):
        raise ValueError(f"no leader rerun targets for situation {situation!r}")
    kinds = {s.id: s.kind for s in procedure.steps}
    order = [s.id for s in procedure.steps]
    if situation == SR.PLAN_GATE.value:
        t = defaults.PLAN_GATE_RERUN_TARGET
        return [t] if kinds.get(t) in _RERUNNABLE else []
    if step not in kinds:
        raise ValueError(f"step {step!r} is not in the procedure")
    before = [s for s in order[:order.index(step)] if kinds[s] in _RERUNNABLE]
    if situation == SR.DONE_GATE.value:
        return before
    if situation in _NEXT_STEP_SITUATIONS:
        return before + [step]
    return before + ([step] if kinds[step] in _RERUNNABLE else [])


def allowed_answers(situation, state, procedure, step, *, mode, analysis=None, decision_marker=False,
                    soft_acknowledged=False, origin_template=None, stage=2, templates=None, models=(),
                    efforts=(), skippable_steps=None, close_risk=False, bug_issue=None, test_change=False,
                    committed_analysis=None, switches=(), per_round=False, limit=None, human_plan=None, route_bug=False):
    """The Allowed of one call — a pure function of its arguments (table test: every cell).

    `analysis` = acparse.parse_analysis(...) for plan-gate (its type / split /
    prerequisite_open / risk fields drive TYPE_NOT_FEATURE, SPLIT_PROPOSED,
    PREREQUISITE_OPEN, RISK_HIGH — the acparse PLAN_REASON_* codes are the same strings).
    Counters come from state: counters.plan_rerun / done_rerun vs defaults.*_RERUN_MAX,
    steps[].on_fail_extra (ON_FAIL_RERUN_USED), `soft_acknowledged`, plan step done (PLAN_NOT_DONE).
    UNATTENDED_NO_DECISION applies when mode is unattended and not decision_marker.
    An empty rerun target list applies NO_RERUN_TARGET. The human lists lose only what lifecycle refuses
    the human too (K8-3 close-as-decided, HUMAN_NARROWING) — D17.
    Raises ValueError for a situation outside the stage's answer schemas or stage < 2.

    Stage 3 (codes.STAGE3_ALLOWED_ANSWERS): plan-gate reads `templates` (the usable ones of the
    request) against the analysis row (E2) instead of TYPE_NOT_FEATURE; `models` / `efforts` are
    the repository's allow-lists (E29), offered only where the answer can use them;
    step-removal-request loses `skip` when `skippable_steps` (catalog.skippable_steps) is empty.
    blocked (K8-3) has `close-as-decided` only while no developer step has run (statemachine.
    close_allowed — the human's row too), not with `close_risk` (_close_risk), and unattended only
    with a decision marker (D18). 1.2.0 D1: `committed_analysis` (_committed_analysis — the engine's call passes it)
    is the fact policy.judgment reads that from; `close_risk` True without it reads as an unreadable one.
    Readiness E4 (rule 1): plan-gate loses `plan` when `bug_issue` is given (a bug Issue — history.bug_evidence)
    in a defaults.BUG_GUARD_MODES mode and none of the templates the analysis row offers is in
    `bug_issue["repro_templates"]` (BUG_WITHOUT_REPRO): rerun analyze and escalate stay.
    1.2.0 A3: `test_change` (features.allow-test-change in effect — _test_change_on): a `changes: tests-only` analysis
    keeps the templates that freeze the base tests in stage 3 too (_row_templates) — TESTS_ONLY_FROZEN no longer
    applies: their test changes are disclosed, not refused at verification-frozen.
    1.5.7 D2 P7: `route_bug` (features.bug-route in effect — _bug_route_on): a bug whose fix changes no production
    code has its routed row when one of it can run (template_row, _row_templates) — no bug-without-repro-red then (the switch needs
    risk-to-leader, whose policy row takes that narrowing off).

    `narrowed` lists every rule that applies with the answers of the leader's row it removes
    (two rules may name the same answer — both are listed); a rule that removes nothing of the
    row is not listed (a field rule, codes.NARROWING_FIELDS, is). `origin_template` does not narrow answers (it narrows the plan-gate
    template enum — see call / check_answer); it is accepted for the contract signature.

    1.2.0 D1 (plan-e-3 §2.3, migration-plan ③-d): the rows and which narrowing rule applies are policy.judgment's
    (answers / narrowed, both seats) — this function computes the conditions that are not a judgment (counts,
    templates, rerun targets, defer, skippable steps, follow-ups: _narrow_conditions / _narrow_conditions_s3 give
    those only) and the facts the policy judges from (the analysis, the irreversible record, the decision marker,
    close_allowed, close_risk, the bug fact, the plan step, the soft answer). `switches`: the ③ rule switches in
    effect (_allowed_fields) — with risk-to-leader (stage 3+) the policy's switched values: a risk-high analysis of
    no level-3 kind keeps plan / rerun / close-as-decided from stage 3, split-proposed / prerequisite-open /
    bug-without-repro-red remove nothing (plan-e-3 §2.2 ③-d).
    1.2.0 L2: `per_round` (features.leader-limits in effect — _leader_limits_on): the follow-ups cap counts this review
    round's leader follow-ups (statemachine.round_used), not the Issue's follow-up rows. `limit` (limit-reached): the
    stop's limit record — `split` stays only for the catalog-adds cap while the round's follow-ups are under theirs
    (NO_SPLIT), and the human's row and rerun targets are those of the stop it came from (escalate hands that stop
    back, statemachine.to_human).
    1.5.7 A P1: `human_plan` (plan-gate, with policy.judgment.PLAN_DECISION_REUSE among `switches` — _allowed_fields):
    policy.judgment.plan_reuse's verdict on the person's earlier plan decision — risk-high then removes only
    close-as-decided (the table's switched.plan-decision-reuse), so the leader is called instead of D9.
    """
    if isinstance(stage, bool) or not isinstance(stage, int) or stage < 2:
        raise ValueError(f"leader answers exist from stage 2 (got stage {stage!r})")
    if situation not in _situations(stage):
        raise ValueError(f"no leader call for situation {situation!r}")
    if mode not in codes.RunMode.values():
        raise ValueError(f"unknown run mode {mode!r}")
    targets = rerun_targets(situation, state, procedure, step, stage=stage)
    holds = _narrow_conditions(situation, state, procedure, mode, analysis, decision_marker,
                               soft_acknowledged, targets, step=step)
    bug = False
    if stage >= 3:
        holds = _narrow_conditions_s3(holds, situation, state, analysis, templates, origin_template,
                                      skippable_steps, stage=stage, test_change=test_change, per_round=per_round,
                                      limit=limit, route_bug=route_bug)
        bug = situation == SR.PLAN_GATE.value and bug_blocks_plan(
            bug_issue, mode, _row_templates(analysis, templates, origin_template, stage=stage, test_change=test_change,
                                            route_bug=route_bug))
    facts = {"stage": stage, "seat": judgment.LEADER, "mode": mode, "analysis": analysis,
             "irreversible": (state or {}).get("irreversible"), "decision_marker": decision_marker,
             "close_allowed": statemachine.close_allowed(state),
             "committed_analysis": UNREADABLE if close_risk and committed_analysis is None else committed_analysis,
             "bug_without_repro": bug,
             "plan_done": _step_status(state, defaults.REPLAN_TARGET) == codes.StepStatus.DONE.value,
             "soft_answered": soft_acknowledged, "holds": sorted(holds), "switches": tuple(switches),
             "human_plan": human_plan if situation == SR.PLAN_GATE.value else None}
    answers = judgment.answers(situation, facts)
    narrowed = judgment.narrowed(situation, facts)
    human = limit["from"] if situation == SR.LIMIT_REACHED.value and limit else situation          # 1.2.0 L2
    hfacts = dict(facts, seat=judgment.HUMAN)
    if human != situation:
        hfacts["holds"] = [h for h in facts["holds"] if human in codes.NARROWING_SITUATIONS.get(h, ())]
    row = judgment.answers(human, hfacts)   # D17: what lifecycle gives the human
    human_targets = rerun_targets(human, state, procedure, step, human=True, stage=stage)
    fields = {}
    if stage >= 3:
        offered = _session_offered(situation, answers, origin_template)
        fields = {"models": models if offered else (), "efforts": efforts if offered else ()}
    return Allowed(answers,
                   targets if A.RERUN.value in answers else [],
                   row,
                   human_targets if A.RERUN.value in row else [],
                   narrowed, **fields)


def bug_blocks_plan(bug_issue, mode, offered):
    """Readiness E4 rule 1 (#1910): True when a plan of the `offered` templates ([{"name", …}] or names) would
    take a bug Issue onto a template without repro-red — the leader may not choose it (a human may)."""
    if not bug_issue or not bug_issue.get("evidence") or mode not in defaults.BUG_GUARD_MODES or not offered:
        return False
    names = [t["name"] if isinstance(t, dict) else t for t in offered]
    return not set(names) & set(bug_issue.get("repro_templates") or ())


def _session_offered(situation, answers, origin_template):
    """May this stage-3 answer name a model / effort? plan-gate `plan.models` (layer 4) — not for an
    Issue that already runs its template (L22: no new revision, so no adjusting either) — and the
    `session` of a needs_leader rerun (layer 5, E28)."""
    if situation == SR.PLAN_GATE.value:
        return A.PLAN.value in answers and origin_template is None
    return codes.STAGE3_LEADER_ANSWER_SCHEMAS[situation] == _S3_ENVELOPE and A.RERUN.value in answers


BUG_ROUTE = "bug-route"
"""1.5.7 D2 P7: the switch (features.KNOWN) of a bug's row when its fix changes no production code (template_row)."""

BUG_ROUTES = {
    codes.Changes.TESTS_ONLY.value: (codes.AnalysisType.REFACTOR.value, codes.SafetyNet.NONE.value),
    codes.Changes.DOCS_ONLY.value: (codes.AnalysisType.FEATURE.value, codes.SafetyNet.NONE.value),
    codes.Changes.CONFIG_ONLY.value: (codes.AnalysisType.FEATURE.value, codes.SafetyNet.NONE.value),
}
"""1.5.7 D2 P7 (omc #706): a `type: bug` analysis whose `changes` says the fix changes no production code → the
(type, safety_net) whose row it is offered instead of bug's. The bug template proves a fix with a new test that is red
on the base and that the fix leaves alone; with only existing tests changing, the defect's only reproduction may be the
file the fix changes (1.5.3 N6: refactor, its existing tests the net); a fix of documents or configuration alone
(docs-only / config-only — with features.stage-select only) leaves every test as it was, so nothing can turn green
(1.1.6 / 1.1.14: documents and configuration are `feature`; refactor would freeze CI and test configuration)."""


def bug_route(analysis):
    """1.5.7 D2 P7: the (type, safety_net) of BUG_ROUTES a `type: bug` analysis is routed to by its `changes`, or None
    (not a bug, or a fix that changes production code, or no `changes`)."""
    if not isinstance(analysis, dict) or analysis.get("type") != codes.AnalysisType.BUG.value:
        return None
    return BUG_ROUTES.get(analysis.get("changes"))


def template_row(analysis, route_bug=False):
    """The TYPE_TEMPLATES row of an analysis (codes.templates_for of its type and safety_net). 1.5.7 D2 P7: with
    `route_bug` (features.bug-route in effect) a bug whose fix changes no production code (bug_route) has the row of
    its BUG_ROUTES entry — refactor's for tests-only (its existing tests the net, verification-frozen discloses their
    change), feature's for docs-only / config-only; no repro-red in either. driver._type_templates offers both rows'
    templates; _row_templates falls back to bug's when none of the routed row can run (taken out, unusable, or the
    Issue already runs bug)."""
    to = bug_route(analysis) if route_bug else None
    if to is not None:
        return codes.templates_for(*to)
    return codes.templates_for(analysis["type"], analysis.get("safety_net") or codes.SafetyNet.NONE.value)


def _row_templates(analysis, templates, origin_template=None, stage=3, test_change=False, route_bug=False):
    """Stage 3 (E2): the usable templates this analysis may choose — the TYPE_TEMPLATES row of its
    type / safety_net, and only the Issue's own template when it already runs one (L22).

    `changes: tests-only` takes out the templates that freeze the base tests (1.2.0 C1) — in stage 3 only. From
    stage 4 (1.1.5, jli #283) they stay: the leader may plan one with `allow_test_changes` (check_answer refuses
    such a plan without it, _tests_only_plan_rules), so the narrowing tests-only-frozen no longer applies there.
    1.2.0 A3: with `test_change` (features.allow-test-change in effect) they stay in stage 3 too — verification-frozen
    discloses a test file's change instead of failing (plan-e-3 §2.2 ③-a `TESTS_ONLY_FROZEN`).
    1.5.7 D2 P7: with `route_bug` a bug whose fix changes no production code gets its routed row (template_row) when
    one of it is left after those rules; otherwise its own row, as before."""
    if not isinstance(analysis, dict) or "safety_net" not in analysis:
        raise ValueError("stage 3 plan-gate needs the analysis safety_net field (acparse.parse_analysis stage 3)")
    if templates is None:
        raise ValueError("stage 3 plan-gate needs the usable templates ([] when there is none)")

    def offered(row):
        got = [t for t in templates if t["name"] in row and origin_template in (None, t["name"])]
        if analysis.get("changes") == codes.Changes.TESTS_ONLY.value and stage < codes.STAGE4 and not test_change:
            got = [t for t in got if not _freezes_tests(t)]      # 1.2.0 C1: it would block at verification-frozen
        return got

    if route_bug and bug_route(analysis):
        routed = offered(template_row(analysis, route_bug=True))
        if routed:
            return routed
    return offered(codes.templates_for(analysis["type"], analysis["safety_net"]))


def routed_bug(analysis, offered, route_bug=False):
    """1.5.7 D2 P7: True when the plan gate offers a bug its routed row (template_row; `offered`: the templates
    _row_templates gave, dicts or names)."""
    names = {t["name"] if isinstance(t, dict) else t for t in offered or ()}
    return bool(route_bug and bug_route(analysis)
                and names & set(template_row(analysis, route_bug=True)))


def _freezes_tests(template):
    """1.2.0 C1: the template has the plugin run verification-frozen (its step id is the command name in every
    shipped template — refactor, refactor-net)."""
    return codes.PluginCommand.VERIFICATION_FROZEN.value in (template.get("steps") or ())


def _proves_repro(template):
    """1.5.3 N6: the template runs an evidence command (codes.EVIDENCE_COMMANDS). Asked only of a template in a
    `type: bug` row, whose one template (bug) proves with repro-red — no step name here (architecture baseline)."""
    return not codes.EVIDENCE_COMMANDS.isdisjoint(template.get("steps") or ())


TEST_CODE_DEFECT_NOTE = (
    "the analysis says type: bug with changes: tests-only — a template with repro-red runs the reproduce step's test "
    "files as they are at HEAD on the recorded base and needs them red: when the defect is the test code itself (a "
    "test's wait, isolation or order, or an expected value, golden or snapshot out of date; production behaviour "
    "right and unchanged), the fix changes that very file and repro-red can never be red after it — rerun analyze "
    "naming type: refactor, safety_net: none (the existing tests changed and declared); an out-of-date expectation "
    "only when the Issue or what it cites says today's output is the intended one, otherwise which side to change is "
    "a human's decision (escalate); a defect in production code, or in a shared test helper a new reproduction test "
    "can show, keeps bug")
"""1.5.3 N6 (omc #706: bug template, the flaky test was the reproduction and the fix, reproduce 5 times, then a
human's reclassification as refactor): leader.templates_note's line for a tests-only bug analysis. 1.5.6 A1: the
same line names an out-of-date expected value, golden or snapshot (the reproduce step may not change a golden, and
the fix would change the expectation that shows the defect) — with the condition that tells it from an intended
production change. 1.5.7 D2 P7: not with features.bug-route in effect when the refactor row is offered
(TESTS_ONLY_BUG_NOTE instead)."""

TESTS_ONLY_BUG_NOTE = (
    "the analysis says type: bug with changes: tests-only — the engine offers the refactor template in place of bug "
    "(features.bug-route): only existing test files change, and when the defect is the test code itself (a "
    "test's wait, isolation or order, or an expected value, golden or snapshot out of date) the bug template's "
    "repro-red would run the very file the fix changes and could never be red after it. Plan it: the existing tests are "
    "the net, the developer declares fix-without-repro and each changed test, the pull request lists both. An "
    "out-of-date expectation only when the Issue or what it cites says today's output is the intended one, otherwise "
    "which side to change is a human's decision (escalate); when the Issue asks for a production change after all, "
    "rerun analyze naming the changes")
"""1.5.7 D2 P7 (ops/v157-q-report.md §3 P7, omc #706): leader.templates_note's line when a tests-only bug is offered
the refactor row (routed_bug)."""

NO_PRODUCTION_BUG_NOTE = (
    "the analysis says type: bug with changes: {changes} — the engine offers the feature template in place of bug "
    "(features.bug-route): the fix changes no code or test, so no test can be red before it and green after it, and "
    "the bug template's repro-red could never pass. Plan it: the developer declares fix-without-repro, the pull request "
    "lists it; when a test should show the defect after all, rerun analyze naming the changes")
"""1.5.7 D2 P7: leader.templates_note's line when a docs-only / config-only bug is offered the feature row (BUG_ROUTES —
the same kind as TESTS_ONLY_BUG_NOTE's: the bug template's evidence cannot exist for the declared change)."""


def _counter(state, name):
    """counters.<name> of the current counter round (1.1.6 F2: a PR-review round or a human's rerun / replan opens
    one — statemachine.counter_used)."""
    c = state.get("counters") or {}
    for key in (name, f"{name}_base"):
        v = c.get(key, 0)
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise ValueError(f"state counters.{key} is not a count: {v!r}")
    return statemachine.counter_used(state, name)


def _step_status(state, step_id):
    for s in state.get("steps") or ():
        if s.get("id") == step_id:
            return s.get("status")
    return None


HUMAN_NARROWING = (codes.NarrowReason.SOFT_BUDGET_RERUN_USED.value, codes.NarrowReason.PLAN_NOT_DONE.value,
                   codes.NarrowReason.NO_SKIPPABLE_STEP.value)
"""The narrowing rules lifecycle.allowed_answers applies to the human's answer too (the one soft-budget rerun per
round, replan only after a done plan) — so a recommendation never names an answer the human's resume refuses
(#2037: the leader recommended `rerun fix` after the Issue's one on-fail rerun, and `resume --answer rerun` was
refused). 1.1.6 (F2): the on-fail-exceeded rerun is the leader's once per step and round only — a human's rerun
opens a new counter round, so ON_FAIL_RERUN_USED no longer narrows the human's row. 1.2.0 H1: no `skip` at a
step-removal-request with no skippable step (lifecycle.skippable_steps) — the human's skip names one, else refused."""


def _narrow_conditions(situation, state, procedure, mode, analysis, decision_marker, soft_acknowledged,
                       targets, step=None):
    """The narrowing rules that are not a judgment and hold (scope D7, D14: the counts, no rerun target) — the
    `holds` of policy.judgment (1.2.0 D1: the analysis rules, the decision marker, the soft answer and the plan step
    are judged there, from the facts allowed_answers gives it)."""
    N = codes.NarrowReason
    out = set()
    if situation == SR.PLAN_GATE.value:
        if not isinstance(analysis, dict):
            raise ValueError("plan-gate narrowing needs the parsed analysis (acparse.parse_analysis)")
        if _counter(state, "plan_rerun") >= limitsmod.value("plan-gate-rerun"):
            out.add(N.PLAN_RERUN_USED.value)
    if situation == SR.DONE_GATE.value and _counter(state, "done_rerun") >= limitsmod.value("done-gate-rerun"):
        out.add(N.DONE_RERUN_USED.value)
    if situation == SR.ON_FAIL_EXCEEDED.value and any(
            s.get("id") == step and statemachine.on_fail_extra_used(s) >= limitsmod.value("on-fail-rerun")
            for s in state.get("steps") or ()):
        out.add(N.ON_FAIL_RERUN_USED.value)      # 1.1.6 (F2): once per step and counter round (grant_rerun)
    if situation in codes.NARROWING_SITUATIONS[N.NO_RERUN_TARGET.value] and not targets:
        out.add(N.NO_RERUN_TARGET.value)
    return out


def _narrow_conditions_s3(out, situation, state, analysis, templates, origin_template, skippable_steps, stage=3,
                          test_change=False, per_round=False, limit=None, route_bug=False):
    """`out` (the stage-2 conditions) with the stage-3 rules that are not a judgment added (scope §2.1, §2.4, §2.5:
    templates, skippable steps, follow-ups, defer). 1.2.0 D1: the risk-high lift (risk_after_merge_only,
    risk_is_leaders) is policy.judgment's."""
    N = codes.NarrowReason
    out = set(out)
    if situation == SR.PLAN_GATE.value:
        usable = _row_templates(analysis, templates, origin_template, stage=stage, test_change=test_change,
                                route_bug=route_bug)
        if not codes.templates_for(analysis["type"], analysis["safety_net"]):
            out.add(N.NO_TEMPLATE_FOR_TYPE.value)
        elif not usable and analysis.get("changes") == codes.Changes.TESTS_ONLY.value and \
                _row_templates(dict(analysis, changes=None), templates, origin_template, stage=stage):
            out.add(N.TESTS_ONLY_FROZEN.value)          # 1.2.0 C1 (stage 3): a human decides (plan + --allow-test-change)
        elif not usable:
            out.add(N.TEMPLATE_UNUSABLE.value)
    elif situation == SR.STEP_REMOVAL_REQUEST.value:
        if skippable_steps is None:
            raise ValueError("step-removal-request needs the skippable steps ([] when there is none)")
        if not skippable_steps:
            out.add(N.NO_SKIPPABLE_STEP.value)
    elif situation == SR.DONE_GATE.value and _followups_used(state, per_round) >= limitsmod.value("followups"):
        out.add(N.FOLLOWUP_CAP.value)
    if situation in codes.NARROWING_SITUATIONS[N.DEFER_USED.value] and _defer_used(state):
        out.add(N.DEFER_USED.value)
    if situation == SR.LIMIT_REACHED.value and limit and (
            limit.get("cap") != codes.LIMIT_REACHED_FROM[SR.STEP_ADD_LIMIT.value]
            or _followups_used(state, True) >= limitsmod.value("followups")):
        out.add(N.NO_SPLIT.value)                 # 1.2.0 L2: only held-back steps split off, within the follow-ups cap
    return out


IRR_HUMAN_AFTER_MERGE = "human-after-merge"


def risk_after_merge_only(state, analysis):
    """1.0.4 (audit C, word_app #2039): True when a `risk: high` analysis is high only because of work a person does
    by hand after the merge — then the plan-gate goes to the leader instead of straight to a human (RISK_HIGH does
    not apply). All of: the analysis says `risk_scope: human-after-merge`; no prerequisite is open; the Issue's
    irreversible record has at least one item and every item is a role's code the role said a person does after
    the merge (`by: human-after-merge`, so the engine approved it without asking) — a path rule, a `by: engine`
    item or an item a human had to answer keeps the risk a human's. Fail-closed: anything else (no record, an
    unknown shape) is False. The analysis field alone never lifts it. 1.2.0 D1: policy.judgment's rule (the stage-3
    level of "risk" — 2 only by this lift)."""
    if not isinstance(analysis, dict) or analysis.get("risk") != codes.Risk.HIGH.value:
        return False
    irr = state.get("irreversible") if isinstance(state, dict) else None
    return judgment.level(judgment.RISK, {"stage": 3, "analysis": analysis, "irreversible": irr}) == \
        judgment.table()["levels"][judgment.LEADER]


def risk_is_leaders(analysis):
    """1.1.6 (F1, the plan-gate's first human stop in the records — 13 of 13 answered `plan` / `rerun analyze`): a
    `risk: high` analysis whose `risk_kinds` names no judgment-level-3 kind (codes.HUMAN_RISK_KINDS: data migration,
    external publishing, security weakening, public API break) is the leader's to plan from stage 4 — touching
    authentication code, personal data, an open prerequisite (PREREQUISITE_OPEN still takes `plan` away: the leader
    reruns analyze when the work is in the base, or escalates) or "other". Fail-closed: no `risk_kinds` (an earlier
    analysis, or the requirements-engineer left it out) keeps RISK_HIGH. 1.2.0 D1: policy.judgment's rule (the
    stage-4 level of "risk" with no irreversible record — the kinds alone)."""
    if not isinstance(analysis, dict) or analysis.get("risk") != codes.Risk.HIGH.value:
        return False
    return judgment.level(judgment.RISK, {"stage": codes.STAGE4, "analysis": analysis}) == \
        judgment.table()["levels"][judgment.LEADER]


def _defer_used(state):
    """E30: the Issue's defer is spent (state keeps the deferred rows, not a count; the `defer` cap is 1). 1.2.0 L2:
    rows deferred since the review round opened (statemachine.round_used — the whole Issue without features.leader-limits'
    round counts)."""
    return int(bool(statemachine.round_used(state, "deferred_rows"))) >= limitsmod.value("defer")


def _recommendable(situation, allowed):
    """recommendation.answer choices: the human's row minus what a recommendation cannot carry."""
    gone = codes.RECOMMENDATION_REMOVED_ANSWERS.get(situation, ())
    return [a for a in allowed.human_answers if a not in gone]


def render_answer_schema(situation, allowed, ids=None, *, stage=2):
    """The --json-schema object of one call: the situation's template filled by schema.fill_enums.

    `ids` holds the situation's id lists: {"requirement_rows": ["R1", …], "templates": [names]}
    (plan-gate), {"ac_ids": [ints], "discovery_ids": ["D1", …]} (done-gate),
    {"comment_ids": [ints]} (new comment). Stage 3: every other codes.LEADER_SCHEMA_TOKENS token of
    the stage-3 template too. render.CLI_SCHEMA_DROP keys are dropped by render.
    Missing or unknown id lists → ValueError; fill_enums' own rules raise schema.SchemaError.
    """
    if situation not in _situations(stage):
        raise ValueError(f"no leader answer schema for situation {situation!r}")
    template = schema.load_schema(_situations(stage)[situation])
    values = {"{answers}": list(allowed.answers), "{rerun_steps}": list(allowed.rerun_steps),
              "{human_answers}": _recommendable(situation, allowed),
              "{human_rerun_steps}": list(allowed.human_rerun_steps)}
    ids = dict(ids or {})
    need = {t[1:-1] for t in schema.schema_tokens(template)} - {t[1:-1] for t in values}
    if _TC_BASES in need and _TC_BASES not in ids:
        ids[_TC_BASES] = []                     # 1.1.3: not given = not offered (the field is dropped)
    if set(ids) != need:
        raise ValueError(f"{situation}: id lists {sorted(need)} are needed, got {sorted(ids)}")
    for name, vals in ids.items():
        values["{" + name + "}"] = list(vals)
    return schema.fill_enums(template, values)


def check_answer(situation, answer, allowed, ids=None, *, checklist_acs=None, origin_template=None, stage=2,
                 inp=None, followups_made=(), test_change=False):
    """Check a structured answer; return [(LeaderFormatReason value, detail text)] (empty = ok).

    Order: lone surrogates (D9) and the rendered schema (ANSWER_SCHEMA, stop there) → the combination rules
    (RERUN_STEP_MISMATCH, ESCALATE_RECOMMENDATION_MISMATCH; any other answer needs step and
    recommendation null) → the situation rules (D5 plan-gate, D6 done-gate with
    `checklist_acs` = the AC ids manual-test-checklist.md references (acparse), D16 new
    comment, L22 `origin_template`). Free-text fields are never inspected (L20).

    `ids` as for render_answer_schema (the schema is rendered from it again here, so the check
    is exactly the schema the session got). The combination rule also binds the
    recommendation: its answer rerun ⇔ its step ≠ null. `checklist_acs` None (no readable
    checklist) means no AC is referenced — every `manual` verdict fails (fail-closed).

    Stage 3 adds the rules of the stage-3 fields, checked against `inp` — the leader-input.json
    object of the call (required from stage 3), so the rules use exactly the facts the leader saw.
    `followups_made`: the discovery ids this Issue already made a follow-up of (_followup_ids) —
    a PR re-entry judges them again and they do not count twice against the `followups` cap.
    1.2.0 A3: `test_change` (features.allow-test-change in effect): a tests-only plan of a template that freezes the
    base tests needs no `allow_test_changes` (_tests_only_plan_rules).
    """
    F = codes.LeaderFormatReason
    if _stage3(stage) and not isinstance(inp, dict):
        raise ValueError("a stage-3 answer is checked against its leader-input.json object")
    if answer is None:
        return [(F.NO_STRUCTURED_OUTPUT.value, "the session returned no structured output")]
    bad = schema.surrogate_errors(answer)            # D9: text that is no valid Unicode can go nowhere
    if bad:
        return [(F.ANSWER_SCHEMA.value, e) for e in bad[:_ERRORS_MAX]]
    rendered = render_answer_schema(situation, allowed, ids, stage=stage)
    if isinstance(answer, dict) and "allow_test_changes" in rendered.get("properties", {}) \
            and "allow_test_changes" not in answer:
        # 1.1.3: an answer in the 1.1.2 shape (no field) allows nothing — the same as null. The field is required
        # in the schema the session gets (§2.0), but absence must not turn every stage-4 answer written without it
        # (a recorded session, a resumed call) into an answer-schema failure and a re-call.
        answer = dict(answer, allow_test_changes=None)
    errs = schema.errors(answer, rendered)
    if errs:
        return [(F.ANSWER_SCHEMA.value, e) for e in errs[:_ERRORS_MAX]]
    out = []
    a = answer["answer"]
    if (a == A.RERUN.value) != (answer["step"] is not None):
        out.append((F.RERUN_STEP_MISMATCH.value, f"answer {a!r} with step {answer['step']!r}: "
                    "step is set exactly when the answer is rerun"))
    rec = answer["recommendation"]
    if (a == A.ESCALATE.value) != (rec is not None):
        out.append((F.ESCALATE_RECOMMENDATION_MISMATCH.value, f"answer {a!r}: recommendation is set "
                    "exactly when the answer is escalate"))
    if rec is not None and (rec["answer"] == A.RERUN.value) != (rec["step"] is not None):
        out.append((F.RERUN_STEP_MISMATCH.value, f"recommendation {rec['answer']!r} with step "
                    f"{rec['step']!r}: step is set exactly when the recommended answer is rerun"))
    if situation == SR.STEP_REMOVAL_REQUEST.value and (a == A.SKIP.value) != (answer["skip_step"] is not None):
        out.append((F.SKIP_STEP_MISMATCH.value, f"answer {a!r} with skip_step {answer['skip_step']!r}: "
                    "skip_step is set exactly when the answer is skip"))
    out += _test_change_rules(answer, inp)
    if _stage3(stage) and _situations(stage)[situation] == _S3_ENVELOPE:
        out += _session_rules(answer, inp) + _defer_rules(answer, inp)
        if (a == A.CLOSE_AS_DECIDED.value) != (answer.get("close") is not None):       # K8-3 (blocked)
            out.append((F.CLOSE_MISMATCH.value, "close is set exactly when the answer is close-as-decided"))
    ids = dict(ids or {})
    if situation == SR.PLAN_GATE.value:
        out += _covering(F.REQUIREMENTS_NOT_COVERING.value, "requirement row",
                         [r["row"] for r in answer["requirements"]], ids["requirement_rows"])
        if a == A.PLAN.value and (any(not r["covered"] for r in answer["requirements"])
                                  or answer["missing_requirements"]):
            out.append((F.PLAN_WITH_GAP.value, f"plan with {sum(not r['covered'] for r in answer['requirements'])} "
                        f"uncovered row(s) and {len(answer['missing_requirements'])} missing requirement(s): "
                        "a gap goes back to analyze (rerun) or to a human (escalate)"))
        plan = answer.get("plan")                   # dropped from the schema when there is no template
        if (a == A.PLAN.value) != (plan is not None):
            out.append((F.PLAN_MISMATCH.value, "plan is set exactly when the answer is plan"))
        if (a == A.CLOSE_AS_DECIDED.value) != (answer["close"] is not None):
            out.append((F.CLOSE_MISMATCH.value, "close is set exactly when the answer is close-as-decided"))
        if origin_template is not None and plan is not None and plan["template"] != origin_template:
            out.append((F.TEMPLATE_MISMATCH.value, f"this Issue already runs template {origin_template!r}"))
        if _stage3(stage) and plan is not None:
            out += _plan_rules(plan, inp)
            out += _tests_only_plan_rules(plan, answer, inp, stage, test_change)
            out += _additive_schema_plan_rules(plan, inp)                    # 1.5.7 D2 P1b
    elif situation == SR.DONE_GATE.value:
        verdicts = answer["ac_verdicts"]
        disc = answer.get("discoveries", [])        # dropped from the schema when there is none
        out += _covering(F.AC_NOT_COVERING.value, "AC", [v["ac"] for v in verdicts], ids["ac_ids"])
        out += _covering(F.DISCOVERIES_NOT_COVERING.value, "discovery", [d["id"] for d in disc],
                         ids["discovery_ids"])
        if _stage3(stage):
            out += _manual_reason_rules(verdicts)
            out += _summary_rules(answer.get("summary"), a)
            found = answer.get("findings", [])     # 1.2.0 L8: dropped from the schema when nothing is open
            out += _covering(F.FINDINGS_NOT_COVERING.value, "open finding", [x["id"] for x in found],
                             ids.get("finding_ids", []))
            out += _finding_rules(found, inp)
            out += _disposition_rules(disc, inp, followups_made, found)
            inc = [x["id"] for x in found if x["disposition"] == codes.FindingDisposition.INCLUDE.value]
            if a == A.APPROVE.value and inc:
                out.append((F.APPROVE_WITH_OPEN_FINDING.value, f"approve with open findings to include {inc}: a fix "
                            "for this PR is a rerun of the step that can make it (otherwise fixed, accept or followup)"))
            fixes = answer.get("included_fixes", [])
            out += _covering(F.FIXES_NOT_COVERING.value, "included fix", [x["id"] for x in fixes], ids["fix_ids"])
            foreign = [x["id"] for x in fixes if x["verdict"] == codes.FixVerdict.OUT_OF_SCOPE.value]
            if a == A.APPROVE.value and foreign:
                out.append((F.APPROVE_WITH_OUT_OF_SCOPE.value, f"approve with out-of-scope fixes {foreign}: rerun the "
                            "developer step to take them out, or escalate"))
        if a == A.APPROVE.value:
            deferred = human_deferred_acs(inp) | human_approved_acs(inp)    # 1.5.7 A P2, 1.5.8 A — off: empty
            unmet = [v["ac"] for v in verdicts if v["status"] == codes.AcVerdict.UNMET.value and v["ac"] not in deferred]
            if unmet:
                out.append((F.APPROVE_WITH_UNMET.value, "approve with unmet AC " + _ac_list(unmet)))
            inc = [d["id"] for d in disc if d["disposition"] == codes.DiscoveryDisposition.INCLUDE.value]
            if inc:
                out.append((F.APPROVE_WITH_INCLUDE.value, f"approve with discoveries to include {inc}: "
                            "a fix for this PR is `rerun implement`"))
            listed = set(checklist_acs or ())
            binary = ((inp or {}).get("done_gate") or {}).get("binary_unreviewed") or ()
            manual = [v["ac"] for v in verdicts if v["status"] == codes.AcVerdict.MANUAL.value
                      and v["ac"] not in listed and not _names_binary(v.get("evidence"), binary)]
            if manual:
                out.append((F.MANUAL_NOT_IN_CHECKLIST.value, "manual AC " + _ac_list(manual)
                            + " not referenced by the Manual Test Checklist"
                            + (" and its evidence names no file of binary_unreviewed" if binary else "")))
    elif situation == SR.NEW_COMMENT.value:
        comments = answer["comments"]
        out += _covering(F.COMMENTS_NOT_COVERING.value, "comment", [c["id"] for c in comments],
                         ids["comment_ids"])
        effects = {c["effect"] for c in comments}
        if a == A.CONTINUE.value and effects - {codes.CommentEffect.NONE.value}:
            out.append((F.CONTINUE_WITH_EFFECT.value, "continue although a comment has an effect"))
        if a == A.RERUN.value and codes.CommentEffect.ADDS_REQUIREMENT.value in effects \
                and answer["step"] != defaults.PLAN_GATE_RERUN_TARGET:
            out.append((F.ADDS_REQUIREMENT_NOT_ANALYZE.value, f"a comment adds a requirement: rerun "
                        f"{defaults.PLAN_GATE_RERUN_TARGET}, not {answer['step']!r}"))
    elif situation == SR.PR_REVIEW.value:
        reviews = answer.get("reviews", [])         # dropped when only commits are new (fast-forward)
        out += _covering(F.REVIEWS_NOT_COVERING.value, "review item", [x["id"] for x in reviews], ids["review_ids"])
        asked = [x["id"] for x in reviews if x["effect"] == codes.ReviewEffect.CHANGE_REQUEST.value]
        if a == A.CONTINUE.value and asked:
            out.append((F.CONTINUE_WITH_CHANGE_REQUEST.value, f"continue although {asked} asks for a change"))
    return out


def human_deferred_acs(inp):
    """1.5.7 A P2 (plan-notes-to-done-gate): the AC ids a person's plan-gate note deferred as far as the engine can bound it
    — the union of `done_gate.human_plan_decisions[].acs` of the call's input (present only with the switch on). An
    `unmet` verdict of one of them does not stop `approve`; whether the note really defers it is the leader's judgment
    (the done gate's human-deferral sentence), the engine only keeps every other AC out."""
    out = set()
    for d in ((inp or {}).get("done_gate") or {}).get("human_plan_decisions") or ():
        if isinstance(d, dict):
            out.update(a for a in d.get("acs") or () if isinstance(a, int) and not isinstance(a, bool))
    return out


def human_approved_acs(inp):
    """1.5.8 A (done-approval-reuse): the AC ids a person approved over `unmet` at this Issue's done gate before a PR
    review, as far as the engine can bound them — `done_gate.human_approval.unmet` of the call's input (present only with
    the switch on, and only while the analysis is the same). An `unmet` verdict of one of them does not stop `approve`;
    whether the review's changes leave the person's grounds standing is the leader's judgment (the done gate's
    human-approval sentence)."""
    got = ((inp or {}).get("done_gate") or {}).get("human_approval")
    if not isinstance(got, dict):
        return set()
    return {a for a in got.get("unmet") or () if isinstance(a, int) and not isinstance(a, bool)}


def _names_binary(evidence, binary):
    """1.5.7 D (H7, decided 12-23): a done-gate `manual` verdict the checklist does not reference is allowed only when
    its `evidence` names a changed binary file no review opened (done_gate.binary_unreviewed, stage 3+) — the one
    thing no role in the sandbox could judge; the pull request lists the file for a person to open. Any other
    `manual` still needs the checklist (or a registered outside check, manual_refs). 1.5.13 W2: named as a whole path
    (globs.names_path — `img/a.png.bak` or `oldimg/a.png` does not name `img/a.png`), as the instruction asks
    ("its path as listed")."""
    text = evidence if isinstance(evidence, str) else ""
    return any(isinstance(p, str) and globs.names_path(text, p) for p in binary)


def manual_reason_problems(verdicts):
    """E5: the AC ids whose `why_not_automated` breaks "set (not blank) exactly when status is manual" — a
    `manual` verdict without a reason, or a reason on a `met` / `unmet` one. Presence only: the reason is free
    text the engine never reads (L20); whether the design proposed an automated check, and whether the reason
    holds, is the leader's judgement (tasks/leader-stage3/done-gate.md)."""
    bad = []
    for v in verdicts or ():
        if not isinstance(v, dict):
            continue
        why = v.get("why_not_automated")
        filled = isinstance(why, str) and bool(why.strip())
        if (v.get("status") == codes.AcVerdict.MANUAL.value) != filled:
            bad.append(v.get("ac"))
    return bad


def _manual_reason_rules(verdicts):
    bad = manual_reason_problems(verdicts)
    if not bad:
        return []
    return [(codes.LeaderFormatReason.MANUAL_REASON_MISMATCH.value, f"why_not_automated of AC {bad}: set (not blank) "
             "exactly when the status is manual — say why no automated check proves it, and why a check the design "
             "documents proposed was not taken; null for met / unmet")]


def _summary_rules(summary, answer):
    """The done-gate `summary` (the top of a stage-4 PR body): at most PR_SUMMARY_LINES_MAX lines, none blank, and at
    least one for an approve. Its words are free text the engine never reads (L20)."""
    lines = list(summary or ())
    most = defaults.PR_SUMMARY_LINES_MAX
    if len(lines) <= most and all(isinstance(x, str) and x.strip() for x in lines) \
            and (lines or answer != A.APPROVE.value):
        return []
    return [(codes.LeaderFormatReason.SUMMARY_INVALID.value, f"summary has {len(lines)} line(s): 1 to {most} lines, "
             f"none blank, are needed for {answer!r} (at most {most} for any answer)")]


def _twice(items):
    return sorted({i for i in items if items.count(i) > 1})


def _plan_rules(plan, inp):
    """E12: what the plan schema cannot say about `adjust` and `models`."""
    F = codes.LeaderFormatReason
    out = []
    name = plan["template"]
    steps = [s for t in inp["plan_gate"]["templates"] if t["name"] == name for s in t["steps"]]
    adds = [a["step"] for a in plan.get("adjust", [])]
    if _twice(adds):
        out.append((F.ADJUST_INVALID.value, f"adjust adds step(s) more than once: {_twice(adds)}"))
    there = sorted(set(adds) & set(steps))
    if there:
        out.append((F.ADJUST_INVALID.value, f"template {name!r} already has step(s) {there}"))
    used, most = inp["counters"]["catalog_adds"], inp["counters"]["catalog_adds_max"]
    if adds and used + len(adds) > most:
        out.append((F.ADJUST_INVALID.value, f"adjust adds {len(adds)} step(s); {used} of at most {most} "
                    "catalog steps are already used"))
    drops = list(plan.get("drop") or ())                    # 1.2.0 L6: only with features.stage-select (schema)
    if drops:
        ok = next((t["droppable"] for t in ((inp["plan_gate"].get("stage_select") or {}).get("templates") or ())
                   if t["name"] == name), [])
        if _twice(drops):
            out.append((F.ADJUST_INVALID.value, f"drop names step(s) more than once: {_twice(drops)}"))
        if sorted(set(drops) - set(ok)):
            out.append((F.ADJUST_INVALID.value, f"drop names step(s) {sorted(set(drops) - set(ok))}, which template "
                        f"{name!r} does not let the leader drop (only {ok or 'none'})"))
    out += _human_decision_rules(plan, inp, steps, adds)
    named = [m["step"] for m in plan.get("models", [])]
    if _twice(named):
        out.append((F.MODELS_INVALID.value, f"models names step(s) more than once: {_twice(named)}"))
    foreign = sorted(set(named) - set(steps))
    if foreign:
        out.append((F.MODELS_INVALID.value, f"models names step(s) {foreign}, which template {name!r} does not have"))
    return out


def _human_decision_rules(plan, inp, steps, adds):
    """1.5.7 A P1: a plan made on a person's earlier decision (plan_gate.human_decision) keeps what that person decided —
    the template they named when it is offered, and every step they added (`--add`) that the catalog still offers and
    the chosen template does not already run. A step the catalog no longer offers is not asked for (nothing can add it)."""
    hd = (inp.get("plan_gate") or {}).get("human_decision")
    if not hd:
        return []
    F = codes.LeaderFormatReason
    out = []
    offered = [t["name"] for t in inp["plan_gate"]["templates"]]
    if hd.get("template") in offered and plan["template"] != hd["template"]:
        out.append((F.ADJUST_INVALID.value, f"the person's plan decision ({hd['at']}) named template "
                    f"{hd['template']!r}, not {plan['template']!r}"))
    usable = {c["id"] for c in inp["plan_gate"].get("catalog") or () if c.get("usable")}
    missing = [x for x in hd.get("add") or () if x in usable and x not in steps and x not in adds]
    if missing:
        out.append((F.ADJUST_INVALID.value, f"the person's plan decision ({hd['at']}) added step(s) {missing}: "
                    "keep them in adjust"))
    return out


def _additive_schema_plan_rules(plan, inp):
    """1.5.7 D2 P1b: a `plan` of an analysis the additive-schema switch lifted to the leader (plan_gate.additive_schema)
    adds every one of its `steps` (data-design, data-review) in `adjust` unless the template has it — the schema is
    designed and its migration reviewed by the database role. Refused otherwise (ADJUST_INVALID)."""
    add = (inp.get("plan_gate") or {}).get("additive_schema")
    if not add:
        return []
    name = plan["template"]
    steps = [s for t in inp["plan_gate"]["templates"] if t["name"] == name for s in t["steps"]]
    adds = [a["step"] for a in plan.get("adjust", [])]
    missing = [s for s in add["steps"] if s not in steps and s not in adds]
    if not missing:
        return []
    return [(codes.LeaderFormatReason.ADJUST_INVALID.value,
             f"plan {name!r} of an additive-schema analysis without {missing} in adjust: a schema change the leader "
             "plans is designed and reviewed by the database role — add them (trigger and note naming the schema "
             "change), or escalate when they cannot be added")]


def _tests_only_plan_rules(plan, answer, inp, stage, test_change=False):
    """1.1.5 (jli #283): from stage 4, a `plan` of a template that freezes the base tests (verification-frozen) for an
    analysis that says `changes: tests-only` carries `allow_test_changes` — the base test files the Issue changes
    (issue-requires with the acceptance criterion that asks for it, or moved). Without one the plan would only block
    at verification-frozen (stage 3 takes such templates out instead — tests-only-frozen). Whether the entries hold
    is checked when the answer is applied (testchange.apply). 1.2.0 A3: with `test_change` (features.allow-test-change
    in effect) no rule — verification-frozen discloses the test files' changes, the done-gate leader judges them."""
    if stage < codes.STAGE4 or answer.get("allow_test_changes") or test_change:
        return []
    pg = inp.get("plan_gate") or {}
    if (pg.get("analysis") or {}).get("changes") != codes.Changes.TESTS_ONLY.value:
        return []
    name = plan["template"]
    if not any(t["name"] == name and _freezes_tests(t) for t in pg.get("templates") or ()):
        return []
    return [(codes.LeaderFormatReason.TEST_CHANGES_INVALID.value,
             f"plan {name!r} for changes: tests-only without allow_test_changes: the template freezes the base tests "
             "(verification-frozen) — name each base test file the Issue changes (basis issue-requires with the "
             "acceptance criterion that requires the change), or escalate when no criterion requires it")]


def _disposition_rules(disc, inp, made, findings=()):
    """E19: what the schema cannot say about the dispositions. 1.2.0 L8: an open finding's `followup` (`findings`) counts
    against the same per-Issue cap."""
    F, D = codes.LeaderFormatReason, codes.DiscoveryDisposition
    out = []
    follow = [d for d in disc if d["disposition"] == D.FOLLOWUP.value]
    bad = [d["id"] for d in disc if (d["disposition"] == D.FOLLOWUP.value) != (d["title"] is not None)]
    bad += [d["id"] for d in follow if d["title"] is not None and not d["title"].strip()]      # GitHub needs a title
    if bad:
        out.append((F.FOLLOWUP_TITLE_MISMATCH.value, f"{bad}: title is set exactly when the disposition is followup"))
    bad = [d["id"] for d in disc if (d["disposition"] == D.DUPLICATE.value) != (d["duplicate_of"] is not None)]
    if bad:
        out.append((F.DUPLICATE_MISMATCH.value, f"{bad}: duplicate_of is set exactly when the disposition is duplicate"))
    out += _same_as_rules(disc)
    used, most = inp["counters"]["followups"], inp["counters"]["followups_max"]
    new = ({d["id"] for d in follow} | {x["id"] for x in findings
                                        if x["disposition"] == codes.FindingDisposition.FOLLOWUP.value}) - set(made)
    if new and used + len(new) > most:
        out.append((F.FOLLOWUP_OVER_CAP.value, f"{len(new)} new follow-up(s); {used} of at most {most} per Issue are "
                    "already made: make the others ignore or duplicate"))
    return out


_FIXED_AT = re.compile(r"\A(.+):([1-9][0-9]*)\Z")


def _finding_rules(found, inp):
    """1.2.0 L8: what the schema cannot say about an open finding's disposition — `fixed_at` set exactly for fixed, as
    `<path>:<line>` with a path the branch changes (done_gate.changed_paths); `reason` (not blank) exactly for accept;
    `title` (not blank) exactly for followup. The words are the leader's (L20): the engine checks presence and the path
    only."""
    D = codes.FindingDisposition
    changed = set(((inp or {}).get("done_gate") or {}).get("changed_paths") or ())
    bad = []
    for x in found:
        d, at = x["disposition"], x.get("fixed_at")
        if (d == D.FIXED.value) != (at is not None):
            bad.append(f"{x['id']}: fixed_at is set exactly when the disposition is fixed")
        elif at is not None:
            m = _FIXED_AT.match(at.strip())
            if not m or m.group(1) not in changed:
                bad.append(f"{x['id']}: fixed_at {at!r} is no `<path>:<line>` of a file this branch changes")
        for field, want in (("reason", D.ACCEPT.value), ("title", D.FOLLOWUP.value)):
            v = x.get(field)
            if (d == want) != (v is not None) or (v is not None and not v.strip()):
                bad.append(f"{x['id']}: {field} is set (not blank) exactly when the disposition is {want}")
    return [(codes.LeaderFormatReason.FINDING_DISPOSITION_MISMATCH.value, "; ".join(bad))] if bad else []


def _same_as_rules(disc):
    """C4 (B3-O3): `same_as` groups a discovery under another of the same answer that reports the same defect — the
    grouped one is `ignore`, the representative is another id, not `ignore` and not grouped itself (no chain, no
    cycle)."""
    D = codes.DiscoveryDisposition
    by = {d["id"]: d for d in disc}
    bad = []
    for d in disc:
        t = d.get("same_as")
        if t is None:
            continue
        if t == d["id"] or t not in by:
            bad.append(f"{d['id']}: same_as {t!r} is itself or no discovery of this answer")
        elif d["disposition"] != D.IGNORE.value:
            bad.append(f"{d['id']}: same_as with disposition {d['disposition']!r} — a grouped discovery is ignore")
        elif by[t].get("same_as") is not None:
            bad.append(f"{d['id']}: same_as {t}, which is grouped itself — name its representative")
        elif by[t]["disposition"] == D.IGNORE.value:
            bad.append(f"{d['id']}: same_as {t}, which is ignore — group under the discovery that carries the decision")
    return [(codes.LeaderFormatReason.SAME_AS_INVALID.value, "; ".join(bad))] if bad else []


_SESSION_REASONS = (codes.LeaderReason.STEP_TOO_LARGE.value, codes.LeaderReason.REPEATED_FAILURE.value,
                    codes.LeaderReason.OTHER.value)


def _session_rules(answer, inp):
    """E28 (layer 5): `session` only with rerun of a role step (a run has no model), for a model reason."""
    code = codes.LeaderFormatReason.MODELS_INVALID.value
    if answer.get("session") is None:
        return []
    if answer["answer"] != A.RERUN.value:
        return [(code, f"session with answer {answer['answer']!r}: it belongs to rerun")]
    out = []
    if answer["reason"] not in _SESSION_REASONS:
        out.append((code, f"session with reason {answer['reason']!r}: one of {', '.join(_SESSION_REASONS)}"))
    kinds = {x["id"]: x["kind"] for x in inp["steps"]}
    if answer["step"] is not None and kinds.get(answer["step"]) != _ROLE:
        out.append((code, f"session for step {answer['step']!r}, which is no role step"))
    return out


def _defer_rules(answer, inp):
    """E30: `defer` only with replan, at least one row, each once, never every row."""
    code, rows = codes.LeaderFormatReason.DEFER_INVALID.value, answer.get("defer")
    if rows is None:
        return []
    out = []
    if answer["answer"] != A.REPLAN.value:
        out.append((code, f"defer with answer {answer['answer']!r}: it belongs to replan (otherwise null)"))
    if not rows:
        out.append((code, "defer names no row: use null to defer nothing"))
    if _twice(rows):
        out.append((code, f"defer names row(s) more than once: {_twice(rows)}"))
    if not {x["row"] for x in inp["defer"]["requirement_rows"]} - set(rows):
        out.append((code, "defer names every row: that is close-as-decided or a human's decision (escalate)"))
    return out


def _test_change_rules(answer, inp=None):
    """1.1.3 (jli #274): what the schema cannot say about `allow_test_changes` — only with rerun / replan / plan,
    not empty (null allows nothing), each path once and a plain repository-relative file path, `ac` set exactly
    when the basis is issue-requires, `reason` not blank. Whether a `moved` file's lost lines really are in
    another test file is an engine fact checked when the answer is applied (driver._leader_test_changes →
    testchange.apply). 1.1.6 (F9): the `ac` must be one of the AC ids the input showed (plan_gate / done_gate /
    stopped `acs`) — a wrong id is a format error the session corrects, not a human stop."""
    items = answer.get("allow_test_changes")
    if items is None:
        return []
    bad = []
    if answer["answer"] not in codes.TEST_CHANGE_ANSWERS:
        bad.append(f"allow_test_changes with answer {answer['answer']!r}: it goes with "
                   f"{' / '.join(codes.TEST_CHANGE_ANSWERS)} (otherwise null)")
    if not items:
        bad.append("allow_test_changes names no file: use null to allow nothing")
    paths = [x["path"] for x in items]
    if _twice(paths):
        bad.append(f"allow_test_changes names file(s) more than once: {_twice(paths)}")
    for x in items:
        p = x["path"]
        if not p or p.startswith("/") or "\\" in p or any(seg in ("", ".", "..") for seg in p.split("/")) \
                or globs.is_glob(p) or any(ord(c) < 32 for c in p):
            bad.append(f"{p!r}: one plain repository-relative file path")
        if (x["basis"] == codes.TestChangeBasis.ISSUE_REQUIRES.value) != (x["ac"] is not None):
            bad.append(f"{p}: ac is set exactly when the basis is issue-requires")
        if not x["reason"].strip():
            bad.append(f"{p}: reason is blank")
        known = _input_acs(inp)
        if x["ac"] is not None and known is not None and x["ac"] not in known:
            bad.append(f"{p}: acceptance criterion #{x['ac']} is not in the analysis (its ids: {_ac_list(known)})")
    return [(codes.LeaderFormatReason.TEST_CHANGES_INVALID.value, "; ".join(bad))] if bad else []


def _input_acs(inp):
    """The AC ids a call's leader-input.json shows (plan_gate / done_gate / stopped `acs`), or None (none shown)."""
    for key in ("plan_gate", "done_gate", "stopped"):
        sec = (inp or {}).get(key) if isinstance(inp, dict) else None
        if isinstance(sec, dict) and isinstance(sec.get("acs"), list):
            return sorted(a for a in sec["acs"] if isinstance(a, int))
    return None


def _test_change_bases(stage, situation, state=None):
    """The `{test_change_bases}` of a call: offered from stage 4 in codes.TEST_CHANGE_SITUATIONS, else none.
    1.1.6 (F9): a plan-gate before any developer step ran offers `issue-requires` only — nothing has been removed on
    the branch yet, so a `moved` entry would always be refused when applied."""
    if stage >= codes.STAGE4 and situation in codes.TEST_CHANGE_SITUATIONS:
        if situation == SR.PLAN_GATE.value and not (state or {}).get("developer_started"):
            return [codes.TestChangeBasis.ISSUE_REQUIRES.value]
        return codes.TestChangeBasis.values()
    return []


def _ac_list(ids):
    return ", ".join(f"#{n}" for n in ids)


def _covering(code, what, got, want):
    """Each id of `want` exactly once in `got` (schema enums already exclude unknown ids)."""
    counts = {}
    for g in got:
        counts[g] = counts.get(g, 0) + 1
    missing = [w for w in want if w not in counts]
    twice = [g for g, n in counts.items() if n > 1]
    extra = [g for g in counts if g not in set(want)]
    if not (missing or twice or extra):
        return []
    parts = []
    if missing:
        parts.append(f"missing {what}(s) {missing}")
    if twice:
        parts.append(f"{what}(s) more than once {twice}")
    if extra:
        parts.append(f"unknown {what}(s) {extra}")
    return [(code, "; ".join(parts) + f" — answer every {what} exactly once")]


def build_input(request, allowed, call_attempt, format_retry=0, errors=()):
    """The leader-input.json object (schemas/leader-input) of one session — V3.

    Collected mechanically from request.state / procedure, the attempt facts and results in
    request.paths and acparse. R / D ids are stable within the Issue. Free text is cut at
    defaults.LEADER_INPUT_TEXT_MAX with defaults.LEADER_INPUT_TRUNCATION_MARK. A judgment fact
    that cannot be collected (AC list, requirement map, step table, run exit codes) raises
    facts.FactMissing — the caller stops infra (fact-collection) and does not call (§9.3).

    `errors`: the rejected previous answer's [(LeaderFormatReason value, detail)] (or lines).
    A driver fact the situation needs and the request lacks → LeaderError; the object is
    validated against schemas/leader-input (failure → LeaderError, an engine bug).
    """
    r = request
    _check_request(r)
    if isinstance(call_attempt, bool) or not isinstance(call_attempt, int) or call_attempt < 1:
        raise ValueError(f"bad call attempt {call_attempt!r}")
    if isinstance(format_retry, bool) or not isinstance(format_retry, int) or format_retry < 0:
        raise ValueError(f"bad format retry {format_retry!r}")
    sit = r.situation
    if r.disclosure is not None and r.kind != codes.AttemptKind.CHECK.value:
        raise LeaderError("the disclosure is read at the done gate only (1.2.0 D4)")
    ctx = r.ctx
    head = _fact("head", gitops.head, ctx)
    analysis = _analysis_at(r, head, required=sit in (SR.PLAN_GATE.value, SR.DONE_GATE.value))
    prior = list(_prior_inputs(r.paths))
    fsit = _facts_situation(r)                 # 1.2.0 L2: limit-reached reads the stop it came from
    stopped = _stopped_section(r) if fsit in _STOPPED_SITUATIONS else None
    opened = _open_findings(r, prior) if sit == SR.DONE_GATE.value and r.stage >= 3 else []      # 1.2.0 L8
    names = _in_file_names(r, stopped, open_findings=bool(opened))
    _in_texts(r, names, opened)                # every needed driver text is there (LeaderError)
    obj = {
        "format": defaults.FORMAT,
        "issue": r.paths.issue,
        "stage": r.stage,
        "situation": sit,
        "call": {"kind": r.kind, "step": r.step, "attempt": call_attempt, "format_retry": format_retry,
                 "errors": [_clip(_error_line(e)) for e in errors][:_ERRORS_MAX]},
        "mode": r.mode,
        "allowed": allowed.to_json(),
        "docs": _docs(r, head, stopped),
        "in_files": names,
        "steps": _step_table(r),
        "counters": _counters(r),
        "cost": _cost(r),
        "plan_gate": None, "done_gate": None, "stopped": stopped, "budget": None, "comments": None,
    }
    if r.stage >= 3:
        obj.update({"defer": None, "removal": None, "add_limit": None, "pr_review": None})
        if _situations(r.stage)[sit] == _S3_ENVELOPE:
            obj["defer"] = _defer_section(r, allowed, analysis, prior)
    if sit == SR.PLAN_GATE.value:
        fields = ("type", "size", "risk", "split", "prerequisite_open") + (("safety_net",) if r.stage >= 3 else ())
        obj["plan_gate"] = {
            "analysis": dict({k: analysis[k] for k in fields},
                             **({"risk_scope": analysis.get("risk_scope")} if r.stage >= 3 else {}),
                             **({"changes": analysis["changes"]} if r.stage >= 3 and analysis.get("changes") else {}),
                             **({"risk_kinds": list(analysis["risk_kinds"])}
                                if r.stage >= 3 and analysis.get("risk_kinds") else {}),
                             **({"surfaces": list(analysis["surfaces"])}
                                if r.stage >= 3 and analysis.get("surfaces") else {})),
            "acs": list(analysis["acs"]),
            "requirement_rows": _requirement_rows(analysis, prior),
            "assumptions": [_clip(a) for a in analysis.get("assumptions") or []],
            "referenced_issues": _referenced(r),
            "templates": _templates(r, analysis),
            "decision_marker": bool(r.decision_marker),
        }
        if r.stage >= 3:
            obj["plan_gate"].update(_plan_gate_s3(r))
            if getattr(r, "methods", None) is not None:
                obj["plan_gate"]["methods"] = [dict(x) for x in r.methods]           # 1.2.0 R8b
            if getattr(r, "evidence", None) is not None:                             # 1.3.0 E1
                obj["plan_gate"]["evidence"] = json.loads(json.dumps(r.evidence))
            if getattr(r, "stage_select", None) is not None:                         # 1.2.0 L6
                obj["plan_gate"]["stage_select"] = json.loads(json.dumps(r.stage_select))
            if getattr(r, "health", None) is not None:                               # 1.4.0 H1
                obj["plan_gate"]["health"] = json.loads(json.dumps(r.health))
            if _plan_reuse_on(r):                                                     # 1.5.7 A P1
                obj["plan_gate"]["human_decision"] = _human_decision(r.human_plan)
            if additive_schema_lifted(r, analysis):                                   # 1.5.7 D2 P1b
                obj["plan_gate"]["additive_schema"] = _additive_schema_section(analysis)
            obj["plan_gate"]["current_template"] = r.current_template
            obj["plan_gate"]["templates_note"] = templates_note(analysis, obj["plan_gate"]["templates"],
                                                                obj["plan_gate"]["templates_unusable"],
                                                                r.current_template, stage=r.stage,
                                                                test_change=_test_change_on(r),
                                                                route_bug=_bug_route_on(r))
    elif sit == SR.DONE_GATE.value:
        obj["done_gate"] = _done_gate_section(r, head, analysis, prior, opened)
    elif sit == SR.SOFT_BUDGET.value:
        obj["budget"] = _budget_section(r)
    elif sit == SR.NEW_COMMENT.value:
        obj["comments"] = _comments_section(r, analysis)
    elif sit == SR.STEP_REMOVAL_REQUEST.value:
        obj["removal"] = _removal_section(r)
    elif fsit == SR.STEP_ADD_LIMIT.value:
        obj["add_limit"] = _add_limit_section(r)
    elif sit == SR.PR_REVIEW.value:
        obj["pr_review"] = _pr_review_section(r)
    if sit == SR.LIMIT_REACHED.value:
        obj["limit"] = _limit_section(r, obj["counters"])
    if r.disclosure is not None and obj["done_gate"] is None:
        raise LeaderError("the disclosure is read at the done gate only (1.2.0 D4)")
    try:
        schema.validate(obj, "leader-input")
    except schema.ValidationError as e:
        raise LeaderError(f"leader-input.json does not match its schema: {e}") from None
    return obj


# --- leader-input.json pieces (V3) ------------------------------------------------------------

def _human_decision(hp):
    """1.5.7 A P1: plan_gate.human_decision — the person's earlier plan decision (LeaderRequest.human_plan) as the input
    shows it: the reuse verdict, when, whether it was made before a rollback of this Issue, the note (cut), the template
    and the added steps it named, and how many criteria / which risk kinds it decided on against the analysis now."""
    return {"reuse": hp["reuse"], "at": hp["at"], "rolled_back": bool(hp.get("rolled_back")),
            "note": _clip(hp.get("note") or ""), "template": hp.get("template"), "add": list(hp.get("add") or ()),
            "acs": {"decided": hp["acs"]["decided"], "now": hp["acs"]["now"]},
            "risk_kinds": {"decided": list(hp["risk_kinds"]["decided"]), "now": list(hp["risk_kinds"]["now"])}}


_CHECK_SITUATIONS = (SR.PLAN_GATE.value, SR.DONE_GATE.value)


def _check_request(r):
    """Fail-closed request shape: stage ≥ 2, a known mode, the step in the procedure, and kind
    check exactly for plan-gate / done-gate on a step `check: <that situation>` (LeaderError)."""
    if isinstance(r.stage, bool) or not isinstance(r.stage, int) or r.stage < 2:
        raise LeaderError(f"no leader before stage 2 (stage {r.stage!r})")
    if r.mode not in codes.RunMode.values():
        raise LeaderError(f"unknown run mode {r.mode!r}")
    if r.step not in r.procedure.step_ids:
        raise LeaderError(f"step {r.step!r} is not in the procedure")
    check = r.situation in _CHECK_SITUATIONS
    if check != (r.kind == codes.AttemptKind.CHECK.value):
        raise LeaderError(f"situation {r.situation!r} is called with kind "
                          f"{'check' if check else 'leader'}, not {r.kind!r}")
    if check:
        p = r.procedure.step(r.step)
        if p.kind != codes.StepKind.CHECK.value or p.name != r.situation:
            raise LeaderError(f"step {r.step!r} is not a `check: {r.situation}` step")

def _need(r, name):
    """A stage-3 driver fact of the request (None = the driver did not collect it → LeaderError)."""
    value = getattr(r, name)
    if value is None:
        raise LeaderError(f"{r.situation}: the request has no {name}")
    return value


def templates_note(analysis, offered, unusable, current, stage=3, test_change=False, route_bug=False):
    """1.0.4: why the plan gate offers the templates it offers — one line per fact the leader cannot see in the
    lists alone ([] when the analysis' template is simply offered). Before this the input could hold
    `templates: []` without a word (word_app #2041: the Issue ran safety-net, a rerun analyze made it a
    feature, and only the running template was offered — none).
    1.1.5 (jli #283): from stage 4 a tests-only analysis keeps a template that freezes the base tests — the line
    says that its plan needs `allow_test_changes` (_tests_only_plan_rules). 1.2.0 A3: with `test_change`
    (features.allow-test-change in effect) such a template is offered in every stage and its line says the test changes
    are declared and judged instead (instructions.TEST_CHANGE_TEMPLATE_NOTE).
    1.5.3 N6 (omc #706): a `type: bug` analysis that says `changes: tests-only` gets TEST_CODE_DEFECT_NOTE beside an
    offered template with a repro-red run — where a refactor template of a tests-only analysis can run (stage 4, or
    the switch on); the note decides nothing. 1.5.7 D2 P7: with `route_bug` (features.bug-route in effect) and the
    routed row offered (routed_bug), TESTS_ONLY_BUG_NOTE (tests-only) or NO_PRODUCTION_BUG_NOTE (docs-only /
    config-only) first and the routed row is the row the other lines speak of; TEST_CODE_DEFECT_NOTE is not given (no
    bug template is offered)."""
    routed = routed_bug(analysis, offered, route_bug)
    row = template_row(analysis, route_bug=routed)
    names = [t["name"] for t in offered]
    bad = {u["name"]: u["reasons"] for u in unusable}
    out = [] if not routed else [TESTS_ONLY_BUG_NOTE] if analysis.get("changes") == codes.Changes.TESTS_ONLY.value \
        else [NO_PRODUCTION_BUG_NOTE.format(changes=analysis.get("changes"))]
    if not row:
        out.append(f"the analysis type {analysis['type']!r} has no template in this stage: `plan` is not offered "
                   "(rerun analyze when the type is wrong; otherwise close-as-decided or escalate)")
    tests_only = analysis.get("changes") == codes.Changes.TESTS_ONLY.value
    for t in offered:
        if tests_only and test_change and t["name"] in row and _freezes_tests(t):
            out.append(instructions.TEST_CHANGE_TEMPLATE_NOTE.format(name=t["name"]))
        elif tests_only and stage >= codes.STAGE4 and t["name"] in row and _freezes_tests(t):
            out.append(f"template {t['name']!r} freezes the base tests (verification-frozen) and the analysis says "
                       "changes: tests-only — plan it only with allow_test_changes naming each base test file the "
                       "Issue changes (basis issue-requires, ac = the acceptance criterion that requires the change); "
                       "a plan without it is refused — escalate when no criterion requires the change")
    if tests_only and analysis["type"] == codes.AnalysisType.BUG.value and (stage >= codes.STAGE4 or test_change) \
            and any(t["name"] in row and _proves_repro(t) for t in offered):
        out.append(TEST_CODE_DEFECT_NOTE)
    for n in row:
        if n not in names and n not in bad and tests_only and stage < codes.STAGE4 and not test_change:
            # trunk (1.2.0 C1 × 1.0.4): taken out by _row_templates, not unusable
            out.append(f"template {n!r} (the analysis type's) freezes the base tests (verification-frozen) and the "
                       "analysis says changes: tests-only — taken out (allowed.narrowed tests-only-frozen)")
        elif n not in names:
            why = "; ".join(bad.get(n) or ["not assembled for this repository"])
            out.append(f"template {n!r} (the analysis type's) cannot run in this repository: {why}")
    if current is not None:
        if current in names:
            out.append(f"this Issue already runs template {current!r}: plan {current!r} keeps its steps as they are "
                       "(no new revision)")
        elif routed:                                   # 1.5.7 D2 P7
            out.append(f"this Issue runs template {current!r}, which a bug of changes: {analysis.get('changes')} no "
                       f"longer takes (features.bug-route: the {'/'.join(row)} row)")
        else:
            out.append(f"this Issue runs template {current!r}, which the analysis type {analysis['type']!r} (safety_net "
                       f"{analysis.get('safety_net')!r}) no longer takes")
        if any(n != current for n in names):
            out.append("a plan with another offered template replaces it: the work already committed stays on the "
                       "branch, the new template runs from its first step")
    return out


METHOD_DEFAULT, METHOD_PICKED, METHOD_NOT_OFFERED, METHOD_NOT_APPLYING = (
    "default", "picked", "not-offered", "kind-not-applying")


def method_rows(repo_facts, analysis):
    """1.2.0 R8b (features.methods): the methods this Issue uses — one row per kind of work policy.methods says
    applies (its `candidates` for `repo_facts` and the parsed `analysis`): {"kind", "default", "offered", "picked",
    "why", "used", "status"}. status: default (the analysis' `## Methods` names none of the kind), picked (it names an
    offered one — used), not-offered (it names one the engine did not offer — the default is used). A pick of a kind
    that does not apply: a row with used None (kind-not-applying). The engine judges nothing (judgment 0): the plan-gate
    leader sees the rows and confirms them (approve) or sends analyze back (rerun)."""
    cands = policymethods.candidates(repo_facts, analysis)
    picks = {p["kind"]: p for p in (analysis or {}).get("methods") or ()}
    rows = []
    for kind, c in cands.items():
        p = picks.get(kind)
        if p is None:
            used, status = c["default"], METHOD_DEFAULT
        elif p["id"] in c["candidates"]:
            used, status = p["id"], METHOD_PICKED
        else:
            used, status = c["default"], METHOD_NOT_OFFERED
        rows.append({"kind": kind, "default": c["default"], "offered": list(c["candidates"]),
                     "picked": p["id"] if p else None, "why": _clip(p["why"]) if p else None, "used": used,
                     "status": status})
    for kind, p in picks.items():
        if kind not in cands:
            rows.append({"kind": kind, "default": None, "offered": [], "picked": p["id"], "why": _clip(p["why"]),
                         "used": None, "status": METHOD_NOT_APPLYING})
    return rows


METHODS_HEADING = "### The methods of this Issue (`methods`)"


def methods_section():
    """1.2.0 R8b: the plan gate's generated section with features.methods on — how to read `plan_gate.methods` and
    what confirming them is (the answers of before: `plan` keeps them, `rerun` analyze changes them)."""
    return "\n".join([
        METHODS_HEADING, "",
        "This repository has methods on: analysis.md's `## Methods` picks a way of working per kind of work from the "
        "ones the engine offered for this repository (narrowed by its files, dependencies and tags; the engine judges "
        "nothing). `plan_gate.methods` has one row per kind: `default`, `offered`, `picked` with its `why`, `used` and "
        "`status` — `default` (no pick: the default is used), `picked` (an offered one: used), `not-offered` (a "
        "method the engine did not offer: the default is used), `kind-not-applying` (a kind this Issue is not: "
        "nothing is used). Confirm them: `plan` keeps every `used` method — the later steps get each one's procedure "
        "and the work log names it. A pick whose `why` does not hold for this Issue, a `not-offered` or "
        "`kind-not-applying` row, or a kind left at its default where an offered method plainly fits the acceptance "
        "criteria is an analysis gap: `rerun` with `step: analyze` (`analysis-gap`), naming the kind and why. A "
        "method choice alone is never a reason to escalate."])


EVIDENCE_HEADING = instructions.EVIDENCE_HEADING
evidence_section = instructions.evidence_section          # 1.3.0 E1: in instructions for the replay variant too
health_section = instructions.health_section              # 1.4.0 H1: in instructions for the replay variant too


def _plan_gate_s3(r):
    """Stage 3 (E2, E12, E15-1): the plan-gate facts about steps and templates."""
    return {
        "requested_steps": [{"from_step": q["from_step"], "step": q["step"], "trigger": q["trigger"],
                             "note": _clip(q["note"])} for q in _need(r, "requested_steps")],
        "catalog": [{"id": c["id"], "role": c["role"], "class": c["class"], "summary": _clip(c["summary"]),
                     "usable": bool(c["usable"])} for c in _need(r, "catalog")],
        "templates_unusable": [{"name": t["name"], "reasons": [_clip(x) for x in t["reasons"]]}
                               for t in _need(r, "templates_unusable")],
    }


def _removal_section(r):
    """Stage 3 (E13). Only a step the catalog added outside the mandatory rules, not done yet and named
    by one of the requests may be skipped (§7: nobody lifts a rule) — anything else in the
    driver's list is a caller bug."""
    q = _need(r, "removal")
    skippable = list(q["skippable_steps"])
    named = {x["step"] for x in q["requests"]}
    added = {a["step"] for a in r.state.get("catalog_adds") or []
             if a["source"] != codes.ProcedureSource.MANDATORY_RULE.value}
    bad = [s for s in skippable if s not in named or s not in added or s not in r.procedure.step_ids
           or _step_status(r.state, s) == codes.StepStatus.DONE.value]
    if bad:
        raise LeaderError(f"step-removal-request: step(s) {bad} cannot be skipped")
    return {"from_step": q["from_step"], "skippable_steps": skippable,
            "requests": [{"op": x["op"], "step": x["step"], "trigger": x["trigger"], "note": _clip(x["note"])}
                         for x in q["requests"]]}


def _limit_section(r, counters):
    """1.2.0 L2: the cap a limit-reached call is about — the stop's limit record and the sentence policy.limits.explain
    writes for it (this review round's use)."""
    lim = r.limit_reached
    return {"cap": lim["cap"], "from": lim["from"], "used": lim["used"], "max": lim["max"],
            "text": instructions.limit_sentence(lim["cap"], counters)}


def _add_limit_section(r):
    """Stage 3 (E15-5): the requests over the limit."""
    q = _need(r, "add_limit")
    return {"from_step": q["from_step"], "limit": q["limit"], "used": q["used"],
            "requests": [{"step": x["step"], "trigger": x["trigger"], "note": _clip(x["note"]),
                          "summary": _clip(x["summary"])} for x in q["requests"]]}


def _deferred_rows(r):
    """Stage 3 (E30): state.deferred_rows as the input shows them."""
    rows = r.deferred_rows if r.deferred_rows is not None else r.state.get("deferred_rows")
    return [{"row": d["row"], "requirement": _clip(d["text"])} for d in rows or []]


def _defer_section(r, allowed, analysis, prior):
    """Stage 3 (E30): the rows `defer` may name, or None when this call does not offer the field — no
    replan, defer already used, or no row list to choose from (one row cannot be deferred: that
    would be every row)."""
    if A.REPLAN.value not in allowed.answers or _defer_used(r.state):
        return None
    if analysis is None or _analysis_problems(r, analysis) or len(analysis["requirement_map"]) < 2:
        return None
    return {"requirement_rows": _requirement_rows(analysis, prior), "deferred": _deferred_rows(r)}


def _included_fixes(r):
    """Stage 3 (E18): the out-of-scope fixes the engine included (state.included_fixes)."""
    return [{"id": f["id"], "from_step": f["from_step"], "role": f["role"], "kind": f["kind"],
             "where": _clip(f["where"]), "note": _clip(f["note"]), "handled_by": f["handled_by"]}
            for f in _need(r, "included_fixes")]


def _pr_review_section(r):
    """Stage 3 (E31): the new PR review items; the texts are in in/pr-review.md."""
    q = _need(r, "pr_review")
    ff = q["fast_forward"]
    if not q["new"] and ff is None:
        raise LeaderError("pr-review: no new review item and no fast-forward — nothing to decide")
    return {"pr_number": q["pr_number"],
            "new": [{"id": x["id"], "author_association": str(x.get("author_association") or ""),
                     "created_at": str(x.get("created_at") or ""), "state": x.get("state"), "path": x.get("path")}
                    for x in q["new"]],
            "fast_forward": None if ff is None else {k: ff[k] for k in ("from", "to", "commits")}}


def _request_outcomes(r):
    """Stage 3 (E15): every change request of the Issue with how the engine ended it (state.requests)."""
    return [{"from_step": q["from_step"], "op": q["op"], "step": q["step"], "trigger": q["trigger"],
             "note": _clip(q["note"]), "outcome": q["outcome"], "reason": q["reason"]} for q in _need(r, "requests")]


def _fact(name, fn, *args):
    """A judgment fact: a git / file failure → facts.FactMissing; unsafe paths propagate."""
    try:
        return fn(*args)
    except (gitops.UnsafePath, fsafe.UnsafePath):
        raise
    except facts.FactMissing:
        raise
    except (gitops.GitError, OSError, ValueError) as e:
        raise facts.FactMissing(name, str(e)[:500]) from e


def _clip(text, limit=defaults.LEADER_INPUT_TEXT_MAX):
    text = str(text)
    if len(text) <= limit:
        return text
    return text[:limit] + defaults.LEADER_INPUT_TRUNCATION_MARK


def _norm(text):
    return " ".join(str(text).split())


def _error_line(e):
    if isinstance(e, (tuple, list)) and len(e) == 2:
        return f"{e[0]}: {e[1]}" if e[1] else str(e[0])
    return str(e)


def _specs(issue, name):
    return f"{defaults.SPECS_DIR.replace('{issue}', str(issue))}/{name}"


def _blob(ctx, rev, path):
    """(text, blob sha) of a regular file at `rev`, (None, None) when absent; non-regular → UnsafePath."""
    got = gitops.blob(ctx, rev, path)
    if got is None:
        return None, None
    mode, sha, data = got
    if not gitops.is_regular_mode(mode) or data is None:
        raise gitops.UnsafePath(f"{path} at {rev[:12]} is not a regular file (mode {mode})")
    return data.decode("utf-8"), sha


def _analysis_at(r, head, required):
    """acparse.parse_analysis of analysis.md at HEAD; None when absent / unparseable and not required."""
    rel = _specs(r.paths.issue, "analysis.md")
    text, _ = _fact("analysis", _blob, r.ctx, head, rel)
    if text is None:
        if required:
            raise facts.FactMissing("analysis", f"{rel} is not committed")
        return None
    kw = {"stage": r.stage} if r.stage >= 3 else {}        # E36: stages 1–2 read the stage-2 fields only
    if r.stage >= 3 and features.enabled(r.config, stages.SWITCH):
        kw["stage_select"] = True                           # 1.2.0 L5: docs-only / config-only, surfaces
    try:
        an = acparse.parse_analysis(text, **kw)
    except acparse.AcError as e:
        if required:
            raise facts.FactMissing("analysis", f"{rel}: {e}") from e
        return None
    problems = _analysis_problems(r, an)
    if problems and required:
        raise facts.FactMissing("analysis", f"{rel}: " + "; ".join(problems))
    return an


def _analysis_problems(r, an):
    if r.stage < 3:
        return acparse.check_analysis(an)
    return acparse.check_analysis(an, stage=r.stage, deferred=[d["row"] for d in r.state.get("deferred_rows") or []],
                                  need_template=False)          # no-template-for-type narrows the plan-gate instead


def _state_steps(r):
    out = {}
    for s in r.state.get("steps") or ():
        out[s["id"]] = s
    return out


def _step_table(r):
    st = _state_steps(r)
    rows = []
    for p in r.procedure.steps:
        s = st.get(p.id)
        if s is None:
            raise facts.FactMissing("steps", f"step {p.id!r} is not in state.json")
        rows.append({
            "id": p.id, "kind": p.kind, "name": p.name, "status": s["status"],
            "attempts": s.get("latest_attempt") or 0,
            "on_fail_count": statemachine.on_fail_used(s),          # 1.1.6 (F2): this counter round's
            "on_fail_max": statemachine.on_fail_allowed(p, s),
        })
    return rows


def _counters(r):
    calls = r.state.get("leader_calls") or []
    extra = {} if r.stage < 3 else {
        "catalog_adds": statemachine.round_used(r.state, "catalog_adds"),
        "catalog_adds_max": limitsmod.value("catalog-adds"),
        "followups": _followups_used(r.state, _leader_limits_on(r)),
        "followups_max": limitsmod.value("followups"),
    }
    return {
        **extra,
        "leader_calls": max(sum(1 for c in calls if isinstance(c, dict) and c.get("counted"))
                            - (statemachine.round_base(r.state)["leader_calls"] if _leader_limits_on(r) else 0), 0),
        "leader_calls_max": limitsmod.value("leader-calls"),
        "plan_rerun": _counter(r.state, "plan_rerun"),
        "plan_rerun_max": limitsmod.value("plan-gate-rerun"),
        "done_rerun": _counter(r.state, "done_rerun"),
        "done_rerun_max": limitsmod.value("done-gate-rerun"),
        "on_fail_rerun_used": any(statemachine.on_fail_extra_used(s) for s in r.state.get("steps") or ()),
        "soft_budget_rerun_used": bool(r.soft_acknowledged),
    }


def _followups_used(state, per_round=False):
    """The leader's follow-ups this Issue already made — state.followups rows with disposition followup of a D / O
    source, what the driver counts against the cap (statemachine.round_counts; 1.2.0 TS1: the engine's own deferred /
    split follow-ups are not counted, as the driver does not). 1.2.0 L2: `per_round` (features.leader-limits) — those
    of this review round (statemachine.round_used)."""
    if per_round:
        return statemachine.round_used(state, "followups")
    return statemachine.round_counts(state)["followups"]


def _followup_ids(state):
    """The discovery / finding ids (D…, O…) among those follow-ups (state.followups[].key = "<id>:<hash>")."""
    return {f["key"].split(":", 1)[0] for f in state.get("followups") or []
            if f["disposition"] == codes.DiscoveryDisposition.FOLLOWUP.value and defaults.leader_followup(f["key"])}


def _cost(r):
    c = r.issue_cost
    if isinstance(c, bool) or not isinstance(c, (int, float)) or c < 0:
        raise LeaderError(f"the request needs the Issue cost so far (budget.issue_cost), got {c!r}")
    # what the budgets are compared with: this review round's cost once a human reopened the work (1.1.1)
    c = max(float(c) - statemachine.round_base(r.state)["budget_usd"], 0.0)
    return {"issue_usd": c, "soft_usd": _soft_usd(r), "absolute_usd": float(defaults.ABSOLUTE_BUDGET_USD[r.mode])}


def _soft_usd(r):
    """The soft budget of this call: policy.limits' for the Issue's shape with leader-limits on (1.2.0 L3), else the
    mode's flat value (the value of before)."""
    shape = getattr(r, "budget_shape", None)
    if shape is None:                                   # 1.4.0 P7: a repository's limit override lower, if any
        return float(policylimits.value("soft-budget", r.mode))
    return float(policylimits.value("soft-budget", r.mode, shape))


def _in_file_names(r, stopped, open_findings=False):
    """The other in/ files of the situation (scope §2.1–§2.5), leader-input.json excluded. 1.2.0 L8: `open_findings` —
    the done gate has open review findings (stage 3+): + open-findings.md."""
    I = codes.InFile
    sit = _facts_situation(r)                  # 1.2.0 L2: limit-reached gets the files of its stop
    gh_facts = [I.GITHUB_FACTS.value] if r.github_facts is not None else []    # 1.1.11 (#21-#23)
    kn = [I.KNOWLEDGE.value] if getattr(r, "knowledge", None) is not None else []    # 1.3.0 K1 — None: as before
    if sit == SR.PLAN_GATE.value:
        return [I.ISSUE.value, I.LEADER_DECISION.value] + gh_facts + kn
    if sit == SR.DONE_GATE.value:
        # 1.1.10: + the engine's raw read-only git output (the same facts qa had) when the driver gives it
        # 1.1.11 (#33): + how the regression test failed before the fix, for a bug (the stage-3 text names it)
        return [I.ISSUE.value, I.REVIEW_DIFF.value, I.LEADER_DECISION.value] \
            + ([I.REPO_FACTS.value] if r.repo_facts is not None else []) \
            + ([I.REPRO_EVIDENCE.value] if r.repro_evidence is not None else []) + gh_facts \
            + ([I.OPEN_FINDINGS.value] if open_findings else [])
    if sit in _STOPPED_SITUATIONS:
        ambiguous = bool(stopped and stopped.get("blocked")
                         and stopped["blocked"]["kind"] == codes.BlockedKind.AMBIGUOUS.value)
        # K8-3: whether the Issue is already settled is read in the Issue and its referenced Issues
        close = r.stage >= 3 and sit == SR.BLOCKED.value and statemachine.close_allowed(r.state)
        return ([I.ISSUE.value] if ambiguous or close else []) + [I.LEADER_DECISION.value, I.FAILURE_SUMMARY.value] + kn
    if sit == SR.NEW_COMMENT.value:
        return [I.ISSUE.value, I.LEADER_DECISION.value]
    if sit == SR.PR_REVIEW.value:
        return [I.PR_REVIEW.value, I.LEADER_DECISION.value]
    if sit in _REQUEST_SITUATIONS:         # the Issue text when the driver gives it
        return ([I.ISSUE.value] if r.issue_md is not None else []) + [I.LEADER_DECISION.value]
    return []          # soft-budget: leader-input.json only (§2.4)


def _in_texts(r, names, opened=()):
    """[(name, text)] for the in/ files; a text the driver must supply and did not → LeaderError. 1.2.0 L8: `opened` —
    the done gate's open findings (the engine's own text, open_findings_md)."""
    I = codes.InFile
    src = {I.ISSUE.value: r.issue_md, I.REVIEW_DIFF.value: r.review_diff,
           I.FAILURE_SUMMARY.value: r.failure_summary, I.PR_REVIEW.value: r.pr_review_md,
           I.REPO_FACTS.value: r.repo_facts, I.REPRO_EVIDENCE.value: r.repro_evidence,
           I.GITHUB_FACTS.value: r.github_facts, I.KNOWLEDGE.value: getattr(r, "knowledge", None)}
    out = []
    for n in names:
        if n == I.LEADER_DECISION.value:
            text = r.leader_decision if r.leader_decision is not None else NO_DECISION_TEXT
        elif n == I.OPEN_FINDINGS.value:
            text = open_findings_md(opened)
        else:
            text = src.get(n)
        if not isinstance(text, str):
            raise LeaderError(f"{r.situation}: the request has no text for in/{n}")
        out.append((n, text))
    return out


def _docs(r, head, stopped):
    sit = _facts_situation(r)                  # 1.2.0 L2
    issue = r.paths.issue
    if sit == SR.PLAN_GATE.value:
        return [_specs(issue, "analysis.md")]
    if sit in (SR.DONE_GATE.value, SR.PR_REVIEW.value):
        out = []
        for name in _DONE_GATE_DOCS:
            rel = _specs(issue, name + ".md")
            text, _ = _fact("docs", _blob, r.ctx, head, rel)
            if text is not None:
                out.append(rel)
        return out
    if sit in _STOPPED_SITUATIONS:
        p = r.procedure.step(r.step)
        out = list(dict.fromkeys(i for i in p.inputs if not i.startswith(codes.IN_PREFIX)))
        if r.stage >= codes.STAGE4 and sit in codes.TEST_CHANGE_SITUATIONS:
            rel = _specs(issue, "analysis.md")          # 1.1.6 (F9 / A6): the criteria an allowance cites
            text, _ = _fact("docs", _blob, r.ctx, head, rel)
            if text is not None and rel not in out:
                out.append(rel)
        return out
    if sit == SR.NEW_COMMENT.value or sit in _REQUEST_SITUATIONS:
        rel = _specs(issue, "analysis.md")
        text, _ = _fact("docs", _blob, r.ctx, head, rel)
        return [rel] if text is not None else []
    return []


def _referenced(r):
    out = []
    for i in r.referenced_issues or []:
        out.append({"number": i["number"], "state": i.get("state"), "state_reason": i.get("state_reason")})
    return out


def _templates(r, analysis):
    got = _row_templates(analysis, _need(r, "templates"), r.origin_template, stage=r.stage,
                         test_change=_test_change_on(r), route_bug=_bug_route_on(r)) \
        if r.stage >= 3 else r.templates
    if not got and r.stage < 3:
        raise LeaderError("plan-gate: the request lists no usable template")
    out = [{"name": t["name"], "version": str(t["version"]), "steps": list(t["steps"])} for t in got]
    if r.stage < 3 and r.origin_template is not None:
        out = [t for t in out if t["name"] == r.origin_template]
        if not out:
            raise LeaderError(f"plan-gate: the Issue's template {r.origin_template!r} is not among the usable ones")
    return out


# R / D ids stable through the Issue's earlier leader-input.json files (V3)

def _prior_inputs(paths):
    """Every earlier leader-input.json of the Issue (runs/<step>/<n>/in/ and leader/<k>/in/)."""
    root = store._root(paths)
    files = []
    try:
        steps = sorted(os.listdir(paths.runs))
    except FileNotFoundError:
        steps = []
    for step in steps:
        try:
            sdir = paths.step_dir(step)
        except ValueError:
            continue
        try:
            nums = sorted(int(n) for n in os.listdir(sdir) if n.isdigit() and n == str(int(n)) and int(n) >= 1)
        except (FileNotFoundError, NotADirectoryError):
            continue
        files += [os.path.join(paths.in_dir(step, n), _INPUT_FILE) for n in nums]
    files += [os.path.join(paths.leader_in_dir(k), _INPUT_FILE) for k in store.leader_call_numbers(paths)]
    for f in files:
        if not os.path.lexists(f):
            continue
        try:
            data = fsafe.read_bytes(f, root=root, max_bytes=store.MAX_RECORD_BYTES)
            obj = json.loads(data.decode("utf-8"))
        except (OSError, ValueError, UnicodeDecodeError) as e:
            raise facts.FactMissing("leader ids", f"{os.path.relpath(f, paths.issue_dir)}: {e}") from e
        if isinstance(obj, dict):
            yield obj


def _row_keys(rows):
    """[(key, text, acs)] — key = normalised text + ACs + occurrence (two equal rows differ)."""
    seen = {}
    out = []
    for text, acs in rows:
        base = (_norm(text), tuple(acs))
        seen[base] = seen.get(base, 0) + 1
        out.append((json.dumps([base[0], list(base[1]), seen[base]]), text, list(acs)))
    return out


def _assign(current_keys, known, prefix):
    """Ids for `current_keys` reusing `known` {key: id}; a new key gets max + 1."""
    nums = [int(v[len(prefix):]) for v in known.values() if isinstance(v, str) and v.startswith(prefix)
            and v[len(prefix):].isdigit()]
    nxt = max(nums, default=0) + 1
    used, out = set(), []
    for key in current_keys:
        rid = known.get(key)
        if rid is None or rid in used:
            rid = f"{prefix}{nxt}"
            nxt += 1
        used.add(rid)
        out.append(rid)
    return out


def _requirement_rows(analysis, prior):
    known = {}
    for obj in prior:
        for sec in (obj.get("plan_gate"), obj.get("done_gate"), obj.get("defer")):
            if not isinstance(sec, dict):
                continue
            rows = sec.get("requirement_rows") or []
            keyed = _row_keys([(x.get("requirement", ""), x.get("acs") or []) for x in rows])
            for (key, _, _), x in zip(keyed, rows):
                known.setdefault(key, x.get("row"))
    current = _row_keys([(_clip(req), acs) for req, acs in analysis["requirement_map"]])
    ids = _assign([k for k, _, _ in current], known, "R")
    return [{"row": rid, "requirement": text, "acs": acs} for rid, (_, text, acs) in zip(ids, current)]


def _discovery_key(d):
    return json.dumps([d["role"], d["kind"], _norm(d["where"]), _norm(d["note"]), bool(d["blocks_current_ac"])])


def _discoveries(r, prior, included=()):
    """D1..Dn. `included` (stage 3): the fixes F1..Fn — judged as such, so not discoveries any more."""
    taken = {_discovery_key(dict(f, blocks_current_ac=True)) for f in included}
    known = {}
    for obj in prior:
        sec = obj.get("done_gate")
        if isinstance(sec, dict):
            for d in sec.get("discoveries") or []:
                try:
                    known.setdefault(_discovery_key(d), d.get("id"))
                except (KeyError, TypeError):
                    continue
    found, seen = [], set()
    for p in r.procedure.steps:
        if p.kind != _ROLE:
            continue
        res = _latest_result(r, p.id)
        for d in (res or {}).get("discoveries") or []:
            item = {"kind": d["kind"], "where": _clip(d["where"]), "blocks_current_ac": bool(d["blocks_current_ac"]),
                    "role": p.name, "note": _clip(d["note"])}
            key = _discovery_key(item)
            if key in seen or key in taken:
                continue
            seen.add(key)
            found.append((key, item))
    ids = _assign([k for k, _ in found], known, "D")
    return [dict({"id": i}, **item) for i, (_, item) in zip(ids, found)]


# reading the Issue's records

def _attempt_numbers(r, step_id):
    try:
        names = os.listdir(r.paths.step_dir(step_id))
    except FileNotFoundError:
        return []
    return sorted(int(n) for n in names if n.isdigit() and n == str(int(n)) and int(n) >= 1)


def _read_facts(r, step_id, n, required):
    try:
        return store.read_facts(r.paths, step_id, n)
    except FileNotFoundError:
        if required:
            raise facts.FactMissing("facts", f"runs/{step_id}/{n}/facts.json is missing") from None
        return None
    except (store.CorruptFile, store.FormatMismatch, ValueError) as e:
        if required:
            raise facts.FactMissing("facts", f"runs/{step_id}/{n}/facts.json: {e}") from e
        return None


def _read_json_file(r, path):
    try:
        data = fsafe.read_bytes(path, root=store._root(r.paths), max_bytes=store.MAX_RECORD_BYTES)
        return json.loads(data.decode("utf-8"))
    except FileNotFoundError:
        return None
    except (ValueError, UnicodeDecodeError):
        return None


def _kept_from(r, step_id, sstate):
    """1.1.0 cost lever 1: {"reused_from": <HEAD>} when the review's verdict was kept (driver._keep_review: the
    step's start_head moved on, its latest attempt ran at an earlier HEAD), else {}."""
    n = sstate.get("latest_attempt")
    fx = _read_facts(r, step_id, n, required=False) if n else None
    ran_at, now = (fx or {}).get("start_head"), sstate.get("start_head")
    return {"reused_from": ran_at} if ran_at and now and ran_at != now else {}


def _latest_result(r, step_id):
    n = (_state_steps(r).get(step_id) or {}).get("latest_attempt")
    if not n:
        return None
    obj = _read_json_file(r, r.paths.attempt_file(step_id, n, "result.json"))
    return obj if isinstance(obj, dict) else None


OPEN_FINDING_PREFIX = "O"
"""1.2.0 L8: the id prefix of the done gate's open review findings (O1..On; M is the mutation rows', D the discoveries')."""
OPEN_SEVERITIES = (codes.Severity.BLOCKER.value, codes.Severity.MAJOR.value)


def _same_finding(f, later):
    """1.2.0 L8: a finding of `later` on f's file within defaults.OPEN_FINDING_LINE_WINDOW lines (no line on either
    side: the same file; no file on either side: the same text) — the later attempt reports it again."""
    for g in later:
        if not isinstance(g, dict):
            continue
        if not f.get("file") or not g.get("file"):
            if not f.get("file") and not g.get("file") and _norm(f.get("text") or "") == _norm(g.get("text") or ""):
                return True
            continue
        if g["file"] != f["file"]:
            continue
        a, b = f.get("line"), g.get("line")
        if not isinstance(a, int) or not isinstance(b, int) or abs(a - b) <= defaults.OPEN_FINDING_LINE_WINDOW:
            return True
    return False


def open_findings(reviews):
    """1.2.0 L8 (#2055): the review findings a done gate must dispose of — pure, no ids.

    `reviews`: one dict per done review step before the gate, in procedure order: "step", "role", "attempts" =
    [(n, result dict or None, accepted)] oldest first up to the latest (accepted = the engine took that attempt's result,
    facts outcome done), "dismissed" = the attempt numbers a human dismissed (state.dismissed), optional "reused_from".
    Open: every blocker / major finding of the latest attempt; and every blocker / major finding of an earlier attempt
    the engine accepted with verdict pass — its findings went to nobody — that no later attempt of the step reports again
    (_same_finding, any severity) and no human dismissed: `superseded` (#2055: review-audit #1's major, never repeated by
    #2, never fixed). An earlier attempt with verdict block is not read: its findings went back to the developer
    (on_fail) and a later attempt judged the fix. Minor findings are no open findings (they never stop a review).
    → [{step, role, attempt, severity, file, line, text, superseded[, reused_from]}]"""
    out = []
    for rv in reviews:
        atts = [(n, res) for n, res, ok in rv["attempts"] if ok and isinstance(res, dict)]
        if not atts:
            continue
        latest_n, latest = atts[-1]
        rows = []
        for i, (n, res) in enumerate(atts[:-1]):
            if res.get("verdict") != codes.Verdict.PASS.value or n in rv.get("dismissed", ()):
                continue
            later = [g for _, r2 in atts[i + 1:] for g in r2.get("findings") or ()]
            rows += [(n, f, True) for f in res.get("findings") or ()
                     if isinstance(f, dict) and f.get("severity") in OPEN_SEVERITIES and not _same_finding(f, later)]
        if latest_n not in rv.get("dismissed", ()):
            rows += [(latest_n, f, False) for f in latest.get("findings") or ()
                     if isinstance(f, dict) and f.get("severity") in OPEN_SEVERITIES]
        for n, f, old in rows:
            item = {"step": rv["step"], "role": rv["role"], "attempt": n, "severity": f["severity"],
                    "file": _clip(str(f.get("file") or "")),
                    "line": f["line"] if isinstance(f.get("line"), int) and not isinstance(f.get("line"), bool) else None,
                    "text": _clip(str(f.get("text") or "")), "superseded": old}
            if not old and rv.get("reused_from"):
                item["reused_from"] = rv["reused_from"]
            out.append(item)
    return out


def _finding_keys(items):
    """Stable-id keys of open findings: step, file, line, text (+ occurrence) — not the attempt or the severity, so a
    finding a later attempt repeats word for word keeps its id."""
    seen, out = {}, []
    for o in items:
        base = json.dumps([o["step"], _norm(o["file"]), o["line"], _norm(o["text"])])
        seen[base] = seen.get(base, 0) + 1
        out.append(json.dumps([base, seen[base]]))
    return out


def _open_findings(r, prior):
    """1.2.0 L8: open_findings of the Issue's records with ids O1..On kept through the earlier leader inputs."""
    st = _state_steps(r)
    order = [p.id for p in r.procedure.steps]
    upto = order.index(r.step) if r.step in order else len(order)
    dismissed = {}
    for d in (r.state or {}).get("dismissed") or ():
        if isinstance(d, dict):
            dismissed.setdefault(d.get("step"), set()).add(d.get("attempt"))
    reviews = []
    for p in r.procedure.steps[:upto]:
        s = st.get(p.id) or {}
        latest = s.get("latest_attempt")
        if not (p.is_review and s.get("status") == codes.StepStatus.DONE.value and latest):
            continue
        atts = []
        for n in _attempt_numbers(r, p.id):
            if n > latest:
                continue
            res = _read_json_file(r, r.paths.attempt_file(p.id, n, "result.json"))
            fx = _read_facts(r, p.id, n, required=False) or {}
            ok = n == latest or (fx.get("outcome") or {}).get("status") == codes.StepStatus.DONE.value
            atts.append((n, res if isinstance(res, dict) else None, ok))
        reviews.append(dict({"step": p.id, "role": p.name, "attempts": atts, "dismissed": dismissed.get(p.id, set())},
                            **_kept_from(r, p.id, s)))
    items = open_findings(reviews)
    known = {}
    for obj in prior:
        sec = obj.get("done_gate")
        rows = [o for o in (sec.get("open_findings") or []) if isinstance(o, dict)] if isinstance(sec, dict) else []
        try:
            for key, o in zip(_finding_keys(rows), rows):
                known.setdefault(key, o.get("id"))
        except (KeyError, TypeError, AttributeError):
            continue
    ids = _assign(_finding_keys(items), known, OPEN_FINDING_PREFIX)
    return [dict({"id": i}, **o) for i, o in zip(ids, items)]


def open_findings_md(items):
    """in/open-findings.md (1.2.0 L8): the done gate's open findings as the leader reads them — pure (the replay
    variant open-findings writes it the same way)."""
    out = ["# Open review findings", "",
           "The engine collected these from every attempt of every review step before this gate: each blocker or major "
           "finding of a review's latest attempt, and each one an earlier passing attempt reported that no later attempt "
           "reported again (superseded — it went to nobody). Answer every `O` id exactly once in `findings`.", ""]
    for o in items:
        where = o["file"] + (f":{o['line']}" if o.get("line") is not None else "")
        out += [f"## {o['id']} · {o['severity']} · `{o['step']}` ({o['role']}) attempt {o['attempt']}", "",
                f"- where: `{where}`",
                "- superseded: " + ("yes — an earlier attempt passed with it; no later attempt reports it again"
                                    if o["superseded"] else "no — the latest attempt"
                                    + (f"; its pass was kept from HEAD {o['reused_from']}" if o.get("reused_from")
                                       else "")), "", o["text"].strip() or "(no text)", ""]
    return "\n".join(out)


def _mutations(r):
    """Stage 4 (VB9): the done-gate `mutations` section from the HEAD's mutation record (None = nothing declared)."""
    m = r.mutations
    if m is None:
        return None
    return {"problem": m["problem"], "control_flaky": bool((m.get("control") or {}).get("flaky")), "rows": [
        dict({k: row[k] for k in ("id", "acs", "path", "status", "detail")},
             **{k: _clip(row[k]) for k in ("find", "replace", "note")},
             # VW3 E2: the first failure block first, then only the END of the log (a record of an older
             # engine has no excerpt: "")
             log_excerpt=_clip(row.get("log_excerpt") or "", defaults.MUTATION_EXCERPT_MAX),
             log_tail=_clip_start(row["log_tail"], defaults.MUTATION_LEADER_TAIL_MAX)) for row in m["rows"]]}


def _clip_start(text, limit):
    """The last `limit` characters, the truncation mark in front when cut (the end of a log is what matters)."""
    if len(text) <= limit:
        return text
    return defaults.LEADER_INPUT_TRUNCATION_MARK + text[-limit:]


def _run_red(run):
    return run is None or run.get("exit_code") != 0 or bool(run.get("timed_out"))


def _done_gate_section(r, head, analysis, prior, opened=()):
    st = _state_steps(r)
    order = [p.id for p in r.procedure.steps]
    upto = order.index(r.step) if r.step in order else len(order)
    cfg = _config(r)
    quarantined = len(cfg.quarantine())
    runs = []
    for p in r.procedure.steps[:upto]:
        if p.kind != _RUN:
            continue
        s = st.get(p.id) or {}
        if s.get("status") != codes.StepStatus.DONE.value:
            runs.append({"step": p.id, "name": p.name, "exit_code": None, "flaky": False, "base_red": False,
                         "quarantined": quarantined})
            continue
        latest = s.get("latest_attempt")
        fx = _read_facts(r, p.id, latest, required=True) if latest else None
        run = (fx or {}).get("run")
        if not isinstance(run, dict) or "exit_code" not in run:
            raise facts.FactMissing("runs", f"run step {p.id!r} is done without a recorded run exit code")
        flaky = False
        for n in _attempt_numbers(r, p.id):
            f = _read_facts(r, p.id, n, required=False) or {}
            rr = (f.get("run") or {})
            if rr.get("rerun") and _run_red(rr) and not _run_red(rr["rerun"]):
                flaky = True
            if rr.get("head_flaky") is True:     # VW4 O1: a safety-net-proof run not green once, then green — passed
                flaky = True
        base = run.get("base_run")
        exit_code = run["exit_code"]
        if run.get("head_flaky") is True and isinstance(run.get("rerun"), dict) and not _run_red(run["rerun"]):
            exit_code = run["rerun"].get("exit_code")       # 1.1.6 (F6): passed on the same tree's second run
        runs.append({"step": p.id, "name": p.name, "exit_code": exit_code, "flaky": flaky,
                     "base_red": bool(base) and _run_red(base)
                     and (not run.get("base_rerun") or _run_red(run["base_rerun"])), "quarantined": quarantined})
    reviews, requests = [], []
    for p in r.procedure.steps[:upto]:
        if p.kind != _ROLE:
            continue
        res = _latest_result(r, p.id)
        done = (st.get(p.id) or {}).get("status") == codes.StepStatus.DONE.value
        if p.is_review and done:
            if not isinstance(res, dict) or "verdict" not in res:
                raise facts.FactMissing("reviews", f"review step {p.id!r} is done without its result")
            reviews.append(dict({
                "step": p.id, "role": p.name, "verdict": res["verdict"],
                "checks": [{"id": c["id"], "result": c["result"]} for c in res.get("checks") or []],
                "findings": [{"severity": f["severity"], "file": _clip(f["file"]), "line": f["line"],
                              "text": _clip(f["text"])} for f in res.get("findings") or []],
            }, **_kept_from(r, p.id, st.get(p.id) or {})))
        for q in ((res or {}).get("requests") or []) if r.stage < 3 else ():
            requests.append({"from_step": p.id, "op": q["op"], "step": _clip(q["step"]), "trigger": q["trigger"],
                             "note": _clip(q["note"])})
    extra, included = {}, []
    if r.stage >= 3:
        requests, included = _request_outcomes(r), _included_fixes(r)
        extra = {"included_fixes": included, "deferred_rows": _deferred_rows(r), "followup_candidates": [
            {"number": c["number"], "title": _clip(c["title"]), "labels": list(c["labels"])}
            for c in _need(r, "followup_candidates")]}
        outside = [{"check": o["check"], "what": _clip(o.get("what") or ""), "cmd": _clip(o.get("cmd") or ""),
                    "acs": list(o["acs"]), "note": _clip(o.get("note") or ""), "step": o["step"]}
                   for o in r.state.get("outside_checks") or () if isinstance(o, dict) and o.get("acs")]
        if outside:                                  # 1.0.4 (D1)
            extra["outside_checks"] = outside
        binary = binary_unreviewed(r.state)
        if binary:                                   # 1.4.3 (jli #331)
            extra["binary_unreviewed"] = binary
        if _plan_notes_on(r):                        # 1.5.7 A P2 — off: the input of before
            extra["human_plan_decisions"] = [
                {"at": d["at"], "note": _clip(d["note"]), "acs": sorted(d["acs"]), "rolled_back": bool(d["rolled_back"])}
                for d in r.human_plan_decisions]
        if _done_approval_on(r):                     # 1.5.8 A — off: the input of before
            h = r.human_approval
            extra["human_approval"] = {"at": h["at"], "note": _clip(h["note"]), "head": h["head"],
                                       "pr_review_rounds": int(h["pr_review_rounds"]),
                                       "changed_paths": [_clip(p) for p in h["changed_paths"]],
                                       "changed": int(h["changed"]), "unmet": sorted(h["unmet"])}
    if r.stage >= codes.STAGE4:
        extra.update({"mutations": _mutations(r), "commits": [
            {"sha": sha, "message": _clip(msg)} for sha, msg in _fact("commit_messages", gitops.commit_messages,
                                                                      r.ctx, head)]})
    changed = _fact("changed_files", gitops.changed_files, r.ctx, head)
    paths_changed = sorted({c["path"] for c in changed} | {c["from"] for c in changed if c.get("from")})
    verification = [p for p in paths_changed if cfg.matches(codes.PathRuleKind.VERIFICATION.value, p)]
    if opened:                                   # 1.2.0 L8: each needs a disposition; `fixed_at` names a changed path
        extra.update({"open_findings": list(opened), "changed_paths": paths_changed})
    if r.disclosure is not None:                 # 1.2.0 D4: a path the disclosure names is shown there only
        if r.stage < 3:
            raise LeaderError("the disclosure is read from stage 3")
        covered = disclosure.covered(r.disclosure)
        verification = [p for p in verification if p not in covered]
        extra["disclosure"] = r.disclosure
    if r.stage >= 3 and getattr(r, "health", None) is not None:      # 1.4.0 H1: features.health-facts
        extra["health"] = json.loads(json.dumps(r.health))
    refused = []
    for p in r.procedure.steps:
        if p.kind != _ROLE:
            continue
        for n in _attempt_numbers(r, p.id):
            f = _read_facts(r, p.id, n, required=False) or {}
            for d in ((f.get("session") or {}).get("permission_denials") or []):
                if d.get("tool_name") in _DENIED_WRITE_TOOLS:
                    ti = d.get("tool_input") or {}
                    refused.append(_clip(f"{p.id} attempt {n}: {d['tool_name']} "
                                         f"{ti.get('file_path') or ti.get('path') or '?'}"))
    decisions = []
    for c in r.state.get("leader_calls") or []:
        if isinstance(c, dict) and c.get("situation") == SR.NEW_COMMENT.value and c.get("answer"):
            decisions.append({"answer": c["answer"], "reason": c.get("reason") or codes.LeaderReason.OTHER.value,
                              "step": c.get("step")})
    return {
        "acs": list(analysis["acs"]),
        "requirement_rows": _requirement_rows(analysis, prior),
        "runs": runs,
        "not_checked_locally": [_clip(f"{e['name']} — {e.get('note', '')}") for e in cfg.not_checked_locally()],
        "reviews": reviews,
        "discoveries": _discoveries(r, prior, included),
        "requests": requests,
        **extra,
        "verification_paths_changed": verification,
        "refused_writes": refused,
        "comment_decisions": decisions,
    }


def _config(r):
    c = r.config
    if isinstance(c, repoconfig.RepoConfig):
        return c
    if hasattr(c, "raw") and isinstance(getattr(c, "raw"), dict):
        return c
    try:
        return repoconfig.RepoConfig(c)
    except repoconfig.ConfigError as e:
        raise LeaderError(f"repository settings refused: {e}") from None


def _config_raw(r):
    c = r.config
    return c.raw if hasattr(c, "raw") else c


def _stopped_section(r):
    sit = r.situation
    p = r.procedure.step(r.step)
    s = _state_steps(r).get(r.step)
    if s is None:
        raise facts.FactMissing("steps", f"step {r.step!r} is not in state.json")
    latest = s.get("latest_attempt")
    out = {"step": p.id, "kind": p.kind, "name": p.name, "attempts": latest or 0,
           "on_fail_count": statemachine.on_fail_used(s), "on_fail_max": statemachine.on_fail_allowed(p, s),
           "blocked": None, "format_errors": [], "session": None, "run": None}
    if sit == SR.BLOCKED.value:
        res = _latest_result(r, p.id)
        b = (res or {}).get("blocked_by")
        if not isinstance(b, dict) or "kind" not in b:
            raise facts.FactMissing("blocked_by", f"step {p.id!r} stopped blocked without a blocked_by in its result")
        out["blocked"] = {"kind": b["kind"], "note": _clip(b.get("note", ""))}
        if isinstance(b.get("category"), str) and b["category"].strip():          # 1.2.0 R9: as the role wrote it
            out["blocked"]["category"] = _clip(b["category"])
    if sit == SR.OUTPUT_FORMAT_TWICE.value:
        lines = []
        for n in _attempt_numbers(r, p.id):
            oc = (_read_facts(r, p.id, n, required=False) or {}).get("outcome") or {}
            if oc.get("code") == codes.FailureCode.OUTPUT_FORMAT.value:
                lines.append(_clip(f"attempt {n}: {oc['code']}" + (f" / {oc['detail']}" if oc.get("detail") else "")))
        out["format_errors"] = lines[-(defaults.OUTPUT_FORMAT_RETRIES + 1):]
    if sit == SR.SESSION_LIMIT.value and latest:
        brief = _read_json_file(r, r.paths.attempt_file(p.id, latest, "brief.json")) or {}
        fx = _read_facts(r, p.id, latest, required=False) or {}
        cap = (brief.get("session") or {}).get("max_budget_usd")
        cost = (fx.get("session") or {}).get("cost_usd")
        out["session"] = {"max_budget_usd": cap if isinstance(cap, (int, float)) and not isinstance(cap, bool) else None,
                          "cost_usd": cost if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None}
    if p.kind == _RUN and latest:
        fx = _read_facts(r, p.id, latest, required=True)
        run = fx.get("run")
        if not isinstance(run, dict) or "exit_code" not in run:
            raise facts.FactMissing("run", f"run step {p.id!r} has no recorded exit code")
        out["run"] = {"exit_code": run["exit_code"],
                      "rerun_exit_code": (run.get("rerun") or {}).get("exit_code"),
                      # K8-2: an evidence run's second base run is the one that decides
                      "base_exit_code": (run.get("base_rerun") or run.get("base_run") or {}).get("exit_code")}
    if r.stage >= codes.STAGE4 and sit in (SR.BLOCKED.value, SR.ON_FAIL_EXCEEDED.value):
        moves = _test_moves(r)
        if moves:
            out["test_moves"] = moves
        deleted = _base_deletions(r)
        if deleted:
            out["base_deletions"] = deleted         # 1.4.3 (word_app #2149): no allowance covers these
        acs = _stopped_acs(r)
        if acs is not None:
            out["acs"] = acs                    # 1.1.6 (F9 / A6): what an issue-requires allowance may cite
    sab = getattr(r, "settings_after_base", None)
    if sab:                                     # 1.5.1 SW-B1 (word_app #2149): switches this Issue cannot read
        out["settings_after_base"] = {k: (list(sab[k]) if k == "switches" else sab[k])
                                      for k in ("base", "branch", "tip", "switches")}
    return out


def _stopped_acs(r):
    """1.1.6 (F9 / A6): the AC ids of the analysis committed at HEAD, or None (no readable analysis)."""
    head = _fact("head", gitops.head, r.ctx)
    an = _analysis_at(r, head, required=False)
    return list(an["acs"]) if isinstance(an, dict) and an.get("acs") else None


_PATH_CHECK_FAILS = {codes.PluginCommand.SAFETY_NET_PROOF.value: codes.CheckFailedReason.NET_SCOPE.value,
                     codes.PluginCommand.NO_PRODUCTION_CHANGE.value: codes.CheckFailedReason.PRODUCTION_CHANGED.value,
                     codes.PluginCommand.VERIFICATION_FROZEN.value: codes.CheckFailedReason.VERIFICATION_CHANGED.value}


def _test_moves(r):
    """1.1.4 (jli #274): `stopped.test_moves` — the base files the latest attempt of a path check of this procedure
    (safety-net-proof net-scope, no-production-change, verification-frozen) failed on, that HEAD still holds at the
    same path with only lines removed (gitops.removed_only): [{path, step, detail, removed, unmoved, allowed}],
    `removed` / `unmoved` = the commit gate's --test-removals at HEAD (null: the gate gave no verdict or lists no
    assertion lost), `allowed` = an allowance of this Issue already covers it. What the leader needs to build an
    `allow_test_changes` entry (moved: unmoved 0) instead of deferring the move; the engine verifies it again."""
    cfg = _config(r)
    head = _fact("head", gitops.head, r.ctx)
    found = {}
    for p in r.procedure.steps:
        if p.kind != _RUN or p.name not in cfg.command_names():
            continue
        detail = _PATH_CHECK_FAILS.get(cfg.command(p.name).get("plugin"))
        latest = (_state_steps(r).get(p.id) or {}).get("latest_attempt")
        if detail is None or not latest:
            continue
        fx = _read_facts(r, p.id, latest, required=False) or {}
        if (fx.get("outcome") or {}).get("detail") != detail or (fx.get("outcome") or {}).get("code") != \
                codes.FailureCode.CHECK_FAILED.value:
            continue
        run = fx.get("run") or {}
        if detail == codes.CheckFailedReason.NET_SCOPE.value:
            paths = ((run.get("evidence") or {}).get("scope") or {}).get("outside") or []
        else:
            paths = [v.get("path") for v in (run.get("paths_check") or {}).get("violations") or ()
                     if isinstance(v, dict) and v.get("change") == "modified"]
        for path in paths:
            if isinstance(path, str) and path not in found:
                found[path] = {"path": path, "step": p.id, "detail": detail}
    if not found:
        return []
    out = []
    for path, row in sorted(found.items()):
        try:
            if not gitops.removed_only(r.ctx, path, head):
                continue
        except (gitops.GitError, ValueError):
            continue
        out.append(row)
    if not out:
        return []
    try:
        removals = testchange.test_removals(r.ctx, r.plugin_root)
    except testchange.Refused:
        removals = {}
    # 1.2.0 A1: what that check really excuses is the ruling of its judge (policy.allowance.judge_of the check-failed
    # detail) — 1.1.6 (F4): verification-frozen takes any allowance, the safety-net checks only one held at HEAD. The
    # facts are the ones established above: stage 4 (the only caller asks from stage 4), the check failed on the path
    # (a test to it), and gitops.removed_only at HEAD = the same path and mode, a regular file, modified, lines only
    # removed.
    ctx = {"stage": codes.STAGE4, "grants": allowance.grants(r.state or {}), "removals": removals, "test": True,
           "same_mode": True, "regular": True, "removed_only": True}
    for row in out:
        g = removals.get(row["path"]) or {}
        row["removed"] = g.get("removed") if isinstance(g.get("removed"), int) else None
        row["unmoved"] = g.get("unmoved") if isinstance(g.get("unmoved"), int) else None
        row["allowed"] = allowance.ruling(allowance.Change(row["path"], "modified"),
                                          allowance.judge_of(failed=row["detail"]), ctx).verdict == allowance.ALLOW
    return out


def _base_deletions(r):
    """1.4.3 (word_app #2149: AC #7 removed four golden PNGs, the leader recommended a person's `--allow-test-change`
    for them, and resume refused it — the files were gone): `stopped.base_deletions` — the base files under a
    `verification` rule the branch deleted (merge-base..HEAD, committed), [{path, disclosed}] by path. No allowance
    covers one (an allowance is a change of content: testchange refuses it for a deleted file, verification-frozen
    fails the deletion); `disclosed` = a ③ rule switch in effect records the deletion instead (policy.allowance.switched,
    judge `frozen`, the categories as runner._switched reads them; 1.5.0: delete-orphan-goldens — a golden the engine
    finds orphaned, _orphan). A git error leaves the fact out ([])."""
    cfg = _config(r)
    try:
        head = gitops.head(r.ctx)
        rows = gitops.changed_files(r.ctx, head)
    except (gitops.GitError, ValueError):
        return []
    switches = tuple(s for s in _rule_switches(r) if s in allowance.RULE_SWITCHES)
    test = codes.VerificationCategory.TEST.value
    out = {}
    for c in rows:
        path = c.get("path")
        if c.get("where") != "committed" or c.get("change") != "deleted" or not isinstance(path, str):
            continue
        cats = [x.get("category") for x in cfg.matches(codes.PathRuleKind.VERIFICATION.value, path)]
        if not cats:
            continue
        category = test if all(x == test for x in cats) else next((x for x in cats if x and x != test), None)
        ctx = {"switches": switches, "category": category, "categories": tuple(cats),
               "fenced": allowance.fenced(path, cfg.secret_paths())}
        kind = allowance.switched("frozen", allowance.Change(path, "deleted"), ctx) if switches else None
        if kind is None and allowance.ORPHAN_GOLDENS in switches and allowance.golden_only(cats):
            ctx["orphan"] = _orphan(r, cfg, head, path)                       # 1.5.0: delete-orphan-goldens
            kind = allowance.switched("frozen", allowance.Change(path, "deleted"), ctx)
        out[path] = {"path": path, "disclosed": kind is not None}
    return [out[p] for p in sorted(out)]


def _orphan(r, cfg, head, path):
    """1.5.0 (features.delete-orphan-goldens): the deleted golden `path` is orphaned at `head` — gitops.orphan_facts
    (the engine's docs/specs/ documents no reference) judged by policy.allowance.orphaned, a test file one under
    verification rules of category test only (as runner.test_category). A git error: False (fail closed)."""
    test = codes.VerificationCategory.TEST.value
    try:
        facts = gitops.orphan_facts(r.ctx, r.ctx.base_sha, head, path,
                                    skip=(defaults.SPECS_DIR.split("{issue}")[0],))
    except (gitops.GitError, ValueError):
        return False

    def is_test(p):
        cats = [x.get("category") for x in cfg.matches(codes.PathRuleKind.VERIFICATION.value, p)]
        return bool(cats) and all(x == test for x in cats)
    return allowance.orphaned(facts, is_test)


def _budget_section(r):
    st = _state_steps(r)
    per, counted = [], {}
    for p in r.procedure.steps:
        total, n_cost = 0.0, 0
        for n in _attempt_numbers(r, p.id):
            cost = ((_read_facts(r, p.id, n, required=False) or {}).get("session") or {}).get("cost_usd")
            if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost >= 0:
                total += float(cost)
                n_cost += 1
        per.append({"step": p.id, "cost_usd": round(total, 6)})
        counted[p.id] = (total, n_cost)
    done = (codes.StepStatus.DONE.value, codes.StepStatus.SKIPPED.value)
    remaining = [p.id for p in r.procedure.steps if (st.get(p.id) or {}).get("status") not in done]
    out = {"per_step": per, "remaining_steps": remaining, "next_step": r.step}
    if getattr(r, "budget_shape", None) is not None:
        out["forecast"] = _forecast(r, counted, remaining)                       # 1.2.0 L3
    return out


FORECAST_THIS_ISSUE, FORECAST_SESSION_CAP, FORECAST_NO_SESSION = "this-issue", "session-cap", "no-session"


def _forecast(r, counted, remaining):
    """1.2.0 L3 (A wiring 3): the remaining steps' estimated cost beside the spending (leader-input budget.forecast):
    a step that cost something here → the mean of its attempts (this-issue); a role or check step that has not →
    its session's budget, the role's (a check: the leader's), an upper bound (session-cap); a run / op step → 0
    (no-session)."""
    caps = roles.session_budget_table(r.stage)
    rows = []
    for sid in remaining:
        p = r.procedure.step(sid)
        total, n = counted.get(sid, (0.0, 0))
        if n:
            est, basis = total / n, FORECAST_THIS_ISSUE
        elif p.kind in (codes.StepKind.ROLE.value, codes.StepKind.CHECK.value):
            est = caps.get(p.name if p.kind == codes.StepKind.ROLE.value else LEADER_ROLE, 0.0)
            basis = FORECAST_SESSION_CAP
        else:
            est, basis = 0.0, FORECAST_NO_SESSION
        rows.append({"step": sid, "spent_usd": round(total, 6), "attempts": n, "estimate_usd": round(float(est), 6),
                     "basis": basis})
    cost = _cost(r)
    return {"shape": {"template": r.budget_shape.get("template"), "size": r.budget_shape.get("size")},
            "soft_usd": cost["soft_usd"], "absolute_usd": cost["absolute_usd"], "spent_usd": round(cost["issue_usd"], 6),
            "rows": rows, "remaining_estimate_usd": round(sum(x["estimate_usd"] for x in rows), 6)}


def soft_budget_section(mode, shape, used):
    """1.2.0 L3: the soft-budget call's generated section (leader-limits on) — the cap's sentence as policy.limits
    explains it for the Issue's shape and this round's cost, and how to read budget.forecast."""
    return "\n".join([
        "### The soft budget of this Issue", "",
        policylimits.explain("soft-budget", {"mode": mode, "shape": shape, "used": round(float(used), 2)}), "",
        "`budget.forecast` puts the spending beside what the remaining steps may cost: per remaining step what it "
        "spent in this Issue so far and an estimate of its next cost — `this-issue` the mean of its attempts here, "
        "`session-cap` its session's budget (an upper bound: the step has not run), `no-session` a step that starts "
        "no session — and their sum, `remaining_estimate_usd`, beside what is left of `soft_usd` and `absolute_usd`. "
        "An upper bound is not a prediction: weigh the steps that have run here more."])


def _comments_section(r, analysis):
    new = r.new_comments
    if not new:
        raise LeaderError("new-collaborator-comment: the request lists no new comment")
    st = _state_steps(r)
    return {
        "new": [{"id": c["id"], "author_association": str(c.get("author_association") or ""),
                 "created_at": str(c.get("created_at") or "")} for c in new],
        "assumptions": [_clip(a) for a in (analysis or {}).get("assumptions") or []],
        "current_step": r.step,
        "passed_steps": [p.id for p in r.procedure.steps
                         if (st.get(p.id) or {}).get("status") == codes.StepStatus.DONE.value],
    }


def _ids_from_input(situation, inp):
    """The answer-schema id lists of a call, read from its leader-input.json object."""
    if situation == SR.PLAN_GATE.value:
        pg = inp["plan_gate"]
        return {"requirement_rows": [x["row"] for x in pg["requirement_rows"]],
                "templates": [t["name"] for t in pg["templates"]]}
    if situation == SR.DONE_GATE.value:
        dg = inp["done_gate"]
        return {"ac_ids": list(dg["acs"]), "discovery_ids": [d["id"] for d in dg["discoveries"]]}
    if situation == SR.NEW_COMMENT.value:
        return {"comment_ids": [c["id"] for c in inp["comments"]["new"]]}
    if situation == SR.STEP_REMOVAL_REQUEST.value:
        return {"skippable_steps": list(inp["removal"]["skippable_steps"])}
    if situation == SR.PR_REVIEW.value:
        return {"review_ids": [x["id"] for x in inp["pr_review"]["new"]]}
    return {}


def _dispositions(inp):
    """Stage 3 (E19): `followup` while the Issue has not reached its cap, `duplicate` with a candidate."""
    gone = set()
    if any(n.get("field") == codes.DiscoveryDisposition.FOLLOWUP.value for n in inp["allowed"]["narrowed"]):
        gone.add(codes.DiscoveryDisposition.FOLLOWUP.value)
    if not inp["done_gate"]["followup_candidates"]:
        gone.add(codes.DiscoveryDisposition.DUPLICATE.value)
    return [d for d in codes.DiscoveryDisposition.values() if d not in gone]


def _answer_ids(r, inp):
    """The answer-schema id lists of a call: what its leader-input.json object offers (+ the request's
    plan_role_steps, which the object does not repeat)."""
    sit = r.situation
    if r.stage < 3:
        return _ids_from_input(sit, inp)
    al = inp["allowed"]
    bases = {_TC_BASES: _test_change_bases(r.stage, sit, r.state)}
    if sit == SR.PLAN_GATE.value:
        pg = inp["plan_gate"]
        steps = {s for t in pg["templates"] for s in t["steps"]}
        role_steps = [s for s in _need(r, "plan_role_steps") if s in steps]
        usable = [c["id"] for c in pg["catalog"] if c["usable"] and c["class"] not in catalog.NOT_REQUESTABLE_CLASSES]
        drop = [i for t in (pg.get("stage_select") or {}).get("templates") or () for i in t["droppable"]]
        return dict(_ids_from_input(sit, inp), models=al["models"], efforts=al["efforts"],
                    plan_role_steps=role_steps, droppable_steps=list(dict.fromkeys(drop)),       # 1.2.0 L6
                    catalog_steps=usable if r.origin_template is None else [], **bases)
    if sit == SR.DONE_GATE.value:
        dg = inp["done_gate"]
        return dict(_ids_from_input(sit, inp), fix_ids=[f["id"] for f in dg["included_fixes"]],
                    finding_ids=[o["id"] for o in dg.get("open_findings") or ()],         # 1.2.0 L8
                    dispositions=_dispositions(inp), candidate_issues=[c["number"] for c in dg["followup_candidates"]],
                    **bases)
    if _situations(r.stage)[sit] == _S3_ENVELOPE:
        return {"requirement_rows": [x["row"] for x in (inp["defer"] or {"requirement_rows": []})["requirement_rows"]],
                "models": al["models"], "efforts": al["efforts"],
                "close_reasons": codes.CloseReason.values() if A.CLOSE_AS_DECIDED.value in al["answers"] else [],
                **bases}
    return _ids_from_input(sit, inp)


def binary_unreviewed(state):
    """1.4.3 (jli #331): the changed binary files no review opened (state.binary_unreviewed), paths sorted unique —
    the done gate's `binary_unreviewed`; [] when none."""
    return sorted({_clip(x["path"]) for x in (state or {}).get("binary_unreviewed") or ()
                   if isinstance(x, dict) and isinstance(x.get("path"), str) and x["path"]})


def manual_refs(r):
    """The AC ids a done-gate `manual` verdict may name (check_answer `checklist_acs`): those the Manual Test
    Checklist references (None = no readable checklist) — 1.0.4 (D1, stage 3+): and those a role reported under a
    registered outside check (state.outside_checks; the pull request lists the check with its command)."""
    refs = _checklist_acs(r, _fact("head", gitops.head, r.ctx))
    if r.stage >= 3:
        outside = {a for o in (r.state or {}).get("outside_checks") or () if isinstance(o, dict)
                   for a in o.get("acs") or () if isinstance(a, int)}
        if outside:
            refs = set(refs or ()) | outside
    return refs


def _checklist_acs(r, head):
    """AC ids the Manual Test Checklist references (acparse reference parser), None if unreadable."""
    rel = None
    for p in r.procedure.steps:
        if p.kind == _ROLE and p.name == "qa":
            rel = next((o for o in p.declared_outputs if not globs.is_glob(o)), None)     # 1.1.8: not qa-report.md
            if rel:
                break
    rel = rel or _specs(r.paths.issue, "manual-test-checklist.md")
    text, _ = _fact("checklist", _blob, r.ctx, head, rel)
    if text is None:
        return None
    try:
        return set(acparse.parse_test_case_refs(text))
    except acparse.AcError:
        return None


def call(request):
    """Run one leader call for `request` (a LeaderRequest); return a LeaderResult.

    Steps 1–7 of the module docstring. Raises LeaderError (nothing spawned → engine-error),
    facts.FactMissing (→ infra fact-collection, before any session), session.SessionError
    (→ engine-error). Does not write state.json / log.jsonl and does not apply the answer;
    the caller logs `leader-call` start / end, applies the answer through
    lifecycle.apply_answer(…, who=leader), appends the note to leader-decision.md, records
    state.leader_calls and the counters (session B, V4–V8).

    The caller also checks the judge canary record before the call (the leader is a judge
    session, D10 — canaryrun is L4); the key is recorded in each brief.
    """
    r = request
    if not isinstance(r, LeaderRequest):
        raise LeaderError("call() needs a LeaderRequest")
    _check_request(r)
    sit = r.situation
    analysis = None
    if sit == SR.PLAN_GATE.value:
        analysis = _analysis_at(r, _fact("head", gitops.head, r.ctx), required=True)
    try:
        allowed = allowed_answers(sit, r.state, r.procedure, r.step, mode=r.mode, analysis=analysis,
                                  decision_marker=bool(r.decision_marker),
                                  soft_acknowledged=bool(r.soft_acknowledged),
                                  origin_template=r.origin_template, stage=r.stage, **_allowed_fields(r))
    except ValueError as e:
        raise LeaderError(str(e)) from None
    if allowed.escalate_only:                    # D9: nothing to decide — no session
        return LeaderResult(situation=sit, called=False, allowed=allowed)
    probe = build_input(r, allowed, 1)           # FactMissing / LeaderError before anything is made
    _answer_schema(sit, allowed, _answer_ids(r, probe), r.stage)
    sysprompt, sources, sysrecord = _system_prompt(r.ctx)
    version = r.cli_version or session.cli_version("claude", r.environ)
    key = canary.canary_key(version, render.template_hash(_JUDGE), _JUDGE,
                            canary.account_tag(canary.claude_config_dir(r.environ)))
    checklist = manual_refs(r) if sit == SR.DONE_GATE.value else None
    sessions, costs, errors, inp = [], [], [], None
    for retry in range(defaults.leader_format_retries(sit) + 1):
        n = _new_folder(r)
        sessions.append(n)
        if retry == 0:                            # nothing was written since the probe
            inp = probe
            inp["call"]["attempt"] = n
        else:
            inp = build_input(r, allowed, n, retry, errors)
        ids = _answer_ids(r, inp)
        verdict, value, cost = _session(r, allowed, n, retry, errors, inp, ids,
                                        _answer_schema(sit, allowed, ids, r.stage), sysprompt, sources, version,
                                        key, checklist, sysrecord)
        costs.append(cost)
        common = {"situation": sit, "called": True, "attempts": len(sessions), "cost_usd": _sum_cost(costs),
                  "allowed": allowed, "sessions": sessions, "input": inp}
        if verdict == "answer":
            problem = _engine_test_change_problem(r, value)
            if problem and retry < defaults.leader_format_retries(sit):
                errors = [(codes.LeaderFormatReason.TEST_CHANGES_INVALID.value, problem)]
                continue
            return LeaderResult(answer=value["answer"], step=value["step"], reason=value["reason"],
                                note=value["note"], recommendation=value["recommendation"],
                                extra=_extra(sit, value, r.stage), **common)
        if verdict == "format":
            errors = value
            continue
        if verdict == "failed":
            return LeaderResult(failed={"code": value, "detail": None}, **common)
        if verdict == "quota":
            return LeaderResult(quota_reset_at=value, **common)
        if verdict == "infra":
            return LeaderResult(stop=SR.INFRA_STOP.value, infra=value, **common)
        return LeaderResult(stop=value, **common)
    return LeaderResult(situation=sit, called=True, attempts=len(sessions), cost_usd=_sum_cost(costs),
                        allowed=allowed, sessions=sessions, input=inp,
                        failed={"code": codes.FailureCode.OUTPUT_FORMAT.value, "detail": errors[0][0]})


def _engine_test_change_problem(r, value):
    """1.1.6 (F9): why the engine would refuse the answer's `allow_test_changes` (request.test_change_check), or None."""
    check = getattr(r, "test_change_check", None)
    if not callable(check) or not isinstance(value, dict) or not value.get("allow_test_changes"):
        return None
    problem = check(value)
    return f"allow_test_changes refused by the engine: {problem}"[:1000] if problem else None


# --- one leader session -----------------------------------------------------------------------

_JUDGE = codes.RoleClass.JUDGE.value
_CHECK = codes.AttemptKind.CHECK.value


class _NoOutputs:
    """The step facts.finish_facts collects for: a check-kind step without outputs (a leader
    session writes nothing; its `kind` is set to check / leader afterwards)."""
    kind = codes.StepKind.CHECK.value
    outputs = ()

    def __init__(self, step_id):
        self.id = step_id


def _allowed_fields(r):
    """The stage-3 arguments of allowed_answers (nothing before stage 3)."""
    if r.stage < 3:
        return {}
    cfg = _config(r)
    out = {"models": cfg.allowed_models(), "efforts": cfg.allowed_efforts()}
    if r.situation == SR.PLAN_GATE.value:
        out["templates"] = _need(r, "templates")
        out["bug_issue"] = r.bug_issue
        if _test_change_on(r):
            out["test_change"] = True            # 1.2.0 A3
        if _bug_route_on(r):
            out["route_bug"] = True         # 1.5.7 D2 P7
    elif r.situation == SR.STEP_REMOVAL_REQUEST.value:
        out["skippable_steps"] = _removal_section(r)["skippable_steps"]
    elif r.situation == SR.BLOCKED.value:
        out["committed_analysis"] = _committed_analysis(r)
    sw = ((judgment.RISK_TO_LEADER,) if _risk_to_leader_on(r) else ()) \
        + ((judgment.ADDITIVE_SCHEMA,) if _additive_schema_on(r) else ())
    if sw:
        out["switches"] = sw                                  # 1.2.0 D1; 1.5.7 D2 P1b
    if _plan_reuse_on(r):                                     # 1.5.7 A P1
        out["switches"] = out.get("switches", ()) + (judgment.PLAN_DECISION_REUSE,)
        out["human_plan"] = r.human_plan["reuse"]
    if _leader_limits_on(r):
        out["per_round"] = True                               # 1.2.0 L2
    if r.situation == SR.LIMIT_REACHED.value:
        out["limit"] = r.limit_reached                        # 1.2.0 L2
    return out


def _plan_reuse_on(r):
    """1.5.7 A P1: features.plan-decision-reuse is in effect for this plan-gate call (stage 3+, the request's settings) and
    the request carries a person's earlier decision this analysis may take (LeaderRequest.human_plan). Off or none: the
    plan gate of before."""
    return (r.situation == SR.PLAN_GATE.value and _stage3(r.stage) and isinstance(getattr(r, "human_plan", None), dict)
            and features.enabled(r.config, judgment.PLAN_DECISION_REUSE))


PLAN_NOTES = "plan-notes-to-done-gate"
"""1.5.7 A P2: the switch that carries a person's plan-gate notes to the done gate (features.KNOWN)."""


def _plan_notes_on(r):
    """1.5.7 A P2: features.plan-notes-to-done-gate is in effect for this done-gate call (stage 3+, the request's settings)
    and the request carries the person's plan decisions (LeaderRequest.human_plan_decisions, a list — empty when there is
    none). Off: the done gate of before."""
    return (r.situation == SR.DONE_GATE.value and _stage3(r.stage)
            and isinstance(getattr(r, "human_plan_decisions", None), list) and features.enabled(r.config, PLAN_NOTES))


def _done_approval_on(r):
    """1.5.8 A: features.done-approval-reuse is in effect for this done-gate call (stage 3+, the request's settings) and
    the request carries a person's earlier approve (LeaderRequest.human_approval). Off or none: the done gate of before."""
    return (r.situation == SR.DONE_GATE.value and _stage3(r.stage)
            and isinstance(getattr(r, "human_approval", None), dict)
            and features.enabled(r.config, judgment.DONE_APPROVAL_REUSE))


def _leader_limits_on(r):
    """1.2.0 L2 (plan-4-5 §3.2): features.leader-limits is in effect for this call (stage 3+, the request's settings):
    the count caps count this review round (statemachine.round_used)."""
    return _stage3(r.stage) and features.enabled(r.config, "leader-limits")


def additive_schema_steps():
    """1.5.7 D2 P1b: the catalog steps a leader's plan of an additive-schema analysis has (policy.judgment's
    switched.additive-schema `steps`: data-design, data-review — data, not names in the code)."""
    return tuple(judgment.table()["switched"][judgment.ADDITIVE_SCHEMA]["steps"])


def _additive_schema_on(r):
    """1.5.7 D2 P1b: features.additive-schema is in effect for this plan-gate call (stage 3+, the request's settings)
    and every additive_schema_steps step is usable in this repository's catalog (a plan could not add one otherwise —
    the risk stays a human's, no session spent on an escalate only). policy.judgment then gives additive-schema the
    leader's level (switched.additive-schema)."""
    if not (_stage3(r.stage) and r.situation == SR.PLAN_GATE.value
            and features.enabled(r.config, judgment.ADDITIVE_SCHEMA)):
        return False
    usable = {c.get("id") for c in getattr(r, "catalog", None) or () if isinstance(c, dict) and c.get("usable")}
    return set(additive_schema_steps()) <= usable


def additive_schema_lifted(r, analysis):
    """1.5.7 D2 P1b: the plan gate reaches the leader because of the switch — _additive_schema_on, a risk-high
    analysis whose risk_kinds names additive-schema and no other human kind (codes.HUMAN_RISK_KINDS)."""
    kinds = (analysis or {}).get("risk_kinds") or ()
    return bool(_additive_schema_on(r) and (analysis or {}).get("risk") == codes.Risk.HIGH.value
                and codes.RiskKind.ADDITIVE_SCHEMA.value in kinds
                and not (set(kinds) & codes.HUMAN_RISK_KINDS) - {codes.RiskKind.ADDITIVE_SCHEMA.value})


def _additive_schema_section(analysis):
    """1.5.7 D2 P1b: plan_gate.additive_schema — the steps the plan adds and the analysis' `## Schema change`."""
    sc = analysis.get("schema_change") or {}
    return {"steps": list(additive_schema_steps()),
            "migrations": [_clip(x) for x in sc.get("migrations") or ()],
            "adds": [_clip(x) for x in sc.get("adds") or ()],
            "tests": [_clip(x) for x in sc.get("tests") or ()],
            "unchanged": [_clip(x) for x in sc.get("unchanged") or ()]}


def _risk_to_leader_on(r):
    """1.2.0 D1 (plan-e-3 §2.2 ③-d): features.risk-to-leader is in effect for this call (stage 3+, the request's
    settings — enabled only with features.disclosure on): the plan gate keeps `plan` for a risk-high analysis of no
    level-3 kind, a split proposal, an open prerequisite and a bug Issue offered no repro-red template (the leader
    decides; the pull request discloses fix-without-repro), and the leader's sentences say so (_rule_switches).
    Off: the plan gate of before."""
    return _stage3(r.stage) and features.enabled(r.config, judgment.RISK_TO_LEADER)


def _rule_switches(r):
    """1.2.0 A4 / C1: the ③ rule switches in effect for this call whose sentences policy.allowance.explain turns —
    allow-test-change (_test_change_on) and allow-foreign-file (stage 3+, features.enabled: with disclosure on). ()
    when none (the text of before). 1.2.0 B2: every policy.allowance.RULE_SWITCHES one in table order —
    allow-config-change too, what the instruction's allowance sections are written for (_instruction). 1.2.0 D1:
    risk-to-leader too (_risk_to_leader_on)."""
    return (tuple(s for s in allowance.RULE_SWITCHES if _stage3(r.stage) and features.enabled(r.config, s))
            + ((ownership.FOREIGN_FILE,) if _stage3(r.stage) and features.enabled(r.config, ownership.FOREIGN_FILE)
               else ())
            + ((judgment.RISK_TO_LEADER,) if _risk_to_leader_on(r) else ()))          # 1.2.0 D1


def _text_switches(r):
    """The switches the leader's task text is read with: _rule_switches, then 1.2.0 L6 stage-select at a plan gate
    whose request carries the engine's selection (features.stage-select in effect — the {{stage-select:…}} sentences
    on). Off: _rule_switches alone, the text of before. 1.5.7 D2 P7: then bug-route at a plan gate
    (_bug_route_on — the {{allowance:leader.bug-route}} sentence). 1.5.8 A: done-approval-reuse after the plan-notes one
    (_done_approval_on — the {{allowance:leader.human-approval}} sentence). 1.5.7 D2 P1b: then additive-schema
    (_additive_schema_on — the {{allowance:leader.additive-schema}} sentence)."""
    return (_rule_switches(r) + ((stages.SWITCH,) if r.situation == SR.PLAN_GATE.value
                                 and getattr(r, "stage_select", None) is not None else ())
            + ((judgment.PLAN_DECISION_REUSE,) if _plan_reuse_on(r) else ())          # 1.5.7 A P1
            + ((PLAN_NOTES,) if _plan_notes_on(r) and any(d["acs"] for d in r.human_plan_decisions) else ())
            + ((judgment.DONE_APPROVAL_REUSE,) if _done_approval_on(r) else ())       # 1.5.8 A
            + ((BUG_ROUTE,) if r.situation == SR.PLAN_GATE.value and _bug_route_on(r) else ())
            + ((judgment.ADDITIVE_SCHEMA,) if _additive_schema_on(r) else ()))


def _code_comments_on(r):
    """1.3.0 C1: features.code-comments is in effect for this call (stage 3+, the request's settings — enabled only
    with disclosure and role-text-v2 on): the done gate's disclosure section ends with the comments paragraph
    (instructions.disclosure_review_section(comments=True)). Off: the text of before."""
    return _stage3(r.stage) and features.enabled(r.config, "code-comments")


def _bug_route_on(r):
    """1.5.7 D2 P7: features.bug-route is in effect for this call (stage 3+, the request's settings — enabled only
    with disclosure and risk-to-leader on): a bug whose fix changes no production code is offered its routed row
    (template_row). Off: bug's."""
    return _stage3(r.stage) and features.enabled(r.config, BUG_ROUTE)


def _test_change_on(r):
    """1.2.0 A3: features.allow-test-change is in effect for this call (stage 3+, the request's settings — enabled only
    with features.disclosure on): a tests-only analysis keeps the templates that freeze the base tests, and their plan
    needs no allow_test_changes. 1.2.0 A4: and every leader call's allowance sentences read as policy.allowance.explain
    gives them with the switch (_instruction). Off: the plan gate of before."""
    return _stage3(r.stage) and features.enabled(r.config, "allow-test-change")


UNREADABLE = "unreadable"


def _committed_analysis(r):
    """1.2.0 D1: policy.judgment's `committed_analysis` fact — the analysis committed at HEAD: None (no analysis.md:
    analyze itself blocked), UNREADABLE (it does not parse) or the parsed analysis."""
    head = _fact("head", gitops.head, r.ctx)
    text, _ = _fact("analysis", _blob, r.ctx, head, _specs(r.paths.issue, "analysis.md"))
    if text is None:
        return None
    an = _analysis_at(r, head, required=False)
    return UNREADABLE if an is None else an


def _close_risk(r):
    """K8-3 (A2 for blocked): the analysis committed at HEAD says risk high, or no risk can be read from
    it → closing is a human's decision. No committed analysis (analyze itself blocked) → False. 1.2.0 D1: the rule is
    policy.judgment's (narrowing close-risk) on _committed_analysis."""
    facts = {"stage": max(r.stage, 3), "seat": judgment.LEADER, "mode": codes.RunMode.ATTENDED.value,
             "close_allowed": True, "plan_done": True, "committed_analysis": _committed_analysis(r)}
    return any(reason == codes.NarrowReason.CLOSE_RISK.value
               for reason, _ in judgment.narrowed(SR.BLOCKED.value, facts))


def _answer_schema(situation, allowed, ids, stage=2):
    try:
        return render_answer_schema(situation, allowed, ids, stage=stage)
    except (ValueError, schema.SchemaError) as e:
        raise LeaderError(f"{situation}: no answerable schema: {e}") from None


def _sum_cost(costs):
    known = [c for c in costs if isinstance(c, (int, float)) and not isinstance(c, bool)]
    return round(sum(known), 6) if known else None


def _extra(situation, ans, stage=2):
    out = _extra_fields(situation, ans, stage)
    if ans.get("allow_test_changes"):               # 1.1.3: plan-gate, done-gate, blocked, on-fail-exceeded (stage 4)
        out["allow_test_changes"] = [dict(x) for x in ans["allow_test_changes"]]
    return out


def _extra_fields(situation, ans, stage=2):
    if situation == SR.PLAN_GATE.value:
        plan = ans.get("plan")
        if _stage3(stage) and plan is not None:
            plan = {"template": plan["template"], "adjust": plan.get("adjust", []), "models": plan.get("models", []),
                    "new_template_candidate": plan["new_template_candidate"],
                    **({"drop": list(plan["drop"])} if plan.get("drop") else {})}               # 1.2.0 L6
        return {"requirements": ans["requirements"], "missing_requirements": ans["missing_requirements"],
                "plan": plan, "close": ans["close"]}
    if situation == SR.DONE_GATE.value:
        out = {"ac_verdicts": ans["ac_verdicts"], "discoveries": ans.get("discoveries", [])}
        if _stage3(stage):
            out["included_fixes"] = ans.get("included_fixes", [])
            out["findings"] = ans.get("findings", [])           # 1.2.0 L8
        return out
    if situation == SR.NEW_COMMENT.value:
        return {"comments": ans["comments"]}
    if situation == SR.STEP_REMOVAL_REQUEST.value:
        return {"skip_step": ans["skip_step"]}
    if situation == SR.PR_REVIEW.value:
        return {"reviews": ans.get("reviews", [])}
    if _stage3(stage) and _situations(stage)[situation] == _S3_ENVELOPE:
        out = {"defer": ans.get("defer"), "session": ans.get("session")}
        if ans.get("close") is not None:
            out["close"] = ans["close"]
        return out
    return {}


def _new_folder(r):
    if r.kind == _CHECK:
        return store.new_attempt(r.paths, r.state, r.step)
    return store.new_leader_call(r.paths)


def _folder(r, n):
    return r.paths.attempt_dir(r.step, n) if r.kind == _CHECK else r.paths.leader_dir(n)


def _in_dir(r, n):
    return r.paths.in_dir(r.step, n) if r.kind == _CHECK else r.paths.leader_in_dir(n)


def _write_in(r, n, name, text):
    if r.kind == _CHECK:
        return store.write_in_file(r.paths, r.step, n, name, text)
    return store.write_leader_in_file(r.paths, n, name, text)


def _write_brief(r, n, brief):
    if r.kind == _CHECK:
        return store.write_brief(r.paths, r.step, n, brief)
    return store.write_leader_brief(r.paths, r.step, n, brief)


def _write_result_schema(r, n, text):
    if r.kind == _CHECK:
        return store.write_result_schema(r.paths, r.step, n, text)
    return store.write_leader_result_schema(r.paths, n, text)


def _write_result(r, n, result):
    if r.kind == _CHECK:
        return store.write_result(r.paths, r.step, n, result)
    return store.write_leader_result(r.paths, n, result)


def _write_facts(r, n, fx):
    if r.kind == _CHECK:
        return store.write_facts(r.paths, r.step, n, fx)
    return store.write_leader_facts(r.paths, r.step, n, fx)


def _system_prompt(ctx):
    """(text, sources, record): CLAUDE.md + .claude/CLAUDE.md + the leader role file, base-SHA blobs.
    `record` = brief `system_prompt` (1.2.0 M3, as driver._system_prompt): the text's sha256 and, when the
    body is the plugin default, that file and its sha256."""
    base = ctx.base_sha
    parts, sources = [], []
    plugin = None
    for path in ("CLAUDE.md", ".claude/CLAUDE.md"):
        text, sha = _blob(ctx, base, path)
        parts.append(text)
        if text is not None:
            sources.append({"path": path, "blob": sha})
    body, sha = _blob(ctx, base, LEADER_ROLE_FILE)
    if body is not None:
        sources.append({"path": LEADER_ROLE_FILE, "blob": sha})
    elif os.path.isfile(PLUGIN_LEADER_ROLE_FILE):
        with open(PLUGIN_LEADER_ROLE_FILE, encoding="utf-8") as f:
            body = f.read()
        plugin = {"path": f"data/roles/{LEADER_ROLE}.md", "sha256": render.text_sha256(body)}
    else:
        raise LeaderError(f"no leader role file: {LEADER_ROLE_FILE} at the base SHA nor the plugin default")
    try:
        text = instructions.system_prompt(parts[0], parts[1], body)
    except ValueError as e:
        raise LeaderError(f"leader role file: {e}") from None
    return text, sources, {"sha256": render.text_sha256(text), "plugin_role_file": plugin}


def _bullets(items):
    return "\n".join(f"- `{i}`" for i in items)


def _instruction(r, allowed, in_dir, in_files, docs, n, retry, errors):
    """The `-p` text: the leader frame + the situation's task text + this call
    (instructions.build_leader_instruction, session C — scope §2.0, §4.1), then the allowed
    answers of this call (the same lists as the schema enums and leader-input.json `allowed`)."""
    try:
        base = instructions.build_leader_instruction(r.situation, {
            "issue": r.paths.issue, "step": r.step, "attempt": n, "in_dir": in_dir, "in_files": in_files,
            "docs": docs, "format_retry": retry,
            "errors": [_clip(_error_line(e)) for e in errors[:_ERRORS_MAX]]}, stage=r.stage,
            **({"disclosure": True} if r.disclosure is not None else {}),
            **({"test_change": True} if r.disclosure is not None and _test_change_on(r) else {}),
            **({"comments": True} if r.disclosure is not None and _code_comments_on(r) else {}),       # 1.3.0 C1
            **({"switches": _text_switches(r)} if _text_switches(r) else {}))        # 1.2.0 A4, B2, C1, D1, L6
    except (ValueError, OSError) as e:
        raise LeaderError(f"leader instruction: {e}") from None
    if r.situation == SR.SOFT_BUDGET.value and getattr(r, "budget_shape", None) is not None:       # 1.2.0 L3
        base = base.rstrip() + "\n\n" + soft_budget_section(r.mode, r.budget_shape, _cost(r)["issue_usd"])
    if r.situation == SR.PLAN_GATE.value and r.stage >= 3 and getattr(r, "methods", None) is not None:  # 1.2.0 R8b
        base = base.rstrip() + "\n\n" + methods_section()
    if r.situation == SR.PLAN_GATE.value and r.stage >= 3 and getattr(r, "evidence", None) is not None:  # 1.3.0 E1
        base = base.rstrip() + "\n\n" + evidence_section()
    if r.situation in (SR.PLAN_GATE.value, SR.DONE_GATE.value) and r.stage >= 3 \
            and getattr(r, "health", None) is not None:                                                  # 1.4.0 H1
        base = base.rstrip() + "\n\n" + health_section(r.situation)
    if r.situation == SR.DONE_GATE.value and r.stage >= 3 and binary_unreviewed(r.state):            # 1.4.3
        base = base.rstrip() + "\n\n" + instructions.binary_done_gate_section()
    where = (f"check step `{r.step}` attempt {n}" if r.kind == _CHECK
             else f"leader call {n} (situation attached to step `{r.step}`)")
    ans = ["## Your answer", "", f"This session: {where}.", "",
           "### Outputs", "", "None: you write no file. Writing any file stops the Issue (security boundary).", "",
           "### Allowed answers", "",
           "Return the structured output only (its schema is given separately). The engine acts on the "
           "enum fields only — `answer`, `reason`, `step`, `recommendation` and the situation fields — and "
           "never on `note`, `evidence` or any other free text: those are for the human and the next role.",
           "", "Allowed answers for this call:", "", _bullets(allowed.answers)]
    if allowed.rerun_steps:
        ans += ["", "Steps `rerun` may name:", "", _bullets(allowed.rerun_steps)]
    if allowed.narrowed:
        ans += ["", "Removed by the engine (not yours to choose):", ""]
        ans += [f"- `{', '.join(a) or codes.NARROWING_FIELDS[reason]}` — {reason}" for reason, a in allowed.narrowed]
    if A.ESCALATE.value in allowed.answers:
        ans += ["", "With `escalate`, `recommendation` names the answer you recommend to the human (one of "
                + ", ".join(f"`{a}`" for a in _recommendable(r.situation, allowed)) + ")."]
    limits = instructions.limits_section(r.situation, _counters(r), cap=(r.limit_reached or {}).get("cap")) \
        if _leader_limits_on(r) else None
    if limits is not None:
        base = base.rstrip() + "\n\n" + limits                                 # 1.2.0 L2
    return base.rstrip() + "\n\n" + "\n".join(ans) + "\n"


def _control_entry(path):
    st = os.lstat(path)
    if stat.S_ISREG(st.st_mode):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 16), b""):
                h.update(chunk)
        return f"file:{'x' if st.st_mode & 0o111 else '-'}:{h.hexdigest()}"
    if stat.S_ISLNK(st.st_mode):
        return "link:" + os.readlink(path)
    return "other"


def _control_snapshot(ctx, issue):
    """{worktree-relative path: identity} of every control entry on disk (ignored and untracked
    too; real directories descended, links never followed) — compared before / after a session."""
    out = {}
    stack = [(ctx.work_tree, "")]
    while stack:
        d, rel = stack.pop()
        try:
            entries = list(os.scandir(d))
        except (FileNotFoundError, NotADirectoryError):
            continue
        for e in entries:
            rp = e.name if not rel else rel + "/" + e.name
            if not rel and e.name == ".git":
                continue
            try:
                is_dir = e.is_dir(follow_symlinks=False)
            except OSError:
                is_dir = False
            if is_dir:
                stack.append((e.path, rp))
            elif globs.is_control_file(rp, issue) or e.name.lower() in globs.CONTROL_FOLDERS:
                try:
                    out[rp] = _control_entry(e.path)
                except FileNotFoundError:
                    continue
    return out


def _session(r, allowed, n, retry, errors, inp, ids, answer_schema, sysprompt, sources, version, key, checklist,
             sysrecord=None):
    """One leader session in folder n → (verdict, value, cost_usd).

    verdict "answer" (value: the accepted answer), "format" ([(code, detail)]), "failed"
    (a LEADER_FAILED_CODES value), "quota" (reset epoch seconds), "infra" ({"detail", "reset_at"}: an
    infra-stop, LeaderResult.infra), "stop" (another StopReason value)."""
    ctx = r.ctx
    issue = r.paths.issue
    in_dir = _in_dir(r, n)
    _write_in(r, n, _INPUT_FILE, json.dumps(inp, ensure_ascii=False, indent=1) + "\n")
    for name, text in _in_texts(r, inp["in_files"], (inp.get("done_gate") or {}).get("open_findings") or ()):
        _write_in(r, n, name, text)
    in_files = [_INPUT_FILE] + list(inp["in_files"])
    profile = roles.plugin(LEADER_ROLE)
    model, effort = profile.model["default"]
    tools = list(profile.tools)
    max_usd = session.session_budget(LEADER_ROLE)
    instruction = _instruction(r, allowed, in_dir, in_files, inp["docs"], n, retry, errors)
    rpaths = dict(r.render_paths(r.kind, r.step, n))
    rpaths["in_dir"] = in_dir                    # this session's own in/ (check: runs/…, leader: leader/<k>/)
    try:
        rin = render.RenderInput(
            kind="role", role=LEADER_ROLE, role_class=_JUDGE, step=r.step, attempt=n, issue=issue, outputs=[],
            paths=rpaths, config=_config_raw(r), model=model, effort=effort, tools=tools, max_budget_usd=max_usd,
            json_schema=answer_schema, instruction=instruction, system_prompt=sysprompt, resume=None,
            bash_timeout_ms=defaults.RUN_TIMEOUT_MIN * 60 * 1000)
        lim = session.session_limits(rin, r.limits)
        schema_text = rin.json_schema_text()          # 1.2.0 M3: what --json-schema gets, for a replay
    except (render.RenderError, session.SessionError) as e:
        raise LeaderError(f"leader session render: {e}") from None
    head = _fact("start_head", gitops.head, ctx)
    brief = {
        "format": defaults.FORMAT, "issue": issue, "step": r.step, "attempt": n, "kind": r.kind,
        "base_sha": ctx.base_sha, "start_head": head, "created_at": store.now_ts(),
        "role": LEADER_ROLE, "role_class": _JUDGE, "result_kind": "leader",
        "leader": {"situation": r.situation, "schema": _situations(r.stage)[r.situation],
                   "allowed_answers": list(allowed.answers), "format_retry": retry},
        "instruction": instruction, "system_prompt_sources": sources,
        **({"system_prompt": sysrecord} if sysrecord is not None else {}),
        "inputs": list(inp["docs"]), "in_dir": in_dir, "in_files": in_files, "outputs": [], "checks": [],
        "rule_checks": [], "facts": {}, "returned": None, "reentry": None,
        "session": {"model": model, "effort": effort, "tools": tools, "max_budget_usd": max_usd,
                    "wall_clock_s": int(lim["wall_clock_s"]), "no_output_s": int(lim["no_output_s"]),
                    "resume": None, "cli_version": version, "canary_key": key},
        "run": None,
        "result_schema": {"name": _situations(r.stage)[r.situation], "sha256": render.text_sha256(schema_text),
                          "file": store.RESULT_SCHEMA_FILE},
    }
    _write_result_schema(r, n, schema_text)
    _write_brief(r, n, brief)
    start = facts.start_facts(ctx, r.step, n, issue, codes.StepKind.CHECK.value)
    before = _fact("control_files", _control_snapshot, ctx, issue)
    # 1.5.7 Q1 (word_app #2174 / #2416): a judge attempt that failed (analyze, foreign-output) leaves its draft dirty
    # and the stop comes here — that file was not written by this session; one it changes still is.
    dirty_before = _fact("start_tree", facts.dirty_snapshot, ctx, start["start_tree"])
    sres = session.run_session(rin, _folder(r, n), r.environ, limits=r.limits, version=version)
    structured = sres.structured
    if structured is not None:
        _write_result(r, n, structured)
    try:
        fx = facts.finish_facts(ctx, start, r.procedure, _NoOutputs(r.step))
        fx["kind"] = r.kind
        warnings = fx["warnings"]
        sess = facts._session_part(sres, warnings)
        facts._record_effort(sess, model, effort, warnings)
        fx["session"] = sess
        fx["exit_code"] = sres.exit_code
        fx["judge_writes_outside"] = _fact("attempt_changes", facts.attempt_changes, ctx, fx["start_head"],
                                           fx["end_head"], fx["end_tree"], dirty_before)
        after = _fact("control_files", _control_snapshot, ctx, issue)
        moved = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
        fx["control_files"] = {"ok": not moved, "changed": moved}
    except (gitops.UnsafePath, fsafe.UnsafePath):
        return "stop", SR.UNSAFE_PATH.value, None
    cost = sess.get("cost_usd")
    verdict, value, outcome = _judge(r, sres, fx, structured, allowed, ids, checklist, inp)
    fx["outcome"] = outcome
    _write_facts(r, n, fx)
    return verdict, value, cost


def _outcome(status, code=None, detail=None, stop=None):
    return {"status": status, "code": code, "detail": detail, "stop": stop}


def _judge(r, sres, fx, structured, allowed, ids, checklist, inp):
    """(verdict, value, facts outcome) of one leader session — boundary first (scope D12)."""
    S = codes.StepStatus
    E = codes.SessionEnd
    FC = codes.FailureCode
    sess = fx["session"]
    for bad, reason in ((not fx["control_files"]["ok"], SR.CONTROL_FILE.value),
                        (bool(fx["judge_writes_outside"]), SR.JUDGE_WROTE_OUTSIDE.value)):
        if bad:
            return "stop", reason, _outcome(S.NEEDS_HUMAN.value, stop=reason)
    end = sess["end"]
    if end == E.BUDGET.value:
        return "failed", FC.SESSION_LIMIT.value, _outcome(S.NEEDS_HUMAN.value, code=FC.SESSION_LIMIT.value)
    if end != E.COMPLETED.value:
        q = getattr(sres, "quota_reset_at", None)
        if end == E.ERROR.value and q is not None and float(q) - _now() <= defaults.INFRA_WAIT_MAX_S:
            return "quota", q, _outcome(S.FAILED.value, code=FC.INFRA.value, detail=codes.InfraReason.QUOTA.value)
        detail = {E.WALL_CLOCK.value: codes.InfraReason.WALL_CLOCK.value,
                  E.NO_OUTPUT.value: codes.InfraReason.NO_OUTPUT.value}.get(
            end, codes.InfraReason.QUOTA.value if q is not None else codes.InfraReason.API.value)
        infra = {"detail": detail, "reset_at": q if detail == codes.InfraReason.QUOTA.value else None}
        return "infra", infra, _outcome(S.NEEDS_LEADER.value, code=FC.INFRA.value, detail=detail,
                                        stop=SR.INFRA_STOP.value)
    errs = check_answer(r.situation, structured, allowed, ids, checklist_acs=checklist,
                        origin_template=r.origin_template, stage=r.stage, inp=inp,
                        followups_made=_followup_ids(r.state), test_change=_test_change_on(r))
    if errs:
        return "format", errs, _outcome(S.FAILED.value, code=FC.OUTPUT_FORMAT.value, detail=errs[0][0])
    return "answer", structured, _outcome(S.DONE.value)
