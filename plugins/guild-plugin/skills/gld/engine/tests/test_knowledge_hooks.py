"""1.3.0 K1-6: the engine collects knowledge at an Issue's end, syncs at its start, and before records are removed —
never changing a result; records whose collection failed are kept."""

import inspect
import io
import os
import tempfile
import types
import unittest
from unittest import mock

from gxengine import driver, knowingest, knowledge as K, paths as pathsmod, retention, store
from tests import knowledge_world as W
from tests.test_retention import DAY, NOW, sprint_obj

T = 700


class Home(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(os.path.realpath(self._tmp.name), "gld")
        W.build(self.home)

    def tearDown(self):
        self._tmp.cleanup()

    def env(self, issue=11, ctx=None):
        p = pathsmod.EnginePaths(self.home, W.REPO, issue)
        return types.SimpleNamespace(paths=p, issue=issue, state=store.load_state(p), ctx=ctx, out=io.StringIO(),
                                     stage=3, config={})


class IssueEnd(Home):
    def test_a_finished_or_stopped_run_is_collected_once(self):
        for rc in (driver.EXIT_REFUSED, driver.EXIT_LOCKED, 130):
            driver._record_knowledge(self.env(), rc)
            self.assertFalse(K.exists(self.home, W.REPO), rc)
        env = self.env()
        driver._record_knowledge(env, driver.EXIT_OK)
        self.assertEqual(env.out.getvalue(), "")
        st = K.load(self.home, W.REPO)
        self.assertEqual(sorted({it["issue"] for it in st.items.values()}), [11])
        self.assertIn("11", K.read_sync(self.home, W.REPO)["issues"])
        size = os.path.getsize(os.path.join(K.store_dir(self.home, W.REPO), K.ITEMS_FILE))
        driver._record_knowledge(self.env(), driver.EXIT_NEEDS_LEADER)
        self.assertEqual(os.path.getsize(os.path.join(K.store_dir(self.home, W.REPO), K.ITEMS_FILE)), size)
        driver._record_knowledge(self.env(12), driver.EXIT_NEEDS_HUMAN)
        self.assertEqual(sorted(K.read_sync(self.home, W.REPO)["issues"]), ["11", "12"])

    def test_a_failure_is_one_engine_log_line(self):
        env = self.env()
        with mock.patch.object(knowingest, "ingest_issue", side_effect=RuntimeError("disk full")):
            self.assertIsNone(driver._record_knowledge(env, driver.EXIT_OK))
        self.assertEqual(env.out.getvalue(), "knowledge not recorded: RuntimeError: disk full\n")
        env = self.env()
        env.out = None                                   # even writing the line fails: still nothing raised
        with mock.patch.object(knowingest, "ingest_issue", side_effect=RuntimeError("x")):
            driver._record_knowledge(env, driver.EXIT_OK)

    def test_run_issue_collects_after_the_digest_in_its_finally(self):
        src = inspect.getsource(driver.run_issue)
        fin = src[src.rindex("finally:"):]
        self.assertLess(fin.index("_record_digest(env, rc)"), fin.index("_record_knowledge(env, rc)"))
        self.assertLess(src.index("_sync_knowledge(env)"), src.index("rc = _loop(env)"))


class EngineStart(Home):
    def test_no_store_no_sync_and_a_failure_is_one_line(self):
        env = self.env(ctx=types.SimpleNamespace(main_checkout="/nowhere"))
        with mock.patch.object(knowingest, "sync") as s:
            driver._sync_knowledge(env)
        s.assert_not_called()
        driver._record_knowledge(self.env(), driver.EXIT_OK)
        with mock.patch.object(knowingest, "sync", side_effect=RuntimeError("no git")) as s:
            driver._sync_knowledge(env)
        s.assert_called_once_with(self.home, W.REPO, "/nowhere")
        self.assertEqual(env.out.getvalue(), "knowledge not synced: RuntimeError: no git\n")


class BeforeRemoval(Home):
    def stale(self, issue):
        p = pathsmod.EnginePaths(self.home, W.REPO, issue)
        t = NOW - 200 * DAY
        for name in ("state.json", "log.jsonl", "engine.rc"):
            f = os.path.join(p.issue_dir, name)
            if os.path.exists(f):
                os.utime(f, (t, t))
        os.utime(p.issue_dir, (t, t))
        return p

    def test_remove_stale_collects_first(self):
        p = self.stale(11)
        rows = retention.remove_stale(self.home, [f"{W.REPO}#11"], now=NOW)
        self.assertEqual(rows[0]["action"], "removed")
        self.assertFalse(os.path.exists(p.issue_dir))
        self.assertEqual(sorted({it["issue"] for it in K.load(self.home, W.REPO).items.values()}), [11])
        self.assertTrue(os.path.isdir(K.store_dir(self.home, W.REPO)))         # the store is never removed

    def test_a_failed_collection_keeps_the_records(self):
        p = self.stale(11)
        with mock.patch.object(knowingest, "ingest_issue", side_effect=OSError("no space")):
            rows = retention.remove_stale(self.home, [f"{W.REPO}#11"], now=NOW)
        self.assertEqual(rows[0]["action"], "refused")
        self.assertIn("knowledge-ingest-failed", rows[0]["why"])
        self.assertTrue(os.path.isdir(p.issue_dir))

    def test_prune_members_collects_first_or_keeps(self):
        sp = pathsmod.SprintPaths(self.home, W.REPO, T)
        obj = sprint_obj([11, 12])
        obj["repo"] = W.REPO
        store.save_sprint(sp, obj)
        prs = {11: [{"number": 41, "state": "MERGED"}], 12: [{"number": 42, "state": "MERGED"}]}
        with mock.patch.object(knowingest, "ingest_issue", side_effect=lambda h, r, n, **kw: (
                (_ for _ in ()).throw(OSError("no space")) if n == 12 else ORIGINAL(h, r, n, **kw))):
            rows = {r["issue"]: r for r in retention.prune_members(self.home, W.REPO, T, lambda n, s: prs[n],
                                                                    apply=True)}
        self.assertEqual((rows[11]["action"], rows[12]["action"], rows[12]["why"]),
                         ("removed", "kept", "knowledge-ingest-failed"))
        self.assertFalse(os.path.exists(pathsmod.EnginePaths(self.home, W.REPO, 11).issue_dir))
        self.assertTrue(os.path.isdir(pathsmod.EnginePaths(self.home, W.REPO, 12).issue_dir))
        self.assertIn(11, {it["issue"] for it in K.load(self.home, W.REPO).items.values()})


ORIGINAL = knowingest.ingest_issue


if __name__ == "__main__":
    unittest.main()
