"""1.2.0 P-d: policy.judgment — who decides a situation, and which answers each seat has (design target-design §4.2
`judgment.*`, migration-plan ③-d, plan-e-3 §2.2 ③-d).

Same-behaviour stage. The judgment level is decided today in four places; this module answers the same questions **as
they are answered now**, from one table (data/policy/judgment.json) — it adds no rule and settles no disagreement
between them. 1.2.0 D1 made the steps / apps places callers (leader.allowed_answers, driver._leader_turn and
_detect_*); the core ones (lifecycle, statemachine) and repoconfig sit below the policy layer and keep their code,
pinned equal by tests/test_policy_judgment. The judges it repeats:

  function                  the question                         today's judges it repeats
  answers(situation, facts) the answers a seat may give          seat "leader": leader.allowed_answers(…).answers
                                                                 (codes.*ALLOWED_ANSWERS, LEADER_REMOVED_ANSWERS,
                                                                 NARROWING / NARROWING_SITUATIONS / NARROWING_FIELDS);
                                                                 seat "human": lifecycle.allowed_answers
  narrowed(situation,       the narrowing rules that apply to    leader.allowed_answers(…).narrowed
           facts)           the leader seat, with what each
                            removes
  to_human(situation,       a stop a human answers with no      (1.2.0 D1) the part of level() driver._leader_turn
           facts)           leader call, and why                 asks before the leader's facts exist
  level(situation, facts)   0 engine / 2 leader / 3 human        a stop: statemachine.stop_status (needs_human),
                                                                 driver._leader_turn's human-direct ways
                                                                 (_is_not_reproduced, escalate_only, D9);
                                                                 "risk": the plan-gate risk rule (acparse
                                                                 plan_rule_reasons risk-high, leader.
                                                                 risk_after_merge_only / risk_is_leaders,
                                                                 codes.HUMAN_RISK_KINDS);
                                                                 "irreversible": one detected change — is a human
                                                                 asked (repoconfig.irreversible_level, driver._detect,
                                                                 lifecycle.unapproved_irreversible)
  kind_level(kind, stage)   the level of one risk kind or one    codes.HUMAN_RISK_KINDS, codes.
                            irreversible code — the two          IRREVERSIBLE_CODE_CATEGORY + defaults.
                            classifications in one table         IRREVERSIBLE_DEFAULT_LEVEL
  grade(category, rule,     an irreversible category's level     repoconfig.RepoConfig.irreversible_level
        levels)             (level, default, lowered)
  test_file_exempt(rule,    1.3.0 C2: a test file a path rule     (new, behind features.test-files-not-irreversible —
        path, is_test,      covers is not its irreversible        table switched.test-files-not-irreversible)
        switches)           change

`facts` (a dict; what a key does not say is read fail-closed, as today):

  stage               the engine stage (int ≥ 1) — required
  seat                answers(): "leader" or "human"
  mode                the run mode (leader seat: required; not-reproduced)
  analysis            plan-gate / "risk": acparse.parse_analysis (type, split, prerequisite_open, risk, risk_kinds,
                      risk_scope)
  irreversible        state["irreversible"] ({"detected", "approved"}) — the risk after-merge rule, "irreversible"
  decision_marker     the unattended decision marker (D18)
  close_allowed       statemachine.close_allowed(state) (K8-3) — absent = no
  committed_analysis  blocked: the analysis committed at HEAD — None (no analysis.md), "unreadable", or the parsed one
                      (leader._close_risk)
  bug_without_repro   plan-gate: leader.bug_blocks_plan(…) (readiness E4 rule 1)
  plan_done           the plan step is done (D8) — absent = no
  soft_answered       the soft-budget rerun of this round is used
  holds               the other narrowing rules whose condition holds — counts, templates, rerun targets, defer,
                      skippable steps, follow-ups (table rows with cond "given"): the caller's, not a judgment.
                      Human seat (1.2.0 H1): a given rule with human_too (no-skippable-step) removes its answers
                      when it is listed here — lifecycle.allowed_answers computes it itself (skippable_steps)
  costless_budget_stop  human seat, absolute-limit: lifecycle.budget_stop_at_costless_step
  repro_not_red       on-fail-exceeded: the stopped step is the repro-red run, its last failure repro-not-red
  human_plan          1.5.7 A P1: plan-gate — plan_reuse(…) of the person's last plan-gate answer (SAME / NARROWED), else
                      None; read only with PLAN_DECISION_REUSE among `switches`
  switches            1.2.0 D1: the ③ rule switches in effect (names; features.enabled) — RISK_TO_LEADER from its row's
                      from_stage: the table's switched.risk-to-leader values (risk kinds from stage 3, no split /
                      prerequisite / bug-without-repro narrowing, not-reproduced to the leader). Absent = today's
  "irreversible" only: category, code (None = a path rule), path, rule (the path rule), levels (repo-config
                      irreversible_levels), item (a role code's {"where", "by"}), deleted_in_repo (driver.
                      _in_repo_deletion's count)

1.5.7 A P1 (features.plan-decision-reuse, ops/v157-q-report.md §3 P1): `plan_basis(analysis)` — what a person's plan-gate
`plan` answer decided on (type, risk kinds, the acceptance criteria as hashes of their normalised text), written on that
answer's log line; `plan_reuse(basis, analysis)` — SAME / NARROWED when a new risk-high analysis of the Issue has that
type, and risk kinds and criteria that are all in the basis (fail-closed: anything unreadable, missing or new → None).
The fact `human_plan` (one of those two) with the switch among `switches` makes the table's switched.plan-decision-reuse
`removes` apply in place of a rule's own (risk-high: close-as-decided only — the leader may plan or rerun analyze).

1.2.0 L10 (direction 4-E, output only): `large(situation, answer)` — the kind of a leader decision of large effect
(table `large`: a step skipped, requested steps declined, a step run once more past its limit, a split, the soft
budget passed, a risk below level 3 accepted, an open major finding accepted) or None; `large_shown_by(kind)` — the
PR line that already names that kind (None: the decision gets a line of its own); `large_when(kind)` — the fact a kind
needs. The PR body (prbody) reads it with features.disclosure on; nothing decides with it.

Not here: the leader-call caps and the budget (`limits`, plan-e-3 ⑤), the rerun targets, models / efforts.
Pure module: no git, no files but the table, no state written. The table is read once.
"""

import hashlib
import json
import os
import re
import unicodedata

from .. import codes, globs
from . import paths as policypaths

TABLE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data",
                          "policy", "judgment.json")
FORMAT = 1
LEADER, HUMAN = "leader", "human"
SEATS = (LEADER, HUMAN)
RISK, IRREVERSIBLE = "risk", "irreversible"
GIVEN = "given"
RISK_TO_LEADER = "risk-to-leader"
"""1.2.0 D1: the ③-d rule switch (features.KNOWN) — the name a caller puts in facts["switches"] when it is in effect
(features.enabled: with features.disclosure on). Its values are the table's switched.risk-to-leader row."""
PLAN_DECISION_REUSE = "plan-decision-reuse"
"""1.5.7 A P1: the switch (features.KNOWN) — the name a caller puts in facts["switches"] when it is in effect. Its values
are the table's switched.plan-decision-reuse row."""
SAME, NARROWED = "same", "narrowed"
"""plan_reuse verdicts: the new analysis decides exactly what the person decided on / a part of it (no new criterion,
no new risk kind)."""
BASIS_FORMAT = 1
ESCALATE = codes.LeaderAnswer.ESCALATE.value
REPLAN = codes.LeaderAnswer.REPLAN.value

_TABLE = []


def table():
    """data/policy/judgment.json (read once)."""
    if not _TABLE:
        with open(TABLE_FILE, encoding="utf-8") as fh:
            got = json.load(fh)
        if got.get("format") != FORMAT:
            raise ValueError(f"{TABLE_FILE}: format {got.get('format')!r}, expected {FORMAT}")
        _TABLE.append(got)
    return _TABLE[0]


def _stage(facts):
    stage = facts.get("stage")
    if isinstance(stage, bool) or not isinstance(stage, int) or stage < 1:
        raise ValueError(f"bad stage {stage!r}")
    return stage


def _key(stage):
    return str(min(stage, 3))


def _rows(stage):
    """The §6.3 answer table of a stage (codes.allowed_answers_table)."""
    return table()["answers"][_key(stage)]


def _leader_static(situation, stage):
    """statemachine.leader_static_answers: the stage ≥ 2 row less the answers the leader seat never has."""
    row = table()["answers"][_key(max(stage, 2))].get(situation, ())
    gone = table()["leader_removed"].get(situation, ())
    return [a for a in row if a not in gone]


def _level(name):
    return table()["levels"][name]


def _switched(facts, stage, name=RISK_TO_LEADER):
    """1.2.0 D1: the table's switched.<name> row when the caller says the switch is in effect (facts["switches"])
    and the stage is the row's from_stage or later, else None (the values of before)."""
    row = table().get("switched", {}).get(name)
    if row is None or name not in (facts.get("switches") or ()) or stage < row["from_stage"]:
        return None
    return row


# --- the two classifications: risk kinds and irreversible codes --------------------------------------------------

def grade(category, rule=None, levels=None):
    """(level, default level, lowered) of an irreversible category — the path rule's own `level`, else the
    repository's `irreversible_levels`, else the plugin default; lowered = weaker than the default."""
    irr = table()["irreversible"]
    value = getattr(category, "value", category)
    if value not in irr["categories"]:
        raise ValueError(f"unknown irreversible category {category!r}")
    if rule is not None and (rule.get("kind") != codes.PathRuleKind.IRREVERSIBLE.value
                             or rule.get("category") != value):
        raise ValueError(f"not an irreversible path rule of category {value!r}: {rule!r}")
    default = irr["categories"][value]
    level = (rule or {}).get("level") or (levels or {}).get(value) or default
    order = irr["order"]
    return level, default, order.index(level) < order.index(default)


ADDITIVE_SCHEMA = "additive-schema"
"""1.5.7 D2 P1b: the switch (features.KNOWN) — the name a caller puts in facts["switches"] when it is in effect (the
leader's plan gate: features.enabled and data-design / data-review usable). Its values are the table's
switched.additive-schema row (_risk_kinds_human)."""


TEST_FILES_NOT_IRREVERSIBLE = "test-files-not-irreversible"
"""1.3.0 C2 (jli #278): the switch (features.KNOWN) — the name a caller puts in `switches` when it is in effect. Its
values are the table's switched.test-files-not-irreversible row."""


def test_file_exempt(rule, path, is_test, switches=()):
    """1.3.0 C2 (jli #240 / #256 / #257 / #278: `infra/gas/src/**` human-executed caught the GAS package's *.test.ts —
    vitest files the bundle never takes, the leader kept every one as "a test that only reads"): True when the
    `irreversible` path rule `rule` that covers `path` does not make it an irreversible change because the path is a test
    file. All of: the switch in `switches`; `is_test` — the caller's test-file judgment of the path (policy.disclosure.
    is_test: the gate's or the issue_test answer, no other verification category — a golden, a runner or CI file is
    not one); the rule's category in the table row's `categories` (hard-to-revert, human-executed: what a test file
    changes is not shipped, run by a person or migrated after the merge — external-side-effect stays: a test under a
    deploy / IaC rule may be run by that tooling against the real thing, `terraform test` applies); and no glob of the
    rule that matches the path names a test file itself — an exact path, or a glob the test-name judgment
    (policy.paths.classify gate_test / name_test) takes for a test path: the repository meant those tests, its rule
    wins. False otherwise — the rule's own `level` and `irreversible_levels` grade what is left as before. `is_test` may
be a function of the path, called last (only when the rest holds)."""
    if TEST_FILES_NOT_IRREVERSIBLE not in (switches or ()):
        return False
    row = table()["switched"][TEST_FILES_NOT_IRREVERSIBLE]
    if rule.get("kind") != codes.PathRuleKind.IRREVERSIBLE.value or rule.get("category") not in row["categories"]:
        return False
    for g in rule.get("globs") or ():
        if globs.match(g, path) and (not globs.is_glob(g) or _names_tests(g)):
            return False
    return bool(is_test(path) if callable(is_test) else is_test)


def _names_tests(glob):
    c = policypaths.classify(glob)
    return c.gate_test or c.name_test


def kind_level(kind, stage):
    """The level one kind of the one table names in this stage, with no repository setting: a risk kind — 3, or 2 when
    the leader plans it (from `leader_kinds_from_stage`); an irreversible code — its category's default grade (0 below
    the stage that detects them). A kind the table does not name is not a human's (risk_is_leaders: only a named
    human kind keeps the risk a human's) — None."""
    row = table()["kinds"].get(kind)
    if row is None:
        return None
    if row["family"] == RISK:
        if row["level"] < _level(HUMAN) and stage < table()["risk"]["leader_kinds_from_stage"]:
            return _level(HUMAN)
        return row["level"]
    if stage < table()["irreversible"]["from_stage"]:
        return _level("engine")
    return table()["irreversible"]["grades"][table()["irreversible"]["categories"][row["category"]]]


def _risk_kinds_human(kinds, facts=None, stage=None):
    """True when one of `kinds` is a human's (its level 3). 1.5.7 D2 P1b: with additive-schema in effect (facts
    switches, _switched) its row's `kinds` give their own level — additive-schema 2, the leader's."""
    sw = _switched(facts or {}, stage or 0, ADDITIVE_SCHEMA) if facts is not None and stage is not None else None
    lowered = (sw or {}).get("kinds") or {}
    for k in kinds:
        row = table()["kinds"].get(k)
        if row is None or row["family"] != RISK:
            continue
        if lowered.get(k, row["level"]) >= _level(HUMAN):
            return True
    return False


def additive_schema_breach_row():
    """1.5.7 D2 P1b: the table's switched.additive-schema.breach row — category, code and the three pattern lists."""
    return table()["switched"][ADDITIVE_SCHEMA]["breach"]


def additive_schema_breaches(lines, migrations, is_test):
    """1.5.7 D2 P1b: what in a branch's diff says an additive-schema change alters what exists — [(path, kind, text)]
    in diff order, kind "destructive" / "rewrite" / "removed" (the breach row's lists). `lines` is
    gitops.diff_lines (path, "+"/"-", text); `migrations` the paths the analysis's `## Schema change` names (posix,
    from the repository root); `is_test(path)` the repository's test-file reading. destructive reads the added lines of
    the named migrations and of every file the row's `scan` globs match that is not a test (a test may write DROP
    TABLE to set up its world; a build script of a bundled database is no migration); rewrite the added and removed
    the removed lines of the named migrations; a document (`skip`) is never read. Pure — the caller reads git."""
    row = additive_schema_breach_row()
    pats = {k: [re.compile(p, re.IGNORECASE) for p in row[k]] for k in ("destructive", "rewrite", "removed")}
    named = {str(m).strip().lstrip("./") for m in migrations or () if str(m).strip()}
    out = []
    for path, sign, text in lines:
        mig = path in named
        if not mig and globs.match_any(row["skip"], path) is not None:
            continue
        if sign == "+":
            scanned = mig or (globs.match_any(row["scan"], path) is not None and not is_test(path))
            kinds = (["destructive"] if scanned else []) + (["rewrite"] if mig else [])
        else:
            kinds = ["removed"] if mig else []
        for kind in kinds:
            if any(p.search(text) for p in pats[kind]):
                out.append((path, kind, text.strip()))
                break
    return out


def _after_merge_only(analysis, facts):
    """leader.risk_after_merge_only: high only because of work a person does by hand after the merge."""
    am = table()["risk"]["after_merge"]
    if analysis.get("risk_scope") != am["risk_scope"] or analysis.get("prerequisite_open"):
        return False
    irr = facts.get("irreversible")
    detected = irr.get("detected") if isinstance(irr, dict) else None
    if not isinstance(detected, list) or not detected:
        return False
    return all(isinstance(d, dict) and d.get("source") == am["source"] and d.get("by") == am["by"] for d in detected)


def _risk_level(analysis, facts, stage):
    """0: no high risk; 2: high, the leader plans it; 3: high, a human decides (RISK_HIGH stays)."""
    if not isinstance(analysis, dict) or analysis.get("risk") != codes.Risk.HIGH.value:
        return _level("engine")
    r = table()["risk"]
    if stage >= r["after_merge"]["from_stage"] and _after_merge_only(analysis, facts):
        return r["after_merge"]["level"]
    sw = _switched(facts, stage)
    if stage >= (sw["risk"]["leader_kinds_from_stage"] if sw else r["leader_kinds_from_stage"]):
        kinds = analysis.get("risk_kinds")
        if not isinstance(kinds, list) or not kinds:
            return r["no_kinds_level"]
        return _level(HUMAN) if _risk_kinds_human(kinds, facts, stage) else _level(LEADER)
    return _level(HUMAN)


def _close_risk(facts):
    """leader._close_risk: closing a blocked Issue is a human's when the committed analysis says risk high or cannot be
    read; no committed analysis → no."""
    an = facts.get("committed_analysis")
    if an is None:
        return False
    if not isinstance(an, dict):
        return True
    return an.get("risk") != table()["risk"]["close_unless"]


# --- answers -----------------------------------------------------------------------------------------------------

def _analysis(facts):
    an = facts.get("analysis")
    if not isinstance(an, dict):
        raise ValueError("plan-gate narrowing needs the parsed analysis (acparse.parse_analysis)")
    return an


_CONDS = {
    "type-not-feature": lambda f, s: _analysis(f)["type"] != codes.AnalysisType.FEATURE.value,
    "split": lambda f, s: bool(_analysis(f)["split"]),
    "prerequisite-open": lambda f, s: bool(_analysis(f)["prerequisite_open"]),
    "risk": lambda f, s: _analysis(f)["risk"] == codes.Risk.HIGH.value and
    _risk_level(_analysis(f), f, s) >= _level(HUMAN),
    "no-decision-marker": lambda f, s: f.get("mode") == codes.RunMode.UNATTENDED.value and not f.get("decision_marker"),
    "soft-answered": lambda f, s: bool(f.get("soft_answered")),
    "plan-not-done": lambda f, s: not f.get("plan_done"),
    "developer-started": lambda f, s: f.get("close_allowed") is not True,
    "close-risk": lambda f, s: _close_risk(f),
    "bug-without-repro": lambda f, s: bool(f.get("bug_without_repro")),
}


def _when(row, situation, stage):
    """Does a judged rule (cond ≠ given) look at this situation in this stage?"""
    if situation not in row["situations"]:
        return False
    span = (row.get("when") or {s: [2, None] for s in row["situations"]}).get(situation)
    if span is None:
        return False
    lo, hi = span
    return stage >= lo and (hi is None or stage <= hi)


def narrowed(situation, facts):
    """The leader seat's narrowing: [(reason, (removed answers…))] in table order — a rule that removes nothing of
    the row is not listed, a field rule is (while the answer that carries the field is left). ValueError as
    leader.allowed_answers: stage < 2, no leader call for the situation, an unknown mode, a rule that holds where it
    does not apply."""
    return _leader(situation, facts)[1]


def _leader(situation, facts):
    stage = _stage(facts)
    if stage < 2:
        raise ValueError(f"leader answers exist from stage 2 (got stage {stage!r})")
    if situation not in table()["leader_schemas"][_key(stage)]:
        raise ValueError(f"no leader call for situation {situation!r}")
    if facts.get("mode") not in codes.RunMode.values():
        raise ValueError(f"unknown run mode {facts.get('mode')!r}")
    rules = table()["narrowing"]
    given = set(facts.get("holds") or ())
    unknown = given - set(rules)
    if unknown:
        raise ValueError(f"unknown narrowing codes {sorted(unknown)}")
    judged = {r for r in given if rules[r]["cond"] != GIVEN}
    if judged:
        raise ValueError(f"judged here, not given: {sorted(judged)}")
    applies = set(given)
    sw = _switched(facts, stage)
    off = set(sw["narrowing_off"]) if sw else set()
    for reason, row in rules.items():
        if row["cond"] != GIVEN and reason not in off and _when(row, situation, stage) and \
                _CONDS[row["cond"]](facts, stage):
            applies.add(reason)
    leader_row = _leader_static(situation, stage)
    reuse = _reuse_removes(facts, stage)
    out, drop = [], set()
    for reason, row in rules.items():
        if reason not in applies:
            continue
        if situation not in row["situations"]:
            raise ValueError(f"narrowing {reason!r} does not apply to {situation!r}")
        gone = [a for a in leader_row if a in reuse.get(reason, row["removes"])]
        if gone or "field" in row:
            out.append((reason, tuple(gone)))
            drop.update(gone)
    answers = [a for a in leader_row if a not in drop]
    out = [(r, g) for r, g in out if rules[r].get("field_needs") in (None, *answers)]
    return answers, out


def _reuse_removes(facts, stage):
    """1.5.7 A P1: {rule: the answers it removes instead of its own} — the table's switched.plan-decision-reuse
    `removes` when the switch is in effect and facts["human_plan"] is SAME / NARROWED, else {} (every rule as before)."""
    sw = _switched(facts, stage, PLAN_DECISION_REUSE)
    if sw is None or facts.get("human_plan") not in (SAME, NARROWED):
        return {}
    return sw["removes"]


def _ac_hash(text):
    """sha256 of an acceptance criterion's text, NFC-normalised and with its runs of white space made one space (the
    line breaks of a long criterion, trailing spaces) — every other character counts, the priority tag too."""
    norm = " ".join(unicodedata.normalize("NFC", text).split())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def plan_basis(analysis):
    """1.5.7 A P1: what a person's plan-gate `plan` decided on — {"format", "type", "risk", "risk_kinds" (sorted, [] when
    none), "acs" (the sorted unique _ac_hash of every criterion)} of an acparse.parse_analysis result (stage 3).
    ValueError when it is not one."""
    if not isinstance(analysis, dict) or not isinstance(analysis.get("ac_text"), dict) or not analysis.get("acs"):
        raise ValueError("plan_basis needs a parsed analysis (acparse.parse_analysis)")
    texts = [analysis["ac_text"].get(n) for n in analysis["acs"]]
    if not all(isinstance(t, str) and t.strip() for t in texts):
        raise ValueError("plan_basis: an acceptance criterion without text")
    return {"format": BASIS_FORMAT, "type": analysis.get("type"), "risk": analysis.get("risk"),
            "risk_kinds": sorted(set(analysis.get("risk_kinds") or ())), "acs": sorted({_ac_hash(t) for t in texts})}


def ac_hashes(analysis, ids):
    """1.5.7 A P2 (plan-notes-to-done-gate): {str(AC id): _ac_hash of its text} for every id of `ids` the parsed analysis
    has with a text — the criteria a person's plan note named, as the person read them (an id the analysis lacks is
    left out). ValueError when `analysis` is no parsed analysis."""
    if not isinstance(analysis, dict) or not isinstance(analysis.get("ac_text"), dict):
        raise ValueError("ac_hashes needs a parsed analysis (acparse.parse_analysis)")
    out = {}
    for n in ids:
        t = analysis["ac_text"].get(n)
        if isinstance(n, int) and not isinstance(n, bool) and isinstance(t, str) and t.strip():
            out[str(n)] = _ac_hash(t)
    return out


_HEX64 = re.compile(r"\A[0-9a-f]{64}\Z")


def _basis_ok(basis):
    return (isinstance(basis, dict) and basis.get("format") == BASIS_FORMAT and isinstance(basis.get("type"), str)
            and isinstance(basis.get("risk_kinds"), list) and all(isinstance(k, str) for k in basis["risk_kinds"])
            and isinstance(basis.get("acs"), list) and bool(basis["acs"])
            and all(isinstance(h, str) and _HEX64.match(h) for h in basis["acs"]))


def plan_reuse(basis, analysis):
    """1.5.7 A P1: may the plan-gate of `analysis` (acparse.parse_analysis, stage 3) take the decision a person made on
    `basis` (plan_basis of the analysis they answered `plan` to)? SAME — the same type, risk kinds and criteria; NARROWED
    — the same type, and the risk kinds and the criteria are each a part of the basis' (fewer, none new); None
    otherwise. Fail-closed, None too: the analysis is not `risk: high` (nothing to reuse — no risk stop) or names no
    risk kinds (an analysis that does not say why it is high), the basis is not a well-formed plan_basis (an older line,
    a hand-edited one), a criterion has no text. A criterion whose text changed in any character but white space is a new
    criterion."""
    if not _basis_ok(basis) or not isinstance(analysis, dict) or analysis.get("risk") != codes.Risk.HIGH.value:
        return None
    kinds = analysis.get("risk_kinds")
    if not isinstance(kinds, list) or not kinds or analysis.get("type") != basis["type"]:
        return None
    try:
        now = plan_basis(analysis)
    except ValueError:
        return None
    if not set(now["risk_kinds"]) <= set(basis["risk_kinds"]) or not set(now["acs"]) <= set(basis["acs"]):
        return None
    return SAME if (now["risk_kinds"], now["acs"]) == (sorted(set(basis["risk_kinds"])), sorted(set(basis["acs"]))) \
        else NARROWED


DONE_APPROVAL_REUSE = "done-approval-reuse"
"""1.5.8 A (features.done-approval-reuse): a person's done-gate `approve` carried to the done gate after a PR review."""


def approval_basis(analysis, unmet=()):
    """1.5.8 A: what a person's done-gate `approve` was given on — plan_basis of the analysis at HEAD with `unmet`
    {str(AC id): _ac_hash of its text} of the AC ids the leader's last done-gate verdict left `unmet` (the person approved
    over them). ValueError when `analysis` is no parsed analysis."""
    return dict(plan_basis(analysis), unmet=ac_hashes(analysis, unmet))


def approval_reuse(basis, analysis):
    """1.5.8 A: may a done gate after a PR review carry the `approve` a person gave on `basis` (approval_basis)? The
    analysis now is 「그대로」: the same type, risk, risk kinds and the same set of criteria (each criterion's text, white
    space aside; a renumbering is the same set) — then {"unmet": the AC ids now whose text is one the person approved over
    `unmet`, sorted}; None otherwise (a criterion added, dropped or changed, another risk or kind, a basis that is not
    one — an older line, a hand-edited one — or an analysis that does not parse). Fail-closed."""
    if not _basis_ok(basis) or not isinstance(basis.get("unmet"), dict) or not isinstance(analysis, dict):
        return None
    try:
        now = plan_basis(analysis)
        texts = ac_hashes(analysis, analysis.get("acs") or ())
    except ValueError:
        return None
    if (now["type"], now["risk"], now["risk_kinds"], now["acs"]) != (
            basis["type"], basis.get("risk"), sorted(set(basis["risk_kinds"])), sorted(set(basis["acs"]))):
        return None
    over = {h for h in basis["unmet"].values() if isinstance(h, str) and _HEX64.match(h)}
    return {"unmet": sorted(int(n) for n, h in texts.items() if h in over)}


def _human(situation, facts):
    stage = _stage(facts)
    if situation not in codes.StopReason.values():
        raise ValueError(f"unknown stop reason {situation!r}")
    h = table()["human"]
    if situation in h["escalate_only"]:
        return list(h["costless_budget_stop"]) if facts.get("costless_budget_stop") else [ESCALATE]
    rows = _rows(stage)
    out = list(rows[situation]) if situation in rows else list(h["mechanical"])
    if stage < 2:
        out = [a for a in out if a not in h["stage2_answers"]]
    given = set(facts.get("holds") or ())
    for reason, row in table()["narrowing"].items():
        if row["human_too"] and situation in row["situations"] and (
                reason in given if row["cond"] == GIVEN else _CONDS[row["cond"]](facts, stage)):
            out = [a for a in out if a not in row["removes"]]
    if REPLAN in out and not facts.get("plan_done") and situation not in table()["leader_situations"].get(
            _key(max(stage, 2)), ()):
        # lifecycle.allowed_answers (D8): a human's replan needs a done plan at every stop — the plan-not-done row
        # above says it for the leader situations; 1.3.0 E2's human-evidence row (no leader seat) has replan too
        out.remove(REPLAN)
    return out


def answers(situation, facts):
    """The answers facts["seat"] may give at this stop, in the §6.3 row order."""
    seat = facts.get("seat")
    if seat == LEADER:
        return _leader(situation, facts)[0]
    if seat == HUMAN:
        return _human(situation, facts)
    raise ValueError(f"unknown seat {seat!r} (one of {', '.join(SEATS)})")


# --- level -------------------------------------------------------------------------------------------------------

def _not_reproduced(situation, facts, stage):
    nr = table()["not_reproduced"]
    sw = _switched(facts, stage)
    if sw is not None and sw["not_reproduced"] is False:
        return False                    # 1.2.0 D1: the leader judges it (risk-to-leader)
    return stage >= nr["from_stage"] and situation == nr["situation"] and facts.get("mode") in nr["modes"] and \
        bool(facts.get("repro_not_red"))


def _target_key(where):
    """driver._target_key: a role's `where`, compared loosely (case, spacing, parenthesised details)."""
    text = re.sub(r"\([^()]*\)", " ", str(where or "")).lower()
    return " ".join(text.split())


def _same_target(irr, category, where):
    """driver._same_target: a human answered continue to a role code of this category with the same target."""
    key = _target_key(where)
    if not key:
        return False
    humans = {(a["category"], a["code"]) for a in irr.get("approved") or () if a.get("who") == HUMAN}
    return any(d.get("source") == table()["risk"]["after_merge"]["source"] and d["category"] == category
               and (d["category"], d["code"]) in humans and _target_key(d.get("where")) == key
               for d in irr.get("detected") or ())


def _not_asked(facts, irr, category, code):
    """driver._detect's `why`: a human-decision role code the engine approves without asking, or None."""
    na = table()["irreversible"]["not_asked"]
    item = facts.get("item") or {}
    by = item.get("by") if item.get("by") in ("engine", na["by"]) else "engine"
    if by == na["by"]:
        return na["by"]
    if code == na["in_repo_deletion_code"] and facts.get("deleted_in_repo"):
        return "in-repo-deletion"
    if na["same_target"] and _same_target(irr, category, str(item.get("where") or "")[:500]):
        return "same-target"
    return None


def _irreversible_level(facts, stage):
    """driver._detect read through lifecycle.unapproved_irreversible: is a human asked about this change? An earlier
    record of the same (category, code, path) stays as it was (its own level) unless only the engine approved it."""
    irr_t = table()["irreversible"]
    if stage < irr_t["from_stage"]:
        return _level("engine")
    category, code, path = facts["category"], facts.get("code"), facts.get("path")
    value = grade(category, facts.get("rule"), facts.get("levels"))[0]
    asks = irr_t["grades"][value] >= _level(HUMAN)
    irr = facts.get("irreversible") or {}
    key = (category, code, path)
    mine = [a for a in irr.get("approved") or () if (a.get("category"), a.get("code"), a.get("path")) == key]
    why = _not_asked(facts, irr, category, code) if code is not None and asks and facts.get("item") is not None \
        else None
    prior = next((d for d in irr.get("detected") or () if (d.get("category"), d.get("code"), d.get("path")) == key),
                 None)
    if prior is not None and (why is not None or not mine or any(a.get("who") != "engine" for a in mine)):
        asks = irr_t["grades"].get(prior.get("level"), 0) >= _level(HUMAN) and not mine     # kept as it was
    elif prior is None:
        asks = asks and why is None and not mine
    return _level(HUMAN) if asks else _level("engine")


NO_CALL = "no-leader-call"


def to_human(situation, facts):
    """1.2.0 D1: why a stop goes to a human before the leader's facts are read (driver._leader_turn) — NO_CALL (below
    stage 2, outside the stage's leader situations or answer schemas, a row of escalate only — D9), the table's
    not_reproduced `becomes` (readiness E4 rule 2: facts stage, mode, repro_not_red), or None: the leader's narrowing
    decides (level)."""
    stage = _stage(facts)
    if situation not in codes.StopReason.values():
        raise ValueError(f"unknown stop reason {situation!r}")
    if stage < 2 or situation not in table()["leader_situations"][_key(stage)]:
        return NO_CALL
    if _leader_static(situation, stage) == [ESCALATE]:
        return NO_CALL
    if _not_reproduced(situation, facts, stage):
        return table()["not_reproduced"]["becomes"]
    if situation not in table()["leader_schemas"][_key(stage)]:
        return NO_CALL
    return None


def level(situation, facts):
    """Who decides: 0 the engine, 2 the leader, 3 a human — today's answer.

    A stop reason: 3 below stage 2, outside the stage's leader situations, where the leader seat could only escalate
    (static, or after narrowing — D9), and at a not-reproduced on-fail-exceeded (readiness E4); else 2. The caps and
    the budget are not judged here. "risk": the plan-gate's risk-high analysis (0 when the risk is not high).
    "irreversible": one detected change — 3 when a human is asked."""
    stage = _stage(facts)
    if situation == RISK:
        return _risk_level(facts.get("analysis"), facts, stage)
    if situation == IRREVERSIBLE:
        return _irreversible_level(facts, stage)
    if to_human(situation, facts) is not None:
        return _level(HUMAN)
    if _leader(situation, facts)[0] == [ESCALATE]:
        return _level(HUMAN)
    return _level(LEADER)


def large(situation, answer):
    """1.2.0 L10: the kind of large decision a leader answer is (table `large.answers`), or None. A kind with a
    `large_when` fact is large only when it holds — the caller's (prbody: the deferred rows, the analysis risk, the
    finding's disposition)."""
    return table()["large"]["answers"].get(situation, {}).get(answer)


def large_kinds():
    """Every kind of large decision, in table order (each once)."""
    out = []
    for row in table()["large"]["answers"].values():
        out += [k for k in row.values() if k not in out]
    return out


def large_shown_by(kind):
    """1.2.0 L10: the PR line kind (prbody Disclosure: leader-skip, deferred-row, risk-high, major-accepted — a major-finding line re-kinded) that already names a large decision of `kind`, or None."""
    return table()["large"]["shown_by"].get(kind)


def large_when(kind):
    """1.2.0 L10: the fact a large `kind` needs (table `large.when`), or None (every such answer is large)."""
    return table()["large"]["when"].get(kind)
