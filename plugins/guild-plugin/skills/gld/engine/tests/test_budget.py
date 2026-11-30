"""U14 budget: issue cost from attempt facts, soft / absolute budget (scope §5.2 S4 — unit part)."""

import copy
import json
import os
import tempfile
import unittest

from gxengine import budget, codes, paths as pathsmod, store

HERE = os.path.dirname(os.path.abspath(__file__))
FACTS = os.path.join(HERE, "fixtures", "contracts", "facts.example.json")
SHA = "a" * 40


def _facts(step, attempt, kind, cost):
    with open(FACTS, encoding="utf-8") as f:
        f0 = json.load(f)
    f1 = copy.deepcopy(f0)
    f1.update({"issue": 7, "step": step, "attempt": attempt, "kind": kind})
    if kind == "role":
        f1["run"] = None
        f1["session"] = {"init": {"ok": True, "mismatches": []}, "end": "completed",
                         "structured_output": True, "stream_file": "stream.jsonl", "cost_usd": cost}
    else:
        f1["session"] = None
    return f1


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.realpath(self._tmp.name)
        self.paths = pathsmod.EnginePaths(self.home, "acme/app", 7)
        self.state = store.new_state(7, 1, ["design", "test", "implement"], SHA)

    def tearDown(self):
        self._tmp.cleanup()

    def put(self, step, kind, cost, write=True):
        n = store.new_attempt(self.paths, self.state, step)
        if write:
            store.write_facts(self.paths, step, n, _facts(step, n, kind, cost))
        return n


class IssueCost(Base):
    def test_sums_role_sessions_over_every_attempt(self):
        self.put("design", "role", 1.25)
        self.put("design", "role", 2.0)
        self.put("implement", "role", 10.5)
        self.put("test", "run", None)
        cost, warnings = budget.issue_cost(self.paths, self.state)
        self.assertAlmostEqual(cost, 13.75)
        self.assertEqual(warnings, [])

    def test_missing_cost_is_a_warning_not_silent(self):
        self.put("design", "role", None)
        self.put("implement", "role", 3.0)
        cost, warnings = budget.issue_cost(self.paths, self.state)
        self.assertAlmostEqual(cost, 3.0)
        self.assertEqual(len(warnings), 1)
        self.assertIn("runs/design/1", warnings[0]["note"])

    def test_attempt_without_facts_is_a_warning(self):
        self.put("implement", "role", 0, write=False)
        cost, warnings = budget.issue_cost(self.paths, self.state)
        self.assertEqual(cost, 0.0)
        self.assertIn("no facts.json", warnings[0]["note"])

    def test_corrupt_facts_is_a_warning(self):
        n = self.put("implement", "role", 0, write=False)
        with open(self.paths.attempt_file("implement", n, "facts.json"), "w") as f:
            f.write("{not json")
        cost, warnings = budget.issue_cost(self.paths, self.state)
        self.assertEqual(cost, 0.0)
        self.assertIn("unreadable", warnings[0]["note"])

    def test_l25_leader_sessions_count_check_attempts_and_leader_folders(self):
        # stage 2 (D13): a plan-gate / done-gate session is a check attempt with a session; a
        # needs_leader call is <records>/leader/<k>/facts.json. A stage-1 check has no session.
        self.put("design", "role", 1.0)
        f = _facts("test", 1, "check", None)
        n = store.new_attempt(self.paths, self.state, "test")
        store.write_facts(self.paths, "test", n, dict(f, attempt=n))          # stage-1 check: no session
        g = _facts("test", 2, "role", 0.75)
        g["kind"] = "check"
        n = store.new_attempt(self.paths, self.state, "test")
        store.write_facts(self.paths, "test", n, dict(g, attempt=n))
        for k, cost in ((1, 0.5), (2, None)):
            d = os.path.join(self.paths.issue_dir, "leader", str(k))
            os.makedirs(d)
            h = _facts("design", k, "role", cost)
            h["kind"] = "leader"
            with open(os.path.join(d, "facts.json"), "w") as fh:
                json.dump(h, fh)
        os.makedirs(os.path.join(self.paths.issue_dir, "leader", "3"))      # a call that never finished
        cost, warnings = budget.issue_cost(self.paths, self.state)
        self.assertAlmostEqual(cost, 1.0 + 0.75 + 0.5)
        self.assertEqual(sorted(w["note"].split(":")[0] for w in warnings), ["leader/2", "leader/3"])

    def test_refresh_sets_totals(self):
        self.put("design", "role", 4.5)
        budget.refresh(self.paths, self.state)
        self.assertEqual(self.state["totals"]["cost_usd"], 4.5)


class Ev1Split(Base):
    """EV1 (evolve-monitoring §3): the total is re-read at every save and shown as roles · leader."""

    def _check_session(self, step, cost):
        g = _facts(step, 1, "role", cost)
        g["kind"] = "check"
        n = store.new_attempt(self.paths, self.state, step)
        store.write_facts(self.paths, step, n, dict(g, attempt=n))

    def _leader(self, k, cost):
        d = os.path.join(self.paths.issue_dir, "leader", str(k))
        os.makedirs(d)
        h = _facts("design", k, "role", cost)
        h["kind"] = "leader"
        with open(os.path.join(d, "facts.json"), "w") as fh:
            json.dump(h, fh)

    def test_split_counts_check_sessions_and_leader_folders_as_the_leader(self):
        self.put("design", "role", 2.0)
        self.put("implement", "role", 4.24)
        self._check_session("test", 0.23)              # plan-gate / done-gate leader session
        self._leader(1, 0.57)
        total, role, leader, warnings = budget.issue_cost_split(self.paths, self.state)
        self.assertEqual((total, role, leader, warnings), (7.04, 6.24, 0.8, []))
        self.assertEqual(budget.issue_cost(self.paths, self.state), (7.04, []))

    def test_refresh_writes_the_split_into_totals(self):
        self.put("design", "role", 1.5)
        self._leader(1, 0.5)
        budget.refresh(self.paths, self.state)
        t = self.state["totals"]
        self.assertEqual((t["cost_usd"], t["cost_role_usd"], t["cost_leader_usd"]), (2.0, 1.5, 0.5))

    def test_the_state_schema_takes_the_split(self):
        self.put("design", "role", 1.5)
        budget.refresh(self.paths, self.state)
        store.save_state(self.paths, self.state)          # validates against state.schema.json
        self.assertEqual(store.load_state(self.paths)["totals"]["cost_leader_usd"], 0.0)

    def test_a_save_after_the_last_leader_session_counts_it(self):
        # #2034: the done-gate leader was the last session — the shown total missed its $0.57
        from gxengine import driver
        self.put("design", "role", 6.47)
        env = driver.IssueEnv(self.paths, "acme/app", 7, codes.RunMode.UNATTENDED.value, None, {}, None, 4, None)
        env.state = self.state
        env.save()
        self._check_session("test", 0.57)
        env.save()
        t = store.load_state(self.paths)["totals"]
        self.assertEqual((t["cost_usd"], t["cost_role_usd"], t["cost_leader_usd"]), (7.04, 6.47, 0.57))

    def test_the_status_and_summary_lines_show_the_split_and_an_old_record_does_not(self):
        from gxengine import github
        self.assertEqual(github.cost_split_text({"cost_usd": 7.04, "cost_role_usd": 6.24, "cost_leader_usd": 0.8}),
                         " (roles $6.24 · leader $0.80)")
        self.assertEqual(github.cost_split_text({"cost_usd": 7.04}), "")
        self.assertEqual(github.cost_split_text(None), "")
        self.assertEqual(github.cost_split_text({"cost_role_usd": True, "cost_leader_usd": 1.0}), "")


class Check(unittest.TestCase):
    def st(self, cost):
        return {"totals": {"cost_usd": cost}}

    def test_attended_thresholds(self):
        A = codes.RunMode.ATTENDED.value
        self.assertIsNone(budget.check(self.st(0.0), A))
        self.assertIsNone(budget.check(self.st(44.78), A))
        self.assertEqual(budget.check(self.st(44.79), A), codes.StopReason.SOFT_BUDGET.value)
        self.assertEqual(budget.check(self.st(89.57), A), codes.StopReason.ABSOLUTE_LIMIT.value)
        self.assertEqual(budget.check(self.st(120), A), codes.StopReason.ABSOLUTE_LIMIT.value)

    def test_soft_acknowledged_once_only_lifts_the_soft_budget(self):
        A = codes.RunMode.ATTENDED.value
        self.assertIsNone(budget.check(self.st(50), A, soft_acknowledged=True))
        self.assertEqual(budget.check(self.st(89.57), A, soft_acknowledged=True),
                         codes.StopReason.ABSOLUTE_LIMIT.value)

    def test_unattended_and_bad_inputs(self):
        U = codes.RunMode.UNATTENDED.value
        self.assertEqual(budget.check(self.st(18.44), U), codes.StopReason.SOFT_BUDGET.value)
        self.assertEqual(budget.check(self.st(36.88), U), codes.StopReason.ABSOLUTE_LIMIT.value)
        with self.assertRaises(ValueError):
            budget.check(self.st(1), "fast")
        with self.assertRaises(ValueError):
            budget.check(self.st(-1), codes.RunMode.ATTENDED.value)
        self.assertIsNone(budget.check({}, codes.RunMode.ATTENDED.value))


if __name__ == "__main__":
    unittest.main()
