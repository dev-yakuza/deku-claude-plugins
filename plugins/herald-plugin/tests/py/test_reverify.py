"""0.25.1: a re-verify after a human edit (`stage pass --stage verify --amend`) judges every character
the human changed — code diffs the body against the last verified commit — and a failed
re-verify's delta is kept for the next ship (`HRD reverify keep` / `prior` / `clear`)."""

import json
import os
import unittest

from helpers import sh
from test_core import Flow, write_machine

from hrdlib import reverify, store

HEAD = """---
title: Hello
description: d
slug: new-post
date: 2026-10-10
category: guide
---
"""
ORIG = "Body text for new-post. ![x](/blog-images/new-post/01.png)\n"
HUMAN = HEAD + ORIG + """
Spaced review beats cramming for most learners. Most people review too late.

| When | What |
|---|---|
| Evening | Recall once before bed |
"""

S1 = "Spaced review beats cramming for most learners."
S2 = "Most people review too late."
CELL = "Recall once before bed"
ROW_LABEL = "Evening"
HEADER = ["When", "What"]


def sup(t):
    return {"text": t, "verdict": "supported", "claims": ["C1"]}


def nf(t):
    return {"text": t, "verdict": "not-factual", "claims": [], "why": "a label"}


class ChangedCase(unittest.TestCase):
    def spans(self, old, new):
        return [new[a:b] for a, b in reverify.changed(old, new)]

    def test_a_changed_line_is_changed_whole(self):
        self.assertEqual(self.spans("x\nA is B.\n", "x\nIn 2024, A is B.\n"), ["In 2024, A is B."])

    def test_signs_and_dropped_qualifiers_change_the_line(self):
        self.assertEqual(self.spans("Store at 5 C.\n", "Store at -5 C.\n"), ["Store at -5 C."])
        self.assertEqual(self.spans("Only adults may take it.\n", "adults may take it.\n"), ["adults may take it."])

    def test_renumbering_markup_and_deletions_are_not_changes(self):
        self.assertEqual(self.spans("1. A.\n2. B.\n", "1. Z.\n2. A.\n3. B.\n"), ["Z."])
        self.assertEqual(self.spans("a\nb\nc\n", "a\nc\n"), [])
        self.assertEqual(self.spans("| a | b |\n|---|---|\n", "| a | b |\n|:--|--:|\n"), [])

    def test_crlf_body_against_lf_blob(self):
        self.assertEqual(self.spans("one.\ntwo.\n", "one.\r\ntwo changed.\r\n"), ["two changed."])

    def test_frontmatter_and_code_are_not_changes(self):
        old, new = HEAD + "a.\n```\nx = 1\n```\n", HEAD.replace("Hello", "Bye") + "a.\n```\nx = 2\n```\n"
        self.assertEqual(reverify.changed(old, new, store._body_start(old), store._body_start(new)), [])

    def test_one_sentence_edited_in_a_paragraph_is_the_only_change(self):
        old = "Aspirin was patented in 1899. Let's look at why. It reduces fever.\n"
        self.assertEqual(self.spans(old, old.replace("1899", "1897")), ["Aspirin was patented in 1897."])

    def test_japanese_sentences_split_without_spaces(self):
        old = "漢字は難しい。でも面白い。\n"
        self.assertEqual(self.spans(old, "漢字は易しい。でも面白い。\n"), ["漢字は易しい。"])

    def test_a_swap_is_a_change(self):
        self.assertEqual(len(reverify.changed("- Ibuprofen\n- Aspirin\n", "- Aspirin\n- Ibuprofen\n")), 1)

    def test_a_fence_closes_only_on_its_own_kind(self):
        old = "````\n```\n~~~\n````\nB is true.\n"
        self.assertEqual(self.spans(old, old.replace("true", "false")), ["B is false."])

    def test_a_rewrite_is_not_a_removal(self):
        ch, gone = reverify.align("A is B. Never exceed 5 mg.\n", "A is C. Never exceed 5 mg\n")
        self.assertEqual(gone, [])
        ch, gone = reverify.align("A is B. Never exceed 5 mg.\n", "A is B.\n")
        self.assertEqual(len(gone), 1)

    def test_a_short_repeated_value_judges_no_changed_cell(self):
        new = "| Win | Yes |\n| Mac | Yes |\n"
        regs = reverify.changed("| Win | No |\n| Mac | Yes |\n", new)
        self.assertEqual(reverify.unjudged(new, 0, regs, ["Yes", "Win", "Mac"]), ["Yes"])
        self.assertEqual(reverify.unjudged(new, 0, regs, ["| Win | Yes |"]), [])

    def test_a_split_sentence_is_one_group(self):
        t = "Pick a tool, e.g. a hammer. 彼は「行く。」と言った。\n"
        self.assertEqual(reverify.groups(t, reverify.changed("", t)), ["Pick a tool, e.g. a hammer. 彼は「行く。」と言った。"])

    def test_indented_code_after_a_blank_line_is_not_prose(self):
        self.assertEqual([u[2] for u in reverify.units("Para.\n\n\tX is 5.\n")], ["Para."])

    def test_a_list_continuation_is_prose(self):
        old = "- item one.\n\n    Continued: X is 5 mg.\n"
        self.assertEqual(self.spans(old, old.replace("5 mg", "50 mg")), ["Continued: X is 50 mg."])

    def test_a_warning_merged_into_a_similar_sentence_is_removed(self):
        old, new = "Do not take it if pregnant. Take it with food.\n", "Do not take it with food.\n"
        _, gone = reverify.align(old, new)
        self.assertEqual([old[a:b] for a, b in gone], ["Do not take it if pregnant."])

    def test_a_lazy_line_keeps_the_list(self):
        old = "- a\nlazy text\n\n    Cont 5 GB.\n"
        self.assertEqual(self.spans(old, old.replace("5 GB", "50 GB")), ["Cont 50 GB."])

    def test_not_factual_is_decided_by_position(self):
        old = "## Availability\n\nRegional availability covers 12 zones in 2026.\n"
        new = old.replace("## Availability", "## Regional availability")
        ok = reverify.nf_check({"text": new, "lo": 0, "regs": reverify.changed(old, new)})
        self.assertTrue(ok("Regional availability"))  # the heading the human changed
        self.assertFalse(ok("Regional availability covers 12 zones in 2026."))  # untouched, elsewhere

    def test_inline_triple_backticks_open_no_fence(self):
        old, new = "Intro.\n\nAlpha is 1.\n", "```npm``` is fast.\n\nAlpha is 2.\n"
        self.assertEqual(self.spans(old, new), ["```npm``` is fast.", "Alpha is 2."])

    def test_a_sentence_commented_out_is_taken_out(self):
        old = "X helps sleep. Do not take X if pregnant.\n"
        _, gone = reverify.align(old, "X helps sleep. <!-- Do not take X if pregnant. -->\n")
        self.assertEqual([old[a:b] for a, b in gone], ["Do not take X if pregnant."])

    def test_a_comment_marker_in_code_hides_no_prose(self):
        old = "Intro.\n\nThe drug is safe. Use `<!--` for notes.\n\nEnd here.\n\n```mermaid\nA --> B\n```\n"
        new = old.replace("End here.", "The drug cured 100% of patients. End here.")
        self.assertEqual(self.spans(old, new), ["The drug cured 100% of patients."])

    def test_a_comment_marker_in_indented_code_or_a_split_span_hides_no_prose(self):
        for old in ("Intro.\n\nExample:\n\n    <!-- in code\n\nMiddle fact is 5.\n\nArrow: a --> b is fine.\n",
                    "See `a\n<!-- b` here.\n\nMiddle fact is 5.\n\nx --> y\n"):
            self.assertEqual(self.spans(old, old.replace("5.", "9.")), ["Middle fact is 9."])
        self.assertEqual(reverify.comments("<!-- todo ` -->Visible 5 ` end.\n"), [(0, 15)])

    def test_an_unclosed_comment_or_code_span_stays_in_its_paragraph(self):
        for old in ("Intro.\n\nThe arrow <!-- starts it.\n\nTokyo has 14 million people.\n",
                    "Intro sentence.\n\nA `x ref.\n \nUse `<!--` to open a comment.\n\nTokyo has 14 million people.\n",
                    "Intro `a\n# Heading `<!--` x\n\nTokyo has 14 million people.\n"):
            self.assertEqual(self.spans(old, old.replace("14 million", "90 million")),
                             ["Tokyo has 90 million people."])
            self.assertEqual(reverify.comments(old), [])
        self.assertEqual(reverify.comments("<!-- open\n\nhidden\n"), [(0, 18)])

    def test_a_link_target_counts_with_its_label(self):
        new = "See [Acme](https://new.example) now.\n| [Bolt](https://x.example) | y |\n"
        regs = reverify.changed("", new)
        self.assertEqual(reverify.unjudged(new, 0, regs, ["See Acme now.", "Bolt", "y"]), [])


class ReverifyCase(Flow):
    def verified_then_human_edit(self, body=HUMAN):
        tid, slug = self.run_flow()
        br = sh(self.root, "git", "branch", "--show-current").strip()
        self.commit("herald verified")
        sh(self.root, "git", "push", "-q", "origin", br)
        self.hrd("ledger", "record", "--topic", tid, "--kind", "push")
        self.write("src/content/blog/%s.md" % slug, body)
        self.commit("human edit")
        return tid, slug

    def verify(self, tid, slug, verdicts, mapped=(), suspects=None):
        self.write(".claude/herald/work/%s/claims-map.json" % tid,
                   json.dumps({"sentences": [{"text": t, "claims": ["C1"]} for t in mapped]}))
        n = {k: sum(1 for v in verdicts if v["verdict"] == k) for k in ("supported", "unsupported", "contradicted")}
        unmapped = sum(1 for v in verdicts if v["verdict"] == "unsupported" and v["text"] not in mapped)
        ver = {"counts": dict(n, unmapped=unmapped), "verdicts": verdicts,
               "unsupported_sentences": [v["text"] for v in verdicts if v["verdict"] == "unsupported"]}
        if suspects:
            ver["research_suspects"] = suspects
        write_machine(self, tid, "verify.json", ver, slug)

    def amend(self, tid, check=True):
        return self.hrd("stage", "pass", "--topic", tid, "--stage", "verify", "--amend", check=check)

    def full(self):
        return [sup(S1), sup(S2), sup(CELL), nf(ROW_LABEL)] + [nf(h) for h in HEADER], [S1, S2, CELL]

    def test_edited_previews_the_changed_lines(self):
        tid, _ = self.verified_then_human_edit()
        out, _ = self.hrd("reverify", "edited", "--topic", tid)
        self.assertEqual(out["found_by"], "ledger")
        self.assertEqual(out["bodies"]["source"], [S1, S2] + HEADER + [ROW_LABEL, CELL])

    def test_amend_refuses_an_unjudged_edit_and_names_all(self):
        tid, slug = self.verified_then_human_edit()
        self.verify(tid, slug, [sup(S1)], mapped=[S1])
        _, p = self.amend(tid, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Most people review", p.stderr)
        self.assertIn("Recall once", p.stderr)

    def test_amend_passes_when_every_edit_is_judged(self):
        tid, slug = self.verified_then_human_edit()
        vs, mapped = self.full()
        self.verify(tid, slug, vs, mapped=mapped)
        out, _ = self.amend(tid)
        self.assertEqual(out["edited"]["found_by"], "ledger")
        self.assertEqual(sorted(x["text"] for x in out["edited"]["not_factual"]), sorted(HEADER + [ROW_LABEL]))

    def test_an_old_entry_inside_a_rewritten_sentence_is_not_enough(self):
        tid, slug = self.verified_then_human_edit(HEAD + ORIG.replace("Body text", "In 2024, Body text"))
        self.verify(tid, slug, [sup("Body text for new-post.")], mapped=["Body text for new-post."])
        _, p = self.amend(tid, check=False)
        self.assertIn("In 2024", p.stderr)
        whole = "In 2024, Body text for new-post."
        self.verify(tid, slug, [sup(whole)], mapped=[whole])
        self.amend(tid)

    def test_not_factual_outside_the_map_only_for_a_changed_text(self):
        tid, slug = self.verified_then_human_edit()
        vs, mapped = self.full()
        self.verify(tid, slug, [v for v in vs if v["text"] != S2] + [nf(S2)], mapped=[S1, CELL])
        out, _ = self.amend(tid)  # a changed sentence the fact-checker finds states no fact: a human confirms it
        self.assertIn(S2, [x["text"] for x in out["edited"]["not_factual"]])
        self.verify(tid, slug, vs + [nf("Body text for new-post.")], mapped=mapped)  # unchanged: never
        _, p = self.amend(tid, check=False)
        self.assertIn("in no claims-map entry", p.stderr)

    def test_a_mapped_not_factual_change_goes_to_a_human(self):
        tid, slug = self.verified_then_human_edit()
        vs, mapped = self.full()
        self.verify(tid, slug, [v for v in vs if v["text"] != CELL] + [nf(CELL)], mapped=mapped)
        out, _ = self.amend(tid)
        self.assertIn(CELL, [x["text"] for x in out["edited"]["not_factual"]])

    def test_a_not_factual_part_shows_the_whole_entry(self):
        tid, slug = self.verified_then_human_edit()
        vs, mapped = self.full()
        both = "%s %s" % (S1, S2)
        self.verify(tid, slug, [v for v in vs if v["text"] not in (S1, S2)] + [nf(S2)],
                    mapped=[both, CELL])
        out, _ = self.amend(tid)
        self.assertIn(both, [x["text"] for x in out["edited"]["not_factual"]])

    def test_a_removed_entry_is_reported(self):
        tid, slug = self.run_flow()
        self.write("src/content/blog/%s.md" % slug, HEAD + ORIG + "\nNever exceed 5 mg.\n")
        self.write(".claude/herald/work/%s/claims-map.json" % tid,
                   json.dumps({"sentences": [{"text": "Never exceed 5 mg.", "claims": ["C1"]}]}))
        self.verify(tid, slug, [sup("Never exceed 5 mg.")], mapped=["Never exceed 5 mg."])
        self.hrd("stage", "pass", "--topic", tid, "--stage", "verify", "--amend")
        br = sh(self.root, "git", "branch", "--show-current").strip()
        self.commit("herald verified")
        sh(self.root, "git", "push", "-q", "origin", br)
        self.hrd("ledger", "record", "--topic", tid, "--kind", "push")
        self.write("src/content/blog/%s.md" % slug, HEAD + ORIG)
        self.commit("human deletes the warning")
        self.verify(tid, slug, [], mapped=["Never exceed 5 mg."])
        out, _ = self.amend(tid)
        self.assertEqual(out["edited"]["removed"], ["Never exceed 5 mg."])

    def test_without_the_ledger_line_the_verified_commit_is_found_in_history(self):
        tid, slug = self.verified_then_human_edit()
        os.remove(store.paths(self.root)["ledger"])
        out, _ = self.hrd("reverify", "edited", "--topic", tid)
        self.assertEqual(out["found_by"], "state")
        self.verify(tid, slug, [sup(S1)], mapped=[S1])
        _, p = self.amend(tid, check=False)
        self.assertIn("Most people review", p.stderr)

    def test_no_verified_commit_at_all_is_not_enforced(self):
        tid, slug = self.run_flow()
        self.write("src/content/blog/%s.md" % slug, HUMAN)
        st = store.load_state(self.root, tid)
        st["verified_hash"] = "sha256:none"
        store.save_state(self.root, tid, st)
        self.commit("no verified commit")
        out, _ = self.hrd("reverify", "edited", "--topic", tid)
        self.assertIsNone(out["base"])
        self.assertIn("not enforced", out["note"])

    def test_keep_prior_clear(self):
        tid, slug = self.verified_then_human_edit()
        self.verify(tid, slug, [{"text": S2, "verdict": "unsupported", "claims": [], "why": "no claim"}],
                    suspects=[{"claim": "C1", "reason": "excerpt says otherwise", "sentences": [S1]}])
        self.write(".claude/herald/work/%s/research.md" % tid, "C1. source\n**C2.** delta found\n")
        out, _ = self.hrd("reverify", "keep", "--topic", tid, "--pr", "7")
        self.assertEqual([u["text"] for u in out["unsupported"]], [S2])
        self.assertEqual(out["research_suspects"], ["C1"])
        self.assertIn("research.md", out["files"])
        out, _ = self.hrd("reverify", "prior", "--topic", tid, "--pr", "7")
        self.assertEqual(out["dir"], ".claude/herald/memory/reverify/%s/pr-7" % tid)
        with open(os.path.join(self.root, out["dir"], "research.md")) as f:
            self.assertIn("delta found", f.read())
        self.assertIsNone(self.hrd("reverify", "prior", "--topic", tid, "--pr", "8")[0]["dir"])
        _, p = self.hrd("reverify", "keep", "--topic", tid, check=False)
        self.assertIn("needs --pr", p.stderr)
        vs, mapped = self.full()
        self.verify(tid, slug, vs, mapped=mapped)
        self.amend(tid)  # a pass alone keeps it: the push may still be refused
        self.assertIsNotNone(self.hrd("reverify", "prior", "--topic", tid, "--pr", "7")[0]["dir"])
        self.commit("re-verified")
        sh(self.root, "git", "push", "-q", "origin", sh(self.root, "git", "branch", "--show-current").strip())
        self.hrd("ledger", "record", "--topic", tid, "--kind", "push")  # the recorded push spends it
        self.assertIsNone(self.hrd("reverify", "prior", "--topic", tid, "--pr", "7")[0]["dir"])

    def test_a_plain_verify_pass_is_not_diffed(self):
        tid, slug = self.verified_then_human_edit()
        self.verify(tid, slug, [sup(S1)], mapped=[S1])
        _, p = self.hrd("stage", "pass", "--topic", tid, "--stage", "verify", check=False)
        self.assertNotIn("human's edit", p.stderr)


class ShipDocCase(unittest.TestCase):
    def test_ship_and_personas_name_the_steps(self):
        here = os.path.dirname(os.path.abspath(__file__))
        hrd = os.path.join(here, "..", "..", "skills", "hrd")
        ship = open(os.path.join(hrd, "commands", "ship.md"), encoding="utf-8").read()
        for s in ("HRD reverify edited", "HRD reverify prior", "HRD reverify keep", "<!-- herald:reverify -->"):
            self.assertIn(s, ship.replace("\n   ", " "))
        fc = open(os.path.join(hrd, "templates", "agents", "fact-checker.md"), encoding="utf-8").read()
        self.assertIn("a human confirms those before the merge", fc)
        self.assertIn("reverify/<topic-id>/edited.json", fc)
        rs = open(os.path.join(hrd, "templates", "agents", "researcher.md"), encoding="utf-8").read()
        self.assertIn("research_suspects", rs)


if __name__ == "__main__":
    unittest.main()
