"""AI video clips (s2v 0.18 `::video{gen=…}`): the repository's consent, each pick key's state and the board's clip
rules. Read-only: nothing here writes (state.py's clip commands record, the checks judge).

0.2.9 ships the foundations dark: there is no consent command yet, so `consent_state` is always `off`
(`CONSENT_COMMAND`) and the script and board checks keep refusing `::video{gen}` as 0.2.8 did. The rest — the key
states, the records, the board's inputs — is in place and tested with the constant switched on.

A pick key (16 hex, s2v inspect `clips[].key`) is what a clip is a picture of: the prompt, the `from=` file, length,
size and seed. Two blocks with the same inputs share one key and one record. `state.clips` holds the person's record
per key: `{clip_ids, round, choice: pick|fallback|pending, pick, clip_sha256, h12, answer, approved_by, at}` —
`pending` is a redo waiting for its new round (no decision: the board check does not pass it)."""

import json
import os
import re

from .state.hashes import hash_of

# 0.2.10 turns this on with `setup.py config video-consent`; tests switch it to check the rules below
CONSENT_COMMAND = False
# the version of Studio's own conditions shown at consent: raise it when their wording changes (asks again)
CONSENT_TERMS = 1
CONSENT_FIELDS = ("license", "license_url", "license_sha256", "model", "model_revision")
MIN_S2V = (0, 18, 0)
# a failed candidate with one of these exits may come out on a plain rerun: 73 machine busy, 75 memory limit,
# 76 disk low, 130 interrupted (s2v README "Exit codes")
RETRY_EXITS = frozenset((73, 75, 76, 130))
STATES = ("recorded", "need-pick", "need-build", "failed")
CHOICES = ("pick", "fallback", "pending")
KEY_RE = re.compile(r"^[0-9a-f]{16}$")
PICK_RE = re.compile(r"^r(\d{1,4})-([1-4])$")
PICKED_RE = re.compile(r"^clips/([0-9a-f]{16})\.mp4$")
TAKES_MAX = 2  # takes= 1–2: the pick question has room for every candidate

OFF_WHY = "AI video generation cannot be turned on in this version of Studio"
NO_CONSENT = "this repository has no person's consent to AI video generation (setup.py config video-consent)"


# ---------- consent ----------

def consent_h12(lock):
    """The consent's hash over what it agreed to, in a form that does not depend on the repository's language: the
    pinned model and license (s2v `clip status --json` `lock`) and Studio's conditions' version. The runner revision is
    recorded only (a new runner keeps the consent)."""
    lock = lock if isinstance(lock, dict) else {}
    return hash_of({"lock": {k: lock.get(k) for k in CONSENT_FIELDS}, "terms": CONSENT_TERMS})[:12]


def consent_record(cfg):
    v = (cfg or {}).get("video_generation") if isinstance(cfg, dict) else None
    c = v.get("consent") if isinstance(v, dict) else None
    return c if isinstance(c, dict) else None


def consent_state(cfg, lock):
    """(`ok` | `off` | `stale`, why or None). `lock`: s2v `clip status --json`'s `lock` (None: unknown)."""
    if not CONSENT_COMMAND:
        return "off", OFF_WHY
    rec = consent_record(cfg)
    if rec is None:
        return "off", NO_CONSENT
    if not isinstance(lock, dict):
        return "stale", "s2v names no pinned video model (videogen.lock.json) — the consent cannot be checked"
    if rec.get("preview_h12") != consent_h12(lock):
        diff = [k for k in CONSENT_FIELDS if rec.get(k) != lock.get(k)]
        return "stale", "the consent is for another model, license or Studio conditions (%s) — consent again" % (
            ", ".join(diff) if diff else "conditions version %d" % CONSENT_TERMS)
    return "ok", None


def read_config(repo):
    try:
        with open(os.path.join(repo, ".claude", "studio", "config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


def repo_consent(repo, status=None):
    """consent_state of the repository's config. `status`: a callable giving s2v `clip status --json` (asked only
    when the consent can be on — never in this version)."""
    if not CONSENT_COMMAND:
        return "off", OFF_WHY
    cfg = read_config(repo)
    if consent_record(cfg) is None:
        return "off", NO_CONSENT
    st = None
    try:
        st = status() if status else None
    except Exception:  # noqa: BLE001 — closed: an s2v that cannot say leaves the consent unchecked
        st = None
    return consent_state(cfg, (st or {}).get("lock") if isinstance(st, dict) else None)


# ---------- inspect's clips ----------

def semver(text):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", str(text or ""))
    return tuple(int(x) for x in m.groups()) if m else None


def s2v_too_old(ins):
    """The problem line when the s2v that inspected the script is older than 0.18.0 (or says no version)."""
    v = semver((ins or {}).get("s2v_version")) if isinstance(ins, dict) else None
    if v is None or v < MIN_S2V:
        return "AI clips need s2v %s or later (this s2v is %s)" % (
            ".".join(map(str, MIN_S2V)), (ins or {}).get("s2v_version") if isinstance(ins, dict) else None)
    return None


def entries(ins):
    """inspect's `clips` (dicts only; [] for an older s2v or a script without generated videos)."""
    c = (ins or {}).get("clips") if isinstance(ins, dict) else None
    return [x for x in c if isinstance(x, dict)] if isinstance(c, list) else []


def visible(items, output=None):
    """The entries an output shows (any output when None)."""
    out = []
    for x in items:
        outs = x.get("outputs") if isinstance(x.get("outputs"), list) else []
        if (outs if output is None else output in outs):
            out.append(x)
    return out


def by_key(items):
    """{key: [entries]} in script order; entries without a key (their from= file is missing) are left out."""
    out = {}
    for x in items:
        k = x.get("key")
        if isinstance(k, str) and KEY_RE.match(k):
            out.setdefault(k, []).append(x)
    return out


def find_key(items, key8):
    """The one key starting with key8 (8 or 16 hex), or None."""
    found = [k for k in by_key(items) if k == key8 or (len(key8) == 8 and k.startswith(key8))]
    return found[0] if len(found) == 1 else None


def round_over(x):
    """s2v's rule: the current round ends with a pick from it or when it was closed (`clip redo --cancel`)."""
    rnd = x.get("round")
    pick = x.get("pick")
    m = PICK_RE.match(pick) if isinstance(pick, str) else None
    return (m is not None and int(m.group(1)) == rnd) or (x.get("closed") is not None and x.get("closed") == rnd)


def record_counts(rec, proxy):
    """Whether a record is a decision this session counts: a person's, or the proxy's inside the proxy session."""
    if not isinstance(rec, dict) or rec.get("choice") not in ("pick", "fallback"):
        return False
    return rec.get("approved_by") == "human" or (proxy and rec.get("approved_by") == "proxy")


def key_state(xs, rec, proxy=False):
    """recorded | need-pick | need-build | failed of one key (its inspect entries `xs`, its record `rec`), the first
    that holds:
    1. recorded — a decision this session counts, and s2v shows it: picked with the recorded clip's sha256, or the
       fallback;
    2. need-pick — the current round has a candidate (a failure beside it does not matter; a closed round has none),
       or the round is over with nothing to make (a person decides: keep, redo or fallback);
    3. need-build — no candidate, and no failure or only failures a rerun may fix (RETRY_EXITS); a pending redo's new
       round before its candidates too;
    4. failed — no candidate and a failure of another exit (the same inputs and seed would likely fail again)."""
    x = xs[0]
    if record_counts(rec, proxy):
        if rec["choice"] == "pick" and x.get("state") == "picked" and x.get("clip_sha256") and \
                x.get("clip_sha256") == rec.get("clip_sha256"):
            return "recorded"
        if rec["choice"] == "fallback" and x.get("state") == "fallback":
            return "recorded"
    if x.get("candidates"):
        return "need-pick"
    failed = [f for f in x.get("failed") or [] if isinstance(f, dict)]
    if failed and any(f.get("exit") not in RETRY_EXITS for f in failed):
        return "failed"
    if round_over(x) and not failed:
        # a round closed with nothing to pick and no failure (closed by hand in a terminal): the plan's §4.2-3 says
        # need-build; Studio asks the person instead (keep the fallback or redo), which never builds unasked
        return "need-pick"
    return "need-build"


def state_problem(st, key, xs, rec, proxy, video):
    """The board check's line for a key that is not `recorded`."""
    ids = ", ".join(x.get("clip_id") or "?" for x in xs)
    where = "clip %s (%s)" % (key[:8], ids)
    if isinstance(rec, dict) and rec.get("approved_by") not in (None, "human") and not proxy:
        return "%s: picked by the proxy — the person picks it again (state.py clip-pick-preview %s %s, ask, " \
               "clip-pick)" % (where, video, key[:8])
    if st == "need-build":
        return "%s: build first (the board's clip step: state.py clip-status %s)" % (where, video)
    if st == "need-pick":
        return "%s: pick the clip first (the board's clip step: state.py clip-pick-preview %s %s, ask, clip-pick)" % (
            where, video, key[:8])
    return "%s: the clip failed — redo it or keep the fallback (state.py clip-pick-preview %s %s, ask, clip-pick)" % (
        where, video, key[:8])


def board_problems(state, ins, output, proxy=False):
    """Every key the output shows must be `recorded` (the board's clip step)."""
    recs = state.get("clips") if isinstance(state.get("clips"), dict) else {}
    out = []
    for key, xs in by_key(visible(entries(ins), output)).items():
        rec = recs.get(key)
        st = key_state(xs, rec, proxy)
        if st != "recorded":
            out.append(state_problem(st, key, xs, rec, proxy, state.get("video")))
    return out


def proxy_records(state):
    """The keys whose record is the proxy's (sorted)."""
    recs = state.get("clips") if isinstance(state.get("clips"), dict) else {}
    return sorted(k for k, r in recs.items() if isinstance(r, dict) and r.get("approved_by") != "human")


def clip_images(ins):
    """The pictures a generated video shows besides the clip: its `from=` file (the first frame) always, its
    fallback while nothing is picked — as inspect `files` entries (kind image), for the picture rules."""
    have = set(f.get("path") for f in (ins or {}).get("files") or [] if isinstance(f, dict))
    out = []
    for x in entries(ins):
        if not x.get("outputs"):
            continue
        for p, sha in ((x.get("from"), x.get("from_sha256")),
                       (x.get("fallback") if x.get("state") != "picked" else None, None)):
            if isinstance(p, str) and p and p not in have:
                have.add(p)
                out.append({"path": p, "sha256": sha, "kind": "image"})
    return out


# ---------- AI credits (stdo/credits.py's ai_generated entries) ----------

class ViewUnknown(Exception):
    """What every language shows cannot be told (an s2v older than 0.18.0, or an inspect without clips)."""


def active_langs(state):
    """The languages whose videos show clips: every one not aborted (a done language's video still shows its clips).
    One helper for credit-prune, board and the video commit."""
    return sorted(l for l, L in (state.get("langs") or {}).items()
                  if isinstance(L, dict) and L.get("status") != "aborted")


def inspect_of(vdir, ctx, providers):
    """A function lang → that language's inspect (its script beside the given language's)."""
    def of(lang):
        if lang == ctx.get("lang"):
            return providers.inspect(ctx)
        return providers.inspect(dict(ctx, lang=lang, script=os.path.join(vdir, "script.%s.md" % lang)))
    return of


def view(state, ins_of):
    """(picked, present): the keys some current output of some active language shows picked now, and the keys any
    output of any active language shows at all — the union over the languages (review M3), so one language never
    undoes another's. Raises ViewUnknown when a language's inspect cannot tell (no clips array, s2v < 0.18.0)."""
    from .state import schema
    picked, present = set(), set()
    for lang in active_langs(state):
        ins = ins_of(lang)
        old = s2v_too_old(ins)
        if old or not isinstance((ins or {}).get("clips"), list):
            raise ViewUnknown("[%s] %s" % (lang, old or "s2v's inspect lists no clips"))
        for o in schema.current_outputs(state, lang):
            for k, xs in by_key(visible(entries(ins), o)).items():
                present.add(k)
                if xs[0].get("state") == "picked":
                    picked.add(k)
    return picked, present


def prune_targets(cred, picked):
    """The CREDITS paths of generated-clip entries whose clip no language shows picked now (`picked` from view):
    the key left the script, or s2v shows the fallback for it (a kept fallback, an unpick). A clip still picked stays
    (a redo's pending round shows the earlier clip), and so does one whose bytes changed (board asks for its credit
    again)."""
    from . import credits
    return sorted(p for p, e in (cred or {}).items() if credits.ai_key(p) and isinstance(e, dict) and
                  isinstance(e.get("ai_generated"), dict) and credits.ai_key(p) not in picked)


def stale_records(state, present):
    """The keys of state.clips no output of any active language shows any more (a prompt edit changed the key): their
    records are history and go with credit-prune (review M2)."""
    recs = state.get("clips") if isinstance(state.get("clips"), dict) else {}
    return sorted(k for k in recs if k not in present)


def credit_problems(vdir, state, lang, ins, output, consent, proxy=False, ins_of=None):
    """0.2.9 board: every clip the output shows picked by a person has an approved CREDITS entry of its bytes; no
    `ai_generated` object outside a generated clip's path; no entry of a clip no longer shown (credit-prune)."""
    from . import credits
    from .state.hashes import file_sha
    cred, why = credits.read(os.path.join(vdir, credits.FILE))
    if why:
        return []  # picture_problems reports it
    cred = cred or {}
    approved = state.get("credits") if isinstance(state.get("credits"), dict) else {}
    recs = state.get("clips") if isinstance(state.get("clips"), dict) else {}
    out = []
    for key, xs in by_key(visible(entries(ins), output)).items():
        rec = recs.get(key)
        if xs[0].get("state") != "picked" or not isinstance(rec, dict) or rec.get("choice") != "pick":
            continue
        p = "clips/%s.mp4" % key
        e = cred.get(p)
        if e is None:
            out.append("%s has no CREDITS entry (state.py credit-preview %s %s, ask, credit)" % (
                p, state.get("video"), p))
            continue
        a = approved.get(p)
        if not isinstance(a, dict) or a.get("hash") != credits.entry_hash(e):
            out.append("%s: its CREDITS entry is not the one the person approved — credit-preview, ask, credit" % p)
        elif a.get("approved_by") != "human" and not proxy:
            out.append("%s: its credit was approved in the proxy mode — the person runs `state.py credit` for it "
                       "again" % p)
        if e.get("sha256") != file_sha(os.path.join(vdir, p)):
            out.append("%s: the file is not the one its CREDITS entry was approved for" % p)
        u = credits.unsupported(e, consent)
        if u:
            out.append("%s: %s" % (p, u))
    for p, e in sorted(cred.items()):
        if isinstance(e, dict) and isinstance(e.get("ai_generated"), dict) and not credits.ai_key(p):
            out.append("%s: an ai_generated entry is a generated clip only (clips/<key>.mp4)" % p)
    try:
        picked, present = view(state, ins_of or (lambda l: ins))
    except ViewUnknown as e:
        out.append("cannot tell which clips the languages show: %s" % e)
        return out
    gone = prune_targets(cred, picked)
    old = stale_records(state, present)
    if gone or old:
        out.append("%s — run state.py credit-prune %s" % ("; ".join(
            x for x in ("CREDITS entries of clips no longer shown: %s" % ", ".join(gone) if gone else "",
                        "records of clips no longer in the script: %s" % ", ".join(k[:8] for k in old)
                        if old else "") if x), state.get("video")))
    return out
