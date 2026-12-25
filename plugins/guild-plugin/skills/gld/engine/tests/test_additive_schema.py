"""1.5.7 D2 P1b (ops/v157-q-report.md §3 P1b, user decision 12-24): a schema change that only adds is the leader's.

Basis    word_app #1611, #1998, #2005, #2170: each added a table or a column (a migration step appended to
         lib/helpers/db_helper.dart, a migration test) — analysed `risk_kinds: data-migration`, so every plan gate went to
         a human before the leader was called (D9), and the human answered plan. Nothing that existed was changed.
Rule     features.additive-schema (off by default; a repository's opt-in): the risk kind additive-schema (a new table or
         column only, its `## Schema change` section — acparse) is level 2 (judgment.json switched.additive-schema) when
         the plan gate can add data-design and data-review (leader._additive_schema_on); the leader's plan must add them
         (_additive_schema_plan_rules, ADJUST_INVALID); the PR lists it first (prbody.additive_schema_line). The analysis'
         word is checked: policy.judgment.additive_schema_breaches on the branch's diff (gitops.diff_lines) — a drop,
         rename or alter of a table or column, a row rewrite or an edited table definition in a named migration — is an
         irreversible change a human decides (driver._additive_schema_breaches, code destructive-migration). Off: the
         kind is a human's like data-migration (codes.HUMAN_RISK_KINDS), and no text names it.
"""

import copy
import os
import subprocess
import unittest

from gxengine import acparse, codes, features, gitops, instructions, leader, prbody, schema
from gxengine.policy import judgment
from tests import test_leader as TL
from tests import test_leader_stage3 as S3
from tests.helpers.switches import pinned

AS = judgment.ADDITIVE_SCHEMA
SECTION = ("\n## Schema change\n"
           "- migration: `lib/helpers/db_helper.dart`\n"
           "- adds: table `word_notes` (id INTEGER PRIMARY KEY, word_id INTEGER, body TEXT DEFAULT '')\n"
           "- test: `test/helpers/db_helper_migration_test.dart`\n"
           "- unchanged: every existing table and column\n")


def text(kinds="additive-schema", section=SECTION, risk="high"):
    t = S3.analysis_text(type="feature", risk=risk).replace(
        "safety_net: none\n", "safety_net: none\n" + (f"risk_kinds: {kinds}\n" if kinds else ""))
    return t + (section or "")


CATALOG = S3.CATALOG + [
    {"id": "data-design", "role": "dba", "class": "design-time", "summary": "Schema design.", "usable": True},
    {"id": "data-review", "role": "dba", "class": "diff-review", "summary": "Migration review.", "usable": True}]
ON = dict(TL.CONFIG, features={AS: True})


class Switch(unittest.TestCase):
    def test_off_by_default(self):
        spec = features.KNOWN[AS]
        self.assertEqual((spec["default"], spec["built"], spec["requires"]), (False, True, ()))
        self.assertFalse(features.enabled(None, AS))
        self.assertTrue(features.enabled({"features": {AS: True}}, AS))
        self.assertIn(AS, codes.HUMAN_RISK_KINDS)                 # without the switch: a human's, like data-migration
        self.assertEqual(leader.additive_schema_steps(), ("data-design", "data-review"))


class Parse(unittest.TestCase):
    def test_the_section(self):
        an = acparse.parse_analysis(text(), stage=4)
        self.assertEqual(an["risk_kinds"], [AS])
        self.assertEqual(an["schema_change"]["migrations"], ["lib/helpers/db_helper.dart"])
        self.assertEqual(an["schema_change"]["tests"], ["test/helpers/db_helper_migration_test.dart"])
        self.assertEqual(len(an["schema_change"]["adds"]), 1)
        self.assertEqual(acparse.check_analysis(an, stage=4), [])
        self.assertEqual(acparse.schema_change_of(text()), an["schema_change"])
        self.assertNotIn("schema_change", acparse.parse_analysis(text(kinds="touches-security"), stage=4))

    def test_what_it_needs(self):
        self.assertTrue(acparse.check_analysis(acparse.parse_analysis(text(section=None), stage=4), stage=4))
        both = acparse.parse_analysis(text(kinds="additive-schema, data-migration"), stage=4)
        self.assertTrue(any("data-migration" in p for p in acparse.check_analysis(both, stage=4)))
        for bad in (SECTION.replace("- test: `test/helpers/db_helper_migration_test.dart`\n", ""),
                    SECTION.replace("- migration:", "- drops:")):
            with self.subTest(bad=bad):
                try:
                    an = acparse.parse_analysis(text(section=bad), stage=4)
                except acparse.AcError:
                    continue
                self.assertTrue(acparse.check_analysis(an, stage=4))


class Level(unittest.TestCase):
    def level(self, kinds, switches=()):
        return judgment.level(judgment.RISK, {"stage": codes.STAGE4, "switches": switches,
                                              "analysis": {"risk": "high", "risk_kinds": kinds}})

    def test_the_leaders_only_with_the_switch(self):
        self.assertEqual(self.level([AS]), 3)
        self.assertEqual(self.level([AS], (AS,)), 2)
        self.assertEqual(self.level([AS, "touches-security"], (AS,)), 2)
        self.assertEqual(self.level([AS, "data-migration"], (AS,)), 3)       # another human kind stays a human's
        self.assertEqual(self.level(["data-migration"], (AS,)), 3)           # the switch lowers its own kind only


class Allowed(unittest.TestCase):
    def allowed(self, kinds=(AS,), switches=(AS,)):
        proc, state, kw = TL._cell(codes.StopReason.PLAN_GATE.value, "base")
        kw["analysis"] = dict(kw["analysis"], type="feature", safety_net="none", risk="high", risk_kinds=list(kinds))
        return leader.allowed_answers(codes.StopReason.PLAN_GATE.value, state, proc, "plan", stage=4,
                                      templates=S3.ALL_TEMPLATES, origin_template=None, models=S3.MODELS,
                                      efforts=S3.EFFORTS, switches=switches, **kw)

    def test_d9_lifted_only_with_the_switch(self):
        al = self.allowed()
        self.assertFalse(al.escalate_only)
        self.assertIn("plan", al.answers)
        for why, kinds, sw in (("off", (AS,), ()), ("with data-migration", (AS, "data-migration"), (AS,))):
            with self.subTest(why=why):
                al = self.allowed(kinds, sw)
                self.assertTrue(al.escalate_only)
                self.assertIn(("risk-high", ("plan", "rerun", "close-as-decided")), al.narrowed)


class PlanGate(S3.Stage3Case):
    def request(self, config=ON, catalog=CATALOG, kinds="additive-schema"):
        w = S3.World3(self.subdir(), procedure=TL.START, analysis=text(kinds=kinds))
        w.done_upto("ac-format")
        w.set("plan", "running", attempts=0)
        return S3.plan_request(w, templates=copy.deepcopy(S3.ALL_TEMPLATES), stage=4, config=config,
                               catalog=copy.deepcopy(catalog))

    def test_the_leader_plans_it(self):
        req = self.request()
        inp, al = self.build(req)
        self.assertIn("plan", al.answers)
        add = inp["plan_gate"]["additive_schema"]
        self.assertEqual(add["steps"], ["data-design", "data-review"])
        self.assertEqual(add["migrations"], ["lib/helpers/db_helper.dart"])
        schema.validate(inp, "leader-input")
        self.assertIn(AS, leader._text_switches(req))
        txt = instructions.leader_task_text("plan-gate", 4, switches=leader._text_switches(req))
        self.assertIn("With features.additive-schema on (1.5.7)", txt)

    def test_the_plan_adds_data_design_and_review(self):
        inp, _ = self.build(self.request())
        plan = {"template": "feature", "adjust": []}
        self.assertEqual([c for c, _ in leader._additive_schema_plan_rules(plan, inp)],
                         [codes.LeaderFormatReason.ADJUST_INVALID.value])
        plan["adjust"] = S3.adjust("data-design")
        self.assertIn("data-review", leader._additive_schema_plan_rules(plan, inp)[0][1])
        plan["adjust"] = S3.adjust("data-design", "data-review")
        self.assertEqual(leader._additive_schema_plan_rules(plan, inp), [])
        self.assertIn(codes.LeaderFormatReason.ADJUST_INVALID.value,
                      self.check(self.request(), S3.pg({"template": "feature"})))

    def test_a_human_still_without_the_switch_or_the_steps(self):
        off = dict(TL.CONFIG, features=pinned({}))
        for why, req in (("off", self.request(config=off)), ("no data-review", self.request(catalog=CATALOG[:-1])),
                         ("data-migration too", self.request(kinds="additive-schema, touches-security, data-migration"))):
            with self.subTest(why=why):
                if why == "data-migration too":
                    with self.assertRaisesRegex(Exception, "names both additive-schema and data-migration"):
                        self.build(req)                         # check_analysis refuses both kinds together
                    continue
                inp, al = self.build(req)
                self.assertTrue(al.escalate_only)
                self.assertNotIn("additive_schema", inp["plan_gate"])
                self.assertNotIn(AS, leader._text_switches(req))


class Texts(unittest.TestCase):
    def test_off_no_word_of_it(self):
        for t in (instructions.task_text("analyze", 4), instructions.leader_task_text("plan-gate", 4)):
            self.assertNotIn("additive-schema", t)
        an = instructions.task_text("analyze", 4, switches=(AS,))
        for must in ("`additive-schema`", "## Schema change", "- migration: <path>", "- test: <path>"):
            self.assertIn(must, an)


class PrBody(unittest.TestCase):
    def test_first_in_the_review_list(self):
        an = acparse.parse_analysis(text(), stage=4)
        line = prbody.additive_schema_line(an)
        self.assertTrue(line.startswith("- 스키마 변경(추가만, `additive-schema`): table `word_notes`"))
        self.assertIn("`lib/helpers/db_helper.dart`", line)
        self.assertIsNone(prbody.additive_schema_line(acparse.parse_analysis(text(kinds="touches-security"), stage=4)))
        self.assertEqual(prbody.DISCLOSURE_RANK[AS], 0)
        items = [prbody.Disclosure("test-change-human", 0, "- 사람이 허용한 …", "x"),
                 prbody.Disclosure(AS, 0, line, "analysis")]
        # in _disclosures it is added before every other line, so it leads the rank-0 ties
        top = prbody._review_top(list(reversed(items)))
        self.assertTrue(top[0].startswith("1. 스키마 변경"))

    def test_an_engine_check_line_names_the_file(self):
        state = {"irreversible": {"detected": [
            {"category": "hard-to-revert", "level": "human-decision", "default_level": "notify", "lowered": False,
             "source": AS, "code": "destructive-migration", "path": "lib/helpers/db_helper.dart", "step": "implement",
             "attempt": 1, "note": "destructive: ALTER TABLE words DROP COLUMN old"}],
            "approved": [{"category": "hard-to-revert", "code": "destructive-migration",
                          "path": "lib/helpers/db_helper.dart", "at": "t", "who": "human"}]}}
        (line, path), = prbody._irreversible_rows(state)
        self.assertIn("코드 `destructive-migration` `lib/helpers/db_helper.dart` — destructive: ALTER TABLE", line)
        self.assertEqual(path, "lib/helpers/db_helper.dart")
        self.assertIn("사람 승인 t", line)


class Breaches(unittest.TestCase):
    MIG = "lib/helpers/db_helper.dart"

    def scan(self, lines):
        return judgment.additive_schema_breaches(lines, [self.MIG], lambda p: p.startswith("test/"))

    def test_what_only_adds_passes(self):
        self.assertEqual(self.scan([
            (self.MIG, "+", "    if (oldVersion < 12) {"),
            (self.MIG, "+", "      await db.execute('CREATE TABLE word_notes (id INTEGER PRIMARY KEY, body TEXT)');"),
            (self.MIG, "+", "      await db.execute('ALTER TABLE words ADD COLUMN note TEXT DEFAULT \"\"');"),
            (self.MIG, "-", "  version: 11,"),
            ("lib/notes.dart", "+", "final updateNote = 'UPDATE word_notes SET body = ? WHERE id = ?';"),
            ("test/helpers/db_helper_migration_test.dart", "+", "await db.execute('DROP TABLE IF EXISTS words');")]),
            [])

    def test_every_kind_of_breach(self):
        cases = (
            ((self.MIG, "+", "await db.execute('ALTER TABLE words DROP COLUMN old');"), "destructive"),
            ((self.MIG, "+", "await db.execute('ALTER TABLE words RENAME COLUMN a TO b');"), "destructive"),
            (("lib/db/words_migration.dart", "+", "db.execute('DROP TABLE words')"), "destructive"),   # not named
            (("db/migrate/2024_x.rb", "+", "    remove_column :words, :old"), "destructive"),
            (("app/migrations/0012.py", "+", "        migrations.AlterField(model_name='word', name='x'),"),
             "destructive"),
            (("migrations/12.js", "+", "  table.dropColumn('old');"), "destructive"),
            (("db/x.sql", "+", "TRUNCATE TABLE words;"), "destructive"),
            ((self.MIG, "+", "await db.execute('UPDATE words SET note = \"\"');"), "rewrite"),
            ((self.MIG, "+", "await db.execute('DELETE FROM words WHERE seq > 10');"), "rewrite"),
            ((self.MIG, "+", "INSERT OR REPLACE INTO words VALUES (1)"), "rewrite"),
            ((self.MIG, "-", "      await db.execute('CREATE TABLE words (id INTEGER, word TEXT)');"), "removed"),
            ((self.MIG, "-", "      await db.execute('ALTER TABLE words ADD COLUMN seq INTEGER');"), "removed"))
        for line, kind in cases:
            with self.subTest(line=line):
                self.assertEqual(self.scan([line]), [(line[0], kind, line[2].strip())])
        self.assertEqual(self.scan([("lib/other.dart", "-", "CREATE TABLE x")]), [])     # not a named migration

    def test_what_is_not_read(self):
        """Calibration (word_app e6afa8c2b #1998, b4e0ec210 #2170, 1ebfcad4d): the specs write about DROP TABLE, a
        crawler script builds the bundled database with DROP TABLE IF EXISTS — neither changes the app's schema."""
        self.assertEqual(self.scan([
            ("docs/specs/1998/data.md", "+", "| 1 | 코드 경로상 가능(`DROP TABLE`) |"),
            ("crawler/example_links/links_db.py", "+", 'conn.execute(f"DROP TABLE IF EXISTS {TABLE}")'),
            ("lib/screens/x.dart", "+", "// DROP TABLE is never called here"),
            ("README.md", "+", "DROP TABLE")]),
            [])
        self.assertEqual(self.scan([("db/schema.sql", "+", "DROP TABLE words;")]),
                         [("db/schema.sql", "destructive", "DROP TABLE words;")])


class DriverCheck(unittest.TestCase):
    """driver._additive_schema_breaches: one human-decision item per file, only with the switch and the kind."""

    def env(self, on=True, stage=4):
        from types import SimpleNamespace
        from gxengine import repoconfig
        raw = {"format": 1, "commands": {"test": {"cmd": "true"}}, **({"features": {AS: True}} if on else {})}
        return SimpleNamespace(stage=stage, config=repoconfig.RepoConfig(raw), issue=42, ctx=None)

    def breaches(self, env, an, lines):
        from unittest import mock
        from gxengine import driver
        with mock.patch.object(driver.gitops, "head", return_value="h" * 40), \
                mock.patch.object(driver.gitops, "merge_base", return_value="b" * 40), \
                mock.patch.object(driver.gitops, "diff_lines", return_value=lines), \
                mock.patch.object(driver, "_analysis", return_value=an):
            return driver._additive_schema_breaches(env)

    def test_the_check(self):
        an = acparse.parse_analysis(text(), stage=4)
        mig = "lib/helpers/db_helper.dart"
        lines = [(mig, "+", "ALTER TABLE words ADD COLUMN note TEXT"),
                 (mig, "+", "ALTER TABLE words DROP COLUMN old"), (mig, "+", "UPDATE words SET a = 1"),
                 ("db/migrations/0002.sql", "+", "DROP TABLE t;"), ("test/x_test.dart", "+", "DROP TABLE t"),
                 ("lib/x.dart", "+", "db.execute('DROP TABLE t')")]
        got = self.breaches(self.env(), an, lines)
        self.assertEqual([(b["path"], b["code"], b["category"], b["level"][0]) for b in got],
                         [(mig, "destructive-migration", "hard-to-revert", "human-decision"),
                          ("db/migrations/0002.sql", "destructive-migration", "hard-to-revert", "human-decision")])
        self.assertEqual(got[0]["note"], "destructive: ALTER TABLE words DROP COLUMN old")
        self.assertEqual(self.breaches(self.env(on=False), an, lines), [])
        self.assertEqual(self.breaches(self.env(stage=2), an, lines), [])
        self.assertEqual(self.breaches(self.env(), acparse.parse_analysis(text(kinds="touches-security"), stage=4),
                                       lines), [])

    def test_detected_kept_while_the_diff_has_it(self):
        """_detect_paths records each breach (asked: lifecycle.unapproved_irreversible) and drops it when a later
        attempt's diff no longer has it — like a path rule's path that is no longer changed."""
        from unittest import mock
        from gxengine import driver, lifecycle
        env = self.env()
        env.state, env.log = {}, (lambda *a, **k: None)
        hit = [{"category": "hard-to-revert", "code": "destructive-migration", "path": "lib/x.dart",
                "level": ("human-decision", "notify", False), "note": "destructive: DROP TABLE t"}]
        for breaches, want in ((hit, ["lib/x.dart"]), ([], [])):
            with mock.patch.object(driver, "_changed_now", return_value=(None, [])), \
                    mock.patch.object(driver, "_sstate", return_value={"latest_attempt": 1}), \
                    mock.patch.object(driver, "_additive_schema_breaches", return_value=breaches):
                driver._detect_paths(env, "implement")
            det = env.state["irreversible"]["detected"]
            self.assertEqual([d["path"] for d in det], want)
            if want:
                self.assertEqual((det[0]["source"], det[0]["note"]), (driver.ADDITIVE_SOURCE, "destructive: DROP TABLE t"))
                self.assertEqual([d["path"] for d in lifecycle.unapproved_irreversible(env.state)], want)

    def test_the_state_schema_takes_the_entry(self):
        import json
        from gxengine import driver
        with open(os.path.join(os.path.dirname(schema.__file__), "..", "schemas", "state.schema.json")) as f:
            st = json.load(f)
        det = st["properties"]["irreversible"]["properties"]["detected"]["items"]["properties"]
        self.assertIn(driver.ADDITIVE_SOURCE, det["source"]["enum"])
        self.assertIn("destructive-migration", det["code"]["enum"])


class DiffLines(unittest.TestCase):
    def test_added_and_removed_lines(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            def git(*a):
                return subprocess.run(["git", "-C", d, *a], check=True, capture_output=True, text=True).stdout.strip()
            git("init", "-q", "-b", "main")
            git("config", "user.email", "t@example.invalid")
            git("config", "user.name", "t")
            os.makedirs(os.path.join(d, "lib"))
            with open(os.path.join(d, "lib", "db.dart"), "w") as f:
                f.write("a\nCREATE TABLE words (id INTEGER)\nc\n")
            git("add", "-A")
            git("commit", "-qm", "one")
            old = git("rev-parse", "HEAD")
            with open(os.path.join(d, "lib", "db.dart"), "w") as f:
                f.write("a\nCREATE TABLE words (id INTEGER, x TEXT)\nc\nALTER TABLE words ADD COLUMN y TEXT\n")
            with open(os.path.join(d, "b.bin"), "wb") as f:
                f.write(b"\x00\x01\x02")
            git("add", "-A")
            git("commit", "-qm", "two")
            new = git("rev-parse", "HEAD")
            ctx = gitops.read_context(d, new)
            got = gitops.diff_lines(ctx, old, new)
            self.assertEqual(got, [("lib/db.dart", "-", "CREATE TABLE words (id INTEGER)"),
                                   ("lib/db.dart", "+", "CREATE TABLE words (id INTEGER, x TEXT)"),
                                   ("lib/db.dart", "+", "ALTER TABLE words ADD COLUMN y TEXT")])
            self.assertEqual(gitops.diff_lines(ctx, new, new), [])


if __name__ == "__main__":
    unittest.main()
