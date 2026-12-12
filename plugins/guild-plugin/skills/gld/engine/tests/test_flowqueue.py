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
            K.DEP_UNMERGED: [dict(issue=row(1, body="Depends on: #5\n"), deps={1: [5]})],
            K.UNSUPPORTED_EPIC: [dict(issue=row(1, "guild:ready", "guild:children"))],
            K.RETRY_AFTER: [dict(issue=row(1), local={1: local(stop=needs_human("infra-stop", "quota", NOW + 60))}),
                            dict(issue=row(1, "guild:ready", "guild:children"), epics_on=True,
                                 local={1: local(epic_waiting_until=NOW + 600)})],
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
             "engine-busy": True, "dep-unmerged": False, "unsupported-epic": False, "retry-after": True}

    def test_every_reason_is_sorted(self):
        self.assertEqual(set(codes.FLOW_SKIP_PASSES), set(codes.FlowSkip.values()), "a new reason must be sorted")
        self.assertEqual(codes.FLOW_SKIP_PASSES, self.TABLE)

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


if __name__ == "__main__":
    unittest.main()
