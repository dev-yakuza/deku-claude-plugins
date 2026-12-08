"""1.3.0 K1-2: knowledge search (gxengine/knowsearch.py) — tokens, scores, ties, the budget, the omitted list."""

import json
import time
import unittest

from gxengine import knowledge as K
from gxengine import knowsearch as S
from gxengine import schema

SRC = {"type": "discovery", "ref": "1/runs/x/1/result.json", "at": None}


def mk(text, *, kind="discovery", trust="engine", path="src/a.py", issue=1, state="live", given=0, cited=0):
    it = K.make_item(kind, text, issue=issue, source=SRC, anchors=[{"path": path}] if path else [], trust=trust)
    it["state"] = state
    it["uses"] = {"given": given, "cited": cited}
    return it


def index(*items, edges=(), cochange=None):
    return S.Index({it["id"]: it for it in items}, edges, cochange)


class Tokens(unittest.TestCase):
    def test_identifiers_paths_and_hangul(self):
        self.assertEqual(S.tokenize("parseHTTPResponse"), ["parsehttpresponse", "parse", "http", "response"])
        self.assertEqual(S.tokenize("cache_key"), ["cache_key", "cache", "key"])
        self.assertEqual(S.tokenize("lib/features/quizCard.dart"),
                         ["lib", "features", "quizcard", "quiz", "card", "dart"])
        self.assertEqual(S.tokenize("캐시 키가"), ["캐시", "키가"])
        self.assertEqual(S.tokenize("로케일을"), ["로케", "케일", "일을"])
        self.assertEqual(S.tokenize("값"), ["값"])
        self.assertEqual(S.tokenize("the cache of a key"), ["cache", "key"])

    def test_a_korean_query_finds_a_korean_text_by_its_2_grams(self):
        hit, other = mk("로케일 캐시 키가 빠졌다", path="a.py"), mk("unrelated words", path="b.py")
        r = index(hit, other).search("캐시 로케일")
        self.assertEqual([i["id"] for i in r["items"]], [hit["id"]])

    def test_camel_case_finds_its_parts(self):
        hit = mk("QuizCardWidget leaks its controller", path="lib/quiz.dart")
        r = index(hit, mk("nothing", path="x.py")).search("quiz card controller")
        self.assertEqual(r["items"][0]["id"], hit["id"])

    def test_estimate(self):
        self.assertEqual(S.estimate_tokens("abc"), 1)
        self.assertEqual(S.estimate_tokens("abcd"), 2)
        self.assertEqual(S.estimate_tokens("가"), 1)          # 3 bytes
        self.assertEqual(S.estimate_tokens(""), 0)


class Scores(unittest.TestCase):
    def test_trust_and_state_weights(self):
        cur = mk("token refresh race", trust="curated", path="a.py", kind="fact", issue=None)
        eng = mk("token refresh race", trust="engine", path="b.py")
        role = mk("token refresh race", trust="role", path="c.py")
        pend = mk("token refresh race", trust="engine", path="d.py", state="pending")
        chg = mk("token refresh race", trust="engine", path="e.py", state="changed")
        r = index(cur, eng, role, pend, chg).search("token refresh")
        self.assertEqual([i["id"] for i in r["items"]], [cur["id"], eng["id"], pend["id"], role["id"], chg["id"]])

    def test_a_tie_goes_by_id(self):
        a, b, c = (mk("same words here", path=p) for p in ("p1.py", "p2.py", "p3.py"))
        r = index(c, a, b).search("same words")
        self.assertEqual([i["id"] for i in r["items"]], sorted([a["id"], b["id"], c["id"]]))
        self.assertEqual(len({i["score"] for i in r["items"]}), 1)

    def test_path_bonus_and_one_hop(self):
        exact = mk("alpha", path="src/pay/charge.py")
        folder = mk("beta", path="src/pay/refund.py")
        co = mk("gamma", path="lib/ledger.py")
        via_issue = mk("delta", path="docs/x.md", issue=7)
        far = mk("epsilon", path="other/z.py")
        edges = [K.edge("touched", "issue:7", "file:src/pay/charge.py"), K.edge("touched", "issue:7", "file:lib/ledger.py"),
                 K.edge("from_issue", via_issue["id"], "issue:7")]
        ix = index(exact, folder, co, via_issue, far, edges=edges)
        r = ix.search("", paths=["src/pay/charge.py"])
        got = {i["id"]: i["score"] for i in r["items"]}
        self.assertEqual(got, {exact["id"]: 2.0, folder["id"]: 0.5, co["id"]: 1.0, via_issue["id"]: 1.0})
        r0 = ix.search("", paths=["src/pay/charge.py"], hops=0)
        self.assertEqual({i["id"] for i in r0["items"]}, {exact["id"], folder["id"]})
        cc = index(exact, co, cochange={("file:lib/ledger.py", "file:src/pay/charge.py"): 2})
        self.assertEqual({i["id"]: i["score"] for i in cc.search("", paths=["src/pay/charge.py"])["items"]},
                         {exact["id"]: 2.0, co["id"]: 1.0})

    def test_unused_items_weigh_half(self):
        used = mk("retry backoff", path="x1.py", given=10, cited=1)
        unused = mk("retry backoff", path="x2.py", given=10, cited=0)
        r = index(used, unused).search("retry backoff")
        s = {i["id"]: i["score"] for i in r["items"]}
        self.assertAlmostEqual(s[unused["id"]] * 2, s[used["id"]], places=3)

    def test_deterministic_bytes(self):
        items = [mk(f"word{i % 7} shared {i}", path=f"f{i}.py") for i in range(40)]
        one = json.dumps(index(*items).search("shared word3", budget=100), sort_keys=True)
        two = json.dumps(index(*reversed(items)).search("shared word3", budget=100), sort_keys=True)
        self.assertEqual(one, two)


class Budget(unittest.TestCase):
    def setUp(self):
        self.a = mk("budget topic alpha alpha", path="a.py")     # best
        self.b = mk("budget topic", path="b.py")
        self.ix = index(self.a, self.b)
        self.ta, self.tb = S.item_tokens(self.a), S.item_tokens(self.b)

    def test_exactly_full(self):
        r = self.ix.search("budget topic alpha", budget=self.ta + self.tb)
        self.assertEqual((len(r["items"]), r["used_tokens"], r["omitted"]), (2, self.ta + self.tb, []))

    def test_one_over_skips_and_tries_the_next(self):
        r = self.ix.search("budget topic alpha", budget=self.ta + self.tb - 1)
        self.assertEqual([i["id"] for i in r["items"]], [self.a["id"]])
        self.assertEqual([(o["id"], o["reason"]) for o in r["omitted"]], [(self.b["id"], "budget")])
        r = self.ix.search("budget topic alpha", budget=self.tb)        # the best does not fit, the next does
        self.assertEqual([i["id"] for i in r["items"]], [self.b["id"]])
        self.assertEqual(r["omitted"][0]["reason"], "budget")
        schema.validate(r, "knowledge-search-result")


class Omitted(unittest.TestCase):
    def test_every_reason(self):
        items = {
            "budget": mk("needle " * 200, path="big.py"),
            "stale": mk("needle", path="s.py", state="stale"),
            "superseded": mk("needle", path="u.py", state="superseded"),
            "resolved": mk("needle", path="r.py", state="resolved"),
            "kind": mk("needle", path="k.py", kind="finding"),
            "trust": mk("needle", path="t.py", trust="role"),
            "dup-current-issue": mk("needle", path="d.py", issue=42),
        }
        gone = mk("needle", path="g.py", state="tombstoned")
        given = mk("needle", path="ok.py")
        r = index(given, gone, *items.values()).search("needle", budget=50, kinds=["discovery"],
                                                         trust=["curated", "engine"], current_issue=42)
        self.assertEqual([i["id"] for i in r["items"]], [given["id"]])
        self.assertEqual({o["reason"]: o["id"] for o in r["omitted"]}, {k: v["id"] for k, v in items.items()})
        self.assertNotIn(gone["id"], json.dumps(r))
        self.assertEqual(r["candidates_seen"], 8)
        self.assertEqual(set(S.REASONS), set(items))
        schema.validate(r, "knowledge-search-result")
        r2 = index(*items.values()).search("needle", budget=10000, include_stale=True)
        self.assertIn(items["stale"]["id"], [i["id"] for i in r2["items"]])

    def test_thirty_then_a_count(self):
        items = [mk("needle", path=f"p{i}.py", state="resolved") for i in range(35)]
        r = index(*items).search("needle")
        self.assertEqual((len(r["omitted"]), r["omitted_more"]), (30, 5))
        self.assertEqual(r["items"], [])


class Speed(unittest.TestCase):
    def test_five_thousand_items(self):
        words = "cache locale token refresh quiz card ledger charge refund retry backoff session".split()
        items = {}
        for i in range(5000):
            it = mk(" ".join(words[(i + j) % len(words)] for j in range(30)) + f" 캐시 로케일 {i}",
                    path=f"src/m{i % 50}/f{i}.py", issue=1 + i % 300)
            items[it["id"]] = it
        best = None
        for _ in range(3):
            t0 = time.perf_counter()
            r = S.Index(items).search("cache refresh 로케일", paths=["src/m3/f3.py"], budget=1200)
            best = min(best or 9, time.perf_counter() - t0)
        self.assertTrue(r["items"])
        self.assertLess(best, 0.2 * 4, best)          # the design's 0.2 s goal, with room for a slow test machine
        t0 = time.perf_counter()
        S.Index(items).search("cache refresh 로케일", paths=["src/m3/f3.py"])
        self.assertLess(time.perf_counter() - t0, 2.0)


if __name__ == "__main__":
    unittest.main()
