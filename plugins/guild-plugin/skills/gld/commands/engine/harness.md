# HARNESS — the engine writes what `/gld init` and `/gld update` put under `.claude/` (`engine.py harness`, 1.4.2)

Claude Code protects `.claude/` and the git hooks folder: a Write, Edit, `mkdir`, `cp` or `chmod` there waits for a
person, and a run nobody answers (`claude -p`, a flow, an unattended update) is refused it — no allow rule and no hook
pre-approves it. So `init` and `update` never write those paths with a tool of their own: they call these commands,
the same in a conversation and without one. **Each writing command is a dry run unless `--apply`**, and the dry run
lists exactly what `--apply` writes — that list is what a person (or an operator note's "apply") confirms (INV1).

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py harness stage --repo-dir REPO_ROOT
python3 -I <<SKILL_DIR>>/engine/engine.py harness put --repo-dir REPO_ROOT --mode init --stage STAGE
python3 -I <<SKILL_DIR>>/engine/engine.py harness put --repo-dir REPO_ROOT --mode init --stage STAGE --apply
python3 -I <<SKILL_DIR>>/engine/engine.py harness install --repo-dir REPO_ROOT --mode init
python3 -I <<SKILL_DIR>>/engine/engine.py harness install --repo-dir REPO_ROOT --mode update --only hook --apply
python3 -I <<SKILL_DIR>>/engine/engine.py harness install --repo-dir REPO_ROOT --mode update --no-vrt --apply
python3 -I <<SKILL_DIR>>/engine/engine.py harness version --repo-dir REPO_ROOT --apply
```

| Command | Arguments | What it writes |
|---|---|---|
| `harness stage` | `[--repo-dir DIR]` `[--json]` | nothing in the repository: a fresh folder `/tmp/gld-harness-…/` (no `.claude` in its path — that part of a path alone makes a write a protected one). Write the files you composed there with the Write tool **only** — no Bash `cp`/`mv`/`mkdir` into it (Claude Code asks before a Bash write outside the repository, and a run nobody answers refuses it) and no file of your own beside them (a helper script, a working copy: `put` refuses a file off its list) — laid out as `agents/<role>.md` and `guild/<path>` |
| `harness put` | `--mode init\|update` `--stage DIR` `[--repo-dir DIR]` `[--apply]` `[--json]` | the staged files at `.claude/<rel>` — `agents/tester.md` → `.claude/agents/tester.md`, `guild/harness.json` → `.claude/guild/harness.json`. **Every file must be on the list below and pass its check, or nothing is written** (exit 4, each refusal named). A staged file equal to the repository's is `keep` — putting the same stage twice writes nothing |
| `harness install` | `--mode init\|update` `[--only PART …]` `[--overwrite-gate]` `[--vrt CMD \| --no-vrt]` `[--repo-dir DIR]` `[--apply]` `[--json]` | the central artifacts, their content from this plugin's files only (the parts below). `--only` picks parts (a part the person declined is left out). Each part's line says `write` · `update` · `merge` · `add` · `move` (written with `--apply`), `keep` (as it is), `skip` (n/a — a counter, does not hold the version) or `held` (a person decides first — holds the version) |
| `harness version` | `[--repo-dir DIR]` `[--apply]` `[--json]` | `harness.json` `version` → this plugin's version, the one line. **Refused while `install --mode update` would still write something or holds something** — a partial update keeps the old version (`update.md` step 2 `Config`) — and refused downward |

**Said, never written (1.5.14 N11).** `engine.py preflight --repo OWNER/REPO --checkout DIR [--local]` reads the same
`install --mode update --only hook` plan without applying it and harness.json's `version` against this plugin's, and
says a missing (or outdated, or held) hook and a version gap as `warn` lines with the fix — `/gld update` (which runs
the `--only hook --apply` line above), or a plugin update when the harness is the newer one. `/gld status` and the
start of `/gld dev`, `/gld resume` and `/gld flow run` call it; nothing is installed from there.

**`put` — the closed list** (anything else under `.claude/` or `.git/` is refused):

| Stage | `--mode init` | `--mode update` |
|---|---|---|
| `agents/<role>.md` (a role with a template in `templates/agents/`) | only a role file that does not exist; frontmatter `name` = the template's; each persona marker once, in order, `persona:start` below the frontmatter and the one H1; no `{{` | only an existing one, and everything down to the `persona:end` line unchanged — the local part only (e.g. the `commands.vrt` line in 프로젝트 특화) |
| `guild/harness.json` | only when there is none; a JSON object of `version` (this plugin's) · `language` · `roles` · `commands` (each a simple command) · `automation` · `sprint` — no other key (H13) | refused — `install` (keys) and `version` |
| `guild/gates/rules/secrets.md`, `verification.md` | only when there is none | overwritten — only while the repository's gate script is this plugin's (the declaration never runs ahead of the script) |
| `guild/gates/rules/boundaries.md`, `guild/gates/dismissed.md`, `guild/evolution-log.md` | only when there is none | refused (local) |
| `guild/knowledge/**.md` | the first seed only: no `knowledge/index.md` yet, a file that does not exist | refused (local — `/gld evolve`) |
| `guild/readiness-report.md` | written | refused (`/gld audit`) |
| `guild/roles/<role>.md` (a role with a plugin profile, 1.5.7 D) | only one that does not exist (`init profiles` writes them) | written. A profile (`---json` head) must parse, and only its `model` · `session_budget_usd` · `instructions` and its text may differ from the plugin profile — `class`, `tools`, `writes`, `judgment` stay the plugin's. A text without the head only at the path the plugin profile's `instructions` names (`leader`, `auditor`, `requirements-engineer`); no `{{` |
| `guild/config.json` (1.5.7 D) | only over an existing file | only over an existing file (P2.9 `init write` makes it), valid settings, and **every key but `pr_title` and `source` exactly as committed** — a key that decides what runs or what is checked, protected, let out or allowed (`commands`, `path_rules`, `features`, `outside_checks`, `quarantine`, `sandbox_exceptions`, `registry_hosts`, `followups_dry_run`, `allowed_models` …) is refused: `init write`, or a person's own edit and merge |

Never written by any of these: `procedures/` (the engine settings — `init write`; `install`'s `procedures` part only merges the plugin's new edition into an existing copy), `gates/scripts/local/` (the repository's gate extensions), `contracts/`, `overlay/`, `memory/`, an existing
knowledge fact, a role file without a template (hired).

**`install` — the parts** (`--mode init`: gate · skeleton · gitignore · settings · hook; `--mode update`: gate ·
gitignore · settings · hook · harness-keys · personas · procedures · role-texts):

| Part | Writes | Held / skipped when |
|---|---|---|
| `gate` | `.claude/guild/gates/scripts/gate_precommit.py` = the plugin's | held: the repository's copy carries a local extension (a `check_*` the plugin's lacks with no `gates/scripts/local/*.py`, or a rule file other than secrets / verification / boundaries that no local module names) — move it to `gates/scripts/local/<name>.py`, then `--overwrite-gate` |
| `skeleton` | `gates/findings.json` (`{ "open": [] }`), `overlay/.gitkeep`, `memory/.gitkeep` — only missing ones | — |
| `gitignore` | `.claude/guild/.gitignore` — the missing lines only | — |
| `settings` | `.claude/settings.json` — the template's `permissions` (allow / ask / deny) and `PreToolUse` hooks unioned in (a hook by matcher + command), every other key and entry kept; init also adds `Bash(<bin>:*)` for each first word of `harness.json` `commands.test` / `lint` / `typecheck` / `build` (put `harness.json` first) | held: the file is no JSON object |
| `hook` | the pre-commit hook `git rev-parse --git-path hooks/pre-commit` names = the plugin's shim, executable; a hand-written hook moves to `pre-commit.local` (still runs first); a hook manager's config that runs the retired channel's gate is pointed at this one | held: a hook manager (lefthook, husky, pre-commit …) with no Guild command registered — register it as `init.md` P2 step 2b shows (a person confirms the diff), then run again |
| `harness-keys` | `harness.json` keys init writes that are missing (`automation.evolve_nudge`, `sprint.*`), `commands.vrt` from `--vrt CMD` / `--no-vrt` (null) — existing values (`null` too) are local | held: `commands.vrt` absent and neither flag given |
| `personas` | for each role of `harness.json` `roles` with a template: frontmatter `name` (every language) and `description` (`language: ko`), and with `ko` the region between `persona:start` and `persona:end` = the template's. Checked before (`persona_migrate.py` pre-write) and on the written text (post-write, nothing below `persona:end` changed) — a file that fails is not written | skip (a counter, never held): local-only · no role file · pre-run dirty (`git status`) · broken fence · migration pending · hired · marker anomaly · a pre-write `FAIL:` (named) |
| `procedures` | 1.5.14 U (D2): each `.claude/guild/procedures/<name>.yaml` (`.json` when there is no `.yaml` — the file the engine reads) merged from the plugin edition its `version` names into the plugin's current one (`procmerge` — both without the `run` steps the settings lack, as `init write`): a copy value is replaced or removed only where it equals that edition's, the repository's own steps and changes kept, the plugin's new steps put after the step they follow, a step the copy does not have left out (named when the plugin changed it), `version` → the current edition. The merged copy must pass the engine's template check | held: a conflict (a step changed on both sides, a step the plugin removed that the copy changed, a plugin reorder the copy does not share, a new step with no place or running a command a step of the copy already runs) or a merged copy the check refuses — nothing written; a person merges it by hand and sets `version`. skip (reported only, never held): no settings · not JSON · no plugin template of that name (the repository's own) · a `version` the plugin never shipped · a copy that already fails the check |
| `role-texts` | 1.5.14 U: `.claude/guild/roles/<role>.md` of the plugin text roles (leader · auditor · requirements-engineer — the text `init write` copies): the region between `persona:start` and `persona:end` = the plugin's, only when the copy's region is one the plugin shipped (`data/template-history`); everything outside it kept | skip (reported only, never held): the region was changed here · no single marker pair · a profile head naming another text file. Line ends and a profile head in the same file are kept. No file → no line (the engine reads the plugin's text) |

- **Atomic**: every check runs before the first write; a write that fails puts back what was written before it (exit 4).
- **Exit codes**: 0 the report (a held part is in it, not an error); 4 refused — nothing written (`refused: …`, or a
  `put` whose list names each refused file); 2 bad arguments.
- `--json`: `{command, mode, top, applied, changes: [{part, path, action, line}], held: [...], notes: [...]}` (`put`:
  `stage`, and `refused` when it refused; `version`: `old`, `new`).
