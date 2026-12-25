"""1.5.0 item 2 — the flow's maintenance slot (design/guild/24-redesign/v150/2-maintenance-slot-design.md §1–§5, §8):
gxengine/maintenance.py (pure: the sources, the rows, the plan, the bodies) and `engine.py maintenance scan|file`
(gxengine/maintscan.py) against a GitHub double that keeps every write. No model call, no network.

The sources are shaped as GitHub and the tools give them: Dependabot alerts, the open Dependabot pull requests (a word_app
-like mix — pub, github-actions, bundler, a grouped one), `pnpm audit --json`, `pnpm outdated --format json`,
`flutter pub outdated --json`."""

import argparse
import base64
import copy
import io
import json
import os
import shutil
import tempfile
import unittest

from gxengine import codes, defaults, github, maintenance as M, maintscan as MS, paths as pathsmod
from tests.helpers.gitrepo import NO_MAINTENANCE_ENV

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_ROOT = os.path.realpath(os.path.join(ENGINE, "..", "..", ".."))
GOLDEN = os.path.join(ENGINE, "tests", "golden", "maintenance")
REPO = "acme/app"
HOSTS = ["registry.npmjs.org", "pub.dev", "storage.googleapis.com", "cdn.cocoapods.org"]   # word_app's


def pr(n, title, head, body=""):
    return {"number": n, "title": title, "headRefName": head, "body": body, "closingIssuesReferences": []}


def alert(n, eco, name, severity, fix, ghsa, vulnerable=None, manifest=None):
    a = {"number": n, "state": "open", "dependency": {"package": {"ecosystem": eco, "name": name}},
         "security_advisory": {"ghsa_id": ghsa, "severity": severity},
         "security_vulnerability": {"severity": severity,
                                    "first_patched_version": {"identifier": fix} if fix else None}}
    if vulnerable:
        a["security_vulnerability"]["vulnerable_version_range"] = vulnerable
    if manifest:
        a["dependency"]["manifest_path"] = manifest
    return a


PRS = [pr(2188, "Bump http from 1.2.0 to 1.2.2", "dependabot/pub/http-1.2.2"),
       pr(2190, "Bump actions/checkout from 4 to 5", "dependabot/github_actions/actions/checkout-5"),
       pr(2191, "Bump the pub group with 2 updates", "dependabot/pub/pub-abc",
          "Bumps the pub group with 2 updates: intl and path.\n\nUpdates `intl` from 0.18.1 to 0.19.0\n"
          "Updates `path` from 1.8.3 to 1.9.0\n"),
       pr(2192, "Bump fastlane from 2.220.0 to 2.225.0 in /ios", "dependabot/bundler/ios/fastlane-2.225.0"),
       pr(2193, "Bump something", "dependabot/pub/odd"),
       pr(2194, "chore(deps): bump shared_preferences from 2.2.2 to 2.3.0", "dependabot/pub/shared_preferences-2.3.0"),
       pr(7, "feat: a person's work", "gld/7")]
ALERTS = [alert(1, "pub", "http", "high", "1.2.2", "GHSA-aaaa-aaaa-aaaa"),
          alert(2, "npm", "lodash", "critical", None, "GHSA-bbbb-bbbb-bbbb"),
          alert(3, "pub", "path", "moderate", "1.8.4", "GHSA-cccc-cccc-cccc")]


class Sources(unittest.TestCase):
    def test_dependabot_pull_requests(self):
        """The head names the ecosystem; the title (or a grouped one's `Updates` lines) the versions; a pull request
        that is not Dependabot's is left out; one that does not read is one item without versions."""
        got = {(i["ecosystem"], i["package"]): (i["current"], i["target"], i["pr"]) for i in M.from_prs(PRS)}
        self.assertEqual(got, {
            ("pub", "http"): ("1.2.0", "1.2.2", 2188), ("actions", "actions/checkout"): ("4", "5", 2190),
            ("pub", "intl"): ("0.18.1", "0.19.0", 2191), ("pub", "path"): ("1.8.3", "1.9.0", 2191),
            ("rubygems", "fastlane"): ("2.220.0", "2.225.0", 2192), ("pub", "odd"): (None, None, 2193),
            ("pub", "shared_preferences"): ("2.2.2", "2.3.0", 2194)})

    def test_alerts(self):
        got = M.from_alerts(ALERTS + [{"state": "dismissed"}, "x", {"state": "open"}])
        self.assertEqual([(i["ecosystem"], i["package"], i["target"], i["severity"], i["source"]) for i in got],
                         [("pub", "http", "1.2.2", "high", "GHSA-aaaa-aaaa-aaaa"),
                          ("npm", "lodash", None, "critical", "GHSA-bbbb-bbbb-bbbb"),
                          ("pub", "path", "1.8.4", "moderate", "GHSA-cccc-cccc-cccc")])

    def test_audit_both_forms(self):
        """npm 6 / pnpm `advisories` (patched_versions `>=x`; `<0.0.0` = no fix) and npm 7+ `vulnerabilities`."""
        pnpm = {"advisories": {"1": {"id": 1, "module_name": "minimist", "severity": "critical",
                                     "patched_versions": ">=1.2.6", "github_advisory_id": "GHSA-xvch-5gv4-984h",
                                     "findings": [{"version": "1.2.5"}]},
                               "2": {"id": 2, "module_name": "old", "severity": "high", "patched_versions": "<0.0.0",
                                     "findings": []}}}
        got = [(i["package"], i["current"], i["target"], i["severity"], i["advisory"]) for i in M.from_audit(pnpm)]
        self.assertEqual(got, [("minimist", "1.2.5", "1.2.6", "critical", "GHSA-xvch-5gv4-984h"),
                               ("old", None, None, "high", None)])
        npm7 = {"vulnerabilities": {"semver": {"severity": "high", "fixAvailable": {"name": "semver", "version": "7.5.2"},
                                               "via": [{"url": "https://github.com/advisories/GHSA-c2qf-rxjj-qqgw"}]},
                                    "x": {"severity": "low", "fixAvailable": True, "via": ["semver"]}}}
        got = [(i["package"], i["target"], i["severity"], i["advisory"]) for i in M.from_audit(npm7)]
        self.assertEqual(got, [("semver", "7.5.2", "high", "GHSA-c2qf-rxjj-qqgw"), ("x", None, "low", None)])
        self.assertEqual(M.from_audit([]), [])

    def test_outdated_npm_and_pub(self):
        """The in-range version and, newer still, the latest; pub's transitive packages are left out."""
        pnpm = {"react": {"current": "18.2.0", "wanted": "18.3.1", "latest": "19.0.0"},
                "zod": {"current": "3.22.0", "wanted": "3.22.0", "latest": "3.23.8"}}
        got = [(i["ecosystem"], i["package"], i["current"], i["target"]) for i in M.from_outdated(pnpm)]
        self.assertEqual(got, [("npm", "react", "18.2.0", "18.3.1"), ("npm", "react", "18.2.0", "19.0.0"),
                               ("npm", "zod", "3.22.0", "3.23.8")])
        pub = {"packages": [{"package": "provider", "kind": "direct", "current": {"version": "6.0.5"},
                             "upgradable": {"version": "6.1.2"}, "latest": {"version": "6.1.2"}},
                            {"package": "meta", "kind": "transitive", "current": {"version": "1.0.0"},
                             "upgradable": {"version": "1.1.0"}, "latest": {"version": "1.1.0"}}]}
        self.assertEqual([(i["ecosystem"], i["package"], i["target"]) for i in M.from_outdated(pub)],
                         [("pub", "provider", "6.1.2")])

    def test_versions(self):
        self.assertEqual([M.bump(a, b) for a, b in (("1.2.0", "1.2.2"), ("1.2.0", "1.3.0"), ("1.9.9", "2.0.0"),
                                                     ("0.18.1", "0.19.0"), ("0.18.1", "0.18.2"), ("v4", "v5"),
                                                     ("1.2.0", "1.2.0"), ("2.0.0", "1.0.0"), ("x", "1.0.0"),
                                                     ("^1.2.0", "~1.4.0"))],
                         ["patch", "minor", "major", "major", "patch", "major", None, None, None, "minor"])


class Classify(unittest.TestCase):
    def rows(self, hosts=HOSTS, extra=()):
        return M.classify(M.from_alerts(ALERTS) + M.from_prs(PRS) + list(extra), hosts)

    def test_where_each_package_goes(self):
        """§1 / §1.2: high with a fix → security (the PR that has it is a source); critical without → no-fix; a
        moderate alert's fix → the bundle with its PR; a 0.x minor → major; ecosystems the sandbox cannot reach →
        outside; a title that does not read → unparsed. Sorted by kind, ecosystem, package."""
        got = [(r["row"], r["ecosystem"], r["package"], r["current"], r["target"], r["severity"], r["prs"])
               for r in self.rows()]
        self.assertEqual(got, [
            ("security", "pub", "http", "1.2.0", "1.2.2", "high", [2188]),
            ("deps", "pub", "path", "1.8.3", "1.9.0", "moderate", [2191]),
            ("deps", "pub", "shared_preferences", "2.2.2", "2.3.0", None, [2194]),
            ("major", "pub", "intl", "0.18.1", "0.19.0", None, [2191]),
            ("outside", "actions", "actions/checkout", "4", "5", None, [2190]),
            ("outside", "rubygems", "fastlane", "2.220.0", "2.225.0", None, [2192]),
            ("no-fix", "npm", "lodash", None, None, "critical", []),
            ("unparsed", "pub", "odd", None, None, None, [2193])])
        self.assertEqual(M.counts(self.rows()), {"security": 1, "deps": 2, "major": 1, "outside": 2, "no-fix": 1,
                                                 "unparsed": 1})

    def test_a_security_alert_outside_the_sandbox_is_a_persons(self):
        rows = M.classify(M.from_alerts([alert(1, "maven", "guava", "high", "32.0.0", "GHSA-x")]), HOSTS)
        self.assertEqual([(r["row"], r["target"]) for r in rows], [("outside", "32.0.0")])
        rows = M.classify(M.from_alerts([alert(1, "maven", "guava", "high", "32.0.0", "GHSA-x")]),
                          HOSTS + ["repo.maven.apache.org"])
        self.assertEqual([r["row"] for r in rows], ["security"])

    def test_cocoapods_is_outside_whatever_the_hosts(self):
        """1.5.0 M2b-D2 (word_app #2320: `pod install` → `sendto(2) … port 53` with cdn.cocoapods.org in the hosts):
        CocoaPods asks DNS itself, so no host list reaches it — a pod update is always the person's."""
        self.assertIn("cdn.cocoapods.org", HOSTS)
        self.assertFalse(M.reachable("cocoapods", HOSTS + ["cdn.cocoapods.org", "trunk.cocoapods.org"]))
        rows = M.classify(M.from_prs([pr(9, "Bump Firebase from 12.19.0 to 12.19.3", "dependabot/cocoapods/firebase")]),
                          HOSTS)
        self.assertEqual([(r["row"], r["ecosystem"]) for r in rows], [("outside", "cocoapods")])
        self.assertTrue(M.reachable("pub", HOSTS), "pub follows the sandbox's proxy (#2320 `flutter pub get`)")

    def test_a_pub_bundle_says_the_podfile_lock_is_a_persons(self):
        """M2b-D2: a bundle with a pub row has POD_LINE in its draft (the bundle golden too); an npm one does not."""
        pub = M.bundle_draft([r for r in self.rows() if r["row"] == "deps"])["body"]
        self.assertIn(M.POD_LINE, pub)
        self.assertLess(pub.index(M.POD_LINE), pub.index("**Dependabot**"))
        npm = M.classify(M.from_outdated({"zod": {"current": "3.22.0", "wanted": "3.22.0", "latest": "3.23.8"}}), HOSTS)
        self.assertNotIn(M.POD_LINE, M.bundle_draft(npm)["body"])
        self.assertNotIn("Podfile", M.bundle_draft(npm)["body"])

    def test_a_package_with_a_minor_and_a_major_gives_both(self):
        items = M.from_outdated({"react": {"current": "18.2.0", "wanted": "18.3.1", "latest": "19.0.0"}})
        self.assertEqual([(r["row"], r["target"]) for r in M.classify(items, HOSTS)],
                         [("deps", "18.3.1"), ("major", "19.0.0")])

    def test_deterministic(self):
        a = self.rows()
        b = M.classify(list(reversed(M.from_alerts(ALERTS) + M.from_prs(copy.deepcopy(PRS)))), list(reversed(HOSTS)))
        self.assertEqual(a, b)
        self.assertEqual(M.plan(a, []), M.plan(b, []))


def existing(number, kind, key, started=False, body=None):
    return {"number": number, "body": body if body is not None else M.marker(kind, key) + "\nold", "started": started}


class Plan(unittest.TestCase):
    def setUp(self):
        self.rows = Classify().rows()

    def test_first_scan_makes_three(self):
        ops, extra = M.plan(self.rows, [])
        self.assertEqual([(o["op"], o["kind"], o["key"]) for o in ops],
                         [("create", "security", "pub:http"), ("create", "deps", "bundle"), ("create", "human", "list")])
        self.assertEqual(extra, {"security_open": 1, "waiting": 0})
        labels = {o["kind"]: o["draft"]["labels"] for o in ops}
        self.assertEqual(labels, {"security": ["guild:maintenance", "type:bug", "guild:ready"],
                                  "deps": ["guild:maintenance", "type:feature", "guild:ready"],
                                  "human": ["guild:maintenance", "type:feature"]})
        self.assertNotIn("type:chore", [x for v in labels.values() for x in v], "MT-3")

    def test_the_security_cap(self):
        """At most MAINT_SECURITY_OPEN open security Issues: the open ones count; the rest join the person's list."""
        alerts = [alert(i, "npm", f"p{i}", "high", "2.0.1", f"GHSA-{i}") for i in range(1, 6)]
        rows = M.classify(M.from_alerts(alerts), HOSTS)
        ops, extra = M.plan(rows, [existing(50, "security", "npm:p1")])
        self.assertEqual([(o["op"], o["key"]) for o in ops],
                         [("update", "npm:p1"), ("create", "npm:p2"), ("create", "npm:p3"), ("create", "list")])
        self.assertEqual(extra["security_open"], defaults.MAINT_SECURITY_OPEN)
        human = ops[-1]["draft"]["body"]
        self.assertIn("`p4`", human)
        self.assertIn("보안 이슈 상한(열린 것 3개)을 넘음", human)

    def test_the_bundle_rows_cap(self):
        items = M.from_outdated({f"p{i:02}": {"current": "1.0.0", "wanted": "1.0.1", "latest": "1.0.1"}
                                 for i in range(25)})
        ops, extra = M.plan(M.classify(items, HOSTS), [])
        self.assertEqual(extra["waiting"], 25 - defaults.MAINT_BUNDLE_ROWS)
        body = ops[0]["draft"]["body"]
        self.assertEqual(body.count("| `p"), defaults.MAINT_BUNDLE_ROWS)
        self.assertIn("이 밖에 5개는 이 묶음이 머지된 뒤 다음 묶음으로 갑니다.", body)

    def test_rolling_held_and_empty(self):
        """An open bundle is updated in place (never a second one); one whose work started is held; a list with
        nothing left gets the empty comment (closing is a person's), a started one is held."""
        ops, _ = M.plan(self.rows, [existing(60, "deps", "bundle"), existing(61, "human", "list", started=True),
                                    existing(62, "security", "pub:http", started=True)])
        self.assertEqual([(o["op"], o["kind"], o["number"]) for o in ops],
                         [("hold", "security", 62), ("update", "deps", 60), ("hold", "human", 61)])
        ops, _ = M.plan([], [existing(60, "deps", "bundle"), existing(61, "human", "list", started=True)])
        self.assertEqual([(o["op"], o["number"]) for o in ops], [("empty", 60), ("hold", 61)])
        self.assertIn(M.EMPTY_MARK, M.empty_comment())

    def test_issue_kind(self):
        self.assertEqual(M.issue_kind({"labels": ["guild:maintenance"], "body": M.marker("security", "npm:a")}),
                         "security")
        self.assertEqual(M.issue_kind({"labels": ["Guild:Maintenance"], "body": "a person's"}), "deps")
        self.assertIsNone(M.issue_kind({"labels": ["guild:ready"], "body": M.marker("security", "npm:a")}))
        self.assertEqual(M.read_marker(M.marker("deps", "bundle") + "\nx"), ("deps", "bundle"))
        self.assertEqual(defaults.LABEL_PREFIX + defaults.MAINT_LABEL_NAME, "guild:maintenance")

    def test_bodies_golden(self):
        """The deterministic bodies (no LLM): the bundle, a security Issue, the person's list; their tails are the
        engine's `#N` lines of the Dependabot pull requests (added after neutralising)."""
        ops, _ = M.plan(self.rows, [])
        for o in ops:
            d = o["draft"]
            text = f"title: {d['title']}\nlabels: {', '.join(d['labels'])}\n\n{d['body']}---tail---{d['tail']}"
            path = os.path.join(GOLDEN, f"{o['kind']}.md")
            if os.environ.get("GLD_REGEN_GOLDEN"):
                os.makedirs(GOLDEN, exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
            with self.subTest(kind=o["kind"]), open(path, encoding="utf-8") as f:
                self.assertEqual(text, f.read())


# --- 1.5.0 M3-D1: the installed version (an alert names none) ---------------------------------------------------------

PNPM6 = """lockfileVersion: '6.0'

overrides:
  minimatch@<3.1.4: ^3.1.4

importers:
  .:
    dependencies:
      glob:
        specifier: ^7.2.0
        version: 7.2.3

packages:

  /@scope/thing@2.0.1(react@18.2.0):
    resolution: {integrity: sha512-x}

  /css-what@7.0.0:
    resolution: {integrity: sha512-x}

  /cross-spawn@7.0.6:
    resolution: {integrity: sha512-x}

  /glob@7.2.3:
    resolution: {integrity: sha512-x}

  /minimatch@3.1.5:
    resolution: {integrity: sha512-x}

  /minimatch@9.0.9:
    resolution: {integrity: sha512-x}

  /semver@7.5.0:
    resolution: {integrity: sha512-x}

  /zod@3.25.76:
    resolution: {integrity: sha512-x}

  /zod@4.6.7:
    resolution: {integrity: sha512-x}
"""
ALERTS_ONLY = [  # GitHub's alert fields as a pnpm repository without Dependabot pull requests gives them (no current)
    alert(210, "npm", "css-what", "medium", "8.1.0", "GHSA-c1", ">= 3.0.0, < 8.1.0", "pnpm-lock.yaml"),
    alert(206, "npm", "glob", "medium", "14.0.6", "GHSA-g1", "<= 14.0.5", "pnpm-lock.yaml"),
    alert(203, "npm", "minimatch", "medium", "11.0.8", "GHSA-m1", ">= 7.4.0, <= 11.0.7", "pnpm-lock.yaml"),
    alert(205, "npm", "cross-spawn", "high", "7.1.1", "GHSA-x1", ">= 7.0.0, < 7.1.1", "pnpm-lock.yaml"),
    alert(165, "npm", "zod", "high", "4.6.6", "GHSA-z1", "< 4.6.6", "pnpm-lock.yaml"),
    alert(77, "npm", "semver", "moderate", "7.5.2", "GHSA-s1", ">= 7.0.0, < 7.5.2", "pnpm-lock.yaml")]
NPM_HOSTS = ["registry.npmjs.org"]


class Installed(unittest.TestCase):
    def test_an_alert_without_a_lockfile_is_never_the_bundles(self):
        """M3-D1 (the gap: an alert and no pull request): no installed version → not assumed minor — an `unparsed` row
        with its target on the person's list (why: 설치 버전 모름), the bundle empty."""
        rows = M.classify(M.from_alerts(ALERTS_ONLY), NPM_HOSTS)
        got = {(r["row"], r["package"], r["current"], r["target"]) for r in rows}
        self.assertEqual(got, {("unparsed", "css-what", None, "8.1.0"), ("unparsed", "glob", None, "14.0.6"),
                               ("unparsed", "minimatch", None, "11.0.8"), ("unparsed", "semver", None, "7.5.2"),
                               ("security", "cross-spawn", None, "7.1.1"), ("security", "zod", None, "4.6.6")})
        ops, _ = M.plan(rows, [])
        self.assertEqual([(o["op"], o["kind"]) for o in ops], [("create", "security"), ("create", "security"),
                                                                ("create", "human")])
        human = ops[-1]["draft"]["body"]
        self.assertEqual(human.count(M.UNKNOWN_CURRENT), 4)
        self.assertIn("| `glob` | npm | — | 14.0.6 | " + M.UNKNOWN_CURRENT, human)

    def test_the_lockfile_gives_the_current_and_majors_go_to_the_person(self):
        """With the lockfile: the lowest installed version inside the vulnerable range is the current — glob 7.2.3,
        css-what 7.0.0, minimatch 9.0.9 (3.1.5 is outside the range) are major updates → the person's list; semver
        7.5.0 → 7.5.2 a patch → the bundle; a security row whose fix is major (zod 3.25.76, 4.6.7 outside the range)
        says so in its body."""
        locks = {("", "npm"): M.lock_versions("pnpm-lock.yaml", PNPM6)}
        items = M.with_installed(M.from_alerts(ALERTS_ONLY), locks)
        rows = M.classify(items, NPM_HOSTS)
        got = [(r["row"], r["package"], r["current"], r["target"]) for r in rows]
        self.assertEqual(got, [("security", "cross-spawn", "7.0.6", "7.1.1"),
                               ("security", "zod", "3.25.76", "4.6.6"),
                               ("deps", "semver", "7.5.0", "7.5.2"),
                               ("major", "css-what", "7.0.0", "8.1.0"),
                               ("major", "glob", "7.2.3", "14.0.6"),
                               ("major", "minimatch", "9.0.9", "11.0.8")])
        ops, _ = M.plan(rows, [])
        by = {(o["kind"], o["key"]): o["draft"]["body"] for o in ops}
        self.assertIn("**major 갱신** — 설치된 3.25.76 에서 4.6.6 로", by[("security", "npm:zod")])
        self.assertNotIn("**major 갱신**", by[("security", "npm:cross-spawn")])
        self.assertIn("`semver`", by[("deps", "bundle")])
        self.assertNotIn("`glob`", by[("deps", "bundle")])
        self.assertIn("| `glob` | npm | 7.2.3 | 14.0.6 | major", by[("human", "list")])

    def test_no_installed_version_in_the_range_stays_unknown(self):
        locks = {("", "npm"): {"glob": ["15.0.0"]}}
        items = M.with_installed(M.from_alerts([ALERTS_ONLY[1]]), locks)
        self.assertIsNone(items[0]["current"])
        items = M.with_installed(M.from_alerts([alert(1, "npm", "glob", "medium", "7.2.4", "G")]),
                                 {("", "npm"): {"glob": ["7.2.3", "7.1.0"]}})
        self.assertEqual(items[0]["current"], "7.1.0", "no range: the lowest installed")
        items = M.with_installed(M.from_alerts([alert(1, "npm", "glob", "medium", "7.2.4", "G", "< 7.2.4",
                                                      "web/pnpm-lock.yaml")]), {("", "npm"): {"glob": ["7.2.3"]}})
        self.assertIsNone(items[0]["current"], "another folder's lockfile is not this manifest's")
        self.assertEqual(M.lock_wants(items), [("web", "npm")])
        self.assertEqual(M.lock_wants(M.from_alerts([alert(1, "maven", "guava", "high", "32.0.0", "G")])), [])

    def test_an_audit_finding_at_several_versions_takes_the_lowest(self):
        """The update must reach every copy: findings 0.9.0 and 1.2.5, fix 1.2.6 → a major update, never the
        bundle's (the highest made it a patch)."""
        audit = {"advisories": {"1": {"id": 1, "module_name": "minimist", "severity": "moderate",
                                      "patched_versions": ">=1.2.6", "findings": [{"version": "1.2.5"},
                                                                                  {"version": "0.9.0"}]}}}
        items = M.from_audit(audit)
        self.assertEqual(items[0]["current"], "0.9.0")
        self.assertEqual([r["row"] for r in M.classify(items, NPM_HOSTS)], ["major"])
        npm7 = {"vulnerabilities": {"semver": {"severity": "moderate", "range": "7.0.0 - 7.5.1",
                                               "fixAvailable": {"name": "semver", "version": "7.5.2"}}}}
        self.assertEqual([r["row"] for r in M.classify(M.from_audit(npm7), NPM_HOSTS)], ["unparsed"],
                         "npm 7+ names no version: unknown without a lockfile")

    def test_ranges(self):
        cases = [("7.0.6", ">= 7.0.0, < 7.1.1", True), ("7.1.1", ">= 7.0.0, < 7.1.1", False),
                 ("0.12.4", "<= 0.12.4", True), ("1.0.0", "= 1.0.0", True), ("1.0.1", "1.0.0", False),
                 ("9.0.9", "> 9.0.9", False), ("x", "< 1", None), ("1.0.0", "~> 1", None), ("1.0.0", "", None)]
        self.assertEqual([M.in_range(v, r) for v, r, _ in cases], [w for _v, _r, w in cases])

    def test_lockfile_forms(self):
        """pnpm 5 / 6 / 9, package-lock 1 and 3, yarn classic and berry, pubspec.lock."""
        self.assertEqual(M.lock_versions("pnpm-lock.yaml", PNPM6)["minimatch"], ["3.1.5", "9.0.9"])
        self.assertEqual(M.lock_versions("pnpm-lock.yaml", PNPM6)["@scope/thing"], ["2.0.1"])
        self.assertNotIn(".", M.lock_versions("pnpm-lock.yaml", PNPM6))
        pnpm5 = "lockfileVersion: 5.4\n\npackages:\n\n  /glob/7.2.3:\n    resolution: {}\n  /@a/b/1.0.0_react@18.2.0:\n"
        self.assertEqual(M.lock_versions("pnpm-lock.yaml", pnpm5), {"glob": ["7.2.3"], "@a/b": ["1.0.0"]})
        pnpm9 = ("lockfileVersion: '9.0'\n\npackages:\n\n  glob@10.4.5:\n    resolution: {}\n\n"
                 "  '@a/b@1.0.0':\n    resolution: {}\n\nsnapshots:\n\n  glob@10.4.5(x@1.0.0):\n    dependencies: {}\n")
        self.assertEqual(M.lock_versions("pnpm-lock.yaml", pnpm9), {"glob": ["10.4.5"], "@a/b": ["1.0.0"]})
        lock3 = json.dumps({"lockfileVersion": 3, "packages": {"": {"name": "app"}, "node_modules/glob": {"version": "7.2.3"},
                            "node_modules/x/node_modules/glob": {"version": "10.0.0"},
                            "node_modules/@a/b": {"version": "1.0.0"}, "packages/w": {"version": "0.1.0"},
                            "node_modules/w": {"link": True, "resolved": "packages/w"}}})
        self.assertEqual(M.lock_versions("package-lock.json", lock3),
                         {"glob": ["7.2.3", "10.0.0"], "@a/b": ["1.0.0"]})
        lock1 = json.dumps({"lockfileVersion": 1, "dependencies": {"glob": {"version": "7.2.3", "dependencies": {
            "minimatch": {"version": "3.0.4"}}}}})
        self.assertEqual(M.lock_versions("npm-shrinkwrap.json", lock1), {"glob": ["7.2.3"], "minimatch": ["3.0.4"]})
        self.assertEqual(M.lock_versions("package-lock.json", "{not json"), {})
        yarn1 = ('# yarn lockfile v1\n\n"@a/b@^1.0.0", "@a/b@^1.0.1":\n  version "1.0.2"\n  resolved "x"\n\n'
                 'glob@^7.1.3:\n  version "7.2.3"\n')
        self.assertEqual(M.lock_versions("yarn.lock", yarn1), {"@a/b": ["1.0.2"], "glob": ["7.2.3"]})
        berry = '__metadata:\n  version: 6\n\n"glob@npm:^7.1.3":\n  version: 7.2.3\n  resolution: "glob@npm:7.2.3"\n'
        self.assertEqual(M.lock_versions("yarn.lock", berry), {"glob": ["7.2.3"]})
        pub = ('packages:\n  http:\n    dependency: "direct main"\n    description:\n      name: http\n'
               '      version: "9.9.9"\n    source: hosted\n    version: "1.2.0"\n  path:\n    version: "1.8.3"\n'
               'sdks:\n  dart: ">=3.0.0"\n')
        self.assertEqual(M.lock_versions("pubspec.lock", pub), {"http": ["1.2.0"], "path": ["1.8.3"]})
        self.assertEqual(M.lock_versions("Gemfile.lock", "x"), {})


class Select(unittest.TestCase):
    def test_only_and_max_create(self):
        """M2m-D2: the plan narrowed — the kinds, then at most N creates in the plan's order; the rest left with why."""
        ops, _ = M.plan(Classify().rows(), [])
        kept, left = M.select(ops, ["deps"])
        self.assertEqual([(o["op"], o["kind"]) for o in kept], [("create", "deps")])
        self.assertEqual([(o["kind"], o["why"]) for o in left], [("security", "--only deps"), ("human", "--only deps")])
        kept, left = M.select(ops, None, 1)
        self.assertEqual([o["kind"] for o in kept], ["security"])
        self.assertEqual([(o["kind"], o["why"]) for o in left], [("deps", "--max-create 1"), ("human", "--max-create 1")])
        kept, left = M.select(ops, ["deps", "human"], 1)
        self.assertEqual(([o["kind"] for o in kept], [o["why"] for o in left]),
                         (["deps"], ["--only deps,human", "--max-create 1"]))
        self.assertEqual(M.select(ops), (ops, []))
        upd, _ = M.plan(Classify().rows(), [existing(60, "deps", "bundle")])
        kept, left = M.select(upd, None, 0)
        self.assertEqual([(o["op"], o["kind"]) for o in kept], [("update", "deps")], "an update is no create")


class DriverHook(unittest.TestCase):
    def test_the_pr_facts_follow_the_issue_not_the_switch(self):
        """mt5 / 1.5.0 M2b-D1 (word_app #2320: an Issue `file --once` made, the switch off → no head or Supersedes
        line): the driver gives prbody the maintenance facts of an Issue with guild:maintenance and the engine's marker
        whatever features.maintenance says; a person's guild:maintenance Issue without the marker, or the marker
        without the label, gets none."""
        import types
        from gxengine import driver
        issue = {"labels": ["guild:maintenance"], "body": M.marker("deps", "bundle") + "\nx\nDependabot: #5\n"}
        for config in ({"features": {"flow": True, "maintenance": True}}, {"features": {"maintenance": True}},
                       {"features": {"flow": True}}, None):
            with self.subTest(config=config):
                self.assertEqual(driver._maintenance_pr(types.SimpleNamespace(config=config, issue_data=issue)),
                                 {"kind": "deps", "supersedes": [5]})
        sec = {"labels": ["guild:maintenance", "type:bug"], "body": M.marker("security", "npm:a") + "\nx\n"}
        self.assertEqual(driver._maintenance_pr(types.SimpleNamespace(config=None, issue_data=sec)),
                         {"kind": "security", "supersedes": []})
        on = {"features": {"flow": True, "maintenance": True}}
        for other in ({"labels": ["guild:maintenance"], "body": "a person's\nDependabot: #5\n"},
                      {"labels": ["guild:ready"], "body": issue["body"]},
                      {"labels": ["guild:maintenance"], "body": "<!-- guild:maintenance kind=odd key=k -->\n"}, None):
            with self.subTest(other=other):
                self.assertIsNone(driver._maintenance_pr(types.SimpleNamespace(config=on, issue_data=other)))
        self.assertFalse(hasattr(driver, "MAINT_SWITCH"), "the driver reads no maintenance switch")

    def test_engine_kind(self):
        """M2b-D1: engine_kind = the label and the marker (issue_kind's label-only `deps` is the share's, not this)."""
        self.assertEqual(M.engine_kind({"labels": ["Guild:Maintenance"], "body": M.marker("human", "list")}), "human")
        self.assertIsNone(M.engine_kind({"labels": ["guild:maintenance"], "body": "a person's"}))
        self.assertEqual(M.issue_kind({"labels": ["guild:maintenance"], "body": "a person's"}), "deps")
        self.assertIsNone(M.engine_kind({"labels": ["guild:ready"], "body": M.marker("deps", "bundle")}))
        self.assertIsNone(M.engine_kind({"labels": ["guild:maintenance"], "body": "x\n" + M.marker("deps", "bundle")}))
        self.assertIsNone(M.engine_kind(None))


# --- engine.py maintenance against a GitHub double ----------------------------------------------------------------

class FakeGh:
    """A github.Gh over a dict world: the default branch's settings, Dependabot alerts (or an HTTP error), the open
    pull requests, Issues and their comments, labels. Every write is kept in `writes`."""

    def __init__(self, config, prs=(), alerts=(), alerts_error=None):
        self.repo, self.owner, self.plugin_root = REPO, "acme", PLUGIN_ROOT
        self.config, self.prs, self.alerts, self.alerts_error = config, list(prs), list(alerts), alerts_error
        self.issues, self.comments, self.labels, self.writes, self.reads = {}, {}, {"type:bug"}, [], 0
        self.next = 100
        self.files = {}                 # 1.5.0 (12-12): other default-branch files (path → text, or an HTTP error)

    def path(self, *parts):
        return "repos/" + self.repo + "/" + "/".join(str(p) for p in parts)

    def api(self, method, path, fields=None, paginate=False):
        key = path[len("repos/" + self.repo + "/"):]
        if method == "GET":
            self.reads += 1
            if key == "contents/.claude/guild/config.json":
                if isinstance(self.config, str):
                    raise github.GhError(self.config, returncode=1, stderr=self.config)
                if self.config is None:
                    raise github.GhError("404", returncode=1, stderr="HTTP 404: Not Found")
                return {"type": "file", "encoding": "base64",
                        "content": base64.b64encode(json.dumps(self.config).encode()).decode()}
            if key.startswith("contents/") and key[len("contents/"):] in self.files:
                got = self.files[key[len("contents/"):]]
                if got.startswith("HTTP "):
                    raise github.GhError(got, returncode=1, stderr=got)
                return {"type": "file", "encoding": "base64", "content": base64.b64encode(got.encode()).decode()}
            if key.startswith("dependabot/alerts"):
                if self.alerts_error:
                    raise github.GhError(self.alerts_error, returncode=1, stderr=self.alerts_error)
                return copy.deepcopy(self.alerts)
            if key.startswith("issues?labels=guild%3Amaintenance&state=open"):
                return [dict(i, labels=[{"name": x} for x in i["labels"]]) for i in self.issues.values()
                        if "guild:maintenance" in i["labels"] and i["state"] == "open"]
            if key.startswith("labels"):
                return [{"name": x} for x in sorted(self.labels)]
            if key.endswith("/comments"):
                return copy.deepcopy(self.comments.get(int(key.split("/")[1]), []))
            raise github.GhError(f"fake: no route {key}", returncode=1, stderr="HTTP 404: Not Found")
        self.writes.append((method, key, copy.deepcopy(fields)))
        if method == "POST" and key == "labels":
            self.labels.add(fields["name"])
            return {"name": fields["name"]}
        if method == "POST" and key == "issues":
            n, self.next = self.next, self.next + 1
            self.issues[n] = {"number": n, "title": fields["title"], "body": fields["body"],
                              "labels": list(fields["labels"]), "state": "open"}
            return {"number": n, "html_url": f"https://github.com/{REPO}/issues/{n}"}
        if method == "PATCH" and key.startswith("issues/"):
            n = int(key.split("/")[1])
            self.issues[n].update(fields)
            return {"number": n}
        if method == "POST" and key.endswith("/comments"):
            n = int(key.split("/")[1])
            c = {"id": 7000 + len(self.writes), "body": fields["body"], "author_association": "OWNER"}
            self.comments.setdefault(n, []).append(c)
            return c
        raise AssertionError(f"unexpected write {method} {key}")

    def call(self, *args, **kw):
        self.reads += 1
        assert args[:2] == ("pr", "list"), args
        return json.dumps(self.prs)


ON = {"format": 1, "registry_hosts": HOSTS, "features": {"flow": True, "maintenance": True}}


class Command(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="gx-maint-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = {"GLD_ENGINE_HOME": self.home, "PATH": os.environ.get("PATH", "")}

    def cli(self, gh, action, as_json=True):
        out = io.StringIO()
        rc = MS.run_cli(argparse.Namespace(action=action, repo=REPO, checkout=None, json=as_json), self.env, out,
                        make_gh=lambda: gh, plugin_root=PLUGIN_ROOT)
        return rc, (json.loads(out.getvalue()) if as_json and rc == 0 else out.getvalue())

    def test_scan_reads_only_and_says_what_file_would_do(self):
        gh = FakeGh(dict(ON, features={}), PRS, ALERTS)
        rc, rep = self.cli(gh, "scan")
        self.assertEqual(rc, 0, rep)
        self.assertEqual(gh.writes, [])
        self.assertEqual(rep["sources"], {"alerts": "ok", "prs": "ok", "lockfiles": "no-checkout"})
        self.assertEqual(rep["left"], [])
        self.assertEqual(rep["plan"], [{"op": "create", "kind": "security", "key": "pub:http", "number": None},
                                       {"op": "create", "kind": "deps", "key": "bundle", "number": None},
                                       {"op": "create", "kind": "human", "key": "list", "number": None}])
        self.assertEqual(rep["dependabot_prs"], [2188, 2190, 2191, 2192, 2193, 2194])
        self.assertLessEqual(rep["reads"], defaults.MAINT_GH_READS)
        with open(os.path.join(pathsmod.maintenance_dir(self.home, REPO), MS.LAST_SCAN), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["counts"], rep["counts"])
        rc, text = self.cli(gh, "scan", as_json=False)
        self.assertIn("security: pub http 1.2.0 -> 1.2.2 (high) [GHSA-aaaa-aaaa-aaaa, PR 2188]", text)

    def test_file_is_switched_off_by_default(self):
        for config in (None, {"format": 1}, {"format": 1, "features": {"maintenance": True}}):
            with self.subTest(config=config):
                gh = FakeGh(config, PRS, ALERTS)
                rc, out = self.cli(gh, "file")
                self.assertEqual(rc, MS.EXIT_REFUSED)
                self.assertTrue(out.startswith("refused: maintenance "), out)
                self.assertEqual(gh.writes, [])

    def test_file_makes_once_then_changes_nothing(self):
        """The first run makes the three Issues (labels made when missing, the marker first, the Dependabot numbers
        in the engine's tail); the same sources again write nothing (determinism) — never a write on a Dependabot
        pull request (MT-8)."""
        gh = FakeGh(ON, PRS, ALERTS)
        rc, rep = self.cli(gh, "file")
        self.assertEqual(rc, 0, rep)
        self.assertEqual([(d["op"], d["kind"], d["status"]) for d in rep["done"]],
                         [("create", "security", "created"), ("create", "deps", "created"),
                          ("create", "human", "created")])
        made = {i["number"]: i for i in gh.issues.values()}
        bundle = made[101]
        self.assertTrue(bundle["body"].startswith(M.marker("deps", "bundle") + "\n"))
        self.assertTrue(bundle["body"].endswith("\nDependabot: #2191, #2194\n"))
        self.assertEqual(sorted(gh.labels), ["guild:maintenance", "guild:ready", "type:bug", "type:feature"])
        self.assertFalse([w for w in gh.writes if w[1].startswith(("pulls", "issues/2188", "issues/2191"))])
        self.assertEqual(MS.ledger(self.home, REPO), {100: "security", 101: "deps", 102: "human"})
        writes = len(gh.writes)
        rc, rep = self.cli(gh, "file")
        self.assertEqual([d["status"] for d in rep["done"]], ["unchanged", "unchanged", "unchanged"])
        self.assertEqual(len(gh.writes), writes, "the same sources write nothing")

    def test_a_new_row_updates_the_bundle_and_a_started_one_is_held(self):
        gh = FakeGh(ON, PRS, ALERTS)
        self.cli(gh, "file")
        gh.prs.append(pr(2195, "Bump provider from 6.0.5 to 6.1.2", "dependabot/pub/provider-6.1.2"))
        rc, rep = self.cli(gh, "file")
        self.assertEqual({d["kind"]: d["status"] for d in rep["done"]}["deps"], "updated")
        self.assertIn("`provider`", gh.issues[101]["body"])
        self.assertTrue(gh.issues[101]["body"].endswith("Dependabot: #2191, #2194, #2195\n"))
        gh.prs.append(dict(pr(901, "deps: bundle", "gld/101"), body="Closes #101"))
        gh.prs.append(pr(2196, "Bump meta from 1.9.0 to 1.9.1", "dependabot/pub/meta-1.9.1"))
        writes = len(gh.writes)
        rc, rep = self.cli(gh, "file")
        self.assertEqual({d["kind"]: d["status"] for d in rep["done"]}["deps"], "held")
        self.assertNotIn("`meta`", gh.issues[101]["body"])
        self.assertEqual(len(gh.writes), writes)

    def test_an_emptied_list_gets_one_comment(self):
        """Nothing left (a person merged the Dependabot pull requests): the bundle and the list get one `[비었음]`
        comment each — a second run adds none; nothing is closed (closing is a person's). A security Issue whose
        alert went away is left as it is."""
        gh = FakeGh(ON, PRS, ALERTS)
        self.cli(gh, "file")
        gh.prs, gh.alerts = [], []
        for _ in range(2):
            rc, rep = self.cli(gh, "file")
            self.assertEqual([(d["kind"], d["status"]) for d in rep["done"]],
                             [("deps", "commented"), ("human", "commented")])
        self.assertEqual({n: len(c) for n, c in gh.comments.items()}, {101: 1, 102: 1})
        self.assertTrue(gh.comments[101][0]["body"].startswith(MS.EMPTY_MARKER + "\n" + M.EMPTY_MARK))
        self.assertEqual([i["state"] for i in gh.issues.values()], ["open"] * 3)

    def test_alerts_unavailable_without_an_audit_is_a_warning(self):
        gh = FakeGh(ON, PRS, ALERTS, alerts_error="HTTP 403: Resource not accessible by integration")
        rc, rep = self.cli(gh, "scan")
        self.assertEqual(rep["sources"]["alerts"], "unavailable")
        self.assertIn("no security source", " ".join(rep["warnings"]))
        self.assertEqual(rep["counts"]["security"], 0)
        gh = FakeGh(ON, PRS, ALERTS, alerts_error="HTTP 502: Bad Gateway")
        rc, out = self.cli(gh, "scan")
        self.assertEqual(rc, MS.EXIT_REFUSED)

    def test_the_dependabot_hint(self):
        """1.5.0 (user decision 12-12): no .github/dependabot.yml (nor .yaml) on the default branch, or alerts that do not
        read → the report's dependabot.hint and one `hint:` line naming GitHub's how-to; a configuration and readable
        alerts → none. A configuration GitHub did not answer for is `unknown` — no hint by itself, never a refusal. The
        scan only reads (it turns nothing on)."""
        cfg = "version: 2\nupdates: []\n"
        cases = (({}, None, {"config": "absent", "alerts": "ok", "hint": True}),
                 ({".github/dependabot.yml": cfg}, None, {"config": "present", "alerts": "ok", "hint": False}),
                 ({".github/dependabot.yaml": cfg}, None, {"config": "present", "alerts": "ok", "hint": False}),
                 ({".github/dependabot.yml": cfg}, "HTTP 403: Resource not accessible by integration",
                  {"config": "present", "alerts": "unavailable", "hint": True}),
                 ({".github/dependabot.yml": "HTTP 502: Bad Gateway"}, None,
                  {"config": "unknown", "alerts": "ok", "hint": False}))
        for files, err, want in cases:
            with self.subTest(files=sorted(files), alerts=err):
                gh = FakeGh(ON, PRS, ALERTS, alerts_error=err)
                gh.files.update(files)
                rc, rep = self.cli(gh, "scan")
                self.assertEqual(rc, 0, rep)
                self.assertEqual(rep["dependabot"], want)
                self.assertEqual(gh.writes, [])
                self.assertLessEqual(rep["reads"], defaults.MAINT_GH_READS)
                rc, text = self.cli(gh, "scan", as_json=False)
                hint = [x for x in text.splitlines() if x.startswith("hint: ")]
                self.assertEqual(hint, [f"hint: {M.DEPENDABOT_HINT}"] if want["hint"] else [])
                if want["hint"]:
                    self.assertIn(defaults.MAINT_DEPENDABOT_DOCS, hint[0])
        self.assertTrue(defaults.MAINT_DEPENDABOT_DOCS.startswith("https://docs.github.com/"))

    def test_the_maintenance_pr_says_the_hint(self):
        """1.5.0 (12-12): the maintenance pull request repeats the hint under its head line when this machine's last
        scan said so (driver._maintenance_pr reads last-scan.json); no scan, or a scan without the hint → the body of
        before."""
        import types
        from gxengine import driver, prbody
        issue = {"labels": ["guild:maintenance"], "body": M.marker("deps", "bundle") + "\nx\nDependabot: #5\n"}
        env = types.SimpleNamespace(config=ON, issue_data=issue, repo=REPO,
                                    paths=types.SimpleNamespace(engine_home=self.home))
        self.assertEqual(driver._maintenance_pr(env), {"kind": "deps", "supersedes": [5]})
        self.cli(FakeGh(ON, PRS, ALERTS), "scan")
        got = driver._maintenance_pr(env)
        self.assertEqual(got, {"kind": "deps", "supersedes": [5], "dependabot_hint": M.DEPENDABOT_HINT_KO})
        lines = prbody._maintenance_lines(got)
        self.assertEqual(lines[-2], M.DEPENDABOT_HINT_KO)
        self.assertIn(defaults.MAINT_DEPENDABOT_DOCS, lines[-2])
        self.assertNotIn(M.DEPENDABOT_HINT_KO, prbody._maintenance_lines({"kind": "deps", "supersedes": [5]}))
        gh = FakeGh(ON, PRS, ALERTS)
        gh.files[".github/dependabot.yml"] = "version: 2\n"
        self.cli(gh, "scan")
        self.assertEqual(driver._maintenance_pr(env), {"kind": "deps", "supersedes": [5]})

    def argv(self, gh, *argv):
        """engine.py maintenance … parsed by the engine's own parser (the new options included)."""
        from gxengine import cli
        args = cli.build_parser().parse_args(["maintenance", *argv, "--repo", REPO])
        out = io.StringIO()
        rc = MS.run_cli(args, self.env, out, make_gh=lambda: gh, plugin_root=PLUGIN_ROOT)
        return rc, (json.loads(out.getvalue()) if args.json and rc == 0 else out.getvalue())

    def once_lines(self):
        path = os.path.join(pathsmod.maintenance_dir(self.home, REPO), MS.ONCE_LOG)
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            return [json.loads(x) for x in f]

    def test_once_runs_one_time_with_the_switch_off(self):
        """M2m-D1 (design MT-9: the measured run before a repository turns the switch on): switch off → refused,
        naming --once; `file --once` files the (narrowed) plan, the report and the text say the switch is off and
        once.jsonl keeps the run; the switch stays off — the next plain `file` is refused again."""
        off = dict(ON, features={"flow": True})
        gh = FakeGh(off, PRS, ALERTS)
        rc, out = self.argv(gh, "file", "--json")
        self.assertEqual(rc, MS.EXIT_REFUSED)
        self.assertIn("maintenance are switched off", out)
        self.assertIn("`maintenance file --once`", out)
        self.assertEqual((gh.writes, self.once_lines()), ([], []))
        rc, rep = self.argv(gh, "file", "--once", "--only", "deps", "--max-create", "1", "--json")
        self.assertEqual(rc, 0, rep)
        self.assertEqual(rep["switch"], {"on": False, "once": True,
                                         "why": "maintenance are switched off for this repository (features.maintenance"
                                                " in .claude/guild/config.json)"})
        self.assertEqual([(d["kind"], d["status"]) for d in rep["done"]], [("deps", "created")])
        self.assertEqual([(x["kind"], x["why"]) for x in rep["left"]],
                         [("security", "--only deps"), ("human", "--only deps")])
        self.assertEqual([i["title"] for i in gh.issues.values()], ["deps: 의존성 갱신 묶음 (patch·minor)"])
        self.assertEqual(MS.ledger(self.home, REPO), {100: "deps"})
        lines = self.once_lines()
        self.assertEqual(len(lines), 1)
        self.assertEqual((lines[0]["only"], lines[0]["max_create"], [d["number"] for d in lines[0]["done"]]),
                         (["deps"], 1, [100]))
        rc, out = self.argv(gh, "file", "--json")
        self.assertEqual(rc, MS.EXIT_REFUSED, "the switch stays off")
        rc, text = self.argv(gh, "file", "--once", "--only", "deps")
        self.assertIn("switch: off — one run on a person's call (--once)", text)
        self.assertIn("not this call: create security pub:http (--only deps)", text)
        self.assertEqual(len(self.once_lines()), 2)

    def test_once_with_the_switch_on_or_unreadable_settings(self):
        gh = FakeGh(ON, PRS, ALERTS)
        rc, rep = self.argv(gh, "file", "--once", "--json")
        self.assertEqual((rc, rep["switch"]), (0, {"on": True, "once": False, "why": None}))
        self.assertEqual(self.once_lines(), [], "with the switch on --once changes nothing")
        gh = FakeGh("HTTP 502: Bad Gateway", PRS, ALERTS)
        rc, out = self.argv(gh, "file", "--once", "--json")
        self.assertEqual(rc, MS.EXIT_REFUSED)
        self.assertIn("settings were not read", out)
        self.assertEqual(gh.writes, [])

    def test_scan_shows_the_narrowed_plan(self):
        """M2m-D2: scan takes --only / --max-create and shows what such a file would do; it still writes nothing."""
        gh = FakeGh(ON, PRS, ALERTS)
        rc, rep = self.argv(gh, "scan", "--max-create", "2", "--json")
        self.assertEqual([(p["op"], p["kind"]) for p in rep["plan"]], [("create", "security"), ("create", "deps")])
        self.assertEqual(rep["left"], [{"op": "create", "kind": "human", "key": "list", "number": None,
                                        "why": "--max-create 2"}])
        self.assertEqual(gh.writes, [])
        rc, rep = self.argv(gh, "file", "--max-create", "2", "--json")
        self.assertEqual([d["kind"] for d in rep["done"]], ["security", "deps"])
        rc, rep = self.argv(gh, "file", "--json")
        self.assertEqual([(d["kind"], d["status"]) for d in rep["done"]],
                         [("security", "unchanged"), ("deps", "unchanged"), ("human", "created")],
                         "a left create is planned again by the next call")

    def test_the_checkout_lockfile_gives_the_installed_versions(self):
        """M3-D1 end to end: alerts only (no pull request), `--checkout` → the default line's pnpm-lock.yaml (git's
        object — a different working file does not count) gives the currents: the majors go to the person's list, the
        patch to the bundle; without --checkout they are unknown — a warning, never the bundle."""
        import subprocess
        repo = os.path.join(self.tmp, "app")
        os.makedirs(repo)
        env = dict(self.env, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@x", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@x", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                   **NO_MAINTENANCE_ENV)

        def git(*a):
            subprocess.run(["git", *a], cwd=repo, env=env, check=True, capture_output=True)
        git("init", "-q", "-b", "main")
        with open(os.path.join(repo, "pnpm-lock.yaml"), "w", encoding="utf-8") as f:
            f.write(PNPM6)
        git("add", "pnpm-lock.yaml")
        git("commit", "-q", "-m", "lock")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        with open(os.path.join(repo, "pnpm-lock.yaml"), "w", encoding="utf-8") as f:
            f.write("packages:\n  /glob@14.0.6:\n")
        on = dict(ON, registry_hosts=NPM_HOSTS)
        gh = FakeGh(on, [], ALERTS_ONLY)
        rc, rep = self.argv(gh, "scan", "--checkout", repo, "--json")
        self.assertEqual(rc, 0, rep)
        self.assertEqual(rep["sources"]["lockfiles"], "ok")
        got = {r["package"]: (r["row"], r["current"]) for r in rep["rows"]}
        self.assertEqual(got, {"cross-spawn": ("security", "7.0.6"), "zod": ("security", "3.25.76"),
                               "semver": ("deps", "7.5.0"), "css-what": ("major", "7.0.0"), "glob": ("major", "7.2.3"),
                               "minimatch": ("major", "9.0.9")})
        self.assertFalse([w for w in rep["warnings"] if "no installed version" in w])
        rc, rep = self.argv(gh, "scan", "--json")
        self.assertEqual(rep["sources"]["lockfiles"], "no-checkout")
        self.assertEqual(rep["counts"]["deps"], 0)
        self.assertIn("no installed version of npm:css-what, npm:glob, npm:minimatch, npm:semver (lockfiles: "
                      "no-checkout) — a person's row, never the bundle; --checkout reads the default line's lockfile",
                      rep["warnings"])
        self.assertEqual(gh.writes, [])

    def test_a_linked_worktree_checkout_reads_the_lockfile_too(self):
        """1.5.1 MS-D1: `--checkout` a linked worktree (its `.git` is a gitfile, not the git dir) reads the default
        line's lockfile through the repository's common dir — not `unreadable` with every installed version unknown."""
        import subprocess
        repo = os.path.join(self.tmp, "app")
        os.makedirs(repo)
        env = dict(self.env, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@x", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@x", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                   **NO_MAINTENANCE_ENV)

        def git(*a):
            subprocess.run(["git", *a], cwd=repo, env=env, check=True, capture_output=True)
        git("init", "-q", "-b", "main")
        with open(os.path.join(repo, "pnpm-lock.yaml"), "w", encoding="utf-8") as f:
            f.write(PNPM6)
        git("add", "pnpm-lock.yaml")
        git("commit", "-q", "-m", "lock")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        linked = os.path.join(self.tmp, "app-linked")
        git("worktree", "add", "-q", "--detach", linked, "HEAD")
        self.assertTrue(os.path.isfile(os.path.join(linked, ".git")), "a linked worktree's .git is a file")
        locks, status = MS.read_locks(linked, [("", "npm")], env)
        self.assertEqual(status, "ok")
        self.assertEqual(locks[("", "npm")].get("semver"), ["7.5.0"])
        gh = FakeGh(dict(ON, registry_hosts=NPM_HOSTS), [], ALERTS_ONLY)
        rc, rep = self.argv(gh, "scan", "--checkout", linked, "--json")
        self.assertEqual(rc, 0, rep)
        self.assertEqual(rep["sources"]["lockfiles"], "ok")
        self.assertEqual({r["package"]: r["current"] for r in rep["rows"]}["glob"], "7.2.3")

    def test_the_collector_output(self):
        """A command's log may have lines before its JSON; the first object or array is read."""
        self.assertEqual(MS.json_in('srt: start\n{"a": {"current": "1"}}\ntrailer'), {"a": {"current": "1"}})
        self.assertIsNone(MS.json_in("no json { here"))
        self.assertEqual(MS.hosts({"registry_hosts": ["b", "a"], "sandbox_exceptions": {"allow_hosts": ["c", "a"]}}),
                         ["a", "b", "c"])

    def test_the_document_names_every_call_and_argument(self):
        """mt6: commands/engine/maintenance.md — its calls parse (test_flow_cli.Documents' way), every action and
        option is named."""
        import re
        from gxengine import cli
        with open(os.path.join(os.path.dirname(ENGINE), "commands", "engine", "maintenance.md"), encoding="utf-8") as f:
            text = f.read()
        fill = {"OWNER/REPO": REPO, "REPO_ROOT": "/x"}
        seen = set()
        for m in re.finditer(r"^python3 -I <<SKILL_DIR>>/engine/engine\.py (.+)$", text, re.M):
            args = cli.build_parser().parse_args([fill.get(a, a) for a in m.group(1).split()])
            seen.add(args.action)
        sub = cli.build_parser()._subparsers._group_actions[0].choices["maintenance"]._subparsers._group_actions[0]
        self.assertEqual(seen, set(sub.choices))
        for name, parser in sub.choices.items():
            self.assertIn(f"maintenance {name}", text)
            for a in parser._actions:
                for o in a.option_strings:
                    if o.startswith("--") and o != "--help":
                        self.assertIn(o, text, (name, o))

    def test_the_cli_parses(self):
        import contextlib
        from gxengine import cli
        for action in ("scan", "file"):
            ns = cli.build_parser().parse_args(["maintenance", action, "--repo", REPO, "--checkout", "/x", "--json"])
            self.assertEqual((ns.command, ns.action, ns.checkout, ns.json), ("maintenance", action, "/x", True))
            ns = cli.build_parser().parse_args(["maintenance", action, "--repo", REPO, "--only", "deps", "--only",
                                                "human", "--max-create", "0"])
            self.assertEqual((ns.only, ns.max_create), (["deps", "human"], 0))
        self.assertTrue(cli.build_parser().parse_args(["maintenance", "file", "--repo", REPO, "--once"]).once)
        for bad in (["scan", "--once"], ["file", "--only", "bundle"], ["file", "--max-create", "-1"],
                    ["file", "--max-create", "x"]):
            with self.subTest(bad=bad), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli.build_parser().parse_args(["maintenance", *bad, "--repo", REPO])


if __name__ == "__main__":
    unittest.main()
