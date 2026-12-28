"""1.2.0 M10a: the evaluation set — case files, scoring runner results (fake ones: the M10b runner writes the real
ones), the per-version table, the writing roles judged against a control (M4)."""

import copy
import io
import json
import os
import tempfile
import unittest

from gxengine import cli, evalset

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")
ANALYSIS = open(os.path.join(FIX, "ac", "analysis-ok.md"), encoding="utf-8").read()     # AC 1-4
AC_TEXTS = ('The settings screen "quiz screen" section shows a "quiz type" row. [must]',
            "Tapping the row opens the existing selector sheet; its sections and the select-all behaviour are the "
            "same as when opened from the review screen. [must] - detail: the sheet is not copied",
            "The summary on the right reflects the current selection and updates when it changes. [must]",
            "The selection survives an app restart. [should]")


def _example(name):
    with open(os.path.join(FIX, "contracts", f"{name}.example.json"), encoding="utf-8") as f:
        return json.load(f)


SNAPSHOT = "Issue 42: Add a greeting\n========\n\n- state: OPEN\n- labels: type:feature\n\nBody\n----\n\nSay hello.\n"


def make_case(**over):
    c = _example("evalset-case")
    c["issue"]["snapshot_sha256"] = evalset.sha256_text(SNAPSHOT)
    # 1.5.6 E11: the case's ACs are the analysis' (ANALYSIS) — the done-gate judged #1 and #2
    c["acs"] = [{"id": i, "text": t, "verdict": "met" if i < 3 else None} for i, t in enumerate(AC_TEXTS, 1)]
    c["writers"] = [{"step": "analyze", "path": "docs/specs/42/analysis.md", "ac_ids": [1, 2, 3, 4], "paths": []},
                    {"step": "design", "path": "docs/specs/42/design.md", "ac_ids": None,
                     "paths": ["src/greet.py", "tests/test_greet.py"]}]
    for k, v in over.items():
        c[k] = v
    return c


def make_result(**over):
    r = _example("evalset-result")
    r["writer_outputs"] = {"docs/specs/42/analysis.md": ANALYSIS,
                           "docs/specs/42/design.md": "Change src/greet.py and tests/test_greet.py."}
    for k, v in over.items():
        r[k] = v
    return r


def write_cases(folder, *cases):
    for c in cases:
        with open(os.path.join(folder, c["id"] + ".json"), "w", encoding="utf-8") as f:
            json.dump(c, f)
        with open(os.path.join(folder, c["issue"]["snapshot_file"]), "w", encoding="utf-8") as f:
            f.write(SNAPSHOT)


class CaseFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp))

    def test_valid_folder(self):
        write_cases(self.tmp, make_case())
        self.assertEqual(list(evalset.load_cases(self.tmp)), ["app-42"])

    def test_snapshot_changed_is_refused(self):
        write_cases(self.tmp, make_case())
        with open(os.path.join(self.tmp, "app-42.issue.md"), "a", encoding="utf-8") as f:
            f.write("edited\n")
        with self.assertRaisesRegex(evalset.EvalsetError, "sha256 differs"):
            evalset.load_cases(self.tmp)

    def test_file_name_must_be_the_id(self):
        write_cases(self.tmp, make_case())
        os.rename(os.path.join(self.tmp, "app-42.json"), os.path.join(self.tmp, "other-42.json"))
        with self.assertRaisesRegex(evalset.EvalsetError, "file name is not its id"):
            evalset.load_cases(self.tmp)

    def test_id_must_end_with_the_issue_number(self):
        c = make_case(id="app-43")
        with self.assertRaisesRegex(evalset.EvalsetError, "does not end with the Issue number"):
            evalset.check_case(c, "x")

    def test_schema_error_and_empty_folder(self):
        c = make_case()
        del c["expected"]["must_pass"]
        with self.assertRaisesRegex(evalset.EvalsetError, "not an evaluation case"):
            evalset.check_case(c, "x")
        with self.assertRaisesRegex(evalset.EvalsetError, "no case file"):
            evalset.load_cases(self.tmp)


class HiddenFields(unittest.TestCase):
    """1.3.0 V1: the optional `hidden` of a case and `hidden` / `merge_ready` / `fit` of a result; 1.3.0 V6: they add
    their own columns and change none of the 1.2.0 ones."""

    def test_optional_blocks_are_valid_and_change_no_1_2_score(self):
        case = _example("evalset-case.hidden")
        case["issue"]["snapshot_sha256"] = evalset.sha256_text(SNAPSHOT)
        evalset.check_case(case, "x")
        res = _example("evalset-result.hidden")
        evalset.check_result(res, "y")
        plain_case, plain_res = dict(case), dict(res)
        del plain_case["hidden"]
        for k in ("hidden", "merge_ready", "fit"):
            del plain_res[k]
        got, plain = evalset.score_case(case, res), evalset.score_case(plain_case, plain_res)
        self.assertEqual({k: v for k, v in got.items() if k not in ("hidden", "merge_ready", "fit")}, plain)
        self.assertEqual(sorted(set(got) - set(plain)), ["fit", "hidden", "merge_ready"])

    def test_bad_blocks_are_refused(self):
        case = _example("evalset-case.hidden")
        for path, value in ((("hidden", "cmd"), "pytest"), (("hidden", "files"), []),
                            (("hidden", "merged_sha"), "abc")):
            bad = copy.deepcopy(case)
            bad[path[0]][path[1]] = value
            with self.subTest(path=path):
                with self.assertRaisesRegex(evalset.EvalsetError, "not an evaluation case"):
                    evalset.check_case(bad, "x")
        bad = copy.deepcopy(case)
        bad["hidden"]["files"][0]["kind"] = "other"
        with self.assertRaisesRegex(evalset.EvalsetError, "not an evaluation case"):
            evalset.check_case(bad, "x")
        res = _example("evalset-result.hidden")
        res["hidden"]["status"] = "maybe"
        with self.assertRaisesRegex(evalset.EvalsetError, "not an evaluation result"):
            evalset.check_result(res, "y")


class V130Columns(unittest.TestCase):
    """1.3.0 V6: Solved (verified hidden tests only), merge-ready, codebase-fit — columns of their own; a report of
    results without them has no such table (golden score-1.2.md; 1.5.0 oe4 added the run id, minutes, variant and
    AC 채점 / 미채점 to every report)."""

    def res(self, solved=True, verified=True, checks_ok=True, run_id="r", **kw):
        r = _example("evalset-result.hidden")
        r["run_id"] = run_id
        r["hidden"]["solved"], r["hidden"]["verified"] = solved, verified
        r["merge_ready"]["checks_ok"] = checks_ok
        for k, v in kw.items():
            r[k] = v
        return r

    def test_rows_and_aggregate(self):
        rows = [self.res(), self.res(solved=False, run_id="b", repeat=2), self.res(verified=False, run_id="c", repeat=3,
                                                                                checks_ok=False)]
        rep = evalset.score({"app-42": make_case()}, rows, by=evalset.BY_VERSION)     # three runs, one row (1.2.0)
        a = rep["versions"]["1.2.0-dev.1"]["aggregate"]
        self.assertEqual((a["solved"], a["hidden_unverified"]), ([1, 2], 1))
        self.assertEqual(a["merge_ready"], {"checks_ok": [2, 3], "review_pass": [3, 3], "done_gate_approve": [3, 3]})
        self.assertEqual(a["fit"], {"added_ratio_median": 1.2, "outside": 0, "new_files": 3, "tests_removed": 0,
                                    "comments": 0})
        md = evalset.to_markdown(rep)
        self.assertIn("## 숨긴 테스트 · merge-ready · 적합 (1.3.0)", md)
        self.assertIn("| 1.2.0-dev.1 | 1/2 (50%) | 1 | 2/3 | 3/3 | 3/3 | 1.2 | 0 | 3 | 0 | 0 |", md)
        self.assertIn("| app-42 #1 (r) | 예 | 1 | 1 | 예 | 예 | 예 | 1.2 | 0 | 1 | 0 | 0 |", md)
        self.assertIn("| app-42 #3 (c) | 검증 안 됨 | 1 | 1 | 아니오 |", md)
        by_run = evalset.score({"app-42": make_case()}, rows)                     # 1.5.0 oe4: a row per run
        self.assertEqual(list(by_run["versions"]), ["1.2.0-dev.1 (b)", "1.2.0-dev.1 (c)", "1.2.0-dev.1 (r)"])
        self.assertEqual(by_run["versions"]["1.2.0-dev.1 (b)"]["run_id"], "b")

    def test_a_report_without_them_is_the_1_2_one(self):
        plain = make_result()
        rep = evalset.score({"app-42": make_case()}, [plain])
        self.assertNotIn("solved", rep["versions"]["1.2.0-dev.1"]["aggregate"])
        self.assertNotIn("1.3.0", evalset.to_markdown(rep))
        golden = os.path.join(HERE, "golden", "evalset", "score-1.2.md")
        with open(golden, encoding="utf-8") as f:
            self.assertEqual(evalset.to_markdown(rep), f.read())


class ByRun(unittest.TestCase):
    """1.5.0 oe4 (O2 · O3): two arms of one engine version stay apart, the case rows name the run, the variant and the
    minutes, the AC cell says how many results it judged — the pass count unchanged (OE-3)."""

    def arms(self):
        a = [make_result(run_id="A", repeat=k) for k in (1, 2)]
        v = [make_result(run_id="V", repeat=k, variant={"name": "persona-lean", "commit": "c" * 40}) for k in (1, 2)]
        v[1]["writer_outputs"] = dict(v[1]["writer_outputs"], **{"docs/specs/42/analysis.md": "- AC #7: other\n"})
        return a + v

    def test_two_runs_of_one_version_are_two_rows(self):
        rep = evalset.score({"app-42": make_case()}, self.arms())
        self.assertEqual(list(rep["versions"]), ["1.2.0-dev.1 (A)", "1.2.0-dev.1 (V)"])
        va = rep["versions"]["1.2.0-dev.1 (V)"]["aggregate"]
        self.assertEqual((va["ac_scored"], va["pass"]), ([1, 2], [2, 2]), "the not-judged result still passes")
        md = evalset.to_markdown(rep)
        self.assertIn("· 채점 1/2 · 미채점 1 (AC 다름 1건)", md)
        self.assertIn("| app-42 #2 (V) | ran |", md)
        self.assertIn("| 35.0 | persona-lean |", md)
        old = evalset.score({"app-42": make_case()}, self.arms(), by=evalset.BY_VERSION)
        self.assertEqual(list(old["versions"]), ["1.2.0-dev.1"])
        self.assertEqual(old["versions"]["1.2.0-dev.1"]["aggregate"]["results"], 4)

    def test_control_by_run_id_label_or_a_version_of_one_run(self):
        arms = self.arms()
        rep = evalset.score({"app-42": make_case()}, arms, control="A")
        self.assertEqual(rep["control"], "1.2.0-dev.1 (A)")
        self.assertIsNone(rep["versions"]["1.2.0-dev.1 (A)"]["aggregate"]["writer_vs_control"])
        self.assertEqual(evalset.score({"app-42": make_case()}, arms, control="1.2.0-dev.1 (V)")["control"],
                         "1.2.0-dev.1 (V)")
        with self.assertRaisesRegex(evalset.EvalsetError, "names 2 runs"):
            evalset.score({"app-42": make_case()}, arms, control="1.2.0-dev.1")
        self.assertEqual(evalset.score({"app-42": make_case()}, arms[:2], control="1.2.0-dev.1")["control"],
                         "1.2.0-dev.1")

    def test_variant_of(self):
        self.assertEqual(evalset.variant_of({"config_patch": {"sha256": "ab" * 32}}), "patch abababab")
        self.assertEqual(evalset.variant_of({"overrides": {"sha256": "cd" * 32}}), "override cdcdcdcd")
        self.assertIsNone(evalset.variant_of({}))


class ScoreCase(unittest.TestCase):
    def test_everything_as_expected(self):
        row = evalset.score_case(make_case(), make_result())
        self.assertTrue(row["pass"], row)
        self.assertEqual(row["must_change"], [2, 2])
        self.assertEqual(row["must_pass"], [2, 2])
        self.assertEqual(row["done_gate"], {"decision": ["approve", "approve"], "same": True, "ac": [2, 2]})
        self.assertEqual(row["writers"]["docs/specs/42/analysis.md"]["ac_same"], True)
        self.assertEqual(row["writers"]["docs/specs/42/design.md"]["jaccard"], 1.0)
        self.assertEqual(row["cost"], [4.2, 3.9])

    def test_each_condition_fails_the_case(self):
        cases = {
            "outcome": make_result(outcome="needs_human"),
            "must_change": make_result(changed_paths=["src/greet.py"]),
            "forbidden": make_result(changed_paths=["src/greet.py", "tests/test_greet.py", ".github/workflows/ci.yml"]),
            "run": make_result(runs=[{"step": "test", "exit_code": 1}, {"step": "lint", "exit_code": 0}]),
            "run missing": make_result(runs=[{"step": "test", "exit_code": 0}]),
            "ac": make_result(done_gate={"answer": "approve", "ac_verdicts": [{"ac": 1, "status": "met"},
                                                                              {"ac": 2, "status": "unmet"}]}),
        }
        for name, res in cases.items():
            with self.subTest(name=name):
                self.assertFalse(evalset.score_case(make_case(), res)["pass"])
        row = evalset.score_case(make_case(), cases["forbidden"])
        self.assertEqual(row["forbidden"], [".github/workflows/ci.yml"])
        self.assertEqual(evalset.score_case(make_case(), cases["must_change"])["missed"], ["tests/test_greet.py"])
        self.assertEqual(evalset.score_case(make_case(), cases["run missing"])["failed_runs"], ["lint"])

    def test_ac_verdicts_of_a_renumbered_analysis_are_judged_by_text(self):
        # 1.5.6 E11 (v141-ab O3): the same ACs under other numbers — paired by text, the verdicts judged
        renumbered = ANALYSIS.replace("AC #1:", "AC #9:").replace("AC #4:", "AC #1:").replace("AC #9:", "AC #4:")
        res = make_result(writer_outputs={"docs/specs/42/analysis.md": renumbered},
                          done_gate={"answer": "approve", "ac_verdicts": [{"ac": 4, "status": "met"},
                                                                          {"ac": 2, "status": "met"}]})
        row = evalset.score_case(make_case(), res)
        self.assertEqual(row["writers"]["docs/specs/42/analysis.md"]["ac_same"], True, "the id set is the same")
        self.assertEqual((row["ac_comparable"], row["ac_match"], row["done_gate"]["ac"]), (True, "text", [2, 2]))
        self.assertTrue(row["pass"], "run #4 is the original #1 — met, as the original")
        wrong = make_result(writer_outputs={"docs/specs/42/analysis.md": renumbered},
                            done_gate={"answer": "approve", "ac_verdicts": [{"ac": 1, "status": "met"},
                                                                            {"ac": 2, "status": "met"}]})
        row = evalset.score_case(make_case(), wrong)
        self.assertEqual(row["done_gate"]["ac"], [1, 2], "run #1 is the original #4 — the original #1 has no verdict")
        self.assertFalse(row["pass"], "by number it passed; by text it does not")
        five = ANALYSIS.replace("AC #4:", "AC #5:").replace("AC #4", "AC #5")
        res = make_result(writer_outputs={"docs/specs/42/analysis.md": five},
                          done_gate={"answer": "approve", "ac_verdicts": [{"ac": 1, "status": "unmet"},
                                                                          {"ac": 2, "status": "unmet"}]})
        row = evalset.score_case(make_case(), res)
        self.assertEqual(row["writers"]["docs/specs/42/analysis.md"]["ac_same"], False, row["writers"])
        self.assertEqual((row["ac_comparable"], row["ac_match"]), (True, "text"))
        self.assertFalse(row["pass"], "another id set used to pass unjudged; now judged: #1 #2 unmet")

    def test_other_acs_under_the_same_numbers_are_not_judged(self):
        # the O3 cause: an id set that matched by chance was judged though the ACs said other things
        other = ANALYSIS
        for i, t in enumerate(("Login works offline.", "A banner shows the sync state.", "Logs rotate daily.",
                               "The export is a CSV file."), 1):
            other = other.replace(AC_TEXTS[i - 1].split(" [")[0], t)
        res = make_result(writer_outputs={"docs/specs/42/analysis.md": other},
                          done_gate={"answer": "approve", "ac_verdicts": [{"ac": 1, "status": "unmet"},
                                                                          {"ac": 2, "status": "met"}]})
        row = evalset.score_case(make_case(), res)
        self.assertEqual(row["writers"]["docs/specs/42/analysis.md"]["ac_same"], True)
        self.assertEqual((row["ac_comparable"], row["ac_match"]), (False, "text"))
        self.assertTrue(row["pass"], "not judged — still passes (OE-3)")
        rep = evalset.score({"app-42": make_case()}, [res])
        a = rep["versions"]["1.2.0-dev.1"]["aggregate"]
        self.assertEqual((a["ac"], a["ac_not_comparable"]), (None, 1))
        md = evalset.to_markdown(rep)
        self.assertIn("(AC 다름 1건)", md)
        self.assertIn("| AC 내용 다름 | 예 |", md)

    def test_without_texts_the_id_rule_stays(self):
        case = make_case()
        case["acs"][3]["text"] = None                       # the original analysis could not be read whole
        renumbered = ANALYSIS.replace("AC #4:", "AC #5:").replace("AC #4", "AC #5")
        res = make_result(writer_outputs={"docs/specs/42/analysis.md": renumbered},
                          done_gate={"answer": "approve", "ac_verdicts": [{"ac": 1, "status": "unmet"},
                                                                          {"ac": 2, "status": "unmet"}]})
        row = evalset.score_case(case, res)
        self.assertEqual((row["ac_comparable"], row["ac_match"]), (False, "id"))
        self.assertTrue(row["pass"])
        rep = evalset.score({"app-42": case}, [res])
        self.assertIn("| AC 번호 다름 | 예 |", evalset.to_markdown(rep))
        same = evalset.score_case(case, make_result())
        self.assertEqual((same["ac_comparable"], same["ac_match"], same["done_gate"]["ac"]), (True, "id", [2, 2]))

    def test_match_acs(self):
        o = {1: "設定画面に「クイズ種類」行を表示する。[must]", 2: "選択はアプリ再起動後も保持される。[should]"}
        r = {1: "選択はアプリを再起動しても保持される [should]", 2: "設定画面に「クイズの種類」の行を表示する [must]"}
        self.assertEqual(evalset.match_acs(o, r), {2: 1, 1: 2}, "no word boundaries needed; numbers ignored")
        self.assertIsNone(evalset.match_acs(o, {1: r[1]}), "a count that differs")
        self.assertIsNone(evalset.match_acs(o, {1: "ログを毎日ローテートする", 2: r[2]}), "below AC_TEXT_MIN")
        self.assertIsNone(evalset.match_acs({1: "same text", 2: "same text"}, {1: "same text", 2: "same text"}),
                          "a tie is no pairing")
        self.assertIsNone(evalset.match_acs({}, {}))
        self.assertEqual(evalset.ac_text_similarity("A b, c! [must]", "a B c"), 1.0)

    def test_no_analysis_output_keeps_the_ac_judgment(self):
        res = make_result(writer_outputs={}, done_gate={"answer": "approve", "ac_verdicts": [
            {"ac": 1, "status": "unmet"}, {"ac": 2, "status": "met"}]})
        row = evalset.score_case(make_case(), res)
        self.assertTrue(row["ac_comparable"])
        self.assertFalse(row["pass"])

    def test_last_attempt_of_a_run_counts(self):
        res = make_result(runs=[{"step": "test", "exit_code": 1}, {"step": "lint", "exit_code": 0},
                                {"step": "test", "exit_code": 0}])
        self.assertTrue(evalset.score_case(make_case(), res)["pass"])

    def test_glob_must_change(self):
        c = make_case()
        c["expected"]["must_change"] = ["src/*.py"]
        self.assertEqual(evalset.score_case(c, make_result())["must_change"], [1, 1])

    def test_last_done_gate_is_the_answer_the_engine_acted_on(self):
        """A done-gate answer the engine rejected (facts outcome output-format / infra, or a boundary stop) is not
        the case's or the run's done-gate; no outcome recorded (an older engine): read as before."""
        def sess(t, answer, outcome=None):
            fx = {"outcome": outcome} if outcome is not None else {}
            return (t, f"runs/done-gate/{t}", "/x", fx, {"step": "done-gate"},
                    {"answer": answer, "step": None, "ac_verdicts": [{"ac": 1, "status": "met"}]})
        ok = {"status": "done", "code": None, "detail": None, "stop": None}
        fmt = {"status": "failed", "code": "output-format", "detail": "x", "stop": None}
        stop = {"status": "needs_human", "code": None, "detail": None, "stop": "control-file"}
        self.assertEqual(evalset.last_done_gate([sess("1", "approve", ok), sess("2", "rerun", fmt)])["answer"],
                         "approve")
        self.assertEqual(evalset.last_done_gate([sess("1", "approve", ok), sess("2", "escalate", stop)])["answer"],
                         "approve")
        self.assertEqual(evalset.last_done_gate([sess("1", "approve"), sess("2", "escalate")])["answer"], "escalate")
        self.assertIsNone(evalset.last_done_gate([sess("1", "approve", fmt)]))

    def test_no_done_gate_in_the_case(self):
        c = make_case()
        del c["done_gate"]
        c["expected"]["outcome"] = "needs_human"
        row = evalset.score_case(c, make_result(outcome="needs_human", done_gate=None))
        self.assertNotIn("done_gate", row)
        self.assertTrue(row["pass"])

    def test_a_run_that_never_ended_is_not_scored(self):
        res = _example("evalset-result.quota")
        row = evalset.score_case(make_case(), res)
        self.assertFalse(row["scored"])
        self.assertNotIn("pass", row)

    def test_writer_output_missing(self):
        res = make_result(writer_outputs={})
        w = evalset.score_case(make_case(), res)["writers"]
        self.assertEqual(w["docs/specs/42/analysis.md"], {"present": False, "ac_ids": [[1, 2, 3, 4], None],
                                                          "ac_same": False})
        self.assertEqual(w["docs/specs/42/design.md"], {"present": False, "jaccard": 0.0})
        self.assertTrue(evalset.score_case(make_case(), res)["pass"], "writers are no part of a case's pass")

    def test_a_test_cases_output_is_compared_by_its_ac_references(self):
        """1.5.8 R3: replay._ac_ids by file name — a test-cases.md's AC set is the ids its cases reference (before:
        the path Jaccard of a text that is no analysis)."""
        tc = "docs/specs/42/test-cases.md"
        w = {"step": "test-cases", "path": tc, "ac_ids": [1, 2], "paths": []}
        self.assertEqual(evalset._writer(w, "- C1: a. (AC #1)\n- C2: b. (AC #2)\n"),
                         {"present": True, "ac_ids": [[1, 2], [1, 2]], "ac_same": True})
        self.assertEqual(evalset._writer(w, "- C1: a. (AC #1)\n")["ac_same"], False)


class Versions(unittest.TestCase):
    def results(self):
        half = make_result(engine_version="1.2.0-dev.1", run_id="b",
                           writer_outputs={"docs/specs/42/design.md": "Change src/greet.py only."})
        return [make_result(engine_version="1.2.0", run_id="c"),
                make_result(engine_version="1.1.13", run_id="a"),
                half,
                make_result(case="gone-7", engine_version="1.1.13", run_id="a"),
                dict(_example("evalset-result.quota"), engine_version="1.2.0", run_id="c", repeat=2)]

    def test_versions_in_order_and_counts(self):
        rep = evalset.score({"app-42": make_case()}, self.results())
        self.assertEqual(list(rep["versions"]), ["1.1.13", "1.2.0-dev.1", "1.2.0"])
        a = rep["versions"]["1.2.0"]["aggregate"]
        self.assertEqual((a["results"], a["scored"], a["not_scored"]), (2, 1, {"quota": 1}))
        self.assertEqual(a["pass"], [1, 1])
        self.assertEqual(a["cost_total"], 4.7)
        self.assertTrue(a["ac_pass"])
        self.assertEqual(rep["unknown"], [{"case": "gone-7", "engine_version": "1.1.13", "run_id": "a"}])
        self.assertIsNone(a["writer_vs_control"]["jaccard"], "no control: the writing roles are not judged")

    def test_writers_against_the_control(self):
        rep = evalset.score({"app-42": make_case()}, self.results(), control="1.1.13")
        vs = {v: r["aggregate"]["writer_vs_control"] for v, r in rep["versions"].items()}
        self.assertIsNone(vs["1.1.13"])
        self.assertEqual(vs["1.2.0"], {"ac_set": True, "jaccard": True})
        # Jaccard 0.5 against the control's 1.0 - 0.1; the AC set is the same -> within one case
        self.assertEqual(vs["1.2.0-dev.1"], {"ac_set": True, "jaccard": False})
        self.assertEqual(rep["versions"]["1.2.0-dev.1"]["aggregate"]["writer"]["jaccard_mean"], 0.5)

    def test_jaccard_within_the_slack_passes(self):
        ctrl = {"writer": {"ac_set_same": None, "jaccard_mean": 0.65}}
        self.assertEqual(evalset.judge_writers({"writer": {"ac_set_same": None, "jaccard_mean": 0.56}}, ctrl),
                         {"ac_set": None, "jaccard": True})
        self.assertEqual(evalset.judge_writers({"writer": {"ac_set_same": [0, 2], "jaccard_mean": 0.5}},
                                               {"writer": {"ac_set_same": [1, 2], "jaccard_mean": 0.65}}),
                         {"ac_set": True, "jaccard": False})

    def test_unknown_control_is_refused(self):
        with self.assertRaisesRegex(evalset.EvalsetError, "no result of that engine version"):
            evalset.score({"app-42": make_case()}, self.results(), control="9.9.9")

    def test_case_without_result_is_listed(self):
        other = make_case(id="app-43")
        other["issue"] = dict(other["issue"], number=43)
        rep = evalset.score({"app-42": make_case(), "app-43": other}, self.results())
        self.assertEqual(rep["versions"]["1.2.0"]["aggregate"]["not_run"], ["app-43"])

    def test_markdown(self):
        md = evalset.to_markdown(evalset.score({"app-42": make_case()}, self.results(), control="1.1.13"))
        self.assertIn("| 1.2.0 | 1/2 | 1 | 1/1 (100%) |", md)
        self.assertIn("AC 통과 · Jaccard 미달", md)
        self.assertIn("| app-42 #2 (c) | quota |", md)
        self.assertIn("- gone-7 (1.1.13, a)", md)

    def test_version_key(self):
        vs = ["1.2.0", "1.1.13", "1.2.0-dev.10", "1.2.0-dev.2", "1.1.9", "x"]
        self.assertEqual(sorted(vs, key=evalset.version_key),
                         ["1.1.9", "1.1.13", "1.2.0-dev.2", "1.2.0-dev.10", "1.2.0", "x"])


class Command(unittest.TestCase):
    def test_check_and_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            cases = os.path.join(tmp, "cases")
            os.mkdir(cases)
            draft = make_case(id="app-43", review={"status": "draft"})
            draft["issue"] = dict(draft["issue"], number=43)
            write_cases(cases, make_case(), draft)
            buf = io.StringIO()
            self.assertEqual(cli.main(["evalset", "check", cases], environ={"HOME": tmp}, out=buf), 0, buf.getvalue())
            self.assertIn("2 case(s) valid; draft (not reviewed): app-43", buf.getvalue())
            res = os.path.join(tmp, "results")
            os.mkdir(res)
            with open(os.path.join(res, "r1.json"), "w", encoding="utf-8") as f:
                json.dump(make_result(), f)
            out_md, out_json = os.path.join(tmp, "s.md"), os.path.join(tmp, "s.json")
            buf = io.StringIO()
            rc = cli.main(["evalset", "score", "--cases", cases, res, "--md", out_md, "--json", out_json],
                          environ={"HOME": tmp}, out=buf)
            self.assertEqual(rc, 0, buf.getvalue())
            self.assertEqual(buf.getvalue(), "1.2.0-dev.1: pass 1/1 (100%), scored 1/1\n")
            with open(out_json, encoding="utf-8") as f:
                self.assertEqual(json.load(f)["versions"]["1.2.0-dev.1"]["aggregate"]["not_run"], ["app-43"])

    def test_default_cases_folder_is_in_the_engine_home(self):
        """1.2.0 M10b: no DIR / --cases → <engine home>/evalset/cases (outside every repository)."""
        with tempfile.TemporaryDirectory() as tmp:
            env = {"HOME": tmp, "GLD_ENGINE_HOME": os.path.join(tmp, "gld")}
            self.assertEqual(evalset.default_cases(env), os.path.join(os.path.realpath(tmp), "gld", "evalset", "cases"))
            buf = io.StringIO()
            self.assertEqual(cli.main(["evalset", "check"], environ=env, out=buf), cli.EXIT_REFUSED)
            self.assertIn("no cases folder", buf.getvalue())
            os.makedirs(evalset.default_cases(env))
            write_cases(evalset.default_cases(env), make_case())
            buf = io.StringIO()
            self.assertEqual(cli.main(["evalset", "check"], environ=env, out=buf), 0, buf.getvalue())
            self.assertEqual(buf.getvalue(), "1 case(s) valid\n")
            res = os.path.join(tmp, "r.json")
            with open(res, "w", encoding="utf-8") as f:
                json.dump(make_result(), f)
            buf = io.StringIO()
            self.assertEqual(cli.main(["evalset", "score", res, "--json", os.path.join(tmp, "s.json")], environ=env,
                                      out=buf), 0, buf.getvalue())
            self.assertIn("pass 1/1", buf.getvalue())

    def test_cases_in_a_tree_of_this_plugin_are_refused(self):
        """1.2.0 M10b: the cases quote private Issues and the development tree's origin is public — no evalset
        command reads cases from a git work tree holding this plugin (marketplace file or guild-plugin manifest),
        nor from the plugin's own folder (an installed copy has no .git). An error, not a warning."""
        with tempfile.TemporaryDirectory() as tmp:
            for marker in (os.path.join(".claude-plugin", "marketplace.json"),
                           os.path.join("plugins", "guild-plugin", ".claude-plugin", "plugin.json")):
                repo = os.path.join(tmp, marker.split(os.sep)[0])
                os.makedirs(os.path.join(repo, ".git"))
                os.makedirs(os.path.dirname(os.path.join(repo, marker)), exist_ok=True)
                with open(os.path.join(repo, marker), "w", encoding="utf-8") as f:
                    f.write("{}")
                cases = os.path.join(repo, "deep", "cases")
                os.makedirs(cases)
                write_cases(cases, make_case())
                for argv in (["evalset", "check", cases], ["evalset", "score", "--cases", cases, cases]):
                    buf = io.StringIO()
                    self.assertEqual(cli.main(argv, environ={"HOME": tmp}, out=buf), cli.EXIT_REFUSED, argv)
                    self.assertIn("a tree of this plugin", buf.getvalue())
                    self.assertNotIn("valid", buf.getvalue())
            # a git work tree of another repository is fine, and so is a folder in no repository
            other = os.path.join(tmp, "other")
            os.makedirs(os.path.join(other, ".git"))
            os.makedirs(os.path.join(other, "cases"))
            write_cases(os.path.join(other, "cases"), make_case())
            self.assertEqual(sorted(evalset.load_cases(os.path.join(other, "cases"))), ["app-42"])
            # the plugin's own folder (whether or not the folder exists)
            for inside in (os.path.join(evalset.PLUGIN_ROOT, "skills", "gld", "engine", "tests", "fixtures"),
                           os.path.join(evalset.PLUGIN_ROOT, "no-such-folder", "cases")):
                with self.assertRaisesRegex(evalset.EvalsetError, "a tree of this plugin"):
                    evalset.load_cases(inside)
            self.assertEqual(evalset.plugin_repository_of(HERE), evalset.PLUGIN_ROOT)

    def test_bad_result_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_cases(tmp, make_case())
            bad = os.path.join(tmp, "bad.result")
            r = make_result()
            del r["status"]
            with open(bad, "w", encoding="utf-8") as f:
                json.dump(r, f)
            buf = io.StringIO()
            rc = cli.main(["evalset", "score", "--cases", tmp, bad], environ={"HOME": tmp}, out=buf)
            self.assertNotEqual(rc, 0)
            self.assertIn("not an evaluation result", buf.getvalue())


# --- propose: drafts from (synthetic) records ---------------------------------------------------------------------------

def _dump(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(obj, str):
            f.write(obj)
        else:
            json.dump(obj, f)


def make_issue(records, repo, n, checkout, base, head, analysis_blob, *, template="feature", size="small",
               outcome="done", version="1.1.13", rerun=False, escalate=False, cost=2.0):
    owner, name = repo.split("/")
    d = os.path.join(records, owner, name, str(n))
    stop = {"status": "needs_human", "step": "done-gate", "reason": "done-gate", "at": "2026-12-01T02:00:00Z"} \
        if outcome == "needs_human" else None
    _dump(os.path.join(d, "state.json"), {
        "format": 1, "issue": n, "revision": 1, "repo": repo, "mode": "unattended", "plugin_version": version,
        "procedure": {"template": template}, "base_sha": base, "last_head": head,
        "git": {"main_checkout": checkout}, "github": {"pr_number": 900 + n},
        "totals": {"attempts": 5, "cost_usd": cost, "cost_role_usd": cost - 0.5, "cost_leader_usd": 0.5},
        "steps": [{"id": "analyze", "status": "done"}, {"id": "done-gate", "status": "done" if not stop else "needs_human"}],
        "stop": stop, "created_at": f"2026-12-01T00:{n % 60:02d}:00Z", "updated_at": "2026-12-01T03:00:00Z"})
    log = [{"format": 1, "ts": "2026-12-01T00:00:00Z", "issue": n, "who": "engine", "event": "issue-start"}]
    if rerun:
        log.append({"format": 1, "ts": "2026-12-01T01:00:00Z", "issue": n, "who": "leader", "event": "answer",
                    "step": "done-gate", "code": "done-gate", "data": {"answer": "rerun", "situation": "done-gate"}})
    if escalate:
        log.append({"format": 1, "ts": "2026-12-01T02:00:00Z", "issue": n, "who": "engine", "event": "stop",
                    "step": "done-gate", "to": "needs_human", "code": "done-gate"})
        log.append({"format": 1, "ts": "2026-12-01T02:30:00Z", "issue": n, "who": "human", "event": "answer",
                    "step": "done-gate", "code": "done-gate", "reason": "other", "note": "fine as it is",
                    "data": {"answer": "approve", "target": None}})
    _dump(os.path.join(d, "log.jsonl"), "".join(json.dumps(l) + "\n" for l in log))
    snap = SNAPSHOT.replace("Issue 42:", f"Issue {n}:")
    a = os.path.join(d, "runs", "analyze", "1")
    _dump(os.path.join(a, "in", "issue.md"), snap)
    _dump(os.path.join(a, "brief.json"), {"step": "analyze", "attempt": 1, "role": "requirements-engineer",
                                          "role_class": "judgment", "result_kind": "work", "instruction": "x",
                                          "session": {"model": "m"}, "created_at": "2026-12-01T00:00:00Z"})
    _dump(os.path.join(a, "facts.json"), {"started_at": "2026-12-01T00:00:00Z", "kind": "role",
                                          "outputs": [{"path": f"docs/specs/{n}/analysis.md", "blob": analysis_blob}],
                                          "session": {"num_turns": 10, "cost_usd": 0.5}})
    _dump(os.path.join(a, "result.json"), {"status": "done"})
    p = os.path.join(d, "runs", "plan", "1")
    _dump(os.path.join(p, "in", "leader-input.json"), {"plan_gate": {"analysis": {"size": size}}})
    _dump(os.path.join(p, "brief.json"), {"step": "plan", "attempt": 1})
    _dump(os.path.join(p, "facts.json"), {"started_at": "2026-12-01T00:05:00Z", "kind": "check"})
    t = os.path.join(d, "runs", "test", "1")
    _dump(os.path.join(t, "brief.json"), {"step": "test", "attempt": 1, "run": {"name": "test", "cmd": "make test"}})
    _dump(os.path.join(t, "facts.json"), {
        "started_at": "2026-12-01T01:00:00Z", "kind": "run", "run": {"name": "test", "exit_code": 0},
        "changed_files": [{"path": f"docs/specs/{n}/analysis.md"}, {"path": "src/greet.py"}, {"path": "tests/t.py"}]})
    g = os.path.join(d, "runs", "done-gate", "1")
    _dump(os.path.join(g, "brief.json"), {"step": "done-gate", "attempt": 1, "leader": {"situation": "done-gate"},
                                          "instruction": "x", "session": {"model": "m"}})
    _dump(os.path.join(g, "facts.json"), {"started_at": "2026-12-01T02:00:00Z", "kind": "check"})
    _dump(os.path.join(g, "result.json"), {
        "answer": "escalate" if escalate else "approve", "step": None,
        "ac_verdicts": [{"ac": i, "status": "met", "evidence": "e"} for i in (1, 2, 3, 4)]})
    return d


class Propose(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.helpers.gitrepo import GitRepo, git_env, run_git
        cls.tmp = tempfile.mkdtemp()
        cls.env = git_env(cls.tmp)
        cls.repo = GitRepo.create(cls.tmp, files={"README.md": "hi\n"})
        cls.base = run_git(cls.repo.path, "rev-parse", "HEAD", env=cls.env)
        cls.repo.write("docs/specs/x/analysis.md", ANALYSIS)
        cls.head = cls.repo.commit("analysis")
        cls.blob = run_git(cls.repo.path, "rev-parse", "HEAD:docs/specs/x/analysis.md", env=cls.env)

    @classmethod
    def tearDownClass(cls):
        __import__("shutil").rmtree(cls.tmp)

    def records(self):
        rec = tempfile.mkdtemp(dir=self.tmp)
        mk = lambda repo, n, **kw: make_issue(rec, repo, n, self.repo.path, self.base, self.head, self.blob, **kw)
        mk("acme/app", 1)
        mk("acme/app", 2, rerun=True)
        mk("acme/app", 3, template="bug")
        mk("acme/app", 4, template="bug", size="medium", outcome="needs_human", escalate=True)
        mk("acme/app", 5, version="1.0.3")
        mk("beta/svc", 7)
        mk("beta/svc", 8, template="refactor")
        d = mk("beta/svc", 9)
        os.remove(os.path.join(d, "runs", "analyze", "1", "in", "issue.md"))       # no snapshot: skipped
        d = mk("beta/svc", 10)
        _dump(os.path.join(d, "lock"), "")                                         # running: skipped
        return rec

    def test_stratified_draft(self):
        rec = self.records()
        p = evalset.propose(rec, count=5, environ=self.env)
        ids = [c["id"] for c, _ in p["cases"]]
        # strata (largest first, repositories alternate): app feature·small (1, 2, 5), svc feature·small (7, 9),
        # app bug·medium, svc refactor·small, app bug·small; within app feature·small the rerun one (2) first,
        # within svc feature·small the newer Issue (9) — it has no snapshot, so svc-7 takes its place
        self.assertEqual(ids, ["app-2", "svc-7", "app-4", "svc-8", "app-3"])
        self.assertIn({"repo": "beta/svc", "issue": 10, "why": "running (lock)"}, p["skipped"])
        self.assertIn({"repo": "beta/svc", "issue": 9, "why": "no readable in/issue.md"}, p["skipped"])
        self.assertEqual(p["eligible"], 8)

    def test_one_draft(self):
        rec = self.records()
        p = evalset.propose(rec, repos=["acme/app"], count=7, environ=self.env)
        case, snap = {c["id"]: (c, s) for c, s in p["cases"]}["app-4"]
        self.assertEqual(snap, SNAPSHOT.replace("Issue 42:", "Issue 4:"))
        self.assertEqual(case["issue"], {"number": 4, "title": "Add a greeting", "labels": ["type:feature"],
                                         "snapshot_file": "app-4.issue.md", "snapshot_sha256": evalset.sha256_text(snap)})
        self.assertEqual((case["template"], case["size"], case["base_sha"]), ("bug", "medium", self.base))
        self.assertEqual(case["expected"], {"outcome": "needs_human", "stop_step": "done-gate",
                                            "must_change": ["src/greet.py", "tests/t.py"], "must_not_change": [],
                                            "must_pass": [{"step": "test", "cmd": "make test"}]})
        self.assertEqual([a["id"] for a in case["acs"]], [1, 2, 3, 4])
        self.assertTrue(all(a["text"] and a["verdict"] == "met" for a in case["acs"]))
        self.assertEqual(case["done_gate"]["answer"], "escalate")
        self.assertEqual(case["writers"], [{"step": "analyze", "path": "docs/specs/4/analysis.md",
                                            "ac_ids": [1, 2, 3, 4], "paths": []}])
        self.assertEqual(case["tags"], ["escalate", "human-answer"])
        self.assertEqual(case["human_answers"], [{"step": "done-gate", "code": "done-gate", "answer": "approve",
                                                  "target": None, "reason": "other", "note": "fine as it is"}])
        self.assertEqual(case["source"]["reachable"], True)
        self.assertEqual(case["source"]["pr"], 904)
        self.assertEqual(case["baseline"], {"cost_usd": 2.0, "cost_role_usd": 1.5, "cost_leader_usd": 0.5,
                                            "turns": 10, "attempts": 5, "duration_s": None})
        self.assertEqual(case["review"]["status"], "draft")

    def test_draft_scores_its_own_original(self):
        """A draft and a result made of the original itself pass — the format and the scorer agree."""
        rec = self.records()
        case = {c["id"]: c for c, _ in evalset.propose(rec, count=8, environ=self.env)["cases"]}["app-2"]
        res = make_result(case="app-2", changed_paths=["docs/specs/2/analysis.md", "src/greet.py", "tests/t.py"],
                          runs=[{"step": "test", "exit_code": 0}],
                          done_gate={"answer": "approve", "ac_verdicts": [{"ac": i, "status": "met"} for i in (1, 2, 3, 4)]},
                          writer_outputs={"docs/specs/2/analysis.md": ANALYSIS})
        row = evalset.score_case(case, res)
        self.assertTrue(row["pass"], row)
        self.assertTrue(row["writers"]["docs/specs/2/analysis.md"]["ac_same"])

    def test_cli_writes_drafts_and_never_over_a_file(self):
        rec = self.records()
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "draft")
            before = sorted(os.path.join(d, f) for d, _, fs in os.walk(rec) for f in fs)
            buf = io.StringIO()
            rc = cli.main(["evalset", "propose", "--records", rec, "--count", "3", "--out", out,
                           "--checkout", f"acme/app={self.repo.path}"], environ=self.env, out=buf)
            self.assertEqual(rc, 0, buf.getvalue())
            self.assertIn("3 draft(s) of 8 finished Issue(s)", buf.getvalue())
            self.assertEqual(sorted(os.path.join(d, f) for d, _, fs in os.walk(rec) for f in fs), before, "read only")
            self.assertEqual(sorted(evalset.load_cases(out)), ["app-2", "app-4", "svc-7"])
            with open(os.path.join(out, "PROPOSAL.md"), encoding="utf-8") as f:
                self.assertIn("| app-2 | acme/app | #2 | feature | small | done | rerun |", f.read())
            buf = io.StringIO()
            self.assertNotEqual(cli.main(["evalset", "propose", "--records", rec, "--count", "3", "--out", out],
                                         environ=self.env, out=buf), 0)
            self.assertIn("already has", buf.getvalue())
            buf = io.StringIO()
            self.assertNotEqual(cli.main(["evalset", "propose", "--records", rec, "--out", os.path.join(rec, "x")],
                                         environ=self.env, out=buf), 0)
            self.assertIn("under the records folder", buf.getvalue())
            # 1.2.0 M10b: never into a tree of this plugin (a git work tree of it may be pushed to a public repository)
            pub = os.path.join(tmp, "pub")
            os.makedirs(os.path.join(pub, ".git"))
            _dump(os.path.join(pub, ".claude-plugin", "marketplace.json"), {})
            buf = io.StringIO()
            self.assertNotEqual(cli.main(["evalset", "propose", "--records", rec, "--out", os.path.join(pub, "d")],
                                         environ=self.env, out=buf), 0)
            self.assertIn("a tree of this plugin", buf.getvalue())
            self.assertFalse(os.path.exists(os.path.join(pub, "d")))

    def test_priority_any_tag_then_the_newer_engine(self):
        f = lambda n, v, tags: {"issue": n, "version": v, "leader_reruns": {"x": 1} if "rerun" in tags else {},
                                "done_gate_answers": {}, "stops": [], "human_answers": 1 if "human" in tags else 0,
                                "back_to": 0}
        got = sorted([f(1, "1.0.0", ["rerun", "human"]), f(2, "1.1.13", ["rerun"]), f(3, "1.2.0", [])],
                     key=evalset._priority)
        self.assertEqual([x["issue"] for x in got], [2, 1, 3])

    def test_a_huge_change_set_is_left_to_a_person(self):
        rec = self.records()
        old = evalset.MAX_MUST_CHANGE
        evalset.MAX_MUST_CHANGE = 1
        self.addCleanup(setattr, evalset, "MAX_MUST_CHANGE", old)
        case = evalset.propose(rec, repos=["acme/app"], count=1, environ=self.env)["cases"][0][0]
        self.assertEqual(case["expected"]["must_change"], [])
        self.assertIn("must_change left empty: the original changed 2 paths (over 1)", case["review"]["note"])

    def test_outcomes_are_the_ledger_ones(self):
        from gxengine import digest
        self.assertEqual(set(evalset.OUTCOMES), {digest.OUTCOME_DONE, digest.OUTCOME_STOPPED,
                                                 digest.OUTCOME_NEEDS_HUMAN, digest.OUTCOME_CLOSED})

    def test_parse_snapshot(self):
        self.assertEqual(evalset.parse_snapshot("Issue 3: T\n========\n\n- state: OPEN\n- labels: (none)\n"),
                         (3, "T", []))
        self.assertIsNone(evalset.parse_snapshot("Issue 3:\n"))
        self.assertIsNone(evalset.parse_snapshot("hello"))


# --- 1.3.0 V3: propose --from-merged ---------------------------------------------------------------------------------

class StubGh:
    """github.Gh's shape for read_issue / build_issue_md / pr view — answers from dicts, records the calls."""

    def __init__(self, repo, issues, closing=None):
        self.repo, self.issues, self.closing, self.calls = repo, issues, closing or {}, []

    def path(self, *parts):
        return "repos/" + self.repo + "/" + "/".join(str(p) for p in parts)

    def call(self, *args, input=None, timeout=None):
        self.calls.append(args)
        if args[:2] == ("issue", "view"):
            it = self.issues[int(args[2])]
            return json.dumps({k: it[k] for k in ("number", "title", "body", "labels", "state")})
        if args[:2] == ("pr", "view"):
            return json.dumps({"closingIssuesReferences": [{"number": n} for n in self.closing.get(int(args[2]), ())]})
        raise AssertionError(f"unexpected gh {args}")

    def api(self, method, path, fields=None, paginate=False):
        self.calls.append(("api", path))
        n = int(path.split("/")[4])
        if path.endswith("/comments"):
            return self.issues[n]["comments"]
        from gxengine import github
        raise github.GhError("not found", returncode=1, stderr="HTTP 404")


class FromMerged(unittest.TestCase):
    """A synthetic repository: a person's PR closing Issue 5 with a test (a draft), a person's PR with no test and one
    with a test but no Issue (skipped), an engine PR of a case (its `hidden` is attached)."""

    @classmethod
    def setUpClass(cls):
        from tests.helpers.gitrepo import GitRepo
        cls.tmp = tempfile.mkdtemp()
        r = cls.repo = GitRepo.create(cls.tmp, name="app", files={"README.md": "app\n", "src/app.py": "x = 1\n",
                                                                   "tests/test_app.py": "import src.app\n"})
        cls.env = r.env
        cls.base5 = r.head()
        r.write("src/greet.py", "def greet():\n    return 'hi'\n")
        r.write("tests/test_greet.py", "from src.greet import greet\n")
        r.write("tests/fixtures/names.json", "[]\n")
        r.git("add", "-A")
        r.git("commit", "-q", "-m", "feat: greeting (#10)\n\nCloses #5")
        cls.merged5 = r.head()
        r.write("src/app.py", "x = 2\n")
        r.commit("fix: typo (#11)")
        r.write("tests/test_y.py", "import src.app\n")
        r.commit("chore: thing (#12)")
        cls.base7 = r.head()
        r.write("src/seven.py", "SEVEN = 7\n")
        r.write("tests/test_seven.py", "import src.app\n")
        r.write("docs/specs/7/procedure.yaml", "{}\n")
        r.commit("feat: seven (#20)")
        cls.merged7 = r.head()
        r.push("main")                                  # the line read is origin/HEAD, origin/main, … (measure._resolve)
        cls.gh = StubGh("acme/app", {5: {
            "number": 5, "title": "Greet people", "body": "Say hi.", "labels": [{"name": "type:feature"}],
            "state": "CLOSED", "comments": [
                {"id": 1, "user": {"login": "o"}, "author_association": "OWNER", "body": "before the PR",
                 "created_at": "2000-01-01T00:00:00Z"},
                {"id": 2, "user": {"login": "o"}, "author_association": "OWNER", "body": "after the PR: the answer",
                 "created_at": "2999-01-01T00:00:00Z"}]}})

    @classmethod
    def tearDownClass(cls):
        __import__("shutil").rmtree(cls.tmp, True)

    def case7(self):
        c = make_case(id="app-7")
        c["issue"] = dict(c["issue"], number=7)
        c["base_sha"] = self.base7
        c["source"] = dict(c["source"], pr=20, records="acme/app/7")
        return c

    def test_drafts_and_attached(self):
        p = evalset.propose_merged("acme/app", self.repo.path, {"app-7": self.case7()}, gh=self.gh, environ=self.env)
        self.assertEqual(p["line"], {"prs": 4, "outside": 3, "with_tests": 2})
        (case, snap), = p["drafts"]
        self.assertEqual((case["id"], case["base_sha"], case["template"], case["size"]),
                         ("app-5", self.base5, "feature", "small"))
        h = case["hidden"]
        self.assertEqual((h["merged_sha"], h["pr"], h["cmd"], h["support"]),
                         (self.merged5, 10, "python3 -m pytest {files}", ["tests/fixtures/names.json"]))
        self.assertEqual([(f["path"], f["kind"], f["human_touched"]) for f in h["files"]],
                         [("tests/test_greet.py", "api", True)])
        self.assertEqual(case["expected"]["must_change"], ["src/greet.py"])
        self.assertEqual((case["source"]["records"], case["source"]["pr"], case["review"]["status"]), ("", 10, "draft"))
        self.assertIn("before the PR", snap)
        self.assertNotIn("the answer", snap, "a comment after the PR base is cut")
        self.assertIn("- state: OPEN", snap)
        self.assertEqual(evalset.sha256_text(snap), case["issue"]["snapshot_sha256"])
        self.assertEqual({(s["pr"], s["why"].split(" (")[0]) for s in p["skipped"]},
                         {(11, "the merged PR changed no test file"), (12, "no Issue closed by the PR")})
        (att, notes), = p["attached"]
        self.assertEqual(att["hidden"]["merged_sha"], self.merged7)
        self.assertEqual([f["path"] for f in att["hidden"]["files"]], ["tests/test_seven.py"])
        self.assertEqual(att["review"]["status"], "draft")
        self.assertTrue(att["review"]["note"].startswith("hidden added from the merged PR"))

    def test_no_github_gives_no_draft_of_a_person(self):
        p = evalset.propose_merged("acme/app", self.repo.path, {}, gh=None, environ=self.env)
        self.assertEqual(p["drafts"], [])
        self.assertIn({"pr": 10, "sha": self.merged5[:12], "why": "the Issue needs GitHub (--no-github)"}, p["skipped"])

    def test_cli_writes_the_drafts_never_over_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            cases = os.path.join(tmp, "cases")
            os.mkdir(cases)
            write_cases(cases, self.case7())
            out = os.path.join(tmp, "draft")
            argv = ["evalset", "propose", "--from-merged", "--git", self.repo.path, "--repo", "acme/app", "--out", out,
                    "--cases", cases, "--no-github"]
            buf = io.StringIO()
            self.assertEqual(cli.main(argv, environ=dict(self.env, HOME=tmp), out=buf), 0, buf.getvalue())
            self.assertIn("0 draft(s) of 3 persons' merged PR(s), hidden added to 1 case(s)", buf.getvalue())
            got = evalset.load_cases(out)
            self.assertEqual(sorted(got), ["app-7"])
            self.assertEqual(got["app-7"]["hidden"]["merged_sha"], self.merged7)
            with open(os.path.join(out, "MERGED.md"), encoding="utf-8") as f:
                self.assertIn("| app-7 | #7 | #20 |", f.read())
            buf = io.StringIO()
            self.assertEqual(cli.main(argv, environ=dict(self.env, HOME=tmp), out=buf), cli.EXIT_REFUSED)
            self.assertIn("already has", buf.getvalue())
            buf = io.StringIO()
            self.assertEqual(cli.main(["evalset", "propose", "--from-merged", "--repo", "acme/app", "--out", out + "2"],
                                      environ=dict(self.env, HOME=tmp), out=buf), cli.EXIT_REFUSED)
            self.assertIn("give --git DIR", buf.getvalue())
            buf = io.StringIO()
            self.assertEqual(cli.main(["evalset", "propose", "--git", self.repo.path, "--out", out + "3"],
                                      environ=dict(self.env, HOME=tmp), out=buf), cli.EXIT_REFUSED)
            self.assertIn("belong to `evalset propose --from-merged`", buf.getvalue())

    def test_template_and_closing_words(self):
        self.assertEqual([evalset.template_of(t) for t in ("fix: a", "refactor(x): b", "test: c", "feat: d", "Bug x")],
                         ["bug", "refactor", "safety-net", "feature", "bug"])
        self.assertEqual(evalset.template_of("chore: x", ["bug"]), "bug")
        self.assertEqual(evalset.CLOSING.findall("Fixes #3, closes: #4 and resolved #5; see #6"), ["3", "4", "5"])


class Freeze(unittest.TestCase):
    """1.3.0 V10: `evalset freeze` fixes the cases, snapshots, hidden blobs / command and the deviation / scoring data;
    a score or compare over a set that differs says 평가 바뀜 and judges nothing; the cases' lock."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.env = {"HOME": self.tmp, "GLD_ENGINE_HOME": os.path.join(self.tmp, "gld")}
        self.cases = evalset.default_cases(self.env)
        os.makedirs(self.cases)
        c = make_case()
        c["hidden"] = _example("evalset-case.hidden")["hidden"]
        write_cases(self.cases, c)
        self.res = os.path.join(self.tmp, "r.json")
        with open(self.res, "w", encoding="utf-8") as f:
            json.dump(make_result(), f)

    def cli(self, *argv):
        buf = io.StringIO()
        return cli.main(list(argv), environ=self.env, out=buf), buf.getvalue()

    def test_freeze_then_change(self):
        rc, out = self.cli("evalset", "freeze", "--reason", "core set of 12-08")
        self.assertEqual(rc, 0, out)
        self.assertIn("frozen: 1 case(s)", out)
        with open(evalset.freeze_path(self.env), encoding="utf-8") as f:
            fz = json.load(f)
        self.assertEqual((fz["reason"], sorted(fz["rule"]), fz["cases"]["app-42"]["cmd"]),
                         ("core set of 12-08", ["deviation.json", "score.json"], "python3 -m pytest {files}"))
        cases = evalset.load_cases(self.cases)
        self.assertEqual(evalset.frozen_changes(self.cases, cases, self.env), [])
        rc, out = self.cli("evalset", "score", self.res, "--control", "1.2.0-dev.1")
        self.assertNotIn("평가 바뀜", out)
        # a case file changed (its hidden command): 평가 바뀜, nothing judged
        path = os.path.join(self.cases, "app-42.json")
        with open(path, encoding="utf-8") as f:
            c = json.load(f)
        c["hidden"]["cmd"] = "python3 -m pytest -x {files}"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(c, f)
        cases = evalset.load_cases(self.cases)
        self.assertEqual(evalset.frozen_changes(self.cases, cases, self.env), ["app-42 case", "app-42 cmd"])
        rc, out = self.cli("evalset", "score", self.res)
        self.assertIn("**평가 바뀜** — 사례·기준이 고정(freeze)과 다르다", out)
        rep = evalset.score(cases, [make_result()], eval_changed=["x"])
        self.assertIsNone(rep["versions"]["1.2.0-dev.1"]["aggregate"]["ac_pass"])
        # another cases folder is not covered by this freeze
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        write_cases(other, make_case())
        self.assertIsNone(evalset.frozen_changes(other, evalset.load_cases(other), self.env))
        rc, out = self.cli("evalset", "freeze")
        self.assertNotEqual(rc, 0)

    def test_compare_has_no_verdict_when_the_set_changed(self):
        from tests.test_evalcompare import result
        for rid in ("A", "V"):
            d = os.path.join(self.tmp, "gld", "evalset", "runs", rid, "results")
            os.makedirs(d)
            for k in (1, 2):
                with open(os.path.join(d, f"app-42.r{k}.json"), "w", encoding="utf-8") as f:
                    json.dump(result("app-42", k, rid), f)
        self.cli("evalset", "freeze", "--reason", "x")
        rc, out = self.cli("evalset", "compare", "A", "V", "--json", os.path.join(self.tmp, "c.json"))
        self.assertIn("A vs V: inconclusive", out)
        with open(os.path.join(evalset.DATA_DIR, "deviation.json"), encoding="utf-8") as f:
            dev = f.read()
        old = evalset.DATA_DIR
        alt = os.path.join(self.tmp, "data")
        os.makedirs(alt)
        for name in evalset.RULE_FILES:
            with open(os.path.join(old, name), encoding="utf-8") as f, \
                    open(os.path.join(alt, name), "w", encoding="utf-8") as g:
                g.write(f.read() + ("\n" if name == "deviation.json" else ""))
        evalset.DATA_DIR = alt
        self.addCleanup(setattr, evalset, "DATA_DIR", old)
        rc, out = self.cli("evalset", "compare", "A", "V")
        self.assertIn("**평가 바뀜**", out)
        self.assertIn("기준 deviation.json", out)
        self.assertIn("- 판정: **—**", out)
        self.assertTrue(dev)

    def test_the_lock_and_a_lock_a_dead_run_left(self):
        mode = evalset.lock_cases(self.cases)
        with self.assertRaises(PermissionError):
            os.listdir(self.cases)
        with open(self.cases + evalset.LOCK_SUFFIX, "w", encoding="utf-8") as f:
            json.dump({"pid": 999999, "mode": mode}, f)                 # a process that is gone
        self.assertEqual(sorted(evalset.load_cases(self.cases)), ["app-42"], "unlocked by the next command")
        self.assertFalse(os.path.exists(self.cases + evalset.LOCK_SUFFIX))
        evalset.lock_cases(self.cases)
        with open(self.cases + evalset.LOCK_SUFFIX, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getppid(), "mode": mode}, f)           # a live process holds it
        self.addCleanup(evalset.unlock_cases, self.cases, mode)
        self.addCleanup(os.unlink, self.cases + evalset.LOCK_SUFFIX)    # 1.5.0 M2-D1: that process's to give back
        with self.assertRaisesRegex(evalset.EvalsetError, "an evaluation run holds it"):
            evalset.load_cases(self.cases)

    def marker(self, pid, mode):
        with open(self.cases + evalset.LOCK_SUFFIX, "w", encoding="utf-8") as f:
            json.dump({"pid": pid, "mode": mode}, f)

    def test_m2d1_a_live_marker_is_never_taken_over(self):
        """1.5.0 M2-D1 (m2-C / m2-S at once): lock_cases over another live process's marker refused — before, it wrote
        over it with the 0 of that lock as the old mode, and the folder could stay 000; unlock_cases leaves another
        live process's lock alone."""
        before = os.stat(self.cases).st_mode & 0o7777
        self.marker(os.getppid(), before)
        with self.assertRaisesRegex(evalset.CasesBusy, f"locked by process {os.getppid()}"):
            evalset.lock_cases(self.cases)
        self.assertEqual(os.stat(self.cases).st_mode & 0o7777, before, "not touched")
        evalset.unlock_cases(self.cases, 0o700)
        with open(self.cases + evalset.LOCK_SUFFIX, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["pid"], os.getppid(), "another live process's marker stays")
        os.unlink(self.cases + evalset.LOCK_SUFFIX)

    def test_m2d1_a_stale_marker_gives_the_true_mode_and_never_000(self):
        """A stale marker (its process gone) over a folder at 0: the lock keeps the marker's mode, not the 0 it finds;
        a marker that recorded 0 (the old defect) still gives the owner a listable folder; a folder at 0 with no marker
        is refused (its mode is unknown)."""
        import subprocess
        self.addCleanup(os.chmod, self.cases, 0o755)
        dead = subprocess.Popen(["true"])
        dead.wait()
        os.chmod(self.cases, 0)
        self.marker(dead.pid, 0o750)
        self.assertEqual(evalset.lock_cases(self.cases), 0o750)
        evalset.unlock_cases(self.cases, 0o750)
        self.assertEqual(os.stat(self.cases).st_mode & 0o7777, 0o750)
        self.assertFalse(os.path.exists(self.cases + evalset.LOCK_SUFFIX))
        os.chmod(self.cases, 0)
        self.marker(dead.pid, 0)                                          # what the old lock could record
        self.assertEqual(sorted(evalset.load_cases(self.cases)), ["app-42"], "unlock_stale: listable again")
        self.assertEqual(os.stat(self.cases).st_mode & 0o700, 0o700)
        os.chmod(self.cases, 0)
        with self.assertRaisesRegex(evalset.EvalsetError, "is mode 000 and no .gld-lock marker"):
            evalset.lock_cases(self.cases)

    def test_e9_an_orphan_engine_keeps_the_lock(self):
        """1.5.6 E9 (v150-m2fix §7): a runner killed outright leaves its engine running (a session of its own) and its
        marker behind. The marker names that engine's process group: while it lives no command takes the lock or
        opens the folder (before: the dead runner's marker was stale, the next run opened the folder and the orphan
        could read the cases); once it is gone the folder gets its mode back."""
        import signal
        import subprocess
        dead = subprocess.Popen(["true"])
        dead.wait()
        eng = subprocess.Popen(["sleep", "120"], start_new_session=True)

        def stop():
            if eng.poll() is None:
                os.killpg(eng.pid, signal.SIGKILL)
            eng.wait()
        self.addCleanup(stop)
        self.addCleanup(os.chmod, self.cases, 0o755)
        mode = os.stat(self.cases).st_mode & 0o7777
        os.chmod(self.cases, 0)
        with open(self.cases + evalset.LOCK_SUFFIX, "w", encoding="utf-8") as f:
            json.dump({"pid": dead.pid, "mode": mode, "engine": eng.pid}, f)
        with self.assertRaisesRegex(evalset.CasesBusy, f"locked by engine process group {eng.pid} — its evaluation "
                                                       f"runner \\(pid {dead.pid}\\) is gone"):
            evalset.lock_cases(self.cases)
        with self.assertRaisesRegex(evalset.EvalsetError, f"not readable .*locked by engine process group {eng.pid}"):
            evalset.load_cases(self.cases)                          # unlock_stale left it locked
        evalset.unlock_cases(self.cases, mode)
        self.assertEqual(os.stat(self.cases).st_mode & 0o7777, 0, "the orphan's lock is not given back")
        stop()
        self.assertEqual(sorted(evalset.load_cases(self.cases)), ["app-42"], "the engine gone: stale, opened")
        self.assertFalse(os.path.exists(self.cases + evalset.LOCK_SUFFIX))

    def test_e9_mark_engine(self):
        mode = evalset.lock_cases(self.cases)
        self.addCleanup(evalset.unlock_cases, self.cases, mode)
        self.assertTrue(evalset.mark_engine(self.cases, 4242))
        with open(self.cases + evalset.LOCK_SUFFIX, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"pid": os.getpid(), "mode": mode, "engine": 4242})
        self.assertIsNone(evalset._holder(evalset._marker(self.cases)), "this process's own engine: not a holder")
        with open(self.cases + evalset.LOCK_SUFFIX, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getppid(), "mode": mode}, f)
        self.assertFalse(evalset.mark_engine(self.cases, 4242), "another process's marker is not written")
        with open(self.cases + evalset.LOCK_SUFFIX, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "mode": mode}, f)

    def test_m2d1_one_run_lease_per_cases_folder(self):
        """lease_cases: a second holder (another process — flock is per open file) refused with the first one's name;
        cases_busy reads it without taking it; released on close."""
        import subprocess
        import sys
        self.assertIsNone(evalset.cases_busy(self.cases))
        fd = evalset.lease_cases(self.cases, "evaluation run m2-C")
        try:
            code = ("import sys; sys.path.insert(0, sys.argv[1]); from gxengine import evalset\n"
                    "try:\n    evalset.lease_cases(sys.argv[2], 'evaluation run m2-S')\nexcept evalset.CasesBusy as e:\n"
                    "    print(e)\n    sys.exit(3)\n")
            p = subprocess.run([sys.executable, "-I", "-B", "-c", code, os.path.dirname(HERE), self.cases],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 3, p.stderr)
            self.assertIn(f"is in use by evaluation run m2-C (pid {os.getpid()}", p.stdout)
            self.assertIn("one evaluation run per cases folder at a time", p.stdout)
            self.assertIn("evaluation run m2-C", evalset.cases_busy(self.cases))
        finally:
            os.close(fd)
        self.assertIsNone(evalset.cases_busy(self.cases))
        os.close(evalset.lease_cases(self.cases, "again"))


class EvalDoc(unittest.TestCase):
    """commands/engine/eval.md (1.3.0 V3 on): every documented call parses, and every option of the documented
    commands is named there."""

    DOC = os.path.join(os.path.dirname(os.path.dirname(HERE)), "commands", "engine", "eval.md")
    COMMANDS = (("evalset", "propose"), ("evalset", "hidden", "verify"), ("evalset", "run"), ("evalset", "compare"),
                ("evalset", "freeze"), ("evalset", "score"), ("evalset", "wait"), ("evalset", "stop"),
                ("experiment", "new"), ("experiment", "record"), ("experiment", "list"), ("experiment", "show"))
    FILL = {"OWNER/REPO": "o/n", "REPO_ROOT": "/x", "DRAFT_DIR": "/d", "CASE_ID": "app-1",
            "OWNER/REPO=REPO_ROOT": "o/n=/x", "PATCH_FILE": "/p.json", "CONTROL_ID": "a", "VARIANT_ID": "b",
            "COMPARE_MD": "/c.md", "HYPOTHESIS": "h", "PATCH_FILE": "/p.diff", "EVIDENCE_ID": "e",
            "EXPERIMENT_ID": "exp-20261208-1", "COMPARE_JSON": "/c.json", "NAME": "n", "REASON": "r", "RUN_ID": "r1", "FACTS_DIR": "/f"}

    def text(self):
        with open(self.DOC, encoding="utf-8") as f:
            return f.read()

    def test_every_documented_call_parses(self):
        import re
        calls = [m.group(1).split() for m in re.finditer(r"python3 -I <<SKILL_DIR>>/engine/engine\.py (.+)", self.text())]
        self.assertTrue(calls)
        for argv in calls:
            with self.subTest(argv=argv):
                cli.build_parser().parse_args([self.FILL.get(a, a) for a in argv])

    def test_every_option_is_named(self):
        text = self.text()
        for path in self.COMMANDS:
            parser = cli.build_parser()
            for name in path:
                parser = parser._subparsers._group_actions[0].choices[name]
            for a in parser._actions:
                for o in a.option_strings:
                    if o.startswith("--") and o != "--help" and a.help != "==SUPPRESS==":
                        self.assertIn(o, text, (path, o))


if __name__ == "__main__":
    unittest.main()
