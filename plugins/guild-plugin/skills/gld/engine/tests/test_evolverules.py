"""1.2.0 E2 — `engine.py evolve rules` (gxengine/evolverules.py): every prose rule bullet of a repository with the
issues it cites, duplicates across files and already-enforced clues — clues only, read only.

Small fake repositories pin each part (issue numbers, bullets and their sections, duplicates, the checks' names and
the clues); the word_app sample (tests/fixtures/evolverules/word_app-sample.json — every rule bullet of word_app that
cites an issue, at its own line) pins the single-evidence rules plan-e-3 §0 counted (about 13 — 13 issues, plus
PR #940 the count missed).
"""

import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import unittest

from gxengine import cli, evolverules as ER
from tests.helpers.gitrepo import git_env, run_git

SKILL = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOC = os.path.join(SKILL, "commands", "engine", "evolve.md")
SAMPLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "evolverules", "word_app-sample.json")
EVOLVE33 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "evolverules", "word_app-evolve33.json")
GUILD = "chore(guild): evolve #1 — 1 changes applied"        # 1.2.0 EV1: a commit Guild made


def write(root, files):
    for rel, text in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)


def tree(root):
    out = {}
    for d, _, files in os.walk(root):
        for n in files:
            p = os.path.join(d, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, root)] = hashlib.sha256(f.read()).hexdigest()
    return out


class Repo(unittest.TestCase):
    """A git checkout: 1.2.0 EV1 judges only the rules Guild's commits wrote, so `rules` commits as Guild."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        self.env = git_env(self.tmp)
        run_git(self.repo, "init", "-q", env=self.env)

    def commit(self, files, subject=GUILD):
        write(self.repo, files)
        run_git(self.repo, "add", "-A", env=self.env)
        run_git(self.repo, "commit", "-q", "--allow-empty", "-m", subject, env=self.env)

    def rules(self, files, subject=GUILD):
        self.commit(files, subject)
        return ER.collect(self.repo)

    def at(self, rep, rel, line):
        return next(r for r in rep["rules"] if r["file"] == rel and r["line"] == line)


class Issues(unittest.TestCase):
    def test_issue_and_pr_numbers_but_not_evolve_rounds_criteria_or_code(self):
        cases = {
            "근거: #936·#938 — 두 사례": [936, 938],
            "PR #940 리뷰에서 확인, PR#968 도": [940, 968],
            "(#1143 — evolve #19, 2026-10-08 — evidence: ground-truth #1143 human)": [1143],
            "evolve #17~#19 윈도와 이후 캡처에서 (#1466·#1481)": [1466, 1481],
            "evolve #20 (2026-10-09).": [],
            "`AC #3` 와 AC #4 는 기준 번호다": [],
            "제목에 `(#123)`, `(#123, #456)` 를 붙이지 않는다 — `Closes #123`": [],
            "#1026→#1085, #1061→#1063": [1026, 1061, 1063, 1085],
            "`Sprint: #<tracker>` 가 있으면 &#123; 와 a#1 은 아니다": [],
            # 1.2.0 E5c (word_app evolve #33, leader.md line 69): a Korean particle or a mark after the number
            "(근거: 사람이 이슈 #1094로 직접 제안 — #1068에서 `skeleton.md` §2와 …)": [1068, 1094],
            "#936의 사례와 #938은, #940·#941」 #942) #943。": [936, 938, 940, 941, 942, 943],
            "#12a 와 #3_ 와 #45b6 은 번호가 아니다 — evolve #33로": [],
        }
        for text, want in cases.items():
            with self.subTest(text=text):
                self.assertEqual(ER.issues_of(text), want)


class IssueRefs(unittest.TestCase):
    def test_a_single_evidence_basis_may_name_its_case_with_a_particle(self):
        from gxengine import evolvesig as ES
        for ref, ok in (("#1094로 사람이 요청", True), ("PR #940에서", True), ("#994·#995", True),
                        ("#12a", False), ("근거 없음", False)):
            with self.subTest(ref=ref):
                self.assertEqual(bool(ES.ISSUE_REF_RE.search(ref)), ok)


class Bullets(unittest.TestCase):
    TEXT = "\n".join([
        "# Developer",                                       # 1
        "<!-- guild:persona:start -->",                      # 2
        "**무엇을 중요시하나**",                                # 3
        "- 최소·명확한 구현.",                                  # 4
        "<!-- guild:persona:end -->",                        # 5
        "## 프로젝트 특화",                                     # 6
        "- 스택: Flutter",                                     # 7
        "  - import 순서: dart: → 외부 패키지",                   # 8
        "1. 첫째 단계는",                                       # 9
        "   이어지는 줄 (#77)",                                 # 10
        "",                                                  # 11
        "```",                                               # 12
        "- 코드 안의 줄은 규칙이 아니다",                          # 13
        "```",                                               # 14
        "| - | 표 줄 |",                                       # 15
        "## 역할 습관",                                         # 16
        "<!-- guild:persona:habits -->",                     # 17
        "- **execute**: 습관 (근거: #5)",                       # 18
        "## 다음 절",                                          # 19
        "- 끝",                                               # 20
    ])

    def test_each_bullet_with_its_line_depth_section_block_and_continuation(self):
        rules = ER.parse_rules("a.md", self.TEXT)
        got = [(r["line"], r["end_line"], r["depth"], r["section"], r["block"]) for r in rules]
        self.assertEqual(got, [(4, 4, 0, "무엇을 중요시하나", "persona"), (7, 7, 0, "프로젝트 특화", None),
                               (8, 8, 1, "프로젝트 특화", None), (9, 10, 0, "프로젝트 특화", None),
                               (18, 18, 0, "역할 습관", "habits"), (20, 20, 0, "다음 절", None)])
        self.assertEqual(rules[3]["text"], "첫째 단계는 이어지는 줄 (#77)")


class Duplicates(Repo):
    SAME = "새 골든 테스트에는 golden 태그가 필수다 — 태그가 없으면 qa 가 기준 이미지를 지운다"

    def test_alike_rules_of_different_files_group_and_the_same_file_does_not(self):
        rep = self.rules({
            "CLAUDE.md": f"- {self.SAME}\n- 전혀 다른 문장으로 쓴 규칙 하나\n",
            ".claude/agents/tester.md": f"- **{self.SAME}.**\n- {self.SAME}!\n",
            ".claude/agents/qa.md": "- 릴리스 노트는 세 언어 파일을 함께 바꾼다\n- 릴리스 노트는 세 언어 파일을 함께 바꾼다\n",
        })
        self.assertEqual(len(rep["duplicates"]), 1)
        g = rep["duplicates"][0]
        self.assertEqual(g["group"], "dup-1")
        self.assertEqual(g["where"], ["CLAUDE.md:1", ".claude/agents/tester.md:1", ".claude/agents/tester.md:2"])
        self.assertEqual(g["jaccard_max"], 1.0)
        self.assertEqual(self.at(rep, "CLAUDE.md", 1)["duplicate_group"], "dup-1")
        self.assertIsNone(self.at(rep, ".claude/agents/qa.md", 1)["duplicate_group"])     # same file only
        self.assertEqual((rep["counts"]["duplicate_groups"], rep["counts"]["rules_in_duplicates"]), (1, 3))

    def test_a_short_rule_inside_a_long_one_is_a_duplicate_by_containment(self):
        short = self.SAME + ", 헬퍼를 거치면 부르는 쪽에 태그를 단다"
        long = short + ". 골든 PNG 삭제 diff 가 보이면 커밋하지 말고 태그 누락부터 찾는다 — update goldens 는 태그와 무관하게 " \
                       "통과해 누락이 안 보이지만 qa 실행은 태그 없는 골든의 기준 이미지를 지운다"
        rep = self.rules({"CLAUDE.md": f"- {short}\n", ".claude/agents/tester.md": f"- {long}\n"})
        pair = rep["duplicates"][0]["pairs"][0]
        self.assertLess(pair["jaccard"], ER.DUP_JACCARD)
        self.assertGreaterEqual(pair["containment"], ER.DUP_CONTAINMENT)


class Enforcers(Repo):
    FILES = {
        ".claude/guild/config.json": json.dumps({"commands": {
            "release-notes-length": {"cmd": "export X=1; bash scripts/verify_release_notes_length.sh"},
            "test": {"cmd": "flutter test $(find test -name '*_test.dart')"},
            "ac-format": {}}}),
        ".claude/guild/gates/rules/test-naming.md": "# Rule\nstatus: confirmed\n",
        ".claude/guild/gates/rules/secrets.md": "# Rules\nstatus: draft\n",
        "test/helpers/golden_tag_guard_test.dart": "",
        "test/widgets/plain_test.dart": "",
        "analysis_options.yaml": "include: x.yaml\nanalyzer:\n  exclude:\n    - build/**\n  errors:\n"
                                 "    avoid_print: warning\nlinter:\n  rules:\n    - prefer_single_quotes\n"
                                 "    - directives_ordering\n",
        "lefthook.yml": "pre-commit:\n  parallel: true\n  commands:\n    flutter:\n      run: flutter test\n"
                        "    remark:\n      exclude:\n        - '.claude/**'\n      run: npx remark\n"
                        "    timezone_test_wiring:\n      run: bash scripts/check_timezone_test_wiring.sh\n",
        ".github/workflows/validate_pr.yml": "",
    }

    def test_every_check_by_name_and_kind(self):
        rep = self.rules(dict(self.FILES, **{"CLAUDE.md": "- x\n"}))
        got = {(e["kind"], e["name"]) for e in rep["enforcers"]}
        self.assertEqual(got, {
            ("command", "release-notes-length"), ("command", "test"), ("command", "ac-format"),
            ("script", "scripts/verify_release_notes_length.sh"), ("script", "scripts/check_timezone_test_wiring.sh"),
            ("gate-rule", "test-naming"), ("gate-rule", "secrets"),
            ("guard-test", "test/helpers/golden_tag_guard_test.dart"),
            ("lint", "prefer_single_quotes"), ("lint", "directives_ordering"), ("lint", "avoid_print"),
            ("lefthook", "flutter"), ("lefthook", "remark"), ("lefthook", "timezone_test_wiring"),
            ("ci", "validate_pr")})                       # no `*_test.dart`, no lefthook `exclude` / `run`
        gates = {e["name"]: e["status"] for e in rep["enforcers"] if e["kind"] == "gate-rule"}
        self.assertEqual(gates, {"test-naming": "confirmed", "secrets": "draft"})
        builtin = {e["name"]: e["builtin"] for e in rep["enforcers"] if e["kind"] == "command"}
        self.assertEqual(builtin, {"release-notes-length": False, "test": False, "ac-format": True})
        self.assertEqual(rep["counts"]["enforcers"], {"command": 3, "script": 2, "gate-rule": 2, "guard-test": 1,
                                                      "lint": 3, "lefthook": 3, "ci": 1})
        self.assertEqual(rep["sources"], {"config": "read", "authored": "git"})

    def test_no_config_is_missing_and_a_bad_one_failed(self):
        self.assertEqual(self.rules({"CLAUDE.md": "- x\n"})["sources"]["config"], "missing")
        rep = self.rules({".claude/guild/config.json": "{"})
        self.assertTrue(rep["sources"]["config"].startswith("failed"))

    def test_a_rule_names_a_check_by_its_name_or_every_word_and_a_one_word_name_only_as_code(self):
        rep = self.rules(dict(self.FILES, **{"CLAUDE.md": "\n".join([
            "- 릴리스 노트는 `scripts/verify_release_notes_length.sh` 로 500자를 확인한다",
            "- 새 골든 테스트에는 `tags: ['golden']` 필수 (golden tag)",
            "- import 는 directives_ordering 순서로",
            "- Flutter 3.44 를 쓴다, flutter analyze 도 돈다",
            "- 커밋 전에 `flutter` 훅이 돈다",
            "- 이름에 test-naming 을 지킨다",
            "- PR 제목은 CI validate_pr 가 본다",
            "- 시크릿(secrets)을 커밋하지 않는다",
        ]) + "\n"}))
        names = {r["line"]: [(e["kind"], e["name"], e["by"]) for e in r["enforced_by"]] for r in rep["rules"]}
        self.assertEqual(names[1], [("command", "release-notes-length", "words"),      # its words, in the path
                                    ("script", "scripts/verify_release_notes_length.sh", "name")])
        self.assertEqual(names[2], [("guard-test", "test/helpers/golden_tag_guard_test.dart", "words")])
        self.assertEqual(names[3], [("lint", "directives_ordering", "name")])
        self.assertEqual(names[4], [])                                       # Flutter, the word
        self.assertEqual(names[5], [("lefthook", "flutter", "name")])        # `flutter`, the hook
        self.assertEqual(names[6], [("gate-rule", "test-naming", "name")])
        self.assertEqual(names[7], [("ci", "validate_pr", "name")])
        self.assertEqual(names[8], [])                                       # secrets, the word
        self.assertEqual(rep["counts"]["enforced_clue"], 6)


class WordAppSample(Repo):
    """plan-e-3 §0: about 13 rules rest on one case (copies in several files) — the sample's single-evidence rules."""

    # 1.2.0 E5c: #1092 left — leader.md line 69 cites it with #1094로 and #1068에서 (word_app evolve #33 kept that rule:
    # the human asked for it in #1094), so it is no single-evidence rule.
    SURVEY = {961, 971, 989, 995, 1105, 1117, 1131, 1143, 1157, 1480, 1485, 1882}

    def setUp(self):
        super().setUp()
        with open(SAMPLE, encoding="utf-8") as f:
            self.rep = self.rules(json.load(f)["files"])

    def test_the_survey_s_thirteen_issues_are_single_evidence_and_pr_940_too(self):
        single = {s["issue"]: s["where"] for s in self.rep["single_evidence"]}
        self.assertEqual(set(single), self.SURVEY | {940})
        self.assertEqual(single[1480], [".claude/agents/leader.md:74", ".claude/agents/security.md:48",
                                        ".claude/guild/roles/leader.md:55",
                                        ".claude/guild/roles/requirements-engineer.md:93"])
        self.assertEqual(single[940], ["docs/standards/conventions.md:32"])
        self.assertEqual(self.rep["counts"]["single_evidence"], 20)
        self.assertEqual(self.rep["counts"]["single_evidence_issues"], 13)
        leader = self.at(self.rep, ".claude/agents/leader.md", 69)
        self.assertEqual((leader["issues"], leader["single_evidence"]), ([1068, 1092, 1094], False))

    def test_an_evolve_round_is_not_a_case_and_many_cases_are_not_single(self):
        golden = self.at(self.rep, ".claude/agents/developer.md", 48)                 # "#1143 — evolve #19"
        self.assertEqual((golden["issues"], golden["single_evidence"]), ([1143], True))
        habit = self.at(self.rep, ".claude/agents/developer.md", 52)                  # #936·#938·#1131 …
        self.assertFalse(habit["single_evidence"])
        self.assertGreater(habit["issue_count"], 5)
        self.assertEqual(habit["block"], "habits")
        self.assertEqual(self.rep["counts"]["with_issues"], 45)

    def test_already_enforced_clues_of_the_sample(self):
        golden = self.at(self.rep, ".claude/agents/developer.md", 48)
        self.assertEqual([e["name"] for e in golden["enforced_by"]], ["test/helpers/golden_tag_guard_test.dart"])
        qa = self.at(self.rep, ".claude/agents/qa.md", 43)
        self.assertEqual({e["kind"] for e in qa["enforced_by"]}, {"command", "script", "lefthook"})


class Authored(Repo):
    """1.2.0 EV1 (word_app evolve #33): evolve judges only the rules Guild wrote — a human's rule is on no list."""

    RULE = "- 결제를 죄책감으로 유도하지 않는다 (#1999)\n"
    CLUE = "- 커밋 전에 `flutter` 훅이 돈다 (#7)\n"
    HOOK = {"lefthook.yml": "pre-commit:\n  commands:\n    flutter:\n      run: flutter test\n"}

    def test_each_kind_of_guild_commit_is_guild_s(self):
        cases = [("chore(guild): harness 0.64.0", {}),                        # a harness commit
                 ("chore: evolve ＃33 — 규칙 축소 (6건) (#2178)", {}),          # an evolve run, squashed
                 ("docs: evolve #34 — 2 changes applied", {}),
                 ("feat: 하네스 초기화", {ER.repoconfig.CONFIG_PATH: "{}\n"}),   # Guild's init: adds the settings
                 ("fix: PR 제목 검증 (#1552)", {"docs/specs/1009/qa-report.md": "x\n"})]   # a Guild Issue run
        for n, (subject, extra) in enumerate(cases, 1):
            rep = self.rules(dict(extra, **{f"docs/standards/s{n}.md": f"- 규칙 {n} 하나뿐인 근거 (#{n})\n"}), subject)
            r = self.at(rep, f"docs/standards/s{n}.md", 1)
            self.assertEqual((r["authored"], r["single_evidence"]), ("guild", True), subject)

    def test_a_human_s_commit_puts_its_rule_on_no_list_and_counts_it(self):
        self.commit(dict(self.HOOK, **{"CLAUDE.md": "- 다른 규칙\n"}))
        rep = self.rules({"CLAUDE.md": "- 다른 규칙\n" + self.RULE + self.CLUE,
                          ".claude/agents/dev.md": self.RULE}, "docs: 원칙을 넣는다")
        for rel, line in (("CLAUDE.md", 2), ("CLAUDE.md", 3), (".claude/agents/dev.md", 1)):
            r = self.at(rep, rel, line)
            self.assertEqual((r["authored"], r["single_evidence"], r["enforced_by"], r["duplicate_group"]),
                             ("human", False, [], None), (rel, line))
            self.assertRegex(r["authored_why"], r"^[0-9a-f]{12} docs: 원칙을 넣는다$")
        self.assertEqual(self.at(rep, "CLAUDE.md", 1)["authored"], "guild")
        c = rep["counts"]
        self.assertEqual((c["single_evidence"], c["enforced_clue"], c["duplicate_groups"], c["human_excluded"]),
                         (0, 0, 0, 3))
        self.assertEqual(rep["single_evidence"], [])
        self.assertIn("| 사람 저작 제외 | 3 |", ER.to_markdown(rep))
        self.assertIn("human-authored excluded 3", ER.to_text(rep))

    def test_the_charter_is_the_human_s_whoever_committed_it(self):
        rep = self.rules({"docs/standards/charter.md": self.RULE, "docs/standards/x.md": self.RULE})
        self.assertEqual((self.at(rep, "docs/standards/charter.md", 1)["authored"],
                          self.at(rep, "docs/standards/charter.md", 1)["authored_why"]), ("human", "charter"))
        self.assertEqual(rep["single_evidence"], [{"issue": 1999, "where": ["docs/standards/x.md:1"]}])
        self.assertEqual(rep["duplicates"], [])                       # the charter's copy is in no group

    def test_a_guild_rule_a_human_changed_or_has_not_committed_is_the_human_s(self):
        self.commit({"CLAUDE.md": "- 첫 규칙 (#1)\n  이어지는 줄\n- 둘째 규칙 (#2)\n- 셋째 규칙 (#3)\n"})
        self.commit({"CLAUDE.md": "- 첫 규칙 (#1)\n  사람이 고친 이어지는 줄\n- 둘째 규칙 (#2)\n- 셋째 규칙 (#3)\n"},
                    "docs: 고침")
        write(self.repo, {"CLAUDE.md": "- 첫 규칙 (#1)\n  사람이 고친 이어지는 줄\n- 둘째 규칙 (#2)\n- 셋째 (#3) 고침\n"})
        rep = ER.collect(self.repo)
        self.assertEqual([(r["line"], r["authored"]) for r in rep["rules"]], [(1, "human"), (3, "guild"), (4, "human")])
        self.assertEqual(self.at(rep, "CLAUDE.md", 4)["authored_why"], "uncommitted")
        self.assertEqual(rep["single_evidence"], [{"issue": 2, "where": ["CLAUDE.md:3"]}])

    def test_no_git_no_guild_rule(self):
        plain = os.path.join(self.tmp, "plain")
        write(plain, {"CLAUDE.md": self.RULE})
        rep = ER.collect(plain)
        self.assertEqual((rep["rules"][0]["authored"], rep["counts"]["single_evidence"]), ("human", 0))
        self.assertTrue(rep["sources"]["authored"].startswith("failed 1 files: git blame"), rep["sources"])


class WordAppEvolve33(Repo):
    """word_app evolve #33 (base a7b3c681f, PR #2178) put the charter's lines 29–31 — the human's own non-goals of
    a7b3c681f — and leader.md line 69 — the rule the human asked for in #1094 — up for deletion as single-evidence.
    The fixture's commits, replayed, give each line the commit word_app's blame gives it."""

    rep = None

    def setUp(self):
        super().setUp()
        if WordAppEvolve33.rep is None:                  # replayed once for the class
            with open(EVOLVE33, encoding="utf-8") as f:
                fx = json.load(f)
            for n, c in enumerate(fx["commits"]):
                files = {rel: "".join(t + "\n" for k, t in rows if k <= n) for rel, rows in fx["files"].items()}
                if c["adds_config"]:
                    files[ER.repoconfig.CONFIG_PATH] = "{}\n"
                if c["specs_issue"]:
                    files[f"docs/specs/{c['specs_issue']}/note.md"] = c["sha"] + "\n"
                self.commit(files, c["subject"])
            WordAppEvolve33.rep = ER.collect(self.repo)
        self.rep = WordAppEvolve33.rep

    def test_the_charter_s_non_goals_and_leader_69_are_not_single_evidence(self):
        for line in (29, 30, 31):
            r = self.at(self.rep, "docs/standards/charter.md", line)
            self.assertEqual((r["issues"], r["authored"], r["single_evidence"]), ([1999], "human", False))
        leader = self.at(self.rep, ".claude/agents/leader.md", 69)
        self.assertEqual((leader["issues"], leader["single_evidence"]), ([1068, 1092, 1094], False))
        self.assertNotIn(1999, {s["issue"] for s in self.rep["single_evidence"]})

    def test_who_wrote_each_rule(self):
        def who(rel, line):
            return self.at(self.rep, rel, line)["authored"]
        self.assertEqual(who(".claude/agents/leader.md", 70), "guild")         # evolve #20, retagged by 0.102.0
        self.assertEqual(who("docs/standards/conventions.md", 32), "guild")    # #1552, a Guild Issue run (specs)
        self.assertEqual(who(".claude/guild/roles/leader.md", 62), "human")    # #2116, no Guild mark
        self.assertRegex(self.at(self.rep, ".claude/guild/roles/leader.md", 62)["authored_why"], r"\(#2116\)$")
        single = {s["issue"]: s["where"] for s in self.rep["single_evidence"]}
        self.assertEqual(single, {940: ["docs/standards/conventions.md:32"], 971: [".claude/agents/leader.md:71"],
                                  1131: [".claude/agents/leader.md:70"], 1480: [".claude/agents/leader.md:74"]})
        self.assertEqual(self.rep["counts"]["human_excluded"],
                         sum(1 for r in self.rep["rules"] if r["authored"] == "human"))


class Cli(Repo):
    def run_cli(self, *argv):
        out = io.StringIO()
        rc = cli.main(["evolve", "rules", *argv], environ={"HOME": self.tmp}, out=out)
        return rc, out.getvalue()

    def test_json_and_md_files_and_the_counts_on_stdout(self):
        self.commit({"CLAUDE.md": "## 규칙\n- 하나의 규칙 (#12)\n- 둘째 규칙\n",
                     ".claude/agents/dev.md": "- 하나의 규칙 (#12)\n"})
        before = tree(self.repo)
        j, m = os.path.join(self.tmp, "out", "r.json"), os.path.join(self.tmp, "out", "r.md")
        rc, text = self.run_cli("--repo-dir", self.repo, "--json", j, "--md", m)
        self.assertEqual(rc, 0, text)
        self.assertIn("evolve rules: 3 rules in 2 files", text)
        with open(j, encoding="utf-8") as f:
            rep = json.load(f)
        self.assertEqual(rep["format"], 1)
        self.assertEqual(rep["missing"], ["AGENTS.md", "docs/standards/**/*.md", ".claude/guild/roles/*.md"])
        self.assertEqual(rep["single_evidence"], [{"issue": 12, "where": ["CLAUDE.md:2", ".claude/agents/dev.md:1"]}])
        self.assertTrue(all(re.fullmatch(r"rule:[0-9a-f]{12}", r["id"]) for r in rep["rules"]))
        with open(m, encoding="utf-8") as f:
            md = f.read()
        self.assertIn("| 근거 1건 규칙 | 2 (서로 다른 이슈 1건) |", md)
        self.assertIn("| #12 | `CLAUDE.md:2` · `.claude/agents/dev.md:1` |", md)
        self.assertNotIn("하나의 규칙", md)                                    # file:line, no rule text
        self.assertIn("| dup-1 | `CLAUDE.md:2` · `.claude/agents/dev.md:1` | 1.0 |", md)
        self.assertEqual(tree(self.repo), before)                              # read only

    def test_json_to_stdout_and_ids_stable(self):
        self.commit({"CLAUDE.md": "- a rule\n"})
        a = json.loads(self.run_cli("--repo-dir", self.repo, "--json", "-")[1])
        self.commit({"CLAUDE.md": "\n\n- a rule\n"})
        b = json.loads(self.run_cli("--repo-dir", self.repo, "--json", "-")[1])
        self.assertEqual(a["rules"][0]["id"], b["rules"][0]["id"])
        self.assertEqual((a["rules"][0]["line"], b["rules"][0]["line"]), (1, 3))

    def test_an_output_inside_the_repository_is_refused_and_bad_arguments(self):
        p = os.path.join(self.repo, "x.json")
        rc, text = self.run_cli("--repo-dir", self.repo, "--json", p)
        self.assertEqual(rc, cli.EXIT_REFUSED, text)
        self.assertFalse(os.path.exists(p))
        self.assertEqual(self.run_cli("--repo-dir", os.path.join(self.tmp, "nope"))[0], cli.EXIT_REFUSED)
        self.assertEqual(self.run_cli()[0], cli.EXIT_USAGE)


class Document(unittest.TestCase):
    """commands/engine/evolve.md: the rules call parses, and it names every option and part."""

    def test_the_documented_call_parses_and_every_option_is_named(self):
        with open(DOC, encoding="utf-8") as f:
            text = f.read()
        calls = re.findall(r"^python3 -I <<SKILL_DIR>>/engine/engine\.py (evolve rules .+)$", text, re.M)
        self.assertEqual(len(calls), 1)
        args = cli.build_parser().parse_args([{"REPO_ROOT": "/x"}.get(a, a) for a in calls[0].split()])
        self.assertEqual((args.command, args.action, args.json), ("evolve", "rules", "-"))
        sub = cli.build_parser()._subparsers._group_actions[0].choices["evolve"]._subparsers._group_actions[0]
        for a in sub.choices["rules"]._actions:
            for o in a.option_strings:
                if o.startswith("--") and o != "--help":
                    self.assertIn(o, text)
        for word in ER.ENFORCERS + ("single_evidence", "enforced_by", "duplicate_group", "evolve #N", "AC #N"):
            self.assertIn(word, text)
        for pattern in ER.RULE_FILES:
            self.assertIn(pattern, text)


if __name__ == "__main__":
    unittest.main()
