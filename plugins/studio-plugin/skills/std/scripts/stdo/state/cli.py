"""state.py — a video's state, hashes and the router (M0b-1; m0b1-plan §6).

    state.py next <video> [--lang l] [--enter <stage> [--output o | --platform p]] [--json]
    state.py record-brief <video> --from <brief.json> [--lang l]
    state.py loop <video> <verify|1|3|4a|copy> [--lang l]
    state.py status [<video>] [--json]
    state.py sync                     (M3b)
    state.py begin <video> --source <path> --kind youtube|sns|onboarding|explainer [--lang l] [--ask-before tts,render]
                                                                           (M1b; the harness must be committed)
    state.py begin <video> --url https://<public domain>/… --kind youtube|sns [--lang l] [--ask-before …]
                                                                           (a public page: capture.py source next)
    state.py record-source <video> [--url https://<public domain>/…]
    state.py record-source <video> --from-recheck <n>                      (a URL source: promote a changed recheck)
    state.py record-recheck <video> <n>                                    (records capture.py recheck's result)
    state.py ask-before <video> <tts,render,copy,commit | none>            (0.0.28: the person's pause requests)
    state.py hold <video> lock --reason <busy line> [--kind tts|gen] [--lang l]
    state.py release-lock <video> [--lang l]
    state.py record-render <video> --output o [--lang l]                   (reads run_s2v.py's check file)
    state.py done <video> [--lang l]                                       (after the video commit)
    state.py abandon <video> [--lang l]                                    (evidence: 중단 <video> <lang>)
    state.py overlay --from <json> --expect <sha12>                        (evidence: 사내설정 <sha12>)
    state.py clip-status <video> [--lang l]                                (the board's clip step; stdo/state/clipcmd.py)
    state.py clip-pick-preview <video> <key8> [--no-build] [--lang l]
    state.py clip-pick <video> <key8> <keep|rN-n|redo|fallback> --expect <h12>   (evidence: the choice's label)
    state.py credit-prune <video>                                         (no evidence: AI clip credits no longer shown)

Exit: 0 ok · 1 failed · 2 usage/setup · 3 entry refused · 4 waiting for a person · 5 state lock busy.
"""

import json
import os
import re
import subprocess
import sys

from .. import criteria, machine, paths, vpaths
from . import backup, commands, flow, gates, harnessgate, schema, scriptlines, stagechecks, stagedoc, store
from .collect import CollectError, Providers
from .hashes import brief_core
from .router import decide, decide_without_script, precheck, section_tuple

C = commands


class Usage(Exception):
    pass


def _err(msg):
    sys.stderr.write("std state: %s\n" % msg)


def _repo(cwd):
    out = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                         env=paths.git_env())
    if out.returncode != 0:
        raise Usage("not inside a git repository: %s" % cwd)
    repo = out.stdout.strip()
    p = os.path.join(repo, ".claude", "studio", "config.json")
    try:
        with open(p, encoding="utf-8") as f:
            cfg = json.load(f)
    except OSError:
        raise Usage("no Studio harness here (%s is missing)" % p)
    except ValueError as e:
        raise Usage("%s is not JSON: %s" % (p, e))
    return repo, cfg


def _opts(rest, flags, values):
    """Parse --flag / --name value pairs and positionals."""
    out = {"_": []}
    it = iter(rest)
    for a in it:
        if a.startswith("--") and "=" in a:
            k, v = a.split("=", 1)
            if k not in values:
                raise Usage("unknown option: %s" % k)
            out[k] = v
            continue
        if a in flags:
            out[a] = True
        elif a in values:
            v = next(it, None)
            if v is None:
                raise Usage("%s needs a value" % a)
            out[a] = v
        elif a.startswith("-"):
            raise Usage("unknown option: %s" % a)
        else:
            out["_"].append(a)
    return out


def _ctx(repo, cfg, vdir, lang):
    return {"repo": repo, "studio_root": cfg.get("studio_root") or "studio", "vdir": vdir,
            "s2v_path": machine.s2v_path(repo),
            "script": os.path.join(vdir, "script.%s.md" % lang)}


def _ctx_of(repo, cfg):
    """The collect context of another video's language (the harness check reads videos in progress)."""
    def ctx_of(vdir, lang):
        return _ctx(repo, cfg, vdir, lang)
    return ctx_of


OUTPUT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def main(argv, providers=None, hooks=None, cwd=None, flock=None):
    """Writes need store.enable_writes() first: state.py's entry and the test driver call it."""
    providers = providers or Providers()
    hooks = hooks or {}
    cwd = cwd or os.getcwd()
    try:
        if not argv:
            raise Usage(__doc__.strip().splitlines()[2].strip())
        cmd, rest = argv[0], argv[1:]
        if cmd not in C.IMPLEMENTED:
            raise Usage("%s is not available in this version of state.py" % cmd)
        if cmd == "sync":
            raise Usage("sync arrives with actors in a later version")
        repo, cfg = _repo(cwd)
        root = cfg.get("studio_root") or "studio"
        unsafe = paths.local_problem(repo, root)
        if cmd == "status":
            return _status(repo, root, _opts(rest, {"--json", "--since-last"}, set()), unsafe, providers)
        if unsafe:
            raise Usage(unsafe)  # nothing machine-local is read or written through a link (m1-plan §3.1 review U1)
        o = _opts(rest, {"--json", "--proxy", "--begin", "--end", "--no-build"},
                  {"--lang", "--enter", "--output", "--platform", "--from", "--expect", "--source", "--kind",
                   "--reason", "--ask-before", "--url", "--from-recheck"})
        if cmd == "begin":
            return flow.begin(repo, cfg, root, o, providers, _ctx_of(repo, cfg))
        if cmd == "overlay":
            return flow.overlay(repo, o, hooks, list(argv))
        if not o["_"]:
            raise Usage("%s needs a video id" % cmd)
        vdir = store.video_dir(repo, root, o["_"][0])
        state = store.read_state(vdir)
        lang = o.get("--lang") or state["source_lang"]
        if lang not in state["langs"]:
            raise Usage("no language %s in %s" % (lang, state["video"]))
        ctx = _ctx(repo, cfg, vdir, lang)
        if cmd == "next":
            return _next(state, lang, ctx, o, providers)
        if cmd == "record-brief":
            return _record_brief(vdir, state, lang, ctx, o, providers, hooks, flock, cwd)
        if cmd == "loop":
            return _loop(vdir, lang, o, hooks, flock)
        if cmd == "stage-done":
            return _stage_done(vdir, state, lang, ctx, o, providers, hooks, flock)
        if cmd == "shown":
            return gates.shown(vdir, state, lang, ctx, o, providers, hooks)
        if cmd in ("credit", "credit-preview", "credit-prune"):
            from . import credit as cr
            clip_ctx = (dict(ctx, lang=lang), providers)  # 0.2.9: a generated clip's entry is built from s2v
            if cmd == "credit-prune":
                return cr.prune(vdir, state, lang, ctx, o, providers, hooks)
            if cmd == "credit-preview":
                return cr.preview(repo, root, vdir, state, o, clip_ctx)
            return cr.credit(repo, vdir, state, o, hooks, list(argv), gates._with_evidence, clip_ctx)
        if cmd in ("clip-status", "clip-pick-preview", "clip-pick"):
            from . import clipcmd
            if cmd == "clip-status":
                return clipcmd.status(repo, vdir, state, lang, ctx, o, providers)
            if cmd == "clip-pick-preview":
                return clipcmd.pick_preview(repo, vdir, state, lang, ctx, o, providers)
            return clipcmd.pick(repo, vdir, state, lang, ctx, o, providers, hooks, list(argv), gates._with_evidence)
        if cmd == "record-source":
            return flow.record_source(repo, vdir, state, cfg, hooks, url=o.get("--url"),
                                      from_recheck=o.get("--from-recheck"))
        if cmd == "record-recheck":
            from . import urlsource
            return urlsource.record_recheck(vdir, state, o, hooks)
        if cmd == "ask-before":
            return flow.ask_before(vdir, o, hooks)
        if cmd == "hold":
            return flow.hold(vdir, lang, o, hooks)
        if cmd == "release-lock":
            return flow.release_lock(vdir, state, lang, ctx, providers, hooks)
        if cmd == "record-render":
            return flow.record_render(repo, vdir, state, lang, o, hooks)
        if cmd == "done":
            return flow.done(repo, vdir, state, lang, hooks, root=root, ctx=ctx, providers=providers)
        if cmd == "abandon":
            return flow.abandon(repo, vdir, state, lang, o, hooks, list(argv))
        handler = {"approve": gates.approve, "reject-source-diff": gates.reject_source_diff,
                   "repin": gates.repin, "exclude-output": gates.exclude_output, "unlock": gates.unlock}[cmd]
        return handler(repo, vdir, state, lang, ctx, o, providers, hooks, list(argv))
    except (Usage, flow.Usage) as e:
        _err(str(e))
        return C.USAGE
    except schema.SchemaError as e:
        _err(str(e))
        return e.code
    except CollectError as e:
        _err(str(e))
        return e.code
    except store.Unsupported as e:
        _err(str(e))
        return C.USAGE
    except store.Busy as e:
        _err(str(e))
        return C.BUSY
    except store.Refused as e:
        _err(str(e))
        return e.code
    return C.FAIL


def _print(obj, as_json, line):
    sys.stdout.write((json.dumps(obj, ensure_ascii=False, sort_keys=True) if as_json else line) + "\n")


def _next(state, lang, ctx, o, providers):
    enter = o.get("--enter")
    output, platform = o.get("--output"), o.get("--platform")
    if enter:
        if enter not in schema.STAGES:
            raise Usage("unknown stage: %s" % enter)
        if enter in schema.OUTPUT_STAGES and not output:
            raise Usage("%s needs --output" % enter)
        if enter in schema.PLATFORM_STAGES and not platform:
            raise Usage("%s needs --platform" % enter)
        if output and output not in schema.current_outputs(state, lang):
            raise Usage("output %s is not in the brief" % output)
        if platform and platform not in schema.current_platforms(state, lang):
            raise Usage("platform %s is not in the brief" % platform)
    d = precheck(state, lang)  # done / held: no inspect needed
    if d is None and not os.path.exists(ctx["script"]):
        d = decide_without_script(state, lang, enter=enter)  # MJ-1: before the script exists
    elif d is None:
        cur = providers.collect(ctx, state, lang)
        d = decide(state, lang, cur, enter=enter, output=output, platform=platform)
    res = d.as_dict()
    # 0.0.28 Q2 · Q4 · Q5: the frontmatter lines the writer copies (the cast block from the start, aspect, maxDuration)
    fm_lines, notes = [], []
    if enter == "script" and not (d.done or d.stop or d.held) and d.enter not in ("refused", "null-hash"):
        try:
            fm_lines = scriptlines.cast_lines(ctx["repo"], ctx["studio_root"], lang)
            more, notes = scriptlines.output_lines(ctx["repo"], state.get("kind"), schema.current_outputs(state, lang),
                                                   current_platform_map(state, lang))
            fm_lines += more
        except (scriptlines.NotReady, scriptlines.PlanProblem) as e:
            _err(str(e))
            return C.FAIL
        except criteria.Missing as e:
            _err("the format's criteria cannot be read (%s)" % e)
            return C.FAIL
        res["frontmatter"] = fm_lines
        from .. import clips as clips_mod  # 0.2.10 (§5.1): only when the repository has a consent record
        clips_value = clips_mod.writer_value(ctx["repo"], ctx.get("s2v_path"), lambda: providers.clip_status(ctx))
        if clips_value is not None:
            res["clips"] = clips_value
    src_line = None
    if enter == "copy" and not (d.done or d.stop or d.held) and d.enter not in ("refused", "null-hash"):
        from ..distribute import rules as rules_mod
        from ..distribute.check import source_line
        try:  # the platform's rules may say the description has no link (link: none)
            link = rules_mod.read(ctx["repo"], platform)[0]["link"]
        except rules_mod.RulesProblem:
            link = "body"  # validate_copy reports the rules
        src_line = source_line(ctx["repo"], state, lang) if link == "body" else None  # 0.0.28 Q11
        if src_line:
            res["source_line"] = src_line
    # 0.0.28 Q15: the steps the person asked to be asked before
    step = enter or (d.redo or {}).get("stage")
    ask = step if step in (state.get("ask_before") or []) and not (d.done or d.stop or d.held) else None
    if ask:
        res["ask_before"] = ask
    res.update(_where(ctx, state, lang))
    where_lines = ["scope: %s%s" % (res["scope"], " (no external audit before ③)" if res["scope"] == "internal"
                                    else ""), "out: " + res["out"], "copy: " + res["copy"]]
    if d.done:
        _print(res, o.get("--json"), "%s: finished" % lang)
        return C.OK
    if d.stop or d.held:
        what = d.stop["stop"] if d.stop else d.held.get("state")
        _print(res, o.get("--json"), "%s: waiting for a person (%s)" % (lang, what))
        _extra(o, [], [], None, where=where_lines)
        return C.WAIT
    where = ""
    if d.redo:
        where = d.redo["stage"] + "".join(" %s=%s" % (k, d.redo[k]) for k in ("output", "platform", "mode") if k in d.redo)
    # 0.2.7 F12: the document of the stage to go to (cast/tts/audition/② are make.md sections)
    to = d.redo["stage"] if d.redo and (not enter or d.enter == "refused") else (enter if enter else None)
    if to in stagedoc.STAGE_DOC and d.enter != "null-hash":
        res["doc"], res["section"] = stagedoc.doc_of(to, state.get("scope"))
        where_lines = list(where_lines) + ["doc: " + stagedoc.line(to, state.get("scope"))]
    if enter:
        if d.enter == "refused":
            _print(res, o.get("--json"), "%s: not yet — start from %s" % (enter, where))
            _extra(o, [], [], None, where=[x for x in where_lines if x.startswith("doc: ")])
            return C.REFUSED
        if d.enter == "null-hash":
            for n in d.null_reasons:
                _err("%s cannot be computed: %s" % (n["hash"], "; ".join(n["reasons"]) or "no reason given"))
            _print(res, o.get("--json"), "%s: cannot enter (a hash is missing)" % enter)
            return C.FAIL
        _print(res, o.get("--json"), "%s: go" % enter)
        _extra(o, fm_lines, notes, ask, src_line, where=where_lines, clips=res.get("clips"))
        return C.OK
    _print(res, o.get("--json"), "%s: next %s" % (lang, where or "nothing to redo"))
    _extra(o, fm_lines, notes, ask, where=where_lines)
    return C.OK


def _where(ctx, state, lang):
    """The video's scope and the folders of its renders and copy for this language (repository-relative; a local
    video's are under <sr>/local/). An internal video has no external audit before ③ and its auditor does not count
    internal information as a finding (commands/board.md, atoms/_auditor.md)."""
    def rel(p):
        return p.replace(os.sep, "/") + "/"
    return {"scope": state.get("scope"), "out": rel(vpaths.out_dir("", ctx["studio_root"], state, lang)),
            "copy": rel(vpaths.copy_dir("", ctx["studio_root"], state, lang))}


def _extra(o, fm_lines, notes, ask, src_line=None, where=(), clips=None):
    """next's lines after its verdict (text mode; --json carries them as `frontmatter`, `ask_before`, `scope`, `out`
    and `copy`)."""
    if o.get("--json"):
        return
    for line in where:
        sys.stdout.write(line + "\n")
    if fm_lines:
        sys.stdout.write("frontmatter (the writer puts these lines in the script exactly; targetDuration: a number "
                         "in that range):\n%s\n" % "\n".join("  " + l for l in fm_lines))
    if clips is not None:
        sys.stdout.write("clips: %s\n" % clips)
    for n in notes:
        _err(n)
    if src_line:
        sys.stdout.write("in the description: %s\n" % src_line)
    if ask:
        sys.stdout.write("ask the person before %s (they asked) — AskUserQuestion before the stage's first command\n"
                         % ask)


def brief_path(src, vdir, cwd):
    """The brief file `--from` names (0.0.28 Q3): a relative path against the current folder when the file exists
    there, else against the video folder; every form must resolve inside the video folder (record-brief gets the
    guard's allow, so it reads nothing else). Usage names the tried paths."""
    tried = [src] if os.path.isabs(src) else [os.path.join(cwd, src), os.path.join(vdir, src)]
    p = tried[0] if os.path.isabs(src) or os.path.isfile(tried[0]) else tried[1]
    if not os.path.isfile(p):
        raise Usage("no brief file at %s" % " or ".join(tried))
    if not os.path.realpath(p).startswith(os.path.realpath(vdir) + os.sep):
        raise Usage("the brief must be a file inside the video folder %s (tried %s)" % (vdir, " then ".join(tried)))
    return p


def audience_missing(repo, platform, want, kind):
    """The refusal for a platform file without `audience`: the exact lines a person adds or changes."""
    from ..distribute import rules as rules_mod
    lines = ["audience: %s" % want]
    try:
        with open(rules_mod.path(repo, platform), encoding="utf-8") as f:
            outs = rules_mod.frontmatter(f.read()).get("outputs") or []
        if platform == "internal" and any(isinstance(o, dict) and o.get("name") == "youtube" for o in outs):
            lines.append("- name: internal  (instead of `- name: youtube` under outputs)")
    except (OSError, UnicodeDecodeError, rules_mod.RulesProblem):
        pass
    return (".claude/studio/platforms/%s.md has no audience line (or cannot be read) — a %s video may name only "
            "platforms for %s videos. A person adds to its frontmatter: %s; or runs /std platform refresh %s (its "
            "draft shows the lines to check)" % (platform, kind, want, "; ".join(lines), platform))


def current_platform_map(state, lang):
    """{platform: [output, …]} of the brief without the language's excluded outputs and platforms."""
    outs = set(schema.current_outputs(state, lang))
    m = {p: [x for x in state["brief"]["platforms"].get(p) or [] if x in outs]
         for p in schema.current_platforms(state, lang)}
    return {p: v for p, v in m.items() if v}


def _record_brief(vdir, state, lang, ctx, o, providers, hooks, flock, cwd=None):
    src = o.get("--from")
    if not src:
        raise Usage("record-brief needs --from <brief.json>")
    p = brief_path(src, vdir, cwd or os.getcwd())
    try:
        with open(p, encoding="utf-8") as f:
            b = json.load(f)
    except (OSError, ValueError) as e:
        raise schema.SchemaError("cannot read the brief: %s" % e)
    if not isinstance(b, dict):
        raise schema.SchemaError("the brief is not an object")
    outputs, platforms = b.get("outputs"), b.get("platforms")
    claims, roles = b.get("claims") or [], b.get("roles") or []
    if not isinstance(claims, list) or not all(isinstance(x, str) for x in claims):
        raise schema.SchemaError("brief claims must be a list of claim ids")
    if not isinstance(roles, list) or not all(isinstance(r, dict) and isinstance(r.get("name"), str) for r in roles):
        raise schema.SchemaError("brief roles must be a list of {name, …}")
    if not isinstance(outputs, list) or not outputs:
        raise schema.SchemaError("the brief has no outputs (a video needs at least one; to stop it, abandon)")
    bad = [x for x in outputs if not isinstance(x, str) or not OUTPUT_NAME.match(x)]
    if bad:
        raise schema.SchemaError("not output names: %s" % ", ".join(map(str, bad)))
    if not isinstance(platforms, dict) or not platforms:
        raise schema.SchemaError("the brief has no platforms (every video kind has platform copy)")
    bad_p = [p for p in platforms if not schema.platform_ok(p)]
    if bad_p:
        raise schema.SchemaError("not platform names: %s" % ", ".join(map(repr, bad_p)))
    want = schema.KINDS.get(state.get("kind"))
    from ..distribute import rules as rules_mod
    unchecked = []
    for p in sorted(platforms):  # the only platform-file reads for the audience (the guard reads none)
        aud = rules_mod.audience(ctx["repo"], p)
        if aud is None:
            raise schema.SchemaError(audience_missing(ctx["repo"], p, want, state.get("kind")))
        if aud != want:
            raise schema.SchemaError("platform %s is for %s videos (its audience), and %s is a %s kind"
                                     % (p, aud, state.get("kind"), want))
        try:
            if not rules_mod.read(ctx["repo"], p)[1]:
                unchecked.append(p)
        except rules_mod.RulesProblem:
            unchecked.append(p)
    for p in unchecked:  # copy fails until a person checks it; the brief may come first
        sys.stderr.write("warning: platforms/%s.md is not checked yet — the copy fails until a person checks it "
                         "(/std platform refresh %s)\n" % (p, p))
    for p, outs in platforms.items():
        if not isinstance(outs, list) or not outs or not all(isinstance(x, str) for x in outs):
            raise schema.SchemaError("platform %s needs a list of outputs" % p)
        stray = [x for x in outs if x not in outputs]
        if stray:
            raise schema.SchemaError("platform %s uses outputs outside the brief: %s" % (p, ", ".join(stray)))
    # outputs are shared by name; one shape per output; the whole script plays in every output, so a platform whose
    # limit is below the format's lower bound cannot be used for this kind (state/scriptlines.py)
    try:
        length = criteria.read(ctx["repo"], state.get("kind"))["length_seconds"]
    except criteria.Missing as e:
        raise schema.SchemaError("the format's criteria cannot be read (%s)" % e)
    try:
        scriptlines.output_plan(ctx["repo"], platforms, outputs, length)
    except scriptlines.PlanProblem as e:
        raise schema.SchemaError(str(e))
    if os.path.exists(ctx["script"]):
        # the brief comes before the script: only once a script exists are its outputs checked
        # (and `next` checks them on every call)
        names = {x.get("name") for x in (providers.inspect(ctx).get("outputs") or [])}
        unknown = [x for x in outputs if x not in names]
        if unknown:
            raise schema.SchemaError("outputs not in the script: %s" % ", ".join(unknown))
    core = brief_core(claims, roles)
    from ..claims.brief import BriefProblem, assets_problem, estimate
    box = {}

    def check(s):  # under the lock (MINOR 4): approved outputs/platforms cannot be removed here
        why = assets_problem(vdir, s)  # the source's images are checked before the brief (J61 · J74)
        if why:
            raise store.Refused(why, C.REFUSED)
        try:  # the length estimate is Studio's own (m1-plan §7.2), from the copy and source.md as they are now
            box["estimate"] = estimate(ctx["repo"], vdir, s, claims)
        except BriefProblem as e:
            raise store.Refused(str(e), C.FAIL)
        removed_o = set(s["brief"]["outputs"]) - set(outputs)
        removed_p = set(s["brief"]["platforms"]) - set(platforms)
        for L in s["langs"].values():
            ap = L["approved"]
            if "1" not in ap:
                continue
            locked = [x for x in removed_o if x in ap.get("3", {}) or x in ap.get("4a", {})]
            locked += [x for x in removed_p if x in ap.get("4b", {})]
            if locked:
                raise store.Refused("approved outputs/platforms cannot be removed here: %s — use exclude-output"
                                    % ", ".join(sorted(locked)), C.REFUSED)

    def change(s):
        s["brief"] = {"core": core, "outputs": list(outputs), "platforms": dict(platforms)}
        for L in s["langs"].values():  # an excluded output (platform) recorded again comes back
            L["excluded"]["outputs"] = [x for x in L["excluded"]["outputs"] if x not in outputs]
            L["excluded"]["platforms"] = [x for x in L["excluded"]["platforms"] if x not in platforms]

    store.write(vdir, lambda s: {"event": "record-brief", "core": core, "outputs": outputs, "platforms": platforms,
                                 "estimate": box["estimate"]}, change, hooks=hooks, check=check, **({"flock": flock} if flock else {}))
    sys.stdout.write("brief_core %s\n" % core)
    e = box["estimate"]
    sys.stdout.write("estimated length %s s (%d characters ÷ %s per second; the format allows %s–%s s)\n"
                     % (e["seconds"], e["chars"], e["chars_per_sec"], e["min"], e["max"]))
    return C.OK


def _stage_done(vdir, state, lang, ctx, o, providers, hooks, flock):
    """Record that a stage finished for its scope, with its section's current tuple. Only a stage
    `next --enter` would allow may be recorded (no skipping ahead)."""
    if len(o["_"]) < 2:
        raise Usage("stage-done needs a stage: %s" % "|".join(schema.DONE_STAGES))
    stage = o["_"][1]
    if stage not in schema.DONE_STAGES:
        raise Usage("%s is not recorded with stage-done (gates are approved; source and brief have "
                    "their own records)" % stage)
    output, platform = o.get("--output"), o.get("--platform")
    gate = schema.section_gate(stage)
    if gate in ("3", "4a") and not output:
        raise Usage("%s needs --output" % stage)
    if gate == "4b" and not platform:
        raise Usage("%s needs --platform" % stage)
    if gate in ("1", "2") and (output or platform):
        raise Usage("%s takes no --output or --platform" % stage)
    if not os.path.exists(ctx["script"]):
        raise schema.SchemaError("no script yet: %s" % ctx["script"])
    d = precheck(state, lang)
    if d:
        _err("%s is %s" % (lang, "finished" if d.done else "held"))
        return C.WAIT if d.held else C.USAGE
    # the harness must be committed (m1-plan §4.1: the same check as begin)
    why = flow.harness_refusal(ctx["repo"], providers, _ctx_of(ctx["repo"], _cfg_of(ctx["repo"])))
    if why:
        raise store.Refused(why, C.REFUSED)
    scope = stagechecks.scope_of(stage, output, platform)
    o_key = output if gate in ("3", "4a") else None
    p_key = platform if gate == "4b" else None
    box = {}

    def check(s):  # judged under the lock, on the state and the files as they are now
        first = precheck(s, lang)
        if first:
            raise store.Refused("%s is %s" % (lang, "finished" if first.done else "held"),
                                C.WAIT if first.held else C.USAGE)
        # the current values are read under the video's lock (M1b review Y9): the tuple recorded and the check's
        # inputs are those of the same moment (another state writer waits up to store.LOCK_WAIT, then exits 5)
        cur = providers.collect(ctx, s, lang)
        d = decide(s, lang, cur, enter=stage, output=output, platform=platform)
        if d.stop:
            raise store.Refused("waiting for a person (%s)" % d.stop["stop"], C.WAIT)
        if d.held:
            raise store.Refused("waiting for a person (%s)" % d.held.get("state"), C.WAIT)
        if d.enter == "null-hash":
            raise store.Refused("\n".join("%s cannot be computed: %s" % (n["hash"], "; ".join(n["reasons"]) or
                                                                          "no reason given") for n in d.null_reasons),
                                C.FAIL)
        if d.enter != "allowed":
            r = d.redo or {}
            where = r.get("stage", "an earlier stage") + "".join(
                " %s=%s" % (k, r[k]) for k in ("output", "platform") if k in r)
            raise store.Refused("%s cannot be recorded yet: the work is at %s" % (stage, where), C.REFUSED)
        box["tuple"] = schema.project(stage, section_tuple(s, lang, cur, gate, output, platform))
        # the stage's check result: pass, this scripts version, the inputs as they are now (v3 N2)
        try:
            stagechecks.verify(stage, stagechecks.Inputs(ctx, s, lang, scope, cur, providers), cur.get("s2v_version"))
        except stagechecks.CheckProblem as e:
            raise store.Refused(str(e), C.FAIL)
        if stage == "script":  # the script may use only the images record-source recorded as checked (J61 · J74)
            from ..claims.brief import assets_problem
            why_a = assets_problem(vdir, s)
            if why_a:
                raise store.Refused(why_a, C.REFUSED)
        if stage == "render":
            why_r = flow.render_problem(s, lang, output, ctx["repo"])
            if why_r:
                raise store.Refused(why_r, C.FAIL)

    rec = {"stage": stage, "output": o_key, "platform": p_key, "at": schema.now()}

    def change(s):
        L = s["langs"][lang]
        L["done_stages"] = [r for r in L.get("done_stages", [])
                            if not (r["stage"] == stage and r.get("output") == o_key
                                    and r.get("platform") == p_key)] + [dict(rec, tuple=box["tuple"])]

    store.write(vdir, {"event": "stage-done", "lang": lang, "stage": stage, "output": o_key,
                       "platform": p_key}, change, hooks=hooks, check=check,
                **({"flock": flock} if flock else {}))
    sys.stdout.write("%s done\n" % stage)
    return C.OK


def _cfg_of(repo):
    try:
        with open(os.path.join(repo, ".claude", "studio", "config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


def _loop(vdir, lang, o, hooks, flock):
    if len(o["_"]) < 2 or o["_"][1] not in schema.LOOPS:
        raise Usage("loop needs a stage: %s" % "|".join(schema.LOOPS))
    stage = o["_"][1]
    box = {}

    def check(s):  # MINOR 1: never over an existing held state, never on a finished language
        L = s["langs"][lang]
        if L["status"] in ("done", "aborted"):
            raise store.Refused("%s is %s: nothing to loop" % (lang, L["status"]), C.USAGE)
        if L.get("held"):
            raise store.Refused("%s is held (%s): resolve it first" % (lang, L["held"].get("state")), C.WAIT)

    def change(s):
        L = s["langs"][lang]
        L["loops"][stage] += 1
        box["n"] = L["loops"][stage]
        if L["loops"][stage] >= 3:
            L["held"] = {"state": "stagnation", "detail": {"stage": stage}, "since": schema.now()}

    store.write(vdir, {"event": "loop", "lang": lang, "stage": stage}, change, hooks=hooks, check=check,
                **({"flock": flock} if flock else {}))
    if box["n"] >= 3:
        sys.stdout.write("%s: held (stagnation after %d loops at %s)\n" % (lang, box["n"], stage))
        return C.WAIT
    sys.stdout.write("%s: loop %d at %s\n" % (lang, box["n"], stage))
    return C.OK


def _status(repo, root, o, unsafe=None, providers=None):
    vids = []
    for base in (os.path.join(repo, root, "videos"), os.path.join(repo, root, "local", "videos")):
        if os.path.isdir(base):
            vids += [os.path.join(base, n) for n in sorted(os.listdir(base))]
    want = o["_"][0] if o["_"] else None
    if want and want not in [os.path.basename(v) for v in vids]:
        raise Usage("no video %s" % want)
    out = []
    for vdir in vids:
        if want and os.path.basename(vdir) != want:
            continue
        try:
            st = store.read_state(vdir)
        except schema.SchemaError as e:
            out.append({"video": os.path.basename(vdir), "error": str(e)})
            continue
        bst = backup.read_status(repo, st["video"]) if st["location"] == "local" else None
        out.append({"video": st["video"], "location": st["location"],
                    "backup_warning": (bst or {}).get("warning"),
                    "proxy_approvals": _proxy(st),
                    "langs": {k: {"status": v["status"], "stage": v["stage"], "held": v["held"],
                                  "step": _step(st, k)}
                              for k, v in st["langs"].items()},
                    "incomplete_events": store.incomplete(vdir, st),
                    "unreadable_log_lines": sum(1 for e in store.read_log(vdir) if e.get("event") == "unreadable")})
    warns = [w for w in (unsafe, None if unsafe else _guard_ran_warning(repo)) if w]
    warns += _setup_warnings(repo, root)  # M1i: hooks, ignore blocks, machine.json, platforms checked, range check
    hres = harnessgate.check(repo, providers=providers, ctx_of=_ctx_of(repo, _cfg_of(repo)))
    harness = hres.lines()
    since = _since_last(repo) if o.get("--since-last") else None
    if since is not None:
        warns.append(since)
    if o.get("--json"):
        sys.stdout.write(json.dumps({"videos": out, "warnings": warns, "harness_uncommitted": harness,
                                     "pronounce_leftover": hres.leftover,
                                     "claude_code": os.environ.get("CLAUDE_CODE_VERSION") or None},
                                    ensure_ascii=False, sort_keys=True) + "\n")
    else:
        for v in out:
            if "error" in v:
                sys.stdout.write("%s: %s\n" % (v["video"], v["error"]))
                continue
            for k, L in v["langs"].items():
                sys.stdout.write("%s [%s] %s%s\n" % (v["video"], k, L["step"],
                                                      "" if L["status"] in ("done", "aborted") or L["held"] else
                                                      " — state.py next %s says the next step" % v["video"]))
            if v["incomplete_events"]:
                sys.stdout.write("%s: incomplete events %s (not applied)\n" % (v["video"], v["incomplete_events"]))
            if v.get("proxy_approvals"):
                sys.stdout.write("%s: approved by proxy (a person must approve again): %s\n"
                                 % (v["video"], ", ".join(v["proxy_approvals"])))
            if v.get("backup_warning"):
                sys.stdout.write("%s: backup: %s\n" % (v["video"], v["backup_warning"]))
            if v["unreadable_log_lines"]:
                sys.stdout.write("%s: %d unreadable line(s) in approvals.jsonl\n" % (v["video"], v["unreadable_log_lines"]))
        for w in warns:
            sys.stdout.write("warning: %s\n" % w)
        if harness:
            more = len(harness) - harnessgate.MAX_LIST
            sys.stdout.write("harness changes not committed (begin and stage-done wait for a harness commit): %s%s\n"
                             % (", ".join(harness[:harnessgate.MAX_LIST]), " and %d more" % more if more > 0 else ""))
        if hres.leftover:
            sys.stdout.write("%s: %s\n" % (harnessgate.PRONOUNCE, harnessgate.LEFTOVER))
    return C.OK


GATE_MARK = {"1": "①", "2": "②", "3": "③", "4a": "④a", "4b": "④b"}


def _step(st, lang):
    """status's line for a language (0.2.7 F20), from state.json only — no s2v inspect (`next` decides the next
    step): finished / aborted, held:<state>, or the last gate approved for every current output (③ ④a) or platform
    (④b). Approvals are not removed when they go stale (the router compares tuples), so this is history."""
    L = st["langs"][lang]
    if L["status"] in ("done", "aborted"):
        return "finished" if L["status"] == "done" else "aborted"
    if L.get("held"):
        return "held:%s" % L["held"].get("state")
    approved = L.get("approved") or {}
    last = None
    for g in schema.GATES:
        rec = approved.get(g)
        if g in ("3", "4a", "4b"):
            try:
                keys = schema.current_outputs(st, lang) if g != "4b" else schema.current_platforms(st, lang)
            except (KeyError, TypeError):
                keys = []
            if not keys or not isinstance(rec, dict) or any(not isinstance(rec.get(k), dict) for k in keys):
                continue
            proxy = any(rec[k].get("approved_by") == "proxy" for k in keys)
        elif isinstance(rec, dict):
            proxy = rec.get("approved_by") == "proxy"
        else:
            continue
        last = "last approval %s%s" % (GATE_MARK[g], " (proxy)" if proxy else "")
    return last or "no approval yet"


def _proxy(st):
    out = []
    for lg, L in st["langs"].items():
        for g, rs in L["approved"].items():
            items = rs.items() if g in ("3", "4a", "4b") else [(None, rs)]
            for k, r in items:
                if isinstance(r, dict) and r.get("approved_by") == "proxy":
                    out.append("%s %s%s" % (lg, g, "(%s)" % k if k else ""))
    return out


PLATFORM_CHECKED_DAYS = 180


def _setup_warnings(repo, root):
    """status (m1-plan §11): what keeps Studio from working as designed on this machine."""
    import datetime
    import glob as _glob
    from .. import ignore
    out = []
    try:
        if machine.s2v_path(repo) is None:
            out.append("this machine has no s2v path (.claude/studio/local/machine.json) — /std config s2v.path")
    except Exception as e:  # noqa: BLE001 — an unsafe local folder is reported elsewhere
        out.append("machine.json cannot be read (%s)" % e)
    try:
        from ..commit.gitx import Git
        from ..hooks import install
        git = Git(repo)
        git.cwd = git.toplevel()
        hs = install.status(git, git.cwd, dict(os.environ))
        if not hs.get("valid"):
            out.append("the pre-commit hook: %s — run python3 .claude/studio/scripts/hooks.py install"
                       % "; ".join(hs.get("reasons") or ["not valid"]))
    except Exception as e:  # noqa: BLE001
        out.append("the pre-commit hook cannot be checked (%s)" % e)
    try:
        with open(os.path.join(repo, ".gitignore"), encoding="utf-8") as f:
            _rest, block = ignore.split(f.read())
    except (OSError, ValueError):
        block = None
    if block is None:
        out.append(".gitignore has no Studio block — /std init or /std update puts it back")
    elif ignore.outdated(block, root):  # pilot-1 P8: an older block leaves CREDITS.draft.yaml and audio/ untracked
        out.append("the Studio block in .gitignore is older than this version — /std update")
    try:
        from ..commit.gitx import Git, GitError
        with open(os.path.join(Git(repo).common_dir(), "info", "exclude"), encoding="utf-8") as f:
            _rest, xblock = ignore.split(f.read())
        if xblock is not None and ignore.outdated(xblock, root):
            out.append("the Studio block in info/exclude is older than this version — /std update")
    except (OSError, ValueError, GitError, ignore.BlockError):
        pass  # a missing block is the hook check's (above)
    today = datetime.date.today()
    for p in sorted(_glob.glob(os.path.join(repo, ".claude", "studio", "platforms", "*.md"))):
        try:
            from ..distribute import rules
            with open(p, encoding="utf-8") as f:
                _r, checked = rules.parse(f.read())
        except Exception:  # noqa: BLE001 — a file without rules is the copy check's to refuse
            continue
        name = os.path.basename(p)[:-3]
        try:
            age = (today - datetime.date.fromisoformat(checked)).days if checked else None
        except ValueError:
            age = None
        if age is None:
            out.append("platforms/%s.md is not checked by a person yet (its copy cannot pass)" % name)
        elif age > PLATFORM_CHECKED_DAYS:
            out.append("platforms/%s.md was checked %d days ago — a person compares it with the platform's help "
                       "again" % (name, age))
    return out


def _since_last(repo):
    """The commits since the last range check (`check_commit.py --since-last`)."""
    try:
        with open(os.path.join(repo, ".claude", "studio", "local", "last-checked.json"), encoding="utf-8") as f:
            last = (json.load(f) or {}).get("head")
    except (OSError, ValueError, AttributeError):
        last = None
    from ..commit.gitx import Git
    git = Git(repo)
    if not last:
        return "no range check yet — run python3 .claude/studio/scripts/check_commit.py --since-last"
    try:
        n = int(git.text("rev-list", "--count", "%s..HEAD" % last).strip() or 0)
    except Exception:  # noqa: BLE001
        return "the last range check's commit is not in this history — run check_commit.py --since-last"
    return None if n == 0 else ("%d commit(s) since the last range check — run python3 .claude/studio/scripts/"
                                "check_commit.py --since-last" % n)


def _guard_ran_warning(repo):
    """M0b-1: a warning only (the requirement comes with M0d-2). Session id: CLAUDE_CODE_SESSION_ID
    (m0-measure X2, A; interactive re-check B2 pending)."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not sid:
        return None
    p = os.path.join(repo, ".claude", "studio", "local", "guard-ran.json")
    try:
        with open(p, encoding="utf-8") as f:
            seen = json.load(f)
    except (OSError, ValueError):
        seen = {}
    # the record is {"schema": 1, "sessions": {sid: …}} (guard/ranlog.py; commit/checks.py guard_ran_problem reads
    # it the same way) — 0.2.7 F21: the session ids are under `sessions`, not at the top level
    sessions = seen.get("sessions") if isinstance(seen, dict) else None
    if not isinstance(sessions, dict) or sid not in sessions:
        return "the Studio guard has not run in this session (is the plugin enabled?)"
    return None
