"""1.3.0 D1: feed v1 outputs of a synthetic engine home (tests/feed_world.py) against the goldens in tests/golden/feed/.

GLD_FEED_GOLDEN_UPDATE=1 writes the goldens instead of comparing (look at the diff before committing it). What
changes from run to run is normalised first: the engine's plugin version, the cursor, a running engine's pid and the
temporary folder (status only — the feed has no absolute path); a running engine's pid is 0; the
known switches (features.KNOWN, checked on its own) are [].
"""

import io
import json
import os
import re
import tempfile
import unittest

from gxengine import cli, codes, comments, feed, features, paths as pathsmod, schema as S
from tests import feed_world as W

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = os.path.join(HERE, "golden", "feed")
UPDATE = os.environ.get("GLD_FEED_GOLDEN_UPDATE") == "1"


def world():
    root = tempfile.mkdtemp()
    home = os.path.join(os.path.realpath(root), "gld")
    W.build(home)
    return root, home


def run(home, argv):
    out = io.StringIO()
    rc = cli.main(argv, environ=W.env(home), out=out)
    return rc, out.getvalue()


def normal(doc):
    doc = json.loads(json.dumps(doc))
    if doc.get("schema") == "gld-feed":
        doc["engine"]["plugin_version"] = "<version>"
        if doc.get("cursor") is not None:
            doc["cursor"] = "<cursor>"
        for a in (doc.get("data") or {}).get("active") or ():
            a["pid"] = 0                                   # this test process: changes every run
        eng = (doc.get("data") or {}).get("engine")
        if isinstance(eng, dict):                          # features.KNOWN (test_snapshot): a new switch is no diff
            eng["switches_known"] = []
    return doc


def tmp_free(text, root):
    for form in sorted({root, os.path.realpath(root)}, key=len, reverse=True):
        text = text.replace(form, "<tmp>")
    return text


class Golden(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.root, cls.home = world()

    def check(self, name, got):
        path = os.path.join(GOLDEN, name)
        if UPDATE:
            os.makedirs(GOLDEN, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(got if isinstance(got, str) else json.dumps(got, ensure_ascii=False, indent=1) + "\n")
            return
        with open(path, encoding="utf-8") as f:
            want = f.read()
        if isinstance(got, str):
            self.assertEqual(got, want)
        else:
            self.assertEqual(got, json.loads(want))

    def feed(self, *argv):
        rc, out = run(self.home, ["feed", *argv, "--now", W.NOW])
        self.assertEqual(rc, 0, out)
        doc = json.loads(out)
        S.validate(doc, "feed-v1-envelope")
        return doc

    def test_issue_of_every_column(self):
        for n, column in ((1, "running"), (2, "needs-human"), (3, "needs-leader"), (4, "in-review"), (5, "closed")):
            with self.subTest(issue=n):
                doc = self.feed("issue", "--repo", W.REPO, "--issue", str(n))
                S.validate(doc, "feed-v1-issue")
                self.assertEqual(doc["data"]["column"], column)
                self.check(f"issue-{n}.json", normal(doc))

    def test_issue_with_every_attempt(self):
        doc = self.feed("issue", "--repo", W.REPO, "--issue", "1", "--attempts", "all")
        S.validate(doc, "feed-v1-issue")
        impl = next(s for s in doc["data"]["steps"] if s["id"] == "implement")
        self.assertEqual([(a["attempt"], a["state"]) for a in impl["all"]], [(1, "failed"), (2, "running")])
        self.assertEqual(impl["latest"], impl["all"][-1])

    def test_snapshot(self):
        doc = self.feed("snapshot")
        S.validate(doc, "feed-v1-snapshot")
        d = doc["data"]
        self.assertEqual([(i["issue"], i["archived"], i["column"]) for i in d["issues"]],
                         [(6, "20261201T000000Z", "rolled-back"), (5, None, "closed"), (4, None, "in-review"),
                          (3, None, "needs-leader"), (2, None, "needs-human"), (1, None, "running")])
        self.assertEqual([(x["issue"], x["why"]) for x in d["review_inbox"]],
                         [(2, "needs-human"), (3, "needs-leader"), (4, "pr-open")])
        self.assertEqual([(a["issue"], a["step"], a["attempt"], a["role"]) for a in d["active"]],
                         [(1, "implement", 2, "developer")])
        self.assertEqual([k["name"] for k in d["engine"]["switches_known"]], list(features.KNOWN))
        self.check("snapshot.json", normal(doc))

    def test_snapshot_without_texts_of_one_repository_since_a_day(self):
        doc = self.feed("snapshot", "--repo", W.REPO, "--since", "2026-12-08", "--no-text")
        S.validate(doc, "feed-v1-snapshot")
        self.assertEqual(doc["data"]["since"], "2026-12-08")
        self.assertTrue(all(i["title"] is None for i in doc["data"]["issues"]))
        self.assertEqual(len(doc["data"]["issues"]), 6)
        old = self.feed("snapshot", "--since", "2027-01-01")["data"]["issues"]
        self.assertEqual([i["issue"] for i in old], [1])                 # a running Issue always

    def test_changed_since(self):
        root, home = world()
        rc, out = run(home, ["feed", "snapshot", "--now", W.NOW])
        cursor = json.loads(out)["cursor"]
        rc, out = run(home, ["feed", "snapshot", "--now", W.NOW, "--changed-since", cursor])
        doc = json.loads(out)
        S.validate(doc, "feed-v1-snapshot")
        self.assertEqual(doc["kind"], "snapshot-delta")
        self.assertEqual(([i["issue"] for i in doc["data"]["issues"]], doc["data"]["sprints"], doc["data"]["delta"]),
                         ([1], [], {"full": False, "removed": []}))            # only the running one
        st = os.path.join(home, "records", "acme", "app", "3", "state.json")
        os.utime(st, ns=(os.stat(st).st_mtime_ns + 10**9,) * 2)
        os.rename(os.path.join(home, "records", "acme", "app", "5"), os.path.join(home, "records", "acme", "app", "x5"))
        sj = os.path.join(home, "records", "acme", "app", "sprints", "9", "sprint.json")
        os.utime(sj, ns=(os.stat(sj).st_mtime_ns + 10**9,) * 2)
        doc = json.loads(run(home, ["feed", "snapshot", "--now", W.NOW, "--changed-since", cursor])[1])
        self.assertEqual([i["issue"] for i in doc["data"]["issues"]], [3, 1])
        self.assertEqual([s["tracker"] for s in doc["data"]["sprints"]], [9])
        self.assertEqual(doc["data"]["delta"], {"full": False, "removed": [{"repo": W.REPO, "issue": 5, "archived": None}]})
        for bad in ("garbage", "c1.AAAA"):
            doc = json.loads(run(home, ["feed", "snapshot", "--now", W.NOW, "--changed-since", bad])[1])
            self.assertEqual(doc["data"]["delta"], {"full": True, "removed": []})
            self.assertEqual(len(doc["data"]["issues"]), 5)
        other = world()[1]                                      # another home's cursor: everything
        doc = json.loads(run(other, ["feed", "snapshot", "--now", W.NOW, "--changed-since", cursor])[1])
        self.assertTrue(doc["data"]["delta"]["full"])

    def test_review(self):
        for n in (2, 4):
            with self.subTest(issue=n):
                doc = self.feed("review", "--repo", W.REPO, "--issue", str(n))
                S.validate(doc, "feed-v1-review")
                self.check(f"review-{n}.json", normal(doc))
        d = self.feed("review", "--repo", W.REPO, "--issue", "4")["data"]
        self.assertEqual((d["mutations"]["killed"], d["mutations"]["survived"], d["disclosure"]),
                         (2, 1, {"declared": 1, "undeclared": 1, "comments": None}))
        self.assertEqual([e["command"] for e in d["evidence"]], ["test"])

    def test_sprint(self):
        doc = self.feed("sprint", "--repo", W.REPO, "--tracker", "9")
        S.validate(doc, "feed-v1-sprint")
        self.assertEqual([(m["issue"], m["outcome"]) for m in doc["data"]["members"]],
                         [(4, "done"), (2, "stopped"), (3, None)])
        self.check("sprint-9.json", normal(doc))

    def test_status_output_is_unchanged(self):
        """`status` (text and --json) stays byte for byte what it was before the feed (D1 §1.1)."""
        for n in (2, 3, 4, 5):
            with self.subTest(issue=n):
                for argv, name in ((["status"], f"status-{n}.txt"), (["status", "--json"], f"status-{n}.json")):
                    rc, out = run(self.home, argv + ["--repo", W.REPO, "--issue", str(n)])
                    self.check(name, tmp_free(out, self.root))


class Refusals(unittest.TestCase):
    def setUp(self):
        self.root, self.home = world()

    def test_snapshot_of_a_repository_without_records(self):
        rc, out = run(self.home, ["feed", "snapshot", "--repo", "other/x"])
        self.assertEqual((rc, out), (feed.EXIT_REFUSED, "refused: no engine records of other/x\n"))
        rc, out = run(self.home, ["feed", "snapshot", "--since", "yesterday"])
        self.assertEqual(rc, feed.EXIT_REFUSED, out)

    def test_an_empty_home_is_an_empty_snapshot_and_stays_absent(self):
        home = os.path.join(self.root, "none")
        rc, out = run(home, ["feed", "snapshot", "--now", W.NOW])
        self.assertEqual(rc, 0, out)
        d = json.loads(out)["data"]
        self.assertEqual((d["repos"], d["issues"], d["sprints"]), ([], [], []))
        self.assertFalse(os.path.exists(home))

    def test_no_such_issue_or_bad_arguments(self):
        rc, out = run(self.home, ["feed", "issue", "--repo", W.REPO, "--issue", "77"])
        self.assertEqual((rc, out), (feed.EXIT_REFUSED, "refused: no engine records of acme/app#77\n"))
        self.assertEqual(run(self.home, ["feed", "issue", "--repo", W.REPO])[0], feed.EXIT_USAGE)
        self.assertEqual(run(self.home, ["feed", "issue", "--repo", W.REPO, "--issue", "1", "--now", "x"])[0],
                         feed.EXIT_USAGE)

    def test_no_such_sprint_or_review(self):
        rc, out = run(self.home, ["feed", "sprint", "--repo", W.REPO, "--tracker", "10"])
        self.assertEqual((rc, out), (feed.EXIT_REFUSED, "refused: no sprint acme/app#10 in the engine records\n"))
        self.assertEqual(run(self.home, ["feed", "review", "--repo", W.REPO, "--issue", "77"])[0], feed.EXIT_REFUSED)
        self.assertEqual(run(self.home, ["feed", "sprint", "--repo", W.REPO])[0], feed.EXIT_USAGE)

    def test_a_broken_sprint_json_is_a_problem(self):
        with open(os.path.join(self.home, "records", "acme", "app", "sprints", "9", "sprint.json"), "w") as f:
            f.write("{")
        rc, out = run(self.home, ["feed", "sprint", "--repo", W.REPO, "--tracker", "9"])
        doc = json.loads(out)
        self.assertEqual((rc, doc["data"]["sprint"], [p["code"] for p in doc["problems"]]),
                         (0, None, ["sprint-unreadable"]))

    def test_a_linked_issue_folder_is_refused(self):
        src = os.path.join(self.home, "records", "acme", "app", "4")
        os.symlink(src, os.path.join(self.home, "records", "acme", "app", "8"))
        rc, out = run(self.home, ["feed", "issue", "--repo", W.REPO, "--issue", "8"])
        self.assertEqual(rc, feed.EXIT_REFUSED, out)

    def test_home_argument(self):
        rc, out = run("/nonexistent", ["feed", "issue", "--repo", W.REPO, "--issue", "4", "--home", self.home])
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(out)["data"]["issue"], 4)

    def test_nothing_is_written(self):
        before = sorted(os.walk(self.home))
        stamp = {os.path.join(d, f): os.stat(os.path.join(d, f)).st_mtime_ns for d, _, fs in os.walk(self.home) for f in fs}
        run(self.home, ["feed", "issue", "--repo", W.REPO, "--issue", "4"])
        run(self.home, ["feed", "snapshot"])
        run(self.home, ["feed", "review", "--repo", W.REPO, "--issue", "4"])
        run(self.home, ["feed", "sprint", "--repo", W.REPO, "--tracker", "9"])
        self.assertEqual(sorted(os.walk(self.home)), before)
        self.assertEqual({p: os.stat(p).st_mtime_ns for p in stamp}, stamp)


class Overrides(unittest.TestCase):
    """1.4.0 P9: IssueDetail.overrides — state.overrides, null when the Issue started with the switch off."""

    def test_field(self):
        from gxengine import feed
        rec = {"switch": True, "commit": "c" * 40, "manifest_blob": "ab12cd34ef56" + "0" * 28, "applied": ["ov-1", "ov-2"],
               "skipped": [{"id": "ov-3", "reason": "unknown-target"}], "plugin_version": "1.4.0", "stale": ["ov-2"]}
        self.assertEqual(feed._overrides(rec), {"manifest_blob": rec["manifest_blob"], "applied": ["ov-1", "ov-2"],
                                                "stale": ["ov-2"],
                                                "skipped": [{"id": "ov-3", "reason": "unknown-target"}]})
        self.assertEqual(feed._overrides(dict(rec, stale=None))["stale"], [], "a record of before P9")
        self.assertIsNone(feed._overrides(None))


class MinorThree(unittest.TestCase):
    """1.5.0 (minor 3): Disclosure.comments, Evidence.outcome, RunFacts.source and human_runs — read from what the
    engine already records."""

    def setUp(self):
        self.root, self.home = world()
        self.at = os.path.join(self.home, "records", "acme", "app")

    def edit(self, *parts, change):
        path = os.path.join(self.at, *parts)
        with open(path, encoding="utf-8") as f:
            obj = json.load(f)
        change(obj)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f)

    def data(self, kind, *argv):
        rc, out = run(self.home, ["feed", kind, *argv, "--now", W.NOW])
        self.assertEqual(rc, 0, out)
        doc = json.loads(out)
        S.validate(doc, f"feed-v1-{kind}")
        return doc["data"]

    def of(self, kind, n=4):
        return self.data(kind, "--repo", W.REPO, "--issue", str(n))

    def digest(self, issue, at, **more):
        """One more issue line of `issue` — a copy of #4's."""
        path = pathsmod.digest_file(self.home, W.REPO)
        with open(path, encoding="utf-8") as f:
            line = next(l for l in map(json.loads, f) if l["issue"] == 4)
        line.update({"issue": issue, "at": at, "key": f"needs_human@{at}", **more})
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, sort_keys=True) + "\n")

    def test_disclosure_comments_are_counts_only(self):
        diff = ("diff --git a/src/a.ts b/src/a.ts\n--- a/src/a.ts\n+++ b/src/a.ts\n@@ -1,1 +1,5 @@\n const a = 1;\n"
                "+// see #4321\n+// TODO: tidy\n+// eslint-disable-next-line no-console\n+// const old = call(a);\n")
        row = comments.row(diff, lambda p: False, W.REPO)                      # the row the engine writes
        self.assertEqual(row["status"], "ok", row)
        disc = ("4", "runs", "implement", "1", "disclosure.json")
        self.edit(*disc, change=lambda d: d.update(comments=row))
        got = self.of("review")["disclosure"]["comments"]
        zero = dict.fromkeys(got["test"], 0)
        self.assertEqual(got, {"status": "ok", "test": zero, "prod": {
            "tracking_strong": 1, "tracking_weak": 0, "commented_out": 1, "suppressions": 1,
            "suppressions_without_reason": 0, "todo": 1, "todo_unlinked": 1}})
        self.assertNotIn("4321", json.dumps(self.of("review")))                # no line, no place
        self.edit(*disc, change=lambda d: d.update(comments={"kind": "comments", "status": "failed", "error": "E"}))
        self.assertEqual(self.of("review")["disclosure"]["comments"], {"status": "failed", "prod": None, "test": None})
        self.edit(*disc, change=lambda d: d.pop("comments"))
        self.assertIsNone(self.of("review")["disclosure"]["comments"])
        os.remove(os.path.join(self.at, *disc))
        self.assertIsNone(self.of("review")["disclosure"])

    def test_evidence_outcome(self):
        cf = codes.FailureCode.CHECK_FAILED.value
        for outcome, rc, timed_out, want in (
                ((cf, "evidence-env-failed"), 1, False, "evidence-env-failed"),
                ((cf, "evidence-not-collected"), 1, False, "evidence-not-collected"),
                ((cf, "repro-not-red"), 1, False, "repro-not-red"),
                ((cf, "run-dirty-tree"), 0, False, "run-dirty-tree"),              # the reason before the exit code
                ((cf, "run-nonzero"), 1, False, "red"), ((cf, "run-timeout"), None, True, "timed-out"),
                ((cf, "some free text"), 1, False, "red"), (("infra", "sandbox"), None, False, "infra"),
                ((None, None), 0, False, "green"), ((None, None), 2, False, "red"),
                ((None, None), None, True, "timed-out"), ((None, None), None, False, None)):
            with self.subTest(outcome=outcome, rc=rc, timed_out=timed_out):
                def change(f):
                    f["outcome"].update(code=outcome[0], detail=outcome[1])
                    f["run"].update(exit_code=rc, timed_out=timed_out)
                self.edit("4", "runs", "test", "1", "facts.json", change=change)
                self.assertEqual([e["outcome"] for e in self.of("review")["evidence"]], [want])
        os.remove(os.path.join(self.at, "4", "runs", "test", "1", "facts.json"))
        self.assertEqual([e["outcome"] for e in self.of("review")["evidence"]], [None])

    def test_run_source(self):
        def source():
            return next(s for s in self.of("issue")["steps"] if s["id"] == "test")["latest"]["run"]["source"]
        self.assertEqual(source(), "engine")                                    # the facts do not say
        human = {"request": "r1", "machine": "MACHINE-NAME"}
        self.edit("4", "runs", "test", "1", "facts.json", change=lambda f: f["run"].update(source="human", human=human))
        self.assertEqual(source(), "human")
        self.assertNotIn("MACHINE-NAME", json.dumps(self.of("issue")))          # who and where stay in the records

    def test_human_runs(self):
        def snap(*argv):
            d = self.data("snapshot", *argv)
            return d["engine"]["digest"][W.REPO]["issues"]["human_runs"], {
                (i["issue"], i["archived"]): i["human_runs"] for i in d["issues"]}
        total, per = snap()
        self.assertEqual((total, set(per.values())), (0, {None}))
        self.digest(4, "2026-12-08T13:10:00Z", human_runs=1)
        self.digest(4, "2026-12-08T13:20:00Z", human_runs=2)                    # the whole log's count: not added up
        self.digest(2, "2026-12-08T13:30:00Z", human_runs=0)
        self.digest(3, "2026-12-07T01:00:00Z", human_runs=5)                    # an earlier run of #3
        self.digest(6, "2026-11-30T00:00:00Z", human_runs=7)                    # an archived folder's Issue
        total, per = snap()
        self.assertEqual(total, 2 + 0 + 5 + 7)
        self.assertEqual(per, {(1, None): None, (2, None): 0, (3, None): None, (4, None): 2, (5, None): None,
                               (6, "20261201T000000Z"): None})
        self.assertEqual((self.of("issue")["human_runs"], self.of("issue", 5)["human_runs"]), (2, None))

    def test_a_digest_line_after_the_state_is_a_change(self):
        snapshot = feed.Snapshot(self.home, W.env(self.home))
        doc, _ = snapshot.build(W.NOW_EPOCH)
        self.digest(4, "2026-12-08T13:20:00Z", human_runs=1)
        doc, details = snapshot.build(W.NOW_EPOCH, doc["cursor"])                # the watcher's own cache
        self.assertEqual([(i["issue"], i["human_runs"]) for i in doc["data"]["issues"]], [(4, 1), (1, None)])
        self.assertTrue(details[f"{W.REPO}#4"]["changed"])


if __name__ == "__main__":
    unittest.main()
