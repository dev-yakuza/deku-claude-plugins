"""1.5.6 G7 — the flow's work after its pull requests (v156/flow-aftercare-design.md; features.flow-aftercare): a real
github.Gh over the fake gh (tests/fakes/bin/gh, its rules rewritten between ticks — no real GitHub call), the ledger
real, the clock and the desktop notifier injected; then the supervisor's two call sites with a double of the tick."""

import json
import os
import tempfile
import time
import unittest
from unittest import mock

from gxengine import aftercare, codes, defaults, features, flow, github, paths as pathsmod, store
from tests import test_flow as TF
from tests import test_sprint as TS
from tests.helpers import fakes

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_ROOT = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))
REPO, TRACKER = "acme/app", 800
NOW = time.mktime((2026, 12, 22, 12, 0, 0, 0, 0, -1))
SHA, SHA2 = "1" * 40, "2" * 40
R = "repos/acme/app/"


def ts(t):
    return store.now_ts(t)


def item(issue, pr, outcome="done", ended=NOW - 3600):
    return {"issue": issue, "pr": pr, "outcome": outcome, "run": 1, "ended": ts(ended) if ended else None}


def get(path, answer, **kw):
    return dict({"args": ["api", R + path], "prefix": True, "json": answer}, **kw)


def write(method, path, answer=None, **kw):
    rule = {"args": ["api", "-X", method, R + path], "prefix": True}
    rule.update({"json": answer} if answer is not None else {"stdout": ""})
    rule.update(kw)
    return rule


def refused(rule, code=403, text="Resource not accessible by integration"):
    rule = {k: v for k, v in rule.items() if k not in ("json", "stdout")}
    return dict(rule, exit_code=1, stderr=f"gh: {text} (HTTP {code})\n")


def pull(n, issue, state="open", merged_at=None, sha=SHA, head=None, repo=REPO, base="main"):
    return get(f"pulls/{n}", {"number": n, "state": state, "merged_at": merged_at,
                              "head": {"ref": head or f"gld/{issue}", "sha": sha, "repo": {"full_name": repo}},
                              "base": {"ref": base}})


def issue_row(n, state="open", reason=None, labels=()):
    return get(f"issues/{n}", {"number": n, "state": state, "state_reason": reason,
                               "labels": [{"name": x} for x in labels]})


def reviews(pr, rev=(), inline=(), conv=()):
    return [get(f"pulls/{pr}/reviews", list(rev)), get(f"pulls/{pr}/comments", list(inline)),
            get(f"issues/{pr}/comments", list(conv))]


def ci(sha=SHA, runs=(("completed", "success"),), statuses=(), state="pending"):
    return [get(f"commits/{sha}/check-runs?per_page=100",
                {"total_count": len(runs), "check_runs": [{"name": f"c{i}", "status": s, "conclusion": c}
                                                          for i, (s, c) in enumerate(runs)]}),
            get(f"commits/{sha}/status", {"state": state, "statuses": [{"state": s} for s in statuses]})]


TRACKER_POST = write("POST", f"issues/{TRACKER}/comments", {"id": 8101})


class World(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-aftercare-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(self.tmp, "eng")
        self.log = os.path.join(self.tmp, "ghlog")
        self.rules_file = os.path.join(self.tmp, "rules.json")
        self.fp = pathsmod.FlowPaths(self.home, REPO, TRACKER)
        self.env = fakes.fake_env(gh_fixtures=self.rules_file, gh_log=self.log)
        self.gh = github.Gh(REPO, env=self.env, plugin_root=PLUGIN_ROOT)
        self.gh.sleep = lambda s: None
        self.shown = []
        self.set_rules([])

    def set_rules(self, rules):
        with open(self.rules_file, "w", encoding="utf-8") as f:
            json.dump({"rules": list(rules)}, f)
        self.mark = len(fakes.gh_calls(self.log))

    def notify(self, title, message, environ):
        self.shown.append((title, message))
        return True

    def tick(self, items, now=NOW):
        return aftercare.tick(self.gh, self.fp, items, home=self.home, now=now, environ=self.env, notify=self.notify)

    def calls(self):
        """The gh calls since the rules were last set: [(method, path)]."""
        out = []
        for c in fakes.gh_calls(self.log)[self.mark:]:
            a = c["argv"]
            m = a[a.index("-X") + 1] if "-X" in a else "GET"
            out.append((m, next(x for x in a[1:] if x.startswith("repos/"))[len(R):]))
        return out

    def bodies(self, path):
        return [json.loads(c["stdin"])["body"] for c in fakes.gh_calls(self.log)[self.mark:]
                if "-X" in c["argv"] and R + path in c["argv"]]

    def ledger(self):
        return aftercare.load(self.fp)

    def state(self, issue, steps=("analyze", "design", "pr"), stop=None, **kw):
        st = TS.state(issue, stop=stop, **kw)
        st["steps"] = [{"id": s, "status": "done", "latest_attempt": 1} for s in steps]
        store.save_state(pathsmod.EnginePaths(self.home, REPO, issue), st)


class Merged(World):
    LABELS = ("guild:ready", "guild:pr", "guild:analyze", "type:bug", "guild:maintenance", "guild:irreversible")

    def merged(self, issue_state="open", reason=None, labels=LABELS, ago=600, **pr):
        return [pull(901, 101, state="closed", merged_at=ts(NOW - ago), **pr),
                issue_row(101, issue_state, reason, labels),
                write("PATCH", "issues/101", {"number": 101, "state": "closed"}),
                write("POST", "issues/101/comments", {"id": 7001}),
                write("DELETE", "issues/101/labels/*"), TRACKER_POST]

    def test_github_left_it_open_the_flow_closes_it_then_cleans_its_labels(self):
        """§3 all six hold: closed as completed with one comment, the §4 labels off (step labels of its state.json,
        guild:ready) — the kinds, the maintenance and irreversible labels and a person's stay; one tracker comment and
        one desktop notification; the next tick reads nothing (settled)."""
        self.state(101)
        self.set_rules(self.merged())
        got = self.tick([item(101, 901)])
        self.assertIn(("PATCH", "issues/101"), self.calls())
        patch = [json.loads(c["stdin"]) for c in fakes.gh_calls(self.log) if "PATCH" in c["argv"]]
        self.assertEqual(patch, [{"state": "closed", "state_reason": "completed"}])
        (close,) = self.bodies("issues/101/comments")
        self.assertTrue(close.startswith("<!-- guild:flow-aftercare -->\n"), close)
        self.assertIn("did not close this Issue", close)
        gone = sorted(p.rsplit("/", 1)[1] for m, p in self.calls() if m == "DELETE")
        self.assertEqual(gone, ["guild%3Aanalyze", "guild%3Apr", "guild%3Aready"])
        (tc,) = self.bodies(f"issues/{TRACKER}/comments")
        self.assertIn("- merged: PR", tc)
        self.assertIn("the flow closed the Issue (GitHub did not)", tc)
        self.assertEqual(self.shown, [(f"Guild flow · {REPO}", "merged #901")])
        led = self.ledger()
        rec = led["prs"]["901"]
        self.assertEqual((rec["state"], rec["issue_action"], rec["settled"], rec["base"]),
                         ("merged", "closed", True, "main"))
        self.assertEqual(sorted(rec["labels_removed"]), ["guild:analyze", "guild:pr", "guild:ready"])
        self.assertEqual((led["done"]["closed"], led["done"]["labels_removed"], led["counts"]["merged"]), (1, 3, 1))
        self.assertEqual(led["notified"], ["merged:901"])
        self.assertEqual(got["log"]["merged"], [901])
        self.assertEqual(got["log"]["closed"], [101])
        self.set_rules(self.merged())
        again = self.tick([item(101, 901)], NOW + 700)
        self.assertEqual(self.calls(), [], "settled: nothing read, nothing written")
        self.assertIsNone(again["log"])
        self.assertEqual(len(self.shown), 1)

    def test_within_the_grace_githubs_own_close_is_waited_for(self):
        """§3-3: a merge younger than AFTERCARE_CLOSE_GRACE_S — the Issue is not even read."""
        self.set_rules(self.merged(ago=60))
        got = self.tick([item(101, 901)])
        self.assertEqual(self.calls(), [("GET", "pulls/901")])
        self.assertIsNone(got["log"])
        self.assertFalse(self.ledger()["prs"]["901"]["settled"])
        self.set_rules(self.merged(ago=60 + defaults.AFTERCARE_CLOSE_GRACE_S))
        self.tick([item(101, 901)], NOW + defaults.AFTERCARE_CLOSE_GRACE_S)
        self.assertIn(("PATCH", "issues/101"), self.calls())

    def test_closed_already_only_the_labels(self):
        """§3-4: GitHub's closing line (or a person) closed it — no close, no Issue comment, the labels."""
        self.state(101)
        self.set_rules(self.merged(issue_state="closed", reason="completed"))
        self.tick([item(101, 901)])
        self.assertNotIn(("PATCH", "issues/101"), self.calls())
        self.assertEqual(self.bodies("issues/101/comments"), [])
        self.assertEqual(sum(1 for m, _ in self.calls() if m == "DELETE"), 3)
        self.assertIn("- merged: PR", self.bodies(f"issues/{TRACKER}/comments")[0])
        self.assertEqual(self.ledger()["prs"]["901"]["issue_action"], "github-closed")

    def test_a_reopened_issue_is_left_alone(self):
        """§3-5: state_reason reopened — a person's: neither closed nor relabelled, said once."""
        self.set_rules(self.merged(reason="reopened"))
        self.tick([item(101, 901)])
        self.assertEqual([m for m, _ in self.calls() if m != "GET"], ["POST"], "the tracker comment only")
        self.assertIn("reopened by a person — left open", self.bodies(f"issues/{TRACKER}/comments")[0])
        rec = self.ledger()["prs"]["901"]
        self.assertEqual((rec["issue_action"], rec["settled"], rec["labels_removed"]), ("reopened-left", True, []))

    def test_closed_by_the_flow_then_reopened_is_not_closed_again(self):
        """§3-6: the flow closed it, the labels did not come off (refused), a person reopened it before the next tick
        — nothing more is done."""
        self.state(101)
        rules = self.merged()
        rules[4] = refused(rules[4])
        self.set_rules(rules)
        self.tick([item(101, 901)])
        rec = self.ledger()["prs"]["901"]
        self.assertEqual((rec["issue_action"], rec["settled"], rec["tries"]["labels"]), ("closed", False, 1))
        self.set_rules(self.merged(reason="reopened"))
        self.tick([item(101, 901)], NOW + 700)
        self.assertEqual([m for m, _ in self.calls()], ["GET", "GET"], "read only")
        self.assertTrue(self.ledger()["prs"]["901"]["settled"])

    def test_not_the_issues_guild_pr_nothing_is_done(self):
        """§3-2: a head other than this repository's gld/<N> (a person's branch, a fork) — said, never written."""
        for over in ({"head": "feature/x"}, {"repo": "someone/app"}):
            with self.subTest(**over):
                self.setUp()
                self.set_rules(self.merged(**over))
                self.tick([item(101, 901)])
                self.assertEqual([c for c in self.calls() if c[0] != "GET" and "800" not in c[1]], [])
                self.assertNotIn(("GET", "issues/101"), self.calls())
                self.assertEqual(self.ledger()["prs"]["901"]["issue_action"], "not-guild-pr")
                self.assertIn("not the Issue's Guild PR", self.bodies(f"issues/{TRACKER}/comments")[0])

    def test_closed_without_a_merge_writes_nothing(self):
        self.set_rules([pull(901, 101, state="closed"), TRACKER_POST])
        got = self.tick([item(101, 901)])
        self.assertEqual(self.calls(), [("GET", "pulls/901")])
        self.assertIsNone(got["log"])
        self.assertEqual(self.shown, [])
        rec = self.ledger()["prs"]["901"]
        self.assertEqual((rec["state"], rec["issue_action"], rec["settled"]), ("closed", "closed-unmerged", True))

    def test_a_close_refused_three_times_is_given_up_and_said(self):
        """§8: a 403 on the close is tried again at the next ticks; the third gives up — `write-failed` once, settled,
        the Issue's labels untouched (it is open)."""
        rules = self.merged()
        rules[2] = refused(rules[2])
        for k in range(defaults.AFTERCARE_WRITE_TRIES):
            self.set_rules(rules)
            self.tick([item(101, 901)], NOW + k * 700)
        rec = self.ledger()["prs"]["901"]
        self.assertEqual((rec["issue_action"], rec["settled"], rec["tries"]["close"]), ("close-failed", True, 3))
        self.assertNotIn("DELETE", [m for m, _ in self.calls()])
        text = self.bodies(f"issues/{TRACKER}/comments")[0]
        self.assertIn("could not close", text)
        self.assertIn("(`forbidden`)", text)
        self.assertEqual(self.ledger()["counts"]["write-failed"], 1)
        self.assertEqual([e["code"] for e in self.ledger()["errors"]], ["forbidden"] * 3)


class Open(World):
    def test_reviews_and_comments_are_said_once_without_their_text(self):
        """§5: a CHANGES_REQUESTED review → changes-requested, an inline comment → review-comment; an engine-marked
        comment, an outsider's and an empty approval are no notification; the texts are never copied; the next tick
        with the same answers says nothing (watermarks) and does not read a passed CI again."""
        rev = [{"id": 5001, "state": "CHANGES_REQUESTED", "author_association": "MEMBER", "body": "please fix XYZZY",
                "submitted_at": "2026-12-22T02:00:00Z", "user": {"login": "a"}},
               {"id": 5002, "state": "APPROVED", "author_association": "OWNER", "body": "",
                "submitted_at": "2026-12-22T02:01:00Z", "user": {"login": "b"}}]
        inline = [{"id": 6001, "author_association": "OWNER", "body": "nit PLUGH", "path": "a.py",
                   "created_at": "2026-12-22T02:02:00Z"}]
        conv = [{"id": 7001, "author_association": "MEMBER", "body": "<!-- guild:work-log -->\nengine",
                 "created_at": "2026-12-22T02:03:00Z"},
                {"id": 7002, "author_association": "NONE", "body": "spam", "created_at": "2026-12-22T02:04:00Z"}]
        rules = [pull(902, 102), *reviews(902, rev, inline, conv), *ci(statuses=("success",), state="success"),
                 TRACKER_POST]
        self.set_rules(rules)
        self.tick([item(102, 902)])
        (tc,) = self.bodies(f"issues/{TRACKER}/comments")
        self.assertIn("- changes requested: PR", tc)
        self.assertIn("- review comments: PR", tc)
        self.assertIn("— 1 new — `/gld resume 102 --pr-review`", tc, "the inline comment; the empty approval not")
        for secret in ("XYZZY", "PLUGH", "spam"):
            self.assertNotIn(secret, tc)
        self.assertEqual(self.shown[0][1], "changes requested #902 · review #902")
        rec = self.ledger()["prs"]["902"]
        self.assertEqual(rec["seen"], {"review": 5002, "review-comment": 6001, "comment": None})
        self.assertEqual((rec["ci_sha"], rec["ci"], rec["settled"]), (SHA, "passed", False))
        self.set_rules(rules)
        got = self.tick([item(102, 902)], NOW + 700)
        self.assertIsNone(got["log"])
        self.assertNotIn(("GET", f"commits/{SHA}/check-runs?per_page=100"), self.calls())
        self.assertEqual(len(self.shown), 1)

    def test_a_ci_failure_is_said_once_a_head(self):
        """§5 ci-failed: a failed check run (or status) of the head — once for that sha; a new push, again."""
        rules = [pull(902, 102), *reviews(902), *ci(runs=(("completed", "failure"), ("completed", "success")),
                                                    statuses=("error",), state="failure"), TRACKER_POST]
        self.set_rules(rules)
        self.tick([item(102, 902)])
        self.assertIn("- CI failed: PR", self.bodies(f"issues/{TRACKER}/comments")[0])
        self.assertIn("at `1111111` — 2 failing", self.bodies(f"issues/{TRACKER}/comments")[0])
        self.set_rules(rules)
        self.tick([item(102, 902)], NOW + 700)
        self.assertEqual(self.bodies(f"issues/{TRACKER}/comments"), [])
        self.assertNotIn(("GET", f"commits/{SHA}/status"), self.calls())
        self.set_rules([pull(902, 102, sha=SHA2), *reviews(902), *ci(sha=SHA2, runs=(("completed", "timed_out"),)),
                        TRACKER_POST])
        self.tick([item(102, 902)], NOW + 1400)
        self.assertIn("at `2222222`", self.bodies(f"issues/{TRACKER}/comments")[0])
        self.assertEqual(self.ledger()["counts"]["ci-failed"], 2)

    def test_a_pending_ci_is_read_again(self):
        rules = [pull(902, 102), *reviews(902), *ci(runs=(("in_progress", None),)), TRACKER_POST]
        self.set_rules(rules)
        self.tick([item(102, 902)])
        self.assertIsNone(self.ledger()["prs"]["902"]["ci"])
        self.set_rules(rules)
        self.tick([item(102, 902)], NOW + 700)
        self.assertIn(("GET", f"commits/{SHA}/check-runs?per_page=100"), self.calls())


class Humans(World):
    def test_a_stop_waiting_for_a_person_is_said_once_from_the_local_records(self):
        """§5 human-wait: the flow's stopped item whose state.json stops needs_human — no GitHub read for it."""
        self.state(103, stop={"reason": "plan-gate", "at": "2026-12-22T02:30:00Z"})
        self.set_rules([TRACKER_POST])
        self.tick([item(103, None, outcome="stopped")])
        # 1.5.6: the comment is posted with known= (the ledger's comment_ids), so the comments are read first (H2-R2)
        self.assertEqual(self.calls(), [("GET", f"issues/{TRACKER}/comments"), ("POST", f"issues/{TRACKER}/comments")])
        self.assertIn("- waiting for a person: ", self.bodies(f"issues/{TRACKER}/comments")[0])
        self.assertIn("(`plan-gate`) — `/gld resume 103`", self.bodies(f"issues/{TRACKER}/comments")[0])
        self.set_rules([TRACKER_POST])
        self.tick([item(103, None, outcome="stopped")], NOW + 700)
        self.assertEqual(self.calls(), [])
        self.state(103, stop={"reason": "plan-gate", "at": "2026-12-22T04:00:00Z"})
        self.set_rules([TRACKER_POST])
        self.tick([item(103, None, outcome="stopped")], NOW + 1400)
        self.assertEqual(len(self.bodies(f"issues/{TRACKER}/comments")), 1, "a new stop is a new key")

    def test_a_prerequisite_wait_of_seven_days_is_said_once(self):
        """1.5.13 D (user decision 01-01, X7): a flow item parked prerequisite-wait asks nobody (no human-wait) — once
        it began PREREQUISITE_WAIT_NOTICE_S ago (its stop's `at`; a look again keeps it) it is said once on the flow
        tracker (long-prerequisite-wait, the ledger's key), never again for the same wait; nothing is expired or
        lifted (the state is untouched, no Issue write); a new wait is a new key."""
        began = NOW - defaults.PREREQUISITE_WAIT_NOTICE_S + 3600
        wait = {"reason": "prerequisite-wait", "at": ts(began), "prerequisites": [90], "checked_at": ts(NOW - 60)}
        self.state(105, stop=wait)
        stopped = [item(105, None, outcome="stopped")]
        self.set_rules([TRACKER_POST])
        self.tick(stopped)
        self.assertEqual(self.calls(), [], "under 7 days: nothing (and never a human-wait)")
        self.tick(stopped, NOW + 3600)
        body = self.bodies(f"issues/{TRACKER}/comments")
        self.assertEqual(len(body), 1)
        self.assertIn("- waiting 7 days for its prerequisites: ＃105 (`prerequisite-wait`) — nothing expires it; "
                      "`/gld status 105` names them, or answer its plan gate: `/gld resume 105 --answer …`", body[0])
        self.assertNotIn("waiting for a person", body[0])
        self.assertEqual([m for _, m in self.shown], ["prerequisite 7d+ #105"])
        led = self.ledger()
        self.assertIn(f"prerequisite:105:{ts(began)}", led["notified"])
        self.assertEqual((led["counts"]["long-prerequisite-wait"], led["counts"]["human-wait"]), (1, 0))
        self.assertEqual(led["recent"][-1]["kind"], "long-prerequisite-wait")
        # (aftercare.load read it through the flow-aftercare schema: the new kind and its count are in it)
        self.assertEqual(self.calls(), [("GET", f"issues/{TRACKER}/comments"), ("POST", f"issues/{TRACKER}/comments")],
                         "no write to the Issue: nothing expired or lifted")
        self.assertEqual(store.load_state(pathsmod.EnginePaths(self.home, REPO, 105))["stop"]["reason"],
                         "prerequisite-wait")
        self.state(105, stop=dict(wait, checked_at=ts(NOW + 7000)))       # looked at again: the same wait
        self.set_rules([TRACKER_POST])
        self.tick(stopped, NOW + 7200)
        self.tick(stopped, NOW + 30 * 86400)
        self.assertEqual(self.calls(), [], "said once a wait")
        self.state(105, stop=dict(wait, at=ts(NOW - 8 * 86400)))          # another wait (a new stop)
        self.tick(stopped, NOW + 30 * 86400 + 700)
        self.assertIn("- waiting 38 days for its prerequisites: ＃105", self.bodies(f"issues/{TRACKER}/comments")[0])


class LongWaitKeys(unittest.TestCase):
    def test_a_long_wait_key_outlives_the_trim(self):
        """1.5.13 D (review of X7): the ledger keeps the newest AFTERCARE_NOTIFIED_MAX keys, but the newest
        AFTERCARE_LONG_WAIT_KEYS_MAX long-prerequisite-wait keys whatever came after — said once a wait."""
        keys = ["prerequisite:5:2026-12-01T00:00:00Z"] + [f"human:{n}:x" for n in range(300)]
        kept = aftercare.keep_keys(keys)
        self.assertEqual(len(kept), defaults.AFTERCARE_NOTIFIED_MAX)
        self.assertIn("prerequisite:5:2026-12-01T00:00:00Z", kept)
        self.assertEqual(kept[-2], "human:299:x")
        many = [f"prerequisite:{n}:x" for n in range(80)] + ["human:1:x"]
        kept = aftercare.keep_keys(many)
        self.assertEqual([k for k in kept if k.startswith("prerequisite:")],
                         many[80 - defaults.AFTERCARE_LONG_WAIT_KEYS_MAX:80])
        self.assertIn("human:1:x", kept)
        self.assertEqual(aftercare.keep_keys(["human:1:x"]), ["human:1:x"])


class Failures(World):
    def test_a_tracker_comment_that_did_not_land_is_posted_at_the_next_tick(self):
        """§6: the notes stay pending (tries + 1), the desktop says the new ones at once; the next tick posts them
        (with no second desktop notification); three failures drop them and keep their keys."""
        self.state(103, stop={"reason": "plan-gate"})
        stopped = [item(103, None, outcome="stopped")]
        self.set_rules([refused(TRACKER_POST)])
        self.tick(stopped)
        led = self.ledger()
        self.assertEqual(([n["key"] for n in led["pending"]], led["pending"][0]["tries"], led["notified"]),
                         (["human:103:2026-11-25T01:02:03Z"], 1, []))
        self.assertEqual(len(self.shown), 1)
        self.set_rules([TRACKER_POST])
        self.tick(stopped, NOW + 700)
        self.assertEqual(len(self.bodies(f"issues/{TRACKER}/comments")), 1)
        self.assertEqual((self.ledger()["pending"], self.ledger()["notified"], len(self.shown)),
                         ([], ["human:103:2026-11-25T01:02:03Z"], 1))
        self.state(104, stop={"reason": "blocked", "at": "2026-12-22T01:00:00Z"})
        for k in range(defaults.AFTERCARE_WRITE_TRIES):
            self.set_rules([refused(TRACKER_POST)])
            self.tick(stopped + [item(104, None, outcome="stopped")], NOW + 1400 + k * 700)
        led = self.ledger()
        self.assertEqual(led["pending"], [])
        self.assertIn("human:104:2026-12-22T01:00:00Z", led["notified"], "dropped, never made again")
        self.assertEqual(led["counts"]["human-wait"], 1, "only the one that landed counts")

    def test_a_rate_limit_stops_the_tick(self):
        """§2: a read refused by the rate limit stops the tick — the next pull request is not read, a warning."""
        self.set_rules([refused(pull(901, 101), text="API rate limit exceeded for user"), pull(902, 102),
                        TRACKER_POST])
        got = self.tick([item(101, 901), item(102, 902)])
        self.assertEqual(self.calls(), [("GET", "pulls/901")])
        self.assertEqual(got["warnings"], ["after the pull requests: stopped at `rate-limited`"])
        self.assertEqual(got["log"]["errors"], ["rate-limited"])
        self.assertEqual(self.ledger()["errors"][0]["code"], "rate-limited")

    def test_the_read_budget_and_the_longest_unseen_first(self):
        """§2: at most AFTERCARE_PRS_MAX pull requests and AFTERCARE_READS_MAX reads a tick; the next tick starts with
        the ones not looked at."""
        items = [item(100 + k, 900 + k) for k in range(1, 13)]
        rules = [r for k in range(1, 13) for r in [pull(900 + k, 100 + k, state="closed")]]
        self.set_rules(rules)
        self.tick(items)
        self.assertEqual(len(self.calls()), defaults.AFTERCARE_PRS_MAX)
        self.assertEqual([p for _, p in self.calls()], [f"pulls/{900 + k}" for k in range(1, 11)])
        self.set_rules(rules)
        with mock.patch.object(defaults, "AFTERCARE_READS_MAX", 1):
            got = self.tick(items, NOW + 700)
        self.assertEqual([p for _, p in self.calls()], ["pulls/911"], "the unseen first, one read")
        self.assertEqual(got["log"]["errors"], ["reads-max"])
        self.assertEqual(got["warnings"], [])

    def test_an_old_item_is_not_taken_up(self):
        old = NOW - (defaults.AFTERCARE_MAX_AGE_DAYS + 1) * 86400
        self.set_rules([pull(901, 101)])
        self.tick([item(101, 901, ended=old), item(102, None)])
        self.assertEqual(self.calls(), [])

    def test_a_ledger_that_does_not_read_turns_it_off(self):
        os.makedirs(self.fp.dir)
        with open(aftercare.ledger_path(self.fp), "w") as f:
            f.write("{not json")
        with self.assertRaises(aftercare.Unreadable):
            self.tick([item(101, 901)])
        with open(aftercare.ledger_path(self.fp)) as f:
            self.assertEqual(f.read(), "{not json", "never overwritten")
        self.assertEqual(self.calls(), [])

    def test_a_desktop_notification_that_fails_changes_nothing(self):
        self.state(103, stop={"reason": "plan-gate"})
        self.set_rules([TRACKER_POST])

        def boom(title, message, environ):
            raise OSError("no")
        aftercare.tick(self.gh, self.fp, [item(103, None, outcome="stopped")], home=self.home, now=NOW,
                       environ=self.env, notify=boom)
        led = self.ledger()
        self.assertEqual((led["desktop_failed"], led["counts"]["human-wait"]), (1, 1))


class Desktop(unittest.TestCase):
    def test_the_texts_are_arguments_never_the_script(self):
        argv = aftercare.desktop_argv('Guild flow · a/b', 'merged #1 " & do shell script "x')
        self.assertEqual(argv[0], "/usr/bin/osascript")
        self.assertEqual(argv[-2:], ["Guild flow · a/b", 'merged #1 " & do shell script "x'])
        self.assertEqual([argv[i + 1] for i, x in enumerate(argv) if x == "-e"], list(aftercare._SCRIPT))

    def test_only_on_macos_and_never_when_told_not_to(self):
        with mock.patch.object(aftercare.subprocess, "run") as run:
            with mock.patch.object(aftercare.sys, "platform", "linux"):
                self.assertFalse(aftercare.desktop_notify("t", "m", {}))
            with mock.patch.object(aftercare.sys, "platform", "darwin"):
                self.assertFalse(aftercare.desktop_notify("t", "m", {"GLD_NO_DESKTOP_NOTIFY": "1"}))
            run.assert_not_called()
            with mock.patch.object(aftercare.sys, "platform", "darwin"), \
                    mock.patch.object(aftercare.os.path, "isfile", return_value=True):
                run.return_value = mock.Mock(returncode=0)
                self.assertTrue(aftercare.desktop_notify("t", "m", {}))
                self.assertEqual(run.call_args[0][0], aftercare.desktop_argv("t", "m"))
                self.assertEqual(run.call_args[1]["timeout"], defaults.AFTERCARE_DESKTOP_TIMEOUT_S)
                run.side_effect = aftercare.subprocess.TimeoutExpired("osascript", 10)
                self.assertFalse(aftercare.desktop_notify("t", "m", {}))

    def test_the_message_is_short(self):
        notes = [aftercare.note(codes.AftercareKind.MERGED, issue=n, pr=900 + n, key=str(n)) for n in range(60)]
        self.assertLessEqual(len(aftercare.desktop_text(notes)), 200)
        self.assertTrue(aftercare.comment_text(notes, "2026-12-22T03:00:00Z").rstrip().endswith(
            f"(+{60 - defaults.AFTERCARE_LINES_MAX} more — `engine.py flow facts`)"))


class Switch(unittest.TestCase):
    def test_the_switch(self):
        """§9: off by default, built, needs flow — after delete-orphan-goldens in KNOWN (1.5.7 B's board-cards and M's
        triage-auto after it; later switches after those)."""
        spec = features.KNOWN["flow-aftercare"]
        self.assertEqual((spec["default"], spec["built"], spec["requires"]), (False, True, ("flow",)))
        names = list(features.KNOWN)                       # 1.5.7 D2: later switches follow, the order of these stays
        at = names.index("flow-aftercare")
        self.assertEqual(names[at:at + 3], ["flow-aftercare", "board-cards", "triage-auto"])
        self.assertFalse(features.enabled({"features": {"flow-aftercare": True}}, "flow-aftercare"))
        self.assertTrue(features.enabled({"features": {"flow-aftercare": True, "flow": True}}, "flow-aftercare"))
        self.assertEqual(aftercare.SWITCH, "flow-aftercare")

    def test_the_kinds_and_actions(self):
        sch = json.load(open(os.path.join(ENGINE, "schemas", "flow-aftercare.schema.json")))
        self.assertEqual(sch["$defs"]["kind"]["enum"], codes.AftercareKind.values())
        self.assertEqual(sch["$defs"]["action"]["enum"], codes.AftercareAction.values())
        self.assertEqual(sch["properties"]["notified"]["maxItems"], defaults.AFTERCARE_NOTIFIED_MAX)


class Facts(World):
    def test_flow_facts_reads_the_ledger_only(self):
        self.assertIsNone(aftercare.facts(self.fp))
        self.set_rules([pull(901, 101, state="closed", merged_at=ts(NOW - 600)),
                        issue_row(101, "closed", "completed", ("guild:ready",)), write("DELETE", "issues/101/labels/*"),
                        TRACKER_POST])
        self.tick([item(101, 901)])
        a = aftercare.facts(self.fp)
        self.assertEqual({k: a[k] for k in ("watched", "merged", "issues_closed", "github_closed", "labels_removed")},
                         {"watched": 0, "merged": 1, "issues_closed": 0, "github_closed": 1, "labels_removed": 1})
        lines = aftercare.facts_lines(a)
        self.assertIn("merged 1", lines[0])
        self.assertEqual(lines[1], "after the PRs, notified: merged 1")
        text = flow.facts_text({"repo": REPO, "flow": {"tracker": TRACKER, "run": 1, "state": "running",
                                                         "waits": {}}, "items": [],
                                "github": {"reads": 0, "reads_max": 1, "skipped": []}, "aftercare": a})
        self.assertIn("- after the PRs (last tick", text)


AC_ON = {"format": 1, "features": {"flow": True, "flow-aftercare": True}}


class Supervisor(TF.Case):
    """The flow's two call sites (§2): the item boundary and the waits' sleeps, every AFTERCARE_POLL_S, with the base's
    switch only; nothing it raises stops the flow."""

    def setUp(self):
        super().setUp()
        self.ticks, self.answer = [], None

    def fake(self, gh, fp, items, *, home, now, environ, **kw):
        self.ticks.append(now)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer or {"log": None, "reads": 0, "warnings": []}

    def go(self, settings, **kw):
        self.git.config = ("100644", "x", (json.dumps(settings) + "\n").encode())
        return self.run_flow(self.units(aftercare=self.fake), **kw)

    def test_off_it_is_never_called(self):
        self.go(TF.ON)
        self.ended("finished", "drained")
        self.assertEqual(self.ticks, [])
        self.assertEqual(flow.FlowUnits(**{k: None for k in flow.UNIT_NAMES}).aftercare, aftercare.tick,
                         "the seam may be left out")

    def test_on_it_ticks_at_boundaries_and_in_waits_at_most_every_poll(self):
        self.go(AC_ON)
        self.ended("finished", "drained")
        self.assertGreaterEqual(len(self.ticks), 3, "the boundaries and the idle wait's sleeps")
        self.assertTrue(all(b - a >= defaults.AFTERCARE_POLL_S for a, b in zip(self.ticks, self.ticks[1:])))

    def test_what_it_did_is_one_log_line_and_its_warnings_are_warnings(self):
        self.answer = {"log": {"checked": [901], "merged": [901], "closed": [101], "labels": {"101": ["guild:ready"]},
                               "notified": {"merged": 1}, "errors": [], "stopped": None, "reads": 2},
                       "reads": 2, "warnings": ["after the pull requests: stopped at `forbidden`"]}
        self.go(AC_ON, max_issues=1)
        lines = self.log("aftercare")
        self.assertTrue(lines)
        self.assertEqual(lines[0]["data"]["merged"], [901])
        self.assertIn("after the PRs: merged #901, closed #101, labels off 1, merged 1", self.out.getvalue())
        self.assertTrue(any("stopped at `forbidden`" in (x.get("note") or "") for x in self.log("warning")))

    def wt_answer(self, worktrees):
        return {"log": {"checked": [901], "merged": [], "closed": [], "labels": {}, "notified": {}, "errors": [],
                        "stopped": None, "reads": 1, "worktrees": worktrees}, "reads": 1, "warnings": []}

    def test_1_5_9_w6_the_worktrees_are_said_a_retried_kept_one_is_not_news(self):
        self.answer = self.wt_answer({"removed": [101], "kept": {"102": "unpushed", "103": "running"}})
        self.go(AC_ON, max_issues=1)
        out = self.out.getvalue()
        self.assertIn("after the PRs: worktrees removed #101, worktrees kept #102 (unpushed)\n", out)
        self.assertNotIn("(running)", out)

    def test_1_5_9_w6_a_tick_with_nothing_new_says_no_empty_line(self):
        self.answer = self.wt_answer({"removed": [], "kept": {"103": "running"}})
        self.go(AC_ON, max_issues=1)
        self.assertTrue(self.log("aftercare"), "the log line keeps it")
        self.assertNotIn("after the PRs:", self.out.getvalue())

    def test_an_error_never_stops_the_flow(self):
        self.answer = RuntimeError("boom")
        self.go(AC_ON)
        self.ended("finished", "drained")
        self.assertEqual(self.started(), [101, 102, 103])
        self.assertTrue(any("RuntimeError: boom" in (x.get("note") or "") for x in self.log("warning")))

    def test_a_ledger_that_does_not_read_turns_it_off_for_the_run(self):
        self.answer = aftercare.Unreadable("aftercare.json: bad")
        self.go(AC_ON)
        self.ended("finished", "drained")
        self.assertEqual(len(self.ticks), 1)

    def test_the_feed_and_the_dashboard_show_the_ledger(self):
        """§7: FlowSummary.aftercare (feed minor 4) from the ledger only — null without one; flow.html draws it only
        when there is one."""
        from gxengine import dashboard, feed, schema
        self.go(TF.ON)
        doc, _ = feed.Snapshot(self.home, environ=self.env).build(now=self.t)
        schema.validate(doc, "feed-v1-snapshot")
        self.assertEqual((doc["minor"], doc["data"]["flows"][0]["aftercare"]), (4, None))
        self.assertNotIn("PR 뒤 뒷정리", dashboard.flow(doc, {}, None))
        with open(os.path.join(ENGINE, "tests", "fixtures", "contracts", "flow-aftercare.example.json")) as f:
            led = json.load(f)
        aftercare.save(self.fp, dict(led, repo=TF.REPO, tracker=TF.T))
        doc, _ = feed.Snapshot(self.home, environ=self.env).build(now=self.t)
        schema.validate(doc, "feed-v1-snapshot")
        a = doc["data"]["flows"][0]["aftercare"]
        self.assertEqual({k: a[k] for k in ("watched", "merged", "github_closed", "labels_removed", "pending")},
                         {"watched": 1, "merged": 1, "github_closed": 1, "labels_removed": 2, "pending": 1})
        self.assertEqual(a["notified"]["ci-failed"], 1)
        self.assertEqual([e["kind"] for e in a["recent"]], ["changes-requested", "ci-failed", "merged"])
        page = dashboard.flow(doc, {}, None)
        self.assertIn("<h3>PR 뒤 뒷정리</h3>", page)
        self.assertIn("감시 중 PR 1 · 머지 1", page)
        self.assertIn("못 보낸 알림 1", page)
        self.assertIn("CI 실패", page)


if __name__ == "__main__":
    unittest.main()


class CommentIds(unittest.TestCase):
    def test_posted_ids_are_kept_for_the_next_known(self):
        """1.5.6: each posted comment's id is kept (newest COMMENT_IDS_MAX) — the next post's known= (H2-R2)."""
        from gxengine import aftercare as AC
        led = {}
        for cid in (None, 0, "7", 5):
            AC._posted(led, cid)
        self.assertEqual(led, {"comment_ids": [5]})
        for cid in range(6, 6 + AC.COMMENT_IDS_MAX):
            AC._posted(led, cid)
        self.assertEqual(len(led["comment_ids"]), AC.COMMENT_IDS_MAX)
        self.assertEqual(led["comment_ids"][-1], 5 + AC.COMMENT_IDS_MAX)
