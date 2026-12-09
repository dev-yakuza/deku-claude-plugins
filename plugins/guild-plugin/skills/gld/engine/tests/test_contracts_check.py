"""1.4.0 P3 — `engine.py contracts check`: a commit's overrides file checked as the engine's start checks it, and the
procedure / role profile copies that differ from the plugin (read only; the working folder never counts)."""

import io
import json
import os
import shutil
import tempfile
import unittest

from gxengine import cli, instructions, overrides as O, roles
from tests.helpers.gitrepo import GitRepo


def manifest(*entries):
    return json.dumps({"format": 1, "entries": list(entries)}, indent=1) + "\n"


def entry(eid, target, op, **kw):
    e = {"id": eid, "target": target, "op": op, "against": {"plugin": "1.4.0", "sha256": "0" * 64},
         "why": "a reason", "by": "human"}
    e.update(kw)
    return e


def plugin_profile_text(role):
    with open(roles._plugin_path(role), encoding="utf-8") as f:
        return f.read()


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gld-contracts-")
        feature = instructions.load_default_template("feature")
        copy = dict(feature, steps=[s for s in feature["steps"] if s["id"] != "e2e"]
                    + [{"id": "my-lint", "kind": "run", "run": "lint"}])
        tester = plugin_profile_text("tester")
        head, body = roles.split(tester, "tester")
        mine = roles.HEAD + json.dumps(dict(head, session_budget_usd=head["session_budget_usd"] + 1)) + roles.END + body
        current = entry("ov-1", "task:review-tests", "append", text="text/ov-1.md")
        current["against"]["sha256"] = O.plugin_sha("task:review-tests")
        self.repo = GitRepo.create(self.tmp, files={
            ".claude/guild/config.json": json.dumps({"features": {}}),
            O.MANIFEST_PATH: manifest(current,
                                      entry("ov-2", "step:qa.checks", "add", value=["regression-proof"]),
                                      entry("ov-3", "limit:on-fail", "set", value=9),
                                      entry("ov-4", "frames:work", "append", text="text/ov-4.md")),
            f"{O.CONTRACTS_DIR}/text/ov-1.md": "- Update the goldens with their test.\n",
            f"{O.CONTRACTS_DIR}/text/ov-4.md": "- x\n",
            ".claude/guild/procedures/feature.yaml": json.dumps(copy, indent=1),
            ".claude/guild/roles/tester.md": mine,
            ".claude/guild/roles/qa.md": "a role file of before, no head\n",
        })

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *argv):
        out = io.StringIO()
        rc = cli.main(["contracts", "check", "--repo-dir", self.repo.path, *argv], environ=self.repo.env, out=out)
        return rc, out.getvalue()

    def test_the_table(self):
        rc, text = self.run_cli("--json")
        self.assertEqual(rc, O.EXIT_OK, text)
        rep = json.loads(text)
        self.assertFalse(rep["switch"])
        self.assertEqual([(r["id"], r["verdict"]) for r in rep["rows"]],
                         [("ov-1", O.CURRENT), ("ov-2", O.STALE), ("ov-3", O.REDUNDANT), ("ov-4", O.UNKNOWN_TARGET)])
        self.assertFalse(rep["invalid"])
        self.assertEqual(rep["sha"], self.repo.head())
        proc = {r["name"]: r for r in rep["procedures"]}
        self.assertEqual((proc["feature"]["missing"], proc["feature"]["extra"]), (["e2e"], ["my-lint"]))
        self.assertEqual([(r["role"], r["differs"]) for r in rep["profiles"]], [("tester", ["session_budget_usd"])])
        rc, text = self.run_cli()
        self.assertIn("features.repo-contracts off", text)
        self.assertIn("| ov-3 | limit:on-fail | set | redundant |", text)
        self.assertIn("| feature | e2e | my-lint |", text)
        self.assertIn("| tester | session_budget_usd |", text)

    def test_invalid_and_the_working_folder(self):
        self.repo.write(O.MANIFEST_PATH, manifest(entry("ov-9", "step:qa.checks", "remove", value=["qa-acceptance"])))
        rc, text = self.run_cli("--json")
        self.assertEqual(rc, O.EXIT_OK, "an uncommitted change does not count")
        self.assertFalse(json.loads(text)["invalid"])
        self.repo.commit("loosen")
        rc, text = self.run_cli("--json")
        self.assertEqual(rc, O.EXIT_OK, "not on the default line yet (origin/HEAD)")
        self.repo.push("main")
        rc, text = self.run_cli("--json")
        self.assertEqual(rc, O.EXIT_INVALID)
        rep = json.loads(text)
        self.assertTrue(rep["invalid"])
        self.assertEqual(rep["rows"][0]["verdict"], O.INVALID)
        rc, text = self.run_cli("--rev", "HEAD~1", "--json")
        self.assertEqual(rc, O.EXIT_OK, "--rev reads that commit")

    def test_no_file_and_no_commit(self):
        empty = GitRepo.create(self.tmp, name="empty", files={"README.md": "x\n"})
        out = io.StringIO()
        self.assertEqual(cli.main(["contracts", "check", "--repo-dir", empty.path], environ=empty.env, out=out), 0)
        self.assertIn("overrides: no .claude/guild/contracts/overrides.json", out.getvalue())
        out = io.StringIO()
        self.assertEqual(cli.main(["contracts", "check", "--repo-dir", empty.path, "--rev", "nope"],
                                  environ=empty.env, out=out), O.EXIT_REFUSED)


class Report(unittest.TestCase):
    """1.4.0 P14 — `engine.py contracts report`: the records' reach of each entry (read only)."""

    def test_report(self):
        from tests.test_overrides import records_with
        tmp = tempfile.mkdtemp(prefix="gld-contracts-report-")
        self.addCleanup(shutil.rmtree, tmp, True)
        records = os.path.join(tmp, "records")
        records_with(records, "acme/app", [(1, "2026-12-01T00:00:00Z", ["ov-1"], [("design", ["ov-1"], None)])])
        repo = GitRepo.create(os.path.join(tmp, "r"), files={
            O.MANIFEST_PATH: manifest(entry("ov-1", "task:design", "append", text="text/ov-1.md"),
                                      entry("ov-2", "task:qa", "append", text="text/ov-2.md")),
            f"{O.CONTRACTS_DIR}/text/ov-1.md": "- a\n", f"{O.CONTRACTS_DIR}/text/ov-2.md": "- b\n"})
        out = io.StringIO()
        rc = cli.main(["contracts", "report", "--repo", "acme/app", "--records", records, "--repo-dir", repo.path,
                       "--json"], environ=repo.env, out=out)
        self.assertEqual(rc, 0, out.getvalue())
        got = json.loads(out.getvalue())
        self.assertEqual((got["entries"]["ov-1"]["sessions"], got["entries"]["ov-2"]["sessions"]), (1, 0))
        out = io.StringIO()
        self.assertEqual(cli.main(["contracts", "report", "--repo", "acme/app", "--records", records], environ=repo.env,
                                  out=out), 0)
        self.assertIn("| ov-1 | ? | 1 | 1 |", out.getvalue(), "without --repo-dir the records do not name a target")
        out = io.StringIO()
        self.assertEqual(cli.main(["contracts", "report", "--repo", "acme/app", "--records", os.path.join(tmp, "x")],
                                  environ=repo.env, out=out), 4)


if __name__ == "__main__":
    unittest.main()
