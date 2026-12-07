"""1.2.0 D3: the step contracts the engine itself reads — hand-written data/steps/<id>.json (no `generated_from`).

- schema: `checker` and `when` belong to a hand-written run contract only
- gxengine/contracts.py: the loader, the checker runs (names, entry, module), `when` positions per template × stage
- gxengine/steps/: imports base modules only, loaded only by contracts (the engine's one dynamic import)
- data/steps/disclosure-check.json + steps/disclosure_check: the developer steps' latest reports summed up, always pass
- runner.run_step: a checker run is the module's (facts.run.checker, run.log, exit 0) — no command, no sandbox
- driver: a checker run passes every grammar check (env.run_names) and has an entry (_command) where a step's
  command is looked up
- driver._contract_steps (the plan's revision): switch off → the procedure of before byte for byte, every template ×
  stage; on (stage 3+) → disclosure-check right before the first review step
"""

import ast
import copy
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
import unittest.mock

from gxengine import contracts as C, driver, gitops, paths as pathsmod, procedure as procmod, runner, schema as S, store
from tests import test_contracts as TC
from tests.helpers.switches import pinned
from tests.test_contracts_cover_templates import G, TEMPLATES, build, commands as template_commands

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(ENGINE, "tests", "fixtures", "contracts", "step-contract.hand-written.example.json")


def example():
    with open(EXAMPLE, encoding="utf-8") as f:
        return json.load(f)


class Schema(unittest.TestCase):
    def test_the_hand_written_example(self):
        S.validate(example(), "step-contract")

    def test_checker_and_when_only_by_hand(self):
        for what, change in (("generated", {"generated_from": ["data/catalog.json"]}),
                             ("a role", {"kind": "role", "role": "developer"}),
                             ("a command too", {"command": {"named": "lint"}}),
                             ("a bad module name", {"checker": "disclosure-check"}),
                             ("an unknown position", {"when": {"at": "anywhere"}}),
                             ("a bad switch name", {"when": {"at": "before-first-review", "feature": "Disclosure"}})):
            c = example()
            c.update(copy.deepcopy(change))
            with self.subTest(what=what):
                self.assertFalse(S.is_valid(c, "step-contract"), c)
        c = example()
        del c["checker"]
        c["generated_from"] = ["data/catalog.json"]
        self.assertFalse(S.is_valid(c, "step-contract"), "a generated contract has no `when`")
        del c["when"]
        self.assertTrue(S.is_valid(c, "step-contract"))


def steps_dir(*contracts, with_generated=True):
    """A temporary data/steps copy: the generated contracts (with_generated) plus `contracts` written by hand."""
    d = tempfile.mkdtemp(prefix="gx-steps-")
    if with_generated:
        for f in os.listdir(G.STEPS_DIR):
            with open(os.path.join(G.STEPS_DIR, f), encoding="utf-8") as fh:
                if "generated_from" in json.load(fh):
                    shutil.copy(os.path.join(G.STEPS_DIR, f), d)
    for c in contracts:
        with open(os.path.join(d, c["id"] + ".json"), "w", encoding="utf-8") as fh:
            json.dump(c, fh)
    return d


def check_contract(sid="x-check", module="x_check", **when):
    c = {"format": 1, "id": sid, "kind": "run", "judgment": 0, "checker": module}
    if when:
        c["when"] = dict({"at": C.BEFORE_FIRST_REVIEW}, **when)
    return c


class Loader(unittest.TestCase):
    def setUp(self):
        self.dirs = []

    def tearDown(self):
        for d in self.dirs:
            shutil.rmtree(d, ignore_errors=True)

    def dir(self, *contracts, **kw):
        d = steps_dir(*contracts, **kw)
        self.dirs.append(d)
        return d

    def test_the_committed_contracts_load(self):
        got = C.load()
        self.assertEqual(set(got), {f[:-len(".json")] for f in os.listdir(G.STEPS_DIR) if f.endswith(".json")})
        self.assertEqual(set(C.hand_written()), {i for i, c in got.items() if "generated_from" not in c})

    def test_a_copy_each_time(self):
        a = C.load()
        a["lint"]["kind"] = "role"
        self.assertEqual(C.load()["lint"]["kind"], "run")

    def test_refusals(self):
        bad_id = self.dir(dict(check_contract(), id="y-check"), with_generated=False)
        os.rename(os.path.join(bad_id, "y-check.json"), os.path.join(bad_id, "x-check.json"))
        not_schema = self.dir(dict(check_contract(), kind="role"), with_generated=False)
        not_json = self.dir(with_generated=False)
        with open(os.path.join(not_json, "z.json"), "w") as f:
            f.write("{")
        for d, what in ((bad_id, "not the file name"), (not_schema, "data/steps/x-check.json"),
                        (not_json, "data/steps/z.json")):
            with self.subTest(what=what):
                with self.assertRaises(C.ContractError) as e:
                    C.load(d)
                self.assertIn(what, str(e.exception))

    def test_checker_runs(self):
        d = self.dir(check_contract(), check_contract("y-check", "y_check"))
        self.assertEqual(C.checker("x-check", d), "x_check")
        self.assertIsNone(C.checker("lint", d), "a generated run contract: the repository command")
        self.assertIsNone(C.checker("nothing", d))
        self.assertEqual(C.checker_runs(d), ["x-check", "y-check"])
        self.assertEqual(C.run_names(["lint", "y-check"], d), ["lint", "y-check", "x-check"])
        self.assertEqual(C.run_names(None, d), ["x-check", "y-check"])

    def test_command_entry(self):
        d = self.dir(check_contract())
        cfg = types.SimpleNamespace(command=lambda n: {"cmd": "make lint", "plugin": None, "timeout_s": 60}
                                    if n == "lint" else {}[n])
        self.assertEqual(C.command(cfg, "x-check", d),
                         {"cmd": None, "plugin": None, "checker": "x_check", "timeout_s": C.defaults.RUN_TIMEOUT_MIN * 60})
        self.assertEqual(C.command(cfg, "lint", d)["cmd"], "make lint")
        with self.assertRaises(KeyError):
            C.command(cfg, "nothing", d)

    def test_the_committed_checkers_exist(self):
        for sid, c in C.hand_written().items():
            if "checker" in c:
                with self.subTest(step=sid):
                    path = os.path.join(TC.PKG, "steps", c["checker"] + ".py")
                    self.assertTrue(os.path.isfile(path), path)


class RunChecker(unittest.TestCase):
    NAME = "gx_d3_fake_check"

    def tearDown(self):
        sys.modules.pop(f"{C.STEPS_PACKAGE}.{self.NAME}", None)

    def install(self, check):
        mod = types.ModuleType(f"{C.STEPS_PACKAGE}.{self.NAME}")
        if check is not None:
            mod.check = check
        sys.modules[mod.__name__] = mod

    def test_the_module_judges(self):
        from gxengine import steps
        seen = []

        def check(inp):
            seen.append(inp)
            return steps.Result(True, {"n": 1}, ["one"])
        self.install(check)
        r = C.run_checker(self.NAME, issue=7, step="s", attempt=1, stage=3, procedure=None, records="/r", runs="/r/x")
        self.assertEqual((r.passed, r.summary, r.lines), (True, {"n": 1}, ["one"]))
        self.assertEqual((seen[0].issue, seen[0].runs), (7, "/r/x"))

    def test_refusals(self):
        with self.assertRaises(C.ContractError):
            C.run_checker("no_such_check_module", issue=1, step=None, attempt=1, stage=3, procedure=None,
                          records="/", runs="/")
        for bad in ("Bad", "a.b", "../x", ""):
            with self.subTest(name=bad), self.assertRaises(C.ContractError):
                C.run_checker(bad)
        self.install(None)
        with self.assertRaises(C.ContractError):
            C.run_checker(self.NAME, issue=1, step=None, attempt=1, stage=3, procedure=None, records="/", runs="/")
        self.install(lambda inp: {"passed": True})
        with self.assertRaises(C.ContractError):
            C.run_checker(self.NAME, issue=1, step=None, attempt=1, stage=3, procedure=None, records="/", runs="/")

    def test_result_needs_a_detail_to_fail(self):
        from gxengine import steps
        with self.assertRaises(ValueError):
            steps.Result(False, {}, [])
        self.assertEqual(steps.Result(False, {}, [], detail="x").detail, "x")


class Planned(unittest.TestCase):
    """planned_steps: a hand-written `when` contract goes right before the first review step, by stage and switch;
    nothing that does not hold changes the procedure."""

    @classmethod
    def setUpClass(cls):
        cls.d = steps_dir(check_contract(feature="disclosure", from_stage=3))
        cls.plain = steps_dir(check_contract(at=C.BEFORE_FIRST_REVIEW))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)
        shutil.rmtree(cls.plain, ignore_errors=True)

    def procedures(self):
        """(template, stage, Procedure) of every template the stage offers (stages 3-4: all five)."""
        start = G.assemble_template(C.load(), G.START, 3, G.header(G.START))
        for stage in (3, 4):
            for name in TEMPLATES:
                tpl = G.assemble_template(C.load(), name, stage, G.header(name))
                yield name, stage, build(start, tpl, stage)

    def test_where_it_goes(self):
        on = lambda feature: feature == "disclosure"           # noqa: E731
        for name, stage, proc in self.procedures():
            with self.subTest(template=name, stage=stage):
                raw = C.planned_steps(proc, stage, on, self.d)
                ids = [s["id"] for s in raw]
                at = ids.index("x-check")
                review = C.catmod.first_review_index(proc)
                self.assertEqual(at, review)
                self.assertEqual(raw[at], {"id": "x-check", "run": "x-check"})
                self.assertEqual(ids[:at] + ids[at + 1:], proc.step_ids)
                self.assertGreater(at, proc.index(C.catmod.developer_step(proc)))

    def test_nothing_when_it_does_not_hold(self):
        off = lambda feature: False                            # noqa: E731
        on = lambda feature: True                              # noqa: E731
        for name, stage, proc in self.procedures():
            with self.subTest(template=name, stage=stage):
                self.assertIsNone(C.planned_steps(proc, stage, off, self.d), "switch off")
                self.assertIsNone(C.planned_steps(proc, 2, on, self.d), "before from_stage")
                with_it = procmod.Procedure(dict(proc.to_json(), steps=C.planned_steps(proc, stage, on, self.d)))
                self.assertIsNone(C.planned_steps(with_it, stage, on, self.d), "already there")
                self.assertIsNotNone(C.planned_steps(proc, 1, off, self.plain), "no condition: always")

    def test_no_review_step_after_the_developer_and_no_developer_nothing(self):
        on = lambda feature: True                              # noqa: E731
        proc = procmod.Procedure({"format": 1, "issue": 42, "revision": 2,
                                  "origin": {"template": "t", "version": "v", "start": "s"},
                                  "steps": [{"id": "a", "role": "developer", "outputs": []}, {"id": "lint", "run": "lint"}]})
        self.assertEqual([s["id"] for s in C.planned_steps(proc, 3, on, self.d)], ["a", "x-check", "lint"])
        proc = procmod.Procedure(dict(proc.to_json(), steps=[{"id": "lint", "run": "lint"}]))
        self.assertIsNone(C.planned_steps(proc, 3, on, self.d))

    def test_only_a_checker_run_and_a_known_position(self):
        on = lambda feature: True                              # noqa: E731
        _, stage, proc = next(self.procedures())
        role = {"format": 1, "id": "x-role", "kind": "role", "judgment": 1, "role": "developer",
                "when": {"at": C.BEFORE_FIRST_REVIEW}}
        d = steps_dir(role)
        self.addCleanup(shutil.rmtree, d, True)
        with self.assertRaises(C.ContractError):
            C.planned_steps(proc, stage, on, d)
        with self.assertRaises(C.ContractError):
            C._position(proc, "anywhere")


def with_the_check(template="refactor-net", stage=3):
    """The stage-3 procedure of `template` with the committed `when` contracts in (switch on)."""
    start = G.assemble_template(C.load(), G.START, stage, G.header(G.START))
    proc = build(start, G.assemble_template(C.load(), template, stage, G.header(template)), stage)
    return procmod.Procedure(dict(proc.to_json(), steps=C.planned_steps(proc, stage, lambda f: True)))


class DisclosureCheck(unittest.TestCase):
    """steps.disclosure_check — every developer step before it, its latest attempt's disclosure.json, always passed."""

    @classmethod
    def setUpClass(cls):
        cls.proc = with_the_check()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gx-dc-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.runs = os.path.join(self.tmp, "acme", "app", "42", "runs")
        os.makedirs(self.runs)

    def write(self, step, attempt, obj):
        d = os.path.join(self.runs, step, str(attempt))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "disclosure.json"), "w", encoding="utf-8") as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj))

    def report(self, step, attempt, counts, undeclared, declared=(), not_found=()):
        items = [{"kind": k, "path": f"p/{k}/{i}", "basis": ["x"], "detail": {}, "status": "undeclared",
                  "in_attempt": True} for k, n in counts.items() for i in range(n)]
        return {"format": 1, "issue": 42, "step": step, "attempt": attempt, "status": "ok", "base": "a" * 40,
                "head": "b" * 40, "files": 9, "items": items, "truncated": False, "counts": counts,
                "undeclared": undeclared, "declared": list(declared), "not_found": list(not_found), "unknown": []}

    def check(self):
        step = self.proc.step("disclosure-check")
        return C.run_checker(C.checker(step.name), issue=42, step=step, attempt=1, stage=3, procedure=self.proc,
                             records=self.tmp, runs=self.runs)

    def test_the_contract(self):
        c = C.hand_written()["disclosure-check"]
        self.assertEqual((c["kind"], c["judgment"], c["checker"]), ("run", 0, "disclosure_check"))
        self.assertEqual(c["when"], {"feature": "disclosure", "from_stage": 3, "at": C.BEFORE_FIRST_REVIEW})
        self.assertEqual(C.checker_runs(), ["design-format", "disclosure-check"])     # 1.2.0 R7: design-format

    def test_latest_attempts_summed_up(self):
        self.write("safety-net", 1, self.report("safety-net", 1, {"test-modified": 1}, 1))
        self.write("transform", 1, self.report("transform", 1, {"golden-change": 5}, 5))
        self.write("transform", 2, self.report("transform", 2, {"golden-change": 2, "test-modified": 1}, 2,
                                               declared=[{"kind": "golden-change", "what": "w", "why": "y",
                                                          "evidence": "e", "paths": ["p/golden-change/0"]}]))
        os.makedirs(os.path.join(self.runs, "transform", "notanumber"))
        r = self.check()
        self.assertTrue(r.passed)
        rows = r.summary["reports"]
        self.assertEqual([(x["step"], x["attempt"], x["status"]) for x in rows],
                         [("safety-net", 1, "ok"), ("transform", 2, "ok")])
        self.assertEqual(rows[1], {"step": "transform", "attempt": 2, "status": "ok", "head": "b" * 40, "files": 9,
                                   "items": 3, "counts": {"golden-change": 2, "test-modified": 1}, "undeclared": 2,
                                   "declared": 1, "not_found": 0, "unknown": 0})
        self.assertEqual(r.summary["branch"], rows[1])
        self.assertTrue(r.lines[0].startswith("[gld engine] disclosure-check: report only"), r.lines[0])
        self.assertIn("transform attempt 2: 3 item(s) over 9 changed file(s) at bbbbbbbbbbbb — undeclared 2, "
                      "declared 1", "\n".join(r.lines))

    def test_complexity_of_a_report(self):
        """1.2.0 D5: a report's complexity row → the row's `complexity` and one clause of its line; still passed."""
        from gxengine import complexity
        large = complexity.judge({"prod_added": 100, "deep_lines": 40, "max_depth": 14, "function_len_max": None,
                                  "dup_lines": 0}, "deku-word-app/word_app")
        self.write("safety-net", 1, dict(self.report("safety-net", 1, {}, 0),
                                         complexity=complexity.row("diff --git a/a.dart b/a.dart\n", lambda p: 1 / 0)))
        self.write("transform", 1, dict(self.report("transform", 1, {"golden-change": 1}, 1), complexity=large))
        r = self.check()
        self.assertTrue(r.passed)
        rows = r.summary["reports"]
        self.assertEqual(rows[0]["complexity"], {"status": "failed", "error": "ZeroDivisionError: division by zero"})
        self.assertEqual(rows[1]["complexity"], {"status": "ok", "basis": "baseline", "large": True,
                                                 "over": ["deep_per_100", "max_depth"]})
        text = "\n".join(r.lines)
        self.assertIn("; complexity not measured — ZeroDivisionError: division by zero", text)
        self.assertIn("by kind: golden-change 1; complexity (baseline) over its line: deep_per_100, max_depth — large",
                      text)
        self.write("transform", 2, self.report("transform", 2, {"golden-change": 1}, 1))
        self.assertNotIn("complexity", self.check().summary["branch"], "a report without one: the row of before")

    def test_missing_failed_unreadable_still_pass(self):
        os.makedirs(os.path.join(self.runs, "transform", "1"))
        self.write("safety-net", 2, {"format": 1, "issue": 42, "step": "safety-net", "attempt": 2,
                                     "status": "failed", "error": "GitError: boom"})
        r = self.check()
        self.assertTrue(r.passed)
        self.assertEqual([(x["step"], x["status"], x.get("error")) for x in r.summary["reports"]],
                         [("safety-net", "failed", "GitError: boom"), ("transform", "missing", None)])
        self.write("transform", 1, "{")
        self.write("safety-net", 3, {"status": "ok"})
        rows = self.check().summary["reports"]
        self.assertEqual([x["status"] for x in rows], ["unreadable", "unreadable"])
        self.assertTrue(rows[0]["error"].startswith("ValidationError"), rows[0])
        shutil.rmtree(self.runs)
        os.makedirs(self.runs)
        r = self.check()
        self.assertEqual([(x["step"], x["attempt"], x["status"]) for x in r.summary["reports"]],
                         [("safety-net", None, "missing"), ("transform", None, "missing")])

    def test_a_link_is_not_followed(self):
        outside = os.path.join(self.tmp, "outside.json")
        with open(outside, "w") as f:
            json.dump(self.report("transform", 1, {"ci-change": 1}, 1), f)
        os.makedirs(os.path.join(self.runs, "transform", "1"))
        os.symlink(outside, os.path.join(self.runs, "transform", "1", "disclosure.json"))
        row = self.check().summary["reports"][1]
        self.assertEqual(row["status"], "unreadable")

    def test_without_a_developer_step(self):
        proc = procmod.Procedure({"format": 1, "issue": 42, "revision": 2,
                                  "origin": {"template": "t", "version": "v", "start": "s"},
                                  "steps": [{"id": "disclosure-check", "run": "disclosure-check"}]})
        r = C.run_checker("disclosure_check", issue=42, step=proc.steps[0], attempt=1, stage=3, procedure=proc,
                          records=self.tmp, runs=self.runs)
        self.assertEqual((r.passed, r.summary), (True, {"reports": [], "branch": None}))
        self.assertIn("no developer step before this one", r.lines)


class RunnerBranch(unittest.TestCase):
    """runner.run_step's one branch: the contract has a checker → the module judges, whatever the settings say."""

    def setUp(self):
        from tests.helpers.gitrepo import GitRepo
        self.tmp = tempfile.mkdtemp(prefix="gx-rb-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = GitRepo.create(self.tmp, with_remote=False, files={"a.py": "x = 1\n"})
        git_dir = os.path.join(self.repo.path, ".git")
        self.ctx = gitops.GitContext(git_dir, git_dir, self.repo.path, self.repo.path, self.repo.head(), None, None,
                                     base_env=self.repo.env)
        self.paths = pathsmod.EnginePaths(os.path.join(self.tmp, "home"), "acme/app", 42)
        self.proc = with_the_check()
        self.step = self.proc.step("disclosure-check")

    def run_it(self, attempt=1, **kw):
        d = self.paths.attempt_dir(self.step.id, attempt)
        os.makedirs(d)
        rp = {"worktree": self.ctx.work_tree, "engine_records": self.paths.records}
        return runner.run_step(self.ctx, kw.pop("config", None), self.proc, self.step, d, {}, "/no/srt", "/no/plugin",
                               issue=42, attempt=attempt, paths=rp, stage=3, **kw), d

    def test_the_module_judges_and_reports(self):
        from gxengine.policy import disclosure as D
        rep = D.report([], None, issue=42, step="transform", attempt=1, base="a" * 40, head="b" * 40)
        store.write_disclosure(self.paths, "transform", 1, rep)
        sr, d = self.run_it()
        self.assertEqual(sr.outcome, {"status": "done", "code": None, "detail": None, "stop": None})
        self.assertEqual((sr.run["name"], sr.run["exit_code"], sr.run["log_file"]), ("disclosure-check", 0, "run.log"))
        self.assertEqual(sr.run["checker"]["module"], "disclosure_check")
        self.assertEqual([(r["step"], r["status"]) for r in sr.run["checker"]["summary"]["reports"]],
                         [("safety-net", "missing"), ("transform", "ok")])
        self.assertEqual((sr.start_head, sr.end_head, sr.end_tree["clean"]), (self.repo.head(),) * 2 + (True,))
        with open(os.path.join(d, "run.log"), encoding="utf-8") as f:
            log = f.read()
        self.assertIn("transform attempt 1: 0 item(s) over 0 changed file(s)", log)
        fx = json.load(open(os.path.join(TC.FIX, "contracts", "facts.stage3-checker.example.json")))
        fx["run"] = sr.run
        S.validate(fx, "facts")

    def test_the_module_gets_the_worktree(self):
        # 1.2.0 R7 (A wiring 1): a checker that reads the documents the steps before it wrote (design-format) gets the
        # Issue's worktree; without it design-format raises and the run is infra, never a pass
        seen = []
        real = C.run_checker

        def spy(name, **inp):
            seen.append(inp.get("worktree"))
            return real(name, **inp)
        with unittest.mock.patch.object(C, "run_checker", side_effect=spy):
            sr, _ = self.run_it()
        self.assertEqual(seen, [self.ctx.work_tree])
        self.assertEqual(sr.run["exit_code"], 0)

    def test_no_command_needed_and_settings_never_read(self):
        sr, _ = self.run_it(config=object())          # no RepoConfig: the branch comes before the settings
        self.assertEqual(sr.run["exit_code"], 0)

    def test_a_dirty_tree_refused_a_raising_module_is_infra(self):
        self.repo.write("a.py", "x = 2\n")
        with self.assertRaises(runner.RunnerError):
            self.run_it()
        self.repo.git("checkout", "--", "a.py")
        with unittest.mock.patch.object(C, "run_checker", side_effect=RuntimeError("boom")):
            sr, _ = self.run_it(attempt=2)
        self.assertEqual((sr.outcome["status"], sr.outcome["code"], sr.outcome["detail"]),
                         ("failed", "infra", "fact-collection"))
        self.assertIn("raised RuntimeError: boom", sr.notes[0])
        with unittest.mock.patch.object(C, "run_checker", side_effect=C.ContractError("no module")):
            with self.assertRaises(runner.RunnerError):
                self.run_it(attempt=3)

    def test_a_failing_module_is_check_failed_with_its_detail(self):
        from gxengine import steps
        with unittest.mock.patch.object(C, "run_checker", return_value=steps.Result(False, {}, ["no"], "x-detail")):
            sr, _ = self.run_it()
        self.assertEqual((sr.run["exit_code"], sr.outcome["code"], sr.outcome["detail"]), (1, "check-failed", "x-detail"))


class FakeConfig:
    """The settings of a repository that has every `run` name the templates use, and its features switches."""

    def __init__(self, features=None):
        self.raw = {} if features is None else {"features": features}
        self.names = template_commands()

    def command_names(self):
        return list(self.names)

    def command(self, name):
        if name not in self.names:
            raise KeyError(name)
        plugin = name if name in C.codes.PluginCommand.values() else None
        return {"cmd": None if plugin else f"make {name}", "plugin": plugin, "timeout_s": 600}


class DriverNames(unittest.TestCase):
    """driver.IssueEnv.run_names / driver._command: a procedure that has a checker run reads back, changes and runs."""

    def env(self, template="bug"):
        proc = with_the_check(template)
        return types.SimpleNamespace(config=FakeConfig(), proc=proc,
                                     state={"steps": [{"id": s.id, "status": "pending"} for s in proc.steps]})

    def test_run_names(self):
        env = self.env()
        names = driver.IssueEnv.run_names.fget(env)
        self.assertEqual(names, template_commands() + ["design-format", "disclosure-check"])
        self.assertEqual(procmod.check(env.proc, names, stage=3), [])
        self.assertTrue(any("disclosure-check" in e for e in procmod.check(env.proc, template_commands(), stage=3)),
                        "the settings' names alone refuse it")
        text = procmod.dump(env.proc)
        self.assertEqual(procmod.dump(procmod.parse_procedure(text, commands=names, stage=3)), text)

    def test_command(self):
        env = self.env()
        self.assertEqual(driver._command(env, "disclosure-check")["checker"], "disclosure_check")
        self.assertEqual(driver._command(env, "repro-red"), env.config.command("repro-red"))
        with self.assertRaises(KeyError):
            driver._command(env, "nothing")

    def test_the_lookups_of_every_run_step_pass_it(self):
        """_repro_evidence walks every run step from the end, _repro_targeted every one before `test`: a checker run
        among them is no KeyError (driver.py read env.config.command for each before D3)."""
        env = self.env()
        self.assertEqual(driver._repro_evidence(env), "No repro-red run of this Issue has finished yet.\n")
        self.assertIsNone(driver._repro_targeted(env, env.proc.step("verify-gate")))


class SwitchOnOff(unittest.TestCase):
    """features.disclosure decides whether the plan's revision gets disclosure-check (plan-1-2 §3.3 D3)."""

    def env(self, stage, features):
        cfg = FakeConfig(features)
        return types.SimpleNamespace(stage=stage, config=cfg, run_names=C.run_names(cfg.command_names()),
                                     units=types.SimpleNamespace(procedure=procmod))

    def plans(self):
        """(template, stage, the procedure the engine's own template view builds) — 5 × 1-4 where the stage has it."""
        for name in TEMPLATES:
            for stage in G.STAGES:
                try:
                    tpl = G.instructions.load_default_template(name, stage)
                except KeyError:
                    continue
                yield name, stage, build(G.instructions.load_start_procedure(stage), tpl, stage)

    def test_off_byte_for_byte(self):
        n = 0
        for name, stage, proc in self.plans():
            for features in (pinned(), {"disclosure": False}, pinned({"epics": True})):   # 1.2.0 K1: written off
                with self.subTest(template=name, stage=stage, features=features):
                    got = driver._contract_steps(self.env(stage, features), proc)
                    self.assertIs(got, proc)
                    self.assertEqual(procmod.dump(got), procmod.dump(proc))
            n += 1
        self.assertEqual(n, 12)                       # stages 1-2: feature only; stages 3-4: all five

    def test_on_from_stage_3(self):
        for name, stage, proc in self.plans():
            with self.subTest(template=name, stage=stage):
                got = driver._contract_steps(self.env(stage, {"disclosure": True}), proc)
                if stage < 3:
                    self.assertIs(got, proc)
                    continue
                ids = got.step_ids
                at = ids.index("disclosure-check")
                self.assertEqual(ids[:at] + ids[at + 1:], proc.step_ids)
                self.assertTrue(got.steps[at + 1].is_review, ids)
                self.assertEqual(got.steps[at].to_json(), {"id": "disclosure-check", "run": "disclosure-check"})
                self.assertEqual((got.revision, got.origin), (proc.revision, proc.origin))
                self.assertEqual(procmod.check(got, C.run_names(template_commands()), stage=stage), [])

    def test_on_by_default(self):
        """1.2.0 K1: settings without `features` (or an empty one) — disclosure on by default: the plan of the switch
        written on."""
        for name, stage, proc in self.plans():
            on = procmod.dump(driver._contract_steps(self.env(stage, {"disclosure": True}), proc))
            for features in (None, {}):
                with self.subTest(template=name, stage=stage, features=features):
                    self.assertEqual(procmod.dump(driver._contract_steps(self.env(stage, features), proc)), on)

    def test_where_per_template(self):
        """The step before it: the last run after the developer step."""
        before = {}
        for name, stage, proc in self.plans():
            if stage == 3:
                got = driver._contract_steps(self.env(3, {"disclosure": True}), proc)
                before[name] = got.step_ids[got.step_ids.index("disclosure-check") - 1]
        self.assertEqual(before, {"bug": "e2e", "feature": "e2e", "refactor": "e2e", "refactor-net": "e2e",
                                  "safety-net": "test"})


LOADS_A_SCRIPT = {"evolvesig.py": "scan_engine.py, a plugin script by path (1.2.0 E1), not a step module"}


class StepsPackage(unittest.TestCase):
    """target-design §1: a step module imports base / infra / core / policy only and never another step module; only
    contracts loads one (importlib), no module imports gxengine.steps."""

    def test_steps_import_lower_layers_only(self):
        ok = {m for m, layer in TC.TARGET_LAYERS.items() if layer in ("base", "infra", "core", "policy")}
        for f in TC.package_files("steps"):
            deps, ext = TC.internal_imports(f)
            with self.subTest(file=os.path.basename(f)):
                self.assertEqual(deps - ok - {"steps"}, set())
                self.assertFalse(ext - set(sys.stdlib_module_names) - {"gxengine"}, ext)

    def test_only_contracts_loads_a_step_module(self):
        for mod in TC.LAYERS:
            for f in TC.package_files(mod):
                deps, ext = TC.internal_imports(f)
                with self.subTest(file=os.path.relpath(f, TC.PKG)):
                    if mod != "steps":
                        self.assertNotIn("steps", deps)
                    if mod != "contracts" and os.path.basename(f) not in LOADS_A_SCRIPT:
                        self.assertNotIn("importlib", ext)

    def test_a_script_loader_never_loads_a_step_module(self):
        """The one exception above loads a plugin script by path (1.2.0 E1: evolvesig reads scan_engine.py, the
        signals evolve already used) — never a module under gxengine/steps/."""
        from gxengine import evolvesig
        self.assertNotIn(os.sep + "steps" + os.sep, os.path.realpath(evolvesig.SCAN_ENGINE))
        self.assertTrue(os.path.realpath(evolvesig.SCAN_ENGINE).endswith("scan_engine.py"))

    def test_step_modules_name_no_step(self):
        """The S1 counter reads gxengine/*.py only; a step module chooses by its contract, never by a step name."""
        from tests.helpers import architecture as A
        cl = A._Classifier()
        hits = []
        for f in TC.package_files("steps"):
            with open(f, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            v = A._SpecialCases(cl)
            v.visit(tree)
            _, every = A._local_name_sets(cl, tree)
            w = A._SameKind(cl, every)
            w.visit(tree)
            hits += [(os.path.basename(f), h[1], h[2]) for h in v.hits + w.hits]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
