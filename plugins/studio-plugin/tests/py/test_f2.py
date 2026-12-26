"""Studio 0.2.9 (s2v 0.18's AI video clips, shipped dark): `::video{gen}` is still refused (no consent command —
`clips.CONSENT_COMMAND` is off), and the foundations work with the constant switched on in these tests: the
consent's state, each pick key's state (`clips.key_state`), the board's clip rule and its inputs, proxy picks in ③'s
tuple and the commit's light check, `hold --kind gen`, s2v's `video-cue-ignored` at board and `config set
video_generation` (off only)."""

import json
import os
import subprocess
import unittest
from unittest import mock

import helpers
import state_fixtures as F
from helpers import StudioTestCase
from stdo import clips, s2vlint
from stdo.claims import check as ccheck
from stdo.commit import approvals, summary
from stdo.guard.repos import RepoInfo
from stdo.state import collect, stagechecks, store, tuples
from test_m1b import FlowCase as HoldCase
from test_m1e import FAKE_ROOT, FlowCase, S2, SCRIPT
from test_m1g import IMG, BoardCase

MAIN = os.path.join(FAKE_ROOT, "packages", "cli", "dist", "main.js")
# the fake s2v's `clip status --json` lock (drivers/fake_s2v_cli main.js clipStatus)
FAKE_LOCK = {"present": True, "model": "fake/ltx-model", "model_revision": "a" * 40,
             "license": "Fake Community License", "license_url": "https://example.invalid/LICENSE",
             "license_sha256": "b" * 64, "runner_revision": "c" * 40}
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
    def test_off_in_this_version(self):
        self.assertFalse(clips.CONSENT_COMMAND)
        cfg = {"video_generation": {"consent": consent_record()}}  # written by hand: still off
        self.assertEqual(clips.consent_state(cfg, FAKE_LOCK), ("off", clips.OFF_WHY))
        self.assertEqual(clips.repo_consent("/nonexistent", status=lambda: self.fail("no s2v call when off")),
                         ("off", clips.OFF_WHY))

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
        self.assertTrue(got[0].endswith(clips.OFF_WHY))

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
                          "for it again before a commit" % K1[:8]), msgs)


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
        self.assertEqual(self.check_board(), 0, self.out)
        with open(os.path.join(self.vdir, "clips", x["key"] + ".mp4"), "ab") as f:  # the clip changed by hand
            f.write(b"\0")
        self.assertEqual(self.check_board(), 1)
        self.assertIn("pick the clip first", self.out)


if __name__ == "__main__":
    unittest.main()
