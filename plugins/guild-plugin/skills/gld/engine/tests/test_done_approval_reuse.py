"""1.5.8 A (ops/v157-a-report.md §3 「done-gate 사람 approve … PR 리뷰 재진입」): features.done-approval-reuse — a person's
done-gate `approve` carried to the done gate that comes again after a PR review, while the analysis is the same. No paid
call, no real gh.

  policy   approval_basis / approval_reuse: 「그대로」 = the same type, risk, risk kinds and set of criteria (text, white
           space aside; renumbered is the same) → the unmet ACs the person approved over, by text; anything else None.
  leader   done_gate.human_approval (schema-valid; absent off), check_answer: approve may leave an AC of its `unmet`
           unmet — no other; the human-approval sentence on its own switch only.
  prbody   the AC section names the criteria the person approved over (no follow-up line for them).
  driver   a person's done-gate approve writes done_basis (switch on only); _human_done_approval: the last answer an
           approve with a basis, a pr-review stop after it, no new plan / irreversible change, the approved HEAD in
           HEAD's history, approval_reuse — else None; one human-decision-reused line per stop; _human_deferred_acs opens
           no follow-up for an AC the person approved over. Engine (e2e): escalate → the person's approve → PR →
           --pr-review → the done gate's request carries the approval.
"""

import json
import os
import tempfile
import types
import unittest
from unittest import mock

from gxengine import acparse, codes, driver, features, gitops, leader, paths as pathsmod, prbody, schema, store
from gxengine.policy import judgment as J
from tests import s3_world as S
from tests import test_leader as TL
from tests import test_leader_stage3 as TL3
from tests.helpers.switches import pinned

SR = codes.StopReason
F = codes.LeaderFormatReason
SW = J.DONE_APPROVAL_REUSE
ON = {SW: True}
H1 = "1" * 40
H2 = "2" * 40


def an(acs=("The settings screen shows a quiz type row. (must)", "The row also shows the count. (should)"),
       kinds=(), risk="low", type="feature"):
    return {"type": type, "risk": risk, "risk_kinds": list(kinds), "acs": list(range(1, len(acs) + 1)),
            "ac_text": {i + 1: t for i, t in enumerate(acs)}}


class Policy(unittest.TestCase):
    def test_the_switch(self):
        spec = features.KNOWN[SW]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (False, True, None))
        self.assertFalse(features.enabled({}, SW))
        names = list(features.KNOWN)
        self.assertEqual(names.index(SW), names.index("test-change-reuse") + 1)

    def test_the_sentence(self):
        from gxengine.policy import allowance as AL
        self.assertEqual(AL.explain("leader.human-approval"), "")
        on = AL.explain("leader.human-approval", {"switches": (SW,)})
        self.assertIn("(done-approval-reuse on)", on)
        self.assertIn("`human_approval.unmet`", on)
        for other in ("allow-test-change", "plan-decision-reuse", "plan-notes-to-done-gate", "risk-to-leader"):
            self.assertEqual(AL.explain("leader.human-approval", {"switches": (other,)}), "", other)

    def test_basis_and_reuse(self):
        b = J.approval_basis(an(), [2])
        self.assertEqual(list(b["unmet"]), ["2"])
        two = "The row also shows the count. (should)"
        for why, now, want in (
                ("the same", an(), {"unmet": [2]}),
                ("renumbered", an(acs=(two, "The settings screen shows a quiz type row. (must)")), {"unmet": [1]}),
                ("white space", an(acs=("The settings  screen shows a quiz type row. (must)", " " + two)),
                 {"unmet": [2]}),
                ("a criterion changed", an(acs=("The settings screen shows a quiz type row. (should)", two)), None),
                ("a criterion added", an(acs=("The settings screen shows a quiz type row. (must)", two, "x (must)")),
                 None),
                ("a criterion dropped", an(acs=(two,)), None),
                ("another risk", an(risk="high"), None),
                ("a risk kind", an(kinds=("data-migration",)), None),
                ("another type", an(type="bug"), None),
                ("no analysis", None, None)):
            with self.subTest(why=why):
                self.assertEqual(J.approval_reuse(b, now), want)
        for bad in (None, {}, dict(b, unmet=None), dict(b, acs=[]), dict(b, format=9)):
            with self.subTest(bad=bad):
                self.assertIsNone(J.approval_reuse(bad, an()))
        self.assertEqual(J.approval_reuse(J.approval_basis(an()), an()), {"unmet": []})


def approval(unmet=(1,)):
    return {"at": "2026-12-23T01:26:48Z", "note": "사람 승인: AC #1 은 기기에서 확인함", "head": H1,
            "pr_review_rounds": 1, "changed_paths": ["src/app.py"], "changed": 1, "unmet": list(unmet)}


def unmet_ac1(**over):
    verdicts = [{"ac": 1, "status": "unmet", "evidence": "the person approved over it: 기기에서 확인",
                 "why_not_automated": None},
                {"ac": 2, "status": "manual", "evidence": "e", "why_not_automated": TL3.WHY}]
    return TL3.dg(**dict({"ac_verdicts": verdicts}, **over))


class Leader(TL3.Stage3Case):
    def req(self, feats=ON, ha="default"):
        w = TL3.dg_world(self.subdir())
        over = {"config": dict(TL.CONFIG, features=pinned(feats))}
        if ha is not None:
            over["human_approval"] = approval() if ha == "default" else ha
        return TL3.dg_request(w, **over)

    def test_off_is_the_done_gate_of_before(self):
        for why, req in (("off", self.req(feats={})), ("no request field", self.req(ha=None))):
            with self.subTest(why=why):
                self.assertFalse(leader._done_approval_on(req))
                inp, al = self.build(req)
                self.assertNotIn("human_approval", inp["done_gate"])
                self.assertEqual(self.check(req, unmet_ac1()), [F.APPROVE_WITH_UNMET.value])
                self.assertNotIn("done-approval-reuse", leader._instruction(req, al, "/in", ["issue.md"], [], 1, 0, []))

    def test_on(self):
        req = self.req()
        self.assertTrue(leader._done_approval_on(req))
        inp, al = self.build(req)
        schema.validate(inp, "leader-input")
        self.assertEqual(inp["done_gate"]["human_approval"], approval())
        self.assertEqual(leader.human_approved_acs(inp), {1})
        self.assertEqual(self.check(req, unmet_ac1()), [])
        text = leader._instruction(req, al, "/in", ["issue.md"], [], 1, 0, [])
        self.assertIn("**A person approved before the review** (done-approval-reuse on)", text)

    def test_only_the_acs_approved_over(self):
        verdicts = [{"ac": 1, "status": "met", "evidence": "e", "why_not_automated": None},
                    {"ac": 2, "status": "unmet", "evidence": "e", "why_not_automated": None}]
        self.assertEqual(self.check(self.req(), TL3.dg(ac_verdicts=verdicts)), [F.APPROVE_WITH_UNMET.value])
        self.assertEqual(self.check(self.req(ha=approval(unmet=())), unmet_ac1()), [F.APPROVE_WITH_UNMET.value])
        inp, _ = self.build(self.req(ha=approval(unmet=())))
        schema.validate(inp, "leader-input")

    def test_human_approved_acs(self):
        self.assertEqual(leader.human_approved_acs(None), set())
        self.assertEqual(leader.human_approved_acs({"done_gate": {"human_approval": "x"}}), set())
        self.assertEqual(leader.human_approved_acs({"done_gate": {"human_approval": {"unmet": [1, True, "3", 4]}}}),
                         {1, 4})


class Prbody(unittest.TestCase):
    proc = types.SimpleNamespace(steps=[types.SimpleNamespace(kind=codes.StepKind.CHECK.value,
                                                              name=codes.CheckKind.DONE_GATE.value, id="done")])
    ans = {"answer": "approve", "reason": "acceptance-met", "ac_verdicts": [
        {"ac": 1, "status": "unmet", "evidence": "approved over"}, {"ac": 2, "status": "met", "evidence": "e"}]}

    def test_the_verdict_section(self):
        lines = prbody._verdict_lines(self.proc, {"done": [self.ans]}, {"acs": [1, 2]}, approved=approval())
        self.assertIn("`unmet` AC가 PR 리뷰 전 done gate 에서 사람이 승인하며 넘긴 AC뿐임", lines[0])
        self.assertTrue(any(l.startswith("- AC #1 은(는) PR 리뷰 전 done gate 에서 사람이 `unmet` 인 채로 승인한")
                            for l in lines))
        self.assertFalse(any("이 PR 에 없습니다" in l for l in lines), "no follow-up line for it")
        before = prbody._verdict_lines(self.proc, {"done": [self.ans]}, {"acs": [1, 2]})
        self.assertEqual(before, prbody._verdict_lines(self.proc, {"done": [self.ans]}, {"acs": [1, 2]}, approved=None))
        self.assertIn("`unmet` AC가 사람이 plan gate note 로 미룬 AC뿐임", before[0], "the P2 text of before")


class Records(unittest.TestCase):
    """_with_done_basis / _human_done_approval / _human_deferred_acs on a records folder (git and the analysis faked)."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.paths = pathsmod.EnginePaths(t.name, "acme/app", 42)
        os.makedirs(self.paths.issue_dir)
        self.logged, self.said = [], []
        self.env = types.SimpleNamespace(paths=self.paths, issue=42, stage=4, config={"features": ON}, ctx=None,
                                         state={"stop": {"reason": "done-gate", "step": "done-gate", "at": "t9"}},
                                         log=lambda e, **f: self.logged.append((e, f)), say=self.said.append)
        self.basis = dict(J.approval_basis(an(), [1]), head=H1)

    def write(self, *lines):
        with open(self.paths.log, "a", encoding="utf-8") as f:
            for event, who, code, data in lines:
                f.write(json.dumps(store.make_log_line(42, event, who=who, code=code, note="사람 승인", data=data))
                        + "\n")

    def approve(self, basis="default", answer="approve"):
        return ("answer", "human", "done-gate", dict({"answer": answer, "target": None},
                                                     **({driver.DONE_BASIS: self.basis if basis == "default" else basis}
                                                        if basis is not None else {})))

    REVIEW = ("stop", "engine", "pr-review", {})

    def carried(self, analysis=None, forward=True, changed=("src/app.py",)):
        with mock.patch.object(driver, "_analysis", lambda env, head: analysis or an()), \
                mock.patch.object(gitops, "head", lambda ctx: H2), \
                mock.patch.object(gitops, "is_forward", lambda ctx, a, b: forward), \
                mock.patch.object(gitops, "changed_between", lambda ctx, a, b: list(changed)):
            return driver._human_done_approval(self.env)

    def test_carried(self):
        self.write(self.approve(), self.REVIEW)
        got = self.carried()
        self.assertEqual(got, {"at": got["at"], "note": "사람 승인", "head": H1, "pr_review_rounds": 1,
                               "changed_paths": ["src/app.py"], "changed": 1, "unmet": [1]})
        (event, f), = self.logged
        self.assertEqual((event, f["code"], f["data"]["kind"], f["data"]["unmet"]),
                         ("human-decision-reused", "done-gate", "done-gate-approve", [1]))
        self.carried()
        self.assertEqual(len(self.logged), 1, "once per stop")

    def test_not_carried(self):
        for why, lines, kw in (
                ("no re-entry", [self.approve()], {}),
                ("no basis (switch off then)", [self.approve(basis=None), self.REVIEW], {}),
                ("the last answer is a rerun", [self.approve(), ("answer", "human", "done-gate",
                                                                  {"answer": "rerun", "target": "implement"}),
                                                 self.REVIEW], {}),
                ("a new plan", [self.approve(), self.REVIEW, ("procedure-written", "engine", None, {})], {}),
                ("an irreversible change", [self.approve(), self.REVIEW, ("irreversible-detected", "engine", None, {})],
                 {}),
                ("history rewritten", [self.approve(), self.REVIEW], {"forward": False}),
                ("a criterion changed", [self.approve(), self.REVIEW],
                 {"analysis": an(acs=("The settings screen shows a quiz type row. (should)",
                                      "The row also shows the count. (should)"))}),
                ("risk high now", [self.approve(), self.REVIEW], {"analysis": an(risk="high", kinds=("other",))})):
            with self.subTest(why=why):
                open(self.paths.log, "w").close()
                self.write(*lines)
                self.logged[:] = []
                self.assertIsNone(self.carried(**kw))
                self.assertEqual(self.logged, [])

    def test_a_leaders_approve_is_no_persons(self):
        self.write(("answer", "leader", "done-gate", {"answer": "approve", driver.DONE_BASIS: self.basis}),
                   self.REVIEW)
        self.assertIsNone(self.carried())

    def test_done_basis_on_the_answer(self):
        verdicts = {"answer": "escalate", "ac_verdicts": [{"ac": 1, "status": "unmet"}, {"ac": 2, "status": "met"}]}
        with mock.patch.object(driver, "_analysis", lambda env, head: an()), \
                mock.patch.object(gitops, "head", lambda ctx: H1), \
                mock.patch.object(driver, "_done_gate_record", lambda env, which: verdicts if which == "result" else None):
            got = driver._with_done_basis(self.env, {"answer": "approve"})
            self.assertEqual(got[driver.DONE_BASIS]["head"], H1)
            self.assertEqual(list(got[driver.DONE_BASIS]["unmet"]), ["1"])
            self.env.config = {}
            self.assertEqual(driver._with_done_basis(self.env, {"answer": "approve"}), {"answer": "approve"})
            self.env.config = {"features": ON}
            self.env.state["stop"]["reason"] = "blocked"
            self.assertEqual(driver._with_done_basis(self.env, {"answer": "approve"}), {"answer": "approve"})

    def test_no_followup_for_an_ac_approved_over(self):
        ans = {"answer": "approve", "ac_verdicts": [{"ac": 1, "status": "unmet"}, {"ac": 2, "status": "met"}]}
        inp = {"discoveries": [], "human_approval": approval()}
        with mock.patch.object(driver, "_done_gate_record", lambda env, which: inp if which == "input" else None), \
                mock.patch.object(driver, "_done_gate_discoveries", lambda env, key="discoveries": None):
            self.assertEqual(driver._human_deferred_acs(self.env, ans), [])
        with mock.patch.object(driver, "_done_gate_record", lambda env, which: None), \
                mock.patch.object(driver, "_done_gate_discoveries", lambda env, key="discoveries": None), \
                mock.patch.object(driver, "_analysis", lambda env, head: an()), \
                mock.patch.object(gitops, "head", lambda ctx: H1), \
                self.assertRaises(driver.factsmod.FactMissing):
            driver._human_deferred_acs(self.env, ans)


ANALYSIS2 = """# Analysis — #42

type: feature
safety_net: none
size: small
risk: low
split: none
prerequisite: none

## Acceptance criteria

- AC #1: The settings screen shows a quiz type row. (must)
- AC #2: The row also shows the count. (should)

## Requirement map

| Issue requirement | AC |
|---|---|
| Show the quiz type | AC #1, AC #2 |

## Assumptions

- The existing selector sheet is reused.
"""
REVIEW = {"id": "review:5001", "author_association": "OWNER", "created_at": "2026-11-24T01:02:03Z",
          "state": "CHANGES_REQUESTED", "path": None, "kind": "review", "body": "please rename x"}


def parse3(text, stage=2, **kw):
    return acparse.parse_analysis(text, stage=3)


class Engine(S.Stage3):
    """escalate (AC #1 unmet) → the person's approve → PR → --pr-review → rerun implement → the done gate's request."""

    cfg = S.config(features=ON)

    def go(self, ld, **kw):
        return self.run3(ld, acparse=S.Delegate(acparse, parse_analysis=parse3), **kw)

    def verdicts(self, why):
        return [{"ac": 1, "status": "unmet", "evidence": why}, {"ac": 2, "status": "met", "evidence": "e"}]

    def script(self):
        esc = S.LA("escalate", reason="env-problem", note="AC #1 needs a device", discoveries=[], included_fixes=[],
                   recommendation={"answer": "approve", "step": None, "note": "check AC #1 on a device"},
                   ac_verdicts=self.verdicts("no device here"))
        again = S.LA("approve", reason="acceptance-met", note="", discoveries=[], included_fixes=[],
                     ac_verdicts=self.verdicts("the person approved over it"),
                     _input={"done_gate": {"discoveries": [], "human_approval": approval()}})
        rerun = S.LA("rerun", step="implement", reason="real-defect", note="per review",
                     reviews=[{"id": "review:5001", "effect": "change-request"}])
        return {"done-gate": [esc, again], "pr-review": [rerun]}

    def test_carried_after_the_review(self):
        ld = self.leader(self.script())
        sess = self.sess(analyze=[{"write": {f"{S.SPECS}/analysis.md": ANALYSIS2}, "structured": S.result()}])
        self.assertEqual(self.go(ld, session=sess), driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        self.assertEqual(self.state()["stop"]["reason"], SR.DONE_GATE.value)
        self.ok(self.go(ld, session=sess, answer={"answer": "approve", "note": "AC #1 은 기기에서 확인했다"}))
        line = [l for l in self.log("answer") if l["who"] == "human"][-1]
        basis = line["data"].get(driver.DONE_BASIS)
        self.assertIsInstance(basis, dict, self.w.out.getvalue())
        self.assertEqual(list(basis["unmet"]), ["1"])
        self.gh.reviews = [REVIEW]
        self.session.actions["implement"].append({"write": {"src/app.py": "y = 2\n"}, "commit": "fix: rename",
                                                  "structured": S.result()})
        self.go(ld, session=sess, answer={"pr_review": True})
        dg = [c["request"] for c in ld.calls if c["situation"] == SR.DONE_GATE.value]
        self.assertEqual(len(dg), 2, self.w.out.getvalue())
        self.assertIsNone(dg[0].human_approval)
        got = dg[-1].human_approval
        self.assertIsNotNone(got, self.w.out.getvalue())
        self.assertEqual((got["unmet"], got["pr_review_rounds"], got["head"]), ([1], 1, basis["head"]))
        self.assertIn("src/app.py", got["changed_paths"])
        reused = [l for l in self.log("human-decision-reused") if (l.get("data") or {}).get("kind") == "done-gate-approve"]
        self.assertEqual(len(reused), 1)
        keys = [f["key"] for f in self.state().get("followups") or ()]
        self.assertFalse(any(k.startswith("deferred:") for k in keys), keys)


class EngineOff(Engine):
    cfg = S.config()

    def test_carried_after_the_review(self):
        ld = self.leader(self.script())
        sess = self.sess(analyze=[{"write": {f"{S.SPECS}/analysis.md": ANALYSIS2}, "structured": S.result()}])
        self.go(ld, session=sess)
        self.ok(self.go(ld, session=sess, answer={"answer": "approve", "note": "AC #1 은 기기에서 확인했다"}))
        line = [l for l in self.log("answer") if l["who"] == "human"][-1]
        self.assertNotIn(driver.DONE_BASIS, line["data"])
