"""1.3.0 V2: the hidden tests of an evaluation case (gxengine/evalhidden.py) — a synthetic repository whose merged PR
adds tests: which files are tests and which support them, behavior / api by the imports, the command by the
repository kind, the case's `hidden` block. Read only over the repository."""

import io
import json
import os
import shutil
import tempfile
import unittest

from gxengine import cli, evalhidden as H, evalrun, evalset
from tests.helpers.gitrepo import GitRepo
from tests.test_render import find_srt

SH = "#!/bin/sh\n"


def make_repo(tmp):
    """base: a dart-like package and a ts app; the merged PR adds a behavior test, an api test (it imports the file
    the PR created), a helper, a fixture, and changes production code."""
    repo = GitRepo.create(tmp, name="app", files={
        "README.md": "app\n",
        "pubspec.yaml": "name: wordapp\n",
        "lib/quiz.dart": "int quizType() => 1;\n",
        "web/package.json": '{"name": "@acme/web", "devDependencies": {"vitest": "1"}}\n',
        "web/src/a.ts": "export const a = 1;\n",
        "tools/run.py": "x = 1\n",
    })
    base = repo.head()
    repo.write("lib/quiz.dart", "int quizType() => 2;\n")
    repo.write("lib/quiz_label.dart", "String label() => 'x';\n")
    repo.write("test/quiz_test.dart", "import 'package:wordapp/quiz.dart';\nimport 'helpers/fake.dart';\nvoid main() {}\n")
    repo.write("test/quiz_label_test.dart", "import 'package:wordapp/quiz_label.dart';\nvoid main() {}\n")
    repo.write("test/helpers/fake.dart", "class Fake {}\n")
    repo.write("test/fixtures/words.json", "[]\n")
    repo.write("web/src/a.test.ts", "import { a } from './a';\nimport x from 'vitest';\n")
    merged = repo.commit("feat: quiz type (#301)")
    return repo, base, merged


class Tools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.repo, cls.base, cls.merged = make_repo(cls.tmp)
        cls.env = cls.repo.env

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_changes_and_split(self):
        ch = H.pr_changes(self.repo.path, self.base, self.merged, self.env)
        self.assertIn(("A", "test/quiz_test.dart"), ch)
        self.assertIn(("M", "lib/quiz.dart"), ch)
        tests, support = H.split_tests(ch)
        self.assertEqual(tests, ["test/quiz_label_test.dart", "test/quiz_test.dart", "web/src/a.test.ts"])
        self.assertEqual(support, ["test/fixtures/words.json", "test/helpers/fake.dart"])

    def test_a_deleted_test_is_no_hidden_test(self):
        self.assertEqual(H.split_tests([("D", "test/x_test.dart"), ("M", "src/a.py")]), ([], []))

    def test_kind_by_the_imports(self):
        base = H.tree_files(self.repo.path, self.base, self.env)
        merged = H.tree_files(self.repo.path, self.merged, self.env)
        text = lambda p: H.text_at(self.repo.path, self.merged, p, self.env)
        self.assertEqual(H.kind_of("test/quiz_test.dart", text("test/quiz_test.dart"), base, merged),
                         ("behavior", []), "package:wordapp/quiz.dart is lib/quiz.dart, at the base")
        self.assertEqual(H.kind_of("test/quiz_label_test.dart", text("test/quiz_label_test.dart"), base, merged),
                         ("api", ["lib/quiz_label.dart"]))
        self.assertEqual(H.kind_of("web/src/a.test.ts", text("web/src/a.test.ts"), base, merged), ("behavior", []))
        self.assertEqual(H.imports_of("web/src/a.test.ts", text("web/src/a.test.ts"), merged), [("./a", "web/src/a.ts")])
        # a test importing a ts file the PR created, through require and vi.mock
        merged2 = merged | {"web/src/b.ts"}
        self.assertEqual(H.kind_of("web/src/b.test.ts", "vi.mock('./b');\nconst b = require('./b')\n", base, merged2),
                         ("api", ["web/src/b.ts"]))
        self.assertEqual(H.kind_of("t/test_x.py", "from tools.run import x\nimport os\n", base, merged),
                         ("behavior", []))
        self.assertEqual(H.kind_of("t/test_x.py", "from tools.new import y\n", base, merged | {"tools/new.py"}),
                         ("api", ["tools/new.py"]))

    def test_command_by_the_repository_kind(self):
        files = H.tree_files(self.repo.path, self.merged, self.env)
        read = lambda p: H.text_at(self.repo.path, self.merged, p, self.env)
        self.assertEqual(H.command_for(["test/quiz_test.dart"], files, read), ("flutter test {files}", None))
        self.assertEqual(H.command_for(["web/src/a.test.ts"], files, read),
                         ("pnpm --filter @acme/web exec vitest run {files}", "web"))
        self.assertEqual(H.command_for(["t/test_x.py"], {"t/test_x.py"}, read), ("python3 -m pytest {files}", None))
        self.assertEqual(H.command_for(["x/a_test.go"], {"x/a_test.go"}, read), (None, None))
        # a dart test with a package.json at the root beside pubspec.yaml (word_app): flutter, not pnpm
        self.assertEqual(H.command_for(["test/a_test.dart"], {"test/a_test.dart", "package.json", "pubspec.yaml"},
                                       lambda p: '{"name": "word_app"}'), ("flutter test {files}", None))
        self.assertEqual(H.command_for(["test/a_test.dart"], {"test/a_test.dart", "package.json"}, read), (None, None))
        self.assertEqual(H.command_for(["p/a.test.ts"], {"p/a.test.ts", "p/package.json"},
                                       lambda p: '{"name": "p", "devDependencies": {"jest": "29"}}'),
                         ("pnpm --filter p exec jest {files}", "p"))
        self.assertEqual(H.expand("pnpm exec vitest run {files}", ["web/src/a b.test.ts"], "web"),
                         "pnpm exec vitest run 'src/a b.test.ts'")

    def test_hidden_block(self):
        block, notes = H.hidden_block(self.repo.path, self.base, self.merged, pr=301, environ=self.env,
                                      human_touched=["test/quiz_test.dart"])
        self.assertEqual([(f["path"], f["kind"], f.get("human_touched")) for f in block["files"]],
                         [("test/quiz_label_test.dart", "api", None), ("test/quiz_test.dart", "behavior", True),
                          ("web/src/a.test.ts", "behavior", None)])
        self.assertEqual(block["files"][1]["blob"],
                         self.repo.git("rev-parse", f"{self.merged}:test/quiz_test.dart"))
        self.assertEqual((block["cmd"], block["cwd"], block["verified"], block["pr"]),
                         ("flutter test {files}", None, None, 301))
        self.assertIn("test/quiz_label_test.dart: api — imports lib/quiz_label.dart (new in the PR)", notes)
        # the block is a valid case `hidden`
        case = evalset.check_case(dict(_case(), hidden=block), "x")
        self.assertEqual(case["hidden"]["merged_sha"], self.merged)

    def test_no_test_no_block(self):
        self.assertEqual(H.hidden_block(self.repo.path, self.base, self.base, environ=self.env),
                         (None, ["the merged PR changed no test file"]))
        self.assertEqual(H.hidden_block(self.repo.path, "e" * 40, self.merged, environ=self.env)[0], None)

    def test_read_only(self):
        before = (self.repo.git("for-each-ref"), self.repo.git("status", "--porcelain"),
                  self.repo.git("count-objects", "-v"))
        H.hidden_block(self.repo.path, self.base, self.merged, environ=self.env)
        self.assertEqual(before, (self.repo.git("for-each-ref"), self.repo.git("status", "--porcelain"),
                                  self.repo.git("count-objects", "-v")))


# --- 1.3.0 V4: F2P -------------------------------------------------------------------------------------------------

CHECK = 'for f in "$@"; do sh "$f" || exit 1; done\n'
FLAKY = ('n=$(cat "$CNT"); echo $((n+1)) > "$CNT"\n'
         "grep -q '^hi$' src/greet.txt && [ \"$n\" != 2 ]\n")


def f2p_repo(tmp):
    """base: greet.txt says hello; merged: it says hi and three tests come — one that fails on the base (ok), one that
    passes there too (no F2P), one that fails its second run on the merged commit (flaky)."""
    repo = GitRepo.create(tmp, name="app", files={"README.md": "app\n", "check.sh": CHECK, "src/greet.txt": "hello\n"})
    base = repo.head()
    repo.write("src/greet.txt", "hi\n")
    repo.write("tests/greet_test.sh", "grep -q '^hi$' src/greet.txt\n")
    repo.write("tests/always_test.sh", "grep -q app README.md\n")
    repo.write("tests/flaky_test.sh", FLAKY)
    repo.write("tests/fixtures/words.txt", "w\n")
    merged = repo.commit("feat: hi (#9)")
    return repo, base, merged


def f2p_case(base, merged, block, test):
    c = _case()
    c["base_sha"] = base
    c["hidden"] = dict(block, cmd="sh check.sh {files}", files=[f for f in block["files"] if f["path"] == test])
    return c


class Verify(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gx-hidden-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, self.base, self.merged = f2p_repo(self.tmp)
        self.block, _ = H.hidden_block(self.repo.path, self.base, self.merged, pr=9, environ=self.repo.env)
        self.cnt = os.path.join(self.tmp, "count")
        with open(self.cnt, "w") as f:
            f.write("0")
        self.env = dict(self.repo.env, HOME=self.tmp, GLD_ENGINE_HOME=os.path.join(self.tmp, "gld"), CNT=self.cnt)
        self.run = H.ShellRun(self.env)

    def facts(self):
        return (self.repo.git("for-each-ref"), self.repo.git("status", "--porcelain"), self.repo.git("worktree", "list"),
                self.repo.git("count-objects", "-v"))

    def verify(self, test, runs=3):
        return evalrun.verify_case(f2p_case(self.base, self.merged, self.block, test), self.repo.path, self.env,
                                   self.run, os.path.join(self.tmp, "w"), runs=runs, version="9.9.9")

    def test_fail_to_pass_is_verified(self):
        before = self.facts()
        row = self.verify("tests/greet_test.sh")
        self.assertTrue(row["ok"], row)
        v = row["verified"]
        self.assertEqual({k: v[k] for k in ("base_fail", "merge_pass", "merge_runs", "flaky", "engine")},
                         {"base_fail": True, "merge_pass": 3, "merge_runs": 3, "flaky": False, "engine": "9.9.9"})
        self.assertEqual(self.facts(), before, "the user's checkout: no ref, worktree, object or file")
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "w")), "the clone is removed")

    def test_a_test_that_passes_on_the_base_is_not_verified(self):
        row = self.verify("tests/always_test.sh")
        self.assertEqual((row["ok"], row["why"], row["verified"]["base_fail"]),
                         (False, "the tests do not fail on the base", False))

    def test_flaky_on_the_merged_commit_is_not_verified(self):
        row = self.verify("tests/flaky_test.sh")
        self.assertEqual((row["ok"], row["why"]), (False, "flaky on the merged commit (2/3 passed)"))
        self.assertEqual((row["verified"]["flaky"], row["verified"]["merge_pass"]), (True, 2))

    def test_support_files_are_written_and_a_branch_change_is_marked(self):
        tree = os.path.join(self.tmp, "tree")
        self.repo.git("worktree", "add", "-q", "--detach", tree, self.base)
        self.addCleanup(self.repo.git, "worktree", "remove", "--force", tree)
        got = H.overlay(tree, self.block, self.env, changed=["tests/greet_test.sh", "src/x.py"])
        self.assertEqual(got, ["tests/greet_test.sh"])
        with open(os.path.join(tree, "tests", "fixtures", "words.txt")) as f:
            self.assertEqual(f.read(), "w\n")
        bad = dict(self.block, files=[dict(self.block["files"][0], path="../escape_test.sh")])
        with self.assertRaisesRegex(H.HiddenError, "not a plain repository path"):
            H.overlay(tree, bad, self.env)

    def write_cases(self, cases_dir, test):
        os.makedirs(cases_dir)
        c = f2p_case(self.base, self.merged, self.block, test)
        snap = "Issue 42: Add a greeting\n"
        c["issue"]["snapshot_sha256"] = evalset.sha256_text(snap)
        with open(os.path.join(cases_dir, "app-42.json"), "w") as f:
            json.dump(c, f)
        with open(os.path.join(cases_dir, "app-42.issue.md"), "w") as f:
            f.write(snap)

    def test_cli_table_and_write(self):
        cases = os.path.join(self.tmp, "cases")
        self.write_cases(cases, "tests/greet_test.sh")
        argv = ["evalset", "hidden", "verify", "--cases", cases, "--checkout", f"acme/app={self.repo.path}"]
        buf = io.StringIO()
        rc = evalrun.verify_cli(cli.build_parser().parse_args(argv), self.env, buf, run_factory=lambda w: self.run)
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertIn("| app-42 | 1 | 3/3 | — → — | 검증됨 |", buf.getvalue())
        self.assertIsNone(evalset.load_cases(cases)["app-42"]["hidden"]["verified"], "no --write: nothing written")
        buf = io.StringIO()
        rc = evalrun.verify_cli(cli.build_parser().parse_args(argv + ["--write"]), self.env, buf,
                                run_factory=lambda w: self.run)
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertTrue(evalset.load_cases(cases)["app-42"]["hidden"]["verified"]["base_fail"])

    def test_m2d2_the_run_render_gets_user_tmp_as_the_drivers_runs_do(self):
        """1.5.0 M2-D2 (word_app: sandbox_exceptions.allow_write {user_tmp}): SrtRun's render paths had no user_tmp, so
        render refused every after-run check and hidden test of such a repository (RunnerError — which then ended the
        runner). Now: user_tmp when the settings name the token (runner.with_user_tmp, the driver's rule), absent
        otherwise."""
        from gxengine import render, runner
        ut = os.path.realpath(tempfile.mkdtemp(prefix="gx-ut-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, ut, True)
        tctx = H.work_tree(self.repo.path, self.base, os.path.join(self.tmp, "tree"), self.env)
        self.addCleanup(self.repo.git, "worktree", "remove", "--force", tctx.work_tree)
        os.makedirs(os.path.join(self.tmp, "work", "gld"))                     # (SrtRun.__call__ makes it first)
        raw = {"format": 1, "commands": {H.HIDDEN_STEP: {"cmd": "true"}},
               "sandbox_exceptions": {"allow_write": ["{user_tmp}"]}}
        run = H.SrtRun(self.env, os.path.join(self.tmp, "gld"), os.path.join(self.tmp, "work"), "acme/app", "/bin/true",
                       evalset.PLUGIN_ROOT, user_tmp=lambda: ut)
        inp = lambda paths: runner._run_input(raw, H.HIDDEN_STEP, 1, 1, runner._with_dirs(paths, tctx), "true", 60)
        with self.assertRaisesRegex(runner.RunnerError, r"uses \{user_tmp\} but paths.user_tmp is not given"):
            inp(run.paths(tctx, "before"))                                   # what 1.5.0-dev rendered (m2-S runner.log)
        paths = run.paths(tctx, "after", raw)
        self.assertEqual(paths["user_tmp"], ut)
        self.assertIn(ut, render.render_srt(inp(paths))["filesystem"]["allowWrite"])
        plain = dict(raw, sandbox_exceptions={})
        self.assertNotIn("user_tmp", run.paths(tctx, "plain", plain), "only when the settings name the token")
        self.assertEqual(runner.with_user_tmp(raw, {}, resolve=lambda: ut), {"user_tmp": ut})

    def test_n5_no_label_in_a_runs_tmpdir(self):
        """1.5.3 N5: the run's TMPDIR was `<work>/gld/tmp/<label>` (after-test, hidden-behavior …) — a label carries a
        command name. Now `c-<n>`, a fresh one per run."""
        tctx = H.work_tree(self.repo.path, self.base, os.path.join(self.tmp, "tree"), self.env)
        self.addCleanup(self.repo.git, "worktree", "remove", "--force", tctx.work_tree)
        os.makedirs(os.path.join(self.tmp, "work", "gld"))
        run = H.SrtRun(self.env, os.path.join(self.tmp, "gld"), os.path.join(self.tmp, "work"), "acme/app", "/bin/true",
                       evalset.PLUGIN_ROOT, user_tmp=lambda: None)
        got = [run.paths(tctx, label)["run_tmp"] for label in ("after-test", "hidden-behavior", "after-test")]
        self.assertEqual([os.path.basename(p) for p in got], ["c-1", "c-2", "c-3"])
        for p in got:
            self.assertEqual(os.path.dirname(p), os.path.join(os.path.realpath(self.tmp), "work", "gld", "tmp"))

    @unittest.skipUnless(find_srt(), "srt not found (GLD_TEST_SRT / ~/.gld/srt / PATH)")
    def test_through_the_run_boundary(self):
        """The real srt (evalhidden.SrtRun: runner.run_named) — cli.main, no injected runner."""
        cases = os.path.join(self.tmp, "cases")
        self.write_cases(cases, "tests/greet_test.sh")
        env = dict(self.env, GLD_SRT_BIN=find_srt())
        buf = io.StringIO()
        rc = cli.main(["evalset", "hidden", "verify", "--cases", cases, "--checkout", f"acme/app={self.repo.path}",
                       "--runs", "2", "--write"], environ=env, out=buf)
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertIn("| app-42 | 1 | 2/2 |", buf.getvalue())
        self.assertEqual(evalset.load_cases(cases)["app-42"]["hidden"]["verified"]["merge_runs"], 2)
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "gld", "tmp", "evalset", "hidden", f"{os.getpid()}-1")))


def _case():
    import json
    with open(os.path.join(os.path.dirname(__file__), "fixtures", "contracts", "evalset-case.example.json"),
              encoding="utf-8") as f:
        return json.load(f)


if __name__ == "__main__":
    unittest.main()
