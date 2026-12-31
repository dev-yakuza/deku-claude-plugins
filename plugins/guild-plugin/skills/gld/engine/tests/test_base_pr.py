"""1.5.11 S — a person's own stack: `/gld dev <N> --base <PR>` (gxengine/basepr.py; ops/v1511-s-report.md).

basepr.plan / look with a small gh double; then the engine's start, PR and resume on a real git world (gh in process,
the stage-4 doubles of test_stage4_wiring): the Issue worktree on the pull request's head as origin has it, the
engine's pull request on that branch (a draft in a squash-only repository), the recorded base kept by a resume."""

import glob
import json
import os
import types
import unittest
import urllib.parse

from gxengine import basepr, cli, codes, driver, github, gitops, prbody
from tests import c_world as W
from tests import s3_world as S
from tests.test_sprint_member import Member
from tests.test_t1_guards import NO_PRS, PARENT, SIBLING, child_list, issue_rules

REPO = W.REPO
SETTINGS_ARGS = ["repo", "view", REPO, "--json", "mergeCommitAllowed,squashMergeAllowed,rebaseMergeAllowed"]


def pr_row(n, head="feature/parent", base="main", state="open", merged_at=None, repo=REPO, sha="a" * 40, draft=False,
           body="Closes #41"):
    return {"number": n, "state": state, "merged_at": merged_at, "draft": draft, "body": body,
            "head": {"ref": head, "sha": sha, "repo": {"full_name": repo} if repo else None},
            "base": {"ref": base, "repo": {"full_name": REPO, "default_branch": "main"}}}


def settings(merge=True):
    return {"mergeCommitAllowed": merge, "squashMergeAllowed": True, "rebaseMergeAllowed": False}


class FakeGh:
    """github.Gh's api / call / path for basepr: `pulls` = {n: row or GhError}, `heads` = {branch: [rows]}."""

    def __init__(self, pulls, heads=None, merge=True):
        self.repo, self.owner = REPO, REPO.split("/")[0]
        self.pulls, self.heads, self.merge = pulls, heads or {}, merge
        self.calls = []

    def path(self, *parts):
        return "repos/" + self.repo + "/" + "/".join(str(p) for p in parts)

    def api(self, method, path, fields=None, paginate=False):
        self.calls.append(path)
        rest = path[len("repos/" + self.repo + "/"):]
        if rest.startswith("pulls?head="):
            branch = urllib.parse.unquote(rest[len("pulls?head="):].split("&")[0]).split(":", 1)[1]
            return self.heads.get(branch, [])
        got = self.pulls.get(int(rest.split("/")[1]))
        if got is None:
            raise github.GhError("HTTP 404", (), 1, "gh: Not Found (HTTP 404)")
        if isinstance(got, Exception):
            raise got
        return got

    def call(self, *args, input=None, timeout=None):
        if self.merge is None:
            raise github.GhError("repo view failed", args, 1, "HTTP 502")
        return json.dumps(settings(self.merge))


class Plan(unittest.TestCase):
    def plan(self, gh, n=90, issue=42):
        return basepr.plan(gh, REPO, issue, n, "main")

    def refused(self, gh, text, n=90):
        with self.assertRaises(basepr.Refusal) as cm:
            self.plan(gh, n)
        self.assertIn(text, str(cm.exception))

    def test_an_open_pull_request_on_main(self):
        got = self.plan(FakeGh({90: pr_row(90)}))
        self.assertEqual((got["branch"], got["base"], got["chain"], got["depth"], got["draft"], got["stack_reason"]),
                         ("feature/parent", "main", [], 2, False, "config"))

    def test_a_squash_only_repository_makes_a_draft(self):
        got = self.plan(FakeGh({90: pr_row(90)}, merge=False))
        self.assertEqual((got["draft"], got["stack_reason"]), (True, "squash-sync"))

    def test_merge_settings_unknown_is_no_stack(self):
        self.refused(FakeGh({90: pr_row(90)}, merge=None), "did not say whether this repository allows merge commits")

    def test_the_numbers_it_takes(self):
        self.assertEqual((basepr.number("123"), basepr.number("#7")), (123, 7))
        for bad in ("", "#", "0", "-1", "01", "12a", "gld/41", None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                basepr.number(bad)

    def test_what_is_refused(self):
        cases = [
            ({}, "#90 is not a pull request of acme/app"),
            ({90: pr_row(90, state="closed", merged_at="2026-12-30T00:00:00Z")}, "already merged into main"),
            ({90: pr_row(90, state="closed")}, "closed without a merge"),
            ({90: pr_row(90, repo="someone/app")}, "comes from another repository (someone/app)"),
            ({90: pr_row(90, repo=None)}, "a deleted fork"),
            ({90: pr_row(90, head="main", base="release")}, "head is main"),
            ({90: pr_row(90, head="gld/42")}, "head is gld/42"),
            ({90: github.GhError("HTTP 502", (), 1, "HTTP 502")}, "cannot read pull request #90"),
        ]
        for pulls, text in cases:
            with self.subTest(text=text):
                self.refused(FakeGh(pulls), text)

    def test_the_chain_under_it(self):
        heads = {"feature/a": [{"number": 80, "state": "open", "head": {"ref": "feature/a", "repo": {"full_name": REPO}},
                                "base": {"ref": "main"}}]}
        got = self.plan(FakeGh({90: pr_row(90, base="feature/a")}, heads))
        self.assertEqual((got["chain"], got["depth"]), ([80], 3))

    def test_too_deep_a_stack(self):
        heads = {"feature/a": [{"number": 80, "state": "open", "head": {"ref": "feature/a", "repo": {"full_name": REPO}},
                                "base": {"ref": "feature/b"}}],
                 "feature/b": [{"number": 70, "state": "open", "head": {"ref": "feature/b", "repo": {"full_name": REPO}},
                                "base": {"ref": "main"}}]}
        gh = FakeGh({90: pr_row(90, base="feature/a")}, heads)
        self.refused(gh, "or more of one stack (at most 3)")
        self.assertNotIn("feature%2Fb", " ".join(gh.calls), "the walk stops at the limit")

    def test_a_base_that_is_no_pull_request(self):
        self.refused(FakeGh({90: pr_row(90, base="release")}), "targets release, which is neither main nor the head of "
                                                                 "an open pull request of acme/app")

    def test_two_pull_requests_of_one_branch_and_a_fork_head_are_not_one(self):
        row = {"number": 80, "state": "open", "head": {"ref": "feature/a", "repo": {"full_name": REPO}},
               "base": {"ref": "main"}}
        two = FakeGh({90: pr_row(90, base="feature/a")}, {"feature/a": [row, dict(row, number=81)]})
        self.refused(two, "the head of one open pull request (2)")
        fork = FakeGh({90: pr_row(90, base="feature/a")},
                      {"feature/a": [dict(row, head={"ref": "feature/a", "repo": {"full_name": "x/app"}})]})
        self.refused(fork, "neither main nor the head of an open pull request")

    def test_look(self):
        for row, want in ((pr_row(90), "open"), (pr_row(90, state="closed"), "closed"),
                          (pr_row(90, state="closed", merged_at="2026-12-30T00:00:00Z"), "merged"),
                          (pr_row(90, state="closed", merged_at="2026-12-30T00:00:00Z", base="feature/a"), "closed")):
            with self.subTest(want=want, base=row["base"]["ref"]):
                self.assertEqual(basepr.look(FakeGh({90: row}), 90, "main")[0], want)
        merged_a = pr_row(90, state="closed", merged_at="2026-12-30T00:00:00Z", base="feature/a")
        self.assertEqual(basepr.look(FakeGh({90: merged_a}), 90, "main", "feature/a")[0], "merged",
                         "merged into the branch it targeted at the start (a chain merged top-down): followed")
        self.assertEqual(basepr.look(FakeGh({90: merged_a}), 90, "main", "feature/b")[0], "closed")

    def test_the_issues_it_closes(self):
        self.assertEqual(basepr.closes("Closes #12, fixes #13; Close: #14\nresolves owner/repo#5 notclose #15 "
                                       "Fixed #3 see #16"), [3, 12, 13, 14])
        self.assertEqual((basepr.closes(None), basepr.closes("")), ([], []))
        self.assertEqual(self.plan(FakeGh({90: pr_row(90, body="Resolves #41")}))["closes"], [41])


class World(Member):
    """The engine on a real git world, started with `--base 90` (gh in process)."""
    PARENT_FILES = {"src/parent.py": "p = 1\n"}

    def setUp(self):
        super().setUp()
        self.parent_sha = self.push_branch("feature/parent", self.PARENT_FILES)
        self.set_base_rules(pr_row(90, sha=self.parent_sha))

    def set_base_rules(self, row, merge=True, extra=()):
        self.w.set_gh(issue_rules(extra=[{"args": ["api", f"repos/{REPO}/pulls/90"], "json": row},
                                         {"args": SETTINGS_ARGS, "json": settings(merge)}] + list(extra)))

    def dev(self, base_pr=90, answer=None, leader=None, mode="attended", **over):
        self.last_leader = leader or self.leader()
        u = self.units(self.last_leader, **over)
        return driver.run_issue(W.REPO, W.ISSUE, mode, W.PLUGIN_ROOT, self.w.environ, checkout=self.w.repo.path,
                                units=u, out=self.w.out, answer=answer, stage=4, base_pr=base_pr)


class Start(World):
    def test_the_worktree_and_the_pull_request_stand_on_the_pull_requests_head(self):
        self.ok(self.dev())
        st = self.state()
        self.assertEqual((st["base_sha"], st["base_branch"], st["draft"]), (self.parent_sha, "feature/parent", False))
        self.assertEqual(st["base_pr"], {"number": 90, "branch": "feature/parent", "sha": self.parent_sha,
                                         "base": "main", "chain": [], "depth": 2, "default": "main",
                                         "merged_at": None, "merged_into": None, "closes": [41]})
        self.assertNotIn("sprint", st)
        pr = self.pr_fields()[0]
        self.assertEqual((pr["base"], pr["draft"], pr["head"]), ("feature/parent", False, "gld/42"))
        self.assertEqual(self.prbody.stage4[0]["stack"], {"issue": None, "pr": 90, "branch": "feature/parent",
                                                          "tracker": None, "draft": False, "sync": 42,
                                                      "merged_into": None, "default": "main"})
        ctx = gitops.GitContext.from_state(st, base_env=self.w.environ)
        changed = {c["path"] for c in gitops.changed_files(ctx, gitops.head(ctx))}
        self.assertIn("src/app.py", changed)
        self.assertNotIn("src/parent.py", changed, "the parent's work is base, not this Issue's")
        start = self.log("issue-start")[0]["data"]
        self.assertEqual((start["base_branch"], start["base_pr"], start["depth"]), ("feature/parent", 90, 2))
        self.assertFalse(self.log("sprint-member"), "a person's stack is no sprint member")

    def test_a_squash_only_repository_opens_a_draft(self):
        self.set_base_rules(pr_row(90, sha=self.parent_sha), merge=False)
        self.ok(self.dev())
        self.assertEqual((self.state()["draft"], self.pr_fields()[0]["draft"]), (True, True))

    def test_status_shows_the_base(self):
        self.ok(self.dev())
        rep = cli.status_report(self.w.paths())
        self.assertEqual((rep["base"]["pr"], rep["base"]["branch"], rep["base"]["depth"]), (90, "feature/parent", 2))
        text = cli._format_status(rep)
        self.assertIn(f"- base: pull request #90 `feature/parent`@{self.parent_sha[:12]} (a person's stack, pull "
                      "request 2 of it)", text)

    def test_a_refusal_makes_nothing(self):
        self.set_base_rules(pr_row(90, repo="someone/app", sha=self.parent_sha))
        self.assertEqual(self.dev(), driver.EXIT_REFUSED)
        self.assertIn("--base 90: pull request #90 comes from another repository", self.w.out.getvalue())
        self.assertIsNone(self.state())
        self.assertFalse([c for c in self.w.gh.calls if "-X" in c["argv"]], "nothing written to GitHub")

    def test_a_head_origin_does_not_have_is_refused(self):
        self.set_base_rules(pr_row(90, head="feature/gone", sha=self.parent_sha))
        self.assertEqual(self.dev(), driver.EXIT_REFUSED)
        self.assertIn("cannot fetch 'feature/gone' (the head of pull request #90) from origin", self.w.out.getvalue())
        self.assertIsNone(self.state())

    def test_not_with_a_start_input_nor_a_resume(self):
        self.assertIn("a person's stack", driver._base_pr_problem(90, self.start(), None, None, 4))
        self.assertIn("a person's stack", driver._base_pr_problem(90, None, {"sprint": 1}, None, 4))
        self.assertIn("dev only", driver._base_pr_problem(90, None, None, {"answer": "rerun"}, 4))
        self.assertIn("from stage 4", driver._base_pr_problem(90, None, None, None, 3))
        self.assertIsNone(driver._base_pr_problem(90, None, None, None, 4))


class Resume(World):
    def test_the_same_pull_request_continues_another_is_refused(self):
        res = S.FakeResults({"design": [W.blocked, W.done]})
        ld = self.leader({"blocked": [W.leader_answer("escalate", recommendation={"answer": "rerun", "step": "design",
                                                                                   "note": ""})]})
        self.assertEqual(self.dev(leader=ld, results=res), driver.EXIT_NEEDS_HUMAN)
        self.assertEqual(self.dev(base_pr=91, leader=ld, results=res), driver.EXIT_REFUSED)
        self.assertIn("--base 91: this Issue has engine state started on pull request #90", self.w.out.getvalue())
        self.ok(self.dev(base_pr=None, leader=ld, results=res, answer={"answer": "rerun", "step": "design"}))
        st = self.state()
        self.assertEqual((st["base_branch"], st["base_pr"]["number"]), ("feature/parent", 90))
        self.assertEqual(self.pr_fields()[0]["base"], "feature/parent", "the resume opens it on the recorded base")


class EpicChild(World):
    """1.1.0 E4's refusal of a child on an unmerged sibling (commands/engine/dev.md §2, exit 4) gives way to the
    person's --base; an epic itself is never stacked."""
    cfg = S.config(features={"epics": True})

    def test_a_child_on_an_unmerged_sibling_stacks_with_base(self):
        body = "Parent Issue: #7\nDepends on: #41\n"
        self.w.set_gh(issue_rules(labels=("guild:child",), body=body, extra=[
            {"args": ["api", f"repos/{REPO}/pulls/90"], "json": pr_row(90, sha=self.parent_sha)},
            {"args": SETTINGS_ARGS, "json": settings()}, PARENT, SIBLING, NO_PRS,
            child_list((41, "Parent Issue: #7\n"), (42, body))]))
        self.ok(self.dev())
        self.assertEqual(self.state()["base_branch"], "feature/parent")

    def test_an_epic_is_refused(self):
        self.w.set_gh(issue_rules(labels=("guild:children",), extra=[
            {"args": ["api", f"repos/{REPO}/pulls/90"], "json": pr_row(90, sha=self.parent_sha)},
            {"args": SETTINGS_ARGS, "json": settings()}]))
        self.assertEqual(self.dev(), driver.EXIT_REFUSED)
        self.assertIn("--base 90: #42 is an epic", self.w.out.getvalue())
        self.assertIsNone(self.state())


class ParentMoves(World):
    """1.5.11 S item 2 — what the base pull request does while the Issue runs (driver._base_pr_watch, one read a
    step): merged into main → the Issue goes on and its pull request targets main; closed without a merge, or merged
    into another branch → the stop base-pr-closed for a person (rerun after it is open again, or escalate)."""

    def rules_seq(self, *rows):
        """pulls/90 answers `rows` in order (the last one repeats): the plan reads the first, each step the next."""
        rules = [{"args": ["api", f"repos/{REPO}/pulls/90"], "json": r, "times": 1} for r in rows[:-1]]
        rules.append({"args": ["api", f"repos/{REPO}/pulls/90"], "json": rows[-1]})
        self.w.set_gh(issue_rules(extra=rules + [{"args": SETTINGS_ARGS, "json": settings()}]))

    def test_closed_without_a_merge_stops_for_a_person(self):
        open_row = pr_row(90, sha=self.parent_sha)
        self.rules_seq(open_row, open_row, pr_row(90, state="closed", sha=self.parent_sha))
        self.assertEqual(self.dev(), driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        stop = self.state()["stop"]
        self.assertEqual((stop["reason"], stop["status"]), ("base-pr-closed", "needs_human"))
        self.assertIn("the base pull request #90 (feature/parent) was closed without a merge", stop["note"])
        self.assertEqual(stop["allowed_answers"], ["rerun", "escalate"])
        self.assertFalse(self.pr_fields(), "no pull request on a closed base")
        self.assertNotIn("base-pr-closed", [c["situation"] for c in self.last_leader.calls],
                         "the leader is never asked about the base")
        self.assertEqual(self.dev(base_pr=None, answer={"answer": "rerun"}), driver.EXIT_NEEDS_HUMAN,
                         "still closed: the check stops again before the step")
        self.rules_seq(open_row)                                   # the person reopened it
        self.ok(self.dev(base_pr=None, answer={"answer": "rerun"}))
        self.assertEqual(self.pr_fields()[0]["base"], "feature/parent")

    def test_merged_into_another_branch_is_the_same_stop(self):
        open_row = pr_row(90, sha=self.parent_sha)
        self.rules_seq(open_row, open_row, pr_row(90, state="closed", merged_at="2026-12-31T01:00:00Z",
                                                  base="release", sha=self.parent_sha))
        self.assertEqual(self.dev(), driver.EXIT_NEEDS_HUMAN)
        note = self.state()["stop"]["note"]
        self.assertIn("was merged into release, neither main nor the branch it targeted at the start (main)", note)
        self.assertIn("a merged pull request does not reopen: escalate", note)

    def test_closed_says_this_issues_pull_request_may_need_reopening_too(self):
        open_row = pr_row(90, sha=self.parent_sha)
        self.rules_seq(open_row, open_row, pr_row(90, state="closed", sha=self.parent_sha))
        self.assertEqual(self.dev(), driver.EXIT_NEEDS_HUMAN)
        self.assertIn("reopen it (and this Issue's pull request, if GitHub closed it with the branch)",
                      self.state()["stop"]["note"])

    def test_merged_into_its_own_base_before_the_pull_request_targets_that(self):
        """A chain merged top-down: P (on feature/a, the head of open PR 80) merged into feature/a — the Issue goes on
        and its pull request targets feature/a; the PR body says P merged instead of "merge P first"."""
        self.push_branch("feature/a", {"src/a.py": "a = 1\n"})
        heads = {"args": ["api", f"repos/{REPO}/pulls?head=*"],
                 "json": [{"number": 80, "state": "open", "head": {"ref": "feature/a", "repo": {"full_name": REPO}},
                           "base": {"ref": "main"}}]}
        open_row = pr_row(90, base="feature/a", sha=self.parent_sha)
        merged = pr_row(90, base="feature/a", state="closed", merged_at="2026-12-31T01:00:00Z", sha=self.parent_sha)
        rules = [{"args": ["api", f"repos/{REPO}/pulls/90"], "json": open_row, "times": 2},
                 {"args": ["api", f"repos/{REPO}/pulls/90"], "json": merged}]
        self.w.set_gh(issue_rules(extra=rules + [heads, {"args": SETTINGS_ARGS, "json": settings()}]))
        self.ok(self.dev())
        st = self.state()
        self.assertEqual((st["base_branch"], st["base_pr"]["merged_into"], st["base_pr"]["depth"]),
                         ("feature/a", "feature/a", 3))
        self.assertEqual(self.pr_fields()[0]["base"], "feature/a")
        self.assertEqual(self.prbody.stage4[-1]["stack"]["merged_into"], "feature/a")

    def test_merged_into_main_before_the_pull_request_retargets_it(self):
        open_row = pr_row(90, sha=self.parent_sha)
        self.rules_seq(open_row, open_row, pr_row(90, state="closed", merged_at="2026-12-31T01:00:00Z",
                                                  sha=self.parent_sha))
        self.ok(self.dev())
        st = self.state()
        self.assertEqual((st["base_branch"], st["base_pr"]["merged_at"]), ("main", "2026-12-31T01:00:00Z"))
        self.assertEqual(self.pr_fields()[0]["base"], "main")
        self.assertEqual(self.prbody.stage4[-1]["stack"]["pr"], 90, "the stack mark stays for sprint sync --issue")
        reads = [c for c in self.w.gh.calls if c["argv"] == ["api", f"repos/{REPO}/pulls/90"]]
        self.assertEqual(len(reads), 3, "no read after it merged")
        notes = [l for l in self.log("warning") if (l.get("data") or {}).get("kind") == "base-pr-merged"]
        self.assertEqual(len(notes), 1)
        self.assertIn("#90 merged 2026-12-31T01:00:00Z; the base is main now", cli._format_status(
            cli.status_report(self.w.paths())))

    def test_the_analysis_reads_the_stack(self):
        """issue.md says the Issue is built on pull request #90 and the Issues it closes (a dependency on #41 is met),
        until #90 merged."""
        self.ok(self.dev())
        mds = glob.glob(os.path.join(self.w.paths().issue_dir, "runs", "*", "*", "in", "issue.md"))
        self.assertTrue(mds)
        with open(mds[0], encoding="utf-8") as f:
            md = f.read()
        self.assertIn("- stacked on: pull request #90 — this Issue's branch starts from its head (feature/parent), so "
                      "the change of pull request #90 (it closes #41) is in its base: a dependency on #41 or pull "
                      "request #90 is met", md)
        self.assertEqual(self.state()["base_pr"]["closes"], [41])

    def test_github_not_answering_is_an_infra_stop(self):
        open_row = pr_row(90, sha=self.parent_sha)
        rules = [{"args": ["api", f"repos/{REPO}/pulls/90"], "json": open_row, "times": 2},
                 {"args": ["api", f"repos/{REPO}/pulls/90"], "exit_code": 1, "stderr": "HTTP 502"}]
        self.w.set_gh(issue_rules(extra=rules + [{"args": SETTINGS_ARGS, "json": settings()}]))
        self.assertEqual(self.dev(), driver.EXIT_NEEDS_HUMAN)
        self.assertEqual(self.state()["stop"]["reason"], "infra-stop")
        self.assertIn("the base pull request #90", self.state()["stop"]["note"])


class Body(unittest.TestCase):
    """The PR body's stack block of a person's stack (prbody._stack_lines with basepr.stack_of)."""

    def lines(self, **bp):
        state = {"issue": 42, "draft": bp.pop("draft", True),
                 "base_pr": dict({"number": 90, "branch": "feature/parent", "default": "main"}, **bp)}
        return "\n".join(prbody._stack_lines(basepr.stack_of(state)))

    def test_open(self):
        text = self.lines()
        self.assertIn("이 PR은 PR #90 위에 있다 — 먼저 머지할 것", text)
        self.assertIn("`/gld sprint sync --issue 42`", text)

    def test_merged_before_the_pull_request(self):
        text = self.lines(merged_at="2026-12-31T01:00:00Z", merged_into="main")
        self.assertNotIn("먼저 머지할 것", text)
        self.assertIn("PR #90 (`feature/parent`)은 `main`에 머지됐다 — 이 PR은 `main`을 향한다", text)
        self.assertIn("`/gld sprint sync --issue 42`가 `main`을 머지·검증하고 ready로", text)
        text = self.lines(merged_at="2026-12-31T01:00:00Z", merged_into="feature/a")
        self.assertIn("사람이 확인하고 ready로", text)
        self.assertNotIn("sync --issue", text, "the sync cannot follow a merge into another branch")
        self.assertNotIn("draft", self.lines(merged_at="x", merged_into="main", draft=False))


class KindSweep(unittest.TestCase):
    """The places that took "not the default branch" for "a gld/ branch" (the kind sweep of base = default): one test
    of a stacked Issue (_stacked — also _settings_after_base's, which then never reads the person's branch as the
    default branch) and the effective base's tips."""

    def env(self, base, state, default="main"):
        return types.SimpleNamespace(base_branch=base, default_branch=default, state=state,
                                     log=lambda *a, **k: None, ctx=None, config=None)

    @staticmethod
    def tips(*names):
        return [r for b in names for r in (f"refs/heads/{b}", f"refs/remotes/origin/{b}")]

    def test_the_base_tips(self):
        bp = {"base_pr": {"number": 90, "branch": "feature/parent"}}
        self.assertEqual(driver._base_tips(self.env("feature/parent", bp)), self.tips("feature/parent", "main"))
        self.assertEqual(driver._base_tips(self.env("main", bp)), self.tips("main", "feature/parent"),
                         "the base pull request merged: main is the base, its old branch still is base")
        self.assertEqual(driver._base_tips(self.env("gld/41", {})), self.tips("gld/41", "main"), "a member as before")
        self.assertEqual(driver._base_tips(self.env("main", {})), self.tips("main"), "a plain run as before")
        self.assertEqual(driver._base_tips(self.env("release", {})), self.tips("release"))

    def test_stacked(self):
        self.assertTrue(driver._stacked(self.env("feature/parent", {"base_pr": {"branch": "feature/parent"}})))
        self.assertTrue(driver._stacked(self.env("gld/41", {})))
        self.assertFalse(driver._stacked(self.env("main", {})))
        self.assertFalse(driver._stacked(self.env("feature/parent", None)))


class Cli(unittest.TestCase):
    def test_the_argument(self):
        p = cli.build_parser()
        self.assertEqual(p.parse_args(["dev", "--repo", REPO, "--issue", "42", "--base", "#90"]).base, 90)
        self.assertIsNone(p.parse_args(["dev", "--repo", REPO, "--issue", "42"]).base)
        with self.assertRaises(SystemExit):
            p.parse_args(["dev", "--repo", REPO, "--issue", "42", "--base", "feature/x"])

    def test_not_with_a_start_input(self):
        import io
        out = io.StringIO()
        args = cli.build_parser().parse_args(["dev", "--repo", REPO, "--issue", "42", "--base", "90", "--sprint", "7",
                                              "--base-sha", "a" * 40, "--base-branch", "main", "--foreground",
                                              "--mode", "unattended"])
        self.assertEqual(cli._dev(args, {"GLD_ENGINE_HOME": "/nonexistent-gld-home"}, out), cli.EXIT_REFUSED)
        self.assertIn("--base is a person's stack", out.getvalue())
        self.assertEqual(codes.STAGE4, 4)


if __name__ == "__main__":
    unittest.main()
