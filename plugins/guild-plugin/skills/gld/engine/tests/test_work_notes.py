"""1.2.0 R5 — work notes (gxengine/worknotes.py, plan-4-5 §3.1 R5).

A role result's `notes` [{fact, cue, evidence `path:line`}] (features.work-notes): parsed and clipped, each evidence
checked at the branch's HEAD (kept with the blob id, dropped with why), recorded in runs/<step>/<attempt>/notes.json,
and the earlier attempts' kept notes given to a later role session as in/notes.md (no note → no file). Off: the result
schema, the instruction and the in/ files of before byte for byte (the goldens of test_disclosure_switch and
test_role_text_v2 hold the whole texts)."""

import json
import os
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gxengine import codes, gitops, instructions, paths as pathsmod, results, schema, store, worknotes

NOTE = {"fact": "The quiz type flag is x.", "cue": "implement: where AC 1's flag lives", "evidence": "src/app.py:1"}


def result(**kw):
    out = {"status": "done", "outputs": [], "requests": [], "blocked_by": None, "discoveries": [], "note": "n",
           "irreversible": [], "outside_checks": []}
    out.update(kw)
    return out


class Parse(unittest.TestCase):
    def test_entries_on_one_line_clipped_and_counted(self):
        raw = [dict(NOTE, fact="a\n  b"), {"fact": "x"}, "src/app.py:1", dict(NOTE, cue="c" * 900)]
        got = worknotes.parse({"notes": raw})
        self.assertEqual([n["fact"] for n in got], ["a b", NOTE["fact"]])
        self.assertEqual(len(got[1]["cue"]), worknotes.TEXT_MAX)
        self.assertEqual(len(worknotes.parse({"notes": [NOTE] * 30})), worknotes.NOTES_MAX)
        for none in (None, {}, {"notes": None}, {"notes": NOTE}, []):
            self.assertEqual(worknotes.parse(none), [])

    def test_evidence(self):
        ok = {"src/app.py:1": ("src/app.py", 1, 1), "`src/app.py:3-9`": ("src/app.py", 3, 9),
              "./a/b.md:2": ("a/b.md", 2, 2), "a:b.txt:4": ("a:b.txt", 4, 4), " lib/x.dart:12 ": ("lib/x.dart", 12, 12)}
        for text, want in ok.items():
            self.assertEqual(worknotes.evidence(text), want, text)
        for bad in ("src/app.py", "src/app.py:0", "src/app.py:a", ":3", "/etc/passwd:1", "../x.py:1", "a//b.py:1",
                    "src/app.py:9-3", "a\\b.py:1", "", None):
            self.assertIsInstance(worknotes.evidence(bad), str, bad)


class Check(unittest.TestCase):
    FILES = {"src/app.py": ("b1", b"x = 1\ny = 2\n"), "doc.md": ("b2", b"one\ntwo")}

    def read(self, path):
        return self.FILES.get(path)

    def test_kept_and_dropped(self):
        notes = worknotes.parse({"notes": [NOTE, dict(NOTE, evidence="doc.md:1-2"), dict(NOTE, evidence="src/app.py:3"),
                                           dict(NOTE, evidence="gone.py:1"), dict(NOTE, evidence="in/issue.md")]})
        got = worknotes.check(notes, self.read)
        self.assertEqual([(k["path"], k["start"], k["end"], k["blob"]) for k in got["kept"]],
                         [("src/app.py", 1, 1, "b1"), ("doc.md", 1, 2, "b2")])
        self.assertEqual([d["why"] for d in got["dropped"]],
                         ["line 3 is past the end of src/app.py (2 lines)", "gone.py is not a regular file at HEAD",
                          "not `path:line` or `path:start-end`"])

    def test_a_failing_reader_reads_nothing(self):
        def boom(path):
            raise OSError("x")
        self.assertEqual(len(worknotes.check([NOTE], boom)["dropped"]), 1)


DIFF = "\n".join([                                                     # line numbers of this text: 1 …
    "diff --git a/other.py b/other.py",                                # 1
    "--- a/other.py",                                                   # 2
    "+++ b/other.py",                                                   # 3
    "@@ -1 +1 @@",                                                      # 4
    "-x",                                                               # 5
    "+y",                                                               # 6
    "diff --git a/src/app.py b/src/app.py",                            # 7
    "--- a/src/app.py",                                                 # 8
    "+++ b/src/app.py",                                                 # 9
    "@@ -2,3 +2,4 @@ def f():",                                         # 10
    " b",                                                               # 11 → 2
    "-c",                                                               # 12
    "+C",                                                               # 13 → 3
    "++++ b/other.py",                                                  # 14 → 4 (a body line that looks like one)
    " d",                                                               # 15 → 5
    "@@ -9,0 +10,2 @@",                                                 # 16
    "+@@ -1 +1 @@",                                                     # 17 → 10
    "+k",                                                               # 18 → 11
    "\\ No newline at end of file",                                     # 19
    "diff --git a/\"q\\tz.py\" b/\"q\\tz.py\"",                        # 20
    "--- a/\"q\\tz.py\"",                                               # 21
    "+++ \"b/q\\tz.py\"",                                               # 22
    "@@ -0,0 +1 @@",                                                    # 23
    "+z",                                                               # 24
    ""])
APP = "a\nb\nC\n+++ b/other.py\nd\n6\n7\n8\n9\n@@ -1 +1 @@\nk"               # src/app.py at HEAD: 11 lines


class Remap(unittest.TestCase):
    """1.5.13 W1 (v130-k §7 ②, NEXT 12-08): an evidence the session counted in review.diff, not in its file."""

    def test_the_file_side_of_one_section(self):
        self.assertEqual(worknotes.diff_lines(DIFF, "src/app.py"),
                         {11: (2, "b"), 13: (3, "C"), 14: (4, "+++ b/other.py"), 15: (5, "d"), 17: (10, "@@ -1 +1 @@"),
                          18: (11, "k")})
        self.assertEqual(worknotes.diff_lines(DIFF, "other.py"), {6: (1, "y")})
        self.assertEqual(worknotes.diff_lines(DIFF, "q\tz.py"), {24: (1, "z")}, "a quoted name, unquoted")
        self.assertEqual(worknotes.diff_lines(DIFF, "nope.py"), {})
        self.assertEqual(worknotes.diff_lines(None, "src/app.py"), {})

    def test_remap(self):
        data = APP.encode()
        for (s, e), want in {(11, 15): (2, 5), (17, 18): (10, 11), (17, 17): (10, 10), (11, 11): (2, 2)}.items():
            self.assertEqual(worknotes.remap(DIFF, "src/app.py", s, e, data), want, (s, e))
        for s, e in ((12, 15), (11, 12), (10, 15), (11, 19), (6, 11), (3, 11), (11, 30)):
            self.assertIsNone(worknotes.remap(DIFF, "src/app.py", s, e, data), (s, e))
        moved = ("a\nINSERTED\n" + APP[2:]).encode()                     # the file changed after the diff
        self.assertIsNone(worknotes.remap(DIFF, "src/app.py", 11, 15, moved))
        self.assertEqual(worknotes.remap(DIFF, "src/app.py", 17, 18, moved), None)
        self.assertIsNone(worknotes.remap(DIFF, "src/app.py", 11, 15, b"a\nb\nC\n"), "past the end after remapping")

    def test_never_across_two_hunks(self):
        """Review: both ends in the section is not enough — lines 15-17 span two hunks (file lines 5 and 10, the four
        between never shown), so no remap."""
        self.assertIsNone(worknotes.remap(DIFF, "src/app.py", 15, 17, APP.encode()))
        self.assertEqual(worknotes.remap(DIFF, "src/app.py", 17, 18, APP.encode()), (10, 11))

    def test_a_quoted_name(self):
        quoted = DIFF.replace('+++ "b/q\\tz.py"', '+++ "b/\\354\\235\\264.md"')
        self.assertEqual(worknotes.diff_lines(quoted, "\uc774.md"), {24: (1, "z")}, "git's C quoting undone")
        self.assertIsNone(worknotes._unquote('"b/\\9x"'))

    def test_check_keeps_it_remapped_only_when_past_the_end(self):
        read = {"src/app.py": ("b1", APP.encode()), "other.py": ("b2", b"y\n")}.get
        notes = [dict(NOTE, evidence="src/app.py:13-15"), dict(NOTE, evidence="src/app.py:10-11"),
                 dict(NOTE, evidence="src/app.py:12-13"), dict(NOTE, evidence="other.py:6")]
        got = worknotes.check(notes, read, DIFF)
        self.assertEqual([(k["evidence"], k["start"], k["end"], k.get("remapped")) for k in got["kept"]],
                         [("src/app.py:13-15", 3, 5, worknotes.REMAPPED),
                          ("src/app.py:10-11", 10, 11, None),                     # inside the file: its own lines
                          ("other.py:6", 1, 1, worknotes.REMAPPED)])
        self.assertEqual([d["why"] for d in got["dropped"]], ["line 13 is past the end of src/app.py (11 lines)"])
        self.assertEqual(worknotes.check(notes, read), worknotes.check(notes, read, None))
        self.assertEqual(len(worknotes.check(notes, read)["dropped"]), 3, "no diff: as before")
        self.assertEqual(worknotes.REMAPPED, "remapped-from-review-diff")


class Repo(unittest.TestCase):
    """record and notes_md on a real repository: checked at HEAD, marked at a later HEAD."""

    def setUp(self):
        from tests.helpers.gitrepo import GitRepo
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = GitRepo.create(self._tmp.name, with_remote=False,
                                   files={"src/app.py": "x = 1\n", "README.md": "app\nmore\n", "doc.md": "d\n"})
        git_dir = os.path.join(self.repo.path, ".git")
        self.ctx = gitops.GitContext(git_dir, git_dir, self.repo.path, self.repo.path, self.repo.head(), None, None,
                                     base_env=self.repo.env)
        self.paths = pathsmod.EnginePaths(os.path.join(self._tmp.name, "home"), "acme/app", 42)

    def test_record_then_the_next_attempt_reads_them(self):
        res = result(notes=[NOTE, dict(NOTE, fact="README has two lines.", evidence="README.md:1-2"),
                            dict(NOTE, fact="doc", evidence="doc.md:1"), dict(NOTE, evidence="src/app.py:5")])
        rec, why = worknotes.record(self.ctx, self.paths, "design", 1, res)
        self.assertIsNone(why)
        self.assertEqual(rec, store.read_work_notes(self.paths, "design", 1))
        self.assertEqual(rec["head"], self.repo.head())
        self.assertEqual(len(rec["kept"]), 3)
        self.assertEqual([d["evidence"] for d in rec["dropped"]], ["src/app.py:5"])
        self.repo.write("README.md", "changed\nmore\n")
        self.repo.git("rm", "-q", "doc.md")
        head = self.repo.commit("later")
        md = worknotes.notes_md(self.paths, ["analyze", "design", "implement"], worknotes.blob_reader(self.ctx, head),
                                head)
        self.assertIn(f"this attempt's HEAD ({head[:12]})", md)
        self.assertIn("- `design` attempt 1: The quiz type flag is x.\n  - when: implement: where AC 1's flag lives\n"
                      "  - see: `src/app.py:1` — same file\n", md)
        self.assertIn("  - see: `README.md:1-2` — the file changed since — the lines may have moved\n", md)
        self.assertIn("  - see: `doc.md:1` — the file is gone at this HEAD\n", md)
        self.assertNotIn("src/app.py:5", md, "a dropped note is never given on")

    def test_none_without_a_kept_note(self):
        head = self.repo.head()
        read = worknotes.blob_reader(self.ctx, head)
        self.assertIsNone(worknotes.notes_md(self.paths, ["design"], read, head))
        self.assertEqual(worknotes.record(self.ctx, self.paths, "design", 1, result()), (None, None))
        self.assertFalse(os.path.exists(self.paths.attempt_file("design", 1, store.WORK_NOTES_FILE)))
        worknotes.record(self.ctx, self.paths, "design", 1, result(notes=[dict(NOTE, evidence="nope.py:1")]))
        self.assertIsNone(worknotes.notes_md(self.paths, ["design"], read, head), "only dropped notes: no file")

    def test_newest_kept_and_older_counted(self):
        for n in range(1, 5):
            worknotes.record(self.ctx, self.paths, "design", n, result(notes=[dict(NOTE, fact=f"f{n}-{i}")
                                                                               for i in range(20)]))
        head = self.repo.head()
        md = worknotes.notes_md(self.paths, ["design"], worknotes.blob_reader(self.ctx, head), head)
        self.assertIn(f"({80 - worknotes.MD_NOTES_MAX} older notes left out.)", md)
        self.assertNotIn("f1-0", md)
        self.assertIn("f4-19", md)

    def test_a_broken_record_is_left_out_and_counted(self):
        worknotes.record(self.ctx, self.paths, "design", 1, result(notes=[NOTE]))
        os.makedirs(self.paths.attempt_dir("design", 2))
        with open(self.paths.attempt_file("design", 2, store.WORK_NOTES_FILE), "w") as f:
            f.write("{")
        head = self.repo.head()
        md = worknotes.notes_md(self.paths, ["design"], worknotes.blob_reader(self.ctx, head), head)
        self.assertIn("(1 notes record(s) could not be read and are left out.)", md)
        self.assertIn(NOTE["fact"], md)

    def test_record_remaps_through_the_attempt_s_review_diff(self):
        """1.5.13 W1: the shape of wn-v's 5 dropped notes — the session read in/review.diff and wrote its line
        numbers; record keeps the note at the file's lines, marked, and notes_md says so."""
        base = self.repo.head()
        self.repo.write("src/app.py", "".join(f"v{i} = {i}\n" for i in range(1, 9)))
        self.repo.commit("grow")
        diff = self.repo.git("diff", base, "HEAD")
        self.assertTrue(diff.startswith("diff --git a/src/app.py"))
        store.write_in_file(self.paths, "review", 1, codes.InFile.REVIEW_DIFF.value, diff)
        at = diff.split("\n").index("+v3 = 3") + 1                    # its line in review.diff
        self.assertGreater(at + 2, 8)
        res = result(notes=[dict(NOTE, fact="v3 to v5", evidence=f"src/app.py:{at}-{at + 2}")])
        rec, why = worknotes.record(self.ctx, self.paths, "review", 1, res)
        self.assertIsNone(why)
        self.assertEqual([(k["start"], k["end"], k["remapped"]) for k in rec["kept"]], [(3, 5, worknotes.REMAPPED)])
        self.assertEqual(rec, store.read_work_notes(self.paths, "review", 1), "the schema takes the mark")
        head = self.repo.head()
        md = worknotes.notes_md(self.paths, ["review"], worknotes.blob_reader(self.ctx, head), head)
        self.assertIn(f"  - see: `src/app.py:3-5` — same file ({worknotes.REMAPPED}: the session wrote lines "
                      f"{at}-{at + 2} of review.diff)\n", md)
        rec2, _ = worknotes.record(self.ctx, self.paths, "review", 2, res)
        self.assertEqual(rec2["kept"], [], "an attempt without in/review.diff: as before")

    def test_record_never_raises(self):
        with mock.patch.object(gitops, "head", side_effect=gitops.GitError("no")):
            rec, why = worknotes.record(self.ctx, self.paths, "design", 1, result(notes=[NOTE]))
        self.assertIsNone(rec)
        self.assertIn("work notes of design attempt 1 not recorded: GitError: no", why)


class ResultSchema(unittest.TestCase):
    def test_off_has_no_notes_and_on_adds_one_optional_property(self):
        for kind in ("work", "review"):
            off = results.result_schema(kind, 4, ["fix-discovery"])
            on = results.result_schema(kind, 4, ["fix-discovery"], notes=True)
            schema.check_schema(on)
            self.assertNotIn("notes", off["properties"])
            self.assertEqual(set(on["properties"]) - set(off["properties"]), {"notes"})
            self.assertEqual(on["required"], off["required"])
            self.assertEqual(on["properties"]["notes"]["items"]["required"], ["fact", "cue", "evidence"])
        self.assertEqual(results.result_schema("work", 4, [], notes=True)["properties"]["notes"],
                         results.result_schema("review", 4, [], notes=True)["properties"]["notes"])
        self.assertEqual(results.NOTES_PROPERTY, worknotes.PROPERTY)

    def test_from_stage_3(self):
        with self.assertRaises(ValueError):
            results.result_schema("work", 2, [], notes=True)

    def test_validate(self):
        v = lambda r, on: results.validate_result(r, "review", 4, [], (), notes=on)       # noqa: E731
        rev = dict(result(), verdict="pass", reviewed=["a"], checks=[], findings=[])
        del rev["requests"], rev["outside_checks"]               # none in the catalog, none registered
        self.assertEqual(v(dict(rev, notes=[NOTE]), True), [])
        self.assertEqual(v(rev, True), [], "optional")
        self.assertTrue(v(dict(rev, notes=[NOTE]), False), "off: an unknown field")
        self.assertTrue(v(dict(rev, notes=[dict(NOTE, extra=1)]), True))

    def test_judge_role_passes_the_switch(self):
        proc = NS(step=lambda s: NS(id=s, kind="role", role_class="judge", is_judge=True, is_review=False))
        facts = {"session": {"end": codes.SessionEnd.COMPLETED.value}, "ownership": {"ok": True, "foreign": []},
                 "control_files": {"ok": True}, "judge_writes_outside": []}
        with mock.patch.object(results, "validate_result", return_value=["x"]) as val:
            results.judge_role(proc, "qa", {"result_kind": "work"}, result(), facts, stage=4, notes=True)
        self.assertIs(val.call_args.kwargs["notes"], True)


class Instruction(unittest.TestCase):
    STEP = {"id": "review", "kind": "role", "name": "tester"}
    FIELDS = {"issue": 42, "attempt": 2, "role": "tester", "role_class": "judge", "in_dir": "/eh/in",
              "in_files": ["issue.md", "notes.md"], "checks": ["test-quality"]}

    def test_on_is_off_plus_the_last_section(self):
        off = instructions.build_instruction(self.STEP, self.FIELDS, stage=4)
        on = instructions.build_instruction(self.STEP, self.FIELDS, stage=4, notes=True)
        self.assertEqual(on, off.rstrip("\n") + "\n\n" + instructions.notes_section() + "\n")
        self.assertEqual(on.count(instructions.NOTES_HEADING), 1)
        self.assertIn("- `notes.md` — " + instructions.IN_FILE_NOTES["notes.md"], off)
        self.assertIn(f"At most {worknotes.NOTES_MAX};", instructions.notes_section())
        self.assertIn("the line numbers are the file's own, not those of `review.diff`", instructions.notes_section())

    def test_from_stage_3(self):
        with self.assertRaises(ValueError):
            instructions.build_instruction(self.STEP, self.FIELDS, stage=2, notes=True)


class Registry(unittest.TestCase):
    def test_the_in_file_and_the_record(self):
        self.assertEqual(worknotes.IN_FILE, "notes.md")
        self.assertIn(worknotes.IN_FILE, codes.STAGE3_IN_FILES)
        self.assertEqual(store.WORK_NOTES_FILE, "notes.json")
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data",
                               "artifacts.json"), encoding="utf-8") as f:
            arts = {a["id"]: a for a in json.load(f)["artifacts"]}
        self.assertEqual(arts["notes.next"]["where"], {"in": "notes.md"})
        self.assertEqual(arts["notes.work"]["where"], {"records": ["runs/{step}/{attempt}/notes.json"]})


if __name__ == "__main__":
    unittest.main()


from tests import s3_world as S                                          # noqa: E402
from tests import test_stage4_wiring as T4                               # noqa: E402


class World(T4.Stage4World):
    """A stage-4 run of the fake world: design leaves two notes (one whose line is not there), implement and the
    review come after it."""

    features = None

    def setUp(self):
        self.cfg = S.config(**({"features": self.features} if self.features is not None else {}))
        super().setUp()

    def run_it(self):
        design = [{"write": {f"{S.SPECS}/skeleton.md": "s\n"},
                   "structured": S.result(notes=[NOTE, dict(NOTE, fact="no such line", evidence="src/app.py:40")])}]
        self.ok(self.run4(self.leader(), session=S.FakeSession(self.w, self.actions(design=design))))

    def notes_files(self):
        return sorted(os.path.relpath(os.path.join(d, f), self.w.paths().issue_dir)
                      for d, _, fs in os.walk(self.w.paths().issue_dir) for f in fs
                      if f in (store.WORK_NOTES_FILE, worknotes.IN_FILE))


class SwitchOff(World):
    def test_nothing_of_it(self):
        """The design result carries `notes`: off, the fake judge takes it (the real schema check would refuse an
        unknown field); no session is asked, nothing is checked, recorded or given on."""
        self.run_it()
        self.assertEqual(self.notes_files(), [])
        self.assertEqual({j["notes"] for j in self.results.judged}, {False})
        self.assertNotIn(instructions.NOTES_HEADING, self.brief("implement", 1)["instruction"])
        with open(self.w.paths().attempt_file("implement", 1, "result-schema.json"), encoding="utf-8") as f:
            self.assertNotIn('"notes"', f.read())


class SwitchOn(World):
    features = {"work-notes": True}

    def test_asked_checked_recorded_and_given_on(self):
        self.run_it()
        rec = store.read_work_notes(self.w.paths(), "design", 1)
        self.assertEqual([k["evidence"] for k in rec["kept"]], ["src/app.py:1"])
        self.assertEqual([d["why"] for d in rec["dropped"]], ["line 40 is past the end of src/app.py (1 lines)"])
        self.assertEqual({j["step"] for j in self.results.judged if j["notes"]}, {j["step"] for j in self.results.judged})
        analyze, implement = self.brief("analyze", 1), self.brief("implement", 1)
        for b in (analyze, implement):
            self.assertTrue(b["instruction"].endswith(instructions.notes_section() + "\n"))
        self.assertNotIn(worknotes.IN_FILE, analyze["in_files"], "no earlier note: no file")
        self.assertEqual(implement["in_files"][-1], worknotes.IN_FILE)
        md = self.in_file("implement", 1, worknotes.IN_FILE)
        self.assertIn("- `design` attempt 1: The quiz type flag is x.", md)
        self.assertIn("`src/app.py:1` — same file", md)
        self.assertNotIn("no such line", md)
        with open(self.w.paths().attempt_file("implement", 1, "result-schema.json"), encoding="utf-8") as f:
            self.assertIn("notes", json.loads(f.read())["properties"])

    def test_stage_3_too(self):
        self.ok(self.run4(self.leader(), stage=3))
        self.assertTrue(self.brief("implement", 1)["instruction"].endswith(instructions.notes_section() + "\n"))


class Variant(unittest.TestCase):
    """The replay variant work-notes (replay_variants.work_notes / with_notes, replay.worktree_notes)."""

    def setUp(self):
        from tests.test_replay_rebuilt import Records
        self.rec = Records()
        self.rec.setUp()
        self.addCleanup(self.rec.tearDown)
        self.rec.leader_input(4)

    def test_the_engine_s_text_and_schema_with_the_switch(self):
        from gxengine import replay, replay_variants as V
        self.assertEqual(V.WORK_NOTES, worknotes.SWITCH)
        self.assertEqual(V.NOTES_PROPERTY, worknotes.PROPERTY)
        self.assertIn(V.WORK_NOTES, V.REBUILT)
        self.assertIs(V.get("work-notes"), V.work_notes)
        new_in = "/replay/run/sessions/1/in"
        for src, step_id in (("start", "analyze"), ("feature", "review-tests"), ("feature", "design"),
                             ("feature", "qa")):
            with self.subTest(step=step_id):
                item, brief, f = self.rec.role(src, step_id)
                got = replay.rebuilt_instruction(item, brief, brief["instruction"], new_in, None)
                on = V.work_notes(dict(json.loads(json.dumps(brief)), instruction=got), new_in)[0]
                self.assertEqual(on["instruction"], instructions.build_instruction(
                    {"id": step_id}, dict(f, in_dir=new_in), stage=4, notes=True))
        for kind in ("work", "review"):
            off = results.result_schema(kind, 4, ["fix-discovery"])
            self.assertEqual(V.with_notes(off), results.result_schema(kind, 4, ["fix-discovery"], notes=True))
            self.assertNotIn("notes", off["properties"], "the session's schema object is not changed")

    def test_not_applicable(self):
        from gxengine import replay_variants as V
        item, brief, f = self.rec.role("feature", "review-tests")
        for bad in (dict(brief, role_class="work"), dict(brief, kind="leader"),
                    dict(brief, instruction="## Task\n\nstage 2 text\n"),
                    dict(brief, instruction=brief["instruction"] + "\n"),
                    dict(brief, instruction=instructions.build_instruction({"id": "review-tests"}, f, stage=4,
                                                                           notes=True))):
            with self.assertRaises(V.VariantError):
                V.work_notes(json.loads(json.dumps(bad)), f["in_dir"])
        with self.assertRaises(V.VariantError):
            V.with_notes(results.result_schema("review", 4, [], notes=True))

    def test_the_schema_of_a_record_made_with_the_switch(self):
        from gxengine import replay
        _item, brief, f = self.rec.role("feature", "review-tests")
        rec = instructions.build_instruction({"id": "review-tests"}, f, stage=4, notes=True)
        with mock.patch.object(replay, "_catalog_from_instruction", return_value=["fix-discovery"]):
            self.assertEqual(replay.recompute_role_schema(dict(brief, result_kind="review", instruction=rec)),
                             results.result_schema("review", 4, ["fix-discovery"], notes=True))
            self.assertEqual(replay.recompute_role_schema(dict(brief, result_kind="review")),
                             results.result_schema("review", 4, ["fix-discovery"]))

    def test_the_notes_a_replayed_session_leaves(self):
        from gxengine import replay
        with tempfile.TemporaryDirectory() as wt:
            os.makedirs(os.path.join(wt, "src"))
            with open(os.path.join(wt, "src", "app.py"), "w") as f:
                f.write("x = 1\ny = 2\n")
            os.symlink(os.path.join(wt, "src", "app.py"), os.path.join(wt, "link.py"))
            got = replay.worktree_notes(wt, result(notes=[NOTE, dict(NOTE, evidence="src/app.py:2-3"),
                                                          dict(NOTE, evidence="link.py:1"),
                                                          dict(NOTE, evidence="../x.py:1")]))
        self.assertEqual((got["given"], got["kept"]), (4, 1))
        self.assertEqual(got["dropped"], ["line 3 is past the end of src/app.py (2 lines)",
                                          "link.py is not a regular file at HEAD",
                                          "'../x.py' is not a repository-relative path"])

    def test_a_replayed_session_s_review_diff_remaps_too(self):
        from gxengine import replay
        with tempfile.TemporaryDirectory() as wt, tempfile.TemporaryDirectory() as in_dir:
            os.makedirs(os.path.join(wt, "src"))
            with open(os.path.join(wt, "src", "app.py"), "w") as f:
                f.write(APP)
            note = dict(NOTE, evidence="src/app.py:13-15")
            self.assertEqual(replay.worktree_notes(wt, result(notes=[note]), in_dir)["kept"], 0, "no review.diff")
            with open(os.path.join(in_dir, "review.diff"), "w") as f:
                f.write(DIFF)
            got = replay.worktree_notes(wt, result(notes=[note]), in_dir)
        self.assertEqual(got, {"given": 1, "kept": 1, "dropped": [], "remapped": 1})

    def test_compare_counts_them(self):
        from gxengine import replay
        with tempfile.TemporaryDirectory() as run:
            with open(os.path.join(run, "run.json"), "w") as f:
                json.dump({"run_id": "r", "variant": "work-notes", "instruction": "rebuilt",
                           "sessions": [{"n": 1}, {"n": 2}]}, f)
            for n, notes in ((1, {"given": 3, "kept": 3, "dropped": []}), (2, {"given": 1, "kept": 0,
                                                                                "dropped": ["x"]})):
                os.makedirs(os.path.join(run, "sessions", str(n)))
                with open(os.path.join(run, "sessions", str(n), "replay.json"), "w") as f:
                    json.dump({"n": n, "source": f"/nowhere/{n}", "status": "skip: test", "notes": notes}, f)
            rep = replay.compare(run)
        self.assertEqual(rep["notes"], {"sessions": 2, "given": 4, "kept": 3})
        self.assertIn("작업 노트(이 실행의 세션이 남긴 것, 작업 트리에서 확인): 세션 2 · 노트 4 · 유효 3/4 (75%) (목표 ≥ 95%)",
                      replay.compare_markdown(rep))
