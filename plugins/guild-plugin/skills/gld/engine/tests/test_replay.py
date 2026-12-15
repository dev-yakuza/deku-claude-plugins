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

from gxengine import canary, canaryrun, cli, codes, render, replay, replay_variants
from tests import a_layout, c_world as W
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


if __name__ == "__main__":
    unittest.main()
