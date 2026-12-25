"""1.0.4 P1 — the effective base after the base branch was merged into the Issue branch (GitHub "Update branch",
`sprint sync`, a local `git merge main`): the merged commits are base, not this Issue's change.

Real git in temporary repositories (tests/helpers/gitrepo.py); the end-to-end class runs the real engine
(tests/z_world.py, no paid call).
"""

import json
import os
import subprocess
import tempfile
import unittest

from gxengine import gitops, results, schema
from tests.helpers import fakes
from tests.helpers.gitrepo import GitRepo

BRANCH = "gld/42"
TIPS = ["refs/heads/main", "refs/remotes/origin/main"]


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-basemoves-")
        self.tmp = os.path.realpath(self._tmp.name)
        self.repo = GitRepo.create(self.tmp, files={"README.md": "init\n", "src/a.py": "a = 1\n",
                                                    "CLAUDE.md": "rules\n", "tests/test_a.py": "assert True\n"})
        self.base = self.repo.head()
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(self.tmp, ".gld-repo-42"), BRANCH,
                                                self.base, base_env=self.repo.env)
        self.wt = self.ctx.work_tree

    def tearDown(self):
        self._tmp.cleanup()

    def issue_commit(self, files, message="work"):
        for rel, text in files.items():
            self.repo.write(rel, text, cwd=self.wt)
        return self.repo.commit(message, cwd=self.wt)

    def main_commit(self, files, message="main work"):
        for rel, text in files.items():
            self.repo.write(rel, text)
        return self.repo.commit(message)

    def merge_main_into_issue(self):
        """GitHub's "Update branch": a merge commit whose FIRST parent is the Issue branch."""
        self.repo.git("merge", "-q", "--no-ff", "--no-edit", "main", cwd=self.wt)
        return self.repo.head(cwd=self.wt)


class EffectiveBase(Base):
    def test_a_merge_of_main_moves_the_base_to_the_merged_main_commit(self):
        self.issue_commit({"src/a.py": "a = 2\n"})
        tip = self.main_commit({"CLAUDE.md": "new rules\n", "tests/test_main.py": "assert 1\n"}, "Fixes #7")
        head = self.merge_main_into_issue()
        self.assertEqual(gitops.effective_base(self.ctx, TIPS, head), (tip, "refs/heads/main"))

    def test_main_moving_on_without_a_merge_moves_nothing(self):
        head = self.issue_commit({"src/a.py": "a = 2\n"})
        self.main_commit({"CLAUDE.md": "new rules\n"})
        self.assertIsNone(gitops.effective_base(self.ctx, TIPS, head))
        self.assertIsNone(gitops.effective_base(self.ctx, ["refs/heads/no-such"], head))

    def test_the_issue_commits_are_never_base(self):
        """main took the Issue branch (a merge the other way round): merge-base = HEAD, on the Issue's own line."""
        head = self.issue_commit({"src/a.py": "a = 2\n"})
        self.repo.git("merge", "-q", "--no-ff", "--no-edit", BRANCH)
        self.assertIsNone(gitops.effective_base(self.ctx, TIPS, head))

    def test_the_base_never_moves_back_and_the_newest_merge_wins(self):
        self.issue_commit({"src/a.py": "a = 2\n"})
        self.main_commit({"README.md": "one\n"})
        self.merge_main_into_issue()
        tip2 = self.main_commit({"README.md": "two\n"})
        head = self.merge_main_into_issue()
        got, _ = gitops.effective_base(self.ctx, TIPS, head)
        self.assertEqual(got, tip2)
        self.ctx.base_sha = got
        self.assertIsNone(gitops.effective_base(self.ctx, TIPS, head))

    def test_state_keeps_the_recorded_base(self):
        with open(fakes.fixture("contracts", "state.example.json"), encoding="utf-8") as f:
            state = json.load(f)
        state.update(self.ctx.state_fields())
        self.issue_commit({"src/a.py": "a = 2\n"})
        tip = self.main_commit({"README.md": "one\n"})
        self.merge_main_into_issue()
        state["effective_base"] = tip
        schema.validate(state, "state")
        ctx = gitops.GitContext.from_state(state, base_env=self.repo.env)
        self.assertEqual((ctx.base_sha, ctx.recorded_base), (tip, self.base))
        self.assertEqual(ctx.state_fields()["base_sha"], self.base)
        self.assertEqual(gitops.detached_worktree(ctx, os.path.join(self.tmp, "tmp-wt"), tip).recorded_base, self.base)


class ComparisonsFollowTheEffectiveBase(Base):
    """Every comparison with the base reads ctx.base_sha — the effective base once it moved."""

    def setUp(self):
        super().setUp()
        self.issue_commit({"src/a.py": "a = 2\n"}, "feat: a")
        self.tip = self.main_commit({"CLAUDE.md": "new rules\n", "tests/test_main.py": "assert 1\n"},
                                    "chore: rules (Fixes #7)")
        self.head = self.merge_main_into_issue()

    def moved(self):
        self.ctx.base_sha = gitops.effective_base(self.ctx, TIPS, self.head)[0]

    def test_control_files(self):
        self.assertEqual(results.check_control_files(self.ctx, None, 42, self.head)["changed"], ["CLAUDE.md"])
        self.moved()
        self.assertEqual(results.check_control_files(self.ctx, None, 42, self.head),
                         {"ok": True, "changed": []})

    def test_changed_files_review_diff_and_push_scan(self):
        paths = lambda: sorted(c["path"] for c in gitops.changed_files(self.ctx, self.head))   # noqa: E731
        self.assertEqual(paths(), ["CLAUDE.md", "src/a.py", "tests/test_main.py"])
        self.assertIn("Fixes #7", gitops.log_text(self.ctx, self.head))
        self.moved()
        self.assertEqual(paths(), ["src/a.py"])
        self.assertNotIn("CLAUDE.md", gitops.review_diff_text(self.ctx, self.head))
        self.assertNotIn("Fixes #7", gitops.log_text(self.ctx, self.head))
        self.assertIn("feat: a", gitops.log_text(self.ctx, self.head))

    def test_a_test_from_main_is_a_base_test_for_inv2(self):
        """The gate's --base: a test file that is not in the base is the Issue's own (deletable). After the move,
        a test that came from main is in the base — protected."""
        self.assertIsNone(gitops.blob(self.ctx, self.ctx.base_sha, "tests/test_main.py"))
        self.moved()
        self.assertIsNotNone(gitops.blob(self.ctx, self.ctx.base_sha, "tests/test_main.py"))
        gate = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                            "gates", "gate_precommit.py")
        self.repo.git("rm", "-q", "tests/test_main.py", cwd=self.wt)
        env = dict(self.repo.env)
        p = subprocess.run(["python3", "-I", "-B", gate, "--no-records", "--base", self.ctx.base_sha], cwd=self.wt, env=env,
                           input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m x"},
                                             "cwd": self.wt}), capture_output=True, text=True)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        p = subprocess.run(["python3", "-I", "-B", gate, "--no-records", "--base", self.base], cwd=self.wt, env=env,
                           input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m x"},
                                             "cwd": self.wt}), capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


class HumanCommits(Base):
    """1.0.4 P2: commits people pushed to the PR branch are no step's work."""

    def setUp(self):
        super().setUp()
        self.issue_commit({"tests/test_bug.py": "assert 0\n", "src/a.py": "a = 2\n"}, "reproduce + fix")
        self.before = self.repo.head(cwd=self.wt)
        self.issue_commit({"tests/test_bug.py": "assert 0  # by hand\n", "tests/test_a.py": "assert 1\n"}, "human")
        self.after = self.repo.head(cwd=self.wt)
        self.state = {"human_commits": [{"from": self.before, "to": self.after, "at": "x"}]}

    def test_the_reference_moves_to_what_the_person_left(self):
        from gxengine import facts
        hb = facts.HumanBlobs(self.ctx, facts.human_ranges(self.state))
        step_blob = gitops.blob(self.ctx, self.before, "tests/test_bug.py")[1]
        human_blob = gitops.blob(self.ctx, self.after, "tests/test_bug.py")[1]
        self.assertEqual(hb.after("tests/test_bug.py", step_blob), human_blob)
        # a step that changed the file after the person keeps its own blob (the range started from another one)
        self.assertEqual(hb.after("tests/test_bug.py", "0" * 40), "0" * 40)
        self.assertEqual(hb.after("src/a.py", "1" * 40), "1" * 40)              # the person did not touch it

    def test_human_kept_paths_are_out_of_the_step_scope_checks(self):
        from gxengine import facts, runner
        head = self.after
        # test_a.py: the base had it, the person changed it. test_bug.py: a step made it before the person changed it —
        # from the base it is not the person's change alone, so it stays counted (fail-closed)
        self.assertEqual(facts.human_kept(self.ctx, self.state, head), {"tests/test_a.py"})
        self.assertEqual(facts.human_kept(self.ctx, {}, head), set())
        cfg = {"format": 1, "commands": {"test": {"cmd": "true"}},
               "path_rules": [{"kind": "verification", "globs": ["tests/**"]}]}
        self.assertEqual([v["path"] for v in runner.frozen_violations(self.ctx, cfg, head)], ["tests/test_a.py"])
        kept = facts.human_kept(self.ctx, self.state, head)
        self.assertEqual(runner.frozen_violations(self.ctx, cfg, head, human=kept), [])
        self.assertEqual([v["path"] for v in runner.production_violations(self.ctx, 42, head, ["tests/net_*.py"],
                                                                          human=kept)],
                         ["src/a.py", "tests/test_bug.py"])
        # a step that changes the person's file again is counted again
        self.issue_commit({"tests/test_a.py": "assert 2\n"}, "a step")
        head = self.repo.head(cwd=self.wt)
        kept = facts.human_kept(self.ctx, self.state, head)
        self.assertNotIn("tests/test_a.py", kept)
        self.assertEqual([v["path"] for v in runner.frozen_violations(self.ctx, cfg, head, human=kept)],
                         ["tests/test_a.py"])


class LocalCommits(Base):
    """1.5.7 Q2 (word_app #2174 / #2416): a person commits in the Issue worktree itself while the engine is not
    running — the next run takes the commits from the head the last run left (its engine-exit line) as a person's."""

    def setUp(self):
        super().setUp()
        from gxengine import paths as pathsmod
        self.left = self.issue_commit({"src/a.py": "a = 2\n"}, "a step's work")
        self.ep = pathsmod.EnginePaths(os.path.join(self.tmp, "home"), "acme/app", 42)

    def line(self, event, data):
        from gxengine import store
        store.append_log(self.ep, event, data=data)

    def env(self, stage=3):
        import types
        logged = []
        e = types.SimpleNamespace(stage=stage, ctx=self.ctx, state={}, paths=self.ep,
                                  log=lambda ev, **k: logged.append((ev, k)), say=lambda *a: None, save=lambda: None)
        return e, logged

    def runs(self, exit_head):
        """The run before (its start, its exit with `exit_head`) and this run's engine-start."""
        self.line("engine-start", {"pid": 1})
        self.line("engine-exit", {"rc": 0, **({"head": exit_head} if exit_head else {})})
        self.line("engine-start", {"pid": 2})

    def absorbed(self, stage=3):
        from gxengine import driver
        e, logged = self.env(stage)
        return driver._absorb_local(e), e, logged

    def test_a_persons_commits_since_the_last_exit_are_no_steps(self):
        self.runs(self.left)
        mine = self.issue_commit({"docs/specs/42/qa-report.md": "lint fixed by hand\n"}, "docs: by hand")
        got, e, logged = self.absorbed()
        self.assertEqual(got, {"from": self.left, "to": mine, "commits": 1})
        self.assertEqual([(h["from"], h["to"]) for h in e.state["human_commits"]], [(self.left, mine)])
        self.assertEqual(e.state["last_head"], mine)
        self.assertEqual((logged[0][0], logged[0][1]["data"]["kind"]), ("warning", "local-commits"))

    def test_no_commit_since_the_exit(self):
        self.runs(self.left)
        got, e, logged = self.absorbed()
        self.assertEqual((got, e.state, logged), (None, {}, []))

    def test_an_exit_line_without_a_head_before_1_5_7(self):
        self.runs(None)
        self.issue_commit({"src/b.py": "b = 1\n"}, "by hand")
        got, e, logged = self.absorbed()
        self.assertEqual((got, e.state, logged), (None, {}, []))

    def test_below_stage_3(self):
        self.runs(self.left)
        self.issue_commit({"src/b.py": "b = 1\n"}, "by hand")
        got, e, logged = self.absorbed(stage=2)
        self.assertEqual((got, e.state, logged), (None, {}, []))

    def test_a_killed_run_s_commits_stay_the_engine_s(self):
        """The run before had no exit line (killed): its sessions' commits are never taken for a person's."""
        self.runs(self.left)                                     # the third line is the killed run's start
        self.issue_commit({"src/b.py": "b = 1\n"}, "a session's commit")
        self.line("engine-start", {"pid": 3})                    # this run
        got, e, _ = self.absorbed()
        self.assertEqual((got, e.state), (None, {}))

    def test_a_head_that_is_no_descendant_is_not_taken(self):
        self.runs(self.left)
        self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
        self.issue_commit({"src/b.py": "b = 1\n"}, "rewritten")
        got, e, _ = self.absorbed()
        self.assertEqual((got, e.state), (None, {}))

    def test_people_commits_of_a_round(self):
        from gxengine import driver
        a, b, c = "a" * 40, "b" * 40, "c" * 40
        local, ff = {"from": a, "to": b, "commits": 1}, {"from": b, "to": c, "commits": 2}
        self.assertIsNone(driver._people_commits(None, None))
        self.assertEqual(driver._people_commits(None, ff), ff)
        self.assertEqual(driver._people_commits(local, None), local)
        self.assertEqual(driver._people_commits(local, ff), {"from": a, "to": c, "commits": 3})

    def test_the_exit_line_says_the_head(self):
        import types
        from gxengine import driver
        self.assertEqual(driver._exit_head(types.SimpleNamespace(ctx=self.ctx)), {"head": self.left})
        self.assertEqual(driver._exit_head(types.SimpleNamespace(ctx=None)), {})
        self.assertEqual(driver._exit_head(None), {})


REVIEWS_NONE = [{"args": ["api", "repos/acme/app/pulls/77/reviews", "--paginate"], "json": []},
                {"args": ["api", "repos/acme/app/pulls/77/comments", "--paginate"], "json": []},
                {"args": ["api", "repos/acme/app/issues/77/comments", "--paginate"], "json": []}]


class UpdateBranchEndToEnd(unittest.TestCase):
    """The real engine: a bug Issue reaches its PR; main moves (a CLAUDE.md change, a new test, a commit message
    with a close keyword for another Issue); a person presses "Update branch" (main merged into gld/42 on the
    remote); `resume --pr-review` fast-forwards that merge. Before 1.0.4 every main commit was this Issue's
    change: the control-file stop, the close-keyword stop, main's test outside INV2."""

    def setUp(self):
        from tests import z_world as Z
        self.Z = Z
        self.tmp = Z.new_tmp()
        self.addCleanup(Z.rmtree, self.tmp)
        self.w = Z.Z3World(self.tmp, cfg=Z.config3(None))

    def role(self, step, **kw):
        return self.w.add(self.Z.role_scenario3(step, **kw))

    def test_main_merged_into_the_issue_branch_is_base(self):
        Z, w = self.Z, self.w
        from gxengine import driver
        self.role("analyze")
        w.add(Z.leader_scenario("plan-gate", Z.plan3("bug")))
        for st in Z.BUG_ROLE_STEPS:
            self.role(st)
        w.add(Z.leader_scenario("done-gate", Z.approve3()))
        self.assertEqual(w.run(), driver.EXIT_OK, w.out.getvalue())
        recorded = w.state()["base_sha"]
        # main moves on, then "Update branch" on the PR
        w.repo.write("CLAUDE.md", "Repository rules, version 2.\n")
        w.repo.write("tests/test_from_main.py", "assert 1 == 1\n")
        tip = w.repo.commit("chore: new rules (Fixes #7)")
        w.repo.push("main")
        other = os.path.join(self.tmp, "human")
        env = w.repo.env
        subprocess.run(["git", "clone", "-q", w.repo.remote, other], env=env, check=True)
        subprocess.run(["git", "checkout", "-q", "gld/42"], cwd=other, env=env, check=True)
        subprocess.run(["git", "-c", "user.name=h", "-c", "user.email=h@x", "merge", "-q", "--no-ff", "--no-edit",
                        "origin/main"], cwd=other, env=env, check=True)
        subprocess.run(["git", "push", "-q", "origin", "gld/42"], cwd=other, env=env, check=True)
        rules = Z.gh_rules3()
        rules["rules"][:0] = REVIEWS_NONE
        w.set_gh(rules)
        w.add(Z.leader_scenario("pr-review", Z.envelope("continue", "comment-no-effect", note="main merged")))
        for st in ("review-design", "review-tests", "review-audit", "qa"):
            self.role(st)
        w.add(Z.leader_scenario("done-gate again", Z.approve3()))
        rc = w.run(answer={"pr_review": True})
        self.assertEqual(rc, driver.EXIT_OK, w.out.getvalue())
        st = w.state()
        self.assertIsNone(st["stop"])
        self.assertEqual((st["base_sha"], st["effective_base"]), (recorded, tip))
        moved = [l for l in w.log() if l["event"] == "base-moved"]
        self.assertEqual([(m["data"]["from"], m["data"]["to"]) for m in moved], [(recorded, tip)])
        # the re-run review saw only this Issue's change; the gate of the role sessions got the effective base
        from gxengine import store
        p = w.paths()
        n = st["steps"][[s["id"] for s in st["steps"]].index("review-tests")]["latest_attempt"]
        with open(os.path.join(p.in_dir("review-tests", n), "review.diff"), encoding="utf-8") as f:
            diff = f.read()
        self.assertNotIn("CLAUDE.md", diff)
        self.assertNotIn("test_from_main.py", diff)
        self.assertEqual(store.read_brief_or_none(p, "review-tests", n)["base_sha"], tip)
        self.assertEqual(w.repo.remote_head("gld/42"), w.wt_git("rev-parse", "HEAD").strip())


class HumanPushEndToEnd(UpdateBranchEndToEnd):
    """The real engine: a bug Issue reaches its PR; a person pushes a change to reproduce's regression test and to
    the analysis (a judge's document); `resume --pr-review`. Before 1.0.4 every later role step was charged with
    the person's change (foreign-output against the owner's last blob) — a return no step could work off."""

    def test_main_merged_into_the_issue_branch_is_base(self):
        pass                                          # the parent's scenario runs once, in its own class

    def test_a_persons_push_belongs_to_no_step(self):
        Z, w = self.Z, self.w
        from gxengine import driver, store
        self.role("analyze")
        w.add(Z.leader_scenario("plan-gate", Z.plan3("bug")))
        for st in Z.BUG_ROLE_STEPS:
            self.role(st)
        w.add(Z.leader_scenario("done-gate", Z.approve3()))
        self.assertEqual(w.run(), driver.EXIT_OK, w.out.getvalue())
        other = os.path.join(self.tmp, "human")
        env = w.repo.env
        subprocess.run(["git", "clone", "-q", w.repo.remote, other], env=env, check=True)
        subprocess.run(["git", "checkout", "-q", "gld/42"], cwd=other, env=env, check=True)
        for rel in ("tests/test_bug.py", f"{Z.SPECS}/analysis.md"):
            with open(os.path.join(other, rel), "a", encoding="utf-8") as f:
                f.write("\n# reviewed by hand\n")
        subprocess.run(["git", "-c", "user.name=h", "-c", "user.email=h@x", "commit", "-qam", "test: by hand"],
                       cwd=other, env=env, check=True)
        subprocess.run(["git", "push", "-q", "origin", "gld/42"], cwd=other, env=env, check=True)
        rules = Z.gh_rules3()
        rules["rules"][:0] = REVIEWS_NONE
        w.set_gh(rules)
        w.add(Z.leader_scenario("pr-review", Z.envelope("continue", "comment-no-effect", note="hand edit")))
        for st in ("review-design", "review-tests", "review-audit", "qa"):
            self.role(st)
        w.add(Z.leader_scenario("done-gate again", Z.approve3()))
        rc = w.run(answer={"pr_review": True})
        self.assertEqual(rc, driver.EXIT_OK, w.out.getvalue())
        st = w.state()
        self.assertIsNone(st["stop"])
        self.assertEqual(len(st["human_commits"]), 1)
        self.assertNotIn("effective_base", st)                     # no merge of main: the base did not move
        p = w.paths()
        for sid in ("review-design", "review-tests", "review-audit", "qa"):
            n = st["steps"][[s["id"] for s in st["steps"]].index(sid)]["latest_attempt"]
            self.assertEqual(n, 2, sid)
            self.assertEqual(store.read_facts(p, sid, n)["ownership"], {"ok": True, "foreign": []}, sid)
        # the final verification saw the person's commit: the done-gate re-ran on the new HEAD
        head = w.wt_git("rev-parse", "HEAD").strip()
        self.assertEqual(w.repo.remote_head("gld/42"), head)
        self.assertIn("reviewed by hand", w.wt_git("show", "HEAD:tests/test_bug.py"))


class RemoteAheadAtThePr(UpdateBranchEndToEnd):
    """1.0.4 D3: the remote Issue branch moved on (a person's push, GitHub's "Update branch") after the pull
    request exists and before the PR op pushes again. Before, the push was non-fast-forward → remote-diverged, a
    stop for a person; now the engine fast-forwards to the remote first and re-verifies what came with it."""

    def test_main_merged_into_the_issue_branch_is_base(self):
        pass                                          # the parent's scenario runs once, in its own class

    def human_push(self, name, files, merge_main=False):
        other = os.path.join(self.tmp, name)
        env = self.w.repo.env
        subprocess.run(["git", "clone", "-q", self.w.repo.remote, other], env=env, check=True)
        subprocess.run(["git", "checkout", "-q", "gld/42"], cwd=other, env=env, check=True)
        for rel, text in files.items():
            with open(os.path.join(other, rel), "a", encoding="utf-8") as f:
                f.write(text)
        ident = ["-c", "user.name=h", "-c", "user.email=h@x"]
        if files:
            subprocess.run(["git", *ident, "commit", "-qam", f"test: by hand ({name})"], cwd=other, env=env, check=True)
        if merge_main:
            subprocess.run(["git", *ident, "merge", "-q", "--no-ff", "--no-edit", "origin/main"], cwd=other, env=env,
                           check=True)
        subprocess.run(["git", "push", "-q", "origin", "gld/42"], cwd=other, env=env, check=True)

    def test_a_push_on_the_way_to_the_pr_is_fast_forwarded_and_verified(self):
        from unittest import mock
        Z, w = self.Z, self.w
        from gxengine import driver
        self.role("analyze")
        w.add(Z.leader_scenario("plan-gate", Z.plan3("bug")))
        for st in Z.BUG_ROLE_STEPS:
            self.role(st)
        w.add(Z.leader_scenario("done-gate", Z.approve3()))
        self.assertEqual(w.run(), driver.EXIT_OK, w.out.getvalue())
        recorded = w.state()["base_sha"]
        self.human_push("human", {"tests/test_bug.py": "\n# reviewed by hand\n"})
        rules = Z.gh_rules3()
        rules["rules"][:0] = REVIEWS_NONE
        w.set_gh(rules)
        w.add(Z.leader_scenario("pr-review", Z.envelope("continue", "comment-no-effect", note="hand edit")))
        # once after the pr-review — review-design keeps its pass (1.1.12: the hand edit is a test file, outside its
        # scope, and leader-decision.md only gained answers) — once after the push at the PR op (the base moved: all)
        for steps in (("review-tests", "review-audit", "qa"), ("review-design", "review-tests", "review-audit", "qa")):
            for st in steps:
                self.role(st)
            w.add(Z.leader_scenario("done-gate again", Z.approve3()))
        # main moves on; while the engine re-verifies, a person presses "Update branch" (main merged on the remote)
        w.repo.write("CLAUDE.md", "Repository rules, version 2.\n")
        tip = w.repo.commit("chore: new rules")
        w.repo.push("main")
        real, calls = driver._absorb_remote, []

        def absorb(env, step_id):
            if not calls:
                self.human_push("update-branch", {}, merge_main=True)
            calls.append(step_id)
            return real(env, step_id)
        with mock.patch.object(driver, "_absorb_remote", absorb):
            rc = w.run(answer={"pr_review": True})
        self.assertEqual(rc, driver.EXIT_OK, w.out.getvalue())
        st = w.state()
        self.assertIsNone(st["stop"])
        self.assertEqual(calls[0], "pr")
        ffs = [l for l in w.log() if l["event"] == "remote-fast-forward"]
        self.assertEqual(len(ffs), 1)
        self.assertEqual(len(st["human_commits"]), 2)                       # the pr-review one and this one
        self.assertEqual((st["base_sha"], st["effective_base"]), (recorded, tip))
        head = w.wt_git("rev-parse", "HEAD").strip()
        self.assertEqual(ffs[0]["data"]["to"], head)
        self.assertEqual(w.repo.remote_head("gld/42"), head)
        n = st["steps"][[s["id"] for s in st["steps"]].index("review-tests")]["latest_attempt"]
        self.assertEqual(n, 3, "the reviews judged the fast-forwarded commits before the push")
        reused = [l for l in w.log() if l["event"] == "review-reused" and l["step"] == "review-design"]
        self.assertEqual(len(reused), 1)
        self.assertTrue(reused[0]["data"]["answers_since"])

    def test_unit_cases(self):
        import types
        from gxengine import driver
        ff = {"from": "a" * 40, "to": "b" * 40, "commits": 2}

        def env(stage=3, pr=7, got=None, exc=None):
            logged = []

            def fast_forward(ctx):
                if exc is not None:
                    raise exc
                return got
            e = types.SimpleNamespace(stage=stage, gstate={"pr_number": pr} if pr else {}, state={},
                                      ctx=types.SimpleNamespace(branch="gld/42"),
                                      units=types.SimpleNamespace(gitops=types.SimpleNamespace(fast_forward=fast_forward)),
                                      log=lambda ev, **k: logged.append((ev, k)), say=lambda *a: None,
                                      save=lambda: None)
            return e, logged
        from unittest import mock
        with mock.patch.object(driver, "_refresh_base") as refresh:
            e, logged = env(got=ff)
            self.assertEqual(driver._absorb_remote(e, "pr"), ff)
            self.assertEqual(e.state["last_head"], "b" * 40)
            self.assertEqual([(h["from"], h["to"]) for h in e.state["human_commits"]], [("a" * 40, "b" * 40)])
            self.assertEqual(logged[0][0], "remote-fast-forward")
            refresh.assert_called_once()
            for kw in ({"pr": None, "got": ff}, {"stage": 2, "got": ff}, {"got": None},
                       {"exc": gitops.Diverged("both moved")}):
                e, logged = env(**kw)
                self.assertIsNone(driver._absorb_remote(e, "pr"), kw)
                self.assertEqual((e.state, logged), ({}, []), kw)
            e, logged = env(exc=gitops.GitError("network down"))
            self.assertIsNone(driver._absorb_remote(e, "pr"))
            self.assertEqual(logged[0][0], "warning")
            self.assertEqual(refresh.call_count, 1)


class StartBaseIsTheRemoteTip(UpdateBranchEndToEnd):
    """1.0.4: a new Issue starts on the default branch as origin has it — fetched at the start, never the local
    branch (word_app #1965 started 30 s after #2048 merged, on a local main that had not pulled it)."""

    def test_main_merged_into_the_issue_branch_is_base(self):
        pass                                          # the parent's scenario runs once, in its own class

    def push_from_elsewhere(self):
        """Someone merges a pull request: origin's main moves on, the local main does not."""
        other = GitRepo.clone_remote(self.w.repo, "merger")
        other.write("src/merged.py", "merged = True\n")
        sha = other.commit("feat: merged elsewhere (#2048)")
        other.git("push", "-q", "origin", "main")
        return sha

    def start(self):
        Z = self.Z
        self.role("analyze")
        self.w.add(Z.leader_scenario("plan-gate", Z.plan3("bug")))
        return self.w.run()

    def test_a_stale_local_main_is_not_the_base(self):
        from gxengine import driver
        local = self.w.repo.head()
        tip = self.push_from_elsewhere()
        self.assertEqual(self.w.repo.head(), local)                    # the local main has not pulled it
        rc = self.start()
        self.assertNotEqual(rc, driver.EXIT_REFUSED, self.w.out.getvalue())
        self.assertEqual(self.w.state()["base_sha"], tip)
        start = [l for l in self.w.log() if l["event"] == "issue-start"][0]
        self.assertEqual(start["data"]["base_sha"], tip)
        self.assertEqual(self.w.wt_git("cat-file", "-t", f"{tip}:src/merged.py").strip(), "blob")
        self.assertEqual(self.w.repo.git("rev-parse", "refs/heads/main").strip(), local)    # never touched

    def test_a_local_commit_not_pushed_is_not_in_the_base(self):
        from gxengine import driver
        remote = self.w.repo.head()
        self.w.repo.write("NOTES.md", "local only\n")
        self.w.repo.commit("chore: local only")
        rc = self.start()
        self.assertNotEqual(rc, driver.EXIT_REFUSED, self.w.out.getvalue())
        self.assertEqual(self.w.state()["base_sha"], remote)
        self.assertIn("1 commit(s) origin's main has not", self.w.out.getvalue())

    def test_a_failed_fetch_refuses_the_start(self):
        from gxengine import driver
        gone = os.path.join(self.tmp, "gone", os.path.basename(self.w.repo.remote))
        self.w.repo.git("remote", "set-url", "origin", gone)
        rc = self.start()
        self.assertEqual(rc, driver.EXIT_REFUSED, self.w.out.getvalue())
        self.assertIn("cannot fetch the default branch 'main'", self.w.out.getvalue())
        self.assertFalse(os.path.exists(os.path.join(self.tmp, ".gld-app-42")))


if __name__ == "__main__":
    unittest.main()
