"""1.5.8 R3 (ops/v158-l-report.md §3 R3): the writer seat test-cases on the local model, as replay measures it.

compare's writer seat table from replay rows alone (no session): completion, the AC set of the document vs the
original's, the seat's check (ac-coverage) run in the replayed worktree, the files it wrote, per context band — and
one provider:local run of a recorded test-cases session on the fake Ollama + fake claude: the seat is skipped until
llm.json review.steps names it, then it runs, writes its one file, and the check runs where it wrote it.
"""

import json
import os
import subprocess
import unittest

from gxengine import defaults, localprovider, replay, replay_variants
from tests import c_world as W
from tests import test_replay as TR

DOC = f"{W.SPECS}/test-cases.md"
GOOD = "# Test cases — #42\n\n- C1: the settings screen shows a quiz type row. (AC #1)\n"
WRONG = "# Test cases — #42\n\n- C1: the settings screen shows a quiz type row. (AC #2)\n"
TWO = "# Test cases — #42\n\n- C1: the row. (AC #1)\n- C2: the sheet. (AC #2)\n"


def work(status="done"):
    return {"status": status, "outputs": [DOC], "requests": [], "blocked_by": None, "discoveries": [], "note": "n"}


class WriterSeatTable(unittest.TestCase):
    @staticmethod
    def rj(orig=TWO, got=TWO, status="done", res="done", check="pass", minutes=3, code=None, end="completed",
           skip=None, writes=(DOC,), step="test-cases"):
        row = {"kind": replay.KIND_WRITER, "step": step, "status": skip or status, "end": end,
               "duration_s": minutes * 60, "source_brief": {"issue": 42}, "source_facts": {},
               "result": work(res) if status == "done" else None, "original_result": work(),
               "original_outputs_text": {DOC: orig} if orig is not None else {},
               "outputs_text": {DOC: got} if got is not None else {},
               "writes": list(writes), "original": {"outputs": [DOC]}}
        if check is not None:
            row["writer_check"] = {"check": "ac-coverage", "result": check,
                                   "lines": [] if check == "pass" else ["AC #3: not referenced in docs/specs/42/test-cases.md"]}
        if code:
            row["local"] = {"code": code, "thinking_tokens": 0}
        return row

    def test_columns_and_judgements(self):
        S = self.rj
        sessions = {"/r/1": S(minutes=2),
                    "/r/2": S(got=GOOD, check="fail", minutes=4),                       # a case lost: AC set differs
                    "/r/3": S(writes=(DOC, "lib/x.dart"), minutes=6),                    # wrote one file too many
                    "/r/4": S(status="no-result: context-overflow", code="context-overflow", end="error", got=None,
                              check="fail", minutes=12),
                    "/r/5": S(res="blocked", check="fail", got=None, minutes=1),
                    "/r/6": S(got=None, check="fail", minutes=2),                        # done, but no document
                    "/r/7": S(skip="skip: variant: ineligible-size: about 50000 tokens > 39321", check=None),
                    "/r/8": S(skip=replay.NOT_STARTED_CAP, check=None),
                    "/r/9": S(step="analyze"),                                           # no writer seat: not counted
                    "/r/10": S(status="refused: x", check=None)}
        ws = replay.writer_seats(sessions)
        a = ws["aggregate"]
        self.assertEqual(a["sessions"], 8, "not started (cap) and another writer are not counted")
        self.assertEqual((a["started"], a["completed"]), (6, [3, 6]))
        self.assertEqual(a["codes"], {"context-overflow": 1, "no-output-file": 1, "status:blocked": 1})
        self.assertEqual((a["ac_same"], a["check"]), ([2, 3], [2, 3]))
        self.assertEqual(a["writes_jaccard_mean"], round((1 + 1 + 0.5) / 3, 4))
        self.assertEqual((a["minutes_median"], a["minutes_p90"]), (3.0, 12))
        self.assertEqual((a["skips"], a["errors"]), ({"size": 1, "step": 0, "other": 0}, 1))
        self.assertEqual(a["judge"], {"completion": False, "ac_same": False, "check": False})
        rows = {r["source"]: r for r in ws["sessions"]}
        self.assertEqual(rows["/r/2"]["ac_ids"], [[1, 2], [1]])
        self.assertEqual(rows["/r/4"]["thinking_tokens"], 0)
        self.assertIsNone(rows["/r/4"]["ac_same"], "not completed: not in the AC column")
        self.assertEqual(sorted(ws["by_step"]), ["test-cases"])
        md = "\n".join(replay.writer_seats_markdown(ws))
        self.assertIn("## 작성 좌석 (writer, 원본 대비 — R3)", md)
        self.assertIn("| 전체 | 8 | 6 | 3/6 (50%) | 1 | 2 | 2/3 (67%) | 2/3 (67%) | 0.8333 | 3 / 12 | 1·0·0 | 1 | "
                      "미달·미달·미달 |", md)
        self.assertIn("| /r/2 | unknown (—) | — | 1,2 → 1 | fail (AC #3: not referenced", md)

    def test_all_pass(self):
        ws = replay.writer_seats({f"/r/{n}": self.rj() for n in range(1, 8)})
        self.assertEqual(ws["aggregate"]["judge"], {"completion": True, "ac_same": True, "check": True})
        self.assertIsNone(replay.writer_seats({"/r/1": self.rj(step="analyze")}), "no writer seat: no table")
        self.assertIsNone(replay.writer_seats({"/r/1": dict(self.rj(), kind=replay.KIND_JUDGE)}))

    def test_compare_session_reads_the_ac_set_of_a_test_cases_output(self):
        """Before 1.5.8 a test-cases.md was no analysis to acparse — compare fell back to the path-reference Jaccard of
        the text; now its AC set is the ids its cases reference (what ac-coverage reads)."""
        m = replay.compare_session(replay.KIND_WRITER, work(), work(), {DOC: TWO}, {DOC: GOOD})
        self.assertEqual(m["outputs"][DOC], {"present": True, "ac_ids": [[1, 2], [1]], "ac_same": False})
        m = replay.compare_session(replay.KIND_WRITER, work(), work(), {DOC: TWO}, {DOC: TWO + "\nmore prose\n"})
        self.assertTrue(m["outputs"][DOC]["ac_same"])
        m = replay.compare_session(replay.KIND_WRITER, work(), work(), {DOC: TWO}, {DOC: "- C1: x. (AC #1.5)\n"})
        self.assertEqual(m["outputs"][DOC]["ac_ids"][1], None, "an unparseable tag: no set")
        an = f"{W.SPECS}/analysis.md"
        m = replay.compare_session(replay.KIND_WRITER, work(), work(), {an: W.ANALYSIS}, {an: W.ANALYSIS})
        self.assertEqual(m["outputs"][an]["ac_ids"], [[1], [1]], "an analysis as before")
        other = f"{W.SPECS}/design.md"
        m = replay.compare_session(replay.KIND_WRITER, work(), work(), {other: "see lib/a.dart"}, {other: "lib/a.dart"})
        self.assertEqual(m["outputs"][other], {"present": True, "jaccard": 1.0}, "another document as before")
        self.assertEqual(replay._WRITER_REF_FILES, frozenset(os.path.basename(f) for f in
                                                              defaults.LOCAL_WRITER_OUTPUTS.values()))


class WriterSeatRun(unittest.TestCase):
    """A recorded test-cases session (the stage-1 Issue's analyze attempt re-labelled as test-cases, its start the
    review's — analysis.md committed — and its original output a test-cases.md blob) on the fake Ollama + fake claude."""

    MODEL = TR.LocalProvider.MODEL
    DIGEST = TR.LocalProvider.DIGEST
    setUp = TR.DriverRecords.setUp
    tearDown = TR.DriverRecords.tearDown
    env = TR.DriverRecords.env
    calls = TR.DriverRecords.calls
    leftovers = TR.DriverRecords.leftovers
    copy_issue = TR.DriverRecords.copy_issue
    edit_brief = TR.DriverRecords.edit_brief
    llm_json = TR.LocalProvider.llm_json
    server = TR.LocalProvider.server
    local_runner = TR.LocalProvider.local_runner
    unloads = TR.LocalProvider.unloads

    def writer_records(self):
        old = self.copy_issue()
        os.rename(os.path.join(old, "runs", "analyze"), os.path.join(old, "runs", "test-cases"))
        folder = os.path.join(old, "runs", "test-cases", "1")
        with open(os.path.join(old, "runs", "review", "1", "brief.json"), encoding="utf-8") as f:
            later = json.load(f)["start_head"]
        self.edit_brief(folder, step="test-cases", outputs=[DOC], start_head=later)
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.w.repo.path, input=TWO.encode(),
                              capture_output=True, check=True).stdout.decode().strip()
        with open(os.path.join(folder, "facts.json"), encoding="utf-8") as f:
            fx = json.load(f)
        fx["outputs"] = [{"path": DOC, "blob": blob}]
        with open(os.path.join(folder, "facts.json"), "w", encoding="utf-8") as f:
            json.dump(fx, f)
        with open(os.path.join(folder, "stream.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"type": "assistant", "message": {"id": "m1", "content": [], "usage": {
                "input_tokens": 100, "cache_read_input_tokens": 24900, "output_tokens": 30}}}) + "\n")
        return os.path.join(self.tmp, "old-records"), folder

    def scenario(self, name, content, output=3000):
        path = os.path.join(self.tmp, name)
        events = [{"type": "system", "subtype": "init", "session_id": "s", "tools": [], "model": "m"},
                  {"type": "assistant", "message": {"id": "a1", "content": [], "usage": {
                      "input_tokens": 18000, "output_tokens": output}}},
                  {"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "total_cost_usd": 0.2,
                   "usage": {}}]
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"format": 1, "events": events, "init_from_argv": True, "structured_output": work(),
                       "actions": [{"at": "before_result", "op": "write", "path": DOC, "content": content}]}, f)
        return path

    def test_the_seat_runs_once_review_steps_name_it_and_its_check_runs_in_the_worktree(self):
        records, _ = self.writer_records()
        items = replay.plan(records, environ=self.env(), checkouts={"acme/app": self.w.repo.path},
                            steps=["test-cases"])["items"]
        self.assertEqual([(it["step"], it["kind"]) for it in items], [("test-cases", replay.KIND_WRITER)])
        with self.server() as srv:
            self.llm_json(srv)                                            # the default seats: no writer seat
            rep = self.local_runner(records, run_id="w-off").run(items)
            self.assertEqual(rep["sessions"][0]["status"],
                             "skip: variant: ineligible-step: test-cases is not in llm.json review.steps")
            self.llm_json(srv, steps=list(defaults.LOCAL_STEPS))
            r = self.local_runner(records, [self.scenario("good.json", GOOD, output=9000)], run_id="w-on")
            rep = r.run(items)
            self.assertEqual(len(self.unloads(srv)), 1)
        s = rep["sessions"][0]
        self.assertEqual(s["status"], "done", s)
        self.assertEqual((s["local"]["code"], s["local"]["output_tokens_max"]), (None, 9000),
                         "a writer's Write turn of 9000 tokens is no runaway")
        self.assertEqual(s["writes"], [DOC])
        self.assertEqual(s["writer_check"], {"check": "ac-coverage", "result": "pass",
                                             "lines": ["ok: all 1 AC(s) are referenced"]})
        argv = self.calls()[-1]["argv"]
        self.assertEqual((argv[argv.index("--model") + 1], argv[argv.index("--effort") + 1]),
                         (self.MODEL, defaults.LOCAL_REVIEW_EFFORT))
        self.assertEqual(self.leftovers(), ([], []))
        cmp = replay.compare(r.run_dir)
        a = cmp["writer_seats"]["aggregate"]
        self.assertEqual((a["started"], a["completed"], a["ac_same"], a["check"], a["writes_jaccard_mean"]),
                         (1, [1, 1], [0, 1], [1, 1], 1.0))          # the original named AC #1 and #2
        self.assertEqual(cmp["writer_seats"]["sessions"][0]["band"], "≤32k")
        self.assertNotIn("seats", cmp, "no judge session: no review seat table")
        md = replay.compare_markdown(cmp)
        self.assertIn("## 작성 좌석 (writer, 원본 대비 — R3)", md)
        self.assertIn("1,2 → 1 | pass |", md)

    def test_a_wrong_reference_fails_the_check(self):
        records, _ = self.writer_records()
        items = replay.plan(records, environ=self.env(), checkouts={"acme/app": self.w.repo.path},
                            steps=["test-cases"])["items"]
        with self.server() as srv:
            self.llm_json(srv, steps=["test-cases"])
            rep = self.local_runner(records, [self.scenario("wrong.json", WRONG)], run_id="w-wrong").run(items)
        wc = rep["sessions"][0]["writer_check"]
        self.assertEqual(wc["result"], "fail")
        self.assertIn("AC #1: not referenced in docs/specs/42/test-cases.md", wc["lines"])
        self.assertIn("docs/specs/42/test-cases.md references AC #2, which analysis.md does not define", wc["lines"])


    def test_plan_picks_by_the_original_s_largest_prompt(self):
        """1.5.8 R3 `replay plan --max-prompt TOKENS`: only sessions whose original stream's largest prompt is known and
        at most TOKENS (the item keeps `prompt_tokens`); unknown or above are counted `over_prompt`."""
        records, _ = self.writer_records()                       # test-cases: 25000; analyze / review: the world's
        env = self.env()
        co = {"acme/app": self.w.repo.path}
        p = replay.plan(records, environ=env, checkouts=co, max_prompt=30000)
        self.assertEqual([(it["step"], it["prompt_tokens"]) for it in p["items"]], [("test-cases", 25000)])
        self.assertEqual((p["max_prompt"], p["counts"]["over_prompt"]), (30000, 1))
        self.assertIn("원본 한 턴 최대 프롬프트 ≤ 30000 토큰만 (넘거나 모름 1 제외)", replay.plan_markdown(p))
        p = replay.plan(records, environ=env, checkouts=co, max_prompt=20000, steps=["test-cases"])
        self.assertEqual((p["items"], p["counts"]["over_prompt"]), ([], 1))
        self.assertNotIn("max_prompt", replay.plan(records, environ=env, checkouts=co))
        for bad in (0, -1, True):
            with self.subTest(bad=bad), self.assertRaises(replay.ReplayError):
                replay.plan(records, environ=env, checkouts=co, max_prompt=bad)


class Sample(unittest.TestCase):
    def test_per_repo_caps_each_repository_of_a_group(self):
        def c(repo, n, step="test-cases"):
            return {"id": f"{repo}#{n}", "repo": repo, "group": step, "has_result": True, "tags": [],
                    "plugin_version": "1.5.7", "created_at": f"2026-12-{n:02d}"}
        cands = [c("a/x", n) for n in range(1, 11)] + [c("b/y", n) for n in range(1, 4)] + [c("a/x", 1, "qa")]
        got, _ = replay.select(cands, limit=20, per_step=20)
        self.assertEqual(len([g for g in got if g["group"] == "test-cases"]), 13)
        got, _ = replay.select(cands, limit=20, per_step=20, per_repo=4)
        tc = [g["id"] for g in got if g["group"] == "test-cases"]
        self.assertEqual(sorted(tc), sorted(["a/x#10", "a/x#9", "a/x#8", "a/x#7", "b/y#3", "b/y#2", "b/y#1"]))
        self.assertEqual([g["id"] for g in got if g["group"] == "qa"], ["a/x#1"], "per group")


class WriterCheck(unittest.TestCase):
    def test_no_script_is_cannot_judge(self):
        got = replay.worktree_check("/nonexistent", 42, "repro-red", W.PLUGIN_ROOT, {})
        self.assertEqual(got["result"], "cannot-judge")
        self.assertEqual(defaults.LOCAL_WRITER_CHECKS, {"test-cases": "ac-coverage"})
        self.assertTrue(set(defaults.LOCAL_WRITER_CHECKS.values()) <= set(replay.runnermod.PLUGIN_SCRIPTS),
                        "every writer seat's check is a plugin script replay can run")
        self.assertTrue(replay_variants.is_local(replay_variants.LOCAL_PROVIDER))
        self.assertEqual(localprovider.runaway_tokens("test-cases"), defaults.LOCAL_WRITER_RUNAWAY_TOKENS)


if __name__ == "__main__":
    unittest.main()
