# MAINTENANCE — the flow's maintenance slot (`engine.py maintenance`, 1.5.0 item 2)

**Security alerts and dependency updates as ordinary Issues of the flow — no new stage, no new template.** A fixed
collector (no LLM, cost 0) reads the repository's sources, decides by code what goes where
(`gxengine/maintenance.py`) and, with `features.maintenance` on, files `guild:maintenance` Issues that come into the
flow like any Ready Issue (`commands/engine/flow.md` 「The maintenance slot」). `scan` only reads.

> **Bash**: one command per Bash call. **Never** read `~/.gld/records/` into the conversation.
> **Output language**: `config.language`; machine tokens stay as they are.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py maintenance scan --repo OWNER/REPO
python3 -I <<SKILL_DIR>>/engine/engine.py maintenance scan --repo OWNER/REPO --checkout REPO_ROOT --json
python3 -I <<SKILL_DIR>>/engine/engine.py maintenance file --repo OWNER/REPO --checkout REPO_ROOT --json
python3 -I <<SKILL_DIR>>/engine/engine.py maintenance scan --repo OWNER/REPO --checkout REPO_ROOT --only deps --json
python3 -I <<SKILL_DIR>>/engine/engine.py maintenance file --repo OWNER/REPO --checkout REPO_ROOT --once --only deps --max-create 1 --json
```

| Action | Options | What it does | Exit |
|---|---|---|---|
| `maintenance scan` | `--repo` (required) · `--checkout DIR` · `--only KIND` · `--max-create N` · `--json` | Read only, no switch: the sources below, the rows, and what `file` would do with the same options (`plan`: create / update / hold / empty; `left`: what the options leave, each with why). Writes only `<engine home>/records/<owner>/<repo>/maintenance/last-scan.json` | 0 · 4 refused (GitHub did not answer, more than 20 reads) · 2 usage |
| `maintenance file` | `--repo` (required) · `--checkout DIR` · `--only KIND` · `--max-create N` · `--once` · `--json` | `features.maintenance` on the default branch's settings (it requires `flow`; off: refused, nothing written — unless `--once`, below): the scan, then the Issues of its plan (below); the Issues it saw go to `maintenance/issues.json` (the flow's share reads it). The report's `switch` = `{on, once, why}` | 0 · 4 refused · 2 usage |

**One run before the switch** (`file --once`, 1.5.0 M2m-D1): a repository turns `features.maintenance` on after one
measured run (design MT-9: one dependency Issue taken through `/gld dev` — does the lockfile update inside the
sandbox), and the switch is read only from the default branch's settings — so a person may call `file --once` while
the switch is off: that one call files what its plan (and `--only` / `--max-create`) says, the report's `switch` says
`{on: false, once: true, why}`, the text a `switch: off — one run on a person's call` line, and each such run adds one
line to `<engine home>/records/<owner>/<repo>/maintenance/once.jsonl` (at, why, only, max_create, done, left). It
turns nothing on: the flow still calls `file` only with the switch on and never passes `--once`, and with the switch
off a running flow (`features.flow`) does not start an Issue made this way (skip `maintenance-off`, 1.5.0 M2b-D1) — a
person runs it with `/gld dev`. What the Issue is follows its label and first line, not the switch: its pull request
gets the same head and `Supersedes` lines as one made with the switch on. Settings that do not read are refused with
`--once` too. With the switch on `--once` changes nothing.

**Narrowing** (`--only`, `--max-create`, 1.5.0 M2m-D2): `--only security|deps|human` (repeatable) keeps the plan's
operations of those kinds (create, update, hold, empty); `--max-create N` makes at most N new Issues in the plan's
order (security, the bundle, the person's list; updates are not counted). The rest is the report's `left` (and a
`not this call:` text line) — nothing of it is kept: the next call plans again from the sources and the open Issues.
`scan` takes the same two options to show first what such a `file` would do.

**Sources** (each optional): GitHub's Dependabot alerts (`dependabot/alerts?state=open`; 403 / 404 — no permission,
alerts off — is `unavailable`, and without `commands.audit` there is no security source: a warning) · the open
pull requests (one `gh pr list`: the Dependabot ones by their head `dependabot/<ecosystem>/…`, the versions from the
title `Bump X from A to B` or a grouped one's ``Updates `X` from A to B`` lines; the others only say which maintenance
Issue an open pull request closes) · with `--checkout` and the default branch's `commands.audit` / `commands.outdated`
(the repository's settings name them — `init` never writes them): those commands once each on a fresh worktree of the
default line, run as the base check runs a command (srt, the repository's `registry_hosts`, `setup` first, the
heavy-run lock), their JSON read (npm / pnpm `audit --json`; npm / pnpm `outdated --json`, `dart` / `flutter pub
outdated --json` — direct and dev packages). The base check never runs these two names. GitHub reads: at most 20.

**Installed versions** (1.5.0 M3-D1): a Dependabot alert carries no installed version, nor does npm 7+'s `audit
--json`. With `--checkout`, such an item takes the lowest installed version of its package that is inside the alert's
vulnerable range (no range: the lowest installed) from the lockfile of its manifest's folder on the default line
(`pnpm-lock.yaml`, `package-lock.json`, `npm-shrinkwrap.json`, `yarn.lock` for npm; `pubspec.lock` for pub; git's
object, never the working files) — the report's `sources.lockfiles` is `ok` / `none` / `no-default-line` /
`unreadable`, or `no-checkout`. An npm 6 / pnpm audit advisory found at several versions takes its lowest (the update
must reach every copy). An item whose installed version stays unknown is never a bundle row: it is an `unparsed` row of
the person's list (why: 설치 버전 모름 — major 일 수 있음) and a warning names it.

**Dependabot hint** (1.5.0): when the default branch has no `.github/dependabot.yml` (or `.yaml`), or the
Dependabot alerts above are `unavailable`, `scan` / `file` print one `hint:` line — turn Dependabot on to get GitHub's
security alerts and update pull requests, with how: https://docs.github.com/en/code-security/getting-started/dependabot-quickstart-guide
— and the report's `dependabot` says `{config: present|absent|unknown, alerts, hint}` (last-scan.json keeps it; the
maintenance Issue's pull request repeats the line under its head line). Turning it on is a person's repository
setting: the engine never does it. A configuration GitHub did not answer for is `unknown` and gives no hint by itself.

**Rows** (one package, one ecosystem):

| Row | When | Where it goes |
|---|---|---|
| `security` | an alert of severity `high` / `critical` with a fixed version, its ecosystem reachable | one Issue per package: `guild:maintenance` · `type:bug` · `guild:ready`; the flow's rank `security` (before every new start, outside the share). At most 3 open — more stay rows of the person's list |
| `deps` | a patch / minor update (a `low` / `moderate` alert's fixed version too) | the one rolling dependency Issue: `guild:maintenance` · `type:feature` · `guild:ready`, at most 20 rows (more wait for the next bundle); the flow starts it within 2 of the last 10 new starts (`share-full`) |
| `major` | a major update (0.x: a minor one too) from the installed version | the person's list (a `security` row whose fix is a major update stays a security Issue; its body says the major update and that the parent package may have to change — `major-dependency-upgrade`) |
| `outside` | the ecosystem's registry is not in `registry_hosts` / `sandbox_exceptions.allow_hosts` (e.g. gradle, bundler, github-actions) — the engine's session cannot fetch it; CocoaPods always (it asks DNS itself — `cdn.cocoapods.org` in the hosts does not help, 1.5.0 M2b-D2) | the person's list |
| `no-fix` | a `high` / `critical` alert without a fixed version | the person's list |
| `unparsed` | versions that do not read, or an update whose installed version is not known (above) | the person's list |

The person's list is one Issue (`guild:maintenance` · `type:feature`, **no** `guild:ready`): a person who wants the
engine to do one of its rows narrows the Issue to it and adds `guild:ready` (it then starts within the dependency
share). Never `type:chore` — the flow and sprint plan leave that label out.

**The Issues** — deterministic bodies, the first line `<!-- guild:maintenance kind=<security|deps|human> key=<…> -->`
(an Issue that has it is found, never made twice), a table (package · ecosystem · current · target · source), a draft
of acceptance criteria (the target versions, the existing tests / lint / build green, only the manifest and lockfile
plus the fixes of broken APIs; a bundle with a `pub` row adds that an iOS `Podfile.lock` update — `pod install` — is a
person's, CocoaPods not running in the sandbox, 1.5.0 M2b-D2) the Issue's analyze refines, and the engine's line
`Dependabot: #a, #b` of the pull requests it covers. A later `file` rewrites a body whose rows changed — unless the Issue's work started (an engine
state on this machine, or an open pull request that closes it): then it is held and new rows wait. A list with no row
left gets one `[비었음]` comment; closing it is a person's.

**Dependabot's pull requests**: the engine writes nothing on them (no comment, no close, no rebase). The maintenance
Issue's pull request says it on top (`**유지보수 PR — …**` and `Supersedes: Dependabot #a, #b` — an Issue with
`guild:maintenance` and the engine's first line, the switch on or off; a person's `guild:maintenance` Issue without
that line gets neither); once it is merged,
Dependabot sees the version on the default branch and closes its own. A person who merges a Dependabot pull request
directly takes its row out at the next collection. Open Dependabot pull requests never count against the flow's
`--max-open-prs`.

**A dependency PR and the irreversible rules**: a manifest a repository marks `human-executed` (jli's `package.json`)
gives the PR the `guild:irreversible` label and one line — the run goes on (notify, never a stop); the PR's head line
says it is expected. A lockfile no rule names is `NO_RULE` in the disclosure; putting it beside its manifest is a
settings pull request of the repository (a person's decision).
