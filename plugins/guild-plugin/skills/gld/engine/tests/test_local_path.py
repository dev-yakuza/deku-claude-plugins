"""1.5.2 A — a local home path never leaves the machine (jli #327 rc.5: a developer pasted pnpm's
` WARN  Issue while reading "<home>/.npmrc"` into docs/specs/327/execute-evidence.md, committed it, and the
security review's major did not stop it).

  outbound.home_forms / home_hits / mask_home   the current user's home (its literal path and the `/Users/<name>`
                                                `/home/<name>` forms of its account name) → `~`
  github._outgoing                              every text the engine sends to GitHub is masked before the scan
  gitops.added_lines                            the lines a range ADDS (a line the base had is never looked at)
  driver._local_path_return                     a work attempt that passed but added such a line → check-failed
                                                local-path (the on_fail path, like foreign-output)

The home and account name are passed in (or patched) — the tests never depend on who runs them.
"""

import os
import tempfile
import types
import unittest
from unittest import mock

from gxengine import codes, driver, github, gitops, outbound, statemachine
from tests.helpers.gitrepo import GitRepo

HOME = "/Users/alice"
CF = codes.CheckFailedReason
WORK = types.SimpleNamespace(id="implement", role_class=codes.RoleClass.WORK.value, kind="role")


class Forms(unittest.TestCase):
    def test_the_forms_of_one_home(self):
        self.assertEqual(outbound.home_forms(HOME), ["/Users/alice", "/home/alice"])
        self.assertEqual(outbound.home_forms("/home/bob/"), ["/Users/bob", "/home/bob"])
        self.assertEqual(outbound.home_forms("/var/lib/svc"), ["/var/lib/svc", "/Users/svc", "/home/svc"])

    def test_no_home_no_forms(self):
        for h in ("", "/", "~", None):
            with self.subTest(home=h), mock.patch.object(os.path, "expanduser", return_value=h or "~"):
                self.assertEqual(outbound.home_forms(h) if h is not None else outbound.home_forms(), [])

    def test_mask(self):
        line = ' WARN  Issue while reading "/Users/alice/.npmrc". EPERM: operation not permitted'
        self.assertEqual(outbound.mask_home(line, HOME),
                         ' WARN  Issue while reading "~/.npmrc". EPERM: operation not permitted')
        self.assertEqual(outbound.mask_home("cwd /home/alice\nat /Users/alice/x/y.ts:3", HOME),
                         "cwd ~\nat ~/x/y.ts:3")

    def test_another_account_or_a_longer_name_is_not_this_home(self):
        for text in ("/Users/alice2/x", "/Users/alice.b/x", "/Users/bob/x", "/srv/Users/alicex", "~/x", "alice"):
            with self.subTest(text=text):
                self.assertEqual(outbound.mask_home(text, HOME), text)
                self.assertEqual(outbound.home_hits(text, HOME), [])

    def test_hits_are_line_numbers(self):
        self.assertEqual(outbound.home_hits("a\nb /Users/alice/c\nd\n/home/alice\n", HOME), [2, 4])

    def test_default_is_the_running_user_s_home(self):
        with mock.patch.object(os.path, "expanduser", return_value="/home/carol"):
            self.assertEqual(outbound.mask_home("x /home/carol/.npmrc"), "x ~/.npmrc")


class Outgoing(unittest.TestCase):
    def test_engine_text_is_masked_before_the_scan(self):
        gh = types.SimpleNamespace(repo="o/r", plugin_root="/p")
        seen = []
        with mock.patch.object(os.path, "expanduser", return_value=HOME), \
                mock.patch.object(outbound, "check_text", side_effect=lambda t, root, *a: seen.append(t) or t):
            got = github._outgoing(gh, "run: /Users/alice/proj/a.ts failed", head="<!-- m -->\n", tail="\nend")
        self.assertEqual(got, "<!-- m -->\nrun: ~/proj/a.ts failed\nend")
        self.assertEqual(seen, [got])


class AddedLines(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-localpath-")
        tmp = os.path.realpath(self._tmp.name)
        self.repo = GitRepo.create(tmp, files={"README.md": "old /Users/alice/kept\n"})
        self.base = self.repo.head()
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(tmp, ".gld-repo-1"), "gld/1",
                                                self.base, base_env=self.repo.env)
        self.wt = self.ctx.work_tree

    def tearDown(self):
        self._tmp.cleanup()

    def commit(self, files, message="c"):
        for rel, text in files.items():
            self.repo.write(rel, text, cwd=self.wt)
        return self.repo.commit(message, cwd=self.wt)

    def test_only_added_lines_with_their_numbers(self):
        head = self.commit({"README.md": "old /Users/alice/kept\nnew line\n",
                            "docs/specs/1/execute-evidence.md": "# e\n\n WARN reading \"/Users/alice/.npmrc\"\n"})
        got = gitops.added_lines(self.ctx, self.base, head)
        self.assertIn(("README.md", 2, "new line"), got)
        self.assertIn(("docs/specs/1/execute-evidence.md", 3, ' WARN reading "/Users/alice/.npmrc"'), got)
        self.assertNotIn("old /Users/alice/kept", [t for _, _, t in got])
        self.assertEqual(gitops.added_lines(self.ctx, head, head), [])

    def test_the_return(self):
        """The scenario: implement passed with the evidence line → check-failed local-path, the errors name the
        file and line (masked); the attempt after it that writes `~` passes."""
        bad = self.commit({"docs/specs/1/execute-evidence.md": ' WARN  Issue while reading "/Users/alice/.npmrc"\n'})
        e = types.SimpleNamespace(stage=4, ctx=self.ctx, lines=[],
                                  log=lambda event, **f: e.lines.append(dict(f, event=event)))
        fx = {"start_head": self.base, "end_head": bad}
        with mock.patch.object(os.path, "expanduser", return_value=HOME):
            out = driver._local_path_return(e, WORK, 1, statemachine.Outcome("done"), fx)
        self.assertEqual((out.status, out.code, out.detail), ("failed", "check-failed", CF.LOCAL_PATH.value))
        self.assertEqual(len(out.errors), 1)
        self.assertIn("docs/specs/1/execute-evidence.md:1", out.errors[0])
        self.assertIn("`~`", out.errors[0])
        self.assertNotIn("/Users/alice", out.errors[0] + e.lines[-1]["note"])
        self.assertEqual(fx["local_path"], [{"path": "docs/specs/1/execute-evidence.md", "line": 1}])
        good = self.commit({"docs/specs/1/execute-evidence.md": ' WARN  Issue while reading "~/.npmrc"\n'})
        done = statemachine.Outcome("done")
        with mock.patch.object(os.path, "expanduser", return_value=HOME):
            self.assertIs(driver._local_path_return(e, WORK, 2, done, {"start_head": bad, "end_head": good}), done)

    def test_nothing_to_look_at(self):
        head = self.commit({"a.md": "/Users/alice/x\n"})
        e = types.SimpleNamespace(stage=4, ctx=self.ctx, lines=[], log=lambda *a, **k: None)
        fx = {"start_head": self.base, "end_head": head}
        failed = statemachine.Outcome("failed", code="check-failed")
        judge = types.SimpleNamespace(id="qa", role_class="judge", kind="role")
        with mock.patch.object(os.path, "expanduser", return_value=HOME):
            for step, outcome, f, stage in ((WORK, failed, fx, 4), (WORK, statemachine.Outcome("done"), None, 4),
                                            (WORK, statemachine.Outcome("done"), fx, 2)):
                with self.subTest(outcome=outcome.status, facts=f is not None, stage=stage):
                    e.stage = stage
                    self.assertIs(driver._local_path_return(e, step, 1, outcome, f), outcome)
            e.stage = 4
            out = driver._local_path_return(e, judge, 1, statemachine.Outcome("done"), fx)
            self.assertEqual(out.detail, CF.LOCAL_PATH.value)   # any role that commits — not only work roles


if __name__ == "__main__":
    unittest.main()
