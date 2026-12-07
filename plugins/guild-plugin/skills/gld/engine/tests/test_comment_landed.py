"""1.2.0 H2-R2: the engine died after a marker comment's POST landed and before it kept the id — the next run's
write of the same comment takes the landed one (a collaborator's comment with exactly that text, not one this
Issue's engine recorded) instead of posting it a second time; the same text recorded before is an earlier event
and is written again.

  Driver     every driver marker comment (needs-human stop, assumptions, done, closed-as-decided, the summary)
             through a fake GitHub API: landed → taken and recorded, no POST; recorded before → a new POST
  Callers    every engine call of github.post_comment / upsert_summary / upsert_marked passes `known=` (a source
             scan, so a new writer cannot leave the look-up out) — but a PATCH-only call (PATCH_ONLY)

No LLM, no network, no git.
"""

import ast
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from gxengine import driver, github, store
from tests.helpers import fakes

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_ROOT = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))
ISSUE = 42


class Driver(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-landed-")
        self.addCleanup(self._tmp.cleanup)

    def gh(self, comments):
        g = github.Gh("acme/app", env=fakes.fake_env(gh_fixtures=fakes.gh_fixture("issue-42-flow.json"),
                                                     gh_log=os.path.join(self._tmp.name, "log")),
                      plugin_root=PLUGIN_ROOT)
        store_ = {"comments": [dict(c) for c in comments], "calls": []}

        def api(method, path, payload=None, paginate=False):
            store_["calls"].append(method)
            if method == "GET":
                return [dict(c) for c in store_["comments"]]
            if method == "POST":
                cid = 100 + len(store_["comments"])
                store_["comments"].append({"id": cid, "body": payload["body"], "author_association": "OWNER"})
                return {"id": cid}
            raise AssertionError(method)
        g.api = api
        return g, store_

    def env(self, gh, recorded=()):
        return SimpleNamespace(gh=gh, issue=ISSUE, gstate={"engine_comment_ids": list(recorded)}, stage=4,
                               state={"stop": {"status": "needs_human", "reason": "x", "step": "plan"}, "steps": []},
                               save=lambda: None, log=lambda *a, **k: None, say=lambda m: None, paths=None,
                               proc=SimpleNamespace(step_ids=["plan"]))

    def writes(self):
        """(name, the text the driver posts, write(env)) — each driver marker comment."""
        def stop(env):
            with mock.patch.object(driver.lifecycle, "stop_comment", lambda issue, stop, q: "stopped"), \
                    mock.patch.object(driver.lifecycle, "pending_question", lambda *a, **k: None), \
                    mock.patch.object(driver.lifecycle, "soft_budget_answered", lambda *a, **k: False), \
                    mock.patch.object(store, "read_log", lambda p: []), \
                    mock.patch.object(driver, "_publish", lambda e, s: None), \
                    mock.patch.object(driver, "_needs_human_label", lambda e, on: None), \
                    mock.patch.object(driver, "_record_incident", lambda e, refused=None: None):
                driver._stopped(env)

        def done(env):
            with mock.patch.object(store, "read_log", lambda p: []):
                env.gstate["pr_number"] = 7
                driver._done_comment(env, "pr")

        def close(env):
            with mock.patch.object(github, "close_issue", lambda gh, n, reason: None):
                driver._close_issue(env, "completed", "done already")

        def summary(env):
            with mock.patch.object(driver, "_summary_body", lambda e: "sum"):
                env.gstate["summary_comment_id"] = None
                with mock.patch.object(github, "set_stage_label", lambda *a, **k: None), \
                        mock.patch.object(driver, "_label_irreversible", lambda e: None):
                    driver._publish(env, "plan")
        return (("needs-human", "<!-- guild:needs-human -->\nstopped", stop),
                ("assumptions", "<!-- guild:assumptions -->\n**Guild (gld) — assumptions from the analysis**\n\n- a\n\n"
                                "Correct any of them with a comment; the engine stops at the next step to ask.\n",
                 lambda env: driver._assumptions_comment(env, ["a"], "plan")),
                ("done", "<!-- guild:done -->\n**Guild (gld) — done**\n\n- pull request: 7\n", done),
                ("closed-as-decided", "<!-- guild:closed-as-decided -->\n**Guild (gld) — closed as decided** "
                                      "(`completed`)\n\ndone already\n", close),
                ("summary", github.SUMMARY_MARKER + "\nsum", summary))

    def test_a_landed_comment_is_taken_and_recorded(self):
        for name, text, write in self.writes():
            with self.subTest(write=name):
                g, st = self.gh([{"id": 5, "body": "a human's", "author_association": "OWNER"},
                                 {"id": 9, "body": text, "author_association": "OWNER"}])
                env = self.env(g, recorded=[3])
                write(env)
                self.assertNotIn("POST", st["calls"], "the landed copy is taken, not written again")
                self.assertIn(9, env.gstate["engine_comment_ids"], "and recorded as the engine's")

    def test_the_same_text_recorded_before_is_written_again(self):
        for name, text, write in self.writes():
            with self.subTest(write=name):
                g, st = self.gh([{"id": 9, "body": text, "author_association": "OWNER"}])
                env = self.env(g, recorded=[9])
                write(env)
                self.assertEqual(st["calls"].count("POST"), 1, "an earlier event's comment is not this one")
                self.assertIn(101, env.gstate["engine_comment_ids"])

    def test_an_outsiders_copy_is_not_taken(self):
        for name, text, write in self.writes():
            with self.subTest(write=name):
                g, st = self.gh([{"id": 9, "body": text, "author_association": "NONE"}])
                env = self.env(g)
                write(env)
                self.assertEqual(st["calls"].count("POST"), 1)
                self.assertNotIn(9, env.gstate["engine_comment_ids"])


WRITERS = ("post_comment", "upsert_summary", "upsert_marked")
PATCH_ONLY = {("rollback.py", "upsert_summary")}
"""Calls that never POST: rollback._summary returns before the call when there is no summary comment id."""


class Callers(unittest.TestCase):
    def test_every_engine_comment_write_passes_known(self):
        """A marker comment write without `known=` would POST without looking for a landed copy (1.2.0 H2-R2)."""
        pkg = os.path.join(ENGINE, "gxengine")
        seen, missing = [], []
        for root, _, files in os.walk(pkg):
            for f in sorted(files):
                if not f.endswith(".py"):
                    continue
                path = os.path.join(root, f)
                with open(path, encoding="utf-8") as fh:
                    tree = ast.parse(fh.read(), path)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                            and node.func.attr in WRITERS:
                        where = f"{os.path.relpath(path, pkg)}:{node.lineno} {node.func.attr}"
                        seen.append(where)
                        if "known" not in {k.arg for k in node.keywords} \
                                and (os.path.relpath(path, pkg), node.func.attr) not in PATCH_ONLY:
                            missing.append(where)
        self.assertGreaterEqual(len(seen), 10, seen)
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
