"""1.5.7 B — the sprint board's cards moved by the engine (features.board-cards; the user's decision of 12-24): a real
github.Gh over the fake gh (tests/fakes/bin/gh — no real GitHub call), the ledger real, the clock injected; then the
sprint supervisor and the flow supervisor with their doubles (test_sprint / test_flow) and a board set up in the
checkout's harness.json."""

import io
import json
import os
import tempfile
import time
import unittest

from gxengine import boardcards, codes, defaults, features, github, paths as pathsmod, sprint
from tests import test_flow as TF
from tests import test_sprint as TS
from tests.helpers import fakes

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_ROOT = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))
REPO = "acme/app"
NOW = time.mktime((2026, 12, 24, 12, 0, 0, 0, 0, -1))
COLS = {"backlog": "Backlog", "ready": "Ready", "in_progress": "In progress", "blocked": "Blocked",
        "in_review": "In review", "done": "Done"}
OPT = {"In progress": "O_IP", "Blocked": "O_BL", "In review": "O_IR", "Done": "O_DN", "Backlog": "O_BK",
       "Ready": "O_RD"}
BOARD = {"owner": "acme", "owner_type": "org", "number": 7, "url": "https://github.com/orgs/acme/projects/7",
         "column_field": "Guild board", "columns": COLS,
         "fields": {"order": "Order", "depends_on": "Depends on", "needs_human": "Needs human", "sprint": "Sprint"},
         "owned": ["Guild board", "Order", "Depends on", "Needs human", "Sprint"], "column_by_verified": False,
         "verified_as": "someone", "last_projected": None}


def write_harness(checkout, board=BOARD):
    os.makedirs(os.path.join(checkout, ".claude", "guild"), exist_ok=True)
    with open(os.path.join(checkout, defaults.HARNESS_SETTINGS), "w", encoding="utf-8") as f:
        json.dump({"version": "1.5.7", "language": "ko", "roles": [], "commands": {}, "automation": {},
                   "sprint": {"capacity": 3, "board": board}}, f)


def project_rules(issues, options=OPT, field_count=None):
    fields = [{"id": "F_COL", "name": "Guild board", "type": "ProjectV2SingleSelectField",
               "options": [{"id": i, "name": n} for n, i in options.items()]},
              {"id": "F_NH", "name": "Needs human", "type": "ProjectV2Field"},
              {"id": "F_ORD", "name": "Order", "type": "ProjectV2Field"}]
    rules = [{"args": ["project", "view", "7", "--owner", "acme"], "prefix": True, "json": {"id": "PVT_7"}},
             {"args": ["project", "field-list", "7", "--owner", "acme"], "prefix": True,
              "json": {"fields": fields, "totalCount": field_count or len(fields)}}]
    rules += [{"args": ["project", "item-add", "7", "--owner", "acme", "--url", f"https://github.com/{REPO}/issues/{n}"],
               "prefix": True, "json": {"id": f"PVTI_{n}"}} for n in issues]
    rules.append({"args": ["project", "item-edit"], "prefix": True, "stdout": ""})
    return rules


def pull(n, merged=True):
    return {"args": ["api", f"repos/{REPO}/pulls/{n}"], "json": {"number": n, "state": "closed" if merged else "open",
                                                                 "merged_at": "2026-12-24T02:00:00Z" if merged else None}}


def failing(rule, text="HTTP 502 Bad Gateway"):
    rule = {k: v for k, v in rule.items() if k not in ("json", "stdout")}
    return dict(rule, exit_code=1, stderr=f"gh: {text}\n")


class World(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="gx-board-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(self.tmp, "eng")
        self.checkout = os.path.join(self.tmp, "repo")
        os.makedirs(self.checkout)
        self.log = os.path.join(self.tmp, "ghlog")
        self.rules_file = os.path.join(self.tmp, "rules.json")
        self.sp = pathsmod.SprintPaths(self.home, REPO, 700)
        self.env = fakes.fake_env(gh_fixtures=self.rules_file, gh_log=self.log)
        self.gh = github.Gh(REPO, env=self.env, plugin_root=PLUGIN_ROOT)
        self.gh.sleep = lambda s: None
        self.t = NOW
        self.said = []
        self.set_rules([])

    def set_rules(self, rules):
        with open(self.rules_file, "w", encoding="utf-8") as f:
            json.dump({"rules": list(rules)}, f)
        self.mark = len(fakes.gh_calls(self.log))

    def calls(self):
        return [c["argv"] for c in fakes.gh_calls(self.log)[self.mark:]]

    def edits(self):
        """[(item, field, value)] of the item-edit calls since the rules were set: value = option id, text or None."""
        out = []
        for a in self.calls():
            if a[:2] != ["project", "item-edit"]:
                continue
            val = (a[a.index("--single-select-option-id") + 1] if "--single-select-option-id" in a
                   else a[a.index("--text") + 1] if "--text" in a else None)
            out.append((a[a.index("--id") + 1], a[a.index("--field-id") + 1], val))
        return out

    def adds(self):
        return [a for a in self.calls() if a[:2] == ["project", "item-add"]]

    def cards(self, config=None):
        return boardcards.open_cards(self.gh, self.sp, self.checkout, config, now=lambda: self.t,
                                     say=self.said.append)


class Settings(World):
    def test_no_board_no_call(self):
        """No harness.json, or sprint.board null: no Cards and no gh call at all."""
        self.assertIsNone(self.cards())
        write_harness(self.checkout, None)
        self.assertIsNone(self.cards())
        self.assertEqual((self.calls(), self.said), ([], []))

    def test_the_switch(self):
        """On by default (a board set up is the opt-in); `false` in the base's settings turns it off."""
        spec = features.KNOWN["board-cards"]
        self.assertEqual((spec["default"], spec["built"], spec.get("requires")), (True, True, None))
        self.assertEqual(boardcards.SWITCH, "board-cards")
        write_harness(self.checkout)
        self.assertIsNotNone(self.cards())
        self.assertIsNone(self.cards({"format": 1, "features": {"board-cards": False}}))
        self.assertEqual(self.calls(), [], "opening reads no GitHub")

    def test_a_board_that_cannot_be_used_is_said_once(self):
        write_harness(self.checkout, dict(BOARD, columns={"in_progress": "In progress"}))
        self.assertIsNone(self.cards())
        self.assertEqual(len(self.said), 1)
        self.assertIn("sprint.board.columns has no blocked, in_review, done", self.said[0])

    def test_needs_human_not_owned_is_never_written(self):
        """D1: a field not on `owned` is not written — the columns still are."""
        write_harness(self.checkout, dict(BOARD, owned=["Guild board"]))
        self.set_rules(project_rules([101]))
        self.cards().want(101, boardcards.IN_PROGRESS)
        self.assertEqual(self.edits(), [("PVTI_101", "F_COL", "O_IP")])

    def test_project_calls_retry_classes(self):
        """The reads are READ, item-add / item-edit REPEATABLE (item-add answers the card the project has)."""
        self.assertEqual(github.call_kind(["project", "view", "7"]), github.READ)
        self.assertEqual(github.call_kind(["project", "field-list", "7"]), github.READ)
        self.assertEqual(github.call_kind(["project", "item-add", "7"]), github.REPEATABLE)
        self.assertEqual(github.call_kind(["project", "item-edit", "--id", "x"]), github.REPEATABLE)
        self.assertEqual(github.call_kind(["project", "item-delete", "7"]), github.ONCE)

    def test_another_owner_is_refused_before_gh(self):
        """The project's owner is the repository's (board.md D10) — any other is refused without a call."""
        with self.assertRaises(ValueError):
            github.project_ids(self.gh, "someone-else", 7, "Guild board")
        self.assertEqual(self.calls(), [])


class Moves(World):
    def setUp(self):
        super().setUp()
        write_harness(self.checkout)

    def test_columns_follow_the_wishes_and_the_card_is_added_once(self):
        """Start → In progress (Needs human cleared); a stop → Blocked + needs-human; one item-add for the Issue, the
        project's ids read once; the ledger says what was written."""
        self.set_rules(project_rules([101]))
        c = self.cards()
        c.want(101, boardcards.IN_PROGRESS)
        c.want(101, boardcards.BLOCKED, "needs-human")
        c.want(101, boardcards.BLOCKED, "needs-human")             # the same wish again: no call
        self.assertEqual(self.edits(), [("PVTI_101", "F_COL", "O_IP"), ("PVTI_101", "F_NH", None),
                                        ("PVTI_101", "F_COL", "O_BL"), ("PVTI_101", "F_NH", "needs-human")])
        self.assertEqual(len(self.adds()), 1)
        self.assertEqual([a[1] for a in self.calls()].count("view"), 1)
        self.assertEqual([a[1] for a in self.calls()].count("field-list"), 1)
        self.assertFalse([a for a in self.calls() if a[:2] == ["project", "item-list"]], "no card is read")
        led = boardcards.load(self.sp)
        self.assertEqual((led["cards"]["101"]["have"], led["cards"]["101"]["have_why"], led["writes"]),
                         ("blocked", "needs-human", 2))
        self.assertEqual(boardcards.facts(self.sp)["columns"]["blocked"], 1)

    def test_no_second_card_in_a_later_run(self):
        """The ledger keeps the card's item id: a later run writes it without an item-add."""
        self.set_rules(project_rules([101]))
        self.cards().want(101, boardcards.IN_PROGRESS)
        self.set_rules(project_rules([101]))
        self.cards().want(101, boardcards.IN_REVIEW)
        self.assertEqual(self.adds(), [])
        self.assertEqual(self.edits()[0], ("PVTI_101", "F_COL", "O_IR"))

    def test_a_failed_write_is_tried_again_then_given_up(self):
        """D9: a failed write is counted and tried at the next chance; past BOARD_WRITE_TRIES it is given up — nothing
        raises."""
        rules = project_rules([101])
        rules[-1] = failing(rules[-1])
        self.set_rules(rules)
        c = self.cards()
        c.want(101, boardcards.IN_PROGRESS)
        led = boardcards.load(self.sp)
        self.assertEqual((led["cards"]["101"]["tries"], led["failed"], led["cards"]["101"]["have"]), (1, 1, None))
        c.sweep()
        c.sweep()
        led = boardcards.load(self.sp)
        self.assertEqual((led["cards"]["101"]["tries"], led["cards"]["101"]["gave_up"], led["gave_up"]), (3, True, 1))
        n = len(self.calls())
        c.sweep(force=True)
        self.assertEqual(len(self.calls()), n, "a given-up card is not tried again")
        self.set_rules(project_rules([101]))
        c.want(101, boardcards.IN_REVIEW)                           # a new wish: tried again
        self.assertEqual(self.edits()[0], ("PVTI_101", "F_COL", "O_IR"))
        self.assertEqual(boardcards.facts(self.sp)["pending"], 0)

    def test_the_next_chance_writes_what_failed(self):
        rules = project_rules([101])
        rules[-1] = failing(rules[-1])
        self.set_rules(rules)
        c = self.cards()
        c.want(101, boardcards.IN_PROGRESS)
        self.set_rules(project_rules([101]))
        c.sweep()
        self.assertEqual(self.edits()[0], ("PVTI_101", "F_COL", "O_IP"))
        self.assertEqual(boardcards.load(self.sp)["cards"]["101"]["have"], "in_progress")

    def test_a_rate_limit_ends_this_chance(self):
        rules = project_rules([101, 102])
        rules[-1] = failing(rules[-1], "API rate limit exceeded (HTTP 403)")
        self.set_rules(rules)
        c = self.cards()
        c.led["cards"]["101"] = dict(boardcards.new_card(), want="in_progress", item="PVTI_101")
        c.led["cards"]["102"] = dict(boardcards.new_card(), want="in_progress", item="PVTI_102")
        c.flush()
        self.assertEqual(len(self.edits()), 1, "the second card waits for the next chance")
        self.assertEqual(boardcards.load(self.sp)["errors"][-1]["code"], "rate-limited")

    def test_a_board_that_does_not_match_is_off_for_the_run(self):
        """A column renamed on the board: no item write in this run, one warning; the next run tries again."""
        self.set_rules(project_rules([101], options={k: v for k, v in OPT.items() if k != "Blocked"}))
        c = self.cards()
        c.want(101, boardcards.IN_PROGRESS)
        c.want(102, boardcards.BLOCKED, "needs-human")
        self.assertEqual((self.adds(), self.edits()), ([], []))
        self.assertEqual(len([s for s in self.said if "no card is moved in this run" in s]), 1)
        self.assertEqual(boardcards.load(self.sp)["off"], "mismatch")
        self.assertEqual(self.cards().led["off"], None)

    def test_an_unreadable_project_three_times_is_off(self):
        rules = project_rules([101])
        rules[0] = failing(rules[0], "HTTP 404 Not Found")
        self.set_rules(rules)
        c = self.cards()
        for _ in range(defaults.BOARD_RESOLVE_TRIES + 2):
            c.want(101, boardcards.IN_PROGRESS)
            c.sweep(force=True)
        views = [a for a in self.calls() if a[:2] == ["project", "view"]]
        self.assertEqual(len(views), defaults.BOARD_RESOLVE_TRIES)
        self.assertEqual(boardcards.load(self.sp)["off"], "unreadable")

    def test_merged_moves_to_done_and_stays(self):
        """P5/P6: an In review card whose pull request merged → Done; a later run's `done` of it keeps it Done."""
        self.set_rules(project_rules([101, 102]) + [pull(1001), pull(1002, merged=False)])
        c = self.cards()
        c.want(101, boardcards.IN_REVIEW, pr=1001)
        c.want(102, boardcards.IN_REVIEW, pr=1002)
        self.set_rules(project_rules([101, 102]) + [pull(1001), pull(1002, merged=False)])
        c.sweep(force=True)
        self.assertEqual(self.edits(), [("PVTI_101", "F_COL", "O_DN"), ("PVTI_101", "F_NH", None)])
        self.t += 60
        n = len(self.calls())
        c.sweep()
        self.assertEqual(len(self.calls()), n, "not read again before BOARD_SWEEP_S")
        c.want(101, boardcards.IN_REVIEW, pr=1001)
        self.assertEqual(boardcards.load(self.sp)["cards"]["101"]["have"], "done")
        self.assertEqual(len(self.calls()), n)


class ColumnOf(unittest.TestCase):
    def test_every_outcome(self):
        O, B = codes.MemberOutcome, codes.MemberBlock

        def row(outcome, **kw):
            return dict({"issue": 1, "outcome": outcome, "block": None, "pr": None, "started": "x",
                         "stop_reason": None}, **kw)
        self.assertEqual(boardcards.column_of(row(O.DONE.value, pr=9)), ("in_review", None))
        self.assertEqual(boardcards.column_of(row(O.DONE.value)), ("in_review", "pr-unknown"))
        self.assertEqual(boardcards.column_of(row(O.CLOSED.value)), ("done", None))
        self.assertEqual(boardcards.column_of(row(O.STOPPED.value, stop_reason="blocked")), ("blocked", "needs-human"))
        self.assertEqual(boardcards.column_of(row(O.FAILED.value, stop_reason="worktree_create")),
                         ("blocked", "failed:worktree-create"))
        self.assertEqual(boardcards.column_of(row(O.FAILED.value)), ("blocked", "failed:engine"))
        self.assertEqual(boardcards.column_of(row(O.REFUSED.value, stop_reason="open-closing-pr")),
                         ("blocked", "refused:open-closing-pr"))
        self.assertIsNone(boardcards.column_of(row(O.REFUSED.value, started=None)), "never started: the card stays")
        self.assertEqual(boardcards.column_of(row(O.BLOCKED.value, block=B.ATTENDED_RUN.value)),
                         ("blocked", "attended-run"))
        for b in (B.DEP_NOT_DONE, B.UPSTREAM, B.BASE_UNRESOLVED, B.REPO_BUSY, B.DEP_UNMERGED):
            self.assertIsNone(boardcards.column_of(row(O.BLOCKED.value, block=b.value)), b)
        self.assertIsNone(boardcards.column_of(row(O.STOPPED.value, block=B.QUOTA.value)), "the quota is a wait")
        self.assertIsNone(boardcards.column_of(row(O.STOPPED.value, stop_reason="prerequisite-wait")),
                          "1.5.7 P5: a prerequisite wait asks nobody")
        self.assertIsNone(boardcards.column_of(row(O.STOPPED.value, stop_reason="epic-waiting"), "needs_human"),
                          "1.5.13 D (X2): an epic member waiting for its children asks nobody")
        self.assertEqual(boardcards.column_of(row(O.STOPPED.value, stop_reason="epic-unreadable"), "needs_human"),
                         ("blocked", "needs-human"))
        self.assertEqual(boardcards.column_of(row(O.STOPPED.value, stop_reason="epic-waiting"), "needs_human", True),
                         ("blocked", "needs-human"), "escalated by a person: it waits for one")
        # 1.5.10 M (D §6-3): the member's stop status (member-end data.stop_status) — needs_leader asks nobody
        self.assertIsNone(boardcards.column_of(row(O.STOPPED.value, stop_reason="blocked"), "needs_leader"),
                          "the leader is called again: no Needs human card")
        self.assertEqual(boardcards.column_of(row(O.STOPPED.value, stop_reason="blocked"), "needs_human"),
                         ("blocked", "needs-human"))


class SprintRun(TS.Case):
    """The sprint supervisor: the cards move at the members' starts and ends, the run's end sweeps the merged ones; a
    board whose every call fails changes nothing of the run."""

    def setUp(self):
        super().setUp()
        self.ghlog = os.path.join(self.tmp, "ghlog")
        self.rules_file = os.path.join(self.tmp, "rules.json")
        self.env = fakes.fake_env(base={"PATH": os.environ.get("PATH", ""), "HOME": self.tmp},
                                  gh_fixtures=self.rules_file, gh_log=self.ghlog)
        write_harness(self.tmp)

    def rules(self, rules):
        with open(self.rules_file, "w", encoding="utf-8") as f:
            json.dump({"rules": rules}, f)

    def edits(self):
        return [(a[a.index("--id") + 1], a[a.index("--single-select-option-id") + 1])
                for a in (c["argv"] for c in fakes.gh_calls(self.ghlog))
                if a[:2] == ["project", "item-edit"] and "--single-select-option-id" in a]

    def test_the_cards_follow_the_members(self):
        self.script[102] = [(10, TS.state(102, done=False, stop={"reason": "blocked"}))]
        self.rules(project_rules([101, 102, 103]) + [pull(1001), pull(1003, merged=False)])
        self.run_sprint()
        self.finished_ok()
        self.assertEqual(self.outcomes(), {101: "done", 102: "stopped", 103: "done"})
        self.assertEqual(self.edits(), [("PVTI_101", "O_IP"), ("PVTI_101", "O_IR"), ("PVTI_102", "O_IP"),
                                        ("PVTI_102", "O_BL"), ("PVTI_103", "O_IP"), ("PVTI_103", "O_IR"),
                                        ("PVTI_101", "O_DN")])
        self.assertEqual(len([c for c in fakes.gh_calls(self.ghlog) if c["argv"][:2] == ["project", "item-add"]]), 3)
        st = sprint.status_report(self.sp)["board"]
        self.assertEqual((st["writes"], st["columns"]), (7, {"in_progress": 0, "blocked": 1, "in_review": 1,
                                                              "done": 1}))
        out = io.StringIO()
        sprint.status(self.sp, out)
        self.assertIn("- board #7: last write ", out.getvalue())

    def test_a_board_that_fails_changes_nothing_of_the_run(self):
        self.rules([failing(r) for r in project_rules([101, 102, 103])])
        self.run_sprint()
        self.finished_ok()
        self.assertEqual(self.outcomes(), {101: "done", 102: "done", 103: "done"})
        self.assertEqual(self.edits(), [])
        self.assertEqual([l["event"] for l in self.log()],
                         ["sprint-start", "base-check"] + ["member-start", "member-end"] * 3 + ["sprint-end"])

    def test_no_board_no_gh_call(self):
        os.unlink(os.path.join(self.tmp, defaults.HARNESS_SETTINGS))
        self.rules([])
        self.run_sprint()
        self.finished_ok()
        self.assertEqual(fakes.gh_calls(self.ghlog), [])


class FlowRun(TF.Case):
    def setUp(self):
        super().setUp()
        self.ghlog = os.path.join(self.tmp, "ghlog")
        self.rules_file = os.path.join(self.tmp, "rules.json")
        self.env = fakes.fake_env(base={"PATH": os.environ.get("PATH", ""), "HOME": self.tmp,
                                        "CLAUDE_CONFIG_DIR": os.path.join(self.tmp, "acct-b")},
                                  gh_fixtures=self.rules_file, gh_log=self.ghlog)
        write_harness(self.tmp)

    def test_the_flow_moves_its_items_cards(self):
        self.issues = [TF.ready(101), TF.ready(102)]
        self.script[102] = [(10, TS.state(102, done=False, stop={"reason": "blocked"}))]
        with open(self.rules_file, "w", encoding="utf-8") as f:
            json.dump({"rules": project_rules([101, 102]) + [pull(1001)]}, f)
        self.run_flow()
        edits = [(a[a.index("--id") + 1], a[a.index("--single-select-option-id") + 1])
                 for a in (c["argv"] for c in fakes.gh_calls(self.ghlog))
                 if a[:2] == ["project", "item-edit"] and "--single-select-option-id" in a]
        self.assertEqual(edits, [("PVTI_101", "O_IP"), ("PVTI_101", "O_IR"),
                                 ("PVTI_101", "O_DN"),                       # the merged sweep at the next boundary
                                 ("PVTI_102", "O_IP"), ("PVTI_102", "O_BL")])
        self.assertEqual(boardcards.facts(self.fp)["columns"]["done"], 1, "flow facts' board block")


if __name__ == "__main__":
    unittest.main()
