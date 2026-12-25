"""1.4.0 G1 W6: engine.py watch file-issue — a raised repository-environment finding becomes one guild:watch issue in its
repository (design v140/g1-goal-watch-design.md §3.4): features.watch-issues off → refused with no GitHub call, the
marker, the labels (type:bug only when the repository has it), an open issue of the signature → one count comment,
closed within 30 days → not made again, the caps (3 open, 2 a week), no path of this machine or session text in the
body. A fake GitHub in memory."""

import datetime
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock
import urllib.parse

from gxengine import cli, features, github, watchrun as R
from tests.test_watch import issue, stop_line
from tests.helpers.gitrepo import NO_MAINTENANCE_ENV

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_ROOT = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))
REPO = "o/a"
NOW = datetime.datetime(2026, 12, 9, tzinfo=datetime.timezone.utc).timestamp()


class World:
    def __init__(self, labels=("type:bug",)):
        self.labels = set(labels)
        self.issues = {}
        self.comments = {}
        self.calls = []

    def add(self, n, title="t", body="", labels=(), state="open", closed_at=None):
        self.issues[n] = {"number": n, "title": title, "body": body, "labels": [{"name": x} for x in labels],
                          "state": state, "state_reason": None, "closed_at": closed_at}


class FakeGh(github.Gh):
    def __init__(self, world):
        super().__init__(REPO, bin="/usr/bin/true", plugin_root=PLUGIN_ROOT)
        self.w = world

    def call(self, *args, input=None, timeout=None):
        raise AssertionError(f"unexpected gh {args}")

    def api(self, method, path, fields=None, paginate=False):
        self.w.calls.append((method, path))
        rest = path[len(f"repos/{REPO}/"):]
        if method == "GET" and rest.startswith("labels"):
            return [{"name": x} for x in sorted(self.w.labels)]
        if method == "POST" and rest == "labels":
            self.w.labels.add(fields["name"])
            return {"name": fields["name"]}
        if method == "GET" and rest.startswith("issues?"):
            q = urllib.parse.parse_qs(rest.split("?", 1)[1])
            lab, state = q["labels"][0], q["state"][0]
            return [i for i in self.w.issues.values() if lab in [x["name"] for x in i["labels"]]
                    and (state == "all" or i["state"] == state)]
        if rest.startswith("issues/") and rest.endswith("/comments"):
            n = int(rest.split("/")[1])
            if method == "GET":
                return self.w.comments.get(n, [])
            cid = 1000 + sum(len(v) for v in self.w.comments.values())
            self.w.comments.setdefault(n, []).append({"id": cid, "body": fields["body"],
                                                      "author_association": "OWNER"})
            return {"id": cid}
        if method == "GET" and rest.startswith("issues/"):
            return self.w.issues[int(rest.split("/")[1])]
        if method == "POST" and rest == "issues":
            n = max(list(self.w.issues) + [100]) + 1
            self.w.add(n, fields["title"], fields["body"], fields["labels"])
            return {"number": n, "html_url": f"https://github.com/{REPO}/issues/{n}"}
        raise AssertionError(f"unexpected api {method} {path}")


def git(cwd, *args):
    subprocess.run(["git", "-C", cwd, *args], check=True, capture_output=True,
                   env=dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", **NO_MAINTENANCE_ENV))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = os.path.join(self.tmp, "home")
        self.env = {"GLD_ENGINE_HOME": self.home, "HOME": self.tmp}
        self.w = World()
        self.dir = os.path.join(self.tmp, "repo")
        self.settings({"watch-issues": True})
        os.makedirs(os.path.join(self.home, "watch"), exist_ok=True)
        with open(os.path.join(self.home, "watch", "config.json"), "w", encoding="utf-8") as f:
            json.dump({"repos": [{"repo": REPO, "dir": self.dir}, {"repo": "o/b"}]}, f)

    def settings(self, feats, commit=True):
        """The repository's .claude/guild/config.json on its default line (main)."""
        if not os.path.isdir(os.path.join(self.dir, ".git")):
            os.makedirs(self.dir)
            git(self.dir, "init", "-q", "-b", "main")
        p = os.path.join(self.dir, ".claude", "guild", "config.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"features": feats}, f)
        if commit:
            git(self.dir, "add", "-A")
            git(self.dir, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "s")

    def env_finding(self, repo=REPO, n=1, times=2, code="blocked", step="verify"):
        issue(self.home, repo, n, [stop_line(f"2026-12-0{i + 1}T10:00:00Z", code, step, reason="env-problem")
                                   for i in range(times)])
        rep = R.scan(self.env)
        return next(f["id"] for f in rep["findings"] if f["kind"] == "repo-env" and repo in f["repos"]
                    and f["where"] == f"{code} @ {step}")

    def file(self, fid, now=NOW):
        return R.file_issue(self.env, fid, make_gh=lambda r: FakeGh(self.w), now=now)

    def cli(self, *argv):
        out = io.StringIO()
        return cli.main(["watch", *argv], environ=self.env, out=out), out.getvalue()

    def made(self):
        return [i for i in self.w.issues.values() if i["body"].startswith("<!-- guild:watch")]


class Switch(Base):
    def test_the_switch_is_known_off_and_built(self):
        known = list(features.KNOWN)                   # 1.4.0 merge 2: F1's and H1's switches come after it
        self.assertEqual(known[known.index("goal-proposals") + 1], "watch-issues")
        spec = features.KNOWN["watch-issues"]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires", ())), (False, True, ()))
        self.assertIs(features.enabled(None, "watch-issues"), False)

    def test_off_on_the_default_line_refused_with_no_github_call(self):
        fid = self.env_finding()
        self.settings({"watch-issues": False})
        with self.assertRaisesRegex(R.W.WatchError, "features.watch-issues is off"):
            self.file(fid)
        self.settings({"watch-issues": True}, commit=False)                    # the working folder never counts
        with self.assertRaisesRegex(R.W.WatchError, "features.watch-issues is off"):
            self.file(fid)
        self.assertEqual(self.w.calls, [])

    def test_refusals_before_github(self):
        fid = self.env_finding(times=1)                                        # watching, not raised
        with self.assertRaisesRegex(R.W.WatchError, "has not raised it"):
            self.file(fid)
        other = self.env_finding(repo="o/b", n=2)                              # its folder unknown
        with self.assertRaisesRegex(R.W.WatchError, "없음\\(폴더 모름\\)"):
            self.file(other)
        issue(self.home, REPO, 3, [stop_line(f"2026-12-0{i + 1}T10:00:00Z", "session-limit", "implement")
                                   for i in range(2)])
        eng = next(f["id"] for f in R.scan(self.env)["findings"] if f["kind"] == "engine-stop")
        with self.assertRaisesRegex(R.W.WatchError, "only a repository environment finding"):
            self.file(eng)
        self.assertEqual(self.cli("file-issue", "w:000000000000")[0], 4)
        self.assertEqual(self.w.calls, [])


class Create(Base):
    def test_one_issue_with_its_marker_labels_and_body(self):
        fid = self.env_finding()
        rep = self.file(fid)
        self.assertEqual((rep["action"], rep["issue"]), ("created", 101))
        i = self.made()[0]
        self.assertEqual(i["body"].split("\n", 1)[0], f"<!-- guild:watch sig={fid[2:]} -->")
        self.assertEqual([x["name"] for x in i["labels"]], ["guild:watch", "type:bug"])
        self.assertEqual(i["title"], "Guild watch: 반복되는 저장소 환경 문제 — blocked (verify)")
        self.assertIn("- 멈춘 곳: `blocked (verify)`", i["body"])
        self.assertIn("- #1 · `blocked` · 2026-12-01", i["body"])
        self.assertIn("같은 환경 문제를 2번", i["body"])
        for bad in (self.tmp, self.home, "/Users/", ".gld", "log.jsonl"):
            self.assertNotIn(bad, i["body"])
        f = R.state(R.read_ledger(self.env)[0])[fid]
        self.assertEqual([(h["kind"], h["ref"], h["state"]) for h in f["handling"]], [("issue", f"{REPO}#101", "open")])
        self.assertEqual(next(x for x in R.scan(self.env)["findings"] if x["id"] == fid)["status"], "handled")

    def test_no_type_label_when_the_repository_lacks_it(self):
        self.w.labels = set()
        self.file(self.env_finding())
        self.assertEqual([x["name"] for x in self.made()[0]["labels"]], ["guild:watch"])
        self.assertIn("guild:watch", self.w.labels)

    def test_the_cli_and_watch_next(self):
        fid = self.env_finding()
        acts = R.next_step(self.env, fid)["actions"]
        self.assertIn(f"`watch file-issue {fid}`", acts[1])
        self.settings({"watch-issues": False})
        self.assertEqual(len(R.next_step(self.env, fid)["actions"]), 1)        # off: the W5 text alone


class Duplicates(Base):
    def test_an_open_issue_of_the_signature_gets_one_count_comment(self):
        fid = self.env_finding()
        self.file(fid)
        issue(self.home, REPO, 2, [stop_line("2026-12-05T10:00:00Z", "blocked", "verify", reason="env-problem")])
        R.scan(self.env)
        rep = self.file(fid)
        self.assertEqual((rep["action"], rep["issue"]), ("commented", 101))
        self.file(fid)                                                         # the same count: no second comment
        self.assertEqual(len(self.made()), 1)
        self.assertEqual([c["body"].split("\n")[0] for c in self.w.comments[101]],
                         [f"<!-- guild:watch sig={fid[2:]} count=3 -->"])
        self.assertIn("모두 3번", self.w.comments[101][0]["body"])

    def test_watch_next_offers_the_count_comment_when_the_count_rose(self):
        """1.5.6 E13 (ops/v140-g-impl-report.md §7): a handled repo-env finding whose count rose since its open issue
        said it — watch next offers file-issue again (it was 「기다림」 alone, though the docs say run it again)."""
        fid = self.env_finding()
        self.file(fid)
        R.scan(self.env)                                                       # handled from the next scan on
        self.assertEqual(R.next_step(self.env, fid)["actions"], [f"기다림 — 열린 처리 issue {REPO}#101"])
        issue(self.home, REPO, 2, [stop_line("2026-12-05T10:00:00Z", "blocked", "verify", reason="env-problem")])
        R.scan(self.env)
        acts = R.next_step(self.env, fid)["actions"]
        self.assertEqual(len(acts), 2)
        self.assertEqual(acts[1], f"`watch file-issue {fid}` — 열린 이슈 {REPO}#101 에 횟수 댓글 (이슈가 말한 뒤 2 → 지금 3번)")
        self.assertEqual(self.file(fid)["action"], "commented")
        self.assertEqual(R.next_step(self.env, fid)["actions"], [f"기다림 — 열린 처리 issue {REPO}#101"])
        self.assertEqual(R.state(R.read_ledger(self.env)[0])[fid]["handling"][-1]["count"], 3)

    def test_a_handling_line_of_before_reads_the_last_occurrence(self):
        fid = self.env_finding()
        R.append(self.env, {"format": R.FORMAT, "event": "handle", "at": "2026-12-03T00:00:00Z", "id": fid,
                            "handling": {"kind": "issue", "ref": f"{REPO}#101", "state": "open",
                                         "at": "2026-12-03T00:00:00Z"}})
        f = R.state(R.read_ledger(self.env)[0])[fid]
        self.assertIsNone(R.issue_behind(f))                                   # the last occurrence 12-02: before it
        f["last"] = "2026-12-05T10:00:00Z"
        self.assertEqual(R.issue_behind(f), {"ref": f"{REPO}#101", "since": "?"})
        f["class"] = "guild"
        self.assertIsNone(R.issue_behind(f))

    def test_closed_within_30_days_not_made_again_then_made(self):
        fid = self.env_finding()
        self.file(fid)
        self.w.issues[101].update(state="closed", closed_at="2026-12-10T00:00:00Z")
        rep = self.file(fid, now=NOW + 2 * 86400)
        self.assertEqual((rep["action"], rep["issue"]), ("skipped", 101))
        self.assertIn("30일", rep["why"])
        f = R.state(R.read_ledger(self.env)[0])[fid]
        self.assertEqual(f["handling"][-1]["state"], "closed")
        rep = self.file(fid, now=NOW + 40 * 86400)
        self.assertEqual((rep["action"], rep["issue"]), ("created", 102))


class Caps(Base):
    def test_three_open_and_two_a_week(self):
        for n in (1, 2, 3):
            self.w.add(n, labels=("guild:watch",))
        rep = self.file(self.env_finding())
        self.assertEqual(rep["action"], "skipped")
        self.assertIn("열린 guild:watch 3개", rep["why"])
        self.w.issues.clear()
        a = self.env_finding(n=11, code="blocked", step="verify")
        b = self.env_finding(n=12, code="blocked", step="start")
        c = self.env_finding(n=13, code="blocked", step="test")
        self.assertEqual([self.file(x)["action"] for x in (a, b, c)], ["created", "created", "skipped"])
        self.assertIn("이번 주 새로 2개", self.file(c)["why"])
        self.assertEqual(self.file(c, now=NOW + 8 * 86400)["action"], "created")

    def test_the_caps_are_the_table_s(self):
        """1.5.6 E14 (ops/v140-g-impl-report.md §5 W6): the three numbers are data/watch/issues.json, not constants."""
        self.assertEqual(R.W.load_issue_caps(), {"open_max": 3, "week_max": 2, "closed_days": 30})
        for name in ("ISSUE_OPEN_MAX", "ISSUE_WEEK_MAX", "ISSUE_CLOSED_DAYS"):
            self.assertFalse(hasattr(R, name), name)
        self.w.add(1, labels=("guild:watch",))
        fid = self.env_finding()
        with mock.patch.object(R.W, "load_issue_caps", lambda: {"open_max": 1, "week_max": 2, "closed_days": 5}):
            rep = self.file(fid)
            self.assertEqual((rep["action"], rep["why"]), ("skipped", "상한 — 열린 guild:watch 1개 (≤1)"))
            self.w.issues.clear()
            self.file(fid)
            self.assertIn("닫힌 뒤 5일 동안", self.made()[0]["body"])
            self.w.issues[101].update(state="closed", closed_at="2026-12-09T00:00:00Z")
            self.assertEqual(self.file(fid, now=NOW + 4 * 86400)["action"], "skipped")
            self.assertEqual(self.file(fid, now=NOW + 6 * 86400)["action"], "created")

    def test_a_bad_table_is_refused(self):
        for t in ({"format": 1, "open_max": 3, "week_max": 2}, {"format": 1, "open_max": 0, "week_max": 2,
                                                                 "closed_days": 30},
                  {"format": 1, "open_max": True, "week_max": 2, "closed_days": 30}, [3, 2, 30]):
            path = os.path.join(self.tmp, "issues.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(t, f)
            with self.subTest(table=t), self.assertRaises(R.W.WatchError):
                R.W.load_issue_caps(path)


if __name__ == "__main__":
    unittest.main()
