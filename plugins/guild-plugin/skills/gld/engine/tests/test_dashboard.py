"""1.3.0 D1: the dashboard pages (gxengine/dashboard.py) drawn from the golden feed outputs (tests/golden/feed/) against
tests/golden/dashboard/ — line breaks and runs of spaces normalised. GLD_FEED_GOLDEN_UPDATE=1 writes them instead."""

import io
import json
import os
import re
import tempfile
import unittest

from gxengine import cli, dashboard as D, feed
from tests import feed_world as W

HERE = os.path.dirname(os.path.abspath(__file__))
FEED = os.path.join(HERE, "golden", "feed")
GOLDEN = os.path.join(HERE, "golden", "dashboard")
UPDATE = os.environ.get("GLD_FEED_GOLDEN_UPDATE") == "1"


def golden_feed(name):
    with open(os.path.join(FEED, name), encoding="utf-8") as f:
        return json.load(f)


def pages():
    issues = {(W.REPO, n): golden_feed(f"issue-{n}.json") for n in (1, 2, 3, 4, 5)}
    reviews = {(W.REPO, n): golden_feed(f"review-{n}.json") for n in (2, 4)}
    return D.render(golden_feed("snapshot.json"), issues, reviews, {(W.REPO, 9): golden_feed("sprint-9.json")}, offset=0)


def norm(text):
    return re.sub(r"[ \t]+", " ", re.sub(r"\s*\n\s*", "\n", text)).strip() + "\n"


class Golden(unittest.TestCase):
    maxDiff = None

    def test_pages_from_the_golden_feed(self):
        got = pages()
        self.assertEqual(sorted(got), sorted([
            "index.html", "active.html", "engine.html", "sprints.html", "acme/app/1.html", "acme/app/2.html",
            "acme/app/3.html", "acme/app/4.html", "acme/app/5.html", "acme/app/2-review.html",
            "acme/app/4-review.html", "acme/app/sprint-9.html"]))
        for rel, html in sorted(got.items()):
            path = os.path.join(GOLDEN, rel.replace("/", "__"))
            with self.subTest(page=rel):
                if UPDATE:
                    os.makedirs(GOLDEN, exist_ok=True)
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(norm(html))
                    continue
                with open(path, encoding="utf-8") as f:
                    self.assertEqual(norm(html), f.read())


def flow_pages():
    """1.4.0 F1-9: the contract example's snapshot (one flow waiting for a merge) with a fixed recent-items and
    checkpoints list — what Builder reads with feed.flow_extra."""
    with open(os.path.join(HERE, "fixtures", "contracts", "feed-v1-snapshot.example.json"), encoding="utf-8") as f:
        snap = json.load(f)
    extras = {"acme/app": {"items": [
        {"issue": 11, "run": 2, "action": "dev", "outcome": "done", "block": None, "stop_reason": None, "pr": 911,
         "cost_usd": 6.2, "ended": "2026-12-09T02:00:00Z"},
        {"issue": 15, "run": 2, "action": "dev", "outcome": "stopped", "block": None, "stop_reason": "plan-gate",
         "pr": None, "cost_usd": 1.1, "ended": "2026-12-09T02:40:00Z"}],
        "checkpoints": [{"segment": 1, "closed_at": "2026-12-08T20:00:00Z", "counts": {"done": 5}, "cost_usd": 31.5,
                         "evolve_due": True}]}}
    return D.render(snap, offset=0, flow_extras=extras)


class FlowPage(unittest.TestCase):
    """1.4.0 F1-9 (§6): flow.html — the state line, the three caps, the queue, recent items, checkpoints, waits."""
    maxDiff = None

    def test_flow_page_golden(self):
        got = flow_pages()
        self.assertIn("flow.html", got)
        path = os.path.join(GOLDEN, "flow.html")
        if UPDATE:
            with open(path, "w", encoding="utf-8") as f:
                f.write(norm(got["flow.html"]))
        with open(path, encoding="utf-8") as f:
            self.assertEqual(norm(got["flow.html"]), f.read())
        self.assertIn('<h2>흐름 <a href="flow.html">(자세히)</a></h2>', got["index.html"])

    def test_the_caps_the_engine_changed(self):
        """1.5.0 item 1: 「자동」 beside the gauge of an adjusted cap and the table; taken back → the table only."""
        html = flow_pages()["flow.html"]
        self.assertIn('<span class="k">머지 대기 PR · 자동</span>', html)
        self.assertIn('<span class="k">사람 답 대기</span>', html)
        self.assertIn("<h3>엔진이 바꾼 상한</h3>", html)
        flow = {"adjustments": [{"knob": "max_open_prs", "state": "reverted"}]}
        self.assertEqual(D._auto(flow, "max_open_prs"), "")
        self.assertEqual(set(D.ADJUST_WORDS), {"applied", "kept", "inconclusive", "reverted", "pinned", "suggested"})

    def test_no_flow_no_page(self):
        self.assertNotIn("flow.html", pages())
        self.assertNotIn("flow.html", pages()["index.html"])

    def test_nothing_loads_or_runs(self):
        html = flow_pages()["flow.html"]
        self.assertNotIn("<script", html.lower())
        self.assertNotRegex(html, r"(?i)\s(src|srcset|action)=")


class MinorThree(unittest.TestCase):
    """1.5.0: the evidence row's outcome, the person's run and the digest's human runs."""

    def review(self, outcome, exit_code):
        doc = golden_feed("review-4.json")
        doc["data"]["evidence"][0].update(outcome=outcome, exit_code=exit_code)
        return D.review(doc, 0)

    def test_a_run_without_a_verdict_is_no_failure(self):
        for outcome, exit_code, want in (
                ("evidence-env-failed", 1, '<span class="st st-env">1 · evidence-env-failed</span>'),
                ("evidence-not-collected", 1, '<span class="st st-env">1 · evidence-not-collected</span>'),
                ("repro-not-red", 1, '<span class="st st-fail">1 · repro-not-red</span>'),
                ("run-dirty-tree", 0, '<span class="st st-fail">0 · run-dirty-tree</span>'),
                ("green", 0, '<span class="st st-pass">0</span>'), ("red", 2, '<span class="st st-fail">2</span>'),
                ("timed-out", None, '<span class="st st-fail">—</span>'),
                ("evidence-env-failed", None, '<span class="st st-env">— · evidence-env-failed</span>'),
                (None, 0, '<span class="st st-pass">0</span>'), (None, 3, '<span class="st st-fail">3</span>'),
                (None, None, '<span class="st st-no-facts">—</span>')):
            with self.subTest(outcome=outcome, exit_code=exit_code):
                self.assertIn(f"<td>{want}</td>", self.review(outcome, exit_code))

    def test_no_value_is_no_failure(self):
        """1.5.6 E4 kind: a value the records do not have (no exit code, no done-gate answer) is never a red mark."""
        for answer, want in (("approve", '<span class="st st-pass">approve</span>'),
                             ("rerun", '<span class="st st-fail">rerun</span>'),
                             (None, '<span class="st st-no-facts">—</span>')):
            with self.subTest(answer=answer):
                doc = golden_feed("review-4.json")
                doc["data"]["done_gate"]["answer"] = answer
                html = D.review(doc, 0)
                self.assertIn(f"<h2>완료 관문</h2><p>{want} ", html)
                self.assertNotIn(">None<", html)

    def test_a_person_s_run_has_a_badge(self):
        doc = golden_feed("issue-4.json")
        badge = '<span class="st st-human">사람 실행</span>'
        self.assertNotIn(badge, D.issue(doc, 0))
        next(s for s in doc["data"]["steps"] if s["id"] == "test")["latest"]["run"]["source"] = "human"
        self.assertEqual(D.issue(doc, 0).count(badge), 1)

    def test_the_digest_has_the_human_runs(self):
        snap = golden_feed("snapshot.json")
        snap["data"]["engine"]["digest"][W.REPO]["issues"]["human_runs"] = 37
        html = D.engine(snap, 0)
        self.assertIn('<th class="num">사람 실행</th>', html)
        self.assertIn('<td class="num">37</td>', html)


class MinorFieldsDrawn(unittest.TestCase):
    """1.5.6 E5 kind: every field a feed minor added is drawn — flows[].maintenance (minor 3 item 2), disclosure.comments
    and human_runs (minor 3), issue.overrides (minor 2); none of them, the page as before."""

    def test_the_maintenance_share(self):
        html = flow_pages()["flow.html"]
        self.assertIn('<span class="k">유지보수 몫</span> <span class="st st-pass">1 / 2</span>', html)
        self.assertIn('보안 열린 이슈 0 · 의존성 묶음 <a href="https://github.com/acme/app/issues/140">#140</a>', html)
        with open(os.path.join(HERE, "fixtures", "contracts", "feed-v1-snapshot.example.json"), encoding="utf-8") as f:
            snap = json.load(f)
        f0 = snap["data"]["flows"][0]
        f0["maintenance"] = {"share_used": 2, "share_max": 2, "security_open": None, "deps_issue": None}
        f0["adjustments"] = [{"id": 1, "knob": "maintenance_share", "from": 1, "to": 2, "state": "kept",
                              "at": "2026-12-08T20:00:00Z"}]
        html = D.flow(snap, {}, 0)
        self.assertIn('<span class="k">유지보수 몫 · 자동</span> <span class="st st-fail">2 / 2</span>', html)
        self.assertIn("보안 열린 이슈·의존성 묶음 기록 없음", html)
        f0["maintenance"] = None
        self.assertNotIn("<h3>유지보수</h3>", D.flow(snap, {}, 0))

    def test_the_comments_the_branch_adds(self):
        doc = golden_feed("review-4.json")
        self.assertNotIn("더한 주석", D.review(doc, 0))
        part = {"tracking_strong": 1, "tracking_weak": 0, "commented_out": 2, "suppressions": 3,
                "suppressions_without_reason": 1, "todo": 4, "todo_unlinked": 4}
        doc["data"]["disclosure"]["comments"] = {"status": "ok", "prod": part, "test": dict(part, todo=0, todo_unlinked=0)}
        html = D.review(doc, 0)
        self.assertIn("<h3>더한 주석</h3>", html)
        self.assertIn('<tr><td>주석 처리한 코드</td><td class="num">2</td><td class="num">2</td></tr>', html)
        self.assertIn('<tr><td>링크 없는 TODO</td><td class="num">4</td><td class="num">0</td></tr>', html)
        doc["data"]["disclosure"]["comments"] = {"status": "failed", "prod": None, "test": None}
        self.assertIn('더한 주석: <span class="muted">세지 못함 (failed)</span>', D.review(doc, 0))

    def test_the_contract_overrides_and_the_person_s_runs(self):
        doc = golden_feed("issue-4.json")
        before = D.issue(doc, 0)
        self.assertNotIn("저장소 계약 덮어쓰기", before)
        self.assertNotIn("사람이 돌린 증거 실행", before)
        doc["data"]["overrides"] = {"manifest_blob": "0123456789abcdef", "applied": ["C1", "C2"], "stale": ["C3"],
                                    "skipped": [{"id": "C4", "reason": "<path>"}]}
        doc["data"]["human_runs"] = 2
        html = D.issue(doc, 0)
        self.assertIn("저장소 계약 덮어쓰기: 적용 C1, C2 · 낡음 C3 · 건너뜀 C4 (&lt;path&gt;)"
                      ' <span class="muted">@ 0123456789ab</span>', html)
        self.assertIn('<span class="st st-human">사람 실행</span> 사람이 돌린 증거 실행 2번', html)
        doc["data"]["overrides"] = {"manifest_blob": None, "applied": [], "stale": [], "skipped": []}
        self.assertIn("저장소 계약 덮어쓰기: 적용 없음</p>", D.issue(doc, 0))


class Safety(unittest.TestCase):
    def test_nothing_loads_or_runs(self):
        for rel, html in pages().items():
            with self.subTest(page=rel):
                self.assertIn(f'<meta http-equiv="Content-Security-Policy" content="{D.CSP}">', html)
                self.assertNotIn("<script", html.lower())
                self.assertNotRegex(html, r"(?i)<(img|link|iframe|object|embed|form|base)\b")
                self.assertNotRegex(html, r"(?i)\s(src|srcset|action)=")
                for m in re.finditer(r"https?://", html):
                    before = html[:m.start()]
                    self.assertGreater(before.rfind("<a "), before.rfind("</a>"), (rel, html[m.start() - 40:m.end() + 20]))

    def test_a_note_with_markup_is_escaped(self):
        html = pages()["acme/app/2.html"]
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)

    def test_only_the_live_pages_refresh(self):
        got = pages()
        refresh = f'<meta http-equiv="refresh" content="{D.REFRESH_S}">'
        for rel in ("index.html", "active.html", "acme/app/1.html"):
            self.assertIn(refresh, got[rel], rel)
        for rel in ("engine.html", "sprints.html", "acme/app/2.html", "acme/app/4.html", "acme/app/4-review.html",
                    "acme/app/sprint-9.html"):
            self.assertNotIn(refresh, got[rel], rel)

    def test_a_link_only_for_http_urls(self):
        self.assertEqual(D.link("javascript:alert(1)", "x"), "x")
        self.assertEqual(D.text('see https://e.x/a?b="c" <b>'),
                         'see <a href="https://e.x/a?b=">https://e.x/a?b=</a>&quot;c&quot; &lt;b&gt;')


class Build(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.home = os.path.join(os.path.realpath(self.root), "gld")
        W.build(self.home)

    def run_cli(self, *argv):
        out = io.StringIO()
        rc = cli.main(["dashboard", *argv], environ=W.env(self.home), out=out)
        return rc, out.getvalue()

    def test_build_writes_the_pages_private(self):
        rc, out = self.run_cli("build", "--now", W.NOW)
        self.assertEqual(rc, 0, out)
        folder = os.path.join(self.home, "dashboard")
        self.assertEqual(out, f"dashboard: {folder}/index.html (16 files written)\n")
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        for d, _, fs in os.walk(folder):
            for f in fs:
                self.assertEqual(os.stat(os.path.join(d, f)).st_mode & 0o777, 0o600, f)
        with open(os.path.join(folder, "feed.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["kind"], "snapshot")
        self.assertEqual(sorted(os.listdir(os.path.join(folder, "acme", "app"))), sorted(
            [f"{n}.html" for n in (1, 2, 3, 4, 5)] + [f"{n}-review.html" for n in (1, 2, 3, 4, 5)] + ["sprint-9.html"]))

    def test_path(self):
        folder = os.path.join(self.home, "dashboard")
        self.assertEqual(self.run_cli("path"), (0, f"dashboard: {folder}/index.html (not built yet — engine.py "
                                                  "dashboard build)\nwatcher: not running\n"))
        self.run_cli("build")
        self.assertEqual(self.run_cli("path"), (0, f"dashboard: {folder}/index.html\nwatcher: not running\n"))

    def test_out_elsewhere_and_never_in_the_records(self):
        other = os.path.join(os.path.realpath(self.root), "elsewhere")
        rc, out = self.run_cli("build", "--out", other, "--repo", W.REPO)
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.exists(os.path.join(other, "index.html")))
        rc, out = self.run_cli("build", "--out", os.path.join(self.home, "records", "x"))
        self.assertEqual(rc, feed.EXIT_REFUSED, out)
        self.assertFalse(os.path.exists(os.path.join(self.home, "records", "x")))

    def test_a_second_build_of_the_same_builder_writes_nothing(self):
        b = D.Builder(self.home, D.default_out(self.home), W.env(self.home), None, None, offset=0)
        _, first = b.build(W.NOW_EPOCH)
        _, again = b.build(W.NOW_EPOCH)
        self.assertEqual(len(first), 16)
        self.assertEqual(sorted(again), [])


class Documents(unittest.TestCase):
    """Every engine call the feed / dashboard documents show parses with exactly those arguments (as VA6 for sprint)."""

    FILES = ("commands/dashboard.md", "commands/engine/dashboard.md", "commands/engine/feed.md")

    def test_every_documented_call_parses(self):
        skill = os.path.dirname(os.path.dirname(HERE))
        seen = set()
        for rel in self.FILES:
            with open(os.path.join(skill, rel), encoding="utf-8") as f:
                for line in f:
                    m = re.match(r"\s*python3 -I <<SKILL_DIR>>/engine/engine\.py (.+)$", line)
                    if m:
                        argv = [{"OWNER/REPO": "o/n", "N": "7", "T": "700"}.get(a, a) for a in m.group(1).split()]
                        with self.subTest(rel=rel, argv=argv):
                            args = cli.build_parser().parse_args(argv)
                            seen.add((args.command, args.action))
        self.assertEqual(seen, {("feed", a) for a in ("snapshot", "issue", "review", "sprint", "watch")}
                         | {("dashboard", a) for a in ("build", "watch", "path")})


if __name__ == "__main__":
    unittest.main()
