"""1.4.0 G1 W1: watch — signatures, classes and the raise condition (design v140/g1-goal-watch-design.md §3.1)."""

import io
import json
import os
import shutil
import tempfile
import unittest

from gxengine import cli, measure, schema, watch as W, watchrun as R

FIX = [{"id": "E1", "signature": "escalate:env-problem @ done-gate", "kind": "suspect",
        "fixed_in": {"version": "1.0.0-exp.3", "commit": "6757d26"}},
       {"id": "S1", "signature": "silent @ x", "kind": "silent", "fixed_in": {"version": "1.0.0", "commit": "a"}}]


def occ(kind, where, repo="o/a", at="2026-12-01T00:00:00Z", evidence=None, **kw):
    return dict(kind=kind, where=where, repo=repo, at=at, evidence=evidence or f"{kind}:{repo}:{at}", **kw)


class Table(unittest.TestCase):
    def test_every_stop_class_of_metrics_has_a_row(self):
        t = W.load_table()
        self.assertEqual(set(t["stop_kinds"]), set(measure.load_classes()["classes"]))

    def test_classes_follow_the_design(self):
        t = W.load_table()
        self.assertEqual(W.stop_kind("env", t), "repo-env")
        self.assertEqual(W.stop_kind("rule-candidate", t), "rule-friction")
        self.assertEqual(W.stop_kind("absolute-line", t), "rule-friction")
        self.assertEqual(W.stop_kind("machine", t), "engine-stop")
        self.assertEqual(W.stop_kind("tier3-leader-claim", t), "human-judgment")
        self.assertIsNone(W.stop_kind("gate", t))
        self.assertFalse(t["kinds"]["human-judgment"]["raise"])
        self.assertEqual({k for k, r in t["kinds"].items() if r["per_repo"]},
                         {"repo-env", "post-merge-fix", "knowledge-lag"})
        self.assertEqual(t["thresholds"]["min_count"], 2)

    def test_the_kinds_are_the_schema_s(self):
        sch = schema.load_schema("watch-finding")
        self.assertEqual(set(sch["properties"]["kind"]["enum"]), set(W.load_table()["kinds"]))
        self.assertEqual(set(sch["properties"]["status"]["enum"]), set(W.STATUSES))


class Signatures(unittest.TestCase):
    def test_two_repositories_one_finding_unless_per_repo(self):
        g = W.group([occ("engine-stop", "engine-error @ verify", "o/a"), occ("engine-stop", "engine-error @ verify", "o/b")])
        self.assertEqual(len(g), 1)
        f = next(iter(g.values()))
        self.assertEqual((f["count"], f["repos"]), (2, ["o/a", "o/b"]))
        g = W.group([occ("repo-env", "base-red @ verify", "o/a"), occ("repo-env", "base-red @ verify", "o/b")])
        self.assertEqual(len(g), 2)

    def test_the_id_is_fixed_and_blanks_do_not_move_it(self):
        a = W.signature("engine-stop", "engine-error  @ verify")
        self.assertEqual(a, W.signature("engine-stop", " engine-error @ verify "))
        self.assertRegex(W.finding_id(a), W.ID_RE)
        self.assertNotEqual(a, W.signature("rule-friction", "engine-error @ verify"))

    def test_evidence_kept_first_and_last(self):
        g = W.group([occ("engine-stop", "x @ y", at=f"2026-12-01T00:00:{i:02d}Z", evidence=f"e{i}") for i in range(60)])
        f = next(iter(g.values()))
        self.assertEqual((f["count"], len(f["evidence"]), f["evidence"][0], f["evidence"][-1]), (60, 50, "e0", "e59"))
        self.assertEqual((f["first"], f["last"]), ("2026-12-01T00:00:00Z", "2026-12-01T00:00:59Z"))


class Raise(unittest.TestCase):
    def status(self, occs, handling=()):
        f = next(iter(W.group(occs, FIX).values()))
        return W.status_of(f, handling)

    def test_two_occurrences(self):
        self.assertEqual(self.status([occ("engine-stop", "a @ b")])[0], W.WATCHING)
        self.assertEqual(self.status([occ("engine-stop", "a @ b"), occ("engine-stop", "a @ b", at="2026-12-02")])[0],
                         W.RAISED)

    def test_only_after_the_fix(self):
        where = "escalate:env-problem @ done-gate"
        old = [occ("engine-suspect", where, version="1.0.0-exp.1"), occ("engine-suspect", where, version="0.99.0")]
        st, why = self.status(old)
        self.assertEqual(st, W.WATCHING)
        self.assertIn("E1", why)
        new = old + [occ("engine-suspect", where, version="1.0.0-exp.3"), occ("engine-suspect", where, version="1.3.0")]
        self.assertEqual(self.status(new)[0], W.RAISED)
        by_ids = [occ("engine-suspect", where, fixes=["E1"]), occ("engine-suspect", where, fixes=["E1", "E2"])]
        self.assertEqual(self.status(by_ids)[0], W.RAISED)
        self.assertEqual(self.status([occ("engine-suspect", where, fixes=[]), occ("engine-suspect", where)])[0],
                         W.WATCHING)

    def test_an_open_handling_holds_it(self):
        two = [occ("engine-stop", "a @ b"), occ("engine-stop", "a @ b", at="2026-12-02")]
        st, why = self.status(two, [{"kind": "experiment", "ref": "exp-1", "state": "open", "at": "t"}])
        self.assertEqual(st, W.HANDLED)
        self.assertIn("exp-1", why)
        self.assertEqual(self.status(two, [{"kind": "experiment", "ref": "exp-1", "state": "discarded", "at": "t"}])[0],
                         W.RAISED)

    def test_human_judgment_is_counted_only(self):
        st = self.status([occ("human-judgment", "plan-gate @ plan")] * 5)
        self.assertEqual(st[0], W.COUNT_ONLY)

    def test_an_unclassified_stop_makes_the_class_unknown(self):
        g = W.group([occ("engine-stop", "a @ b", stop_class="machine"),
                     occ("engine-stop", "a @ b", stop_class="unclassified")])
        self.assertEqual(next(iter(g.values()))["class"], "unknown")
        g = W.group([occ("engine-stop", "a @ b", stop_class="machine")])
        self.assertEqual(next(iter(g.values()))["class"], "guild")

    def test_versions_order_pre_releases_first(self):
        self.assertLess(W.version_key("1.0.0-exp.3"), W.version_key("1.0.0"))
        self.assertLess(W.version_key("1.0.0-exp.3"), W.version_key("1.0.0-exp.10"))
        self.assertLess(W.version_key("1.2.9"), W.version_key("1.3.0-dev.1"))
        self.assertIsNone(W.version_key("x"))


class Spikes(unittest.TestCase):
    def test_retry_needs_two_issues(self):
        one = [{"repo": "o/a", "issue": 1, "step": "implement", "attempts": 4, "at": "t"}]
        self.assertEqual(W.retry_occurrences(one), [])
        two = one + [{"repo": "o/b", "issue": 2, "step": "implement", "attempts": 3, "at": "t"},
                     {"repo": "o/b", "issue": 3, "step": "implement", "attempts": 2, "at": "t"}]
        got = W.retry_occurrences(two)
        self.assertEqual([o["evidence"] for o in got], ["issue:o/a#1:implement:4", "issue:o/b#2:implement:3"])
        self.assertEqual(len(W.group(got)), 1)

    def test_cost_against_the_repository_median(self):
        base = [{"repo": "o/a", "issue": n, "cost": 1.0, "day": "2026-12-01", "at": "t"} for n in range(1, 4)]
        spike = {"repo": "o/a", "issue": 9, "cost": 3.0, "day": "2026-12-05", "at": "t", "template": "feature"}
        got = W.cost_occurrences(base + [spike])
        self.assertEqual([o["evidence"] for o in got], ["issue:o/a#9:cost:3.0/1.0"])
        self.assertEqual(got[0]["where"], "feature")
        self.assertEqual(W.cost_occurrences(base[:2] + [spike]), [])          # fewer than 3 in the window
        old = [dict(b, day="2026-10-01") for b in base]
        self.assertEqual(W.cost_occurrences(old + [spike]), [])               # outside 30 days
        other = [dict(b, repo="o/b") for b in base]
        self.assertEqual(W.cost_occurrences(other + [spike]), [])             # another repository's median


class Finding(unittest.TestCase):
    def test_a_grouped_finding_with_its_status_is_schema_valid(self):
        f = next(iter(W.group([occ("engine-stop", "a @ b"), occ("engine-stop", "a @ b", repo="o/b")]).values()))
        f["status"], f["why"] = W.status_of(f)
        schema.validate(json.loads(json.dumps(W.public(f))), "watch-finding")
        self.assertEqual((f["_all"], f["_counted"]), (f["evidence"], f["evidence"]))


# --- W2: watch scan / list / show over a synthetic engine home -----------------------------------------------------

def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f)


def stop_line(ts, code, step, to="needs_human", reason=None):
    l = {"format": 1, "ts": ts, "who": "engine", "event": "stop", "step": step, "to": to, "code": code}
    if reason:
        l["data"] = {"recommendation": {"reason": reason}}
    return l


def issue(home, repo, n, stops=(), steps=(), cost=1.0, created="2026-12-01T09:00:00Z", version="1.3.0"):
    d = os.path.join(home, "records", *repo.split("/"), str(n))
    write_json(os.path.join(d, "state.json"), {
        "issue": n, "repo": repo, "plugin_version": version, "created_at": created, "updated_at": created,
        "totals": {"cost_usd": cost}, "steps": [{"id": s, "status": "done", "latest_attempt": a} for s, a in steps]})
    with open(os.path.join(d, "log.jsonl"), "w", encoding="utf-8") as f:
        f.write("".join(json.dumps(dict(l, issue=n)) + "\n" for l in stops))


def incident(home, slug, signature, kind, occs):
    write_json(os.path.join(home, "incidents", slug, "incident.json"), {
        "format": 1, "signature": signature, "slug": slug, "kind": kind, "first_seen": occs[0]["at"],
        "last_seen": occs[-1]["at"], "count": len(occs), "evidence": None,
        "occurrences": [dict({"n": i + 1, "recorded": o["at"], "tracker": None, "step": "done-gate",
                              "reason": "done-gate", "detail": None, "escalate_reason": "env-problem",
                              "leader_failed": None, "records": "/x", "note": None, "log": []}, **o)
                        for i, o in enumerate(occs)]})


class Scan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = os.path.join(self.tmp, "home")
        self.env = {"GLD_ENGINE_HOME": self.home, "HOME": self.tmp}

    def scan(self):
        return R.scan(self.env, now=1765000000)

    def cli(self, *argv):
        out = io.StringIO()
        return cli.main(["watch", *argv], environ=self.env, out=out), out.getvalue()

    def by_kind(self, rep, kind):
        return [f for f in rep["findings"] if f["kind"] == kind]

    def test_stops_of_two_repositories_make_one_engine_finding_and_two_env_findings(self):
        issue(self.home, "o/a", 1, [stop_line("2026-12-01T10:00:00Z", "output-format-twice", "implement"),
                                    stop_line("2026-12-01T11:00:00Z", "blocked", "verify", reason="env-problem")])
        issue(self.home, "o/b", 2, [stop_line("2026-12-02T10:00:00Z", "output-format-twice", "implement"),
                                    stop_line("2026-12-02T11:00:00Z", "blocked", "verify", reason="env-problem"),
                                    stop_line("2026-12-02T12:00:00Z", "not-reproduced", "reproduce"),
                                    stop_line("2026-12-02T13:00:00Z", "not-reproduced", "reproduce"),
                                    stop_line("2026-12-02T14:00:00Z", "plan-gate", "plan", to="needs_leader")])
        rep = self.scan()
        eng = self.by_kind(rep, "engine-stop")
        self.assertEqual(len(eng), 1)
        self.assertEqual((eng[0]["status"], eng[0]["repos"], eng[0]["where"]),
                         (W.RAISED, ["o/a", "o/b"], "output-format-twice @ implement"))
        env = self.by_kind(rep, "repo-env")
        self.assertEqual(sorted((f["repos"], f["status"]) for f in env), [(["o/a"], W.WATCHING), (["o/b"], W.WATCHING)])
        self.assertEqual([f["status"] for f in self.by_kind(rep, "human-judgment")], [W.COUNT_ONLY])
        self.assertEqual(rep["new"], [eng[0]["id"]])
        self.assertNotIn("gate", json.dumps([f["kind"] for f in rep["findings"]]))
        for f in rep["findings"]:
            schema.validate({k: f.get(k) for k in R.FINDING_KEYS}, "watch-finding")

    def test_an_incident_counts_after_its_fix_and_its_stop_is_not_counted_twice(self):
        sig = "escalate:env-problem @ done-gate"
        incident(self.home, "escalate-env-problem-done-gate-00000001", sig, "suspect", [
            {"at": "2026-12-01T10:00:00Z", "repo": "o/a", "issue": 1,
             "engine": {"version": "1.0.0-exp.1", "commit": None, "dirty": None, "fixes": []}},
            {"at": "2026-12-02T10:00:00Z", "repo": "o/a", "issue": 1,
             "engine": {"version": "1.3.0", "commit": None, "dirty": None, "fixes": ["E1", "E2"]}}])
        issue(self.home, "o/a", 1, [stop_line("2026-12-01T10:00:00Z", "done-gate", "done-gate", reason="env-problem"),
                                    stop_line("2026-12-02T10:00:00Z", "done-gate", "done-gate", reason="env-problem")])
        rep = self.scan()
        f = self.by_kind(rep, "engine-suspect")[0]
        fixes = [e["id"] for e in W.fixes_of(sig, R.incidentsmod.load_fixed())]
        self.assertEqual(fixes, ["E1", "E2"])                                # the shipped fixed-defects entries
        self.assertEqual((f["count"], f["counted"], f["fixes"], f["status"]), (2, 1, fixes, W.WATCHING))
        self.assertEqual(self.by_kind(rep, "repo-env"), [])                  # the two stops are the incident's

    def test_retry_and_cost_spikes(self):
        issue(self.home, "o/a", 1, steps=[("implement", 3), ("test", 1)], cost=1.0)
        issue(self.home, "o/b", 2, steps=[("implement", 4)], cost=1.0)
        for n in (3, 4, 5):
            issue(self.home, "o/a", n, cost=1.0, created="2026-12-02T09:00:00Z")
        issue(self.home, "o/a", 9, cost=5.0, created="2026-12-05T09:00:00Z")
        rep = self.scan()
        self.assertEqual([(f["where"], f["count"]) for f in self.by_kind(rep, "retry-spike")], [("implement", 2)])
        self.assertEqual([f["count"] for f in self.by_kind(rep, "cost-spike")], [1])

    def test_a_pruned_issue_is_read_from_the_digest(self):
        for n, ts in ((7, "2026-12-01T10:00:00Z"), (8, "2026-12-02T10:00:00Z")):
            line = {"format": 1, "kind": "issue", "issue": n, "repo": "o/a", "at": ts, "key": f"needs_human@{ts}",
                    "plugin_version": "1.3.0", "outcome": "needs_human", "cost": {"total": 1.0},
                    "steps": [{"id": "lint", "attempts": 3}], "template": "bug",
                    "stop": {"status": "needs_human", "reason": "session-limit", "step": "lint", "detail": None,
                             "escalate_reason": None, "leader_failed": None}}
            p = os.path.join(self.home, "records", "o", "a", "digest.jsonl")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")
        rep = self.scan()
        self.assertEqual([(f["where"], f["count"]) for f in self.by_kind(rep, "engine-stop")],
                         [("session-limit @ lint", 2)])
        self.assertEqual([(f["where"], f["count"]) for f in self.by_kind(rep, "retry-spike")], [("lint", 2)])

    def test_the_engine_proposals_box_across_repositories(self):
        for repo in ("o/a", "o/b"):
            p = os.path.join(self.home, "proposals", *repo.split("/"), "2026-12-04-evolve-3.md")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                f.write("# evolve\n\n## engine-same-theme\ntext\n- stop:1 — link\n")
        rep = self.scan()
        f = self.by_kind(rep, "engine-proposal")[0]
        self.assertEqual((f["where"], f["repos"], f["status"]), ("engine-same-theme", ["o/a", "o/b"], W.RAISED))

    def test_the_ledger_appends_only_changes_and_never_lowers_a_count(self):
        issue(self.home, "o/a", 1, [stop_line("2026-12-01T10:00:00Z", "session-limit", "implement"),
                                    stop_line("2026-12-01T11:00:00Z", "session-limit", "implement")])
        first = self.scan()
        lines, _ = R.read_ledger(self.env)
        self.assertEqual(len(lines), 1)
        self.assertEqual(len(first["new"]), 1)
        second = self.scan()
        self.assertEqual((len(R.read_ledger(self.env)[0]), second["new"]), (1, []))
        shutil.rmtree(os.path.join(self.home, "records", "o", "a", "1"))
        issue(self.home, "o/a", 2, [stop_line("2026-12-03T10:00:00Z", "session-limit", "implement")])
        third = self.scan()
        f = self.by_kind(third, "engine-stop")[0]
        self.assertEqual((f["count"], f["first"], f["last"], len(f["evidence"])),
                         (3, "2026-12-01T10:00:00Z", "2026-12-03T10:00:00Z", 3))
        self.assertEqual(f["raised_at"], first["generated_at"])
        with open(os.path.join(self.home, "watch", "findings.jsonl"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertNotIn(self.tmp, text)                                      # no path of this machine

    def test_no_folder_for_the_switched_sources(self):
        issue(self.home, "o/a", 1)
        rc, text = self.cli("scan")
        self.assertEqual(rc, 0)
        self.assertIn("o/a: aftermath · knowledge 없음(폴더 모름)", text)

    def test_config_names_the_repositories(self):
        issue(self.home, "o/a", 1, [stop_line("2026-12-01T10:00:00Z", "session-limit", "x")] * 2)
        issue(self.home, "o/b", 1, [stop_line("2026-12-01T10:00:00Z", "session-limit", "y")] * 2)
        write_json(os.path.join(self.home, "watch", "config.json"), {"repos": [{"repo": "o/b", "dir": None}]})
        rep = self.scan()
        self.assertEqual(rep["repos_from"], "config")
        self.assertEqual([f["repos"] for f in rep["findings"]], [["o/b"]])
        write_json(os.path.join(self.home, "watch", "config.json"), {"repos": "o/b"})
        rc, text = self.cli("scan")
        self.assertEqual(rc, 4)

    def test_list_and_show(self):
        issue(self.home, "o/a", 1, [stop_line("2026-12-01T10:00:00Z", "session-limit", "implement"),
                                    stop_line("2026-12-01T11:00:00Z", "session-limit", "implement"),
                                    stop_line("2026-12-01T12:00:00Z", "soft-budget", "qa")])
        rc, text = self.cli("scan", "--json", "-")
        self.assertEqual(rc, 0)
        fid = json.loads(text)["new"][0]
        rc, text = self.cli("list")
        self.assertEqual(text.count("\n"), 1)
        self.assertIn(fid, text)
        rc, text = self.cli("list", "--all", "--json")
        self.assertEqual(len(json.loads(text)), 2)
        rc, text = self.cli("show", fid)
        self.assertIn("근거 stop:o/a#1:2026-12-01T10:00:00Z:session-limit", text)
        self.assertEqual(self.cli("show", "w:000000000000")[0], 1)
        rc, text = self.cli("show", fid, "--json")
        self.assertEqual(json.loads(text)["id"], fid)


DOC = os.path.join(os.path.dirname(W.ENGINE_DIR), "commands", "engine", "watch.md")


class Document(unittest.TestCase):
    """commands/engine/watch.md: every documented call parses, every option, kind and input is named."""

    def text(self):
        with open(DOC, encoding="utf-8") as f:
            return f.read()

    def test_calls_options_and_kinds(self):
        import re
        text = self.text()
        calls = re.findall(r"^python3 -I <<SKILL_DIR>>/engine/engine\.py (watch .+)$", text, re.M)
        seen = set()
        for c in calls:
            args = cli.build_parser().parse_args([{"ID": "w:000000000000"}.get(a, a) for a in c.split()])
            seen.add(args.action)
        sub = cli.build_parser()._subparsers._group_actions[0].choices["watch"]._subparsers._group_actions[0]
        self.assertEqual(seen, set(sub.choices))
        for name, p in sub.choices.items():
            self.assertIn(f"watch {name}", text)
            for a in p._actions:
                for o in a.option_strings:
                    if o.startswith("--") and o != "--help":
                        self.assertIn(o, text, (name, o))
        for kind in W.load_table()["kinds"]:
            self.assertIn(f"`{kind}`", text)
        for word in ("findings.jsonl", "config.json", "fixed-defects.json", "watch-finding", "없음(폴더 모름)"):
            self.assertIn(word, text)

    def test_the_session_procedure(self):
        """1.4.0 G1 W7: commands/watch.md (/gld watch) — every engine call parses; the wait runs in the background
        (never `&`); the steps watch next allows; routed by SKILL.md and listed by help."""
        import re
        gld = os.path.dirname(os.path.dirname(DOC))
        with open(os.path.join(gld, "watch.md"), encoding="utf-8") as f:
            text = f.read()
        calls = re.findall(r"^\s*python3 -I <<SKILL_DIR>>/engine/engine\.py (watch .+)$", text, re.M)
        seen = {cli.build_parser().parse_args([{"ID": "w:000000000000"}.get(a, a) for a in c.split()]).action
                for c in calls}
        self.assertEqual(seen, {"scan", "report", "list", "wait", "next", "file-issue"})
        for word in ("run_in_background: true", "never a shell `&`", "exit **0**", "exit **3**", "watch mark",
                     "--as missed --kind K", "never start evolve", "experiment new --evidence w:<sha12>",
                     "--max-total-usd", "/gld contribute", "tier-3"):
            self.assertIn(word, text)
        with open(os.path.join(os.path.dirname(gld), "SKILL.md"), encoding="utf-8") as f:
            self.assertIn("`watch`", f.read())
        with open(os.path.join(gld, "help.md"), encoding="utf-8") as f:
            self.assertIn("/gld watch [once|report]", f.read())


if __name__ == "__main__":
    unittest.main()
