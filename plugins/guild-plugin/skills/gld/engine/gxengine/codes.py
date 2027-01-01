"""Every named kind and fixed code the engine branches on — one module (design §4.1).

The engine branches only on the values defined here, never on free-text fields
(`note` and friends are for humans and evolve). Each enum's string values are the
exact strings that appear in procedure.yaml, state.json, log.jsonl, brief.json,
result.json and facts.json; the JSON Schema files in `schemas/` repeat the same
lists, and `tests/test_contracts.py` checks that the two never drift apart.

Frozen in P2-0 (extended by the stage-2, stage-3 and stage-4 V1 contract changes). Changing a value
here is a contract change: see README "Changing a contract". A value added for a later stage
never changes an earlier stage's table: stage-specific tables are picked by a `stage`
function (allowed_answers_table, leader_situations, leader_answer_schemas, result_schemas,
stage_ops).
"""

import enum


class _Str(str, enum.Enum):
    """A str-valued enum whose members compare equal to their JSON string."""

    def __str__(self):
        return self.value

    @classmethod
    def values(cls):
        return [m.value for m in cls]


# --- procedure grammar (§4) -------------------------------------------------------

class StepKind(_Str):
    """§4 step kinds. A step names its kind by carrying exactly one of these keys."""
    ROLE = "role"     # a role session (claude -p)
    RUN = "run"       # a named command from the repository settings, judged by exit code
    CHECK = "check"   # a planned leader judgment (stage 1: plan-gate is the I1 machine rule)
    OP = "op"         # an engine built-in action


class CheckKind(_Str):
    """§4.1 named check kinds. Stage 1 has no done-gate in the template (§9.2); from stage 2 both are
    leader sessions (scope §2.1, §2.2) and a template with create-pr has exactly one done-gate right
    before it (D19)."""
    PLAN_GATE = "plan-gate"
    DONE_GATE = "done-gate"


class OpKind(_Str):
    """§4 engine built-in actions usable as `op:` steps.

    CREATE_CHILDREN / RUN_CHILDREN belong to the epic template (stage 5) and are
    listed so the grammar does not change later; stage 1 rejects them at plan time.
    """
    CREATE_PR = "create-pr"
    CREATE_FOLLOWUPS = "create-followups"   # stage 3 (E20): right after create-pr, at most once
    CREATE_CHILDREN = "create-children"
    RUN_CHILDREN = "run-children"


STAGE1_OPS = frozenset({OpKind.CREATE_PR.value})
STAGE2_OPS = STAGE1_OPS
"""Stage 2 adds no op (epic ops are stage 5); procedure.py should refuse the others in stage 2 too."""
STAGE3_OPS = STAGE2_OPS | {OpKind.CREATE_FOLLOWUPS.value}
"""Stage 3 (E20): create-pr, create-followups. Epic ops stay refused."""


def check_stage(stage):
    """ValueError unless `stage` is an engine stage number (int ≥ 1, not a bool)."""
    if isinstance(stage, bool) or not isinstance(stage, int) or stage < 1:
        raise ValueError(f"bad stage {stage!r}")


def stage_ops(stage):
    """The `op:` values a procedure of this engine stage may use (fail-closed: epic ops never)."""
    check_stage(stage)
    return STAGE1_OPS if stage == 1 else STAGE2_OPS if stage == 2 else STAGE3_OPS


class PluginCommand(_Str):
    """Plugin check scripts that are fixed entries of the named-command list (§7.10)."""
    AC_FORMAT = "ac-format"
    AC_COVERAGE = "ac-coverage"
    VERIFY_GATE = "verify-gate"
    # stage 3 (E6, E9–E11): implemented in runner.py like verify-gate, no script file
    REPRO_RED = "repro-red"
    SAFETY_NET_PROOF = "safety-net-proof"
    VERIFICATION_FROZEN = "verification-frozen"
    NO_PRODUCTION_CHANGE = "no-production-change"


STAGE2_PLUGIN_COMMANDS = (PluginCommand.AC_FORMAT.value, PluginCommand.AC_COVERAGE.value,
                          PluginCommand.VERIFY_GATE.value)
"""The plugin commands of stages 1–2. The others exist from stage 3 only."""

EVIDENCE_COMMANDS = frozenset({PluginCommand.REPRO_RED.value, PluginCommand.SAFETY_NET_PROOF.value})
"""Evidence runs (review-q0 D1): judged on an OVERLAY tree — a fresh worktree of the recorded
base plus the HEAD blobs of the step's own test files — never on the HEAD tree, so a later fix
commit does not change the verdict and §4.4-3 may run them again. facts.run: evidence, head,
head_rerun, base_run, base_rerun (K8-2)."""

GIT_FACT_COMMANDS = frozenset({PluginCommand.VERIFICATION_FROZEN.value, PluginCommand.NO_PRODUCTION_CHANGE.value})
"""Plugin commands judged by git facts alone (no process). facts.run: paths_check; exit_code 0 / 1."""


class InFile(_Str):
    """Engine-made input files placed in the attempt's `in/` folder (§6.2, §7.12 S7).

    A procedure names them in `inputs` as `in:<name>` (e.g. `in:issue.md`).
    """
    ISSUE = "issue.md"
    LEADER_DECISION = "leader-decision.md"
    FAILURE_SUMMARY = "failure-summary.md"
    REVIEW_DIFF = "review.diff"
    LEADER_INPUT = "leader-input.json"   # stage 2 (D25): the engine facts of one leader call
    REPRO_EVIDENCE = "repro-evidence.md"               # stage 3 (E8)
    BLOCKING_DISCOVERIES = "blocking-discoveries.md"   # stage 3 (E18)
    PR_REVIEW = "pr-review.md"                         # stage 3 (E31)
    GIT_HISTORY = "git-history.md"                     # readiness E4: read-only git facts for analyze
    REPO_FACTS = "repo-facts.md"                       # 1.1.10: raw read-only git output for qa / the done gate
    CODE_SEARCH = "code-search.md"                     # 1.1.11: git grep facts for the reading roles
    GITHUB_FACTS = "github-facts.md"                   # 1.1.11: related Issues, open PRs and their files
    OPEN_FINDINGS = "open-findings.md"                 # 1.2.0 L8: the done gate's open review findings O1..On
    NOTES = "notes.md"                                 # 1.2.0 R5: earlier attempts' checked work notes (work-notes)
    METHODS = "methods.md"                             # 1.2.0 R8b: the methods to pick from / the ones picked
    REVIEW_INTERDIFF = "review.interdiff"              # 1.2.0 L9: a delta review — the diff since its last pass
    PREVIOUS_RESULT = "previous-result.json"           # 1.2.0 L9: … that pass's result
    CHANGED_SINCE = "changed-since.md"                 # 1.2.0 L9: … the paths, steps and answers since it
    KNOWLEDGE = "knowledge.md"                         # 1.3.0 K1: knowledge the engine matched (features.knowledge)
    HEALTH = "health.md"                               # 1.4.0 H1: code health of the Issue's paths (health-facts)


IN_PREFIX = "in:"

STAGE3_IN_FILES = frozenset({InFile.REPRO_EVIDENCE.value, InFile.BLOCKING_DISCOVERIES.value, InFile.PR_REVIEW.value,
                             InFile.GIT_HISTORY.value, InFile.REPO_FACTS.value, InFile.CODE_SEARCH.value,
                             InFile.GITHUB_FACTS.value, InFile.OPEN_FINDINGS.value, InFile.NOTES.value,
                             InFile.METHODS.value,
                             InFile.REVIEW_INTERDIFF.value, InFile.PREVIOUS_RESULT.value, InFile.CHANGED_SINCE.value,
                             InFile.KNOWLEDGE.value, InFile.HEALTH.value})
"""`in:` names a procedure may use from stage 3 only (procedure.py refuses them before)."""


class AttemptKind(_Str):
    """`kind` of brief.json / facts.json: a step kind, or a stage-2 needs_leader call (D13).

    A plan-gate / done-gate leader session is an attempt of its `check` step (kind
    `check`, runs/<step>/<attempt>/). A needs_leader call is not a step: kind `leader`,
    folder `<records>/leader/<k>/`, `step` = the step the situation is attached to,
    `attempt` = k (1-based, per Issue).
    """
    ROLE = "role"
    RUN = "run"
    CHECK = "check"
    OP = "op"
    LEADER = "leader"


# --- step state (§5) --------------------------------------------------------------

class StepStatus(_Str):
    """§5 — the eight step states. Failure causes live in records, not here."""
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"          # reason required
    NEEDS_LEADER = "needs_leader"  # stage 2: the leader is called (never produced in stage 1 — §9.2)
    NEEDS_HUMAN = "needs_human"


class FailureCode(_Str):
    """§5.1 failure codes (recorded with every `failed`)."""
    OUTPUT_FORMAT = "output-format"
    SESSION_LIMIT = "session-limit"
    INFRA = "infra"
    CHECK_FAILED = "check-failed"   # the only code on_fail counters count
    ENGINE_ERROR = "engine-error"


COUNTED_BY_ON_FAIL = frozenset({FailureCode.CHECK_FAILED.value})


class CheckFailedReason(_Str):
    """Detail of a `check-failed` (§5.1 table, §6.2 engine table, I5)."""
    RUN_NONZERO = "run-nonzero"
    RUN_TIMEOUT = "run-timeout"
    VERDICT_BLOCK = "verdict-block"
    REQUIRED_CHECK_FAIL = "required-check-fail"   # I5-2
    FOREIGN_OUTPUT = "foreign-output"
    DIRTY_TREE = "dirty-tree"
    RUN_DIRTY_TREE = "run-dirty-tree"
    # stage 3 plugin runs (§2.2, §2.3 of the scope; trees and scopes as decided by review-q0 D1 / D10)
    REPRO_NOT_RED = "repro-not-red"          # the overlay tree was not red twice
    REPRO_NOT_GREEN = "repro-not-green"      # 1.0.4 (B4): the `test` step ran the repro-red files alone after the
                                             # fix and they were not green (run.repro_check)
    EVIDENCE_NOT_COLLECTED = "evidence-not-collected"   # 1.2.0 DC6 (jli #230): the repository `test` command did not
                                             # collect the evidence files (its runner's exclude setting, or a file
                                             # of another runner) — a targeted run of zero tests, or a runner that
                                             # runs none of them. No verdict on the bug / the net
    EVIDENCE_ENV_FAILED = "evidence-env-failed"   # 1.3.0 E1 (F11, jli #230 rc.2): a targeted evidence run whose
                                             # environment did not start (a server that could not bind its port, a
                                             # browser or a device that is not there — runner.ENV_FAILED_LINES). No
                                             # verdict; never red (it passed a reproduction red twice before)
    REPRO_SCOPE = "repro-scope"              # the reproduce step's own changes leave {path:test-code}
    NET_SCOPE = "net-scope"                  # … leave {path:safety-net}, or a net file existed on base
    NET_RED_ON_BASE = "net-red-on-base"      # the overlay tree (base + net files) is not green
    VERIFICATION_CHANGED = "verification-changed"
    PRODUCTION_CHANGED = "production-changed"
    UNDECLARED_EXCEPTION = "undeclared-exception"   # 1.2.0 A2 (R): a done work step whose branch carries an undeclared
                                                    # item of a switched kind — back to itself once
                                                    # (statemachine.return_undeclared; never on_fail)
    LOCAL_PATH = "local-path"                # 1.5.2 A (jli #327): a role attempt that passed but ADDED a line
                                             # carrying the running user's home path (outbound.home_hits) — the
                                             # on_fail path, the errors name file:line and say "write `~`"


class OutputFormatReason(_Str):
    """Detail of an `output-format` failure (§6.2 engine table, §7.2-4, I5)."""
    NO_STRUCTURED_OUTPUT = "no-structured-output"
    RESULT_SCHEMA = "result-schema"
    MISSING_OUTPUT = "missing-output"
    OUTPUT_SCHEMA = "output-schema"
    NON_REGULAR_OUTPUT = "non-regular-output"     # symlink etc. (§7.6) — see interfaces.md
    PASS_WITH_BLOCKER = "pass-with-blocker"
    MISSING_CHECK = "missing-check"
    EMPTY_REVIEWED = "empty-reviewed"
    REVIEWED_NOT_COVERING = "reviewed-not-covering"  # I5-1
    REQUIRED_CHECK_NA = "required-check-na"          # I5-2
    UNKNOWN_REQUEST_STEP = "unknown-request-step"    # §4 "command strings in requests"
    MISSING_GOLDEN_REASON = "missing-golden-reason"  # stage 3 (E33)
    # A lone surrogate in a result (review-q0 D9) is RESULT_SCHEMA (schema.surrogate_errors).


class InfraReason(_Str):
    """Detail of an `infra` failure (§5.1, §6.2 session limits, §9.3)."""
    QUOTA = "quota"                 # 429 / resetsAt
    API = "api"
    AUTH = "auth"
    OP_FAILED = "op-failed"
    FACT_COLLECTION = "fact-collection"   # a judgment fact could not be collected
    WALL_CLOCK = "wall-clock"
    NO_OUTPUT = "no-output"


class StopReason(_Str):
    """Why an issue stopped at needs_leader / needs_human (§5.1, §6, §7.4, §7.6, §7.12).

    LEADER_SITUATIONS are the §6.3 situations: needs_leader from stage 2, needs_human
    in stage 1 (§9.2). Everything else is a mechanical stop that always goes to a human.
    """
    # §6.3 leader situations
    PLAN_GATE = "plan-gate"                 # stage 1: the I1 rule tripped
    BLOCKED = "blocked"                     # role result status: blocked
    OUTPUT_FORMAT_TWICE = "output-format-twice"
    SESSION_LIMIT = "session-limit"
    ON_FAIL_EXCEEDED = "on-fail-exceeded"   # also: a failed step without on_fail
    SOFT_BUDGET = "soft-budget"
    NEW_COMMENT = "new-collaborator-comment"
    DONE_GATE = "done-gate"
    RULE_UNFILLABLE = "rule-unfillable"     # §7 a mandatory step cannot be supplied
    BASE_RED = "base-red"                   # I8: the recorded base is red too
    # stage 3 leader situations (STAGE3_LEADER_SITUATIONS; never produced before stage 3)
    STEP_ADD_LIMIT = "step-add-limit"               # E15
    STEP_REMOVAL_REQUEST = "step-removal-request"   # E13
    PR_REVIEW = "pr-review"                         # E31
    LIMIT_REACHED = "limit-reached"                 # 1.2.0 L2: features.leader-limits — a count cap's last judgment
    # mechanical stops (always needs_human)
    CONTROL_FILE = "control-file"
    JUDGE_WROTE_OUTSIDE = "judge-wrote-outside-outputs"
    # (INIT_MISMATCH "init-mismatch" — removed by FC decision D, 2026-11-28: no system/init comparison)
    CANARY_FAILED = "canary-failed"
    SELF_CHECK_FAILED = "self-check-failed"   # srt empty command failed (§7.6, F4)
    UNSAFE_PATH = "unsafe-path"               # fsafe met a link / non-regular file (S6)
    SECRET_DETECTED = "secret-detected"
    CLOSE_KEYWORD = "close-keyword"           # S10
    REMOTE_DIVERGED = "remote-diverged"       # non-fast-forward push
    ABSOLUTE_LIMIT = "absolute-limit"         # absolute budget / total attempts / leader calls
    INFRA_STOP = "infra-stop"                 # infra that is not a short quota wait
    ENGINE_ERROR = "engine-error"
    FORMAT_MISMATCH = "format-mismatch"       # unconvertible file `format`
    STABLE_LABEL = "stable-label"             # not made any more (single name, 11-28): kept for old records
    IRREVERSIBLE_CHANGE = "irreversible-change"   # stage 3 (E23): human only, the leader is never called
    NOT_REPRODUCED = "not-reproduced"             # readiness E4: repro-red not red after its retries — a human's
    ISSUE_CLOSED = "issue-closed"                 # 1.0.4 (D4): the Issue was closed on GitHub while the engine ran
    BASE_PR_CLOSED = "base-pr-closed"             # 1.5.11 S: the pull request a person's `dev --base` stacked the Issue
                                                  # on was closed without a merge (or merged into another branch)
    HUMAN_EVIDENCE = "human-evidence"             # 1.3.0 E2: a person runs the evidence helper outside the sandbox
    PREREQUISITE_WAIT = "prerequisite-wait"       # 1.5.7 P5 (features.prerequisite-wait): the plan gate waits for an open
                                                  # prerequisite to be merged — nobody is asked (WAITING_STOPS)
    # readiness T1 (first promotion guards; start refusals of stage >= 4 — never a state.stop, so no answer)
    UNSUPPORTED_EPIC = "unsupported-epic"     # P3: the Issue is an epic (<prefix>children) — develop its children
    OPEN_CLOSING_PR = "open-closing-pr"       # P2: an open pull request (any branch) already closes the new Issue
    DONE_UNCONFIRMED = "done-unconfirmed"     # R4-12: <prefix>done on an open Issue, no engine record, no open PR
    # 1.1.0 E4 (readiness/v110/epic.md §4.9): the epic supervisor's stops — epic.json's `stop`, never a state.stop;
    # answered with EPIC_ALLOWED_ANSWERS (no leader seat)
    EPIC_WAITING = "epic-waiting"             # children wait for a merge, an answer, an outside Issue, quota, the window
                                              # — nobody is asked (WAITING_STOPS, 1.5.13 D)
    EPIC_NO_CHILDREN = "epic-no-children"     # the parent has no child (guild:child + Parent Issue: #P)
    EPIC_UNREADABLE = "epic-unreadable"       # the children's dependencies have a cycle, or the list was not read
    INTEGRATION_GAP = "integration-gap"       # the integration check found gaps (after the supplement children, Q2)


LEADER_SITUATIONS = frozenset(r.value for r in (
    StopReason.PLAN_GATE, StopReason.BLOCKED, StopReason.OUTPUT_FORMAT_TWICE,
    StopReason.SESSION_LIMIT, StopReason.ON_FAIL_EXCEEDED, StopReason.SOFT_BUDGET,
    StopReason.NEW_COMMENT, StopReason.DONE_GATE, StopReason.RULE_UNFILLABLE,
    StopReason.BASE_RED,
))
"""The stage-2 set (unchanged by stage 3 — use leader_situations(stage))."""

STAGE3_LEADER_SITUATIONS = LEADER_SITUATIONS | {
    StopReason.STEP_ADD_LIMIT.value, StopReason.STEP_REMOVAL_REQUEST.value, StopReason.PR_REVIEW.value,
    StopReason.LIMIT_REACHED.value}                 # 1.2.0 L2: made only with features.leader-limits on

LIMIT_REACHED_FROM = {
    StopReason.ON_FAIL_EXCEEDED.value: "on-fail-rerun",
    StopReason.STEP_ADD_LIMIT.value: "catalog-adds",
}
"""1.2.0 L2 (plan-4-5 §3.2): the stops a limit-reached call takes the place of, once per cap and round, with the cap
(data/policy/limits.json) whose use made them — on-fail-exceeded after the leader's rerun of the step was used in the
counter round, step-add-limit (the catalog adds). A human never answers limit-reached: escalate (or no leader call)
hands the stop back as the situation it came from (statemachine.to_human)."""


def leader_situations(stage):
    """§6.3 leader situations of an engine stage (stage 1: the same set, always needs_human)."""
    check_stage(stage)
    return LEADER_SITUATIONS if stage < 3 else STAGE3_LEADER_SITUATIONS


# --- leader answers (§6.3) — the stage-2 leader seat and the human in its place -------

class LeaderAnswer(_Str):
    PLAN = "plan"
    CLOSE_AS_DECIDED = "close-as-decided"
    ESCALATE = "escalate"
    RERUN = "rerun"
    REPLAN = "replan"
    CONTINUE = "continue"
    APPROVE = "approve"
    SKIP = "skip"        # stage 3 (E13): step-removal-request only, with skip_step (review-q0 D7)
    ONCE_MORE = "once-more"   # 1.2.0 L2: limit-reached — one more use past the cap, the reason in `note`
    SPLIT = "split"           # 1.2.0 L2: limit-reached — what the cap holds back becomes a follow-up Issue


ALLOWED_ANSWERS = {
    StopReason.PLAN_GATE.value: ("plan", "close-as-decided", "escalate"),
    StopReason.BLOCKED.value: ("rerun", "replan", "escalate"),
    StopReason.OUTPUT_FORMAT_TWICE.value: ("rerun", "replan", "escalate"),
    StopReason.SESSION_LIMIT.value: ("rerun", "replan", "escalate"),
    StopReason.ON_FAIL_EXCEEDED.value: ("rerun", "replan", "escalate"),
    StopReason.SOFT_BUDGET.value: ("rerun", "replan", "escalate"),
    StopReason.NEW_COMMENT.value: ("continue", "rerun", "replan", "escalate"),
    StopReason.DONE_GATE.value: ("approve", "rerun", "escalate"),
}
"""§6.3 table as used in stage 1 (I10): the human answers in the leader's seat with it
(lifecycle.allowed_answers drops STAGE2 answers in stage 1). Unchanged by the stage-2
contract so the stage-1 path stays identical; stage 2 uses STAGE2_ALLOWED_ANSWERS."""

STAGE2_ALLOWED_ANSWERS = {
    StopReason.PLAN_GATE.value: ("plan", "rerun", "close-as-decided", "escalate"),   # D3: rerun analyze only
    StopReason.BLOCKED.value: ("rerun", "replan", "escalate"),
    StopReason.OUTPUT_FORMAT_TWICE.value: ("rerun", "replan", "escalate"),
    StopReason.SESSION_LIMIT.value: ("rerun", "replan", "escalate"),
    StopReason.ON_FAIL_EXCEEDED.value: ("rerun", "replan", "escalate"),
    StopReason.SOFT_BUDGET.value: ("rerun", "replan", "escalate"),
    StopReason.NEW_COMMENT.value: ("continue", "rerun", "replan", "escalate"),
    StopReason.DONE_GATE.value: ("approve", "rerun", "escalate"),
    StopReason.RULE_UNFILLABLE.value: ("escalate",),           # D9 — §7: nobody lifts a rule
    StopReason.BASE_RED.value: ("rerun", "escalate"),          # rerun = a human fixed the base / quarantine
}
"""Stage-2 §6.3 table, BOTH seats before narrowing (scope D3, D9, D17). The human (resume)
gets exactly this row (D17: no D4 narrowing). The leader gets this row minus
LEADER_REMOVED_ANSWERS minus the dynamic NARROWING rules; when only `escalate` is left the
leader is not called (D9) and the stop goes to needs_human without a recommendation."""

STAGE3_ALLOWED_ANSWERS = dict(STAGE2_ALLOWED_ANSWERS, **{
    # K8-3: an analysis that finds the Issue already settled; gone once a developer step has run (both seats)
    StopReason.BLOCKED.value: ("rerun", "replan", "close-as-decided", "escalate"),
    StopReason.STEP_ADD_LIMIT.value: ("continue", "escalate"),
    StopReason.STEP_REMOVAL_REQUEST.value: ("skip", "continue", "escalate"),
    StopReason.PR_REVIEW.value: ("continue", "rerun", "escalate"),
    StopReason.IRREVERSIBLE_CHANGE.value: ("continue", "rerun"),   # E23: a human's row — no leader seat
    # readiness E4: a human's row — the engine never concludes "already fixed"; no `continue` (no fix without
    # the red reproduction), no `replan` (the bug template stays, L22)
    StopReason.NOT_REPRODUCED.value: ("rerun", "close-as-decided", "escalate"),
    # 1.0.4 (D4): a human's row — rerun once the Issue is open again (the check runs again at the step), or escalate
    StopReason.ISSUE_CLOSED.value: ("rerun", "escalate"),
    # 1.5.11 S: a human's row — rerun once the base pull request is open again (the check runs again at the step), or
    # escalate (the person takes over: /gld rollback, then a start on another base)
    StopReason.BASE_PR_CLOSED.value: ("rerun", "escalate"),
    # 1.2.0 L2: the leader's last judgment at a cap (features.leader-limits); a human gets the stop it came from
    StopReason.LIMIT_REACHED.value: ("once-more", "split", "escalate"),
    # 1.3.0 E2 (features.human-evidence): a person's run request, no leader seat — the run itself is attached with
    # `resume --evidence` (no answer); rerun the author step with a note (another runner), or replan
    StopReason.HUMAN_EVIDENCE.value: ("rerun", "replan"),
    # 1.5.7 P5 (features.prerequisite-wait): the plan gate's own human row — a person who does not want to wait answers
    # the plan gate (plan / rerun analyze / close-as-decided / escalate); nobody has to (WAITING_STOPS)
    StopReason.PREREQUISITE_WAIT.value: ("plan", "rerun", "close-as-decided", "escalate"),
})
"""Stage-3 §6.3 table (E35), BOTH seats before narrowing. The stage-2 rows are unchanged but blocked
(K8-3 close-as-decided; done-gate has no replan — E34). irreversible-change is a mechanical stop: the row is the human's only
(it is not in STAGE3_LEADER_SITUATIONS and has no answer schema)."""

LEADER_REMOVED_ANSWERS = {
    StopReason.BASE_RED.value: ("rerun",),   # D9: red cannot be turned into a pass; quarantine is human-only (§7.10)
}
"""Answers the leader seat never has, whatever the state (static part of D9)."""

RECOMMENDATION_REMOVED_ANSWERS = {
    StopReason.STEP_REMOVAL_REQUEST.value: ("skip",),
}
"""Answers `recommendation.answer` never offers: `skip` needs a step of its own (skip_step) and the
recommendation has only the rerun step; a leader that wants skip answers it directly."""


def allowed_answers_table(stage):
    """The §6.3 table of an engine stage: ALLOWED_ANSWERS (1), STAGE2_ALLOWED_ANSWERS (2) or
    STAGE3_ALLOWED_ANSWERS (≥ 3)."""
    check_stage(stage)
    return ALLOWED_ANSWERS if stage < 2 else STAGE2_ALLOWED_ANSWERS if stage < 3 else STAGE3_ALLOWED_ANSWERS


LEADER_CALL_COUNTED = frozenset(r.value for r in (
    StopReason.BLOCKED, StopReason.OUTPUT_FORMAT_TWICE, StopReason.SESSION_LIMIT,
    StopReason.ON_FAIL_EXCEEDED, StopReason.SOFT_BUDGET,
    StopReason.STEP_ADD_LIMIT, StopReason.STEP_REMOVAL_REQUEST,      # stage 3 (E35)
    StopReason.LIMIT_REACHED,                                         # 1.2.0 L2
))
"""D14: the situations counted against the `leader-calls` cap (data/policy/limits.json). plan-gate, done-gate,
new-collaborator-comment and pr-review (stage 3) are not counted (§5.1 — planned, or called by a
human's input); format retries are the same call."""

LEADER_FAILED_CODES = frozenset({"output-format", "session-limit"})
"""D12: `state.stop.leader_failed.code` values (FailureCode values). A leader boundary
failure is a mechanical stop instead; infra is a wait or `infra-stop`."""


class NarrowReason(_Str):
    """Why the engine took an answer out of the leader's enum (D4, D7, D8, D14 — scope §2).

    Each value removes the answers listed in NARROWING; `leader-input.json`
    `allowed.narrowed[]` names the ones that applied. Never applied to the human (D17).
    """
    # plan-gate — analysis.md structure fields (acparse.parse_analysis), D4
    TYPE_NOT_FEATURE = "type-not-feature"
    SPLIT_PROPOSED = "split-proposed"
    PREREQUISITE_OPEN = "prerequisite-open"
    RISK_HIGH = "risk-high"                     # D4 conservative (coordinator memo, pending A2)
    UNATTENDED_NO_DECISION = "unattended-no-decision-marker"   # D18
    PLAN_RERUN_USED = "plan-rerun-used"         # D3: the `plan-gate-rerun` cap
    # done-gate
    DONE_RERUN_USED = "done-rerun-used"         # D7: the `done-gate-rerun` cap
    # needs_leader
    ON_FAIL_RERUN_USED = "on-fail-rerun-used"   # §6.3: one on-fail-exceeded rerun per Issue
    SOFT_BUDGET_RERUN_USED = "soft-budget-rerun-used"
    PLAN_NOT_DONE = "plan-not-done"             # D8: replan = back_to plan, only when plan is done
    NO_RERUN_TARGET = "no-rerun-target"         # the rerun target list came out empty
    # stage 3
    NO_TEMPLATE_FOR_TYPE = "no-template-for-type"   # E2: TYPE_TEMPLATES has no row (replaces type-not-feature)
    TEMPLATE_UNUSABLE = "template-unusable"         # E2: every template of the row fails procedure.check
    DEFER_USED = "defer-used"                       # E30: the `defer` cap — the `defer` field is not rendered
    NO_SKIPPABLE_STEP = "no-skippable-step"         # E13: {skippable_steps} came out empty
    FOLLOWUP_CAP = "followup-cap"                   # E19: state.followups is at the `followups` cap already
    DEVELOPER_STARTED = "developer-started"         # K8-3: a developer step has run (or it is not known)
    CLOSE_RISK = "close-risk"                       # K8-3: blocked — the committed analysis says risk high (or no risk)
    # readiness E4 (#1910): a bug Issue (label / analysis record) may not be planned on a template without repro-red
    BUG_WITHOUT_REPRO = "bug-without-repro-red"
    # 1.2.0 C1 (#2018, B2-O1): `changes: tests-only` and every template of the row freezes the base tests — stage 3
    # only; from stage 4 (1.1.5, jli #283) the leader plans such a template with allow_test_changes
    TESTS_ONLY_FROZEN = "tests-only-frozen"
    # 1.2.0 L2: limit-reached — only the catalog-adds cap holds back work a follow-up Issue can carry (a failing check
    # is not split off), and only while the follow-ups cap of the round is not reached
    NO_SPLIT = "no-split"


NARROWING = {
    NarrowReason.TYPE_NOT_FEATURE.value: ("plan",),
    NarrowReason.SPLIT_PROPOSED.value: ("plan",),
    NarrowReason.PREREQUISITE_OPEN.value: ("plan",),
    # D4 conservative: risk=high is a human decision. Removing rerun / close too leaves only
    # escalate, so D9 applies (no leader call, straight needs_human) — and the leader cannot
    # get round it by sending analyze back until the risk field reads low.
    NarrowReason.RISK_HIGH.value: ("plan", "rerun", "close-as-decided"),
    NarrowReason.UNATTENDED_NO_DECISION.value: ("close-as-decided",),
    NarrowReason.PLAN_RERUN_USED.value: ("rerun",),
    NarrowReason.DONE_RERUN_USED.value: ("rerun",),
    NarrowReason.ON_FAIL_RERUN_USED.value: ("rerun",),
    NarrowReason.SOFT_BUDGET_RERUN_USED.value: ("rerun",),
    NarrowReason.PLAN_NOT_DONE.value: ("replan",),
    NarrowReason.NO_RERUN_TARGET.value: ("rerun",),
    NarrowReason.NO_TEMPLATE_FOR_TYPE.value: ("plan",),
    NarrowReason.TEMPLATE_UNUSABLE.value: ("plan",),
    NarrowReason.DEFER_USED.value: (),              # narrows a field, not an answer (NARROWING_FIELDS)
    NarrowReason.NO_SKIPPABLE_STEP.value: ("skip",),
    NarrowReason.FOLLOWUP_CAP.value: (),            # narrows a field
    NarrowReason.DEVELOPER_STARTED.value: ("close-as-decided",),
    NarrowReason.CLOSE_RISK.value: ("close-as-decided",),    # A2 / RISK_HIGH for blocked: closing it is a human's
    NarrowReason.BUG_WITHOUT_REPRO.value: ("plan",),
    NarrowReason.TESTS_ONLY_FROZEN.value: ("plan",),
    NarrowReason.NO_SPLIT.value: ("split",),
}
"""NarrowReason → answers it removes from the leader's enum (the order of the table row is kept)."""

NARROWING_FIELDS = {
    NarrowReason.DEFER_USED.value: "defer",         # {requirement_rows} of `defer` = [] → the field is dropped
    NarrowReason.FOLLOWUP_CAP.value: "followup",    # `followup` leaves {dispositions}
}
"""Stage 3: NarrowReason → what it removes when it removes no answer (leader-input `narrowed[].field`)."""

NARROWING_SITUATIONS = {
    NarrowReason.TYPE_NOT_FEATURE.value: (StopReason.PLAN_GATE.value,),
    NarrowReason.SPLIT_PROPOSED.value: (StopReason.PLAN_GATE.value,),
    NarrowReason.PREREQUISITE_OPEN.value: (StopReason.PLAN_GATE.value,),
    NarrowReason.RISK_HIGH.value: (StopReason.PLAN_GATE.value,),
    NarrowReason.UNATTENDED_NO_DECISION.value: (StopReason.PLAN_GATE.value, StopReason.BLOCKED.value),   # blocked: K8-3
    NarrowReason.PLAN_RERUN_USED.value: (StopReason.PLAN_GATE.value,),
    NarrowReason.DONE_RERUN_USED.value: (StopReason.DONE_GATE.value,),
    NarrowReason.ON_FAIL_RERUN_USED.value: (StopReason.ON_FAIL_EXCEEDED.value,),
    NarrowReason.SOFT_BUDGET_RERUN_USED.value: (StopReason.SOFT_BUDGET.value,),
    # computed from the stage-3 table (its stage-2 rows are the stage-2 table's); irreversible-change
    # has no leader seat, so nothing narrows there
    NarrowReason.PLAN_NOT_DONE.value: tuple(sorted(
        s for s, a in STAGE3_ALLOWED_ANSWERS.items() if "replan" in a and s in STAGE3_LEADER_SITUATIONS)),
    NarrowReason.NO_RERUN_TARGET.value: tuple(sorted(
        s for s, a in STAGE3_ALLOWED_ANSWERS.items() if "rerun" in a and s in STAGE3_LEADER_SITUATIONS)),
    NarrowReason.NO_TEMPLATE_FOR_TYPE.value: (StopReason.PLAN_GATE.value,),
    NarrowReason.TEMPLATE_UNUSABLE.value: (StopReason.PLAN_GATE.value,),
    NarrowReason.DEFER_USED.value: tuple(sorted(r.value for r in (
        StopReason.BLOCKED, StopReason.OUTPUT_FORMAT_TWICE, StopReason.SESSION_LIMIT,
        StopReason.ON_FAIL_EXCEEDED, StopReason.SOFT_BUDGET))),
    NarrowReason.NO_SKIPPABLE_STEP.value: (StopReason.STEP_REMOVAL_REQUEST.value,),
    NarrowReason.FOLLOWUP_CAP.value: (StopReason.DONE_GATE.value,),
    NarrowReason.DEVELOPER_STARTED.value: (StopReason.BLOCKED.value,),
    NarrowReason.CLOSE_RISK.value: (StopReason.BLOCKED.value,),
    NarrowReason.BUG_WITHOUT_REPRO.value: (StopReason.PLAN_GATE.value,),
    NarrowReason.TESTS_ONLY_FROZEN.value: (StopReason.PLAN_GATE.value,),
    NarrowReason.NO_SPLIT.value: (StopReason.LIMIT_REACHED.value,),
}
"""Where each NarrowReason may apply (leader.allowed_answers refuses any other use)."""


LEADER_ANSWER_SCHEMAS = {
    StopReason.PLAN_GATE.value: "leader-answer-plan-gate",
    StopReason.DONE_GATE.value: "leader-answer-done-gate",
    StopReason.NEW_COMMENT.value: "leader-answer-new-comment",
    StopReason.BLOCKED.value: "leader-answer",
    StopReason.OUTPUT_FORMAT_TWICE.value: "leader-answer",
    StopReason.SESSION_LIMIT.value: "leader-answer",
    StopReason.ON_FAIL_EXCEEDED.value: "leader-answer",
    StopReason.SOFT_BUDGET.value: "leader-answer",
}
"""Situation → the answer-schema TEMPLATE in schemas/ (scope §2.0: common envelope, plus the
situation fields for three situations). rule-unfillable / base-red have none: the leader is
never called there (D9). The templates carry enum tokens (LEADER_SCHEMA_TOKENS) that
schema.fill_enums replaces per call. Stage 2 — unchanged by stage 3: use leader_answer_schemas(stage)."""

STAGE3_LEADER_ANSWER_SCHEMAS = {
    StopReason.PLAN_GATE.value: "leader-answer-plan-gate-s3",
    StopReason.DONE_GATE.value: "leader-answer-done-gate-s3",
    StopReason.NEW_COMMENT.value: "leader-answer-new-comment",        # unchanged
    StopReason.BLOCKED.value: "leader-answer-s3",
    StopReason.OUTPUT_FORMAT_TWICE.value: "leader-answer-s3",
    StopReason.SESSION_LIMIT.value: "leader-answer-s3",
    StopReason.ON_FAIL_EXCEEDED.value: "leader-answer-s3",
    StopReason.SOFT_BUDGET.value: "leader-answer-s3",
    StopReason.STEP_ADD_LIMIT.value: "leader-answer-s3",
    StopReason.STEP_REMOVAL_REQUEST.value: "leader-answer-step-removal",
    StopReason.PR_REVIEW.value: "leader-answer-pr-review",
    StopReason.LIMIT_REACHED.value: "leader-answer-s3",                 # 1.2.0 L2
}
"""Stage-3 situation → answer-schema template. The stage-2 files stay as they are (stage 2 renders
them with the stage-2 tokens); the `-s3` files are the same envelope + the stage-3 fields."""


def leader_answer_schemas(stage):
    """Situation → answer-schema template name for an engine stage ≥ 2."""
    check_stage(stage)
    if stage < 2:
        raise ValueError("no leader before stage 2")
    return LEADER_ANSWER_SCHEMAS if stage < 3 else STAGE3_LEADER_ANSWER_SCHEMAS


LEADER_SCHEMA_TOKENS = (
    "{answers}",              # the narrowed allowed answers
    "{rerun_steps}",          # rerun targets of this call (may be empty → step only null)
    "{human_answers}",        # recommendation.answer: the human's answers (STAGE2 row)
    "{human_rerun_steps}",    # recommendation.step
    "{requirement_rows}",     # plan-gate: R1..Rn
    "{templates}",            # plan-gate: usable templates
    "{ac_ids}",               # done-gate: AC ids
    "{discovery_ids}",        # done-gate: D1..Dn (may be empty → property dropped)
    "{comment_ids}",          # new comment: GitHub comment ids (integers)
    # stage 3 ("{requirement_rows}" also fills `defer` of leader-answer-s3: [] = not offered)
    "{catalog_steps}",        # plan-gate adjust: catalog ids this repository can run (may be empty → adjust dropped)
    "{plan_role_steps}",      # plan-gate models: role steps of the usable templates (union)
    "{models}",               # plan-gate models / rerun session: the repository's model allow-list ([] = not offered)
    "{efforts}",              # … the effort allow-list
    "{fix_ids}",              # done-gate: F1..Fn (may be empty → property dropped)
    "{dispositions}",         # done-gate: the DiscoveryDisposition values offered
    "{candidate_issues}",     # done-gate duplicate_of: issue numbers (integers; may be empty → only null)
    "{skippable_steps}",      # step-removal-request (may be empty → only null)
    "{review_ids}",           # pr-review: "<PrReviewKind>:<GitHub id>"
    "{close_reasons}",        # leader-answer-s3 close.reason: CloseReason where close-as-decided is offered (blocked, K8-3), else []
    "{test_change_bases}",    # 1.1.3 allow_test_changes[].basis: TestChangeBasis in TEST_CHANGE_SITUATIONS from stage 4, else [] (dropped)
    "{finding_ids}",          # 1.2.0 L8 done-gate: the open review findings O1..On (may be empty → `findings` dropped)
    "{droppable_steps}",      # 1.2.0 L6 plan-gate plan.drop: leader-droppable steps (stage-select; else [] → dropped)
)

RESULT_SCHEMA_TOKENS = ("{catalog_steps}", "{outside_checks}")
"""Tokens of the stage-3 result templates result-work-s3 / result-review-s3 (E16): every catalog id
except the fix class (fix-discovery); 1.0.4 (D1): the names of the repository's registered outside_checks
(none → the `outside_checks` property is dropped)."""

RESULT_SCHEMAS = {"work": "result-work", "review": "result-review"}
STAGE3_RESULT_SCHEMAS = {"work": "result-work-s3", "review": "result-review-s3"}


def result_schemas(stage):
    """ResultKind value → result-schema name (stage ≥ 3: an enum TEMPLATE — RESULT_SCHEMA_TOKENS)."""
    check_stage(stage)
    return RESULT_SCHEMAS if stage < 3 else STAGE3_RESULT_SCHEMAS


class LeaderFormatReason(_Str):
    """Named detail of a rejected leader answer (D12 → `leader_failed.detail`, retry errors).

    Order of checks (scope §2.0): schema → combination rules → situation rules.
    """
    NO_STRUCTURED_OUTPUT = "no-structured-output"
    ANSWER_SCHEMA = "answer-schema"                       # the rendered schema refused it
    # combination rules (§2.0)
    RERUN_STEP_MISMATCH = "rerun-step-mismatch"           # answer=rerun ⇔ step ≠ null
    ESCALATE_RECOMMENDATION_MISMATCH = "escalate-recommendation-mismatch"   # escalate ⇔ recommendation
    # plan-gate (D5, D18, D1)
    REQUIREMENTS_NOT_COVERING = "requirements-not-covering"   # every R row exactly once
    PLAN_WITH_GAP = "plan-with-gap"                       # plan with covered=false / missing requirements
    PLAN_MISMATCH = "plan-mismatch"                       # answer=plan ⇔ plan ≠ null
    CLOSE_MISMATCH = "close-mismatch"                     # answer=close-as-decided ⇔ close ≠ null (plan-gate; blocked K8-3)
    TEMPLATE_MISMATCH = "template-mismatch"               # L22: a stage-1 state's plan must name origin.template
    # done-gate (D6)
    AC_NOT_COVERING = "ac-not-covering"
    DISCOVERIES_NOT_COVERING = "discoveries-not-covering"
    APPROVE_WITH_UNMET = "approve-with-unmet"
    APPROVE_WITH_INCLUDE = "approve-with-include"
    MANUAL_NOT_IN_CHECKLIST = "manual-not-in-checklist"
    # new collaborator comment (D16)
    COMMENTS_NOT_COVERING = "comments-not-covering"
    CONTINUE_WITH_EFFECT = "continue-with-effect"
    ADDS_REQUIREMENT_NOT_ANALYZE = "adds-requirement-not-analyze"
    # stage 3
    ADJUST_INVALID = "adjust-invalid"                     # plan-gate (E12): a step twice / over the `catalog-adds` cap
    MODELS_INVALID = "models-invalid"                     # plan-gate models (E12), rerun session (E28)
    FIXES_NOT_COVERING = "fixes-not-covering"             # done-gate (E18): every F id exactly once
    APPROVE_WITH_OUT_OF_SCOPE = "approve-with-out-of-scope"
    FOLLOWUP_TITLE_MISMATCH = "followup-title-mismatch"   # done-gate (E19): followup ⇔ title ≠ null
    DUPLICATE_MISMATCH = "duplicate-mismatch"             # duplicate ⇔ duplicate_of ≠ null
    FOLLOWUP_OVER_CAP = "followup-over-cap"
    DEFER_INVALID = "defer-invalid"                       # E30
    SAME_AS_INVALID = "same-as-invalid"                   # C4: same_as names another non-ignore D of this answer
    REVIEWS_NOT_COVERING = "reviews-not-covering"         # pr-review (E31)
    CONTINUE_WITH_CHANGE_REQUEST = "continue-with-change-request"
    SKIP_STEP_MISMATCH = "skip-step-mismatch"             # step-removal (review-q0 D7): skip ⇔ skip_step ≠ null
    MANUAL_REASON_MISMATCH = "manual-reason-mismatch"     # done-gate (E5): manual ⇔ why_not_automated non-blank
    SUMMARY_INVALID = "summary-invalid"                   # done-gate: ≤ SUMMARY_LINES_MAX non-blank lines, approve ≥ 1
    TEST_CHANGES_INVALID = "test-changes-invalid"         # 1.1.3: allow_test_changes (answer, path once, ac ⇔ issue-requires, reason)
    FINDINGS_NOT_COVERING = "findings-not-covering"       # 1.2.0 L8 done-gate: every open finding O id exactly once
    FINDING_DISPOSITION_MISMATCH = "finding-disposition-mismatch"   # fixed ⇔ fixed_at (a changed path), accept ⇔ reason, followup ⇔ title
    APPROVE_WITH_OPEN_FINDING = "approve-with-open-finding"         # approve with an open finding to include
    # A lone surrogate in an answer (review-q0 D9) is ANSWER_SCHEMA (schema.surrogate_errors).


STAGE3_LEADER_FORMAT_REASONS = frozenset(r.value for r in (
    LeaderFormatReason.ADJUST_INVALID, LeaderFormatReason.MODELS_INVALID, LeaderFormatReason.FIXES_NOT_COVERING,
    LeaderFormatReason.APPROVE_WITH_OUT_OF_SCOPE, LeaderFormatReason.FOLLOWUP_TITLE_MISMATCH,
    LeaderFormatReason.DUPLICATE_MISMATCH, LeaderFormatReason.FOLLOWUP_OVER_CAP, LeaderFormatReason.DEFER_INVALID,
    LeaderFormatReason.REVIEWS_NOT_COVERING, LeaderFormatReason.CONTINUE_WITH_CHANGE_REQUEST,
    LeaderFormatReason.SKIP_STEP_MISMATCH, LeaderFormatReason.MANUAL_REASON_MISMATCH,
    LeaderFormatReason.SUMMARY_INVALID, LeaderFormatReason.SAME_AS_INVALID, LeaderFormatReason.TEST_CHANGES_INVALID,
    LeaderFormatReason.FINDINGS_NOT_COVERING, LeaderFormatReason.FINDING_DISPOSITION_MISMATCH,
    LeaderFormatReason.APPROVE_WITH_OPEN_FINDING))
"""The reasons only a stage ≥ 3 answer can have."""


class CloseReason(_Str):
    """plan-gate `close.reason` (D18) → `gh issue close --reason completed|"not planned"`."""
    COMPLETED = "completed"
    NOT_PLANNED = "not-planned"


GH_CLOSE_REASON = {CloseReason.COMPLETED.value: "completed", CloseReason.NOT_PLANNED.value: "not planned"}


class CommentEffect(_Str):
    """new-collaborator-comment `comments[].effect` (D16)."""
    NONE = "none"
    CORRECTS_ASSUMPTION = "corrects-assumption"
    ADDS_REQUIREMENT = "adds-requirement"
    INSTRUCTION = "instruction"


class AcVerdict(_Str):
    """done-gate `ac_verdicts[].status` (D6)."""
    MET = "met"
    UNMET = "unmet"
    MANUAL = "manual"


class DiscoveryDisposition(_Str):
    """done-gate `discoveries[].disposition` (D6, D6-2: recorded / PR body only in stage 2;
    stage 3, E19: create-followups acts on followup / duplicate)."""
    FOLLOWUP = "followup"
    IGNORE = "ignore"
    INCLUDE = "include"
    DUPLICATE = "duplicate"      # stage 3: offered only with a candidate issue


class FindingDisposition(_Str):
    """1.2.0 L8 done-gate `findings[].disposition`: what happens to an open review finding (#2055)."""
    FIXED = "fixed"              # the diff fixes it: fixed_at names where
    ACCEPT = "accept"            # it stays, for a reason a human reads in the pull request
    FOLLOWUP = "followup"        # create-followups opens an Issue (the discoveries' path and cap)
    INCLUDE = "include"          # it belongs in this pull request: a rerun, never approve


STAGE2_DISPOSITIONS = (DiscoveryDisposition.FOLLOWUP.value, DiscoveryDisposition.IGNORE.value,
                       DiscoveryDisposition.INCLUDE.value)


class TestChangeBasis(_Str):
    """1.1.3 (jli #274): the leader's `allow_test_changes[].basis` — why a deletion in a base test file may go.
    moved: every assertion line it lost is in another test file of the branch (the engine checks it with the commit
    gate's own rule, `gate_precommit.py --test-removals`); issue-requires: an acceptance criterion of the analysis
    asks for the removal (`ac`; the engine checks the id exists, not what it means). Anything else is a human's."""
    MOVED = "moved"
    ISSUE_REQUIRES = "issue-requires"


TEST_CHANGE_SITUATIONS = (StopReason.PLAN_GATE.value, StopReason.DONE_GATE.value, StopReason.BLOCKED.value,
                          StopReason.ON_FAIL_EXCEEDED.value)
"""1.1.3: the leader situations whose answer may carry `allow_test_changes` (stage 4 — the allowance is a stage-4
state field): where a leader already decides a rerun / replan / plan. Every other call gets no such field."""

TEST_CHANGE_ANSWERS = (LeaderAnswer.RERUN.value, LeaderAnswer.REPLAN.value, LeaderAnswer.PLAN.value)
"""The leader answers `allow_test_changes` may go with (the work runs again after them)."""


class FixVerdict(_Str):
    """done-gate `included_fixes[].verdict` (E18, R1-34) — every included fix F1..Fn."""
    KEEP = "keep"
    OUT_OF_SCOPE = "out-of-scope"


class ReviewEffect(_Str):
    """pr-review `reviews[].effect` (E31)."""
    NONE = "none"
    CHANGE_REQUEST = "change-request"
    QUESTION = "question"


class PrReviewKind(_Str):
    """Where a PR review item comes from; its id is `<kind>:<GitHub id>` (three id spaces)."""
    REVIEW = "review"                   # pulls/<n>/reviews
    REVIEW_COMMENT = "review-comment"   # pulls/<n>/comments
    COMMENT = "comment"                 # issues/<n>/comments


# --- change reasons (§4.2) — two short lists, both with `other` ---------------------

class Trigger(_Str):
    """① change-reason codes (adding/removing steps)."""
    UI_CHANGE = "ui-change"
    NEW_DEPENDENCY = "new-dependency"
    SCHEMA_CHANGE = "schema-change"
    SECURITY_SURFACE = "security-surface"
    NO_USER_FACING_TEXT = "no-user-facing-text"
    # stage 3 (E16)
    USER_FACING_TEXT = "user-facing-text"
    PERFORMANCE_RISK = "performance-risk"
    INFRA_CHANGE = "infra-change"
    BLOCKING_DISCOVERY = "blocking-discovery"
    SCOPE_QUESTION = "scope-question"
    OTHER = "other"


STAGE2_TRIGGERS = (Trigger.UI_CHANGE.value, Trigger.NEW_DEPENDENCY.value, Trigger.SCHEMA_CHANGE.value,
                   Trigger.SECURITY_SURFACE.value, Trigger.NO_USER_FACING_TEXT.value, Trigger.OTHER.value)
"""The `requests[].trigger` values of the stage 1–2 result schemas (unchanged)."""


class LeaderReason(_Str):
    """② leader-decision reason codes (§4.2) — M5 closed by stage-2 scope D20.

    Used by the leader's `reason` and by a human answer (`resume --reason`). evolve reads
    the `other` pile for new candidates (§4.2).
    """
    FITS_TEMPLATE = "fits-template"                 # plan
    ANALYSIS_GAP = "analysis-gap"                   # analysis / AC / type does not match the Issue → rerun analyze
    ASSUMPTION_CORRECTED = "assumption-corrected"   # a collaborator corrected an assumption
    COMMENT_NO_EFFECT = "comment-no-effect"         # continue after a new comment
    REAL_DEFECT = "real-defect"                     # the work is wrong → same step / developer again
    SIMPLIFY = "simplify"                           # the work is right, a simpler change does the same → developer
                                                    # again (1.2.0 R6a: the done gate's simplification rerun)
    UPSTREAM_GAP = "upstream-gap"                   # an earlier step's output is weak → that step again
    TRANSIENT = "transient"                         # format / passing cause — once more
    ENV_PROBLEM = "env-problem"                     # environment / base / infra — a human
    NEEDS_HUMAN_DECISION = "needs-human-decision"   # value / scope / authority / information — a human
    ALREADY_DECIDED = "already-decided"             # close-as-decided
    ACCEPTANCE_MET = "acceptance-met"               # approve
    STEP_TOO_LARGE = "step-too-large"               # the step is too large for one session → a raise or another plan
    REPEATED_FAILURE = "repeated-failure"           # §7.9 example — kept for stage 3 model raises
    OTHER = "other"


LEADER_REASON_ALIASES = {"high-complexity": LeaderReason.STEP_TOO_LARGE.value}
"""1.2.0 R6a: old reason names records still carry → today's name. `high-complexity` read like the code complexity
the done gate measures (D5 `complexity`); it was always "the step is too large for one session". The leader and a
human answer with today's names only; a record (state, log line, leader input built from state) keeps validating."""

RECORD_LEADER_REASONS = tuple(LeaderReason.values()) + tuple(LEADER_REASON_ALIASES)
"""The reason values a record may hold: today's codes and the old names (state / log-line / leader-input schemas)."""


def leader_reason(value):
    """Today's name of a recorded leader reason (an old name → its LEADER_REASON_ALIASES value; else unchanged) —
    for the readers that count or replay reasons (measure, digest, evalrun)."""
    return LEADER_REASON_ALIASES.get(value, value)


# --- role results (§6.2, §7.5) ----------------------------------------------------

class ResultStatus(_Str):
    DONE = "done"
    BLOCKED = "blocked"


class BlockedKind(_Str):
    MISSING_INPUT = "missing-input"
    MISSING_INPUT_FILE = "missing-input-file"       # 1.2.0 R9: the kinds `other` held (word_app: 12 stops, 6 Issues)
    AMBIGUOUS = "ambiguous"
    RULE_CONFLICT = "rule-conflict"
    TOOL_MISSING = "tool-missing"
    OUT_OF_SCOPE = "out-of-scope"
    ENV = "env"
    OTHER = "other"                                 # with `category` (role-text-v2)


class RequestOp(_Str):
    ADD = "add"
    REMOVE = "remove"
    SKIP = "skip"


class DiscoveryKind(_Str):
    BUG = "bug"
    DEBT = "debt"
    SECURITY = "security"
    TEST_GAP = "test-gap"
    DOC = "doc"


class Verdict(_Str):
    PASS = "pass"
    BLOCK = "block"


class CheckResult(_Str):
    PASS = "pass"
    FAIL = "fail"
    NA = "n/a"


class Severity(_Str):
    BLOCKER = "blocker"
    MAJOR = "major"
    MINOR = "minor"


class ResultKind(_Str):
    """Which of the two result schemas a step gets (§4 `checks`, §6.2)."""
    WORK = "work"
    REVIEW = "review"


class RequestOutcome(_Str):
    """Stage 3 (E13, E15): how the engine ended a role's change request (`state.requests[].outcome`)."""
    APPLIED = "applied"
    NOOP = "noop"
    DECLINED = "declined"
    DEFERRED_TO_PLAN = "deferred-to-plan"
    PENDING = "pending"        # waits for step-add-limit / step-removal-request
    SKIPPED = "skipped"        # a remove / skip request answered `skip`


class RequestReason(_Str):
    """`state.requests[].reason` — set with noop / declined / pending, else null."""
    ALREADY_PRESENT = "already-present"     # noop
    ROLE_UNAVAILABLE = "role-unavailable"   # declined …
    POSITION = "position"
    GRAMMAR = "grammar"
    LIMIT = "limit"                         # pending, then declined by the leader's continue
    REMOVAL = "removal"                     # pending (step-removal-request)
    REFUSED = "refused"                     # declined: a remove / skip request answered `continue`


class ProcedureSource(_Str):
    """log `procedure-written` `data.source` (TX3): what made this revision."""
    START = "start"                          # revision 1 (the start procedure)
    LEADER_PLAN = "leader-plan"              # the plan answer, adjust included (either seat)
    ROLE_REQUEST = "role-request"
    MANDATORY_RULE = "mandatory-rule"
    BLOCKING_DISCOVERY = "blocking-discovery"


class CatalogClass(_Str):
    """Step-catalog entry classes (E14) — the class fixes the position (catalog.position)."""
    DESIGN_TIME = "design-time"
    DIFF_REVIEW = "diff-review"
    FIX = "fix"


CATALOG_DEVELOPER_TOKEN = "@developer"
"""catalog.json `on_fail.back_to`: the developer step (E5, D4) at insertion time."""

LEADER_SKIP_REASON = "leader-skip"
"""`state.steps[].reason` of a step skipped by the `skip` answer (E13)."""
STAGE_SELECT_SKIP_REASON = "stage-select"
"""1.2.0 L6: the skip reason of a step features.stage-select left out at the plan (policy.stages.select or the plan-gate
leader's `plan.drop`); put back to pending when the change makes it necessary (driver._stage_select_put_back)."""


class ReturnCause(_Str):
    """Why a step was made `pending` as the TARGET of a return (E26 — each one counts in
    `state.steps[].returns`). §4.4-3 re-verification, being reset by another step's return and
    output-format retries are no return."""
    ON_FAIL = "on-fail"              # its own on_fail, another step's on_fail, I3
    LEADER_RERUN = "leader-rerun"
    HUMAN_RERUN = "human-rerun"


class ModelLayer(_Str):
    """Which §7.9 layer gave the base model / effort (E26, E28)."""
    PLUGIN_DEFAULT = "plugin-default"   # layer 1
    PLAN = "plan"                       # layer 4: plan-gate plan.models
    LEADER = "leader"                   # layer 5: rerun.session


class RequiredCheck(_Str):
    """Check ids the mandatory rules (§7) add by themselves."""
    TEST_CHANGE_REVIEW = "test-change-review"


# --- roles, sessions, settings ----------------------------------------------------

class RoleClass(_Str):
    """I4 — developer is the only work role; every other role (incl. leader) judges. 1.2.0 R2: a role's class is its
    profile's (roles.role_class)."""
    WORK = "work"
    JUDGE = "judge"


class AnalysisType(_Str):
    """`analysis.md` issue type written by requirements-engineer (§3.1, I1)."""
    FEATURE = "feature"
    BUG = "bug"
    REFACTOR = "refactor"
    DOCS = "docs"
    CHORE = "chore"


class SafetyNet(_Str):
    """`analysis.md` machine field `safety_net` (E3, stage 3). Anything but none needs type refactor."""
    NONE = "none"
    WITH_REFACTOR = "with-refactor"
    ONLY = "only"


class Changes(_Str):
    """1.2.0 C1 (readiness/v110/rollback-cleanups.md C1): the optional `analysis.md` machine field `changes` (stage 3) —
    which files the Issue changes. Absent (an earlier analysis) = null = no narrowing. `tests-only` takes the templates
    with a verification-frozen run out of the leader's plan rows (NarrowReason.TESTS_ONLY_FROZEN) in stage 3; from stage 4
    (1.1.5, jli #283) they stay and the leader's plan of one must carry `allow_test_changes` (leader.check_answer)."""
    PRODUCTION = "production"
    TESTS_ONLY = "tests-only"
    MIXED = "mixed"
    NONE = "none"
    DOCS_ONLY = "docs-only"          # 1.2.0 L5: read only with features.stage-select (acparse STAGE_SELECT_CHANGES)
    CONFIG_ONLY = "config-only"


class Surface(_Str):
    """1.2.0 L5: the optional `analysis.md` machine field `surfaces` (stage 3, with features.stage-select) — what the
    Issue changes that a person or another system meets; `none` stands alone."""
    UI = "ui"
    FLOW = "flow"
    API = "api"
    DATA = "data"
    NONE = "none"


STAGE3_TEMPLATES = ("feature", "bug", "refactor", "refactor-net", "safety-net")

TYPE_TEMPLATES = {
    ("feature", "none"): ("feature",),
    ("bug", "none"): ("bug",),
    ("refactor", "none"): ("refactor",),
    ("refactor", "with-refactor"): ("refactor-net",),
    ("refactor", "only"): ("safety-net",),
    ("docs", "none"): (),
    ("chore", "none"): (),
}
"""E2: (analysis type, safety_net) → the templates the leader may choose. () or no row = no
template (NarrowReason no-template-for-type). The human may choose any of STAGE3_TEMPLATES."""


def templates_for(analysis_type, safety_net):
    """TYPE_TEMPLATES row of an analysis, () when there is none (fail-closed)."""
    return TYPE_TEMPLATES.get((analysis_type, safety_net), ())


class Size(_Str):
    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"


class Risk(_Str):
    LOW = "low"
    HIGH = "high"


class RiskKind(_Str):
    """1.1.6 (F1): the optional `analysis.md` machine field `risk_kinds` (stage 3) — why `risk: high`. The first four
    are a human's decision (judgment level 3: hard to reverse or a security / compatibility loss — HUMAN_RISK_KINDS);
    the others are the leader's from stage 4 (it plans the Issue and the PR body names the risk). A `risk: high`
    analysis without the field keeps the earlier rule (RISK_HIGH: no leader call, a human decides)."""
    DATA_MIGRATION = "data-migration"           # a data / schema migration, a stored-format change
    EXTERNAL_PUBLISH = "external-publish"       # a release or anything published / sent outside the repository
    SECURITY_WEAKENING = "security-weakening"   # a check, permission, validation or secret protection made weaker
    PUBLIC_API_BREAK = "public-api-break"       # an API or format other systems depend on changes incompatibly
    TOUCHES_SECURITY = "touches-security"       # security / authentication code changes without weakening it
    PERSONAL_DATA = "personal-data"             # personal data is handled, nothing published or weakened
    PREREQUISITE_OPEN = "prerequisite-open"     # an Issue this one depends on is not finished (prerequisite: open)
    OTHER = "other"
    # 1.5.7 D2 P1b (ops/v157-q-report.md §3 P1b): a schema change that only adds — a new table or a new column, no
    # existing row or column changed or removed, with a migration test; the analysis' `## Schema change` section says
    # which (acparse). A human's like data-migration (HUMAN_RISK_KINDS) unless features.additive-schema is on:
    # then the leader plans it with data-design and data-review (policy.judgment switched.additive-schema)
    ADDITIVE_SCHEMA = "additive-schema"


HUMAN_RISK_KINDS = frozenset({RiskKind.DATA_MIGRATION.value, RiskKind.EXTERNAL_PUBLISH.value,
                              RiskKind.SECURITY_WEAKENING.value, RiskKind.PUBLIC_API_BREAK.value,
                              RiskKind.ADDITIVE_SCHEMA.value})
"""1.1.6 (F1): the risk kinds that keep RISK_HIGH (a human decides at the plan gate) from stage 4. 1.5.7 D2 P1b:
additive-schema too — without its switch (policy.judgment switched.additive-schema lowers it to the leader's)."""


class PathRuleKind(_Str):
    """Repository-settings path rule kinds (§7.4, §7.10, §7.11)."""
    VERIFICATION = "verification"
    RISK = "risk"                 # risk area (security/auth, data migration, …) → a gate step
    IRREVERSIBLE = "irreversible"  # kinds of hard-to-revert change → a handling level
    TEST_CODE = "test-code"       # stage 3 (E4): test source files only (no goldens, no config)
    SAFETY_NET = "safety-net"     # stage 3 (E4): the naming rule of safety-net-only test files


TEMPLATE_PATH_KINDS = (PathRuleKind.TEST_CODE.value, PathRuleKind.SAFETY_NET.value)
"""The kinds a template may name as `{path:<kind>}` (E4)."""


def path_token(kind):
    """The template placeholder of a path kind: a WHOLE inputs / outputs item, e.g. "{path:test-code}"."""
    value = getattr(kind, "value", kind)
    if value not in TEMPLATE_PATH_KINDS:
        raise ValueError(f"no path placeholder for {kind!r}")
    return "{path:" + value + "}"


class VerificationCategory(_Str):
    """`verification` path rule `category` (E33, optional)."""
    TEST = "test"
    GOLDEN = "golden"
    COMPARISON_CONFIG = "comparison-config"
    RUNNER = "runner"
    CI = "ci"


class GoldenRow(_Str):
    """Baseline-image ledger row kinds (E33) — engine facts, never written by a role."""
    ADDED = "A"
    MODIFIED = "M"
    DELETED = "D"
    RENAMED = "R"            # same blob, other path
    CONFIG = "C"             # a comparison-config path changed
    PENDING = "P"            # a role reported needs-regeneration


GOLDEN_ROWS_NEEDING_REASON = frozenset({GoldenRow.ADDED.value, GoldenRow.MODIFIED.value, GoldenRow.DELETED.value,
                                        GoldenRow.CONFIG.value})


class GoldenReason(_Str):
    """Role `golden_reasons[].reason` (E33)."""
    INTENDED_CHANGE = "intended-change"
    BUG_FIX = "bug-fix"
    NEW_CASE = "new-case"
    MOVED = "moved"
    NEEDS_REGENERATION = "needs-regeneration"


class IrreversibleCategory(_Str):
    """§7.4 categories (repo-config path rules; IRREVERSIBLE_CODE_CATEGORY)."""
    EXTERNAL_SIDE_EFFECT = "external-side-effect"
    HARD_TO_REVERT = "hard-to-revert"
    HUMAN_EXECUTED = "human-executed"


class IrreversibleCode(_Str):
    """Codes a role reports in `irreversible[].code` (E22)."""
    DEPLOY_OR_RELEASE = "deploy-or-release"
    EXTERNAL_API_EFFECT = "external-api-effect"
    SHARED_DB_EXECUTION = "shared-db-execution"
    IAC_APPLY = "iac-apply"
    RESOURCE_DELETION = "resource-deletion"
    DESTRUCTIVE_MIGRATION = "destructive-migration"
    DATA_TRANSFORM = "data-transform"
    BREAKING_API = "breaking-api"
    STORAGE_FORMAT_CHANGE = "storage-format-change"
    MAJOR_DEPENDENCY_UPGRADE = "major-dependency-upgrade"
    MIGRATION_FILE = "migration-file"


IRREVERSIBLE_CODE_CATEGORY = {
    IrreversibleCode.DEPLOY_OR_RELEASE.value: IrreversibleCategory.EXTERNAL_SIDE_EFFECT.value,
    IrreversibleCode.EXTERNAL_API_EFFECT.value: IrreversibleCategory.EXTERNAL_SIDE_EFFECT.value,
    IrreversibleCode.SHARED_DB_EXECUTION.value: IrreversibleCategory.EXTERNAL_SIDE_EFFECT.value,
    IrreversibleCode.IAC_APPLY.value: IrreversibleCategory.EXTERNAL_SIDE_EFFECT.value,
    IrreversibleCode.RESOURCE_DELETION.value: IrreversibleCategory.EXTERNAL_SIDE_EFFECT.value,
    IrreversibleCode.DESTRUCTIVE_MIGRATION.value: IrreversibleCategory.HARD_TO_REVERT.value,
    IrreversibleCode.DATA_TRANSFORM.value: IrreversibleCategory.HARD_TO_REVERT.value,
    IrreversibleCode.BREAKING_API.value: IrreversibleCategory.HARD_TO_REVERT.value,
    IrreversibleCode.STORAGE_FORMAT_CHANGE.value: IrreversibleCategory.HARD_TO_REVERT.value,
    IrreversibleCode.MAJOR_DEPENDENCY_UPGRADE.value: IrreversibleCategory.HARD_TO_REVERT.value,
    IrreversibleCode.MIGRATION_FILE.value: IrreversibleCategory.HUMAN_EXECUTED.value,
}
"""E22: the category of a reported code (its level: defaults.IRREVERSIBLE_DEFAULT_LEVEL / settings)."""


class IrreversibleLevel(_Str):
    """§7.4 handling levels (stage 3, E23; stage 1–2 only notify for hard-to-revert code)."""
    HUMAN_DECISION = "human-decision"
    NOTIFY = "notify"
    PROCEED = "proceed"


class RunMode(_Str):
    """§7.3 — the two run modes differ only in how a human is reached."""
    ATTENDED = "attended"
    UNATTENDED = "unattended"


class Actor(_Str):
    """`who` prefix in log.jsonl (§4.3). A role actor is written `role:<name>`."""
    ENGINE = "engine"
    ROLE = "role"
    LEADER = "leader"
    HUMAN = "human"
    SPRINT = "sprint"     # stage 4 (H8): the sprint supervisor's automatic rerun of a quota stop, nothing else


class LogEvent(_Str):
    """`event` values of log.jsonl lines (§4.3; U19 `collect.py --log` reads these)."""
    ISSUE_START = "issue-start"
    ENGINE_START = "engine-start"
    ENGINE_EXIT = "engine-exit"
    PROCEDURE_WRITTEN = "procedure-written"
    ATTEMPT_START = "attempt-start"
    ATTEMPT_END = "attempt-end"
    STATUS = "status"                 # a step status change
    BACK_TO = "back-to"               # on_fail / rerun rewind (§4.4-1)
    REVERIFY = "reverify"             # §4.4-3 pending again
    RULE_SUPPLEMENT = "rule-supplement"  # §7 mandatory check/step added
    REQUEST = "request"               # a role change request, recorded only (stages 0–2)
    DISCOVERY = "discovery"
    STOP = "stop"                     # needs_leader / needs_human
    ANSWER = "answer"                 # a leader/human answer at resume
    WAIT = "wait"                     # quota wait
    COMMIT = "commit"                 # an engine commit
    PUSH = "push"
    PR_CREATED = "pr-created"
    COMMENT = "comment"
    LABEL = "label"
    WARNING = "warning"               # a measurement fact was not collected (§9.3)
    ERROR = "error"                   # engine-error traceback
    LEADER_CALL = "leader-call"       # stage 2: a leader session start / end (data: situation, k, phase)
    ISSUE_CLOSED = "issue-closed"     # stage 2: close-as-decided closed the Issue (D18)
    # stage 3 (data fields: schemas/log-line description)
    FOLLOWUP_CREATED = "followup-created"             # E20
    FOLLOWUP_COMMENTED = "followup-commented"         # E20
    SECURITY_PRIVATE_PATH = "security-private-path"   # E21
    IRREVERSIBLE_DETECTED = "irreversible-detected"   # E23
    IRREVERSIBLE_EXEMPT = "irreversible-exempt"       # 1.3.0 C2: a test file a path rule covers, not detected
    MODEL_RAISED = "model-raised"                     # E26
    PR_UPDATED = "pr-updated"                         # E31
    CANARY = "canary"                                 # K8-1: a role canary the engine ran itself (cost outside the Issue)
    # stage 4
    SPRINT_MEMBER = "sprint-member"                   # H6: the start input a sprint gave this Issue
    TEST_CHANGE_ALLOWED = "test-change-allowed"       # H21 (E9-2): a human allowed files
    MUTATION_PROOF = "mutation-proof"                 # VB9: the engine ran the declared mutations at a HEAD
    # 1.0.4
    BASE_MOVED = "base-moved"                         # P1: the effective base was re-pinned after a merge of the base branch
    REMOTE_FAST_FORWARD = "remote-fast-forward"       # D3: before the PR push, fast-forwarded to the remote Issue branch
    # 1.0.7
    BASE_MERGED = "base-merged"                       # a human's rerun of analyze: the latest base branch merged in (#1620)
    # 1.1.0
    REVIEW_REUSED = "review-reused"                   # cost lever 1: a pending review kept its previous pass (reviewreuse)
    # 1.2.0
    STALE_SHADOW = "stale-shadow"                     # S4: a rerun / reuse / reset the input fingerprints judge otherwise
    # 1.4.1
    KNOWLEDGE_USED = "knowledge-used"                 # know ②: a session named the knowledge items it used
    # 1.5.7
    HUMAN_DECISION_REUSED = "human-decision-reused"   # A P1: a plan gate called the leader on a person's earlier plan
    # 1.5.11
    LOCAL_SEAT = "local-seat"                         # R2: the local model answered a seat, or did not start (skipped)
    LOCAL_FALLBACK = "local-fallback"                 # R2: it started, failed (code) — the Claude session took over


class FileChange(_Str):
    """facts.json `changed_files[].change`."""
    ADDED = "added"
    MODIFIED = "modified"
    DELETED = "deleted"
    RENAMED = "renamed"
    COPIED = "copied"
    TYPE_CHANGED = "type-changed"


class ChangeWhere(_Str):
    """facts.json `changed_files[].where` — committed in base..HEAD, or not yet committed."""
    COMMITTED = "committed"
    WORKTREE = "worktree"     # tracked, uncommitted (staged or not)
    UNTRACKED = "untracked"   # new, not ignored


class SessionEnd(_Str):
    """facts.json `session.end` — how a role session ended."""
    COMPLETED = "completed"
    BUDGET = "budget"           # --max-budget-usd reached → session-limit
    WALL_CLOCK = "wall-clock"   # engine killed the group → infra
    NO_OUTPUT = "no-output"     # engine killed the group → infra
    ERROR = "error"             # non-zero exit / is_error without the above


# --- stage 4: sprints, init, mutation evidence (stage-4 scope §2.0) -------------------------------
#
# Everything below is used at engine stage >= 4 only (H23). The lists are repeated in schemas/
# (sprint-state, sprint-log-line, init-decisions, mutation-record) and kept equal by test_contracts.

STAGE4 = 4
"""The first engine stage with the sprint supervisor, init, E9-2, run serialisation and VB9 (H23)."""


class MemberKind(_Str):
    """The kind column (`구분`) of the member table (§2.3). A table without it is read in number order."""
    GOAL = "goal"
    OTHER = "other"
    SLOT = "slot"


MEMBER_KIND_RANK = {MemberKind.GOAL.value: 0, MemberKind.SLOT.value: 0, MemberKind.OTHER.value: 1}
"""0.98.7 sprint_dag.py KIND_RANK: goal and slot share a rank and run before other."""


class MemberOutcome(_Str):
    """§2.2 — what one member came to in one supervisor run."""
    DONE = "done"
    CLOSED = "closed"
    STOPPED = "stopped"
    BLOCKED = "blocked"                  # `block` says why (MemberBlock); not a failure
    SKIPPED_LOCKED = "skipped-locked"
    REFUSED = "refused"                  # engine exit 4, or a member Issue closed as not planned (D4)
    FAILED = "failed"


class MemberBlock(_Str):
    """§2.2 / §2.3 — why a member was not started (or, quota, could not go on)."""
    DEP_STOPPED = "dep-stopped"
    DEP_FAILED = "dep-failed"
    UPSTREAM = "upstream"
    DEP_NOT_DONE = "dep-not-done"
    DEP_PR_CLOSED = "dep-pr-closed"
    DEP_PR_AMBIGUOUS = "dep-pr-ambiguous"
    DEP_NOT_PLANNED = "dep-not-planned"
    DEP_UNMERGED = "dep-unmerged"        # §2.4: no stacking here (merge settings unknown, or the human declined stacks)
    BASE_UNRESOLVED = "base-unresolved"  # facts not collected, fetch failed, head differs, a control file moved (D1)
    QUOTA = "quota"
    REPO_BUSY = "repo-busy"
    REMOTE_BRANCH_EXISTS = "remote-branch-exists"
    UNSUPPORTED_EPIC = "unsupported-epic"
    ATTENDED_RUN = "attended-run"        # review-q0 D2: the member's state.json has mode attended


BLOCK_BY_DEP_OUTCOME = {
    MemberOutcome.STOPPED.value: MemberBlock.DEP_STOPPED.value,
    MemberOutcome.SKIPPED_LOCKED.value: MemberBlock.DEP_STOPPED.value,
    MemberOutcome.FAILED.value: MemberBlock.DEP_FAILED.value,
    MemberOutcome.REFUSED.value: MemberBlock.DEP_FAILED.value,
    MemberOutcome.BLOCKED.value: MemberBlock.UPSTREAM.value,
}
"""review-q0 D4: this run's outcome of the dependency → the block of the members on it (done / closed: none)."""


class DepBase(_Str):
    """sprintdag.member_state / base_for: where a member with a dependency starts."""
    DEFAULT = "default"      # the repository's default branch (merged, or closed as completed)
    STACK = "stack"          # the dependency's branch gld/<D>
    BLOCKED = "blocked"      # + a MemberBlock


class StackReason(_Str):
    """The tracker body's stack-cap reason token (`상한 근거`, sprint plan) — how the run may stack."""
    CONFIG = "config"                                  # merge commits allowed: plain stacked PRs
    SQUASH_SYNC = "squash-sync"                        # squash / rebase only: DRAFT stacked PRs (U1)
    MERGE_COMMIT_FORBIDDEN = "merge-commit-forbidden"  # the human declined stacks → dep-unmerged
    HUMAN_OVERRIDE = "human-override"                  # trackers before 0.98.7: read as squash-sync


DRAFT_STACK_REASONS = frozenset({StackReason.SQUASH_SYNC.value, StackReason.HUMAN_OVERRIDE.value})


class SprintState(_Str):
    """`sprint.json` state (and the first word of the tracker marker's `state`)."""
    STARTING = "starting"
    CHECKING_BASE = "checking-base"
    RUNNING = "running"
    WAITING_FOR_WINDOW = "waiting-for-window"
    WAITING_FOR_QUOTA = "waiting-for-quota"
    FINISHED = "finished"
    HALTED = "halted"


SPRINT_ENDED = frozenset({SprintState.FINISHED.value, SprintState.HALTED.value})


class SprintHalt(_Str):
    """Why the supervisor ended before the last member (§2.2)."""
    BASE_RED = "base-red"
    BOUNDARY = "boundary"                # H11 + review-q0 D3
    MARKER_UNWRITABLE = "marker-unwritable"
    PLAN_HASH_MISMATCH = "plan-hash-mismatch"
    OTHER_HOST = "other-host"
    SIGNAL = "signal"
    ENGINE_ERROR = "engine-error"
    INFRA_STOP = "infra-stop"            # 1.5.7 E P8: an outside transient failure (TransientKind) ended the supervisor


BOUNDARY_STOPS = frozenset({StopReason.CANARY_FAILED.value, StopReason.SELF_CHECK_FAILED.value})
"""H11: a member that stopped (or was refused — D3: the code of its last `data.refused` log line) for one
of these halts the sprint as `boundary`: the next member would stop at the same place."""

STOP_DETAILS = frozenset(InfraReason.values())
"""`state.stop.detail` (H8) — InfraReason values, no enum of its own."""

WAITING_STOPS = frozenset({StopReason.PREREQUISITE_WAIT.value, StopReason.EPIC_WAITING.value})
"""1.5.7 P5: needs_human stops (the step-state convention of a stop the engine does not run past) that wait for
something outside — not for a person: no guild:needs-human label, no incident, not a flow's human wait, not the review
inbox's needs-human. An answer still settles one (the stop's own row). 1.5.13 D (user decision 01-01, X2): and an
epic's `epic-waiting` (epic.json's stop — its children wait for a merge, an outside Issue, the quota, the window; a
child that waits for a person's answer is that child's own stop, asked and counted there): the epic looks again."""


def waits_for_person(stop):
    """A state.stop that waits for a person: needs_human and not one of WAITING_STOPS. 1.5.13 D: an epic's stop a person
    escalated (epic.json stop.escalated — it stays until a person answers) waits for a person whatever its reason."""
    return bool(stop) and stop.get("status") == StepStatus.NEEDS_HUMAN.value and (
        stop.get("reason") not in WAITING_STOPS or stop.get("escalated") is True)


SUPERVISOR_SEATS = frozenset({Actor.SPRINT.value})
"""1.5.10 M: the seats of a supervisor's answer — the sprint, the flow and the epic all answer as `sprint`
(lifecycle.SPRINT: the automatic `rerun` of a quota stop past its reset, sprint_rerun_problem — nothing else)."""


def is_supervisor_answer(line):
    """1.5.10 M: a log.jsonl answer line of a supervisor's seat (SUPERVISOR_SEATS) — nobody's question was answered."""
    return isinstance(line, dict) and line.get("event") == LogEvent.ANSWER.value and line.get("who") in SUPERVISOR_SEATS


def answer_seats(log):
    """1.5.10 M: {index of a stop line in `log` (one Issue's log.jsonl, oldest first): the seat (`who`) of the answer
    line that settled it — None when none did (yet)}. An answer settles the stops since the last stop line that was
    no refusal (a refused resume's stop line — data.refused — joins them): a stop settled with no answer line (a
    human-evidence stop `resume --evidence` clears, a prerequisite-wait looked at again) never takes a later answer."""
    out, pending = {}, []
    for i, line in enumerate(log):
        if not isinstance(line, dict):
            continue
        if line.get("event") == LogEvent.STOP.value:
            out[i] = None
            if (line.get("data") if isinstance(line.get("data"), dict) else {}).get("refused") is not True:
                pending = []
            pending.append(i)
        elif line.get("event") == LogEvent.ANSWER.value:
            for j in pending:
                out[j] = line.get("who")
            pending = []
    return out


def ended_waiting_for_person(member_data):
    """1.5.10 M (D §6-3): a supervisor log's member-end `data` (outcome stopped) whose stop waits for a person —
    waits_for_person on its `stop_status` and `stop_reason` (a member that ended needs_leader asked nobody: the leader
    is called again). A line without `stop_status` (before 1.5.10, or null) by its stop_reason alone: not of
    WAITING_STOPS (1.5.8 D). `flow facts` human_wait_s asks this."""
    d = member_data if isinstance(member_data, dict) else {}
    if d.get("stop_escalated") is True:        # 1.5.13 D: an epic member whose stop a person escalated (waits_for_person)
        return True
    if d.get("stop_status") is None:
        return d.get("stop_reason") not in WAITING_STOPS
    return waits_for_person({"status": d["stop_status"], "reason": d.get("stop_reason")})


def asks_person(stop_line, answered_by=None):
    """1.5.8 D: a log.jsonl stop line (or measure's stop row of one — its `to`, `code` and `answered_by`) that asks a
    person: to needs_human and not one of WAITING_STOPS — waits_for_person's rule on the log. 1.5.10 M (D §6-2): and
    not answered by a supervisor's seat (SUPERVISOR_SEATS — a quota stop the sprint / flow / epic reran past its reset
    asked nobody; alone, a person resumes it: a question). `answered_by` = the seat of the answer that settled the
    stop (answer_seats), else the row's own `answered_by`. A quota stop no answer has settled yet asks (under a
    supervisor it is one until the supervisor's rerun — a count taken during the wait is settled by the next one). Every 「사람 질문」 count and every human wait's start (measure)
    asks this — on a whole log through person_questions / answer_seats."""
    if not isinstance(stop_line, dict):
        return False
    seat = answered_by if answered_by is not None else stop_line.get("answered_by")
    return stop_line.get("to") == StepStatus.NEEDS_HUMAN.value and stop_line.get("code") not in WAITING_STOPS \
        and seat not in SUPERVISOR_SEATS


def person_questions(log):
    """1.5.10 M: the stop lines of one Issue's log (oldest first) that asked a person — asks_person with the seat of
    each stop's next answer (answer_seats). A stop no answer has followed yet asks (it waits)."""
    return [log[i] for i, seat in answer_seats(log).items() if asks_person(log[i], seat)]


def is_human_answer(line):
    """1.5.8 D: a log.jsonl line that is a person's answer — event answer, who human (a dismissal is one:
    data.dismiss). Every 「사람 답」 count and lookup asks this (digest human_answers, measure, evalset,
    driver). None: an answer of the leader or of the sprint / flow supervisor (who leader / sprint —
    is_supervisor_answer), a
    test-change-allowed line (it rides on an answer line of the same seat — a person's allowance is counted by that
    answer, a leader's is no person's), a flow log `answer` line (the supervisor relaying a person's answer file; the
    Issue log has the answer itself)."""
    return isinstance(line, dict) and line.get("event") == LogEvent.ANSWER.value \
        and line.get("who") == Actor.HUMAN.value


class PrerequisiteState(_Str):
    """1.5.7 P5: what GitHub says of one prerequisite of a prerequisite-wait stop (github.prerequisite_state)."""
    OPEN = "open"                # an open Issue or pull request — the stop keeps waiting
    DONE = "done"                # an Issue closed as completed (or with no reason), a merged pull request
    DROPPED = "dropped"          # closed otherwise: not planned, a duplicate, a pull request closed without merge
    MISSING = "missing"          # no Issue or pull request of this repository has the number


PREREQUISITE_WAIT_MAX = 10
"""1.5.7 P5: the prerequisites one prerequisite-wait stop waits for at most (one GitHub read each, every look); an
analysis naming more is the plan gate of before."""


SPRINT_RERUN_REASON = StopReason.INFRA_STOP.value
SPRINT_RERUN_DETAIL = InfraReason.QUOTA.value
"""H8 / D6: the only needs_human stop a sprint may answer (`rerun`), and only after `reset_at`."""


class SprintEvent(_Str):
    """`event` of the sprint log (sprints/<tracker>/log.jsonl, schema sprint-log-line)."""
    SPRINT_START = "sprint-start"
    BASE_CHECK = "base-check"
    MEMBER_START = "member-start"
    MEMBER_END = "member-end"
    MEMBER_BLOCKED = "member-blocked"
    WAIT = "wait"
    HALT = "halt"
    SPRINT_END = "sprint-end"
    WARNING = "warning"                  # e.g. a dependency outside the member table (0.98.7 rule, dropped)
    TRIAGE = "triage"                    # 1.5.7 M: an automatic triage meeting R1 / R2 (features.triage-auto)


class EpicState(_Str):
    """1.1.0 E4: epic.json `state`."""
    RUNNING = "running"
    WAITING = "waiting"              # stop epic-waiting
    INTEGRATING = "integrating"
    DONE = "done"                    # the parent is closed (Q1)
    STOPPED = "stopped"              # any other stop


class EpicWait(_Str):
    """1.1.0 E4: what an `epic-waiting` stop waits for (its `detail`, epic.md §4.6)."""
    MERGE = "merge"                  # a child's pull request (or a stack below it) to merge
    ANSWER = "answer"                # a stopped child (/gld resume <child> --answer …) or a block only a human lifts
    OUTSIDE = "outside"              # an Issue outside the epic (another epic's child too) to be closed as completed
    QUOTA = "quota"
    WINDOW = "window"                # the sprint's window (--until) ended before every child was looked at
    HALT = "halt"                    # a signal (sprint stop), a changed engine (R8), a boundary stop of a child


class IntegrationStatus(_Str):
    """1.1.0 E5: epic.json `integration.status`."""
    PENDING = "pending"
    PASS = "pass"
    GAP = "gap"
    DECIDED = "decided"              # closed as decided by a human


class EpicEvent(_Str):
    """1.1.0 E4: `event` of an epic's epic-log.jsonl (schema epic-log-line) — the member events are SprintEvent's."""
    EPIC_START = "epic-start"
    EPIC_END = "epic-end"
    ANSWER = "answer"
    INTEGRATION_START = "integration-start"
    INTEGRATION_END = "integration-end"
    SUPPLEMENT = "supplement"
    PARENT_CLOSED = "parent-closed"


EPIC_ALLOWED_ANSWERS = {
    StopReason.EPIC_WAITING.value: ("rerun", "escalate"),
    StopReason.EPIC_NO_CHILDREN.value: ("escalate",),
    StopReason.EPIC_UNREADABLE.value: ("rerun", "escalate"),
    StopReason.INTEGRATION_GAP.value: ("rerun", "close-as-decided", "escalate"),
    StopReason.ENGINE_ERROR.value: ("rerun", "escalate"),
    StopReason.INFRA_STOP.value: ("rerun", "escalate"),        # 1.5.7 E P8: an outside transient failure
}
"""1.1.0 E4 (epic.md §4.9): a human's answers to an epic's stop (`/gld resume <parent> --answer …`). A resume without
an answer looks at the children again (epic-waiting, epic-unreadable, epic-no-children; an escalated stop and
integration-gap stay)."""


class StopCause(_Str):
    """User decision A13: metrics report engine-caused stops and stops the Issue itself demands apart."""
    ENGINE = "engine"
    ISSUE = "issue"
    LABEL = "label"          # the code alone does not say: a human label decides (metrics), the default


STOP_CAUSE = {
    StopReason.OUTPUT_FORMAT_TWICE.value: StopCause.ENGINE.value,
    StopReason.SESSION_LIMIT.value: StopCause.ENGINE.value,
    StopReason.CANARY_FAILED.value: StopCause.ENGINE.value,
    StopReason.SELF_CHECK_FAILED.value: StopCause.ENGINE.value,
    StopReason.INFRA_STOP.value: StopCause.ENGINE.value,
    StopReason.ENGINE_ERROR.value: StopCause.ENGINE.value,
    StopReason.FORMAT_MISMATCH.value: StopCause.ENGINE.value,
    StopReason.IRREVERSIBLE_CHANGE.value: StopCause.ISSUE.value,
    StopReason.NEW_COMMENT.value: StopCause.ISSUE.value,
    StopReason.STABLE_LABEL.value: StopCause.ISSUE.value,
    StopReason.PR_REVIEW.value: StopCause.ISSUE.value,
    StopReason.ISSUE_CLOSED.value: StopCause.ISSUE.value,          # 1.0.4 (D4)
    StopReason.BASE_PR_CLOSED.value: StopCause.ISSUE.value,        # 1.5.11 S: the person's base pull request ended
    StopReason.HUMAN_EVIDENCE.value: StopCause.ISSUE.value,        # 1.3.0 E2: the Issue needs a person's run
    StopReason.PREREQUISITE_WAIT.value: StopCause.ISSUE.value,     # 1.5.7 P5: the Issue waits for its prerequisite
    # readiness T1: the Issue's own state on GitHub refuses the start (an epic, someone's open PR, a done label)
    StopReason.UNSUPPORTED_EPIC.value: StopCause.ISSUE.value,
    StopReason.OPEN_CLOSING_PR.value: StopCause.ISSUE.value,
    StopReason.DONE_UNCONFIRMED.value: StopCause.ISSUE.value,
    # 1.1.0 E4: an epic waits for its children / a human (the Issue's own state), its integration gap is a human's call
    StopReason.EPIC_WAITING.value: StopCause.ISSUE.value,
    StopReason.EPIC_NO_CHILDREN.value: StopCause.ISSUE.value,
    StopReason.EPIC_UNREADABLE.value: StopCause.ISSUE.value,
}


def stop_cause(reason):
    """StopCause value of a StopReason value (A13). Anything not in STOP_CAUSE is `label`: a leader's
    escalate, a blocked role or a red base can be either (word_app #1938 read like an Issue demand and
    was an engine gap), so a human says which."""
    value = getattr(reason, "value", reason)
    if value not in StopReason.values():
        raise ValueError(f"unknown stop reason {reason!r}")
    return STOP_CAUSE.get(value, StopCause.LABEL.value)


class TransientKind(_Str):
    """1.5.7 E P8 (ops/v157-q-report.md P8, features.transient-infra-stop): an outside failure of the engine's moment
    that a later try may not meet — an exception that says so carries one of these as `outside_transient`
    (outside_transient); the catch-alls stop it infra-stop / op-failed (driver, epic) or halt infra-stop (sprint, flow)
    instead of engine-error."""
    GITHUB = "github"                    # a GitHub hiccup still there after github.RETRY_WAITS_S (github.transient)
    SRT = "srt"                          # srt ended before it started the command SRT_START_TRIES times (runner)
    GIT_REMOTE = "git-remote"            # the remote did not answer a git fetch / push (gitops.remote_transient)


TRANSIENT_SWITCH = "transient-infra-stop"
"""1.5.7 E P8: the feature switch (features.KNOWN, on by default) of the catch-alls' infra-stop."""
TRANSIENT_WHAT = {TransientKind.GITHUB.value: "GitHub did not answer (still failing after the engine's retries)",
                  TransientKind.SRT.value: "the sandbox (srt) did not start the command — a loaded machine",
                  TransientKind.GIT_REMOTE.value: "the git remote did not answer"}
"""1.5.7 E P8: what failed outside, the first words of the stop / halt note a person reads."""


def outside_transient(exc):
    """The TransientKind value an exception carries (its `outside_transient` attribute or property), else None."""
    try:
        kind = getattr(exc, "outside_transient", None)
    except Exception:  # noqa: BLE001 — a property that fails says nothing
        return None
    return kind if kind in TransientKind.values() else None


class InitQuestion(_Str):
    """§2.9 — the only questions init asks (eight, then three more by A15, 2026-11-26: what a human judged and the
    repository files cannot show — VW1; one more by 1.5.3 C3: the CI's PR title check)."""
    TEST_COMMAND = "test-command"
    COMMAND_CONFLICT = "command-conflict"
    NOT_LOCAL = "not-local"
    SANDBOX_EXCEPTION = "sandbox-exception"
    QUARANTINE = "quarantine"
    RISK_RULES = "risk-rules"
    REGISTRY_HOST = "registry-host"
    TOOLCHAIN = "toolchain"
    RISK_ADD = "risk-add"                     # A15: a human adds a risk / irreversible rule line (glob + kind, a note)
    NARROW_GLOB = "narrow-glob"               # A15: a human narrows a test-code / safety-net candidate (never widens)
    FOLLOWUPS_DRY_RUN = "followups-dry-run"   # A15: create-followups really creates, or only records (A4); Q11 (11-28):
                                              # optional and never asked — no answer = really create (the default)
    PR_TITLE = "pr-title"                     # 1.5.3 C3: CI checks the PR title — the rule the engine's PR titles follow


class CommandSource(_Str):
    """§2.9 — where a proposed command text came from (the only sources there are)."""
    STABLE_CONFIG = "stable-config"
    CI = "ci"
    LEFTHOOK = "lefthook"
    MANIFEST = "manifest"
    HUMAN = "human"


class MutationStatus(_Str):
    """VB9 — what the engine saw for one declared mutation (mutation-record). A fact, never a verdict."""
    KILLED = "killed"            # the repository's `test` was red on HEAD + the mutation
    SURVIVED = "survived"        # … was green
    TIMED_OUT = "timed-out"      # neither (a timeout is never red)
    REFUSED = "refused"          # the declaration is not usable (MutationRefusal); nothing was run
    NOT_RUN = "not-run"          # the engine could not run it (no tree, setup red, dirty tree, control run red)


class MutationRefusal(_Str):
    """`mutation-record` `problem` (the whole file) and `rows[].detail` (one refused row)."""
    BAD_FILE = "bad-file"            # mutations.json is not a regular file, not JSON, or not schemas/mutations
    BAD_PATH = "bad-path"            # not a regular tracked file of HEAD, a control file, or under docs/specs/
    VERIFICATION_PATH = "verification-path"    # under a verification / test-code / safety-net rule
    NOT_UNIQUE = "not-unique"        # `find` does not occur exactly once in the HEAD blob
    NO_CHANGE = "no-change"          # `replace` equals `find`
    UNKNOWN_AC = "unknown-ac"        # an AC id analysis.md does not have


# --- 1.4.0 F1: the flow supervisor (v140/f1-flow-mode-design.md §1, §2) ---------------------------------------------
# One endless queue of Ready Issues per repository, one Issue at a time — sprint's MemberRunner, its lock, its window
# and quota waits; flow.json (schema flow-state) and flow/log.jsonl (schema flow-log-line) keep these codes.

class FlowState(_Str):
    """`flow.json` state (and the first word of the flow tracker marker's `state`, §2.1)."""
    STARTING = "starting"
    CHECKING_BASE = "checking-base"
    RUNNING = "running"
    WAITING_FOR_WINDOW = "waiting-for-window"
    WAITING_FOR_QUOTA = "waiting-for-quota"
    WAITING_FOR_BASE = "waiting-for-base"        # the default branch is red; looked at again when its sha moves
    WAITING_FOR_MERGE = "waiting-for-merge"      # back-pressure: open engine pull requests >= --max-open-prs
    WAITING_FOR_HUMAN = "waiting-for-human"      # stopped items without an answer >= --max-human-waits
    IDLE = "idle"                                # the queue is empty (every Ready Issue skipped included)
    FINISHED = "finished"
    HALTED = "halted"


FLOW_ENDED = frozenset({FlowState.FINISHED.value, FlowState.HALTED.value})

FLOW_WAITING_FOR = {
    FlowState.WAITING_FOR_WINDOW.value: "window", FlowState.WAITING_FOR_QUOTA.value: "quota",
    FlowState.WAITING_FOR_BASE.value: "base", FlowState.WAITING_FOR_MERGE.value: "merge",
    FlowState.WAITING_FOR_HUMAN.value: "human", FlowState.IDLE.value: "idle",
}
"""§6: what a flow waits for (feed FlowSummary.waiting_for) by its state; any other state waits for nothing."""


class FlowHalt(_Str):
    """Why a flow ended before its queue did (§2.1, §2.2, §4.3)."""
    SIGNAL = "signal"                    # flow stop, TERM / HUP — after the running item
    ENGINE_ERROR = "engine-error"        # R8 (the engine's files changed) or an uncaught exception
    QUOTA = "quota"                      # the reset is unknown or more than FLOW_QUOTA_WAIT_MAX_S away (1.5.13 D; its
                                         # time is recorded)
    BASE_RED = "base-red"                # red for FLOW_WAIT_MAX_S, or not readable
    BACKPRESSURE = "backpressure"        # open engine pull requests at the cap for FLOW_WAIT_MAX_S
    HUMAN_QUEUE = "human-queue"          # unanswered stops at the cap for FLOW_WAIT_MAX_S
    IDLE_WAIT = "idle-wait"              # 1.4.3: nothing to start but skips that pass on their own (FLOW_SKIP_PASSES)
                                         # for FLOW_WAIT_MAX_S — a lock or a time that never passed
    BUDGET = "budget"                   # spent + the next item's absolute cap > --max-usd (never started over it)
    FAILURE_STREAK = "failure-streak"    # FLOW_FAILURE_STREAK engine-caused stops / failures in a row
    BOUNDARY = "boundary"                # canary / srt / self check (as a sprint)
    OTHER_HOST = "other-host"            # another machine's run marker has not ended (--take-over)
    MARKER_UNWRITABLE = "marker-unwritable"
    INFRA_STOP = "infra-stop"            # 1.5.7 E P8: an outside transient failure (TransientKind) — GitHub, srt, the
                                         # git remote — the supervisor did not catch: flow run again once it answers


class FlowFinish(_Str):
    """How a flow ended on its own (`finished:<this>`, §2.1)."""
    MAX_ISSUES = "max-issues"
    DRAINED = "drained"                  # idle for --idle-exit


class FlowSkip(_Str):
    """§1.2: why a Ready Issue stays in the queue without being started (flowqueue)."""
    EXCLUDED_KIND = "excluded-kind"      # type:docs / type:chore, a tracker (guild:sprint, guild:flow), a lone child,
                                         # a goal proposal (guild:proposal, G1)
    IN_SPRINT = "in-sprint"              # a member of an open sprint tracker
    TAKEN = "taken"                      # an open PR closes it / gld/N on the remote without records here / guild:done
    NEEDS_HUMAN = "needs-human"          # this machine's state stopped needs_human (or the guild:needs-human label)
    ATTENDED_RUN = "attended-run"        # a human's own `/gld dev` (state.mode attended)
    ENGINE_BUSY = "engine-busy"          # another engine of this repository runs (one Issue at a time, FL-9)
    DEP_UNMERGED = "dep-unmerged"        # a `Depends on:` Issue not merged yet — no stacking (FL-3)
    DEP_PR_OPEN = "dep-pr-open"          # 1.5.7 D (H6): every unmerged `Depends on:` Issue has an open pull request
                                         # that closes it — its merge may come; any one without → dep-unmerged
    UNSUPPORTED_EPIC = "unsupported-epic"
    RETRY_AFTER = "retry-after"          # an epic waiting / a quota stop before its reset
    SHARE_FULL = "share-full"            # 1.5.0 item 2 (features.maintenance): a dependency maintenance Issue while
                                         # the recent starts hold its share already — looked at again next boundary
    MAINTENANCE_OFF = "maintenance-off"  # 1.5.0 M2b-D1: a maintenance Issue the collector made (`file --once`) while
                                         # features.maintenance is off — the flow does not start it (a person's dev does)
    PREREQUISITE_WAIT = "prerequisite-wait"  # 1.5.7 P5: stopped prerequisite-wait and a prerequisite is still open — once
                                         # none is, the item goes on (the engine looks and starts analyze again)


FLOW_SKIP_PASSES = {
    FlowSkip.EXCLUDED_KIND.value: False,     # a person changes the labels (or never)
    FlowSkip.IN_SPRINT.value: False,         # the sprint's item — its own run takes it
    FlowSkip.TAKEN.value: False,             # a pull request / a branch / guild:done — a person tidies it up
    FlowSkip.NEEDS_HUMAN.value: False,       # a person's answer (the human-wait cap is a wait of its own)
    FlowSkip.ATTENDED_RUN.value: False,      # a person's own `/gld dev`
    FlowSkip.ENGINE_BUSY.value: True,        # the other engine's run ends — nobody has to act (FL-9)
    FlowSkip.DEP_UNMERGED.value: False,      # nobody is merging the dependency yet (no stacking, FL-3)
    FlowSkip.DEP_PR_OPEN.value: True,        # 1.5.7 D (H6, decided 12-23): its pull request is open — the merge may come
                                             # (this flow's own or a person's); the wait cap ends a merge that does not
    FlowSkip.UNSUPPORTED_EPIC.value: False,  # a person turns features.epics on
    FlowSkip.RETRY_AFTER.value: True,        # its `until` passes — the clock alone
    FlowSkip.SHARE_FULL.value: False,        # 1.5.0 item 2: another new start frees the share — never the clock
    FlowSkip.MAINTENANCE_OFF.value: False,   # 1.5.0 M2b-D1: a person turns the switch on (or runs the Issue)
    FlowSkip.PREREQUISITE_WAIT.value: False,  # 1.5.7 P5: like dep-unmerged — a merge nobody may be making; the next
                                              # boundary (or the next flow run) looks again
}
"""1.4.3 (word_app flow run 2, 12-11: #2235 / #2239 engine-busy for an hour → finished:drained while a K6 engine ran):
does the skip pass on its own — the engine or the clock, nobody acting (True: 'not now', the flow waits as idle, at most
FLOW_WAIT_MAX_S → halted:idle-wait) — or does it take a person's act or another run's (False: 'not for this flow', an
empty queue of these alone is drained after --idle-exit; the next `flow run` sees them again). Every FlowSkip value."""


class FlowRank(_Str):
    """§1.3: the order of the queue (then the Issue number, ascending)."""
    CONTINUE = "continue"                # this flow's own interrupted item (a crash, a quota reset passed)
    ANSWERED = "answered"                # a stop answered through the flow inbox (§4.2)
    SECURITY = "security"                # 1.5.0 item 2 (features.maintenance): a high / critical security alert's
                                         # maintenance Issue — before every new start, outside the share
    TRIAGE_P1 = "triage-p1"
    TRIAGE_P2 = "triage-p2"
    TRIAGE_P3 = "triage-p3"
    READY = "ready"


class MaintKind(_Str):
    """1.5.0 item 2 (v150/2-maintenance-slot-design.md §1): the kind of a maintenance Issue — the `kind=` of its first
    body line (defaults.MAINT_MARKER)."""
    SECURITY = "security"                # one per package with a high / critical alert that has a fixed version
                                         # (type:bug, guild:ready) — the flow's SECURITY rank
    DEPS = "deps"                        # the repository's one rolling bundle of patch / minor updates (type:feature,
                                         # guild:ready) — the flow's share
    HUMAN = "human"                      # the one rolling list for a person: majors, ecosystems the sandbox cannot
                                         # reach, alerts without a fix (no guild:ready — a person adds it)


class MaintRow(_Str):
    """1.5.0 item 2 (§1, §1.2): where one package's update goes (maintenance.classify)."""
    SECURITY = "security"                # a high / critical alert with a fixed version, the ecosystem reachable
    DEPS = "deps"                        # a patch / minor update (a low / moderate alert's fix too)
    MAJOR = "major"                      # a major update — a person's (major-dependency-upgrade is hard-to-revert)
    OUTSIDE = "outside"                  # the ecosystem's registry is not in registry_hosts / allow_hosts
    NO_FIX = "no-fix"                    # a high / critical alert without a fixed version
    UNPARSED = "unparsed"                # the versions could not be read (a grouped title, a non-semver tag)


class FlowAction(_Str):
    """§1.3: what the flow does with a queue item (flow.json `queue.items[].action` and `items[].action`). 1.5.6 E15:
    there is no `evolve` — F1-11's checkpoint evolve is a log line and its own files, never an item (items are keyed
    by Issue number)."""
    DEV = "dev"                          # a new start (`engine.py dev`) — the maintenance share counts these
    CONTINUE = "continue"                # an engine state of this Issue exists: resume it
    ANSWER = "answer"                    # a stop answered through the flow inbox (§4.2): resume with the answer


class FlowEvent(_Str):
    """`event` of a flow's log (flow/log.jsonl, schema flow-log-line). The member events are MemberRunner's (the
    sprint's names)."""
    FLOW_START = "flow-start"
    BASE_CHECK = "base-check"
    QUEUE = "queue"
    MEMBER_START = "member-start"
    MEMBER_END = "member-end"
    MEMBER_BLOCKED = "member-blocked"
    WAIT = "wait"
    BACKPRESSURE = "backpressure"        # M2: the open engine pull requests counted at an item start / a wait
    CHECKPOINT = "checkpoint"
    ANSWER = "answer"
    EVOLVE = "evolve"                    # F1-11: the unattended checkpoint's evolve item
    MAINTENANCE = "maintenance"          # 1.5.0 item 2 (features.maintenance): the flow start's / a checkpoint's
                                         # `engine.py maintenance file`
    AFTERCARE = "aftercare"              # 1.5.6 G7 (features.flow-aftercare): a tick after the pull requests that did
                                         # something (aftercare.tick — merged, closed, labels, notified, errors)
    TRIAGE = "triage"                    # 1.5.7 E (features.triage-auto): an automatic triage meeting `flow-item` after
                                         # an item that made new follow-up Issues (memberrun.Supervisor.hold_triage)
    HALT = "halt"
    FLOW_END = "flow-end"
    WARNING = "warning"


class AftercareKind(_Str):
    """1.5.6 G7 (v156/flow-aftercare-design.md §5): what one notification of the flow's after-the-PR work says — one line
    of the flow tracker's aftercare comment and of the desktop notification (aftercare.tick)."""
    MERGED = "merged"                    # the flow's pull request was merged (with what was done to its Issue)
    CHANGES_REQUESTED = "changes-requested"   # a new review asks for changes
    REVIEW_COMMENT = "review-comment"    # new review comments, inline comments or conversation comments (collaborators)
    CI_FAILED = "ci-failed"              # a check run or a commit status of the head failed
    HUMAN_WAIT = "human-wait"            # one of the flow's items stopped needs_human
    WRITE_FAILED = "write-failed"        # closing the Issue or cleaning its labels failed AFTERCARE_WRITE_TRIES times
    WORKTREE_KEPT = "worktree-kept"      # 1.5.9 W (features.worktree-cleanup): the ended PR's Issue worktree has commits
                                         # GitHub does not have — kept, a person looks (worktrees.UNPUSHED)
    LONG_PREREQUISITE_WAIT = "long-prerequisite-wait"   # 1.5.13 D (X7): one of the flow's items parked prerequisite-wait
                                         # for PREREQUISITE_WAIT_NOTICE_S or more — once a wait, nothing expired


class AftercareAction(_Str):
    """1.5.6 G7 (§3): what the flow did to the Issue of one of its pull requests once the pull request ended."""
    CLOSED = "closed"                    # merged, GitHub left the Issue open: the flow closed it (completed)
    GITHUB_CLOSED = "github-closed"      # merged, the Issue was closed already (GitHub's closing line, or a person)
    REOPENED_LEFT = "reopened-left"      # merged, the Issue is open with state_reason reopened — a person's: untouched
    NOT_GUILD_PR = "not-guild-pr"        # merged, but its head is not this repository's gld/<N> of the item's Issue
    CLOSE_FAILED = "close-failed"        # merged, GitHub left it open and the close failed AFTERCARE_WRITE_TRIES times
    CLOSED_UNMERGED = "closed-unmerged"  # the pull request was closed without a merge: nothing is written


class WorktreeAction(_Str):
    """1.5.9 W (features.worktree-cleanup): what worktrees.remove did with one Issue worktree `.gld-<repo>-<N>`."""
    REMOVED = "removed"                  # the folder and git's registration of it are gone (never the branch)
    KEPT = "kept"                        # a safeguard kept it (WorktreeWhy)
    GONE = "gone"                        # there was no worktree (a registration without its folder is pruned)
    WOULD = "would-remove"               # the dry run: every safeguard passed, nothing was removed


class WorktreeWhy(_Str):
    """1.5.9 W: why worktrees.remove kept an Issue worktree (the safeguards of worktrees.py, in the order checked)."""
    NO_CHECKOUT = "no-checkout"          # neither the records nor the caller name a main checkout that is there
    NOT_ENGINE = "not-engine-worktree"   # not exactly paths.issue_worktree, not registered, a link, its gitfile elsewhere
    LOCKED = "locked"                    # `git worktree lock` — a person's word
    OTHER_BRANCH = "other-branch"        # not on gld/<N> (another branch or detached)
    RUNNING = "running"                  # a live engine holds the Issue lock
    DIRTY = "dirty"                      # a tracked change or an untracked file (an ignored file is no change)
    UNPUSHED = "unpushed"                # HEAD has commits GitHub does not have (not the PR's head, not the last push,
                                         # no remote-tracking ref reaches it)
    GIT_FAILED = "git-failed"            # git could not say (or refused the removal)
    GIT_FAILED_GIVEN_UP = "git-failed-given-up"   # the flow: git-failed AFTERCARE_WRITE_TRIES ticks in a row
    NOT_GUILD_PR = "not-guild-pr"        # the flow: the merged PR is not the Issue's Guild PR (aftercare)
    NOT_THE_ISSUES_PR = "not-the-issues-pr"       # the Issue's records name another pull request
    WAITING = "waiting"                  # records worktrees' `stale`: the Issue's run stopped and waits (state.json
                                         # `stop`) — a resume runs in this worktree; never offered for its age alone
    NO_PR = "no-pr"                      # 1.5.9 E: an evolve run that has not opened its PR (no pr.json) — it is
                                         # running or resumes in this worktree; never removed


WORKTREE_RETRY = frozenset({WorktreeWhy.RUNNING.value, WorktreeWhy.GIT_FAILED.value})
"""1.5.9 W: kept for a reason that may pass by itself — the flow looks again at its next tick (git-failed at most
AFTERCARE_WRITE_TRIES times); every other reason is a person's to look at."""


class TuneKind(_Str):
    """1.5.0 item 1 (v150/1-retro-tune-design.md §3): `kind` of a line of the flow's tune ledger (flow/tune.jsonl, schema
    flow-tune-line)."""
    APPLIED = "applied"                  # a checkpoint changed one cap by one step
    EVALUATED = "evaluated"              # the next checkpoint measured it (TuneVerdict)
    REVERTED = "reverted"                # taken back — by the engine (worse) or a person (flow tune revert / reset)
    FROZEN = "frozen"                    # taken back twice, or a person's word — not changed until unfrozen
    UNFROZEN = "unfrozen"
    SUGGESTED = "suggested"              # farther from the default than a small adjustment goes — only said
    PINNED = "pinned"                    # a person's flag of `flow run` replaced the value the ledger held


class TuneVerdict(_Str):
    """What the checkpoint after an adjustment says of it (§3)."""
    KEPT = "kept"                        # its metric went the way it should
    WORSE = "worse"                      # worse by more than the rule's ratio, or the flow halted → taken back
    INCONCLUSIVE = "inconclusive"        # neither, or not measurable — it stays
