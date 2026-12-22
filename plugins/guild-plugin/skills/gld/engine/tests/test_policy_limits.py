"""1.2.0 L1: policy.limits gives today's caps — equivalence against the constants and the code that applies them.

  class        what is compared
  Constants    value(name, mode) = the constant each `was` names (defaults.*, both run modes for the budgets)
  OnFail       value("on-fail") = on_fail.max of every step of the plugin templates and catalog, rules.GATE_CATALOG
  Behaviour    the code that applies a cap answers on the two sides of value(): leader narrowing (plan / done
               rerun, defer), statemachine.grant_rerun, lifecycle.allowed_answers (soft-budget rerun),
               session.choose_resume, budget.check, defaults.total_attempts_max, catalog.evaluate_requests' limit
  Explain      the sentences: every cap's text fills, leader-calls is today's sentence of tasks/needs-leader.md, the
               used / left clause, fail-closed inputs
  Shapes       a `shapes` row is found most specific first; L3's soft-budget rows only tighten (≤ the flat value,
               < the absolute budget) and name their basis

No LLM, no network, no git.
"""

import copy
import glob
import inspect
import json
import os
import re
import unittest
from unittest import mock

from gxengine import budget, catalog, codes, defaults, leader, lifecycle, rules, session, statemachine
from gxengine.policy import limits as L

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODES = tuple(codes.RunMode.values())
SR = codes.StopReason
N = codes.NarrowReason
A = codes.LeaderAnswer
FEATURE = {"type": codes.AnalysisType.FEATURE.value, "split": False, "prerequisite_open": False,
           "risk": codes.Risk.LOW.value}


class Constants(unittest.TestCase):
    # 1.2.0 L2: the constants are gone (SingleSource); these are the values they had (each row's `was`)
    COUNTS = {
        "leader-calls": 5,
        "plan-gate-rerun": 2,
        "done-gate-rerun": 2,
        "catalog-adds": 3,
        "defer": 1,
        "followups": 5,
        "developer-resume": 2,
        "attempts-per-step": 4,
    }
    BUDGETS = {"soft-budget": defaults.SOFT_BUDGET_USD, "absolute-budget": defaults.ABSOLUTE_BUDGET_USD}

    def test_counts(self):
        for name, old in self.COUNTS.items():
            for mode in (None,) + MODES:
                with self.subTest(name=name, mode=mode):
                    self.assertEqual(L.value(name, mode), old)
                    self.assertIs(type(L.value(name, mode)), int)

    def test_lower_layers_read_the_same_rows(self):
        """defaults.cap — the read of the table for the modules below the policy layer — gives value() of every
        count cap, and refuses a budget or an unknown name."""
        for name in L.names():
            with self.subTest(name=name):
                if L.table()["limits"][name]["unit"] == L.COUNT:
                    self.assertEqual(defaults.cap(name), L.value(name))
                else:
                    with self.assertRaises(ValueError):
                        defaults.cap(name)
        with self.assertRaises(ValueError):
            defaults.cap("nope")
        self.assertEqual(os.path.realpath(defaults.LIMITS_FILE), os.path.realpath(L.TABLE_FILE))

    def test_budgets(self):
        for name, old in self.BUDGETS.items():
            self.assertEqual(set(old), set(MODES))
            for mode in MODES:
                with self.subTest(name=name, mode=mode):
                    self.assertEqual(L.value(name, mode), old[mode])
            with self.assertRaises(ValueError):
                L.value(name)                       # differs by mode: no mode, no value

    def test_every_cap_is_compared(self):
        rest = {"on-fail", "on-fail-rerun", "soft-budget-rerun"}          # OnFail / Behaviour
        self.assertEqual(set(L.names()), set(self.COUNTS) | set(self.BUDGETS) | rest)

    def test_rows(self):
        t = L.table()
        for name, row in t["limits"].items():
            with self.subTest(name=name):
                self.assertIn(row["unit"], (L.COUNT, L.USD))
                self.assertIn(row["counted"], t["counted_text"])
                self.assertIn(row["from_stage"], (1, 2, 3, 4))
                self.assertNotEqual("value" in row, "by_mode" in row)
                if "by_mode" in row:
                    self.assertEqual(set(row["by_mode"]), set(MODES))
                self.assertTrue(row["was"] and row["text"])
                if name != "soft-budget":
                    self.assertEqual(row.get("shapes", {}), {})      # L3: the soft budget's rows only

    def test_fail_closed(self):
        for bad in (("no-such-cap", None, None), ("leader-calls", "nobody", None),
                    ("leader-calls", None, {"size": "huge"}), ("leader-calls", None, {"template": "Bad Name"}),
                    ("leader-calls", None, {"kind": "bug"}), ("leader-calls", None, ["bug"])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                L.value(*bad)


class OnFail(unittest.TestCase):
    def _steps(self, x):
        if isinstance(x, dict):
            if isinstance(x.get("on_fail"), dict):
                yield x.get("id"), x["on_fail"]["max"]
            for v in x.values():
                yield from self._steps(v)
        elif isinstance(x, list):
            for v in x:
                yield from self._steps(v)

    def test_templates_and_catalog(self):
        files = sorted(glob.glob(os.path.join(ENGINE, "data", "templates", "*.json")))
        files.append(os.path.join(ENGINE, "data", "catalog.json"))
        seen = 0
        for f in files:
            with open(f, encoding="utf-8") as fh:
                for step, n in self._steps(json.load(fh)):
                    seen += 1
                    with self.subTest(file=os.path.basename(f), step=step):
                        self.assertEqual(n, L.value("on-fail"))
        self.assertGreater(seen, 60)

    def test_rule_gates(self):
        self.assertTrue(rules.GATE_CATALOG)
        for gate, d in rules.GATE_CATALOG.items():
            with self.subTest(gate=gate):
                self.assertEqual(d["max"], L.value("on-fail"))


class Behaviour(unittest.TestCase):
    """The code that applies a cap today, asked just below and at value()."""

    def _narrowed(self, situation, state, step=None):
        return leader._narrow_conditions(situation, state, None, codes.RunMode.ATTENDED.value, FEATURE, True,
                                         False, ["analyze"], step=step)

    def test_gate_reruns(self):
        for name, counter, situation, reason in (
                ("plan-gate-rerun", "plan_rerun", SR.PLAN_GATE.value, N.PLAN_RERUN_USED.value),
                ("done-gate-rerun", "done_rerun", SR.DONE_GATE.value, N.DONE_RERUN_USED.value)):
            n = L.value(name)
            for used in (n - 1, n):
                with self.subTest(name=name, used=used):
                    state = {"steps": [], "counters": {counter: used}}
                    self.assertEqual(reason in self._narrowed(situation, state), used >= n)

    def test_defer(self):
        self.assertEqual(L.value("defer"), 1)       # state keeps the deferred rows, not a count (leader._defer_used)
        self.assertFalse(leader._defer_used({}))
        self.assertTrue(leader._defer_used({"deferred_rows": ["R1"]}))

    def test_on_fail_rerun(self):
        state = {"steps": [{"id": "test", "status": "failed"}]}
        for _ in range(L.value("on-fail-rerun")):
            statemachine.grant_rerun(state, "test")
        with self.assertRaises(statemachine.StateError):
            statemachine.grant_rerun(state, "test")
        self.assertIn(N.ON_FAIL_RERUN_USED.value,
                      self._narrowed(SR.ON_FAIL_EXCEEDED.value, state, step="test"))

    def test_soft_budget_rerun(self):
        self.assertEqual(L.value("soft-budget-rerun"), 1)   # one answer in the log closes it (soft_budget_answered)
        for stage in (1, 2, 3):
            with self.subTest(stage=stage):
                state = {"steps": []}
                self.assertIn(A.RERUN.value, lifecycle.allowed_answers(SR.SOFT_BUDGET.value, state, stage, False))
                self.assertNotIn(A.RERUN.value, lifecycle.allowed_answers(SR.SOFT_BUDGET.value, state, stage, True))

    def test_developer_resume(self):
        n = L.value("developer-resume")
        for used in range(n + 2):
            with self.subTest(used=used):
                got = session.choose_resume("developer", {"session_id": "s1", "resume_count": used}, "sonnet",
                                            "sonnet")
                self.assertEqual(got, "s1" if used < n else None)

    def test_budgets(self):
        for mode in MODES:
            soft, absolute = L.value("soft-budget", mode), L.value("absolute-budget", mode)
            for cost, want in ((soft - 0.01, None), (soft, SR.SOFT_BUDGET.value),
                               (absolute - 0.01, SR.SOFT_BUDGET.value), (absolute, SR.ABSOLUTE_LIMIT.value)):
                with self.subTest(mode=mode, cost=cost):
                    self.assertEqual(budget.check({"totals": {"cost_usd": cost}}, mode), want)

    def test_attempts(self):
        for steps in (1, 7, 15):
            self.assertEqual(defaults.total_attempts_max(steps), steps * L.value("attempts-per-step"))
            state = {"totals": {"attempts": steps * L.value("attempts-per-step") - 1}}
            self.assertIsNone(statemachine.exceeded_limit(state, {"attempts": defaults.total_attempts_max(steps)}))
            state["totals"]["attempts"] += 1
            self.assertEqual(statemachine.exceeded_limit(state, {"attempts": defaults.total_attempts_max(steps)}),
                             "attempts")

    def test_leader_calls(self):
        state = {"totals": {"leader_calls": L.value("leader-calls")}}
        self.assertEqual(statemachine.exceeded_limit(state, {"leader_calls": L.value("leader-calls")}),
                         "leader_calls")

    def test_catalog_adds(self):
        self.assertIsNone(inspect.signature(catalog.evaluate_requests).parameters["limit"].default)
        self.assertIn('defaults.cap("catalog-adds")', inspect.getsource(catalog.evaluate_requests))


class SingleSource(unittest.TestCase):
    """target-design R9 `test_policy_values_single_source` (1.2.0 L2): a count cap of data/policy/limits.json is no
    code constant any more — the old names are gone from defaults and from every engine module, and no module names
    a cap as a number of its own beside the table."""

    OLD = ("LEADER_CALLS_MAX", "PLAN_GATE_RERUN_MAX", "DONE_GATE_RERUN_MAX", "CATALOG_ADDS_MAX", "DEFER_MAX",
           "FOLLOWUPS_MAX", "DEVELOPER_RESUME_MAX", "TOTAL_ATTEMPTS_PER_STEP")

    def test_policy_values_single_source(self):
        for name in self.OLD:
            with self.subTest(name=name):
                self.assertFalse(hasattr(defaults, name))
        import re
        word = re.compile(r"\b(" + "|".join(self.OLD) + r")\b")
        hits = []
        for f in sorted(glob.glob(os.path.join(ENGINE, "gxengine", "**", "*.py"), recursive=True)):
            if os.path.basename(f) == "limits.py":
                continue                    # policy.limits' docstring names the constants it replaced
            with open(f, encoding="utf-8") as fh:
                for i, line in enumerate(fh, 1):
                    if word.search(line):
                        hits.append(f"{os.path.relpath(f, ENGINE)}:{i}")
        self.assertEqual(hits, [])


class Explain(unittest.TestCase):
    def test_every_text_fills(self):
        for name in L.names():
            mode = codes.RunMode.UNATTENDED.value
            with self.subTest(name=name):
                got = L.explain(name, {"mode": mode})
                self.assertNotIn("{", got)
                self.assertTrue(got.endswith("."))
                shown = L.value(name, mode)
                if L.table()["limits"][name]["unit"] == L.USD:
                    self.assertIn(f"${shown:.2f}", got)

    def test_leader_calls_is_todays_sentence(self):
        from gxengine import instructions
        text = instructions._read_text("tasks/needs-leader.md")       # 1.5.6 G5: its count is {{limit:leader-calls}}
        self.assertEqual(L.explain("leader-calls"), "The engine allows at most five of these calls per Issue.")
        self.assertIn(L.explain("leader-calls")[:-1], text)

    def test_counted_and_words(self):
        self.assertEqual(L.explain("plan-gate-rerun"),
                         "The plan gate's `rerun` is allowed at most two times per counter round.")
        self.assertEqual(L.explain("soft-budget", {"mode": "unattended"}),
                         "When the Issue's cost per review round reaches the soft budget of $18.44, the engine stops "
                         "between two steps (`soft-budget`).")

    def test_used(self):
        self.assertTrue(L.explain("followups", {"used": 2}).endswith(
            " This Issue has used 2 of it in this count; 3 left."))
        self.assertTrue(L.explain("followups", {"used": 9}).endswith("; 0 left."))
        self.assertTrue(L.explain("absolute-budget", {"mode": "attended", "used": 10.5}).endswith(
            " This Issue has used $10.50 of it in this count; $79.07 left."))

    def test_fail_closed(self):
        for name, ctx in (("nope", None), ("soft-budget", None), ("followups", {"used": -1}),
                          ("followups", {"used": True}), ("followups", {"seat": "leader"})):
            with self.subTest(name=name, ctx=ctx), self.assertRaises(ValueError):
                L.explain(name, ctx)


class Shapes(unittest.TestCase):
    def test_most_specific_first(self):
        t = copy.deepcopy(L.table())
        t["limits"]["soft-budget"]["shapes"] = {
            "bug/small": {"attended": 1.0, "unattended": 2.0}, "bug": 3.0, "*/large": 4.0}
        with mock.patch.object(L, "_TABLE", [t]):
            u = codes.RunMode.UNATTENDED.value
            self.assertEqual(L.value("soft-budget", u, {"template": "bug", "size": "small"}), 2.0)
            self.assertEqual(L.value("soft-budget", u, {"template": "bug", "size": "large"}), 3.0)
            self.assertEqual(L.value("soft-budget", u, {"template": "feature", "size": "large"}), 4.0)
            self.assertEqual(L.value("soft-budget", u, {"template": "feature", "size": "small"}), 18.44)
            self.assertEqual(L.value("soft-budget", u), 18.44)
            with self.assertRaises(ValueError):
                L.value("soft-budget", None, {"template": "bug", "size": "small"})

    def test_the_soft_budget_rows(self):
        """L3: template x size rows (M1 prediction median x 1.5), never above the mode's flat value, below the
        absolute budget; a shape with no row and a call with no shape get the flat value."""
        row = L.table()["limits"]["soft-budget"]
        self.assertEqual(set(row["shapes"]), {"bug/small", "feature/small", "feature/medium", "refactor/small",
                                              "safety-net/small"})
        self.assertIn("x 1.5", row["shapes_basis"])
        templates = {os.path.basename(p)[:-5] for p in glob.glob(os.path.join(ENGINE, "data", "templates", "*.json"))}
        for key in row["shapes"]:
            template, size = key.split("/")
            self.assertIn(template, templates)
            for mode in MODES:
                with self.subTest(key=key, mode=mode):
                    got = L.value("soft-budget", mode, {"template": template, "size": size})
                    self.assertGreater(got, 0)
                    self.assertLessEqual(got, defaults.SOFT_BUDGET_USD[mode])
                    self.assertLess(got, L.value("absolute-budget", mode, {"template": template, "size": size}))
        a, u = codes.RunMode.ATTENDED.value, codes.RunMode.UNATTENDED.value
        self.assertEqual(L.value("soft-budget", u, {"template": "bug", "size": "small"}), 8.6)
        self.assertEqual(L.value("soft-budget", a, {"template": "feature", "size": "medium"}), 32.14)
        self.assertEqual(L.value("soft-budget", u, {"template": "feature", "size": "medium"}), 18.44)
        for shape in ({"template": "bug", "size": "large"}, {"template": "bug"}, {"size": "small"}, None):
            for mode in MODES:
                self.assertEqual(L.value("soft-budget", mode, shape), defaults.SOFT_BUDGET_USD[mode])
        self.assertIn("$8.60", L.explain("soft-budget", {"mode": u, "shape": {"template": "bug", "size": "small"}}))


class Overlay(unittest.TestCase):
    """1.4.0 P7: a repository's `limit:<name>` overrides lower a cap for the Issue this process runs
    (defaults.set_limit_overlay): value(), defaults.cap, explain and the on_fail max read it; never above the table."""

    def setUp(self):
        self.addCleanup(defaults.set_limit_overlay, {})

    def test_counts(self):
        defaults.set_limit_overlay({"leader-calls": 3, "attempts-per-step": 2})
        self.assertEqual((L.value("leader-calls"), defaults.cap("leader-calls")), (3, 3))
        self.assertEqual(defaults.total_attempts_max(5), 10)
        self.assertEqual(L.value("followups"), 5, "a cap without an entry is the table's")
        self.assertIn("at most three", L.explain("leader-calls"))
        defaults.set_limit_overlay({"leader-calls": 9})
        self.assertEqual(L.value("leader-calls"), 5, "never above the table (a stale entry after a plugin lowered it)")
        defaults.set_limit_overlay({})
        self.assertEqual(L.value("leader-calls"), 5)

    def test_leader_texts_say_the_lowered_cap(self):
        """1.5.6 G5 (E20 kind): a count a leader text says is the cap the Issue runs with — {{limit:<name>}} /
        {{limit-times:<name>}} filled by expand from value(); before it the texts wrote the table's number by hand.
        No count of the table is written by hand in a leader text."""
        from gxengine import instructions
        cases = (("blocked", 3, "at most five of these calls per Issue", "at most two of these calls per Issue",
                  {"leader-calls": 2}),
                 ("on-fail-exceeded", 4, "This `rerun` is offered once per step and round",
                  "This `rerun` is offered once per step and round", {"on-fail-rerun": 1}),
                 ("plan-gate", 3, "The engine allows this twice per Issue", "The engine allows this once per Issue",
                  {"plan-gate-rerun": 1}),
                 ("plan-gate", 2, "The engine allows this twice per Issue", "The engine allows this once per Issue",
                  {"plan-gate-rerun": 1}),
                 ("done-gate", 3, "Offered at most twice per Issue", "Offered at most once per Issue",
                  {"done-gate-rerun": 1}),
                 ("done-gate", 2, "Offered at most twice per Issue", "Offered at most once per Issue",
                  {"done-gate-rerun": 1}),
                 ("done-gate", 3, "(at most five per Issue)", "(at most three per Issue)", {"followups": 3}))
        for sit, stage, before, after, overlay in cases:
            with self.subTest(sit=sit, stage=stage, overlay=overlay):
                defaults.set_limit_overlay({})
                self.assertIn(before, instructions.leader_task_text(sit, stage))
                defaults.set_limit_overlay(overlay)
                text = instructions.leader_task_text(sit, stage)
                self.assertIn(after, text)
                if before != after:
                    self.assertNotIn(before, text)
        self.assertEqual([L.times(n) for n in (1, 2, 3, 12)], ["once", "twice", "three times", "12 times"])
        self.assertEqual(L.expand("no token"), "no token")
        for bad in ("{{limit:soft-budget}}", "{{limit:nope}}"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                L.expand(bad)
        defaults.set_limit_overlay({})
        words = (r"\b(?:at most (?:one|two|three|four|five|six|once|twice)(?: of these calls| per Issue| times)"
                 r"|(?:once|twice) per (?:Issue|step))\b")
        for path in glob.glob(os.path.join(ENGINE, "data", "tasks", "**", "*.md"), recursive=True):
            rel = os.path.relpath(path, os.path.join(ENGINE, "data", "tasks"))
            if not (rel.startswith(("leader-stage", "needs-leader", "plan-gate", "done-gate"))):
                continue
            with open(path, encoding="utf-8") as fh, self.subTest(rel=rel):
                self.assertEqual(re.findall(words, fh.read()), [])

    def test_soft_budget(self):
        a, u = codes.RunMode.ATTENDED.value, codes.RunMode.UNATTENDED.value
        defaults.set_limit_overlay({"soft-budget": {a: 30.0, u: 10.0}})
        self.assertEqual((L.value("soft-budget", a), L.value("soft-budget", u)), (30.0, 10.0))
        self.assertEqual(L.value("soft-budget", u, {"template": "bug", "size": "small"}), 8.6, "a shape row lower")
        self.assertEqual(L.value("soft-budget", a, {"template": "feature", "size": "medium"}), 30.0)
        self.assertEqual(L.value("absolute-budget", a), defaults.ABSOLUTE_BUDGET_USD[a])
        with self.assertRaises(ValueError):
            L.value("soft-budget")

    def test_on_fail(self):
        p = type("P", (), {"on_fail": {"back_to": "design", "max": 2}})()
        s = {"id": "x"}
        self.assertEqual(statemachine.on_fail_allowed(p, s), 2)
        defaults.set_limit_overlay({"on-fail": 1})
        self.assertEqual(statemachine.on_fail_allowed(p, s), 1)
        p.on_fail = {"back_to": "design", "max": 1}
        defaults.set_limit_overlay({"on-fail": 1})
        self.assertEqual(statemachine.on_fail_allowed(p, s), 1)
        self.assertIsNone(statemachine.on_fail_allowed(type("Q", (), {"on_fail": None})(), s))

    def test_bad_overlay(self):
        for bad in ({"nope": 1}, {"absolute-budget": {"attended": 1, "unattended": 1}}, {"leader-calls": 0},
                    {"leader-calls": True}, {"soft-budget": 3}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                defaults.set_limit_overlay(bad)
        self.assertEqual(defaults.limit_overlay(), {})


if __name__ == "__main__":
    unittest.main()
