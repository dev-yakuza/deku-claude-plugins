"""1.4.0 H1-3: `engine.py health scan|show|trend` over a synthetic repository (v140/h1-method-health-design.md §2.3,
§9): the snapshot is kept in the engine home only (the repository's folder unchanged), a commit already scanned is not
measured again, the default line is read (not the working folder nor the checked-out branch), the window ends at the
commit, retention, the trend window, exit codes, and commands/engine/health.md."""

import contextlib
import io
import json
import os
import re
import shutil
import tempfile
import unittest

from gxengine import cli, health, healthscan as HS, schema as S
from tests.helpers.gitrepo import GitRepo, run_git

REPO = "acme/app"
HERE = os.path.dirname(os.path.abspath(__file__))


def commit_at(repo, message, day):
    when = f"{day}T12:00:00Z"
    env = dict(repo.env, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    run_git(repo.path, "add", "-A", env=env)
    run_git(repo.path, "commit", "-q", "--allow-empty", "-m", message, env=env)
    return repo.head()


def long_function(name, n):
    return f"def {name}():\n" + "".join(f"    x{i} = {i}\n" for i in range(n)) + "    return x0\n"


class World(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        r = self.repo = GitRepo.create(self.tmp, name="app", files={"README.md": "app\n"}, with_remote=False)
        r.write("app/__init__.py", "")
        r.write("app/core.py", "from app import util\n\n" + long_function("big", 60))
        r.write("app/util.py", "def small():\n    return 1\n")
        r.write("tests/test_util.py", "from app import util\n\n\ndef test_small():\n    assert util.small() == 1\n")
        r.write("requirements.txt", "requests==2\nflask\n")
        commit_at(r, "feat: start", "2026-06-01")                         # before the 90-day window of the end
        r.write("app/core.py", "from app import util\n\n" + long_function("big", 61))
        commit_at(r, "fix: core off by one", "2026-11-01")
        r.write("app/util.py", "def small():\n    return 2\n")
        self.main = commit_at(r, "feat: util two", "2026-12-01")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)

    def tearDown(self):
        shutil.rmtree(self.tmp, True)

    def cli(self, *argv):
        out = io.StringIO()
        rc = cli.main(list(argv) + ["--home", self.home], environ=dict(self.repo.env), out=out)
        return rc, out.getvalue()

    def test_scan_keeps_the_snapshot_in_the_engine_home_only(self):
        before = self.repo.status()
        rc, text = self.cli("health", "scan", "--repo", REPO, "--git", self.repo.path)
        self.assertEqual(rc, 0, text)
        self.assertIn("measured in", text)
        self.assertEqual(self.repo.status(), before)
        d = HS.store_dir(self.home, REPO)
        self.assertEqual(sorted(os.listdir(d)), sorted([f"{self.main}.json", HS.INDEX]))
        snap = HS.load(self.home, REPO, self.main)
        S.validate(snap, health.KIND)
        by = {f["path"]: f for f in snap["files"]}
        self.assertEqual((snap["ref"], snap["date"], snap["totals"]["direct_deps"]), ("main", "2026-12-01", 2))
        self.assertEqual((by["app/core.py"]["changes"], by["app/core.py"]["fixes"]), (1, 1))    # June: outside
        self.assertEqual((by["app/util.py"]["tested"], by["app/core.py"]["tested"]), ("tested", "untested"))
        self.assertNotIn("app/__init__.py", by)                                   # no code line: text
        self.assertEqual(snap["totals"]["untested_files"], 1)
        self.assertEqual(by["app/core.py"]["fan_out"], 1)
        mtime = os.path.getmtime(os.path.join(d, f"{self.main}.json"))
        rc, text = self.cli("health", "scan", "--repo", REPO, "--git", self.repo.path)
        self.assertEqual(rc, 0)
        self.assertIn("cached", text)
        self.assertEqual(os.path.getmtime(os.path.join(d, f"{self.main}.json")), mtime)
        with open(os.path.join(d, HS.INDEX), encoding="utf-8") as f:
            self.assertEqual(len(f.read().splitlines()), 1)

    def test_the_default_line_not_the_working_folder(self):
        r = self.repo
        r.git("checkout", "-q", "-b", "topic")
        r.write("app/topic.py", long_function("topic", 80))
        commit_at(r, "feat: topic", "2026-12-02")
        r.write("app/loose.py", "def loose():\n    return 0\n")                # not committed
        snap, cached = HS.scan(r.path, REPO, self.home, dict(r.env))
        self.assertFalse(cached)
        self.assertEqual(snap["sha"], self.main)                                  # main, not the checked-out branch
        paths = {f["path"] for f in snap["files"]}
        self.assertNotIn("app/topic.py", paths)
        self.assertNotIn("app/loose.py", paths)

    def test_shortcuts_of_the_default_line(self):
        """1.4.1 lean ②: scan keeps the default line's `shortcut:` comments, an uncommitted one never counts; show
        lists the ones with no revisit condition first."""
        r = self.repo
        r.write("app/cache.py", "def get():\n    return {}  # shortcut: no eviction, a second process\n"
                                "# shortcut: one user only\n")
        main = commit_at(r, "feat: cache", "2026-12-02")
        r.write("app/loose.py", "# shortcut: loose, never\n")                       # not committed
        snap, _ = HS.scan(r.path, REPO, self.home, dict(r.env))
        self.assertEqual(snap["sha"], main)
        self.assertEqual((snap["shortcuts"]["count"], snap["shortcuts"]["no_trigger"]), (2, 1))
        self.assertEqual({i["path"] for i in snap["shortcuts"]["items"]}, {"app/cache.py"})
        rc, text = self.cli("health", "show", "--repo", REPO)
        self.assertEqual(rc, 0, text)
        self.assertIn("## 지름길(`shortcut:` 주석) 2개 — 다시 볼 조건 없음 1개\n\n"
                      "- `app/cache.py:3` one user only — **조건 없음**\n"
                      "- `app/cache.py:2` no eviction — 다시 볼 때: a second process\n", text)

    def test_show_trend_and_refusals(self):
        rc, text = self.cli("health", "show", "--repo", REPO)
        self.assertEqual(rc, 4)
        self.assertIn("refused: no health snapshot", text)
        self.assertEqual(self.cli("health", "scan", "--repo", REPO, "--git", os.path.join(self.tmp, "nope"))[0], 4)
        self.cli("health", "scan", "--repo", REPO, "--git", self.repo.path)
        rc, text = self.cli("health", "show", "--repo", REPO, "--top", "1")
        self.assertEqual(rc, 0)
        self.assertIn("| 1 | `app/core.py` |", text)
        self.assertNotIn("| 2 | `", text)
        self.assertEqual(self.cli("health", "show", "--repo", REPO, "--top", "0")[0], 4)
        rc, text = self.cli("health", "show", "--repo", REPO, "--sha", self.main, "--json")
        self.assertEqual(json.loads(text)["sha"], self.main)
        rc, text = self.cli("health", "trend", "--repo", REPO)
        self.assertEqual(rc, 0)
        self.assertIn("기준 없음", text)

    def test_signals_review_items(self):
        rep = {"signals": [{"kind": "review-item", "path": "app/core.py"},
                           {"kind": "review-item", "path": "app/core.py", "llm_kind": {"status": "ok", "kind": "praise"}},
                           {"kind": "review-item", "path": "app/core.py", "llm_kind": {"status": "ok", "kind": "design"}},
                           {"kind": "review-item"}, {"kind": "stop", "path": "app/util.py"}]}
        self.assertEqual(HS.review_counts(rep), {"app/core.py": 2})
        inside = self.repo.write("signals.json", json.dumps(rep))
        rc, text = self.cli("health", "scan", "--repo", REPO, "--git", self.repo.path, "--signals", inside)
        self.assertEqual(rc, 4)
        self.assertIn("inside the measured repository", text)
        outside = os.path.join(self.tmp, "signals.json")
        with open(outside, "w", encoding="utf-8") as f:
            json.dump(rep, f)
        os.unlink(inside)
        snap, _ = HS.scan(self.repo.path, REPO, self.home, dict(self.repo.env), signals=outside)
        self.assertEqual({f["path"]: f["review_items"] for f in snap["files"]}["app/core.py"], 2)


def irow(sha, date, stamp="T00:00:00Z", **totals):
    t = {m: 0 for m in health.TREND_METRICS}
    t.update(totals)
    return {"format": 1, "sha": sha, "date": date, "scanned_at": date + stamp, "ref": "main", "totals": t}


class Retention(unittest.TestCase):
    def test_recent_and_monthly(self):
        rule = health.load_rule()
        rule["retention"] = {"recent": 2, "monthly": 1}
        rows = [irow(f"{i:040x}", d) for i, d in enumerate(
            ["2026-09-03", "2026-09-20", "2026-10-05", "2026-11-01", "2026-11-15", "2026-12-01"])]
        keep = HS.keep_set(rows, rule)
        self.assertEqual(keep, {rows[5]["sha"], rows[4]["sha"], rows[2]["sha"], rows[1]["sha"]})

    def test_save_prunes_files_and_keeps_every_index_line(self):
        tmp = tempfile.mkdtemp()
        try:
            rule = health.load_rule()
            rule["retention"] = {"recent": 1, "monthly": 0}
            with open(os.path.join(HERE, "fixtures", "contracts", "health-snapshot.example.json"), encoding="utf-8") as f:
                base = json.load(f)
            for i, day in enumerate(("2026-11-01", "2026-12-01")):
                snap = dict(base, sha=f"{i + 1:040x}", date=day)
                HS.save(tmp, REPO, snap, rule)
            d = HS.store_dir(tmp, REPO)
            self.assertEqual(sorted(os.listdir(d)), sorted([f"{2:040x}.json", HS.INDEX]))
            self.assertEqual(len(HS.index_rows(tmp, REPO)), 2)
            self.assertEqual(HS.latest(tmp, REPO)["sha"], f"{2:040x}")
        finally:
            shutil.rmtree(tmp, True)


class TrendCli(unittest.TestCase):
    def test_trend_over_the_index(self):
        tmp = tempfile.mkdtemp()
        try:
            d = HS.store_dir(tmp, REPO)
            os.makedirs(d)
            with open(os.path.join(d, HS.INDEX), "w", encoding="utf-8") as f:
                for r in (irow("a" * 40, "2026-10-01", import_cycles=1), irow("b" * 40, "2026-12-09", import_cycles=3)):
                    f.write(json.dumps(r) + "\n")
                f.write("{broken\n")
            out = io.StringIO()
            rc = cli.main(["health", "trend", "--repo", REPO, "--home", tmp], environ={}, out=out)
            self.assertEqual(rc, 0)
            self.assertIn("나빠짐: import 순환", out.getvalue())
            out = io.StringIO()
            cli.main(["health", "trend", "--repo", REPO, "--home", tmp, "--json"], environ={}, out=out)
            self.assertEqual([w["metric"] for w in json.loads(out.getvalue())["worse"]], ["import_cycles"])
            got = health.trend(HS.index_rows(tmp, REPO), health.load_rule())
            self.assertEqual(HS.trend_line(got), "code health: worse import_cycles")
        finally:
            shutil.rmtree(tmp, True)


class FakeGh:
    repo = REPO

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def call(self, *args, input=None, timeout=None):
        self.calls.append(args)
        key = "pr" if args[0] == "pr" else args[args.index("--label") + 1]
        got = self.answers[key]
        if isinstance(got, Exception):
            raise got
        return json.dumps(got)


class CandidatesCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        with open(os.path.join(HERE, "fixtures", "contracts", "health-snapshot.example.json"), encoding="utf-8") as f:
            snap = json.load(f)
        snap["scanned_at"] = "2026-12-08T00:00:00Z"
        HS.save(self.tmp, REPO, snap, health.load_rule())
        rec = os.path.join(self.tmp, "records", "acme", "app")
        for n, day in ((40, "2026-12-01"), (41, "2026-12-03")):
            os.makedirs(os.path.join(rec, str(n)))
            with open(os.path.join(rec, str(n), "state.json"), "w", encoding="utf-8") as f:
                json.dump({"created_at": day + "T00:00:00Z"}, f)

    def tearDown(self):
        shutil.rmtree(self.tmp, True)

    def cli(self, *argv, make_gh=None):
        from gxengine import healthscan
        args = cli.build_parser().parse_args(["health", "candidates", "--repo", REPO, "--home", self.tmp,
                                              "--today", "2026-12-09", *argv])
        out = io.StringIO()
        return healthscan.run_cli(args, {}, out, make_gh=make_gh), out.getvalue()

    def test_no_state_shows_the_list_and_allows_nothing(self):
        rc, text = self.cli()
        self.assertEqual(rc, 0)
        self.assertIn("지금 만들 수 있는 수: **0** — 막힘: 상한 상태 모름", text)
        self.assertIn("`lib/a.dart` | safety-net", text)

    def test_state_file(self):
        st = os.path.join(self.tmp, "state.json")
        with open(st, "w", encoding="utf-8") as f:
            json.dump({"health_issues": [], "proposals_open": 0, "held_paths": [], "started": [], "next_paths": []}, f)
        rc, text = self.cli("--state", st, "--json")
        rep = json.loads(text)
        self.assertEqual((rep["allowed"], rep["blocked_by"]), (1, []))
        rc, text = self.cli("--state", st, "--backpressure", "--json")
        self.assertEqual(json.loads(text)["blocked_by"], ["backpressure"])
        with open(st, "w", encoding="utf-8") as f:
            json.dump({"bogus": 1}, f)
        self.assertEqual(self.cli("--state", st)[0], 4)

    def test_github_state(self):
        gh = FakeGh({"guild:health": [
            {"number": 41, "state": "OPEN", "stateReason": None, "createdAt": "2026-12-02T00:00:00Z", "closedAt": None,
             "body": "<!-- guild:health path=lib/b.dart -->\nbody"},
            {"number": 30, "state": "CLOSED", "stateReason": "NOT_PLANNED", "createdAt": "2026-10-01T00:00:00Z",
             "closedAt": "2026-10-20T00:00:00Z", "body": "<!-- guild:health path=other/q.dart -->"}],
            "guild:proposal": [{"number": 50}],
            "pr": [{"number": 7, "files": [{"path": "lib/a.dart"}]}]})
        rc, text = self.cli("--github", "--records", os.path.join(self.tmp, "records"), "--json",
                            make_gh=lambda r: gh)
        rep = json.loads(text)
        self.assertEqual(rep["used"], {"open": 1, "per_30_days": 1, "share": 1, "started_counted": 2,
                                       "shared_open": 2})
        self.assertEqual({e["path"]: e["why"] for e in rep["excluded"]}, {"lib/a.dart": "held",
                                                                          "lib/b.dart": "open-issue"})
        self.assertEqual(len(gh.calls), 3)
        self.assertTrue(all(c[0] in ("issue", "pr") and c[1] == "list" for c in gh.calls))   # read only

    def test_github_unanswered_is_no_state(self):
        gh = FakeGh({"guild:health": OSError("down"), "guild:proposal": [], "pr": []})
        rc, text = self.cli("--github", "--json", make_gh=lambda r: gh)
        rep = json.loads(text)
        self.assertEqual((rep["blocked_by"], rep["problems"]), (["no-state"], ["health issues: OSError"]))

    def test_no_snapshot(self):
        shutil.rmtree(os.path.join(self.tmp, "health"))
        rc, text = self.cli()
        self.assertEqual(rc, 4)


class ProposeCli(unittest.TestCase):
    """1.4.0 H1-9: `health propose` — features.health-propose of the default line (off, or without health-facts:
    refused; the working folder's settings never count), the drafts of what the caps allow (--dry-run: nothing
    created, gh read only), the device's place (issue_device — 1.4.0 merge 2: evolve issues' health row; its own tests
    are test_health_device) and --dry-run."""

    ON = {"features": {"health-facts": True, "health-propose": True}}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        with open(os.path.join(HERE, "fixtures", "contracts", "health-snapshot.example.json"), encoding="utf-8") as f:
            snap = json.load(f)
        snap["scanned_at"] = "2026-12-08T00:00:00Z"
        HS.save(self.tmp, REPO, snap, health.load_rule())
        self.repo = GitRepo.create(self.tmp, name="app", files={".claude/guild/config.json": json.dumps(self.ON)},
                                   with_remote=False)
        self.state = os.path.join(self.tmp, "state.json")
        with open(self.state, "w", encoding="utf-8") as f:
            json.dump({"health_issues": [], "proposals_open": 0, "held_paths": [], "started": [], "next_paths": []}, f)

    def tearDown(self):
        shutil.rmtree(self.tmp, True)

    def cli(self, *argv, make_gh=None):
        args = cli.build_parser().parse_args(["health", "propose", "--repo", REPO, "--home", self.tmp, "--git",
                                              self.repo.path, "--today", "2026-12-09", *argv])
        out = io.StringIO()
        return HS.run_cli(args, dict(self.repo.env), out, make_gh=make_gh), out.getvalue()

    def settings(self, raw, commit=True):
        self.repo.write(".claude/guild/config.json", json.dumps(raw))
        if commit:
            self.repo.commit("settings")

    def test_off_is_refused(self):
        self.settings({"features": {}})
        rc, text = self.cli("--state", self.state)
        self.assertEqual(rc, 4)
        self.assertIn("refused: switched off — health-propose are switched off", text)
        self.settings({"features": {"health-propose": True}})
        rc, text = self.cli("--state", self.state)
        self.assertEqual(rc, 4)
        self.assertIn("health-propose has no effect without health-facts", text)

    def test_dry_run_is_the_preview_before_the_switch(self):
        """1.5.0 (M2m-D1's kind): --dry-run writes nothing, so it runs with the switch off — the report's `switch` and
        one 「스위치 꺼짐」 line say so; without --dry-run it is refused (above)."""
        self.settings({"features": {}})
        before = self.repo.status()
        rc, text = self.cli("--state", self.state, "--json", "--dry-run")
        self.assertEqual(rc, 0, text)
        rep = json.loads(text)
        self.assertEqual(rep["switch"]["on"], False)
        self.assertIn("health-propose are switched off", rep["switch"]["why"])
        self.assertTrue(rep["dry_run"])
        self.assertTrue(all(c["status"] == "dry-run" for c in rep["created"]))
        self.assertEqual(self.repo.status(), before)
        rc, text = self.cli("--state", self.state, "--dry-run")
        self.assertEqual(rc, 0, text)
        self.assertIn("스위치 꺼짐 — health-propose are switched off", text)

    def test_the_working_folder_never_counts(self):
        self.settings({"features": {}})
        self.settings(self.ON, commit=False)
        self.assertEqual(self.cli("--state", self.state)[0], 4)

    def test_dry_run_drafts(self):
        before = self.repo.status()
        rc, text = self.cli("--state", self.state, "--json", "--dry-run")
        self.assertEqual(rc, 0, text)
        rep = json.loads(text)
        self.assertEqual((rep["dry_run"], rep["why_dry"], rep["allowed"]), (True, "--dry-run", 1))
        self.assertEqual(rep["created"], [{"path": "lib/a.dart", "number": None, "status": "dry-run"}])
        d, = rep["drafts"]
        self.assertEqual((d["kind"], d["title"], d["labels"]),
                         ("safety-net", "test(health): safety net for lib/a.dart", ["guild:health", "type:refactor"]))
        self.assertEqual(health.HEALTH_MARK.search(d["body"].split("\n", 1)[0]).group(1), "lib/a.dart")
        self.assertIn("**제품 코드는 바꾸지 않는다**", d["body"])
        self.assertIn("| 가장 긴 함수(줄) | 64 |", d["body"])
        self.assertEqual(self.repo.status(), before)
        rc, text = self.cli("--state", self.state, "--dry-run")
        self.assertIn("**dry-run** (--dry-run) — 만들지 않고 보고만 한다.", text)
        self.assertIn("## test(health): safety net for lib/a.dart", text)

    def test_a_cap_makes_nothing(self):
        rc, text = self.cli("--state", self.state, "--backpressure")
        self.assertEqual(rc, 0)
        self.assertIn("만들 것 없음 — 막힘: 흐름 역압(머지 대기 상한).", text)

    def test_github_state_reads_only(self):
        gh = FakeGh({"guild:health": [], "guild:proposal": [], "pr": []})
        rc, text = self.cli("--github", "--records", os.path.join(self.tmp, "records"), "--json", "--dry-run",
                            make_gh=lambda r: gh)
        self.assertEqual(len(json.loads(text)["drafts"]), 1)
        self.assertTrue(all(c[1] == "list" for c in gh.calls))

    def test_the_device_and_dry_run(self):
        got = []

        def device(repo, drafts, environ, snapshot):
            got.append((repo, [d["path"] for d in drafts]))
            return [{"path": d["path"], "number": 77, "status": "created"} for d in drafts]
        real = HS.issue_device
        HS.issue_device = lambda **kw: device
        try:
            rep = json.loads(self.cli("--state", self.state, "--json")[1])
            self.assertEqual((rep["dry_run"], rep["created"][0]["number"], got), (False, 77, [(REPO, ["lib/a.dart"])]))
            rep = json.loads(self.cli("--state", self.state, "--json", "--dry-run")[1])
            self.assertEqual((rep["dry_run"], rep["why_dry"], len(got)), (True, "--dry-run", 1))
        finally:
            HS.issue_device = real
        self.assertTrue(callable(HS.issue_device()))                              # 1.4.0 merge 2: wired

    def test_a_state_is_required(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cli.build_parser().parse_args(["health", "propose", "--repo", REPO, "--git", self.repo.path])


class IssueDraft(unittest.TestCase):
    def test_refactor_title_goal_and_cut(self):
        row = {"path": "lib/" + "x" * 130 + ".dart", "kind": "refactor", "score": 2.0, "rank_score": 2.5,
               "next_overlap": True, "targets": ["가장 긴 함수 90줄 → 50줄 미만", "import 순환 풀기"],
               "facts": {"lines": 300, "function_len_max": 90, "max_depth": 6, "deep_lines": 10, "dup_lines": 4,
                         "changes": 7, "fixes": 3, "review_items": 1, "tested": "tested", "fan_in": None,
                         "cycle": True}}
        d = health.issue_draft(row, {"sha": "a" * 40, "date": "2026-12-09"})
        self.assertEqual(len(d["title"]), health.TITLE_MAX)
        self.assertTrue(d["title"].startswith("refactor(health): lib/xxx") and d["title"].endswith("…"))
        self.assertIn("목표 숫자: 가장 긴 함수 90줄 → 50줄 미만; import 순환 풀기.", d["body"])
        self.assertIn("**동작 불변**", d["body"])
        self.assertIn("| 순위 점수 | 2.5 (다음 이슈와 겹침 가산) |", d["body"])
        self.assertIn("| 이 파일을 import 하는 파일 | 모름 |", d["body"])
        self.assertIn("| import 순환 | 예 |", d["body"])
        rep = {"snapshot": {"sha": "a" * 40, "date": "x"}, "candidates": [row, dict(row, path="b.dart")],
               "allowed": 1}
        self.assertEqual([x["path"] for x in health.drafts(rep)], [row["path"]])
        self.assertEqual(health.drafts(dict(rep, allowed=0)), [])


class Documents(unittest.TestCase):
    """commands/engine/health.md: every command it shows parses, every argument of every action is in it."""

    DOC = os.path.join(os.path.dirname(os.path.dirname(HERE)), "commands", "engine", "health.md")
    FILL = {"OWNER/REPO": "o/n", "REPO_ROOT": "/x", "FILE": "/f"}

    def test_every_documented_call_parses(self):
        with open(self.DOC, encoding="utf-8") as f:
            text = f.read()
        seen = set()
        for line in text.split("\n"):
            m = re.match(r"\s*python3 -I <<SKILL_DIR>>/engine/engine\.py (.+)$", line)
            if m:
                args = cli.build_parser().parse_args([self.FILL.get(a, a) for a in m.group(1).split()])
                if args.command == "health":
                    seen.add(args.action)
        sub = cli.build_parser()._subparsers._group_actions[0].choices["health"]._subparsers._group_actions[0].choices
        self.assertEqual(seen, set(sub))
        for name, parser in sub.items():
            self.assertIn(f"`health {name}`", text)
            for a in parser._actions:
                for o in a.option_strings:
                    if o.startswith("--") and o not in ("--help", "--home", "--today"):     # tests only
                        self.assertIn(o, text, (name, o))


if __name__ == "__main__":
    unittest.main()
