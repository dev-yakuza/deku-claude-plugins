"""1.2.0 RB1 — `engine.py rollback` (readiness/v110/rollback-cleanups.md §1.3–§1.4; QR1 · QR2).

Real git (a main checkout, a bare remote, the Issue worktree made by gitops) and a GitHub in memory (triage_world's,
with refs and PR closing): a stopped run without a PR, an open PR, a closed PR, a merged PR, a locked Issue, an epic
parent, a remote branch a human pushed to, a dirty worktree, --close-followups, a rerun after a stop that goes on,
and a dry run that writes nothing.
"""

import io
import json
import os
import tempfile
import unittest
import urllib.parse

from gxengine import cli, digest, driver, github, gitops, lifecycle, paths as pathsmod, rollback, store
from tests import triage_world as TW
from tests.helpers.gitrepo import GitRepo

REPO = TW.REPO
N = 42
SUMMARY_ID = 9001


class Gh(TW.FakeGh):
    """triage_world's GitHub + branches (git/ref, git/refs), PR closing and single comments."""

    def __init__(self):
        super().__init__()
        self.refs = {}

    def api(self, method, path, fields=None, paginate=False):
        method = method.upper()
        rel = path[len(f"repos/{self.repo}/"):]
        parts = rel.split("/")
        if parts[:3] in (["git", "ref", "heads"], ["git", "refs", "heads"]):
            (self.reads if method == "GET" else self.writes).append((method, rel, fields))
            self._maybe_fail(method, rel)
            name = "/".join(parts[3:])
            if name not in self.refs:
                raise github.GhError("not found", (), 1, "HTTP 404")
            if method == "DELETE":
                del self.refs[name]
                return None
            return {"ref": "refs/heads/" + name, "object": {"sha": self.refs[name]}}
        if parts[0] == "pulls" and len(parts) == 2 and method == "PATCH" and "state" in (fields or {}):
            self.writes.append((method, rel, fields))
            pr = self.prs[int(parts[1])]
            pr["state"] = fields["state"]
            return dict(pr)
        if parts[:2] == ["issues", "comments"]:
            (self.reads if method == "GET" else self.writes).append((method, rel, fields))
            cid = int(parts[2])
            for it in self.issues.values():
                for c in it["comments"]:
                    if c["id"] == cid:
                        if method == "PATCH":
                            c["body"] = fields["body"]
                        return dict(c)
            raise github.GhError("not found", (), 1, "HTTP 404")
        if parts[0] == "issues" and len(parts) == 2 and int(parts[1]) in self.prs and int(parts[1]) not in self.issues:
            raise github.GhError("not found", (), 1, "HTTP 404")
        return super().api(method, path, fields, paginate)

    def pr(self, number, state="open", body="", merged=False):
        super().pr(number, state, body, merged)
        self.issue(number, f"PR {number}")                            # a PR's comments go through issues/<n>/comments


class World(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(self.tmp, "gld")
        self.repo = GitRepo.create(self.tmp, "app", files={"README.md": "hi\n", "src/a.py": "x = 1\n"})
        self.base = self.repo.head()
        self.wt = os.path.join(self.tmp, ".gld-app-42")
        self.ctx = gitops.create_issue_worktree(self.repo.path, self.wt, "gld/42", self.base, base_env=self.repo.env)
        self.repo.write("src/a.py", "x = 2\n", cwd=self.wt)
        self.head = gitops.commit_paths(self.ctx, ["src/a.py"], "feat: x is 2")
        gitops.push(self.ctx, self.head)
        self.paths = pathsmod.EnginePaths(self.home, REPO, N)
        self.gh = Gh()
        self.gh.plugin_root = cli._plugin_root()                     # the real outbound scan of what is sent
        self.gh.issue(N, "the Issue", labels=["guild:plan", "guild:needs-human", github.IRREVERSIBLE_LABEL, "bug"])
        self.gh.issues[N]["comments"].append({"id": SUMMARY_ID, "body": github.SUMMARY_MARKER + "\nGuild summary\n- x"})
        self.gh.refs["gld/42"] = self.head
        self.environ = dict(self.repo.env, GLD_ENGINE_HOME=self.home)

    def tearDown(self):
        self._tmp.cleanup()

    def state(self, pr=None, followups=(), stop=True):
        now = store.now_ts()
        st = store.new_state(
            N, 2, ["analyze", "plan", "implement"], self.head, repo=REPO, mode="attended", plugin_version="t",
            procedure={"path": "docs/specs/42/procedure.yaml", "commit": None},
            github={"summary_comment_id": SUMMARY_ID, "engine_comment_ids": [SUMMARY_ID], "last_seen_comment_id": None,
                    "pr_number": pr, "pr_url": None},
            totals={"attempts": 3, "cost_usd": 1.0, "leader_calls": 1, "warnings": 0},
            stop={"status": "needs_human", "reason": "plan-gate", "step": "plan", "at": now} if stop else None,
            followups=list(followups), created_at=now, updated_at=now, **self.ctx.state_fields())
        store.save_state(self.paths, st)
        store.append_log(self.paths, "push", data={"sha": self.head, "branch": "gld/42", "flag": "*"})
        return st

    def roll(self, apply=False, **kw):
        return rollback.Rollback(self.home, REPO, N, self.gh, environ=self.repo.env, **kw).run(apply=apply)

    def statuses(self, rep):
        return {s["step"]: s["status"] for s in rep["steps"]}

    def local_branch(self):
        return self.repo.git("rev-parse", "--verify", "--quiet", "refs/heads/gld/42", check=False).returncode == 0


class Undo(World):
    def test_the_worktree_and_the_branch_go_under_the_shared_git_lock(self):
        """trunk (RB1 × 1.0.1): another Issue's engine adds worktrees and fetches under gld-git.lock — the
        rollback's worktree remove and branch delete hold it too."""
        self.state(pr=77)
        self.gh.pr(77)
        held, real = [], gitops.git

        def spy(ctx, *args, **kw):
            if args[:2] in (("worktree", "remove"), ("branch", "-D")):
                held.append((args[:2], any(p.endswith(gitops.SHARED_GIT_LOCK) for p, _t in gitops._held)))
            return real(ctx, *args, **kw)
        gitops.git = spy
        try:
            rc, rep = self.roll(apply=True)
        finally:
            gitops.git = real
        self.assertEqual(rc, 0, rep)
        self.assertEqual(held, [(("worktree", "remove"), True), (("branch", "-D"), True)])

    def test_a_dry_run_says_everything_and_writes_nothing(self):
        self.state(pr=77)
        self.gh.pr(77)
        before = sorted(os.listdir(self.paths.issue_dir))
        rc, rep = self.roll()
        self.assertEqual((rc, rep["case"], rep["applied"]), (0, "undo", False))
        self.assertEqual(self.statuses(rep), {"pr": "would", "remote-branch": "would", "worktree": "would",
                                              "labels": "would", "summary": "would", "followups": "nothing",
                                              "records": "would"})
        self.assertEqual(self.gh.writes, [])
        self.assertTrue(os.path.isdir(self.wt) and self.local_branch())
        self.assertEqual(sorted(os.listdir(self.paths.issue_dir)), before)
        self.assertEqual(digest.read(self.home, REPO), ([], 0))
        self.assertIn("guild:irreversible stays", " ".join(rep["warnings"]))

    def test_an_open_pr_is_closed_and_everything_goes(self):
        self.state(pr=77)
        self.gh.pr(77)
        for d in self.paths.tmp_roots:          # 1.5.4 A: the tmp folder and the one a 1.5.3 engine made
            os.makedirs(os.path.join(d, "x"))
        rc, rep = self.roll(apply=True, now=1_800_000_000)
        self.assertEqual(rc, 0, rep)
        self.assertEqual(set(self.statuses(rep).values()) - {"done", "nothing"}, set())
        for d in self.paths.tmp_roots:
            self.assertFalse(os.path.exists(d), d)
        self.assertEqual(self.gh.prs[77]["state"], "closed")
        self.assertTrue(self.gh.issues[77]["comments"][0]["body"].startswith(rollback.ROLLED_MARKER))
        self.assertNotIn("gld/42", self.gh.refs)
        self.assertFalse(os.path.exists(self.wt))
        self.assertFalse(self.local_branch())
        self.assertEqual(self.gh.issues[N]["labels"], [github.IRREVERSIBLE_LABEL, "bug"])
        summary = self.gh.issues[N]["comments"][0]["body"]
        self.assertEqual(summary.split("\n")[0], github.SUMMARY_MARKER)
        self.assertTrue(summary.split("\n")[1].startswith("rolled back at "))
        self.assertIn("Guild summary", summary)
        self.assertFalse(os.path.exists(self.paths.issue_dir))
        self.assertEqual(rep["archived"], "42.rolled-back-20270115T080000Z")
        arch = os.path.join(pathsmod.repo_records(self.home, REPO), rep["archived"])
        self.assertTrue(os.path.isfile(os.path.join(arch, "state.json")))
        self.assertFalse(os.path.exists(os.path.join(arch, "lock")))
        self.assertIsNone(lifecycle.lock_holder(self.paths))
        (line,), _ = digest.read(self.home, REPO)
        self.assertEqual((line["kind"], line["action"], line["archived"], line["pr"]),
                         ("rollback", "rolled-back", rep["archived"], 77))
        # the next dev starts over: no state, and a second rollback says so
        self.assertIsNone(store.load_state(self.paths) if os.path.exists(self.paths.state) else None)
        rc, rep = self.roll()
        self.assertEqual((rc, rep["case"]), (4, "no-records"))
        self.assertIn("rolled back before: 42.rolled-back-", rep["problem"])

    def test_no_pr_and_a_closed_pr_need_no_pr_step(self):
        self.state(pr=None)
        rc, rep = self.roll()
        self.assertEqual(self.statuses(rep)["pr"], "nothing")
        self.assertEqual(self.statuses(rep)["remote-branch"], "kept")
        self.assertIn("--delete-remote deletes it", rep["steps"][1]["detail"])
        self.assertNotIn("no pull request keeps", " ".join(rep["warnings"]))
        self.tearDown()
        self.setUp()
        self.state(pr=78)
        self.gh.pr(78, state="closed")
        rc, rep = self.roll(apply=True)
        self.assertEqual((rc, self.statuses(rep)["pr"]), (0, "nothing"))
        self.assertEqual(rep["pr"], {"number": 78, "state": "closed"})

    def test_without_a_pr_the_remote_branch_stays_unless_delete_remote(self):
        # RB1 change (coordinator): a run that only pushed keeps gld/N on GitHub — dry run and --apply alike
        self.state(pr=None)
        rc, rep = self.roll(apply=True)
        self.assertEqual(rc, 0, rep)
        self.assertEqual(self.statuses(rep)["remote-branch"], "kept")
        self.assertEqual(self.gh.refs["gld/42"], self.head)
        self.assertFalse([w for w in self.gh.writes if w[1].startswith("git/")])
        self.assertFalse(os.path.exists(self.wt))                    # the local side goes all the same
        self.assertFalse(self.local_branch())
        # the explicit option deletes it, with the warning
        self.tearDown()
        self.setUp()
        self.state(pr=None)
        rc, rep = self.roll(delete_remote=True)
        self.assertEqual(self.statuses(rep)["remote-branch"], "would")
        self.assertIn("no pull request keeps gld/42's commits on GitHub", " ".join(rep["warnings"]))
        self.assertEqual(self.gh.writes, [])
        rc, rep = self.roll(apply=True, delete_remote=True)
        self.assertEqual((rc, self.statuses(rep)["remote-branch"]), (0, "done"))
        self.assertNotIn("gld/42", self.gh.refs)

    def test_unpushed_commits_are_named(self):
        self.state()
        self.repo.write("src/b.py", "y\n", cwd=self.wt)
        gitops.commit_paths(self.ctx, ["src/b.py"], "wip")
        rc, rep = self.roll()
        self.assertIn("commits the engine never pushed", " ".join(rep["warnings"]))


class Stops(World):
    def test_a_branch_a_human_pushed_to_stops_unless_kept(self):
        self.state(pr=77)
        self.gh.pr(77)
        self.gh.refs["gld/42"] = "f" * 40
        rc, rep = self.roll(apply=True)
        self.assertEqual((rc, rep["stopped_at"]), (4, "remote-branch"))
        self.assertEqual(self.statuses(rep), {"pr": "done", "remote-branch": "blocked"})
        self.assertIn("a human pushed?", rep["steps"][-1]["detail"])
        self.assertTrue(os.path.isdir(self.wt) and os.path.isdir(self.paths.issue_dir))
        self.assertIsNone(lifecycle.lock_holder(self.paths))
        # again with --keep-remote: the PR step has nothing left, the branch stays, the rest goes on
        rc, rep = self.roll(apply=True, keep_remote=True)
        self.assertEqual(rc, 0, rep)
        self.assertEqual((self.statuses(rep)["pr"], self.statuses(rep)["remote-branch"]), ("nothing", "kept"))
        self.assertEqual(self.gh.refs["gld/42"], "f" * 40)
        self.assertFalse(os.path.exists(self.wt))

    def test_a_dirty_worktree_stops_and_a_rerun_goes_on(self):
        self.state()
        self.repo.write("notes.txt", "mine\n", cwd=self.wt)
        rc, rep = self.roll(apply=True, delete_remote=True)
        self.assertEqual((rc, rep["stopped_at"]), (4, "worktree"))
        self.assertIn("notes.txt", rep["steps"][-1]["detail"])
        self.assertNotIn("gld/42", self.gh.refs)                       # the step before it is done
        self.assertTrue(os.path.isfile(os.path.join(self.wt, "notes.txt")))
        os.remove(os.path.join(self.wt, "notes.txt"))
        rc, rep = self.roll(apply=True, delete_remote=True)
        self.assertEqual(rc, 0, rep)
        self.assertEqual(self.statuses(rep)["remote-branch"], "nothing")
        self.assertFalse(os.path.exists(self.wt))

    def test_a_github_failure_stops_there(self):
        self.state(pr=77)
        self.gh.pr(77)
        self.gh.fail[("DELETE", "issues/42/labels")] = 1
        rc, rep = self.roll(apply=True)
        self.assertEqual((rc, rep["stopped_at"], self.statuses(rep)["labels"]), (4, "labels", "failed"))
        self.assertTrue(os.path.isdir(self.paths.issue_dir))
        rc, rep = self.roll(apply=True)
        self.assertEqual(rc, 0, rep)


class Refused(World):
    def test_a_merged_pr_goes_to_the_revert_flow(self):
        self.state(pr=77)
        self.gh.pr(77, state="closed", merged=True)
        rc, rep = self.roll(apply=True)
        self.assertEqual((rc, rep["case"], rep["steps"]), (4, "merged", []))
        self.assertIn("--mark-reverted", rep["problem"])
        self.assertEqual(self.gh.writes, [])
        self.assertTrue(rollback.mark_reverted(self.home, REPO, N, 80))
        self.assertFalse(rollback.mark_reverted(self.home, REPO, N, 80))
        (line,), _ = digest.read(self.home, REPO)
        self.assertEqual((line["action"], line["pr"], line["revert_pr"]), ("reverted", 77, 80))

    def test_a_locked_issue_is_exit_3(self):
        self.state()
        lock = lifecycle.acquire_lock(self.paths)
        try:
            # the lock is this process's — lock_holder sees a live holder all the same
            rc, rep = self.roll(apply=True)
        finally:
            lifecycle.release_lock(self.paths)
        self.assertEqual((rc, rep["case"]), (3, "locked"))
        self.assertTrue(lock["pid"])
        self.assertEqual(self.gh.writes, [])

    def test_an_epic_parent_and_no_records(self):
        rc, rep = self.roll()
        self.assertEqual((rc, rep["case"]), (4, "no-records"))
        self.state()
        with open(os.path.join(self.paths.issue_dir, "epic.json"), "w", encoding="utf-8") as f:
            f.write("{}\n")
        rc, rep = self.roll(apply=True)
        self.assertEqual((rc, rep["case"]), (4, "epic"))
        self.assertIn("roll back each child", rep["problem"])


class Followups(World):
    def fu(self, number, key):
        return {"key": key, "kind": "bug", "disposition": "followup", "number": number, "comment_id": None,
                "dry_run": False, "private_path": False, "at": store.now_ts()}

    def setUp(self):
        super().setUp()
        self.gh.followup(101, N, "D1:aaaaaaaa", "untouched")
        self.gh.followup(102, N, "D2:bbbbbbbb", "a human said something")
        self.gh.issues[102]["comments"].append({"id": 1, "body": "I want this anyway"})
        self.gh.followup(103, N, "D3:cccccccc", "decided", triage=False)
        self.gh.issues[103]["labels"].append("guild:backlog")
        self.gh.followup(104, N, "D4:dddddddd", "closed by a human")
        self.gh.issues[104]["state"] = "closed"
        dup = dict(self.fu(105, "D5:eeeeeeee"), disposition="duplicate")
        self.state(followups=[self.fu(101, "D1:aaaaaaaa"), self.fu(102, "D2:bbbbbbbb"), self.fu(103, "D3:cccccccc"),
                              self.fu(104, "D4:dddddddd"), dup])

    def test_listed_only_by_default(self):
        rc, rep = self.roll(apply=True)
        self.assertEqual(rc, 0, rep)
        self.assertEqual([f["number"] for f in rep["followups"]], [101, 102, 103, 104])
        self.assertEqual({i["state"] for n, i in self.gh.issues.items() if n > 100}, {"open", "closed"})
        self.assertEqual(self.gh.issues[101]["state"], "open")

    def test_close_followups_closes_only_the_untouched(self):
        rc, rep = self.roll(close_followups=True)
        self.assertEqual([f["action"] for f in rep["followups"]], ["would-close", "kept", "kept", "kept"])
        self.assertEqual(self.gh.issues[101]["state"], "open")
        rc, rep = self.roll(apply=True, close_followups=True)
        self.assertEqual(rc, 0, rep)
        self.assertEqual({f["number"]: (f["action"], f["why"]) for f in rep["followups"]},
                         {101: ("closed", None), 102: ("kept", "a human commented"),
                          103: ("kept", "decided by a triage meeting"), 104: ("kept", "closed already")})
        self.assertEqual((self.gh.issues[101]["state"], self.gh.issues[101]["state_reason"]), ("closed", "not_planned"))
        self.assertEqual(self.gh.issues[102]["state"], "open")


class Cli(World):
    def run_cli(self, *argv):
        out = io.StringIO()
        units = driver.Units()
        units.make_gh = lambda repo, environ, plugin_root: self.gh
        rc = cli.main(list(argv), environ=self.environ, out=out, units=units)
        return rc, out.getvalue()

    def test_dry_run_text_apply_json_and_mark_reverted(self):
        self.state(pr=77)
        self.gh.pr(77)
        rc, text = self.run_cli("rollback", "--repo", REPO, "--issue", str(N))
        self.assertEqual(rc, 0, text)
        self.assertIn(f"rollback {REPO}#42 — dry run (nothing changed; --apply does it)", text)
        self.assertIn("  remote-branch: would — delete gld/42 on GitHub", text)
        rc, text = self.run_cli("rollback", "--repo", REPO, "--issue", str(N), "--apply", "--json")
        self.assertEqual(rc, 0, text)
        self.assertTrue(json.loads(text)["archived"].startswith("42.rolled-back-"))
        rc, text = self.run_cli("rollback", "--repo", REPO, "--issue", str(N))
        self.assertEqual(rc, 4)
        self.assertIn("refused (no-records)", text)
        rc, text = self.run_cli("rollback", "--repo", REPO, "--issue", str(N), "--mark-reverted", "80")
        self.assertEqual(rc, 0)
        self.assertIn("reverted by PR #80 — recorded in the digest", text)
        rc, text = self.run_cli("rollback", "--repo", REPO, "--issue", str(N), "--mark-reverted", "80", "--apply")
        self.assertEqual(rc, 4)
        rc, text = self.run_cli("rollback", "--repo", REPO, "--issue", str(N), "--keep-remote", "--delete-remote")
        self.assertEqual(rc, 4)
        self.assertIn("pick one", text)

    def test_no_pr_dry_run_text_keeps_the_branch(self):
        self.state(pr=None)
        rc, text = self.run_cli("rollback", "--repo", REPO, "--issue", str(N))
        self.assertEqual(rc, 0, text)
        self.assertIn("  remote-branch: kept — gld/42 stays on GitHub", text)
        rc, text = self.run_cli("rollback", "--repo", REPO, "--issue", str(N), "--delete-remote")
        self.assertIn("  remote-branch: would — delete gld/42 on GitHub", text)


if __name__ == "__main__":
    unittest.main()
