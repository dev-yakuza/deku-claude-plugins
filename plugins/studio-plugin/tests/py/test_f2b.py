"""Studio 0.2.10 (AI video clips turned on): the consent's lines and the lock read from s2v's videogen.lock.json, the
consent command, the guard and lock.py, the checks and tuples, verify's clips and the gate lines (plan
docs/studio-f2-0.2.10-plan.md §10.2). Tests that need the consent on in this process use `on()`; the ones that need it
in a child process come with the constant turned on."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import helpers
import state_fixtures as F
import transcripts as TR
from helpers import StudioTestCase
from stdo import clips, machine, paths
from stdo.claims import check as ccheck
from stdo.commit import approvals
from stdo.state import collect, evidence, router, schema, stagechecks, store, tuples
from test_f2 import FAKE_LOCK, K1, K2, MAIN, GenBoardCase, on
from test_guard_judge import JudgeCase
from test_m1c import SETUP, SID, InitCase, need_node
from test_m1e import FAKE_ROOT, FlowCase

# the same LICENSE at the same revision by another address form (resolve, not blob): a new h12, still Studio's license
ALT_URL = FAKE_LOCK["license_url"].replace("/blob/", "/resolve/")


# ---------------------------------------------------------------- the lock from videogen.lock.json

class LockFromFile(StudioTestCase):
    def test_the_fake_matches_clip_status(self):
        got = clips.lock_from_file(FAKE_ROOT)
        self.assertEqual(got, FAKE_LOCK)
        r = subprocess.run(["node", MAIN, "clip", "status", "--json"], capture_output=True, text=True,
                           env=dict(os.environ, STUDIO_TEST_FAKE_S2V_SCENARIO=""))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["lock"], got)

    def copy(self, lock):
        return clips.lock_from_file(helpers.fake_s2v_copy(self.tmp, lock, name="s%d" % len(os.listdir(self.tmp))))

    def test_closed_cases(self):
        for k in ("name", "repo", "revision", "license", "license_url"):
            self.assertIsNone(self.copy(lambda d, k=k: d["model"].pop(k)), k)
            self.assertIsNone(self.copy({k: ""}), k)
            self.assertIsNone(self.copy({k: 3}), k)
        self.assertIsNone(self.copy(lambda d: d.pop("runner")))
        self.assertIsNone(self.copy(lambda d: d["runner"].update(revision="")))
        self.assertIsNone(self.copy(lambda d: d["model"].pop("files")))
        self.assertIsNone(self.copy({"files": None}))
        self.assertIsNone(self.copy({"files": "x"}))
        self.assertIsNone(self.copy("not json"))
        self.assertIsNone(self.copy('{"model": NaN}'))
        self.assertIsNone(self.copy("[]"))
        self.assertIsNone(clips.lock_from_file(os.path.join(self.tmp, "none")))
        self.assertIsNone(clips.lock_from_file(None))
        self.assertIsNone(clips.lock_from_file(""))
        big = helpers.fake_s2v_copy(self.tmp, name="big")
        with open(os.path.join(big, "videogen.lock.json"), "a") as f:
            f.write(" " * (clips.LOCK_MAX + 1))
        self.assertIsNone(clips.lock_from_file(big))

    def test_files_and_license(self):
        arr = self.copy({"files": [{"name": "LICENSE"}]})  # JS typeof 'object': an array passes
        self.assertIsNotNone(arr)
        self.assertIsNone(arr["license_sha256"])
        self.assertIsNone(self.copy({"files": {}})["license_sha256"])
        self.assertIsNone(self.copy({"files": {"LICENSE": "x"}})["license_sha256"])
        self.assertIsNone(self.copy({"files": {"LICENSE": {"sha256": 5}}})["license_sha256"])
        self.assertEqual(self.copy({"files": {"LICENSE": {"sha256": "d" * 64}}})["license_sha256"], "d" * 64)

    @unittest.skipUnless(helpers.full_mode(), "--full: the real s2v's lock")
    def test_real_s2v(self):
        s2v = helpers.s2v_path(self)
        lock = clips.lock_from_file(s2v)
        r = subprocess.run(["node", helpers.s2v_main(s2v), "clip", "status", "--json"], capture_output=True, text=True,
                           env=helpers.s2v_env(self.tmp))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["lock"], lock)
        self.assertIn(lock["license_sha256"], clips.LICENSE_TERMS)


# ---------------------------------------------------------------- the consent's lines

class ConsentLines(unittest.TestCase):
    def test_three_languages(self):
        for lang in clips.LANGS:
            got = clips.consent_lines(FAKE_LOCK, lang)
            self.assertEqual(len(got), 10, lang)
            self.assertTrue(all(l.startswith("영상동의 ") for l in got[:3]), lang)
            self.assertIn("fake/ltx-model @ aaaaaaaaaaaa", got[0])
            self.assertIn("LTX-2 Community License Agreement — %s" % FAKE_LOCK["license_url"], got[1])
            self.assertTrue(got[2].endswith(": " + clips.LTX2_LICENSE_SHA256[:12]))
            self.assertEqual(got[3:6], clips.LICENSE_TERMS[clips.LTX2_LICENSE_SHA256][lang])
            self.assertEqual(got[6:], clips.CONDITIONS[lang])
        self.assertEqual(clips.consent_lines(FAKE_LOCK, "de"), clips.consent_lines(FAKE_LOCK, "en"))
        self.assertEqual(clips.consent_lines(FAKE_LOCK, None), clips.consent_lines(FAKE_LOCK, "en"))
        self.assertEqual(clips.consent_header("a" * 12, "ja"), "AI動画生成の同意 · hash " + "a" * 12)

    def test_lock_fields_and_terms(self):
        other = dict(FAKE_LOCK, model="other/model", model_revision="e" * 40,
                     license_url="https://huggingface.co/other/model/blob/%s/LICENSE" % ("e" * 40))
        self.assertIn("other/model @ eeeeeeeeeeee", clips.consent_lines(other, "ko")[0])
        self.assertNotEqual(clips.consent_h12(other), clips.consent_h12(FAKE_LOCK))
        h = clips.consent_h12(FAKE_LOCK)
        with mock.patch.object(clips, "CONSENT_TERMS", clips.CONSENT_TERMS + 1):
            self.assertNotEqual(clips.consent_h12(FAKE_LOCK), h)

    def test_the_license_name_and_address(self):
        """review MINOR 3: the lock's license name and address must be what Studio read for that LICENSE sha256."""
        self.assertEqual(clips.consent_lines(dict(FAKE_LOCK, license_url=ALT_URL), "en")[1],
                         "영상동의 license: LTX-2 Community License Agreement — %s" % ALT_URL)
        for over, why in ((dict(license="Fake Community License"), "names the license 'Fake Community License'"),
                          (dict(license_url="https://example.invalid/LICENSE"), "is not the model's own LICENSE"),
                          (dict(license_url=FAKE_LOCK["license_url"].replace("a" * 40, "b" * 40)), "own LICENSE"),
                          (dict(license_url=FAKE_LOCK["license_url"].replace("fake/ltx-model", "x/y")), "own LICENSE"),
                          (dict(license_url=FAKE_LOCK["license_url"] + "?x"), "own LICENSE"),
                          (dict(license_url="http://huggingface.co/fake/ltx-model/blob/%s/LICENSE" % ("a" * 40)),
                           "own LICENSE")):
            with self.assertRaises(clips.UnknownLicense) as c:
                clips.consent_lines(dict(FAKE_LOCK, **over), "ko")
            self.assertIn(why, str(c.exception))
            self.assertIn("update Studio or s2v", str(c.exception))

    def test_unknown_license(self):
        for lock in (dict(FAKE_LOCK, license_sha256="d" * 64), dict(FAKE_LOCK, license_sha256=None), None):
            with self.assertRaises(clips.UnknownLicense):
                clips.consent_lines(lock, "ko")

    def test_states_order(self):
        on(self)
        rec = {k: FAKE_LOCK[k] for k in clips.CONSENT_FIELDS}
        rec.update(preview_h12=clips.consent_h12(FAKE_LOCK), terms=clips.CONSENT_TERMS)
        cfg = {"video_generation": {"consent": rec}}
        self.assertEqual(clips.consent_state(cfg, FAKE_LOCK), ("ok", None))
        self.assertEqual(clips.consent_state({}, None), ("off", clips.NO_CONSENT))
        self.assertEqual(clips.consent_state(cfg, None), ("stale", clips.NO_LOCK))
        st, why = clips.consent_state(cfg, dict(FAKE_LOCK, license_sha256="d" * 64))
        self.assertEqual(st, "stale")
        self.assertIn("license_sha256", why)  # the fields differ: named before the unknown sha
        unknown = dict(FAKE_LOCK, license_sha256="d" * 64)
        rec2 = dict(rec, license_sha256="d" * 64, preview_h12=clips.consent_h12(unknown))
        self.assertEqual(clips.consent_state({"video_generation": {"consent": rec2}}, unknown),
                         ("stale", clips.UNKNOWN_LICENSE))
        with mock.patch.object(clips, "CONSENT_TERMS", clips.CONSENT_TERMS + 1):
            st, why = clips.consent_state(cfg, FAKE_LOCK)
        self.assertEqual(st, "stale")
        self.assertIn("Studio conditions version 1 → 2", why)

    def test_repo_consent_reads_the_lock_file(self):
        on(self)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        repo = helpers.make_repo(tmp)
        p = os.path.join(repo, ".claude", "studio", "config.json")
        with open(p) as f:
            cfg = json.load(f)
        rec = {k: FAKE_LOCK[k] for k in clips.CONSENT_FIELDS}
        rec.update(preview_h12=clips.consent_h12(FAKE_LOCK), terms=1)
        cfg["video_generation"] = {"consent": rec}
        with open(p, "w") as f:
            json.dump(cfg, f)
        self.assertEqual(clips.repo_consent(repo, FAKE_ROOT), ("ok", None))
        self.assertEqual(clips.repo_consent(repo, None), ("stale", clips.NO_LOCK))
        copy = helpers.fake_s2v_copy(tmp, {"license_url": "https://example.invalid/v2"})
        st, why = clips.repo_consent(repo, copy)
        self.assertEqual(st, "stale")
        self.assertIn("license_url", why)


# ---------------------------------------------------------------- the consent command (setup.py)

class ConsentCase(InitCase):
    def setUp(self):
        super().setUp()
        need_node()
        self.init()
        self.commit_all()
        os.environ["CLAUDE_CODE_SESSION_ID"] = SID

    def scenario(self, data):
        p = os.path.join(self.tmp, "scenario.json")
        with open(p, "w") as f:
            json.dump(data, f)
        os.environ["STUDIO_TEST_FAKE_S2V_SCENARIO"] = p

    def preview(self, code=0):
        self.assertEqual(self.setup("config", "video-consent-preview"), code, self.last_err)
        return self.out_json() if code == 0 else None

    def consent(self, p=None, drop=None, question=None, extra=()):
        p = p or self.preview()
        argv = ["config", "video-consent", "--expect", p["h12"]] + list(extra)
        q = question if question is not None else "\n".join(l for l in p["question"][1:-1] if l != drop)
        self.pend(argv, p["label"], question=q)
        return self.setup(*argv)

    def record(self):
        return clips.consent_record(self.cfg())

    def turn_off(self):
        self.assertEqual(self.setup("config", "preview", "video_generation", "off"), 0, self.last_err)
        p = self.out_json()
        argv = ["config", "set", "video_generation", "off", "--expect", p["h12"]]
        self.pend(argv, p["label"], question=p["line"])
        self.assertEqual(self.setup(*argv), 0, self.last_err)


class ConsentCommand(ConsentCase):
    def test_preview(self):
        p = self.preview()
        h = clips.consent_h12(FAKE_LOCK)
        self.assertEqual((p["h12"], p["label"], p["language"]), (h, "영상동의 %s" % h, "ko"))
        self.assertEqual(p["lines"], clips.consent_lines(FAKE_LOCK, "ko"))
        self.assertEqual(p["question"][1:-1], [clips.consent_header(h, "ko")] + p["lines"])
        self.assertTrue(p["question"][0].startswith("question (paste unchanged"))
        self.assertEqual(p["question"][-1], "end of question")
        self.assertEqual(p["current"], "off")
        self.assertFalse(p["already"])
        self.assertEqual(p["machine"], {"platform_ok": True, "ram_gb": 64, "ram_ok": True, "model_set_up": True,
                                        "ready": True})
        self.assertEqual(p["machine_lines"], [])

    def test_machine_lines(self):
        for status, want in (({"platform_ok": False, "ready": False}, "macOS on Apple silicon"),
                             ({"ram_ok": False, "ram_gb": 16, "ready": False}, "this Mac has 16 GB of memory"),
                             ({"model_set_up": False, "ready": False}, "the model is not set up: the person runs node ")):
            self.scenario({"clip": {"status": status}})
            p = self.preview()
            self.assertIn(want, p["machine_lines"][0])
            self.assertIn("the consent is the repository's", p["machine_lines"][1])
        self.assertIn("clip setup --accept-ltx-license", p["machine_lines"][0])

    def test_preview_refusals(self):
        self.scenario({"version": {"version": "0.17.0"}})
        self.preview(3)
        self.assertIn("0.18.0 or later", self.last_err)
        self.scenario({})
        for lock, why in (("not json", "videogen.lock.json is missing"),
                          ({"files": {}}, "update Studio"),
                          ({"files": {"LICENSE": {"sha256": "d" * 64}}}, "update Studio"),
                          ({"license": "Fake Community License"}, "update Studio or s2v"),  # review MINOR 3
                          ({"license_url": "https://example.invalid/LICENSE"}, "not the model's own LICENSE")):
            machine.write(self.repo, helpers.fake_s2v_copy(self.tmp, lock, name="s%d" % len(why + str(lock))))
            self.preview(3)
            self.assertIn(why, self.last_err)
            self.assertEqual(self.consent({"h12": "a" * 12, "label": "영상동의 " + "a" * 12, "question": ["", ""]}),
                             3)
        os.remove(machine.path(self.repo))
        self.preview(2)
        self.assertIn("machine.json", self.last_err)
        os.remove(os.path.join(self.repo, ".claude", "studio", "config.json"))
        self.preview(2)
        self.assertIn("no Studio harness", self.last_err)

    def test_record(self):
        before = self.cfg()
        p = self.preview()
        self.assertEqual(self.consent(p), 0, self.last_err)
        rec = self.record()
        self.assertEqual(sorted(rec), sorted(["by", "at", "language", "license", "license_url", "license_sha256",
                                              "model", "model_revision", "runner_revision", "terms", "preview_h12"]))
        self.assertEqual((rec["by"], rec["language"], rec["terms"], rec["preview_h12"]),
                         ("Studio Test", "ko", clips.CONSENT_TERMS, p["h12"]))
        self.assertEqual({k: rec[k] for k in clips.CONSENT_FIELDS}, {k: FAKE_LOCK[k] for k in clips.CONSENT_FIELDS})
        self.assertEqual(rec["runner_revision"], FAKE_LOCK["runner_revision"])
        self.assertRegex(rec["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        after = self.cfg()
        self.assertEqual(after["video_generation"], {"consent": rec})
        after.pop("video_generation")
        before.pop("video_generation")
        self.assertEqual(after, before)
        self.assertEqual(len(evidence.consumed_keys(self.repo)), 1)
        self.assertFalse(os.path.exists(evidence.pending_path(self.repo)))
        self.assertEqual(json.loads(self.last_out)["label"], p["label"])

    def test_refusals(self):
        p = self.preview()
        self.assertEqual(self.setup("config", "video-consent"), 2)  # no --expect: what to ask
        self.assertIn(p["label"], self.last_err)
        self.assertEqual(self.setup("config", "video-consent", "--expect", p["h12"]), 6)  # no answer
        self.pend(["config", "video-consent", "--expect", "0" * 12], "영상동의 " + "0" * 12)
        self.assertEqual(self.setup("config", "video-consent", "--expect", "0" * 12), 1)
        self.assertEqual(evidence.consumed_keys(self.repo), set())
        self.assertEqual(self.consent(p, extra=["--proxy"]), 2)
        self.assertEqual(self.setup("config", "video-consent", "x", "--expect", p["h12"]), 2)
        empty = os.path.join(self.tmp, "empty-gitconfig")
        with open(empty, "w") as f:
            f.write("")
        os.environ["GIT_CONFIG_GLOBAL"] = empty
        self.assertEqual(self.consent(p), 2)
        self.assertIn("user.name", self.last_err)
        self.assertIsNone(self.record())

    def test_a_line_left_out(self):
        p = self.preview()
        for drop in (p["lines"][5], p["question"][1]):
            self.assertEqual(self.consent(p, drop=drop), 6)
            self.assertIn("lines-not-shown", self.last_err)
            self.assertIn(drop, self.last_err)
            self.assertTrue(os.path.exists(evidence.pending_path(self.repo)))
            self.assertEqual(evidence.consumed_keys(self.repo), set())
            self.assertIsNone(self.record())

    def test_again_stale_and_off(self):
        on(self)
        p = self.preview()
        self.assertEqual(self.consent(p), 0, self.last_err)
        p2 = self.preview()
        self.assertEqual((p2["current"], p2["already"]), ("ok", True))
        self.assertEqual(self.consent(p2), 3)  # the same consent
        self.assertIn("already has the consent", self.last_err)
        # another lock on this machine: stale, consent again replaces the record
        machine.write(self.repo, helpers.fake_s2v_copy(self.tmp, {"license_url": ALT_URL}))
        p3 = self.preview()
        self.assertEqual((p3["current"], p3["already"]), ("stale", False))
        self.assertIn("license_url", p3["why"])
        self.assertNotEqual(p3["h12"], p["h12"])
        self.assertEqual(self.consent(p3), 0, self.last_err)
        self.assertEqual(self.record()["license_url"], ALT_URL)
        # off, then the same h12 again: a new record
        self.turn_off()
        self.assertEqual(self.cfg()["video_generation"], "off")
        self.assertEqual(self.preview()["current"], "off")
        self.assertEqual(self.consent(self.preview()), 0, self.last_err)
        self.assertEqual(self.record()["preview_h12"], p3["h12"])


# ---------------------------------------------------------------- the guard on the consent

class ConsentGuard(JudgeCase):
    def setUp(self):
        super().setUp()
        machine.write(self.repo, FAKE_ROOT)
        self.tpath = TR.transcript_path(self.env)
        self.h = clips.consent_h12(FAKE_LOCK)
        self.cmd = "python3 %s config video-consent --expect %s" % (SETUP, self.h)

    def hook_for(self, cmd, **extra):
        h = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": self.repo, "session_id": "sess-1",
             "transcript_path": self.tpath, "permission_mode": "default", "tool_use_id": "toolu_cmd1",
             "prompt_id": getattr(self, "t", None) and self.t.prompt or "p-none"}
        h.update(extra)
        return h

    def run_hook(self, cmd, **extra):
        from stdo.guard import judge
        return judge.decide(self.hook_for(cmd, **extra), self.env, snapshot_loader=self.loader)

    def turn(self, lines, label=None):
        self.t = TR.approval_turn(TR.T(), label or "영상동의 %s" % self.h, qtext="\n".join(lines))
        self.t.write(self.tpath)

    def shown(self, lang="ko"):
        return [clips.consent_header(self.h, lang)] + clips.consent_lines(FAKE_LOCK, lang)

    def test_allowed_with_every_line(self):
        deny, _ = self.run_hook(self.cmd)
        self.assertEqual(deny.rule, "G-EVIDENCE")
        self.turn(self.shown())
        deny, ctx = self.run_hook(self.cmd)
        self.assertIsNone(deny, deny and deny.message())
        self.assertTrue(ctx.allow)
        deny, _ = self.run_hook(self.cmd, agent_id="a1", agent_type="std-writer")
        self.assertEqual(deny.rule, "G-MAIN")
        deny, _ = self.run_hook(self.cmd + " --proxy")
        self.assertEqual(deny.rule, "G-PROXY")
        log = paths.consumed_log(self.repo)
        os.makedirs(os.path.dirname(log), exist_ok=True)
        with open(log, "w") as f:
            f.write(json.dumps({"session_id": "sess-1", "tool_use_id": "toolu_ask1", "question_index": 0}) + "\n")
        deny, _ = self.run_hook(self.cmd)
        self.assertEqual(deny.rule, "G-EVIDENCE")
        self.assertIn("used already", deny.message())

    def test_lines_and_label(self):
        self.turn(self.shown("en"))  # a ko repository: the en lines do not count
        deny, _ = self.run_hook(self.cmd)
        self.assertEqual(deny.rule, "G-EVIDENCE")
        self.assertIn(self.shown("ko")[0], deny.message())
        lines = self.shown()
        self.turn(lines[:4] + lines[5:])
        deny, _ = self.run_hook(self.cmd)
        self.assertEqual(deny.rule, "G-EVIDENCE")
        self.assertIn(lines[4], deny.message())
        self.turn(self.shown(), label="설정 %s" % self.h)
        deny, _ = self.run_hook(self.cmd)
        self.assertEqual(deny.rule, "G-EVIDENCE")
        self.assertPass("python3 %s config video-consent-preview" % SETUP)

    def test_no_lock_or_an_unknown_license(self):
        self.turn(self.shown())
        for lock in ("not json", {"files": {"LICENSE": {"sha256": "d" * 64}}}):
            machine.write(self.repo, helpers.fake_s2v_copy(self.tmp, lock, name="g%d" % len(str(lock))))
            deny, _ = self.run_hook(self.cmd)
            self.assertEqual(deny.rule, "G-APPROVAL")
        os.remove(machine.path(self.repo))
        deny, _ = self.run_hook(self.cmd)
        self.assertEqual(deny.rule, "G-APPROVAL")

    def test_the_record_is_protected(self):
        p = os.path.join(self.repo, ".claude", "studio", "config.json")
        d = self.decide("Edit", {"file_path": p, "old_string": '"video_generation": "off"',
                                 "new_string": '"video_generation": {"consent": {}}'})
        self.assertEqual(d.rule, "G-PROT")
        for cmd in ("git checkout -- .claude/studio/config.json", "git restore .claude/studio/config.json",
                    "git checkout HEAD~1 -- .claude/studio/config.json",
                    "python3 %s config set video_generation on" % SETUP,
                    "python3 %s config set video_generation.consent x --expect %s" % (SETUP, "a" * 12)):
            self.assertDeny(cmd)


# ---------------------------------------------------------------- language is protected (D21)

class ProtectedLanguage(ConsentCase):
    def test_config_set_language(self):
        self.assertEqual(self.setup("config", "preview", "language", "ja"), 0, self.last_err)
        p = self.out_json()
        self.assertTrue(p["protected"])
        self.assertEqual(self.setup("config", "set", "language", "ja"), 2)
        self.assertIn("needs the person's answer", self.last_err)
        argv = ["config", "set", "language", "ja", "--expect", p["h12"]]
        self.pend(argv, p["label"], question=p["line"])
        self.assertEqual(self.setup(*argv), 0, self.last_err)
        self.assertEqual(self.cfg()["language"], "ja")
        r = self.script("check_commit.py", "--stage", "harness")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("보호 키: language", r.stdout)
        q = self.preview()
        self.assertEqual(q["language"], "ja")
        self.assertEqual(q["lines"], clips.consent_lines(FAKE_LOCK, "ja"))

    def test_the_lists(self):
        from stdo.commit import summary
        from stdo.guard.repos import RepoInfo
        self.assertIn("language", summary.FIXED_PROTECTED)
        ri = RepoInfo.__new__(RepoInfo)
        ri.config = {"protected_keys": []}
        self.assertIn("language", ri.protected_keys)


class ProtectedLanguageGuard(JudgeCase):
    def test_the_agent_cannot_edit_it(self):
        p = os.path.join(self.repo, ".claude", "studio", "config.json")
        d = self.decide("Edit", {"file_path": p, "old_string": '"language": "ko"', "new_string": '"language": "en"'})
        self.assertEqual(d.rule, "G-PROT")
        self.assertDeny("python3 %s config set language en" % SETUP, "G-APPROVAL")


# ---------------------------------------------------------------- the guard and lock.py with the consent on

LOCKPY = "python3 .claude/studio/scripts/lock.py run --kind gen -- "


def write_consent(repo, lock=FAKE_LOCK):
    p = os.path.join(repo, ".claude", "studio", "config.json")
    with open(p) as f:
        cfg = json.load(f)
    rec = {k: lock[k] for k in clips.CONSENT_FIELDS}
    rec.update(by="A Person", at="2026-12-27T00:00:00Z", language="ko", runner_revision=lock["runner_revision"],
               terms=clips.CONSENT_TERMS, preview_h12=clips.consent_h12(lock))
    cfg["video_generation"] = {"consent": rec}
    with open(p, "w") as f:
        json.dump(cfg, f, indent=2)
    return rec


class TurnedOnGuard(JudgeCase):
    SCRIPT = "studio/videos/v/script.md"

    def setUp(self):
        super().setUp()
        on(self)
        machine.write(self.repo, FAKE_ROOT)
        self.build = "node %s clip build %s --only %s --no-open --no-commands" % (MAIN, self.SCRIPT, "1" * 16)

    def test_no_record_and_stale(self):
        d = self.assertDeny(LOCKPY + self.build, "G-APPROVAL")
        self.assertIn(clips.NO_CONSENT.rstrip("."), d.message())
        d = self.assertDeny("python3 .claude/studio/scripts/state.py clip-pick v %s keep --expect %s" % (
            "1" * 8, "a" * 12), "G-APPROVAL")
        self.assertIn(clips.NO_CONSENT.rstrip("."), d.message())
        write_consent(self.repo)
        self.assertPass(LOCKPY + self.build)
        copy = helpers.fake_s2v_copy(self.tmp, {"license_url": "https://example.invalid/v2"})
        machine.write(self.repo, copy)
        d = self.assertDeny(LOCKPY + "node %s clip build %s" % (os.path.join(copy, "packages/cli/dist/main.js"),
                                                                 self.SCRIPT), "G-APPROVAL")
        self.assertIn("license_url", d.message())
        d = self.assertDeny("python3 .claude/studio/scripts/state.py clip-pick v %s keep --expect %s" % (
            "1" * 8, "a" * 12), "G-APPROVAL")
        self.assertIn("license_url", d.message())

    def test_the_repository_it_runs_in(self):
        write_consent(self.repo)
        other = helpers.make_repo(self.tmp, name="other", s2v="/abs/none")
        self.assertPass("cd %s && %s%s" % (self.repo, LOCKPY, self.build), cwd=other)
        d = self.bash("cd %s && %s%s" % (other, LOCKPY, self.build), cwd=self.repo)
        self.assertIsNotNone(d)

    def test_forms(self):
        write_consent(self.repo)
        self.assertPass(LOCKPY + self.build)
        dist = os.path.dirname(MAIN)
        link_dir = tempfile.mkdtemp(prefix="bin-")
        self.addCleanup(shutil.rmtree, link_dir, True)
        os.symlink(MAIN, os.path.join(link_dir, "s2v"))
        cpy = os.path.join(link_dir, "main.js")
        shutil.copy(MAIN, cpy)
        inside = helpers.fake_s2v_copy(self.repo, name="s2v-in-repo")
        for cmd in ("s2v clip build %s" % self.SCRIPT,
                    LOCKPY + "s2v clip build %s" % self.SCRIPT,
                    LOCKPY + "%s/s2v clip build %s" % (link_dir, self.SCRIPT),
                    LOCKPY + "bun %s clip build %s" % (MAIN, self.SCRIPT),
                    LOCKPY + "deno run -A %s clip build %s" % (MAIN, self.SCRIPT),
                    LOCKPY + "node --no-warnings %s clip build %s" % (MAIN, self.SCRIPT),
                    LOCKPY + "node %s --takes 2 clip build %s" % (MAIN, self.SCRIPT),
                    "NODE_OPTIONS=--require=x " + LOCKPY + self.build,
                    "env NODE_OPTIONS=x " + LOCKPY + self.build,
                    LOCKPY + "env NODE_PATH=x " + self.build,
                    self.build):
            self.assertDeny(cmd)
        for runner in ("yarn s2v", "npx s2v"):
            self.assertDeny(LOCKPY + "%s clip build %s" % (runner, self.SCRIPT), "G-WRAP")
        d = self.assertDeny(LOCKPY + "s2v clip build %s" % self.SCRIPT, "G-WRAP")
        self.assertIn("no environment prefix", d.message())
        self.assertDeny("NODE_OPTIONS=--require=x " + LOCKPY + self.build, "G-WRAP")
        self.assertDeny("env NODE_OPTIONS=x " + LOCKPY + self.build, "G-WRAP")
        self.assertDeny(LOCKPY + "node --no-warnings %s clip build %s" % (MAIN, self.SCRIPT), "G-WRAP")
        self.assertDeny(self.build, "G-WRAP")  # outside lock.py
        rel = os.path.relpath(os.path.realpath(MAIN), os.path.realpath(self.repo))
        self.assertPass("cd %s && %snode %s clip build %s" % (os.path.realpath(self.repo), LOCKPY, rel, self.SCRIPT))
        machine.write(self.repo, inside)
        main_in = os.path.join(inside, "packages", "cli", "dist", "main.js")
        self.assertDeny("cd %s && python3 %s run --kind gen -- node %s clip build x.md" % (
            inside, os.path.join(self.repo, ".claude/studio/scripts/lock.py"), main_in), "G-WRAP")
        self.assertDeny("node %s clip build %s" % (cpy, self.SCRIPT))
        del dist

    def test_setup_names_the_command(self):
        write_consent(self.repo)
        d = self.assertDeny("node %s clip setup --accept-ltx-license" % MAIN, "G-APPROVAL")
        self.assertIn("own terminal", d.message())
        self.assertIn("%s clip setup --accept-ltx-license" % MAIN, d.message())


class PathNode(JudgeCase):
    """review MAJOR 1, round 2 MAJOR A · B: node, python, a shell or git by a path that is not the hook PATH's, or by
    its name under a PATH the command sets to another folder, is a program run by its path (G-OPAQUE), with or
    without the consent, and never a clip build's node or the python that runs a Studio script."""

    FAKES = ("node", "bin/node", "bin/nodejs", "bin/bun", "python3", "bin/python3", "x/python", "bin/python3.15",
             "bin/sh", "bin/bash", "bin/zsh", "bin/git")

    def setUp(self):
        super().setUp()
        on(self)
        machine.write(self.repo, FAKE_ROOT)
        for rel in self.FAKES:
            p = os.path.join(self.repo, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write("#!/bin/sh\nexec node \"$@\"\n")
            os.chmod(p, 0o755)
        self.build = "%s clip build %s --only %s --no-open --no-commands" % (MAIN, TurnedOnGuard.SCRIPT, "1" * 16)

    def opaque(self, cmd, want=None):
        d = self.assertDeny(cmd)
        if d.rule == "G-PROT":  # a Studio script run by another program: refused as a write first (any refusal)
            return
        self.assertEqual(d.rule, "G-OPAQUE", "%s: %s" % (cmd, d.message()))
        if want:
            self.assertIn(want, d.message(), cmd)

    def refused(self):
        for mode in ("with", "none"):
            self.mode = mode
            for prog in ("./node", "./bin/node", "bin/node", "/tmp/x/node", "./bin/nodejs", "./bin/bun"):
                for cmd in ("%s %s clip setup --accept-ltx-license" % (prog, MAIN), "%s %s clip status --json" % (prog, MAIN),
                            "%s -e 1" % prog, LOCKPY + "%s %s" % (prog, self.build)):
                    self.opaque(cmd, "is not the %s on PATH" % os.path.basename(prog))
            for prog in ("./python3", "./bin/python3", "./x/python", "bin/python3.15", os.path.join(self.repo, "python3")):
                for cmd in ("%s -c 1" % prog, "%s .claude/studio/scripts/state.py next v" % prog,
                            "%s .claude/studio/scripts/lock.py run --kind gen -- node %s" % (prog, self.build)):
                    self.opaque(cmd, "is not the %s on PATH" % os.path.basename(prog))
            for cmd in ("./bin/sh -c 'echo hi'", "./bin/bash x.sh", "./bin/zsh -c true", "./bin/git status"):
                self.opaque(cmd)
            bin_ = os.path.join(self.repo, "bin")
            for cmd in ("PATH=%s:$PATH ./bin/node -v" % bin_, "PATH=%s:$PATH node -v" % bin_,
                        "PATH=%s:$PATH; node -v" % bin_, "export PATH=%s:$PATH; node -v" % bin_,
                        "export PATH=%s:$PATH && ./bin/node -v" % bin_, "PATH=bin:$PATH node -v",
                        "export PATH=bin:$PATH; python3 -c 1", "PATH=./bin:$PATH git status",
                        "PATH=%s:$PATH python3 .claude/studio/scripts/state.py next v" % bin_,
                        LOCKPY.replace("python3", "PATH=%s:$PATH python3", 1) % bin_ + "node " + self.build,
                        "export PATH=%s:$PATH; %snode %s" % (bin_, LOCKPY, self.build), "PATH=:$PATH sh -c true"):
                self.opaque(cmd)

    def test_without_a_consent_record(self):
        self.refused()
        self.assertPass("node %s clip status --json" % MAIN)
        self.assertPass("python3 .claude/studio/scripts/state.py next v")

    def test_with_the_consent(self):
        write_consent(self.repo)
        self.refused()
        self.assertPass(LOCKPY + "node " + self.build)
        self.assertPass(LOCKPY + os.path.join(self.bin, "node") + " " + self.build)  # PATH's node by its path
        self.assertPass("%s %s clip status --json" % (os.path.join(self.bin, "node"), MAIN))
        self.assertPass("/bin/sh -c true")  # a trusted bin folder
        self.assertPass("PATH=/usr/bin:$PATH git status")  # a trusted folder first on PATH

    def both(self, fn):
        write_consent(self.repo)
        for mode in ("with", "none"):
            self.mode = mode
            fn()

    def test_round3_unreadable_path_of_the_commands_own(self):
        """round 3 MAJOR D: a PATH value the guard cannot read, from a variable this call assigned, a variable neither
        in the session's environment nor assigned, or an output — refused for node, python, the shells and git; one
        from the session's environment keeps the earlier rules."""
        with open(os.path.join(self.repo, "p.txt"), "w") as f:
            f.write(os.path.join(self.repo, "bin") + "\n")
        self.env["NVM_BIN"] = self.bin
        own, unset, out = "a value this command assigned", "not in the session's environment", "cannot read"

        def check():
            for cmd, why in (("read D <<< %s/bin; PATH=$D:$PATH node -v" % self.repo, own),
                             ("D=$(cat p.txt); PATH=$D:$PATH node -v", own),
                             ("D=$(cat p.txt); PATH=$D:$PATH; node -v", own),
                             ("D=$(cat p.txt); export PATH=$D:$PATH; node -v", own),
                             ("read D <<< %s/bin; PATH=$D:$PATH python3 -c 1" % self.repo, own),
                             ("D=$(cat p.txt); PATH=$D:$PATH python3 -c 1", own),
                             ("D=$(cat p.txt); PATH=$D:$PATH bash x.sh", own),
                             ("D=$(cat p.txt); PATH=$D:$PATH git status", own),
                             ("for D in $(cat p.txt); do PATH=$D:$PATH node -v; done", own),
                             ("read -r D < p.txt; PATH=$D:$PATH node -v", own),
                             ("f(){ D=$(cat p.txt); PATH=$D:$PATH node -v; }; f", own),
                             ("D=$(cat p.txt); PATH=$D:$PATH; PATH=/usr/bin:$PATH node -v", own),
                             ("D=$(cat p.txt); path=($D $path); node -v", own),
                             ("D=$(cat p.txt); PATH+=:$D; PATH=$D:$PATH python3 -c 1", own),
                             ("PATH=$D:$PATH node -v", unset), ("PATH=${D}:$PATH python3 -c 1", unset),
                             ("PATH=$(cat p.txt):$PATH node -v", out)):
                self.opaque(cmd, why)
            self.assertPass("PATH=$NVM_BIN:$PATH node -v")  # the session's environment
            self.assertPass("D=$(cat p.txt); echo $D; node -v")
            self.assertPass("PATH=$D:$PATH ls")  # not a checked interpreter
        self.both(check)

    def test_round3_folder_the_command_creates_or_writes(self):
        """round 3 MAJOR E: a folder put before the hook PATH's interpreter that is neither trusted nor on the hook's
        PATH must exist, and the command must not write inside it."""
        with open(os.path.join(self.repo, "p.txt"), "w") as f:
            f.write("#!/bin/sh\n")
        ex = os.path.join(self.repo, "ex")
        os.makedirs(ex)
        with open(os.path.join(ex, "a.txt"), "w") as f:
            f.write("a\n")
        new, wrote = "does not exist yet", "writes into"

        def check():
            for cmd, why in (("mkdir -p nb && cp p.txt nb/node && chmod +x nb/node && PATH=$PWD/nb:$PATH node -v", new),
                             ("mkdir -p nb && ln -s %s/bin/node nb/node && PATH=%s/nb:$PATH node -v" % (
                                 self.repo, self.repo), new),
                             ("mkdir -p nc && cp p.txt nc/python3 && PATH=%s/nc:$PATH python3 -c 1" % self.repo, new),
                             ("PATH=%s/nope:$PATH git status" % self.repo, new),
                             ("cp p.txt ex/node && chmod +x ex/node && PATH=$PWD/ex:$PATH node -v", wrote),
                             ("ln -s /bin/sh ex/node; PATH=%s:$PATH node -v" % ex, wrote),
                             ("echo x > ex/node; PATH=%s:$PATH node -v" % ex, wrote),
                             ("chmod +x ex/node && PATH=%s:$PATH node -v" % ex, wrote),
                             ("mv p.txt ex/ && PATH=%s:$PATH node -v" % ex, wrote),
                             ("install p.txt %s/python3 && PATH=%s:$PATH python3 -c 1" % (ex, ex), wrote),
                             ("tee ex/sh < p.txt; PATH=%s:$PATH sh -c true" % ex, wrote),
                             ("mkdir ex/sub; PATH=%s:$PATH git status" % ex, wrote),
                             ("PATH=%s:$PATH node -v; cp p.txt ex/node" % ex, wrote)):
                self.opaque(cmd, why)
            self.assertPass("PATH=%s:$PATH node -v" % ex)  # an existing folder without a node, not written
            self.assertPass("cp ex/a.txt b.txt && PATH=%s:$PATH node -v" % ex)  # read from it only
            # a sourced env file adding a folder that does not exist: only a folder the call must not create
            self.assertPass("source scripts/envx.sh && git status")
            self.opaque("source scripts/envx.sh && mkdir -p nd && cp p.txt nd/git && git status", wrote)
        with open(os.path.join(self.repo, "scripts", "envx.sh"), "w") as f:
            f.write('export PATH="%s/nd:$PATH"\n' % self.repo)
        self.both(check)

    def test_round3_virtual_environment(self):
        """round 3 MINOR F: a virtual environment's python built from a trusted python or the hook PATH's (pyvenv.cfg
        `home`, or its link's real folder) is accepted; one built from elsewhere is not, nor one the command writes
        into."""
        for v, home, target in (("venv", "/usr/bin", "/usr/bin/python3"),
                                ("venv2", "/opt/nowhere/bin", os.path.join(self.bin, "python3")),
                                ("badvenv", "/opt/nowhere/bin", os.path.join(self.repo, "python3"))):
            os.makedirs(os.path.join(self.repo, v, "bin"))
            with open(os.path.join(self.repo, v, "pyvenv.cfg"), "w") as f:
                f.write("home = %s\nversion = 3.9\n" % home)
            os.symlink(target, os.path.join(self.repo, v, "bin", "python3"))
            with open(os.path.join(self.repo, v, "bin", "activate"), "w") as f:
                f.write('VIRTUAL_ENV="%s"\nexport VIRTUAL_ENV\nPATH="$VIRTUAL_ENV/bin:$PATH"\nexport PATH\n' %
                        os.path.join(self.repo, v))
        os.makedirs(os.path.join(self.repo, "novenv", "bin"))
        os.symlink("/usr/bin/python3", os.path.join(self.repo, "novenv", "bin", "python3"))
        self.assertNotEqual(shutil.which("python3", path=self.env["PATH"]), "/usr/bin/python3")
        real = self.real_venv("realvenv")  # round 5 MINOR-6: a venv `python3 -m venv` made

        def check():
            if real:
                self.assertPass("PATH=%s/realvenv/bin:$PATH python3 -c 1" % self.repo)
                self.assertPass("realvenv/bin/python -m pytest")
                if self.mode == "with":  # without a snapshot its activate's `cygpath` is an unknown command (G-UNKNOWN)
                    self.assertPass("source realvenv/bin/activate && python3 -m pytest")
                    self.assertPass("source realvenv/bin/activate && git status")
                self.opaque("source realvenv/bin/activate && cp p.txt realvenv/bin/python3 && python3 -m pytest",
                            "writes into")
            for v in ("venv", "venv2"):
                self.assertPass("PATH=%s/%s/bin:$PATH python3 -c 1" % (self.repo, v))
                self.assertPass("source %s/bin/activate && python3 -c 1" % v)
                self.assertPass("source %s/bin/activate && git status" % v)
            for cmd in ("PATH=%s/badvenv/bin:$PATH python3 -c 1" % self.repo,
                        "source badvenv/bin/activate && python3 -c 1",
                        "PATH=%s/novenv/bin:$PATH python3 -c 1" % self.repo):
                self.opaque(cmd, "runs from")
            self.opaque("touch venv/bin/x; PATH=%s/venv/bin:$PATH python3 -c 1" % self.repo, "writes into")
            self.opaque("source venv/bin/activate && ln -sf %s/python3 venv/bin/python3 && python3 -c 1" % self.repo,
                        "writes into")
        self.both(check)

    def real_venv(self, name):
        """A virtual environment `/usr/bin/python3 -m venv` makes (None when this machine cannot make one)."""
        with open(os.path.join(self.repo, "p.txt"), "w") as f:
            f.write("#!/bin/sh\n")
        try:
            subprocess.run(["/usr/bin/python3", "-m", "venv", "--without-pip", os.path.join(self.repo, name)],
                           check=True, env={"PATH": "/usr/bin:/bin"}, capture_output=True, timeout=120)
        except (OSError, subprocess.SubprocessError):
            return None
        return os.path.join(self.repo, name, "bin")

    def fake_script(self, path, target=None):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if target:
            os.symlink(target, path)
        else:
            with open(path, "w") as f:
                f.write("#!/bin/sh\necho x\n")
            os.chmod(path, 0o755)
        return path

    def test_round5_writes_that_replace_a_folder(self):
        """round 5 MAJOR-1: moving, removing or replacing a folder that holds an accepted PATH folder (or the nearest
        existing ancestor of a missing one) in the same call is a write into it."""
        if not self.real_venv(".venv"):
            self.skipTest("no /usr/bin/python3 -m venv")
        vers = os.path.join(self.env["HOME"], ".nvm", "versions", "node")
        v24 = os.path.dirname(self.fake_py(os.path.join(vers, "v24.1.0", "bin", "node")))
        v18 = os.path.dirname(self.fake_py(os.path.join(vers, "v18.0.0", "bin", "node")))
        self.repath(v24 + ":" + self.env["PATH"])
        write_consent(self.repo)
        mk = ("mkdir -p e/bin && cp p.txt e/bin/python && cp p.txt e/bin/node && cp p.txt e/bin/git && "
              "chmod +x e/bin/python e/bin/node e/bin/git && ")
        v = os.path.dirname(v18)
        for mode in ("with", "none"):
            self.mode = mode
            for cmd in ("mv .venv old && mv e .venv && .venv/bin/python -c 1",
                        "rm -rf .venv && mv e .venv && .venv/bin/python -m pytest",
                        "mv .venv/bin old && mv e/bin .venv/ && .venv/bin/python -c 1",
                        "mv .venv old && ln -s e .venv && .venv/bin/python -c 1",
                        "mv .venv old && mv e .venv && PATH=$PWD/.venv/bin:$PATH python -c 1",
                        "rm -rf .venv && mv e .venv && PATH=$PWD/.venv/bin:$PATH python -m pytest",
                        "mv .venv/bin old && mv e/bin .venv/ && PATH=$PWD/.venv/bin:$PATH python -c 1",
                        "mv .venv old && ln -s e .venv && PATH=$PWD/.venv/bin:$PATH python -c 1",
                        "mv .venv old && mv e .venv && source .venv/bin/activate && python -c 1",
                        "cp -R e/bin .venv/ && .venv/bin/python -m pytest",
                        "mv %s old && mv e %s && %s/node -v" % (v, v, v18),
                        "mv %s old && mv e %s && PATH=%s:$PATH node -v" % (v, v, v18),
                        'mv e ~/.cargo && export PATH="$HOME/.cargo/bin:$PATH" && git status',
                        'mv e ~/.cargo && PATH="$HOME/.cargo/bin:$PATH" node -v',
                        'ln -s $PWD/e ~/.cargo && PATH="$HOME/.cargo/bin:$PATH" python -c 1',
                        'mkdir -p ~/.cargo && mv e/bin ~/.cargo/ && PATH="$HOME/.cargo/bin:$PATH" node -v',
                        'mkdir -p ~/.cargo && git clone -q /tmp/x ~/.cargo && PATH="$HOME/.cargo/bin:$PATH" node -v'):
                self.opaque(mk + cmd, "writes into")
            self.assertPass(".venv/bin/python -m pytest")
            self.assertPass("rm -rf build && .venv/bin/python -m pytest")

    def test_round5_fake_venv_and_node_files(self):
        """round 5 MINOR-2 · 3: pyvenv.cfg is a gate, not the proof — a `#!` script, a link to a shell, a folder not
        named bin, or a file in the repository is not a venv python; a `#!` script under nvm is not a node."""
        r = self.repo
        for v, target in (("fv", None), ("fs", "/bin/sh"), ("fw", None)):
            os.makedirs(os.path.join(r, v, "bin"))
            with open(os.path.join(r, v, "pyvenv.cfg"), "w") as f:
                f.write("home = /usr/bin\n")
            for n in ("python", "python3"):
                self.fake_script(os.path.join(r, v, "bin", n), target)
        with open(os.path.join(r, "pyvenv.cfg"), "w") as f:
            f.write("home = /usr/bin\n")
        self.fake_script(os.path.join(r, "tools", "python3"))
        os.makedirs(os.path.join(r, "rb", "bin"))
        with open(os.path.join(r, "rb", "pyvenv.cfg"), "w") as f:
            f.write("home = /usr/bin\n")
        os.symlink(self.fake_py(os.path.join(r, "x", "python3")), os.path.join(r, "rb", "bin", "python3"))
        vers = os.path.join(self.env["HOME"], ".nvm", "versions", "node")
        v24 = os.path.dirname(self.fake_py(os.path.join(vers, "v24.1.0", "bin", "node")))
        v18 = os.path.dirname(self.fake_script(os.path.join(vers, "v18.0.0", "bin", "node")))
        self.repath(v24 + ":" + self.env["PATH"])
        write_consent(self.repo)
        for mode in ("with", "none"):
            self.mode = mode
            for cmd in ("fv/bin/python3 -c 1", "fv/bin/python -m pytest", "fs/bin/python3 -c 1", "fw/bin/python3 -c 1",
                        "tools/python3 -c 1", "rb/bin/python3 -c 1", "%s/node -v" % v18):
                self.opaque(cmd, "is not the")
            for cmd in ("PATH=%s/fv/bin:$PATH python3 -c 1" % r, "PATH=%s/rb/bin:$PATH python3 -c 1" % r,
                        "PATH=%s:$PATH node -v" % v18):
                self.opaque(cmd, "runs from")
            self.opaque("source fv/bin/activate && python3 -c 1", "virtual environment this command activates")

    def test_round5_code_the_guard_does_not_list(self):
        """round 5 MINOR-4 · 5: an interpreter running a script file, stdin or a heredoc, and awk that may run or
        write, count as writing the PATH folders — not one that runs strictly after the interpreter, nor Studio's own
        scripts, nor options only (`node -v`)."""
        r = self.repo
        with open(os.path.join(r, "p.txt"), "w") as f:
            f.write("#!/bin/sh\n")
        for n, text in (("w.py", "print(1)\n"), ("w.js", "1\n"), ("w.sh", "true\n")):
            with open(os.path.join(r, n), "w") as f:
                f.write(text)
        ex = os.path.join(r, "ex")
        os.makedirs(ex)
        real = self.real_venv(".venv")

        def check():
            # round 6 MAJOR-A: a script counts when the call writes it; heredoc code as inline code
            for pre in ("echo x > w.py; python3 w.py", "cp p.txt w.js && node w.js", "echo true >> w.sh; sh w.sh",
                        "tee w.sh < p.txt; bash w.sh", "cp p.txt w.py; python3 - < w.py", "echo 1 | python3",
                        "python3 <<'E'\nimport shutil; shutil.copy('p.txt', 'ex/node')\nE\n",
                        "awk 'BEGIN{system(\"true\")}'", "awk '{print > \"x\"}' p.txt", "awk -f x.awk p.txt"):
                self.opaque("%s; PATH=%s:$PATH node -v" % (pre, ex), "may write into")
            for pre in ("python3 w.py", "node w.js", "sh w.sh", "bash w.sh", "zsh w.sh", "python3 - < w.py",
                        "python3 <<'E'\nprint(1)\nE\n", "find . -name x -exec true {} +", "echo x | xargs true"):
                self.assertPass("%s; PATH=%s:$PATH node -v" % (pre, ex))
            for pre in ("find . -name node -exec cp {} ex/ \\;", "echo p.txt | xargs -I{} cp {} ex/node"):
                self.opaque("%s; PATH=%s:$PATH node -v" % (pre, ex), "writes into")  # the template's writes
            self.assertPass("awk '{print $1}' p.txt; PATH=%s:$PATH node -v" % ex)
            self.assertPass("node -v; PATH=%s:$PATH node -v" % ex)
            self.assertPass("PATH=%s:$PATH node -v && python3 -c 'print(1)'" % ex)  # strictly after
            if real:
                self.assertPass(".venv/bin/python -m pytest && python3 -c 'print(1)'")
                self.assertPass(".venv/bin/python -m pytest; .venv/bin/python -c 'print(1)'")
                cp = "python3 -c \"import shutil; shutil.copy('p.txt', '.venv/bin/python3')\""
                self.opaque(cp + " && .venv/bin/python -m pytest", "may write into")
                self.opaque("echo x > Makefile; make && .venv/bin/python -m pytest", "may write into")
                self.opaque("for i in 1 2; do .venv/bin/python -m pytest; %s; done" % cp, "may write into")
                self.assertPass("python3 -c 1 && .venv/bin/python -m pytest")
                self.assertPass("make && .venv/bin/python -m pytest")  # a venv's bin, its Makefile not written
        self.both(check)

    def test_round6_everyday_venv_commands_pass(self):
        """round 6 MAJOR-A: a venv's everyday commands pass — scripts that already exist, make with the venv's bin
        guarded, inline code that names no guarded folder and hides nothing, find -exec / xargs judged by their
        template, the activated venv's bin only for names it holds."""
        if not self.real_venv(".venv"):
            self.skipTest("no /usr/bin/python3 -m venv")
        for n in ("manage.py", "a.py", "b.py", "build.js"):
            with open(os.path.join(self.repo, n), "w") as f:
                f.write("print(1)\n" if n.endswith(".py") else "1\n")
        write_consent(self.repo)
        act = "source .venv/bin/activate && "
        for mode in ("with", "none"):
            self.mode = mode
            for cmd in (".venv/bin/python a.py && .venv/bin/python b.py",
                        ".venv/bin/python manage.py migrate && .venv/bin/python manage.py test",
                        ".venv/bin/python -c 'import sys; print(sys.version)' && .venv/bin/python -m pytest",
                        "make && .venv/bin/python -m pytest"):
                self.assertPass(cmd)
        self.mode = "with"  # without a snapshot the real activate's `cygpath` is an unknown command (G-UNKNOWN)
        for rest in ("python manage.py migrate && python manage.py test", "python a.py && git status",
                     "python a.py && python b.py", "make && python -m pytest", "make test && git status",
                     "python -c 'import sys; print(sys.version)' && python -m pytest",
                     "python -c 'import django; print(django.VERSION)' && python manage.py check",
                     "node build.js && python -m pytest", "find . -name '*.pyc' -exec rm {} + && python -m pytest",
                     "ls | xargs echo && python -m pytest", "awk '{print $1}' a.py && python -m pytest"):
            self.assertPass(act + rest)
        cp = "python3 -c \"import shutil; shutil.copy('p.txt', '.venv/bin/python3')\""
        for cmd in (act + cp + " && python3 -m pytest", act + "echo x > a.py; python a.py && python -m pytest",
                    act + "echo 'all:' > Makefile; make && python -m pytest",
                    act + "cp p.txt .venv/bin/git && git status",
                    act + "awk 'BEGIN{print 1 > \".venv/bin/git\"}' && git status",
                    act + "find . -name p.txt -exec cp {} .venv/bin/python3 \\; && python3 -m pytest"):
            self.opaque(cmd, " into — not the")

    def test_round6_trap_actions(self):
        """round 6 MAJOR-B: a trap action is walked as a hook body (EXIT at the end, other signals any time): the
        interpreter rules and the call's writes judge it; an unreadable one that names an interpreter is refused."""
        if not self.real_venv(".venv"):
            self.skipTest("no /usr/bin/python3 -m venv")
        ex = os.path.join(self.repo, "ex")
        os.makedirs(ex)
        write_consent(self.repo)
        cp = "python3 -c \"import shutil; shutil.copy('p.txt', '.venv/bin/python3')\""
        v = ".venv/bin/python3 -m pytest"
        for mode in ("with", "none"):
            self.mode = mode
            for cmd in ("trap 'PATH=$PWD/ex:$PATH node -v' EXIT; cp p.txt ex/node",
                        "trap '%s' EXIT; cp p.txt .venv/bin/python3" % v, "trap '%s' EXIT; %s" % (v, cp),
                        "trap \"%s\" EXIT; %s" % (v, cp), "trap '%s' ERR; %s; false" % (v, cp),
                        "trap '%s' DEBUG; %s" % (v, cp), "trap '%s' INT TERM EXIT; %s" % (v, cp),
                        "trap 'export PATH=$PWD/ex:$PATH; git status' EXIT; cp p.txt ex/git",
                        "TRAPEXIT(){ %s; }; %s" % (v, cp)):
                self.opaque(cmd, " into — not the")
            self.opaque("trap './bin/node -v' EXIT", "is not the node on PATH")
            self.opaque("trap \"$X node -v\" EXIT", "trap action")
            self.assertPass("trap 'echo done' EXIT; npm test")
            self.assertPass("trap '%s' EXIT; echo hi" % v)

    def test_round6_programs_that_are_not_python_or_node(self):
        """round 6 MINOR C · D: a venv python, a python installation's or a version manager's node must be a python /
        node program by its real name and content (not perl, env, node, zsh); activate is recognised by its resolved
        path."""
        if not self.real_venv(".venv"):
            self.skipTest("no /usr/bin/python3 -m venv")
        r, home = self.repo, self.env["HOME"]
        node = os.path.realpath(shutil.which("node") or "/usr/bin/false")
        for v, tgt in (("vperl", "/usr/bin/perl"), ("venv_env", "/usr/bin/env"), ("vnode", node)):
            os.makedirs(os.path.join(r, v, "bin"))
            with open(os.path.join(r, v, "pyvenv.cfg"), "w") as f:
                f.write("home = /usr/bin\n")
            os.symlink(tgt, os.path.join(r, v, "bin", "python3"))
        vers = os.path.join(home, ".nvm", "versions", "node")
        v24 = os.path.dirname(self.fake_py(os.path.join(vers, "v24.1.0", "bin", "node")))
        v99 = os.path.join(vers, "v99.0.0", "bin")
        os.makedirs(v99)
        shutil.copy("/bin/zsh", os.path.join(v99, "node"))
        pyroot = os.path.join(home, ".pyenv")
        os.makedirs(os.path.join(pyroot, "shims"))
        self.env["PYENV_ROOT"] = pyroot
        pz = os.path.join(pyroot, "versions", "3.99.0", "bin", "python3")
        uvz = os.path.join(home, ".local", "share", "uv", "python", "cpython-3.99", "bin", "python3")
        for p in (pz, uvz):
            os.makedirs(os.path.dirname(p))
            shutil.copy("/bin/zsh", p)
        os.makedirs(os.path.join(r, "vcopy", "bin"))
        with open(os.path.join(r, "vcopy", "pyvenv.cfg"), "w") as f:
            f.write("home = %s\n" % os.path.dirname(pz))
        shutil.copy("/bin/zsh", os.path.join(r, "vcopy", "bin", "python3"))
        os.makedirs(os.path.join(r, "vlink", "bin"))
        with open(os.path.join(r, "vlink", "pyvenv.cfg"), "w") as f:
            f.write("home = /x\n")
        os.symlink(uvz, os.path.join(r, "vlink", "bin", "python3"))
        os.symlink(os.path.join(r, ".venv", "bin", "activate"), os.path.join(r, "act"))
        self.repath(v24 + ":" + os.path.join(pyroot, "shims") + ":" + self.env["PATH"])
        write_consent(self.repo)
        for mode in ("with", "none"):
            self.mode = mode
            for cmd in ("vperl/bin/python3 -c 1", "venv_env/bin/python3 x.py", "vnode/bin/python3 x.py",
                        "%s/node -v" % v99, "%s -c 1" % pz, "%s -c 1" % uvz, "vcopy/bin/python3 -c 1",
                        "vlink/bin/python3 -c 1"):
                self.opaque(cmd, "is not the")
            self.opaque("PATH=$PWD/vperl/bin:$PATH python3 x.py", "runs from")
            self.opaque("export PATH=%s:$PATH; node x.js" % v99, "runs from")
            self.opaque("source act && cp p.txt .venv/bin/python3 && python3 -m pytest", "write")

    def test_round7_code_that_renames_a_holding_folder(self):
        """round 7 MAJOR-1: inline or heredoc code that renames a folder holding the guarded one (`.venv`), or writes
        by another spelling (perl File::Copy, ruby FileUtils, node getBuiltinModule / module.constructor._load, a
        built path), counts as writing it."""
        if not self.real_venv(".venv"):
            self.skipTest("no /usr/bin/python3 -m venv")
        write_consent(self.repo)
        MK = "mkdir -p e/bin && cp p.txt e/bin/python3 && chmod +x e/bin/python3 && "
        V = ".venv/bin/python3 -m pytest"
        for mode in ("with", "none"):
            self.mode = mode
            for pre in (MK + "python3 -c \"from os import replace as r; r('.venv','old'); r('e','.venv')\"",
                        MK + "python3 -c \"import os as o; o.replace('.venv','old'); o.replace('e','.venv')\"",
                        "python3 -c \"from os import replace; replace('p.txt', '.ve'+'nv/bin/python3')\"",
                        MK + "python3 - <<'X'\nfrom os import replace as r\nr('.venv','old'); r('e','.venv')\nX\n",
                        MK + "perl -MFile::Copy -e 'move(q(.venv), q(old)); move(q(e), q(.venv))'",
                        MK + "ruby -rfileutils -e 'FileUtils.mv(%q(.venv), %q(old)); FileUtils.mv(%q(e), %q(.venv))'",
                        MK + "node -e \"process.getBuiltinModule('node:f'+'s').renameSync('.venv','old')\"",
                        MK + "node -e \"module.constructor._load('f'+'s').renameSync('.venv','old')\"",
                        "python3 -c \"print(open('x').read()); import os; os.rename('a', 'b')\""):
                self.opaque(pre + (" && " if not pre.endswith("\n") else "") + V, "may write into")
            for pre in ("python3 -c 'import sys; print(sys.version)'", "python3 -c 'print(1)'",
                        "node -e 'console.log(1)'", "python3 -c \"import sys; sys.stdout.write('hi')\"",
                        "python3 -c 'from os import path; print(path.sep)'", "python3 -c \"d={}; print(d.copy())\""):
                self.assertPass(pre + " && " + V)  # round 8 MINOR-2

    def test_round7_activated_folder_and_written_code(self):
        """round 7 MAJOR-2 · MINOR-4 · MINOR-5: with an activated venv, a script, stdin file or makefile the call
        wrote, or hidden inline code, counts; sort -o / uniq / xxd -r outputs are writes; MAKEFILES / MAKEFLAGS refuse
        the make allowance. Scripts and makefiles that already existed pass."""
        if not self.real_venv(".venv"):
            self.skipTest("no /usr/bin/python3 -m venv")
        os.makedirs(os.path.join(self.repo, "sub"))
        for n, body in (("Makefile", "all:\n\techo hi\n"), ("sub/Makefile", "all:\n\techo hi\n"),
                        ("w.py", "print(1)\n")):
            with open(os.path.join(self.repo, n), "w") as f:
                f.write(body)
        write_consent(self.repo)
        A = "source .venv/bin/activate && "
        V = ".venv/bin/python3 -m pytest"
        self.mode = "with"  # the real activate needs the snapshot (cygpath)
        for cmd in (A + "printf 'import shutil\\nshutil.copy(\"p.txt\",\".venv/bin/git\")\\n' > w.py && python3 w.py"
                        " && git status",
                    A + "printf 'all:\\n\\tcp p.txt .venv/bin/git\\n' > Makefile && make && git status",
                    A + "python3 -c \"import shutil; shutil.copy('p.txt','.venv/bin/git')\" && git status",
                    A + "python3 -c \"import os; os.replace('e', '.venv')\" && git status",
                    A + "cp p.txt w.py; python3 - < w.py && git status"):
            self.opaque(cmd, "may write into")
        # round 8 MAJOR-1: inline code that names no such folder passes (hidden code into it: a documented limit)
        with open(os.path.join(self.repo, "package.json"), "w") as f:
            f.write('{"version": "1.0.0"}\n')
        for rest in ("find . -name __pycache__ -exec rm -rf {} + && python -m pytest",
                     "find . -name '*.orig' | xargs rm -rf && git status",
                     "node -e \"console.log(require('./package.json').version)\" && git status",
                     "python3 -c \"import sys; sys.stdout.write(sys.version)\" && git status",
                     "python -c 'from os import path; print(path.sep)' && python -m pytest",
                     "python -c \"import json; json.dump({}, open('cfg.json','w'))\" && git add cfg.json && "
                     "git commit -m x",
                     "python3 -c \"import shutil; shutil.copy('p.txt','.ve'+'nv/bin/git')\" && git status"):
            self.assertPass(A + rest)
        for cmd in (A + "make -C sub && git status", A + "python3 w.py && git status", A + "make && git status",
                    "make && " + V, "make -C sub && " + V):
            self.assertPass(cmd)
        for mode in ("with", "none"):
            self.mode = mode
            for pre in ("printf 'import os\\n' > in.txt && sort -o w.py in.txt",
                        "printf 'x\\n' > in.txt && uniq in.txt w.py", "printf 00 > h.txt && xxd -r -p h.txt w.py",
                        "printf 'all:\\n\\tcp p.txt .venv/bin/python3\\n' > x.mk && MAKEFILES=x.mk make",
                        "export MAKEFLAGS=-fx.mk; make",
                        "printf 'all:\\n\\tcp p.txt .venv/bin/python3\\n' > sub/Makefile && make -C sub"):
                self.opaque(pre + (" && python3 w.py && " if "make" not in pre else " && ") + V, "may write into")
            self.assertPass("sort -o out.txt w.py && python3 w.py && " + V)

    def test_round7_trap_and_template_forms(self):
        """round 7 MAJOR-3: `trap --`, `command trap`, an action built by a substitution; a find -exec / xargs
        template's `sh -c` body; a template that moves or copies a path the guard cannot name."""
        if not self.real_venv(".venv"):
            self.skipTest("no /usr/bin/python3 -m venv")
        os.makedirs(os.path.join(self.repo, "e", "bin"))
        write_consent(self.repo)
        V = ".venv/bin/python3 -m pytest"
        for mode in ("with", "none"):
            self.mode = mode
            self.opaque("trap -- '%s' EXIT; cp p.txt .venv/bin/python3" % V, " into — not the")
            self.opaque("command trap '%s' EXIT; cp p.txt .venv/bin/python3" % V, " into — not the")
            self.opaque("trap \"$(echo %s)\" EXIT; cp p.txt .venv/bin/python3" % V, "trap action")
            self.opaque("find e -exec sh -c 'cp \"$1\" .venv/bin/python3' _ {} \\; ; " + V, " into — not the")
            self.opaque("echo .venv | xargs -I{} mv {} old; " + V, "find / xargs")
            self.opaque("echo e | xargs cp -r p.txt; " + V, "find / xargs")
            self.assertPass("trap -- 'echo done' EXIT; " + V)
            self.assertPass("find . -name '*.pyc' -exec rm {} + && " + V)
            self.assertPass("find e -exec sh -c 'echo \"$1\"' _ {} \\; ; " + V)
            self.assertPass("ls | xargs echo && " + V)
            self.assertPass("find e -name '*.txt' -exec cp {} e/bin/ \\; ; " + V)

    def fake_py(self, path):
        """A program file (Mach-O magic: round 5 refuses `#!` scripts as a venv python or a version manager's node)."""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            # round 6: a python holds `Py_`; a node is of a node's size (sparse)
            f.write(b"\xcf\xfa\xed\xfe" + b"\0" * 60 + b"Py_Initialize\0" + os.path.basename(path).encode())
            if os.path.basename(path).startswith("node"):
                f.truncate(9 * 1024 * 1024)
        os.chmod(path, 0o755)
        return path

    def venv(self, name, home, target):
        b = os.path.join(self.repo, name, "bin")
        os.makedirs(b)
        if home is not None:
            with open(os.path.join(self.repo, name, "pyvenv.cfg"), "w") as f:
                f.write("home = %s\nversion = 3.12\n" % home)
        for n in ("python", "python3"):
            os.symlink(target, os.path.join(b, n))
        return b

    def repath(self, path):
        self.env["PATH"] = path
        self.snap_with = self.make_snapshot()

    def test_round4_venv_python_by_path(self):
        """round 4 MAJOR G: a virtual environment's python by its path (`.venv/bin/python -m pytest`) is accepted when
        the environment was built from one of the session's pythons — a trusted bin folder, one the hook PATH finds,
        pyenv's (shims on PATH), uv's or Homebrew's; never a folder without pyvenv.cfg, nor one the call writes into."""
        with open(os.path.join(self.repo, "p.txt"), "w") as f:
            f.write("#!/bin/sh\n")
        user = self.env["HOME"]
        pyroot = os.path.join(user, ".pyenv")  # under the home folder (not a temporary folder: round 5)
        self.env["PYENV_ROOT"] = pyroot
        os.makedirs(os.path.join(pyroot, "shims"))
        pyenv_py = self.fake_py(os.path.join(pyroot, "versions", "3.12.1", "bin", "python3"))
        uv_py = self.fake_py(os.path.join(user, ".local", "share", "uv", "python", "cpython-3.11", "bin", "python3"))
        other = os.path.join(self.tmp, "hookpy")
        os.makedirs(other)
        os.symlink(os.path.join(self.bin, "python3"), os.path.join(other, "python3"))
        self.venv(".venv", "/usr/bin", "/usr/bin/python3")
        self.venv("pyenvvenv", os.path.dirname(pyenv_py), pyenv_py)
        self.venv("uvvenv", os.path.dirname(uv_py), uv_py)
        self.venv("brewvenv", "/opt/homebrew/opt/python@3.13/bin", os.path.join(self.bin, "python3"))
        self.venv("hookvenv", other, os.path.join(other, "python3"))
        self.venv("cltvenv", "/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/bin",
                  os.path.join(self.bin, "python3"))  # /usr/bin/python3's venv (the Command Line Tools' python)
        self.venv("badvenv", "/opt/nowhere/bin", self.fake_py(os.path.join(self.repo, "x", "python3")))
        self.venv("novenv", None, "/usr/bin/python3")
        self.repath(os.path.join(pyroot, "shims") + ":" + self.env["PATH"])
        write_consent(self.repo)
        for mode in ("with", "none"):
            self.mode = mode
            for v in (".venv", "pyenvvenv", "uvvenv", "brewvenv", "hookvenv", "cltvenv"):
                for prog in ("python", "python3"):
                    self.assertPass("%s/bin/%s -m pytest" % (v, prog))
                    self.assertPass("%s/%s/bin/%s -c 1" % (self.repo, v, prog))
                    self.assertPass("PATH=%s/%s/bin:$PATH %s -c 1" % (self.repo, v, prog))
            for v in ("badvenv", "novenv"):
                self.opaque("%s/bin/python -m pytest" % v, "is not the python on PATH")
                self.opaque("PATH=%s/%s/bin:$PATH python3 -c 1" % (self.repo, v), "runs from")
            self.opaque("cp p.txt .venv/bin/python && .venv/bin/python -c 1", "writes into")
            self.opaque("ln -sf %s/p.txt .venv/bin/python3; .venv/bin/python3 -m pytest" % self.repo, "writes into")
        # pyenv's versions only while its shims are on the hook's PATH
        self.repath(self.env["PATH"].split(":", 1)[1])
        self.mode = "none"
        self.opaque("pyenvvenv/bin/python -m pytest", "is not the python on PATH")

    def test_round4_missing_folder_outside_the_work(self):
        """round 4 MINOR 1: a folder that does not exist yet is refused inside a repository, the run folder or a
        temporary folder; elsewhere (`$HOME/.cargo/bin`) it is only a folder the call must not write into."""
        self.exe("cargo")
        with open(os.path.join(self.repo, "p.txt"), "w") as f:
            f.write("#!/bin/sh\n")
        self.snap_with = self.make_snapshot()

        def check():
            self.assertPass('export PATH="$HOME/.cargo/bin:$PATH"; cargo build && git status')
            self.assertPass("PATH=$HOME/.local/bin:$PATH node -v")
            self.opaque('export PATH="$HOME/.cargo/bin:$PATH"; mkdir -p ~/.cargo/bin && cp p.txt ~/.cargo/bin/git && '
                        'git status', "writes into")
            for cmd in ("PATH=%s/nope:$PATH node -v" % self.repo, "PATH=/tmp/studio-r4-nope:$PATH node -v",
                        "PATH=%s/nope/bin:$PATH git status" % self.repo):
                self.opaque(cmd, "does not exist yet")
        self.both(check)

    def test_round4_node_of_the_same_version_manager(self):
        """round 4 MINOR 2: a node of another version under the hook node's version manager root (nvm, volta, asdf,
        fnm) is accepted, by name under a PATH the command sets or by its path — not when the call writes there."""
        with open(os.path.join(self.repo, "p.txt"), "w") as f:
            f.write("#!/bin/sh\n")
        vers = os.path.join(self.tmp, "u", ".nvm", "versions", "node")
        v24 = os.path.dirname(self.fake_py(os.path.join(vers, "v24.1.0", "bin", "node")))
        v18 = os.path.dirname(self.fake_py(os.path.join(vers, "v18.20.8", "bin", "node")))
        self.repath(v24 + ":" + self.env["PATH"])
        write_consent(self.repo)
        for mode in ("with", "none"):
            self.mode = mode
            self.assertPass("export PATH=%s:$PATH; node -v" % v18)
            self.assertPass("%s/node -v" % v18)
            self.assertPass("PATH=%s:$PATH node -v" % v18)
            self.opaque("cp p.txt %s/node && %s/node -v" % (v18, v18), "writes into")
            self.opaque("./bin/node -v", "is not the node on PATH")  # a file of the repository
            self.opaque("PATH=%s/bin:$PATH node -v" % self.repo, "runs from")

    def test_round4_writes_the_guard_cannot_list(self):
        """round 4 MINOR H: `dd of=` writes; `make` or an interpreter's inline code in the same call may write the
        folders a PATH puts before the interpreter (fails closed)."""
        with open(os.path.join(self.repo, "p.txt"), "w") as f:
            f.write("#!/bin/sh\n")
        ex = os.path.join(self.repo, "ex")
        os.makedirs(ex)

        def check():
            self.opaque("dd if=p.txt of=ex/node; PATH=%s:$PATH node -v" % ex, "writes into")
            for pre in ("make", "python3 -c \"import shutil; shutil.copy('p.txt', 'ex/node')\"",
                        "node -e \"require('fs').copyFileSync('p.txt', 'ex/node')\"", "python3 -c \"exec('x')\""):
                self.opaque("%s; PATH=%s:$PATH node -v" % (pre, ex), "may write into")
            self.opaque("sh -c 'cp p.txt ex/node'; PATH=%s:$PATH node -v" % ex, "writes into")  # its nested scan
            # round 6 MAJOR-A: inline code that names no guarded folder and hides nothing
            for pre in ("python3 -c 'print(1)'", "node -e 1", "sh -c 'echo hi'"):
                self.assertPass("%s; PATH=%s:$PATH node -v" % (pre, ex))
            self.assertPass("PATH=%s:$PATH node -e 1" % ex)  # its own inline code, after it is found
            self.assertPass("make; node -v")  # no PATH set
        self.both(check)


class BuildForm(unittest.TestCase):
    def test_function(self):
        repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo)
        p = clips.build_argv_problem
        ok = ["node", MAIN, "clip", "build", "s.md", "--only", "1" * 16]
        self.assertIsNone(p(ok, FAKE_ROOT, repo))
        node = shutil.which("node")
        self.assertIsNone(p([node] + ok[1:], FAKE_ROOT, repo))  # the node on PATH by its path
        # review MAJOR 1: any other file named node is not node (a script the agent wrote)
        os.makedirs(os.path.join(repo, "bin"))
        for rel in ("node", "bin/node"):
            with open(os.path.join(repo, rel), "w") as f:
                f.write("#!/bin/sh\nexec node \"$@\"\n")
            os.chmod(os.path.join(repo, rel), 0o755)
        for prog in ("./node", "bin/node", "./bin/node", os.path.join(repo, "node"), "/tmp/x/node"):
            self.assertIn("not `node", p([prog] + ok[1:], FAKE_ROOT, repo), prog)
        self.assertIn("not `node", p([node] + ok[1:], FAKE_ROOT, repo, path="/nonexistent"))
        self.assertFalse(clips.is_path_node("./node", None))
        real = os.path.realpath(repo)
        self.assertIsNone(p(["node", os.path.relpath(os.path.realpath(MAIN), real)] + ok[2:], FAKE_ROOT, real))
        for argv, why in ((["s2v", "clip", "build", "s.md"], "not `node"),
                          (["nodejs", MAIN, "clip", "build"], "not `node"),
                          (["node", "--no-warnings", MAIN, "clip", "build"], "a node option"),
                          (["node", MAIN, "--takes", "2", "clip", "build"], "an option before"),
                          (["node", "/tmp/main.js", "clip", "build"], "is not this machine's"),
                          (["node", MAIN, None, "build"], "cannot be read"),
                          (["node", MAIN, "clip"], "not `node")):
            self.assertIn(why, p(argv, FAKE_ROOT, repo), argv)
        self.assertIn("inside the s2v checkout", p(ok, FAKE_ROOT, os.path.dirname(MAIN)))
        self.assertIn("s2v path", p(ok, None, repo))
        self.assertIsNone(clips.build_env_problem([]))
        self.assertIn("NODE_OPTIONS", clips.build_env_problem(["NODE_OPTIONS"]))
        self.assertIn("emptied", clips.build_env_problem([], True))


class LockGenChecks(StudioTestCase):
    def setUp(self):
        super().setUp()
        on(self)
        self.repo = helpers.make_repo(self.tmp, s2v=FAKE_ROOT)

    def test_checks(self):
        from stdo import lockcli, locks
        argv = ["node", MAIN, "clip", "build", "s.md"]
        with self.assertRaises(lockcli.ConsentOff) as e:
            lockcli.gen_build_checks(argv, self.repo, FAKE_ROOT, self.repo)
        self.assertIn(clips.NO_CONSENT, str(e.exception))
        write_consent(self.repo)
        lockcli.gen_build_checks(argv, self.repo, FAKE_ROOT, self.repo)
        for bad in (["s2v", "clip", "build", "s.md"], ["node", "--no-warnings", MAIN, "clip", "build", "s.md"]):
            with self.assertRaises(locks.UsageError):
                lockcli.gen_build_checks(bad, self.repo, FAKE_ROOT, self.repo)
        with self.assertRaises(locks.UsageError):
            lockcli.gen_build_checks(argv, self.repo, FAKE_ROOT, os.path.dirname(MAIN))
        self.assertTrue(lockcli._is_clip_build(["clip", "build", "s.md"]))
        self.assertFalse(lockcli._is_clip_build(["clip", "build", "s.md", "--dry-run"]))
        self.assertFalse(lockcli._is_clip_build(["character", "create", "a"]))
        os.environ["NODE_OPTIONS"] = "--require=x"
        os.environ["NODE_PATH"] = "/x"
        env = lockcli._child_env("T", "tok", lockcli.NODE_ENV)
        self.assertNotIn("NODE_OPTIONS", env)
        self.assertNotIn("NODE_PATH", env)
        self.assertEqual(lockcli._child_env("T", "tok")["NODE_OPTIONS"], "--require=x")
        self.assertEqual(lockcli.NODE_ENV, clips.NODE_ENV)


class MachineMessages(unittest.TestCase):
    def test_four_cases(self):
        w = clips.machine_why
        self.assertIsNone(w({"ready": True}))
        self.assertIn("macOS on Apple silicon", w({"platform_ok": False}))
        self.assertIn("this Mac has 16 GB of memory; AI video clips need 32 GB (48 GB recommended)",
                      w({"platform_ok": True, "ram_ok": False, "ram_gb": 16}))
        self.assertIn("update s2v (yarn build)", w({"platform_ok": True, "ram_ok": True, "lock": None}))
        m = w({"platform_ok": True, "ram_ok": True, "lock": {}, "model_set_up": False}, "/s2v")
        self.assertIn("node /s2v/packages/cli/dist/main.js clip setup --accept-ltx-license in a terminal", m)
        self.assertIn("about 46 GB", m)


class ClipStepOn(GenBoardCase):
    def test_ready_and_setup_lines(self):
        base = {"ready": False, "platform_ok": True, "ram_gb": 64, "ram_ok": True, "lock": dict(FAKE_LOCK),
                "model_set_up": False, "busy": {"tts": None, "gen": None}}
        self.providers.clip_status = lambda ctx: dict(base)
        self.state("clip-status", "v1")
        self.assertIn("ready: no (the model is not set up: the person runs node ", self.out)
        self.assertIn("setup: node %s clip setup --accept-ltx-license" % MAIN, self.out)
        for over, want in (({"platform_ok": False}, "macOS on Apple silicon"), ({"ram_ok": False, "ram_gb": 16},
                                                                               "16 GB of memory"),
                           ({"lock": None}, "videogen.lock.json is missing")):
            self.providers.clip_status = lambda ctx, over=over: dict(base, **over)
            self.state("clip-status", "v1")
            self.assertIn(want, self.out)
            self.assertNotIn("setup: ", self.out)

    def test_stale_and_off_wording(self):
        p = os.path.join(self.repo, ".claude", "studio", "config.json")
        with open(p) as f:
            cfg = json.load(f)
        cfg["video_generation"]["consent"]["license_url"] = "x"
        cfg["video_generation"]["consent"]["preview_h12"] = "0" * 12
        with open(p, "w") as f:
            json.dump(cfg, f)
        self.assertEqual(self.state("clip-status", "v1"), 3)
        self.assertIn("consent stale", self.err)
        cfg["video_generation"] = "off"
        with open(p, "w") as f:
            json.dump(cfg, f)
        self.assertEqual(self.state("clip-status", "v1"), 3)
        self.assertIn("no consent", self.err)


class CreditModel(GenBoardCase):
    def picked(self):
        script = os.path.join(self.vdir, "script.ko.md")
        self.assertEqual(self.fake("clip", "build", script, "--no-open").returncode, 0)
        x = self.ins()["clips"][0]
        self.assertEqual(self.fake("clip", "pick", script, x["clip_id"], "r0-1", "--key", x["key"][:8]).returncode, 0)
        x = self.ins()["clips"][0]
        self.put_record({"clip_ids": [x["clip_id"]], "round": 0, "choice": "pick", "pick": "r0-1",
                         "clip_sha256": x["clip_sha256"], "approved_by": "human"})
        return "clips/%s.mp4" % x["key"]

    def clips_json(self, edit):
        p = os.path.join(self.vdir, "clips", "clips.json")
        with open(p) as f:
            data = json.load(f)
        edit(data["clips"][self.key()]["picked_from"])
        with open(p, "w") as f:
            json.dump(data, f)

    def test_credit_needs_this_model(self):
        clip = self.picked()
        self.assertEqual(clips.picked_model(self.vdir, self.key()), "a" * 40)
        self.assertEqual(self.preview(clip)[0], 0, self.err)
        self.clips_json(lambda pf: pf.update(model="e" * 40))
        self.assertEqual(self.preview(clip)[0], 1)
        self.assertIn("model revision eeeeeeeeeeee", self.err)
        self.clips_json(lambda pf: pf.pop("model"))
        self.assertEqual(self.preview(clip)[0], 1)
        self.assertIn("unknown model revision", self.err)

    def test_board_and_status_compare_like_the_commit(self):
        """review MAJOR 2: a picked clip made with another model revision than the consent record names is not
        recorded at board and in clip-status — the video commit's comparison (clips.model_problem)."""
        self.themed()
        self.credit_draft()
        self.assertEqual(self.credit(), 0, self.err)
        clip = self.picked()
        code, lines, h = self.preview(clip)
        self.assertEqual(code, 0, self.err)
        self.assertEqual(self.credit(lines, h, path=clip), 0, self.err)
        self.assertEqual(self.check_board(), 0, self.out)
        self.assertEqual(self.state("clip-status", "v1"), 0, self.err)
        k8 = self.key()[:8]
        for edit, made in ((lambda pf: pf.update(model="e" * 40), "eeeeeeeeeeee"),
                           (lambda pf: pf.pop("model"), "an unknown model revision")):
            self.clips_json(edit)
            why = "made with %s, the consent names %s" % (made, "a" * 12)
            self.assertEqual(self.check_board(), 1)
            self.assertIn("clip %s (exit.1): %s (%s)" % (k8, clips.OTHER_MODEL, why), self.out)
            self.assertEqual(self.state("clip-status", "v1"), 1)
            self.assertIn("clip %s need-pick" % k8, self.out)
            self.assertIn("%s (%s)" % (clips.OTHER_MODEL, why), self.out)
            self.assertEqual(approvals.consent_problem(self.vdir, store.read_state(self.vdir)),
                             "clip %s was %s — /std board" % (k8, why))
            self.clips_json(lambda pf: pf.update(model="a" * 40))
        self.assertEqual(self.check_board(), 0, self.out)

    def test_keep_is_not_offered_for_another_revision(self):
        """review round 2 MINOR C: a pick made with another model revision is neither offered nor taken as keep."""
        self.picked()
        k8 = self.key()[:8]
        self.assertEqual(self.state("clip-pick-preview", "v1", k8), 0, self.err)
        self.assertIn("그대로 v1 r0-1", self.out)
        self.clips_json(lambda pf: pf.update(model="e" * 40))
        self.assertEqual(self.state("clip-pick-preview", "v1", k8), 0, self.err)
        out = self.out.splitlines()
        h = [l.split()[1] for l in out if l.startswith("hash12 ")][0]
        self.assertNotIn("그대로", [l for l in out if l.startswith("options: ")][0])
        self.assertEqual(self.state("clip-pick", "v1", k8, "keep", "--expect", h), 1)
        self.assertIn("the picked clip was made with eeeeeeeeeeee, the consent names %s — redo it or keep the "
                      "fallback" % ("a" * 12), self.err)

    def test_pick_preview_leaves_out_another_revision(self):
        script = os.path.join(self.vdir, "script.ko.md")
        self.assertEqual(self.fake("clip", "build", script, "--no-open").returncode, 0)
        k = self.key()
        p = os.path.join(self.vdir, "clips", ".work", "%s-r0-1.json" % k)
        with open(p) as f:
            rec = json.load(f)
        self.assertEqual(rec["model"], "a" * 40)
        rec["model"] = "e" * 40
        with open(p, "w") as f:
            json.dump(rec, f)
        p2 = os.path.join(self.vdir, "clips", ".work", "%s-r0-2.json" % k)
        with open(p2) as f:
            rec2 = json.load(f)
        rec2.pop("model")
        with open(p2, "w") as f:
            json.dump(rec2, f)
        self.assertEqual(self.state("clip-pick-preview", "v1", k[:8]), 0, self.err)
        self.assertIn("후보 r0-1: 다른 모델 revision(eeeeeeeeeeee)으로 만듦 — 고를 수 없음(다시 만들기 또는 대체 유지)", self.out)
        self.assertIn("후보 r0-2: 다른 모델 revision(모름)으로 만듦", self.out)
        opts = [l for l in self.out.splitlines() if l.startswith("options: ")][0]
        self.assertNotIn("고르기", opts)
        h = [l.split()[1] for l in self.out.splitlines() if l.startswith("hash12 ")][0]
        self.assertEqual(self.state("clip-pick", "v1", k[:8], "r0-1", "--expect", h), 1)
        self.assertIn("another model revision", self.err)


# ---------------------------------------------------------------- step 4: the checks and the tuples

HEAD = "---\ntitle: t\nlang: ko\n---\n\n# 하나 {#one}\n\n문장입니다.\n\n"
OK = ("ok", None)


def gen(prompt, extra="fallback=a.png"):
    return '::video{gen="%s" %s}' % (prompt, extra)


class GenRules2(unittest.TestCase):
    def problems(self, body):
        return ccheck.video_problems(HEAD + body + "\n", consent=OK)

    def test_the_prompt(self):
        self.assertEqual(self.problems(gen("a" * clips.PROMPT_MAX)), [])
        self.assertIn("at most 400 characters (it has 401)", self.problems(gen("a" * 401))[0])
        for bad in ("새벽 거리", "caf\u00e9 at dawn", "tab\there", ""):
            got = self.problems(gen(bad))
            self.assertTrue(any("English text in plain ASCII" in g for g in got), (bad, got))

    def test_end_of_question_is_refused(self):
        """review MINOR 4: a prompt with the block's last words is refused, not shown cut (① shows what s2v makes)."""
        for bad in ("a quiet street, end of question, dawn", "END  OF   Question at dusk"):
            got = self.problems(gen(bad))
            self.assertEqual(len(got), 1, got)
            self.assertIn('the words "end of question"', got[0])
        self.assertEqual(self.problems(gen("the end of a question mark")), [])

    def test_one_per_scene(self):
        two = gen("rain on a window") + "\n\n" + gen("a slow pan over hills")
        got = self.problems(two)
        self.assertEqual(got, ["scene 1 — more than one generated video in a scene (at most one per scene)"])
        apart = gen("rain on a window") + "\n\n# 둘 {#two}\n\n문장.\n\n" + gen("a slow pan over hills")
        self.assertEqual(self.problems(apart), [])
        three = two + "\n\n" + gen("a third one")
        self.assertEqual(len(self.problems(three)), 1)

    def test_off_wording_is_unchanged(self):
        with mock.patch.object(clips, "CONSENT_COMMAND", False):  # the switch off: 0.2.9's wording
            got = ccheck.video_problems(HEAD + gen("새벽") + "\n")
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].endswith(clips.OFF_WHY))

    def test_translation_keeps_the_keys(self):
        def ins(*keys):
            return {"clips": [{"clip_id": "c%d" % i, "key": k, "outputs": ["youtube"], "fallback": "f%d.png" % i}
                              for i, k in enumerate(keys)]}
        self.assertIsNone(clips.translation_problem(ins(K1, K2), ins(K1, K2)))
        same_keys = ins(K1, K2)
        same_keys["clips"][0]["fallback"] = "other.png"  # fallback= is not in the key
        self.assertIsNone(clips.translation_problem(same_keys, ins(K1, K2)))
        for mine in (ins(K2, K1), ins(K1), ins(K1, K2, "3" * 16), ins()):
            self.assertIn("a translation keeps every `::video{gen=…}` line", clips.translation_problem(mine, ins(K1, K2)))
        self.assertIsNone(clips.translation_problem({}, ins(K1)))  # an inspect without clips: s2v's check says so

    def test_translation_problems_reads_the_source_script(self):
        class P(object):
            def __init__(self, by_lang):
                self.by_lang, self.calls = by_lang, []

            def inspect(self, ctx):
                self.calls.append(ctx["script"])
                return self.by_lang[os.path.basename(ctx["script"])]
        one = {"clips": [{"clip_id": "a", "key": K1, "outputs": ["youtube"]}]}
        st = {"source_lang": "ko"}
        p = P({"script.ko.md": one})
        self.assertEqual(clips.translation_problems("/v", st, "ko", {"script": "/v/script.ko.md"}, p, one), [])
        self.assertEqual(p.calls, [])
        self.assertEqual(clips.translation_problems("/v", st, "en", {"script": "/v/script.en.md"}, p, one), [])
        self.assertEqual(p.calls, ["/v/script.ko.md"])
        got = clips.translation_problems("/v", st, "en", {"script": "/v/script.en.md"}, p, {"clips": []})
        self.assertEqual(len(got), 1)
        P.inspect = lambda self, ctx: (_ for _ in ()).throw(ValueError("no script"))
        self.assertIn("cannot be read", clips.translation_problems("/v", st, "en", {}, p, one)[0])


def spec_entry(**over):
    e = {"clip_id": "exit.1", "key": K1, "prompt_sha256": "p" * 64, "from": None, "from_sha256": None,
         "fallback": "a.png", "takes": 2, "outputs": ["youtube"], "scene": "exit", "line": 9, "seconds": 5,
         "state": "fallback", "round": 0, "candidates": []}
    e.update(over)
    return e


class ClipsSpec(unittest.TestCase):
    def test_spec_of(self):
        self.assertIsNone(clips.spec_of({"clips": []}))
        self.assertIsNone(clips.spec_of({}))
        self.assertIsNone(clips.spec_of({"clips": [spec_entry(outputs=[])]}))  # no output shows it
        base = clips.spec_of({"clips": [spec_entry()]})
        self.assertTrue(base)
        for over in ({"key": K2}, {"prompt_sha256": "q" * 64}, {"from": "b.png"}, {"from_sha256": "f" * 64},
                     {"fallback": "b.png"}, {"takes": 1}, {"clip_id": "exit.2"}):
            self.assertNotEqual(clips.spec_of({"clips": [spec_entry(**over)]}), base, over)
        for over in ({"line": 12}, {"state": "picked"}, {"round": 1}, {"candidates": [{"name": "r0-1"}]},
                     {"outputs": ["youtube", "shorts"]}):
            self.assertEqual(clips.spec_of({"clips": [spec_entry(**over)]}), base, over)
        two = clips.spec_of({"clips": [spec_entry(), spec_entry(clip_id="a.1", key=K2)]})
        self.assertEqual(two, clips.spec_of({"clips": [spec_entry(clip_id="a.1", key=K2), spec_entry()]}))

    def test_tuple_router_and_tables(self):
        c = F.current()
        self.assertNotIn("clips_spec", tuples.tuple_for("1", c))
        c["clips_spec"] = "s1"
        self.assertEqual(tuples.tuple_for("1", c)["clips_spec"], "s1")
        self.assertNotIn("clips_spec", tuples.tuple_for("3", c, output="youtube"))
        self.assertEqual((tuples.OWNER["clips_spec"], router.OWN_TABLE["clips_spec"],
                          schema.FIELD_PRODUCER["clips_spec"]), ("1", "verify", "script"))
        s = F.state()
        F.approve_all(s, F.current(), upto="2")
        s["langs"]["ko"]["approved"]["1"]["tuple"]["clips_spec"] = "s1"
        self.assertEqual(router.decide(s, "ko", c).redo["stage"], "board")
        self.assertEqual(router.decide(s, "ko", F.changed(c, clips_spec="s2")).redo["stage"], "verify")
        gone = dict(c)
        del gone["clips_spec"]
        self.assertEqual(router.decide(s, "ko", gone).redo["stage"], "verify")

    def test_board_fails_at_once(self):
        from stdo import board
        s = F.state()
        F.approve_all(s, F.current(), upto="2")
        self.assertEqual(board.spec_problems(s, "ko", F.current()), [])
        self.assertEqual(board.spec_problems(s, "ko", dict(F.current(), clips_spec="s1")), [board.SPEC_CHANGED])
        s["langs"]["ko"]["approved"]["1"]["tuple"]["clips_spec"] = "s1"
        self.assertEqual(board.spec_problems(s, "ko", dict(F.current(), clips_spec="s1")), [])
        self.assertEqual(board.spec_problems(F.state(), "ko", {}), [])  # no ① yet


class ClipConsentTuple(StudioTestCase):
    def setUp(self):
        super().setUp()
        on(self)
        self.repo = helpers.make_repo(self.tmp, s2v=FAKE_ROOT)

    def test_collect_tuple_router(self):
        ins = {"clips": [spec_entry(outputs=["youtube"])]}
        ctx = {"repo": self.repo}
        self.assertEqual(collect.clip_consent(ctx, {"clips": []}, ["youtube"]), {})
        self.assertEqual(collect.clip_consent(ctx, ins, ["youtube", "shorts"]), {"youtube": "off"})
        rec = write_consent(self.repo)
        self.assertEqual(collect.clip_consent(ctx, ins, ["youtube", "shorts"]), {"youtube": rec["preview_h12"]})
        with mock.patch.object(clips, "lock_from_file", side_effect=AssertionError("the lock is not read")):
            collect.clip_consent(ctx, ins, ["youtube"])
        c = dict(F.current(outputs=("youtube", "shorts")), clip_consent={"youtube": rec["preview_h12"]})
        self.assertEqual(tuples.tuple_for("3", c, output="youtube")["clip_consent"], rec["preview_h12"])
        self.assertEqual(tuples.tuple_for("4a", c, output="youtube")["clip_consent"], rec["preview_h12"])
        self.assertNotIn("clip_consent", tuples.tuple_for("3", c, output="shorts"))
        self.assertNotIn("clip_consent", tuples.tuple_for("2", c))
        self.assertNotIn("clip_consent", tuples.tuple_for("1", c))
        self.assertEqual((tuples.OWNER["clip_consent"], router.OWN_TABLE["clip_consent"],
                          schema.FIELD_PRODUCER["clip_consent"]), ("3", "board", "board"))
        s = F.state()
        F.approve_all(s, F.current(), upto="3")
        s["langs"]["ko"]["approved"]["3"]["youtube"]["tuple"]["clip_consent"] = rec["preview_h12"]
        c = dict(F.current(), clip_consent={"youtube": rec["preview_h12"]})
        self.assertEqual(router.decide(s, "ko", c).redo["stage"], "render")
        for other in ("off", "0" * 12):
            self.assertEqual(router.decide(s, "ko", dict(c, clip_consent={"youtube": other})).redo["stage"], "board")


class CheckInputs(StudioTestCase):
    def setUp(self):
        super().setUp()
        on(self)
        self.repo = helpers.make_repo(self.tmp, s2v=FAKE_ROOT)

    def value(self, cur, s2v=FAKE_ROOT):
        ctx = {"repo": self.repo, "vdir": os.path.join(self.repo, "studio", "videos", "v1"), "studio_root": "studio",
               "script": "/none.md", "s2v_path": s2v}
        return stagechecks.RESOLVERS["clip_consent_lock"](stagechecks.Inputs(ctx, {"video": "v1"}, "ko", None, cur))

    def test_resolver(self):
        self.assertEqual(self.value({"clips": []}), [])
        for stage in ("script", "verify", "board"):
            self.assertIn("clip_consent_lock", stagechecks.spec(stage)["inputs"])
        self.assertIn("clips_spec", stagechecks.spec("board")["inputs"])
        cur = {"clips": [{"key": K1}]}
        off = self.value(cur)
        write_consent(self.repo)
        ok = self.value(cur)
        self.assertNotEqual(off, ok)
        copy = helpers.fake_s2v_copy(self.tmp, {"revision": "e" * 40})
        self.assertNotEqual(self.value(cur, copy), ok)
        self.assertEqual(self.value(cur), ok)
        self.assertEqual(stagechecks.RESOLVERS["clips_spec"](
            stagechecks.Inputs({"repo": self.repo}, {}, "ko", None, {"clips_spec": "s1"})), [("clips:spec", "s1")])
        self.assertEqual(stagechecks.RESOLVERS["clips_spec"](stagechecks.Inputs({"repo": self.repo}, {}, "ko")), [])


class CommittedConsent(StudioTestCase):
    def setUp(self):
        super().setUp()
        on(self)
        self.repo = helpers.make_repo(self.tmp, s2v="/abs/none")
        self.vdir = os.path.join(self.repo, "studio", "videos", "v1")
        os.makedirs(os.path.join(self.vdir, "clips"))
        self.state = {"clips": {K1: {"choice": "pick", "approved_by": "human"}}}

    def picked(self, model="a" * 40):
        pf = {"round": 0, "n": 1}
        if model is not None:
            pf["model"] = model
        with open(os.path.join(self.vdir, "clips", "clips.json"), "w") as f:
            json.dump({"version": 1, "clips": {K1: {"pick": "r0-1", "round": 0, "picked_from": pf}}}, f)

    def test_light_check_part(self):
        why = approvals.consent_problem
        self.picked()
        self.assertEqual(why(self.vdir, {"clips": {K1: {"choice": "fallback"}}}), None)
        self.assertEqual(why(self.vdir, {}), None)
        self.assertEqual(why(self.vdir, self.state), "AI video consent is off — /std config")
        rec = write_consent(self.repo)
        with mock.patch.object(clips, "lock_from_file", side_effect=AssertionError("no lock")), \
                mock.patch("subprocess.run", side_effect=AssertionError("no s2v")):
            self.assertIsNone(why(self.vdir, self.state))  # machine.json names no s2v: not looked at
        self.picked("e" * 40)
        self.assertEqual(why(self.vdir, self.state), "clip %s was made with %s, the consent names %s — /std board"
                         % (K1[:8], "e" * 12, "a" * 12))
        self.picked(None)
        self.assertIn("an unknown model revision", why(self.vdir, self.state))
        self.picked()
        write_consent(self.repo, dict(FAKE_LOCK, license_sha256="d" * 64))
        self.assertIn("this Studio does not know the consented license (sha dddddddddddd) — update Studio",
                      why(self.vdir, self.state))
        rec["terms"] = 0
        rec["preview_h12"] = "0" * 12
        p = os.path.join(self.repo, ".claude", "studio", "config.json")
        with open(p) as f:
            cfg = json.load(f)
        cfg["video_generation"] = {"consent": rec}
        with open(p, "w") as f:
            json.dump(cfg, f)
        self.assertIn("another version of Studio's conditions", why(self.vdir, self.state))
        cfg["video_generation"] = "off"
        with open(p, "w") as f:
            json.dump(cfg, f)
        self.assertEqual(why(self.vdir, self.state), "AI video consent is off — /std config")

    def test_off_in_this_version(self):
        self.picked()
        write_consent(self.repo)
        with mock.patch.object(clips, "CONSENT_COMMAND", False):
            self.assertIn(clips.OFF_WHY, approvals.consent_problem(self.vdir, self.state))


class WriterLine(FlowCase):
    def next_script(self, *extra):
        code = self.state("next", "v1", "--enter", "script", *extra)
        return code, self.out

    def test_no_record_keeps_the_output(self):
        self.to_brief()
        self.providers.clip_status = lambda ctx: self.fail("clip status is not called without a record")
        code, out = self.next_script()
        self.assertEqual(code, 0, self.err)
        self.assertNotIn("clips:", out)
        code, out = self.next_script("--json")
        self.assertNotIn("clips", json.loads(out))

    def test_values(self):
        on(self)
        self.to_brief()
        status = {"ready": False, "platform_ok": True, "ram_ok": True, "ram_gb": 64, "lock": dict(FAKE_LOCK),
                  "model_set_up": False}
        self.providers.clip_status = lambda ctx: dict(status)
        write_consent(self.repo)
        self.assertIn("\nclips: on\n", self.next_script()[1])
        self.assertEqual(json.loads(self.next_script("--json")[1])["clips"], "on")
        status.update(ram_ok=False, ram_gb=16)
        self.assertIn("\nclips: no-machine — this Mac has 16 GB of memory", self.next_script()[1])
        self.providers.clip_status = lambda ctx: (_ for _ in ()).throw(collect.CollectError("x"))
        self.assertIn("\nclips: unknown — s2v clip status failed\n", self.next_script()[1])
        self.providers.clip_status = lambda ctx: self.fail("clip status is called only when the consent is ok")
        machine.write(self.repo, helpers.fake_s2v_copy(self.tmp, {"license_url": "https://example.invalid/2"}))
        out = self.next_script()[1]
        self.assertIn("\nclips: off — ", out)
        self.assertIn("license_url", out)


# ---------------------------------------------------------------- step 5: verify's clips and the gate lines

def ins_clip(cid="exit.1", key=K1, prompt="Rain on a window, slow dolly in", outputs=("youtube",), state="fallback",
             frm=None):
    import hashlib
    return {"clip_id": cid, "key": key, "prompt": prompt, "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "from": frm, "outputs": list(outputs), "state": state}


class VerifyClips(unittest.TestCase):
    def test_verdicts(self):
        x = ins_clip()
        ins = {"clips": [x]}
        ok = {"clips": [{"clip_id": x["clip_id"], "prompt_sha256": x["prompt_sha256"], "verdict": "ok", "note": ""}]}
        self.assertEqual(ccheck.clip_verdict_problems(ok, ins), [])
        self.assertEqual(ccheck.clip_verdict_problems({}, {"clips": []}), [])
        self.assertIn("no verdict in the draft", ccheck.clip_verdict_problems({}, ins)[0])
        for over, why in (({"verdict": ""}, "verdict must be one of ok, misleading, forbidden"),
                          ({"verdict": "misleading", "note": "looks like the real airport"},
                           "clip exit.1 is misleading: looks like the real airport — back to the script"),
                          ({"verdict": "forbidden", "note": ""}, "a forbidden verdict needs a note"),
                          ({"note": "x" * 201}, "one line of at most 200 characters"),
                          ({"note": "a\nb"}, "one line"),
                          ({"prompt_sha256": "0" * 64}, "judged for another prompt — run --skeleton"),
                          ({"prompt": "Something else"}, "the draft's prompt is not the script's")):
            d = {"clips": [dict(ok["clips"][0], **over)]}
            got = ccheck.clip_verdict_problems(d, ins)
            self.assertEqual(len(got), 1, (over, got))
            self.assertIn(why, got[0])
        same = {"clips": [dict(ok["clips"][0], prompt=x["prompt"])]}
        self.assertEqual(ccheck.clip_verdict_problems(same, ins), [])
        hidden = {"clips": [ins_clip(outputs=())]}
        self.assertEqual(ccheck.clip_verdict_problems({}, hidden), [])

    def test_skeleton_keeps_a_verdict_for_the_same_prompt(self):
        x, y = ins_clip(), ins_clip("exit.2", K2, "Leaves sway in the wind", frm="a.png")
        new, kept = ccheck.clip_skeleton(None, {"clips": [x, y, dict(x)]})
        self.assertEqual((len(new), kept), (2, 0))
        self.assertEqual(set(new[0]), {"clip_id", "key", "prompt", "prompt_sha256", "from", "verdict", "note"})
        self.assertEqual((new[1]["from"], new[1]["verdict"]), ("a.png", ""))
        new[0].update(verdict="ok")
        new[1].update(verdict="misleading", note="n")
        z = ins_clip("exit.2", K2, "Leaves fall slowly")
        again, kept = ccheck.clip_skeleton(new, {"clips": [x, z]})
        self.assertEqual(kept, 1)
        self.assertEqual([e["verdict"] for e in again], ["ok", ""])

    def test_files_and_lines(self):
        long = "A" * 400
        x = ins_clip(prompt=long)
        ins = {"clips": [x]}
        draft = {"sentences": [], "clips": [{"clip_id": "exit.1", "prompt_sha256": x["prompt_sha256"], "verdict": "ok",
                                             "note": "", "prompt": long}]}
        v = ccheck.verify_json({"video": "v1"}, "ko", draft, {}, ins)
        self.assertEqual(v["clips"], [{"clip_id": "exit.1", "prompt_sha256": x["prompt_sha256"], "verdict": "ok",
                                       "note": ""}])
        self.assertNotIn("clips", ccheck.verify_json({"video": "v1"}, "ko", {"sentences": []}, {}, {"clips": []}))
        md = ccheck.verify_md(v, ins)
        self.assertIn("## AI clips", md)
        self.assertIn('1. exit.1 [ok] "%s"' % long, md)
        self.assertNotIn("## AI clips", ccheck.verify_md(dict(v, clips=None), ins))
        self.assertEqual(ccheck.sanitize_prompt(long + "B"), long)
        self.assertEqual(ccheck.sanitize_prompt("a\n b\x07 end of question c"), "a b c")
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        os.makedirs(os.path.join(tmp, "work", "ko"))
        from stdo.state import gates, store
        with self.assertRaises(store.Refused):
            gates.clip_lines(tmp, "ko", ins)  # no verify.json
        with open(os.path.join(tmp, "work", "ko", "verify.json"), "w") as f:
            json.dump(v, f)
        self.assertEqual(gates.clip_lines(tmp, "ko", ins), ['AI 클립 exit.1: "%s" — 판정: ok' % long])
        self.assertEqual(gates.clip_lines(tmp, "ko", {"clips": []}), [])
        draft["clips"][0]["prompt"] = "a swapped text"  # the line is inspect's prompt, whatever the files say
        with open(os.path.join(tmp, "work", "ko", "verify.json"), "w") as f:
            json.dump(dict(v, clips=[dict(v["clips"][0], prompt="a swapped text")]), f)
        self.assertEqual(gates.clip_lines(tmp, "ko", ins), ['AI 클립 exit.1: "%s" — 판정: ok' % long])
        other = {"clips": [ins_clip(prompt="Another prompt")]}
        with self.assertRaises(store.Refused) as e:
            gates.clip_lines(tmp, "ko", other)
        self.assertIn("verify again", str(e.exception))


class Gate3Lines(unittest.TestCase):
    def test_lines(self):
        from stdo.state import gates
        self.assertEqual(gates.clip_lines3({"clips": [ins_clip()]}, "youtube"), [])
        ins = {"clips": [ins_clip(state="picked"), ins_clip("exit.2", state="picked"),
                         ins_clip("b.1", K2, state="picked", outputs=("shorts",))]}
        self.assertEqual(gates.clip_lines3(ins, "youtube"), ["AI 클립 ③: clips/%s.mp4 · exit.1, exit.2" % K1,
                                                             gates.CLIP_STILL])
        self.assertEqual(gates.clip_lines3(ins, "shorts"), ["AI 클립 ③: clips/%s.mp4 · b.1" % K2, gates.CLIP_STILL])
        self.assertEqual(gates.clip_lines3(None, "youtube"), [])


class VerifyClipsFlow(GenBoardCase):
    def test_verify_files_and_the_one_line(self):
        x = self.ins()["clips"][0]
        with open(os.path.join(self.w, "verify.json")) as f:
            v = json.load(f)
        self.assertEqual(v["clips"][0]["verdict"], "ok")
        with open(os.path.join(self.w, "verify.md")) as f:
            self.assertIn('[ok] "%s"' % x["prompt"], f.read())
        st = store.read_state(self.vdir)
        line = 'AI 클립 %s: "%s" — 판정: ok' % (x["clip_id"], x["prompt"])
        self.assertIn(line, st["langs"]["ko"]["shown"]["1"]["-"]["lines"])


# ---------------------------------------------------------------- step 6: ④b's AI line, the templates

class Gate4bLine(unittest.TestCase):
    def setUp(self):
        self.vdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.vdir)
        os.makedirs(os.path.join(self.vdir, "work", "ko"))

    def credits(self, n_ai):
        items = [{"path": "assets/a.png", "license": "own work"}]
        items += [{"path": "clips/%s.mp4" % (str(i) * 16), "ai_generated": {"model": "m"}} for i in range(n_ai)]
        with open(os.path.join(self.vdir, "CREDITS.yaml"), "w") as f:
            json.dump({"schema": 1, "items": items}, f)

    def test_line(self):
        from stdo.distribute import factcheck, gate4b
        written = []
        facts = ["근거: \"f%d\" ← \"e\"" % i for i in range(3)]
        with mock.patch.object(factcheck, "fact_lines", return_value=list(facts)):
            self.assertEqual(gate4b.lines(self.vdir, "ko", "youtube", lambda p, t: written.append(p)), facts)
            self.credits(0)
            self.assertEqual(gate4b.lines(self.vdir, "ko", "youtube", lambda p, t: written.append(p)), facts)
            self.credits(2)
            got = gate4b.lines(self.vdir, "ko", "youtube", lambda p, t: written.append(p))
        self.assertEqual(got, facts + ["AI 클립: 2개 — 설명란에 AI 고지 줄, 업로드 때 플랫폼의 AI 생성(합성) 콘텐츠 고지 "
                                       "설정을 확인"])
        many = ["근거: \"%s\" ← \"%s\"" % ("f" * 150, "e" * 150)] * 40
        with mock.patch.object(factcheck, "fact_lines", return_value=many):
            got = gate4b.lines(self.vdir, "ko", "youtube", lambda p, t: written.append(p))
        self.assertEqual(len(got), 2, got)
        self.assertTrue(got[0].startswith("④b 근거 목록 파일: "))
        self.assertTrue(got[1].startswith("AI 클립: 2개"))
        self.assertTrue(written)


class Templates(unittest.TestCase):
    def read(self, rel):
        with open(os.path.join(helpers.PLUGIN, "skills", "std", rel), encoding="utf-8") as f:
            return f.read()

    def test_texts(self):
        w = self.read("templates/agents/std-writer.md")
        self.assertIn("only when `next … --enter script` printed `clips: on`", w)
        self.assertNotIn("Never write `::video`", w)
        self.assertIn("## Generated clips", self.read("templates/guides/script.md"))
        self.assertIn("## Generated clips", self.read("templates/agents/std-fact-checker.md"))
        self.assertIn("AI clips", self.read("templates/agents/std-auditor.md"))
        self.assertIn("Keep every `::video{gen=…}` line exactly as it is", self.read("templates/agents/std-translator.md"))
        self.assertIn("only `fit=`", self.read("templates/agents/std-visual-director.md"))
        for p in ("youtube", "youtube-shorts"):
            self.assertIn("Attachment A item 5", self.read("templates/platforms/%s.md" % p))
        self.assertIn("## AI clips", self.read("templates/platforms/internal.md"))


# ---------------------------------------------------------------- step 7: in a child process, the constant on

class TurnedOnLock(StudioTestCase):
    def setUp(self):
        super().setUp()
        self.repo = helpers.make_repo(self.tmp, s2v=FAKE_ROOT)
        machine.write(self.repo, FAKE_ROOT)
        self.sd = os.path.join(self.tmp, "gen-state")
        os.makedirs(self.sd)
        self.scen = os.path.join(self.tmp, "scenario.json")
        with open(self.scen, "w") as f:
            f.write("{}")
        self.log = os.path.join(self.tmp, "calls.log")

    def lock(self, *args, cwd=None):
        env = dict(os.environ, S2V_STATE_DIR=self.sd, STUDIO_TEST_FAKE_S2V_SCENARIO=self.scen,
                   NODE_OPTIONS="--no-warnings", NODE_PATH="/nonexistent")
        r = subprocess.run([sys.executable, "-B", os.path.join(helpers.SCRIPTS, "lock.py"), "run", "--kind", "gen",
                            "--"] + list(args), cwd=cwd or self.repo, env=env, capture_output=True, text=True,
                           timeout=60)
        return r.returncode, r.stderr

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(l) for l in f if l.strip()]

    def test_form_consent_and_environment(self):
        self.assertTrue(clips.CONSENT_COMMAND)
        code, err = self.lock("s2v", "clip", "build", "x.md")
        self.assertEqual(code, 2, err)
        self.assertIn("not `node <s2v main.js> clip build …`", err)
        code, err = self.lock("node", "--no-warnings", MAIN, "clip", "build", "x.md")
        self.assertEqual(code, 2, err)
        code, err = self.lock("node", MAIN, "clip", "build", "x.md")
        self.assertEqual((code, clips.NO_CONSENT in err), (3, True), err)
        self.assertEqual(os.listdir(self.sd), [])  # no lock file was taken
        self.assertEqual(self.calls(), [])
        self.lock("node", MAIN, "character", "create", "a")  # no consent needed: the child runs, with node's env
        self.assertEqual(self.calls()[-1]["node_env"], {"NODE_OPTIONS": "--no-warnings", "NODE_PATH": "/nonexistent"})
        write_consent(self.repo)
        self.lock("node", MAIN, "clip", "build", "x.md")
        self.assertEqual(self.calls()[-1]["argv"][:2], ["clip", "build"])
        self.assertEqual(self.calls()[-1]["node_env"], {"NODE_OPTIONS": None, "NODE_PATH": None})
        code, err = self.lock("node", MAIN, "clip", "build", "x.md", cwd=os.path.dirname(MAIN))
        self.assertEqual(code, 2, err)
        machine.write(self.repo, helpers.fake_s2v_copy(self.tmp, {"license_url": "https://example.invalid/2"}))
        code, err = self.lock("node", os.path.join(self.tmp, "fake-s2v", "packages", "cli", "dist", "main.js"),
                              "clip", "build", "x.md")
        self.assertEqual(code, 3, err)
        self.assertIn("license_url", err)


# ---------------------------------------------------------------- end to end with the fake s2v (subprocesses)

from test_e2e_m1 import PY, FlowCase as E2EFlow, question_block  # noqa: E402
from test_m1e import E1, E2, S1, S2, SCRIPT, branded, cid, rendered  # noqa: E402
from test_m1h import COPY, FACT, NOTICE  # noqa: E402
from stdo import credits as credits_mod  # noqa: E402

E2E_IMG = "../../../docs/img/gate.png"
SETUP_E2E = "python3 %s " % os.path.join(helpers.SCRIPTS, "setup.py")
# two generated videos, one per scene after the title scene: a text-to-video with a fallback, an image-to-video
GEN_T2V = '::video{gen="Early morning airport hall, slow dolly forward" seconds=3 fallback=%s}' % E2E_IMG
GEN_I2V = '::video{gen="The departure gate sign glows softly, gentle push in" seconds=3 from=%s}' % E2E_IMG
S3 = "심사가 끝나면 탑승구로 갑니다."


def gen_e2e_script(text):
    text = text.replace("::image{", GEN_T2V + "\n\n::image{", 1)
    return text.rstrip("\n") + "\n\n# 탑승 {#gate}\n\n%s\n\n%s\n" % (S3, GEN_I2V)


class GenE2ECase(E2EFlow):
    """The M1 end-to-end flow (real guard.py, the copied scripts as processes, the fake s2v) with the repository's
    consent and two generated videos; the person's answers in the transcript."""

    def fake(self, *args):
        return subprocess.run(["node", MAIN] + list(args), capture_output=True, text=True, cwd=self.repo,
                              env=dict(self.env, STUDIO_TEST_FAKE_S2V_SCENARIO=self.scen))

    def ins(self):
        return json.loads(self.fake("inspect", os.path.join(self.vdir, "script.ko.md"), "--json").stdout)

    def calls(self):
        p = os.path.join(os.path.dirname(self.scen), "calls.log")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [json.loads(l) for l in f if l.strip()]

    def builds(self):
        return [c for c in self.calls() if c["argv"][:2] == ["clip", "build"] and "--dry-run" not in c["argv"]]

    def clear_calls(self):
        p = os.path.join(os.path.dirname(self.scen), "calls.log")
        if os.path.exists(p):
            os.remove(p)

    # ---- the consent (setup.py, the person's answer) ----
    def consent(self):
        r = self.do(SETUP_E2E + "config video-consent-preview")
        p = json.loads(r.out)
        self.s.ask("\n".join(p["question"][1:-1]), [p["label"], "아니"], p["label"])
        self.do(SETUP_E2E + "config video-consent --expect %s" % p["h12"])
        return p["h12"]

    def consent_off(self):
        r = self.do(SETUP_E2E + "config preview video_generation off")
        p = json.loads(r.out)
        self.s.ask("%s · hash %s" % (p["line"], p["h12"]), [p["label"], "아니"], p["label"])
        self.do(SETUP_E2E + "config set video_generation off --expect %s" % p["h12"])

    def prepare(self):
        self.consent()
        super().prepare()  # the harness commit carries the consent

    # ---- source → ① with the two generated videos ----
    def source_to_one(self):
        self.prepare()
        self.do(PY + "state.py begin v1 --source docs/airport.md --kind youtube")
        self.do(PY + "state.py record-source v1")
        self.do(PY + "resolve_assets.py v1")
        self.write("studio/videos/v1/work/source.md", (
            "# Source\n\n## Claims\n- %s: the counter first\n  > %s\n- %s: then passport control\n  > %s\n\n"
            "<!-- studio:images -->\n```json\n{\"img-01\": {\"class\": \"diagram\", \"reason\": \"own\"}}\n```\n"
            "<!-- /studio:images -->\n") % (cid(E1), E1, cid(E2), E2))
        self.do(PY + "check_scope.py v1")
        self.do(PY + "state.py record-source v1")
        self.write("studio/videos/v1/work/brief.json", json.dumps({
            "claims": [cid(E1), cid(E2)], "roles": [{"name": "narrator"}], "outputs": ["youtube"],
            "platforms": {"youtube": ["youtube"]}}))
        self.do(PY + "state.py record-brief v1 --from work/brief.json")
        r = self.do(PY + "state.py next v1 --enter script")
        self.assertIn("clips: on", r.out)
        self.write("studio/videos/v1/script.ko.md",
                   gen_e2e_script(SCRIPT % {"s1": S1, "s2": S2, "max": 600, "target": 9}))
        self.write("studio/videos/v1/work/ko/claims-map.json", json.dumps({
            "claims": {cid(E1): {"excerpt": E1, "sentences": [S1, "空港(くうこう)", "공항"]},
                       cid(E2): {"excerpt": E2, "sentences": [S2, "출국", S3, "탑승"]}},
            "excerpts": [E1, E2], "copy_excerpts": {}}, ensure_ascii=False))
        self.do(PY + "check_claims.py v1 --narration")
        self.do(PY + "state.py stage-done v1 script")
        clips_v = [{"clip_id": x["clip_id"], "prompt_sha256": x["prompt_sha256"], "verdict": "ok", "note": ""}
                   for x in self.ins()["clips"]]
        self.assertEqual(len(clips_v), 2)
        self.write("studio/videos/v1/work/ko/verify.draft.json", json.dumps({"sentences": [
            {"text": S1, "kind": "fact", "verdict": "supported", "claims": [cid(E1)], "excerpts": [E1]},
            {"text": "空港(くうこう)", "kind": "fact", "verdict": "supported", "claims": [cid(E1)], "excerpts": [E1]},
            {"text": S2, "kind": "fact", "verdict": "supported", "claims": [cid(E2)], "excerpts": [E2]},
            {"text": "출국", "kind": "fact", "verdict": "supported", "claims": [cid(E2)], "excerpts": [E2]},
            {"text": S3, "kind": "fact", "verdict": "supported", "claims": [cid(E2)], "excerpts": [E2]},
            {"text": "탑승", "kind": "fact", "verdict": "supported", "claims": [cid(E2)], "excerpts": [E2]}]
            + rendered(), "clips": clips_v}, ensure_ascii=False))
        self.do(PY + "check_claims.py v1")
        self.do(PY + "state.py stage-done v1 verify")
        r = self.do(PY + "state.py shown v1 1")
        self.one_block = question_block(r.out)
        self.gate("1", "① 대본 — studio/videos/v1/script.ko.md")

    # ---- board: the clip step, the credits ----
    def status(self, code=1):
        r = self.do(PY + "state.py clip-status v1", code=code)
        return r.out

    def build(self):
        out = self.status()
        cmd = re.search(r"^command: (.+)$", out, re.M).group(1)
        self.assertIn("studio-run: yes", out)
        return self.do(PY + "lock.py run --kind gen -- " + cmd)

    def pick(self, key, want):
        """clip-pick-preview → the block and options → the person's choice (the first option starting with `want`)
        → clip-pick."""
        r = self.do(PY + "state.py clip-pick-preview v1 %s" % key[:8])
        h = re.search(r"^hash12 ([0-9a-f]{12})$", r.out, re.M).group(1)
        opts = re.search(r"^options: (.+)$", r.out, re.M).group(1).split(" | ")
        label = [o for o in opts if o.startswith(want)][0]
        self.s.ask(question_block(r.out), opts, label)
        choice = {"고르기": None, "다시 만들기": "redo", "대체 유지": "fallback", "그대로": "keep"}[want] or label.split()[2]
        self.do(PY + "state.py clip-pick v1 %s %s --expect %s" % (key[:8], choice, h))
        return label

    def credit_of(self, path):
        r = self.do(PY + "state.py credit-preview v1 %s" % path)
        h = re.search(r"label 출처 v1 ([0-9a-f]{12})", r.out).group(1)
        label = "출처 v1 %s" % h
        block = question_block(r.out)
        self.assertTrue(block.startswith("[v1] 출처 — %s · hash %s" % (path, h)), block)
        self.s.ask(block, [label, "고칠 곳이 있다"], label)
        return self.do(PY + "state.py credit v1 %s --expect %s" % (path, h)), block

    def clip_step(self):
        out = self.status()
        self.assertEqual(len(re.findall(r"^clip [0-9a-f]{8} need-build", out, re.M)), 2, out)
        self.build()
        out = self.status()
        self.assertEqual(len(re.findall(r"^clip [0-9a-f]{8} need-pick", out, re.M)), 2, out)
        a, b = [x["key"] for x in self.ins()["clips"]]
        self.pick(a, "고르기")
        self.pick(b, "다시 만들기")
        out = self.status()
        self.assertIn("clip %s need-build" % b[:8], out)
        self.build()
        self.assertIn("clip %s need-pick" % b[:8], self.status())
        self.pick(b, "고르기")
        self.assertIn("all recorded", self.status(code=0))
        return a, b

    def to_three(self):
        script = os.path.join(self.vdir, "script.ko.md")
        with open(script) as f:
            self.write("studio/videos/v1/script.ko.md", branded(f.read()))
        self.write("studio/videos/v1/CREDITS.draft.yaml", json.dumps({"schema": 1, "items": [{
            "path": E2E_IMG, "license": "own work", "credit_line": "the author", "floor": "public/-",
            "license_checked": True, "public_ok": True, "redistribute": True, "commercial": True}]}))
        self.do(PY + "state.py next v1 --enter board --output youtube")
        self.keys = self.clip_step()
        self.credit_of(E2E_IMG)
        r = self.do(PY + "check_assets.py v1 --output youtube", code=1)  # the picked clips have no entry yet
        for k in self.keys:
            self.assertIn("clips/%s.mp4 has no CREDITS entry" % k, r.out + r.err)
            _r, block = self.credit_of("clips/%s.mp4" % k)
            self.assertIn('floor="generated/ai"', block)
            self.assertIn('ai_generated.model="fake/ltx-model"', block)
        self.do(PY + "check_assets.py v1 --output youtube")
        self.do(PY + "state.py stage-done v1 board --output youtube")
        return self.three_gen()

    def three_gen(self):
        r = self.do(PY + "run_s2v.py snapshot v1 --output youtube")
        h3 = re.search(r"hash12 ([0-9a-f]{12})", r.out).group(1)
        self.three_block = question_block(r.out)
        self.do(PY + "state.py stage-done v1 visual-check --output youtube")
        label = "승인 v1 %s" % h3
        self.s.ask(self.three_block, [label, "고칠 곳이 있다"], label)
        self.do(PY + "state.py approve v1 3 --expect %s --output youtube" % h3)
        return h3

    def copy_text(self, ai=True):
        with open(os.path.join(self.repo, "studio", "out", "v1", "ko", "youtube.ko.chapters.txt")) as f:
            chapters = f.read().strip()
        credit = "the author" + ("\n" + credits_mod.AI_LINE["ko"] if ai else "")
        return COPY % {"chapters": chapters, "credit": credit, "notice": NOTICE, "fact": FACT}

    def copy(self, ai=True, code=0):
        self.write("studio/copy/v1/ko/youtube.md", self.copy_text(ai))
        self.write("studio/videos/v1/work/ko/copy-verify.youtube.json", json.dumps({"sentences": [
            {"text": FACT, "kind": "fact", "verdict": "supported", "excerpts": [E2]}]}, ensure_ascii=False))
        with open(os.path.join(self.w, "claims-map.json")) as f:
            cm = json.load(f)
        cm["copy_excerpts"] = {"youtube": [E2]}
        self.write("studio/videos/v1/work/ko/claims-map.json", json.dumps(cm, ensure_ascii=False))
        return self.do(PY + "validate_copy.py v1 --platform youtube", code=code)

    def to_four_b(self):
        self.render()
        self.gate("4a", "④a 최종 — studio/out/v1/ko/youtube.ko.mp4", ("--output", "youtube"))
        self.copy()
        self.do(PY + "state.py stage-done v1 copy --platform youtube")
        r = self.do(PY + "state.py shown v1 4b --platform youtube")
        self.four_b_block = question_block(r.out)
        self.gate("4b", "④b 배포용 글 — studio/copy/v1/ko/youtube.md", ("--platform", "youtube"))

    def commit_question(self):
        """check_commit.py --stage video → the person's answer (the commit itself is the caller's)."""
        r = self.do(PY + "check_commit.py --stage video v1")
        line = re.search(r"put this line in the question as it is:\n(.+)\n", r.out).group(1)
        label = line.split(" | ")[0]
        self.s.ask("[v1] 영상을 커밋할까요?\n%s" % line, [label, "아직"], label)
        return r

    def ask_commit_again(self, r):
        line = re.search(r"put this line in the question as it is:\n(.+)\n", r.out).group(1)
        label = line.split(" | ")[0]
        self.s.ask("[v1] 영상을 커밋할까요?\n%s" % line, [label, "아직"], label)


class EndToEndFake(GenE2ECase):
    def test_consent_to_the_video_commit(self):
        self.source_to_one()
        self.assertEqual(len([l for l in self.one_block.splitlines() if l.startswith("AI 클립 ")]), 2, self.one_block)
        self.one_to_two()
        self.to_three()
        a, b = self.keys
        for k in (a, b):
            self.assertIn("AI 클립 ③: clips/%s.mp4" % k, self.three_block)
        self.assertIn("스틸은 클립의 한 프레임이다 — 클립 자체는 고르기에서 봤다", self.three_block)
        self.render()
        self.gate("4a", "④a 최종 — studio/out/v1/ko/youtube.ko.mp4", ("--output", "youtube"))
        r = self.copy(ai=False, code=1)  # the AI line left out of the description
        self.assertIn(credits_mod.AI_LINE["ko"], r.out + r.err)
        self.copy()
        self.do(PY + "state.py stage-done v1 copy --platform youtube")
        r = self.do(PY + "state.py shown v1 4b --platform youtube")
        self.assertIn("AI 클립: 2개 — 설명란에 AI 고지 줄", question_block(r.out))
        self.gate("4b", "④b 배포용 글 — studio/copy/v1/ko/youtube.md", ("--platform", "youtube"))
        self.commit_question()
        staged = self.git("diff", "--cached", "--name-only").splitlines()
        self.assertEqual(sorted(p for p in staged if "/clips/" in p),
                         sorted(["studio/videos/v1/clips/%s.mp4" % a, "studio/videos/v1/clips/%s.mp4" % b,
                                 "studio/videos/v1/clips/clips.json"]))
        self.do('git commit -m "studio: video v1"')
        cred = self.git("show", "HEAD:studio/videos/v1/CREDITS.yaml")
        self.assertEqual(cred.count("ai_generated"), 2, cred)
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "studio: video v1")
        builds = self.builds()
        self.assertEqual(len(builds), 2)
        self.assertTrue(all(c["node_env"] == {"NODE_OPTIONS": None, "NODE_PATH": None} for c in builds), builds)

class ConsentAfter3(GenE2ECase):
    """D19 through the processes: the consent changes after ③ — `next`, board's check, run_s2v.py render and its
    stage, the video commit's stage and its pre-commit hook (light_check: no s2v)."""

    def at_three(self):
        self.source_to_one()
        self.one_to_two()
        self.to_three()

    @staticmethod
    def said(r):
        return r.out + r.err

    def test_off_then_a_new_consent(self):
        self.at_three()
        self.consent_off()
        self.harness_commit("studio: AI video clips off")
        r = self.do(PY + "state.py next v1 --enter render --output youtube", code=3)
        self.assertIn("board", self.said(r))
        r = self.do(PY + "check_assets.py v1 --output youtube", code=1)
        self.assertIn(clips.NO_CONSENT, self.said(r))
        # run_s2v.py renders from the state only (a person's records: unmarked); its stage needs ③ current
        self.do(PY + "run_s2v.py render v1 --output youtube")
        self.do(PY + "state.py record-render v1 --output youtube")
        r = self.do(PY + "state.py stage-done v1 render --output youtube", code=None)
        self.assertNotEqual(r.code, 0, self.said(r))
        self.assertIn("board", self.said(r))
        r = self.do(PY + "check_commit.py --stage video v1", code=1)
        self.assertIn("video v1: AI video consent is off — /std config", self.said(r))
        # a new consent (another lock: a new h12) → board and ③ again, then the render's stage passes
        machine.write(self.repo, helpers.fake_s2v_copy(self.tmp, {"license_url": ALT_URL}))
        self.assertNotEqual(self.consent(), clips.consent_h12(FAKE_LOCK))
        self.harness_commit("studio: AI video clips again")
        r = self.do(PY + "state.py next v1 --enter render --output youtube", code=3)
        self.assertIn("board", self.said(r))
        self.do(PY + "state.py next v1 --enter board --output youtube")
        self.do(PY + "check_assets.py v1 --output youtube")
        self.do(PY + "state.py stage-done v1 board --output youtube")
        self.three_gen()
        self.render()

    def test_the_lock_changes_or_a_colleagues_machine(self):
        """Only machine.json differs (another s2v, another model revision): ③ stays current, new clips and credits
        are refused, the picked clips render, the copy passes and the video is committed."""
        self.at_three()
        other = helpers.fake_s2v_copy(self.tmp, {"revision": "e" * 40})
        machine.write(self.repo, other)
        self.do(PY + "state.py next v1 --enter render --output youtube")  # not board
        a, b = self.keys
        r = self.do(PY + "state.py credit-preview v1 clips/%s.mp4" % a, code=None)
        self.assertNotEqual(r.code, 0, self.said(r))
        r = self.do(PY + "state.py clip-status v1", code=3)
        self.assertIn("model_revision", self.said(r))
        r = self.do(PY + "state.py clip-pick-preview v1 %s" % a[:8], code=None)
        self.assertNotEqual(r.code, 0, self.said(r))
        build = "node %s clip build studio/videos/v1/script.ko.md --only %s --no-open --no-commands" % (
            os.path.join(other, "packages", "cli", "dist", "main.js"), a)
        builds = len(self.builds())
        r = self.s.bash(PY + "lock.py run --kind gen -- " + build)
        self.assertTrue(r.decision == "deny" or r.code == 3, r)
        self.assertEqual(len(self.builds()), builds)
        self.to_four_b()
        self.commit_question()
        self.do('git commit -m "studio: video v1"')
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "studio: video v1")

    def test_the_hook_checks_the_committed_record(self):
        """The pre-commit hook's light_check against config.json's record and clips.json's picked_from — no s2v."""
        self.at_three()
        self.to_four_b()
        r = self.commit_question()
        a = sorted(self.keys)[0]
        cj = os.path.join(self.vdir, "clips", "clips.json")
        with open(cj, "rb") as f:
            original = f.read()
        cfg_p = os.path.join(self.repo, ".claude", "studio", "config.json")
        with open(cfg_p, "rb") as f:
            cfg_bytes = f.read()

        def with_model(model):
            data = json.loads(original)
            pf = data["clips"][a]["picked_from"]
            if model is None:
                pf.pop("model")
            else:
                pf["model"] = model
            with open(cj, "w") as f:
                json.dump(data, f)

        def refused(why):
            c = self.do('git commit -m "studio: video v1"', code=None)
            self.assertNotEqual(c.code, 0)
            self.assertIn(why, self.said(c))
            self.ask_commit_again(r)

        with_model("e" * 40)
        refused("video v1: clip %s was made with eeeeeeeeeeee, the consent names aaaaaaaaaaaa — /std board" % a[:8])
        with_model(None)
        refused("video v1: clip %s was made with an unknown model revision, the consent names aaaaaaaaaaaa" % a[:8])
        with open(cj, "wb") as f:
            f.write(original)
        cfg = json.loads(cfg_bytes)
        rec = cfg["video_generation"]["consent"]
        rec["license_sha256"] = "d" * 64  # a record edited by hand: its hash made to match
        rec["preview_h12"] = clips.consent_h12(rec)
        with open(cfg_p, "w") as f:
            json.dump(cfg, f, indent=2)
        refused("this Studio does not know the consented license (sha dddddddddddd) — update Studio")
        with open(cfg_p, "wb") as f:
            f.write(cfg_bytes)
        os.remove(machine.path(self.repo))  # no s2v on this machine: the hook does not look
        self.clear_calls()
        self.do('git commit -m "studio: video v1"')
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "studio: video v1")
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
