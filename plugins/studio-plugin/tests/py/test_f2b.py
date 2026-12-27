"""Studio 0.2.10 (AI video clips turned on): the consent's lines and the lock read from s2v's videogen.lock.json, the
consent command, the guard and lock.py, the checks and tuples, verify's clips and the gate lines (plan
docs/studio-f2-0.2.10-plan.md §10.2). Tests that need the consent on in this process use `on()`; the ones that need it
in a child process come with the constant turned on."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import helpers
import transcripts as TR
from helpers import StudioTestCase
from stdo import clips, machine, paths
from stdo.state import evidence
from test_f2 import FAKE_LOCK, MAIN, GenBoardCase, on
from test_guard_judge import JudgeCase
from test_m1c import SETUP, SID, InitCase, need_node
from test_m1e import FAKE_ROOT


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
            self.assertIn("Fake Community License — https://example.invalid/LICENSE", got[1])
            self.assertTrue(got[2].endswith(": " + clips.LTX2_LICENSE_SHA256[:12]))
            self.assertEqual(got[3:6], clips.LICENSE_TERMS[clips.LTX2_LICENSE_SHA256][lang])
            self.assertEqual(got[6:], clips.CONDITIONS[lang])
        self.assertEqual(clips.consent_lines(FAKE_LOCK, "de"), clips.consent_lines(FAKE_LOCK, "en"))
        self.assertEqual(clips.consent_lines(FAKE_LOCK, None), clips.consent_lines(FAKE_LOCK, "en"))
        self.assertEqual(clips.consent_header("a" * 12, "ja"), "AI動画生成の同意 · hash " + "a" * 12)

    def test_lock_fields_and_terms(self):
        other = dict(FAKE_LOCK, model="other/model", model_revision="e" * 40)
        self.assertIn("other/model @ eeeeeeeeeeee", clips.consent_lines(other, "ko")[0])
        self.assertNotEqual(clips.consent_h12(other), clips.consent_h12(FAKE_LOCK))
        h = clips.consent_h12(FAKE_LOCK)
        with mock.patch.object(clips, "CONSENT_TERMS", clips.CONSENT_TERMS + 1):
            self.assertNotEqual(clips.consent_h12(FAKE_LOCK), h)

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
                          ({"files": {"LICENSE": {"sha256": "d" * 64}}}, "update Studio")):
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
        machine.write(self.repo, helpers.fake_s2v_copy(self.tmp, {"license_url": "https://example.invalid/v2"}))
        p3 = self.preview()
        self.assertEqual((p3["current"], p3["already"]), ("stale", False))
        self.assertIn("license_url", p3["why"])
        self.assertNotEqual(p3["h12"], p["h12"])
        self.assertEqual(self.consent(p3), 0, self.last_err)
        self.assertEqual(self.record()["license_url"], "https://example.invalid/v2")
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


class BuildForm(unittest.TestCase):
    def test_function(self):
        repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo)
        p = clips.build_argv_problem
        ok = ["node", MAIN, "clip", "build", "s.md", "--only", "1" * 16]
        self.assertIsNone(p(ok, FAKE_ROOT, repo))
        self.assertIsNone(p(["/usr/local/bin/node"] + ok[1:], FAKE_ROOT, repo))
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


if __name__ == "__main__":
    unittest.main()
