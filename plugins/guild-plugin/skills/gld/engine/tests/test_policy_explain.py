"""1.2.0 A4: policy.allowance.explain — the instruction sentences about the test-change allowance come from the table
(data/policy/allowance.json `explain`), and a task, frame or role file holds {{allowance:<rule>}} where the sentence
stood by hand.

  Golden      every file that held such a sentence, filled, is the file of before byte for byte
              (tests/fixtures/explain/before — copies taken from the tree before A4)
  Tokens      every token names a rule of the table, every rule is used, no token reaches an instruction
  Values      the placeholders follow the table (and policy.judgment for the done gate's answers)
  On          with allow-test-change in effect (ctx switches) each rule reads as its `on` row makes it, and the
              instruction builders, the driver and the leader pass the switch
  Replay      replay_variants `allow-test-change-text`: a recorded session's instruction as the engine writes it with
              the switch, for the sessions whose input the switch leaves alone
"""

import copy
import os
import re
import unittest

from gxengine import codes, instructions
from gxengine.policy import allowance as A
from tests.helpers.switches import pinned

HERE = os.path.dirname(os.path.abspath(__file__))
BEFORE = os.path.join(HERE, "fixtures", "explain", "before")
TEXT_DIRS = ("tasks", "frames", "roles")


def _before_files():
    out = []
    for d, _, fs in os.walk(BEFORE):
        out += [os.path.relpath(os.path.join(d, f), BEFORE) for f in fs if f.endswith(".md")]
    return sorted(out)


def _data_md():
    out = []
    for top in TEXT_DIRS:
        for d, _, fs in os.walk(os.path.join(instructions.DATA_DIR, top)):
            out += [os.path.relpath(os.path.join(d, f), instructions.DATA_DIR) for f in fs if f.endswith(".md")]
    return sorted(out)


class Golden(unittest.TestCase):
    def test_filled_files_are_the_files_of_before(self):
        files = _before_files()
        self.assertEqual(len(files), 19)              # 1.2.0 C1: + the five files of the ③-c ownership sentences;
                                                      # D1: + tasks/needs-leader.md (its not-reproduced place)
        for rel in files:
            with self.subTest(file=rel):
                with open(os.path.join(BEFORE, rel), encoding="utf-8") as f:
                    want = f.read()
                raw = instructions._read_data(rel)
                self.assertIn("{{allowance:", raw)
                self.assertEqual(instructions._read_text(rel), want)

    def test_the_readers_give_the_filled_text(self):
        """The instruction builders read through _read_text: a leader task, a stage-4 task, a frame, a role body."""
        nl = instructions.leader_task_text(codes.StopReason.BLOCKED.value, 4)
        self.assertIn("`allow_test_changes` (only when your schema has it)", nl)
        dg = instructions.leader_task_text(codes.StopReason.DONE_GATE.value, 4)
        self.assertIn("At the done gate use it only with `rerun`, and only when one basis holds", dg)
        pg = instructions.leader_task_text(codes.StopReason.PLAN_GATE.value, 4)
        self.assertIn("Use it only with `rerun` / `replan` / `plan` and only when one basis holds", pg)
        self.assertIn("**Test-change allowances** (stage 4, 1.1.5).", instructions.task_text("review-tests", 4))
        self.assertIn("is always a blocker. It is judged", instructions.frame("review", "tester", "judge", 4))
        self.assertIn("is always a blocker, whatever its apparent consequence",
                      instructions.default_role_file("auditor"))


class Tokens(unittest.TestCase):
    def test_every_token_names_a_rule_and_every_rule_is_used(self):
        rules = {r for r, row in A.table()["explain"]["rules"].items() if not row.get("section")}
        used = set()
        for rel in _data_md():
            raw = instructions._read_data(rel)
            names = A.EXPLAIN_TOKEN.findall(raw)
            self.assertEqual(raw.count("{{allowance:"), len(names), rel)       # no malformed token
            used.update(names)
        self.assertEqual(used - rules, set())
        self.assertEqual(rules - used, set())

    def test_no_token_reaches_an_instruction(self):
        texts = [instructions.default_role_file(r) for r in instructions.PLUGIN_ROLES]
        for stage in (3, 4):
            for situation in codes.leader_answer_schemas(stage):
                try:
                    texts.append(instructions.leader_task_text(situation, stage))
                except ValueError:
                    pass
            for kind, role, cls in (("work", "developer", "work"), ("review", "tester", "judge"),
                                    ("judge", "tester", "judge")):
                texts.append(instructions.frame(kind, role, cls, stage))
            for rel in _data_md():
                parts = rel.split("/")
                if parts[0] == "tasks" and len(parts) in (2, 3) and parts[-1] != "README.md":
                    texts.append(instructions.task_text(parts[-1][:-3], stage))
        self.assertTrue(texts)
        for t in texts:
            self.assertNotIn("{{allowance:", t)

    def test_unknown_rule_fails_closed(self):
        with self.assertRaises(ValueError):
            A.explain("leader.no-such-rule")
        with self.assertRaises(ValueError):
            A.expand("x {{allowance:leader.no-such-rule}} y")
        self.assertEqual(A.expand("no token here"), "no token here")

    def test_templates_have_only_known_placeholders(self):
        names = set(A.explain_values())
        for rid, row in A.table()["explain"]["rules"].items():
            with self.subTest(rule=rid):
                self.assertEqual(set(re.findall(r"\{([a-z_]+)\}", row["off"])) - names, set())
                self.assertEqual(row["off"].count("{"), row["off"].count("}"))


class Values(unittest.TestCase):
    def setUp(self):
        self.saved = A._TABLE[:]
        A.table()

    def tearDown(self):
        A._TABLE[:] = self.saved

    def _with(self, change):
        t = copy.deepcopy(A.table())
        change(t)
        A._TABLE[:] = [t]

    def test_the_values_of_today(self):
        self.assertEqual(A.explain_values(), {"leader_answers": "`rerun` / `replan` / `plan`",
                                              "done_gate_answers": "`rerun`",
                                              "before_developer": "`issue-requires`", "from_stage": "4"})

    def test_the_leader_answers_follow_the_table(self):
        self._with(lambda t: t["seats"]["leader"].__setitem__("answers", ["rerun", "plan"]))
        self.assertIn("Use it only with `rerun` / `plan` and", A.explain("leader.grant"))
        self.assertIn("At the done gate use it only with `rerun`, and", A.explain("leader.grant-done-gate"))

    def test_the_done_gate_share_is_policy_judgment_s(self):
        """approve / rerun / escalate at the done gate (policy.judgment) ∩ the allowance's answers = rerun."""
        self._with(lambda t: t["seats"]["leader"].__setitem__("answers", ["plan", "replan"]))
        self.assertIn("At the done gate use it only with , and", A.explain("leader.grant-done-gate"))

    def test_the_first_stage_and_the_early_bases_follow_the_table(self):
        def change(t):
            t["from_stage"] = 5
            t["seats"]["leader"]["before_developer"]["plan-gate"] = ["moved", "issue-requires"]
        self._with(change)
        self.assertTrue(A.explain("review.allowances-tests").startswith("**Test-change allowances** (stage 5, 1.1.5)."))
        self.assertIn("offers `moved` / `issue-requires` only", A.explain("leader.grant"))


ON = {"switches": (A.TEST_CHANGE,)}
SW = (A.TEST_CHANGE,)


C1_RULES = {"work.reproduce-files", "work.reproduce-own", "work.net-frozen", "work.safety-net-files",
            "leader.owned-tests", "leader.other-role-file"}
"""1.2.0 C1: the ③-c ownership sentences — their `on` rows are allow-foreign-file's."""
FOREIGN = "allow-foreign-file"
ON_FOREIGN = {"switches": (FOREIGN,)}
D1_RULES = {"leader.risk-high", "leader.prerequisite-open", "leader.prerequisite-open-s4", "leader.bug-without-repro",
            "leader.not-reproduced"}
"""1.2.0 D1: the ③-d sentences of the leader's plan gate and on-fail-exceeded — their `on` rows are risk-to-leader's."""
RISK = "risk-to-leader"
P5_RULES = {"analyze.prerequisite-numbers"}
"""1.5.7 P5: the stage-4 analysis's numbers after `prerequisite: open` — its `on` row is prerequisite-wait's, off nothing
(tests/test_prerequisite_wait.SwitchOff)."""
ON_RISK = {"switches": (RISK,)}
BUG_ROUTE = "bug-route"
P7_RULES = {"leader.bug-route"}
"""1.5.7 D2 P7: the plan gate's sentence of a bug offered a row without repro-red — its `on` row is bug-route's
(an empty `off`: the text of before)."""
ADDITIVE = "additive-schema"
P1B_RULES = {"leader.additive-schema", "analyze.additive-schema"}
"""1.5.7 D2 P1b: the stage-4 plan gate's and analyze's sentences of a schema change that only adds — their `on` rows
are additive-schema's (an empty `off`)."""


class On(unittest.TestCase):
    def test_every_rule_reads_otherwise_with_its_switch(self):
        rules = A.table()["explain"]["rules"]
        self.assertEqual({r for r, row in rules.items() if set(row.get("on") or ()) == {FOREIGN}}, C1_RULES)
        for rid in sorted(C1_RULES):
            with self.subTest(rule=rid):
                on = A.explain(rid, ON_FOREIGN)
                self.assertNotEqual(on, A.explain(rid))
                self.assertIn(FOREIGN, on)
                self.assertNotIn("{", on)
                self.assertEqual(A.explain(rid, ON), A.explain(rid), "allow-test-change leaves it as it was")
                self.assertEqual(A.explain(rid, {"switches": (A.TEST_CHANGE, FOREIGN)}), on)
        for rid in sorted(set(rules) - C1_RULES - D1_RULES - P5_RULES - P2_RULES - P7_RULES - P1B_RULES):
            if A.TEST_CHANGE not in rules[rid].get("on", {}):    # 1.2.0 B2: a section of another switch
                self.assertTrue(rules[rid].get("section"), rid)
                continue
            with self.subTest(rule=rid):
                self.assertEqual(A.explain(rid, ON_FOREIGN), A.explain(rid), "allow-foreign-file leaves it as it was")
                on = A.explain(rid, ON)
                self.assertNotEqual(on, A.explain(rid))
                self.assertIn("allow-test-change", on)
                self.assertNotIn("{", on.replace("`{", ""))

    def test_the_foreign_file_texts(self):
        """What allow-foreign-file moves (plan-e-3 §2.2 ③-c): another step's file may change, declared as
        other-role-file, judged at the done gate; what a safety-net test asserts still goes to the leader."""
        fix = A.explain("work.reproduce-files", ON_FOREIGN)
        self.assertNotIn("Never change, move or delete a file the reproduce step wrote", fix)
        self.assertIn("declare it in `exceptions` (kind `other-role-file`", fix)
        self.assertIn("If the test itself is wrong, return `status: blocked`", fix)
        net = A.explain("work.safety-net-files", ON_FOREIGN)
        self.assertIn("A change of what a safety-net test asserts stays `status: blocked`", net)
        self.assertTrue(A.explain("leader.other-role-file", ON_FOREIGN).startswith(
            "\n\n**Another step's file** (`allow-foreign-file`)\n\n"))
        self.assertEqual(A.explain("leader.other-role-file"), "")

    def test_the_foreign_file_builders(self):
        """The stage-3/4 texts the switch reaches: fix / transform / reproduce / safety-net tasks, the needs-leader
        and done-gate leader tasks."""
        sw = (FOREIGN,)
        for sid, rule in (("fix", "work.reproduce-files"), ("transform", "work.safety-net-files"),
                          ("reproduce", "work.reproduce-own"), ("safety-net", "work.net-frozen")):
            for stage in (3, 4):
                with self.subTest(step=sid, stage=stage):
                    self.assertIn(A.explain(rule, ON_FOREIGN), instructions.task_text(sid, stage, sw))
                    self.assertIn(A.explain(rule), instructions.task_text(sid, stage))
        for stage in (3, 4):
            nl = instructions.leader_task_text(codes.StopReason.BLOCKED.value, stage, sw)
            self.assertIn(A.explain("leader.owned-tests", ON_FOREIGN), nl)
            dg = instructions.leader_task_text(codes.StopReason.DONE_GATE.value, stage, sw)
            self.assertIn("**Another step's file** (`allow-foreign-file`)", dg)
            self.assertNotIn("Another step's file", instructions.leader_task_text(codes.StopReason.DONE_GATE.value,
                                                                                  stage))

    def test_the_leader_s_switches(self):
        """leader._rule_switches: allow-test-change and / or allow-foreign-file in effect (stage 3+, with disclosure)."""
        import types
        from gxengine import leader
        from tests import s3_world as S
        for stage, feats, want in ((4, {"disclosure": True, FOREIGN: True}, (FOREIGN,)),
                                   (3, {"disclosure": True, FOREIGN: True, "allow-test-change": True},
                                    (A.TEST_CHANGE, FOREIGN)),
                                   (2, {"disclosure": True, FOREIGN: True}, ()), (4, {FOREIGN: True}, ()),
                                   (4, {}, ())):
            with self.subTest(stage=stage, features=feats):
                r = types.SimpleNamespace(stage=stage, config=S.config(features=pinned(feats)))  # 1.2.0 K1: rest off
                self.assertEqual(leader._rule_switches(r), want)

    def test_no_switch_or_another_switch_is_the_text_of_before(self):
        for ctx in (None, {}, {"switches": ()}, {"switches": ("allow-foreign-file",)}):
            self.assertEqual(A.explain("leader.grant", ctx), A.explain("leader.grant"))

    def test_the_new_values(self):
        """What the switch moves (plan-e-3 §2.2 ③-a): deleting a base test file is declared, not escalated; a
        tests-only plan needs no allow_test_changes; stage 3 keeps the frozen templates; a declared change with a
        basis is no blocker for a reviewer; a focus directive still is."""
        grant = A.explain("leader.grant", ON)
        self.assertNotIn("No allowance covers deleting a whole base test file", grant)
        self.assertIn("(`test-deleted`, `assertion-decrease`, `skip-added`, `test-modified`)", grant)
        self.assertIn("so `plan` it without `allow_test_changes`", A.explain("leader.tests-only", ON))
        self.assertIn("the engine keeps the templates that freeze the base tests",
                      A.explain("leader.tests-only-frozen", ON))
        self.assertIn("one without a basis is a human's: `escalate`", A.explain("leader.other-deletion", ON))
        self.assertIn("a focus directive always is", A.explain("review.weakening", ON))
        self.assertIn("a focus directive always is", A.explain("review.allowances-tests", ON))

    def test_an_on_row_whose_off_text_moved_fails_closed(self):
        saved = A._TABLE[:]
        try:
            t = copy.deepcopy(A.table())
            t["explain"]["rules"]["leader.move"]["on"][A.TEST_CHANGE] = {"edits": [["no such words", "x"]]}
            A._TABLE[:] = [t]
            with self.assertRaises(ValueError):
                A.explain("leader.move", ON)
            self.assertTrue(A.explain("leader.move"))
        finally:
            A._TABLE[:] = saved

    def test_two_switches_apply_in_the_rule_s_order(self):
        """1.2.0 B2: every switch in effect with an on-row applies — in the order of the rule's `on` rows, whatever the
        order of ctx["switches"]; each switch fills its own <switch>_kinds."""
        saved = A._TABLE[:]
        try:
            t = copy.deepcopy(A.table())
            row = t["explain"]["rules"]["leader.other-deletion"]
            row["on"]["allow-config-change"] = {"edits": [["a human's:", "a human's (config):"]],
                                                "append": " C {allow_config_change_kinds}"}
            A._TABLE[:] = [t]
            one = A.explain("leader.other-deletion", ON)
            both = A.explain("leader.other-deletion", {"switches": ("allow-config-change", A.TEST_CHANGE)})
            self.assertEqual(both, one.replace("a human's:", "a human's (config):")
                             + " C `golden-change`, `ci-change`, `config-change`")
            self.assertEqual(A.explain("leader.other-deletion", {"switches": (A.TEST_CHANGE, "allow-config-change")}),
                             both)
        finally:
            A._TABLE[:] = saved

    def test_the_builders_pass_the_switches(self):
        nl = instructions.leader_task_text(codes.StopReason.BLOCKED.value, 4, SW)
        self.assertIn(A.explain("leader.transform-blocked", ON), nl)
        self.assertIn(A.explain("leader.grant", ON), nl)
        pg3 = instructions.leader_task_text(codes.StopReason.PLAN_GATE.value, 3, SW)
        self.assertIn(A.explain("leader.tests-only-frozen", ON), pg3)
        pg4 = instructions.leader_task_text(codes.StopReason.PLAN_GATE.value, 4, SW)
        self.assertIn(A.explain("leader.tests-only", ON), pg4)
        dg = instructions.build_leader_instruction(codes.StopReason.DONE_GATE.value, {"issue": 1}, 4, switches=SW)
        self.assertIn(A.explain("leader.grant-done-gate", ON), dg)
        self.assertNotIn(A.explain("leader.grant-done-gate"), dg)
        step = {"id": "review-tests", "kind": "role", "checks": ["test-quality"]}
        fields = {"issue": 1, "attempt": 1, "role": "tester", "role_class": "judge", "checks": ["test-quality"]}
        rv = instructions.build_instruction(step, fields, stage=4, switches=SW)
        self.assertIn(A.explain("review.allowances-tests", ON), rv)
        self.assertIn(A.explain("review.weakening", ON), rv)
        self.assertEqual(instructions.build_instruction(step, fields, stage=4),
                         rv.replace(A.explain("review.allowances-tests", ON), A.explain("review.allowances-tests"))
                         .replace(A.explain("review.weakening", ON), A.explain("review.weakening")))
        self.assertIn(A.explain("review.auditor-allowances", ON), instructions.default_role_file("auditor", SW))
        self.assertIn(A.explain("work.allowed-files", ON), instructions.frame("work", "developer", "work", 4, SW))

    def test_the_driver_s_switches(self):
        """driver._rule_switches: allow-test-change in effect (stage 3+, with disclosure) → the switch for every role
        and a plugin role's default body; else () (the texts of before)."""
        import types
        from gxengine import driver
        from tests import s3_world as S
        for stage, feats, want in ((4, {"disclosure": True, "allow-test-change": True}, SW),
                                   (3, {"disclosure": True, "allow-test-change": True}, SW),
                                   (4, {"allow-test-change": True}, ()), (4, {}, ())):
            with self.subTest(stage=stage, features=feats):
                env = types.SimpleNamespace(stage=stage, config=S.config(features=pinned(feats)))  # 1.2.0 K1
                self.assertEqual(driver._rule_switches(env), want)
        for stage, want in ((4, (A.TEST_CHANGE, FOREIGN)), (3, (A.TEST_CHANGE, FOREIGN)), (2, ())):
            with self.subTest(stage=stage, settings="default"):          # 1.2.0 K1: on by default
                self.assertEqual(driver._rule_switches(types.SimpleNamespace(stage=stage, config=S.config())), want)


P2_RULES = {"leader.human-deferral",     # 1.5.7 A P2: plan-notes-to-done-gate's sentence (test_plan_notes_to_done_gate)
            "leader.human-approval"}     # 1.5.8 A: done-approval-reuse's sentence (test_done_approval_reuse)


class TestsOnlyBug(unittest.TestCase):
    """1.5.7 D2 P7: the sentence is there only with bug-route; no other switch writes it."""

    def test_only_its_switch(self):
        rules = A.table()["explain"]["rules"]
        self.assertEqual({r for r, row in rules.items() if set(row.get("on") or ()) == {BUG_ROUTE}}, P7_RULES)
        for rid in sorted(P7_RULES):
            self.assertEqual(A.explain(rid), "")
            on = A.explain(rid, {"switches": (BUG_ROUTE,)})
            self.assertIn("features.bug-route", on)
            self.assertIn("`changes: tests-only` the `refactor` row", on)
            self.assertIn("`docs-only` / `config-only` the `feature` row", on)
            for other in (ON, ON_FOREIGN, ON_RISK):
                self.assertEqual(A.explain(rid, other), "")
        for rid in sorted(set(rules) - P7_RULES):
            self.assertEqual(A.explain(rid, {"switches": (BUG_ROUTE,)}), A.explain(rid))


class AdditiveSchema(unittest.TestCase):
    """1.5.7 D2 P1b: the two sentences are there only with additive-schema; no other switch writes them."""

    def test_only_its_switch(self):
        rules = A.table()["explain"]["rules"]
        self.assertEqual({r for r, row in rules.items() if set(row.get("on") or ()) == {ADDITIVE}}, P1B_RULES)
        for rid in sorted(P1B_RULES):
            self.assertEqual(A.explain(rid), "")
            on = A.explain(rid, {"switches": (ADDITIVE,)})
            self.assertIn("features.additive-schema", on)
            self.assertIn("## Schema change" if rid.startswith("analyze.") else "plan_gate.additive_schema", on)
            for other in (ON, ON_FOREIGN, ON_RISK, {"switches": (BUG_ROUTE,)}):
                self.assertEqual(A.explain(rid, other), "")
        for rid in sorted(set(rules) - P1B_RULES):
            self.assertEqual(A.explain(rid, {"switches": (ADDITIVE,)}), A.explain(rid))


class RiskToLeader(unittest.TestCase):
    """1.2.0 D1 (plan-e-3 §2.2 ③-d): with risk-to-leader the plan gate keeps `plan` for a risk of no level-3 kind,
    an open prerequisite, a split proposal and a bug Issue offered no repro-red template; a not-reproduced repro-red
    run goes to the leader. Its sentences say so; every other switch reads the text of before."""

    def test_every_rule_reads_otherwise_with_its_switch_only(self):
        rules = A.table()["explain"]["rules"]
        self.assertEqual({r for r, row in rules.items() if RISK in (row.get("on") or ())}, D1_RULES)
        # 1.5.7 A: leader.risk-high also carries the plan-decision-reuse sentence (test_plan_decision_reuse) — every
        # other D1 rule reads risk-to-leader only
        self.assertEqual({r: sorted(set(rules[r]["on"]) - {RISK}) for r in D1_RULES if set(rules[r]["on"]) != {RISK}},
                         {"leader.risk-high": ["plan-decision-reuse"]})
        for rid in sorted(D1_RULES):
            with self.subTest(rule=rid):
                on = A.explain(rid, ON_RISK)
                self.assertNotEqual(on, A.explain(rid))
                self.assertIn(RISK, on)
                self.assertNotIn("{", on)
                for other in (ON, ON_FOREIGN, {"switches": ("allow-config-change",)}):
                    self.assertEqual(A.explain(rid, other), A.explain(rid))
                self.assertEqual(A.explain(rid, {"switches": (A.TEST_CHANGE, FOREIGN, RISK)}), on)
        for rid in sorted(set(rules) - D1_RULES):
            with self.subTest(rule=rid):
                self.assertEqual(A.explain(rid, ON_RISK), A.explain(rid), "risk-to-leader leaves it as it was")

    def test_the_texts(self):
        """What moves and what stays a human's (the four level-3 kinds, no risk_kinds, leaving a requirement out,
        concluding a bug is already fixed)."""
        risk = A.explain("leader.risk-high", ON_RISK)
        self.assertNotIn("any other `risk: high` goes to a human before calling you", risk)
        self.assertIn("those four, and a `risk: high` without `risk_kinds`, still go to a human", risk)
        self.assertIn("escalate with `needs-human-decision`", risk)
        pre = A.explain("leader.prerequisite-open", ON_RISK)
        self.assertNotIn("The engine already removes `plan`", pre)
        self.assertIn("Leaving a requirement out needs a follow-up Issue", pre)
        self.assertIn("the engine leaves `plan`", A.explain("leader.prerequisite-open-s4", ON_RISK))
        bug = A.explain("leader.bug-without-repro", ON_RISK)
        self.assertNotIn("is refused by the engine and handed to a human", bug)
        self.assertNotIn("names `bug-without-repro-red`", bug)
        self.assertIn("`fix-without-repro`", bug)
        self.assertIn("If you believe the bug is already fixed, or the Issue's premise is wrong, that is a human's "
                      "decision", bug)
        self.assertEqual(A.explain("leader.not-reproduced"), "")
        nr = A.explain("leader.not-reproduced", ON_RISK)
        self.assertTrue(nr.startswith("\n- `failure-summary.md` ends with a **Not reproduced** section"))
        self.assertIn("You may not conclude that the bug is already fixed", nr)

    def test_the_builders(self):
        sw = (RISK,)
        SR = codes.StopReason
        for stage in (3, 4):
            with self.subTest(stage=stage):
                pg = instructions.leader_task_text(SR.PLAN_GATE.value, stage, sw)
                rules = ["leader.risk-high", "leader.prerequisite-open"] + (
                    ["leader.prerequisite-open-s4", "leader.bug-without-repro"] if stage >= 4 else [])
                for rid in rules:
                    self.assertIn(A.explain(rid, ON_RISK), pg)
                    self.assertIn(A.explain(rid), instructions.leader_task_text(SR.PLAN_GATE.value, stage))
                of = instructions.leader_task_text(SR.ON_FAIL_EXCEEDED.value, stage, sw)
                self.assertIn(A.explain("leader.not-reproduced", ON_RISK), of)
                self.assertNotIn("Not reproduced", instructions.leader_task_text(SR.ON_FAIL_EXCEEDED.value, stage))
                self.assertNotIn("Not reproduced", instructions.leader_task_text(SR.BLOCKED.value, stage, sw))

    def test_the_leader_s_switches(self):
        """leader._rule_switches: risk-to-leader in effect (stage 3+, with disclosure)."""
        import types
        from gxengine import leader
        from tests import s3_world as S
        for stage, feats, want in ((4, {"disclosure": True, RISK: True}, (RISK,)),
                                   (3, {"disclosure": True, RISK: True, FOREIGN: True}, (FOREIGN, RISK)),
                                   (2, {"disclosure": True, RISK: True}, ()), (4, {RISK: True}, ())):
            with self.subTest(stage=stage, features=feats):
                r = types.SimpleNamespace(stage=stage, config=S.config(features=pinned(feats)))  # 1.2.0 K1: rest off
                self.assertEqual(leader._rule_switches(r), want)
        for stage, want in ((4, (A.TEST_CHANGE, FOREIGN, RISK)), (3, (A.TEST_CHANGE, FOREIGN, RISK)), (2, ())):
            with self.subTest(stage=stage, settings="default"):          # 1.2.0 K1: the three on by default
                self.assertEqual(leader._rule_switches(types.SimpleNamespace(stage=stage, config=S.config())), want)


class BelowFromStage(unittest.TestCase):
    """1.5.6 G5 (E23, v143-flowfix row 3): below the table's from_stage (stage 3) no allowance exists — driver
    _allow_test_changes refuses a person's `--allow-test-change`, the leader input offers no `allow_test_changes` — so
    no stage-3 leader sentence tells the leader to give one or to recommend a person's. Stage 4 and a call without a
    stage read the sentences of before."""

    RECOMMENDS = ("--allow-test-change <file>", "would allow (`--allow-test-change`)",
                  "the answer is `allow_test_changes`", "the human allows exactly those files")

    def _combos(self):
        names = list(A.RULE_SWITCHES) + [FOREIGN, RISK]
        return [()] + [(n,) for n in names] + [tuple(names)]

    def test_no_stage_3_sentence_counts_on_an_allowance(self):
        for rule in A.table()["explain"]["rules"]:
            for sw in self._combos():
                with self.subTest(rule=rule, switches=sw):
                    text = A.explain(rule, {"switches": sw, "stage": 3})
                    for bad in self.RECOMMENDS:
                        self.assertNotIn(bad, text)
                    self.assertEqual(A.explain(rule, {"switches": sw, "stage": 4}), A.explain(rule, {"switches": sw}))
                    self.assertNotIn("{from_stage}", text)

    def test_the_three_rules_say_so_in_stage_3(self):
        for rule in ("leader.transform-blocked", "leader.tests-only-frozen", "leader.move"):
            with self.subTest(rule=rule):
                before, now = A.explain(rule), A.explain(rule, {"stage": 3})
                self.assertTrue(any(b in before for b in self.RECOMMENDS), "the sentence of before recommended one")
                self.assertNotEqual(before, now)
                self.assertIn("exist from stage 4", now)
        self.assertTrue(A.explain("leader.transform-blocked", {"stage": 3}).startswith(
            "`transform` needs to change an existing test, golden or verification file. No one may allow that in "
            "this stage"))
        on = A.explain("leader.transform-blocked", {"stage": 3, "switches": SW})
        self.assertIn("For any other verification file (a golden, a test or CI configuration, a runner file), no one "
                      "may allow that in this stage", on)
        self.assertEqual(A.explain("leader.tests-only-frozen", {"stage": 3, "switches": SW}),
                         A.explain("leader.tests-only-frozen", ON), "the switch row already took the sentence out")

    def test_the_leader_texts_of_stage_3(self):
        sits = [codes.StopReason.BLOCKED.value, codes.StopReason.PLAN_GATE.value, codes.StopReason.DONE_GATE.value,
                codes.StopReason.ON_FAIL_EXCEEDED.value]
        for stage in (3, 4):
            for sw in ((), SW):
                for sit in sits:
                    with self.subTest(stage=stage, switches=sw, situation=sit):
                        text = instructions.leader_task_text(sit, stage, sw)
                        found = [b for b in self.RECOMMENDS if b in text]
                        if stage == 3:
                            self.assertEqual(found, [])
        self.assertIn(A.explain("leader.transform-blocked", {"stage": 3}),
                      instructions.leader_task_text(codes.StopReason.BLOCKED.value, 3))
        self.assertIn(A.explain("leader.transform-blocked"),
                      instructions.leader_task_text(codes.StopReason.BLOCKED.value, 4))
        self.assertIn(A.explain("leader.tests-only-frozen", {"stage": 3}),
                      instructions.leader_task_text(codes.StopReason.PLAN_GATE.value, 3))

    def test_a_stage_edit_twice_is_refused(self):
        with self.assertRaises(ValueError):
            A._below_text("a a", {"edits": [["a", "b"]]})
        self.assertEqual(A._below_text("x", {"edits": [["a", "b"]]}), "x")


class Replay(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def session(self, text, inp=None, **brief):
        import json
        import tempfile
        in_dir = os.path.join(tempfile.mkdtemp(dir=self._tmp.name), "in")
        os.makedirs(in_dir)
        if inp is not None:
            with open(os.path.join(in_dir, "leader-input.json"), "w", encoding="utf-8") as f:
                f.write(json.dumps(inp) + "\n")
        return dict(brief, instruction=text), in_dir

    def variant(self):
        from gxengine import replay_variants
        return replay_variants.get(replay_variants.ALLOW_TEST_CHANGE_TEXT)

    def test_a_leader_session_becomes_the_switch_on_instruction(self):
        SR = codes.StopReason
        for situation, stage, inp in ((SR.BLOCKED.value, 4, {"stage": 4}), (SR.ON_FAIL_EXCEEDED.value, 3, {"stage": 3}),
                                      (SR.PLAN_GATE.value, 4, {"stage": 4, "plan_gate": {"analysis": {
                                          "changes": "production"}}, "allowed": {"narrowed": []}})):
            with self.subTest(situation=situation, stage=stage):
                f = {"issue": 7, "step": "x", "attempt": 1}
                off = instructions.build_leader_instruction(situation, f, stage)
                on = instructions.build_leader_instruction(situation, f, stage, switches=SW)
                self.assertNotEqual(off, on)
                got, d = self.variant()(*self.session(off, inp))
                self.assertEqual(got["instruction"], on)

    def test_a_review_session_becomes_the_switch_on_instruction(self):
        step = {"id": "review-tests", "kind": "role", "checks": ["test-quality"]}
        fields = {"issue": 1, "attempt": 1, "role": "tester", "role_class": "judge", "checks": ["test-quality"]}
        off = instructions.build_instruction(step, fields, stage=4)
        on = instructions.build_instruction(step, fields, stage=4, switches=SW)
        got, _ = self.variant()(*self.session(off, kind="role", role_class="judge"))
        self.assertEqual(got["instruction"], on)

    def test_not_applicable(self):
        from gxengine import replay_variants
        SR = codes.StopReason
        f = {"issue": 7, "step": "x", "attempt": 1}
        blocked = instructions.build_leader_instruction(SR.BLOCKED.value, f, 4)
        plan = instructions.build_leader_instruction(SR.PLAN_GATE.value, f, 4)
        step = {"id": "review-tests", "kind": "role", "checks": ["test-quality"]}
        rv = {"issue": 1, "attempt": 1, "role": "tester", "role_class": "judge", "checks": ["test-quality"]}
        cases = [
            ("done gate", blocked, {"stage": 4, "done_gate": {}}, {}),
            ("tests-only plan gate", plan, {"stage": 4, "plan_gate": {"analysis": {"changes": "tests-only"}}}, {}),
            ("tests-only-frozen", plan, {"stage": 3, "plan_gate": {"analysis": {"changes": "production"}},
                                         "allowed": {"narrowed": [{"reason": "tests-only-frozen", "removed": []}]}}, {}),
            ("stage 2 leader", blocked, {"stage": 2}, {}),
            ("no sentence", "nothing of it", {"stage": 4}, {}),
            ("developer", instructions.build_instruction({"id": "implement", "kind": "role"}, {
                "issue": 1, "attempt": 1, "role": "developer", "role_class": "work"}, stage=4), None,
             {"kind": "role", "role_class": "work"}),
            ("stage 2 review", instructions.build_instruction(step, rv, stage=2), None,
             {"kind": "role", "role_class": "judge"}),
            ("review without sentence", "## Stage-3 result rules\nnothing", None, {"kind": "role", "role_class": "judge"}),
        ]
        for name, text, inp, brief in cases:
            with self.subTest(case=name), self.assertRaises(replay_variants.VariantError):
                self.variant()(*self.session(text, inp, **brief))

    def test_it_is_a_named_variant(self):
        from gxengine import replay_variants
        self.assertIn("allow-test-change-text", replay_variants.names())


if __name__ == "__main__":
    unittest.main()
