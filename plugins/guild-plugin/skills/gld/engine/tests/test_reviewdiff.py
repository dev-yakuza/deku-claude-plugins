"""1.2.0 D6s policy.reviewdiff: the review diff without this Issue's docs/specs/<N>/ (d6-design §7); D6s2: only the
documents the role is given apart (its inputs) — the folder's other files stay.

Real git output (tests/helpers/gitrepo.py) through gitops.review_diff_text; the counts are checked against git's own
`--numstat -z` of the same range.
"""

import os
import tempfile
import unittest

from gxengine import gitops
from gxengine.policy import reviewdiff
from tests.helpers.gitrepo import GitRepo, run_git

ISSUE = 12
SPECS = "docs/specs/12/"
INPUTS = ["in:review.diff", f"{SPECS}analysis.md", f"{SPECS}é.md", f"{SPECS}shot.png", f"{SPECS}old.md",
          f"{SPECS}missing.md", "docs/specs/120/analysis.md", "docs/specs/12.md", "{path:test-code}",
          "/tmp/run/in/leader-decision.md", f"{SPECS}evidence/", "in:leader-decision.md"]
GIVEN = reviewdiff.given(INPUTS, ISSUE)
MINE = {f"{SPECS}analysis.md", f"{SPECS}é.md", f"{SPECS}shot.png", f"{SPECS}old.md"}


class Real(unittest.TestCase):
    """One branch that changes this Issue's folder, another Issue's folder, a look-alike name and product files."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-reviewdiff-")
        self.addCleanup(self._tmp.cleanup)
        tmp = os.path.realpath(self._tmp.name)
        self.repo = GitRepo.create(tmp, files={"README.md": "init\n", "src/a.sh": "echo a\n",
                                               f"{SPECS}old.md": "old\n", "docs/guide.md": "g\n",
                                               "lnk": "file\n"})
        self.base = self.repo.head()
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(tmp, ".gld-repo-12"), "gld/12",
                                                self.base, base_env=self.repo.env)
        wt = self.ctx.work_tree
        w = lambda rel, text: self.repo.write(rel, text, cwd=wt)          # noqa: E731
        w(f"{SPECS}analysis.md", "# A\n\nAC 1\nAC 2\n")
        w(f"{SPECS}procedure.yaml", "steps:\n- a\n--- not a header\n")
        w(f"{SPECS}é.md", "accent\n")
        w(f"{SPECS}evidence/run.txt", "+++ looks like a header\n-- and this\n")
        with open(os.path.join(wt, SPECS, "shot.png"), "wb") as f:
            f.write(b"\x89PNG\x00\x01\x02")
        os.remove(os.path.join(wt, SPECS, "old.md"))
        w("docs/specs/120/analysis.md", "another issue\n")
        w("docs/specs/12.md", "look-alike\n")
        w("docs/specs/1/x.md", "issue 1\n")
        w("docs/guide.md", "g\nmore\n")
        w("src/a.sh", "echo b\n")
        os.chmod(os.path.join(wt, "src/a.sh"), 0o755)
        os.remove(os.path.join(wt, "lnk"))
        os.symlink("README.md", os.path.join(wt, "lnk"))                  # a type change: two sections
        self.head = self.repo.commit("work", cwd=wt)
        self.full = gitops.review_diff_text(self.ctx, self.head)
        mb = gitops.merge_base(self.ctx, self.head)
        raw = run_git(wt, "diff", "--no-renames", "--numstat", "-z", "--ignore-submodules=none", f"{mb}..{self.head}",
                      env=self.repo.env)
        self.numstat = {}
        for rec in raw.split("\0"):
            if rec:
                a, d, p = rec.split("\t", 2)
                self.numstat[p] = (a, d)

    def test_given_is_the_inputs_under_this_issues_folder(self):
        """No `in:` file, resolved in/ path, path group, folder, other Issue or look-alike; an input the branch does
        not change is given too (nothing of it to leave out)."""
        self.assertEqual(GIVEN, MINE | {f"{SPECS}missing.md"})
        self.assertEqual(reviewdiff.given(None, ISSUE), frozenset())

    def test_the_given_documents_only(self):
        slim = reviewdiff.leave_out(self.full, ISSUE, GIVEN)
        body = slim.split("\n\n", 1)[1]
        for kept in ("docs/specs/120/analysis.md", "docs/specs/12.md", "docs/specs/1/x.md", "docs/guide.md",
                     "src/a.sh", "lnk", f"{SPECS}procedure.yaml", f"{SPECS}evidence/run.txt"):
            with self.subTest(kept=kept):
                self.assertIn(f"diff --git a/{kept} b/{kept}", body)
        for gone in MINE:
            with self.subTest(gone=gone):
                self.assertNotIn(f"a/{gone} b/{gone}", body)
        self.assertNotIn('"a/docs/specs/12/', body)
        self.assertNotIn("AC 2", body)
        self.assertIn("+++ looks like a header", body, "a file of the folder that is no input stays whole")
        self.assertEqual(body.count("diff --git a/lnk b/lnk"), 2, "both sections of a type change stay")

    def test_only_this_issues_folder_even_when_named(self):
        """A path outside docs/specs/<issue>/ stays even when the caller names it."""
        paths = {"docs/guide.md", "src/a.sh", "docs/specs/120/analysis.md"}
        self.assertIs(reviewdiff.leave_out(self.full, ISSUE, paths), self.full)

    def test_the_rest_is_the_same_bytes_in_the_same_order(self):
        slim = reviewdiff.leave_out(self.full, ISSUE, GIVEN)
        body = slim.split("\n\n", 1)[1]
        want = "".join("".join(lines) for p, lines in reviewdiff._sections(self.full) if p not in MINE)
        self.assertEqual(body, want)
        self.assertTrue(body.startswith("diff --git a/docs/guide.md"), body[:80])

    def test_rows_match_git_numstat(self):
        rows = {r["path"]: r for r in reviewdiff.left_out(self.full, ISSUE, GIVEN)}
        mine = {p for p in self.numstat if p in MINE}
        self.assertEqual(set(rows), mine)
        self.assertEqual(mine, MINE)
        for p, (a, d) in self.numstat.items():
            if p in rows:
                with self.subTest(p=p):
                    if a == "-":
                        self.assertTrue(rows[p]["binary"])
                    else:
                        self.assertEqual((rows[p]["added"], rows[p]["deleted"]), (int(a), int(d)))
        self.assertTrue(rows[f"{SPECS}analysis.md"]["new"])
        self.assertTrue(rows[f"{SPECS}old.md"]["deleted_file"])

    def test_block(self):
        slim = reviewdiff.leave_out(self.full, ISSUE, GIVEN)
        head = slim.split("\n\n", 1)[0] + "\n"
        rows = reviewdiff.left_out(self.full, ISSUE, GIVEN)
        a, d = sum(r["added"] for r in rows), sum(r["deleted"] for r in rows)
        self.assertTrue(head.startswith(f"Left out of this diff: this Issue's documents under {SPECS} that are your "
                                        f"inputs — {len(rows)} files, +{a} -{d} lines."), head)
        self.assertIn("the folder's other files included", head)
        self.assertIn(f"  {SPECS}analysis.md: +4 -0 (new)\n", head)
        self.assertIn(f"  {SPECS}old.md: +0 -1 (deleted)\n", head)
        self.assertIn(f"  {SPECS}shot.png: binary (new)\n", head)
        self.assertIn(f"  {SPECS}é.md: +1 -0 (new)\n", head)
        self.assertNotIn("evidence/run.txt", head)
        self.assertNotIn("procedure.yaml", head)
        self.assertLess(len(slim), len(self.full))

    def test_nothing_to_leave_out_is_the_same_string(self):
        for issue in (7, 1200):
            with self.subTest(issue=issue):
                self.assertIs(reviewdiff.leave_out(self.full, issue, reviewdiff.given(INPUTS, issue)), self.full)
        for paths in (frozenset(), None, {f"{SPECS}procedure.yaml"[:-1]}):
            with self.subTest(paths=paths):
                self.assertIs(reviewdiff.leave_out(self.full, ISSUE, paths), self.full)
        self.assertEqual(reviewdiff.leave_out("", ISSUE, GIVEN), "")


class Diet(unittest.TestCase):
    """1.5.8 R1 (v158-l-report.md §3 R1-2): the local model's diet — every file of this Issue's docs/specs/<N>/, lock
    files, assets and generated files leave a local session's review diff (listed in front with ±lines and kind);
    source, tests, configuration, other documents and l10n stay byte for byte. Real git output."""

    KINDS = {
        f"{SPECS}analysis.md": "spec", f"{SPECS}procedure.yaml": "spec", f"{SPECS}evidence/run.txt": "spec",
        f"{SPECS}shot.png": "spec", "pubspec.lock": "lock", "web/package-lock.json": "lock", "ios/Podfile.lock": "lock",
        "go.sum": "lock", "assets/img/logo.png": "asset", "assets/data/words.json": "asset", "fonts/a.ttf": "asset",
        "lib/model.g.dart": "generated", "lib/model.freezed.dart": "generated", "lib/generated/l10n.dart": "generated",
        "web/app.min.js": "generated", "api/x_pb2.py": "generated",
    }
    KEPT = ("docs/specs/120/analysis.md", "docs/specs/12.md", "docs/guide.md", "src/a.py", "test/a_test.py",
            "lib/l10n/app_en.arb", ".github/workflows/ci.yml", "package.json", "lib/generator.dart", "lnk")

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-diet-")
        self.addCleanup(self._tmp.cleanup)
        tmp = os.path.realpath(self._tmp.name)
        self.repo = GitRepo.create(tmp, files={"README.md": "init\n", "src/a.py": "x = 1\n", "pubspec.lock": "a: 1\n",
                                               "lnk": "file\n"})
        base = self.repo.head()
        self.ctx = gitops.create_issue_worktree(self.repo.path, os.path.join(tmp, ".gld-repo-12"), "gld/12", base,
                                                base_env=self.repo.env)
        wt = self.ctx.work_tree
        for rel in list(self.KINDS) + list(self.KEPT):
            if rel == "lnk":
                continue
            full = os.path.join(wt, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            if rel.endswith((".png", ".ttf")):
                with open(full, "wb") as f:
                    f.write(b"\x89PNG\x00\x01" + rel.encode())
            else:
                self.repo.write(rel, f"line of {rel}\nmore\n", cwd=wt)
        self.repo.write("src/a.py", "x = 2\n", cwd=wt)
        self.repo.write("pubspec.lock", "a: 2\nb: 1\n", cwd=wt)
        os.remove(os.path.join(wt, "lnk"))
        os.symlink("README.md", os.path.join(wt, "lnk"))
        self.head = self.repo.commit("work", cwd=wt)
        self.full = gitops.review_diff_text(self.ctx, self.head)

    def test_kinds(self):
        for path, kind in self.KINDS.items():
            with self.subTest(path=path):
                self.assertEqual(reviewdiff.diet_kind(path, ISSUE), kind)
        for path in self.KEPT + ("src/assets_loader.py", "lib/gen_utils.dart", "lib/lockscreen.dart", "", None):
            with self.subTest(path=path):
                self.assertIsNone(reviewdiff.diet_kind(path, ISSUE))
        self.assertIsNone(reviewdiff.diet_kind(f"{SPECS}analysis.md", 120), "another Issue's folder is a document")

    def test_the_rest_is_the_same_bytes_in_the_same_order(self):
        got = reviewdiff.diet(self.full, ISSUE)
        head, body = got.split("\n\n", 1)
        want = "".join("".join(lines) for p, lines in reviewdiff._sections(self.full)
                       if reviewdiff.diet_kind(p, ISSUE) is None)
        self.assertEqual(body, want)
        for kept in self.KEPT:
            with self.subTest(kept=kept):
                self.assertIn(f"diff --git a/{kept} b/{kept}", body)
        self.assertEqual(body.count("diff --git a/lnk b/lnk"), 2)
        for gone in self.KINDS:
            with self.subTest(gone=gone):
                self.assertNotIn(f"a/{gone} b/{gone}", body)
                self.assertIn(f"  {gone}: ", head)
        self.assertLess(len(got), len(self.full))

    def test_block(self):
        got = reviewdiff.diet(self.full, ISSUE)
        head = got.split("\n\n", 1)[0] + "\n"
        rows = reviewdiff.diet_rows(self.full, ISSUE)
        self.assertEqual({r["path"]: r["kind"] for r in rows}, self.KINDS)
        a, d = sum(r["added"] for r in rows), sum(r["deleted"] for r in rows)
        self.assertTrue(head.startswith(f"Left out of this diff for this session: {len(rows)} files, +{a} -{d} lines — "
                                        f"this Issue's documents under {SPECS}, lock files, assets and generated "
                                        "files (spec, lock, asset, generated)."), head)
        self.assertIn("  pubspec.lock: +2 -1 [lock]\n", head)
        self.assertIn(f"  {SPECS}shot.png: binary (new) [spec]\n", head)
        self.assertIn(f"  {SPECS}analysis.md: +2 -0 (new) [spec]\n", head)
        self.assertIn("Read one with Read only when your review needs its content.", head)

    def test_listed_max_and_nothing_to_leave_out(self):
        many = "".join(f"diff --git a/assets/i{n}.png b/assets/i{n}.png\nBinary files differ\n" for n in range(70))
        text = many + "diff --git a/pubspec.lock b/pubspec.lock\n@@ -1 +1 @@\n-a\n+b\n"
        head = reviewdiff.diet(text, ISSUE)
        self.assertEqual(head.count(" [asset]\n"), reviewdiff.DIET_LISTED)
        self.assertIn(f"  … and {70 - reviewdiff.DIET_LISTED} more [asset]: +0 -0\n", head)
        self.assertIn("  … and 1 more [lock]: +1 -1\n", head)
        src = "diff --git a/src/a.py b/src/a.py\n@@ -1 +1 @@\n-x\n+y\n"
        self.assertIs(reviewdiff.diet(src, ISSUE), src)
        self.assertEqual(reviewdiff.diet("", ISSUE), "")


class FromContracts(unittest.TestCase):
    """D6s2: what a review leaves out follows from the step contracts (data/steps `reads`) and the S3 registry — no
    step name. Every role step that reads in:review.diff leaves out the docs/specs/<N>/ documents of its `reads` only;
    each is a registry document read by that step. The documents no review is given — the execute evidence, the
    mutations, the qa report, the manual checklist, the procedure — stay in every review's diff."""

    def reviews(self):
        from gxengine import contracts
        for cid, c in sorted(contracts.load().items()):
            if c.get("kind") != "role":
                continue
            for tpl, t in sorted((c.get("templates") or {"catalog": c}).items()):
                reads = [r["path"] for r in t.get("reads", [])]
                if "in:review.diff" in reads:
                    yield cid, tpl, [r.replace("{issue}", str(ISSUE)) for r in reads]

    def test_given_is_the_contracts_documents_in_the_registry(self):
        from gxengine import artifacts
        reg = artifacts.default()
        seen = set()
        for cid, tpl, reads in self.reviews():
            g = reviewdiff.given(reads, ISSUE)
            with self.subTest(step=cid, template=tpl):
                self.assertEqual(g, {r for r in reads if r.startswith(SPECS)})
                for p in g:
                    a = reg.get(reg.resolve(p, ISSUE))
                    self.assertEqual(a["kind"], "doc")
                    self.assertIn(cid, a["read_by"].get("steps", ()))
                seen |= {p[len(SPECS):] for p in g}
        self.assertEqual(seen, {"analysis.md", "test-cases.md", "skeleton.md", "diagnosis.md"})
        for kept in ("execute-evidence.md", "mutations.json", "qa-report.md", "manual-test-checklist.md",
                     "procedure.yaml"):
            self.assertNotIn(kept, seen)


class Headers(unittest.TestCase):
    def test_section_path(self):
        P = reviewdiff.section_path
        self.assertEqual(P("diff --git a/x b/x\n"), "x")
        self.assertEqual(P("diff --git a/a b/c b/a b/c"), "a b/c")
        self.assertEqual(P('diff --git "a/docs/specs/12/\\303\\251.md" "b/docs/specs/12/\\303\\251.md"'),
                         "docs/specs/12/é.md")
        self.assertEqual(P('diff --git "a/t\\tb" "b/t\\tb"'), "t\tb")
        for odd in ("diff --git a/x b/y", "diff --git x x", "diff --git c/x w/x", "diff --git a/x  b/x", "diff --cc x",
                    'diff --git "a/x\\q" "b/x\\q"', "diff --git a/ b/", ""):
            with self.subTest(odd=odd):
                self.assertIsNone(P(odd))

    def test_an_unread_header_stays_in(self):
        """A prefix setting (diff.noprefix …) the rule cannot read: nothing is left out — the doubt keeps the text."""
        text = ("diff --git docs/specs/12/a.md docs/specs/12/a.md\nnew file mode 100644\n--- /dev/null\n"
                "+++ docs/specs/12/a.md\n@@ -0,0 +1 @@\n+x\n")
        self.assertIs(reviewdiff.leave_out(text, ISSUE, {"docs/specs/12/a.md"}), text)

    def test_a_line_that_looks_like_a_section_inside_a_hunk_is_content(self):
        text = ("diff --git a/src/x b/src/x\n--- a/src/x\n+++ b/src/x\n@@ -1 +1 @@\n-a\n+b\f"
                "diff --git a/docs/specs/12/a b/docs/specs/12/a\n")
        self.assertIs(reviewdiff.leave_out(text, ISSUE, {"docs/specs/12/a"}), text, "a form feed is not a line break")

    def test_listed_max(self):
        text = "".join(f"diff --git a/{SPECS}f{i}.md b/{SPECS}f{i}.md\nnew file mode 100644\n--- /dev/null\n"
                       f"+++ b/{SPECS}f{i}.md\n@@ -0,0 +1 @@\n+x\n" for i in range(reviewdiff.LISTED_MAX + 3))
        slim = reviewdiff.leave_out(text, ISSUE, {f"{SPECS}f{i}.md" for i in range(reviewdiff.LISTED_MAX + 3)})
        self.assertEqual(slim.count(": +1 -0 (new)\n"), reviewdiff.LISTED_MAX)
        self.assertTrue(slim.endswith(f"  … and 3 more under {SPECS}: +3 -0\n\n"), slim[-200:])

    def test_unquote(self):
        self.assertEqual(reviewdiff._unquote('a\\"b\\\\c\\n'), 'a"b\\c\n')
        self.assertIsNone(reviewdiff._unquote("bad\\"))
        self.assertIsNone(reviewdiff._unquote("bad\\9"))


if __name__ == "__main__":
    unittest.main()
