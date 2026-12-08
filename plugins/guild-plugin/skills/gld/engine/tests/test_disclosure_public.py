"""1.2.0 D4 — the disclosure shown: work log, PR 「리뷰어가 볼 것」 and the done-gate leader, behind `features.disclosure`.

Golden (tests/fixtures/disclosure/): what the done-gate leader of stage 3 and 4 really gets — the leader-input.json
object and the `-p` instruction (leader.build_input / leader._instruction of the test_leader_stage3 done-gate world;
the temporary folder written as <tmp>, commit SHAs as <sha>). Off (no disclosure fact) it is the golden written before
D4 byte for byte. GLD_UPDATE_SNAPSHOT=1 rewrites the files."""

import json
import os
import re
import subprocess
import unittest
from types import SimpleNamespace
from unittest import mock

import tempfile

from gxengine import complexity, instructions, leader, prbody, replay, replay_variants, schema
from gxengine.policy import allowance as A
from gxengine.policy import disclosure
from tests import s3_world as S
from tests import test_leader_stage3 as L3
from tests import test_prbody as TP
from tests import test_stage4_pr_body as T4
from tests import test_stage4_wiring as W4
from tests.helpers.switches import DEFAULT_ON, pinned

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "disclosure")
SHA = re.compile(r"\b[0-9a-f]{40}\b")
IN_DIR = "<in>"


def load(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


def save_or_load(name, got):
    path = os.path.join(FIX, name)
    if os.environ.get("GLD_UPDATE_SNAPSHOT") == "1":
        os.makedirs(FIX, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(got, f, ensure_ascii=False, indent=1)
            f.write("\n")
    return load(name)


def item(kind, path, status="undeclared", in_attempt=True, **kw):
    return dict({"kind": kind, "path": path, "basis": ["test"], "detail": {}, "status": status,
                 "in_attempt": in_attempt}, **kw)


DECL = [{"kind": "test-modified", "what": "the count test asks for three answers", "why": "AC 2 changed the count",
         "evidence": "AC 2 of analysis.md", "paths": ["test/settings_test.dart"]},
        {"kind": "design-deviation", "what": "the row is a switch, not a list", "why": "the design's list had one entry",
         "evidence": "skeleton.md §2", "paths": []},
        {"kind": "golden-change", "what": "goldens", "why": "the row moved", "evidence": "AC 3",
         "paths": ["test/goldens/gone.png"]}]


def cx(repo="deku-word-app/word_app", **kw):
    """1.2.0 D5: a complexity row — by default large (deep lines 40/100 and nesting 14 over word_app's lines)."""
    s = {"prod_added": 100, "deep_lines": 40, "max_depth": 14, "function_len_max": 22, "dup_lines": 0}
    s.update(kw)
    return complexity.judge(s, repo)


CX = cx()


def report(items=None, declared=DECL, not_found=({"kind": "golden-change", "path": "test/goldens/gone.png"},),
           **over):
    """A disclosure.report record (schemas/disclosure) of a branch: two goldens and a skip undeclared, a test change
    declared, a test deleted undeclared; 1.2.0 D5: a large complexity increase (`complexity=None`: none)."""
    over.setdefault("complexity", CX)
    if over["complexity"] is None:
        del over["complexity"]
    items = items if items is not None else [
        item("test-deleted", "test/old_test.dart", in_attempt=False),
        item("skip-added", "test/quiz_test.dart"),
        item("test-modified", "test/settings_test.dart", status="declared"),
        item("golden-change", "test/goldens/a.png"),
        item("golden-change", "test/goldens/b.png", **{"from": "test/goldens/b_old.png"})]
    counts = {}
    for r in items:
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1
    rep = {"format": 1, "issue": 42, "step": "implement", "attempt": 2, "status": "ok", "base": "a" * 40,
           "head": "b" * 40, "files": 7, "items": items, "truncated": False, "counts": counts,
           "undeclared": sum(1 for r in items if r["status"] == "undeclared"), "declared": list(declared),
           "not_found": list(not_found), "unknown": ["owners"]}
    rep.update(over)
    schema.validate(rep, "disclosure")
    return rep


class Summary(unittest.TestCase):
    """policy.disclosure.summary / covered — what D4 shows of the branch's report."""

    def test_counts_kinds_and_items_undeclared_first(self):
        s = disclosure.summary(report())
        self.assertEqual(s["counts"], {"items": 5, "declared": 1, "undeclared": 4, "not_found": 1})
        self.assertEqual([(k["kind"], k["items"], k["declared"], k["undeclared"]) for k in s["kinds"]],
                         [("test-deleted", 1, 0, 1), ("skip-added", 1, 0, 1), ("test-modified", 1, 1, 0),
                          ("golden-change", 2, 0, 2)])
        self.assertEqual([(i["kind"], i["status"]) for i in s["items"]],
                         [("test-deleted", "undeclared"), ("skip-added", "undeclared"),
                          ("golden-change", "undeclared"), ("golden-change", "undeclared"),
                          ("test-modified", "declared")])
        self.assertEqual(s["items"][3], {"kind": "golden-change", "path": "test/goldens/b.png",
                                         "from": "test/goldens/b_old.png", "status": "undeclared", "in_attempt": True})
        self.assertEqual((s["step"], s["attempt"], s["head"], s["files"], s["truncated"]),
                         ("implement", 2, "b" * 40, 7, False))
        self.assertEqual([d["kind"] for d in s["declared"]], ["test-modified", "design-deviation", "golden-change"])
        self.assertEqual(s["not_found"], [{"kind": "golden-change", "path": "test/goldens/gone.png"}])

    def test_covered_paths(self):
        self.assertEqual(disclosure.covered(disclosure.summary(report())),
                         {"test/old_test.dart", "test/quiz_test.dart", "test/settings_test.dart", "test/goldens/a.png",
                          "test/goldens/b.png", "test/goldens/b_old.png"})
        self.assertEqual(disclosure.covered(disclosure.summary(None)), set())

    def test_cap_and_truncation(self):
        many = [item("golden-change", f"test/goldens/{i:03}.png") for i in range(disclosure.SUMMARY_ITEMS_MAX + 3)]
        s = disclosure.summary(report(items=many, declared=[], not_found=()))
        self.assertEqual(len(s["items"]), disclosure.SUMMARY_ITEMS_MAX)
        self.assertTrue(s["truncated"])
        self.assertEqual(s["counts"]["items"], disclosure.SUMMARY_ITEMS_MAX + 3)

    def test_no_report_and_a_failed_one(self):
        self.assertEqual(disclosure.summary(None, step="implement", attempt=None),
                         {"status": "missing", "step": "implement", "attempt": None, "error": None})
        self.assertEqual(disclosure.summary(None, step="fix", attempt=1, status=disclosure.UNREADABLE,
                                            error="ValueError: x")["status"], "unreadable")
        failed = disclosure.failed(issue=42, step="implement", attempt=1, error=RuntimeError("git"))
        self.assertEqual(disclosure.summary(failed),
                         {"status": "failed", "step": "implement", "attempt": 1, "error": "RuntimeError: git"})

    def test_high_kinds_are_computed_kinds(self):
        self.assertTrue(set(disclosure.HIGH_KINDS) < set(disclosure.KINDS))


def save_or_read_text(name, got):
    path = os.path.join(FIX, name)
    if os.environ.get("GLD_UPDATE_SNAPSHOT") == "1":
        with open(path, "w", encoding="utf-8") as f:
            f.write(got)
    with open(path, encoding="utf-8") as f:
        return f.read()


def bug(stage4=T4.FULL, summ=None, log=False):
    """test_stage4_pr_body's bug scenario (stage 3 with stage4=None) with the disclosure summary `summ`."""
    proc, state, fb, results, cfg, _, analysis, lead = TP.scenario_bug()
    state["deferred_rows"] = [{"row": "R9", "text": "export the list"}]
    state["dismissed"] = [{"step": "review", "attempt": 2, "head": "c" * 40, "at": "2026-11-25T01:00:00Z",
                           "reason": "not this Issue", "findings": ["x is slow"]}]
    fn = prbody.work_log if log else prbody.build
    kw = {"disclosure_summary": summ} if summ is not None else {}
    return fn(proc, state, fb, results, cfg, T4.QA, analysis, leader=lead,
              stage3={"is_private": True, "dry_run": False, "followups": None}, stage4=stage4, **kw)


class PrBody(unittest.TestCase):
    """prbody.build / work_log with the disclosure summary (on) and without (off)."""

    def test_off_is_the_body_of_before(self):
        self.assertEqual(bug(), T4.bug_body(T4.FULL))
        self.assertEqual(bug(log=True), T4.bug_log(T4.FULL))
        self.assertEqual(bug(None), T4.bug_body(None))

    def test_on_goldens(self):
        summ = disclosure.summary(report())
        for name, text in (("bug-stage4-on.body.md", bug(summ=summ)), ("bug-stage4-on.work-log.md", bug(summ=summ, log=True)),
                           ("bug-stage3-on.body.md", bug(None, summ))):
            with self.subTest(name=name):
                self.assertEqual(text, save_or_read_text(name, text))

    def test_the_top_is_five_undeclared_first(self):
        body = bug(summ=disclosure.summary(report()))
        top = T4.top(body)
        self.assertEqual(len([x for x in top if x[:2] in {f"{i}." for i in range(1, 10)}]), prbody.REVIEW_TOP_MAX)
        self.assertTrue(top[0].startswith("1. 신고 없는 예외 (엔진이 변경에서 찾음): 테스트 파일 삭제 1건"), top[0])
        self.assertTrue(top[1].startswith("2. 신고 없는 예외 (엔진이 변경에서 찾음): skip·only 추가 1건"), top[1])
        self.assertTrue(top[2].startswith("3. 신고 없는 예외 (엔진이 변경에서 찾음): 골든(기준 이미지) 변경 2건 — "
                                          "`test/goldens/a.png`, `test/goldens/b.png`"), top[2])
        self.assertTrue(top[-1].startswith("- 그 밖 "), top[-1])

    def test_rank_order_of_the_disclosure_lines(self):
        items = prbody._disclosure_items(disclosure.summary(report(items=[
            item("golden-change", "g.png", status="declared"), item("assertion-decrease", "t.dart", status="declared"),
            item("ci-change", ".github/ci.yml")], complexity=None)))
        self.assertEqual([(d.kind, d.rank) for d in items[:3]],
                         [("disclosure-undeclared", 0), ("disclosure-declared-high", 1), ("disclosure-declared", 4)])
        self.assertIn("— 역할이 밝힌 이유: the row moved", items[2].line)
        self.assertEqual([d.kind for d in items[3:]], ["disclosure-declared", "disclosure-not-found"])
        self.assertIn("설계와 다른 구현 — the row is a switch, not a list — 이유: the design's list had one entry",
                      items[3].line)

    def test_not_computed_line_is_last(self):
        """DC1 (jli #279): a declaration no rule of its kind covers is a line of its own, rank 5 — below every other;
        the counts say so; a summary without one: no line, no count."""
        nc = [{"kind": "config-change", "path": "pnpm-lock.yaml"}, {"kind": "fix-without-repro", "path": None}]
        summ = disclosure.summary(report(items=[item("golden-change", "g.png")], not_found=(), complexity=None,
                                         not_computed=nc))
        items = prbody._disclosure_items(summ)
        self.assertEqual(items[-1].kind, "disclosure-not-computed")
        self.assertEqual(items[-1].rank, max(d.rank for d in items))
        self.assertEqual(items[-1].line, "- 신고됐지만 엔진 규칙 범주 밖인 예외 2건 (엔진이 대조하지 않음) — "
                                         "config-change `pnpm-lock.yaml`, fix-without-repro (이슈 단위)")
        self.assertNotIn("not_found", [d.kind for d in items])
        self.assertTrue(prbody._disclosure_label(summ).endswith(" · 규칙 범주 밖 신고 2"))
        self.assertIn("· 규칙 범주 밖 신고 2 ", "\n".join(prbody._disclosure_section(summ)))
        plain = disclosure.summary(report(items=[item("golden-change", "g.png")], not_found=(), complexity=None))
        self.assertNotIn("disclosure-not-computed", [d.kind for d in prbody._disclosure_items(plain)])
        self.assertNotIn("규칙 범주 밖", prbody._disclosure_label(plain) + "\n".join(prbody._disclosure_section(plain)))

    def test_not_computed_lines_by_reason(self):
        """DC1b: one line per reason — no-rule (jli #279's lockfile) keeps DC1's words, not-found-by-engine (word_app
        #2184's assertion-decrease) says the engine computed it; DC1's entries without a reason read as no-rule. The
        counts and the section's note split the same way."""
        nr = {"kind": "config-change", "path": "pnpm-lock.yaml", "reason": "no-rule"}
        ne = [{"kind": "assertion-decrease", "path": p, "reason": "not-found-by-engine"}
              for p in ("test/env/a_test.dart", "test/env/b_test.dart")]
        summ = disclosure.summary(report(items=[item("golden-change", "g.png")], not_found=(), complexity=None,
                                         not_computed=[nr] + ne))
        items = prbody._disclosure_items(summ)
        self.assertEqual([(d.kind, d.rank) for d in items[-2:]],
                         [("disclosure-not-computed", 5), ("disclosure-not-found-by-engine", 5)])
        self.assertEqual(items[-2].line, "- 신고됐지만 엔진 규칙 범주 밖인 예외 1건 (엔진이 대조하지 않음) — "
                                         "config-change `pnpm-lock.yaml`")
        self.assertEqual(items[-1].line, "- 신고됐지만 엔진 계산으로는 해당하지 않는 예외 2건 (엔진이 그 종류를 계산했고 "
                                         "해당 변경을 찾지 못함) — assertion-decrease `test/env/a_test.dart`, "
                                         "assertion-decrease `test/env/b_test.dart`")
        self.assertTrue(prbody._disclosure_label(summ).endswith(" · 규칙 범주 밖 신고 1 · 엔진 계산상 해당 없는 신고 2"))
        section = "\n".join(prbody._disclosure_section(summ))
        self.assertIn("· 규칙 범주 밖 신고 1 · 엔진 계산상 해당 없는 신고 2 (항목", section)
        self.assertIn("- 규칙 범주 밖 신고: ", section)
        self.assertIn("- 엔진 계산상 해당 없는 신고: ", section)
        only = disclosure.summary(report(not_found=(), complexity=None, not_computed=ne))
        text = "\n".join(d.line for d in prbody._disclosure_items(only)) + prbody._disclosure_label(only) + "\n".join(
            prbody._disclosure_section(only))
        self.assertNotIn("대조하지 않", text)
        self.assertNotIn("규칙 범주 밖", text)
        old = disclosure.summary(report(not_found=(), complexity=None,
                                        not_computed=[{"kind": "config-change", "path": "pnpm-lock.yaml"}]))
        self.assertEqual([d.kind for d in prbody._disclosure_items(old)][-1], "disclosure-not-computed")

    def test_not_computed_basis_words(self):
        """DC2 (EV2 poc-service #274): each entry says why in its parentheses — the assertion-decrease of a test moved
        to another file names the assertions removed, moved and added (removed, not "nothing removed"), the new file
        says it is new; the line's parenthesis says the reasons are per entry; 「신고·대조」 says the rule once. A no-rule
        entry and an Issue-level one say theirs too."""
        ne = [{"kind": "assertion-decrease", "path": "src/i18n/__tests__/utils.test.ts", "reason": "not-found-by-engine",
               "basis": {"rule": "net-assertions", "removed": 3, "added": 0, "moved": 3}},
              {"kind": "assertion-decrease", "path": "src/utils/url.test.ts", "reason": "not-found-by-engine",
               "basis": {"rule": "new-file"}}]
        nr = [{"kind": "config-change", "path": "pnpm-lock.yaml", "reason": "no-rule", "basis": {"rule": "no-path-rule"}},
              {"kind": "fix-without-repro", "path": None, "reason": "no-rule", "basis": {"rule": "fact-unknown"}}]
        summ = disclosure.summary(report(not_found=(), complexity=None, not_computed=nr + ne))
        items = prbody._disclosure_items(summ)
        self.assertEqual(items[-1].line,
                         "- 신고됐지만 엔진 계산으로는 해당하지 않는 예외 2건 (엔진이 그 종류를 계산했고 규칙에 해당하지 않음 "
                         "— 근거는 항목마다) — assertion-decrease `src/i18n/__tests__/utils.test.ts` (이 파일에서 지운 단언 "
                         "3개 · 그중 다른 테스트 파일에 같은 줄로 더해진 것(이동) 3개 · 이 파일에 더한 단언 0개 → 순감소 0), "
                         "assertion-decrease `src/utils/url.test.ts` (base 에 없던 새 파일 — 원래 있던 테스트가 없음)")
        self.assertEqual(items[-2].line,
                         "- 신고됐지만 엔진 규칙 범주 밖인 예외 2건 (엔진이 대조하지 않음 — 이유는 항목마다) — config-change "
                         "`pnpm-lock.yaml` (이 저장소 설정에 그 경로를 이 종류로 보는 규칙 없음), fix-without-repro (이슈 단위 "
                         "— 엔진이 그 사실(재현 여부·비용)을 모름)")
        section = prbody._disclosure_section(summ)
        at = section.index(next(ln for ln in section if ln.startswith("- 엔진 계산상 해당 없는 신고: ")))
        self.assertIn("항목마다 괄호에 있습니다", section[at])
        self.assertEqual(section[at + 1], "  - " + prbody.NOT_COMPUTED_RULE_KO["assertion-decrease"])
        self.assertIn("옮긴 단언은 원래 파일에서 지워졌어도 줄어든 것으로 세지 않고", section[at + 1])
        # every basis rule has words, and the numbers fill them
        rules = set(disclosure.BASIS_RULES[disclosure.NO_RULE]) | set(disclosure.BASIS_RULES[disclosure.NOT_FOUND_BY_ENGINE])
        self.assertEqual(set(prbody.BASIS_KO), rules)
        self.assertEqual(prbody._not_computed_entry({"kind": "soft-cost-cap", "path": None, "basis": {
            "rule": "under-soft-cap", "spent": 1.25, "soft": 18.44}}),
            "soft-cost-cap (이슈 단위 — 이번 회차 비용 $1.25 < 소프트 상한 $18.44)")
        self.assertEqual(prbody._not_computed_entry({"kind": "test-deleted", "path": "t.dart", "basis": {
            "rule": "not-deleted", "change": "modified"}}), "test-deleted `t.dart` (파일이 삭제되지 않음(변경: modified))")
        # an entry without a basis (a report before DC2): the line of before
        self.assertEqual(prbody._not_computed_entry({"kind": "soft-cost-cap", "path": None}), "soft-cost-cap (이슈 단위)")

    def test_complexity_line_and_item(self):
        """1.2.0 D5: large → one item of rank 2 after the disclosure lines (the metrics over); always one line of
        「신고·대조」 (every metric); not large or failed → the line only."""
        summ = disclosure.summary(report(items=[item("golden-change", "g.png")], declared=[], not_found=()))
        items = prbody._disclosure_items(summ)
        self.assertEqual([(d.kind, d.rank) for d in items], [("disclosure-undeclared", 0), ("complexity-increase", 2)])
        self.assertEqual(items[1].line, "- 복잡도가 크게 늘었습니다 (엔진 측정, 이 저장소 기준값 대비): 깊은 줄 40/100줄 "
                                        "(선 32), 최대 중첩 14 (선 12) — 더 단순하게 쓸 수 있는지 봐 주세요")
        self.assertEqual(items[1].paths, ())
        self.assertIn("- 복잡도 (제품 코드 + 100줄, 이 저장소 기준값): 깊은 줄 40/100줄 (선 32) · 최대 중첩 14 (선 12) · "
                      "가장 긴 새 함수 22줄 (선 50) · 중복 줄 0 (선 12) — 선을 넘은 지표 2개 — 크게 늘었음 (2개 이상이면 크게)",
                      prbody._disclosure_section(summ))
        small = cx(max_depth=5, function_len_max=None, repo="someone/else")
        failed = complexity.row("diff --git a/lib/a.dart b/lib/a.dart\n", lambda p: 1 / 0)
        for row, line in ((small, "- 복잡도 (제품 코드 + 100줄, 기준값이 없어 절대값): 깊은 줄 40/100줄 (선 32) · 최대 중첩 5 "
                                  "(선 12) · 가장 긴 새 함수 — (선 50) · 중복 줄 0 (선 12) — 선을 넘은 지표 1개 — 크게 늘지 "
                                  "않음 (2개 이상이면 크게)"),
                          (failed, "- 복잡도: 재지 못함 — ZeroDivisionError: division by zero")):
            with self.subTest(status=row["status"], large=row.get("large")):
                s = disclosure.summary(report(complexity=row))
                self.assertNotIn("complexity-increase", [d.kind for d in prbody._disclosure_items(s)])
                self.assertIn(line, prbody._disclosure_section(s))

    def test_complexity_in_the_top_under_exceptions_and_high_risk(self):
        """With one undeclared item and a declared test deletion, the complexity item is third — before the
        assumption and the rank-4 lines, after ranks 0 and 1."""
        summ = disclosure.summary(report(items=[item("skip-added", "test/quiz_test.dart"),
                                                item("test-deleted", "test/old_test.dart", status="declared")],
                                         declared=[], not_found=()))
        ranks = [(d.kind, d.rank) for d in prbody._disclosure_items(summ)]
        self.assertEqual(ranks, [("disclosure-undeclared", 0), ("disclosure-declared-high", 1),
                                 ("complexity-increase", 2)])
        top = prbody._review_top(prbody._disclosure_items(summ) + [
            prbody.Disclosure("assumption", 3, "- 가정: x", "analysis"),
            prbody.Disclosure("major-finding", 4, "- major 지적 (review): `a:1` — y", "results:review")])
        self.assertTrue(top[2].startswith("3. 복잡도가 크게 늘었습니다"), top)
        self.assertTrue(top[3].startswith("4. 분석의 가정 1개"), top)

    def test_paths_shown_and_counted(self):
        many = [item("golden-change", f"test/goldens/{i}.png") for i in range(5)]
        (d,) = prbody._disclosure_items(disclosure.summary(report(items=many, declared=[], not_found=(),
                                                                  complexity=None)))
        self.assertEqual(d.line, "- 신고 없는 예외 (엔진이 변경에서 찾음): 골든(기준 이미지) 변경 5건 — `test/goldens/0.png`, "
                                 "`test/goldens/1.png`, `test/goldens/2.png` 외 2개")
        self.assertEqual(len(d.paths), 5)


class Overlap(unittest.TestCase):
    """One fact shown once (prbody.OVERLAP_KEEP / OVERLAP_DROP)."""

    def items(self, summ, stage4=T4.FULL):
        got = []
        real = prbody._disclosures

        def spy(*a, **kw):
            got.append(real(*a, **kw))
            return got[-1]
        from unittest import mock
        with mock.patch.object(prbody, "_disclosures", spy):
            bug(stage4, summ)
        return got[0]

    def test_a_kept_line_takes_the_path_and_the_higher_rank(self):
        """test/settings_test.dart: the human's allowance line stays (rank 0), the declared test-modified line goes;
        the verification-changed line of the same path goes (the disclosure counts it)."""
        off = self.items(None)
        self.assertIn("verification-changed", {d.kind for d in off})
        on = self.items(disclosure.summary(report()))
        kinds = [d.kind for d in on]
        self.assertNotIn("verification-changed", kinds)
        self.assertEqual([d.rank for d in on if d.kind == "test-change-human"], [0])
        self.assertFalse([d for d in on if d.kind.startswith("disclosure-") and "test/settings_test.dart" in d.paths])
        lines = "\n".join(d.line for d in on)
        self.assertEqual(lines.count("test/settings_test.dart"), 1)

    def test_the_rank_of_a_kept_line_rises_to_the_disclosures(self):
        irr = [prbody.Disclosure("irreversible", 4, "- 되돌리기 어려운 변경 (db, notify): `db/m.sql` (implement)",
                                 "state:irreversible", True, ("db/m.sql",)),
               prbody.Disclosure("verification-changed", 4, "- 바뀐 검증 경로: `test/a_test.dart`", "facts:changed_files",
                                 True, ("test/a_test.dart",)),
               prbody.Disclosure("verification-changed", 4, "- 바뀐 검증 경로: `test/new_test.dart`",
                                 "facts:changed_files", True, ("test/new_test.dart",))]
        summ = disclosure.summary(report(items=[item("irreversible", "db/m.sql"),
                                                item("test-modified", "test/a_test.dart", status="declared")],
                                         declared=[], not_found=(), complexity=None))
        kept, taken = prbody._merge_overlap(irr, summ)
        self.assertEqual([(d.kind, d.rank) for d in kept], [("irreversible", 0), ("verification-changed", 4)])
        self.assertEqual(kept[1].paths, ("test/new_test.dart",), "a path no disclosure item names stays")
        self.assertEqual(taken, {"db/m.sql"})
        self.assertEqual([d.paths for d in prbody._disclosure_items(summ, taken)], [("test/a_test.dart",)])

    def test_an_exempt_item_is_counted_only(self):
        """jli #269: a test file the branch only added to (test-extended, exempt) — no line in 「가정과 검토할 결정」, so
        no 「리뷰어가 볼 것」 candidate; its verification-changed line still goes (shown once: the 「신고·대조」 count);
        a kept line of the same path keeps its own rank."""
        summ = disclosure.summary(report(items=[item("test-extended", "e2e/search-focus.spec.ts", status="exempt"),
                                                item("test-extended", "test/a_test.dart", status="exempt")],
                                         declared=[], not_found=(), complexity=None))
        self.assertEqual(prbody._disclosure_items(summ), [])
        lines = [prbody.Disclosure("verification-changed", 4, "- 바뀐 검증 경로: `e2e/search-focus.spec.ts`",
                                   "facts:changed_files", True, ("e2e/search-focus.spec.ts",)),
                 prbody.Disclosure("irreversible", 4, "- 되돌리기 어려운 변경: `test/a_test.dart`", "state:irreversible",
                                   True, ("test/a_test.dart",))]
        kept, taken = prbody._merge_overlap(lines, summ)
        self.assertEqual([(d.kind, d.rank) for d in kept], [("irreversible", 4)])
        self.assertEqual(taken, {"test/a_test.dart"})
        section = "\n".join(prbody._disclosure_section(summ))
        self.assertIn("신고됨 0 · 미신고 0 · 신고했지만 변경에 없음 0 · 신고 불필요 2 (항목 2, 바뀐 파일 7)", section)
        self.assertIn("| 기존 테스트에 추가만 (`test-extended`) | 2 | 0 | 0 |", section)
        self.assertIn("- 신고 불필요: 기존 테스트 파일에 줄을 더하기만 한 변경", section)
        self.assertEqual(prbody._disclosure_label(summ), "신고됨 0 · 미신고 0 · 신고했지만 없음 0 · 신고 불필요 2")
        plain = disclosure.summary(report())
        self.assertNotIn("신고 불필요", "\n".join(prbody._disclosure_section(plain)) + prbody._disclosure_label(plain))

    def test_every_kind_with_paths_is_in_one_rule(self):
        """A kind whose line names a path is either kept (OVERLAP_KEEP) or dropped (OVERLAP_DROP) on overlap."""
        with_paths = {"verification-changed", "test-change-human", "test-change-leader", "golden-config",
                      "irreversible", "irreversible-path-rule"}
        self.assertEqual(set(prbody.OVERLAP_KEEP) | set(prbody.OVERLAP_DROP), with_paths)
        self.assertFalse(set(prbody.OVERLAP_KEEP) & set(prbody.OVERLAP_DROP))


class DoneGate(L3.Stage3Case):
    """The done-gate leader's input and instruction (stage 3 and 4). 1.2.0 K1: the goldens are the engine of before —
    the settings write every switch that is on by default false (tests.helpers.switches); the defaults: DefaultOn."""

    def golden_of(self, stage, **over):
        w = L3.dg_world(self.subdir())
        over.setdefault("config", dict(L3.TL.CONFIG, features=pinned()))
        req = L3.dg_request(w, stage=stage, **over)
        inp, al = self.build(req)
        text = leader._instruction(req, al, IN_DIR, list(inp["in_files"]), list(inp["docs"]), 1, 0, ())
        norm = lambda s: SHA.sub("<sha>", s.replace(os.path.realpath(self.tmp), "<tmp>").replace(self.tmp, "<tmp>"))  # noqa: E731
        return {"input": json.loads(norm(json.dumps(inp, ensure_ascii=False))), "instruction": norm(text).split("\n")}

    def check(self, name, stage, **over):
        got = self.golden_of(stage, **over)
        want = save_or_load(name, got)
        self.assertEqual(got["instruction"], want["instruction"])
        self.assertEqual(got["input"], want["input"])
        return got


class Off(DoneGate):
    def test_the_done_gate_of_before(self):
        for stage in (3, 4):
            with self.subTest(stage=stage):
                self.check(f"done-gate-stage{stage}-off.json", stage)


class On(DoneGate):
    """features.disclosure on: the summary in `done_gate.disclosure`, its paths out of verification_paths_changed,
    and the section after the done-gate task text — nothing else of the input or the instruction changes."""

    def test_on_goldens_are_the_off_ones_plus_the_disclosure(self):
        summ = disclosure.summary(report())
        for stage in (3, 4):
            with self.subTest(stage=stage):
                on = self.check(f"done-gate-stage{stage}-on.json", stage, disclosure=summ)
                off = load(f"done-gate-stage{stage}-off.json")
                self.assertEqual("\n".join(on["instruction"]).replace(
                    "\n\n" + instructions.disclosure_review_section(), "", 1), "\n".join(off["instruction"]))
                self.assertEqual("\n".join(on["instruction"]).count(instructions.DISCLOSURE_REVIEW_HEADING), 1)
                g_on, g_off = on["input"]["done_gate"], off["input"]["done_gate"]
                self.assertEqual(g_on.pop("disclosure"), dict(summ, head="<sha>"))
                self.assertEqual(g_off["verification_paths_changed"], ["test/settings_test.dart"])
                self.assertEqual(g_on.pop("verification_paths_changed"), [], "the disclosure names it")
                g_off.pop("verification_paths_changed")
                self.assertEqual(on["input"], off["input"])

    def test_the_defaults_are_the_k1_switches_written_on(self):
        """1.2.0 K1: settings without `features` give the done gate what the eight K1 switches written true give."""
        summ = disclosure.summary(report())
        for stage in (3, 4):
            with self.subTest(stage=stage):
                default = self.golden_of(stage, disclosure=summ, config=dict(L3.TL.CONFIG))
                on = self.golden_of(stage, disclosure=summ,
                                    config=dict(L3.TL.CONFIG, features=dict.fromkeys(DEFAULT_ON, True)))
                off = self.golden_of(stage, disclosure=summ)
                self.assertEqual(default, on)
                self.assertNotEqual(default["instruction"], off["instruction"])

    def test_a_path_the_disclosure_does_not_name_stays(self):
        summ = disclosure.summary(report(items=[item("golden-change", "test/goldens/a.png")]))
        got = self.golden_of(4, disclosure=summ)["input"]["done_gate"]
        self.assertEqual(got["verification_paths_changed"], ["test/settings_test.dart"])

    def test_not_computed_reaches_the_leader(self):
        """DC1: the done-gate input carries the summary's not_computed as the PR does (one summary for both)."""
        nc = [{"kind": "config-change", "path": "pnpm-lock.yaml"}]
        summ = disclosure.summary(report(not_found=(), not_computed=nc))
        got = self.golden_of(3, disclosure=summ)["input"]["done_gate"]["disclosure"]
        self.assertEqual((got["not_computed"], got["counts"]["not_computed"], got["counts"]["not_found"]), (nc, 1, 0))

    def test_no_comparison_is_given_as_such(self):
        for summ in (disclosure.summary(None, step="implement"),
                     disclosure.summary(disclosure.failed(issue=42, step="implement", attempt=1, error="git"))):
            with self.subTest(status=summ["status"]):
                got = self.golden_of(3, disclosure=summ)
                self.assertEqual(got["input"]["done_gate"]["disclosure"], summ)
                self.assertEqual(got["input"]["done_gate"]["verification_paths_changed"], ["test/settings_test.dart"])

    def test_only_the_done_gate_of_stage_3(self):
        w = L3.dg_world(self.subdir())
        req = w.request("blocked", "leader", "review", disclosure=disclosure.summary(None))
        al = self.build(L3.dg_request(w, stage=3))[1]          # any Allowed: the request is refused before it
        with self.assertRaisesRegex(leader.LeaderError, "at the done gate only"):
            leader.build_input(req, al, 1)
        with self.assertRaises(ValueError):
            instructions.build_leader_instruction("done-gate", {}, stage=2, disclosure=True)
        self.assertEqual(instructions.build_leader_instruction("done-gate", {}, stage=4, disclosure=False),
                         instructions.build_leader_instruction("done-gate", {}, stage=4))


class Wording(unittest.TestCase):
    """The done-gate section says the three answers of an undeclared item and makes no new escalate reason."""

    def test_the_section(self):
        text = instructions.disclosure_review_section()
        self.assertTrue(text.startswith(instructions.DISCLOSURE_REVIEW_HEADING))
        for words in ("`rerun` the developer step", "give the reason in `note`", "handle it exactly as those rules say",
                      "This section adds no reason to `escalate`", "`not_found`", "`verification_paths_changed`",
                      "judge from `review.diff` as before"):
            self.assertIn(words, text)
        for field in ("counts", "kinds", "items", "declared", "unknown"):
            self.assertIn(f"`{field}`", text)
        self.assertIn("An `exempt` item (`test-extended`", text)                 # jli #269: nothing to judge
        self.assertIn("An existing test file you only added lines to (no line removed or changed) is not an "
                      "exception: leave it out.", instructions.exceptions_section())

    def test_the_complexity_paragraph(self):
        """1.2.0 D5: one paragraph, last — simplify (rerun, where in `note`) or a reason in `note`; never blocks, no
        escalate reason; it names the row's fields."""
        last = instructions.disclosure_review_section().split("\n\n")[-2]           # D5 extension: reach is last
        self.assertTrue(last.startswith("`complexity` is the engine's measure"), last)
        self.assertEqual(last.count("\n"), 0, "one paragraph")
        for words in ("`rerun` the developer step with `reason` `simplify`, `note` says where to simplify", "the reason in `note`",
                      "It blocks nothing and adds no reason to `escalate`."):
            self.assertIn(words, last)
        for field in ("large", "min_over", "lines", "basis"):
            self.assertIn(f"`{field}`", last)
            self.assertIn(field, schema.load_schema("disclosure")["$defs"]["complexity"]["oneOf"][0]["properties"])

    def test_the_schema_describes_what_the_summary_holds(self):
        props = schema.load_schema("leader-input")["properties"]["done_gate"]["anyOf"][1]["properties"]
        self.assertNotIn("disclosure", schema.load_schema("leader-input")["properties"]["done_gate"]["anyOf"][1]
                         ["required"])
        self.assertEqual(set(props["disclosure"]["properties"]),
                         set(disclosure.summary(report())) | {"error", "complexity",          # D5: when measured
                                                              "not_computed",                  # DC1: when one
                                                              "comments"})                     # 1.3.0 C1: when on


class ReplayVariant(L3.Stage3Case):
    """replay_variants `disclosure-on`: a recorded done-gate session (switch off) turned into what the engine gives with
    the switch on — byte for byte the leader-input.json and the instruction leader makes with the summary."""

    def engine(self, stage, summ):
        w = L3.dg_world(self.subdir())                       # 1.2.0 K1: the switches of the recording written off
        req = L3.dg_request(w, stage=stage, config=dict(L3.TL.CONFIG, features=pinned()),
                            **({"disclosure": summ} if summ is not None else {}))
        inp, al = self.build(req)
        text = leader._instruction(req, al, IN_DIR, list(inp["in_files"]), list(inp["docs"]), 1, 0, ())
        return w, inp, text

    def session(self, inp, text, summ):
        d = tempfile.mkdtemp(dir=self.tmp)
        in_dir = os.path.join(d, "in")
        os.makedirs(in_dir)
        with open(os.path.join(in_dir, "leader-input.json"), "w", encoding="utf-8") as f:
            f.write(json.dumps(inp, ensure_ascii=False, indent=1) + "\n")
        if summ is not None:
            with open(os.path.join(d, replay_variants.SUMMARY_FILE), "w", encoding="utf-8") as f:
                json.dump(summ, f)
        return {"instruction": text, "session": {"model": "opus"}}, in_dir

    def test_the_variant_is_the_engine_with_the_switch_on(self):
        summ = disclosure.summary(report())
        self.assertEqual(summ["complexity"], CX, "D5: the same variant carries the complexity row")
        for stage in (3, 4):
            with self.subTest(stage=stage):
                _, off, off_text = self.engine(stage, None)
                _, on, on_text = self.engine(stage, summ)
                brief, in_dir = self.session(off, off_text, summ)
                got, d = replay_variants.get("disclosure-on")(brief, in_dir)
                self.assertEqual(d, in_dir)
                self.assertEqual(got["instruction"], on_text)
                with open(os.path.join(in_dir, "leader-input.json"), encoding="utf-8") as f:
                    text = f.read()
                on["done_gate"]["commits"] = off["done_gate"].get("commits", on["done_gate"].get("commits"))
                if "commits" not in off["done_gate"]:
                    on["done_gate"].pop("commits", None)
                self.assertEqual(text, json.dumps(on, ensure_ascii=False, indent=1) + "\n")

    def test_not_applicable(self):
        _, off, text = self.engine(3, None)
        for inp, summ in ((dict(off, situation="plan-gate", done_gate=None), disclosure.summary(None)),
                          (dict(off, stage=2), disclosure.summary(None)), (off, None)):
            brief, in_dir = self.session(inp, text, summ)
            with self.subTest(situation=inp["situation"], stage=inp["stage"], summary=summ is not None), \
                    self.assertRaises(replay_variants.VariantError):
                replay_variants.disclosure_on(brief, in_dir)
        brief, in_dir = self.session(off, text + "\n\n" + instructions.disclosure_review_section(),
                                     disclosure.summary(None))
        with self.assertRaises(replay_variants.VariantError):
            replay_variants.disclosure_on(brief, in_dir)

    def test_named_and_listed(self):
        self.assertIs(replay_variants.get("disclosure-on"), replay_variants.disclosure_on)
        self.assertIn("disclosure-on", replay_variants.names())
        self.assertEqual(replay_variants.NEEDS_SUMMARY, {"disclosure-on", "allow-test-change",   # 1.2.0 A3 / B2: + their own
                                                         "allow-foreign-file",                   # 1.2.0 C1
                                                         "allow-config-change",
                                                         "code-comments"})                       # 1.3.0 C1

    def test_the_summary_of_a_recorded_branch(self):
        """replay.disclosure_summary: the last developer step with an attempt, its branch computed in the checkout."""
        w, off, _ = self.engine(3, None)
        brief = {"start_head": leader.gitops.head(w.lay.ctx), "base_sha": w.lay.base_sha}
        summ = replay.disclosure_summary(w.lay.repo.path, brief, off, None, 42)
        self.assertEqual(summ["status"], "ok", summ)
        dev = [s for s in off["steps"] if s["kind"] == "role" and s["name"] == "developer"]
        self.assertEqual((summ["step"], summ["attempt"]), (dev[-1]["id"], 1))
        self.assertEqual(summ["head"], brief["start_head"])
        self.assertIn("settings", summ["unknown"])
        self.assertEqual((summ["complexity"]["status"], summ["complexity"]["basis"]), ("ok", "absolute"))  # D5
        word_app = replay.disclosure_summary(w.lay.repo.path, brief, off, None, 42, repo="deku-word-app/word_app")
        self.assertEqual(word_app["complexity"]["basis"], "baseline")
        self.assertEqual(dict(word_app, complexity=None), dict(summ, complexity=None), "only the lines differ")
        self.assertEqual(replay.disclosure_summary(w.lay.repo.path, brief, dict(off, steps=[]), None, 42)["status"],
                         "missing")
        bad = replay.disclosure_summary(w.lay.repo.path, dict(brief, start_head="f" * 40), off, None, 42)
        self.assertEqual(bad["status"], "failed")
        self.assertEqual(summ["declared"], [], "a session recorded with the switch off declares nothing")

    def test_the_recorded_declarations_are_compared(self):
        """DC1b: a session recorded with the switch on — its done_gate.disclosure.declared is compared by today's
        cross_check: a path the change does not have not_found, a rule kind on a path the change has not_computed with
        its reason, as the PR and the leader read them."""
        w, off, _ = self.engine(3, None)
        brief = {"start_head": leader.gitops.head(w.lay.ctx), "base_sha": w.lay.base_sha}
        plain = replay.disclosure_summary(w.lay.repo.path, brief, off, None, 42)
        self.assertEqual(plain["items"], [], "no settings: no rule puts an item on the branch's files")
        changed = subprocess.run(["git", "-C", w.lay.repo.path, "diff", "--name-only", w.lay.base_sha,
                                  brief["start_head"]], capture_output=True, text=True, check=True).stdout.split()
        path, other = changed[0], disclosure.CI_CHANGE
        decl = [dict(kind=other, what="w", why="y", evidence="e", paths=[path, "zzz/gone.txt"])]
        self.assertEqual(replay.recorded_declared(dict(off, done_gate=dict(off["done_gate"], disclosure={
            "status": "ok", "declared": decl + ["x", {"kind": 1}]}))), decl)
        self.assertEqual(replay.recorded_declared(off), [])
        inp = dict(off, done_gate=dict(off["done_gate"], disclosure={"status": "ok", "declared": decl}))
        summ = replay.disclosure_summary(w.lay.repo.path, brief, inp, None, 42)
        self.assertEqual([d["kind"] for d in summ["declared"]], [other])
        self.assertEqual(summ["not_found"], [{"kind": other, "path": "zzz/gone.txt"}])
        self.assertEqual(summ["not_computed"], [{"kind": other, "path": path, "reason": disclosure.NO_RULE,
                                                 "basis": {"rule": "settings-unknown"}}])     # DC2: no config given


class ReplayVariantTestChange(ReplayVariant):
    """1.2.0 A3: replay_variants `allow-test-change` — a recorded done-gate session (switches off) turned into what the
    engine gives with features.disclosure and features.allow-test-change on: disclosure-on's input, and the instruction
    leader makes with both (test_change_review_section after the disclosure section) — byte for byte. Applicable only
    when the summary holds an item of the switch's kinds."""

    ON = {"disclosure": True, "allow-test-change": True}

    def engine(self, stage, summ, features=None):
        w = L3.dg_world(self.subdir())
        over = {"disclosure": summ} if summ is not None else {}
        over["config"] = dict(L3.TL.CONFIG, features=pinned(features))       # 1.2.0 K1: the rest written off
        req = L3.dg_request(w, stage=stage, **over)
        inp, al = self.build(req)
        text = leader._instruction(req, al, IN_DIR, list(inp["in_files"]), list(inp["docs"]), 1, 0, ())
        return w, inp, text

    def test_the_variant_is_the_engine_with_the_switch_on(self):
        summ = disclosure.summary(report())
        for stage in (3, 4):
            with self.subTest(stage=stage):
                _, off, off_text = self.engine(stage, None)
                _, on, on_text = self.engine(stage, summ, self.ON)
                self.assertIn(instructions.TEST_CHANGE_REVIEW_HEADING, on_text)
                brief, in_dir = self.session(off, off_text, summ)
                got, d = replay_variants.get("allow-test-change")(brief, in_dir)
                self.assertEqual(got["instruction"], on_text)
                with open(os.path.join(in_dir, "leader-input.json"), encoding="utf-8") as f:
                    text = f.read()
                on["done_gate"]["commits"] = off["done_gate"].get("commits", on["done_gate"].get("commits"))
                if "commits" not in off["done_gate"]:
                    on["done_gate"].pop("commits", None)
                self.assertEqual(text, json.dumps(on, ensure_ascii=False, indent=1) + "\n")

    def test_not_applicable(self):
        _, off, text = self.engine(3, None)
        no_tests = disclosure.summary(report(items=[item("golden-change", "test/goldens/a.png")]))
        for inp, summ in ((off, no_tests), (dict(off, situation="plan-gate", done_gate=None), disclosure.summary(report())),
                          (off, None)):
            brief, in_dir = self.session(inp, text, summ)
            with self.subTest(situation=inp["situation"], summary=summ is not None), \
                    self.assertRaises(replay_variants.VariantError):
                replay_variants.allow_test_change(brief, in_dir)

    def test_named_and_listed(self):
        self.assertIs(replay_variants.get("allow-test-change"), replay_variants.allow_test_change)
        self.assertIs(replay_variants.get("allow-test-change-plan"), replay_variants.allow_test_change_plan)
        self.assertIn("allow-test-change", replay_variants.NEEDS_SUMMARY)

    def test_the_summary_of_a_recorded_branch(self):
        self.skipTest("ReplayVariant's (the same summary)")

    def test_the_leader_paragraph(self):
        t = instructions.test_change_review_section()
        for words in ("test-deleted", "test-modified", "assertion-decrease", "skip-added", "`followup`",
                      "`rerun` the developer step to restore the test", "`escalate`", "a human's decision",
                      "counts as declared", "focus directive"):
            self.assertIn(words, t)
        with self.assertRaisesRegex(ValueError, "goes with the disclosure section"):
            instructions.build_leader_instruction("done-gate", {}, stage=4, test_change=True)


class ReplayVariantConfigChange(ReplayVariantTestChange):
    """1.2.0 B2: replay_variants `allow-config-change` — a recorded done-gate session (switches off) turned into what
    the engine gives with features.disclosure and features.allow-config-change on: disclosure-on's input (the summary
    replay computed with Context.loosening), and the instruction leader makes with both (the table's done-gate section
    after the disclosure section, the allowance sentences as the switch reads them) — byte for byte. Applicable only
    when the summary holds an item of the switch's kinds."""

    ON = {"disclosure": True, "allow-config-change": True}

    def summ(self):
        return disclosure.summary(report(items=[item("ci-change", ".github/workflows/ci.yml"),
                                                item("config-loosening", "pubspec.yaml")]))

    def test_the_variant_is_the_engine_with_the_switch_on(self):
        summ = self.summ()
        review = A.explain(instructions.CONFIG_CHANGE_REVIEW_SECTION, {"switches": (A.CONFIG_CHANGE,)})
        for stage in (3, 4):
            with self.subTest(stage=stage):
                _, off, off_text = self.engine(stage, None)
                _, on, on_text = self.engine(stage, summ, self.ON)
                self.assertIn(review, on_text)
                brief, in_dir = self.session(off, off_text, summ)
                got, d = replay_variants.get("allow-config-change")(brief, in_dir)
                self.assertEqual(got["instruction"], on_text)
                with open(os.path.join(in_dir, "leader-input.json"), encoding="utf-8") as f:
                    text = f.read()
                on["done_gate"]["commits"] = off["done_gate"].get("commits", on["done_gate"].get("commits"))
                if "commits" not in off["done_gate"]:
                    on["done_gate"].pop("commits", None)
                self.assertEqual(text, json.dumps(on, ensure_ascii=False, indent=1) + "\n")

    def test_not_applicable(self):
        _, off, text = self.engine(3, None)
        no_config = disclosure.summary(report(items=[item("test-modified", "test/a_test.dart")]))
        for inp, summ in ((off, no_config), (dict(off, situation="plan-gate", done_gate=None), self.summ()),
                          (off, None)):
            brief, in_dir = self.session(inp, text, summ)
            with self.subTest(situation=inp["situation"], summary=summ is not None), \
                    self.assertRaises(replay_variants.VariantError):
                replay_variants.allow_config_change(brief, in_dir)

    def test_named_and_listed(self):
        self.assertIs(replay_variants.get("allow-config-change"), replay_variants.allow_config_change)
        self.assertIn("allow-config-change", replay_variants.NEEDS_SUMMARY)
        self.assertEqual(replay_variants.LOOSENING_SUMMARY, {"allow-config-change"})

    def test_the_leader_paragraph(self):
        self.skipTest("test_config_change_switch.Instruction.test_the_done_gate_section")

    def test_the_replay_summary_computes_loosening_for_the_variant_only(self):
        from gxengine import replay
        got = []
        real = disclosure.Context

        def spy(**kw):
            got.append(kw.get("loosening"))
            return real(**kw)
        inp = {"steps": [{"id": "implement", "kind": "role", "name": "developer", "attempts": 1}]}
        brief = {"start_head": "h", "base_sha": "b"}
        with mock.patch.object(replay.disclosure, "Context", side_effect=spy), \
                mock.patch.object(replay, "_git", return_value=SimpleNamespace(stdout=b"")), \
                mock.patch.object(replay.gitops, "parse_name_status", return_value=[]):
            for loosening in (False, True):
                replay.disclosure_summary("/nowhere", brief, inp, None, 7, loosening=loosening)
        self.assertEqual(got, [False, True])


class KwPrbody(W4.Prbody4):
    """The stage-4 fake prbody, keeping the keyword arguments of every body and work log."""

    def build(self, *a, **kw):
        self.kws = getattr(self, "kws", []) + [("body", kw)]
        return super().build(*a, **kw)

    def work_log(self, *a, **kw):
        self.kws = getattr(self, "kws", []) + [("log", kw)]
        return super().work_log(*a, **kw)


class Driver(W4.Stage4World):
    """driver: features.disclosure on → the done-gate request carries the branch's summary and every PR body / work
    log gets it; off (absent or false) → neither, the calls of before."""
    features = None

    def setUp(self):
        self.cfg = S.config(**({"features": self.features} if self.features is not None else {}))
        super().setUp()
        self.prbody = KwPrbody()

    def run_once(self):
        ld = self.leader()
        self.ok(self.run4(ld))
        gates = [c["request"] for c in ld.calls if c["situation"] == "done-gate"]
        self.assertEqual(len(gates), 1)
        return gates[0], self.prbody.kws


class DriverOff(Driver):
    features = pinned()                                      # 1.2.0 K1: off only when the repository says so

    def test_nothing_is_given(self):
        req, kws = self.run_once()
        self.assertNotIn("disclosure", req.__dict__)
        self.assertEqual({k for _, kw in kws for k in kw} & {"disclosure_summary"}, set())
        self.assertEqual({part for part, _ in kws}, {"body", "log"})


class DriverOn(Driver):
    features = {"disclosure": True}

    def test_the_branch_summary_reaches_the_leader_and_the_pr(self):
        req, kws = self.run_once()
        summ = req.disclosure
        self.assertEqual((summ["status"], summ["step"], summ["attempt"]), ("ok", "implement", 1))
        self.assertIn("counts", summ)
        self.assertEqual((summ["complexity"]["kind"], summ["complexity"]["status"]), ("complexity-increase", "ok"))
        self.assertEqual({part for part, _ in kws}, {"body", "log"})
        for part, kw in kws:
            with self.subTest(part=part):
                self.assertEqual(kw["disclosure_summary"]["status"], "ok")
                self.assertEqual(kw["disclosure_summary"]["step"], "implement")


class DriverDefault(DriverOn):
    """1.2.0 K1: settings without `features` — disclosure is on by default."""
    features = None


if __name__ == "__main__":
    unittest.main()
