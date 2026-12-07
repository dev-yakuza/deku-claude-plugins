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


def _example(name):
    with open(os.path.join(FIX, "contracts", f"{name}.example.json"), encoding="utf-8") as f:
        return json.load(f)


SNAPSHOT = "Issue 42: Add a greeting\n========\n\n- state: OPEN\n- labels: type:feature\n\nBody\n----\n\nSay hello.\n"


def make_case(**over):
    c = _example("evalset-case")
    c["issue"]["snapshot_sha256"] = evalset.sha256_text(SNAPSHOT)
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

    def test_ac_verdicts_of_a_renumbered_analysis_are_not_judged(self):
        renumbered = ANALYSIS.replace("AC-4", "AC-5").replace("#4", "#5")
        res = make_result(writer_outputs={"docs/specs/42/analysis.md": renumbered},
                          done_gate={"answer": "approve", "ac_verdicts": [{"ac": 1, "status": "unmet"},
                                                                          {"ac": 2, "status": "unmet"}]})
        row = evalset.score_case(make_case(), res)
        self.assertEqual(row["writers"]["docs/specs/42/analysis.md"]["ac_same"], False, row["writers"])
        self.assertFalse(row["ac_comparable"])
        self.assertTrue(row["pass"], "the AC verdicts cannot be matched by id, so they do not fail the case")
        rep = evalset.score({"app-42": make_case()}, [res])
        a = rep["versions"]["1.2.0-dev.1"]["aggregate"]
        self.assertEqual((a["ac"], a["ac_not_comparable"]), (None, 1))
        self.assertIn("AC 번호 다름 1건", evalset.to_markdown(rep))
        self.assertIn("| AC 번호 다름 | 예 |", evalset.to_markdown(rep))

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
        self.assertIn("| app-42 #2 | quota |", md)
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


if __name__ == "__main__":
    unittest.main()
