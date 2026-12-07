"""1.2.0 M10b: the fake GitHub of an evaluation run (gxengine/evalgh.py) — driven through the engine's own GitHub
layer (github.Gh resolving `gh` on PATH, as the engine does), so the shapes it answers are the shapes the engine
reads; every write stays in the state file, nothing reaches GitHub."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from gxengine import evalgh, github
from tests.helpers.gitrepo import GitRepo

PLUGIN_ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
REPO = "acme/app"


class _RefGh:
    """Just enough of github.Gh for build_issue_md's referenced-Issue lookups."""
    repo = REPO

    def path(self, *parts):
        return "repos/" + REPO + "/" + "/".join(str(p) for p in parts)

    def api(self, method, path):
        n = int(path.rsplit("/", 1)[1])
        if n == 7:
            return {"number": 7, "state": "closed", "state_reason": "completed", "labels": [{"name": "type:bug"}]}
        if n == 8:
            return {"number": 8, "state": "open", "labels": [], "pull_request": {"url": "x"}}
        raise github.GhError("nope", (), 1, "HTTP 404: Not Found")


ISSUE = {"number": 42, "title": "Show the quiz type", "labels": ["type:feature", "size:s"], "state": "OPEN",
         "body": "Please show it.\n\nSee #7, #8 and #9.\n\nBody\n----\nnot a heading of the snapshot",
         "comments": [{"id": 501, "author": "member", "authorAssociation": "MEMBER", "body": "iOS only.",
                       "createdAt": "2026-11-23T02:00:00Z"},
                      {"id": 502, "author": "stranger", "authorAssociation": "NONE", "body": "+1",
                       "createdAt": "2026-11-23T03:00:00Z"}]}


def snapshot():
    return github.build_issue_md(_RefGh(), ISSUE, engine_comment_ids=(), stage=4)


class Snapshot(unittest.TestCase):
    def test_parse_gives_back_what_build_issue_md_wrote(self):
        s = evalgh.parse_snapshot(snapshot())
        self.assertEqual((s["number"], s["title"], s["labels"], s["state"]),
                         (42, "Show the quiz type", ["type:feature", "size:s"], "OPEN"))
        self.assertEqual(s["body"], ISSUE["body"])
        self.assertEqual(s["comments"], [{"id": 501, "author": "member", "association": "MEMBER",
                                          "created_at": "2026-11-23T02:00:00Z", "body": "iOS only."}])
        self.assertEqual(s["referenced"], {
            7: {"found": True, "kind": "issue", "state": "CLOSED", "state_reason": "COMPLETED", "labels": ["type:bug"]},
            8: {"found": True, "kind": "pull request", "state": "OPEN", "state_reason": None, "labels": []},
            9: {"found": False}})

    def test_not_an_issue_md(self):
        with self.assertRaises(ValueError):
            evalgh.parse_snapshot("hello\n")


class ThroughTheEngineGithubLayer(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gx-evalgh-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        r = GitRepo.create(self.tmp, name="app", files={"README.md": "app\n", ".claude/guild/fitness.json": "{}\n"})
        self.origin = os.path.join(self.tmp, "origin.git")
        subprocess.run(["git", "clone", "-q", "--bare", r.path, self.origin], check=True, env=r.env)
        self.head = subprocess.run(["git", "-C", self.origin, "rev-parse", "refs/heads/main"], capture_output=True,
                                   text=True, check=True).stdout.strip()
        self.state = os.path.join(self.tmp, "gh")
        evalgh.install(os.path.join(self.tmp, "bin"), self.state,
                       evalgh.new_state(REPO, "main", self.origin, snapshot(), created_at="2026-11-20T00:00:00Z"))
        env = {"PATH": os.path.join(self.tmp, "bin") + os.pathsep + "/usr/bin:/bin", "HOME": self.tmp}
        self.gh = github.Gh(REPO, env=env, plugin_root=PLUGIN_ROOT)

    def kinds(self):
        return [(c["argv"][:4], c["kind"]) for c in evalgh.calls(self.state)]

    def test_the_bin_is_the_fake(self):
        self.assertEqual(self.gh.bin, os.path.join(self.tmp, "bin", "gh"))
        with open(self.gh.bin, encoding="utf-8") as f:
            self.assertIn("evalgh.py", f.read())

    def test_reads(self):
        it = github.read_issue(self.gh, 42)
        self.assertEqual((it["title"], it["body"], it["labels"], it["state"]),
                         ("Show the quiz type", ISSUE["body"], ["type:feature", "size:s"], "OPEN"))
        self.assertEqual([(c["id"], c["authorAssociation"]) for c in it["comments"]], [(501, "MEMBER")])
        # issue.md built again from the fake = the snapshot (the engine reads the Issue as it was)
        self.assertEqual(github.build_issue_md(self.gh, it, engine_comment_ids=(), stage=4), snapshot())
        self.assertIs(github.repo_is_private(self.gh), True)
        self.assertEqual(json.loads(self.gh.call("repo", "view", REPO, "--json", "defaultBranchRef")),
                         {"defaultBranchRef": {"name": "main"}})
        self.assertEqual(github.issue_state(self.gh, 7), "CLOSED")
        self.assertIsNone(github.issue_state(self.gh, 9))
        self.assertEqual(github.default_branch_file(self.gh, ".claude/guild/fitness.json"), "{}\n")
        self.assertIsNone(github.default_branch_file(self.gh, "nope.txt"))
        self.assertEqual(github.branch_head(self.gh, "gld/42"), None)
        self.assertEqual(github.open_closing_map(self.gh), {})
        with self.assertRaises(github.GhError):
            github.read_issue(self.gh, 43)
        self.assertTrue(all(k == evalgh.READ for _, k in self.kinds()), self.kinds())

    def test_writes_stay_in_the_state(self):
        cid = github.upsert_summary(self.gh, 42, None, "**Guild** summary")
        self.assertEqual(github.upsert_summary(self.gh, 42, cid, "**Guild** summary 2"), cid)
        github.set_stage_label(self.gh, 42, "implement", stage_ids=("analyze", "implement"))
        self.assertIn("guild:implement", github.read_issue(self.gh, 42)["labels"])
        github.remove_label(self.gh, 42, "guild:implement")
        pr = github.create_pr(self.gh, "gld/42", "main", "feat: quiz type", "Body.", closes=42)
        self.assertGreaterEqual(pr["number"], evalgh.FIRST_NUMBER)
        self.assertTrue(pr["url"].startswith("https://github.invalid/"))
        self.assertEqual(github.create_pr(self.gh, "gld/42", "main", "x", "y", closes=42), pr)      # once
        self.assertEqual(github.open_prs(self.gh, "gld/42"), [pr["number"]])
        self.assertEqual(github.open_closing_map(self.gh), {42: [{"number": pr["number"], "head": "gld/42",
                                                                  "via": "reference"}]})
        github.update_pr(self.gh, pr["number"], "New body.", closes=42)
        self.assertEqual(github.pr_state(self.gh, pr["number"]), "open")
        self.assertEqual(github.pr_body(self.gh, pr["number"]), ("open", "New body.\n\nCloses #42\n"))
        n = github.create_followup(self.gh, "Old debt", "Body", ["guild:followup"], "<!-- guild:followup:k -->")
        self.assertTrue(n["created"])
        self.assertEqual(github.find_followup(self.gh, "<!-- guild:followup:k -->"), n["number"])
        github.close_issue(self.gh, 42, sorted(github.codes.GH_CLOSE_REASON)[0])
        st = evalgh.load(self.state)
        self.assertEqual([c["body"] for c in st["comments"] if c["issue"] == 42][-1:],
                         [c["body"] for c in st["comments"] if c["id"] == cid])
        self.assertIn("Closes #42", st["pulls"][str(pr["number"])]["body"])
        self.assertEqual(st["issues"]["42"]["state"], "CLOSED")
        kinds = {k for _, k in self.kinds()}
        self.assertEqual(kinds - {evalgh.READ, evalgh.WRITE}, set(), self.kinds())
        # the bare origin was only read
        self.assertEqual(subprocess.run(["git", "-C", self.origin, "for-each-ref", "--format=%(refname)"],
                                        capture_output=True, text=True).stdout.split(), ["refs/heads/main"])

    def test_what_nothing_answers_is_marked(self):
        with self.assertRaises(github.GhError) as e:
            self.gh.call("api", "graphql", "-f", "query=x")
        self.assertIn("404", str(e.exception) + e.exception.stderr)
        with self.assertRaises(github.GhError):
            self.gh.api("GET", "repos/acme/app/commits/abc")
        self.assertEqual(self.gh.call("api", "-X", "PUT", "repos/acme/app/pulls/1/merge", "--input", "-",
                                      input="{}"), "{}\n")
        self.assertEqual([k for _, k in self.kinds()],
                         [evalgh.UNSUPPORTED, evalgh.UNSUPPORTED, evalgh.UNSUPPORTED_WRITE])


if __name__ == "__main__":
    unittest.main()
