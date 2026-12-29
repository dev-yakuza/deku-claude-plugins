"""1.2.0 M2 — R0 replay (gxengine/replay.py, design/guild/24-redesign/v120/plan-1-2.md §4).

Records are made by the engine itself (the stage-1 driver with the scripted session of c_world for a writer and a
judge; the real leader with the fake claude for a done-gate), then replayed with the real session.run_session and the
fake claude, then compared. Nothing calls the real claude."""

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import fcntl

from gxengine import (canary, canaryrun, cli, codes, defaults, llmtasks, localprovider, paths as pathsmod, render,
                      replay, replay_variants, session as sessionmod)
from gxengine.policy import reviewdiff
from tests import a_layout, c_world as W
from tests.fake_ollama import FakeOllama
from tests import test_leader as TL
from tests.helpers import fakes

SR = codes.StopReason
STREAM = fakes.fixture("claude", "f2", "r4.jsonl")


def snapshot(root):
    """{relative path: (size, mtime_ns)} of every file and folder under `root` (the read-only check)."""
    out = {}
    for dirpath, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(dirpath, n)
            st = os.lstat(p)
            out[os.path.relpath(p, root)] = (st.st_size, st.st_mtime_ns)
    return out


def scenario(tmp, name, structured, cost=0.3, turns=4, actions=()):
    path = os.path.join(tmp, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"format": 1, "stream": STREAM, "init_from_argv": True, "structured_output": structured,
                   "result": {"total_cost_usd": cost, "num_turns": turns}, "actions": list(actions)}, f)
    return path


def review(verdict="pass", findings=(), discoveries=()):
    return {"status": "done", "outputs": [], "requests": [], "blocked_by": None, "discoveries": list(discoveries),
            "note": "n", "verdict": verdict, "reviewed": ["src/app.py"],
            "checks": [{"id": "test-quality", "result": "pass", "note": ""}], "findings": list(findings)}


ORIGINAL_REVIEW = review(findings=[{"severity": "major", "file": "src/app.py", "line": 20, "text": "x"},
                                   {"severity": "minor", "file": "src/app.py", "line": 1, "text": "y"}],
                         discoveries=[{"kind": "bug", "where": "src/app.py:3", "note": "d", "blocks_current_ac": False}])


def ok_canary(environ, version="2.1.323"):
    r = replay.Runner(environ)
    ok, key, _ = r.check_canary(version)
    if not ok:
        canaryrun.write_record(r.engine_home, {"key": key, "ok": True})


class DriverRecords(unittest.TestCase):
    """A stage-1 Issue: analyze (writer, plugin role file) → implement (developer) → test → review (judge)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = os.path.realpath(self._tmp.name)
        self.w = W.World(self.tmp)
        sess = W.FakeSession(self.w, {"review": [{"structured": ORIGINAL_REVIEW}],
                                      "analyze": [{"write": {f"{W.SPECS}/analysis.md": W.ANALYSIS},
                                                   "structured": {"status": "done", "outputs": [], "requests": [],
                                                                  "blocked_by": None, "discoveries": [],
                                                                  "note": "a"}}]})
        self.assertEqual(self.w.run(W.units(self.w, session=sess, prbody=W.FakePrbody())), 0, self.w.out.getvalue())
        self.records = os.path.join(self.w.engine_home, "records")
        self.log = os.path.join(self.tmp, "fake-claude-log")

    def tearDown(self):
        self._tmp.cleanup()

    def env(self, scenarios=()):
        e = fakes.fake_env(base=self.w.environ, claude_scenarios=list(scenarios), claude_log=self.log)
        return e

    def calls(self):
        """Every fake claude call of every runner so far."""
        out = []
        for n in sorted(os.listdir(self.tmp)):
            if n.startswith("fake-claude-log"):
                out += fakes.claude_calls(os.path.join(self.tmp, n))
        return out

    def plan(self, **kw):
        return replay.plan(self.records, environ=self.env(), **kw)

    def runner(self, scenarios=(), **kw):
        self.runs = getattr(self, "runs", 0) + 1
        self.log = os.path.join(self.tmp, f"fake-claude-log-{self.runs}")      # the fake numbers calls per log
        env = self.env(scenarios)
        ok_canary(env)
        return replay.Runner(env, claude_bin=fakes.FAKE_CLAUDE, plugin_root=W.PLUGIN_ROOT, records=self.records,
                             out=io.StringIO(), **kw)

    def leftovers(self):
        wts = [n for n in os.listdir(self.tmp) if n.startswith(".gld-replay-")]
        listed = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=self.w.repo.path,
                                capture_output=True, text=True, check=True).stdout
        return wts, [l for l in listed.splitlines() if ".gld-replay-" in l]

    # --- plan --------------------------------------------------------------------------------------------------
    def test_plan_lists_the_judge_and_writer_not_the_developer(self):
        p = self.plan()
        self.assertEqual(p["counts"]["excluded_developer"], 1)
        by = {it["step"]: it for it in p["items"]}
        self.assertEqual(sorted(by), ["analyze", "review"])
        self.assertEqual((by["review"]["kind"], by["analyze"]["kind"]), (replay.KIND_JUDGE, replay.KIND_WRITER))
        for it in p["items"]:
            self.assertEqual(it["check"]["skip"], None)
            self.assertEqual(it["check"]["schema_source"], "recorded")
            self.assertGreaterEqual(it["check"]["substitutions"], 1)
        self.assertAlmostEqual(p["expected_usd"], 2 * 0.5 * replay.COST_FACTOR)
        md = replay.plan_markdown(p)
        self.assertIn("예상 비용 $1.20", md)

    def test_the_base_s_worktree_prepare_files_are_a_difference(self):
        """1.2.0 DC4 (v120-ev2 D1, of a kind): the replay worktree gets none of the generated files the base's
        settings copy into an Issue worktree — written as a difference (replay.json, the dry run's 다름), never
        silent."""
        item = replay.candidate("acme/app", 42, "runs/review/1", self.w.paths().attempt_dir("review", 1))
        real = replay._config

        def with_prepare(*a):
            return dict(real(*a), worktree_prepare=[{"copy": "lib/env/**"}, {"copy": "assets/data.db"}])
        with mock.patch.object(replay, "_config", with_prepare):
            rb = replay.rebuild(item, self.w.repo.path, environ=self.env())
        self.assertIsNone(rb.skip)
        self.assertEqual(rb.differences, [replay.PREPARE_DIFFERENCE + "lib/env/**, assets/data.db"])
        self.assertTrue(replay.PREPARE_DIFFERENCE.startswith("worktree_prepare: "))

    def test_recomputed_schema_and_system_prompt_equal_the_recorded_ones(self):
        """A record of an earlier engine (no result_schema / system_prompt): the schema is computed again and it is
        the text the session got."""
        for step in ("review", "analyze"):
            folder = os.path.join(self.w.paths().attempt_dir(step, 1))
            with open(os.path.join(folder, "result-schema.json"), encoding="utf-8") as f:
                recorded = f.read()
            item = replay.candidate("acme/app", 42, f"runs/{step}/1", folder)
            rb = replay.rebuild(item, self.w.repo.path, environ=self.env())
            self.assertEqual((rb.skip, rb.schema_source, rb.schema_text), (None, "recorded", recorded))
            self.assertEqual(rb.differences, [])
            # 1.2.0 RV1: a record of today's engine is written again byte for byte (stage 1: no escalation → 2)
            self.assertEqual(replay.rebuilt_instruction(item, rb.brief, rb.instruction, rb.brief["in_dir"], rb.config),
                             rb.brief["instruction"], step)
            old = self.copy_issue()
            ofolder = os.path.join(old, "runs", step, "1")
            self.edit_brief(ofolder, drop=("result_schema", "system_prompt"))
            os.unlink(os.path.join(ofolder, "result-schema.json"))
            rb2 = replay.rebuild(replay.candidate("acme/app", 42, f"runs/{step}/1", ofolder), self.w.repo.path,
                                 environ=self.env())
            self.assertEqual((rb2.skip, rb2.schema_source, rb2.schema_text), (None, "recomputed", recorded), step)
            self.assertEqual(render.text_sha256(rb2.system_prompt), render.text_sha256(rb.system_prompt))

    def copy_issue(self):
        dst = os.path.join(self.tmp, "old-records", "acme", "app", "42")
        if os.path.isdir(dst):
            shutil.rmtree(dst)
        shutil.copytree(self.w.paths().issue_dir, dst)
        return dst

    def edit_brief(self, folder, drop=(), **set_):
        path = os.path.join(folder, "brief.json")
        with open(path, encoding="utf-8") as f:
            b = json.load(f)
        for k in drop:
            b.pop(k, None)
        b.update(set_)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(b, f)

    def test_skip_unreachable_and_schema_unknown(self):
        old = self.copy_issue()
        self.edit_brief(os.path.join(old, "runs", "review", "1"), start_head="1" * 40)
        f = os.path.join(old, "runs", "analyze", "1")
        with open(os.path.join(f, "brief.json"), encoding="utf-8") as fh:
            b = json.load(fh)
        b["session"]["escalation"] = {"base": {}}        # a stage-3 brief whose instruction has no catalog frame
        b.pop("result_schema")
        with open(os.path.join(f, "brief.json"), "w", encoding="utf-8") as fh:
            json.dump(b, fh)
        p = replay.plan(os.path.join(self.tmp, "old-records"), environ=self.env(),
                        checkouts={"acme/app": self.w.repo.path})
        got = {it["step"]: it["check"]["skip"] for it in p["items"]}
        self.assertEqual(got, {"review": replay.SKIP_UNREACHABLE, "analyze": replay.SKIP_SCHEMA_UNKNOWN})
        self.assertEqual(p["skips"], {replay.SKIP_UNREACHABLE: 1, replay.SKIP_SCHEMA_UNKNOWN: 1})
        # a run skips them: no session, no worktree
        r = replay.Runner(self.env(), claude_bin=fakes.FAKE_CLAUDE, plugin_root=W.PLUGIN_ROOT,
                          records=os.path.join(self.tmp, "old-records"), checkouts={"acme/app": self.w.repo.path},
                          run_id="skips")
        ok_canary(self.env())
        rep = r.run(p["items"])
        self.assertEqual(sorted(s["status"] for s in rep["sessions"]),
                         ["skip: schema-unknown", "skip: unreachable"])
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.leftovers(), ([], []))

    # --- run + compare end to end -------------------------------------------------------------------------------
    def test_no_code_mode_canary_names_the_command_that_runs_it(self):
        """1.2.0 DC3 (replay 5): cm-v was refused for the code-mode judge canary and no command wrote it."""
        items = [i for i in self.plan()["items"] if i["step"] == "review"]
        env = self.env()
        ok_canary(env)                                       # the plain judge's record only
        r = replay.Runner(env, claude_bin=fakes.FAKE_CLAUDE, plugin_root=W.PLUGIN_ROOT, records=self.records,
                          out=io.StringIO(), run_id="cm", variant="code-mode")
        with self.assertRaises(replay.ReplayError) as cm:
            r.run(items)
        self.assertIn("no passed code-mode judge canary", str(cm.exception))
        self.assertIn("run `engine.py canary --role-class judge --code-mode` first", str(cm.exception))
        self.assertEqual(self.calls(), [], "nothing ran")
        argv = ["canary", "--role-class", "judge", "--code-mode"]
        self.assertTrue(cli.build_parser().parse_args(argv).code_mode, "the command it names parses")

    def test_a_written_ac_range_keeps_the_writer_ac_set(self):
        """1.2.0 DC3 (replay 5, ss-v / ss-rtv2): an analysis the fake claude writes with `AC #1~#2` gave no AC set
        (`ranges are not supported`) — compare left the writer AC numbers out. Now the set is read."""
        ranged = (W.ANALYSIS.replace("[must]\n", "[must]\n- AC #2: The row opens the sheet. [must]\n")
                  .replace("| Show the quiz type | AC #1 |", "| Show the quiz type | AC #1~#2 |")
                  .replace("is reused.", "is reused (AC #1–#2)."))
        items = [i for i in self.plan()["items"] if i["step"] == "analyze"]
        scn = scenario(self.tmp, "s-analyze-range.json", {"status": "done", "outputs": [f"{W.SPECS}/analysis.md"],
                                                          "requests": [], "blocked_by": None, "discoveries": [],
                                                          "note": "a"},
                       actions=[{"op": "write", "path": f"{W.SPECS}/analysis.md", "content": ranged}])
        r = self.runner([scn], run_id="range")
        self.assertEqual([s["status"] for s in r.run(items)["sessions"]], ["done"])
        with open(os.path.join(r.run_dir, "sessions", "1", "outputs", W.SPECS, "analysis.md"), encoding="utf-8") as f:
            written = f.read()
        self.assertEqual(written, ranged)
        rel = f"{W.SPECS}/analysis.md"
        m = replay.compare_session(replay.KIND_WRITER, {"status": "done"}, {"status": "done"}, {rel: W.ANALYSIS},
                                   {rel: written})
        self.assertEqual(m["outputs"][rel]["ac_ids"], [[1], [1, 2]])
        self.assertFalse(m["outputs"][rel]["ac_same"])

    def test_record_replay_compare(self):
        before = snapshot(self.records)
        items = self.plan()["items"]               # analyze, review
        replayed_review = review(findings=[{"severity": "major", "file": "src/app.py", "line": 27, "text": "x'"}],
                                 discoveries=[{"kind": "bug", "where": "src/app.py:3", "note": "d",
                                               "blocks_current_ac": False}])
        scns = [scenario(self.tmp, "s-analyze.json", {"status": "done", "outputs": [f"{W.SPECS}/analysis.md"],
                                                      "requests": [], "blocked_by": None, "discoveries": [],
                                                      "note": "a"},
                         actions=[{"op": "write", "path": f"{W.SPECS}/analysis.md", "content": W.ANALYSIS}]),
                scenario(self.tmp, "s-review.json", replayed_review, cost=0.2, turns=6)]
        r = self.runner(scns, run_id="ctl")
        rep = r.run(items)
        self.assertEqual([s["status"] for s in rep["sessions"]], ["done", "done"], rep)
        self.assertAlmostEqual(rep["spent_usd"], 0.5)
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        # ⑥ the engine's argv: the instruction names the replay's in/, never the recorded one
        for call, item in zip(calls, items):
            argv = call["argv"]
            prompt = argv[argv.index("-p") + 1]
            sdir = os.path.join(r.run_dir, "sessions", str(items.index(item) + 1))
            self.assertIn(os.path.join(sdir, "in"), prompt)
            self.assertNotIn(self.records, prompt)
            self.assertEqual(argv[argv.index("--model") + 1], item["model"])
            with open(os.path.join(item["dir"], "result-schema.json"), encoding="utf-8") as f:
                self.assertEqual(argv[argv.index("--json-schema") + 1], f.read())
            self.assertIn("--settings", argv)
            self.assertEqual(sorted(os.listdir(os.path.join(sdir, "in"))), sorted(os.listdir(os.path.join(item["dir"], "in"))))
        # the writer's output was copied out of the worktree before it went
        self.assertTrue(os.path.isfile(os.path.join(r.run_dir, "sessions", "1", "outputs", W.SPECS, "analysis.md")))
        self.assertEqual(self.leftovers(), ([], []))
        self.assertFalse(os.path.exists(r.tmp))
        self.assertEqual(snapshot(self.records), before, "the records are read only")
        for s in rep["sessions"]:
            self.assertTrue(s["worktree_removed"])
        # compare with the originals
        cmp = replay.compare(r.run_dir)
        a = cmp["groups"]["run-vs-original"]["aggregate"]
        self.assertEqual(a["same"], [2, 2])
        self.assertEqual(a["major"], [1, 1])                    # line 20 vs 27: within ±10
        self.assertEqual(a["discoveries"], [1, 1])
        self.assertEqual(a["cost_median"], [0.5, 0.25])
        self.assertTrue(cmp["pass"]["verdict"])
        # a variant run (model:opus) against the control
        scns2 = [scns[0], scenario(self.tmp, "s-review-block.json", review(verdict="block"), cost=0.4)]
        v = self.runner(scns2, run_id="opus", variant="model:opus")
        v.run(items)
        argv = self.calls()[-1]["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "opus")
        cmp2 = replay.compare(v.run_dir, against=r.run_dir)
        self.assertEqual(cmp2["groups"]["run-vs-original"]["aggregate"]["same"], [1, 2])
        self.assertEqual(cmp2["groups"]["control-vs-original"]["aggregate"]["same"], [2, 2])
        self.assertEqual(cmp2["groups"]["run-vs-control"]["aggregate"]["same"], [1, 2])
        self.assertEqual(cmp2["groups"]["run-vs-original"]["aggregate"]["major"], [0, 1])
        self.assertFalse(cmp2["pass"]["verdict"])                         # 50 % < 95 %
        self.assertTrue(cmp2["pass"]["verdict_vs_control"])               # 0.5 ≥ 1.0 − 1/2: one session apart
        md = replay.compare_markdown(cmp2)
        self.assertIn("| run-vs-control | 2 | 1/2 (50%)", md)
        self.assertEqual(snapshot(self.records), before)

    def test_cap_stops_before_the_next_session(self):
        items = self.plan()["items"]
        r = self.runner([scenario(self.tmp, "a.json", {"status": "done"}, cost=0.5)], max_total_usd=1.0, run_id="cap")
        rep = r.run(items)
        # the first is expected at 0.6 (≤ 1.0) and spends 0.5; the second would reach 1.1 → not started
        self.assertEqual([s["status"] for s in rep["sessions"]], ["done", replay.NOT_STARTED_CAP])
        self.assertEqual(len(self.calls()), 1)
        r2 = self.runner([], max_total_usd=0.1, run_id="cap0")
        rep2 = r2.run(items)
        self.assertEqual([s["status"] for s in rep2["sessions"]], [replay.NOT_STARTED_CAP] * 2)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.leftovers(), ([], []))

    def test_m2d3_one_sessions_exception_never_ends_the_run(self):
        """1.5.0 M2-D3 (the evaluation runner's kind, in replay): an exception reading what a session left (here its
        outputs) is that session's `error: …` — the worktree removed, replay.json written, the next session runs."""
        items = self.plan()["items"]
        old = replay._collect_outputs
        self.addCleanup(setattr, replay, "_collect_outputs", old)
        seen = []

        def collect(*a, **kw):
            seen.append(1)
            if len(seen) == 1:
                raise KeyError("an output the reader did not expect")
            return old(*a, **kw)
        replay._collect_outputs = collect
        r = self.runner([scenario(self.tmp, "a.json", {"status": "done"}, cost=0.5),
                         scenario(self.tmp, "b.json", review(), cost=0.25)], max_total_usd=5.0, run_id="m2d3")
        rep = r.run(items)
        self.assertEqual([s["status"] for s in rep["sessions"]],
                         ["error: KeyError: 'an output the reader did not expect'", "done"])
        self.assertAlmostEqual(rep["spent_usd"], 0.75, msg="the errored session's $0.50 stays in the spend")
        self.assertEqual(len(self.calls()), 2)
        self.assertEqual(self.leftovers(), ([], []))

    def test_resume_runs_only_the_sessions_not_started(self):
        items = self.plan()["items"]
        r = self.runner([scenario(self.tmp, "a.json", {"status": "done"}, cost=0.5)], max_total_usd=1.0, run_id="res")
        r.run(items)
        first = self.calls()
        self.assertEqual(len(first), 1)
        # the same run, a higher cap: only session 2 runs; session 1 keeps its row; the spend goes on
        r2 = self.runner([scenario(self.tmp, "b.json", review(), cost=0.25)], max_total_usd=2.0, run_id="res")
        self.assertEqual([n for n, _ in r2.remaining(items)[1]], [2])
        rep = r2.run(items, resume=True)
        self.assertEqual([s["status"] for s in rep["sessions"]], ["done", "done"])
        self.assertAlmostEqual(rep["spent_usd"], 0.75)
        self.assertEqual([x["sessions"] for x in rep["resumes"]], [[2]])
        self.assertEqual(len(self.calls()), 2)
        with open(os.path.join(r2.run_dir, "run.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["sessions"], rep["sessions"])
        # nothing left: a resume runs nothing; another sample or variant is refused; no run to resume is refused
        self.assertEqual(self.runner([], run_id="res").run(items, resume=True)["spent_usd"], 0.75)
        self.assertEqual(len(self.calls()), 2)
        with self.assertRaises(replay.ReplayError):
            self.runner([], run_id="res").run(items[:1], resume=True)
        with self.assertRaises(replay.ReplayError):
            self.runner([], run_id="res", variant="model:opus").run(items, resume=True)
        with self.assertRaises(replay.ReplayError):
            self.runner([], run_id="none-such").run(items, resume=True)
        self.assertEqual(self.leftovers(), ([], []))
        out = io.StringIO()
        self.assertEqual(cli.main(["replay", "run", "--resume", "--yes"], environ=self.env(), out=out), 4)
        self.assertIn("--resume needs the --run-id", out.getvalue())

    def test_the_usage_limit_stops_the_run_and_resume_continues_it(self):
        """12-03 D5: the account's 5-hour limit. The session is `quota` (the engine's reading), no later session
        starts, the CLI says how to continue; --resume runs the quota session and the rest only."""
        items = self.plan()["items"]
        quota = fakes.scn("a-rate-limit-rejected.json")
        r = self.runner([quota, quota], run_id="q")
        rep = r.run(items)
        self.assertEqual([s["status"] for s in rep["sessions"]], [replay.STATUS_QUOTA, replay.NOT_STARTED_QUOTA])
        self.assertEqual(rep["sessions"][0]["quota_reset_at"], 1795407000)
        self.assertEqual(rep["stopped"], {"reason": "quota", "session": 1, "reset_at": 1795407000})
        self.assertEqual(len(self.calls()), 1, "no session after the limit")
        self.assertEqual(self.leftovers(), ([], []))
        # an error without a rejected rate limit is still no-result (the run goes on)
        err = scenario(self.tmp, "err.json", None)
        with open(err, encoding="utf-8") as f:
            obj = json.load(f)
        obj.pop("structured_output", None)
        obj["exit_code"] = 2
        with open(err, "w", encoding="utf-8") as f:
            json.dump(obj, f)
        rep_e = self.runner([err, err], run_id="e").run(items)
        self.assertEqual([s["status"] for s in rep_e["sessions"]], ["no-result: error"] * 2)
        self.assertNotIn("stopped", rep_e)
        # resume: the quota session and the one after it run; the first attempt's folder is kept aside
        ok = [scenario(self.tmp, "s1.json", {"status": "done", "outputs": [], "requests": [], "blocked_by": None,
                                             "discoveries": [], "note": "a"}),
              scenario(self.tmp, "s2.json", review(), cost=0.2)]
        r2 = self.runner(ok, run_id="q")
        self.assertEqual([n for n, _ in r2.remaining(items)[1]], [1, 2])
        rep2 = r2.run(items, resume=True)
        self.assertEqual([s["status"] for s in rep2["sessions"]], ["done", "done"])
        self.assertNotIn("stopped", rep2)
        self.assertTrue(os.path.isdir(os.path.join(r2.run_dir, "sessions", "1.attempt-1")))
        self.assertEqual(self.leftovers(), ([], []))
        # the CLI: exit 4 and the command that continues the same run
        self.log = os.path.join(self.tmp, "fake-claude-log-cli")
        env = self.env([quota])
        ok_canary(env)
        plan_file = os.path.join(self.tmp, "plan.json")
        with open(plan_file, "w", encoding="utf-8") as f:
            json.dump(self.plan(), f)
        out = io.StringIO()
        self.assertEqual(cli.main(["replay", "run", "--plan", plan_file, "--run-id", "qc", "--yes"], environ=env,
                                  out=out), 4, out.getvalue())
        self.assertIn("stopped: the account's usage limit at session 1 (resets 2026-11-23T04:10:00Z) — 2 session(s) "
                      "not run", out.getvalue())
        self.assertIn(f"engine.py replay run --run-id qc --resume --yes --plan {plan_file}", out.getvalue())

    def test_compare_does_not_count_quota_sessions_and_reads_an_older_run_from_its_stream(self):
        items = self.plan()["items"]
        ok = scenario(self.tmp, "s1.json", {"status": "done", "outputs": [], "requests": [], "blocked_by": None,
                                            "discoveries": [], "note": "a"})
        r = self.runner([ok, fakes.scn("a-rate-limit-rejected.json")], run_id="q")
        r.run(items)
        cmp = replay.compare(r.run_dir)
        a = cmp["groups"]["run-vs-original"]["aggregate"]
        self.assertEqual((a["sessions"], a["missing"]), (1, 0), "the quota session is no 'no result'")
        self.assertEqual(list(cmp["quota"].values()), [{"status": "quota", "reset_at": 1795407000}])
        self.assertEqual(cmp["skipped"], {})
        md = replay.compare_markdown(cmp)
        self.assertIn("## 사용량 한도로 멈춤 — 세지 않음", md)
        self.assertIn("| quota | 2026-11-23T04:10:00Z |", md)
        # a run written before the quota status (12-03 D5): the row says no-result: error, the stream says quota
        for path in (os.path.join(r.run_dir, "run.json"), os.path.join(r.run_dir, "sessions", "2", "replay.json")):
            with open(path, encoding="utf-8") as f:
                obj = json.load(f)
            for row in obj.get("sessions") or [obj]:
                if row.get("status") == "quota":
                    row["status"] = "no-result: error"
                    row.pop("quota_reset_at")
            obj.pop("stopped", None)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(obj, f)
        old = replay.compare(r.run_dir)
        self.assertEqual(old["quota"], cmp["quota"])
        self.assertEqual(old["groups"]["run-vs-original"]["aggregate"]["sessions"], 1)
        self.assertEqual([n for n, _ in self.runner([], run_id="q").remaining(items)[1]], [2])
        # the control's quota sessions are named too
        both = replay.compare(r.run_dir, against=r.run_dir)
        self.assertEqual(len(both["control_quota"]), 1)

    def test_cli_run_is_a_dry_run_without_yes(self):
        env = self.env()
        ok_canary(env)
        before = snapshot(self.records)
        out = io.StringIO()
        plan_file = os.path.join(self.tmp, "plan.json")
        self.assertEqual(cli.main(["replay", "plan", "--json", plan_file], environ=env, out=out), 0, out.getvalue())
        out = io.StringIO()
        rc = cli.main(["replay", "run", "--plan", plan_file, "--run-id", "dry"], environ=env, out=out)
        self.assertEqual(rc, 0, out.getvalue())
        self.assertIn("dry run", out.getvalue())
        self.assertIn("variant none: applies to 2 of 2 session(s)", out.getvalue())
        # 1.2.0 RV1: the dry run runs the variant's transform on a temp copy — free, and it says where it does not apply
        out = io.StringIO()
        rc = cli.main(["replay", "run", "--plan", plan_file, "--run-id", "dry", "--variant", "role-text-v2"],
                      environ=env, out=out)
        self.assertEqual(rc, 0, out.getvalue())
        self.assertIn("| skip: variant: role-text-v2: a role session of stage 3+ only |", out.getvalue())
        self.assertIn("variant role-text-v2: applies to 0 of 2 session(s)", out.getvalue())
        self.assertEqual(os.listdir(os.path.join(self.w.engine_home, *replay.TMP_DIR)), [], "the temp copy is gone")
        self.assertFalse(os.path.exists(os.path.join(self.w.engine_home, "replay")))
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.leftovers(), ([], []))
        self.assertEqual(snapshot(self.records), before)
        # refused: an output under the records, an unknown variant, no canary record
        out = io.StringIO()
        self.assertEqual(cli.main(["replay", "plan", "--json", os.path.join(self.records, "x.json")], environ=env,
                                  out=out), 4, out.getvalue())
        self.assertEqual(cli.main(["replay", "run", "--variant", "nope"], environ=env, out=io.StringIO()), 4)

    def test_no_canary_record_refuses_the_run(self):
        r = replay.Runner(self.env(), claude_bin=fakes.FAKE_CLAUDE, plugin_root=W.PLUGIN_ROOT, records=self.records)
        with self.assertRaises(replay.ReplayError):
            r.run(self.plan()["items"])
        self.assertEqual(self.calls(), [])


class LeaderRecord(unittest.TestCase):
    """The real leader with the fake claude records a done-gate; the replay gets the same schema and system prompt."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        # a valid repository config at the base (the leader tests give theirs in the request; a replay reads it there)
        with mock.patch.dict(a_layout.BASE_FILES, {".claude/guild/config.json": json.dumps(TL.CONFIG) + "\n"}):
            self.w = TL.done_gate_world(self._tmp.name)
        res = TL.leader.call(self.w.request(SR.DONE_GATE.value, "check", "done", scenarios=["l-done-gate-approve.json"]))
        self.assertEqual(res.answer, "approve")
        self.lay = self.w.lay
        self.records = self.lay.ep.records
        self.folder = self.lay.ep.attempt_dir("done", 1)

    def tearDown(self):
        self._tmp.cleanup()

    def env(self, scenarios=(), log=None):
        """The leader's own environment (no CLAUDE_CONFIG_DIR: <home>/.claude, so the canary account is the
        recorded one)."""
        os.makedirs(os.path.join(self.lay.home, ".claude"), exist_ok=True)
        return self.lay.env(scenarios=scenarios, log=log)

    def test_recompute_equals_the_recorded_answer_schema(self):
        with open(os.path.join(self.folder, "in", "leader-input.json"), encoding="utf-8") as f:
            inp = json.load(f)
        with open(os.path.join(self.folder, "result-schema.json"), encoding="utf-8") as f:
            recorded = f.read()
        self.assertEqual(render.json_schema_text(replay.recompute_leader_schema(inp)), recorded)
        item = replay.candidate("acme/app", 42, "runs/done/1", self.folder)
        self.assertEqual((item["kind"], item["situation"], item["original"]["answer"]),
                         (replay.KIND_LEADER, SR.DONE_GATE.value, "approve"))
        rb = replay.rebuild(item, self.lay.repo.path, environ=self.env())
        self.assertEqual((rb.skip, rb.schema_source, rb.differences), (None, "recorded", []))
        self.assertEqual(replay.rebuilt_instruction(item, rb.brief, rb.instruction, rb.brief["in_dir"], rb.config),
                         rb.brief["instruction"], "1.2.0 RV1: today's leader record is written again byte for byte")

    def test_rebuilt_variants_start_from_today_s_text(self):
        """1.2.0 RV1: a leader record of an older text — the control `rebuilt` and a leader text variant get today's
        frame and task (Runner.prepare), the recorded call part kept."""
        path = os.path.join(self.folder, "brief.json")
        with open(path, encoding="utf-8") as f:
            b = json.load(f)
        today = b["instruction"]
        b["instruction"] = today.replace("of the Guild engine", "of the gx engine (the experimental Guild)", 1)  # old-channel: an older engine's frame
        self.assertNotEqual(b["instruction"], today)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(b, f)
        item = replay.candidate("acme/app", 42, "runs/done/1", self.folder)
        for variant in (replay_variants.REBUILT_CONTROL, replay_variants.NONE):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as tmp:
                r = replay.Runner(self.env(), variant=variant, records=self.records,
                                  checkouts={"acme/app": self.lay.repo.path})
                row, got = r.prepare(1, item, os.path.join(tmp, "1"))
                self.assertIsNotNone(got, row)
                text = got[0]["instruction"].replace(os.path.join(tmp, "1", "in"), os.path.join(self.folder, "in"))
                self.assertEqual(text, today if variant != replay_variants.NONE else b["instruction"])
                self.assertEqual(replay.REBUILT_DIFFERENCE in got[1].differences, variant != replay_variants.NONE)

    def test_replay_and_compare(self):
        before = snapshot(self.records)
        log = os.path.join(self.lay.tmp, "replay-log")
        env = self.env(["l-done-gate-approve.json"], log=log)
        ok_canary(env)
        p = replay.plan(self.records, environ=env, checkouts={"acme/app": self.lay.repo.path})
        self.assertEqual([it["kind"] for it in p["items"]], [replay.KIND_LEADER])
        r = replay.Runner(env, claude_bin=fakes.FAKE_CLAUDE, plugin_root=self.lay.plugin_root, records=self.records,
                          checkouts={"acme/app": self.lay.repo.path}, run_id="lead")
        rep = r.run(p["items"])
        self.assertEqual(rep["sessions"][0]["status"], "done", rep)
        argv = fakes.claude_calls(log)[0]["argv"]
        orig = self.w.calls()[0]["argv"]
        for flag in ("--json-schema", "--append-system-prompt", "--model", "--effort", "--max-budget-usd"):
            self.assertEqual(argv[argv.index(flag) + 1], orig[orig.index(flag) + 1], flag)
        self.assertEqual(argv[argv.index("-p") + 1],
                         orig[orig.index("-p") + 1].replace(os.path.join(self.folder, "in"),
                                                            os.path.join(r.run_dir, "sessions", "1", "in")))
        diffs = rep["sessions"][0]["differences"]
        self.assertIn("cwd (always)", diffs)
        self.assertEqual([d for d in diffs if not d.endswith("(always)")], [])   # same model, schema, prompt, CLI
        cmp = replay.compare(r.run_dir)
        a = cmp["groups"]["run-vs-original"]["aggregate"]
        self.assertEqual((a["same"], a["ac"]), ([1, 1], [2, 2]))
        self.assertEqual(snapshot(self.records), before)
        self.assertEqual([n for n in os.listdir(os.path.dirname(self.lay.repo.path)) if ".gld-replay-" in n], [])


class CompareTables(unittest.TestCase):
    def test_finding_hit_window(self):
        f = {"file": "a.dart", "line": 100}
        self.assertTrue(replay.finding_hit(f, [{"file": "a.dart", "line": 110}]))
        self.assertTrue(replay.finding_hit(f, [{"file": "a.dart", "line": 90}]))
        self.assertFalse(replay.finding_hit(f, [{"file": "a.dart", "line": 111}]))
        self.assertFalse(replay.finding_hit(f, [{"file": "b.dart", "line": 100}]))
        self.assertTrue(replay.finding_hit({"file": "a.dart", "line": None}, [{"file": "a.dart", "line": 5}]))
        self.assertTrue(replay.finding_hit(f, [{"file": "a.dart", "line": None}]))

    def test_leader_decision_includes_the_rerun_step(self):
        base = {"answer": "rerun", "step": "fix", "ac_verdicts": [{"ac": 1, "status": "met"}, {"ac": 2, "status": "unmet"}],
                "discoveries": [{"id": "D1"}, {"id": "D2"}]}
        other = {"answer": "rerun", "step": "test", "ac_verdicts": [{"ac": 1, "status": "met"}, {"ac": 2, "status": "met"}],
                 "discoveries": [{"id": "D1"}]}
        m = replay.compare_session(replay.KIND_LEADER, base, other)
        self.assertFalse(m["same"])
        self.assertEqual(m["decision"], ["rerun:fix", "rerun:test"])
        self.assertEqual((m["ac"], m["discoveries"]), ([1, 2], [1, 2]))
        self.assertTrue(replay.compare_session(replay.KIND_LEADER, base, dict(other, step="fix"))["same"])
        missing = replay.compare_session(replay.KIND_JUDGE, {"verdict": "pass"}, None)
        self.assertEqual((missing["same"], missing["other_missing"]), (False, True))

    def test_effective_judge_decision_is_the_engines(self):
        """word_app #2132 review-tests (d6s2): the replay wrote verdict pass with test-quality fail — the engine
        blocks it (results.review_rules), so it agrees with the original's block; raw still differs."""
        brief = {"issue": 7, "checks": ["test-quality", "test-change-review"], "rule_checks": ["test-change-review"]}
        facts = {"changed_files": [{"path": "src/app.py"}], "outcome": {"status": "pending", "code": "check-failed",
                                                                       "detail": "required-check-fail"}}

        def res(verdict, tq="pass", tcr="pass", **kw):
            r = review(verdict=verdict)
            r["checks"] = [{"id": "test-quality", "result": tq, "note": ""},
                           {"id": "test-change-review", "result": tcr, "note": ""}]
            r.update(kw)
            return r
        eff = lambda r: replay.effective(replay.KIND_JUDGE, r, brief, facts)          # noqa: E731
        self.assertEqual(eff(res("pass")), "pass")
        self.assertEqual(eff(res("pass", tq="fail")), "block")
        self.assertEqual(eff(res("block")), "block")
        self.assertEqual(eff(res("pass", tcr="n/a")), "output-format:required-check-na")
        self.assertEqual(eff(res("pass", reviewed=[])), "output-format:empty-reviewed")
        self.assertEqual(eff(res("block", status="blocked")), "blocked")
        self.assertEqual(eff(res("pass", checks=[{"id": "test-quality", "result": "pass"}])),
                         "output-format:missing-check")
        no_verdict = res("pass")
        del no_verdict["verdict"]
        self.assertEqual(eff(no_verdict), "output-format:result-schema")
        self.assertIsNone(eff(None))
        # no brief: the result's own check ids
        self.assertEqual(replay.effective(replay.KIND_JUDGE, res("pass", tq="fail")), "block")
        # a writer / a leader: the raw decision
        self.assertEqual(replay.effective(replay.KIND_WRITER, {"status": "done"}, brief, facts), "done")
        self.assertEqual(replay.effective(replay.KIND_LEADER, {"answer": "rerun", "step": "fix"}), "rerun:fix")
        # the recorded outcome
        rec = lambda o: replay.recorded_effective(replay.KIND_JUDGE, {"outcome": o})  # noqa: E731
        self.assertEqual(replay.recorded_effective(replay.KIND_JUDGE, facts), "block")
        self.assertEqual(rec({"status": "failed", "code": "check-failed", "detail": "verdict-block"}), "block")
        self.assertEqual(rec({"status": "done", "code": None}), "pass")
        self.assertEqual(rec({"status": "blocked", "code": None}), "blocked")
        self.assertEqual(rec({"status": "pending", "code": "output-format", "detail": "missing-check"}),
                         "output-format:missing-check")
        self.assertEqual(rec({"status": "needs_leader", "code": None}), None)          # an older engine: recompute
        self.assertIsNone(replay.recorded_effective(replay.KIND_JUDGE, {}))
        self.assertIsNone(replay.recorded_effective(replay.KIND_LEADER, {"outcome": {"status": "done"}}))
        # compare_session: effective decisions counted, raw beside them
        m = replay.compare_session(replay.KIND_JUDGE, res("block", tq="fail"), res("pass", tq="fail"), brief=brief,
                                   facts=facts, base_effective="block")
        self.assertEqual((m["decision"], m["same"], m["raw"], m["same_raw"]),
                         (["block", "block"], True, ["block", "pass"], False))
        agg = replay.aggregate([{"m": m, "cost": [None, None], "turns": [None, None]}])
        self.assertEqual((agg["same"], agg["same_raw"]), ([1, 1], [0, 1]))

    def test_plan_tags_the_engines_block(self):
        """plan: a review the engine blocked (verdict pass, a required check fail) is tagged block (always kept)."""
        with tempfile.TemporaryDirectory() as tmp:
            r = review(verdict="pass")
            r["checks"][0]["result"] = "fail"

            def item(result, fx):
                for name, v in (("brief.json", {"session": {"model": "m"}, "instruction": "i", "step": "review-tests",
                                                "result_kind": "review", "checks": ["test-quality"]}),
                                ("result.json", result), ("facts.json", fx)):
                    with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                        json.dump(v, f)
                return replay.candidate("o/r", 7, "runs/review-tests/1", tmp)
            self.assertEqual(item(r, {})["tags"], ["block"])                                   # recomputed
            self.assertEqual(item(review(), {"outcome": {"status": "pending", "code": "check-failed",
                                                         "detail": "required-check-fail"}})["tags"], ["block"])
            self.assertEqual(item(review(), {})["tags"], [])

    def test_compare_reads_the_recorded_brief_and_facts(self):
        """compare: the original's effective decision is the one its facts.json recorded; the replay's is computed
        on the recorded brief's checks; the recorded folder is only read."""
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "records", "o", "r", "7", "runs", "review-tests", "1")
            run = os.path.join(tmp, "replay", "x")
            os.makedirs(src)
            os.makedirs(os.path.join(run, "sessions", "1"))
            orig = review(verdict="block")
            orig["checks"][0]["result"] = "fail"
            again = review(verdict="pass")
            again["checks"][0]["result"] = "fail"
            files = {os.path.join(src, "brief.json"): {"issue": 7, "checks": ["test-quality"], "rule_checks": []},
                     os.path.join(src, "facts.json"): {"outcome": {"status": "pending", "code": "check-failed",
                                                                   "detail": "required-check-fail"}},
                     os.path.join(run, "run.json"): {"run_id": "x", "variant": "none",
                                                     "sessions": [{"n": 1, "id": "o/r#7/runs/review-tests/1"}]},
                     os.path.join(run, "sessions", "1", "replay.json"): {"n": 1, "source": src, "kind": "judge",
                                                                         "step": "review-tests", "status": "done"},
                     os.path.join(run, "sessions", "1", "result.json"): again,
                     os.path.join(run, "sessions", "1", "original-result.json"): orig}
            for p, v in files.items():
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(v, f)
            before = snapshot(os.path.join(tmp, "records"))
            cmp = replay.compare(run)
            a = cmp["groups"]["run-vs-original"]["aggregate"]
            self.assertEqual((a["same"], a["same_raw"]), ([1, 1], [0, 1]))
            self.assertTrue(cmp["pass"]["verdict"])
            md = replay.compare_markdown(cmp)
            self.assertIn("| run-vs-original | 1 | 1/1 (100%) | 1 |", md)
            self.assertIn(f"| {src} | block → block | 예 | block → pass (다름) |", md)
            # the control (another replay) vs the run: both computed on the recorded brief
            both = replay.compare(run, against=run)
            self.assertEqual(both["groups"]["run-vs-control"]["aggregate"]["same"], [1, 1])
            self.assertEqual((both["instruction"], both["basis"]), ("recorded", "run-vs-original"))
            # 1.2.0 RV1: a rebuilt run goes with a rebuilt control only, and then the pass reads run-vs-control
            reb = os.path.join(tmp, "replay", "y")
            shutil.copytree(run, reb)
            with open(os.path.join(reb, "run.json"), encoding="utf-8") as f:
                rj = json.load(f)
            with open(os.path.join(reb, "run.json"), "w", encoding="utf-8") as f:
                json.dump(dict(rj, run_id="y", variant="role-text-v2", instruction=replay.INSTRUCTION_REBUILT), f)
            with self.assertRaises(replay.ReplayError):
                replay.compare(reb, against=run)
            with self.assertRaises(replay.ReplayError):
                replay.compare(run, against=reb)
            with open(os.path.join(run, "run.json"), "w", encoding="utf-8") as f:
                json.dump(dict(rj, variant="rebuilt", instruction=replay.INSTRUCTION_REBUILT), f)
            got = replay.compare(reb, against=run)
            self.assertEqual(got["basis"], replay.BASIS_CONTROL)
            self.assertTrue(got["pass"]["verdict"])
            self.assertNotIn("verdict_vs_control", got["pass"])
            md = replay.compare_markdown(got)
            self.assertIn("## 통과 기준 (§4.3, run-vs-control)", md)
            self.assertIn("## 단계별 (run-vs-control)", md)
            self.assertIn("지시문: 오늘 엔진이 기록의 입력으로 다시 쓴 것", md)
            self.assertEqual(replay.compare(reb)["basis"], replay.BASIS_ORIGINAL, "no control: the originals")
            self.assertEqual(snapshot(os.path.join(tmp, "records")), before)

    def test_writer_outputs(self):
        a = "# A\nSee lib/a/b.dart:12 and lib/c.dart, test/x_test.dart.\n"
        b = "lib/a/b.dart then lib/d.dart and test/x_test.dart"
        self.assertEqual(replay.path_refs(a), {"lib/a/b.dart", "lib/c.dart", "test/x_test.dart"})
        self.assertAlmostEqual(replay.jaccard(replay.path_refs(a), replay.path_refs(b)), 2 / 4)
        m = replay.compare_session(replay.KIND_WRITER, {"status": "done"}, {"status": "done"},
                                   {"docs/specs/42/analysis.md": W.ANALYSIS, "docs/specs/42/design.md": a},
                                   {"docs/specs/42/analysis.md": W.ANALYSIS.replace("[must]", "[should]"),
                                    "docs/specs/42/design.md": b})
        self.assertEqual(m["outputs"]["docs/specs/42/analysis.md"]["ac_ids"], [[1], [1]])
        self.assertTrue(m["outputs"]["docs/specs/42/analysis.md"]["ac_same"])
        self.assertEqual(m["outputs"]["docs/specs/42/design.md"]["jaccard"], 0.5)
        agg = replay.aggregate([{"m": m, "cost": [1.0, 2.0], "turns": [3, 5]}])
        self.assertEqual((agg["writer"]["ac_set_same"], agg["writer"]["jaccard_mean"]), ([1, 1], 0.5))

    def test_pass_of_a_rebuilt_run_reads_run_vs_control(self):
        def rows(n_same, n):
            return [{"m": {"same": i < n_same, "other_missing": False, "discoveries": [0, 0]},
                     "cost": [None, None], "turns": [None, None]} for i in range(n)]
        rep = {"basis": replay.BASIS_CONTROL,
               "groups": {"run-vs-original": {"aggregate": replay.aggregate(rows(10, 20))},
                          "control-vs-original": {"aggregate": replay.aggregate(rows(10, 20))},
                          "run-vs-control": {"aggregate": replay.aggregate(rows(19, 20))}}}
        self.assertEqual(replay.passes(rep)["verdict"], True)
        rep["groups"]["run-vs-control"]["aggregate"] = replay.aggregate(rows(18, 20))
        self.assertEqual(replay.passes(rep)["verdict"], False)

    def test_pass_against_the_control_allows_one_session(self):
        def rows(n_same, n):
            return [{"m": {"same": i < n_same, "other_missing": False, "discoveries": [0, 0]},
                     "cost": [None, None], "turns": [None, None]} for i in range(n)]
        rep = {"groups": {"run-vs-original": {"aggregate": replay.aggregate(rows(19, 20))},
                          "control-vs-original": {"aggregate": replay.aggregate(rows(20, 20))}}}
        p = replay.passes(rep)
        self.assertTrue(p["verdict"] and p["verdict_vs_control"])        # 95 % and 0.95 ≥ 1.00 − 1/20
        rep["groups"]["run-vs-original"]["aggregate"] = replay.aggregate(rows(18, 20))
        self.assertFalse(replay.passes(rep)["verdict"])
        self.assertIsNone(replay.passes(rep)["ac"])


class Sample(unittest.TestCase):
    @staticmethod
    def c(group, n, tags=(), version="1.1.13", has_result=True):
        return {"id": f"{group}/{n}", "group": group, "tags": list(tags), "has_result": has_result,
                "plugin_version": version, "created_at": f"2026-12-{n:02d}T00:00:00Z"}

    def test_stratified(self):
        cands = [self.c("done-gate", n, ["rerun"] if n % 2 else []) for n in range(1, 11)]
        cands += [self.c("done-gate", 20, ["escalate"], version="1.0.3")]
        cands += [self.c("review-tests", n, ["block"] if n == 3 else []) for n in range(1, 6)]
        cands += [self.c("qa", 1, has_result=False)]
        picked, tagged = replay.select(cands, limit=8, per_step=4)
        ids = [c["id"] for c in picked]
        # rounds: first pick of every group (one of each tag kind first), then the second …
        self.assertEqual(ids[:2], ["done-gate/9", "review-tests/3"])
        dg = [i for i in ids if i.startswith("done-gate/")]
        self.assertEqual(dg, ["done-gate/9", "done-gate/20", "done-gate/10", "done-gate/8"])   # rerun, escalate, plain
        self.assertEqual(len(picked), 8)
        self.assertEqual(tagged, 3)
        self.assertNotIn("qa/1", ids)                                    # no recorded result: never sampled
        allp, all_tagged = replay.select(cands, limit=8, per_step=4, all_tagged=True)
        self.assertEqual(all_tagged, 7)                                  # 5 rerun + 1 escalate + 1 block


class Variants(unittest.TestCase):
    def test_registry(self):
        self.assertIs(replay_variants.get("none"), replay_variants.none)
        b, d = replay_variants.get("effort:high")({"session": {"effort": "low"}}, "/x/in")
        self.assertEqual((b["session"]["effort"], d), ("high", "/x/in"))
        for bad in ("nope", "model:", "Model:opus", "model:a b"):
            with self.assertRaises(replay_variants.VariantError):
                replay_variants.get(bad)
        self.assertEqual(replay_variants.slug("model:claude-opus-5-5"), "model-claude-opus-5-5")

    def test_slim_review_diff(self):
        """1.2.0 D6s: a recorded review role session with in/review.diff as the engine gives it with
        features.slim-review-diff on — policy.reviewdiff.leave_out of the recorded text (a non-UTF-8 byte kept).
        D6s2: the documents of the session's brief.inputs only (the driver's step inputs); the evidence it is not
        given stays."""
        from gxengine.policy import reviewdiff
        diff = (b"diff --git a/docs/specs/7/analysis.md b/docs/specs/7/analysis.md\nnew file mode 100644\n"
                b"--- /dev/null\n+++ b/docs/specs/7/analysis.md\n@@ -0,0 +1,2 @@\n+AC 1\n+AC 2\n"
                b"diff --git a/docs/specs/7/execute-evidence.md b/docs/specs/7/execute-evidence.md\n"
                b"new file mode 100644\n--- /dev/null\n+++ b/docs/specs/7/execute-evidence.md\n@@ -0,0 +1 @@\n"
                b"+$ make test: 3 passed\n"
                b"diff --git a/src/a.py b/src/a.py\n--- a/src/a.py\n+++ b/src/a.py\n@@ -1 +1 @@\n-x = 1\n+x = '\xff'\n")
        brief = {"kind": "role", "issue": 7, "checks": ["design-conformance"], "in_files": ["review.diff", "issue.md"],
                 "inputs": ["/rec/7/runs/review-design/1/in/review.diff", "docs/specs/7/analysis.md",
                            "/rec/7/runs/review-design/1/in/issue.md"],
                 "instruction": "Review."}
        with tempfile.TemporaryDirectory() as tmp:
            in_dir = os.path.join(tmp, "in")
            os.makedirs(in_dir)
            path = os.path.join(in_dir, "review.diff")
            with open(path, "wb") as f:
                f.write(diff)
            self.assertIn("slim-review-diff", replay_variants.names())
            b, d = replay_variants.get("slim-review-diff")(dict(brief), in_dir)
            self.assertEqual((b, d), (brief, in_dir), "only the in/ file changes")
            with open(path, "rb") as f:
                got = f.read()
            want = reviewdiff.leave_out(diff.decode("utf-8", "surrogateescape"), 7, {"docs/specs/7/analysis.md"})
            self.assertEqual(got, want.encode("utf-8", "surrogateescape"))
            self.assertTrue(got.startswith(b"Left out of this diff: this Issue's documents under docs/specs/7/"))
            self.assertIn(b"  docs/specs/7/analysis.md: +2 -0 (new)\n", got)
            self.assertNotIn(b"diff --git a/docs/specs/7/analysis.md", got)
            self.assertIn(b"diff --git a/docs/specs/7/execute-evidence.md", got)
            self.assertIn(b"+$ make test: 3 passed\n", got)
            self.assertTrue(got.endswith(b"+x = '\xff'\n"))
            with self.assertRaises(replay_variants.VariantError):           # nothing left to leave out
                replay_variants.slim_review_diff(dict(brief), in_dir)
            with open(path, "wb") as f:
                f.write(diff)
            for odd in (dict(brief, kind="leader"), dict(brief, in_files=["issue.md"]), dict(brief, checks=[]),
                        dict(brief, checks=["design-conformance", "repo-own-check"]),
                        dict(brief, inputs=["/rec/7/runs/review-design/1/in/review.diff"]),   # no document input
                        {k: v for k, v in brief.items() if k != "inputs"}):
                with self.subTest(odd=odd), self.assertRaises(replay_variants.VariantError):
                    replay_variants.slim_review_diff(odd, in_dir)
            os.remove(path)
            with self.assertRaises(replay_variants.VariantError):
                replay_variants.slim_review_diff(dict(brief), in_dir)


class LocalProvider(unittest.TestCase):
    """1.5.6 L2 A4 (v153/l2-local-llm-stage2-design.md §3.7 A4): the variant provider:local — a recorded judge session
    of a local review seat on the fake Ollama + fake claude, under the heavy-run lock for the whole run, the model
    unloaded after every session, the seat columns of compare. The records stay byte for byte."""

    MODEL = "gld-review"
    DIGEST = "e" * 64

    setUp = DriverRecords.setUp
    tearDown = DriverRecords.tearDown
    env = DriverRecords.env
    calls = DriverRecords.calls
    leftovers = DriverRecords.leftovers
    copy_issue = DriverRecords.copy_issue
    edit_brief = DriverRecords.edit_brief

    def seat_records(self, prompt_tokens=40000):
        """The stage-1 Issue copied to old-records with its review attempt as the local seat review-tests (folder
        and brief), the original stream's largest turn `prompt_tokens`."""
        old = self.copy_issue()
        os.rename(os.path.join(old, "runs", "review"), os.path.join(old, "runs", "review-tests"))
        folder = os.path.join(old, "runs", "review-tests", "1")
        self.edit_brief(folder, step="review-tests")
        with open(os.path.join(folder, "stream.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"type": "assistant", "message": {"id": "m1", "content": [], "usage": {
                "input_tokens": 100, "cache_read_input_tokens": prompt_tokens - 100, "output_tokens": 30}}}) + "\n")
        return os.path.join(self.tmp, "old-records"), folder

    def llm_json(self, srv, **review):
        smoke = {"at": "2026-12-22T00:00:00Z", "ok": True, "cli_version": "2.1.323", "model_digest": self.DIGEST}
        r = dict(localprovider.default_review(), enabled=True, num_ctx=65536, model_digest=self.DIGEST, smoke=smoke)
        r.update(review)
        home = self.w.engine_home
        with open(llmtasks.config_path(home), "w", encoding="utf-8") as f:
            json.dump({"format": 1, "base_url": srv.url, "review": r}, f)

    def server(self):
        srv = FakeOllama()
        srv.models.append({"name": self.MODEL, "model": self.MODEL, "digest": self.DIGEST, "size": 1})
        return srv

    def local_scenario(self, name, structured, prompt=20000, output=50, messages=False, block=None):
        path = os.path.join(self.tmp, name)
        events = [{"type": "system", "subtype": "init", "session_id": "s", "tools": [], "model": "m"},
                  {"type": "assistant", "message": {"id": "a1", "content": [], "usage": {
                      "input_tokens": prompt, "output_tokens": output}}},
                  {"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "total_cost_usd": 0.7,
                   "usage": {}}]
        if block:                                       # 1.5.8 T: the model's thinking in the stream
            events[1:1] = [{"type": "assistant", "message": {"id": "a0", "content": [
                {"type": "thinking", "thinking": block, "signature": ""}]}}]
        actions = [{"at": "start", "op": "messages", "path": path + ".answer"}] if messages else []   # 1.5.8 T
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"format": 1, "events": events, "init_from_argv": True, "structured_output": structured,
                       "actions": actions}, f)
        return path

    def local_runner(self, records, scenarios=(), env=None, **kw):
        self.runs = getattr(self, "runs", 0) + 1
        self.log = os.path.join(self.tmp, f"fake-claude-log-{self.runs}")
        env = env or self.env(scenarios)
        ok_canary(env)
        return replay.Runner(env, claude_bin=fakes.FAKE_CLAUDE, plugin_root=W.PLUGIN_ROOT, records=records,
                             checkouts={"acme/app": self.w.repo.path}, out=io.StringIO(),
                             **dict({"variant": replay_variants.LOCAL_PROVIDER}, **kw))

    def unloads(self, srv):
        return [r for r in srv.requests if r == ("POST", "/api/chat", localprovider.unload_body(self.MODEL))]

    def lock_free(self):
        fd = os.open(pathsmod.heavy_run_lock(self.w.engine_home), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
        finally:
            os.close(fd)

    def test_a_local_run_holds_the_lock_unloads_and_compares_per_seat(self):
        records, folder = self.seat_records()
        before = snapshot(records)
        items = replay.plan(records, environ=self.env(), checkouts={"acme/app": self.w.repo.path})["items"]
        self.assertEqual(sorted(it["step"] for it in items), ["analyze", "review-tests"])
        held = []
        real = sessionmod.run_session

        def watched(*a, **kw):
            held.append(not self.lock_free())
            return real(*a, **kw)
        with self.server() as srv:
            self.llm_json(srv)
            scn = self.local_scenario("local-pass.json", review(verdict="pass"))
            r = self.local_runner(records, [scn, scn], run_id="local")
            judge = [it for it in items if it["step"] == "review-tests"][0]
            with mock.patch.object(replay.session, "run_session", watched):
                rep = r.run(items + [dict(judge)])            # the seat twice: one unload after each session
            unloads = self.unloads(srv)
        st = {s["n"]: s for s in rep["sessions"]}
        writer_n = 1 + [it["step"] for it in items].index("analyze")
        self.assertEqual(st[writer_n]["status"], "skip: variant: provider:local: ineligible-step: analyze is no local "
                                                 "writer seat")                 # 1.5.8 R3: test-cases is the one
        done = [s for s in rep["sessions"] if s["status"] == "done"]
        self.assertEqual(len(done), 2, rep["sessions"])
        self.assertEqual(held, [True, True], "the heavy-run lock is the run's during every session")
        self.assertTrue(self.lock_free(), "and let go at the end")
        self.assertEqual(len(unloads), 2)
        for s in done:
            self.assertIsNone(s["cost_usd"])
            self.assertEqual(s["unload"], "ok")
            self.assertEqual((s["local"]["num_ctx"], s["local"]["code"], s["local"]["prompt_tokens_max"]),
                             (65536, None, 20000))
            self.assertEqual(s["local"]["cli_cost_usd"], 0.7)
            self.assertLessEqual(s["local_estimate"]["tokens"], s["local_estimate"]["limit"])
        self.assertEqual(rep["spent_usd"], 0.0)
        self.assertEqual((rep["local"]["model"], rep["local"]["model_digest"], rep["local"]["num_ctx"]),
                         (self.MODEL, self.DIGEST, 65536))
        for call in self.calls():
            argv, env = call["argv"], call["env"]
            self.assertEqual(argv[argv.index("--model") + 1], self.MODEL)
            self.assertEqual(argv[argv.index("--effort") + 1], defaults.LOCAL_REVIEW_EFFORT)
            self.assertEqual(env["ANTHROPIC_BASE_URL"], srv.url)
            self.assertEqual(env["CLAUDE_CONFIG_DIR"], localprovider.config_dir(self.w.engine_home))
        self.assertEqual(len(self.calls()), 2)
        self.assertEqual(self.leftovers(), ([], []))
        self.assertEqual(snapshot(records), before, "the records are read only")
        with open(os.path.join(r.run_dir, "sessions", str(1 + items.index(judge)), "brief.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["session"]["provider"], "local")
        cmp = replay.compare(r.run_dir)
        a = cmp["seats"]["aggregate"]
        self.assertEqual((a["started"], a["completed"], a["overflow"]), (1, [1, 1], 0))   # one source, two rows: by source
        self.assertEqual(sorted(cmp["seats"]["by_step"]), ["review-tests"])
        self.assertEqual(sorted(cmp["seats"]["by_band"]), ["≤64k"])
        self.assertEqual(cmp["seats"]["sessions"][0]["prompt_tokens"], 40000)
        self.assertEqual((cmp["seats"]["sessions"][0]["orig"], cmp["seats"]["sessions"][0]["replay"]), ("pass", "pass"))
        self.assertEqual(a["wrong_block"], [0, 1])
        self.assertEqual(a["judge"], {"completion": True, "block_agree": None, "wrong_block": True, "time": True})
        md = replay.compare_markdown(cmp)
        self.assertIn("## 리뷰 좌석·문맥 구간 (judge, 원본 대비 — §4.3 1–5)", md)
        self.assertIn("### 좌석 × 구간", md)
        self.assertIn("| review-tests · ≤64k | 1 | 1 | 1/1 (100%) | 0 |", md)
        self.assertEqual(snapshot(records), before)

    def test_thinking_off_of_llm_json_reaches_the_local_sessions(self):
        """1.5.8 R1: llm.json review.thinking off → every session of the run gets the CLI's MAX_THINKING_TOKENS 0
        (argv as with on); run.json `local.thinking` says which; a smoke of thinking on is stale for it. 1.5.8 T: off
        runs each session behind the thinking relay — the (fake) CLI's request reaches the server with thinking
        disabled, with on unchanged; the row keeps the relay's counts and run.json `thinking_means` relay; a smoke of
        thinking off by the env alone (R1) is stale."""
        records, _ = self.seat_records()
        items = [it for it in replay.plan(records, environ=self.env(), checkouts={"acme/app": self.w.repo.path})["items"]
                 if it["step"] == "review-tests"]
        argvs = {}
        with self.server() as srv:
            for thinking in ("on", "off"):
                self.llm_json(srv, thinking=thinking, smoke=dict(
                    {"at": "2026-12-22T00:00:00Z", "ok": True, "cli_version": "2.1.323", "model_digest": self.DIGEST,
                     "thinking": thinking}, **({"thinking_means": "relay"} if thinking == "off" else {})))
                r = self.local_runner(records, [self.local_scenario(f"t-{thinking}.json", review(), messages=True)],
                                      run_id=f"think-{thinking}")
                rep = r.run(items)
                self.assertEqual((rep["sessions"][0]["status"], rep["local"]["thinking"]), ("done", thinking))
                self.assertEqual(rep["local"].get("thinking_means"), "relay" if thinking == "off" else None)
                call = self.calls()[-1]
                argvs[thinking] = call["argv"]
                self.assertEqual(call["env"].get("MAX_THINKING_TOKENS"), "0" if thinking == "off" else None)
                self.assertEqual(call["env"]["ANTHROPIC_BASE_URL"] == srv.url, thinking == "on")
                sent = [b for m, p, b in srv.requests if m == "POST" and p.startswith("/v1/messages")][-1]
                self.assertEqual(sent.get("thinking"), {"type": "disabled"} if thinking == "off" else None)
                with open(os.path.join(r.run_dir, "sessions", "1", "replay.json"), encoding="utf-8") as f:
                    loc = json.load(f)["local"]
                self.assertEqual((loc["thinking"], loc.get("relay"), loc.get("thinking_seen")),
                                 (thinking, {"requests": 1, "disabled": 1, "errors": 0},
                                  {"tokens": 0, "blocks": 0, "chars": 0}) if thinking == "off" else (thinking, None, None))
                if thinking == "off":
                    self.assertEqual(replay.compare(r.run_dir)["thinking_off"],
                                     {"started": 1, "unread": 0, "thought": [], "blocks": 0, "chars": 0, "relayed": 1})
                else:
                    self.assertNotIn("thinking_off", replay.compare(r.run_dir))
            self.llm_json(srv, thinking="off")                  # the smoke ran with thinking on
            with self.assertRaisesRegex(replay.ReplayError, "smoke-stale: smoke with thinking on, today off"):
                self.local_runner(records, run_id="think-stale").run(items)
            self.llm_json(srv, thinking="off", smoke={"at": "2026-12-22T00:00:00Z", "ok": True, "cli_version": "2.1.323",
                                                      "model_digest": self.DIGEST, "thinking": "off"})
            with self.assertRaisesRegex(replay.ReplayError, "smoke with thinking off by the env alone, today relay"):
                self.local_runner(records, run_id="think-r1").run(items)
            self.llm_json(srv, thinking="off", smoke={"at": "2026-12-22T00:00:00Z", "ok": True, "cli_version": "2.1.323",
                                                      "model_digest": self.DIGEST, "thinking": "off",
                                                      "thinking_means": "relay"})
            r = self.local_runner(records, [self.local_scenario("t-leak.json", review(), messages=True, block="hm")],
                                  run_id="think-leak")
            r.run(items)                                    # a model that thinks anyway: said at once, kept in the row
            self.assertIn("⚠ thinking off but session 1 thought: 1 blocks · 2 chars", r.out.getvalue())
            self.assertEqual(replay.compare(r.run_dir)["thinking_off"]["thought"][0]["chars"], 2)
        self.assertEqual(len(argvs["on"]), len(argvs["off"]))
        self.assertEqual(argvs["on"][argvs["on"].index("--model"):argvs["on"].index("--max-budget-usd")],
                         argvs["off"][argvs["off"].index("--model"):argvs["off"].index("--max-budget-usd")])

    def test_overflow_and_runaway_are_seat_codes(self):
        records, _ = self.seat_records(prompt_tokens=90000)
        items = [it for it in replay.plan(records, environ=self.env(), checkouts={"acme/app": self.w.repo.path})["items"]
                 if it["step"] == "review-tests"]
        with self.server() as srv:
            self.llm_json(srv)
            for name, kw, code in (("over", {"prompt": 63000}, localprovider.CODE_OVERFLOW),
                                   ("run", {"output": 9000}, localprovider.CODE_RUNAWAY)):
                with self.subTest(code=code):
                    r = self.local_runner(records, [self.local_scenario(f"{name}.json", review(), **kw)],
                                          run_id=f"local-{name}")
                    rep = r.run(items)
                    self.assertEqual(rep["sessions"][0]["status"], f"no-result: {code}")
                    self.assertEqual(rep["sessions"][0]["local"]["code"], code)
                    self.assertEqual(rep["sessions"][0]["unload"], "ok")
                    a = replay.compare(r.run_dir)["seats"]
                    self.assertEqual((a["aggregate"]["completed"], a["aggregate"]["codes"]), ([0, 1], {code: 1}))
                    self.assertEqual(sorted(a["by_band"]), ["≤96k"])
                    self.assertFalse(a["aggregate"]["judge"]["completion"])
            self.assertEqual(len(self.unloads(srv)), 2)

    def test_the_size_and_the_seats_of_llm_json_skip_before_the_start(self):
        records, folder = self.seat_records()
        with open(os.path.join(folder, "in", "big.md"), "w", encoding="utf-8") as f:
            f.write("x" * 40000)                    # ≈ 12.5k tokens + 12k > 0.6 × 32768
        items = [it for it in replay.plan(records, environ=self.env(), checkouts={"acme/app": self.w.repo.path})["items"]
                 if it["step"] == "review-tests"]
        with self.server() as srv:
            self.llm_json(srv, num_ctx=32768)
            r = self.local_runner(records, run_id="local-size")
            rep = r.run(items)
            row = rep["sessions"][0]
            self.assertTrue(row["status"].startswith("skip: variant: ineligible-size: about "), row["status"])
            self.assertGreater(row["local_estimate"]["tokens"], row["local_estimate"]["limit"])
            self.assertEqual(row["local_estimate"]["limit"], int(0.6 * 32768))
            self.llm_json(srv, steps=["qa"])
            r2 = self.local_runner(records, run_id="local-step")
            self.assertTrue(r2.run(items)["sessions"][0]["status"].startswith(
                "skip: variant: ineligible-step: review-tests is not in llm.json review.steps"))
            self.assertEqual(self.unloads(srv), [], "no session, nothing to unload")
        self.assertEqual(self.calls(), [])
        a = replay.compare(r.run_dir)["seats"]["aggregate"]
        self.assertEqual((a["started"], a["skips"]), (0, {"size": 1, "step": 0, "other": 0}))
        # the dry run tells it too, and expects no money
        dry = r.dry_run(items)
        self.assertTrue(dry[0]["variant_status"].startswith("skip: variant: ineligible-size"))
        self.assertEqual(dry[0]["expected_usd"], 0.0)

    def test_the_size_ratio_of_llm_json(self):
        """1.5.8 R1: llm.json review.size_ratio (0.5–0.8) — the size check's share of num_ctx: a session above
        0.6 × num_ctx starts at 0.75; the row keeps `ratio` and its limit, the skip names the ratio, slim_fit /
        compare count with the rows' ratio, run.json `local.size_ratio`."""
        records, folder = self.seat_records()
        items = [it for it in replay.plan(records, environ=self.env(), checkouts={"acme/app": self.w.repo.path})["items"]
                 if it["step"] == "review-tests"]
        with self.server() as srv:
            self.llm_json(srv, num_ctx=32768)
            base = self.local_runner(records, run_id="ratio-base").dry_run(items)[0]["local_estimate"]["tokens"]
            want = int(0.7 * 32768)                             # between 0.6 and 0.75 of the window
            self.assertLess(base, want)
            with open(os.path.join(folder, "in", "big.md"), "w", encoding="utf-8") as f:
                f.write("x" * int((want - base) * 3.2))
            row = self.local_runner(records, run_id="ratio-06").dry_run(items)[0]
            self.assertTrue(row["variant_status"].startswith("skip: variant: ineligible-size: about "), row)
            self.assertIn("(0.6 × num_ctx)", row["variant_status"])
            self.assertEqual((row["local_estimate"]["ratio"], row["local_estimate"]["limit"]), (0.6, int(0.6 * 32768)))
            self.llm_json(srv, num_ctx=32768, size_ratio=0.75)
            r = self.local_runner(records, [self.local_scenario("ratio.json", review())], run_id="ratio-075")
            row = r.dry_run(items)[0]
            self.assertEqual(row["variant_status"], replay.VARIANT_APPLIES, row)
            self.assertEqual((row["local_estimate"]["ratio"], row["local_estimate"]["limit"]), (0.75, int(0.75 * 32768)))
            rep = r.run(items)
        self.assertEqual((rep["sessions"][0]["status"], rep["local"]["size_ratio"]), ("done", 0.75))
        fit = {"num_ctx": 32768, "tokens": want, "ratio": 0.75, "unslimmed": {"tokens": want + 9000}}
        got = replay.slim_fit([{"slim": {"applied": True}, "local_estimate": fit}])
        self.assertEqual(got, {"sessions": 1, "applied": 1, "ratio": 0.75, "fit_before": 0, "fit_after": 1})
        self.assertIn("크기 적합(≤ 0.75 × num_ctx) 전 0/1 → 후 1/1", replay.slim_fit_line(got))
        old = dict(fit, ratio=None)                             # a row before 1.5.8: 0.6
        self.assertEqual(replay.slim_fit([{"slim": {"applied": True}, "local_estimate": old}])["fit_after"], 0)

    def test_the_run_is_refused_before_anything_runs(self):
        records, _ = self.seat_records()
        items = [it for it in replay.plan(records, environ=self.env(), checkouts={"acme/app": self.w.repo.path})["items"]
                 if it["step"] == "review-tests"]
        with self.server() as srv:
            with self.assertRaisesRegex(replay.ReplayError, "no llm.json in the engine home"):
                self.local_runner(records)
            self.llm_json(srv)
            with self.assertRaisesRegex(replay.ReplayError, "GLD_LLM=off"):
                self.local_runner(records, env=dict(self.env(), GLD_LLM="off"))
            self.llm_json(srv, enabled=False)
            with self.assertRaisesRegex(replay.ReplayError, "review.enabled is false"):
                self.local_runner(records)
            for why, review_kw in (("smoke-stale: smoke with another model digest",
                                    {"smoke": {"ok": True, "cli_version": "2.1.323", "model_digest": "f" * 64}}),
                                   ("smoke-stale: smoke with CLI 2.1.1, today 2.1.323",
                                    {"smoke": {"ok": True, "cli_version": "2.1.1", "model_digest": self.DIGEST}}),
                                   ("smoke-stale: no smoke", {"smoke": None})):
                with self.subTest(why=why):
                    self.llm_json(srv, **review_kw)
                    with self.assertRaisesRegex(replay.ReplayError, why):
                        self.local_runner(records, run_id=f"stale-{len(why)}").run(items)
            self.llm_json(srv, lock_wait_s=0.3)
            fd = os.open(pathsmod.heavy_run_lock(self.w.engine_home), os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX)           # an engine's run step holds it
            try:
                r = self.local_runner(records, run_id="busy")
                with self.assertRaisesRegex(replay.ReplayError, "lock-wait: heavy-run lock .* more than 0.3s"):
                    r.run(items)
                self.assertFalse(os.path.exists(r.run_dir), "no run folder")
            finally:
                os.close(fd)
            self.assertEqual(self.unloads(srv), [])
        self.assertEqual(self.calls(), [])

    def whole_diff(self, folder, doc_bytes=30000):
        """The copied record's in/review.diff as an engine with slim off wrote it: the session's input
        docs/specs/42/analysis.md (`doc_bytes` of it; 0: no document at all) and a source change."""
        doc = ""
        if doc_bytes:
            lines = ["+AC line %05d " % i + "x" * 40 for i in range(doc_bytes // 56)]
            doc = ("diff --git a/docs/specs/42/analysis.md b/docs/specs/42/analysis.md\nnew file mode 100644\n"
                   f"--- /dev/null\n+++ b/docs/specs/42/analysis.md\n@@ -0,0 +1,{len(lines)} @@\n" + "\n".join(lines) + "\n")
        with open(os.path.join(folder, "in", "review.diff"), "w", encoding="utf-8") as f:
            f.write(doc + "diff --git a/src/app.py b/src/app.py\n--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1 @@\n"
                          "-x = 1\n+x = 2\n")

    def test_local_with_slim_review_diff_judges_the_size_of_the_slim_input(self):
        """1.5.7: `provider:local+slim-review-diff` — slim-review-diff's transform first, then provider:local's, and
        the size check (local_fit) on the slim input: a review whose whole diff is above 0.6 × num_ctx and whose slim
        one fits runs on the local model (provider:local alone skips it ineligible-size). The dry run counts it
        (slim_fit: applied, fit before → after), run.json / compare name both parts. A session slim-review-diff does
        not apply to is skipped after its size estimate. The records stay byte for byte."""
        records, folder = self.seat_records()
        self.whole_diff(folder)
        before = snapshot(records)
        items = replay.plan(records, environ=self.env(), checkouts={"acme/app": self.w.repo.path})["items"]
        judge_n = 1 + [it["step"] for it in items].index("review-tests")
        with self.server() as srv:
            self.llm_json(srv, num_ctx=32768)
            alone = self.local_runner(records, run_id="alone").dry_run(items)[judge_n - 1]
            self.assertTrue(alone["variant_status"].startswith("skip: variant: ineligible-size"), alone)
            self.assertNotIn("slim", alone)
            self.assertIsNone(replay.slim_fit([alone]))

            scn = self.local_scenario("local-slim.json", review(verdict="pass"))
            r = self.local_runner(records, [scn], run_id="slim", variant=replay_variants.LOCAL_SLIM)
            dry = r.dry_run(items)
            row = dry[judge_n - 1]
            self.assertEqual(row["variant_status"], replay.VARIANT_APPLIES)
            self.assertTrue(row["slim"]["applied"])
            whole, slim = row["slim"]["diff_bytes"]
            self.assertGreater(whole - slim, 25000)
            est = row["local_estimate"]
            self.assertEqual(est["unslimmed"]["bytes"] - est["bytes"], whole - slim)
            self.assertEqual(est["unslimmed"]["tokens"], alone["local_estimate"]["tokens"], "the same whole input")
            self.assertGreater(est["unslimmed"]["tokens"], est["limit"])
            self.assertLessEqual(est["tokens"], est["limit"])
            self.assertTrue(dry[2 - judge_n]["variant_status"].startswith(
                "skip: variant: provider:local: ineligible-step: analyze is no local writer seat"), dry[2 - judge_n])
            self.assertEqual(replay.slim_fit(dry), {"sessions": 1, "applied": 1, "ratio": 0.6, "fit_before": 0, "fit_after": 1})

            rep = r.run(items)
            self.assertEqual(self.unloads(srv), [("POST", "/api/chat", localprovider.unload_body(self.MODEL))])
        st = {s["n"]: s for s in rep["sessions"]}
        self.assertEqual(st[judge_n]["status"], "done", st[judge_n])
        self.assertEqual(st[judge_n]["variant"], "provider:local+slim-review-diff")
        got = st[judge_n]["local_estimate"]                   # the instruction names the run's in/, not the dry run's
        self.assertEqual(got["unslimmed"]["bytes"] - got["bytes"], whole - slim)
        self.assertLessEqual(got["tokens"], got["limit"])
        self.assertGreater(got["unslimmed"]["tokens"], got["limit"])
        self.assertEqual((rep["variant"], rep["variants"]), ("provider:local+slim-review-diff",
                                                             ["slim-review-diff", "provider:local"]))
        self.assertEqual(r.run_id, "slim")
        sdir = os.path.join(r.run_dir, "sessions", str(judge_n))
        with open(os.path.join(sdir, "in", "review.diff"), encoding="utf-8") as f:
            self.assertTrue(f.read().startswith("Left out of this diff: this Issue's documents under docs/specs/42/"))
        with open(os.path.join(sdir, "brief.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["session"]["provider"], "local")
        (call,) = self.calls()
        self.assertEqual(call["argv"][call["argv"].index("--model") + 1], self.MODEL)
        cmp = replay.compare(r.run_dir)
        self.assertEqual(cmp["variants"], ["slim-review-diff", "provider:local"])
        self.assertEqual(cmp["slim"], {"sessions": 1, "applied": 1, "ratio": 0.6, "fit_before": 0, "fit_after": 1})
        self.assertEqual(cmp["seats"]["sessions"][0]["slim"], True)
        md = replay.compare_markdown(cmp)
        self.assertIn("# R0 재생 비교 — slim (provider:local+slim-review-diff)", md)
        self.assertIn("변형 조합: slim-review-diff → provider:local (이 순서로 적용)", md)
        self.assertIn("slim-review-diff: 1/1 로컬 좌석 세션에 적용 · 크기 적합(≤ 0.6 × num_ctx) 전 0/1 → 후 1/1", md)
        self.assertEqual(snapshot(records), before, "the records are read only")

        # the CLI's dry run (no --yes) prints the count; an undefined combination is refused (exit 4)
        env, plan_file = self.env(), os.path.join(self.tmp, "slim-plan.json")
        ok_canary(env)
        sel = ["--records", records, "--checkout", f"acme/app={self.w.repo.path}"]
        self.assertEqual(cli.main(["replay", "plan", *sel, "--json", plan_file], environ=env, out=io.StringIO()), 0)
        with self.server() as srv:
            self.llm_json(srv, num_ctx=32768)
            out = io.StringIO()
            rc = cli.main(["replay", "run", "--plan", plan_file, *sel, "--run-id", "slim-dry",
                           "--variant", "provider:local+slim-review-diff"], environ=env, out=out)
            self.assertEqual(rc, 0, out.getvalue())
            self.assertIn("variant provider:local+slim-review-diff: applies to 1 of 2 session(s)\n"
                          "slim-review-diff: 1/1 로컬 좌석 세션에 적용 · 크기 적합(≤ 0.6 × num_ctx) 전 0/1 → 후 1/1\n",
                          out.getvalue())
            # --json OUT: the dry run's rows, to pick a sample (the ids of the sessions slim brings into the window)
            dry_file = os.path.join(self.tmp, "slim-dry.json")
            self.assertEqual(cli.main(["replay", "run", "--plan", plan_file, *sel, "--run-id", "slim-dry", "--json",
                                       dry_file, "--variant", replay_variants.LOCAL_SLIM], environ=env,
                                      out=io.StringIO()), 0)
            with open(dry_file, encoding="utf-8") as f:
                got = json.load(f)
            self.assertEqual((got["dry_run"], got["variant"], got["variants"], got["slim"]),
                             (True, replay_variants.LOCAL_SLIM, ["slim-review-diff", "provider:local"],
                              {"sessions": 1, "applied": 1, "ratio": 0.6, "fit_before": 0, "fit_after": 1}))
            new = [s["id"] for s in got["sessions"] if s.get("slim", {}).get("applied")
                   and s["local_estimate"]["unslimmed"]["tokens"] > s["local_estimate"]["limit"]
                   >= s["local_estimate"]["tokens"]]
            self.assertEqual(new, [items[judge_n - 1]["id"]])
            self.assertEqual(cli.main(["replay", "run", "--plan", plan_file, *sel, "--json", dry_file, "--yes",
                                       "--variant", replay_variants.LOCAL_SLIM], environ=env, out=io.StringIO()), 4,
                             "a run's rows are its run.json")
            err = io.StringIO()
            self.assertEqual(cli.main(["replay", "run", "--plan", plan_file, *sel, "--variant",
                                       "slim-review-diff+provider:local"], environ=env, out=err), 4)
        self.assertEqual(len(self.calls()), 1, "the dry run starts no session")

        # no document of the session in its diff: the input would be provider:local's — skipped, its size kept
        self.whole_diff(folder, doc_bytes=0)
        judge = [it for it in items if it["step"] == "review-tests"]
        with self.server() as srv:
            self.llm_json(srv, num_ctx=32768)
            r2 = self.local_runner(records, run_id="slim-none", variant=replay_variants.LOCAL_SLIM)
            row = r2.run(judge)["sessions"][0]
            self.assertEqual(self.unloads(srv), [])
        self.assertTrue(row["status"].startswith("skip: variant: slim-review-diff: the recorded diff has none"), row)
        self.assertEqual(row["slim"]["applied"], False)
        self.assertEqual(row["local_estimate"]["unslimmed"]["tokens"], row["local_estimate"]["tokens"])
        self.assertEqual(len(self.calls()), 1, "no second session")
        self.assertEqual(replay.compare(r2.run_dir)["slim"], {"sessions": 1, "applied": 0, "ratio": 0.6, "fit_before": 1,
                                                               "fit_after": 1})

    def test_local_with_the_diet_judges_the_size_of_the_dieted_input(self):
        """1.5.8 R1: `provider:local+local-diet` — the diet first (this Issue's documents, lock files … listed; the
        code-search.md out), then provider:local; the size check reads the dieted in/ and `unslimmed` the input before
        it. The dry run and compare count it (`diet`), --json rows carry it; nothing to leave out → skipped after the
        estimate. The records stay byte for byte."""
        records, folder = self.seat_records()
        self.whole_diff(folder)
        with open(os.path.join(folder, "in", "code-search.md"), "w", encoding="utf-8") as f:
            f.write("src/app.py:1: x = 1\n" * 200)
        before = snapshot(records)
        items = replay.plan(records, environ=self.env(), checkouts={"acme/app": self.w.repo.path})["items"]
        judge_n = 1 + [it["step"] for it in items].index("review-tests")
        with self.server() as srv:
            self.llm_json(srv, num_ctx=32768)
            scn = self.local_scenario("local-diet.json", review(verdict="pass"))
            r = self.local_runner(records, [scn], run_id="diet", variant=replay_variants.LOCAL_DIET_COMBO)
            dry = r.dry_run(items)
            row = dry[judge_n - 1]
            self.assertEqual(row["variant_status"], replay.VARIANT_APPLIES, row)
            self.assertNotIn("slim", row)
            d = row["diet"]
            self.assertTrue(d["applied"])
            self.assertEqual(d["in_bytes"][0] - d["in_bytes"][1], (d["diff_bytes"][0] - d["diff_bytes"][1]) + 4000)
            est = row["local_estimate"]
            self.assertEqual(est["unslimmed"]["bytes"] - est["bytes"], d["in_bytes"][0] - d["in_bytes"][1])
            self.assertGreater(est["unslimmed"]["tokens"], est["limit"])
            self.assertLessEqual(est["tokens"], est["limit"])
            self.assertEqual(d["rules"], reviewdiff.DIET_RULES, "1.5.10 C3: the diet's rule edition")
            self.assertEqual(replay.slim_fit(dry, "diet"), {"sessions": 1, "applied": 1, "ratio": 0.6, "fit_before": 0,
                                                            "fit_after": 1, "rules": reviewdiff.DIET_RULES})
            self.assertIsNone(replay.slim_fit(dry))
            rep = r.run(items)
        st = {s["n"]: s for s in rep["sessions"]}
        self.assertEqual(st[judge_n]["status"], "done", st[judge_n])
        self.assertEqual(rep["variants"], ["local-diet", "provider:local"])
        sdir = os.path.join(r.run_dir, "sessions", str(judge_n))
        self.assertFalse(os.path.exists(os.path.join(sdir, "in", "code-search.md")))
        with open(os.path.join(sdir, "in", "review.diff"), encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith("Left out of this diff for this session: 1 file"), text[:120])
        self.assertTrue(text.endswith("diff --git a/src/app.py b/src/app.py\n--- a/src/app.py\n+++ b/src/app.py\n"
                                      "@@ -1 +1 @@\n-x = 1\n+x = 2\n"))
        cmp = replay.compare(r.run_dir)
        self.assertEqual(cmp["diet"], {"sessions": 1, "applied": 1, "ratio": 0.6, "fit_before": 0, "fit_after": 1,
                                       "rules": reviewdiff.DIET_RULES})
        self.assertEqual(reviewdiff.DIET_RULES, 2, "the lines below name edition 2")
        self.assertNotIn("slim", cmp)
        self.assertEqual(cmp["seats"]["sessions"][0]["diet"], True)
        md = replay.compare_markdown(cmp)
        self.assertIn("변형 조합: local-diet → provider:local (이 순서로 적용)", md)
        self.assertIn("local-diet: 1/1 로컬 좌석 세션에 적용 · 크기 적합(≤ 0.6 × num_ctx) 전 0/1 → 후 1/1 · 규칙 판 2\n", md)
        self.assertEqual(snapshot(records), before, "the records are read only")

        # 1.5.10 C3: a 1.5.8 diet run (its rows carry no edition: 1) against this one — compare says the inputs differ
        old = os.path.join(os.path.dirname(r.run_dir), "diet-1.5.8")
        shutil.copytree(r.run_dir, old)
        rjp = os.path.join(old, "run.json")
        rr = replay._read_json(rjp)
        rr["run_id"] = "diet-1.5.8"
        with open(rjp, "w", encoding="utf-8") as f:
            json.dump(rr, f)
        for name in os.listdir(os.path.join(old, "sessions")):
            rp = os.path.join(old, "sessions", name, "replay.json")
            if os.path.isfile(rp):
                rj = replay._read_json(rp)
                if isinstance(rj.get("diet"), dict):
                    rj["diet"].pop("rules")
                    with open(rp, "w", encoding="utf-8") as f:
                        json.dump(rj, f)
        self.assertEqual(replay.compare(old)["diet"]["rules"], 1)
        self.assertIn("· 규칙 판 1\n", replay.compare_markdown(replay.compare(old)))
        ag = replay.compare(r.run_dir, against=old)
        self.assertEqual(ag["rules_against"], {"diet": {"run": 2, "control": 1}})
        self.assertIn("local-diet 규칙 판: 이 실행 2 · 대조군 1 — 규칙이 달라 같은 세션도 같은 로컬 입력을 받지 않았다",
                      replay.compare_markdown(ag))
        self.assertNotIn("rules_against", replay.compare(r.run_dir, against=r.run_dir))
        rp = replay.compare(r.run_dir, repeats=[old])                 # the review of C3: --repeat too
        self.assertEqual(rp["rules_repeat"], {"diet": {"diet": 2, "diet-1.5.8": 1}})
        self.assertIn("local-diet 규칙 판(반복 실행): diet 2 · diet-1.5.8 1 — 규칙이 달라 반복 사이의 판정 뒤집힘에 입력 "
                      "차이가 섞인다", replay.compare_markdown(rp))
        self.assertNotIn("rules_repeat", replay.compare(r.run_dir, repeats=[r.run_dir]))
        both = {"s1": dict(row, diet=dict(row["diet"], rules=2)), "s2": dict(row, diet={"applied": True})}
        self.assertEqual(replay.rules_mixed([("run", both), ("control", both)]),
                         {"diet": {"run": [1, 2], "control": [1, 2]}}, "two mixed runs are no same input either")
        self.assertEqual(replay.rules_mixed([("run", {"s1": both["s1"]}), ("control", {"s1": both["s1"]})]), {})
        mixed = replay.slim_fit([dict(row, diet=dict(row["diet"], rules=2)), dict(row, diet={"applied": True})], "diet")
        self.assertEqual(mixed["rules"], [1, 2])
        self.assertTrue(replay.slim_fit_line(mixed, "diet").endswith(" · 규칙 판 1/2 섞임"))
        self.assertNotIn("규칙 판", replay.slim_fit_line({"sessions": 1, "applied": 1, "ratio": 0.6, "fit_before": 1,
                                                          "fit_after": 1}))

        # nothing to leave out (a source diff, no code-search.md): skipped after its size, the size kept
        self.whole_diff(folder, doc_bytes=0)
        os.remove(os.path.join(folder, "in", "code-search.md"))
        judge = [it for it in items if it["step"] == "review-tests"]
        with self.server() as srv:
            self.llm_json(srv, num_ctx=32768)
            row = self.local_runner(records, run_id="diet-none", variant=replay_variants.LOCAL_DIET_COMBO).run(
                judge)["sessions"][0]
        self.assertTrue(row["status"].startswith("skip: variant: local-diet: nothing to leave out"), row)
        self.assertEqual(row["diet"]["applied"], False)
        self.assertEqual(row["diet"]["rules"], reviewdiff.DIET_RULES, "the edition decided it did not apply, too")
        self.assertEqual(row["local_estimate"]["unslimmed"]["tokens"], row["local_estimate"]["tokens"])
        self.assertEqual(len(self.calls()), 1, "no second session")

    def test_the_estimate_counts_the_worktree_inputs(self):
        """1.5.8 R1: the size check counts the worktree documents among the session's inputs at its start_head
        (`docs` — `git ls-tree -l`; an absent one 0) — before, only instruction, system prompt and in/ (the dry run
        reads the same estimate)."""
        records, folder = self.seat_records()
        with open(os.path.join(folder, "brief.json"), encoding="utf-8") as f:
            b = json.load(f)
        head = b["start_head"]
        names = replay._git(self.w.repo.path, "ls-tree", "-r", "-l", head).stdout.decode().splitlines()
        sizes = {line.split("\t", 1)[1]: int(line.split()[3]) for line in names if line.split()[1] == "blob"}
        two = sorted(sizes)[:2]
        items = [it for it in replay.plan(records, environ=self.env(), checkouts={"acme/app": self.w.repo.path})["items"]
                 if it["step"] == "review-tests"]
        with self.server() as srv:
            self.llm_json(srv)
            r = self.local_runner(records, run_id="docs-none")
            self.edit_brief(folder, inputs=[x for x in b.get("inputs") or () if not localprovider.worktree_inputs([x])])
            bare = r.dry_run(items)[0]["local_estimate"]
            self.edit_brief(folder, inputs=list(b.get("inputs") or ()) + two + ["no/such/file.md", "in:issue.md"])
            got = r.dry_run(items)[0]["local_estimate"]
        self.assertEqual(bare["docs"], 0)
        self.assertEqual(got["docs"], sum(sizes[n] for n in set(two) | set(localprovider.worktree_inputs(b.get("inputs"))
                                                                        ) if n in sizes))
        self.assertGreater(got["docs"], 0)
        self.assertEqual(got["bytes"] - bare["bytes"], got["docs"])
        self.assertEqual(got["tokens"], localprovider.estimate_tokens(got["bytes"]))

    def test_a_combination_part_is_in_no_set_the_runner_reads_by_name(self):
        """1.5.7: replay.Runner reads the per-variant sets (REBUILT, REWRITTEN, NEEDS_*, …) by the run's name, which
        for a combination is in none of them — so each part must be in none either (else a part would lose its
        Runner side). A new combination of such a part needs those reads by part first."""
        sets = {k: v for k, v in vars(replay_variants).items()
                if isinstance(v, frozenset) and k != "DEFERRED"}
        self.assertIn("REBUILT", sets)
        self.assertIn("NEEDS_SUMMARY", sets)
        for name, parts in replay_variants.COMBOS.items():
            for p in parts + (name,):
                for k, v in sets.items():
                    with self.subTest(combo=name, part=p, set=k):
                        self.assertNotIn(p, v)
            self.assertNotIn(replay_variants.CODE_MODE, parts)          # Runner.code_mode reads the name too
            self.assertNotIn(replay_variants.NONE, parts)

    def test_the_variant_takes_only_a_judge_of_a_local_seat(self):
        t = replay_variants.get("provider:local")
        b, d = t({"kind": "role", "role_class": "judge", "result_kind": "review", "step": "qa",
                  "session": {"model": "sonnet", "effort": "medium"}}, "/x/in")
        self.assertEqual((b["session"]["provider"], b["session"]["effort"], b["session"]["model"], d),
                         ("local", "low", "sonnet", "/x/in"))         # the model is llm.json's (the Runner's)
        rv = {"kind": "role", "role_class": "judge", "result_kind": "review", "step": "qa"}
        tc = {"kind": "role", "role_class": "judge", "result_kind": "work", "step": "test-cases"}     # 1.5.8 R3
        b, _ = t(dict(tc, session={"model": "sonnet", "effort": "high"}), "/x/in")
        self.assertEqual((b["session"]["provider"], b["session"]["effort"]), ("local", "low"))
        for odd in (dict(rv, role_class="work"), dict(rv, kind="leader"), dict(rv, result_kind="work"),
                    dict(rv, step="analyze"), dict(rv, step="review-audit"), dict(rv, session={"code_mode": True}),
                    dict(rv, step="test-cases"), dict(tc, step="analyze"), dict(tc, step="diagnose"),
                    dict(tc, role_class="work"), dict(tc, result_kind="leader"), dict(tc, session={"code_mode": True})):
            with self.subTest(odd=odd), self.assertRaises(replay_variants.VariantError):
                t(odd, "/x/in")
        with self.assertRaisesRegex(replay_variants.VariantError, "ineligible-step: analyze is no local writer seat"):
            t(dict(tc, step="analyze"), "/x/in")
        with self.assertRaisesRegex(replay_variants.VariantError, "ineligible-step: test-cases is no local review seat"):
            t(dict(rv, step="test-cases"), "/x/in")
        for bad in ("provider:anthropic", "provider:", "provider:ollama"):
            with self.subTest(bad=bad), self.assertRaises(replay_variants.VariantError):
                replay_variants.get(bad)
        self.assertIn("provider:<value>", replay_variants.names())
        self.assertTrue(replay_variants.is_local("provider:local"))


class SeatTable(unittest.TestCase):
    """1.5.6 L2 A4: compare's seat columns from replay rows alone (no session)."""

    @staticmethod
    def rj(step, orig, status="done", verdict="pass", minutes=4, code=None, end="completed", skip=None):
        facts = {"outcome": {"status": "done"} if orig == "pass" else
                 {"status": "failed", "code": "check-failed", "detail": "verdict-block"}}
        row = {"kind": replay.KIND_JUDGE, "step": step, "status": skip or status, "end": end,
               "duration_s": minutes * 60, "source_facts": facts, "source_brief": {"checks": ["test-quality"]},
               "result": review(verdict=verdict) if status == "done" else None,
               "original_result": review(verdict=orig)}
        if code:
            row["local"] = {"code": code}
        return row

    def test_columns_and_judgements(self):
        S = self.rj
        sessions = {"/r/1": S("qa", "block", verdict="block", minutes=3),
                    "/r/2": S("qa", "block", verdict="pass", minutes=5),
                    "/r/3": S("qa", "pass", verdict="block", minutes=7),
                    "/r/4": S("qa", "pass", verdict="pass", minutes=20),
                    "/r/5": S("qa", "pass", status="no-result: context-overflow", code="context-overflow",
                              end="error", minutes=9),
                    "/r/6": S("qa", "pass", status="no-result: wall-clock", end="wall-clock", minutes=20),
                    "/r/7": S("qa", "pass", skip="skip: variant: ineligible-size: about 50000 tokens > 39321"),
                    "/r/8": S("qa", "pass", skip=replay.NOT_STARTED_CAP),
                    "/r/9": S("qa", "pass", status="refused: render"),
                    "/r/10": dict(S("qa", "pass"), kind=replay.KIND_WRITER)}
        st = replay.seats(sessions)
        a = st["aggregate"]
        self.assertEqual(a["sessions"], 8, "not started (cap) and the writer are not counted")
        self.assertEqual((a["started"], a["completed"]), (6, [4, 6]))
        self.assertEqual(a["codes"], {"context-overflow": 1, "wall-clock": 1})
        self.assertEqual((a["orig_block"], a["block_agree"], a["wrong_pass"], a["wrong_block"]),
                         ([2, 2], [1, 2], [1, 2], [1, 2]))
        self.assertEqual((a["minutes_median"], a["minutes_p90"]), (8.0, 20))
        self.assertEqual((a["skips"], a["errors"]), ({"size": 1, "step": 0, "other": 0}, 1))
        self.assertEqual(a["judge"], {"completion": False, "block_agree": False, "wrong_block": False, "time": False})
        self.assertEqual(sorted(st["by_band"]), [replay.BAND_UNKNOWN])
        self.assertEqual([replay.band_of(x) for x in (None, 1, 32768, 32769, 65536, 98304, 98305)],
                         ["unknown", "≤32k", "≤32k", "≤64k", "≤64k", "≤96k", ">96k"])
        self.assertEqual([replay._p90(list(range(1, n + 1))) for n in (1, 9, 10, 11)], [1, 9, 9, 10])
        md = "\n".join(replay.seats_markdown(st))
        self.assertIn("| 전체 | 8 | 6 | 4/6 (67%) | 1 | 1 | 2/2 | 1/2 (50%) | 1/2 (50%) | 1/2 (50%) | 8 / 20 | 1·0·0 | 1 | "
                      "미달·미달·미달·미달 |", md)

    def test_repeat_flips(self):
        S = self.rj
        one = {"/r/1": S("qa", "pass"), "/r/2": S("qa", "block", verdict="block"), "/r/3": S("qa", "pass")}
        two = {"/r/1": S("qa", "pass"), "/r/2": S("qa", "block", verdict="pass"),
               "/r/3": S("qa", "pass", status="no-result: runaway", code="runaway", end="error")}
        got = replay.repeat_flips([("a", one), ("b", two), ("c", one)])
        self.assertEqual(got, {"runs": ["a", "b", "c"], "sessions": 2, "flipped": ["/r/2"], "pass": False})
        self.assertTrue(replay.repeat_flips([("a", one), ("c", one)])["pass"])


    def test_thinking_and_reading_columns_and_against(self):
        """1.5.8 R1 (v158-l-report §3 R1-5): per started session its stream's thinking tokens and the characters it
        read of the repository (Read results outside its in/, no error), their medians per seat; `compare RUN --against
        CONTROL` of the same sessions — both runs' thinking (run.json local), the sessions both completed, the
        decisions that flip between them."""
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "rec", "a")
            os.makedirs(src)
            for f, obj in (("facts.json", {"outcome": {"status": "failed", "code": "check-failed",
                                                       "detail": "verdict-block"}}),
                           ("brief.json", {"checks": ["test-quality"]}), ("result.json", review(verdict="block"))):
                with open(os.path.join(src, f), "w", encoding="utf-8") as fh:
                    json.dump(obj, fh)
            src2 = os.path.join(tmp, "rec", "b")
            shutil.copytree(src, src2)

            def stream(sd, thought, repo_text):
                ins = os.path.join(sd, "in", "review.diff")
                ev = [{"type": "system", "subtype": "thinking_tokens", "estimated_tokens": thought,
                       "estimated_tokens_delta": thought},
                      {"type": "assistant", "message": {"id": "m1", "content": [
                          {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": ins}},
                          {"type": "tool_use", "id": "t2", "name": "Read", "input": {"file_path": "/repo/lib/a.dart"}},
                          {"type": "tool_use", "id": "t3", "name": "Read", "input": {"file_path": "/repo/gone.dart"}},
                          {"type": "tool_use", "id": "t4", "name": "Write", "input": {"file_path": "/repo/x.md"}}]}},
                      {"type": "user", "message": {"content": [
                          {"type": "tool_result", "tool_use_id": "t1", "content": "D" * 500},
                          {"type": "tool_result", "tool_use_id": "t2", "content": [{"type": "text", "text": repo_text}]},
                          {"type": "tool_result", "tool_use_id": "t3", "content": "no such file", "is_error": True},
                          {"type": "tool_result", "tool_use_id": "t4", "content": "W" * 99}]}}]
                with open(os.path.join(sd, "stream.jsonl"), "w", encoding="utf-8") as fh:
                    fh.write("".join(json.dumps(e) + "\n" for e in ev))

            def run(rid, verdicts, thought, thinking=None):
                rd = os.path.join(tmp, rid)
                for n, (s_, v) in enumerate(zip((src, src2), verdicts), 1):
                    sd = os.path.join(rd, "sessions", str(n))
                    os.makedirs(os.path.join(sd, "in"))
                    for f, obj in (("replay.json", {"n": n, "id": s_, "source": s_, "kind": replay.KIND_JUDGE,
                                                    "step": "qa", "status": "done", "end": "completed",
                                                    "duration_s": 120 * n, "local": {"code": None}}),
                                   ("result.json", review(verdict=v)), ("original-result.json", review(verdict="block"))):
                        with open(os.path.join(sd, f), "w", encoding="utf-8") as fh:
                            json.dump(obj, fh)
                    stream(sd, thought * n, "R" * (1000 * n))
                rep = {"run_id": rid, "variant": "provider:local", "sessions": [{"n": 1}, {"n": 2}],
                       "local": dict({"model": "gld-review"}, **({"thinking": thinking} if thinking else {}))}
                with open(os.path.join(rd, "run.json"), "w", encoding="utf-8") as fh:
                    json.dump(rep, fh)
                return rd
            self.assertEqual(replay.stream_stats(os.path.join(tmp, "nowhere")), None)
            off = run("off", ("block", "pass"), 0, "off")
            on = run("on", ("block", "block"), 9000)                # a 1.5.6 run: no local.thinking = on
            self.assertEqual(replay.stream_stats(os.path.join(off, "sessions", "2")),
                             {"thinking_tokens": 0, "thinking_blocks": 0, "thinking_chars": 0, "repo_read_chars": 2000,
                              "repo_reads": 1})
            cmp = replay.compare(off, against=on)
            rows = {r["source"]: r for r in cmp["seats"]["sessions"]}
            self.assertEqual([(rows[s_]["thinking_tokens"], rows[s_]["repo_read_chars"]) for s_ in (src, src2)],
                             [(0, 1000), (0, 2000)])
            a = cmp["seats"]["aggregate"]
            self.assertEqual((a["thinking_median"], a["repo_read_median"]), (0, 1500.0))
            ag = cmp["against_seats"]
            self.assertEqual((ag["runs"], ag["sessions"], ag["flipped"], ag["pass"], ag["thinking"]),
                             (["off", "on"], 2, [src2], False, {"run": "off", "control": "on"}))
            self.assertEqual([(r["run"], r["control"], r["run_thinking"], r["control_thinking"])
                              for r in ag["sessions_rows"]], [("block", "block", 0, 9000), ("pass", "block", 0, 18000)])
            md = replay.compare_markdown(cmp)
            self.assertIn("### 생각·읽기", md)
            self.assertIn("| 전체 | 2 | 0 | 1500 |", md)
            self.assertIn("### 대조군 대비 — 같은 세션, 둘 다 완주 (thinking: 이 실행 off · 대조군 on)", md)
            self.assertIn("둘 다 완주한 세션 2 중 판정 뒤집힘 1 (기준 ≤ 10%) — 미달", md)
            self.assertIn(f"| {src2} | qa | block | pass | block (뒤집힘) | 0 / 18000 | 4 / 4 |", md)
            self.assertNotIn("against_seats", replay.compare(off))
            self.assertEqual(cmp["thinking_off"], {"started": 2, "unread": 0, "thought": [], "blocks": 0, "chars": 0,
                                                   "relayed": 0})
            self.assertIn("thinking off 확인: 시작한 세션 2/2 의 stream 에 thinking 0자 (relay 로 보낸 세션 0/2)", md)
            self.assertNotIn("thinking_off", replay.compare(on), "thinking on: no check")

    def test_a_thinking_off_run_whose_model_thought_is_flagged(self):
        """1.5.8 T (ops/v158-t-report.md §3): run.json says thinking off, the streams show thinking blocks (the 1.5.8
        R1 runs: v158-m1-think-off had 20–62k characters in a session) → compare's `thinking_off` lists them and its
        Markdown opens with a warning: the run's thinking / time / overflow numbers are not thinking off's."""
        with tempfile.TemporaryDirectory() as tmp:
            rd = os.path.join(tmp, "run")
            blocks = {1: ["abc", "de"], 2: [], 3: None}           # 3: no stream to read
            for n, texts in blocks.items():
                sd = os.path.join(rd, "sessions", str(n))
                os.makedirs(sd)
                with open(os.path.join(sd, "replay.json"), "w", encoding="utf-8") as fh:
                    json.dump({"n": n, "id": f"s{n}", "source": f"/rec/s{n}", "kind": replay.KIND_JUDGE,
                               "step": "qa", "status": "done", "end": "completed", "duration_s": 60,
                               "local": {"code": None, "thinking": "off",
                                         **({"relay": {"requests": 2, "disabled": 2, "errors": 0}} if n == 2 else {})}},
                              fh)
                if texts is not None:
                    ev = [{"type": "assistant", "message": {"id": f"m{i}", "content": [
                        {"type": "thinking", "thinking": t}]}} for i, t in enumerate(texts)]
                    with open(os.path.join(sd, "stream.jsonl"), "w", encoding="utf-8") as fh:
                        fh.write("".join(json.dumps(e) + "\n" for e in ev))
            with open(os.path.join(rd, "run.json"), "w", encoding="utf-8") as fh:
                json.dump({"run_id": "r1-off", "variant": "provider:local", "sessions": [{"n": n} for n in blocks],
                           "local": {"model": "gld-review", "thinking": "off"}}, fh)
            cmp = replay.compare(rd)
            self.assertEqual(cmp["thinking_off"], {"started": 3, "unread": 1, "blocks": 2, "chars": 5, "relayed": 1,
                                                   "thought": [{"source": "/rec/s1", "step": "qa", "tokens": 0,
                                                                "blocks": 2, "chars": 5}]})
            md = replay.compare_markdown(cmp).split("\n")
            self.assertEqual(md[2], "⚠ thinking off 실행인데 stream 에 thinking 이 보인 세션 1/3 (블록 2개 · 5자; relay 로 "
                                    "보낸 세션 1/3) — 끄기가 모델에 닿지 않았다: 이 실행의 thinking·시간·overflow 수치는 "
                                    "thinking off 의 측정이 아니다.")
            self.assertEqual(md[3], "- /rec/s1 (qa): 블록 2 · 5자 · 토큰 0")

    def test_with_counts_two_runs_as_one(self):
        """`compare RUN --with RUN2`: a pilot and the rest of the sample in one table; the same session in both, or
        another variant, is refused."""
        with tempfile.TemporaryDirectory() as tmp:
            def source(name, orig):
                d = os.path.join(tmp, "rec", name)
                os.makedirs(d)
                for f, obj in (("facts.json", {"outcome": {"status": "done"} if orig == "pass" else
                                               {"status": "failed", "code": "check-failed", "detail": "verdict-block"}}),
                               ("brief.json", {"checks": ["test-quality"]}), ("result.json", review(verdict=orig))):
                    with open(os.path.join(d, f), "w", encoding="utf-8") as fh:
                        json.dump(obj, fh)
                return d

            def run(rid, srcs, variant="provider:local"):
                rd = os.path.join(tmp, rid)
                os.makedirs(os.path.join(rd, "sessions"))
                for n, (src, verdict) in enumerate(srcs, 1):
                    sd = os.path.join(rd, "sessions", str(n))
                    os.makedirs(sd)
                    for f, obj in (("replay.json", {"n": n, "id": src, "source": src, "kind": replay.KIND_JUDGE,
                                                    "step": "qa", "status": "done", "end": "completed",
                                                    "duration_s": 300}),
                                   ("result.json", review(verdict=verdict)),
                                   ("original-result.json", review(verdict="block"))):
                        with open(os.path.join(sd, f), "w", encoding="utf-8") as fh:
                            json.dump(obj, fh)
                with open(os.path.join(rd, "run.json"), "w", encoding="utf-8") as fh:
                    json.dump({"run_id": rid, "variant": variant, "sessions": [{"n": n} for n in range(1, len(srcs) + 1)]},
                              fh)
                return rd
            a, b = source("a", "block"), source("b", "pass")
            pilot, rest = run("pilot", [(a, "block")]), run("rest", [(b, "block")])
            cmp = replay.compare(pilot, withs=[rest])
            st = cmp["seats"]["aggregate"]
            self.assertEqual((st["started"], st["block_agree"], st["wrong_block"]), (2, [1, 1], [1, 1]))
            self.assertEqual(cmp["with"], ["rest"])
            self.assertTrue(replay.compare_markdown(cmp).startswith("# R0 재생 비교 — pilot + rest (provider:local)"))
            with self.assertRaisesRegex(replay.ReplayError, "is in both runs"):
                replay.compare(pilot, withs=[run("again", [(a, "pass")])])
            with self.assertRaisesRegex(replay.ReplayError, "variant 'model:haiku'"):
                replay.compare(pilot, withs=[run("haiku", [(b, "pass")], variant="model:haiku")])
            args = cli.build_parser().parse_args(["replay", "compare", pilot, "--with", rest, "--repeat", rest])
            self.assertEqual((args.with_, args.repeat), ([rest], [rest]))

if __name__ == "__main__":
    unittest.main()
