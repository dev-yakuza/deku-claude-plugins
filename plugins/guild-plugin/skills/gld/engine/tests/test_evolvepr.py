"""1.2.0 E5 evolvepr: `engine.py evolve worktree | commit | pr` — evolve's changes reach the repository only as a PR,
through the repository's own hooks (design/guild/24-redesign/v120/plan-e-3.md §1.2 E5).

A real temporary repository with a local bare remote and real git hooks (a pre-commit and a pre-push that leave a
mark, or refuse); the fake `gh` (tests/fakes/bin) answers the PR calls. Nothing reaches GitHub, no LLM is called.
"""

import io
import json
import os
import re
import shutil
import tempfile
import unittest

from gxengine import basecheck, cli, evolvepr, evolvesig, paths as pathsmod, store
from tests.helpers import fakes
from tests.helpers.gitrepo import GitRepo

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_ROOT = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))
REPO = "acme/app"
N = 3
AGENT = ".claude/agents/dev.md"
TEST_FILE = "test/keys_guard_test.dart"
OLD_TEST = "test/old_test.dart"
SCRIPT = ".claude/guild/tools/release_notes.sh"
PROC = ".claude/guild/procedures/feature.yaml"
CONFIG = ".claude/guild/config.json"
LEDGER = ".claude/guild/evolution-log.md"
INSTEAD = "키를 ko·ja·en 세 파일에 모두 넣으세요"
STEP_INSTEAD = "ko·ja·en 릴리스 노트를 함께 바꾸세요"
BASE_FILES = {
    "README.md": "app\n",
    AGENT: "# dev\n\n- 첫 습관\n",
    OLD_TEST: "void main() {\n  test('a', () {});\n  test('b', () {});\n}\n",
    CONFIG: json.dumps({"format": 1, "commands": {"test": {"cmd": "true"}}}, indent=1) + "\n",
    PROC: "steps:\n  - id: test\n    run: test\n",
    LEDGER: "# Evolution Log\n\n## Run — evolve #2 (2026-11-11)\n\n### [applied]\n- 옛 항목\n",
}
WHY3 = {"lint": "한 파일의 소스로는 보이지 않음", "test": "사람의 판단이라 테스트가 읽을 사실이 없음",
        "run-step": "변경 자체의 성질이 아님"}
PROSE = {"id": "habit-naming", "kind": "prose", "summary": "dev 역할에 이름 습관 한 줄을 더한다",
         "evidence": ["gt:aaa"], "targets": [{"at": AGENT + ":3"}], "why_not_checkable": WHY3,
         "edits": [{"path": AGENT, "action": "edit",
                    "replace": [{"old": "- 첫 습관\n", "new": "- 첫 습관\n- 이름 습관 (evolve #3)\n"}]}]}
TEST = {"id": "guard-keys", "kind": "test", "summary": "세 언어 키 parity 가드 테스트",
        "evidence": ["gt:bbb", "review-item:12:review:7"],
        "check": {"files": [{"path": TEST_FILE, "action": "add",
                             "content": "void main() { test('keys', () { expect(1, 1, reason: '%s'); }); }\n" % INSTEAD}],
                  "command": "flutter test " + TEST_FILE,
                  "message": {"why": "한 언어만 키를 더한 일이 세 번", "instead": INSTEAD}}}
STEP = {"id": "release-notes", "kind": "run-step", "summary": "릴리스 노트 세 파일 동시 변경 검사",
        "evidence": ["gt:ccc"],
        "check": {"name": "release-notes",
                  "files": [{"path": SCRIPT, "action": "add", "content": "#!/bin/sh\necho '%s'\n" % STEP_INSTEAD},
                            {"path": CONFIG, "action": "edit", "replace": [
                                {"old": ' "commands": {\n',
                                 "new": ' "commands": {\n  "release-notes": {\n   "cmd": "sh %s"\n  },\n' % SCRIPT}]},
                            {"path": PROC, "action": "edit", "append": "  - id: release-notes\n    run: release-notes\n"}],
                  "command": "sh " + SCRIPT,
                  "procedures": [{"file": PROC, "id": "release-notes", "run": "release-notes", "after": "test"}],
                  "message": {"why": "한 언어만 바뀐 릴리스 노트", "instead": STEP_INSTEAD}}}
SIGNALS = {"format": 1, "signals": [
    {"id": "gt:aaa", "links": ["https://github.com/acme/app/issues/5"]},
    {"id": "gt:bbb", "links": ["https://github.com/acme/app/pull/9"]},
    {"id": "gt:ccc", "links": []},
    {"id": "review-item:12:review:7", "links": ["https://github.com/acme/app/pull/12#pullrequestreview-7"]}],
    "processed": [{"id": "gt:old"}]}
HOOK = "#!/bin/sh\necho \"$0\" >> '%s'\n%s\n"


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gx-evpr-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = GitRepo.create(self.tmp, files=BASE_FILES)
        self.base = self.repo.head()
        self.home = os.path.join(self.tmp, "home")
        self.marks = os.path.join(self.tmp, "hook-marks")
        self.gh_log = os.path.join(self.tmp, "gh-log")
        self.env = dict(self.repo.env, GLD_ENGINE_HOME=self.home)
        self.hooks = os.path.join(self.tmp, "hooks")
        os.makedirs(self.hooks)
        self.hook("pre-commit")
        self.hook("pre-push")
        self.repo.git("config", "--local", "core.hooksPath", self.hooks)
        self.rd = evolvepr.run_dir(self.home, REPO, N)

    def hook(self, name, then="exit 0"):
        path = os.path.join(self.hooks, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(HOOK % (self.marks, then))
        os.chmod(path, 0o755)

    def ran(self):
        try:
            with open(self.marks, encoding="utf-8") as f:
                return [os.path.basename(l.strip()) for l in f if l.strip()]
        except FileNotFoundError:
            return []

    def run_folder(self, proposals, follow_ups=""):
        os.makedirs(self.rd, exist_ok=True)
        for name, obj in (("proposals.json", proposals), ("signals.json", SIGNALS)):
            with open(os.path.join(self.rd, name), "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False)
        with open(os.path.join(self.rd, "follow-ups.md"), "w", encoding="utf-8") as f:
            f.write(follow_ups)
        rows = evolvesig.check_proposals(proposals, {s["id"] for s in SIGNALS["signals"]})
        self.assertEqual([r for r in rows if r["problems"]], [])

    def worktree(self):
        return evolvepr.make_worktree(REPO, self.repo.path, N, "main", self.home, self.env)["worktree"]

    def apply(self, wt, prose=True, test=True, step=False, ledger=True):
        if prose:
            self.repo.write(AGENT, BASE_FILES[AGENT] + "- 이름 습관 (evolve #3)\n", cwd=wt)
        if test:
            self.repo.write(TEST_FILE, TEST["check"]["files"][0]["content"], cwd=wt)
        if step:
            self.repo.write(SCRIPT, STEP["check"]["files"][0]["content"], cwd=wt)
            cfg = json.loads(BASE_FILES[CONFIG])
            cfg["commands"]["release-notes"] = {"cmd": "sh " + SCRIPT}
            self.repo.write(CONFIG, json.dumps(cfg, indent=1) + "\n", cwd=wt)
            self.repo.write(PROC, BASE_FILES[PROC] + "  - id: release-notes\n    run: release-notes\n", cwd=wt)
        if ledger:
            self.repo.write(LEDGER, BASE_FILES[LEDGER] + "\n## Run — evolve #3 (2026-12-04)\n\n- base: %s · "
                            "branch: gld/evolve-3\n\n### [applied]\n- [applied] 이름 습관 — dev\n" % self.base, cwd=wt)

    def cli(self, *argv, env=None):
        out = io.StringIO()
        rc = cli.main(["evolve", *argv], environ=env or self.env, out=out)
        return rc, out.getvalue()

    def gh_env(self, rules=None):
        path = os.path.join(self.tmp, "gh-rules.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"rules": rules if rules is not None else [
                {"args": ["api", "repos/acme/app/pulls?head=acme%3Agld%2Fevolve-3&state=all"], "json": []},
                {"args": ["api", "-X", "POST", "repos/acme/app/pulls", "--input", "-"],
                 "json": {"number": 90, "html_url": "https://github.com/acme/app/pull/90"}}]}, f)
        env = fakes.fake_env(base=self.env, gh_fixtures=path, gh_log=self.gh_log)
        fakes.assert_fakes_first(env)
        return env


class Worktree(Base):
    def test_a_fresh_worktree_from_the_remote_base_and_the_checkout_is_untouched(self):
        before = (self.repo.head(), self.repo.git("rev-parse", "--abbrev-ref", "HEAD"), self.repo.status())
        rc, out = self.cli("worktree", "--repo", REPO, "--repo-dir", self.repo.path, "--run", str(N), "--base", "main",
                           "--json")
        self.assertEqual(rc, 0, out)
        res = json.loads(out)
        self.assertEqual(res["worktree"], os.path.join(self.rd, "repo"))
        self.assertEqual((res["branch"], res["base_sha"], res["resumed"]), ("gld/evolve-3", self.base, False))
        self.assertEqual(self.repo.git("rev-parse", "HEAD", cwd=res["worktree"]), self.base)
        self.assertEqual((self.repo.head(), self.repo.git("rev-parse", "--abbrev-ref", "HEAD"), self.repo.status()),
                         before)
        meta = read_json(os.path.join(self.rd, "worktree.json"))
        self.assertEqual((meta["remote_url"], meta["main_checkout"]), (self.repo.remote, self.repo.path))
        again = evolvepr.make_worktree(REPO, self.repo.path, N, "main", self.home, self.env)
        self.assertTrue(again["resumed"])
        with self.assertRaises(evolvepr.EvolvePrError):
            evolvepr.make_worktree(REPO, self.repo.path, N, "develop", self.home, self.env)

    def test_the_base_is_the_remote_tracking_ref_not_the_local_branch(self):
        self.repo.write("local.txt", "not pushed\n")
        self.repo.commit("local only")
        self.assertEqual(self.repo.git("rev-parse", "HEAD", cwd=self.worktree()), self.base)

    def test_a_taken_number_is_refused(self):
        led = BASE_FILES[LEDGER] + "\n## Run — evolve #3 (2026-12-01)\n"
        self.repo.write(LEDGER, led)
        self.repo.commit("evolve 3 merged")
        self.repo.push("main")
        with self.assertRaisesRegex(evolvepr.EvolvePrError, "ledger"):
            evolvepr.make_worktree(REPO, self.repo.path, 3, "main", self.home, self.env)
        self.repo.diverge_remote("gld/evolve-4", "x.txt", "x")
        with self.assertRaisesRegex(evolvepr.EvolvePrError, "remote has gld/evolve-4"):
            evolvepr.make_worktree(REPO, self.repo.path, 4, "main", self.home, self.env)
        self.repo.git("branch", "gld/evolve-5")
        with self.assertRaisesRegex(evolvepr.EvolvePrError, "refs/heads/gld/evolve-5"):
            evolvepr.make_worktree(REPO, self.repo.path, 5, "main", self.home, self.env)
        self.assertEqual(evolvepr.make_worktree(REPO, self.repo.path, 6, "main", self.home, self.env)["branch"],
                         "gld/evolve-6")

    def test_no_remote_tracking_ref_is_refused(self):
        rc, out = self.cli("worktree", "--repo", REPO, "--repo-dir", self.repo.path, "--run", "3", "--base", "dev")
        self.assertEqual(rc, 4)
        self.assertIn("refs/remotes/origin/dev", out)


ENV_DART, DATA_DB, LOOSE = "lib/env/env.dart", "assets/data.db", "notes/todo.txt"


class Prepare(Base):
    """1.2.0 E5b: the worktree gets the repository's worktree_prepare files — only where git ignores the path."""

    def base_with(self, prepare):
        cfg = json.loads(BASE_FILES[CONFIG])
        if prepare is not None:
            cfg["worktree_prepare"] = prepare
        self.repo.write(CONFIG, json.dumps(cfg, indent=1) + "\n")
        self.repo.write(".gitignore", ENV_DART + "\n" + DATA_DB + "\n")
        self.repo.commit("settings")
        self.repo.push("main")
        # the main checkout's own files, git keeps them out (two ignored, one merely untracked) + an unpushed edit
        self.repo.write(ENV_DART, "const env = 'local';\n")
        self.repo.write(DATA_DB, "sqlite bytes\n")
        self.repo.write(LOOSE, "not ignored\n")
        self.repo.write("README.md", "edited in the checkout, not committed\n")
        return self.repo.status()

    def read(self, wt, rel):
        with open(os.path.join(wt, rel), encoding="utf-8") as f:
            return f.read()

    def test_ignored_prepare_files_are_copied_tracked_and_unignored_ones_are_not(self):
        before = self.base_with([{"copy": ENV_DART}, {"copy": "assets/**"}, {"copy": "notes/*.txt"},
                                 {"copy": "README.md"}])
        rc, out = self.cli("worktree", "--repo", REPO, "--repo-dir", self.repo.path, "--run", str(N), "--base", "main")
        self.assertEqual(rc, 0, out)
        self.assertIn("prepared: " + DATA_DB + ", " + ENV_DART, out)
        wt = os.path.join(self.rd, "repo")
        self.assertEqual((self.read(wt, ENV_DART), self.read(wt, DATA_DB)), ("const env = 'local';\n", "sqlite bytes\n"))
        self.assertFalse(os.path.lexists(os.path.join(wt, LOOSE)))          # untracked, not ignored → never written
        self.assertEqual(self.read(wt, "README.md"), BASE_FILES["README.md"])  # tracked → the base's bytes
        self.assertEqual(self.repo.status(cwd=wt), [])
        self.assertEqual(self.repo.status(), before)                          # the checkout: only read
        meta = read_json(os.path.join(self.rd, "worktree.json"))
        self.assertEqual((meta["prepared"], meta.get("prepare_problem")), ([DATA_DB, ENV_DART], None))
        self.run_folder([PROSE])
        self.apply(wt, test=False)
        res = evolvepr.commit(REPO, N, self.home, self.env)
        self.assertTrue(res["ok"], res)
        self.assertEqual(self.repo.git("show", "--name-only", "--format=", "HEAD", cwd=wt).split(),
                         [AGENT, LEDGER])

    def test_a_glob_the_checkout_has_no_file_for_is_named(self):
        """1.2.0 DC4 (v120-ev2 D1, of a kind): never a silent 0 copies — the worktree stands, the problem is named."""
        self.base_with([{"copy": ENV_DART}, {"copy": "gen/**"}])
        rc, out = self.cli("worktree", "--repo", REPO, "--repo-dir", self.repo.path, "--run", str(N), "--base", "main")
        self.assertEqual(rc, 0, out)
        self.assertIn("prepared: " + ENV_DART, out)
        note = (f"worktree_prepare: 1 of 2 glob(s) found no file from {self.repo.path} — no file for gen/** "
                "(generated files git ignores: create them in that checkout)")
        self.assertIn("prepare problem: " + note, out)
        meta = read_json(os.path.join(self.rd, "worktree.json"))
        self.assertEqual((meta["prepared"], meta["prepare_problem"]), ([ENV_DART], note))

    def test_no_worktree_prepare_copies_nothing(self):
        self.base_with(None)
        res = evolvepr.make_worktree(REPO, self.repo.path, N, "main", self.home, self.env)
        self.assertEqual(res["prepared"], [])
        for rel in (ENV_DART, DATA_DB, LOOSE):
            self.assertFalse(os.path.lexists(os.path.join(res["worktree"], rel)), rel)
        self.assertEqual(self.repo.status(cwd=res["worktree"]), [])

    def test_refused_settings_are_named_and_the_worktree_stands(self):
        self.repo.write(CONFIG, "{not json\n")
        self.repo.commit("broken settings")
        self.repo.push("main")
        res = evolvepr.make_worktree(REPO, self.repo.path, N, "main", self.home, self.env)
        self.assertEqual(res["prepared"], [])
        self.assertIn("refused, nothing copied", res["prepare_problem"])
        self.assertTrue(os.path.isdir(res["worktree"]))


class Commit(Base):
    def test_one_commit_through_the_repository_hook(self):
        self.run_folder([PROSE, TEST, dict(STEP, id="later-step")])
        wt = self.worktree()
        self.apply(wt)
        rc, out = self.cli("commit", "--repo", REPO, "--run", str(N), "--dry-run")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.ran(), [])
        self.assertEqual(self.repo.git("rev-parse", "HEAD", cwd=wt), self.base)
        rc, out = self.cli("commit", "--repo", REPO, "--run", str(N), "--json")
        self.assertEqual(rc, 0, out)
        res = json.loads(out)
        self.assertEqual(res["subject"], "chore: evolve #3 — 2 changes applied")
        self.assertEqual((res["applied"], res["not_applied"], res["base_check"]),
                         (["habit-naming", "guard-keys"], ["later-step"], []))
        self.assertEqual(self.ran(), ["pre-commit"])
        self.assertEqual(self.repo.git("rev-parse", "HEAD^", cwd=wt), self.base)
        self.assertEqual(self.repo.git("log", "-1", "--format=%s", cwd=wt), res["subject"])
        self.assertEqual(self.repo.status(cwd=wt), [])
        # a second call amends the one commit — the hook runs again
        self.repo.write(AGENT, BASE_FILES[AGENT] + "- 이름 습관 (evolve #3, 고침)\n", cwd=wt)
        res2 = evolvepr.commit(REPO, N, self.home, self.env)
        self.assertTrue(res2["ok"] and res2["amend"])
        self.assertEqual(self.repo.git("rev-parse", "HEAD^", cwd=wt), self.base)
        self.assertEqual(self.ran(), ["pre-commit", "pre-commit"])

    def test_a_refusing_hook_leaves_nothing_committed(self):
        self.hook("pre-commit", "echo 'flutter analyze: 2 issues' ; exit 1")
        self.run_folder([PROSE])
        wt = self.worktree()
        self.apply(wt, test=False)
        rc, out = self.cli("commit", "--repo", REPO, "--run", str(N))
        self.assertEqual(rc, 1)
        self.assertIn("hook refused", out)
        self.assertIn("flutter analyze: 2 issues", out)
        self.assertEqual(self.repo.git("rev-parse", "HEAD", cwd=wt), self.base)

    def test_the_diff_is_checked_before_anything_is_committed(self):
        edit = dict(TEST, id="edit-old", check=dict(TEST["check"], files=[
            {"path": OLD_TEST, "action": "edit", "content": "  test('c', () { expect(1, 1, reason: '%s'); });\n"
                                                             % INSTEAD,
             "replace": [{"old": "  test('b', () {});\n", "new": "  test('b', () {});\n  test('c', () { expect(1, 1, "
                                                              "reason: '%s'); });\n" % INSTEAD}]}]))
        self.run_folder([PROSE, TEST, edit])
        wt = self.worktree()
        self.apply(wt)
        self.repo.write("lib/stray.dart", "x\n", cwd=wt)
        # the proposal said it only adds a line; the real diff also takes test 'b' out
        self.repo.write(OLD_TEST, "void main() {\n  test('a', () {});\n  test('c', () { expect(1, 1, reason: "
                                  "'%s'); });\n}\n" % INSTEAD, cwd=wt)
        self.repo.write(TEST_FILE, TEST["check"]["files"][0]["content"] + "void x() { test.skip('c', () {}); }\n",
                        cwd=wt)
        self.repo.git("rm", "-q", "--cached", "README.md", cwd=wt)
        os.remove(os.path.join(wt, "README.md"))
        res = evolvepr.commit(REPO, N, self.home, self.env)
        rows = sorted((c, t.split(":")[0]) for c, t in res["problems"])
        self.assertEqual(rows, [("stray", "README.md"), ("stray", "lib/stray.dart"), ("weakens", TEST_FILE),
                                ("weakens", OLD_TEST)])
        text = " ".join(t for _, t in res["problems"])
        self.assertIn("test('b'", text)
        self.assertIn("a skipped test", text)
        self.assertFalse(res["ok"])
        self.assertEqual(self.ran(), [])
        self.assertEqual(self.repo.git("rev-parse", "HEAD", cwd=wt), self.base)

    def test_large_check_code_and_a_missing_ledger_entry(self):
        big = dict(TEST, id="big", check=dict(TEST["check"], files=[
            {"path": "test/a_test.dart", "action": "add", "content": INSTEAD},
            {"path": "test/b_test.dart", "action": "add", "content": INSTEAD}]))
        self.run_folder([big])
        wt = self.worktree()
        self.repo.write("test/a_test.dart", "// %s\n" % INSTEAD + "// x\n" * evolvepr.LARGE_FILE_LINES, cwd=wt)
        self.repo.write("test/b_test.dart", "// %s\n" % INSTEAD, cwd=wt)
        res = evolvepr.commit(REPO, N, self.home, self.env)
        codes = [c for c, _ in res["problems"]]
        self.assertEqual(sorted(set(codes)), ["large-check", "ledger"])
        self.assertEqual(codes.count("large-check"), 2)

    def test_a_proposal_check_proposal_rejects_is_never_committed(self):
        bad = dict(PROSE, why_not_checkable={"lint": "x"})
        os.makedirs(self.rd, exist_ok=True)
        with open(os.path.join(self.rd, "proposals.json"), "w", encoding="utf-8") as f:
            json.dump([bad], f)
        wt = self.worktree()
        self.apply(wt, test=False)
        res = evolvepr.commit(REPO, N, self.home, self.env)
        self.assertEqual([c for c, _ in res["problems"]], ["proposal"])

    def test_a_run_step_says_the_base_check_is_needed(self):
        self.run_folder([STEP])
        wt = self.worktree()
        self.apply(wt, prose=False, test=False, step=True)
        rc, out = self.cli("commit", "--repo", REPO, "--run", str(N))
        self.assertEqual(rc, 0, out)
        self.assertIn("base-check: needed — commands changed: release-notes", out)


CONTRIB = "problem: evolve rules 가 #1094로 를 놓침 — change: 숫자 뒤 비ASCII 허용 — evidence: rule:1 — evolve #3"
ENTRY = "## Run — evolve #3 (2026-12-04)\n\n- base: {base} · branch: gld/evolve-3\n\n### [applied]\n- [applied] 이름 습관 — dev\n"


class Apply(Base):
    """1.2.0 E5c: `evolve apply` writes the proposals into the worktree — an unattended session's Edit tool cannot
    write `.claude/` (word_app evolve #33)."""

    def read(self, wt, rel):
        with open(os.path.join(wt, rel), encoding="utf-8") as f:
            return f.read()

    def entry(self, text):
        with open(os.path.join(self.rd, "ledger-entry.md"), "w", encoding="utf-8") as f:
            f.write(text)

    def test_every_proposal_exactly_then_the_ledger_then_one_commit(self):
        later = dict(TEST, id="big-guard", check=dict(TEST["check"], files=[{"path": "test/big_guard_test.dart",
                                                                              "action": "add"}]))
        second = dict(PROSE, id="habit-second")
        second["edits"] = [{"path": AGENT, "action": "edit", "append": "- 둘째 습관 (evolve #3)\n"}]
        self.run_folder([PROSE, TEST, STEP, later, second, {"id": "eng", "kind": "engine", "summary": "s",
                                                             "evidence": ["gt:aaa"]}],
                        f"contribute: {CONTRIB}\nfollow-up: 큰 가드 — 코드가 큼 — evidence: gt:bbb\n")
        wt = self.worktree()
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N), "--dry-run")
        self.assertEqual(rc, 0, out)
        self.assertIn("dry run: would apply: habit-naming", out)
        self.assertEqual(self.repo.status(cwd=wt), [])                                     # nothing written
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N))
        self.assertEqual(rc, 0, out)
        self.assertIn("applied: release-notes — %s, %s, %s" % (CONFIG, PROC, SCRIPT), out)
        self.assertIn("not written (no content — a follow-up): big-guard", out)
        self.assertIn("contribute candidates: 1 line(s) added", out)
        self.assertEqual(self.read(wt, AGENT), BASE_FILES[AGENT] + "- 이름 습관 (evolve #3)\n- 둘째 습관 (evolve #3)\n")
        self.assertEqual(self.read(wt, TEST_FILE), TEST["check"]["files"][0]["content"])
        self.assertEqual(json.loads(self.read(wt, CONFIG))["commands"]["release-notes"], {"cmd": "sh " + SCRIPT})
        self.assertTrue(self.read(wt, PROC).endswith("  - id: release-notes\n    run: release-notes\n"))
        self.assertTrue(os.access(os.path.join(wt, SCRIPT), os.X_OK))                     # a `#!` script
        self.assertEqual(self.read(wt, evolvepr.CONTRIBUTE_FILE), evolvepr.CONTRIBUTE_HEAD + f"- {CONTRIB}\n")
        self.assertFalse(os.path.exists(os.path.join(wt, "test/big_guard_test.dart")))
        # again: each proposal is already there, nothing is written twice
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N))
        self.assertEqual(rc, 0, out)
        self.assertIn("already applied: habit-naming", out)               # two proposals wrote that file
        self.assertIn("already applied: habit-second", out)
        self.assertIn("contribute candidates: 0 line(s) added", out)
        self.assertEqual(self.read(wt, AGENT), BASE_FILES[AGENT] + "- 이름 습관 (evolve #3)\n- 둘째 습관 (evolve #3)\n")
        # the ledger: no entry file → refused; no run heading → not done; then appended once, replaced on a fix
        self.assertEqual(self.cli("apply", "--repo", REPO, "--run", str(N), "--ledger")[0], 4)
        self.entry("### [applied]\n- 제목 없음\n")
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N), "--ledger")
        self.assertEqual(rc, 1)
        self.assertIn("실행 제목", out)
        self.entry(ENTRY.format(base=self.base).replace("이름 습관", "이름 습관 초안"))
        self.assertEqual(self.cli("apply", "--repo", REPO, "--run", str(N), "--ledger")[0], 0)
        self.entry(ENTRY.format(base=self.base))
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N), "--ledger")
        self.assertEqual(rc, 0, out)
        self.assertIn("ledger: where 3 → exit 0", out)
        led = self.read(wt, LEDGER)
        self.assertEqual(led, BASE_FILES[LEDGER] + "\n" + ENTRY.format(base=self.base))
        res = evolvepr.commit(REPO, N, self.home, self.env)
        self.assertTrue(res["ok"], res)
        self.assertEqual((res["applied"], res["not_applied"]),
                         (["habit-naming", "guard-keys", "release-notes", "habit-second"], ["big-guard"]))
        self.assertEqual(res["base_check"], ["release-notes"])

    def test_an_old_not_found_exactly_once_leaves_that_proposal_unwritten(self):
        two = dict(PROSE, id="two-edits", targets=[{"at": AGENT + ":3"}, {"at": "CLAUDE.md:1"}],
                   edits=[PROSE["edits"][0], {"path": "CLAUDE.md", "action": "edit",
                                              "replace": [{"old": "없는 문장", "new": "x"}]}])
        dup = dict(PROSE, id="dup", targets=[{"at": "README.md:1"}],
                   edits=[{"path": "README.md", "action": "edit", "replace": [{"old": "app", "new": "q"}]}])
        self.run_folder([two, dup, TEST])
        wt = self.worktree()
        self.repo.write("CLAUDE.md", "규칙\n", cwd=wt)
        self.repo.write("README.md", "app app\n", cwd=wt)
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N), "--json")
        self.assertEqual(rc, 1)
        res = json.loads(out)
        states = {r["id"]: (r["state"], r["problem"]) for r in res["rows"]}
        self.assertEqual(states["guard-keys"], ("applied", None))
        self.assertIn("CLAUDE.md: replace 1 의 old 가 0번", states["two-edits"][1])
        self.assertIn("README.md: replace 1 의 old 가 2번", states["dup"][1])
        self.assertEqual(self.read(wt, AGENT), BASE_FILES[AGENT])                          # its first file too
        self.assertEqual(self.read(wt, "README.md"), "app app\n")

    def test_a_link_out_of_the_worktree_and_a_refused_proposal_file(self):
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        with open(os.path.join(outside, "x.md"), "w", encoding="utf-8") as f:
            f.write("- 규칙\n")
        doc = dict(PROSE, id="doc", targets=[{"at": "docs/x.md:1"}],
                   edits=[{"path": "docs/x.md", "action": "edit", "replace": [{"old": "- 규칙\n", "new": ""}]}])
        self.run_folder([doc])
        wt = self.worktree()
        os.symlink(outside, os.path.join(wt, "docs"))
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N))
        self.assertEqual(rc, 1)
        self.assertIn("not written: doc", out)
        with open(os.path.join(outside, "x.md"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "- 규칙\n")
        bad = dict(PROSE, edits=[dict(PROSE["edits"][0], path=".claude/settings.json")],
                   targets=[{"at": ".claude/settings.json:1"}])
        with open(os.path.join(self.rd, "proposals.json"), "w", encoding="utf-8") as f:
            json.dump([bad], f)
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N))
        self.assertEqual(rc, 1)
        self.assertIn("check-proposal 거부", out)
        self.assertFalse(os.path.exists(os.path.join(wt, ".claude/settings.json")))


WORD_APP_TITLE = (r"(feat|fix|style|refactor|test|chore|docs|ci|deps|dependencies|bump): "
                  r"(?!.*\(#\d+(?:[\s,]+#\d+)*\)\s*$).+$")


class Title(Base):
    """1.2.0 E5c: the run's subject (= its PR title) follows the repository's pr_title rule — word_app's validate_pr
    refused `chore(guild): evolve ＃33 — …` on PR #2178 (no scope allowed)."""

    def test_no_scope_and_the_first_word_the_rule_takes(self):
        self.assertEqual(evolvepr.subject(33, 6), ("chore: evolve #33 — 6 changes applied", None))
        rule = {"pattern": WORD_APP_TITLE, "prefix": {"bug": "fix"}}
        self.assertEqual(evolvepr.subject(33, 6, rule), ("chore: evolve #33 — 6 changes applied", None))
        narrow = {"pattern": r"^(feat|fix|docs): ", "prefix": {"feature": "feat"}}
        self.assertEqual(evolvepr.subject(4, 1, narrow)[0], "docs: evolve #4 — 1 changes applied")
        only = {"pattern": r"^(feat|fix): ", "prefix": {"bug": "fix", "feature": "feat"}}
        self.assertEqual(evolvepr.subject(4, 1, only)[0], "fix: evolve #4 — 1 changes applied")
        t, warning = evolvepr.subject(4, 1, {"pattern": r"^release: "})
        self.assertEqual(t, "chore: evolve #4 — 1 changes applied")
        self.assertIn("does not match", warning)

    def test_the_base_settings_rule_names_the_commit_and_its_check_reads_either_shape(self):
        cfg = json.loads(BASE_FILES[CONFIG])
        cfg["pr_title"] = {"pattern": r"^(feat|docs): ", "prefix": {"feature": "feat"}}
        self.repo.write(CONFIG, json.dumps(cfg, indent=1) + "\n")
        self.repo.commit("title rule")
        self.repo.push("main")
        self.run_folder([PROSE])
        wt = self.worktree()
        self.apply(wt, test=False)
        res = evolvepr.commit(REPO, N, self.home, self.env)
        self.assertEqual((res["ok"], res["subject"], res["title_warning"]),
                         (True, "docs: evolve #3 — 1 changes applied", None))
        for subject, ok in (("chore(guild): evolve #3 — 1 changes applied", True),     # before 1.2.0 E5c
                            ("chore: evolve #3 — x", True), ("chore: evolve #33 — x", False),
                            ('Revert "chore: evolve #3 — x"', False)):
            with self.subTest(subject=subject):
                self.assertEqual(bool(re.match(evolvepr.SUBJECT_RE.format(n=3), subject)), ok)


class PullRequest(Base):
    def committed(self, proposals, follow_ups="", **apply):
        self.run_folder(proposals, follow_ups)
        wt = self.worktree()
        self.apply(wt, **apply)
        res = evolvepr.commit(REPO, N, self.home, self.env)
        self.assertTrue(res["ok"], res)
        return wt, res["sha"]

    def test_dry_run_prints_the_pr_and_pushes_nothing(self):
        self.committed([PROSE, TEST], "follow-up: 골든 실행 방식 통일 — 세 곳이 다름 — evidence: gt:aaa\n"
                                      "decide: tester 역할 은퇴 — 3회 소집 0\n")
        env = self.gh_env(rules=[])
        rc, out = self.cli("pr", "--repo", REPO, "--run", str(N), "--dry-run", env=env)
        self.assertEqual(rc, 0, out)
        self.assertIn("dry run: would push", out)
        self.assertIn("| `guard-keys` | 테스트 |", out)
        self.assertIn("[gt:aaa](https://github.com/acme/app/issues/5)", out)
        self.assertIn("골든 실행 방식 통일", out)
        self.assertIn("tester 역할 은퇴", out)
        self.assertIsNone(self.repo.remote_head("gld/evolve-3"))
        self.assertEqual(fakes.gh_calls(self.gh_log), [])
        self.assertEqual(self.ran(), ["pre-commit"])

    def test_push_through_the_hook_open_the_pr_and_mark_the_signals(self):
        wt, sha = self.committed([PROSE, TEST, dict(STEP, id="later-step")],
                                 "resolved: gt:old2 — 표준 문서가 이미 정함\nresolved: rule:abc — 신호 아님\n")
        env = self.gh_env()
        rc, out = self.cli("pr", "--repo", REPO, "--run", str(N), env=env)
        self.assertEqual(rc, 0, out)
        self.assertIn("PR #90 https://github.com/acme/app/pull/90", out)
        self.assertEqual(self.repo.remote_head("gld/evolve-3"), sha)
        self.assertEqual(self.ran(), ["pre-commit", "pre-push"])
        calls = fakes.gh_calls(self.gh_log)
        post = [c for c in calls if "-X" in c["argv"]]
        self.assertEqual(len(post), 1)
        sent = json.loads(post[0]["stdin"])
        self.assertEqual((sent["head"], sent["base"], sent["draft"]), ("gld/evolve-3", "main", False))
        self.assertEqual(sent["title"], "chore: evolve ＃3 — 2 changes applied")
        self.assertIn("<!-- guild:evolve-run 3 -->", sent["body"])
        self.assertIn("`later-step`", sent["body"])                      # not applied → a follow-up candidate
        self.assertNotIn("Closes", sent["body"])
        rows = read_jsonl(evolvesig.consumed_path(self.home, REPO))
        self.assertEqual(sorted(r["id"] for r in rows), ["gt:aaa", "gt:bbb", "gt:old2", "review-item:12:review:7"])
        self.assertTrue(all(r["pr"] == 90 and r["run"] == 3 for r in rows))
        ids, _ = evolvesig.read_consumed(self.home, REPO)
        self.assertNotIn("gt:ccc", ids)                                   # its proposal was not applied
        pr = read_json(os.path.join(self.rd, "pr.json"))
        self.assertEqual((pr["pr"], pr["sha"]), (90, sha))
        # again: the push is up to date, the open PR is returned, nothing is marked twice
        rules = [{"args": ["api", "repos/acme/app/pulls?head=acme%3Agld%2Fevolve-3&state=all"],
                  "json": [{"number": 90, "state": "open", "html_url": "https://github.com/acme/app/pull/90",
                            "head": {"ref": "gld/evolve-3"}}]}]
        res = evolvepr.open_pr(REPO, N, self.home, env, make_gh=lambda r: self.gh_of(self.gh_env(rules)))
        self.assertEqual((res["ok"], res["pr"], res["consumed"]), (True, 90, 0))

    def gh_of(self, env):
        from gxengine import github
        return github.Gh(REPO, env=env, plugin_root=PLUGIN_ROOT)

    def test_a_refusing_pre_push_hook_opens_no_pr(self):
        self.committed([PROSE], test=False)
        self.hook("pre-push", "echo 'tests failed' ; exit 1")
        rc, out = self.cli("pr", "--repo", REPO, "--run", str(N), env=self.gh_env(rules=[]))
        self.assertEqual(rc, 1)
        self.assertIn("tests failed", out)
        self.assertIsNone(self.repo.remote_head("gld/evolve-3"))
        self.assertEqual(fakes.gh_calls(self.gh_log), [])
        self.assertFalse(os.path.exists(evolvesig.consumed_path(self.home, REPO)))

    def test_a_secret_in_what_would_be_pushed_stops_before_the_push(self):
        """1.2.0 H2: evolve pr runs the engine's push checks (outbound.check_push_texts) on base..commit as an Issue's
        push does — the repository's hooks may have no secret scan; the secret never leaves and no PR is opened."""
        wt, _ = self.committed([PROSE], test=False)
        with open(os.path.join(wt, "notes.txt"), "w", encoding="utf-8") as f:
            f.write("key = " + "AKIA" + "Q" * 16 + "\n")
        self.repo.git("add", "notes.txt", cwd=wt)
        self.repo.git("commit", "-q", "--amend", "--no-edit", "--no-verify", cwd=wt)
        rc, out = self.cli("pr", "--repo", REPO, "--run", str(N), env=self.gh_env(rules=[]))
        self.assertEqual(rc, 1, out)
        self.assertIn("not pushed — the engine's push check: secret pattern in diff", out)
        self.assertIsNone(self.repo.remote_head("gld/evolve-3"))
        self.assertEqual(self.ran(), ["pre-commit"], "no pre-push: nothing was pushed")
        self.assertEqual(fakes.gh_calls(self.gh_log), [])

    def test_changed_commands_need_a_green_base_check_of_this_commit(self):
        wt, sha = self.committed([STEP], prose=False, test=False, step=True)
        rc, out = self.cli("pr", "--repo", REPO, "--run", str(N), "--dry-run", env=self.gh_env(rules=[]))
        self.assertEqual(rc, 1)
        self.assertIn("base-check --repo acme/app --checkout %s --sha %s" % (self.repo.path, sha), out)
        text = evolvepr.blob_text(wt, sha, CONFIG)
        digest = basecheck.config_sha256(text)
        ep = pathsmod.EnginePaths(self.home, REPO, basecheck.ISSUE)
        record = pathsmod.base_green_record(self.home, REPO, sha, digest)
        store.write_record(ep, record, {"format": 1, "repo": REPO, "sha": sha, "config_sha256": digest, "ok": True,
                                        "commands": [], "red": [], "flaky": [], "problem": None,
                                        "plugin_version": "test", "at": store.now_ts()}, "base-green")
        rc, out = self.cli("pr", "--repo", REPO, "--run", str(N), "--dry-run", env=self.gh_env(rules=[]))
        self.assertEqual(rc, 0, out)
        self.assertIn("새로 바뀐 실행 명령 release-notes", out)

    def test_no_commit_yet(self):
        self.run_folder([PROSE])
        self.worktree()
        rc, out = self.cli("pr", "--repo", REPO, "--run", str(N), "--dry-run", env=self.gh_env(rules=[]))
        self.assertEqual(rc, 1)
        self.assertIn("evolve commit` first", out)

    def test_an_unknown_run_is_refused(self):
        rc, out = self.cli("commit", "--repo", REPO, "--run", "9")
        self.assertEqual(rc, 4)
        self.assertIn("worktree.json", out)


class Override(Base):
    """1.4.0 P13: an `override` proposal — `evolve apply` writes the repository's contracts files, `evolve commit`
    checks their real diff (an entry in force taken out or changed in place, a file the engine's start would refuse),
    the PR body has the 「계약서 덮어쓰기」 table."""

    def setUp(self):
        super().setUp()
        from gxengine import overrides as O
        self.O = O
        cur = lambda t: {"plugin": "1.4.0", "sha256": O.plugin_sha(t)}
        self.base_entries = [
            {"id": "ov-1", "target": "step:design.reads", "op": "add", "value": ["docs/arch.md"],
             "against": cur("step:design.reads"), "why": "w", "by": "evolve #2"},
            {"id": "ov-2", "target": "limit:followups", "op": "set", "value": O.plugin_value("limit:followups"),
             "against": cur("limit:followups"), "why": "w", "by": "evolve #2"}]
        cfg = json.loads(BASE_FILES[CONFIG])
        cfg["features"] = {"repo-contracts": True}
        self.repo.write(CONFIG, json.dumps(cfg, indent=1) + "\n")
        self.repo.write(O.MANIFEST_PATH, json.dumps({"format": 1, "entries": self.base_entries}, indent=1) + "\n")
        self.repo.commit("contracts")
        self.repo.push("main")
        self.base = self.repo.head()
        self.prop = {"id": "golden-line", "kind": "override", "summary": "review-tests 에 골든 확인 한 줄",
                     "evidence": ["gt:aaa"],
                     "override": {"entries": [
                         {"id": "ov-3", "target": "task:review-tests", "op": "append", "text": "text/ov-3.md",
                          "against": cur("task:review-tests"), "why": "골든 지적 3건", "by": "evolve #3"}],
                         "texts": {"text/ov-3.md": "- Name the golden files the change touches.\n"},
                         "remove": ["ov-2"]}}

    def folder(self, proposals):
        os.makedirs(self.rd, exist_ok=True)
        for name, obj in (("proposals.json", proposals), ("signals.json", SIGNALS)):
            with open(os.path.join(self.rd, name), "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False)
        with open(os.path.join(self.rd, "follow-ups.md"), "w", encoding="utf-8") as f:
            f.write("")

    def test_apply_commit_and_the_pr_table(self):
        self.folder([self.prop])
        wt = self.worktree()
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N))
        self.assertEqual(rc, 0, out)
        with open(os.path.join(wt, self.O.MANIFEST_PATH), encoding="utf-8") as f:
            got = json.load(f)
        self.assertEqual([e["id"] for e in got["entries"]], ["ov-1", "ov-3"])
        with open(os.path.join(wt, self.O.CONTRACTS_DIR, "text", "ov-3.md"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "- Name the golden files the change touches.\n")
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N))
        self.assertIn("already applied: golden-line", out)
        self.apply(wt, prose=False, test=False)
        res = evolvepr.commit(REPO, N, self.home, self.env)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["applied"], ["golden-line"])
        body = evolvepr.render_body(N, [self.prop], {"golden-line"}, {}, {}, {})
        self.assertIn("**계약서 덮어쓰기**", body)
        self.assertIn("| `ov-3` | `task:review-tests` append | — → `text/ov-3.md` 덧붙임 | 골든 지적 3건 | 시험 안 함 |",
                      body)
        self.assertIn("| `ov-2` | 뺌 |", body)
        self.assertIn("계약서 덮어쓰기 1", evolvepr.tally_line([self.prop]))
        plain = evolvepr.render_body(N, [PROSE], {"habit-naming"}, {}, {}, {})
        self.assertNotIn("계약서 덮어쓰기", plain, "no override: the body of before")

    def test_the_real_diff(self):
        self.folder([self.prop])
        wt = self.worktree()
        self.assertEqual(self.cli("apply", "--repo", REPO, "--run", str(N))[0], 0)
        self.apply(wt, prose=False, test=False)
        path = os.path.join(wt, self.O.MANIFEST_PATH)
        with open(path, encoding="utf-8") as f:
            good = json.load(f)
        for change, word in ((lambda d: d["entries"].pop(0), "근거 없이 뺌"),
                             (lambda d: d["entries"][0].update(value=["docs/other.md"]), "그 자리에서 바꿈"),
                             (lambda d: d["entries"][1].update(op="replace"), "never")):
            with self.subTest(word=word):
                d = json.loads(json.dumps(good))
                change(d)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(d, f)
                res = evolvepr.commit(REPO, N, self.home, self.env, dry_run=True)
                self.assertFalse(res["ok"])
                self.assertTrue(any(word in t for _, t in res["problems"]), res["problems"])
        with open(path, "w", encoding="utf-8") as f:
            json.dump(good, f)
        self.assertTrue(evolvepr.commit(REPO, N, self.home, self.env, dry_run=True)["ok"])

    def test_the_pr_checks_it_on_the_run_base(self):
        """1.4.0 merge 1: `evolve pr` checks the proposals as apply / commit do — an `override` one on the run's base
        (without it every override run stopped at the PR with repo-unknown)."""
        self.folder([self.prop])
        wt = self.worktree()
        self.assertEqual(self.cli("apply", "--repo", REPO, "--run", str(N))[0], 0)
        self.apply(wt, prose=False, test=False)
        self.assertTrue(evolvepr.commit(REPO, N, self.home, self.env)["ok"])
        res = evolvepr.open_pr(REPO, N, self.home, self.env, dry_run=True)
        self.assertNotEqual(res["why"], "proposals", res)
        self.assertTrue(res["ok"], res)
        self.assertIn("계약서 덮어쓰기", res["body"])

    def test_check_proposal_reads_the_run_base(self):
        """The run's check (apply / commit) reads the worktree's base: the switch off there refuses the proposal."""
        cfg = json.loads(BASE_FILES[CONFIG])
        cfg["features"] = {"repo-contracts": False}
        self.repo.write(CONFIG, json.dumps(cfg, indent=1) + "\n")
        self.repo.commit("off")
        self.repo.push("main")
        self.folder([self.prop])
        self.worktree()
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N))
        self.assertEqual(rc, 1, out)
        self.assertIn("contracts-off", out)


class FactApplies(Base):
    """1.5.6 E16 (v141-know §7): a proposal that adds a ⑥ facts section is checked for its Applies line
    (`fact-applies`) by apply / commit / pr on the run's base, as check-proposal --repo-dir checks it — before, the
    base was read only for an override / method proposal, so these three never saw the switch."""

    FACT = ".claude/guild/knowledge/facts/db.md"
    GOOD = ("\n## generated schema before DB tests\n- **Fact**: `lib/db/schema.g.dart` is generated.\n"
            "- **Applies**: before running the DB tests — command `flutter test test/db` · error `no such table`\n"
            "- **Provenance**: evolve #3 (2026-12-09)\n")

    def setUp(self):
        super().setUp()
        self.repo.write(self.FACT, "# Facts: db\n\n## theme tokens\n- **Fact**: a\n")
        self.switch(True)

    folder = Override.folder

    def switch(self, on):
        cfg = json.loads(BASE_FILES[CONFIG])
        cfg["features"] = {"knowledge": True, "knowledge-triggers": on}
        self.repo.write(CONFIG, json.dumps(cfg, indent=1) + "\n")
        self.repo.commit(f"triggers {on}")
        self.repo.push("main")

    def fact(self, section):
        return {"id": "fact-db", "kind": "prose", "summary": "⑥ DB 사실", "evidence": ["gt:aaa"],
                "targets": [{"at": self.FACT + ":1"}],
                "why_not_checkable": {"lint": "코드 모양이 아님", "test": "환경의 사실", "run-step": "변경의 성질이 아님"},
                "edits": [{"path": self.FACT, "action": "edit", "append": section}]}

    def test_a_section_without_its_applies_line_is_refused_on_the_base(self):
        bare = self.GOOD.replace("- **Applies**: before running the DB tests — command `flutter test test/db` · "
                                 "error `no such table`\n", "")
        self.folder([self.fact(bare)])
        self.worktree()
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N))
        self.assertEqual(rc, 1, out)
        self.assertIn("fact-applies", out)
        props, rows = evolvepr.load_proposals(self.home, REPO, N, evolvepr.load_meta(self.home, REPO, N))
        self.assertEqual([c for c, _ in rows[0]["problems"]], ["fact-applies"])
        self.assertEqual(evolvepr.load_proposals(self.home, REPO, N)[1][0]["problems"], [],
                         "without the run (no meta) nothing is read — as check-proposal without --repo-dir")

    def test_a_good_section_goes_through_apply_commit_and_pr(self):
        self.folder([self.fact(self.GOOD)])
        wt = self.worktree()
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N))
        self.assertEqual(rc, 0, out)
        self.apply(wt, prose=False, test=False)
        res = evolvepr.commit(REPO, N, self.home, self.env)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["applied"], ["fact-db"])
        pr = evolvepr.open_pr(REPO, N, self.home, self.env, dry_run=True)
        self.assertTrue(pr["ok"], pr)

    def test_the_switch_off_at_the_base_checks_nothing(self):
        self.switch(False)
        self.folder([self.fact("\n## a fact\n- **Fact**: x\n")])
        self.worktree()
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N))
        self.assertEqual(rc, 0, out)

    def test_reads_base(self):
        self.assertTrue(evolvepr._reads_base(self.fact(self.GOOD)))
        self.assertTrue(evolvepr._reads_base({"id": "o", "kind": "override"}))
        self.assertFalse(evolvepr._reads_base(PROSE))
        gone = dict(self.fact(""), edits=[{"path": self.FACT, "action": "delete"}])
        self.assertFalse(evolvepr._reads_base(gone), "a deleted facts file adds no section")


class Method(Override):
    """1.4.0 merge 2 H1-10: a `method` proposal — its one override entry is applied, committed and shown as an
    `override`'s (the 「계약서 덮어쓰기」 table, the tally's 방법론 덮어쓰기); a p1-unsupported one writes nothing."""

    def setUp(self):
        super().setUp()
        cfg = json.loads(BASE_FILES[CONFIG])
        cfg["features"] = {"repo-contracts": True, "evolve-method": True}
        self.repo.write(CONFIG, json.dumps(cfg, indent=1) + "\n")
        self.repo.commit("method on")
        self.repo.push("main")
        self.base = self.repo.head()
        cur = {"plugin": "1.4.0", "sha256": self.O.plugin_sha("step:qa.reads")}
        self.method = {"id": "qa-reads-checklist", "kind": "method", "summary": "qa 가 체크리스트를 읽게",
                       "evidence": ["method:feature:qa:add-candidate"],
                       "override": {"entries": [{"id": "ov-9", "target": "step:qa.reads", "op": "add",
                                                 "value": ["docs/qa-checklist.md"], "against": cur,
                                                 "why": "qa 로의 탈출 3이슈", "by": "evolve #3"}]},
                       "prediction": {"text": "qa 로의 탈출 2건 줄어듦", "escapes_fewer": 2}}
        self.unsupported = {"id": "drop-review-design", "kind": "method", "summary": "docs 의 review-design 빼기",
                            "evidence": ["method:docs:review-design:drop-candidate"],
                            "unsupported": {"reason": "p1-unsupported", "change": "drop-step",
                                            "target": "docs / review-design"},
                            "prediction": {"text": "docs 비용 9% 절약", "saved_cost_share": 0.09}}

    def folder(self, proposals):
        super().folder(proposals)
        sig = json.loads(json.dumps(SIGNALS))
        sig["signals"] += [{"id": "method:feature:qa:add-candidate", "links": []},
                           {"id": "method:docs:review-design:drop-candidate", "links": []}]
        with open(os.path.join(self.rd, "signals.json"), "w", encoding="utf-8") as f:
            json.dump(sig, f)

    def test_the_method_entry_goes_as_an_override(self):
        self.folder([self.method, self.unsupported])
        wt = self.worktree()
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N))
        self.assertEqual(rc, 0, out)
        with open(os.path.join(wt, self.O.MANIFEST_PATH), encoding="utf-8") as f:
            self.assertEqual([e["id"] for e in json.load(f)["entries"]], ["ov-1", "ov-2", "ov-9"])
        self.apply(wt, prose=False, test=False)
        res = evolvepr.commit(REPO, N, self.home, self.env)
        self.assertTrue(res["ok"], res)
        self.assertEqual((res["applied"], res["not_applied"]), (["qa-reads-checklist"], []))
        body = evolvepr.render_body(N, [self.method, self.unsupported], {"qa-reads-checklist"}, {}, {}, {})
        self.assertIn("| `ov-9` | `step:qa.reads` add |", body)
        self.assertIn("| 방법론 덮어쓰기 |", body)
        self.assertNotIn("drop-review-design", body)
        self.assertIn("방법론 덮어쓰기 1", evolvepr.tally_line([self.method]))

    def test_the_switch_off_at_the_run_base(self):
        cfg = json.loads(BASE_FILES[CONFIG])
        cfg["features"] = {"repo-contracts": True}
        self.repo.write(CONFIG, json.dumps(cfg, indent=1) + "\n")
        self.repo.commit("method off")
        self.repo.push("main")
        self.folder([self.method])
        self.worktree()
        rc, out = self.cli("apply", "--repo", REPO, "--run", str(N))
        self.assertEqual(rc, 1, out)
        self.assertIn("method-off", out)

    def test_the_pr_body_and_the_method_ledger(self):
        """1.4.0 merge 2 H1-11: the body's 「방법론 변경의 예상」 table and, at the PR, one method-ledger line per
        applied method proposal; its method: evidence is consumed like any signal."""
        body = evolvepr.render_body(N, [self.method], {"qa-reads-checklist"}, {}, {}, {})
        self.assertIn("**방법론 변경의 예상**", body)
        self.assertIn("| `qa-reads-checklist` | method:feature:qa:add-candidate | qa 로의 탈출 2건 줄어듦 | 머지 뒤 이 템플릿 "
                      "10이슈 |", body)
        plain = evolvepr.render_body(N, [self.prop], {"golden-line"}, {}, {}, {})
        self.assertNotIn("방법론 변경의 예상", plain, "no method: the body of before")
        from gxengine import methodstats
        self.assertEqual(methodstats.record_proposed(self.home, REPO, N, 88, [self.method, self.unsupported]), 1)
        self.assertEqual(list(methodstats.read_ledger(self.home, REPO)), [f"{N}:qa-reads-checklist"])
        self.assertEqual(evolvepr.mark_consumed(self.home, REPO, N, 88, [self.method], {}), 1)

    # the Override tests' own proposal runs here too (the base has both switches): inherited as they are


class ConsumedHeads(unittest.TestCase):
    """1.4.0 merge 3: `evolve pr` marks every head `evolve signals` makes (evolvesig.SIGNAL_PREFIXES, the one list) —
    1.3.0 aftermath: / knowledge: and 1.4.0 P14 contracts: too, which 1.2.0's own list left open for ever — and nothing
    that is not a signal (rule:, git:, goal: …)."""

    def test_every_head_and_nothing_else(self):
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        self.assertIs(evolvepr.SIGNAL_PREFIXES, evolvesig.SIGNAL_PREFIXES)
        signals = [h + "x:1" for h in evolvesig.SIGNAL_PREFIXES]
        others = ["rule:abc", "git:abc1234", "pr:3", "ci:build", "doc:docs/a.md", "goal:0123abcd", "issue:4",
                  "web:https://example.com"]
        done = [{"id": "p1", "evidence": signals + others}]
        follow = {"resolved": ["aftermath:revert:9:abc — 이미 고침", "knowledge:k1:7 — 사실로 올림", "rule:zz — 신호 아님"]}
        self.assertEqual(evolvepr.mark_consumed(home, REPO, N, 90, done, follow), len(signals) + 2)
        ids, _ = evolvesig.read_consumed(home, REPO)
        self.assertEqual(ids, set(signals) | {"aftermath:revert:9:abc", "knowledge:k1:7"})
        for h in ("aftermath:", "knowledge:", "contracts:"):
            self.assertIn(h + "x:1", ids)


class Document(unittest.TestCase):
    """commands/engine/evolve.md: every documented worktree / apply / commit / pr call parses, and names every option
    (1.2.0 E5c: apply and --ledger)."""

    def test_the_documented_calls_parse_and_name_every_option(self):
        with open(os.path.join(os.path.dirname(ENGINE), "commands", "engine", "evolve.md"), encoding="utf-8") as f:
            text = f.read()
        fill = {"OWNER/REPO": "o/n", "REPO_ROOT": "/x", "N": "7", "BRANCH": "main"}
        seen = set()
        for line in re.findall(r"^python3 -I <<SKILL_DIR>>/engine/engine\.py (evolve (?:worktree|apply|commit|pr) .+)$",
                               text, re.M):
            args = cli.build_parser().parse_args([fill.get(a, a) for a in line.split()])
            seen.add((args.action, getattr(args, "ledger", False)))
        self.assertEqual(seen, {("worktree", False), ("apply", False), ("apply", True), ("commit", False),
                                ("pr", False)})
        sub = cli.build_parser()._subparsers._group_actions[0].choices["evolve"]._subparsers._group_actions[0]
        for name in ("worktree", "apply", "commit", "pr"):
            for a in sub.choices[name]._actions:
                for o in a.option_strings:
                    if o.startswith("--") and o != "--help":
                        self.assertIn(o, text, (name, o))


if __name__ == "__main__":
    unittest.main()
