"""Stage 3 flow — irreversible changes and their levels (V9, session B2): TI1–TI4, TI6."""

import json
import unittest

from gxengine import codes, driver, lifecycle, store
from tests import s3_world as S


def rule(category, *globs, level=None):
    r = {"kind": "irreversible", "category": category, "globs": list(globs), "note": "n"}
    if level:
        r["level"] = level
    return r


def code(c, where="deploy.sh", by="engine", note="ships it"):
    return {"code": c, "where": where, "note": note, "by": by}


def asked(state):
    return [(d["category"], d["code"] or d["path"]) for d in state["irreversible"]["approved"]]


class Notify(S.Stage3):
    cfg = S.config(path_rules=[S.TEST_CODE, S.SAFETY_NET, rule("hard-to-revert", "src/app.py"),
                               rule("human-executed", "db/*.sql", level="proceed"),
                               rule("human-executed", "db/b.sql")])

    def test_ti1_ti4_notify_goes_on_with_the_label_and_the_lowered_level(self):
        s = self.sess(implement=[{"write": {"src/app.py": "x = 2\n", "db/a.sql": "a\n", "db/b.sql": "b\n"},
                                  "commit": "feat: x"}])
        self.ok(self.run3(self.leader(), session=s))
        got = {d["path"]: (d["level"], d["default_level"], d["lowered"], d["source"], d["step"], d["attempt"])
               for d in self.state()["irreversible"]["detected"]}
        self.assertEqual(got, {
            "src/app.py": ("notify", "notify", False, "path-rule", "implement", 1),
            "db/a.sql": ("proceed", "notify", True, "path-rule", "implement", 1),
            "db/b.sql": ("notify", "notify", False, "path-rule", "implement", 1)})      # the strictest rule
        self.assertEqual(self.gh.names().count("add_label"), 1)
        self.assertEqual([c for c in self.gh.calls if c["fn"] == "add_label"][0]["name"], "guild:irreversible")
        self.assertEqual(len(self.log("irreversible-detected")), 3)
        # no comment beyond the summary, the assumptions and the completion
        posts = [c for c in self.w.gh_calls() if c["argv"][:3] == ["api", "-X", "POST"]
                 and c["argv"][3].endswith("/comments")]
        self.assertEqual(len(posts), 3)
        self.assertTrue(any("- irreversible: 3" in (c["stdin"] or "") for c in self.w.gh_calls()))

    def test_a_path_that_is_no_longer_changed_is_no_longer_detected(self):
        s = self.sess(implement=[{"write": {"db/a.sql": "a\n"}, "commit": "feat: x"},
                                 {"write": {"src/other.py": "y\n"}, "commit": "fix: y"}])
        res = S.FakeResults({"review": [lambda: S.W.check_failed(), S.W.done]})
        real = s.run_session

        def run_session(inp, *a, **kw):
            if inp.step == "implement" and inp.attempt == 2:
                self.w.wt_git("rm", "-q", "db/a.sql")
            return real(inp, *a, **kw)

        s.run_session = run_session
        self.ok(self.run3(self.leader(), session=s, results=res))
        self.assertEqual(self.state()["irreversible"]["detected"], [])


def disclosure_items(case):
    """The items of implement attempt 1's disclosure report (driver._record_disclosure)."""
    with open(case.w.paths().attempt_file("implement", 1, store.DISCLOSURE_FILE), encoding="utf-8") as f:
        return [(i["kind"], i["path"]) for i in json.load(f)["items"]]


TEST_FILE_RULES = [S.TEST_CODE, S.SAFETY_NET, rule("human-executed", "gas/**"), rule("hard-to-revert", "db/**"),
                   rule("external-side-effect", "deploy/**", level="notify"),
                   rule("human-executed", "ops/*.test.ts")]


class TestFiles(S.Stage3):
    """1.3.0 C2 (jli #278: `infra/gas/src/**` human-executed caught template-manifest-parity.test.ts → notify, the
    guild:irreversible label, the leader kept it as a read-only test): with features.test-files-not-irreversible (on
    by default) a test file a hard-to-revert / human-executed rule covers is not detected — logged as
    irreversible-exempt once; external-side-effect and a rule naming the test keep it."""

    cfg = S.config(path_rules=TEST_FILE_RULES)

    def exempt(self):
        return sorted((l["data"]["category"], l["data"]["path"], tuple(l["data"]["globs"]), l["data"]["why"])
                      for l in self.log("irreversible-exempt"))

    def test_jli_278_a_test_file_alone_gets_no_label(self):
        s = self.sess(implement=[{"write": {"gas/template-manifest-parity.test.ts": "it('reads', () => {})\n"},
                                  "commit": "test: parity"}])
        self.ok(self.run3(self.leader(), session=s))
        self.assertEqual((self.state().get("irreversible") or {}).get("detected", []), [])
        self.assertEqual(self.gh.names().count("add_label"), 0)
        self.assertEqual(self.log("irreversible-detected"), [])
        self.assertEqual(self.exempt(), [("human-executed", "gas/template-manifest-parity.test.ts", ("gas/**",),
                                          "test-file")])           # once, though every later step looked again
        line = self.log("irreversible-exempt")[0]
        self.assertEqual((line["step"], line["attempt"]), ("implement", 1))
        self.assertEqual(disclosure_items(self), [])                 # 1.3.0 C2: no undeclared irreversible item

    def test_by_category_and_rule(self):
        s = self.sess(implement=[{"write": {"gas/a.test.ts": "t\n", "gas/main.ts": "m\n", "db/m_test.py": "t\n",
                                            "deploy/smoke.test.ts": "t\n", "ops/run.test.ts": "t\n"},
                                  "commit": "feat: x"}])
        self.ok(self.run3(self.leader(), session=s))
        got = {(d["category"], d["path"]) for d in self.state()["irreversible"]["detected"]}
        self.assertEqual(got, {("human-executed", "gas/main.ts"),                   # not a test
                               ("external-side-effect", "deploy/smoke.test.ts"),    # the category keeps tests
                               ("human-executed", "ops/run.test.ts")})             # the rule names the test
        self.assertEqual(self.exempt(), [("hard-to-revert", "db/m_test.py", ("db/**",), "test-file"),
                                         ("human-executed", "gas/a.test.ts", ("gas/**",), "test-file")])
        self.assertEqual(self.gh.names().count("add_label"), 1)                     # gas/main.ts is notify


class TestFilesSwitchedOff(S.Stage3):
    """features.test-files-not-irreversible false: every covered path is detected as before."""

    cfg = S.config(path_rules=TEST_FILE_RULES, features={"test-files-not-irreversible": False})

    def test_detected_as_before(self):
        s = self.sess(implement=[{"write": {"gas/template-manifest-parity.test.ts": "t\n"}, "commit": "test: x"}])
        self.ok(self.run3(self.leader(), session=s))
        self.assertEqual([(d["category"], d["path"], d["level"]) for d in self.state()["irreversible"]["detected"]],
                         [("human-executed", "gas/template-manifest-parity.test.ts", "notify")])
        self.assertEqual(self.gh.names().count("add_label"), 1)
        self.assertEqual(self.log("irreversible-exempt"), [])
        self.assertEqual(disclosure_items(self), [("irreversible", "gas/template-manifest-parity.test.ts")])


class HumanDecision(S.Stage3):
    cfg = S.config(path_rules=[S.TEST_CODE, S.SAFETY_NET, rule("external-side-effect", "deploy/*")])

    def impl(self, *names):
        return [{"write": {f"deploy/{n}": "x\n" for n in names[:i + 1]}, "commit": f"feat: {i}"}
                for i in range(len(names))]

    def test_ti2_ti6_approve_once_per_path_and_no_leader(self):
        res = S.FakeResults({"review": [lambda: S.W.check_failed(), S.W.done]})
        ld = self.leader()
        s = self.sess(implement=self.impl("a.yml", "b.yml"))
        self.assertEqual(self.run3(ld, session=s, results=res), driver.EXIT_NEEDS_HUMAN)
        st = self.state()
        self.assertEqual((st["stop"]["status"], st["stop"]["reason"], st["stop"]["step"], st["stop"]["attempt"]),
                         ("needs_human", "irreversible-change", "implement", 1))
        self.assertEqual(st["stop"]["allowed_answers"], ["continue", "rerun"])
        self.assertIn("deploy/a.yml", st["stop"]["note"])
        self.assertEqual(S.steps_of(st)["implement"], "done")
        self.assertEqual(S.steps_of(st)["test"], "pending")                     # nothing ran after it
        self.assertEqual([c["situation"] for c in ld.calls], ["plan-gate"])
        # no other answer fits, and no leader answer can lift it
        for bad in ("approve", "escalate", "replan"):
            with self.assertRaises(lifecycle.AnswerRefused):
                lifecycle.validate_answer(st, bad, stage=3)
        with self.assertRaises(lifecycle.AnswerRefused):
            lifecycle.validate_answer(st, "continue", stage=3, who="leader", procedure=object())
        # approved → goes on; the review sends the developer back, who adds a second path → asked again
        self.assertEqual(self.run3(ld, answer={"answer": "continue"}), driver.EXIT_NEEDS_HUMAN)
        st = self.state()
        self.assertEqual((st["stop"]["reason"], asked(st)),
                         ("irreversible-change", [("external-side-effect", "deploy/a.yml")]))
        self.assertIn("deploy/b.yml", st["stop"]["note"])
        self.assertNotIn("deploy/a.yml", st["stop"]["note"])
        self.ok(self.run3(ld, answer={"answer": "continue"}))
        st = self.state()
        self.assertEqual(asked(st), [("external-side-effect", "deploy/a.yml"), ("external-side-effect", "deploy/b.yml")])
        self.assertTrue(all(a["who"] == "human" for a in st["irreversible"]["approved"]))
        self.assertEqual(self.sstep("implement")["latest_attempt"], 2)          # continue reran nothing
        self.assertEqual({c["situation"] for c in ld.calls}, {"plan-gate", "done-gate"})

    def test_rerun_asks_again_only_while_the_change_is_there(self):
        s = self.sess(implement=[{"write": {"deploy/a.yml": "x\n"}, "commit": "feat: a"},
                                 {"write": {"src/app.py": "x = 2\n"}, "commit": "feat: without"}])
        real = s.run_session

        def run_session(inp, *a, **kw):
            if inp.step == "implement" and inp.attempt == 2:
                self.w.wt_git("rm", "-q", "deploy/a.yml")
            return real(inp, *a, **kw)

        s.run_session = run_session
        ld = self.leader()
        self.assertEqual(self.run3(ld, session=s), driver.EXIT_NEEDS_HUMAN)
        self.assertEqual(self.run3(ld, answer={"answer": "rerun", "step": "review"}), driver.EXIT_REFUSED)
        self.ok(self.run3(ld, answer={"answer": "rerun", "step": "implement", "note": "no deploy files"}))
        self.assertEqual(self.state()["irreversible"], {"detected": [], "approved": []})
        self.assertIn("no deploy files", self.in_file("implement", 2, "leader-decision.md"))


class Codes(S.Stage3):
    cfg = S.config(irreversible_levels={"hard-to-revert": "proceed"})

    def test_ti3_a_code_of_the_analysis_stops_before_the_plan_gate(self):
        ld = self.leader()
        s = self.sess(analyze=[{"write": {f"{S.SPECS}/analysis.md": S.analysis()}, "structured": S.result(
            irreversible=[code("deploy-or-release"), code("breaking-api")])}])
        self.assertEqual(self.run3(ld, session=s), driver.EXIT_NEEDS_HUMAN)
        st = self.state()
        self.assertEqual((st["stop"]["reason"], st["stop"]["step"]), ("irreversible-change", "analyze"))
        self.assertEqual(ld.calls, [])
        self.assertEqual([(d["code"], d["level"], d["lowered"]) for d in st["irreversible"]["detected"]],
                         [("deploy-or-release", "human-decision", False), ("breaking-api", "proceed", True)])
        self.assertEqual(self.gh.names().count("add_label"), 0)            # `proceed` is a log line only
        self.ok(self.run3(ld, answer={"answer": "continue", "note": "known"}))
        self.assertEqual(asked(self.state()), [("external-side-effect", "deploy-or-release")])


class HumanWorkAfterMerge(S.Stage3):
    """1.0.4 (word_app #2039): what a person does by hand after the merge is not asked (again)."""

    def test_a_code_the_role_marks_as_the_humans_work_after_the_merge_does_not_stop(self):
        ld = self.leader()
        item = code("shared-db-execution", where="WordAppManager 서버 (words 테이블 seq 8934)", by="human-after-merge",
                    note="서버 반영은 머지 뒤 사람이 관리 화면에서 한다")
        s = self.sess(analyze=[{"write": {f"{S.SPECS}/analysis.md": S.analysis()},
                                "structured": S.result(irreversible=[item])}])
        self.ok(self.run3(ld, session=s))
        st = self.state()
        self.assertEqual(st["irreversible"]["approved"][0]["who"], "engine")
        self.assertEqual(st["irreversible"]["approved"][0]["why"], "human-after-merge")
        self.assertEqual(st["irreversible"]["detected"][0]["by"], "human-after-merge")
        self.assertFalse([l for l in self.log("stop") if l.get("code") == "irreversible-change"])
        from gxengine import prbody
        work = prbody.human_work_lines(st)
        self.assertEqual(len(work), 1)
        self.assertIn("WordAppManager 서버", work[0])
        self.assertIn("shared-db-execution", work[0])
        self.assertTrue(any("묻지 않음" in ln for ln in prbody._irreversible_lines(st)))

    def test_2039_the_same_target_a_human_continued_is_not_asked_again(self):
        """analyze reported the server DB, the human answered continue; qa reports the same server with another
        code (#2039 asked twice). A code the branch itself does to another target is still asked."""
        ld = self.leader()
        first = code("shared-db-execution", where="WordAppManager 서버 DB (seq 8934)")
        again = code("external-api-effect", where="wordappmanager  서버 db  (예문)")
        other = code("deploy-or-release", where="deploy.sh")
        s = self.sess(analyze=[{"write": {f"{S.SPECS}/analysis.md": S.analysis()},
                                "structured": S.result(irreversible=[first])}],
                      review=[{"structured": S.result(irreversible=[again, other])}])
        self.assertEqual(self.run3(ld, session=s), driver.EXIT_NEEDS_HUMAN)
        self.assertEqual(self.state()["stop"]["step"], "analyze")
        rc = self.run3(ld, answer={"answer": "continue", "note": "server work after the merge"})
        st = self.state()
        self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN)
        self.assertEqual((st["stop"]["reason"], st["stop"]["step"]), ("irreversible-change", "review"))
        self.assertIn("deploy-or-release", st["stop"]["note"])
        self.assertNotIn("external-api-effect", st["stop"]["note"])
        why = {a["code"]: (a["who"], a.get("why")) for a in st["irreversible"]["approved"]}
        self.assertEqual(why["external-api-effect"], ("engine", "same-target"))
        self.ok(self.run3(ld, answer={"answer": "continue"}))

    def test_the_target_key(self):
        self.assertEqual(driver._target_key("WordAppManager 서버 (hskwords seq 8934)"), "wordappmanager 서버")
        self.assertEqual(driver._target_key("  "), "")


class InRepoDeletion(S.Stage3):
    """1.0.4 (word_app #1946): a `resource-deletion` that names only files this branch deleted inside the repository
    is the branch's own change (a git revert brings them back) — not asked, the pull request shows how many files.
    A deletion that may be outside the repository is asked as before."""

    extra = {f"env/kanji/{i}.svg": f"<svg>{i}</svg>\n" for i in range(3)}
    extra.update({"env/keep.txt": "keep\n"})

    def deleting(self, **actions):
        s = self.sess(**actions)
        real = s.run_session

        def run_session(inp, *a, **kw):
            if inp.step == "implement" and inp.attempt == 1:
                self.w.wt_git("rm", "-q", "env/kanji/0.svg", "env/kanji/1.svg", "env/kanji/2.svg")
            return real(inp, *a, **kw)

        s.run_session = run_session
        return s

    def impl(self, where):
        return [{"write": {"src/app.py": "x = 2\n"}, "commit": "feat: svg to json",
                 "structured": S.result(irreversible=[code("resource-deletion", where=where,
                                                           note="획순 SVG 를 지우고 JSON 으로 바꿨다")])}]

    def test_1946_files_this_branch_deleted_are_not_asked(self):
        from gxengine import prbody
        ld = self.leader()
        self.ok(self.run3(ld, session=self.deleting(implement=self.impl("`env/kanji/*.svg` (45,832개)"))))
        st = self.state()
        self.assertFalse([l for l in self.log("stop") if l.get("code") == "irreversible-change"])
        self.assertEqual([(a["who"], a["why"]) for a in st["irreversible"]["approved"]],
                         [("engine", "in-repo-deletion")])
        self.assertEqual(st["irreversible"]["detected"][0]["deleted_files"], 3)
        self.assertEqual(self.log("irreversible-detected")[0]["data"]["deleted_files"], 3)
        lines = prbody._irreversible_lines(st)
        self.assertTrue(any("저장소 안에서 지운 파일" in ln and "3개 파일" in ln and "env/kanji/*.svg" in ln
                            for ln in lines), lines)
        self.assertEqual(prbody.human_work_lines(st), [])          # the branch's change, not a person's

    def test_a_directory_names_the_deleted_files_too(self):
        self.ok(self.run3(self.leader(), session=self.deleting(implement=self.impl("env/kanji/"))))
        self.assertEqual(self.state()["irreversible"]["detected"][0]["deleted_files"], 3)

    def test_a_target_that_may_be_outside_the_repository_is_asked(self):
        for where in ("S3 버킷 env/kanji/*.svg", "s3://bucket/env/kanji", "env/kanji/*.svg, env/keep.txt",
                      "/env/kanji/0.svg", "env/other/*.svg"):
            with self.subTest(where=where):
                self.tearDown()
                self.setUp()
                rc = self.run3(self.leader(), session=self.deleting(implement=self.impl(where)))
                st = self.state()
                self.assertEqual(rc, driver.EXIT_NEEDS_HUMAN)
                self.assertEqual((st["stop"]["reason"], st["stop"]["step"]), ("irreversible-change", "implement"))

    def test_nothing_deleted_yet_is_asked(self):
        """An analysis names the deletion the Issue needs: nothing is deleted yet, so it is asked as before."""
        s = self.sess(analyze=[{"write": {f"{S.SPECS}/analysis.md": S.analysis()},
                                "structured": S.result(irreversible=[code("resource-deletion", where="env/kanji/")])}])
        self.assertEqual(self.run3(self.leader(), session=s), driver.EXIT_NEEDS_HUMAN)
        self.assertEqual(self.state()["stop"]["step"], "analyze")

    def test_an_engine_approval_does_not_cover_a_later_deletion_outside(self):
        later = code("resource-deletion", where="s3://bucket/kanji", note="버킷의 SVG 도 지운다")
        s = self.deleting(implement=self.impl("env/kanji/*.svg"), review=[{"structured": S.result(irreversible=[later])}])
        self.assertEqual(self.run3(self.leader(), session=s), driver.EXIT_NEEDS_HUMAN)
        st = self.state()
        self.assertEqual((st["stop"]["reason"], st["stop"]["step"]), ("irreversible-change", "review"))
        self.assertEqual([(d["where"], d["step"]) for d in st["irreversible"]["detected"]],
                         [("s3://bucket/kanji", "review")])
        self.assertEqual(st["irreversible"]["approved"], [])
        self.ok(self.run3(self.leader(), answer={"answer": "continue"}))
        self.assertEqual([a["who"] for a in self.state()["irreversible"]["approved"]], ["human"])


class Pure(unittest.TestCase):
    def test_there_is_no_leader_seat(self):
        self.assertNotIn("irreversible-change", codes.leader_situations(3))
        self.assertNotIn("irreversible-change", codes.leader_answer_schemas(3))


if __name__ == "__main__":
    unittest.main()
