"""`check_assets.py <video> --output <o>` — the board stage's check (m1-plan §9, J73 · J81): s2v check run by Studio
(`unread-word` fails, STAGE_CHECKS board), content and voice unchanged since ②, the checked assets still the recorded
ones, and every picture the script shows (inspect's files of kind image · video · thumbnail):
- every file kind but recording · voice · font · bgm counts as a picture, the frontmatter logo too, and a kind Studio
  does not know as well (closed side, X1); fonts and music are listed in the details as information;
- a usable assets.json entry by its `script_src` (J73), inside the repository, PNG or JPEG by its bytes, and the same
  sha256 assets.json recorded;
- a CREDITS.yaml entry whose sha256 is the file's and whose hash is the one the person approved (`state.py credit`) —
  by the person: a proxy-mode credit counts only inside the proxy session (X2);
  entries with consent · originality_checked · ai_generated: true are not supported in M1;
- in a public video, an image whose scope is third-party or unknown needs `public_ok: true` and a license (`TODO` ·
  `see README` only with `license_checked: true`), and an internal image (check_scope's flag) is refused whatever its
  credit; in an internal video only third-party needs a license and nothing needs `public_ok` (every picture still
  needs the person's CREDITS entry, J131);
- a board capture (`assets/capture-<name>.png`, stdo/capture/shots.py) is a picture like the others: its record and
  files as capture.py wrote them, its floor judged now (`scope`), never internal in a public video, and a CREDITS entry
  whose `source` and `captured_at` are the capture's;
- the brand's look (0.0.26, stdo/look.py): brand.json committed, the theme's accent, the brand logo (a picture too: its
  CREDITS entry has the floor `public/brand.json logo (committed in the harness)`) and no presenter layout without
  character art;
- 0.2.8: no `::video` block (claims/check.video_problems), and the marked teaching-note blocks still the ones ①
  approved (`note_problems`: board puts no cue or attribute on them);
- 0.2.9: a generated video (`::video{gen}`) only with the repository's consent (stdo/clips.py; never in this
  version) — then every clip key the output shows is `recorded` (clips.key_state: the person's pick of the clip s2v
  shows, or the kept fallback) and its from= and fallback pictures follow the rules above; a picked clip has the
  person's CREDITS entry of its bytes (credits.ai_item, built by Studio) and no entry of a clip no longer shown stays
  (state.py credit-prune)."""

import os

from . import credits, look, s2vlint, sandbox
from .capture import shots
from .claims import check as check_mod, notes
from .claims.brief import assets_problem
from .source import assets as assets_mod, imgformat
from .state import schema, stagechecks
from .state.hashes import file_sha

# every kind s2v inspect lists is a picture except these (s2v inspect.ts files.sha(…, kind)); a kind Studio does not
# know is a picture too — closed side (M1g review X1: the frontmatter logo is kind `logo`)
NOT_PICTURES = ("recording", "voice", "font", "bgm")


def is_picture(kind):
    kinds = [k for k in str(kind or "").split(",") if k]
    return not kinds or any(k not in NOT_PICTURES for k in kinds)


def picture_problems(repo, vdir, state, ins, proxy=False, env=None):
    """Problems of every picture the script shows. `proxy`: this is the sandbox proxy session (a credit approved by
    proxy counts only there — M1g review X2). `env`: the environment the overlay is found with (this process's)."""
    out = []
    bl = look.brand_logo(repo, vdir)
    data = assets_mod.read(vdir)
    usable = credits.assets_by_src(data, bl)
    shots_ = shots.for_repo(repo, vdir, state, env)  # board captures (assets/capture-<name>.png): never a source's
    public = state.get("scope") != "internal"  # the closed side: anything but internal is checked as public
    internal = {i.get("script_src") for i in (data or {}).get("images") or []
                if isinstance(i, dict) and i.get("internal") is True and i.get("script_src")}
    unjudged = {i.get("script_src") for i in (data or {}).get("images") or []  # a video begun before the flag
                if isinstance(i, dict) and "internal" not in i and i.get("script_src")}
    cred, why = credits.read(os.path.join(vdir, credits.FILE))
    if why:
        out.append(why)
        cred = {}
    approved = state.get("credits") or {}
    real_top = os.path.realpath(repo)
    for f in ins.get("files") or []:
        if not isinstance(f, dict) or not is_picture(f.get("kind")):
            continue
        p = f.get("path")
        a = usable.get(p)
        cap = shots_.get(p) if a is None else None
        if cap is not None:
            if cap["status"] != "ok":
                out.append("%s: the board capture %s is not usable (%s) — run capture.py shot %s %s again"
                           % (p, cap["capture"], cap["reason"], state.get("video"), cap["capture"]))
                continue
            if public and cap["internal"]:
                out.append("%s is an internal picture (%s): a public video cannot show it" % (p, cap["internal_reason"]))
                continue
            a = cap
        if public and p in internal:
            out.append("%s is an internal image (made inside the organization): a public video cannot show it" % p)
            continue
        if public and p in unjudged:
            out.append("%s was checked before images could be internal — run check_scope.py again (the source "
                       "stage)" % p)
            continue
        if a is None:
            out.append(look.logo_reason(bl, p) and "%s: %s" % (p, look.logo_reason(bl, p)) or
                       "%s is not a usable image of work/assets.json (use its script_src)" % p)
            continue
        full = os.path.normpath(os.path.join(vdir, p))
        real = os.path.realpath(full)
        if not real.startswith(real_top.rstrip(os.sep) + os.sep):
            out.append("%s is outside the repository" % p)
            continue
        try:
            with open(real, "rb") as fh:
                data = fh.read()
        except OSError:
            out.append("%s cannot be read" % p)
            continue
        if imgformat.detect(data)[0] not in imgformat.USABLE:
            out.append("%s is not PNG or JPEG by its bytes" % p)
        sha = file_sha(real)
        if sha != a.get("sha256"):
            out.append(("%s: the brand logo changed while checking — run the check again" % p) if a.get("brand") else
                       "%s changed since resolve_assets (its sha is not assets.json's) — run the source stage again"
                       % p)
        e = cred.get(p)
        if e is None:
            out.append("%s has no CREDITS entry (every picture of a%s video needs one, your own too)"
                       % (p, " public" if public else "n internal"))
            continue
        rec = approved.get(p)
        if not isinstance(rec, dict) or rec.get("hash") != credits.entry_hash(e):
            out.append("%s: its CREDITS entry is not the one the person approved — credit-preview, ask, credit" % p)
        elif rec.get("approved_by") != "human" and not proxy:
            out.append("%s: its credit was approved in the proxy mode — the person runs `state.py credit` for it "
                       "again (credit-preview, ask, credit)" % p)
        if e.get("sha256") != sha:
            out.append("%s: the file is not the one its CREDITS entry was approved for" % p)
        if cap is not None and e.get("floor") != cap["floor_text"]:  # judged now: a settings change moves it
            out.append("%s: its CREDITS entry's floor %s is not the capture's floor now (%s) — credit-preview, ask, "
                       "credit" % (p, e.get("floor"), cap["floor_text"]))
        if cap is not None and any(e.get(k) != v for k, v in shots.credit_fields(cap).items()):
            out.append("%s: its CREDITS entry is not of this capture (source and captured_at) — credit-preview, ask, "
                       "credit" % p)
        u = credits.unsupported(e)
        if u:
            out.append("%s: %s" % (p, u))
        scope = a.get("scope") or a.get("floor") or "unknown"
        if scope in ("third-party", "unknown") and (public or scope == "third-party"):
            if public and e.get("public_ok") is not True:
                out.append("%s is %s: a public video needs public_ok: true in its CREDITS entry" % (p, scope))
            lic = e.get("license")
            if not isinstance(lic, str) or not lic.strip():
                out.append("%s is %s: it needs a license" % (p, scope))
            elif lic in credits.LICENSE_UNCHECKED and e.get("license_checked") is not True:
                out.append("%s: license %r needs license_checked: true" % (p, lic))
    return out


def _cred(vdir):
    return credits.read(os.path.join(vdir, credits.FILE))[0]


NOTES_CHANGED = "the teaching-note blocks changed since ① — board puts no cue or attribute on a marked teaching-note " \
                "block or its paragraph; any other change to them goes back through verify"


def note_problems(state, lang, cur, text):
    """0.2.8: the marked teaching-note blocks (collect's `notes`, which ① binds) are the ones ① approved — else one
    problem with where board likely touched them (a cue in a marked paragraph, attributes on a marked card), so the
    work goes back at once instead of through the router's loop."""
    rec1 = ((state.get("langs") or {}).get(lang) or {}).get("approved", {}).get("1")
    if not isinstance(rec1, dict):
        return []
    if (rec1.get("tuple") or {}).get("notes") == cur.get("notes"):
        return []
    spots = notes.touched(text)
    return [NOTES_CHANGED + (": " + "; ".join(spots) if spots else "")]


SPEC_CHANGED = ("board does not change a generated video's gen=, from=, fallback=, seconds=, takes=, seed=, aspect= or "
                "bg= — they are the script's, approved at ① (back to /std script)")


def spec_problems(state, lang, cur):
    """0.2.10: the generated videos' attributes (collect's `clips_spec`, which ① binds) are the ones ① approved — else
    the board check fails at once (the router would send the work back to verify)."""
    rec1 = ((state.get("langs") or {}).get(lang) or {}).get("approved", {}).get("1")
    if not isinstance(rec1, dict):
        return []
    if (rec1.get("tuple") or {}).get("clips_spec") == cur.get("clips_spec"):
        return []
    return [SPEC_CHANGED]


def check(repo, vdir, state, lang, ctx, output, providers, env, runner, committed=False):
    """(result, details, cur). `committed`: the video commit's run (D19) — the consent is the committed record judged
    by itself (clips.record_consent), not against this machine's lock."""
    problems = []
    fail_unread = schema.STAGE_CHECKS["board"]["fail_unread"]
    res = s2vlint.run(ctx["s2v_path"], ctx["script"], "check", env=env, runner=runner, lang=lang,
                      fail_unread=fail_unread, fail_cues=schema.STAGE_CHECKS["board"]["fail_cues"])
    problems += res.problems(os.path.relpath(stagechecks.path(vdir, lang, "board", output), repo))
    ins = providers.inspect(ctx)
    cur = providers.collect(ctx, state, lang, ins=ins)
    rec2 = state["langs"][lang]["approved"].get("2")
    if not isinstance(rec2, dict):
        problems.append("② is not approved yet")
    else:
        for k in ("content", "voice"):
            if rec2["tuple"].get(k) != cur.get(k):
                problems.append("the script's %s changed since ② (board changes only how it looks)" % k)
    why = assets_problem(vdir, state)
    if why:
        problems.append(why)
    from . import clips as clips_mod
    proxy = sandbox.active(env or {}, repo)
    consent = clips_mod.record_consent(repo) if committed else clips_mod.repo_consent(repo, ctx.get("s2v_path"))
    pics = ins  # 0.2.9: with generated videos on, their from= and fallback pictures follow the picture rules too
    if consent[0] == "ok" and clips_mod.clip_images(ins):
        pics = dict(ins, files=list(ins.get("files") or []) + clips_mod.clip_images(ins))
    problems += picture_problems(repo, vdir, state, pics, proxy=proxy, env=env)
    try:
        with open(ctx["script"], encoding="utf-8") as f:
            text = f.read()
    except OSError:
        text = ""
    problems += look.problems(repo, vdir, ins, text, output)  # the brand's look (0.0.26 P16)
    problems += check_mod.video_problems(text, ins, res.diagnostics, stage="board", consent=consent)
    if consent[0] == "ok":  # 0.2.9: every clip the output shows has the person's pick or kept fallback
        problems += clips_mod.translation_problems(vdir, state, lang, ctx, providers, ins)  # 0.2.10 (D16)
        problems += spec_problems(state, lang, cur)  # 0.2.10: the generation's attributes are ①'s
        problems += clips_mod.board_problems(state, ins, output, proxy, vdir=vdir,
                                             record=clips_mod.consent_record(clips_mod.read_config(repo)))
        problems += clips_mod.credit_problems(vdir, state, lang, ins, output, consent[0], proxy,
                                              ins_of=clips_mod.inspect_of(vdir, dict(ctx, lang=lang), providers))
    else:  # an ai_generated entry without consent: refused like any unsupported entry
        problems += ["%s: %s" % (p, credits.unsupported(e, None, consent[1])) for p, e in sorted((_cred(vdir) or {}).items())
                     if isinstance(e, dict) and isinstance(e.get("ai_generated"), dict) and
                     p not in {f.get("path") for f in ins.get("files") or [] if isinstance(f, dict)}]
    problems += note_problems(state, lang, cur, text)
    other = [{"path": f.get("path"), "kind": f.get("kind")} for f in ins.get("files") or []
             if isinstance(f, dict) and not is_picture(f.get("kind"))]
    details = {"check": res.details(), "fail_unread": fail_unread, "output": output, "problems": problems,
               "not_pictures": other}  # fonts, music, voices: information (they need no CREDITS entry here)
    return ("fail" if problems else "pass"), details, cur
