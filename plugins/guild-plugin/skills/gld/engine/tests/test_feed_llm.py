"""1.3.0 L4: the local model's feed fields on the synthetic records of tests/feed_world.py (no model, no server).

issue.head is always there (deterministic); issue.llm / llm_story / an `llm` failure kind only with the repository's
features.local-llm on AND the machine's local model on (llm.json enabled, not GLD_LLM=off) — the world's settings
cannot be read (no git), so the tests turn the switch on with feed.llm_switch. --no-text nulls every text.
"""

import io
import json
import os
import tempfile
import unittest
from unittest import mock

from gxengine import cli, feed, llmtasks as T, llmwork as LW, paths as pathsmod, schema as S
from tests import feed_world as W
from tests.test_llmwork import red_run

STORY = "implement 단계를 거쳐 review-design 에서 노트가 남았다 <script>alert(1)</script>"


class FeedLlm(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.home = os.path.join(self.root, "gld")
        W.build(self.home)
        red_run(self.home, 3)                                                       # unknown to the rules
        red_run(self.home, 3, step="analyze", n=2, log="sh: flutter: command not found\n", exit_code=127)
        self.env = W.env(self.home)
        self.cfg = dict(T.default_config(), enabled=True, model_digest="d" * 64, ollama_version="0.40.21")
        LW.write_config(self.home, self.cfg)
        self.switch = mock.patch.object(feed, "llm_switch", lambda feats: True)

    def feed(self, *argv, env=None):
        out = io.StringIO()
        rc = cli.main(["feed", *argv, "--now", W.NOW], environ=env or self.env, out=out)
        self.assertEqual(rc, 0, out.getvalue())
        doc = json.loads(out.getvalue())
        S.validate(doc, "feed-v1-envelope")
        return doc

    def answer(self, task, issue, output, status="ok", code=None, step=None):
        jobs, _ = LW.find_jobs(self.home, self.env, [task], W.NOW_EPOCH, repo_on=lambda r: True, include_ruled=True)
        [job] = [j for j in LW.keyed(jobs, self.cfg, self.cfg["model_digest"])
                 if j["issue"] == issue and (step is None or j["step"] == step)]
        LW.write_entry(self.home, {"format": 1, "task": task, "key": job["key"], "repo": W.REPO, "issue": issue,
                                   "step": job["step"], "attempt": job["attempt"], "model": self.cfg["model"],
                                   "model_digest": self.cfg["model_digest"], "prompt_sha": T.prompt_sha(task),
                                   "schema_sha": T.schema_sha(task), "at": W.NOW, "status": status, "code": code,
                                   "problems": [], "output": output, "timings": {}, "wall_ms": 1, "tries": 0})
        return job

    def test_the_head_is_always_there(self):
        doc = self.feed("issue", "--repo", W.REPO, "--issue", "4")
        self.assertEqual(doc["data"]["head"], "#4 · in-review · PR #41 · $3.25 · 4h 30m · 되돌아감 0회")
        self.assertIsNone(doc["data"]["llm"], "the switch is off")
        self.assertIsNone(doc["data"]["llm_story"])
        doc = self.feed("issue", "--repo", W.REPO, "--issue", "4", "--no-text")
        self.assertIsNone(doc["data"]["head"])

    def test_the_rules_kind_needs_no_model(self):
        doc = self.feed("issue", "--repo", W.REPO, "--issue", "3", "--attempts", "all")
        test = next(s for s in doc["data"]["steps"] if s["id"] == "test")
        self.assertEqual([(a["attempt"], a["failure_kind"]) for a in test["all"]],           # 1: the world's pass
                         [(1, None), (2, {"kind": "unknown", "source": "rule"})])
        analyze = next(s for s in doc["data"]["steps"] if s["id"] == "analyze")
        self.assertEqual(analyze["all"][-1]["failure_kind"], {"kind": "missing-tool", "source": "rule"})

    def test_story_and_kind_with_the_switch_and_the_machine_on(self):
        self.answer("issue-story", 4, {"story": STORY})
        self.answer("run-failure-kind", 3, {"kind": "env", "evidence_line": "exit status 1"}, step="test")
        off = self.feed("issue", "--repo", W.REPO, "--issue", "4")
        self.assertIsNone(off["data"]["llm"], "switch off: the cache is not read")
        with self.switch:
            doc = self.feed("issue", "--repo", W.REPO, "--issue", "4")
            S.validate(doc, "feed-v1-issue")
            story = doc["data"]["llm"]["story"]
            self.assertEqual((story["text"], story["status"], story["model"], story["at"]),
                             (STORY, "ok", self.cfg["model"], W.NOW))
            self.assertEqual(doc["data"]["llm_story"], STORY)
            three = self.feed("issue", "--repo", W.REPO, "--issue", "3", "--attempts", "all")
            test = next(s for s in three["data"]["steps"] if s["id"] == "test")
            self.assertEqual(test["all"][-1]["failure_kind"], {"kind": "env", "source": "llm"})
            self.assertEqual(three["data"]["llm"], {"story": None}, "no answer for #3's story")
            notext = self.feed("issue", "--repo", W.REPO, "--issue", "4", "--no-text")
            self.assertIsNone(notext["data"]["llm"]["story"]["text"])
            self.assertIsNone(notext["data"]["llm_story"])
            gone = self.feed("issue", "--repo", W.REPO, "--issue", "4", env=dict(self.env, GLD_LLM="off"))
            self.assertIsNone(gone["data"]["llm"], "GLD_LLM=off: the pages as before")
            LW.write_config(self.home, dict(self.cfg, enabled=False))
            self.assertIsNone(self.feed("issue", "--repo", W.REPO, "--issue", "4")["data"]["llm"])

    def test_a_fallback_is_never_shown(self):
        self.answer("issue-story", 4, {"story": "PR #2145로 머지 완료"}, status="fallback", code="check:outcome-word")
        with self.switch:
            story = self.feed("issue", "--repo", W.REPO, "--issue", "4")["data"]["llm"]["story"]
        self.assertEqual((story["text"], story["status"], story["code"]), (None, "fallback", "check:outcome-word"))

    def test_another_model_digest_is_another_key(self):
        self.answer("issue-story", 4, {"story": STORY})
        LW.write_config(self.home, dict(self.cfg, model_digest="e" * 64))
        with self.switch:
            self.assertEqual(self.feed("issue", "--repo", W.REPO, "--issue", "4")["data"]["llm"], {"story": None})

    def test_snapshot_story_and_the_cursor(self):
        with self.switch:
            first = self.feed("snapshot")
            S.validate(first, "feed-v1-snapshot")
            self.assertTrue(all(i["llm_story"] is None for i in first["data"]["issues"]))
            self.answer("issue-story", 4, {"story": STORY})
            delta = self.feed("snapshot", "--changed-since", first["cursor"])
            self.assertEqual(sorted((i["issue"], i["llm_story"]) for i in delta["data"]["issues"]), [(1, None), (4, STORY)],
                             "a story the worker wrote is a change (#1 runs: always)")
            notext = self.feed("snapshot", "--no-text")
            self.assertTrue(all(i["llm_story"] is None for i in notext["data"]["issues"]))
        plain = self.feed("snapshot")
        self.assertTrue(all(i["llm_story"] is None for i in plain["data"]["issues"]), "switch off")

    def test_engine_local_llm(self):
        e = self.feed("snapshot")["data"]["engine"]["local_llm"]
        self.assertEqual(e, {"enabled": True, "model": self.cfg["model"], "calls_today": 0, "fallback_rate": None,
                             "last_code": None})
        for status, code, at in (("ok", None, W.NOW), ("fallback", "timeout", W.NOW),
                                 ("fallback", "schema", "2026-12-07T23:00:00Z")):
            LW.log_call(self.home, {"at": at, "task": "issue-story", "repo": W.REPO, "issue": 4, "key": "a" * 64,
                                    "status": status, "code": code})
        e = self.feed("snapshot")["data"]["engine"]["local_llm"]
        self.assertEqual((e["calls_today"], e["fallback_rate"], e["last_code"]), (2, 0.5, "timeout"))
        off = self.feed("snapshot", env=dict(self.env, GLD_LLM="off"))["data"]["engine"]["local_llm"]
        self.assertFalse(off["enabled"])

    def test_sprint_head_and_story(self):
        """L9 (S2): the sprint's head always; its story with the switch and the machine on — the members' checked
        stories are part of its input."""
        doc = self.feed("sprint", "--repo", W.REPO, "--tracker", "9")
        S.validate(doc, "feed-v1-sprint")
        self.assertEqual(doc["data"]["head"], "sprint #9 · running · 멤버 3 · 끝남 1 · 멈춤 1 · 막힘 0 · $4.75")
        self.assertIsNone(doc["data"]["llm"])
        cfg = dict(self.cfg, tasks=dict(self.cfg["tasks"], **{"sprint-story": True}))
        LW.write_config(self.home, cfg)
        self.answer("issue-story", 4, {"story": STORY})
        with self.switch:
            jobs, _ = LW.find_jobs(self.home, self.env, ["sprint-story"], W.NOW_EPOCH, repo_on=lambda r: True)
            [job] = LW.keyed(jobs, cfg, cfg["model_digest"])
            self.assertEqual((job["repo"], job["issue"]), (W.REPO, 9))
            self.assertIn("- #4: goal, done\n  story: " + STORY, job["input"])
            self.assertIn("- #3: goal, not finished", job["input"])
            self.assertNotIn("$", job["input"], "no cost in the input")
            self.assertEqual(self.feed("sprint", "--repo", W.REPO, "--tracker", "9")["data"]["llm"], {"story": None})
            LW.write_entry(self.home, {"format": 1, "task": "sprint-story", "key": job["key"], "repo": W.REPO,
                                       "issue": 9, "step": None, "attempt": None, "model": cfg["model"],
                                       "model_digest": cfg["model_digest"], "prompt_sha": T.prompt_sha("sprint-story"),
                                       "schema_sha": T.schema_sha("sprint-story"), "at": W.NOW, "status": "ok",
                                       "code": None, "problems": [], "output": {"story": "#4 는 끝났다"}, "timings": {},
                                       "wall_ms": 1, "tries": 0})
            doc = self.feed("sprint", "--repo", W.REPO, "--tracker", "9")
            self.assertEqual(doc["data"]["llm"]["story"]["text"], "#4 는 끝났다")
            S.validate(doc, "feed-v1-sprint")
        self.assertIsNone(self.feed("sprint", "--repo", W.REPO, "--tracker", "9")["data"]["llm"], "switch off")

    def test_the_records_are_only_read(self):
        from tests.test_llmwork import tree_digest
        self.answer("issue-story", 4, {"story": STORY})
        before = tree_digest(os.path.join(self.home, "records"))
        with self.switch:
            self.feed("snapshot")
            self.feed("issue", "--repo", W.REPO, "--issue", "3", "--attempts", "all")
        self.assertEqual(tree_digest(os.path.join(self.home, "records")), before)


if __name__ == "__main__":
    unittest.main()
