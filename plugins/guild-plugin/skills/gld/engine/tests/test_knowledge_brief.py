"""1.3.0 K1-7: features.knowledge — in/knowledge.md for a writing role and the leader's plan gate / stopped
situations, the frames' sentence; off (the default), the brief and the instruction of before byte for byte."""

import io
import json
import os
import tempfile
import types
import unittest
from unittest import mock

from gxengine import codes, driver, features, instructions, knowingest, leader
from gxengine import knowledge as K
from gxengine.policy import knowledge as PK
from tests import knowledge_world as W

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = os.path.join(HERE, "golden", "knowledge")
OFF_SENTENCE = "The engine matches nothing for you."


def golden(name, text):
    path = os.path.join(GOLDEN, name)
    if os.environ.get("GLD_UPDATE_GOLDEN"):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    with open(path, encoding="utf-8") as f:
        return f.read()


def step(name="tech-lead", review=False, sid="design", role_class="judge"):
    return types.SimpleNamespace(kind=codes.StepKind.ROLE.value, is_review=review, name=name, id=sid,
                                 role_class=role_class)


class World(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.home = os.path.join(os.path.realpath(cls._tmp.name), "gld")
        W.build(cls.home)
        for n in (11, 12):
            knowingest.ingest_issue(cls.home, W.REPO, n, sync=K.empty_sync())
        items, edges = knowingest.fact_items(W.FACTS)
        K.record(cls.home, W.REPO, items, edges)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def env(self, on=True, issue=13, stage=3):
        from gxengine import paths as pathsmod
        cfg = {"features": {"knowledge": True}} if on else {}
        p = pathsmod.EnginePaths(self.home, W.REPO, issue)
        os.makedirs(p.attempt_dir("design", 1), exist_ok=True)
        return types.SimpleNamespace(stage=stage, config=cfg, paths=p, issue=issue, out=io.StringIO(),
                                     ctx=types.SimpleNamespace(work_tree="/nowhere"),
                                     issue_data={"title": "Cache key and locale again", "body": "See src/cache.py"})

    def text(self, env, st, specs=None):
        specs = specs or {"analysis": "Change `src/cache.py` and src/ui.py; not src/gone.py."}
        with mock.patch.object(driver, "_spec_text", side_effect=lambda e, h, name: specs.get(name)), \
                mock.patch.object(knowingest, "repo_blobs", return_value={"src/cache.py": "a" * 40,
                                                                          "src/ui.py": "b" * 40}):
            return driver._knowledge_text(env, st, 1, "f" * 40)


class Off(World):
    def test_off_gives_nothing(self):
        self.assertFalse(features.KNOWN["knowledge"]["default"])
        for env in (self.env(on=False), self.env(stage=2)):
            self.assertIsNone(self.text(env, step()))
        f = driver._situation_facts.__code__.co_names
        self.assertIn("leader_brief", f)

    def test_no_file_no_sentence(self):
        fields = {"issue": 13, "attempt": 1, "role": "tech-lead", "role_class": "judge", "inputs": [],
                  "in_dir": "/r/in", "in_files": ["issue.md"], "outputs": ["docs/specs/13/design.md"], "checks": [],
                  "rule_checks": [], "facts": {}, "returned": None, "reentry": None}
        st = {"id": "design", "kind": "role", "checks": []}
        before = instructions.build_instruction(st, fields, stage=3)
        self.assertIn(OFF_SENTENCE, before)
        self.assertNotIn("{{knowledge", before)
        on = instructions.build_instruction(st, dict(fields, in_files=["issue.md", "knowledge.md"]), stage=3)
        self.assertNotIn(OFF_SENTENCE, on)
        self.assertIn(PK.text("frame", True), on)
        import difflib
        back = on.replace(PK.text("frame", True), OFF_SENTENCE).split("\n")
        changed = [l for l in difflib.ndiff(before.split("\n"), back) if l[:2] in ("+ ", "- ")]
        self.assertTrue(changed and all("knowledge.md" in l for l in changed), changed)
        self.assertEqual(instructions.leader_frame(), instructions.leader_frame(()))
        self.assertNotIn("in/knowledge.md", instructions.leader_frame())
        self.assertIn(PK.text(PK.CALL_TEXT, True), instructions.leader_frame((PK.SWITCH,)))

    def test_the_frames_hold_the_token_and_off_reads_as_before(self):
        for rel in ("frames/common.md", "frames/v2/common.md", "frames/leader.md"):
            raw = instructions._read_data(rel)
            self.assertIn("{{knowledge:", raw)
            self.assertNotIn("{{knowledge:", instructions._read_text(rel))
        self.assertIn(OFF_SENTENCE, instructions._read_text("frames/common.md"))


class On(World):
    def test_a_writing_role_gets_its_rows_items(self):
        env = self.env()
        md = self.text(env, step())
        self.assertEqual(md, golden("brief-tech-lead.md", md))
        with open(env.paths.attempt_file("design", 1, driver.KNOWLEDGE_RECORD), encoding="utf-8") as fh:
            rec = json.load(fh)
        self.assertEqual(rec["budget"], 1500)
        self.assertEqual(rec["query"]["paths"], ["src/cache.py", "src/ui.py"])          # src/gone.py is no file
        self.assertTrue({i["kind"] for i in rec["items"]} <= {"fact", "decision", "discovery", "finding"})
        self.assertNotIn("Show one in full", md)                                          # no Bash: no hint
        dev = self.text(env, step("developer", sid="design", role_class="work"),
                        {"skeleton": "src/cache.py", "analysis": ""})
        self.assertEqual(dev, golden("brief-developer.md", dev))
        self.assertEqual("Left out" in dev, "engine.py knowledge show <id> --repo acme/widgets" in dev)

    def test_reviews_and_unknown_roles_get_nothing(self):
        env = self.env()
        self.assertIsNone(self.text(env, step(review=True, sid="review-design")))
        self.assertIsNone(self.text(env, step("qa", review=True, sid="qa")))
        self.assertIsNone(self.text(env, step("designer")))

    def test_the_current_issues_items_are_left_out(self):
        env = self.env(issue=11)
        path = env.paths.attempt_file("analyze", 1, driver.KNOWLEDGE_RECORD)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.text(env, step("requirements-engineer", sid="analyze"))
        with open(path, encoding="utf-8") as fh:
            rec = json.load(fh)
        self.assertNotIn(11, [i["issue"] for i in rec["items"]])
        self.assertIn("dup-current-issue", [o["reason"] for o in rec["omitted"]])

    def test_no_store_no_file_and_a_failure_is_a_line(self):
        env = self.env()
        with mock.patch.object(K, "exists", return_value=False):
            self.assertIsNone(self.text(env, step()))
        with mock.patch.object(K, "load", side_effect=OSError("gone")):
            self.assertIsNone(self.text(env, step()))
        self.assertIn("knowledge not given: OSError: gone", env.out.getvalue())

    def test_the_leader_files(self):
        r = types.SimpleNamespace(situation=codes.StopReason.PLAN_GATE.value, stage=3, github_facts=None,
                                  knowledge="K", issue_md="I", state={})
        self.assertIn("knowledge.md", leader._in_file_names(r, None))
        r.knowledge = None
        self.assertNotIn("knowledge.md", leader._in_file_names(r, None))
        self.assertIsNotNone(PK.leader_brief("plan-gate"))
        self.assertIsNone(PK.leader_brief("done-gate"))
        self.assertIsNone(PK.leader_brief("pr-review"))
        self.assertIn("knowledge", leader._REQUEST_FIELDS)


if __name__ == "__main__":
    unittest.main()
