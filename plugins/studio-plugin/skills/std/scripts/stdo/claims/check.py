"""check_claims.py's two checks (m1-plan §7.3 · §7.4).

script (`--narration`): s2v lint run by Studio (its length warnings fail; `unread-word` is information here — J32),
0.0.26: every usable image of assets.json shown or given a reason in the claims map's `unused_images`, scene 1 a title
scene (`::title[<frontmatter title>]` its only visual, unless the script has `::thumbnail{src=…}`), and no presenter or
dialogue layout without character art (look.layout_problem, mode "script"); 0.2.8: no `::video` block
(`video_problems`, the board check too);
claims-map.json of the expected shape whose claims are the brief's and whose excerpts are in the source copy, no kana
or kanji in the narration (Japanese goes on screen; `s2v sentences` is the narration, `inspect`'s `screen_text` is not
in it), every picture the script shows a usable `script_src` of assets.json, and the checked assets still the ones
record-source recorded.

verify: the fact-checker's `verify.draft.json` — every narration sentence and on-screen text judged, every `fact`
mapped to claims of the claims map with excerpts that are in the source copy, no `unsupported` or `contradicted` —
then `verify.json` (P-STATE) and `verify.md` (made from verify.json: what the person reads is what was judged)."""

import fractions
import json
import math
import os
import re

from ..state import hashes
from ..state.collect import frozen_copy_path
from ..text.normalize import Text, normalize
from . import sourcemd

# kana, kanji and half-width katakana: never in a Korean (or other non-CJK) narration
CJK = re.compile("[぀-ヿㇰ-ㇿ㐀-䶿一-鿿豈-﫿ｦ-ﾟ]")
CJK_LANGS = ("ja", "zh")
KINDS = ("fact", "link", "note")  # note: a teaching note (0.1.2), marked in the script
VERDICTS = ("supported", "unsupported", "contradicted")
REASON_MAX = 200
END_OF_QUESTION = "end of question"  # the question block's last line (labels.question_block)
CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")
PICTURE_KINDS = ("image", "video")


def _read_json(p, what):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f), None
    except OSError:
        return None, "%s is missing" % what
    except ValueError as e:
        return None, "%s is not JSON (%s)" % (what, e)


def _strings(x):
    """A non-empty list of non-blank strings."""
    return isinstance(x, list) and bool(x) and all(isinstance(e, str) and e.strip() for e in x)


def brief_claims(vdir, state):
    """The brief's claim ids (work/brief.json, as long as it is still what record-brief recorded), or (None, why)."""
    from ..state.hashes import brief_core
    b, why = _read_json(os.path.join(vdir, "work", "brief.json"), "work/brief.json")
    if why:
        return None, why
    claims = b.get("claims") if isinstance(b, dict) else None
    roles = (b.get("roles") or []) if isinstance(b, dict) else []
    if not isinstance(claims, list) or not all(isinstance(c, str) for c in claims) or not isinstance(roles, list):
        return None, "work/brief.json has no list of claims"
    try:
        core = brief_core(claims, roles)
    except (AttributeError, TypeError):
        return None, "work/brief.json's roles are not {name, …} objects"
    if core != state["brief"].get("core"):
        return None, "work/brief.json is not the brief record-brief recorded: record it again"
    return claims, None


def copy_text(vdir, state):
    try:
        with open(frozen_copy_path(vdir, state["source"]), encoding="utf-8") as f:
            return Text(f.read())
    except OSError:
        return None


def claims_map(vdir, lang, state, copy):
    """(the claims map, [problems]). Shape: {"claims": {"C-…": {"excerpt": str, "sentences": [str]}},
    "excerpts": [str], "copy_excerpts": {<platform>: [str]}}."""
    cm, why = _read_json(os.path.join(vdir, "work", lang, "claims-map.json"), "work/%s/claims-map.json" % lang)
    if why:
        return None, [why]
    problems = []
    if not isinstance(cm, dict):
        return None, ["the claims map is not an object"]
    claims, excerpts, cx = cm.get("claims"), cm.get("excerpts"), cm.get("copy_excerpts")
    if not isinstance(claims, dict) or not claims:
        problems.append("the claims map has no claims ({\"C-…\": {\"excerpt\", \"sentences\"}})")
        claims = {}
    if not _strings(excerpts):
        problems.append("the claims map has no list of excerpts")
        excerpts = []
    if not isinstance(cx, dict) or not all(_strings(v) or v == [] for v in cx.values()):
        problems.append("copy_excerpts must be an object of platform → [excerpt] ({} until copy)")
    problems += unused_shape_problems(cm.get("unused_images", {}))
    chosen, why = brief_claims(vdir, state)
    if why:
        problems.append(why)
        chosen = []
    listed, src_problems = sourcemd.read(vdir)
    problems += ["work/source.md: %s" % p for p in src_problems]
    for cid, c in sorted(claims.items()):
        if cid not in chosen:
            problems.append("%s is not a claim of the brief" % cid)
        if not isinstance(c, dict) or not isinstance(c.get("excerpt"), str) or not _strings(c.get("sentences")):
            problems.append("%s needs an excerpt and the sentences that say it" % cid)
            continue
        if cid in listed and c["excerpt"] != listed[cid]["excerpt"]:
            problems.append("%s's excerpt is not the one in work/source.md" % cid)
        if c["excerpt"] not in excerpts:
            problems.append("%s's excerpt is not in the claims map's excerpts" % cid)
    if copy is None:
        problems.append("no frozen copy of the source — run state.py record-source")
    else:
        for e in excerpts:
            if not copy.contains(e):
                problems.append("an excerpt is not in the source copy: %s" % e[:80])
    return cm, problems


def narration_problems(sentences, lang):
    if (lang or "").split("-")[0] in CJK_LANGS:
        return []
    out = []
    for s in sentences or []:
        t = s.get("text") if isinstance(s, dict) else None
        if isinstance(t, str) and CJK.search(t):
            out.append("narration %s has kana or kanji (put them on screen; narrate the reading): %s"
                       % (s.get("id"), t[:80]))
    return out


def picture_problems(ins, assets_data, captures=()):
    """`captures`: the script_src of the board captures capture.py recorded and whose files are unchanged
    (stdo/capture/shots.usable — their floors and credits are the board check's)."""
    usable = set(i.get("script_src") for i in (assets_data or {}).get("images") or []
                 if isinstance(i, dict) and i.get("status") == "ok" and i.get("script_src")) | set(captures)
    out = []
    for f in ins.get("files") or []:
        if not isinstance(f, dict):
            continue
        kinds = str(f.get("kind") or "").split(",")
        if any(k in PICTURE_KINDS for k in kinds) and f.get("path") not in usable:
            out.append("the script shows %s, which is not a usable image of work/assets.json (use its script_src)"
                       % f.get("path"))
    return out


# ---------- verify ----------

def draft_problems(draft, cm, copy, sentences, screen, titles=(), notes=()):
    """[problems] of the fact-checker's draft. `titles`: the scene titles — they become the copy's chapters, which
    the copy check leaves out (M1h NIT), so a title that states something (the link floor: a number, a term of the
    excerpts, a claims-map sentence) is judged here, at ①. `notes`: the texts the script marks as teaching notes
    (notes.marked) — exactly these are `note` entries, judged as general knowledge with a one-line basis."""
    from . import linkrule
    if not isinstance(draft, dict) or not isinstance(draft.get("sentences"), list):
        return ["the draft has no list of sentences ({\"sentences\": [{\"text\", \"kind\", \"verdict\", \"claims\", "
                "\"excerpts\"}]})"]
    out = []
    claims = (cm or {}).get("claims") or {}
    claims = claims if isinstance(claims, dict) else {}
    listed = {}  # normalized sentence → the claims that list it
    for cid, c in claims.items():
        for t in (c.get("sentences") if isinstance(c, dict) and isinstance(c.get("sentences"), list) else []):
            if isinstance(t, str):
                listed.setdefault(normalize(t), set()).add(cid)
    ts = linkrule.terms((cm or {}).get("excerpts") if isinstance((cm or {}).get("excerpts"), list) else [])
    origin = origins(sentences, screen, titles)
    marked = set(normalize(t) for t in notes or ())
    seen, links, judged = set(), 0, 0
    for n, s in enumerate(draft["sentences"], 1):
        if not isinstance(s, dict) or not isinstance(s.get("text"), str) or s.get("kind") not in KINDS:
            out.append("sentence %d needs text and a kind (fact | link | note)" % n)
            continue
        key = normalize(s["text"])
        seen.add(key)
        if key in marked and s["kind"] != "note":
            out.append("sentence %d is a teaching note in the script — its kind is note: %s" % (n, _short(s["text"])))
            continue
        if s["kind"] == "note" and key not in marked:
            out.append("sentence %d (note) is not marked as a teaching note in the script: %s" % (n, _short(s["text"])))
            continue
        if s["kind"] != "note":
            judged += 1  # the link cap counts judged entries without notes
        if s.get("verdict") in ("unsupported", "contradicted"):
            out.append("sentence %d is %s: %s" % (n, s["verdict"], s["text"][:80]))
            continue
        if s["kind"] == "note":
            out += note_problems(n, s, cm, ts)
            continue
        if s["kind"] == "link":
            links += 1
            if key in listed:
                out.append("sentence %d is a sentence of claim %s in the claims map — it must be a fact"
                           % (n, ", ".join(sorted(listed[key]))))
            if linkrule.has_number(s["text"]):
                out.append("sentence %d holds a number — it must be a fact: %s" % (n, s["text"][:80]))
            term = linkrule.term_in(s["text"], ts)
            if term:
                out.append("sentence %d uses %s from the excerpts — it must be a fact" % (n, term))
            if not (isinstance(s.get("note"), str) and s["note"].strip()):
                out.append("sentence %d (link) needs a note saying why it states nothing to check" % n)
            continue
        if s.get("verdict") != "supported":
            out.append("sentence %d (fact) has no verdict" % n)
            continue
        ids = s.get("claims")
        if not _strings(ids):
            out.append("sentence %d (fact) is mapped to no claim" % n)
            ids = []
        cited = [c for c in ids if c in claims]
        out += ["sentence %d: %s is not a claim of the claims map" % (n, c) for c in ids if c not in claims]
        for c in cited:  # S7: the claim lists this sentence (0.0.28 Q7: the message names the text and where it is)
            if c not in listed.get(key, ()):
                src = s.get("from") if s.get("from") in FROM else origin.get(key, "narration")
                out.append("sentence %d (%s): \"%s\" — %s does not list it in the claims map; add it to that claim's "
                           "sentences" % (n, src, _short(s["text"]), c))
        if not _strings(s.get("excerpts")):
            out.append("sentence %d (fact) quotes no excerpt" % n)
            continue
        own = set(claims[c].get("excerpt") for c in cited if isinstance(claims[c], dict))
        out += ["sentence %d: an excerpt is not the excerpt of a claim it cites: %s" % (n, e[:80])
                for e in s["excerpts"] if e not in own]
        if copy is not None:
            out += ["sentence %d: an excerpt is not in the source copy: %s" % (n, e[:80])
                    for e in s["excerpts"] if not copy.contains(e)]
    cap = max(linkrule.LINK_MAX, int(judged * linkrule.LINK_SHARE))
    if links > cap:
        out.append("%d link sentences — at most %d (a fact-checker states what it cannot support as unsupported)"
                   % (links, cap))
    for t in [x.get("text") for x in sentences or [] if isinstance(x, dict)] + \
             [x.get("text") for x in screen or [] if isinstance(x, dict)]:
        if isinstance(t, str) and t.strip() and normalize(t) not in seen:
            out.append("not judged: %s" % t[:80])
    for t in titles or ():
        if isinstance(t, str) and t.strip() and normalize(t) not in seen and \
                (linkrule.has_number(t) or linkrule.term_in(t, ts) or normalize(t) in listed):
            out.append("not judged: the scene title %s (it states something, and it becomes a chapter of the copy)"
                       % t[:80])
    return out


def basis_problem(n, basis):
    """Why a note's basis cannot be shown in the ① question (None when it can): the reason_problem rule."""
    if not isinstance(basis, str) or not basis.strip():
        return "sentence %d (note) needs a basis: one line naming the kind of reference and what it says" % n
    if "\n" in basis or "\r" in basis or CONTROL.search(basis):
        return "sentence %d (note): the basis must be one line without control characters" % n
    if len(basis) > REASON_MAX:
        return "sentence %d (note): the basis is longer than %d characters" % (n, REASON_MAX)
    if END_OF_QUESTION in basis.lower():
        return "sentence %d (note): the basis must not say \"%s\"" % (n, END_OF_QUESTION)
    return None


def note_problems(n, s, cm, ts):
    """A teaching note's entry: supported, no claims and no excerpts, a basis ① can show, no number, not a claims-map
    sentence, and — when it holds terms of the excerpts — `terms` as the skeleton computed them, each named in the
    basis."""
    from . import notes as notes_mod
    out = []
    if s.get("verdict") != "supported":
        out.append("sentence %d (note) has no verdict" % n)
    if s.get("claims") or s.get("excerpts"):
        out.append("sentence %d (note) cites claims or excerpts — a teaching note rests on general knowledge, not on "
                   "the source (a text the source says is a fact)" % n)
    b = basis_problem(n, s.get("basis"))
    if b:
        out.append(b)
    out += ["sentence %d: %s" % (n, p) for p in notes_mod.text_problems([s["text"]], cm)]
    terms = notes_mod.terms_of(s["text"], cm, ts)
    if (s.get("terms") or []) != terms:
        out.append("sentence %d (note): terms must be %s, as the skeleton writes them (check_claims.py --skeleton)"
                   % (n, json.dumps(terms, ensure_ascii=False)))
    if not b:
        missing = [t for t in terms if t.lower() not in normalize(s["basis"]).lower()]
        if missing:
            out.append("sentence %d (note) uses %s from the excerpts: the basis names %s and the general fact about "
                       "it (a reading, a writing, a use)" % (n, ", ".join(terms), ", ".join(missing)))
    return out


FROM = ("narration", "screen", "title")  # where a judged text is in the script (the skeleton's `from`)


def _short(t, n=60):
    t = " ".join(str(t or "").split())
    return t if len(t) <= n else t[:n - 1] + "…"


def origins(sentences, screen, titles=()):
    """{normalized text: narration | screen | title} — the first place a text is in (narration first)."""
    out = {}
    for kind, items in (("narration", [x.get("text") for x in sentences or [] if isinstance(x, dict)]),
                        ("screen", [x.get("text") for x in screen or [] if isinstance(x, dict)]),
                        ("title", list(titles or ()))):
        for t in items:
            if isinstance(t, str) and t.strip():
                out.setdefault(normalize(t), kind)
    return out


KANJI = re.compile("[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")  # CJK ideographs (kanji), not kana


def screen_warnings(screen, cm, notes=()):
    """0.0.28 Q7 (a hint at the script stage, never a failure): on-screen texts with digits or kanji that no claim of
    the claims map lists — verify judges them, and a fact there needs its claim's `sentences` to list it. Teaching
    notes (`notes`) are skipped."""
    claims = (cm or {}).get("claims") if isinstance(cm, dict) else None
    listed = set()
    for c in (claims or {}).values() if isinstance(claims, dict) else []:
        for t in (c.get("sentences") if isinstance(c, dict) and isinstance(c.get("sentences"), list) else []):
            if isinstance(t, str):
                listed.add(normalize(t))
    out, seen = [], set(normalize(t) for t in notes or ())
    for x in screen or []:
        t = x.get("text") if isinstance(x, dict) else None
        if not isinstance(t, str) or not t.strip() or normalize(t) in listed or normalize(t) in seen:
            continue
        if re.search(r"\d", t) or KANJI.search(t):
            seen.add(normalize(t))
            out.append("on-screen text \"%s\" has digits or kanji and no claim lists it — if it states a fact, add it "
                       "to that claim's sentences" % _short(t))
    return out


def verify_json(state, lang, draft, shas, ins=None):
    def keys(s):  # a teaching note also keeps its basis and terms (fact and link entries keep their keys)
        return ("text", "kind", "verdict", "claims", "excerpts", "note") + (("basis", "terms") if s.get("kind") == "note"
                                                                           else ())
    v = {"schema": 1, "video": state["video"], "lang": lang, "from": shas,
         "sentences": [{k: s.get(k) for k in keys(s) if s.get(k) is not None} for s in draft["sentences"]]}
    shown = shown_clips(ins)
    if shown:  # 0.2.10: the verdicts and the prompt hashes they were given for (only with generated videos)
        by_id = {e.get("clip_id"): e for e in draft.get("clips") or [] if isinstance(e, dict)}
        v["clips"] = [{k: by_id.get(x.get("clip_id"), {}).get(k) for k in ("clip_id", "prompt_sha256", "verdict",
                                                                            "note")} for x in shown]
    return v


def verify_md(v, ins=None):
    facts = [s for s in v["sentences"] if s["kind"] == "fact"]
    links = [s for s in v["sentences"] if s["kind"] == "link"]
    lines = ["# Verify — %s (%s)" % (v["video"], v["lang"]), "",
             "Made by check_claims.py from verify.json (%d fact sentence(s), %d link sentence(s)); every fact is "
             "supported by the source copy." % (len(facts), len(links)), "", "## Facts", ""]
    for n, s in enumerate(facts, 1):
        lines.append("%d. [%s] %s" % (n, s.get("verdict"), s["text"]))
        for c in s.get("claims") or []:
            lines.append("   - claim %s" % c)
        for e in s.get("excerpts") or []:
            lines.append("   > %s" % e.replace("\n", " "))
        if s.get("note"):
            lines.append("   - note: %s" % s["note"])
    lines += ["", "## Link sentences (not checked against the source — read them)", ""]
    for n, s in enumerate(links, 1):
        lines.append("%d. %s" % (n, s["text"]))
        lines.append("   - why a link: %s" % s.get("note"))
    if not links:
        lines.append("(none)")
    notes = [s for s in v["sentences"] if s["kind"] == "note"]
    if notes:  # 0.1.2: only with notes (a video without them gets 0.1.1's file)
        lines += ["", "## Teaching notes (general knowledge, not from the source — approved at ①)", ""]
        for n, s in enumerate(notes, 1):
            lines.append("%d. %s" % (n, s["text"]))
            lines.append("   - basis: %s" % s.get("basis"))
            if s.get("terms"):
                lines.append("   - words of the source: %s" % ", ".join(s["terms"]))
    if v.get("clips"):  # 0.2.10: the prompts as the script has them (inspect), not as the draft wrote them
        prompts = {x.get("clip_id"): x for x in shown_clips(ins)}
        lines += ["", "## AI clips (generated videos: a supporting picture, never evidence — approved at ①)", ""]
        for n, c in enumerate(v["clips"], 1):
            x = prompts.get(c.get("clip_id"), {})
            lines.append("%d. %s [%s] \"%s\"" % (n, c.get("clip_id"), c.get("verdict"), sanitize_prompt(x.get("prompt"))))
            if x.get("from"):
                lines.append("   - animates: %s" % x["from"])
            if c.get("note"):
                lines.append("   - note: %s" % c["note"])
    return "\n".join(lines) + "\n"


def file_shas(ctx, vdir, lang, state):
    return {"script": hashes.file_sha(ctx["script"]),
            "source_copy": hashes.file_sha(frozen_copy_path(vdir, state["source"])),
            "claims_map": hashes.file_sha(os.path.join(vdir, "work", lang, "claims-map.json")),
            "draft": hashes.file_sha(os.path.join(vdir, "work", lang, "verify.draft.json"))}


# ---------- excerpts (0.0.28 Q8) ----------

OPEN_TAG = re.compile(r"<([A-Za-z][\w-]*)\b[^<>]*?(/?)>")
CLOSE_TAG = re.compile(r"</([A-Za-z][\w-]*)\s*>")
VOID = ("br", "img", "wbr", "hr", "input", "meta", "link", "source")
SENTENCE_END = "。．.！!？?…"
TRAILERS = "\"'”’」』）)]】*_ \t"


def open_tag_at_end(excerpt):
    """True when the excerpt ends inside a tag (`…<stro`) or with an element still open (`<strong><ruby>緑`)."""
    e = excerpt or ""
    if re.search(r"<[/A-Za-z][^<>]*$", e):  # `3 < 5` is text, not a tag
        return True
    stack = []
    for m in re.finditer(r"</?[A-Za-z][^<>]*>", e):
        tag = m.group(0)
        c = CLOSE_TAG.match(tag)
        if c:
            name = c.group(1).lower()
            if name in stack:
                del stack[len(stack) - 1 - stack[::-1].index(name):]
            continue
        o = OPEN_TAG.match(tag)
        if o and not o.group(2) and o.group(1).lower() not in VOID:
            stack.append(o.group(1).lower())
    return bool(stack)


def _ends_sentence(text):
    t = re.sub(r"</?[A-Za-z][^<>]*>", "", text or "").rstrip(TRAILERS)
    return bool(t) and t[-1] in SENTENCE_END


def stops_mid_sentence(excerpt, copy_raw):
    """True when the excerpt, found as written in the copy, does not end a sentence while its line goes on to one."""
    e = excerpt or ""
    if not e or _ends_sentence(e):
        return False
    i = (copy_raw or "").find(e)
    if i < 0:
        return False  # found only as normalized text: nothing to compare with
    rest = copy_raw[i + len(e):].split("\n", 1)[0]
    rest = re.sub(r"</?[A-Za-z][^<>]*>", "", rest)
    rest = re.sub(r"https?://\S+", "", rest)  # dots inside a URL end no sentence
    return any(ch in SENTENCE_END and (ch != "." or k + 1 == len(rest) or rest[k + 1].isspace())
               for k, ch in enumerate(rest))


def excerpt_problems(cid, excerpt, copy, copy_raw):
    """The --source problems of one claim's excerpt: in the copy, not ending inside a tag or mid-sentence."""
    if copy is None:
        return ["no frozen copy of the source — run state.py record-source"]
    if not copy.contains(excerpt):
        return ["the excerpt of %s is not in the source copy (copy whole sentences as they are, markup included): %s"
                % (cid, _short(excerpt, 80))]
    if open_tag_at_end(excerpt):
        return ["excerpt of %s stops inside a tag — copy up to the end of the sentence, markup included" % cid]
    if stops_mid_sentence(excerpt, copy_raw):
        return ["excerpt of %s stops mid-sentence — copy the whole sentence" % cid]
    return []


# ---------- length (M1e review S6) ----------

def _frontmatter(text):
    if not text.startswith("---"):
        return ""
    end = text.find("\n---", 3)
    return text[3:end] if end > 0 else ""


def _number(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def max_duration(fm, output):
    """The `outputs.<output>.maxDuration` of a frontmatter (inline `{ … }` or a nested block), or None."""
    lines = fm.split("\n")
    for i, line in enumerate(lines):
        m = re.match(r"^(\s+)%s:\s*(.*)$" % re.escape(output), line)
        if not m:
            continue
        found = re.search(r"maxDuration:\s*([0-9.]+)", m.group(2))
        if found:
            return _number(found.group(1))
        for nxt in lines[i + 1:]:
            if not nxt.strip():
                continue
            if len(nxt) - len(nxt.lstrip()) <= len(m.group(1)):
                break
            found = re.match(r"^\s+maxDuration:\s*([0-9.]+)", nxt)
            if found:
                return _number(found.group(1))
    return None


# s2v lint passes a script whose own timeline estimate is within ±15 % of targetDuration (s2v lint-budget.ts
# TARGET_TOLERANCE). Studio bounds targetDuration so that such a pass puts s2v's estimate inside the format's range
# (0.0.28 Q6: targetDuration 185 let a 157 s estimate pass a 180 s minimum).
S2V_TARGET_TOLERANCE = 0.15


def target_range(ls):
    """(lo, hi): the whole seconds targetDuration may be — ceil(min ÷ 0.85) to floor(max ÷ 1.15) — or None when the
    format's range is too narrow for any (max ÷ min under about 1.353)."""
    tol = fractions.Fraction(str(S2V_TARGET_TOLERANCE))
    lo = math.ceil(fractions.Fraction(str(ls["min"])) / (1 - tol))
    hi = math.floor(fractions.Fraction(str(ls["max"])) / (1 + tol))
    return (lo, hi) if lo <= hi else None


def length_problems(script_text, outputs, crit, sentences, lang, fmt="the format file", maxes=None, check_max=True):
    """maxDuration is the format's upper bound for every output of the brief — or `maxes[output]` when a platform of
    the brief allows less (state/scriptlines.output_plan) —, targetDuration lies in target_range of the format's range
    up to the smallest of them (so that s2v lint's pass means its estimate is in that range: the whole script plays in
    every output), and the narration itself (normalized characters ÷ chars_per_sec) is in the format's range too —
    Studio's own estimate, which catches a far-off script before lint. `fmt`: the format file, named when its range is
    too narrow. `check_max=False`: the outputs' shapes are unknown (the platform files are reported instead), so no
    maxDuration line is judged."""
    ls, cps = crit["length_seconds"], crit["chars_per_sec"].get(lang)
    fmt_range = ls
    fm = _frontmatter(script_text or "")
    out = []
    maxes = maxes or {}
    for o in outputs if check_max else ():
        md, want = max_duration(fm, o), maxes.get(o, ls["max"])
        if md != want:
            out.append("outputs.%s.maxDuration must be %s %s (it is %s)"
                       % (o, "the format's upper bound" if want == ls["max"] else "the smallest platform limit",
                          want, "missing" if md is None else md))
    top = min([ls["max"]] + [maxes.get(o, ls["max"]) for o in outputs])
    if top != ls["max"]:
        ls = {"min": ls["min"], "max": top}
    m = re.search(r"^targetDuration:\s*(\S+)", fm, re.M)
    target = _number(m.group(1)) if m else None
    rng = target_range(ls)
    if rng is None and target_range(fmt_range) is not None:  # only the platform limit leaves no room
        out.append("the length range %s–%s s (up to the smallest platform limit) is too narrow for s2v's ±%d %% "
                   "targetDuration tolerance: record the brief again without that platform (record-brief refuses it "
                   "now)" % (ls["min"], ls["max"], round(S2V_TARGET_TOLERANCE * 100)))
    elif rng is None:
        out.append("the format's length range %s–%s s is too narrow for s2v's ±%d %% targetDuration tolerance (max ÷ "
                   "min must be at least about 1.353): a person widens length_seconds in %s"
                   % (fmt_range["min"], fmt_range["max"], round(S2V_TARGET_TOLERANCE * 100), fmt))
    elif target is None or not rng[0] <= target <= rng[1]:
        out.append("targetDuration must be a number within %d–%d s (it is %s): s2v lint passes when its estimate is "
                   "within ±%d %% of targetDuration, and only this range keeps that estimate inside the format's "
                   "%s–%s s — lengthen the script with the brief's claims, never move targetDuration out of it"
                   % (rng[0], rng[1], "missing" if m is None else m.group(1), round(S2V_TARGET_TOLERANCE * 100),
                      ls["min"], ls["max"]))
    if cps:
        n = sum(len(normalize(s.get("text") or "")) for s in sentences or [] if isinstance(s, dict))
        secs = n / float(cps)
        if not ls["min"] <= secs <= ls["max"]:
            out.append("the narration comes to about %.0f s (%d characters ÷ %s per second), outside the format's "
                       "%s–%s s" % (secs, n, cps, ls["min"], ls["max"]))
    else:
        out.append("the format gives no chars_per_sec for %s" % lang)
    return out


# ---------- 0.0.26 (pilot-2 P16 · P17): unused images, the title scene ----------

def reason_problem(src, reason):
    """Why an unused_images reason cannot be shown in the ① question (None when it can)."""
    if not isinstance(reason, str) or not reason.strip():
        return "unused_images %s needs a reason (one line)" % src
    if "\n" in reason or "\r" in reason or CONTROL.search(reason):
        return "unused_images %s: the reason must be one line without control characters" % src
    if len(reason) > REASON_MAX:
        return "unused_images %s: the reason is longer than %d characters" % (src, REASON_MAX)
    if END_OF_QUESTION in reason.lower():
        return "unused_images %s: the reason must not say \"%s\"" % (src, END_OF_QUESTION)
    return None


def sanitize_reason(reason):
    """A reason as `shown 1` prints it, whatever the file says now: one line, no control characters, no "end of
    question", at most REASON_MAX characters."""
    t = " ".join(str(reason or "").split())
    t = CONTROL.sub("", t)
    t = re.sub(re.escape(END_OF_QUESTION), "", t, flags=re.I)
    return " ".join(t.split())[:REASON_MAX]


def sanitize_prompt(prompt):
    """A generated video's prompt as ①'s question shows it: one line, no control characters, no "end of question",
    at most clips.PROMPT_MAX characters (the script check allows no longer one and no "end of question" — gen_rules —
    so for a prompt that passed it nothing is cut or removed; the removal stays a backstop)."""
    from ..clips import PROMPT_MAX
    t = " ".join(str(prompt or "").split())
    t = CONTROL.sub("", t)
    t = re.sub(re.escape(END_OF_QUESTION), "", t, flags=re.I)
    return " ".join(t.split())[:PROMPT_MAX]


# ---------- the fact-checker's verdicts on the generated videos (0.2.10) ----------

CLIP_VERDICTS = ("ok", "misleading", "forbidden")
CLIP_NOTE_MAX = 200


def shown_clips(ins):
    """The generated videos an output shows, one per clip id, in script order (inspect's entries)."""
    from ..clips import entries, visible
    out, seen = [], set()
    for x in visible(entries(ins)):
        if x.get("clip_id") not in seen:
            seen.add(x.get("clip_id"))
            out.append(x)
    return out


def clip_verdict_problems(draft, ins):
    """Each shown generated video has the draft's `clips` entry of its clip id, judged for the script's prompt now
    (`prompt_sha256` is inspect's; a `prompt` the draft carries is the script's text exactly — no swapped text), with
    a verdict: `ok` passes, `misleading` or `forbidden` sends the work back to the script (its note, one line of at
    most 200 characters, says why)."""
    items = draft.get("clips") if isinstance(draft, dict) else None
    by_id = {}
    for e in items if isinstance(items, list) else []:
        if isinstance(e, dict) and isinstance(e.get("clip_id"), str):
            by_id.setdefault(e["clip_id"], e)
    out = []
    for x in shown_clips(ins):
        cid = x.get("clip_id")
        e = by_id.get(cid)
        if e is None:
            out.append("clip %s: no verdict in the draft — run check_claims.py --skeleton and judge it" % cid)
            continue
        if e.get("prompt_sha256") != x.get("prompt_sha256"):
            out.append("clip %s: judged for another prompt — run --skeleton" % cid)
            continue
        if "prompt" in e and e.get("prompt") != x.get("prompt"):
            out.append("clip %s: the draft's prompt is not the script's" % cid)
            continue
        v, note = e.get("verdict"), e.get("note")
        if v not in CLIP_VERDICTS:
            out.append("clip %s: verdict must be one of %s" % (cid, ", ".join(CLIP_VERDICTS)))
            continue
        if note not in (None, "") and (not isinstance(note, str) or "\n" in note or len(note) > CLIP_NOTE_MAX):
            out.append("clip %s: the note is one line of at most %d characters" % (cid, CLIP_NOTE_MAX))
            continue
        if v != "ok":
            if not isinstance(note, str) or not note.strip():
                out.append("clip %s: a %s verdict needs a note (why, one line)" % (cid, v))
            else:
                out.append("clip %s is %s: %s — back to the script" % (cid, v, note))
    return out


def clip_skeleton(old, ins):
    """The draft's `clips` for the shown generated videos: clip id, key, prompt, prompt_sha256 and from= copied from
    inspect (information), the verdict and note kept from `old` when the clip id and prompt_sha256 are the same.
    (entries, kept)."""
    have = {}
    for e in old if isinstance(old, list) else []:
        if isinstance(e, dict):
            have.setdefault((e.get("clip_id"), e.get("prompt_sha256")), e)
    out, kept = [], 0
    for x in shown_clips(ins):
        e = {"clip_id": x.get("clip_id"), "key": x.get("key"), "prompt": x.get("prompt"),
             "prompt_sha256": x.get("prompt_sha256"), "from": x.get("from"), "verdict": "", "note": ""}
        prev = have.get((e["clip_id"], e["prompt_sha256"]))
        if prev is not None:
            e["verdict"], e["note"] = prev.get("verdict", ""), prev.get("note", "")
            kept += 1
        out.append(e)
    return out, kept


def unused_shape_problems(ui):
    """The claims map's optional `unused_images`: {script_src: reason}."""
    if not isinstance(ui, dict) or not all(isinstance(k, str) for k in ui):
        return ["unused_images must be an object of script_src → reason"]
    return [p for p in (reason_problem(k, v) for k, v in sorted(ui.items())) if p]


def unused_problems(ins, assets_data, cm):
    """Every usable image of assets.json is shown (any file of inspect) or listed in `unused_images` with a reason."""
    shown = set(f.get("path") for f in ins.get("files") or [] if isinstance(f, dict))
    ui = (cm or {}).get("unused_images") if isinstance(cm, dict) else None
    ui = ui if isinstance(ui, dict) else {}
    usable = [i for i in (assets_data or {}).get("images") or []
              if isinstance(i, dict) and i.get("status") == "ok" and i.get("script_src")]
    out = []
    for i in usable:
        if i["script_src"] not in shown and i["script_src"] not in ui:
            out.append("%s (%s) is usable but not shown — show it with ::image, or give a reason in the claims "
                       "map's unused_images" % (i.get("id") or "an image", i["script_src"]))
    known = set(i["script_src"] for i in usable)
    out += ["unused_images names %s, which is not a usable image of work/assets.json" % k
            for k in sorted(ui) if k not in known]
    return out


FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})")
# CommonMark: a backtick fence's info string holds no backtick (as notes.FENCE_OPEN) — for leaf_directives
LEAF_FENCE_OPEN = re.compile(r"^ {0,3}(?:(`{3,})(?!.*`)|(~{3,}))")
HEADING1 = re.compile(r"^ {0,3}#(?:[ \t]|$)")
LEAF = re.compile(r"^::([A-Za-z][\w-]*)")
CONTAINER = re.compile(r"^:::([A-Za-z][\w-]*)")
CLOSE = re.compile(r"^:::\s*$")
TITLE = re.compile(r"^::title\[(.*)\](?:\{[^{}]*\})?\s*$")  # the label up to the line's last ] (a title may hold ])


def _body(text):
    """The script's lines after the frontmatter."""
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return lines[i + 1:]
    return lines


def before_first_heading(text):
    """The non-blank lines before the first ATX level-1 heading (outside fences; one-line HTML comments aside): s2v
    puts them into an untitled first scene (parse.ts `implicit-scene`)."""
    out, fence = [], None
    for line in _body(text):
        if fence:
            if re.match(r"^ {0,3}(%s{%d,})\s*$" % (re.escape(fence[0]), len(fence)), line):
                fence = None
            out.append(line)
            continue
        if HEADING1.match(line):
            break
        f = FENCE_OPEN.match(line)
        if f:
            fence = f.group(1)
            out.append(line)
            continue
        if line.strip() and not re.match(r"^\s*<!--.*-->\s*$", line):
            out.append(line)
    return out


def top_directives(text):
    """[(scene index, directive line)] of the directives outside fences and outside container bodies; scenes start at
    ATX level-1 headings only (s2v parse.ts); text before the first heading belongs to no scene (index -1)."""
    out, scene, fence, inside = [], -1, None, False
    for line in _body(text):
        if fence:
            m = re.match(r"^ {0,3}(%s{%d,})\s*$" % (re.escape(fence[0]), len(fence)), line)
            if m:
                fence = None
            continue
        f = FENCE_OPEN.match(line)
        if f:
            fence = f.group(1)
            continue
        if inside:
            if CLOSE.match(line):
                inside = False
            continue
        if HEADING1.match(line):
            scene += 1
            continue
        if CONTAINER.match(line):
            out.append((scene, line))
            inside = True
            continue
        if LEAF.match(line):
            out.append((scene, line))
    return out


VIDEO_WHY = "Studio shows no ::video yet (a generated clip has no credit, notice or person's pick; a video file is " \
            "not a usable asset — PNG and JPEG only): use a picture, a :::svg drawing or another block"
V_CONTAINER = re.compile(r"^ {0,3}(:{3,})([A-Za-z][\w-]*)")
V_CLOSE = re.compile(r"^ {0,3}(:{3,})\s*$")
V_LEAF = re.compile(r"^ {0,3}::([A-Za-z][\w-]*)")
V_COMMENT = re.compile(r"^ {0,3}<!--")


def leaf_directives(text):
    """[(scene number as s2v counts it, line)] of the leaf directives outside fences, card bodies and HTML comments.
    Read as CommonMark and remark-directive do (as claims/notes.scan): a card opens with 3 or more colons and closes at
    a line of at least as many; a fence inside a card hides its lines; a multi-line `<!--` comment hides its lines up
    to `-->`. Scenes start at ATX level-1 headings; text before the first one is s2v's untitled first scene, which
    shifts the others by one."""
    lines = _body(text)
    shift = 1 if before_first_heading(text) else 0
    out, scene, fence, inside, comment = [], -1, None, 0, False
    for line in lines:
        if fence:
            if re.match(r"^ {0,3}(%s{%d,})\s*$" % (re.escape(fence[0]), len(fence)), line):
                fence = None
            continue
        if comment:
            if "-->" in line:
                comment = False
            continue
        f = LEAF_FENCE_OPEN.match(line)
        if f:
            fence = f.group(1) or f.group(2)
            continue
        if inside:
            c = V_CLOSE.match(line)
            if c and len(c.group(1)) >= inside:
                inside = 0
            continue
        if V_COMMENT.match(line):
            comment = "-->" not in line[line.index("<!--") + 4:]
            continue
        if HEADING1.match(line):
            scene += 1
            continue
        c = V_CONTAINER.match(line)
        if c:
            inside = len(c.group(1))
            continue
        m = V_LEAF.match(line)
        if m:
            out.append((max(scene + shift, 0) + 1, line))
    return out


# a video file is never a usable asset (PNG and JPEG only, source/imgformat.py)
SRC_WHY = "a video file is not a usable asset (PNG and JPEG only): use a picture, a :::svg drawing or another block"
# s2v's clip warnings that fail board once generated videos are on (clip-missing and clip-unpicked are the key states')
CLIP_FAIL = ("clip-file-missing", "clip-stale", "video-gen-cast")
V_ATTR = re.compile(r"""\s*([\w-]+)=(?:"([^"]*)"|'([^']*)'|([^\s"'}]+))""")


def directive_attrs(line):
    """{name: value} of a leaf directive's `{…}`, read left to right (quoted or not)."""
    i = line.find("{")
    if i < 0:
        return {}
    body = line[i + 1:line.rfind("}")] if "}" in line[i:] else line[i + 1:]
    out, pos = {}, 0
    while True:
        m = V_ATTR.match(body, pos)
        if not m:
            return out
        out[m.group(1)] = next(g for g in m.groups()[1:] if g is not None)
        pos = m.end()


def gen_rules(where, attrs):
    """The writer's rules for one `::video{gen=…}` once generated videos are on: the prompt is English in plain
    ASCII and at most 400 characters (0.2.10, D16) without the words "end of question", a fallback or from= picture, takes= 1–2, no src=."""
    from ..clips import PROMPT_MAX
    out = []
    prompt = attrs.get("gen")
    if not prompt or not prompt.strip() or any(not (0x20 <= ord(c) <= 0x7e) for c in prompt):
        out.append("%s — the prompt is English text in plain ASCII (gen=\"…\": letters, digits, spaces and "
                   "punctuation)" % where)
    elif len(prompt) > PROMPT_MAX:
        out.append("%s — the prompt is at most %d characters (it has %d)" % (where, PROMPT_MAX, len(prompt)))
    elif END_OF_QUESTION.lower() in " ".join(prompt.split()).lower():
        out.append("%s — the prompt has the words \"%s\", which end a question block: ①'s question would not "
                   "show the prompt s2v generates — reword it" % (where, END_OF_QUESTION))
    if "src" in attrs:
        out.append("%s — gen= and src= together: a generated video has no file of its own" % where)
    if not attrs.get("fallback") and not attrs.get("from"):
        out.append("%s — a generated video needs fallback= or from= (a usable picture shown until a clip is picked, "
                   "and when none is)" % where)
    if "takes" in attrs and attrs["takes"] not in ("1", "2"):
        out.append("%s — takes= is 1 or 2 (every candidate must fit the pick question)" % where)
    return out


def video_problems(text, ins=None, diagnostics=(), stage="script", consent=None):
    """A `::video` block. `src=` and inspect's files of kind video always fail (no video file is a usable asset).
    `gen=` fails with 0.2.8's wording and the reason unless the repository's consent is ok (`consent`: clips.
    consent_state's pair; this version's is always off) — then the writer's rules (`gen_rules`) apply, s2v must be
    0.18.0 or later, and at board s2v's clip warnings CLIP_FAIL fail (the key states are the board check's). Found
    among the leaf directives (`leaf_directives`: a `::video` inside a fence, a card's body or a comment is text); with
    the consent off s2v's diagnostics about generated clips (codes `clip-…`) fail too — the closed side."""
    from .. import clips as clips_mod
    state, why_c = consent or clips_mod.consent_state({}, None)
    on = state == "ok"
    note = " (at the script stage)" if stage == "board" else ""
    why = VIDEO_WHY + note
    out, gens, per_scene = [], 0, {}
    for scene, line in leaf_directives(text):
        if V_LEAF.match(line).group(1) != "video":
            continue
        where = "scene %d: %s" % (scene, _short(line.strip(), 60))
        attrs = directive_attrs(line)
        if "gen" in attrs:
            gens += 1
            per_scene[scene] = per_scene.get(scene, 0) + 1
            if on and per_scene[scene] == 2:
                out.append("scene %d — more than one generated video in a scene (at most one per scene)" % scene)
            out += gen_rules(where, attrs) if on else ["%s — %s — %s" % (where, why, why_c)]
        else:
            out.append("%s — %s" % (where, (SRC_WHY + note) if on else why))
    files = (ins or {}).get("files") if isinstance(ins, dict) else None
    for f in (files if isinstance(files, list) else []) if not out else []:
        if isinstance(f, dict) and "video" in str(f.get("kind") or "").split(","):
            out.append("the script shows the video file %s — %s" % (f.get("path"), SRC_WHY if on else why))
    if gens and isinstance(ins, dict) and clips_mod.s2v_too_old(ins):
        out.append(clips_mod.s2v_too_old(ins))
    diags = [d for d in diagnostics or () if isinstance(d, dict)]
    if on:
        if stage == "board":
            out += ["s2v: %s — %s" % (d.get("code"), _short(str(d.get("message") or ""), 200)) for d in diags
                    if d.get("code") in CLIP_FAIL]
        return out
    codes = sorted(set(d.get("code") for d in diags if str(d.get("code") or "").startswith("clip-")))
    if codes and not out:
        out.append("s2v reports a generated clip (%s) — %s" % (", ".join(codes), why))
    return out


def title_scene_problems(text):
    """Scene 1 is the title scene (the thumbnail is its still): its only visual is ::title[<frontmatter title>]. A
    script with ::thumbnail{src=…} gives its own thumbnail (the rule is skipped)."""
    from ..look import title_of
    dirs = top_directives(text)
    if any(LEAF.match(l).group(1) == "thumbnail" for _s, l in dirs if LEAF.match(l)):
        return []
    pre = before_first_heading(text)
    if pre:
        return ["the script has content before its first `# ` heading (%s) — s2v puts it into an untitled first "
                "scene: move it under a `# ` heading" % pre[0].strip()[:40]]
    title = title_of(text)
    if not title:
        return ["add a frontmatter title (it is the thumbnail's title)"]
    first = [l for s, l in dirs if s == 0 and (CONTAINER.match(l) or LEAF.match(l).group(1) not in STAGE_LEAVES)]
    hint = "scene 1 is the title scene: one visual, ::title[%s], after its narration (it becomes the thumbnail)" % title
    if len(first) != 1 or not TITLE.match(first[0]):
        return ["%s — scene 1 shows %s" % (hint, ", ".join(l.split("{")[0][:40] for l in first) or "nothing")]
    label = TITLE.match(first[0]).group(1)
    if normalize(label) != normalize(title):
        return ["%s — its label is %s" % (hint, label[:60])]
    return []


STAGE_LEAVES = ("shot", "enter", "exit")  # stage directions, not visuals (s2v parse.ts)
