"""1.3.0 K1-8: what the sessions were given and opened — the digest line's `knowledge` (features.knowledge on only),
cited from the stream's Read / Grep / Glob paths, the store's `use` events once per session."""

import io
import json
import os
import tempfile
import types
import unittest
from unittest import mock

from gxengine import digest, driver, knowingest, knowsearch, schema, store
from gxengine import knowledge as K
from gxengine import paths as pathsmod
from tests import knowledge_world as W

WT = "/work/tree-13"


def tool(name, **inp):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t", "name": name, "input": inp}]}}


class Uses(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(os.path.realpath(self._tmp.name), "gld")
        W.build(self.home)
        for n in (11, 12):
            knowingest.ingest_issue(self.home, W.REPO, n, sync=K.empty_sync())
        self.st = K.load(self.home, W.REPO)
        self.res = knowingest.index_of(self.st).search("cache key locale", paths=["src/cache.py"], budget=300)
        p = W._state(self.home, 13, W.HEAD12, "2026-12-03T12:00:00Z", git={"work_tree": WT})
        self.paths = p
        W._attempt(p, "design", 1, role="tech-lead", result={"status": "done"})
        with open(p.attempt_file("design", 1, "knowledge.json"), "w", encoding="utf-8") as f:
            json.dump(self.res, f)
        lines = [tool("Read", file_path=f"{WT}/src/cache.py"), tool("Grep", path=f"{WT}/docs/specs/7", pattern="x"),
                 tool("Read", file_path="/elsewhere/src/ui.py"), tool("Glob", path="src", pattern="*.py"),
                 tool("Bash", command="cat src/ui.py"), {"type": "user"}]
        with open(p.attempt_file("design", 1, "stream.jsonl"), "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(x) for x in lines) + "\n")

    def tearDown(self):
        self._tmp.cleanup()

    def test_stream_paths_are_relative_reads_and_searches(self):
        self.assertEqual(knowingest.stream_paths(self.paths, "design", 1, WT), ["src/cache.py", "docs/specs/7", "src"])

    def test_cited_and_missed(self):
        total, uses = knowingest.issue_uses(self.paths, store.load_state(self.paths))
        given = self.res["items"]
        self.assertEqual(total["sessions"], 1)
        self.assertEqual(total["given_items"], len(given))
        self.assertEqual(total["given_tokens"], self.res["used_tokens"])
        self.assertEqual(total["omitted"], len(self.res["omitted"]) + self.res["omitted_more"])
        want = knowsearch.cited(given, ["src/cache.py", "docs/specs/7", "src"])
        self.assertEqual((total["cited"], uses[0][2]), (len(want), want))
        self.assertEqual(total["cited"], sum(1 for it in given if any(a["path"].startswith("src/")
                                                                      for a in it["anchors"])))   # below src/
        self.assertEqual(total["missed"], 1)                    # docs/specs/7 read, no given item came from #7
        self.assertEqual(knowsearch.cited([{"id": "k:1", "anchors": [{"path": "a/b.py"}]}], ["a"]), ["k:1"])
        self.assertEqual(knowsearch.cited([{"id": "k:1", "anchors": [{"path": "ab.py"}]}], ["a"]), [])

    def test_uses_are_counted_once(self):
        _, uses = knowingest.issue_uses(self.paths, store.load_state(self.paths))
        sync = K.empty_sync()
        n = knowingest.count_uses(self.home, W.REPO, uses, sync)
        self.assertEqual(n, len(self.res["items"]))
        self.assertEqual(knowingest.count_uses(self.home, W.REPO, uses, sync), 0)
        st = K.load(self.home, W.REPO)
        for it in self.res["items"]:
            self.assertEqual(st.items[it["id"]]["uses"]["given"], 1)
        self.assertEqual(sync["uses"], ["13/design/1"])

    def test_the_digest_line(self):
        state = store.load_state(self.paths)
        state["steps"] = [dict(s, status="done") for s in state["steps"]]
        off = digest.issue_line(self.paths, state, now=0)
        self.assertNotIn("knowledge", off)
        total, _ = knowingest.issue_uses(self.paths, state)
        on = digest.issue_line(self.paths, state, now=0, knowledge=total)
        schema.validate(on, "digest-line")
        self.assertEqual({k: v for k, v in on.items() if k != "knowledge"}, off)
        self.assertEqual(on["knowledge"], total)

    def test_the_driver_asks_only_with_the_switch(self):
        env = types.SimpleNamespace(stage=3, config={}, paths=self.paths, state=store.load_state(self.paths))
        self.assertIsNone(driver._knowledge_uses(env))
        env.config = {"features": {"knowledge": True}}
        self.assertEqual(driver._knowledge_uses(env)["sessions"], 1)
        with mock.patch.object(knowingest, "issue_uses", side_effect=OSError("x")):
            self.assertIsNone(driver._knowledge_uses(env))


if __name__ == "__main__":
    unittest.main()
