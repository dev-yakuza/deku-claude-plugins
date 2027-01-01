"""1.4.0 F1-3 — the flow's queue (gxengine/flowqueue.py, pure) and its facts (flow.gather, `engine.py flow queue`).

v140/f1-flow-mode-design.md §1: the nine skip reasons, the order (continue > answered > triage P1–P3 > number), the
way in (guild:ready; guild:next-sprint only with features.triage), the same facts → the same queue."""

import copy
import io
import json
import os
import tempfile
import unittest

from gxengine import cli, codes, flow, flowqueue as Q, github, paths as pathsmod, store
from tests import test_sprint as TS

NOW = 1_800_000_000.0


def row(n, *labels, body="", state="OPEN"):
    return {"number": n, "state": state, "labels": list(labels) or ["guild:ready"], "body": body}


def local(record=True, mode="unattended", stop=None, finished=False, **kw):
    return dict({"record": record, "mode": mode, "stop": stop, "finished": finished, "running": False,
                 "epic_waiting_until": None}, **kw)


def needs_human(reason="blocked", detail=None, reset_at=None):
    return {"status": "needs_human", "reason": reason, "detail": detail, "reset_at": reset_at}


class Skips(unittest.TestCase):
    def one(self, issue, **facts):
        facts.setdefault("now", NOW)
        got = Q.build(dict(facts, issues=[issue]))
        return (got["skipped"][0]["reason"], got["skipped"][0]["until"]) if got["skipped"] else None

    def test_each_reason(self):
        """§1.2: every one of the nine reasons, from its own fact."""
        K = codes.FlowSkip
        cases = {
            K.EXCLUDED_KIND: [dict(issue=row(1, "guild:ready", "type:docs")), dict(issue=row(1, "guild:ready", "type:chore")),
                              dict(issue=row(1, "guild:ready", "guild:sprint")), dict(issue=row(1, "guild:ready", "guild:flow")),
                              dict(issue=row(1, "guild:ready", "guild:child")),
                              dict(issue=row(1, "guild:ready", "Guild:Proposal"))],
            K.IN_SPRINT: [dict(issue=row(1), sprint_members=[1])],
            K.TAKEN: [dict(issue=row(1), closing={1: [9]}), dict(issue=row(1), branches=[1]),
                      dict(issue=row(1, "guild:ready", "guild:done")), dict(issue=row(1), local={1: local(finished=True)})],
            K.NEEDS_HUMAN: [dict(issue=row(1), local={1: local(stop=needs_human())}),
                            dict(issue=row(1, "guild:ready", "guild:needs-human"))],
            K.ATTENDED_RUN: [dict(issue=row(1), local={1: local(mode="attended")})],
            K.ENGINE_BUSY: [dict(issue=row(1), busy=[7])],
            K.DEP_UNMERGED: [dict(issue=row(1, body="Depends on: #5\n"), deps={1: [5]}),
                             dict(issue=row(1, body="Depends on: #5, #6\n"), deps={1: [5, 6]}, closing={5: [90]})],
            K.DEP_PR_OPEN: [dict(issue=row(1, body="Depends on: #5\n"), deps={1: [5]}, closing={5: [90]}),   # 1.5.7 D
                            dict(issue=row(1, body="Depends on: #5, #6\n"), deps={1: [5, 6]}, dep_merged=[6],
                                 closing={5: [90]})],
            K.UNSUPPORTED_EPIC: [dict(issue=row(1, "guild:ready", "guild:children"))],
            K.RETRY_AFTER: [dict(issue=row(1), local={1: local(stop=needs_human("infra-stop", "quota", NOW + 60))}),
                            dict(issue=row(1, "guild:ready", "guild:children"), epics_on=True,
                                 local={1: local(epic_waiting_until=NOW + 600)})],
            K.SHARE_FULL: [dict(issue=row(1, "guild:ready", "guild:maintenance"),      # 1.5.0 item 2
                                maintenance={"on": True, "kinds": {7: "deps", 8: "deps"}, "recent": [7, 8]})],
            K.MAINTENANCE_OFF: [dict(issue=maint(1, "deps")), dict(issue=maint(1, "security"), maintenance=None),
                                dict(issue=maint(1, "deps"), maintenance={"on": False})],     # 1.5.0 M2b-D1
            K.PREREQUISITE_WAIT: [dict(issue=row(1), local={1: local(stop=needs_human("prerequisite-wait"),    # 1.5.7 P5
                                                                     prerequisites=[5])}),
                                  dict(issue=row(1), local={1: local(stop=needs_human("prerequisite-wait"),
                                                                     prerequisites=[5, 6])}, prereq_settled=[6])],
        }
        self.assertEqual(set(cases), set(K), "every reason has a case")
        for reason, rows in cases.items():
            for facts in rows:
                with self.subTest(reason=reason, facts=facts):
                    issue = facts.pop("issue")
                    self.assertEqual(self.one(issue, **facts)[0], reason.value)

    def test_the_engine_s_proposal_labels(self):
        """1.4.0 merge 2 (wiring d): the flow skips a guild:proposal issue by the same name the driver refuses it with
        (GP6); a guild:health issue (H-7: no person's approval) and a guild:watch one are not a kind the flow skips —
        they come in when they are Ready, like any other."""
        self.assertEqual(Q.PROPOSAL_LABEL, github.PROPOSAL_LABEL)
        self.assertNotIn(github.HEALTH_LABEL, Q.EXCLUDED_LABELS)
        self.assertNotIn(github.WATCH_LABEL, Q.EXCLUDED_LABELS)
        self.assertIsNone(self.one(row(1, "guild:ready", github.HEALTH_LABEL, "type:refactor")))
        self.assertEqual(Q.entry_labels(True), ["guild:ready", "guild:next-sprint"])   # guild:health is no way in

    def test_what_passes(self):
        """The facts that do not hold an Issue back: its own branch with records here, a merged dependency, an epic
        with the switch on, a child of an epic that is itself an epic parent row, a quota stop past its reset, an
        answered stop, a waiting epic past its time."""
        self.assertIsNone(self.one(row(1), branches=[1], local={1: local()}))
        self.assertIsNone(self.one(row(1, body="Depends on: #5"), deps={1: [5]}, dep_merged=[5]))
        self.assertIsNone(self.one(row(1, "guild:ready", "guild:children"), epics_on=True))
        self.assertIsNone(self.one(row(1), local={1: local(stop=needs_human("infra-stop", "quota", NOW - 1))}))
        self.assertIsNone(self.one(row(1), local={1: local(stop=needs_human())}, answered=[1]))
        self.assertIsNone(self.one(row(1, "guild:ready", "guild:children"), epics_on=True,
                                   local={1: local(epic_waiting_until=NOW - 1)}))

    def test_a_prerequisite_wait_goes_on_once_none_is_open(self):
        """1.5.7 P5: a prerequisite-wait item whose prerequisites GitHub says are all settled (merged, closed, gone) is
        no skip — it goes on (continue: the engine reads them again itself); it is never a needs-human skip, and an
        inbox answer takes it as any stop."""
        wait = needs_human("prerequisite-wait")
        got = Q.build({"issues": [row(1)], "local": {1: local(stop=wait, prerequisites=[5, 6])},
                       "prereq_settled": [5, 6], "now": NOW})
        self.assertEqual((got["queue"], got["skipped"]), ([{"issue": 1, "rank": "ready", "action": "continue"}], []))
        got = Q.build({"issues": [row(1)], "local": {1: local(stop=wait, prerequisites=[5])}, "answered": [1],
                       "now": NOW})
        self.assertEqual(got["queue"], [{"issue": 1, "rank": "answered", "action": "answer"}])
        self.assertEqual(self.one(row(1), local={1: local(stop=wait, prerequisites=[])}), None)
        # one closed without a merge: it goes on at once, although another is still open (a person's plan gate)
        got = Q.build({"issues": [row(1)], "local": {1: local(stop=wait, prerequisites=[5, 6])},
                       "prereq_settled": [5], "prereq_dropped": [5], "now": NOW})
        self.assertEqual(got["queue"], [{"issue": 1, "rank": "ready", "action": "continue"}])
        self.assertEqual(self.one(row(1), local={1: local(stop=wait, prerequisites=[5, 6])}, prereq_settled=[5]),
                         ("prerequisite-wait", None), "one merged, one still open: it waits")
        # its own `Depends on:` line still counts as before
        self.assertEqual(self.one(row(1, body="Depends on: #9"), local={1: local(stop=wait, prerequisites=[5])},
                                  prereq_settled=[5], deps={1: [9]})[0], "dep-unmerged")

    def test_retry_after_says_until(self):
        self.assertEqual(self.one(row(1), local={1: local(stop=needs_human("infra-stop", "quota", NOW + 60))}),
                         ("retry-after", NOW + 60))

    def test_closed_and_twice(self):
        got = Q.build({"issues": [row(1, state="CLOSED"), row(2), row(2, "guild:ready", "type:docs")], "now": NOW})
        self.assertEqual((got["queue"], got["skipped"]), ([{"issue": 2, "rank": "ready", "action": "dev"}], []))


class Passing(unittest.TestCase):
    """1.4.3 (word_app flow run 2, 12-11: engine-busy skips ended the flow drained): every skip reason is either 'not
    now' (passes on its own — the flow waits) or 'not for this flow' (a person's act or another run's — drained)."""

    TABLE = {"excluded-kind": False, "in-sprint": False, "taken": False, "needs-human": False, "attended-run": False,
             "engine-busy": True, "dep-unmerged": False, "unsupported-epic": False, "retry-after": True,
             "dep-pr-open": True,                                 # 1.5.7 D (H6): its pull request is open
             "share-full": False,                                 # 1.5.0 item 2: only another new start frees it
             "maintenance-off": False,                            # 1.5.0 M2b-D1: a person turns the switch on
             "prerequisite-wait": False}                          # 1.5.7 P5: like dep-unmerged

    def test_every_reason_is_sorted(self):
        self.assertEqual(set(codes.FLOW_SKIP_PASSES), set(codes.FlowSkip.values()), "a new reason must be sorted")
        self.assertEqual(codes.FLOW_SKIP_PASSES, self.TABLE)

    def test_a_dependency_with_an_open_pull_request_passes(self):
        """1.5.7 D (H6, decided 12-23): `dep-unmerged` is 'not now' only while the dependency's pull request is open —
        the flow waits (the wait cap ends a merge that never comes); with none it stays 'not for this flow'."""
        facts = {"issues": [row(3, body="Depends on: #9")], "deps": {3: [9]}, "closing": {9: [50]}, "now": NOW}
        self.assertEqual([(s["issue"], s["reason"]) for s in Q.passing(Q.build(facts))], [(3, "dep-pr-open")])
        facts["closing"] = {}
        got = Q.build(facts)
        self.assertEqual((got["skipped"][0]["reason"], Q.passing(got)), ("dep-unmerged", []))

    def test_passing_of_a_build(self):
        facts = {"issues": [row(1), row(2, "guild:ready", "type:docs"), row(3, body="Depends on: #9"),
                            row(4, "guild:ready", "guild:done")], "deps": {3: [9]}, "busy": [77], "now": NOW}
        got = Q.build(facts)
        self.assertEqual(got["queue"], [])
        self.assertEqual([(s["issue"], s["reason"]) for s in Q.passing(got)], [(1, "engine-busy")])
        facts["busy"] = []
        got = Q.build(facts)
        self.assertEqual(([q["issue"] for q in got["queue"]], Q.passing(got)), ([1], []))
        self.assertEqual(Q.passing(Q.build({"issues": [row(2, "guild:ready", "type:docs"), row(4, "guild:ready",
                                                                                              "guild:done")]})), [])

    def test_retry_after_keeps_its_until(self):
        got = Q.build({"issues": [row(1)], "local": {1: local(stop=needs_human("infra-stop", "quota", NOW + 60))},
                       "now": NOW})
        self.assertEqual(Q.passing(got), [{"issue": 1, "reason": "retry-after", "until": NOW + 60}])


class Order(unittest.TestCase):
    def test_continue_answered_triage_number(self):
        """§1.3: this flow's own item first, then an answered stop, then the triage priorities, then by number."""
        facts = {"issues": [row(9), row(3), row(8, "guild:next-sprint"), row(7, "guild:next-sprint"),
                            row(6, "guild:next-sprint"), row(5), row(4)],
                 "triage_on": True, "priorities": {8: "P1", 7: "P3", 6: "P2"}, "own": [5], "answered": [4],
                 "local": {5: local(), 4: local(stop=needs_human())}, "now": NOW}
        got = Q.build(facts)
        self.assertEqual([(q["issue"], q["rank"], q["action"]) for q in got["queue"]],
                         [(5, "continue", "continue"), (4, "answered", "answer"), (8, "triage-p1", "dev"),
                          (6, "triage-p2", "dev"), (7, "triage-p3", "dev"), (3, "ready", "dev"), (9, "ready", "dev")])

    def test_triage_off_ignores_next_sprint_priority(self):
        facts = {"issues": [row(8, "guild:next-sprint"), row(3)], "triage_on": False, "priorities": {8: "P1"}}
        self.assertEqual([q["issue"] for q in Q.build(facts)["queue"]], [3, 8])
        self.assertEqual(Q.entry_labels(False), ["guild:ready"])
        self.assertEqual(Q.entry_labels(True), ["guild:ready", "guild:next-sprint"])

    def test_deterministic(self):
        facts = {"issues": [row(n) for n in (5, 1, 4, 2, 3)], "busy": [], "now": NOW,
                 "local": {2: local(stop=needs_human())}}
        a, b = Q.build(facts), Q.build(copy.deepcopy(facts))
        self.assertEqual(a, b)
        self.assertEqual([q["issue"] for q in a["queue"]], [1, 3, 4, 5])
        self.assertEqual(Q.counts(a), {"queue": 4, "skipped": {"needs-human": 1}})

    def test_depends_reads_the_body(self):
        self.assertEqual(Q.depends(row(4, body="- 선행: #2, #3. #9 는 아님\n")), [2, 3])
        self.assertEqual(Q.depends(row(4, body="Depends on: none")), [])


def maint(n, kind, *labels):
    """A maintenance Issue the collector made (1.5.0 item 2): its marker line, guild:maintenance, guild:ready."""
    return row(n, "guild:ready", "guild:maintenance", *labels, body=f"<!-- guild:maintenance kind={kind} key=k -->\nx")


class Maintenance(unittest.TestCase):
    """1.5.0 item 2 (v150/2-maintenance-slot-design.md §2, MT-4): the SECURITY rank and the dependency share."""

    def facts(self, issues, on=True, recent=(), kinds=None, **kw):
        return dict({"issues": issues, "now": NOW, "triage_on": True,
                     "maintenance": {"on": on, "kinds": kinds or {}, "recent": list(recent)}}, **kw)

    def test_security_after_continue_and_answered_before_triage_p1(self):
        facts = self.facts([row(9), row(8, "guild:next-sprint"), maint(20, "security", "type:bug"), row(5), row(4)],
                           priorities={8: "P1"}, own=[5], answered=[4],
                           local={5: local(), 4: local(stop=needs_human())})
        self.assertEqual([(q["issue"], q["rank"]) for q in Q.build(facts)["queue"]],
                         [(5, "continue"), (4, "answered"), (20, "security"), (8, "triage-p1"), (9, "ready")])
        self.assertEqual(Q.RANK_ORDER[:4], ["continue", "answered", "security", "triage-p1"])

    def test_the_share_two_of_the_last_ten_new_starts(self):
        """Two dependency starts among the last ten → the third waits `share-full`; a security Issue is outside the
        share; the eleventh start back no longer counts."""
        kinds = {101: "deps", 102: "deps"}
        issues = [row(3), maint(30, "deps", "type:feature"), maint(31, "security", "type:bug")]
        got = Q.build(self.facts(issues, recent=[101, 1, 2, 102], kinds=kinds))
        self.assertEqual([q["issue"] for q in got["queue"]], [31, 3])
        self.assertEqual(got["skipped"], [{"issue": 30, "reason": "share-full", "until": None}])
        got = Q.build(self.facts(issues, recent=[101, 1, 102], kinds={101: "deps"}))
        self.assertEqual([q["issue"] for q in got["queue"]], [31, 3, 30], "one of two used: it may start")
        got = Q.build(self.facts(issues, recent=[101, 102] + list(range(1, 10)), kinds=kinds))
        self.assertEqual([q["issue"] for q in got["queue"]], [31, 3, 30], "101 is the eleventh start back")
        got = Q.build(self.facts(issues, recent=[101, 102], kinds=kinds, maintenance=None))
        self.assertEqual(got, Q.build({"issues": issues, "now": NOW, "triage_on": True}))

    def test_nothing_is_reserved_and_off_changes_nothing(self):
        """Off: no rank, no share — and without a maintenance Issue the collector made, the queue is as before (a
        person's guild:maintenance Issue without the marker is an ordinary Ready one)."""
        issues = [row(4), row(2), row(30, "guild:ready", "guild:maintenance")]
        self.assertEqual([q["issue"] for q in Q.build(self.facts([row(4), row(2)]))["queue"]], [2, 4])
        off = Q.build(self.facts(issues, on=False, recent=[30, 30], kinds={30: "deps"}))
        self.assertEqual(off, Q.build({"issues": issues, "now": NOW, "triage_on": True}))
        self.assertEqual([q["rank"] for q in off["queue"]], ["ready"] * 3)
        self.assertEqual(off["skipped"], [])

    def test_off_the_flow_does_not_start_what_file_once_made(self):
        """1.5.0 M2b-D1 (word_app #2319: `file --once` made the bundle with guild:ready while the switch is off and
        word_app's flow is on): the switch decides what the flow starts — a new start of an Issue with the label and
        the engine's marker is skipped `maintenance-off` (a person's `/gld dev` runs it); one that goes on (engine
        state here, an answer) is not held; on, the same Issue starts within the share."""
        issues = [row(4), maint(30, "deps", "type:feature"), maint(31, "security", "type:bug"), maint(32, "human")]
        for off in (None, {"on": False}):
            with self.subTest(off=off):
                got = Q.build({"issues": issues, "now": NOW, "maintenance": off})
                self.assertEqual([q["issue"] for q in got["queue"]], [4])
                self.assertEqual(got["skipped"], [{"issue": n, "reason": "maintenance-off", "until": None}
                                                  for n in (30, 31, 32)])
                self.assertEqual(Q.passing(got), [], "a person's act: drained, never waited for")
        got = Q.build({"issues": issues, "now": NOW, "own": [30], "answered": [31],
                       "local": {30: local(), 31: local(stop=needs_human()), 32: local()}})
        self.assertEqual([(q["issue"], q["action"]) for q in got["queue"]],
                         [(30, "continue"), (31, "answer"), (4, "dev"), (32, "continue")])
        got = Q.build(self.facts(issues))
        self.assertEqual([q["issue"] for q in got["queue"]], [31, 4, 30, 32])
        self.assertEqual(got["skipped"], [])

    def test_a_maintenance_issue_with_an_open_pr_is_taken(self):
        """M2 observation (#2319 keeps guild:ready after its PR #2320): the engine never takes guild:ready off — the
        queue does not start it again: an open pull request that closes it, its run here finished with a PR, or gld/N
        on the remote without records here are `taken`, the switch on or off."""
        for facts in ({"closing": {30: [2320]}}, {"local": {30: local(finished=True)}}, {"branches": [30]}):
            for m in (None, {"on": True, "kinds": {}, "recent": []}):
                with self.subTest(facts=facts, m=m):
                    got = Q.build(dict(facts, issues=[maint(30, "deps", "type:feature")], now=NOW, maintenance=m))
                    self.assertEqual((got["queue"], got["skipped"]),
                                     ([], [{"issue": 30, "reason": "taken", "until": None}]))

    def test_a_started_one_goes_on_and_a_persons_label_counts(self):
        """A dependency Issue with engine state here (continue) is no new start — the share does not hold it; a
        guild:maintenance Issue a person made (no marker) counts as `deps`; the person's list (kind human) a person
        made ready is in the share too."""
        kinds = {101: "deps", 102: "human"}
        got = Q.build(self.facts([maint(30, "deps")], recent=[101, 102], kinds=kinds, local={30: local()}))
        self.assertEqual([(q["issue"], q["action"]) for q in got["queue"]], [(30, "continue")])
        got = Q.build(self.facts([row(40, "guild:ready", "guild:maintenance"), maint(41, "human")],
                                 recent=[101, 102], kinds=kinds))
        self.assertEqual([x["reason"] for x in got["skipped"]], ["share-full", "share-full"])

    def test_the_share_and_its_cap(self):
        """1.5.0 rt7: share() is what maintain() holds the queue to — used / max / starts; share_max (flow.json's
        limits.maintenance_share) moves it, 0 holds every dependency start back; off: None."""
        kinds = {101: "deps", 102: "deps"}
        issues = [row(3), maint(30, "deps", "type:feature")]
        facts = self.facts(issues, recent=[101, 1, 102], kinds=kinds)
        self.assertEqual(Q.share(facts), {"used": 2, "max": 2, "starts": 3})
        facts["maintenance"]["share_max"] = 3
        self.assertEqual(Q.share(facts)["max"], 3)
        self.assertEqual([q["issue"] for q in Q.build(facts)["queue"]], [3, 30], "three allowed: it may start")
        facts["maintenance"].update(share_max=0, recent=[])
        self.assertEqual(Q.build(facts)["skipped"], [{"issue": 30, "reason": "share-full", "until": None}])
        for bad in (True, -1, "2", None):
            facts["maintenance"]["share_max"] = bad
            self.assertEqual(Q.share(facts)["max"], 2, bad)
        self.assertIsNone(Q.share(self.facts(issues, on=False)))
        self.assertIsNone(Q.share({"issues": issues}))


class FakeGh:
    """github.Gh over a dict: GET path → JSON, `pr list` → rows. Records every call; refuses writes."""

    def __init__(self, routes, prs=(), repo="acme/app"):
        self.routes, self.prs, self.repo, self.owner, self.calls = routes, list(prs), repo, repo.split("/")[0], []

    def path(self, *parts):
        return "repos/" + self.repo + "/" + "/".join(str(p) for p in parts)

    def api(self, method, path, fields=None, paginate=False):
        assert method == "GET", method
        self.calls.append(path)
        key = path[len("repos/" + self.repo + "/"):]
        if key not in self.routes:
            raise github.GhError(f"fake: no route {key}", returncode=1, stderr="HTTP 404: Not Found")
        got = self.routes[key]
        if isinstance(got, Exception):
            raise got
        return json.loads(json.dumps(got))

    def call(self, *args, **kw):
        self.calls.append(" ".join(args[:2]))
        assert args[:2] == ("pr", "list"), args
        return json.dumps(self.prs)


def gh_issue(n, *labels, body="", state="open", reason=None):
    return {"number": n, "state": state, "state_reason": reason, "body": body, "labels": [{"name": x} for x in labels]}


class Gather(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = os.path.realpath(self._tmp.name)

    def routes(self, **over):
        r = {"issues?labels=guild%3Aready&state=open&per_page=100": [
                gh_issue(12, "guild:ready", body="Depends on: #11"), gh_issue(14, "guild:ready"),
                gh_issue(15, "guild:ready"), gh_issue(16, "guild:ready"), {"number": 99, "pull_request": {}}],
             "issues?labels=guild%3Asprint&state=open&per_page=100": [
                gh_issue(700, "guild:sprint", body=TS.table(TS.rows(16)))],
             "git/matching-refs/heads/gld/": [{"ref": "refs/heads/gld/15"}],
             "issues/11": gh_issue(11, state="closed", reason="completed"),
             "contents/.claude/guild/config.json": github.GhError("404", returncode=1, stderr="HTTP 404: Not Found")}
        r.update(over)
        return r

    def test_queue_from_github_and_records(self):
        prs = [{"number": 901, "headRefName": "gld/30", "isDraft": True, "body": "Closes #30", "closingIssuesReferences": []},
               {"number": 902, "headRefName": "gld/evolve-2", "isDraft": False, "body": "", "closingIssuesReferences": []},
               {"number": 903, "headRefName": "someone/fix", "isDraft": False, "body": "fixes #14",
                "closingIssuesReferences": []}]
        gh = FakeGh(self.routes(), prs)
        rep = flow.queue_report(gh, self.home, "acme/app", now=NOW)
        self.assertEqual([q["issue"] for q in rep["queue"]], [12])
        self.assertEqual({s["issue"]: s["reason"] for s in rep["skipped"]}, {14: "taken", 15: "taken", 16: "in-sprint"})
        self.assertEqual([p["number"] for p in rep["open_prs"]], [901, 902], "gld/<N> and gld/evolve-<n> only")
        self.assertEqual(rep["features"], {"triage_on": False, "epics_on": False, "read": True})
        self.assertLessEqual(rep["reads"], 40)
        self.assertNotIn("issues?labels=guild%3Anext-sprint&state=open&per_page=100", " ".join(gh.calls))

    def test_unmerged_or_unread_dependency_holds(self):
        gh = FakeGh(self.routes(**{"issues/11": gh_issue(11)}))
        rep = flow.queue_report(gh, self.home, "acme/app", now=NOW)
        self.assertIn({"issue": 12, "reason": "dep-unmerged", "until": None}, rep["skipped"])
        routes = self.routes()
        del routes["issues/11"]
        rep = flow.queue_report(FakeGh(routes), self.home, "acme/app", now=NOW)
        self.assertIn({"issue": 12, "reason": "dep-unmerged", "until": None}, rep["skipped"])
        self.assertTrue(any("dependency #11: not read" in w for w in rep["warnings"]))

    def test_the_maintenance_facts(self):
        """1.5.0 item 2: with features.maintenance (and flow) on the default branch, the facts carry the collector's
        issues.json and the last new starts of flow.json — the security Issue gets its rank; off: None."""
        import base64
        from unittest import mock
        from gxengine import maintenance, paths as pathsmod
        cfg = {"format": 1, "features": {"flow": True, "maintenance": True}}
        content = {"type": "file", "encoding": "base64", "content": base64.b64encode(json.dumps(cfg).encode()).decode()}
        sec = gh_issue(20, "guild:ready", "guild:maintenance", "type:bug",
                       body="<!-- guild:maintenance kind=security key=npm:a -->\nx")
        routes = self.routes(**{"contents/.claude/guild/config.json": content})
        routes["issues?labels=guild%3Aready&state=open&per_page=100"].append(sec)
        folder = pathsmod.maintenance_dir(self.home, "acme/app")
        os.makedirs(folder)
        with open(os.path.join(folder, maintenance.LEDGER_FILE), "w") as f:
            json.dump({"format": 1, "issues": {"7": "deps", "8": "security", "x": "deps"}}, f)
        items = [{"issue": n, "action": a, "started": st} for n, a, st in
                 ((5, "dev", "t"), (7, "dev", "t"), (7, "continue", "t"), (9, "dev", None))]
        with mock.patch.object(flow, "load", return_value={"items": items}):
            facts, _extra = flow.gather(FakeGh(routes), self.home, "acme/app", now=NOW)
        self.assertEqual(facts["maintenance"], {"on": True, "kinds": {7: "deps", 8: "security"}, "recent": [5, 7]})
        with mock.patch.object(flow, "load", return_value={"items": items, "limits": {"maintenance_share": 3}}):
            facts, _extra = flow.gather(FakeGh(routes), self.home, "acme/app", now=NOW)
        self.assertEqual(facts["maintenance"]["share_max"], 3, "rt7: the cap flow.json's limits carry")
        rep = flow.queue_report(FakeGh(routes), self.home, "acme/app", now=NOW)
        self.assertEqual([(q["issue"], q["rank"]) for q in rep["queue"]], [(20, "security"), (12, "ready"), (14, "ready")])
        facts, _extra = flow.gather(FakeGh(self.routes()), self.home, "acme/app", now=NOW)
        self.assertIsNone(facts["maintenance"], "no settings: off")

    def test_the_prerequisites_of_a_waiting_item(self):
        """1.5.7 P5: each prerequisite of a prerequisite-wait stop here is read once (an Issue or a pull request):
        settled = no longer open, dropped = closed without a merge or gone; a read error counts as open."""
        from unittest import mock
        wait = {"stop": {"status": "needs_human", "reason": "prerequisite-wait"}, "prerequisites": [5, 6, 7, 8, 9]}
        routes = self.routes(**{"issues/5": gh_issue(5),
                                "issues/6": {"number": 6, "state": "closed", "pull_request": {"merged_at": "2026-12-24"}},
                                "issues/7": gh_issue(7, state="closed", reason="not_planned"),
                                "issues/9": github.GhError("boom", returncode=1, stderr="HTTP 502")})
        real = flow.local_of
        with mock.patch.object(flow, "local_of", lambda home, repo, n: wait if n == 14 else real(home, repo, n)):
            facts, extra = flow.gather(FakeGh(routes), self.home, "acme/app", now=NOW)
        self.assertEqual((facts["prereq_settled"], facts["prereq_dropped"]), ([6, 7, 8], [7, 8]))
        self.assertTrue(any("#9" in w for w in extra["warnings"]), extra["warnings"])
        got = Q.build(facts)
        self.assertNotIn(14, [x["issue"] for x in got["skipped"]], "#7 was dropped: it goes on (a person's plan gate)")
        self.assertIn(14, [x["issue"] for x in got["queue"]])

    def test_read_limit(self):
        gh = FakeGh(self.routes())
        with self.assertRaises(flow.ReadLimit):
            flow.gather(gh, self.home, "acme/app", now=NOW, limit=3)

    def test_cli(self):
        out = io.StringIO()
        gh = FakeGh(self.routes())

        class U:
            def make_gh(self, repo, environ, plugin_root):
                return gh
        rc = cli.main(["flow", "queue", "--repo", "acme/app"], environ={"GLD_ENGINE_HOME": self.home, "HOME": self.home},
                      out=out, units=U(), stage=4)
        self.assertEqual(rc, 0, out.getvalue())
        self.assertEqual(out.getvalue(), "flow queue acme/app: 2 ready, 2 skipped (triage off, epics off)\n"
                         "  1. #12 ready (dev)\n  2. #14 ready (dev)\n  skip #15: taken\n  skip #16: in-sprint\n"
                         "open engine pull requests: 0\ngithub reads: 6 of 40\n")
        out = io.StringIO()
        self.assertEqual(cli.main(["flow", "queue", "--repo", "acme/app"], environ={"GLD_ENGINE_HOME": self.home},
                                  out=out, units=U(), stage=3), 4)
        self.assertIn("refused: `flow` exists from stage 4", out.getvalue())

    def test_local_state_counts(self):
        st = TS.state(14, done=False, stop={"reason": "blocked"})
        st["repo"] = "acme/app"
        store.save_state(pathsmod.EnginePaths(self.home, "acme/app", 14), st)
        got = flow.local_of(self.home, "acme/app", 14)
        self.assertEqual((got["record"], got["finished"], got["stop"]["status"]), (True, False, "needs_human"))
        self.assertIsNone(flow.local_of(self.home, "acme/app", 15))

    def test_an_epic_parent_waiting_is_looked_at_again_later(self):
        """1.5.13 D (X2): an epic's parent has no state.json — its epic.json stopped epic-waiting still gives an entry
        (no record: `dev` starts it as before) whose epic_waiting_until makes it retry-after, not needs-human (the
        parent carries no guild:needs-human for the wait any more); another epic stop gives none."""
        from tests import test_epic as TE
        paths = pathsmod.EnginePaths(self.home, "acme/app", 14)
        store.save_epic(paths, dict(TE.epic_record(14, "waiting", TE.WAITING), repo="acme/app"))
        got = flow.local_of(self.home, "acme/app", 14)
        at = flow._epoch(TE.WAITING["at"])
        self.assertEqual(got, {"record": False, "mode": None, "stop": None, "finished": False, "running": False,
                               "epic_waiting_until": at + flow.defaults.FLOW_RECHECK_S})
        facts = {"issues": [row(14, "guild:ready", "guild:children")], "epics_on": True, "local": {14: got}}
        self.assertEqual(Q.skip_reason(facts["issues"][0], dict(facts, now=at + 60)),
                         (codes.FlowSkip.RETRY_AFTER.value, at + flow.defaults.FLOW_RECHECK_S))
        self.assertEqual(Q.skip_reason(facts["issues"][0], dict(facts, now=at + flow.defaults.FLOW_RECHECK_S + 1)),
                         (None, None))
        self.assertEqual(Q.rank(facts["issues"][0], facts)[1], codes.FlowAction.DEV.value)
        store.save_epic(paths, dict(TE.epic_record(14, "stopped", dict(TE.WAITING, reason="epic-unreadable")),
                                    repo="acme/app"))
        self.assertIsNone(flow.local_of(self.home, "acme/app", 14))
        store.save_epic(paths, dict(TE.epic_record(14, "stopped", dict(TE.WAITING, escalated=True)), repo="acme/app"))
        self.assertIsNone(flow.local_of(self.home, "acme/app", 14), "escalated: a person's (the label), no retry")


if __name__ == "__main__":
    unittest.main()
