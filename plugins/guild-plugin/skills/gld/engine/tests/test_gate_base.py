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


class GateBase(unittest.TestCase):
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

    def hook(self, *extra, base="default"):
        args = ["--no-records"] + (["--base", self.base if base == "default" else base] if base is not None else [])
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}})
        env = dict(self.repo.env, CLAUDE_PROJECT_DIR=self.repo.path)
        return subprocess.run(["python3", "-I", GATE] + args + list(extra), input=payload, cwd=self.repo.path,
                              env=env, capture_output=True, text=True, timeout=120)

    def assert_allowed(self, r):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def assert_blocked(self, r, text="INV2"):
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(text, r.stderr)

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
        r = subprocess.run(["python3", "-I", GATE, "--no-records", "--base"], input=payload, cwd=self.repo.path,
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


# The engine side (the role session's hook renders `--base <Issue base>`; `none` when absent; a bad
# value refused): tests/test_render.py test_s9_hook_and_aux_denies, test_gate_hook_base_is_the_issue_base_or_none.


if __name__ == "__main__":
    unittest.main()
