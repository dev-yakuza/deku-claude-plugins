"""1.0.7 (word_app #1620) — a human's rerun of analyze analyses the Issue on the base branch as origin has it now.

#1620 started (1.0.6's dependency defect) on main@9f1a6e9 while its dependency #1619 was open and stopped at the
plan-gate. #1619 merged (PR #2097); the human answered `rerun --step analyze`; gld/1620 still stood on the old main
(only the engine's docs/specs/1620/ commits on it), the analysis could not see #1619's code and stopped again
(missing-input; the leader: "rebuild the branch on a main with #1619 or rebase it").

Now, when the branch holds nothing outside docs/specs/<N>/, the engine fetches the base branch, merges it in
(`--no-ff`, the Issue's line stays first-parent — never a rewrite) and P1 re-pins the effective base. Work outside
docs/specs/<N>/ keeps the base; a leader's rerun keeps it too.

s3_world (real git, a bare remote, fake sessions / gh / leader). No paid call.
"""

import os
import tempfile
import unittest

from gxengine import driver, gitops
from tests import c_world as W
from tests import s3_world as S
from tests.helpers.gitrepo import GitRepo

LA = W.leader_answer
SPECS = S.SPECS

ESCALATE = LA("escalate", reason="needs-human-decision", note="#7 is still open",
              recommendation={"answer": "rerun", "step": "analyze", "note": "after #7 merged"})
HUMAN_RERUN = {"answer": "rerun", "step": "analyze", "reason": "upstream-gap",
               "note": "#7 merged into main: analyse on it"}


class HumanRerunOfAnalyze(S.Stage3):

    def main_moves(self, files=None, message="feat: the dependency (#7)"):
        """Someone merges #7's pull request: origin's main moves on (the local main does not)."""
        other = self.w.repo.clone_remote("merger")
        for rel, text in (files or {"src/dep.py": "dep = True\n"}).items():
            other.write(rel, text)
        sha = other.commit(message)
        other.git("push", "-q", "origin", "main")
        return sha

    def stopped(self, rc, reason):
        self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        self.assertEqual(self.state()["stop"]["reason"], reason, self.state()["stop"])

    def is_ancestor(self, a, b):
        return self.w.repo.git("merge-base", "--is-ancestor", a, b, cwd=self.w.worktree, check=False).returncode == 0

    def test_a_docs_only_branch_takes_the_moved_main_and_analyze_runs_on_it(self):
        ld = self.leader({"plan-gate": [ESCALATE]})
        self.stopped(self.run3(ld), "plan-gate")
        st = self.state()
        recorded, before = st["base_sha"], st["last_head"]
        proc_commit = st["procedure"]["commit"]
        tip = self.main_moves()
        self.stopped(self.run3(ld, answer=HUMAN_RERUN), "plan-gate")
        st = self.state()
        # the recorded base stays; the effective base is origin's main now (P1)
        self.assertEqual((st["base_sha"], st.get("effective_base")), (recorded, tip))
        merged = self.log("base-merged")
        self.assertEqual(len(merged), 1, merged)
        m = merged[0]
        self.assertEqual((m["who"], m["step"]), ("engine", "analyze"))
        self.assertEqual({k: m["data"][k] for k in ("from", "to", "branch", "head", "recorded")},
                         {"from": recorded, "to": tip, "branch": "main", "head": before, "recorded": recorded})
        self.assertEqual([(x["data"]["from"], x["data"]["to"]) for x in self.log("base-moved")], [(recorded, tip)])
        # the merge is an engine commit of no step; the Issue's own line is kept (first parent), nothing rewritten
        commit = [x for x in self.log("commit") if (x.get("data") or {}).get("kind") == "base-merge"]
        self.assertEqual([(x.get("step"), x["data"]["sha"]) for x in commit], [(None, m["data"]["merge"])])
        parents = self.w.wt_git("rev-list", "--parents", "-n", "1", m["data"]["merge"]).split()
        self.assertEqual(parents[1:], [before, tip])
        self.assertTrue(self.is_ancestor(proc_commit, "HEAD"))
        self.assertEqual(st["procedure"]["commit"], proc_commit)
        # the second analysis ran on the merge, with #7's code in its worktree and the new base in its brief
        self.assertEqual(self.sstep("analyze")["latest_attempt"], 2)
        brief = self.brief("analyze", 2)
        self.assertEqual((brief["start_head"], brief["base_sha"]), (m["data"]["merge"], tip))
        self.assertTrue(os.path.isfile(os.path.join(self.w.worktree, "src", "dep.py")))
        # from the effective base, the branch is still only this Issue's docs
        ctx = gitops.GitContext.from_state(st, base_env=self.w.repo.env)
        self.assertEqual({c["path"].startswith(SPECS + "/") for c in gitops.changed_files(ctx, gitops.head(ctx))},
                         {True})
        self.assertIn(f"merged origin's main {tip[:12]}", self.w.out.getvalue())

    def test_work_outside_the_docs_keeps_the_base(self):
        """implement committed src/app.py and was blocked; the human reruns analyze → the branch is not moved."""
        ld = self.leader({"plan-gate": [S.plan_ok(), ESCALATE], "blocked": [ESCALATE]})
        res = S.FakeResults(judge={"implement": [W.blocked]})
        self.stopped(self.run3(ld, results=res), "blocked")
        st = self.state()
        recorded, before = st["base_sha"], st["last_head"]
        self.assertIn("src/app.py", self.w.wt_git("diff", "--name-only", recorded, "HEAD"))
        self.main_moves()
        self.run3(ld, answer=HUMAN_RERUN, results=res)
        st = self.state()
        self.assertNotIn("effective_base", st)
        self.assertEqual((self.log("base-merged"), self.log("base-moved")), ([], []))
        self.assertTrue(self.is_ancestor(before, "HEAD"))
        self.assertEqual(self.w.wt_git("rev-list", "--merges", f"{recorded}..HEAD").strip(), "")
        self.assertEqual(self.brief("analyze", 2)["base_sha"], recorded)
        self.assertFalse(os.path.exists(os.path.join(self.w.worktree, "src", "dep.py")))
        self.assertIn("base not moved for the new analyze: the branch changes 1 path(s) outside", self.w.out.getvalue())

    def test_a_leaders_rerun_of_analyze_keeps_the_base(self):
        """main moves while the leader answers the plan-gate with a rerun of analyze → analyze runs again on the
        recorded base (the leader does not change the environment)."""
        ld = self.leader({"plan-gate": [LA("rerun", step="analyze", reason="analysis-gap", note="R1?"), ESCALATE]})
        real, moved = ld.call, []

        def call(req):
            if not moved:
                moved.append(self.main_moves())
            return real(req)
        ld.call = call
        self.stopped(self.run3(ld), "plan-gate")
        st = self.state()
        self.assertEqual(self.sstep("analyze")["latest_attempt"], 2)
        self.assertNotIn("effective_base", st)
        self.assertEqual(self.log("base-merged"), [])
        self.assertEqual(self.brief("analyze", 2)["base_sha"], st["base_sha"])
        self.assertFalse(self.is_ancestor(moved[0], "HEAD"))

    def test_main_not_moved_nothing_to_merge(self):
        ld = self.leader({"plan-gate": [ESCALATE]})
        self.stopped(self.run3(ld), "plan-gate")
        self.stopped(self.run3(ld, answer=HUMAN_RERUN), "plan-gate")
        self.assertNotIn("effective_base", self.state())
        self.assertEqual((self.log("base-merged"), self.log("warning")), ([], []))

    def test_a_failed_fetch_is_a_warning_and_the_base_stays(self):
        ld = self.leader({"plan-gate": [ESCALATE]})
        self.stopped(self.run3(ld), "plan-gate")
        self.main_moves()

        def no_fetch(ctx, branches):
            raise gitops.GitError("fetch: network down")
        self.stopped(self.run3(ld, answer=HUMAN_RERUN,
                               gitops=S.Delegate(gitops, fast_forward=S.fast_forward, fetch_branches=no_fetch)),
                     "plan-gate")
        self.assertNotIn("effective_base", self.state())
        self.assertEqual(self.log("base-merged"), [])
        self.assertIn("base not moved for the new analyze: fetch: network down",
                      [x.get("note") for x in self.log("warning")])
        self.assertEqual(self.sstep("analyze")["latest_attempt"], 2)       # the answer stands: analyze ran again


class EpicChild(S.Stage3):
    """1.1.0 dev line: an epic's child (started by the epic supervisor, start input epic=<parent>, unattended) — the
    #1620 shape itself — is answered by a human like any Issue: `/gld resume <child> --answer rerun --step analyze`."""

    PARENT = 41
    main_moves = HumanRerunOfAnalyze.main_moves
    stopped = HumanRerunOfAnalyze.stopped

    def run_child(self, ld, answer=None, start=None):
        from tests.test_stage4_wiring import Prbody4, Runner4
        self.runner, self.prbody = Runner4(), Prbody4()
        u = self.units(ld)
        return driver.run_issue(W.REPO, W.ISSUE, "unattended", W.PLUGIN_ROOT, self.w.environ, checkout=self.w.repo.path,
                                units=u, out=self.w.out, answer=answer, stage=4, start=start)

    def test_a_childs_human_rerun_of_analyze_takes_the_merged_dependency(self):
        ld = self.leader({"plan-gate": [ESCALATE]})
        sha = self.w.repo.git("rev-parse", "main", cwd=self.w.repo.remote)
        self.stopped(self.run_child(ld, start=driver.StartOptions(sha, "main", epic=self.PARENT)), "plan-gate")
        st = self.state()
        self.assertEqual((st["epic"], st["base_branch"], st["mode"]), (self.PARENT, "main", "unattended"))
        tip = self.main_moves()                                       # the dependency (#7) merged
        self.stopped(self.run_child(ld, answer=HUMAN_RERUN), "plan-gate")
        st = self.state()
        self.assertEqual((st["base_sha"], st.get("effective_base")), (sha, tip))
        self.assertEqual([(m["data"]["from"], m["data"]["to"]) for m in self.log("base-merged")], [(sha, tip)])
        self.assertEqual(self.brief("analyze", 2)["base_sha"], tip)
        self.assertTrue(os.path.isfile(os.path.join(self.w.worktree, "src", "dep.py")))


class MergeBaseTip(unittest.TestCase):
    """gitops.merge_base_tip: a --no-ff merge, aborted (HEAD unchanged) on a conflict."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-rerunbase-")
        self.tmp = os.path.realpath(self._tmp.name)
        self.repo = GitRepo.create(self.tmp, files={"README.md": "init\n", "docs/specs/42/analysis.md": "a\n"})
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(self.tmp, ".gld-repo-42"), "gld/42",
                                                self.repo.head(), base_env=self.repo.env)
        self.wt = self.ctx.work_tree

    def tearDown(self):
        self._tmp.cleanup()

    def test_merge_and_conflict(self):
        self.repo.write("docs/specs/42/x.md", "x\n", cwd=self.wt)
        own = self.repo.commit("docs", cwd=self.wt)
        self.repo.write("src/dep.py", "dep = 1\n")
        tip = self.repo.commit("dep")
        got = gitops.merge_base_tip(self.ctx, tip, "Merge main")
        self.assertEqual(self.repo.git("rev-list", "--parents", "-n", "1", got, cwd=self.wt).split()[1:], [own, tip])
        self.assertEqual(gitops.effective_base(self.ctx, ["refs/heads/main"], got), (tip, "refs/heads/main"))
        # a conflict: main and the Issue changed the same file → aborted, HEAD and the tree unchanged
        self.repo.write("docs/specs/42/analysis.md", "mine\n", cwd=self.wt)
        mine = self.repo.commit("analysis", cwd=self.wt)
        self.repo.write("docs/specs/42/analysis.md", "theirs\n")
        tip2 = self.repo.commit("theirs")
        with self.assertRaises(gitops.GitError):
            gitops.merge_base_tip(self.ctx, tip2, "Merge main")
        self.assertEqual(gitops.head(self.ctx), mine)
        self.assertTrue(gitops.tree_state(self.ctx)["clean"])
        self.assertNotEqual(self.repo.git("rev-parse", "--verify", "-q", "MERGE_HEAD", cwd=self.wt, check=False)
                            .returncode, 0)


if __name__ == "__main__":
    unittest.main()
