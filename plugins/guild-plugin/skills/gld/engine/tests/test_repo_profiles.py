"""1.2.0 R3 wiring (ops/v120-r3-l3-report.md §A 1, v120-r2-report.md risk 1): the engine reads a role from its
repository profile (`.claude/guild/roles/<role>.md` at the base SHA, written by `init profiles`) before the plugin's —
the model, the session budget and where the role text is. Class and tools stay the plugin's.

Golden   no repository profile, a role file of before at that path, or a repository profile that is the plugin's
         (init profiles' first write): every role session of a stage-4 run is byte for byte the one of before.
Repo     a repository profile's model, budget and text reach the session; a broken one stops the start (fail closed);
         one that names another class is refused.
Session  run_session takes the repository budget the driver passes, never a bad one.
"""
import json
import os
import types
import unittest
from unittest import mock

from gxengine import codes, driver, initharness, ladder, roles, session
from tests import a_layout
from tests import s3_world as S
from tests import test_stage4_wiring as T4

DEV = roles.repo_path("developer")
LEAD = roles.repo_path("tech-lead")
INIT = {roles.repo_path(r): initharness.profile_text(r)[0] for r in ("developer", "tech-lead", "tester")}


def _head(role, **over):
    head, _ = roles.split(initharness.profile_text(role)[0], role)
    head.update(over)
    return head


def _text(head, body=""):
    return roles.HEAD + json.dumps(head, indent=2) + roles.END + body


def _run(extra, features=None):
    """({step: [RenderInput]}, {step: [run_session kwargs]}, the world) of a stage-4 feature run whose base has
    `extra`."""

    class Spy(S.FakeSession):
        def run_session(self, inp, attempt_dir, base_env, **kw):
            got = super().run_session(inp, attempt_dir, base_env, **kw)
            self.calls[-1]["inp"] = inp
            self.calls[-1]["kw"] = kw
            return got

    class World(T4.Stage4World):
        def runTest(self):
            pass

        def setUp(self):
            self.cfg = S.config(features=features or {"disclosure": True})
            self.extra = extra
            super().setUp()

    w = World()
    w.setUp()
    try:
        sess = Spy(w.w, w.actions())
        got = w.run4(w.leader(), session=sess)
        inps, kws = {}, {}
        for c in sess.calls:
            if "inp" in c:
                inps.setdefault(c["inp"].step, []).append(c["inp"])
                kws.setdefault(c["inp"].step, []).append(c["kw"])
        tmp = w._tmp.name
        for inp in [i for v in inps.values() for i in v]:           # the world's temporary folder, in both forms
            inp.instruction = inp.instruction.replace(os.path.realpath(tmp), "<tmp>").replace(tmp, "<tmp>")
        return got, inps, kws, w.state()
    finally:
        w.doCleanups()


def _session_fields(inp):
    return {k: getattr(inp, k) for k in ("role", "role_class", "model", "effort", "tools", "max_budget_usd",
                                         "instruction", "system_prompt", "json_schema")}


class Golden(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.none = _run({})
        cls.init = _run(dict(INIT))
        cls.before = _run({DEV: "---\nname: developer\n---\nA role file of before.\n"})

    def test_a_run_without_one_is_the_run_of_before(self):
        rc, inps, kws, _ = self.none
        self.assertEqual(rc, 0)
        self.assertTrue({"design", "implement", "review"} <= set(inps))
        for step, got in inps.items():
            with self.subTest(step=step):
                p = roles.plugin(got[0].role, 4)
                self.assertEqual(tuple(got[0].tools), roles.session_tools(p))      # R4b: code mode off
                self.assertEqual(got[0].max_budget_usd, roles.session_budget_table(4)[got[0].role])
                self.assertNotIn("budget", kws[step][0])          # the call of before: the table's cap

    def test_the_plugin_s_profile_in_the_repository_changes_nothing(self):
        for name, run in (("init profiles", self.init), ("a role file of before", self.before)):
            for step, got in self.none[1].items():
                with self.subTest(run=name, step=step):
                    self.assertEqual([_session_fields(i) for i in run[1][step]], [_session_fields(i) for i in got])
            self.assertEqual(run[0], 0)

    def test_the_brief_sessions_are_the_same(self):
        def sessions(state_run):
            return {s["id"]: s.get("status") for s in state_run[3]["steps"]}
        self.assertEqual(sessions(self.init), sessions(self.none))


class Repo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dev = _text(_head("developer", model={"default": ["opus", "xhigh"]}, session_budget_usd=21.5))
        lead = _text({k: v for k, v in _head("tech-lead").items() if k != "instructions"}, "You lead, here.\n")
        cls.run_ = _run({DEV: dev, LEAD: lead})

    def test_model_budget_and_text_reach_the_session(self):
        rc, inps, kws, _ = self.run_
        self.assertEqual(rc, 0)
        imp = inps["implement"][0]
        self.assertEqual((imp.model, imp.effort, imp.max_budget_usd), ("opus", "xhigh", 21.5))
        self.assertEqual(kws["implement"][0].get("budget"), 21.5)
        self.assertEqual(tuple(imp.tools), roles.plugin("developer", 4).tools, "tools stay the plugin's")
        design = inps["design"][0]
        self.assertIn("You lead, here.", design.system_prompt)
        self.assertNotIn("---json", design.system_prompt)
        self.assertEqual((design.model, design.effort), roles.plugin("tech-lead", 4).choice("design", 4))
        self.assertNotIn("budget", kws["review"][0], "a role without a repository profile: the call of before")


class Driver(unittest.TestCase):
    """_profile / _role_body / _model_effort with a blob reader (no world)."""

    def patch(self, files):
        return mock.patch.object(driver, "_blob_text", side_effect=lambda ctx, rev, path: files.get(path))

    def test_broken_or_other_class_is_refused(self):
        bad = {DEV: "---json\n{not json\n---\n"}
        other = {LEAD: _text(_head("tech-lead", **{"class": "work"}, tools=["Read", "Write"]))}
        for files, why in ((bad, "does not parse"), (other, "is not the plugin's")):
            with self.subTest(why=why), self.patch(files):
                role = "developer" if DEV in files else "tech-lead"
                with self.assertRaisesRegex(driver.Refused, why):
                    driver._profile(None, "b" * 40, role, 4)

    def test_a_broken_profile_is_a_start_problem(self):
        step = types.SimpleNamespace(kind=codes.StepKind.ROLE.value, name="developer", id="implement",
                                     is_review=False, checks=[])
        with self.patch({DEV: "---json\n{not json\n---\n"}):
            got = driver._role_problems(None, "b" * 40, [step], 2)
        self.assertEqual(len(got), 1)
        self.assertIn("role profile", got[0])

    def test_role_body(self):
        files = {DEV: _text(_head("developer", instructions=".claude/roles/dev.md")), ".claude/roles/dev.md": "Dev.\n"}
        with self.patch(files), mock.patch.object(driver, "_blob_sha", return_value="s"):
            self.assertEqual(driver._role_body(None, "b" * 40, "developer", stage=4), ("Dev.\n", ".claude/roles/dev.md", "s"))
            self.assertEqual(driver._role_body(None, "b" * 40, "developer"), ("Dev.\n", ".claude/roles/dev.md", "s"))
        with self.patch({".claude/agents/developer.md": "Of before.\n"}), \
                mock.patch.object(driver, "_blob_sha", return_value="s"):
            self.assertEqual(driver._role_body(None, "b" * 40, "developer", stage=4),
                             ("Of before.\n", ".claude/agents/developer.md", "s"))

    def test_a_role_the_plugin_has_no_profile_of(self):
        with self.patch({roles.repo_path("writer"): _text(dict(_head("tester"), role="writer"))}):
            self.assertIsNone(driver._profile(None, "b" * 40, "writer", 4))

    def test_model_effort_stages_1_2(self):
        step = types.SimpleNamespace(name="developer", id="implement", is_review=False)
        repo = roles.parse(_text(_head("developer", model={"default": ["haiku", "low"]})), DEV, roles.REPO, "developer")
        self.assertEqual(driver._model_effort(step, repo), ("haiku", "low"))
        self.assertEqual(driver._model_effort(step), roles.plugin("developer").choice("implement", 1))


class Ladder(unittest.TestCase):
    def test_the_profile_is_the_same_lookup_as_the_table(self):
        for stage in (3, 4):
            for role, p in roles.plugin_profiles().items():
                if not p.exists_in(stage) or role == "leader":
                    continue
                for sid, checks in [(ph, []) for ph in p.model["phases"]] + [("x-step", []), ("x-review", ["c"])]:
                    step = types.SimpleNamespace(kind=codes.StepKind.ROLE.value, name=role, id=sid, checks=checks)
                    with self.subTest(stage=stage, role=role, step=sid):
                        try:
                            want = ladder.base_choice(step, stage, {})
                        except ladder.LadderError:
                            with self.assertRaises(ladder.LadderError):
                                ladder.base_choice(step, stage, {}, p)
                            continue
                        self.assertEqual(ladder.base_choice(step, stage, {}, p), want)

    def test_an_override_still_wins(self):
        p = roles.plugin("developer", 3)
        step = types.SimpleNamespace(kind=codes.StepKind.ROLE.value, name="developer", id="implement", checks=[])
        o = {"implement": {"model": "opus", "effort": "max", "layer": codes.ModelLayer.PLAN.value}}
        self.assertEqual(ladder.base_choice(step, 3, o, p)["layer"], codes.ModelLayer.PLAN.value)


class Replay(unittest.TestCase):
    def test_a_profile_s_own_text_is_the_body(self):
        from gxengine import replay
        prof = _text({k: v for k, v in _head("tech-lead").items() if k != "instructions"}, "You lead, here.\n")
        blobs = {"p": prof}
        brief = {"role": "tech-lead", "system_prompt_sources": [{"path": LEAD, "blob": "p"}]}
        rb = types.SimpleNamespace(differences=[], stop=lambda *a: None)
        with mock.patch.object(replay, "_blob_text", side_effect=lambda checkout, sha, environ=None: blobs[sha]):
            got = replay._system_prompt(brief, "/x", rb, {})
        self.assertIn("You lead, here.", got)
        self.assertNotIn("---json", got)


class Session(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.lay = a_layout.Layout(self._tmp.name)

    def run_(self, max_usd, budget):
        inp = self.lay.role_input("implement", "developer", budget=max_usd)
        return session.run_session(inp, self.lay.attempt_dir("implement", 1), {}, claude_bin="/nonexistent",
                                   budget=budget)

    def test_a_bad_budget_is_no_session(self):
        for b in (0, -1, True, "3"):
            with self.subTest(budget=b), self.assertRaisesRegex(session.SessionError, "repository profile budget"):
                self.run_(21.5, b)

    def test_the_cap_must_be_the_repository_s(self):
        with self.assertRaisesRegex(session.SessionError, "!= the 'developer' budget 21.5"):
            self.run_(15.0, 21.5)
        with self.assertRaises(Exception) as e:          # past the budget check: what fails next is not the budget
            self.run_(21.5, 21.5)
        self.assertNotIn("budget", str(e.exception))


if __name__ == "__main__":
    unittest.main()
