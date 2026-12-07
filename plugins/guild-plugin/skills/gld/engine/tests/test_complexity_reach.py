"""1.2.0 D5 extension — complexity.reach: where the functions and classes a branch adds are used (plan-4-5
「추가 반영」: callers = 1, held up by tests only), codequery.word_hits as the lookup. Pure part with a fake lookup, the
lookup on a temporary git repository."""

import os
import shutil
import subprocess
import tempfile
import unittest

from gxengine import codequery, complexity, prbody, schema
from gxengine.policy import disclosure
from tests.test_disclosure_public import cx, report


def added(path, lines, start=1, new=True):
    head = f"diff --git a/{path} b/{path}\n" + ("new file mode 100644\n--- /dev/null\n" if new else f"--- a/{path}\n")
    return head + f"+++ b/{path}\n@@ -0,0 +{start},{len(lines)} @@\n" + "".join(f"+{x}\n" for x in lines)


def is_test(p):
    return p.startswith("test/") or p.endswith("_test.py")


DART = added("lib/cart.dart", [
    "class CartTotal {",
    "  CartTotal(this.items) {",
    "  }",
    "  final List<int> items;",
    "  int sum() {",
    "    return items.fold(0, (a, b) => a + b);",
    "  }",
    "  @override",
    "  String toString() {",
    "    return 'x';",
    "  }",
    "}",
    "int onlyForTests(int x) {",
    "  return x;",
    "}"])
PY = added("tools/report.py", ["def __init__(self):", "    pass", "def render(rows):", "    return rows",
                               "class Table:", "    pass"])
TS = added("src/util.ts", ["export const fmt = (n: number) => n.toFixed(2);", "export function pad(s: string) {",
                           "  return s;", "}"])
GO = added("svc/main.go", ["func Run() {", "}"])
TEST = added("test/cart_test.dart", ["void helperInTest() {", "}"])


class Names(unittest.TestCase):
    def test_the_declarations_by_language(self):
        names, skipped, unknown = complexity.new_names(DART + PY + TS + GO + TEST, is_test)
        self.assertEqual([(n["name"], n["kind"], n["path"], n["line"]) for n in names.values()], [
            ("CartTotal", "class", "lib/cart.dart", 1), ("sum", "function", "lib/cart.dart", 5),
            ("onlyForTests", "function", "lib/cart.dart", 13), ("render", "function", "tools/report.py", 3),
            ("Table", "class", "tools/report.py", 5), ("fmt", "function", "src/util.ts", 1),
            ("pad", "function", "src/util.ts", 2)])
        self.assertEqual(skipped, 3)          # the constructor, the @override, the dunder
        self.assertEqual(unknown, 1)          # svc/main.go — no table reads Go

    def test_a_name_declared_twice_is_one(self):
        names, _, _ = complexity.new_names(added("lib/a.dart", ["int ff() {", "}"])
                                           + added("lib/b.dart", ["int ff() {", "}"], start=4), is_test)
        self.assertEqual(names["ff"]["at"], [("lib/a.dart", 1), ("lib/b.dart", 4)])

    def test_a_modified_file_counts_new_side_lines(self):
        diff = ("diff --git a/lib/a.dart b/lib/a.dart\n--- a/lib/a.dart\n+++ b/lib/a.dart\n@@ -10,2 +10,4 @@\n"
                " void aa() {}\n-void bb() {}\n+void cc() {}\n+\n+int dd() {\n")
        names, _, _ = complexity.new_names(diff, is_test)
        self.assertEqual([(n["name"], n["line"]) for n in names.values()], [("cc", 11), ("dd", 13)])


def fake(table):
    def hits(names):
        return {n: table.get(n, []) for n in names}
    return hits


class Reach(unittest.TestCase):
    def test_single_and_test_only(self):
        got = complexity.reach(DART, is_test, fake({
            "CartTotal": [("lib/cart.dart", 1, "class CartTotal {"), ("lib/page.dart", 9, "  final t = CartTotal(x);")],
            "sum": [("lib/cart.dart", 5, "  int sum() {"), ("lib/page.dart", 10, "t.sum()"),
                    ("lib/page.dart", 11, "t.sum()")],
            "onlyForTests": [("lib/cart.dart", 13, "int onlyForTests(int x) {"),
                             ("lib/cart.dart", 1, "// onlyForTests is for the tests"),
                             ("lib/index.dart", 1, "export 'cart.dart' show onlyForTests;"),
                             ("test/cart_test.dart", 3, "expect(onlyForTests(1), 1);")]}))
        self.assertEqual(got["single"], [{"name": "CartTotal", "kind": "class", "path": "lib/cart.dart", "line": 1,
                                          "prod": 1, "test": 0}])
        self.assertEqual(got["test_only"], [{"name": "onlyForTests", "kind": "function", "path": "lib/cart.dart",
                                             "line": 13, "prod": 0, "test": 1}])
        self.assertEqual((got["status"], got["names"], got["skipped"], got["unknown"], got["truncated"],
                          got["single_count"], got["test_only_count"]), ("ok", 3, 2, 0, False, 1, 1))

    def test_only_source_files_count(self):
        """word_app 8123579c: the Issue's docs/specs/<N>/skeleton.md named every new function — no use of it."""
        got = complexity.reach(DART, is_test, fake({"sum": [
            ("docs/specs/9/skeleton.md", 3, "`sum()` adds the items"), ("lib/cart.g.dart", 7, "x.sum();"),
            ("pubspec.yaml", 2, "sum: 1"), ("lib/page.dart", 10, "t.sum()")]}))
        self.assertEqual([(x["name"], x["prod"]) for x in got["single"]], [("sum", 1)])

    def test_no_reference_is_neither(self):
        got = complexity.reach(TS, is_test, fake({}))
        self.assertEqual((got["single"], got["test_only"]), ([], []))

    def test_caps(self):
        many = added("lib/m.dart", [f"int f{i}() => {i};" for i in range(complexity.REACH_NAMES_MAX + 5)])
        asked = []

        def hits(names):
            asked.extend(names)
            return {n: [("lib/x.dart", 1, f"{n}();")] for n in names}
        got = complexity.reach(many, is_test, hits)
        self.assertEqual(len(asked), complexity.REACH_NAMES_MAX)
        self.assertTrue(got["truncated"])
        self.assertEqual(got["single_count"], complexity.REACH_NAMES_MAX)
        self.assertEqual(len(got["single"]), complexity.REACH_SHOWN)

    def test_no_new_name_asks_nothing(self):
        def hits(names):
            raise AssertionError("asked")
        self.assertEqual(complexity.reach(GO + TEST, is_test, hits)["names"], 0)


class Row(unittest.TestCase):
    def test_without_hits_the_row_of_before(self):
        self.assertNotIn("reach", complexity.row(DART, is_test, "someone/else"))

    def test_with_hits_and_a_failing_lookup(self):
        r = complexity.row(DART, is_test, "someone/else", hits=fake({}))
        self.assertEqual(r["reach"]["status"], "ok")
        schema.validate(report(complexity=r), "disclosure")

        def broken(names):
            raise RuntimeError("git grep failed")
        r = complexity.row(DART, is_test, "someone/else", hits=broken)
        self.assertEqual(r["reach"], {"status": "failed", "error": "RuntimeError: git grep failed"})
        self.assertEqual(r["status"], "ok")
        schema.validate(report(complexity=r), "disclosure")


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                            GIT_COMMITTER_EMAIL="t@t"))


class WordHits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = dict(os.environ, GLD_ENGINE_HOME=os.path.join(self.tmp, "home"))
        self.root = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.root, "lib"))
        os.makedirs(os.path.join(self.root, "test"))
        files = {"lib/cart.dart": "int onlyForTests(int x) {\n  return x;\n}\nint used() => 1;\n",
                 "lib/page.dart": "import 'cart.dart';\nvoid main() { used(); }\n",
                 "test/cart_test.dart": "void t() { onlyForTests(1); }\n",
                 ".env": "onlyForTests=1\n"}
        for p, text in files.items():
            with open(os.path.join(self.root, p), "w") as f:
                f.write(text)
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")
        self.head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, capture_output=True,
                                   text=True).stdout.strip()

    def test_the_lines_at_the_revision_secrets_left_out(self):
        with open(os.path.join(self.root, "lib", "page.dart"), "a") as f:
            f.write("void later() { onlyForTests(2); }\n")             # the working tree is not read
        got = codequery.word_hits(self.root, self.head, ["onlyForTests", "used", "used"], self.env)
        self.assertEqual(got["onlyForTests"], [("lib/cart.dart", 1, "int onlyForTests(int x) {"),
                                               ("test/cart_test.dart", 1, "void t() { onlyForTests(1); }")])
        self.assertEqual([h[:2] for h in got["used"]], [("lib/cart.dart", 4), ("lib/page.dart", 2)])
        self.assertEqual(codequery.word_hits(self.root, self.head, [], self.env), {})

    def test_refused(self):
        for names in (["a b"], ["-e"], [""]):
            with self.subTest(names=names), self.assertRaises(codequery.QueryError):
                codequery.word_hits(self.root, self.head, names, self.env)
        with self.assertRaises(codequery.QueryError):
            codequery.word_hits(self.root, "--output=x", ["used"], self.env)

    def test_the_row_with_the_lookup(self):
        diff = added("lib/cart.dart", ["int onlyForTests(int x) {", "  return x;", "}", "int used() => 1;"])
        r = complexity.row(diff, is_test, None,
                           hits=lambda names: codequery.word_hits(self.root, self.head, names, self.env))
        self.assertEqual([x["name"] for x in r["reach"]["test_only"]], ["onlyForTests"])
        self.assertEqual([x["name"] for x in r["reach"]["single"]], ["used"])


def entry(name, path="lib/cart.dart", line=3, prod=1, test=0, kind="function"):
    return {"name": name, "kind": kind, "path": path, "line": line, "prod": prod, "test": test}


def reach_row(single=(), test_only=(), **kw):
    r = {"status": "ok", "langs": list(complexity.REACH_LANGS), "names": 9, "skipped": 2, "unknown": 1,
         "truncated": False, "single_count": len(single), "test_only_count": len(test_only), "single": list(single),
         "test_only": list(test_only)}
    r.update(kw)
    return r


class PrBody(unittest.TestCase):
    """The PR's reach lines (with features.disclosure on the summary carries the row as the report has it)."""

    def summ(self, reach, **cxkw):
        row = dict(cx(max_depth=5, function_len_max=None, **cxkw), reach=reach)
        return disclosure.summary(report(items=[], declared=[], not_found=(), complexity=row))

    def test_items_and_the_section_line(self):
        s = self.summ(reach_row(single=[entry(f"step{i}", line=i + 1) for i in range(5)],
                                test_only=[entry("onlyForTests", line=13, prod=0, test=2)]))
        items = prbody._disclosure_items(s)
        self.assertEqual([(d.kind, d.rank) for d in items], [("test-only-code", 2), ("single-use", 4)])
        self.assertEqual(items[0].line, "- 테스트에서만 쓰는 새 제품 코드 1개 (엔진 근사): `onlyForTests` "
                                        "(`lib/cart.dart:13`) — 테스트를 위해서만 있는 코드인지 봐 주세요")
        self.assertEqual(items[1].line, "- 한 곳에서만 쓰는 새 함수·클래스 5개 (엔진 근사): `step0` (`lib/cart.dart:1`), "
                                        "`step1` (`lib/cart.dart:2`), `step2` (`lib/cart.dart:3`) 외 2개 — 따로 둘 "
                                        "이유가 있는지 봐 주세요")
        self.assertEqual(items[0].paths, ("lib/cart.dart",))
        self.assertIn("- 새 함수·클래스 쓰임 (엔진 근사, Dart·TS/JS·Python): 찾아본 이름 9 · 한 곳에서만 5 · 테스트에서만 1 "
                      "· 프레임워크 표지·생성자 등 뺀 것 2 · 다른 언어 파일 1개는 판단하지 않음",
                      prbody._disclosure_section(s))

    def test_the_top_puts_test_only_with_the_large_complexity(self):
        s = self.summ(reach_row(test_only=[entry("onlyForTests", prod=0, test=1)]))
        top = prbody._review_top(prbody._disclosure_items(s) + [
            prbody.Disclosure("assumption", 3, "- 가정: x", "analysis")])
        self.assertTrue(top[0].startswith("1. 테스트에서만 쓰는 새 제품 코드 1개"), top)

    def test_nothing_found_failed_and_truncated(self):
        for reach, line in ((reach_row(skipped=0, unknown=0),
                             "- 새 함수·클래스 쓰임 (엔진 근사, Dart·TS/JS·Python): 찾아본 이름 9 · 한 곳에서만 0 · "
                             "테스트에서만 0"),
                            (reach_row(skipped=0, unknown=0, truncated=True),
                             "- 새 함수·클래스 쓰임 (엔진 근사, Dart·TS/JS·Python): 찾아본 이름 9 (앞의 것만 — 더 있음) · "
                             "한 곳에서만 0 · 테스트에서만 0"),
                            ({"status": "failed", "error": "GitFailed: git grep failed"},
                             "- 새 함수·클래스 쓰임: 찾지 못함 — GitFailed: git grep failed")):
            with self.subTest(line=line):
                s = self.summ(reach)
                self.assertEqual(prbody._disclosure_items(s), [])
                self.assertIn(line, prbody._disclosure_section(s))

    def test_without_reach_nothing_changes(self):
        s = disclosure.summary(report(items=[], declared=[], not_found=(), complexity=cx(max_depth=5)))
        self.assertFalse(any("새 함수·클래스" in x for x in prbody._disclosure_section(s)))


if __name__ == "__main__":
    unittest.main()
