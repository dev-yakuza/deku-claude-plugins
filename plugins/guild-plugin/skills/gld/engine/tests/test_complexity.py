"""1.2.0 M6: gxengine/complexity.py (the numbers of one diff) and `engine.py metrics complexity` (measure: engine PRs
against the PRs outside the engine, from git only).

The fixtures tests/fixtures/complexity/*.diff are real `git diff --cached -M` output of small samples:
  dart.diff      lib/word_list.dart (a widget: a const constructor, a getter, build, a multi-line signature, an enum)
                 + test/word_list_test.dart (two test bodies with the same four lines)
  ts.diff        src/search.ts (interface, function, async arrow const, class with a method, a config call)
                 + src/search.test.ts (describe / it — no function of its own)
  python.diff    tools/check.py (class, __init__, async def, a def with a multi-line signature)
  excluded.diff  a binary PNG, a .g.dart, a GENERATED CODE header file, pubspec.lock, a "do not edit" comment in the
                 middle of a hand-written file, a markdown line "-- dash" removed (`--- dash` in the patch)
"""

import io
import json
import os
import tempfile
import unittest

from gxengine import cli, complexity, measure
from gxengine.policy import paths as policypaths
from tests.helpers.gitrepo import git_env, run_git

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures", "complexity")


def _is_test(path):
    return policypaths.classify(path).name_test


def _measure(name):
    with open(os.path.join(FIXTURES, name + ".diff"), encoding="utf-8") as f:
        return complexity.measure(f.read(), _is_test)


class Dart(unittest.TestCase):
    def test_widget_file(self):
        m = _measure("dart")
        p = m["prod"]
        self.assertEqual((p["files"], p["files_new"], p["added"], p["removed"]), (1, 1, 34, 0))
        self.assertEqual(p["classes"], 2)                              # class WordList, enum Mode
        # the const constructor ends with `;` (no body); the getter is 1 line; build runs to its `}` (13 lines);
        # load({ … }) async { … } goes on past `}) async {` (7)
        self.assertEqual(p["function_lengths"], [1, 13, 7])
        self.assertEqual(p["functions"], 3)
        self.assertEqual(p["max_depth"], 7)                            # `padding:` at 14 spaces, unit 2
        self.assertEqual(p["deep_lines"], 4)                           # Padding( · padding: · child: · ), — ≥ 6
        self.assertEqual((p["depth_sum"], p["depth_lines"]), (67, 28))
        self.assertEqual(p["dup_lines"], 0)

    def test_test_file_is_apart_and_its_repeated_block_is_counted(self):
        t = _measure("dart")["test"]
        self.assertEqual((t["files"], t["added"], t["functions"], t["function_lengths"]), (1, 16, 1, [14]))
        self.assertEqual(t["dup_lines"], 8)                            # the same 4 lines twice; `});` is trivial

    def test_without_a_test_judgment_every_code_file_is_prod(self):
        with open(os.path.join(FIXTURES, "dart.diff"), encoding="utf-8") as f:
            m = complexity.measure(f.read())
        self.assertEqual((m["prod"]["files"], m["prod"]["added"], m["test"]["files"]), (2, 50, 0))


class TypeScript(unittest.TestCase):
    def test_functions_and_classes(self):
        p = _measure("ts")["prod"]
        self.assertEqual(p["classes"], 2)                              # interface Hit, class Modal
        # search (6) · open = async (…) => { … }; (3) · show(): void { … } (3); defineConfig({ is a call
        self.assertEqual(p["function_lengths"], [6, 3, 3])
        self.assertEqual((p["max_depth"], p["deep_lines"], p["dup_lines"]), (2, 0, 0))

    def test_describe_and_it_are_not_functions(self):
        t = _measure("ts")["test"]
        self.assertEqual((t["files"], t["added"], t["functions"]), (1, 7, 0))


class Python(unittest.TestCase):
    def test_functions_classes_and_depth(self):
        p = _measure("python")["prod"]
        self.assertEqual(p["classes"], 1)
        self.assertEqual(p["function_lengths"], [2, 6, 4])            # main( … ) -> int: goes on past `) -> int:`
        self.assertEqual(p["max_depth"], 5)                            # `continue` at 20 spaces, unit 4


class Excluded(unittest.TestCase):
    def test_binary_generated_and_text(self):
        m = _measure("excluded")
        self.assertEqual(m["files"], {"changed": 6, "new": 3, "deleted": 0, "renamed": 0, "binary": 1,
                                      "generated": 3})
        # the `--- dash` line inside the hunk is a removed line, not a file header
        self.assertEqual(m["text"], {"files": 1, "added": 1, "removed": 1})
        # lib/notes.dart: a "do not edit" comment in the middle is not a generated file; a comment has no depth
        p = m["prod"]
        self.assertEqual((p["files"], p["added"], p["depth_lines"], p["max_depth"]), (1, 1, 0, 0))
        self.assertEqual(m["added_by_lang"], {"dart": 1})

    def test_kind_of(self):
        for path, head, want in (("pubspec.lock", (), "generated"), ("web/pnpm-lock.yaml", (), "generated"),
                                 ("lib/a.freezed.dart", (), "generated"), ("lib/generated/x.dart", (), "generated"),
                                 ("lib/a.dart", ("// Code generated by protoc",), "generated"),
                                 ("lib/a.dart", (), "dart"), ("src/A.TSX", (), "ts"), ("x.py", (), "python"),
                                 ("src/pages/index.astro", (), "code"), ("README.md", (), "text"),
                                 ("Makefile", (), "text")):
            with self.subTest(path=path):
                self.assertEqual(complexity.kind_of(path, head), want)


class Empty(unittest.TestCase):
    def test_empty_diff(self):
        for text in ("", None, "\n"):
            m = complexity.measure(text)
            self.assertEqual(m["files"]["changed"], 0)
            self.assertEqual(m["prod"], complexity._part())
            s = complexity.summary(m)
            self.assertEqual((s["function_len_max"], s["max_depth"], s["mean_depth"], s["dup_lines"]),
                             (None, None, None, 0))


class PerFile(unittest.TestCase):
    """1.4.0 H1-1: per_file's rows of a part add up to measure()'s part (removed / files aside: a deleted file has no
    row), the duplicated lines split by file."""

    ADDITIVE = ("added", "functions", "classes", "depth_sum", "depth_lines", "deep_lines", "dup_lines")

    def check_invariant(self, text):
        m = complexity.measure(text, _is_test)
        got = complexity.per_file(text, _is_test)
        for part in ("prod", "test"):
            rows = [r for r in got["files"] if r["part"] == part]
            live = [r for r in rows if r["status"] != "deleted"]
            for k in self.ADDITIVE:
                self.assertEqual(sum(r[k] for r in live), m[part][k], (part, k))
            self.assertEqual(sorted(n for r in rows for n in r["function_lengths"]),
                             sorted(m[part]["function_lengths"]), part)
            self.assertEqual(max([r["max_depth"] for r in rows] or [0]), m[part]["max_depth"], part)
        self.assertEqual(got["skipped"]["binary"], m["files"]["binary"])
        self.assertEqual(got["skipped"]["generated"], m["files"]["generated"])
        self.assertEqual(got["skipped"]["text"], m["text"]["files"])
        return got

    def test_fixtures(self):
        for name in ("dart", "ts", "python", "excluded"):
            with self.subTest(name=name), open(os.path.join(FIXTURES, name + ".diff"), encoding="utf-8") as f:
                self.check_invariant(f.read())

    def test_duplication_is_split_by_file(self):
        block = "".join(f"+    value_{i} = compute(value_{i - 1}, {i})\n" for i in range(1, 5))
        text = ""
        for name in ("a.py", "b.py", "tests/test_c.py"):
            text += (f"diff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n+++ b/{name}\n"
                     f"@@ -0,0 +1,5 @@\n+def f():\n{block}")
        got = self.check_invariant(text)
        by = {r["path"]: r for r in got["files"]}
        self.assertEqual((by["a.py"]["dup_lines"], by["b.py"]["dup_lines"]), (5, 5))     # the def line too
        self.assertEqual((by["tests/test_c.py"]["part"], by["tests/test_c.py"]["dup_lines"]), ("test", 0))
        self.assertEqual(by["a.py"]["function_lengths"], [5])

    def test_deleted_and_empty(self):
        text = ("diff --git a/x.py b/x.py\ndeleted file mode 100644\n--- a/x.py\n+++ /dev/null\n@@ -1,2 +0,0 @@\n"
                "-def f():\n-    return 1\n")
        got = self.check_invariant(text)
        self.assertEqual((got["files"], got["skipped"]["deleted"]), ([], 1))
        self.assertEqual(complexity.per_file(""), {"files": [], "skipped": {"binary": 0, "generated": 0, "text": 0,
                                                                            "deleted": 0}})


class Parse(unittest.TestCase):
    def test_rename_delete_and_quoted_path(self):
        text = ("diff --git a/old.py b/new.py\nsimilarity index 100%\nrename from old.py\nrename to new.py\n"
                "diff --git a/gone.ts b/gone.ts\ndeleted file mode 100644\n--- a/gone.ts\n+++ /dev/null\n"
                "@@ -1,2 +0,0 @@\n-export function f() {\n-}\n"
                'diff --git "a/caf\\303\\251.dart" "b/caf\\303\\251.dart"\nnew file mode 100644\n--- /dev/null\n'
                '+++ "b/caf\\303\\251.dart"\n@@ -0,0 +1 @@\n+void f() {}\n')
        files = complexity.parse(text)
        self.assertEqual([(f.path, f.status) for f in files],
                         [("new.py", "renamed"), ("gone.ts", "deleted"), ("café.dart", "added")])
        m = complexity.measure(text)
        self.assertEqual(m["files"], {"changed": 3, "new": 1, "deleted": 1, "renamed": 1, "binary": 0,
                                      "generated": 0})
        self.assertEqual((m["prod"]["removed"], m["prod"]["functions"], m["prod"]["function_lengths"]), (2, 1, [1]))

    def test_unquote(self):
        self.assertEqual(complexity.unquote('"a\\"b\\tc"'), 'a"b\tc')
        self.assertEqual(complexity.unquote("plain name"), "plain name")

    def test_opens_function_table(self):
        yes = (("dart", "  Widget build(BuildContext context) {"), ("dart", "  Future<void> load({"),
               ("dart", "void main() {"), ("dart", "  int get count => n;"), ("dart", "  void f() {}"),
               ("ts", "export function f(a: string): number {"), ("ts", "export const f = async (x) => {"),
               ("ts", "  async load(): Promise<void> {"), ("ts", "  constructor(private x: X) {"),
               ("python", "    async def run(self):"))
        no = (("dart", "  const Padding("), ("dart", "    setState(() {"), ("dart", "  } on E catch (e) {"),
              ("dart", "    return Scaffold("), ("dart", "    final x = foo("), ("dart", "      child: Text("),
              ("dart", "  const W({super.key});"), ("ts", '  it("x", async () => {'), ("ts", "  const el = ("),
              ("ts", "export default defineConfig({"), ("ts", "  if (x) {"), ("ts", "  useEffect(() => {"),
              ("python", "    lambda x: x"), ("code", "  func f() {"))
        for lang, line in yes:
            with self.subTest(line=line):
                self.assertTrue(complexity.opens_function(lang, line))
        for lang, line in no:
            with self.subTest(line=line):
                self.assertFalse(complexity.opens_function(lang, line))


# --- engine.py metrics complexity ------------------------------------------------------------------------------------

class Scan(unittest.TestCase):
    """A repository whose first-parent line has every kind of commit (WHO_RULE)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = git_env(self.tmp.name)
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(self.repo)
        g = self.git
        g("init", "-q")
        self.commit({"README.md": "hi\n"}, "base")
        self.commit({"docs/specs/7/procedure.yaml": "{}\n", "lib/a.dart": "void a() {\n  print(1);\n}\n"},
                    "feat: engine (#10)")
        self.commit({"tools/b.py": "def b():\n    return 1\n"}, "fix: outside (#11)")
        self.commit({"docs/specs/8/analysis.md": "x\n", "src/c.ts": "export function c() {\n  return 1;\n}\n"},
                    "fix: specs only (#12)")
        self.commit({"pubspec.lock": "a: 2\n"}, "Bump a from 1 to 2 (#13)")
        self.commit({"notes.txt": "n\n"}, "chore: direct")
        g("checkout", "-q", "-b", "gld/9")
        self.commit({"lib/d.dart": "void d() {}\n"}, "feat: d")
        g("checkout", "-q", "main")
        g("merge", "-q", "--squash", "gld/9")
        g("commit", "-q", "-m", "feat: squashed engine branch (#14)")
        g("checkout", "-q", "-b", "gld/5")
        self.commit({"lib/e.dart": "void e() {}\n"}, "feat: e")
        g("checkout", "-q", "main")
        g("merge", "-q", "--no-ff", "-m", "Merge pull request #15 from o/gld/5", "gld/5")
        g("checkout", "-q", "-b", "feature")
        self.commit({"lib/f.dart": "void f() {}\n"}, "feat: f")
        g("checkout", "-q", "main")
        g("merge", "-q", "--no-ff", "-m", "Merge pull request #16 from o/feature", "feature")
        g("checkout", "-q", "-b", "side")
        self.commit({"side.txt": "s\n"}, "side")
        g("checkout", "-q", "main")
        g("merge", "-q", "--no-ff", "-m", "Merge branch 'side'", "side")

    def git(self, *args):
        return run_git(self.repo, *args, env=self.env)

    def commit(self, files, message):
        for path, text in files.items():
            full = os.path.join(self.repo, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def scan(self, **kw):
        return measure.complexity_scan(self.repo, environ=self.env, **kw)

    def test_whose_each_commit_is(self):
        s = self.scan()
        got = {r["pr"]: (r["who"], r["why"]) for r in s["prs"]}
        self.assertEqual(got, {
            10: ("engine", "docs/specs/7/procedure.yaml"), 11: ("outside", "엔진 표지 없음"),
            12: ("unknown", "docs/specs/8/ 만"), 13: ("bot", "제목"), 14: ("engine", "patch-id = gld/9"),
            15: ("engine", "머지 브랜치 o/gld/5"), 16: ("outside", "머지 브랜치 o/feature")})
        self.assertEqual(s["counts"], {"engine": 3, "outside": 2, "unknown": 1, "bot": 1, "direct": 1, "sync": 1})
        self.assertEqual((s["ref"], s["engine_branches"]), ("main", 2))
        self.assertEqual(s["since"], s["first_engine_date"])

    def test_numbers_of_a_row(self):
        rows = {r["pr"]: r for r in self.scan()["prs"]}
        self.assertEqual((rows[10]["prod_added"], rows[10]["functions"], rows[10]["function_lengths"]), (3, 1, [3]))
        self.assertEqual((rows[10]["text_added"], rows[13]["files_generated"]), (1, 1))
        self.assertEqual((rows[11]["functions"], rows[11]["max_depth"]), (1, 1))

    def test_window(self):
        self.assertEqual(self.scan(since="2999-01-01")["prs"], [])
        self.assertEqual(len(self.scan(until="2000-01-01")["prs"]), 0)
        with self.assertRaises(measure.MeasureError):
            self.scan(since="bad")

    def test_no_engine_commit_needs_since(self):
        self.git("checkout", "-q", "-b", "plain", "main~9")             # the base commit only
        with self.assertRaises(measure.MeasureError):
            self.scan(ref="plain")
        self.assertEqual(self.scan(ref="plain", since="2000-01-01")["prs"], [])

    def test_report_and_markdown(self):
        rep = measure.complexity_report([self.scan()], now=0)
        r = rep["repos"]["repo"]
        self.assertEqual(r["groups"]["engine"]["pr_numbers"], [10, 14, 15])
        self.assertEqual(r["groups"]["engine"]["metrics"]["functions"]["n"], 3)
        self.assertEqual(r["groups"]["engine"]["pooled"]["function_len"]["n"], 3)
        md = measure.complexity_markdown(rep)
        self.assertIn("| 개수 | 3 | 2 | 1 | 1 | 1 | 1 |", md)
        self.assertIn("| 엔진 PR | #10, #14, #15 |", md)

    def test_cli(self):
        out_json = os.path.join(self.tmp.name, "c.json")
        out_md = os.path.join(self.tmp.name, "c.md")
        buf = io.StringIO()
        rc = cli.main(["metrics", "complexity", "--git", self.repo, "--json", out_json, "--md", out_md],
                      environ=self.env, out=buf)
        self.assertEqual(rc, cli.EXIT_OK)
        with open(out_json, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["repos"]["repo"]["counts"]["engine"], 3)
        self.assertIn("repo: 엔진 PR 3, 엔진 밖 PR 2, 구분 불가 1, 봇 PR 1", buf.getvalue())
        for argv in (["metrics", "complexity"],                                          # no --git
                     ["metrics", "--git", self.repo],                                     # --git without complexity
                     ["metrics", "complexity", "--git", self.repo, "--records", self.tmp.name],
                     ["metrics", "complexity", "--git", self.repo, "--md", os.path.join(self.repo, "x.md")]):
            with self.subTest(argv=argv):
                self.assertEqual(cli.main(argv, environ=self.env, out=io.StringIO()), cli.EXIT_REFUSED)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "x.md")))


def numbers(**kw):
    """A summary() row: 100 production lines, nothing deep, no function, no repetition — then `kw`."""
    s = {"prod_added": 100, "deep_lines": 0, "max_depth": 3, "function_len_max": None, "dup_lines": 0}
    s.update(kw)
    return s


WORD_APP = "deku-word-app/word_app"


class Judge(unittest.TestCase):
    """1.2.0 D5: complexity.judge against data/measure/complexity-rule.json (the shipped lines)."""

    @classmethod
    def setUpClass(cls):
        cls.rule = complexity.load_rule()

    def over(self, repo=WORD_APP, **kw):
        return complexity.judge(numbers(**kw), repo, self.rule)["over"]

    def test_the_shipped_rule(self):
        self.assertEqual(list(self.rule["metrics"]), list(complexity.METRICS))
        self.assertEqual(self.rule["min_over"], 2)
        self.assertEqual(self.rule["repos"][WORD_APP]["lines"],
                         {"deep_per_100": 32, "max_depth": 12, "function_len_max": 50, "dup_lines": 12})
        self.assertEqual(self.rule["repos"]["japanlifeinfo/poc-service"]["lines"],
                         {"deep_per_100": 26, "max_depth": 10, "function_len_max": 50, "dup_lines": 13})
        self.assertEqual(self.rule["absolute"]["lines"],
                         {"deep_per_100": 32, "max_depth": 12, "function_len_max": 50, "dup_lines": 12})
        self.assertGreaterEqual(min(e["lines"]["function_len_max"] for e in [self.rule["absolute"]]
                                    + list(self.rule["repos"].values())), complexity.LONG_FUNCTION)

    def test_baseline_or_absolute(self):
        for repo, basis, depth_line in ((WORD_APP, "baseline", 12), ("Deku-Word-App/WORD_APP", "baseline", 12),
                                        ("japanlifeinfo/poc-service", "baseline", 10),
                                        ("someone/else", "absolute", 12), (None, "absolute", 12)):
            with self.subTest(repo=repo):
                got = complexity.judge(numbers(), repo, self.rule)
                self.assertEqual((got["basis"], got["lines"]["max_depth"]), (basis, depth_line))
                self.assertTrue(got["source"])

    def test_each_line_is_reached_at_its_value(self):
        """value >= line is over; one below is not — per metric, per repository."""
        for repo in (WORD_APP, "japanlifeinfo/poc-service", None):
            lines = complexity.lines_for(self.rule, repo)[1]["lines"]
            with self.subTest(repo=repo):
                self.assertEqual(self.over(repo, max_depth=lines["max_depth"]), ["max_depth"])
                self.assertEqual(self.over(repo, max_depth=lines["max_depth"] - 1), [])
                self.assertEqual(self.over(repo, function_len_max=lines["function_len_max"]), ["function_len_max"])
                self.assertEqual(self.over(repo, function_len_max=lines["function_len_max"] - 1), [])
                self.assertEqual(self.over(repo, dup_lines=lines["dup_lines"]), ["dup_lines"])
                self.assertEqual(self.over(repo, dup_lines=lines["dup_lines"] - 1), [])
                deep = lines["deep_per_100"]
                self.assertEqual(self.over(repo, prod_added=100, deep_lines=deep), ["deep_per_100"])
                self.assertEqual(self.over(repo, prod_added=100, deep_lines=deep - 1), [])

    def test_the_deep_ratio_needs_a_change_big_enough(self):
        """Under 30 production lines or 10 deep lines the ratio is never over, however high."""
        self.assertEqual(self.over(prod_added=29, deep_lines=29), [])            # 100 / 100 lines, too small
        self.assertEqual(self.over(prod_added=30, deep_lines=10), ["deep_per_100"])     # 33.3
        self.assertEqual(self.over(prod_added=30, deep_lines=9), [])               # 30.0 and too few
        self.assertEqual(self.over(prod_added=20, deep_lines=20, max_depth=12), ["max_depth"])
        got = complexity.judge(numbers(prod_added=30, deep_lines=10), WORD_APP, self.rule)
        self.assertEqual(got["metrics"]["deep_per_100"], 33.3)

    def test_no_value_is_never_over(self):
        got = complexity.judge(numbers(prod_added=0, max_depth=None, function_len_max=None), WORD_APP, self.rule)
        self.assertEqual(got["metrics"], {"deep_per_100": None, "max_depth": None, "function_len_max": None,
                                          "dup_lines": 0})
        self.assertEqual((got["over"], got["large"]), ([], False))

    def test_large_is_min_over_metrics(self):
        one = complexity.judge(numbers(max_depth=14), WORD_APP, self.rule)
        self.assertEqual((one["over"], one["large"]), (["max_depth"], False))
        two = complexity.judge(numbers(deep_lines=40, max_depth=14), WORD_APP, self.rule)
        self.assertEqual((two["over"], two["large"]), (["deep_per_100", "max_depth"], True))
        self.assertEqual(two, {"kind": "complexity-increase", "status": "ok", "basis": "baseline",
                               "source": self.rule["repos"][WORD_APP]["basis"],
                               "metrics": {"deep_per_100": 40.0, "max_depth": 14, "function_len_max": None,
                                           "dup_lines": 0},
                               "lines": self.rule["repos"][WORD_APP]["lines"],
                               "over": ["deep_per_100", "max_depth"], "min_over": 2, "large": True,
                               "prod_added": 100})
        four = complexity.judge(numbers(deep_lines=40, max_depth=14, function_len_max=80, dup_lines=20), None,
                                self.rule)
        self.assertEqual((len(four["over"]), four["large"], four["basis"]), (4, True, "absolute"))

    def test_row_measures_and_judges_and_never_raises(self):
        with open(os.path.join(FIXTURES, "dart.diff"), encoding="utf-8") as f:
            text = f.read()
        got = complexity.row(text, _is_test, WORD_APP, self.rule)
        self.assertEqual((got["status"], got["prod_added"], got["metrics"]["max_depth"]), ("ok", 34, 7))
        self.assertEqual(got["metrics"]["deep_per_100"], round(100 * 4 / 34, 1))
        self.assertFalse(got["large"])

        def boom(path):
            raise RuntimeError("no settings")
        bad = complexity.row(text, boom, WORD_APP, self.rule)
        self.assertEqual(bad, {"kind": "complexity-increase", "status": "failed", "error": "RuntimeError: no settings"})
        self.assertEqual(complexity.row(text, None, WORD_APP, {"format": 9})["status"], "failed")

    def test_a_rule_of_another_shape_is_refused(self):
        def broken(fn):
            r = json.loads(json.dumps(self.rule))
            fn(r)
            return r
        for name, fn in (("format", lambda r: r.update(format=2)),
                         ("metric order", lambda r: r.update(metrics=dict(reversed(list(r["metrics"].items()))))),
                         ("unknown need", lambda r: r["metrics"]["max_depth"].update(needs={"files": 1})),
                         ("min_over 0", lambda r: r.update(min_over=0)),
                         ("min_over 5", lambda r: r.update(min_over=5)),
                         ("absolute line missing", lambda r: r["absolute"]["lines"].pop("dup_lines")),
                         ("line not positive", lambda r: r["repos"][WORD_APP]["lines"].update(max_depth=0)),
                         ("no basis", lambda r: r["repos"][WORD_APP].pop("basis")),
                         ("slug", lambda r: r["repos"].update({"word_app": r["repos"][WORD_APP]}))):
            with self.subTest(name=name), self.assertRaises(complexity.RuleError):
                complexity.check_rule(broken(fn))


if __name__ == "__main__":
    unittest.main()
