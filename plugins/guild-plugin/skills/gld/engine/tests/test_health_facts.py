"""1.4.0 H1-8: features.health-facts (v140/h1-method-health-design.md §4, §9) — off, nothing (no field, no file, no
section, no fold: the inputs of before); on, the plan-gate leader's plan_gate.health (trend, the hotspots of the paths
the Issue names), the design author's in/health.md (never a review), the done-gate leader's done_gate.health (the
changed production files against the base snapshot) kept for the work log's 「코드 건강」 fold; a failure is one line."""

import io
import json
import os
import shutil
import tempfile
import types
import unittest

from gxengine import codes, driver, features, health, healthscan, instructions, leader, prbody, schema
from gxengine import paths as pathsmod
from tests.helpers.gitrepo import GitRepo, run_git

REPO = "acme/app"


def commit_at(repo, message, day):
    when = f"{day}T12:00:00Z"
    env = dict(repo.env, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    run_git(repo.path, "add", "-A", env=env)
    run_git(repo.path, "commit", "-q", "--allow-empty", "-m", message, env=env)
    return repo.head()


def fn(name, n, indent=""):
    return f"{indent}def {name}():\n" + "".join(f"{indent}    x{i} = {i}\n" for i in range(n)) + f"{indent}    return x0\n"


def step(name="tech-lead", review=False, sid="design"):
    return types.SimpleNamespace(kind=codes.StepKind.ROLE.value, is_review=review, name=name, id=sid)


class World(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        r = self.repo = GitRepo.create(self.tmp, name="app", files={"README.md": "app\n"}, with_remote=False)
        r.write("app/__init__.py", "")
        r.write("app/core.py", "from app import util\n\n" + fn("big", 45))
        r.write("app/util.py", "def small():\n    return 1\n")
        r.write("tests/test_util.py", "from app import util\n\n\ndef test_small():\n    assert util.small() == 1\n")
        commit_at(r, "feat: start", "2026-11-01")
        r.write("app/core.py", "from app import util\n\n" + fn("big", 46))
        self.base = commit_at(r, "fix: core", "2026-12-01")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)

    def tearDown(self):
        shutil.rmtree(self.tmp, True)

    def env(self, on=True, stage=3, body="The cache in app/core.py is slow."):
        p = pathsmod.EnginePaths(self.home, REPO, 13)
        os.makedirs(p.issue_dir, exist_ok=True)
        return types.SimpleNamespace(stage=stage, config={"features": {"health-facts": True}} if on else {}, paths=p,
                                     issue=13, out=io.StringIO(), environ=dict(self.repo.env),
                                     ctx=types.SimpleNamespace(work_tree=self.repo.path, base_sha=self.base),
                                     issue_data={"title": "Speed up the cache", "body": body})

    def plan(self, env, analysis=None):
        orig = driver._spec_text
        driver._spec_text = lambda e, h, name: analysis if name == "analysis" else None
        orig_head = driver.gitops.head
        driver.gitops.head = lambda ctx: self.repo.head()
        try:
            return driver._health_plan(env), driver._health_text(env, step())
        finally:
            driver._spec_text, driver.gitops.head = orig, orig_head


class Off(World):
    def test_off_gives_nothing(self):
        self.assertFalse(features.KNOWN["health-facts"]["default"])
        for env in (self.env(on=False), self.env(stage=2)):
            self.assertEqual(self.plan(env), (None, None))
            self.assertIsNone(driver._health_done(env))
            self.assertEqual(env.out.getvalue(), "")
        self.assertFalse(os.path.exists(os.path.join(self.home, "health")))          # no scan either

    def test_leader_and_work_log_as_before(self):
        self.assertIn("health", leader._REQUEST_FIELDS)
        parts = [("x", ["**x**", "", "line"])]
        self.assertEqual(prbody._work_log_layout(parts, {}, ["h"]), prbody._work_log_layout(parts, {}, ["h"],
                                                                                              health=((), "")))
        self.assertEqual(prbody._health_lines(None), ([], ""))


class On(World):
    def test_plan_scans_the_base_once_and_names_the_hotspots(self):
        env = self.env()
        facts, text = self.plan(env)
        self.assertEqual((facts["sha"], facts["stale"], facts["paths"]), (self.base, False, 1))
        self.assertEqual([h["path"] for h in facts["hotspots"]], ["app/core.py"])
        self.assertEqual(facts["hotspots"][0]["tested"], "untested")
        self.assertEqual(facts["trend"], "no base snapshot 30–90 days before — no trend")
        hot = leader_schema()["plan_gate"]["anyOf"][1]["properties"]["health"]
        schema.validate(facts, hot)
        self.assertIn("| `app/core.py` |", text)
        self.assertIn("Code health of the paths this Issue names", text)
        self.assertEqual(len(healthscan.index_rows(self.home, REPO)), 1)
        self.plan(env)                                                            # stored: no second scan
        self.assertEqual(len(healthscan.index_rows(self.home, REPO)), 1)
        self.assertEqual(self.repo.status(), [])

    def test_the_analysis_names_paths_too_and_a_folder_counts(self):
        facts, _ = self.plan(self.env(body="nothing here"), analysis="Touches `app/core.py:3` only.")
        self.assertEqual([h["path"] for h in facts["hotspots"]], ["app/core.py"])
        snap = healthscan.load(self.home, REPO, self.base)
        self.assertEqual([h["path"] for h in health.related(snap, ["app/"], 5)], ["app/core.py", "app/util.py"])
        facts, _ = self.plan(self.env(body="nothing named"))
        self.assertEqual(facts["hotspots"], [])

    def test_only_the_design_author_gets_the_file(self):
        env = self.env()
        orig = driver._spec_text
        driver._spec_text = lambda e, h, name: None
        orig_head = driver.gitops.head
        driver.gitops.head = lambda ctx: self.repo.head()
        try:
            self.assertIsNotNone(driver._health_text(env, step()))
            self.assertIsNone(driver._health_text(env, step(review=True, sid="review-design")))
            self.assertIsNone(driver._health_text(env, step(name="developer", sid="implement")))
        finally:
            driver._spec_text, driver.gitops.head = orig, orig_head

    def test_a_slow_repository_is_not_scanned_again(self):
        env = self.env()
        old = healthscan.measure_commit(self.repo.path, REPO, self.base, self.repo.env)
        old["seconds"] = 30.0
        healthscan.save(self.home, REPO, dict(old, sha="e" * 40), health.load_rule())
        facts, text = self.plan(env)
        self.assertEqual((facts["sha"], facts["stale"]), ("e" * 40, True))
        self.assertIn("older than the base", text)
        self.assertIsNone(healthscan.load(self.home, REPO, self.base))
        self.assertIsNone(driver._health_done(env))                               # no base snapshot: no compare

    def test_a_failure_is_one_line(self):
        env = self.env()
        env.ctx.work_tree = os.path.join(self.tmp, "gone")
        self.assertEqual(self.plan(env), (None, None))
        self.assertIn("health not given (plan): HealthScanError", env.out.getvalue())

    def test_done_gate_and_the_work_log(self):
        env = self.env()
        r = self.repo
        r.git("checkout", "-q", "-b", "gld/13")
        r.write("app/core.py", "from app import util\n\n" + fn("big", 70))
        r.write("app/new.py", fn("fresh", 3))
        commit_at(r, "feat: grow", "2026-12-02")
        orig_head = driver.gitops.head
        driver.gitops.head = lambda ctx: r.head()
        try:
            facts = driver._health_done(env)
        finally:
            driver.gitops.head = orig_head
        self.assertEqual(facts["items"], [{"path": "app/core.py", "kind": "function-grew", "from": 48, "to": 72},
                                          {"path": "app/new.py", "kind": "new-untested"}])
        self.assertEqual((facts["new_cycles"], facts["changed_prod"]), ([], 2))
        schema.validate(facts, leader_schema()["done_gate"]["anyOf"][1]["properties"]["health"])
        self.assertEqual(driver._health_done_record(env), facts)
        lines, label = prbody._health_lines(facts)
        self.assertEqual(label, "2건")
        self.assertIn("| `app/core.py` | 함수가 길어짐 | 48 → 72 |", lines)
        layout = prbody._work_log_layout([], {}, ["h"], health=(lines, label))
        self.assertIn("<summary>코드 건강 — 2건</summary>", "\n".join(layout))


class Pure(unittest.TestCase):
    def snap(self, files, cycles=(), sha="a" * 40):
        rows = [{"path": p, "kind": "python", "lines": 10, "functions": 1, "long_functions": 0, "function_len_max": n,
                 "max_depth": d, "deep_lines": 0, "dup_lines": 0, "changes": 1, "fixes": 0, "review_items": 0,
                 "tested": t, "fan_in": 0, "fan_out": 0, "cycle": False, "score": 1.0} for p, n, d, t in files]
        return {"sha": sha, "date": "2026-12-01", "files": rows, "cycles": [list(c) for c in cycles]}

    def test_done_facts_boundaries(self):
        rule = health.load_rule()
        base = self.snap([("a.py", 49, 3, "tested"), ("b.py", 60, 3, "tested"), ("c.py", 10, 3, "tested")],
                         cycles=[("x.py", "y.py")])
        head = self.snap([("a.py", 50, 4, "tested"), ("b.py", 61, 5, "tested"), ("c.py", 10, 3, "tested"),
                          ("d.py", 5, 1, "tested"), ("e.py", 5, 1, "untested"), ("x.py", 1, 1, "tested"),
                          ("y.py", 1, 1, "tested")], cycles=[("x.py", "y.py"), ("c.py", "d.py")], sha="b" * 40)
        got = health.done_facts(base, head, ["a.py", "b.py", "c.py", "d.py", "e.py", "x.py", "README.md"], rule)
        self.assertEqual(got["items"], [{"path": "a.py", "kind": "function-grew", "from": 49, "to": 50},
                                        {"path": "b.py", "kind": "function-grew", "from": 60, "to": 61},
                                        {"path": "b.py", "kind": "nesting-up", "from": 3, "to": 5},
                                        {"path": "e.py", "kind": "new-untested"}])
        self.assertEqual(got["new_cycles"], [["c.py", "d.py"]])                    # x/y was there before
        self.assertEqual(got["changed_prod"], 6)

    def test_brief_budget(self):
        rule = health.load_rule()
        rule["plan_gate"]["tokens"] = 60
        facts = {"sha": "a" * 40, "date": "2026-12-01", "stale": False, "trend": "worse: none",
                 "hotspots": [{"path": f"lib/f{i}.dart", "score": 1.0, "function_len_max": None, "max_depth": 1,
                               "deep_lines": 0, "dup_lines": 0, "changes": 1, "fixes": 0, "tested": "unknown",
                               "fan_in": None, "cycle": None} for i in range(5)]}
        text = health.brief_md(facts, rule)
        self.assertLessEqual(len(text), 60 * health.CHARS_PER_TOKEN + len("(cut at the token budget)\n"))
        self.assertTrue(text.endswith("(cut at the token budget)\n"))
        rule["plan_gate"]["tokens"] = 1500
        self.assertIn("| `lib/f0.dart` | 1.0 | unknown |", health.brief_md(facts, rule))

    def test_instruction_section(self):
        self.assertIs(leader.health_section, instructions.health_section)
        plan = instructions.health_section(codes.StopReason.PLAN_GATE.value)
        done = instructions.health_section(codes.StopReason.DONE_GATE.value)
        self.assertTrue(plan.startswith(instructions.HEALTH_HEADING) and "`plan_gate.health`" in plan)
        self.assertIn("`done_gate.health`", done)
        self.assertIn(codes.InFile.HEALTH.value, instructions.IN_FILE_NOTES)


class LeaderInput(unittest.TestCase):
    """The plan gate's leader input and instruction: off the ones of before; on schema-valid with the section."""

    def setUp(self):
        import tests.test_leader_stage3 as L3

        class Case(L3.Stage3Case):
            def runTest(self):
                pass
        self.L3, self.case = L3, Case()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def instruction(self, req):
        inp, al = self.case.build(req)
        return inp, leader._instruction(req, al, "/in", ["issue.md"], [], 1, 0, [])

    def test_plan_gate(self):
        w = self.L3.plan_world(self.case.tmp, type="bug")
        inp, text = self.instruction(self.L3.plan_request(w))
        self.assertNotIn("health", inp["plan_gate"])
        self.assertNotIn(instructions.HEALTH_HEADING, text)
        h = {"sha": "a" * 40, "date": "2026-12-01", "stale": False, "trend": "worse: none", "worse": [],
             "hotspots": [], "paths": 0}
        inp, text = self.instruction(self.L3.plan_request(w, health=h))
        schema.validate(inp, "leader-input")
        self.assertEqual(inp["plan_gate"]["health"], h)
        self.assertLess(text.index(instructions.HEALTH_HEADING), text.index("## Your answer"))

    def test_done_gate(self):
        w = self.L3.dg_world(self.case.tmp)
        inp, text = self.instruction(self.L3.dg_request(w))
        self.assertNotIn("health", inp["done_gate"])
        self.assertNotIn(instructions.HEALTH_HEADING, text)
        h = {"base": "a" * 40, "head": "b" * 40, "items": [{"path": "a.py", "kind": "new-untested"}],
             "new_cycles": [], "changed_prod": 1}
        inp, text = self.instruction(self.L3.dg_request(w, health=h))
        schema.validate(inp, "leader-input")
        self.assertEqual(inp["done_gate"]["health"], h)
        self.assertIn("`done_gate.health`", text)


class ReplayVariant(LeaderInput):
    """1.4.0 H1-12, replay variant `health`: a recorded plan / done gate session becomes the call of the engine with
    features.health-facts on (the input and the instruction byte for byte); other sessions are not applicable."""

    PLAN = {"sha": "a" * 40, "date": "2026-12-01", "stale": False, "trend": "worse: none", "worse": [],
            "hotspots": [], "paths": 0}
    DONE = {"base": "a" * 40, "head": "b" * 40, "items": [{"path": "a.py", "kind": "new-untested"}],
            "new_cycles": [], "changed_prod": 1}

    def session(self, inp, text, facts=None):
        from gxengine import replay_variants
        d = tempfile.mkdtemp(dir=self.case.tmp)
        in_dir = os.path.join(d, "in")
        os.makedirs(in_dir)
        with open(os.path.join(in_dir, "leader-input.json"), "w", encoding="utf-8") as f:
            json.dump(inp, f)
        if facts is not None:
            with open(os.path.join(d, replay_variants.HEALTH_FILE), "w", encoding="utf-8") as f:
                json.dump(facts, f)
        return {"instruction": text, "kind": "check"}, in_dir

    def check(self, off_inp, off, on_inp, on):
        from gxengine import replay_variants
        brief, in_dir = self.session(off_inp, off, {"plan": self.PLAN, "done": self.DONE})
        got, _ = replay_variants.get("health")(brief, in_dir)
        self.assertEqual(got["instruction"], on)
        with open(os.path.join(in_dir, "leader-input.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), json.loads(json.dumps(on_inp)))
        for args in ((on_inp, on, {"plan": self.PLAN, "done": self.DONE}),       # recorded with it already
                     (off_inp, off, None),                                        # no facts file
                     (off_inp, off, {"plan": None, "done": None})):               # the measurement gave none
            with self.subTest(args=args[2]), self.assertRaises(replay_variants.VariantError):
                replay_variants.get("health")(*self.session(*args))

    def test_plan_gate(self):
        from gxengine import replay_variants
        self.assertIn("health", replay_variants.REBUILT)
        w = self.L3.plan_world(self.case.tmp, type="bug")
        self.check(*self.instruction(self.L3.plan_request(w)),
                   *self.instruction(self.L3.plan_request(w, health=self.PLAN)))

    def test_done_gate(self):
        w = self.L3.dg_world(self.case.tmp)
        self.check(*self.instruction(self.L3.dg_request(w)), *self.instruction(self.L3.dg_request(w, health=self.DONE)))

    def test_other_sessions(self):
        from gxengine import replay_variants
        for inp in ({"situation": "blocked", "stage": 3, "plan_gate": {}}, {"situation": "plan-gate", "stage": 2,
                                                                          "plan_gate": {}}):
            with self.subTest(inp=inp), self.assertRaises(replay_variants.VariantError):
                replay_variants.get("health")(*self.session(inp, "x\n\n## Your answer\n", {"plan": self.PLAN}))
        brief, in_dir = self.session({}, "x", {"plan": self.PLAN})
        os.remove(os.path.join(in_dir, "leader-input.json"))
        with self.assertRaises(replay_variants.VariantError):                    # a role session
            replay_variants.get("health")({"kind": "role", "instruction": "x"}, in_dir)


class ReplayFacts(World):
    """replay.health_of: the facts as of the recorded session — the base measured again in the checkout, the trend
    without a snapshot after the base, nothing after the session (no future leak)."""

    def in_dir(self, situation, issue_text="Speed up app/core.py."):
        d = os.path.join(self.tmp, "sess-" + situation, "in")
        os.makedirs(d)
        with open(os.path.join(d, "leader-input.json"), "w", encoding="utf-8") as f:
            json.dump({"situation": situation, "stage": 3}, f)
        with open(os.path.join(d, "issue.md"), "w", encoding="utf-8") as f:
            f.write(issue_text)
        return d

    def test_plan_gate_as_of_the_base(self):
        from gxengine import replay
        r = self.repo
        r.write("app/core.py", "from app import util\n\n" + fn("big", 47))
        later = commit_at(r, "fix: core again", "2026-12-05")                     # after the session: never seen
        future = health.index_row(healthscan.measure_commit(r.path, REPO, later, r.env))
        future["date"] = "2026-12-05"
        os.makedirs(healthscan.store_dir(self.home, REPO))
        with open(os.path.join(healthscan.store_dir(self.home, REPO), healthscan.INDEX), "w", encoding="utf-8") as f:
            f.write(json.dumps(future) + "\n")
        environ = dict(r.env, GLD_ENGINE_HOME=self.home)
        got = replay.health_of({"repo": REPO, "issue": 13}, r.path, {"base_sha": self.base, "start_head": self.base},
                               self.in_dir("plan-gate"), environ)
        self.assertIsNone(got["done"])
        plan = got["plan"]
        self.assertEqual((plan["sha"], plan["date"], plan["stale"]), (self.base, "2026-12-01", False))
        self.assertEqual([h["path"] for h in plan["hotspots"]], ["app/core.py"])
        self.assertEqual((plan["hotspots"][0]["changes"], plan["hotspots"][0]["fixes"]), (2, 1))   # not the later fix
        self.assertEqual(plan["trend"], "no base snapshot 30–90 days before — no trend")

    def test_done_gate_between_base_and_head(self):
        from gxengine import replay
        r = self.repo
        r.write("app/core.py", "from app import util\n\n" + fn("big", 60))
        head = commit_at(r, "feat: grow", "2026-12-02")
        got = replay.health_of({"repo": REPO, "issue": 13}, r.path, {"base_sha": self.base, "start_head": head},
                               self.in_dir("done-gate"), dict(r.env, GLD_ENGINE_HOME=self.home))
        self.assertIsNone(got["plan"])
        self.assertEqual(got["done"]["items"], [{"path": "app/core.py", "kind": "function-grew", "from": 48, "to": 62}])
        self.assertEqual((got["done"]["base"], got["done"]["head"]), (self.base, head))

    def test_a_failure_gives_none(self):
        from gxengine import replay
        got = replay.health_of({"repo": REPO, "issue": 13}, self.repo.path, {"base_sha": "f" * 40, "start_head": ""},
                               self.in_dir("plan-gate"), dict(self.repo.env, GLD_ENGINE_HOME=self.home))
        self.assertEqual(got, {"plan": None, "done": None})


def leader_schema():
    return schema.load_schema("leader-input")["properties"]


if __name__ == "__main__":
    unittest.main()
