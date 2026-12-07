"""1.1.6 (path audit F8, word_app #2070): worktree_prepare copies are refreshed on resume, after a base merge and after a
pull-request fast-forward — a copy no step changed follows the main checkout, a regenerated one is kept, a missing
one comes back (only where git ignores it), and nothing makes the tree dirty.

Git facts on a temporary repository; no process of the repository, no LLM, no network.
"""

import os
import shutil
import tempfile
import unittest

from gxengine import codes, driver, gitops, repoconfig
from tests.helpers.gitrepo import GitRepo


class Env:
    """The parts of driver.Env that _prepare_worktree / _refresh_prepared read."""

    def __init__(self, ctx, config):
        self.ctx, self.config, self.issue, self.state, self.lines, self.said = ctx, config, 42, None, [], []

    def log(self, event, **kw):
        self.lines.append((event, kw))

    def say(self, msg):
        self.said.append(msg)


class Refresh(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="gx-prep-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = GitRepo.create(self.root, files={"README.md": "init\n", ".gitignore": "lib/env/\ngen/\n",
                                                     "lib/app.dart": "app\n"})
        self.repo.write("lib/env/env.dart", "const a = 1;\n")            # generated, ignored, main checkout only
        self.repo.write("gen/data.db", "v1\n")
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(self.root, ".gld-repo-42"), "gld/42",
                                                self.repo.head(), base_env=self.repo.env)
        cfg = repoconfig.RepoConfig({"format": 1, "commands": {"test": {"cmd": "true"}},
                                     "worktree_prepare": [{"copy": "lib/env/**"}, {"copy": "gen/**"},
                                                          {"copy": "lib/app.dart"}]})
        self.env = Env(self.ctx, cfg)
        copied = driver._prepare_worktree(self.env)                       # what _start does
        self.assertEqual(copied, ["gen/data.db", "lib/env/env.dart"])     # a tracked file is never copied over
        self.env.state = {"prepared": driver._prepared_hashes(self.env, copied)}

    def wt(self, rel):
        with open(os.path.join(self.ctx.work_tree, rel), encoding="utf-8") as f:
            return f.read()

    def put_wt(self, rel, text):
        with open(os.path.join(self.ctx.work_tree, rel), "w", encoding="utf-8") as f:
            f.write(text)

    def test_a_copy_no_step_changed_follows_the_main_checkout(self):
        self.repo.write("lib/env/env.dart", "const a = 2; // regenerated on main\n")
        self.assertEqual(driver._refresh_prepared(self.env, "resume"), ["lib/env/env.dart"])
        self.assertEqual(self.wt("lib/env/env.dart"), "const a = 2; // regenerated on main\n")
        self.assertEqual(self.env.state["prepared"]["lib/env/env.dart"],
                         driver._sha256_file(os.path.join(self.repo.path, "lib/env/env.dart")))
        self.assertTrue(gitops.tree_state(self.ctx)["clean"])
        self.assertEqual(driver._refresh_prepared(self.env, "resume"), [], "nothing new: nothing copied")

    def test_a_copy_a_step_changed_is_kept(self):
        self.put_wt("gen/data.db", "v1-issue\n")                          # a step regenerated it in the worktree
        self.repo.write("gen/data.db", "v2\n")
        self.assertEqual(driver._refresh_prepared(self.env, "base merged"), [])
        self.assertEqual(self.wt("gen/data.db"), "v1-issue\n")
        self.assertIn("kept", self.env.lines[-1][1]["note"])
        self.assertEqual(self.env.lines[-1][0], codes.LogEvent.WARNING.value)

    def test_a_missing_copy_comes_back_where_git_ignores_it(self):
        os.unlink(os.path.join(self.ctx.work_tree, "gen/data.db"))          # flutter clean
        self.repo.write("gen/new.bin", "n\n")                              # appeared on main since the start
        self.assertEqual(driver._refresh_prepared(self.env, "resume"), ["gen/data.db", "gen/new.bin"])
        self.assertEqual(self.wt("gen/new.bin"), "n\n")
        self.assertTrue(gitops.tree_state(self.ctx)["clean"])
        # a tracked file the Issue deleted is never brought back (it would dirty the tree)
        os.unlink(os.path.join(self.ctx.work_tree, "lib/app.dart"))
        self.repo.git("commit", "-qam", "the Issue removes app.dart", cwd=self.ctx.work_tree)
        self.assertEqual(driver._refresh_prepared(self.env, "resume"), [])
        self.assertFalse(os.path.exists(os.path.join(self.ctx.work_tree, "lib/app.dart")))
        self.assertFalse(gitops.is_ignored(self.ctx, "lib/app.dart"))
        self.assertTrue(gitops.is_ignored(self.ctx, "gen/data.db"))
        self.assertFalse(gitops.is_ignored(self.ctx, "README.md"))

    def test_an_issue_started_before_1_1_6_records_only_equal_copies(self):
        self.env.state = {}
        self.repo.write("lib/env/env.dart", "const a = 3;\n")
        self.assertEqual(driver._refresh_prepared(self.env, "resume"), [])
        self.assertEqual(self.wt("lib/env/env.dart"), "const a = 1;\n", "no record: unknown origin, kept")
        self.assertEqual(sorted(self.env.state["prepared"]), ["gen/data.db"])

    def test_a_glob_the_main_checkout_has_no_file_for_is_a_warning(self):
        """1.2.0 DC4 (v120-ev2 D1): never a silent 0 copies — at the start and at each refresh."""
        self.assertEqual(self.env.lines, [], "every glob found its file at the start")
        os.unlink(os.path.join(self.repo.path, "gen/data.db"))           # the human cleaned the generated folder
        driver._refresh_prepared(self.env, "resume")
        warn = [kw for ev, kw in self.env.lines if (kw.get("data") or {}).get("kind") == "worktree-prepare"]
        self.assertEqual(len(warn), 1, self.env.lines)
        self.assertEqual(warn[0]["data"]["missing"], ["gen/**"])
        self.assertIn(f"worktree_prepare: 1 of 3 glob(s) found no file from {self.repo.path} — no file for gen/** ",
                      warn[0]["note"])
        self.assertTrue(warn[0]["note"].endswith("(resume)"))
        self.assertEqual(self.env.said, [f"warning: {warn[0]['note']}"])
        # a fresh Issue worktree from a checkout without any of the files: nothing copied, said and logged
        os.unlink(os.path.join(self.repo.path, "lib/env/env.dart"))
        env = Env(gitops.create_issue_worktree(self.repo.path, os.path.join(self.root, ".gld-repo-43"), "gld/43",
                                               self.repo.head(), base_env=self.repo.env), self.env.config)
        self.assertEqual(driver._prepare_worktree(env), [])
        self.assertEqual(len(env.lines), 1)
        self.assertEqual(env.lines[0][0], codes.LogEvent.WARNING.value)
        self.assertEqual(env.lines[0][1]["data"]["missing"], ["lib/env/**", "gen/**"])
        self.assertIn("worktree_prepare: 2 of 3 glob(s) found no file", env.said[0])
        self.assertTrue(env.said[0].endswith("(start)"))
        # a base / overlay tree (dest given) copies the same files and says nothing more
        tree = os.path.join(self.root, "base-tree")
        os.makedirs(tree)
        self.assertEqual(driver._prepare_worktree(env, tree), ["lib/app.dart"])
        self.assertEqual((len(env.lines), len(env.said)), (1, 1))

    def test_without_worktree_prepare_nothing_happens(self):
        self.env.config = repoconfig.RepoConfig({"format": 1, "commands": {"test": {"cmd": "true"}}})
        self.assertEqual(driver._refresh_prepared(self.env, "resume"), [])
        self.assertEqual(self.env.lines, [])


if __name__ == "__main__":
    unittest.main()


class Wiring(unittest.TestCase):
    def test_every_place_that_moves_the_trees_refreshes(self):
        """Resume, the base merge of a human rerun analyze and both fast-forwards (the places _refresh_base runs)."""
        import inspect
        for fn in (driver._reopen, driver._merge_base_for_analyze, driver.start_pr_review, driver._absorb_remote):
            with self.subTest(fn=fn.__name__):
                self.assertIn("_refresh_prepared(env", inspect.getsource(fn))
        self.assertIn('env.state["prepared"] = _prepared_hashes(env, copied)', inspect.getsource(driver._start))
