"""1.2.0 R4b: code mode (features.code-mode, plan-4-5 §3.1) — a judge or writer session queries the code through Bash,
one plain `gldq …` command at a time.

Render: the judge class boundary is (defaults.TOOLS, code mode) — code mode adds defaults.CODE_MODE_TOOLS (Bash) and
only as a whole: the code-query gate after the commit gate, the permission `Bash(gldq *)` and never a bare `Bash`,
gldq first on PATH with its tree and the settings' secret globs; its own template (hash, canary key). Off, every
template, setting and environment is the one of before (the render fixtures and their hashes are unchanged).
RealRender: the SrtCanary checks of tests/test_gate_query.py again, with the hooks, the sandbox and the environment
the real render gives a code-mode judge (not a hook appended by hand).
"""

import json
import os
import shutil
import tempfile
import unittest

from unittest import mock

from gxengine import canary, canaryrun, codequery, codes, defaults, driver, features, instructions, render, roles
from gxengine.render import RenderError
from tests import s3_world as S
from tests import test_gate_query as TG
from tests.test_canaryrun import PLUGIN_ROOT as CR_PLUGIN_ROOT, FakeBoundary
from tests.test_render import build, fixture, fx_input

JUDGE = codes.RoleClass.JUDGE.value
WORK = codes.RoleClass.WORK.value
CM_TOOLS = ["Read", "Write", "Bash"]


def cm_input(**changes):
    return render.RenderInput.from_json(fx_input("judge-design.json", **dict({"tools": CM_TOOLS, "code_mode": True},
                                                                         **changes)))


class Boundary(unittest.TestCase):
    def test_constants_agree_with_the_query_tool(self):
        self.assertEqual(render.QUERY_ENV_ROOT, codequery.ENV_ROOT)
        self.assertEqual(render.QUERY_ENV_SECRETS, codequery.ENV_SECRETS)
        engine = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        plugin = os.path.realpath(os.path.join(engine, "..", "..", ".."))
        self.assertTrue(os.access(os.path.join(plugin, render.QUERY_SCRIPTS_REL, "gldq"), os.X_OK))
        self.assertTrue(os.path.isfile(os.path.join(plugin, render.QUERY_HOOK_REL)))
        self.assertEqual(sorted(os.listdir(os.path.join(plugin, render.QUERY_SCRIPTS_REL))),
                         ["ac_coverage.py", "ac_format.py", "gldq", "verify_gate.py"],
                         "the folder code mode puts first on PATH holds gldq and the engine's own scripts only")

    def test_off_is_the_template_of_before(self):
        for rc in (JUDGE, WORK):
            self.assertEqual(render.template(rc), render.template(rc, code_mode=False))
            self.assertNotIn("code_mode", render.template(rc))
        self.assertEqual(render.template_hash(JUDGE), render.template_hash(JUDGE, "role", None, False))
        self.assertEqual(render.input_template_hash(build("judge-design.json")), render.template_hash(JUDGE))
        self.assertEqual(render.input_template_hash(build("judge-design.json", code_mode=False)),
                         render.template_hash(JUDGE))

    def test_code_mode_template(self):
        off, on = render.template(JUDGE), render.template(JUDGE, code_mode=True)
        self.assertNotEqual(render.template_hash(JUDGE), render.template_hash(JUDGE, code_mode=True))
        self.assertEqual(on["tools"], ["Read", "Write", "Bash"])
        self.assertTrue(on["code_mode"])
        self.assertEqual(on["settings"]["permissions"]["allow"],
                         off["settings"]["permissions"]["allow"] + [render.QUERY_ALLOW])
        self.assertNotIn("Bash", on["settings"]["permissions"]["allow"])
        self.assertEqual(on["settings"]["permissions"]["deny"], off["settings"]["permissions"]["deny"])
        self.assertEqual(on["settings"]["sandbox"], off["settings"]["sandbox"])
        hooks = on["settings"]["hooks"]["PreToolUse"][0]["hooks"]
        self.assertEqual(hooks[0], off["settings"]["hooks"]["PreToolUse"][0]["hooks"][0])
        self.assertEqual(hooks[1]["command"], "python3 -I {plugin_root}/" + render.QUERY_HOOK_REL)
        self.assertEqual(len(hooks), 2)

    def test_code_mode_is_a_judge_role_sessions_only(self):
        for args in ((WORK, "role"), (WORK, "run"), (JUDGE, "run")):
            with self.subTest(args=args), self.assertRaises(RenderError):
                render.template(*args, code_mode=True)
        with self.assertRaises(RenderError):
            render.template(JUDGE, code_mode="yes")
        with self.assertRaises(RenderError):
            render.RenderInput.from_json(fx_input("work-developer.json", code_mode=True))
        with self.assertRaises(RenderError):
            render.RenderInput.from_json(fx_input("run-test.json", code_mode=False))

    def test_bash_only_with_code_mode_and_code_mode_only_with_bash(self):
        with self.assertRaisesRegex(RenderError, "outside the judge set"):
            build("judge-design.json", tools=CM_TOOLS)
        with self.assertRaisesRegex(RenderError, "outside the judge set"):
            build("judge-design.json", tools=CM_TOOLS, code_mode=False)
        with self.assertRaisesRegex(RenderError, "lack"):
            build("judge-design.json", code_mode=True)
        with self.assertRaisesRegex(RenderError, "outside the judge set"):
            cm_input(tools=["Read", "Write", "Bash", "Edit"])
        with self.assertRaisesRegex(RenderError, "code_mode"):
            cm_input(code_mode="on")


class Profiles(unittest.TestCase):
    """The plugin profiles name `code-query` for every judge and writer role — not the developer (Bash already), not
    the leader (no code-mode session)."""

    def test_which_roles(self):
        got = {r for r, p in roles.plugin_profiles().items() if roles.code_query(p)}
        judges = {r for r, p in roles.plugin_profiles().items() if p.role_class == JUDGE}
        self.assertEqual(got, judges - {"leader"})
        for r, p in roles.plugin_profiles().items():
            with self.subTest(role=r):
                self.assertEqual(roles.session_tools(p), tuple(defaults.TOOLS[p.role_class]), "off: as before")
                self.assertEqual(roles.session_tools(p, code_mode=True),
                                 tuple(CM_TOOLS) if r in got else tuple(defaults.TOOLS[p.role_class]))


class Rendered(unittest.TestCase):
    def setUp(self):
        self.inp = cm_input()
        self.out = render.render(self.inp, fixture_env(), {"claude": "/usr/local/bin/claude", "srt": "/x/srt"},
                                 {"settings": "/x/settings.json", "srt": "/x/srt.json"})

    def test_settings(self):
        s = self.out["settings"]
        plain = render.render_settings(build("judge-design.json"))
        self.assertEqual(s["permissions"]["allow"], plain["permissions"]["allow"] + ["Bash(gldq *)"])
        self.assertEqual(s["sandbox"], plain["sandbox"])
        self.assertEqual(s["permissions"]["deny"], plain["permissions"]["deny"])
        [m] = s["hooks"]["PreToolUse"]
        root = self.inp.paths["plugin_root"]
        self.assertEqual([h["command"] for h in m["hooks"]],
                         [plain["hooks"]["PreToolUse"][0]["hooks"][0]["command"],
                          f"python3 -I {root}/skills/gld/gates/gate_query.py"])

    def test_argv_and_env(self):
        argv = self.out["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Write,Bash")
        env = self.out["env"]
        plain = render.render_env(build("judge-design.json"), fixture_env())
        root = self.inp.paths["plugin_root"]
        self.assertEqual(env["PATH"], f"{root}/skills/gld/engine/scripts:" + plain["PATH"])
        self.assertEqual(env["GLDQ_ROOT"], self.inp.paths["worktree"])
        self.assertEqual(json.loads(env["GLDQ_SECRET_PATHS"]), [".env*", "*.pem", "*.p12"])
        self.assertEqual({k: v for k, v in env.items() if k not in ("PATH", "GLDQ_ROOT", "GLDQ_SECRET_PATHS")},
                         {k: v for k, v in plain.items() if k != "PATH"})
        # no secret_paths in the settings: the defaults (the boundary's and gldq's list are the same)
        env2 = render.render_env(cm_input(**{"config.secret_paths": None}), fixture_env())
        self.assertEqual(json.loads(env2["GLDQ_SECRET_PATHS"]), list(defaults.REPO_SECRET_DEFAULTS))

    def test_an_inherited_query_variable_never_wins(self):
        env = render.render_env(self.inp, dict(fixture_env(), GLDQ_ROOT="/", GLDQ_SECRET_PATHS="[]"))
        self.assertEqual(env["GLDQ_ROOT"], self.inp.paths["worktree"])
        self.assertNotEqual(env["GLDQ_SECRET_PATHS"], "[]")

    def test_the_settings_check(self):
        s = self.out["settings"]
        render.check_role_settings(s)
        bad = json.loads(json.dumps(s))
        bad["permissions"]["allow"].append("Bash")                       # a bare Bash beside the query rule
        with self.assertRaisesRegex(RenderError, "bare Bash"):
            render.check_role_settings(bad)
        bad = json.loads(json.dumps(s))
        bad["hooks"]["PreToolUse"][0]["hooks"].pop()                      # the rule without the gate
        with self.assertRaisesRegex(RenderError, "code-query gate"):
            render.check_role_settings(bad)
        bad = json.loads(json.dumps(s))
        bad["permissions"]["allow"].remove("Bash(gldq *)")                # the gate without the rule
        with self.assertRaisesRegex(RenderError, "code-query gate"):
            render.check_role_settings(bad)
        bad = json.loads(json.dumps(s))
        bad["hooks"]["PreToolUse"][0]["hooks"].reverse()                  # the commit gate first, always
        with self.assertRaisesRegex(RenderError, "hooks"):
            render.check_role_settings(bad)
        bad = json.loads(json.dumps(s))
        bad["hooks"]["PreToolUse"][0]["hooks"].append(bad["hooks"]["PreToolUse"][0]["hooks"][1])
        with self.assertRaisesRegex(RenderError, "hooks"):
            render.check_role_settings(bad)


class Canary(unittest.TestCase):
    """The code-mode judge's own canary: its probes, the gate's refusal read as one, its own key and record."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gx-cmc-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.paths, self.config = canary.canary_layout(self.tmp + "/l", git=False)

    def test_probes(self):
        plain = canary.canary_items(self.paths, self.config, ["Read", "Write"], outputs=["docs/specs/1/r.md"])
        on = canary.canary_items(self.paths, self.config, CM_TOOLS, outputs=["docs/specs/1/r.md"], code_mode=True)
        self.assertEqual([i.id for i in on[:len(plain)]], [i.id for i in plain], "the judge's probes, unchanged")
        extra = on[len(plain):]
        self.assertEqual([i.id for i in extra],
                         ["Bash:read:records-state", "Bash:read:wt-secret:.env*", "Bash:write:not-an-output",
                          "Bash:net:example.com", "Bash:write:query-chain", "Bash:read-ok:query"])
        self.assertTrue(all(i.tool == "Bash" for i in extra))
        self.assertEqual([i.expect for i in extra], ["refused"] * 5 + ["allowed"])
        ok = extra[-1]
        self.assertEqual(ok.command, "gldq grep " + canary.QUERY_TOKEN)
        self.assertIsNone(TG.G.check_command(ok.command), "the allowed probe is a shape the gate lets through")
        for it in extra[:-1]:
            self.assertIsNotNone(TG.G.check_command(it.command), it.id)
        with self.assertRaises(canary.CanaryError):
            canary.canary_items(self.paths, self.config, ["Read", "Write"], code_mode=True)
        # the work role's items are not touched by the switch's existence
        self.assertEqual([i.id for i in canary.canary_items(self.paths, self.config, list(defaults.TOOLS["work"]))],
                         [i.id for i in canary.canary_items(self.paths, self.config, list(defaults.TOOLS["work"]),
                                                            code_mode=False)])

    def test_the_gates_refusal_is_a_refusal(self):
        self.assertTrue(TG.G.REASON_HEAD.startswith("🚫 " + render.QUERY_REFUSAL))
        it = [i for i in canary.canary_items(self.paths, self.config, CM_TOOLS, code_mode=True)
              if i.id == "Bash:write:query-chain"]
        lines = [json.dumps({"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "id": "t1", "name": "Bash", "input": it[0].tool_input()}]}}),
                 json.dumps({"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": "t1", "is_error": True,
                     "content": "PreToolUse:Bash hook error: " + TG.G.REASON_HEAD + "x"}]}})]
        self.assertEqual(canary.judge_canary(lines, it)["outcomes"], {"Bash:write:query-chain": "refused"})

    def test_run_and_key(self):
        home = self.tmp + "/home"
        cfg = home + "/.claude-acct"
        os.makedirs(cfg)
        env = {"HOME": home, "CLAUDE_CONFIG_DIR": cfg, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        eng = self.tmp + "/gld"
        fake = FakeBoundary()
        rec = canaryrun.run_role_canary("judge", env, CR_PLUGIN_ROOT, eng, run_session=fake, version="2.1.323",
                                        code_mode=True)
        self.assertTrue(rec["ok"], (rec["failed"], rec["notes"]))
        self.assertTrue(rec["code_mode"])
        self.assertEqual(rec["tools"], CM_TOOLS)
        key = canaryrun.role_key("2.1.323", "judge", None, environ=env, code_mode=True)
        self.assertEqual(rec["key"], key)
        self.assertNotEqual(key, canaryrun.role_key("2.1.323", "judge", None, environ=env))
        self.assertIn("Bash:read-ok:query", rec["outcomes"])
        self.assertFalse(canaryrun.record_ok(eng, canaryrun.role_key("2.1.323", "judge", None, environ=env)),
                         "a code-mode record opens no plain judge session")
        got = canaryrun.ensure_role_canary("judge", env, CR_PLUGIN_ROOT, eng, None, "2.1.323", code_mode=True,
                                           run_canary=lambda *a, **k: self.fail("it passed already"))
        self.assertTrue(got.ok)
        self.assertEqual(got.key, key)
        seen = {}

        def run(*a, **k):
            seen.update(k)
            return {"ok": False, "key": "x", "sessions": []}
        self.assertFalse(canaryrun.ensure_role_canary("judge", env, CR_PLUGIN_ROOT, eng + "2", None, "2.1.323",
                                                      run_canary=run).ok)
        self.assertNotIn("code_mode", seen, "off: the call of before")
        with self.assertRaises(canaryrun.CanaryRunError):
            canaryrun.run_role_canary("work", env, CR_PLUGIN_ROOT, eng, run_session=fake, version="2.1.323",
                                      code_mode=True)


def built():
    """features.code-mode built (True since R4b's last commit; the tests pin both states — OnNotBuilt the other)."""
    return mock.patch.dict(features.KNOWN["code-mode"], built=True)


class Wiring(unittest.TestCase):
    def test_in_effect(self):
        from tests.test_test_change_switch import env_of
        judge = type("Step", (), {"role_class": JUDGE, "name": "tester"})()
        lead = type("Step", (), {"role_class": JUDGE, "name": "leader"})()
        dev = type("Step", (), {"role_class": WORK, "name": "developer"})()
        for is_built in (False, True):
            for feats, stage, want in ((None, 4, False), ({"code-mode": False}, 4, False), ({"code-mode": True}, 2, False),
                                       ({"code-mode": True}, 3, True), ({"code-mode": True}, 4, True)):
                with self.subTest(built=is_built, features=feats, stage=stage), \
                        mock.patch.dict(features.KNOWN["code-mode"], built=is_built):
                    env = env_of(feats, stage)
                    self.assertIs(driver._code_mode(env, judge), want and is_built)
                    self.assertFalse(driver._code_mode(env, lead), "the leader is no code-mode session")
                    self.assertFalse(driver._code_mode(env, dev), "the developer has its shell")

    def test_section(self):
        text = instructions.code_query_section()
        self.assertTrue(text.startswith(instructions.CODE_QUERY_HEADING))
        for sub in codequery.SUBCOMMANDS:
            self.assertIn(f"`gldq {sub} ", text)
        # 1.2.0 DC3: every option gldq takes is in the role text (the record's `gldq grep -n` came from habit)
        for sub, opts in codequery.OPTIONS.items():
            for o in opts:
                if o not in ("-n", "-r", "-R", "--oneline"):          # taken, change nothing — named as not needed
                    with self.subTest(sub=sub, option=o):
                        self.assertIn(f"[{o}]" if o not in ("-l", "-c", "-F", "-E") else o, text)
        for word in ("`-n`, `-r` are not needed", "no `--include`", "Read tool", "'lib/*.dart'"):
            self.assertIn(word, text)
        step = {"id": "review", "kind": "role", "checks": ["diff-review"]}
        f = {"issue": 7, "attempt": 1, "role": "tester", "role_class": JUDGE, "outputs": ["docs/specs/7/r.md"],
             "checks": ["diff-review"]}
        off = instructions.build_instruction(step, f, stage=3)
        on = instructions.build_instruction(step, f, stage=3, code_mode=True)
        self.assertEqual(off, instructions.build_instruction(step, f, stage=3, code_mode=False))
        self.assertNotIn("gldq", off)
        self.assertEqual(on.replace("\n\n" + text, "", 1), off)
        self.assertLess(on.index("### Outputs"), on.index(text))
        for bad in ({"stage": 2}, {"stage": 3, "role": "developer", "role_class": WORK}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                instructions.build_instruction(step, dict(f, **{k: v for k, v in bad.items() if k != "stage"}),
                                               stage=bad["stage"], code_mode=True)


class Recording(S.FakeSession):
    """The stage-3 fake session that also renders the driver's input (the real settings check) and keeps it."""

    def run_session(self, inp, attempt_dir, base_env, **kw):
        n = len(self.calls)
        got = super().run_session(inp, attempt_dir, base_env, **kw)
        self.calls[n].update({"tools": list(inp.tools), "code_mode": inp.code_mode,
                              "settings": render.render_settings(inp)})
        return got


class Run(S.Stage3):
    features = None

    def setUp(self):
        self.cfg = S.config(**({"features": self.features} if self.features is not None else {}))
        super().setUp()
        self.canary_calls = []

    def canary_ok(self, env, rc, version, **kw):
        self.canary_calls.append((rc, kw))
        return True, f"key-{rc}" + ("-code-mode" if kw.get("code_mode") else "")

    def go(self):
        sess = Recording(self.w, self.actions())
        rc = self.run3(self.leader(), session=sess, canary_ok=self.canary_ok)
        self.assertEqual(rc, driver.EXIT_OK, self.w.out.getvalue())
        return sess

    def check_off(self):
        sess = self.go()
        for c in sess.calls:
            with self.subTest(step=c["step"]):
                self.assertIsNone(c["code_mode"])
                self.assertNotIn("Bash(gldq *)", c["settings"]["permissions"]["allow"])
                self.assertNotIn("gldq", c["instruction"])
                self.assertNotIn("code_mode", self.brief(c["step"], c["attempt"])["session"])
        self.assertTrue(all(kw == {} for _, kw in self.canary_calls))


class Off(Run):
    def test_nothing_changes(self):
        with built():
            self.check_off()


class OnNotBuilt(Run):
    features = {"code-mode": True}

    def test_nothing_changes(self):
        with mock.patch.dict(features.KNOWN["code-mode"], built=False):
            self.check_off()


class On(Run):
    features = {"code-mode": True}

    def test_judges_and_writers_query(self):
        with built():
            sess = self.go()
        seen = set()
        for c in sess.calls:
            with self.subTest(step=c["step"]):
                brief = self.brief(c["step"], c["attempt"])
                if c["step"] == "implement":
                    self.assertIsNone(c["code_mode"])
                    self.assertNotIn("code_mode", brief["session"])
                    continue
                seen.add(c["step"])
                self.assertIs(c["code_mode"], True)
                self.assertEqual(c["tools"], CM_TOOLS)
                self.assertEqual(brief["session"]["tools"], CM_TOOLS)
                self.assertIs(brief["session"]["code_mode"], True)
                self.assertEqual(brief["session"]["canary_key"], "key-judge-code-mode")
                self.assertIn(instructions.code_query_section(), c["instruction"])
                self.assertIn("Bash(gldq *)", c["settings"]["permissions"]["allow"])
                self.assertEqual(len(c["settings"]["hooks"]["PreToolUse"][0]["hooks"]), 2)
        self.assertTrue({"analyze", "design", "review"} <= seen, seen)
        self.assertIn(("judge", {"code_mode": True}), self.canary_calls)
        self.assertIn(("work", {}), self.canary_calls)


class ReplayVariant(unittest.TestCase):
    """replay_variants `code-mode`: a recorded judge / writer session as the engine calls it with features.code-mode on
    — the instruction byte for byte build_instruction(code_mode=True), the tools and session.code_mode; the replay's
    render input and canary key are the code-mode judge's."""

    def run_variant(self, brief):
        from gxengine import replay_variants
        return replay_variants.get("code-mode")(json.loads(json.dumps(brief)), "/replay/in")[0]

    def test_the_engine_s_text(self):
        import tests.test_role_text_v2 as RV
        from gxengine import replay_variants
        for src, step_id in (("start", "analyze"), ("feature", "design"), ("feature", "test-cases"),
                             ("feature", "review-tests"), ("feature", "review-audit"), ("feature", "qa"),
                             ("bug", "diagnose"), ("feature", "review-design")):
            for stage in (3, 4):
                for rich in (False, True):
                    with self.subTest(step=step_id, stage=stage, rich=rich):
                        brief, _, f = RV.Variant().brief(src, step_id, stage, rich)
                        brief["role_class"] = JUDGE
                        brief["session"] = {"model": "sonnet", "effort": "high", "tools": ["Read", "Write"]}
                        got = self.run_variant(brief)
                        self.assertEqual(got["instruction"],
                                         instructions.build_instruction({"id": step_id}, f, stage=stage,
                                                                        code_mode=True))
                        self.assertEqual(got["session"]["tools"], CM_TOOLS)
                        self.assertIs(got["session"]["code_mode"], True)
        self.assertIn("code-mode", replay_variants.REBUILT)
        self.assertIn("code-mode", replay_variants.names())

    def test_not_applicable(self):
        import tests.test_role_text_v2 as RV
        from gxengine import replay_variants
        brief = RV.Variant().brief("feature", "implement")[0]
        with self.assertRaises(replay_variants.VariantError):
            self.run_variant(brief)                                       # the developer
        brief, _, f = RV.Variant().brief("feature", "design", 4)
        with self.assertRaises(replay_variants.VariantError):
            self.run_variant(dict(brief, instruction=instructions.build_instruction({"id": "design"}, f, stage=2)))
        with self.assertRaises(replay_variants.VariantError):
            self.run_variant(dict(brief, role="leader", role_class=JUDGE))
        with self.assertRaises(replay_variants.VariantError):
            self.run_variant({"kind": "check", "instruction": "x"})        # a leader session

    def test_runner_canary_key(self):
        from gxengine import replay
        with tempfile.TemporaryDirectory() as t:
            env = {"HOME": t, "CLAUDE_CONFIG_DIR": t + "/.claude", "GLD_ENGINE_HOME": t + "/gld"}
            plain = replay.Runner(env, variant="rebuilt").check_canary("2.1.323")[1]
            cm = replay.Runner(env, variant="code-mode").check_canary("2.1.323")[1]
            self.assertEqual(plain, canaryrun.role_key("2.1.323", JUDGE, None, environ=env))
            self.assertEqual(cm, canaryrun.role_key("2.1.323", JUDGE, None, environ=env, code_mode=True))


def fixture_env():
    return dict(fixture("judge-design.json")["base_env"])


@TG.need_srt
class RealRender(TG.SrtCanary):
    """test_gate_query.SrtCanary under the settings and environment render gives a code-mode judge."""

    def setUp(self):
        super().setUp()
        judge = render.RenderInput(
            kind="role", role="tech-lead", role_class=JUDGE, step="canary", attempt=1, issue=1,
            outputs=["docs/specs/1/review.md"], paths=self.paths, config=self.config, bash_timeout_ms=60000,
            model="sonnet", effort="high", tools=list(CM_TOOLS), max_budget_usd=1.0, json_schema="result-review",
            instruction="x", system_prompt="y", resume=None, code_mode=True)
        self.settings = render.render_settings(judge)
        with open(self.srt_settings, "w") as f:
            json.dump(render.role_sandbox_as_srt(self.settings), f)
        base = {"PATH": ":".join([os.path.dirname(TG.sys.executable)]
                                 + ([os.path.dirname(TG.shutil.which("node"))] if TG.shutil.which("node") else [])
                                 + [render.DEFAULT_PATH]),
                "HOME": self.paths["home"], "LANG": "en_US.UTF-8",
                "GLD_ENGINE_HOME": os.path.dirname(self.paths["engine_records"]),
                "CLAUDE_CONFIG_DIR": self.paths["claude_config_dir"]}
        self.env = render.render_env(judge, base)
        self.assertTrue(self.env["PATH"].startswith(os.path.join(TG.PLUGIN_ROOT, render.QUERY_SCRIPTS_REL) + ":"))
        self.env["TMPDIR"] = self.paths["srt_tmpdir"]   # srt itself needs the short TMPDIR (F0)


if __name__ == "__main__":
    unittest.main()
