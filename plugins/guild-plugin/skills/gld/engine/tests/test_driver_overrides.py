"""1.4.0 P4–P7 — the engine with repository contract overrides (features.repo-contracts): read at the base, an invalid
file refuses the start, the state records what the Issue runs with; off, every session and record is the one of
before byte for byte (v140/p1-contract-override-design.md §3, §5, §7)."""

import hashlib
import json
import os
import unittest
from unittest import mock

from gxengine import driver, instructions, overrides as O
from tests import s3_world as S
from tests import test_stage4_wiring as T4

APPEND = "- Every golden file changes with the test that reads it.\n"


def entry(eid, target, op, **kw):
    e = {"id": eid, "target": target, "op": op, "against": {"plugin": "1.4.0", "sha256": O.plugin_sha(target)},
         "why": "PR review comments", "by": "evolve #41"}
    e.update(kw)
    return e


def files(*entries, texts=None):
    out = {O.MANIFEST_PATH: json.dumps({"format": 1, "entries": list(entries)}, indent=1) + "\n"}
    for e in entries:
        if "text" in e:
            out[f"{O.CONTRACTS_DIR}/{e['text']}"] = (texts or {}).get(e["id"], APPEND)
    return out


def run(extra=None, features=None, script=None):
    """(rc, {step: [RenderInput]}, state, world log) of a stage-4 feature run whose base has `extra`."""

    class Spy(S.FakeSession):
        def run_session(self, inp, attempt_dir, base_env, **kw):
            got = super().run_session(inp, attempt_dir, base_env, **kw)
            self.calls[-1]["inp"] = inp
            return got

    class World(T4.Stage4World):
        def runTest(self):
            pass

        def setUp(self):
            self.cfg = S.config(features=dict({"disclosure": True}, **(features or {})))
            self.extra = extra
            super().setUp()

    w = World()
    w.setUp()
    try:
        sess = Spy(w.w, w.actions())
        rc = w.run4(w.leader(script), session=sess)
        inps = {}
        tmp = w._tmp.name
        for c in sess.calls:
            if "inp" in c:
                c["inp"].instruction = c["inp"].instruction.replace(os.path.realpath(tmp), "<tmp>").replace(tmp, "<tmp>")
                inps.setdefault(c["inp"].step, []).append(c["inp"])
        briefs = {}
        for step in inps:
            try:
                briefs[step] = w.brief(step, 1)
            except OSError:
                pass
        return rc, inps, w.state(), w.log(), w.w.out.getvalue(), briefs
    finally:
        w.doCleanups()


ON = {"repo-contracts": True}


class Off(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.none = run()
        cls.file_off = run(files(entry("ov-1", "task:design", "append", text="text/ov-1.md")))

    def test_the_file_is_not_read_and_nothing_changes(self):
        rc, inps, st, _log, out, briefs = self.file_off
        self.assertEqual(rc, 0)
        self.assertTrue(briefs)
        self.assertFalse([s for s, b in briefs.items() if "overrides" in b])
        self.assertNotIn("overrides", st)
        self.assertIn("is not read: features.repo-contracts is off", out)
        self.assertEqual({k: [i.instruction for i in v] for k, v in inps.items()},
                         {k: [i.instruction for i in v] for k, v in self.none[1].items()})
        self.assertNotIn("overrides", self.none[2])


class On(unittest.TestCase):
    def test_the_state_records_what_the_issue_runs_with(self):
        e = entry("ov-1", "task:design", "append", text="text/ov-1.md")
        stale = dict(entry("ov-2", "task:qa", "append", text="text/ov-2.md"),
                     against={"plugin": "1.3.0", "sha256": "0" * 64})
        gone = entry("ov-3", "task:design", "append", text="text/ov-3.md")
        gone["target"] = "frames:work"
        rc, _inps, st, _log, _out, _briefs = run(files(e, stale, gone), ON)
        self.assertEqual(rc, 0)
        ov = st["overrides"]
        self.assertEqual((ov["switch"], ov["applied"]), (True, ["ov-1", "ov-2"]))
        self.assertEqual(ov["skipped"], [{"id": "ov-3", "reason": O.UNKNOWN_TARGET}])
        self.assertEqual(ov["stale"], ["ov-2"])                                         # 1.4.0 P9
        self.assertRegex(ov["manifest_blob"], "^[0-9a-f]{40}$")
        self.assertEqual(ov["commit"], st["base_sha"])

    def test_on_without_a_file(self):
        rc, _inps, st, _log, _out, _briefs = run({}, ON)
        self.assertEqual(rc, 0)
        self.assertEqual((st["overrides"]["manifest_blob"], st["overrides"]["applied"]), (None, []))

    def test_an_invalid_file_refuses_the_start(self):
        bad = entry("ov-1", "step:qa.checks", "remove", value=["qa-acceptance"])
        rc, _inps, st, log, out, _briefs = run(files(bad), ON)
        self.assertEqual(rc, 4, out)
        self.assertIsNone(st, "refused before any state.json")
        self.assertIn(driver.OVERRIDES_REFUSED.strip(), out + json.dumps(log))
        self.assertIn("engine.py contracts check", out + json.dumps(log))


class Task(unittest.TestCase):
    """1.4.0 P5: a `task:<step>` append — its section between the task text and "## This attempt", the brief's
    `overrides`; the other sessions are the ones of before."""

    @classmethod
    def setUpClass(cls):
        cls.base = run({}, ON)
        cls.on = run(files(entry("ov-1", "task:design", "append", text="text/ov-1.md")), ON)

    def test_the_section_and_the_brief(self):
        rc, inps, st, _log, _out, _briefs = self.on
        self.assertEqual(rc, 0)
        text = inps["design"][0].instruction
        sec = instructions.contract_section([("ov-1", APPEND)])
        self.assertIn(sec, text)
        self.assertLess(text.index("## Task — step `design`"), text.index(sec))
        self.assertLess(text.index(sec), text.index("## This attempt"))
        self.assertEqual(text.replace(sec + "\n\n", ""), self.base[1]["design"][0].instruction)
        for step, got in inps.items():
            if step != "design":
                with self.subTest(step=step):
                    self.assertEqual([i.instruction for i in got], [i.instruction for i in self.base[1][step]])

    def test_the_brief_field(self):
        rc, _inps, st, _log, _out, briefs = self.on
        ov = briefs["design"]["overrides"]
        self.assertEqual((ov["ids"], ov["commit"], ov["manifest_blob"]),
                         (["ov-1"], st["overrides"]["commit"], st["overrides"]["manifest_blob"]))
        self.assertEqual(ov["texts"], {"ov-1": hashlib.sha256(APPEND.encode()).hexdigest()})
        self.assertEqual([s for s, b in briefs.items() if "overrides" in b], ["design"])
        self.assertFalse([s for s, b in self.base[5].items() if "overrides" in b], "on, no entry: no field")


class Steps(unittest.TestCase):
    """1.4.0 P6: a `step:<id>.reads` add reaches the procedure and the session's inputs; the brief names it. (A
    `step:<id>.checks` add needs a plugin review step: this world's template has its own `review` — test_overrides.Apply
    checks the add on the plugin's templates with the template rules.)"""

    @classmethod
    def setUpClass(cls):
        cls.base = run({}, ON)
        cls.on = run(files(entry("ov-1", "step:design.reads", "add", value=["docs/arch.md"])), ON)

    def test_the_read_and_the_brief(self):
        rc, inps, st, _log, _out, briefs = self.on
        self.assertEqual(rc, 0)
        self.assertIn("docs/arch.md", briefs["design"]["inputs"])
        self.assertNotIn("docs/arch.md", self.base[5]["design"]["inputs"])
        self.assertIn("- `docs/arch.md`", inps["design"][0].instruction)
        self.assertEqual(briefs["design"]["overrides"]["ids"], ["ov-1"])
        self.assertEqual(briefs["design"]["overrides"]["texts"], {})
        self.assertEqual([s for s, b in briefs.items() if "overrides" in b], ["design"])
        for step, got in inps.items():
            if step != "design":
                with self.subTest(step=step):
                    self.assertEqual([i.instruction for i in got], [i.instruction for i in self.base[1][step]])

    def test_always_is_retired(self):                       # 1.5.7 D (H9)
        self.assertFalse(hasattr(driver, "_always_kept"))
        old = {"id": "ov-1", "target": "stage-select.always", "op": "add", "value": ["reproduce"],
               "against": {"plugin": "1.4.0", "sha256": "0" * 64}, "why": "kept qa", "by": "evolve #41"}
        report = O.evaluate({"entries": [old], "texts": {}, "problems": [], "sha256": "x"})
        self.assertFalse(report["invalid"])
        self.assertEqual((report["applied"], report["skipped"]), ([], [{"id": "ov-1", "reason": "unknown-target"}]))


class Limits(unittest.TestCase):
    """1.4.0 P7: a `limit:<name>` set lowers the cap while the Issue runs (defaults' overlay) and nothing after."""

    def test_the_cap_while_the_issue_runs(self):
        from gxengine import defaults
        from gxengine.policy import limits as L
        seen, loop = [], driver._loop

        def spy(env):
            seen.append((defaults.limit_overlay(), L.value("leader-calls"), defaults.total_attempts_max(2)))
            return loop(env)
        es = files(entry("ov-1", "limit:leader-calls", "set", value=3),
                   entry("ov-2", "limit:attempts-per-step", "set", value=3))
        with mock.patch.object(driver, "_loop", spy):
            rc, _inps, st, _log, _out, _briefs = run(es, ON)
            off = run(es, {})
        self.assertEqual(rc, 0)
        self.assertEqual(st["overrides"]["applied"], ["ov-1", "ov-2"])
        self.assertEqual(seen[0], ({"leader-calls": 3, "attempts-per-step": 3}, 3, 6))
        self.assertEqual(seen[1], ({}, L.value("leader-calls"), 2 * L.value("attempts-per-step")), "off: the table")
        self.assertEqual(off[0], 0)
        self.assertEqual(defaults.limit_overlay(), {}, "cleared when the run ends")


class Resume(unittest.TestCase):
    """_overrides on a resume reads the commit the state recorded and needs the same blob."""

    def env(self):
        class Env:
            config, plugin_root, overrides = None, None, None

            def say(self, msg):
                pass
        return Env()

    def test_the_same_blob_or_a_refusal(self):
        fs = files(entry("ov-1", "task:design", "append", text="text/ov-1.md"))
        rec = {"switch": True, "commit": "a" * 40, "manifest_blob": "b" * 40, "applied": ["ov-1"], "skipped": [],
               "plugin_version": "1.4.0-dev.1"}
        with mock.patch.object(driver, "_blob_text", lambda ctx, rev, rel: fs.get(rel)), \
                mock.patch.object(driver, "_blob_sha", lambda ctx, rev, rel: "b" * 40 if rel in fs else None):
            env = self.env()
            got = driver._overrides(env, None, "a" * 40, recorded=rec)
            self.assertEqual(got["applied"], ["ov-1"])
            self.assertEqual(got["plugin_version"], "1.4.0-dev.1", "the version the Issue started with")
            self.assertEqual([e["id"] for e in env.overrides["entries"]], ["ov-1"])
            with self.assertRaises(driver.Refused):
                driver._overrides(self.env(), None, "a" * 40, recorded=dict(rec, manifest_blob="c" * 40))


if __name__ == "__main__":
    unittest.main()
