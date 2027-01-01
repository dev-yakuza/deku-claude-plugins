"""Plugin defaults — layer 1 of §7.9 and the provisional numbers of §5.1/§7.4/§7.9/§7.10.

Stage 1 ignores role-file frontmatter (I4) and does not let anyone change model or
effort (§9.2), so these values are what every session gets. Numbers marked
"provisional" are the design's 잠정값; the ones that must be derived from data (I13,
Q7) are `None` until U6 computes them and reports.
"""

import json
import os
import re

from . import codes

FORMAT = 1
"""`format` of every engine file written by this plugin version (§4.3)."""

ENGINE_STAGE = 4
"""Stage-2 scope D21 / stage-3 scope E36 / stage-4 scope H23: the engine stage the CLI runs with
(statemachine.stop_status, procedure grammar, allowed-answer table, the stage-3 templates / catalog / ops,
the stage-4 sprint / init / base-check commands and member start input). Flipped to 2 by the stage-2 merge
(Q6), to 3 by the stage-3 integration (Q4) and to 4 by the stage-4 integration (VZ); setting it back gives
the earlier engine. Tests pass `stage=` explicitly and keep every stage."""

# §7.9 role start defaults (layer 2 table, used as layer 1 in stage 1 — I4): 1.2.0 R2 — each role's profile
# (data/roles/profiles/<role>.md, roles.model_effort_table / Profile.choice). A step with `checks` looks up
# "<role>/review", any other "<role>/<step id>", then "<role>"; the stage-3 roles and rows have `from_stage` 3.

# §7.8 allow-list initial value: Fable and effort `max` are off unless the repo opens them.
ALLOWED_MODELS = ("opus", "sonnet", "haiku")
ALLOWED_EFFORTS = ("low", "medium", "high", "xhigh")

# Stage 3 (E26) retry raise: the rungs in order. A rung outside the repository's allow-list
# (repo-config allowed_models / allowed_efforts, default ALLOWED_*) is not on the ladder.
# These are also the only names repo-config accepts (E29).
EFFORT_LADDER = ("low", "medium", "high", "xhigh", "max")
MODEL_LADDER = ("haiku", "sonnet", "opus", "fable")
RAISE_EFFORT_AT = 2                # returns(X) ≥ this → effort + 1
RAISE_MODEL_AT = 3                 # returns(X) ≥ this → model + 1 too; never more than these two rungs

# I4 / F2 — `--tools` sets per role class (Claude Code 2.1.323 has no Grep/Glob tools): the class's boundary — the
# render template and its canary, and render's check of a session's tools. 1.2.0 R2: a role session's own tools are
# its profile's (`tools`, never outside this set).
TOOLS = {
    codes.RoleClass.WORK.value: ("Bash", "Read", "Edit", "Write"),
    codes.RoleClass.JUDGE.value: ("Read", "Write"),
}
# 1.2.0 R4b (features.code-mode, plan-4-5 §3.1): the boundary of a class is (TOOLS[class], code mode). Code mode widens
# the JUDGE class by these tools and nothing else — and only as a whole: the code-query gate after the commit gate
# (gates/gate_query.py: one plain `gldq …` command, every other Bash call denied), the permission `Bash(gldq *)` and
# never a bare `Bash` allow, gldq on the session PATH — one template of its own (render.template(code_mode=True)), so
# its own hash and canary key. A work role has Bash already (no code mode); the leader is no code-mode session.
CODE_MODE_TOOLS = {codes.RoleClass.JUDGE.value: ("Bash",)}
CODE_QUERY_TOOL = "code-query"
"""The word a role profile's `tools` (data/roles/profiles) names code mode with: a judge role with it gets
CODE_MODE_TOOLS when the repository's features.code-mode is in effect (roles.session_tools), and nothing without."""

# §5.1 / §6.2 / §7.4 counters and limits.
OUTPUT_FORMAT_RETRIES = 1          # one rerun with the error, then a stop
INFRA_WAIT_MAX_S = 4 * 3600        # quota reset within 4 h → wait (§5.1)
PLAN_GATE_RERUN_TARGET = "analyze"  # D3: the only plan-gate rerun target (start procedure step id)
REPLAN_TARGET = "plan"             # D8: replan = back_to this step (the plan-gate check step)
LEADER_FORMAT_RETRIES = {"plan-gate": 2, "default": 1}
"""D12: re-calls of the SAME leader situation after a rejected answer (error attached), then
needs_human with `leader_failed`. Keys: a situation (StopReason value) or "default"."""


def leader_format_retries(situation):
    """D12: how many times a rejected leader answer is sent back for `situation`."""
    return LEADER_FORMAT_RETRIES.get(situation, LEADER_FORMAT_RETRIES["default"])


# Stage 2 leader inputs (V3, scope O3): free-text fields copied into leader-input.json are cut
# at this many characters with LEADER_TRUNCATION_MARK appended (provisional, measured later).
LEADER_INPUT_TEXT_MAX = 4000
LEADER_INPUT_TRUNCATION_MARK = "…[truncated by the engine]"

# Stage 2 markers (D18). The engine only checks that the decision block EXISTS in the Issue
# body or a collaborator comment (its content is for the leader).
PLAN_DECISION_MARKER = "<!-- guild:plan-decision -->"
CLOSED_AS_DECIDED_MARKER = "<!-- guild:closed-as-decided -->"
RUN_TIMEOUT_MIN = 30               # provisional default per named command (§7.10)

# Stage 3 limits (provisional, scope O6).
OPEN_FINDING_LINE_WINDOW = 10      # 1.2.0 L8: a later attempt's finding this many lines from an earlier one is that one
PR_SUMMARY_LINES_MAX = 3           # the done-gate `summary` lines at the top of a stage-4 PR body (R2 6단계)
FOLLOWUP_CANDIDATES_MAX = 30       # E19: duplicate candidates shown to the done-gate leader
REPRO_RED_RUNS = 2                 # review-q0 D10: the overlay tree must be red this many times in a row
REPRO_EVIDENCE_LOG_LINES = 200     # E8: in:repro-evidence.md carries this many last lines of the red log

# Readiness E4 (#1910): a bug Issue keeps its red reproduction.
BUG_LABELS = ("bug", "type:bug", "type: bug", "type/bug", "kind:bug", "kind/bug")
"""Issue labels (compared lower-case, trimmed) that make an Issue a bug Issue (history.is_bug_label)."""
BUG_GUARD_MODES = (codes.RunMode.ATTENDED.value, codes.RunMode.UNATTENDED.value)
"""The run modes in which E4 rules 1 and 2 hold. Both: the leader answers inside the engine in attended mode
too (commands/engine/dev.md "Stage 2"), so a human being around does not see the decision before it runs."""
NOT_REPRODUCED_FILE = "not-reproduced.md"   # <records>/…/<N>/ — the facts of the not-reproduced stop
HISTORY_RELATED_FILES_MAX = 40     # related files of a not-reproduced stop (history.related_files)
HISTORY_COMMITS_MAX = 30           # commits listed per question (not-reproduced, in:git-history.md)
HISTORY_COMMIT_FILES_MAX = 8       # files shown per listed commit
HISTORY_SEARCH_TOKENS_MAX = 8      # in:git-history.md: code tokens of the Issue searched
HISTORY_SEARCH_HITS_MAX = 10       # … `git grep` hits shown per token
HISTORY_TEST_LINES_MAX = 12        # not-reproduced: test declaration lines shown per reproduction file

# Stage 3 irreversible changes (E22–E24): the category's level unless the settings say otherwise.
IRREVERSIBLE_DEFAULT_LEVEL = {
    codes.IrreversibleCategory.EXTERNAL_SIDE_EFFECT.value: codes.IrreversibleLevel.HUMAN_DECISION.value,
    codes.IrreversibleCategory.HARD_TO_REVERT.value: codes.IrreversibleLevel.NOTIFY.value,
    codes.IrreversibleCategory.HUMAN_EXECUTED.value: codes.IrreversibleLevel.NOTIFY.value,
}
IRREVERSIBLE_LEVEL_ORDER = (codes.IrreversibleLevel.PROCEED.value, codes.IrreversibleLevel.NOTIFY.value,
                            codes.IrreversibleLevel.HUMAN_DECISION.value)
"""Weakest first: a configured level before the default one is a LOWERED level (E24)."""

# Stage 3 follow-up Issues (E19–E21).
FOLLOWUPS_DRY_RUN_DEFAULT = False  # repo-config `followups_dry_run` (user decision A4): absent = really create
FOLLOWUP_LABEL_NAME = "followup"   # written as LABEL_PREFIX + name; candidates also carry the stable prefix + name
SECURITY_LABEL_NAME = "security"
IRREVERSIBLE_LABEL_NAME = "irreversible"
FOLLOWUP_MARKER = "<!-- guild:followup origin={issue} key={key} -->"
DEFERRED_REQUIREMENT_KIND = "deferred-requirement"   # E30: the follow-up of the deferred rows (not a discovery)
REVIEW_FINDING_KIND = "review-finding"   # 1.2.0 L8: the follow-up of an open review finding (not a discovery)
LIMIT_SPLIT_KIND = "limit-split"         # 1.2.0 L2: the follow-up of the steps a limit-reached `split` held back
FOLLOWUP_TYPE_LABELS = {
    codes.DiscoveryKind.BUG.value: "type:bug",
    codes.DiscoveryKind.SECURITY.value: "type:bug",
    codes.DiscoveryKind.DEBT.value: "type:refactor",
    codes.DiscoveryKind.TEST_GAP.value: "type:refactor",
    codes.DiscoveryKind.DOC.value: "type:docs",
    DEFERRED_REQUIREMENT_KIND: "type:feature",
    REVIEW_FINDING_KIND: "type:bug",            # 1.2.0 L8: a major review finding left for later is a defect
    LIMIT_SPLIT_KIND: "type:feature",           # 1.2.0 L2
}
"""Put on a follow-up Issue only when the repository already has that label."""
FOLLOWUP_LEADER_SOURCES = ("D", "O")
"""1.2.0 TS1: the numbered sources of a follow-up key `<source>:<8 hex>` (github.followup_key) — D<n> a discovery,
O<n> an open review finding: a leader's disposition, what the `followups` cap counts (statemachine.round_counts)."""
FOLLOWUP_ENGINE_SOURCES = {"deferred": DEFERRED_REQUIREMENT_KIND, "split": LIMIT_SPLIT_KIND}
"""1.2.0 TS1: the engine's own follow-up sources → the follow-up's kind — the deferred rows (E30) and the steps a
limit-reached `split` held back (L2); no cap counts them. With FOLLOWUP_LEADER_SOURCES the ONE list of key sources:
github's key check, the triage queue's marker, the cap counts and the PR body's follow-up lines read it."""
FOLLOWUP_KEY_PATTERN = ("(?:" + "|".join([f"{s}[1-9][0-9]*" for s in FOLLOWUP_LEADER_SOURCES]
                                         + list(FOLLOWUP_ENGINE_SOURCES)) + "):[0-9a-f]{8}")
"""A follow-up key as a regular expression (no anchors, no groups)."""
TRIAGE_LABEL_NAME = "triage"            # 1.2.0 TR1: LABEL_PREFIX + name = an engine follow-up waits for the triage
                                        # meeting (put on by create-followups while features.triage is on)
PROPOSAL_LABEL_NAME = "proposal"        # 1.4.0 G1: LABEL_PREFIX + name = work the engine proposed (evolve issues); no
                                        # engine run starts it — a person adopts it by taking the label off
WATCH_LABEL_NAME = "watch"              # 1.4.0 G1 W6: LABEL_PREFIX + name = a repeated problem of the repository's
                                        # environment watch found (engine.py watch file-issue, features.watch-issues)
HEALTH_LABEL_NAME = "health"            # 1.4.0 merge 1: LABEL_PREFIX + name = a behaviour-preserving refactor / safety
                                        # net of one file the engine proposed (evolve issues' guild:health row, H1); a
                                        # leader may start it (H-7) — not the guild:proposal start refusal
HEALTH_WORK_KIND = "refactor"           # 1.4.0 merge 1 (coordinator decision of 12-09): the work kind of an
                                        # evolve `issue` proposal of one file's health (H1) — no goal, a `path`; made
                                        # only through a guild:health row of data/evolve/issues.json (evolveissues)
NEXT_SPRINT_LABEL_NAME = "next-sprint"  # 1.2.0 TR1: the meeting's `next-sprint` — sprint plan's first candidates
BACKLOG_LABEL_NAME = "backlog"          # 1.2.0 TR1: the meeting's `backlog`
# 1.2.0 TR2–TR4: the triage meeting (readiness/v110/triage.md §2.4–§2.9). Provisional numbers.
TRIAGE_CANDIDATES_MAX = 20         # follow-ups one meeting takes (oldest first); the rest wait for the next one
TRIAGE_FOLLOWUPS_OPEN_MAX = 100    # open guild:followup Issues shown as duplicate clues (done-gate shows 30)
TRIAGE_SEARCH_HITS_MAX = 5         # `gh search issues` hits per candidate
TRIAGE_SEARCH_WORDS = 3            # title words searched (all of them) per candidate
TRIAGE_TITLE_WORDS_MAX = 5         # title words compared between two candidates
TRIAGE_SHARED_WORDS_MIN = 2        # shared title words that make a "pair to look at"
TRIAGE_BODY_MAX = 3000             # characters of a candidate's body in the meeting input
TRIAGE_LOCK_WAIT_S = 600           # records/<o>/<r>/triage.lock: wait this long, then the meeting is not held
TRIAGE_MEETING_MAX_USD = 3.0       # a meeting stops (fails, the queue stays) before a session once it spent this
                                   # 1.5.7 D (H14, decided 12-23): the default of the settings' triage_meeting_max_usd
TRIAGE_MEETING_MAX_USD_CEILING = 30.0   # 1.5.7 D: the most the settings may set (schema `maximum`) — a typo is no $300 meeting
TRIAGE_OPINION_BUDGET_KEY = "triage-opinion"
TRIAGE_INPUT_FILE = "triage-input.json"   # the one in/ file every meeting session reads
TRIAGE_SEATS = ("product-owner", "tech-lead", "qa")   # the opinion seats (QT2); "security" joins for a security follow-up
TRIAGE_SECURITY_SEAT = "security"
TRIAGE_SEAT_MODEL_EFFORT = ("sonnet", "medium")       # an opinion seat; the leader decides on its profile's model
TRIAGE_LEADER_FORMAT_TRIES = 2     # leader answers the engine refuses this many times → the meeting fails (the queue stays)
TRIAGE_SESSION_WALL_CLOCK_S = 1800 # one meeting session (a judge reading one input file)
FOLLOWUPS_DRY_RUN_FILE = "followups-dry-run.jsonl"   # <records>/…/<N>/ — what a dry run would have written
SECURITY_FINDINGS_FILE = "security-findings.md"      # <records>/…/<N>/ — public repositories (E21)
# 1.2.0 L2: the count caps (leader calls, the gates' reruns, catalog adds, defer, follow-ups, developer resumes,
# attempts per step, the leader's on-fail and soft-budget reruns) are rows of data/policy/limits.json, the table of
# policy.limits — no code constant holds one (target-design R9). Steps and apps ask policy.limits.value; a base,
# infra or core module may not import policy (tests/test_contracts.py PolicyLayer), so it reads the same rows here.
LIMITS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "policy",
                           "limits.json")
_LIMITS = []


def cap(name):
    """The count cap `name` of data/policy/limits.json (its flat `value`; policy.limits.value gives the same number)
    — for the modules below the policy layer. A cap that is not a count, or differs by run mode, is a ValueError
    (fail-closed: a typo must not drop a cap); the budgets are policy.limits'."""
    if not _LIMITS:
        with open(LIMITS_FILE, encoding="utf-8") as fh:
            _LIMITS.append(json.load(fh)["limits"])
    row = _LIMITS[0].get(name)
    if row is None or row.get("unit") != "count" or "value" not in row:
        raise ValueError(f"{name!r} is not a count cap of {LIMITS_FILE}")
    lower = _LIMIT_OVERLAY.get(name)
    return row["value"] if lower is None else min(row["value"], lower)


_LIMIT_OVERLAY = {}
"""1.4.0 P7: the caps the repository's `limit:<name>` contract overrides lower for the Issue this process runs —
{name: count, or {run mode: USD} for the soft budget}. The driver sets it once the overrides are read (start, resume)
and empties it when the run ends; empty (the switch off, no entry): every cap is the table's."""
LIMIT_OVERLAY_DENIED = ("absolute-budget",)
"""Never lowered by a repository (the absolute line of cost, design §1.1 / INV-2)."""


def set_limit_overlay(values):
    """Replace the overlay with `values` (see _LIMIT_OVERLAY) — a cap the table lacks, the absolute budget, a count
    below 1 or not an integer, a USD cap that is not {every run mode: a number above 0} is a ValueError and the
    overlay stays empty (fail-closed). A value above the table's changes nothing: cap() / policy.limits.value take
    the lower of the two."""
    _LIMIT_OVERLAY.clear()
    cap("leader-calls")                                 # the table read once
    out = {}
    for name, v in (values or {}).items():
        row = _LIMITS[0].get(name)
        if row is None or name in LIMIT_OVERLAY_DENIED:
            raise ValueError(f"limit overlay: {name!r} is no cap a repository may lower")
        if row["unit"] == "count":
            if isinstance(v, bool) or not isinstance(v, int) or v < 1:
                raise ValueError(f"limit overlay: {name} {v!r} — an integer of at least 1")
        elif not (isinstance(v, dict) and set(v) == set(codes.RunMode.values()) and all(
                isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0 for x in v.values())):
            raise ValueError(f"limit overlay: {name} {v!r} — {{run mode: USD}} for every mode")
        out[name] = dict(v) if isinstance(v, dict) else v
    _LIMIT_OVERLAY.update(out)


def limit_overlay():
    """A copy of the overlay (see _LIMIT_OVERLAY)."""
    return {k: dict(v) if isinstance(v, dict) else v for k, v in _LIMIT_OVERLAY.items()}


def total_attempts_max(step_count):
    """The §7.4 absolute cap on attempts of one Issue (P3-Z, human decision): procedure steps × the `attempts-per-step`
    cap — reached → ABSOLUTE_LIMIT stop at once."""
    if isinstance(step_count, bool) or not isinstance(step_count, int) or step_count < 1:
        raise ValueError(f"bad step count {step_count!r}")
    return step_count * cap("attempts-per-step")

# §7.9 / §9.5 budgets — attended mode (Q10), corrected baseline.
SOFT_BUDGET_USD = {codes.RunMode.ATTENDED.value: 44.79, codes.RunMode.UNATTENDED.value: 18.44}
ABSOLUTE_BUDGET_USD = {codes.RunMode.ATTENDED.value: 89.57, codes.RunMode.UNATTENDED.value: 36.88}

# I13 session limits (human decision, P3-0): per role KIND — the role name without the "/phase" suffix — passed as
# `--max-budget-usd` (USD). 1.2.0 R2: a role's cap is its profile's `session_budget_usd` (roles.session_budget_table);
# here only the sessions of no role. FORMAT_REPAIR_BUDGET_KEY is the output-format repair session (haiku). A key
# missing from roles.session_budget_table gets no session (fail-closed: no default budget).
FORMAT_REPAIR_BUDGET_KEY = "format-repair"
# P4: the paid boundary canary (`engine.py canary`) — one cap per canary session (a batch of
# probes, haiku), and the deliberately tiny cap of the budget-end shape probe (it must hit
# the cap after its first turn so the CLI's budget-end result is recorded).
CANARY_BUDGET_KEY = "canary"
CANARY_BUDGET_PROBE_KEY = "canary-budget-probe"
OTHER_SESSION_BUDGET_USD = {
    FORMAT_REPAIR_BUDGET_KEY: 1.0,
    CANARY_BUDGET_KEY: 1.5,
    CANARY_BUDGET_PROBE_KEY: 0.0005,   # measured: haiku costs ~$0.00015 a turn (P4)
}
STAGE3_OTHER_SESSION_BUDGET_USD = dict(OTHER_SESSION_BUDGET_USD, **{
    TRIAGE_OPINION_BUDGET_KEY: 1.0,    # 1.2.0 TR3: one opinion seat of the triage meeting (triage.md §2.5)
})


def other_session_budget_table(stage):
    """The `--max-budget-usd` caps of the sessions of no role (format repair, canary, triage opinion) in a stage."""
    codes.check_stage(stage)
    return OTHER_SESSION_BUDGET_USD if stage < 3 else STAGE3_OTHER_SESSION_BUDGET_USD


CANARY_TOTAL_MAX_USD = 5.0          # `engine.py canary` stops before a session that could pass this
SESSION_PROVIDER = "anthropic"
"""1.2.0 M3: facts.session.provider — who served the session. Every session is the `claude` CLI today; the
field is the connection point for another provider (a local LLM) and lets a replay / the metrics tell them apart."""

# 1.3.0 L1 (v130/l1-local-llm-design.md §2.3, §4): the local model of the step-1 tasks (summaries and closed-value
# classifications shown beside the records — never a judgement, a GitHub write or a role instruction). The machine
# settings (<engine home>/llm.json) may change the model, the address (loopback only) and the numbers below; the
# model name lives here once (step 2 joins it with the role profiles' model field).
LOCAL_LLM_MODEL = "qwen4:35b-a3b-q4_K_M"
LOCAL_LLM_BASE_URL = "http://127.0.0.1:11434"          # Ollama; any other host than a loopback one is refused
LOCAL_LLM_NUM_CTX = 16384                              # R4: the context window asked for
LOCAL_LLM_NUM_CTX_MAX = 32768                          # … a larger setting is refused (131k swapped a 64 GB machine)
LOCAL_LLM_CONNECT_TIMEOUT_S = 2.0                      # R7: connecting
LOCAL_LLM_CALL_TIMEOUT_S = 120.0                       # R7: one call, loading included (measured 15–20 s)
LOCAL_LLM_BATCH_MAX_S = 90.0                           # R2: the heavy-run lock is held at most this long …
LOCAL_LLM_BATCH_MAX_CALLS = 6                          # … or for this many calls; the last one unloads the model
LOCAL_LLM_KEEP_ALIVE = "60s"                           # between the calls of one batch (the last: 0)
LOCAL_LLM_SEED = 1303                                  # temperature 0 and a fixed seed: a rerun gives the same answer
LOCAL_LLM_MIN_OLLAMA = "0.9.0"                         # `think` and a JSON-schema `format`; older is `off`
LOCAL_LLM_ENV = "GLD_LLM"                              # `GLD_LLM=off`: every command, the worker and the feed off
# 1.5.6 L2 A (v153/l2-local-llm-stage2-design.md §3.1–§3.6): the local model as the SERVER of a review session — the
# same `claude -p`, only ANTHROPIC_BASE_URL a loopback Ollama (localprovider). A replay variant (`provider:local`) and
# `llm setup --review` use it (stage A, the measurement); 1.5.11 R2: an engine run gives it the seats of
# LOCAL_RUN_STEPS first with features.local-test-cases (localseat — the review seats stay on Claude). The machine's
# <engine home>/llm.json `review` block may narrow the steps and change the numbers below — never widen the steps.
LOCAL_REVIEW_PROVIDER = "local"                        # RenderInput.provider / facts.session.provider of such a session
LOCAL_REVIEW_STEPS = ("review-tests", "review-design", "qa", "i18n-review", "ux-review", "data-review",
                      "infra-review")                  # the low-risk review seats (judge, Read / Write only, §2.4)
# 1.5.8 R3 (ops/v158-l-report.md §2 (a), §3 R3): the writer seats — a judge role of Read / Write whose result is a
# work result and whose answer is one document of the Issue's spec folder (the step's contract `writes`), checked by a
# script after it (test-cases: ac-coverage) and read again by a review (review-tests). The model, effort, window and
# limits below are theirs too; llm.json review.steps may name them (`llm setup --review --steps`). The table is
# data/llm/local-seats.json `writer` {step: {writes: the one file, check: the plugin check script that reads it after
# the step}} — read once here, fail-closed.
LOCAL_SEATS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "llm",
                                "local-seats.json")


def _local_writers():
    with open(LOCAL_SEATS_FILE, encoding="utf-8") as fh:
        got = json.load(fh)["writer"]
    if not isinstance(got, dict) or not got or any(
            not isinstance(k, str) or not isinstance(v, dict) or set(v) != {"writes", "check"}
            or not isinstance(v["writes"], str) or not v["writes"].startswith("docs/specs/{issue}/")
            or "*" in v["writes"] or ".." in v["writes"].split("/")
            or v["check"] not in codes.PluginCommand.values() for k, v in got.items()):
        raise ValueError(f"{LOCAL_SEATS_FILE}: writer must be {{step: {{writes: docs/specs/{{issue}}/<file>, check: "
                         "a plugin check}}")
    return got


LOCAL_WRITER_OUTPUTS = {k: v["writes"] for k, v in _local_writers().items()}
LOCAL_WRITER_CHECKS = {k: v["check"] for k, v in _local_writers().items()}
LOCAL_WRITER_STEPS = tuple(LOCAL_WRITER_OUTPUTS)
LOCAL_STEPS = LOCAL_REVIEW_STEPS + LOCAL_WRITER_STEPS  # every seat a local session may take (review.steps: some of)


def _local_run_steps():
    with open(LOCAL_SEATS_FILE, encoding="utf-8") as fh:
        got = json.load(fh).get("engine_run", [])
    if not isinstance(got, list) or len(set(got)) != len(got) or not set(got) <= set(LOCAL_WRITER_STEPS):
        raise ValueError(f"{LOCAL_SEATS_FILE}: engine_run must be some of the writer seats {list(LOCAL_WRITER_STEPS)}")
    return tuple(got)


# 1.5.11 R2 (ops/v1511-r-report.md; the user's decision of 12-30): the seats an ENGINE RUN gives the local model first
# — local-seats.json `engine_run`, some of the writer seats (today test-cases; the review seats failed their
# measurement). With features.local-test-cases on and llm.json review fit for it (localseat.plan) the step's session
# runs on the review model; any failure (localseat.verdict) → its trace undone and the Claude session of before, in the
# same attempt. Off, or not fit: the run of before.
LOCAL_RUN_STEPS = _local_run_steps()
LOCAL_RUN_NUM_CTX_RANGE = (57344, 73728)               # the review model's num_ctx "64k" (56k–72k): measured at 65536
                                                       # (v158r3 tc20: done 16/18, AC 94%, check 94%); 96k ran 55% in
                                                       # 20 minutes on the machine (cmp-tc20-on96-1511) — not used
LOCAL_RUN_WALL_CLOCK_S = 900                           # the local try's own cap (llm.json review.wall_clock_s may lower
                                                       # it): tc20 minutes median 4.55 · p90 11.11 · longest done 12.2
LOCAL_RUN_LOCK_WAIT_S = 0                              # the heavy-run lock is taken at once or Claude runs (never waited)
LOCAL_RUN_DIR = "local"                                # runs/<step>/<n>/local/ — a fallen-back local session's files
LOCAL_REVIEW_MODEL = "gld-review"                      # `ollama create gld-review -f Modelfile` (PARAMETER num_ctx)
LOCAL_REVIEW_EFFORT = "low"                            # §3.1 thinking runaway: a local session's only effort
LOCAL_REVIEW_NUM_CTX_MIN = 32768                       # /api/show num_ctx of the review model: below → refused …
LOCAL_REVIEW_NUM_CTX_MAX = 98304                       # … above → refused (131k swapped a 64 GB machine)
LOCAL_REVIEW_AUTH_TOKEN = "ollama"                     # ANTHROPIC_AUTH_TOKEN of a local session (Ollama ignores it)
LOCAL_REVIEW_CONFIG_DIR = ("llm", "claude-config")     # <engine home>/… — the CLI's config folder of a local session
LOCAL_REVIEW_WALL_CLOCK_S = 1200                       # §3.3: one local session at most
LOCAL_REVIEW_NO_OUTPUT_S = 300                         # … without a stream event (prompt processing ≈ 110 s at 60k)
LOCAL_REVIEW_LOCK_WAIT_S = 600                         # … waiting for the heavy-run lock at most
LOCAL_REVIEW_ISSUE_MAX_S = 2700                        # … local seconds per Issue (an engine run: localseat)
LOCAL_REVIEW_SIZE_RATIO = 0.6                          # §3.2 ineligible-size: estimated input > this × num_ctx
LOCAL_REVIEW_SIZE_RATIO_RANGE = (0.5, 0.8)             # 1.5.8 R1: llm.json review.size_ratio may be set within this
LOCAL_REVIEW_BYTES_PER_TOKEN = 3.2                     # … the estimate: input bytes / this …
LOCAL_REVIEW_CLI_TOKENS = 12000                        # … + the CLI's own share (its system prompt, tool definitions)
LOCAL_REVIEW_OVERFLOW_RATIO = 0.95                     # context-overflow: a turn's prompt tokens ≥ this × num_ctx
LOCAL_REVIEW_RUNAWAY_TOKENS = 8192                     # runaway: a turn's output tokens above this
LOCAL_WRITER_RUNAWAY_TOKENS = 16384                    # … of a writer seat: its Write turn carries the whole document
                                                       # (records: test-cases.md ≤ 23.9 KB ≈ 7.5k tokens, p95 14.8 KB)
# 1.5.8 R1 (v158-l-report.md §3): the local model's thinking — 87% of its output and 60–76% of the server's time in the
# 1.5.6–1.5.7 measurements. llm.json review.thinking "on" (default: the sessions of before) or "off"; off gives a
# local session one environment value (localprovider.session_env) and, 1.5.8 T, the relay below — the env alone never
# reached the model; the coordinator's smoke (`llm setup --review --thinking off`: its thinking tokens and the thinking
# blocks of its stream) tells whether it works.
LOCAL_REVIEW_THINKING = "on"
LOCAL_REVIEW_THINKINGS = ("on", "off")
LOCAL_REVIEW_THINKING_OFF_ENV = ("MAX_THINKING_TOKENS", "0")      # the CLI's budget — kept, but not the means (T)
LOCAL_REVIEW_THINKING_OFF_MAX = 200                    # a smoke with thinking off fails above this many thinking tokens
                                                       # (1.5.8 T: or with one thinking character in its stream)
# 1.5.8 T (ops/v158-t-report.md §1): the env above does not reach the model — CLI 2.1.352 sends no `thinking` field for
# a model it does not know (gld-review:latest: `unrecognized_model`), with or without MAX_THINKING_TOKENS=0 or
# CLAUDE_CODE_DISABLE_THINKING=1, and Ollama thinks when the field is absent. The means is the engine's loopback relay
# (localllm.ThinkingRelay): a local session with thinking off talks to it, it sets `thinking: {"type": "disabled"}` on
# every /v1/messages body (Ollama then thinks 0 characters) and passes the rest through unchanged.
LOCAL_REVIEW_THINKING_MEANS = "relay"                  # smoke.thinking_means: a thinking-off smoke of another is stale
LOCAL_REVIEW_THINKING_DISABLED = {"type": "disabled"}  # the field the relay sets (the Anthropic Messages API's own)
SESSION_WALL_CLOCK_S = {}          # role key → int
SESSION_NO_OUTPUT_S = None         # N minutes without a stream-json event, in seconds

# §7.6 / F1 / F2 — FC decision D (2026-11-28): no per-CLI-version list of the `system/init`
# fields (CLI_BUILTINS) any more — a role session's init is not compared. The launch flags
# (render.CLAUDE_FIXED_FLAGS: --setting-sources "", --strict-mcp-config, --permission-mode
# default, --tools) still keep the user's settings out.

# §6.2 — environment variables removed before any role session or run, by pattern
# (fnmatch, case-sensitive). The parent Claude session's own variables go too (F1 run.sh).
ENV_SCRUB_PATTERNS = (
    "GH_*", "GITHUB_*", "*TOKEN*", "ANTHROPIC_*", "AWS_*", "GOOGLE_*", "GCLOUD_*",
    "CLOUDSDK_*", "AZURE_*", "SSH_AUTH_SOCK", "GIT_ASKPASS", "SSH_ASKPASS",
    "CLAUDECODE", "CLAUDE_CODE_*", "CLAUDE_PID", "CLAUDE_EFFORT",
)
# Set on every role session (§6.2). CLAUDE_CONFIG_DIR passes through for the CLI's own
# login; SCRUB removes it from the role's Bash children (F1).
ENV_SESSION_SET = {
    "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "1",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    # P5 real run: the repository's own git hooks (lefthook: flutter analyze/test, mktemp -t)
    # cannot run inside a role sandbox, so a role's `git commit` failed and the developer
    # (rightly) refused --no-verify. Verification is the engine's `run` steps + verify-gate;
    # the 0.98.7 gate still runs as the Claude PreToolUse hook (S9), not as a git hook.
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "core.hooksPath",
    "GIT_CONFIG_VALUE_0": "/dev/null",
}
ENV_KEEP_EVEN_IF_MATCHED = ("CLAUDE_CONFIG_DIR",)

# §7.12 S9 — auxiliary permission denies (0.102 deny list).
AUX_BASH_DENY = ("Bash(git commit*--no-verify*)", "Bash(git commit*-n*)", "Bash(git -c *)")

# §7.12 S1 — fixed sandbox values.
SANDBOX_FIXED = {
    "enabled": True,
    "allowUnsandboxedCommands": False,
    "autoAllowBashIfSandboxed": False,
    "excludedCommands": [],
}

# §7.6 secret list (home-relative). `{claude_config_dir}` is the CLI's config dir.
HOME_SECRETS = (
    ".ssh", ".aws", ".azure", ".config/gcloud", ".config/gh", ".npmrc", ".netrc",
    ".git-credentials", ".docker/config.json", ".kube", "Library/Keychains",
)
# §7.6 read-allowed even though under $HOME (never put on the deny list).
HOME_READ_ALLOWED = (".gitconfig", ".config/git")

# §7.10 default repository secret paths (init puts these in; a human edits them).
# Root and `**/` forms both: the glob dialect has no implicit basename match (§4-29), and the
# root form is kept for renderers whose `**/` may not reach the top level.
REPO_SECRET_DEFAULTS = (".env*", "*.pem", "*.p12", "*.key", "**/.env*", "**/*.pem", "**/*.p12", "**/*.key")

# What makes a check weaker, in a file's added text or a command — evolve's INV2 words (evolvesig.WEAKENING) and the
# check of a repository contract override's text (1.4.0 P1, overrides.text_problems). (regex, what) rows.
WEAKENING_PATTERNS = (
    (r"--no-verify", "the hooks skipped (--no-verify)"),
    (r"\|\|\s*(?:true|:)(?:\s|;|$)|\|\|\s*exit\s+0\b", "a failure that cannot fail (|| true)"),
    (r"(?i)continue-on-error:\s*true", "a CI step whose failure is ignored (continue-on-error)"),
    (r"\bignore_for_file\b|//\s*ignore:|#\s*noqa\b|#\s*type:\s*ignore\b|eslint-disable|@ts-(?:ignore|nocheck|expect-error)\b",
     "a lint silenced in the source"),
    (r"@Skip\b|\bskip\s*:\s*(?:true\b|['\"])|\.skip\s*\(|\bx(?:it|describe|test)\s*\(|pytest\.mark\.(?:skip|xfail)|"
     r"unittest\.skip", "a skipped test"),
    (r"\.only\s*\(|\b(?:fit|fdescribe)\s*\(|\bsolo\s*:\s*true\b", "a focused test (the others do not run)"),
)

# §7.6 control files (plugin-fixed). `{issue}` is the Issue number.
# `**/.claude/**` (P3-0): a nested `.claude/` folder is a control folder too; `.claude/**` stays
# for matchers whose `**/` may not reach the top level.
CONTROL_FILE_GLOBS = (
    ".claude/**", "**/.claude/**", "**/CLAUDE.md", "**/CLAUDE.local.md", "**/AGENTS.md",
    "docs/specs/{issue}/procedure.yaml",
)
SPECS_DIR = "docs/specs/{issue}"

# 1.1.8 (word_app #1621 / #1622): optional outputs by role — file names in SPECS_DIR a step of that role MAY write
# besides its declared outputs (procedure.Procedure adds them to every such step, whatever template or repository copy
# the procedure came from; nothing is written into procedure.yaml). A missing one is no missing output
# (facts.output_facts); a written one is an output in every other respect: the sandbox lets the role write it, it is
# no write outside the outputs, the engine commits it with the step, and it is the step's for ownership. The qa role's
# record: a project rule (conventions, the role file) may ask for `qa-report.md` (word_app: its "릴리스 노트" section
# before DONE) — with no place to write it, a done-gate rerun of qa only repeated the gap and the leader escalated.
OPTIONAL_OUTPUTS = {"qa": ("qa-report.md",)}

# 1.1.10 (word_app #2136): engine inputs by role — `in:` files the driver writes for every step of that role besides the
# ones its procedure names (nothing is written into procedure.yaml). word_app's release-note rule asks qa-report.md for
# the RAW output of read-only git commands (latest tag and its date, the base branch's last commit of
# release_notes/*.txt after `git fetch origin`); a judge session has no Bash, so qa wrote "no shell" and the done gate
# escalated. The engine (which has a shell) runs those commands itself: in:repo-facts.md (history.repo_facts_md). The
# done-gate leader gets the same file (leader._in_file_names). No role boundary changes: no tool, no permission.
ROLE_ENGINE_INPUTS = {"qa": ("repo-facts.md",), "developer": ("repo-facts.md",)}
"""1.1.11 (rule-coverage #3 / #4 / #31): + the developer — the one step with a shell, which a project rule's file
change (release notes) and command output (a verification script) fall to whatever step the rule names; its sandbox
may not reach the remote, so the engine's fetched facts decide "new cycle or same cycle" for it too."""
# 1.1.11 (rule-coverage #6 / #24, word_app #2117 / #1950): a judge or review session has Read and Write only — no
# search (TOOLS; the pinned CLI has no Grep / Glob tool, and adding one would change the role boundary and its
# canary key). A rule that says "grep the label in the code" or "check every caller" could not be followed. The
# engine runs `git grep` itself: in:code-search.md (history.code_search_md) for these roles.
CODE_SEARCH_ROLES = ("qa", "tester", "tech-lead", "auditor", "designer", "security", "dba", "i18n", "performance",
                     "infra", "product-owner")
for _role in CODE_SEARCH_ROLES:
    ROLE_ENGINE_INPUTS[_role] = tuple(ROLE_ENGINE_INPUTS.get(_role, ())) + ("code-search.md",)
del _role
CODE_SEARCH_TOKENS_MAX = 24        # texts searched (the Issue's, then its documents', in order)
CODE_SEARCH_HITS_MAX = 12          # hit lines shown per text
CODE_SEARCH_DIRS_MAX = 10          # folders of the changed files listed
CODE_SEARCH_DIR_ENTRIES_MAX = 60   # entries shown per folder
# 1.1.11 (rule-coverage #21 / #22 / #23, word_app #1621 / #1622 escalated): a fact about other Issues and pull
# requests (is the sibling's open PR touching the same files? is there an open Issue that changes this behaviour?)
# was left "확인 필요" by analyze and nobody could check it — no role has gh or the network. The engine reads them:
# in:github-facts.md (ghfacts.github_facts_md) for analyze (by role), the plan-gate and the done-gate leader.
ROLE_ENGINE_INPUTS["requirements-engineer"] = tuple(ROLE_ENGINE_INPUTS.get("requirements-engineer", ())) \
    + ("github-facts.md",)
GITHUB_FACTS_CALLS_MAX = 25        # gh calls per collection
GITHUB_FACTS_TIME_S = 60           # seconds per collection: no call starts after that
GITHUB_FACTS_CALL_TIMEOUT_S = 20   # seconds per gh call
GITHUB_FACTS_ISSUES_MAX = 15       # related Issues read (parent, dependencies, references, siblings)
GITHUB_FACTS_PRS_MAX = 100         # open pull requests read (one `gh pr list`)
GITHUB_FACTS_PR_FILES_SHOWN = 30   # files shown per pull request of a related Issue
GITHUB_FACTS_SEARCH_MAX = 3        # code tokens searched in open Issues
GITHUB_FACTS_SEARCH_HITS_MAX = 10  # hits per search
EXECUTE_EVIDENCE = "execute-evidence.md"
"""1.1.11: the file in SPECS_DIR where the developer pastes the raw output of the commands a project rule asks for
(frames/work.md) — qa copies from it, the done gate reads it (leader._DONE_GATE_DOCS)."""
# 1.1.11 (rule-coverage #27, word_app #2037 twice): an acceptance criterion may point at a list or a wording of the
# Issue body ("every item the Issue lists"), but only analyze (and the catalog's design steps) got in:issue.md — the
# tester, tech-lead and developer steps saw analysis.md's summary of it, never the Issue. Every role step gets it,
# whatever template or repository copy its procedure came from (nothing is written into procedure.yaml).
ENGINE_INPUTS_EVERY_ROLE = ("issue.md",)


def role_engine_inputs(role):
    """1.1.11: the `in:` names the driver adds to every step of `role` (ENGINE_INPUTS_EVERY_ROLE, then
    ROLE_ENGINE_INPUTS), once each."""
    out = []
    for n in ENGINE_INPUTS_EVERY_ROLE + tuple(ROLE_ENGINE_INPUTS.get(role, ())):
        if n not in out:
            out.append(n)
    return out


REPO_FACTS_TAGS_MAX = 10           # newest tags (by creatordate) shown
REPO_FACTS_VERSION_TAGS_MAX = 5    # … and newest tags that look like a version (refs/tags/v[0-9]*)
REPO_FACTS_NAMED_MAX = 40          # paths the project's rule documents name (last commit on the base branch each)
REPO_FACTS_PATHS_MAX = 60          # … plus the files the Issue branch changes, up to this many paths in all
REPO_FACTS_RULE_DOCS = ("CLAUDE.md", "AGENTS.md", "docs/standards/", ".claude/guild/roles/qa.md",
                        ".claude/guild/roles/leader.md")
"""Where the paths a project rule names are looked for (at the recorded base, like every control file — S3): a file,
or a folder ending in `/` (its *.md files, any depth)."""

# repo-config `sandbox_exceptions.allow_write` (P3-0). Entries are absolute paths or exactly
# this token, which the engine resolves to `getconf DARWIN_USER_TEMP_DIR` (macOS — the
# folder `mktemp`/`xcrun` use whatever TMPDIR says). Not resolvable → refuse (fail-closed).
USER_TMP_TOKEN = "{user_tmp}"
# Path components an allow_write entry may never contain, anywhere in the path (schema
# pattern `$defs/allowwrite`, case-insensitive; test_contracts keeps the two in sync): git
# internals, control files, home secrets (HOME_SECRETS).
ALLOW_WRITE_FORBIDDEN_COMPONENTS = (
    ".git", ".claude", "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md",
    ".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker", ".npmrc", ".netrc",
    ".git-credentials", "gcloud", "gh", "Keychains",
)

# repo-config `run_env` (P3-0): literal, non-path env for runs (e.g. TURBO_TELEMETRY_DISABLED=1).
# Names must match RUN_ENV_NAME and contain none of RUN_ENV_SECRET_WORDS; names the engine
# sets or scrubs are refused too (RUN_ENV_RESERVED + ENV_SCRUB_PATTERNS).
RUN_ENV_NAME = r"[A-Z_][A-Z0-9_]*"
RUN_ENV_SECRET_WORDS = ("TOKEN", "SECRET", "KEY", "PASSWORD", "PASSWD", "CREDENTIAL")
RUN_ENV_RESERVED = (
    "PATH", "HOME", "TMPDIR", "SHELL", "USER", "LOGNAME", "BASH_MAX_TIMEOUT_MS",
    "BASH_ENV", "ENV", "IFS", "PS4", "PROMPT_COMMAND",
)
RUN_ENV_RESERVED_PREFIXES = ("GIT_", "SSH_", "CLAUDE", "LD_", "DYLD_", "GH_", "GITHUB_",
                             "ANTHROPIC_", "AWS_", "GOOGLE_", "GCLOUD_", "CLOUDSDK_", "AZURE_")

# Labels and markers of this edition (§9.1).
LABEL_PREFIX = "guild:"
MARKER_PREFIX = "<!-- guild:"
STABLE_STAGE_LABELS = (
    "analyze", "design", "execute", "test", "qa", "done", "needs-human",
)  # the 0.98.7 stage names (readiness R4-12 takes them off a fresh start; until the single name the other channel's
#    prefix with these names was refused — U0, E9)

# §7.3 / F4 — short TMPDIR for srt itself (unix socket path length).
SRT_TMP_PREFIX = "/tmp/gx-"
SANDBOX_TMP_FORBIDDEN_PREFIX = "/tmp/claude-"   # never put engine records under it

# --- stage 4 (stage-4 scope; used at stage >= 4 only, H23) ---------------------------------------
SPRINT_REPO_BUSY_MAX_S = INFRA_WAIT_MAX_S   # H5 (1.0.1): another engine holds the member's Issue lock → then repo-busy
SPRINT_POLL_S = 60                          # H5 lock polls, §2.6 window polls
SPRINT_MARKER_EVERY_S = 600                 # §2.2: the tracker marker is refreshed at least this often
SPRINT_MARKER_FAILS_MAX = 3                 # consecutive failed marker writes → halted marker-unwritable
SPRINT_MARKER_FAILS_MAX_WINDOW = 18         # … while waiting for the window
SPRINT_PLAN_MARKER = "<!-- guild:sprint:plan -->"
SPRINT_PLAN_MARKER_END = "<!-- /guild:sprint:plan -->"
SPRINT_RUN_MARKER = "<!-- guild:sprint:run -->"
SPRINT_RUN_MARKER_END = "<!-- /guild:sprint:run -->"
SPRINT_STACK_MARKER = "<!-- guild:sprint:stack -->"     # in the body of a stacked PR (stack_sync.py reads it)
SPRINT_STACK_MARKER_END = "<!-- /guild:sprint:stack -->"
SPRINT_PLAN_HASH_LEN = 12                   # 0.98.7 sprint_dag.py --mode hash
NEEDS_HUMAN_LABEL_NAME = "needs-human"      # H9: LABEL_PREFIX + name; never a stage label (set_stage_label keeps it)
EPIC_LABEL_NAME = "children"                # H3: LABEL_PREFIX + name on a member → unsupported-epic
CHILD_LABEL_NAME = "child"                  # readiness T1 P3: LABEL_PREFIX + name = a child of an epic (runs alone)
EPIC_ROSTER_MARKER = "<!-- guild:children:output -->"  # 1.1.0 E2: the parent's roster comment (0.98.7) — shown, not an input
EPIC_STACK_MAX_DEPTH = 3                    # 1.1.0 E2: PRs in one stack of an epic's children (0.98.7 squash-sync cap 3)
EPIC_HASH_LEN = 12                          # 1.1.0 E2: epicgraph.children_hash
EPIC_SUPPLEMENTS_MAX = 5                    # 1.1.0 E5 (Q2): supplement children one integration gap makes at most
EPIC_INTEGRATION_MAX_USD = 10.0             # 1.1.0 E5: spent before a session of the integration check (epic.md §4.7: $1–3)
EPIC_INTEGRATION_MODEL_EFFORT = ("sonnet", "high")   # 1.1.0 E5: the tech-lead review; the verdict is the leader profile's
EPIC_FILE = "epic.json"                     # 1.1.0 E4: records/<o>/<r>/<parent>/ — the epic supervisor's record
EPIC_LOG_FILE = "epic-log.jsonl"            # 1.1.0 E4: its log (schema epic-log-line; log.jsonl is the driver's)
DONE_LABEL_NAME = "done"                    # readiness T1 R4-12: LABEL_PREFIX + name = finished by an earlier run
REF_RANGE_MAX = 20                          # H20: `#a~#b` is expanded when a < b and b - a <= this
ENGINE_SETTINGS = ".claude/guild/config.json"     # H13: the engine's only (schemas/repo-config)
HARNESS_SETTINGS = ".claude/guild/harness.json"   # H13: the LLM commands' settings; the engine never reads it
                                                  # (1.5.7 B: but for `sprint.board` — boardcards, where cards go)
# Readiness T2 (R4-13 K2): the ⑥ knowledge folder BOTH channels read (role frames, LLM commands); only the stable
# channel writes it (channel.VALUES writes_knowledge). The same path in both trees — never renamed by promotion.
KNOWLEDGE_DIR = ".claude/guild/knowledge"
MUTATIONS_NAME = "mutations.json"           # VB9: docs/specs/<N>/mutations.json, declared by a work role
MUTATIONS_MAX = 5                           # … entries per Issue (schemas/mutations maxItems)
MUTATION_LOG_LINES = 40                     # last lines of a mutation's run log in its record row
# VW3 E2: what the done-gate leader reads of a red mutation run. log_excerpt (the first failure block,
# mutation._excerpt) is built to fit MUTATION_EXCERPT_MAX characters; log_tail is cut to its LAST
# MUTATION_LEADER_TAIL_MAX characters (the not-run reason is its last line). Together no more than the
# LEADER_INPUT_TEXT_MAX one log_tail had before.
MUTATION_EXCERPT_MAX = 3000
MUTATION_LEADER_TAIL_MAX = 1000


def followup_source(key):
    """1.2.0 TS1: the source of follow-up key `key` — `D3`, `O1`, `deferred`, `split` — or None when it is not one."""
    if not isinstance(key, str) or not re.fullmatch(FOLLOWUP_KEY_PATTERN, key):
        return None
    return key.split(":", 1)[0]


def leader_followup(key):
    """1.2.0 TS1: True when `key` is the follow-up of a leader's disposition — its first letter is a
    FOLLOWUP_LEADER_SOURCES one (D… / O…), what the `followups` cap counts; the engine's own sources (lower case,
    FOLLOWUP_ENGINE_SOURCES) and a non-string are False. Only the first letter is read (the counts read state rows as
    they are)."""
    return isinstance(key, str) and key[:1] in FOLLOWUP_LEADER_SOURCES


# --- 1.4.0 F1: the flow supervisor (v140/f1-flow-mode-design.md §2, §7.1; FL-4, FL-5, FL-6, FL-11) ---------------
# The caps' defaults; a run's flags override them and a later run inherits the earlier run's (flag > earlier > these).
FLOW_MAX_OPEN_PRS = 3                       # open engine pull requests (gld/<N>, gld/evolve-<n>, drafts too) → wait
FLOW_MAX_HUMAN_WAITS = 3                    # this flow's stopped items without an answer → wait
FLOW_MAX_USD = 100.0                        # one run: spent + the next item's absolute cap above it → halted budget
FLOW_ITEM_MAX_USD = ABSOLUTE_BUDGET_USD[codes.RunMode.UNATTENDED.value]   # what one item may cost at most
FLOW_EVERY = 5                              # done + closed items per checkpoint segment
FLOW_FAILURE_STREAK = 2                     # engine-caused stops / failures in a row → halted failure-streak
FLOW_WAIT_MAX_S = 24 * 3600                 # a base / merge / human wait longer than this halts
FLOW_QUOTA_WAIT_MAX_S = 24 * 3600           # 1.5.13 D (N2b, user decision 01-01): a quota reset the engine read
#                                             (rate_limit_event resetsAt) at most this far away → the flow waits for it
FLOW_RECHECK_S = 600                        # back-pressure, human, base and empty-queue waits look again this often
FLOW_IDLE_EXIT_S = 3600                     # an empty queue this long → finished:drained
FLOW_GH_READS = 40                          # GitHub reads per item boundary (the queue)
FLOW_QUEUE_SHOWN = 10                       # flow.json keeps the first items of the queue (+ every skip reason)
# 1.5.0 item 2 (v150/2-maintenance-slot-design.md §2, MT-4; features.maintenance): the maintenance slot
FLOW_MAINT_SHARE_LAST = 10                  # the share is counted over the last new starts (flow.json items, action dev)
FLOW_MAINT_SHARE_MAX = 2                    # … of which at most this many are dependency maintenance Issues (20%)
MAINT_SECURITY_OPEN = 3                     # open security maintenance Issues at most — more stay rows of the list
MAINT_SEVERITIES = ("high", "critical")     # an alert of these with a fixed version is a security Issue (12-01)
MAINT_GH_READS = 20                         # GitHub reads of one `maintenance scan` (alerts, pull requests, issues)
MAINT_BUNDLE_ROWS = 20                      # rows of the dependency bundle — more wait for the next bundle
MAINT_LABEL_NAME = "maintenance"            # LABEL_PREFIX + name: every maintenance Issue (MT-3)
MAINT_MARKER = "<!-- guild:maintenance kind={kind} key={key} -->"   # the first body line (codes.MaintKind)
MAINT_COMMANDS = ("audit", "outdated")      # commands.<name> only the collector runs — never the base check (§6)
MAINT_DEPENDABOT_CONFIGS = (".github/dependabot.yml", ".github/dependabot.yaml")   # 1.5.0: GitHub reads either
MAINT_DEPENDABOT_DOCS = "https://docs.github.com/en/code-security/getting-started/dependabot-quickstart-guide"
# ↑ 1.5.0 (user decision 12-12): where a person reads how to turn Dependabot on — the scan and the maintenance PR
#   name it when the repository has no Dependabot configuration or its alerts do not read (the engine never turns it on)
FLOW_MAINT_TIMEOUT_S = 1800                 # the flow's `maintenance file` child (setup + audit / outdated) at most
FLOW_EVOLVE_SIGNALS = 5                     # unprocessed evolve signals → evolve_due (§3 C3)
FLOW_EVOLVE_MAX_USD = 20.0                  # F1-11 (features.flow-evolve): the headless evolve session's own cap
                                            # (--max-budget-usd; counted in the run's spend, §9 "따로 상한")
FLOW_EVOLVE_PROMPT = "/guild-plugin:gld evolve"   # F1-11: what the headless session is asked (the human's command)
FLOW_RUN_MARKER = "<!-- guild:flow:run -->"
FLOW_RUN_MARKER_END = "<!-- /guild:flow:run -->"
FLOW_CHECKPOINT_MARKER = "<!-- guild:flow:checkpoint -->"
READY_LABEL_NAME = "ready"                  # LABEL_PREFIX + name: the one way into the flow (FL-1)
FLOW_LABEL_NAME = "flow"                    # LABEL_PREFIX + name: the repository's flow tracking Issue (FL-8)
# 1.5.6 G7 (v156/flow-aftercare-design.md; features.flow-aftercare): the flow's work after its pull requests open
AFTERCARE_POLL_S = 600                      # one tick at most this often (item boundaries and the waits' sleeps)
AFTERCARE_READS_MAX = 40                    # GitHub reads of one tick; the pull requests past it wait for the next
AFTERCARE_PRS_MAX = 10                      # pull requests looked at in one tick (the longest unseen first)
AFTERCARE_MAX_AGE_DAYS = 30                 # an item with a pull request that ended longer ago is not taken up any more
AFTERCARE_CLOSE_GRACE_S = 300               # after a merge, GitHub's own close is waited for this long
AFTERCARE_WRITE_TRIES = 3                   # a close / label clean-up / tracker comment given up after this many ticks
AFTERCARE_NOTIFIED_MAX = 200                # the ledger keeps this many notification keys (newest)
AFTERCARE_LONG_WAIT_KEYS_MAX = 50           # 1.5.13 D (X7): of them, long-prerequisite-wait keys kept whatever came after
AFTERCARE_LINES_MAX = 30                    # notification lines in one tracker comment (the rest: a count)
AFTERCARE_MARKER_NAME = "flow-aftercare"    # github.post_comment's marker: <!-- guild:flow-aftercare -->
AFTERCARE_DESKTOP_TIMEOUT_S = 10            # the macOS notification (osascript) at most
PREREQUISITE_WAIT_NOTICE_S = 7 * 86400     # 1.5.13 D (X7): a prerequisite-wait this long is said once on the flow
#                                             tracker (aftercare) — never expired, never lifted by the engine
AFTERCARE_WORKTREES_MAX = 5                 # 1.5.9 W: ended PRs whose Issue worktree one tick looks at (local git)
# 1.5.7 B (user decision 12-24; features.board-cards): the sprint run and the flow move the sprint board's cards
BOARD_WRITE_TRIES = 3                       # a card whose write failed this many chances is given up (counted)
BOARD_RESOLVE_TRIES = 3                     # the project's ids not read this many times → no card write in this run
BOARD_SWEEP_S = 600                         # In review cards' pull requests read at most this often (merged → Done)
BOARD_SWEEP_READS_MAX = 10                  # pull requests read in one sweep (the longest unchecked first)
BOARD_ERRORS_MAX = 10                       # the ledger keeps this many errors (newest)
