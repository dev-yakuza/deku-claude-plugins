"""1.4.1 know ② (design/guild/24-redesign/v141/know-design.md §2): features.knowledge-usage — a session given knowledge
names what it used (`knowledge_used`), the engine logs it (knowledge-used), counts given / used per item, shows them
(`engine.py knowledge usage`) and evolve sees ⑥ facts long given and never used (knowledge-unused)."""

import io
import json
import os
import tempfile
import types
import unittest
from unittest import mock

from gxengine import codes, driver, evolvesig, features, knowingest, knowsearch, results, schema, store
from gxengine import knowledge as K
from gxengine.policy import knowledge as PK
from tests import knowledge_world as W

WT = "/work/tree-13"


def fact(title, n=0):
    return K.make_item("fact", f"- **Fact**: {title} {n}", title=title,
                       source={"type": "knowledge-md", "ref": f".claude/guild/knowledge/facts/a.md#{title}", "at": None},
                       trust="curated", state="live")


class Schema(unittest.TestCase):
    def test_off_is_the_schema_of_before_and_on_adds_the_property(self):
        for kind in ("work", "review"):
            before = results.result_schema(kind, 3, ["implement"])
            self.assertNotIn(results.KNOWLEDGE_USED_PROPERTY, before["properties"])
            self.assertEqual(results.result_schema(kind, 3, ["implement"], knowledge_used=False), before)
            on = results.result_schema(kind, 3, ["implement"], knowledge_used=True)
            self.assertEqual(on["properties"].pop(results.KNOWLEDGE_USED_PROPERTY), results.KNOWLEDGE_USED_SCHEMA)
            self.assertEqual(on, before)
        with self.assertRaises(ValueError):
            results.result_schema("work", 2, knowledge_used=True)

    def test_a_result_naming_knowledge_is_valid_only_with_the_property(self):
        res = {"status": "done", "blocked_by": None, "summary": "s", "discoveries": [], "requests": [],
               "knowledge_used": [{"id": "k:" + "a" * 16, "how": "ran build_runner first"}]}
        base = {k: v for k, v in res.items() if k != "knowledge_used"}
        on = results.validate_result(res, "work", 3, ["implement"], knowledge_used=True)
        self.assertEqual(on, results.validate_result(base, "work", 3, ["implement"]))
        self.assertTrue(any("knowledge_used" in e for e in results.validate_result(res, "work", 3, ["implement"])))
        bad = dict(res, knowledge_used=[{"id": "k:nothex", "how": "x"}])
        self.assertTrue(results.validate_result(bad, "work", 3, ["implement"], knowledge_used=True))

    def test_the_log_event_and_the_switch(self):
        self.assertEqual(codes.LogEvent.KNOWLEDGE_USED.value, "knowledge-used")
        self.assertIn("knowledge-used", schema.load_schema("log-line")["properties"]["event"]["enum"])
        spec = features.KNOWN["knowledge-usage"]
        self.assertEqual((spec["default"], spec["built"], spec["requires"]), (False, True, ("knowledge",)))
        self.assertEqual(list(features.KNOWN)[list(features.KNOWN).index("knowledge-triggers") + 1], "knowledge-usage")

    def test_judge_role_passes_it_on(self):
        self.assertIn("knowledge_used", results.judge_role.__code__.co_varnames)
        names = driver._run_role.__code__.co_names
        self.assertIn("_knowledge_given", names)
        self.assertIn("_log_knowledge_used", names)


class Driver(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(os.path.realpath(self._tmp.name), "gld")
        from gxengine import paths as pathsmod
        self.paths = pathsmod.EnginePaths(self.home, W.REPO, 13)
        os.makedirs(self.paths.attempt_dir("implement", 2), exist_ok=True)

    def tearDown(self):
        self._tmp.cleanup()

    def env(self, switches=("knowledge", "knowledge-usage")):
        logged = []
        return types.SimpleNamespace(stage=3, config={"features": {s: True for s in switches}}, paths=self.paths,
                                     issue=13, out=io.StringIO(),
                                     log=lambda event, **kw: logged.append((event, kw)), logged=logged)

    def step(self, kind=codes.StepKind.ROLE.value):
        return types.SimpleNamespace(kind=kind, id="implement", name="developer", is_review=False, role_class="work")

    def write(self, name, ids):
        with open(self.paths.attempt_file("implement", 2, name), "w", encoding="utf-8") as fh:
            json.dump({"items": [{"id": i} for i in ids]}, fh)

    def test_given_ids_need_the_switch_and_a_record(self):
        env = self.env()
        self.assertEqual(driver._knowledge_given(env, self.step(), 2), [])
        self.write(driver.KNOWLEDGE_RECORD, ["k:" + "1" * 16, "k:" + "2" * 16])
        self.write(driver.KNOWLEDGE_TRIGGERS_RECORD, ["k:" + "2" * 16, "k:" + "3" * 16])
        self.assertEqual(driver._knowledge_given(env, self.step(), 2), ["k:" + c * 16 for c in "123"])
        for off in (self.env(switches=("knowledge",)), self.env(switches=("knowledge-usage",))):
            self.assertEqual(driver._knowledge_given(off, self.step(), 2), [])
            self.assertIsNone(driver._knowledge_used_hint(off))
        self.assertEqual(driver._knowledge_given(env, self.step(kind=codes.StepKind.RUN.value), 2), [])
        self.assertEqual(driver._knowledge_used_hint(env), PK.USED_HINT)

    def test_the_log_line(self):
        env = self.env()
        given = ["k:" + "1" * 16, "k:" + "2" * 16]
        driver._log_knowledge_used(env, self.step(), 2, given, {"status": "done"})
        driver._log_knowledge_used(env, self.step(), 2, given, {"knowledge_used": []})
        self.assertEqual(env.logged, [])
        driver._log_knowledge_used(env, self.step(), 2, given, {"knowledge_used": [
            {"id": "k:" + "2" * 16, "how": "x"}, {"id": "k:" + "9" * 16, "how": "y"}, {"id": "k:" + "2" * 16, "how": "x"}]})
        self.assertEqual(env.logged, [("knowledge-used", {"step": "implement", "attempt": 2, "data": {
            "ids": ["k:" + "2" * 16], "unknown": ["k:" + "9" * 16], "given": 2,
            "how": {"k:" + "2" * 16: "x", "k:" + "9" * 16: "y"}}})])

    def test_the_brief_ends_with_the_hint_only_when_asked(self):
        res = {"items": [{"id": "k:" + "1" * 16, "kind": "fact", "title": "t", "text": "x", "anchors": [],
                          "issue": None, "trust": "curated", "state": "live", "score": 1, "tokens": 1}],
               "omitted": [], "omitted_more": 0, "budget": 10, "used_tokens": 1, "candidates_seen": 1}
        self.assertEqual(knowsearch.brief_md(res), knowsearch.brief_md(res, used_hint=None))
        self.assertTrue(knowsearch.brief_md(res, used_hint="HINT").endswith("\n\nHINT\n"))
        self.assertNotIn("HINT", knowsearch.brief_md(dict(res, items=[]), used_hint="HINT"))


class Counting(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(os.path.realpath(self._tmp.name), "gld")
        W.build(self.home)
        for n in (11, 12):
            knowingest.ingest_issue(self.home, W.REPO, n, sync=K.empty_sync())
        self.res = knowingest.index_of(K.load(self.home, W.REPO)).search("cache key locale", paths=["src/cache.py"],
                                                                         budget=300)
        self.paths = W._state(self.home, 13, W.HEAD12, "2026-12-03T12:00:00Z", git={"work_tree": WT})
        W._attempt(self.paths, "design", 1, role="tech-lead", result={"status": "done"})
        with open(self.paths.attempt_file("design", 1, "knowledge.json"), "w", encoding="utf-8") as f:
            json.dump(self.res, f)
        self.ids = [it["id"] for it in self.res["items"]]

    def tearDown(self):
        self._tmp.cleanup()

    def test_the_log_line_is_counted_as_used_with_the_switch(self):
        self.assertGreaterEqual(len(self.ids), 2)
        store.append_log(self.paths, "knowledge-used", step="design", attempt=1,
                         data={"ids": [self.ids[0]], "unknown": [], "given": len(self.ids), "how": {}})
        _, uses = knowingest.issue_uses(self.paths, store.load_state(self.paths))
        self.assertEqual(uses[0][3], [self.ids[0]])
        before = K.load(self.home, W.REPO).items
        sync = K.empty_sync()
        knowingest.count_uses(self.home, W.REPO, uses, sync, usage=True)
        items = K.load(self.home, W.REPO).items
        self.assertEqual({k: items[self.ids[0]]["uses"][k] for k in ("given", "used", "since_used", "last_used",
                                                                      "last_given")},
                         {"given": before[self.ids[0]]["uses"]["given"] + 1, "used": 1, "since_used": 0,
                          "last_used": 13, "last_given": 13})
        self.assertEqual((items[self.ids[1]]["uses"]["used"], items[self.ids[1]]["uses"]["since_used"]), (0, 1))
        for it in items.values():
            schema.validate(it, "knowledge-item")

    def test_off_the_events_of_before(self):
        _, uses = knowingest.issue_uses(self.paths, store.load_state(self.paths))
        self.assertIsNone(uses[0][3])
        knowingest.count_uses(self.home, W.REPO, uses, K.empty_sync())
        for it in K.load(self.home, W.REPO).items.values():
            self.assertEqual(set(it["uses"]), {"given", "cited"})
        self.assertEqual(knowingest.count_uses(self.home, W.REPO, [("x/y/1", [self.ids[0]], [])], K.empty_sync()), 1)


class Usage(unittest.TestCase):
    def store(self):
        items = {}
        for n, (given, used) in enumerate(((12, 0), (12, 3), (4, 0), (0, 0))):
            it = fact(f"f{n}", n)
            it["uses"]["given"] = given
            items[it["id"]] = it
            if n < 3:
                K._used(it["uses"], {"given": 0, "used": used, "issue": 5})
                it["uses"]["since_used"] = given if not used else 2
                it["uses"]["last_given"] = 5
        old = fact("before the switch")
        old["uses"]["given"] = 30
        items[old["id"]] = old
        return K.Store(items, [], {"broken": 0, "incomplete": 0}), items

    def test_rows_and_candidates(self):
        st, items = self.store()
        res = knowingest.usage(st)
        self.assertEqual(res["counted"], 3)
        self.assertEqual([r["title"] for r in res["items"]], ["f0", "before the switch", "f1", "f2"])
        self.assertEqual([r["candidate"] for r in res["items"]], [True, False, False, False])
        self.assertIsNone(res["items"][1]["used"], "counted before the switch: no used, never a candidate")
        self.assertEqual([r["title"] for r in knowingest.usage(st, unused_only=True)["items"]], ["f0"])
        self.assertEqual([r["title"] for r in knowingest.usage(st, min_given=4, unused_only=True)["items"]],
                         ["f0", "f2"])
        text = knowingest.usage_text(res)
        self.assertIn("* " + res["items"][0]["id"], text)
        for it in items.values():
            it["state"] = "tombstoned"
        self.assertFalse(any(r["candidate"] for r in knowingest.usage(st)["items"]))

    def test_the_cli(self):
        from gxengine import cli
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(os.path.realpath(tmp), "gld")
            W.build(home)
            st, items = self.store()
            K.record(home, W.REPO, list(items.values()))
            out = io.StringIO()
            rc = cli.main(["knowledge", "usage", "--repo", W.REPO, "--home", home, "--json"], environ={}, out=out)
            self.assertEqual(rc, 0)
            got = json.loads(out.getvalue())
            self.assertEqual(got["format"], knowingest.USAGE_FORMAT)
            self.assertEqual([r["candidate"] for r in got["items"]][:1], [True])
            out = io.StringIO()
            self.assertEqual(cli.main(["knowledge", "usage", "--repo", W.REPO, "--home", home, "--min-given", "0"],
                                      environ={}, out=out), 4)
            self.assertIn("refused: --min-given", out.getvalue())

    def test_evolve_signals_knowledge_unused(self):
        st, items = self.store()
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(os.path.realpath(tmp), "gld")
            with mock.patch.object(K, "load", return_value=st):
                off, _ = evolvesig.knowledge_signals(home, W.REPO)
                on, src = evolvesig.knowledge_signals(home, W.REPO, unused=True)
        self.assertEqual([s for s in off if s["kind"] == evolvesig.KNOWLEDGE_UNUSED], [])
        got = [s for s in on if s["kind"] == evolvesig.KNOWLEDGE_UNUSED]
        f0 = next(i for i, it in items.items() if it["title"] == "f0")
        self.assertEqual([s["id"] for s in got], [f"knowledge:{f0}:unused:5"])
        self.assertTrue(got[0]["id"].startswith(tuple(evolvesig.SIGNAL_SOURCE_PREFIXES[evolvesig.KNOWLEDGE_SOURCE])))
        self.assertEqual((got[0]["count"], got[0]["used"]), (12, 0))
        self.assertIn("USAGE_SWITCH", evolvesig.collect.__code__.co_names)
        self.assertEqual(evolvesig.USAGE_SWITCH, PK.USAGE_SWITCH)


if __name__ == "__main__":
    unittest.main()
