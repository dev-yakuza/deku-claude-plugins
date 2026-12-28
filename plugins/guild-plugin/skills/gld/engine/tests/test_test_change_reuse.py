"""1.5.8 A (ops/v157-a-report.md §3 「plan-gate --allow-test-change … 롤백 뒤 사라짐」): features.test-change-reuse — a
person's allowance taken again after `/gld rollback` when the same files, or fewer, need it. Git facts on a temporary
repository; no paid call, no real gh.

  switch     off by default, built, no requires; KNOWN keeps its place by name.
  testchange apply(record_base) logs base_blobs; reuse adds a person's entries with `reused`, all or nothing — another
             base version, a mode change, a file apply refuses → Refused, the state unchanged.
  driver     _rolled_back_test_changes reads the rolled-back folders only (a person's lines with base_blobs, a carried
             human-decision-reused line; a leader's line, a line without base_blobs, this folder — nothing);
             _reuse_test_changes before a verification-frozen run: the same files or fewer → the state, one
             human-decision-reused line, True; a file more, a deletion, another base version, the switch off, another
             check → nothing.
  prbody     the allowance's line says whose decision it carries.
"""

import copy
import json
import os
import tempfile
import types
import unittest

from gxengine import codes, driver, features, gitops, paths as pathsmod, prbody, repoconfig, runner, schema, store
from gxengine import testchange
from tests import test_runner_stage3 as S3

NOW = "2026-12-25T05:00:00Z"
THEN = "2026-12-20T01:02:03Z"
TEST = "test/a_test.sh"
OTHER = "test/b_test.sh"
GOLD = "goldens/b.txt"
SW = testchange.SWITCH
R = testchange.Refused
FROZEN = {"plugin": codes.PluginCommand.VERIFICATION_FROZEN.value}


class Switch(unittest.TestCase):
    def test_the_switch(self):
        spec = features.KNOWN[SW]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (False, True, None))
        self.assertFalse(features.enabled({}, SW))
        self.assertTrue(features.enabled({"features": {SW: True}}, SW))
        names = list(features.KNOWN)
        self.assertLess(names.index("additive-schema"), names.index(SW), "1.5.8 switches follow 1.5.7's")
        self.assertIn(f"{SW} off (default)", features.describe(features.state({})))


class Base(S3.Base):
    BASE_FILES = {TEST: "true\n", OTHER: "true\n", GOLD: "b\n", "src/a.txt": "bug\n"}

    def setUp(self):
        super().setUp()
        self.state = {"format": 1, "stop": {"status": "needs_human", "reason": "blocked", "step": "fix", "attempt": 1,
                                             "at": NOW, "note": ""}}

    def cfg(self, on=True):
        raw = copy.deepcopy(S3.CONFIG)
        if on:
            raw["features"] = {SW: True}
        return repoconfig.RepoConfig(raw)

    def blob(self, path, rev=None):
        return gitops.blob(self.ctx, rev or self.ctx.base_sha, path)[1]


class Testchange(Base):
    def apply(self, paths, **kw):
        return testchange.apply(self.state, paths, "a person allows it", step="fix", procedure=self.procedure,
                                config=self.cfg(), ctx=self.ctx, owned={"reproduce": {}, "safety-net": {}}, now=NOW,
                                **kw)

    def decided(self, *paths, blob=None):
        return {p: {"blob": blob or self.blob(p), "records": "42.rolled-back-x", "at": THEN, "note_sha256": "a" * 64}
                for p in paths}

    def reuse(self, decided, state=None):
        return testchange.reuse(self.state if state is None else state, decided, procedure=self.procedure,
                                config=self.cfg(), ctx=self.ctx, owned={"reproduce": {}, "safety-net": {}}, now=NOW)

    def test_record_base(self):
        events = self.apply([TEST, GOLD], record_base=True)
        self.assertEqual(events[0][1]["data"][testchange.BASE_BLOBS], {GOLD: self.blob(GOLD), TEST: self.blob(TEST)})
        self.state.pop("allowed_test_changes")
        self.assertNotIn(testchange.BASE_BLOBS, self.apply([TEST])[0][1]["data"], "off: the line of before")

    def test_reuse_adds_a_persons_entries(self):
        self.put_files({TEST: "true # changed\n"})
        rows = self.reuse(self.decided(TEST, GOLD))
        self.assertEqual([r["path"] for r in rows], [GOLD, TEST])
        self.assertEqual(rows[0]["reused"], {"records": "42.rolled-back-x", "at": THEN})
        self.assertNotIn("by", rows[0], "a person's decision, carried")
        self.assertEqual(testchange.allowed(self.state), [GOLD, TEST])
        self.assertEqual(testchange.reused(self.state), {GOLD: rows[0]["reused"], TEST: rows[1]["reused"]})
        sch = schema.load_schema("state")
        self.assertEqual(schema.errors(self.state["allowed_test_changes"],
                                       dict(sch["properties"]["allowed_test_changes"], **{"$defs": sch["$defs"]})), [])
        self.reuse(self.decided(TEST))
        self.assertEqual(len(self.state["allowed_test_changes"]), 2, "an allowed path keeps its entry")

    def test_all_or_nothing(self):
        before = copy.deepcopy(self.state)
        for why, decided in (("another base version", self.decided(TEST, blob="f" * 40)),
                             ("one of them is no file of the base", dict(self.decided(TEST), **self.decided(GOLD),
                                                                          **{"test/none_test.sh": self.decided(TEST)[TEST]})),
                             ("no verification rule", self.decided("src/a.txt")),
                             ("nothing", {})):
            with self.subTest(why=why), self.assertRaises(R):
                self.reuse(decided)
            self.assertEqual(self.state, before)
        with self.assertRaises(R):
            testchange.reuse(self.state, self.decided(OTHER), procedure=self.procedure, config=self.cfg(),
                             ctx=self.ctx, owned={"reproduce": {}, "safety-net": {OTHER: "a" * 40}}, now=NOW)
        self.assertEqual(self.state, before, "a safety-net file is never allowed (E10)")

    def test_a_mode_is_not_the_content(self):
        os.chmod(os.path.join(self.wt, TEST), 0o755)
        self.repo.commit("mode", cwd=self.wt)
        with self.assertRaises(R):
            self.reuse(self.decided(TEST))
        self.assertNotIn("allowed_test_changes", self.state)


class Driver(Base):
    def setUp(self):
        super().setUp()
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.paths = pathsmod.EnginePaths(t.name, "acme/app", 42)
        os.makedirs(self.paths.issue_dir)
        self.said, self.logged = [], []
        self.env = self.make_env()

    def make_env(self, on=True, stage=4):
        return types.SimpleNamespace(
            paths=self.paths, issue=42, stage=stage, config=self.cfg(on), ctx=self.ctx, proc=self.procedure,
            state={"format": 1}, save=lambda: None, say=self.said.append,
            log=lambda event, **f: self.logged.append((event, f)),
            units=types.SimpleNamespace(testchange=testchange,
                                        results=types.SimpleNamespace(owned_files=lambda paths, proc: {})))

    def archive(self, lines, stamp="20261220T000000Z"):
        folder = self.paths.issue_dir + ".rolled-back-" + stamp
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "log.jsonl"), "a", encoding="utf-8") as f:
            for event, who, data, ts in lines:
                line = store.make_log_line(42, event, who=who, step="fix", data=data)
                line["ts"] = ts
                f.write(json.dumps(line) + "\n")
        return os.path.basename(folder)

    def allowed_line(self, paths, blobs=True, who="human", ts=THEN):
        data = {"paths": sorted(paths), "note_sha256": "b" * 64}
        if blobs:
            data[testchange.BASE_BLOBS] = {p: self.blob(p) for p in paths}
        return ("test-change-allowed", who, data, ts)

    def reuse(self, entry=FROZEN):
        kw = {"allowed_test_changes": tuple(testchange.allowed(self.env.state))}
        return driver._reuse_test_changes(self.env, types.SimpleNamespace(id="verification-frozen"), 1, entry,
                                          gitops.head(self.ctx), kw)

    def frozen_now(self):
        return runner.frozen_violations(self.ctx, self.env.config, gitops.head(self.ctx),
                                        allowed=testchange.allowed(self.env.state))

    def test_the_rolled_back_records_only(self):
        name = self.archive([self.allowed_line([TEST, GOLD]),
                             self.allowed_line([OTHER], blobs=False),              # switch off then: not kept
                             self.allowed_line([OTHER], who="leader")])            # the leader's: not a person's
        with open(self.paths.log, "a", encoding="utf-8") as f:                    # this folder: still in the state
            f.write(json.dumps(store.make_log_line(42, "test-change-allowed", who="human",
                                                   data=self.allowed_line([OTHER])[2])) + "\n")
        got = driver._rolled_back_test_changes(self.env)
        self.assertEqual(sorted(got), [GOLD, TEST])
        self.assertEqual(got[TEST], {"blob": self.blob(TEST), "records": name, "at": THEN, "note_sha256": "b" * 64})

    def test_a_carried_decision_counts_after_a_second_rollback(self):
        first = self.archive([self.allowed_line([TEST])], stamp="20261219T000000Z")
        self.archive([("human-decision-reused", "engine",
                       {"kind": "test-change", "paths": [TEST], testchange.BASE_BLOBS: {TEST: self.blob(TEST)},
                        "sources": [{"path": TEST, "records": first, "at": THEN, "note_sha256": "b" * 64}]},
                       "2026-12-21T00:00:00Z")])
        self.assertEqual(driver._rolled_back_test_changes(self.env)[TEST]["records"], first)

    def test_same_files_are_allowed_again(self):
        name = self.archive([self.allowed_line([TEST, GOLD])])
        self.put_files({TEST: "true # changed again\n", GOLD: "c\n"})
        self.assertEqual(len(self.frozen_now()), 2)
        self.assertTrue(self.reuse())
        self.assertEqual(self.frozen_now(), [], "the check passes on the reused allowance")
        self.assertEqual(testchange.reused(self.env.state)[TEST], {"records": name, "at": THEN})
        (event, f), = self.logged
        self.assertEqual((event, f["code"], f["step"]), ("human-decision-reused", "verification-frozen",
                                                         "verification-frozen"))
        self.assertEqual((f["data"]["kind"], f["data"]["reuse"], f["data"]["paths"], f["data"]["decided"]),
                         ("test-change", "same", [GOLD, TEST], 2))
        self.assertEqual(f["data"]["from"], {"records": name, "at": THEN})
        self.assertNotIn("rolled_back", f["data"]["from"], "never read as a plan decision (P2's reused lines)")

    def test_fewer_files_are_narrowed(self):
        self.archive([self.allowed_line([TEST, GOLD])])
        self.put_files({TEST: "true # changed again\n"})
        self.assertTrue(self.reuse())
        self.assertEqual(testchange.allowed(self.env.state), [TEST], "only what the check needs")
        self.assertEqual(self.logged[0][1]["data"]["reuse"], "narrowed")

    def test_nothing_is_reused(self):
        self.archive([self.allowed_line([TEST])])
        for why, files in (("a file the person did not allow", {TEST: "x\n", OTHER: "x\n"}),
                           ("a deletion", {TEST: None})):
            with self.subTest(why=why):
                self.repo.git("reset", "-q", "--hard", self.base, cwd=self.wt)
                self.put_files(files)
                self.env.state, self.logged[:], self.said[:] = {"format": 1}, [], []
                self.assertFalse(self.reuse())
                self.assertNotIn("allowed_test_changes", self.env.state)
                self.assertEqual(self.logged, [])
                self.assertTrue(self.said and "not reused" in self.said[0], self.said)

    def test_another_base_version_is_another_decision(self):
        self.archive([self.allowed_line([TEST])])
        self.repo.write(TEST, "true # the base moved\n")
        self.ctx.base_sha = self.repo.commit("base moved")
        self.repo.git("reset", "-q", "--hard", self.ctx.base_sha, cwd=self.wt)
        self.put_files({TEST: "true # changed\n"})
        self.assertFalse(self.reuse())
        self.assertNotIn("allowed_test_changes", self.env.state)
        self.assertIn("another version", self.said[0])

    def test_off_or_another_check_reads_nothing(self):
        self.archive([self.allowed_line([TEST])])
        self.put_files({TEST: "true # changed\n"})
        for env, entry in ((self.make_env(on=False), FROZEN), (self.make_env(stage=3), FROZEN),
                           (self.make_env(), {"plugin": "no-production-change"}), (self.make_env(), {"cmd": "x"})):
            with self.subTest(entry=entry, stage=env.stage):
                self.env = env
                self.assertFalse(self.reuse(entry))
                self.assertNotIn("allowed_test_changes", env.state)
        self.assertEqual((self.logged, self.said), ([], []))

    def test_no_rolled_back_allowance_runs_no_check(self):
        self.put_files({TEST: "true # changed\n"})
        orig = runner.frozen_violations
        runner.frozen_violations = lambda *a, **k: self.fail("no git read without a decision to reuse")
        try:
            self.assertFalse(self.reuse())
        finally:
            runner.frozen_violations = orig


class Prbody(unittest.TestCase):
    def test_the_line_says_whose_decision(self):
        from tests import test_stage4_pr_body as T4
        path = T4.FULL["allowed_test_changes"][0]
        plain = T4.bug_body(T4.FULL)
        carried = T4.bug_body(dict(T4.FULL, test_change_reused={path: {"records": "42.rolled-back-x", "at": THEN}}))
        line = next(l for l in carried.splitlines() if "사람이 허용한 기존 테스트 수정" in l)
        self.assertIn(f"롤백 전 실행({THEN})에서 사람이 준 허락을 엔진이 이어 썼습니다", line)
        self.assertNotIn("롤백 전 실행", plain, "without the key: the body of before")
        self.assertEqual(len(plain.splitlines()), len(carried.splitlines()))
