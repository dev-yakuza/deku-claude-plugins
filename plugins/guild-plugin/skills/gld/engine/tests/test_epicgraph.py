"""1.1.0 E2 — epicgraph (design/guild/24-redesign/readiness/v110/epic.md §4.4–§4.5): the children of an epic, their
dependency lines, order, cycles, and one child's base. Table-driven; the real bodies are fragments of one-man-company
(omc) and word_app (wa) children read 2026-11-29 (tests/fixtures/epic/: only the parent / dependency lines and a few
lines with numbers that must NOT be read — the repositories are private)."""

import json
import os
import unittest

from gxengine import codes, defaults, epicgraph as G, github, sprintdag as D

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "epic")
B = codes.MemberBlock


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def issue(n, body, **kw):
    return dict({"number": n, "body": body, "labels": [{"name": "guild:child"}]}, **kw)


def facts(n, state="OPEN", reason=None, prs=(), local=None, outcome=None):
    return D.DepFacts(issue=n, issue_state=state, state_reason=reason, prs=list(prs), local=local, outcome=outcome)


def verdict(n, kind):
    """A sibling's sprintdag verdict: merged / open (no PR) / stack (finished, open PR) / stopped."""
    if kind == "merged":
        f = facts(n, "CLOSED", "COMPLETED", prs=[{"number": 900 + n, "state": "MERGED", "head_sha": "a", "base": "main"}])
    elif kind == "stack":
        f = facts(n, prs=[{"number": 900 + n, "state": "OPEN", "head_sha": "b", "base": "main"}],
                  local={"finished": True, "stopped": False, "pr_number": 900 + n})
    elif kind == "stopped":
        f = facts(n, local={"finished": False, "stopped": True, "pr_number": None})
    elif kind == "not-planned":
        f = facts(n, "CLOSED", "NOT_PLANNED")
    else:
        f = facts(n)
    return D.member_state(f)


class ParentLine(unittest.TestCase):
    def test_table(self):
        rows = (
            ("Parent Issue: #158\n\n## 범위", 158),
            ("## 범위\n…\n\nDepends on: #1601\n\nParent Issue: #1578\n", 1578),      # word_app: in the middle
            ("- Parent Issue: #1032\n", 1032),                                        # word_app #1033: a list mark
            ("**Parent Issue:** #7", 7),
            ("  Parent Issue:   #12  (the epic)", 12),
            ("Parent Issue: #1578의 자식", 1578),                                     # a Korean particle after it
            ("슬라이스 1(Parent Issue #900의 다른 child)", None),                    # word_app #902: prose, no colon
            ("see Parent Issue: #5", None),                                           # not at the line start
            ("Parent Issue: #0", None),
            ("Parent Issue: 158", None),
            ("", None), (None, None),
            ("Parent Issue: #3\nParent Issue: #4", 3),                                # the first line
        )
        for body, want in rows:
            with self.subTest(body=body):
                self.assertEqual(G.parent_of(body), want)
                self.assertEqual(github.parent_issue(body), want, "github reads the same key")


class DependencyLine(unittest.TestCase):
    """depends_of(body, issue, parent) — the real variants (the comment names the Issue)."""

    def test_table(self):
        rows = (
            ("Depends on: #1601, #1603, #1604", [1601, 1603, 1604]),                                   # wa #1605
            ("Depends on: #1619, #1615", [1619, 1615]),                                                # wa #1624
            ("Depends on: #521, #522, #524 · **#513**(셀렉터 저장 모델), **#516**(업로드 단계 실저장 — 이게 없으면 "
             "실데이터 E2E 불가)", [521, 522, 524, 513, 516]),                                           # omc #525
            ("Depends on: #519, #520. #154 의존 없음(셀렉터 미사용).", [519, 520]),                    # omc #523
            ("Depends on: #520. 실제 WebView 경로에서의 \"즉시\" 확인은 …", [520]),                     # omc #522
            ("- 선행: #520(실행 모델), #524(성공 판정 정의). #528(후보 id·커밋 계약)과 키 정합 확인.", [520, 524]),  # omc #533
            ("- 선행: #533(체크포인트 원장), #522(판정 불가 표기). 선택적으로 #534(재시도 중 만료 처리).", [533, 522]),
            ("- 선행: #150(완료). #154 의존 없음.", [150]),                                            # omc #519
            ("- 선행: #156·#157(완료). #154 의존 없음(셀렉터는 포트 + Fake).", [156, 157]),            # omc #520
            ("- **Depends on #207** (슬라이스 A — 서버 코어·라우터·미들웨어·lifecycle). A 머지 후 착수.", [207]),  # #208
            ("- Depends on #125 (SQLite/ChangeBus) — done, #128 (AppSettings KV) 확인, #126 (앱 셸) — done.",
             [125, 128, 126]),                                                                          # omc #207
            ("Depends on: #503 (재개 메커니즘이 일시정지 방식에 따라 정해짐), #496. #146(종결 후 재시도 분기)과 같은 "
             "엔진 구간이라 순서를 조율한다.", [503, 496]),                                             # omc #504
            ("Depends on: #448 (백업 내보내기) — 그 PR 머지(또는 스택) 후 진행.", [448]),               # omc #449
            ("depends on: #3 (see v1.2. it moved)", [3]),                    # a period inside parentheses goes on
            ("Depends on: #3 (a. b), #4", [3, 4]),
            ("Depends on: #3, #3, #4", [3, 4]),
            ("Depends on: —", []), ("Depends on: none", []), ("Depends on: 없음 (#154 와 무관)", []),
            ("Depends on: N/A", []), ("Depends on:", []),
            ("Depends on: acme/other#12, #13", [13]),                          # another repository's Issue
            ("Depends on: #7, #42, #9", [9]),                                  # the parent (7) and itself (42) go
        )
        for line, want in rows:
            with self.subTest(line=line):
                self.assertEqual(G.depends_of(f"Parent Issue: #7\n\n## 의존성\n{line}\n", issue=42, parent=7), want)

    def test_only_the_first_line_and_only_line_labels(self):
        rows = (
            ("선행 메모: (#508 또는 #509)가 배선돼 있으면 …\nDepends on: #506", [506]),               # omc #511
            ("- Depends on: #539 (알림 섹션 골격)\n- #161 알림 종류 정의 (선행 필수)", [539]),        # omc #540
            ("Depends on: #2\nDepends on: #3", [2]),
            ("This depends on #5 being merged.", []),                       # prose, no label at the line start
            ("## 의존성\n- 선행: #1\n", [1]),
            ("#902 슬라이스 1이 `guild:done`이어야 착수한다", []),
            ("**Depends on**: #11", [11]),
        )
        for body, want in rows:
            with self.subTest(body=body):
                self.assertEqual(G.depends_of(body, issue=42, parent=7), want)

    def test_the_real_fragments(self):
        rows = (("omc-525.md", 525, 158, [521, 522, 524, 513, 516]),
                ("omc-533.md", 533, 159, [520, 524]),
                ("wa-1605.md", 1605, 1578, [1601, 1603, 1604]),
                ("wa-1624.md", 1624, 1405, [1619, 1615]))
        for name, n, parent, want in rows:
            with self.subTest(name=name):
                body = fixture(name)
                self.assertEqual(G.parent_of(body), parent)
                self.assertEqual(G.depends_of(body, issue=n, parent=parent), want)
        self.assertNotIn(515, G.depends_of(fixture("omc-525.md")), "an AC's number is no dependency")
        self.assertNotIn(1215, G.depends_of(fixture("wa-1624.md")), "nor a note's")


class Children(unittest.TestCase):
    def test_the_filter(self):
        items = [issue(3, "Parent Issue: #1\nDepends on: #2, #9"),
                 issue(2, "Parent Issue: #1"),
                 issue(4, "Parent Issue: #10"),                                           # another epic's
                 issue(5, "Parent Issue: #1", pull_request={"url": "x"}),                 # a pull request
                 issue(6, "Parent Issue: #1", labels=[{"name": "type:feature"}]),         # no guild:child
                 {"number": 7, "body": "- Parent Issue: #1"},                              # labels not given: kept
                 issue(8, "Parent Issue: #1", labels=["GUILD:Child"]),                     # names, GitHub's compare
                 issue(1, "Parent Issue: #1"),                                             # the parent itself
                 issue(2, "Parent Issue: #1")]                                             # the same page twice
        got = G.children_of(1, items)
        self.assertEqual([c.issue for c in got], [2, 3, 7, 8])
        self.assertEqual(got[1], G.Child(3, [2, 9], siblings=[2], outside=[9]))

    def test_one_number_two_bodies_is_unreadable(self):
        with self.assertRaises(G.EpicGraphError) as cm:
            G.children_of(1, [issue(2, "Parent Issue: #1"), issue(2, "Parent Issue: #1\nDepends on: #3")])
        self.assertIn("#2", str(cm.exception))

    def test_none(self):
        self.assertEqual(G.children_of(1, []), [])
        self.assertEqual(G.children_of(1, [issue(2, "no parent line")]), [])


def kids(*rows):
    """Children from (issue, [sibling deps]) rows."""
    return [G.Child(n, deps, siblings=deps) for n, deps in rows]


class Order(unittest.TestCase):
    def test_table(self):
        rows = (
            (kids((1, [])), [1]),
            (kids((3, []), (2, []), (1, [])), [1, 2, 3]),                          # number order (0.98.7)
            (kids((1, [2]), (2, [])), [2, 1]),
            (kids((10, []), (11, [10]), (12, [10]), (13, [11, 12])), [10, 11, 12, 13]),
            (kids((5, [9]), (9, []), (6, [])), [6, 9, 5]),                         # the lower ready number first
            (kids((1601, []), (1602, [1601]), (1603, [1602]), (1604, [1603]), (1605, [1601, 1603, 1604]),
                  (1606, [1601])), [1601, 1602, 1603, 1604, 1605, 1606]),
            ([], []),
        )
        for children, want in rows:
            with self.subTest(want=want):
                self.assertEqual(G.order(children), want)

    def test_a_cycle_names_its_issues(self):
        rows = (
            (kids((1, [2]), (2, [1])), "#1, #2"),
            (kids((1, [3]), (2, [1]), (3, [2]), (4, [3]), (5, [])), "#1, #2, #3"),   # #4 only waits on it
            (kids((1, [2]), (2, [1]), (3, [4]), (4, [3])), "#1, #2, #3, #4"),
        )
        for children, names in rows:
            with self.subTest(names=names), self.assertRaises(G.EpicGraphError) as cm:
                G.order(children)
            self.assertEqual(str(cm.exception), f"the children's dependencies contain a cycle: {names}")


class Hash(unittest.TestCase):
    def test_hash(self):
        a = [G.Child(2, [1, 9], [1], [9]), G.Child(1)]
        h = G.children_hash(a)
        self.assertEqual(len(h), defaults.EPIC_HASH_LEN)
        self.assertEqual(G.children_hash(list(reversed(a))), h, "input order does not count")
        self.assertNotEqual(G.children_hash([G.Child(2, [1], [1], []), G.Child(1)]), h, "an outside dependency does")
        self.assertNotEqual(G.children_hash(a + [G.Child(3)]), h, "a new child does")


class Roster(unittest.TestCase):
    CHILDREN = [G.Child(2, [9], [], [9]), G.Child(3, [2], [2], [])]

    def test_table(self):
        m = defaults.EPIC_ROSTER_MARKER
        rows = (
            ("a plain comment #2 #3", None),
            (f"{m}\n| 1 | #2 | … | — |\n| 2 | #3 | … | #2 |", None),
            (f"{m}\n| #2 | dep #9 |\n| #3 |\nparent #1", None),               # dependencies and the parent are named
            (f"{m}\n| #2 |", "not in it: #3"),
            (f"{m}\n| #2 | #3 | #4 |", "in it but no child: #4"),
        )
        for text, want in rows:
            with self.subTest(text=text):
                got = G.roster_warning(self.CHILDREN, G.roster_numbers(text), parent=1)
                if want is None:
                    self.assertIsNone(got)
                else:
                    self.assertIn(want, got)
                    self.assertIn("the engine follows the children found", got)


class Chain(unittest.TestCase):
    def test_chain(self):
        chain = {1: None, 2: 1, 3: 2, 4: None}
        self.assertEqual(G.stack_chain(3, chain), [2, 1])
        self.assertEqual(G.stack_chain(1, chain), [])
        with self.assertRaises(KeyError):
            G.stack_chain(5, chain)
        with self.assertRaises(G.EpicGraphError):
            G.stack_chain(1, {1: 2, 2: 1})


class Decide(unittest.TestCase):
    """decide(child, outside facts, sibling verdicts, chain, default branch, stack reason)."""
    SQUASH, CONFIG, NO = codes.StackReason.SQUASH_SYNC.value, codes.StackReason.CONFIG.value, None

    def run_one(self, siblings=(), outside=None, chain=None, reason=SQUASH, child=50):
        outside = outside or {}
        c = G.Child(child, [s for s, _ in siblings] + list(outside), [s for s, _ in siblings], list(outside))
        return G.decide(c, outside, {s: verdict(s, k) for s, k in siblings}, chain or {}, "main", reason)

    def assertBase(self, d, branch, stacked_on=None, draft=False):
        self.assertIsNone(d.block, d.note)
        self.assertEqual((d.choice.branch, d.choice.stacked_on, d.choice.draft), (branch, stacked_on, draft))

    def assertBlock(self, d, block, cause):
        self.assertIsNone(d.choice)
        self.assertEqual((d.block, d.cause), (block, cause), d.note)
        self.assertTrue(d.note)

    def test_outside(self):
        rows = (
            ({9: ("CLOSED", "COMPLETED")}, None, None),
            ({9: ("OPEN", None)}, B.DEP_NOT_DONE.value, 9),
            ({9: ("CLOSED", None)}, B.DEP_NOT_DONE.value, 9),
            ({9: (None, None)}, B.DEP_NOT_DONE.value, 9),                    # not an Issue here: waits
            ({9: ("CLOSED", "NOT_PLANNED")}, B.DEP_NOT_PLANNED.value, 9),
            ({8: ("CLOSED", "COMPLETED"), 9: ("OPEN", None), 7: ("OPEN", None)}, B.DEP_NOT_DONE.value, 7),
        )
        for outside, block, cause in rows:
            with self.subTest(outside=outside):
                d = self.run_one(outside=outside)
                if block is None:
                    self.assertBase(d, "main")
                else:
                    self.assertBlock(d, block, cause)

    def test_outside_comes_first_and_never_stacks(self):
        d = self.run_one(siblings=[(1, "stack")], outside={9: ("OPEN", None)}, chain={1: None})
        self.assertBlock(d, B.DEP_NOT_DONE.value, 9)
        self.assertIn("no stack on it", d.note)

    def test_siblings(self):
        rows = (
            ([], "main", None, False),
            ([(1, "merged"), (2, "merged")], "main", None, False),
            ([(1, "open")], B.DEP_NOT_DONE.value, 1, None),
            ([(1, "merged"), (2, "stopped")], B.DEP_STOPPED.value, 2, None),
            ([(1, "not-planned")], B.DEP_NOT_PLANNED.value, 1, None),
            ([(2, "open"), (1, "stopped")], B.DEP_STOPPED.value, 1, None),     # the lowest blocked number
            ([(1, "merged"), (2, "stack")], "gld/2", 2, True),
        )
        for sibs, want, cause, draft in rows:
            with self.subTest(sibs=sibs):
                d = self.run_one(siblings=sibs, chain={s: None for s, _ in sibs})
                if want.startswith(("main", "gld/")):
                    self.assertBase(d, want, cause, draft)
                else:
                    self.assertBlock(d, want, cause)

    def test_one_stack_by_reason(self):
        rows = ((self.SQUASH, ("gld/1", 1, True)), (codes.StackReason.HUMAN_OVERRIDE.value, ("gld/1", 1, True)),
                (self.CONFIG, ("gld/1", 1, False)), (codes.StackReason.MERGE_COMMIT_FORBIDDEN.value, None),
                (self.NO, None))
        for reason, want in rows:
            with self.subTest(reason=reason):
                d = self.run_one(siblings=[(1, "stack")], chain={1: None}, reason=reason)
                if want is None:
                    self.assertBlock(d, B.DEP_UNMERGED.value, 1)
                else:
                    self.assertBase(d, *want)

    def test_several_unmerged_need_one_stack_top(self):
        rows = (
            # omc #523: #519 and #520 both unmerged, neither on the other → no top (one merges first)
            ([(519, "stack"), (520, "stack")], {519: None, 520: None}, None),
            # #523 once #519 is merged: one left → it
            ([(519, "merged"), (520, "stack")], {520: None}, 520),
            # #520 stacked on #519: #520 holds #519 → on #520
            ([(519, "stack"), (520, "stack")], {519: None, 520: 519}, 520),
            # a chain 3 → 2 → 1, the child needs 1 and 3: 3 holds 1 → on 3, but that is PR 4
            ([(1, "stack"), (3, "stack")], {1: None, 2: 1, 3: 2}, "deep"),
            # two tops can't happen in a chain; a fork does: 2 → 1, 3 → 1, the child needs 2 and 3
            ([(2, "stack"), (3, "stack")], {1: None, 2: 1, 3: 1}, None),
        )
        for sibs, chain, want in rows:
            with self.subTest(sibs=sibs, chain=chain):
                d = self.run_one(siblings=sibs, chain=chain)
                if want is None:
                    self.assertEqual(d.block, B.DEP_UNMERGED.value, d)
                    self.assertIn("not in one stack", d.note)
                elif want == "deep":
                    self.assertBlock(d, B.DEP_UNMERGED.value, 3)
                    self.assertIn("PR 4 of one stack (at most 3)", d.note)
                else:
                    self.assertBase(d, f"gld/{want}", want, True)

    def test_the_depth_cap(self):
        """PR 1 on main, PR 2 on it, PR 3 on that — the fourth waits (EPIC_STACK_MAX_DEPTH 3)."""
        self.assertEqual(defaults.EPIC_STACK_MAX_DEPTH, 3)
        self.assertBase(self.run_one(siblings=[(1, "stack")], chain={1: None}), "gld/1", 1, True)        # PR 2
        self.assertBase(self.run_one(siblings=[(2, "stack")], chain={1: None, 2: 1}), "gld/2", 2, True)  # PR 3
        self.assertBlock(self.run_one(siblings=[(3, "stack")], chain={1: None, 2: 1, 3: 2}),
                         B.DEP_UNMERGED.value, 3)                                                          # PR 4

    def test_word_app_1605(self):
        """#1605 depends on #1601, #1603, #1604 (#1604 → #1603 → #1602 → #1601): one stack top, but deep."""
        c = G.children_of(1578, [issue(1605, fixture("wa-1605.md"))] +
                          [issue(n, f"Parent Issue: #1578\nDepends on: #{n - 1}") for n in (1602, 1603, 1604)] +
                          [issue(1601, "Parent Issue: #1578")])[-1]
        self.assertEqual((c.issue, c.siblings, c.outside), (1605, (1601, 1603, 1604), ()))
        stack = {n: verdict(n, "stack") for n in (1601, 1603, 1604)}
        chain = {1601: None, 1602: 1601, 1603: 1602, 1604: 1603}
        d = G.decide(c, {}, stack, chain, "main", self.SQUASH)
        self.assertBlock(d, B.DEP_UNMERGED.value, 1604)
        merged = {**stack, 1601: verdict(1601, "merged")}
        d = G.decide(c, {}, merged, {1602: None, 1603: 1602, 1604: 1603}, "main", self.SQUASH)
        self.assertBlock(d, B.DEP_UNMERGED.value, 1604)                    # still PR 4 (1602, 1603, 1604, it)
        d = G.decide(c, {}, merged, {1603: None, 1604: 1603}, "main", self.SQUASH)
        self.assertBase(d, "gld/1604", 1604, True)                         # PR 3 once #1601 and #1602 are merged

    def test_word_app_1624(self):
        """#1624: #1619 a sibling, #1615 a child of another epic (#1386) — waits for its merge, no stack."""
        c = G.children_of(1405, [issue(1624, fixture("wa-1624.md")), issue(1619, "Parent Issue: #1405")])[-1]
        self.assertEqual((c.siblings, c.outside), ((1619,), (1615,)))
        d = G.decide(c, {1615: ("OPEN", None)}, {1619: verdict(1619, "merged")}, {}, "main", self.SQUASH)
        self.assertBlock(d, B.DEP_NOT_DONE.value, 1615)
        d = G.decide(c, {1615: ("CLOSED", "COMPLETED")}, {1619: verdict(1619, "merged")}, {}, "main", self.SQUASH)
        self.assertBase(d, "main")

    def test_a_decision_is_one_thing(self):
        with self.assertRaises(ValueError):
            G.Decision()
        with self.assertRaises(ValueError):
            G.Decision(choice=D.BaseChoice("main"), block=B.DEP_NOT_DONE.value)
        with self.assertRaises(ValueError):
            G.Decision(block="no-such-block")


class RealEpics(unittest.TestCase):
    """epic.md §6-2: the expected `epic check` answers on the 11-29 data (no pull request, no engine record: every
    open sibling is dep-not-done) — what may start now, and what each waiting child waits for."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(FIX, "children.json"), encoding="utf-8") as f:
            cls.doc = json.load(f)

    def check(self, repo, parent):
        r = self.doc["repos"][repo]
        state = {c["number"]: (c["state"], c["state_reason"]) for c in r["children"]}
        state.update({int(k): tuple(v) for k, v in r["others"].items()})
        children = G.children_of(parent, r["children"])
        G.order(children)
        out = {}
        for c in children:
            if state[c.issue][0] == "CLOSED":
                continue
            vs = {s: D.member_state(facts(s, *state[s])) for s in c.siblings}
            d = G.decide(c, {n: state.get(n, (None, None)) for n in c.outside}, vs, {}, "main", "squash-sync")
            out[c.issue] = "start" if d.choice else (d.block, d.cause)
        return out

    def test_expected(self):
        W = B.DEP_NOT_DONE.value
        rows = (
            ("omc", 154, {515: "start", 516: (W, 515), 517: (W, 515), 518: (W, 517)}),
            ("omc", 158, {519: "start", 520: "start", 521: (W, 520), 522: (W, 520), 523: (W, 519), 524: (W, 523),
                          525: (W, 516), 526: (W, 516), 527: (W, 519), 528: (W, 524), 529: (W, 518)}),
            ("omc", 159, {533: (W, 520), 534: (W, 520), 535: (W, 522), 536: (W, 519), 537: (W, 525)}),
            ("omc", 213, {576: "start", 577: "start"}),
            ("omc", 216, {578: "start", 579: "start", 580: (W, 579), 581: (W, 580), 582: (W, 581)}),
            ("wa", 1578, {1601: "start", 1602: (W, 1601), 1603: (W, 1602), 1604: (W, 1603), 1605: (W, 1601),
                          1606: (W, 1601), 1607: (W, 1606), 1608: (W, 1606), 1609: (W, 1608)}),
            ("wa", 1405, {1619: "start", 1620: (W, 1619), 1621: (W, 1619), 1622: (W, 1620), 1623: (W, 1619),
                          1624: (W, 1615)}),
        )
        for repo, parent, want in rows:
            with self.subTest(epic=f"{repo} #{parent}"):
                self.assertEqual(self.check(repo, parent), want)

    def test_every_open_epic_has_an_order(self):
        for repo, r in self.doc["repos"].items():
            for p in r["parents"]:
                with self.subTest(epic=f"{repo} #{p}"):
                    children = G.children_of(p, r["children"])
                    self.assertTrue(children)
                    self.assertEqual(sorted(G.order(children)), [c.issue for c in children])

    def test_the_cross_epic_dependencies(self):
        r = self.doc["repos"]["omc"]
        c525 = {c.issue: c for c in G.children_of(158, r["children"])}[525]
        self.assertEqual((c525.siblings, c525.outside), ((521, 522, 524), (513, 516)))
        c523 = {c.issue: c for c in G.children_of(158, r["children"])}[523]
        self.assertEqual(c523.outside, (), "#154 의존 없음 is no dependency")


if __name__ == "__main__":
    unittest.main()
