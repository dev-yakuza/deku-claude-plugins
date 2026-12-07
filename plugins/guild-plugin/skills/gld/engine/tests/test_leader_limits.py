"""1.2.0 L2 (plan-4-5 §3.2): features.leader-limits — the count caps per review round.

  class        what is compared
  RoundCounts  statemachine.round_counts / round_used: the whole Issue without a recorded base, this round with one
  RoundBase    driver._round_base records `counts` only with the switch in effect (stage 3+), the state schema takes it
  Leader       the leader's defer / follow-ups / catalog counts and the followup-cap narrowing count this round when
               the switch recorded a base (per_round), the Issue's rows otherwise
  LimitsSection  the `## Limits` section of a counted needs_leader call (instructions.limits_section), in the leader's
               instruction with the switch only
  LastLeaderCall  at the leader-calls cap the switch gives one last call (driver._leader_calls_cap) and says so
  Tables       limit-reached in the codes tables (stage 3+, counted, once-more / split / escalate)
  StateMachine statemachine.limit_reached turns the stop, to_human hands the stop it came from to a human
  Answers      the leader's row (split only at catalog-adds, under the follow-ups cap), the human's row of the stop it
               came from, once-more after on-fail (a second allowance, the on_fail rewind), split (held back, recorded)
  Driver       driver._limit_reached once per cap and round, the split follow-up item
  Input        a limit-reached call's leader-input.json, instruction and answer check
  ReplayVariant  replay variant leader-limits: byte for byte the switch-on instruction, and where it does not apply

No LLM, no network, no git.
"""

import copy
import os
import tempfile
import types
import unittest
from unittest import mock

from gxengine import codes, defaults, driver, github, instructions, leader, lifecycle, paths as pathsmod, schema, \
    statemachine, store
from gxengine.policy import limits as L
from tests import test_leader as TL
from tests import test_leader_stage3 as TL3
from tests.helpers.switches import pinned

SR = codes.StopReason
N = codes.NarrowReason
A = codes.LeaderAnswer
FU = codes.DiscoveryDisposition.FOLLOWUP.value
# 1.2.0 K1: leader-limits is on by default — ON / OFF write the switch, every other switch on by default written off
# (tests.helpers.switches: the settings these cases were written for); None = no settings, the defaults
ON = {"features": pinned({"leader-limits": True})}
OFF = {"features": pinned()}


def issue_state(adds=0, deferred=0, followups=0, base=None):
    st = {"steps": [], "catalog_adds": [{"step": f"s{i}"} for i in range(adds)],
          "deferred_rows": [{"row": f"R{i}"} for i in range(deferred)],
          "followups": [{"key": f"D{i}:x", "disposition": FU} for i in range(followups)]
          + [{"key": "deferred:x", "disposition": FU}, {"key": "D9:y", "disposition": "duplicate"}]}
    if base is not None:
        st["pr_review"] = {"budget_base": {"cost_usd": 0.0, "attempts": 0, "leader_calls": 0, "since": "t",
                                           "counts": base}}
    return st


class RoundCounts(unittest.TestCase):
    def test_counts(self):
        st = issue_state(adds=2, deferred=3, followups=4)
        self.assertEqual(statemachine.round_counts(st), {"catalog_adds": 2, "deferred_rows": 3, "followups": 4})

    def test_no_base_is_the_whole_issue(self):
        st = issue_state(adds=2, deferred=1, followups=4)
        st["pr_review"] = {"budget_base": {"cost_usd": 1.0, "attempts": 3, "leader_calls": 1, "since": "t"}}  # 1.1.1
        for name, want in (("catalog_adds", 2), ("deferred_rows", 1), ("followups", 4)):
            self.assertEqual(statemachine.round_used(st, name), want)

    def test_a_base_counts_this_round(self):
        st = issue_state(adds=3, deferred=1, followups=5,
                         base={"catalog_adds": 3, "deferred_rows": 1, "followups": 2})
        self.assertEqual([statemachine.round_used(st, n) for n in statemachine.ROUND_COUNTS], [0, 0, 3])
        with self.assertRaises(ValueError):
            statemachine.round_used(st, "leader_calls")


class RoundBase(unittest.TestCase):
    def env(self, config, stage=4):
        return types.SimpleNamespace(stage=stage, config=config, state=issue_state(adds=1, deferred=2, followups=3))

    def test_recorded_with_the_switch(self):
        totals = {"cost_usd": 4.5, "attempts": 9, "leader_calls": 2}
        with mock.patch.object(driver.store, "now_ts", lambda: "2026-12-05T00:00:00Z"):
            on = driver._round_base(self.env(ON), totals)
            off = driver._round_base(self.env(OFF), totals)
            stage2 = driver._round_base(self.env(ON, stage=2), totals)
            default = driver._round_base(self.env(None), totals)               # 1.2.0 K1: on by default
        self.assertEqual(on, {"cost_usd": 4.5, "attempts": 9, "leader_calls": 2, "since": "2026-12-05T00:00:00Z",
                              "counts": {"catalog_adds": 1, "deferred_rows": 2, "followups": 3}})
        self.assertEqual(off, {k: v for k, v in on.items() if k != "counts"})
        self.assertEqual(stage2, off)
        self.assertEqual(default, on)

    def test_state_schema_takes_it(self):
        sub = schema.load_schema("state")["properties"]["pr_review"]["properties"]["budget_base"]
        base = {"cost_usd": 0.0, "attempts": 0, "leader_calls": 0, "since": "t"}
        schema.validate(base, sub)
        schema.validate(dict(base, counts={"catalog_adds": 0, "deferred_rows": 0, "followups": 0}), sub)
        with self.assertRaises(schema.ValidationError):
            schema.validate(dict(base, counts={"catalog_adds": 0}), sub)


class Leader(unittest.TestCase):
    def test_defer(self):
        self.assertTrue(leader._defer_used(issue_state(deferred=2)))
        self.assertFalse(leader._defer_used(issue_state(deferred=2, base={"catalog_adds": 0, "deferred_rows": 2,
                                                                          "followups": 0})))

    def test_followups(self):
        st = issue_state(followups=5, base={"catalog_adds": 0, "deferred_rows": 0, "followups": 3})
        self.assertEqual(leader._followups_used(st), 5)     # the Issue's leader rows (1.2.0 TS1: not the deferred one)
        self.assertEqual(leader._followups_used(st, per_round=True), 2)

    def test_the_engines_own_follow_ups_are_not_the_leaders(self):
        """1.2.0 TS1: without the switch the leader counted every followup row — the engine's deferred / split ones
        too — against the cap the driver counts D / O rows for, so a re-entered done-gate was narrowed (and an answer
        refused) with room left. Now both count the same rows; the made ids are the D / O ones."""
        rows = [{"key": "D1:0a1b2c3d", "disposition": FU}, {"key": "O2:0a1b2c3d", "disposition": FU},
                {"key": "deferred:0a1b2c3d", "disposition": FU}, {"key": "split:0a1b2c3d", "disposition": FU},
                {"key": "D3:0a1b2c3d", "disposition": "duplicate"}]
        st = {"followups": rows}
        self.assertEqual(leader._followups_used(st), statemachine.round_counts(st)["followups"])
        self.assertEqual(leader._followups_used(st), 2)
        self.assertEqual(leader._followup_ids(st), {"D1", "O2"})

    def test_followup_cap_narrowing(self):
        cap = L.value("followups")
        st = issue_state(followups=cap, base={"catalog_adds": 0, "deferred_rows": 0, "followups": cap})
        for per_round, want in ((False, True), (True, False)):
            with self.subTest(per_round=per_round):
                got = leader._narrow_conditions_s3(set(), SR.DONE_GATE.value, st, None, None, None, None,
                                                   per_round=per_round)
                self.assertEqual(N.FOLLOWUP_CAP.value in got, want)

    def test_switch(self):
        r = types.SimpleNamespace(stage=4, config=ON)
        self.assertTrue(leader._leader_limits_on(r))
        self.assertFalse(leader._leader_limits_on(types.SimpleNamespace(stage=2, config=ON)))
        self.assertFalse(leader._leader_limits_on(types.SimpleNamespace(stage=4, config=OFF)))
        self.assertTrue(leader._leader_limits_on(types.SimpleNamespace(stage=4, config=None)), "1.2.0 K1: default")


# --- the generated Limits section -------------------------------------------------------------------------------------

class LimitsSection(unittest.TestCase):
    COUNTERS = {"leader_calls": 2, "on_fail_rerun_used": False, "soft_budget_rerun_used": True, "catalog_adds": 3,
                "followups": 0, "plan_rerun": 0, "done_rerun": 0}

    def test_counted_situations(self):
        on_fail = instructions.limits_section(SR.ON_FAIL_EXCEEDED.value, self.COUNTERS)
        self.assertTrue(on_fail.startswith(instructions.LIMITS_HEADING + "\n\n"))
        self.assertIn("- " + L.explain("leader-calls", {"used": 2}) + "\n", on_fail)
        self.assertIn("- " + L.explain("on-fail-rerun", {"used": 0}) + "\n", on_fail)
        self.assertIn("- " + L.explain("soft-budget-rerun", {"used": 1}) + "\n",
                      instructions.limits_section(SR.SOFT_BUDGET.value, self.COUNTERS))
        adds = instructions.limits_section(SR.STEP_ADD_LIMIT.value, self.COUNTERS)
        self.assertIn("At most three catalog steps are added per review round, mandatory gates included. This Issue "
                      "has used 3 of it in this count; 0 left.", adds)
        blocked = instructions.limits_section(SR.BLOCKED.value, self.COUNTERS)
        self.assertEqual(blocked.count("\n- "), 1)                     # the leader-calls cap only

    def test_other_situations_have_none(self):
        for sit in (SR.PLAN_GATE.value, SR.DONE_GATE.value, SR.NEW_COMMENT.value, SR.PR_REVIEW.value):
            self.assertIsNone(instructions.limits_section(sit, self.COUNTERS))

    def test_explain_counted(self):
        self.assertIn("per review round", L.explain("followups", {"counted": "review-round"}))
        self.assertIn("per Issue", L.explain("followups"))
        with self.assertRaises(ValueError):
            L.explain("followups", {"counted": "week"})

    def test_instruction_has_it_with_the_switch(self):
        proc, state, kw = TL._cell(SR.ON_FAIL_EXCEEDED.value, "base")
        al = leader.allowed_answers(SR.ON_FAIL_EXCEEDED.value, state, proc, "test", stage=4, **kw)
        for config, want in ((OFF, False), (ON, True), (None, True)):          # 1.2.0 K1: None = on by default
            r = types.SimpleNamespace(situation=SR.ON_FAIL_EXCEEDED.value, paths=types.SimpleNamespace(issue=7),
                                      step="test", stage=4, disclosure=None, config=config, kind="leader",
                                      state=state, soft_acknowledged=False, limit_reached=None)
            with self.subTest(config=config):
                text = leader._instruction(r, al, "/rec/7/runs/leader/1/in", ["leader-input.json"], [], 1, 0, [])
                self.assertEqual(instructions.LIMITS_HEADING in text, want)
                if want:
                    self.assertLess(text.index(instructions.LIMITS_HEADING), text.index("## Your answer"))


# --- the last leader call ---------------------------------------------------------------------------------------------

class LastLeaderCall(unittest.TestCase):
    def test_sentence_at_the_cap(self):
        c = dict(LimitsSection.COUNTERS, leader_calls=L.value("leader-calls"))
        self.assertIn("- " + instructions.LAST_LEADER_CALL + "\n",
                      instructions.limits_section(SR.BLOCKED.value, c))
        c["leader_calls"] -= 1
        self.assertNotIn(instructions.LAST_LEADER_CALL, instructions.limits_section(SR.BLOCKED.value, c))

    def test_the_cap_the_driver_applies(self):
        cap = L.value("leader-calls")
        for config, stage, want in ((OFF, 4, cap), (ON, 4, cap + 1), (ON, 2, cap), (None, 4, cap + 1)):  # K1
            env = types.SimpleNamespace(stage=stage, config=config)
            self.assertEqual(driver._leader_calls_cap(env), want)


# --- limit-reached ----------------------------------------------------------------------------------------------------

ON_FAIL_LIMIT = {"cap": "on-fail-rerun", "from": SR.ON_FAIL_EXCEEDED.value, "used": 1, "max": 1}
ADDS_LIMIT = {"cap": "catalog-adds", "from": SR.STEP_ADD_LIMIT.value, "used": 3, "max": 3}


def needs_leader(reason, step="test", proc=None):
    proc = proc or TL.PR.Procedure(copy.deepcopy(TL.FULL))
    st = store.new_state(TL.ISSUE, 1, proc.step_ids, "a" * 40)
    for s in st["steps"]:
        s["status"] = "done"
    statemachine._sstep(st, step)["status"] = "needs_leader"
    st["stop"] = {"status": "needs_leader", "reason": reason, "step": step, "attempt": 1, "at": "2026-12-05T00:00:00Z"}
    return proc, st


class Tables(unittest.TestCase):
    def test_codes(self):
        self.assertEqual(codes.STAGE3_ALLOWED_ANSWERS[SR.LIMIT_REACHED.value], ("once-more", "split", "escalate"))
        self.assertIn(SR.LIMIT_REACHED.value, codes.LEADER_CALL_COUNTED)
        self.assertNotIn(SR.LIMIT_REACHED.value, codes.LEADER_SITUATIONS)           # stage 3+ only
        self.assertEqual(set(codes.LIMIT_REACHED_FROM.values()), {"on-fail-rerun", "catalog-adds"})
        for cap in codes.LIMIT_REACHED_FROM.values():
            self.assertIn(cap, L.names())


class StateMachine(unittest.TestCase):
    def test_turn_and_hand_back(self):
        _, st = needs_leader(SR.ON_FAIL_EXCEEDED.value)
        ev = statemachine.limit_reached(st, "on-fail-rerun", 1, 1)
        self.assertEqual(st["stop"]["reason"], SR.LIMIT_REACHED.value)
        self.assertEqual(st["stop"]["limit"], ON_FAIL_LIMIT)
        self.assertEqual(ev[0][1]["code"], SR.LIMIT_REACHED.value)
        statemachine.to_human(st, 4, recommendation={"answer": "replan", "step": None, "note": "", "reason": "other"})
        self.assertEqual((st["stop"]["status"], st["stop"]["reason"]), ("needs_human", SR.ON_FAIL_EXCEEDED.value))
        self.assertEqual(st["stop"]["limit"], ON_FAIL_LIMIT)
        schema.validate(st, "state")

    def test_wrong_stop(self):
        _, st = needs_leader(SR.BLOCKED.value)
        with self.assertRaises(statemachine.StateError):
            statemachine.limit_reached(st, "on-fail-rerun", 1, 1)
        _, st = needs_leader(SR.STEP_ADD_LIMIT.value)
        with self.assertRaises(statemachine.StateError):
            statemachine.limit_reached(st, "on-fail-rerun", 1, 1)

    def test_catalog_counter_round(self):
        _, st = needs_leader(SR.STEP_ADD_LIMIT.value)
        statemachine.limit_reached(st, "catalog-adds", 3, 3)
        self.assertEqual(statemachine.counter_used(st, "limit_catalog_adds"), 1)
        statemachine.new_counter_round(st)
        self.assertEqual(statemachine.counter_used(st, "limit_catalog_adds"), 0)


class Answers(unittest.TestCase):
    def test_leader_rows(self):
        proc, state, kw = TL._cell(SR.LIMIT_REACHED.value, "base")
        for limit, answers, human in (
                (ON_FAIL_LIMIT, ["once-more", "escalate"], list(codes.STAGE3_ALLOWED_ANSWERS[SR.ON_FAIL_EXCEEDED.value])),
                (ADDS_LIMIT, ["once-more", "split", "escalate"],
                 list(codes.STAGE3_ALLOWED_ANSWERS[SR.STEP_ADD_LIMIT.value]))):
            with self.subTest(cap=limit["cap"]):
                al = leader.allowed_answers(SR.LIMIT_REACHED.value, state, proc, "test", stage=4, limit=limit, **kw)
                self.assertEqual(al.answers, answers)
                self.assertEqual(al.human_answers, human)
                self.assertEqual(al.rerun_steps, [])
        full = dict(state, followups=[{"key": f"D{i}:00000000", "disposition": FU} for i in range(1, 6)])
        al = leader.allowed_answers(SR.LIMIT_REACHED.value, full, proc, "test", stage=4, limit=ADDS_LIMIT, **kw)
        self.assertEqual(al.narrowed, [(N.NO_SPLIT.value, ("split",))])

    def apply(self, st, proc, answer, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            paths = pathsmod.EnginePaths(os.path.realpath(tmp), "acme/app", TL.ISSUE)
            return lifecycle.apply_answer(paths, st, answer, procedure=proc, stage=4, who=lifecycle.LEADER, **kw)

    def test_once_more_after_on_fail(self):
        proc, st = needs_leader(SR.ON_FAIL_EXCEEDED.value)
        s = statemachine._sstep(st, "test")
        s.update(on_fail_count=4, on_fail_base=0, on_fail_extra=1)
        statemachine.limit_reached(st, "on-fail-rerun", 1, 1)
        before = statemachine.on_fail_allowed(proc.step("test"), s)
        self.assertEqual(self.apply(st, proc, A.ONCE_MORE.value, note="the fixture path is wrong"), "continue")
        s = statemachine._sstep(st, "test")
        self.assertEqual(statemachine.on_fail_allowed(proc.step("test"), s), before + 1)
        self.assertIsNone(st["stop"])
        back = proc.step("test").on_fail["back_to"]
        self.assertEqual(statemachine._sstep(st, back)["status"], "pending")

    def test_split_holds_the_requests_back(self):
        proc, st = needs_leader(SR.STEP_ADD_LIMIT.value, step="design")
        st["requests"] = [{"from_step": "design", "from_attempt": 1, "op": "add", "step": "infra-review",
                           "trigger": "infra-change", "note": "CI", "outcome": "pending", "reason": "limit"}]
        statemachine.limit_reached(st, "catalog-adds", 3, 3)
        self.assertEqual(self.apply(st, proc, A.SPLIT.value, note="CI is another Issue"), "continue")
        self.assertEqual((st["requests"][0]["outcome"], st["requests"][0]["reason"]), ("declined", "limit"))
        self.assertEqual([(x["cap"], x["steps"], x["note"]) for x in st["limit_splits"]],
                         [("catalog-adds", ["infra-review"], "CI is another Issue")])
        schema.validate(st, "state")

    def test_split_needs_the_catalog_cap(self):
        proc, st = needs_leader(SR.ON_FAIL_EXCEEDED.value)
        statemachine._sstep(st, "test")["on_fail_extra"] = 1
        statemachine.limit_reached(st, "on-fail-rerun", 1, 1)
        with self.assertRaises(lifecycle.AnswerRefused):
            self.apply(st, proc, A.SPLIT.value)


class Driver(unittest.TestCase):
    def env(self, reason, extra_used=1, config=ON):
        proc, st = needs_leader(reason)
        statemachine._sstep(st, "test")["on_fail_extra"] = extra_used
        logged = []
        env = types.SimpleNamespace(stage=4, config=config, state=st, proc=proc, save=lambda: None,
                                    log_events=logged.extend)
        return env, logged

    def test_on_fail_once_per_round(self):
        for used, want in ((0, False), (1, True), (2, False)):
            with self.subTest(extra_used=used):
                env, logged = self.env(SR.ON_FAIL_EXCEEDED.value, used)
                self.assertEqual(driver._limit_reached(env), want)
                self.assertEqual(env.state["stop"]["reason"],
                                 SR.LIMIT_REACHED.value if want else SR.ON_FAIL_EXCEEDED.value)

    def test_catalog_once_per_counter_round(self):
        env, _ = self.env(SR.STEP_ADD_LIMIT.value)
        self.assertTrue(driver._limit_reached(env))
        self.assertEqual(env.state["stop"]["limit"]["cap"], "catalog-adds")
        env.state["stop"].update(reason=SR.STEP_ADD_LIMIT.value)
        self.assertFalse(driver._limit_reached(env))                  # once per counter round

    def test_other_stops(self):
        env, _ = self.env(SR.BLOCKED.value)
        self.assertFalse(driver._limit_reached(env))

    def test_split_items(self):
        env = types.SimpleNamespace(issue=42, gstate={"pr_number": 7}, state={"limit_splits": [
            {"cap": "catalog-adds", "steps": ["infra-review"], "note": "CI is another Issue", "at": "t"}]})
        items = driver._split_items(env)
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertTrue(it["key"].startswith("split:"))
        self.assertEqual((it["kind"], it["disposition"]), (defaults.LIMIT_SPLIT_KIND, FU))
        self.assertIn("infra-review", it["title"])
        self.assertIn("CI is another Issue", it["body"])
        github._check_item(it)


class Input(TL3.Stage3Case):
    """A limit-reached call's leader-input.json, instruction and answer check, from a stopped implement step."""

    def request(self, limit=ON_FAIL_LIMIT):
        w = TL3.stopped_world(self.subdir())
        w.set("implement", "needs_leader", attempts=3, on_fail_extra=1)
        return TL3.stopped_request(w, situation=SR.LIMIT_REACHED.value, limit_reached=dict(limit),
                                   config=dict(TL.CONFIG, features={"leader-limits": True}), stage=4)

    def test_input(self):
        req = self.request()
        inp, al = self.build(req)
        self.assertEqual(inp["situation"], SR.LIMIT_REACHED.value)
        self.assertEqual({k: inp["limit"][k] for k in ("cap", "from", "used", "max")}, ON_FAIL_LIMIT)
        self.assertEqual(inp["limit"]["text"], L.explain("on-fail-rerun", {"used": 1}))
        self.assertEqual(inp["stopped"]["step"], "implement")                 # the facts of on-fail-exceeded
        self.assertIn(codes.InFile.FAILURE_SUMMARY.value, inp["in_files"])
        self.assertEqual(inp["allowed"]["answers"], ["once-more", "escalate"])
        self.assertEqual(inp["allowed"]["human_answers"],
                         list(codes.STAGE3_ALLOWED_ANSWERS[SR.ON_FAIL_EXCEEDED.value]))

    def test_instruction_and_answer(self):
        req = self.request()
        inp, al = self.build(req)
        text = leader._instruction(req, al, "/in", inp["in_files"], inp["docs"], 1, 0, [])
        self.assertIn(instructions.LIMIT_REACHED_SECTION, text)
        self.assertIn("- " + L.explain("on-fail-rerun", {"used": 1}) + "\n", text)
        self.assertEqual(self.check(req, self.fit(req, TL3.needs("once-more", note="the fixture path is wrong"))), [])
        self.assertNotEqual(self.check(req, self.fit(req, TL3.needs("split"))), [])
        self.assertEqual(self.check(req, self.fit(req, TL3.needs("escalate", reason="repeated-failure",
                                                                 recommendation=TL3.rec("replan")))), [])

    def test_a_request_without_its_limit(self):
        req = self.request()
        req.limit_reached = None
        with self.assertRaises(leader.LeaderError):
            self.build(req)


# --- the replay variant -----------------------------------------------------------------------------------------------

class ReplayVariant(unittest.TestCase):
    """replay variant leader-limits: a recorded counted needs_leader session becomes the switch-on call — byte for
    byte the instruction leader._instruction writes with the switch."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def call(self, situation, config, cond="base", step="test"):
        proc, state, kw = TL._cell(situation, cond)
        state["leader_calls"] = [{"counted": True}] * 2
        al = leader.allowed_answers(situation, state, proc, step, stage=4, **kw)
        r = types.SimpleNamespace(situation=situation, paths=types.SimpleNamespace(issue=7), step=step, stage=4,
                                  disclosure=None, config=config, kind="leader", state=state,
                                  soft_acknowledged=kw["soft_acknowledged"], limit_reached=None)
        text = leader._instruction(r, al, "/rec/7/runs/leader/1/in", ["leader-input.json"], [], 1, 0, [])
        return text, {"stage": 4, "situation": situation, "allowed": al.to_json(), "counters": leader._counters(r)}

    def session(self, text, inp):
        import json
        in_dir = os.path.join(tempfile.mkdtemp(dir=self._tmp.name), "in")
        os.makedirs(in_dir)
        with open(os.path.join(in_dir, "leader-input.json"), "w", encoding="utf-8") as f:
            f.write(json.dumps(inp) + "\n")
        return {"instruction": text}, in_dir

    def test_counted_sessions_become_the_switch_on_call(self):
        from gxengine import replay_variants as V
        for sit, step in ((SR.ON_FAIL_EXCEEDED.value, "test"), (SR.SOFT_BUDGET.value, "test"),
                          (SR.BLOCKED.value, "design"), (SR.SESSION_LIMIT.value, "implement")):
            with self.subTest(situation=sit):
                off, inp = self.call(sit, OFF, step=step)
                on, _ = self.call(sit, ON, step=step)
                self.assertNotEqual(off, on)
                got, _ = V.get("leader-limits")(*self.session(off, inp))
                self.assertEqual(got["instruction"], on)

    def test_not_applicable(self):
        from gxengine import replay_variants as V
        off, inp = self.call(SR.ON_FAIL_EXCEEDED.value, OFF, cond="on-fail-rerun-used")
        cases = [(off, inp, "limit-reached call"),
                 (off, dict(inp, stage=2), "stage 3+"),
                 (off, dict(inp, situation=SR.DONE_GATE.value), "stage 3+"),
                 (off, dict(inp, situation=SR.STEP_ADD_LIMIT.value), "limit-reached call")]
        on, inp2 = self.call(SR.BLOCKED.value, ON, step="design")
        cases.append((on, inp2, "Limits section"))
        for text, data, why in cases:
            with self.subTest(why=why), self.assertRaisesRegex(V.VariantError, why):
                V.get("leader-limits")(*self.session(text, data))


if __name__ == "__main__":
    unittest.main()
