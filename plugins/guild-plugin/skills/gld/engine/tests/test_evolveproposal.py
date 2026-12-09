"""1.2.0 E3 — the evolve proposal form (schemas/evolve-proposal.schema.json), the ladder (data/evolve/ladder.json)
and `engine.py evolve check-proposal` (gxengine/evolvesig.py).

The ladder is what /gld evolve (E4) reads to put a theme on a rung; the schema is the form its proposals take. They
must say the same thing: the same kinds, the same rung order, the same delete bases, and prose must give a reason
for exactly the rungs above it. The checker: a matrix of every kind passing and rejected, the INV2 refusals, the
E1 / E2 look-ups, the table and exit codes, the document.
"""

import copy
import io
import json
import os
import re
import shutil
import tempfile
import unittest

from gxengine import cli, evolvesig as ES, schema as S

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LADDER = os.path.join(ENGINE, "data", "evolve", "ladder.json")
CONTRACTS = os.path.join(ENGINE, "tests", "fixtures", "contracts")
DOC = os.path.join(os.path.dirname(ENGINE), "commands", "engine", "evolve.md")
KINDS = ("lint", "test", "run-step", "prose", "convert", "shrink", "delete", "engine", "override", "method")


def ladder():
    with open(LADDER, encoding="utf-8") as f:
        return json.load(f)


class Ladder(unittest.TestCase):
    def setUp(self):
        self.lad = ladder()
        self.sch = S.load_schema("evolve-proposal")

    def test_the_order_is_lint_test_run_step_prose_and_each_rung_is_described_once(self):
        self.assertEqual(self.lad["format"], 1)
        self.assertEqual(self.lad["order"], ["lint", "test", "run-step", "prose"])
        self.assertEqual([r["rung"] for r in self.lad["rungs"]], self.lad["order"])
        for r in self.lad["rungs"]:
            with self.subTest(rung=r["rung"]):
                self.assertTrue(r["when"] and r["not_when"] and r["examples"] and r["proposal"])
                self.assertEqual(r["check"] is None, r["rung"] == "prose")

    def test_the_kinds_and_the_delete_bases_are_the_schema_s(self):
        self.assertEqual(list(self.lad["kinds"]), self.sch["properties"]["kind"]["enum"])
        self.assertTrue(set(self.lad["order"]) <= set(self.lad["kinds"]))
        self.assertEqual(list(self.lad["delete_bases"]), self.sch["$defs"]["delete_reason"]["properties"]["basis"]["enum"])

    def test_prose_gives_a_reason_for_exactly_the_rungs_above_it(self):
        above = self.lad["order"][:self.lad["order"].index("prose")]
        wnc = self.sch["$defs"]["why_not_checkable"]
        self.assertEqual(wnc["required"], above)
        self.assertEqual(list(wnc["properties"]), above)
        self.assertEqual(self.sch["$defs"]["check"]["properties"]["rung"]["enum"], above)
        prose = self.lad["rungs"][-1]["examples"][0]["why_not_checkable"]
        self.assertEqual(list(prose), above)

    def test_every_kind_has_its_own_branch(self):
        branches = [b["$ref"].rsplit("/", 1)[1] for b in self.sch["oneOf"]]
        self.assertEqual(branches, [f"as-{k}" for k in self.lad["kinds"]])
        for k in self.lad["kinds"]:
            self.assertEqual(self.sch["$defs"][f"as-{k}"]["properties"]["kind"], {"const": k})



# --- the checker -------------------------------------------------------------------------------------------------

def example(variant=None):
    name = "evolve-proposal" + (f".{variant}" if variant else "") + ".example.json"
    with open(os.path.join(CONTRACTS, name), encoding="utf-8") as f:
        return json.load(f)


MSG = {"why": "a guard keeps it", "instead": "write ko, ja and en together"}


def good():
    """A passing proposal of every kind."""
    return {
        "lint": {"id": "l", "kind": "lint", "summary": "s", "evidence": ["gate:1"],
                 "check": {"files": [{"path": "analysis_options.yaml", "action": "edit",
                                      "content": "    - directives_ordering\n",
                                      "replace": [{"old": "  rules:\n",
                                                   "new": "  rules:\n    - directives_ordering\n"}]}],
                           "command": "flutter analyze", "message": dict(MSG)}},
        "test": {"id": "t", "kind": "test", "summary": "s", "evidence": ["gt:1"],
                 "check": {"files": [{"path": "test/guard/lang_guard_test.dart", "action": "add",
                                      "content": "expect(missing, isEmpty, reason: 'write ko, ja and en together');"}],
                           "command": "flutter test test/guard", "message": dict(MSG)}},
        "run-step": example(),
        "prose": example("prose"),
        "convert": example("convert"),
        "shrink": example("shrink"),
        "delete": example("delete"),
        "engine": example("engine"),
        "override": override_example(),
        "method": override_example("method"),                   # 1.4.0 merge 2 H1-10
    }


REPO_ON = {"switch": True, "read": lambda rel: None, "method": True}
"""1.4.0 P12: a repository base with features.repo-contracts on and no overrides file (check-proposal --repo-dir)."""


def override_example(variant="override"):
    """The override example written against today's plugin (its `against.sha256` is the target's plugin_sha now).
    1.4.0 merge 2: `variant` method — the method example (one override entry)."""
    from gxengine import overrides as O
    p = example(variant)
    for e in p["override"]["entries"]:
        e["against"]["sha256"] = O.plugin_sha(e["target"])
    return p


def codes_of(p, **kw):
    return [c for c, _ in ES.proposal_problems(p, **kw)]


class Matrix(unittest.TestCase):
    """Every kind passes in its own form and is rejected without what it must carry."""

    def test_every_kind_passes(self):
        for kind, p in good().items():
            with self.subTest(kind=kind):
                self.assertEqual(p["kind"], kind)
                self.assertEqual(ES.proposal_problems(p, **({"repo": REPO_ON} if kind in ("override", "method")
                                                            else {})), [])
                self.assertTrue(S.is_valid(p, "evolve-proposal"))
        self.assertEqual(set(good()), set(KINDS))

    REJECT = [
        # (kind, change, the code, a word of the reason)
        ("lint", lambda p: p.pop("check"), "format", "'check'"),
        ("lint", lambda p: p["check"]["message"].pop("instead"), "format", "'instead'"),
        ("lint", lambda p: p["check"]["message"].update(instead="  "), "format", "instead"),
        ("lint", lambda p: p.update(why_not_checkable={"lint": "a", "test": "b", "run-step": "c"}), "format",
         "why_not_checkable: not allowed"),
        ("test", lambda p: p["check"]["files"][0].update(path="lib/a.dart"), "test-file", "테스트 파일"),
        ("test", lambda p: p["check"]["files"][0].update(content="expect(missing, isEmpty);"), "message", "instead"),
        ("test", lambda p: p["check"].update(rung="lint"), "format", "rung"),
        ("run-step", lambda p: p["check"]["files"][0].pop("content"), "script", "스크립트"),
        ("run-step", lambda p: p["check"].update(command="bash tools/other.sh"), "script", "스크립트"),
        ("run-step", lambda p: p["check"]["files"][0].update(content="#!/bin/sh\nexit 1\n"), "message", "instead"),
        ("run-step", lambda p: p["check"].pop("procedures"), "format", "'procedures'"),
        ("run-step", lambda p: p["check"].update(procedures=[]), "format", "procedures"),
        ("run-step", lambda p: p["check"].pop("name"), "format", "'name'"),
        ("run-step", lambda p: p["check"]["procedures"][0].update(run="other"), "procedure", "check.name"),
        ("run-step", lambda p: p["check"]["procedures"][0].update(file="docs/x.yaml"), "procedure", "절차 템플릿"),
        ("prose", lambda p: p.pop("why_not_checkable"), "format", "'why_not_checkable'"),
        ("prose", lambda p: p["why_not_checkable"].pop("run-step"), "format", "'run-step'"),
        ("prose", lambda p: p["why_not_checkable"].update(test=" "), "format", "test"),
        ("prose", lambda p: p.pop("targets"), "format", "'targets'"),
        ("prose", lambda p: p.update(targets=[]), "format", "targets"),
        ("prose", lambda p: p.update(check=good()["lint"]["check"]), "format", "check: not allowed"),
        ("prose", lambda p: p["targets"][0].update(at="lib/main.dart:3"), "not-prose-file", "lib/main.dart"),
        ("convert", lambda p: p["check"].pop("rung"), "format", "'rung'"),
        ("convert", lambda p: p["targets"][0].pop("rule"), "format", "'rule'"),
        ("convert", lambda p: p["check"].update(rung="run-step"), "format", "oneOf"),
        ("shrink", lambda p: p.pop("shrink"), "format", "'shrink'"),
        ("shrink", lambda p: p["shrink"].pop("green_command"), "format", "'green_command'"),
        ("shrink", lambda p: p["targets"][0].pop("rule"), "format", "'rule'"),
        ("delete", lambda p: p.pop("delete_reason"), "format", "'delete_reason'"),
        ("delete", lambda p: p["delete_reason"].update(basis="old"), "format", "basis"),
        ("delete", lambda p: p["delete_reason"].update(refs=[]), "format", "refs"),
        ("delete", lambda p: p["delete_reason"].update(refs=["a person said so"]), "delete-basis", "single-evidence"),
        ("delete", lambda p: p["delete_reason"].update(basis="conflict"), "delete-basis", "conflict"),
        ("delete", lambda p: p["delete_reason"].update(basis="conflict", refs=["rule:aa01bb02cc03dd04"]),
         "delete-basis", "conflict"),
        ("delete", lambda p: p.update(shrink={"enforced_by": "x", "green_command": "y"}), "format", "not allowed"),
        ("engine", lambda p: p.update(targets=[{"at": "CLAUDE.md:1"}]), "format", "targets: not allowed"),
        ("engine", lambda p: p.update(check=good()["lint"]["check"]), "format", "check: not allowed"),
        ("engine", lambda p: p.update(evidence=[]), "format", "evidence"),
        ("engine", lambda p: p.update(evidence=["ticket:5"]), "format", "ticket:5"),
        # 1.4.0 G1: issue: / web: are an issue proposal's evidence only
        ("engine", lambda p: p.update(evidence=["issue:5"]), "format", "evidence/0: must not match"),
        ("lint", lambda p: p.update(evidence=["web:https://example.com/a"]), "format", "evidence/0: must not match"),
        ("engine", lambda p: p.update(evidence=["git:xyz"]), "format", "git:xyz"),
        ("engine", lambda p: p.update(evidence=["pr:0"]), "format", "pr:0"),
        ("engine", lambda p: p.update(evidence=["doc:/etc/passwd"]), "format", "doc:/etc/passwd"),
        ("engine", lambda p: p.update(kind="other"), "format", "kind"),
        ("engine", lambda p: p.pop("summary"), "format", "'summary'"),
        ("engine", lambda p: p.update(extra=1), "format", "'extra'"),
        ("prose", lambda p: p["targets"][0].update(at="/abs/CLAUDE.md:1"), "format", "at"),
        ("prose", lambda p: p["targets"][0].update(at="docs/../CLAUDE.md:1"), "format", "at"),
        ("prose", lambda p: p["targets"][0].update(at="CLAUDE.md"), "format", "at"),
        # 1.2.0 E5c: what evolve apply writes is in the proposal, exactly, and only where evolve may write
        ("prose", lambda p: p.pop("edits"), "inexact", "edits 가 없음"),
        ("prose", lambda p: p["edits"][0].update(path="docs/other.md"), "inexact", "targets 의 파일이 아님"),
        ("prose", lambda p: p["edits"][0].pop("replace"), "inexact", "replace"),
        ("prose", lambda p: p["edits"][0].update(replace=[{"old": " ", "new": "x"}]), "format", "old"),
        ("prose", lambda p: p["edits"][0].update(replace=[]), "format", "replace"),
        ("prose", lambda p: (p["targets"][0].update(at=".claude/commands/dev.md:3"),
                             p["edits"][0].update(path=".claude/commands/dev.md")), "scope", "제어 파일"),
        ("prose", lambda p: (p["targets"][0].update(at="CLAUDE.local.md:3"),
                             p["edits"][0].update(path="CLAUDE.local.md")), "scope", "장치·비밀"),
        ("shrink", lambda p: p.pop("edits"), "inexact", "CLAUDE.md"),
        ("delete", lambda p: p["edits"][0].update(action="add"), "inexact", "edit 에만"),
        ("lint", lambda p: p["check"]["files"][0].pop("replace"), "inexact", "analysis_options.yaml"),
        ("lint", lambda p: p["check"]["files"].append({"path": ".husky/pre-commit", "action": "edit",
                                                       "append": "flutter analyze\n"}), "scope", ".husky/**"),
        ("test", lambda p: p["check"]["files"].append({"path": ".env", "action": "add", "content": "K=1"}),
         "scope", ".env*"),
        ("run-step", lambda p: p["check"]["files"].pop(1), "inexact", ".claude/guild/config.json"),
        ("run-step", lambda p: p["check"]["files"].pop(2), "inexact", ".claude/guild/procedures/feature.yaml"),
        ("engine", lambda p: p.update(edits=[{"path": "CLAUDE.md", "action": "edit", "append": "x"}]), "format",
         "edits: not allowed"),
        ("convert", lambda p: p.update(edits=[{"path": "CLAUDE.md", "action": "edit", "append": "x"}]), "format",
         "edits: not allowed"),
    ]

    def test_each_kind_is_rejected_without_what_it_must_carry(self):
        for kind, change, code, word in self.REJECT:
            p = copy.deepcopy(good()[kind])
            change(p)
            got = ES.proposal_problems(p)
            with self.subTest(kind=kind, code=code, word=word, got=got):
                self.assertIn(code, [c for c, _ in got])
                self.assertTrue(any(word in t for c, t in got if c == code))

    def test_the_schema_and_the_format_rows_agree(self):
        """A `format` row iff the whole schema (its oneOf) refuses — read per kind only to be readable."""
        cases = list(good().values())
        for kind, change, _, _ in self.REJECT:
            p = copy.deepcopy(good()[kind])
            change(p)
            cases.append(p)
        for p in cases:
            with self.subTest(p=p.get("id"), kind=p.get("kind")):
                self.assertEqual(S.is_valid(p, "evolve-proposal"), not ES.format_errors(p))

    def test_a_kind_s_branch_names_the_field_another_kind_owns(self):
        p = good()["lint"]
        p["delete_reason"] = {"basis": "stale", "detail": "d", "refs": ["r"]}
        self.assertEqual(ES.format_errors(p), ["$/delete_reason: not allowed"])


class Scope(unittest.TestCase):
    """1.2.0 E5c: the paths `engine.py evolve apply` may write."""

    def test_evolve_s_control_files_and_any_other_path_but_the_machinery_and_secrets(self):
        for path in (".claude/agents/developer.md", ".claude/guild/knowledge/facts/structure.md",
                     ".claude/guild/knowledge/index.md", ".claude/guild/roles/leader.md",
                     ".claude/guild/gates/rules/boundaries.md", ".claude/guild/tools/check.sh",
                     ".claude/guild/config.json", ".claude/guild/procedures/feature.yaml",
                     ".claude/guild/evolution-log.md", ".claude/guild/evolution-log.archive.md",
                     ".claude/guild/overlay/contribute-candidates.md", "CLAUDE.md", "packages/a/CLAUDE.md",
                     "AGENTS.md", "docs/standards/conventions.md", "test/guard/x_test.dart", "analysis_options.yaml",
                     "tools/check_release_notes.sh"):
            with self.subTest(path=path):
                self.assertIsNone(ES.apply_scope(path))
        for path in (".claude/settings.json", ".claude/settings.local.json", ".claude/commands/x.md",
                     ".claude/guild/memory/ground-truth.jsonl", ".claude/guild/harness.json",
                     ".claude/guild/overlay/other.md", ".claude/guild/archive/agents/x.md", "a/.claude/agents/x.md",
                     ".git/config", ".github/workflows/ci.yml", ".husky/pre-commit", ".githooks/pre-push",
                     "lefthook.yml", ".pre-commit-config.yaml", "CLAUDE.local.md", ".env", "lib/.env.prod",
                     "certs/a.pem"):
            with self.subTest(path=path):
                self.assertIsNotNone(ES.apply_scope(path))

    def test_an_old_line_its_new_does_not_keep_is_taken_out_of_a_check_file(self):
        p = good()["lint"]
        p["check"]["files"][0]["replace"] = [{"old": "    - avoid_print\n    - prefer_const\n",
                                              "new": "    - prefer_const\n    - directives_ordering\n"}]
        self.assertIn("줄을 뺌 (1줄)", " ".join(t for c, t in ES.proposal_problems(p) if c == "weakens"))
        p["check"]["files"][0]["replace"] = [{"old": "  rules:\n", "new": "  rules:\n    - x\n"}]
        p["check"]["files"][0]["append"] = "    avoid_print: false\n"
        self.assertIn("turned off", " ".join(t for c, t in ES.proposal_problems(p) if c == "weakens"))


class Weakens(unittest.TestCase):
    """evolve INV2: nothing deletes, takes lines out of or weakens a test, gate or check."""

    def weakens(self, p):
        return [t for c, t in ES.proposal_problems(p) if c == "weakens"]

    def test_a_shrink_or_delete_of_a_test_gate_or_check_file(self):
        for kind in ("shrink", "delete"):
            for at in ("test/a_test.dart:3", ".claude/guild/gates/rules/secret.md:2", "analysis_options.yaml:4",
                       ".github/workflows/ci.yml:9", "lefthook.yml:1", ".claude/guild/config.json:12",
                       "Test/Guard_Test.dart:1"):
                p = good()[kind]
                p["targets"][0]["at"] = at
                with self.subTest(kind=kind, at=at):
                    self.assertTrue(self.weakens(p))
                    self.assertNotIn("not-prose-file", codes_of(p))

    def test_a_check_file_deleted_or_with_lines_taken_out(self):
        p = good()["test"]
        p["check"]["files"].append({"path": "test/old_guard_test.dart", "action": "delete"})
        self.assertIn("검사 파일(**/test/**)을 지움", " ".join(self.weakens(p)))
        p = good()["lint"]
        p["check"]["files"][0]["removes"] = ["    - avoid_print"]
        self.assertIn("줄을 뺌 (1줄)", " ".join(self.weakens(p)))
        p = good()["run-step"]                               # not a check file: lines may go
        p["check"]["files"].append({"path": "docs/notes.md", "action": "edit", "content": "x", "removes": ["y"]})
        self.assertEqual(self.weakens(p), [])

    def test_weakening_text_in_a_file_the_command_or_the_green_command(self):
        cases = [
            ("test", lambda p: p["check"]["files"][0].update(content=p["check"]["files"][0]["content"] + "\n@Skip('later')"),
             "a skipped test"),
            ("test", lambda p: p["check"]["files"][0].update(content=p["check"]["files"][0]["content"] + "\ntest('a', () {}, skip: true);"),
             "a skipped test"),
            ("test", lambda p: p["check"]["files"][0].update(content=p["check"]["files"][0]["content"] + "\nit.only('a')"),
             "a focused test"),
            ("test", lambda p: p["check"].update(command="flutter test || true"), "cannot fail"),
            ("run-step", lambda p: p["check"].update(command="bash tools/check_release_notes.sh || exit 0"), "cannot fail"),
            ("run-step", lambda p: p["check"]["files"][1].update(content='"x": {"cmd": "git commit --no-verify"}'),
             "--no-verify"),
            ("lint", lambda p: p["check"]["files"][0].update(content="    avoid_print: false\n"), "turned off or lowered"),
            ("lint", lambda p: p["check"]["files"][0].update(content="  errors:\n    dead_code: ignore\n"),
             "turned off or lowered"),
            ("lint", lambda p: p["check"]["files"][0].update(content="  exclude:\n    - lib/gen/**\n"), "exclude"),
            ("convert", lambda p: p["check"]["files"].append(
                {"path": "lib/a.dart", "action": "edit", "content": "// ignore_for_file: directives_ordering"}),
             "silenced"),
            ("lint", lambda p: p["check"]["files"].append(
                {"path": ".github/workflows/ci.yml", "action": "edit", "content": "      continue-on-error: true"}),
             "continue-on-error"),
            ("shrink", lambda p: p["shrink"].update(green_command="bash tools/check_pr_title.sh || true"), "cannot fail"),
        ]
        for kind, change, word in cases:
            p = copy.deepcopy(good()[kind])
            change(p)
            with self.subTest(kind=kind, word=word):
                self.assertTrue(any(word in t for t in self.weakens(p)), ES.proposal_problems(p))

    def test_a_lint_settings_line_off_is_only_weakening_in_a_linter_s_settings(self):
        p = good()["run-step"]
        p["check"]["files"].append({"path": "pubspec.yaml", "action": "edit", "content": "  generate: false\n"})
        self.assertEqual(self.weakens(p), [])


class LookUps(unittest.TestCase):
    """--signals / --rules: the ids are E1's and E2's, and a target's rule is where it says."""

    RULES = {"rule:aa01bb02cc03dd04": {"id": "rule:aa01bb02cc03dd04", "file": "docs/standards/conventions.md",
                                       "line": 32, "end_line": 33, "issue_count": 1}}

    def test_unknown_ids_and_a_misplaced_target(self):
        p = good()["delete"]
        self.assertEqual(ES.proposal_problems(p, signal_ids=set(), rules=self.RULES), [])
        p["evidence"].append("gt:ffff")
        self.assertEqual(codes_of(p, signal_ids={"gt:0000"}, rules=self.RULES), ["unknown-evidence"])
        self.assertEqual(codes_of(p, rules=self.RULES), [])                       # signals not looked up
        p = good()["delete"]
        p["targets"][0]["at"] = "docs/standards/conventions.md:30-33"
        self.assertEqual(codes_of(p, rules=self.RULES), ["target-not-rule"])
        p["targets"][0]["at"] = "docs/standards/conventions.md:33"
        self.assertEqual(codes_of(p, rules=self.RULES), [])
        p = good()["delete"]
        p["targets"][0]["rule"] = p["evidence"][0] = "rule:0000"
        self.assertEqual(codes_of(p, rules=self.RULES), ["unknown-evidence", "unknown-rule"])

    def test_scan_evidence_is_not_looked_up_in_the_signals(self):
        """1.2.0 E4: git: pr: ci: doc: name what evolve's own scans found; --signals has no such ids."""
        p = good()["lint"]
        p["evidence"] = ["git:abc1234", "pr:892", "ci:e2e.yml", "doc:.claude/guild/readiness-report.md"]
        self.assertEqual(codes_of(p, signal_ids=set()), [])
        p["evidence"].append("gate:1")
        self.assertEqual(codes_of(p, signal_ids=set()), ["unknown-evidence"])

    def test_single_evidence_is_e2_s_count(self):
        rules = copy.deepcopy(self.RULES)
        rules["rule:aa01bb02cc03dd04"]["issue_count"] = 2
        self.assertEqual(codes_of(good()["delete"], rules=rules), ["delete-basis"])


class HumanAuthored(unittest.TestCase):
    """1.2.0 EV1 (word_app evolve #33 put the charter's non-goals up for deletion): never a line a human wrote."""

    NON_GOAL = ("**불안이나 죄책감으로 결제를 유도하지 않는다.** 예: 연속 기록 보호권 판매. 연속 기록이 끊겼다는 표시는 이후 "
                "참여를 줄인다(Silverman & Barasch 2023, #1999 7번).")
    RULES = {"rule:aa01bb02cc03dd04": dict(LookUps.RULES["rule:aa01bb02cc03dd04"], authored="guild"),
             "rule:fa3112af5082": {"id": "rule:fa3112af5082", "file": "docs/standards/conventions.md", "line": 40,
                                   "end_line": 40, "issue_count": 1, "authored": "human",
                                   "summary": "크래시 보고값을 바꾸면 보안 검토를 부른다 — 사람이 정한 원칙 (#1480)"},
             "rule:322475750eab": {"id": "rule:322475750eab", "file": "docs/standards/charter.md", "line": 29,
                                   "end_line": 29, "issue_count": 1, "authored": "human", "summary": NON_GOAL}}

    def charter_delete(self):
        p = good()["delete"]
        p["targets"] = [{"at": "docs/standards/charter.md:29", "rule": "rule:322475750eab"}]
        p["evidence"] = ["rule:322475750eab"]
        p["delete_reason"]["refs"] = ["#1999"]
        p["edits"] = [{"path": "docs/standards/charter.md", "action": "edit",
                       "replace": [{"old": f"- {self.NON_GOAL}\n", "new": ""}]}]
        return p

    def test_the_charter_is_refused_with_or_without_the_rules(self):
        for rules in (None, self.RULES):
            self.assertEqual(sorted(set(codes_of(self.charter_delete(), rules=rules))), ["human-authored"])
        p = good()["prose"]                                 # a pointer or patch at the charter, too
        p["targets"] = [{"at": "docs/standards/charter.md:31"}]
        p["edits"][0]["path"] = "docs/standards/charter.md"
        self.assertIn("human-authored", codes_of(p))

    def test_a_target_at_a_human_rule_whatever_the_kind(self):
        for kind in ("delete", "shrink", "convert", "prose"):
            p = good()[kind]
            p["targets"] = [{"at": "docs/standards/conventions.md:40"}]
            if kind != "prose":
                p["targets"][0]["rule"] = "rule:fa3112af5082"
            for e in p.get("edits") or ():
                e["path"] = "docs/standards/conventions.md"
            self.assertIn("human-authored", codes_of(p, rules=self.RULES), kind)
        self.assertNotIn("human-authored", codes_of(good()["delete"], rules=self.RULES))   # the Guild rule at 32

    def test_an_edit_that_takes_out_or_rewords_a_human_line(self):
        p = good()["delete"]                                # targets the Guild rule, edits the human one too
        p["edits"][0]["replace"].append({"old": "1. 크래시 보고값을 바꾸면 보안 검토를 부른다 — 사람이 정한 원칙 (#1480)\n",
                                         "new": "1. 크래시 보고값을 바꾸면 보안 검토를 부른다 (#1480)\n"})
        self.assertEqual(codes_of(p, rules=self.RULES), ["human-authored"])
        p = good()["prose"]                                 # adding beside it is not touching it
        p["targets"] = [{"at": "docs/standards/conventions.md:41"}]
        p["edits"] = [{"path": "docs/standards/conventions.md", "action": "edit",
                       "append": "- Guild 가 더한 새 규칙\n"}]
        self.assertEqual(codes_of(p, rules=self.RULES), [])
        p["edits"][0]["action"], p["edits"][0]["content"] = "delete", ""
        p["edits"][0].pop("append")
        self.assertIn("human-authored", codes_of(p, rules=self.RULES))     # the file that holds it, deleted


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def put(self, name, obj):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False))
        return p

    def run_cli(self, *argv):
        out = io.StringIO()
        rc = cli.main(["evolve", "check-proposal", *argv], environ={"HOME": self.tmp}, out=out)
        return rc, out.getvalue()

    def test_a_list_all_passing_is_exit_0_with_a_row_each(self):
        f = self.put("p.json", [p for k, p in good().items() if k not in ("override", "method")])  # OverrideCheck, MethodCheck
        before = os.listdir(self.tmp)
        rc, text = self.run_cli(f)
        self.assertEqual(rc, 0, text)
        self.assertIn("제안 8개 — 통과 8 · 거부 0", text)
        self.assertIn("| release-notes-three-languages | run-step | 통과 | — |", text)
        self.assertIn("근거 대조: 신호 — 안 함 (--signals 없음) · 규칙 — 안 함 (--rules 없음)", text)
        self.assertEqual(os.listdir(self.tmp), before)                            # reads only

    def test_one_rejected_is_exit_1_with_its_reasons(self):
        bad = good()["prose"]
        del bad["why_not_checkable"]
        dup = good()["engine"]
        rc, text = self.run_cli(self.put("p.json", [good()["engine"], bad, dup]))
        self.assertEqual(rc, ES.EXIT_REJECTED, text)
        self.assertIn("제안 3개 — 통과 1 · 거부 2", text)
        self.assertRegex(text, r"\| simpler-design \| prose \| 거부 \| `format` \$: missing required property "
                               r"'why_not_checkable' \|")
        self.assertIn("| gate-rerun-note | engine | 거부 | `duplicate-id` 같은 id 의 제안이 앞에 있음 |", text)

    def test_a_single_object_and_the_look_up_files(self):
        sig = self.put("s.json", {"format": 1, "signals": [{"id": "gt:0f3a9c2b7d114e58"}],
                                  "processed": [{"id": "gate:9b1e44c0aa7d2f13"}]})
        rules = self.put("r.json", {"format": 1, "rules": [{"id": "rule:5d2c8e1fa0b34c77", "file": "docs/standards/release.md",
                                                            "line": 14, "end_line": 14, "issue_count": 2}]})
        rc, text = self.run_cli(self.put("p.json", good()["run-step"]), "--signals", sig, "--rules", rules)
        self.assertEqual(rc, 0, text)
        self.assertIn(f"신호 — {sig} (2개) · 규칙 — {rules} (1개)", text)

    def test_a_file_that_cannot_be_checked_is_refused(self):
        for f in (os.path.join(self.tmp, "none.json"), self.put("x.json", "{"), self.put("l.json", []),
                  self.put("n.json", [1]), self.put("s.json", '"x"')):
            with self.subTest(f=f):
                self.assertEqual(self.run_cli(f)[0], cli.EXIT_REFUSED)
        p = self.put("p.json", good()["engine"])
        self.assertEqual(self.run_cli(p, "--rules", self.put("bad.json", {"format": 1}))[0], cli.EXIT_REFUSED)
        self.assertEqual(self.run_cli()[0], cli.EXIT_USAGE)


class OverrideCheck(unittest.TestCase):
    """1.4.0 P12: an `override` proposal — checked with --repo-dir on the repository's contract overrides and settings
    at --rev as the engine's start would read them; what evolve may not take out (P-9)."""

    def setUp(self):
        import subprocess
        from gxengine import overrides as O
        self.O = O
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = os.path.join(self._tmp.name, "repo")
        os.makedirs(os.path.join(self.repo, O.CONTRACTS_DIR, "text"))
        self.env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@x", GIT_COMMITTER_NAME="t",
                        GIT_COMMITTER_EMAIL="t@x", HOME=self._tmp.name)
        cur = lambda t: {"plugin": "1.4.0", "sha256": O.plugin_sha(t)}
        self.base = [
            {"id": "ov-1", "target": "step:design.reads", "op": "add", "value": ["docs/arch.md"],
             "against": cur("step:design.reads"), "why": "w", "by": "evolve #40"},
            {"id": "ov-2", "target": "limit:followups", "op": "set", "value": O.plugin_value("limit:followups"),
             "against": cur("limit:followups"), "why": "w", "by": "evolve #40"},
            {"id": "ov-h", "target": "step:qa.reads", "op": "add", "value": ["docs/qa.md"],
             "against": cur("step:qa.reads"), "why": "w", "by": "human"}]
        self.commit(True)

    def commit(self, on):
        import subprocess
        with open(os.path.join(self.repo, self.O.MANIFEST_PATH), "w", encoding="utf-8") as f:
            json.dump({"format": 1, "entries": self.base}, f)
        os.makedirs(os.path.join(self.repo, ".claude", "guild"), exist_ok=True)
        with open(os.path.join(self.repo, ".claude", "guild", "config.json"), "w", encoding="utf-8") as f:
            json.dump({"format": 1, "features": {"repo-contracts": on}}, f)
        for args in ([["init", "-q"]] if not os.path.isdir(os.path.join(self.repo, ".git")) else []) + \
                [["add", "-A"], ["commit", "-qm", "c", "--allow-empty"]]:
            subprocess.run(["git", "-C", self.repo] + args, check=True, env=self.env, capture_output=True)

    def check(self, p, *extra):
        f = os.path.join(self._tmp.name, "p.json")
        with open(f, "w", encoding="utf-8") as fh:
            json.dump(p, fh, ensure_ascii=False)
        out = io.StringIO()
        rc = cli.main(["evolve", "check-proposal", f, *extra], environ=self.env, out=out)
        return rc, out.getvalue()

    def codes(self, p):
        rc, text = self.check(p, "--repo-dir", self.repo, "--rev", "HEAD")
        return rc, text, [c for c in ES.PROBLEM_CODES if f"`{c}`" in text]

    def test_passes_and_is_refused(self):
        rc, text, got = self.codes(override_example())
        self.assertEqual((rc, got), (0, []), text)
        self.assertIn("features.repo-contracts on", text)
        rc, text = self.check(override_example())
        self.assertEqual(rc, 1)
        self.assertIn("`repo-unknown`", text)
        cases = [
            (lambda p: p["override"]["entries"][0].update(by="human"), "override", "by 는"),
            (lambda p: p["override"]["entries"][0]["against"].update(sha256="0" * 64), "override", "stale"),
            (lambda p: p["override"]["entries"][0].update(op="replace"), "override", "never"),
            (lambda p: p["override"]["texts"].update({"text/x.md": "y"}), "override", "text/x.md"),
            (lambda p: p["override"]["entries"][0].update(id="ov-1"), "override", "twice"),
            (lambda p: p["override"].update(remove=["ov-9"]), "override", "ov-9"),
            (lambda p: p["override"].update(remove=["ov-h"]), "human-authored", "ov-h"),
            (lambda p: p["override"].update(remove=["ov-1"]), "weakens", "ov-1"),
            (lambda p: p["override"].update(pretest={"how": "replay", "run": "r-1", "verdict": "worse"}), "override",
             "나빠짐"),                                                   # 1.4.0 P13: "worse" is not proposed
        ]
        for change, code, word in cases:
            with self.subTest(code=code, word=word):
                p = override_example()
                change(p)
                rc, text, got = self.codes(p)
                self.assertEqual(rc, 1, text)
                self.assertIn(code, got)
                self.assertIn(word, text)
        p = override_example()
        p["override"]["pretest"] = {"how": "evalset", "run": "e-1", "verdict": "inconclusive"}
        self.assertEqual(self.codes(p)[2], [], "a pretest that is not worse")
        p = override_example()
        p["override"]["remove"] = ["ov-2"]                     # redundant: the plugin is as strict already
        self.assertEqual(self.codes(p)[2], [])
        p = override_example()
        p["override"]["remove"] = ["ov-1"]
        p["delete_reason"] = {"basis": "counterexample", "detail": "d", "refs": ["#12"]}
        self.assertEqual(self.codes(p)[2], [], "a removal in force with a basis")
        self.commit(False)
        self.assertEqual(self.codes(override_example())[2], ["contracts-off"])


class Document(unittest.TestCase):
    """commands/engine/evolve.md: the check-proposal call parses, and it names every option, kind and code."""

    def test_the_documented_call_parses_and_names_everything(self):
        with open(DOC, encoding="utf-8") as f:
            text = f.read()
        calls = re.findall(r"^python3 -I <<SKILL_DIR>>/engine/engine\.py (evolve check-proposal .+)$", text, re.M)
        self.assertEqual(len(calls), 1)
        args = cli.build_parser().parse_args(calls[0].split())
        self.assertEqual((args.command, args.action, args.file), ("evolve", "check-proposal", "PROPOSAL_FILE"))
        sub = cli.build_parser()._subparsers._group_actions[0].choices["evolve"]._subparsers._group_actions[0]
        for a in sub.choices["check-proposal"]._actions:
            for o in a.option_strings:
                if o.startswith("--") and o != "--help":
                    self.assertIn(o, text)
        with open(ES.__file__, encoding="utf-8") as f:
            src = f.read().split("# --- proposals (1.2.0 E3)", 1)[1]
        self.assertEqual(set(re.findall(r'[(\[]\("([a-z-]+)", ', src)), set(ES.PROBLEM_CODES))
        for code in ES.PROBLEM_CODES:
            self.assertIn(f"`{code}`", text)
        for word in KINDS + tuple(ladder()["delete_bases"]) + ("schemas/evolve-proposal.schema.json",
                                                               "data/evolve/ladder.json"):
            self.assertIn(word, text)


class MethodCheck(unittest.TestCase):
    """1.4.0 merge 2 H1-10 (h1 §3.3 ③, decision H-12): a `method` proposal — a stricter override of one entry, or a
    p1-unsupported change for a person; the switch, the evidence, one change."""

    def codes(self, p, repo=REPO_ON):
        return sorted({c for c, _ in ES.proposal_problems(p, repo=repo)})

    def test_both_forms_pass(self):
        self.assertEqual(self.codes(override_example("method")), [])
        self.assertEqual(self.codes(example("method-unsupported")), [])

    def test_refused(self):
        un = example("method-unsupported")
        for name, p, repo, want in (
                ("no --repo-dir", override_example("method"), None, ["repo-unknown"]),
                ("switch off at the base", override_example("method"), dict(REPO_ON, method=False), ["method-off"]),
                ("no method / health signal", dict(override_example("method"), evidence=["gate:1"]), REPO_ON,
                 ["method-evidence"]),
                ("a drop without its drop-candidate", dict(un, evidence=["health:.:long_per_kloc:0123456789ab"]),
                 REPO_ON, ["method-evidence"]),
                ("unsupported switched off", un, dict(REPO_ON, method=False), ["method-off"]),
                ("unsupported without --repo-dir: its row's switch", un, None, [])):
            with self.subTest(name):
                self.assertEqual(self.codes(p, repo), want)

    def test_one_change_only(self):
        p = override_example("method")
        e2 = dict(p["override"]["entries"][0], id="ov-8", target="step:review-design.checks")
        from gxengine import overrides as O
        e2["against"] = {"plugin": "1.4.0", "sha256": O.plugin_sha("step:review-design.checks")}
        p["override"]["entries"].append(e2)
        self.assertIn("one-change", self.codes(p))
        p = override_example("method")
        p["override"]["remove"] = ["ov-1"]
        self.assertIn("one-change", self.codes(p))

    def test_a_loosening_override_is_refused_as_an_override_is(self):
        p = override_example("method")
        p["override"]["entries"][0].update(op="remove")
        self.assertIn("override", self.codes(p))

    def test_applied_or_not(self):
        self.assertTrue(ES.writes_overrides(override_example("method")))
        self.assertTrue(ES.is_applied(override_example("method")))
        self.assertFalse(ES.writes_overrides(example("method-unsupported")))
        self.assertFalse(ES.is_applied(example("method-unsupported")))
        self.assertFalse(ES.is_applied(example("issue")))
        self.assertTrue(ES.writes_overrides(override_example()))


# --- 1.4.0 G1 GP4: the issue kind and the goal rules -------------------------------------------------------------

GOALS = {"format": 1, "kind": "goals", "repo": "o/r", "ref": "origin/HEAD", "sha": "a" * 40, "source": "charter",
         "status": "confirmed", "documents": [], "notes": [], "empty": False, "items": [
             {"id": "goal:6a33df0c", "kind": "goal", "text": "crash reports first", "at": "c.md:34"},
             {"id": "goal:11111111", "kind": "metric", "text": "fewer crashes", "at": "f.json:goals[0]"},
             {"id": "goal:3102c469", "kind": "value", "text": "stability", "at": "c.md:28"},
             {"id": "goal:4bff1b88", "kind": "nongoal", "text": "no payment through anxiety", "at": "c.md:40"},
             {"id": "goal:d65eef9d", "kind": "nongoal", "text": "no unreviewed content", "at": "c.md:41"},
             {"id": "goal:a64e8a17", "kind": "nongoal", "text": "no guilt notifications", "at": "c.md:42"}]}


def issue_p(**kw):
    p = example("issue")
    p.update(kw)
    return p


class IssueKind(unittest.TestCase):
    def test_the_example_passes_with_the_goals(self):
        self.assertEqual(codes_of(issue_p(), goals=GOALS), [])
        self.assertEqual(codes_of(issue_p(goals=["goal:11111111"]), goals=GOALS), [])        # a metric is a goal

    def test_every_non_goal_compared(self):
        got = ES.proposal_problems(issue_p(nongoals_checked=["goal:4bff1b88"]), goals=GOALS)
        self.assertEqual([c for c, _ in got], ["nongoal"])
        self.assertIn("goal:d65eef9d, goal:a64e8a17", got[0][1])
        bad = issue_p(nongoals_checked=["goal:4bff1b88", "goal:d65eef9d", "goal:a64e8a17", "goal:3102c469"])
        self.assertEqual(codes_of(bad, goals=GOALS), ["nongoal"])

    def test_the_goal_evidence(self):
        self.assertIn("goal-evidence", codes_of(issue_p(evidence=["stop:1:t:blocked"]), goals=GOALS))
        self.assertIn("goal-evidence", codes_of(issue_p(evidence=["goal:6a33df0c"]), goals=GOALS))
        self.assertIn("goal-evidence", codes_of(issue_p(evidence=["goal:6a33df0c", "web:https://example.com/x"]),
                                                goals=GOALS))
        self.assertEqual(codes_of(issue_p(evidence=["goal:6a33df0c", "doc:docs/roadmap.md",
                                                    "web:https://example.com/x"]), goals=GOALS), [])

    def test_unknown_goals(self):
        self.assertEqual(codes_of(issue_p(goals=["goal:00000000"]), goals=GOALS), ["unknown-goal"])
        self.assertEqual(codes_of(issue_p(goals=["goal:3102c469"]), goals=GOALS), ["unknown-goal"])   # a value
        self.assertEqual(codes_of(issue_p(evidence=["goal:00000000", "issue:3"]), goals=GOALS), ["unknown-goal"])

    def test_no_goals_file_and_no_goal_document(self):
        self.assertEqual(codes_of(issue_p()), ["goals-file"])
        self.assertEqual(codes_of(issue_p(), goals=dict(GOALS, empty=True, items=[])), ["goals-file"])

    def test_the_form(self):
        self.assertEqual(codes_of(issue_p(work_kind="refactor"), goals=GOALS), ["format"])
        self.assertEqual(codes_of(issue_p(ac=["one"]), goals=GOALS), ["format"])
        self.assertEqual(codes_of(issue_p(title="x" * 121), goals=GOALS), ["format"])
        self.assertEqual(codes_of(issue_p(targets=[{"at": "a.md:1"}]), goals=GOALS), ["format"])
        lint = good()["lint"]
        lint["title"] = "x"
        self.assertEqual(codes_of(lint), ["format"])

    def test_a_harness_proposal_never_rests_on_a_goal_alone(self):
        lint = good()["lint"]
        lint["evidence"] = ["goal:6a33df0c"]
        self.assertEqual(codes_of(lint), ["goal-evidence"])
        lint["evidence"] = ["goal:6a33df0c", "gate:1"]
        self.assertEqual(codes_of(lint), [])
        eng = good()["engine"]
        eng["evidence"] = ["goal:6a33df0c"]
        self.assertEqual(codes_of(eng), [])                                   # the proposals box changes nothing

    def test_a_refactor_needs_its_path_and_no_goal(self):
        """1.4.0 merge 1: a `refactor` issue (H1's health) passes without goals, non-goals or --goals; it needs its
        `path`; a goal id it names is still looked up; another work kind never carries a path."""
        ref = example("refactor")
        self.assertEqual(codes_of(ref), [])
        self.assertEqual(codes_of(ref, goals=GOALS), [])                          # no non-goal comparison asked
        self.assertEqual(codes_of(dict(ref, goals=["goal:6a33df0c"]), goals=GOALS), [])
        self.assertEqual(codes_of(dict(ref, goals=["goal:00000000"]), goals=GOALS), ["unknown-goal"])
        self.assertEqual(codes_of(dict(ref, goals=["goal:6a33df0c"])), ["goals-file"])
        self.assertEqual(codes_of(dict(ref, nongoals_checked=["goal:6a33df0c"]), goals=GOALS), ["nongoal"])
        no_path = dict(ref)
        del no_path["path"]
        self.assertEqual(codes_of(no_path), ["format"])
        self.assertEqual(codes_of(dict(ref, path="lib/../../etc/x")), ["format"])
        self.assertEqual(codes_of(dict(ref, path="/abs/x.dart")), ["format"])
        self.assertEqual(codes_of(dict(ref, evidence=["web:https://example.com/x"])), ["goal-evidence"])
        self.assertEqual(codes_of(issue_p(path="lib/a.dart"), goals=GOALS), ["format"])   # a goal issue has no path
        lint = good()["lint"]
        lint["path"] = "lib/a.dart"
        self.assertEqual(codes_of(lint), ["format"])

    def test_a_refactor_is_not_counted_in_the_goal_cap(self):
        props = [issue_p(id=f"i{n}") for n in range(3)] + [dict(example("refactor"), id=f"r{n}") for n in range(2)]
        rows = ES.check_proposals(props, goals=GOALS)
        self.assertEqual([[c for c, _ in r["problems"]] for r in rows], [[], [], [], [], []])

    def test_at_most_three_issues_one_on_a_draft(self):
        props = [issue_p(id=f"i{n}") for n in range(4)] + [good()["lint"]]
        rows = ES.check_proposals(props, goals=GOALS)
        self.assertEqual([[c for c, _ in r["problems"]] for r in rows], [[], [], [], ["issue-cap"], []])
        rows = ES.check_proposals(props[:2], goals=dict(GOALS, status="draft"))
        self.assertEqual([[c for c, _ in r["problems"]] for r in rows], [[], ["issue-cap"]])

    def test_signals_do_not_look_up_goal_issue_web(self):
        self.assertEqual(codes_of(issue_p(evidence=["goal:6a33df0c", "issue:3", "web:https://e.x/"]),
                                  goals=GOALS, signal_ids=set()), [])

    def test_the_cli_reads_goals(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        pf, gf = os.path.join(d, "p.json"), os.path.join(d, "g.json")
        with open(pf, "w", encoding="utf-8") as f:
            json.dump([issue_p()], f)
        with open(gf, "w", encoding="utf-8") as f:
            json.dump(GOALS, f)
        out = io.StringIO()
        self.assertEqual(cli.main(["evolve", "check-proposal", pf, "--goals", gf], out=out), 0)
        self.assertIn(f"목표 — {gf} (6개)", out.getvalue())
        out = io.StringIO()
        self.assertEqual(cli.main(["evolve", "check-proposal", pf], out=out), ES.EXIT_REJECTED)
        self.assertIn("`goals-file`", out.getvalue())
        self.assertNotIn("목표 —", out.getvalue())
        with open(gf, "w", encoding="utf-8") as f:
            json.dump({"kind": "signals"}, f)
        self.assertEqual(cli.main(["evolve", "check-proposal", pf, "--goals", gf], out=io.StringIO()), 4)

    def test_evolve_apply_never_writes_an_issue_proposal(self):
        from gxengine import evolvepr
        rows = evolvepr.apply_proposals([issue_p()], tree=None, record={}, files={})
        self.assertEqual(rows, [])
        self.assertEqual(evolvepr.change_problems([issue_p()], [("M", ".claude/guild/evolution-log.md")],
                                                  lambda p: ([], [])), [])


if __name__ == "__main__":
    unittest.main()
