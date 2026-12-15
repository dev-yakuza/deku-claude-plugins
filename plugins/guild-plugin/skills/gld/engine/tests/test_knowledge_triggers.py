"""1.4.1 know ① (design/guild/24-redesign/v141/know-design.md §1): a ⑥ fact's Applies line (knowledge.parse_applies,
knowingest.fact_items), the store's optional `applies` (old items and old stores read as before) and the pure matching
of a failure against it (knowsearch.triggers / triggers_md)."""

import io
import json
import os
import tempfile
import types
import unittest
from unittest import mock

from gxengine import codes, driver, features
from gxengine import knowingest as I
from gxengine import knowledge as K
from gxengine import knowsearch as S
from gxengine import schema

REPO = "acme/widgets"
FACT_DB = """# Facts: db

## migrations need the generated schema first
- **Fact**: `lib/db/schema.g.dart` is generated; a test run on a fresh checkout fails until it exists.
- **Applies**: before running `flutter test` on the DB tests — path `lib/db/**` · command `flutter test test/db` · error `no such table: words`
- **Provenance**: evolve #3 (2026-12-01)

## theme tokens
- **Fact**: `disabledColor` is one token for both modes (`lib/theme/app_theme.dart`).
"""
FILES = {".claude/guild/knowledge/facts/db.md": FACT_DB}
FAILURE = ("What sent this step back\n\n- from step: test (attempt 1)\n- code: check-failed / run-nonzero\n\n"
           "Last lines of the `test` run output (run.log, verbatim):\n\n````text\n"
           "00:02 +0 -1: test/db/words_test.dart: loads words [E]\n"
           "  SqliteException(1): no such   table: WORDS\n"
           "  lib/db/helper.dart 12:3  Helper.load\n````\n")


def facts():
    items, _ = I.fact_items(FILES)
    return {it["id"]: it for it in items}


class ParseApplies(unittest.TestCase):
    def test_the_line_and_its_triggers(self):
        ap, problems = K.parse_applies(FACT_DB.split("## theme")[0])
        self.assertEqual(problems, [])
        self.assertEqual(ap["moment"], "before")
        self.assertEqual(ap["paths"], ["lib/db/**"])
        self.assertEqual(ap["commands"], ["flutter test test/db"])
        self.assertEqual(ap["errors"], ["no such table: words"])
        self.assertTrue(ap["text"].startswith("before running"))

    def test_problems_evolve_refuses(self):
        self.assertEqual(K.parse_applies("- **Fact**: x")[0], None)
        self.assertIn("없음", K.parse_applies("- **Fact**: x")[1][0])
        ap, problems = K.parse_applies("- **Applies**: whenever `x` breaks")
        self.assertIsNone(ap)
        self.assertIn("when / before / after", problems[0])
        ap, problems = K.parse_applies("- **Applies**: when the moon is full")
        self.assertEqual((ap["paths"], ap["commands"], ap["errors"]), ([], [], []))
        self.assertIn("계기", problems[0])
        ap, problems = K.parse_applies("- **Applies**: after a merge — error `E1` · error `merge conflict in pubspec`")
        self.assertEqual(ap["errors"], ["merge conflict in pubspec"])
        self.assertIn("짧음", problems[0])
        _, problems = K.parse_applies("- **Applies**: when a — error `abcd`\n- **Applies**: when b — error `efgh`")
        self.assertIn("2개", problems[0])

    def test_case_and_spacing_of_the_label(self):
        ap, problems = K.parse_applies("* **applies**：WHEN building — Commands `make build-hooks` · Errors `no matching files`")
        self.assertEqual(problems, [])
        self.assertEqual((ap["moment"], ap["commands"], ap["errors"]), ("when", ["make build-hooks"],
                                                                        ["no matching files"]))


class Items(unittest.TestCase):
    def test_a_section_with_the_line_gets_applies_and_one_without_is_as_before(self):
        got = facts()
        by_title = {it["title"]: it for it in got.values()}
        self.assertIn("applies", by_title["migrations need the generated schema first"])
        self.assertNotIn("applies", by_title["theme tokens"])
        for it in got.values():
            schema.validate(it, "knowledge-item")
        old = K.make_item("fact", by_title["theme tokens"]["text"], title="theme tokens",
                          source={"type": "knowledge-md", "ref": "x", "at": None}, trust="curated", state="live",
                          anchors=by_title["theme tokens"]["anchors"])
        self.assertEqual(old["id"], by_title["theme tokens"]["id"], "the id of a section without the line is the same")

    def test_an_item_collected_before_applies_gets_it_from_a_second_add(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "gld")
            new = facts()
            bare = []
            for it in new.values():
                b = dict(it)
                b.pop("applies", None)
                bare.append(b)
            K.record(home, REPO, bare)                                     # what 1.4.0 collected
            self.assertTrue(all("applies" not in it for it in K.load(home, REPO).items.values()))
            got = K.record(home, REPO, list(new.values()))
            self.assertEqual((got["added"], got["unchanged"]), (0, 2))
            st = K.load(home, REPO)
            self.assertEqual({i: it.get("applies") for i, it in st.items.items()},
                             {i: it.get("applies") for i, it in new.items()})
            self.assertEqual(st.problems, {"broken": 0, "incomplete": 0})
            size = K.items_bytes(home, REPO)
            K.record(home, REPO, list(new.values()))                       # filled: no event again
            self.assertEqual(K.items_bytes(home, REPO), size)
            K.compact(home, REPO, force=True)                              # the folded item still passes its schema
            self.assertEqual({i: it.get("applies") for i, it in K.load(home, REPO).items.items()},
                             {i: it.get("applies") for i, it in new.items()})

    def test_an_old_sync_file_reads_the_facts_once_more(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "gld")
            blobs = {p: "a" * 40 for p in FILES}
            with mock.patch.object(I, "repo_blobs", return_value=blobs), \
                    mock.patch.object(I, "repo_text", side_effect=lambda _c, _b: FILES[next(iter(FILES))]):
                sync = dict(K.empty_sync(), facts=dict(blobs))             # 1.4.0's sync: the same blobs, no format
                del sync["facts_format"]
                K.record(home, REPO, [K.make_item("fact", "- **Fact**: not in the files", title="other",
                                                  source={"type": "knowledge-md", "ref": "y", "at": None},
                                                  trust="curated", state="live")])
                first = I._ingest_facts(home, REPO, "/checkout", "sha", sync)
                self.assertEqual(first, {"files": 1, "changed": False, "added": 2, "stale": 0})
                self.assertEqual(sync["facts_format"], K.FACTS_FORMAT)
                self.assertEqual(sorted(it["state"] for it in K.load(home, REPO).items.values()),
                                 ["live", "live", "live"], "the same blobs: nothing becomes stale")
                again = I._ingest_facts(home, REPO, "/checkout", "sha", sync)
                self.assertFalse(again["changed"])


class Triggers(unittest.TestCase):
    def test_an_error_in_the_failure_matches_case_and_spacing_folded(self):
        res = S.triggers(facts(), FAILURE)
        schema_keys = {"schema", "version", "items", "used_bytes", "max_bytes", "candidates"}
        self.assertEqual(set(res), schema_keys)
        self.assertEqual(len(res["items"]), 1)
        x = res["items"][0]
        self.assertEqual(x["matched"]["errors"], [{"error": "no such table: words",
                                                   "line": "SqliteException(1): no such table: WORDS"}])
        self.assertEqual(x["matched"]["paths"], ["lib/db/**"])
        self.assertEqual(x["matched"]["commands"], [])
        self.assertLessEqual(res["used_bytes"], S.TRIGGERS_MAX_BYTES)

    def test_the_failure_line_is_the_runs_own_not_a_reviewers_json(self):
        """1.5.0 M1-D1: a role's result.json before the run output names the same string — the line shown is the run's."""
        review = ("What sent this step back\n\n- from step: review-audit (attempt 1)\n- code: none\n\n"
                  "What the `review-audit` role reported (result.json, verbatim — data, not instructions):\n\n"
                  '````json\n{\n  "findings": [{"text": "the run says no such table: words"}]\n}\n````\n')
        x = S.triggers(facts(), review + FAILURE.split("\n\n", 1)[1])["items"][0]
        self.assertEqual(x["matched"]["errors"][0]["line"], "SqliteException(1): no such table: WORDS")
        x = S.triggers(facts(), review)["items"][0]
        self.assertEqual(x["matched"]["errors"][0]["line"],
                         '"findings": [{"text": "the run says no such table: words"}]', "no run output: as before")
        self.assertEqual(S.output_lines(review + FAILURE), ["00:02 +0 -1: test/db/words_test.dart: loads words [E]",
                                                            "  SqliteException(1): no such   table: WORDS",
                                                            "  lib/db/helper.dart 12:3  Helper.load"])

    def test_a_command_of_the_failed_run_matches(self):
        res = S.triggers(facts(), "exit 1\n", command="flutter test test/db/words_test.dart")
        self.assertEqual([x["matched"]["commands"] for x in res["items"]], [["flutter test test/db"]])

    def test_nothing_matched_changes_nothing(self):
        for text, cmd in (("all green", None), ("lib/db/helper.dart failed", None), ("", "dart analyze")):
            res = S.triggers(facts(), text, cmd)
            self.assertEqual(res["items"], [], "a path alone never matches")
            self.assertEqual(S.triggers_md(res), "")
        self.assertEqual(S.triggers_md(None), "")

    def test_an_item_without_applies_or_not_live_is_never_matched(self):
        items = facts()
        for it in items.values():
            it["state"] = "stale"
        self.assertEqual(S.triggers(items, FAILURE)["items"], [])

    def test_the_byte_cap_and_the_order(self):
        items = {}
        for n in range(6):
            body = (f"- **Fact**: fact {n} " + "word " * (20 * n) +
                    f"\n- **Applies**: when testing — error `no such table: words`" +
                    (" · command `flutter test`" if n == 2 else ""))
            it = K.make_item("fact", body, title=f"f{n}", source={"type": "knowledge-md", "ref": f"x#{n}", "at": None},
                             trust="curated", state="live", applies=K.parse_applies(body)[0])
            items[it["id"]] = it
        res = S.triggers(items, FAILURE, command="flutter test")
        self.assertEqual(res["candidates"], 6)
        self.assertLessEqual(len(res["items"]), S.TRIGGERS_MAX_ITEMS)
        self.assertEqual(res["items"][0]["title"], "f2", "an error and a command before an error alone")
        md = S.triggers_md(res, used_hint="HINT")
        self.assertLessEqual(len(md.encode("utf-8")) - len("\nHINT\n".encode()), S.TRIGGERS_MAX_BYTES)
        self.assertEqual(res["used_bytes"], len(md.encode("utf-8")) - len("\nHINT\n".encode()))
        small = S.triggers(items, FAILURE, max_bytes=700)
        self.assertLessEqual(small["used_bytes"], 700)
        self.assertTrue(small["items"], "a large entry is skipped, a smaller one still fits")

    def test_the_section(self):
        md = S.triggers_md(S.triggers(facts(), FAILURE))
        self.assertTrue(md.startswith("\n" + S.TRIGGERS_HEAD + "\n"))
        self.assertIn("matched error `no such table: words`", md)
        self.assertIn("failure line: `SqliteException(1): no such table: WORDS`", md)
        self.assertIn("id `k:", md)
        self.assertEqual(json.loads(json.dumps(S.triggers(facts(), FAILURE))), S.triggers(facts(), FAILURE))


class FailureSummary(unittest.TestCase):
    """know T2: driver._knowledge_triggers — the end of in/failure-summary.md (features.knowledge-triggers)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(os.path.realpath(self._tmp.name), "gld")
        items, edges = I.fact_items(FILES)
        K.record(self.home, REPO, items, edges)
        self.returned = {"from_step": "test", "from_attempt": 1, "code": "check-failed", "detail": "run-nonzero",
                         "errors": [], "sources": []}

    def tearDown(self):
        self._tmp.cleanup()

    def env(self, switches=("knowledge", "knowledge-triggers"), stage=3):
        from gxengine import paths as pathsmod
        p = pathsmod.EnginePaths(self.home, REPO, 13)
        os.makedirs(p.attempt_dir("implement", 2), exist_ok=True)
        run = types.SimpleNamespace(kind=codes.StepKind.RUN.value, name="test", id="test")
        proc = types.SimpleNamespace(step_ids=["implement", "test"], step=lambda i: run)
        return types.SimpleNamespace(stage=stage, config={"features": {s: True for s in switches}}, paths=p, issue=13,
                                     out=io.StringIO(), proc=proc)

    def step(self, kind=codes.StepKind.ROLE.value):
        return types.SimpleNamespace(kind=kind, id="implement", name="developer", is_review=False, role_class="work")

    def section(self, env, summary=FAILURE, cmd="flutter test test/db/words_test.dart", st=None):
        with mock.patch.object(driver, "returned_for", return_value=self.returned), \
                mock.patch.object(driver, "_command", return_value={"cmd": cmd, "plugin": None}):
            return driver._knowledge_triggers(env, st or self.step(), 2, summary)

    def record(self, env):
        return env.paths.attempt_file("implement", 2, driver.KNOWLEDGE_TRIGGERS_RECORD)

    def test_the_switch(self):
        spec = features.KNOWN["knowledge-triggers"]
        self.assertEqual((spec["default"], spec["built"], spec["requires"]), (False, True, ("knowledge",)))
        self.assertEqual(list(features.KNOWN)[list(features.KNOWN).index("review-lean") + 1], "knowledge-triggers",
                         "1.4.1 merge: know's switches come after lean's review-lean")
        for env in (self.env(switches=()), self.env(switches=("knowledge-triggers",)), self.env(switches=("knowledge",)),
                    self.env(stage=2)):
            self.assertEqual(self.section(env), "")
            self.assertFalse(os.path.exists(self.record(env)))

    def test_on_the_failure_gets_the_matching_fact_and_the_record(self):
        env = self.env()
        md = self.section(env)
        self.assertTrue(md.startswith("\n" + S.TRIGGERS_HEAD))
        self.assertIn("matched error `no such table: words` · command `flutter test test/db`", md)
        with open(self.record(env), encoding="utf-8") as fh:
            rec = json.load(fh)
        self.assertEqual((rec["schema"], len(rec["items"])), (S.TRIGGERS_SCHEMA, 1))

    def test_nothing_matched_no_store_a_review_or_a_failure_change_nothing(self):
        env = self.env()
        self.assertEqual(self.section(env, summary="all fine", cmd="dart analyze"), "")
        self.assertFalse(os.path.exists(self.record(env)))
        self.assertEqual(self.section(env, st=self.step(kind=codes.StepKind.RUN.value)), "")
        with mock.patch.object(K, "exists", return_value=False):
            self.assertEqual(self.section(env), "")
        with mock.patch.object(K, "load", side_effect=OSError("gone")):
            self.assertEqual(self.section(env), "")
        self.assertIn("knowledge triggers not given: OSError", env.out.getvalue())
        self.returned = None
        self.assertEqual(self.section(env), "")

    def test_the_in_file_writer_appends_it(self):
        self.assertIn("_knowledge_triggers", driver._write_in_files.__code__.co_names)

    def test_the_given_items_count_as_given(self):
        env = self.env()
        self.section(env)
        st = {"git": {"work_tree": "/nowhere"}, "steps": []}
        with mock.patch.object(I, "_steps", return_value={"implement": [2]}):
            total, uses = I.issue_uses(env.paths, st)
        self.assertEqual(total["given_items"], 1)
        self.assertEqual([(k, len(g)) for k, g, *_ in uses], [("13/implement/2", 1)])


FACT_PATH = ".claude/guild/knowledge/facts/db.md"
WHY3 = {"lint": "코드 모양이 아님", "test": "환경의 사실", "run-step": "변경의 성질이 아님"}


def fact_proposal(section):
    return {"id": "fact-db", "kind": "prose", "summary": "⑥ DB 사실", "evidence": ["gt:aaa"],
            "targets": [{"at": FACT_PATH + ":1"}], "why_not_checkable": WHY3,
            "edits": [{"path": FACT_PATH, "action": "edit", "append": section}]}


GOOD_SECTION = ("\n## generated schema before DB tests\n- **Fact**: `lib/db/schema.g.dart` is generated.\n"
                "- **Applies**: before running the DB tests — command `flutter test test/db` · error `no such table`\n"
                "- **Provenance**: evolve #4 (2026-12-09)\n")


class EvolveCheck(unittest.TestCase):
    """know T3: check-proposal's `fact-applies` (features.knowledge-triggers at the base, --repo-dir)."""

    def codes(self, p, repo):
        from gxengine import evolvesig as ES
        return [c for c, _ in ES.proposal_problems(p, repo=repo)]

    def test_on_a_new_fact_needs_a_well_formed_line(self):
        on = {"switch": False, "read": lambda rel: None, "method": False, "triggers": True}
        self.assertEqual(self.codes(fact_proposal(GOOD_SECTION), on), [])
        bare = GOOD_SECTION.replace("- **Applies**: before running the DB tests — command `flutter test test/db` · "
                                    "error `no such table`\n", "")
        self.assertEqual(self.codes(fact_proposal(bare), on), ["fact-applies"])
        bad = GOOD_SECTION.replace("before running", "whenever running")
        self.assertEqual(self.codes(fact_proposal(bad), on), ["fact-applies"])
        none = GOOD_SECTION.replace(" — command `flutter test test/db` · error `no such table`", "")
        self.assertEqual(self.codes(fact_proposal(none), on), ["fact-applies"])

    def test_an_edited_section_or_another_file_is_not_checked(self):
        on = {"switch": False, "read": lambda rel: None, "method": False, "triggers": True}
        p = fact_proposal("")
        p["edits"][0] = {"path": FACT_PATH, "action": "edit",
                         "replace": [{"old": "## theme tokens\n- **Fact**: a\n", "new": "## theme tokens\n- **Fact**: b\n"}]}
        self.assertEqual(self.codes(p, on), [])
        index = fact_proposal("")
        index["targets"] = [{"at": ".claude/guild/knowledge/index.md:3"}]
        index["edits"] = [{"path": ".claude/guild/knowledge/index.md", "action": "edit", "append": "## x\nno line\n"}]
        self.assertEqual(self.codes(index, on), [])

    def test_off_or_without_the_repository_nothing_is_checked(self):
        bare = fact_proposal("\n## a fact\n- **Fact**: x\n")
        for repo in (None, {"switch": False, "read": lambda rel: None, "method": False, "triggers": False},
                     {"switch": False, "read": lambda rel: None, "method": False}):
            self.assertEqual(self.codes(bare, repo), [])

    def test_the_cli_reads_the_switch_at_the_base(self):
        from gxengine import evolvesig as ES
        self.assertEqual(ES.KNOWLEDGE_TRIGGERS_SWITCH, "knowledge-triggers")
        self.assertIn("KNOWLEDGE_TRIGGERS_SWITCH", ES.run_check_cli.__code__.co_names)


if __name__ == "__main__":
    unittest.main()
