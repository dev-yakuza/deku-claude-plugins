"""gates/gate_precommit.py `--base <sha>` (1.0.2, word_app #2016): INV2 protects the tests of the Issue's base.

#2016: an earlier attempt added `test/.../hanzi_first_frame_under_load_test.dart` on the Issue branch only;
the next attempt's deletion of it was refused as "테스트 파일 삭제 (INV2)" and the Issue stopped for a human
dismissed.md entry. The gate judged HEAD→index alone and could not tell the Issue's own test from main's.

Real git, the PreToolUse mode exactly as a role session's hook runs it (`--no-records --base <sha>`).
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.helpers.gitrepo import GitRepo

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(os.path.dirname(ENGINE), "gates", "gate_precommit.py")

OLD_CASES = """void main() {
  test('old one', () {
    expect(a(), 1);
    expect(b(), 2);
    expect(c(), 3);
  });
}
"""

NEW_CASES = """  test('new one', () {
    expect(x(), 10);
    expect(y(), 20);
    expect(z(), 30);
  });
"""


class _GateRepo(unittest.TestCase):
    """The repository and the hook call every case here uses (no test of its own)."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gx-gatebase-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = GitRepo.create(self.tmp, name="app", with_remote=False,
                                   files={"lib/a.dart": "int a() => 1;\n", "test/old_test.dart": OLD_CASES})
        self.base = self.repo.git("rev-parse", "HEAD")
        self.repo.git("checkout", "-q", "-b", "gld/1")

    # helpers ---------------------------------------------------------------------------
    def commit_on_branch(self, files, msg="branch work"):
        for rel, text in files.items():
            self.repo.write(rel, text)
        self.repo.git("add", "-A")
        self.repo.git("commit", "-q", "-m", msg)

    def hook(self, *extra, base="default", allowance=None):
        args = ["--no-records"] + (["--base", self.base if base == "default" else base] if base is not None else [])
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}})
        env = dict(self.repo.env, CLAUDE_PROJECT_DIR=self.repo.path)
        env.pop("GLD_ALLOWED_TEST_CHANGES", None)
        if allowance is not None:
            env["GLD_ALLOWED_TEST_CHANGES"] = allowance
        return subprocess.run(["python3", "-I", "-B", GATE] + args + list(extra), input=payload, cwd=self.repo.path,
                              env=env, capture_output=True, text=True, timeout=120)

    def assert_allowed(self, r):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def assert_blocked(self, r, text="INV2"):
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(text, r.stderr)



class GateBase(_GateRepo):
    # B1: whole files -------------------------------------------------------------------
    def test_deleting_a_test_the_issue_added_is_allowed(self):
        """#2016's shape: the test exists only on the Issue branch (added, then rewritten by later commits)."""
        self.commit_on_branch({"test/repro_test.dart": OLD_CASES.replace("old one", "repro")}, "repro")
        self.commit_on_branch({"test/repro_test.dart": OLD_CASES.replace("old one", "repro v2")}, "repro v2")
        self.repo.git("rm", "-q", "test/repro_test.dart")
        r = self.hook()
        self.assert_allowed(r)
        self.assertIn("base", r.stderr)          # the info note says why it passed
        self.assertIn("test/repro_test.dart", r.stderr)

    def test_deleting_a_test_of_the_base_is_refused(self):
        self.commit_on_branch({"lib/a.dart": "int a() => 2;\n"})
        self.repo.git("rm", "-q", "test/old_test.dart")
        r = self.hook()
        self.assert_blocked(r, "테스트 파일 삭제: test/old_test.dart")
        self.assertIn(self.base[:12], r.stderr)

    def test_without_base_the_issue_test_is_still_protected(self):
        """No --base (a human's own session, the repo's git hook) → the rule before 1.0.2."""
        self.commit_on_branch({"test/repro_test.dart": OLD_CASES}, "repro")
        self.repo.git("rm", "-q", "test/repro_test.dart")
        self.assert_blocked(self.hook(base=None), "테스트 파일 삭제: test/repro_test.dart")

    # fail-closed -----------------------------------------------------------------------
    def test_unusable_base_protects_everything(self):
        self.commit_on_branch({"test/repro_test.dart": OLD_CASES}, "repro")
        self.repo.git("rm", "-q", "test/repro_test.dart")
        # a commit on another line of history (not an ancestor of HEAD) where the file never existed
        self.repo.git("checkout", "-q", "--orphan", "elsewhere")
        self.repo.git("rm", "-rq", "--cached", ".")
        self.repo.write("other.txt", "x\n")
        self.repo.git("add", "other.txt")
        self.repo.git("commit", "-q", "-m", "unrelated root")
        unrelated = self.repo.git("rev-parse", "HEAD")
        self.repo.git("checkout", "-q", "-f", "gld/1")
        self.repo.git("rm", "-q", "test/repro_test.dart")
        cases = {
            "not an ancestor of HEAD": unrelated,
            "not a commit here": "0123456789abcdef0123456789abcdef01234567",
            "abbreviated": self.base[:12],
            "uppercase": self.base.upper(),
            "the render default": "none",
            "empty": "",
        }
        for why, b in cases.items():
            with self.subTest(why=why):
                r = self.hook(base=b)
                self.assert_blocked(r, "테스트 파일 삭제: test/repro_test.dart")
                self.assertIn("모든 테스트를 보호", r.stderr)

    def test_base_flag_without_value_is_fail_closed(self):
        self.commit_on_branch({"test/repro_test.dart": OLD_CASES}, "repro")
        self.repo.git("rm", "-q", "test/repro_test.dart")
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}})
        env = dict(self.repo.env, CLAUDE_PROJECT_DIR=self.repo.path)
        r = subprocess.run(["python3", "-I", "-B", GATE, "--no-records", "--base"], input=payload, cwd=self.repo.path,
                           env=env, capture_output=True, text=True, timeout=120)
        self.assert_blocked(r, "테스트 파일 삭제: test/repro_test.dart")

    # rename boundary -------------------------------------------------------------------
    def test_a_base_test_renamed_on_the_branch_stays_protected(self):
        self.repo.git("mv", "test/old_test.dart", "test/moved_test.dart")
        self.repo.git("commit", "-q", "-m", "rename")
        self.repo.git("rm", "-q", "test/moved_test.dart")
        self.assert_blocked(self.hook(), "테스트 파일 삭제: test/moved_test.dart")

    def test_an_issue_test_renamed_on_the_branch_is_still_the_issues(self):
        self.commit_on_branch({"test/repro_test.dart": OLD_CASES.replace("old one", "repro")}, "repro")
        self.repo.git("mv", "test/repro_test.dart", "test/repro2_test.dart")
        self.repo.git("commit", "-q", "-m", "rename repro")
        self.repo.git("rm", "-q", "test/repro2_test.dart")
        self.assert_allowed(self.hook())

    def test_a_copy_of_a_base_test_may_go_while_the_original_stays(self):
        self.commit_on_branch({"test/copy_test.dart": OLD_CASES}, "copy")
        self.repo.git("rm", "-q", "test/copy_test.dart")
        self.assert_allowed(self.hook())

    # B2: cases inside a base file ------------------------------------------------------
    def with_new_cases(self):
        text = OLD_CASES[:-2] + NEW_CASES + "}\n"     # the new case inside main(), after the old one
        self.commit_on_branch({"test/old_test.dart": text}, "new cases")
        return text

    def test_removing_a_case_the_issue_added_to_a_base_file_is_allowed(self):
        text = self.with_new_cases()
        self.repo.write("test/old_test.dart", text.replace(NEW_CASES, ""))
        self.repo.git("add", "-A")
        r = self.hook()
        self.assert_allowed(r)
        self.assertIn("단언 3줄", r.stderr)

    def test_removing_an_old_case_of_a_base_file_is_refused(self):
        text = self.with_new_cases()
        old_case = "  test('old one', () {\n    expect(a(), 1);\n    expect(b(), 2);\n    expect(c(), 3);\n  });\n"
        self.assertIn(old_case, text)
        self.repo.write("test/old_test.dart", text.replace(old_case, ""))
        self.repo.git("add", "-A")
        self.assert_blocked(self.hook(), "assertion 순감소")

    def test_new_and_old_cases_removed_together_count_only_the_old(self):
        """3 new + 3 old removed: only the 3 old count → still a block (≥3)."""
        text = self.with_new_cases()
        self.repo.write("test/old_test.dart", "void main() {\n}\n")
        self.repo.git("add", "-A")
        self.assert_blocked(self.hook(), "assertion 순감소 (~3줄")
        del text

    def test_an_identical_line_counts_once_per_copy(self):
        """HEAD has `expect(a(), 1);` twice (base once): removing both → one is the Issue's, one is the base's."""
        text = OLD_CASES.replace("    expect(b(), 2);\n", "    expect(a(), 1);\n    expect(b(), 2);\n")
        self.commit_on_branch({"test/old_test.dart": text}, "dup")
        self.repo.write("test/old_test.dart", text.replace("    expect(a(), 1);\n", "")
                        .replace("    expect(b(), 2);\n", "").replace("    expect(c(), 3);\n", ""))
        self.repo.git("add", "-A")
        # removed: a×2, b, c = 4 lines; one `a` is the Issue's → 3 counted → block
        self.assert_blocked(self.hook(), "assertion 순감소 (~3줄")

    def test_skip_directive_is_not_relaxed(self):
        """B3 stays: a new test gets deleted, not skipped (a focus can silence base tests elsewhere)."""
        self.commit_on_branch({"test/repro_test.dart": OLD_CASES}, "repro")
        self.repo.write("test/repro_test.dart", OLD_CASES.replace("test('old one'", "test('old one', skip: true"))
        self.repo.git("add", "-A")
        self.assert_blocked(self.hook(), "skip/focus")


OLD_CASE = "  test('old one', () {\n    expect(a(), 1);\n    expect(b(), 2);\n    expect(c(), 3);\n  });\n"
MOVED_FILE = """void main() {
  test('moved', () {
    expect(a(), 1);
    expect(b(), 2);
    expect(c(), 3);
    expect(a(), 1 + 0);
  });
}
"""


class GateMoves(_GateRepo):
    """B2m (1.1.3, jli #274): a removed assertion line whose same text another test file gained over the judged
    range (Issue base..index; HEAD..index without a base) is a move, not a drop — as a multiset. And the engine's
    per-Issue allowance (GLD_ALLOWED_TEST_CHANGES) lets removals in exactly the listed paths through."""

    def remove_old_case(self):
        self.repo.write("test/old_test.dart", OLD_CASES.replace(OLD_CASE, ""))
        self.repo.git("add", "-A")

    def test_274_move_into_a_new_file_over_two_commits_is_allowed(self):
        """#274: commit 1 adds the new file with the same 3 expectations (and more); commit 2 deletes the originals."""
        self.commit_on_branch({"test/url_safety_net_test.dart": MOVED_FILE}, "safety net")
        self.remove_old_case()
        r = self.hook()
        self.assert_allowed(r)
        self.assertIn("단언 3줄(이동)", r.stderr)
        self.assertIn("test/old_test.dart → test/url_safety_net_test.dart (3)", r.stderr)

    def test_without_base_a_move_from_an_earlier_commit_still_counts(self):
        """No --base: the judged range is HEAD..index, where the copy was not added — the rule before 1.1.3."""
        self.commit_on_branch({"test/url_safety_net_test.dart": MOVED_FILE}, "safety net")
        self.remove_old_case()
        self.assert_blocked(self.hook(base=None), "assertion 순감소 (~3줄")

    def test_a_removal_with_no_added_copy_still_blocks(self):
        self.commit_on_branch({"test/url_safety_net_test.dart": MOVED_FILE.replace("expect(", "expectLater(")},
                              "different text")
        self.remove_old_case()
        self.assert_blocked(self.hook(), "assertion 순감소 (~3줄")

    def test_a_copy_already_on_the_base_is_no_move(self):
        """The other file had the same lines on the base already: nothing was ADDED there."""
        self.repo.git("checkout", "-q", "main")
        self.commit_on_branch({"test/other_test.dart": MOVED_FILE}, "other on base")
        self.base = self.repo.git("rev-parse", "HEAD")
        self.repo.git("checkout", "-q", "-B", "gld/1")
        self.remove_old_case()
        self.assert_blocked(self.hook(), "assertion 순감소 (~3줄")

    def test_multiset_each_added_copy_covers_one_removal(self):
        dup = "void main() {\n  test('d', () {\n" + "    expect(a(), 1);\n" * 4 + "  });\n}\n"
        self.repo.git("checkout", "-q", "main")
        self.commit_on_branch({"test/dup_test.dart": dup}, "dup on base")
        self.base = self.repo.git("rev-parse", "HEAD")
        self.repo.git("checkout", "-q", "-B", "gld/1")
        self.commit_on_branch({"test/new_test.dart": "void main() {\n  expect(a(), 1);\n}\n"}, "one copy")
        self.repo.write("test/dup_test.dart", "void main() {\n}\n")
        self.repo.git("add", "-A")
        # 4 removed, 1 added copy → 3 count
        self.assert_blocked(self.hook(), "assertion 순감소 (~3줄")
        self.repo.git("reset", "-q", "--hard")
        self.commit_on_branch({"test/new_test.dart": "void main() {\n" + "  expect(a(), 1);\n" * 4 + "}\n"},
                              "four copies")
        self.repo.write("test/dup_test.dart", "void main() {\n}\n")
        self.repo.git("add", "-A")
        self.assert_allowed(self.hook())

    def test_a_copy_added_in_this_commit_covers_one_drop_only(self):
        """A move inside the commit plus 3 unrelated removals: the copies cancel the move once, not the others too."""
        self.repo.git("checkout", "-q", "main")
        self.commit_on_branch({"test/c_test.dart": OLD_CASES.replace("a()", "p()").replace("b()", "q()")
                               .replace("c()", "r()")}, "c on base")
        self.base = self.repo.git("rev-parse", "HEAD")
        self.repo.git("checkout", "-q", "-B", "gld/1")
        self.repo.write("test/url_safety_net_test.dart", OLD_CASES.replace("old one", "moved"))   # exactly the 3
        self.repo.write("test/old_test.dart", OLD_CASES.replace(OLD_CASE, ""))
        self.repo.write("test/c_test.dart", "void main() {\n}\n")
        self.repo.git("add", "-A")
        # removed 6 (3 moved + 3 of c), added 3 (the move's copies): 3 count, as before 1.1.3
        self.assert_blocked(self.hook(), "assertion 순감소 (~3줄")

    def test_engine_allowance_lets_only_the_listed_path_through(self):
        self.remove_old_case()
        r = self.hook(allowance=json.dumps(["test/old_test.dart"]))
        self.assert_allowed(r)
        self.assertIn("engine allowance", r.stderr)
        self.assertIn("test/old_test.dart", r.stderr)
        for other in (json.dumps(["test/other_test.dart"]), json.dumps([]), "", "not json",
                      json.dumps("test/old_test.dart"), json.dumps(["/abs/test/old_test.dart"])):
            with self.subTest(allowance=other):
                self.assert_blocked(self.hook(allowance=other), "assertion 순감소 (~3줄")

    def test_engine_allowance_never_allows_deleting_the_file_or_a_skip(self):
        listed = json.dumps(["test/old_test.dart"])
        self.repo.git("rm", "-q", "test/old_test.dart")
        self.assert_blocked(self.hook(allowance=listed), "테스트 파일 삭제: test/old_test.dart")
        self.repo.git("reset", "-q", "--hard")
        self.repo.write("test/old_test.dart", OLD_CASES.replace("test('old one'", "test('old one', skip: true"))
        self.repo.git("add", "-A")
        self.assert_blocked(self.hook(allowance=listed), "skip/focus")

    def test_removals_mode_reports_moved_and_unmoved_lines(self):
        """`--test-removals --base` (the engine's check before a leader's `moved` allowance): base..HEAD."""
        self.commit_on_branch({"test/url_safety_net_test.dart": MOVED_FILE}, "safety net")
        self.repo.write("test/old_test.dart", "void main() {\n}\n")
        self.repo.git("add", "-A")
        self.repo.git("commit", "-q", "-m", "drop originals")

        def ask(base):
            return subprocess.run(["python3", "-I", "-B", GATE, "--test-removals", "--base", base], cwd=self.repo.path,
                                  env=dict(self.repo.env), capture_output=True, text=True, timeout=120)
        r = ask(self.base)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["files"], [{"path": "test/old_test.dart", "from": "test/old_test.dart",
                                                          "deleted": False, "removed": 3, "unmoved": 0}])
        self.repo.write("test/url_safety_net_test.dart", "void main() {\n}\n")
        self.repo.git("add", "-A")
        self.repo.git("commit", "-q", "-m", "drop the copy too")
        self.assertEqual(json.loads(ask(self.base).stdout)["files"][0]["unmoved"], 3)
        self.assertEqual(ask("HEAD").returncode, 64)


def load_gate(name="gx_gate_for_gate_base_test"):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, GATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class GoldenGlobDialect(unittest.TestCase):
    """1.5.13 W3 (v157-d §6 d): B1's golden globs are the engine's `path_rules` globs, matched in the gate as the
    engine matches them (gxengine/globs.py U3) — a table of globs × paths on which both answers must be the same.
    The rows marked in BEFORE are the ones the earlier translation (a trailing `/` → `/**`, then the gate's git
    dialect) answered differently: a character class and a wildcard-less directory."""

    GLOBS = ["goldens/**", "goldens/", "goldens", "goldens/home.png", "**/*.png", "test/**/goldens/**", "**",
             "**/**", "goldens/**/**", "a**b/*.png", "**.png", "shots/[ab].png", "shots/[!a].png", "shots/a]b.png",
             "snap\\x.png", "shots/?.png", "*/golden/*", "goldens/**/", "/abs/x", "a//b", "./x", "x/{issue}/y"]
    PATHS = ["goldens/home.png", "goldens/sub/x.png", "goldens", "goldens2/x.png", "x/goldens/y.png", "home.png",
             "a/b/c.png", "test/goldens/a.png", "test/x/y/goldens/a.png", "axxb/p.png", "ab/p.png", "a/b/p.png",
             "shots/a.png", "shots/b.png", "shots/c.png", "shots/[ab].png", "shots/[!a].png", "shots/a]b.png",
             "snap\\x.png", "shots/ab.png", "q/golden/r", "q/golden/r/s", "x.png"]
    BEFORE = {("goldens", "goldens/home.png"), ("goldens", "goldens/sub/x.png"),
              ("goldens/home.png", "goldens/home.png/x"),
              ("shots/[ab].png", "shots/a.png"), ("shots/[ab].png", "shots/b.png"),
              ("shots/[ab].png", "shots/[ab].png"), ("shots/[!a].png", "shots/b.png"),
              ("shots/[!a].png", "shots/c.png"), ("shots/[!a].png", "shots/[!a].png")}

    @classmethod
    def setUpClass(cls):
        cls.gate = load_gate("gx_gate_for_golden_dialect_test")

    def engine(self, g, path):
        from gxengine import globs
        try:
            return globs.match(g, path)
        except ValueError:
            return False                         # the engine refuses such a config: nothing is a golden

    def test_the_gate_answers_as_the_engine(self):
        rows = 0
        for g in self.GLOBS:
            for path in self.PATHS + ["goldens/home.png/x"]:
                with self.subTest(glob=g, path=path):
                    self.assertEqual(self.gate.golden_matches(path, [g]), self.engine(g, path))
                    rows += 1
        self.assertGreater(rows, 400)

    def test_the_rows_the_earlier_translation_got_wrong(self):
        old = lambda g, p: self.gate.glob_matches(g + "**" if g.endswith("/") else g, p)      # noqa: E731
        for g, path in self.BEFORE:
            with self.subTest(glob=g, path=path):
                self.assertNotEqual(old(g, path), self.engine(g, path))
                self.assertEqual(self.gate.golden_matches(path, [g]), self.engine(g, path))
        self.assertTrue(self.engine("shots/[ab].png", "shots/[ab].png"), "the engine has no character class")
        self.assertFalse(self.engine("goldens", "goldens/home.png"), "nor a directory prefix")


class NamesPathCopy(unittest.TestCase):
    """1.5.13 W2: the gate's own copy of globs.names_path (it runs without the engine) answers the same, and the hook
    check uses it — a hand-written hook that runs `legacy_gate_precommit.py` is not ours (it moves to .local)."""

    def test_the_same_answers(self):
        from gxengine import globs
        from tests.test_globs import NAMES
        gate = load_gate("gx_gate_for_names_path_test")
        for text, needle, dirs, prefix, _want in NAMES:
            if prefix:
                continue
            for d in (False, True):
                with self.subTest(text=text, needle=needle, dirs=d):
                    self.assertIs(gate._names_path(text, needle, dirs=d), globs.names_path(text, needle, dirs=d))

    def test_the_hook_check(self):
        import contextlib
        import io
        gate = load_gate("gx_gate_for_detect_test")
        with tempfile.TemporaryDirectory() as d:
            hook = os.path.join(d, "pre-commit")
            for text, want in (('#!/bin/sh\npython3 "$ROOT/.claude/guild/gates/scripts/gate_precommit.py" --git-hook\n',
                                "guild"),
                               ("#!/bin/sh\npython3 tools/legacy_gate_precommit.py\n", "none"),
                               ("#!/bin/sh\npython3 gate_precommit.py.bak\n", "none")):
                with open(hook, "w") as f:
                    f.write(text)
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(gate.main_detect_manager(["--detect-hook-manager", hook]), 0)
                self.assertEqual(out.getvalue().strip(), want, text)


class SkipFocusSplit(unittest.TestCase):
    """1.2.0 A3: SKIP_RE (B3) is SKIP_ONLY_PATTERN | FOCUS_PATTERN — the pattern of before, character for character —
    and the two parts tell a skip from a focus directive (the engine's test-change disclosure records a skip and still
    refuses a focus directive)."""

    BEFORE = (r"\b(xit|xdescribe|xtest|xcontext|pytest\.mark\.skip|todo!\()"
              r"|\.skip\(\s*(?:\)|['\"])"
              r"|(?<![\w.])@(Skip|Ignore|Disabled)\b"
              r"|\bskip\s*[:=]\s*(true|True)\b"
              r"|^\s*#\[ignore\]"
              r"|\b(it|describe|test|context)\.only\s*\(|\b(fit|fdescribe|ftest)\s*\(")

    def test_the_union_is_the_pattern_of_before(self):
        import re
        g = load_gate()
        self.assertEqual((g.SKIP_RE.pattern, g.SKIP_RE.flags), (self.BEFORE, re.compile("", re.IGNORECASE).flags))

    def test_each_line_is_a_skip_or_a_focus(self):
        g = load_gate()
        for line, skip, focus in (("xit('a', () {});", True, False), ("test('s', () {}, skip: true);", True, False),
                                  ("  #[ignore]", True, False), ("@Disabled", True, False),
                                  ("it.skip('r')", True, False), ("pytest.mark.skip", True, False),
                                  ("fit('f', () {});", False, True), ("describe.only('x', () {", False, True),
                                  ("test.ONLY(", False, True), ("fdescribe(", False, True),
                                  ("fit('f', () {}, skip: true);", True, True), ("list.skip(2)", False, False),
                                  ("expect(a, b);", False, False)):
            with self.subTest(line=line):
                self.assertEqual((bool(g.SKIP_ONLY_RE.search(line)), bool(g.FOCUS_RE.search(line))), (skip, focus))
                self.assertEqual(bool(g.SKIP_RE.search(line)), skip or focus)


class GateDisclosure(_GateRepo):
    """1.2.0 A3: GLD_DISCLOSE_TEST_CHANGES=1 — the gld engine's own session with allow-test-change in effect — records
    B1 / B2 / a skip as info lines and still blocks a focus directive; absent (a person's commit) or any other value,
    the gate of before. The full equivalence with policy.allowance is test_policy_allowance.GateSwitched."""

    def env(self, value):
        env = dict(self.repo.env, CLAUDE_PROJECT_DIR=self.repo.path)
        for name in ("GLD_ALLOWED_TEST_CHANGES", "GLD_DISCLOSE_TEST_CHANGES"):
            env.pop(name, None)
        if value is not None:
            env["GLD_DISCLOSE_TEST_CHANGES"] = value
        return env

    def hook_env(self, value):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}})
        return subprocess.run(["python3", "-I", "-B", GATE, "--no-records", "--base", self.base], input=payload,
                              cwd=self.repo.path, env=self.env(value), capture_output=True, text=True, timeout=120)

    def test_a_base_test_deleted_is_recorded_in_the_engine_s_session_only(self):
        self.repo.git("rm", "-q", "test/old_test.dart")
        r = self.hook_env("1")
        self.assert_allowed(r)
        self.assertIn("테스트 파일 삭제: test/old_test.dart", r.stderr)
        self.assertIn("test-deleted 로 신고", r.stderr)
        self.assert_blocked(self.hook_env(None), "테스트 파일 삭제: test/old_test.dart")

    def test_a_net_drop_and_a_skip_are_recorded(self):
        self.repo.write("test/old_test.dart", "void main() {\n  test('old one', () {}, skip: true);\n}\n")
        self.repo.git("add", "-A")
        r = self.hook_env("1")
        self.assert_allowed(r)
        self.assertIn("assertion 순감소 (~3줄", r.stderr)
        self.assertIn("skip 지시자 추가 1건: test/old_test.dart", r.stderr)
        self.assertIn("assertion-decrease 로 신고", r.stderr)
        self.assert_blocked(self.hook_env(None), "skip/focus")

    def test_a_focus_directive_is_still_refused(self):
        for line in ("  fit('f', () {});\n", "  test.only('f', () {});\n", "  fit('f', () {}, skip: true);\n"):
            with self.subTest(line=line):
                self.repo.git("reset", "-q", "--hard")
                self.repo.write("test/old_test.dart", OLD_CASES[:-2] + line + "}\n")
                self.repo.git("add", "-A")
                r = self.hook_env("1")
                self.assert_blocked(r, "테스트 focus 지시자 추가 1건: test/old_test.dart")
                self.assertNotIn("skip 지시자 추가", r.stderr)

    def test_any_other_value_is_the_gate_of_before(self):
        self.repo.git("rm", "-q", "test/old_test.dart")
        for value in ("true", "0", "yes", " 1"):
            with self.subTest(value=value):
                r = self.hook_env(value)
                self.assert_blocked(r, "테스트 파일 삭제: test/old_test.dart")
                self.assertIn("값이 1 이 아니어서", r.stderr)
        self.assert_blocked(self.hook_env(""), "테스트 파일 삭제")

    def test_an_installed_copy_through_the_real_hook(self):
        """The repository's copy run by git's own pre-commit hook (gates/pre-commit.sh): an engine session's commit
        (the variable inherited by git and the hook) goes through, a person's (no variable) is refused."""
        scripts = os.path.join(self.repo.path, ".claude", "guild", "gates", "scripts")
        os.makedirs(scripts)
        shutil.copy(GATE, os.path.join(scripts, "gate_precommit.py"))
        self.repo.git("add", "-A")
        self.repo.git("commit", "-q", "-m", "install the gate")
        hooks = os.path.join(self.repo.path, ".git", "hooks")
        os.makedirs(hooks, exist_ok=True)
        shutil.copy(os.path.join(os.path.dirname(GATE), "pre-commit.sh"), os.path.join(hooks, "pre-commit"))
        os.chmod(os.path.join(hooks, "pre-commit"), 0o755)
        self.repo.git("config", "core.hooksPath", hooks)
        self.repo.git("rm", "-q", "test/old_test.dart")

        def commit(value):
            env = self.env(value)
            env.pop("CLAUDE_PROJECT_DIR")
            return subprocess.run(["git", "commit", "-q", "-m", "drop a base test"], cwd=self.repo.path, env=env,
                                  capture_output=True, text=True, timeout=120)
        r = commit(None)
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertIn("테스트 파일 삭제", r.stderr)
        r = commit("1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("거부하지 않고 기록", r.stderr)


# The engine side (the role session's hook renders `--base <Issue base>`; `none` when absent; a bad
# value refused): tests/test_render.py test_s9_hook_and_aux_denies, test_gate_hook_base_is_the_issue_base_or_none.


if __name__ == "__main__":
    unittest.main()


class GoldenPaths(_GateRepo):
    """1.5.7 D (H13, decided 12-23): B1 treats a deleted file under the engine settings' golden paths (`path_rules`
    verification / category golden) as a deleted test file, also outside a test folder; no golden rule → as before."""

    def setUp(self):
        super().setUp()
        self.commit_on_branch({"goldens/home.png": "PNG-bytes-home\n", "assets/icon.png": "PNG-bytes-icon\n"}, "base")
        self.base = self.repo.git("rev-parse", "HEAD")

    def settings(self, globs, raw=None):
        rules = [{"kind": "verification", "category": "golden", "globs": globs},
                 {"kind": "verification", "category": "test", "globs": ["assets/**"]}]   # not golden: B1 ignores it
        text = raw if raw is not None else json.dumps({"format": 1, "commands": {"test": {"cmd": "t"}},
                                                       "path_rules": rules})
        self.commit_on_branch({".claude/guild/config.json": text}, "settings")

    def test_no_golden_rule_lets_the_deletion_through_as_before(self):
        self.repo.git("rm", "-q", "goldens/home.png")
        self.assert_allowed(self.hook())

    def test_a_golden_path_deletion_is_refused(self):
        for globs in (["goldens/**"], ["goldens/"], ["**/*.png"]):
            with self.subTest(globs=globs):
                self.repo.git("reset", "-q", "--hard", self.base)
                self.settings(globs)
                self.repo.git("rm", "-q", "goldens/home.png")
                self.assert_blocked(self.hook(), "테스트 파일 삭제: goldens/home.png")

    def test_only_the_golden_category_and_only_its_paths(self):
        self.settings(["goldens/**"])
        self.repo.git("rm", "-q", "assets/icon.png")
        self.assert_allowed(self.hook())

    def test_a_golden_the_issue_added_may_go(self):
        self.settings(["goldens/**"])
        self.commit_on_branch({"goldens/new.png": "PNG-new\n"}, "new golden")
        self.repo.git("rm", "-q", "goldens/new.png")
        self.assert_allowed(self.hook())

    def test_a_wildcard_less_golden_is_that_path_only(self):
        """1.5.13 W3: `goldens` in path_rules is the one path `goldens` to the engine — not the folder."""
        self.settings(["goldens"])
        self.repo.git("rm", "-q", "goldens/home.png")
        self.assert_allowed(self.hook())

    def test_unreadable_settings_change_nothing(self):
        self.settings(None, raw="{ not json")
        self.repo.git("rm", "-q", "goldens/home.png")
        self.assert_allowed(self.hook())
