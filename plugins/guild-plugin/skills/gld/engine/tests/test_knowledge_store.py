"""1.3.0 K1-1: the knowledge store (gxengine/knowledge.py) — ids, events, folding, the lock, tolerant reads."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

from gxengine import knowledge as K
from gxengine import schema

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "acme/widgets"
SRC = {"type": "discovery", "ref": "12/runs/implement/1/result.json", "at": "2026-12-01T00:00:00Z"}


def item(text="the cache key misses the locale", issue=12, path="src/cache.py", kind="discovery", trust="role",
         at="2026-12-01T00:00:00Z", **kw):
    return K.make_item(kind, text, issue=issue, source=SRC, anchors=[{"path": path, "lines": "10-12"}] if path else [],
                       trust=trust, at=at, **kw)


class Home(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self._tmp.name, "gld")
        os.makedirs(self.home, mode=0o700)

    def tearDown(self):
        self._tmp.cleanup()

    def items_path(self):
        return os.path.join(K.store_dir(self.home, REPO), K.ITEMS_FILE)


class Ids(unittest.TestCase):
    def test_the_same_content_is_the_same_id(self):
        a = K.item_id("decision", "keep  the\n old API", "a/b.py")
        self.assertEqual(a, K.item_id("decision", "keep the old API ", "a/b.py"))
        self.assertRegex(a, r"\Ak:[0-9a-f]{16}\Z")
        self.assertNotEqual(a, K.item_id("discovery", "keep the old API", "a/b.py"))
        self.assertNotEqual(a, K.item_id("decision", "keep the old API", "a/c.py"))
        self.assertNotEqual(a, K.item_id("decision", "keep the old API"))

    def test_the_id_hashes_the_whole_text_not_the_cut(self):
        long1, long2 = "x" * 700, "x" * 699 + "y"
        a, b = item(long1), item(long2)
        self.assertNotEqual(a["id"], b["id"])
        self.assertTrue(a["truncated"])
        self.assertEqual(len(a["text"]), K.TEXT_MAX)
        self.assertTrue(a["text"].endswith("…"))

    def test_an_item_is_schema_valid_and_cut(self):
        it = item("first line\nsecond line", situation="plan-gate", detail="debt")
        schema.validate(it, "knowledge-item")
        self.assertEqual((it["title"], it["text"]), ("first line", "first line second line"))
        self.assertEqual(it["seen"], {"first": "2026-12-01T00:00:00Z", "last": "2026-12-01T00:00:00Z", "count": 1,
                                      "issues": [12]})
        self.assertEqual(item(issue=None, kind="fact", trust="curated")["seen"]["issues"], [])

    def test_bad_items_are_refused(self):
        for kw in ({"kind": "opinion"}, {"trust": "model"}, {"path": "/etc/passwd"}, {"path": "../up.py"},
                   {"path": "~/x"}):
            with self.subTest(kw=kw), self.assertRaises(K.KnowledgeError):
                item(**kw)
        with self.assertRaises(K.KnowledgeError):
            item(colour="red")
        with self.assertRaises(K.KnowledgeError):
            K.edge("likes", "issue:1", "issue:2")
        with self.assertRaises(K.KnowledgeError):
            K.edge("about", "k:" + "0" * 16, "file:/abs")


class Record(Home):
    def test_record_again_only_adds_a_sighting_once(self):
        a = item()
        self.assertEqual(K.record(self.home, REPO, [a], [K.edge("from_issue", a["id"], "issue:12")]),
                         {"added": 1, "seen": 0, "unchanged": 0, "edges": 1})
        size = os.path.getsize(self.items_path())
        self.assertEqual(K.record(self.home, REPO, [item()], [K.edge("from_issue", a["id"], "issue:12")]),
                         {"added": 0, "seen": 0, "unchanged": 1, "edges": 0})
        self.assertEqual(os.path.getsize(self.items_path()), size)      # nothing written
        later = item(issue=15, at="2026-12-05T00:00:00Z")
        self.assertEqual(later["id"], a["id"])
        self.assertEqual(K.record(self.home, REPO, [later])["seen"], 1)
        self.assertEqual(K.record(self.home, REPO, [later])["unchanged"], 1)
        st = K.load(self.home, REPO)
        self.assertEqual(list(st.items), [a["id"]])
        self.assertEqual(st.items[a["id"]]["seen"], {"first": "2026-12-01T00:00:00Z", "last": "2026-12-05T00:00:00Z",
                                                     "count": 2, "issues": [12, 15]})
        self.assertEqual(len(st.edges), 1)
        schema.validate(st.items[a["id"]], "knowledge-item")

    def test_one_batch_with_a_repeat(self):
        out = K.record(self.home, REPO, [item(), item(issue=13), item("other")])
        self.assertEqual(out, {"added": 2, "seen": 1, "unchanged": 0, "edges": 0})

    def test_events_fold(self):
        a, b = item(), item("second", path="src/b.py")
        K.record(self.home, REPO, [a, b])
        n = K.events(self.home, REPO, [
            {"ev": "state", "id": a["id"], "state": "live", "reason": "merged", "at": "t"},
            {"ev": "state", "id": a["id"], "state": "live", "reason": "merged", "at": "t"},    # no change: not written
            {"ev": "use", "id": a["id"], "given": 2, "cited": 1},
            {"ev": "annotate", "id": b["id"], "field": "hook", "value": "b in short", "by": "qwen4", "at": "t"},
            {"ev": "forget", "id": b["id"], "reason": "wrong", "by": "human", "at": "t"},
            {"ev": "state", "id": b["id"], "state": "live", "reason": "merged", "at": "t"},    # tombstoned stays
        ])
        self.assertEqual(n, 4)
        st = K.load(self.home, REPO)
        self.assertEqual((st.items[a["id"]]["state"], st.items[a["id"]]["uses"]), ("live", {"given": 2, "cited": 1}))
        self.assertEqual((st.items[b["id"]]["state"], st.items[b["id"]]["state_reason"]), ("tombstoned", "wrong"))
        self.assertEqual(st.items[b["id"]]["annotations"]["hook"]["provenance"], "llm")
        for it in st.items.values():
            schema.validate(it, "knowledge-item")
        with self.assertRaises(K.KnowledgeError):
            K.events(self.home, REPO, [{"ev": "use", "id": "k:" + "f" * 16, "given": 1}])
        with self.assertRaises(K.KnowledgeError):
            K.events(self.home, REPO, [{"ev": "add", "id": a["id"]}])

    def test_cochange_needs_two_issues(self):
        e = [K.edge("touched", "issue:1", "file:a.py"), K.edge("touched", "issue:1", "file:b.py"),
             K.edge("touched", "issue:2", "file:a.py"), K.edge("touched", "issue:2", "file:b.py"),
             K.edge("touched", "issue:2", "file:c.py")]
        K.record(self.home, REPO, [], e)
        self.assertEqual(K.load(self.home, REPO).cochange(), {("file:a.py", "file:b.py"): 2})


class TolerantRead(Home):
    def test_an_unfinished_last_line_and_a_broken_line(self):
        a = item()
        K.record(self.home, REPO, [a])
        with open(self.items_path(), "a", encoding="utf-8") as f:
            f.write("not json\n")
            f.write(json.dumps({"ev": "seen", "id": a["id"], "issue": 99})[:20])        # being written
        st = K.load(self.home, REPO)
        self.assertEqual(st.problems, {"broken": 1, "incomplete": 1})
        self.assertEqual(st.items[a["id"]]["seen"]["issues"], [12])
        self.assertEqual(K.record(self.home, REPO, [item("b", path="b.py")])["added"], 1)

    def test_reading_creates_nothing(self):
        home = os.path.join(self.home, "nothing-here")
        st = K.load(home, REPO)
        self.assertEqual((st.items, st.edges), ({}, []))
        self.assertEqual(K.read_sync(home, REPO), K.empty_sync())
        self.assertFalse(os.path.exists(home))
        self.assertFalse(K.exists(self.home, REPO))

    def test_a_link_is_refused(self):
        os.makedirs(os.path.dirname(K.store_dir(self.home, REPO)), mode=0o700)
        os.symlink(self._tmp.name, K.store_dir(self.home, REPO))
        with self.assertRaises(Exception):
            K.record(self.home, REPO, [item()])

    def test_sync_round_trip(self):
        s = K.empty_sync()
        s["base_sha"] = "a" * 40
        s["issues"]["12"] = {"key": "done@x"}
        with K.locked(self.home, REPO):
            K.write_sync(self.home, REPO, s)
        self.assertEqual(K.read_sync(self.home, REPO), s)
        with open(os.path.join(K.store_dir(self.home, REPO), K.SYNC_FILE), "w") as f:
            f.write("{broken")
        self.assertEqual(K.read_sync(self.home, REPO), K.empty_sync())


CHILD = r"""
import sys
sys.path.insert(0, sys.argv[1])
from gxengine import knowledge as K
home, who = sys.argv[2], sys.argv[3]
src = {"type": "discovery", "ref": "1/r.json", "at": None}
for i in range(40):
    its = [K.make_item("discovery", f"{who} {i} {j}", issue=1 + i, source=src, anchors=[{"path": f"{who}/{j}.py"}],
                       trust="role") for j in range(5)]
    K.record(home, "acme/widgets", its, [K.edge("touched", f"issue:{1 + i}", f"file:{who}/{i}.py")])
"""


class Concurrent(Home):
    def test_two_processes_append_together(self):
        procs = [subprocess.Popen([sys.executable, "-B", "-c", CHILD, ENGINE, self.home, who])
                 for who in ("left", "right")]
        for p in procs:
            self.assertEqual(p.wait(timeout=120), 0)
        st = K.load(self.home, REPO)
        self.assertEqual(st.problems, {"broken": 0, "incomplete": 0})
        self.assertEqual(len(st.items), 2 * 40 * 5)
        self.assertEqual(len(st.edges), 2 * 40)
        with open(self.items_path(), encoding="utf-8") as f:
            self.assertTrue(all(json.loads(line)["ev"] == "add" for line in f))


if __name__ == "__main__":
    unittest.main()
