"""1.4.3 — what a role in the sandbox cannot do, known before it stops (v143/sandbox-capability-design.md).

jli #331: review-audit was told to list every changed file in `reviewed`, the avif among them, and its Read tool
cannot open an avif — attempt 1 listed it unread, attempt 2 left it out (output-format reviewed-not-covering),
attempt 3 stopped `blocked` (a human opened the file with sips). Now:

  binary        gitops.binary_between — git's own binary verdict (numstat `-`, the review diff's "Binary files …
                differ" line): an image, a NUL byte, `.gitattributes` binary; an SVG stays text
  rule          results.review_rules(binary=) — a check that covers the diff does not require them in `reviewed`
  brief / text  driver._binary_files → brief `binary_files` → instructions.binary_section; absent = before
  person        driver._record_binary_unreviewed → state.binary_unreviewed → the pull request's checkboxes and the
                done gate's `binary_unreviewed` with its section

jli #331 (fix-discovery), #266, #276: a browser's part met halfway — runner.browser_facts gives the plan gate
`evidence.browser` and the plan-gate section a paragraph: the leader decides where that part goes. Facts only.
No paid call, no real gh.
"""

import copy
import os
import tempfile
import types
import unittest
from unittest import mock

from gxengine import codes, driver, gitops, instructions, leader, prbody, repoconfig, results as R, runner, schema
from tests import a_layout
from tests import test_leader_stage3 as L3
from tests import test_results as TRS
from tests.helpers.gitrepo import GitRepo

PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(range(256))
AVIF = b"\x00\x00\x00\x1cftypavif\x00\x00\x00\x00" + bytes(64)
SVG = '<svg xmlns="http://www.w3.org/2000/svg"><text>¥10,000</text></svg>\n'


class GitBinary(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="gx-bin-")
        self.addCleanup(t.cleanup)
        self.tmp = os.path.realpath(t.name)
        self.repo = GitRepo.create(self.tmp, files={"README.md": "init\n", "img/old.png": "placeholder\n"})
        self.base = self.repo.head()
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(self.tmp, ".gld-repo-42"), "gld/42",
                                                self.base, base_env=self.repo.env)
        self.wt = self.ctx.work_tree

    def put(self, rel, data):
        p = os.path.join(self.wt, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)

    def test_git_verdict(self):
        self.put("img/a.png", PNG)
        self.put("img/a.avif", AVIF)
        self.put("img/a.svg", SVG.encode())
        self.put("data/blob.dat", b"text\x00more")
        self.put("data/marked.txt", b"plain text\n")
        self.put(".gitattributes", b"data/marked.txt binary\n")
        self.put("src/a.ts", b"export const a = 1\n")
        os.remove(os.path.join(self.wt, "img/old.png"))
        head = self.repo.commit("work", cwd=self.wt)
        got = gitops.binary_between(self.ctx, self.base, head)
        self.assertEqual(got, ["data/blob.dat", "data/marked.txt", "img/a.avif", "img/a.png"])
        self.assertEqual(gitops.binary_between(self.ctx, head, head), [])
        diff = gitops.review_diff_text(self.ctx, head)                     # the same verdict the role reads
        for p in got:
            self.assertIn(f"Binary files /dev/null and b/{p} differ", diff)
        self.assertNotIn("Binary files /dev/null and b/img/a.svg", diff)

    def test_driver_fact(self):
        self.put("img/a.avif", AVIF)
        self.put("docs/specs/42/shot.png", PNG)
        self.put("img/a.svg", SVG.encode())
        head = self.repo.commit("work", cwd=self.wt)
        audit = types.SimpleNamespace(is_review=True)
        env = types.SimpleNamespace(stage=3, issue=42, ctx=self.ctx)
        self.assertEqual(driver._binary_files(env, audit, ["diff-review"], head), ["img/a.avif"])
        self.assertEqual(driver._binary_files(env, audit, ["test-quality"], head), [])     # no covers_diff check
        self.assertEqual(driver._binary_files(env, types.SimpleNamespace(is_review=False), ["diff-review"], head), [])
        self.assertEqual(driver._binary_files(types.SimpleNamespace(stage=2, issue=42, ctx=self.ctx), audit,
                                              ["diff-review"], head), [])
        with mock.patch.object(gitops, "binary_between", side_effect=gitops.GitError("x")):
            self.assertEqual(driver._binary_files(env, audit, ["diff-review"], head), [])   # the rule of before


    def test_1_5_1_a_binary_without_new_content_says_how_it_changed(self):
        """1.5.1 RA-D1 (word_app #2335): four golden PNGs the branch deleted were listed as "open the file and check its
        content" — a deleted file has nothing to open; nor has the old path of a move, and a move with the same bytes or
        a mode change has no new content (numstat calls all of them binary, `-`). gitops.binary_changes says which; the
        row carries it."""
        for rel, data in (("img/gone.png", PNG), ("img/moved.png", PNG + b"m"), ("img/mode.png", PNG + b"x"),
                          ("img/edited.png", PNG + b"e"), ("img/renamed_edit.png", PNG + b"r" * 400)):
            with open(os.path.join(self.repo.path, rel), "wb") as f:
                f.write(data)
        self.repo.commit("binaries on the base")
        self.repo.git("merge", "-q", "--ff-only", "main", cwd=self.wt)
        base = self.repo.head(cwd=self.wt)
        os.remove(os.path.join(self.wt, "img/gone.png"))
        os.remove(os.path.join(self.wt, "README.md"))
        self.repo.git("mv", "img/moved.png", "img/there.png", cwd=self.wt)
        self.repo.git("mv", "img/renamed_edit.png", "img/renamed_new.png", cwd=self.wt)
        self.put("img/renamed_new.png", PNG + b"r" * 399 + b"s")
        os.chmod(os.path.join(self.wt, "img/mode.png"), 0o755)
        self.put("img/edited.png", PNG + b"f")
        self.put("img/new.png", b"\x00new" * 64)          # not gone.png's bytes: git would call that a move
        head = self.repo.commit("work", cwd=self.wt)
        found = gitops.binary_between(self.ctx, base, head)
        self.assertEqual(found, ["img/edited.png", "img/gone.png", "img/mode.png", "img/moved.png", "img/new.png",
                                 "img/renamed_edit.png", "img/renamed_new.png", "img/there.png"])
        got = gitops.binary_changes(self.ctx, base, head)
        self.assertEqual(got, {"img/gone.png": {"change": "deleted"},
                               "img/moved.png": {"change": "moved", "other": "img/there.png"},
                               "img/there.png": {"change": "moved-here", "other": "img/moved.png"},
                               "img/renamed_edit.png": {"change": "moved", "other": "img/renamed_new.png"},
                               "img/mode.png": {"change": "mode", "other": "100644 → 100755"},
                               "README.md": {"change": "deleted"}},
                         "content changes (edited, new, a move with an edit's new path) are not in it")
        env = types.SimpleNamespace(state={}, paths=None, ctx=self.ctx, log=lambda *a, **k: None)
        step = types.SimpleNamespace(id="review", is_review=True)
        with mock.patch.object(driver.store, "read_brief_or_none", lambda *_a: {"binary_files": found}), \
                mock.patch.object(gitops, "merge_base", lambda *_a: base):      # the Issue's base moved on above
            driver._record_binary_unreviewed(env, step, 2, {"reviewed": []})
        rows = {r["path"]: r for r in env.state["binary_unreviewed"]}
        self.assertEqual(rows["img/gone.png"], {"path": "img/gone.png", "step": "review", "attempt": 2,
                                                "change": "deleted"})
        self.assertEqual(rows["img/moved.png"]["other"], "img/there.png")
        self.assertEqual(rows["img/edited.png"], {"path": "img/edited.png", "step": "review", "attempt": 2})
        self.assertEqual(schema.errors(env.state["binary_unreviewed"],
                                       schema.load_schema("state")["properties"]["binary_unreviewed"]), [])
        with mock.patch.object(driver.store, "read_brief_or_none", lambda *_a: {"binary_files": ["img/gone.png"]}), \
                mock.patch.object(gitops, "binary_changes", side_effect=gitops.GitError("x")):
            driver._record_binary_unreviewed(env, step, 3, {"reviewed": []})
        self.assertEqual(env.state["binary_unreviewed"], [{"path": "img/gone.png", "step": "review", "attempt": 3}],
                         "a git failure: the row of before")


class ReviewRules(unittest.TestCase):
    CHANGED = ("src/a.py", "img/a.avif", "img/a.png")

    def rules(self, reviewed, binary=()):
        result = a_layout.review_result(reviewed=list(reviewed))
        return R.review_rules(42, ["diff-review", "design-conformance"], [], result,
                              TRS._facts(self.CHANGED), binary)

    def test_binary_not_required(self):
        got = self.rules(["src/a.py"])
        self.assertEqual(got[1], codes.OutputFormatReason.REVIEWED_NOT_COVERING.value)
        self.assertEqual(got[2], ["changed file 'img/a.avif' is not in `reviewed`",
                                  "changed file 'img/a.png' is not in `reviewed`"])
        self.assertIsNone(self.rules(["src/a.py"], ["img/a.avif", "img/a.png"]))
        self.assertIsNone(self.rules(["src/a.py", "img/a.png"], ["img/a.avif", "img/a.png"]))   # opened: no error
        got = self.rules(["img/a.png"], ["img/a.avif", "img/a.png"])                            # text still required
        self.assertEqual(got[2], ["changed file 'src/a.py' is not in `reviewed`"])

    def test_no_covering_check_unchanged(self):
        result = a_layout.review_result(reviewed=["x"])
        self.assertIsNone(R.review_rules(42, ["design-conformance"], [], result, TRS._facts(self.CHANGED)))


class Instruction(unittest.TestCase):
    STEP = {"id": "review", "kind": "role", "checks": ["diff-review"]}

    def fields(self, **over):
        f = {"issue": 42, "attempt": 1, "role": "auditor", "role_class": "judge", "inputs": [], "in_dir": "/x",
             "in_files": [], "outputs": [], "checks": ["diff-review"], "rule_checks": [], "facts": {}}
        f.update(over)
        return f

    def test_section_and_line(self):
        before = instructions.build_instruction(self.STEP, self.fields(), stage=3)
        self.assertIn("(`reviewed` must cover every changed file)", before)
        self.assertNotIn(instructions.BINARY_HEADING, before)
        text = instructions.build_instruction(self.STEP, self.fields(binary_files=["img/a.avif"]), stage=3)
        self.assertIn("(`reviewed` must cover every changed file but the binary files listed below)", text)
        self.assertIn(instructions.BINARY_HEADING + "\n", text)
        self.assertIn("- `img/a.avif`", text)
        self.assertIn("never one you could not open", text)
        self.assertIn("no reason to return `blocked`", text)
        self.assertLess(text.index("### Required checks"), text.index(instructions.BINARY_HEADING))
        self.assertEqual(text.replace("\n\n" + instructions.binary_section(["img/a.avif"]), "")
                         .replace(" but the binary files listed below", ""), before)

    def test_1_5_1_the_texts_say_a_deleted_file_has_nothing_to_open(self):
        self.assertIn("A file the branch deletes has nothing to open", instructions.binary_section(["img/a.avif"]))
        self.assertIn("A file the branch deleted has nothing to open", instructions.binary_done_gate_section())

    def test_only_a_review_of_stage_3(self):
        for kw in ({"stage": 2}, {"stage": 3, "role_class": "work"}, {"stage": 3, "checks": []}):
            stage = kw.pop("stage")
            with self.subTest(**kw), self.assertRaises(ValueError):
                instructions.build_instruction(dict(self.STEP, checks=kw.get("checks", ["diff-review"])),
                                               self.fields(binary_files=["a.png"], **kw), stage=stage)
        self.assertEqual(instructions.binary_section([]), "")

    def test_brief_schema(self):
        sch = schema.load_schema("brief")
        prop = sch["properties"]["binary_files"]
        self.assertEqual(schema.errors(["img/a.avif"], prop), [])
        self.assertTrue(schema.errors([], prop))


ROWS = [{"path": "img/a.avif", "step": "review", "attempt": 3}, {"path": "img/a.webp", "step": "review", "attempt": 3}]


class Record(unittest.TestCase):
    def env(self, state, brief):
        logged = []
        env = types.SimpleNamespace(state=state, paths=None, log=lambda *a, **k: logged.append((a, k)))
        p = mock.patch.object(driver.store, "read_brief_or_none", lambda *_a: brief)
        p.start()
        self.addCleanup(p.stop)
        return env, logged

    def test_rows_of_the_latest_pass(self):
        step = types.SimpleNamespace(id="review", is_review=True)
        env, logged = self.env({}, {"binary_files": ["img/a.avif", "img/a.png", "img/a.webp"]})
        driver._record_binary_unreviewed(env, step, 3, {"reviewed": ["src/a.py", "img/a.png"]})
        self.assertEqual(env.state["binary_unreviewed"], ROWS)
        self.assertEqual(len(logged), 1)
        self.assertIn("img/a.avif, img/a.webp", logged[0][1]["note"])
        env.state["binary_unreviewed"].append({"path": "x.ttf", "step": "security-review", "attempt": 1})
        with mock.patch.object(driver.store, "read_brief_or_none", lambda *_a: {"binary_files": ["img/a.avif"]}):
            driver._record_binary_unreviewed(env, step, 4, {"reviewed": ["img/a.avif"]})
        self.assertEqual(env.state["binary_unreviewed"], [{"path": "x.ttf", "step": "security-review", "attempt": 1}])
        with mock.patch.object(driver.store, "read_brief_or_none", lambda *_a: None):
            driver._record_binary_unreviewed(env, types.SimpleNamespace(id="security-review", is_review=True), 2,
                                             {"reviewed": ["a"]})
        self.assertNotIn("binary_unreviewed", env.state)

    def test_state_schema(self):
        prop = schema.load_schema("state")["properties"]["binary_unreviewed"]
        self.assertEqual(schema.errors(ROWS, prop), [])
        self.assertTrue(schema.errors([dict(ROWS[0], attempt=0)], prop))


class PrBody(unittest.TestCase):
    def test_lines(self):
        self.assertEqual(prbody.binary_lines({}), [])
        self.assertEqual(prbody.binary_lines({"binary_unreviewed": ROWS + [dict(ROWS[0], step="other")]}), [
            "- [ ] `img/a.avif` — 역할이 열 수 없는 바이너리 파일(git 판정)입니다. 파일을 열어 내용이 의도와 맞는지 확인해 "
            "주세요 (review)",
            "- [ ] `img/a.webp` — 역할이 열 수 없는 바이너리 파일(git 판정)입니다. 파일을 열어 내용이 의도와 맞는지 확인해 "
            "주세요 (review)"])

    def test_1_5_1_a_file_without_new_content_is_no_file_to_open(self):
        rows = [dict(ROWS[0], path="goldens/a.png", change="deleted"),
                dict(ROWS[0], path="img/old.png", change="moved", other="img/new.png"),
                dict(ROWS[0], path="img/new.png", change="moved-here", other="img/old.png"),
                dict(ROWS[0], path="img/x.png", change="mode", other="100644 → 100755"), ROWS[1]]
        got = prbody.binary_lines({"binary_unreviewed": rows})
        self.assertEqual(got[:4], [
            "- [ ] `goldens/a.png` — 이 브랜치가 지운 바이너리 파일(git 판정)입니다. 열어 볼 내용은 없습니다 — 지운 것이 의도와 "
            "맞는지, 이 파일을 가리키는 참조가 남지 않았는지 확인해 주세요 (review)",
            "- [ ] `img/old.png` — 이 브랜치가 `img/new.png` 로 옮긴 바이너리 파일의 옛 경로(git 판정)입니다. 열어 볼 내용은 "
            "없습니다 — 옛 경로를 가리키는 참조가 남지 않았는지 확인해 주세요 (review)",
            "- [ ] `img/new.png` — `img/old.png` 에서 내용 그대로 옮겨 온 바이너리 파일(git 판정)입니다. 내용은 바뀌지 "
            "않았습니다 — 옮긴 위치가 의도와 맞는지 확인해 주세요 (review)",
            "- [ ] `img/x.png` — 내용은 그대로이고 파일 모드만 바뀐 바이너리 파일(git 판정, 100644 → 100755)입니다 — 모드 "
            "변경이 의도와 맞는지 확인해 주세요 (review)"])
        self.assertFalse([x for x in got[:4] if "파일을 열어" in x])
        self.assertEqual(got[4], prbody.binary_lines({"binary_unreviewed": [ROWS[1]]})[0])

    def test_section(self):
        from tests import test_outside_checks as TO
        from tests import test_prbody as TP
        proc, state, fb, res, c, qa, an, lead = TP.scenario_bug()
        s3 = {"is_private": True, "dry_run": False, "followups": None}
        before = prbody.build(proc, state, fb, res, c, qa, an, leader=lead, stage3=s3)
        state = copy.deepcopy(state)
        state["binary_unreviewed"] = copy.deepcopy(ROWS)
        body = prbody.build(proc, state, fb, res, c, qa, an, leader=lead, stage3=s3)
        self.assertIn("**엔진 밖에서 사람이 확인할 것**", body)
        self.assertIn("리뷰 역할이 열지 못한 변경 파일입니다", body)
        self.assertIn("- [ ] `img/a.avif`", body)
        self.assertNotIn("저장소 설정(`outside_checks`)", body)
        self.assertNotIn("엔진 밖에서 사람이 확인할 것", before)
        state["outside_checks"] = [dict(TO.ROW)]
        both = prbody.build(proc, state, fb, res, c, qa, an, leader=lead, stage3=s3)
        self.assertEqual(both.count("**엔진 밖에서 사람이 확인할 것**"), 1)
        self.assertLess(both.index("- [ ] AC #2"), both.index("- [ ] `img/a.avif`"))


class DoneGate(L3.Stage3Case):
    def test_input_and_section(self):
        w = L3.dg_world(self.tmp)
        req = L3.dg_request(w)
        inp, al = self.build(req)
        self.assertNotIn("binary_unreviewed", inp["done_gate"])
        text = leader._instruction(req, al, "/x", ["leader-input.json"], [], 1, 0, [])
        self.assertNotIn(instructions.BINARY_DONE_HEADING, text)
        w.state["binary_unreviewed"] = copy.deepcopy(ROWS) + [dict(ROWS[0], step="ux-review")]
        req = L3.dg_request(w)
        inp, al = self.build(req)
        self.assertEqual(inp["done_gate"]["binary_unreviewed"], ["img/a.avif", "img/a.webp"])
        text = leader._instruction(req, al, "/x", ["leader-input.json"], [], 1, 0, [])
        self.assertIn(instructions.BINARY_DONE_HEADING, text)
        self.assertLess(text.index(instructions.BINARY_DONE_HEADING), text.index("## Your answer"))


JLI = {"format": 1, "commands": {"test": {"cmd": "pnpm exec vitest run"}}}


class Browser(unittest.TestCase):
    def facts(self, raw, e2e_on=False):
        return runner.evidence_facts_at(raw, [], lambda p: None, e2e_on)

    def test_no_browser_in_a_role_session(self):
        b = self.facts(JLI)["browser"]
        self.assertEqual(b, {"engine": None, "outside_checks": [], "line": runner.SESSION_BROWSER_LINE})
        self.assertIn("rasterising an SVG", b["line"])
        self.assertIn("stops `blocked` (env)", b["line"])

    def test_engine_browser_and_outside_checks(self):
        raw = dict(JLI, commands=dict(JLI["commands"], e2e={"cmd": "pnpm e2e", "collects": ["e2e/**/*.spec.ts"]}),
                   sandbox_exceptions={"allow_local_binding": True, "browser": "playwright-chromium@1.59.1"},
                   outside_checks=[{"name": "browser-assets", "what": "images a browser makes", "cmd": "node x.js"}])
        b = self.facts(raw, True)["browser"]
        self.assertEqual(b["engine"], "e2e")
        self.assertEqual(b["outside_checks"], [{"name": "browser-assets", "what": "images a browser makes"}])
        self.assertIn("a check written as an e2e test inside e2e/**/*.spec.ts runs there", b["line"])
        self.assertIn("Registered checks a person runs: `browser-assets`.", b["line"])
        raw.pop("sandbox_exceptions")
        self.assertIsNone(self.facts(raw, True)["browser"]["engine"])

    def test_plan_gate_paragraph(self):
        text = instructions.evidence_section()
        self.assertTrue(text.endswith(instructions.BROWSER_PLAN_PARAGRAPH))
        for words in ("`evidence.browser`", "decide at this gate", "manual test checklist",
                      "This adds no answer and no question for a human"):
            self.assertIn(words, text)
        self.assertIs(leader.evidence_section, instructions.evidence_section)

    def test_leader_input_schema(self):
        sch = schema.load_schema("leader-input")
        ev = sch["properties"]["plan_gate"]["anyOf"][1]["properties"]["evidence"]
        f = self.facts(JLI)
        self.assertEqual(schema.errors(f, ev), [])
        old = {k: v for k, v in f.items() if k != "browser"}                  # a record of before still fits
        self.assertEqual(schema.errors(old, ev), [])


if __name__ == "__main__":
    unittest.main()
