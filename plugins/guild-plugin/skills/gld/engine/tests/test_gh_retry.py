"""1.4.3 (jli #335): a GitHub hiccup is tried again instead of stopping the Issue for a human.

One `HTTP 504: 504 Gateway Timeout` of `gh issue view` at ac-format stopped jli #335 (infra-stop, op-failed); the human
only answered rerun. Now github.Gh.call tries a READ / REPEATABLE / DELETE / CREATE_LABEL call again after 2·4·8 s when
the answer is a hiccup (github.transient), never a 4xx / auth / rate limit; a write that would make a second comment,
Issue or PR (ONCE) is tried again only by its function, after a look-up finds that it did not land. A failure that
stays is the same infra-stop as before, with the tries in its note and data.

Through the fake gh (tests/fakes/bin/gh — a rule with `times` answers that many calls). The tests package sets the
waits to 0 (tests/__init__.py); a Gh here sets 2·4·8 again and records the sleeps instead of sleeping.
"""

import json
import os
import re
import tempfile
import unittest

from gxengine import driver, github
from tests import c_world as W
from tests.helpers import fakes

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_ROOT = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))
R = "repos/acme/app/"
H504 = "HTTP 504: 504 Gateway Timeout (https://api.github.com/graphql)\n"
H502 = "HTTP 502: Bad Gateway\n"
VIEW = ["issue", "view", "42", "--repo", "acme/app", "--json", "number,title,body,labels,state,stateReason,createdAt"]
ISSUE = {"number": 42, "title": "t", "body": "b", "labels": [], "state": "OPEN", "stateReason": None,
         "createdAt": "2026-12-10T00:00:00Z"}
COMMENTS = ["api", R + "issues/42/comments", "--paginate"]
POST_COMMENT = ["api", "-X", "POST", R + "issues/42/comments", "--input", "-"]
WAITS = (2, 4, 8)


def fail(args, stderr=H504, times=None):
    rule = {"args": list(args), "stderr": stderr, "exit_code": 1}
    if times is not None:
        rule["times"] = times
    return rule


def ok(args, js=None, times=None):
    rule = {"args": list(args), "json": js}
    if times is not None:
        rule["times"] = times
    return rule


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-ghretry-")
        self.tmp = os.path.realpath(self._tmp.name)
        self.log = os.path.join(self.tmp, "log")
        self.slept, self.seen = [], []

    def tearDown(self):
        self._tmp.cleanup()

    def gh(self, rules):
        path = os.path.join(self.tmp, "rules-%d.json" % len(os.listdir(self.tmp)))
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"rules": rules}, f)
        g = github.Gh("acme/app", env=fakes.fake_env(gh_fixtures=path, gh_log=self.log), plugin_root=PLUGIN_ROOT)
        g.retry_waits, g.sleep, g.on_retry = WAITS, self.slept.append, self.seen.append
        return g

    def argv(self):
        return [c["argv"] for c in fakes.gh_calls(self.log)]

    def count(self, args):
        return sum(1 for a in self.argv() if a == list(args))


class Classify(unittest.TestCase):
    def test_what_is_a_hiccup(self):
        def e(stderr, rc=1):
            return github.GhError("x", (), rc, stderr)
        for text in (H504, H502, "HTTP 500: Internal Server Error", "HTTP 503: Service Unavailable",
                     "gh: 502 Bad Gateway", "Post \"https://api.github.com/graphql\": read tcp: connection reset by peer",
                     "Get \"https://api.github.com/x\": net/http: TLS handshake timeout", "unexpected EOF",
                     "dial tcp 140.82.112.6:443: i/o timeout",
                     "GraphQL: Something went wrong while executing your query. This may be the result of a timeout",
                     "We couldn't respond to your request in time. Sorry about that."):
            self.assertTrue(github.transient(e(text)), text)
        self.assertTrue(github.transient(e("timeout", rc=None)), "gh killed after TIMEOUT_S")
        for text in ("HTTP 404: Not Found", "HTTP 401: Bad credentials", "HTTP 403: Forbidden",
                     "HTTP 403: You have exceeded a secondary rate limit", "HTTP 429: Too Many Requests",
                     "GraphQL: API rate limit exceeded for user ID 1.", "HTTP 422: Validation Failed",
                     "GraphQL: Could not resolve to an Issue with the number of 42. (repository.issue)",
                     "To get started with GitHub CLI, please run:  gh auth login", "no fixture", ""):
            self.assertFalse(github.transient(e(text)), text)
        self.assertFalse(github.transient(github.GhError("gh could not start: x", (), None, "[Errno 2] x")))
        self.assertFalse(github.transient(ValueError("HTTP 504")))

    def test_a_dropped_connection_or_stream_is_a_hiccup(self):
        """1.5.1 D7 (jli #408): gh (Go net/http, http2) says a dropped stream / connection in its own words, with no
        HTTP status — the first one stopped the Issue at its first try. The strings are Go's, the first two as gh printed
        them (#408's summary PATCH; word_app flow's run-marker PATCH, gh's text for a DNS failure)."""
        def e(stderr):
            return github.GhError("x", (), 1, stderr)
        url = '"https://api.github.com/repos/acme/app/issues/comments/7001": '
        for text in (
                "Patch \"https://api.github.com/repos/japanlifeinfo/poc-service/issues/comments/7826735177\": http2: "
                "Transport: cannot retry err [stream error: stream ID 1; REFUSED_STREAM; received from peer] after "
                "Request.Body was written; define Request.GetBody to avoid this error",
                "error connecting to api.github.com\ncheck your internet connection or https://githubstatus.com",
                "Post " + url + "stream error: stream ID 5; INTERNAL_ERROR; received from peer",
                "Post \"https://api.github.com/graphql\": http2: server sent GOAWAY and closed the connection; "
                "LastStreamID=1999, ErrCode=NO_ERROR, debug=\"\"",
                "Get " + url + "http2: Transport received Server's graceful shutdown GOAWAY",
                "Get " + url + "http2: client connection lost",
                "Patch " + url + "read tcp 192.168.1.2:50123->140.82.112.6:443: use of closed network connection",
                "Patch " + url + "write tcp 192.168.1.2:50123->140.82.112.6:443: write: broken pipe",
                "Get " + url + "dial tcp 140.82.112.6:443: connect: connection refused",
                "Get " + url + "dial tcp 140.82.112.6:443: connect: operation timed out",
                "Get " + url + "dial tcp 140.82.112.6:443: connect: network is unreachable",
                "Get " + url + "dial tcp 140.82.112.6:443: connect: no route to host",
                "Get " + url + "EOF", "Get " + url + "EOF\n",
                "Get " + url + "net/http: timeout awaiting response headers",
                "Get " + url + "http: server closed idle connection"):
            self.assertTrue(github.transient(e(text)), text)
        for text in ("Get " + url + "tls: failed to verify certificate: x509: certificate signed by unknown authority",
                     "HTTP 403: Forbidden (https://api.github.com/x)\nstream error: stream ID 1; REFUSED_STREAM",
                     "HTTP 422: Validation Failed: EOF", "error connecting to api.github.com\ngh auth login",
                     "unexpected end of JSON input", "EOF while parsing a value"):
            self.assertFalse(github.transient(e(text)), text)

    def test_the_kind_of_every_call_shape_the_engine_sends(self):
        """The shapes of every module's gh call (see ops/v143-ghretry-report.md, module table)."""
        K = github
        shapes = [
            (VIEW, K.READ),                                                           # github.read_issue (driver)
            (COMMENTS, K.READ),
            (["api", R + "issues/5"], K.READ),
            (["pr", "list", "--repo", "acme/app", "--state", "open", "--limit", "500", "--json", "x"], K.READ),
            (["repo", "view", "acme/app", "--json", "defaultBranchRef"], K.READ),     # driver, sprinttracker
            (["pr", "view", "7", "--repo", "acme/app", "--json", "state,mergedAt,mergeCommit"], K.READ),  # methodstats
            (["search", "issues", "--repo", "acme/app", "--limit", "5", "--json", "x", "--", "w"], K.READ),
            (["api", "graphql", "-f", "query=query($o:String!){x}", "-f", "o=acme", "-F", "p=1"], K.READ),  # measure
            (["api", "graphql", "-f", "query=mutation { x }"], K.ONCE),
            (["api", "graphql"], K.ONCE),
            (["api", "-X", "PATCH", R + "issues/comments/7", "--input", "-"], K.REPEATABLE),   # summary, sprinttracker
            (["api", "-X", "PATCH", R + "pulls/7", "--input", "-"], K.REPEATABLE),
            (["api", "-X", "PATCH", R + "issues/7", "--input", "-"], K.REPEATABLE),
            (["api", "-X", "POST", R + "issues/42/labels", "--input", "-"], K.REPEATABLE),
            (["issue", "close", "42", "--repo", "acme/app", "--reason", "completed"], K.REPEATABLE),
            (["api", "-X", "DELETE", R + "issues/42/labels/guild%3Ax"], K.DELETE),
            (["api", "-X", "DELETE", R + "git/refs/heads/gld/42"], K.DELETE),
            (["api", "-X", "POST", R + "labels", "--input", "-"], K.CREATE_LABEL),
            (POST_COMMENT, K.ONCE),
            (["api", "-X", "POST", R + "issues", "--input", "-"], K.ONCE),
            (["api", "-X", "POST", R + "pulls", "--input", "-"], K.ONCE),
            (["api", R + "issues", "-f", "title=x"], K.ONCE),                          # gh's own POST default
            (["pr", "create", "--title", "x"], K.ONCE),
            (["issue", "comment", "42", "--body", "x"], K.ONCE),
        ]
        for args, kind in shapes:
            self.assertEqual(github.call_kind(tuple(args)), kind, args)

    def test_every_module_reaches_github_through_github_gh(self):
        """No engine module starts `gh` itself — so Gh.call (and its retry) is every module's way to GitHub."""
        pkg = os.path.join(ENGINE, "gxengine")
        own = re.compile(r"""\[\s*["']gh["']\s*,|which\(\s*["']gh["']|["']gh\s+(api|issue|pr|repo|search)\b""")
        starts = []
        for dirpath, _, files in os.walk(pkg):
            for name in files:
                if name.endswith(".py") and name != "github.py":
                    with open(os.path.join(dirpath, name), encoding="utf-8") as f:
                        if own.search(f.read()):
                            starts.append(name)
        self.assertEqual(starts, [])
        with open(os.path.join(pkg, "github.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertEqual(src.count("subprocess.run("), 1, "Gh._run is the one place gh runs")


class Reads(Base):
    def test_jli335_one_504_of_issue_view_then_the_answer(self):
        g = self.gh([fail(VIEW, times=1), ok(VIEW, ISSUE), ok(COMMENTS, [])])
        self.assertEqual(github.read_issue(g, 42)["number"], 42)
        self.assertEqual(self.count(VIEW), 2)
        self.assertEqual(self.slept, [2])
        self.assertEqual(self.seen, [{"call": "issue view 42 --repo acme/app --json", "attempt": 1,
                                      "error": H504.strip(), "wait_s": 2}])
        self.assertEqual(g.retried, self.seen)

    def test_a_504_that_stays_is_left_after_four_tries(self):
        g = self.gh([fail(VIEW)])
        with self.assertRaises(github.GhError) as cm:
            github.read_issue(g, 42)
        e = cm.exception
        self.assertEqual((e.attempts, e.waited_s), (4, 14))
        self.assertIn("HTTP 504", str(e))
        self.assertTrue(str(e).endswith("[tried 4 times over 14s]"), str(e))
        self.assertEqual(self.slept, [2, 4, 8])
        self.assertEqual(self.count(VIEW), 4)
        self.assertEqual(github.failure_data(e), {"gh": {"attempts": 4, "waited_s": 14, "last_error": H504.strip()}})

    def test_a_404_is_not_tried_again(self):
        g = self.gh([fail(["api", R + "issues/5"], "HTTP 404: Not Found\n")])
        self.assertIsNone(github.issue_state(g, 5))
        self.assertEqual(self.count(["api", R + "issues/5"]), 1)
        self.assertEqual(self.slept, [])

    def test_auth_rate_limit_and_refusals_are_not_tried_again(self):
        for stderr in ("HTTP 401: Bad credentials", "HTTP 403: You have exceeded a secondary rate limit",
                       "HTTP 429: Too Many Requests", "GraphQL: API rate limit exceeded for user ID 1.",
                       "GraphQL: Could not resolve to an Issue with the number of 42. (repository.issue)"):
            with self.subTest(stderr=stderr):
                self.log, self.slept = os.path.join(self.tmp, "log-%d" % len(os.listdir(self.tmp))), []
                g = self.gh([fail(VIEW, stderr + "\n")])
                with self.assertRaises(github.GhError) as cm:
                    github.read_issue(g, 42)
                self.assertEqual(cm.exception.attempts, 1)
                self.assertNotIn("tried", str(cm.exception))
                self.assertEqual((self.count(VIEW), self.slept), (1, []))

    def test_a_hiccup_then_a_404_stops_at_the_404(self):
        g = self.gh([fail(VIEW, times=1), fail(VIEW, "HTTP 404: Not Found\n")])
        with self.assertRaises(github.GhError) as cm:
            github.read_issue(g, 42)
        self.assertEqual(cm.exception.attempts, 2)
        self.assertIn("HTTP 404", str(cm.exception))
        self.assertEqual(self.slept, [2])

    def test_a_timed_out_gh_is_tried_again(self):
        g = self.gh([])
        answers = [github.GhError("gh issue view 42: timed out", VIEW, None, "timeout"), json.dumps(ISSUE)]

        def run(args, input, timeout):
            got = answers.pop(0)
            if isinstance(got, Exception):
                raise got
            return got
        g._run = run
        self.assertEqual(json.loads(g.call(*VIEW))["number"], 42)
        self.assertEqual(self.slept, [2])

    def test_a_reader_that_bounds_its_own_time_gets_one_try(self):
        """ghfacts / measure give `timeout` and write a failed look-up down — no wait inside their time cap."""
        g = self.gh([fail(["api", R + "issues/5"])])
        with self.assertRaises(github.GhError):
            g.call("api", R + "issues/5", timeout=5)
        self.assertEqual((self.count(["api", R + "issues/5"]), self.slept), (1, []))

    def test_a_test_double_without_waits_is_not_tried_again(self):
        self.assertEqual(github.retry_waits(object()), ())


class RepeatableWrites(Base):
    PATCH = ["api", "-X", "PATCH", R + "issues/comments/7001", "--input", "-"]

    def test_a_summary_patch_is_sent_again(self):
        g = self.gh([fail(self.PATCH, H502, times=1), ok(self.PATCH, {"id": 7001})])
        self.assertEqual(github.upsert_summary(g, 42, 7001, "body"), 7001)
        sent = [c["stdin"] for c in fakes.gh_calls(self.log)]
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0], sent[1])

    def test_jli408_a_refused_stream_of_the_summary_patch_is_sent_again(self):
        """1.5.1 D7: #408 stopped (infra-stop, attempts 1) on one REFUSED_STREAM of the summary PATCH before typecheck."""
        refused = ("Patch \"https://api.github.com/repos/acme/app/issues/comments/7001\": http2: Transport: cannot retry "
                   "err [stream error: stream ID 1; REFUSED_STREAM; received from peer] after Request.Body was written; "
                   "define Request.GetBody to avoid this error\n")
        g = self.gh([fail(self.PATCH, refused, times=1), ok(self.PATCH, {"id": 7001})])
        self.assertEqual(github.upsert_summary(g, 42, 7001, "body"), 7001)
        sent = [c["stdin"] for c in fakes.gh_calls(self.log)]
        self.assertEqual((len(sent), sent[0] == sent[1]), (2, True))
        self.assertEqual(self.slept, [2])
        self.assertIn("REFUSED_STREAM", self.seen[0]["error"])

    def test_a_maintenance_issue_body_patch_is_sent_again_and_an_unchanged_one_not_at_all(self):
        """1.5.0: maintscan's body rewrite goes through github.update_marked_issue — Gh.call's tries (REPEATABLE)."""
        patch = ["api", "-X", "PATCH", R + "issues/101", "--input", "-"]
        marker = "<!-- guild:maintenance kind=deps key=bundle -->"
        g = self.gh([fail(patch, H502, times=1), ok(patch, {"number": 101})])
        self.assertTrue(github.update_marked_issue(g, 101, "new body", marker, tail="\nDependabot: #2\n",
                                                   current=marker + "\nold body\n"))
        sent = [c["stdin"] for c in fakes.gh_calls(self.log)]
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0], sent[1])
        self.assertTrue(json.loads(sent[0])["body"].startswith(marker + "\nnew body"))
        self.assertEqual(self.slept, [2])
        g = self.gh([])
        self.assertFalse(github.update_marked_issue(g, 101, "new body", marker, tail="\nDependabot: #2\n",
                                                    current=json.loads(sent[0])["body"].replace("\n", "\r\n")))
        self.assertEqual(len(fakes.gh_calls(self.log)), 2)

    def test_issue_close_and_a_label_put_are_sent_again(self):
        close = ["issue", "close", "42", "--repo", "acme/app", "--reason", "completed"]
        put = ["api", "-X", "POST", R + "issues/42/labels", "--input", "-"]
        g = self.gh([fail(close, times=1), {"args": close, "stdout": ""}, fail(put, times=2), ok(put, [])])
        github.close_issue(g, 42, "completed")
        github.add_label(g, 42, "guild:needs-human", known={"guild:needs-human"})
        self.assertEqual((self.count(close), self.count(put)), (2, 3))
        self.assertEqual(self.slept, [2, 2, 4])

    def test_a_delete_whose_answer_was_lost_is_done(self):
        """A later try that GitHub answers 404 means the first one deleted it."""
        delete = ["api", "-X", "DELETE", R + "issues/42/labels/guild%3Aplan"]
        g = self.gh([fail(delete, H502, times=1), fail(delete, "HTTP 404: Not Found\n")])
        self.assertIsNone(g.api("DELETE", R + "issues/42/labels/guild%3Aplan"))
        self.assertEqual(self.count(delete), 2)
        g = self.gh([fail(delete, "HTTP 404: Not Found\n")])
        with self.assertRaises(github.GhError):                     # a 404 on the first try is still a 404
            g.api("DELETE", R + "issues/42/labels/guild%3Aplan")

    def test_a_label_create_whose_answer_was_lost_is_done(self):
        create = ["api", "-X", "POST", R + "labels", "--input", "-"]
        g = self.gh([fail(create, H502, times=1),
                     fail(create, 'HTTP 422: Validation Failed {"errors":[{"code":"already_exists"}]}\n')])
        g.api("POST", R + "labels", {"name": "guild:plan", "color": "5319e7"})
        self.assertEqual(self.count(create), 2)


class OnceWrites(Base):
    """A comment / Issue / PR: Gh.call sends it once; its function looks whether it landed before another try."""

    def text(self, g, body="hello", marker="comment"):
        return github._outgoing(g, body, head=github._marker(marker) + "\n")

    def test_a_comment_that_did_not_land_is_posted_again_after_a_look(self):
        g = self.gh([fail(POST_COMMENT, times=1), ok(COMMENTS, []), ok(POST_COMMENT, {"id": 9})])
        self.assertEqual(github.post_comment(g, 42, "hello"), 9)
        self.assertEqual(self.argv(), [POST_COMMENT, COMMENTS, POST_COMMENT])
        self.assertEqual(self.slept, [2])

    def test_a_comment_that_landed_is_not_posted_twice(self):
        g = self.gh([])
        landed = {"id": 9, "body": self.text(g), "author_association": "MEMBER"}
        g = self.gh([fail(POST_COMMENT), ok(COMMENTS, [landed])])
        self.assertEqual(github.post_comment(g, 42, "hello"), 9)
        self.assertEqual(self.count(POST_COMMENT), 1)

    def test_a_comment_whose_connection_was_lost_after_it_landed_is_not_posted_twice(self):
        """1.5.1 D7: a lost connection may come after GitHub made the comment — the look after the wait finds it."""
        lost = 'Post "https://api.github.com/repos/acme/app/issues/42/comments": http2: client connection lost\n'
        g = self.gh([])
        landed = {"id": 9, "body": self.text(g), "author_association": "MEMBER"}
        g = self.gh([fail(POST_COMMENT, lost), ok(COMMENTS, [landed])])
        self.assertEqual(github.post_comment(g, 42, "hello"), 9)
        self.assertEqual(self.argv(), [POST_COMMENT, COMMENTS])
        self.assertEqual(self.slept, [2])

    def test_a_comment_that_never_lands_stops_after_four_posts_with_a_look_between(self):
        g = self.gh([fail(POST_COMMENT), ok(COMMENTS, [])])
        with self.assertRaises(github.GhError) as cm:
            github.post_comment(g, 42, "hello")
        self.assertEqual(cm.exception.attempts, 4)
        self.assertEqual(self.argv(), [POST_COMMENT, COMMENTS] * 4)
        self.assertEqual(self.slept, [2, 4, 8])

    def test_a_refused_comment_is_not_posted_again(self):
        g = self.gh([fail(POST_COMMENT, "HTTP 422: Validation Failed\n"), ok(COMMENTS, [])])
        with self.assertRaises(github.GhError):
            github.post_comment(g, 42, "hello")
        self.assertEqual(self.argv(), [POST_COMMENT])

    def test_when_the_look_fails_nothing_is_posted_again(self):
        g = self.gh([fail(POST_COMMENT, times=1), fail(COMMENTS, "HTTP 403: Forbidden\n"), ok(POST_COMMENT, {"id": 9})])
        with self.assertRaises(github.GhError) as cm:
            github.post_comment(g, 42, "hello")
        self.assertIn("HTTP 504", str(cm.exception), "the POST's own error")
        self.assertEqual(self.count(POST_COMMENT), 1)

    PULLS = ["api", R + "pulls?head=acme%3Agld%2F42&state=all"]
    POST_PR = ["api", "-X", "POST", R + "pulls", "--input", "-"]
    OPEN_PR = {"number": 77, "state": "open", "head": {"ref": "gld/42"}, "html_url": "https://github.com/acme/app/pull/77"}

    def test_a_pr_that_landed_is_not_made_twice(self):
        g = self.gh([ok(self.PULLS, [], times=1), fail(self.POST_PR), ok(self.PULLS, [self.OPEN_PR])])
        got = github.create_pr(g, "gld/42", "main", "Title", "Body", closes=42)
        self.assertEqual(got, {"number": 77, "url": "https://github.com/acme/app/pull/77"})
        self.assertEqual(self.count(self.POST_PR), 1)

    def test_a_pr_that_did_not_land_is_made_after_a_look(self):
        g = self.gh([ok(self.PULLS, []), fail(self.POST_PR, H502, times=1),
                     ok(self.POST_PR, {"number": 78, "html_url": "u"})])
        self.assertEqual(github.create_pr(g, "gld/42", "main", "Title", "Body")["number"], 78)
        self.assertEqual(self.argv(), [self.PULLS, self.POST_PR, self.PULLS, self.POST_PR])

    POST_ISSUE = ["api", "-X", "POST", R + "issues", "--input", "-"]

    def test_a_followup_issue_that_landed_is_not_made_twice(self):
        marker = github.followup_marker(42, github.followup_key("D1", {"x": 1}))
        search = ["api", R + "issues?labels=guild%3Afollowup&state=all&per_page=100", "--paginate"]
        g = self.gh([ok(search, [], times=1), fail(self.POST_ISSUE), ok(search, [{"number": 90, "body": marker + "\nb"}])])
        got = github.create_followup(g, "Title", "body", ["guild:followup"], marker)
        self.assertEqual((got["number"], got["created"]), (90, True))
        self.assertEqual(self.count(self.POST_ISSUE), 1)

    def test_a_proposal_issue_that_landed_is_not_made_twice(self):
        marker = "<!-- guild:proposal key=g1 -->"
        label = github.PROPOSAL_LABEL
        search = ["api", R + f"issues?labels={github._q(label)}&state=open&per_page=100", "--paginate"]
        g = self.gh([ok(search, [], times=1), fail(self.POST_ISSUE), ok(search, [{"number": 91, "body": marker + "\nb"}])])
        self.assertEqual(github.create_marked_issue(g, "Title", "body", [label], marker)["number"], 91)
        self.assertEqual(self.count(self.POST_ISSUE), 1)

    def test_an_epic_child_that_landed_is_not_made_twice(self):
        marker = "<!-- guild:child parent=7 key=s1 -->"
        children = ["api", R + "issues?labels=guild%3Achild&state=all&per_page=100", "--paginate"]
        labels = ["api", R + "labels?per_page=100", "--paginate"]
        g = self.gh([ok(children, [], times=1), ok(labels, [{"name": "guild:child"}, {"name": "guild:analyze"}]),
                     fail(self.POST_ISSUE), ok(children, [{"number": 92, "body": marker + "\nb", "state": "open"}])])
        self.assertEqual(github.create_child(g, "Title", "body", marker), 92)
        self.assertEqual(self.count(self.POST_ISSUE), 1)


class DriverStops(unittest.TestCase):
    """The engine end to end (c_world, the real Gh over the fake gh binary)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.w = W.World(self._tmp.name)
        self.w.subprocess_gh = True

    def tearDown(self):
        self._tmp.cleanup()

    def run_with_view_failing(self, times):
        rules = W.gh_rules()
        view = rules["rules"][1]
        self.assertEqual(view["args"][:2], ["issue", "view"])
        rules["rules"][1:1] = [dict(view, times=1), fail(view["args"], times=times)]     # the start reads, then 504
        self.w.set_gh(rules)
        return self.w.run(W.units(self.w))

    def retries(self):
        return [l for l in self.w.log() if l["event"] == "warning" and (l.get("data") or {}).get("kind") == "gh-retry"]

    def test_jli335_one_504_at_a_step_does_not_stop_the_issue(self):
        rc = self.run_with_view_failing(1)
        self.assertEqual(rc, driver.EXIT_OK, self.w.out.getvalue())
        self.assertIsNone(self.w.state()["stop"])
        [r] = self.retries()
        self.assertEqual((r["data"]["call"], r["data"]["attempt"]), ("issue view 42 --repo acme/app --json", 1))
        self.assertIn("HTTP 504", r["data"]["error"])
        self.assertIn("GitHub hiccup: gh issue view 42", self.w.out.getvalue())

    def test_a_504_that_stays_is_still_an_infra_stop_with_its_tries(self):
        rc = self.run_with_view_failing(1 + len(github.RETRY_WAITS_S))
        self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN, self.w.out.getvalue())
        st = self.w.state()["stop"]
        self.assertEqual((st["reason"], st["status"]), ("infra-stop", "needs_human"))
        [stop] = [l for l in self.w.log() if l["event"] == "stop"]
        self.assertIn("HTTP 504", stop["note"])
        self.assertIn("[tried 4 times over 0s]", stop["note"])
        self.assertEqual(stop["data"]["gh"]["attempts"], 4)
        self.assertIn("HTTP 504", stop["data"]["gh"]["last_error"])
        self.assertEqual(len(self.retries()), 3)


if __name__ == "__main__":
    unittest.main()
