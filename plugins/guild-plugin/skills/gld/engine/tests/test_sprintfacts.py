"""1.2.0 M9 — `engine.py sprint facts` (gxengine/sprintfacts.py): one sprint's facts and time metrics, read only.

The tracker and member Issues come from the fake gh (sprint-700.json + the rules below); the local sprint.json and
log are written with the store into a temporary engine home. Nothing is written to GitHub (the fake gh logs every
call; a write is refused before it is made)."""

import io
import json
import os
import tempfile
import unittest

from gxengine import cli, codes, github, measure, paths as pathsmod, sprintfacts as F, store
from tests.c_world import PLUGIN_ROOT
from tests.helpers import fakes

R = "repos/acme/app/"
NOW = "2026-11-25T03:00:00Z"
ENGINE_STOP = ("<!-- guild:needs-human -->\n**Guild (gld) stopped — needs_human**\n\n- reason: `blocked`\n"
               "- step: `implement`\n- leader recommendation: `rerun` `implement` (reason `env-problem`) — 설명\n"
               "- answers: rerun, replan, escalate\n")


def pulls(n, rows):
    return {"args": ["api", f"{R}pulls?head=acme%3Agld%2F{n}&state=all"], "json": rows}


def pr(n, issue, state, created, merged=None, closed=None, draft=False):
    return {"number": n, "state": state, "merged_at": merged, "closed_at": closed or merged, "created_at": created,
            "draft": draft, "head": {"ref": f"gld/{issue}", "sha": "a" * 40}, "base": {"ref": "main"}}


RULES = [
    pulls(101, [pr(900, 101, "open", "2026-11-25T00:30:00Z", draft=True)]),
    pulls(103, [pr(903, 103, "closed", "2026-11-25T00:10:00Z", merged="2026-11-25T01:00:00Z")]),
    {"args": ["api", R + "issues/102"], "json": {"number": 102, "state": "open", "state_reason": None,
                                                 "labels": [{"name": "guild:needs-human"}]}},
    {"args": ["api", R + "issues/102/comments", "--paginate"], "json": [
        {"id": 1, "body": "<!-- guild:needs-human -->\nenv: CI 결제 한도\n## old"},
        {"id": 2, "body": ENGINE_STOP}]},
]


def log_lines(sp):
    for ts, event, issue, extra in (
            ("2026-11-25T00:00:00Z", "member-start", 103, {}),
            ("2026-11-25T00:05:00Z", "member-end", 103, {"outcome": "done"}),
            ("2026-11-25T00:20:00Z", "member-start", 101, {}),
            ("2026-11-25T00:30:00Z", "member-end", 101, {"outcome": "done"}),
            ("2026-11-25T00:40:00Z", "member-blocked", 102, {"outcome": "blocked", "block": "dep-not-done",
                                                             "cause": 101})):
        data = {} if event == "member-start" else {"rc": None, "cost_usd": None, "pr": None, "stop_reason": None,
                                                   "stop_detail": None, "log_code": None}
        if event == "member-start":
            data = {"base": {"branch": "main", "sha": "a" * 40, "stacked_on": None}, "draft": False,
                    "resumed": False, "rerun": False}
        store.append_sprint_log(sp, 1, event, ts=ts, issue=issue, data=data, **extra)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(self.tmp, "home")
        self.sp = pathsmod.SprintPaths(self.home, "acme/app", 700)
        self.n = 0

    def tearDown(self):
        self._tmp.cleanup()

    def gh(self, rules=RULES):
        with open(fakes.gh_fixture("sprint-700.json"), encoding="utf-8") as f:
            base = json.load(f)["rules"]
        self.n += 1
        path, self.log = os.path.join(self.tmp, f"gh{self.n}.json"), os.path.join(self.tmp, f"log{self.n}")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"rules": [dict(r) for r in rules] + base}, f)
        self.env = dict(fakes.fake_env(gh_fixtures=path, gh_log=self.log), GLD_ENGINE_HOME=self.home)
        return github.Gh("acme/app", env=self.env, plugin_root=PLUGIN_ROOT)

    def local(self):
        with open(fakes.fixture("contracts", "sprint-state.example.json"), encoding="utf-8") as f:
            obj = json.load(f)
        obj["order"] = [101, 102, 103]
        obj["members"] = [m for m in obj["members"] if m["issue"] in (101, 102, 103)]
        for m in obj["members"]:
            if m["issue"] == 102:
                m.update(outcome="blocked", block="dep-not-done", cause=101, stop_reason=None, stop_detail=None)
            if m["issue"] == 103:
                m.update(outcome="done", block=None, cause=None, stop_reason=None, stop_detail=None, pr=903)
        store.save_sprint(self.sp, obj)
        log_lines(self.sp)

    def calls(self):
        return fakes.gh_calls(self.log)


class Collect(Base):
    def test_members_prs_order_waits_and_times(self):
        self.local()
        obj = F.collect(self.gh(), self.sp, now=NOW)
        self.assertEqual(obj["source"], "tracker")
        by = {m["issue"]: m for m in obj["members"]}
        self.assertEqual(obj["merge_order"]["planned"], [101, 102, 103])
        self.assertEqual(obj["merge_order"]["actual"], [{"issue": 103, "pr": 903, "merged_at": "2026-11-25T01:00:00Z"}])
        # 103: started 00:00 (log), merged 01:00; its PR created 00:10
        t = by[103]["times"]
        self.assertEqual((t["start_source"], t["cycle_s"], t["review_wait_s"], t["review_open"]),
                         ("sprint-log", 3600.0, 3000.0, False))
        # 101: an open draft PR since 00:30 → now (03:00), still open
        t = by[101]["times"]
        self.assertEqual((t["cycle_s"], t["review_wait_s"], t["review_open"], t["review_pr"]), (None, 9000.0, True, 900))
        self.assertEqual(by[101]["prs"][0]["draft"], True)
        # 102: blocked since 00:40 and never started again; its cause #101 is not merged → now, ongoing
        t = by[102]["times"]
        self.assertEqual((t["blocked_s"], t["blocked_ongoing"]), (8400.0, True))
        self.assertEqual(obj["summary"]["blocked_s"], 8400.0)
        # 102 waits on a human: the latest needs-human comment is the engine's stop comment
        self.assertTrue(by[102]["needs_human"])
        self.assertEqual(by[102]["human_wait_cause"], "reason blocked · step implement · leader env-problem")
        # the dependency rule is the supervisor's: #101 has an open PR and no state.json here → dep-not-done
        self.assertEqual(by[102]["dependency"], {"on": 101, "base": "blocked", "block": "dep-not-done"})
        self.assertIsNone(by[101]["dependency"])
        self.assertEqual((by[102]["outcome"], by[102]["block"], by[102]["cause"]), ("blocked", "dep-not-done", 101))
        s = obj["summary"]
        self.assertEqual((s["members"], s["merged"], s["needs_human"], s["dependency_blocked"]), (3, 1, 1, 1))
        self.assertEqual(s["cycle_s"]["n"], 1)
        self.assertEqual(obj["local"]["runs"], [1])
        self.assertEqual(obj["github"]["errors"], [])
        self.assertEqual(obj["github"]["calls"], len(self.calls()))
        self.assertFalse([c for c in self.calls() if "-X" in c["argv"] or c["stdin"]], "reads only")

    def test_no_local_record_still_reads_github(self):
        obj = F.collect(self.gh(), self.sp, now=NOW)
        self.assertIsNone(obj["local"])
        by = {m["issue"]: m for m in obj["members"]}
        self.assertIsNone(by[102]["times"]["blocked_s"])         # no log here: unknown, not 0
        self.assertIsNone(obj["summary"]["blocked_s"])
        self.assertIsNone(by[103]["times"]["cycle_s"])           # no start here
        self.assertEqual(by[103]["times"]["review_wait_s"], 3000.0)
        self.assertIsNone(by[102]["outcome"])
        self.assertFalse(os.path.exists(self.home), "a read creates no engine home")

    def test_a_failed_or_skipped_read_is_none_never_a_stop(self):
        self.local()
        failing = [{"args": ["api", R + "pulls?head=acme%3Agld%2F103&state=all"], "exit_code": 1, "stderr": "boom"}]
        obj = F.collect(self.gh(failing + RULES), self.sp, now=NOW)
        by = {m["issue"]: m for m in obj["members"]}
        self.assertIsNone(by[103]["prs"])
        self.assertIsNone(by[103]["times"]["review_wait_s"])
        self.assertTrue(any("gld/103" in e for e in obj["github"]["errors"]), obj["github"]["errors"])
        md = F.to_markdown(obj)
        self.assertIn("실패: PRs of gld/103", md)
        # the call limit: the tracker and one member only; the rest is "not read", the local record still counts
        obj = F.collect(self.gh(), self.sp, now=NOW, budget=measure.GhBudget(4, 60))
        self.assertEqual(obj["github"]["calls"], 4)
        self.assertTrue(obj["github"]["skipped"])
        self.assertEqual(obj["source"], "tracker")
        self.assertIn("상한으로 읽지 않음", F.to_markdown(obj))
        # the tracker itself not read: the members come from sprint.json
        obj = F.collect(self.gh(), self.sp, now=NOW, budget=measure.GhBudget(0, 60))
        self.assertEqual(obj["source"], "sprint.json")
        self.assertEqual([m["issue"] for m in obj["members"]], [101, 102, 103])
        self.assertIsNone(obj["tracker_issue"])
        self.assertIn("없음", F.to_markdown(obj))

    def test_no_sprint(self):
        gh = self.gh([{"args": ["issue", "view", "700", "--repo", "acme/app", "--json",
                                "number,title,body,labels,state,stateReason,createdAt"],
                       "json": {"number": 700, "title": "t", "body": "no table", "labels": [], "state": "OPEN"}}])
        obj = F.collect(gh, self.sp, now=NOW)
        self.assertEqual((obj["source"], obj["members"]), (None, []))
        self.assertIn("스프린트 없음", F.to_markdown(obj))

    def test_a_write_is_refused_before_it_is_made(self):
        bgh = F._ReadOnlyGh(self.gh(), measure.GhBudget(10, 60))
        for args in (("api", "-X", "POST", R + "issues/1/comments", "--input", "-"),
                     ("issue", "edit", "1"), ("api", R + "x", "-f", "a=b")):
            with self.assertRaises(github.GhError):
                bgh.call(*args)
        self.assertEqual(self.calls(), [])


class Pieces(unittest.TestCase):
    def test_cause_line(self):
        nh = "<!-- guild:needs-human -->\n"
        self.assertIsNone(F.cause_line([{"body": "hi"}]))
        self.assertEqual(F.cause_line([{"body": nh + "x\nambiguity: 범위\n## h"}]), "ambiguity: 범위")
        self.assertEqual(F.cause_line([{"body": nh + "x\n## 제목"}]), "## 제목")
        self.assertEqual(F.cause_line([{"body": nh + "x"}]), F.NO_CAUSE_LINE)
        self.assertEqual(F.cause_line([{"body": nh + "env: a"}, {"body": nh + "defect: b"}]), "defect: b")   # latest
        self.assertEqual(F.cause_line([{"body": ENGINE_STOP}]), "reason blocked · step implement · leader env-problem")

    def test_blocked_time(self):
        B, S = codes.SprintEvent.MEMBER_BLOCKED.value, codes.SprintEvent.MEMBER_START.value
        ev = [(B, "2026-11-25T00:00:00Z", 1), (S, "2026-11-25T01:00:00Z", None),
              (B, "2026-11-25T02:00:00Z", 1)]
        self.assertEqual(F.blocked_time(ev, {1: "2026-11-25T02:30:00Z"}, NOW), (5400.0, False))
        self.assertEqual(F.blocked_time(ev, {1: None}, NOW), (7200.0, True))
        self.assertEqual(F.blocked_time(ev[:2], {}, NOW), (3600.0, False))
        self.assertEqual(F.blocked_time([(S, "2026-11-25T00:00:00Z", None)], {}, NOW), (None, False))


class Command(Base):
    def test_cli_json_and_text(self):
        self.local()
        self.gh()
        out = io.StringIO()
        self.assertEqual(cli.main(["sprint", "facts", "--repo", "acme/app", "--tracker", "700", "--json"],
                                  environ=self.env, out=out, stage=4), 0, out.getvalue())
        obj = json.loads(out.getvalue())
        self.assertEqual(sorted(obj), sorted(["format", "repo", "tracker", "collected_at", "source", "tracker_issue",
                                              "local", "warnings", "members", "merge_order", "summary", "github",
                                              "definitions"]))
        out = io.StringIO()
        self.assertEqual(cli.main(["sprint", "facts", "--repo", "acme/app", "--tracker", "700"], environ=self.env,
                                  out=out, stage=4), 0)
        self.assertIn("# 스프린트 사실 — acme/app#700", out.getvalue())
        self.assertIn("| 머지 순서 (실제) | #103 |", out.getvalue())
        self.assertFalse([c for c in self.calls() if "-X" in c["argv"]])


if __name__ == "__main__":
    unittest.main()
