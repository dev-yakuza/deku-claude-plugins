"""Studio 0.2.9 (s2v 0.18's AI video clips, shipped dark): `::video{gen}` is still refused (no consent command —
`clips.CONSENT_COMMAND` is off), and the foundations work with the constant switched on in these tests: the
consent's state, each pick key's state (`clips.key_state`), the board's clip rule and its inputs, proxy picks in ③'s
tuple and the commit's light check, `hold --kind gen`, s2v's `video-cue-ignored` at board and `config set
video_generation` (off only)."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import helpers
import state_fixtures as F
from helpers import StudioTestCase
from stdo import clips, s2vlint
from stdo.claims import check as ccheck
from stdo.commit import approvals, summary
from stdo.guard.repos import RepoInfo
from stdo.state import clipcmd, collect, evidence, stagechecks, store, tuples
from test_guard_judge import JudgeCase
from test_m1b import FlowCase as HoldCase
from test_m1e import FAKE_ROOT, FlowCase, S2, SCRIPT
from test_m1g import IMG, BoardCase, stamp

MAIN = os.path.join(FAKE_ROOT, "packages", "cli", "dist", "main.js")
# the fake s2v's lock (drivers/fake_s2v_cli/videogen.lock.json, as clips.lock_from_file and `clip status --json` give it)
FAKE_LOCK = {"present": True, "model": "fake/ltx-model", "model_revision": "a" * 40,
             "license": "LTX-2 Community License Agreement",
             "license_url": "https://huggingface.co/fake/ltx-model/blob/%s/LICENSE" % ("a" * 40),
             "license_sha256": clips.LTX2_LICENSE_SHA256, "runner_revision": "c" * 40}
GEN = '::video{gen="Early morning city street after rain, slow dolly forward" seconds=3 fallback=%s}' % IMG
K1, K2 = "1" * 16, "2" * 16


def consent_record(lock=FAKE_LOCK, **over):
    rec = {k: lock.get(k) for k in clips.CONSENT_FIELDS}
    rec.update(by="A Person <a@example.invalid>", at="2026-12-26T00:00:00Z", runner_revision=lock.get("runner_revision"),
               preview_h12=clips.consent_h12(lock))
    rec.update(over)
    return rec


def entry(key=K1, state="fallback", rnd=0, pick=None, closed=None, sha=None, cands=(), failed=(), outputs=("youtube",),
          clip_id="exit.1"):
    return {"clip_id": clip_id, "key": key, "state": state, "round": rnd, "pick": pick, "closed": closed,
            "clip_sha256": sha, "candidates": [{"name": n, "sha256": n * 8} for n in cands],
            "failed": [{"name": n, "error": "e", "exit": x} for n, x in failed], "outputs": list(outputs),
            "from": None, "from_sha256": None, "fallback": IMG}


def on(case):
    p = mock.patch.object(clips, "CONSENT_COMMAND", True)
    p.start()
    case.addCleanup(p.stop)


# ---------------------------------------------------------------- consent

class Consent(unittest.TestCase):
    def test_the_switch(self):
        """0.2.10: the constant is on; a record written by hand is judged like any (its hash matches: ok — the guard
        is what keeps an agent from writing one). Switched off, every path says OFF_WHY."""
        self.assertTrue(clips.CONSENT_COMMAND)
        cfg = {"video_generation": {"consent": consent_record()}}
        self.assertEqual(clips.consent_state(cfg, FAKE_LOCK), ("ok", None))
        self.assertEqual(clips.repo_consent("/nonexistent", "/nonexistent-s2v"), ("off", clips.NO_CONSENT))
        with mock.patch.object(clips, "CONSENT_COMMAND", False):
            self.assertEqual(clips.consent_state(cfg, FAKE_LOCK), ("off", clips.OFF_WHY))
            self.assertEqual(clips.repo_consent("/nonexistent", "/nonexistent-s2v"), ("off", clips.OFF_WHY))
            got = ccheck.video_problems(GenRules.HEAD + GEN + "\n")
            self.assertTrue(got[0].endswith(clips.OFF_WHY))

    def test_rules_with_the_constant_on(self):
        on(self)
        cfg = {"video_generation": {"consent": consent_record()}}
        self.assertEqual(clips.consent_state(cfg, FAKE_LOCK), ("ok", None))
        self.assertEqual(clips.consent_state({"video_generation": "off"}, FAKE_LOCK)[0], "off")
        self.assertEqual(clips.consent_state({}, FAKE_LOCK), ("off", clips.NO_CONSENT))
        self.assertEqual(clips.consent_state(cfg, None)[0], "stale")
        for k, v in (("license_url", "https://example.invalid/v2"), ("license_sha256", "d" * 64),
                     ("model_revision", "e" * 40), ("model", "other/model"), ("license", "Another License")):
            st, why = clips.consent_state(cfg, dict(FAKE_LOCK, **{k: v}))
            self.assertEqual(st, "stale", k)
            self.assertIn(k, why)
        self.assertEqual(clips.consent_state(cfg, dict(FAKE_LOCK, runner_revision="f" * 40)), ("ok", None))
        with mock.patch.object(clips, "CONSENT_TERMS", clips.CONSENT_TERMS + 1):  # Studio's conditions changed
            self.assertEqual(clips.consent_state(cfg, FAKE_LOCK)[0], "stale")

    def test_h12_has_no_language(self):
        self.assertEqual(clips.consent_h12(FAKE_LOCK), clips.consent_h12(dict(FAKE_LOCK, language="ja")))
        self.assertRegex(clips.consent_h12(FAKE_LOCK), r"^[0-9a-f]{12}$")


class ProtectedKey(StudioTestCase):
    def test_both_lists_and_the_template(self):
        self.assertIn("video_generation", summary.FIXED_PROTECTED)
        ri = RepoInfo.__new__(RepoInfo)
        ri.config = {}
        self.assertIn("video_generation", ri.protected_keys)
        from stdo.setup.render import template
        cfg = json.loads(template("studio/config.json.tmpl", {"LANGUAGE": "ko", "STUDIO_ROOT": "studio"}))
        self.assertEqual(cfg["video_generation"], "off")

    def test_config_set_takes_off_only(self):
        from stdo.setup import common, configcmd
        repo = helpers.make_repo(self.tmp)
        for raw in ("on", '{"consent": {}}', "true"):
            with self.assertRaises(common.SetupError) as e:
                configcmd.preview(repo, "video_generation", raw)
            self.assertIn("config set takes only off", str(e.exception))
        with self.assertRaises(common.SetupError):
            configcmd.preview(repo, "video_generation.consent", '{"by": "x"}')
        p = configcmd.preview(repo, "video_generation", "off")
        self.assertTrue(p["protected"])
        self.assertTrue(p["label"].startswith("설정 "))


# ---------------------------------------------------------------- the key states

class KeyState(unittest.TestCase):
    def rec(self, choice="pick", sha="s" * 64, by="human", **over):
        r = {"clip_ids": ["exit.1"], "round": 0, "choice": choice, "pick": "r0-1" if choice == "pick" else None,
             "clip_sha256": sha if choice == "pick" else None, "approved_by": by}
        r.update(over)
        return r

    def test_order(self):
        ks = clips.key_state
        self.assertEqual(ks([entry(cands=["r0-1"], failed=[("r0-2", 1)])], None), "need-pick")
        for x in (73, 75, 76, 130):
            self.assertEqual(ks([entry(failed=[("r0-1", x)])], None), "need-build", x)
        self.assertEqual(ks([entry(failed=[("r0-1", 73), ("r0-2", 1)])], None), "failed")
        self.assertEqual(ks([entry(failed=[("r0-1", None)])], None), "failed")
        self.assertEqual(ks([entry()], None), "need-build")
        pending = self.rec("pending", round=1)
        self.assertEqual(ks([entry(state="picked", rnd=1, pick="r0-1", sha="s" * 64)], pending), "need-build")
        self.assertEqual(ks([entry(state="picked", rnd=1, pick="r0-1", sha="s" * 64, failed=[("r1-1", 1)])], pending),
                         "failed")

    def test_recorded(self):
        ks = clips.key_state
        picked = entry(state="picked", pick="r0-1", sha="s" * 64, cands=["r0-1", "r0-2"])
        self.assertEqual(ks([picked], self.rec()), "recorded")
        self.assertEqual(ks([dict(picked, clip_sha256="t" * 64)], self.rec()), "need-pick")  # the mp4 changed
        self.assertEqual(ks([picked], None), "need-pick")  # picked in a terminal: no record
        self.assertEqual(ks([picked], self.rec(by="proxy")), "need-pick")  # the proxy's, in a person's session
        self.assertEqual(ks([picked], self.rec(by="proxy"), proxy=True), "recorded")
        self.assertEqual(ks([entry(closed=0)], self.rec("fallback")), "recorded")
        self.assertEqual(ks([entry(closed=0)], None), "need-pick")  # a round closed by hand: the person decides
        self.assertEqual(ks([picked], self.rec("fallback")), "need-pick")

    def test_board_lines(self):
        st = {"video": "v1", "clips": {}}
        ins = {"clips": [entry(), entry(key=K2, cands=["r0-1"]), entry(key="3" * 16, failed=[("r0-1", 1)]),
                         entry(key="4" * 16, outputs=("shorts",))]}
        got = clips.board_problems(st, ins, "youtube")
        self.assertEqual(len(got), 3)
        self.assertIn("build first", got[0])
        self.assertIn("pick the clip first", got[1])
        self.assertIn("redo it or keep the fallback", got[2])
        st["clips"][K2] = {"choice": "pick", "pick": "r0-1", "clip_sha256": "x", "approved_by": "proxy"}
        self.assertIn("picked by the proxy — the person picks it again", clips.board_problems(st, ins, "youtube")[1])
        self.assertEqual(clips.board_problems(st, {"clips": []}, "youtube"), [])

    def test_shared_key_is_one_record(self):
        ins = {"clips": [entry(clip_id="exit.1"), entry(clip_id="exit.2")]}
        got = clips.board_problems({"video": "v1"}, ins, "youtube")
        self.assertEqual(len(got), 1)
        self.assertIn("(exit.1, exit.2)", got[0])


# ---------------------------------------------------------------- the checks' wording

class GenRules(unittest.TestCase):
    HEAD = "---\ntitle: t\nlang: ko\n---\n\n# 하나 {#one}\n\n문장입니다.\n\n"

    def test_off_keeps_the_old_wording_with_the_reason(self):
        got = ccheck.video_problems(self.HEAD + GEN + "\n")
        self.assertEqual(len(got), 1)
        self.assertIn(ccheck.VIDEO_WHY, got[0])
        self.assertTrue(got[0].endswith(clips.NO_CONSENT))

    def test_rules_when_on(self):
        ok = ("ok", None)
        self.assertEqual(ccheck.video_problems(self.HEAD + GEN + "\n", consent=ok), [])
        for line, why in (('::video{gen="x"}', "needs fallback= or from="),
                          ('::video{gen="x" from=a.png takes=3}', "takes= is 1 or 2"),
                          ('::video{gen="x" fallback=a.png src=v.mp4}', "gen= and src= together"),
                          ("::video{src=v.mp4}", ccheck.SRC_WHY)):
            got = ccheck.video_problems(self.HEAD + line + "\n", consent=ok)
            self.assertTrue(any(why in g for g in got), (line, got))
        old = {"s2v_version": "0.17.0+abc", "files": []}
        self.assertIn("s2v 0.18.0 or later", ccheck.video_problems(self.HEAD + GEN + "\n", old, consent=ok)[0])
        diags = [{"severity": "warning", "code": c, "message": "m"} for c in
                 ("clip-file-missing", "clip-stale", "video-gen-cast", "clip-missing", "clip-unpicked")]
        got = ccheck.video_problems(self.HEAD + GEN + "\n", None, diags, stage="board", consent=ok)
        self.assertEqual([g.split(" — ")[0] for g in got],
                         ["s2v: clip-file-missing", "s2v: clip-stale", "s2v: video-gen-cast"])
        self.assertEqual(ccheck.video_problems(self.HEAD + GEN + "\n", None, diags, consent=ok), [])


class CueAfterVideo(unittest.TestCase):
    def test_fails_at_board_information_elsewhere(self):
        line = "script.ko.md:9 info [video-cue-ignored] exit.1: show= and zoom= cues after a video are not drawn"
        board = s2vlint.run("/s2v", "/none/script.ko.md", "check", runner=lambda a, e: (0, line), lang="ko")
        self.assertFalse(board.passed)
        self.assertEqual(board.problems()[0], "s2v check: video-cue-ignored")
        script = s2vlint.run("/s2v", "/none/script.ko.md", "lint", runner=lambda a, e: (0, line), lang="ko",
                             fail_cues=False)
        self.assertTrue(script.passed)
        self.assertEqual(len(script.info()), 1)
        other = "script.ko.md:9 info [clip-shared] a, b are the same clip"
        self.assertTrue(s2vlint.run("/s2v", "/none/s.md", "check", runner=lambda a, e: (0, other), lang="ko").passed)


# ---------------------------------------------------------------- inputs, tuples, the light check

class Inputs(unittest.TestCase):
    def inp(self, state, cur):
        ctx = {"repo": "/r", "vdir": "/r/studio/videos/v1", "studio_root": "studio", "script": "/r/s.md"}
        return stagechecks.Inputs(ctx, state, "ko", "youtube", cur)

    def test_nothing_without_clips(self):
        st = {"video": "v1", "credits": {}}
        for key in ("clip_records", "clips_state", "proxy_clips"):
            self.assertEqual(stagechecks.RESOLVERS[key](self.inp(st, {"clips": []})), [], key)
        self.assertIn("clip_records", stagechecks.spec("board")["inputs"])

    def test_values_when_there(self):
        rec = {"choice": "pick", "approved_by": "proxy"}
        st = {"video": "v1", "clips": {K1: rec}}
        cur = {"clips": collect.clips_state({"clips": [entry()]})}
        self.assertEqual(set(cur["clips"][0]), set(collect.CLIP_FIELDS))
        self.assertTrue(stagechecks.RESOLVERS["clip_records"](self.inp(st, cur)))
        self.assertTrue(stagechecks.RESOLVERS["clips_state"](self.inp(st, cur)))
        with mock.patch.dict(os.environ, {}, clear=False):
            v = collect.proxy_clips(st, "/r", env={})
        self.assertEqual(v, "person %s" % K1)

    def test_proxy_clips_in_three_only(self):
        cur = F.current()
        cur["proxy_clips"] = "person %s" % K1
        self.assertEqual(tuples.tuple_for("3", cur, output="youtube")["proxy_clips"], "person %s" % K1)
        self.assertNotIn("proxy_clips", tuples.tuple_for("2", cur))
        self.assertEqual(tuples.OWNER["proxy_clips"], "3")
        cur["proxy_clips"] = None
        self.assertNotIn("proxy_clips", tuples.tuple_for("3", cur, output="youtube"))


class LightCheck(BoardCase):
    def test_proxy_pick_refused(self):
        st = store.read_state(self.vdir)
        st["clips"] = {K1: {"choice": "pick", "approved_by": "proxy"}}
        with open(os.path.join(self.vdir, "work", "state.json"), "w") as f:
            json.dump(st, f)
        msgs = [(p.code, p.message) for p in approvals.light_check(self.vdir, "v1")]
        self.assertIn((4, "video v1: the clip %s was picked in the proxy mode — a person runs \"state.py clip-pick\" "
                          "for it again before a commit (a clip no longer in the script: \"state.py credit-prune "
                          "v1\" removes its record)" % K1[:8]), msgs)


# ---------------------------------------------------------------- hold --kind gen

class HoldKind(HoldCase):
    def services(self, tts=None, gen=None):
        sd = os.environ["S2V_STATE_DIR"]
        self.providers.services = lambda ctx: {"version": 1, "state_dir": sd, "busy": {"tts": tts, "gen": gen}}

    def held(self):
        return store.read_state(self.vdir)["langs"]["ko"]["held"]

    def test_gen(self):
        self.assertEqual(self.cli("hold", "v1", "lock", "--kind", "video", "--reason", "x"), 2)
        self.assertEqual(self.cli("hold", "v1", "lock", "--kind", "gen", "--reason", "busy (lock): a build"), 0,
                         self.last_err)
        self.assertEqual(self.held()["detail"], {"reason": "busy (lock): a build", "kind": "gen"})
        self.services(tts=None, gen={"reason": "lock"})
        self.assertEqual(self.cli("release-lock", "v1"), 4)
        self.services(tts={"reason": "lock"}, gen=None)
        self.assertEqual(self.cli("release-lock", "v1"), 0, self.last_err)

    def test_without_kind_is_tts(self):
        self.assertEqual(self.cli("hold", "v1", "lock", "--reason", "busy"), 0, self.last_err)
        self.assertEqual(self.held()["detail"], {"reason": "busy"})
        self.services(tts={"reason": "lock"}, gen=None)
        self.assertEqual(self.cli("release-lock", "v1"), 4)
        self.services(tts=None, gen={"reason": "lock"})
        self.assertEqual(self.cli("release-lock", "v1"), 0, self.last_err)


# ---------------------------------------------------------------- the refusal at script and board (off)

class OffAtScript(FlowCase):
    def test_gen_refused_even_with_a_written_consent(self):
        p = mock.patch.object(clips, "CONSENT_COMMAND", False)  # the switch off (0.2.10 ships it on)
        p.start()
        self.addCleanup(p.stop)
        self.to_script()
        p = os.path.join(self.repo, ".claude", "studio", "config.json")
        with open(p) as f:
            cfg = json.load(f)
        cfg["video_generation"] = {"consent": consent_record()}
        with open(p, "w") as f:
            json.dump(cfg, f)
        with open(os.path.join(self.vdir, "script.ko.md")) as f:
            text = f.read()
        with open(os.path.join(self.vdir, "script.ko.md"), "w") as f:
            f.write(text.replace("::image{", GEN + "\n\n::image{", 1))
        self.assertEqual(self.check("--narration"), 1)
        self.assertIn(ccheck.VIDEO_WHY, self.out)
        self.assertIn(clips.OFF_WHY, self.out)


# ---------------------------------------------------------------- board with the constant on

def gen_script(text):
    return text.replace("::image{", GEN + "\n\n::image{", 1)


class GenBoardCase(BoardCase):
    """A video with one generated video (its fallback the source's picture), consent on from the start, at ②."""

    def setUp(self):
        on(self)
        super().setUp()

    def script(self, *a, **kw):
        super().script(*a, **kw)
        p = os.path.join(self.vdir, "script.ko.md")
        with open(p) as f:
            text = f.read()
        with open(p, "w") as f:
            f.write(gen_script(text))

    def to_brief(self):
        p = os.path.join(self.repo, ".claude", "studio", "config.json")
        with open(p) as f:
            cfg = json.load(f)
        cfg["video_generation"] = {"consent": consent_record()}
        with open(p, "w") as f:
            json.dump(cfg, f, indent=2)
        helpers.git(self.repo, "add", p)
        helpers.git(self.repo, "commit", "-q", "--no-verify", "-m", "consent (a test stands in for a person)")
        super().to_brief()

    def draft(self):
        """0.2.10: the fact-checker judges the generated video too (verify's clip verdicts)."""
        super().draft()
        p = os.path.join(self.w, "verify.draft.json")
        with open(p) as f:
            d = json.load(f)
        d["clips"] = [{"clip_id": x["clip_id"], "prompt_sha256": x["prompt_sha256"], "verdict": "ok", "note": ""}
                      for x in self.ins()["clips"]]
        with open(p, "w") as f:
            json.dump(d, f, ensure_ascii=False)

    def show(self, gate):
        h = super().show(gate)
        self.shown_out = self.out  # 0.2.10: ①'s question shows the AI clip line (approve checks it)
        return h

    def pend(self, argv, answer):
        super().pend(argv, answer)
        if getattr(self, "shown_out", None):
            p = evidence.pending_path(self.repo)
            with open(p) as f:
                ev = json.load(f)
            ev["question"] = self.shown_out
            with open(p, "w") as f:
                json.dump(ev, f)

    def fake(self, *args):
        r = subprocess.run(["node", MAIN] + list(args), capture_output=True, text=True, cwd=self.repo,
                           env=dict(os.environ))
        return r

    def ins(self):
        return json.loads(self.fake("inspect", os.path.join(self.vdir, "script.ko.md"), "--json").stdout)

    def key(self):
        return self.ins()["clips"][0]["key"]

    def put_record(self, rec):
        st = store.read_state(self.vdir)
        st.setdefault("clips", {})[self.key()] = rec
        with open(os.path.join(self.vdir, "work", "state.json"), "w") as f:
            json.dump(st, f)


class GenBoard(GenBoardCase):
    def test_states_at_board(self):
        self.themed()
        self.credit_draft()
        self.assertEqual(self.credit(), 0, self.err)
        self.assertEqual(self.check_board(), 1)
        self.assertIn("build first", self.out)
        script = os.path.join(self.vdir, "script.ko.md")
        self.assertEqual(self.fake("clip", "build", script, "--no-open").returncode, 0)
        self.assertEqual(self.check_board(), 1)
        self.assertIn("pick the clip first", self.out)
        x = self.ins()["clips"][0]
        self.assertEqual(self.fake("clip", "pick", script, x["clip_id"], "r0-1", "--key", x["key"][:8]).returncode, 0)
        self.assertEqual(self.check_board(), 1)  # picked in a terminal: no record
        self.assertIn("pick the clip first", self.out)
        sha = self.ins()["clips"][0]["clip_sha256"]
        self.put_record({"clip_ids": [x["clip_id"]], "round": 0, "choice": "pick", "pick": "r0-1", "clip_sha256": sha,
                         "approved_by": "human"})
        self.assertEqual(self.check_board(), 1)
        clip = "clips/%s.mp4" % x["key"]
        self.assertIn("%s has no CREDITS entry" % clip, self.out)
        code, lines, h = self.preview(clip)
        self.assertEqual(code, 0, self.err)
        self.assertIn("floor=\"generated/ai\"", lines)
        self.assertIn("license=\"LTX-2 Community License Agreement\"", lines)
        self.assertIn("ai_generated.model=\"fake/ltx-model\"", lines)
        self.assertEqual(self.credit(lines, h, path=clip), 0, self.err)
        self.assertEqual(self.check_board(), 0, self.out)
        with open(os.path.join(self.vdir, "clips", x["key"] + ".mp4"), "ab") as f:  # the clip changed by hand
            f.write(b"\0")
        self.assertEqual(self.check_board(), 1)
        self.assertIn("pick the clip first", self.out)


class ClipStep(GenBoardCase):
    """state.py clip-status / clip-pick-preview / clip-pick with the constant on."""

    def clip_preview(self, key8, *extra):
        self.assertEqual(self.state("clip-pick-preview", "v1", key8, *extra), 0, self.err)
        out = self.out.splitlines()
        h = [l.split()[1] for l in out if l.startswith("hash12 ")][0]
        q = out[out.index([l for l in out if l.startswith("question ")][0]) + 1:out.index("end of question")]
        opts = [l for l in out if l.startswith("options: ")][0][len("options: "):].split(" | ")
        return h, q, opts

    def pick(self, key8, choice, h, q, answer, drop=None):
        argv = ["clip-pick", "v1", key8, choice, "--expect", h]
        self.tool += 1
        from stdo.state import evidence
        from stdo.state.argv import argv_sha
        lines = [l for l in q if l != drop]
        ev = {"schema": 1, "argv_sha": argv_sha(argv), "session_id": "sess-m1f", "tool_use_id": "toolu_k%d" % self.tool,
              "question_index": 0, "question": "\n".join(lines), "answer": answer, "mode": "human",
              "written_at": stamp()}
        os.makedirs(evidence.local_dir(self.repo), exist_ok=True)
        with open(evidence.pending_path(self.repo), "w") as f:
            json.dump(ev, f, ensure_ascii=False)
        return self.state(*argv)

    def test_build_pick_redo_keep_fallback(self):
        k8 = self.key()[:8]
        self.assertEqual(self.state("clip-status", "v1"), 1)
        self.assertIn("clip %s need-build" % k8, self.out)
        self.assertIn("studio-run: yes", self.out)
        self.assertIn("--only %s" % self.key(), self.out)
        h, q, opts = self.clip_preview(k8, "--no-build")
        self.assertEqual(opts, ["대체 유지 v1 %s" % h])
        self.assertEqual(q[0], "[v1] 클립 %s — exit.1 · hash %s" % (k8, h))
        self.assertIn(clipcmd.CHECK_LINE, q)
        script = os.path.join(self.vdir, "script.ko.md")
        self.assertEqual(self.fake("clip", "build", script, "--no-open").returncode, 0)
        self.assertEqual(self.state("clip-status", "v1"), 1)
        self.assertIn("clip %s need-pick" % k8, self.out)
        h2, q, opts = self.clip_preview(k8)
        self.assertNotEqual(h2, h)
        self.assertEqual(opts, ["고르기 v1 r0-1 %s" % h2, "고르기 v1 r0-2 %s" % h2, "다시 만들기 v1 %s" % h2,
                                "대체 유지 v1 %s" % h2])
        # the old hash: refused before the evidence is used
        self.assertEqual(self.pick(k8, "r0-1", h, q, "고르기 v1 r0-1 %s" % h), 1)
        self.assertIn("not what the question showed", self.err)
        # a line left out of the question
        self.assertEqual(self.pick(k8, "r0-1", h2, q, "고르기 v1 r0-1 %s" % h2, drop=clipcmd.CHECK_LINE), 6)
        self.assertIn(clipcmd.LINES_NOT_SHOWN, self.err)
        self.assertEqual(self.pick(k8, "r0-1", h2, q, "고르기 v1 r0-1 %s" % h2), 0, self.err)
        rec = store.read_state(self.vdir)["clips"][self.key()]
        self.assertEqual((rec["choice"], rec["pick"], rec["approved_by"]), ("pick", "r0-1", "human"))
        self.assertEqual(rec["clip_sha256"], self.ins()["clips"][0]["clip_sha256"])
        self.assertEqual(self.state("clip-status", "v1"), 0, self.err)
        self.assertIn("all recorded", self.out)
        # redo: a pending record, the old pick stays
        h3, q, opts = self.clip_preview(k8)
        self.assertEqual(opts[0], "그대로 v1 r0-1 %s" % h3)
        from stdo.state import labels
        self.assertEqual(labels.expected(["clip-pick", "v1", k8, "keep", "--expect", h3], self.repo, "studio"),
                         ("그대로 v1 r0-1 %s" % h3, h3, "v1"))
        self.assertEqual(labels.expected(["clip-pick", "v1", k8, "redo", "--expect", h3], self.repo, "studio")[0],
                         "다시 만들기 v1 %s" % h3)
        with self.assertRaises(labels.NoLabel):
            labels.expected(["clip-pick", "v1", "0" * 8, "keep", "--expect", h3], self.repo, "studio")
        self.assertEqual(self.pick(k8, "redo", h3, q, "다시 만들기 v1 %s" % h3), 0, self.err)
        rec = store.read_state(self.vdir)["clips"][self.key()]
        self.assertEqual((rec["choice"], rec["round"], rec["pick"]), ("pending", 1, "r0-1"))
        self.assertIn("need-build", (self.state("clip-status", "v1"), self.out)[1])
        # keep while the round is open: it is closed and the pick recorded again
        h4, q, opts = self.clip_preview(k8)
        self.assertEqual(self.pick(k8, "keep", h4, q, "그대로 v1 r0-1 %s" % h4), 0, self.err)
        x = self.ins()["clips"][0]
        self.assertEqual((x["round"], x["closed"], x["pick"]), (1, 1, "r0-1"))
        self.assertEqual(store.read_state(self.vdir)["clips"][self.key()]["choice"], "pick")
        # its AI credit, then the fallback: unpicked in s2v, recorded, the credit gone
        clip = "clips/%s.mp4" % self.key()
        code, lines, hc = self.preview(clip)
        self.assertEqual(code, 0, self.err)
        self.assertEqual(self.credit(lines, hc, path=clip), 0, self.err)
        self.assertIn(clip, store.read_state(self.vdir)["credits"])
        self.assertEqual(self.state("credit-prune", "v1"), 0, self.err)
        self.assertIn("nothing to remove", self.out)
        h5, q, opts = self.clip_preview(k8)
        self.assertEqual(self.pick(k8, "fallback", h5, q, "대체 유지 v1 %s" % h5), 0, self.err)
        self.assertEqual(self.ins()["clips"][0]["state"], "fallback")
        self.assertEqual(store.read_state(self.vdir)["clips"][self.key()]["choice"], "fallback")
        self.assertIn("removed the credit of %s" % clip, self.out)
        self.assertNotIn(clip, store.read_state(self.vdir)["credits"])
        with open(os.path.join(self.vdir, "CREDITS.yaml")) as f:
            self.assertNotIn(clip, f.read())
        self.assertEqual(self.state("clip-status", "v1"), 0, self.err)
        events = [e for e in store.read_log(self.vdir) if e.get("event") == "clip-pick"]
        self.assertEqual([e["choice"] for e in events], ["r0-1", "redo", "keep", "fallback"])

    def test_credit_prune_records_and_refusal(self):
        self.put_record({"clip_ids": ["x.1"], "round": 0, "choice": "fallback", "approved_by": "human"})
        st = store.read_state(self.vdir)
        st["clips"]["9" * 16] = {"choice": "pick", "approved_by": "proxy", "clip_sha256": "0" * 64}  # an old key
        with open(os.path.join(self.vdir, "work", "state.json"), "w") as f:
            json.dump(st, f)
        real = self.providers.inspect
        self.providers.inspect = lambda ctx: {k: v for k, v in real(ctx).items() if k != "clips"}
        self.assertEqual(self.state("credit-prune", "v1"), 3)
        self.assertIn("nothing removed", self.err)
        self.providers.inspect = real
        self.assertEqual(self.state("credit-prune", "v1"), 0, self.err)
        self.assertIn("removed the pick record of clip 99999999", self.out)
        self.assertEqual(sorted(store.read_state(self.vdir)["clips"]), [self.key()])

    def test_refusals(self):
        k8 = self.key()[:8]
        h, q, _opts = self.clip_preview(k8)
        self.assertEqual(self.pick(k8, "keep", h, q, "그대로 v1 r0-1 %s" % h), 1)
        self.assertIn("no picked clip to keep", self.err)
        self.assertEqual(self.pick(k8, "r0-1", h, q, "고르기 v1 r0-1 %s" % h), 1)
        self.assertIn("not a candidate", self.err)
        self.assertEqual(self.state("clip-pick-preview", "v1", "deadbeef"), 1)
        self.assertEqual(self.state("clip-pick", "v1", k8, "r9", "--expect", h), 2)
        with mock.patch.object(clips, "CONSENT_COMMAND", False):
            self.assertEqual(self.state("clip-status", "v1"), 3)
            self.assertIn(clips.OFF_WHY, self.err)

    def test_many_choices_take_two_questions(self):
        x = entry(state="picked", pick="r0-1", sha="s" * 64, cands=["r1-1", "r1-2"], rnd=1)
        first, second = clipcmd.choices("v1", x, "a" * 12, True)
        self.assertEqual(first, ["그대로 v1 r0-1 " + "a" * 12, "고르기 v1 r1-1 " + "a" * 12,
                                 "고르기 v1 r1-2 " + "a" * 12, "다른 선택 v1 " + "a" * 12])
        self.assertEqual(second, ["다시 만들기 v1 " + "a" * 12, "대체 유지 v1 " + "a" * 12])
        self.assertEqual(clipcmd.choices("v1", x, "a" * 12, False)[1], [])
        closed = dict(x, closed=1)  # a closed round's candidates were let go
        self.assertEqual(clipcmd.choices("v1", closed, "a" * 12, False)[0], ["그대로 v1 r0-1 " + "a" * 12,
                                                                           "대체 유지 v1 " + "a" * 12])


class ClipLabels(unittest.TestCase):
    def test_parse_and_classes(self):
        from stdo.state import commands, labels
        self.assertEqual(labels.parse("다시 만들기 v1 " + "a" * 12), ("clip-redo", {"video": "v1", "h12": "a" * 12}))
        self.assertEqual(labels.parse("그대로 v1 r0-1 " + "a" * 12)[0], "clip-keep")
        self.assertTrue(commands.needs_evidence("clip-pick"))
        for c in ("clip-status", "clip-pick-preview", "credit-prune"):
            self.assertFalse(commands.needs_evidence(c), c)


class AiCredits(unittest.TestCase):
    LOCK = dict(FAKE_LOCK)
    CLIP = {"clip_id": "exit.1", "key": K1, "prompt": "Early morning city street after rain " * 20,
            "prompt_sha256": "p" * 64, "from": "../img/a.png", "from_sha256": "f" * 64, "state": "picked"}

    def setUp(self):
        import tempfile
        self.d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.d)
        os.makedirs(os.path.join(self.d, "clips"))
        self.file = os.path.join(self.d, "clips", K1 + ".mp4")
        with open(self.file, "wb") as f:
            f.write(b"clip")
        import hashlib
        self.sha = hashlib.sha256(b"clip").hexdigest()
        self.rec = {"choice": "pick", "approved_by": "human", "clip_sha256": self.sha}

    def item(self, **over):
        from stdo import credits
        it = credits.ai_item("clips/%s.mp4" % K1, "ko", self.LOCK, self.CLIP, "0.18.0+abc", "2026-12-26T00:00:00Z")
        it.update(over)
        return it

    def test_entry(self):
        from stdo import credits
        e = credits.normalize(self.item(), self.file, None, clip=self.rec)
        self.assertEqual((e["floor"], e["sha256"], e["credit_line"]), ("generated/ai", self.sha, credits.AI_LINE["ko"]))
        self.assertTrue(all(e[k] is True for k in credits.BOOLS))
        ls = credits.lines(e)
        self.assertEqual(len(ls), len(credits.FIELDS) + len(credits.AI_KEYS))
        self.assertTrue(all(len(l) <= credits.LINE_MAX for l in ls), max(map(len, ls)))
        self.assertTrue(e["ai_generated"]["prompt"].endswith("…"))
        self.assertEqual(e["ai_generated"]["inputs"], [{"path": "../img/a.png", "sha256": "f" * 64}])
        self.assertEqual(e["ai_generated"]["tool"], "script2video 0.18.0+abc")
        self.assertIsNotNone(credits.unsupported(e))  # this version: no consent
        self.assertIsNone(credits.unsupported(e, "ok"))
        self.assertIsNotNone(credits.unsupported(dict(e, path="assets/a.png"), "ok"))

    def test_refused(self):
        from stdo import credits
        for item, clip, why in ((self.item(), None, "no pick"), (self.item(), dict(self.rec, clip_sha256="0" * 64),
                                                                   "not the clip"),
                                (self.item(), dict(self.rec, choice="fallback"), "no pick"),
                                (self.item(floor="public/-"), self.rec, "floor must be"),
                                (self.item(path="assets/a.png"), self.rec, "generated clip only")):
            with self.assertRaises(credits.CreditError) as c:
                credits.normalize(item, self.file, None, clip=clip)
            self.assertIn(why, str(c.exception))

    def test_view_is_the_union_of_the_languages(self):
        state = {"brief": {"outputs": ["youtube", "shorts"]},
                 "langs": {"ko": {"status": "active", "excluded": {"outputs": []}},
                           "en": {"status": "active", "excluded": {"outputs": ["youtube"]}},
                           "ja": {"status": "aborted", "excluded": {"outputs": []}}},
                 "clips": {K1: {}, K2: {}, "9" * 16: {}}}
        ins = {"ko": {"s2v_version": "0.18.0", "clips": [entry(key=K1, state="picked", pick="r0-1"),
                                                         entry(key=K2, state="fallback")]},
               "en": {"s2v_version": "0.18.0", "clips": [entry(key=K1, state="fallback", outputs=("youtube",)),
                                                         entry(key="5" * 16, state="picked", outputs=("shorts",))]}}
        picked, present = clips.view(state, lambda l: ins[l])
        self.assertEqual(picked, {K1, "5" * 16})  # en's fallback in an excluded output does not undo ko's pick
        self.assertEqual(present, {K1, K2, "5" * 16})
        self.assertEqual(clips.stale_records(state, present), ["9" * 16])
        for bad in ({"s2v_version": "0.17.0", "clips": []}, {"s2v_version": "0.18.0"}):
            with self.assertRaises(clips.ViewUnknown):
                clips.view(state, lambda l: bad if l == "en" else ins[l])

    def test_prune_targets(self):
        ai = {"ai_generated": {"kind": "video"}}
        cred = {"clips/%s.mp4" % K1: ai, "clips/%s.mp4" % K2: ai, "clips/%s.mp4" % ("3" * 16): ai,
                "assets/a.png": {"license": "x"}}
        ins = {"clips": [entry(key=K1, state="picked", pick="r0-1"), entry(key=K2, state="fallback"),
                         entry(key="4" * 16, state="picked", outputs=("shorts",))]}
        self.assertEqual(clips.prune_targets(cred, {K1}), ["clips/%s.mp4" % K2, "clips/%s.mp4" % ("3" * 16)])


# ---------------------------------------------------------------- the guard

SCRIPT_V = "studio/videos/v/script.md"
LOCK = "python3 .claude/studio/scripts/lock.py run --kind gen -- "


class ClipGuard(JudgeCase):
    def setUp(self):
        super().setUp()
        from stdo import machine
        self.p = machine.s2v_path(self.repo)
        self.main = os.path.join(self.p, "packages", "cli", "dist", "main.js")

    def consent(self):
        on(self)
        from stdo import machine
        machine.write(self.repo, FAKE_ROOT)  # the guard reads the lock file of this machine's s2v (0.2.10)
        p = os.path.join(self.repo, ".claude", "studio", "config.json")
        with open(p) as f:
            cfg = json.load(f)
        cfg["video_generation"] = {"consent": consent_record()}
        with open(p, "w") as f:
            json.dump(cfg, f)

    def test_off(self):
        for mode in ("with", "none"):
            self.mode = mode
            for sub in ("pick %s v.1 r0-1 --key 12345678" % SCRIPT_V, "unpick %s v.1 --key 12345678" % SCRIPT_V,
                        "redo %s v.1 --key 12345678" % SCRIPT_V, "redo --cancel %s v.1 --key 12345678" % SCRIPT_V):
                d = self.assertDeny("s2v clip " + sub, "G-APPROVAL")
                self.assertIn("state.py", d.message())
            self.assertIn("license", self.assertDeny("s2v clip setup --accept-ltx-license", "G-APPROVAL").message())
            self.assertIn(clips.NO_CONSENT, self.assertDeny("s2v clip build %s" % SCRIPT_V, "G-APPROVAL").message())
            self.assertDeny(LOCK + "s2v clip build %s --only %s" % (SCRIPT_V, K1), "G-APPROVAL")
            self.assertDeny("s2v clip review %s --no-open" % SCRIPT_V, "G-WRAP")
            for cmd in ("s2v clip status --json", "s2v clip build %s --dry-run --json" % SCRIPT_V,
                        "s2v clip review %s --no-open --no-commands" % SCRIPT_V):
                self.assertPass(cmd)

    def test_consent_on(self):
        self.consent()
        self.assertDeny("s2v clip build %s" % SCRIPT_V, "G-WRAP")
        self.assertDeny(LOCK + "s2v clip build %s --takes 4" % SCRIPT_V, "G-WRAP")
        # 0.2.10: only `node <this machine's s2v main.js> clip build …` (clips.build_argv_problem)
        self.assertDeny(LOCK + "s2v clip build %s --only %s --no-open --no-commands" % (SCRIPT_V, K1), "G-WRAP")
        self.assertPass(LOCK + "node %s clip build %s --only %s --no-open --no-commands" % (MAIN, SCRIPT_V, K1))
        self.assertDeny(LOCK + "s2v clip pick %s v.1 r0-1 --key 12345678" % SCRIPT_V, "G-APPROVAL")
        self.assertDeny("s2v clip setup", "G-APPROVAL")

    def test_runner_forms(self):
        from stdo import machine
        machine.write(self.repo, FAKE_ROOT)  # a folder that exists, for `cd <dist> && node ./main.js`
        self.main = MAIN
        dist = os.path.dirname(self.main)
        for cmd in ("node --no-warnings %s clip pick %s v.1 r0-1" % (self.main, SCRIPT_V),
                    "node -r ./x.js %s clip redo %s v.1" % (self.main, SCRIPT_V),
                    "node --require=./x.js %s clip unpick %s v.1" % (self.main, SCRIPT_V),
                    "bun %s clip pick %s v.1 r0-1" % (self.main, SCRIPT_V),
                    "deno run -A %s clip pick %s v.1 r0-1" % (self.main, SCRIPT_V),
                    "cd %s && node ./main.js clip pick %s v.1 r0-1" % (dist, SCRIPT_V),
                    "cd %s && node main.js tts %s" % (dist, SCRIPT_V)):
            self.assertDeny(cmd)
        self.assertPass("node main.js")  # another project's main.js in this folder
        self.assertPass("node --no-warnings scripts/build.js")

    def test_flags_before_the_subcommand(self):
        """review B1: s2v reads options anywhere (a string option takes the next word) and positionals after `--`."""
        for mode in ("with", "none"):
            self.mode = mode
            for cmd, rule in (
                    ("s2v clip --key 12345678 pick %s v.1 r0-1" % SCRIPT_V, "G-APPROVAL"),
                    ("s2v clip --key 12345678 unpick %s v.1" % SCRIPT_V, "G-APPROVAL"),
                    ("s2v clip --key 12345678 redo %s v.1" % SCRIPT_V, "G-APPROVAL"),
                    ("s2v clip --max-memory-gb 20 setup --accept-ltx-license", "G-APPROVAL"),
                    ("s2v clip --only %s build %s" % (K1, SCRIPT_V), "G-APPROVAL"),
                    ("s2v clip --key 12345678 -- pick %s v.1 r0-1" % SCRIPT_V, "G-APPROVAL"),
                    ("s2v clip -- build %s" % SCRIPT_V, "G-APPROVAL"),
                    ("s2v clip --takes 4 review %s --no-commands" % SCRIPT_V, "G-WRAP"),
                    ("s2v audio -- prune", "G-WRAP"),
                    ("s2v clip --frobnicate pick %s v.1 r0-1" % SCRIPT_V, "G-WRAP"),  # unknown option first
                    ("s2v clip -x status", "G-WRAP"),
                    ("s2v clip frob %s" % SCRIPT_V, "G-WRAP"),  # unknown subcommand
                    ("s2v clip", "G-WRAP"),
                    ("s2v voice --lang ko bogus v.yaml", "G-WRAP"),
                    ("s2v clip $SUB %s" % SCRIPT_V, None)):  # a word the guard cannot read
                self.assertDeny(cmd, rule)
            self.assertPass("s2v clip --json status")
            self.assertPass("s2v voice --lang ko check studio/voices/a/v.yaml")
        from stdo import s2vcall
        self.assertEqual(s2vcall.lock_kind(["clip", "--only", K1, "build", "s.md"]), "gen")
        self.assertEqual(s2vcall.lock_kind(["clip", "--", "build", "s.md"]), "gen")
        self.assertEqual(s2vcall.lock_kind(["audio", "--", "prune"]), "tts")
        self.assertEqual(s2vcall.split(["clip", "--key", "pick", "redo", "s"])[0], ("clip", "redo"))

    def test_runner_options_the_guard_cannot_read(self):
        """review M1: an option not known to take no value, written apart from its value, before a word that could
        be s2v's main.js: refused."""
        for cmd in ("node --diagnostic-dir /tmp %s clip pick %s v.1 r0-1" % (self.main, SCRIPT_V),
                    "node --disable-warning X %s clip build %s" % (self.main, SCRIPT_V),
                    "bun --foo %s clip status" % self.main,
                    "node $OPTS %s clip status" % self.main):
            self.assertDeny(cmd, None if "$" in cmd else "G-WRAP")
        self.assertDeny("node --diagnostic-dir=/tmp %s clip pick %s v.1 r0-1" % (self.main, SCRIPT_V), "G-APPROVAL")
        self.assertPass("node --diagnostic-dir /tmp scripts/build.js")  # no word could be s2v's main.js
        self.assertPass("node --diagnostic-dir /tmp dist/main.js")  # this repository's dist, not s2v's

    def fake_checkout(self):
        """An s2v checkout laid out as yarn makes it: the workspace package linked under node_modules and its bin."""
        from stdo import machine
        root = tempfile.mkdtemp(prefix="s2v-")
        self.addCleanup(shutil.rmtree, root, True)
        dist = os.path.join(root, "packages", "cli", "dist")
        os.makedirs(dist)
        with open(os.path.join(dist, "main.js"), "w") as f:
            f.write("#!/usr/bin/env node\n")
        os.makedirs(os.path.join(root, "node_modules", "@script2video"))
        os.makedirs(os.path.join(root, "node_modules", ".bin"))
        os.symlink("../../packages/cli", os.path.join(root, "node_modules", "@script2video", "cli"))
        os.symlink("../@script2video/cli/dist/main.js", os.path.join(root, "node_modules", ".bin", "s2v"))
        with open(os.path.join(root, "scripts.mjs"), "w") as f:
            f.write("")
        machine.write(self.repo, root)
        return root, dist

    def test_main_by_another_path(self):
        """review round 2 MAJOR: s2v's main.js reached by another path (no .js, a relative name, the workspace link,
        the bin link, a symlink) is s2v; another file in the checkout, or a link made in the same line, is refused."""
        root, dist = self.fake_checkout()
        other = tempfile.mkdtemp(prefix="lnk-")
        self.addCleanup(shutil.rmtree, other, True)
        made = os.path.join(other, "xx")
        os.symlink(os.path.join(dist, "main.js"), made)
        for mode in ("with", "none"):
            self.mode = mode
            for cmd, rule in (
                    ("node %s/packages/cli/dist/main clip setup" % root, "G-APPROVAL"),
                    ("cd %s && node main clip setup" % dist, "G-APPROVAL"),
                    ("cd %s && node ./main clip build %s" % (dist, SCRIPT_V), "G-APPROVAL"),
                    ("node %s/node_modules/@script2video/cli/dist/main.js clip setup" % root, "G-APPROVAL"),
                    ("node %s/node_modules/.bin/s2v clip setup" % root, "G-APPROVAL"),
                    ("%s/node_modules/.bin/s2v clip setup" % root, "G-APPROVAL"),
                    ("%s clip setup" % made, "G-APPROVAL"),  # a link made before: its realpath
                    ("node %s clip build %s" % (made, SCRIPT_V), "G-APPROVAL"),
                    ("ln -s %s/main.js %s/yy && %s/yy clip setup" % (dist, other, other), "G-WRAP"),
                    ("cp %s/main.js %s/zz" % (dist, other), "G-WRAP"),
                    ("ln -s %s/packages %s/pk" % (root, other), "G-WRAP"),
                    ("node %s/scripts.mjs" % root, "G-WRAP"),  # another file in the checkout
                    ("node %s/packages/cli" % root, "G-WRAP"),  # a folder in the checkout
                    ("node %s/packages/cli/dist/new.js clip setup" % root, "G-WRAP"),  # not there yet
                    ("node %s/packages/cli/dist/main.js clip build %s --dry-run=1 --json" % (root, SCRIPT_V),
                     "G-WRAP")):  # NIT: a yes/no option with a value
                self.assertDeny(cmd, rule)
            self.assertDeny("node $X clip setup")
            for cmd in ("s2v services status --json", "node %s/packages/cli/dist/main.js clip status --json" % root,
                        "s2v clip build %s --dry-run --json --only %s" % (SCRIPT_V, K1),
                        "s2v clip review %s --no-open --no-commands" % SCRIPT_V, "s2v inspect %s --json" % SCRIPT_V,
                        "s2v lint %s" % SCRIPT_V, "s2v --version --json",
                        "node --max-old-space-size=4096 %s/packages/cli/dist/main.js inspect %s --json"
                        % (root, SCRIPT_V),
                        "cp a.txt %s/" % other, "cp a.txt ~", "node scripts/build.js", "/bin/ls %s" % other):
                self.assertPass(cmd)

    def test_other_copy_tools(self):
        """review round 3: archives, clones, worktrees and cat redirects of s2v's files; -t names the destination."""
        root, dist = self.fake_checkout()
        with open(os.path.join(root, "README.md"), "w") as f:
            f.write("x")
        other = tempfile.mkdtemp(prefix="cpy-")
        self.addCleanup(shutil.rmtree, other, True)
        for cmd in ("tar -C %s -cf %s/x.tar packages" % (root, other), "tar -cf %s/x.tar %s" % (other, root),
                    "git clone %s %s/c" % (root, other),
                    "git clone file://%s %s/c" % (root, other), "git -C %s worktree add %s/w" % (root, other),
                    "cat %s/main.js > %s/m" % (dist, other), "cat %s/node_modules/.bin/s2v >> %s/m" % (root, other),
                    "cp -t %s %s/main.js" % (other, dist), "cp --target-directory=%s %s/main.js" % (other, dist),
                    "cp -t %s/packages a.txt" % root):
            self.assertDeny(cmd, "G-WRAP")
        self.assertDeny("pax -w -f %s/x.pax %s/packages" % (other, root))  # pax: refused in a Studio repository anyway
        for cmd in ("git -C %s log" % root, "git -C %s status" % root, "cat %s/README.md" % root,
                    "cat %s/README.md > %s/r" % (root, other), "cat %s/main.js" % dist,
                    "cp a.txt -t %s" % other, "tar -C %s -cf x.tar ." % other):
            self.assertPass(cmd)

    def test_video_repo_inside_the_checkout(self):
        """review round 3: a video repository kept inside the s2v checkout keeps its own copies and scripts; s2v's dist
        and the rest of the checkout stay refused."""
        from stdo import machine
        root = os.path.dirname(self.repo)
        dist = os.path.join(root, "packages", "cli", "dist")
        os.makedirs(dist, exist_ok=True)
        with open(os.path.join(dist, "main.js"), "w") as f:
            f.write("")
        with open(os.path.join(root, "other.txt"), "w") as f:
            f.write("")
        machine.write(self.repo, root)
        for cmd in ("cp a.txt b.txt", "mv a.txt b.txt", "ln -s a.txt b.txt", "cp a.txt .", "node scripts/build.js",
                    "tar -cf x.tar studio"):
            self.assertPass(cmd)
        for cmd in ("cp %s/main.js x.js" % dist, "cp %s/other.txt x" % root, "ln -s %s/main.js m" % dist,
                    "node %s/other.txt" % root):
            self.assertDeny(cmd, "G-WRAP")
        self.assertDeny("node %s/main.js clip setup" % dist, "G-APPROVAL")

    def test_main_js_without_an_s2v_path(self):
        """review round 2 MINOR 2: with no s2v path, a relative main.js is another project's."""
        from stdo import machine
        p = machine.path(self.repo)
        if os.path.exists(p):
            os.remove(p)
        self.assertPass("node -r x main.js")
        self.assertPass("node ./main build")

    def test_recognizer(self):
        from stdo.guard import recog
        self.assertEqual(recog.js_main_index("node", ["--no-warnings", "--require=x", "m.js", "a"]), (2, True))
        self.assertEqual(recog.js_main_index("node", ["-r", "x", "m.js"]), (None, False))  # -r's value: unread
        self.assertEqual(recog.js_main_index("node", ["--diagnostic-dir", "/tmp", "m.js"]), (None, False))
        self.assertEqual(recog.js_main_index("deno", ["run", "-A", "--allow-read", "m.js"]), (3, True))
        self.assertEqual(recog.js_main_index("deno", ["run", "-r", "m.js"]), (2, True))  # deno's --reload
        self.assertEqual(recog.js_main_index("deno", ["m.js"]), (None, True))
        self.assertEqual(recog.js_main_index("node", ["-e", "x"]), (None, True))
        self.assertEqual(recog.js_main_index("node", [None, "m.js"]), (None, False))

    def test_protected_clips(self):
        os.makedirs(os.path.join(self.repo, "studio/videos/v/clips"), exist_ok=True)
        for rel in ("studio/videos/v/clips/%s.mp4" % K1, "studio/videos/v/clips/clips.json"):
            d = self.decide("Write", {"file_path": os.path.join(self.repo, rel), "content": "x"})
            self.assertIsNotNone(d, rel)
            self.assertEqual(d.rule, "G-PROT", rel)
        self.assertDeny("cp a.txt studio/videos/v/clips/%s.mp4" % K1, "G-PROT")
        self.assertPass("mkdir -p build/clips && cp a.txt build/clips/a.mp4")  # a build's own clips folder

    def test_lock_kind(self):
        from stdo import s2vcall
        self.assertEqual(s2vcall.lock_kind(["clip", "build", "s.md"]), "gen")
        self.assertEqual(s2vcall.lock_kind(["clip", "setup"]), "gen")
        for a in (["clip", "build", "s.md", "--dry-run"], ["clip", "pick", "s.md", "a.1", "r0-1"], ["clip", "status"],
                  ["clip", "review", "s.md"], ["clip", "redo", "s.md", "a.1"], ["clip", "unpick", "s.md", "a.1"]):
            self.assertIsNone(s2vcall.lock_kind(a), a)

    def test_clip_pick_state_py(self):
        d = self.assertDeny("python3 .claude/studio/scripts/state.py clip-pick v %s keep --expect %s" % (
            K1[:8], "a" * 12), "G-APPROVAL")
        self.assertIn(clips.NO_CONSENT, d.message())
        self.assertPass("python3 .claude/studio/scripts/state.py clip-status v")


class CommitClips(StudioTestCase):
    """The video commit takes a recorded clip (its bytes the record's) and clips.json; other mp4s are skipped."""

    class Git(object):
        def text(self, *a, **kw):
            return "oid"

        def ok(self, *a):
            return False

    def test_present_counts_every_language_not_aborted(self):
        """review round 2 MINOR 1: the commit's present keys are credit-prune's (clips.view over active_langs)."""
        from stdo.commit import video as cv
        from stdo.state.collect import CollectError
        state = {"brief": {"outputs": ["youtube"]},
                 "langs": {"ko": {"status": "active", "excluded": {"outputs": []}},
                           "en": {"status": "done", "excluded": {"outputs": []}},
                           "ja": {"status": "aborted", "excluded": {"outputs": []}}}}
        ins = {"ko": {"s2v_version": "0.18.0", "clips": [entry(key=K1, state="picked", pick="r0-1")]},
               "en": {"s2v_version": "0.18.0", "clips": [entry(key=K2, state="picked", pick="r0-1")]}}
        prov = mock.Mock()
        prov.inspect = lambda sctx: ins[sctx]
        from stdo.state import cli as scli
        with mock.patch.object(scli, "_ctx", lambda top, cfg, vdir, lang: lang):
            self.assertEqual(cv.VideoKind._present(mock.Mock(top="/t"), {}, "/v", state, prov, {"ko": ins["ko"]}),
                             ({K1, K2}, None))

            def boom(sctx):
                raise CollectError("no")
            prov.inspect = boom
            self.assertEqual(cv.VideoKind._present(mock.Mock(top="/t"), {}, "/v", state, prov, {"ko": ins["ko"]}),
                             (set(), "no"))

    def test_allow_and_collect(self):
        import hashlib
        from stdo.commit import video as cv
        top = self.tmp
        vdir = os.path.join(top, "studio", "videos", "v1")
        os.makedirs(os.path.join(vdir, "clips"))
        for k, body in ((K1, b"one"), (K2, b"two"), ("3" * 16, b"three")):
            with open(os.path.join(vdir, "clips", k + ".mp4"), "wb") as f:
                f.write(body)
        with open(os.path.join(vdir, "clips", "clips.json"), "w") as f:
            f.write("{}")
        state = {"clips": {K1: {"choice": "pick", "approved_by": "human",
                                "clip_sha256": hashlib.sha256(b"one").hexdigest()},
                           K2: {"choice": "pick", "approved_by": "human", "clip_sha256": "0" * 64},  # bytes changed
                           "3" * 16: {"choice": "pick", "approved_by": "proxy",
                                      "clip_sha256": hashlib.sha256(b"three").hexdigest()}}}
        ctx = mock.Mock(top=top, head=None, git=self.Git(), roots=["studio"])
        kind = cv.VideoKind()
        kind._clip_present = {K1, K2, "3" * 16}
        want, skipped = kind._clips(ctx, vdir, state, "studio", "v1")
        self.assertEqual(want, {"studio/videos/v1/clips/%s.mp4" % K1: hashlib.sha256(b"one").hexdigest(),
                                "studio/videos/v1/clips/clips.json": None})
        self.assertEqual(sorted(skipped), ["studio/videos/v1/clips/%s.mp4" % K2,
                                           "studio/videos/v1/clips/%s.mp4" % ("3" * 16)])
        # review M2: a key no language shows now (a prompt edit changed it) is not staged, though recorded; and
        # clips.json goes only with a staged clip (m1)
        kind._clip_present = {K2}
        want, skipped = kind._clips(ctx, vdir, state, "studio", "v1")
        self.assertEqual(want, {})
        self.assertIn("studio/videos/v1/clips/%s.mp4" % K1, skipped)
        kind._target = "v1"
        for rel, ok in (("clips/%s.mp4" % K1, True), ("clips/clips.json", True), ("clips/.work/a-r0-1.mp4", False),
                        ("clips/x.mp4", False)):
            self.assertEqual(kind.allowed(ctx, "studio/videos/v1/" + rel), ok, rel)


if __name__ == "__main__":
    unittest.main()
