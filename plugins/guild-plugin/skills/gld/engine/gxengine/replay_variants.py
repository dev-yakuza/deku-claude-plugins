"""1.2.0 M2: the named variants of an R0 replay (design/guild/24-redesign/v120/plan-1-2.md §4.1 "변형").

A variant is a function `transform(brief, in_dir) -> (brief, in_dir)`: it gets a deep copy of the rebuilt brief of
one recorded session (the instruction already points at the replay's own in/ folder) and the path of that in/
folder (a copy of the recorded files), and returns what the replayed session gets. It may replace the instruction,
replace or add an input file in `in_dir`, or change `session.model` / `session.effort`. It never touches the
records (the replay gives it only its own copy).

Names: `none` (the control group — the recorded session unchanged) and the parametric `model:<value>` and
`effort:<value>` (1.5.6 L2 A4: and `provider:local` — the judge sessions of a local review seat on the local
model, 1.5.8 R3 also of the writer seat test-cases; 1.5.7: and the combination `provider:local+slim-review-diff` — COMBOS, the only names with "+"; 1.5.8 R1:
and `provider:local+local-diet` — local-diet is a part only, PARTS).
The render still checks the value against the repository's allow-list (render.RenderInput), so
an unknown model is a refused session, never a silent default. Later bundles add theirs here (a new frame section,
a slim diff, `disclosure.report` as an extra input).

1.2.0 D4: `disclosure-on` — a done-gate leader session of stage 3+ as the engine calls it with features.disclosure on:
`done_gate.disclosure` = the summary replay.Runner computed for the session's branch and wrote beside in/
(SUMMARY_FILE), the paths it names out of `verification_paths_changed`, and instructions.disclosure_review_section
after the done-gate task text (before "## This call", where leader._instruction puts it). Any other session →
VariantError (the replay skips it: not applicable). NEEDS_SUMMARY names the variants that need the file.
1.2.0 D5 extends the same variant, not a new name: the switch that turns the disclosure on turns the complexity row
and its paragraph on too, so "the engine with features.disclosure on" now has them — the summary carries
`complexity` (replay.disclosure_summary measures it) and the section ends with its paragraph. A variant without them
would be a configuration no engine runs.

1.2.0 D6s: `slim-review-diff` — a recorded review role session as the engine calls it with features.slim-review-diff
on: its in/review.diff through policy.reviewdiff.leave_out (D6s2: the session's own document inputs — brief.inputs
under this Issue's docs/specs/<N>/, as the driver takes them from the step's inputs — left out, listed on top). The
recorded text is the whole branch diff the engine gave it, so nothing is computed again. Not applicable (VariantError
— the replay skips it): a session that is not a role's or has no in/review.diff, checks the engine keeps the whole
diff for (instructions.slim_review_diff), or a recorded diff with none of those documents (the same input — a replay
would only measure noise).

1.2.0 A3: `allow-test-change` — a done-gate leader session of stage 3+ as the engine calls it with
features.allow-test-change on (it needs features.disclosure): `disclosure-on` as above, then
instructions.test_change_review_section after the disclosure section. Applicable only when the branch's summary holds
an item of the switch's kinds (policy.disclosure.SWITCH_KINDS — test-deleted, test-modified, assertion-decrease,
skip-added): the items an engine before A3 refused or held for a human's allowance, now the leader's to judge;
without one the input is disclosure-on's and only the paragraph differs (VariantError: not applicable).
`allow-test-change-plan` — a recorded plan-gate leader session of stage 4 whose analysis says `changes: tests-only`
and whose `templates_note` has the 1.1.5 line for a template that freezes the base tests ("plan it only with
allow_test_changes"): that line becomes instructions.TEST_CHANGE_TEMPLATE_NOTE for the same template, as
leader.templates_note writes it with the switch on (no allow_test_changes is asked of the plan). Stage 3 recorded
sessions had such a template taken out (tests-only-frozen) — their offered templates cannot be rebuilt from the
record: not applicable.
1.2.0 A4 extends both, not new names: with the switch on the engine gives the leader the allowance sentences as
policy.allowance.explain fills them for allow-test-change, so each variant also turns every such sentence the recorded
instruction holds into that text (explain_on) — a variant without it would be a configuration no engine runs.
`allow-test-change-text` — the other sessions whose only difference with the switch on is that text: a recorded
leader session of stage 3+ that is not a done gate (that is `allow-test-change`) and not a plan gate whose input the
switch changes too (a tests-only analysis: `allow-test-change-plan`, or the stage-3 narrowing tests-only-frozen — its
offered templates cannot be rebuilt), and a recorded judge / review role session of stage 3+ (the stage-3 result
rules in its instruction). Not applicable (VariantError): the developer (the engine also adds A3's section — and the
replay leaves it out), a stage 1-2 session, or an instruction holding none of the sentences.

1.2.0 L8: `open-findings` — a recorded done-gate leader session of stage 3+ as the engine of L8 calls it (no switch:
the defect fix): `done_gate.open_findings` + `changed_paths` = what replay.Runner computed from the Issue's records
for that session (replay.open_findings_of — leader.open_findings over the review attempts up to the session's step
table, ids O1…On; written beside in/ as FINDINGS_FILE), in/open-findings.md (its text is in the file too: this module
does not import the leader) and the instruction's engine-folder list + `open-findings.md`. The Runner adds `findings`
to the answer schema (with_findings). 1.2.0 RV1: the transform gets the rebuilt instruction (REBUILT), whose done-gate
task is today's with L8's parts already (task_text_l8) — before RV1 it put them into a recorded text and replaced
the approve / rerun / Fields lines only where they were worded as it expected. Not applicable (VariantError): no open
finding (the input would be the recorded one), not such a session, or an instruction without today's L8 task.

1.2.0 C1: `allow-foreign-file` — a recorded done-gate leader session of stage 3+ as the engine calls it with
features.allow-foreign-file on (it needs features.disclosure): `disclosure-on` as above, the done-gate paragraph on
another step's file (policy.allowance.explain `leader.other-role-file` — its off text is empty, so it goes right after
FOREIGN_PLACE, where the task file holds its token) and every ③-c sentence the instruction holds in its switch-on text
(explain_on); a session recorded with features.disclosure on keeps its own disclosure input and section. Applicable
to every such session: the replay's summary has no owners (replay.disclosure_summary), so no
recorded branch shows an other-role-file item — an engine before C1 failed such a change and the developer put the file
back; what the replay measures is the paragraph and sentences alone (the item judgment is the evaluation case's).

1.2.0 D1: `risk-to-leader` — a recorded plan-gate or needs_leader leader session of stage 3+ as the engine calls it
with features.risk-to-leader on (it needs features.disclosure): every ③-d sentence the instruction holds in its
switch-on text (explain_on with the switch — the plan gate's risk / prerequisite / bug paragraphs; the on-fail-exceeded
place has no off text, and no recorded failure summary has the not-reproduced section, so a needs_leader session gets
nothing there), and at a plan gate the answers the switch gives back: a `narrowed` entry of split-proposed,
prerequisite-open or bug-without-repro-red (policy.judgment switched.risk-to-leader narrowing_off) is dropped, the
answers it alone removed return to `allowed.answers` in the row order and to the instruction's "Allowed answers"
list, its line leaves "Removed by the engine". replay.Runner computes the answer schema of the changed input
(NEEDS_SCHEMA: replay.variant_schema — models / efforts as the engine offers them with `plan`). A risk-high entry
is never in a called session (it leaves escalate only: no call — D9); those stops are the evaluation cases'. Not
applicable (VariantError): a stage 1-2 session, another kind of session, or one whose input and instruction the
switch leaves as they are (a needs_leader session with no ③-d sentence — blocked, soft-budget …).

1.2.0 B2: `allow-config-change` — a done-gate leader session of stage 3+ as the engine calls it with
features.allow-config-change on (with disclosure): `disclosure-on` with the summary replay.Runner computed with
policy.disclosure Context.loosening (LOOSENING_SUMMARY — a CI / runner / comparison file whose lines loosen a check is
`config-loosening`), then the table's done-gate section (instructions.CONFIG_CHANGE_REVIEW_SECTION) after the
disclosure section and every allowance sentence as the switch reads it (explain_on). Applicable only when the summary
holds an item of the switch's kinds (golden-change, ci-change, config-change, config-loosening — the files an engine
before B2 failed at verification-frozen or held for an allowance); without one: VariantError (not applicable).

1.2.0 W0: `role-text-v2` — a recorded judge, review or writer role session of stage 3+ as the engine calls it with
features.role-text-v2 on (with disclosure): its frame and task text — the part before "## This attempt" — replaced by
instructions.instruction_head with the switch (the v2 files, the generated "what the engine checks after you"), and for
a step whose contract the switch changes (review-design) the switched checks of its plugin template
(instructions.switched_checks on the template's checks, the rule-added ones kept after them as rules.step_checks puts
them) in `checks` and in the "Required checks" section. replay.Runner gives a plugin role's session (the auditor) the
v2 edition of its default body when the repository had none (NEEDS_ROLE_FILE) and keeps the switched `checks` for
compare. Not applicable (VariantError): the developer (no replay), a stage 1-2 session, a frame and task that are not
today's texts of stage 3 or 4 without a switch, or a step the switch leaves as it is. 1.2.0 RV1: the transform gets
the instruction replay.Runner wrote again with this engine (REBUILT — replay.rebuilt_instruction), so the frame and
task are today's for every record however old; its control is the run `rebuilt` of the same sample.

1.2.0 L5: `stage-select` — a recorded role session of stage 3+ as the engine calls it with features.stage-select and
role-text-v2 on (with disclosure): role-text-v2's transform with both text switches — the v2 analyze task's sentence on
the analysis claims (`changes` docs-only / config-only, `surfaces`: policy.stages.expand) — and replay.Runner gives a
plugin role's session the v2 body read with both (the requirements-engineer's claims). Its control group is a
role-text-v2 run of the same sample (`replay compare RUN --against <role-text-v2 run>`): the difference is L5's alone.
Not applicable (VariantError): every session role-text-v2 does not apply to, and one whose text stage-select leaves as
role-text-v2 has it (every step but analyze).

1.2.0 RV1: `rebuilt` — the control of a REBUILT variant: the recorded session with its instruction as this engine
writes it, with no switch, from the record's inputs (replay.Runner: replay.rebuilt_instruction — a role's brief fields
through instructions.build_instruction at the recorded stage; a leader's frame and task of today before the recorded
call part). Before RV1 role-text-v2 and stage-select took only a record whose frame and task were byte for byte today's
(1 of 73 analyze sessions: every text change since a record — the engine's name, a new rule paragraph — left it out),
and a variant on the recorded text against the control `none` would have measured the text changes with the switch.
REBUILT names the variants replay.Runner gives the rebuilt instruction; compare them with a `rebuilt` control.

1.2.0 R5: `work-notes` — a recorded judge, review or writer role session of stage 3+ as the engine calls it with
features.work-notes on: the rebuilt instruction (REBUILT) with instructions.notes_section as its last section, and
replay.Runner gives the result schema the optional `notes` property (NEEDS_NOTES: with_notes — the engine's property,
last, as results.result_schema keeps it). The in/ files are the record's: a record made with the switch on has its
in/notes.md and the rebuilt instruction names it; an older one had no earlier note to give (none was ever asked
for), so the variant measures what asking for notes changes in the session's verdict — the notes it leaves are
checked at the replay's worktree and counted (replay.Runner row `notes`, compare). Not applicable (VariantError): the
developer (no replay), a leader session, a stage 1-2 session, a recorded schema that has `notes` already (recorded with
the switch on: the control's input would be the variant's).

1.2.0 R8b: `methods` — a recorded session of the role step that writes analysis.md (analyze), as the engine calls it
with features.methods on: in:methods.md (instructions.methods_pick_md of the repository's facts at the record's base —
replay.Runner writes them beside in/, METHOD_FACTS_FILE: replay.method_facts_of) in in/, in brief `in_files` and as
the last line of the instruction's engine-made input list, with its IN_FILE_NOTES line — the engine's order (the
driver adds it after the step's and the role's inputs). On the rebuilt instruction (REBUILT); control `rebuilt`. Not
applicable (VariantError): a session of another step, one of stage 1-2, an instruction without the input list.
Only the pick is replayed: the later steps' procedures follow an analysis whose `## Methods` the recorded one lacks.

1.2.0 R4b: `code-mode` — a recorded judge, review or writer role session of stage 3+ whose role's plugin profile names
`code-query`, as the engine calls it with features.code-mode on: session `tools` = roles.session_tools with code mode
(Read, Write, Bash), `session.code_mode` true (replay.Runner renders the code-mode judge template, its hooks and env,
and checks its canary key) and instructions.code_query_section after the outputs (CODE_QUERY_PLACE — where
build_instruction puts it). On the rebuilt instruction (REBUILT); control `rebuilt`. The replayed session queries the
replay's own worktree of start_head (GLDQ_ROOT), the in/ files stay the recorded ones (code-search.md too, as the
engine keeps it). Not applicable (VariantError): a leader or the developer, a stage 1-2 session, a role whose
profile does not name code-query.

1.2.0 L6: `stage-select-plan` — a recorded plan-gate leader session of stage 3+ as the engine calls it with
features.stage-select on: in/leader-input.json gets `plan_gate.stage_select` (stage_select_offer: policy.stages.select
over the analysis fields and offered templates, before `current_template`), the task text's sentence "The
template's steps are fixed; …" becomes the table's `leader.plan-drop` on, and replay.Runner gives the answer schema
`plan.drop` (NEEDS_DROP: with_drop over the offer's droppable steps). On the rebuilt instruction (REBUILT); control
`rebuilt`. Not applicable: another session, stage 1-2, an input with the offer already, a text without the sentence.
The role sessions' texts of the switch are `stage-select` (L5).
1.2.0 L5 (A wiring 4), the chain analyze → plan-gate: with `replay run --from-run RUN` (CHAINABLE; the run of the
variant `stage-select`, CHAIN_FROM) the same variant first gives `plan_gate.analysis` the claims of the analysis that
replay wrote for the Issue (`changes` — docs-only / config-only too — and `surfaces`, put or left out as
leader.leader_input puts them), and the offer above is computed over them. replay.Runner finds that session in the
--from-run run (CHAIN_FILE beside in/: replay.chained_analysis_of — the latest analyze session of the Issue created
before the gate, parsed as the engine parses it with stage-select on). Not applicable then, besides the above: no
analyze session of the Issue in that run (or no analysis it wrote that parses), or claims equal to the recorded ones.
Without --from-run the recorded analysis stays (it has no `surfaces` and no docs-only / config-only).

1.2.0 L2: `leader-limits` — a recorded needs_leader leader session of stage 3+ whose situation counts against the
leader-calls cap (codes.LEADER_CALL_COUNTED) as the engine calls it with features.leader-limits on: the `## Limits`
section (instructions.limits_section over the recorded input's `counters`) right before "## Your answer", where
leader._instruction puts it. The input stays as recorded: its counters are the Issue's, and the switch's per-round
counts are the same numbers until a human reopens the finished work (a PR-review round — the replay cannot tell, and
the R0 sample has none). Not applicable (VariantError): another session, a stage 1-2 one, an on-fail-exceeded session
whose rerun was already used (`on-fail-rerun-used` — with the switch that stop is a limit-reached call, which no record
holds: the evaluation case's), a step-add-limit session (the same), or a recorded instruction that already has the
section or not exactly one "## Your answer".

1.2.0 L9: `delta-review` — a recorded review role session of stage 3+ that ran again after its step's pass (plan
`--after-pass`) as the engine calls it with features.delta-review on (driver._delta_review): replay.delta_of writes
beside in/ (DELTA_FILE) the brief's `delta` and the three files' texts — the interdiff from the pass's start_head, the
pass's result, changed-since.md from the records — the transform puts them in in/ after the recorded in_files and sets
`delta`, and replay.Runner writes the instruction again from that brief (REWRITTEN: replay.rebuilt_instruction —
instructions.delta_section after the inputs), the bytes the engine writes. Its control is `rebuilt` of the same sample.
Not applicable (VariantError): no review role session, recorded with the switch, or where the engine runs the whole
review (delta_of's skip: another rerun reason, the interdiff not small).

1.3.0 C1: `code-comments` — features.code-comments on (with role-text-v2 and disclosure). replay.Runner writes the
summary beside in/ with the comments row (COMMENTS_SUMMARY: replay.disclosure_summary comments=True — computed today
over the session's branch, a role session too). A recorded review role session the switch gives the check (the plugin
review-design): role-text-v2's transform with both text switches and code-comments' checks (its v2 task's check text,
the required-checks line), and the brief fact `code comments` (comments.fact_text) in the facts section, as
the engine writes it. A done-gate leader session of stage 3+: disclosure-on (or, recorded with the disclosure on, its
own input with today's comments row added) and the disclosure section's comments paragraph. On the rebuilt instruction
(REBUILT); control `rebuilt`. Not applicable (VariantError): no ok comments row (nothing to show), another session, a
role session without the check.

1.5.0 sw1 (v150/4-switch-defaults-ab-design.md §3): the 1.4.1 switches. `review-lean` — a recorded judge / review role
session of stage 3+ with the audit task's {{review-lean:audit}} paragraph on (policy.lean; only the audit's task has
it — every other session is not applicable), on the rebuilt instruction; control `rebuilt`. `knowledge-triggers` — a
recorded role session sent back (in/failure-summary.md) as `knowledge` gives it, its failure summary ending with the
triggers section the engine adds (replay.triggers_of → TRIGGERS_FILE: knowsearch.triggers over the store as of the
session's start; nothing matched → not applicable); control `knowledge`. `knowledge-usage` — `knowledge` with
in/knowledge.md ending in USED_HINT and the result schema's `knowledge_used` (replay.Runner: replay.with_knowledge_used);
control `knowledge`. Plan A (SW-1): knowledge is on in both arms — each measures its own switch only.

Layer: L3 by its imports (instructions for the section, policy.disclosure for the paths; 1.3.0 C1 comments for the
fact text); engine modules never import
it (replay does).

1.3.0 E1: `evidence-facts` — features.evidence-facts on: a recorded plan-gate leader session of stage 3+ gets
`plan_gate.evidence` (EVIDENCE_FILE, replay.evidence_of at the record's base) and instructions.evidence_section before
"## Your answer"; a recorded evidence author (its facts hold an `evidence run` fact) gets the fact "where evidence
runs". e2e-evidence has no variant: it changes the engine's evidence runs, not a session (its session-visible part —
the e2e line and E2E_DIRECT — needs a `commands.e2e.collects` no recorded repository has).
"""

import copy
import hashlib
import json
import os
import re

from . import codes, comments as commentsmod, defaults, instructions, knowsearch, localprovider, roles, schema
from .policy import allowance, disclosure, judgment, reviewdiff, stages
from .policy import knowledge as policyknowledge
from .policy import lean as policylean

NONE = "none"


class VariantError(ValueError):
    """An unknown variant name or a value it cannot take."""


def none(brief, in_dir):
    """The control group: the recorded session as it was."""
    return brief, in_dir


def _session_value(field):
    def make(value):
        if not value:
            raise VariantError(f"{field}: needs a value ({field}:<value>)")

        def transform(brief, in_dir):
            brief.setdefault("session", {})[field] = value
            return brief, in_dir
        transform.__doc__ = f"session.{field} = {value!r}"
        return transform
    return make


DISCLOSURE_ON = "disclosure-on"
SUMMARY_FILE = "disclosure-summary.json"
"""Beside the replayed session's in/ (its parent folder): policy.disclosure.summary of the session's branch, written
by replay.Runner before the transform (replay.disclosure_summary)."""
ALLOW_TEST_CHANGE = "allow-test-change"
ALLOW_TEST_CHANGE_PLAN = "allow-test-change-plan"
ALLOW_FOREIGN_FILE = "allow-foreign-file"
ALLOW_CONFIG_CHANGE = "allow-config-change"
NEEDS_SUMMARY = frozenset({DISCLOSURE_ON, ALLOW_TEST_CHANGE, ALLOW_FOREIGN_FILE, ALLOW_CONFIG_CHANGE,
                           instructions.CODE_COMMENTS})
LOOSENING_SUMMARY = frozenset({ALLOW_CONFIG_CHANGE})
"""1.2.0 B2: the variants whose summary replay.Runner computes with Context.loosening (the switch on)."""
OPEN_FINDINGS = "open-findings"
FINDINGS_FILE = "open-findings.json"
"""Beside the replayed session's in/: {"open_findings", "changed_paths", "md"} — replay.open_findings_of."""
NEEDS_FINDINGS = frozenset({OPEN_FINDINGS})
RISK_TO_LEADER = "risk-to-leader"
NEEDS_SCHEMA = frozenset({RISK_TO_LEADER})
"""1.2.0 D1: the variants whose transform may change `allowed` in leader-input.json — replay.Runner computes the
answer schema again (replay.variant_schema)."""
WORK_NOTES = "work-notes"
"""1.2.0 R5: worknotes.SWITCH (this module does not import worknotes — tests/test_work_notes holds them equal)."""
NOTES_PROPERTY = "notes"
NEEDS_NOTES = frozenset({WORK_NOTES})
"""1.2.0 R5: the variants whose result schema replay.Runner gives the optional `notes` property (with_notes)."""
LEADER_INPUT = codes.InFile.LEADER_INPUT.value
THIS_CALL = "\n\n## This call\n"


def _explain_pairs(switches):
    """1.2.0 A4: (off text, on text) of every allowance explain rule whose text differs with `switches`. 1.5.6 G5
    (E23): also the pair a leader text below from_stage holds (policy.allowance `below_from_stage`), when it differs."""
    out = []
    below = allowance.table()["from_stage"] - 1
    for rule in allowance.table()["explain"]["rules"]:
        for ctx in ({}, {"stage": below}):
            off, on = allowance.explain(rule, ctx), allowance.explain(rule, dict(ctx, switches=switches))
            if on != off and off and (off, on) not in out:      # 1.2.0 C1 / B2: an empty off text has no place to
                out.append((off, on))     # find (allow_foreign_file puts it; a B2 `section` rule is added, never replaced)
    return out


def explain_on(text, switches=(allowance.TEST_CHANGE,)):
    """1.2.0 A4: `text` (a recorded instruction) with every allowance sentence it holds as the engine wrote it with no
    switch replaced by the sentence policy.allowance.explain gives with `switches` — all at once (a replaced text is
    never matched again). → (text, number of sentences replaced)."""
    pairs = dict(_explain_pairs(tuple(switches)))
    if not pairs or not text:
        return text, 0
    pat = re.compile("|".join(re.escape(o) for o in sorted(pairs, key=len, reverse=True)))
    n = len(pat.findall(text))
    return pat.sub(lambda m: pairs[m.group(0)], text), n


def disclosure_on(brief, in_dir):
    """features.disclosure on, for a recorded done-gate leader session of stage 3+ (see the module docstring)."""
    path = os.path.join(in_dir, LEADER_INPUT)
    try:
        with open(path, encoding="utf-8") as f:
            inp = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{DISCLOSURE_ON}: no readable {LEADER_INPUT} ({type(e).__name__})") from None
    if not (isinstance(inp, dict) and isinstance(inp.get("done_gate"), dict)      # present at the done gate only
            and isinstance(inp.get("stage"), int) and inp["stage"] >= 3 and isinstance(inp.get("done_gate"), dict)):
        raise VariantError(f"{DISCLOSURE_ON}: a done-gate leader session of stage 3+ only")
    try:
        with open(os.path.join(os.path.dirname(in_dir), SUMMARY_FILE), encoding="utf-8") as f:
            summ = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{DISCLOSURE_ON}: no {SUMMARY_FILE} beside in/ ({type(e).__name__})") from None
    text = brief.get("instruction") or ""
    section = instructions.disclosure_review_section()
    if text.count(THIS_CALL) != 1 or instructions.DISCLOSURE_REVIEW_HEADING in text:
        raise VariantError(f"{DISCLOSURE_ON}: the instruction has no single '## This call' or has the section")
    covered = disclosure.covered(summ)
    gate = {}
    for k, v in inp["done_gate"].items():        # the key order of leader._done_gate_section with the switch on
        if k == "verification_paths_changed":
            gate["disclosure"] = summ
            v = [p for p in v if p not in covered]
        gate[k] = v
    inp["done_gate"] = gate
    try:
        schema.validate(inp, "leader-input")
    except schema.ValidationError as e:
        raise VariantError(f"{DISCLOSURE_ON}: the changed input does not fit leader-input: {e}") from None
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(inp, ensure_ascii=False, indent=1) + "\n")          # as leader._session writes it
    brief["instruction"] = text.replace(THIS_CALL, "\n\n" + section + THIS_CALL, 1)
    return brief, in_dir


def allow_test_change(brief, in_dir):
    """features.allow-test-change on (with disclosure), for a recorded done-gate leader session of stage 3+ whose
    branch summary holds an item of the switch's kinds (see the module docstring)."""
    try:
        with open(os.path.join(os.path.dirname(in_dir), SUMMARY_FILE), encoding="utf-8") as f:
            summ = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{ALLOW_TEST_CHANGE}: no {SUMMARY_FILE} beside in/ ({type(e).__name__})") from None
    kinds = set(disclosure.SWITCH_KINDS[ALLOW_TEST_CHANGE])
    if not any(isinstance(i, dict) and i.get("kind") in kinds for i in (summ.get("items") or ())):
        raise VariantError(f"{ALLOW_TEST_CHANGE}: the branch has no item of {sorted(kinds)} — the input would be "
                           f"{DISCLOSURE_ON}'s")
    brief, in_dir = disclosure_on(brief, in_dir)
    section = instructions.disclosure_review_section()
    brief["instruction"] = explain_on(brief["instruction"].replace(
        section, section + "\n\n" + instructions.test_change_review_section(), 1))[0]          # 1.2.0 A4
    return brief, in_dir


FOREIGN_PLACE = "the diff and the facts win."
"""1.2.0 C1: where tasks/leader-stage3/done-gate.md holds {{allowance:leader.other-role-file}} (its off text is
empty): right after this sentence."""


def _recorded_with_disclosure(brief, in_dir):
    """A done-gate leader session of stage 3+ the engine recorded with features.disclosure on: its leader-input.json
    has `done_gate.disclosure` and its instruction the disclosure section."""
    try:
        with open(os.path.join(in_dir, LEADER_INPUT), encoding="utf-8") as f:
            inp = json.load(f)
    except (OSError, ValueError):
        return False
    return (isinstance(inp, dict) and isinstance(inp.get("stage"), int) and inp["stage"] >= 3
            and isinstance(inp.get("done_gate"), dict) and "disclosure" in inp["done_gate"]
            and instructions.DISCLOSURE_REVIEW_HEADING in (brief.get("instruction") or ""))


def allow_foreign_file(brief, in_dir):
    """features.allow-foreign-file on (with disclosure), for a recorded done-gate leader session of stage 3+ (see the
    module docstring)."""
    name = ALLOW_FOREIGN_FILE
    if _recorded_with_disclosure(brief, in_dir):
        pass                             # recorded with features.disclosure on: its input and section are the engine's
    else:
        brief, in_dir = disclosure_on(brief, in_dir)
    text = brief["instruction"]
    if text.count(FOREIGN_PLACE) != 1:
        raise VariantError(f"{name}: the instruction has no single {FOREIGN_PLACE!r} to put the paragraph after")
    sw = {"switches": (name,)}
    text = text.replace(FOREIGN_PLACE, FOREIGN_PLACE + allowance.explain("leader.other-role-file", sw), 1)
    brief["instruction"] = explain_on(text, (name,))[0]
    return brief, in_dir


def allow_config_change(brief, in_dir):
    """features.allow-config-change on (with disclosure), for a recorded done-gate leader session of stage 3+ whose
    branch summary holds an item of the switch's kinds (see the module docstring)."""
    try:
        with open(os.path.join(os.path.dirname(in_dir), SUMMARY_FILE), encoding="utf-8") as f:
            summ = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{ALLOW_CONFIG_CHANGE}: no {SUMMARY_FILE} beside in/ ({type(e).__name__})") from None
    kinds = set(disclosure.SWITCH_KINDS[ALLOW_CONFIG_CHANGE])
    if not any(isinstance(i, dict) and i.get("kind") in kinds for i in (summ.get("items") or ())):
        raise VariantError(f"{ALLOW_CONFIG_CHANGE}: the branch has no item of {sorted(kinds)} — the input would be "
                           f"{DISCLOSURE_ON}'s")
    brief, in_dir = disclosure_on(brief, in_dir)
    section = instructions.disclosure_review_section()
    review = allowance.explain(instructions.CONFIG_CHANGE_REVIEW_SECTION, {"switches": (allowance.CONFIG_CHANGE,)})
    brief["instruction"] = explain_on(brief["instruction"].replace(section, section + "\n\n" + review, 1),
                                      (allowance.CONFIG_CHANGE,))[0]
    return brief, in_dir


_OLD_TESTS_ONLY = re.compile(r"\Atemplate ('[^']+') freezes the base tests \(verification-frozen\) and the analysis says "
                             r"changes: tests-only — plan it only with allow_test_changes")


def allow_test_change_plan(brief, in_dir):
    """features.allow-test-change on, for a recorded stage-4 plan-gate leader session of a tests-only analysis (see the
    module docstring)."""
    path = os.path.join(in_dir, LEADER_INPUT)
    try:
        with open(path, encoding="utf-8") as f:
            inp = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{ALLOW_TEST_CHANGE_PLAN}: no readable {LEADER_INPUT} ({type(e).__name__})") from None
    pg = inp.get("plan_gate") if isinstance(inp, dict) else None
    if not isinstance(pg, dict) or not isinstance(inp.get("stage"), int) or inp["stage"] < codes.STAGE4 \
            or (pg.get("analysis") or {}).get("changes") != codes.Changes.TESTS_ONLY.value:
        raise VariantError(f"{ALLOW_TEST_CHANGE_PLAN}: a stage-4 plan-gate leader session of a tests-only analysis only")
    note, hit = [], False
    for line in pg.get("templates_note") or ():
        m = _OLD_TESTS_ONLY.match(line) if isinstance(line, str) else None
        if m:
            hit = True
            line = instructions.TEST_CHANGE_TEMPLATE_NOTE.format(name=m.group(1)[1:-1])
        note.append(line)
    if not hit:
        raise VariantError(f"{ALLOW_TEST_CHANGE_PLAN}: no template that freezes the base tests is offered")
    pg["templates_note"] = note
    try:
        schema.validate(inp, "leader-input")
    except schema.ValidationError as e:
        raise VariantError(f"{ALLOW_TEST_CHANGE_PLAN}: the changed input does not fit leader-input: {e}") from None
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(inp, ensure_ascii=False, indent=1) + "\n")
    brief["instruction"] = explain_on(brief.get("instruction") or "")[0]                        # 1.2.0 A4
    return brief, in_dir


ALLOW_TEST_CHANGE_TEXT = "allow-test-change-text"
STAGE3_MARK = "## Stage-3 result rules"
"""The first words of frames/stage3-common.md: a role instruction an engine of stage 3+ wrote."""


def allow_test_change_text(brief, in_dir):
    """features.allow-test-change on, for a recorded session whose instruction alone it changes (see the module
    docstring): its allowance sentences as policy.allowance.explain gives them with the switch."""
    name = ALLOW_TEST_CHANGE_TEXT
    path = os.path.join(in_dir, LEADER_INPUT)
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                inp = json.load(f)
        except (OSError, ValueError) as e:
            raise VariantError(f"{name}: no readable {LEADER_INPUT} ({type(e).__name__})") from None
        if not isinstance(inp, dict) or not isinstance(inp.get("stage"), int) or inp["stage"] < 3:
            raise VariantError(f"{name}: a leader session of stage 3+ only")
        if isinstance(inp.get("done_gate"), dict):
            raise VariantError(f"{name}: a done-gate session is {ALLOW_TEST_CHANGE}'s")
        pg = inp.get("plan_gate")
        if isinstance(pg, dict):
            narrowed = (inp.get("allowed") or {}).get("narrowed") or ()
            if (pg.get("analysis") or {}).get("changes") == codes.Changes.TESTS_ONLY.value or any(
                    (n.get("reason") if isinstance(n, dict) else n) == codes.NarrowReason.TESTS_ONLY_FROZEN.value
                    for n in narrowed):
                raise VariantError(f"{name}: a tests-only plan gate's input changes too ({ALLOW_TEST_CHANGE_PLAN})")
    else:
        if brief.get("kind") != codes.StepKind.ROLE.value or brief.get("role_class") == codes.RoleClass.WORK.value:
            raise VariantError(f"{name}: a leader or a judge / review role session only")
        if STAGE3_MARK not in (brief.get("instruction") or ""):
            raise VariantError(f"{name}: a role session of stage 3+ only")
    text, n = explain_on(brief.get("instruction") or "")
    if not n:
        raise VariantError(f"{name}: the instruction holds no allowance sentence the switch changes")
    brief["instruction"] = text
    return brief, in_dir


CHOOSING = "**Choosing the answer**\n"
ENGINE_FOLDER = "### Engine folder (read these first; the only engine files you may read)"
JUDGMENT_DOCS = "\n\n### Judgment documents"


def task_text_l8():
    """The "**Per open review finding**" section of tasks/leader-stage3/done-gate.md as the engine has it now."""
    text = instructions.leader_task_text(codes.StopReason.DONE_GATE.value, 3)
    start = text.index("**Per open review finding**")
    return text[start:text.index(CHOOSING, start)]


def open_findings(brief, in_dir):
    """The done gate of 1.2.0 L8, for a recorded done-gate leader session of stage 3+ (see the module docstring)."""
    name = OPEN_FINDINGS
    path = os.path.join(in_dir, LEADER_INPUT)
    try:
        with open(path, encoding="utf-8") as f:
            inp = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{name}: no readable {LEADER_INPUT} ({type(e).__name__})") from None
    if not (isinstance(inp, dict) and isinstance(inp.get("done_gate"), dict) and isinstance(inp.get("stage"), int)
            and inp["stage"] >= 3):
        raise VariantError(f"{name}: a done-gate leader session of stage 3+ only")
    if "open_findings" in inp["done_gate"]:
        raise VariantError(f"{name}: the recorded input has open findings already")
    try:
        with open(os.path.join(os.path.dirname(in_dir), FINDINGS_FILE), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{name}: no {FINDINGS_FILE} beside in/ ({type(e).__name__})") from None
    if not got.get("open_findings"):
        raise VariantError(f"{name}: no open finding — the input would be the recorded one")
    text = brief.get("instruction") or ""
    if text.count(ENGINE_FOLDER) != 1 or text.count(task_text_l8()) != 1:
        raise VariantError(f"{name}: the instruction has no single engine-folder list or not today's done-gate task "
                           "(replay.Runner gives this variant the rebuilt instruction)")
    gate, put = {}, False
    for k, v in inp["done_gate"].items():        # leader._done_gate_section's order: before disclosure / the paths
        if k in ("disclosure", "verification_paths_changed") and not put:
            gate.update(open_findings=got["open_findings"], changed_paths=got["changed_paths"])
            put = True
        gate[k] = v
    inp["done_gate"] = gate
    inp["in_files"] = list(inp.get("in_files") or []) + [codes.InFile.OPEN_FINDINGS.value]
    try:
        schema.validate(inp, "leader-input")
    except schema.ValidationError as e:
        raise VariantError(f"{name}: the changed input does not fit leader-input: {e}") from None
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(inp, ensure_ascii=False, indent=1) + "\n")
    with open(os.path.join(in_dir, codes.InFile.OPEN_FINDINGS.value), "w", encoding="utf-8") as f:
        f.write(got["md"])
    head, tail = text.split(ENGINE_FOLDER)
    folder, rest = tail.split(JUDGMENT_DOCS, 1)
    brief["instruction"] = head + ENGINE_FOLDER + folder + f"\n- `{codes.InFile.OPEN_FINDINGS.value}`" + JUDGMENT_DOCS + rest
    return brief, in_dir


def with_findings(answer_schema, ids):
    """The recorded done-gate answer schema (object) with today's `findings` property for `ids` (O1…On), placed after
    `included_fixes` and required — what leader.render_answer_schema gives the L8 engine."""
    piece = schema.load_schema("leader-answer-done-gate-s3")["properties"]["findings"]
    one = schema.fill_enums({"type": "object", "additionalProperties": False, "required": ["findings"],
                             "properties": {"findings": piece}}, {"{finding_ids}": list(ids)})
    out = dict(answer_schema)
    props = {}
    for k, v in (answer_schema.get("properties") or {}).items():
        props[k] = v
        if k == "included_fixes":
            props["findings"] = one["properties"]["findings"]
    props.setdefault("findings", one["properties"]["findings"])
    out["properties"] = props
    req = [r for r in answer_schema.get("required") or [] if r != "findings"]
    at = req.index("included_fixes") + 1 if "included_fixes" in req else len(req)
    out["required"] = req[:at] + ["findings"] + req[at:]
    return out


SLIM_REVIEW_DIFF = "slim-review-diff"
REVIEW_DIFF = codes.InFile.REVIEW_DIFF.value


def slim_review_diff(brief, in_dir):
    """features.slim-review-diff on, for a recorded review role session (see the module docstring)."""
    if brief.get("kind") != codes.StepKind.ROLE.value or REVIEW_DIFF not in (brief.get("in_files") or ()):
        raise VariantError(f"{SLIM_REVIEW_DIFF}: a role session with in/{REVIEW_DIFF} only")
    if not instructions.slim_review_diff(brief.get("checks")):
        raise VariantError(f"{SLIM_REVIEW_DIFF}: the engine keeps the whole diff for checks {brief.get('checks')}")
    path = os.path.join(in_dir, REVIEW_DIFF)
    try:
        with open(path, "rb") as f:
            text = f.read().decode("utf-8", "surrogateescape")        # as store.write_in_file wrote it
    except OSError as e:
        raise VariantError(f"{SLIM_REVIEW_DIFF}: no readable in/{REVIEW_DIFF} ({type(e).__name__})") from None
    issue = brief.get("issue")
    slim = reviewdiff.leave_out(text, issue, reviewdiff.given(brief.get("inputs"), issue))
    if slim is text:
        raise VariantError(f"{SLIM_REVIEW_DIFF}: the recorded diff has none of the session's inputs under "
                           f"{reviewdiff.folder(issue)}")
    with open(path, "wb") as f:
        f.write(slim.encode("utf-8", "surrogateescape"))
    return brief, in_dir


ALLOWED_LIST = "Allowed answers for this call:\n\n"
REMOVED_HEAD = "\n\nRemoved by the engine (not yours to choose):\n\n"


def _bullets(items):
    """leader._bullets (this module does not import the leader)."""
    return "\n".join(f"- `{i}`" for i in items)


def risk_to_leader(brief, in_dir):
    """features.risk-to-leader on (with disclosure), for a recorded plan-gate or needs_leader leader session of
    stage 3+ (see the module docstring)."""
    name = RISK_TO_LEADER
    path = os.path.join(in_dir, LEADER_INPUT)
    try:
        with open(path, encoding="utf-8") as f:
            inp = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{name}: no readable {LEADER_INPUT} ({type(e).__name__})") from None
    if not (isinstance(inp, dict) and isinstance(inp.get("stage"), int) and inp["stage"] >= 3
            and isinstance(inp.get("allowed"), dict)) or isinstance(inp.get("done_gate"), dict):
        raise VariantError(f"{name}: a plan-gate or needs_leader leader session of stage 3+ only")
    text, n = explain_on(brief.get("instruction") or "", (name,))
    changed = False
    if isinstance(inp.get("plan_gate"), dict):
        off = set(judgment.table()["switched"][name]["narrowing_off"])
        al = inp["allowed"]
        narrowed = [x for x in al.get("narrowed") or () if isinstance(x, dict)]
        keep = [x for x in narrowed if x.get("reason") not in off]
        if len(keep) != len(narrowed):
            still = {a for x in keep for a in x.get("removed") or ()}
            back = {a for x in narrowed if x.get("reason") in off for a in x.get("removed") or ()} - still
            row = judgment.table()["answers"][str(min(inp["stage"], 3))][codes.StopReason.PLAN_GATE.value]
            answers = [a for a in row if a in set(al["answers"]) | back]
            gone = [x for x in narrowed if x not in keep]
            if text.count(ALLOWED_LIST + _bullets(al["answers"]) + "\n") != 1:
                raise VariantError(f"{name}: the instruction has no single allowed-answer list of the input")
            text = text.replace(ALLOWED_LIST + _bullets(al["answers"]) + "\n", ALLOWED_LIST + _bullets(answers) + "\n",
                                1)
            for x in gone:
                line = f"\n- `{', '.join(x['removed'])}` — {x['reason']}"
                if text.count(line) != 1:
                    raise VariantError(f"{name}: the instruction does not name {x['reason']!r} once")
                text = text.replace(line, "", 1)
            if not keep:
                text = text.replace(REMOVED_HEAD[:-1], "", 1)          # its blank line goes with it
            al["answers"], al["narrowed"] = answers, keep
            changed = True
    if not n and not changed:
        raise VariantError(f"{name}: the switch changes neither the input nor the instruction of this session")
    if changed:
        try:
            schema.validate(inp, "leader-input")
        except schema.ValidationError as e:
            raise VariantError(f"{name}: the changed input does not fit leader-input: {e}") from None
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(inp, ensure_ascii=False, indent=1) + "\n")
    brief["instruction"] = text
    return brief, in_dir


LEADER_LIMITS = "leader-limits"
YOUR_ANSWER = "\n\n## Your answer\n"


def leader_limits(brief, in_dir):
    """features.leader-limits on (1.2.0 L2), for a recorded counted needs_leader leader session of stage 3+ (see the
    module docstring)."""
    name = LEADER_LIMITS
    try:
        with open(os.path.join(in_dir, LEADER_INPUT), encoding="utf-8") as f:
            inp = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{name}: no readable {LEADER_INPUT} ({type(e).__name__})") from None
    sit = inp.get("situation") if isinstance(inp, dict) else None
    if not (isinstance(inp.get("stage"), int) and inp["stage"] >= 3 and sit in codes.LEADER_CALL_COUNTED):
        raise VariantError(f"{name}: a needs_leader leader session of stage 3+ counted against the leader calls only")
    narrowed = {x.get("reason") for x in (inp.get("allowed") or {}).get("narrowed") or () if isinstance(x, dict)}
    if sit in codes.LIMIT_REACHED_FROM and (sit == codes.StopReason.STEP_ADD_LIMIT.value
                                            or codes.NarrowReason.ON_FAIL_RERUN_USED.value in narrowed):
        raise VariantError(f"{name}: with the switch this {sit} stop is a limit-reached call (no record has one)")
    if sit == codes.StopReason.LIMIT_REACHED.value:
        raise VariantError(f"{name}: recorded with the switch already")
    text = brief.get("instruction") or ""
    if instructions.LIMITS_HEADING in text or text.count(YOUR_ANSWER) != 1:
        raise VariantError(f"{name}: the instruction has the Limits section or not one \"## Your answer\"")
    try:
        section = instructions.limits_section(sit, inp["counters"])
    except (KeyError, TypeError, ValueError) as e:
        raise VariantError(f"{name}: the recorded counters do not give the caps ({type(e).__name__}: {e})") from None
    brief["instruction"] = text.replace(YOUR_ANSWER, "\n\n" + section.rstrip() + YOUR_ANSWER, 1)
    return brief, in_dir


DELTA_REVIEW = "delta-review"                       # reviewreuse.DELTA_SWITCH (same layer: not imported)
DELTA_FILES = (codes.InFile.REVIEW_INTERDIFF.value, codes.InFile.PREVIOUS_RESULT.value,
               codes.InFile.CHANGED_SINCE.value)            # reviewreuse.DELTA_FILES (tests/test_delta_review)
DELTA_FILE = "delta.json"
"""1.2.0 L9: beside the replayed session's in/ — replay.delta_of's {"delta", "files"} or {"skip"}."""
NEEDS_DELTA = frozenset({DELTA_REVIEW})
OVERRIDE = "override"                               # 1.4.0 P10: replay run --override FILE
OVERRIDE_FILE = "override.json"
NEEDS_OVERRIDE = frozenset({OVERRIDE})
REPLAY_TEXTS = "replay_texts"
"""1.4.0 P10: brief.overrides' key of a replayed session's appended texts ({id: text} — the variant's file, not a
commit of the repository: replay.recorded_contract takes them as they are)."""
REWRITTEN = frozenset({DELTA_REVIEW, OVERRIDE})
"""1.2.0 L9: the variants whose instruction replay.Runner writes again after the transform, from the brief the
transform changed (replay.rebuilt_instruction) — the engine writes the switch's part from brief fields."""


def delta_review(brief, in_dir):
    """features.delta-review on (1.2.0 L9), for a recorded review role session that ran again after a pass (see the
    module docstring)."""
    name = DELTA_REVIEW
    if brief.get("kind") != codes.StepKind.ROLE.value or brief.get("result_kind") != codes.ResultKind.REVIEW.value:
        raise VariantError(f"{name}: a review role session only")
    if brief.get("delta"):
        raise VariantError(f"{name}: recorded with the switch already")
    try:
        with open(os.path.join(os.path.dirname(in_dir), DELTA_FILE), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{name}: no {DELTA_FILE} beside in/ ({type(e).__name__})") from None
    if not isinstance(got, dict) or got.get("skip") or not isinstance(got.get("files"), dict):
        raise VariantError(f"{name}: {(got or {}).get('skip') if isinstance(got, dict) else 'no delta'}")
    for fname in DELTA_FILES:
        with open(os.path.join(in_dir, fname), "wb") as f:
            f.write(got["files"][fname].encode("utf-8", "surrogateescape"))      # as store.write_in_file writes it
    brief["in_files"] = list(brief.get("in_files") or ()) + list(DELTA_FILES)
    brief["delta"] = got["delta"]
    return brief, in_dir


ROLE_TEXT_V2 = instructions.ROLE_TEXT_V2
STAGE_SELECT = stages.SWITCH
SWITCHES = {STAGE_SELECT: (ROLE_TEXT_V2, STAGE_SELECT)}
"""1.2.0 L5: the text switches of a variant that is not one switch alone (replay.Runner reads the role body with them;
every other variant: its own name)."""
CODE_COMMENTS = instructions.CODE_COMMENTS
SWITCHES[CODE_COMMENTS] = (ROLE_TEXT_V2, CODE_COMMENTS)
KNOWLEDGE = instructions.KNOWLEDGE
KNOWLEDGE_FILE = "knowledge-result.json"
NEEDS_KNOWLEDGE = frozenset({KNOWLEDGE})
"""1.3.0 K1-10: the variants replay.Runner writes KNOWLEDGE_FILE beside in/ for — the search result the engine with
features.knowledge would have given the session (knowingest.replay_result: the store as of the session's start,
never a later Issue or its own)."""
_LEADER_KNOWLEDGE_AT = ("open only the `facts/<area>.md` slices whose key matches what the judgment touches; treat "
                        "facts as advisory and verify them against the code.")
COMMENTS_SUMMARY = frozenset({CODE_COMMENTS})
"""1.3.0 C1: the variants whose summary replay.Runner computes with the comments row (replay.disclosure_summary
comments=True — for a role session too)."""
NEEDS_ROLE_FILE = frozenset({ROLE_TEXT_V2, STAGE_SELECT, CODE_COMMENTS})
STAGE_SELECT_PLAN = "stage-select-plan"
NEEDS_DROP = frozenset({STAGE_SELECT_PLAN})
"""1.2.0 L6: the variants whose answer schema gets `plan.drop` (with_drop over the transformed input's offer)."""
REBUILT_CONTROL = "rebuilt"
METHODS = instructions.METHODS
REBUILT = frozenset({REBUILT_CONTROL, ROLE_TEXT_V2, STAGE_SELECT, DISCLOSURE_ON, ALLOW_TEST_CHANGE,
                     ALLOW_TEST_CHANGE_PLAN, ALLOW_TEST_CHANGE_TEXT, OPEN_FINDINGS, ALLOW_FOREIGN_FILE, RISK_TO_LEADER,
                     ALLOW_CONFIG_CHANGE, WORK_NOTES, METHODS, instructions.CODE_MODE,
                     LEADER_LIMITS, DELTA_REVIEW, STAGE_SELECT_PLAN, CODE_COMMENTS, "evidence-facts",   # 1.3.0 E1 (EVIDENCE_FACTS, below)
                     KNOWLEDGE,                                                                      # 1.3.0 K1-10
                     OVERRIDE,                                                                       # 1.4.0 P10
                     "health",                                                                       # 1.4.0 H1-12 (HEALTH)
                     "review-lean", "knowledge-triggers", "knowledge-usage"})                       # 1.5.0 sw1
"""1.2.0 RV1: the variants whose session gets the instruction this engine writes again from the record's inputs
(replay.rebuilt_instruction) before the transform; their control is REBUILT_CONTROL. Every variant that edits the
instruction text: each finds today's text in it (role-text-v2 / stage-select the whole frame and task, explain_on the
allowance sentences, open-findings the done-gate task, the others "## This call" / FOREIGN_PLACE / the answer list / "## Your answer")
— on a recorded text of an older engine it refused it or, worse, changed only the part still worded as today
(explain_on silently turned fewer sentences: 123 of 180 recorded leader sessions lack allow-test-change's, 41
risk-to-leader's). Not here: slim-review-diff (an in/ file only) and model: / effort: (session fields)."""


def _knowledge_result(in_dir, name):
    try:
        with open(os.path.join(os.path.dirname(in_dir), KNOWLEDGE_FILE), encoding="utf-8") as f:
            res = json.load(f)
    except (OSError, ValueError):
        res = None
    if not isinstance(res, dict):
        raise VariantError(f"{name}: no knowledge for this session (a review, the done gate, no row, no store)")
    return res


def knowledge(brief, in_dir, name=KNOWLEDGE, used_hint=None):
    """1.3.0 K1-10: a recorded writing role session (analyze, design, test-cases — the replay leaves the developer out)
    or plan-gate / stopped leader session of stage 3+ as the engine calls it with features.knowledge on: in/knowledge.md
    from the result beside in/ (knowsearch.brief_md), `knowledge.md` among the brief's in_files, and the frame's sentence
    turned on (a role's common frame: the off sentence once; the leader frame: its rule 5 sentence once, then the on
    sentence). The instruction's list of engine files is not rewritten — the frame's sentence names the file. Not
    applicable (VariantError): no result (a review, qa, the done gate, a role without a row, no store) or a text without
    the sentence once. 1.5.0 sw1: `name` the variant that calls it (its errors), `used_hint` the line in/knowledge.md
    ends with (knowledge-usage)."""
    res = _knowledge_result(in_dir, name)
    text = brief.get("instruction") or ""
    if os.path.isfile(os.path.join(in_dir, LEADER_INPUT)):          # a leader call (its input is in in/)
        at = _LEADER_KNOWLEDGE_AT
        if text.count(at) != 1:
            raise VariantError(f"{name}: the leader frame's rule 5 sentence is not in the instruction once")
        text = text.replace(at, at + policyknowledge.text(policyknowledge.CALL_TEXT, True), 1)
    else:
        off = policyknowledge.text("frame", False)
        if text.count(off) != 1:
            raise VariantError(f"{name}: the common frame's sentence is not in the instruction once")
        text = text.replace(off, policyknowledge.text("frame", True), 1)
    with open(os.path.join(in_dir, codes.InFile.KNOWLEDGE.value), "w", encoding="utf-8") as f:
        f.write(knowsearch.brief_md(res, used_hint=used_hint))
    brief["instruction"] = text
    brief["in_files"] = list(brief.get("in_files") or []) + [codes.InFile.KNOWLEDGE.value]
    return brief, in_dir


# --- 1.5.0 sw1: the 1.4.1 switches (v150/4-switch-defaults-ab-design.md §3) ---------------------------------------------

REVIEW_LEAN = policylean.SWITCH
KNOWLEDGE_TRIGGERS = policyknowledge.TRIGGERS_SWITCH
KNOWLEDGE_USAGE = policyknowledge.USAGE_SWITCH
TRIGGERS_FILE = "knowledge-triggers.json"
"""1.5.0 sw1: beside the replayed session's in/ — the triggers result the engine with features.knowledge-triggers would
have put at the end of its in/failure-summary.md (replay.triggers_of: knowsearch.triggers over the store as of the
session's start and the recorded failure summary; null with no failure summary or no store)."""
NEEDS_TRIGGERS = frozenset({KNOWLEDGE_TRIGGERS})
NEEDS_KNOWLEDGE_USED = frozenset({KNOWLEDGE_USAGE})
"""1.5.0 sw1: the variants whose result schema gets `knowledge_used` (replay.with_knowledge_used — replay has results'
property; this module does not import results)."""
NEEDS_KNOWLEDGE = NEEDS_KNOWLEDGE | {KNOWLEDGE_TRIGGERS, KNOWLEDGE_USAGE}
FAILURE_SUMMARY = codes.InFile.FAILURE_SUMMARY.value


def review_lean(brief, in_dir):
    """1.5.0 sw1: a recorded judge / review role session of stage 3+ as the engine calls it with features.review-lean on
    — the rebuilt frame and task (REBUILT; control `rebuilt`) read again with the switch: the audit task's
    {{review-lean:audit}} paragraph (policy.lean) filled, every other text and the checks as they were. Not applicable
    (VariantError): a writer or the developer, a stage 1-2 session, a frame and task that are not today's texts of stage
    3 or 4 without a switch, or a task without the paragraph (every step but the audit)."""
    if brief.get("kind") != codes.StepKind.ROLE.value or brief.get("role_class") != codes.RoleClass.JUDGE.value:
        raise VariantError(f"{REVIEW_LEAN}: a judge or review role session only")
    text = brief.get("instruction") or ""
    if STAGE3_MARK not in text:
        raise VariantError(f"{REVIEW_LEAN}: a role session of stage 3+ only")
    step, role, rc, outputs = brief.get("step"), brief.get("role"), brief.get("role_class"), brief.get("outputs")
    checks = list(brief.get("checks") or ())
    analysis = _analysis_beside(in_dir)
    for stage in (codes.STAGE4, 3):
        old = instructions.instruction_head(step, role, rc, checks, outputs, stage, (), analysis)
        if text.startswith(old + ATTEMPT_HEAD):
            break
    else:
        raise VariantError(f"{REVIEW_LEAN}: the recorded frame and task are not today's texts of stage 3 or 4 without "
                           "a switch")
    new = instructions.instruction_head(step, role, rc, checks, outputs, stage, (REVIEW_LEAN,), analysis)
    if new == old:
        raise VariantError(f"{REVIEW_LEAN}: the switch leaves this session's task as it is (not the audit)")
    brief["instruction"] = new + text[len(old):]
    return brief, in_dir


def knowledge_triggers(brief, in_dir):
    """1.5.0 sw1 (plan A, SW-1: knowledge on in both arms): a recorded role session sent back with a failure summary, as
    the engine calls it with features.knowledge and knowledge-triggers on — `knowledge`'s transform, then the triggers
    section (knowsearch.triggers_md of TRIGGERS_FILE) at the end of in/failure-summary.md, as driver._knowledge_triggers
    puts it. Its control is `knowledge`. Not applicable (VariantError): what `knowledge` does not apply to, no failure
    summary, or no item matched (the summary would be the control's, byte for byte)."""
    path = os.path.join(in_dir, FAILURE_SUMMARY)
    try:
        with open(os.path.join(os.path.dirname(in_dir), TRIGGERS_FILE), encoding="utf-8") as f:
            res = json.load(f)
    except (OSError, ValueError):
        res = None
    if not os.path.isfile(path):
        raise VariantError(f"{KNOWLEDGE_TRIGGERS}: no in/{FAILURE_SUMMARY} (the session was not sent back)")
    section = knowsearch.triggers_md(res) if isinstance(res, dict) else ""
    if not section:
        raise VariantError(f"{KNOWLEDGE_TRIGGERS}: no knowledge item's Applies matches the failure (the control's input)")
    brief, in_dir = knowledge(brief, in_dir, name=KNOWLEDGE_TRIGGERS)
    with open(path, "a", encoding="utf-8") as f:
        f.write(section)
    return brief, in_dir


def knowledge_usage(brief, in_dir):
    """1.5.0 sw1 (plan A): a session given knowledge, as the engine calls it with features.knowledge and knowledge-usage
    on — `knowledge`'s transform with in/knowledge.md ending in policy.knowledge.USED_HINT, and replay.Runner gives the
    result schema `knowledge_used` (NEEDS_KNOWLEDGE_USED: replay.with_knowledge_used). Its control is `knowledge`. Not
    applicable: a leader session (the engine gives a leader's knowledge no such line), what `knowledge` does not apply
    to."""
    if os.path.isfile(os.path.join(in_dir, LEADER_INPUT)):
        raise VariantError(f"{KNOWLEDGE_USAGE}: a role session only (a leader's knowledge has no knowledge_used)")
    return knowledge(brief, in_dir, name=KNOWLEDGE_USAGE, used_hint=policyknowledge.USED_HINT)


def _plan_drop_text(side):
    return stages.table()["texts"]["leader.plan-drop"][side]


def stage_select_offer(plan_gate):
    """1.2.0 L6: the `plan_gate.stage_select` the engine with features.stage-select gives a recorded plan gate —
    policy.stages.select over its recorded analysis fields and offered templates (driver._stage_select_offer; a
    template here is its step ids — the rules name role steps only)."""
    an = dict(plan_gate.get("analysis") or {})
    out = []
    for t in plan_gate.get("templates") or ():
        tpl = {"template": t["name"], "steps": [{"id": i, "role": "-"} for i in t.get("steps") or ()]}
        kept, reasons = stages.select(tpl, an, None)
        gone = [i for i in t.get("steps") or () if kept is not None and i not in kept]
        rows = [{"step": i, "rules": [x["rule"] for x in reasons if x.get("step") == i and x["action"] == stages.DROP],
                 "why": next((x["why"] for x in reasons if x.get("step") == i and x["action"] == stages.DROP), "")}
                for i in gone]
        out.append({"name": t["name"], "dropped": rows,
                    "droppable": [i for i in stages.leader_droppable(tpl) if i not in gone]})
    return {"templates": out}


def stage_select_plan(brief, in_dir):
    """1.2.0 L6: features.stage-select on, for a recorded plan-gate leader session of stage 3+ — the input's
    `plan_gate.stage_select` (stage_select_offer, before `current_template` as leader._input puts it), the task text's
    drop sentence (the table's `leader.plan-drop` on in place of off), and replay.Runner's answer schema with
    `plan.drop` (NEEDS_DROP: with_drop). On the rebuilt instruction (REBUILT); control `rebuilt`. Not applicable
    (VariantError): another session, stage 1-2, an input with the offer already, a text without the off sentence.
    1.2.0 L5: with --from-run (CHAIN_FILE beside in/) the offer is over the replayed analysis's claims
    (_chained_claims), which `plan_gate.analysis` then carries."""
    name = STAGE_SELECT_PLAN
    path = os.path.join(in_dir, LEADER_INPUT)
    try:
        with open(path, encoding="utf-8") as f:
            inp = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{name}: no readable {LEADER_INPUT} ({type(e).__name__})") from None
    pg = inp.get("plan_gate") if isinstance(inp, dict) else None
    if not (isinstance(pg, dict) and isinstance(inp.get("stage"), int) and inp["stage"] >= 3):
        raise VariantError(f"{name}: a plan-gate leader session of stage 3+ only")
    if "stage_select" in pg:
        raise VariantError(f"{name}: recorded with the switch already")
    text, off = brief.get("instruction") or "", _plan_drop_text("off")
    if text.count(off) != 1:
        raise VariantError(f"{name}: the instruction has not the plan-gate task's sentence once")
    pg = _chained_claims(inp, in_dir)["plan_gate"]                 # 1.2.0 L5: --from-run's claims, else as recorded
    offer, gate = stage_select_offer(pg), {}
    for k, v in pg.items():
        if k == "current_template":
            gate["stage_select"] = offer
        gate[k] = v
    gate.setdefault("stage_select", offer)
    inp["plan_gate"] = gate
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(inp, ensure_ascii=False, indent=1) + "\n")
    brief["instruction"] = text.replace(off, _plan_drop_text("on"), 1)
    return brief, in_dir


def with_drop(answer_schema, droppable):
    """The recorded plan-gate answer schema with `plan.drop` for `droppable` (required, last) — what
    leader.render_answer_schema gives with the switch; none droppable: the schema as it is (the property drops)."""
    if not droppable:
        return answer_schema
    piece = schema.load_schema("leader-answer-plan-gate-s3")["properties"]["plan"]["properties"]["drop"]
    one = schema.fill_enums({"type": "object", "additionalProperties": False, "required": ["drop"],
                             "properties": {"drop": piece}}, {"{droppable_steps}": list(droppable)})
    out = copy.deepcopy(answer_schema)
    plan = (out.get("properties") or {}).get("plan")
    if not isinstance(plan, dict) or not isinstance(plan.get("properties"), dict):
        raise VariantError(f"{STAGE_SELECT_PLAN}: the recorded schema has no `plan` object")
    plan["properties"]["drop"] = one["properties"]["drop"]
    plan["required"] = [r for r in plan.get("required") or [] if r != "drop"] + ["drop"]
    return out


def droppable_of(leader_input):
    """The ids `plan.drop` may name in a (transformed) plan-gate input — leader._answer_ids' droppable_steps."""
    pg = (leader_input or {}).get("plan_gate") or {}
    return list(dict.fromkeys(i for t in (pg.get("stage_select") or {}).get("templates") or () for i in t["droppable"]))


def rebuilt(brief, in_dir):
    """1.2.0 RV1: the control of a REBUILT variant — replay.Runner already gave the session the rebuilt instruction."""
    return brief, in_dir
"""1.2.0 W0: the variants whose session gets a plugin role's default body in the switch's edition (replay.Runner)."""
ANALYSIS_FILE = "analysis.json"
"""1.2.0 R7: beside the replayed session's in/ — the Issue's analysis at the session's start_head as the engine parses
it (replay.analysis_of; JSON null when it is not committed or does not parse), written by replay.Runner when the
session's v2 task asks for it (instructions.wants_analysis)."""
NEEDS_ANALYSIS = frozenset({ROLE_TEXT_V2})


def _analysis_beside(in_dir):
    """The parsed analysis replay.Runner wrote beside in/ (ANALYSIS_FILE), or None (no file, or null in it)."""
    try:
        with open(os.path.join(os.path.dirname(in_dir), ANALYSIS_FILE), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
ATTEMPT_HEAD = "\n\n## This attempt\n"


def role_text_v2(brief, in_dir):
    """features.role-text-v2 on (with disclosure), for a recorded judge / review / writer role session of stage 3+
    (see the module docstring)."""
    return _v2_head(brief, in_dir, ROLE_TEXT_V2, (ROLE_TEXT_V2,))


def stage_select(brief, in_dir):
    """1.2.0 L5: features.stage-select on with role-text-v2 (see the module docstring) — role_text_v2 with both text
    switches; VariantError for a session whose text stage-select leaves as role-text-v2 has it."""
    plain = _v2_head(copy.deepcopy(brief), in_dir, STAGE_SELECT, (ROLE_TEXT_V2,))
    brief, in_dir = _v2_head(brief, in_dir, STAGE_SELECT, SWITCHES[STAGE_SELECT])
    if brief["instruction"] == plain[0]["instruction"]:
        raise VariantError(f"{STAGE_SELECT}: the switch leaves this session's instruction as role-text-v2 has it")
    return brief, in_dir


def code_comments(brief, in_dir):
    """1.3.0 C1: features.code-comments on (with role-text-v2 and disclosure) — see the module docstring."""
    try:
        with open(os.path.join(os.path.dirname(in_dir), SUMMARY_FILE), encoding="utf-8") as f:
            summ = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{CODE_COMMENTS}: no {SUMMARY_FILE} beside in/ ({type(e).__name__})") from None
    row = summ.get("comments") if isinstance(summ, dict) else None
    if not isinstance(row, dict) or row.get("status") != "ok":
        raise VariantError(f"{CODE_COMMENTS}: the branch has no comments row to show")
    if brief.get("kind") == codes.StepKind.ROLE.value:
        brief, in_dir = _v2_head(brief, in_dir, CODE_COMMENTS, SWITCHES[CODE_COMMENTS])
        if CODE_COMMENTS not in (brief.get("checks") or ()):
            raise VariantError(f"{CODE_COMMENTS}: a session the switch gives no `code-comments` check")
        text = commentsmod.fact_text(row)
        old = dict(brief.get("facts") or {})
        new = dict(old, **{instructions.COMMENT_FACT: text})
        inst = brief["instruction"]
        if old:
            before = instructions.facts_section(old)
            if inst.count(before) != 1:
                raise VariantError(f"{CODE_COMMENTS}: the instruction has no single facts section")
            inst = inst.replace(before, instructions.facts_section(new), 1)
        else:
            checks = instructions.required_checks_section(brief["checks"], brief.get("rule_checks") or (),
                                                          bool(brief.get("test_change_allowances")))
            after = checks + ("\n\n" + instructions.allowances_section(brief["test_change_allowances"])
                              if brief.get("test_change_allowances") else "")
            if inst.count(after) != 1:
                raise VariantError(f"{CODE_COMMENTS}: the instruction has no single required-checks section")
            inst = inst.replace(after, after + "\n\n" + instructions.facts_section(new), 1)
        brief["facts"], brief["instruction"] = new, inst
        return brief, in_dir
    section = instructions.disclosure_review_section()
    if _recorded_with_disclosure(brief, in_dir):            # the record's own summary, today's comments row added
        path = os.path.join(in_dir, LEADER_INPUT)
        with open(path, encoding="utf-8") as f:
            inp = json.load(f)
        inp["done_gate"]["disclosure"] = dict(inp["done_gate"]["disclosure"], comments=row)
        try:
            schema.validate(inp, "leader-input")
        except schema.ValidationError as e:
            raise VariantError(f"{CODE_COMMENTS}: the changed input does not fit leader-input: {e}") from None
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(inp, ensure_ascii=False, indent=1) + "\n")
    else:
        brief, in_dir = disclosure_on(brief, in_dir)
    text = brief.get("instruction") or ""
    if text.count(section) != 1:
        raise VariantError(f"{CODE_COMMENTS}: the instruction has no single disclosure section of today")
    brief["instruction"] = text.replace(section, instructions.disclosure_review_section(True), 1)
    return brief, in_dir


def _v2_head(brief, in_dir, name, switches):
    """The v2 frame and task of a recorded role session of stage 3+, read with the text `switches` (W0, L5)."""
    if brief.get("kind") != codes.StepKind.ROLE.value or brief.get("role_class") == codes.RoleClass.WORK.value:
        raise VariantError(f"{name}: a judge, review or writer role session only")
    text = brief.get("instruction") or ""
    if STAGE3_MARK not in text:
        raise VariantError(f"{name}: a role session of stage 3+ only")
    step, role, rc, outputs = brief.get("step"), brief.get("role"), brief.get("role_class"), brief.get("outputs")
    checks, rule = list(brief.get("checks") or ()), list(brief.get("rule_checks") or ())
    for stage in (codes.STAGE4, 3):
        old = instructions.instruction_head(step, role, rc, checks, outputs, stage)
        if text.startswith(old + ATTEMPT_HEAD):
            break
    else:
        raise VariantError(f"{name}: the recorded frame and task are not today's texts of stage 3 or 4 without a switch")
    base = [c for c in checks if c not in rule]
    on = instructions.switched_checks(step, base, stage, switch=instructions.template_switch(switches)
                                      or ROLE_TEXT_V2)                     # 1.3.0 C1: code-comments' list
    on = checks if on is None else on + [c for c in rule if c not in on]
    analysis = _analysis_beside(in_dir)                    # 1.2.0 R7: {{design-sections}} as the engine fills it
    new = instructions.instruction_head(step, role, rc, on, outputs, stage, switches, analysis) + text[len(old):]
    if on != checks:
        allow = bool(brief.get("test_change_allowances"))
        before = instructions.required_checks_section(checks, rule, allow)
        if new.count(before) != 1:
            raise VariantError(f"{name}: the instruction has no single required-checks section of {checks}")
        new = new.replace(before, instructions.required_checks_section(on, rule, allow), 1)
        brief["checks"] = on
    if new == text:
        raise VariantError(f"{name}: the switch leaves this session's instruction as it is")
    brief["instruction"] = new
    return brief, in_dir


def work_notes(brief, in_dir):
    """features.work-notes on, for a recorded judge / review / writer role session of stage 3+ (see the module
    docstring): the notes section after the rebuilt instruction's last one, as instructions.build_instruction puts
    it with `notes`."""
    name = WORK_NOTES
    if brief.get("kind") != codes.StepKind.ROLE.value or brief.get("role_class") == codes.RoleClass.WORK.value:
        raise VariantError(f"{name}: a judge, review or writer role session only")
    text = brief.get("instruction") or ""
    if STAGE3_MARK not in text:
        raise VariantError(f"{name}: a role session of stage 3+ only")
    if instructions.NOTES_HEADING in text or not text.endswith("\n") or text.endswith("\n\n"):
        raise VariantError(f"{name}: the instruction has the section already or does not end as the engine ends it")
    brief["instruction"] = text[:-1] + "\n\n" + instructions.notes_section() + "\n"
    return brief, in_dir


def with_notes(result_schema):
    """The session's result schema (object) with the engine's optional `notes` property last — what
    results.result_schema(…, notes=True) adds. VariantError when it has one already (recorded with the switch on)."""
    props = (result_schema or {}).get("properties")
    if not isinstance(props, dict):
        raise VariantError(f"{WORK_NOTES}: the result schema is not an object schema")
    if NOTES_PROPERTY in props:
        raise VariantError(f"{WORK_NOTES}: the recorded result schema has `notes` already (recorded with the switch on)")
    out = dict(result_schema)
    out["properties"] = dict(props)
    out["properties"][NOTES_PROPERTY] = copy.deepcopy(schema.load_schema("result-work-s3")["properties"][NOTES_PROPERTY])
    return out


METHOD_FACTS_FILE = "method-facts.json"
"""1.2.0 R8b: beside the replayed session's in/ — history.method_facts at the record's base (replay.method_facts_of),
written by replay.Runner for the variant methods (NEEDS_METHOD_FACTS)."""
NEEDS_METHOD_FACTS = frozenset({METHODS})
IN_LIST_HEAD = "Engine-made input files, in the folder `"


def methods(brief, in_dir):
    """1.2.0 R8b: features.methods on, for a recorded session of the step that writes analysis.md (see the module
    docstring)."""
    name = codes.InFile.METHODS.value
    if brief.get("kind") != codes.StepKind.ROLE.value or not any(
            str(o).endswith("/analysis.md") for o in brief.get("outputs") or ()):
        raise VariantError(f"{METHODS}: a session of the step that writes analysis.md only")
    text = brief.get("instruction") or ""
    if STAGE3_MARK not in text:
        raise VariantError(f"{METHODS}: a role session of stage 3+ only")
    in_files = list(brief.get("in_files") or ())
    if name in in_files:
        raise VariantError(f"{METHODS}: the session had {name} already")
    lines = text.split("\n")
    head = [i for i, ln in enumerate(lines) if ln.startswith(IN_LIST_HEAD)]
    if len(head) != 1 or not in_files or len(in_files) >= instructions.LIST_MAX:
        raise VariantError(f"{METHODS}: the instruction has no single engine-made input list to extend")
    end = head[0] + 2
    while end < len(lines) and lines[end].startswith("- `"):
        end += 1
    if end - head[0] - 2 != len(in_files):
        raise VariantError(f"{METHODS}: the instruction's input list is not the brief's in_files")
    try:
        with open(os.path.join(os.path.dirname(in_dir), METHOD_FACTS_FILE), encoding="utf-8") as f:
            facts = json.load(f)
    except FileNotFoundError:
        facts = None                                   # every signal unknown: the defaults and the analysis' part
    os.makedirs(in_dir, exist_ok=True)
    with open(os.path.join(in_dir, name), "w", encoding="utf-8") as f:
        f.write(instructions.methods_pick_md(facts))
    lines.insert(end, f"- `{name}` — {instructions.IN_FILE_NOTES[name]}")
    brief["instruction"] = "\n".join(lines)
    brief["in_files"] = in_files + [name]
    return brief, in_dir


CODE_MODE = instructions.CODE_MODE
CODE_QUERY_PLACE = "\n\n### "
"""Where the code-query section goes: before the first section after the outputs (and the optional outputs) — the
next `### ` heading of the attempt part, or the end."""


def code_mode(brief, in_dir):
    """1.2.0 R4b: features.code-mode on, for a recorded judge / review / writer role session of stage 3+ (see the
    module docstring)."""
    if brief.get("kind") != codes.StepKind.ROLE.value or brief.get("role_class") != codes.RoleClass.JUDGE.value:
        raise VariantError(f"{CODE_MODE}: a judge, review or writer role session only")
    text = brief.get("instruction") or ""
    if STAGE3_MARK not in text:
        raise VariantError(f"{CODE_MODE}: a role session of stage 3+ only")
    profile = roles.plugin(brief.get("role"), codes.STAGE4)
    if not roles.code_query(profile):
        raise VariantError(f"{CODE_MODE}: the role {brief.get('role')!r} does not name code-query in its profile")
    at = text.find(ATTEMPT_HEAD)
    start = text.find("\n\n### Outputs", at if at >= 0 else 0)
    if at < 0 or start < 0:
        raise VariantError(f"{CODE_MODE}: the instruction has no attempt part with its outputs")
    opt = text.find("\n\n### Optional outputs", start + 1)
    nxt = text.find(CODE_QUERY_PLACE, (opt if opt >= 0 else start) + 1)
    end = nxt if nxt >= 0 else len(text.rstrip("\n"))
    brief["instruction"] = text[:end] + "\n\n" + instructions.code_query_section() + text[end:]
    sess = brief.setdefault("session", {})
    sess["tools"] = list(roles.session_tools(profile, True))
    sess["code_mode"] = True
    return brief, in_dir


CHAIN_FILE = "chained-analysis.json"
"""Beside the replayed session's in/: {"from": the analyze session's id in the --from-run run, "analysis": its
analysis.md parsed with stage-select (or null), "error": why not} — replay.chained_analysis_of."""
CHAINABLE = frozenset({STAGE_SELECT_PLAN})
"""1.2.0 L5: the variants `replay run --from-run RUN` may feed (the chain analyze → plan-gate); without it they run
on the recorded analysis."""
CHAIN_FROM = {STAGE_SELECT_PLAN: STAGE_SELECT}
"""The variant the --from-run run must have been made with."""
PLAN_GATE = codes.StopReason.PLAN_GATE.value


def _chained_claims(li, in_dir):
    """1.2.0 L5: with CHAIN_FILE beside in/ (replay run --from-run), the plan-gate input `li` with `plan_gate.analysis`
    carrying the replayed analysis's claims (see the module docstring); no CHAIN_FILE: `li` as it is."""
    chain_path = os.path.join(os.path.dirname(in_dir), CHAIN_FILE)
    if not os.path.exists(chain_path):
        return li
    if li.get("situation") != PLAN_GATE or not isinstance((li.get("plan_gate") or {}).get("analysis"), dict):
        raise VariantError(f"{STAGE_SELECT_PLAN}: a plan-gate leader session of stage 3+ only")
    try:
        with open(chain_path, encoding="utf-8") as f:
            chain = json.load(f)
    except (OSError, ValueError):
        chain = None
    an = (chain or {}).get("analysis") if isinstance(chain, dict) else None
    if not isinstance(an, dict):
        raise VariantError(f"{STAGE_SELECT_PLAN}: no replayed analysis of this Issue — "
                           f"{(chain or {}).get('error') or 'the --from-run run has none'}")
    old = li["plan_gate"]["analysis"]
    new = {k: v for k, v in old.items() if k not in ("changes", "surfaces")}
    if an.get("changes"):
        new["changes"] = an["changes"]
    if an.get("surfaces"):
        new["surfaces"] = list(an["surfaces"])
    if new == old:
        raise VariantError(f"{STAGE_SELECT_PLAN}: the replayed analysis claims what the recorded one did")
    li["plan_gate"]["analysis"] = new
    return li

NAMED = {NONE: none, DISCLOSURE_ON: disclosure_on, SLIM_REVIEW_DIFF: slim_review_diff,
         ALLOW_TEST_CHANGE: allow_test_change, ALLOW_TEST_CHANGE_PLAN: allow_test_change_plan,
         ALLOW_TEST_CHANGE_TEXT: allow_test_change_text, OPEN_FINDINGS: open_findings,
         ALLOW_FOREIGN_FILE: allow_foreign_file, RISK_TO_LEADER: risk_to_leader,
         ALLOW_CONFIG_CHANGE: allow_config_change, ROLE_TEXT_V2: role_text_v2, STAGE_SELECT: stage_select,
         REBUILT_CONTROL: rebuilt, WORK_NOTES: work_notes, METHODS: methods, CODE_MODE: code_mode,
         LEADER_LIMITS: leader_limits, DELTA_REVIEW: delta_review, STAGE_SELECT_PLAN: stage_select_plan,
         CODE_COMMENTS: code_comments, KNOWLEDGE: knowledge,
         REVIEW_LEAN: review_lean, KNOWLEDGE_TRIGGERS: knowledge_triggers, KNOWLEDGE_USAGE: knowledge_usage}   # 1.5.0 sw1
EVIDENCE_FACTS = "evidence-facts"
EVIDENCE_FILE = "evidence-facts.json"
"""1.3.0 E1: beside the replayed session's in/ — runner.evidence_facts_at of the record's base (replay.evidence_of),
written by replay.Runner for the variant evidence-facts (NEEDS_EVIDENCE)."""
NEEDS_EVIDENCE = frozenset({EVIDENCE_FACTS})


def evidence_facts(brief, in_dir):
    """1.3.0 E1: features.evidence-facts on. A recorded plan-gate leader session of stage 3+: `plan_gate.evidence` =
    EVIDENCE_FILE's facts and instructions.evidence_section before "## Your answer" (where leader._instruction puts it,
    after a methods section). A recorded role session whose facts hold an `evidence run` fact (the evidence author):
    the fact instructions.EVIDENCE_HERE_FACT = the facts' line, in the facts section. Not applicable (VariantError):
    any other session, one recorded with the facts already, no facts file. The plan note notice and the role steps
    between the plan gate and the author (test-cases, diagnose — the record has no procedure position at hand) are left
    out: the replay measures the plan gate's and the author's change."""
    try:
        with open(os.path.join(os.path.dirname(in_dir), EVIDENCE_FILE), encoding="utf-8") as f:
            facts = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{EVIDENCE_FACTS}: no {EVIDENCE_FILE} beside in/ ({type(e).__name__})") from None
    path = os.path.join(in_dir, LEADER_INPUT)
    if brief.get("kind") == codes.StepKind.ROLE.value:
        old = dict(brief.get("facts") or {})
        if not any(k.startswith("evidence run `") for k in old) or instructions.EVIDENCE_HERE_FACT in old:
            raise VariantError(f"{EVIDENCE_FACTS}: a role session that writes an evidence run's files only")
        new = dict(old, **{instructions.EVIDENCE_HERE_FACT: facts["line"]})
        before = instructions.facts_section(old)
        if brief.get("instruction", "").count(before) != 1:
            raise VariantError(f"{EVIDENCE_FACTS}: the instruction has no single facts section")
        brief["instruction"] = brief["instruction"].replace(before, instructions.facts_section(new), 1)
        brief["facts"] = new
        return brief, in_dir
    try:
        with open(path, encoding="utf-8") as f:
            inp = json.load(f)
    except (OSError, ValueError):
        raise VariantError(f"{EVIDENCE_FACTS}: a plan-gate leader session or an evidence author only") from None
    gate = inp.get("plan_gate")
    if inp.get("situation") != codes.StopReason.PLAN_GATE.value or not isinstance(gate, dict) \
            or (inp.get("stage") or 0) < 3:
        raise VariantError(f"{EVIDENCE_FACTS}: a plan-gate leader session of stage 3+ only")
    if "evidence" in gate:
        raise VariantError(f"{EVIDENCE_FACTS}: the session had plan_gate.evidence already")
    text = brief.get("instruction") or ""
    if text.count(YOUR_ANSWER) != 1:
        raise VariantError(f"{EVIDENCE_FACTS}: the instruction has no single \"## Your answer\"")
    gate["evidence"] = facts
    schema.validate(inp, "leader-input")
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(inp, ensure_ascii=False) + "\n")
    brief["instruction"] = text.replace(YOUR_ANSWER, "\n\n" + instructions.evidence_section() + YOUR_ANSWER, 1)
    return brief, in_dir


NAMED[EVIDENCE_FACTS] = evidence_facts


def override(brief, in_dir):
    """1.4.0 P10: a recorded role session as the engine writes it with the repository contract overrides of
    `replay run --override FILE` instead of the ones it had — replay.Runner wrote what the file does to the session's
    step beside in/ (OVERRIDE_FILE: its checks and inputs after the file's `step:` adds, its `task:` appends and the
    ids); the instruction is written again from the changed brief (REWRITTEN). Not applicable (VariantError): a leader
    session, or a session the file touches no more than its record had none (control and variant alike)."""
    if brief.get("kind") != codes.StepKind.ROLE.value:
        raise VariantError(f"{OVERRIDE}: a role session only (a leader's call part is recorded)")
    try:
        with open(os.path.join(os.path.dirname(in_dir), OVERRIDE_FILE), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{OVERRIDE}: no readable {OVERRIDE_FILE} ({type(e).__name__})") from None
    if not got.get("ids") and not brief.get("overrides"):
        raise VariantError(f"{OVERRIDE}: the file touches step {brief.get('step')} with nothing and the session had "
                           "no contract override")
    brief["checks"], brief["inputs"] = list(got["checks"]), list(got["inputs"])
    contract = [(i, t) for i, t in got.get("contract") or ()]
    if got.get("ids"):
        brief["overrides"] = {"commit": None, "manifest_blob": None, "ids": list(got["ids"]),
                              "texts": {i: hashlib.sha256(t.encode("utf-8")).hexdigest() for i, t in contract},
                              REPLAY_TEXTS: dict(contract)}
    else:
        brief.pop("overrides", None)
    return brief, in_dir


NAMED[OVERRIDE] = override


HEALTH = "health"
HEALTH_FILE = "health-facts.json"
"""1.4.0 H1-12: beside the replayed session's in/ — {"plan": health.plan_facts, "done": health.done_facts} of the
record's base (and, for a done gate, its start head) measured again in the checkout (replay.health_of), written by
replay.Runner for the variant health (NEEDS_HEALTH). Nothing after the session: no review signal, the change-frequency
window ends at the commit, the trend from the engine home's snapshots of commits no later than the base."""
NEEDS_HEALTH = frozenset({HEALTH})


def health(brief, in_dir):
    """1.4.0 H1-12: features.health-facts on (design §6 M7 — the plan / done gate leader sessions). A recorded
    plan-gate leader session of stage 3+: `plan_gate.health` = HEALTH_FILE's plan facts; a done-gate one:
    `done_gate.health` = its done facts; instructions.health_section of that situation before "## Your answer" (where
    leader._instruction puts it, the last generated section). Not applicable (VariantError): another session, one of
    stage 1-2, one recorded with the facts already, no facts file or none for that gate (the measurement failed —
    the engine gives nothing then too). The design author's in/health.md is left out (evalset --config-patch)."""
    try:
        with open(os.path.join(os.path.dirname(in_dir), HEALTH_FILE), encoding="utf-8") as f:
            facts = json.load(f)
    except (OSError, ValueError) as e:
        raise VariantError(f"{HEALTH}: no {HEALTH_FILE} beside in/ ({type(e).__name__})") from None
    path = os.path.join(in_dir, LEADER_INPUT)
    try:
        with open(path, encoding="utf-8") as f:
            inp = json.load(f)
    except (OSError, ValueError):
        raise VariantError(f"{HEALTH}: a plan-gate or done-gate leader session only") from None
    situation = inp.get("situation") if isinstance(inp, dict) else None
    key = {codes.StopReason.PLAN_GATE.value: ("plan_gate", "plan"),
           codes.StopReason.DONE_GATE.value: ("done_gate", "done")}.get(situation)
    gate = inp.get(key[0]) if key else None
    if key is None or not isinstance(gate, dict) or (inp.get("stage") or 0) < 3:
        raise VariantError(f"{HEALTH}: a plan-gate or done-gate leader session of stage 3+ only")
    if "health" in gate:
        raise VariantError(f"{HEALTH}: the session had {key[0]}.health already")
    if not isinstance(facts, dict) or not isinstance(facts.get(key[1]), dict):
        raise VariantError(f"{HEALTH}: no {key[1]} facts of that time (the measurement gave none)")
    text = brief.get("instruction") or ""
    if text.count(YOUR_ANSWER) != 1:
        raise VariantError(f"{HEALTH}: the instruction has no single \"## Your answer\"")
    gate["health"] = facts[key[1]]
    schema.validate(inp, "leader-input")
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(inp, ensure_ascii=False) + "\n")
    brief["instruction"] = text.replace(YOUR_ANSWER, "\n\n" + instructions.health_section(situation) + YOUR_ANSWER, 1)
    return brief, in_dir


NAMED[HEALTH] = health
PROVIDER = "provider"
LOCAL_PROVIDER = f"{PROVIDER}:{localprovider.PROVIDER}"


def _provider(value):
    """1.5.6 L2 A4: `provider:local` — a recorded judge role session of a local review seat
    (defaults.LOCAL_REVIEW_STEPS; result_kind review) as the local model would answer it: session.provider local, effort low
    (defaults.LOCAL_REVIEW_EFFORT). replay.Runner gives it the rest from llm.json `review` (the model, num_ctx, the
    seats it narrows to, the size check, the heavy-run lock, the unload). 1.5.8 R3: or of the writer seat
    (defaults.LOCAL_WRITER_STEPS; a judge role whose result_kind is work — the writer of replay). Not applicable
    (VariantError): a leader, another writer or the developer, another step, a code-mode session (Bash)."""
    if value != localprovider.PROVIDER:
        raise VariantError(f"{PROVIDER}: only {LOCAL_PROVIDER} (anthropic is the control `{NONE}`)")
    seats = {codes.ResultKind.REVIEW.value: defaults.LOCAL_REVIEW_STEPS,
             codes.ResultKind.WORK.value: defaults.LOCAL_WRITER_STEPS}

    def transform(brief, in_dir):
        sess = brief.setdefault("session", {})
        if brief.get("kind") != codes.StepKind.ROLE.value or brief.get("role_class") != codes.RoleClass.JUDGE.value \
                or brief.get("result_kind") not in seats:
            raise VariantError(f"{LOCAL_PROVIDER}: a judge role session only (a review, or the writer seat)")
        if brief.get("step") not in seats[brief["result_kind"]]:
            raise VariantError(f"{LOCAL_PROVIDER}: {localprovider.CODE_STEP}: {brief.get('step')} is no local "
                               f"{'review' if brief['result_kind'] == codes.ResultKind.REVIEW.value else 'writer'} "
                               "seat")
        if sess.get("code_mode") is True:
            raise VariantError(f"{LOCAL_PROVIDER}: a code-mode session (Bash) is no local seat")
        sess["provider"] = localprovider.PROVIDER
        sess["effort"] = defaults.LOCAL_REVIEW_EFFORT
        return brief, in_dir
    transform.__doc__ = f"session.provider = {value!r}, effort {defaults.LOCAL_REVIEW_EFFORT}"
    return transform


LOCAL_DIET = "local-diet"
CODE_SEARCH = codes.InFile.CODE_SEARCH.value
CODE_SEARCH_OMITTED = "omitted for this session (the engine left it out of the folder)"
_CODE_SEARCH_LINE = re.compile(r"(?m)^- `" + re.escape(CODE_SEARCH) + r"`.*$")


def local_diet(brief, in_dir):
    """1.5.8 R1 (v158-l-report.md §3 R1-2): the local model's diet of a recorded role session — the part of
    `provider:local+local-diet` (PARTS: never a variant alone, never a Claude session's input). in/review.diff through
    policy.reviewdiff.diet (this Issue's docs/specs/<N>/, lock files, assets and generated files → a list of paths and
    ±lines in front; source and test sections byte for byte), and in/code-search.md out of the folder, out of
    `in_files`, its line of the instruction's input list saying CODE_SEARCH_OMITTED (the local model read on from
    that git grep dump; 13–26% of the seats' in/). Unlike slim-review-diff no "documents that are the step's input"
    condition and no step's checks keep the whole diff. Not applicable (VariantError): not a role session, or nothing
    to leave out (the input would be provider:local's)."""
    if brief.get("kind") != codes.StepKind.ROLE.value:
        raise VariantError(f"{LOCAL_DIET}: a role session only")
    changed = []
    path = os.path.join(in_dir, REVIEW_DIFF)
    if REVIEW_DIFF in (brief.get("in_files") or ()) and os.path.isfile(path):
        with open(path, "rb") as f:
            text = f.read().decode("utf-8", "surrogateescape")        # as store.write_in_file wrote it
        slim = reviewdiff.diet(text, brief.get("issue"))
        if slim is not text:
            with open(path, "wb") as f:
                f.write(slim.encode("utf-8", "surrogateescape"))
            changed.append(REVIEW_DIFF)
    cs = os.path.join(in_dir, CODE_SEARCH)
    if os.path.isfile(cs):
        os.remove(cs)
        brief["in_files"] = [n for n in brief.get("in_files") or () if n != CODE_SEARCH]
        brief["instruction"] = _CODE_SEARCH_LINE.sub(f"- `{CODE_SEARCH}` — {CODE_SEARCH_OMITTED}",
                                                     brief.get("instruction") or "")
        changed.append(CODE_SEARCH)
    if not changed:
        raise VariantError(f"{LOCAL_DIET}: nothing to leave out (no spec / lock / asset / generated section in "
                           f"in/{REVIEW_DIFF}, no in/{CODE_SEARCH})")
    return brief, in_dir


def is_local(name):
    """1.5.6 L2 A4: the variant runs its sessions on the local model (replay.Runner's llm.json part). 1.5.7: a
    combination with provider:local among its parts too."""
    return LOCAL_PROVIDER in parts(name)


PARAMETRIC = {
    "model": _session_value("model"),
    "effort": _session_value("effort"),
    PROVIDER: _provider,
}
_NAME = re.compile(r"\A[a-z][a-z0-9-]*(?::[A-Za-z0-9._-]+)?\Z")

# --- 1.5.7: a combination of variants (`replay run --variant A+B`) -------------------------------------------------

COMBINE = "+"
LOCAL_SLIM = LOCAL_PROVIDER + COMBINE + SLIM_REVIEW_DIFF
LOCAL_DIET_COMBO = LOCAL_PROVIDER + COMBINE + LOCAL_DIET
COMBOS = {LOCAL_SLIM: (SLIM_REVIEW_DIFF, LOCAL_PROVIDER), LOCAL_DIET_COMBO: (LOCAL_DIET, LOCAL_PROVIDER)}
"""1.5.7: the combinations `replay run --variant` takes — {name: its parts in the order their transforms run}; any
other name with COMBINE is refused. `provider:local+slim-review-diff`: a recorded review session of a local seat as the
engine with features.slim-review-diff on would give it to the local model — in/review.diff through slim-review-diff's
transform first, so replay.Runner.local_fit estimates the size of the slim input (the share of the local seats the
switch adds). A session slim-review-diff does not apply to (no document of the session in its diff — the input would
be the provider:local run's) is skipped like that variant's, after the size estimate (replay.Runner: DEFERRED — the
dry run counts the fit of every local seat session). Each part must be in none of the per-variant sets replay.Runner
reads by the run's name (REBUILT, REWRITTEN, NEEDS_*, …: tests/test_replay holds it) — those sets know single names
only. 1.5.8 R1: `provider:local+local-diet` — the local model's diet (local_diet) first, then provider:local's; the
size check reads the dieted in/ (local_estimate `unslimmed`: the same input before the diet)."""
PARTS = {LOCAL_DIET: local_diet}
"""1.5.8 R1: the transforms that are a combination's part only (`--variant local-diet` alone is refused: its input is
the local model's — a Claude session never gets it)."""
DEFERRED = frozenset({SLIM_REVIEW_DIFF, LOCAL_DIET})
"""1.5.7: the parts of a combination whose not-applicable skip replay.Runner writes after the local size estimate
(the row keeps `local_estimate` and the part's CUTS mark); any other part's VariantError stops the session at once."""
CUTS = {SLIM_REVIEW_DIFF: "slim", LOCAL_DIET: "diet"}
"""1.5.8 R1: the parts that make in/ smaller → the row key replay.Runner marks them with ({applied, diff_bytes[,
in_bytes]} or {applied: false, why}) and the size before them goes into local_estimate `unslimmed`."""
CUT_RULES = {LOCAL_DIET: reviewdiff.DIET_RULES}
"""1.5.10 C3: the parts whose rules have editions → the edition replay.Runner adds to the part's mark (`rules`, also
when it did not apply); a mark without it is edition 1 (CUT_RULES_BEFORE)."""
CUT_RULES_BEFORE = 1


def parts(name):
    """1.5.7: the variant names a run's variant consists of — a combination's parts (COMBOS), else (name,)."""
    return COMBOS.get(name, (name,))


def part(name):
    """A combination part's transform (1.5.8 R1): a PARTS one, else get's — replay.Runner's per part, after get of
    the run's name refused a PARTS name alone."""
    return PARTS[name] if name in PARTS else get(name)


def _combined(name):
    fns = [part(p) for p in COMBOS[name]]

    def transform(brief, in_dir):
        for fn in fns:
            brief, in_dir = fn(brief, in_dir)
        return brief, in_dir
    transform.__doc__ = f"{' then '.join(COMBOS[name])}"
    return transform


def get(name):
    """The transform of a variant name. VariantError for an unknown one. 1.5.7: a COMBOS name → its parts' transforms
    in order; another name with COMBINE (a reversed order, an undefined pair) is refused."""
    if isinstance(name, str) and name in COMBOS:
        return _combined(name)
    if isinstance(name, str) and COMBINE in name:
        raise VariantError(f"undefined variant combination {name!r} (defined: {', '.join(sorted(COMBOS))})")
    if isinstance(name, str) and name in PARTS:
        raise VariantError(f"{name} is a part of a combination only "
                           f"({', '.join(c for c in sorted(COMBOS) if name in COMBOS[c])})")
    if not isinstance(name, str) or not _NAME.match(name):
        raise VariantError(f"bad variant name {name!r}")
    if name in NAMED:
        return NAMED[name]
    kind, sep, value = name.partition(":")
    if sep and kind in PARAMETRIC:
        return PARAMETRIC[kind](value)
    raise VariantError(f"unknown variant {name!r} (known: {', '.join(names())})")


def names():
    return sorted(NAMED) + [f"{k}:<value>" for k in sorted(PARAMETRIC)] + sorted(COMBOS)


def slug(name):
    """A path-safe form of a variant name (run ids, folder names)."""
    return re.sub(r"[^A-Za-z0-9.-]+", "-", name).strip("-") or NONE
