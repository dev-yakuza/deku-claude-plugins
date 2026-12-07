"""1.2.0 M3 — what a replay (R0, plan-1-2 §4.1) needs from the records: the role / leader brief names the
result schema the session really got (name + sha256 of the exact --json-schema argument + the argument
itself beside the brief), the brief's in_dir is the one written into the instruction, and records of
earlier engines without those fields still read."""

import hashlib
import json
import os
import tempfile
import unittest

from gxengine import codes, driver, instructions, render, store
from tests import c_world as W
from tests import s3_world as S
from tests import test_leader as TL

SR = codes.StopReason


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class SchemaSpy(S.FakeSession):
    """The stage-3 fake session, keeping the exact --json-schema text each call got."""

    def run_session(self, inp, attempt_dir, base_env, claude_bin="claude", limits=None, version=None, budget_key=None,
                    stage=2):
        got = super().run_session(inp, attempt_dir, base_env, claude_bin=claude_bin, limits=limits, version=version,
                                  budget_key=budget_key, stage=stage)
        self.calls[-1]["schema_text"] = inp.json_schema_text()
        self.calls[-1]["system_prompt"] = inp.system_prompt
        return got


class RoleBrief(S.Stage3):
    def test_role_brief_names_the_schema_it_was_given(self):
        sess = SchemaSpy(self.w, self.actions())
        self.ok(self.run3(self.leader(), session=sess))
        role_calls = [c for c in sess.calls if "schema_text" in c]
        self.assertTrue(role_calls)
        plugin_roles = set()
        for c in role_calls:
            b = self.brief(c["step"], c["attempt"])
            rs = b["result_schema"]
            self.assertEqual(rs["name"], codes.result_schemas(3)[b["result_kind"]], c["step"])
            self.assertEqual(rs["sha256"], sha(c["schema_text"]), c["step"])
            self.assertEqual(rs["file"], store.RESULT_SCHEMA_FILE)
            with open(self.w.paths().attempt_file(c["step"], c["attempt"], rs["file"]), "rb") as f:
                self.assertEqual(f.read(), c["schema_text"].encode("utf-8"), c["step"])
            # the in_dir the instruction names is the brief's own (a replay replaces exactly this string)
            self.assertEqual(b["in_dir"], c["in_dir"])
            self.assertIn(b["in_dir"], b["instruction"])
            self.assertEqual(c["instruction"], b["instruction"])
            store.read_brief_or_none(self.w.paths(), c["step"], c["attempt"]) or self.fail(c["step"])
            sp = b["system_prompt"]
            self.assertEqual(sp["sha256"], sha(c["system_prompt"]), c["step"])
            if sp["plugin_role_file"] is None:
                self.assertTrue(any(s["path"].startswith(".claude/") for s in b["system_prompt_sources"]), c["step"])
            else:
                plugin_roles.add(b["role"])
                self.assertEqual(sp["plugin_role_file"], {         # 1.2.0 K1: role-text-v2 on by default — its file
                    "path": instructions.plugin_role_file(b["role"], (instructions.ROLE_TEXT_V2,)),
                    "sha256": sha(instructions.default_role_file(b["role"], (instructions.ROLE_TEXT_V2,)))})
        self.assertTrue(plugin_roles, "the feature flow has a plugin-owned role (requirements-engineer)")


class RoleBriefStage2(unittest.TestCase):
    def test_stage2_role_brief_names_the_plain_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = W.World(tmp)
            seen = []
            sess = W.FakeSession(w)
            orig = sess.run_session

            def spy(inp, attempt_dir, base_env, claude_bin="claude", limits=None, version=None):
                seen.append((inp.step, inp.attempt, inp.json_schema_text()))
                return orig(inp, attempt_dir, base_env, claude_bin, limits, version)
            sess.run_session = spy
            self.assertEqual(w.run(W.units(w, session=sess, prbody=W.FakePrbody())), 0, w.out.getvalue())
            self.assertTrue(seen)
            for step, n, text in seen:
                b = store.read_brief_or_none(w.paths(), step, n)
                self.assertEqual(b["result_schema"]["name"], codes.RESULT_SCHEMAS[b["result_kind"]])
                self.assertEqual(b["result_schema"]["sha256"], sha(text))
                self.assertEqual(text, render.json_schema_text(codes.RESULT_SCHEMAS[b["result_kind"]]))
            # the engine of this run is in its engine-start line (state.plugin_version is the first run's only)
            starts = [l for l in w.log() if l["event"] == "engine-start"]
            self.assertEqual(len(starts), 1)
            self.assertEqual(starts[0]["data"]["plugin_version"], driver._plugin_version(W.PLUGIN_ROOT))
            self.assertNotEqual(starts[0]["data"]["plugin_version"], "unknown")


class LeaderBrief(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def check(self, w, brief_path, folder):
        argv = w.calls()[-1]["argv"]
        given = argv[argv.index("--json-schema") + 1]
        with open(brief_path, encoding="utf-8") as f:
            brief = json.load(f)
        rs = brief["result_schema"]
        self.assertEqual(rs["name"], brief["leader"]["schema"])
        self.assertEqual(rs["sha256"], sha(given))
        with open(os.path.join(folder, rs["file"]), "rb") as f:
            self.assertEqual(f.read(), given.encode("utf-8"))
        self.assertEqual(argv[argv.index("-p") + 1], brief["instruction"])
        self.assertIn(brief["in_dir"], brief["instruction"])
        with open(os.path.join(folder, "facts.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["session"]["provider"], "anthropic")
        return brief

    def test_check_kind_plan_gate(self):
        w = TL.plan_world(self.tmp)
        TL.leader.call(w.request(SR.PLAN_GATE.value, "check", "plan", scenarios=["l-plan-gate-plan.json"]))
        d = w.ep.attempt_dir("plan", 1)
        brief = self.check(w, os.path.join(d, "brief.json"), d)
        self.assertIsNotNone(store.read_brief_or_none(w.ep, "plan", 1))
        self.assertIsNone(brief["system_prompt"]["plugin_role_file"])          # the repository's leader.md
        self.assertEqual(brief["system_prompt"]["sha256"], sha(self.argv_value(w, "--append-system-prompt")))

    def argv_value(self, w, flag):
        argv = w.calls()[-1]["argv"]
        return argv[argv.index(flag) + 1]

    def test_plugin_leader_role_file(self):
        w = TL.World(self.tmp, procedure=TL.START, analysis=TL.analysis_text(), leader_role=False)
        w.done_upto("ac-format")
        w.set("plan", "running", attempts=0)
        TL.leader.call(w.request(SR.PLAN_GATE.value, "check", "plan", scenarios=["l-plan-gate-plan.json"]))
        d = w.ep.attempt_dir("plan", 1)
        brief = self.check(w, os.path.join(d, "brief.json"), d)
        with open(TL.leader.PLUGIN_LEADER_ROLE_FILE, encoding="utf-8") as f:
            body = f.read()
        self.assertEqual(brief["system_prompt"]["plugin_role_file"], {"path": "data/roles/leader.md",
                                                                     "sha256": sha(body)})
        self.assertEqual(brief["system_prompt"]["sha256"], sha(self.argv_value(w, "--append-system-prompt")))
        self.assertNotIn(TL.leader.LEADER_ROLE_FILE, [s["path"] for s in brief["system_prompt_sources"]])

    def test_leader_kind_folder(self):
        w = TL.blocked_world(self.tmp)
        res = TL.leader.call(w.request(SR.BLOCKED.value, "leader", "design", scenarios=["l-blocked-rerun.json"]))
        self.assertEqual(res.answer, "rerun")
        d = w.ep.leader_dir(1)
        self.check(w, w.ep.leader_file(1, "brief.json"), d)


class SessionProvider(unittest.TestCase):
    def test_role_session_facts_name_the_provider(self):
        from gxengine import defaults, facts, session
        from tests import a_layout
        from tests.helpers import fakes
        with tempfile.TemporaryDirectory() as tmp:
            lay = a_layout.Layout(tmp)
            inp = lay.role_input("design", "tech-lead", outputs=["docs/specs/42/design.md"])
            r = session.run_session(inp, lay.attempt_dir("design", 1), lay.env(scenarios=["ok-judge.json"]),
                                    claude_bin=fakes.FAKE_CLAUDE)
            s = facts.session_facts(r)
        self.assertEqual(s["provider"], defaults.SESSION_PROVIDER)
        self.assertEqual(defaults.SESSION_PROVIDER, "anthropic")


class OldRecords(unittest.TestCase):
    """A brief / facts written before M3 (no result_schema, no provider) still validates and reads."""

    def test_old_brief_and_facts_validate(self):
        from gxengine import schema
        for name, kind in (("brief.example.json", "brief"), ("brief.stage3.example.json", "brief"),
                           ("facts.example.json", "facts"), ("facts.stage3-role.example.json", "facts")):
            with open(os.path.join(os.path.dirname(__file__), "fixtures", "contracts", name), encoding="utf-8") as f:
                obj = json.load(f)
            obj.pop("result_schema", None)
            obj.pop("system_prompt", None)
            if isinstance(obj.get("session"), dict):
                obj["session"].pop("provider", None)
            self.assertEqual(list(schema.errors(obj, schema.load_schema(kind))), [], name)


if __name__ == "__main__":
    unittest.main()
