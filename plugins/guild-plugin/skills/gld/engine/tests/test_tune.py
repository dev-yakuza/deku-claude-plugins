"""1.5.0 item 1 (v150/1-retro-tune-design.md §2, §3, §8) — tune.py: the rules over synthetic segments, one change a
checkpoint, the cooldown, the judgment of the next checkpoint, taking back and freezing, a person's word, the ledger."""

import copy
import json
import os
import tempfile
import unittest

from gxengine import codes, defaults, paths as pathsmod, schema, tune
from tests.helpers import fakes

AT = "2026-12-12T{:02d}:00:00Z"
LIMITS = {"max_open_prs": 3, "max_human_waits": 3, "max_usd": 100.0, "max_issues": None, "every": 5, "idle_exit_s": 3600.0}
HOUR = 3600.0


def seg(k, *, merge=0.0, human=0.0, review=None, answer=None, signals=7, items=5, run=1, older=0, closed=3):
    """A closed segment: `items` items of one hour each in the closing run (`older` more of the run before), the waits
    and medians in hours."""
    def member(r):
        return {"issue": 1, "run": r, "outcome": "done", "started": "2026-12-12T01:00:00Z", "ended": "2026-12-12T02:00:00Z"}
    return {"segment": k, "runs": sorted({run} | ({run - 1} if older else set())),
            "waits": {"window": 0.0, "quota": 0.0, "base": 0.0, "merge": merge * HOUR, "human": human * HOUR, "idle": 99.0},
            "evolve_signals": signals, "members": [member(run - 1)] * older + [member(run)] * items,
            "facts": {"review_wait_median_s": None if review is None else review * HOUR,
                      "review_closed": 0 if review is None else closed,
                      "answer_wait_median_s": None if answer is None else answer * HOUR,
                      "answer_closed": 0 if answer is None else closed}}


def kinds(rows):
    return [(r["kind"], r["knob"], r.get("from"), r.get("to")) for r in rows]


class Tables(unittest.TestCase):
    def test_the_closed_list(self):
        t = tune.load_tables()
        self.assertEqual(tune.knob_names(), ["max_open_prs", "max_human_waits", "every", "maintenance_share"])
        self.assertEqual([k["default"] for k in t["knobs"]],
                         [defaults.FLOW_MAX_OPEN_PRS, defaults.FLOW_MAX_HUMAN_WAITS, defaults.FLOW_EVERY,
                          defaults.FLOW_MAINT_SHARE_MAX])
        self.assertEqual([(k["min"], k["max"], k["step"]) for k in t["knobs"]],
                         [(1, 5, 1), (1, 5, 1), (3, 10, 1), (0, 3, 1)])
        self.assertLessEqual(set(t["evaluate"]["halts_exempt"]), set(codes.FlowHalt.values()))

    def test_every_halt_is_classified(self):
        """1.5.6 E7 (the kind, every FlowHalt value): a halt since a change judges it worse only when a tuned cap or
        the flow's own run can bring the flow to it — the open-PR and the human-wait caps held FLOW_WAIT_MAX_S, the
        flow's engine-caused stops in a row (the design's flow-caused incident). Every other halt is exempt; a new
        FlowHalt value fails here until it is put on one side."""
        by_cap = {codes.FlowHalt.BACKPRESSURE.value, codes.FlowHalt.HUMAN_QUEUE.value,
                  codes.FlowHalt.FAILURE_STREAK.value}
        exempt = set(tune.load_tables()["evaluate"]["halts_exempt"])
        self.assertEqual(exempt | by_cap, set(codes.FlowHalt.values()))
        self.assertEqual(exempt & by_cap, set())

    def test_the_schema_names_the_codes_and_the_knobs(self):
        s = schema.load_schema("flow-tune-line")
        self.assertEqual(s["$defs"]["knob"]["enum"], tune.knob_names())
        arms = [k for a in s["anyOf"] for k in a["properties"]["kind"]["enum"]]
        self.assertEqual(sorted(arms), sorted(codes.TuneKind.values()))
        verdicts = next(a for a in s["anyOf"] if "verdict" in a["properties"])["properties"]["verdict"]["enum"]
        self.assertEqual(verdicts, codes.TuneVerdict.values())

    def test_a_bad_table_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(tune.RULES_FILE, encoding="utf-8") as f:
                good = json.load(f)
            for name, change in (("an unknown measure", lambda r: r["rules"]["every"]["up"].append(["luck", ">=", 1])),
                                 ("a knob without a rule", lambda r: r["rules"].pop("every")),
                                 ("no evaluate", lambda r: r.pop("evaluate")),
                                 ("a halt that is none", lambda r: r["evaluate"]["halts_exempt"].append("engine-eror"))):
                bad = copy.deepcopy(good)
                change(bad)
                path = os.path.join(tmp, "r.json")
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(bad, f)
                with self.subTest(name), self.assertRaises(tune.TuneError):
                    tune.load_tables(rules_path=path)


class Measures(unittest.TestCase):
    def test_shares_count_the_closing_run_only(self):
        """The file's waits are the closing run's (F1-6), so the item time beside them is that run's too."""
        m = tune.measures(seg(2, merge=5.0, older=4))
        self.assertEqual((m["merge_wait_share"], m["human_wait_share"]), (0.5, 0.0))
        self.assertIsNone(tune.measures(seg(2, merge=5.0, items=2, older=4))["merge_wait_share"], "two items of the run")

    def test_a_file_of_before_has_no_facts(self):
        s = seg(1)
        del s["facts"]
        m = tune.measures(s)
        self.assertEqual((m["review_wait_h"], m["review_closed"], m["answer_wait_h"]), (None, 0, None))

    def test_signals(self):
        m = tune.measures(seg(3, signals=3), [seg(1, signals=2), seg(2, signals=4)])
        self.assertEqual((m["not_due_streak"], m["signals_over_threshold"], m["signals_fell"]), (3, 0.6, 1))
        m = tune.measures(seg(3, signals=None), [seg(2, signals=4)])
        self.assertEqual((m["not_due_streak"], m["signals_over_threshold"], m["signals_fell"]), (0, None, None))

    def test_an_open_wait_is_a_lower_bound(self):
        self.assertEqual(tune.wait_median([(10, False), (20, False), (1, True)]), (15.0, 2), "just opened says nothing")
        self.assertEqual(tune.wait_median([(10, False), (90, True), (80, True)]), (80.0, 1), "long open ones do")
        self.assertEqual(tune.wait_median([(50, True)]), (50.0, 0))
        self.assertEqual(tune.wait_median([]), (None, 0))
        got = tune.wait_facts([{"review_wait_s": 60.0, "review_open": False, "human_wait_s": None, "human_ongoing": False},
                               {"review_wait_s": None, "review_open": False, "human_wait_s": 5.0, "human_ongoing": True}])
        self.assertEqual(got, {"review_wait_median_s": 60.0, "review_closed": 1, "answer_wait_median_s": 5.0,
                               "answer_closed": 0})


def share(segment, used=0, cap=2, starts=10, skipped=()):
    """`segment` with the rt7 share facts of features.maintenance (the flow's checkpoint)."""
    return dict(segment, maintenance={"security_open": 0, "error": None, "at": "checkpoint",
                                      "share": {"used": used, "max": cap, "starts": starts, "skipped": list(skipped)}})


SHARED = dict(LIMITS, maintenance_share=2)


class Share(unittest.TestCase):
    """1.5.0 rt7: maintenance_share — up after two checkpoints in a row that held a dependency Issue back share-full,
    down when a whole window of new starts left the share unused and held nothing back; not a cap of the run (the
    switch off) → never looked at."""

    def one(self, segment, previous, limits=SHARED, rows=()):
        got = tune.checkpoint(segment, previous, limits, list(rows), at=AT.format(3))
        for r in got:
            schema.validate(r, "flow-tune-line")
        return kinds(got)

    def test_the_measures(self):
        m = tune.measures(share(seg(3), used=2, skipped=[7, 9]), [share(seg(1), skipped=[7]), share(seg(2), used=2,
                                                                                                    skipped=[7])])
        self.assertEqual((m["share_full"], m["share_left"], m["share_starts"], m["share_full_streak"]), (2, 0, 10, 3))
        m = tune.measures(share(seg(3), used=2, skipped=[7]), [share(seg(1), skipped=[7]), seg(2)])
        self.assertEqual(m["share_full_streak"], 1, "a segment without share facts breaks the row")
        m = tune.measures(seg(2), [share(seg(1), skipped=[7])])
        self.assertEqual((m["share_full"], m["share_left"], m["share_starts"], m["share_full_streak"]),
                         (None, None, None, 0), "the switch off: nothing to go by")
        bad = dict(seg(2), maintenance={"error": "refused", "share": {"used": "2"}})
        self.assertIsNone(tune.measures(bad)["share_full"])

    def test_each_way(self):
        held = share(seg(2), used=2, skipped=[7])
        for name, segment, previous, want in (
                ("held back twice in a row", held, [share(seg(1), used=2, skipped=[7])],
                 [("applied", "maintenance_share", 2, 3)]),
                ("held back once", held, [share(seg(1), used=1)], []),
                ("unused over a whole window", share(seg(2), used=0), [share(seg(1))],
                 [("applied", "maintenance_share", 2, 1)]),
                ("unused, but fewer new starts than the window", share(seg(2), used=0, starts=6), [share(seg(1))], []),
                ("unused now, but one was held back in the segment", share(seg(2), used=1, skipped=[7]),
                 [share(seg(1))], []),
                ("filled", share(seg(2), used=2), [share(seg(1))], []),
                ("no share facts (features.maintenance off)", seg(2), [seg(1)], [])):
            with self.subTest(name):
                self.assertEqual(self.one(segment, previous), want)

    def test_not_a_cap_of_the_run_is_left_alone(self):
        held = share(seg(2), used=2, skipped=[7])
        self.assertEqual(self.one(held, [share(seg(1), skipped=[7])], limits=LIMITS), [])

    def test_the_ends(self):
        held, before = share(seg(2), cap=3, used=3, skipped=[7]), [share(seg(1), skipped=[7])]
        self.assertEqual(self.one(held, before, limits=dict(SHARED, maintenance_share=3)), [])
        self.assertEqual(self.one(share(seg(2), cap=0), [share(seg(1))], limits=dict(SHARED, maintenance_share=0)), [],
                         "0 has nothing left to give: share_left 0")

    def test_held_back_again_after_a_lowering_takes_it_back(self):
        r = Run()
        r.limits = dict(SHARED)
        r.close(share(seg(1)))
        self.assertEqual(kinds(r.close(share(seg(2)))), [("applied", "maintenance_share", 2, 1)])
        self.assertEqual(r.limits["maintenance_share"], 1)
        new = r.close(share(seg(3), cap=1, used=1, skipped=[7]))
        self.assertEqual((new[0]["verdict"], kinds(new[1:])), ("worse", [("reverted", "maintenance_share", 1, 2)]))
        self.assertEqual(r.limits["maintenance_share"], 2)

    def test_raised_and_nothing_held_back_after_is_kept(self):
        r = Run()
        r.limits = dict(SHARED)
        r.close(share(seg(1), used=2, skipped=[7]))
        self.assertEqual(kinds(r.close(share(seg(2), used=2, skipped=[7]))), [("applied", "maintenance_share", 2, 3)])
        new = r.close(share(seg(3), cap=3, used=3))
        self.assertEqual(new[0]["verdict"], "kept")
        self.assertEqual(r.limits["maintenance_share"], 3)


class Propose(unittest.TestCase):
    def one(self, segment, previous=None, limits=LIMITS, rows=(), **kw):
        previous = [seg(segment["segment"] - 1)] if previous is None else previous
        got = tune.checkpoint(segment, previous, limits, list(rows), at=AT.format(3), **kw)
        for r in got:
            schema.validate(r, "flow-tune-line")
        return kinds(got)

    def test_each_knob_each_way(self):
        for name, segment, previous, want in (
                ("many merge waits, quick reviews", seg(2, merge=5, review=9), None, [("applied", "max_open_prs", 3, 4)]),
                ("… and slow reviews", seg(2, merge=5, review=30), None, []),
                ("… and no review ended", seg(2, merge=5, review=9, closed=0), None, []),
                ("few merge waits", seg(2, merge=1, review=9), None, []),
                ("reviews of three days", seg(2, review=72), None, [("applied", "max_open_prs", 3, 2)]),
                ("many human waits, quick answers", seg(2, human=2, answer=2), None, [("applied", "max_human_waits", 3, 4)]),
                ("… and slow ones", seg(2, human=2, answer=9), None, []),
                ("answers of a day", seg(2, answer=24), None, [("applied", "max_human_waits", 3, 2)]),
                ("never enough signals", seg(2, signals=1), [seg(1, signals=2)], [("applied", "every", 5, 6)]),
                ("once not enough", seg(2, signals=1), None, []),
                ("many signals after an evolve", seg(2, signals=15), [seg(1, signals=40)], [("applied", "every", 5, 4)]),
                ("signals nobody evolves", seg(2, signals=223), [seg(1, signals=188)], []),
                ("nothing", seg(2), None, [])):
            with self.subTest(name):
                self.assertEqual(self.one(segment, previous), want)

    def test_only_one_in_the_lists_order(self):
        """12-01: one at a time — three rules hold, the first knob of the list moves."""
        s, before = seg(2, merge=5, human=5, review=9, answer=2, signals=1), [seg(1, signals=1)]
        self.assertEqual(self.one(s, before), [("applied", "max_open_prs", 3, 4)])
        self.assertEqual(self.one(s, before, pinned=("max_open_prs",)), [("applied", "max_human_waits", 3, 4)])
        self.assertEqual(self.one(s, before, pinned=("max_open_prs", "max_human_waits")), [("applied", "every", 5, 6)])

    def test_not_enough_to_go_by(self):
        s = seg(1, merge=5, review=9)
        self.assertEqual(self.one(s, previous=[]), [], "the first segment has nothing before it")
        self.assertEqual(self.one(seg(2, merge=5, review=9), limits=dict(LIMITS, every=6)), [], "five items of six")

    def test_the_ends_of_the_range(self):
        up, down = seg(2, merge=5, review=9), seg(2, review=80)
        self.assertEqual(self.one(up, limits=dict(LIMITS, max_open_prs=5)), [])
        self.assertEqual(self.one(down, limits=dict(LIMITS, max_open_prs=1)), [])
        self.assertEqual(self.one(down, limits=dict(LIMITS, max_open_prs=12)), [], "a person's own number is left alone")

    def test_farther_than_two_from_the_default_is_only_suggested(self):
        s, before = seg(2, signals=1, items=8), [seg(1, signals=2)]
        self.assertEqual(self.one(s, before, limits=dict(LIMITS, every=7)), [("suggested", "every", 7, 8)])
        rows = tune.checkpoint(s, before, dict(LIMITS, every=7), [], at=AT.format(3))
        self.assertEqual(tune.values(rows), {}, "a suggestion sets nothing")
        self.assertEqual(self.one(seg(3, signals=1, items=8), before, limits=dict(LIMITS, every=7), rows=rows), [],
                         "and is not said again within the cooldown")

    def test_the_same_facts_the_same_lines(self):
        args = (seg(2, merge=5, review=9), [seg(1)], LIMITS, [])
        self.assertEqual(tune.checkpoint(*args, at=AT.format(3)), tune.checkpoint(*copy.deepcopy(args), at=AT.format(3)))


class Run:
    """Checkpoints one after the other over one ledger — the caps as the flow has them."""

    def __init__(self):
        self.rows, self.segs, self.limits, self.halts, self.pinned = [], [], dict(LIMITS), [], ()

    def close(self, segment):
        new = tune.checkpoint(segment, list(self.segs), self.limits, self.rows, at=AT.format(segment["segment"]),
                              halts=self.halts, pinned=self.pinned)
        self.rows += new
        self.segs.append(segment)
        self.sync()
        return new

    def sync(self):
        self.limits.update({k: v["value"] for k, v in tune.values(self.rows).items()})


class Judge(unittest.TestCase):
    def setUp(self):
        self.r = Run()
        self.r.close(seg(1))
        self.r.close(seg(2, merge=5, review=9))
        self.assertEqual(self.r.limits["max_open_prs"], 4)

    def verdict(self, segment):
        new = self.r.close(segment)
        self.assertEqual(new[0]["kind"], "evaluated")
        return new[0]["verdict"], kinds(new[1:])

    def test_better_is_kept(self):
        self.assertEqual(self.verdict(seg(3, merge=2, review=9)), ("kept", []))
        self.assertEqual((self.r.rows[-1]["before"], self.r.rows[-1]["after"]), (0.5, 0.2857))
        self.assertEqual(self.r.limits["max_open_prs"], 4)

    def test_a_little_worse_is_inconclusive_and_stays(self):
        self.assertEqual(self.verdict(seg(3, merge=6, review=9))[0], "inconclusive")       # 0.5 → 0.545
        self.assertEqual(self.r.limits["max_open_prs"], 4)

    def test_not_measurable_is_inconclusive(self):
        self.assertEqual(self.verdict(seg(3, merge=6, items=2, older=3, review=9))[0], "inconclusive")
        self.assertEqual(self.r.rows[-1]["why"], "not-measured")

    def test_worse_is_taken_back_and_nothing_else_moves(self):
        """The only change of that checkpoint is the one taken back — although max_human_waits' rule holds too."""
        got = self.verdict(seg(3, merge=30, human=12, review=9, answer=2))
        self.assertEqual(got, ("worse", [("reverted", "max_open_prs", 4, 3)]))
        self.assertEqual(self.r.limits["max_open_prs"], 3)
        self.assertEqual(self.r.rows[-1]["by"], "engine")

    def test_a_halt_of_the_flow_since_is_worse(self):
        self.r.halts = [(AT.format(1), "engine-error"), (AT.format(2), "backpressure")]
        self.assertEqual(self.verdict(seg(3, merge=1, review=9)), ("worse", [("reverted", "max_open_prs", 4, 3)]))
        self.assertEqual(self.r.rows[-2]["why"], "halt:backpressure")

    def test_a_halt_no_cap_brings_about_is_not(self):
        """1.5.6 E7 (ops/v150-f1t-impl-report.md §7): a plugin update under the flow (engine-error), a red base, a
        boundary check, a disk that cannot be written — none of them takes the change back."""
        self.r.halts = [(AT.format(2), h) for h in ("engine-error", "base-red", "boundary", "marker-unwritable")]
        self.assertEqual(self.verdict(seg(3, merge=1, review=9))[0], "kept")

    def test_a_persons_stop_the_quota_and_the_budget_are_not(self):
        """Nor 1.4.3's idle-wait (1.5.0 merge 4): another engine or a clock held the queue a day — not the caps' doing."""
        self.r.halts = [(AT.format(1), "engine-error")] + [(AT.format(2), h) for h in ("signal", "quota", "budget",
                                                                                      "other-host", "idle-wait")]
        self.assertEqual(self.verdict(seg(3, merge=1, review=9))[0], "kept", "nor a halt before the change")

    def test_another_knob_may_move_once_it_is_judged(self):
        self.assertEqual(self.verdict(seg(3, merge=2, human=5, review=9, answer=2)),
                         ("kept", [("applied", "max_human_waits", 3, 4)]))

    def test_the_cooldown(self):
        """Changed at checkpoint 2: not again at 3 and 4, at 5 it may."""
        for k in (3, 4):
            self.r.close(seg(k, merge=5, review=9))
            self.assertEqual(self.r.limits["max_open_prs"], 4, k)
        self.r.close(seg(5, merge=5, review=9))
        self.assertEqual(self.r.limits["max_open_prs"], 5)

    def test_taken_back_twice_is_frozen(self):
        self.r.close(seg(3, merge=20, review=9))                   # back to 3
        for k in (4, 5):
            self.r.close(seg(k, merge=5, review=9))
        self.r.close(seg(6, merge=5, review=9))                    # the cooldown is over: 4 again
        self.assertEqual(self.r.limits["max_open_prs"], 4)
        new = self.r.close(seg(7, merge=20, review=9))
        self.assertEqual(kinds(new)[1:], [("reverted", "max_open_prs", 4, 3), ("frozen", "max_open_prs", None, None)])
        for k in (8, 9, 10, 11):
            self.r.close(seg(k, merge=5, review=9))
        self.assertEqual(self.r.limits["max_open_prs"], 3, "frozen: not again")
        self.r.rows += tune.human_unfreeze(self.r.rows, "max_open_prs", at=AT.format(12), segment=12)
        self.r.close(seg(12, merge=5, review=9))
        self.assertEqual(self.r.limits["max_open_prs"], 4)
        self.r.close(seg(13, merge=20, review=9))
        self.assertEqual((self.r.limits["max_open_prs"], tune.frozen(self.r.rows)), (3, []), "counted anew since")


class Person(unittest.TestCase):
    def setUp(self):
        self.r = Run()
        self.r.close(seg(1))
        self.r.close(seg(2, merge=5, review=9))

    def test_revert(self):
        got = tune.human_revert(self.r.rows, at=AT.format(4), segment=3)
        self.assertEqual((kinds(got), got[0]["by"], got[0]["id"]), ([("reverted", "max_open_prs", 4, 3)], "human",
                                                                    "t:2:max_open_prs"))
        self.assertEqual(kinds(tune.human_revert(self.r.rows, "t:2:max_open_prs", at=AT.format(4), segment=3)), kinds(got))
        self.r.rows += got
        self.r.sync()
        self.assertEqual(self.r.limits["max_open_prs"], 3)
        for ident in (None, "t:2:max_open_prs", "t:9:every"):
            with self.subTest(ident=ident), self.assertRaises(tune.TuneError):
                tune.human_revert(self.r.rows, ident, at=AT.format(4), segment=3)
        self.assertEqual(self.r.close(seg(3, merge=5, review=9)), [], "nothing to judge, and the cooldown starts again")

    def test_reset(self):
        self.r.close(seg(3, merge=2, human=5, review=9, answer=2))
        got = tune.human_reset(self.r.rows, at=AT.format(4), segment=4)
        self.assertEqual(kinds(got), [("reverted", "max_open_prs", 4, 3), ("reverted", "max_human_waits", 4, 3)])
        self.r.rows += got
        self.r.sync()
        self.assertEqual(self.r.limits, LIMITS)
        self.assertEqual(tune.human_reset(self.r.rows, at=AT.format(4), segment=4), [])
        self.assertEqual(tune._reverts(self.r.rows, "max_open_prs"), 0, "a reset is not a failed adjustment")

    def test_freeze(self):
        self.r.rows += tune.human_freeze(self.r.rows, "max_human_waits", at=AT.format(4), segment=3)
        self.assertEqual(kinds(self.r.close(seg(3, merge=2, human=5, review=9, answer=2))),
                         [("evaluated", "max_open_prs", None, None)])
        for call, knob in ((tune.human_freeze, "max_human_waits"), (tune.human_unfreeze, "every"),
                           (tune.human_freeze, "max_usd")):
            with self.subTest(knob=knob), self.assertRaises(tune.TuneError):
                call(self.r.rows, knob, at=AT.format(4), segment=3)

    def test_a_flag_replaces_the_adjustment(self):
        """The person's flag is the newest word: after its run the ledger does not bring the adjustment back."""
        got = tune.pin(self.r.rows, {"max_open_prs": 2, "every": 8}, at=AT.format(4), segment=3)
        self.assertEqual([(r["kind"], r["knob"], r["to"]) for r in got], [("pinned", "max_open_prs", 2)],
                         "a knob the ledger does not hold needs no line")
        self.r.rows += got
        self.assertEqual(tune.values(self.r.rows), {"max_open_prs": {"value": 2, "id": None}})
        self.assertEqual(tune.pin(self.r.rows, {"max_open_prs": 2}, at=AT.format(5), segment=3), [])
        self.assertEqual(tune.unjudged(self.r.rows), [])


class Shown(unittest.TestCase):
    def test_adjustments_and_summary(self):
        self.assertIsNone(tune.summary([]))
        r = Run()
        r.close(seg(1))
        r.close(seg(2, merge=5, review=9))
        self.assertEqual(tune.adjustments(r.rows), [{"id": "t:2:max_open_prs", "knob": "max_open_prs", "from": 3, "to": 4,
                                                     "state": "applied", "at": AT.format(2)}])
        r.close(seg(3, merge=2, human=5, review=9, answer=2))
        r.close(seg(4, merge=1, human=40, review=9, answer=2))
        self.assertEqual([(a["id"], a["state"]) for a in tune.adjustments(r.rows)],
                         [("t:2:max_open_prs", "kept"), ("t:3:max_human_waits", "reverted")])
        s = tune.summary(r.rows)
        self.assertEqual(([a["id"] for a in s["active"]], s["frozen"], s["last"]["id"]),
                         (["t:2:max_open_prs"], [], "t:3:max_human_waits"))
        self.assertEqual(len(tune.adjustments(r.rows, 1)), 1)

    def test_the_lines_are_codes_and_numbers(self):
        r = Run()
        r.close(seg(1))
        self.assertEqual([tune.line_text(x) for x in r.close(seg(2, merge=5, review=9))],
                         ["max_open_prs 3→4 (merge_wait_share 0.5, review_closed 3, review_wait_h 9)"])
        self.assertEqual([tune.line_text(x) for x in r.close(seg(3, merge=20, review=9))],
                         ["eval t:2:max_open_prs worse (merge_wait_share 0.5→0.8)", "max_open_prs 4→3 taken back by the engine"])


class Ledger(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.fp = pathsmod.FlowPaths(os.path.join(os.path.realpath(self._tmp.name), "eng"), "acme/app", 800)

    def test_round_trip(self):
        self.assertEqual(tune.read(self.fp), [])
        tune.append(self.fp, [])
        self.assertFalse(os.path.exists(self.fp.dir), "nothing to write makes no folder")
        with open(fakes.fixture("contracts", "flow-tune-line.example.json"), encoding="utf-8") as f:
            line = json.load(f)
        tune.append(self.fp, [line])
        tune.append(self.fp, tune.human_revert([line], at=AT.format(5), segment=5))
        self.assertEqual([r["kind"] for r in tune.read(self.fp)], ["applied", "reverted"])

    def test_a_bad_line_is_neither_written_nor_read(self):
        with self.assertRaises(schema.ValidationError):
            tune.append(self.fp, [{"format": 1, "at": AT.format(1), "kind": "applied", "segment": 1, "knob": "max_usd"}])
        os.makedirs(self.fp.dir)
        for text in ("{", '{"format": 1}\n'):
            with open(self.fp.tune, "w", encoding="utf-8") as f:
                f.write(text)
            with self.subTest(text=text), self.assertRaises(tune.TuneError):
                tune.read(self.fp)


if __name__ == "__main__":
    unittest.main()
