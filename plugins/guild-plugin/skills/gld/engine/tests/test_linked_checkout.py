"""1.5.1 D2-C (the MS-D1 report's last row, measured here): `dev` from a person's LINKED worktree checkout (`git worktree
add`) made the Issue's worktree and branch, recorded that checkout as `main_checkout`, and the first role session's
render refused it — the Issue worktree's git dir lives under the real main checkout's `.git/worktrees/`, and the real
main checkout is one of the other worktrees a role may not write in ("write root own_worktree … lies inside protected
path"): an engine-error stop after the start, nothing a person can answer.

Now the start refuses a linked worktree checkout before anything is made, and names the main checkout to start from;
a state recorded from one (before this) is refused on resume with the way out (`/gld rollback N`, start again — and
that rollback does remove the worktree and the branch); a linked worktree of a bare repository is refused as having no
main checkout. What `main_checkout` means in state.json is unchanged: the person's checkout the engine started from —
a main checkout.

The REAL engine units with the fake claude and fake gh (z_world, the test_e2e way), real git and srt. No paid call."""

import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import base64
import io

from gxengine import cli, driver, github, lifecycle, rollback, store
from tests import z_world as Z
from tests.test_flowqueue import FakeGh


class LinkedCheckout(unittest.TestCase):
    def setUp(self):
        self.tmp = Z.new_tmp()
        self.addCleanup(Z.rmtree, self.tmp)
        self.w = Z.ZWorld(self.tmp, cfg=Z.config({"sandbox_exceptions": {"allow_local_binding": True}}))
        self.linked = os.path.join(self.tmp, "app-linked")
        self.w.repo.git("worktree", "add", "-q", "--detach", self.linked)
        self.main = os.path.realpath(self.w.repo.path)

    def run_from(self, checkout):
        return driver.run_issue(Z.REPO, Z.ISSUE, "attended", Z.PLUGIN_ROOT, self.w.environ, checkout=checkout,
                                units=self.w.units(), out=self.w.out, stage=1)

    def test_dev_from_a_linked_worktree_is_refused_before_anything_is_made(self):
        self.w.script(Z.ROLE_STEPS)
        rc = self.run_from(self.linked)
        out = self.w.out.getvalue()
        self.assertEqual(rc, driver.EXIT_REFUSED, out)
        self.assertIsNone(self.w.state())
        self.assertIn("linked worktree", out)
        self.assertIn(self.main, out)
        self.assertNotIn("RenderError", out)
        self.assertEqual(self.w.claude_calls(), [])
        self.assertNotIn("gld/42", self.w.repo.git("branch", "--list", "gld/42"))
        self.assertNotIn("worktree " + os.path.realpath(self.w.worktree),
                         self.w.repo.git("worktree", "list", "--porcelain"))

    def test_the_main_checkout_starts_while_the_person_has_a_linked_one(self):
        """The person's linked worktree is one of the other worktrees (protected), the Issue runs to its PR."""
        self.w.script(Z.ROLE_STEPS)
        rc = self.run_from(self.w.repo.path)
        self.assertEqual(rc, driver.EXIT_OK, self.w.out.getvalue())
        st = self.w.state()
        self.assertIsNone(st["stop"])
        self.assertEqual(st["git"]["main_checkout"], self.main)
        with open(os.path.join(self.w.paths().attempt_dir("analyze", 1), "settings.json"), encoding="utf-8") as f:
            self.assertIn(os.path.realpath(self.linked), json.dumps(json.load(f)))

    def test_a_state_recorded_from_a_linked_worktree_is_refused_on_resume(self):
        """A run started before this fix (main_checkout = the linked checkout) is not resumed into the same render
        refusal: the resume says to roll back and start from the main checkout."""
        blocked = Z.role_scenario("analyze")
        blocked["structured_output"] = dict(Z.work_result(), status="blocked",
                                            blocked_by={"kind": "ambiguous", "note": "needs a decision"})
        self.w.add(blocked)
        rc = self.run_from(self.w.repo.path)
        self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        st = self.w.state()
        st["git"]["main_checkout"] = os.path.realpath(self.linked)
        store.save_state(self.w.paths(), st)
        self.w.out.truncate(0)
        self.w.out.seek(0)
        rc = self.run_from(None)
        out = self.w.out.getvalue()
        self.assertEqual(rc, driver.EXIT_REFUSED, out)
        self.assertIn("linked worktree", out)
        self.assertIn("/gld rollback 42", out)
        self.assertIn(self.main, out)
        # the way out the refusal names works: the rollback reads the linked checkout (MS-D1) and removes the
        # Issue worktree and its local branch (the blocked analysis left a file it does not take — the person clears it)
        subprocess.run(["git", "clean", "-fdq"], cwd=self.w.worktree, check=True, capture_output=True)
        rb = rollback.Rollback(self.w.engine_home, Z.REPO, Z.ISSUE, self.w.make_gh(Z.REPO, self.w.environ,
                                                                                     Z.PLUGIN_ROOT),
                               environ=self.w.environ)
        with mock.patch.object(rollback.github, "branch_head", return_value=None):    # no gld/42 on GitHub
            rb.run(apply=True)
        self.assertIn({"step": "worktree", "status": "done", "detail": "removed the worktree and the local branch"},
                      rb.report["steps"], rb.report)
        self.assertFalse(os.path.lexists(self.w.worktree), rb.report)
        self.assertEqual(self.w.repo.git("branch", "--list", "gld/42").strip(), "", rb.report)


class LinkedMain(unittest.TestCase):
    """`driver._linked_main` on plain git: a main checkout says nothing, a linked worktree names its main checkout, a
    linked worktree of a bare repository says there is no main checkout to start from."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(Z.rmtree, self.tmp)

    def git(self, cwd, *args):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    def test_main_linked_and_bare(self):
        main = os.path.join(self.tmp, "app")
        os.makedirs(main)
        self.git(main, "init", "-q")
        self.git(main, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "c")
        self.git(main, "worktree", "add", "-q", "--detach", os.path.join(self.tmp, "linked"))
        self.assertIsNone(driver._linked_main(main))
        said = driver._linked_main(os.path.join(self.tmp, "linked"))
        self.assertIn(f"a linked worktree of {os.path.realpath(main)}", said)
        self.assertIn("start the Issue from that main checkout", said)

        self.git(self.tmp, "clone", "-q", "--bare", main, "bare.git")
        bare = os.path.join(self.tmp, "bare.git")
        self.git(bare, "worktree", "add", "-q", "--detach", os.path.join(self.tmp, "bare-wt"))
        said = driver._linked_main(os.path.join(self.tmp, "bare-wt"))
        self.assertIn(f"the bare repository {os.path.realpath(bare)}", said)
        self.assertIn("no main checkout", said)


class SupervisorLinked(unittest.TestCase):
    """1.5.2 B: `sprint run` / `flow run --checkout <linked>` refused once at the start, before anything is made (no
    records folder, no detached supervisor, no GitHub call, no worktree, no claude) — the words and the exit code of
    dev's refusal. Before, the supervisor started and every member's `dev --checkout <the same path>` was refused one
    by one. From the main checkout both start as before (detached)."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(Z.rmtree, self.tmp)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.main = os.path.join(self.tmp, "app")
        os.makedirs(self.main)
        for args in (("init", "-q"), ("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty",
                                      "-m", "c"), ("worktree", "add", "-q", "--detach", os.path.join(self.tmp, "linked"))):
            subprocess.run(["git", *args], cwd=self.main, check=True, capture_output=True)
        self.linked = os.path.join(self.tmp, "linked")
        self.spawned, self.gh_calls = [], []

    def worktrees(self):
        return subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=self.main, check=True,
                              capture_output=True, text=True).stdout

    def cli(self, *argv):
        config = {"format": 1, "features": {"flow": True}}
        gh = FakeGh({"contents/.claude/guild/config.json": {
            "type": "file", "encoding": "base64", "content": base64.b64encode(json.dumps(config).encode()).decode()}})
        calls = self.gh_calls

        class U:
            def make_gh(self, repo, environ, plugin_root):
                calls.append(repo)
                return gh

        def spawn(argv, log_file, rc_file, env=None, cwd=None):
            self.spawned.append((argv, cwd))
            return 4711
        out = io.StringIO()
        with mock.patch.object(lifecycle, "spawn_detached", spawn), \
                mock.patch.object(cli.dashboardmod, "after_start", lambda *a, **k: None):
            rc = cli.main(list(argv), environ={"GLD_ENGINE_HOME": self.home, "HOME": self.home, "PATH":
                                               os.environ.get("PATH", "")}, out=out, units=U(), stage=4)
        return rc, out.getvalue()

    RUNS = (("sprint", "run", "--repo", "acme/app", "--tracker", "700"),
            ("flow", "run", "--repo", "acme/app", "--tracker", "800"))

    def test_a_linked_checkout_is_refused_at_the_start(self):
        before = self.worktrees()
        for run in self.RUNS:
            for extra in ((), ("--foreground",)):
                with self.subTest(run=run[0], extra=extra):
                    rc, out = self.cli(*run, "--checkout", self.linked, *extra)
                    self.assertEqual(rc, driver.EXIT_REFUSED, out)
                    self.assertIn(f"refused: {self.linked} is a linked worktree of {self.main}: start the Issue from "
                                  f"that main checkout (the Issue worktree's git data lives in the main checkout", out)
                    self.assertEqual(self.spawned, [])
                    self.assertEqual(self.gh_calls, [])
                    self.assertFalse(os.path.exists(os.path.join(self.home, "records")), os.listdir(self.home))
        self.assertEqual(self.worktrees(), before)

    def test_the_main_checkout_starts_the_supervisor(self):
        for run in self.RUNS:
            with self.subTest(run=run[0]):
                self.spawned.clear()
                rc, out = self.cli(*run, "--checkout", self.main)
                self.assertEqual(rc, 0, out)
                self.assertIn("supervisor started (pid 4711)", out)
                self.assertEqual([cwd for _, cwd in self.spawned], [self.main])


if __name__ == "__main__":
    unittest.main()
