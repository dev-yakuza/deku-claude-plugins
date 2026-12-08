"""1.3.0 D1: the feed reads records an engine is writing (v130/d1-dashboard-design.md §6, test_feed_concurrent)."""

import json
import os
import tempfile
import unittest

from gxengine import feed


def ev(i):
    return json.dumps({"format": 1, "ts": f"2026-12-08T00:00:{i:02d}Z", "issue": 1, "who": "engine",
                       "event": "status", "step": "plan"}) + "\n"


class LogTail(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp())
        self.log = os.path.join(self.home, "records", "acme", "app", "1", "log.jsonl")
        os.makedirs(os.path.dirname(self.log))

    def write(self, text):
        with open(self.log, "w", encoding="utf-8") as f:
            f.write(text)

    def test_the_last_n_whole_lines(self):
        self.write("".join(ev(i) for i in range(40)))
        r = feed.Reader(self.home)
        got = r.log_tail(self.log, 30)
        self.assertEqual([l["ts"][-3:-1] for l in got], [f"{i:02d}" for i in range(10, 40)])
        self.assertEqual(r.problems, [])

    def test_an_unfinished_last_line_is_left_out_with_one_problem(self):
        self.write(ev(1) + ev(2) + '{"format": 1, "ts": "2026-12-08T00:0')
        r = feed.Reader(self.home)
        self.assertEqual([l["ts"] for l in r.log_tail(self.log, 30)], ["2026-12-08T00:00:01Z", "2026-12-08T00:00:02Z"])
        self.assertEqual(r.problems, [{"where": "$RECORDS/acme/app/1/log.jsonl", "code": "incomplete-line",
                                       "detail": "the last line has no newline yet (being written)"}])

    def test_a_bad_line_is_a_problem_and_the_others_stay(self):
        self.write(ev(1) + "not json\n" + ev(3))
        r = feed.Reader(self.home)
        self.assertEqual(len(r.log_tail(self.log, 30)), 2)
        self.assertEqual([p["code"] for p in r.problems], ["bad-line"])

    def test_a_tail_read_mid_file_drops_its_first_partial_line(self):
        big = "".join(ev(i % 60) for i in range(feed.LOG_TAIL // 80 + 500))
        self.write(big)
        r = feed.Reader(self.home)
        got = r.log_tail(self.log, 0)
        self.assertTrue(got)
        self.assertEqual(r.problems, [])

    def test_no_log_is_empty(self):
        r = feed.Reader(self.home)
        self.assertEqual(r.log_tail(self.log, 30), [])
        self.assertEqual(r.problems, [])


class Records(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp())
        self.root = os.path.join(self.home, "records", "acme", "app")

    def test_issue_folders_and_rolled_back_runs(self):
        for n in ("7", "12", "7.rolled-back-20261130T012644Z", "digest.jsonl.d", "base-green", "sprints", "07"):
            os.makedirs(os.path.join(self.root, n))
        os.symlink(os.path.join(self.root, "7"), os.path.join(self.root, "9"))
        got = [(os.path.basename(f), n, a) for f, n, a in feed.issue_folders(self.home, "acme/app")]
        self.assertEqual(got, [("7", 7, None), ("7.rolled-back-20261130T012644Z", 7, "20261130T012644Z"),
                               ("12", 12, None)])
        self.assertEqual(feed.repos(self.home), ["acme/app"])
        self.assertEqual(feed.repos(self.home, only={"other/x"}), [])

    def test_no_records_is_empty_and_nothing_is_created(self):
        home = os.path.join(self.home, "none")
        self.assertEqual(feed.repos(home), [])
        self.assertEqual(feed.issue_folders(home, "acme/app"), [])
        self.assertFalse(os.path.exists(home))

    def test_json_problems(self):
        os.makedirs(self.root)
        bad = os.path.join(self.root, "x.json")
        with open(bad, "w") as f:
            f.write("{nope")
        r = feed.Reader(self.home)
        self.assertIsNone(r.json(bad))
        self.assertIsNone(r.json(os.path.join(self.root, "absent.json")))
        self.assertIsNone(r.json(os.path.join(self.root, "absent.json"), missing_ok=False))
        self.assertEqual([(p["where"], p["code"]) for p in r.problems],
                         [("$RECORDS/acme/app/x.json", "not-json"), ("$RECORDS/acme/app/absent.json", "missing")])



class Snapshot(unittest.TestCase):
    """An Issue folder an engine just made, a state.json that does not read: a problem, the others as they are."""

    def setUp(self):
        from tests import feed_world as W
        self.W = W
        self.home = os.path.join(os.path.realpath(tempfile.mkdtemp()), "gld")
        W.build(self.home)

    def snapshot(self):
        import io
        from gxengine import cli
        out = io.StringIO()
        self.assertEqual(cli.main(["feed", "snapshot", "--now", self.W.NOW], environ=self.W.env(self.home), out=out), 0)
        return json.loads(out.getvalue())

    def test_a_folder_without_state_is_idle_with_a_problem(self):
        os.makedirs(os.path.join(self.home, "records", "acme", "app", "7"))
        doc = self.snapshot()
        seven = [i for i in doc["data"]["issues"] if i["issue"] == 7]
        self.assertEqual([(i["column"], i["step"], i["title"]) for i in seven], [("idle", None, None)])
        self.assertEqual(doc["problems"], [{"where": "$RECORDS/acme/app/7/state.json", "code": "no-state",
                                            "detail": "the Issue folder has no state.json yet"}])

    def test_a_broken_state_is_a_problem_and_the_others_stay(self):
        with open(os.path.join(self.home, "records", "acme", "app", "3", "state.json"), "w") as f:
            f.write('{"format": 1, "issue": 3, "rev')
        doc = self.snapshot()
        self.assertEqual([(p["where"], p["code"]) for p in doc["problems"]],
                         [("$RECORDS/acme/app/3/state.json", "state-unreadable")])
        cols = {i["issue"]: i["column"] for i in doc["data"]["issues"] if i["archived"] is None}
        self.assertEqual(cols, {1: "running", 2: "needs-human", 3: "idle", 4: "in-review", 5: "closed"})

    def test_a_log_line_being_written(self):
        with open(os.path.join(self.home, "records", "acme", "app", "1", "log.jsonl"), "a") as f:
            f.write('{"format": 1, "ts": "2026-12-08T10:0')
        doc = self.snapshot()
        self.assertEqual([(p["where"], p["code"]) for p in doc["problems"]],
                         [("$RECORDS/acme/app/1/log.jsonl", "incomplete-line")])
        self.assertEqual(doc["data"]["active"][0]["last_event"]["event"], "attempt-start")


if __name__ == "__main__":
    unittest.main()
