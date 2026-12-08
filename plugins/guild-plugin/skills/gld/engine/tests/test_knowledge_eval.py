"""1.3.0 K1-10: M0 (`engine.py knowledge eval`, no model) and the replay variant `knowledge` — the store as of a
session's start: no later Issue, not its own; the same bytes every time."""

import io
import json
import os
import tempfile
import unittest

from gxengine import cli, knowingest, replay_variants
from gxengine import knowledge as K
from gxengine.policy import knowledge as PK
from tests import knowledge_world as W


class Store(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.home = os.path.join(os.path.realpath(cls._tmp.name), "gld")
        W.build(cls.home)
        for n in (11, 12):
            knowingest.ingest_issue(cls.home, W.REPO, n, sync=K.empty_sync())
        items, edges = knowingest.fact_items(W.FACTS)
        K.record(cls.home, W.REPO, items, edges)
        cls.st = K.load(cls.home, W.REPO)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()


class AsOf(Store):
    def test_nothing_later_nothing_own_no_curated(self):
        items, edges = knowingest.as_of(self.st, "2026-12-02T00:00:00Z", issue=13)
        self.assertTrue(items)
        self.assertEqual({it["issue"] for it in items.values()}, {11})
        self.assertTrue(all(it["seen"]["first"] < "2026-12-02T00:00:00Z" for it in items.values()))
        self.assertTrue(all(it["state"] == "live" and it["trust"] != "curated" for it in items.values()))
        self.assertTrue(all(e["from"] in items or e["from"] == "issue:11" for e in edges))
        self.assertEqual(knowingest.as_of(self.st, "2026-12-09T00:00:00Z", issue=11)[0].keys() & {
            i for i, it in self.st.items.items() if it["issue"] == 11}, set())


class M0(Store):
    ROWS = [{"issue": 11, "started": "2026-12-01T09:00:00Z", "query": "cache key locale", "paths": ["src/cache.py"],
             "changed": ["src/cache.py", "src/locale.py"], "read_specs": [7]},
            {"issue": 12, "started": "2026-12-02T09:00:00Z", "query": "locale fallback cache", "paths": ["src/cache.py"],
             "changed": ["src/cache.py", "src/ui.py"], "read_specs": [11, 7, 12]}]

    def test_recall_specs_and_no_leak(self):
        res = knowingest.evaluate(self.st, self.ROWS)
        by = {r["issue"]: r for r in res["issues"]}
        self.assertEqual((by[11]["given"], by[11]["file_recall"]), (0, 0.0))          # nothing before #11
        self.assertEqual(by[12]["file_recall"], 0.5)                                  # src/cache.py from #11
        self.assertEqual((by[12]["specs_read"], by[12]["specs_hit"]), ([7, 11], [11]))
        self.assertEqual((res["file_recall"], res["specs_hit"], res["specs_reads"]), (0.25, 0.3333, 3))
        self.assertEqual(res["pass"], {"file_recall": False, "specs_hit": False})
        self.assertEqual(json.dumps(res, sort_keys=True),
                         json.dumps(knowingest.evaluate(self.st, list(reversed(self.ROWS))), sort_keys=True))

    def test_the_command(self):
        out = io.StringIO()
        rc = cli.main(["knowledge", "eval", "--repo", W.REPO, "--json"], environ={"GLD_ENGINE_HOME": self.home}, out=out)
        self.assertEqual(rc, 0, out.getvalue())
        res = json.loads(out.getvalue())
        self.assertTrue(res["deterministic"])
        self.assertEqual([r["issue"] for r in res["issues"]], [11, 12])


class Variant(Store):
    def brief(self, **kw):
        b = {"role": "tech-lead", "created_at": "2026-12-02T00:00:00Z", "result_kind": "work", "in_files": ["issue.md"],
             "instruction": "1. x\n2. y. " + PK.text("frame", False) + "\n3. z\n"}
        b.update(kw)
        return b

    def docs(self, name):
        return {"issue": "Cache key and locale", "analysis": "Change src/cache.py"}.get(name)

    def test_the_result_as_of_the_session_is_deterministic_and_leaks_nothing(self):
        one = knowingest.replay_result(self.home, W.REPO, 13, self.brief(), self.docs)
        two = knowingest.replay_result(self.home, W.REPO, 13, self.brief(), self.docs)
        self.assertEqual(json.dumps(one, sort_keys=True), json.dumps(two, sort_keys=True))
        self.assertTrue(one["items"])
        self.assertEqual({i["issue"] for i in one["items"]}, {11})                  # #12 came after, ⑥ has no time
        self.assertIsNone(knowingest.replay_result(self.home, W.REPO, 13, self.brief(result_kind="review"), self.docs))
        self.assertIsNone(knowingest.replay_result(self.home, W.REPO, 13, self.brief(role="designer"), self.docs))
        lead = knowingest.replay_result(self.home, W.REPO, 13, self.brief(), self.docs, situation="plan-gate")
        self.assertEqual({i["kind"] for i in lead["items"]}, {"decision"})

    def test_the_transform(self):
        with tempfile.TemporaryDirectory() as t:
            in_dir = os.path.join(t, "in")
            os.makedirs(in_dir)
            with self.assertRaises(replay_variants.VariantError):
                replay_variants.get("knowledge")(self.brief(), in_dir)
            res = knowingest.replay_result(self.home, W.REPO, 13, self.brief(), self.docs)
            with open(os.path.join(t, replay_variants.KNOWLEDGE_FILE), "w", encoding="utf-8") as f:
                json.dump(res, f)
            b, d = replay_variants.get("knowledge")(self.brief(), in_dir)
            self.assertEqual(d, in_dir)
            self.assertIn(PK.text("frame", True), b["instruction"])
            self.assertNotIn(PK.text("frame", False), b["instruction"])
            self.assertEqual(b["in_files"], ["issue.md", "knowledge.md"])
            with open(os.path.join(in_dir, "knowledge.md"), encoding="utf-8") as f:
                self.assertTrue(f.read().startswith("Knowledge the engine matched"))
            with self.assertRaises(replay_variants.VariantError):
                replay_variants.get("knowledge")(self.brief(instruction="no sentence"), in_dir)
            self.assertIn("knowledge", replay_variants.REBUILT)
            self.assertIn("knowledge", replay_variants.names())


if __name__ == "__main__":
    unittest.main()
