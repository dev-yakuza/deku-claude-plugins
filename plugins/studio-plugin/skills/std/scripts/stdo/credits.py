"""CREDITS (m1-plan §9, D-M1-13): every picture a public video shows has an approved entry in
`<sr>/videos/<id>/CREDITS.yaml` — the JSON-compatible subset of YAML (a file that is not JSON is refused: block YAML
is never read). The agent writes only `CREDITS.draft.yaml`; `state.py credit` moves an entry from the draft into
CREDITS.yaml after the person approved it (`출처 <video> <h12>`).

An entry, normalized: the eight fields the question shows as `key=value` lines (values in canonical JSON scalar
notation, at most LINE_MAX characters a line) — path (the script_src) · license · credit_line · floor (the image's
deterministic floor from assets.json, `<level>/<reason>`) · license_checked · public_ok · redistribute · commercial —
plus `sha256` of the file. Its hash (h12 = the first 12 hex) covers all of them, so changing any field, or the file,
needs the person again. `consent`, `originality_checked` and `ai_generated: true` are not supported in M1.

0.2.9 (on since 0.2.10): an AI-generated clip's entry — path exactly `clips/<16 hex>.mp4`, floor `generated/ai`, an
`ai_generated` object — is built by Studio from the pick record, s2v's lock and inspect (never from the draft); it
needs no assets.json image but a person's pick record whose sha256 is the file's. `unsupported()` passes it only for
a video with valid consent, which this version cannot give."""

import json
import os
import re

from .state.hashes import canonical, file_sha, hash_of

FIELDS = ("path", "license", "credit_line", "floor", "license_checked", "public_ok", "redistribute", "commercial")
BOOLS = ("license_checked", "public_ok", "redistribute", "commercial")
UNSUPPORTED = ("consent", "originality_checked")
LICENSE_UNCHECKED = ("TODO", "see README")
LINE_MAX = 200
FILE, DRAFT = "CREDITS.yaml", "CREDITS.draft.yaml"
AI_PATH = re.compile(r"^clips/([0-9a-f]{16})\.mp4$")
AI_FLOOR = "generated/ai"
# one fixed line per language for every generated clip of a video (s2v's own notice says the same)
AI_LINE = {"ko": "일부 영상은 AI로 생성했습니다(LTX-2.5).", "ja": "一部の映像は AI で生成しています（LTX-2.5）。",
           "en": "Some video clips are AI-generated (LTX-2.5)."}
AI_KEYS = ("kind", "model", "model_revision", "license_url", "tool", "prompt_sha256", "prompt", "inputs", "consent_at")


class CreditError(Exception):
    pass


def read(path):
    """({path: entry}, why or None) of a CREDITS file ({} and None when it does not exist)."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return {}, None
    try:
        data = json.loads(text)
    except ValueError:
        return None, "%s is not the JSON form Studio reads (block YAML is not read): write it as JSON" % (
            os.path.basename(path))
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or not all(isinstance(i, dict) and isinstance(i.get("path"), str) for i in items):
        return None, "%s needs {\"schema\": 1, \"items\": [{\"path\": …}, …]}" % os.path.basename(path)
    return {i["path"]: i for i in items}, None


def dumps(entries):
    return json.dumps({"schema": 1, "items": [entries[k] for k in sorted(entries)]}, ensure_ascii=False, indent=2,
                      sort_keys=True) + "\n"


def floor_of(asset):
    return "%s/%s" % (asset.get("floor") or "unknown", asset.get("floor_reason") or "-")


def ai_key(path):
    m = AI_PATH.match(path or "") if isinstance(path, str) else None
    return m.group(1) if m else None


def _fit(prefix, text):
    """`text` cut (with …) so that the line `prefix` + its canonical JSON is at most LINE_MAX characters."""
    text = " ".join(str(text or "").split())
    while len(prefix) + len(canonical(text).decode("utf-8")) > LINE_MAX and text:
        text = text[:-2].rstrip() + "…" if len(text) > 1 else ""
    return text


def ai_item(path, lang, lock, clip, s2v_version, consent_at):
    """The entry of a generated clip, from s2v's lock (`clip status --json`), inspect's clip entry and the consent's
    time — the draft is never read for it."""
    lock, clip = lock or {}, clip or {}
    inputs = [{"path": clip["from"], "sha256": clip.get("from_sha256")}] if clip.get("from") else []
    gen = {"kind": "video", "model": lock.get("model"), "model_revision": lock.get("model_revision"),
           "license_url": lock.get("license_url"), "tool": "script2video %s" % (s2v_version or "?"),
           "prompt_sha256": clip.get("prompt_sha256"),
           "prompt": _fit("ai_generated.prompt=", clip.get("prompt")), "inputs": inputs, "consent_at": consent_at}
    item = {"path": path, "license": lock.get("license"), "credit_line": AI_LINE.get(lang, AI_LINE["en"]),
            "floor": AI_FLOOR, "ai_generated": gen}
    item.update({k: True for k in BOOLS})
    return item


def _normalize_ai(item, file_path, clip):
    key = ai_key(item.get("path"))
    if key is None:
        raise CreditError("%s: an ai_generated entry is a generated clip only (clips/<key>.mp4)" % item.get("path"))
    out = {}
    for k in ("path", "license", "credit_line", "floor"):
        v = item.get(k)
        if not isinstance(v, str) or not v.strip():
            raise CreditError("%s needs %s (text)" % (item.get("path"), k))
        out[k] = v
    for k in BOOLS:
        if not isinstance(item.get(k), bool):
            raise CreditError("%s needs %s (true or false)" % (item.get("path"), k))
        out[k] = item[k]
    if out["floor"] != AI_FLOOR:
        raise CreditError("%s: floor must be %s" % (item.get("path"), AI_FLOOR))
    gen = item["ai_generated"]
    if sorted(gen) != sorted(AI_KEYS) or gen.get("kind") != "video":
        raise CreditError("%s: ai_generated needs exactly %s (kind video)" % (item.get("path"), ", ".join(AI_KEYS)))
    sha = file_sha(file_path)
    if sha is None:
        raise CreditError("%s: the file cannot be read" % item.get("path"))
    if not isinstance(clip, dict) or clip.get("choice") != "pick" or clip.get("approved_by") not in ("human", "proxy"):
        raise CreditError("%s: no pick of this clip is recorded (state.py clip-pick)" % item.get("path"))
    if clip.get("clip_sha256") != sha:
        raise CreditError("%s is not the clip the pick recorded — pick it again" % item.get("path"))
    out["sha256"] = sha
    out["ai_generated"] = gen
    for l in lines(out):
        if len(l) > LINE_MAX:
            raise CreditError("a line is longer than %d characters: %s…" % (LINE_MAX, l[:60]))
    return out


def normalize(item, file_path, asset, clip=None):
    """The normalized entry (raises CreditError). `asset`: the assets.json image whose script_src is item.path;
    `clip`: for a generated clip (an `ai_generated` object), the video's pick record of its key (state.clips)."""
    if isinstance(item.get("ai_generated"), dict):
        return _normalize_ai(item, file_path, clip)
    if asset is None:
        raise CreditError("%s is not a usable image of work/assets.json (its script_src)" % item.get("path"))
    out = {}
    for k in ("path", "license", "credit_line", "floor"):
        v = item.get(k)
        if not isinstance(v, str) or not v.strip():
            raise CreditError("%s needs %s (text)" % (item.get("path"), k))
        out[k] = v
    for k in BOOLS:
        if not isinstance(item.get(k), bool):
            raise CreditError("%s needs %s (true or false)" % (item.get("path"), k))
        out[k] = item[k]
    want = floor_of(asset)
    if out["floor"] != want:
        raise CreditError("%s: floor must be the image's floor %s" % (item.get("path"), want))
    sha = file_sha(file_path)
    if sha is None:
        raise CreditError("%s: the file cannot be read" % item.get("path"))
    out["sha256"] = sha
    for k in UNSUPPORTED + ("ai_generated",):
        if k in item:
            out[k] = item[k]
    for l in lines(out):
        if len(l) > LINE_MAX:
            raise CreditError("a line is longer than %d characters — shorten the draft: %s…" % (LINE_MAX, l[:60]))
    return out


def lines(entry):
    """The `key=value` lines the question shows (canonical JSON scalars); a generated clip's `ai_generated.*` too."""
    out = ["%s=%s" % (k, canonical(entry.get(k)).decode("utf-8")) for k in FIELDS]
    gen = entry.get("ai_generated")
    if isinstance(gen, dict):
        out += ["ai_generated.%s=%s" % (k, canonical(gen.get(k)).decode("utf-8")) for k in AI_KEYS]
    return out


def entry_hash(entry):
    return hash_of(entry)


def h12(entry):
    return entry_hash(entry)[:12]


def unsupported(entry, consent=None, why=None):
    """Why an entry is not supported in this version, or None. `consent`: the repository's AI video consent state
    (stdo/clips.consent_state) — an `ai_generated` object passes only for a video with consent "ok"; `why`: the
    consent's reason when it is not (the caller's)."""
    for k in UNSUPPORTED:
        if k in entry:
            return "%s is not supported in this version (no consent or originality records yet)" % k
    if entry.get("ai_generated") is True:
        return "ai_generated images are not supported in this version"
    gen = entry.get("ai_generated")
    if gen is not None and not (isinstance(gen, dict) and gen.get("kind") == "video" and consent == "ok" and
                                ai_key(entry.get("path"))):
        if consent != "ok":
            return "ai_generated entries need the repository's consent to AI video clips (/std config): %s" % (
                why or "no consent")
        return "ai_generated entries are a generated clip's only (clips/<key>.mp4, kind video)"
    return None


def assets_by_src(assets_data, brand=None):
    """{script_src: entry} of the usable images of assets.json, plus the brand logo when `brand` (look.brand_logo) is
    ok (0.0.26: floor public, judged live — it is no image of the source); an image of the source wins."""
    out = {i.get("script_src"): i for i in (assets_data or {}).get("images") or []
           if isinstance(i, dict) and i.get("status") == "ok" and i.get("script_src")}
    if brand and brand.get("status") == "ok" and brand.get("script_src"):
        from .look import brand_asset
        out.setdefault(brand["script_src"], brand_asset(brand))
    return out
