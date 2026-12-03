"""Stage 2 — the done-gate, engine side (scope §2.2, D6, D7, D19, D26, V8: L16, L17, L19, L24).

The leader's own D6 checks (AC / discovery cover, approve-with-unmet / -include) are session
A's (test_leader). Here: the done-gate request facts, approve → PR, rerun → back_to and the
counter, the engine's own manual-AC ↔ checklist check before an approve is applied, the
mandatory-rule gate position and the §4.4-3 re-verification right before the done-gate and
again before the push (the done-gate writes nothing — D26).
"""

import json
import os
import tempfile
import unittest

from gxengine import codes, driver, gitops, instructions, lifecycle, procedure as procmod, rules, store
from tests import c_world as W
from tests.s3_world import Delegate
from tests.test_leader_flow import LA, Stage2, events, steps_of

SPECS = W.SPECS


def approve(**kw):
    kw.setdefault("ac_verdicts", [{"ac": 1, "status": "met", "evidence": "x = 2"}])
    kw.setdefault("discoveries", [])
    return LA("approve", reason="acceptance-met", **kw)


def with_qa():
    steps = W.stage2_steps()
    steps.insert(3, {"id": "qa", "role": "qa", "inputs": ["in:review.diff"],
                     "outputs": ["docs/specs/{issue}/manual-test-checklist.md"], "checks": ["qa-acceptance"],
                     "on_fail": {"back_to": "implement", "max": 2}})
    return steps


class DoneGate(Stage2):
    def test_l16_approve_goes_to_the_pr_with_the_done_gate_facts(self):
        ld = self.leader({"done-gate": [approve()]})
        rc = self.run2(ld)
        self.assertEqual(rc, driver.EXIT_OK, self.w.out.getvalue())
        st = self.w.state()
        self.assertEqual(st["github"]["pr_number"], 77)
        self.assertEqual(steps_of(st)["done-gate"], "done")
        call = [c for c in ld.calls if c["situation"] == "done-gate"][0]
        self.assertEqual((call["kind"], call["step"]), ("check", "done-gate"))
        req = call["request"]
        self.assertIn("x = 2", req.review_diff)                          # in:review.diff (base range)
        self.assertIn("Please show the quiz type.", req.issue_md)
        self.assertIsNone(req.templates)
        log = self.w.log()
        order = [l["event"] for l in log if l["event"] in ("leader-call", "pr-created")]
        self.assertEqual(order[-1], "pr-created")
        self.assertEqual(events(log, "answer")[-1]["data"]["answer"], "approve")

    def test_review_diff_of_the_done_gate_shows_a_binary_file_as_one_line(self):
        # Q4 × P5 (#1797): the done-gate's in:review.diff is the review steps' text (no `-a`)
        session = W.FakeSession(self.w, {"implement": [{"write": {"src/app.py": "x = 2\n",
                                                                  "assets/golden.png": "\x00PNG\x00\x01\x02"},
                                                        "commit": "feat: quiz type"}]})
        ld = self.leader({"done-gate": [approve()]})
        rc = self.run2(ld, session=session)
        self.assertEqual(rc, driver.EXIT_OK, self.w.out.getvalue())
        req = [c for c in ld.calls if c["situation"] == "done-gate"][0]["request"]
        self.assertIn("Binary files", req.review_diff)
        self.assertIn("assets/golden.png", req.review_diff)
        self.assertNotIn("\x00", req.review_diff)
        self.assertIn("x = 2", req.review_diff)

    def test_l17_rerun_implement_goes_back_and_counts(self):
        ld = self.leader({"done-gate": [LA("rerun", step="implement", reason="real-defect", note="AC 1 unmet"),
                                        LA("rerun", step="review", reason="upstream-gap"), approve()]})
        rc = self.run2(ld)
        self.assertEqual(rc, driver.EXIT_OK, self.w.out.getvalue())
        st = self.w.state()
        self.assertEqual(st["counters"]["done_rerun"], 2)
        backs = [l["data"]["target"] for l in events(self.w.log(), "back-to") if l["data"].get("answer") == "rerun"]
        self.assertEqual(backs, ["implement", "review"])
        self.assertEqual([c["situation"] for c in ld.calls].count("done-gate"), 3)
        # the third done-gate call sees both reruns used (the narrowing itself is session A's)
        third = [c for c in ld.calls if c["situation"] == "done-gate"][2]["request"]
        self.assertEqual(third.state["counters"]["done_rerun"], 2)
        self.assertIn("AC 1 unmet", lifecycle.read_leader_decision(self.w.paths()))
        self.assertEqual([w["data"]["revision"] for w in events(self.w.log(), "procedure-written")], [1, 2])

    def test_engine_refuses_an_approve_with_an_unreferenced_manual_ac(self):
        ld = self.leader({"done-gate": [approve(ac_verdicts=[{"ac": 1, "status": "manual", "evidence": "tap"}])]})
        self.assertEqual(self.run2(ld), driver.EXIT_NEEDS_HUMAN)
        st = self.w.state()
        self.assertEqual((st["stop"]["reason"], st["stop"]["status"]), ("done-gate", "needs_human"))
        self.assertEqual(st["stop"]["leader_failed"], {"code": "output-format", "detail": "manual-not-in-checklist"})
        self.assertIsNone(st["github"]["pr_number"])
        self.assertFalse([c for c in self.w.gh_calls() if c["argv"][:4] == ["api", "-X", "POST", "repos/acme/app/pulls"]])

    def test_l19_a_red_run_never_reaches_the_done_gate(self):
        runner = W.FakeRunner({"test": [1]})
        ld = self.leader({"on-fail-exceeded": [LA("escalate", reason="real-defect", recommendation={
            "answer": "rerun", "step": "implement", "note": "fix"})]})
        self.assertEqual(self.run2(ld, runner=runner), driver.EXIT_NEEDS_HUMAN)
        self.assertNotIn("done-gate", [c["situation"] for c in ld.calls])
        self.assertEqual(steps_of(self.w.state())["done-gate"], "pending")


class DoneGateWithQa(Stage2):
    world_kw = {"steps": with_qa()}

    def test_manual_ac_referenced_by_the_checklist_is_approved(self):
        sess = W.FakeSession(self.w, {"qa": [{"write": {f"{SPECS}/manual-test-checklist.md": "- [ ] AC #1: tap\n"}}]})
        ld = self.leader({"done-gate": [approve(ac_verdicts=[{"ac": 1, "status": "manual", "evidence": "tap"}])]})
        self.assertEqual(self.run2(ld, session=sess), driver.EXIT_OK, self.w.out.getvalue())

    def test_qa_may_write_the_qa_report_its_procedure_does_not_declare(self):
        # 1.1.8 (word_app #1621 / #1622): the qa step declares the checklist only (every plugin template, every
        # repository copy); the engine gives it qa-report.md as an optional output — write scope, brief,
        # instruction — and commits it with the checklist
        report = f"{SPECS}/qa-report.md"
        sess = W.FakeSession(self.w, {"qa": [{"write": {f"{SPECS}/manual-test-checklist.md": "- [ ] tap (AC #1)\n",
                                                        report: "## 릴리스 노트\n- x\n"}}]})
        ld = self.leader({"done-gate": [approve()]})
        self.assertEqual(self.run2(ld, session=sess), driver.EXIT_OK, self.w.out.getvalue())
        call = [c for c in sess.calls if c["step"] == "qa"][0]
        self.assertEqual(call["outputs"], [f"{SPECS}/manual-test-checklist.md", report])      # the sandbox scope
        self.assertIn("### Optional outputs — you may also write these paths\n\n- `" + report + "`", call["instruction"])
        from gxengine import store
        brief = store.read_brief_or_none(self.w.paths(), "qa", 1)
        self.assertEqual((brief["outputs"], brief["optional_outputs"]),
                         ([f"{SPECS}/manual-test-checklist.md"], [report]))
        self.assertEqual(self.w.wt_git("show", f"HEAD:{report}").strip(), "## 릴리스 노트\n- x")
        proc = self.w.wt_git("show", f"HEAD:{SPECS}/procedure.yaml")
        self.assertNotIn("qa-report", proc)                     # nothing written into procedure.yaml
        # a step without optional outputs has no such brief field
        self.assertNotIn("optional_outputs", store.read_brief_or_none(self.w.paths(), "implement", 1))

    def test_v4_judgment_documents_alone_do_not_rerun_before_the_done_gate(self):
        sess = W.FakeSession(self.w, {"qa": [{"write": {f"{SPECS}/manual-test-checklist.md": "- [ ] tap\n"}}]})
        runner = W.FakeRunner()
        ld = self.leader({"done-gate": [approve()]})
        self.assertEqual(self.run2(ld, session=sess, runner=runner), driver.EXIT_OK, self.w.out.getvalue())
        rv = [l["step"] for l in events(self.w.log(), "reverify")]
        # the engine's revision-2 commit of procedure.yaml (after ac-format ran) is not exempt
        # from §4.4-3 (fail-closed, as in stage 1): the free plugin check ac-format runs again.
        self.assertEqual(rv, ["ac-format"])
        self.assertEqual(runner.calls.count("test"), 1)
        self.assertEqual([c["situation"] for c in ld.calls].count("done-gate"), 1)


RULE_DOC = ("# conventions\n\n- **새로 쓰기 판정**: `git for-each-ref --sort=-creatordate refs/tags` 의 최신 vX.Y.Z 생성일과 "
            "`git log -1 --format=%ai origin/main -- release_notes/ko.txt` 를 비교한다. 대상: `release_notes/{ko,en}.txt`, "
            "`notes/*.md`.\n")


class RepoFacts(Stage2):
    """1.1.10 (word_app #2136): qa has no shell, a project rule asks qa-report.md for raw read-only git output — the
    engine fetches (the base branch, the tags) and gives qa and the done gate in:repo-facts.md."""
    world_kw = {"steps": with_qa(), "extra_files": {"docs/standards/conventions.md": RULE_DOC,
                                                     "release_notes/ko.txt": "- 새 기능\n",
                                                     "release_notes/en.txt": "- new feature\n",
                                                     "notes/a.md": "a\n", "notes/sub/b.md": "b\n"}}

    def qa_session(self):
        return W.FakeSession(self.w, {"qa": [{"write": {f"{SPECS}/manual-test-checklist.md": "- [ ] tap (AC #1)\n"}}]})

    def test_qa_and_the_done_gate_get_the_raw_output_of_read_only_git_commands(self):
        other = self.w.repo.clone_remote()                  # a release tag only the remote has (a human's fetch)
        other.git("tag", "v1.2.0")
        other.git("push", "-q", "origin", "v1.2.0")
        self.assertEqual(self.w.repo.git("tag", "--list").strip(), "")
        sess = self.qa_session()
        ld = self.leader({"done-gate": [approve()]})
        self.assertEqual(self.run2(ld, session=sess), driver.EXIT_OK, self.w.out.getvalue())
        text = self.in_file("qa", 1, "repo-facts.md")
        tip = self.w.repo.git("rev-parse", "refs/remotes/origin/main").strip()
        self.assertIn("- fetch of the base branch 'main' into refs/remotes/origin/main: ok", text)
        self.assertIn("- fetch of the tags into refs/tags (never forced): ok", text)
        self.assertIn(f"- base branch: main; `origin/main` below = {tip}", text)
        tags = ("$ git for-each-ref --sort=-creatordate --count=10 "
                "'--format=%(refname:short) %(creatordate:iso) %(objectname:short)' refs/tags\nv1.2.0 ")
        self.assertIn(tags, text)                           # fetched by the engine, pasted as git printed it
        self.assertIn("'refs/tags/v[0-9]*'\nv1.2.0 ", text)
        self.assertEqual(self.w.repo.git("tag", "--list").strip(), "v1.2.0")
        for p in ("release_notes/ko.txt", "release_notes/en.txt", "notes/a.md"):
            line = f"$ git log -1 '--format=%H %ai %s' origin/main -- {p}\n"
            self.assertIn(line, text)
            out = text[text.index(line) + len(line):].splitlines()[0]
            self.assertRegex(out, r"^[0-9a-f]{40} \d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4} ")
        self.assertNotIn("notes/sub/b.md", text)            # `*` stays inside one folder
        changed = text[text.index("each file this Issue's branch changes"):]
        self.assertIn("-- src/app.py\n", changed)          # the developer's change (FakeSession default)
        brief = store.read_brief_or_none(self.w.paths(), "qa", 1)
        self.assertIn("repo-facts.md", brief["in_files"])
        call = [c for c in sess.calls if c["step"] == "qa"][0]
        self.assertIn("- `repo-facts.md`", call["instruction"])
        self.assertIn("**Command output as evidence**", call["instruction"])
        self.assertNotIn("repo-facts", self.w.wt_git("show", f"HEAD:{SPECS}/procedure.yaml"))   # by role, not written
        # 1.1.11 (#3 / #4): the developer — the one step with a shell — gets it too; a tester review does not
        self.assertIn("repo-facts.md", store.read_brief_or_none(self.w.paths(), "implement", 1)["in_files"])
        self.assertIn("v1.2.0 ", self.in_file("implement", 1, "repo-facts.md"))
        self.assertNotIn("repo-facts.md", store.read_brief_or_none(self.w.paths(), "review", 1)["in_files"])
        impl = [c for c in sess.calls if c["step"] == "implement"][0]["instruction"]
        self.assertIn("**What the project's rules require of this change is yours**", impl)
        self.assertIn("- `repo-facts.md` — raw output of read-only git commands", impl)
        req = [c for c in ld.calls if c["situation"] == "done-gate"][0]["request"]
        self.assertIn(tags, req.repo_facts)                 # the done gate gets a fresh copy

    def test_a_tag_made_again_at_the_remote_is_kept_here_and_new_tags_still_arrive(self):
        # 1.1.13 (word_app #2142): v1.0.0 was made again at the remote (another annotated tag object, the same commit)
        # and v0.9.0 points at another commit there — 1.1.10's `refs/tags/*:refs/tags/*` fetch was refused as a whole
        # (rc=1, `--quiet` hid why) and the facts said FAILED on every run
        r = self.w.repo
        r.git("tag", "-a", "v1.0.0", "-m", "first")
        r.git("push", "-q", "origin", "v1.0.0")
        r.git("tag", "v0.9.0")
        other = r.clone_remote()
        other.git("tag", "-f", "-a", "v1.0.0", "-m", "made again")
        other.git("push", "-q", "-f", "origin", "v1.0.0")
        other.git("commit", "-q", "--allow-empty", "-m", "elsewhere")
        other.git("tag", "v0.9.0")
        other.git("tag", "-a", "v1.1.0", "-m", "new release")
        other.git("push", "-q", "origin", "v0.9.0", "v1.1.0")
        mine = {t: r.git("rev-parse", f"refs/tags/{t}").strip() for t in ("v1.0.0", "v0.9.0")}
        theirs = {t: other.git("rev-parse", f"refs/tags/{t}").strip() for t in ("v1.0.0", "v0.9.0")}
        commit = r.git("rev-parse", "v1.0.0^{}").strip()
        self.assertNotEqual(mine["v1.0.0"], theirs["v1.0.0"])
        ld = self.leader({"done-gate": [approve()]})
        self.assertEqual(self.run2(ld, session=self.qa_session()), driver.EXIT_OK, self.w.out.getvalue())
        first = self.in_file("implement", 1, "repo-facts.md")           # the developer's step fetches first
        self.assertIn("- fetch of the tags into refs/tags (never forced): ok — the remote has 3 tag(s); 1 this "
                      "checkout had not, fetched now: v1.1.0; 2 differ from the remote's and were kept as they are "
                      "here (never overwritten)", first)
        text = self.in_file("qa", 1, "repo-facts.md")
        self.assertIn("- fetch of the tags into refs/tags (never forced): ok — the remote has 3 tag(s); none was "
                      "missing here; 2 differ", text)
        self.assertEqual(r.git("rev-parse", "refs/tags/v1.1.0").strip(), other.git("rev-parse", "v1.1.0").strip())
        self.assertEqual({t: r.git("rev-parse", f"refs/tags/{t}").strip() for t in mine}, mine)   # never overwritten
        vtags = text[text.index("'refs/tags/v[0-9]*'\n"):text.index("```", text.index("'refs/tags/v[0-9]*'\n"))]
        self.assertIn("\nv1.1.0 ", vtags)                                   # the new release is in the list
        sec = text[text.index("## Tags that differ between this checkout and the remote"):text.index("## Base branch")]
        self.assertIn(f"- `v1.0.0`: here tag object {mine['v1.0.0'][:12]}, remote {theirs['v1.0.0'][:12]} — the same "
                      f"commit {commit[:12]} (the tag was made again", sec)
        self.assertIn(f"- **WARNING — another commit**: `v0.9.0`: here {mine['v0.9.0'][:12]} → commit "
                      f"{mine['v0.9.0'][:12]}, remote {theirs['v0.9.0'][:12]} → commit {theirs['v0.9.0'][:12]}.", sec)
        self.assertLess(sec.index("WARNING"), sec.index("`v1.0.0`"))     # a different commit comes first
        self.assertNotIn("FAILED", text)

    def test_a_failed_fetch_is_written_down_and_the_step_still_runs(self):
        def no_fetch(ctx, *a):
            raise gitops.GitError("fetch: could not read from remote repository")
        units_gitops = Delegate(gitops, fetch_branches=no_fetch, fetch_tags=no_fetch)
        ld = self.leader({"done-gate": [approve()]})
        self.assertEqual(self.run2(ld, session=self.qa_session(), gitops=units_gitops), driver.EXIT_OK,
                         self.w.out.getvalue())
        text = self.in_file("qa", 1, "repo-facts.md")
        self.assertIn("- fetch of the tags into refs/tags (never forced): FAILED (fetch: could not read from remote "
                      "repository) — the output below is the local state, which may be older", text)
        self.assertIn("refs/tags\n(no output)\n", text)     # a repository without tags: no break
        self.assertIn("-- release_notes/ko.txt\n", text)


class IssueForEveryRole(Stage2):
    """1.1.11 (rule-coverage #27, word_app #2037): an AC points at a list in the Issue body, but the tester,
    tech-lead and developer steps only got analysis.md — every role step gets in:issue.md, from any procedure."""
    world_kw = {"steps": with_qa()}

    def test_every_role_step_gets_the_issue_without_a_procedure_change(self):
        sess = W.FakeSession(self.w, {"qa": [{"write": {f"{SPECS}/manual-test-checklist.md": "- [ ] tap (AC #1)\n"}}]})
        ld = self.leader({"done-gate": [approve()]})
        self.assertEqual(self.run2(ld, session=sess), driver.EXIT_OK, self.w.out.getvalue())
        for step in ("implement", "review", "qa"):           # developer, tester, qa — none names in:issue.md
            with self.subTest(step=step):
                brief = store.read_brief_or_none(self.w.paths(), step, 1)
                self.assertIn("issue.md", brief["in_files"])
                self.assertNotIn(os.path.join(brief["in_dir"], "issue.md"), brief["inputs"])
                self.assertIn("Please show the quiz type.", self.in_file(step, 1, "issue.md"))
                call = [c for c in sess.calls if c["step"] == step][0]
                self.assertIn("- `issue.md` — the Issue as written", call["instruction"])
        self.assertEqual(store.read_brief_or_none(self.w.paths(), "implement", 1)["in_files"][:3],
                         ["failure-summary.md", "leader-decision.md", "issue.md"])     # the procedure's own first
        proc = json.loads(self.w.wt_git("show", f"HEAD:{SPECS}/procedure.yaml"))
        impl = next(s for s in proc["steps"] if s["id"] == "implement")
        self.assertNotIn("in:issue.md", impl["inputs"])         # never written into procedure.yaml


class RepoFactsText(unittest.TestCase):
    """1.1.10: history.repo_facts_md / rule_paths on their own."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        from tests.helpers.gitrepo import GitRepo
        self.repo = GitRepo.create(self._tmp.name, files={"docs/standards/c.md": "see `rel/{a,b}.txt`, x.txt and b.txt\n",
                                                          "rel/a.txt": "a\n", "rel/b.txt": "b\n", "x.txt": "x\n"},
                                   with_remote=False)
        git_dir = os.path.join(os.path.realpath(self.repo.path), ".git")
        sha = self.repo.git("rev-parse", "HEAD").strip()
        self.ctx = gitops.GitContext(git_dir, git_dir, self.repo.path, self.repo.path, sha, None, None,
                                     base_env=self.repo.env)          # no remote, no origin/main, no tag

    def tearDown(self):
        self._tmp.cleanup()

    def test_braces_globs_and_no_bare_names(self):
        from gxengine import history
        tree = {"rel/a.txt", "rel/b.txt", "rel/sub/c.txt", "x.txt", "docs/y.md"}
        self.assertEqual(history.expand_braces("rel/{a,b}.{txt,md}"), ["rel/a.txt", "rel/a.md", "rel/b.txt", "rel/b.md"])
        self.assertEqual(history.rule_paths("`rel/{a,b}.txt`, rel/*.txt (x.txt) y.md **/c.txt *.txt", tree),
                         ["rel/a.txt", "rel/b.txt", "x.txt"])

    def test_no_tag_no_remote_branch_no_break(self):
        from gxengine import history
        text = history.repo_facts_md(self.ctx, base_branch="main", head_sha=self.ctx.base_sha)
        self.assertIn("- fetch: not done — the output below is the local state, which may be older", text)
        self.assertIn(f"`{self.ctx.base_sha}` below = {self.ctx.base_sha}", text)   # no origin/main: the base itself
        self.assertIn("refs/tags\n(no output)\n", text)
        self.assertIn(f"-- rel/a.txt\n{self.ctx.base_sha} ", text)
        self.assertIn(f"-- rel/b.txt\n{self.ctx.base_sha} ", text)
        self.assertIn(f"-- x.txt\n{self.ctx.base_sha} ", text)   # a top-level file is a path
        self.assertNotIn("-- b.txt", text)                  # a bare name of a deeper file is not
        self.assertIn("## Last commit on", text)

    def test_a_rule_document_that_cannot_be_read_does_not_drop_the_other_documents_paths(self):
        # 1.1.13 (same kind as word_app #2142): the paths of every rule document were read in one try — one document
        # gitops refuses (here a name with a backslash) emptied the whole list
        from gxengine import history
        first = self.ctx.base_sha
        self.repo.write("docs/standards/a\\b.md", "see `x.txt`\n")
        self.repo.commit("odd doc", paths=["docs/standards/a\\b.md"])
        self.ctx.base_sha = self.repo.git("rev-parse", "HEAD").strip()
        text = history.repo_facts_md(self.ctx, base_branch="main", head_sha=self.ctx.base_sha)
        self.assertIn(f"-- rel/a.txt\n{first} ", text)                       # c.md's paths are still there
        self.assertIn("- paths the rule document docs/standards/a\\b.md names: not a repository-relative path", text)


class TagFetch(unittest.TestCase):
    """1.1.13 (word_app #2142): gitops.fetch_tags on its own — why a failure failed is written down."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        from tests.helpers.gitrepo import GitRepo
        self.repo = GitRepo.create(self._tmp.name, files={"a.txt": "a\n"})
        self.repo.git("push", "-q", "origin", "main")
        git_dir = os.path.join(os.path.realpath(self.repo.path), ".git")
        self.sha = self.repo.git("rev-parse", "HEAD").strip()
        self.ctx = gitops.GitContext(git_dir, git_dir, self.repo.path, self.repo.path, self.sha, self.repo.remote,
                                     "main", base_env=self.repo.env)

    def tearDown(self):
        self._tmp.cleanup()

    def test_an_unreachable_remote_is_a_git_error_with_git_s_reason_and_the_facts_say_it(self):
        from gxengine import history
        self.ctx.remote_url = os.path.join(self._tmp.name, "gone.git")
        with self.assertRaises(gitops.GitError) as cm:
            gitops.fetch_tags(self.ctx)
        self.assertRegex(str(cm.exception), r"ls-remote --tags .*gone\.git: rc=\d+: .*(does not appear to be a git "
                                            r"repository|not a git repository)")
        text = history.repo_facts_md(self.ctx, base_branch="main", head_sha=self.sha,
                                     fetched=[(history.TAGS_FETCH, cm.exception)])
        self.assertIn("- fetch of the tags into refs/tags (never forced): FAILED (git ls-remote --tags ", text)
        self.assertIn("— the output below is the local state, which may be older", text)

    def test_a_refused_tag_keeps_git_s_refusal_line_and_the_others_of_its_call_are_counted(self):
        # a tag made here between the listing and the fetch (a human's `git tag`): git refuses it — the line `--quiet`
        # used to drop is the reason written down
        other = self.repo.clone_remote()
        other.git("tag", "-a", "v2.0.0", "-m", "remote")
        other.git("tag", "-a", "v2.1.0", "-m", "remote")
        other.git("push", "-q", "origin", "v2.0.0", "v2.1.0")
        real = gitops._local_tags
        calls = []

        def local_tags(ctx):
            calls.append(1)
            if len(calls) == 1:
                self.repo.git("tag", "-a", "v2.0.0", "-m", "here")     # after the engine looked
                return {}
            return real(ctx)
        from unittest import mock
        with mock.patch.object(gitops, "_local_tags", local_tags):
            rep = gitops.fetch_tags(self.ctx)
        self.assertEqual((rep["fetched"], rep["not_fetched"]), (["v2.1.0"], ["v2.0.0"]))
        self.assertEqual(len(rep["failed"]), 1)
        self.assertIn("v2.0.0", rep["failed"][0])
        self.assertIn("would clobber existing tag", rep["failed"][0])
        self.assertNotEqual(self.repo.git("rev-parse", "refs/tags/v2.0.0").strip(),
                            other.git("rev-parse", "refs/tags/v2.0.0").strip())     # the local one stays
        from gxengine import history
        text = history.repo_facts_md(self.ctx, base_branch="main", head_sha=self.sha,
                                     fetched=[(history.TAGS_FETCH, None, rep)])
        self.assertIn("- fetch of the tags into refs/tags (never forced): PARTLY FAILED — 1 tag(s) the remote has "
                      "are still not here (v2.0.0): git said rc=1: ", text)
        self.assertIn("would clobber existing tag", text)

    def test_the_differ_list_is_capped_and_odd_names_are_not_fetched(self):
        rep = {"remote": 30, "fetched": [], "failed": [], "not_fetched": [], "skipped": ["a..b"],
               "differ": [{"name": f"t{i}", "local": "1" * 40, "remote": "2" * 40, "local_commit": "3" * 40,
                           "remote_commit": "3" * 40} for i in range(gitops.TAG_DIFFER_MAX)],
               "differ_total": 25}
        from gxengine import history
        text = history.repo_facts_md(self.ctx, base_branch="main", head_sha=self.sha,
                                     fetched=[(history.TAGS_FETCH, None, rep)])
        self.assertIn(f"- … and 5 more (at most {gitops.TAG_DIFFER_MAX} listed)", text)
        self.assertIn("none was missing here; 25 differ", text)
        self.assertIn("1 remote name(s) that are not plain tag names not fetched: a..b", text)
        for bad in ("a..b", "x:y", "-x", "a b", "a.lock", "a^{}", "a/.b"):
            self.assertTrue(gitops._BAD_TAG_RE.search(bad), bad)
        for good in ("v6.18.0", "backup/gld-2041-before-trailer-strip", "v1.0.0-rc+1", "release@1"):
            self.assertFalse(gitops._BAD_TAG_RE.search(good), good)


class CodeSearch(Stage2):
    """1.1.11 (rule-coverage #6 / #24, word_app #2117 / #1950): a reading role cannot search; a rule asks qa to grep
    a button's label, a review to check every use — the engine's `git grep` at HEAD reaches those roles."""
    world_kw = {"steps": with_qa(), "extra_files": {
        "lib/lang/ko.dart": "const retry = '다시 시도';\n",
        "lib/lang/en.dart": "const retry = 'Retry';\n",
        "data/words.json": '{"a": 1, ' + '"pad": "x", ' * 40 + '"showQuizType": true' + ', "z": 0' * 40 + '}\n'}}

    def test_the_reading_roles_get_git_grep_hits_of_the_issue_and_its_documents(self):
        rules = W.gh_rules()
        for r in rules["rules"]:
            if r["args"][:2] == ["issue", "view"]:
                r["json"]["body"] = 'Show the quiz type (`showQuizType`) next to the "다시 시도" button.'
        self.w.set_gh(rules)
        sess = W.FakeSession(self.w, {"qa": [{"write": {f"{SPECS}/manual-test-checklist.md": "- [ ] tap (AC #1)\n"}}]})
        ld = self.leader({"done-gate": [approve()]})
        self.assertEqual(self.run2(ld, session=sess), driver.EXIT_OK, self.w.out.getvalue())
        text = self.in_file("qa", 1, "code-search.md")
        self.assertIn("### `showQuizType` (from issue.md)", text)
        self.assertIn("$ git grep -n -I -F -e 'showQuizType' HEAD", text)
        hit = next(l for l in text.splitlines() if l.startswith("data/words.json" + ":1: "))
        self.assertIn('"showQuizType": true', hit)            # a one-line file: cut around the token
        self.assertLess(len(hit), 260)
        self.assertIn("### `다시 시도` (from issue.md)", text)
        self.assertIn("lib/lang/ko.dart:1: const retry = '다시 시도';", text)
        self.assertIn("$ git ls-tree --name-only HEAD src/", text)   # the developer changed src/app.py
        self.assertIn("src/app.py", text)
        for step in ("qa", "review"):                        # qa, a tester review
            self.assertIn("code-search.md", store.read_brief_or_none(self.w.paths(), step, 1)["in_files"])
        self.assertNotIn("code-search.md", store.read_brief_or_none(self.w.paths(), "implement", 1)["in_files"])
        call = [c for c in sess.calls if c["step"] == "qa"][0]
        self.assertIn("- `code-search.md` — `git grep` hits", call["instruction"])
        self.assertNotIn("code-search", self.w.wt_git("show", f"HEAD:{SPECS}/procedure.yaml"))


class CodeSearchText(unittest.TestCase):
    """1.1.11: history.code_search_md / search_tokens on their own."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        from tests.helpers.gitrepo import GitRepo
        self.repo = GitRepo.create(self._tmp.name, files={"a.py": "x = 'Retry'\n"}, with_remote=False)
        git_dir = os.path.join(os.path.realpath(self.repo.path), ".git")
        self.base = self.repo.git("rev-parse", "HEAD").strip()
        self.repo.write("docs/specs/7/analysis.md", "AC: the `Retry` label and the `Missing` one\n")
        self.repo.write("b.py", "y = 'Retry'\n")
        self.repo.commit("work")
        self.head = self.repo.git("rev-parse", "HEAD").strip()
        self.ctx = gitops.GitContext(git_dir, git_dir, self.repo.path, self.repo.path, self.base, None, None,
                                     base_env=self.repo.env)

    def tearDown(self):
        self._tmp.cleanup()

    def test_tokens_hits_outside_the_issue_folder_and_no_hit(self):
        from gxengine import history
        self.assertEqual(history.search_tokens([("issue.md", 'see `x_y` and "a label" and `-v`, `ab` 「確認する」'),
                                                ("analysis.md", "`x_y` again, `docs/specs/7/a.md`")],
                                               "docs/specs/7/"),
                         [("x_y", "issue.md"), ("a label", "issue.md"), ("確認する", "issue.md")])
        text = history.code_search_md(self.ctx, head_sha=self.head, issue={"body": ""}, issue_number=7)
        self.assertIn("### `Retry` (from analysis.md)", text)
        self.assertIn("a.py" + ":1: x = 'Retry'", text)
        self.assertIn("b.py" + ":1: y = 'Retry'", text)
        self.assertNotIn("docs/specs/7/analysis.md" + ":1", text)  # the Issue's own documents are no hit
        self.assertIn("### `Missing` (from analysis.md)", text)
        self.assertIn("HEAD\n(no hit)\n", text)
        self.assertIn("$ git ls-tree --name-only HEAD .\na.py\nb.py\ndocs\n", text)

    def test_a_broken_repository_is_written_down(self):
        from gxengine import history
        text = history.code_search_md(self.ctx, head_sha="0" * 40, issue={"body": "`Retry`"}, issue_number=7)
        self.assertIn("(not collected:", text)


class Reverify(Stage2):
    def test_v3_a_change_after_the_reviews_reruns_them_and_the_done_gate(self):
        # The push stops (remote diverged). A human commits a code change and answers rerun:
        # §4.4-3 resets test + review — and the done-gate, whose approval saw the old tree.
        self.w.repo.diverge_remote("gld/42", "other.txt", "x")
        runner = W.FakeRunner()
        ld = self.leader({"done-gate": [approve()]})
        self.assertEqual(self.run2(ld, runner=runner), driver.EXIT_NEEDS_HUMAN)
        st = self.w.state()
        self.assertEqual((st["stop"]["reason"], st["stop"]["step"]), ("remote-diverged", "pr"))
        self.w.repo.git("push", "-q", "origin", "--delete", "gld/42")
        self.w.repo.write("src/app.py", "x = 3\n", cwd=self.w.worktree)
        self.w.repo.commit("fix: by hand", cwd=self.w.worktree)
        rc = self.run2(ld, runner=runner, answer={"answer": "rerun"})
        self.assertEqual(rc, driver.EXIT_OK, self.w.out.getvalue())
        rv = [l["step"] for l in events(self.w.log(), "reverify")]
        for s in ("test", "review", "done-gate"):
            self.assertIn(s, rv)
        self.assertEqual(runner.calls.count("test"), 2)
        self.assertEqual([c["situation"] for c in ld.calls].count("done-gate"), 2)
        self.assertEqual(self.w.repo.remote_head("gld/42"), self.w.state()["last_head"])


class GatePosition(unittest.TestCase):
    """L24: a mandatory-rule gate goes right before the done-gate (§7, D19)."""

    def test_l24_gate_inserted_before_the_done_gate(self):
        cmds = list(W.config()["commands"])
        start = instructions.load_start_procedure(stage=2)
        p = procmod.attach_template(procmod.build_start(start, 42, cmds, stage=2), W.template(W.stage2_steps()),
                                    cmds, stage=2)
        from gxengine import store
        state = store.new_state(42, p.revision, p.step_ids, "a" * 40)
        cfg = W.config({"path_rules": [{"kind": "risk", "area": "auth", "gate": "security-review",
                                        "globs": ["src/**"]}]})
        from gxengine import repoconfig
        conf = repoconfig.RepoConfig.from_text(json.dumps(cfg))
        sup = rules.evaluate(p, state, conf, ["src/app.py"], 42, {"security"})
        self.assertFalse(sup.unfillable)
        new, _ = rules.apply(p, state, sup, commands=cmds, stage=2)
        ids = new.step_ids
        self.assertEqual(ids[-3:], ["security-review", "done-gate", "pr"])
        self.assertEqual([s["id"] for s in state["steps"]], ids)
        self.assertEqual(procmod.check(new, cmds, stage=2), [])
        # a stage-1 procedure (no done-gate): before create-pr, as in stage 1
        p1 = procmod.build(start, W.template(), 42, cmds)
        st1 = store.new_state(42, 1, p1.step_ids, "a" * 40)
        new1, _ = rules.apply(p1, st1, rules.evaluate(p1, st1, conf, ["src/app.py"], 42, {"security"}),
                              commands=cmds, stage=2)
        self.assertEqual(new1.step_ids[-2:], ["security-review", "pr"])
        self.assertEqual(codes.CheckKind.DONE_GATE.value, "done-gate")


if __name__ == "__main__":
    unittest.main()
