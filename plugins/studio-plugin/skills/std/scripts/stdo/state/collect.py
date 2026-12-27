"""Current values for the router (m0b1-plan §1, §4): s2v inspect, brief, source, render and copy.
Providers are replaced by tests (import), never by flags or environment variables."""

import json
import os
import subprocess

from .. import machine, vpaths
from . import hashes, schema


class CollectError(Exception):
    def __init__(self, msg, code=1):
        Exception.__init__(self, msg)
        self.code = code


def run_inspect(s2v_path, script, hash_version=None, timeout=300):
    """`s2v inspect <script> --json` (no lock). exit 1: script errors, 2: usage — both fail here."""
    if not s2v_path:
        raise CollectError(machine.HINT, 2)
    cmd = ["node", os.path.join(s2v_path, "packages", "cli", "dist", "main.js"), "inspect", script, "--json"]
    if hash_version is not None:
        cmd += ["--hash-version", str(hash_version)]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise CollectError("cannot run s2v inspect: %s" % e)
    err = out.stderr.strip()
    if "Cannot find module" in err or "MODULE_NOT_FOUND" in err:
        raise CollectError("s2v is not built or this machine's s2v path (.claude/studio/local/machine.json) is "
                           "wrong (node: %s)" % err.splitlines()[0])
    if out.returncode == 2:
        raise CollectError("s2v inspect refused (usage): %s" % err)
    if out.returncode == 1 and " error " in err:
        raise CollectError("s2v inspect found errors in the script:\n%s" % err)
    if out.returncode != 0:
        raise CollectError("s2v inspect failed (exit %d): %s" % (out.returncode, err))
    try:
        return json.loads(out.stdout)
    except ValueError as e:
        raise CollectError("s2v inspect printed no JSON: %s" % e)


def run_version(s2v_path):
    """`s2v --version --json` (id, version, commit, dirty, stale_build)."""
    if not s2v_path:
        raise CollectError(machine.HINT, 2)
    cmd = ["node", os.path.join(s2v_path, "packages", "cli", "dist", "main.js"), "--version", "--json"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        return json.loads(out.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        raise CollectError("cannot read the s2v version: %s" % e)


def _main_js(s2v_path):
    if not s2v_path:
        raise CollectError(machine.HINT, 2)
    return os.path.join(s2v_path, "packages", "cli", "dist", "main.js")


def _json_call(s2v_path, args, what, ok=(0,), timeout=300):
    cmd = ["node", _main_js(s2v_path)] + list(args)
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise CollectError("cannot run s2v %s: %s" % (what, e))
    if out.returncode not in ok:
        raise CollectError("s2v %s failed (exit %d): %s" % (what, out.returncode, out.stderr.strip()[-2000:]))
    try:
        return json.loads(out.stdout)
    except ValueError as e:
        raise CollectError("s2v %s printed no JSON: %s" % (what, e))


def run_sentences(s2v_path, script):
    """`s2v sentences <script> --json` (no lock). The JSON comes even when lint finds errors (exit 1, as s2v
    prints it); exit 2 is a usage error."""
    return _json_call(s2v_path, ["sentences", script, "--json"], "sentences", ok=(0, 1))


def run_services_status(s2v_path):
    """`s2v services status --json`: the machine lock as s2v sees it (version 1, state_dir, busy)."""
    data = _json_call(s2v_path, ["services", "status", "--json"], "services status", timeout=120)
    if not isinstance(data, dict) or data.get("version") != 1:
        raise CollectError("s2v services status --json is not version 1")
    return data


def run_clip_status(s2v_path):
    """`s2v clip status --json` (0.18: no lock, no model loaded; exit 0 whatever it finds)."""
    data = _json_call(s2v_path, ["clip", "status", "--json"], "clip status", timeout=120)
    if not isinstance(data, dict) or "ready" not in data:
        raise CollectError("s2v clip status --json has no ready (s2v 0.18.0 or later is needed)")
    return data


CLIP_TIMEOUT, CLIP_INSPECT_TIMEOUT = 120, 60  # clip-pick holds the video's and the evidence's locks around these


def run_clip(s2v_path, args):
    """`s2v clip <args>` as a child process (state.py clip-status and clip-pick only): (exit, stdout, stderr)."""
    cmd = ["node", _main_js(s2v_path), "clip"] + list(args)
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=CLIP_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, "", "cannot run s2v clip: %s" % e
    return out.returncode, out.stdout, out.stderr


class Providers(object):
    def __init__(self, inspect=None, source=None, inspect_at=None, version=None, sentences=None, services=None,
                 clip_status=None, clip=None):
        self.inspect = inspect or (lambda ctx: run_inspect(ctx["s2v_path"], ctx["script"]))
        self.source = source or default_source
        self.inspect_at = inspect_at or (lambda ctx, hv: run_inspect(ctx["s2v_path"], ctx["script"], hash_version=hv))
        self.version = version or (lambda ctx: run_version(ctx["s2v_path"]))
        self.sentences = sentences or (lambda ctx: run_sentences(ctx["s2v_path"], ctx["script"]))
        self.services = services or (lambda ctx: run_services_status(ctx["s2v_path"]))
        self.clip_status = clip_status or (lambda ctx: run_clip_status(ctx["s2v_path"]))
        self.clip = clip or (lambda ctx, args: run_clip(ctx["s2v_path"], args))
        # clip-pick's inspect under its locks: a shorter timeout (a given inspect provider is used as it is)
        self.clip_inspect = self.inspect if inspect else (
            lambda ctx: run_inspect(ctx["s2v_path"], ctx["script"], timeout=CLIP_INSPECT_TIMEOUT))

    def collect(self, ctx, state, lang, ins=None):
        ins = ins if ins is not None else self.inspect(ctx)
        if ins.get("lang") != lang:
            raise CollectError("the script's lang %r is not %r" % (ins.get("lang"), lang))
        names = [o.get("name") for o in ins.get("outputs", [])]
        missing = [o for o in state["brief"]["outputs"] if o not in names]  # the router sends these to script
        h = ins["hashes"]
        live, text = self.source(ctx, state)
        L = state["langs"][lang]
        out_dir = vpaths.out_dir(ctx["repo"], ctx["studio_root"], state, lang)
        copy_dir = vpaths.copy_dir(ctx["repo"], ctx["studio_root"], state, lang)
        render = {o: hashes.render_sha(out_dir, o, lang, proxy=bool(L["renders"].get(o, {}).get("proxy")))
                  for o in state["brief"]["outputs"]}
        copies = {}
        for p in state["brief"]["platforms"]:
            if not schema.platform_ok(p):
                copies[p] = None  # a name that is not a platform name never becomes a path (M1h review Y1)
                continue
            path = L["copies"].get(p, {}).get("path") or os.path.join(copy_dir, p + ".md")
            copies[p] = hashes.file_sha(path if os.path.isabs(path) else os.path.join(ctx["repo"], path))
        out = {
            "s2v_version": ins.get("s2v_version"), "stale_build": ins.get("stale_build"),
            "hash_version": ins.get("hash_version"), "outputs": names,
            "brief_core": state["brief"]["core"], "content": h.get("content"),
            "source_hash": live, "source_live_hash": live, "source_text": text,
            "voice": h.get("voice"), "audio": h.get("audio"), "engine": h.get("engine") or {},
            "presentation": h.get("presentation_by_output") or {}, "reasons": ins.get("reasons") or {},
            "render": render, "copy": copies, "outputs_missing": missing,
            "credits": hashes.file_sha(os.path.join(ctx["vdir"], "CREDITS.yaml")),
            "proxy_credits": proxy_credits(state, ctx["repo"]),
            "proxy_clips": proxy_clips(state, ctx["repo"]),
            # 0.2.9: where each generated video's clip stands (inspect `clips`; [] without generated videos)
            "clips": clips_state(ins),
            # the files the script refers to (s2v lists them with their sha256): inputs of the check results
            "files": ins.get("files") if isinstance(ins.get("files"), list) else None,
        }
        notes = script_notes(ctx.get("script"))
        if notes is not None:  # 0.1.2: only when the script marks teaching notes (① binds them; s2v drops the marker)
            out["notes"] = notes
        from .. import clips as clips_mod
        spec = clips_mod.spec_of(ins)
        if spec is not None:  # 0.2.10: only with generated videos (① binds what they are made of)
            out["clips_spec"] = spec
        out["clip_consent"] = clip_consent(ctx, ins, names)
        return out


def script_notes(script):
    """The hash of the script's marked teaching-note blocks (claims/notes.blocks: the markers only, no s2v), or None
    when it marks none."""
    from ..claims import notes  # notes imports claims.check, which imports this module
    try:
        with open(script, encoding="utf-8") as f:
            blocks = notes.blocks(f.read())
    except (OSError, TypeError, UnicodeDecodeError):
        return None
    return hashes.hash_of(blocks) if blocks else None


def proxy_credits(state, repo, env=None):
    """"<proxy|person> <path> …" for the credits approved in the proxy mode, with the mode of this session — None when
    every credit is a person's (0.0.21, J173). In ③'s tuple and the board check's inputs: after the hand-over the
    person's session sees another value, so the router sends the work back to board, which asks for the person's
    credit before ③ (not only the video commit, J131)."""
    proxied = sorted(p for p, r in (state.get("credits") or {}).items()
                     if isinstance(r, dict) and r.get("approved_by") != "human")
    if not proxied:
        return None
    from .. import sandbox
    mode = "proxy" if sandbox.active(dict(os.environ) if env is None else env, repo) else "person"
    return "%s %s" % (mode, " ".join(proxied))


def proxy_clips(state, repo, env=None):
    """"<proxy|person> <key> …" for the clip records the proxy made, with the mode of this session — None when every
    record is a person's (0.2.9, as proxy_credits): in ③'s tuple and the board check's inputs, so the person's session
    goes back to board, where the person picks again."""
    from ..clips import proxy_records
    keys = proxy_records(state)
    if not keys:
        return None
    from .. import sandbox
    mode = "proxy" if sandbox.active(dict(os.environ) if env is None else env, repo) else "person"
    return "%s %s" % (mode, " ".join(keys))


def clip_consent(ctx, ins, outputs):
    """0.2.10 (D19): {output: the committed consent record's preview_h12 or "off"} for each output that shows a
    generated video — ③ binds it, so turning the consent off or giving it again sends those outputs back to board.
    Never this machine's lock: a colleague's other s2v keeps the tuple."""
    from .. import clips as clips_mod
    shown = [o for o in outputs if clips_mod.visible(clips_mod.entries(ins), o)]
    if not shown:
        return {}
    value = clips_mod.consent_value(clips_mod.read_config(ctx["repo"]))
    return {o: value for o in shown}


CLIP_FIELDS = ("key", "state", "round", "closed", "clip_sha256", "candidates", "failed")


def clips_state(ins):
    """The parts of inspect's `clips` the board's clip rule reads (not `closed_candidates`, information only)."""
    from ..clips import entries
    return [{k: x.get(k) for k in CLIP_FIELDS} for x in entries(ins)]


def default_source(ctx, state):
    """(live source_hash, the frozen copy's text) for a repository Markdown source. A URL source is never fetched here
    (m2-plan §6.3): its live hash is the frozen one — a changed page comes in only through a recorded recheck and its
    promotion — and its copy must be the one record-source recorded (`copy_sha`)."""
    src = state["source"]
    if src.get("kind") == "url":
        if not src.get("frozen_hash"):
            return None, None  # no copy yet: the router sends the work to `source`
        copy = frozen_copy_path(ctx["vdir"], src)
        try:
            with open(copy, "rb") as f:
                raw = f.read()
        except OSError as e:
            raise CollectError("the frozen source copy is missing: %s (%s)" % (copy, e.strerror))
        if src.get("copy_sha") and hashes.sha(raw) != src["copy_sha"]:
            raise CollectError("work/source/page.md is not the copy record-source recorded: run state.py "
                               "record-source %s again (after gate ① it puts the recorded copy back when a promotion "
                               "was cut short)" % state.get("video"))
        return src["frozen_hash"], raw.decode("utf-8", "replace")
    if src.get("kind") != "repo-md":
        raise CollectError("source kind %r is not supported yet" % src.get("kind"))
    live = hashes.source_hash_repo_md(ctx["repo"], src["path"], src.get("images", []))
    if not src.get("frozen_hash"):
        return live, None  # no copy yet: the router sends the work to `source`
    copy = frozen_copy_path(ctx["vdir"], src)
    try:
        with open(copy, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        raise CollectError("the frozen source copy is missing: %s (%s)" % (copy, e.strerror))
    return live, text


def frozen_copy_path(vdir, src):
    """00-plan §3.5 `work/source/` (the source's pinned copy, never edited): the copied file keeps
    the source's file name; a URL source's copy is the page's text `page.md`. (`work/source.md` is the analysis, not
    the copy.)"""
    if src.get("kind") == "url":
        return os.path.join(vdir, "work", "source", "page.md")
    return os.path.join(vdir, "work", "source", os.path.basename(src["path"]))
