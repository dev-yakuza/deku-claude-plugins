"""1.2.0 L8 (#2055): the done gate's open review findings — computed by the engine (leader.open_findings), shown in
`done_gate.open_findings` and in/open-findings.md, disposed of by the leader's answer (`findings`).

#2055 (word_app, design/guild/24-redesign/v120/2055-root-cause.md): review-audit attempt 1 passed with a major on
hanzi_python_suite_test.dart:9, attempt 2 passed with a major on line 42 of the same file and never repeated the first
one; the done gate saw the last attempt only and approved with the major open. Both are open findings now.
"""

import copy
import json
import os
import unittest

from gxengine import codes, leader
from tests import test_leader as TL
from tests import test_leader_stage3 as T3
from tests.helpers.switches import pinned

SR = codes.StopReason
SUITE = "test/env/hanzi_python_suite_test.dart"
MAJOR_1 = {"severity": "major", "file": SUITE, "line": 9, "text": "[spec] the 5-minute cap was never run with vendor"}
MINOR_1 = {"severity": "minor", "file": SUITE, "line": 42, "text": "[standards] the skip regex reads single quotes only"}
MAJOR_2 = {"severity": "major", "file": SUITE, "line": 42, "text": "[spec] the skip regex misses repr's double quotes"}


def review(verdict="pass", findings=()):
    return TL.work_result(verdict=verdict, reviewed=["lib/a.dart"],
                          checks=[{"id": "diff-review", "result": "pass" if verdict == "pass" else "fail", "note": ""}],
                          findings=list(findings))


def rv(attempts, step="review-audit", dismissed=(), **kw):
    return dict({"step": step, "role": "auditor", "attempts": [(n, r, ok) for n, r, ok in attempts],
                 "dismissed": set(dismissed)}, **kw)


class Rule(unittest.TestCase):
    """leader.open_findings — pure."""

    def ids(self, reviews):
        return [(o["attempt"], o["line"], o["superseded"]) for o in leader.open_findings(reviews)]

    def test_2055(self):
        got = leader.open_findings([rv([(1, review(findings=[MAJOR_1, MINOR_1]), True),
                                        (2, review(findings=[MAJOR_2]), True)])])
        self.assertEqual([(o["attempt"], o["line"], o["superseded"]) for o in got], [(1, 9, True), (2, 42, False)])
        self.assertEqual(got[0], {"step": "review-audit", "role": "auditor", "attempt": 1, "severity": "major",
                                  "file": SUITE, "line": 9, "text": MAJOR_1["text"], "superseded": True})

    def test_minor_is_never_open(self):
        self.assertEqual(self.ids([rv([(1, review(findings=[MINOR_1]), True)])]), [])

    def test_a_later_attempt_near_the_same_line_repeats_it(self):
        near = dict(MAJOR_1, line=19, severity="minor", text="other words")      # within 10 lines, any severity
        self.assertEqual(self.ids([rv([(1, review(findings=[MAJOR_1]), True), (2, review(findings=[near]), True)])]),
                         [])
        far = dict(near, line=20)
        self.assertEqual(self.ids([rv([(1, review(findings=[MAJOR_1]), True), (2, review(findings=[far]), True)])]),
                         [(1, 9, True)])
        no_line = dict(far, line=None)                                           # no line: the same file
        self.assertEqual(self.ids([rv([(1, review(findings=[MAJOR_1]), True), (2, review(findings=[no_line]), True)])]),
                         [])
        other = dict(near, file="lib/b.dart")
        self.assertEqual(self.ids([rv([(1, review(findings=[MAJOR_1]), True), (2, review(findings=[other]), True)])]),
                         [(1, 9, True)])

    def test_a_repeated_finding_is_open_once_at_its_last_report(self):
        self.assertEqual(self.ids([rv([(1, review(findings=[MAJOR_1]), True), (2, review(findings=[MAJOR_1]), True),
                                       (3, review(), True)])]), [(2, 9, True)])

    def test_a_blocking_attempt_went_back_to_the_developer(self):
        blocker = dict(MAJOR_1, severity="blocker")
        self.assertEqual(self.ids([rv([(1, review("block", [blocker, MAJOR_2]), True), (2, review(), True)])]), [])

    def test_not_accepted_or_unreadable_attempts_are_not_read(self):
        self.assertEqual(self.ids([rv([(1, review(findings=[MAJOR_1]), False), (2, None, True),
                                       (3, review(), True)])]), [])

    def test_dismissed(self):
        self.assertEqual(self.ids([rv([(1, review(findings=[MAJOR_1]), True), (2, review(), True)], dismissed=[1])]),
                         [])
        self.assertEqual(self.ids([rv([(1, review("block", [MAJOR_1]), True)], dismissed=[1])]), [])

    def test_latest_blocker_and_the_kept_review(self):
        blocker = dict(MAJOR_2, severity="blocker")
        got = leader.open_findings([rv([(1, review(findings=[blocker]), True)], reused_from="a" * 40)])
        self.assertEqual([(o["severity"], o.get("reused_from")) for o in got], [("blocker", "a" * 40)])

    def test_markdown(self):
        items = [dict(o, id=f"O{n}") for n, o in enumerate(leader.open_findings(
            [rv([(1, review(findings=[MAJOR_1]), True), (2, review(findings=[MAJOR_2]), True)])]), 1)]
        md = leader.open_findings_md(items)
        self.assertIn(f"## O1 · major · `review-audit` (auditor) attempt 1", md)
        self.assertIn(f"- where: `{SUITE}:9`", md)
        self.assertIn("- superseded: yes", md)
        self.assertIn("- superseded: no — the latest attempt", md)
        self.assertIn(MAJOR_2["text"], md)


def world(tmp, attempts):
    """test_leader_stage3's done-gate world (stage 3) whose review step ran `attempts` (result dicts, oldest first)."""
    w = T3.dg_world(tmp)
    for n, res in enumerate(attempts, 1):
        w.write_role("review", n, res)
    w.set("review", "done", attempts=len(attempts))
    return w


class Input(T3.Stage3Case):
    def test_2055_input_and_file(self):
        w = world(self.subdir(), [review(findings=[MAJOR_1, MINOR_1]), review(findings=[MAJOR_2])])
        inp = self.build(T3.dg_request(w))[0]
        g = inp["done_gate"]
        self.assertEqual([(o["id"], o["attempt"], o["superseded"]) for o in g["open_findings"]],
                         [("O1", 1, True), ("O2", 2, False)])
        self.assertIn(codes.InFile.OPEN_FINDINGS.value, inp["in_files"])
        self.assertIn("test/settings_test.dart", g["changed_paths"])
        self.assertEqual(list(g).index("open_findings") < list(g).index("verification_paths_changed"), True)

    def test_none_open_no_field_no_file(self):
        w = world(self.subdir(), [review(findings=[MINOR_1])])
        inp = self.build(T3.dg_request(w))[0]
        self.assertNotIn("open_findings", inp["done_gate"])
        self.assertNotIn("changed_paths", inp["done_gate"])
        self.assertNotIn(codes.InFile.OPEN_FINDINGS.value, inp["in_files"])

    def test_stage2_unchanged(self):
        w = TL.done_gate_world(self.subdir())
        w.write_role("review", 1, review(findings=[MAJOR_1]))
        inp = self.build(w.request(SR.DONE_GATE.value, "check", "done"))[0]
        self.assertNotIn("open_findings", inp["done_gate"])
        self.assertNotIn(codes.InFile.OPEN_FINDINGS.value, inp["in_files"])

    def test_ids_stay_through_earlier_inputs(self):
        w = world(self.subdir(), [review(findings=[MAJOR_1]), review(findings=[MAJOR_2])])
        first = self.build(T3.dg_request(w))[0]
        d = w.ep.in_dir("done", 1)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "leader-input.json"), "w", encoding="utf-8") as f:
            json.dump(first, f)
        third = dict(MAJOR_2, file="lib/new.dart", text="new")                  # a later round's new finding first
        w.write_role("review", 3, review(findings=[third, MAJOR_2]))
        w.set("review", "done", attempts=3)
        g = self.build(T3.dg_request(w))[0]["done_gate"]
        self.assertEqual([(o["id"], o["file"], o["attempt"]) for o in g["open_findings"]],
                         [("O1", SUITE, 1), ("O3", "lib/new.dart", 3), ("O2", SUITE, 3)])

    def test_the_session_gets_the_file(self):
        w = world(self.subdir(), [review(findings=[MAJOR_1]), review(findings=[MAJOR_2])])
        leader.call(T3.dg_request(w, [T3.scenario(w, T3.dg(), "t-l-done-gate-approve.json")] * 3))
        with open(os.path.join(w.ep.in_dir("done", 1), codes.InFile.OPEN_FINDINGS.value), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("## O1 · major", text)
        self.assertIn("## O2 · major", text)


F = codes.LeaderFormatReason
CHANGED = "test/settings_test.dart"


def fd(id, disposition, fixed_at=None, reason=None, title=None):
    return {"id": id, "disposition": disposition, "fixed_at": fixed_at, "reason": reason, "title": title}


OK_BOTH = [fd("O1", "accept", reason="AC #10 is on the manual checklist"), fd("O2", "fixed", fixed_at=f"{CHANGED}:3")]


class Answer(T3.Stage3Case):
    """The `findings` of a done-gate answer (schema + leader._finding_rules + the approve rule)."""

    def req(self):
        return T3.dg_request(world(self.subdir(), [review(findings=[MAJOR_1]), review(findings=[MAJOR_2])]))

    def test_schema(self):
        r = self.req()
        sch = self.schema_of(r)
        self.assertIn("findings", sch["required"])
        p = sch["properties"]["findings"]["items"]["properties"]
        self.assertEqual(p["id"]["enum"], ["O1", "O2"])
        self.assertEqual(p["disposition"]["enum"], ["fixed", "accept", "followup", "include"])
        none = T3.dg_request(world(self.subdir(), [review(findings=[MINOR_1])]))
        self.assertNotIn("findings", self.schema_of(none)["properties"])            # nothing open: no field
        self.assertEqual(self.check(none, T3.dg()), [])

    def test_approve_needs_every_disposition(self):
        r = self.req()
        self.assertEqual(self.check(r, T3.dg(findings=OK_BOTH)), [])
        self.assertEqual(self.check(r, T3.dg()), [F.ANSWER_SCHEMA.value])          # required while something is open
        self.assertEqual(self.check(r, T3.dg(findings=OK_BOTH[:1])), [F.FINDINGS_NOT_COVERING.value])
        self.assertEqual(self.check(r, T3.dg(findings=OK_BOTH + OK_BOTH[:1])), [F.FINDINGS_NOT_COVERING.value])

    def test_include_is_a_rerun(self):
        r = self.req()
        inc = [OK_BOTH[0], fd("O2", "include")]
        self.assertEqual(self.check(r, T3.dg(findings=inc)), [F.APPROVE_WITH_OPEN_FINDING.value])
        self.assertEqual(self.check(r, T3.dg(answer="rerun", step="implement", reason="real-defect", findings=inc)), [])

    def test_fields_per_disposition(self):
        r = self.req()

        def chk(second):
            return self.check(r, T3.dg(findings=[OK_BOTH[0], second]))
        self.assertEqual(chk(fd("O2", "followup", title="Read repr's double quotes")), [])
        self.assertEqual(chk(fd("O2", "fixed", fixed_at=f"{CHANGED}:3 ")), [])
        for bad in (fd("O2", "fixed"), fd("O2", "fixed", fixed_at="lib/not_changed.dart:3"),
                    fd("O2", "fixed", fixed_at=CHANGED), fd("O2", "fixed", fixed_at=f"{CHANGED}:0"),
                    fd("O2", "accept"), fd("O2", "accept", reason="  "), fd("O2", "followup"),
                    fd("O2", "followup", title="t", reason="x"), fd("O2", "accept", reason="r", fixed_at=f"{CHANGED}:3")):
            with self.subTest(bad=bad):
                self.assertEqual(chk(bad), [F.FINDING_DISPOSITION_MISMATCH.value])

    def test_followups_share_the_cap(self):
        r = self.req()
        disc = [T3.disc("D1", "followup", "t1"), T3.disc("D2", "followup", "t2")]
        both = [fd("O1", "followup", title="a"), fd("O2", "followup", title="b")]
        self.assertEqual(self.check(r, T3.dg(discoveries=disc, findings=both)), [])
        r.state["followups"] = T3.made("D7", "D8")
        made = {"followups_made": leader._followup_ids(r.state)}
        self.assertEqual(self.check(r, T3.dg(discoveries=disc, findings=both), **made), [F.FOLLOWUP_OVER_CAP.value])
        r.state["followups"] = T3.made("D7", "O1")                          # O1 already has its Issue
        made = {"followups_made": leader._followup_ids(r.state)}
        self.assertEqual(self.check(r, T3.dg(discoveries=disc, findings=both), **made), [])

    def test_call_extra(self):
        w = world(self.subdir(), [review(findings=[MAJOR_1]), review(findings=[MAJOR_2])])
        res = leader.call(T3.dg_request(w, [T3.scenario(w, T3.dg(), "t-l-done-gate-approve.json"),
                                            T3.scenario(w, T3.dg(findings=OK_BOTH), "t-l-done-gate-approve.json")]))
        self.assertEqual((res.answer, res.attempts), ("approve", 2))
        self.assertEqual(res.extra["findings"], OK_BOTH)


# --- the follow-up Issue and the pull request (prbody, pure) ---------------------------------------------------------

from gxengine import prbody               # noqa: E402
from tests import test_prbody as PB       # noqa: E402

O1 = {"id": "O1", "step": "review-design", "role": "tech-lead", "attempt": 1, "severity": "major", "file": "src/a.ts",
      "line": 3, "text": "the cache is never cleared", "superseded": True}
O2 = {"id": "O2", "step": "review-design", "role": "tech-lead", "attempt": 2, "severity": "major",
      "file": "src/settings.ts", "line": 12, "text": "the summary label is computed twice", "superseded": False}
ACCEPT_O1 = fd("O1", "accept", reason="the cache lives for one screen only")
FOLLOW_O2 = fd("O2", "followup", title="Compute the summary label once")


class FollowupItems(unittest.TestCase):
    def items(self, findings, index=(O1, O2)):
        lead = PB.scenario2()[-1]
        return prbody.followup_items(PB.ISSUE, 7, lead["discoveries"], PB.answer3(findings=findings), is_private=True,
                                     findings=list(index))

    def test_a_followup_finding_is_one_more_item(self):
        got = self.items([ACCEPT_O1, FOLLOW_O2])
        o2 = got[-1]
        self.assertEqual([i["source"] for i in got], ["D1", "D3", "D4", "O2"])
        self.assertRegex(o2["key"], r"^O2:[0-9a-f]{8}$")
        self.assertEqual((o2["kind"], o2["disposition"], o2["title"], o2["labels"], o2["type_label"]),
                         ("review-finding", "followup", "Compute the summary label once", ["guild:followup"], "type:bug"))
        self.assertIn("- 위치: `src/settings.ts:12`", o2["body"])
        self.assertIn("[major — review-design attempt 2] the summary label is computed twice", o2["body"])
        self.assertEqual(o2["key"], self.items([ACCEPT_O1, FOLLOW_O2])[-1]["key"], "stable key")

    def test_fail_closed(self):
        with self.assertRaises(prbody.PrBodyError):
            self.items([FOLLOW_O2], index=(O1,))                          # not in the input
        with self.assertRaises(prbody.PrBodyError):
            self.items([dict(FOLLOW_O2, title=" ")])
        three = [dict(FOLLOW_O2, id=f"O{n}") for n in range(2, 6)]          # 3 discoveries + 4 findings > 5
        with self.assertRaises(prbody.PrBodyError):
            self.items(three, index=[dict(O2, id=f"O{n}") for n in range(2, 6)])


class PrBody(unittest.TestCase):
    def body(self, findings=(ACCEPT_O1, FOLLOW_O2), index=(O1, O2), followups=None):
        proc, state, fb, results, cfg, qa, analysis, lead = PB.scenario3(PB.answer3(findings=list(findings)))
        if index is not None:
            lead = dict(lead, open_findings=list(index))
        return prbody.build(proc, state, fb, results, cfg, qa, analysis, leader=lead, public_repo=False,
                            stage3={"is_private": True, "dry_run": False, "followups": followups})

    def review(self, b):
        return [ln for ln in b.split("**가정과 검토할 결정**")[1].split("**검증 범위**")[0].splitlines()
                if "지적" in ln]

    def test_each_major_with_its_disposition(self):
        self.assertEqual(self.review(self.body()), [
            "- major 지적 (review-design 시도 1 — 뒤 시도에서 다시 나오지 않음): `src/a.ts:3` — the cache is never cleared "
            "— 처분(리더): 그대로 수용 — 이유: the cache lives for one screen only",
            "- major 지적 (review-design): `src/settings.ts:12` — the summary label is computed twice — 처분(리더): 후속 이슈"])
        self.assertIn("후속 이슈 3건 · 중복 댓글 1건", self.body())
        fixed = self.body(findings=(ACCEPT_O1, fd("O2", "fixed", fixed_at="src/settings.ts:14")))
        self.assertIn("computed twice — 처분(리더): 고쳤음 — `src/settings.ts:14`", fixed)
        self.assertIn("computed twice — 처분 없음", self.body(findings=()))

    def test_after_the_op(self):
        key = prbody.followup_items(PB.ISSUE, 7, [], PB.answer3(findings=[FOLLOW_O2], discoveries=[]),
                                    is_private=True, findings=[O1, O2])[0]["key"]
        row = {"key": key, "kind": "review-finding", "disposition": "followup", "number": 95, "comment_id": None,
               "dry_run": False, "private_path": False, "at": "x"}
        b = self.body(followups=[row])
        self.assertIn("computed twice — 처분(리더): 후속 이슈 #95", b)
        self.assertIn("- 리뷰 지적 O2 → 후속 이슈 #95", b)

    def test_without_the_open_findings_the_body_is_as_before(self):
        proc, state, fb, results, cfg, qa, analysis, lead = PB.scenario3()
        before = prbody.build(proc, state, fb, results, cfg, qa, analysis, leader=lead, public_repo=False,
                              stage3={"is_private": True, "dry_run": False, "followups": None})
        self.assertEqual(self.body(findings=(), index=None), before)
        self.assertIn("- major 지적 (review-design): `src/settings.ts:12` — the summary label is computed twice\n",
                      before)


# --- the replay variant open-findings (1.2.0 L8) ---------------------------------------------------------------------

import shutil              # noqa: E402

from gxengine import replay, replay_variants as V, schema    # noqa: E402


class Replay(T3.Stage3Case):
    """A recorded done-gate session of an engine before L8 (no open_findings in its input), replayed as L8 calls it."""

    def recorded(self):
        w = world(self.subdir(), [review(findings=[MAJOR_1, MINOR_1]), review(findings=[MAJOR_2])])
        req = T3.dg_request(w, [T3.scenario(w, T3.dg(findings=OK_BOTH), "t-l-done-gate-approve.json")],
                            config=dict(TL.CONFIG, features=pinned()))   # 1.2.0 K1: recorded with the switches off
        res = leader.call(req)
        self.assertEqual(res.answer, "approve")
        folder = w.ep.attempt_dir("done", 1)
        with open(os.path.join(folder, "brief.json"), encoding="utf-8") as f:
            brief = json.load(f)
        return w, folder, brief

    def as_before(self, folder, brief, sdir):
        """The session's in/ and instruction as an engine before L8 wrote them."""
        in_dir = os.path.join(sdir, "in")
        shutil.copytree(os.path.join(folder, "in"), in_dir)
        os.remove(os.path.join(in_dir, codes.InFile.OPEN_FINDINGS.value))
        p = os.path.join(in_dir, "leader-input.json")
        with open(p, encoding="utf-8") as f:
            inp = json.load(f)
        for k in ("open_findings", "changed_paths"):
            inp["done_gate"].pop(k)
        inp["in_files"].remove(codes.InFile.OPEN_FINDINGS.value)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(inp, f)
        text = brief["instruction"].replace(V.task_text_l8(), "").replace("\n- `open-findings.md`", "")
        return dict(brief, instruction=text), in_dir, inp

    @staticmethod
    def rebuilt(item, old):
        """1.2.0 RV1: what replay.Runner gives the variant — the instruction written again by this engine."""
        return dict(old, instruction=replay.rebuilt_instruction(item, old, old["instruction"], old["in_dir"], None))

    def test_the_variant_gives_what_the_engine_gives(self):
        w, folder, brief = self.recorded()
        sdir = self.subdir()
        old, in_dir, inp = self.as_before(folder, brief, sdir)
        self.assertNotIn("Per open review finding", old["instruction"])
        item = {"dir": folder, "folder": os.path.relpath(folder, w.ep.issue_dir)}
        got = replay.open_findings_of(item, w.lay.wt, brief, inp)
        with open(os.path.join(folder, "in", "leader-input.json"), encoding="utf-8") as f:
            engine = json.load(f)
        self.assertEqual(got["open_findings"], engine["done_gate"]["open_findings"])
        self.assertEqual(got["changed_paths"], engine["done_gate"]["changed_paths"])
        with open(os.path.join(sdir, V.FINDINGS_FILE), "w", encoding="utf-8") as f:
            json.dump(got, f)
        with self.assertRaises(V.VariantError):                 # a text without today's L8 task (before RV1: patched)
            V.get(V.OPEN_FINDINGS)(json.loads(json.dumps(old)), in_dir)
        self.assertIn(V.OPEN_FINDINGS, V.REBUILT)
        new, _ = V.get(V.OPEN_FINDINGS)(json.loads(json.dumps(self.rebuilt(item, old))), in_dir)
        self.assertEqual(new["instruction"], brief["instruction"])
        with open(os.path.join(in_dir, "leader-input.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), engine)
        with open(os.path.join(in_dir, codes.InFile.OPEN_FINDINGS.value), encoding="utf-8") as f, \
                open(os.path.join(folder, "in", codes.InFile.OPEN_FINDINGS.value), encoding="utf-8") as g:
            self.assertEqual(f.read(), g.read())

    def test_the_answer_schema(self):
        w, folder, brief = self.recorded()
        with open(os.path.join(folder, "result-schema.json"), encoding="utf-8") as f:
            engine = json.load(f)
        before = dict(engine, properties={k: v for k, v in engine["properties"].items() if k != "findings"},
                      required=[r for r in engine["required"] if r != "findings"])
        after = V.with_findings(before, ["O1", "O2"])
        self.assertEqual(after, engine)
        self.assertEqual(list(after["properties"]), list(engine["properties"]))
        self.assertEqual(schema.errors(T3.dg(findings=OK_BOTH), after), [])

    def test_not_applicable(self):
        w, folder, brief = self.recorded()
        sdir = self.subdir()
        old, in_dir, inp = self.as_before(folder, brief, sdir)
        old = self.rebuilt({"dir": folder, "folder": os.path.relpath(folder, w.ep.issue_dir)}, old)
        with self.assertRaises(V.VariantError):                                   # no file beside in/
            V.get(V.OPEN_FINDINGS)(dict(old), in_dir)
        with open(os.path.join(sdir, V.FINDINGS_FILE), "w", encoding="utf-8") as f:
            json.dump({"open_findings": [], "changed_paths": [], "md": ""}, f)
        with self.assertRaises(V.VariantError):                                   # nothing open: the recorded input
            V.get(V.OPEN_FINDINGS)(dict(old), in_dir)
        self.assertIn(V.OPEN_FINDINGS, V.names())


if __name__ == "__main__":
    unittest.main()
