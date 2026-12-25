"""1.3.0 K1-5: the decay rules and `sync` (gxengine/knowingest.py decay / sync, knowledge.compact) on a temporary git
repository — one test per rule, rename following, a curated item never superseded or made stale."""

import json
import os
import subprocess
import tempfile
import unittest

from gxengine import knowingest as I
from gxengine import knowledge as K
from gxengine import knowsearch as S
from tests.helpers.gitrepo import NO_MAINTENANCE_ENV

REPO = "acme/widgets"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_AUTHOR_DATE": "2026-12-01T00:00:00Z",
           "GIT_COMMITTER_DATE": "2026-12-01T00:00:00Z", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           **NO_MAINTENANCE_ENV}
NOW = 1796731200.0            # 2026-12-08T12:00:00Z
DAY = 86400


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, env=dict(os.environ, **GIT_ENV), check=True,
                          capture_output=True, text=True).stdout.strip()


def write(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def mk(kind, text, *, issue, paths=(), trust="engine", first="2026-12-01T00:00:00Z", situation=None, detail=None,
       blob=None, state="pending", stype="discovery"):
    anchors = [dict({"path": p}, **({"blob": blob} if blob else {})) for p in paths]
    it = K.make_item(kind, text, issue=issue, source={"type": stype, "ref": f"{issue or 0}/x", "at": first},
                     anchors=anchors, trust=trust, at=first, situation=situation, detail=detail, state=state)
    return it


class Repo(unittest.TestCase):
    """main: src/{cache,locale,ui,keep}.py + docs/specs/11 (merged, squash-like) + issue 13's head commit merged;
    issue 12's head on a side branch; then src/ui.py deleted, src/locale.py renamed to src/i18n/locale.py, src/keep.py
    changed."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self._tmp.name, "gld")
        os.makedirs(os.path.join(self.home, "records", "acme", "widgets"))
        r = self.root = os.path.join(self._tmp.name, "repo")
        os.makedirs(r)
        git(r, "init", "-q", "-b", "main")
        for f in ("src/cache.py", "src/locale.py", "src/ui.py", "src/keep.py"):
            write(r, f, f"# {f}\n")
        git(r, "add", "-A")
        git(r, "commit", "-q", "-m", "one")
        self.keep_blob_old = git(r, "rev-parse", "HEAD:src/keep.py")
        git(r, "checkout", "-q", "-b", "side")
        write(r, "src/side.py", "x\n")
        git(r, "add", "-A")
        git(r, "commit", "-q", "-m", "issue 12 work")
        self.head12 = git(r, "rev-parse", "HEAD")
        git(r, "checkout", "-q", "main")
        write(r, "src/cache.py", "# issue 13\n")
        git(r, "add", "-A")
        git(r, "commit", "-q", "-m", "issue 13 work")
        self.head13 = git(r, "rev-parse", "HEAD")
        write(r, "docs/specs/11/analysis.md", "# Analysis\n")
        git(r, "rm", "-q", "src/ui.py")
        git(r, "mv", "src/locale.py", "src/i18n_locale.py")
        write(r, "src/keep.py", "# changed\n")
        git(r, "add", "-A")
        git(r, "commit", "-q", "-m", "later")
        sync = K.empty_sync()
        sync["issues"] = {"11": {"head": "1" * 40, "ended_at": "2026-12-01T00:00:00Z"},
                          "12": {"head": self.head12, "ended_at": "2026-12-02T00:00:00Z"},
                          "13": {"head": self.head13, "ended_at": "2026-12-03T00:00:00Z"}}
        with K.locked(self.home, REPO):
            K.write_sync(self.home, REPO, sync)

    def tearDown(self):
        self._tmp.cleanup()

    def put(self, *items, edges=()):
        K.record(self.home, REPO, items, edges)
        return items

    def run_sync(self, now=NOW):
        return I.sync(self.home, REPO, self.root, ref="main", now=now)

    def state(self, it):
        x = K.load(self.home, REPO).items[it["id"]]
        return x["state"], x.get("state_reason")


class Rules(Repo):
    def test_rule_1_merged_live_unmerged_pending_then_stale(self):
        a = mk("decision", "squash merged work", issue=11, stype="leader-answer", situation="plan-gate")
        b = mk("decision", "side branch work", issue=12, stype="leader-answer", situation="plan-gate")
        c = mk("decision", "merged by its head", issue=13, stype="leader-answer", situation="plan-gate")
        self.put(a, b, c)
        rep = self.run_sync()
        self.assertEqual(rep["merged"], [11, 13])
        self.assertEqual([self.state(x) for x in (a, b, c)],
                         [("live", "merged"), ("pending", None), ("live", "merged")])
        rep = self.run_sync(now=NOW + 61 * DAY)
        self.assertEqual(rep["unmerged"], [12])
        self.assertEqual(self.state(b), ("stale", "unmerged"))
        self.assertEqual(K.read_sync(self.home, REPO)["issues"]["13"]["merged"], True)

    def test_rule_2_anchor_gone_and_a_rename_followed(self):
        gone = mk("discovery", "the ui leaks", issue=13, paths=["src/ui.py"])
        moved = mk("discovery", "locale fallback", issue=13, paths=["src/locale.py"])
        curated = mk("fact", "ui facts", issue=None, paths=["src/ui.py"], trust="curated", state="live",
                     stype="knowledge-md")
        self.put(gone, moved, curated)
        rep = self.run_sync()
        self.assertEqual(self.state(gone), ("stale", "anchor-gone"))
        self.assertEqual(self.state(moved), ("live", "merged"))
        self.assertEqual(self.state(curated), ("live", None))
        self.assertEqual((rep["anchor_gone"], rep["renamed"], rep["curated_anchor_gone"]), (1, 1, [curated["id"]]))

    def test_rule_3_a_later_decision_supersedes_and_curated_never(self):
        old = mk("decision", "key by id", issue=11, paths=["src/cache.py", "src/keep.py"], situation="plan-gate",
                 stype="leader-answer", first="2026-12-01T00:00:00Z")
        new = mk("decision", "key by locale and id", issue=13, paths=["src/cache.py"], situation="plan-gate",
                 stype="leader-answer", first="2026-12-03T00:00:00Z")
        other = mk("decision", "done", issue=11, paths=["src/cache.py"], situation="done-gate",
                   stype="leader-answer")
        fact = mk("fact", "cache keys", issue=None, paths=["src/cache.py"], trust="curated", state="live",
                  stype="knowledge-md")
        self.put(old, new, other, fact)
        rep = self.run_sync()
        self.assertEqual(self.state(old), ("superseded", f"by {new['id']}"))
        self.assertEqual([self.state(x)[0] for x in (new, other, fact)], ["live", "live", "live"])
        self.assertEqual(rep["superseded"], 1)
        edges = [e for e in K.load(self.home, REPO).edges if e["type"] == "supersedes"]
        self.assertEqual([(e["from"], e["to"]) for e in edges], [(new["id"], old["id"])])

    def test_rule_4_resolved_by_a_merged_follow_up_or_a_later_change(self):
        by_followup = mk("discovery", "copying on eviction", issue=11, paths=["src/keep.py"], detail="debt/followup#13")
        by_change = mk("discovery", "cache key smell", issue=11, paths=["src/cache.py"], detail="debt")
        open_ = mk("discovery", "keep smell", issue=11, paths=["src/keep.py"], detail="debt/followup#12")
        again = mk("discovery", "cache key smell again", issue=13, paths=["src/cache.py"], detail="debt")
        self.put(by_followup, by_change, open_,
                 edges=[K.edge("touched", "issue:13", "file:src/cache.py")])
        self.run_sync()
        self.assertEqual(self.state(by_followup), ("resolved", "follow-up #13 merged"))
        self.assertEqual(self.state(by_change), ("resolved", "file changed by #13"))
        self.assertEqual(self.state(open_), ("live", "merged"))
        res = sorted((e["from"], e["to"]) for e in K.load(self.home, REPO).edges if e["type"] == "resolves")
        self.assertEqual(res, sorted([("issue:13", by_followup["id"]), ("issue:13", by_change["id"])]))
        # the same discovery again in the later Issue: not resolved by that change
        with tempfile.TemporaryDirectory():
            K.events(self.home, REPO, [{"ev": "state", "id": by_change["id"], "state": "live", "reason": "t", "at": "t"}])
            self.put(again)
            self.run_sync()
            self.assertEqual(self.state(by_change), ("live", "t"))

    def test_rule_5_a_human_overturns_the_leader(self):
        lead = mk("decision", "approve it", issue=13, situation="done-gate", detail="approve@done-gate",
                  stype="leader-answer", first="2026-12-03T00:00:00Z")
        human = mk("decision", "no: the locale part is missing", issue=13, situation="human-answer",
                   detail="rerun@done-gate", stype="human-answer", first="2026-12-03T01:00:00Z")
        same = mk("decision", "plan it", issue=13, situation="plan-gate", detail="plan@plan-gate",
                  stype="leader-answer")
        self.put(lead, human, same)
        rep = self.run_sync()
        self.assertEqual(self.state(lead), ("superseded", f"overturned by {human['id']}"))
        self.assertEqual([self.state(x)[0] for x in (human, same)], ["live", "live"])
        self.assertEqual(rep["overturned"], 1)

    def test_rule_6_an_anchor_blob_changed(self):
        it = mk("note", "keep is plain", issue=13, paths=["src/keep.py"], blob=self.keep_blob_old, stype="work-note")
        same = mk("note", "cache is plain", issue=13, paths=["src/cache.py"],
                  blob=git(self.root, "rev-parse", "main:src/cache.py"), stype="work-note")
        self.put(it, same)
        rep = self.run_sync()                            # pending → live (merged), then the blob compared
        self.assertEqual(self.state(it), ("changed", "anchor-changed"))
        self.assertEqual(self.state(same), ("live", "merged"))
        self.assertEqual(rep["changed"], 1)
        r = S.Index(K.load(self.home, REPO).items).search("plain")
        self.assertEqual({i["state"] for i in r["items"]}, {"changed", "live"})

    def test_rule_7_given_and_never_opened_weighs_half(self):
        a = mk("discovery", "retry backoff", issue=13, paths=["src/x1.py"], state="live")
        b = mk("discovery", "retry backoff", issue=13, paths=["src/x2.py"], state="live")
        self.put(a, b)
        K.events(self.home, REPO, [{"ev": "use", "id": a["id"], "given": 10, "cited": 0}])
        st = K.load(self.home, REPO)
        r = S.Index(st.items).search("retry backoff")
        s = {i["id"]: i["score"] for i in r["items"]}
        self.assertAlmostEqual(s[a["id"]] * 2, s[b["id"]], places=3)
        self.assertEqual(I.stats(st)["uses"]["unused"], 1)

    def test_rule_8_a_tombstone_stays(self):
        a = mk("decision", "squash merged work", issue=11, stype="leader-answer", situation="plan-gate")
        self.put(a)
        K.events(self.home, REPO, [{"ev": "forget", "id": a["id"], "reason": "wrong", "by": "human", "at": "t"}])
        self.run_sync()
        self.assertEqual(self.state(a), ("tombstoned", "wrong"))

    def test_rule_9_compact(self):
        a = mk("decision", "a", issue=11, stype="leader-answer", situation="plan-gate")
        b = mk("decision", "b", issue=13, stype="leader-answer", situation="plan-gate")
        self.put(a, b)
        K.events(self.home, REPO, [{"ev": "use", "id": a["id"], "given": 2, "cited": 1},
                                   {"ev": "forget", "id": b["id"], "reason": "x", "by": "h", "at": "t"}])
        K.record(self.home, REPO, [mk("decision", "a", issue=12, stype="leader-answer", situation="plan-gate")])
        before = K.load(self.home, REPO)
        self.assertFalse(K.compact(self.home, REPO)["compacted"])            # small: nothing
        rep = K.compact(self.home, REPO, force=True)
        self.assertEqual((rep["compacted"], rep["items"]), (True, 2))
        after = K.load(self.home, REPO)
        self.assertEqual(after.items, before.items)
        self.assertEqual(after.edges, before.edges)
        with open(os.path.join(K.store_dir(self.home, REPO), K.ITEMS_FILE), encoding="utf-8") as f:
            lines = [json.loads(x) for x in f]
        self.assertEqual([x["ev"] for x in lines], ["add", "add"])
        self.assertEqual(after.items[b["id"]]["state"], "tombstoned")
        old = K.COMPACT_BYTES
        try:
            K.COMPACT_BYTES = 10
            self.assertTrue(self.run_sync()["compact"]["compacted"])
        finally:
            K.COMPACT_BYTES = old

    def test_sync_reads_the_curated_knowledge_again_when_it_changes(self):
        write(self.root, ".claude/guild/knowledge/facts/a.md", "## One\nfirst `src/cache.py`\n\n## Two\nsecond\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "facts")
        rep = self.run_sync()
        self.assertEqual((rep["facts"]["changed"], rep["facts"]["added"]), (True, 2))
        self.assertEqual(self.run_sync()["facts"]["changed"], False)
        write(self.root, ".claude/guild/knowledge/facts/a.md", "## One\nfirst `src/cache.py`\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "facts 2")
        rep = self.run_sync()
        self.assertEqual((rep["facts"]["added"], rep["facts"]["stale"]), (0, 1))
        states = sorted((it["title"], it["state"]) for it in K.load(self.home, REPO).items.values())
        self.assertEqual(states, [("One", "live"), ("Two", "stale")])


if __name__ == "__main__":
    unittest.main()
