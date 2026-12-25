"""1.5.0 item 2 — the flow's maintenance slot, pure functions (design/guild/24-redesign/v150/2-maintenance-slot-design.md
§1, §1.2, §3). No GitHub, no file, no clock: `engine.py maintenance` (maintscan) brings the sources and the hosts the
sandbox reaches, this module decides — the same sources give the same rows, the same plan and the same bodies (no LLM,
cost 0; a scan of an unchanged repository changes nothing).

Sources (each optional — the reader says which one it could not read):
  alerts    GitHub's Dependabot alerts (repos/O/R/dependabot/alerts?state=open) — from_alerts
  audit     the output of `commands.audit` — npm / pnpm `audit --json` (the `advisories` or the `vulnerabilities` form)
  prs       the open Dependabot pull requests [{number, title, headRefName, body}] — a head `dependabot/<eco>/…`; the
            title `Bump X from A to B`, a grouped one's body lines ``Updates `X` from A to B`` (from_prs)
  outdated  the output of `commands.outdated` — pnpm / npm `outdated --json`, dart / flutter `pub outdated --json`

Rows (classify, codes.MaintRow) — one package (ecosystem, name) gives:
  security  an alert of defaults.MAINT_SEVERITIES with a fixed version, the ecosystem reachable — an Issue of its own
  no-fix    such an alert without a fixed version                    ┐
  outside   the ecosystem's registry is not in registry_hosts /      │ the person's list (kind human, no
            sandbox_exceptions.allow_hosts (the role cannot fetch it) │ guild:ready — a person adds it)
            — cocoapods always (it asks DNS itself, M2b-D2)           │
  major     a major update (0.x: a minor one too)                    │
  unparsed  versions that do not read, or an update whose installed  ┘
            version is not known (1.5.0 M3-D1: never assumed minor)
  deps      a patch / minor update (a low / moderate alert's fixed version too) — the rolling bundle

The installed version (the bump's start): a pull request's `from`, an outdated output's `current`, an npm 6 / pnpm
audit's lowest finding; an alert and npm 7+'s audit name none — with_installed takes it from the lockfile of the
manifest's folder (the lowest installed version inside the alert's vulnerable range), else it stays unknown.

The plan (plan) against the open guild:maintenance Issues (their first body line, defaults.MAINT_MARKER): a security
Issue per package up to defaults.MAINT_SECURITY_OPEN open (the rest stay rows of the person's list), one bundle of at
most defaults.MAINT_BUNDLE_ROWS rows, one person's list. An Issue whose work started (an engine run, an open pull
request that closes it) is held: its body is not changed. A list that became empty gets one `[비었음]` comment —
closing stays a person's (§3). Dependabot's pull requests are named, never written to (MT-8): the bundle's pull
request supersedes them and Dependabot closes its own once the default branch has the version.
"""

import json
import re

from . import codes, defaults

R, K = codes.MaintRow, codes.MaintKind
MAINT_LABEL = defaults.LABEL_PREFIX + defaults.MAINT_LABEL_NAME
READY_LABEL = defaults.LABEL_PREFIX + defaults.READY_LABEL_NAME
TYPE_LABELS = {K.SECURITY.value: "type:bug", K.DEPS.value: "type:feature", K.HUMAN.value: "type:feature"}
"""MT-3: never type:chore (the flow and sprint plan leave it out); bug for an alert (a defect, the audit its repro),
feature for an update (acparse's hint for a dependency update)."""
BUNDLE_KEY, HUMAN_KEY = "bundle", "list"
SEVERITY_ORDER = ("low", "moderate", "medium", "high", "critical")
ROW_ORDER = R.values()
EMPTY_MARK = "[비었음]"
LEDGER_FILE = "issues.json"             # records/<o>/<r>/maintenance/ — the Issues `maintenance file` saw (the share)
LAST_SCAN_FILE = "last-scan.json"      # … and the collector's last scan report (1.5.0 12-12: the PR's Dependabot line)
SHARE_KINDS = (K.DEPS.value, K.HUMAN.value)
"""The kinds a new start of counts against the flow's dependency share (a person's list a person made ready too)."""

ECOSYSTEMS = {
    # the canonical name of a Dependabot alert's ecosystem / a pull request head's folder / an output's kind
    "npm": "npm", "npm_and_yarn": "npm", "pnpm": "npm", "yarn": "npm",
    "pub": "pub",
    "maven": "maven", "gradle": "maven",
    "rubygems": "rubygems", "bundler": "rubygems",
    "actions": "actions", "github_actions": "actions",
    "pip": "pip", "cargo": "cargo", "rust": "cargo", "composer": "composer", "nuget": "nuget",
    "go": "go", "gomod": "go", "go_modules": "go", "docker": "docker", "swift": "swift", "cocoapods": "cocoapods",
}
HOSTS = {
    # the registry a role session needs to fetch the ecosystem's packages (its sandbox network: registry_hosts +
    # sandbox_exceptions.allow_hosts) — one of them is enough
    "npm": ("registry.npmjs.org", "registry.yarnpkg.com"),
    "pub": ("pub.dev",),
    "maven": ("repo.maven.apache.org", "repo1.maven.org", "dl.google.com", "plugins.gradle.org"),
    "rubygems": ("rubygems.org", "index.rubygems.org"),
    "actions": ("github.com",),
    "pip": ("pypi.org", "files.pythonhosted.org"),
    "cargo": ("crates.io", "index.crates.io", "static.crates.io"),
    "composer": ("repo.packagist.org",),
    "nuget": ("api.nuget.org",),
    "go": ("proxy.golang.org",),
    "docker": ("registry-1.docker.io",),
    "cocoapods": (),        # 1.5.0 M2b-D2: CocoaPods asks DNS itself (UDP 53, word_app #2320 `sendto(2) … port 53`)
                            # — the sandbox's host list (cdn.cocoapods.org in it) does not reach it: always outside
    "swift": ("github.com",),
}
POD_ECOSYSTEMS = ("pub",)
"""1.5.0 M2b-D2: the ecosystems whose package updates may need an iOS `Podfile.lock` update (a Flutter plugin's native
pod) — CocoaPods does not run in the sandbox, so a bundle with such a row says the person's `pod install` up front."""
VERSION = re.compile(r"\A[v=^~>< ]*([0-9]+)(?:\.([0-9]+))?(?:\.([0-9]+))?")
PR_HEAD = re.compile(r"\Adependabot/([A-Za-z0-9_.-]+)/")
PR_TITLE = re.compile(r"\b[Bb]ump (\S+) from (\S+) to (\S+?)(?:\s+in\s+\S+)?\s*$")
PR_UPDATES = re.compile(r"^\s*Updates? `([^`]+)` from (\S+?) to (\S+?)[.,]?\s*$", re.M)
CELL_MAX = 80


def eco(name):
    """The canonical ecosystem of a source's name (lower case), or the name itself."""
    n = str(name or "").strip().lower()
    return ECOSYSTEMS.get(n, n or "unknown")


def version(text):
    """(major, minor, patch) of a version text — a missing part is 0; None when it does not start with a number."""
    m = VERSION.match(str(text or "").strip())
    return None if m is None else tuple(int(x or 0) for x in m.groups())


def bump(current, target):
    """`major` / `minor` / `patch` from current to target (0.x: a minor change is major — the caret's rule), None when
    one does not read or the target is not newer."""
    c, t = version(current), version(target)
    if c is None or t is None or t <= c:
        return None
    if t[0] != c[0] or (c[0] == 0 and t[1] != c[1]):
        return "major"
    return "minor" if t[1] != c[1] else "patch"


def reachable(ecosystem, hosts):
    """True when one of the ecosystem's registries is in `hosts` (an unknown ecosystem: False — the engine's session
    cannot be said to fetch it)."""
    have = {str(h).strip().lower() for h in hosts or ()}
    return any(h in have for h in HOSTS.get(ecosystem, ()))


def _item(ecosystem, package, current=None, target=None, source=None, severity=None, advisory=None, pr=None,
          vulnerable=None, manifest=None):
    """One source's word on one package. `vulnerable` (an alert's vulnerable_version_range) and `manifest` (its
    dependency.manifest_path) say which installed version a lockfile gives as the current one (with_installed)."""
    return {"ecosystem": eco(ecosystem), "package": str(package), "current": current, "target": target,
            "source": source, "severity": (str(severity).lower() if severity else None), "advisory": advisory,
            "pr": pr, "vulnerable": vulnerable, "manifest": manifest}


def _text(v):
    return v if isinstance(v, str) and v.strip() else None


# --- the sources ----------------------------------------------------------------------------------------------------

def from_alerts(rows):
    """Items of the open Dependabot alerts (a row that is not one is left out). An alert has no installed version
    (GitHub does not say it): its current comes from the lockfile it names (with_installed) or stays unknown."""
    out = []
    for r in rows if isinstance(rows, list) else ():
        if not isinstance(r, dict) or str(r.get("state") or "open") != "open":
            continue
        dep = r.get("dependency") or {}
        pkg = dep.get("package") or {}
        vul = r.get("security_vulnerability") or {}
        adv = r.get("security_advisory") or {}
        name = _text(pkg.get("name"))
        if name is None:
            continue
        fix = _text((vul.get("first_patched_version") or {}).get("identifier"))
        ghsa = _text(adv.get("ghsa_id"))
        out.append(_item(pkg.get("ecosystem"), name, target=fix, severity=vul.get("severity") or adv.get("severity"),
                         advisory=ghsa, source=ghsa or f"alert {r.get('number')}",
                         vulnerable=_text(vul.get("vulnerable_version_range")), manifest=_text(dep.get("manifest_path"))))
    return out


def from_audit(obj):
    """Items of an `audit --json` output: npm 6 / pnpm `advisories`, npm 7+ `vulnerabilities`. An advisory found at
    several versions has the lowest as its current — the update must reach every one of them (1.5.0 M3-D1: the
    highest made a major jump of an older copy look like a patch). npm 7+ names no version: its current comes from the
    lockfile (with_installed) or stays unknown."""
    out = []
    if not isinstance(obj, dict):
        return out
    for a in (obj.get("advisories") or {}).values() if isinstance(obj.get("advisories"), dict) else ():
        if not isinstance(a, dict) or _text(a.get("module_name")) is None:
            continue
        patched = str(a.get("patched_versions") or "")
        fix = patched.strip()[2:].strip() if patched.strip().startswith(">=") else None
        found = [f.get("version") for f in a.get("findings") or () if isinstance(f, dict) and _text(f.get("version"))]
        ghsa = _text(a.get("github_advisory_id"))
        out.append(_item("npm", a["module_name"], current=_min_version(found),
                         target=fix or None, severity=a.get("severity"), advisory=ghsa,
                         source=ghsa or f"audit {a.get('id')}"))
    for name, v in (obj.get("vulnerabilities") or {}).items() if isinstance(obj.get("vulnerabilities"), dict) else ():
        if not isinstance(v, dict):
            continue
        fa = v.get("fixAvailable")
        fix = fa.get("version") if isinstance(fa, dict) and fa.get("name") == name else None
        ghsa = next((x.get("url", "").rsplit("/", 1)[-1] for x in v.get("via") or ()
                     if isinstance(x, dict) and "GHSA-" in str(x.get("url"))), None)
        out.append(_item("npm", name, target=_text(fix), severity=v.get("severity"), advisory=ghsa,
                         source=ghsa or "audit", vulnerable=_text(v.get("range"))))
    return out


def from_prs(rows):
    """Items of the open Dependabot pull requests (heads dependabot/<eco>/…; any other pull request is left out). A
    pull request whose versions do not read gives one item without versions (an `unparsed` row)."""
    out = []
    for r in rows if isinstance(rows, list) else ():
        head = str((r or {}).get("headRefName") or "")
        m = PR_HEAD.match(head)
        if m is None or not isinstance(r.get("number"), int):
            continue
        n, src = r["number"], f"PR {r['number']}"
        t = PR_TITLE.search(str(r.get("title") or "").strip())
        got = [t.groups()] if t and not t.group(1).lower() == "the" else PR_UPDATES.findall(str(r.get("body") or ""))
        if not got:
            out.append(_item(m.group(1), head.split("/", 2)[-1], source=src, pr=n))
        for name, a, b in got:
            out.append(_item(m.group(1), name, current=a, target=b, source=src, pr=n))
    return out


def from_outdated(obj):
    """Items of an `outdated --json` output: npm / pnpm ({name: {current, wanted, latest}}), pub ({packages: […]},
    direct and dev only). The in-range version and, when it is newer still, the latest — each an item."""
    rows = []
    if isinstance(obj, dict) and isinstance(obj.get("packages"), list):
        for p in obj["packages"]:
            if not isinstance(p, dict) or p.get("kind") not in (None, "direct", "dev"):
                continue

            def v(key):
                return _text((p.get(key) or {}).get("version")) if isinstance(p.get(key), dict) else None
            rows.append(("pub", p.get("package"), v("current"), v("upgradable"), v("latest")))
    elif isinstance(obj, dict):
        for name, p in obj.items():
            if isinstance(p, dict):
                rows.append(("npm", name, _text(p.get("current")), _text(p.get("wanted")), _text(p.get("latest"))))
    out = []
    for ecosystem, name, cur, wanted, latest in rows:
        if _text(name) is None or cur is None:
            continue
        seen = cur
        for target in (wanted, latest):
            if target is not None and bump(seen, target):
                out.append(_item(ecosystem, name, current=cur, target=target, source="outdated"))
                seen = target
    return out


# --- the installed versions (1.5.0 M3-D1) ---------------------------------------------------------------------------

LOCKFILES = {"npm": ("pnpm-lock.yaml", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock"),
             "pub": ("pubspec.lock",)}
"""The lockfiles a folder may have per ecosystem, in the order they are tried — the installed versions of an item
without a current one (an alert, npm 7+'s audit). Another ecosystem's item keeps an unknown current."""
RANGE_PART = re.compile(r"\A\s*(>=|<=|>|<|=)?\s*([0-9][^\s,]*)\s*\Z")
LOCK_KEY = re.compile(r"\A  (['\"]?)(\S.*?)\1:\s*\Z")
PNPM5_KEY = re.compile(r"\A((?:@[^/@]+/)?[^/@]+)/([0-9][^_/]*)")     # lockfile 5: name/1.2.3_peer
PNPM_KEY = re.compile(r"\A(@?[^@]+)@([0-9][^(\s]*)")                  # 6 / 9: name@1.2.3(peer)
LOCK_FIELD = re.compile(r"\A    version:?\s+['\"]?([^'\"\s]+)")


def in_range(text, spec):
    """True / False — version `text` is inside an alert's vulnerable range (`< 7.1.1`, `>= 7.0.0, < 7.1.1`,
    `= 1.0.0`); None when the range or the version does not read."""
    v = version(text)
    parts = [p for p in str(spec or "").split(",") if p.strip()]
    if v is None or not parts:
        return None
    ok = True
    for p in parts:
        m = RANGE_PART.match(p)
        w = version(m.group(2)) if m else None
        if w is None:
            return None
        op = m.group(1) or "="
        ok = ok and {">=": v >= w, "<=": v <= w, ">": v > w, "<": v < w, "=": v == w}[op]
    return ok


def _split_at(spec):
    """(name, rest) of `name@rest` — a scoped name's leading @ is part of the name."""
    i = spec.find("@", 1)
    return (spec, None) if i < 0 else (spec[:i], spec[i + 1:])


def _pnpm(text):
    """pnpm-lock.yaml (lockfile 5: /name/1.2.3_peer, 6: /name@1.2.3(peer), 9: name@1.2.3) — packages / snapshots."""
    out, section = [], None
    for line in text.splitlines():
        if line and not line[0].isspace():
            section = line.split(":", 1)[0].strip()
            continue
        m = LOCK_KEY.match(line) if section in ("packages", "snapshots") else None
        if m is None:
            continue
        key = m.group(2).lstrip("/").split("(", 1)[0]
        got = PNPM5_KEY.match(key) or PNPM_KEY.match(key)
        if got:
            out.append(got.groups())
    return out


def _npm_lock(text):
    """package-lock.json / npm-shrinkwrap.json: lockfile 2 / 3 `packages` (node_modules/…), 1 `dependencies`."""
    try:
        obj = json.loads(text)
    except ValueError:
        return []
    out = []
    if isinstance(obj, dict) and isinstance(obj.get("packages"), dict):
        for path, p in obj["packages"].items():
            if "node_modules/" in path and isinstance(p, dict) and not p.get("link"):
                out.append((path.rsplit("node_modules/", 1)[1], p.get("version")))
        return out

    def walk(deps):
        for name, p in (deps or {}).items() if isinstance(deps, dict) else ():
            if isinstance(p, dict):
                out.append((name, p.get("version")))
                walk(p.get("dependencies"))
    walk(obj.get("dependencies") if isinstance(obj, dict) else None)
    return out


def _yarn(text):
    """yarn.lock (classic `version "1.2.3"`, berry `version: 1.2.3`) — each entry's names, then its version."""
    out, names = [], []
    for line in text.splitlines():
        if line and not line[0].isspace() and line.rstrip().endswith(":") and not line.startswith("#"):
            names = sorted({_split_at(s.strip().strip('"'))[0] for s in line.rstrip()[:-1].split(",") if s.strip()}
                           - {"__metadata"})
            continue
        m = re.match(r"\A  version:?\s+\"?([^\"\s]+)", line)
        if m and names:
            out += [(n, m.group(1)) for n in names]
            names = []
    return out


def _pub(text):
    """pubspec.lock — packages: <name>: version: "1.2.3"."""
    out, section, name = [], None, None
    for line in text.splitlines():
        if line and not line[0].isspace():
            section, name = line.split(":", 1)[0].strip(), None
            continue
        if section != "packages":
            continue
        m = LOCK_KEY.match(line)
        if m:
            name = m.group(2)
            continue
        m = LOCK_FIELD.match(line)
        if m and name:
            out.append((name, m.group(1)))
            name = None
    return out


PARSERS = {"pnpm-lock.yaml": _pnpm, "package-lock.json": _npm_lock, "npm-shrinkwrap.json": _npm_lock,
           "yarn.lock": _yarn, "pubspec.lock": _pub}


def lock_versions(name, text):
    """{package: sorted installed versions} of one lockfile (`name` its file name; another name: {})."""
    got = {}
    for pkg, ver in PARSERS.get(name, lambda _t: [])(text or ""):
        if _text(pkg) and version(ver) is not None:
            got.setdefault(pkg, set()).add(ver)
    return {p: sorted(v, key=lambda x: (version(x), x)) for p, v in got.items()}


def lock_folder(item):
    """The folder (relative, "" the root) whose lockfile has an item's installed versions — its manifest's."""
    m = str(item.get("manifest") or "").strip().strip("/")
    return m.rsplit("/", 1)[0] if "/" in m else ""


def lock_wants(items):
    """{(folder, ecosystem)} the items without a current one need a lockfile of (an ecosystem of LOCKFILES only)."""
    return sorted({(lock_folder(i), i["ecosystem"]) for i in items
                   if i["current"] is None and i["ecosystem"] in LOCKFILES})


def with_installed(items, locks):
    """The items, an item without a current one given the lowest installed version of its folder's lockfile that is
    inside its vulnerable range (no range: the lowest installed) — `locks` {(folder, ecosystem): {package: [versions]}}.
    None in the range, no lockfile, no such package: the current stays unknown (classify: a person's row)."""
    out = []
    for i in items:
        got = (locks.get((lock_folder(i), i["ecosystem"])) or {}).get(i["package"]) if i["current"] is None else None
        if got:
            inside = [v for v in got if in_range(v, i["vulnerable"])] if i["vulnerable"] else list(got)
            if i["vulnerable"] and any(in_range(v, i["vulnerable"]) is None for v in got):
                inside = []
            if inside:
                i = dict(i, current=_min_version(inside))
        out.append(i)
    return out


# --- the rows -------------------------------------------------------------------------------------------------------

def _max_version(values):
    got = [v for v in values if v is not None]
    return max(got, key=lambda v: (version(v) or (-1,), v)) if got else None


def _min_version(values):
    got = [v for v in values if v is not None and version(v) is not None]
    return min(got, key=lambda v: (version(v), v)) if got else None


def _severity(items):
    got = [i["severity"] for i in items if i["severity"] in SEVERITY_ORDER]
    return max(got, key=SEVERITY_ORDER.index) if got else None


def _row(kind, ecosystem, package, items, current, target):
    return {"row": kind.value, "ecosystem": ecosystem, "package": package, "current": current, "target": target,
            "severity": _severity(items), "advisories": sorted({i["advisory"] for i in items if i["advisory"]}),
            "sources": sorted({i["source"] for i in items if i["source"]}),
            "prs": sorted({i["pr"] for i in items if isinstance(i["pr"], int)})}


def classify(items, hosts):
    """The rows of the items (module text) — sorted by row kind, ecosystem, package. `hosts`: the sandbox's network
    (registry_hosts + sandbox_exceptions.allow_hosts of the default branch's settings)."""
    groups = {}
    for i in items:
        groups.setdefault((i["ecosystem"], i["package"]), []).append(i)
    rows = []
    for (ecosystem, package), its in groups.items():
        reach = reachable(ecosystem, hosts)
        high = [i for i in its if i["severity"] in defaults.MAINT_SEVERITIES]
        current = _max_version(i["current"] for i in its)
        if high:
            fix = _max_version(i["target"] for i in high)
            kind = R.NO_FIX if fix is None else (R.SECURITY if reach else R.OUTSIDE)
            rows.append(_row(kind, ecosystem, package, its, current, fix))
            continue
        minor, major, unread = [], [], []
        for i in its:
            if i["target"] is None:
                if i["severity"] is None:
                    unread.append(i)
                continue
            if not (i["current"] or current):       # 1.5.0 M3-D1: no installed version known — it may be a major one,
                unread.append(i)                    # never the bundle's (was: assumed minor)
                continue
            b = bump(i["current"] or current, i["target"])
            if b is None and version(i["target"]) is None:
                unread.append(i)
            elif b == "major":
                major.append(i)
            elif b is not None:
                minor.append(i)
        if (minor or major) and not reach:
            rows.append(_row(R.OUTSIDE, ecosystem, package, its, current,
                             _max_version(i["target"] for i in minor + major)))
            continue
        if minor:
            rows.append(_row(R.DEPS, ecosystem, package, minor, current, _max_version(i["target"] for i in minor)))
        if major:
            rows.append(_row(R.MAJOR, ecosystem, package, major, current, _max_version(i["target"] for i in major)))
        if unread and not (minor or major):
            rows.append(_row(R.UNPARSED, ecosystem, package, unread, current,
                             _max_version(i["target"] for i in unread if version(i["target"]) is not None)))
    return sorted(rows, key=lambda r: (ROW_ORDER.index(r["row"]), r["ecosystem"], r["package"]))


# --- the Issues -----------------------------------------------------------------------------------------------------

MARK = re.compile(r"\A<!-- guild:maintenance kind=([a-z-]+) key=(\S+?) -->")


def marker(kind, key):
    return defaults.MAINT_MARKER.format(kind=kind, key=key)


def read_marker(body):
    """(kind, key) of a maintenance Issue's first body line, or (None, None)."""
    m = MARK.match((body or "").split("\n", 1)[0].strip())
    return (m.group(1), m.group(2)) if m else (None, None)


def issue_kind(issue):
    """The codes.MaintKind value of a flow candidate {labels, body} — its marker's kind; a guild:maintenance Issue a
    person made (no marker) counts as `deps` (the share); None for any other Issue."""
    labels = {str(n).strip().lower() for n in issue.get("labels") or ()}
    if MAINT_LABEL not in labels:
        return None
    kind, _ = read_marker(issue.get("body"))
    return kind if kind in K.values() else K.DEPS.value


def engine_kind(issue):
    """1.5.0 M2b-D1: the codes.MaintKind value of a maintenance Issue the collector made — guild:maintenance (a label
    only a person with triage rights or the engine sets) and the engine's marker as the first body line; None for any
    other Issue (a person's guild:maintenance Issue without the marker too). Whether an Issue is one is the Issue's own
    fact, never the switch: features.maintenance decides only what is made (maintenance file) and what the flow starts
    — the PR of an Issue made by `file --once` while the switch is off is the same maintenance PR."""
    if issue_kind(issue or {}) is None:
        return None
    kind, _ = read_marker((issue or {}).get("body"))
    return kind if kind in K.values() else None


def security_key(row):
    return f"{row['ecosystem']}:{row['package']}"


def _cell(v):
    t = " ".join(str("—" if v is None else v).replace("|", "/").split())
    return t if len(t) <= CELL_MAX else t[:CELL_MAX - 1] + "…"


def _source_cell(r):
    bits = list(r["sources"])
    if r["severity"]:
        bits.append(r["severity"])
    return _cell(" · ".join(bits))


WHY = {R.MAJOR.value: "major — 깨는 변경일 수 있음(major-dependency-upgrade)",
       R.OUTSIDE.value: "엔진 밖 — 샌드박스가 이 레지스트리에 닿지 않음",
       R.NO_FIX.value: "고친 버전 없음", R.UNPARSED.value: "버전을 읽지 못함",
       R.SECURITY.value: "보안 이슈 상한(열린 것 {cap}개)을 넘음"}
UNKNOWN_CURRENT = "설치 버전 모름 — major 일 수 있음(lockfile 로 확인)"
"""1.5.0 M3-D1: the reason of an `unparsed` row that has a target but no installed version (an alert without a
lockfile that names its package: `--checkout` reads the default line's)."""


def unknown_current(row):
    """True for an `unparsed` row that has a target but no installed version (M3-D1)."""
    return row["row"] == R.UNPARSED.value and bool(row["target"]) and not row["current"]


def why(row):
    """The person's list's reason of one of its rows."""
    return UNKNOWN_CURRENT if unknown_current(row) else WHY[row["row"]].format(cap=defaults.MAINT_SECURITY_OPEN)
TABLE_HEAD = ["| 패키지 | 생태계 | 현재 | 목표 | 출처 |", "|---|---|---|---|---|"]


def _table(rows):
    return TABLE_HEAD + [f"| `{_cell(r['package'])}` | {r['ecosystem']} | {_cell(r['current'])} | {_cell(r['target'])} | "
                         f"{_source_cell(r)} |" for r in rows]


def _pr_tail(rows):
    prs = sorted({n for r in rows for n in r["prs"]})
    return ("\nDependabot: " + ", ".join(f"#{n}" for n in prs) + "\n") if prs else ""


POD_LINE = ("- iOS 네이티브 플러그인이 있는 패키지면 `ios/Podfile.lock` 갱신(`pod install`)은 사람이 한다 — CocoaPods 는 "
            "샌드박스에서 레지스트리에 닿지 않는다(직접 DNS). 필요하면 PR 체크리스트에 남긴다.")
"""1.5.0 M2b-D2: the bundle's draft line when it has a row of POD_ECOSYSTEMS (word_app #2320: Podfile.lock stayed)."""


EXACT_LINE = ("- 목표 버전은 정확히 표의 값이다 — 그 뒤에 나온 patch·minor 는 넣지 않는다(`^목표` 같은 범위 제약이 더 높게 "
              "풀리면 lockfile 을 표의 버전에 맞춘다; 더 새 버전은 다음 묶음의 몫).")
"""1.5.7 D (H12, decided 12-23): the bundle's draft says exactly the target — word_app #2319 (v150-m2maint2 관찰 4):
`^target` and `flutter pub get` resolved above the table's target (a release after the Dependabot PR), and nothing in
the draft said whether "at least" was enough. A security Issue keeps "이상" (any fixed version closes the alert)."""


def bundle_draft(rows, waiting=0):
    """The rolling dependency Issue {kind, key, title, labels, body, tail} (the tail: the engine's real `#N` line of
    the Dependabot pull requests it covers — added after neutralising). 1.5.0 M2b-D2: a row of POD_ECOSYSTEMS adds
    POD_LINE to the draft (the person's `pod install`)."""
    body = ["엔진의 유지보수 수집기(`engine.py maintenance`, features.maintenance)가 모은 의존성 갱신입니다 — patch·minor "
            "만(major·엔진 밖은 사람 판단 목록). 인수 기준은 이 이슈의 analyze 가 아래 초안에서 다듬습니다.", "",
            "**갱신할 것**", ""] + _table(rows)
    if waiting:
        body += ["", f"이 밖에 {waiting}개는 이 묶음이 머지된 뒤 다음 묶음으로 갑니다."]
    body += ["", "**인수 기준 초안**", "",
             "- 표의 각 패키지가 목표 버전이다(manifest·lockfile).",
             EXACT_LINE,
             "- 기존 테스트·lint·build 가 초록이다.",
             "- lockfile·manifest 만 바뀌고, 코드 변경은 깨진 API 를 고치는 것뿐이다."]
    if any(r["ecosystem"] in POD_ECOSYSTEMS for r in rows):
        body += [POD_LINE]
    body += ["", "**Dependabot**", "",
             "엔진은 Dependabot 의 PR 에 쓰지 않습니다(댓글·닫기·리베이스 0). 이 이슈의 PR 이 머지되면 Dependabot 이 "
             "같은 버전을 보고 자기 PR 을 스스로 닫습니다."]
    return {"kind": K.DEPS.value, "key": BUNDLE_KEY, "title": "deps: 의존성 갱신 묶음 (patch·minor)",
            "labels": [MAINT_LABEL, TYPE_LABELS[K.DEPS.value], READY_LABEL], "body": "\n".join(body) + "\n",
            "tail": _pr_tail(rows)}


def security_draft(row):
    """The Issue of one package's high / critical alerts {kind, key, title, labels, body, tail}."""
    adv = ", ".join(row["advisories"]) or "—"
    title = f"fix(deps): {row['package']} {row['target']} — {row['severity']} 보안 경고"
    body = [f"엔진의 유지보수 수집기(features.maintenance)가 찾은 보안 경고입니다 — 심각도 {row['severity']}, 고친 버전 "
            f"있음. 흐름은 이 이슈를 줄 맨 앞에서 시작합니다(이어하기·답한 것 다음).", "",
            "**경고**", "", "| 패키지 | 생태계 | 경고 | 심각도 | 고친 버전 | 출처 |", "|---|---|---|---|---|---|",
            f"| `{_cell(row['package'])}` | {row['ecosystem']} | {_cell(adv)} | {row['severity']} | "
            f"{_cell(row['target'])} | {_cell(' · '.join(row['sources']))} |", "",
            "**재현**", "", "- Dependabot alert 또는 `commands.audit` 출력이 이 패키지의 경고를 보여 준다.", ""]
    if bump(row["current"], row["target"]) == "major":
        body += [f"**major 갱신** — 설치된 {_cell(row['current'])} 에서 {_cell(row['target'])} 로 가는 major 갱신입니다. 이 "
                 "패키지를 끌어온 부모 패키지를 바꿔야 할 수 있습니다(major-dependency-upgrade).", ""]
    body += ["**인수 기준 초안**", "",
             f"- `{_cell(row['package'])}` 가 {_cell(row['target'])} 이상이다(manifest·lockfile).",
             "- 기존 테스트·lint·build 가 초록이다.",
             "- 경고가 더는 나오지 않는다(`commands.audit` 이 있으면 그 출력, 머지 뒤 Dependabot alert)."]
    return {"kind": K.SECURITY.value, "key": security_key(row), "title": title,
            "labels": [MAINT_LABEL, TYPE_LABELS[K.SECURITY.value], READY_LABEL], "body": "\n".join(body) + "\n",
            "tail": _pr_tail([row])}


def human_draft(rows):
    """The person's list {kind, key, title, labels, body, tail} — no guild:ready: a person who takes it adds it."""
    lines = ["엔진의 유지보수 수집기(features.maintenance)가 흐름에 넣지 않은 의존성·보안 항목입니다 — 사람 판단. "
             "이 중 하나를 엔진에 맡기려면 이 이슈를 그 범위로 고치고 `guild:ready` 를 붙이세요(의존성 몫 안에서 "
             "시작합니다).", "", "**사람 판단**", "", "| 패키지 | 생태계 | 현재 | 목표 | 왜 | 출처 |",
             "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| `{_cell(r['package'])}` | {r['ecosystem']} | {_cell(r['current'])} | {_cell(r['target'])} | "
                     f"{why(r)} | {_source_cell(r)} |")
    return {"kind": K.HUMAN.value, "key": HUMAN_KEY, "title": "deps: 의존성·보안 — 사람 판단 목록",
            "labels": [MAINT_LABEL, TYPE_LABELS[K.HUMAN.value]], "body": "\n".join(lines) + "\n",
            "tail": _pr_tail(rows)}


def plan(rows, existing):
    """What `maintenance file` does — [{op: create | update | keep | hold | empty, kind, key, number, draft}] and
    {security_open, waiting}. `existing`: the open guild:maintenance Issues [{number, body, started}] (`started`: an
    engine run or an open pull request has it — held, never rewritten). Security first (up to the cap with the open
    ones; the rest join the person's list), then the bundle, then the person's list."""
    have = {}
    for e in sorted(existing, key=lambda e: e["number"]):
        kind, key = read_marker(e.get("body"))
        if kind is not None:
            have.setdefault((kind, key), e)
    ops = []
    sec_open = sum(1 for (kind, _k) in have if kind == K.SECURITY.value)
    human = [r for r in rows if r["row"] in (R.MAJOR.value, R.OUTSIDE.value, R.NO_FIX.value, R.UNPARSED.value)]
    for r in (r for r in rows if r["row"] == R.SECURITY.value):
        d = security_draft(r)
        if (d["kind"], d["key"]) in have:
            ops.append(_op(have[(d["kind"], d["key"])], d))
        elif sec_open < defaults.MAINT_SECURITY_OPEN:
            ops.append({"op": "create", "kind": d["kind"], "key": d["key"], "number": None, "draft": d})
            sec_open += 1
        else:
            human.append(r)
    deps = [r for r in rows if r["row"] == R.DEPS.value]
    waiting = max(0, len(deps) - defaults.MAINT_BUNDLE_ROWS)
    for kind, key, chosen, draft in ((K.DEPS.value, BUNDLE_KEY, deps[:defaults.MAINT_BUNDLE_ROWS], bundle_draft),
                                     (K.HUMAN.value, HUMAN_KEY, human, human_draft)):
        e = have.get((kind, key))
        if chosen:
            d = draft(chosen, waiting) if kind == K.DEPS.value else draft(chosen)
            ops.append(_op(e, d) if e else {"op": "create", "kind": kind, "key": key, "number": None, "draft": d})
        elif e is not None:
            ops.append({"op": "hold" if e.get("started") else "empty", "kind": kind, "key": key,
                        "number": e["number"], "draft": None})
    return ops, {"security_open": sec_open, "waiting": waiting}


def select(ops, only=None, max_create=None):
    """1.5.0 M2m-D2: (the ops one call carries out, the ops it leaves [{op, kind, key, number, why}]) — `only` the
    kinds (codes.MaintKind values; None: every kind), `max_create` at most this many `create` ops, in the plan's order
    (security, the bundle, the list; None: no cap). A left op is done by a later call: the plan is made again from the
    sources and the open Issues each time, so nothing of it is kept."""
    kept, left, made = [], [], 0
    for o in ops:
        why = None
        if only and o["kind"] not in only:
            why = "--only " + ",".join(only)
        elif o["op"] == "create" and max_create is not None and made >= max_create:
            why = f"--max-create {max_create}"
        if why is None:
            made += o["op"] == "create"
            kept.append(o)
        else:
            left.append({k: o[k] for k in ("op", "kind", "key", "number")} | {"why": why})
    return kept, left


def _op(e, d):
    op = "hold" if e.get("started") else "update"
    return {"op": op, "kind": d["kind"], "key": d["key"], "number": e["number"], "draft": d}


def empty_comment():
    """The one comment on a list that became empty (closing is a person's)."""
    return (f"{EMPTY_MARK} 이 목록에 남은 항목이 없습니다(다음 수집 기준). 닫기는 사람이 합니다 — 이 이슈의 엔진 "
            "브랜치·PR 이 열려 있을 수 있습니다.\n")


def counts(rows):
    """{row kind: n} in ROW_ORDER (every kind named)."""
    return {k: sum(1 for r in rows if r["row"] == k) for k in ROW_ORDER}


def parse_ledger(obj):
    """{Issue number: kind} of issues.json's object (anything else: {})."""
    got = obj.get("issues") if isinstance(obj, dict) else None
    return {int(n): k for n, k in (got or {}).items() if str(n).isdigit() and k in K.values()} \
        if isinstance(got, dict) else {}


def summary(rep):
    """The flow's object of a `maintenance file --json` report: {made, updated, security_open, deps_issue,
    human_issue, counts, error} (the checkpoint's line, the log's data)."""
    done = rep.get("done") or [] if isinstance(rep, dict) else []
    first = {k: next((d["number"] for d in done if d.get("kind") == k and isinstance(d.get("number"), int)), None)
             for k in K.values()}
    return {"made": sorted(d["number"] for d in done if d.get("status") == "created"),
            "updated": sorted(d["number"] for d in done if d.get("status") == "updated"),
            "security_open": rep.get("security_open") if isinstance(rep, dict) else None,
            "deps_issue": first[K.DEPS.value], "human_issue": first[K.HUMAN.value],
            "counts": rep.get("counts") if isinstance(rep, dict) else None, "error": None}


SUPERSEDES = re.compile(r"^Dependabot: ((?:#[0-9]+(?:, )?)+)\s*$", re.M)


def pr_facts(issue):
    """prbody's stage4["maintenance"] of the Issue {labels, body} — {kind, supersedes: [the Dependabot pull request
    numbers of the body's engine line]}, or None when it is no maintenance Issue the collector made (engine_kind: the
    label and the marker; 1.5.0 M2b-D1 — no switch)."""
    kind = engine_kind(issue)
    if kind is None:
        return None
    m = SUPERSEDES.search((issue or {}).get("body") or "")
    return {"kind": kind, "supersedes": sorted({int(x) for x in re.findall(r"#([0-9]+)", m.group(1))}) if m else []}


DEPENDABOT_HINT = ("turn Dependabot on to get GitHub's security alerts and update pull requests for this repository "
                   f"(a person's setting — the engine never turns it on): {defaults.MAINT_DEPENDABOT_DOCS}")
"""1.5.0 (user decision 12-12): the scan's one hint line when dependabot() says `hint`."""
DEPENDABOT_HINT_KO = ("Dependabot 을 켜면 이 저장소의 보안 경고·의존성 업데이트 PR 을 GitHub 에서 받을 수 있습니다 "
                      "(저장소 설정이라 사람이 켭니다 — 엔진은 켜지 않음). 켜는 법: " + defaults.MAINT_DEPENDABOT_DOCS)
"""… and the maintenance pull request's line (prbody)."""


def dependabot(config, alerts):
    """1.5.0 (user decision 12-12): {config, alerts, hint} of one scan — `config` present / absent / unknown (the
    default branch's .github/dependabot.yml or .yaml; unknown: GitHub did not answer that read), `alerts` the alerts
    source's status (ok / unavailable). `hint` = no Dependabot configuration, or the alerts do not read here: the
    scan and the maintenance pull request name how to turn it on (DEPENDABOT_HINT). An unknown configuration alone
    gives no hint."""
    return {"config": config, "alerts": alerts, "hint": config == "absent" or alerts == "unavailable"}


def scan_hint(rep):
    """True when a scan report (last-scan.json's object) says `dependabot.hint` — anything else (no scan, a report of
    before 1.5.0's hint, not an object): False."""
    got = rep.get("dependabot") if isinstance(rep, dict) else None
    return isinstance(got, dict) and got.get("hint") is True
