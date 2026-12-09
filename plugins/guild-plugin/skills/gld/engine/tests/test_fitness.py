"""1.2.0 M7: the fitness definition — schemas/fitness.schema.json and data/fitness.default.json.

Measurement only: no engine judgment reads the file (engine.py metrics fitness shows it against the current values).
The default's baselines come from design/guild/24-redesign/v120/baseline/ (outside this repository, so their numbers
are not re-read here); its targets are all null — a person's decision.
"""

import copy
import io
import json
import os
import re
import tempfile
import unittest

from gxengine import cli, complexity, health, measure, schema
from tests.helpers.gitrepo import git_env, run_git

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT = os.path.join(ENGINE, "data", "fitness.default.json")


def _default():
    with open(DEFAULT, encoding="utf-8") as f:
        return json.load(f)


def _criteria(fit):
    return [("success", c) for c in fit["success"]] + [("code_health", c) for c in fit["code_health"]]



NO_BASELINE_YET = ("goal-proposals-adopted",)          # 1.4.0 G1 GP8: no proposal issue made yet anywhere

class DefaultFile(unittest.TestCase):
    def test_valid(self):
        schema.validate(_default(), "fitness")

    def test_every_target_is_empty(self):
        """'진화 대상 표': 적합도 정의 = 제안만 — the plugin fills baselines, never a number to reach."""
        for part, c in _criteria(_default()):
            with self.subTest(c=c["id"]):
                self.assertIsNone(c["target"])

    def test_the_success_criteria_of_the_decision(self):
        """1.2.0-direction §7: human questions, rule stops, cost per Issue, replay agreement, PR review fix ratio."""
        fit = _default()
        self.assertEqual([(c["metric"], c["direction"]) for c in fit["success"]],
                         [("human-questions", "decrease"), ("rule-stops", "decrease"), ("cost-per-issue", "decrease"),
                          ("replay-agreement", "no-decrease"), ("pr-review-fix", "no-increase"),
                          ("post-merge-revert", "decrease"), ("post-merge-fix", "decrease"),      # 1.3.0 V12
                      ("goal-proposal-adoption", "increase")])                                 # 1.4.0 G1 GP8
        self.assertEqual([c["metric"] for c in fit["code_health"]],
                         ["complexity-large", "health-long-per-kloc", "health-deep-per-100", "health-dup-per-100",
                          "health-untested-hotspots", "health-import-cycles"])                    # 1.4.0 H1-5
        self.assertEqual({c["direction"] for c in fit["code_health"]}, {"no-increase"})
        self.assertEqual(fit["goals"], [])

    def test_ids_unique(self):
        ids = [c["id"] for _, c in _criteria(_default())]
        self.assertEqual(len(ids), len(set(ids)))

    def test_rule_is_a_reference_that_loads(self):
        """Code health refers to the D5 rule file (1.4.0 H1-5: the health rows to data/health/rule.json) instead of
        copying its lines."""
        for _, c in _criteria(_default()):
            if "rule" in c:
                with self.subTest(c=c["id"]):
                    path = os.path.join(ENGINE, *c["rule"].split("/"))
                    if c["metric"] in measure.HEALTH_TOTAL:
                        self.assertEqual(os.path.realpath(path), os.path.realpath(health.RULE_FILE))
                        health.load_rule(path)
                        continue
                    self.assertEqual(os.path.realpath(path), os.path.realpath(complexity.RULE_FILE))
                    complexity.load_rule(path)
        text = json.dumps(_default())
        self.assertNotIn("deep_per_100", text, "the rule's lines are not copied into the fitness file")

    def test_every_baseline_has_its_source(self):
        for _, c in _criteria(_default()):
            with self.subTest(c=c["id"]):
                b = c["baseline"]
                if c["id"] in NO_BASELINE_YET:                                 # 1.4.0 G1 GP8: nothing measured yet
                    self.assertEqual((b["repos"], c["target"]), ({}, None))
                    self.assertTrue(b["source"].startswith("none yet — "))
                    continue
                self.assertRegex(b["source"], r"\Adesign/guild/24-redesign/v1[234]0/baseline/[\w.-]+\.json \(")
                self.assertTrue(b["repos"])
                for v in b["repos"].values():
                    self.assertIsNotNone(v["value"])
                    self.assertGreater(v["n"], 0)

    def test_raw_counts_agree_with_the_ratios(self):
        for _, c in _criteria(_default()):
            for repo, v in c["baseline"]["repos"].items():
                m = re.fullmatch(r"(\d+)/(\d+)", v.get("raw", ""))
                if m:
                    with self.subTest(c=c["id"], repo=repo):
                        self.assertAlmostEqual(v["value"], int(m[1]) / int(m[2]), places=4)


class Shape(unittest.TestCase):
    def _bad(self, mutate):
        fit = _default()
        mutate(fit)
        self.assertFalse(schema.is_valid(fit, "fitness"))

    def test_refused(self):
        self._bad(lambda f: f["success"][0].pop("target"))                          # the empty target is said
        self._bad(lambda f: f["success"][0].__setitem__("metric", "happiness"))      # a metric measure has
        self._bad(lambda f: f["success"][0].__setitem__("direction", "down"))
        self._bad(lambda f: f["success"][0].__setitem__("decided", ""))
        self._bad(lambda f: f["code_health"][0].pop("rule"))                         # health refers to its rule
        self._bad(lambda f: f["code_health"][0].__setitem__("rule", "../rule.json"))
        self._bad(lambda f: f["success"][0]["baseline"]["repos"].__setitem__("word_app", {
            "value": 1, "n": 1, "group": "g"}))                                      # owner/name or *
        self._bad(lambda f: f["success"][0]["baseline"].pop("source"))
        self._bad(lambda f: f["success"][0].__setitem__("extra", 1))
        self._bad(lambda f: f["goals"].append({"target": 1}))                       # a goal has its text
        self._bad(lambda f: f.__setitem__("format", 2))

    def test_a_person_sets_a_target_and_goals_are_free(self):
        fit = _default()
        fit["success"][2]["target"] = 10.5
        fit["goals"].append({"text": "학습 지속률이 줄지 않는다", "owner": "product", "measure": "app analytics"})
        schema.validate(fit, "fitness")
        g = copy.deepcopy(fit)
        g["success"][0]["baseline"]["repos"]["*"] = {"value": None, "n": 0, "group": "없음"}
        schema.validate(g, "fitness")


# --- engine.py metrics fitness (measure.py) ---------------------------------------------------------------------------

RECORDS = os.path.join(ENGINE, "tests", "fixtures", "records")
REPO = "acme/app"


def _group():
    rep = measure.report(measure.scan(RECORDS, repos=[REPO]), records=RECORDS, now=0)
    return rep["repos"][REPO]["groups"]["전체"]


def _compare(same):
    return {"format": 1, "groups": {"run-vs-original": {"aggregate": {"sessions": same[1], "same": same}}}}


class Metrics(unittest.TestCase):
    def test_the_schema_names_exactly_the_metrics_measure_has(self):
        enum = schema.load_schema("fitness")["$defs"]["criterion"]["properties"]["metric"]["enum"]
        self.assertEqual(set(enum), set(measure.FITNESS_METRICS))

    def test_current_from_a_records_group(self):
        """tests/fixtures/records acme/app: 2 Issues, 4 needs_human stops, 3 rule-candidate stops, one done at $5."""
        m = _group()
        self.assertEqual(measure.current_of("human-questions", m), {"value": 2.0, "n": 2, "raw": "4/2"})
        self.assertEqual(measure.current_of("rule-stops", m), {"value": 1.5, "n": 2, "raw": "3/2"})
        self.assertEqual(measure.current_of("cost-per-issue", m)["value"], 5.0)
        self.assertEqual(measure.current_of("cost-per-issue", m)["n"], 1)
        self.assertIsNone(measure.current_of("pr-review-fix", m))                     # the M5 cell without --github
        m2 = dict(m, **{"pr-review-fix": {"review_fix": {"fixed": 1, "known": 4, "ratio": 0.25}}})
        self.assertEqual(measure.current_of("pr-review-fix", m2), {"value": 0.25, "n": 4, "raw": "1/4"})

    def test_current_from_replay_and_complexity(self):
        self.assertEqual(measure.current_of("replay-agreement", replay=_compare([23, 24]))["raw"], "23/24")
        self.assertIsNone(measure.current_of("replay-agreement", replay={"groups": {}}))
        self.assertEqual(measure.current_of("complexity-large", cx=(1, 4))["value"], 0.25)
        self.assertIsNone(measure.current_of("complexity-large", cx=(0, 0)))

    def test_no_issue_is_none_not_zero(self):
        m = dict(_group(), issues=0)
        for metric in ("human-questions", "rule-stops", "cost-per-issue", "pr-review-fix"):
            self.assertIsNone(measure.current_of(metric, m), metric)


class Rows(unittest.TestCase):
    def test_baseline_by_repository_any_case_then_all(self):
        fit = _default()
        rows = measure.fitness_rows(fit, {"DEKU-word-app/Word_App": _group()}, replay=_compare([24, 24]))
        by = {r["id"]: r for r in rows}
        self.assertEqual(by["fewer-human-questions"]["baseline"]["raw"], "10/13")
        self.assertEqual(by["fewer-human-questions"]["current"]["value"], 2.0)
        self.assertAlmostEqual(by["fewer-human-questions"]["change"], (2.0 - 0.7692) / 0.7692, places=3)
        self.assertEqual(by["replay-verdicts-agree"]["baseline"]["raw"], "24/24")      # the * value
        self.assertEqual(by["replay-verdicts-agree"]["change"], 0.0)
        self.assertEqual((by["pr-review-fix-not-up"]["current"], by["pr-review-fix-not-up"]["needs"]),
                         (None, "--github"))
        self.assertEqual(by["engine-prs-not-more-complex"]["needs"], "--git")
        self.assertEqual(by["engine-prs-not-more-complex"]["rule"], "data/measure/complexity-rule.json")
        self.assertEqual({r["target"] for r in rows}, {None})
        self.assertEqual([r["part"] for r in rows], ["success"] * 8 + ["code_health"] * 6)  # V12, G1 GP8, H1-5
        self.assertEqual((by["health-import-cycles-not-up"]["needs"], by["health-import-cycles-not-up"]["baseline"]
                          ["value"]), ("--health", 2))
        self.assertEqual((by["post-merge-fixes-down"]["current"], by["post-merge-fixes-down"]["needs"]),
                         (None, "--aftermath"))

    def test_unknown_repository_has_no_baseline_and_zero_baseline_no_change(self):
        rows = {r["id"]: r for r in measure.fitness_rows(_default(), {REPO: _group()})}
        self.assertIsNone(rows["fewer-human-questions"]["baseline"])
        self.assertIsNone(rows["fewer-human-questions"]["change"])
        self.assertIsNone(measure._change({"value": 0.0}, {"value": 0.5}))

    def test_markdown_says_undecided_and_needs(self):
        fit = _default()
        fit["success"][2]["target"] = 10.5
        fit["goals"] = [{"text": "학습 지속률이 줄지 않는다", "target": None}, {"text": "자유 문장"}]
        rep = {"generated_at": "x", "fitness_from": "f", "records": "r", "since": None, "until": None,
               "rows": measure.fitness_rows(fit, {"deku-word-app/word_app": _group()}), "goals": fit["goals"]}
        md = measure.fitness_markdown(rep)
        self.assertIn("| deku-word-app/word_app | 성공 기준 | 사람 질문 (이슈당 needs_human 정지) | 감소 | "
                      "0.77 (10/13) n=13 | 2.00 (4/2) n=2 | +160% | 미정 |", md)
        self.assertIn("| 10.50 |", md)
        self.assertIn("없음 (--github 필요)", md)
        self.assertIn("- 학습 지속률이 줄지 않는다 (기준 없음, 목표 미정)", md)
        self.assertIn("- 자유 문장\n", md)

    def test_goal_proposal_adoption_from_evolve_outcomes(self):
        """1.4.0 G1 GP8: the adoption row's current value is (adopted + done) / made of an evolve outcomes file; without
        one it says what it needs."""
        fit = _default()
        out = {"deku-word-app/word_app": {"kind": "evolve-outcomes", "made": 4, "adopted": 1, "done": 1}}
        row = next(r for r in measure.fitness_rows(fit, {"deku-word-app/word_app": _group()}, outcomes=out)
                   if r["id"] == "goal-proposals-adopted")
        self.assertEqual((row["current"], row["target"], row["baseline"]),
                         ({"value": 0.5, "n": 4, "raw": "2/4"}, None, None))
        row = next(r for r in measure.fitness_rows(fit, {"deku-word-app/word_app": _group()})
                   if r["id"] == "goal-proposals-adopted")
        self.assertEqual((row["current"], row["needs"]), (None, "--outcomes"))
        self.assertIsNone(measure.current_of("goal-proposal-adoption", outcomes={"made": 0, "adopted": 0, "done": 0}))

    def test_a_person_s_current_value_is_shown_as_written(self):
        """1.4.0 G1 GP3: goals[].current / at (a person's value) — shown; without them the bytes of before."""
        fit = _default()
        rows = measure.fitness_rows(fit, {"deku-word-app/word_app": _group()})
        base = {"generated_at": "x", "fitness_from": "f", "records": "r", "since": None, "until": None, "rows": rows}
        plain = [{"text": "학습 지속률이 줄지 않는다", "target": None}, {"text": "자유 문장"}]
        before = measure.fitness_markdown(dict(base, goals=plain))
        self.assertIn("- 학습 지속률이 줄지 않는다 (기준 없음, 목표 미정)\n- 자유 문장\n", before)
        self.assertNotIn("현재 ", before.split("## 목표 문서 성공 지표")[1])
        now = [{"text": "학습 지속률이 줄지 않는다", "target": None, "current": 0.34, "at": "2026-12-01"},
               {"text": "자유 문장", "current": 12}]
        fit["goals"] = now
        schema.validate(fit, "fitness")
        md = measure.fitness_markdown(dict(base, goals=now))
        self.assertIn("- 학습 지속률이 줄지 않는다 (기준 없음, 목표 미정) · 현재 0.34 (2026-12-01 사람 기록)\n", md)
        self.assertIn("- 자유 문장 · 현재 12 (사람 기록)\n", md)
        for bad in ({"text": "t", "current": "34%"}, {"text": "t", "at": "yesterday"}):
            fit["goals"] = [bad]
            with self.assertRaises(schema.ValidationError):
                schema.validate(fit, "fitness")


class AtBaseSha(unittest.TestCase):
    """The repository's .claude/guild/fitness.json is read from git at the ref, never from the working tree."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = git_env(self.tmp.name)
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(self.repo)
        self.git("init", "-q")
        self.write("README.md", "hi\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")

    def git(self, *args):
        return run_git(self.repo, *args, env=self.env)

    def write(self, path, text):
        full = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(text)

    def own(self):
        fit = _default()
        fit["success"] = fit["success"][:1]
        fit["success"][0]["target"] = 0.5
        return fit

    def test_absent_is_the_plugin_default(self):
        fit, where = measure.fitness_at(self.repo, environ=self.env)
        self.assertEqual(fit, _default())
        self.assertIn("플러그인 기본", where)

    def test_committed_file_replaces_the_default_uncommitted_does_not(self):
        self.write(measure.FITNESS_PATH, json.dumps(self.own()))
        fit, _ = measure.fitness_at(self.repo, environ=self.env)
        self.assertEqual(fit, _default())                                            # working tree only
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "fitness")
        fit, where = measure.fitness_at(self.repo, environ=self.env)
        self.assertEqual(fit, self.own())
        self.assertIn(measure.FITNESS_PATH, where)
        self.assertEqual(measure.fitness_at(self.repo, ref="main~1", environ=self.env)[0], _default())

    def test_a_bad_file_is_refused(self):
        for text in ("{", json.dumps(dict(self.own(), format=2)),
                     json.dumps(dict(self.own(), success=[dict(self.own()["success"][0], metric="joy")]))):
            with self.subTest(text=text[:20]):
                self.write(measure.FITNESS_PATH, text)
                self.git("add", "-A")
                self.git("commit", "-q", "-m", "bad")
                with self.assertRaises(measure.MeasureError):
                    measure.fitness_at(self.repo, environ=self.env)

    def test_a_symlink_is_refused(self):
        os.makedirs(os.path.join(self.repo, ".claude", "guild"))
        os.symlink("../../README.md", os.path.join(self.repo, measure.FITNESS_PATH))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "link")
        with self.assertRaises(measure.MeasureError):
            measure.fitness_at(self.repo, environ=self.env)

    def test_a_rule_that_does_not_load_is_refused(self):
        fit = _default()
        fit["code_health"][0]["rule"] = "data/measure/stop-classes.json"
        with self.assertRaises(measure.MeasureError):
            measure.check_fitness(fit)
        fit["code_health"][0]["rule"] = "data/measure/none.json"
        with self.assertRaises(measure.MeasureError):
            measure.check_fitness(fit)

    def test_cli_with_git_judges_the_engine_prs(self):
        self.write("docs/specs/7/procedure.yaml", "{}\n")
        self.write("lib/a.dart", "void a() {\n  print(1);\n}\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "feat: engine (#10)")
        out_json = os.path.join(self.tmp.name, "f.json")
        buf = io.StringIO()
        rc = cli.main(["metrics", "fitness", "--records", RECORDS, "--repo", REPO, "--git", self.repo,
                       "--since", "2000-01-01", "--json", out_json], environ=self.env, out=buf)
        self.assertEqual(rc, cli.EXIT_OK, buf.getvalue())
        with open(out_json, encoding="utf-8") as f:
            rows = {r["id"]: r for r in json.load(f)["rows"]}
        self.assertEqual(rows["engine-prs-not-more-complex"]["current"], {"value": 0.0, "n": 1, "raw": "0/1"})
        self.assertEqual(rows["fewer-human-questions"]["current"]["raw"], "4/2")
        for argv in (["--md", os.path.join(self.repo, "x.md")],                       # inside the repository
                     ["--repo", "acme/other"]):                                       # one repository with --git
            with self.subTest(argv=argv):
                self.assertEqual(cli.main(["metrics", "fitness", "--records", RECORDS, "--repo", REPO,
                                           "--git", self.repo, *argv], environ=self.env, out=io.StringIO()),
                                 cli.EXIT_REFUSED)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "x.md")))


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def run_cli(self, *argv):
        buf = io.StringIO()
        return cli.main(["metrics", *argv], environ={"HOME": self.tmp.name}, out=buf), buf.getvalue()

    def test_default_with_replay(self):
        replay = os.path.join(self.tmp.name, "compare.json")
        with open(replay, "w", encoding="utf-8") as f:
            json.dump(_compare([22, 24]), f)
        rc, out = self.run_cli("fitness", "--records", RECORDS, "--repo", REPO, "--replay", replay)
        self.assertEqual(rc, cli.EXIT_OK, out)
        self.assertIn("플러그인 기본 (data/fitness.default.json)", out)
        self.assertIn("| acme/app | 성공 기준 | 재생 판정 일치 (verdict·answer 같은 세션 비율) | 비감소 | "
                      "1.00 (24/24) n=24 | 0.92 (22/24) n=24 | -8% | 미정 |", out)

    def test_aftermath_rows(self):
        """1.3.0 V12: post-merge-revert / post-merge-fix read a `metrics aftermath --json` file of the repository; target
        null (미정); without the file the row says it needs --aftermath."""
        after = os.path.join(self.tmp.name, "after.json")
        with open(after, "w", encoding="utf-8") as f:
            json.dump({"kind": "aftermath", "repo": REPO, "groups": {"engine": {"prs": 8, "reverted": 1, "fixed": 2},
                                                                      "outside": {"prs": 20, "reverted": 0, "fixed": 3}}},
                      f)
        rc, out = self.run_cli("fitness", "--records", RECORDS, "--repo", REPO, "--aftermath", after)
        self.assertEqual(rc, cli.EXIT_OK, out)
        self.assertRegex(out, r"\| acme/app \| 성공 기준 \| [^|]*되돌[^|]* \| 감소 \| [^|]* \| 0.12 \(1/8\) n=8 \| [^|]* \| 미정 \|")
        self.assertRegex(out, r"\| acme/app \| 성공 기준 \| [^|]*후속 fix[^|]* \| 감소 \| [^|]* \| 0.25 \(2/8\) n=8 \|")
        rc, out = self.run_cli("fitness", "--records", RECORDS, "--repo", REPO)
        self.assertIn("없음 (--aftermath 필요)", out)
        self.assertEqual(measure.current_of("post-merge-fix", aftermath={"groups": {"engine": {"prs": 0, "fixed": 0}}}),
                         None)
        bad = os.path.join(self.tmp.name, "bad-after.json")
        with open(bad, "w", encoding="utf-8") as f:
            json.dump({"kind": "aftermath", "repo": None}, f)
        self.assertEqual(self.run_cli("fitness", "--records", RECORDS, "--aftermath", bad)[0], cli.EXIT_REFUSED)
        self.assertEqual(self.run_cli("--records", RECORDS, "--aftermath", after)[0], cli.EXIT_REFUSED)

    def test_outcomes_rows(self):
        """1.4.0 G1 GP8: goal-proposal-adoption reads an `evolve outcomes --json` file; a wrong file, or the option
        outside `metrics fitness`, is refused."""
        f1 = os.path.join(self.tmp.name, "outcomes.json")
        with open(f1, "w", encoding="utf-8") as f:
            json.dump({"kind": "evolve-outcomes", "repo": REPO, "made": 3, "adopted": 0, "done": 1}, f)
        rc, out = self.run_cli("fitness", "--records", RECORDS, "--repo", REPO, "--outcomes", f1)
        self.assertEqual(rc, cli.EXIT_OK, out)
        self.assertRegex(out, r"\| acme/app \| 성공 기준 \| 목표 제안 이슈 채택률[^|]* \| 증가 \| 없음 \| 0.33 \(1/3\) n=3 \| 없음 \| 미정 \|")
        rc, out = self.run_cli("fitness", "--records", RECORDS, "--repo", REPO)
        self.assertIn("없음 (--outcomes 필요)", out)
        bad = os.path.join(self.tmp.name, "bad-outcomes.json")
        with open(bad, "w", encoding="utf-8") as f:
            json.dump({"kind": "aftermath", "repo": REPO}, f)
        self.assertEqual(self.run_cli("fitness", "--records", RECORDS, "--outcomes", bad)[0], cli.EXIT_REFUSED)
        self.assertEqual(self.run_cli("--records", RECORDS, "--outcomes", f1)[0], cli.EXIT_REFUSED)

    def test_health_rows(self):
        """1.4.0 H1-5: the five code health rows read a `health show --json` snapshot of the repository; target null;
        without it they need --health; a file of another kind is refused, and --health belongs to fitness only."""
        snap = os.path.join(self.tmp.name, "health.json")
        with open(os.path.join(ENGINE, "tests", "fixtures", "contracts", "health-snapshot.example.json"), encoding="utf-8") as f:
            got = json.load(f)
        got["repo"] = REPO
        with open(snap, "w", encoding="utf-8") as f:
            json.dump(got, f)
        rc, out = self.run_cli("fitness", "--records", RECORDS, "--repo", REPO, "--health", snap)
        self.assertEqual(rc, cli.EXIT_OK, out)
        self.assertRegex(out, r"\| acme/app \| 코드 건강 \| 코드 건강: 천 줄당 긴 함수[^|]* \| 비증가 \| 없음 \| "
                              r"7.14 \(0123456789ab \(2026-12-09\)\) n=2 \| 없음 \| 미정 \|")
        self.assertIn("| 코드 건강: import 순환 (2파일 이상 강연결요소) | 비증가 | 없음 | 0 (", out)
        rc, out = self.run_cli("fitness", "--records", RECORDS, "--repo", REPO)
        self.assertIn("없음 (--health 필요)", out)
        self.assertIsNone(measure.current_of("health-dup-per-100", health={"totals": {"dup_per_100": None}}))
        bad = os.path.join(self.tmp.name, "bad.json")
        with open(bad, "w", encoding="utf-8") as f:
            json.dump({"kind": "aftermath", "repo": REPO}, f)
        self.assertEqual(self.run_cli("fitness", "--records", RECORDS, "--health", bad)[0], cli.EXIT_REFUSED)
        self.assertEqual(self.run_cli("--records", RECORDS, "--health", snap)[0], cli.EXIT_REFUSED)
        self.assertEqual(self.run_cli("aftermath", "--git", self.tmp.name, "--health", snap)[0], cli.EXIT_REFUSED)

    def test_refused(self):
        bad = os.path.join(self.tmp.name, "bad.json")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("{}")
        for argv in (["fitness", "--records", RECORDS, "--replay", bad],             # not a compare file
                     ["fitness", "--records", RECORDS, "--ref", "main"],             # --ref without --git
                     ["--records", RECORDS, "--replay", bad],                         # --replay is fitness's
                     ["complexity", "--git", self.tmp.name, "--replay", bad],
                     ["fitness", "--records", RECORDS, "--md", os.path.join(RECORDS, "x.md")]):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_cli(*argv)[0], cli.EXIT_REFUSED)
        self.assertFalse(os.path.exists(os.path.join(RECORDS, "x.md")))


if __name__ == "__main__":
    unittest.main()
