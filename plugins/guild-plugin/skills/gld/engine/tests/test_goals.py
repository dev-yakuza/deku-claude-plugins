"""1.4.0 G1 GP1: goals — a repository's goals read from its goal document (design v140/g1-goal-watch-design.md §2.1).

The documents below copy only the section structure of the two real charters (a confirmed one with plain bullets, a
draft one with numbered values, a preface paragraph and a closing paragraph around its non-goals) — never their text.
"""

import io
import json
import os
import tempfile
import unittest

from gxengine import cli, goals as G, schema
from tests.helpers.gitrepo import GitRepo

CONFIRMED = """---
title: Charter
status: confirmed
---
# Charter — sample

> a quote line is never an item

## 미션 (Mission)
Make a thing.

## 밸류 (Values)
- **Accuracy > speed** — a wrong answer costs more.
- **Privacy** — the least data, with consent.

## 목표 & 우선순위 (Goals & Priorities)
- Phase 0: two partners signed (also: sign-ups)
- Keep the remaining content accurate
  and searchable

## 논스코프 (Non-goals)
- Legal advice.
"""

DRAFT = """---
title: Charter
status: draft
---
# Charter — other

## 차별 포인트 (Differentiators)
1. **Fun** — not a goal section, never read.

## 밸류 (Values)
1. **Stability > features** — the sync layer first.
2. **Simple UX > many features**

## 목표 & 우선순위 (Goals & Priorities)
- Crash reports first when choosing sprint candidates.
- Fewer regressions in the hot spots.

## 논스코프 (Non-goals)
A principle from the research: the result is what is banned.

- **No payment through anxiety.** Example: streak protection.
- **No unreviewed content shown as correct.**

Other non-goals are filled by evolve.
"""


def reader(files):
    return lambda path: files[path].encode("utf-8") if isinstance(files.get(path), str) else files.get(path)


def kinds(rep, kind):
    return [it["text"] for it in rep["items"] if it["kind"] == kind]


class Sections(unittest.TestCase):
    def test_the_table_names_four_kinds(self):
        self.assertEqual(set(G.load_sections()), {"goal", "nongoal", "value", "metric"})

    def test_a_heading_matches_by_its_text_or_its_parenthesis(self):
        s = G.load_sections()
        self.assertEqual(G.heading_kind("목표 & 우선순위 (Goals & Priorities)", s), "goal")
        self.assertEqual(G.heading_kind("Non-goals", s), "nongoal")
        self.assertEqual(G.heading_kind("하지 않을 것", s), "nongoal")
        self.assertEqual(G.heading_kind("성공 지표", s), "metric")
        self.assertIsNone(G.heading_kind("미션 (Mission)", s))
        self.assertIsNone(G.heading_kind("차별 포인트 (Differentiators)", s))


class Charter(unittest.TestCase):
    def test_a_confirmed_charter(self):
        rep = G.collect(reader({G.CHARTER_PATH: CONFIRMED}))
        self.assertEqual((rep["source"], rep["status"], rep["empty"]), ("charter", "confirmed", False))
        self.assertEqual(kinds(rep, "goal"), ["Phase 0: two partners signed (also: sign-ups)",
                                              "Keep the remaining content accurate and searchable"])
        self.assertEqual(kinds(rep, "nongoal"), ["Legal advice."])
        self.assertEqual(len(kinds(rep, "value")), 2)
        goal = next(it for it in rep["items"] if it["kind"] == "goal")
        self.assertEqual(goal["at"], f"{G.CHARTER_PATH}:17")
        self.assertRegex(goal["id"], G.ID_RE)
        self.assertEqual(rep["documents"][0]["role"], "charter")
        self.assertRegex(rep["documents"][0]["hash"], r"^[0-9a-f]{12}$")

    def test_a_draft_charter_with_numbered_values_and_paragraphs_around_the_list(self):
        rep = G.collect(reader({G.CHARTER_PATH: DRAFT}))
        self.assertTrue(G.is_draft(rep))
        self.assertEqual(kinds(rep, "nongoal"), ["**No payment through anxiety.** Example: streak protection.",
                                                 "**No unreviewed content shown as correct.**"])
        self.assertEqual(kinds(rep, "value"), ["**Stability > features** — the sync layer first.",
                                               "**Simple UX > many features**"])
        self.assertNotIn("Fun", json.dumps(rep))

    def test_a_section_without_a_list_gives_its_paragraphs(self):
        doc = "## Goals\nFirst goal line\ncontinues here.\n\nSecond goal.\n## Values\n"
        rep = G.collect(reader({G.CHARTER_PATH: doc}))
        self.assertEqual(kinds(rep, "goal"), ["First goal line continues here.", "Second goal."])

    def test_the_id_does_not_move_with_blanks_or_the_list_mark(self):
        a = G.collect(reader({G.CHARTER_PATH: CONFIRMED}))
        b = G.collect(reader({G.CHARTER_PATH: CONFIRMED.replace("- Legal advice.", "*   Legal   advice.")}))
        self.assertEqual(G.ids(a, "nongoal"), G.ids(b, "nongoal"))
        c = G.collect(reader({G.CHARTER_PATH: CONFIRMED.replace("Legal advice.", "Legal advice!")}))
        self.assertNotEqual(G.ids(a, "nongoal"), G.ids(c, "nongoal"))

    def test_the_same_text_in_two_kinds_has_two_ids(self):
        self.assertNotEqual(G.item_id("goal", "x"), G.item_id("nongoal", "x"))

    def test_a_heading_inside_a_code_fence_is_text(self):
        doc = "## Goals\n- one\n```\n## Values\n```\n- two\n"
        self.assertEqual(kinds(G.collect(reader({G.CHARTER_PATH: doc})), "goal"), ["one", "two"])


class GoalsFirst(unittest.TestCase):
    GOALS = ("---\nstatus: confirmed\nsources:\n  - docs/roadmap.md\n  - docs/plan.pdf\n---\n"
             "## 목표\n- Ship the onboarding.\n## 하지 않을 것\n- No ads.\n## 성공 지표\n- Day-7 retention\n")

    def test_goals_md_wins_and_the_charter_is_not_read(self):
        rep = G.collect(reader({G.GOALS_PATH: self.GOALS, G.CHARTER_PATH: CONFIRMED,
                                "docs/roadmap.md": "# Roadmap\n## Q1\n- onboarding\nplain text\n"}))
        self.assertEqual(rep["source"], "goals")
        self.assertEqual(kinds(rep, "goal"), ["Ship the onboarding."])
        self.assertEqual(kinds(rep, "nongoal"), ["No ads."])
        self.assertEqual(kinds(rep, "metric"), ["Day-7 retention"])
        self.assertEqual(kinds(rep, "source"), ["Roadmap", "Q1", "onboarding"])
        self.assertNotIn("Legal advice.", json.dumps(rep))
        self.assertTrue(any("docs/plan.pdf" in n and "md" in n for n in rep["notes"]))

    def test_sources_at_most_three_and_each_at_most_64_kib(self):
        files = {G.GOALS_PATH: "---\nsources: [a.md, b.md, big.md, d.md, ../e.md]\n---\n## Goals\n- g\n",
                 "a.md": "# A\n", "b.md": "# B\n", "big.md": "# " + "x" * G.SOURCE_MAX_BYTES, "d.md": "# D\n"}
        rep = G.collect(reader(files))
        self.assertEqual(kinds(rep, "source"), ["A", "B"])
        notes = " ".join(rep["notes"])
        self.assertIn("big.md", notes)
        self.assertIn("d.md", notes)
        self.assertIn("../e.md", notes)
        self.assertNotIn("D", kinds(rep, "source"))

    def test_sources_of_a_charter_are_not_read(self):
        doc = "---\nsources: [a.md]\n---\n## Goals\n- g\n"
        rep = G.collect(reader({G.CHARTER_PATH: doc, "a.md": "# A\n"}))
        self.assertEqual(kinds(rep, "source"), [])


class NoGoals(unittest.TestCase):
    def test_no_document(self):
        rep = G.collect(reader({}))
        self.assertEqual((rep["source"], rep["empty"], rep["items"]), (None, True, []))
        self.assertIn("기본 줄에 없음", rep["notes"][0])

    def test_an_empty_goal_section(self):
        rep = G.collect(reader({G.CHARTER_PATH: "## Goals\n\n## Values\n- v\n"}))
        self.assertTrue(rep["empty"])
        self.assertIn("목표 절이 비어 있음", rep["notes"][0])

    def test_an_empty_goals_md_does_not_fall_back_to_the_charter(self):
        rep = G.collect(reader({G.GOALS_PATH: "# nothing yet\n", G.CHARTER_PATH: CONFIRMED}))
        self.assertEqual((rep["source"], rep["empty"]), ("goals", True))


class Metrics(unittest.TestCase):
    def test_fitness_goals_become_metric_items(self):
        rep = G.collect(reader({G.CHARTER_PATH: CONFIRMED}),
                        fitness_goals=[{"id": "d7", "text": "Day-7 retention", "baseline": 0.3, "target": None,
                                        "current": 0.34, "at": "2026-12-01"}, {"text": ""}])
        m = [it for it in rep["items"] if it["kind"] == "metric"]
        self.assertEqual(len(m), 1)
        self.assertEqual({k: m[0][k] for k in ("name", "baseline", "target", "current", "measured_at")},
                         {"name": "d7", "baseline": 0.3, "target": None, "current": 0.34, "measured_at": "2026-12-01"})
        self.assertEqual(m[0]["at"], f"{G.FITNESS_PATH}:goals[0]")
        self.assertIn("fitness", [d["role"] for d in rep["documents"]])


class Schema(unittest.TestCase):
    def test_a_report_with_its_head_is_valid(self):
        rep = G.collect(reader({G.GOALS_PATH: GoalsFirst.GOALS, "docs/roadmap.md": "# R\n"}),
                        fitness_goals=[{"text": "t", "current": 1}])
        rep.update(format=G.FORMAT, kind="goals", repo="o/r", ref="origin/HEAD", sha="a" * 40)
        schema.validate(rep, schema.load_schema("goals-v1"))

    def test_the_sections_file_is_plugin_data(self):
        self.assertTrue(os.path.isfile(G.SECTIONS_FILE))


class Show(unittest.TestCase):
    """GP2: engine.py goals show reads the repository's default line — the working folder never counts."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.tmp)
        self.repo = GitRepo.create(self.tmp, files={G.CHARTER_PATH: CONFIRMED})

    def run_cli(self, *extra):
        out = io.StringIO()
        rc = cli.main(["goals", "show", "--repo", "o/r", "--repo-dir", self.repo.path, *extra],
                      environ=dict(self.repo.env), out=out)
        return rc, out.getvalue()

    def test_the_committed_charter(self):
        rep = G.show("o/r", self.repo.path, self.repo.env)
        schema.validate(rep, schema.load_schema("goals-v1"))
        self.assertEqual(rep["sha"], self.repo.head())
        self.assertEqual(rep["source"], "charter")
        rc, text = self.run_cli()
        self.assertEqual(rc, 0)
        self.assertTrue(text.startswith(f"목표 출처: {G.CHARTER_PATH} (confirmed)"))

    def test_a_working_folder_change_is_not_read(self):
        self.repo.write(G.GOALS_PATH, "## Goals\n- only here\n")
        self.repo.write(G.CHARTER_PATH, "## Goals\n- changed here\n")
        rep = G.show("o/r", self.repo.path, self.repo.env)
        self.assertEqual(rep["source"], "charter")
        self.assertNotIn("here", json.dumps(rep))

    def test_a_local_commit_not_pushed_is_not_the_default_line(self):
        self.repo.write(G.GOALS_PATH, "## Goals\n- local only\n")
        self.repo.commit("local")
        self.assertEqual(G.show("o/r", self.repo.path, self.repo.env)["source"], "charter")
        self.repo.push("main")
        self.assertEqual(G.show("o/r", self.repo.path, self.repo.env)["source"], "goals")

    def test_no_document_says_so_on_the_first_line(self):
        self.repo.git("rm", "-q", G.CHARTER_PATH)
        self.repo.commit("no charter")
        self.repo.push("main")
        rc, text = self.run_cli()
        self.assertEqual(rc, 0)
        self.assertEqual(text.split("\n")[:2], [G.NO_GOALS, G.DECIDE_LINE])

    def test_fitness_goals_are_read_from_the_line(self):
        self.repo.write(G.FITNESS_PATH, json.dumps({"goals": [{"text": "Day-7 retention", "current": 0.3}]}))
        self.repo.commit("fitness")
        self.repo.push("main")
        rep = G.show("o/r", self.repo.path, self.repo.env)
        self.assertEqual([it["text"] for it in rep["items"] if it["kind"] == "metric"], ["Day-7 retention"])

    def test_json_and_md_files_and_never_inside_the_repository(self):
        j, md = os.path.join(self.tmp, "g.json"), os.path.join(self.tmp, "g.md")
        rc, _ = self.run_cli("--json", j, "--md", md)
        self.assertEqual(rc, 0)
        with open(j, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["kind"], "goals")
        with open(md, encoding="utf-8") as f:
            self.assertIn("| `goal:", f.read())
        rc, text = self.run_cli("--json", os.path.join(self.repo.path, "g.json"))
        self.assertEqual(rc, 4)
        self.assertIn("refused:", text)
        rc, text = self.run_cli("--json", "-")
        self.assertEqual(json.loads(text)["repo"], "o/r")

    def test_no_folder_is_refused(self):
        out = io.StringIO()
        rc = cli.main(["goals", "show", "--repo", "o/r", "--repo-dir", os.path.join(self.tmp, "none")],
                      environ=dict(self.repo.env), out=out)
        self.assertEqual(rc, 4)


class Document(unittest.TestCase):
    """commands/engine/evolve.md: the goals show call parses, and every option and kind is named."""

    def test_the_documented_call_parses_and_every_option_is_named(self):
        import re
        doc = os.path.join(os.path.dirname(G.ENGINE_DIR), "commands", "engine", "evolve.md")
        with open(doc, encoding="utf-8") as f:
            text = f.read()
        calls = re.findall(r"^python3 -I <<SKILL_DIR>>/engine/engine\.py (goals show .+)$", text, re.M)
        self.assertEqual(len(calls), 1)
        fill = {"OWNER/REPO": "o/r", "REPO_ROOT": "/x"}
        args = cli.build_parser().parse_args([fill.get(a, a) for a in calls[0].split()])
        self.assertEqual((args.command, args.action, args.json), ("goals", "show", "-"))
        sub = cli.build_parser()._subparsers._group_actions[0].choices["goals"]._subparsers._group_actions[0]
        for a in sub.choices["show"]._actions:
            for o in a.option_strings:
                if o.startswith("--") and o != "--help":
                    self.assertIn(o, text)
        for word in G.KINDS + (G.GOALS_PATH, G.CHARTER_PATH, G.NO_GOALS, "sources:", "goals-v1"):
            self.assertIn(word, text)


class EvolvePhase(unittest.TestCase):
    """GP7: commands/evolve.md Phase 3b — only with features.goal-proposals; its calls parse; the rules it states."""

    def test_the_goal_phase(self):
        import re
        doc = os.path.join(os.path.dirname(G.ENGINE_DIR), "commands", "evolve.md")
        with open(doc, encoding="utf-8") as f:
            text = f.read()
        part = text[text.index("## Phase 3b"):text.index("## Phase 4")]
        sub = {"<owner>/<repo>": "o/r", "<abs-repo-path>": "/r", "<evolve-dir>": "/e", "<n>": "7"}
        calls = re.findall(r"python3 -I\s+<<SKILL_DIR>>/engine/engine\.py ([a-z].+?)(?:`|$)", part, re.M)
        seen = set()
        for c in calls:
            for k, v in sub.items():
                c = c.replace(k, v)
            args = cli.build_parser().parse_args(c.split())
            seen.add((args.command, getattr(args, "action", None)))
            if (args.command, getattr(args, "action", None)) == ("evolve", "check-proposal"):
                self.assertEqual(args.goals, "/e/goals.json")
        self.assertEqual(seen, {("taken", None), ("goals", "show"), ("evolve", "check-proposal"),
                                ("evolve", "issues")})
        for word in ("features.goal-proposals", "skip this phase whole", G.NO_GOALS, "never draft, edit",
                     "At most 3 a\n   run, 1 when", "**never the only evidence besides the goal**", "one lens only",
                     "--goals-only", "no worktree, no commit, no PR", "a goal id alone"):
            self.assertIn(word, part)
        self.assertIn("`--goals-only` (1.4.0 G1, only with `features.goal-proposals`", text)


if __name__ == "__main__":
    unittest.main()
