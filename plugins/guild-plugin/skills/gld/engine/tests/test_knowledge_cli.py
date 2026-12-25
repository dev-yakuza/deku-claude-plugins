"""1.3.0 K1-4: `engine.py knowledge …` — ingest, search, show, stats, forget, items, annotate; exit codes 0 / 2 / 4."""

import io
import json
import os
import subprocess
import tempfile
import unittest

from gxengine import cli
from gxengine import knowledge as K
from tests import knowledge_world as W
from tests.helpers.gitrepo import NO_MAINTENANCE_ENV

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = os.path.join(HERE, "golden", "knowledge")
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_AUTHOR_DATE": "2026-12-01T00:00:00Z",
           "GIT_COMMITTER_DATE": "2026-12-01T00:00:00Z", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_CONFIG_NOSYSTEM": "1", **NO_MAINTENANCE_ENV}


def make_checkout(root):
    """A repository with the ⑥ files, docs/specs/11 (records) and docs/specs/5 (SDD era, no records)."""
    os.makedirs(root)
    files = dict(W.FACTS)
    files["docs/specs/11/analysis.md"] = W.ANALYSIS
    files["docs/specs/5/analysis.md"] = W.SDD_ANALYSIS
    files["src/cache.py"] = "def make_key(locale, id):\n    return (locale, id)\n"
    for rel, text in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
    env = dict(os.environ, **GIT_ENV)
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
        subprocess.run(["git", *args], cwd=root, env=env, check=True)
    return root


def golden(name, text):
    path = os.path.join(GOLDEN, name)
    if os.environ.get("GLD_UPDATE_GOLDEN"):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    with open(path, encoding="utf-8") as f:
        return f.read()


class Cli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.home = os.path.join(cls._tmp.name, "gld")
        W.build(cls.home)
        cls.checkout = make_checkout(os.path.join(cls._tmp.name, "checkout"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def run_cli(self, *argv):
        out = io.StringIO()
        rc = cli.main(list(argv), environ={"GLD_ENGINE_HOME": self.home, "PATH": os.environ.get("PATH", "")}, out=out)
        return rc, out.getvalue()

    def masked(self, text):
        for p in sorted({self._tmp.name, os.path.realpath(self._tmp.name)}, key=len, reverse=True):
            text = text.replace(p, "<tmp>")
        return text

    def test_1_ingest_then_search_show_stats(self):
        rc, text = self.run_cli("knowledge", "ingest", "--repo", W.REPO, "--checkout", self.checkout, "--backfill",
                                "--json")
        self.assertEqual(rc, 0, text)
        res = json.loads(text)
        self.assertRegex(res.pop("ref"), r"\A[0-9a-f]{40}\Z")
        self.assertEqual(self.masked(json.dumps(res, indent=1, sort_keys=True) + "\n"),
                         golden("cli-ingest.json", self.masked(json.dumps(res, indent=1, sort_keys=True) + "\n")))
        self.assertEqual(res["specs"], {"folders": 2, "without_records": [5]})
        size = os.path.getsize(os.path.join(K.store_dir(self.home, W.REPO), K.ITEMS_FILE))
        rc, text = self.run_cli("knowledge", "ingest", "--repo", W.REPO, "--checkout", self.checkout)
        self.assertEqual(rc, 0, text)
        self.assertIn("0 Issue(s) collected", text)
        self.assertEqual(os.path.getsize(os.path.join(K.store_dir(self.home, W.REPO), K.ITEMS_FILE)), size)

        rc, text = self.run_cli("knowledge", "search", "--repo", W.REPO, "--query", "cache key locale", "--paths",
                                "src/cache.py", "--budget-tokens", "200", "--json")
        self.assertEqual(rc, 0, text)
        self.assertEqual(text, golden("cli-search.json", text))
        res = json.loads(text)
        self.assertTrue(res["items"] and res["omitted"])
        rc, text2 = self.run_cli("knowledge", "search", "--repo", W.REPO, "--issue", "11", "--json")
        self.assertEqual(rc, 0)
        res2 = json.loads(text2)
        self.assertNotIn(11, [i["issue"] for i in res2["items"]])
        self.assertIn("dup-current-issue", [o["reason"] for o in res2["omitted"]])

        item = res["items"][0]["id"]
        rc, text = self.run_cli("knowledge", "show", item, "--repo", W.REPO, "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(text)["item"]["id"], item)
        rc, text = self.run_cli("knowledge", "stats", "--repo", W.REPO, "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(text, golden("cli-stats.json", text))

    def test_2_items_annotate_forget(self):
        self.run_cli("knowledge", "ingest", "--repo", W.REPO, "--checkout", self.checkout, "--backfill")
        rc, text = self.run_cli("knowledge", "items", "--repo", W.REPO, "--needs-hook", "--json")
        self.assertEqual(rc, 0)
        rows = json.loads(text)
        self.assertTrue(all(len(r["hook"]) <= 80 for r in rows))
        target = next(r for r in rows if r["kind"] == "discovery" and r["issue"] == 11)
        self.assertEqual(self.run_cli("knowledge", "annotate", target["id"], "--repo", W.REPO, "--hook",
                                      "eviction copies the map", "--by", "qwen4")[0], 0)
        rc, text = self.run_cli("knowledge", "annotate", target["id"], "--repo", W.REPO, "--keywords", "eviction",
                                "teleport", "--by", "qwen4")
        self.assertEqual(rc, 4)
        self.assertIn("teleport", text)
        self.assertEqual(self.run_cli("knowledge", "annotate", target["id"], "--repo", W.REPO, "--keywords",
                                      "eviction", "cache.py", "--by", "qwen4")[0], 0)
        rc, text = self.run_cli("knowledge", "items", "--repo", W.REPO, "--needs-hook", "--json")
        self.assertNotIn(target["id"], [r["id"] for r in json.loads(text)])
        st = K.load(self.home, W.REPO)
        self.assertEqual(st.items[target["id"]]["annotations"]["keywords"]["value"], ["eviction", "cache.py"])
        self.assertEqual(self.run_cli("knowledge", "forget", target["id"], "--repo", W.REPO, "--reason", "wrong")[0], 0)
        rc, text = self.run_cli("knowledge", "search", "--repo", W.REPO, "--query", "eviction map", "--json")
        self.assertNotIn(target["id"], text)

    def test_refusals_and_bad_arguments(self):
        cases = [
            (("knowledge", "stats", "--repo", "acme/none"), 4, "no engine records"),
            (("knowledge", "ingest", "--repo", "acme/none"), 4, "no engine records"),
            (("knowledge", "ingest", "--repo", W.REPO, "--backfill"), 4, "--checkout"),
            (("knowledge", "show", "k:" + "0" * 16, "--repo", W.REPO), 4, "no item"),
            (("knowledge", "search", "--repo", W.REPO, "--query", "x", "--issue", "3"), 2, ""),
            (("knowledge", "search", "--repo", W.REPO), 2, ""),
            (("knowledge", "search", "--repo", W.REPO, "--query", "x", "--hops", "2"), 2, ""),
            (("knowledge", "items", "--repo", W.REPO), 2, ""),
        ]
        for argv, rc, says in cases:
            with self.subTest(argv=argv):
                got, text = self.run_cli(*argv)
                self.assertEqual(got, rc, text)
                self.assertIn(says, text)
        with tempfile.TemporaryDirectory() as t:
            home = os.path.join(t, "gld")
            os.makedirs(os.path.join(home, "records", "acme", "empty"))
            out = io.StringIO()
            rc = cli.main(["knowledge", "search", "--repo", "acme/empty", "--query", "x"],
                          environ={"GLD_ENGINE_HOME": home}, out=out)
            self.assertEqual(rc, 4)
            self.assertIn("knowledge ingest", out.getvalue())


class Documents(unittest.TestCase):
    """commands/engine/knowledge.md: every command it shows parses, every argument of every action is in it."""

    DOC = os.path.join(os.path.dirname(os.path.dirname(HERE)), "commands", "engine", "knowledge.md")
    FILL = {"OWNER/REPO": "o/n", "N": "7", "REPO_ROOT": "/x", "WORDS": "w", "PATH": "a.py", "ID": "k:" + "0" * 16,
            "WHY": "w", "TEXT": "t", "MODEL": "m"}

    def test_every_documented_call_parses(self):
        import re
        with open(self.DOC, encoding="utf-8") as f:
            text = f.read()
        seen = set()
        for line in text.split("\n"):
            m = re.match(r"\s*python3 -I <<SKILL_DIR>>/engine/engine\.py (.+)$", line)
            if m:
                argv = [self.FILL.get(a, a) for a in m.group(1).split()]
                args = cli.build_parser().parse_args(argv)
                seen.add(args.action)
        sub = cli.build_parser()._subparsers._group_actions[0].choices["knowledge"]._subparsers._group_actions[0].choices
        self.assertEqual(seen, set(sub))
        for name, parser in sub.items():
            self.assertIn(f"`knowledge {name}`", text)
            for a in parser._actions:
                for o in a.option_strings:
                    if o.startswith("--") and o not in ("--help", "--home"):
                        self.assertIn(o, text, (name, o))


if __name__ == "__main__":
    unittest.main()
