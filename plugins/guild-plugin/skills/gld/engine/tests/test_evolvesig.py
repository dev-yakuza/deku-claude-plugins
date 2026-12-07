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


if __name__ == "__main__":
    unittest.main()
