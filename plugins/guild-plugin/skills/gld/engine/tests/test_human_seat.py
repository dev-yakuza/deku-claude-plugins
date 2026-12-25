"""1.2.0 H1 (plan-6-7 §3 H1): the human's seat at every stop a human answers.

  class        what is compared
  StopComment  the stop comment (driver._stopped → lifecycle.stop_comment) byte for byte against
               tests/fixtures/human-seat/<case>.md, its `answers:` line = lifecycle.pending_question's allowed answers
  Matrix       every stop a human answers, stage 3 and 4: each leader situation of judgment.json (the ④⑤ ones too —
               limit-reached of both caps, the plan-gate a refused `drop` hands over (L6) and the done-gate a refused
               open-finding disposition hands over (L8) = the `failed` way, soft-budget with its rerun used or not)
               × the way it reaches the human (the leader's escalate with each answer it may recommend, the leader
               failed, no leader call — D9 / the leader-calls cap —, a mechanical stop of the leader session, the
               absolute caps before the call), and every stop that goes to a human directly (mechanical,
               irreversible-change, not-reproduced, issue-closed, escalate-only, a budget stop at a costless step):
               ⓐ the allowed answers are not empty ⓑ they are policy.judgment.answers(…, human) ⓒ the stop comment's
               `answers:` line lists them ⓓ `resume --answer <each>` is not refused (lifecycle.apply_answer, the
               human's seat) ⓔ the leader's recommendation is one of them, and the leader's human row
               (Allowed.human_answers) is the human's row when the stop keeps its situation
  Reasons      a reason code a leader answer may carry is one a human's `resume --reason` takes

No LLM, no network, no git.
"""

import copy
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from gxengine import codes, driver, github, leader, lifecycle, paths as pathsmod, schema, statemachine, store
from gxengine.policy import judgment as J
from tests import test_leader as TL
from tests import test_policy_judgment as PJ

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "human-seat")


def _cases():
    with open(os.path.join(FIXTURES, "cases.json"), encoding="utf-8") as f:
        return json.load(f)


def case_state(case, proc):
    """The state of one stop-comment case: every step done but the case's `pending` ones, the stopped step at the
    stop's status."""
    st = store.new_state(TL.ISSUE, 1, proc.step_ids, "a" * 40)
    for s in st["steps"]:
        s["status"] = "done"
    st.update(copy.deepcopy(case.get("state") or {}))
    for s in st["steps"]:
        if s["id"] in case.get("pending", ()):
            s["status"] = "pending"
    st["stop"] = copy.deepcopy(case["stop"])
    if st["stop"].get("step"):
        next(s for s in st["steps"] if s["id"] == st["stop"]["step"])["status"] = st["stop"]["status"]
    return st


def posted_comment(st, proc, stage=4, soft=False):
    """The body driver._stopped posts for `st`'s stop (GitHub and the records faked)."""
    got = []
    env = SimpleNamespace(state=st, say=lambda m: None, stage=stage, paths=None, proc=proc, gh=object(),
                          issue=TL.ISSUE, save=lambda: None, log=lambda *a, **k: None, gstate={})
    with mock.patch.object(github, "post_comment",
                           lambda gh, n, body, marker=None, known=None: got.append((body, marker)) or 7), \
            mock.patch.object(store, "read_log", lambda p: []), \
            mock.patch.object(lifecycle, "soft_budget_answered", lambda p, s=None: soft), \
            mock.patch.object(driver, "_engine_comment", lambda e, c: None), \
            mock.patch.object(driver, "_publish", lambda e, s: None), \
            mock.patch.object(driver, "_needs_human_label", lambda e, on: None), \
            mock.patch.object(driver, "_record_incident", lambda e, refused=None: None):
        driver._stopped(env)
    assert [m for _, m in got] == ["needs-human"], got
    return got[0][0]


class StopComment(unittest.TestCase):
    def test_golden(self):
        proc = TL.PR.Procedure(copy.deepcopy(TL.FULL))
        for name, case in _cases().items():
            with self.subTest(case=name):
                st = case_state(case, proc)
                with open(os.path.join(FIXTURES, name + ".md"), encoding="utf-8") as f:
                    want = f.read()
                self.assertEqual(posted_comment(st, proc, soft=case.get("soft", False)), want)
                q = lifecycle.pending_question(st, 4, case.get("soft", False), proc)
                self.assertEqual(lifecycle.stop_comment(TL.ISSUE, st["stop"], q), want)
                lines = [x for x in want.splitlines() if x.startswith("- answers: ")]
                if q["leader_turn"]:
                    self.assertEqual(lines, [])
                else:
                    self.assertEqual(lines, ["- answers: " + ", ".join(q["allowed_answers"])])

    def test_every_case_file_is_a_case(self):
        names = {f[:-3] for f in os.listdir(FIXTURES) if f.endswith(".md")}
        self.assertEqual(names, set(_cases()))


# --- the matrix ----------------------------------------------------------------------------------------------------

SR = codes.StopReason
A = codes.LeaderAnswer
HUMAN_STATUS = codes.StepStatus.NEEDS_HUMAN.value
STAGES = (3, 4)
NEVER_A_STOP = frozenset({SR.UNSUPPORTED_EPIC.value, SR.OPEN_CLOSING_PR.value, SR.DONE_UNCONFIRMED.value,
                          SR.EPIC_WAITING.value, SR.EPIC_NO_CHILDREN.value, SR.EPIC_UNREADABLE.value,
                          SR.INTEGRATION_GAP.value})
"""Start refusals (readiness T1) and the epic supervisor's stops (epic.json, epic.allowed_answers) — never a state.stop."""
STEP_OF = dict(TL.STEP_OF, **{SR.STEP_ADD_LIMIT.value: "design", SR.STEP_REMOVAL_REQUEST.value: "design",
                              SR.PR_REVIEW.value: "pr", SR.LIMIT_REACHED.value: "test", SR.NOT_REPRODUCED.value: "test",
                              SR.BASE_RED.value: "test",
                              SR.PREREQUISITE_WAIT.value: "plan"})     # 1.5.7 P5: the plan gate waits
LIMITS = {"on-fail-rerun": {"cap": "on-fail-rerun", "from": SR.ON_FAIL_EXCEEDED.value, "used": 1, "max": 1},
          "catalog-adds": {"cap": "catalog-adds", "from": SR.STEP_ADD_LIMIT.value, "used": 3, "max": 3}}
IRR_ITEM = {"category": "external-side-effect", "code": "deploy-or-release", "path": None, "step": "implement",
            "level": "human-decision", "source": "role-code", "where": "deploy job", "by": "engine"}


def _request(op, step, reason):
    return {"from_step": "design", "from_attempt": 1, "op": op, "step": step, "trigger": "scope-question",
            "note": "", "outcome": "pending", "reason": reason}


def leader_cells(stage):
    """(label, situation, proc, needs_leader state, step, leader kwargs) of every leader situation of the stage."""
    for sit in sorted(J.table()["leader_schemas"][J._key(stage)]):
        conds = TL.CONDITIONS if sit in TL.BASE else ("base",)
        if sit == SR.STEP_REMOVAL_REQUEST.value:
            conds = ("template-step", "catalog-step")
        if sit == SR.LIMIT_REACHED.value:
            conds = tuple(LIMITS)
        if sit == SR.BLOCKED.value:
            conds += ("close-allowed",)                     # K8-3: no developer step has run — close-as-decided
        for cond in conds:
            if (sit, cond) == (SR.PLAN_GATE.value, "type"):
                continue                                    # stage 3: a bug analysis plans by its own templates
            proc, state, kw = TL._cell(sit, cond if sit in TL.BASE and cond in TL.CONDITIONS else "base")
            if cond == "close-allowed":
                state["developer_started"] = False
            kw.update(PJ._stage3_extra(sit, stage, kw))
            step = STEP_OF.get(sit, "design")
            stop = {"status": "needs_leader", "reason": sit, "step": step, "attempt": 1, "at": "2026-12-05T00:00:00Z"}
            if sit == SR.STEP_REMOVAL_REQUEST.value:
                statemachine._sstep(state, "review")["status"] = "pending"
                state["requests"] = [_request("remove", "review", "removal")]
                state["catalog_adds"] = [{"step": "review", "source": "role-request"}] if cond == "catalog-step" else []
                kw["skippable_steps"] = lifecycle.skippable_steps(state)       # what driver._skippable gives
            if sit == SR.STEP_ADD_LIMIT.value or cond == "catalog-adds":
                state["requests"] = [_request("add", "ux-review", "limit")]
            if sit == SR.LIMIT_REACHED.value:
                kw["limit"] = dict(LIMITS[cond])
                stop["limit"] = dict(LIMITS[cond])
                if cond == "catalog-adds":
                    step = stop["step"] = "design"
                else:
                    statemachine._sstep(state, "test")["on_fail_extra"] = 1
            statemachine._sstep(state, step)["status"] = "needs_leader"
            state["stop"] = stop
            yield f"{sit}/{cond}", sit, proc, state, step, kw


def human_stops(stage):
    """(label, proc, state, soft) of every stop that is a human's from the start (stop_status needs_human)."""
    for reason in sorted(set(SR.values()) - NEVER_A_STOP):
        if statemachine.stop_status(reason, stage) != HUMAN_STATUS:
            continue
        variants = [None]
        if reason == SR.ABSOLUTE_LIMIT.value:
            variants = ["attempts", "budget_usd"]
        for cap in variants:
            proc, state, _ = TL._cell(SR.BLOCKED.value, "base")
            step = "pr" if cap == "budget_usd" else STEP_OF.get(reason, "implement")
            if reason == SR.IRREVERSIBLE_CHANGE.value:
                state["irreversible"] = {"detected": [dict(IRR_ITEM)], "approved": []}
            statemachine._sstep(state, step)["status"] = HUMAN_STATUS
            state["stop"] = statemachine.stop_record(state, step, reason, stage)
            if cap is not None:
                state["stop"]["cap"] = cap
            yield f"{reason}" + (f"/{cap}" if cap else ""), proc, state, False


def ways(sit, stage, proc, state, step, kw):
    """(way, the stop a human gets, the leader's Allowed, its recommendation or None) — how the needs_leader stop
    of `sit` reaches a human (driver._leader_turn / _apply_leader_answer)."""
    al = leader.allowed_answers(sit, state, proc, step, stage=stage, **kw)

    def handed(**how):
        st = copy.deepcopy(state)
        cap = how.pop("cap", None)
        statemachine.to_human(st, stage, **how)
        if cap:
            st["stop"]["cap"] = cap
        return st

    for r in leader._recommendable(sit, al):
        rstep = al.human_rerun_steps[0] if r == A.RERUN.value and al.human_rerun_steps else None
        rec = {"answer": r, "step": rstep, "note": "", "reason": codes.LeaderReason.OTHER.value}
        yield f"escalate:{r}", handed(recommendation=rec), al, rec
    yield "failed", handed(leader_failed={"code": "output-format", "detail": None}), al, None
    yield "no-call", handed(note="only escalate is left for the leader — no leader call (D9)"), al, None
    yield "leader-stop", handed(reason=SR.CANARY_FAILED.value), al, None
    yield "absolute", handed(reason=SR.ABSOLUTE_LIMIT.value, cap="attempts"), al, None


def human_facts(state, stage, soft, proc):
    """policy.judgment's human-seat facts of a stop (the caller's, as lifecycle reads them)."""
    reason = state["stop"]["reason"]
    return {"stage": stage, "seat": J.HUMAN, "close_allowed": statemachine.close_allowed(state),
            "plan_done": lifecycle._plan_done(state), "soft_answered": soft,
            "costless_budget_stop": lifecycle.budget_stop_at_costless_step(state, proc),
            "holds": [codes.NarrowReason.NO_SKIPPABLE_STEP.value]
            if reason == SR.STEP_REMOVAL_REQUEST.value and not lifecycle.skippable_steps(state) else []}


def answer_kwargs(state, answer, rec):
    """The arguments of `resume --answer <answer>` a human gives with it (--step)."""
    if answer == A.SKIP.value:
        can = lifecycle.skippable_steps(state)
        return {"step": can[0] if can else None, "skippable": can}
    if answer == A.RERUN.value and rec and rec["answer"] == A.RERUN.value:
        return {"step": rec["step"]}
    return {}


def seat_problems(paths, state, stage, soft, proc, rec=None):
    """[(check, detail)] of one stop a human answers — empty when ⓐ–ⓔ hold. Also returns the allowed answers."""
    out = []
    q = lifecycle.pending_question(state, stage, soft, proc)
    if state["stop"]["status"] != HUMAN_STATUS or q is None or q["leader_turn"]:
        return [("needs_human", state["stop"]["status"])], []
    got = q["allowed_answers"]
    if not got:
        out.append(("a", "no answer"))
    want = J.answers(q["reason"], human_facts(state, stage, soft, proc))
    if want != got:
        out.append(("b", f"lifecycle {got} != policy.judgment {want}"))
    head = "- answers: "
    if state["stop"]["reason"] in codes.WAITING_STOPS:     # 1.5.7 P5: nobody has to answer; the plan gate's answers
        head = "- not waiting: answer the plan gate now — "
    line = [x for x in lifecycle.stop_comment(TL.ISSUE, state["stop"], q).splitlines() if x.startswith(head)]
    if line != [head + ", ".join(got)]:
        out.append(("c", f"comment {line}"))
    for a in got:
        work = copy.deepcopy(state)
        try:
            lifecycle.apply_answer(paths, work, a, procedure=proc, stage=stage, soft_answered=soft,
                                   who=lifecycle.HUMAN, **answer_kwargs(state, a, rec))
        except (lifecycle.AnswerRefused, ValueError, KeyError) as e:
            out.append(("d", f"resume --answer {a}: {type(e).__name__}: {e}"))
    if rec is not None and rec["answer"] not in got:
        out.append(("e", f"recommendation {rec['answer']} not in {got}"))
    return out, got


class Matrix(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(__import__("tempfile").TemporaryDirectory())
        self.paths = pathsmod.EnginePaths(os.path.realpath(tmp), "acme/app", TL.ISSUE)
        # the records an answer writes are not what is checked (a refusal comes before them)
        self.enterContext(mock.patch.object(lifecycle, "_write_decision", lambda *a, **k: None))
        self.enterContext(mock.patch.object(store, "append_log", lambda *a, **k: None))

    def test_leader_situations(self):
        seen, cells = set(), 0
        for stage in STAGES:
            for label, sit, proc, state, step, kw in leader_cells(stage):
                seen.add(sit)
                for way, st, al, rec in ways(sit, stage, proc, state, step, kw):
                    cells += 1
                    with self.subTest(stage=stage, cell=label, way=way):
                        bad, got = seat_problems(self.paths, st, stage, kw["soft_acknowledged"], proc, rec)
                        self.assertEqual(bad, [])
                        if way not in ("leader-stop", "absolute"):          # ⓔ the stop keeps its situation
                            self.assertEqual(got, al.human_answers)
        self.assertEqual(seen, set(J.table()["leader_schemas"]["3"]))
        self.assertGreater(cells, 400)

    def test_human_stops(self):
        seen = set()
        for stage in STAGES:
            for label, proc, state, soft in human_stops(stage):
                seen.add(state["stop"]["reason"])
                with self.subTest(stage=stage, stop=label):
                    self.assertEqual(seat_problems(self.paths, state, stage, soft, proc)[0], [])
        # every stop reason is a leader situation with a call, a human's stop, or never a state.stop
        self.assertEqual(seen | set(J.table()["leader_schemas"]["3"]) | NEVER_A_STOP, set(SR.values()))

    def test_limit_reached_goes_back_to_where_it_came_from(self):
        """1.2.0 L2: a human never answers limit-reached — its once-more / split are the leader's last judgment."""
        for stage in STAGES:
            for label, sit, proc, state, step, kw in leader_cells(stage):
                if sit != SR.LIMIT_REACHED.value:
                    continue
                for way, st, al, rec in ways(sit, stage, proc, state, step, kw):
                    with self.subTest(cell=label, way=way):
                        self.assertNotEqual(st["stop"]["reason"], SR.LIMIT_REACHED.value)
                        q = lifecycle.pending_question(st, stage, False, proc)
                        self.assertFalse({A.ONCE_MORE.value, A.SPLIT.value} & set(q["allowed_answers"]))

    def test_removal_without_a_skippable_step(self):
        """The H1 gap: a removal request of a template step — `skip` names no step, so it is not offered."""
        for label, sit, proc, state, step, kw in leader_cells(4):
            if sit != SR.STEP_REMOVAL_REQUEST.value:
                continue
            st = next(s for w, s, _, _ in ways(sit, 4, proc, state, step, kw) if w == "failed")
            got = lifecycle.pending_question(st, 4, False, proc)["allowed_answers"]
            self.assertEqual(A.SKIP.value in got, label.endswith("catalog-step"), label)


class Reasons(unittest.TestCase):
    def test_a_leader_reason_is_a_human_reason(self):
        human = set(codes.LeaderReason.values())          # cli `resume --reason` choices
        names = [f[:-len(".schema.json")] for f in os.listdir(os.path.join(os.path.dirname(PJ.__file__), "..",
                                                                          "schemas"))
                 if f.startswith("leader-answer")]
        self.assertTrue(names)
        for name in names:
            sch = schema.load_schema(name)
            enum = ((sch.get("properties") or {}).get("reason") or {}).get("enum")
            with self.subTest(schema=name):
                if enum is not None:
                    self.assertEqual(set(enum) - human, set())


if __name__ == "__main__":
    unittest.main()
