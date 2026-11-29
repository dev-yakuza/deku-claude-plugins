"""1.0.4 (D1, user decision): checks a person runs outside the engine.

The repository settings may register kinds of check a PERSON runs (`outside_checks`: a debug APK size, an e2e
browser run, an external network check). An acceptance criterion only such a check proves, and that the sandbox
cannot run, does not stop the Issue: the role reports it in its result (`outside_checks`), the engine records it
(state.outside_checks), the done-gate may call that AC `manual` without a checklist item, and the pull request lists
it with the command. Nothing registered (the default) = the result schema has no such field: everything is as
before (no evidence, no pass)."""

import copy
import types
import unittest

from gxengine import codes, driver, instructions, leader, prbody, results, schema
from gxengine.repoconfig import ConfigError
from tests import test_leader_stage3 as L3
from tests import test_repoconfig as TR

APK = {"name": "apk-size", "what": "debug APK size under 60 MB", "cmd": "flutter build apk --debug && ls -l build/app"}


def cfg(*checks):
    raw = TR.example()
    if checks:
        raw["outside_checks"] = [dict(c) for c in checks]
    return TR.load(raw)


class Settings(unittest.TestCase):
    def test_default_is_empty(self):
        self.assertEqual(cfg().outside_checks(), [])

    def test_registered(self):
        self.assertEqual(cfg(APK).outside_checks(), [APK])

    def test_bad_entries_are_refused(self):
        for bad in (dict(APK, name="Apk Size"), {"name": "x", "what": "w"}, dict(APK, cmd=""), dict(APK, extra=1)):
            with self.subTest(bad=bad), self.assertRaises(ConfigError):
                cfg(bad)
        with self.assertRaises(ConfigError):
            cfg(APK, dict(APK, what="again"))


class ResultSchema(unittest.TestCase):
    def test_nothing_registered_is_the_schema_of_before(self):
        for kind in ("work", "review"):
            sch = results.result_schema(kind, 3, ["fix-discovery"])
            self.assertNotIn("outside_checks", sch["properties"])
            self.assertNotIn("outside_checks", sch["required"])
            self.assertEqual(sch, results.result_schema(kind, 3, ["fix-discovery"], []))

    def test_registered_names_only(self):
        sch = results.result_schema("work", 3, [], ["apk-size"])
        self.assertIn("outside_checks", sch["required"])
        self.assertEqual(sch["properties"]["outside_checks"]["items"]["properties"]["check"]["enum"], ["apk-size"])
        schema.check_schema(sch)
        res = {"status": "done", "outputs": [], "blocked_by": None, "discoveries": [], "note": "n",
               "irreversible": [], "golden_reasons": [],
               "outside_checks": [{"check": "apk-size", "acs": [2], "note": "size of the debug APK"}]}
        self.assertEqual(results.validate_result(res, "work", 3, [], ["apk-size"]), [])
        self.assertTrue(results.validate_result(res, "work", 3, [], ["e2e-browser"]))       # not registered
        self.assertTrue(results.validate_result(res, "work", 3, [], []))                    # no such field
        # the structured-output subset has no minItems: an entry without an AC passes the schema and is
        # dropped when recorded (Recording below)
        self.assertEqual(results.validate_result(dict(res, outside_checks=[{"check": "apk-size", "acs": [],
                                                                            "note": ""}]), "work", 3, [], ["apk-size"]), [])


class Instruction(unittest.TestCase):
    STEP = {"id": "implement", "kind": "role", "name": "developer"}

    def text(self, **kw):
        return instructions.build_instruction(self.STEP, {"issue": 7, "attempt": 1, "role": "developer",
                                                          "role_class": "work", "inputs": [], "outputs": []},
                                              stage=3, **kw)

    def test_section_only_when_registered(self):
        self.assertNotIn("outside the engine", self.text())
        t = self.text(outside_checks=[APK])
        self.assertIn("### Checks a person runs outside the engine", t)
        self.assertIn("`apk-size` — debug APK size under 60 MB", t)
        self.assertIn("do not stop as `blocked`", t)
        self.assertIn("never passes without evidence", t)

    def test_not_before_stage_3(self):
        with self.assertRaises(ValueError):
            instructions.build_instruction(self.STEP, {"issue": 7, "role": "developer", "role_class": "work"},
                                           stage=2, outside_checks=[APK])


def fake_env(config):
    logged = []
    env = types.SimpleNamespace(config=config, state={}, log=lambda *a, **k: logged.append((a, k)))
    return env, logged


class Recording(unittest.TestCase):
    def test_a_registered_check_is_recorded_with_its_command(self):
        env, logged = fake_env(cfg(APK))
        step = types.SimpleNamespace(id="implement")
        driver._record_outside_checks(env, step, 2, [
            {"check": "apk-size", "acs": [3, 2, 2], "note": "first"},
            {"check": "e2e-browser", "acs": [1], "note": "not registered"},
            {"check": "apk-size", "acs": [], "note": "no AC"}])
        self.assertEqual(env.state["outside_checks"], [
            {"check": "apk-size", "what": APK["what"], "cmd": APK["cmd"], "acs": [2, 3], "note": "first",
             "step": "implement", "attempt": 2}])
        self.assertEqual(len(logged), 1)
        driver._record_outside_checks(env, step, 3, [{"check": "apk-size", "acs": [2, 3], "note": "again"}])
        self.assertEqual([r["note"] for r in env.state["outside_checks"]], ["again"])         # same pair: replaced
        self.assertEqual(driver.outside_check_acs(env.state), {2, 3})

    def test_nothing_registered_records_nothing(self):
        env, _ = fake_env(cfg())
        driver._record_outside_checks(env, types.SimpleNamespace(id="qa"), 1, [{"check": "apk-size", "acs": [1],
                                                                                 "note": ""}])
        self.assertEqual(env.state["outside_checks"], [])


ROW = {"check": "apk-size", "what": APK["what"], "cmd": APK["cmd"], "acs": [2], "note": "size", "step": "implement",
       "attempt": 1}


class DoneGate(L3.Stage3Case):
    def test_leader_input_and_manual_reference(self):
        w = L3.dg_world(self.tmp)
        req = L3.dg_request(w)
        before = leader.manual_refs(req)
        self.assertNotIn("outside_checks", self.build(req)[0]["done_gate"])
        w.state["outside_checks"] = [dict(ROW)]
        req = L3.dg_request(w)
        g = self.build(req)[0]["done_gate"]
        self.assertEqual(g["outside_checks"], [{k: ROW[k] for k in ("check", "what", "cmd", "acs", "note", "step")}])
        self.assertEqual(leader.manual_refs(req), set(before or ()) | {2})


class PrBody(unittest.TestCase):
    def test_lines(self):
        self.assertEqual(prbody.outside_check_lines({}), [])
        self.assertEqual(prbody.outside_check_lines({"outside_checks": [dict(ROW, cmd="a `b`")]}), [
            "- [ ] AC #2 — debug APK size under 60 MB (`apk-size`): `a 'b'` — size (implement)"])

    def test_section_in_the_body(self):
        from tests import test_prbody as TP
        proc, state, fb, res, c, qa, an, lead = TP.scenario_bug()
        state = copy.deepcopy(state)
        state["outside_checks"] = [dict(ROW)]
        body = prbody.build(proc, state, fb, res, c, qa, an, leader=lead,
                            stage3={"is_private": True, "dry_run": False, "followups": None})
        self.assertIn("엔진 밖에서 사람이 확인할 것", body)
        self.assertIn("- [ ] AC #2 — debug APK size under 60 MB (`apk-size`)", body)
        del state["outside_checks"]
        self.assertNotIn("엔진 밖에서 사람이 확인할 것", prbody.build(proc, state, fb, res, c, qa, an, leader=lead,
                                                          stage3={"is_private": True, "dry_run": False,
                                                                  "followups": None}))


if __name__ == "__main__":
    unittest.main()
