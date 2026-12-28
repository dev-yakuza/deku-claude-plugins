"""1.5.9 W — the engine's Issue worktrees removed when their work is over (features.worktree-cleanup, worktrees.py; the
user's request of 12-28). Real git in a temporary folder (tests/helpers/gitrepo: a main checkout `app` with a bare
remote); the flow's tick with the fake gh (test_aftercare's world). Nothing outside the temporary folder is read or
written; no real GitHub call.

  - the safeguards, each alone: a change git would lose (tracked / untracked — an ignored file is no change), an engine
    on the Issue, not the engine's worktree (another path in the records, a folder git does not know, another branch, a
    person's worktree elsewhere), commits GitHub does not have (kept; the PR's head or the engine's last push is had);
  - the flow's tick: a merged PR and a PR closed without a merge remove the worktree, the branch stays, the ledger and
    the log line say it; switch off — nothing removed; an unpushed one is kept and said once;
  - retro's records prune: the member's worktree first, with the switch on the default line only.
"""

import json
import os
import subprocess
import tempfile
import unittest

from gxengine import aftercare, codes, features, gitops, lifecycle, paths as pathsmod, retention, store, worktrees as W
from tests import test_aftercare as TA
from tests import test_sprint as TS
from tests.helpers.gitrepo import GitRepo

REPO, NAME = TA.REPO, "app"
N = 101


class Git:
    """A main checkout `app` with a bare remote and engine Issue worktrees made the engine's way."""

    def make_git(self, tmp, home):
        self.repo = GitRepo.create(tmp, name=NAME, files={"README.md": "hi\n", ".gitignore": "build/\n"})
        self.main = self.repo.path
        self.env = self.repo.env
        self.home_ = home

    def issue_tree(self, issue=N, push=True, pr=None, commit=True):
        """gitops.create_issue_worktree at paths.issue_worktree, one commit (pushed to gld/<N> when `push`), the
        Issue's state.json with its git fields and `pr`. → the worktree path."""
        path = pathsmod.issue_worktree(self.main, NAME, issue)
        ctx = gitops.create_issue_worktree(self.main, path, f"gld/{issue}", self.repo.head(), base_env=self.env)
        if commit:
            self.repo.write(f"src/{issue}.txt", "work\n", cwd=path)
            self.repo.commit(f"work {issue}", cwd=path)
        if push:
            self.repo.push(f"gld/{issue}", cwd=path)
        st = TS.state(issue, pr=pr, git=ctx.state_fields()["git"], base_sha=ctx.base_sha, last_head=self.repo.head(path))
        store.save_state(pathsmod.EnginePaths(self.home_, REPO, issue), st)
        return path

    def target(self, issue=N):
        t, why = W.target(self.home_, REPO, issue, None, self.env)
        self.assertIsNone(why)
        return t

    def registered(self):
        return set(W.listed(self.main, self.env))

    def branch_there(self, issue=N):
        return bool(self.repo.git("branch", "--list", f"gld/{issue}").strip())

    def settings(self, feats):
        self.repo.write(".claude/guild/config.json", json.dumps({"format": 1, "features": feats}) + "\n")
        self.repo.commit("settings")
        self.repo.git("push", "-q", "origin", "main")


class Safeguards(Git, unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-wt-")
        self.addCleanup(self._tmp.cleanup)
        tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(tmp, "eng")
        self.make_git(tmp, self.home)

    def test_a_clean_pushed_worktree_goes_and_its_branch_stays(self):
        path = self.issue_tree()
        row = W.remove(self.target(), base_env=self.env)
        self.assertEqual((row["action"], row["why"]), (W.REMOVED, None))
        self.assertFalse(os.path.lexists(path))
        self.assertNotIn(path, self.registered())
        self.assertTrue(self.branch_there(), "the branch gld/<N> is never deleted")
        self.assertFalse(os.path.lexists(pathsmod.EnginePaths(self.home, REPO, N).lock), "the Issue lock is let go")

    def test_dry_run_says_would_remove_and_removes_nothing(self):
        path = self.issue_tree()
        row = W.remove(self.target(), base_env=self.env, apply=False)
        self.assertEqual(row["action"], W.WOULD)
        self.assertTrue(os.path.isdir(path))

    # ① a change git would lose
    def test_a_tracked_change_keeps_it(self):
        path = self.issue_tree()
        self.repo.write("README.md", "changed\n", cwd=path)
        row = W.remove(self.target(), base_env=self.env)
        self.assertEqual((row["action"], row["why"]), (W.KEPT, W.DIRTY))
        self.assertIn("README.md", row["detail"])
        self.assertTrue(os.path.isfile(os.path.join(path, "README.md")))

    def test_an_untracked_file_keeps_it(self):
        path = self.issue_tree()
        self.repo.write("notes/todo.txt", "mine\n", cwd=path)
        row = W.remove(self.target(), base_env=self.env)
        self.assertEqual((row["action"], row["why"]), (W.KEPT, W.DIRTY))
        self.assertTrue(os.path.isfile(os.path.join(path, "notes", "todo.txt")))

    def test_an_ignored_file_is_no_change(self):
        path = self.issue_tree()
        self.repo.write("build/out.bin", "x\n", cwd=path)
        self.assertEqual(W.remove(self.target(), base_env=self.env)["action"], W.REMOVED)
        self.assertFalse(os.path.lexists(path))

    # ② an engine on the Issue
    def test_a_live_engine_on_the_issue_keeps_it(self):
        path = self.issue_tree()
        p = pathsmod.EnginePaths(self.home, REPO, N)
        lifecycle.acquire_lock(p)                       # this process: alive
        try:
            self.assertEqual(W.check(self.target(), base_env=self.env)[:2], (False, W.RUNNING))
            row = W.remove(self.target(), base_env=self.env)
        finally:
            lifecycle.release_lock(p)
        self.assertEqual((row["action"], row["why"]), (W.KEPT, W.RUNNING))
        self.assertTrue(os.path.isdir(path))

    # ③ not the engine's worktree
    def test_records_naming_another_worktree_are_not_followed(self):
        self.issue_tree()
        p = pathsmod.EnginePaths(self.home, REPO, N)
        st = store.load_state(p)
        st["git"]["work_tree"] = os.path.join(os.path.dirname(self.main), "elsewhere")
        store.save_state(p, st)
        self.assertEqual(W.target(self.home, REPO, N, None, self.env), (None, W.NOT_ENGINE))

    def test_a_folder_git_does_not_know_is_left_alone(self):
        p = pathsmod.EnginePaths(self.home, REPO, N)
        path = pathsmod.issue_worktree(self.main, NAME, N)
        store.save_state(p, TS.state(N, git={"git_dir": "/x", "common_dir": "/x", "work_tree": path,
                                             "main_checkout": self.main}))
        os.makedirs(path)
        self.repo.write("mine.txt", "a person's\n", cwd=path)
        row = W.remove(self.target(), base_env=self.env)
        self.assertEqual((row["action"], row["why"]), (W.KEPT, W.NOT_ENGINE))
        self.assertTrue(os.path.isfile(os.path.join(path, "mine.txt")))

    def test_a_worktree_on_another_branch_is_left_alone(self):
        p = pathsmod.EnginePaths(self.home, REPO, N)
        path = self.repo.add_worktree(pathsmod.issue_worktree(self.main, NAME, N), "my-branch")
        store.save_state(p, TS.state(N, git={"git_dir": "/x", "common_dir": "/x", "work_tree": path,
                                             "main_checkout": self.main}))
        row = W.remove(self.target(), base_env=self.env)
        self.assertEqual((row["action"], row["why"]), (W.KEPT, W.OTHER_BRANCH))
        self.assertIn(path, self.registered())

    def test_a_locked_worktree_is_left_alone(self):
        path = self.issue_tree()
        self.repo.git("worktree", "lock", path)
        row = W.remove(self.target(), base_env=self.env)
        self.assertEqual((row["action"], row["why"]), (W.KEPT, W.LOCKED))
        self.repo.git("worktree", "unlock", path)

    # ④ commits GitHub does not have
    def test_an_unpushed_commit_keeps_it(self):
        path = self.issue_tree(push=False)
        row = W.remove(self.target(), base_env=self.env)
        self.assertEqual((row["action"], row["why"]), (W.KEPT, W.UNPUSHED))
        self.assertTrue(os.path.isdir(path))

    def test_the_prs_head_or_the_engines_last_push_is_had(self):
        path = self.issue_tree(push=False)
        head = self.repo.head(path)
        self.assertEqual(W.check(self.target(), shas=[head], base_env=self.env)[:2], (True, None))
        self.repo.write("more.txt", "after\n", cwd=path)
        self.repo.commit("after the PR", cwd=path)
        self.assertEqual(W.check(self.target(), shas=[head], base_env=self.env)[1], W.UNPUSHED,
                         "a commit after the PR's head is not on GitHub")
        store.append_log(pathsmod.EnginePaths(self.home, REPO, N), "push", data={"sha": self.repo.head(path)})
        self.assertEqual(W.check(self.target(), base_env=self.env)[:2], (True, None), "the engine's last push is had")

    def test_a_worktree_without_engine_commits_is_had(self):
        self.issue_tree(push=False, commit=False)
        self.assertEqual(W.remove(self.target(), base_env=self.env)["action"], W.REMOVED)

    def test_gone_and_a_registration_without_its_folder_is_pruned(self):
        path = self.issue_tree()
        subprocess.run(["rm", "-rf", path], check=True)
        self.assertIn(path, self.registered())
        row = W.remove(self.target(), base_env=self.env)
        self.assertEqual(row["action"], W.GONE)
        self.assertNotIn(path, self.registered())

    def test_a_persons_worktree_elsewhere_is_never_looked_at(self):
        mine = self.repo.add_worktree(os.path.join(os.path.dirname(self.main), "app-mine"), "mine")
        self.issue_tree()
        W.remove(self.target(), base_env=self.env)
        self.assertIn(mine, self.registered())
        self.assertTrue(os.path.isdir(mine))


class Flow(Git, TA.World):
    """The flow's tick (aftercare.tick) with worktrees on / off — the fake gh's pull request rows."""

    def setUp(self):
        super().setUp()
        self.make_git(self.tmp, self.home)

    def tick_wt(self, items, on=True, now=TA.NOW):
        return aftercare.tick(self.gh, self.fp, items, home=self.home, now=now, environ=self.env, notify=self.notify,
                              worktrees=W.after_pr if on else None, checkout=self.main)

    def merged_rules(self, sha):
        return [TA.pull(901, N, state="closed", merged_at=TA.ts(TA.NOW - 600), sha=sha),
                TA.issue_row(N, "closed", "completed", ()), TA.TRACKER_POST]

    def test_a_merged_pr_removes_its_worktree(self):
        path = self.issue_tree(pr=901)
        self.set_rules(self.merged_rules(self.repo.head(path)))
        got = self.tick_wt([TA.item(N, 901)])
        self.assertFalse(os.path.lexists(path))
        self.assertTrue(self.branch_there())
        rec = self.ledger()["prs"]["901"]
        self.assertEqual((rec["worktree"]["action"], rec["worktree"]["why"]), ("removed", None))
        self.assertEqual(self.ledger()["done"]["worktrees_removed"], 1)
        self.assertEqual(got["log"]["worktrees"], {"removed": [N], "kept": {}})
        self.assertNotIn(("DELETE", f"git/refs/heads/gld/{N}"), self.calls(), "no branch deletion on GitHub")
        self.tick_wt([TA.item(N, 901)], now=TA.NOW + 700)
        self.assertEqual(self.ledger()["prs"]["901"]["worktree"]["tries"], 1, "a settled worktree is not looked at again")

    def test_a_pr_closed_without_a_merge_removes_its_pushed_worktree(self):
        path = self.issue_tree(pr=901)
        self.set_rules([TA.pull(901, N, state="closed", sha=self.repo.head(path)), TA.TRACKER_POST])
        self.tick_wt([TA.item(N, 901)])
        self.assertFalse(os.path.lexists(path))
        self.assertEqual(self.ledger()["prs"]["901"]["issue_action"], "closed-unmerged")

    def test_switch_off_nothing_is_removed(self):
        path = self.issue_tree(pr=901)
        self.set_rules(self.merged_rules(self.repo.head(path)))
        self.tick_wt([TA.item(N, 901)], on=False)
        self.assertTrue(os.path.isdir(path))
        self.assertNotIn("worktree", self.ledger()["prs"]["901"])

    def test_closed_with_commits_github_does_not_have_is_kept_and_said_once(self):
        path = self.issue_tree(pr=901)
        pr_head = self.repo.head(path)
        self.repo.write("later.txt", "a person's commit\n", cwd=path)
        self.repo.commit("later", cwd=path)
        self.set_rules([TA.pull(901, N, state="closed", sha=pr_head), TA.TRACKER_POST])
        self.tick_wt([TA.item(N, 901)])
        self.assertTrue(os.path.isdir(path))
        rec = self.ledger()["prs"]["901"]["worktree"]
        self.assertEqual((rec["action"], rec["why"]), ("kept", W.UNPUSHED))
        body = self.bodies(f"issues/{TA.TRACKER}/comments")[0]
        self.assertIn("worktree kept: PR", body)
        self.assertIn("(`unpushed`)", body)
        self.assertNotIn(os.path.dirname(self.main), body, "no local path on GitHub")
        self.assertEqual(self.ledger()["counts"]["worktree-kept"], 1)
        self.set_rules([TA.TRACKER_POST])
        self.tick_wt([TA.item(N, 901)], now=TA.NOW + 700)
        self.assertEqual(self.calls(), [], "a final keep is not looked at again, nor said again")

    def test_an_engine_on_the_issue_is_waited_for(self):
        path = self.issue_tree(pr=901)
        self.set_rules(self.merged_rules(self.repo.head(path)))
        p = pathsmod.EnginePaths(self.home, REPO, N)
        lifecycle.acquire_lock(p)
        try:
            self.tick_wt([TA.item(N, 901)])
        finally:
            lifecycle.release_lock(p)
        self.assertEqual(self.ledger()["prs"]["901"]["worktree"]["why"], W.RUNNING)
        self.set_rules([TA.TRACKER_POST])
        self.tick_wt([TA.item(N, 901)], now=TA.NOW + 700)
        self.assertFalse(os.path.lexists(path), "looked at again at the next tick")

    def test_not_the_issues_pr_is_left_alone(self):
        path = self.issue_tree(pr=555)
        self.set_rules(self.merged_rules(self.repo.head(path)))
        self.tick_wt([TA.item(N, 901)])
        self.assertTrue(os.path.isdir(path))
        self.assertEqual(self.ledger()["prs"]["901"]["worktree"]["why"], "not-the-issues-pr")

    def test_the_ledger_is_the_schemas(self):
        path = self.issue_tree(pr=901)
        self.set_rules(self.merged_rules(self.repo.head(path)))
        self.tick_wt([TA.item(N, 901)])
        self.assertIsNotNone(aftercare.load(self.fp))       # store.read_record validates against flow-aftercare

    def test_a_ledger_from_before_reads_and_counts(self):
        led = aftercare.empty(REPO, TA.TRACKER)
        del led["done"]["worktrees_removed"]
        del led["counts"]["worktree-kept"]
        aftercare.save(self.fp, led)
        path = self.issue_tree(pr=901, push=False)
        self.repo.write("later.txt", "x\n", cwd=path)
        self.repo.commit("later", cwd=path)
        self.set_rules([TA.pull(901, N, state="closed", sha=TA.SHA), TA.TRACKER_POST])
        self.tick_wt([TA.item(N, 901)])
        self.assertEqual(self.ledger()["counts"]["worktree-kept"], 1)


class Retro(Git, unittest.TestCase):
    """retention.prune_members — the member's worktree first, with the switch of the default line."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-wt-")
        self.addCleanup(self._tmp.cleanup)
        tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(tmp, "eng")
        self.make_git(tmp, self.home)

    def test_on_by_default_the_worktree_goes_with_the_records(self):
        self.settings({})
        path = self.issue_tree(pr=901)
        self.assertEqual(retention._worktree(self.home, REPO, N, True, self.env)["action"], W.REMOVED)
        self.assertFalse(os.path.lexists(path))
        self.assertTrue(self.branch_there())

    def test_no_settings_on_the_default_line_is_off(self):
        path = self.issue_tree(pr=901)
        self.assertEqual(retention._worktree(self.home, REPO, N, True, self.env)["action"], "off",
                         "an unreadable setting is off (gitops.default_line_switch)")
        self.assertTrue(os.path.isdir(path))

    def test_off_on_the_default_line_nothing_is_looked_at(self):
        self.settings({"worktree-cleanup": False})
        path = self.issue_tree(pr=901)
        self.assertEqual(retention._worktree(self.home, REPO, N, True, self.env)["action"], "off")
        self.assertTrue(os.path.isdir(path))

    def test_a_dry_run_removes_nothing(self):
        self.settings({"worktree-cleanup": True})
        path = self.issue_tree(pr=901)
        self.assertEqual(retention._worktree(self.home, REPO, N, False, self.env)["action"], W.WOULD)
        self.assertTrue(os.path.isdir(path))


class RunTrees(Git, unittest.TestCase):
    """③ worktrees.clear_run_trees / driver._clear_run_trees — dead runs' temporary trees under the engine home."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-wt-")
        self.addCleanup(self._tmp.cleanup)
        tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(tmp, "eng")
        self.make_git(tmp, self.home)
        self.ctx = gitops.main_context(self.main, base_env=self.env)

    def tree(self, *parts):
        """A detached worktree at <home>/tmp/r-<repo hash>/<parts…> the way runner makes one."""
        path = os.path.join(pathsmod.EnginePaths(self.home, REPO, 1).repo_tmp, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return gitops.detached_worktree(self.ctx, path, self.repo.head()).work_tree

    def other_engine_holds(self, issue):
        """Issue `issue`'s lock held by another live process (this one's parent)."""
        p = pathsmod.EnginePaths(self.home, REPO, issue)
        os.makedirs(p.issue_dir, exist_ok=True)
        pid = os.getppid()
        with open(p.lock, "w", encoding="utf-8") as f:
            json.dump({"format": lifecycle.LOCK_FORMAT, "pid": pid, "started": lifecycle.process_start(pid),
                       "issue": issue, "at": "2026-12-28T00:00:00Z"}, f)

    def test_dead_runs_trees_go_and_nothing_else(self):
        dead = [self.tree("7", "s-aaaa-1", "base-tree"), self.tree("7", "s-bbbb-2", "gate-tree"),
                self.tree("8", "s-cccc-1", "mutation-tree")]
        held = self.tree("9", "s-dddd-1", "overlay-tree")
        self.other_engine_holds(9)
        base_check = self.tree("base-check", "4242", "tree")
        dead.append(self.tree("7-integration-1", "tree"))          # the epic parent 7 holds no lock: a dead run's
        held_integration = self.tree("9-integration-2", "tree")
        not_a_tree = self.tree("7", "s-eeee-1", "elsewhere")
        evidence = os.path.join(self.home, "tmp", "he-abcdef", "tree-base")
        os.makedirs(os.path.dirname(evidence))
        evidence = gitops.detached_worktree(self.ctx, evidence, self.repo.head()).work_tree
        mine = self.repo.add_worktree(os.path.join(os.path.dirname(self.main), "app-mine"), "mine")
        issue_wt = self.issue_tree(push=False)
        gone = W.clear_run_trees(self.ctx, self.home, REPO)
        self.assertEqual(sorted(gone), sorted(dead))
        for p in dead:
            self.assertFalse(os.path.lexists(p))
        reg = self.registered()
        for p in (held, base_check, held_integration, not_a_tree, evidence, mine, issue_wt):
            self.assertIn(p, reg)
            self.assertTrue(os.path.isdir(p))

    def test_the_shared_git_lock_is_waited_for_briefly(self):
        import threading
        self.tree("7", "s-aaaa-1", "base-tree")
        got, release = threading.Event(), threading.Event()

        def hold():
            with gitops.shared_git(self.ctx.common_dir):
                got.set()
                release.wait(10)
        th = threading.Thread(target=hold)
        th.start()
        got.wait(5)
        try:
            with self.assertRaises(gitops.GitError):
                W.clear_run_trees(self.ctx, self.home, REPO, wait=0.3)
        finally:
            release.set()
            th.join()

    def test_this_runs_own_lock_is_no_other_engine(self):
        t = self.tree("7", "s-aaaa-1", "base-tree")
        p = pathsmod.EnginePaths(self.home, REPO, 7)
        lifecycle.acquire_lock(p)
        try:
            self.assertEqual(W.clear_run_trees(self.ctx, self.home, REPO), [t])
        finally:
            lifecycle.release_lock(p)

    def test_a_registration_whose_folder_went_is_pruned(self):
        t = self.tree("7", "s-aaaa-1", "base-tree")
        subprocess.run(["rm", "-rf", os.path.dirname(os.path.dirname(t))], check=True)  # retention removed tmp/<N>/
        self.assertIn(t, self.registered())
        W.clear_run_trees(self.ctx, self.home, REPO)
        self.assertNotIn(t, self.registered())

    def test_the_driver_logs_what_went_and_never_fails_the_run(self):
        from gxengine import driver

        class Env:
            def __init__(self, ctx, paths):
                self.ctx, self.paths, self.lines = ctx, paths, []

            def log(self, event, **fields):
                self.lines.append((event, fields))

        t = self.tree("7", "s-aaaa-1", "base-tree")
        env = Env(self.ctx, pathsmod.EnginePaths(self.home, REPO, 7))
        driver._clear_run_trees(env, "start")
        self.assertFalse(os.path.lexists(t))
        self.assertEqual(env.lines[0][0], codes.LogEvent.WARNING.value)
        self.assertEqual(env.lines[0][1]["data"], {"temp_trees_removed": 1})
        self.assertIn("base-tree", env.lines[0][1]["note"])
        env.lines = []
        driver._clear_run_trees(env, "end")
        self.assertEqual(env.lines, [], "nothing removed: no line")
        broken = Env(None, env.paths)
        driver._clear_run_trees(broken, "start")
        self.assertEqual(broken.lines, [], "no git context yet: nothing looked at")


class Survey(Git, unittest.TestCase):
    """`records worktrees` (worktrees.survey / remove_picked, cli) — the list with what would happen, a person's picks."""

    PRS = {901: "merged", 902: "open", 905: "merged"}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-wt-")
        self.addCleanup(self._tmp.cleanup)
        tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(tmp, "eng")
        self.make_git(tmp, self.home)
        self.paths = {101: self.issue_tree(101, pr=901), 102: self.issue_tree(102, pr=902),
                      103: self.issue_tree(103), 105: self.issue_tree(105, pr=905)}
        self.repo.write("wip.txt", "mine\n", cwd=self.paths[105])
        self.mine = self.repo.add_worktree(os.path.join(os.path.dirname(self.main), "wt-mine"), "mine")
        self.reads = []

    def pr_state(self, n):
        self.reads.append(n)
        return self.PRS[n]

    def rows(self, rep):
        return {r["issue"]: (r["action"], r["verdict"] if r["action"] == W.WOULD else r["why"]) for r in rep["items"]}

    def test_the_list_says_what_would_happen_and_removes_nothing(self):
        now = __import__("time").time()
        rep = W.survey(self.home, REPO, self.main, self.pr_state, now=now, base_env=self.env)
        self.assertEqual(self.rows(rep), {101: (W.WOULD, "pr-merged"), 102: (W.KEPT, "open-pr"),
                                          103: (W.KEPT, "recent"), 105: (W.KEPT, W.DIRTY)})
        self.assertNotIn(self.mine, [r["path"] for r in rep["items"]], "a person's worktree is not listed")
        for p in self.paths.values():
            self.assertTrue(os.path.isdir(p))
        later = W.survey(self.home, REPO, self.main, self.pr_state, now=now + 15 * 86400, base_env=self.env)
        self.assertEqual(self.rows(later)[103], (W.WOULD, "stale"), "no activity for 14 days and no PR")

    def test_a_stopped_issue_waiting_for_an_answer_is_never_stale(self):
        p = pathsmod.EnginePaths(self.home, REPO, 103)
        st = store.load_state(p)
        st["stop"] = {"status": "needs_human", "reason": "plan-gate", "step": "plan", "attempt": None,
                      "at": "2026-12-01T00:00:00Z", "note": "n"}
        store.save_state(p, st)
        later = W.survey(self.home, REPO, self.main, self.pr_state, now=__import__("time").time() + 15 * 86400,
                         base_env=self.env)
        self.assertEqual(self.rows(later)[103], (W.KEPT, "waiting"))

    def test_a_removed_worktree_added_back_resumes(self):
        """The branch stays, so `git worktree add ../.gld-<repo>-<N> gld/<N>` brings the folder back — and the
        records' pinned git files match again (the resume's verify_pins)."""
        W.remove_picked(self.home, REPO, self.main, [101], self.pr_state, base_env=self.env)
        self.assertFalse(os.path.lexists(self.paths[101]))
        self.repo.git("worktree", "add", "-q", self.paths[101], "gld/101")
        st = store.load_state(pathsmod.EnginePaths(self.home, REPO, 101))
        gitops.verify_pins(gitops.GitContext.from_state(st, base_env=self.env))

    def test_a_pr_that_cannot_be_read_keeps_it(self):
        def boom(n):
            raise RuntimeError("HTTP 502")
        rep = W.survey(self.home, REPO, self.main, boom, base_env=self.env)
        self.assertEqual(self.rows(rep)[101], (W.KEPT, "pr-unknown"))

    def test_picks_are_judged_again_and_only_removable_ones_go(self):
        rows = W.remove_picked(self.home, REPO, self.main, [101, 102, 105], self.pr_state, base_env=self.env)
        self.assertEqual([(r["issue"], r["action"], r["why"]) for r in rows],
                         [(101, W.REMOVED, None), (102, W.KEPT, "open-pr"), (105, W.KEPT, W.DIRTY)])
        self.assertFalse(os.path.lexists(self.paths[101]))
        self.assertTrue(self.branch_there(101))
        self.assertTrue(os.path.isdir(self.paths[102]) and os.path.isdir(self.paths[105]))

    def test_temp_trees_are_listed_and_removed_only_when_asked(self):
        ctx = gitops.main_context(self.main, base_env=self.env)
        path = os.path.join(pathsmod.EnginePaths(self.home, REPO, 1).repo_tmp, "7", "s-aaaa-1", "base-tree")
        os.makedirs(os.path.dirname(path))
        tree = gitops.detached_worktree(ctx, path, self.repo.head()).work_tree
        rep = W.survey(self.home, REPO, self.main, self.pr_state, base_env=self.env)
        self.assertEqual(rep["temp_trees"], [tree])
        self.assertTrue(os.path.isdir(tree))
        out, rc = self.cli("--apply", "--temp-trees")
        self.assertEqual(rc, 0, out)
        self.assertIn("temporary trees removed: 1", out)
        self.assertFalse(os.path.lexists(tree))

    def cli(self, *argv):
        import io
        from unittest import mock
        from gxengine import cli, driver, github
        out = io.StringIO()
        env = dict(self.env, GLD_ENGINE_HOME=self.home)
        with mock.patch.object(github, "pr_state", side_effect=lambda gh, n: self.pr_state(n)):
            rc = cli.main(["records", "worktrees", "--repo", REPO, "--checkout", self.main, *argv], environ=env,
                          out=out, units=driver.Units(make_gh=lambda *a: "GH"))
        return out.getvalue(), rc

    def test_the_command(self):
        out, rc = self.cli()
        self.assertEqual(rc, 0, out)
        self.assertIn("removable 1 (pr-merged 1), kept 3 · nothing removed", out)
        self.assertIn("#105 .gld-app-105 — kept (dirty: wip.txt) · PR #905 merged", out)
        self.assertIn("--apply --pick 101\n", out)
        self.assertTrue(os.path.isdir(self.paths[101]))
        out, rc = self.cli("--json")
        self.assertEqual(json.loads(out)["main"], self.main)
        self.assertEqual(self.cli("--pick", "101")[1], 4, "a pick goes with --apply")
        self.assertEqual(self.cli("--apply")[1], 4, "--apply goes with a pick")
        out, rc = self.cli("--apply", "--pick", "101", "--pick", "102")
        self.assertEqual(rc, 4, out)
        self.assertIn("#101: removed", out)
        self.assertIn("#102: kept (open-pr)", out)
        self.assertFalse(os.path.lexists(self.paths[101]))


class Review(Git, unittest.TestCase):
    """W6 — the independent review's findings: the resume after a removal, the counts, the reads that must not crash."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-wt-")
        self.addCleanup(self._tmp.cleanup)
        tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(tmp, "eng")
        self.make_git(tmp, self.home)

    def pinned(self, issue=N):
        return gitops.GitContext.from_state(store.load_state(pathsmod.EnginePaths(self.home, REPO, issue)),
                                            base_env=self.env)

    def test_the_resume_remakes_the_worktree_the_engine_removed(self):
        """A closed PR's worktree goes, the PR is reopened: the review round / resume re-makes it from gld/<N> — not
        a tampering stop."""
        path = self.issue_tree()
        head = self.repo.head(path)
        self.assertEqual(W.remove(self.target(), base_env=self.env)["action"], W.REMOVED)
        ctx = self.pinned()
        with self.assertRaises(gitops.Tampered):
            gitops.verify_pins(ctx)
        self.assertTrue(gitops.restore_issue_worktree(ctx))
        gitops.verify_pins(ctx)
        self.assertEqual(gitops.head(ctx), head)
        self.assertTrue(gitops.tree_state(ctx)["clean"])
        self.assertFalse(gitops.restore_issue_worktree(ctx), "there: nothing done")

    def test_nothing_is_remade_without_the_branch_or_with_half_of_it_there(self):
        path = self.issue_tree()
        W.remove(self.target(), base_env=self.env)
        self.repo.git("branch", "-D", f"gld/{N}")
        ctx = self.pinned()
        self.assertFalse(gitops.restore_issue_worktree(ctx))
        self.assertFalse(os.path.lexists(path))
        os.makedirs(path)                                # a folder at the path, no admin dir: verify_pins judges
        self.repo.git("branch", f"gld/{N}", self.repo.head())
        self.assertFalse(gitops.restore_issue_worktree(ctx))
        self.assertEqual(os.listdir(path), [])

    def test_the_driver_refuses_with_the_way_out_when_it_cannot_be_remade(self):
        from gxengine import driver
        path = self.issue_tree()
        W.remove(self.target(), base_env=self.env)
        self.repo.git("worktree", "add", "-q", os.path.join(os.path.dirname(self.main), "app-persons"), f"gld/{N}")

        class Env:
            ctx, said = self.pinned(), []

            def say(self, text):
                self.said.append(text)
        with self.assertRaises(driver.Refused) as cm:
            driver._restore_worktree(Env())
        self.assertIn(f"git worktree add {path} gld/{N}", str(cm.exception))
        self.assertIsNone(cm.exception.reason, "a refusal, not a tampering stop")
        self.assertFalse(os.path.lexists(path))

    def test_the_driver_says_it_remade_it(self):
        from gxengine import driver
        path = self.issue_tree()
        W.remove(self.target(), base_env=self.env)

        class Env:
            ctx, said = self.pinned(), []

            def say(self, text):
                self.said.append(text)
        env = Env()
        driver._restore_worktree(env)
        self.assertTrue(os.path.isdir(path))
        self.assertIn("re-made from gld/", env.said[0])

    def test_a_temp_tree_git_did_not_remove_is_not_counted(self):
        from unittest import mock
        ctx = gitops.main_context(self.main, base_env=self.env)
        path = os.path.join(pathsmod.EnginePaths(self.home, REPO, 1).repo_tmp, "7", "s-aaaa-1", "base-tree")
        os.makedirs(os.path.dirname(path))
        tree = gitops.detached_worktree(ctx, path, self.repo.head()).work_tree
        with mock.patch.object(gitops, "drop_worktree", return_value=""):      # git said no (rc ≠ 0, check=False)
            self.assertEqual(W.clear_run_trees(ctx, self.home, REPO), [])
        self.assertIn(tree, self.registered())
        self.assertEqual(W.clear_run_trees(ctx, self.home, REPO), [tree])

    def test_a_lock_that_is_not_a_regular_file_keeps_it_and_crashes_nothing(self):
        self.issue_tree()
        p = pathsmod.EnginePaths(self.home, REPO, N)
        os.symlink(os.path.join(self.home, "elsewhere"), p.lock)
        self.assertEqual(W.check(self.target(), base_env=self.env)[:2], (False, W.GIT_FAILED))
        ctx = gitops.main_context(self.main, base_env=self.env)
        path = os.path.join(p.repo_tmp, str(N), "s-aaaa-1", "base-tree")
        os.makedirs(os.path.dirname(path))
        tree = gitops.detached_worktree(ctx, path, self.repo.head()).work_tree
        self.assertEqual(W.clear_run_trees(ctx, self.home, REPO), [], "an unreadable lock counts as held")
        self.assertIn(tree, self.registered())

    def test_the_command_refuses_instead_of_a_traceback(self):
        import io
        from unittest import mock
        from gxengine import cli, driver
        self.issue_tree()
        out = io.StringIO()
        env = dict(self.env, GLD_ENGINE_HOME=self.home)
        with mock.patch.object(W, "survey", side_effect=gitops.GitError("the shared git lock: waited 10s")):
            rc = cli.main(["records", "worktrees", "--repo", REPO, "--checkout", self.main], environ=env, out=out,
                          units=driver.Units(make_gh=lambda *a: "GH"))
        self.assertEqual(rc, 4, out.getvalue())
        self.assertIn("refused: GitError: the shared git lock", out.getvalue())


class EndOfRun(unittest.TestCase):
    """W6: a signal while the run's end clears the temporary trees skips none of the run's ending."""

    def test_a_signal_during_the_end_cleanup_skips_nothing_after_it(self):
        import signal
        from unittest import mock
        from gxengine import driver
        from tests import c_world as CW
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w = CW.World(tmp.name)
        real = driver._clear_run_trees

        def end_signal(env, when):
            if when == "end":
                raise driver.Interrupted(signal.SIGTERM)
            return real(env, when)
        with mock.patch.object(driver, "_clear_run_trees", side_effect=end_signal):
            rc = w.run(CW.units(w, prbody=CW.FakePrbody()))
        self.assertEqual(rc, driver.EXIT_OK, w.out.getvalue())
        self.assertFalse(os.path.lexists(w.paths().lock), "the Issue lock is let go")
        self.assertEqual(w.log()[-1]["event"], codes.LogEvent.ENGINE_EXIT.value)


class EvolveRuns(Git, unittest.TestCase):
    """1.5.9 E — an evolve run's worktree <engine home>/evolve/<o>/<r>/run-<n>/repo (evolvepr.make_worktree): listed by
    `records worktrees`, a person's pick removed, the next run's start removes a merged one, a resume re-makes it."""

    PRS = {2001: "merged", 2003: "open", 2004: "merged", 2005: "merged", 2006: "closed"}
    LEDGER = ".claude/guild/evolution-log.md"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-wt-")
        self.addCleanup(self._tmp.cleanup)
        tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(tmp, "eng")
        self.make_git(tmp, self.home)
        self.settings({})
        self.reads = []

    def pr_state(self, n):
        self.reads.append(n)
        return self.PRS[n]

    def evolve_run(self, n, pr=None, commit=True, push=True, quiet=True):
        """evolvepr.make_worktree of run n, one commit there (pushed to gld/evolve-<n>), pr.json naming PR `pr`; the
        run folder's files made older than EVOLVE_QUIET_S when `quiet`. → the worktree path."""
        from gxengine import evolvepr
        res = evolvepr.make_worktree(REPO, self.main, n, "main", self.home, self.env)
        wt = res["worktree"]
        sha = self.repo.head(wt)
        if commit:
            self.repo.write(self.LEDGER, f"# Evolution Log\n\n## Run — evolve #{n} (2026-12-28)\n", cwd=wt)
            self.repo.commit(f"chore: evolve #{n} — 1 changes applied", cwd=wt)
            sha = self.repo.head(wt)
        if push:
            self.repo.push(f"gld/evolve-{n}", cwd=wt)
        rd = evolvepr.run_dir(self.home, REPO, n)
        if pr is not None:
            with open(os.path.join(rd, "pr.json"), "w", encoding="utf-8") as f:
                json.dump({"format": 1, "repo": REPO, "run": n, "pr": pr, "sha": sha, "branch": f"gld/evolve-{n}",
                           "base": "main"}, f)
        if quiet:
            self.age(n)
        return wt

    def age(self, n, seconds=2 * W.EVOLVE_QUIET_S):
        from gxengine import evolvepr
        rd = evolvepr.run_dir(self.home, REPO, n)
        old = __import__("time").time() - seconds
        for name in os.listdir(rd):
            if not os.path.isdir(os.path.join(rd, name)):
                os.utime(os.path.join(rd, name), (old, old))

    def rows(self, rep):
        return {r["run"]: (r["action"], r["verdict"] if r["action"] == W.WOULD else r["why"]) for r in rep["evolve"]}

    def test_the_names_are_evolveprs(self):
        from gxengine import evolvepr, evolvesig
        self.assertEqual((W.EVOLVE_DIR, W.EVOLVE_TREE, W.EVOLVE_META, W.EVOLVE_PR, W.EVOLVE_BRANCH),
                         (evolvesig.EVOLVE_DIR, evolvepr.WORKTREE_DIR, evolvepr.WORKTREE_JSON, evolvepr.PR_JSON,
                          evolvepr.BRANCH_PREFIX))
        self.assertEqual(os.path.join(W.evolve_root(self.home, REPO), "run-3"), evolvepr.run_dir(self.home, REPO, 3))

    def test_the_list_says_what_would_happen_and_removes_nothing(self):
        wts = {1: self.evolve_run(1, pr=2001), 2: self.evolve_run(2), 3: self.evolve_run(3, pr=2003), 4: self.evolve_run(4, pr=2004, quiet=False),
               5: self.evolve_run(5, pr=2005), 6: self.evolve_run(6, pr=2006)}
        self.repo.write("wip.txt", "mine\n", cwd=wts[5])
        mine = self.repo.add_worktree(os.path.join(os.path.dirname(self.main), "wt-mine"), "mine")
        rep = W.survey(self.home, REPO, self.main, self.pr_state, base_env=self.env)
        self.assertEqual(self.rows(rep), {1: (W.WOULD, "pr-merged"), 2: (W.KEPT, W.WW.NO_PR.value),
                                          3: (W.KEPT, "open-pr"), 4: (W.KEPT, "recent"), 5: (W.KEPT, W.DIRTY),
                                          6: (W.WOULD, "pr-closed")})
        self.assertEqual(rep["items"], [], "no Issue worktree")
        self.assertNotIn(mine, [r["path"] for r in rep["evolve"]])
        self.assertNotIn(2002, self.reads, "a run with no PR reads nothing")
        for wt in wts.values():
            self.assertTrue(os.path.isdir(wt))

    def test_a_run_with_no_pr_is_never_offered_whatever_its_age(self):
        self.evolve_run(2)
        self.age(2, seconds=400 * 86400)
        rep = W.survey(self.home, REPO, self.main, self.pr_state, now=__import__("time").time() + 400 * 86400,
                       base_env=self.env)
        self.assertEqual(self.rows(rep), {2: (W.KEPT, W.WW.NO_PR.value)})

    def test_an_unpushed_commit_after_the_merge_keeps_it(self):
        wt = self.evolve_run(1, pr=2001)
        self.repo.write("later.txt", "x\n", cwd=wt)
        self.repo.commit("a person's fix, not pushed", cwd=wt)
        rep = W.survey(self.home, REPO, self.main, self.pr_state, base_env=self.env)
        self.assertEqual(self.rows(rep), {1: (W.KEPT, W.UNPUSHED)})

    def test_the_prs_sha_is_had_when_the_remote_branch_went(self):
        """A merged run whose remote branch was deleted (and fetched with --prune): pr.json's sha is what GitHub has."""
        self.evolve_run(1, pr=2001)
        self.repo.git("push", "-q", "origin", "--delete", "gld/evolve-1")
        self.repo.git("fetch", "-q", "--prune", "origin")
        rep = W.survey(self.home, REPO, self.main, self.pr_state, base_env=self.env)
        self.assertEqual(self.rows(rep), {1: (W.WOULD, "pr-merged")})

    def test_a_run_folder_that_is_not_the_runs_is_left_alone(self):
        from gxengine import evolvepr
        self.evolve_run(1, pr=2001)
        meta_path = os.path.join(evolvepr.run_dir(self.home, REPO, 1), "worktree.json")
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(dict(meta, run=9), f)
        rep = W.survey(self.home, REPO, self.main, self.pr_state, base_env=self.env)
        self.assertEqual(self.rows(rep), {1: (W.KEPT, W.NOT_ENGINE)})
        self.assertEqual(W.remove_picked_evolve(self.home, REPO, self.main, [1], self.pr_state, base_env=self.env)[0]
                         ["why"], W.NOT_ENGINE)

    def test_a_pr_that_cannot_be_read_keeps_it(self):
        self.evolve_run(1, pr=2001)

        def boom(n):
            raise RuntimeError("HTTP 502")
        self.assertEqual(self.rows(W.survey(self.home, REPO, self.main, boom, base_env=self.env)),
                         {1: (W.KEPT, "pr-unknown")})

    def test_picks_are_judged_again_and_only_removable_ones_go(self):
        wts = {1: self.evolve_run(1, pr=2001), 2: self.evolve_run(2), 3: self.evolve_run(3, pr=2003)}
        rows = W.remove_picked_evolve(self.home, REPO, self.main, [1, 2, 3], self.pr_state, base_env=self.env)
        self.assertEqual([(r["run"], r["action"], r["why"]) for r in rows],
                         [(1, W.REMOVED, None), (2, W.KEPT, W.WW.NO_PR.value), (3, W.KEPT, "open-pr")])
        self.assertFalse(os.path.lexists(wts[1]))
        self.assertTrue(bool(self.repo.git("branch", "--list", "gld/evolve-1").strip()), "the branch stays")
        self.assertNotIn(os.path.realpath(wts[1]), self.registered())
        self.assertTrue(os.path.isdir(wts[2]) and os.path.isdir(wts[3]))

    def cli(self, *argv):
        import io
        from unittest import mock
        from gxengine import cli, driver, github
        out = io.StringIO()
        env = dict(self.env, GLD_ENGINE_HOME=self.home)
        with mock.patch.object(github, "pr_state", side_effect=lambda gh, n: self.pr_state(n)):
            rc = cli.main(["records", "worktrees", "--repo", REPO, "--checkout", self.main, *argv], environ=env,
                          out=out, units=driver.Units(make_gh=lambda *a: "GH"))
        return out.getvalue(), rc

    def test_the_command(self):
        wts = {1: self.evolve_run(1, pr=2001), 2: self.evolve_run(2)}
        out, rc = self.cli()
        self.assertEqual(rc, 0, out)
        self.assertIn("evolve run worktrees: 2 — removable 1, kept 1\n", out)
        self.assertIn("  evolve-1 run-1/repo — removable (pr-merged) · PR #2001 merged", out)
        self.assertIn("  evolve-2 run-2/repo — kept (no-pr: the run opened no PR — it resumes in this worktree) · no PR "
                      "opened", out)
        self.assertIn(" --apply --pick evolve-1\n", out)
        self.assertEqual(json.loads(self.cli("--json")[0])["evolve"][0]["run"], 1)
        self.assertEqual(self.cli("--apply", "--pick", "evolve-x")[1], 2, "not a run number: usage")
        out, rc = self.cli("--apply", "--pick", "evolve-1", "--pick", "evolve-2")
        self.assertEqual(rc, 4, out)
        self.assertIn("evolve-1: removed\n", out)
        self.assertIn("evolve-2: kept (no-pr)", out)
        self.assertFalse(os.path.lexists(wts[1]))
        self.assertTrue(os.path.isdir(wts[2]))

    def merge_ledger(self, *runs):
        self.repo.write(self.LEDGER, "# Evolution Log\n\n" + "".join(f"## Run — evolve #{k} (2026-12-28)\n\n"
                                                                      for k in runs))
        self.repo.commit("merge the runs")
        self.repo.git("push", "-q", "origin", "main")

    def test_the_next_runs_start_removes_a_merged_runs_worktree(self):
        from gxengine import evolvepr
        wts = {1: self.evolve_run(1, pr=2001), 2: self.evolve_run(2), 3: self.evolve_run(3, pr=2003), 4: self.evolve_run(4, pr=2004)}
        self.repo.write("later.txt", "x\n", cwd=wts[4])
        self.repo.commit("not pushed", cwd=wts[4])
        self.merge_ledger(1, 2, 4)                        # run 2 has no pr.json: never looked at, merged or not
        self.repo.write(self.LEDGER, self.repo.git("show", "HEAD:" + self.LEDGER) + "\n## Run — evolve #6 — redo of "
                        "evolve #3 (2026-12-28)\n")
        self.repo.commit("run 6 names run 3 — not run 3's merge")
        self.repo.git("push", "-q", "origin", "main")
        res = evolvepr.make_worktree(REPO, self.main, 7, "main", self.home, self.env)
        self.assertEqual([(r["run"], r["action"], r["why"]) for r in res["cleared"]],
                         [(1, W.REMOVED, None), (4, W.KEPT, W.UNPUSHED)])
        self.assertIsNone(res["clear_problem"])
        self.assertFalse(os.path.lexists(wts[1]))
        for k in (2, 3, 4):
            self.assertTrue(os.path.isdir(wts[k]), k)
        self.assertTrue(os.path.isdir(res["worktree"]), "the new run's worktree")
        self.assertEqual(self.reads, [], "no GitHub read")

    def test_the_next_runs_start_says_it(self):
        import io
        from gxengine import cli
        self.evolve_run(1, pr=2001)
        self.merge_ledger(1)
        out = io.StringIO()
        rc = cli.main(["evolve", "worktree", "--repo", REPO, "--repo-dir", self.main, "--run", "2", "--base", "main"],
                      environ=dict(self.env, GLD_ENGINE_HOME=self.home), out=out)
        self.assertEqual(rc, 0, out.getvalue())
        self.assertIn("cleared: run 1's worktree (its PR merged — evolve #1 is in the base's ledger); the branch "
                      "gld/evolve-1 stays\n", out.getvalue())

    def test_switch_off_or_no_settings_at_the_base_nothing_is_removed(self):
        from gxengine import evolvepr
        wt = self.evolve_run(1, pr=2001)
        self.merge_ledger(1)
        self.settings({W.SWITCH: False})
        res = evolvepr.make_worktree(REPO, self.main, 2, "main", self.home, self.env)
        self.assertEqual(res["cleared"], [])
        self.repo.git("rm", "-q", ".claude/guild/config.json")
        self.repo.commit("no settings")
        self.repo.git("push", "-q", "origin", "main")
        res = evolvepr.make_worktree(REPO, self.main, 3, "main", self.home, self.env)
        self.assertEqual(res["cleared"], [])
        self.assertTrue(os.path.isdir(wt))

    def test_a_recent_run_folder_is_left_at_the_next_start(self):
        from gxengine import evolvepr
        wt = self.evolve_run(1, pr=2001, quiet=False)
        self.merge_ledger(1)
        res = evolvepr.make_worktree(REPO, self.main, 2, "main", self.home, self.env)
        self.assertEqual([(r["run"], r["action"], r["why"]) for r in res["cleared"]], [(1, W.KEPT, "recent")])
        self.assertTrue(os.path.isdir(wt))

    def test_a_cleanup_that_fails_never_stops_the_new_run(self):
        from unittest import mock
        from gxengine import evolvepr
        self.evolve_run(1, pr=2001)
        self.merge_ledger(1)
        with mock.patch.object(W, "after_evolve", side_effect=OSError("disk")):
            res = evolvepr.make_worktree(REPO, self.main, 2, "main", self.home, self.env)
        self.assertTrue(os.path.isdir(res["worktree"]))
        self.assertEqual((res["cleared"], res["clear_problem"]), ([], "OSError: disk"))

    def test_the_resume_remakes_a_removed_worktree_from_its_branch(self):
        from gxengine import evolvepr
        wt = self.evolve_run(1, pr=2001)
        head = self.repo.head(wt)
        W.remove_picked_evolve(self.home, REPO, self.main, [1], self.pr_state, base_env=self.env)
        self.assertFalse(os.path.lexists(wt))
        with self.assertRaisesRegex(evolvepr.EvolvePrError, r"is gone .* `engine\.py evolve worktree --repo acme/app "
                                                            r"--repo-dir \S+ --run 1 --base main` makes it again"):
            evolvepr.load_meta(self.home, REPO, 1)
        res = evolvepr.make_worktree(REPO, self.main, 1, "main", self.home, self.env)
        self.assertEqual((res["resumed"], res["remade"], res["worktree"]), (True, True, wt))
        self.assertEqual(self.repo.head(wt), head, "the run's commit is back")
        self.assertEqual(self.repo.status(wt), [])
        self.assertEqual(evolvepr.load_meta(self.home, REPO, 1)["branch"], "gld/evolve-1")
        again = evolvepr.make_worktree(REPO, self.main, 1, "main", self.home, self.env)
        self.assertTrue(again["resumed"] and not again.get("remade"))

    def test_a_run_whose_recorded_checkout_went_resumes_from_the_repositorys_checkout(self):
        """word_app #35 recorded a worktree made to run evolve from (`.gld-word_app-retro-2513`), removed since: the
        same repository's checkout (its origin push URL is the run's) takes the run on — the worktree there or gone."""
        from gxengine import evolvepr
        side = self.repo.add_worktree(os.path.join(os.path.dirname(self.main), ".gld-app-retro-9"), "retro-9")
        res = evolvepr.make_worktree(REPO, side, 1, "main", self.home, self.env)
        self.assertEqual(res["main_checkout"], side)
        with self.assertRaisesRegex(evolvepr.EvolvePrError, "was started on 'main' of"):
            evolvepr.make_worktree(REPO, self.main, 1, "main", self.home, self.env)     # the recorded one stands
        self.repo.git("worktree", "remove", side)
        again = evolvepr.make_worktree(REPO, self.main, 1, "main", self.home, self.env)
        self.assertEqual((again["resumed"], again["main_checkout"]), (True, self.main))
        self.assertEqual(evolvepr.load_meta(self.home, REPO, 1)["main_checkout"], self.main)
        self.repo.git("worktree", "remove", "--force", res["worktree"])
        remade = evolvepr.make_worktree(REPO, self.main, 1, "main", self.home, self.env)
        self.assertTrue(remade["remade"])
        clone = self.repo.clone_remote("look-alike")       # the same origin URL, another repository
        meta_path = os.path.join(evolvepr.run_dir(self.home, REPO, 1), "worktree.json")
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(dict(meta, main_checkout=os.path.join(os.path.dirname(self.main), "gone")), f)
        with self.assertRaisesRegex(evolvepr.EvolvePrError, "was started on"):
            evolvepr.make_worktree(REPO, clone.path, 1, "main", self.home, self.env)

    def test_an_older_runs_worktree_names_its_repository_and_its_removal_records_it(self):
        """A worktree.json of before 1.5.9 E has no common_dir: the standing worktree's gitfile names the repository;
        removing it records common_dir, so a re-make from the repository's checkout still knows it."""
        from gxengine import evolvepr
        side = self.repo.add_worktree(os.path.join(os.path.dirname(self.main), ".gld-app-retro-8"), "retro-8")
        wt = self.evolve_run(1, pr=2001)
        meta_path = os.path.join(evolvepr.run_dir(self.home, REPO, 1), "worktree.json")
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        meta.pop("common_dir")
        meta["main_checkout"] = side
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f)
        self.age(1)
        self.assertEqual(evolvepr.run_common(meta), os.path.realpath(os.path.join(self.main, ".git")))
        self.repo.git("worktree", "remove", side)
        W.remove_picked_evolve(self.home, REPO, self.main, [1], self.pr_state, base_env=self.env)
        self.assertFalse(os.path.lexists(wt))
        with open(meta_path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["common_dir"], os.path.realpath(os.path.join(self.main, ".git")))
        self.assertTrue(evolvepr.make_worktree(REPO, self.main, 1, "main", self.home, self.env)["remade"])

    def test_no_remake_without_the_branch(self):
        from gxengine import evolvepr
        wt = self.evolve_run(1, pr=2001)
        W.remove_picked_evolve(self.home, REPO, self.main, [1], self.pr_state, base_env=self.env)
        self.repo.git("branch", "-D", "gld/evolve-1")
        with self.assertRaisesRegex(evolvepr.EvolvePrError, "so is its branch gld/evolve-1"):
            evolvepr.make_worktree(REPO, self.main, 1, "main", self.home, self.env)
        self.assertFalse(os.path.lexists(wt))


class EvidenceTrees(Git, unittest.TestCase):
    """1.5.9 E — an evidence run's trees tmp/he-<hex>/tree-{base,run} (evidencehelper): never removed on their own;
    listed for a person once their helper is gone, removed on `--apply --evidence-trees`."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-wt-")
        self.addCleanup(self._tmp.cleanup)
        tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(tmp, "eng")
        self.make_git(tmp, self.home)
        self.ctx = gitops.main_context(self.main, base_env=self.env)

    def dead_pid(self):
        p = subprocess.Popen(["true"])
        p.wait()
        return p.pid

    def he_tree(self, tag, owner="dead", tree="tree-run", age=None):
        """A tree the helper's way at tmp/<tag>/<tree>; owner.json naming a dead pid / this process / garbage /
        none; the folder's files made `age` seconds old."""
        folder = os.path.join(self.home, "tmp", tag)
        os.makedirs(folder, exist_ok=True)
        if owner is not None:
            with open(os.path.join(folder, W.EVIDENCE_OWNER), "w", encoding="utf-8") as f:
                f.write("{not json" if owner == "garbage" else json.dumps(
                    {"pid": self.dead_pid() if owner == "dead" else os.getpid(), "repo": REPO, "issue": N}))
        path = gitops.detached_worktree(self.ctx, os.path.join(folder, tree), self.repo.head()).work_tree
        if age is not None:
            old = __import__("time").time() - age
            for name in os.listdir(folder):
                os.utime(os.path.join(folder, name), (old, old))
            os.utime(folder, (old, old))
        return path

    def test_the_names_are_the_helpers(self):
        from gxengine import evidencehelper
        self.assertEqual((W.EVIDENCE_PREFIX, W.EVIDENCE_OWNER), (evidencehelper.TMP_PREFIX, evidencehelper.OWNER_JSON))

    def test_only_trees_whose_helper_is_gone_are_listed(self):
        gone = self.he_tree("he-aaaaaaaaaaaa")
        gone_base = self.he_tree("he-aaaaaaaaaaaa", tree="tree-base")
        self.he_tree("he-bbbbbbbbbbbb", owner="alive")
        self.he_tree("he-cccccccccccc", owner="garbage", age=10 * 86400)
        old = self.he_tree("he-dddddddddddd", owner=None, age=2 * 86400)
        self.he_tree("he-eeeeeeeeeeee", owner=None, age=600)
        self.he_tree("he-0123", owner="dead")                       # not the helper's name
        rows = W.evidence_trees(self.home, W.listed(self.main, self.env))
        self.assertEqual(sorted((r["path"], r["why"]) for r in rows),
                         sorted([(gone, "helper-gone"), (gone_base, "helper-gone"), (old, "stale")]))
        rep = W.survey(self.home, REPO, self.main, lambda n: "open", base_env=self.env)
        self.assertEqual(len(rep["evidence_trees"]), 3)
        self.assertEqual(rep["temp_trees"], [], "a dead run's sweep never takes them")
        for p in (gone, gone_base, old):
            self.assertTrue(os.path.isdir(p), "the list removes nothing")

    def test_a_command_that_outlives_its_helper_keeps_the_trees(self):
        """The helper's commands run in their own session: a terminal's hang-up kills the helper, not them. They hold
        the helper's flock on owner.json (inherited), so the trees stay until the last of them ends."""
        import fcntl
        tree = self.he_tree("he-aaaaaaaaaaaa")
        owner = os.path.join(os.path.dirname(tree), W.EVIDENCE_OWNER)
        fd = os.open(owner, os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX)
        cmd = subprocess.Popen(["sleep", "30"], pass_fds=(fd,), start_new_session=True)
        os.close(fd)                                   # the helper is gone; its command holds the lock
        self.addCleanup(cmd.wait)
        self.addCleanup(cmd.kill)
        self.assertEqual(W.evidence_trees(self.home, W.listed(self.main, self.env)), [])
        self.assertEqual(W.clear_evidence_trees(self.ctx, self.home), [])
        self.assertTrue(os.path.isdir(tree))
        cmd.kill()
        cmd.wait()
        self.assertEqual([r["path"] for r in W.evidence_trees(self.home, W.listed(self.main, self.env))], [tree])

    def test_removed_only_when_asked_and_judged_again(self):
        gone = self.he_tree("he-aaaaaaaaaaaa")
        live = self.he_tree("he-bbbbbbbbbbbb", owner="alive")
        self.assertEqual(W.clear_evidence_trees(self.ctx, self.home), [gone])
        self.assertFalse(os.path.lexists(gone))
        self.assertTrue(os.path.isdir(live))
        self.assertEqual(self.registered() & {gone}, set())
        self.assertEqual(W.clear_evidence_trees(self.ctx, self.home), [], "nothing more")
        clear = W.clear_run_trees(self.ctx, self.home, REPO)
        self.assertEqual(clear, [], "a run's start / end never takes an evidence tree")
        self.assertTrue(os.path.isdir(live))

    def test_the_command(self):
        import io
        from gxengine import cli, driver
        gone = self.he_tree("he-aaaaaaaaaaaa")

        def run(*argv):
            out = io.StringIO()
            rc = cli.main(["records", "worktrees", "--repo", REPO, "--checkout", self.main, *argv],
                          environ=dict(self.env, GLD_ENGINE_HOME=self.home), out=out,
                          units=driver.Units(make_gh=lambda *a: "GH"))
            return out.getvalue(), rc
        out, rc = run()
        self.assertEqual(rc, 0, out)
        self.assertIn("evidence-run trees a stopped helper left: 1 — `--apply --evidence-trees` removes them\n", out)
        self.assertTrue(os.path.isdir(gone))
        self.assertEqual(run("--evidence-trees")[1], 4, "it goes with --apply")
        out, rc = run("--apply", "--evidence-trees")
        self.assertEqual(rc, 0, out)
        self.assertIn("evidence-run trees removed: 1\n", out)
        self.assertFalse(os.path.lexists(gone))


class ReplayTrees(Git, unittest.TestCase):
    """1.5.9 E — a replay session's worktree `.gld-replay-<name>-<run-id>-<n>` beside the main checkout (replay ②) that a
    killed replay run left: listed by `records worktrees`, removed on `--apply --replay-trees` by replay's own rule
    (detached, no change at all) while its run's lock is held there; a running run's is kept."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-wt-")
        self.addCleanup(self._tmp.cleanup)
        tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(tmp, "eng")
        self.make_git(tmp, self.home)

    def replay_tree(self, run_id, n=1, name=NAME, folder=True):
        from gxengine import replay
        if folder:
            os.makedirs(os.path.join(self.home, replay.REPLAY_DIR, run_id), exist_ok=True)
        path = os.path.join(os.path.dirname(self.main), f".gld-replay-{name}-{run_id}-{n}")
        self.repo.git("worktree", "add", "-q", "--detach", path, "HEAD")
        return os.path.realpath(path)

    def test_listed_and_removed_by_replays_own_rule(self):
        from gxengine import replay
        clean = self.replay_tree("r-1.a", 1)
        dirty = self.replay_tree("r-1.a", 2)
        self.repo.write("note.txt", "a session wrote this\n", cwd=dirty)
        live = self.replay_tree("r2", 1)
        self.replay_tree("r3", 1, name="other")                  # another repository's name
        self.replay_tree("gone", 1, folder=False)                # no run folder: not a replay run of this home
        mine = self.repo.add_worktree(os.path.join(os.path.dirname(self.main), "wt-mine"), "mine")
        with open(os.path.join(self.home, replay.REPLAY_DIR, "r2", "run.json"), "w", encoding="utf-8") as f:
            json.dump({"sessions": [{"n": 1, "status": replay.STATUS_RUNNING, "pid": os.getpid()}]}, f)
        with open(os.path.join(self.home, replay.REPLAY_DIR, "r-1.a", "run.json"), "w", encoding="utf-8") as f:
            json.dump({"sessions": [{"n": 1, "status": replay.STATUS_RUNNING, "pid": EvidenceTrees.dead_pid(self)}]}, f)
        got = replay.leftover_trees(self.home, REPO, self.main, self.env)
        self.assertEqual([(r["run_id"], r["session"], r["running"]) for r in got],
                         [("r-1.a", 1, False), ("r-1.a", 2, False), ("r2", 1, True)])
        self.assertNotIn(mine, [r["path"] for r in got])
        fd = replay.lock_run(os.path.join(self.home, replay.REPLAY_DIR, "r2"), "replay run r2")   # r2 is running
        self.addCleanup(os.close, fd)
        rows = replay.clear_leftover_trees(self.home, REPO, self.main, self.env)
        self.assertEqual([(os.path.basename(r["path"]), r["action"]) for r in rows],
                         [(os.path.basename(clean), "removed"), (os.path.basename(dirty), "kept"),
                          (os.path.basename(live), "kept")])
        self.assertIn("1 change(s)", rows[1]["why"])
        self.assertIn("running", rows[2]["why"])
        self.assertFalse(os.path.lexists(clean))
        self.assertTrue(os.path.isdir(dirty) and os.path.isdir(live) and os.path.isdir(mine))

    def test_the_command(self):
        import io
        from gxengine import cli, driver
        clean = self.replay_tree("r1")

        def run(*argv):
            out = io.StringIO()
            rc = cli.main(["records", "worktrees", "--repo", REPO, "--checkout", self.main, *argv],
                          environ=dict(self.env, GLD_ENGINE_HOME=self.home), out=out,
                          units=driver.Units(make_gh=lambda *a: "GH"))
            return out.getvalue(), rc
        out, rc = run()
        self.assertEqual(rc, 0, out)
        self.assertIn("replay worktrees a killed replay run left: 1 — `--apply --replay-trees` removes the ones with no "
                      "change\n", out)
        self.assertEqual(json.loads(run("--json")[0])["replay_trees"][0]["run_id"], "r1")
        self.assertTrue(os.path.isdir(clean))
        self.assertEqual(run("--replay-trees")[1], 4, "it goes with --apply")
        dirty = self.replay_tree("r1", 2)
        self.repo.write("x.txt", "x\n", cwd=dirty)
        out, rc = run("--apply", "--replay-trees")
        self.assertEqual(rc, 4, "a kept tree is said as a kept pick is")
        self.assertIn("replay worktrees removed: 1\n", out)
        self.assertIn(f"  {os.path.basename(dirty)}: kept — ", out)
        self.assertFalse(os.path.lexists(clean))


class Switch(unittest.TestCase):
    def test_the_switch(self):
        spec = features.KNOWN[W.SWITCH]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (True, True, None))
        self.assertTrue(features.enabled({}, W.SWITCH))
        self.assertFalse(features.enabled({"features": {W.SWITCH: False}}, W.SWITCH))
        names = list(features.KNOWN)
        self.assertEqual(names.index(W.SWITCH), names.index("done-approval-reuse") + 1)

    def test_the_kind(self):
        self.assertEqual(codes.AftercareKind.WORKTREE_KEPT.value, "worktree-kept")


if __name__ == "__main__":
    unittest.main()
