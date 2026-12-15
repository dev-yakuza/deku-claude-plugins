"""1.4.0 F1 — the flow's commands are documented (test_sprint_cli.Documents' way): commands/engine/flow.md names every
`flow` subcommand and flag, and every engine call the flow documents write parses."""

import base64
import io
import json
import os
import re
import tempfile
import unittest

from unittest import mock

from gxengine import cli, flow, github, lifecycle, paths as pathsmod, store, tune
from tests import c_world as W
from tests import test_sprint as TS
from tests import test_tune as T
from tests.helpers import fakes
from tests.test_flowqueue import FakeGh


class Documents(unittest.TestCase):
    SKILL = os.path.dirname(W.ENGINE)
    FILES = ("commands/engine/flow.md", "commands/flow.md", "commands/flow/run.md", "commands/flow/retro.md")
    FILL = {"OWNER/REPO": "o/n", "N": "7", "T": "700", "REPO_ROOT": "/x", "ANSWER": "rerun", "STEP": "design",
            "W": "22:00-10:00", "TEXT": "why", "K": "1", "USD": "50", "S": "540"}

    def commands(self):
        for rel in self.FILES:
            path = os.path.join(self.SKILL, rel)
            if not os.path.exists(path):
                continue
            with open(path, encoding="utf-8") as f:
                for line in f.read().split("\n"):
                    m = re.match(r"\s*python3 -I <<SKILL_DIR>>/engine/engine\.py (.+)$", line)
                    if m:
                        yield rel, m.group(1).split()

    def test_every_documented_call_parses(self):
        seen = set()
        for rel, argv in self.commands():
            argv = [self.FILL.get(a, a) for a in argv]
            with self.subTest(rel=rel, argv=argv):
                args = cli.build_parser().parse_args(argv)
                seen.add((args.command, getattr(args, "action", None)))
        sub = cli.build_parser()._subparsers._group_actions[0].choices["flow"]._subparsers._group_actions[0].choices
        self.assertEqual({a for c, a in seen if c == "flow"}, set(sub), "every flow subcommand has a documented call")

    def test_every_flow_argument_is_documented(self):
        with open(os.path.join(self.SKILL, "commands/engine/flow.md"), encoding="utf-8") as f:
            text = f.read()
        sub = cli.build_parser()._subparsers._group_actions[0].choices["flow"]._subparsers._group_actions[0].choices
        for name, parser in sub.items():
            self.assertIn(f"flow {name}", text)
            for a in parser._actions:
                for o in a.option_strings:
                    if o.startswith("--") and o not in ("--help", "--foreground"):
                        self.assertIn(o, text, (name, o))



class Run(unittest.TestCase):
    """`flow run` reads features.flow on the default branch before it detaches (F1-4)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = os.path.realpath(self._tmp.name)

    def main(self, argv, config):
        routes = {"contents/.claude/guild/config.json": github.GhError("404", returncode=1, stderr="HTTP 404: Not Found")
                  if config is None else {"type": "file", "encoding": "base64",
                                          "content": base64.b64encode(json.dumps(config).encode()).decode()}}
        gh, out = FakeGh(routes), io.StringIO()

        class U:
            def make_gh(self, repo, environ, plugin_root):
                return gh
        rc = cli.main(argv, environ={"GLD_ENGINE_HOME": self.home, "HOME": self.home}, out=out, units=U(), stage=4)
        return rc, out.getvalue()

    def test_switch_off_refused_before_detaching(self):
        argv = ["flow", "run", "--repo", "acme/app", "--tracker", "800", "--checkout", self.home]
        for config in (None, {"format": 1}, {"format": 1, "features": {"flow": False}}):
            with self.subTest(config=config):
                rc, out = self.main(argv, config)
                self.assertEqual(rc, 4)
                self.assertIn("refused: flow are switched off for this repository (features.flow", out)
        self.assertFalse(os.path.exists(os.path.join(self.home, "records", "acme", "app", "flow")), "nothing written")

    def test_bad_arguments(self):
        for extra in (["--max-usd", "0"], ["--max-open-prs", "0"], ["--window", "25:00-01:00"]):
            with self.subTest(extra=extra):
                rc, _ = self.main(["flow", "run", "--repo", "acme/app", "--tracker", "800", "--checkout", self.home]
                                  + extra, {"format": 1, "features": {"flow": True}})
                self.assertIn(rc, (2, 4))

    def test_status_and_stop_without_a_flow(self):
        rc, out = self.main(["flow", "status", "--repo", "acme/app"], None)
        self.assertEqual((rc, out), (0, "Flow acme/app\n- not run on this machine\n"))
        rc, out = self.main(["flow", "stop", "--repo", "acme/app"], None)
        self.assertEqual(rc, 4)



class Tune(unittest.TestCase):
    """1.5.0 item 1: `flow tune` — list, a person's word into the local ledger, the --dry-run replay."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = os.path.realpath(self._tmp.name)
        self.fp = pathsmod.FlowPaths(self.home, "acme/app", 800)
        self.gh = []

    def flow(self):
        with open(fakes.fixture("contracts", "flow-state.example.json"), encoding="utf-8") as f:
            flow.save(self.fp, json.load(f))

    def adjusted(self):
        self.flow()
        with open(fakes.fixture("contracts", "flow-tune-line.example.json"), encoding="utf-8") as f:
            tune.append(self.fp, [json.load(f)])

    def main(self, *argv):
        out = io.StringIO()

        class U:
            def make_gh(_, repo, environ, plugin_root):
                self.gh.append(repo)
                return FakeGh({})
        rc = cli.main(["flow", "tune", *argv, "--repo", "acme/app"], environ={"GLD_ENGINE_HOME": self.home,
                                                                              "HOME": self.home}, out=out, units=U(), stage=4)
        return rc, out.getvalue()

    def test_list(self):
        self.assertEqual(self.main(), (4, "refused: the flow was not run on this machine\n"))
        self.flow()
        self.assertEqual(self.main(), (0, "flow tune acme/app: max_open_prs 3 · max_human_waits 3 · every 5 (segment 1 is "
                                          "open)\n- no checkpoint changed a cap here\n"))
        self.assertFalse(os.path.exists(self.fp.tune), "looking writes nothing")
        self.adjusted()
        self.assertIn("- t:4:max_open_prs: max_open_prs 3→4 applied (2026-12-12T03:10:00Z)\n", self.main("list")[1])
        obj = json.loads(self.main("--json")[1])
        self.assertEqual((obj["tune"]["active"][0]["id"], obj["tune"]["frozen"], len(obj["adjustments"])),
                         ("t:4:max_open_prs", [], 1))
        self.assertEqual(self.gh, [], "no GitHub")

    def test_a_persons_word(self):
        self.adjusted()
        rc, out = self.main("revert", "--id", "t:4:max_open_prs")
        self.assertEqual((rc, out), (0, "- max_open_prs 4→3 taken back by the human\nthe next `flow run` takes it\n"))
        self.assertEqual(self.main("revert"), (4, "refused: no adjustment is in force\n"))
        self.assertEqual(self.main("freeze", "--knob", "every"), (0, "- every frozen by the human\n"))
        self.assertIn("- frozen: every\n", self.main()[1])
        self.assertEqual(self.main("unfreeze", "--knob", "every")[0], 0)
        self.assertEqual(self.main("reset"), (0, "nothing to do: every cap is at its default\n"))
        self.assertEqual([r["kind"] for r in tune.read(self.fp)], ["applied", "reverted", "frozen", "unfrozen"])
        self.assertEqual(flow.load(self.fp)["limits"]["max_open_prs"], 3, "flow.json is the supervisor's")

    def test_usage(self):
        self.adjusted()
        for argv in (["freeze"], ["reset", "--knob", "every"], ["--id", "t:4:max_open_prs"], ["revert", "--dry-run"],
                     ["freeze", "--knob", "max_usd"], ["undo"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.main(*argv)[0], 2)
        self.assertEqual(len(tune.read(self.fp)), 1)

    def test_the_dry_run_replays_and_writes_nothing(self):
        """Two closed segments, the ledger and the switch untouched: the second would have moved a cap."""
        self.flow()
        os.makedirs(self.fp.segments)
        for k in (1, 2):
            s = dict(T.seg(k, merge=5, review=9, run=1), closed_at=f"2026-12-12T0{k}:00:00Z")
            with open(self.fp.segment_file(k), "w", encoding="utf-8") as f:
                json.dump(s, f)
        before = sorted(os.listdir(self.fp.dir))
        obj = json.loads(self.main("--dry-run", "--json")[1])
        self.assertEqual([[r["id"] for r in s["lines"]] for s in obj["segments"]], [[], ["t:2:max_open_prs"]])
        self.assertEqual(obj["segments"][1]["measures"]["merge_wait_share"], 0.5)
        rc, out = self.main("--dry-run")
        self.assertIn("- segment 2 (max_open_prs 3 · max_human_waits 3 · every 5): max_open_prs 3→4 (", out)
        self.assertEqual(sorted(os.listdir(self.fp.dir)), before)
        with open(self.fp.segment_file(1), "w", encoding="utf-8") as f:        # a file of before 1.5.0
            json.dump({k: v for k, v in dict(T.seg(1), closed_at="2026-12-12T01:00:00Z").items() if k != "facts"}, f)
        first = json.loads(self.main("--dry-run", "--json")[1])["segments"][0]
        self.assertEqual((first["facts_from"], first["unread"]), ("now", 2), "both items' PRs: GitHub did not answer")


class Answer(unittest.TestCase):
    """F1-5 (§4.2): flow answer, the resume handover while the flow runs, taken's flow items."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = os.path.realpath(self._tmp.name)
        self.env = {"GLD_ENGINE_HOME": self.home, "HOME": self.home}
        self.fp = pathsmod.FlowPaths(self.home, "acme/app", 800)
        with open(fakes.fixture("contracts", "flow-state.example.json"), encoding="utf-8") as f:
            flow.save(self.fp, json.load(f))                       # 101 done, 102 stopped
        store.save_state(pathsmod.EnginePaths(self.home, "acme/app", 102),
                         TS.state(102, done=False, stop={"reason": "blocked", "step": "pr"}))

    def main(self, argv, routes=None, prs=()):
        gh, out = FakeGh(routes or {}, prs), io.StringIO()

        class U:
            def make_gh(self, repo, environ, plugin_root):
                return gh
        with mock.patch.object(cli, "_detach", return_value=77) as detach:
            rc = cli.main(argv, environ=self.env, out=out, units=U(), stage=4)
        self.detached = detach.called
        return rc, out.getvalue()

    def test_flow_answer(self):
        rc, out = self.main(["flow", "answer", "--repo", "acme/app", "--issue", "102", "--answer", "rerun",
                             "--step", "pr", "--note", "fixed the token"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(flow.read_answer(self.fp, 102)["answer"], "rerun")
        self.assertEqual(flow.read_answer(self.fp, 102)["note"], "fixed the token")
        self.assertEqual(flow.answered(self.fp), [102])

    def test_flow_answer_refusals(self):
        rc, out = self.main(["flow", "answer", "--repo", "acme/app", "--issue", "101", "--answer", "rerun"])
        self.assertEqual(rc, 4)
        self.assertIn("not a stopped item of this repository's flow", out)
        rc, out = self.main(["flow", "answer", "--repo", "acme/app", "--issue", "102", "--answer", "approve"])
        self.assertEqual(rc, 4, "resume's own checks refuse an answer the stop does not take")
        self.assertEqual(flow.answered(self.fp), [])

    def test_resume_hands_a_flow_stop_to_the_live_flow(self):
        argv = ["resume", "--repo", "acme/app", "--issue", "102", "--answer", "rerun", "--step", "pr"]
        lifecycle.acquire_sprint_lock(self.fp)
        try:
            rc, out = self.main(argv)
        finally:
            lifecycle.release_sprint_lock(self.fp)
        self.assertEqual((rc, self.detached), (0, False), out)
        self.assertIn("the answer went to the flow's inbox", out)
        self.assertEqual(flow.read_answer(self.fp, 102)["step"], "pr")

    def test_resume_without_a_live_flow_is_as_before(self):
        rc, out = self.main(["resume", "--repo", "acme/app", "--issue", "102", "--answer", "rerun", "--step", "pr"])
        self.assertEqual((rc, self.detached), (77, True), out)    # the engine is started as before (mocked)
        self.assertEqual(flow.answered(self.fp), [])

    def test_taken_lists_the_flow_items_with_the_switch(self):
        def config(on):
            text = json.dumps({"format": 1, "features": {"flow": on}}).encode()
            return {"contents/.claude/guild/config.json": {"type": "file", "encoding": "base64",
                                                           "content": base64.b64encode(text).decode()},
                    "git/matching-refs/heads/gld/": []}
        rc, out = self.main(["taken", "--repo", "acme/app", "--json"], config(True))
        self.assertEqual((rc, json.loads(out)["flow"]), (0, [102]))
        rc, out = self.main(["taken", "--repo", "acme/app"], config(True))
        self.assertIn("  #102: the flow's item (engine.py flow status)\n", out)
        rc, out = self.main(["taken", "--repo", "acme/app", "--json"], config(False))
        self.assertNotIn("flow", json.loads(out), "off: the output of before")


if __name__ == "__main__":
    unittest.main()
