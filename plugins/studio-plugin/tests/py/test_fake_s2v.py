"""The fake s2v CLI (m1-plan §4.3, D-M1-8): s2v's contract as Studio reads it — stdout JSON only, people's lines on
stderr, exit codes, file names, the keys of its JSON (plus one Studio must ignore), determinism. Node only, no servers.
The comparison with real s2v (the inspect table, key sets) is M1j's (§12.3)."""

import json
import os
import shutil
import subprocess
import unittest

import helpers
from helpers import StudioTestCase
from stdo.state import collect

FAKE_ROOT = os.path.join(helpers.HERE, "drivers", "fake_s2v_cli")
MAIN = os.path.join(FAKE_ROOT, "packages", "cli", "dist", "main.js")
SENTENCE_KEYS = {"id", "text", "cast", "recorded", "lockKey", "pickKey", "acting", "pick", "error", "lock"}
LOCK_KEYS = {"attempt", "wavSha256", "checks", "asr", "cer", "heard"}
SCRIPT = """---
title: 공항 단어
lang: ko
cast:
  narrator: { voice: "qwen:Sohee", style: "차분하게" }
outputs:
  youtube: { aspect: "16:9" }
  shorts: { aspect: "9:16" }
---

# 시작 {#intro}

narrator: 안녕하세요. 오늘은 공항 단어를 배워요.

:::quote
空港
:::

# 끝 {#end}

narrator: 고마워요!

::title[끝]
"""


class FakeCase(StudioTestCase):
    def setUp(self):
        if not shutil.which("node"):
            if helpers.full_mode():
                raise AssertionError("--full needs node for the fake s2v CLI")
            raise unittest.SkipTest("needs node (the fake s2v CLI)")
        super().setUp()
        self.repo = helpers.make_repo(self.tmp)
        self.vdir = os.path.join(self.repo, "studio", "videos", "v1")
        os.makedirs(self.vdir)
        self.script = self.write_script(SCRIPT)
        self.out = os.path.join(self.repo, "studio", "out", "v1", "ko")
        self.scen = os.path.join(self.tmp, "scenario.json")
        self.scenario({})

    def write_script(self, text, vdir=None):
        p = os.path.join(vdir or self.vdir, "script.ko.md")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        return p

    def scenario(self, data):
        with open(self.scen, "w") as f:
            json.dump(data, f)

    def s2v(self, *args, env=None):
        e = dict(os.environ, STUDIO_TEST_FAKE_S2V_SCENARIO=self.scen)
        e.update(env or {})
        return subprocess.run(["node", MAIN] + list(args), capture_output=True, text=True, env=e, cwd=self.repo)

    def json_of(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def calls(self):
        with open(os.path.join(self.tmp, "calls.log")) as f:
            return [json.loads(l) for l in f]


class Basics(FakeCase):
    def test_version_and_unknown_keys(self):
        v = self.json_of(self.s2v("--version", "--json"))
        self.assertTrue({"version", "code", "id", "commit", "dirty", "stale_build", "stale_packages"} <= set(v))
        self.assertEqual(v["id"], "%s+%s" % (v["version"], v["code"]))
        self.assertIn("fake_unknown", v)
        self.scenario({"version": {"stale_build": True, "commit": None, "dirty": None}})
        v = self.json_of(self.s2v("--version", "--json"))
        self.assertEqual((v["stale_build"], v["commit"]), (True, None))
        self.assertEqual(self.s2v("--version", "--bogus").returncode, 2)

    def test_usage_errors_print_no_json(self):
        for args in (["render", self.script, "--bogus"], ["render", self.script, "--output", "tiktok", "--frozen-audio",
                                                           "--out-dir", self.out],
                     ["lint", self.script, "--json"], ["nothing"], ["inspect", self.script]):
            r = self.s2v(*args)
            self.assertEqual(r.returncode, 2, args)
            self.assertEqual(r.stdout, "", args)
            self.assertIn("usage", r.stderr)

    def test_calls_log(self):
        self.s2v("lint", self.script, env={"S2V_HEAVY_LOCK_TOKEN": "t", "S2V_NO_OPEN": "1"})
        c = self.calls()[-1]
        self.assertEqual((c["argv"], c["heavy_token"], c["no_open"]), (["lint", self.script], True, "1"))

    def test_services_status(self):
        st = self.json_of(self.s2v("services", "status", "--json"))
        self.assertEqual((st["version"], st["state_dir"], st["busy"]["tts"]), (1, os.environ["S2V_STATE_DIR"], None))
        self.scenario({"services": {"busy_tts": "lock"}})
        self.assertEqual(self.json_of(self.s2v("services", "status", "--json"))["busy"]["tts"], {"reason": "lock"})

    def test_doctor_lint_check(self):
        self.assertEqual(self.s2v("doctor").returncode, 0)
        self.scenario({"doctor": {"fail": True}})
        self.assertEqual(self.s2v("doctor").returncode, 1)
        self.scenario({})
        r = self.s2v("lint", self.script)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        bad = self.write_script(SCRIPT.replace("narrator: 고마워요!", "guest: 고마워요!\n\n::image{src=\"missing.png\"}"))
        r = self.s2v("lint", bad)
        self.assertEqual(r.returncode, 1)
        self.assertIn("error [cast]", r.stderr)
        self.assertIn("error [asset-missing]", r.stderr)
        self.write_script(SCRIPT)
        self.scenario({"check": {"overflow": True}})
        r = self.s2v("check", self.script)
        self.assertEqual(r.returncode, 1)
        self.assertIn("error [subtitle-overflow]", r.stderr)

    def test_title_label_is_not_narration(self):
        """pilot-1 P1: `::title[끝]` is a visual block with its label (s2v parse.ts), not a sentence."""
        sents = self.json_of(self.s2v("sentences", self.script, "--json"))
        self.assertEqual([s["text"] for s in sents], ["안녕하세요.", "오늘은 공항 단어를 배워요.", "고마워요!"])
        self.assertEqual([s["id"] for s in sents], ["intro:0:0", "intro:0:1", "end:0:0"])

    def test_no_visual(self):
        """s2v 0.13.0 lint-visual.ts: a scene with narration whose first visual (not ::thumbnail) is missing or a
        ::title without a label warns per output, with real s2v's message; character art for every speaker exempts."""
        msg = ('%s:%d warning [no-visual] output "%s" scene end: no visual — the frame shows only the background; '
               "add ::title[…], a text card (:::bullets/:::quote/…) or an image")
        line = SCRIPT.split("\n").index("# 끝 {#end}") + 1
        for n in ("a.png", "t.png"):
            with open(os.path.join(self.vdir, n), "wb") as f:
                f.write(b"\x89PNG")
        for bare in (SCRIPT.replace("\n\n::title[끝]\n", "\n"), SCRIPT.replace("::title[끝]", "::title"),
                     SCRIPT.replace("::title[끝]", "::thumbnail{src=\"t.png\"}\n\n::title")):
            self.write_script(bare)
            r = self.s2v("lint", self.script)
            self.assertEqual(r.returncode, 0, r.stderr)  # a warning: the exit code does not change
            for o in ("youtube", "shorts"):
                self.assertIn(msg % (self.script, line, o), r.stderr)
            self.assertNotIn("scene intro", r.stderr)
        for shown in ("::title[끝]", ":::bullets\n- 끝\n:::", "::image{src=\"a.png\"}", "::shot{x}\n\n::title[끝]"):
            self.write_script(SCRIPT.replace("::title[끝]", shown))
            self.assertNotIn("[no-visual]", self.s2v("lint", self.script).stderr, shown)
        # the first visual decides: a label-less title before an image still shows nothing at the scene's start
        self.write_script(SCRIPT.replace("::title[끝]", "::title\n\n::image{src=\"a.png\"}"))
        self.assertIn("[no-visual]", self.s2v("lint", self.script).stderr)
        # every speaker with character art (an inline cast map): the presenter is the picture
        art = SCRIPT.replace('style: "차분하게" }', 'style: "차분하게", character: "art/x" }')
        self.write_script(art.replace("\n\n::title[끝]\n", "\n"))
        self.assertNotIn("[no-visual]", self.s2v("lint", self.script).stderr)
        # a speaker without art (an unknown cast is an error too) takes the exemption away
        self.write_script(art.replace("\n\n::title[끝]\n", "\n").replace("narrator: 고마워요!", "guest: 고마워요!"))
        self.assertIn("[no-visual]", self.s2v("lint", self.script).stderr)

    def test_no_visual_per_output(self):
        """Each output lints its own scenes (`scenes: [...]`, s2v stage.ts) with its own character mode."""
        bare = SCRIPT.replace("\n\n::title[끝]\n", "\n").replace('shorts: { aspect: "9:16" }',
                                                                     'shorts: { aspect: "9:16", scenes: [intro] }')
        self.write_script(bare)
        r = self.s2v("lint", self.script)
        self.assertIn('output "youtube" scene end: no visual', r.stderr)
        self.assertNotIn('output "shorts"', r.stderr)
        self.assertEqual([o["scenes"] for o in self.json_of(self.s2v("inspect", self.script, "--json"))["outputs"]],
                         [["intro", "end"], ["intro"]])
        # the guest without art speaks only in `end`: shorts (intro only) is in character mode, youtube is not
        art = bare.replace('style: "차분하게" }', 'style: "차분하게", character: "art/x" }\n  guest: { voice: "qwen:Ryan" }')
        self.write_script(art.replace("narrator: 고마워요!", "guest: 고마워요!").replace(
            "narrator: 안녕하세요. 오늘은 공항 단어를 배워요.\n\n:::quote\n空港\n:::",
            "narrator: 안녕하세요. 오늘은 공항 단어를 배워요."))
        r = self.s2v("lint", self.script)
        self.assertIn('output "youtube" scene intro: no visual', r.stderr)
        self.assertNotIn('output "shorts"', r.stderr)

    def test_only_visual_leaves(self):
        """s2v parse.ts: title · image · video · thumbnail are leaf visuals; another leaf needs a container."""
        self.write_script(SCRIPT.replace("::title[끝]", "::bullets[끝]"))
        r = self.s2v("lint", self.script)
        self.assertEqual(r.returncode, 1)
        self.assertIn('error [container-required] "bullets" needs a container (:::bullets ... :::)', r.stderr)
        self.assertIn("[no-visual]", r.stderr)  # dropped: the scene shows nothing


class Inspect(FakeCase):
    def inspect(self, path=None):
        return self.json_of(self.s2v("inspect", path or self.script, "--json"))

    def test_shape_and_studio_reads_it(self):
        d = self.inspect()
        self.assertTrue({"s2v_version", "stale_build", "hash_version", "script", "lang", "hashes", "reasons", "engine",
                         "outputs", "scenes", "screen_text", "voices", "characters", "faces", "files",
                         "fake_unknown"} <= set(d))
        self.assertIsNone(d["hashes"]["audio"])  # nothing synthesized: null with its reason
        self.assertIn("not synthesized", d["reasons"]["audio"][0])
        self.assertEqual(set(d["hashes"]["presentation_by_output"]), {"youtube", "shorts"})
        self.assertEqual(set(d["hashes"]["engine"]), {"tts", "templates", "defaults_voice", "composer", "renderer",
                                                      "ffmpeg", "defaults_presentation"})
        self.assertEqual(self.inspect(), d)  # deterministic
        # Studio's own reader takes it (the unknown key is ignored)
        self.assertEqual(collect.run_inspect(FAKE_ROOT, self.script)["hashes"], d["hashes"])
        self.assertEqual(self.s2v("inspect", self.script, "--json", "--hash-version", "2").returncode, 2)

    def test_hashes_follow_the_table(self):
        base = self.inspect()["hashes"]

        def changed(text):
            self.write_script(text)
            h = self.inspect()["hashes"]
            self.write_script(SCRIPT)
            out = set()
            for k in ("content", "voice"):
                if h[k] != base[k]:
                    out.add(k)
            for o, v in h["presentation_by_output"].items():
                if v != base["presentation_by_output"][o]:
                    out.add("presentation")
            return out
        # the measured table (M1j §12.3: tests/tools/fake_table.py on real s2v)
        self.assertEqual(changed(SCRIPT.replace("오늘은 공항", "오늘도 공항")), {"content", "voice"})
        self.assertEqual(changed(SCRIPT.replace("차분하게", "밝게")), {"voice"})
        self.assertEqual(changed(SCRIPT.replace("---\n\n#", "pronounce:\n  空港: 쿠우코오\n---\n\n#", 1)), {"voice"})
        self.assertEqual(changed(SCRIPT.replace('youtube: { aspect: "16:9" }',
                                                'youtube: { aspect: "16:9", maxDuration: 300 }')), set())
        self.write_script(SCRIPT.replace("---\n\n#", "unknownKey: 1\n---\n\n#", 1))  # real inspect refuses it
        r = self.s2v("inspect", self.script, "--json")
        self.assertEqual(r.returncode, 1)
        self.assertIn('frontmatter key "unknownKey" is not part of the script format', r.stderr)
        # real inspect refuses a markdown image on its own line too (M1j: scripts use ::image{src=…})
        self.write_script(SCRIPT.replace("---\n\n#", "---\n\n![a](a.png)\n\n#", 1))
        r = self.s2v("inspect", self.script, "--json")
        self.assertEqual(r.returncode, 1)
        self.assertIn("an image on its own line is not shown", r.stderr)
        self.write_script(SCRIPT)
        self.assertEqual(changed(SCRIPT.replace("---\n\n#", "theme: dark\n---\n\n#", 1)), {"presentation"})
        # 0.0.22: a visual block is content (board cannot add one); its label is content and on-screen text
        self.assertEqual(changed(SCRIPT.replace("::title[끝]\n", "::title[끝]\n\n::title[고마워요]\n")),
                         {"content", "presentation"})
        self.assertEqual(changed(SCRIPT.replace("::title[끝]", "::title[마침]")), {"content"})
        self.assertIn({"scene": "end", "block": 1, "directive": "title", "attr": "label", "text": "끝"},
                      self.inspect()["screen_text"])

    def test_videos_differ_and_same_text_matches(self):
        other = os.path.join(self.repo, "studio", "videos", "v2")
        p2 = self.write_script(SCRIPT.replace("안녕하세요", "반가워요"), vdir=other)
        self.assertNotEqual(self.inspect()["hashes"]["content"], self.inspect(p2)["hashes"]["content"])
        p3 = self.write_script(SCRIPT, vdir=os.path.join(self.repo, "studio", "videos", "v3"))
        self.assertEqual(self.inspect()["hashes"]["content"], self.inspect(p3)["hashes"]["content"])

    def test_file_kinds(self):
        """Y6: the fake lists s2v's kinds of files (inspect.ts), within the kinds Studio's check inputs know."""
        from stdo.state import stagechecks
        for n, body in (("a.png", b"\x89PNG"), ("t.png", b"\x89PNG"), ("v.mp4", b"mp4"), ("logo.png", b"\x89PNG"),
                        ("m.mp3", b"mp3"), ("f.ttf", b"ttf")):
            with open(os.path.join(self.vdir, n), "wb") as f:
                f.write(body)
        text = SCRIPT.replace("---\n\n#", 'logo: { src: "logo.png" }\nbgm: { src: "m.mp3" }\n'
                              'subtitleStyle: { font: "f.ttf" }\n---\n\n#', 1)
        text = text.replace(":::quote", '::image{src="a.png"}\n\n::video{src="v.mp4"}\n\n::thumbnail{src="t.png"}\n\n:::quote')
        self.write_script(text)
        kinds = {f["path"]: f["kind"] for f in self.inspect()["files"]}
        self.assertEqual(kinds, {"a.png": "image", "t.png": "thumbnail", "v.mp4": "video", "logo.png": "logo",
                                 "m.mp3": "bgm", "f.ttf": "font"})
        self.assertTrue(set(kinds.values()) <= set(stagechecks.S2V_FILE_KINDS))

    def test_missing_image_presentation_null(self):
        self.write_script(SCRIPT.replace(":::quote", "::image{src=\"a.png\"}\n\n:::quote"))
        d = self.inspect()
        self.assertIsNone(d["hashes"]["presentation_by_output"]["youtube"])
        self.assertIn("missing file(s): a.png", d["reasons"]["presentation.youtube"][0])
        self.assertEqual(self.s2v("lint", self.script).returncode, 1)  # lint says it is an error
        with open(os.path.join(self.vdir, "a.png"), "wb") as f:
            f.write(b"\x89PNG")
        d = self.inspect()
        self.assertEqual([(f["path"], f["kind"]) for f in d["files"]], [("a.png", "image")])
        h1 = d["hashes"]["presentation_by_output"]["youtube"]
        self.assertIsNotNone(h1)
        with open(os.path.join(self.vdir, "a.png"), "wb") as f:
            f.write(b"\x89PNG2")
        self.assertNotEqual(self.inspect()["hashes"]["presentation_by_output"]["youtube"], h1)


class Audio(FakeCase):
    def sentences(self):
        r = self.s2v("sentences", self.script, "--json")
        return r.returncode, json.loads(r.stdout)

    def test_tts_sentences_and_base_voice(self):
        r = self.s2v("tts", self.script)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertIn("synthesized 3, reused 0", r.stderr)
        base = os.path.join(self.repo, "studio", "voices", "_qwen", "Sohee")
        self.assertEqual(sorted(os.path.splitext(n)[1] for n in os.listdir(base)), [".json", ".wav"])
        self.assertFalse(os.path.exists(os.path.join(self.repo, "voices")))
        code, rows = self.sentences()
        self.assertEqual(code, 0)
        for row in rows:
            self.assertEqual(set(row) - {"fake_unknown"}, SENTENCE_KEYS)
            self.assertEqual(set(row["lock"]), LOCK_KEYS)
            self.assertNotIn("model", row)
        self.assertEqual([r_["id"] for r_ in rows], ["intro:0:0", "intro:0:1", "end:0:0"])
        with open(os.path.join(self.vdir, "audio", "ko", "manifest.json")) as f:
            self.assertTrue(json.load(f)["entries"])
        self.assertIsNotNone(json.loads(self.s2v("inspect", self.script, "--json").stdout)["hashes"]["audio"])
        r = self.s2v("tts", self.script)
        self.assertIn("synthesized 0, reused 3", r.stderr)

    def test_without_voices_folder_s2v_makes_one_at_the_root(self):
        shutil.rmtree(os.path.join(self.repo, "studio", "voices"))
        self.assertEqual(self.s2v("tts", self.script).returncode, 0)
        self.assertTrue(os.path.isdir(os.path.join(self.repo, "voices", "_qwen", "Sohee")))  # why begin makes one (S7)

    def test_scenarios(self):
        self.scenario({"sentences": {"intro:0:0": {"cer": [0.4, 0.02]}, "intro:0:1": {"asr": [False]},
                                     "end:0:0": {"heard": ["고마워요 3번!"]}}})
        self.s2v("tts", self.script)
        _, rows = self.sentences()
        by = {r["id"]: r["lock"] for r in rows}
        self.assertEqual(by["intro:0:0"]["cer"], 0.4)
        self.assertEqual((by["intro:0:1"]["asr"], by["intro:0:1"]["cer"], by["intro:0:1"]["heard"]), (False, None, ""))
        self.assertEqual(by["end:0:0"]["heard"], "고마워요 3번!")
        r = self.s2v("tts", self.script, "--retry", "intro:0:0")
        self.assertIn("synthesized 1, reused 2", r.stderr)
        _, rows = self.sentences()
        self.assertEqual(({r["id"]: r["lock"] for r in rows})["intro:0:0"]["attempt"], 2)
        self.assertEqual(({r["id"]: r["lock"] for r in rows})["intro:0:0"]["cer"], 0.02)

    def test_busy_and_signal(self):
        self.scenario({"tts": {"busy": "lock"}})
        r = self.s2v("tts", self.script)
        self.assertEqual((r.returncode, r.stdout), (73, ""))
        lines = r.stderr.strip().splitlines()
        i = [n for n, l in enumerate(lines) if l.startswith("busy (lock): ")]
        self.assertTrue(i and 0 < i[0] < len(lines) - 1, lines)  # between other lines
        self.assertFalse(os.path.exists(os.path.join(self.vdir, "audio")))
        self.scenario({"tts": {"signal": 15, "signal_after": 1}})
        self.assertEqual(self.s2v("tts", self.script).returncode, 143)
        self.scenario({})
        self.assertIn("synthesized 2, reused 1", self.s2v("tts", self.script).stderr)

    def test_sentences_json_even_with_lint_errors(self):
        self.write_script(SCRIPT.replace("narrator: 고마워요!", "guest: 고마워요!"))
        r = self.s2v("sentences", self.script, "--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(len(json.loads(r.stdout)), 3)
        self.assertIn("error [cast]", r.stderr)

    def test_recorded_line(self):
        self.write_script(SCRIPT.replace("narrator: 고마워요!", 'narrator: :audio{src="rec/a.wav"}고마워요!'))
        self.s2v("tts", self.script)
        _, rows = self.sentences()
        self.assertEqual([(r["id"], r["recorded"], r["lock"]) for r in rows if r["recorded"]],
                         [("end:0:0", True, None)])


class Pictures(FakeCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.s2v("tts", self.script).returncode, 0)

    def render(self, *extra, output="youtube"):
        return self.s2v("render", self.script, "--output", output, "--frozen-audio", "--out-dir", self.out, *extra)

    def test_render_names_and_lines(self):
        r = self.render()
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertTrue(any(l.startswith("ok: ") for l in r.stderr.splitlines()))
        self.assertTrue(any(l.startswith("→ ") and l.endswith(".mp4 (0.1s)") for l in r.stderr.splitlines()))
        self.assertEqual(sorted(os.listdir(self.out)), sorted("youtube.ko.%s" % e for e in (
            "mp4", "srt", "vtt", "description.md", "chapters.txt", "thumbnail.png")))
        self.assertEqual(self.render("--watermark", "proxy").returncode, 0)
        self.assertIn("youtube.ko.proxy.mp4", os.listdir(self.out))
        self.assertEqual(self.render("--watermark", "other").returncode, 2)
        # a portrait output makes no thumbnail and no chapters: last run's are removed
        for n in ("shorts.ko.thumbnail.png", "shorts.ko.chapters.txt"):
            with open(os.path.join(self.out, n), "w") as f:
                f.write("old")
        self.assertEqual(self.render(output="shorts").returncode, 0)
        self.assertNotIn("shorts.ko.thumbnail.png", os.listdir(self.out))
        self.assertNotIn("shorts.ko.chapters.txt", os.listdir(self.out))

    def test_render_failures(self):
        self.scenario({"render": {"check_failed": True}})
        r = self.render()
        self.assertEqual(r.returncode, 1)
        self.assertTrue(any(l.startswith("CHECK FAILED: ") for l in r.stderr.splitlines()))
        self.assertIn("youtube.ko.mp4", os.listdir(self.out))  # written, then 1
        self.scenario({"render": {"exit_after_write": 1, "tmp_leftover": True}})
        r = self.render()
        self.assertEqual(r.returncode, 1)
        self.assertTrue([n for n in os.listdir(self.out) if ".tmp." in n])
        self.scenario({})
        self.assertEqual(self.s2v("render", self.script, "--output", "youtube", "--out-dir", self.out).returncode, 1)

    def test_frozen_needs_the_lock(self):
        shutil.rmtree(os.path.join(self.vdir, "audio"))
        r = self.render()
        self.assertEqual(r.returncode, 1)
        self.assertIn("not in the audio lock", r.stderr)

    def snapshot(self):
        return self.s2v("snapshot", self.script, "--output", "youtube", "--frozen-audio", "--frames", "--out-dir",
                        self.out)

    def test_snapshot(self):
        r = self.snapshot()
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        idx = os.path.join(self.out, "youtube.ko.frames", "index.json")
        with open(idx) as f:
            data = json.load(f)
        self.assertTrue({"output", "lang", "draft", "fps", "s2v_version", "script_sha256", "scale", "scenes"}
                        <= set(data))
        self.assertEqual([s["id"] for s in data["scenes"]], ["intro", "end"])
        ino = os.stat(idx).st_ino
        with open(os.path.join(self.out, "youtube.ko.frames", "stale.png"), "w") as f:
            f.write("old")
        self.assertEqual(self.snapshot().returncode, 0)
        self.assertNotIn("stale.png", os.listdir(os.path.join(self.out, "youtube.ko.frames")))  # last run's go first
        self.assertNotEqual(os.stat(idx).st_ino, ino)
        self.scenario({"snapshot": {"interrupt": True}})
        self.assertEqual(self.snapshot().returncode, 130)
        self.assertIn("youtube.ko.frames.tmp", os.listdir(self.out))
        self.assertNotIn("youtube.ko.frames", os.listdir(self.out))
        self.assertNotIn("youtube.ko.snapshot.png", os.listdir(self.out))


# ---------------------------------------------------------------- AI video clips (s2v 0.18, Studio 0.2.9)

# the keys of real s2v 0.18's inspect `clips` entries (cli inspect.ts InspectClip) and `clip status --json` (clip-status.ts)
CLIP_KEYS = {"clip_id", "scene", "line", "outputs", "key", "prompt", "prompt_sha256", "from", "from_sha256", "fallback",
             "seconds", "aspect", "seed", "takes", "state", "clip_sha256", "round", "pick", "closed", "candidates",
             "failed", "closed_candidates", "file_missing"}
STATUS_KEYS = {"ready", "platform_ok", "ram_gb", "ram_ok", "lock", "model_set_up", "busy"}
LOCK_KEYS_GEN = {"present", "model", "model_revision", "license", "license_url", "license_sha256", "runner_revision"}
GEN_LINE = '::video{gen="Early morning  street after rain, slow dolly" seconds=3 fallback=street.png}'
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


class Clips(FakeCase):
    def setUp(self):
        super().setUp()
        with open(os.path.join(self.vdir, "street.png"), "wb") as f:
            f.write(PNG)
        self.write_script(SCRIPT.replace(":::quote", GEN_LINE + "\n\n:::quote"))

    def clips(self):
        return self.json_of(self.s2v("inspect", self.script, "--json"))["clips"]

    def key(self):
        return self.clips()[0]["key"]

    def clip(self, *args):
        return self.s2v("clip", *args)

    def test_inspect_entry(self):
        c = self.clips()
        self.assertEqual(len(c), 1)
        self.assertEqual(set(c[0]), CLIP_KEYS)
        x = c[0]
        self.assertEqual((x["clip_id"], x["scene"], x["outputs"], x["state"], x["round"], x["pick"], x["closed"]),
                         ("intro.1", "intro", ["youtube", "shorts"], "fallback", 0, None, None))
        self.assertRegex(x["key"], r"^[0-9a-f]{16}$")
        self.assertEqual(x["prompt"], "Early morning street after rain, slow dolly")
        d = self.json_of(self.s2v("inspect", self.script, "--json"))
        self.assertEqual([(f["path"], f["kind"]) for f in d["files"]], [("street.png", "image")])  # the fallback shows
        self.write_script(SCRIPT)
        self.assertEqual(self.clips(), [])

    def test_build_pick_redo_cancel_unpick(self):
        k = self.key()
        dry = self.json_of(self.clip("build", self.script, "--dry-run", "--json", "--only", k[:8]))
        self.assertEqual([(c["key"], c["n"]) for c in dry["candidates"]], [(k, 1), (k, 2)])
        self.assertEqual(dry["minutes"], 8)
        for bad in ("0" * 8, "%s,%s" % (k[:8], k)):
            self.assertEqual(self.clip("build", self.script, "--dry-run", "--json", "--only", bad).returncode, 2)
        r = self.clip("build", self.script, "--only", k, "--no-open", "--no-commands")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("review: ", r.stderr)
        x = self.clips()[0]
        self.assertEqual([c["name"] for c in x["candidates"]], ["r0-1", "r0-2"])
        self.assertEqual(self.clip("pick", self.script, "intro.1", "r0-2", "--key", "0" * 8).returncode, 1)
        self.assertEqual(self.clip("pick", self.script, "intro.1", "r0-2", "--key", k[:8]).returncode, 0)
        picked = os.path.join(self.vdir, "clips", k + ".mp4")
        ino = os.stat(picked).st_ino
        self.assertEqual(self.clip("pick", self.script, "intro.1", "r0-2", "--key", k[:8]).returncode, 0)
        self.assertEqual(os.stat(picked).st_ino, ino)  # the same clip again: nothing replaced
        x = self.clips()[0]
        self.assertEqual((x["state"], x["pick"], x["clip_sha256"]), ("picked", "r0-2", x["candidates"][1]["sha256"]))
        self.assertEqual(self.clip("redo", self.script, "intro.1", "--key", k[:8]).returncode, 0)
        x = self.clips()[0]
        self.assertEqual((x["state"], x["round"], x["candidates"]), ("picked", 1, []))  # the old pick stays
        self.assertEqual(self.clip("redo", self.script, "intro.1", "--key", k[:8], "--cancel").returncode, 0)
        x = self.clips()[0]
        self.assertEqual((x["round"], x["closed"]), (1, 1))
        self.assertEqual(self.json_of(self.clip("build", self.script, "--dry-run", "--json"))["closed"], [k])
        self.assertEqual(self.clip("unpick", self.script, "intro.1", "--key", k[:8]).returncode, 0)
        x = self.clips()[0]
        self.assertEqual((x["state"], x["pick"], x["closed"]), ("fallback", None, 1))
        self.assertFalse(os.path.exists(picked))
        self.assertEqual(self.clip("redo", self.script, "intro.1", "--key", k[:8]).returncode, 0)
        x = self.clips()[0]
        self.assertEqual((x["round"], x["closed"]), (2, None))

    def test_failures_and_exits(self):
        k = self.key()
        self.scenario({"clip": {"build": {"fail": {k[:8]: {"2": {"exit": 75, "error": "memory"}}}}}})
        self.assertEqual(self.clip("build", self.script, "--no-open").returncode, 0)
        x = self.clips()[0]
        self.assertEqual(([c["name"] for c in x["candidates"]], x["failed"]),
                         (["r0-1"], [{"name": "r0-2", "error": "memory", "exit": 75}]))
        for code in (73, 76, 1):
            self.scenario({"clip": {"build": {"exit": code}}})
            self.assertEqual(self.clip("build", self.script, "--no-open").returncode, code)

    def test_review_without_commands(self):
        self.assertEqual(self.clip("build", self.script, "--no-open").returncode, 0)
        page = os.path.join(self.vdir, "clips", ".work", "review.script.ko.md.html")
        self.assertEqual(self.clip("review", self.script, "--no-open", "--no-commands").returncode, 0)
        with open(page) as f:
            self.assertNotIn("clip pick", f.read())
        self.assertEqual(self.clip("review", self.script, "--no-open").returncode, 0)
        with open(page) as f:
            self.assertIn("clip pick", f.read())

    def test_status(self):
        st = self.json_of(self.clip("status", "--json"))
        self.assertEqual(set(st) - {"fake_unknown"}, STATUS_KEYS)
        self.assertEqual(set(st["lock"]), LOCK_KEYS_GEN)
        self.assertEqual(st["busy"], {"tts": None, "gen": None})
        self.scenario({"clip": {"status": {"ready": False, "lock": None}}, "services": {"busy_gen": "lock"}})
        st = self.json_of(self.clip("status", "--json"))
        self.assertEqual((st["ready"], st["lock"], st["busy"]["gen"]), (False, None, {"reason": "lock"}))

    def test_presentation_follows_the_pick_and_lint(self):
        k = self.key()
        h0 = self.json_of(self.s2v("inspect", self.script, "--json"))["hashes"]
        r = self.s2v("lint", self.script)
        self.assertIn("warning [clip-missing]", r.stderr)
        self.clip("build", self.script, "--no-open")
        self.assertIn("warning [clip-unpicked]", self.s2v("lint", self.script).stderr)
        self.clip("pick", self.script, "intro.1", "r0-1", "--key", k[:8])
        h1 = self.json_of(self.s2v("inspect", self.script, "--json"))["hashes"]
        self.assertEqual(h0["content"], h1["content"])
        self.assertNotEqual(h0["presentation_by_output"]["youtube"], h1["presentation_by_output"]["youtube"])
        os.remove(os.path.join(self.vdir, "clips", k + ".mp4"))
        self.assertIn("warning [clip-file-missing]", self.s2v("lint", self.script).stderr)
        # a new prompt: a new key; the old pick of this clip id with the same prompt sha is stale only for that prompt
        with open(os.path.join(self.vdir, "clips", "clips.json")) as f:
            data = json.load(f)
        data["future_key"] = {"kept": True}
        data["clips"][k]["note"] = "kept"
        with open(os.path.join(self.vdir, "clips", "clips.json"), "w") as f:
            json.dump(data, f)
        self.clip("redo", self.script, "intro.1", "--key", k[:8])
        with open(os.path.join(self.vdir, "clips", "clips.json")) as f:
            data = json.load(f)
        self.assertEqual((data["future_key"], data["clips"][k]["note"]), ({"kept": True}, "kept"))

    def test_cue_after_a_video_is_information(self):
        self.write_script(SCRIPT.replace(":::quote", GEN_LINE + "\n\nnarrator: 다시 :cue[봐요]{show=2}.\n\n:::quote"))
        r = self.s2v("lint", self.script)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("info [video-cue-ignored]", r.stderr)

    def test_real_keys(self):
        """--full: the fake's clips entry and clip status keys are real s2v 0.18's."""
        path = helpers.s2v_path(self)
        r = helpers.run_s2v(self, ["inspect", self.script, "--json"], cwd=self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        real = json.loads(r.stdout)["clips"]
        self.assertEqual(set(real[0]), CLIP_KEYS)
        self.assertEqual((real[0]["clip_id"], real[0]["state"], real[0]["outputs"]),
                         ("intro.1", "fallback", ["youtube", "shorts"]))
        r = helpers.run_s2v(self, ["clip", "status", "--json"], cwd=path)
        self.assertEqual(r.returncode, 0, r.stderr)
        st = json.loads(r.stdout)
        self.assertEqual(set(st), STATUS_KEYS)
        self.assertEqual(set(st["busy"]), {"tts", "gen"})
        if st["lock"] is not None:
            self.assertEqual(set(st["lock"]), LOCK_KEYS_GEN)
