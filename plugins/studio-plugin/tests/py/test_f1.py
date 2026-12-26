"""Studio 0.2.8 (s2v 0.17.0's visuals): s2v's drawing and reveal warnings fail the checks (`s2vlint.FAIL_WARNINGS`),
`::video` fails the script and board checks (`claims/check.video_problems`), the board check names a teaching-note
block board touched (`board.note_problems`, `notes.touched`), motion is presentation only on real s2v, the router
keeps board on board, `doc s2v-syntax`'s limit and `s2v.min_version` 0.17.0."""

import io
import json
import os
import unittest

import helpers
import state_fixtures as F
from helpers import StudioTestCase
from stdo import board, clips, machine, s2vlint
from stdo.claims import check as ccheck, notes
from stdo.setup import doc, initcmd
from stdo.state import collect, router, store
from stdo.state import schema
from test_m1e import S2, FlowCase
from test_m1f import VoiceCase
from test_m1g import BoardCase
import test_pilot1b

NEW = ("reveal-no-cue", "reveal-unreached", "svg-part", "svg-color", "chart-pie-total")
CUE = ("reveal-no-cue", "reveal-unreached", "svg-part")  # board's: information at script and cast
CONTENT = ("svg-color", "chart-pie-total")  # fail at every stage
M = "<!-- studio:note -->"
GEN = '::video{gen="Early morning city street after rain, slow dolly forward" seconds=3}'
SRC = "::video{src=assets/clip.mp4 start=2}"


def diag(code):
    return "script.ko.md:3 warning [%s] a message about %s" % (code, code)


# ---------------------------------------------------------------- the five warnings

class Warnings(unittest.TestCase):
    def test_stage_switch(self):
        self.assertEqual({k: v.get("fail_cues") for k, v in schema.STAGE_CHECKS.items() if "fail_cues" in v},
                         {"script": False, "cast": False, "board": True})
        self.assertEqual(set(s2vlint.CUE_WARNINGS), set(CUE))
        for code in CONTENT:
            self.assertIn(code, s2vlint.FAIL_WARNINGS)

    def test_cue_codes_are_information_without_fail_cues(self):
        for code in CUE:
            r = s2vlint.run("/s2v", "/none/script.ko.md", "lint", runner=lambda a, e, c=code: (0, diag(c)), lang="ko",
                            fail_cues=False)
            self.assertTrue(r.passed, code)
            self.assertEqual(r.info(), ["s2v lint: %s (board fixes the cues): a message about %s" % (code, code)])
        for code in CONTENT:
            r = s2vlint.run("/s2v", "/none/script.ko.md", "lint", runner=lambda a, e, c=code: (0, diag(c)), lang="ko",
                            fail_cues=False)
            self.assertFalse(r.passed, code)
            self.assertEqual(r.info(), [])

    def test_each_new_code_fails_lint_and_check(self):
        for code in NEW:
            for mode in s2vlint.MODES:
                r = s2vlint.run("/s2v", "/none/script.ko.md", mode, runner=lambda a, e, c=code: (0, diag(c)), lang="ko")
                self.assertFalse(r.passed, (code, mode))
                self.assertEqual(r.problems()[:2], ["s2v %s: %s" % (mode, code),
                                                    "s2v %s: a message about %s" % (mode, code)])

    def test_other_warnings_still_pass(self):
        r = s2vlint.run("/s2v", "/none/script.ko.md", "lint", runner=lambda a, e: (0, diag("chart-rows")), lang="ko")
        self.assertTrue(r.passed)


class WarningsAtScript(FlowCase):
    def test_content_codes_fail_cue_codes_inform(self):
        self.to_script()
        self.assertEqual(self.check("--narration"), 0, self.out + self.err)
        for code in CONTENT:
            self.scenario({"lint": {"warnings": [{"code": code, "message": "from the scenario"}]}})
            self.assertEqual(self.check("--narration"), 1, code)
            self.assertIn("s2v lint: %s" % code, self.out)
            self.assertEqual(self.result()["details"]["lint"]["failures"], [code])
        for code in CUE:
            self.scenario({"lint": {"warnings": [{"code": code, "message": "from the scenario"}]}})
            self.assertEqual(self.check("--narration"), 0, code + self.out)
            self.assertIn("warning: s2v lint: %s (board fixes the cues): from the scenario" % code, self.out)


class WarningsAtCast(VoiceCase):
    def test_content_codes_fail_cue_codes_inform(self):
        self.cast_script()
        self.changes({"空港": "쿠우코오"})
        self.assertEqual(self.actors(), 0, self.out + self.err)
        for code in CONTENT:
            self.scenario({"lint": {"warnings": [{"code": code, "message": "from the scenario"}]}})
            self.assertEqual(self.actors(), 1, code)
            self.assertIn("s2v lint: %s" % code, self.out)
        for code in CUE:
            self.scenario({"lint": {"warnings": [{"code": code, "message": "from the scenario"}]}})
            self.assertEqual(self.actors(), 0, code + self.out)
            self.assertIn("warning: s2v lint: %s (board fixes the cues): from the scenario" % code, self.out)


class WarningsAtBoard(BoardCase):
    def test_new_codes_fail_the_board_check(self):
        self.themed()
        self.credit_draft()
        self.assertEqual(self.credit(), 0, self.err)
        self.assertEqual(self.check_board(), 0, self.out + self.err)
        for code in NEW:
            self.scenario({"lint": {"warnings": [{"code": code, "message": "from the scenario"}]}})
            self.assertEqual(self.check_board(), 1, code)
            self.assertIn("s2v check: %s" % code, self.out)


# ---------------------------------------------------------------- ::video

class VideoUnit(unittest.TestCase):
    HEAD = "---\ntitle: t\nlang: ko\n---\n\n# 하나 {#one}\n\n문장입니다.\n\n"

    def test_found(self):
        for line in (GEN, SRC, "  " + GEN, '::video{gen="x" from=assets/a.png}'):
            got = ccheck.video_problems(self.HEAD + line + "\n")
            self.assertEqual(len(got), 1, line)
            self.assertTrue(got[0].startswith("scene 1: ::video"), got)
            self.assertIn(ccheck.VIDEO_WHY, got[0])
            if "gen=" in line:  # 0.2.9: and why (no consent can be given in this version)
                self.assertTrue(got[0].endswith(clips.OFF_WHY), got)

    def test_text_is_not_a_block(self):
        for body in ("```\n%s\n```\n" % GEN, ":::code\n```markdown\n%s\n```\n:::\n" % SRC,
                     ":::markdown\n%s\n:::\n" % SRC, "~~~\n%s\n~~~\n" % SRC, "문장에 ::video 라고 씁니다.\n",
                     "    %s\n" % SRC):
            self.assertEqual(ccheck.video_problems(self.HEAD + body), [], body)

    def test_card_closed_with_more_colons(self):
        body = "::::compare\n:::bullets\n- 가\n:::\n::::\n\n%s\n" % GEN
        got = ccheck.video_problems(self.HEAD + body)
        self.assertEqual(len(got), 1, got)
        self.assertEqual(ccheck.video_problems(self.HEAD + "::::compare\n:::\n%s\n::::\n" % GEN), [])

    def test_comment(self):
        self.assertEqual(ccheck.video_problems(self.HEAD + "<!--\n%s\n-->\n" % GEN), [])
        self.assertEqual(len(ccheck.video_problems(self.HEAD + "<!-- note -->\n%s\n" % GEN)), 1)

    def test_backtick_in_info_string_is_no_fence(self):
        self.assertEqual(len(ccheck.video_problems(self.HEAD + "``` a`b\n\n%s\n" % GEN)), 1)

    def test_before_the_first_heading_is_the_first_scene(self):
        got = ccheck.video_problems("---\ntitle: t\nlang: ko\n---\n\n%s\n\n# 하나\n\n%s\n" % (GEN, SRC))
        self.assertEqual([g.split(":")[0] for g in got], ["scene 1", "scene 2"])

    def test_clip_diagnostics_and_board_wording(self):
        got = ccheck.video_problems(self.HEAD, None, [{"severity": "warning", "code": "clip-frozen", "message": "m"}])
        self.assertEqual(len(got), 1)
        self.assertIn("clip-frozen", got[0])
        self.assertIn("(at the script stage)", ccheck.video_problems(self.HEAD + GEN, stage="board")[0])
        self.assertNotIn("(at the script stage)", ccheck.video_problems(self.HEAD + GEN)[0])

    def test_inspect_files_of_kind_video(self):
        ins = {"files": [{"path": "assets/a.png", "kind": "image"}, {"path": "c.mp4", "kind": "image,video"}]}
        got = ccheck.video_problems(self.HEAD, ins)
        self.assertEqual(len(got), 1)
        self.assertIn("c.mp4", got[0])
        self.assertEqual(len(ccheck.video_problems(self.HEAD + SRC + "\n", ins)), 1)  # named once


class VideoAtScript(FlowCase):
    def test_gen_and_src_fail(self):
        self.to_script()
        with open(os.path.join(self.vdir, "script.ko.md")) as f:
            text = f.read()
        for line in (GEN, SRC):
            with open(os.path.join(self.vdir, "script.ko.md"), "w") as f:
                f.write(text.replace("\n::title[출국]\n", "\n%s\n\n::title[출국]\n" % line, 1))
            self.assertEqual(self.check("--narration"), 1, line)
            self.assertIn(ccheck.VIDEO_WHY, self.out)


class VideoAtBoard(BoardCase):
    def test_gen_and_src_fail(self):
        self.themed()
        self.credit_draft()
        self.assertEqual(self.credit(), 0, self.err)
        p = os.path.join(self.vdir, "script.ko.md")
        with open(p) as f:
            text = f.read()
        for line in (GEN, SRC):
            with open(p, "w") as f:
                f.write(text + "\n%s\n" % line)
            self.assertEqual(self.check_board(), 1, line)
            self.assertIn(ccheck.VIDEO_WHY, self.out)


# ---------------------------------------------------------------- teaching notes at board

class NotesUnit(unittest.TestCase):
    TEXT = ("---\ntitle: t\nlang: ko\n---\n\n# 하나 {#one}\n\n문장입니다.\n\n::title[t]\n\n# 둘 {#two}\n\n"
            "%s\n조사로 쓰일 때 이 글자는 와로 읽습니다.\n\n%s\n:::bullets\n- 와로 읽음\n:::\n\n"
            ":::stat\n- **1,200원** 한 달\n:::\n" % (M, M))

    def test_touched(self):
        self.assertEqual(notes.touched(self.TEXT), [])
        cued = self.TEXT.replace("와로 읽습니다", ":cue[와로]{highlight=0} 읽습니다")
        got = notes.touched(cued)
        self.assertTrue(got[0].startswith("a teaching note holds no text directive"), got)
        self.assertTrue(all(g.startswith(notes.RAW_PREFIXES) for g in got), got)
        spoken = self.TEXT.replace("\n조사로 쓰일", "\nnarrator{emo=calm}: 조사로 쓰일")
        self.assertTrue(any(g.startswith("a teaching note has no speaker prefix") for g in notes.touched(spoken)))
        revealed = self.TEXT.replace(":::bullets\n", ":::bullets{reveal=cue}\n")
        self.assertEqual(notes.touched(revealed), ["likely the marked :::bullets card in scene 2 (attributes on its "
                                                   "opening line: :::bullets{reveal=cue})"])
        # motion on a block that is no note touches nothing
        self.assertEqual(notes.touched(self.TEXT.replace(":::stat\n", ":::stat{reveal=cue count=off}\n")), [])

    def test_note_problems(self):
        def state(n):
            return {"langs": {"ko": {"approved": {"1": {"tuple": {"content": "c", "notes": n}}}}}}
        h = collect.hashes.hash_of(notes.blocks(self.TEXT))
        self.assertEqual(board.note_problems(state(h), "ko", {"notes": h}, self.TEXT), [])
        self.assertEqual(board.note_problems({"langs": {"ko": {"approved": {}}}}, "ko", {"notes": "x"}, self.TEXT),
                         [])
        cued = self.TEXT.replace("와로 읽습니다", ":cue[와로]{highlight=0} 읽습니다")
        cur = collect.hashes.hash_of(notes.blocks(cued))
        self.assertNotEqual(cur, h)
        got = board.note_problems(state(h), "ko", {"notes": cur}, cued)
        self.assertEqual(len(got), 1)  # one problem, every place in it
        self.assertTrue(got[0].startswith(board.NOTES_CHANGED + ": a teaching note holds no text directive"), got)
        # no marker approved, none now: nothing to say (`.get` on both sides)
        self.assertEqual(board.note_problems({"langs": {"ko": {"approved": {"1": {"tuple": {}}}}}}, "ko", {}, ""), [])


class NotesAtBoard(BoardCase):
    def test_a_note_board_touches_fails_with_the_reason(self):
        self.themed()
        self.credit_draft()
        self.assertEqual(self.credit(), 0, self.err)
        p = os.path.join(self.vdir, "script.ko.md")
        with open(p) as f:
            text = f.read()
        self.assertIn("\n\n%s\n" % S2, text)
        marked = text.replace("\n\n%s\n" % S2, "\n\n%s\n%s\n" % (M, S2), 1)  # a marked paragraph ① approved
        with open(p, "w") as f:
            f.write(marked)
        st = store.read_state(self.vdir)
        st["langs"]["ko"]["approved"]["1"]["tuple"]["notes"] = collect.script_notes(p)
        with open(os.path.join(self.vdir, "work", "state.json"), "w") as f:
            json.dump(st, f)
        self.assertEqual(self.state("next", "v1", "--enter", "board", "--output", "youtube"), 0, self.out + self.err)
        self.assertEqual(self.check_board(), 0, self.out + self.err)
        word = S2.split()[0]
        with open(p, "w") as f:
            f.write(marked.replace(S2, S2.replace(word, ":cue[%s]{highlight=0}" % word, 1), 1))
        self.assertEqual(self.check_board(), 1)
        self.assertIn(board.NOTES_CHANGED, self.out)
        self.assertIn("a teaching note holds no text directive: :cue[%s]" % word, self.out)


class RouterKeepsBoard(unittest.TestCase):
    def test_presentation_stays_notes_go_to_verify(self):
        s, c = F.state(), dict(F.current(), notes="n1")
        F.approve_all(s, F.current(), upto="2")
        s["langs"]["ko"]["approved"]["1"]["tuple"]["notes"] = "n1"
        d = router.decide(s, "ko", c)
        self.assertEqual(d.redo["stage"], "board")
        moved = F.changed(c, presentation={"youtube": "p-cues"})  # cues, reveal, appear, pace, count
        self.assertEqual(router.decide(s, "ko", moved).redo["stage"], "board")
        touched = F.changed(c, notes="n2")
        self.assertEqual(router.decide(s, "ko", touched).redo["stage"], "verify")


# ---------------------------------------------------------------- real s2v

PLAIN = """---
title: 공항 단어
lang: ko
theme: dark
outputs:
  youtube: { aspect: "16:9" }
---

# 공항 단어 {#intro}

공항에서 쓰는 단어를 봅니다.

::title[공항 단어]

# 숫자 {#numbers}

%(stat)s
- **1,200원** 한 달 비용
- **790ms** 로딩 시간
:::

한 달 비용과 로딩 시간을 봅니다.

# 순서 {#steps}

%(steps)s
- **신청** 서류 제출
- **심사** 서류 확인
- **발급** 여권 수령
:::

먼저 신청하고 심사를 거쳐 발급됩니다.

# 그림 {#svg}

%(svg)s

```svg
<svg viewBox="0 0 400 200">
  <g id="box"><rect x="20" y="60" width="120" height="80" stroke="var(--s2v-text)" fill="none"/></g>
  <g id="cloud"><circle cx="320" cy="100" r="50" stroke="var(--s2v-text)" fill="var(--s2v-muted)"/></g>
</svg>
```

:::

요청은 서버에서 클라우드로 갑니다.

# 흐름 {#flow}

%(diagram)s

```mermaid
flowchart LR
  A[요청] --> B[응답]
```

:::

요청 다음에 응답이 옵니다.

# 목록 {#list}

<!-- studio:note -->
%(bullets)s
- 와로 읽음
- 하로 읽음
:::

%(note)s
"""
BASE = {"stat": ":::stat", "steps": ":::steps", "svg": ":::svg", "diagram": ":::diagram", "bullets": ":::bullets",
        "note": "조사로 쓰일 때 이 글자는 와로 읽습니다."}
MOTION = {"stat": ":::stat{count=off appear=pop}", "steps": ":::steps{reveal=cue}",
          "svg": ":::svg{reveal=cue pace=slow}", "diagram": ":::diagram{appear=draw}"}


class RealS2v(StudioTestCase):
    """STUDIO_TEST_S2V (skipped without it, a failure in --full)."""

    def setUp(self):
        super().setUp()
        self.path = helpers.s2v_path(self)
        self.repo = helpers.make_repo(self.tmp, s2v=self.path)
        self.p = os.path.join(self.repo, "script.ko.md")

    def write(self, text):
        with open(self.p, "w", encoding="utf-8") as f:
            f.write(text)

    def inspect(self, text):
        self.write(text)
        r = helpers.run_s2v(self, ["inspect", self.p, "--json"], cwd=self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def lint(self, text, mode="lint"):
        self.write(text)

        def runner(argv, env):
            r = helpers.run_s2v(self, argv[2:], cwd=self.repo)
            return r.returncode, r.stderr
        return s2vlint.run(self.path, self.p, mode, runner=runner, lang="ko")

    def moved(self):
        v = dict(BASE, **MOTION)
        text = PLAIN % v
        return (text.replace("거쳐 발급됩니다", "거쳐 :cue[발급]{highlight=2}됩니다")
                .replace("먼저 신청하고 심사를", "먼저 신청하고 :cue[심사]{highlight=1}를")
                .replace("요청은 서버에서 클라우드로", "요청은 :cue[서버]{part=box}에서 :cue[클라우드]{part=cloud}로")
                .replace("한 달 비용과 로딩", ":cue[한 달 비용]{highlight=0}과 로딩"))

    def test_motion_is_presentation_only(self):
        plain, moved = PLAIN % BASE, self.moved()
        a, b = self.inspect(plain), self.inspect(moved)
        self.assertEqual(a["hashes"]["content"], b["hashes"]["content"])
        self.assertEqual(a["hashes"]["voice"], b["hashes"]["voice"])
        self.assertNotEqual(a["hashes"]["presentation_by_output"], b["hashes"]["presentation_by_output"])
        for text in (plain, moved):
            r = self.lint(text)
            self.assertTrue(r.passed, r.problems())
        # motion beside the marked card leaves the notes ① binds as they were
        self.assertEqual(notes.blocks(plain), notes.blocks(moved))
        # on the marked card it does not (s2v's hashes still agree: only Studio's notes tell)
        touched = plain.replace("<!-- studio:note -->\n:::bullets", "<!-- studio:note -->\n:::bullets{reveal=cue}")
        touched = touched.replace(BASE["note"], "조사로 쓰일 때 이 글자는 :cue[와로]{highlight=0} 읽습니다.")
        c = self.inspect(touched)
        self.assertEqual(a["hashes"]["content"], c["hashes"]["content"])
        self.assertNotEqual(notes.blocks(plain), notes.blocks(touched))
        self.assertTrue(notes.touched(touched))

    def test_new_warning_codes_come_from_s2v(self):
        plain = PLAIN % BASE
        cases = {
            "reveal-no-cue": plain.replace(":::steps\n", ":::steps{reveal=cue}\n"),
            "reveal-unreached": plain.replace(":::steps\n", ":::steps{reveal=cue}\n").replace(
                "심사를 거쳐", ":cue[심사]{highlight=1}를 거쳐"),
            "svg-part": plain.replace("요청은 서버에서", "요청은 :cue[서버]{part=nothing}에서"),
            "svg-color": plain.replace('stroke="var(--s2v-text)" fill="none"', ""),
            "chart-pie-total": plain.replace(
                "# 목록 {#list}", ":::chart{type=pie unit=%}\n| 경로 | 비율 |\n| --- | --- |\n| 검색 | 60 |\n| 소셜 | 30 |\n:::\n\n"
                "# 목록 {#list}"),
        }
        for code, text in cases.items():
            r = self.lint(text)
            self.assertIn(code, [d["code"] for d in r.diagnostics], (code, r.stderr_tail))
            self.assertFalse(r.passed, code)
            self.assertIn(code, r.problems()[0])

    def test_doc_s2v_syntax_fits(self):
        ref = os.path.join(self.path, doc.S2V_SYNTAX_REL)
        with open(ref, encoding="utf-8") as f:
            n = len(f.read())
        self.assertLessEqual(n, doc.MAX_CHARS - 1000, "s2v's reference is %d characters: raise doc.MAX_CHARS "
                                                      "(below what a Bash result shows) or shorten it" % n)
        repo = os.path.join(self.tmp, "site")
        os.makedirs(os.path.join(repo, ".git"))
        machine.write(repo, self.path)
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(doc.main(["s2v-syntax"], script=test_pilot1b.SETUP, out=out, err=err, cwd=repo), 0,
                         err.getvalue())
        self.assertIn(":::svg", out.getvalue())


# ---------------------------------------------------------------- versions

class Versions(unittest.TestCase):
    def test_min_version_and_doc_limit(self):
        self.assertEqual(initcmd.min_version(), "0.17.0")
        self.assertEqual(doc.MAX_CHARS, 29000)

    def test_init_refuses_an_older_s2v(self):
        old = {"id": "0.16.0+x", "version": "0.16.0", "stale_build": False}
        with self.assertRaises(initcmd.SetupError) as e:
            initcmd._check_s2v("/s2v", lambda p: old)
        self.assertIn("older than 0.17.0", str(e.exception))
        ok = dict(old, id="0.17.0+x", version="0.17.0")
        self.assertEqual(initcmd._check_s2v("/s2v", lambda p: ok), ok)


if __name__ == "__main__":
    unittest.main()
