"""1.5.0 item 2: `engine.py maintenance scan|file` — the flow's maintenance collector (design/guild/24-redesign/v150/
2-maintenance-slot-design.md §5). The decisions are maintenance's (pure); this module reads and writes.

    engine.py maintenance scan --repo O/N [--checkout DIR] [--only KIND …] [--max-create N] [--json]
    engine.py maintenance file --repo O/N [--checkout DIR] [--only KIND …] [--max-create N] [--once] [--json]

  scan  (read only, no switch) the sources of §1 — GitHub's Dependabot alerts (403 / 404: `unavailable`, the audit
        stands in; 1.5.0 12-12: that, or no .github/dependabot.yml on the default branch, gives one `hint:` line — how
        a person turns Dependabot on, defaults.MAINT_DEPENDABOT_DOCS; the engine never turns it on), the open pull requests (the Dependabot ones: head dependabot/…; the rest only for which
        maintenance Issue an open pull request closes), the open guild:maintenance Issues; with --checkout and the
        default branch's `commands.audit` / `commands.outdated`, those commands on a fresh worktree of the default line
        (basecheck.collect: srt, the repository's network — registry_hosts) — then maintenance.classify / plan against
        the sandbox's hosts. 1.5.0 M3-D1: an item without an installed version (an alert, npm 7+'s audit) takes it from
        the lockfile of its manifest's folder on the checkout's default line (maintenance.with_installed; no
        --checkout: unknown — a person's row, a warning). GitHub reads at most defaults.MAINT_GH_READS. Writes only
        <engine home>/records/<o>/<r>/maintenance/last-scan.json.
        1.5.0 M2m-D2: --only KIND (security / deps / human, repeatable) and --max-create N narrow the plan
        (maintenance.select) — `plan` what this call does, `left` the rest with why; a later call plans again.
  file  (features.maintenance on the default branch — off: refused) scan, then the plan: create the security Issues
        (up to MAINT_SECURITY_OPEN open), the rolling dependency bundle and the person's list (guild:maintenance,
        the first body line maintenance.marker — an Issue that has it already is found, never made twice), rewrite a
        body that changed (github.update_marked_issue; an Issue whose work started — an engine state here or an open
        pull request that closes it — is held), one `[비었음]` comment on a list that became empty (closing is a person's). Nothing is written on
        Dependabot's pull requests (MT-8). The made Issues are kept in maintenance/issues.json (the flow's share
        counts its recent starts with it).
        1.5.0 M2m-D1: --once — a person's one run while the switch is off (design MT-9: the measured run before a
        repository turns it on). The report's `switch` says {on, once, why}; each such run adds a line to
        maintenance/once.jsonl. The flow never passes it: its collector runs only with the switch on.

Exit 0, 2 bad arguments, 4 refused. Layer: apps (L4) — maintenance (pure), github (reads and the Issue writes),
basecheck (the collector's commands, run as a base check runs one).
"""

import argparse
import json
import os

from . import (basecheck, codes, defaults, features as featuresmod, fsafe, github as githubmod, gitops, maintenance,
               outbound, paths as pathsmod, repoconfig, store)

SWITCH = "maintenance"
EXIT_OK, EXIT_REFUSED = 0, 4
LAST_SCAN, ISSUES = maintenance.LAST_SCAN_FILE, maintenance.LEDGER_FILE
ONCE_LOG = "once.jsonl"                 # records/<o>/<r>/maintenance/ — each `file --once` run with the switch off
LEDGER_MAX = 200
EMPTY_MARKER = "<!-- guild:maintenance empty -->"
DEFAULT_REFS = ("origin/HEAD", "origin/main", "origin/master")


class MaintError(ValueError):
    """The command cannot run — `refused: …`, exit 4."""


class ReadLimit(Exception):
    """More GitHub reads than one scan may make (MAINT_GH_READS)."""


class Reads:
    """A github.Gh that counts its reads and refuses the one over `limit` (as flow.Reads)."""

    def __init__(self, gh, limit=defaults.MAINT_GH_READS):
        self.gh, self.limit, self.count = gh, limit, 0
        self.repo = gh.repo

    def _one(self):
        if self.count >= self.limit:
            raise ReadLimit(f"more than {self.limit} GitHub reads in one maintenance scan")
        self.count += 1

    def path(self, *parts):
        return self.gh.path(*parts)

    def api(self, method, path, fields=None, paginate=False):
        if str(method).upper() != "GET":
            raise ValueError("the maintenance scan reads only")
        self._one()
        return self.gh.api(method, path, paginate=paginate) if paginate else self.gh.api(method, path)

    def call(self, *args, **kw):
        self._one()
        return self.gh.call(*args, **kw)


# --- the reads ------------------------------------------------------------------------------------------------------

def settings(r):
    """The default branch's settings (a dict, {} when there is none) — refused when they do not read."""
    try:
        text = githubmod.default_branch_file(r, repoconfig.CONFIG_PATH)
        raw = json.loads(text) if text is not None else {}
    except (githubmod.GhError, ValueError) as e:
        raise MaintError(f"the default branch's settings were not read: {e}") from None
    if not isinstance(raw, dict):
        raise MaintError("the default branch's settings are not a JSON object")
    return raw


def hosts(raw):
    """The sandbox's network of these settings: registry_hosts + sandbox_exceptions.allow_hosts."""
    exc = raw.get("sandbox_exceptions") if isinstance(raw.get("sandbox_exceptions"), dict) else {}
    return sorted({str(h) for h in list(raw.get("registry_hosts") or ()) + list(exc.get("allow_hosts") or ())})


def alerts(r):
    """(rows, status ok | unavailable) — the open Dependabot alerts; 403 / 404 (no permission, alerts off) is
    `unavailable`, any other failure propagates."""
    try:
        rows = r.api("GET", r.path("dependabot/alerts?state=open&per_page=100"))
    except githubmod.GhError as e:
        text = f"{e} {getattr(e, 'stderr', '') or ''}"
        if "403" in text or "404" in text:
            return [], "unavailable"
        raise
    if not isinstance(rows, list):
        raise githubmod.GhError("dependabot alerts: not a list")
    return rows, "ok"


def dependabot_config(r):
    """1.5.0 (user decision 12-12): present / absent / unknown — the default branch has .github/dependabot.yml (or
    .yaml; one read each, the second only when the first is not there). A GitHub failure of this read is `unknown`,
    never a refusal: the scan stands without it."""
    try:
        for name in defaults.MAINT_DEPENDABOT_CONFIGS:
            if githubmod.default_branch_file(r, name) is not None:
                return "present"
    except githubmod.GhError:
        return "unknown"
    return "absent"


def open_prs(r):
    """The open pull requests [{number, title, headRefName, body, closingIssuesReferences}] (one `gh pr list`)."""
    raw = r.call("pr", "list", "--repo", r.repo, "--state", "open", "--limit", str(githubmod.OPEN_PR_LIST_MAX),
                 "--json", "number,title,headRefName,body,closingIssuesReferences")
    try:
        rows = json.loads(raw)
    except ValueError as e:
        raise githubmod.GhError(f"pr list: unparsable output ({e})") from None
    if not isinstance(rows, list) or not all(isinstance(x, dict) for x in rows):
        raise githubmod.GhError("pr list: not a list")
    return rows


def closed_by(rows, repo):
    """The Issue numbers an open pull request closes (github's closing rules)."""
    out = set()
    for p in rows:
        out |= {x["number"] for x in p.get("closingIssuesReferences") or ()
                if isinstance(x, dict) and isinstance(x.get("number"), int)
                and githubmod._reference_closes(x, repo, x["number"])}
        out |= githubmod._closed_by_body(p.get("body"), repo)
    return out


def started_here(home, repo, n):
    """True when this machine has an engine state of Issue n."""
    return os.path.isfile(pathsmod.EnginePaths(home, repo, n).state)


def default_sha(checkout, environ):
    """The default line's commit of the checkout (origin/HEAD, origin/main, origin/master)."""
    for ref in DEFAULT_REFS:
        try:
            out = gitops.read_only(checkout, ["rev-parse", "--verify", "--quiet", "--end-of-options",
                                              ref + "^{commit}"], base_env=environ)
        except gitops.GitError:
            continue
        sha = out.decode("ascii", "replace").strip()
        if sha:
            return sha
    raise MaintError(f"{checkout}: no default line ({' / '.join(DEFAULT_REFS)})")


def json_in(text):
    """The first JSON object or array of a command's output (its log may have other lines before it), or None."""
    dec = json.JSONDecoder()
    for i, ch in enumerate(text or ""):
        if ch in "{[":
            try:
                return dec.raw_decode(text, i)[0]
            except ValueError:
                continue
    return None


def read_locks(checkout, wants, environ):
    """({(folder, ecosystem): {package: [versions]}}, status) — the lockfiles of maintenance.lock_wants on the
    checkout's default line (the first of maintenance.LOCKFILES a folder has, a regular file). Status `ok` (one read
    at least), `none` (no such lockfile), `no-default-line`, `unreadable`."""
    try:
        sha = default_sha(checkout, environ)
    except MaintError:
        return {}, "no-default-line"
    try:
        ctx = gitops.read_context(os.path.realpath(checkout), sha, environ)     # 1.5.1 MS-D1: a linked worktree too
    except gitops.GitError:
        return {}, "unreadable"
    locks, bad = {}, False
    for folder, ecosystem in wants:
        for name in maintenance.LOCKFILES[ecosystem]:
            path = f"{folder}/{name}" if folder else name
            try:
                got = gitops.blob(ctx, sha, path)
            except (gitops.GitError, gitops.UnsafePath):
                bad = True
                break
            if got is None or got[2] is None or not gitops.is_regular_mode(got[0]):
                continue
            locks[(folder, ecosystem)] = maintenance.lock_versions(name, got[2].decode("utf-8", "replace"))
            break
    return locks, ("ok" if locks else "unreadable" if bad else "none")


def run_commands(repo, checkout, raw, environ, *, home, plugin_root, srt, user_tmp):
    """{name: {status, items}} of the settings' collector commands (MAINT_COMMANDS that have a `cmd`), run with
    basecheck.collect on the default line; {} without --checkout or such a command."""
    names = [n for n in defaults.MAINT_COMMANDS if ((raw.get("commands") or {}).get(n) or {}).get("cmd")]
    if not names or not checkout:
        return {}
    sha = default_sha(checkout, environ)
    text = basecheck.committed_config(checkout, sha, environ)
    if text is None:
        return {n: {"status": "no-settings", "items": []} for n in names}
    req = basecheck.BaseCheckRequest(repo=repo, checkout=checkout, sha=sha, config_text=text, engine_home=home,
                                     plugin_root=plugin_root, environ=environ, srt=srt, user_tmp=user_tmp, force=True,
                                     out=None)
    got, problem = basecheck.collect(req, names)
    out = {}
    for n in names:
        res = got.get(n)
        obj = json_in(res["output"]) if res else None
        if res is None:
            out[n] = {"status": problem or "not-run", "items": []}
        elif obj is None:
            out[n] = {"status": "timed-out" if res["timed_out"] else "unparsed", "items": []}
        else:
            parse = maintenance.from_audit if n == "audit" else maintenance.from_outdated
            out[n] = {"status": "ok", "items": parse(obj)}
    return out


def scan(gh, home, repo, environ, *, checkout=None, plugin_root=None, srt=None, user_tmp=None, raw=None, only=None,
         max_create=None):
    """`maintenance scan` → the report {repo, at, sources, hosts, counts, rows, plan, left, security_open, waiting,
    existing, dependabot_prs, dependabot, reads, warnings} (written to last-scan.json). 1.5.0 (12-12): `dependabot` =
    maintenance.dependabot — whether the default branch configures Dependabot and its alerts read; `hint` → the text's
    `hint:` line and the maintenance pull request's line (prbody, from this file). `plan` is what this call does
    (`only` / `max_create`, maintenance.select), `left` the rest; `sources.lockfiles` when an item needed one."""
    r = Reads(gh)
    warnings = []
    raw = settings(r) if raw is None else raw
    net = hosts(raw)
    sources = {}
    al, sources["alerts"] = alerts(r)
    prs = open_prs(r)
    dep_prs = [p for p in prs if str(p.get("headRefName") or "").startswith("dependabot/")]
    sources["prs"] = "ok"
    items = maintenance.from_alerts(al) + maintenance.from_prs(dep_prs)
    for name, got in run_commands(repo, checkout, raw, environ, home=home, plugin_root=plugin_root, srt=srt,
                                  user_tmp=user_tmp).items():
        sources[name] = got["status"]
        items += got["items"]
        if got["status"] != "ok":
            warnings.append(f"commands.{name}: {got['status']}")
    if sources["alerts"] == "unavailable" and "audit" not in sources:
        warnings.append("Dependabot alerts are not readable here and there is no commands.audit — no security source")
    wants = maintenance.lock_wants(items)
    if wants:
        locks, sources["lockfiles"] = read_locks(checkout, wants, environ) if checkout else ({}, "no-checkout")
        items = maintenance.with_installed(items, locks)
    bot = maintenance.dependabot(dependabot_config(r), sources["alerts"])
    rows = maintenance.classify(items, net)
    unknown = sorted(f"{x['ecosystem']}:{x['package']}" for x in rows if maintenance.unknown_current(x))
    if unknown:
        warnings.append(f"no installed version of {', '.join(unknown)} (lockfiles: {sources.get('lockfiles', '—')}) — "
                        "a person's row, never the bundle" + ("; --checkout reads the default line's lockfile"
                                                              if not checkout else ""))
    taken = closed_by(prs, repo)
    existing = [{"number": x["number"], "body": x.get("body") or "",
                 "started": x["number"] in taken or started_here(home, repo, x["number"])}
                for x in githubmod.open_labelled(r, maintenance.MAINT_LABEL)]
    ops, extra = maintenance.plan(rows, existing)
    ops, left = maintenance.select(ops, only, max_create)
    rep = {"format": 1, "repo": repo, "at": store.now_ts(), "sources": sources, "hosts": net,
           "counts": maintenance.counts(rows), "rows": rows,
           "plan": [{k: o[k] for k in ("op", "kind", "key", "number")} for o in ops], "left": left,
           "security_open": extra["security_open"], "waiting": extra["waiting"],
           "existing": [{k: e[k] for k in ("number", "started")} | {"kind": maintenance.read_marker(e["body"])[0]}
                        for e in existing],
           "dependabot_prs": sorted(p["number"] for p in dep_prs if isinstance(p.get("number"), int)),
           "dependabot": bot, "reads": r.count, "warnings": warnings}
    write(home, repo, LAST_SCAN, rep)
    return rep, ops, existing


# --- the records ----------------------------------------------------------------------------------------------------

def _file(home, repo, name):
    return os.path.join(pathsmod.maintenance_dir(home, repo), name)


def write(home, repo, name, obj):
    folder = pathsmod.maintenance_dir(home, repo)
    fsafe.make_dirs(folder, root=home)
    fsafe.write_text(os.path.join(folder, name), json.dumps(obj, ensure_ascii=False, indent=1) + "\n", root=home,
                     mode=0o600)


def ledger(home, repo):
    """{Issue number: codes.MaintKind value} of the maintenance Issues seen here (issues.json; unreadable: {})."""
    try:
        obj = json.loads(fsafe.read_bytes(_file(home, repo, ISSUES), root=home, max_bytes=1024 * 1024).decode("utf-8"))
    except (OSError, ValueError, fsafe.UnsafePath):
        return {}
    return maintenance.parse_ledger(obj)


def remember(home, repo, seen):
    """Add {number: kind} to issues.json (the newest LEDGER_MAX numbers kept)."""
    got = ledger(home, repo)
    got.update({n: k for n, k in seen.items() if k in codes.MaintKind.values()})
    keep = dict(sorted(got.items())[-LEDGER_MAX:])
    write(home, repo, ISSUES, {"format": 1, "issues": {str(n): k for n, k in keep.items()}})


# --- file -----------------------------------------------------------------------------------------------------------

def file(gh, home, repo, environ, *, checkout=None, plugin_root=None, srt=None, user_tmp=None, only=None,
         max_create=None, once=False):
    """`maintenance file` → the scan report with `switch` {on, once, why} and `done`: [{op, kind, key, number,
    status}] (status created · found · updated · unchanged · held · commented · failed: <why>). Switch off: refused,
    unless `once` (a person's explicit one run — logged to once.jsonl); unreadable settings are refused either way."""
    raw = settings(Reads(gh, 1))
    on = featuresmod.enabled(raw, SWITCH)
    why = None if on else featuresmod.off_reason(raw, SWITCH)
    if not on and not once:
        raise MaintError(f"{why} — `maintenance file --once` runs it one time on a person's call")
    rep, ops, existing = scan(gh, home, repo, environ, checkout=checkout, plugin_root=plugin_root, srt=srt,
                              user_tmp=user_tmp, raw=raw, only=only, max_create=max_create)
    rep["switch"] = {"on": on, "once": not on, "why": why}
    bodies = {e["number"]: e["body"] for e in existing}
    known, done, seen = None, [], {}
    for e in existing:
        kind = maintenance.read_marker(e["body"])[0]
        if kind is not None:
            seen[e["number"]] = kind
    for o in ops:
        row = {k: o[k] for k in ("op", "kind", "key", "number")}
        try:
            if o["op"] == "create":
                if known is None:
                    known = githubmod.label_names(gh)
                d = o["draft"]
                for name in d["labels"]:
                    githubmod.ensure_label(gh, name, known)
                got = githubmod.create_marked_issue(gh, d["title"], d["body"], d["labels"],
                                                    maintenance.marker(d["kind"], d["key"]), tail=d["tail"])
                row.update(number=got["number"], status="created" if got["created"] else "found")
                seen[got["number"]] = d["kind"]
            elif o["op"] == "update":
                d = o["draft"]
                mark = maintenance.marker(d["kind"], d["key"])
                wrote = githubmod.update_marked_issue(gh, o["number"], d["body"], mark, tail=d["tail"],
                                                      current=bodies.get(o["number"]) or "")
                row["status"] = "updated" if wrote else "unchanged"
            elif o["op"] == "empty":
                githubmod.comment_once(gh, o["number"], maintenance.empty_comment(), EMPTY_MARKER)
                row["status"] = "commented"
            else:
                row["status"] = "held"
        except (githubmod.GhError, outbound.SecretDetected, outbound.ScanError, ValueError) as e:
            row["status"] = f"failed: {str(e)[:200]}"
        done.append(row)
    remember(home, repo, seen)
    rep["done"] = done
    write(home, repo, LAST_SCAN, rep)
    if not on:
        log_once(home, repo, {"at": rep["at"], "repo": repo, "why": why, "only": list(only or ()) or None,
                              "max_create": max_create, "done": done, "left": rep["left"]})
    return rep


def log_once(home, repo, line):
    """One line of once.jsonl (append only; the folder made under the engine home)."""
    folder = pathsmod.maintenance_dir(home, repo)
    fsafe.make_dirs(folder, root=home)
    fsafe.append_line(os.path.join(folder, ONCE_LOG), json.dumps(line, ensure_ascii=False, sort_keys=True), root=home)


# --- output and the command -----------------------------------------------------------------------------------------

def text(rep):
    c = rep["counts"]
    sw = rep.get("switch") or {}
    lines = [f"maintenance {rep['repo']}: " + ", ".join(f"{k} {n}" for k, n in c.items())]
    if sw.get("once"):
        lines.append(f"switch: off — one run on a person's call (--once): {sw['why']}")
    lines += [
             "sources: " + ", ".join(f"{k} {v}" for k, v in rep["sources"].items()),
             "hosts: " + (", ".join(rep["hosts"]) or "—")]
    for r in rep["rows"]:
        lines.append(f"  {r['row']}: {r['ecosystem']} {r['package']} {r['current'] or '?'} -> {r['target'] or '?'}"
                     + (f" ({r['severity']})" if r["severity"] else "") + f" [{', '.join(r['sources'])}]")
    for p in rep.get("done") or rep["plan"]:
        lines.append(f"  {p['op']} {p['kind']} {p['key']}" + (f" #{p['number']}" if p["number"] else "")
                     + (f" — {p['status']}" if p.get("status") else ""))
    for p in rep.get("left") or ():
        lines.append(f"  not this call: {p['op']} {p['kind']} {p['key']}" + (f" #{p['number']}" if p["number"] else "")
                     + f" ({p['why']})")
    if rep["waiting"]:
        lines.append(f"  {rep['waiting']} dependency rows wait for the next bundle")
    lines += [f"warning: {w}" for w in rep["warnings"]]
    if maintenance.scan_hint(rep):
        lines.append(f"hint: {maintenance.DEPENDABOT_HINT}")
    lines.append(f"github reads: {rep['reads']} of {defaults.MAINT_GH_READS}")
    return "\n".join(lines) + "\n"


def add_parsers(sub, repo_type, parser_class):
    """engine.py maintenance … (cli registers; the parsing stays here)."""
    m = sub.add_parser("maintenance", help="1.5.0 item 2: the flow's maintenance slot — security alerts and dependency "
                                           "updates as Issues (exit 0, 2 bad arguments, 4 refused)")\
        .add_subparsers(dest="action", required=True, parser_class=parser_class)
    for name, what in (("scan", "read the sources and say what `file` would do (read only, no switch)"),
                       ("file", "features.maintenance: make / update the maintenance Issues the scan plans")):
        x = m.add_parser(name, allow_abbrev=False, help=what)
        x.add_argument("--repo", required=True, type=repo_type, help="owner/name")
        x.add_argument("--checkout", metavar="DIR", help="a local clone: commands.audit / commands.outdated run on a "
                                                         "worktree of its default line")
        x.add_argument("--only", action="append", choices=codes.MaintKind.values(), metavar="KIND",
                       help="only the Issues of this kind (security, deps, human; repeatable) — the rest are left")
        x.add_argument("--max-create", type=_count, metavar="N", help="make at most N new Issues (the plan's order)")
        if name == "file":
            x.add_argument("--once", action="store_true",
                           help="one run on a person's call while features.maintenance is off (logged; the flow "
                                "never passes it)")
        x.add_argument("--json", action="store_true", help="JSON instead of text")
    return m


def _count(text):
    try:
        n = int(text)
    except ValueError:
        n = -1
    if n < 0:
        raise argparse.ArgumentTypeError(f"not a count: {text!r}")
    return n


def run_cli(args, environ, out, *, make_gh, plugin_root=None, srt=None, user_tmp=None):
    """engine.py maintenance …: exit 0, or 4 refused (`refused: …`). `make_gh()`: the gh of the repository (its
    writes go through the plugin's secret scanner)."""
    home = pathsmod.engine_home(environ)
    checkout = os.path.realpath(args.checkout) if args.checkout else None
    try:
        gh = make_gh()
        pick = {"only": sorted(set(getattr(args, "only", None) or ())) or None,
                "max_create": getattr(args, "max_create", None)}
        if args.action == "scan":
            rep = scan(gh, home, args.repo, environ, checkout=checkout, plugin_root=plugin_root, srt=srt,
                       user_tmp=user_tmp, **pick)[0]
        else:
            rep = file(gh, home, args.repo, environ, checkout=checkout, plugin_root=plugin_root, srt=srt,
                       user_tmp=user_tmp, once=bool(getattr(args, "once", False)), **pick)
    except (MaintError, ReadLimit, githubmod.GhError, gitops.GitError, fsafe.UnsafePath, OSError) as e:
        out.write(f"refused: {e}\n")
        return EXIT_REFUSED
    out.write(json.dumps(rep, ensure_ascii=False, indent=1) + "\n" if args.json else text(rep))
    return EXIT_OK
