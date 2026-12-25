"""Studio 0.2.7 (fix-0207-plan, the M2 sandbox self-check): the next stage's document from `next` and `approve`
(§1, F11 · F12); status's step from state.json (§3, F20)."""

import json
import os
import unittest

import state_fixtures as F
from stdo import paths
from stdo.guard import judge
from stdo.state import cli, gates, stagedoc
from approve_base import ApproveCase
from test_guard_judge import JudgeCase
from test_m1e import FlowCase


def rec(by="person"):
    return {"approved_by": by}


class StatusStep(unittest.TestCase):
    """§3: no s2v inspect; the last gate approved for every current output / platform; history, not the next step."""

    def test_begin_only(self):
        self.assertEqual(cli._step(F.state(), "ko"), "no approval yet")

    def test_after_gate_1_and_4a(self):
        s = F.state()
        s["langs"]["ko"]["approved"]["1"] = rec()
        self.assertEqual(cli._step(s, "ko"), "last approval ①")
        s["langs"]["ko"]["approved"].update({"2": rec(), "3": {"youtube": rec()}, "4a": {"youtube": rec("proxy")}})
        self.assertEqual(cli._step(s, "ko"), "last approval ④a (proxy)")

    def test_source_diff_is_not_a_gate(self):
        s = F.state()
        s["langs"]["ko"]["approved"].update({"1": rec(), "source-diff": rec()})
        self.assertEqual(cli._step(s, "ko"), "last approval ①")

    def test_gate_3_for_one_of_two_outputs(self):
        s = F.state(outputs=("youtube", "shorts"), platforms={"youtube": ["youtube"], "youtube-shorts": ["shorts"]})
        s["langs"]["ko"]["approved"].update({"1": rec(), "2": rec(), "3": {"youtube": rec()}})
        self.assertEqual(cli._step(s, "ko"), "last approval ②")
        s["langs"]["ko"]["excluded"]["outputs"].append("shorts")  # an excluded output does not count
        self.assertEqual(cli._step(s, "ko"), "last approval ③")

    def test_stale_approval_is_still_history(self):
        s = F.state()
        s["langs"]["ko"]["approved"]["1"] = rec()
        s["source"]["frozen_hash"] = "src2"  # a source change after ①: the router sends it back, status still says ①
        self.assertEqual(cli._step(s, "ko"), "last approval ①")

    def test_held_and_done(self):
        s = F.state()
        s["langs"]["ko"]["held"] = {"state": "stagnation"}
        self.assertEqual(cli._step(s, "ko"), "held:stagnation")
        s["langs"]["ko"]["status"] = "done"
        self.assertEqual(cli._step(s, "ko"), "finished")


class StageDoc(unittest.TestCase):
    def test_voice_stages_are_make_sections(self):
        for st, h in (("cast", "cast"), ("tts", "tts"), ("audition", "audition"), ("2", "Gate ②")):
            self.assertEqual(stagedoc.doc_of(st, "public"), ("make", h))
        self.assertEqual(stagedoc.line("cast", "public"), 'setup.py doc make — section "cast"')
        self.assertEqual(stagedoc.line("3", "public"), "setup.py doc board")

    def test_commit_by_scope(self):
        self.assertEqual(stagedoc.doc_of("commit", "public"), ("make", "The video's commit"))
        self.assertEqual(stagedoc.doc_of("commit", "internal"), ("make", "An internal video's end"))

    def test_approve_line(self):
        s = F.state()
        self.assertEqual(gates.next_line(s, "1"), 'next: cast (state.py next v1 --enter cast first) — setup.py doc '
                                                  'make — section "cast" — continue in this turn')
        s["ask_before"] = ["render"]
        self.assertTrue(gates.next_line(s, "3").endswith("— ask the person first (they asked)"))
        self.assertTrue(gates.next_line(s, "4a").endswith("— continue in this turn"))
        s["langs"]["en"] = s["langs"]["ko"]
        self.assertIn("state.py next v1 --enter render --lang en first", gates.next_line(s, "3", "en"))
        self.assertIn("state.py next v1 --enter render first", gates.next_line(s, "3", "ko"))
        s["scope"] = "internal"
        self.assertIn('section "An internal video\'s end"', gates.next_line(s, "4b"))


class NextDocLine(FlowCase):
    def test_next_names_the_document(self):
        self.assertEqual(self.state("next", "v1"), 0, self.err)
        self.assertIn("doc: setup.py doc brief", self.out)
        self.assertEqual(self.state("next", "v1", "--json"), 0, self.err)
        res = json.loads(self.out)
        self.assertEqual((res["doc"], res["section"]), ("brief", None))

    def test_enter_refusal_names_the_document(self):
        code = self.state("next", "v1", "--enter", "cast")
        self.assertNotEqual(code, 0)
        self.assertIn("cast: not yet — start from brief", self.out)
        self.assertIn("doc: setup.py doc brief", self.out)
        self.assertNotIn("scope:", self.out)

    def test_no_doc_line_when_held(self):
        st = os.path.join(self.vdir, "work", "state.json")
        with open(st) as f:
            s = json.load(f)
        s["langs"]["ko"]["held"] = {"state": "stagnation"}
        with open(st, "w") as f:
            json.dump(s, f)
        self.state("next", "v1")
        self.assertIn("waiting for a person", self.out)
        self.assertNotIn("doc:", self.out)

    def test_enter_go_names_its_own_document(self):
        self.assertEqual(self.state("next", "v1", "--enter", "brief"), 0, self.err)
        self.assertIn("brief: go", self.out)
        self.assertIn("doc: setup.py doc brief", self.out)


class ApproveNextLine(ApproveCase):
    def test_after_1(self):
        for st in ("script", "verify"):
            self.assertEqual(self.cli("stage-done", "v1", st), 0, self.last_err)
        h = self.show("1")
        self.assertEqual(self.approve("1", h), 0, self.last_err)
        self.assertIn("approved 1 ko", self.last_out)
        self.assertIn('next: cast (state.py next v1 --enter cast first) — setup.py doc make — section "cast" — '
                      "continue in this turn", self.last_out)


class ProxyLine(ApproveCase):
    """§4 (F14): `shown` prints the proxy approval command in the sandbox proxy mode only, and only with a hash12."""

    def sandbox(self):
        os.environ["STUDIO_SANDBOX"] = "1"
        with open(paths.sandbox_file(dict(os.environ)), "w") as f:
            json.dump({"sandbox_root": os.path.realpath(self.repo)}, f)

    def ready(self):
        for st in ("script", "verify"):
            self.assertEqual(self.cli("stage-done", "v1", st), 0, self.last_err)

    def test_outside_the_proxy_mode_no_line(self):
        self.ready()
        self.show("1")
        self.assertNotIn("proxy mode", self.last_out)

    def test_in_the_proxy_mode(self):
        self.sandbox()
        self.ready()
        h = self.show("1")
        self.assertIn("proxy mode: no question — approve with python3 .claude/studio/scripts/state.py approve v1 1 "
                      "--expect %s --proxy" % h, self.last_out)

    def test_not_a_sandbox_root(self):
        os.environ["STUDIO_SANDBOX"] = "1"
        with open(paths.sandbox_file(dict(os.environ)), "w") as f:
            json.dump({"sandbox_root": os.path.join(os.path.realpath(self.repo), "elsewhere")}, f)
        self.assertIsNone(gates.proxy_line(self.repo, "approve v1 1 --expect x"))


class ProxyHarnessCommit(unittest.TestCase):
    """§5.1 (F7): the terminal command only for a harness commit with protected changes, in the proxy mode."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix="f0207-")
        self.top = os.path.join(self.tmp, "repo")
        os.makedirs(self.top)
        self.cfg = os.path.join(self.tmp, "cfg")
        os.makedirs(self.cfg)
        with open(os.path.join(self.cfg, "studio-sandbox.json"), "w") as f:
            json.dump({"sandbox_root": self.top}, f)
        self.env = {"STUDIO_SANDBOX": "1", "CLAUDE_CONFIG_DIR": self.cfg, "STUDIO_HOME": self.cfg}

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def line(self, env, **data):
        from stdo.commit import cli as ccli
        d = {"kind": "harness", "protected_changes": [{"key": "brand"}]}
        d.update(data)
        return ccli.proxy_commit_line(self.top, env, d)

    def test_with_protected_changes(self):
        if paths.sandbox_file(self.env) != os.path.join(self.cfg, "studio-sandbox.json"):
            self.skipTest("sandbox_file is not under this config folder")
        line = self.line(self.env)
        self.assertIn("a person makes it in a terminal", line)
        self.assertIn("CLAUDE_CONFIG_DIR=%s git -C %s commit -m \"studio: harness\"" % (self.cfg, self.top), line)

    def test_none_without_protected_changes_or_outside_or_other_kind(self):
        self.assertIsNone(self.line(self.env, protected_changes=[]))
        self.assertIsNone(self.line(dict(self.env, STUDIO_SANDBOX="0")))
        self.assertIsNone(self.line(self.env, kind="video"))


class OverlayRecord(unittest.TestCase):
    """§5.2 (F8): a missing sha record is named as such (not as a missing overlay)."""

    def test_three_messages(self):
        import hashlib
        import shutil
        import tempfile
        import types
        from stdo.commit import checks
        tmp = tempfile.mkdtemp(prefix="f0207-")
        try:
            top = os.path.join(tmp, "repo")
            local = os.path.join(top, ".claude", "studio", "local")
            os.makedirs(local)
            import subprocess
            subprocess.run(["git", "init", "-q", top], check=True)
            env = {"CLAUDE_CONFIG_DIR": os.path.join(tmp, "cfg"), "STUDIO_HOME": os.path.join(tmp, "cfg")}
            ctx = types.SimpleNamespace(cfg={"internal_overlay": "required"}, top=top, env=env)
            self.assertIn("is missing in this clone", checks.overlay_problem(ctx).message)
            with open(os.path.join(local, "config.internal.json"), "wb") as f:
                f.write(b"{}")
            self.assertIn("has no record of its sha under %s" % paths.backup_root(env),
                          checks.overlay_problem(ctx).message)
            rec = os.path.join(paths.backup_root(env), paths.repo_key(top))
            os.makedirs(rec)
            with open(os.path.join(rec, "overlay.sha"), "w") as f:
                f.write("0" * 64)
            self.assertIn("does not match its recorded sha", checks.overlay_problem(ctx).message)
            with open(os.path.join(rec, "overlay.sha"), "w") as f:
                f.write(hashlib.sha256(b"{}").hexdigest())
            self.assertIsNone(checks.overlay_problem(ctx))
            os.remove(os.path.join(rec, "overlay.sha"))  # review 2 NIT 1: an unusable config folder reports, never raises
            ctx.env = {"CLAUDE_CONFIG_DIR": "rel/dir"}
            p = checks.overlay_problem(ctx)
            self.assertEqual(p.code, 4)
            self.assertIn("the Studio config folder", p.message)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class ShowCopy(JudgeCase):
    """§6 (F1): `setup.py show-copy` copies repository pictures to a temporary folder; the guard allows it alone, with
    literal paths that pass the same checks, also before a harness exists (init's logo)."""

    def setUp(self):
        super().setUp()
        import subprocess
        self.site = os.path.join(self.tmp, "site")  # no harness yet
        os.makedirs(os.path.join(self.site, "public"))
        subprocess.run(["git", "init", "-q", self.site], check=True)
        for top in (self.site, self.repo):
            with open(os.path.join(top, "public", "logo.png") if top == self.site else
                      os.path.join(top, "logo.png"), "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
        os.makedirs(os.path.join(self.repo, "studio", "local", "out"), exist_ok=True)
        with open(os.path.join(self.repo, "studio", "local", "out", "s.png"), "wb") as f:
            f.write(b"x")
        with open(os.path.join(self.repo, "notes.md"), "w") as f:
            f.write("x")
        os.symlink(os.path.join(self.repo, "logo.png"), os.path.join(self.repo, "link.png"))

    def setup_py(self, *args, cwd):
        import subprocess
        import sys
        from test_pilot1b import SETUP
        return subprocess.run([sys.executable, "-B", SETUP, "show-copy"] + list(args), cwd=cwd, capture_output=True,
                              text=True, env=self.env)

    def test_copies(self):
        r = self.setup_py("public/logo.png", cwd=self.site)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(len(out["copies"]), 1)
        with open(out["copies"][0], "rb") as f, open(os.path.join(self.site, "public", "logo.png"), "rb") as g:
            self.assertEqual(f.read(), g.read())
        self.assertFalse(out["copies"][0].startswith(os.path.realpath(self.site)))

    def test_refusals(self):
        from stdo.setup import showcopy
        outside = os.path.join(self.tmp, "o.png")
        with open(outside, "wb") as f:
            f.write(b"x")
        for p, why in ((outside, "outside"), ("link.png", "regular file"), ("studio", "not a picture"),
                       ("notes.md", "not a picture"), ("studio/local/out/s.png", "does not show"),
                       (".git/x.png", "does not show"), ("nope.png", "no such file")):
            self.assertIn(why, showcopy.problem(self.repo, p) or "", p)
            self.assertEqual(self.setup_py(p, cwd=self.repo).returncode, 2, p)
        self.assertIn("at most", showcopy.problems(self.repo, ["logo.png"] * 21)[0])

    def test_review_1_holes(self):
        """review 1 M1: `..` through a linked folder; case-folded `.git` / `.claude` / `local`; M2: an internal
        video's pictures and renders are shown, the rest of local/ is not."""
        from stdo.setup import showcopy
        out = os.path.join(self.tmp, "outside", "deep")
        os.makedirs(out)
        with open(os.path.join(self.tmp, "outside", "secret.png"), "wb") as f:
            f.write(b"secret")
        with open(os.path.join(self.repo, "secret.png"), "wb") as f:
            f.write(b"decoy")
        os.symlink(out, os.path.join(self.repo, "lnk"))
        self.assertIn("..", showcopy.problem(self.repo, "lnk/../secret.png"))
        self.assertIn("outside", showcopy.problem(self.repo, "lnk/x.png"))
        for p in (".GIT/g.png", ".Claude/studio/a.png", "Studio/LOCAL/x/a.png", "studio/local/cast/a.png"):
            self.assertIn("does not show", showcopy.problem(self.repo, p) or "", p)
        for d in ("studio/local/videos/w/assets", "studio/local/out/w/ko", "public/local"):
            os.makedirs(os.path.join(self.repo, d), exist_ok=True)
            with open(os.path.join(self.repo, d, "p.png"), "wb") as f:
                f.write(b"p")
            self.assertIsNone(showcopy.problem(self.repo, d + "/p.png"), d)
        fifo = os.path.join(self.repo, "f.png")
        os.mkfifo(fifo)
        self.assertIn("regular file", showcopy.problem(self.repo, "f.png"))

    def test_guard_review_1(self):
        from test_pilot1b import SETUP
        import subprocess
        other = os.path.join(self.tmp, "other")
        os.makedirs(os.path.join(other, "pics"))
        subprocess.run(["git", "init", "-q", other], check=True)
        with open(os.path.join(other, "pics", "p.png"), "wb") as f:
            f.write(b"p")
        for cmd in ("cd %s && python3 %s show-copy pics/p.png" % (other, SETUP),
                    "python3 %s show-copy lnk/../logo.png" % SETUP, "python3 %s show-copy .GIT/x.png" % SETUP):
            deny, ctx = self.run_hook(cmd, self.repo)
            self.assertIsNone(ctx.allow, cmd)

    def test_open_stills_by_name(self):
        """§7: the stills by file name pass the guard's open rule (the folder does not)."""
        d = os.path.join(self.repo, "studio", "out", "v", "ko", "youtube.ko.frames")
        os.makedirs(d)
        for n in ("001.png", "002.png"):
            with open(os.path.join(d, n), "wb") as f:
                f.write(b"p")
        rel = "studio/out/v/ko/youtube.ko.frames"
        deny, ctx = self.run_hook("open %s/001.png %s/002.png" % (rel, rel), self.repo)
        self.assertIsNone(deny, deny and deny.message())
        deny, ctx = self.run_hook("open %s" % rel, self.repo)
        self.assertIsNotNone(deny)

    def run_hook(self, cmd, cwd):
        return judge.decide(self.hook("Bash", {"command": cmd}, cwd), self.env, snapshot_loader=self.loader)

    def test_guard(self):
        from test_pilot1b import SETUP
        for cwd, p in ((self.site, "public/logo.png"), (self.repo, "logo.png")):
            deny, ctx = self.run_hook("python3 %s show-copy %s" % (SETUP, p), cwd)
            self.assertIsNone(deny, deny and deny.message())
            self.assertIn("show-copy", ctx.allow or "", (cwd, p))
        for cmd in ("python3 %s show-copy link.png", "python3 %s show-copy notes.md", "python3 %s show-copy $X",
                    "python3 %s show-copy studio/local/out/s.png", "python3 %s show-copy logo.png; echo x",
                    "python3 %s show-copy"):
            deny, ctx = self.run_hook(cmd % SETUP, self.repo)
            self.assertIsNone(ctx.allow, cmd)


class LocalRemote(unittest.TestCase):
    """§10 (F2): a remote that is a folder on this machine names no project."""

    def test_forms(self):
        from stdo.setup.drafts import is_local_remote
        for u in ("/tmp/origin.git", "file:///x/origin.git", "FILE:///x/o.git", "../o.git", "./o", "origin.git",
                  "~/r.git", "C:/x/y.git"):
            self.assertTrue(is_local_remote(u), u)
        for u in ("git@github.com:a/b.git", "https://github.com/a/b.git", "ssh://git@h/a.git", "host:path/x.git"):
            self.assertFalse(is_local_remote(u), u)


if __name__ == "__main__":
    unittest.main()
