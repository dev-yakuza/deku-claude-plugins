"""1.3.0 C1: gxengine/comments.py — the comments one diff adds and removes (design v130/c1-code-comments-design.md §3).

The fixtures tests/fixtures/comments/*.diff are real `git diff --cached -M` output of small samples:
  ts.diff      src/api.ts (a doc block grown by a line; a string with `//` and a URL plus a trailing `// see #123`, a
               regex literal of slashes, a template string over three lines holding `// not a comment`, commented-out
               code, an unlinked and a linked TODO, UTF-8 / ISO-8859-1 / colour #333333, a ticket key and a
               docs/specs path, an ESLint directive with its reason, a bare @ts-ignore, a dated change note)
               + src/api.test.ts (a TC-01 comment, an inline block) + src/long.ts (a hunk starting inside a doc block)
  dart.diff    lib/store.dart (Copyright, a `///` doc with a ``` example block, a raw string with `//`, a ''' string
               holding `// …`, hive#1234, two `// ignore:` each under a comment, `/* print(count); */`)
  python.diff  tools/check.py (module and function docstrings — one holding `# …` —, `"# …"` in a string,
               `# print(text)`, `# noqa` under commented-out code, `# Removed in 2026-12, see AC 2.`, `# type: ignore`)
  astro.diff   src/pages/index.astro (frontmatter `//`, `<!-- -->`, `{/* */}` over two lines, a `//` inside a URL and
               after prose — not comments)
"""

import os
import unittest

from gxengine import comments
from gxengine.policy import paths as policypaths

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures", "comments")


def _is_test(path):
    return policypaths.classify(path).name_test


def _text(name):
    with open(os.path.join(FIXTURES, name + ".diff"), encoding="utf-8") as f:
        return f.read()


def _measure(name, repo="acme/words"):
    return comments.measure(_text(name), _is_test, repo)


def _counts(p):
    return {k: p[k] for k in ("code", "doc", "impl", "trailing", "legal", "removed_doc", "removed_impl",
                              "commented_out")}


def _shown(m, kind):
    return [(e["path"], e["line"], e["rule"]) for e in m["shown"][kind]]


def _diff(path, *added, removed=(), start=1):
    body = [f"-{t}" for t in removed] + [f"+{t}" for t in added]
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
            f"@@ -{start},{len(removed)} +{start},{len(added)} @@\n" + "\n".join(body) + "\n")


class TypeScript(unittest.TestCase):
    def test_lines_by_kind(self):
        m = _measure("ts")
        self.assertEqual((m["files"], m["unread_files"], m["langs"]), (3, 0, {"ts": 3}))
        self.assertEqual(_counts(m["prod"]), {"code": 8, "doc": 2, "impl": 8, "trailing": 1, "legal": 0,
                                              "removed_doc": 2, "removed_impl": 1, "commented_out": 1})
        self.assertEqual(m["prod"]["ratio"], round(10 / 18, 4))

    def test_strings_regex_and_template_hold_no_comment(self):
        # `"http://example.com//api"`, `/\/\/+/g` and the template's `// not a comment` are code lines; the only
        # trailing comment is `// see #123`
        m = _measure("ts")
        self.assertEqual(m["prod"]["trailing"], 1)
        self.assertIn(("src/api.ts", 7, "issue-number"), _shown(m, "tracking_strong"))

    def test_tracking(self):
        m = _measure("ts")
        self.assertEqual(m["prod"]["tracking"], {"strong": 3, "weak": 1})
        self.assertEqual(_shown(m, "tracking_strong"), [
            ("src/api.test.ts", 1, "test-case-id"), ("src/api.ts", 7, "issue-number"), ("src/api.ts", 16, "spec-path"),
            ("src/long.ts", 9, "issue-number")])
        # UTF-8, ISO-8859-1 and #333333 (line 15) and the linked TODO(#45) (line 14) are not tracking
        self.assertEqual(_shown(m, "tracking_weak"), [("src/api.ts", 21, "date")])

    def test_commented_out_suppressions_todo(self):
        m = _measure("ts")
        self.assertEqual(_shown(m, "commented_out"), [("src/api.ts", 12, "code-shaped")])
        self.assertEqual(m["prod"]["suppressions"], {"count": 2, "without_reason": 1})     # `-- the CLI …` is one
        self.assertEqual(_shown(m, "without_reason"), [("src/api.ts", 19, "ts")])
        self.assertEqual(m["prod"]["todo"], {"count": 2, "unlinked": 1})
        self.assertEqual(_shown(m, "todo_unlinked"), [("src/api.ts", 13, "todo")])
        self.assertEqual(m["shown"]["commented_out"][0]["text"], "const old = fetch(url);")

    def test_hunk_starting_inside_a_block(self):
        # src/long.ts: the hunk starts at ` * Rule 5`, two doc lines removed, one added
        m = comments.measure("diff --git a/src/long.ts" + _text("ts").split("diff --git a/src/long.ts")[1])
        self.assertEqual((m["prod"]["doc"], m["prod"]["removed_doc"], m["prod"]["code"]), (1, 2, 0))

    def test_test_file_apart(self):
        t = _measure("ts")["test"]
        self.assertEqual(_counts(t), {"code": 3, "doc": 0, "impl": 1, "trailing": 1, "legal": 0, "removed_doc": 0,
                                      "removed_impl": 0, "commented_out": 0})
        self.assertEqual(t["tracking"]["strong"], 1)

    def test_without_a_test_judgment_every_file_is_prod(self):
        m = comments.measure(_text("ts"))
        self.assertEqual((m["prod"]["code"], m["test"]["code"]), (11, 0))


class Dart(unittest.TestCase):
    def test_lines_by_kind(self):
        m = _measure("dart")
        self.assertEqual(_counts(m["prod"]), {"code": 6, "doc": 4, "impl": 5, "trailing": 0, "legal": 1,
                                              "removed_doc": 0, "removed_impl": 1, "commented_out": 1})

    def test_doc_example_raw_and_triple_strings(self):
        # `/// final s = Store(box);` inside ``` is documentation, not commented-out code; r'C:\data//x' and the
        # ''' string's `// not a comment either` are code; `/* print(count); */` is commented-out code
        m = _measure("dart")
        self.assertEqual(_shown(m, "commented_out"), [("lib/store.dart", 23, "code-shaped")])

    def test_hash_after_a_word_and_ignore_under_a_comment(self):
        m = _measure("dart")
        self.assertEqual(m["prod"]["tracking"], {"strong": 0, "weak": 0})                  # hive#1234
        self.assertEqual(m["prod"]["suppressions"], {"count": 2, "without_reason": 0})


class Python(unittest.TestCase):
    def test_lines_by_kind(self):
        m = _measure("python")
        self.assertEqual(_counts(m["prod"]), {"code": 3, "doc": 4, "impl": 2, "trailing": 2, "legal": 0,
                                              "removed_doc": 0, "removed_impl": 1, "commented_out": 1})

    def test_docstrings_and_strings(self):
        # the module docstring (hunk at line 1), main's docstring holding `# not a comment…`, `"# not a comment"`
        m = _measure("python")
        self.assertEqual(_shown(m, "commented_out"), [("tools/check.py", 11, "code-shaped")])

    def test_tracking_and_suppressions(self):
        m = _measure("python")
        self.assertEqual(_shown(m, "tracking_strong"), [("tools/check.py", 13, "acceptance-criterion")])
        self.assertEqual(_shown(m, "tracking_weak"), [("tools/check.py", 13, "date")])
        # `# noqa: F841` under `# print(text)` (commented-out code is no reason); `# type: ignore` under a comment
        self.assertEqual(m["prod"]["suppressions"], {"count": 2, "without_reason": 1})
        self.assertEqual(_shown(m, "without_reason"), [("tools/check.py", 12, "noqa")])

    def test_a_string_after_code_is_no_docstring(self):
        m = comments.measure(_diff("x.py", "def f():", "    x = 1", '    """not a docstring"""', start=5))
        self.assertEqual((m["prod"]["code"], m["prod"]["doc"]), (3, 0))


class Astro(unittest.TestCase):
    def test_line_start_comments_only(self):
        m = _measure("astro")
        self.assertEqual(_counts(m["prod"]), {"code": 5, "doc": 0, "impl": 4, "trailing": 0, "legal": 0,
                                              "removed_doc": 0, "removed_impl": 0, "commented_out": 0})


class Rules(unittest.TestCase):
    def test_this_repository_issue_url_is_tracking_another_is_not(self):
        text = _diff("a.ts", "// see https://github.com/acme/words/issues/12",
                     "// upstream https://github.com/dart-lang/sdk/issues/4321#c12")
        m = comments.measure(text, repo="ACME/words")
        self.assertEqual(_shown(m, "tracking_strong"), [("a.ts", 1, "issue-url")])
        self.assertEqual(comments.measure(text)["prod"]["tracking"]["strong"], 0)      # no repository: no URL rule

    def test_colours_and_standards_are_not_tracking(self):
        m = comments.measure(_diff("a.ts", "// #fafafa #12345678 SHA-256 RFC-7231 &#123;", "// see #42",
                                   "// ABC-9 broke it"))
        self.assertEqual(_shown(m, "tracking_strong"), [("a.ts", 2, "issue-number"), ("a.ts", 3, "ticket-key")])

    def test_history_words_count_at_the_head_only(self):
        m = comments.measure(_diff("a.ts", "// Updated to the new API", "// The value is added to the total",
                                   "// The cache no longer holds misses", "// 기존에는 캐시가 없었다"))
        self.assertEqual([e["line"] for e in m["shown"]["tracking_weak"]], [1, 3, 4])

    def test_a_linked_todo_keeps_its_other_patterns(self):
        m = comments.measure(_diff("a.ts", "// TODO(#4): see docs/specs/4/analysis.md",
                                   "// TODO(kim): one day", "// FIXME https://example.com/bug/1"))
        self.assertEqual(_shown(m, "tracking_strong"), [("a.ts", 1, "spec-path")])
        self.assertEqual(m["prod"]["todo"], {"count": 3, "unlinked": 0})

    def test_prose_ending_in_a_full_stop_is_not_code(self):
        m = comments.measure(_diff("a.ts", "// return early when the list is empty.", "// if (x) { y(); }",
                                   "// https://example.com/a?b=c;"))
        self.assertEqual([e["line"] for e in m["shown"]["commented_out"]], [2])

    def test_prose_is_never_code(self):
        """Real-record trial (human commits of word_app / poc-service): prose read as commented-out code."""
        m = comments.measure(_diff("a.dart", "// await 이전 동기 구간에서 상한을 소비한다(동시 실패도 1건).",
                                   "// and the inline PEM `cert`/`key`: client-certificate auth; `otp`: a one-time "
                                   "password;", "// print('안녕');", "// await load(x);"))
        self.assertEqual([e["line"] for e in m["shown"]["commented_out"]], [3, 4])

    def test_the_issue_s_working_folder_is_left_out(self):
        """Real-record trial: docs/specs/<N>/apply_fix.py names its own path in its usage line."""
        m = comments.measure(_diff("docs/specs/1941/apply_fix.py", '"""Usage: python3 -I docs/specs/1941/apply_fix.py"""',
                                   "# see #1941"))
        self.assertEqual((m["files"], m["prod"]["tracking"]["strong"]), (0, 0))

    def test_files_left_out_and_unread(self):
        text = (_diff("lib/a.g.dart", "// generated") + _diff("README.md", "<!-- x -->")
                + _diff("app/Main.kt", "// kotlin") + "diff --git a/b.png b/b.png\nBinary files a/b.png and b/b.png "
                "differ\n" + "diff --git a/old.ts b/old.ts\ndeleted file mode 100644\n--- a/old.ts\n+++ /dev/null\n"
                "@@ -1,1 +0,0 @@\n-// gone\n")
        m = comments.measure(text)
        self.assertEqual((m["files"], m["unread_files"], m["prod"]["removed_impl"]), (0, 1, 0))

    def test_shown_is_bounded(self):
        m = comments.measure(_diff("a.ts", *[f"// see #{n}" for n in range(1, 15)]))
        self.assertEqual((m["prod"]["tracking"]["strong"], len(m["shown"]["tracking_strong"])),
                         (14, comments.SHOWN_MAX))

    def test_empty_diff(self):
        m = comments.measure("")
        self.assertEqual((m["files"], m["prod"]["ratio"], m["shown"]["commented_out"]), (0, None, []))

    def test_the_shipped_rule_loads(self):
        rule = comments.load_rule()
        self.assertEqual(rule["format"], comments.RULE_FORMAT)

    def test_a_rule_of_another_shape_is_refused(self):
        with self.assertRaises(comments.RuleError):
            comments.measure("", rule={"format": 1})


class Row(unittest.TestCase):
    def test_ok(self):
        r = comments.row(_text("dart"), _is_test, "acme/words")
        self.assertEqual((r["kind"], r["status"], r["prod"]["legal"]), (comments.KIND, comments.OK, 1))

    def test_never_raises(self):
        r = comments.row("", rule={"format": 1})
        self.assertEqual((r["kind"], r["status"]), (comments.KIND, comments.FAILED))
        self.assertIn("RuleError", r["error"])


if __name__ == "__main__":
    unittest.main()
