"""Stage-4 PR body layout (R2 6단계): a reviewer reads 「무엇을 바꿨나」, 「사람이 확인할 것」 and the assumptions /
out-of-scope sections first; every other section is folded in `<details>`. Nothing of the flat body is dropped and
every marker another reader looks for stays.

  * Layout       — order, folds, markers (stack block for stack_sync.py, `<!-- guild:manual-qa -->` for /gld qa)
  * NoLineLost   — the stage-4 body holds exactly the flat body's lines, but for the folded sections' bold heading
                   lines (their <summary> names them), the checklist heading and the added summary / fold lines.
                   The flat arrangement of the same parts is what the stage-3 layout joins (prbody._stage4_layout
                   replaced by a join).
  * Summary      — the done-gate leader's `summary` (labelled as the leader's), else three engine-fact lines;
                   the leader check: at most three lines, none blank, approve at least one
  * Vw4          — the real VW4 #1938 inputs (tests/fixtures/prbody/vw4-1938/inputs.json: what prbody read for
                   PR #1987, rebuilt from the archived records) → body.md
"""

import collections
import json
import os
import unittest
from unittest import mock

from gxengine import codes, defaults, outbound, prbody, procedure, repoconfig
from tests import test_leader_stage3 as L3
from tests import test_prbody as TP

VW4 = os.path.join(TP.ENGINE, "tests", "fixtures", "prbody", "vw4-1938")
VW4_SNAP = os.path.join(VW4, "body.md")
VW4_LOG_SNAP = os.path.join(VW4, "work-log.md")
F = codes.LeaderFormatReason
QA = ("<!-- guild:manual-qa -->\n## Manual Test Checklist\nOnly what automated tests cannot verify:\n"
      "- [ ] Open settings on a phone → the quiz type row is shown (AC #3)\n<!-- /guild:manual-qa -->\n")


def bug_body(stage4, summary=None, qa=QA, mutate=None):
    proc, state, fb, results, cfg, _, analysis, lead = TP.scenario_bug()
    if summary is not None:
        results["done-gate"]["summary"] = summary
    state["deferred_rows"] = [{"row": "R9", "text": "export the list"}]
    state["dismissed"] = [{"step": "review", "attempt": 2, "head": "c" * 40, "at": "2026-11-25T01:00:00Z",
                           "reason": "not this Issue", "findings": ["x is slow"]}]
    if mutate:
        mutate(proc, state, fb, results)
    return prbody.build(proc, state, fb, results, cfg, qa, analysis, leader=lead,
                        stage3={"is_private": True, "dry_run": False, "followups": None}, stage4=stage4)


FULL = {"stack": TP.Stage4Sections.STACK, "allowed_test_changes": ["test/settings_test.dart"],
        "mutations": TP.Stage4Sections.RECORD}


def vw4_inputs():
    with open(os.path.join(VW4, "inputs.json"), encoding="utf-8") as f:
        return json.load(f)


FLAT = lambda parts, summary, top, ac: [l for _, ls in parts for l in ls]          # noqa: E731
"""The parts one after the other, as stages 1–3 join them (patched over prbody._stage4_body)."""


def vw4_body(x=None, flat=False, log=False):
    x = x or vw4_inputs()
    cfg = repoconfig.RepoConfig(x["config"])
    proc = procedure.parse_procedure(x["procedure_yaml"], commands=cfg.command_names(), stage=4)
    fn = prbody.work_log if log else prbody.build
    build = lambda: fn(proc, x["state"], x["facts_by_step"], x["results_by_step"], cfg, None, x["analysis"],  # noqa
                       leader=x["leader"], public_repo=x["public_repo"], stage3=x["stage3"], stage4=x["stage4"])
    if not flat:
        return build()
    with mock.patch.object(prbody, "_stage4_body", FLAT):
        return build()


def bug_log(stage4, summary=None, mutate=None):
    proc, state, fb, results, cfg, _, analysis, lead = TP.scenario_bug()
    if summary is not None:
        results["done-gate"]["summary"] = summary
    state["deferred_rows"] = [{"row": "R9", "text": "export the list"}]
    state["dismissed"] = [{"step": "review", "attempt": 2, "head": "c" * 40, "at": "2026-11-25T01:00:00Z",
                           "reason": "not this Issue", "findings": ["x is slow"]}]
    if mutate:
        mutate(proc, state, fb, results)
    return prbody.work_log(proc, state, fb, results, cfg, QA, analysis, leader=lead,
                           stage3={"is_private": True, "dry_run": False, "followups": None}, stage4=stage4)


def D(kind, line, listed=True):
    """A Disclosure of that kind at its rank (prbody.DISCLOSURE_RANK)."""
    return prbody.Disclosure(kind, prbody.DISCLOSURE_RANK[kind], line, "test", listed)


def top(body):
    """The 「리뷰어가 볼 것」 items of a body."""
    b = body[body.index(prbody.REVIEW_TOP_HEADING):body.index(prbody.STAGE4_SUMMARY_HEADING)]
    return [ln for ln in b.splitlines() if ln[:2] in ("1.", "2.", "3.", "4.", "5.") or ln.startswith("- ")]


class Layout(unittest.TestCase):
    def test_the_body_is_for_the_reviewer(self):
        """1.1.6 (human decision 12-01): the body — 「리뷰어가 볼 것」 first, what changed with one AC line, the checklist,
        what the PR leaves out, the link to the work log; about 30 lines, nothing folded."""
        b = bug_body(FULL, summary=["one", "two"])
        self.assertTrue(b.startswith(defaults.SPRINT_STACK_MARKER + "\n"))
        heads = [defaults.SPRINT_STACK_MARKER_END, prbody.REVIEW_TOP_HEADING, prbody.STAGE4_SUMMARY_HEADING,
                 prbody.STAGE4_CHECKLIST_HEADING, "**범위 밖 발견**", "**범위 밖이지만 포함한 수정**", prbody.WORK_LOG_LINK]
        self.assertEqual([b.index(h) for h in heads], sorted(b.index(h) for h in heads))
        self.assertTrue(b.rstrip("\n").endswith(prbody.WORK_LOG_LINK))
        self.assertNotIn("<details>", b)
        for gone in ("**인수 기준 (AC)**", "**검증 범위**", "**리더 결정**", "**가정과 검토할 결정**", "**미룬 요구**",
                     "| AC |", prbody.STAGE4_FOLD_HEADING):
            self.assertNotIn(gone, b, "in the work log")
        self.assertIn("- AC 4개 — 리더 판정 met 3 · manual 1", b)
        lines = [ln for ln in b.splitlines() if ln.strip()]
        self.assertLessEqual(len(lines), 40, "about 30 lines")
        self.assertLessEqual(len(lines), len([ln for ln in bug_log(FULL).splitlines() if ln.strip()]))

    def test_all_met_is_one_line(self):
        def met(proc, state, fb, results):
            for v in results["done-gate"]["ac_verdicts"]:
                v["status"], v["why_not_automated"] = "met", None
        self.assertIn("\n- AC 4개 모두 충족 (리더 판정)\n", bug_body({}, mutate=met))

    def test_the_top_five_by_importance(self):
        """1.2.0 방향 6단계 A: at most five, exceptions / allowances first, then high risk, large leader decisions, the
        assumptions (one item) and the rest; the others are counted with a pointer to the work log."""
        b = bug_body(FULL)
        items = top(b)
        self.assertEqual(len([x for x in items if x[:2] in ("1.", "2.", "3.", "4.", "5.")]), 5)
        self.assertTrue(items[0].startswith("1. 사람이 허용한") or items[0].startswith("1. 사람이 기각한")
                        or items[0].startswith("1. 거절된 쓰기") or items[0].startswith("1. 불안정"), items)
        self.assertTrue(items[-1].startswith("- 그 밖 ") and "작업 기록" in items[-1], items)
        got = prbody._review_top([D("assumption", "- 가정: a"), D("assumption", "- 가정: b"),
                                  D("major-finding", "- major 지적 (review): `x` — y"),
                                  D("risk-high", "- 위험 high: `touches-security` — r"),
                                  D("test-change-leader", "- 리더가 허용한 기존 테스트 단언 삭제: `t.ts` — 근거: moved"),
                                  D("deferred-row", "- 리더가 미룬 요구 R2: export — 후속 이슈로 분리", False),
                                  D("leader-skip", "- 리더가 건너뛴 단계: `ux-review` (no-ui)", False)])
        self.assertTrue(got[0].startswith("1. 리더가 허용한"))
        self.assertTrue(got[1].startswith("2. 위험 high"))
        self.assertTrue(got[2].startswith("3. 리더가 미룬 요구 R2"))
        self.assertTrue(got[3].startswith("4. 리더가 건너뛴 단계: `ux-review`"))
        self.assertTrue(got[4].startswith("5. 분석의 가정 2개 — 틀리면 알려 주세요: a 외 1개"))
        self.assertEqual(got[5], "- 그 밖 1건은 작업 기록(첫 댓글)의 「가정과 검토할 결정」에 있습니다.")
        self.assertEqual(prbody._review_top([]), ["- 없음 — 예외·허용·높은 위험·큰 리더 결정이 없습니다."])

    def test_f1_a_high_risk_is_named_for_review(self):
        """1.1.6 (F1): from stage 4 the leader plans a high risk outside the human kinds — the reviewer sees it."""
        proc, state, fb, results, cfg, _, analysis, lead = TP.scenario_bug()
        assert isinstance(analysis, str) and "risk: low" in analysis
        high = analysis.replace("risk: low", "risk: high\nrisk_kinds: touches-security, personal-data")

        def body(an, stage4, fn=prbody.build):
            return fn(proc, state, fb, results, cfg, QA, an, leader=lead,
                      stage3={"is_private": True, "dry_run": False, "followups": None}, stage4=stage4)
        self.assertIn("- 위험 high: `touches-security`, `personal-data` — ", body(high, {}, prbody.work_log))
        self.assertIn("위험 high: 종류 미기재", body(analysis.replace("risk: low", "risk: high"), {}, prbody.work_log))
        # ranked right after the exceptions (test_the_top_five_by_importance): here one of the first items
        ranked = prbody._review_top([D("assumption", "- 가정: a"), D("risk-high", "- 위험 high: `touches-security` — r")])
        self.assertTrue(ranked[0].startswith("1. 위험 high"))
        self.assertNotIn("위험 high", body(analysis, {}))
        self.assertNotIn("위험 high", body(high, None), "the stage-3 body stays byte for byte")

    def test_the_follow_ups_the_engine_filed_are_in_the_body(self):
        """Q11 (user decision 2026-11-28): the follow-up Issues the engine made and the existing Issues it commented on
        stand in the body, right below the out-of-scope findings."""
        made = [{"key": "D1:x", "disposition": "followup", "kind": "test-gap", "number": 77},
                {"key": "D2:y", "disposition": "duplicate", "kind": "bug", "number": 12},
                {"key": "deferred:z", "disposition": "followup", "kind": None, "number": 78}]
        proc, state, fb, results, cfg, _, analysis, lead = TP.scenario_bug()
        state["deferred_rows"] = [{"row": "R9", "text": "export the list"}]
        lead["discoveries"] = [dict(d, id=f"D{i}") for i, d in enumerate(
            [{"kind": "test-gap", "where": "a.py", "note": "n1"}, {"kind": "bug", "where": "b.py", "note": "n2"}], 1)]
        results["done-gate"]["discoveries"] = [{"id": "D1", "disposition": "followup", "title": "t1"},
                                               {"id": "D2", "disposition": "duplicate", "issue": 12}]
        b = prbody.build(proc, state, fb, results, cfg, QA, analysis, leader=lead,
                         stage3={"is_private": True, "dry_run": False, "followups": made}, stage4=FULL)
        for ln in ("**분리한 후속 이슈**", "- G1 · test-gap → 후속 이슈 #77", "- G2 · bug → 기존 이슈 #12에 댓글",
                   "- 미룬 요구 → 후속 이슈 #78"):
            self.assertIn(ln, b)
        self.assertLess(b.index("**범위 밖 발견**"), b.index("**분리한 후속 이슈**"))

    def test_the_work_log_holds_the_rest(self):
        log = bug_log(FULL)
        self.assertTrue(log.startswith(prbody.WORK_LOG_HEADING))
        for open_ in ("**가정과 검토할 결정**", "**미룬 요구**"):
            self.assertIn(open_, log)
        folds = [ln[len("<summary>"):].split(" — ")[0].split("</summary>")[0] for ln in log.splitlines()
                 if ln.startswith("<summary>")]
        self.assertEqual(folds, ["인수 기준 (AC)", "인수 기준 판정 (리더)", "이슈 요구 ↔ AC 대응표", "검증 범위", "재현 증거 (버그)",
                                 "뮤테이션 실행", "로컬에서 확인하지 않은 항목", "리더 결정", "사람이 기각한 지적",
                                 "새 템플릿 후보", "단계 이력", "모델·effort", "엔진 기록"])
        self.assertIn("| 단계 | 상태 | 시도 | 실패(누적) | 되돌아옴 | 비용 |", log)
        self.assertIn("- 합계: 시도 ", log)
        self.assertNotIn(prbody.STAGE4_CHECKLIST_HEADING, log)
        self.assertNotIn("<!-- guild:manual-qa -->", log, "/gld qa edits the body's checklist only")
        with self.assertRaises(prbody.PrBodyError):
            prbody.work_log(*TP.scenario_bug()[:7], stage4=None)

    def test_every_fold_is_closed_and_renders_markdown(self):
        lines = bug_log(FULL).splitlines()
        opens = [i for i, ln in enumerate(lines) if ln == "<details>"]
        closes = [i for i, ln in enumerate(lines) if ln == "</details>"]
        self.assertEqual(len(opens), len(closes))
        for o, c in zip(opens, closes):
            self.assertLess(o, c)
            self.assertTrue(lines[o + 1].startswith("<summary>") and lines[o + 1].endswith("</summary>"))
            self.assertEqual((lines[o + 2], lines[c - 1]), ("", ""), "blank lines so GitHub renders the tables")
            self.assertFalse(any(ln in ("<details>", "</details>") for ln in lines[o + 1:c]), "no nesting")

    def test_counts_in_the_summaries(self):
        b = bug_log(FULL)
        self.assertIn("<summary>인수 기준 (AC) — 4개</summary>", b)
        self.assertIn("<summary>인수 기준 판정 (리더) — met 3 · manual 1</summary>", b)
        self.assertIn("<summary>리더 결정 — 3건</summary>", b)
        self.assertIn("<summary>엔진 기록 — 측정용 사실 경고 ", b)

    def test_markers_stay_where_their_readers_find_them(self):
        """stack_sync.py looks for the stack marker anywhere; /gld qa replaces the text between the manual-qa
        markers in place — one pair, open, under 「사람이 확인할 것」."""
        b = outbound.neutralise(bug_body(FULL), "acme/app")
        self.assertIn(defaults.SPRINT_STACK_MARKER, b)
        self.assertIn(defaults.SPRINT_STACK_MARKER_END, b)
        self.assertEqual((b.count("<!-- guild:manual-qa -->"), b.count("<!-- /guild:manual-qa -->")), (1, 1))
        self.assertLess(b.index(prbody.STAGE4_CHECKLIST_HEADING), b.index("<!-- guild:manual-qa -->"))
        self.assertLess(b.index("<!-- guild:manual-qa -->"), b.index("<!-- /guild:manual-qa -->"))
        self.assertEqual((b.count("<!-- guild:"), b.count("<!-- /guild:")), (2, 2))        # the stack and manual-qa pairs

    def test_without_a_qa_step_the_checklist_says_so(self):
        b = vw4_body()
        self.assertIn(prbody.STAGE4_CHECKLIST_HEADING + "\n\n- 이 절차에는 qa 단계가 없습니다(수동 확인 항목 없음).", b)

    def test_no_hash_headings_and_no_closing_line(self):
        for b in (bug_body(FULL), bug_log(FULL)):
            self.assertFalse([ln for ln in outbound.neutralise(b, "acme/app").splitlines() if ln.startswith("#")])
            self.assertNotIn("Closes", b)


def _counter(text):
    return collections.Counter(ln for ln in text.splitlines() if ln.strip())


def _esc(layer="plugin-default", returns=0, effort=None, model=None, capped=False, reason=None, m="sonnet", e="high"):
    base = {"model": m, "effort": e, "layer": layer}
    if reason:
        base["reason"] = reason
    return {"base": base, "returns": returns, "raised": {"effort": effort, "model": model}, "capped": capped}


class ModelTable(unittest.TestCase):
    """1.2.0 M8 (B7, decision 12-01 "단계별 [모델·effort] 이유를 작업 일지에"): the work log's 「모델·effort」 fold — one
    row per session attempt from facts.session (model, effort, escalation); the PR body is the same byte for byte."""

    SESSIONS = {"implement": [("claude-sonnet-5-5", "high", _esc()),
                              ("claude-opus-5-5", "high", _esc("leader", 1, reason="high-complexity", m="opus")),
                              ("claude-opus-5-5", "xhigh", _esc("leader", 2, effort=["high", "xhigh"],
                                                                reason="high-complexity", m="opus")),
                              ("claude-opus-5-5", "xhigh", _esc("plan", 3, effort=["high", "xhigh"], capped=True,
                                                                m="opus"))],
                "done-gate": [("claude-opus-5-5", "high", None)]}

    def mutate(self, proc, state, fb, results):
        for step, rows in self.SESSIONS.items():
            kind = "check" if step == "done-gate" else "role"
            fb[step] = [dict(TP.facts(step, n, kind, denials=[]), session=dict(TP.facts(step, n, kind, denials=[])[
                "session"], model=m, effort=e, escalation=x)) for n, (m, e, x) in enumerate(rows, 1)]

    def table(self, log):
        part = log.split(f"<summary>{prbody.MODEL_TITLE}")[1].split("</details>")[0]
        return part, [ln for ln in part.splitlines() if ln.startswith("| `")]

    def test_one_row_per_session_with_its_reason(self):
        part, rows = self.table(bug_log(FULL, mutate=self.mutate))
        self.assertTrue(part.startswith(" — 세션 "), part[:40])
        imp = [r for r in rows if r.startswith("| `implement`")]
        self.assertEqual(imp, [
            "| `implement` | 1 | claude-sonnet-5-5 | high | 없음 | 기본 |",
            "| `implement` | 2 | claude-opus-5-5 | high | 없음 | rerun 답의 `session` · 이유 `high-complexity` |",
            "| `implement` | 3 | claude-opus-5-5 | xhigh | effort high→xhigh | rerun 답의 `session` · 이유 "
            "`high-complexity` · 되돌아옴 2회 — 재시도 상향 |",
            "| `implement` | 4 | claude-opus-5-5 | xhigh | effort high→xhigh · model 상한 | plan-gate 의 "
            "`plan.models` · 이유 기록 없음 (이전 엔진) · 되돌아옴 3회 — 재시도 상향 (더 올릴 단이 없음) |"])
        self.assertIn("| `done-gate` | 1 | claude-opus-5-5 | high | — | 기본 |", rows)
        self.assertIn("기본 아님 3개", part.splitlines()[0])

    def test_after_the_step_history_and_never_in_the_body(self):
        log = bug_log(FULL, mutate=self.mutate)
        self.assertLess(log.index("<summary>단계 이력"), log.index(f"<summary>{prbody.MODEL_TITLE}"))
        self.assertLess(log.index(f"<summary>{prbody.MODEL_TITLE}"), log.index("<summary>엔진 기록"))
        self.assertNotIn(prbody.MODEL_TITLE, bug_body(FULL, mutate=self.mutate))

        def raised(proc, state, fb, results):       # the same facts, every session raised by a leader override
            for v in fb.values():
                for f in prbody._as_list(v):
                    if isinstance(f.get("session"), dict):
                        f["session"].update(model="claude-opus-5-5", effort="xhigh", escalation=_esc(
                            "leader", 3, effort=["high", "xhigh"], model=["sonnet", "opus"], reason="other"))
        self.assertIn("model sonnet→opus", bug_log(FULL, mutate=raised))
        self.assertEqual(bug_body(FULL, mutate=raised), bug_body(FULL))            # the body: byte for byte

    def test_no_session_no_fold(self):
        def none(proc, state, fb, results):
            for v in fb.values():
                for f in prbody._as_list(v):
                    f["session"] = None
        self.assertNotIn(f"<summary>{prbody.MODEL_TITLE}", bug_log(FULL, mutate=none))


class DisclosureList(unittest.TestCase):
    """1.2.0 S6: every line of 「가정과 검토할 결정」 and every 「리뷰어가 볼 것」 candidate is one Disclosure of one list
    (prbody._disclosures); the section renders its listed lines, _review_top picks by rank."""

    def items(self, stage4, log=False):
        got = []
        real = prbody._disclosures

        def spy(*a, **kw):
            got.append(real(*a, **kw))
            return got[-1]
        with mock.patch.object(prbody, "_disclosures", spy):
            text = (bug_log if log else bug_body)(stage4) if stage4 is not None else bug_body(None)
        self.assertEqual(len(got), 1)
        return got[0], text

    def test_the_section_is_the_listed_lines(self):
        items, log = self.items(FULL, log=True)
        section = log.split("**가정과 검토할 결정**\n\n")[1].split("\n\n")[0].splitlines()
        self.assertEqual(section, [d.line for d in items if d.listed])
        for d in items:
            self.assertEqual(d.rank, prbody.DISCLOSURE_RANK[d.kind], d)
            self.assertTrue(d.source)
        self.assertEqual([d.kind for d in items if not d.listed], ["deferred-row", "dismissed"])
        kinds = {d.kind for d in items}
        for k in ("assumption", "major-finding", "verification-changed", "test-change-human", "flaky", "denied-write",
                  "irreversible", "irreversible-lowered"):
            self.assertIn(k, kinds)

    def test_the_body_top_is_picked_from_the_list(self):
        items, body = self.items(FULL)
        self.assertEqual(top(body), prbody._review_top(items))

    def test_stages_1_to_3_have_no_top_only_candidates(self):
        items, _ = self.items(None)
        self.assertTrue(items and all(d.listed for d in items))

    def test_the_recorded_irreversible_detection_keeps_the_1_1_6_rank(self):
        """1.1.6 ranked by the line's words; only the path-rule line ("머지 뒤 되돌리기 어려운 변경") was 1 — S6 keeps
        every byte, D4 decides."""
        items, _ = self.items(FULL)
        self.assertEqual({d.rank for d in items if d.kind.startswith("irreversible")}, {4})
        self.assertEqual(prbody.DISCLOSURE_RANK["irreversible-path-rule"], 1)

    def test_ties_keep_the_1_1_6_order(self):
        """A top-only candidate is numbered from the count of the listed lines that are not assumptions: with two
        assumptions in front, an equal-rank candidate comes between the listed ones (1.1.6's order, kept)."""
        got = prbody._review_top([D("assumption", "- 가정: a"), D("assumption", "- 가정: b"),
                                  D("flaky", "- f1"), D("flaky", "- f2"), D("flaky", "- f3"),
                                  D("dismissed", "- d1", False)])
        self.assertEqual(got[:4], ["1. f1", "2. f2", "3. d1", "4. f3"])
        self.assertEqual(got[4], "5. 분석의 가정 2개 — 틀리면 알려 주세요: a 외 1개")


class NoLineLost(unittest.TestCase):
    """1.1.6: every line of the flat body is in the stage-4 body or its work log (headings of folded sections live in
    their <summary>; the body's own summary / 리뷰어가 볼 것 lines are new)."""

    def check(self, flat, body, log):
        both = _counter(body) + _counter(log)
        lost = _counter(flat) - both
        folded_titles = {f"**{t}**" for t in prbody.FOLD_TITLES.values()}
        empty_body_parts = {"**범위 밖 발견**", "**범위 밖이지만 포함한 수정**", "**분리한 후속 이슈**",
                            prbody.NONE_LINE}           # a body part with nothing in it is left out
        self.assertTrue(set(lost) <= folded_titles | empty_body_parts | {prbody.CHECKLIST_HEADING}, sorted(lost))
        for ln, n in _counter(flat).items():
            if ln.startswith(("|", "- ")) and ln != prbody.NONE_LINE:
                self.assertGreaterEqual(both[ln], n, ln)

    def test_bug_scenario_with_every_section(self):
        for summary in (None, ["what changed"]):
            with self.subTest(summary=summary):
                with mock.patch.object(prbody, "_stage4_body", FLAT):
                    flat = bug_body(FULL, summary=summary)
                self.check(flat, bug_body(FULL, summary=summary), bug_log(FULL, summary=summary))
                self.assertIn("**뮤테이션 실행**", flat)
                self.assertIn("**사람이 기각한 지적**", flat)

    def test_vw4_1938(self):
        self.check(vw4_body(flat=True), vw4_body(), vw4_body(log=True))

    def test_the_flat_join_is_the_stage_3_body(self):
        """The mock above joins the parts as stages 1–3 do: with no stage-4 content it is the stage-3 body."""
        with mock.patch.object(prbody, "_stage4_body", FLAT):
            flat = bug_body({})
        self.assertEqual(flat, bug_body(None))

    def test_every_part_has_a_place(self):
        keys = {v for k, v in vars(prbody).items() if k.startswith("P_")}
        self.assertEqual(keys, set(prbody.STAGE4_TOP) | set(prbody.STAGE4_FOLDS) | {prbody.P_CHECKLIST})
        self.assertEqual(set(prbody.FOLD_TITLES), set(prbody.STAGE4_FOLDS))
        self.assertTrue(set(prbody.BODY_PARTS) <= set(prbody.STAGE4_TOP))


class ReviewReadsTheBody(unittest.TestCase):
    """Q11: `/gld review` (commands/review.md) reads the engine's follow-up and out-of-scope-fix lines from the PR body.
    Every fragment it quotes is one prbody really writes — a renamed line here would leave review blind."""

    REVIEW = os.path.join(os.path.dirname(TP.ENGINE), "commands", "review.md")

    def setUp(self):
        with open(self.REVIEW, encoding="utf-8") as f:
            self.doc = f.read()

    def test_the_follow_up_lines(self):
        made = [{"key": "D1:x", "disposition": "followup", "kind": "test-gap", "number": 77},
                {"key": "D2:y", "disposition": "duplicate", "kind": "bug", "number": 12},
                {"key": "deferred:z", "disposition": "followup", "kind": None, "number": 78},
                {"key": "D3:s", "disposition": "followup", "kind": "security", "number": 79}]
        lines = prbody._followup_lines([], {}, made, False)
        self.assertEqual(lines, ["- G1 · test-gap → 후속 이슈 #77", "- G2 · bug → 기존 이슈 #12에 댓글",
                                 "- 미룬 요구 → 후속 이슈 #78", "- 보안 후속 이슈 #79 — 내용은 이슈에서"])
        for quoted in ("`→ 후속 이슈 #<n>`", "`미룬 요구 → 후속 이슈 #<n>`", "`보안 후속 이슈 #<n>`", "`→ 기존 이슈 #<c>에 댓글`"):
            self.assertIn(quoted, self.doc)
        before = prbody._followup_lines([{"id": "D1"}], {"D1": "followup"}, None, False)
        self.assertTrue(before[0].startswith("- 이 PR 뒤 `create-followups` 단계가 처리합니다"), before)
        self.assertIn("(`이 PR 뒤 \\`create-followups\\` 단계가 처리합니다…`)", self.doc)
        dry = prbody._followup_lines([], {}, [dict(made[0], dry_run=True, number=None)], True)
        self.assertTrue(dry[0].startswith("- dry-run — 만들지 않음"), dry)
        self.assertIn("(dry-run — 만들지 않음)", self.doc)

    def test_a_limit_split_follow_up_line(self):
        """1.2.0 TS1: a limit-reached split's follow-up (key `split:…`) is named as the split's — not `split ·
        limit-split` — and the line before create-followups counts the splits; review.md's `→ 후속 이슈 #<n>` covers it."""
        made = [{"key": "split:0a1b2c3d", "disposition": "followup", "kind": "limit-split", "number": 80}]
        self.assertEqual(prbody._followup_lines([], {}, made, False), ["- 상한에서 나눈 단계 → 후속 이슈 #80"])
        before = prbody._followup_lines([], {}, None, False, splits=2)
        self.assertEqual(len(before), 1)
        self.assertTrue(before[0].startswith("- 이 PR 뒤 `create-followups` 단계가 처리합니다"), before)
        self.assertTrue(before[0].endswith(" · 상한에서 나눈 단계 2건"), before)
        self.assertEqual(prbody._followup_lines([], {}, None, False), [])

    def test_the_section_titles(self):
        b = bug_body(FULL)
        for title in ("분리한 후속 이슈", "범위 밖이지만 포함한 수정", "범위 밖 발견"):
            self.assertIn(f"**{title}**", b)
            self.assertIn(f"`{title}`", self.doc)
        self.assertIn("- F1 · bug · `lib/sheet.dart` — ", b, "the F/D line shape review.md quotes")
        self.assertIn("`- F<n> · <kind> · \\`<where>\\` — …`", self.doc)


class Summary(unittest.TestCase):
    def test_the_leaders_lines_on_top(self):
        b = bug_body(FULL, summary=["Adds the row in `lib/settings.dart`.", "  ", "x " * 400])
        s = b[b.index(prbody.STAGE4_SUMMARY_HEADING):b.index(prbody.STAGE4_CHECKLIST_HEADING)]
        self.assertIn("리더(LLM)가 diff를 읽고 쓴 요약입니다 — 엔진이 확인한 사실이 아닙니다.", s)
        self.assertIn("- Adds the row in `lib/settings.dart`.\n", s)
        self.assertEqual(len([ln for ln in s.splitlines() if ln.startswith("- ")]), 3, "a blank line is not shown "
                         "(the leader's two and the AC line)")
        self.assertTrue(any(ln.endswith("…") and len(ln) <= prbody.SUMMARY_LINE_MAX + 2 for ln in s.splitlines()))
        self.assertIn("＃12 ＠bob", outbound.neutralise(bug_body(FULL, summary=["see #12 @bob"]), "acme/app"))

    def test_without_one_the_engine_facts(self):
        for summary in (None, []):
            b = bug_body(FULL, summary=summary)
            s = b[b.index(prbody.STAGE4_SUMMARY_HEADING):b.index(prbody.STAGE4_CHECKLIST_HEADING)]
            self.assertIn("리더 요약이 없어 엔진이 기록한 사실로 만든 요약입니다.", s)
            self.assertEqual(len([ln for ln in s.splitlines() if ln.startswith("- ")]), 3)
            self.assertIn("- AC 4개 — 리더 판정 met 3 · manual 1", s)
            self.assertNotIn("리더(LLM)", s)

    def test_a_human_approval_after_an_escalate_has_no_leader_verdict_count(self):
        def no_answer(proc, state, fb, results):
            results["done-gate"] = {"note": "not a leader answer"}
        b = bug_body({}, mutate=no_answer)
        self.assertIn("- AC 4개 — 리더 판정 없음", b)


class SummaryRule(L3.Stage3Case):
    def setUp(self):
        super().setUp()
        self.req = L3.dg_request(L3.dg_world(self.tmp))

    def test_one_to_three_lines(self):
        for lines, want in ((["a"], []), (["a", "b", "c"], []), ([], [F.SUMMARY_INVALID.value]),
                            (["a", "b", "c", "d"], [F.SUMMARY_INVALID.value]), (["a", " "], [F.SUMMARY_INVALID.value])):
            with self.subTest(lines=lines):
                self.assertEqual(self.check(self.req, L3.dg(summary=lines)), want)

    def test_a_rerun_may_have_none(self):
        self.assertEqual(self.check(self.req, L3.dg(answer="rerun", step="implement", reason="real-defect", summary=[])), [])
        self.assertEqual(self.check(self.req, L3.dg(answer="rerun", step="implement", reason="real-defect",
                                                    summary=list("abcd"))), [F.SUMMARY_INVALID.value])

    def test_required_by_the_schema_and_told_in_the_task(self):
        self.assertIn("summary", self.schema_of(self.req)["required"])
        answer = L3.dg()
        del answer["summary"]
        self.assertEqual(set(self.check(self.req, answer)), {F.ANSWER_SCHEMA.value})
        from gxengine import instructions
        self.assertIn("**Summary** (`summary`)", instructions.leader_task_text("done-gate", 4))
        self.assertNotIn("summary", instructions.leader_task_text("done-gate", 2))


class Vw4(unittest.TestCase):
    def test_snapshot(self):
        for path, got in ((VW4_SNAP, vw4_body()), (VW4_LOG_SNAP, vw4_body(log=True))):
            if os.environ.get("GLD_UPDATE_SNAPSHOT") == "1":
                with open(path, "w", encoding="utf-8") as f:
                    f.write(got)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(got, f.read(), path)

    def test_the_inputs_are_the_real_pr_1987(self):
        """The flat body of the inputs is PR #1987's text as GitHub has it (neutralised), but for the E3 note fix of
        the plan-gate line (552f68c — the PR was made before it) and the closing line github.create_pr appends."""
        flat = outbound.neutralise(vw4_body(flat=True), "owner/app_a").splitlines()
        plan = [ln for ln in flat if ln.startswith("- check＃1 `plan-gate`")]
        self.assertEqual(len(plan), 1)
        self.assertIn("safety-net 템플릿으로 진행", plan[0])
        self.assertIn("**측정용 사실 경고**: 0건", flat)
        self.assertNotIn(".gld", json.dumps(vw4_inputs()))
        self.assertNotIn("/Users/", json.dumps(vw4_inputs()))

    def test_the_body_is_far_below_githubs_limit(self):
        """GitHub refuses a PR body over 65,536 characters; the engine has no cut of its own. The folds add only
        their wrapper lines."""
        new, flat = vw4_body(), vw4_body(flat=True)
        self.assertLess(len(new) - len(flat), 1200)
        self.assertLess(len(new), 65536 // 4)


if __name__ == "__main__":
    unittest.main()
