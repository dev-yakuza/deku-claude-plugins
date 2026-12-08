"""1.3.0 V11: `engine.py metrics aftermath` — a synthetic repository with dated squash commits: an engine PR the
records name, a person's PR reverted, a fix that rewrites the engine PR's line (linked by blame), a fix after the
window (not linked), a fix touching only whitespace (not linked), an engine PR not merged (listed with its reason),
churn. Read only."""

import io
import json
import os
import shutil
import tempfile
import unittest

from gxengine import aftermath as A, cli, digest
from tests.helpers.gitrepo import GitRepo, run_git
from tests.test_evalset import make_issue

REPO = "acme/app"


def commit_at(repo, message, day):
    when = f"{day}T12:00:00Z"
    env = dict(repo.env, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    run_git(repo.path, "add", "-A", env=env)
    run_git(repo.path, "commit", "-q", "--allow-empty", "-m", message, env=env)
    return repo.head()


class World(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        r = cls.repo = GitRepo.create(cls.tmp, name="app", files={"README.md": "app\n"}, with_remote=False)
        cls.env = r.env
        r.write("src/quiz.py", "def quiz():\n    return 1\n\n\ndef label():\n    return 'a'\n")
        cls.engine = commit_at(r, "feat: quiz type (#10)", "2026-10-01")
        r.write("src/other.py", "X = 1\n")
        cls.person = commit_at(r, "feat: other thing (#11)", "2026-10-02")
        r.write("src/quiz.py", "def quiz():\n    return 2\n\n\ndef label():\n    return 'a'\n")
        cls.fix = commit_at(r, "fix: quiz returns 2 (#12)", "2026-10-20")
        run_git(r.path, "revert", "--no-edit", cls.person, env=dict(r.env, GIT_AUTHOR_DATE="2026-10-21T12:00:00Z",
                                                                     GIT_COMMITTER_DATE="2026-10-21T12:00:00Z"))
        run_git(r.path, "commit", "-q", "--amend", "-m", f'Revert "feat: other thing (#11)" (#13)\n\nThis reverts '
                f"commit {cls.person}.", env=dict(r.env, GIT_COMMITTER_DATE="2026-10-21T12:00:00Z"))
        cls.revert = r.head()
        r.write("src/quiz.py", "def quiz():\n    return 2\n\n\ndef label():\n        return 'a'\n")
        cls.ws = commit_at(r, "fix: indent (#14)", "2026-10-22")              # whitespace only: not linked
        r.write("src/quiz.py", "def quiz():\n    return 2\n\n\ndef label():\n        return 'b'\n")
        cls.late = commit_at(r, "fix: label (#15)", "2027-01-15")             # after the 60-day window
        cls.records = os.path.join(cls.tmp, "records")
        for n, pr in ((7, 10), (8, 99)):
            d = make_issue(cls.records, REPO, n, r.path, cls.engine, cls.engine, "0" * 40)
            with open(os.path.join(d, "log.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"format": 1, "ts": "2026-10-01T00:00:00Z", "issue": n, "who": "engine",
                                    "event": "pr-created", "data": {"number": pr}}) + "\n")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def scan(self, **kw):
        return A.scan(self.repo.path, repo=REPO, records=self.records, environ=self.env, **kw)

    def test_report(self):
        rep = self.scan()
        prs = {p["pr"]: p for p in rep["prs"]}
        self.assertEqual((prs[10]["who"], prs[10]["issue"], prs[11]["who"]), ("engine", 7, "outside"))
        self.assertEqual([(x["pr"], x["date"]) for x in prs[10]["fixes"]], [(12, "2026-10-20")])
        self.assertEqual(prs[11]["fixes"], [])
        self.assertEqual([(x["by"], x["how"]) for x in prs[11]["reverted"]], [(self.revert, "This reverts commit")])
        self.assertEqual(prs[10]["reverted"], [])
        self.assertEqual(prs[12]["fixes"], [], "the whitespace-only fix #14 is linked to nothing")
        self.assertEqual(rep["groups"]["engine"], {"prs": 1, "reverted": 0, "fixed": 1, "fix_links": 1,
                                                   "churn_median": 0.1667, "churn_n": 1})
        self.assertEqual(rep["groups"]["outside"]["reverted"], 1)
        self.assertEqual(rep["not_found"], [{"pr": 99, "issue": 8,
                                             "why": "없음 (기본 줄에 머지 커밋이 없음 — 닫혔거나 아직 열림)"}])
        # churn of #10: 6 lines added; at the last commit inside 60 days (#14) `return 1` is #12's, label's body only
        # re-indented by #14 (blame -w: still #10's) → 1 / 6
        self.assertEqual((prs[10]["churn"]["added"], prs[10]["churn"]["rewritten"], prs[10]["churn"]["until"]),
                         (6, 1, self.ws))

    def test_a_huge_pr_and_generated_files_have_no_churn(self):
        """The real-record trial of 12-08: word_app's line holds commits of tens of thousands of files — a PR over
        CHURN_FILES_MAX files gets `skipped`, a generated file is nobody's lines; the blames are cached."""
        old = A.CHURN_FILES_MAX
        A.CHURN_FILES_MAX = 0
        self.addCleanup(setattr, A, "CHURN_FILES_MAX", old)
        prs = {p["pr"]: p for p in self.scan()["prs"]}
        self.assertEqual(prs[10]["churn"]["skipped"], "1 files (over 0)")
        self.assertIsNone(prs[10]["churn"]["ratio"])
        A.CHURN_FILES_MAX = old
        self.assertTrue(A._skip("lib/gen/a.g.dart") or A._skip("lib/a.freezed.dart"))
        self.assertFalse(A._skip("src/quiz.py"))
        calls = []
        real = A._blame_run
        self.addCleanup(setattr, A, "_blame_run", real)
        A._blame_run = lambda *a, **k: calls.append(a[1:3]) or real(*a, **k)
        cache = {}
        A._blame(A.measure._Repo(self.repo.path, self.env), self.ws, "src/quiz.py", cache=cache)
        A._blame(A.measure._Repo(self.repo.path, self.env), self.ws, "src/quiz.py", cache=cache)
        self.assertEqual(calls, [(self.ws, "src/quiz.py")])

    def test_window(self):
        rep = self.scan(window_days=200)
        prs = {p["pr"]: p for p in rep["prs"]}
        self.assertEqual([x["pr"] for x in prs[10]["fixes"]], [12, 15], "the late fix links inside a longer window")
        rep = self.scan(since="2026-10-02", until="2026-10-21")
        self.assertEqual(sorted(p["pr"] for p in rep["prs"]), [11, 12, 13])
        # a fix before --since is not read (it cannot fix a PR of the window); one W after --until neither
        calls = []
        real = A._hunks
        self.addCleanup(setattr, A, "_hunks", real)
        A._hunks = lambda rp, a, b, side: (calls.append((b, side)) or real(rp, a, b, side))
        self.scan(since="2026-10-21", until="2026-10-21", window_days=1)
        self.assertEqual(sorted(b for b, side in calls if side == "old"), sorted([self.ws]))

    def test_digest_reverted_line_counts(self):
        home = os.path.join(self.tmp, "gld")
        line = digest.rollback_line(REPO, 7, digest.REVERTED, pr=10, revert_pr=50)
        path = os.path.join(home, "records", "acme", "app", "digest.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
        self.addCleanup(os.unlink, path)
        rep = A.scan(self.repo.path, repo=REPO, records=self.records, environ=self.env, engine_home=home)
        prs = {p["pr"]: p for p in rep["prs"]}
        self.assertEqual([x["how"] for x in prs[10]["reverted"]], ["digest reverted"])

    def test_without_records_who_of_decides(self):
        rep = A.scan(self.repo.path, repo=REPO, records=os.path.join(self.tmp, "none"), environ=self.env)
        self.assertFalse(rep["records"])
        self.assertEqual(rep["groups"]["engine"]["prs"], 0)
        self.assertEqual(rep["not_found"], [])

    def test_cli(self):
        before = (self.repo.git("for-each-ref"), self.repo.git("status", "--porcelain"))
        out_json = os.path.join(self.tmp, "a.json")
        buf = io.StringIO()
        rc = cli.main(["metrics", "aftermath", "--git", self.repo.path, "--repo", REPO, "--records", self.records,
                       "--json", out_json], environ=dict(self.env, HOME=self.tmp), out=buf)
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertEqual(buf.getvalue(), "acme/app: engine PRs 1 (reverted 0, fixed after 1), outside PRs 5 (reverted "
                                         "1, fixed after 0)\n")
        with open(out_json, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["kind"], "aftermath")
        buf = io.StringIO()
        cli.main(["metrics", "aftermath", "--git", self.repo.path, "--repo", REPO, "--records", self.records],
                 environ=dict(self.env, HOME=self.tmp), out=buf)
        self.assertIn("| 엔진 PR | 1 | 0/1 (0%) | 1/1 (100%) / 1 |", buf.getvalue())
        self.assertIn("- #99 (이슈 #8): 없음", buf.getvalue())
        self.assertEqual(before, (self.repo.git("for-each-ref"), self.repo.git("status", "--porcelain")))
        for argv, why in ((["metrics", "aftermath"], "give one --git"),
                          (["metrics", "aftermath", "--git", self.repo.path, "--github"], "--github needs --repo"),
                          (["metrics", "--window-days", "3"], "belongs to `metrics aftermath`"),
                          (["metrics", "aftermath", "--git", self.repo.path, "--json",
                            os.path.join(self.repo.path, "x.json")], "inside the measured repository")):
            buf = io.StringIO()
            self.assertEqual(cli.main(argv, environ=dict(self.env, HOME=self.tmp), out=buf), cli.EXIT_REFUSED, argv)
            self.assertIn(why, buf.getvalue())

    def test_github_label_makes_a_fix(self):
        class Gh:
            repo = REPO
            calls = []

            def call(self, *args, input=None, timeout=None):
                self.calls.append(args)
                return json.dumps({"labels": [{"name": "type:bug"}] if args[2] == "13" else []})
        gh = Gh()
        rep = self.scan(gh=gh)
        prs = {p["pr"]: p for p in rep["prs"]}
        self.assertEqual([x["pr"] for x in prs[11]["fixes"]], [13], "the revert PR labelled bug removes #11's line")
        self.assertEqual(rep["github"]["calls"], len(gh.calls))
        self.assertEqual(self.scan()["github"], None)


class Doc(unittest.TestCase):
    def test_eval_md_names_the_call_and_its_options(self):
        doc = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                           "commands", "engine", "eval.md")
        with open(doc, encoding="utf-8") as f:
            text = f.read()
        line = next(l for l in text.splitlines() if "engine.py metrics aftermath" in l and l.startswith("python3"))
        argv = line.split("engine.py ", 1)[1].split()
        fill = {"REPO_ROOT": "/x", "OWNER/REPO": "o/n", "AFTERMATH_JSON": "/a.json"}
        self.assertEqual(cli.build_parser().parse_args([fill.get(a, a) for a in argv]).what, "aftermath")
        for o in ("--git", "--repo", "--records", "--since", "--until", "--window-days", "--github", "--json",
                  "metrics fitness --aftermath"):
            self.assertIn(o, text)


if __name__ == "__main__":
    unittest.main()
