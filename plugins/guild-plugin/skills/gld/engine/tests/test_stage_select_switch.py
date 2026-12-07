"""1.2.0 L6 (plan-4-5 §3.2 L6) — the `stage-select` feature switch: the plan answer's revision skips the optional
steps policy.stages.select drops on the analysis and the plan-gate leader's `plan.drop`; the developer's change puts
back a dropped step it makes necessary; design-format goes in after design / diagnose with role-text-v2 too.

Off     no features.stage-select (or not built): the procedure, the state, the plan-gate request, its schema and
        task text of before.
On      state.stage_select, steps skipped with reason `stage-select`, plan_gate.stage_select in the leader input,
        `plan.drop` in its schema, the task text's drop sentence, 「단계 선택」 in the work log.
"""
import json
import unittest
from unittest import mock

from gxengine import acparse, codes, contracts, driver, features, instructions, leader, prbody, procedure, schema
from gxengine.policy import stages
from tests import s3_world as S

SPECS = S.SPECS
ON = {"disclosure": True, "role-text-v2": True, "stage-select": True}   # 1.2.0 FR1: with what it requires


def built(value=True):
    return mock.patch.dict(features.KNOWN["stage-select"], built=value)


def feature_steps():
    """The world's feature template with the optional steps the rules name."""
    steps = S.feature_steps()
    i = next(k for k, s in enumerate(steps) if s["id"] == "review")
    return steps[:i + 1] + [S.review_step("review-design", "tech-lead"), S.review_step("qa", "qa")] + steps[i + 1:]


def tpl(*ids, roles=True):
    return {"template": "feature", "steps": [{"id": i, "role": "x"} if roles else {"id": i} for i in ids]}


class Policy(unittest.TestCase):
    T = tpl("test-cases", "design", "implement", "review-design", "review-tests", "review-audit", "qa")

    def test_leader_droppable(self):
        self.assertEqual(stages.leader_droppable(self.T), ["design", "review-design", "qa"])
        self.assertEqual(set(stages.table()["leader_drop"]) & set(stages.table()["always"]), set())
        self.assertEqual(stages.leader_droppable(tpl("qa", roles=False)), [], "a step without a role never")

    def test_put_back_engine_drop(self):
        """An engine drop goes back when select keeps it on what is known now — the change or a later fact."""
        small = {"size": "small", "surfaces": ["none"]}
        dropped = [{"step": "review-design", "by": stages.BY_ENGINE}, {"step": "qa", "by": stages.BY_ENGINE}]
        self.assertEqual(stages.put_back(self.T, dropped, small, small, ["src/app.py"], 42), [])
        got = stages.put_back(self.T, dropped, small, small, ["src/settings_screen.dart"], 42)
        self.assertEqual([(r["step"], r["rules"]) for r in got], [("qa", ["qa-surfaces"])])
        got = stages.put_back(self.T, dropped, small, dict(small, structure="tidy-first"), ["src/app.py"], 42)
        self.assertEqual([(r["step"], r["rules"]) for r in got], [("review-design", ["review-design-size"])])

    def test_put_back_leader_drop(self):
        """A leader drop goes back only when a keep rule is true now and was not on what the leader saw."""
        an = {"size": "medium"}
        dropped = [{"step": "review-design", "by": stages.BY_LEADER}, {"step": "qa", "by": stages.BY_LEADER}]
        self.assertEqual(stages.put_back(self.T, dropped, an, an, ["src/app.py"], 42), [],
                         "review-design's size rule was already true: the leader's reason stands")
        got = stages.put_back(self.T, dropped, an, an, ["web/pages/settings.tsx"], 42)
        self.assertEqual([(r["step"], r["by"]) for r in got], [("qa", stages.BY_LEADER)])
        self.assertEqual(stages.put_back(self.T, dropped, an, an, None, 42), [], "the change unknown: nothing")

    def test_put_back_follows(self):
        t = tpl("test-cases", "ac-coverage", "implement")
        t["steps"][1].pop("role")
        dropped = [{"step": "test-cases", "by": stages.BY_ENGINE}, {"step": "ac-coverage", "by": stages.BY_ENGINE}]
        got = stages.put_back(t, dropped, {"changes": "docs-only"}, {"changes": "docs-only"}, ["src/a.py"], 42)
        self.assertEqual([r["step"] for r in got], ["test-cases", "ac-coverage"])


class BackTo(unittest.TestCase):
    def test_a_selected_out_step_stays_out(self):
        """statemachine.back_to resets every later step but one the stage selection skipped."""
        from gxengine import statemachine
        raw = {"format": 1, "issue": 42, "revision": 2, "origin": {"template": "t", "version": "1", "start": "s"},
               "steps": [{"id": "implement", "role": "developer", "inputs": [], "outputs": []},
                         {"id": "review", "role": "tester", "inputs": [], "outputs": [], "checks": ["test-quality"]},
                         {"id": "qa", "role": "qa", "inputs": [], "outputs": [], "checks": ["test-quality"]},
                         {"id": "done-gate", "check": "done-gate"}, {"id": "pr", "op": "create-pr"}]}
        proc = procedure.Procedure(raw)
        state = {"revision": 2, "steps": [{"id": "implement", "status": "done", "latest_attempt": 1},
                                     {"id": "review", "status": "failed", "latest_attempt": 1},
                                     {"id": "qa", "status": "skipped", "latest_attempt": None,
                                      "reason": codes.STAGE_SELECT_SKIP_REASON, "detail": "rule: qa-surfaces"},
                                     {"id": "done-gate", "status": "pending", "latest_attempt": None},
                                     {"id": "pr", "status": "pending", "latest_attempt": None}]}
        statemachine.back_to(state, proc, "implement", cause="review")
        self.assertEqual([s["status"] for s in state["steps"]], ["pending", "pending", "skipped", "pending", "pending"])
        self.assertEqual(prbody.STAGE_SELECT_BY_LEADER, stages.BY_LEADER)


class DesignFormat(unittest.TestCase):
    """data/steps/design-format.json `when`: after design (or diagnose), on_fail back to it twice — only with
    role-text-v2 AND stage-select enabled."""

    def proc(self, writer="design"):
        raw = {"format": 1, "issue": 42, "revision": 2, "origin": {"template": "t", "version": "1", "start": "s"},
               "steps": [{"id": "plan", "check": "plan-gate"},
                         {"id": writer, "role": "tech-lead", "inputs": [], "outputs": [f"{SPECS}/skeleton.md"]},
                         {"id": "implement", "role": "developer", "inputs": [], "outputs": []},
                         {"id": "review", "role": "tester", "inputs": [], "outputs": [], "checks": ["test-quality"]},
                         {"id": "done-gate", "check": "done-gate"}, {"id": "pr", "op": "create-pr"}]}
        return procedure.Procedure(raw)

    def test_both_switches(self):
        on = {"role-text-v2", "stage-select"}
        for writer in ("design", "diagnose"):
            with self.subTest(writer=writer):
                steps = contracts.planned_steps(self.proc(writer), 3, lambda f: f in on)
                ids = [s["id"] for s in steps]
                self.assertEqual(ids[ids.index(writer) + 1], "design-format")
                df = steps[ids.index("design-format")]
                self.assertEqual(df["on_fail"], {"back_to": writer, "max": 2})
        for only in ({"role-text-v2"}, {"stage-select"}, set()):
            with self.subTest(only=only):
                steps = contracts.planned_steps(self.proc(), 3, lambda f: f in only)
                self.assertNotIn("design-format", [s["id"] for s in steps or ()])

    def test_no_writer_no_step(self):
        p = self.proc("design")
        raw = p.to_json()
        raw["steps"] = [s for s in raw["steps"] if s["id"] != "design"]
        steps = contracts.planned_steps(procedure.Procedure(raw), 3, lambda f: True)
        self.assertNotIn("design-format", [s["id"] for s in steps or ()])


class LeaderSchema(unittest.TestCase):
    def test_off_drops_the_property(self):
        tmpl = schema.load_schema("leader-answer-plan-gate-s3")
        vals = {t: ["x"] for t in schema.schema_tokens(tmpl)}
        vals["{droppable_steps}"] = []
        plan = schema.fill_enums(tmpl, vals)["properties"]["plan"]
        self.assertNotIn("drop", plan["properties"])
        self.assertNotIn("drop", plan["required"])
        vals["{droppable_steps}"] = ["qa"]
        plan = schema.fill_enums(tmpl, vals)["properties"]["plan"]
        self.assertEqual(plan["properties"]["drop"]["items"]["enum"], ["qa"])

    def test_plan_rules(self):
        inp = {"plan_gate": {"templates": [{"name": "feature", "steps": ["design", "qa", "review-audit"]}],
                             "stage_select": {"templates": [{"name": "feature", "dropped": [],
                                                             "droppable": ["qa"]}]}},
               "counters": {"catalog_adds": 0, "catalog_adds_max": 3}}
        ok = {"template": "feature", "adjust": [], "models": [], "drop": ["qa"]}
        self.assertEqual(leader._plan_rules(ok, inp), [])
        bad = leader._plan_rules(dict(ok, drop=["review-audit", "qa", "qa"]), inp)
        self.assertEqual([c for c, _ in bad], [codes.LeaderFormatReason.ADJUST_INVALID.value] * 2)

    def test_task_text(self):
        off = instructions.leader_task_text("plan-gate", 3)
        on = instructions.leader_task_text("plan-gate", 3, (stages.SWITCH,))
        self.assertIn("The template's steps are fixed; you cannot remove one.", off)
        self.assertNotIn("plan.drop", off)
        self.assertIn("`plan.drop`", on)
        self.assertIn("`plan_gate.stage_select`", on)


class PlanGate(unittest.TestCase):
    """The plan gate's leader input, schema and task text: off (stage_select None) the ones of before; on the offer,
    schema-valid, the drop sentence and `plan.drop` offered."""

    def setUp(self):
        import tests.test_leader_stage3 as L3

        class Case(L3.Stage3Case):
            def runTest(self):
                pass
        self.L3, self.case = L3, Case()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.w = L3.plan_world(self.case.tmp, type="feature")

    def instruction(self, req):
        inp, al = self.case.build(req)
        return inp, leader._instruction(req, al, "/in", ["issue.md"], [], 1, 0, [])

    def test_off(self):
        inp, text = self.instruction(self.L3.plan_request(self.w))
        self.assertNotIn("stage_select", inp["plan_gate"])
        self.assertIn("The template's steps are fixed; you cannot remove one.", text)
        self.assertEqual(leader._answer_ids(self.L3.plan_request(self.w), inp)["droppable_steps"], [])

    def test_on(self):
        offer = {"templates": [{"name": "feature", "dropped": [{"step": "design", "rules": ["design-small"],
                                                                "why": "small"}], "droppable": ["qa"]}]}
        req = self.L3.plan_request(self.w, stage_select=offer)
        inp, text = self.instruction(req)
        schema.validate(inp, "leader-input")
        self.assertEqual(inp["plan_gate"]["stage_select"], offer)
        self.assertNotIn("The template's steps are fixed; you cannot remove one.", text)
        self.assertIn("`plan.drop`", text)
        self.assertEqual(leader._answer_ids(req, inp)["droppable_steps"], ["qa"])


class ReplayVariant(PlanGate):
    """replay_variants `stage-select-plan`: a recorded plan-gate session (switch off) turned into what the engine with
    the switch gives — the input's offer, the task text's sentence, the answer schema's `plan.drop`."""

    def test_the_variant_is_the_engine_with_the_switch_on(self):
        import os
        import tempfile
        from gxengine import replay_variants as V
        req = self.L3.plan_request(self.w)
        inp, text = self.instruction(req)
        with tempfile.TemporaryDirectory() as d:
            in_dir = os.path.join(d, "in")
            os.makedirs(in_dir)
            with open(os.path.join(in_dir, V.LEADER_INPUT), "w", encoding="utf-8") as f:
                json.dump(inp, f)
            brief, _ = V.NAMED[V.STAGE_SELECT_PLAN]({"instruction": text}, in_dir)
            with open(os.path.join(in_dir, V.LEADER_INPUT), encoding="utf-8") as f:
                got = json.load(f)
            offer = V.stage_select_offer(inp["plan_gate"])
            on_inp, on_text = self.instruction(self.L3.plan_request(self.w, stage_select=offer))
            self.assertEqual(got, on_inp)
            self.assertEqual(list(got["plan_gate"]), list(on_inp["plan_gate"]), "the engine's key order")
            self.assertEqual(brief["instruction"], on_text)
            with self.assertRaises(V.VariantError):                       # recorded with the switch already
                V.NAMED[V.STAGE_SELECT_PLAN]({"instruction": on_text}, in_dir)
        al = self.case.build(req)[1]
        ids_off = leader._answer_ids(req, inp)
        ids_on = leader._answer_ids(self.L3.plan_request(self.w, stage_select=offer), on_inp)
        off_schema = leader.render_answer_schema("plan-gate", al, ids_off, stage=3)
        on_schema = leader.render_answer_schema("plan-gate", al, ids_on, stage=3)
        self.assertEqual(V.with_drop(off_schema, V.droppable_of(on_inp)), on_schema)
        self.assertIn(V.STAGE_SELECT_PLAN, V.REBUILT)
        self.assertIn(V.STAGE_SELECT_PLAN, V.NEEDS_DROP)

    def test_not_applicable(self):
        import os
        import tempfile
        from gxengine import replay_variants as V
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(V.VariantError):
                V.stage_select_plan({"instruction": "x"}, d)                         # no input
            with open(os.path.join(d, V.LEADER_INPUT), "w", encoding="utf-8") as f:
                json.dump({"stage": 3, "plan_gate": None, "done_gate": {}}, f)
            with self.assertRaises(V.VariantError):
                V.stage_select_plan({"instruction": "x"}, d)                         # not a plan gate


class Run(S.Stage3):
    templates = {"feature": feature_steps()}
    features = None

    def setUp(self):
        self.cfg = S.config(**({"features": self.features} if self.features is not None else {}))
        super().setUp()

    def go(self, ld=None, **actions):
        acts = {"review_design": [{"structured": S.result()}], "qa": [{"structured": S.result()}]}
        acts.update(actions)
        ld = ld or self.leader()
        rc = self.run3(ld, session=self.sess(**acts), acparse=acparse)
        self.assertEqual(rc, driver.EXIT_OK, self.w.out.getvalue())
        return ld


class Off(Run):
    def test_every_step_runs(self):
        for feats, is_built in ((None, True), (ON, False)):
            with self.subTest(features=feats, built=is_built):
                self.cfg = S.config(**({"features": feats} if feats else {}))
                self.tearDown()
                super(Run, self).setUp()
                with built(is_built):
                    ld = self.go()
                st = self.state()
                self.assertNotIn("stage_select", st)
                self.assertEqual({s["id"]: s["status"] for s in st["steps"] if s["status"] != "done"}, {})
                req = next(c["request"] for c in ld.calls if c["situation"] == "plan-gate")
                self.assertIsNone(getattr(req, "stage_select", None))


class On(Run):
    features = ON

    def test_small_feature(self):
        """size small: design (design-small) and review-design (review-design-size) are skipped; qa stays (no
        surfaces — unknown keeps it); the leader saw the offer; the work log says why. 1.2.0 FR1: on with what it
        requires (role-text-v2), the plan has design-format after design, and it follows design out."""
        with built():
            ld = self.go()
        st = self.state()
        sk = {s["id"]: (s["reason"], s["detail"]) for s in st["steps"] if s["status"] == "skipped"}
        self.assertEqual(set(sk), {"design", "design-format", "review-design"})
        self.assertEqual(sk["design"], (codes.STAGE_SELECT_SKIP_REASON, "rule: design-small"))
        self.assertEqual(sk["design-format"], (codes.STAGE_SELECT_SKIP_REASON, "rule: follows"))
        self.assertEqual(self.sstep("qa")["status"], "done")
        sel = st["stage_select"]
        self.assertEqual([(d["step"], d["by"]) for d in sel["dropped"]], [("design", stages.BY_ENGINE),
                                                                         ("review-design", stages.BY_ENGINE),
                                                                         ("design-format", stages.BY_ENGINE)])
        self.assertEqual(sel["analysis"]["size"], "small")
        req = next(c["request"] for c in ld.calls if c["situation"] == "plan-gate")
        offer = {t["name"]: t for t in req.stage_select["templates"]}["feature"]
        self.assertEqual([d["step"] for d in offer["dropped"]], ["design", "review-design"])
        self.assertEqual(offer["droppable"], ["qa"])
        lines = prbody._stage_select_lines(sel)
        self.assertIn("- `design` 뺌 — 엔진 규칙 `design-small`", "\n".join(lines))
        events = [l for l in self.log("status") if l.get("code") == codes.STAGE_SELECT_SKIP_REASON]
        self.assertEqual([e["step"] for e in events], ["design", "review-design", "design-format"])

    def plan_drop(self, *ids):
        p = S.plan_ok()
        p["extra"]["plan"]["drop"] = list(ids)
        return self.leader({"plan-gate": [p]})

    def test_leader_drop_put_back_by_a_screen_change(self):
        with built():
            self.go(self.plan_drop("qa"),
                    implement=[{"write": {"src/settings_screen.dart": "x\n"}, "commit": "feat: q",
                                "structured": S.result()}])
        sel = self.state()["stage_select"]
        self.assertIn({"step": "qa", "by": stages.BY_LEADER, "rules": [], "why": ""}, sel["dropped"])
        self.assertEqual([(p["step"], p["rules"], p["behind"]) for p in sel["put_back"]],
                         [("qa", ["qa-surfaces"], False)])
        self.assertEqual(self.sstep("qa")["status"], "done")
        self.assertEqual(self.sstep("review-design")["status"], "skipped")

    def test_leader_drop_stands(self):
        with built():
            self.go(self.plan_drop("qa"))
        self.assertEqual(self.sstep("qa")["status"], "skipped")
        self.assertEqual(self.state()["stage_select"]["put_back"], [])


if __name__ == "__main__":
    unittest.main()
