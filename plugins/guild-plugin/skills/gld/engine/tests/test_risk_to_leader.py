"""1.2.0 D1 (plan-e-3 §2.2 ③-d): features.risk-to-leader — the level-2 stops go to the leader, the level-3 ones stay
a human's. No paid call, no real gh.

  policy      with the switch (facts switches, stage 3+) policy.judgment keeps `plan` / `rerun` / `close-as-decided`
              at the plan gate for a risk-high analysis whose risk_kinds names no level-3 kind (from stage 3), a split
              proposal, an open prerequisite and a bug Issue offered no repro-red template; a not-reproduced repro-red
              run is the leader's (to_human None). Everything else — every other situation, the human's rows, the
              level-3 kinds, no risk_kinds, stage 2 — is the answer of before (the whole P-d leader matrix).
  leader      allowed_answers(…, switches) and _allowed_fields: the switch reaches the policy only when in effect.
  driver      rule 1: a leader plan that takes a bug Issue onto a template without repro-red is taken (the disclosure
              shows fix-without-repro); rule 2: the leader is asked at on-fail-exceeded with the facts in its failure
              summary, and its escalate is the human's not-reproduced stop (close-as-decided among the answers).
  replay      a stage-3+ plan gate's answer schema from the templates at the recorded base (plan_role_steps_of);
              the variant risk-to-leader — a recorded plan gate becomes the switch-on call (instruction, `allowed`,
              the schema of the changed input: variant_schema).
"""

import os
import types
import unittest

from gxengine import codes, driver, features, leader
from gxengine.policy import judgment as J
from tests import c_world as W
from tests import s3_world as S
from tests import test_e4_bug_guard as E4
from tests import test_leader as TL
from tests import test_leader_stage3 as TL3
from tests import test_policy_judgment as PJ
from tests.helpers.switches import pinned

SR = codes.StopReason
A = codes.LeaderAnswer
LA = W.leader_answer
RISK = J.RISK_TO_LEADER
ON = {"disclosure": True, RISK: True}
GAINED = {A.PLAN.value, A.RERUN.value, A.CLOSE_AS_DECIDED.value}
SWITCHED_REASONS = {codes.NarrowReason.SPLIT_PROPOSED.value, codes.NarrowReason.PREREQUISITE_OPEN.value,
                    codes.NarrowReason.BUG_WITHOUT_REPRO.value, codes.NarrowReason.RISK_HIGH.value}


class Policy(unittest.TestCase):
    def test_the_switch_is_a_known_feature_needing_disclosure(self):
        self.assertEqual(J.RISK_TO_LEADER, "risk-to-leader")
        self.assertEqual(features.KNOWN[RISK]["requires"], ("disclosure",))

    def test_risk_level(self):
        an = {"type": "feature", "split": False, "prerequisite_open": False, "risk": "high"}
        for kinds, stage, off, on in (
                (["touches-security"], 3, 3, 2), (["other", "personal-data"], 3, 3, 2), (["touches-security"], 4, 2, 2),
                (["data-migration"], 3, 3, 3), (["touches-security", "public-api-break"], 4, 3, 3),
                (None, 3, 3, 3), ([], 4, 3, 3), (["touches-security"], 2, 3, 3)):
            f = {"stage": stage, "analysis": dict(an, risk_kinds=kinds)}
            with self.subTest(kinds=kinds, stage=stage):
                self.assertEqual(J.level(J.RISK, f), off)
                self.assertEqual(J.level(J.RISK, dict(f, switches=(RISK,))), on)
                self.assertEqual(J.level(J.RISK, dict(f, switches=("allow-test-change",))), off)

    def test_not_reproduced(self):
        f = {"stage": 3, "mode": "unattended", "repro_not_red": True}
        self.assertEqual(J.to_human(SR.ON_FAIL_EXCEEDED.value, f), SR.NOT_REPRODUCED.value)
        self.assertIsNone(J.to_human(SR.ON_FAIL_EXCEEDED.value, dict(f, switches=(RISK,))))
        self.assertEqual(J.level(SR.ON_FAIL_EXCEEDED.value, dict(f, seat=J.LEADER, switches=(RISK,), plan_done=True)),
                         2)
        for reason in (SR.RULE_UNFILLABLE.value, SR.BASE_RED.value, SR.ABSOLUTE_LIMIT.value, SR.IRREVERSIBLE_CHANGE.value):
            self.assertEqual(J.to_human(reason, dict(f, switches=(RISK,))), J.NO_CALL)

    def test_the_whole_leader_matrix(self):
        """Every cell of the P-d leader matrix with the switch: only the plan gate of stage 3+ gains answers, only
        plan / rerun / close-as-decided, only where a switched rule narrowed it; the human's row never moves; the
        level-3 kinds keep risk-high."""
        gained = 0
        for name, (sit, f), want in PJ.leader_rows():
            if isinstance(want, Exception) or name not in ("answers", "narrowed"):
                continue
            on = dict(f, switches=(RISK,))
            got = J.answers(sit, on) if name == "answers" else J.narrowed(sit, on)
            with self.subTest(name=name, sit=sit, stage=f["stage"], seat=f["seat"]):
                if f["seat"] == J.HUMAN or f["stage"] < 3 or sit != SR.PLAN_GATE.value:
                    self.assertEqual(got, want)
                    continue
                if name == "narrowed":
                    self.assertEqual([r for r in got if r[0] not in SWITCHED_REASONS],
                                     [r for r in want if r[0] not in SWITCHED_REASONS])
                    kinds = (f["analysis"] or {}).get("risk_kinds")
                    if f["analysis"].get("risk") == "high" and (not kinds or set(kinds) & {
                            k for k, row in J.table()["kinds"].items() if row.get("level") == 3}) and \
                            J.level(J.RISK, f) == 3:
                        self.assertIn(codes.NarrowReason.RISK_HIGH.value, dict(got))
                    continue
                self.assertTrue(set(want) <= set(got), (want, got))
                self.assertTrue(set(got) - set(want) <= GAINED, (want, got))
                if set(got) != set(want):
                    gained += 1
                    self.assertTrue(SWITCHED_REASONS & set(dict(J.narrowed(sit, f))))
        self.assertGreater(gained, 100)


class Leader(unittest.TestCase):
    def plan_gate(self, analysis, **kw):
        proc, state, base = TL._cell(SR.PLAN_GATE.value, "base")
        base.update(analysis=dict(base["analysis"], safety_net="none", **analysis), templates=TL3.ALL_TEMPLATES)
        base.update(kw)
        return leader.allowed_answers(SR.PLAN_GATE.value, state, proc, TL.STEP_OF[SR.PLAN_GATE.value], stage=3,
                                      **base)

    def test_allowed_answers_takes_the_switch(self):
        for analysis in ({"split": True}, {"prerequisite_open": True},
                         {"risk": "high", "risk_kinds": ["touches-security"]}):
            with self.subTest(analysis=analysis):
                off = self.plan_gate(analysis)
                on = self.plan_gate(analysis, switches=(RISK,))
                self.assertNotIn(A.PLAN.value, off.answers)
                self.assertIn(A.PLAN.value, on.answers)
                self.assertEqual(on.human_answers, off.human_answers)
        human = self.plan_gate({"risk": "high", "risk_kinds": ["data-migration"]}, switches=(RISK,))
        self.assertTrue(human.escalate_only)

    def test_allowed_fields_pass_it_when_in_effect(self):
        for stage, feats, want in ((4, ON, (RISK,)), (3, ON, (RISK,)), (4, {RISK: True}, None), (4, {}, None)):
            with self.subTest(stage=stage, features=feats):          # 1.2.0 K1: the rest written off
                r = types.SimpleNamespace(stage=stage, config=S.config(features=pinned(feats)))
                self.assertEqual(leader._risk_to_leader_on(r), want is not None)

    def test_on_by_default(self):
        """1.2.0 K1: risk-to-leader and disclosure are on by default — in effect from stage 3 with no settings, off
        when the repository writes either false."""
        for stage, cfg, want in ((4, S.config(), True), (3, S.config(), True), (2, S.config(), False),
                                 (4, S.config(features={RISK: False}), False),
                                 (4, S.config(features={"disclosure": False}), False)):
            with self.subTest(stage=stage, features=cfg.get("features")):
                self.assertIs(leader._risk_to_leader_on(types.SimpleNamespace(stage=stage, config=cfg)), want)
        r2 = types.SimpleNamespace(stage=2, config=S.config(features=ON))
        self.assertFalse(leader._risk_to_leader_on(r2))


class Rule1On(S.Stage3):
    """#1910 with the switch: the leader's safety-net plan of a bug Issue is taken, not handed to a human."""

    cfg = S.config(features=ON)

    def setUp(self):
        super().setUp()
        self.w.set_gh(E4.gh())

    def test_the_plan_is_taken(self):
        ld = self.leader({"plan-gate": [LA("rerun", step="analyze", reason="analysis-gap", note="refactor?"),
                                        S.plan_ok("safety-net")]})
        session = self.sess(analyze=[
            {"write": {f"{S.SPECS}/analysis.md": S.analysis(type="bug")}, "structured": S.result()},
            {"write": {f"{S.SPECS}/analysis.md": S.analysis(type="refactor", safety_net="only")},
             "structured": S.result()}])
        self.run3(ld, mode="unattended", session=session)
        st = self.state()
        stop = st.get("stop") or {}
        self.assertNotEqual((stop.get("status"), stop.get("reason")), ("needs_human", "plan-gate"), stop)
        self.assertEqual(self.procedure()["origin"]["template"], "safety-net")
        self.assertFalse([l for l in self.log("warning") if "bug-without-repro-red" in (l.get("note") or "")])
        pg = [c for c in ld.calls if c["situation"] == SR.PLAN_GATE.value]
        self.assertEqual(len(pg), 2)
        self.assertEqual(pg[-1]["request"].bug_issue["repro_templates"], ["bug"])


class Rule2On(S.Stage3):
    """The bug template on an Issue already fixed (E4.Rule2NotReproduced) with the switch: the leader decides."""

    cfg = S.config(path_rules=[{"kind": "test-code", "globs": ["test/**/*_test.dart"]}, S.SAFETY_NET], features=ON)
    extra = dict(E4.FILES)
    make_session = E4.Rule2NotReproduced.make_session
    make_runner = E4.Rule2NotReproduced.make_runner
    make_results = E4.Rule2NotReproduced.make_results

    def setUp(self):
        super().setUp()
        self.w.set_gh(E4.gh())
        self.before, self.fix, self.other = E4.history_commits(self.w.repo)

    def go(self, answer, mode="unattended"):
        ld = self.leader({"plan-gate": [S.plan_ok("bug")], "on-fail-exceeded": [answer]})
        rc = self.run3(ld, mode=mode, session=self.make_session(), runner=self.make_runner(),
                       results=self.make_results())
        return ld, rc

    def test_the_leader_is_asked_with_the_facts(self):
        ld, _ = self.go(LA("escalate", reason="needs-human-decision",
                           recommendation={"answer": "close-as-decided", "step": None, "note": "fixed by #1905"}))
        calls = [c for c in ld.calls if c["situation"] == SR.ON_FAIL_EXCEEDED.value]
        self.assertEqual(len(calls), 1)
        text = calls[0]["request"].failure_summary
        self.assertIn(driver.NOT_REPRODUCED_LEADER, text)
        self.assertIn(REPRO_PATH, text)
        self.assertIn(f"- {self.fix[:12]} ", text)
        self.assertTrue(os.path.isfile(os.path.join(self.w.paths().issue_dir, E4.defaults.NOT_REPRODUCED_FILE)))

    def check_escalate(self, mode):
        _, rc = self.go(LA("escalate", reason="needs-human-decision",
                           recommendation={"answer": "close-as-decided", "step": None, "note": "fixed by #1905"}),
                        mode=mode)
        self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        stop = self.state()["stop"]
        self.assertEqual((stop["status"], stop["reason"], stop["step"]), ("needs_human", "not-reproduced", "repro-red"))
        self.assertEqual(stop["allowed_answers"], ["rerun", "close-as-decided", "escalate"])
        self.assertEqual(stop["recommendation"]["answer"], "close-as-decided")
        self.assertIn('does not conclude "already fixed"', stop["note"])
        self.assertEqual(self.sstep("repro-red")["status"], "needs_human")
        answers = [l for l in self.log("answer") if l.get("who") == "leader"]
        self.assertEqual(answers[-1]["data"]["answer"], "escalate")

    def test_its_escalate_is_the_human_s_not_reproduced_stop(self):
        self.check_escalate("unattended")

    def test_attended_too(self):
        self.check_escalate("attended")

    def test_the_human_may_close_it_then(self):
        self.check_escalate("unattended")
        ld = self.leader({})
        rc = self.run3(ld, mode="unattended", answer={"answer": "close-as-decided", "close_reason": "completed",
                                                       "note": "Fixed by #1905."})
        self.assertEqual(rc, driver.EXIT_OK, self.w.out.getvalue())
        self.assertEqual(self.state()["closed"]["reason"], "completed")

    def test_a_rerun_answer_runs_reproduce_again(self):
        ld, _ = self.go(LA("rerun", step="reproduce", reason="real-defect", note="throw a real exception"))
        self.assertIn(SR.ON_FAIL_EXCEEDED.value, [c["situation"] for c in ld.calls])
        self.assertGreaterEqual(len([c for c in self.session.calls if c["step"] == "reproduce"]), 2)


class ReplayPlanGateSchema(unittest.TestCase):
    """replay: a stage-3+ plan gate's answer schema needs the request's plan_role_steps, which no record keeps —
    replay.plan_role_steps_of reads them from the templates the repository held at the recorded base (the plugin
    default for one it did not hold), as driver._plan_gate_facts gave them."""

    def test_role_steps_of_the_templates_at_the_base(self):
        import tempfile
        from gxengine import replay
        from tests.helpers.gitrepo import GitRepo
        with tempfile.TemporaryDirectory() as tmp:
            repo = GitRepo.create(tmp, files={".claude/guild/procedures/bug.yaml": S.tpl("bug", S.bug_steps())},
                                   with_remote=False)
            base = repo.head()
            repo.write(".claude/guild/procedures/bug.yaml", S.tpl("bug", S.bug_steps()[:1]))
            repo.commit("later: fewer steps")
            inp = {"stage": 4, "situation": "plan-gate",
                   "plan_gate": {"templates": [{"name": "bug", "steps": []}, {"name": "feature", "steps": []}]}}
            got = replay.plan_role_steps_of(inp, {"base_sha": base}, repo.path, environ=repo.env)
            want = [st["id"] for st in S.bug_steps() if "role" in st]
            from gxengine import instructions
            want += [st["id"] for st in instructions.load_default_template("feature", stage=4)["steps"]
                     if "role" in st and st["id"] not in want]
            self.assertEqual(got, want)
            self.assertIsNone(replay.plan_role_steps_of(dict(inp, stage=2), {"base_sha": base}, repo.path,
                                                        environ=repo.env))
            self.assertIsNone(replay.plan_role_steps_of({"stage": 4, "situation": "blocked"}, {"base_sha": base},
                                                        repo.path, environ=repo.env))
            bad = {"stage": 4, "plan_gate": {"templates": [{"name": "no-such-template", "steps": []}]}}
            self.assertIsNone(replay.plan_role_steps_of(bad, {"base_sha": base}, repo.path, environ=repo.env))


class ReplayVariant(unittest.TestCase):
    """replay variant risk-to-leader: a recorded plan-gate session becomes the call of the engine with the switch on
    — the instruction and `allowed` (the schema is replay.variant_schema's)."""

    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def call(self, analysis, feats, situation=SR.PLAN_GATE.value, bug=None):
        proc, state, kw = TL._cell(situation, "base")
        kw.update(mode="unattended")
        if situation == SR.PLAN_GATE.value:
            kw.update(analysis=dict(kw["analysis"], safety_net="none", **analysis), templates=TL3.ALL_TEMPLATES,
                      bug_issue=bug)
        r = types.SimpleNamespace(situation=situation, paths=types.SimpleNamespace(issue=7), step=TL.STEP_OF[situation],
                                  stage=4, disclosure=None, config=S.config(features=pinned(feats)),  # 1.2.0 K1
                                  kind="check")
        sw = {"switches": (RISK,)} if leader._risk_to_leader_on(r) else {}
        al = leader.allowed_answers(situation, state, proc, TL.STEP_OF[situation], stage=4, **kw, **sw)
        text = leader._instruction(r, al, "/rec/7/runs/plan/1/in", ["leader-input.json"], [], 1, 0, [])
        return text, al

    def session(self, text, al, situation=SR.PLAN_GATE.value):
        import json
        import tempfile
        in_dir = os.path.join(tempfile.mkdtemp(dir=self._tmp.name), "in")
        os.makedirs(in_dir)
        inp = {"stage": 4, "situation": situation, "allowed": al.to_json()}
        if situation == SR.PLAN_GATE.value:
            inp["plan_gate"] = {"requirement_rows": [{"row": "R1"}], "templates": [{"name": "bug", "steps": ["fix"]}],
                                "catalog": [], "current_template": None}
        with open(os.path.join(in_dir, "leader-input.json"), "w", encoding="utf-8") as f:
            f.write(json.dumps(inp) + "\n")
        return {"instruction": text}, in_dir

    def apply(self, brief, in_dir):
        import json
        from unittest import mock
        from gxengine import replay_variants
        with mock.patch.object(replay_variants.schema, "validate", lambda *a, **k: None):
            got, _ = replay_variants.get(RISK)(brief, in_dir)
        with open(os.path.join(in_dir, "leader-input.json"), encoding="utf-8") as f:
            return got, json.load(f)

    def test_a_plan_gate_becomes_the_switch_on_call(self):
        bug = {"evidence": ["label bug"], "repro_templates": []}
        for analysis, b in (({"split": True}, None), ({"prerequisite_open": True}, None), ({"type": "bug"}, bug),
                            ({"split": True, "prerequisite_open": True}, None)):
            with self.subTest(analysis=analysis):
                off, al_off = self.call(analysis, {}, bug=b)
                on, al_on = self.call(analysis, ON, bug=b)
                self.assertNotIn(A.PLAN.value, al_off.answers)
                self.assertIn(A.PLAN.value, al_on.answers)
                got, inp = self.apply(*self.session(off, al_off))
                self.assertEqual(got["instruction"], on)
                self.assertEqual(inp["allowed"]["answers"], al_on.answers)
                self.assertEqual(inp["allowed"]["narrowed"], al_on.to_json()["narrowed"])

    def test_text_only(self):
        """A plan gate whose answers the switch does not change still gets the switch-on sentences."""
        off, al_off = self.call({}, {})
        on, al_on = self.call({}, ON)
        self.assertEqual(al_off.answers, al_on.answers)
        self.assertNotEqual(off, on)
        got, inp = self.apply(*self.session(off, al_off))
        self.assertEqual(got["instruction"], on)
        self.assertEqual(inp["allowed"], al_off.to_json())

    def test_not_applicable(self):
        from gxengine import replay_variants
        off, al = self.call({}, {}, situation=SR.BLOCKED.value)
        with self.assertRaises(replay_variants.VariantError):
            self.apply(*self.session(off, al, situation=SR.BLOCKED.value))
        brief, in_dir = self.session(*self.call({}, {}))
        for inp in ({"stage": 2, "plan_gate": {}, "allowed": {}}, {"stage": 4, "done_gate": {}, "allowed": {}}):
            import json
            with open(os.path.join(in_dir, "leader-input.json"), "w", encoding="utf-8") as f:
                f.write(json.dumps(inp))
            with self.subTest(inp=inp), self.assertRaises(replay_variants.VariantError):
                self.apply(dict(brief), in_dir)
        self.assertIn(RISK, replay_variants.names())
        self.assertIn(RISK, replay_variants.NEEDS_SCHEMA)

    def test_the_schema_of_the_changed_input(self):
        from gxengine import replay
        off, al_off = self.call({"split": True}, {})
        brief, in_dir = self.session(off, al_off)
        item = {"dir": os.path.dirname(in_dir)}
        rb = replay.Rebuilt()
        rb.schema, rb.plan_role_steps, rb.config = {"recorded": True}, ["fix"], S.config()
        self.assertEqual(replay.variant_schema(item, in_dir, rb), {"recorded": True})      # input unchanged
        self.apply(brief, in_dir)
        import shutil
        orig = os.path.join(self._tmp.name, "orig")
        os.makedirs(os.path.join(orig, "in"))
        brief0, in0 = self.session(off, al_off)
        shutil.copy(os.path.join(in0, "leader-input.json"), os.path.join(orig, "in", "leader-input.json"))
        got = replay.variant_schema({"dir": orig}, in_dir, rb)
        self.assertIn(A.PLAN.value, got["properties"]["answer"]["enum"])
        self.assertIn(replay.VARIANT_SCHEMA_DIFFERENCE, rb.differences)
        self.assertIsNone(replay.recompute_leader_schema({"situation": "plan-gate", "stage": 4,
                                                           "allowed": al_off.to_json()}))


REPRO_PATH = E4.REPRO


if __name__ == "__main__":
    unittest.main()
