"""1.2.0 L3 A wiring (ops/v120-r3-l3-report.md §A 2·3): with features.leader-limits in effect the soft budget is
policy.limits' for the Issue's template x size — budget.check, the leader input's cost.soft_usd and the disclosure
cost read the same value —, the soft-budget leader input has `budget.forecast` (the remaining steps' estimated cost
beside the spending) and its task text the generated soft-budget section (policy.limits.explain).

Off     the switch not built (patched off — L2 built it): on in a repository's settings it still has no effect — no shape,
        budget.check without `soft`, no forecast, the instruction of before.
On      (built patched on) the shape, the cap, the forecast rows and bases, the section.
"""
import json
import os
import tempfile
import types
import unittest
from unittest import mock

from gxengine import budget, codes, defaults, driver, features, leader, schema
from gxengine.policy import limits
from tests import test_leader as TL

SR = codes.StopReason
A, U = codes.RunMode.ATTENDED.value, codes.RunMode.UNATTENDED.value
BUILT = mock.patch.dict(features.KNOWN, {"leader-limits": dict(features.KNOWN["leader-limits"], built=True)})
UNBUILT = mock.patch.dict(features.KNOWN, {"leader-limits": dict(features.KNOWN["leader-limits"], built=False)})


def _env(on=True, template="feature", size="small", mode=A, stage=3):
    cfg = types.SimpleNamespace(raw={"features": {"leader-limits": on}})
    env = types.SimpleNamespace(config=cfg, mode=mode, ctx=None, state={"procedure": {"template": template}},
                                stage=stage)
    return env, size


class Shape(unittest.TestCase):
    def shape(self, env, size, built=True):
        with mock.patch.object(driver, "_analysis", return_value={"size": size}), \
                mock.patch.object(driver.gitops, "head", return_value="h" * 40):
            with BUILT if built else UNBUILT:          # leader-limits is built since L2: pin both states
                return driver._budget_shape(env)

    def test_off_until_built(self):
        env, size = _env()
        self.assertIsNone(self.shape(env, size, built=False))
        self.assertEqual(driver._soft_budget(env, None), defaults.SOFT_BUDGET_USD[A])

    def test_off_in_the_settings(self):
        env, size = _env(on=False)
        self.assertIsNone(self.shape(env, size))

    def test_on(self):
        env, size = _env()
        shape = self.shape(env, size)
        self.assertEqual(shape, {"template": "feature", "size": "small"})
        self.assertEqual(driver._soft_budget(env, shape), limits.value("soft-budget", A, shape))
        self.assertLess(driver._soft_budget(env, shape), defaults.SOFT_BUDGET_USD[A])

    def test_stage_1_2_keep_the_flat_value(self):
        """1.2.0 DC5: the switch's soft budget is stage 3+, as its caps (driver._leader_limits) — stage 1-2 no shape,
        the mode's flat value, on in the settings and by default (K1) alike."""
        for stage in (1, 2):
            for env, size in (_env(stage=stage),
                              (types.SimpleNamespace(config=types.SimpleNamespace(raw={}), mode=A, ctx=None,
                                                     state={"procedure": {"template": "feature"}}, stage=stage),
                               "small")):
                with self.subTest(stage=stage, raw=env.config.raw):
                    self.assertIsNone(self.shape(env, size))
                    self.assertEqual(driver._soft_budget(env, None), defaults.SOFT_BUDGET_USD[A])
        env, size = _env(stage=4)
        self.assertEqual(self.shape(env, size), {"template": "feature", "size": "small"})

    def test_no_plan_or_no_analysis(self):
        env, _ = _env(template=None)
        self.assertEqual(self.shape(env, "weird"), {"template": None, "size": None})
        self.assertEqual(driver._soft_budget(env, {"template": None, "size": None}), defaults.SOFT_BUDGET_USD[A])


class Check(unittest.TestCase):
    def st(self, cost):
        return {"totals": {"cost_usd": cost}}

    def test_soft_given(self):
        self.assertIsNone(budget.check(self.st(11.0), A))
        self.assertEqual(budget.check(self.st(11.0), A, soft=10.77), SR.SOFT_BUDGET.value)
        self.assertIsNone(budget.check(self.st(11.0), A, True, soft=10.77))
        self.assertEqual(budget.check(self.st(99.0), A, soft=10.77), SR.ABSOLUTE_LIMIT.value)
        with self.assertRaises(ValueError):
            budget.check(self.st(1.0), A, soft=-1)


class LeaderInput(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        w = TL.blocked_world(self._tmp.name)
        w.set("design", "done", attempts=1)
        w.set("implement", "needs_leader", attempts=1)
        w.write_role("implement", 1, TL.work_result())
        w.set("implement", "done")
        w.set("test", "needs_leader", attempts=1)
        self.w = w

    def build(self, **over):
        r = self.w.request(SR.SOFT_BUDGET.value, "leader", "test", soft_acknowledged=False, **over)
        al = leader.allowed_answers(SR.SOFT_BUDGET.value, self.w.state, self.w.proc, "test", mode=r.mode,
                                    soft_acknowledged=False)
        return leader.build_input(r, al, 1), r, al

    def instruction(self, r, al):
        return leader._instruction(r, al, "/in", ["leader-input.json"], [], 1, 0, [])

    def test_off_is_the_input_of_before(self):
        inp, r, al = self.build()
        self.assertNotIn("forecast", inp["budget"])
        self.assertEqual(inp["cost"]["soft_usd"], defaults.SOFT_BUDGET_USD[A])
        self.assertNotIn("The soft budget of this Issue", self.instruction(r, al))

    def test_on(self):
        shape = {"template": "feature", "size": "small"}
        inp, r, al = self.build(budget_shape=shape, issue_cost=12.0)
        schema.validate(inp, "leader-input")
        soft = limits.value("soft-budget", A, shape)
        self.assertEqual(inp["cost"]["soft_usd"], soft)
        f = inp["budget"]["forecast"]
        self.assertEqual((f["shape"], f["soft_usd"], f["spent_usd"]), (shape, soft, 12.0))
        rows = {x["step"]: x for x in f["rows"]}
        self.assertEqual(list(rows), inp["budget"]["remaining_steps"])
        for sid, row in rows.items():
            p = self.w.proc.step(sid)
            with self.subTest(step=sid):
                if p.kind == codes.StepKind.RUN.value or p.kind == codes.StepKind.OP.value:
                    want = "this-issue" if row["attempts"] else "no-session"
                else:
                    want = "this-issue" if row["attempts"] else "session-cap"
                self.assertEqual(row["basis"], want)
        self.assertAlmostEqual(f["remaining_estimate_usd"], sum(x["estimate_usd"] for x in f["rows"]), places=5)
        text = self.instruction(r, al)
        self.assertIn("### The soft budget of this Issue", text)
        self.assertIn(limits.explain("soft-budget", {"mode": A, "shape": shape, "used": 12.0}), text)
        self.assertLess(text.index("### The soft budget of this Issue"), text.index("## Your answer"))

    def test_a_role_step_not_run_is_its_session_cap(self):
        inp, _, _ = self.build(budget_shape={"template": None, "size": None})
        caps = {x["step"]: x for x in inp["budget"]["forecast"]["rows"] if x["basis"] == "session-cap"}
        from gxengine import roles
        for sid, row in caps.items():
            p = self.w.proc.step(sid)
            role = p.name if p.kind == codes.StepKind.ROLE.value else leader.LEADER_ROLE
            self.assertEqual(row["estimate_usd"], roles.session_budget_table(2)[role])

    def test_other_situations_see_the_shape_s_cap(self):
        r = self.w.request(SR.SOFT_BUDGET.value, "leader", "test", budget_shape={"template": "bug", "size": "small"})
        self.assertEqual(leader._cost(r)["soft_usd"], limits.value("soft-budget", A, {"template": "bug",
                                                                                         "size": "small"}))


if __name__ == "__main__":
    unittest.main()
