"""1.5.7 A P1 (ops/v157-q-report.md §3 P1, word_app #2005 / #1965): features.plan-decision-reuse — a person's plan-gate
`plan` reused when the plan gate comes again for the same Issue. No paid call, no real gh.

  policy   plan_basis / plan_reuse: same type, risk kinds and criteria ⊆ the decided ones (same / narrowed); anything
           else — a changed or new criterion, a new risk kind, another type, no risk kinds, not risk high, a basis that
           is not one — None. The switch and the fact human_plan: risk-high removes close-as-decided only (stage 3+);
           without either every cell of the leader matrix is the one of before.
  leader   allowed_answers(…, human_plan), _allowed_fields / _plan_reuse_on (switch, request), the input's
           plan_gate.human_decision (schema-valid; absent off), the task text's sentence, _human_decision_rules (the
           person's template and added steps kept).
  driver   a person's plan answer writes plan_basis (switch on only); the next plan gate of the Issue gets
           request.human_plan and one human-decision-reused line; a changed analysis gets none; a rolled-back records
           folder's decision counts; the last answer decides.
"""

import json
import os
import tempfile
import types
import unittest
from unittest import mock

from gxengine import acparse, codes, driver, features, gitops, leader, paths as pathsmod, schema, store
from gxengine.policy import judgment as J
from tests import s3_world as S
from tests import test_leader as TL
from tests import test_leader_stage3 as TL3
from tests import test_policy_judgment as PJ
from tests.helpers.switches import pinned

SR = codes.StopReason
A = codes.LeaderAnswer
LA = S.LA
REUSE = J.PLAN_DECISION_REUSE
RISK_HIGH = codes.NarrowReason.RISK_HIGH.value


def an(acs=("Review question types can be chosen in Settings. (must)", "The choice is kept after a restart. (must)"),
       kinds=("data-migration",), risk="high", type="feature"):
    """A parsed stage-3 analysis (the fields plan_basis / plan_reuse read)."""
    return {"type": type, "risk": risk, "risk_kinds": list(kinds) if kinds is not None else None,
            "acs": list(range(1, len(acs) + 1)), "ac_text": {i + 1: t for i, t in enumerate(acs)},
            "split": False, "prerequisite_open": False}


class Policy(unittest.TestCase):
    def test_the_switch(self):
        spec = features.KNOWN[REUSE]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (False, True, None))
        self.assertFalse(features.enabled({}, REUSE))
        self.assertTrue(features.enabled({"features": {REUSE: True}}, REUSE))
        self.assertEqual(J.table()["switched"][REUSE]["removes"], {RISK_HIGH: [A.CLOSE_AS_DECIDED.value]})

    def test_basis(self):
        b = J.plan_basis(an())
        self.assertEqual((b["format"], b["type"], b["risk"], b["risk_kinds"]), (1, "feature", "high", ["data-migration"]))
        self.assertEqual(len(b["acs"]), 2)
        self.assertEqual(b["acs"], sorted(b["acs"]))
        for bad in (None, {}, {"acs": [1], "ac_text": {}}, an(acs=("  ",))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                J.plan_basis(bad)

    def test_reuse(self):
        decided = J.plan_basis(an(acs=("one (must)", "two (must)", "three (should)"), kinds=("data-migration", "other")))
        for why, now, want in (
                ("same", an(acs=("one (must)", "two (must)", "three (should)"), kinds=("other", "data-migration")),
                 J.SAME),
                ("renumbered and reordered", an(acs=("three (should)", "one (must)", "two (must)"),
                                                kinds=("data-migration", "other")), J.SAME),
                ("white space only", an(acs=("one  (must)", " two\n (must) ", "three (should)"),
                                        kinds=("data-migration", "other")), J.SAME),
                ("NFC", an(acs=("one (must)", "two (must)", "three (should)"), kinds=("data-migration", "other")),
                 J.SAME),
                ("a criterion fewer", an(acs=("one (must)", "two (must)"), kinds=("data-migration", "other")),
                 J.NARROWED),
                ("a risk kind fewer", an(acs=("one (must)", "two (must)", "three (should)")), J.NARROWED),
                ("a changed criterion", an(acs=("one (must)", "two (should)", "three (should)"),
                                           kinds=("data-migration", "other")), None),
                ("a new criterion", an(acs=("one (must)", "two (must)", "three (should)", "four (must)"),
                                       kinds=("data-migration", "other")), None),
                ("a new risk kind", an(acs=("one (must)",), kinds=("data-migration", "external-publish")), None),
                ("another type", an(acs=("one (must)",), kinds=("data-migration",), type="bug"), None),
                ("no risk kinds", an(acs=("one (must)",), kinds=None), None),
                ("empty risk kinds", an(acs=("one (must)",), kinds=()), None),
                ("not risk high", an(acs=("one (must)",), kinds=("data-migration",), risk="medium"), None)):
            with self.subTest(why=why):
                self.assertEqual(J.plan_reuse(decided, now), want)
        same = an(acs=("one (must)", "two (must)", "three (should)"), kinds=("data-migration", "other"))
        for why, basis in (("none", None), ("a list", []), ("format 2", dict(decided, format=2)),
                           ("no acs", dict(decided, acs=[])), ("a short hash", dict(decided, acs=["ab"])),
                           ("kinds not a list", dict(decided, risk_kinds="other")),
                           ("type missing", {k: v for k, v in decided.items() if k != "type"})):
            with self.subTest(basis=why):
                self.assertIsNone(J.plan_reuse(basis, same))
        decomposed = an(acs=("cafe\u0301 (must)",))
        self.assertEqual(J.plan_reuse(J.plan_basis(an(acs=("caf\u00e9 (must)",))), decomposed), J.SAME)

    def facts(self, **kw):
        return dict({"stage": 4, "seat": J.LEADER, "mode": "attended", "analysis": an(), "holds": [],
                     "switches": (REUSE,), "human_plan": J.SAME}, **kw)

    def test_risk_high_keeps_close_away_only(self):
        sit = SR.PLAN_GATE.value
        for hp in (J.SAME, J.NARROWED):
            f = self.facts(human_plan=hp)
            self.assertEqual(J.answers(sit, f), [A.PLAN.value, A.RERUN.value, A.ESCALATE.value])
            self.assertEqual(J.narrowed(sit, f), [(RISK_HIGH, (A.CLOSE_AS_DECIDED.value,))])
            self.assertEqual(J.level(sit, f), 2)
        for why, f in (("no fact", self.facts(human_plan=None)), ("an unknown fact", self.facts(human_plan="yes")),
                       ("no switch", self.facts(switches=())), ("stage 2", self.facts(stage=2)),
                       ("risk-to-leader only", self.facts(switches=(J.RISK_TO_LEADER,)))):
            with self.subTest(why=why):
                self.assertEqual(J.answers(sit, f), [A.ESCALATE.value])
        both = self.facts(switches=(REUSE, J.RISK_TO_LEADER))
        self.assertEqual(J.answers(sit, both), [A.PLAN.value, A.RERUN.value, A.ESCALATE.value])
        self.assertEqual(J.answers(sit, dict(self.facts(), seat=J.HUMAN)),
                         J.answers(sit, dict(self.facts(switches=()), seat=J.HUMAN)))
        # another rule still narrows: an open prerequisite takes plan (without risk-to-leader)
        pre = self.facts(analysis=dict(an(), prerequisite_open=True))
        self.assertEqual(J.answers(sit, pre), [A.RERUN.value, A.ESCALATE.value])

    def test_the_whole_leader_matrix_without_the_fact(self):
        """The switch alone (no human_plan) changes no cell; with the fact only a plan-gate's risk-high narrowing
        moves, and only to close-as-decided."""
        for name, (sit, f), want in PJ.leader_rows():
            if isinstance(want, Exception) or name not in ("answers", "narrowed"):
                continue
            on = dict(f, switches=tuple(f.get("switches") or ()) + (REUSE,))
            got = J.answers(sit, on) if name == "answers" else J.narrowed(sit, on)
            with self.subTest(name=name, sit=sit, stage=f["stage"], seat=f["seat"]):
                self.assertEqual(got, want)
                if name == "narrowed" and sit == SR.PLAN_GATE.value and f["seat"] == J.LEADER and f["stage"] >= 3:
                    fact = J.narrowed(sit, dict(on, human_plan=J.SAME))
                    self.assertEqual([r for r in fact if r[0] != RISK_HIGH], [r for r in want if r[0] != RISK_HIGH])
                    if RISK_HIGH in dict(want):
                        self.assertEqual(dict(fact)[RISK_HIGH],
                                         tuple(a for a in dict(want)[RISK_HIGH] if a == A.CLOSE_AS_DECIDED.value))


KINDED = TL3.ANALYSIS.replace("safety_net: {net}\n", "safety_net: {net}\nrisk_kinds: data-migration\n")
ON = {REUSE: True}


def decision(**over):
    return dict({"reuse": J.SAME, "at": "2026-12-18T11:36:13Z", "rolled_back": True, "note": "add data steps",
                 "template": "feature", "add": ["ux-review", "infra-review"], "acs": {"decided": 2, "now": 2},
                 "risk_kinds": {"decided": ["data-migration"], "now": ["data-migration"]}}, **over)


class Leader(TL3.Stage3Case):
    def world(self):
        w = TL3.World3(self.subdir(), procedure=TL.START,
                       analysis=KINDED.format(type="feature", risk="high", split="none", prerequisite="none", net="none",
                                              rows="\n".join(TL.ROWS)))
        w.done_upto("ac-format")
        w.set("plan", "running", attempts=0)
        return w

    def req(self, feats=ON, hp="default", stage=4):
        w = self.world()
        over = {"config": dict(TL.CONFIG, features=pinned(feats)), "stage": stage}
        if hp is not None:
            over["human_plan"] = decision() if hp == "default" else hp
        return TL3.plan_request(w, **over)

    def test_d9_without_it(self):
        for why, req in (("off", self.req(feats={})), ("no decision", self.req(hp=None))):
            with self.subTest(why=why):
                _, al = self.build(req)
                self.assertTrue(al.escalate_only)
                self.assertEqual(al.narrowed, [(RISK_HIGH, ("plan", "rerun", "close-as-decided"))])

    def test_the_leader_is_called_with_it(self):
        req = self.req()
        self.assertTrue(leader._plan_reuse_on(req))
        self.assertEqual(leader._allowed_fields(req)["human_plan"], J.SAME)
        inp, al = self.build(req)
        self.assertFalse(al.escalate_only)
        self.assertEqual(al.answers, ["plan", "rerun", "escalate"])
        self.assertEqual(al.narrowed, [(RISK_HIGH, ("close-as-decided",))])
        schema.validate(inp, "leader-input")
        hd = inp["plan_gate"]["human_decision"]
        self.assertEqual((hd["reuse"], hd["template"], hd["add"], hd["rolled_back"]),
                         (J.SAME, "feature", ["ux-review", "infra-review"], True))
        text = leader._instruction(req, al, "/in", ["issue.md"], [], 1, 0, [])
        self.assertIn("`plan_gate.human_decision` (plan-decision-reuse on)", text)
        off_inp, off_al = self.build(self.req(feats={}))
        self.assertNotIn("human_decision", off_inp["plan_gate"])
        off_text = leader._instruction(self.req(feats={}), off_al, "/in", ["issue.md"], [], 1, 0, [])
        self.assertNotIn("human_decision", off_text)

    def test_stage_2_and_other_situations_never(self):
        r = types.SimpleNamespace(situation=SR.DONE_GATE.value, stage=4, human_plan=decision(),
                                  config={"features": ON})
        self.assertFalse(leader._plan_reuse_on(r))
        r = types.SimpleNamespace(situation=SR.PLAN_GATE.value, stage=2, human_plan=decision(),
                                  config={"features": ON})
        self.assertFalse(leader._plan_reuse_on(r))

    def test_a_plan_keeps_the_persons_template_and_steps(self):
        req = self.req()
        self.assertEqual(self.check(req, TL3.pg({"template": "feature", "adjust": TL3.adjust("ux-review")})), [])
        bare = TL3.pg({"template": "feature"})
        inp, _ = self.build(req)
        msgs = leader._human_decision_rules(bare["plan"], inp, ["design"], [])
        self.assertEqual(len(msgs), 1)
        self.assertIn("['ux-review']", msgs[0][1])           # infra-review: the catalog no longer offers it
        self.assertIn(codes.LeaderFormatReason.ADJUST_INVALID.value, self.check(req, bare))
        other = leader._human_decision_rules({"template": "bug"}, inp, ["design"], ["ux-review"])
        self.assertIn("named template 'feature'", other[0][1])
        self.assertEqual(leader._human_decision_rules({"template": "x"}, {"plan_gate": {}}, [], []), [])


BASE = """# Analysis — #42

type: feature
safety_net: none
size: small
risk: high
risk_kinds: data-migration
split: none
prerequisite: none

## Acceptance criteria

- AC #1: The settings screen shows a quiz type row. (must)
{more}
## Requirement map

| Issue requirement | AC |
|---|---|
| Show the quiz type | AC #1 |

## Assumptions

- The existing selector sheet is reused.
"""
HIGH = BASE.format(more="")
WIDER = BASE.format(more="- AC #2: The row also shows the count. (should)\n")


def parse3(text, stage=2, **kw):
    return acparse.parse_analysis(text, stage=3)


class Engine(S.Stage3):
    """The driver: the person's plan answer leaves its basis; the next plan gate of the Issue gets the decision."""

    cfg = S.config(features=ON)

    def setUp(self):
        super().setUp()
        self.acparse = S.Delegate(acparse, parse_analysis=parse3)

    def go(self, ld, **kw):
        return self.run3(ld, acparse=self.acparse, **kw)

    def first(self, ld, second=HIGH):
        sess = self.sess(analyze=[{"write": {f"{S.SPECS}/analysis.md": HIGH}, "structured": S.result()},
                                  {"write": {f"{S.SPECS}/analysis.md": second}, "structured": S.result()}])
        rc = self.go(ld, session=sess)
        self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        self.assertEqual(self.state()["stop"]["reason"], SR.PLAN_GATE.value)
        return sess

    def script(self):
        return self.leader({"plan-gate": [{"called": False}, S.plan_ok("feature")],
                            "done-gate": [LA("rerun", step="analyze", reason="analysis-gap", note="again"),
                                          S.approve()]})

    def test_the_decision_is_reused_on_the_next_plan_gate(self):
        ld = self.script()
        sess = self.first(ld)
        self.go(ld, session=sess, answer={"answer": "plan", "note": "go on with the data steps", "add": ["ux-review"]})
        line = [l for l in self.log("answer") if l["who"] == "human"][-1]
        basis = line["data"][driver.PLAN_BASIS]
        self.assertEqual((basis["type"], basis["risk_kinds"], len(basis["acs"]), basis["add"], basis["template"]),
                         ("feature", ["data-migration"], 1, ["ux-review"], None))
        pg = [c for c in ld.calls if c["situation"] == SR.PLAN_GATE.value]
        self.assertGreaterEqual(len(pg), 2, self.w.out.getvalue())
        self.assertIsNone(pg[0]["request"].human_plan)
        hp = pg[-1]["request"].human_plan
        self.assertEqual((hp["reuse"], hp["note"], hp["add"], hp["rolled_back"], hp["acs"]),
                         (J.SAME, "go on with the data steps", ["ux-review"], False, {"decided": 1, "now": 1}))
        used = self.log(codes.LogEvent.HUMAN_DECISION_REUSED.value)
        self.assertEqual(len(used), 1)
        self.assertEqual((used[0]["data"]["reuse"], used[0]["data"]["from"]["records"]), (J.SAME, "42"))

    def test_a_wider_analysis_is_asked_again(self):
        ld = self.script()
        sess = self.first(ld, second=WIDER)
        self.go(ld, session=sess, answer={"answer": "plan", "note": "ok"})
        pg = [c for c in ld.calls if c["situation"] == SR.PLAN_GATE.value]
        self.assertTrue(all(c["request"].human_plan is None for c in pg))
        self.assertFalse(self.log(codes.LogEvent.HUMAN_DECISION_REUSED.value))



class EngineOff(Engine):
    """The switch off (the default): no basis on the answer line, no decision on any plan gate."""

    cfg = S.config()

    def test_the_decision_is_reused_on_the_next_plan_gate(self):
        ld = self.script()
        sess = self.first(ld)
        self.go(ld, session=sess, answer={"answer": "plan", "note": "ok"})
        line = [l for l in self.log("answer") if l["who"] == "human"][-1]
        self.assertNotIn(driver.PLAN_BASIS, line["data"])
        pg = [c for c in ld.calls if c["situation"] == SR.PLAN_GATE.value]
        self.assertGreaterEqual(len(pg), 2, self.w.out.getvalue())
        self.assertTrue(all(c["request"].human_plan is None for c in pg))
        self.assertFalse(self.log(codes.LogEvent.HUMAN_DECISION_REUSED.value))


class Records(unittest.TestCase):
    """_last_human_plan_answer / _human_plan_reuse over this records folder and the rolled-back ones."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = t.name
        self.paths = pathsmod.EnginePaths(self.home, "acme/app", 42)
        os.makedirs(self.paths.issue_dir)
        self.basis = dict(J.plan_basis(an()), template="feature", add=["ux-review"])
        self.env = types.SimpleNamespace(paths=self.paths, issue=42, stage=4, config={"features": ON},
                                         state={"stop": {"reason": "plan-gate", "step": "plan", "at": "t1"}},
                                         ctx=None, log=self.log_line, logged=[])

    def log_line(self, event, **fields):
        self.env.logged.append((event, fields))

    def write(self, folder, lines):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "log.jsonl"), "a", encoding="utf-8") as f:
            for who, code, answer, data in lines:
                line = store.make_log_line(42, "answer", who=who, code=code, note="n " + folder[-5:],
                                           data=dict({"answer": answer, "target": None}, **data))
                f.write(json.dumps(line) + "\n")

    def reuse(self, analysis=None):
        with mock.patch.object(driver, "_analysis", lambda env, head: analysis or an()), \
                mock.patch.object(gitops, "head", lambda ctx: "h"):
            return driver._human_plan_reuse(self.env)

    def test_a_rolled_back_folder_counts(self):
        old = self.paths.issue_dir + ".rolled-back-20261218T224838Z"
        self.write(old, [("human", "plan-gate", "plan", {driver.PLAN_BASIS: self.basis})])
        self.write(self.paths.issue_dir, [("leader", "plan-gate", "rerun", {})])
        hp = self.reuse()
        self.assertEqual((hp["reuse"], hp["rolled_back"], hp["template"], hp["add"]), (J.SAME, True, "feature",
                                                                                      ["ux-review"]))
        self.assertEqual(self.env.logged[0][1]["data"]["from"]["records"], "42.rolled-back-20261218T224838Z")
        self.reuse()
        self.assertEqual(len(self.env.logged), 1, "once per stop")

    def test_the_last_answer_decides(self):
        old = self.paths.issue_dir + ".rolled-back-20261218T224838Z"
        self.write(old, [("human", "plan-gate", "plan", {driver.PLAN_BASIS: self.basis})])
        self.write(self.paths.issue_dir, [("human", "plan-gate", "rerun", {})])
        self.assertIsNone(self.reuse())
        self.write(self.paths.issue_dir, [("human", "plan-gate", "plan", {driver.PLAN_BASIS: self.basis})])
        self.assertEqual(self.reuse()["rolled_back"], False)

    def test_fail_closed(self):
        self.assertIsNone(self.reuse())                                       # no answer at all
        self.write(self.paths.issue_dir, [("human", "plan-gate", "plan", {})])
        self.assertIsNone(self.reuse())                                       # no basis (switch off then)
        self.write(self.paths.issue_dir, [("human", "done-gate", "approve", {}),
                                          ("human", "plan-gate", "plan", {driver.PLAN_BASIS: self.basis})])
        self.assertIsNone(self.reuse(an(kinds=("data-migration", "external-publish"))))
        other = os.path.join(os.path.dirname(self.paths.issue_dir), "142.rolled-back-x")
        self.write(other, [("human", "plan-gate", "plan", {driver.PLAN_BASIS: self.basis})])
        self.assertEqual([n for n, _ in driver._archived_records(self.env)], [])        # another Issue's folder
        with open(self.paths.log, "a", encoding="utf-8") as f:
            f.write("{not json\n")
        self.assertIsNone(self.reuse(), "this folder's log unreadable")
        self.assertFalse(self.env.logged)


if __name__ == "__main__":
    unittest.main()
