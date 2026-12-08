"""1.3.0 L5: the local model on the dashboard — the head line (always), the story paragraph and the card's title, a red
run's badge (「(추정)」 for the model's), the engine page's 「로컬 모델」 line, and the watcher drawing again the page of an
Issue whose answer the worker wrote. A model text is data: escaped, never a tag."""

import copy
import json
import os
import tempfile
import unittest
from unittest import mock

from gxengine import dashboard as D, feed, llmtasks as T, llmwork as LW
from tests import feed_world as W
from tests.test_dashboard import golden_feed
from tests.test_llmwork import red_run

EVIL = 'implement 가 두 번 되돌아갔다 <script>alert(1)</script> "q"'


def docs():
    snap = golden_feed("snapshot.json")
    issue = golden_feed("issue-4.json")
    return snap, issue


class Render(unittest.TestCase):
    def test_the_story_is_escaped_text(self):
        snap, issue = docs()
        issue = copy.deepcopy(issue)
        issue["data"]["llm"] = {"story": {"text": EVIL, "status": "ok", "code": None, "model": "m", "at": W.NOW}}
        issue["data"]["llm_story"] = EVIL
        html = D.issue(issue, 0)
        self.assertIn("<h2>경위 <span class=\"muted\">(로컬 모델 요약 · 검사 통과)</span></h2>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &quot;q&quot;", html)
        self.assertNotIn("<script>", html)
        self.assertIn('<p class="head">#4 · in-review · PR #41 · $3.25 · 4h 30m · 되돌아감 0회</p>', html)
        self.assertLess(html.index('class="head"'), html.index("경위"))

    def test_no_story_no_paragraph(self):
        snap, issue = docs()
        for llm in (None, {"story": None},
                    {"story": {"text": None, "status": "fallback", "code": "timeout", "model": "m", "at": W.NOW}}):
            d = copy.deepcopy(issue)
            d["data"]["llm"] = llm
            with self.subTest(llm=llm):
                self.assertNotIn("경위", D.issue(d, 0))

    def test_the_card_title(self):
        snap, _ = docs()
        snap = copy.deepcopy(snap)
        four = next(i for i in snap["data"]["issues"] if i["issue"] == 4)
        four["llm_story"] = EVIL
        html = D.index(snap, 0)
        self.assertIn(' title="implement 가 두 번 되돌아갔다 &lt;script&gt;alert(1)&lt;/script&gt; &quot;q&quot;"', html)
        self.assertEqual(html.count("title=\""), 1)

    def test_the_badge(self):
        a = {"state": "failed", "attempt": 2, "role": None, "model": None, "effort": None, "cost_usd": None,
             "last_line": None, "note": None}
        for fk, want in (({"kind": "doc-lint", "source": "rule"}, "실패: doc-lint<"),
                         ({"kind": "lint-error", "source": "llm"}, "실패: lint-error (추정)<"),
                         ({"kind": "unknown", "source": "rule"}, None), (None, None)):
            with self.subTest(fk=fk):
                cell = D._attempt_cells(dict(a, failure_kind=fk), 0)[0]
                if want:
                    self.assertIn(want, cell)
                else:
                    self.assertNotIn("실패", cell)

    def test_the_sprint_page(self):
        doc = copy.deepcopy(golden_feed("sprint-9.json"))
        self.assertIn('<p class="head">sprint #9 · running · 멤버 3', D.sprint(doc, 0))
        self.assertNotIn("경위", D.sprint(doc, 0))
        doc["data"]["llm"] = {"story": {"text": EVIL, "status": "ok", "code": None, "model": "m", "at": W.NOW}}
        html = D.sprint(doc, 0)
        self.assertIn("경위", html)
        self.assertNotIn("<script>", html)

    def test_the_engine_line(self):
        self.assertEqual(D.local_llm_line(None), "로컬 모델: 꺼짐")
        self.assertEqual(D.local_llm_line({"enabled": False}), "로컬 모델: 꺼짐")
        self.assertEqual(D.local_llm_line({"enabled": True, "model": "qwen4:35b", "calls_today": 4,
                                           "fallback_rate": 0.25, "last_code": "timeout"}),
                         "로컬 모델: 켜짐 · qwen4:35b · 오늘 호출 4 · 대체 25% · 마지막 오류 timeout")


class Watcher(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.home = os.path.join(self.root, "gld")
        W.build(self.home)
        red_run(self.home, 3)
        self.env = W.env(self.home)
        self.cfg = dict(T.default_config(), enabled=True, model_digest="d" * 64)

    def test_no_llm_json_no_stat(self):
        self.assertEqual(D.llm_fingerprint(self.home), [])

    def test_a_written_answer_draws_its_issue_again(self):
        LW.write_config(self.home, self.cfg)
        with mock.patch.object(feed, "llm_switch", lambda feats: True):
            b = D.Builder(self.home, D.default_out(self.home), self.env, None, None, offset=0)
            _, first = b.build(W.NOW_EPOCH)
            self.assertIn("acme/app/4.html", first)
            before = D.home_fingerprint(self.home)
            jobs, _ = LW.find_jobs(self.home, self.env, ["issue-story"], W.NOW_EPOCH, repo_on=lambda r: True)
            [job] = [j for j in LW.keyed(jobs, self.cfg, self.cfg["model_digest"]) if j["issue"] == 4]
            LW.write_entry(self.home, {"format": 1, "task": "issue-story", "key": job["key"], "repo": W.REPO,
                                       "issue": 4, "step": None, "attempt": None, "model": "m",
                                       "model_digest": self.cfg["model_digest"], "prompt_sha": T.prompt_sha(
                                           "issue-story"), "schema_sha": T.schema_sha("issue-story"), "at": W.NOW,
                                       "status": "ok", "code": None, "problems": [], "output": {"story": EVIL},
                                       "timings": {}, "wall_ms": 1, "tries": 0})
            self.assertNotEqual(D.home_fingerprint(self.home), before, "the cache folder is stat'ed")
            _, again = b.build(W.NOW_EPOCH)
        issue_pages = sorted(p for p in again if p.startswith("acme/app/") and "review" not in p)
        self.assertEqual(issue_pages, ["acme/app/4.html"], "#4 got its story (a page is written when its text changed)")
        with open(os.path.join(D.default_out(self.home), "acme", "app", "4.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("<script>", page)
        with open(os.path.join(D.default_out(self.home), "index.html"), encoding="utf-8") as f:
            self.assertIn('title="implement 가 두 번', f.read())


if __name__ == "__main__":
    unittest.main()
