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
from helpers import StudioTestCase
from stdo import clips
from test_f2 import FAKE_LOCK, MAIN, on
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


if __name__ == "__main__":
    unittest.main()
