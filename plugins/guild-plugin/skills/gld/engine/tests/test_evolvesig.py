"""1.2.0 E1 — `engine.py evolve signals` (gxengine/evolvesig.py): every evolve signal of a repository, read only.

A fake repository (memory files, a firing log read through the real gate reader), a fake engine home (the digest
ledger, Issue records written the metrics tests' way, consumed.jsonl) and the metrics tests' fake gh: each source
maps to its kinds with stable ids and links, processed ones are counted apart, a source that cannot be read is 없음,
GitHub is bounded and read only, and the repository is not changed.
"""

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from gxengine import cli, digest, evolvesig, github, measure, paths
from tests.test_measure import BASE_COMMITS, FakeGh, commit, pr_log, review, sha, write_issue
from tests.test_scan_engine import answer, issue_line

REPO = "acme/app"
SKILL = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOC = os.path.join(SKILL, "commands", "engine", "evolve.md")


def gt(ts, kind="correction", issue=5, summary="s", **kw):
    return dict({"ts": ts, "kind": kind, "issue": issue, "stage": "review", "role": "reviewer", "area": None,
                 "summary": summary, "evidence": "e", "surprise": True, "escalated": False}, **kw)


def jsonl(path, rows, extra=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows) + extra)


def tree(root):
    out = {}
    for d, _, files in os.walk(root):
        if os.sep + ".git" in d + os.sep:
            continue
        for n in files:
            p = os.path.join(d, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, root)] = hashlib.sha256(f.read()).hexdigest()
    return out


class World(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.home = os.path.join(self.tmp, "home")
        self.records = os.path.join(self.home, "records")
        os.makedirs(self.records)
        self.env = {paths.ENV_ENGINE_HOME: self.home, "HOME": self.tmp, "PATH": os.environ.get("PATH", "")}
        self.mem = os.path.join(self.repo, ".claude", "guild", "memory")

    def memory(self):
        old = gt("2026-11-01T00:00:00Z", summary="moved")
        jsonl(os.path.join(self.mem, "consolidated.jsonl"), [dict(old, consolidated_by="evolve #3", resolution="r")])
        jsonl(os.path.join(self.mem, "ground-truth.jsonl"),
              [gt("2026-11-20T00:00:00Z", summary="release notes missing"),
               gt("2026-11-21T00:00:00Z", kind="verify-gap", issue=None, summary="runner red"),
               old, gt("2026-11-22T00:00:00Z", kind="accepted-risk", summary="contrast")], extra="not json\n")

    def collect(self, **kw):
        kw.setdefault("use_github", False)
        return evolvesig.collect(REPO, self.repo, self.env, **kw)


class Memory(World):
    def test_each_entry_is_a_signal_with_a_stable_id_and_its_line(self):
        self.memory()
        rep = self.collect()
        open_ = {s["summary"]: s for s in rep["signals"] if s["source"] == "ground-truth"}
        self.assertEqual(set(open_), {"release notes missing", "runner red", "contrast"})
        s = open_["release notes missing"]
        self.assertEqual((s["kind"], s["issue"], s["step"], s["surprise"]), ("correction", 5, "review", True))
        self.assertRegex(s["id"], r"\Agt:[0-9a-f]{16}\Z")
        self.assertEqual(s["links"], [os.path.join(self.mem, "ground-truth.jsonl") + ":1",
                                      "https://github.com/acme/app/issues/5"])
        self.assertEqual(open_["runner red"]["links"], [os.path.join(self.mem, "ground-truth.jsonl") + ":2"])
        self.assertEqual(self.collect()["signals"][0]["id"], rep["signals"][0]["id"])      # stable across runs
        self.assertEqual(rep["sources"]["ground-truth"], {"status": "read", "why": None, "lines": 4, "broken": 1,
                                                          "signals": 4})

    def test_an_entry_an_earlier_evolve_moved_is_processed_by_its_own_fields(self):
        self.memory()
        rep = self.collect()
        moved = [p for p in rep["processed"] if p["processed"] == "consolidated"]
        self.assertEqual(len(moved), 2)                       # the consolidated line + the same entry left in ground-truth
        self.assertEqual(len({p["id"] for p in moved}), 1)
        self.assertEqual(rep["counts"]["correction"], {"open": 1, "processed": 2})
        self.assertEqual(rep["counts"]["accepted-risk"], {"open": 1, "processed": 0})

    def test_no_memory_is_none_not_zero(self):
        rep = self.collect()
        self.assertEqual(rep["sources"]["ground-truth"]["status"], "missing")
        self.assertEqual(rep["sources"]["consolidated"]["status"], "missing")
        self.assertIn("없음", evolvesig.to_markdown(rep))

    def test_since_keeps_the_later_signals(self):
        self.memory()
        rep = self.collect(since="2026-11-21")
        self.assertEqual(sorted(s["summary"] for s in rep["signals"]), ["contrast", "runner red"])


class Consumed(World):
    def test_an_id_in_consumed_jsonl_is_processed_and_a_bad_line_is_counted(self):
        self.memory()
        first = self.collect()
        target = [s for s in first["signals"] if s["summary"] == "contrast"][0]["id"]
        jsonl(evolvesig.consumed_path(self.home, REPO), [{"id": target, "at": "2026-12-04T00:00:00Z", "by": "evolve #4"},
                                                         {"no": "id"}])
        rep = self.collect()
        self.assertNotIn(target, [s["id"] for s in rep["signals"]])
        self.assertIn({"id": target, "kind": "accepted-risk", "source": "ground-truth", "issue": 5,
                       "processed": "consumed"}, rep["processed"])
        self.assertEqual((rep["consumed"]["ids"], rep["consumed"]["broken"], rep["consumed"]["status"]), (1, 1, "read"))
        self.assertEqual(rep["consumed"]["path"],
                         os.path.join(os.path.realpath(self.home), "evolve", "acme", "app", "consumed.jsonl"))

    def test_no_consumed_file_is_missing(self):
        self.assertEqual(self.collect()["consumed"]["status"], "missing")


class GateFirings(World):
    def test_the_gate_reader_pairs_off_the_double_rows_and_each_row_is_a_signal(self):
        jsonl(os.path.join(self.mem, "gate-firings.jsonl"), [
            {"ts": "2026-11-20T00:00:00Z", "rule": "verification", "action": "block", "file": "assertion-drop",
             "mode": "pre-tool-use"},
            {"ts": "2026-11-20T00:00:01Z", "rule": "verification", "action": "block", "file": "assertion-drop",
             "mode": "git-hook"},
            {"ts": "2026-11-21T00:00:00Z", "rule": "secret", "action": "block", "file": "lib/a.dart",
             "mode": "git-hook"},
            {"ts": "2026-11-21T00:00:00Z", "rule": "secret", "action": "block", "file": "lib/a.dart",
             "mode": "git-hook"}])
        rep = self.collect()
        g = [s for s in rep["signals"] if s["kind"] == "gate-firing"]
        self.assertEqual(len(g), 3)                                     # the legacy pre-tool-use row paired off
        self.assertEqual(rep["gate_rules"], {"verification": {"block": 1}, "secret": {"block": 2}})
        ids = sorted(s["id"] for s in g)
        self.assertEqual(len(set(ids)), 3)
        self.assertTrue(any(i.endswith("#2") for i in ids))             # the same row twice: two firings
        self.assertEqual(rep["sources"]["gate-firings"]["status"], "read")

    def test_no_log_is_nolog_and_a_failed_reader_is_none(self):
        self.assertEqual(self.collect()["sources"]["gate-firings"]["status"], "missing")

        def broken(*a, **kw):
            return subprocess.CompletedProcess(a, 3, "", "boom")
        rep = self.collect(run=broken)
        self.assertEqual(rep["sources"]["gate-firings"]["status"], "failed")
        self.assertIn("boom", rep["sources"]["gate-firings"]["why"])


class Digest(World):
    def write(self, lines):
        jsonl(paths.digest_file(self.home, REPO), lines)

    def test_scan_engine_s_table_is_read_with_its_ids(self):
        l1 = issue_line(4, "2026-11-20T00:00:00Z", human_answers=[answer("rerun", "implement", "2026-11-19T00:00:00Z")],
                        stop={"status": "needs_human", "reason": "base-red", "step": "verify", "detail": None,
                              "escalate_reason": None, "leader_failed": None})
        bad = issue_line(6, "2026-11-20T00:00:00Z", incident="engine-error-abc")
        self.write([l1, bad])
        rep = self.collect()
        d = {s["id"]: s for s in rep["signals"] if s["source"] == "digest"}
        self.assertEqual(set(d), {"digest:correction:4:implement", "digest:friction:4:verify"})
        self.assertEqual(d["digest:correction:4:implement"]["count"], 1)
        self.assertEqual(rep["sources"]["digest"]["excluded_incident_lines"], 1)

    def test_no_ledger_is_missing(self):
        self.assertEqual(self.collect()["sources"]["digest"]["status"], "missing")


class Records(World):
    def test_a_leader_rerun_after_a_pr_review_and_every_classified_stop(self):
        write_issue(self.records, 20, pr_log(number=70, review=True), {})
        rep = self.collect()
        rr = [s for s in rep["signals"] if s["kind"] == "pr-review-rerun"]
        self.assertEqual(len(rr), 1)
        self.assertEqual((rr[0]["id"], rr[0]["issue"], rr[0]["step"]), ("rerun:20:2026-12-02T09:01:00Z:pr-review", 20,
                                                                         "pr"))
        self.assertIn("https://github.com/acme/app/pull/70", rr[0]["links"])
        stops = [s for s in rep["signals"] if s["kind"] == "stop"]
        self.assertEqual(len(stops), 1)
        st = stops[0]
        self.assertEqual((st["code"], st["to"]), ("pr-review", "needs_leader"))
        want = measure.classify({"code": "pr-review", "to": "needs_leader"}, measure.load_classes())
        self.assertEqual((st["stop_class"], st["basis"]), want[:2])
        self.assertEqual(rep["sources"]["records"]["issues"], 1)

    def test_a_human_answer_is_not_a_leader_rerun(self):
        write_issue(self.records, 21, pr_log(number=71, answer=True), {})
        self.assertEqual([s for s in self.collect()["signals"] if s["kind"].endswith("-rerun")], [])

    def test_no_records_is_missing_and_github_is_skipped(self):
        shutil.rmtree(self.records)
        rep = self.collect(use_github=True, make_gh=lambda r: self.fail("no gh without records"))
        self.assertEqual(rep["sources"]["records"]["status"], "missing")
        self.assertEqual(rep["sources"]["github"]["status"], "skipped")


class GitHub(World):
    def setUp(self):
        super().setUp()
        merged = {"state": "closed", "created_at": "2026-12-01T12:00:05Z", "merged_at": "2026-12-01T14:00:05Z"}
        write_issue(self.records, 20, pr_log(number=70), {})
        write_issue(self.records, 21, pr_log(number=71), {})
        self.prs = {
            70: {"pr": merged, "commits": BASE_COMMITS},
            71: {"pr": merged, "reviews": [review(1, "CHANGES_REQUESTED", "2026-12-01T13:00:00Z", body="rename it")],
                 "comments": [{"id": 5, "author_association": "OWNER", "body": "use the token", "created_at":
                               "2026-12-01T13:00:00Z", "path": "lib/a.dart", "user": {"login": "owner"}}],
                 "issue-comments": [{"id": 9, "author_association": "MEMBER", "body": "<!-- guild:work-log -->\nx",
                                     "created_at": "2026-12-01T13:10:00Z", "user": {"login": "m"}}],
                 "commits": BASE_COMMITS + [commit("c", "b", date="2026-12-01T13:30:00Z")],
                 "files": {sha("c"): ["lib/a.dart"]}}}

    def test_review_fix_and_each_person_s_item_with_a_link(self):
        gh = FakeGh(self.prs)
        rep = self.collect(use_github=True, make_gh=lambda r: gh)
        fix = [s for s in rep["signals"] if s["kind"] == "review-fix"]
        self.assertEqual([(s["id"], s["issue"], s["pr"]) for s in fix], [("review-fix:71", 21, 71)])
        items = {s["id"]: s for s in rep["signals"] if s["kind"] == "review-item"}
        self.assertEqual(set(items), {"review-item:71:review:1", "review-item:71:review-comment:5"})
        self.assertEqual(items["review-item:71:review-comment:5"]["links"],
                         ["https://github.com/acme/app/pull/71#discussion_r5"])
        self.assertEqual(items["review-item:71:review:1"]["links"],
                         ["https://github.com/acme/app/pull/71#pullrequestreview-1"])
        self.assertEqual((items["review-item:71:review-comment:5"]["body"],
                          items["review-item:71:review-comment:5"]["path"]), ("use the token", "lib/a.dart"))
        self.assertEqual(rep["sources"]["github"]["status"], "read")
        self.assertEqual(rep["github"]["calls_max"], evolvesig.GH_CALLS_MAX)
        for args, _ in gh.calls:                                          # read calls only
            self.assertNotIn("POST", args)
            self.assertNotIn("PATCH", args)

    def test_a_failed_gh_is_none_never_an_exception(self):
        gh = FakeGh(self.prs, fail={(70, "pr"), (70, "reviews"), (71, "reviews")})
        rep = self.collect(use_github=True, make_gh=lambda r: gh)
        self.assertEqual([s["kind"] for s in rep["signals"] if s["source"] == "github"], ["review-fix"])
        self.assertEqual(rep["sources"]["github"]["status"], "failed")       # no PR's review items answered
        self.assertEqual({(u["pr"], u["part"]) for u in rep["sources"]["github"]["unanswered"]},
                         {(70, "pr"), (70, "items"), (71, "items")})

        def no_gh(repo):
            raise github.GhError("'gh' not found on PATH")
        rep = self.collect(use_github=True, make_gh=no_gh)
        self.assertEqual(rep["sources"]["github"]["status"], "failed")
        self.assertIn("없음", evolvesig.to_markdown(rep))

    def test_the_call_limit_stops_reading(self):
        gh = FakeGh(self.prs)
        rep = self.collect(use_github=True, make_gh=lambda r: gh, budget=measure.GhBudget(calls=3, seconds=60))
        self.assertEqual(len(gh.calls), 3)
        self.assertTrue(rep["github"]["skipped"])

    def test_no_github_reads_nothing(self):
        rep = self.collect(use_github=False, make_gh=lambda r: self.fail("gh used"))
        self.assertEqual(rep["sources"]["github"], {"status": "skipped", "why": "--no-github", "signals": 0})


class Cli(World):
    def run_cli(self, *argv):
        out = io.StringIO()
        rc = cli.main(["evolve", "signals", "--repo", REPO, *argv], environ=self.env, out=out)
        return rc, out.getvalue()

    def test_json_and_md_files_and_the_counts_on_stdout(self):
        self.memory()
        write_issue(self.records, 20, pr_log(number=70, review=True), {})
        before = tree(self.repo)
        j, m = os.path.join(self.tmp, "out", "s.json"), os.path.join(self.tmp, "out", "s.md")
        rc, text = self.run_cli("--repo-dir", self.repo, "--no-github", "--json", j, "--md", m)
        self.assertEqual(rc, 0, text)
        self.assertIn("evolve signals acme/app: open", text)
        with open(j, encoding="utf-8") as f:
            rep = json.load(f)
        self.assertEqual(rep["format"], 1)
        self.assertEqual(rep["counts"]["pr-review-rerun"], {"open": 1, "processed": 0})
        with open(m, encoding="utf-8") as f:
            md = f.read()
        self.assertIn("| pr-review-rerun | 1 | 0 | 1 |", md)
        self.assertNotIn("release notes missing", md)                     # counts only, no bodies
        after = tree(self.repo)
        lock = os.path.join(".claude", "guild", "memory", "gate-firings.lock")
        self.assertEqual({k: v for k, v in after.items() if k != lock}, before)   # read only (the gate's lock aside)

    def test_json_to_stdout(self):
        rc, text = self.run_cli("--repo-dir", self.repo, "--no-github", "--json", "-")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(text)["repo"], REPO)

    def test_an_output_inside_the_repository_or_the_records_is_refused(self):
        for p in (os.path.join(self.repo, "x.json"), os.path.join(self.records, "x.json")):
            rc, text = self.run_cli("--repo-dir", self.repo, "--no-github", "--json", p)
            self.assertEqual(rc, cli.EXIT_REFUSED, text)
            self.assertFalse(os.path.exists(p))

    def test_bad_arguments(self):
        self.assertEqual(self.run_cli("--repo-dir", os.path.join(self.tmp, "nope"), "--no-github")[0], cli.EXIT_REFUSED)
        self.assertEqual(self.run_cli("--repo-dir", self.repo, "--since", "12-04", "--no-github")[0], cli.EXIT_REFUSED)
        self.assertEqual(self.run_cli("--no-github")[0], cli.EXIT_USAGE)


class Document(unittest.TestCase):
    """commands/engine/evolve.md: its call parses, and it names every option and kind."""

    def test_the_documented_call_parses_and_every_option_is_named(self):
        with open(DOC, encoding="utf-8") as f:
            text = f.read()
        calls = re.findall(r"^python3 -I <<SKILL_DIR>>/engine/engine\.py (evolve signals .+)$", text, re.M)
        self.assertEqual(len(calls), 1)
        fill = {"OWNER/REPO": REPO, "REPO_ROOT": "/x"}
        args = cli.build_parser().parse_args([fill.get(a, a) for a in calls[0].split()])
        self.assertEqual((args.command, args.action, args.json), ("evolve", "signals", "-"))
        sub = cli.build_parser()._subparsers._group_actions[0].choices["evolve"]._subparsers._group_actions[0]
        for a in sub.choices["signals"]._actions:
            for o in a.option_strings:
                if o.startswith("--") and o != "--help":
                    self.assertIn(o, text)
        for kind in ("gate-firing", "pr-review-rerun", "comment-rerun", "stop", "review-fix", "review-item",
                     "consumed.jsonl", "consolidated"):
            self.assertIn(kind, text)
        self.assertIn(str(evolvesig.GH_CALLS_MAX), text)
        self.assertIn(str(evolvesig.GH_TIME_S), text)


class Aftermath(unittest.TestCase):
    """1.3.0 V13: features.evolve-aftermath (off by default) adds the `aftermath` source — the engine's merged PRs a
    follow-up fix or a revert came to; off, no such source and the report is as before."""

    def world(self, on):
        return evolvesig.collect(REPO, *self.make(on), use_github=False)

    def make(self, on):
        """(repository folder, environment) of a repository whose engine PR #10 a fix (#12) came to; records under
        the engine home."""
        from tests.helpers.gitrepo import GitRepo
        from tests.test_aftermath import commit_at
        from tests.test_evalset import make_issue
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        cfg = {"format": 1, "commands": {"test": {"cmd": "true"}}}
        if on is not None:
            cfg["features"] = {"evolve-aftermath": on}
        r = GitRepo.create(tmp, name="app", files={"README.md": "a\n", ".claude/guild/config.json": json.dumps(cfg)},
                           with_remote=False)
        r.write("src/quiz.py", "def quiz():\n    return 1\n")
        engine = commit_at(r, "feat: quiz (#10)", "2026-10-01")
        r.write("src/quiz.py", "def quiz():\n    return 2\n")
        commit_at(r, "fix: quiz (#12)", "2026-10-05")
        home = os.path.join(tmp, "home")
        records = os.path.join(home, "records")
        d = make_issue(records, REPO, 7, r.path, engine, engine, "0" * 40)
        with open(os.path.join(d, "log.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"format": 1, "ts": "2026-10-01T00:00:00Z", "issue": 7, "who": "engine",
                                "event": "pr-created", "data": {"number": 10}}) + "\n")
        env = dict(r.env, **{paths.ENV_ENGINE_HOME: home, "HOME": tmp})
        return r.path, env

    def test_on_gives_the_fix_signal(self):
        rep = self.world(True)
        self.assertEqual(rep["sources"]["aftermath"]["status"], "read")
        sig = [s for s in rep["signals"] if s["source"] == "aftermath"]
        self.assertEqual([(s["kind"], s["issue"], s["pr"], s["fix_pr"]) for s in sig], [("post-merge-fix", 7, 10, 12)])
        self.assertTrue(sig[0]["id"].startswith("aftermath:fix:10:"))
        self.assertIn("https://github.com/acme/app/pull/12", sig[0]["links"])
        self.assertIn("| aftermath | 읽음 | 1 |", evolvesig.to_markdown(rep))

    def test_an_applied_proposal_marks_it_consumed(self):
        """1.4.0 merge 3: `evolve pr` marks an aftermath: id consumed (evolvepr.SIGNAL_PREFIXES was 1.2.0's list and
        missed it) — the next report has it processed and `open` one less, which a flow's evolve_due counts."""
        from gxengine import evolvepr
        repo_dir, env = self.make(True)
        rep = evolvesig.collect(REPO, repo_dir, env, use_github=False)
        sid = next(s["id"] for s in rep["signals"] if s["source"] == "aftermath")
        home = env[paths.ENV_ENGINE_HOME]
        self.assertEqual(evolvepr.mark_consumed(home, REPO, 1, 5, [{"id": "p", "evidence": [sid]}], {}), 1)
        again = evolvesig.collect(REPO, repo_dir, env, use_github=False)
        self.assertEqual(again["open"], rep["open"] - 1)
        self.assertEqual([(p["id"], p["processed"]) for p in again["processed"] if p["source"] == "aftermath"],
                         [(sid, evolvesig.CONSUMED)])

    def test_off_or_absent_has_no_such_source(self):
        for on in (False, None):
            with self.subTest(on=on):
                rep = self.world(on)
                self.assertNotIn("aftermath", rep["sources"])
                self.assertEqual(sorted(rep["sources"]), sorted(evolvesig.SOURCES))
                self.assertNotIn("aftermath", evolvesig.to_markdown(rep))
                self.assertFalse([s for s in rep["signals"] if s["source"] == "aftermath"])


class Knowledge(World):
    """1.3.0 K1-9: `knowledge-repeat` — only with features.knowledge in the repository's settings."""

    def store(self):
        from gxengine import knowledge as K
        src = {"type": "discovery", "ref": "1/x", "at": None}

        def mk(text, issue, trust="role", state="live", kind="discovery"):
            it = K.make_item(kind, text, issue=issue, source=src, anchors=[{"path": "lib/a.dart"}], trust=trust,
                             at=f"2026-12-0{issue}T00:00:00Z", state=state)
            return it
        three = [mk("the same pitfall again", n) for n in (1, 2, 3)]
        two = [mk("seen twice", n) for n in (1, 2)]
        stale = [mk("stale three", n, state="stale") for n in (1, 2, 3)]
        curated = [mk("curated three", n, trust="curated", kind="fact") for n in (1, 2, 3)]
        for batch in (three, two, stale, curated):
            for it in batch:
                K.record(self.home, REPO, [it])
        return three[0]["id"]

    def write(self, on):
        p = os.path.join(self.repo, ".claude", "guild", "config.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"features": {"knowledge": on}}, f)

    def switch(self, on):
        """The settings committed on the repository's line, as features.evolve-aftermath's (merge 4)."""
        self.write(on)
        git = ["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(git + ["add", ".claude/guild/config.json"], check=True)
        subprocess.run(git + ["commit", "-q", "--no-verify", "-m", f"knowledge {on}"], check=True)

    def test_off_no_source_and_the_report_of_before(self):
        self.store()
        rep = self.collect()
        self.assertNotIn("knowledge", rep["sources"])
        self.assertNotIn("knowledge", evolvesig.to_markdown(rep))
        self.switch(False)
        self.assertNotIn("knowledge", self.collect()["sources"])

    def test_on_three_issues_live_and_not_curated(self):
        item = self.store()
        self.switch(True)
        rep = self.collect()
        got = [s for s in rep["signals"] if s["source"] == "knowledge"]
        self.assertEqual([s["id"] for s in got], [f"knowledge:{item}:3"])
        self.assertEqual((got[0]["kind"], got[0]["count"], got[0]["issues"]), ("knowledge-repeat", 3, [1, 2, 3]))
        self.assertEqual(rep["sources"]["knowledge"]["signals"], 1)
        self.assertIn("| knowledge |", evolvesig.to_markdown(rep))
        self.assertIn("knowledge read", evolvesig.to_text(rep))

    def test_on_without_a_store(self):
        self.switch(True)
        self.assertEqual(self.collect()["sources"]["knowledge"]["status"], evolvesig.MISSING)

    def test_the_working_folder_file_does_not_count(self):
        """1.3.0 merge 4: the switch is read on the default line, never in the working folder's file — as
        features.evolve-aftermath (switch_on)."""
        self.store()
        self.write(True)                                     # not committed: no commit at all yet
        self.assertNotIn("knowledge", self.collect()["sources"])
        self.switch(False)
        self.write(True)                                     # committed off, the working folder says on
        self.assertNotIn("knowledge", self.collect()["sources"])
        self.switch(True)
        self.write(False)                                    # committed on, the working folder says off
        self.assertEqual(self.collect()["sources"]["knowledge"]["status"], evolvesig.READ)


class Contracts(World):
    """1.4.0 P14: the `contracts` source — only with features.repo-contracts in the settings on the repository's
    line: its overrides that are stale / redundant / unknown-target / invalid there, and the ones that reached nothing
    in the last Issues (records)."""

    def commit(self, on, entries=None):
        from gxengine import overrides as O
        p = os.path.join(self.repo, ".claude", "guild", "config.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"features": {"repo-contracts": on}}, f)
        if entries is not None:
            os.makedirs(os.path.join(self.repo, O.CONTRACTS_DIR, "text"), exist_ok=True)
            with open(os.path.join(self.repo, O.MANIFEST_PATH), "w", encoding="utf-8") as f:
                json.dump({"format": 1, "entries": entries}, f)
        git = ["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ["commit", "-q", "--no-verify", "-m", f"contracts {on}"], check=True)

    def entries(self):
        from gxengine import overrides as O
        cur = lambda t: {"plugin": "1.4.0", "sha256": O.plugin_sha(t)}
        return [{"id": "ov-1", "target": "step:design.reads", "op": "add", "value": ["docs/a.md"],
                 "against": {"plugin": "1.3.0", "sha256": "0" * 64}, "why": "w", "by": "evolve #1"},
                {"id": "ov-2", "target": "limit:followups", "op": "set", "value": O.plugin_value("limit:followups"),
                 "against": cur("limit:followups"), "why": "w", "by": "evolve #1"},
                {"id": "ov-3", "target": "step:qa.reads", "op": "add", "value": ["docs/q.md"],
                 "against": cur("step:qa.reads"), "why": "w", "by": "evolve #1"}]

    def test_off_no_source(self):
        self.commit(False, self.entries())
        rep = self.collect()
        self.assertNotIn("contracts", rep["sources"])
        self.assertFalse([s for s in rep["signals"] if s["source"] == "contracts"])

    def test_on_the_verdicts_and_the_unreached(self):
        from tests.test_overrides import records_with
        self.commit(True, self.entries())
        issues = [(n, f"2026-12-{n:02d}T00:00:00Z", ["ov-1", "ov-3"], [("design", ["ov-1"], None)]) for n in range(1, 11)]
        records_with(self.records, REPO, issues)
        rep = self.collect()
        got = {s["kind"]: s for s in rep["signals"] if s["source"] == "contracts"}
        self.assertEqual(set(got), {"override-stale", "override-redundant", "override-unreached"})
        self.assertEqual(got["override-stale"]["entry"], "ov-1")
        self.assertEqual(got["override-redundant"]["entry"], "ov-2")
        self.assertEqual(got["override-unreached"]["entry"], "ov-3")
        self.assertRegex(got["override-unreached"]["id"], r"\Acontracts:unreached:ov-3:[0-9a-f]{12}\Z")
        self.assertEqual(rep["sources"]["contracts"]["status"], evolvesig.READ)
        from gxengine import schema as S
        prop = {"id": "x", "kind": "engine", "summary": "s", "evidence": [got["override-unreached"]["id"]]}
        self.assertTrue(S.is_valid(prop, "evolve-proposal"), "a proposal may cite the signal")

    def test_on_without_a_file(self):
        self.commit(True)
        self.assertEqual(self.collect()["sources"]["contracts"]["status"], evolvesig.MISSING)


class Method(World):
    """1.4.0 merge 2 H1-10: the method-stats, health and health-rejected sources — only with features.evolve-method
    (and repo-contracts, which it requires) on the repository's line; engine-level statistics give no signal."""

    def commit(self, features):
        p = os.path.join(self.repo, ".claude", "guild", "config.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"features": features}, f)
        git = ["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ["commit", "-q", "--no-verify", "-m", "settings"], check=True)

    @staticmethod
    def report(records, repos=None):
        def row(step, flags, level=()):
            return {"template": "feature", "step": step, "issues": 9, "retry_share": 0.9, "cost_share": 0.1,
                    "effect": 0.0, "rule_drops": {"issues": 0, "saved": 0, "missed": 0}, "escapes": 4,
                    "escape_prefixes": {"lib/board": 3}, "flags": list(flags), "engine_level": list(level),
                    "apply": {f: ("engine" if f in level else {"drop-candidate": "p1-unsupported",
                                                               "add-candidate": "p1-override",
                                                               "retry-high": None}[f]) for f in flags
                              if f != "sample-short"}}
        return {"today": "2026-12-09", "engine_level": [["feature", "ac-format", "retry-high"]], "repos": {REPO: {
            "steps": [row("review-tests", ["add-candidate"]), row("review-design", ["drop-candidate"]),
                      row("ac-format", ["retry-high"], level=["retry-high"]), row("qa", ["sample-short"])],
            "template_candidates": [{"name": "data migration", "issues": [3, 5, 8]}]}}}

    def health_snapshots(self):
        from gxengine import health, healthscan
        rule = health.load_rule()
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests", "fixtures",
                               "contracts", "health-snapshot.example.json"), encoding="utf-8") as f:
            snap = json.load(f)
        for i, (day, cycles) in enumerate((("2026-10-01", 0), ("2026-10-20", 0), ("2026-12-09", 3))):
            s = json.loads(json.dumps(snap))
            s.update(sha=f"{i:x}" * 40, date=day, scanned_at=day + "T00:00:00Z", repo=REPO)
            s["totals"]["import_cycles"] = cycles
            healthscan.save(self.home, REPO, s, rule)

    def ledger(self):
        from gxengine import evolveissues as EI
        EI.append(self.home, REPO, {"event": "created", "issue": 31, "fp": "a" * 12, "run": None, "kind": "health",
                                    "goals": [], "evidence": [], "title": "t", "at": "2026-12-01T00:00:00Z",
                                    "state": "open", "path": "lib/a.dart"})
        EI.append(self.home, REPO, {"event": "state", "issue": 31, "state": "declined", "at": "2026-12-05T00:00:00Z",
                                    "closed_at": "2026-12-05T00:00:00Z", "state_reason": "not_planned"})

    def test_off_no_sources(self):
        for features in ({}, {"evolve-method": True}):          # alone: repo-contracts is required
            with self.subTest(features=features):
                self.commit(features)
                rep = self.collect(method_report=self.report)
                self.assertFalse({"method-stats", "health", "health-rejected"} & set(rep["sources"]))

    def test_on_the_signals(self):
        self.commit({"evolve-method": True, "repo-contracts": True})
        self.health_snapshots()
        self.ledger()
        rep = self.collect(method_report=self.report)
        got = {s["id"]: s for s in rep["signals"] if s["source"] in ("method-stats", "health", "health-rejected")}
        self.assertEqual(sorted(got), sorted([
            "method:feature:review-tests:add-candidate", "method:feature:review-design:drop-candidate",
            "method:new-template:data-migration:template-candidate", "health:.:import_cycles:" + "2" * 12,
            "health-rejected:31"]))
        self.assertEqual(got["method:feature:review-tests:add-candidate"]["apply"], "p1-override")
        self.assertEqual(got["method:feature:review-design:drop-candidate"]["apply"], "p1-unsupported")
        self.assertEqual(got["health-rejected:31"]["path"], "lib/a.dart")
        self.assertEqual(rep["sources"]["method-stats"]["status"], evolvesig.READ)
        from gxengine import schema as S
        for sid in got:
            prop = {"id": "x", "kind": "engine", "summary": "s", "evidence": [sid]}
            self.assertTrue(S.is_valid(prop, "evolve-proposal"), sid)

    def test_no_snapshot_no_ledger(self):
        self.commit({"evolve-method": True, "repo-contracts": True})
        rep = self.collect(method_report=self.report)
        self.assertEqual((rep["sources"]["health"]["status"], rep["sources"]["health-rejected"]["status"]),
                         (evolvesig.MISSING, evolvesig.MISSING))


if __name__ == "__main__":
    unittest.main()
