"""1.5.7 A P2 (ops/v157-q-report.md §3 P2, word_app #2014 / #2208): features.plan-notes-to-done-gate — the acceptance
criteria a person's plan-gate note deferred are not asked about again at the done gate. No paid call, no real gh.

  parse    acparse.named_acs: every AC id a note names (prose included); an unparseable token names nothing.
  policy   judgment.ac_hashes: the criteria a note named, as the person read them.
  leader   done_gate.human_plan_decisions (schema-valid; absent off), check_answer: approve may leave an AC of some
           decision's `acs` unmet — no other; the done gate's human-deferral sentence only when some decision names an
           AC; off → the rule and the text of before.
  prbody   followup_items(deferred_acs): one follow-up of kind deferred-requirement with its own key, not counted
           against the cap; the AC verdict section says what the engine checked.
  driver   a person's plan answer with a note writes note_acs (switch on only); the done gate's request carries the
           decisions whose criterion text is unchanged; an approve with the deferred AC unmet opens one follow-up.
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
NOTES = leader.PLAN_NOTES
ON = {NOTES: True}


class Parse(unittest.TestCase):
    def test_named_acs(self):
        for text, want in (("AC #19, #20, #22 는 다음 이슈로 미룬다", [19, 20, 22]),
                           ("AC #3-#5 와 AC #14 는 후속으로.\nAC #19 도", [3, 4, 5, 14, 19]),
                           ("no criterion named here", []), ("", []), (None, []),
                           ("AC #2 later\nAC #x broken token line", [2])):
            with self.subTest(text=text):
                self.assertEqual(acparse.named_acs(text), want)

    def test_ac_hashes(self):
        an = {"acs": [1, 2], "ac_text": {1: "one (must)", 2: "two  (must)"}}
        got = J.ac_hashes(an, [2, 9, True])
        self.assertEqual(list(got), ["2"])
        self.assertEqual(got["2"], J.ac_hashes({"ac_text": {5: "two (must)"}}, [5])["5"])   # white space only
        with self.assertRaises(ValueError):
            J.ac_hashes(None, [1])


class Switch(unittest.TestCase):
    def test_the_switch(self):
        spec = features.KNOWN[NOTES]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (False, True, None))
        self.assertFalse(features.enabled({}, NOTES))
        self.assertTrue(features.enabled({"features": ON}, NOTES))

    def test_the_sentence(self):
        """leader.human-deferral: nothing off; its own switch only (every other switch reads nothing)."""
        from gxengine.policy import allowance as AL
        self.assertEqual(AL.explain("leader.human-deferral"), "")
        on = AL.explain("leader.human-deferral", {"switches": (NOTES,)})
        self.assertIn("(plan-notes-to-done-gate on)", on)
        self.assertIn("defers nothing: that `unmet` is still a `rerun`", on)
        for other in ("allow-test-change", "allow-foreign-file", "risk-to-leader", "plan-decision-reuse"):
            self.assertEqual(AL.explain("leader.human-deferral", {"switches": (other,)}), "", other)


def decisions(acs=(1,), note="AC #1 은 다음 이슈로 미룬다 — 이번 PR 에서는 하지 않는다"):
    return [{"at": "2026-12-18T11:36:13Z", "note": note, "acs": list(acs), "rolled_back": False}]


def unmet_ac1(**over):
    verdicts = [{"ac": 1, "status": "unmet", "evidence": "plan note: AC #1 은 다음 이슈로 미룬다", "why_not_automated": None},
                {"ac": 2, "status": "manual", "evidence": "e", "why_not_automated": TL3.WHY}]
    return TL3.dg(**dict({"ac_verdicts": verdicts}, **over))


class Leader(TL3.Stage3Case):
    def req(self, feats=ON, hpd="default"):
        w = TL3.dg_world(self.subdir())
        over = {"config": dict(TL.CONFIG, features=pinned(feats))}
        if hpd is not None:
            over["human_plan_decisions"] = decisions() if hpd == "default" else hpd
        return TL3.dg_request(w, **over)

    def test_off_is_the_done_gate_of_before(self):
        for why, req in (("off", self.req(feats={})), ("no request field", self.req(hpd=None))):
            with self.subTest(why=why):
                self.assertFalse(leader._plan_notes_on(req))
                inp, al = self.build(req)
                self.assertNotIn("human_plan_decisions", inp["done_gate"])
                self.assertEqual(self.check(req, unmet_ac1()), [F.APPROVE_WITH_UNMET.value])
                self.assertNotIn("plan-notes-to-done-gate", leader._instruction(req, al, "/in", ["issue.md"], [], 1, 0,
                                                                                 []))

    def test_on(self):
        req = self.req()
        self.assertTrue(leader._plan_notes_on(req))
        inp, al = self.build(req)
        schema.validate(inp, "leader-input")
        self.assertEqual(inp["done_gate"]["human_plan_decisions"], decisions())
        self.assertEqual(leader.human_deferred_acs(inp), {1})
        self.assertEqual(self.check(req, unmet_ac1()), [])
        text = leader._instruction(req, al, "/in", ["issue.md"], [], 1, 0, [])
        self.assertIn("**A criterion a person deferred** (plan-notes-to-done-gate on)", text)

    def test_only_the_named_acs(self):
        verdicts = [{"ac": 1, "status": "met", "evidence": "e", "why_not_automated": None},
                    {"ac": 2, "status": "unmet", "evidence": "e", "why_not_automated": None}]
        self.assertEqual(self.check(self.req(), TL3.dg(ac_verdicts=verdicts)), [F.APPROVE_WITH_UNMET.value])
        self.assertEqual(self.check(self.req(hpd=decisions(acs=())), unmet_ac1()), [F.APPROVE_WITH_UNMET.value])
        # a rerun with the AC unmet stays what it was
        self.assertEqual(self.check(self.req(), unmet_ac1(answer="rerun", step="implement", reason="real-defect")), [])

    def test_no_named_ac_no_sentence(self):
        req = self.req(hpd=decisions(acs=(), note="looks fine"))
        inp, al = self.build(req)
        self.assertEqual(inp["done_gate"]["human_plan_decisions"][0]["acs"], [])
        self.assertNotIn("plan-notes-to-done-gate on", leader._instruction(req, al, "/in", ["issue.md"], [], 1, 0, []))

    def test_human_deferred_acs(self):
        self.assertEqual(leader.human_deferred_acs(None), set())
        self.assertEqual(leader.human_deferred_acs({"done_gate": None}), set())
        self.assertEqual(leader.human_deferred_acs({"done_gate": {"human_plan_decisions": [
            {"acs": [1, 3]}, {"acs": [3, True, "4"]}, "x"]}}), {1, 3})


class Prbody(unittest.TestCase):
    ACS = [{"ac": 2, "text": "The row also shows the count. (should)", "at": "2026-12-18T11:36:13Z",
            "note": "AC #2 은 다음 이슈로"}]

    def test_one_followup(self):
        items = prbody.followup_items(42, 7, [], None, is_private=True, deferred_acs=self.ACS)
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertRegex(it["key"], r"^deferred:[0-9a-f]{8}$")
        self.assertEqual((it["kind"], it["source"], it["labels"]), ("deferred-requirement", "deferred",
                                                                    ["guild:followup"]))
        self.assertIn("AC #2", it["title"])
        self.assertIn("The row also shows the count.", it["body"])
        self.assertIn("AC #2 은 다음 이슈로", it["body"])
        rows = prbody.followup_items(42, 7, [], None, is_private=True, deferred_rows=[{"row": "R2", "text": "t"}],
                                     deferred_acs=self.ACS)
        self.assertEqual(len({r["key"] for r in rows}), 2)
        self.assertEqual(prbody.followup_items(42, 7, [], None, is_private=True), [])

    def test_the_verdict_section(self):
        proc = types.SimpleNamespace(steps=[types.SimpleNamespace(kind=codes.StepKind.CHECK.value,
                                                                  name=codes.CheckKind.DONE_GATE.value, id="done")])
        ans = {"answer": "approve", "reason": "acceptance-met", "ac_verdicts": [
            {"ac": 1, "status": "met", "evidence": "e"}, {"ac": 2, "status": "unmet", "evidence": "note"}]}
        lines = prbody._verdict_lines(proc, {"done": [ans]}, {"acs": [1, 2]})
        self.assertIn("`unmet` AC가 사람이 plan gate note 로 미룬 AC뿐임", lines[0])
        self.assertTrue(any(l.startswith("- AC #2 은(는) 이 PR 에 없습니다") for l in lines))
        met = dict(ans, ac_verdicts=[dict(v, status="met") for v in ans["ac_verdicts"]])
        before = prbody._verdict_lines(proc, {"done": [met]}, {"acs": [1, 2]})
        self.assertIn("`unmet` 없음", before[0])
        self.assertFalse(any("이 PR 에 없습니다" in l for l in before))


HIGH2 = """# Analysis — #42

type: feature
safety_net: none
size: small
risk: high
risk_kinds: data-migration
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
NOTE = "AC #2 은 다음 이슈로 미룬다 — 이번 PR 은 AC #1 만"


def parse3(text, stage=2, **kw):
    return acparse.parse_analysis(text, stage=3)


class Engine(S.Stage3):
    """The driver: the person's plan note leaves the criteria it names; the done gate gets them; an approve that leaves the
    deferred one unmet opens one follow-up."""

    cfg = S.config(features=ON)

    def go(self, ld, **kw):
        return self.run3(ld, acparse=S.Delegate(acparse, parse_analysis=parse3), **kw)

    def approve(self):
        return S.LA("approve", reason="acceptance-met", note="", discoveries=[], included_fixes=[],
                    ac_verdicts=[{"ac": 1, "status": "met", "evidence": "e"},
                                 {"ac": 2, "status": "unmet", "evidence": "deferred by the plan note"}],
                    _input={"done_gate": {"discoveries": [], "human_plan_decisions": [
                        {"at": "t", "note": NOTE, "acs": [2], "rolled_back": False}]}})

    def test_the_deferred_criterion_is_a_followup(self):
        ld = self.leader({"plan-gate": [{"called": False}], "done-gate": [self.approve()]})
        sess = self.sess(analyze=[{"write": {f"{S.SPECS}/analysis.md": HIGH2}, "structured": S.result()}])
        self.assertEqual(self.go(ld, session=sess), driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        self.assertEqual(self.state()["stop"]["reason"], SR.PLAN_GATE.value)
        self.go(ld, session=sess, answer={"answer": "plan", "note": NOTE})
        line = [l for l in self.log("answer") if l["who"] == "human"][-1]
        self.assertEqual(sorted(line["data"][driver.NOTE_ACS]), ["1", "2"])
        dg = [c for c in ld.calls if c["situation"] == SR.DONE_GATE.value]
        self.assertTrue(dg, self.w.out.getvalue())
        got = dg[-1]["request"].human_plan_decisions
        self.assertEqual([(d["note"], d["acs"], d["rolled_back"]) for d in got], [(NOTE, [1, 2], False)])
        st = self.state()
        keys = [f["key"] for f in st.get("followups") or ()]
        self.assertTrue(any(k.startswith("deferred:") for k in keys), (keys, self.w.out.getvalue()))
        body = next(i["body"] for i in self.gh.issues.values() if "사람이 미룬 인수 기준" in i["body"])
        self.assertIn("AC #2: The row also shows the count.", body)


class EngineOff(Engine):
    cfg = S.config()

    def test_the_deferred_criterion_is_a_followup(self):
        ld = self.leader({"plan-gate": [{"called": False}], "done-gate": [S.approve()]})
        sess = self.sess(analyze=[{"write": {f"{S.SPECS}/analysis.md": HIGH2}, "structured": S.result()}])
        self.go(ld, session=sess)
        self.go(ld, session=sess, answer={"answer": "plan", "note": NOTE})
        line = [l for l in self.log("answer") if l["who"] == "human"][-1]
        self.assertNotIn(driver.NOTE_ACS, line["data"])
        dg = [c for c in ld.calls if c["situation"] == SR.DONE_GATE.value]
        self.assertTrue(dg, self.w.out.getvalue())
        self.assertIsNone(dg[-1]["request"].human_plan_decisions)


class Records(unittest.TestCase):
    """_human_plan_decisions over this records folder and the rolled-back one plan-decision-reuse took."""

    AN = {"acs": [1, 2], "ac_text": {1: "one (must)", 2: "two (should)"}}

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.paths = pathsmod.EnginePaths(t.name, "acme/app", 42)
        os.makedirs(self.paths.issue_dir)
        self.env = types.SimpleNamespace(paths=self.paths, issue=42, stage=4, config={"features": ON}, ctx=None,
                                         state={"stop": {"reason": "plan-gate", "step": "plan"}}, say=lambda m: None)

    def write(self, folder, lines):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "log.jsonl"), "a", encoding="utf-8") as f:
            for event, who, code, note, data in lines:
                f.write(json.dumps(store.make_log_line(42, event, who=who, code=code, note=note, data=data)) + "\n")

    def plan(self, note, acs=None, an=None):
        data = {"answer": "plan", "target": None}
        if acs is not None:
            data[driver.NOTE_ACS] = J.ac_hashes(an or self.AN, acs)
        return ("answer", "human", "plan-gate", note, data)

    def decisions(self, an=None):
        with mock.patch.object(driver, "_analysis", lambda env, head: an or self.AN), \
                mock.patch.object(gitops, "head", lambda ctx: "h"):
            return driver._human_plan_decisions(self.env)

    def test_this_folder(self):
        self.write(self.paths.issue_dir, [self.plan("AC #2 later", [2]), self.plan("", [1]),
                                          ("answer", "human", "plan-gate", "x", {"answer": "rerun", "target": None}),
                                          ("answer", "leader", "plan-gate", "AC #1", {"answer": "plan", "target": None}),
                                          self.plan("no ids")])
        got = self.decisions()
        self.assertEqual([(d["note"], d["acs"], d["rolled_back"]) for d in got], [("AC #2 later", [2], False),
                                                                               ("no ids", [], False)])

    def test_a_changed_criterion_is_left_out(self):
        self.write(self.paths.issue_dir, [self.plan("AC #1, #2 later", [1, 2])])
        now = {"acs": [1, 2], "ac_text": {1: "one (must)", 2: "two, but changed (should)"}}
        self.assertEqual(self.decisions(now)[0]["acs"], [1])
        renumbered = {"acs": [1, 2], "ac_text": {1: "two (should)", 2: "one (must)"}}
        self.assertEqual(self.decisions(renumbered)[0]["acs"], [])

    def test_the_reused_rolled_back_decision(self):
        old = self.paths.issue_dir + ".rolled-back-20261218T224838Z"
        self.write(old, [self.plan("AC #2 later", [2]), self.plan("older one", [1])])
        with open(os.path.join(old, "log.jsonl"), encoding="utf-8") as f:
            ts = [json.loads(l)["ts"] for l in f]
        self.assertEqual(len([d for d in self.decisions()]), 0, "not reused → not shown")
        self.write(self.paths.issue_dir, [("human-decision-reused", "engine", "plan-gate", "",
                                           {"reuse": "same", "from": {"records": os.path.basename(old),
                                                                      "rolled_back": True, "at": ts[-1]}})])
        got = self.decisions()
        self.assertTrue(all(d["rolled_back"] for d in got))
        self.assertEqual(got[-1]["note"], "older one")

    def test_fail_closed(self):
        self.assertEqual(self.decisions(), [])
        with open(self.paths.log, "a", encoding="utf-8") as f:
            f.write("{not json\n")
        self.assertEqual(self.decisions(), [])

    def test_note_acs_on_the_answer(self):
        with mock.patch.object(driver, "_analysis", lambda env, head: self.AN), \
                mock.patch.object(gitops, "head", lambda ctx: "h"):
            got = driver._with_note_acs(self.env, {"answer": "plan"}, "AC #2, #7 later")
            self.assertEqual(list(got[driver.NOTE_ACS]), ["2"])
            self.assertEqual(driver._with_note_acs(self.env, {"answer": "plan"}, "fine"), {"answer": "plan"})
            off = types.SimpleNamespace(**dict(vars(self.env), config={}))
            self.assertEqual(driver._with_note_acs(off, None, "AC #2"), None)
            done = types.SimpleNamespace(**dict(vars(self.env), state={"stop": {"reason": "done-gate"}}))
            self.assertEqual(driver._with_note_acs(done, None, "AC #2"), None)


if __name__ == "__main__":
    unittest.main()
