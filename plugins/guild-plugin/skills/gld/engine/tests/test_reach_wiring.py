"""1.2.0 D5 extension, A wiring 1·2 (ops/v120-l10-slop-report.md §A 배선 필요 1, 2): with features.disclosure on the
developer's disclosure report carries the complexity row's `reach` — the new functions and classes looked up as words
in the branch's tree at its head (codequery.word_hits) —, and the replay variant `disclosure-on` computes the same row
over its checkout. Off: no complexity row at all (as before). A lookup that fails is the reach's `failed`; the
complexity numbers stand."""
import json
import os
import shutil
import subprocess
import tempfile
import types
import unittest
from unittest import mock

from gxengine import codes, driver, gitops, paths as pathsmod, replay, repoconfig
from tests.test_disclosure import CFG, OFF

NS = types.SimpleNamespace
WORK = NS(id="implement", kind=codes.StepKind.ROLE.value, role_class=codes.RoleClass.WORK.value)
ON = repoconfig.RepoConfig(dict(CFG.raw, features={"disclosure": True}))


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
                          env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                                   GIT_COMMITTER_EMAIL="t@t")).stdout.strip()


class Wiring(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.root, "lib"))
        os.makedirs(os.path.join(self.root, "test"))
        self.write("lib/page.dart", "void main() {}\n")
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")
        self.base = git(self.root, "rev-parse", "HEAD")
        self.write("lib/cart.dart", "int onlyForTests(int x) {\n  return x;\n}\nint used() => 1;\n")
        self.write("lib/page.dart", "void main() { used(); }\n")
        self.write("test/cart_test.dart", "void t() { onlyForTests(1); }\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "work")
        self.head = git(self.root, "rev-parse", "HEAD")
        self.environ = dict(os.environ, GLD_ENGINE_HOME=os.path.join(self.tmp, "home"))
        git_dir = os.path.join(self.root, ".git")
        ctx = gitops.GitContext(git_dir, git_dir, self.root, self.root, self.base, None, None)
        self.env = NS(issue=42, repo="acme/app", ctx=ctx, config=ON, mode=codes.RunMode.UNATTENDED.value, stage=4,
                      paths=pathsmod.EnginePaths(os.path.join(self.tmp, "home"), "acme/app", 42),
                      proc=NS(steps=[]), state={"steps": [], "totals": {"cost_usd": 0.0}}, log=mock.Mock(),
                      environ=self.environ)

    def write(self, rel, text):
        with open(os.path.join(self.root, rel), "w", encoding="utf-8") as f:
            f.write(text)

    def report(self):
        with mock.patch.object(driver, "_bug_issue", return_value=None), \
                mock.patch.object(driver, "_read_result", return_value={"status": "done", "exceptions": []}), \
                mock.patch.object(driver, "_disclosure_owners", return_value={}):
            return driver._disclosure_report(self.env, WORK, 1, {"end_head": self.head, "attempt_files": []})

    def names(self, reach, key):
        return [x["name"] for x in reach[key]]

    def test_the_engine_s_report(self):
        reach = self.report()["complexity"]["reach"]
        self.assertEqual(reach["status"], "ok")
        self.assertEqual(self.names(reach, "test_only"), ["onlyForTests"])
        self.assertEqual(self.names(reach, "single"), ["used"])

    def test_off_no_row(self):
        self.env.config = OFF                     # 1.2.0 K1: disclosure is on by default — written off here
        self.assertNotIn("complexity", self.report())

    def test_on_by_default(self):
        self.env.config = CFG
        self.assertEqual(self.report()["complexity"]["reach"]["status"], "ok")

    def test_a_failing_lookup(self):
        with mock.patch.object(driver.codequery, "word_hits", side_effect=RuntimeError("git grep failed")):
            cx = self.report()["complexity"]
        self.assertEqual(cx["reach"], {"status": "failed", "error": "RuntimeError: git grep failed"})
        self.assertEqual(cx["status"], "ok")

    def test_the_replay_variant_gives_the_same_row(self):
        mine = self.report()["complexity"]
        inp = {"steps": [{"id": "implement", "kind": "role", "name": "developer", "attempts": 1}]}
        brief = {"start_head": self.head, "base_sha": self.base}
        summ = replay.disclosure_summary(self.root, brief, inp, CFG.raw, 42, environ=self.environ, repo="acme/app")
        self.assertEqual(summ["complexity"], mine)


class Paragraph(unittest.TestCase):
    """A wiring 3: the done-gate disclosure section's last paragraph — test-only is used, removed or kept with its reason;
    single is a reference; it blocks nothing. It names the reach row's fields."""

    def test_the_reach_paragraph(self):
        from gxengine import instructions, schema
        last = instructions.disclosure_review_section().split("\n\n")[-1]
        self.assertTrue(last.startswith("`complexity.reach`"), last)
        self.assertEqual(last.count("\n"), 0, "one paragraph")
        for words in ("`rerun` the developer step (`simplify`) to use or remove it", "is in `note`", "a reference, not a defect",
                      "It blocks nothing and adds no reason to `escalate`."):
            self.assertIn(words, last)
        reach = schema.load_schema("disclosure")["$defs"]["complexity"]["oneOf"][0]["properties"]["reach"]
        text = json.dumps(reach)
        for field in ("test_only", "single"):
            self.assertIn(f"`{field}`", last)
            self.assertIn(f'"{field}"', text)


if __name__ == "__main__":
    unittest.main()
