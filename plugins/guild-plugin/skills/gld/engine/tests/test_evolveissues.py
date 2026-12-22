"""1.4.0 G1 GP5: engine.py evolve issues — the proposal issues of an evolve run (design v140/g1-goal-watch-design.md §2.5):
the marker, the labels (a type label only when the repository has it), the caps, the fingerprint duplicates, a declined
proposal until new evidence, the ledger, dry-run with no GitHub call, unattended the same. A fake GitHub in memory."""

import base64
import io
import json
import os
import shutil
import tempfile
import unittest
import urllib.parse

from gxengine import cli, evolveissues as EI, evolvepr, github
from tests.test_evolveproposal import GOALS, example

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_ROOT = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))
REPO, N = "o/r", 3
NOW = "2026-12-09T00:00:00Z"


class World:
    def __init__(self, labels=("type:feature",)):
        self.labels = set(labels)
        self.issues = {}
        self.search = []
        self.calls = []
        self.config = {"features": {"goal-proposals": True}}         # 1.4.0 G1 GP7: the default branch's settings

    def add(self, n, title="t", body="", labels=(), state="open", reason=None, closed_at=None):
        self.issues[n] = {"number": n, "title": title, "body": body, "labels": [{"name": x} for x in labels],
                          "state": state, "state_reason": reason, "closed_at": closed_at}


class FakeGh(github.Gh):
    def __init__(self, world):
        super().__init__(REPO, bin="/usr/bin/true", plugin_root=PLUGIN_ROOT)
        self.w = world

    def call(self, *args, input=None, timeout=None):
        self.w.calls.append(("call",) + args)
        if args[:2] == ("search", "issues"):
            return json.dumps(self.w.search)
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
        if method == "GET" and rest == "contents/.claude/guild/config.json":
            if self.w.config is None:
                raise github.GhError("gh api: rc=1: HTTP 404", (), 1, "HTTP 404 Not Found")
            text = json.dumps(self.w.config).encode("utf-8")
            return {"type": "file", "encoding": "base64", "content": base64.b64encode(text).decode("ascii")}
        if method == "GET" and rest.startswith("issues/"):
            return self.w.issues[int(rest.split("/")[1])]
        if method == "POST" and rest == "issues":
            n = max(list(self.w.issues) + [100]) + 1
            self.w.add(n, fields["title"], fields["body"], fields["labels"])
            return {"number": n, "html_url": f"https://github.com/{REPO}/issues/{n}"}
        raise AssertionError(f"unexpected api {method} {path}")


def proposal(i, **kw):
    p = example("issue")
    p.update(id=f"p{i}", title=f"crash board view number {i}", **kw)
    return p


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = os.path.join(self.tmp, "home")
        self.env = {"GLD_ENGINE_HOME": self.home, "HOME": self.tmp}
        self.w = World()
        self.goals = dict(GOALS)

    def write_run(self, props, n=N, goals=None, signals=None):
        rd = evolvepr.run_dir(self.home, REPO, n)
        os.makedirs(rd, exist_ok=True)
        for name, obj in (("proposals.json", props), ("goals.json", goals or self.goals),
                          ("signals.json", signals)):
            if obj is not None:
                with open(os.path.join(rd, name), "w", encoding="utf-8") as f:
                    json.dump(obj, f, ensure_ascii=False)

    def evolve(self, n=N, dry_run=False, now=NOW):
        return EI.run(REPO, n, self.env, dry_run=dry_run, make_gh=lambda r: FakeGh(self.w), now=now)

    def created(self):
        return [i for i in self.w.issues.values() if i["body"].startswith("<!-- guild:proposal")]


class Create(Base):
    def test_an_issue_with_its_marker_labels_body_and_ledger_line(self):
        sig = {"format": 1, "signals": [{"id": "stop:2132:2026-12-03T06:31:26Z:blocked",
                                         "links": ["/Users/x/.gld/records/o/r/2132/log.jsonl",
                                                   "https://github.com/o/r/issues/2132"]}]}
        sig["signals"][0]["links"] = sig["signals"][0]["links"][1:]
        self.write_run([proposal(1)], signals=sig)
        rep = self.evolve()
        self.assertEqual((rep["made"], [r["action"] for r in rep["rows"]]), (1, ["create"]))
        issue = self.created()[0]
        fp = EI.fingerprint(proposal(1))
        self.assertEqual(issue["body"].split("\n", 1)[0], f"<!-- guild:proposal fp={fp} run=3 -->")
        self.assertEqual([x["name"] for x in issue["labels"]], ["guild:proposal", "type:feature"])
        self.assertIn("guild:proposal", self.w.labels)
        b = issue["body"]
        self.assertIn("> crash reports first (`goal:6a33df0c`, c.md:34)", b)
        self.assertIn("- [ ] 스프린트 후보 목록에서 crashlytics 라벨 이슈가 먼저 나온다", b)
        self.assertIn("[stop:2132:2026-12-03T06:31:26Z:blocked](https://github.com/o/r/issues/2132)", b)
        self.assertIn("- #2143", b)                                         # issue: evidence, a real link
        self.assertIn("라벨을 떼세요", b)
        self.assertNotIn("/Users/", b)
        led = EI.read_ledger(self.home, REPO)
        self.assertEqual([(e["fp"], e["run"], e["state"], e["goals"]) for e in led.values()],
                         [(fp, 3, "open", ["goal:6a33df0c"])])

    def test_no_type_label_the_repository_does_not_have(self):
        self.w.labels = set()
        self.write_run([proposal(1, work_kind="docs")])
        self.evolve()
        self.assertEqual([x["name"] for x in self.created()[0]["labels"]], ["guild:proposal"])

    def test_a_draft_document_and_a_large_size_say_so(self):
        self.goals = dict(GOALS, status="draft")
        self.write_run([proposal(1, size="L")])
        self.evolve()
        b = self.created()[0]["body"]
        self.assertIn("초안 목표 기준", b)
        self.assertIn("나누어야 함 (L)", b)

    def test_a_similar_open_issue_is_named_not_blocked(self):
        self.w.search = [{"number": 7, "title": "crash board view", "state": "OPEN", "authorAssociation": "OWNER"},
                         {"number": 8, "title": "crash board view", "state": "CLOSED", "authorAssociation": "OWNER"}]
        self.write_run([proposal(1)])
        self.assertEqual(self.evolve()["made"], 1)
        self.assertIn("비슷한 이슈: #7\n", self.created()[0]["body"])

    def test_a_proposal_the_check_refuses_is_listed_not_made(self):
        self.write_run([proposal(1, nongoals_checked=["goal:4bff1b88"])])
        rep = self.evolve()
        self.assertEqual(rep["made"], 0)
        self.assertIn("검사 거부 — nongoal", rep["rows"][0]["why"])

    def test_dry_run_makes_no_github_call(self):
        self.write_run([proposal(1), proposal(2)])
        out = io.StringIO()
        rc = cli.main(["evolve", "issues", "--repo", REPO, "--run", str(N), "--dry-run"], environ=self.env, out=out)
        self.assertEqual(rc, 0)
        self.assertEqual(self.w.calls, [])
        self.assertIn("만들 것", out.getvalue())
        self.assertIn("dry-run", out.getvalue())
        self.assertEqual(EI.read_ledger(self.home, REPO), {})

    def test_unattended_is_the_same(self):
        self.env["GLD_UNATTENDED"] = "1"
        self.write_run([proposal(1)])
        self.assertEqual(self.evolve()["made"], 1)

    def test_a_resume_finds_the_issue_it_made(self):
        self.write_run([proposal(1)])
        fp = EI.fingerprint(proposal(1))
        self.w.add(50, body=f"<!-- guild:proposal fp={fp} run=3 -->\nx", labels=["guild:proposal"])
        rep = self.evolve()
        self.assertEqual((rep["rows"][0]["issue"], rep["rows"][0]["created"]), (50, False))
        self.assertEqual(len(self.created()), 1)
        self.assertEqual(list(EI.read_ledger(self.home, REPO)), [50])


class Switch(Base):
    """1.4.0 G1 GP7: the goal row needs features.goal-proposals on the default branch; dry-run does not read it."""

    def test_off_or_no_settings_refuses_and_makes_nothing(self):
        self.write_run([proposal(1)])
        for config in ({"features": {}}, {"features": {"goal-proposals": False}}, None):
            with self.subTest(config=config):
                self.w.config = config
                with self.assertRaises(EI.IssuesError) as e:
                    self.evolve()
                self.assertIn("features.goal-proposals is off", str(e.exception))
                self.assertEqual(self.created(), [])
        out = io.StringIO()
        rc = cli.main(["evolve", "issues", "--repo", REPO, "--run", str(N), "--dry-run"], environ=self.env, out=out)
        self.assertEqual(rc, 0)
        self.assertIn("features.goal-proposals 확인 안 함 (dry-run)", out.getvalue())


def health_row(**kw):
    """1.4.0 merge 1: a guild:health row as H1 adds it — here with a switch this version knows (H1's own is
    health-propose)."""
    row = {"label": "guild:health", "proposal_kind": "issue", "run_max": 1, "per_goal_open_max": None,
           "switch": "goal-proposals", "type_labels": {"refactor": "type:refactor"}}
    row.update(kw)
    return row


def refactor(i, **kw):
    p = example("refactor")
    p.update(id=f"h{i}", title=f"refactor(health): lib/board/view{i}.dart", path=f"lib/board/view{i}.dart", **kw)
    return p


class Health(Base):
    """1.4.0 merge 1 (coordinator decision of 12-09): the device opened for H1 — a refactor issue proposal goes through
    a guild:health row only, marked with its path; the goal row never takes it; the shipped table has no such row."""

    def table(self, **kw):
        t = EI.load_table()
        t["kinds"]["health"] = health_row(**kw)
        return t

    def run_health(self, table=None, dry_run=False):
        return EI.run(REPO, N, self.env, kind="health", dry_run=dry_run, make_gh=lambda r: FakeGh(self.w), now=NOW,
                      table=table or self.table())

    def test_the_goal_row_never_takes_a_refactor(self):
        self.write_run([proposal(1), refactor(1)])
        rep = self.evolve()
        self.assertEqual([r["id"] for r in rep["rows"]], ["p1"])
        self.assertEqual(len(self.created()), 1)
        self.assertEqual(EI.load_table()["kinds"]["health"],                         # 1.4.0 merge 2: H1's row
                         {"label": "guild:health", "proposal_kind": "issue", "run_max": 1, "per_goal_open_max": None,
                          "switch": "health-propose", "type_labels": {"refactor": "type:refactor"}})

    def test_a_refactor_issue_is_marked_with_its_path(self):
        self.w.labels.add("type:refactor")
        self.write_run([proposal(1), refactor(1), refactor(2)])
        rep = self.run_health()
        self.assertEqual([(r["id"], r["action"]) for r in rep["rows"]], [("h1", "create"), ("h2", "skip")])
        self.assertIn("실행당 1건", rep["rows"][1]["why"])
        issue = [i for i in self.w.issues.values() if i["body"].startswith("<!-- guild:health")]
        self.assertEqual(len(issue), 1)
        self.assertEqual(issue[0]["body"].split("\n", 1)[0], "<!-- guild:health path=lib/board/view1.dart -->")
        self.assertEqual([x["name"] for x in issue[0]["labels"]], ["guild:health", "type:refactor"])
        self.assertIn("동작 불변", issue[0]["body"])
        self.assertNotIn("guild:proposal", issue[0]["body"])
        self.assertEqual(self.created(), [], "no guild:proposal issue from the health row")
        led = list(EI.read_ledger(self.home, REPO).values())
        self.assertEqual([(e["kind"], e["path"], e["goals"]) for e in led], [("health", "lib/board/view1.dart", [])])
        again = self.run_health()
        self.assertEqual([r["action"] for r in again["rows"]], ["skip", "create"])     # run_max is per run
        self.assertIn("중복", again["rows"][0]["why"])

    def test_the_total_counts_both_rows(self):
        for k in range(1, 4):
            self.w.add(k, labels=["guild:proposal"])
        self.write_run([refactor(1)])
        rep = self.run_health(self.table(run_max=2))
        self.assertEqual([r["action"] for r in rep["rows"]], ["create"])
        self.write_run([proposal(1)])
        rep = EI.run(REPO, N, self.env, make_gh=lambda r: FakeGh(self.w), now=NOW, table=self.table())
        self.assertIn("합계 4/4", rep["rows"][0]["why"])                            # 3 guild:proposal + 1 guild:health

    def test_the_row_s_switch_off_refuses(self):
        self.write_run([refactor(1)])
        self.w.config = {"features": {}}
        with self.assertRaises(EI.IssuesError) as e:
            self.run_health()
        self.assertIn("features.goal-proposals is off", str(e.exception))
        self.assertEqual(self.w.issues, {})

    def test_the_table_has_its_stale_days(self):
        t = EI.load_table()
        self.assertEqual(t["stale_days"], 30)
        del t["stale_days"]
        path = os.path.join(self.tmp, "issues.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(t, f)
        with self.assertRaises(EI.IssuesError):
            EI.load_table(path)

    def test_a_health_row_names_a_switch_the_engine_knows(self):
        for row in (health_row(switch=None), health_row(switch="no-such-switch")):
            with self.subTest(row=row):
                t = EI.load_table()
                t["kinds"]["health"] = row
                path = os.path.join(self.tmp, "issues.json")
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(t, f)
                with self.assertRaises(EI.IssuesError):
                    EI.load_table(path)

    def test_refresh_reads_only_its_row(self):
        """A goal issue is not read with the guild:health label (it would look adopted), nor the other way."""
        self.w.labels.add("type:refactor")
        self.write_run([proposal(1), refactor(1)])
        self.evolve()
        self.run_health()
        self.run_health()
        self.evolve()
        led = EI.read_ledger(self.home, REPO)
        self.assertEqual(sorted((e["kind"], e["state"]) for e in led.values()), [("goal", "open"), ("health", "open")])

    def test_the_fingerprint_holds_the_path(self):
        a = refactor(1)
        self.assertNotEqual(EI.fingerprint(a), EI.fingerprint(dict(a, path="lib/other.dart")))
        self.assertEqual(EI.fingerprint(proposal(1)), EI.fingerprint(dict(proposal(1), path="ignored")))


class Method(Base):
    """1.4.0 merge 2 H1-10 (decision H-12): the shipped row `method` — an evolve run's p1-unsupported `method`
    proposals as guild:proposal issues for a person (one a run, switch evolve-method); an override `method` proposal
    is never an issue (it is the PR's)."""

    def setUp(self):
        super().setUp()
        self.w.config = {"features": {"evolve-method": True, "repo-contracts": True, "goal-proposals": True}}

    def props(self):
        from tests.test_evolveproposal import example, override_example
        un = example("method-unsupported")
        return [override_example("method"), un, dict(un, id="another", summary="loosen the qa cap for docs",
                                                     unsupported=dict(un["unsupported"], change="loosen"))]

    def test_only_the_unsupported_one_a_run(self):
        self.write_run(self.props())
        sig = {"format": 1, "signals": [{"id": "method:docs:review-design:drop-candidate", "links": []},
                                        {"id": "method:feature:review-tests:add-candidate", "links": []}]}
        self.write_run(self.props(), signals=sig)
        rep = EI.run(REPO, N, self.env, kind="method", make_gh=lambda r: FakeGh(self.w), now=NOW)
        self.assertEqual([(r["id"], r["action"]) for r in rep["rows"]],
                         [("docs-review-design-drop", "create"), ("another", "skip")])
        self.assertIn("실행당 1건", rep["rows"][1]["why"])
        made = [i for i in self.w.issues.values() if i["body"].startswith("<!-- guild:proposal fp=")]
        self.assertEqual(len(made), 1)
        it = made[0]
        self.assertEqual([x["name"] for x in it["labels"]], ["guild:proposal"])
        self.assertTrue(it["title"].startswith("docs 템플릿의 review-design 을 빼자는 제안"))
        self.assertIn("**변경** 단계 빼기 — docs / review-design", it["body"])
        self.assertIn("p1-unsupported", it["body"])
        led = list(EI.read_ledger(self.home, REPO).values())
        self.assertEqual([(e["kind"], e["goals"]) for e in led], [("method", [])])

    def test_the_switch(self):
        self.write_run(self.props())
        self.w.config = {"features": {"goal-proposals": True}}
        with self.assertRaises(EI.IssuesError) as e:
            EI.run(REPO, N, self.env, kind="method", make_gh=lambda r: FakeGh(self.w), now=NOW)
        self.assertIn("features.evolve-method is off", str(e.exception))

    def test_the_goal_row_takes_no_method(self):
        self.write_run(self.props() + [proposal(1)])
        rep = self.evolve()
        self.assertEqual([r["id"] for r in rep["rows"]], ["p1"])


class Caps(Base):
    def test_per_run_and_per_goal(self):
        self.write_run([proposal(1), proposal(2, goals=["goal:11111111"], evidence=["goal:11111111", "issue:3"]),
                        proposal(3, goals=["goal:11111111"], evidence=["goal:11111111", "issue:4"])])
        rep = self.evolve()
        self.assertEqual([r["action"] for r in rep["rows"]], ["create", "create", "skip"])
        self.assertIn("같은 목표의 열린 제안 (goal:11111111)", rep["rows"][2]["why"])

    def test_four_proposals_the_fourth_is_the_check_s(self):
        self.write_run([proposal(i, goals=[g], evidence=[g, "issue:3"])
                        for i, g in enumerate(["goal:6a33df0c", "goal:11111111", "goal:6a33df0c", "goal:11111111"])])
        rep = self.evolve()
        self.assertIn("검사 거부 — issue-cap", rep["rows"][-1]["why"])

    def test_the_open_and_the_total_caps(self):
        for n in range(1, 4):
            self.w.add(n, labels=["guild:proposal"])
        self.write_run([proposal(1), proposal(2, goals=["goal:11111111"], evidence=["goal:11111111", "issue:3"])])
        rep = self.evolve()
        self.assertEqual([r["action"] for r in rep["rows"]], ["create", "skip"])
        self.assertIn("합계 4/4", rep["rows"][1]["why"])
        table = EI.load_table()
        self.assertNotIn("open_max", table["kinds"]["goal"], "1.4.0 merge 1: the total is the one open cap")
        table["total_open_max"] = 9
        for k in range(60, 63):
            self.w.add(k, labels=["guild:proposal"])
        rep = EI.run(REPO, N, self.env, make_gh=lambda r: FakeGh(self.w), now=NOW, table=table)
        self.assertEqual([r["action"] for r in rep["rows"]], ["skip", "create"],
                         "7 open guild:proposal, total cap 9: a row's own 5 no longer stops it")


class Remembered(Base):
    def made(self):
        self.write_run([proposal(1)])
        self.evolve()
        return self.created()[0]["number"]

    def test_the_same_fingerprint_open_or_closed_lately_is_not_made_again(self):
        n = self.made()
        self.write_run([proposal(1)], n=4)
        self.assertIn(f"열려 있음 #{n}", self.evolve(n=4)["rows"][0]["why"])
        self.w.issues[n].update(state="closed", state_reason="completed", closed_at="2026-12-10T00:00:00Z")
        self.write_run([proposal(1)], n=5)
        self.assertIn(f"180일 안에 닫힘 #{n}", self.evolve(n=5, now="2026-12-11T00:00:00Z")["rows"][0]["why"])
        self.write_run([proposal(1)], n=6)
        self.assertEqual(self.evolve(n=6, now="2027-07-01T00:00:00Z")["made"], 1)
        states = [e["state"] for e in EI.read_ledger(self.home, REPO).values()]
        self.assertEqual(states, ["done", "open"])

    def test_declined_until_two_new_evidence_ids(self):
        n = self.made()
        self.w.issues[n].update(state="closed", state_reason="not_planned", closed_at="2026-12-10T00:00:00Z")
        p = proposal(1)
        p["evidence"] = p["evidence"] + ["issue:9"]
        self.write_run([p], n=4)
        rep = self.evolve(n=4, now="2027-12-01T00:00:00Z")
        self.assertIn(f"거절됨 #{n} — 새 근거 1개", rep["rows"][0]["why"])
        p["evidence"].append("doc:docs/roadmap.md")
        self.write_run([p], n=5)
        self.assertEqual(self.evolve(n=5)["made"], 1)

    def test_an_adopted_proposal_no_longer_counts_for_its_goal(self):
        n = self.made()
        self.w.issues[n]["labels"] = []                                   # a person took the label off
        p = proposal(9)
        self.write_run([p], n=4)
        rep = self.evolve(n=4)
        self.assertEqual(rep["made"], 1)
        self.assertEqual(EI.read_ledger(self.home, REPO)[n]["state"], "adopted")


class Outcomes(Base):
    """1.4.0 G1 GP8: evolve outcomes — adoption, declines, duplicates, days to adoption, 30 days unanswered."""

    def test_the_numbers_from_the_ledger_and_github(self):
        self.write_run([proposal(i, goals=[g], evidence=[g, "issue:3"])
                        for i, g in ((1, "goal:6a33df0c"), (2, "goal:11111111"))])
        table = EI.load_table()
        table["total_open_max"] = 9
        EI.run(REPO, N, self.env, make_gh=lambda r: FakeGh(self.w), now="2026-12-01T00:00:00Z", table=table)
        a, b = sorted(i["number"] for i in self.created())
        self.w.issues[a]["labels"] = []                                    # adopted
        self.w.issues[b].update(state="closed", state_reason="not_planned")
        rep = EI.run_outcomes(REPO, self.env, github_read=True, make_gh=lambda r: FakeGh(self.w),
                              now="2026-12-05T00:00:00Z")
        self.assertEqual({k: rep[k] for k in ("made", "open", "adopted", "declined", "adoption", "decline",
                                              "days_to_adopt_median", "stale")},
                         {"made": 2, "open": 0, "adopted": 1, "declined": 1, "adoption": 0.5, "decline": 0.5,
                          "days_to_adopt_median": 4, "stale": []})
        self.w.issues[a].update(state="closed", state_reason="duplicate")
        calls = len(self.w.calls)
        rep = EI.run_outcomes(REPO, self.env, now="2027-01-10T00:00:00Z")      # the ledger alone: no call
        self.assertEqual((len(self.w.calls), rep["adopted"], rep["github"]), (calls, 1, False))

    def test_thirty_days_unanswered_and_the_cli(self):
        self.write_run([proposal(1)])
        self.evolve(now="2026-12-01T00:00:00Z")
        n = self.created()[0]["number"]
        out = io.StringIO()
        self.assertEqual(cli.main(["evolve", "outcomes", "--repo", REPO, "--json"], environ=self.env, out=out), 0)
        rep = json.loads(out.getvalue())
        self.assertEqual((rep["kind"], rep["made"], rep["open"]), ("evolve-outcomes", 1, 1))
        got = EI.outcomes(EI.read_ledger(self.home, REPO), "goal", EI.datetime.date(2027, 1, 1))
        self.assertEqual((got["stale"], got["stale_days"]), ([n], EI.load_table()["stale_days"]))
        self.assertIn(f"30일+ 미응답: #{n}", EI.outcomes_text(dict(got, repo=REPO, row="goal", github=False)))
        got = EI.outcomes(EI.read_ledger(self.home, REPO), "goal", EI.datetime.date(2027, 1, 1), stale_days=60)
        self.assertEqual(got["stale"], [], "1.5.6 E14: the table's number, not a constant")
        self.assertFalse(hasattr(EI, "STALE_DAYS"))

    def test_a_duplicate_close_counts_as_recently_closed(self):
        self.write_run([proposal(1)])
        self.evolve()
        n = self.created()[0]["number"]
        self.w.issues[n].update(state="closed", state_reason="duplicate", closed_at="2026-12-10T00:00:00Z")
        self.write_run([proposal(1)], n=4)
        self.assertIn(f"닫힘 #{n}", self.evolve(n=4, now="2026-12-11T00:00:00Z")["rows"][0]["why"])


class Shape(unittest.TestCase):
    def test_the_fingerprint(self):
        a = proposal(1)
        self.assertEqual(EI.fingerprint(a), EI.fingerprint(dict(a, title="Number 1 view board crash", id="x",
                                                                 summary="other")))
        self.assertNotEqual(EI.fingerprint(a), EI.fingerprint(dict(a, work_kind="bug")))
        self.assertNotEqual(EI.fingerprint(a), EI.fingerprint(dict(a, goals=["goal:11111111"])))
        self.assertRegex(EI.fingerprint(a), r"^[0-9a-f]{12}$")

    def test_the_table_s_label_is_the_engine_s(self):
        t = EI.load_table()
        self.assertEqual(t["kinds"]["goal"]["label"], github.PROPOSAL_LABEL)
        self.assertEqual((t["kinds"]["goal"]["run_max"], t["kinds"]["goal"]["per_goal_open_max"], t["total_open_max"],
                          t["closed_days"], t["declined_new_evidence"]), (3, 1, 4, 180, 2))
        self.assertNotIn("open_max", t["kinds"]["goal"])

    def test_no_run_folder_is_refused(self):
        out = io.StringIO()
        rc = cli.main(["evolve", "issues", "--repo", REPO, "--run", "9", "--dry-run"],
                      environ={"GLD_ENGINE_HOME": tempfile.mkdtemp()}, out=out)
        self.assertEqual(rc, 4)


class Document(unittest.TestCase):
    def test_the_call_parses_and_every_option_and_cap_is_named(self):
        import re
        with open(os.path.join(os.path.dirname(ENGINE), "commands", "engine", "evolve.md"), encoding="utf-8") as f:
            text = f.read()
        calls = re.findall(r"^python3 -I <<SKILL_DIR>>/engine/engine\.py (evolve issues .+)$", text, re.M)
        self.assertEqual(len(calls), 1)
        args = cli.build_parser().parse_args([{"OWNER/REPO": REPO, "N": "3"}.get(a, a) for a in calls[0].split()])
        self.assertEqual((args.command, args.action, args.run), ("evolve", "issues", 3))
        sub = cli.build_parser()._subparsers._group_actions[0].choices["evolve"]._subparsers._group_actions[0]
        for a in sub.choices["issues"]._actions:
            for o in a.option_strings:
                if o.startswith("--") and o != "--help":
                    self.assertIn(o, text)
        for word in ("guild:proposal fp=", "proposals.jsonl", "≤ 3", "≤ 1", "≤ 4", "180 days", "not planned"):
            self.assertIn(word, text)


if __name__ == "__main__":
    unittest.main()
