"""1.3.0 L2: the local model's tasks — inputs, the head line, the C1 rules, the answer checks, the cache key.

Synthetic data only. The 12-08 measurement's false story ("PR #2145로 머지 완료됐다" of an Issue in review) is kept here
as a made-up case of the same shape.
"""

import json
import os
import tempfile
import unittest

from gxengine import llmtasks as T, schema as S

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = os.path.join(HERE, "golden", "llm")
UPDATE = os.environ.get("GLD_LLM_GOLDEN_UPDATE") == "1"

SOURCE = {
    "issue": 4, "title": "Dark mode toggle", "template": "feature exp-1",
    "steps": [{"id": "analyze", "status": "done", "attempts": 1, "on_fail_count": 0, "verdict": None,
               "note": "analysis written"},
              {"id": "implement", "status": "done", "attempts": 3, "on_fail_count": 2, "verdict": None,
               "note": "toggle in the settings page\nsecond line"},
              {"id": "review-design", "status": "done", "attempts": 2, "on_fail_count": 1, "verdict": "pass",
               "note": "cost was 37.468716 of the budget, see #50"},
              {"id": "pr", "status": "done", "attempts": 1, "on_fail_count": 0, "verdict": None, "note": None}],
    "leader_calls": [{"situation": "plan-gate", "answer": "plan", "reason": "fits-template"},
                     {"situation": "done-gate", "answer": "approve", "reason": "acceptance-met"}],
    "followups": [{"key": "D1:0123abcd", "kind": "doc", "disposition": "followup", "number": 50}],
}


def golden(name, text):
    path = os.path.join(GOLDEN, name)
    if UPDATE:
        os.makedirs(GOLDEN, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    with open(path, encoding="utf-8") as f:
        return f.read()


class Table(unittest.TestCase):
    def test_every_built_task_has_its_prompt_and_schema(self):
        for task, spec in T.TASKS.items():
            with self.subTest(task=task):
                if not spec["built"]:
                    self.assertFalse(spec["default"])
                    continue
                self.assertTrue(T.prompt_text(task).strip())
                sch = T.task_schema(task)
                self.assertEqual(sch["$id"], spec["schema"])
                self.assertEqual(S.load_schema(spec["schema"]), sch)
                self.assertEqual(len(T.prompt_sha(task)), 64)

    def test_the_first_tasks(self):
        self.assertEqual([t for t, s in T.TASKS.items() if s["default"]], ["issue-story", "run-failure-kind"])
        self.assertFalse(T.TASKS["knowledge-hook"]["built"], "K waits for K1")

    def test_run_failure_kinds_are_the_schema_enum(self):
        self.assertEqual(T.failure_rules()["kinds"],
                         T.task_schema("run-failure-kind")["properties"]["kind"]["enum"])


class IssueStory(unittest.TestCase):
    def test_input_golden(self):
        text = T.issue_input(SOURCE)
        self.assertEqual(text, golden("issue-story-input.txt", text))
        for word in ("in-review", "PR #", "$"):
            self.assertNotIn(word, text, "no outcome fact in the input (the head line has them)")

    def test_input_is_capped(self):
        big = dict(SOURCE, steps=[dict(SOURCE["steps"][1], id=f"s{i}", note="x" * 900) for i in range(80)])
        text = T.issue_input(big)
        self.assertLessEqual(len(text), T.TASKS["issue-story"]["input_max"])
        self.assertTrue(text.endswith("…"))
        self.assertIn("x" * 299 + "…", text, "a step note is cut to STEP_NOTE_MAX")

    def test_head(self):
        d = {"issue": 4, "column": "in-review", "pr": {"number": 41, "url": None},
             "cost": {"total": 3.25, "partial": False}, "created_at": "2026-12-08T09:00:00Z",
             "updated_at": "2026-12-08T13:05:00Z", "steps": SOURCE["steps"]}
        self.assertEqual(T.issue_head(d), "#4 · in-review · PR #41 · $3.25 · 4h 05m · 되돌아감 3회")
        d.update(pr=None, column="running", cost={"total": 0.75, "partial": True}, updated_at=None, steps=[])
        self.assertEqual(T.issue_head(d), "#4 · running · PR 없음 · $0.75 (진행 중) · 되돌아감 0회")

    def check(self, story):
        return T.check("issue-story", {"story": story}, T.issue_input(SOURCE))

    def test_a_good_story(self):
        self.assertEqual(self.check("implement 단계가 두 번 되돌아가 3번째 시도에서 설정 화면 토글을 넣었고, review-design 은 "
                                    "2번 만에 pass 했으며 문서 후속 #50 이 남았다."), [])

    def test_the_measured_false_story(self):
        """12-08: an Issue in review was told merged — an outcome word and a PR number the input does not have."""
        got = self.check("구현과 리뷰를 거쳐 PR #2145로 머지 완료됐다.")
        self.assertIn("outcome-word", got)
        self.assertIn("ungrounded-ref", got)

    def test_numbers(self):
        self.assertEqual(self.check("review-design 노트에 비용 37.47 이 적혔다."), [], "rounded to 2 decimals")
        self.assertEqual(self.check("review-design 노트에 비용 37.5 가 적혔다."), [], "rounded to 1 decimal")
        self.assertIn("ungrounded-number", self.check("review-design 노트에 비용 37.48 이 적혔다."))
        self.assertIn("ungrounded-number", self.check("implement 는 모두 7번 시도했다."))
        self.assertEqual(self.check("implement 는 3번 시도했다."), [])

    def test_refs(self):
        self.assertIn("ungrounded-ref", self.check("문서 후속 #51 이 남았다."))
        self.assertEqual(self.check("이슈 #4 의 문서 후속 #50 이 남았다."), [], "the Issue's own number is in the input")

    def test_outcome_words(self):
        for s in ("구현을 완료했다", "리뷰가 승인됨", "PR 이 merged 되었다", "이슈가 닫힘 처리", "배포했다", "결국 실패로 끝났다"):
            with self.subTest(s=s):
                self.assertIn("outcome-word", self.check(s))

    def test_length_language_empty(self):
        self.assertIn("too-long", self.check("가" * 241))
        self.assertIn("not-korean", self.check("implement was sent back twice and review-design passed."))
        self.assertEqual(self.check("   "), ["empty"])
        self.assertEqual(T.check("issue-story", {}, "x"), ["empty"])


LOG = "\n".join(["Resolving dependencies...", "Got dependencies!", "Analyzing app...", "No issues found! (ran in 9.9s)",
                 "docs/specs/7/skeleton.md",
                 "141:52-141:110 warning Unexpected reference to undefined definition no-undefined-references remark-lint",
                 "", "⚠ 1 warning"])


class RunFailureKind(unittest.TestCase):
    def test_rules(self):
        cases = [
            (("test", "test", {"exit_code": None, "timed_out": True}, "x"), "timeout"),
            (("build", "build", {"exit_code": 127, "timed_out": False}, "sh: flutter: command not found"), "missing-tool"),
            (("lint", "lint", {"exit_code": 1, "timed_out": False}, LOG), "doc-lint"),
            (("lint", "lint", {"exit_code": 1}, "Formatted 3 files (2 changed) in 0.1 seconds."), "format"),
            (("format", "fmt", {"exit_code": 1}, "would reformat src/a.py"), "format"),
            (("lint", "lint", {"exit_code": 1}, "  error • Undefined name 'x' • lib/a.dart:3:1 • undefined_identifier"),
             "lint-error"),
            (("check", "lint", {"exit_code": 1}, "2 issues found. (ran in 3.0s)"), "lint-error"),
            (("lint", "lint", {"exit_code": 1}, "something odd happened"), "unknown"),
            (("test", "test", {"exit_code": 1}, "2 issues found"), "unknown"),     # not a lint step: the model's
        ]
        for args, want in cases:
            with self.subTest(args=args[:2], want=want):
                self.assertEqual(T.failure_rule(*args), want)

    def test_targets(self):
        self.assertTrue(T.failure_target({"status": "failed", "code": "check-failed", "detail": "run-nonzero"}))
        self.assertTrue(T.failure_target({"detail": "required-check-fail"}))
        for d in ("foreign-output", "dirty-tree", "run-dirty-tree", "verdict-block", None):
            self.assertFalse(T.failure_target({"detail": d}), d)
        self.assertFalse(T.failure_target(None))

    def test_clean_log(self):
        raw = ("x" * 7000 + "\n\x1b[4m\x1b[33mdocs/a.md\x1b[39m\x1b[24m\r\nline two\n50%\r100%\n").encode()
        text = T.clean_log(raw)
        self.assertEqual(text.split("\n")[-3:], ["docs/a.md", "line two", "100%"])
        self.assertNotIn("\x1b", text)
        self.assertLessEqual(len(text), T.LOG_TAIL_BYTES)
        self.assertFalse(text.startswith("x"), "the cut first line is dropped")

    def test_input_and_checks(self):
        inp = T.failure_input("lint", "lint", LOG)
        self.assertEqual(inp, golden("run-failure-kind-input.txt", inp))
        line = "141:52-141:110 warning Unexpected reference to undefined definition no-undefined-references remark-lint"
        self.assertEqual(T.check("run-failure-kind", {"kind": "doc-lint", "evidence_line": line}, inp), [])
        self.assertEqual(T.check("run-failure-kind", {"kind": "doc-lint", "evidence_line": "  " + line + " "}, inp), [])
        self.assertEqual(T.check("run-failure-kind", {"kind": "lint", "evidence_line": line}, inp), ["not-closed"])
        self.assertEqual(T.check("run-failure-kind", {"kind": "doc-lint", "evidence_line": line[:40]}, inp),
                         ["evidence-not-in-input"], "a shortened line is not the line")
        self.assertEqual(T.check("run-failure-kind", {"kind": "other", "evidence_line": "command: lint"}, inp),
                         ["evidence-not-in-input"], "the header is not the log")

    def test_quote(self):
        self.assertEqual(T.check_quote("needs a human", "it needs a human answer"), [])
        self.assertEqual(T.check_quote("needs a person", "it needs a human answer"), ["quote-not-in-input"])
        self.assertEqual(T.check_quote("ab", "ab"), ["no-quote"])


class CacheKey(unittest.TestCase):
    def test_every_part_changes_the_key(self):
        base = T.cache_key("issue-story", "in", "digest-a", T.options("issue-story", 16384))
        self.assertEqual(len(base), 64)
        self.assertEqual(base, T.cache_key("issue-story", "in", "digest-a", T.options("issue-story", 16384)))
        others = {T.cache_key("run-failure-kind", "in", "digest-a", T.options("issue-story", 16384)),
                  T.cache_key("issue-story", "in2", "digest-a", T.options("issue-story", 16384)),
                  T.cache_key("issue-story", "in", "digest-b", T.options("issue-story", 16384)),
                  T.cache_key("issue-story", "in", "digest-a", T.options("issue-story", 8192))}
        self.assertEqual(len(others), 4)
        self.assertNotIn(base, others)

    def test_prompt_and_schema_are_in_the_key(self):
        orig = T.prompt_sha
        try:
            T.prompt_sha = lambda task: "0" * 64
            other = T.cache_key("issue-story", "in", "d", {})
        finally:
            T.prompt_sha = orig
        self.assertNotEqual(other, T.cache_key("issue-story", "in", "d", {}))

    def test_read_cache(self):
        home = os.path.realpath(tempfile.mkdtemp())
        key = "a" * 64
        self.assertIsNone(T.read_cache(home, "issue-story", "acme/app", key))
        path = T.cache_path(home, "issue-story", "acme/app", key)
        self.assertEqual(os.path.relpath(path, home), f"llm/cache/issue-story/acme/app/{key}.json")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            json.dump({"task": "issue-story", "key": key, "status": "ok"}, f)
        self.assertEqual(T.read_cache(home, "issue-story", "acme/app", key)["status"], "ok")
        with open(path, "w") as f:
            json.dump({"task": "issue-story", "key": "b" * 64}, f)
        self.assertIsNone(T.read_cache(home, "issue-story", "acme/app", key), "another key's entry")
        for bad in ("../x", "A" * 64, ""):
            with self.assertRaises(ValueError):
                T.cache_path(home, "issue-story", "acme/app", bad)
        with self.assertRaises(ValueError):
            T.cache_path(home, "no-such-task", "acme/app", key)


if __name__ == "__main__":
    unittest.main()
