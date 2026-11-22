"""Images Herald makes or fetches (design/herald/08-images.md, 0.17.0): `HRD image kinds`, the
limner probe and runner (a fake `lmn`, never the real engine), config checks, SVG rules, plan,
render records, fetch (a fake HTTPS server: no network), confirm/reject, the OG card, stage
pass, exclusions, the guard, scan, holds and the translation block. A repo without an `images`
block behaves as 0.16.0 (test_screenshots and test_auto_capture run unchanged)."""

import hashlib
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import time
import unittest
import zlib
from unittest import mock

from helpers import HERE, SCRIPTS, RepoCase, sh

from hrdlib import images, limner, shots, stand_in, store
from hrdlib.config import Config

TID, SLUG = "t0001", "new-post"
IMG = "public/blog-images/%s" % SLUG
W = ".claude/herald/work/%s" % TID
SRC = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Lobby.jpg/1280px-Lobby.jpg"
PAGE = "https://commons.wikimedia.org/wiki/File:Lobby.jpg"
GLOBAL = ["93.184.216.34"]
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 400">'
       '<rect width="800" height="400" fill="#ffffff"/>'
       '<text x="10" y="40" font-family="sans-serif" font-size="22">1. Apply <tspan>online</tspan></text>'
       '<text x="10" y="90" font-family="sans-serif" font-size="16">Fee   3,000 yen</text></svg>')
TEXTS = [{"text": "1. Apply online", "claims": []}, {"text": "Fee 3,000 yen", "claims": ["C1"]}]
FIGURE = {"diagram": "![{alt}]({ref})",
          "licensed": "![{alt}]({ref})\n*{label}: {credit}, [{license}]({license_url}) — [{source}]({page_url})*",
          "quotation": "![{alt}]({ref})\n*{label}: {credit} — [{source}]({page_url})*",
          "words": {"licensed": "Photo", "quotation": "Quotation", "source": "Source"}}
BODY = """---
title: Renewal guide
description: How to renew
slug: new-post
date: 2026-11-01
category: guide
---
The renewal has two steps.

{d1}

The lobby of the office looks like this.

{e1}

That is all.
"""
RESEARCH = """# Research

**C1.** The fee is 3,000 yen. (https://example.gov/fees)
**C2.** withdrawn: the fee was 2,000 yen.

## Image candidates

### IC1 — the lobby
- image: %s
- page: %s
- credit: Someone
- license: CC BY-SA 3.0

## Other
""" % (SRC, PAGE)


def chunk(t, d):
    return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)


def big_png(w=600, h=400, extra=(), seed=b"x", actl=False):
    ihdr = chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    pre = chunk(b"acTL", b"\x00\x00\x00\x02\x00\x00\x00\x00") if actl else b""
    return (b"\x89PNG\r\n\x1a\n" + ihdr + pre + b"".join(chunk(t, d) for t, d in extra)
            + chunk(b"IDAT", zlib.compress(seed * 10)) + chunk(b"IEND", b""))


def seg(m, data):
    return bytes([0xFF, m]) + struct.pack(">H", len(data) + 2) + data


def big_jpeg(w=600, h=400):
    base = shots._PLACEHOLDER["jpg"]
    i = base.index(b"\xff\xc0")
    sof = bytearray(base[i:i + 13])
    sof[5:7] = struct.pack(">H", h)
    sof[7:9] = struct.pack(">H", w)
    body = base[:i] + bytes(sof) + base[i + 13:]
    rest = body[2:]
    rest = rest[rest.index(b"\xff\xdb"):]
    head = seg(0xE1, b"Exif\x00\x00GPS-HERE") + seg(0xE2, b"ICC_PROFILE\x00\x01\x01DisplayP3-profile") + \
        seg(0xE2, b"MPF\x00second") + seg(0xEB, b"JP\x00c2pa")
    return b"\xff\xd8" + head + rest + b"TRAILER"


class FakeResp:
    def __init__(self, status, headers, body, drip=0):
        self.status, self._h, self._body, self._drip = status, {k.lower(): v for k, v in headers.items()}, body, drip

    def getheader(self, name, default=None):
        return self._h.get(name.lower(), default)

    def read1(self, n):
        if self._drip:
            time.sleep(self._drip)
            n = 1
        c, self._body = self._body[:n], self._body[n:]
        return c


class FakeConn:
    """A fake HTTPS server keyed by (host, path); records (host, the checked addresses) per connection."""
    routes, log = {}, []

    def __init__(self, host, ips, timeout):
        self.host, self.ips = host, list(ips)
        FakeConn.log.append((host, self.ips))

    def request(self, method, path, headers=None):
        self.path, self.headers = path, headers

    def getresponse(self):
        r = FakeConn.routes.get((self.host, self.path))
        if r is None:
            return FakeResp(404, {}, b"")
        if isinstance(r, Exception):
            raise r
        return FakeResp(*r)

    def close(self):
        pass


def jpeg_route(data=None, **headers):
    h = {"Content-Type": "image/jpeg"}
    h.update(headers)
    return (200, h, data if data is not None else big_jpeg())


class ImageCase(RepoCase):
    def setUp(self):
        super().setUp()
        limner.reset_cache()
        images._BASE_MANAGED.clear()
        self.lmndir = os.path.join(self.tmp, "lmn")
        os.makedirs(self.lmndir)
        self.lmn = os.path.join(self.lmndir, "lmn")
        shutil.copy(os.path.join(HERE, "fake_lmn.py"), self.lmn)
        os.chmod(self.lmn, os.stat(self.lmn).st_mode | stat.S_IEXEC)
        self.env_keys = [k for k in os.environ if k.startswith("FAKE_LMN_")]
        for k in self.env_keys:
            os.environ.pop(k)
        os.environ["FAKE_LMN_DIR"] = self.lmndir
        FakeConn.routes, FakeConn.log = {}, []
        self.config(lambda c: c.update({
            "roles": {"conditional": ["illustrator"]},
            "limner": {"command": [self.lmn], "state_dir": ".limner"},
            "images": {"diagrams": {"width": 800, "background": "#ffffff"}, "external": True, "figure": FIGURE}}))
        with open(os.path.join(self.root, ".gitignore"), "a") as f:
            f.write(".limner/\n.claude/herald/inbox/\n")
        store.save_topics(self.root, {"version": 1, "topics": [
            {"id": TID, "title": "Renewal", "category": "guide", "state": "queued", "history": [], "reverted_by": []}]})
        self.commit("topics")
        sh(self.root, "git", "push", "-q", "origin", "main")
        sh(self.root, "git", "switch", "-q", "-c", store.branch_name(TID, SLUG))
        self.write(W + "/brief.md", "brief\n")
        self.write(W + "/research.md", RESEARCH)
        st = store.new_state(TID, SLUG)
        st["stage"] = "draft"
        st["stages"] = {"brief": {"outputs": {"brief.md": store.artifact_hash(self.root, self.cfg, st, "brief.md")}},
                        "research": {"outputs": {"research.md": store.artifact_hash(self.root, self.cfg, st, "research.md")}}}
        store.save_state(self.root, TID, st)
        self.write(W + "/claims-map.json", json.dumps({"sentences": []}))
        self.write(W + "/diagrams/d1.svg", SVG)
        self.body()
        self.manifest()

    def tearDown(self):
        os.environ.pop("FAKE_LMN_DIR", None)
        for k in [k for k in os.environ if k.startswith("FAKE_LMN_")]:
            os.environ.pop(k)
        os.environ.pop("HRD_UNATTENDED", None)
        super().tearDown()

    # helpers
    def config(self, fn):
        p = os.path.join(self.root, ".claude/herald/config.json")
        cfg = json.load(open(p))
        fn(cfg)
        with open(p, "w") as f:
            json.dump(cfg, f)
        self.cfg = Config.load(self.root)
        limner.reset_cache()

    def rules(self, data):
        self.write("docs/editorial/gate-rules.json", json.dumps(data))

    def d1(self, **kw):
        d = {"id": "d1", "kind": "diagram", "file": "%s/d1-steps.png" % IMG, "ref": "/blog-images/%s/d1-steps.png" % SLUG,
             "alt": "The two renewal steps", "purpose": "the steps paragraph", "texts": TEXTS}
        d.update(kw)
        return d

    def e1(self, **kw):
        e = {"id": "e1", "kind": "external", "use": "licensed", "file": "%s/e1-lobby.jpg" % IMG,
             "ref": "/blog-images/%s/e1-lobby.jpg" % SLUG, "alt": "The office lobby", "purpose": "the lobby paragraph",
             "source_url": SRC, "page_url": PAGE, "credit": "Someone", "license": "CC BY-SA 3.0"}
        e.update(kw)
        return e

    def manifest(self, items=None):
        self.write(W + "/images.json", json.dumps({"images": items if items is not None else [self.d1(), self.e1()]}))

    def body(self, d1=None, e1=None):
        self.write("src/content/blog/%s.md" % SLUG, BODY.format(
            d1=d1 if d1 is not None else "![The two renewal steps](/blog-images/%s/d1-steps.png)" % SLUG,
            e1=e1 if e1 is not None else "![The office lobby](/blog-images/%s/e1-lobby.jpg)" % SLUG))

    def state(self):
        return store.load_state(self.root, TID)

    def calls(self):
        p = os.path.join(self.lmndir, "calls.jsonl")
        return [json.loads(x) for x in open(p)] if os.path.exists(p) else []

    def plan(self, check=False):
        return images.plan(self.root, self.cfg, TID, check_only=check)

    def render(self, ids=None):
        return images.render(self.root, self.cfg, TID, ids)

    def fetch(self, ids=None, resolve=GLOBAL):
        kw = {"side_effect": OSError("nope")} if resolve is None else {"return_value": resolve}
        with mock.patch.object(images, "CONNECTION", FakeConn), mock.patch.object(images, "_resolve", **kw):
            return images.fetch(self.root, self.cfg, TID, ids)

    def route(self, url, resp):
        from urllib.parse import urlsplit
        p = urlsplit(url)
        FakeConn.routes[(p.hostname, p.path + ("?" + p.query if p.query else ""))] = resp

    def put_snippet(self, iid="e1"):
        sn = images.snippet(self.root, self.cfg, TID, iid)["snippet"]
        self.body(e1=sn)
        return sn

    def fetched(self):
        """d1 rendered, e1 fetched, the snippet in the body, plan recorded."""
        self.route(SRC, jpeg_route())
        self.assertEqual(self.render()["rendered"][0]["problems"], [])
        out = self.fetch()
        self.assertEqual([x["id"] for x in out["fetched"]], ["e1"], out)
        self.put_snippet()
        res = self.plan()
        self.assertEqual(res["errors"], [])
        return res

    def ready(self):
        self.fetched()
        images.confirm(self.root, self.cfg, TID, "e1")
        self.assertEqual(self.plan()["errors"], [])

    def removed(self):
        out = []
        for dp, _, fns in os.walk(os.path.join(self.root, ".claude/herald/memory/images/removed")):
            out += fns
        return out


class KindsTests(ImageCase):
    def test_no_images_block_is_016(self):
        self.config(lambda c: c.pop("images"))
        k = images.kinds(self.root, self.cfg, TID)
        self.assertEqual([k[x]["why"] for x in ("diagram", "external", "og")], ["no-config"] * 3)
        self.assertTrue(k["screenshot"]["ok"])
        self.assertEqual(k["scene"]["why"], "no-config")  # 0.18.0: scenes need images.scenes
        self.assertEqual(self.calls(), [])  # no limner call at all
        self.assertEqual(images.config_errors(self.root, self.cfg),
                         {"limner_errors": [], "og_errors": [], "figure_errors": [], "scene_errors": [],
                          "stand_in_errors": [], "decorative_errors": []})

    def test_each_kind_alone(self):
        k = images.kinds(self.root, self.cfg, TID)
        self.assertTrue(k["diagram"]["ok"])
        self.assertTrue(k["external"]["ok"])
        self.assertEqual(k["external"]["max"], 3)
        self.assertFalse(k["external"]["quotation"])  # no og block: fallback_first_image is assumed
        self.assertEqual(k["external"]["exts"], ["png", "jpg", "jpeg"])  # the fixture ignores *.webp
        self.assertEqual(k["og"]["why"], "no-config")
        self.config(lambda c: c["images"].pop("diagrams"))
        k = images.kinds(self.root, self.cfg, TID)
        self.assertEqual(k["diagram"]["why"], "no-config")
        self.assertTrue(k["external"]["ok"])

    def test_illustrator_language_translations(self):
        self.config(lambda c: c.update(roles={"conditional": []}))
        k = images.kinds(self.root, self.cfg, TID)
        self.assertEqual((k["diagram"]["why"], k["external"]["why"]), ("no-illustrator", "no-illustrator"))
        self.config(lambda c: c.update(roles={"conditional": ["illustrator"]}, language="de"))
        self.assertEqual(images.kinds(self.root, self.cfg, TID)["diagram"]["why"], "lang:de")
        for v, want in (("ko-KR", "ko"), ("ja_JP", "ja"), ("EN", "en")):
            self.config(lambda c: c.update(language=v))
            self.assertEqual(images.lang_tag(self.cfg), want)
        self.config(lambda c: c.update(language="en", translations={"source": "en", "targets": [
            {"lang": "ko", "body_pattern": "{content}/ko/{slug}.md", "url_pattern": "/ko/{slug}/"}]},
            roles={"conditional": ["illustrator", "translator"]}))
        k = images.kinds(self.root, self.cfg, TID)
        self.assertEqual(k["external"]["why"], "translations")
        self.assertTrue(k["diagram"]["ok"])

    def test_limner_codes(self):
        os.remove(self.lmn)
        self.assertEqual(images.kinds(self.root, self.cfg, TID)["diagram"]["why"], "limner:missing")
        shutil.copy(os.path.join(HERE, "fake_lmn.py"), self.lmn)
        os.chmod(self.lmn, 0o755)
        for env, want in (({"FAKE_LMN_FONTS": "missing"}, "limner:fonts"), ({"FAKE_LMN_CONTRACT": "2"}, "limner:contract-2"),
                          ({"FAKE_LMN_VERSION": "0.0.9"}, "limner:version-0.0.9")):
            limner.reset_cache()
            with mock.patch.dict(os.environ, env):
                self.assertEqual(images.kinds(self.root, self.cfg, TID)["diagram"]["why"], want)
        self.config(lambda c: c["limner"].update(command=["bash", "-lc", "lmn"]))
        self.assertEqual(images.kinds(self.root, self.cfg, TID)["diagram"]["why"], "config")

    def test_categories_quotation_and_exts(self):
        self.rules({"images": {"external": {"max": 0, "per_category": {"guide": 2}, "quotation_categories": ["guide"]}}})
        k = images.kinds(self.root, self.cfg, TID)
        self.assertEqual((k["external"]["max"], k["external"]["quotation"]), (2, False))
        self.config(lambda c: c["images"].update(og={"path": "{images}/{slug}/og.png", "fallback_first_image": False}))
        k = images.kinds(self.root, self.cfg, TID)
        self.assertTrue(k["external"]["quotation"])
        self.assertEqual(k["external"]["quotation_max"], 2)
        self.rules({"images": {"external": {"max": 0, "per_category": {"other": 2}}}})
        self.assertEqual(images.kinds(self.root, self.cfg, TID)["external"]["why"], "category")


class LimnerTests(ImageCase):
    def test_probe_calls_version_and_rasterize_only_and_leaves_nothing(self):
        for _ in range(2):
            limner.reset_cache()
            self.assertTrue(limner.probe(self.root, self.cfg)["ok"])
        cmds = [c[0] for c in self.calls()]
        self.assertEqual(cmds, ["--version", "rasterize"] * 2)
        self.assertFalse(os.path.exists(os.path.join(self.lmndir, "doctor-called")))
        sd = os.path.join(self.root, ".limner")
        left = [os.path.join(dp, f) for dp, _, fns in os.walk(sd) for f in fns]
        self.assertEqual(left, [])
        # a cut-off probe's leftovers go with the next probe
        os.makedirs(os.path.join(sd, "herald-probe"))
        open(os.path.join(sd, "herald-probe", "old.png"), "w").write("x")
        limner.reset_cache()
        limner.probe(self.root, self.cfg)
        self.assertFalse(os.path.exists(os.path.join(sd, "herald-probe")))

    def test_doctor_command_string_keeps_quoted_paths(self):
        """m12: a path with a space stays one argv element."""
        spaced = os.path.join(self.tmp, "Application Support")
        os.makedirs(spaced)
        shutil.copy(self.lmn, os.path.join(spaced, "lmn"))
        out = limner.doctor(self.root, self.cfg, command='"%s"' % os.path.join(spaced, "lmn"))
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["command"], [os.path.join(spaced, "lmn")])

    def test_doctor_is_display_only(self):
        out = limner.doctor(self.root, self.cfg)
        self.assertTrue(out["ok"])
        self.assertTrue(os.path.exists(os.path.join(self.lmndir, "doctor-called")))
        self.assertEqual(out["fonts"], {"pretendard": True})

    def test_runner_exit_table(self):
        def go(env):
            with mock.patch.dict(os.environ, env):
                res = limner.run(self.root, self.cfg, ["compose"], [
                    ("--template", "og-title"), ("--data", os.path.join(self.root, W, "brief.md")),
                    ("--root", self.root), ("--state-dir", os.path.join(self.root, ".limner")),
                    ("--out", os.path.join(self.root, ".limner", "x", "o.png"))])
            return res, limner.classify(res)
        res, (probs, fail) = go({})
        self.assertEqual((res["exit"], probs, fail), (0, [], None))
        self.assertNotIn("SECRET", json.dumps(res))  # stderr never reaches a result
        _, (probs, fail) = go({"FAKE_LMN_EXIT": "4", "FAKE_LMN_PROBLEMS": '[{"code": "overflow"}]'})
        self.assertEqual((probs[0]["code"], fail), ("overflow", None))
        for code, want, klass in (("2", "input", "content"), ("70", "internal", "env"), ("73", "unexpected-73", "env"),
                                  ("5", "unexpected-5", "env"), ("10", "unexpected-10", "env"),
                                  ("11", "unexpected-11", "env"), ("12", "unexpected-12", "env"),
                                  ("1", "crashed", "env")):
            _, (probs, fail) = go({"FAKE_LMN_EXIT": code})
            self.assertEqual((fail["code"], fail["class"]), (want, klass), code)
        _, (_, fail) = go({"FAKE_LMN_FONTS": "missing"})
        self.assertEqual((fail["code"], fail["class"]), ("limner:fonts", "env"))
        for raw in ("not json\n", '{"a": 1}\n{"b": 2}\n', '{"contract": 2}\n'):
            res, (_, fail) = go({"FAKE_LMN_RAW": raw})
            self.assertEqual((res["fail"], fail["code"]), ("contract", "contract"), raw)
        with mock.patch.object(limner, "KILL_GRACE", 1):
            with mock.patch.dict(os.environ, {"FAKE_LMN_SLEEP": "30"}):
                t0 = time.monotonic()
                res = limner.run(self.root, self.cfg, ["compose"], [
                    ("--data", os.path.join(self.root, W, "brief.md")), ("--root", self.root),
                    ("--state-dir", os.path.join(self.root, ".limner")),
                    ("--out", os.path.join(self.root, ".limner", "x", "o.png"))], timeout=1)
            self.assertLess(time.monotonic() - t0, 10)
        self.assertEqual(limner.classify(res)[1]["code"], "timeout")
        with self.assertRaises(Exception):
            limner.run(self.root, self.cfg, ["compose"], [("--out", "-rf")])

    def test_limner_errors(self):
        def errs(**kw):
            self.config(lambda c: c["limner"].update(kw))
            return limner.limner_errors(self.cfg)
        self.assertEqual(errs(), [])
        self.assertIn("shell or an interpreter", errs(command=["bash", "-lc", "lmn"])[0])
        self.assertTrue(errs(command=["env", "lmn"]))
        self.assertTrue(errs(command=["lmn", "-e"]))
        self.assertTrue(errs(command=["lmn", "{out}"]))
        self.assertEqual(errs(command=["uv", "run", "--project", "/abs/limner", "lmn"]), [])
        self.assertIn(".claude", errs(command=[self.lmn], state_dir=".claude/limner")[0])
        self.assertIn("published", errs(state_dir="public/limner")[0])
        self.assertIn("gitignored", errs(state_dir="limner-state")[0])
        self.assertTrue(errs(state_dir="/abs"))
        self.assertTrue(errs(state_dir="../x"))
        # never part of Config.validate, never stops another command
        self.assertEqual(self.cfg.validate(), ([], []))
        out, _ = self.hrd("config-check")
        self.assertTrue(out["ok"])
        self.assertTrue(out["limner_errors"])
        self.hrd("image", "status", "--topic", TID)


class ConfigCheckTests(ImageCase):
    def test_figure_errors(self):
        self.assertEqual(images.figure_errors(self.cfg), [])
        bad = dict(FIGURE, licensed="![{alt}]({ref}) {credit} {license}")
        self.config(lambda c: c["images"].update(figure=bad))
        e = images.figure_errors(self.cfg)
        self.assertTrue(any("{license_url}" in x and "{page_url}" in x for x in e), e)
        self.assertEqual(images.kinds(self.root, self.cfg, TID)["external"]["why"], "config")
        self.config(lambda c: c["images"].update(figure=dict(FIGURE, quotation="![{alt}]({ref}) {label} {credit}")))
        self.assertTrue(any("{page_url}" in x for x in images.figure_errors(self.cfg)))
        self.config(lambda c: c["images"].update(figure=FIGURE, diagrams={"width": 100, "background": "white"}))
        self.assertEqual(len(images.figure_errors(self.cfg)), 2)

    def test_og_errors(self):
        self.write("scripts/og.mjs", "// og\n")
        self.commit("og script")
        sh(self.root, "git", "push", "-q", "origin", "HEAD:main")

        def errs(cmd):
            self.config(lambda c: c["images"].update(og={"path": "public/blog-og/{slug}.png", "command": cmd}))
            return images.og_errors(self.root, self.cfg)
        ok = ["node", "scripts/og.mjs", "--title", "{title}", "--out", "{out}"]
        self.assertEqual(errs(ok), [])
        self.assertTrue(errs(["node", "scripts/untracked.mjs", "{out}"]))
        self.assertTrue(errs(["node", "-e", "x", "{out}"]))
        self.assertTrue(errs(["bash", "-lc", "x {out}"]))
        self.assertTrue(errs(["gen", "--title={title}"]))  # a placeholder only as a whole element
        self.assertTrue(errs(["gen", "{url}"]))
        self.write("scripts/og.mjs", "// changed\n")
        self.assertIn("differs", errs(ok)[0])
        self.config(lambda c: c["images"].update(og={"path": "{images}/og.png"}))
        self.assertTrue(images.og_errors(self.root, self.cfg))


class SvgTests(unittest.TestCase):
    def wrap(self, inner, attrs='viewBox="0 0 10 10"'):
        return ('<svg xmlns="http://www.w3.org/2000/svg" %s>%s</svg>' % (attrs, inner)).encode()

    def test_extract(self):
        self.assertEqual(images.svg_texts(SVG.encode()), ["1. Apply online", "Fee 3,000 yen"])
        self.assertEqual(images.svg_texts(self.wrap('<text> </text><g fill="url(#g)"><text>a\n b</text></g>')), ["a b"])

    def test_refusals(self):
        for bad in (b'<!DOCTYPE svg [<!ENTITY x "y">]><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"/>',
                    self.wrap("<script>x</script>"), self.wrap("<foreignObject/>"), self.wrap("<image/>"),
                    self.wrap("<use/>"), self.wrap("<a/>"), self.wrap("<style>x</style>"), self.wrap("<title>t</title>"),
                    self.wrap("<desc>d</desc>"), self.wrap("<metadata/>"), self.wrap('<rect onclick="x"/>'),
                    self.wrap('<rect href="#a"/>'), self.wrap('<rect fill="url(http://x/a)"/>'),
                    self.wrap('<text font-family="Arial">a</text>'), self.wrap("", attrs=""),
                    b"<html/>", b"\xff\xfe"):
            with self.assertRaises(Exception, msg=bad):
                images.svg_texts(bad)


class PlanTests(ImageCase):
    def test_clean_plan_records_pending(self):
        out = self.plan()
        self.assertEqual(out["errors"], [], out)
        self.assertEqual(out["pending"], {"render": ["d1"], "fetch": ["e1"], "generate": [], "confirm": []})
        rec = self.state()["images"]
        self.assertTrue(rec["awaiting"])
        self.assertEqual(rec["files"]["%s/e1-lobby.jpg" % IMG], {"kind": "external", "use": "licensed"})
        self.assertEqual(rec["items"]["d1"]["status"], "pending")

    def test_check_writes_nothing(self):
        self.manifest([self.d1(id="x1")])
        out = self.plan(check=True)
        self.assertTrue(out["errors"])
        self.assertNotIn("images", self.state())
        _, p = self.hrd("image", "plan", "--topic", TID, "--check", check=False)
        self.assertEqual(p.returncode, 1)

    def errors(self, items, body=None):
        self.manifest(items)
        if body:
            self.body(**body)
        return " | ".join(self.plan(check=True)["errors"])

    def test_each_error(self):
        cases = [
            ([self.d1(id="g1", kind="diagram")], "a diagram id"),
            ([self.d1(kind="scene")], "scene images are off here (no-config)"),
            ([self.d1(id="e9")], "a diagram id"),
            ([self.d1(file="%s/x.png" % IMG)], "file must be"),
            ([self.d1(file="%s/d1-steps.jpg" % IMG, ref="/blog-images/%s/d1-steps.jpg" % SLUG)], "published as .png"),
            ([self.d1(ref="/blog-images/other/d1-steps.png")], "does not resolve"),
            ([self.d1(alt="a <b>")], "alt must be set"),
            ([self.d1(texts=[{"text": "1. Apply online", "claims": []}])], "texts differ"),
            ([self.d1(texts=[TEXTS[0], {"text": "Fee 3,000 yen", "claims": ["C9"]}])], "does not have"),
            ([self.d1(texts=[TEXTS[0], {"text": "Fee 3,000 yen", "claims": ["C2"]}])], "withdrawn"),
            ([self.d1(), self.e1(source_url="https://elsewhere.example.com/a.jpg")], "Image candidates"),
            ([self.d1(), self.e1(license="CC BY-NC 4.0")], "not one this repo allows"),
            ([self.d1(), self.e1(use="quotation", license=None)], "quotations are not allowed"),
            ([self.d1(), self.e1(use="other")], "use must be"),
            ([self.d1(), self.e1(credit="")], "credit must be set"),
            ([self.d1(), self.e1(file="%s/e1-lobby.webp" % IMG, ref="/blog-images/%s/e1-lobby.webp" % SLUG)],
             "not an extension"),
            ([self.d1(), self.e1(source_url="http://upload.wikimedia.org/x.jpg")], "public https URL"),
        ]
        for items, want in cases:
            with self.subTest(want=want):
                self.assertIn(want, self.errors(items))
        self.write("src/content/blog/%s.md" % SLUG, BODY.format(d1="", e1=""))
        self.assertIn("exactly once", self.errors([self.d1()]))

    def test_candidate_urls_match_whole_values(self):
        """m4: a prefix of a candidate URL, or the page URL used as the image, is not a candidate."""
        for bad in (dict(source_url="https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Lobby.jpg"),
                    dict(source_url=PAGE), dict(page_url=SRC)):
            self.manifest([self.d1(), self.e1(**bad)])
            self.assertIn("Image candidates", " ".join(self.plan(check=True)["errors"]), bad)

    def test_figure_errors_turn_off_their_own_kind(self):
        """m11: a missing quotation template turns only quotations off, a diagram setting only diagrams."""
        self.config(lambda c: c["images"].update(figure={k: v for k, v in FIGURE.items() if k != "quotation"}))
        k = images.kinds(self.root, self.cfg, TID)
        self.assertTrue(k["diagram"]["ok"] and k["external"]["ok"])
        self.rules({"images": {"external": {"quotation_categories": ["guide"]}}})
        self.assertTrue(images.figure_errors(self.cfg))
        k = images.kinds(self.root, self.cfg, TID)
        self.assertTrue(k["diagram"]["ok"] and k["external"]["ok"])
        self.assertFalse(k["external"]["quotation"])
        self.config(lambda c: c["images"].update(figure=FIGURE, diagrams={"width": 10}))
        k = images.kinds(self.root, self.cfg, TID)
        self.assertEqual((k["diagram"]["why"], k["external"]["ok"]), ("config", True))

    def test_rejected_url_and_limits(self):
        st = self.state()
        st["image_rejects"] = [{"id": "e1", "source_url": SRC, "reason": "watermark", "drop": False, "at": "x"}]
        store.save_state(self.root, TID, st)
        self.assertIn("rejected by a human", " ".join(self.plan(check=True)["errors"]))
        st["image_rejects"] = []
        store.save_state(self.root, TID, st)
        self.rules({"images": {"external": {"max": 0, "per_category": {"guide": 1}}, "max_total": 1}})
        e = " ".join(self.plan(check=True)["errors"])
        self.assertIn("max_total", e)
        self.manifest([self.d1(), self.e1(), self.e1(id="e2", file="%s/e2-x.jpg" % IMG, ref="/blog-images/%s/e2-x.jpg" % SLUG)])
        self.body(e1="![a](/blog-images/new-post/e1-lobby.jpg) ![b](/blog-images/new-post/e2-x.jpg)")
        self.assertIn("this category allows 1", " ".join(self.plan(check=True)["errors"]))

    def test_quotation_rules(self):
        self.rules({"images": {"external": {"quotation_categories": ["guide"], "quotation_min_chars": 1000}}})
        self.config(lambda c: c["images"].update(og={"path": "{images}/{slug}/og.png", "fallback_first_image": False}))
        self.manifest([self.d1(), self.e1(use="quotation", license=None)])
        e = " ".join(self.plan(check=True)["errors"])
        self.assertIn("quotations need 1000", e)
        self.rules({"images": {"external": {"quotation_categories": ["guide"], "quotation_min_chars": 10}}})
        self.assertEqual(self.plan(check=True)["errors"], [])
        self.manifest([self.d1(), self.e1(use="quotation")])
        self.assertIn("a quotation has no license", " ".join(self.plan(check=True)["errors"]))

    def test_unmanaged_warning_and_sweep(self):
        self.write("%s/hand.png" % IMG, big_png(), binary=True)
        out = self.plan()
        self.assertTrue(any("unmanaged images" in w and "hand.png" in w for w in out["warnings"]))
        # a hand-made PNG at a diagram's place, and a file that left the manifest: moved, never deleted
        self.write("%s/d1-steps.png" % IMG, big_png(seed=b"hand"), binary=True)
        self.plan()
        self.assertFalse(os.path.exists(os.path.join(self.root, IMG, "d1-steps.png")))
        self.assertIn("d1-steps.png", self.removed())
        self.render()
        self.manifest([self.e1()])
        self.body(d1="")
        self.plan()
        self.assertFalse(os.path.exists(os.path.join(self.root, IMG, "d1-steps.png")))
        self.assertEqual(self.removed().count("d1-steps.png"), 2)


class RenderTests(ImageCase):
    def test_render_writes_the_png_and_a_content_addressed_record(self):
        out = self.render()
        self.assertEqual(out["rendered"], [{"id": "d1", "file": "%s/d1-steps.png" % IMG, "problems": []}])
        lines, dropped = images.read_renders(self.root, TID)
        self.assertEqual((len(lines), dropped), (1, 0))
        rec = lines[0]
        self.assertEqual(rec["texts"], ["1. Apply online", "Fee 3,000 yen"])
        h = shots.file_hashes(self.root, "%s/d1-steps.png" % IMG)
        self.assertEqual((rec["png_blob"], rec["png_sha256"]), h)
        self.assertNotIn("file", rec)
        self.assertNotIn(SLUG, json.dumps(rec))
        args = [c for c in self.calls() if c[0] == "rasterize" and "herald-probe" not in json.dumps(c)][0]
        self.assertEqual(args[args.index("--width") + 1], "800")
        self.assertTrue(os.path.isabs(args[args.index("--svg") + 1]))
        self.assertEqual(self.render()["skipped"], ["d1"])  # already the render of this SVG

    def test_problems_never_record(self):
        with mock.patch.dict(os.environ, {"FAKE_LMN_EXIT": "4", "FAKE_LMN_PROBLEMS": '[{"code": "missing_glyph"}]'}):
            out = self.render()
        self.assertEqual(out["rendered"][0]["problems"][0]["code"], "missing_glyph")
        self.assertEqual(images.read_renders(self.root, TID)[0], [])
        self.plan()
        self.assertEqual(self.state()["images"]["items"]["d1"]["status"], "pending")

    def test_failure_classes(self):
        with mock.patch.dict(os.environ, {"FAKE_LMN_EXIT": "2"}):
            self.assertEqual(self.render()["failed"][0]["class"], "content")
        with mock.patch.dict(os.environ, {"FAKE_LMN_EXIT": "70"}):
            self.assertEqual(self.render()["failed"][0]["class"], "env")
        with mock.patch.dict(os.environ, {"FAKE_LMN_BADSHA": "1"}):
            self.assertEqual(self.render()["failed"][0]["code"], "record-mismatch")
        self.write(W + "/diagrams/d1.svg", SVG.replace("<rect", "<script/><rect"))
        f = self.render()["failed"][0]
        self.assertEqual((f["code"], f["class"]), ("svg", "content"))
        self.write(W + "/diagrams/d1.svg", SVG)
        os.remove(self.lmn)
        limner.reset_cache()
        f = self.render()["failed"][0]
        self.assertEqual((f["code"], f["class"]), ("limner:missing", "env"))

    def test_budget_and_branch(self):
        with mock.patch.object(images, "RENDER_START_MIN", 1000):
            self.assertEqual(self.render()["remaining"], ["d1"])
        sh(self.root, "git", "stash", "-u", "-q")
        sh(self.root, "git", "switch", "-q", "main")
        sh(self.root, "git", "switch", "-q", "-c", "other")
        sh(self.root, "git", "stash", "pop", "-q")
        with self.assertRaises(Exception):
            self.render()

    def test_texts_svg_and_drawn(self):
        out = images.texts(self.root, self.cfg, TID, "d1", source="svg")
        self.assertEqual([t["text"] for t in out["texts"]], ["1. Apply online", "Fee 3,000 yen"])
        self.assertTrue(images.texts(self.root, self.cfg, TID)["errors"])  # no render yet
        self.render()
        self.write(W + "/diagrams/d1.svg", SVG.replace("3,000", "4,000"))
        drawn = images.texts(self.root, self.cfg, TID)
        self.assertEqual([t["text"] for t in drawn["texts"]], ["1. Apply online", "Fee 3,000 yen"])  # what is drawn


class StateTests(ImageCase):
    def test_diagram_state_from_records(self):
        self.render()
        self.plan()
        st = self.state()
        it = self.d1()
        lines = images.slug_renders(self.root, self.cfg, SLUG)[0]
        self.assertEqual(images.diagram_state(self.root, self.cfg, TID, st, it, lines)[0], "ready")
        # state.json says ready, but the record decides (R3-2)
        st["images"]["items"]["d1"]["status"] = "pending"
        store.save_state(self.root, TID, st)
        self.assertEqual(images.diagram_state(self.root, self.cfg, TID, st, it, lines)[0], "ready")
        self.config(lambda c: c["images"]["diagrams"].update(width=1600))
        self.assertEqual(images.diagram_state(self.root, self.cfg, TID, st, it, lines)[0], "pending")
        self.assertEqual(images.diagram_state(self.root, self.cfg, TID, st, it, lines, strict=False)[0], "ready")
        self.config(lambda c: c["images"]["diagrams"].update(width=800))
        self.write(W + "/diagrams/d1.svg", SVG.replace("Apply", "Send"))
        self.assertEqual(images.diagram_state(self.root, self.cfg, TID, st, it, lines)[0], "pending")
        self.write(W + "/diagrams/d1.svg", SVG)
        # a broken line is no line: stricter, never looser
        with open(os.path.join(self.root, images.renders_rel(TID)), "a") as f:
            f.write("{broken\n")
        lines, dropped = images.slug_renders(self.root, self.cfg, SLUG)
        self.assertEqual(dropped, 1)
        self.assertEqual(images.diagram_state(self.root, self.cfg, TID, st, it, lines)[0], "ready")

    def test_handmade_png_and_forged_state(self):
        self.write("%s/d1-steps.png" % IMG, big_png(seed=b"hand"), binary=True)
        st = self.state()
        st["images"] = {"items": {"d1": {"kind": "diagram", "status": "ready"}}}
        store.save_state(self.root, TID, st)
        lines = images.slug_renders(self.root, self.cfg, SLUG)[0]
        self.assertEqual(images.diagram_state(self.root, self.cfg, TID, st, self.d1(), lines)[0], "pending")

    def test_external_states(self):
        self.fetched()
        led = shots.Ledger(self.root)
        self.assertEqual(images.external_state(self.root, TID, self.e1(), led), "fetched")
        images.confirm(self.root, self.cfg, TID, "e1")
        led = shots.Ledger(self.root)
        self.assertEqual(images.external_state(self.root, TID, self.e1(), led), "ready")
        # wording only: the key stays (file, source), still ready
        self.assertEqual(images.external_state(self.root, TID, self.e1(credit="Someone Else", alt="x"), led), "ready")
        # a state field saying ready, with no ledger: pending
        os.remove(os.path.join(self.root, shots.FETCHES))
        self.assertEqual(images.external_state(self.root, TID, self.e1(), shots.Ledger(self.root)), "pending")


class FetchTests(ImageCase):
    def test_fetch_logs_then_writes_keeps_icc(self):
        self.plan()
        self.route(SRC, jpeg_route())
        out = self.fetch()
        self.assertEqual(out["fetched"][0]["orientation"], "landscape")
        data = open(os.path.join(self.root, IMG, "e1-lobby.jpg"), "rb").read()
        self.assertIn(b"ICC_PROFILE", data)
        for bad in (b"GPS-HERE", b"MPF", b"c2pa", b"TRAILER"):
            self.assertNotIn(bad, data)
        recs, bad = shots.ledger_read(os.path.join(self.root, shots.FETCHES))
        self.assertEqual(bad, [])
        self.assertEqual((recs[0]["source_url"], recs[0]["final_url"], recs[0]["license"], recs[0]["width"]),
                         (SRC, SRC, "CC BY-SA 3.0", 600))
        self.assertEqual(recs[0]["blob"], shots.blob(self.root, "%s/e1-lobby.jpg" % IMG))
        origs = os.listdir(os.path.join(self.root, ".claude/herald/memory/images/originals", TID))
        self.assertEqual(len(origs), 1)
        self.assertEqual(FakeConn.log, [("upload.wikimedia.org", GLOBAL)])
        st = self.state()["images"]["items"]["e1"]
        self.assertEqual((st["status"], st["orientation"]), ("fetched", "landscape"))
        self.assertEqual(self.state()["images"]["files"]["%s/e1-lobby.jpg" % IMG]["kind"], "external")

    def test_portrait(self):
        self.route(SRC, jpeg_route(big_jpeg(400, 600)))
        self.assertEqual(self.fetch()["fetched"][0]["orientation"], "portrait")

    def code(self, resp=None, resolve=GLOBAL, **kw):
        FakeConn.log = []
        if resp is not None:
            self.route(SRC, resp)
        out = self.fetch(resolve=resolve, **kw)
        return (out["failed"][0]["code"], out["failed"][0]["class"]) if out["failed"] else None

    def test_failure_codes(self):
        cases = [
            ((404, {}, b""), ("http-404", "content")),
            ((503, {}, b""), ("http-503", "env")),
            ((429, {}, b""), ("http-429", "env")),
            ((408, {}, b""), ("http-408", "env")),
            ((403, {"Retry-After": "60"}, b""), ("retry-later", "env")),
            (jpeg_route(**{"Content-Encoding": "gzip"}), ("encoded", "content")),
            ((200, {"Content-Type": "image/svg+xml"}, b"<svg/>"), ("not-image", "content")),
            ((200, {"Content-Type": "text/html"}, b"<html>"), ("not-image", "content")),
            (jpeg_route(**{"Content-Length": "99999999"}), ("too-large", "content")),
            (jpeg_route(big_jpeg(100, 100)), ("too-small", "content")),
            (jpeg_route(big_jpeg(9000, 100)), ("too-big", "content")),
            ((200, {"Content-Type": "image/png"}, big_jpeg()), ("bad-format", "content")),
            (ConnectionRefusedError(), ("net", "env")),
            (__import__("ssl").SSLCertVerificationError("bad cert"), ("tls", "env")),
        ]
        for resp, want in cases:
            with self.subTest(want=want):
                self.assertEqual(self.code(resp), want)
        self.assertEqual(self.code(jpeg_route(), resolve=["10.0.0.7"]), ("dns-private", "content"))
        self.assertEqual(self.code(jpeg_route(), resolve=["93.184.216.34", "127.0.0.1"]), ("dns-private", "content"))
        self.assertEqual(self.code(jpeg_route(), resolve=None), ("dns-fail", "env"))
        self.assertFalse(os.path.exists(os.path.join(self.root, IMG, "e1-lobby.jpg")))  # nothing written

    def test_stream_limit_drip_animation_png_ext(self):
        self.rules({"images": {"external": {"max_bytes": 2000}}})
        self.assertEqual(self.code(jpeg_route(big_jpeg() + b"\x00" * 3000)), ("too-large", "content"))
        self.rules({})
        self.route(SRC, None)
        FakeConn.routes[("upload.wikimedia.org", "/wikipedia/commons/thumb/a/ab/Lobby.jpg/1280px-Lobby.jpg")] = \
            (200, {"Content-Type": "image/jpeg"}, big_jpeg())

        class Drip(FakeConn):
            def getresponse(self):
                return FakeResp(200, {"Content-Type": "image/jpeg"}, big_jpeg(), drip=0.05)
        with mock.patch.object(images, "FETCH_ITEM", 0.3), mock.patch.object(images, "CONNECTION", Drip), \
                mock.patch.object(images, "_resolve", return_value=GLOBAL):
            out = images.fetch(self.root, self.cfg, TID)
        self.assertEqual(out["failed"][0]["code"], "timeout")
        png_src = SRC.replace(".jpg", ".png")
        self.write(W + "/research.md", RESEARCH.replace(SRC, png_src))
        self.manifest([self.d1(), self.e1(source_url=png_src, file="%s/e1-lobby.png" % IMG,
                                          ref="/blog-images/%s/e1-lobby.png" % SLUG)])
        self.body(e1="![The office lobby](/blog-images/%s/e1-lobby.png)" % SLUG)
        self.route(png_src, (200, {"Content-Type": "image/png"}, big_png(actl=True)))
        self.assertEqual(self.fetch()["failed"][0]["code"], "animated")
        self.route(png_src, (200, {"Content-Type": "image/png"}, big_png(extra=[(b"iCCP", b"P3\x00\x00x"),
                                                                                  (b"tEXt", b"Author\x00me")])))
        self.assertTrue(self.fetch()["fetched"])
        data = open(os.path.join(self.root, IMG, "e1-lobby.png"), "rb").read()
        self.assertIn(b"iCCP", data)
        self.assertNotIn(b"tEXt", data)

    def test_redirects(self):
        other = "https://cdn.example.org/lobby.jpg"
        self.route(SRC, (302, {"Location": other}, b""))
        self.route(other, jpeg_route())
        out = self.fetch()
        self.assertTrue(out["fetched"], out)
        recs, _ = shots.ledger_read(os.path.join(self.root, shots.FETCHES))
        self.assertEqual(recs[-1]["final_url"], other)
        self.route(SRC, (302, {"Location": "http://cdn.example.org/lobby.jpg"}, b""))
        self.assertEqual(self.code(ids="e1"), ("redirect-refused", "content"))
        self.route(SRC, (302, {"Location": "https://127.0.0.1/x.jpg"}, b""))
        self.assertEqual(self.code(ids="e1"), ("redirect-refused", "content"))
        self.route(SRC, (302, {"Location": other}, b""))
        self.route(other, (301, {"Location": SRC}, b""))  # a loop: more than 3 hops
        self.assertEqual(self.code(ids="e1"), ("redirect-refused", "content"))
        # a host that resolves to a private address on the redirect hop
        self.route(SRC, (302, {"Location": other}, b""))
        self.route(other, jpeg_route())
        with mock.patch.object(images, "CONNECTION", FakeConn), \
                mock.patch.object(images, "_resolve", side_effect=[GLOBAL, ["10.1.1.1"]]):
            out = images.fetch(self.root, self.cfg, TID, "e1")
        self.assertEqual(out["failed"][0]["code"], "redirect-refused")

    def test_pinned_connection(self):
        conn = images.PinnedHTTPS("upload.wikimedia.org", "93.184.216.34", 5)
        with mock.patch("socket.create_connection", side_effect=OSError("stop")) as cc, \
                mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("10.0.0.1", 443))]):
            with self.assertRaises(OSError):
                conn.connect()
        cc.assert_called_once_with(("93.184.216.34", 443), 5)
        # every checked address, in the resolver's order: an unreachable first one (IPv6 without a
        # route) falls through to the next (review m2)
        conn = images.PinnedHTTPS("upload.wikimedia.org", ["2406:da00::1", "93.184.216.34"], 5)
        with mock.patch("socket.create_connection", side_effect=[OSError("no route"), OSError("stop")]) as cc:
            with self.assertRaises(OSError):
                conn.connect()
        self.assertEqual([c.args[0] for c in cc.call_args_list], [("2406:da00::1", 443), ("93.184.216.34", 443)])
        with mock.patch("socket.getaddrinfo", return_value=[(30, 1, 6, "", ("2406:da00::1", 443, 0, 0)),
                                                             (2, 1, 6, "", ("93.184.216.34", 443)),
                                                             (2, 1, 6, "", ("3.1.1.1", 443))]):
            self.assertEqual(images._resolve("x.example.org"), ["2406:da00::1", "93.184.216.34", "3.1.1.1"])

    def test_header_drip_hits_the_item_deadline(self):
        class SlowHead(FakeConn):
            def getresponse(self):
                time.sleep(5)  # a server dripping its headers below the socket timeout
                return FakeResp(*jpeg_route())
        t0 = time.monotonic()
        with mock.patch.object(images, "FETCH_ITEM", 0.5), mock.patch.object(images, "CONNECTION", SlowHead), \
                mock.patch.object(images, "_resolve", return_value=GLOBAL):
            out = images.fetch(self.root, self.cfg, TID)
        self.assertLess(time.monotonic() - t0, 3)
        self.assertEqual(out["failed"][0]["code"], "timeout")

    def test_whole_manifest_errors_refuse_a_fetch(self):
        self.rules({"images": {"external": {"max": 0, "per_category": {"guide": 1}}}})
        self.manifest([self.d1(), self.e1(), self.e1(id="e2", file="%s/e2-x.jpg" % IMG, ref="/blog-images/%s/e2-x.jpg" % SLUG)])
        self.body(e1="![a](/blog-images/new-post/e1-lobby.jpg) ![b](/blog-images/new-post/e2-x.jpg)")
        self.route(SRC, jpeg_route())
        with self.assertRaises(Exception) as cm:
            self.fetch()
        self.assertIn("this category allows 1", str(cm.exception))
        self.assertFalse(os.path.exists(os.path.join(self.root, shots.FETCHES)))  # nothing downloaded or logged

    def test_rejected_before_and_order(self):
        st = self.state()
        st["image_rejects"] = [{"id": "e1", "source_url": SRC, "reason": "x", "drop": False, "at": "x"}]
        store.save_state(self.root, TID, st)
        self.route(SRC, jpeg_route())
        self.assertEqual(self.code(), ("rejected-before", "content"))
        st["image_rejects"] = []
        store.save_state(self.root, TID, st)
        # a cut between the ledger line and the file: the line is there, the file is not → pending, refetch
        with mock.patch.object(images, "move_to_removed", side_effect=SystemExit("cut")):
            self.write("%s/e1-lobby.jpg" % IMG, b"junk", binary=True)
            with self.assertRaises(SystemExit):
                self.fetch()
        self.assertEqual(len(shots.ledger_read(os.path.join(self.root, shots.FETCHES))[0]), 1)
        self.assertEqual(open(os.path.join(self.root, IMG, "e1-lobby.jpg"), "rb").read(), b"junk")
        led = shots.Ledger(self.root)
        self.assertEqual(images.external_state(self.root, TID, self.e1(), led), "pending")  # the file is not the fetch


class ConfirmRejectTests(ImageCase):
    def test_confirm(self):
        self.fetched()
        with mock.patch.dict(os.environ, {"HRD_UNATTENDED": "1"}):
            with self.assertRaises(Exception):
                images.confirm(self.root, self.cfg, TID, "e1")
        with self.assertRaises(Exception):
            images.confirm(self.root, self.cfg, TID, "d1")
        out = images.confirm(self.root, self.cfg, TID, "e1")
        self.assertEqual(out["items"][0]["license"], "CC BY-SA 3.0")
        recs, _ = shots.ledger_read(os.path.join(self.root, shots.CONFIRMATIONS))
        self.assertEqual(recs[0]["id"], "e1")
        self.assertEqual(self.state()["images"]["items"]["e1"]["sha"], shots.blob(self.root, "%s/e1-lobby.jpg" % IMG))
        with self.assertRaises(Exception):  # no longer waiting
            images.confirm(self.root, self.cfg, TID, "e1")

    def test_reject_and_drop_and_refetch(self):
        self.fetched()
        self.plan()
        out = images.reject(self.root, self.cfg, TID, "e1", reason="a watermark")
        self.assertEqual(out["rejected"], ["e1"])
        st = self.state()
        self.assertEqual((st["stage"], st["last_loopback"], st["images"]["awaiting"]), ("draft", "human", False))
        self.assertEqual(st["image_rejects"][0]["source_url"], SRC)
        self.assertEqual(st.get("loopbacks", 0), 0)  # uncounted
        self.assertFalse(os.path.exists(os.path.join(self.root, IMG, "e1-lobby.jpg")))
        self.assertEqual(self.fetch()["failed"][0]["code"], "rejected-before")
        images.reject(self.root, self.cfg, TID, "e1", reason="no", drop=True)
        self.assertTrue(self.state()["image_rejects"][-1]["drop"])
        # --refetch: no reject record, the same URL may come again
        st = self.state()
        st["image_rejects"] = []
        store.save_state(self.root, TID, st)
        self.fetch()
        n = len(self.state().get("image_rejects") or [])
        images.reject(self.root, self.cfg, TID, "e1", refetch=True, reason="refetch on this machine")
        self.assertEqual(len(self.state().get("image_rejects") or []), n)
        self.assertNotIn("fetched_at", self.state()["images"]["items"]["e1"])
        with mock.patch.dict(os.environ, {"HRD_UNATTENDED": "1"}):
            with self.assertRaises(Exception):
                images.reject(self.root, self.cfg, TID, "e1", reason="x")

    def test_fail_closed_without_the_fetch_line(self):
        self.ready()
        os.remove(os.path.join(self.root, shots.FETCHES))
        probs = images.draft_problems(self.root, self.cfg, TID, self.state())
        self.assertTrue(any("no fetch record on this machine" in p for p in probs), probs)


class StagePassTests(ImageCase):
    def gate_ok(self):
        return mock.patch.object(store, "run_gate", return_value={"ok": True, "errors": [], "warnings": [],
                                                                   "prose": {"warnings": [], "stats": {}}})

    def test_draft_waits_then_passes(self):
        self.fetched()
        probs = images.draft_problems(self.root, self.cfg, TID, self.state())
        self.assertTrue(any("waiting for a human's confirmation" in p for p in probs), probs)
        images.confirm(self.root, self.cfg, TID, "e1")
        self.plan()
        self.assertEqual(images.draft_problems(self.root, self.cfg, TID, self.state()), [])
        # the attribution removed (a writer's edit): refused even after plan
        self.body(e1="![The office lobby](/blog-images/%s/e1-lobby.jpg)" % SLUG)
        self.plan()
        probs = images.draft_problems(self.root, self.cfg, TID, self.state())
        self.assertTrue(any("attribution" in p for p in probs), probs)
        self.put_snippet()
        self.plan()
        n = len(self.calls())
        with self.gate_ok():
            st = store.stage_pass(self.root, self.cfg, TID, "draft")
        self.assertFalse(st["images"]["awaiting"])
        self.assertEqual(len(self.calls()), n)  # stage pass never calls limner (P14)

    def test_rule_u_covers_an_outside_og_path(self):
        """m6: an unconfirmed fetched image put at a repo generator's OG path is caught too."""
        self.config(lambda c: c["images"].update(og={"path": "public/blog-og/{slug}.png", "command": ["gen", "{out}"]}))
        self.fetched()
        os.makedirs(os.path.join(self.root, "public/blog-og"))
        shutil.copy(os.path.join(self.root, IMG, "e1-lobby.jpg"), os.path.join(self.root, "public/blog-og/%s.png" % SLUG))
        self.assertIn("public/blog-og/%s.png" % SLUG, shots._changed_images(self.root, self.cfg, SLUG))
        probs = shots.draft_problems(self.root, self.cfg, TID, self.state())
        self.assertTrue(any("blog-og" in p for p in probs), probs)
        self.commit("wip", ".")
        hits = [p for _, p, _ in shots._range_blobs(self.root, self.cfg, SLUG)]
        self.assertIn("public/blog-og/%s.png" % SLUG, hits)

    def test_rule_u_copy_under_another_name(self):
        self.fetched()
        shutil.copy(os.path.join(self.root, IMG, "e1-lobby.jpg"), os.path.join(self.root, IMG, "copy.jpg"))
        probs = shots.draft_problems(self.root, self.cfg, TID, self.state())
        self.assertTrue(any("copy.jpg" in p for p in probs), probs)

    def test_verify_reads_the_drawn_text(self):
        self.ready()
        st = self.state()
        ver = {"images": {"texts": 1, "unsupported": []}}
        probs = images.verify_problems(self.root, self.cfg, TID, st, ver)
        self.assertTrue(any("draw 2 texts" in p for p in probs), probs)
        ver = {"images": {"texts": 2, "unsupported": [{"id": "d1", "text": "Fee 3,000 yen", "why": "x"}]}}
        self.assertTrue(any("unsupported" in p for p in images.verify_problems(self.root, self.cfg, TID, st, ver)))
        ver = {"images": {"texts": 2, "alts": 1, "unsupported": []}}
        self.assertEqual(images.verify_problems(self.root, self.cfg, TID, st, ver), [])
        # another machine without limner: unchanged diagrams pass, --amend ignores settings
        os.remove(self.lmn)
        limner.reset_cache()
        self.assertEqual(images.verify_problems(self.root, self.cfg, TID, st, ver), [])
        self.config(lambda c: c["images"]["diagrams"].update(width=1600))
        self.assertTrue(images.verify_problems(self.root, self.cfg, TID, st, ver))
        self.assertEqual(images.verify_problems(self.root, self.cfg, TID, st, ver, amend=True), [])
        # base: the SVG edited, the PNG as published → a warning only
        self.write(W + "/diagrams/d1.svg", SVG.replace("Apply", "Send"))
        self.assertEqual(images.verify_problems(self.root, self.cfg, TID, st, ver, amend=True), [])
        self.assertTrue(images.svg_drift(self.root, self.cfg, TID, st))
        # the PNG itself replaced: the drawn text is unknown
        self.write("%s/d1-steps.png" % IMG, big_png(seed=b"edited"), binary=True)
        self.assertTrue(images.verify_problems(self.root, self.cfg, TID, st, ver, amend=True))
        self.assertEqual(self.calls() and [c for c in self.calls() if c[0] == "rasterize" and "--width" in c and
                                           "1600" in c], [])  # no render was asked for

    def move_slug(self, new="c-post"):
        """`status --move new-post -> c-post` as a human does it: body, images and image paths
        moved, published.json and the topic's state point at the new slug."""
        pub = store.load_published(self.root)
        pub.setdefault("articles", []).append({"slug": new, "path": "src/content/blog/%s.md" % new, "origin": "herald",
                                               "moved_from": [{"slug": SLUG}], "current_topic_id": TID})
        store.save_published(self.root, pub)
        shutil.move(os.path.join(self.root, IMG), os.path.join(self.root, "public/blog-images", new))
        old = os.path.join(self.root, "src/content/blog/%s.md" % SLUG)
        body = open(old).read().replace("/blog-images/%s/" % SLUG, "/blog-images/%s/" % new)
        os.remove(old)
        self.write("src/content/blog/%s.md" % new, body)
        st = self.state()
        st["slug"] = new
        store.save_state(self.root, TID, st)
        return new

    def test_refresh_and_moved_slug_find_the_record(self):
        self.ready()
        lines = images.slug_renders(self.root, self.cfg, SLUG)[0]
        # a refresh topic of the same slug reads the earlier topic's records
        store.save_state(self.root, "r-0002", store.new_state("r-0002", SLUG))
        self.assertEqual(len(images.slug_renders(self.root, self.cfg, SLUG)[0]), len(lines))
        # after `status --move` the diagram is found by the move chain and passes base re-verify
        new = self.move_slug()
        st = self.state()
        self.assertEqual(images.cur_path(self.root, self.cfg, new, self.d1()["file"]),
                         "public/blog-images/%s/d1-steps.png" % new)
        self.assertEqual(images.texts(self.root, self.cfg, TID)["texts"][1]["text"], "Fee 3,000 yen")
        ver = {"images": {"texts": 2, "alts": 1, "unsupported": []}}
        # M3 (implementation review): the external attribution follows the move too
        self.assertEqual(images.verify_problems(self.root, self.cfg, TID, st, ver, amend=True), [])
        out = images.status(self.root, self.cfg, TID)
        self.assertEqual(out["snippets"][0]["in_body"], 1)
        self.assertEqual([i["status"] for i in out["items"]], ["ready", "ready"])

    def test_trim_refuses_attribution_and_image_text(self):
        from hrdlib.hashing import worktree_hash
        self.ready()
        st = self.state()
        cur = worktree_hash(self.root, self.cfg, SLUG)
        st["stage"] = "verify"
        st["stages"]["critique"] = {"body_hash": cur}
        store.save_state(self.root, TID, st)
        text = open(os.path.join(self.root, "src/content/blog/%s.md" % SLUG)).read()
        spans = images.snippet_spans(self.root, self.cfg, TID, st, text)
        self.assertEqual(text[spans[0][0]:spans[0][1]], images.snippet_text(self.cfg, self.e1(), "landscape"))

        def verify(sentence, **extra):
            self.write(W + "/verify.json", json.dumps(dict({"body_hash": cur, "counts": {
                "supported": 0, "unsupported": 1, "contradicted": 0, "unmapped": 1},
                "unsupported_sentences": [sentence], "verdicts": [
                    {"text": sentence, "verdict": "unsupported", "claims": [], "why": "no claim"}]}, **extra)))
        verify("Someone")  # a value inside the attribution (the credit)
        with self.assertRaises(Exception) as cm:
            store.trim_begin(self.root, self.cfg, TID)
        self.assertIn("overlaps an image attribution", str(cm.exception))
        verify("That is all.", images={"texts": 2, "unsupported": [{"id": "d1", "text": "Fee 3,000 yen", "why": "x"}]})
        with self.assertRaises(Exception) as cm:
            store.trim_begin(self.root, self.cfg, TID)
        self.assertIn("unsupported text in a diagram is never trimmed", str(cm.exception))
        verify("That is all.")  # the same sentence, nothing about images: the trim opens
        store.trim_begin(self.root, self.cfg, TID)
        self.assertEqual(self.state()["trims"][-1]["status"], "open")

    def test_ship5_settings_change_needs_no_render(self):
        """M2 (implementation review): after publish the repo changes diagrams.width and a human
        fixes a typo in the PR; ship §5 on a machine without limner must pass."""
        self.ready()
        st = self.state()
        st["stage"] = "publish"
        store.save_state(self.root, TID, st)
        self.config(lambda c: c["images"]["diagrams"].update(width=1600))
        os.remove(self.lmn)
        limner.reset_cache()
        s = images.status(self.root, self.cfg, TID)
        self.assertEqual(s["pending"]["render_after_push"], [])
        self.assertEqual(s["pending"]["render"], ["d1"])  # draft's strict view still sees the settings
        out = images.render(self.root, self.cfg, TID, after_push=True)
        self.assertEqual((out["skipped"], out["failed"]), (["d1"], []))
        ver = {"images": {"texts": 2, "alts": 1, "unsupported": []}}
        self.assertEqual(images.verify_problems(self.root, self.cfg, TID, self.state(), ver, amend=True), [])
        # the human edited the SVG: listed, and the render needs limner
        self.write(W + "/diagrams/d1.svg", SVG.replace("Apply", "Send"))
        self.assertEqual(images.status(self.root, self.cfg, TID)["pending"]["render_after_push"], ["d1"])
        self.assertEqual(images.render(self.root, self.cfg, TID, after_push=True)["failed"][0]["code"], "limner:missing")
        # the human replaced the PNG: listed too
        self.write(W + "/diagrams/d1.svg", SVG)
        self.write("%s/d1-steps.png" % IMG, big_png(seed=b"human"), binary=True)
        self.assertEqual(images.status(self.root, self.cfg, TID)["pending"]["render_after_push"], ["d1"])


class OgTests(ImageCase):
    def setUp(self):
        super().setUp()
        self.config(lambda c: c["images"].update(og={"path": "{images}/{slug}/og.png"}))
        self.og_path = "%s/og.png" % IMG

    def og(self, **kw):
        return images.og(self.root, self.cfg, TID, **kw)

    def test_limner_made_then_key_skips(self):
        out = self.og()
        self.assertEqual((out["status"], out["by"]), ("made", "limner"))
        self.assertTrue(os.path.exists(os.path.join(self.root, self.og_path)))
        data = json.load(open(os.path.join(self.root, W, "og.json")))
        self.assertEqual(data, {"title": "Renewal guide", "lang": "en"})
        n = len(self.calls())
        self.assertEqual(self.og()["status"], "made")
        self.assertEqual(len(self.calls()), n)  # same inputs, same file: limner not called, no probe
        st = self.state()
        st["stage"] = "publish"  # ship §5 after a human's typo fix: nothing to do, no limner (R5-1)
        store.save_state(self.root, TID, st)
        self.assertEqual(self.og()["status"], "made")
        self.assertEqual(len(self.calls()), n)
        st["stage"] = "draft"
        store.save_state(self.root, TID, st)
        self.assertEqual(images.og_draft_problems(self.root, self.cfg, TID, self.state()), [])
        self.body(d1="changed")  # body only: same key
        self.assertEqual(len(self.calls()), n)
        self.write("src/content/blog/%s.md" % SLUG, BODY.replace("Renewal guide", "Renewal guide 2026").format(
            d1="", e1=""))
        self.assertTrue(images.og_draft_problems(self.root, self.cfg, TID, self.state()))
        self.assertEqual(self.og()["status"], "made")
        self.assertIn("og.png", self.removed())  # the old card moved

    def test_off_never_holds(self):
        with mock.patch.dict(os.environ, {"FAKE_LMN_EXIT": "4", "FAKE_LMN_PROBLEMS": '[{"code": "too_small"}]'}):
            out = self.og()
        self.assertEqual((out["status"], out["why"]), ("off", "title-too-long"))
        self.assertFalse(os.path.exists(os.path.join(self.root, self.og_path)))
        n = len(self.calls())
        self.assertEqual(self.og()["why"], "title-too-long")  # a content reason is not retried
        self.assertEqual(len(self.calls()), n)
        self.assertEqual(images.og_draft_problems(self.root, self.cfg, TID, self.state()), [])
        st = self.state()
        st["images"]["og"] = {}
        store.save_state(self.root, TID, st)
        os.remove(self.lmn)
        limner.reset_cache()
        self.assertEqual(self.og()["why"], "no-limner")
        shutil.copy(os.path.join(HERE, "fake_lmn.py"), self.lmn)
        os.chmod(self.lmn, 0o755)
        limner.reset_cache()
        with mock.patch.dict(os.environ, {"FAKE_LMN_FONTS": "missing"}):
            self.assertEqual(self.og()["why"], "limner:fonts")
        limner.reset_cache()
        self.assertEqual(self.og()["status"], "made")  # an environment reason is tried again
        with mock.patch.dict(os.environ, {"FAKE_LMN_EXIT": "4", "FAKE_LMN_PROBLEMS": '[{"code": "low_contrast"}]'}):
            self.body(d1="")
            self.write("src/content/blog/%s.md" % SLUG, BODY.replace("Renewal guide", "Other").format(d1="", e1=""))
            self.assertEqual(self.og()["why"], "low_contrast")

    def test_unknown_file_draft_moves_pr_stage_needs_human(self):
        self.write(self.og_path, big_png(seed=b"agent"), binary=True)
        self.assertEqual(self.og()["status"], "made")
        self.assertIn("og.png", self.removed())
        self.write(self.og_path, big_png(seed=b"human"), binary=True)
        st = self.state()
        st["stage"] = "publish"
        store.save_state(self.root, TID, st)
        out = self.og()
        self.assertEqual((out["status"], out["unknown_file"]), ("needs-human", self.og_path))
        self.assertTrue(os.path.exists(os.path.join(self.root, self.og_path)))
        with mock.patch.dict(os.environ, {"HRD_UNATTENDED": "1"}):
            with self.assertRaises(Exception):
                self.og(human_push=True, pr=1)
        with self.assertRaises(Exception) as cm:  # no push record on this machine
            self.og(human_push=True, pr=1)
        self.assertIn("no Herald push", str(cm.exception))

    def test_human_push_accepted(self):
        self.og()
        self.commit("work", ".")
        head = sh(self.root, "git", "rev-parse", "HEAD").strip()
        os.makedirs(os.path.join(self.root, ".claude/herald"), exist_ok=True)
        from hrdlib.util import append_jsonl
        append_jsonl(store.paths(self.root)["ledger"], {"topic_id": TID, "kind": "push", "sha": head, "slug": SLUG})
        st = self.state()
        st["stage"] = "publish"
        store.save_state(self.root, TID, st)
        self.commit("stage", ".")
        self.write(self.og_path, big_png(seed=b"human"), binary=True)
        sha = self.commit("a human's OG", ".")
        sh(self.root, "git", "update-ref", "refs/remotes/origin/pr-7", sha)
        self.assertEqual(self.og()["status"], "needs-human")
        out = self.og(human_push=True, pr=7)
        self.assertEqual((out["status"], out["why"]), ("off", "human-file"))
        rec = self.state()["images"]["og"]
        self.assertEqual(rec["sha"], shots.blob(self.root, self.og_path))
        n = len(self.calls())
        self.assertEqual(self.og()["why"], "human-file")  # known now: nothing to do, no needs-human
        self.assertEqual(len(self.calls()), n)
        # a local commit is no human's push
        self.write(self.og_path, big_png(seed=b"local"), binary=True)
        self.commit("local", ".")
        with self.assertRaises(Exception):
            self.og(human_push=True, pr=7)

    def test_quotation_never_the_og(self):
        self.rules({"images": {"external": {"quotation_categories": ["guide"], "quotation_min_chars": 1}}})
        self.config(lambda c: c["images"]["og"].update(fallback_first_image=False))
        self.manifest([self.d1(), self.e1(use="quotation", license=None)])
        self.fetched()
        shutil.copy(os.path.join(self.root, IMG, "e1-lobby.jpg"), os.path.join(self.root, self.og_path))
        with self.assertRaises(Exception):
            self.og()
        self.assertTrue(any("quotation" in p for p in images.og_draft_problems(self.root, self.cfg, TID, self.state())))
        st = self.state()
        self.assertTrue(any("quotation" in p for p in images.verify_problems(self.root, self.cfg, TID, st, {}, amend=True)))

    def test_repo_generator(self):
        gen = os.path.join(self.tmp, "gen")
        with open(gen, "w") as f:
            f.write("#!/usr/bin/env python3\nimport sys, os, zlib, struct\nout = sys.argv[-1]\n"
                    "mode = open(%r).read().strip() if os.path.exists(%r) else 'ok'\n"
                    "if mode == 'fail': sys.exit(3)\n"
                    "if mode == 'side': open('stray.txt', 'w').write('x')\n"
                    "if mode == 'body': open('src/content/blog/new-post.md', 'a').write('x')\n"
                    "os.makedirs(os.path.dirname(out), exist_ok=True)\n"
                    "open(out, 'wb').write(%r)\n" % (gen + ".mode", gen + ".mode", big_png(seed=b"repo")))
        os.chmod(gen, 0o755)
        self.config(lambda c: c["images"].update(og={"path": "public/blog-og/{slug}.png",
                                                    "command": [gen, "--title", "{title}", "{out}"]}))
        path = "public/blog-og/%s.png" % SLUG
        out = self.og()
        self.assertEqual((out["status"], out["by"]), ("made", "repo"))
        # outside path: PR scope, jurisdiction and the `images` exclusion — never the hash
        from hrdlib import commits
        self.assertIn(path, commits.pr_scope_globs(self.cfg, TID, SLUG))
        self.assertIn(path, commits.pr_scope_paths(self.cfg, TID, SLUG))
        from hrdlib.hashing import worktree_hash
        h1 = worktree_hash(self.root, self.cfg, SLUG)
        self.write(path, big_png(seed=b"other"), binary=True)
        self.assertEqual(worktree_hash(self.root, self.cfg, SLUG), h1)
        self.assertTrue(images.og_excluded(self.root, self.cfg, TID, None, [path], SLUG))
        os.remove(os.path.join(self.root, path))
        open(gen + ".mode", "w").write("fail")
        self.write("src/content/blog/%s.md" % SLUG, BODY.replace("Renewal guide", "T2").format(d1="", e1=""))
        self.assertEqual(self.og()["why"], "repo:exit-nonzero")
        for mode in ("side", "body"):
            open(gen + ".mode", "w").write(mode)
            self.write("src/content/blog/%s.md" % SLUG, BODY.replace("Renewal guide", "T-" + mode).format(d1="", e1=""))
            with self.assertRaises(Exception) as cm:
                self.og()
            self.assertIn("og:side-effects", str(cm.exception))
            if os.path.exists(os.path.join(self.root, "stray.txt")):
                os.remove(os.path.join(self.root, "stray.txt"))
        # trial: the published path and the folder it made go again
        open(gen + ".mode", "w").write("ok")
        shutil.rmtree(os.path.join(self.root, "public/blog-og"), ignore_errors=True)
        out = images.og_trial(self.root, self.cfg)
        self.assertTrue(out["ok"], out)
        self.assertFalse(os.path.exists(os.path.join(self.root, "public/blog-og")))

    def test_limner_trial_leaves_nothing(self):
        out = images.og_trial(self.root, self.cfg)
        self.assertTrue(out["ok"], out)
        self.assertFalse(os.path.exists(os.path.join(self.root, IMG)))
        left = [f for dp, _, fns in os.walk(os.path.join(self.root, ".limner")) for f in fns]
        self.assertEqual(left, [])

    def published_refresh(self):
        """The article is published with a card on base; this topic now refreshes it."""
        self.og()
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-q", "-m", "publish")
        sh(self.root, "git", "push", "-q", "origin", "HEAD:main")
        sh(self.root, "git", "fetch", "-q", "origin")
        topics = store.load_topics(self.root)
        topics["topics"][0]["refresh_of"] = SLUG
        store.save_topics(self.root, topics)
        st = self.state()
        st["images"]["og"] = {}
        store.save_state(self.root, TID, st)
        return shots.blob(self.root, self.og_path)

    def base_card_in_place(self, base_blob):
        self.assertEqual(shots.blob(self.root, self.og_path), base_blob)
        self.assertEqual(sh(self.root, "git", "status", "--porcelain", "--", self.og_path), "")
        self.assertEqual(images.og_draft_problems(self.root, self.cfg, TID, self.state()), [])

    def test_kept_never_loses_the_base_card(self):
        """M1 (implementation review): a refresh made its own card, a loopback brought the base
        title back — `kept` must leave base's card in place, on every path."""
        base_blob = self.published_refresh()
        self.write("src/content/blog/%s.md" % SLUG, BODY.replace("Renewal guide", "New title").format(d1="", e1=""))
        self.assertEqual(self.og()["status"], "made")
        self.assertNotEqual(shots.blob(self.root, self.og_path), base_blob)
        self.write("src/content/blog/%s.md" % SLUG, BODY.format(d1="", e1=""))
        self.assertEqual(self.og()["status"], "kept")
        self.base_card_in_place(base_blob)
        self.assertEqual(self.og()["status"], "kept")  # the early return keeps it so
        self.base_card_in_place(base_blob)
        # the card deleted after `kept`: stage pass refuses, and `og` (early return) puts it back
        os.remove(os.path.join(self.root, self.og_path))
        self.assertTrue(images.og_draft_problems(self.root, self.cfg, TID, self.state()))
        self.assertEqual(self.og()["status"], "kept")
        self.base_card_in_place(base_blob)
        # a content `off` (title too long) on a refresh: base's card stays as well
        self.write("src/content/blog/%s.md" % SLUG, BODY.replace("Renewal guide", "T3").format(d1="", e1=""))
        with mock.patch.dict(os.environ, {"FAKE_LMN_EXIT": "4", "FAKE_LMN_PROBLEMS": '[{"code": "overflow"}]'}):
            self.assertEqual(self.og()["why"], "title-too-long")
        self.base_card_in_place(base_blob)
        os.remove(os.path.join(self.root, self.og_path))
        self.assertEqual(self.og()["why"], "title-too-long")
        self.base_card_in_place(base_blob)

    def test_pr_stage_deletion_of_the_base_card_is_asked(self):
        """n1 (review round 2): at the PR stage a human's deletion of base's card is a human's
        change — `needs-human`, never silently restored."""
        base_blob = self.published_refresh()
        self.assertEqual(self.og()["status"], "kept")
        st = self.state()
        st["stage"] = "publish"
        store.save_state(self.root, TID, st)
        os.remove(os.path.join(self.root, self.og_path))
        out = self.og()
        self.assertEqual((out["status"], out["unknown_file"]), ("needs-human", "%s (deleted)" % self.og_path))
        self.assertFalse(os.path.exists(os.path.join(self.root, self.og_path)))
        with self.assertRaises(Exception) as cm:  # taking it needs this machine's push record
            self.og(human_push=True, pr=1)
        self.assertIn("no Herald push", str(cm.exception))
        # in draft the card is Herald's to keep: put back
        st["stage"] = "draft"
        store.save_state(self.root, TID, st)
        self.assertEqual(self.og()["status"], "kept")
        self.assertEqual(shots.blob(self.root, self.og_path), base_blob)

    def test_kept_and_stale_base(self):
        # published with a card, then refreshed
        self.og()
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-q", "-m", "publish")
        sh(self.root, "git", "push", "-q", "origin", "HEAD:main")
        sh(self.root, "git", "fetch", "-q", "origin")
        topics = store.load_topics(self.root)
        topics["topics"][0]["refresh_of"] = SLUG
        store.save_topics(self.root, topics)
        st = self.state()
        st["images"]["og"] = {}
        store.save_state(self.root, TID, st)
        self.assertEqual(self.og()["status"], "kept")
        self.write("src/content/blog/%s.md" % SLUG, BODY.replace("Renewal guide", "New title").format(d1="", e1=""))
        os.remove(self.lmn)
        limner.reset_cache()
        out = self.og()
        self.assertEqual(out["status"], "off")
        self.assertTrue(self.state()["images"]["og"]["stale_base"])
        self.assertTrue(images.og_excluded(self.root, self.cfg, TID, None, [], SLUG))
        self.assertTrue(os.path.exists(os.path.join(self.root, self.og_path)))  # base's card untouched


class ExclusionTests(ImageCase):
    def test_external_images_not_lifted_by_consent(self):
        self.ready()
        self.commit("wip", ".")
        changed = [p for p in sh(self.root, "git", "diff", "--name-only", "origin/main...HEAD").split() if p]
        self.assertTrue(images.excluded_external(self.root, self.cfg, TID, None, changed))
        self.assertIn("external-images", store.blocking_exclusions(["external-images", "images"], consent=True))
        self.assertNotIn("images", store.blocking_exclusions(["external-images", "images"], consent=True))
        # diagrams only: `images` and no `external-images`
        self.manifest([self.d1()])
        st = self.state()
        st["images"]["files"] = {k: v for k, v in st["images"]["files"].items() if v["kind"] == "diagram"}
        store.save_state(self.root, TID, st)
        self.assertFalse(images.excluded_external(self.root, self.cfg, TID, None, changed))
        # unreadable manifest with records: fail closed
        self.write(W + "/images.json", "{bad")
        self.assertTrue(images.excluded_external(self.root, self.cfg, TID, None, changed))

    def test_exclusion_reasons(self):
        self.ready()
        self.write(W + "/critique.json", json.dumps({"final_round": {"verdict": "PASS"}, "audit_log": [],
                                                      "decision_log": []}))
        self.commit("wip", ".")  # the exclusion reads the committed diff
        reasons = store.exclusion_reasons(self.root, self.cfg, TID)
        self.assertIn("external-images", reasons)
        self.assertIn("images", reasons)
        self.assertIn("external-images", store.blocking_exclusions(reasons, consent=True))
        out, _ = self.hrd("auto-exclusion", "--topic", TID, "--consent")
        self.assertIn("external-images", out["blocking"])

    def test_cli(self):
        out, _ = self.hrd("image", "kinds", "--topic", TID)
        self.assertTrue(out["diagram"]["ok"])
        out, _ = self.hrd("image", "plan", "--topic", TID)
        self.assertEqual(out["pending"]["render"], ["d1"])
        out, _ = self.hrd("image", "render", "--topic", TID)
        self.assertEqual(out["rendered"][0]["id"], "d1")
        out, _ = self.hrd("image", "texts", "--topic", TID)
        self.assertEqual(len(out["texts"]), 2)
        out, _ = self.hrd("image", "status", "--topic", TID)
        self.assertEqual(out["pending"]["fetch"], ["e1"])
        _, p = self.hrd("image", "confirm", "--topic", TID, "--id", "e1", env={"HRD_UNATTENDED": "1"}, check=False)
        self.assertIn("unattended", p.stderr)
        out, _ = self.hrd("config-check")
        self.assertEqual((out["limner_errors"], out["og_errors"], out["figure_errors"]), ([], [], []))

    def test_publish_scope(self):
        self.ready()
        self.commit("wip", ".")
        self.assertEqual(images.scope_problems(self.root, self.cfg, TID, publish=True), [])
        self.assertEqual(images.scope_problems(self.root, self.cfg, TID, publish=False), [])
        self.body(e1="![The office lobby](/blog-images/%s/e1-lobby.jpg)" % SLUG)
        self.commit("drop attribution", ".")
        self.assertTrue(images.scope_problems(self.root, self.cfg, TID, publish=True))

    def test_pr_rows_and_status(self):
        self.ready()
        out = images.status(self.root, self.cfg, TID)
        self.assertTrue(out["all_ready"])
        rows = "\n".join(out["pr_rows"])
        self.assertIn("licensed CC BY-SA 3.0", rows)
        self.assertIn("2 texts, claims C1", rows)
        self.assertEqual(out["snippets"][0]["alt"], "The office lobby")
        self.assertEqual(out["snippets"][0]["in_body"], 1)

    def test_tampered_render_record(self):
        from hrdlib import commits
        self.render()
        sha = self.commit("herald push", ".")
        with open(os.path.join(self.root, images.renders_rel(TID)), "a") as f:
            f.write('{"forged": 1}\n')
        self.commit("human push", ".")
        res = commits.scope_check(self.root, self.cfg, TID, SLUG, rev="HEAD", herald_sha=sha)
        self.assertIn(images.renders_rel(TID), res["tampered"])


class GuardTests(ImageCase):
    def guard(self, tool, tool_input, env=None):
        e = dict(os.environ)
        e.update(env or {})
        payload = json.dumps({"tool_name": tool, "tool_input": tool_input, "cwd": self.root})
        p = subprocess.run([sys.executable, os.path.join(SCRIPTS, "guard.py")], input=payload,
                           capture_output=True, text=True, env=e, cwd=self.root, timeout=60)
        if not p.stdout.strip():
            return "allow"
        return json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"]

    def test_guard(self):
        un = {"HRD_UNATTENDED": "1"}
        for cmd in ("python3 .claude/herald/scripts/hrd.py image confirm --topic t0001 --id e1",
                    "python3 .claude/herald/scripts/hrd.py image reject --topic t0001 --id e1 --reason x"):
            self.assertEqual(self.guard("Bash", {"command": cmd}), "ask")
            self.assertEqual(self.guard("Bash", {"command": cmd}, un), "deny")
        self.assertEqual(self.guard("Bash", {"command": "python3 .claude/herald/scripts/hrd.py image fetch --topic t0001"}),
                         "allow")
        rr = images.renders_rel(TID)
        self.assertEqual(self.guard("Write", {"file_path": os.path.join(self.root, rr), "content": "x"}), "ask")
        self.assertEqual(self.guard("Edit", {"file_path": os.path.join(self.root, rr)}, un), "deny")
        self.assertEqual(self.guard("Bash", {"command": "echo '{}' >> %s" % rr}, un), "deny")
        for cmd in ("git clean -fd -- %s" % W, "git checkout HEAD -- %s" % W, "git add -A -- %s" % W):
            self.assertEqual(self.guard("Bash", {"command": cmd}), "allow", cmd)
        for key, val in (("limner", {"command": ["x"]}), ("images", {})):
            cfg = json.load(open(os.path.join(self.root, ".claude/herald/config.json")))
            cfg[key] = val
            self.assertEqual(self.guard("Write", {"file_path": os.path.join(self.root, ".claude/herald/config.json"),
                                                  "content": json.dumps(cfg)}), "ask", key)
        self.assertEqual(self.guard("Write", {"file_path": os.path.join(self.root, shots.FETCHES), "content": "x"}), "ask")


    def test_human_file_and_the_inbox(self):
        """0.24.1 (16 D2 §2.1): `fetch --file` asks (unattended: deny), abbreviations too; `--file
        --request` only records; nothing an agent runs writes into the inbox; reading and copying out do."""
        un = {"HRD_UNATTENDED": "1"}
        hrd_ = "python3 .claude/herald/scripts/hrd.py "
        for cmd in ("image fetch --topic t0001 --id e1 --file", "image fetch --topic t0001 --id e1 --fil",
                    "image fetch --file --topic=t0001 --id=e1", "image fetch --topic t0001 --note x --id e1 --f"):
            self.assertEqual(self.guard("Bash", {"command": hrd_ + cmd}), "ask", cmd)
            self.assertEqual(self.guard("Bash", {"command": hrd_ + cmd}, un), "deny", cmd)
        for cmd in ("image fetch --topic t0001 --id e1 --file --request", "image fetch --topic t0001 --id e1",
                    "image fetch --topic t0001 --note --file --id e1"):
            self.assertEqual(self.guard("Bash", {"command": hrd_ + cmd}), "allow", cmd)
        inbox = ".claude/herald/inbox/t0001"
        for tool, ti in (("Write", {"file_path": os.path.join(self.root, inbox, "e1.jpg"), "content": "x"}),
                         ("Edit", {"file_path": os.path.join(self.root, inbox, "s1.png")}),
                         ("NotebookEdit", {"notebook_path": os.path.join(self.root, inbox, "x.ipynb")})):
            self.assertEqual(self.guard(tool, ti), "deny", tool)
        for cmd in ("curl -o %s/e1.jpg https://example.org/a.jpg" % inbox,
                    "curl --output=%s/e1.jpg https://example.org/a.jpg" % inbox,
                    "curl -A Mozilla -o%s/e1.jpg https://example.org/a.jpg" % inbox,
                    "wget -O %s/e1.jpg https://example.org/a.jpg" % inbox,
                    "wget -P %s https://example.org/a.jpg" % inbox,
                    "cp /tmp/x.jpg %s/e1.jpg" % inbox, "mv %s/e1.jpg /tmp/x.jpg" % inbox,
                    "echo x > %s/e1.jpg" % inbox, "rm -f %s/e1.jpg" % inbox,
                    # review M2: idiomatic forms
                    "curl -sSLo %s/e1.jpg https://example.org/a.jpg" % inbox,
                    "curl -sLo %s/e1.jpg https://example.org/a.jpg" % inbox,
                    "curl -L -o %s/e1.jpg -A 'Mozilla/5.0' https://example.org/a.jpg" % inbox,
                    "curl --output-dir %s -O https://example.org/e1.jpg" % inbox,
                    "wget -qO %s/e1.jpg https://example.org/a.jpg" % inbox,
                    "cd %s && curl -O https://example.org/e1.jpg" % inbox,
                    "cd %s; wget https://example.org/e1.jpg" % inbox,
                    "python3 -c \"import shutil; shutil.copy('/tmp/x.jpg', '%s/e1.jpg')\"" % inbox,
                    "python3 -c \"import urllib.request as u; u.urlretrieve('https://x/a.jpg', '%s/e1.jpg')\"" % inbox,
                    "cp -t %s /tmp/e1.jpg" % inbox, "install -t %s /tmp/e1.jpg" % inbox,
                    "ditto /tmp/x.jpg %s/e1.jpg" % inbox, "tar -xf /tmp/a.tar -C %s" % inbox,
                    "sips -s format jpeg /tmp/x.png --out %s/e1.jpg" % inbox,
                    "cp /tmp/x.jpg ./%s/e1.jpg" % inbox, "cp /tmp/x.jpg .claude/herald/../herald/inbox/t0001/e1.jpg",
                    # review round 2: cwd-relative targets, cumulative cd, `(cd`, shell and stdin bodies
                    "cd %s && cp /tmp/x.jpg e1.jpg" % inbox, "cd %s && mv e1.jpeg e1.jpg" % inbox,
                    "cd .claude/herald && cd inbox/t0001 && curl -O https://e.org/e1.jpg",
                    "(cd %s && curl -O https://e.org/e1.jpg)" % inbox, "bash -c 'cp /tmp/x.jpg %s/e1.jpg'" % inbox,
                    "python3 - <<'PY'\nimport shutil; shutil.copy('/tmp/x.jpg', '%s/e1.jpg')\nPY" % inbox,
                    "echo 'import shutil; shutil.copy(\"/tmp/x.jpg\", \"%s/e1.jpg\")' | python3" % inbox,
                    "magick /tmp/x.png %s/e1.jpg" % inbox):
            self.assertEqual(self.guard("Bash", {"command": cmd}), "deny", cmd)
        for cmd in ("ls %s 2>/dev/null" % inbox, "cp %s/e1.jpg /tmp/look.jpg" % inbox,
                    "file %s/e1.jpg" % inbox, "curl -o /tmp/x.jpg https://example.org/a.jpg",
                    "cat %s/e1.jpg | head -c 10" % inbox, "curl -sSLo /tmp/x.jpg https://example.org/a.jpg",
                    "python3 -c \"print(open('%s/e1.jpg','rb').read(4))\"" % inbox,
                    "cd %s && ls" % inbox, "cd /tmp && curl -O https://example.org/e1.jpg",
                    "tar -tf /tmp/a.tar",
                    # review round 2: reads the old code took for writes; a head request; an outside target
                    "python3 -c \"import os; print([f.replace('.jpeg','.jpg') for f in os.listdir('%s')])\"" % inbox,
                    "python3 -c \"import json; d=json.load(open('x.json')); print(d)\" && ls %s" % inbox,
                    "python3 .claude/herald/scripts/hrd.py image status --topic t0001 | python3 -c \"import json,sys; "
                    "d=json.load(sys.stdin); print(d['note'].replace('x','y'))\" ; ls %s" % inbox,
                    "cd %s && curl -sI https://e.org/a.jpg" % inbox, "cd %s && curl -o /tmp/x.jpg https://e.org/a.jpg" % inbox,
                    "cd %s && ls; cd -" % inbox, "cd %s && cp e1.jpg /tmp/look.jpg" % inbox):
            self.assertEqual(self.guard("Bash", {"command": cmd}), "allow", cmd)


class ShotsIntegrationTests(ImageCase):
    def test_note_and_resume(self):
        self.fetched()
        st = self.state()
        st["screenshots"] = {"shots": {"s1": {"status": "pending"}}}
        note = shots.hold_note(st)
        self.assertEqual(note, "screenshots: s1 e1(confirm)")
        shots.check_note(note)
        shots.check_note("screenshots: e1(confirm)")
        with self.assertRaises(Exception):
            shots.check_note("screenshots: e1(watermark)")
        self.assertTrue(images.resume_at_collect(self.root, self.cfg, self.state()))
        self.body(d1="edited")
        self.assertFalse(images.resume_at_collect(self.root, self.cfg, self.state()))
        self.hrd("loopback", "--topic", TID, "--human")
        self.assertFalse(self.state()["images"]["awaiting"])
        _, p = self.hrd("result", "--topic", TID, "--status", "held:screenshots", "--note", "screenshots: e1(confirm)",
                        check=False)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_scan_skips_confirmed_external_and_checks_replaced(self):
        self.ready()
        self.assertEqual(shots.scan(self.root, self.cfg, SLUG), [])  # ICC kept on purpose (P15)
        files = {f: k for f, k, _ in shots.slug_files(self.root, self.cfg, SLUG)}
        self.assertEqual(files["%s/e1-lobby.jpg" % IMG], "external")
        self.write("%s/e1-lobby.jpg" % IMG, big_jpeg(), binary=True)  # a human's replacement with metadata
        found = shots.scan(self.root, self.cfg, SLUG)
        self.assertEqual([x["file"] for x in found], ["%s/e1-lobby.jpg" % IMG])
        out = shots.strip(self.root, "%s/e1-lobby.jpg" % IMG)
        self.assertTrue(out["changed"])
        self.assertNotIn(b"ICC_PROFILE", open(os.path.join(self.root, IMG, "e1-lobby.jpg"), "rb").read())

    def test_shot_manifest_warning_skips_managed_files(self):
        self.render()
        self.write(W + "/screenshots.json", json.dumps({"shots": []}))
        st = self.state()
        st["slug"] = SLUG
        _, warnings, _ = shots.check_manifest(self.root, self.cfg, TID, st, {"shots": []})
        self.assertFalse(any("d1-steps.png" in w for w in warnings), warnings)


class GateTests(ImageCase):
    def test_merge_and_hotlinks(self):
        from hrdlib import validate
        self.rules({"images": {"external": {"max": 2}}})
        ext = validate.load_rules(self.root)["images"]["external"]
        self.assertEqual(ext["max"], 2)
        self.assertIn("CC BY 4.0", ext["licenses"])
        self.assertEqual(ext["min_width"], 280)
        self.body(e1="![x](https://example.com/a.png)")
        rep = validate.validate(self.root, self.cfg, "src/content/blog/%s.md" % SLUG)
        self.assertTrue(any("hotlinked" in e for e in rep["errors"]))
        self.body(e1="![x](data:image/png;base64,iVBORw0KGgo=)")  # m5: an inlined picture
        rep = validate.validate(self.root, self.cfg, "src/content/blog/%s.md" % SLUG)
        self.assertTrue(any("data: URI" in e for e in rep["errors"]))
        self.config(lambda c: c.pop("images"))
        rep = validate.validate(self.root, self.cfg, "src/content/blog/%s.md" % SLUG)
        self.assertFalse(any("hotlinked" in e or "data: URI" in e for e in rep["errors"]))


class CostTests(ImageCase):
    def test_external_on_base_is_bounded(self):
        """M4 (implementation review): `external_on_base` reads base once per command — one `git
        grep` when nothing on base records an external image (any 0.16 repo), never a process per
        topic or per call."""
        for n in range(40):
            st = store.new_state("t%04d" % (100 + n), "post-%d" % n)
            store.save_state(self.root, "t%04d" % (100 + n), st)
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-q", "-m", "many topics")
        sh(self.root, "git", "push", "-q", "origin", "HEAD:main")
        sh(self.root, "git", "fetch", "-q", "origin")
        calls = []
        real = images._git_run

        def count(*a, **k):
            calls.append(a[1][0])
            return real(*a, **k)
        self.config(lambda c: c.pop("images"))
        images._BASE_MANAGED.clear()
        with mock.patch.object(images, "_git_run", side_effect=count):
            for n in range(40):
                self.assertEqual(images.managed_on_base(self.root, self.cfg, "post-%d" % n), [])
        self.assertEqual(calls, ["grep"])
        # with external images on base: still a fixed number of processes per command
        self.config(lambda c: c.update(images={"external": True, "figure": FIGURE}))
        self.manifest([self.e1()])
        self.body(d1="")
        self.route(SRC, jpeg_route())
        self.fetch()
        self.put_snippet()
        self.plan()
        images.confirm(self.root, self.cfg, TID, "e1")
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-q", "-m", "publish")
        sh(self.root, "git", "push", "-q", "origin", "HEAD:main")
        sh(self.root, "git", "fetch", "-q", "origin")
        calls.clear()
        with mock.patch.object(images, "_git_run", side_effect=count):
            for n in range(40):
                images.managed_on_base(self.root, self.cfg, "post-%d" % n)
            self.assertEqual(images.managed_on_base(self.root, self.cfg, SLUG), ["%s/e1-lobby.jpg" % IMG])
        self.assertEqual(calls, ["grep", "cat-file", "cat-file"])

    def test_select_and_missing_without_images_block(self):
        """The CLI paths of a 0.16 translation repo: no `images` block → no per-topic reads."""
        self.config(lambda c: c.pop("images"))
        self.config(lambda c: c.update(translations={"source": "en", "targets": [
            {"lang": "ko", "body_pattern": "{content}/ko/{slug}.md", "url_pattern": "/ko/{slug}/"}]},
            roles={"conditional": ["illustrator", "translator"]}))
        images._BASE_MANAGED.clear()
        calls = []
        real = images._git_run
        with mock.patch.object(images, "_git_run", side_effect=lambda *a, **k: calls.append(1) or real(*a, **k)):
            for n in range(25):
                images.managed_on_base(self.root, self.cfg, "post-%d" % n)
        self.assertLessEqual(len(calls), 1)


class TranslationBlockTests(ImageCase):
    def test_begin_and_missing_refuse_external_image_articles(self):
        self.ready()
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-q", "-m", "publish")
        sh(self.root, "git", "push", "-q", "origin", "HEAD:main")
        sh(self.root, "git", "fetch", "-q", "origin")
        self.assertEqual(images.managed_on_base(self.root, self.cfg, SLUG), ["%s/e1-lobby.jpg" % IMG])
        self.assertEqual(images.managed_on_base(self.root, self.cfg, "old-post"), [])
        sh(self.root, "git", "switch", "-q", "main")
        sh(self.root, "git", "merge", "-q", "--ff-only", "origin/main")
        self.config(lambda c: c.update(translations={"source": "en", "targets": [
            {"lang": "ko", "body_pattern": "{content}/ko/{slug}.md", "url_pattern": "/ko/{slug}/"}]},
            roles={"conditional": ["illustrator", "translator"]}))
        topics = store.load_topics(self.root)
        topics["topics"].append({"id": "tr-new-post-20261110", "title": "x", "translate_of": SLUG, "state": "queued", "history": [],
                                 "reverted_by": []})
        store.save_topics(self.root, topics)
        _, p = self.hrd("begin", "--topic", "tr-new-post-20261110", check=False)
        self.assertIn("external images block translation", p.stderr)
        out, _ = self.hrd("select")
        self.assertNotIn("tr-new-post-20261110", out)
        topics["topics"] = [dict(topics["topics"][0], state="published")]
        store.save_topics(self.root, topics)
        sh(self.root, "git", "branch", "-q", "-D", store.branch_name(TID, SLUG))
        store.save_published(self.root, {"articles": [{"slug": SLUG, "origin": "herald", "path": "x",
                                                       "published_at": "2026-11-01"}]})
        out, _ = self.hrd("translate", "missing")
        self.assertEqual(out["blocked"][0]["reason"], "external-images")
        self.assertEqual(out["articles"], [])
        # n2 (review round 2): the batch runner's selection drops it too
        from hrdlib import batch
        topics = store.load_topics(self.root)
        topics["topics"].append({"id": "tr-new-post-20261111", "title": "x", "translate_of": SLUG, "state": "queued",
                                 "history": [], "reverted_by": []})
        topics["topics"].append({"id": "tr-old-post-20261111", "title": "y", "translate_of": "old-post",
                                 "state": "queued", "history": [], "reverted_by": []})
        store.save_topics(self.root, topics)
        cfg = Config.load(self.root)
        self.assertEqual(batch.select_topics(self.root, cfg, 5), ["tr-old-post-20261111"])
        topics["topics"] = topics["topics"][:1]
        store.save_topics(self.root, topics)
        # m10: a refresh is refused at the candidate step, with the reason
        from hrdlib import refresh
        pc = refresh.precheck(self.root, Config.load(self.root), SLUG, clear=False)
        self.assertNotIn("update", pc["choices"])
        self.assertTrue(any("external-images" in b for b in pc["blocked"]))


@unittest.skipUnless(os.environ.get("HRD_TEST_LIMNER"), "real limner: set HRD_TEST_LIMNER to the limner argv")
class RealLimnerTests(ImageCase):
    def test_render_and_og(self):
        self.config(lambda c: c["limner"].update(command=os.environ["HRD_TEST_LIMNER"].split()))
        out = self.render()
        self.assertEqual(out["rendered"][0]["problems"], [], out)
        self.config(lambda c: c["images"].update(og={"path": "{images}/{slug}/og.png"}))
        self.assertEqual(images.og(self.root, self.cfg, TID)["status"], "made")


def setUpModule():
    if not os.environ.get("HRD_TEST_LIMNER"):
        sys.stderr.write("test_images: the real-limner test was not run (set HRD_TEST_LIMNER)\n")


# --- 0.24.1 (design/herald/16-owner-claims-and-image-provenance.md) ------------------------------

class HumanFileTests(ImageCase):
    """D2: `HRD image fetch --file` takes the file a human saved after a site refused Herald."""

    def setUp(self):
        super().setUp()
        self.plan()
        self.route(SRC, (403, {}, b""))
        self.assertEqual(self.fetch()["failed"][0]["code"], "http-403")

    def attended(self, **kw):
        from hrdlib import lock
        lock.force_unlock(self.root)
        kw.setdefault("attended", True)
        kw.setdefault("topic", TID)
        return lock.acquire(self.root, "write", **kw)

    def ff(self, request=False, ids="e1"):
        return images.fetch_file(self.root, self.cfg, TID, ids, request=request)

    def inbox(self, data=None, name="e1.jpg", age=None):
        p = os.path.join(self.root, ".claude/herald/inbox", TID, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data if data is not None else big_jpeg())
        t = time.time() + (60 if age is None else -age)
        os.utime(p, (t, t))
        return p

    def refused(self, msg, **kw):
        with self.assertRaises(Exception) as cm:
            self.ff(**kw)
        self.assertIn(msg, str(cm.exception))

    def test_only_an_attended_run_of_this_topic(self):
        from hrdlib import lock
        self.refused("attended run")  # no lock
        lock.acquire(self.root, "write")  # default in-session auto (review B2)
        self.refused("attended run", request=True)
        self.attended(attended=False, ship=True)  # a `--ship` run that is not attended
        self.refused("attended run")
        self.attended(topic="t0002")  # another topic's mark
        self.refused("attended run")
        self.attended()
        with mock.patch.dict(os.environ, {"HRD_UNATTENDED": "1"}):
            self.refused("unattended", request=True)
        self.refused("exactly one --id", ids="e1,d1")
        self.refused("not external items", ids="d1")
        _, p = self.hrd("image", "fetch", "--topic", TID, "--id", "e1", "--request", check=False)
        self.assertIn("--request goes with --file", p.stderr)
        _, p = self.hrd("image", "status", "--topic", TID, "--file", check=False)
        self.assertIn("apply only to `image fetch`", p.stderr)

    def test_request_then_file_is_taken_like_a_fetch(self):
        self.attended()
        self.refused("no request")
        out = self.ff(request=True)
        self.assertEqual((out["inbox"], out["file"]), (".claude/herald/inbox/%s" % TID, "e1.jpg"))
        self.assertFalse(os.path.exists(os.path.join(self.root, shots.FETCHES)) and
                         any(r.get("via") for r in shots.ledger_read(os.path.join(self.root, shots.FETCHES))[0]))
        self.refused("no file at .claude/herald/inbox/%s/e1.jpg" % TID)
        src = self.inbox()
        raw = open(src, "rb").read()
        out = self.ff()
        self.assertEqual((out["fetched"][0]["via"], out["fetched"][0]["after"]), ("human-file", "http-403"))
        recs, _ = shots.ledger_read(os.path.join(self.root, shots.FETCHES))
        self.assertEqual((recs[-1]["via"], recs[-1]["final_url"], recs[-1]["source_url"], recs[-1]["page_url"]),
                         ("human-file", None, SRC, PAGE))
        self.assertEqual(recs[-1]["source_sha256"], hashlib.sha256(raw).hexdigest())
        origs = os.listdir(os.path.join(self.root, ".claude/herald/memory/images/originals", TID))
        self.assertEqual(origs, ["e1-%s.jpg" % hashlib.sha256(raw).hexdigest()[:12]])
        self.assertFalse(os.path.exists(src))  # moved, never deleted
        self.assertIn("e1.jpg", self.removed())
        data = open(os.path.join(self.root, IMG, "e1-lobby.jpg"), "rb").read()
        self.assertNotIn(b"GPS-HERE", data)
        st = self.state()
        self.assertEqual((st["images"]["items"]["e1"]["status"], st["images"]["items"]["e1"]["via"]),
                         ("fetched", "human-file"))
        self.assertIn(SRC, st["fetch_ok"])
        self.assertNotIn("e1", st.get("file_requests") or {})
        # review M2: the 403 no longer makes the place's candidates used up
        b = {"images": [SRC], "licenses": {}, "place": None}
        self.assertFalse(stand_in.used_up(st, b, ["CC BY-SA 3.0"]))
        st2 = dict(st, fetch_ok=[])
        self.assertTrue(stand_in.used_up(st2, b, ["CC BY-SA 3.0"]))
        # the item waits for a human: never the agent review's
        self.put_snippet()
        self.plan()
        out = images.status(self.root, self.cfg, TID)
        self.assertEqual((out["pending"]["confirm_human"], out["pending"]["review_external"]), (["e1"], []))
        self.assertIn("/hrd resume %s" % TID, out["confirm_human_next"])
        self.assertEqual(out["note"], "screenshots: e1(human-file)")
        shots.check_note(out["note"])
        self.assertTrue(any("via human file (after http-403)" in r for r in out["pr_rows"]), out["pr_rows"])
        row = next(i for i in out["items"] if i["id"] == "e1")
        self.assertEqual((row["human_file"], row["after"]), (True, "http-403"))
        # the mark lives in the protected ledger, not in state.json (review B2.4)
        st = self.state()
        st["images"]["items"]["e1"].pop("via")
        store.save_state(self.root, TID, st)
        self.assertEqual(images.status(self.root, self.cfg, TID)["pending"]["confirm_human"], ["e1"])
        self.attended(attended=False, ship=True)
        with self.assertRaises(Exception) as cm:
            images.confirm(self.root, self.cfg, TID, "e1", agent=True)
        self.assertIn("a file a human supplied", str(cm.exception))
        with self.assertRaises(Exception) as cm:
            images.reject(self.root, self.cfg, TID, "e1", reason="x", agent=True)
        self.assertIn("a file a human supplied", str(cm.exception))
        images.confirm(self.root, self.cfg, TID, "e1")  # a human's look
        self.assertEqual(images.status(self.root, self.cfg, TID)["items"][1]["status"], "ready")

    def test_freshness_source_and_the_same_checks_as_fetch(self):
        self.attended()
        self.ff(request=True)
        self.inbox(age=3600)  # made before the request (a browser may keep the server's date)
        self.refused("save it again after the request — or touch the file")
        st = self.state()
        st["file_requests"]["e1"]["source_url"] = SRC + "?other"
        store.save_state(self.root, TID, st)
        self.inbox()
        self.refused("request it again")
        self.ff(request=True)
        self.inbox(name="e1.jpeg")  # jpg also takes jpeg
        os.remove(os.path.join(self.root, ".claude/herald/inbox", TID, "e1.jpg"))
        self.inbox(data=big_png(), name="e1.jpeg")
        self.refused("bad-format")
        self.inbox(data=big_jpeg(100, 100), name="e1.jpeg")
        self.refused("too-small")
        self.rules({"images": {"external": {"max_bytes": 2000}}})
        self.inbox(data=big_jpeg() + b"\x00" * 3000, name="e1.jpeg")
        self.refused("too-large")
        self.rules({"images": {"external": {"max": 0, "per_category": {"guide": 0}}}})
        self.refused("external images are off here")
        self.rules({})
        st = self.state()
        st["image_rejects"] = [{"id": "e1", "source_url": SRC, "reason": "x", "drop": False, "at": "x"}]
        store.save_state(self.root, TID, st)
        self.refused("rejected-before")

    def test_a_request_is_cleared_by_reject_plan_and_archive(self):
        self.attended()
        self.ff(request=True)
        self.manifest([self.d1(), self.e1(source_url=SRC + "?2")])
        self.write(W + "/research.md", RESEARCH.replace("- image: %s" % SRC, "- image: %s\n- image: %s?2" % (SRC, SRC)))
        self.plan()
        self.assertNotIn("e1", self.state().get("file_requests") or {})  # its source_url changed
        self.manifest()
        self.write(W + "/research.md", RESEARCH)
        self.plan()
        self.ff(request=True)
        shots.archive_inbox(self.root, TID, "cleaned-hold")
        self.assertFalse(self.state().get("file_requests"))
        self.ff(request=True)
        images.reject(self.root, self.cfg, TID, "e1", reason="no")
        self.assertNotIn("e1", self.state().get("file_requests") or {})

    def test_shot_import_ignores_external_ids_and_lost_record_asks_again(self):
        self.write(W + "/screenshots.json", json.dumps({"shots": [{
            "id": "s1", "file": "%s/s1-a.png" % IMG, "ref": "/blog-images/%s/s1-a.png" % SLUG, "alt": "x",
            "purpose": "p", "how": [{"step": "open it", "source": "https://docs.example.test/"}],
            "spec": {"viewport": "1280x800"}}]}))
        self.body(d1="![The two renewal steps](/blog-images/%s/d1-steps.png)\n\n![x](/blog-images/%s/s1-a.png)"
                  % (SLUG, SLUG))
        shots.plan(self.root, self.cfg, TID)
        self.inbox()
        self.inbox(name="x9.png")
        out = shots.import_(self.root, self.cfg, TID)
        self.assertFalse(any("e1.jpg" in w for w in out["warnings"]), out["warnings"])
        self.assertTrue(any("x9.png" in w for w in out["warnings"]))
        # "no fetch record on this machine" for a human's file routes to --file --request, never --refetch
        rec = {"fetched_at": "x", "key": "k", "via": "human-file"}
        why = images.fail_closed(TID, "e1", rec, shots.Ledger(self.root))
        self.assertIn("--file --request", why)
        self.assertNotIn("--refetch", why)
        self.assertIn("--refetch", images.fail_closed(TID, "e1", dict(rec, via=None), shots.Ledger(self.root)))


class RefererTests(ImageCase):
    """D2 §2.5: `Referer: <page_url>` — honest metadata, never a disguise."""

    def headers(self, page=PAGE, routes=()):
        seen = []

        class Rec(FakeConn):
            def request(self, method, path, headers=None):
                seen.append((self.host, dict(headers or {})))
                super().request(method, path, headers)
        for url, resp in routes:
            self.route(url, resp)
        with mock.patch.object(images, "CONNECTION", Rec), mock.patch.object(images, "_resolve", return_value=GLOBAL):
            images._get(SRC, 10 ** 7, time.monotonic() + 10, "Herald/0.24.1 (+https://example.test)", page)
        return seen

    def test_referer_rules(self):
        seen = self.headers(routes=[(SRC, jpeg_route())])
        self.assertEqual(seen[0][1].get("Referer"), PAGE)
        self.assertTrue(seen[0][1]["User-Agent"].startswith("Herald/"))
        same = "https://upload.wikimedia.org/other.jpg"
        seen = self.headers(routes=[(SRC, (302, {"Location": same}, b"")), (same, jpeg_route())])
        self.assertEqual([h.get("Referer") for _, h in seen], [PAGE, PAGE])  # kept on the same host
        other = "https://cdn.example.org/lobby.jpg"
        seen = self.headers(routes=[(SRC, (302, {"Location": other}, b"")), (other, jpeg_route())])
        self.assertEqual([h.get("Referer") for _, h in seen], [PAGE, None])  # dropped on another host
        for bad in ("http://commons.wikimedia.org/wiki/File:Lobby.jpg", "https://127.0.0.1/page", None):
            seen = self.headers(page=bad, routes=[(SRC, jpeg_route())])
            self.assertNotIn("Referer", seen[0][1], bad)
        self.plan()  # fetch passes the item's page_url
        seen = []
        orig = FakeConn.request

        def rec(conn, method, path, headers=None):
            seen.append(headers)
            orig(conn, method, path, headers)
        self.route(SRC, jpeg_route())
        with mock.patch.object(FakeConn, "request", rec):
            self.fetch()
        self.assertEqual(seen[0].get("Referer"), PAGE)


class AltTests(ImageCase):
    """D3: an alt is judged under verify.json `images`, with or without diagrams."""

    def test_manifest_claims(self):
        self.write(W + "/research.md", RESEARCH.replace("**C2.** withdrawn: the fee was 2,000 yen.",
                                                        "**C2.** the fee was 2,000 yen.\n- withdrawn: 2026-11-20 — gone"))
        for claims, msg in ((["C9"], "does not have"), (["C2"], "withdrawn"), ("C1", "list of claim ids")):
            self.manifest([self.d1(), self.e1(claims=claims)])
            errs = self.plan(check=True)["errors"]
            self.assertTrue(any(msg in e for e in errs), (claims, errs))
        self.manifest([self.d1(), self.e1(claims=["C1"])])
        self.assertEqual(self.plan(check=True)["errors"], [])
        self.assertEqual(images.research_claims(self.root, TID), {"C1": False, "C2": True})

    def test_verify_checks_alts_without_diagrams(self):
        self.manifest([self.e1()])
        self.body(d1="")
        self.plan()
        self.route(SRC, jpeg_route())
        self.fetch()
        self.put_snippet()
        self.plan()
        images.confirm(self.root, self.cfg, TID, "e1")
        st = self.state()
        probs = images.verify_problems(self.root, self.cfg, TID, st, {"images": {"unsupported": []}})
        self.assertTrue(any("images.alts is None" in p for p in probs), probs)
        probs = images.verify_problems(self.root, self.cfg, TID, st, {"images": {"alts": 0, "unsupported": []}})
        self.assertTrue(any("1 external and scene images" in p for p in probs), probs)
        ver = {"images": {"alts": 1, "unsupported": [{"id": "e1", "alt": True, "text": "The office lobby", "why": "x"}]}}
        probs = images.verify_problems(self.root, self.cfg, TID, st, ver)
        self.assertTrue(any("--cause alt" in p for p in probs), probs)
        self.assertEqual(images.verify_problems(self.root, self.cfg, TID, st, {"images": {"alts": 1}}), [])
        ver = {"images": {"alts": 1}, "by_lang": {"ja": {"images": {"unsupported": [{"id": "e1", "alt": True}]}}}}
        probs = images.verify_problems(self.root, self.cfg, TID, st, ver)
        self.assertTrue(any("by_lang.ja.images.unsupported" in p for p in probs), probs)

    def test_a_mapped_alt_is_refused_at_draft_and_ignored_by_coverage(self):
        self.ready()
        self.write(W + "/claims-map.json", json.dumps({"sentences": [{"text": "The office lobby", "claims": ["C1"]}]}))
        with mock.patch.object(store, "run_gate", return_value={"ok": True, "errors": [], "warnings": [],
                                                                 "prose": {"warnings": [], "stats": {}}}):
            with self.assertRaises(Exception) as cm:
                store.stage_pass(self.root, self.cfg, TID, "draft")
        self.assertIn("maps an image alt", str(cm.exception))
        from hrdlib.hashing import bundle_hash
        ver = {"body_hash": bundle_hash(self.root, self.cfg, SLUG), "verdicts": [],
               "counts": {"supported": 0, "unsupported": 0, "contradicted": 0, "unmapped": 0}}
        self.assertEqual(store.verify_coverage(self.root, self.cfg, TID, self.state(), ver)["problems"], [])
        self.write(W + "/claims-map.json", json.dumps({"sentences": [{"text": "That is all.", "claims": ["C1"]}]}))
        self.assertTrue(store.verify_coverage(self.root, self.cfg, TID, self.state(), ver)["problems"])


class AltFixTests(ImageCase):
    """D3 §3.2: an alt-only verify gap — `HRD loopback --cause alt`, uncounted, checked at the draft pass."""

    def gate_ok(self):
        return mock.patch.object(store, "run_gate", return_value={"ok": True, "errors": [], "warnings": [],
                                                                   "prose": {"warnings": [], "stats": {}}})

    def call(self, *argv):
        import contextlib
        import io
        sys.path.insert(0, SCRIPTS)
        import hrd
        buf, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err), self.gate_ok():
            try:
                hrd.main(list(argv))
            except SystemExit as e:
                if e.code:
                    return None, err.getvalue()
        return json.loads(buf.getvalue()), err.getvalue()

    def verify(self, unsupported=None, **extra):
        from hrdlib.hashing import bundle_hash
        ver = {"body_hash": bundle_hash(self.root, self.cfg, SLUG), "verdicts": [],
               "counts": {"supported": 0, "unsupported": 0, "contradicted": 0, "unmapped": 0},
               "images": {"texts": 2, "alts": 1, "unsupported": unsupported if unsupported is not None else
                          [{"id": "e1", "alt": True, "text": "The office lobby", "why": "a hall of a museum?"}]}}
        ver.update(extra)
        self.write(W + "/verify.json", json.dumps(ver))
        self.write(W + "/verify.md", "alts")

    def to_alt_gap(self):
        from hrdlib.hashing import worktree_hash
        self.ready()
        with self.gate_ok():
            store.stage_pass(self.root, self.cfg, TID, "draft")
        rnd = store.audit_round(self.root, self.cfg, TID)["round"]
        self.write(W + "/critique.md", "ok")
        self.write(W + "/critique.json", json.dumps({"final_round": {
            "round": 1, "verdict": "PASS", "audit": {"blocker": 0, "major": 0}, "dismissed": {"blocker": 0, "major": 0},
            "audit_round": rnd, "body_hash": worktree_hash(self.root, self.cfg, SLUG)}, "decision_log": []}))
        store.stage_pass(self.root, self.cfg, TID, "critique")
        self.verify()
        with self.assertRaises(Exception) as cm:
            store.stage_pass(self.root, self.cfg, TID, "verify")
        self.assertIn("--cause alt", str(cm.exception))

    def new_alt(self, alt="A large hall with a ticket counter", **kw):
        self.manifest([self.d1(), self.e1(alt=alt, **kw)])
        self.put_snippet()
        self.plan()

    def signals(self, kind):
        p = os.path.join(self.root, ".claude/herald/signals.jsonl")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [json.loads(x) for x in f]

    def test_uncounted_alt_fix_carries_critique_and_goes_to_verify(self):
        self.to_alt_gap()
        out, err = self.call("loopback", "--topic", TID, "--cause", "alt", "--note", "museum")
        self.assertIsNotNone(out, err)
        self.assertEqual((out["loopbacks"], out["counted"], out["alt_fix"], out["ids"], out["stage"]),
                         (0, False, 1, ["e1"], "draft"))
        st = self.state()
        self.assertEqual((st.get("loopbacks"), st["alt_fixes"][-1]["status"]), (0, "open"))
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".claude/herald/memory/alt-fix", TID, "images.json")))
        kinds = [r["kind"] for r in self.signals("x")]
        self.assertIn("alt-fix", kinds)
        self.assertNotIn("verify-gap", kinds)
        self.assertNotIn("escalation", kinds)
        self.new_alt()
        with self.gate_ok():
            st = store.stage_pass(self.root, self.cfg, TID, "draft")
        self.assertEqual(st["stage"], "verify")  # no critique, no audit round
        self.assertEqual((st["alt_fixes"][-1]["status"], st["stages"]["critique"]["carried"]), ("done", "alt-fix"))
        self.assertEqual(st.get("audit_rounds"), 1)
        # review round 2: the entry keeps the alt before → after for the ship summary
        self.assertEqual(st["alt_fixes"][-1]["alts"], {"e1": ["The office lobby", "A large hall with a ticket counter"]})
        self.assertNotIn("claims", st["alt_fixes"][-1])
        self.verify(unsupported=[])
        store.stage_pass(self.root, self.cfg, TID, "verify")
        self.assertEqual(store.entry_check(self.root, self.cfg, self.state(), "publish"), [])
        # verify is bound to images.json: a manifest change after it blocks publish
        self.manifest([self.d1(), self.e1(alt="A large hall with a ticket counter", claims=["C1"])])
        self.assertTrue(any("images.json changed" in p for p in
                            store.entry_check(self.root, self.cfg, self.state(), "publish")))

    def test_claims_only_fix_needs_a_fresh_verify(self):
        self.to_alt_gap()
        self.call("loopback", "--topic", TID, "--cause", "alt")
        self.manifest([self.d1(), self.e1(claims=["C1"])])
        self.plan()
        with self.gate_ok():
            store.stage_pass(self.root, self.cfg, TID, "draft")
        self.assertEqual(self.state()["alt_fixes"][-1]["claims"], {"e1": [[], ["C1"]]})
        with self.assertRaises(Exception) as cm:  # the same verify.json judged the old manifest
            store.stage_pass(self.root, self.cfg, TID, "verify")
        self.assertIn("older images.json", str(cm.exception))
        self.verify(unsupported=[])
        store.stage_pass(self.root, self.cfg, TID, "verify")

    def test_draft_pass_refuses_anything_but_the_listed_alts(self):
        self.to_alt_gap()
        self.call("loopback", "--topic", TID, "--cause", "alt")
        # another field of the item
        self.new_alt(purpose="changed")
        with self.gate_ok(), self.assertRaises(Exception) as cm:
            store.stage_pass(self.root, self.cfg, TID, "draft")
        self.assertIn("an alt fix changes only the listed alts", str(cm.exception))
        # another item's alt
        self.manifest([self.d1(alt="Changed steps"), self.e1()])
        self.body(d1="![Changed steps](/blog-images/%s/d1-steps.png)" % SLUG,
                  e1=images.snippet(self.root, self.cfg, TID, "e1")["snippet"])
        self.plan()
        with self.gate_ok(), self.assertRaises(Exception) as cm:
            store.stage_pass(self.root, self.cfg, TID, "draft")
        self.assertIn("d1 changed", str(cm.exception))
        # body text outside the snippet
        self.manifest()
        self.new_alt()
        path = os.path.join(self.root, "src/content/blog/%s.md" % SLUG)
        self.write("src/content/blog/%s.md" % SLUG, open(path).read().replace("That is all.", "That is it."))
        self.plan()
        with self.gate_ok(), self.assertRaises(Exception) as cm:
            store.stage_pass(self.root, self.cfg, TID, "draft")
        self.assertIn("more than the listed snippets", str(cm.exception))
        self.write("src/content/blog/%s.md" % SLUG, open(path).read().replace("That is it.", "That is all."))
        self.plan()
        with self.gate_ok():
            self.assertEqual(store.stage_pass(self.root, self.cfg, TID, "draft")["stage"], "verify")

    def test_eligibility_cap_and_supersede(self):
        self.to_alt_gap()
        for unsupported, extra, msg in (
                ([{"id": "d1", "text": "Fee 3,000 yen", "why": "x"}], {}, "other image text"),
                (None, {"counts": {"supported": 0, "unsupported": 1, "contradicted": 0, "unmapped": 1},
                        "unsupported_sentences": ["That is all."],
                        "verdicts": [{"text": "That is all.", "verdict": "unsupported", "claims": [], "why": "x"}]},
                 "unsupported or contradicted"),
                (None, {"unsupported_qualifiers": ["That is all."]}, "unsupported_qualifiers"),
                ([], {}, "is empty")):
            self.verify(unsupported, **extra)
            out, err = self.call("loopback", "--topic", TID, "--cause", "alt")
            self.assertIsNone(out)
            self.assertIn(msg, err)
        self.verify()
        st = self.state()
        st["translation"] = {"langs": ["ja"]}
        store.save_state(self.root, TID, st)
        out, err = self.call("loopback", "--topic", TID, "--cause", "alt")
        self.assertIn("not for a translated topic", err)
        with self.assertRaises(Exception) as cm:  # a tr- topic: `--cause verify`
            store.alt_fix_begin(self.root, self.cfg, "tr-new-post-20261122", {"stage": "verify", "slug": SLUG})
        self.assertIn("not for a translated topic", str(cm.exception))
        st.pop("translation")
        store.save_state(self.root, TID, st)
        self.assertIsNotNone(self.call("loopback", "--topic", TID, "--cause", "alt")[0])
        # the same verify result again
        st = self.state()
        st["stage"] = "verify"
        st["alt_fixes"][-1]["status"] = "done"
        store.save_state(self.root, TID, st)
        out, err = self.call("loopback", "--topic", TID, "--cause", "alt")
        self.assertIn("already answered by an alt fix", err)
        self.verify([{"id": "e1", "alt": True, "text": "The office lobby", "why": "again"}])
        self.assertIsNotNone(self.call("loopback", "--topic", TID, "--cause", "alt")[0])
        # another loopback closes the open fix (R3 M2)
        out, _ = self.call("loopback", "--topic", TID, "--human")
        self.assertEqual(self.state()["alt_fixes"][-1]["status"], "superseded")
        self.assertFalse(os.path.isdir(os.path.join(self.root, ".claude/herald/memory/alt-fix", TID)))
        # past the cap
        st = self.state()
        st["stage"] = "verify"
        store.save_state(self.root, TID, st)
        self.verify([{"id": "e1", "alt": True, "text": "The office lobby", "why": "third"}])
        out, err = self.call("loopback", "--topic", TID, "--cause", "alt")
        self.assertIn("2 alt fixes already", err)

    def test_a_hold_closes_it_on_the_branch_and_an_interrupted_one_resumes(self):
        """review M1: a preserved hold commits <w> on the branch and switches to base — the state is not
        in the checkout there; the hold closes the fix on the branch first (`HRD alt-fix --close`, the
        batch runner in its wip commit). An interrupted run resumes with the illustrator alone."""
        from hrdlib import batch
        self.to_alt_gap()
        self.call("loopback", "--topic", TID, "--cause", "alt")
        br = store.branch_name(TID, SLUG)
        self.commit("wip", ".")
        sh(self.root, "git", "switch", "-q", "main")
        self.assertFalse(os.path.exists(os.path.join(self.root, W, "state.json")))
        store.close_alt_fix_on_hold(self.root, TID)  # on base: nothing to read, never an error
        out, err = self.call("state", "--topic", TID, "--state", "held", "--reason", "needs-human", "--note", "human: x")
        self.assertIsNotNone(out, err)
        sh(self.root, "git", "switch", "-q", br)
        self.assertEqual(self.state()["alt_fixes"][-1]["status"], "open")  # resumed: the illustrator alone
        self.new_alt()
        with self.gate_ok():
            self.assertEqual(store.stage_pass(self.root, self.cfg, TID, "draft")["stage"], "verify")
        st = self.state()  # another open fix, held: closed on the branch
        st["stage"], st["alt_fixes"][-1]["status"] = "draft", "open"
        store.save_state(self.root, TID, st)
        out, err = self.call("alt-fix", "--topic", TID, "--close")  # review round 2: a close names its hold
        self.assertIsNone(out)
        self.assertIn("--hold", err)
        out, err = self.call("alt-fix", "--topic", TID, "--close", "--hold", "whenever")
        self.assertIn("one of", err)
        out, _ = self.call("alt-fix", "--topic", TID, "--close", "--hold", "needs-human")
        self.assertEqual((out["closed"], out["alt_fix"]), (True, "superseded"))
        self.assertEqual(self.state()["alt_fixes"][-1]["hold"], "needs-human")
        n = self.state().get("loopbacks", 0)
        with self.gate_ok():  # a recorded hold costs nothing at the next draft pass
            store.stage_pass(self.root, self.cfg, TID, "draft")
        self.assertEqual(self.state().get("loopbacks", 0), n)
        st = self.state()
        st["alt_fixes"][-1]["status"] = "open"
        store.save_state(self.root, TID, st)
        batch.preserve_wip(self.root, self.cfg, TID)  # the batch runner's wip commit
        committed = json.loads(sh(self.root, "git", "show", "%s:%s/state.json" % (br, W)))
        self.assertEqual(committed["alt_fixes"][-1]["status"], "superseded")

    def test_legacy_mapped_alt_counts_and_flags(self):
        """review MINOR 2, 3, 6, 8: a map entry that is another item's alt may leave the map; any other
        image problem keeps the fix closed; a done fix excludes the PR as `alt-fixed` (consent accepts)."""
        self.to_alt_gap()
        # a map that mapped an alt before 0.24.1 (t0010-shaped): here the diagram's, an item not listed
        self.write(W + "/claims-map.json", json.dumps({"sentences": [{"text": "The two renewal steps", "claims": []}]}))
        verdict = [{"text": "The two renewal steps", "verdict": "not-factual", "claims": [], "why": "a label"}]
        self.verify(verdicts=verdict, images={"texts": 2, "alts": 0, "unsupported": [
            {"id": "e1", "alt": True, "text": "The office lobby", "why": "x"}]})
        out, err = self.call("loopback", "--topic", TID, "--cause", "alt")
        self.assertIn("images.alts is 0", err)
        self.verify(verdicts=verdict)
        out, err = self.call("loopback", "--topic", TID, "--cause", "alt", "--lang", "ja")
        self.assertIn("do not go with --cause alt", err)
        self.assertIsNotNone(self.call("loopback", "--topic", TID, "--cause", "alt")[0])
        self.write(W + "/claims-map.json", json.dumps({"sentences": []}))  # the legacy entry (d1's alt) goes
        self.new_alt()
        with self.gate_ok():
            self.assertEqual(store.stage_pass(self.root, self.cfg, TID, "draft")["stage"], "verify")
        st = self.state()
        self.assertIn("alt-fixed", store.auto_exclusion({}, st))
        self.assertEqual(store.blocking_exclusions(["alt-fixed"], consent=True), [])
        self.assertEqual(store.blocking_exclusions(["alt-fixed"]), ["alt-fixed"])
        # review round 2: a later critique of another body ends `alt-fixed`
        from hrdlib.hashing import worktree_hash
        st["stage"] = "critique"
        store.save_state(self.root, TID, st)
        self.write("src/content/blog/%s.md" % SLUG, open(os.path.join(self.root, "src/content/blog/%s.md" % SLUG))
                   .read().replace("That is all.", "That is it."))
        rnd = store.audit_round(self.root, self.cfg, TID)["round"]
        self.write(W + "/critique.json", json.dumps({"final_round": {
            "round": 2, "verdict": "PASS", "audit": {"blocker": 0, "major": 0}, "dismissed": {"blocker": 0, "major": 0},
            "audit_round": rnd, "body_hash": worktree_hash(self.root, self.cfg, SLUG)}, "decision_log": []}))
        st = store.stage_pass(self.root, self.cfg, TID, "critique", amend=True)
        self.assertEqual(st["alt_fixes"][-1]["status"], "superseded")
        self.assertNotIn("alt-fixed", store.auto_exclusion({}, st))

    def test_lost_snapshot_or_hold_supersede_and_the_normal_rules_apply(self):
        self.to_alt_gap()
        self.call("loopback", "--topic", TID, "--cause", "alt")
        shutil.rmtree(os.path.join(self.root, ".claude/herald/memory/alt-fix", TID))
        self.new_alt()
        with self.gate_ok():
            st = store.stage_pass(self.root, self.cfg, TID, "draft")
        self.assertEqual((st["stage"], st["alt_fixes"][-1]["status"]), ("critique", "superseded"))
        # review round 2: closed outside the counted routes → the draft pass counted a loopback
        self.assertEqual((st["loopbacks"], st["alt_fixes"][-1]["charged"]), (1, True))
        gaps = [r for r in self.signals("x") if r["kind"] == "verify-gap"]
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["data"]["loopback"], 1)
        store.close_alt_fix_on_hold(self.root, TID)  # nothing open: a no-op
        st = self.state()
        st["alt_fixes"].append({"status": "open", "ids": ["e1"]})
        store.save_state(self.root, TID, st)
        store.close_alt_fix_on_hold(self.root, TID)
        self.assertEqual(self.state()["alt_fixes"][-1]["status"], "superseded")


if __name__ == "__main__":
    unittest.main()
