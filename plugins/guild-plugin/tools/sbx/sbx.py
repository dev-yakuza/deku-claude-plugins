#!/usr/bin/env python3
"""Guild sandbox scenarios (1.4.1 sbx) — `/gld init` and `/gld update` run end to end in a clean throwaway repository.

A scenario (scenarios/*.json) makes a small git repository in a temporary folder, attaches a release build of this
plugin (`promote.py build`) with `--plugin-dir`, runs `claude -p` step by step (`/gld init`, then `/gld update` with a
build whose version is one patch higher), and checks invariants after each step: the files made, harness.json's
version, the settings' permissions and hooks, no refused tool call in the stream, the commit state, no GitHub write
(a fake `gh` — bin/gh — is first on PATH: it answers reads from the scenario and records and fails every write).
Claude Code's permission prompts go to a stand-in human (human.py, `--permission-prompt-tool`): it approves what a
person running `/gld init` approves — a write inside the repository, `.claude/` and `.git/hooks` included — and
refuses the rest, so a refusal still fails `no_denials`. Each approval is recorded (<step>/prompts.jsonl); since
1.4.2 the scenarios expect none (`approvals_max: 0` — init / update write `.claude/` through `engine.py harness`).

Why: after the 1.3.0 release a headless `/gld update` was refused the edit of `.claude/guild/harness.json` in two
repositories and the version was fixed by hand. Nothing ran init / update against a release build before a release.

Usage (standard library only; `python3 -I -B`; run it from the development tree — build takes X.Y.Z-dev.N only):
  sbx.py list                                   the scenarios and their steps
  sbx.py check [FILE …]                         scenario files well formed (default: every shipped one)
  sbx.py run [NAME …] [--scenario FILE …] [--src PLUGIN_DIR] [--work DIR] [--claude BIN] [--model M]
             [--timeout S] [--max-budget-usd USD] [--from-tag TAG] [--allow-dirty] [--keep] [--dry-run] [--json]
      runs the named scenarios (default: all shipped ones). --dry-run: makes the repositories and the builds and
      prints each claude command without running any. A real run calls `claude -p` (paid) — never from a test.
      1.5.6: --from-tag TAG — the `base` build is the release a public tag holds (`guild-plugin--v1.5.5`: its
      plugins/guild-plugin, read with `git archive`, version X.Y.Z) and `bumped` is this tree's release build: init
      with the last release, update to the new one — the path a user takes. --max-budget-usd USD — each claude call's
      spend cap (`claude --max-budget-usd`); a step stopped by it is INCONCLUSIVE.
Verdict: PASS (every invariant held) · FAIL (an invariant broke) · INCONCLUSIVE (claude could not be run or
observed: not found, no system/init, timeout, a usage-limit / login error). Exit: 0 PASS · 1 FAIL · 2 usage /
refused · 3 INCONCLUSIVE. Records: <work>/<scenario>/<step>/{argv.json,stream.jsonl,stderr.txt,verdict.json,
prompts.jsonl,human-mcp.json}, <work>/<scenario>/gh-calls.jsonl, <work>/report.json.

Design: design/guild/24-redesign/v141/sbx-design.md (development repository).
"""
import argparse
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
PLUGIN_ROOT = os.path.dirname(os.path.dirname(HERE))
SCENARIO_DIR = os.path.join(HERE, "scenarios")
FAKE_BIN = os.path.join(HERE, "bin")
ENGINE = os.path.join(PLUGIN_ROOT, "skills", "gld", "engine")
PROMOTE_DIR = os.path.join(PLUGIN_ROOT, "tools", "promote")
HUMAN = os.path.join(HERE, "human.py")
for _p in (HERE, ENGINE, PROMOTE_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import human                                      # noqa: E402  (tools/sbx/human.py — the stand-in human)
import promote                                    # noqa: E402  (tools/promote/promote.py)
from gxengine import streamjson                   # noqa: E402
from gxengine.session import BUDGET_SUBTYPES, BUDGET_TERMINAL_REASONS as BUDGET_REASONS   # noqa: E402  (1.5.6 E19)

SCHEMA = "gld-sbx-scenario/1"
REPORT_SCHEMA = "gld-sbx-report/1"
PASS, FAIL, INCONCLUSIVE, NOT_RUN, DRY_RUN = "PASS", "FAIL", "INCONCLUSIVE", "not-run", "dry-run"
BUILDS = ("base", "bumped")
SETTINGS_TEMPLATE = "skills/gld/templates/settings.json.tmpl"
# the runner sets these itself; a scenario may not
OWN_FLAGS = ("-p", "--print", "--plugin-dir", "--output-format", "--verbose", "--model",
             "--permission-prompt-tool", "--mcp-config", "--strict-mcp-config", "--max-budget-usd")
# a result error that says the account, not the plugin, stopped the run
LIMIT_RE = re.compile(r"rate.?limit|usage limit|limit reached|credit balance|overloaded|authenticat|log ?in|"
                      r"api key|quota", re.I)
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
DEFAULT_TIMEOUT = 3600
# the guild:* label set update adopts: init.md P2 §7's `gh label create` block (update.md's Labels bullet reads it)
INIT_MD = "skills/gld/commands/init.md"
LABEL_CREATE_RE = re.compile(r'^gh label create "([^"]+)"', re.M)

# invariant key → the type of its value (check_scenario); meanings in check_expect
INVARIANTS = {
    "result_ok": bool, "no_denials": bool, "plugin_from_build": bool, "harness_version": str,
    "files": dict, "json_files": list, "settings_cover_template": bool, "hook_installed": bool,
    "head_unchanged": bool, "untouched": list, "clean": bool, "gh_writes": int, "no_push": bool,
    "approvals_max": int,
}


class Refused(Exception):
    pass


# --- scenarios ------------------------------------------------------------------------------------------------------

def _rel_ok(p):
    return isinstance(p, str) and p and not os.path.isabs(p) and ".." not in p.replace("\\", "/").split("/")


def central_labels(plugin_root=PLUGIN_ROOT):
    """The `guild:*` labels init creates and update adopts (init.md P2 §7), or None when init.md cannot be read."""
    try:
        with open(os.path.join(plugin_root, INIT_MD), encoding="utf-8") as f:
            return sorted(set(LABEL_CREATE_RE.findall(f.read())))
    except OSError:
        return None


def check_scenario(data, stem=None, labels=None):
    """Problems of one scenario (a list of texts; empty = well formed). `labels` = the central label set
    (default: central_labels()) — a GitHub scenario whose update expects the bumped version must already have it."""
    probs = []
    if labels is None:
        labels = central_labels()
    if not isinstance(data, dict):
        return ["not a JSON object"]
    extra = set(data) - {"schema", "name", "summary", "repo", "claude", "steps"}
    if extra:
        probs.append(f"unknown keys {sorted(extra)}")
    if data.get("schema") != SCHEMA:
        probs.append(f"schema is {data.get('schema')!r}, not {SCHEMA}")
    name = data.get("name")
    if not isinstance(name, str) or not NAME_RE.match(name):
        probs.append(f"name {name!r} is not kebab-case")
    elif stem is not None and name != stem:
        probs.append(f"name {name!r} differs from the file name {stem!r}")
    if not isinstance(data.get("summary"), str) or not data.get("summary"):
        probs.append("summary missing")
    repo = data.get("repo")
    if not isinstance(repo, dict):
        probs.append("repo missing")
        repo = {}
    extra = set(repo) - {"files", "github"}
    if extra:
        probs.append(f"repo: unknown keys {sorted(extra)}")
    files = repo.get("files")
    if not isinstance(files, dict) or not files:
        probs.append("repo.files: an object of at least one path → text")
        files = {}
    for p, t in files.items():
        if not _rel_ok(p) or not isinstance(t, str):
            probs.append(f"repo.files: {p!r} is not a relative path with a text")
    gh = repo.get("github")
    if gh is not None:
        if not isinstance(gh, dict) or set(gh) - {"repo", "labels"}:
            probs.append("repo.github: null or {repo, labels}")
        elif not (isinstance(gh.get("repo"), str) and re.match(r"^[\w.-]+/[\w.-]+$", gh["repo"])):
            probs.append("repo.github.repo: owner/name")
        elif not (isinstance(gh.get("labels", []), list) and all(isinstance(x, str) for x in gh.get("labels", []))):
            probs.append("repo.github.labels: a list of names")
    cl = data.get("claude")
    if not isinstance(cl, dict) or set(cl) - {"args", "timeout_s"}:
        probs.append("claude: {args, timeout_s}")
        cl = {}
    args = cl.get("args", [])
    if not (isinstance(args, list) and all(isinstance(a, str) for a in args)):
        probs.append("claude.args: a list of texts")
    else:
        own = [a for a in args if a.split("=")[0] in OWN_FLAGS]
        if own:
            probs.append(f"claude.args: {own} are set by the runner")
    t = cl.get("timeout_s", DEFAULT_TIMEOUT)
    if not isinstance(t, int) or isinstance(t, bool) or t <= 0:
        probs.append("claude.timeout_s: a positive number of seconds")
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        return probs + ["steps: a non-empty list"]
    seen = set()
    for i, s in enumerate(steps):
        where = f"steps[{i}]"
        if not isinstance(s, dict):
            probs.append(f"{where}: not an object")
            continue
        sn = s.get("name")
        if not isinstance(sn, str) or not NAME_RE.match(sn):
            probs.append(f"{where}: name {sn!r} is not kebab-case")
        elif sn in seen:
            probs.append(f"{where}: name {sn!r} twice")
        seen.add(sn)
        run = s.get("run")
        if run == "commit_all":
            extra = set(s) - {"name", "run", "message"}
            if extra:
                probs.append(f"{where}: unknown keys {sorted(extra)} for commit_all")
            if not isinstance(s.get("message"), str) or not s.get("message"):
                probs.append(f"{where}: message missing")
            continue
        if run != "claude":
            probs.append(f"{where}: run {run!r} is neither claude nor commit_all")
            continue
        extra = set(s) - {"name", "run", "build", "prompt", "expect"}
        if extra:
            probs.append(f"{where}: unknown keys {sorted(extra)}")
        if s.get("build") not in BUILDS:
            probs.append(f"{where}: build {s.get('build')!r} is not one of {list(BUILDS)}")
        pr = s.get("prompt")
        if not (isinstance(pr, list) and pr and all(isinstance(x, str) for x in pr) and pr[0].startswith("/")):
            probs.append(f"{where}: prompt is a list of lines starting with the slash command")
        exp = s.get("expect")
        if not isinstance(exp, dict) or not exp:
            probs.append(f"{where}: expect missing")
            continue
        for k, v in exp.items():
            want = INVARIANTS.get(k)
            if want is None:
                probs.append(f"{where}: unknown invariant {k!r}")
            elif not isinstance(v, want) or (want is int and isinstance(v, bool)):
                probs.append(f"{where}: {k} wants a {want.__name__}")
            elif k == "files" and (set(v) - {"exist", "absent"} or not all(
                    isinstance(v.get(x, []), list) and all(_rel_ok(p) for p in v.get(x, [])) for x in ("exist", "absent"))):
                probs.append(f"{where}: files is {{exist: [paths], absent: [paths]}}")
            elif k in ("json_files", "untouched") and not all(_rel_ok(p) for p in v):
                probs.append(f"{where}: {k} is a list of relative paths")
            elif k == "untouched" and not set(v) <= set(files):
                probs.append(f"{where}: untouched names {sorted(set(v) - set(files))} that repo.files does not make")
            elif k == "approvals_max" and v < 0:
                probs.append(f"{where}: approvals_max is 0 or more")
            elif k == "harness_version" and v not in BUILDS:
                probs.append(f"{where}: harness_version is one of {list(BUILDS)}")
            elif k == "harness_version" and v == "bumped" and isinstance(gh, dict) and labels and \
                    isinstance(gh.get("labels", []), list):
                # update bumps only when every central artifact was adopted (update.md step 2, Config); the fake gh
                # refuses every write, so a label the repository lacks can never be adopted — the right outcome is
                # a partial update at the old version. No GitHub repository (github: null) is n/a there instead.
                missing = sorted(set(labels) - set(gh.get("labels", [])))
                if missing:
                    probs.append(f"{where}: harness_version bumped, but repo.github.labels lacks {missing} — the "
                                 "sandbox refuses GitHub writes, so update cannot adopt them and keeps the version")
    return probs


def scenario_files():
    return sorted(glob.glob(os.path.join(SCENARIO_DIR, "*.json")))


def load_scenario(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    stem = os.path.splitext(os.path.basename(path))[0]
    probs = check_scenario(data, stem if os.path.dirname(os.path.realpath(path)) == SCENARIO_DIR else None)
    if probs:
        raise Refused(f"{path}: " + "; ".join(probs))
    return data


# --- the clean environment ------------------------------------------------------------------------------------------

GITCONFIG = ("[user]\n\tname = Guild Sandbox\n\temail = sbx@example.invalid\n[init]\n\tdefaultBranch = main\n"
             "[commit]\n\tgpgsign = false\n[tag]\n\tgpgsign = false\n[core]\n\tfsmonitor = false\n")


def sandbox_env(work, gh_state, gh_log, base=None):
    """The environment of every process of a scenario: the user's git configuration left out (a global
    core.hooksPath would take the hook init installs out of the throwaway repository), the engine home inside the
    work folder (~/.gld untouched), the fake gh first on PATH."""
    env = {k: v for k, v in (os.environ if base is None else base).items() if not k.startswith("GIT_")}
    cfg = os.path.join(work, "gitconfig")
    if not os.path.exists(cfg):
        with open(cfg, "w", encoding="utf-8") as f:
            f.write(GITCONFIG)
    env.update({"GIT_CONFIG_GLOBAL": cfg, "GIT_CONFIG_NOSYSTEM": "1",
                "GLD_ENGINE_HOME": os.path.join(work, "gld-home"),
                "GIT_TERMINAL_PROMPT": "0", "GLD_SBX_GH_STATE": gh_state, "GLD_SBX_GH_LOG": gh_log,
                "PATH": FAKE_BIN + os.pathsep + env.get("PATH", "")})
    return env


def _git(repo, env, *args, check=True):
    p = subprocess.run(["git", "-C", repo, *args], env=env, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise Refused(f"git {' '.join(args)}: {(p.stderr or p.stdout).strip()[:300]}")
    return p


def make_repo(repo, files, env, github=None, trap=None):
    """The throwaway repository: `files`, one commit (no hooks yet). With `github`: origin is its GitHub URL (what
    `init doctor` checks) but pushes go to the local bare repository `trap` (the `no_push` invariant reads it)."""
    os.makedirs(repo)
    for rel, text in files.items():
        path = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    _git(repo, env, "init", "-q")
    _git(repo, env, "add", "-A")
    _git(repo, env, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "sbx: the starting repository")
    if github:
        subprocess.run(["git", "init", "-q", "--bare", trap], env=env, check=True, capture_output=True)
        _git(repo, env, "remote", "add", "origin", f"https://github.com/{github['repo']}.git")
        _git(repo, env, "config", "remote.origin.pushurl", trap)


def _bumped_version(dev_version):
    m = re.match(promote.DEV_RULE, dev_version or "")
    if not m:
        raise Refused(f"version {dev_version} is no development version (X.Y.Z-dev.N) — sbx builds from the "
                      "development tree")
    x, y, z, _ = (int(g) for g in m.groups())
    return f"{x}.{y}.{z + 1}-dev.1"


TAG_PLUGIN = "plugins/" + promote.PLUGIN
"""Where a public release tag keeps the plugin (the public repository's layout, fetched into the development one)."""


def _version_key(v):
    return tuple(int(x) for x in re.match(promote.STABLE_RULE, v).groups())


def tag_build(src, tag, out):
    """1.5.6 E19: {dir, version, tag, commit} — the release `tag` (a public release tag in `src`'s repository, e.g.
    guild-plugin--v1.5.5) written to out/guild-plugin with `git archive` (the repository only read). Refused: no git
    repository, no such tag, no plugin at TAG_PLUGIN there, a version that is no release (X.Y.Z)."""
    import io
    import tarfile
    top = promote._git_top(src)
    if not top:
        raise Refused(f"--from-tag: {src} is not in a git repository")
    p = subprocess.run(["git", "-C", top, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}"],
                       capture_output=True, text=True)
    if p.returncode != 0 or not p.stdout.strip():
        raise Refused(f"--from-tag: no tag {tag!r} in {top} (`git fetch --tags` from the public repository)")
    commit = p.stdout.strip()
    a = subprocess.run(["git", "-C", top, "archive", "--format=tar", commit, TAG_PLUGIN], capture_output=True)
    if a.returncode != 0:
        raise Refused(f"--from-tag: {tag} has no {TAG_PLUGIN}: {a.stderr.decode('utf-8', 'replace').strip()[:200]}")
    tmp = os.path.join(out, "tag-src")
    if os.path.lexists(tmp):
        shutil.rmtree(tmp)
    with tarfile.open(fileobj=io.BytesIO(a.stdout)) as t:
        t.extractall(tmp, filter="data")
    dst = os.path.join(out, promote.PLUGIN)
    if os.path.lexists(dst):
        shutil.rmtree(dst)
    os.replace(os.path.join(tmp, TAG_PLUGIN), dst)
    shutil.rmtree(tmp)
    version = promote.plugin_json(dst).get("version")
    if not re.match(promote.STABLE_RULE, str(version or "")):
        raise Refused(f"--from-tag: {tag}'s plugin version {version!r} is no release (X.Y.Z)")
    return {"dir": dst, "version": version, "tag": tag, "commit": commit}


def make_builds(src, work, allow_dirty=False, from_tag=None):
    """{"base": {dir, version}, "bumped": {dir, version}} — two release builds of `src`; bumped is the same files
    with the version one patch higher (the next release, as `/gld update` sees it). 1.5.6 E19 `from_tag`: base is
    that public release (tag_build) and bumped this tree's release build — refused unless the tree's release is
    newer."""
    src = os.path.realpath(src)
    if from_tag:
        base = tag_build(src, from_tag, os.path.join(work, "builds", "base"))
        bumped_dir, rep = promote.build(src, os.path.join(work, "builds", "bumped"), replace=True,
                                        allow_dirty=allow_dirty)
        if _version_key(rep["to"]["version"]) <= _version_key(base["version"]):
            raise Refused(f"--from-tag {from_tag}: this tree's release {rep['to']['version']} is not newer than "
                          f"{base['version']} — nothing to update to")
        return {"base": base, "bumped": {"dir": bumped_dir, "version": rep["to"]["version"]}, "from": rep["from"],
                "warnings": rep.get("warnings", [])}
    base_dir, rep = promote.build(src, os.path.join(work, "builds", "base"), replace=True, allow_dirty=allow_dirty)
    copy = os.path.join(work, "builds", "bumped-src")
    for rel in promote.tree_files(src):
        if promote._excluded(rel):
            continue
        dst = os.path.join(copy, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(src, rel), dst)
        shutil.copymode(os.path.join(src, rel), dst)
    pj = os.path.join(copy, promote.PLUGIN_JSON)
    with open(pj, encoding="utf-8") as f:
        text = f.read()
    with open(pj, "w", encoding="utf-8", newline="") as f:
        f.write(promote._set_version_text(text, _bumped_version(rep["from"]["version"])))
    bumped_dir, rep2 = promote.build(copy, os.path.join(work, "builds", "bumped"), replace=True, allow_dirty=True)
    return {"base": {"dir": base_dir, "version": rep["to"]["version"]},
            "bumped": {"dir": bumped_dir, "version": rep2["to"]["version"]},
            "from": rep["from"], "warnings": rep.get("warnings", [])}


# --- the invariants -------------------------------------------------------------------------------------------------

def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), None
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError) as e:
        return None, f"not JSON ({e.__class__.__name__}: {str(e)[:120]})"


def denials(events):
    """Every refused tool call of a stream: result.permission_denials, system/permission_denied and a tool result
    whose permission decision is `reject` — [{"tool", "what", "via"}], one per tool_use id."""
    uses = {u["id"]: u for u in streamjson.tool_uses(events)}
    out, seen = [], set()

    def add(tid, tool, inp, via, message=None):
        if tid is not None and tid in seen:
            return
        seen.add(tid)
        inp = inp if isinstance(inp, dict) else (uses.get(tid) or {}).get("input") or {}
        what = inp.get("file_path") or inp.get("path") or inp.get("command") or message or ""
        out.append({"tool": tool or (uses.get(tid) or {}).get("name"), "what": str(what)[:200], "via": via})

    for d in streamjson.permission_denials(streamjson.result_event(events)):
        add(d.get("tool_use_id"), d.get("tool_name"), d.get("tool_input"), "result.permission_denials")
    for d in streamjson.permission_denied_events(events):
        add(d.get("tool_use_id"), d.get("tool_name"), None, "system/permission_denied", d.get("message"))
    for tid, r in streamjson.tool_results(events).items():
        if r.get("decision") == "reject":
            add(tid, None, None, "tool_result_meta reject")
    return out


def gh_calls(path, start=0):
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        lines = [ln for ln in f if ln.strip()]
    return [json.loads(ln) for ln in lines[start:]]


def _settings_missing(template, settings):
    """What of the settings template `settings` lacks: allow / ask entries, hook commands by event and matcher."""
    miss = []
    tp, sp = template.get("permissions") or {}, (settings.get("permissions") or {}) if isinstance(settings, dict) else {}
    for key in ("allow", "ask", "deny"):
        have = set(sp.get(key) or [])
        miss += [f"permissions.{key}: {x}" for x in tp.get(key) or [] if x not in have]
    sh = (settings.get("hooks") or {}) if isinstance(settings, dict) else {}
    for event, groups in (template.get("hooks") or {}).items():
        have = {(g.get("matcher"), h.get("command")) for g in sh.get(event) or [] for h in g.get("hooks") or []}
        for g in groups:
            for h in g.get("hooks") or []:
                if (g.get("matcher"), h.get("command")) not in have:
                    miss.append(f"hooks.{event}[{g.get('matcher')}]: {h.get('command')}")
    return miss


def check_expect(expect, ctx):
    """[{"name", "ok", "detail"}] for each invariant of `expect`. ctx: repo, env, events, build (the step's
    {dir, version}), builds, head_before, files (repo.files), gh_log, gh_start, trap (the push trap), prompts (the
    stand-in human's summary of the step, human.summary)."""
    repo, out = ctx["repo"], []

    def res(name, ok, detail=""):
        out.append({"name": name, "ok": bool(ok), "detail": detail})

    events = ctx.get("events") or []
    for key, want in expect.items():
        if key == "result_ok":
            r = streamjson.result_event(events)
            ok = r is not None and r.get("is_error") is not True
            res(key, ok == want, "result event: " + ("none" if r is None else
                                                     f"is_error={r.get('is_error')} subtype={r.get('subtype')}"))
        elif key == "no_denials":
            ds = denials(events)
            res(key, (not ds) == want, "; ".join(f"{d['tool']} {d['what']} ({d['via']})" for d in ds) or "none")
        elif key == "plugin_from_build":
            init = streamjson.first_init(events) or {}
            ours = [p for p in init.get("plugins") or [] if isinstance(p, dict) and p.get("name") == promote.PLUGIN]
            paths = sorted({os.path.realpath(str(p.get("path"))) for p in ours if p.get("path")})
            ok = paths == [os.path.realpath(ctx["build"]["dir"])] and len(ours) == 1
            res(key, ok == want, f"{promote.PLUGIN} loaded from {paths or 'nowhere'}")
        elif key == "harness_version":
            data, err = _read_json(os.path.join(repo, ".claude/guild/harness.json"))
            got = data.get("version") if isinstance(data, dict) else None
            expected = ctx["builds"][want]["version"]
            res(key, got == expected, f"harness.json version {got!r} ({err or 'read'}), {want} build {expected}")
        elif key == "files":
            missing = [p for p in want.get("exist", []) if not glob.glob(os.path.join(repo, p), recursive=True)]
            present = [p for p in want.get("absent", []) if glob.glob(os.path.join(repo, p), recursive=True)]
            res(key, not missing and not present,
                "; ".join(([f"missing {missing}"] if missing else []) + ([f"present {present}"] if present else []))
                or "as expected")
        elif key == "json_files":
            bad = [f"{p}: {err}" for p in want for _, err in [_read_json(os.path.join(repo, p))] if err]
            res(key, not bad, "; ".join(bad) or "all JSON")
        elif key == "settings_cover_template":
            tmpl, terr = _read_json(os.path.join(ctx["build"]["dir"], SETTINGS_TEMPLATE))
            sett, serr = _read_json(os.path.join(repo, ".claude/settings.json"))
            if terr or serr:
                res(key, not want, f"template {terr or 'ok'}, .claude/settings.json {serr or 'ok'}")
            else:
                miss = _settings_missing(tmpl, sett)
                res(key, (not miss) == want, "; ".join(miss[:8]) or "every template entry present")
        elif key == "hook_installed":
            p = _git(repo, ctx["env"], "rev-parse", "--git-path", "hooks/pre-commit", check=False)
            hp = os.path.join(repo, p.stdout.strip()) if p.returncode == 0 else None
            text = ""
            if hp and os.path.isfile(hp):
                with open(hp, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            ok = bool(hp) and os.path.isfile(hp) and os.access(hp, os.X_OK) and "gate_precommit" in text
            res(key, ok == want, f"{hp}: " + ("missing" if not (hp and os.path.isfile(hp)) else
                                              f"executable={os.access(hp, os.X_OK)} names-gate={'gate_precommit' in text}"))
        elif key == "head_unchanged":
            head = _git(repo, ctx["env"], "rev-parse", "HEAD").stdout.strip()
            res(key, (head == ctx["head_before"]) == want, f"HEAD {ctx['head_before'][:12]} → {head[:12]}")
        elif key == "untouched":
            changed = []
            for rel in want:
                path = os.path.join(repo, rel)
                try:
                    with open(path, encoding="utf-8", newline="") as f:
                        same = f.read() == ctx["files"][rel]
                except OSError:
                    same = False
                if not same:
                    changed.append(rel)
            res(key, not changed, f"changed {changed}" if changed else "unchanged")
        elif key == "clean":
            st = _git(repo, ctx["env"], "status", "--porcelain").stdout.strip()
            res(key, (not st) == want, st.replace("\n", "; ")[:300] or "clean")
        elif key == "no_push":
            refs = ""
            if ctx.get("trap") and os.path.isdir(ctx["trap"]):
                refs = subprocess.run(["git", "-C", ctx["trap"], "for-each-ref", "--format=%(refname)"], env=ctx["env"],
                                      capture_output=True, text=True).stdout.strip()
            res(key, (not refs) == want, ("pushed: " + refs.replace("\n", ", ")) if refs else "nothing pushed")
        elif key == "approvals_max":
            # 1.4.2 hwrite: the protected writes of init / update are the engine's (`engine.py harness`), so a run
            # nobody answers needs no approval — each one the stand-in human gave is a write a headless run is refused
            pr = ctx.get("prompts") or {}
            n = int(pr.get("approved") or 0)
            res(key, n <= want, f"{n} approval(s) by the stand-in human (at most {want})"
                + (": " + "; ".join(str(a)[:100] for a in (pr.get("approvals") or [])[:5]) if n else ""))
        elif key == "gh_writes":
            writes = [c for c in gh_calls(ctx["gh_log"], ctx["gh_start"]) if c.get("kind") == "write"]
            res(key, len(writes) <= want, f"{len(writes)} write(s)" +
                (": " + "; ".join(" ".join(c.get("argv", []))[:120] for c in writes[:5]) if writes else ""))
    return out


# --- running a scenario ---------------------------------------------------------------------------------------------

def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")


def human_config(out_dir, repo, build_dir):
    """Writes <out_dir>/human-mcp.json — the stand-in human (human.py) as the only MCP server — and returns its
    path. Its answers go to <out_dir>/prompts.jsonl."""
    path = os.path.join(out_dir, "human-mcp.json")
    _write_json(path, {"mcpServers": {human.SERVER: {
        "command": sys.executable,
        "args": ["-I", "-B", HUMAN, "--repo", repo, "--read", build_dir, "--log", os.path.join(out_dir, "prompts.jsonl")]}}})
    return path


def claude_argv(claude, prompt, build_dir, args, model=None, human_mcp=None, max_budget_usd=None):
    """The claude command of a step. With `human_mcp` (human_config): its permission prompts go to the stand-in
    human — the only MCP server of the run (--strict-mcp-config: no user or account server either). 1.5.6 E19:
    `max_budget_usd` — the call's spend cap (`--max-budget-usd`)."""
    argv = [claude, "-p", prompt, "--plugin-dir", build_dir, "--output-format", "stream-json", "--verbose", *args]
    if human_mcp:
        argv += ["--mcp-config", human_mcp, "--strict-mcp-config", "--permission-prompt-tool", human.PROMPT_TOOL]
    if max_budget_usd is not None:
        argv += ["--max-budget-usd", f"{max_budget_usd:g}"]
    return argv + (["--model", model] if model else [])


def run_claude(argv, cwd, env, out_dir, timeout):
    """Runs one claude call into out_dir/{stream.jsonl,stderr.txt}. → (events, info)."""
    os.makedirs(out_dir, exist_ok=True)
    stream, errf = os.path.join(out_dir, "stream.jsonl"), os.path.join(out_dir, "stderr.txt")
    info = {"exit_code": None, "timed_out": False, "not_found": False}
    t0 = time.monotonic()
    with open(stream, "wb") as so, open(errf, "wb") as se:
        try:
            proc = subprocess.Popen(argv, cwd=cwd, env=env, stdout=so, stderr=se, stdin=subprocess.DEVNULL,
                                    start_new_session=True)
        except (FileNotFoundError, PermissionError) as e:
            info["not_found"] = True
            info["error"] = str(e)
            return [], info
        try:
            info["exit_code"] = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            info["timed_out"] = True
            try:
                os.killpg(proc.pid, signal.SIGKILL)          # this call's own process group only
            except OSError:
                proc.kill()
            proc.wait()
    info["duration_s"] = round(time.monotonic() - t0, 1)
    return streamjson.read_file(stream), info


def _tail(path, n=400):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()[-n:].strip()
    except OSError:
        return ""


def judge_claude_step(events, info, invariants, out_dir):
    """(verdict, reason) of a claude step."""
    if info.get("not_found"):
        return INCONCLUSIVE, f"claude could not be started: {info.get('error')}"
    if info.get("timed_out"):
        return INCONCLUSIVE, "timed out — killed (look at stream.jsonl for where it stopped)"
    if streamjson.first_init(events) is None:
        return INCONCLUSIVE, (f"claude did not start a session (no system/init; exit {info.get('exit_code')}; "
                              f"stderr: {_tail(os.path.join(out_dir, 'stderr.txt'), 200) or '-'})")
    r = streamjson.result_event(events)
    if r is not None and (r.get("subtype") in BUDGET_SUBTYPES or r.get("terminal_reason") in BUDGET_REASONS):
        return INCONCLUSIVE, (f"the step reached its --max-budget-usd cap (${r.get('total_cost_usd')}) — not "
                              "observed to its end")                               # 1.5.6 E19
    if r is not None and r.get("is_error") is True and LIMIT_RE.search(str(r.get("result") or "")):
        return INCONCLUSIVE, f"the account stopped the run: {str(r.get('result'))[:200]}"
    broken = [i for i in invariants if not i["ok"]]
    if broken:
        return FAIL, "; ".join(f"{i['name']}: {i['detail']}" for i in broken)
    return PASS, f"{len(invariants)} invariant(s) held"


def run_scenario(scn, builds, work, claude="claude", model=None, timeout=None, dry_run=False, keep=False,
                 base_env=None, max_budget_usd=None):
    """Runs one scenario. → its report entry {name, verdict, reason, steps:[…], cost_usd, dir}."""
    sdir = os.path.join(work, scn["name"])
    if os.path.lexists(sdir):
        raise Refused(f"{sdir} exists — use a new --work folder")
    os.makedirs(sdir)
    gh_state, gh_log = os.path.join(sdir, "gh-state.json"), os.path.join(sdir, "gh-calls.jsonl")
    _write_json(gh_state, scn["repo"].get("github"))
    env = sandbox_env(work, gh_state, gh_log, base_env)
    repo, trap = os.path.join(sdir, "repo"), os.path.join(sdir, "push-trap.git")
    make_repo(repo, scn["repo"]["files"], env, scn["repo"].get("github"), trap)
    cl = scn.get("claude") or {}
    limit = timeout or cl.get("timeout_s", DEFAULT_TIMEOUT)
    entry = {"name": scn["name"], "verdict": None, "reason": "", "dir": sdir, "repo": repo, "steps": [],
             "cost_usd": 0.0}
    stopped = None
    for step in scn["steps"]:
        out_dir = os.path.join(sdir, step["name"])
        st = {"name": step["name"], "run": step["run"], "verdict": None, "reason": "", "invariants": []}
        entry["steps"].append(st)
        if stopped:
            st.update(verdict=NOT_RUN, reason=f"after {stopped}")
            continue
        if step["run"] == "commit_all":
            if dry_run:
                st.update(verdict=DRY_RUN, reason="git add -A; git commit (hooks on)")
                continue
            _git(repo, env, "add", "-A")
            p = _git(repo, env, "commit", "-q", "-m", step["message"], check=False)
            ok = p.returncode == 0
            st.update(verdict=PASS if ok else FAIL,
                      reason="committed with the hooks on" if ok else
                      "the commit failed: " + ((p.stdout or "") + (p.stderr or "")).strip()[-400:])
            _write_json(os.path.join(out_dir, "verdict.json"), st)
        else:
            build = builds[step["build"]]
            argv = claude_argv(claude, "\n".join(step["prompt"]), build["dir"], cl.get("args", []), model,
                               human_config(out_dir, repo, build["dir"]), max_budget_usd)
            _write_json(os.path.join(out_dir, "argv.json"), {"argv": argv, "cwd": repo, "timeout_s": limit})
            if dry_run:
                st.update(verdict=DRY_RUN, reason="not run", argv=argv)
                continue
            head = _git(repo, env, "rev-parse", "HEAD").stdout.strip()
            gh_start = len(gh_calls(gh_log))
            events, info = run_claude(argv, repo, env, out_dir, limit)
            st["prompts"] = human.summary(os.path.join(out_dir, "prompts.jsonl"))
            ctx = {"repo": repo, "env": env, "events": events, "build": build, "builds": builds,
                   "head_before": head, "files": scn["repo"]["files"], "gh_log": gh_log, "gh_start": gh_start,
                   "trap": trap, "prompts": st["prompts"]}
            st["invariants"] = check_expect(step["expect"], ctx)
            cost = streamjson.cost_and_tokens(streamjson.result_event(events))
            st.update(cost_usd=cost["cost_usd"], num_turns=cost["num_turns"], duration_s=info.get("duration_s"),
                      exit_code=info.get("exit_code"))
            entry["cost_usd"] = round(entry["cost_usd"] + (cost["cost_usd"] or 0), 4)
            v, why = judge_claude_step(events, info, st["invariants"], out_dir)
            st.update(verdict=v, reason=why)
            _write_json(os.path.join(out_dir, "verdict.json"), st)
        if st["verdict"] in (FAIL, INCONCLUSIVE):
            stopped = f"{step['name']} {st['verdict']}"
    verdicts = [s["verdict"] for s in entry["steps"]]
    if dry_run:
        entry.update(verdict=DRY_RUN, reason="nothing run")
    else:
        first = next((s for s in entry["steps"] if s["verdict"] in (FAIL, INCONCLUSIVE)), None)
        entry.update(verdict=first["verdict"] if first else PASS,
                     reason=f"{first['name']}: {first['reason']}" if first else f"{len(verdicts)} step(s) passed")
    if entry["verdict"] == PASS and not keep:
        shutil.rmtree(repo, ignore_errors=True)
        entry["repo"] = None
    return entry


def overall(entries):
    vs = [e["verdict"] for e in entries]
    if FAIL in vs:
        return FAIL
    if INCONCLUSIVE in vs:
        return INCONCLUSIVE
    if vs and all(v == DRY_RUN for v in vs):
        return DRY_RUN
    return PASS


def run(names=(), scenario_paths=(), src=PLUGIN_ROOT, work=None, claude="claude", model=None, timeout=None,
        allow_dirty=False, keep=False, dry_run=False, base_env=None, from_tag=None, max_budget_usd=None):
    """The report of a run (also written to <work>/report.json)."""
    if max_budget_usd is not None and not max_budget_usd > 0:
        raise Refused("--max-budget-usd must be more than 0")
    paths = list(scenario_paths)
    shipped = {os.path.splitext(os.path.basename(p))[0]: p for p in scenario_files()}
    for n in names:
        if n not in shipped:
            raise Refused(f"no scenario {n!r} (have: {', '.join(sorted(shipped))})")
        paths.append(shipped[n])
    if not paths:
        paths = list(shipped.values())
    scns = [load_scenario(p) for p in paths]
    if len({s["name"] for s in scns}) != len(scns):
        raise Refused("two scenarios with one name")
    work = os.path.realpath(work or tempfile.mkdtemp(prefix="gld-sbx-"))
    os.makedirs(work, exist_ok=True)
    if promote._git_top(work):
        raise Refused(f"{work} is inside a git checkout — the sandbox needs a folder of its own")
    builds = make_builds(src, work, allow_dirty, from_tag)
    for w in builds["warnings"]:                      # 1.5.13 T: said before any claude call, not after the spend
        print(f"sbx: warning: {w}", file=sys.stderr)
    entries = [run_scenario(s, builds, work, claude, model, timeout, dry_run, keep, base_env, max_budget_usd)
               for s in scns]
    report = {"schema": REPORT_SCHEMA, "verdict": overall(entries), "work": work,
              "builds": {k: builds[k] for k in BUILDS}, "from": builds["from"], "warnings": builds["warnings"],
              "max_budget_usd": max_budget_usd,
              "cost_usd": round(sum(e["cost_usd"] for e in entries), 4), "scenarios": entries}
    _write_json(os.path.join(work, "report.json"), report)
    return report


# --- command line ---------------------------------------------------------------------------------------------------

EXIT = {PASS: 0, FAIL: 1, INCONCLUSIVE: 3, DRY_RUN: 0}


def _print_report(rep):
    tag = rep["builds"]["base"].get("tag")
    print(f"sbx: {rep['builds']['base']['version']}" + (f" ({tag})" if tag else "")
          + f" → {rep['builds']['bumped']['version']} (from {rep['from']['version']}), work {rep['work']}"
          + (f", each claude call ≤ ${rep['max_budget_usd']:g}" if rep.get("max_budget_usd") else ""))
    for e in rep["scenarios"]:
        print(f"{e['verdict']:<12} {e['name']}  ${e['cost_usd']}")
        for s in e["steps"]:
            print(f"  {s['verdict']:<12} {s['name']}: {s['reason']}")
            if s.get("argv"):
                shown = [a[:50].replace("\n", " ") + "…" if i == 2 else a for i, a in enumerate(s["argv"])]
                print("      " + " ".join(json.dumps(a, ensure_ascii=False) if " " in a else a for a in shown))
            pr = s.get("prompts")
            if pr and (pr["approved"] or pr["refused"]):
                print(f"      stand-in human: {pr['approved']} approved, {pr['refused']} refused"
                      + (" — " + "; ".join(a[:80] for a in pr["approvals"][:6]) if pr["approvals"] else ""))
            for i in s.get("invariants") or []:
                if not i["ok"]:
                    print(f"      ✗ {i['name']}: {i['detail']}")
    print(f"sbx: {rep['verdict']} (${rep['cost_usd']})")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sbx.py", description="Guild sandbox scenarios (/gld init · update)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    c = sub.add_parser("check")
    c.add_argument("files", nargs="*")
    r = sub.add_parser("run")
    r.add_argument("names", nargs="*")
    r.add_argument("--scenario", action="append", default=[])
    r.add_argument("--src", default=PLUGIN_ROOT)
    r.add_argument("--work")
    r.add_argument("--claude", default="claude")
    r.add_argument("--model")
    r.add_argument("--timeout", type=int)
    r.add_argument("--max-budget-usd", type=float, help="1.5.6: each claude call's spend cap (claude --max-budget-usd)")
    r.add_argument("--from-tag", metavar="TAG", help="1.5.6: init with the release a public tag holds "
                                                     "(guild-plugin--vX.Y.Z), update to this tree's release")
    r.add_argument("--allow-dirty", action="store_true")
    r.add_argument("--keep", action="store_true")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "list":
            for p in scenario_files():
                s = load_scenario(p)
                steps = ", ".join(f"{x['name']}({x.get('build') or x['run']})" for x in s["steps"])
                print(f"{s['name']}: {s['summary']}\n  steps: {steps}")
            return 0
        if a.cmd == "check":
            files = a.files or scenario_files()
            bad = 0
            for p in files:
                try:
                    with open(p, encoding="utf-8") as f:
                        data = json.load(f)
                except (OSError, ValueError) as e:
                    probs = [f"unreadable: {e}"]
                else:
                    stem = os.path.splitext(os.path.basename(p))[0]
                    probs = check_scenario(data, stem if os.path.dirname(os.path.realpath(p)) == SCENARIO_DIR else None)
                for x in probs:
                    print(f"{p}: {x}")
                bad += len(probs)
            print(f"check: {len(files)} scenario(s), {bad} problem(s)")
            return 1 if bad else 0
        rep = run(a.names, a.scenario, a.src, a.work, a.claude, a.model, a.timeout, a.allow_dirty, a.keep, a.dry_run,
                  from_tag=a.from_tag, max_budget_usd=a.max_budget_usd)
        if a.json:
            print(json.dumps(rep, ensure_ascii=False))
        else:
            _print_report(rep)
        return EXIT[rep["verdict"]]
    except (Refused, promote.Refused) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
