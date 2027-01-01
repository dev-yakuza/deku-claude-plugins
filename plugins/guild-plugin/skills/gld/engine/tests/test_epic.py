"""1.1.0 E4–E6 — the epic supervisor with doubles for every seam (readiness/v110/epic.md §4): a child engine is an exit
code plus the state.json it leaves (tests.test_sprint's doubles), GitHub is a dict world, records are real."""

import io
import os
import tempfile
import time
import unittest

from gxengine import codes, epic, github, paths as pathsmod, store
from tests import test_sprint as TS

REPO, P = TS.REPO, 500
NOON = TS.NOON


class Hub:
    """epic.EpicUnits.github over a dict world: the child list, comments, labels, the close, new children."""

    def __init__(self):
        self.items, self.comments, self.labels, self.closed, self.made, self.fail = {}, {}, [], [], [], set()

    def child(self, n, deps="", parent=P, state="OPEN", reason=None):
        body = f"Parent Issue: #{parent}\n" + (f"Depends on: {deps}\n" if deps else "") + "\nwork\n"
        self.items[n] = {"number": n, "body": body, "labels": [{"name": "guild:child"}], "state": state,
                         "state_reason": reason}

    def child_issues(self, gh):
        if "list" in self.fail:
            raise github.GhError("fake list failed")
        return [dict(v) for _, v in sorted(self.items.items())]

    def upsert_marked(self, gh, number, comment_id, body, marker, known=None):
        cid = comment_id or 8000 + len(self.comments)
        self.comments[cid] = (number, marker, body)
        return cid

    def add_label(self, gh, number, name, known=None):
        self.labels.append(("+", number, name))

    def remove_label(self, gh, number, name):
        self.labels.append(("-", number, name))

    def close_completed(self, gh, number):
        self.closed.append(number)

    def create_child(self, gh, title, body, marker):
        n = 600 + len(self.made)
        self.made.append((n, title, body, marker))
        self.items[n] = {"number": n, "body": body, "labels": [{"name": "guild:child"}], "state": "OPEN",
                         "state_reason": None}
        return n


class Case(TS.Case):
    ROWS = TS.rows(101)

    def setUp(self):
        super().setUp()
        self.hub = Hub()
        self.verdicts = []
        self.until = None

    def integrate(self, req):
        self.requests = getattr(self, "requests", []) + [req]
        got = self.verdicts.pop(0) if self.verdicts else {"verdict": "pass", "rows": [], "cost_usd": 1.25}
        return dict({"rows": [], "seams": [], "gaps": [], "note": None, "cost_usd": 1.0, "failed": None}, **got)

    def eunits(self):
        return epic.EpicUnits(spawn_member=self.spawn, tracker=self.tracker, git=self.git, github=self.hub,
                              integrate=self.integrate, now=lambda: self.t, sleep=self.sleep)

    def go(self, answer=None, mode="unattended", sprint=None):
        o = epic.EpicOptions(repo=REPO, parent=P, mode=mode, checkout=self.tmp, plugin_root=self.plugin,
                             engine_home=self.home, environ=self.env, out=self.out, stage=4, gh=object(),
                             issue={"number": P, "body": "AC", "comments": []}, default_branch="main",
                             config=None, answer=answer, sprint=sprint, until=self.until)
        return epic.run(o, self.eunits())

    def rec(self):
        return store.load_epic(pathsmod.EnginePaths(self.home, REPO, P))

    def rows(self):
        return {r["issue"]: r for r in self.rec()["children"]}

    def started(self):
        return [i for i, _ in self.spawned]

    def close(self, n, reason="COMPLETED"):
        self.hub.items[n].update(state="CLOSED", state_reason=reason)
        self.tracker.issues[n] = {"state": "CLOSED", "state_reason": reason}


class Chain(Case):
    def setUp(self):
        super().setUp()
        self.hub.child(11)
        self.hub.child(12, "#11")
        self.hub.child(13)

    def test_a_sibling_stacks_on_the_one_before_and_the_epic_waits_for_merges(self):
        self.assertEqual(self.go(), epic.EXIT_NEEDS_HUMAN)
        self.assertEqual(self.started(), [11, 12, 13])
        argv = dict(self.spawned)
        self.assertIn("--epic", argv[11])
        self.assertEqual(argv[11][argv[11].index("--epic") + 1], str(P))
        self.assertEqual(argv[11][argv[11].index("--base-branch") + 1], "main")
        self.assertEqual(argv[12][argv[12].index("--base-branch") + 1], "gld/11")
        self.assertIn("--draft", argv[12])                         # squash only (U1)
        self.assertNotIn("--sprint", argv[11])
        s = self.rec()
        self.assertEqual((s["state"], s["stop"]["reason"], s["stop"]["detail"]), ("waiting", "epic-waiting", ["merge"]))
        self.assertEqual([r["outcome"] for r in s["children"]], ["done", "done", "done"])
        self.assertEqual(s["children"][1]["base"]["stacked_on"], 11)
        number, marker, body = self.hub.comments[s["summary_comment_id"]]
        self.assertEqual(number, P)
        self.assertIn("#12", body)
        # 1.5.13 D (X2): epic-waiting is one of codes.WAITING_STOPS — it asks nobody, the parent gets no needs-human
        self.assertNotIn(("+", P, github.NEEDS_HUMAN_LABEL), self.hub.labels)
        self.assertIn(("-", P, github.NEEDS_HUMAN_LABEL), self.hub.labels)
        self.assertFalse(codes.waits_for_person(s["stop"]))
        self.hub.labels.clear()
        self.assertEqual(self.go(answer={"answer": "escalate"}), epic.EXIT_NEEDS_HUMAN)   # review of X2
        self.assertEqual(self.hub.labels, [("+", P, github.NEEDS_HUMAN_LABEL)], "escalated: a person's wait")
        self.assertTrue(codes.waits_for_person(self.rec()["stop"]))

    def test_a_rerun_without_progress_starts_nothing(self):
        self.go()
        n = len(self.spawned)
        self.assertEqual(self.go(), epic.EXIT_NEEDS_HUMAN)
        self.assertEqual(len(self.spawned), n)
        self.assertEqual(self.rec()["run"], 2)
        self.assertEqual(self.rec()["stop"]["detail"], ["merge"])

    def test_all_closed_runs_the_integration_check_and_closes_the_parent(self):
        for n in (11, 12, 13):
            self.close(n)
        self.assertEqual(self.go(), epic.EXIT_OK)
        self.assertEqual(self.started(), [])
        s = self.rec()
        self.assertEqual((s["state"], s["integration"]["status"]), ("done", "pass"))
        self.assertEqual(self.hub.closed, [P])
        self.assertIn(("+", P, github.DONE_LABEL), self.hub.labels)
        self.assertIn(("-", P, github.EPIC_LABEL), self.hub.labels)
        self.assertEqual(s["totals"]["cost_usd"], 1.25)
        self.assertEqual([r["issue"] for r in self.requests[0]["children"]], [11, 12, 13])
        markers = [m for _, m, _ in self.hub.comments.values()]
        self.assertIn(epic.INTEGRATION_MARKER, markers)

    def test_a_gap_makes_supplement_children_once_then_stops(self):
        for n in (11, 12, 13):
            self.close(n)
        gap = {"verdict": "gap", "gaps": [{"key": "g1", "title": "missing export", "body": "AC 2", "depends": [12]}],
               "recommendation": None, "note": "AC 2 is not met"}
        self.verdicts = [gap]
        self.assertEqual(self.go(), epic.EXIT_NEEDS_HUMAN)
        self.assertEqual([n for n, *_ in self.hub.made], [600])
        self.assertEqual(self.hub.made[0][1], "missing export")        # 1.1.9: no `[Guild子]` mark in the title
        self.assertIn("Parent Issue: #500", self.hub.made[0][2])
        self.assertIn("Depends on: #12", self.hub.made[0][2])
        self.assertEqual(self.started(), [600])                    # the epic went on with the new child
        s = self.rec()
        self.assertEqual(s["integration"]["supplements"], [600])
        self.assertEqual(s["stop"]["reason"], "epic-waiting")
        self.close(600)
        self.verdicts = [dict(gap)]
        self.hub.labels.clear()
        self.assertEqual(self.go(), epic.EXIT_NEEDS_HUMAN)
        self.assertEqual(len(self.hub.made), 1)                    # the second gap is a human's (Q2)
        self.assertEqual(self.rec()["stop"]["reason"], "integration-gap")
        self.assertIn(("+", P, github.NEEDS_HUMAN_LABEL), self.hub.labels)   # 1.5.13 D: every other stop asks a person
        self.assertEqual(self.go(), epic.EXIT_NEEDS_HUMAN)          # no answer: it stays
        self.assertEqual(self.go(answer={"answer": "close-as-decided", "note": "accepted"}), epic.EXIT_OK)
        self.assertEqual((self.rec()["state"], self.rec()["integration"]["status"]), ("done", "decided"))
        self.assertEqual([r["issue"] for r in self.rec()["children"]], [11, 12, 13, 600], "the children stay recorded")
        self.assertEqual(self.hub.closed, [P])

    def test_an_answer_that_does_not_fit_is_refused(self):
        self.go()
        self.assertEqual(self.go(answer={"answer": "close-as-decided"}), epic.EXIT_REFUSED)
        self.assertIn("not allowed", self.out.getvalue())

    def test_escalate_keeps_the_stop_and_a_later_run_starts_nothing(self):
        self.go()
        n = len(self.spawned)
        self.assertEqual(self.go(answer={"answer": "escalate"}), epic.EXIT_NEEDS_HUMAN)
        self.assertTrue(self.rec()["stop"]["escalated"])
        self.assertEqual(len(self.rec()["children"]), 3, "the children stay recorded")
        self.assertEqual(self.go(), epic.EXIT_NEEDS_HUMAN)
        self.assertEqual(len(self.spawned), n)
        self.assertEqual(self.go(answer={"answer": "rerun"}), epic.EXIT_NEEDS_HUMAN)
        self.assertFalse(self.rec()["stop"]["escalated"])

    def test_a_stopped_child_holds_its_dependant_and_says_answer(self):
        self.script[11] = [(10, TS.state(11, done=False, stop={}))]
        self.go()
        r = self.rows()
        self.assertEqual(r[11]["outcome"], "stopped")
        self.assertEqual((r[12]["outcome"], r[12]["block"], r[12]["cause"]), ("blocked", "dep-stopped", 11))
        self.assertEqual(self.started(), [11, 13])
        self.assertEqual(self.rec()["stop"]["detail"], ["answer", "merge"])
        self.assertIn("/gld resume 11", epic.status_text(self.rec()))

    def test_a_child_that_stopped_before_its_plan_holds_its_dependant_one_after_it_does_not(self):
        """1.0.6 (word_app epic #1405): #1619 stopped at the plan-gate having changed nothing — its work had not
        begun — and #1620..#1623 each started on main. The epic decides with the sprint's relaxation (memberrun):
        a stop of the start procedure holds the dependant (dep-stopped); a stop after the plan with no change
        outside docs/specs/11/ lets it start on the default branch, not stacked."""
        for st, want in ((TS.preplan(11), "dep-stopped"), (TS.planned(11, "reproduce"), "done")):
            with self.subTest(step=st["stop"]["step"]):
                self.setUp()
                self.hub.child(11)
                self.hub.child(12, "#11")
                self.hub.child(13)
                self.git.changes = {TS.MAIN: ["docs/specs/11/analysis.md", "docs/specs/11/procedure.yaml"]}
                self.script[11] = [(10, st)]
                self.go()
                r = self.rows()
                self.assertEqual(r[11]["outcome"], "stopped")
                self.assertEqual(r[12]["block"] or r[12]["outcome"], want)
                if want == "dep-stopped":
                    self.assertEqual(self.started(), [11, 13])
                    self.assertNotIn("instead of waiting", self.out.getvalue())
                else:
                    self.assertEqual(self.started(), [11, 12, 13])
                    argv = dict(self.spawned)[12]
                    self.assertEqual(argv[argv.index("--base-branch") + 1], "main")
                    self.assertNotIn("--draft", argv)
                    self.assertIn("#12: dependency #11 stopped at reproduce (blocked) without a change outside "
                                  "docs/specs/11/", self.out.getvalue())

    def test_the_window_end_starts_no_more_children(self):
        self.until = NOON - 1
        self.assertEqual(self.go(sprint=TS.T), epic.EXIT_NEEDS_HUMAN)
        self.assertEqual(self.started(), [])
        self.assertIn("window", self.rec()["stop"]["detail"])

    def test_a_sprint_stop_ends_the_epic_before_the_next_child(self):
        sp = pathsmod.SprintPaths(self.home, REPO, TS.T)
        os.makedirs(sp.dir)
        with open(sp.stop_asked, "w") as f:
            f.write("x\n")
        self.assertEqual(self.go(sprint=TS.T), epic.EXIT_NEEDS_HUMAN)
        self.assertEqual(self.started(), [])
        self.assertIn("halt", self.rec()["stop"]["detail"])
        self.assertIn("asked to stop", self.rec()["stop"]["note"])

    def test_inside_a_sprint_the_children_name_it(self):
        self.go(sprint=TS.T)
        argv = dict(self.spawned)[11]
        self.assertEqual(argv[argv.index("--sprint") + 1], str(TS.T))

    def test_a_changed_engine_halts_before_the_next_child(self):
        def change(on_tick):
            self.write_plugin("x = 2\n")
            return 0, TS.state(11, pr=911)
        self.script[11] = [change]
        self.assertEqual(self.go(), epic.EXIT_NEEDS_HUMAN)
        self.assertEqual(self.started(), [11])
        self.assertIn("halt", self.rec()["stop"]["detail"])


class Shapes(Case):
    def test_outside_dependency_open_waits_and_says_outside(self):
        self.hub.child(21, "#77")
        self.tracker.issues[77] = {"state": "OPEN"}
        self.go()
        r = self.rows()[21]
        self.assertEqual((r["block"], r["cause"]), ("dep-not-done", 77))
        self.assertEqual(self.rec()["stop"]["detail"], ["outside"])
        self.assertEqual(self.started(), [])

    def test_a_dropped_child_blocks_its_dependant_as_not_planned(self):
        self.hub.child(31)
        self.hub.child(32, "#31")
        self.close(31, "NOT_PLANNED")
        self.go()
        r = self.rows()
        self.assertEqual(r[31]["outcome"], "dropped")
        self.assertEqual(r[32]["block"], "dep-not-planned")
        self.assertEqual(self.rec()["stop"]["detail"], ["answer"])

    def test_two_unmerged_siblings_without_one_top_wait(self):
        self.hub.child(41)
        self.hub.child(42)
        self.hub.child(43, "#41, #42")
        self.go()
        r = self.rows()[43]
        self.assertEqual(r["block"], "dep-unmerged")
        self.assertEqual(self.started(), [41, 42])

    def test_no_children_stops_no_children(self):
        self.hub.child(51, parent=999)
        self.assertEqual(self.go(), epic.EXIT_NEEDS_HUMAN)
        self.assertEqual(self.rec()["stop"]["reason"], "epic-no-children")
        self.assertEqual(epic.allowed_answers(self.rec()["stop"]), ("escalate",))

    def test_a_cycle_stops_unreadable(self):
        self.hub.child(61, "#62")
        self.hub.child(62, "#61")
        self.assertEqual(self.go(), epic.EXIT_NEEDS_HUMAN)
        s = self.rec()
        self.assertEqual(s["stop"]["reason"], "epic-unreadable")
        self.assertIn("#61", s["stop"]["note"])

    def test_a_quota_stop_of_a_child_waits_for_quota(self):
        self.hub.child(71)
        self.hub.child(72)
        st = TS.state(71, done=False, stop={"reason": "infra-stop", "detail": "quota", "reset_at": NOON + 3600})
        self.script[71] = [(10, st)]
        self.go()
        r = self.rows()
        self.assertEqual((r[71]["block"], r[72]["block"]), ("quota", "quota"))
        self.assertEqual(self.started(), [71])
        self.assertEqual(self.rec()["stop"]["detail"], ["quota"])

    def test_check_and_the_child_rule_read_only(self):
        self.hub.child(81)
        self.hub.child(82, "#81")
        rep = epic.look(object(), self.eunits(), self.home, REPO, P, "main")
        now = {r["issue"]: (r["now"], r["block"]) for r in rep["children"]}
        self.assertEqual(now, {81: ("startable", None), 82: ("blocked", "dep-not-done")})
        self.assertIn("startable now: #81", epic.check_text(rep))
        ok, text = epic.child_rule(object(), self.eunits(), self.home, REPO, 81, P, "main")
        self.assertTrue(ok)
        ok, text = epic.child_rule(object(), self.eunits(), self.home, REPO, 82, P, "main")
        self.assertFalse(ok)
        self.assertIn(f"run /gld dev {P}", text)
        self.assertEqual(self.spawned, [])


class Wiring(unittest.TestCase):
    """The child's side: its start input, its state, its PR body (epic.md §4.8, §4.12)."""

    def test_a_start_input_names_its_sprint_or_its_epic(self):
        from gxengine import driver
        sha = "a" * 40
        self.assertIsNone(driver.StartOptions(sha, "main", epic=P).problem("unattended", 4))
        self.assertIsNone(driver.StartOptions(sha, "main", sprint=700, epic=P).problem("unattended", 4))
        self.assertIn("names its sprint", driver.StartOptions(sha, "main").problem("unattended", 4))
        self.assertIn("by number", driver.StartOptions(sha, "main", epic=True).problem("unattended", 4))

    def test_the_pr_body_says_part_of_and_never_closes_the_parent(self):
        from gxengine import github, prbody
        lines = prbody._epic_lines(P)
        self.assertIn(f"Part of #{P}", lines[0])
        self.assertFalse(github.body_closes("\n".join(lines), REPO, P))
        self.assertEqual(prbody._epic_lines(None), [])
        with self.assertRaises(prbody.PrBodyError):
            prbody._epic_lines("500")

    def test_the_epic_stops_and_their_answers(self):
        self.assertEqual(set(codes.EPIC_ALLOWED_ANSWERS) - {"engine-error", "infra-stop"},      # 1.5.7 E P8
                         {"epic-waiting", "epic-no-children", "epic-unreadable", "integration-gap"})
        self.assertEqual(epic.allowed_answers({"reason": "integration-gap"}), ("rerun", "close-as-decided", "escalate"))
        self.assertEqual(epic.allowed_answers(None), ())


def epic_record(parent, state, stop=None):
    return {"format": 1, "repo": REPO, "parent": parent, "mode": "unattended", "sprint": TS.T, "run": 1,
            "plugin_version": "9.9.9", "engine_sha256": "0" * 64, "started": "2026-11-25T01:02:03Z",
            "updated": "2026-11-25T01:02:03Z", "state": state, "stop": stop, "children_hash": None, "order": [],
            "quota_reset_at": None, "children": [],
            "integration": {"status": "pass" if state == "done" else "pending", "attempts": 0, "comment_id": None,
                            "cost_usd": 0.0, "supplements": [], "gaps": []},
            "summary_comment_id": None, "closed": None, "totals": {"cost_usd": 0.0}}


WAITING = {"status": "needs_human", "reason": "epic-waiting", "detail": ["merge"], "note": "n",
           "at": "2026-11-25T01:02:03Z", "escalated": False, "recommendation": None}


class SprintMember(TS.Case):
    """E6 (epic.md §4.10): an epic member of a sprint runs as its own engine and is judged from epic.json."""
    ROWS = TS.rows(101, (102, 101), 103)
    ON = b'{"format": 1, "features": {"epics": true}}\n'

    def epic(self, rc, state, stop=None, close=False):
        def run(on_tick):
            store.save_epic(pathsmod.EnginePaths(self.home, REPO, 101), epic_record(101, state, stop))
            if close:
                self.tracker.issues[101] = {"labels": ["guild:children"], "state": "CLOSED", "state_reason": "COMPLETED"}
            return rc, None
        return run

    def setUp(self):
        super().setUp()
        self.tracker.issues = {101: {"labels": ["guild:children"]}}
        self.git.config = ("100644", "x", self.ON)

    def test_waiting_is_stopped_and_holds_its_dependants(self):
        self.script[101] = [self.epic(10, "waiting", WAITING)]
        self.run_sprint()
        self.assertEqual(self.outcomes(), {101: "stopped", 102: "dep-stopped", 103: "done"})
        tail = dict(self.spawned)[101]
        self.assertEqual(tail[tail.index("--epic-run") + 1], str(TS.T))
        self.assertNotIn("--base-sha", tail)
        row = next(r for r in store.load_sprint(self.sp)["members"] if r["issue"] == 101)
        self.assertEqual(row["stop_reason"], "epic-waiting")
        end = next(l for l in self.log("member-end") if l["issue"] == 101)
        self.assertEqual(end["data"]["stop_status"], "needs_human", "1.5.10 M: the epic record's stop status")
        self.assertNotIn("stop_escalated", end["data"])
        self.assertFalse(codes.ended_waiting_for_person(end["data"]), "1.5.13 D: epic-waiting asks nobody")

    def test_an_escalated_wait_is_a_person_s(self):
        """1.5.13 D (review of X2): an epic-waiting a person escalated — member-end data.stop_escalated, a human wait."""
        self.script[101] = [self.epic(10, "stopped", dict(WAITING, escalated=True))]
        self.run_sprint()
        end = next(l for l in self.log("member-end") if l["issue"] == 101)
        self.assertEqual((end["data"]["stop_reason"], end["data"]["stop_escalated"]), ("epic-waiting", True))
        self.assertTrue(codes.ended_waiting_for_person(end["data"]))

    def test_a_closed_epic_lets_its_dependants_start_on_the_default_branch(self):
        self.script[101] = [self.epic(0, "done", close=True)]
        self.run_sprint()
        self.assertEqual(self.outcomes(), {101: "closed", 102: "done", 103: "done"})
        tail = dict(self.spawned)[102]
        self.assertEqual(tail[tail.index("--base-branch") + 1], "main")

    def test_a_window_gives_the_epic_its_end(self):
        from gxengine import sprintdag
        self.assertIsNone(sprintdag.window_end(None, NOON))
        end = sprintdag.window_end("09:00-18:00", NOON)
        self.assertEqual(end - NOON, 6 * 3600)
        self.assertEqual(sprintdag.window_end("22:00-02:00", NOON) - NOON, 14 * 3600)


class Cli(Case):
    """E8: `engine.py epic check`, `status` of a parent, `owned` (P5) counts epic.json."""

    def setUp(self):
        super().setUp()
        self.hub.child(11)
        self.hub.child(12, "#11")

    def cli(self, *argv):
        from unittest import mock
        from gxengine import cli, driver
        out = io.StringIO()
        units = driver.Units(epic=self.eunits(), make_gh=lambda repo, environ, root: type("G", (), {"repo": repo})())
        env = dict(self.env, GLD_ENGINE_HOME=self.home)
        with mock.patch.object(cli.sprinttracker, "default_branch", return_value="main"):
            rc = cli.main(list(argv), environ=env, out=out, units=units)
        return rc, out.getvalue()

    def test_epic_check_reads_only(self):
        rc, text = self.cli("epic", "check", "--repo", REPO, "--issue", str(P))
        self.assertEqual(rc, 0, text)
        self.assertIn("startable now: #11", text)
        self.assertIn("#12", text)
        rc, text = self.cli("epic", "check", "--repo", REPO, "--issue", str(P), "--json")
        import json
        rep = json.loads(text)
        self.assertEqual([r["now"] for r in rep["children"]], ["startable", "blocked"])
        self.assertEqual(self.spawned, [])
        self.assertFalse(os.path.exists(store.epic_file(pathsmod.EnginePaths(self.home, REPO, P))))

    def test_a_cycle_is_refused(self):
        self.hub.child(11, "#12")
        rc, text = self.cli("epic", "check", "--repo", REPO, "--issue", str(P))
        self.assertEqual(rc, 4)
        self.assertIn("cycle", text)

    def test_status_of_a_parent_and_owned(self):
        from gxengine import cli
        self.go()
        rep = cli.status_report(pathsmod.EnginePaths(self.home, REPO, P))
        self.assertTrue(rep["exists"])
        self.assertEqual(rep["epic"]["stop"]["reason"], "epic-waiting")
        text = cli._format_status(rep)
        self.assertIn(f"- Epic {REPO}#{P}: waiting — epic-waiting (merge)", text)
        self.assertNotIn("no engine state", text)
        self.assertIn("#11", text)
        self.assertTrue(epic.has_record(self.home, REPO, P))

    def test_a_resume_of_the_parent_checks_the_answer(self):
        from gxengine import cli
        self.go()
        args = cli.build_parser().parse_args(["resume", "--repo", REPO, "--issue", str(P), "--answer", "close-as-decided",
                                              "--close-reason", "completed"])
        out = io.StringIO()
        self.assertEqual(cli._check_resume(args, pathsmod.EnginePaths(self.home, REPO, P), out), 4)
        self.assertIn("an epic's answer takes no", out.getvalue())
        args = cli.build_parser().parse_args(["resume", "--repo", REPO, "--issue", str(P), "--answer", "rerun"])
        self.assertIsNone(cli._check_resume(args, pathsmod.EnginePaths(self.home, REPO, P), io.StringIO()))
        args = cli.build_parser().parse_args(["resume", "--repo", REPO, "--issue", str(P)])
        self.assertIsNone(cli._check_resume(args, pathsmod.EnginePaths(self.home, REPO, P), io.StringIO()))


if __name__ == "__main__":
    unittest.main()
