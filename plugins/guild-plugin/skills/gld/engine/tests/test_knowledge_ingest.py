"""1.3.0 K1-3: knowledge collection (gxengine/knowingest.py) on the synthetic world tests/knowledge_world.py."""

import json
import os
import tempfile
import unittest

from gxengine import knowingest as I
from gxengine import knowledge as K
from gxengine import paths as pathsmod, schema
from tests import knowledge_world as W

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = os.path.join(HERE, "golden", "knowledge", "ingest.json")


def collect(home):
    out = {}
    for n in (11, 12, 13):
        items, edges, info = I.issue_items(pathsmod.EnginePaths(home, W.REPO, n))
        out[str(n)] = {"items": items, "edges": edges, "info": info}
    items, edges = I.specs_items(11, W.ANALYSIS, "Issue 11: see #7", at="2026-12-01T12:00:00Z")
    out["specs-11"] = {"items": items, "edges": edges}
    items, edges = I.specs_items(5, W.SDD_ANALYSIS)
    out["specs-5"] = {"items": items, "edges": edges}
    items, edges = I.fact_items(W.FACTS)
    out["facts"] = {"items": items, "edges": edges}
    return out


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=1) + "\n"


class World(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.home = os.path.join(cls._tmp.name, "gld")
        W.build(cls.home)
        cls.out = collect(cls.home)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_golden(self):
        got = dumps(self.out)
        if os.environ.get("GLD_UPDATE_GOLDEN"):
            os.makedirs(os.path.dirname(GOLDEN), exist_ok=True)
            with open(GOLDEN, "w", encoding="utf-8") as f:
                f.write(got)
        with open(GOLDEN, encoding="utf-8") as f:
            self.assertEqual(got, f.read())

    def test_every_item_and_edge_is_valid_and_path_free(self):
        text = dumps(self.out)
        for part in self.out.values():
            for it in part["items"]:
                schema.validate(it, "knowledge-item")
            for e in part["edges"]:
                schema.validate(e, "knowledge-edge")
        for bad in (self.home, os.path.realpath(self.home), "/Users/", "/home/", "/x/", W.SECRET):
            self.assertNotIn(bad, text)
        self.assertIn("[REDACTED:", text)
        self.assertIn("~/.config/widgets/env", text)

    def test_what_issue_11_gives(self):
        o = self.out["11"]
        kinds = sorted(it["kind"] for it in o["items"])
        self.assertEqual(kinds, ["decision", "decision", "discovery", "finding", "followup", "note"])
        by = {it["kind"]: it for it in o["items"]}
        self.assertEqual((by["discovery"]["trust"], by["discovery"]["detail"]), ("engine", "debt/followup#30"))
        self.assertEqual(by["discovery"]["anchors"], [{"path": "src/cache.py", "lines": "40-52"}])
        self.assertEqual(by["finding"]["detail"], "major/fixed")
        self.assertEqual(by["note"]["anchors"], [{"path": "src/cache.py", "lines": "12-18", "blob": W.BLOB}])
        self.assertEqual(by["followup"]["title"], "Stop copying the cache map on eviction")
        plan = [it for it in o["items"] if it.get("situation") == "plan-gate"][0]
        self.assertEqual(plan["anchors"], [{"path": "src/cache.py"}, {"path": "src/locale.py"}])
        self.assertEqual(plan["source"], {"type": "leader-answer", "ref": "11/leader-decision.md",
                                          "at": "2026-12-01T10:00:00Z"})
        types = sorted({(e["type"], e["to"]) for e in o["edges"] if e["type"] in ("touched", "refers", "followup_of",
                                                                                    "pr_of")} |
                       {(e["type"], e["from"]) for e in o["edges"] if e["type"] in ("pr_of", "followup_of")})
        self.assertIn(("touched", "file:src/cache.py"), types)
        self.assertNotIn(("touched", "file:docs/specs/11/skeleton.md"), types)
        self.assertIn(("refers", "issue:7"), types)
        self.assertIn(("refers", "issue:9"), types)
        self.assertNotIn(("refers", "issue:11"), types)
        self.assertIn(("pr_of", "pr:41"), types)
        self.assertIn(("followup_of", "issue:30"), types)
        self.assertEqual(o["info"]["head"], W.HEAD11)

    def test_what_issue_12_and_13_give(self):
        o = self.out["12"]
        self.assertEqual(sorted(it["kind"] for it in o["items"]), ["decision", "discovery"])
        dec = [it for it in o["items"] if it["kind"] == "decision"][0]
        self.assertEqual((dec["source"]["type"], dec["situation"]), ("human-answer", "human-answer"))
        self.assertEqual(self.out["13"], {"items": [], "edges": [], "info": None})

    def test_specs_and_sdd_era_documents(self):
        self.assertEqual([it["text"] for it in self.out["specs-11"]["items"]],
                         ["AC #1: The cache key carries the locale (en-GB and en-US differ).",
                          "AC #2: A missing locale falls back to the default, as #7 decided."])
        self.assertEqual([e["to"] for e in self.out["specs-11"]["edges"] if e["type"] == "refers"], ["issue:7"])
        self.assertEqual([it["detail"] for it in self.out["specs-5"]["items"]], ["AC #1", "AC #2"])

    def test_facts_one_per_section_and_index_line(self):
        items = self.out["facts"]["items"]
        self.assertEqual([it["title"] for it in items],
                         ["Keys", "Eviction", "cache keys and their locale part"])
        self.assertTrue(all((it["trust"], it["state"], it["issue"]) == ("curated", "live", None) for it in items))
        self.assertEqual(items[1]["anchors"], [{"path": "src/cache.py"}, {"path": "docs/specs/11/analysis.md"}])
        self.assertEqual(items[2]["anchors"], [{"path": "src/cache.py"}])          # the glob is not an anchor
        self.assertIn("## not a heading (code)", items[0]["text"])
        self.assertEqual(items[0]["source"]["ref"], ".claude/guild/knowledge/facts/cache.md#Keys")

    def test_the_same_bytes_give_the_same_result_and_a_second_record_adds_nothing(self):
        self.assertEqual(dumps(collect(self.home)), dumps(self.out))
        with tempfile.TemporaryDirectory() as t:
            home = os.path.join(t, "gld")
            os.makedirs(home)
            for part in self.out.values():
                K.record(home, W.REPO, part["items"], part["edges"])
            size = os.path.getsize(os.path.join(K.store_dir(home, W.REPO), K.ITEMS_FILE))
            for part in collect(self.home).values():
                out = K.record(home, W.REPO, part["items"], part["edges"])
                self.assertEqual((out["added"], out["seen"], out["edges"]), (0, 0, 0))
            self.assertEqual(os.path.getsize(os.path.join(K.store_dir(home, W.REPO), K.ITEMS_FILE)), size)

    def test_a_mass_change_has_no_touched_edges(self):
        with tempfile.TemporaryDirectory() as t:
            home = os.path.join(t, "gld")
            p = W._state(home, 20, W.HEAD11, "2026-12-03T00:00:00Z")
            W._attempt(p, "implement", 1, result={"status": "done"},
                       changed=[f"gen/f{i}.txt" for i in range(I.TOUCHED_MAX + 1)])
            _, edges, _ = I.issue_items(p)
            self.assertFalse([e for e in edges if e["type"] == "touched"])


if __name__ == "__main__":
    unittest.main()
