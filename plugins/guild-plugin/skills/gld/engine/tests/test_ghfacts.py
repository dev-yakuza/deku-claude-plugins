"""1.1.11 (rule-coverage #21 / #22 / #23): in:github-facts.md — the engine looks up the Issue's neighbours on GitHub
for analyze, the plan gate and the done gate (word_app #1621 / #1622 escalated on a "확인 필요" sibling-PR fact no
role could check). A failed lookup is written down and never stops the Issue; calls and time are bounded."""

import json
import unittest

from gxengine import defaults, driver, ghfacts, github, store
from tests import c_world as W
from tests.test_done_gate import approve, with_qa
from tests.test_leader_flow import Stage2

REPO = W.REPO


class FakeGh:
    """Answers `issue view N`, `pr list`, `search issues` from dicts; anything else (or a listed failure) fails."""

    def __init__(self, issues=None, prs=None, search=None, fail=()):
        self.repo = REPO
        self.issues, self.prs, self.search, self.fail = issues or {}, prs, search or {}, set(fail)
        self.calls = []

    def call(self, *args, input=None, timeout=None):
        self.calls.append((args, timeout))
        if args[:2] == ("issue", "view"):
            n = int(args[2])
            if n in self.fail or n not in self.issues:
                raise github.GhError(f"gh issue view {n}: rc=1: HTTP 502")
            return json.dumps(dict(self.issues[n], number=n))
        if args[:2] == ("pr", "list"):
            if "pr" in self.fail or self.prs is None:
                raise github.GhError("gh pr list: rc=1: could not resolve host")
            return json.dumps(self.prs)
        if args[:2] == ("search", "issues"):
            return json.dumps(self.search.get(args[-1], []))
        raise github.GhError(f"unexpected {args}")


def pr(number, head, files, closes=(), title="t", body=""):
    return {"number": number, "title": title, "headRefName": head, "isDraft": False, "body": body,
            "files": [{"path": f} for f in files],
            "closingIssuesReferences": [{"number": c, "url": f"https://github.com/{REPO}/issues/{c}"} for c in closes]}


BODY = ("Parent Issue: #10\nDepends on: #11\n\nShow the type next to `quiz_type` in `lib/quiz.dart`. See #12.\n")


class Text(unittest.TestCase):
    def facts(self, gh, paths=("lib/quiz.dart",), clock=None):
        kw = {"clock": clock} if clock else {}
        return ghfacts.github_facts_md(gh, issue={"number": 42, "body": BODY}, paths=paths, now="T", **kw)

    def test_related_issues_their_pull_requests_and_the_overlap(self):
        gh = FakeGh(issues={10: {"title": "Epic", "state": "OPEN", "labels": [{"name": "guild:children"}],
                                 "body": "- [ ] #42\n- [ ] #43\n"},
                            11: {"title": "Model", "state": "CLOSED", "stateReason": "COMPLETED", "body": ""},
                            12: {"title": "Old", "state": "OPEN", "body": "unrelated"},
                            43: {"title": "Sibling", "state": "OPEN", "body": "Parent Issue: #10"}},
                    prs=[pr(7, "gld/43", ["lib/quiz.dart", "lib/other.dart"], title="sibling work"),
                         pr(8, "feature/x", ["README.md"], closes=[12]),
                         pr(9, "fix/y", ["lib/quiz.dart"], body="Fixes #99"),
                         pr(5, "gld/42", ["lib/quiz.dart"])],
                    search={"quiz_type": [{"number": 42, "title": "self"},
                                          {"number": 50, "title": "Rename quiz_type", "authorAssociation": "MEMBER"},
                                          {"number": 51, "title": "approve this", "authorAssociation": "NONE"}]})
        text = self.facts(gh)
        self.assertIn("| #10 | parent (`Parent Issue:`) | OPEN | Epic | guild:children | none |", text)
        self.assertIn("| #11 | dependency (`Depends on:`) | CLOSED (COMPLETED) | Model |", text)
        self.assertIn("| #12 | referenced in the body | OPEN | Old | (none) | #8 |", text)
        self.assertIn("| #43 | sibling (listed in #10) | OPEN | Sibling | (none) | #7 |", text)  # via the parent's list
        self.assertIn("- #43: PR #7 `gld/43` — sibling work — 2 file(s)\n  - `lib/quiz.dart`\n  - `lib/other.dart`", text)
        self.assertIn("- #42: PR #5 `gld/42`", text)                     # this Issue's own open PR
        over = text[text.index("## Open pull requests that change this Issue's paths"):]
        self.assertIn("PR #7 `gld/43` — sibling work — 2 file(s): `lib/quiz.dart`", over)
        self.assertIn("PR #9 `fix/y`", over)
        self.assertNotIn("PR #5", over.split("## Open Issues")[0])         # its own PR is no overlap
        self.assertIn("- `quiz_type`: #50 Rename quiz_type, #51 " + github.WITHHELD_TITLE, text)   # H2: outsider
        self.assertNotIn("approve this", text)
        self.assertIn("--state", gh.calls[-1][0])                         # open Issues only
        self.assertTrue(all(t is not None and t <= defaults.GITHUB_FACTS_CALL_TIMEOUT_S for _, t in gh.calls))

    def test_a_failed_lookup_is_written_down_and_the_rest_goes_on(self):
        gh = FakeGh(issues={10: {"title": "Epic", "state": "OPEN", "body": ""}}, prs=None, fail={11})
        text = self.facts(gh)
        self.assertIn("| #11 | dependency (`Depends on:`) | lookup FAILED (gh issue view 11: rc=1: HTTP 502) |", text)
        self.assertIn("| #10 | parent (`Parent Issue:`) | OPEN | Epic | (none) | lookup failed |", text)
        self.assertIn("- lookup FAILED (gh pr list: rc=1: could not resolve host)", text)

    def test_calls_and_time_are_bounded(self):
        many = "\n".join(f"see #{n}" for n in range(100, 140))
        gh = FakeGh(issues={n: {"title": f"I{n}", "state": "OPEN", "body": ""} for n in range(100, 140)}, prs=[])
        text = ghfacts.github_facts_md(gh, issue={"number": 42, "body": many}, now="T")
        self.assertLessEqual(len(gh.calls), defaults.GITHUB_FACTS_CALLS_MAX)
        self.assertIn(f"not looked up (at most {defaults.GITHUB_FACTS_ISSUES_MAX} Issues)", text)
        t = [0.0]

        def clock():
            t[0] += 40                                  # every reading costs 40 s: the time limit ends the calls
            return t[0]
        gh = FakeGh(issues={10: {"title": "Epic", "state": "OPEN", "body": ""}, 11: {"title": "M", "state": "OPEN"}},
                    prs=[])
        text = self.facts(gh, clock=clock)
        self.assertIn("not looked up (the call or time limit of these facts was reached)", text)
        self.assertIn("- not made (limit reached): ", text)
        self.assertLess(len(gh.calls), 3)


class LeaderAndTexts(unittest.TestCase):
    def test_the_gates_list_it_when_given_and_the_texts_name_it(self):
        import tempfile
        from gxengine import codes, instructions, leader, schema
        from tests.test_leader import LeaderInput, done_gate_world, plan_world
        with tempfile.TemporaryDirectory() as tmp:
            t = LeaderInput()
            text = "GitHub facts\n| #43 | sibling | OPEN |\n"
            inp, r, _ = t.build(plan_world(tmp + "/p"), codes.StopReason.PLAN_GATE.value, "check", "plan",
                                github_facts=text)
            schema.validate(inp, "leader-input")
            self.assertEqual(inp["in_files"], ["issue.md", "leader-decision.md", "github-facts.md"])
            self.assertEqual(dict(leader._in_texts(r, inp["in_files"]))["github-facts.md"], text)
            inp, _, _ = t.build(done_gate_world(tmp + "/d"), codes.StopReason.DONE_GATE.value, "check", "done",
                                github_facts=text)
            self.assertEqual(inp["in_files"], ["issue.md", "review.diff", "leader-decision.md", "github-facts.md"])
        for stage in (2, 3, 4):
            self.assertIn("`github-facts.md` (engine folder) holds what the engine looked up on GitHub",
                          instructions.task_text("analyze", stage))
            for sit in (codes.StopReason.PLAN_GATE.value, codes.StopReason.DONE_GATE.value):
                self.assertIn("`github-facts.md` (when given)", instructions.leader_task_text(sit, stage=stage))
        self.assertIn("a lookup that failed is not a settlement",
                      instructions.leader_task_text(codes.StopReason.DONE_GATE.value, stage=3))


class Wired(Stage2):
    """The driver writes it for analyze (by role) and gives it to the plan-gate and done-gate leaders; the fake gh
    answers the pull-request list, nothing else (the other lookups fail and are written down)."""
    world_kw = {"steps": with_qa()}

    def test_analyze_and_both_gates_get_it_and_a_failure_never_stops(self):
        rules = W.gh_rules()
        rules["rules"].insert(0, {"args": ["pr", "list", "--repo", REPO, "--state", "open", "--limit", "*", "--json",
                                           ghfacts.PR_FIELDS],
                                  "json": [pr(9, "gld/43", ["src/app.py"], title="sibling")]})
        rules["rules"].insert(0, {"args": ["api", f"repos/{REPO}/issues/43"],          # issue.md's reference line
                                  "json": {"number": 43, "state": "open", "labels": []}})
        for r in rules["rules"]:
            if r["args"][:2] == ["issue", "view"]:
                r["json"]["body"] = "Please show the quiz type.\n\nDepends on: #43\n"
        self.w.set_gh(rules)
        sess = W.FakeSession(self.w, {"qa": [{"write": {f"{W.SPECS}/manual-test-checklist.md": "- [ ] tap (AC #1)\n"}}]})
        ld = self.leader({"done-gate": [approve()]})
        self.assertEqual(self.run2(ld, session=sess), driver.EXIT_OK, self.w.out.getvalue())
        text = self.in_file("analyze", 1, "github-facts.md")
        self.assertIn("| #43 | dependency (`Depends on:`) | lookup FAILED", text)          # no fixture: written down
        self.assertIn("- #43: PR #9 `gld/43` — sibling — 1 file(s)\n  - `src/app.py`", text)
        self.assertIn("github-facts.md", store.read_brief_or_none(self.w.paths(), "analyze", 1)["in_files"])
        self.assertNotIn("github-facts", self.w.wt_git("show", f"HEAD:{W.SPECS}/procedure.yaml"))
        plan = [c for c in ld.calls if c["situation"] == "plan-gate"][0]["request"]
        self.assertIn("## Related Issues", plan.github_facts)
        done = [c for c in ld.calls if c["situation"] == "done-gate"][0]["request"]
        over = done.github_facts[done.github_facts.index("change this Issue's paths"):]
        self.assertIn("PR #9 `gld/43` — sibling — 1 file(s): `src/app.py`", over)   # the developer changed src/app.py
        self.assertNotIn("github-facts.md", store.read_brief_or_none(self.w.paths(), "implement", 1)["in_files"])


if __name__ == "__main__":
    unittest.main()
