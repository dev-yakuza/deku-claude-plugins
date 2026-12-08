"""1.2.0 P-d: policy.judgment gives today's answers — equivalence matrices against the four places it repeats.

Each matrix asks the old code and policy.judgment the same question with the same facts and compares the answers
(a ValueError where the old code raises one). Mismatches: 0. Where today's places already answer one case
differently, `Disagreements` pins it (not fixed here — D1 keeps them, ③-d decides).

  matrix          old code                                                   cells
  Leader          leader.allowed_answers (.answers, .narrowed,               stage 2–4 × leader situation × the
                  .human_answers, .escalate_only) — the codes.NARROWING      condition cells of test_leader × mode /
                  rules; risk-high (leader.risk_after_merge_only,            marker; plan-gate: analysis risk ×
                  risk_is_leaders, codes.HUMAN_RISK_KINDS); close-risk       risk_kinds × risk_scope × irreversible ×
                  (leader._close_risk); statemachine.stop_status             type / split / prerequisite × bug;
                                                                             blocked: developer start × committed
                                                                             analysis; stage 3: templates, skip,
                                                                             follow-ups, defer
  Human           lifecycle.allowed_answers                                  stage 1–4 × every stop reason × plan
                                                                             done × developer start × soft answer ×
                                                                             budget stop
  Stops           statemachine.stop_status (needs_human) for every stop      stage 1–4 × stop reason
                  without a leader call; driver._is_not_reproduced
  Risk            stage 1: acparse.plan_rule_stop; stage ≥ 2: the Leader     analysis × stage
                  matrix's risk-high narrowing
  Irreversible    repoconfig.RepoConfig.irreversible_level (grade);          category × code / path rule × level
                  driver._detect then lifecycle.unapproved_irreversible       settings × by × in-repo deletion ×
                  (is a human asked)                                          target × earlier detection / approval
  TableIsRead     each value of data/policy/judgment.json changed alone      a matrix finds a mismatch
                  makes a matrix fail

The conditions that are not a judgment (counts, templates, rerun targets, defer, skippable steps, follow-ups) reach
policy.judgment as `holds`: the test reads them from leader's own condition functions (wrapped, not replaced) — the
caller computes them today and after D1. No LLM, no network, no git.
"""

import copy
import functools
import itertools
import unittest
from types import SimpleNamespace
from unittest import mock

from gxengine import acparse, codes, defaults, driver, leader, lifecycle, prbody, repoconfig, statemachine
from gxengine.policy import judgment as J
from tests import test_leader as TL
from tests import test_leader_stage3 as TL3
from tests.helpers.switches import pinned

SR = codes.StopReason
N = codes.NarrowReason
RK = codes.RiskKind
HUMAN_AFTER_MERGE = "human-after-merge"
GIVEN = frozenset(r for r, row in J.table()["narrowing"].items() if row["cond"] == J.GIVEN)
MARKS = (("attended", False), ("unattended", False), ("unattended", True))
KINDS = (None, [], [RK.TOUCHES_SECURITY.value], [RK.PUBLIC_API_BREAK.value],
         [RK.PERSONAL_DATA.value, RK.DATA_MIGRATION.value], [RK.OTHER.value], [RK.PREREQUISITE_OPEN.value])
AFTER_MERGE_ITEM = {"source": "role-code", "by": HUMAN_AFTER_MERGE, "category": "external-side-effect",
                    "code": "deploy-or-release", "path": None, "level": "human-decision"}
IRREVERSIBLE_STATES = (
    None, {"detected": [], "approved": []},
    {"detected": [AFTER_MERGE_ITEM], "approved": []},
    {"detected": [AFTER_MERGE_ITEM, dict(AFTER_MERGE_ITEM, by="engine")], "approved": []},
    {"detected": [dict(AFTER_MERGE_ITEM, source="path-rule", code=None, path="db/x.sql")], "approved": []},
)
COMMITTED = (None, "unreadable", {"risk": "low"}, {"risk": "high"}, {})
BUG_ISSUES = (None, {"evidence": ["label bug"], "repro_templates": []},
              {"evidence": ["label bug"], "repro_templates": [t["name"] for t in TL3.ALL_TEMPLATES]})


def _close_risk_old(committed):
    """leader._close_risk on a committed analysis (None = no analysis.md, "unreadable" = it does not parse)."""
    r = SimpleNamespace(ctx=None, paths=SimpleNamespace(issue=TL.ISSUE), stage=3)

    def fact(name, fn, *args):
        return "H" if name == "head" else (None if committed is None else "text", None)

    parsed = committed if isinstance(committed, dict) else None
    with mock.patch.object(leader, "_fact", fact), \
            mock.patch.object(leader, "_analysis_at", lambda r, head, required: parsed):
        return leader._close_risk(r)


def old_leader(sit, state, proc, step, stage, kw):
    """leader.allowed_answers with its condition functions wrapped: (Allowed or the ValueError, the given conditions,
    the bug fact)."""
    seen = {"applies": set(), "bug": False}
    real_nc, real_s3, real_bug = leader._narrow_conditions, leader._narrow_conditions_s3, leader.bug_blocks_plan

    def nc(*a, **k):
        out = real_nc(*a, **k)
        seen["applies"] = set(out)
        return out

    def s3(*a, **k):
        out = real_s3(*a, **k)
        seen["applies"] = set(out)
        return out

    def bug(*a, **k):
        seen["bug"] = real_bug(*a, **k)
        return seen["bug"]

    with mock.patch.object(leader, "_narrow_conditions", nc), mock.patch.object(leader, "_narrow_conditions_s3", s3), \
            mock.patch.object(leader, "bug_blocks_plan", bug):
        try:
            got = leader.allowed_answers(sit, state, proc, step, stage=stage, **kw)
        except ValueError as e:
            got = e
    return got, seen["applies"] & GIVEN, seen["bug"]


def facts_of(state, stage, kw, holds=(), bug=False, committed=None, seat=J.LEADER):
    return {"stage": stage, "seat": seat, "mode": kw.get("mode"), "decision_marker": kw.get("decision_marker"),
            "analysis": kw.get("analysis"), "irreversible": state.get("irreversible"),
            "close_allowed": statemachine.close_allowed(state),
            "committed_analysis": committed, "bug_without_repro": bug,
            "plan_done": leader._step_status(state, defaults.REPLAN_TARGET) == codes.StepStatus.DONE.value,
            "soft_answered": kw.get("soft_acknowledged"), "holds": sorted(holds)}


def _try(fn, *a):
    try:
        return fn(*a)
    except ValueError as e:
        return e


def same(a, b):
    if isinstance(a, Exception) or isinstance(b, Exception):
        return isinstance(a, Exception) and isinstance(b, Exception)
    return a == b


def old_level_of(sit, stage, al):
    """Who answers today: statemachine.stop_status, then driver._leader_turn's D9 (the leader seat could only
    escalate) — the caps and the budget aside."""
    if statemachine.stop_status(sit, stage) == codes.StepStatus.NEEDS_HUMAN.value:
        return 3
    if sit not in codes.leader_answer_schemas(stage):
        return 3
    return 3 if al.escalate_only else 2


def compare(rows, first=False):
    """rows: (function name, args, the old answer) → (cells, mismatches); `first`: stop at the first mismatch."""
    bad = []
    for name, args, want in rows:
        got = _try(getattr(J, name), *args)
        if not same(want, got):
            bad.append((name, args, want, got))
            if first:
                break
    return len(rows), bad


# --- the leader seat ---------------------------------------------------------------------------------------------

def _stage3_extra(sit, stage, kw):
    extra = {}
    if stage >= 3:
        extra["templates"] = TL3.ALL_TEMPLATES
        extra["skippable_steps"] = ["ux-review"]
        if sit == SR.PLAN_GATE.value:
            kw["analysis"].setdefault("safety_net", "none")
    return extra


FROZEN_REFACTOR = dict(TL3.REFACTOR, steps=[codes.PluginCommand.VERIFICATION_FROZEN.value, "transform", "done", "pr"])
ANALYSES = (("feature", False, False), ("bug", False, False), ("feature", True, False), ("feature", False, True),
            ("bug", True, True))


def leader_cells():
    """(stage, situation, state, proc, step, kw, committed analysis)."""
    for stage in (2, 3, 4):
        for sit in sorted(codes.leader_answer_schemas(stage)):
            step = TL.STEP_OF.get(sit, "design")
            for cond, (mode, marker) in itertools.product(TL.CONDITIONS, MARKS):
                proc, state, kw = TL._cell(sit, cond)
                kw.update(mode=mode, decision_marker=marker)
                kw.update(_stage3_extra(sit, stage, kw))
                yield stage, sit, state, proc, step, kw, None
            if stage >= 3:
                for change in (lambda s, k: k.update(skippable_steps=[]),
                               lambda s, k: s.update(followups=[{"key": f"D{i + 1}:00000000",
                                                                 "disposition": codes.DiscoveryDisposition.FOLLOWUP
                                                                 .value} for i in range(defaults.cap("followups"))]),
                               lambda s, k: s.update(deferred_rows=["R1"])):
                    proc, state, kw = TL._cell(sit, "base")
                    kw.update(_stage3_extra(sit, stage, kw))
                    change(state, kw)
                    yield stage, sit, state, proc, step, kw, None
        if stage >= 3:
            # 1.2.0 L2: limit-reached of each cap, the follow-ups cap of the round reached or not
            for limit, full in itertools.product(
                    ({"cap": "on-fail-rerun", "from": SR.ON_FAIL_EXCEEDED.value, "used": 1, "max": 1},
                     {"cap": "catalog-adds", "from": SR.STEP_ADD_LIMIT.value, "used": 3, "max": 3}), (False, True)):
                proc, state, kw = TL._cell(SR.LIMIT_REACHED.value, "base")
                kw.update(_stage3_extra(SR.LIMIT_REACHED.value, stage, kw), limit=limit)
                if full:
                    state["followups"] = [{"key": f"D{i + 1}:00000000", "disposition": codes.DiscoveryDisposition
                                           .FOLLOWUP.value} for i in range(defaults.cap("followups"))]
                yield stage, SR.LIMIT_REACHED.value, state, proc, "test", kw, None
        # blocked: developer start × committed analysis × marker × plan done
        for started, committed, (mode, marker), plan in itertools.product(
                (False, True, "absent"), COMMITTED, MARKS, ("base", "plan-not-done")):
            proc, state, kw = TL._cell(SR.BLOCKED.value, plan)
            if started == "absent":
                state.pop("developer_started", None)
            else:
                state["developer_started"] = started
            kw.update(mode=mode, decision_marker=marker, close_risk=_close_risk_old(committed))
            yield stage, SR.BLOCKED.value, state, proc, "design", kw, committed
        # plan-gate: the analysis and its risk
        risky = [("high", k, scope, irr) for k in KINDS for scope in (None, HUMAN_AFTER_MERGE)
                 for irr in IRREVERSIBLE_STATES]
        for (risk, kinds, scope, irr), (type_, split, prereq), (mode, marker), bug in itertools.product(
                [("low", None, None, None)] + risky, ANALYSES, MARKS, BUG_ISSUES):
            proc, state, kw = TL._cell(SR.PLAN_GATE.value, "base")
            if irr is not None:
                state["irreversible"] = copy.deepcopy(irr)
            kw["analysis"].update(type=type_, split=split, prerequisite_open=prereq, risk=risk)
            if kinds is not None:
                kw["analysis"]["risk_kinds"] = list(kinds)
            if scope is not None:
                kw["analysis"]["risk_scope"] = scope
            kw.update(mode=mode, decision_marker=marker, bug_issue=bug)
            kw.update(_stage3_extra(SR.PLAN_GATE.value, stage, kw))
            yield stage, SR.PLAN_GATE.value, state, proc, "plan", kw, None
        if stage >= 3:
            # every type × safety_net × changes × usable templates (the given template conditions)
            for (type_, net), changes, templates in itertools.product(
                    sorted(codes.TYPE_TEMPLATES), (None, codes.Changes.TESTS_ONLY.value),
                    (TL3.ALL_TEMPLATES, [], [TL3.FEATURE], [TL3.REFACTOR, TL3.SAFETY_NET], [FROZEN_REFACTOR])):
                proc, state, kw = TL._cell(SR.PLAN_GATE.value, "base")
                kw["analysis"].update(type=type_, safety_net=net, changes=changes)
                kw.update(templates=templates, skippable_steps=["ux-review"])
                yield stage, SR.PLAN_GATE.value, state, proc, "plan", kw, None
        # no rerun target: a procedure with nothing to run again before the stop (test_leader / test_leader_stage3)
        plan, pr = TL._step("plan", check="plan-gate"), TL._step("pr", op="create-pr")
        for sit, steps in ((SR.DONE_GATE.value, [plan, TL._step("done", check="done-gate"), pr]),
                           (SR.PR_REVIEW.value, [plan, pr])):
            if sit not in codes.leader_answer_schemas(stage):
                continue
            proc = TL.PR.Procedure(TL.proc_dict(steps))
            state = TL.store.new_state(TL.ISSUE, 1, proc.step_ids, "a" * 40)
            yield stage, sit, state, proc, steps[-2]["id"] if sit == SR.DONE_GATE.value else "pr", \
                {"mode": "attended", "decision_marker": False, "soft_acknowledged": False}, None


@functools.lru_cache(maxsize=None)
def leader_rows():
    rows = []
    for stage, sit, state, proc, step, kw, committed in leader_cells():
        al, holds, bug = old_leader(sit, state, proc, step, stage, kw)
        f = facts_of(state, stage, kw, holds, bug, committed)
        if isinstance(al, Exception):
            rows += [("answers", (sit, f), al), ("narrowed", (sit, f), al)]
            continue
        human = kw["limit"]["from"] if kw.get("limit") else sit               # 1.2.0 L2: limit-reached's human row
        hf = dict(f, seat=J.HUMAN)
        if human != sit:
            hf["holds"] = [h for h in hf["holds"] if human in codes.NARROWING_SITUATIONS.get(h, ())]
        rows += [("answers", (sit, f), al.answers), ("narrowed", (sit, f), al.narrowed),
                 ("answers", (human, hf), al.human_answers),   # D17: the human row, both places
                 ("level", (sit, f), old_level_of(sit, stage, al))]
        if sit == SR.PLAN_GATE.value:
            high = kw["analysis"].get("risk") == codes.Risk.HIGH.value
            rows.append(("level", (J.RISK, f), 3 if N.RISK_HIGH.value in dict(al.narrowed) else 2 if high else 0))
    return tuple(rows)


# --- the human seat ----------------------------------------------------------------------------------------------

@functools.lru_cache(maxsize=None)
def human_rows():
    rows = []
    proc = TL.PR.Procedure(copy.deepcopy(TL.FULL))
    for stage, reason in itertools.product((1, 2, 3, 4), sorted(SR.values()) + ["no-such-reason"]):
        for plan, started, soft, budget in itertools.product((True, False), (False, True, "absent"), (False, True),
                                                             (None, "budget_usd", "attempts")):
            _, state, _ = TL._cell(SR.BLOCKED.value, "base" if plan else "plan-not-done")
            if started == "absent":
                state.pop("developer_started", None)
            else:
                state["developer_started"] = started
            if budget is not None:
                state["stop"] = {"reason": reason, "step": "test", "cap": budget}
            rows.append(_human_row(reason, state, stage, soft, proc))
    # 1.2.0 H1: a removal request of a step a skip may name (the catalog added it) or may not (a template step)
    for stage, (step, source) in itertools.product((3, 4), (("review", None), ("review", "role-request"),
                                                            ("review", "mandatory-rule"), ("nope", "role-request"))):
        _, state, _ = TL._cell(SR.BLOCKED.value, "base")
        statemachine._sstep(state, "review")["status"] = "pending"
        state["requests"] = [{"from_step": "design", "from_attempt": 1, "op": "remove", "step": step,
                              "trigger": "scope-question", "note": "", "outcome": "pending", "reason": "removal"}]
        state["catalog_adds"] = [{"step": step, "source": source}] if source else []
        rows.append(_human_row(SR.STEP_REMOVAL_REQUEST.value, state, stage, False, proc))
    return tuple(rows)


def _human_row(reason, state, stage, soft, proc):
    want = _try(lifecycle.allowed_answers, reason, state, stage, soft, proc)
    f = {"stage": stage, "seat": J.HUMAN, "close_allowed": statemachine.close_allowed(state),
         "plan_done": lifecycle._plan_done(state), "soft_answered": soft,
         "costless_budget_stop": lifecycle.budget_stop_at_costless_step(state, proc)}
    if reason == SR.STEP_REMOVAL_REQUEST.value and not lifecycle.skippable_steps(state):
        f["holds"] = [N.NO_SKIPPABLE_STEP.value]      # 1.2.0 H1: the given condition the human's row reads (the caller's)
    return ("answers", (reason, f), want)


# --- stops without a leader call, not-reproduced, the stage-1 risk rule ------------------------------------------

@functools.lru_cache(maxsize=None)
def stop_rows():
    rows = []
    for stage, reason in itertools.product((1, 2, 3, 4), sorted(SR.values())):
        rows.append(("_leader_static", (reason, stage), list(statemachine.leader_static_answers(reason, stage))))
        if stage >= 2 and reason in codes.leader_answer_schemas(stage):
            continue                                        # the leader rows
        want = 3 if statemachine.stop_status(reason, stage) == codes.StepStatus.NEEDS_HUMAN.value else None
        rows.append(("level", (reason, {"stage": stage}), want))
    for risk, kinds in itertools.product(("low", "high"), KINDS):
        an = {"type": "feature", "split": False, "prerequisite_open": False, "risk": risk, "risk_kinds": kinds}
        rows.append(("level", (J.RISK, {"stage": 1, "analysis": an}), 3 if acparse.plan_rule_stop(an) else 0))
    return tuple(rows)


@functools.lru_cache(maxsize=None)
def not_reproduced_rows():
    rows = []
    for stage, sit, mode, step_id, repro, detail in itertools.product(
            (2, 3, 4), (SR.ON_FAIL_EXCEEDED.value, SR.BLOCKED.value), codes.RunMode.values(),
            ("test", None, "nope"), (True, False), (codes.CheckFailedReason.REPRO_NOT_RED.value, "other")):
        proc, state, kw = TL._cell(sit, "base")
        for s in state["steps"]:
            s["detail"] = detail
        cmd = {"plugin": codes.PluginCommand.REPRO_RED.value} if repro else {"cmd": "true"}
        env = SimpleNamespace(stage=stage, mode=mode, proc=proc, state=state, commands={"test": cmd},
                              config=SimpleNamespace(command=lambda name, c=cmd: c,     # 1.2.0 K1: risk-to-leader
                                                     raw={"features": pinned()}))     # (on by default) written off
        old = driver._is_not_reproduced(env, sit, step_id)
        kw.update(mode=mode)
        al, holds, bug = old_leader(sit, state, proc, TL.STEP_OF[sit], stage, kw)
        fact = step_id == "test" and repro and detail == codes.CheckFailedReason.REPRO_NOT_RED.value
        rows.append(("level", (sit, dict(facts_of(state, stage, kw, holds, bug), repro_not_red=fact)),
                     3 if old else old_level_of(sit, stage, al)))
    return tuple(rows)


@functools.lru_cache(maxsize=None)
def kind_rows():
    """kind_level against the two classifications it puts in one table."""
    rows = []
    for kind, stage in itertools.product(sorted(RK.values()) + sorted(codes.IRREVERSIBLE_CODE_CATEGORY) + ["x"],
                                         (1, 2, 3, 4)):
        if kind in RK.values():
            want = 3 if kind in codes.HUMAN_RISK_KINDS or stage < codes.STAGE4 else 2
        elif kind in codes.IRREVERSIBLE_CODE_CATEGORY:
            lv = defaults.IRREVERSIBLE_DEFAULT_LEVEL[codes.IRREVERSIBLE_CODE_CATEGORY[kind]]
            want = 3 if stage >= 3 and lv == codes.IrreversibleLevel.HUMAN_DECISION.value else 0
        else:
            want = None
        rows.append(("kind_level", (kind, stage), want))
    return tuple(rows)


# --- irreversible ------------------------------------------------------------------------------------------------

CATEGORIES = tuple(codes.IrreversibleCategory.values())
GRADES = tuple(codes.IrreversibleLevel.values())
WHERE = "WordApp 서버 (words 테이블)"


@functools.lru_cache(maxsize=None)
def grade_rows():
    rows = []
    for cat in CATEGORIES + ("no-such-category",):
        rules = [None, {"kind": "irreversible", "category": cat, "globs": ["db/**"]},
                 {"kind": "risk", "category": cat, "globs": ["db/**"]},
                 {"kind": "irreversible", "category": "other", "globs": ["db/**"]}]
        rules += [{"kind": "irreversible", "category": cat, "globs": ["db/**"], "level": g} for g in GRADES]
        for rule, levels in itertools.product(rules, [None, {}] + [{cat: g} for g in GRADES]):
            cfg = SimpleNamespace(raw={} if levels is None else {"irreversible_levels": levels})
            rows.append(("grade", (cat, rule, levels), _try(repoconfig.RepoConfig.irreversible_level, cfg, cat, rule)))
    return tuple(rows)


def _prior_states(cat, code, path):
    """Earlier irreversible records of one (category, code, path) — at either level (the settings may change)."""
    key = {"category": cat, "code": code, "path": path}
    other = {"category": cat, "code": "other-code", "path": None, "level": "human-decision", "source": "role-code",
             "where": "wordapp   서버 (x)"}
    yield {"detected": [], "approved": []}
    yield {"detected": [], "approved": [dict(key, who="human", at=1)]}
    for lv in ("human-decision", "notify"):
        det = dict(key, level=lv, source="role-code" if code else "path-rule", where="wordapp 서버", by="engine")
        yield {"detected": [det], "approved": []}
        yield {"detected": [det], "approved": [dict(key, who="human", at=1)]}
        yield {"detected": [det], "approved": [dict(key, who="engine", at=1, why="same-target")]}
        yield {"detected": [det], "approved": [dict(key, who="engine", at=1), dict(key, who="human", at=2)]}
    yield {"detected": [other], "approved": [{"category": cat, "code": "other-code", "path": None, "who": "human"}]}
    yield {"detected": [other], "approved": [{"category": cat, "code": "other-code", "path": None, "who": "engine"}]}


def item_cells():
    for cat in CATEGORIES:
        for code in [c for c, k in sorted(codes.IRREVERSIBLE_CODE_CATEGORY.items()) if k == cat] + [None]:
            path = None if code else "db/x.sql"
            rule = None if code else {"kind": "irreversible", "category": cat, "globs": ["db/**"]}
            items = [None] if code is None else [{"where": WHERE, "by": b} for b in
                                                  ("engine", HUMAN_AFTER_MERGE, None, "junk")] + [
                {"where": "", "by": "engine"}]
            for levels, item, deleted in itertools.product(
                    (None, {cat: "human-decision"}, {cat: "notify"}), items, (0, 3)):
                for prior in _prior_states(cat, code, path):
                    yield cat, code, path, rule, levels, item, deleted, prior


@functools.lru_cache(maxsize=None)
def item_rows():
    rows = []
    for cat, code, path, rule, levels, item, deleted, prior in item_cells():
        state = {"irreversible": copy.deepcopy(prior)}
        env = SimpleNamespace(state=state, log=lambda *a, **k: None)
        level = repoconfig.RepoConfig.irreversible_level(
            SimpleNamespace(raw={} if levels is None else {"irreversible_levels": levels}), cat, rule)
        with mock.patch.object(driver, "_in_repo_deletion", lambda env, where: deleted):
            driver._detect(env, cat, level, code, path, "s", 1, item=item)
        asked = {(d["category"], d["code"], d["path"]) for d in lifecycle.unapproved_irreversible(state)}
        f = {"category": cat, "code": code, "path": path, "rule": rule, "levels": levels, "item": item,
             "deleted_in_repo": deleted, "irreversible": prior}
        for stage in (3, 4):
            rows.append(("level", (J.IRREVERSIBLE, dict(f, stage=stage)), 3 if (cat, code, path) in asked else 0))
        rows.append(("level", (J.IRREVERSIBLE, dict(f, stage=2)), 0))     # stage < 3 detects nothing (E22)
    return tuple(rows)


MATRICES = {"leader": leader_rows, "human": human_rows, "stops": stop_rows, "not-reproduced": not_reproduced_rows,
            "kinds": kind_rows, "grade": grade_rows, "irreversible": item_rows}


# --- tests -------------------------------------------------------------------------------------------------------

class Table(unittest.TestCase):
    """data/policy/judgment.json holds today's values (the codes / defaults / lifecycle / leader constants)."""

    def test_answer_tables(self):
        t = J.table()
        for stage in (1, 2, 3, 4):
            self.assertEqual({k: tuple(v) for k, v in t["answers"][J._key(stage)].items()},
                             codes.allowed_answers_table(stage))
        self.assertEqual(set(t["leader_situations"]["2"]), codes.LEADER_SITUATIONS)
        self.assertEqual(set(t["leader_situations"]["3"]), codes.STAGE3_LEADER_SITUATIONS)
        self.assertEqual(set(t["leader_schemas"]["2"]), set(codes.LEADER_ANSWER_SCHEMAS))
        self.assertEqual(set(t["leader_schemas"]["3"]), set(codes.STAGE3_LEADER_ANSWER_SCHEMAS))
        self.assertEqual({k: tuple(v) for k, v in t["leader_removed"].items()}, codes.LEADER_REMOVED_ANSWERS)
        h = t["human"]
        self.assertEqual(set(h["escalate_only"]), lifecycle.ESCALATE_ONLY)
        self.assertEqual(tuple(h["mechanical"]), lifecycle.MECHANICAL_ANSWERS)
        self.assertEqual(set(h["stage2_answers"]), lifecycle.STAGE2_ANSWERS)

    def test_narrowing_rows(self):
        rows = J.table()["narrowing"]
        self.assertEqual(list(rows), list(codes.NARROWING))
        for r, row in rows.items():
            with self.subTest(reason=r):
                self.assertEqual(tuple(row["removes"]), codes.NARROWING[r])
                self.assertEqual(tuple(row["situations"]), codes.NARROWING_SITUATIONS[r])
                self.assertEqual(row.get("field"), codes.NARROWING_FIELDS.get(r))
                self.assertIn(row["cond"], set(J._CONDS) | {J.GIVEN})
        self.assertEqual({r for r, row in rows.items() if row["human_too"]},
                         set(leader.HUMAN_NARROWING) | {N.DEVELOPER_STARTED.value})

    def test_one_table_of_kinds(self):
        kinds = J.table()["kinds"]
        risk = {k: row["level"] for k, row in kinds.items() if row["family"] == J.RISK}
        self.assertEqual(set(risk), set(RK.values()))
        self.assertEqual({k for k, lv in risk.items() if lv == 3}, codes.HUMAN_RISK_KINDS)
        self.assertEqual({k: row["category"] for k, row in kinds.items() if row["family"] == J.IRREVERSIBLE},
                         codes.IRREVERSIBLE_CODE_CATEGORY)
        irr = J.table()["irreversible"]
        self.assertEqual(irr["categories"], defaults.IRREVERSIBLE_DEFAULT_LEVEL)
        self.assertEqual(tuple(irr["order"]), defaults.IRREVERSIBLE_LEVEL_ORDER)
        self.assertEqual(irr["not_asked"]["by"], driver.IRR_HUMAN_AFTER_MERGE)
        self.assertEqual(J.table()["risk"]["after_merge"]["risk_scope"], leader.IRR_HUMAN_AFTER_MERGE)
        self.assertEqual(J.table()["risk"]["leader_kinds_from_stage"], codes.STAGE4)
        self.assertEqual(tuple(J.table()["not_reproduced"]["modes"]), defaults.BUG_GUARD_MODES)

    def test_large_decisions(self):
        """1.2.0 L10: every large answer is an answer of its situation (stage 3), a split is a replan that may
        defer, the `when` facts are the three the PR reads, `shown_by` names known kinds."""
        t = J.table()["large"]
        rows = J.table()["answers"]["3"]
        for situation, row in t["answers"].items():
            for answer, kind in row.items():
                with self.subTest(situation=situation, answer=answer):
                    self.assertIn(answer, rows[situation])
                    self.assertEqual(J.large(situation, answer), kind)
                    if kind == "split":
                        self.assertEqual(answer, codes.LeaderAnswer.REPLAN.value)
                        self.assertIn(situation, J.table()["narrowing"]["defer-used"]["situations"])
        self.assertEqual(J.large_kinds(), ["step-skipped", "steps-declined", "past-limit", "split",
                                           "soft-budget-continue", "risk-accepted", "major-accepted"])
        self.assertEqual({k: J.large_when(k) for k in J.large_kinds() if J.large_when(k)},
                         {"split": "deferred-rows", "risk-accepted": "risk-high", "major-accepted": "finding-accepted"})
        self.assertLessEqual(set(t["shown_by"]), set(J.large_kinds()))
        self.assertIsNone(J.large(SR.PLAN_GATE.value, codes.LeaderAnswer.ESCALATE.value))
        self.assertIsNone(J.large("no-such-stop", "skip"))
        self.assertIsNone(J.large_shown_by("past-limit"))

    def test_bad_facts(self):
        for situation, facts in ((SR.BLOCKED.value, {"stage": 0}), (SR.BLOCKED.value, {"stage": True}),
                                 ("no-such-stop", {"stage": 2})):
            with self.subTest(situation=situation, facts=facts), self.assertRaises(ValueError):
                J.level(situation, facts)
        leader_f = {"stage": 2, "seat": J.LEADER, "mode": "attended"}
        for facts in ({"stage": 2, "seat": "nobody"}, dict(leader_f, holds=[N.RISK_HIGH.value]),
                      dict(leader_f, holds=["nope"]), dict(leader_f, mode="nope"), dict(leader_f, stage=1)):
            with self.subTest(facts=facts), self.assertRaises(ValueError):
                J.answers(SR.BLOCKED.value, facts)


class Matrices(unittest.TestCase):
    MIN = {"leader": 20000, "human": 5000, "stops": 100, "not-reproduced": 140, "kinds": 80, "grade": 140,
           "irreversible": 5000}

    def test_every_matrix(self):
        for name, rows in MATRICES.items():
            with self.subTest(matrix=name):
                n, bad = compare(rows())
                self.assertGreaterEqual(n, self.MIN[name], "too few cells")
                self.assertEqual(bad[:3], [], f"{len(bad)} of {n} cells differ")

    def test_every_answer_is_reached(self):
        """The matrices are not one-sided: each level and each judged narrowing occurs in them."""
        levels = {(a[0], w) for name, a, w in leader_rows() + item_rows() + stop_rows() if name == "level"
                  and not isinstance(w, Exception)}
        self.assertTrue({(SR.PLAN_GATE.value, 2), (SR.PLAN_GATE.value, 3), (SR.BLOCKED.value, 2),
                         (J.RISK, 0), (J.RISK, 2), (J.RISK, 3), (J.IRREVERSIBLE, 0), (J.IRREVERSIBLE, 3),
                         (SR.IRREVERSIBLE_CHANGE.value, 3)} <= levels, levels)
        judged = {r for name, a, w in leader_rows() if name == "narrowed" and not isinstance(w, Exception)
                  for r, _ in w}
        want = {r for r, row in J.table()["narrowing"].items() if row["cond"] != J.GIVEN}
        self.assertEqual(want - judged, set())
        self.assertEqual(GIVEN - judged - {N.TYPE_NOT_FEATURE.value}, set())


class TableIsRead(unittest.TestCase):
    """Each value of the table changed alone makes one of the matrices fail (the module reads it, nothing is
    hard-coded beside it)."""

    EDITS = (
        ("levels", "leader", 1),
        ("answers/3", "plan-gate", ["plan", "close-as-decided", "escalate"]),
        ("answers/2", "base-red", ["escalate"]),
        ("answers/1", "done-gate", ["approve", "escalate"]),
        ("leader_situations", "3", sorted(set(codes.STAGE3_LEADER_SITUATIONS) - {"step-add-limit"})),
        ("leader_schemas", "3", sorted(set(codes.STAGE3_LEADER_ANSWER_SCHEMAS) - {"pr-review"})),
        ("leader_removed", "base-red", []),
        ("human", "escalate_only", sorted(lifecycle.ESCALATE_ONLY - {"absolute-limit"})),
        ("human", "mechanical", ["escalate"]),
        ("human", "stage2_answers", []),
        ("human", "costless_budget_stop", ["escalate"]),
        ("narrowing/risk-high", "removes", ["plan"]),
        ("narrowing/type-not-feature", "when", {"plan-gate": [2, 3]}),
        ("narrowing/unattended-no-decision-marker", "when", {"plan-gate": [2, None]}),
        ("narrowing/plan-not-done", "human_too", False),
        ("narrowing/soft-budget-rerun-used", "human_too", False),
        ("narrowing/no-skippable-step", "human_too", False),
        ("narrowing/developer-started", "when", {"blocked": [4, None]}),
        ("narrowing/defer-used", "field_needs", "continue"),
        ("narrowing/followup-cap", "field", None),
        ("narrowing/close-risk", "situations", ["done-gate"]),
        ("narrowing/bug-without-repro-red", "cond", "split"),
        ("kinds/touches-security", "level", 3),
        ("kinds/breaking-api", "category", "external-side-effect"),
        ("risk", "leader_kinds_from_stage", 3),
        ("risk", "no_kinds_level", 2),
        ("risk/after_merge", "by", "engine"),
        ("risk/after_merge", "from_stage", 4),
        ("risk/after_merge", "risk_scope", "other"),
        ("risk/after_merge", "source", "path-rule"),
        ("risk", "close_unless", "high"),
        ("irreversible/categories", "hard-to-revert", "human-decision"),
        ("irreversible", "order", ["notify", "proceed", "human-decision"]),
        ("irreversible/grades", "notify", 3),
        ("irreversible/not_asked", "by", "engine"),
        ("irreversible/not_asked", "in_repo_deletion_code", "iac-apply"),
        ("irreversible/not_asked", "same_target", False),
        ("irreversible", "from_stage", 4),
        ("not_reproduced", "from_stage", 4),
        ("not_reproduced", "situation", SR.BLOCKED.value),
        ("not_reproduced", "modes", ["attended"]),
    )

    def run_with(self, where, key, value):
        t = copy.deepcopy(J.table())
        row = t
        for k in where.split("/"):
            row = row[k]
        if value is None:
            row.pop(key)
        else:
            row[key] = value
        with mock.patch.object(J, "_TABLE", [t]):
            return any(compare(rows(), first=True)[1] for rows in MATRICES.values())

    def test_each_edit_is_seen(self):
        for where, key, value in self.EDITS:
            with self.subTest(where=where, key=key):
                self.assertTrue(self.run_with(where, key, value), "the change was not seen")


class Disagreements(unittest.TestCase):
    """Where today's places already decide one case differently — pinned with the old code, not fixed (③-d decides).
    The policy answer equals the old answer in every one of them."""

    def test_x1_risk_kinds_and_irreversible_codes(self):
        """X1 (coupling-measurements §2.6): the two classifications name the same kind of change at different
        levels — an incompatible API change is a human's as a risk kind and only notify as an irreversible code; a
        data migration likewise. Only the external publish / deploy pair agrees."""
        pairs = ((RK.PUBLIC_API_BREAK.value, "breaking-api", 3, 0),
                 (RK.DATA_MIGRATION.value, "destructive-migration", 3, 0),
                 (RK.DATA_MIGRATION.value, "data-transform", 3, 0),
                 (RK.DATA_MIGRATION.value, "storage-format-change", 3, 0),
                 (RK.DATA_MIGRATION.value, "migration-file", 3, 0),
                 (RK.EXTERNAL_PUBLISH.value, "deploy-or-release", 3, 3))
        for risk, irr, risk_level, irr_level in pairs:
            with self.subTest(risk=risk, irreversible=irr):
                self.assertEqual(risk in codes.HUMAN_RISK_KINDS, risk_level == 3)
                default = defaults.IRREVERSIBLE_DEFAULT_LEVEL[codes.IRREVERSIBLE_CODE_CATEGORY[irr]]
                self.assertEqual(default == codes.IrreversibleLevel.HUMAN_DECISION.value, irr_level == 3)
                self.assertEqual((J.kind_level(risk, 4), J.kind_level(irr, 4)), (risk_level, irr_level))

    def test_x2_close_risk_ignores_risk_kinds(self):
        """X2: from stage 4 a risk-high analysis of a leader's kind is the leader's to plan (risk_is_leaders), but a
        blocked stop of the same Issue keeps close-as-decided from the leader (_close_risk reads `risk` only)."""
        an = {"type": "feature", "split": False, "prerequisite_open": False, "risk": "high",
              "risk_kinds": [RK.TOUCHES_SECURITY.value]}
        self.assertTrue(leader.risk_is_leaders(an))
        self.assertTrue(_close_risk_old(an))
        self.assertEqual(J.level(J.RISK, {"stage": 4, "analysis": an}), 2)
        f = {"stage": 4, "seat": J.LEADER, "mode": "attended", "close_allowed": True, "plan_done": True,
             "committed_analysis": an}
        self.assertIn(N.CLOSE_RISK.value, dict(J.narrowed(SR.BLOCKED.value, f)))

    def test_x3_after_merge_lift_reads_by_not_the_outcome(self):
        """X3: the risk after-merge rule lifts a high risk only when every irreversible item is a role code marked
        `by: human-after-merge`; an item the engine also did not ask (an in-repo deletion, a same target) or a path
        rule at notify — level 0 as an irreversible change — keeps the risk a human's."""
        an = {"type": "feature", "split": False, "prerequisite_open": False, "risk": "high",
              "risk_scope": HUMAN_AFTER_MERGE}
        deletion = {"detected": [dict(AFTER_MERGE_ITEM, by="engine", code="resource-deletion", where="assets/")],
                    "approved": [{"category": "external-side-effect", "code": "resource-deletion", "path": None,
                                  "who": "engine", "why": "in-repo-deletion"}]}
        notify_rule = {"detected": [{"source": "path-rule", "category": "hard-to-revert", "code": None,
                                     "path": "db/x.sql", "level": "notify"}], "approved": []}
        for irr in (deletion, notify_rule):
            with self.subTest(irreversible=irr):
                self.assertFalse(leader.risk_after_merge_only({"irreversible": irr}, an))
                item = irr["detected"][0]
                self.assertEqual(J.level(J.IRREVERSIBLE, {"stage": 3, "category": item["category"],
                                                          "code": item["code"], "path": item["path"],
                                                          "irreversible": irr,
                                                          "item": {"where": "assets/", "by": "engine"}
                                                          if item["code"] else None, "deleted_in_repo": 5}), 0)
                self.assertEqual(J.level(J.RISK, {"stage": 3, "analysis": an, "irreversible": irr}), 3)
        ok = {"detected": [AFTER_MERGE_ITEM], "approved": []}
        self.assertTrue(leader.risk_after_merge_only({"irreversible": ok}, an))
        self.assertEqual(J.level(J.RISK, {"stage": 3, "analysis": an, "irreversible": ok}), 2)

    def test_x4_stage12_pr_line_grade(self):
        """X4: before stage 3 the PR body names an irreversible path rule at the rule's `level`, else notify — not the
        category default nor the repository's irreversible_levels that grade (stage 3) reads."""
        rule = {"kind": "irreversible", "category": "external-side-effect", "globs": ["deploy/**"]}
        cfg = SimpleNamespace(path_rules=lambda kind: [rule] if kind == "irreversible" else [])
        out = prbody._disclosures(SimpleNamespace(steps=[]), {}, {}, {}, cfg, None, {}, ["deploy/x.sh"], [], [],
                                  None, {}, None)
        self.assertEqual([d.line for d in out if d.kind == "irreversible-path-rule"],
                         ["- 머지 뒤 되돌리기 어려운 변경 (external-side-effect, notify): `deploy/x.sh`"])
        self.assertEqual(J.grade("external-side-effect", rule)[0], "human-decision")
        self.assertEqual(J.level(J.IRREVERSIBLE, {"stage": 2, "category": "external-side-effect", "rule": rule,
                                                  "path": "deploy/x.sh"}), 0)

    def test_x5_prerequisite_kind_is_the_leaders_but_plan_is_not(self):
        """X5: risk kind `prerequisite-open` is a leader's kind (stage 4), but the analysis field prerequisite_open
        takes `plan` away — the leader may only rerun analyze or escalate."""
        an = {"type": "feature", "split": False, "prerequisite_open": True, "risk": "high",
              "risk_kinds": [RK.PREREQUISITE_OPEN.value], "safety_net": "none"}
        self.assertTrue(leader.risk_is_leaders(an))
        self.assertEqual(J.level(J.RISK, {"stage": 4, "analysis": an}), 2)
        f = {"stage": 4, "seat": J.LEADER, "mode": "attended", "analysis": an}
        self.assertEqual(dict(J.narrowed(SR.PLAN_GATE.value, f)), {N.PREREQUISITE_OPEN.value: ("plan",)})
        self.assertNotIn("plan", J.answers(SR.PLAN_GATE.value, f))

    def test_x6_after_merge_lift_without_risk_kinds_at_stage4(self):
        """X6: tasks/leader-stage4/plan-gate.md says a `risk: high` without risk_kinds still goes to a human, but the
        code lifts it to the leader at stage 4 too when it is high only because of work after the merge (leader.py
        _narrow_conditions_s3 — coupling-measurements §2.6)."""
        an = {"type": "feature", "split": False, "prerequisite_open": False, "risk": "high",
              "risk_scope": HUMAN_AFTER_MERGE}
        irr = {"detected": [AFTER_MERGE_ITEM], "approved": []}
        self.assertFalse(leader.risk_is_leaders(an))
        self.assertTrue(leader.risk_after_merge_only({"irreversible": irr}, an))
        self.assertEqual(J.level(J.RISK, {"stage": 4, "analysis": an, "irreversible": irr}), 2)


class TestFilesNotIrreversible(unittest.TestCase):
    """1.3.0 C2 (jli #278): test_file_exempt — a test file an irreversible path rule covers, by category, glob shape
    and switch; the table row's categories are read, not hard-coded."""

    SW = (J.TEST_FILES_NOT_IRREVERSIBLE,)
    GAS = "infra/gas/src/template-manifest-parity.test.ts"

    @staticmethod
    def rule(category, *globs_, **kw):
        return dict({"kind": "irreversible", "category": category, "globs": list(globs_)}, **kw)

    def test_jli_278(self):
        r = self.rule("human-executed", "infra/gas/src/**", "infra/gas/appsscript.json", "package.json")
        self.assertTrue(J.test_file_exempt(r, self.GAS, True, self.SW))

    def test_by_category(self):
        for category, want in (("human-executed", True), ("hard-to-revert", True), ("external-side-effect", False)):
            with self.subTest(category=category):
                self.assertEqual(J.test_file_exempt(self.rule(category, "infra/**"), self.GAS, True, self.SW), want)

    def test_off_or_not_a_test(self):
        r = self.rule("human-executed", "infra/gas/src/**")
        self.assertFalse(J.test_file_exempt(r, self.GAS, True, ()))
        self.assertFalse(J.test_file_exempt(r, self.GAS, True, ("risk-to-leader",)))
        self.assertFalse(J.test_file_exempt(r, "infra/gas/src/handler.ts", False, self.SW))

    def test_a_rule_that_names_the_test_wins(self):
        for g in (self.GAS, "infra/gas/src/*.test.ts", "db/migrations/tests/**", "**/__tests__/**"):
            path = {"db/migrations/tests/**": "db/migrations/tests/m_test.sql",
                    "**/__tests__/**": "infra/gas/src/__tests__/a.ts"}.get(g, self.GAS)
            with self.subTest(glob=g):
                r = self.rule("human-executed", "infra/gas/src/**", g)
                self.assertFalse(J.test_file_exempt(r, path, True, self.SW))

    def test_a_test_named_glob_that_does_not_match_does_not_count(self):
        r = self.rule("human-executed", "infra/gas/src/**", "db/tests/**")
        self.assertTrue(J.test_file_exempt(r, self.GAS, True, self.SW))

    def test_not_an_irreversible_rule(self):
        self.assertFalse(J.test_file_exempt({"kind": "risk", "area": "security", "globs": ["infra/**"]}, self.GAS, True,
                                            self.SW))

    def test_is_test_may_be_a_function_called_last(self):
        asked = []

        def is_test(p):
            asked.append(p)
            return True

        self.assertTrue(J.test_file_exempt(self.rule("human-executed", "infra/**"), self.GAS, is_test, self.SW))
        self.assertFalse(J.test_file_exempt(self.rule("external-side-effect", "infra/**"), self.GAS, is_test, self.SW))
        self.assertFalse(J.test_file_exempt(self.rule("human-executed", "infra/**"), self.GAS, is_test, ()))
        self.assertEqual(asked, [self.GAS])

    def test_table_is_read(self):
        t = copy.deepcopy(J.table())
        t["switched"][J.TEST_FILES_NOT_IRREVERSIBLE]["categories"] = ["hard-to-revert"]
        with mock.patch.object(J, "_TABLE", [t]):
            self.assertFalse(J.test_file_exempt(self.rule("human-executed", "infra/**"), self.GAS, True, self.SW))
            self.assertTrue(J.test_file_exempt(self.rule("hard-to-revert", "infra/**"), self.GAS, True, self.SW))


if __name__ == "__main__":
    unittest.main()
