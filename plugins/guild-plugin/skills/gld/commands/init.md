# INIT

**One-time bootstrap + onboarding.** Sets up Guild's harness in the current repo, makes the **engine settings** with the human (P2.9), and drafts standards. Goal: build the environment where Guild works best. Growth is `evolve` (later); structural upgrades are `update` (later). `init` is NOT a growth path — re-running reports "already initialized."

`$1` = language for interviews/standards/labels display: `ko`/`korean`/`한국어` → Korean, `ja`/`japanese`/`日本語` → Japanese, `en`/`english`/empty → English (default). This is stored in `harness.json` `language`.

> **Bash**: simple calls only (`<<SKILL_DIR>>/commands/atoms/_bash_rules.md`). Codebase discovery via Grep/Glob/Read. All comment/file bodies via the Write tool.

---

## Output conventions (apply to EVERY generated file)

These govern every file init writes — role agents, standards, CLAUDE.md, config. **Check all four before writing each file.**

1. **Language = config `language` (`$1`).** Every human-readable string — prose, headings, frontmatter `description`, list items, table cells — MUST be in the target language. The templates are written in **Korean as the reference**:
   - `ko` → use the template's language as-is (just fill placeholders).
   - `ja` / `en` → **translate all human-readable text** (headings, prose, frontmatter `description`) into that language.
   - Keep **unchanged** regardless of language: frontmatter keys (`name`; a role template has no `model` — the engine's model is the role profile's, P2 step 2), YAML/JSON structure, markers (`<!-- guild:* -->`, `<!-- guild:start -->`/`<!-- guild:end -->`, and the persona pair `<!-- guild:persona:start -->`/`<!-- guild:persona:end -->` plus `<!-- guild:persona:habits -->`), file paths, and commands/code.
   - **CLAUDE.md is included in this rule** — it must be in the config language, never English-by-default.
2. **No raw placeholders.** Never leave a literal `{{TOKEN}}` in a generated file. Fill it from scans/interview; if genuinely unknown, replace with an explicit localized note — e.g. `(미정 — 추후 확정)` (ko) / `(TBD)` (en). **Before writing each file, scan the rendered text for `{{` / `}}` and resolve any remaining.**
3. **Strip authoring hints.** Remove all template instruction scaffolding from the final file: guidance HTML comments (`<!-- init: … -->`, `<!-- 이 프로젝트가 … -->`) and `←`-style inline notes. Keep only real content markers (`guild:*`, `guild:start`/`end`, `guild:persona:start`/`end`/`habits`).
4. **Well-formed Markdown.** Structure enumerations as short bullets or **nested sub-bullets** (`  - `) — do NOT cram a long parenthetical list (e.g. "화면(a, b, c … 등 20개)") into one run-on bullet. One idea per line. Headings stay clean and localized (no bracketed English tags like `[PROJECT SPECIALIZATION]` in a Korean file).

---

## P0 — Preflight

1. Check for an existing install (its own Bash call):
   ```bash
   ls .claude/guild/harness.json
   ```
2. **If it exists** → Guild is already initialized. Report: "Guild is already initialized in this repo. Use `/gld update` to adopt central improvements, or edit `.claude/guild/harness.json` / `docs/standards/` directly." Then look at the engine settings (`ls .claude/guild/config.json`): absent → offer **P2.9 alone** (its draft and answers are resumed); present → `init migrate --json` (P0b step 1): `state: migrated` (a 0.98.x install moved here, its old config.json not yet replaced) → offer **P2.9 alone**; otherwise P2.9 step 0 only (`init propose --compare`, nothing is written). **Stop.** (Do not re-scan or overwrite.)
3. **If absent** → `ls .claude/guild/config.json .claude/guild-exp/config.json` (its own Bash call): present → a 0.98.x Guild may have set this folder up — do **P0b** (after P2.9 below) first (the second path alone too: the retired development channel's engine settings, which P0b carries over); neither → proceed to P1. <!-- old-channel: its settings folder, which init migrate carries over (C12) -->
4. Verify this is a GitHub repo (needed for the dev flow's state model):
   ```bash
   gh repo view --json nameWithOwner -q .nameWithOwner
   ```
   Observe the literal `<owner>/<repo>`. If it fails → look at the remotes, its own Bash call `git remote -v` (`update.md` step 0a runs the same test; keep the two in step). **No remote URL on a GitHub host** (no remote, or only others; a GitHub host is `github.com` in any URL form, or a GitHub Enterprise host `gh auth status` lists) → **no GitHub repository**: warn that Guild's development flow requires a GitHub repo; ask whether to continue with harness-only setup (agents + standards, no labels). Default: continue. The GitHub steps — labels (P2 step 7), P2.9, Issue registration (P3.5) — are then **`n/a`, not missing**: P4 does not call init partial for them; engine commands that take `--repo` get `local/<folder name>`. **A remote on a GitHub host** → **GitHub unreadable** (auth, network, permission, `gh` not installed): the repository exists and this run cannot see it. Show the `gh` error and say that `gh auth status` is the first thing to fix; continuing harness-only leaves those GitHub steps **not done** — P4 reports init as **partial** and names them. Unsure which → unreadable.

---

## P1 — Repo analysis (parallel scans)

Spawn the six `scan_repo.md` scans **in parallel** (one Agent tool call each, in a single message). Each is Haiku-tier, read-only, and returns a compact `>>> RESULT <<<` JSON summary.

For each scan, spawn with the Agent tool:
- `subagent_type`: `general-purpose`
- `model`: `haiku` for scans 1–5 (mechanical) · **`sonnet` for scan 6 hotspot** (analytical — it ranks frequencies across many commits by reading, since pipes are forbidden)
- `description`: `<name>-scan`
- `prompt`:
  > Read `<<SKILL_DIR>>/commands/atoms/scan_repo.md` and execute **Section <N> — <name>-scan** only. Return exactly one `>>> RESULT <<<` line followed by the findings JSON.

The six: (1) stack, (2) command, (3) convention, (4) structure, (5) existing, (6) **hotspot** (git-history bug/churn/co-change — the evidence-driven answer to "what's fragile?", so the interview never has to ask it).

Collect the six findings objects. These feed P1.5 and P2. Feed hotspot findings into every role's "주의(핫스팟·함정)" section and the P3.5 readiness audit. If a scan returns partial/null findings, proceed — init must not block on incomplete analysis (baseline, not exhaustive).

---

## P1.5 — Short interview

**Principle (evidence-first, grow-later)**: **detect from evidence; ask only what evidence genuinely cannot reveal; let `evolve` grow the rest.** Do NOT pose blank-page essay questions ("what architecture rules aren't in the code?", "where are the fragile areas?", "what's your testing philosophy?") — those ask the user to do the agent's introspection work and are answered by evidence anyway (hotspots ← hotspot-scan, conventions ← convention-scan, coverage ← command/config). Rules and intent that stay hidden are **not** extracted by interrogation at init; they surface later when an agent violates them → the user corrects → `evolve` learns them. Day-1 agents are intentionally rough. Use `AskUserQuestion` in the `$1` language.

**Ask only these (genuinely un-inferable — the charter):**
1. **Domain / what is this?** (e.g. "Flutter Japanese-learning app") — seeds `{{DOMAIN}}`, `{{PROJECT_NAME}}`.
2. **Mission / vision** — why it exists, success state → charter.
3. **Values & priorities** — the principles that win at a fork (e.g. "user-data safety > feature speed", "simplicity > cleverness") → charter. Key material for role specialization + judgment alignment.
4. **(optional) Non-goals** — what it deliberately won't do.

**One optional anchored catch-all (not an essay):** after showing a one-line summary of what the scans detected, offer a single skippable prompt — *"코드·git 이력으로 못 잡은, 에이전트가 꼭 알아야 할 규칙/주의가 있나요? (없으면 건너뛰세요 — evolve가 사용하면서 채웁니다)"*. It is anchored (they react to detected facts, not a blank page) and explicitly optional. Do NOT push; skipping is the expected default.

If the user skips any field, fill it with a scan-derived best guess and mark it as a draft to confirm later (never leave a raw `{{TOKEN}}` per Output convention 2). Do not block. What isn't captured now is `evolve`'s job, not init's.

---

## P2 — Generate (additive; existing files merged, never clobbered)

Create the harness. **Track every file created/merged** for the P4 summary and partial-failure repair.

### 0b. Ensure the harness will not break the repo's own linters (DETERMINISTIC, do this with step 0)

Guild writes files **into the user's repo** — `gate_precommit.py`, the engine settings, the
`CLAUDE.md` block, `docs/standards/*` — and those files then fall under whatever linting the repo
already runs on commit. Guild does not control that tooling, and a Guild-authored file that trips
it **blocks the human's commits**, which is a far worse first impression than a missing feature.

Observed: a Flutter repo ran `cspell` over staged files with no `.claude` exclusion. Committing the
harness produced 22 unknown-word errors from `gate_precommit.py` alone — `kubeconfig`, `tfvars`,
`pgpass`, `fdescribe`, `xoxe` and friends are **secret and test-skip pattern literals**, so they
cannot be spelled differently. Worse, that repo ran its hooks with `parallel: true`, so the spell
failure killed the in-flight `flutter analyze` too and the commit died with `signal: killed` — a
failure whose surface cause looked nothing like its actual cause. That same repo *already*
excluded `.claude/**` from its markdown linter, so the pattern was established; only the spell
checker had been missed.

1. Detect linters that would see the harness — read the repo root for the configs the stack scan
   already found (`.cspell.json` / `cspell.json` · `.markdownlint*` / `.remarkrc*` · `.flake8` /
   `ruff.toml` / `setup.cfg` · `.eslintrc*`) plus any hook-runner config (`lefthook.yml`,
   `.husky/`, `.pre-commit-config.yaml`) that invokes them.
2. For each, check whether Guild-managed paths are already out of scope (an `ignorePaths`,
   `exclude`, or glob that covers `.claude/**`).
3. Where they are not, **propose the exclusion and confirm before editing** (INV1 — this is the
   human's tooling). Additive only: append `.claude/**` to the existing ignore list, never rewrite
   it. Prefer excluding the Guild-managed subtree over adding words to a dictionary — the word
   list would need extending on every plugin update, the path exclusion holds.
4. Record what was reconciled (or declined) for the P4 summary. If the human declines, say plainly
   that their next commit may fail on Guild-authored files and how to undo it.

### 0. Ensure the harness will be committable (`.gitignore` reconciliation — DETERMINISTIC, do this FIRST)
Guild's harness under `.claude/` (agents, guild state, settings.json) is **meant to be committed**. Many repos have a root `.gitignore` that ignores `.claude/` wholesale (e.g. `.claude/*` with only `!.claude/skills/`), which would make the harness **invisible to git / un-committable** — it looks like "the files weren't created" even though they exist on disk. Fix this **deterministically here** — do NOT leave it to the probabilistic P3.5 readiness audit.

1. Check whether the harness paths would be git-ignored (each its own Bash call):
   ```bash
   git check-ignore .claude/agents .claude/guild .claude/settings.json
   ```
   (Any path echoed back = it is ignored. A nonexistent path doesn't error — `git check-ignore` just exits 1 with no output for it, identical to a real path that isn't ignored; verified empirically. Either way, no output for a given path = proceed to inspect `.gitignore` for it as "not ignored / will be created under `.claude/`.")
2. If any is ignored, read the root `.gitignore` and **append negation exceptions** (Edit tool, additive — preserve everything else), after the line that ignores `.claude`:
   ```
   !.claude/agents/
   !.claude/guild/
   !.claude/settings.json
   ```
   - **Do NOT** add `!.claude/settings.local.json` (personal, stays ignored) or `!.claude/guild/memory/` (episodic memory stays ignored — the nested `.claude/guild/.gitignore` re-ignores `memory/`, which still works under the parent negation).
   - If there is no `.gitignore`, or `.claude` is not ignored, do nothing.
3. Re-verify with `git check-ignore .claude/agents/`; it should now report nothing (not ignored). Record the change for the P4 summary.

(INV4: this is an additive edit to `.gitignore`; existing rules are preserved.)

### 1. Guild state skeleton
**Resolve the installed plugin version first** (its own Read call — do NOT hardcode a version string): Read `<<SKILL_DIR>>/../../.claude-plugin/plugin.json` and take its `version` field. Use that literal value for `harness.json`'s `version` below. (A hardcoded literal here goes stale the moment the plugin ships a new version — every fresh `init` would then falsely report itself as behind via `/gld update --check`.)

**The engine writes every file below — you never write under `.claude/` yourself** (`commands/engine/harness.md`: Claude Code protects `.claude/` and the git hooks folder, and a run nobody answers refuses a Write there). Make a stage first — its own Bash call, `python3 -I <<SKILL_DIR>>/engine/engine.py harness stage --repo-dir <repo-root>` — and hold the folder it prints (`<stage>`; outside the repository, no `.claude` in its path). **Every file you compose goes straight from a Read of its template to one Write at its destination** — `<stage>/…` for a `.claude/` file, the repository path for `docs/…` and `CLAUDE.md` (steps 3–4): no working copy, no helper script and no folder of your own (no `/tmp/…` you make, nothing inside `<<SKILL_DIR>>`), and no Bash `cp`/`mv`/`mkdir`/`touch` outside the repository, the stage included (Claude Code asks before a Bash write there and a run nobody answers refuses it; the Write tool makes the stage's folders). Compose the files marked *staged* with the Write tool **into the stage** — `<stage>/guild/<path>` stands for `.claude/guild/<path>`; step 2 puts them all in place:
- *staged* `guild/harness.json` (→ `.claude/guild/harness.json`) — the LLM commands' settings (see schema below). **Never `config.json`** — that file is the engine's alone (P2.9, H13): an M1 key in it makes the engine refuse to start.
- *staged* `guild/knowledge/` — the ⑥ semantic-memory **baseline** (`<<SKILL_DIR>>/commands/atoms/_knowledge.md` format; seed only when `index.md` is not there yet, never over existing facts), seeded from the P1 scans — **not** a blank header:
  - `index.md` — a finite pointer map keyed by path/area (one line per seeded slice → its `facts/` file + a one-line hook).
  - `facts/<area>.md` — seed a **solid baseline** (not exhaustive): the top bug-**hotspot** files (with approx `fix:` frequency), the strongest **co-change** groups (X↔Y), and the main **layer/coupling** boundaries from structure-scan. Each fact evidence-anchored to git history, provenance `init-scan`. **Reuse the same scan findings** that fill the agent specialization's hotspot line (step 2) so ③ and ⑥ agree. `evolve` grows the rest.
- *staged* `guild/evolution-log.md` — ledger header (used by evolve later).
- `.claude/guild/gates/` — the **강제층 (enforcement layer, M3 minimal set)** (the rule texts *staged* under `guild/gates/`, the rest the engine's own):
  - `scripts/gate_precommit.py` — **the engine copies** the bundled gate verbatim from `<<SKILL_DIR>>/gates/gate_precommit.py` (`harness install`, end of this step — never staged). It blocks a commit carrying a **secret** (keystore/.p12/.jks/.pem/.key/serviceAccount/.env/key material — public identifiers like `google-services.json` and `.env.example` excluded) or **weakening verification** (INV2 — deleted test file / net-removed assertions / added skip·focus directives). It has no setting that turns it off: it reads `gates.enabled` of `config.json`, a key the engine settings do not have — init never writes it, and `gates.enabled: false` stays only **a person's emergency switch** (their own edit; the engine refuses to run while it stands — `_invariants.md`, *Honest scope of the enforcement layer*; 1.5.7 D). It runs in **three modes** (step 6 installs the git hook; step 5 wires the two settings hooks):
    - `--git-hook` → **the authoritative layer.** Only here is the index final, so this is the only layer that sees a compound `create-and-commit` in one Bash call.
    - no args → `PreToolUse(Bash)` **early warning**, so the agent gets a specific reason before spending a turn. It self-filters to commits via `is_git_commit()` (Claude Code's hook-level `if` matching is documented as best-effort, too weak to gate a security check on) and scopes its scan to what the command being run will actually commit.
    - `--guard-config` → `PreToolUse(Edit|Write|MultiEdit)`. The commit gate only ever sees Bash, so its own off-switch, rule files and `dismissed.md` are editable with no hook firing. This mode does **not** block — it returns `ask`, so touching the gate is a human decision on the record rather than a side effect.
  - *staged* `rules/secrets.md` + `rules/verification.md` — one-line rule statements, `status: confirmed` (universal + non-hallucinated → they **block**).
  - *staged* `rules/boundaries.md` — **structure/boundary rules, `status: draft` (= WARN only, never blocks until the human confirms — INV6)**. Seed 0–2 `- forbid: <layer-glob> imports <path-substr>` rules from the structure-scan's layer boundaries (e.g. `- forbid: lib/ui/** imports lib/db/`); if the layers are unclear, write the `status: draft` header + a commented example + a note that `evolve`/`audit` grow it. Draft rules warn; confirming a rule (`status: confirmed`) promotes it to a block.
  - *staged* `dismissed.md` — accepted-risk registry (header only; `` - `<path/pattern>` — <reason> `` (backticks recommended, optional) downgrades that item to a warning). The gate reads the path from the **front** of a top-level bullet only — a leading backtick token, or the plain text before the first em dash — never from the reason; an indented sub-bullet, or a plain-text front part holding a backtick, is ignored with an informational note. Write the header's format line in this form **as a `>` quote or a plain sentence — never as a bullet**: a top-level `- ` line is read as an entry, so a bulleted format line would register `<path/pattern>` itself.
  - `findings.json` — `{ "open": [] }` (the gate writes open violations here; the engine writes the empty one).
- `.claude/guild/overlay/.gitkeep` — flow-policy override surface (empty; `/gld contribute` upstreams diffs here; the engine's).
- `.claude/guild/.gitignore` (the engine's) — containing `memory/` (episodic memory is gitignored), **`.gld-sprint-*.window`** and **`.gld-sprint-*.board`** (per-run sidecar config: a sprint that has not completed keeps them for days, and the parent `!.claude/guild/` negation would otherwise show them as untracked and let `git add .` commit a machine-local window into the repo — after which `cleanup`'s `rm -f` deletes a TRACKED file; 04-sprint-window.md §6.5 INV3), and `gates/scripts/local/__pycache__/` (a repo-local gate extension is imported at commit time; the gate sets `sys.dont_write_bytecode` so none should appear, but a repo whose own `.gitignore` does not cover `__pycache__` would otherwise commit any that slipped through — Guild owns this file, so it should not depend on the repo's).
- `.claude/guild/memory/.gitkeep` (the engine's). **Then the engine's part — its own Bash calls**: `python3 -I <<SKILL_DIR>>/engine/engine.py harness install --repo-dir <repo-root> --mode init --only gate skeleton gitignore` (a dry run: show its lines), then the same with `--apply`. The staged files are **not put yet** — step 2 adds the role files and the `roles` list, then puts everything once.

**harness.json (M1 subset — H13; the engine never reads it but for `sprint.board` — 1.5.7 `features.board-cards`, where to move cards —, `gates` and `visual` are not in it, D7):**
```json
{
  "version": "<the plugin.json version resolved above — e.g. 0.40.0, NOT a literal copied from this doc>",
  "language": "<lang from $1>",
  "roles": ["<the role files that exist in .claude/agents/ — step 2>"],
  "commands": { "test": "<simple cmd>", "lint": ["<step1>", "<step2>"], "typecheck": null, "build": null,
                "e2e": "<simple cmd or null>", "vrt": "<simple cmd or null>" },
  "automation": { "evolve_nudge": true },
  "sprint": { "capacity": null, "max_stack_depth": 3, "refactor_slot": true, "history": [],
              "board": null, "window": null }
}
```
- `commands.*` values are the **normalized, simple-bash-safe** forms from command-scan (see `scan_repo.md` Section 2): each is either a single simple command string, or an **array** of simple commands run in sequence. They MUST NOT contain `$(...)` or backticks, `&&`, `||`, `|`, `;`, `&`, newlines, or redirections — Guild runs them one per Bash call. (Backticks are the older spelling of `$(...)`; they were missing from this list while the 0.98.7 supervisor renderer rejected them, so a reader taking the list literally would have narrowed the enforcer — `stack_sync.py` enforces this list today.) (e.g. `flutter test --fail-fast --concurrency=$(nproc --all)` → store `"flutter test --fail-fast"`; `flutter analyze && npx remark . --quiet --frail` → store `["flutter analyze", "npx remark . --quiet --frail"]`.) A missing category → `null`.
- `commands.e2e` records the detected integration/E2E command (e.g. `flutter test integration_test`). **M1 detects and records it but does NOT auto-run E2E** (test stage runs unit/existing tests only; E2E auto-run is a later milestone). Recording it here keeps the info from being lost and lets a human run it manually.
- These `commands` are for the LLM commands only. The engine's named commands are made in **P2.9** from the repository's own files — never copy one list into the other.
- `commands.vrt` records the **visual regression** command from command-scan (`scan_repo.md` 3b). The other `vrt_*` findings are shown to the human in P4's summary and stay out of `harness.json` (D7: the gate reads only `config.json`, and guild-plugin has no `visual` there; the engine's golden and comparison-config path rules come from P2.9). Deleting or skipping a visual test blocks like any test; dropping its screenshot matcher calls **warns**.
- `roles` lists the role files that **exist** in `.claude/agents/` once step 2 is done (the answer's `roles` — step 2). It records who is *available*; the leader decides who *participates* per task (`_handoff.md` Section G).
- `automation.evolve_nudge` (default `true`) is the **off-switch for the review-stage evolve nudge** (`review.md` Step 5) — `false` silences it entirely; toggle via `/gld config --evolve-nudge=<on|off>`. The commit gate and the Bash text guard (`shell-text` · `bodies-save`) are always on in guild-plugin. (Only a person's emergency switch, `gates.enabled: false`, turns both off — never a setting init or `/gld config` writes.)

### 2. Role agents (the Guild's full roster — 16)
Whether this run writes role files is an **edition value** (`writes_role_files`, readiness T2 R4-3 — on in this
edition; the off branch below is kept for an edition that only reads them). Ask the engine — its own Bash call, it reads the checkout only (without a
GitHub repository pass `--repo local/<folder name>`):
```bash
python3 -I <<SKILL_DIR>>/engine/engine.py init roles --repo <owner>/<repo> --json
```
It answers `writes_role_files`, `write` (the roles to write now — the missing ones, empty when the value is off),
`missing`, `existing` (each with its `differences` from this plugin's template), `others` and `roles`.

**`writes_role_files: false`** → `init` writes **no** role file, edits none and merges none.
- Put exactly the answer's `roles` into the staged `harness.json` `roles`, then **put the stage** (below).
- Missing roles do not stop init: the engine settings are still made. P2.9 names them (`roles_missing` — the roles the proposed templates and the step catalog need and the plugin does not ship). Tell the human: "역할 파일이 없습니다: <names>. 이 판은 역할 파일을 만들지 않습니다." (in the `$1` language). Until they exist, the steps that need them stop.

**`writes_role_files: true`** → install the roster so the leader can assemble any of them per task ("전 역할 활성화; init이 로스터 전체 설치, 리더가 태스크별 조건부 참여"). The roster has three participation kinds (documented in `_handoff.md` Section G):
- **Spine roles (always in the flow)**: `leader`, `tech-lead`, `developer`, `tester`, `qa`.
- **Participation roles (leader convenes conditionally)**: `product-owner`, `designer`, `infra`, `dba`, `security`, `performance`, `i18n`, `analytics`, `tech-writer`, `release-manager`, `support-triage`.
- **Gate roles (conditional review checks)**: `designer` (UI/UX review), `security` (security review), `infra` (CI/CD·deploy·env·IaC review — gate-only, never authors its own diff) — same files as their participation entry.

For **each role the answer's `write` names — and no other**:
- Read `<<SKILL_DIR>>/templates/agents/<role>.md`.
- Fill the `{{...}}` placeholders from the P1 scans + P1.5 interview:
  - **Read each template's own tokens — do not work from a list held here.** Most placeholders are **role-scoped and self-describing**: `tech-lead.md` asks for `{{ARCHITECTURE_BOUNDARIES_AND_KEY_COUPLING}}` and `{{TECH_LEAD_TRAPS_AND_HOTSPOTS}}`, `designer.md` for `{{DESIGN_SYSTEM_AND_THEME_CONVENTIONS}}`, and so on — the token says what it wants, so fill it from that meaning plus the Korean bullet label next to it. Do not reintroduce a shared token for role-specific content.
  - Genuinely shared tokens: `{{PROJECT_NAME}}` (all 16), `{{DOMAIN}}`, `{{STACK}}`, `{{VALUES}}`, `{{ARCHITECTURE}}`, `{{LEADER_NOTES}}`, `{{TEST_CMD}}`, `{{LINT_CMD}}`, `{{TYPECHECK_CMD}}`, `{{TEST_FRAMEWORK}}`, `{{TEST_LOCATION}}`, `{{E2E_SETUP}}`, `{{VISUAL_TEST_SETUP}}` (tester + designer — `commands.vrt` from `harness.json` and what step 1's command-scan found about visual tests; "없음" in the `$1` language when there are none). ⚠ This covers the 16 agent templates only, NOT the 5 standards templates (step 3) — those have their own placeholder set.
  - `{{TEST_CMD}}`/`{{LINT_CMD}}`/`{{TYPECHECK_CMD}}` use the **normalized** commands from `harness.json` (no `$(...)`/`&&`; render an array as a comma- or slash-separated list of the simple steps).
  - **Every `{{*_HOTSPOTS}}` token MUST be filled from the hotspot-scan (scan 6) findings** — the concrete top bug-hotspot files/areas (with their approximate `fix:` frequency) and any strong co-change groups; never "규칙 미정". The templates carrying them are exactly `tech-lead`/`developer`/`tester`/`qa`/`performance` (dba's data-hotspot slot is deliberately not named `_HOTSPOTS`).
  - **Carry the three persona markers through verbatim** — `<!-- guild:persona:start -->`, `<!-- guild:persona:end -->`, `<!-- guild:persona:habits -->`. Never translated, never dropped: `update` replaces exactly the region between the first two.
  - **The text BETWEEN `persona:start` and `persona:end` is localized, not rewritten** (translate for `ja`/`en`; do not reword, reorder or trim it for `ko`). Repo-specific content goes into 프로젝트 특화 below the end marker.
  - **`## 역할 습관` is localized like any other heading, but its marker stays.** Fill it with the template's single "(아직 없음 …)" line, localized; `/gld evolve` grows it.
  - Fill the specialization section concretely, per the **Output conventions** (no raw `{{...}}`, nested sub-bullets, a localized heading).
  - **Not-applicable specialists** (e.g. `dba`/`i18n`/`designer` for a headless library) are still **installed**, with a localized "(해당 없음 — 이 레포에 <해당 영역> 없음)" specialization. Do NOT skip creating the file.
- Write the result **into the stage** as `<stage>/agents/<role>.md` (→ `.claude/agents/<role>.md`) — only a role `write` names. **A role file that exists is never written over, edited or merged** (`existing`): show its `differences` in P4 (one line per file that has any — "kept; `/gld update` refreshes the persona region"), never act on them here. (The engine refuses one anyway.)
- Then put the answer's `roles` into the staged `harness.json` `roles`.
- **Put the stage** — its own Bash calls: a dry run first, then the same with `--apply`:
  ```bash
  python3 -I <<SKILL_DIR>>/engine/engine.py harness put --repo-dir <repo-root> --mode init --stage <stage>
  ```
  Every staged file is checked against what init may write (`commands/engine/harness.md`): a role file only where none
  exists, with the template's `name`, each persona marker once and in order, no `{{` left; `harness.json` only where
  none exists, with this plugin's `version`, harness.json's keys only, simple commands; the rule texts, ledger and
  knowledge only where they do not exist yet. **One `refuse` line and nothing is written** (exit 4) — fix that staged
  file (it names why) and put again; a `keep` line is a file already in place. Then `--apply`.
- Then the **role profiles** (1.2.0 R3) — its own Bash call, after the role files are written:
  ```bash
  python3 -I <<SKILL_DIR>>/engine/engine.py init profiles --repo <owner>/<repo> --apply
  ```
  The engine writes `.claude/guild/roles/<role>.md` for each role file that exists and has a plugin profile: what the
  engine runs a session of the role with (class, tools, model, budget, writes, judgment) and
  `"instructions": ".claude/agents/<role>.md"` — the role's text stays in the role file, the profile only points to it.
  leader, auditor and requirements-engineer get none (P2.9 writes `roles/leader.md`, their text). A file it names
  `kept` is never touched. Do not edit a profile here; show its lines in P4.

Static copy + specialization only — no HR (hire/retire/promote). Growing/pruning the roster is `evolve`.

### 3. Standards drafts
For each of `charter`, `architecture`, `conventions`, `quality-bar`, `verification`:
- Read `<<SKILL_DIR>>/templates/standards/<name>.md`.
- Fill `{{DATE}}` (today) and the content placeholders from scans + interview. Keep `status: draft`.
- Write to `docs/standards/<name>.md` (do not overwrite an existing file — if present, skip and note it in the summary).
Also create `docs/adr/0000-template.md` (a minimal ADR skeleton) and ensure `docs/specs/` exists (`.gitkeep`).

### 4. CLAUDE.md (merge — preserve existing)
- Read `<<SKILL_DIR>>/templates/CLAUDE.md.tmpl`; fill `{{TEST_CMD}}` etc. (normalized commands). **Render the block in the config `language`** per Output convention 1 — the template is Korean; translate to `ja`/`en` if needed. Do NOT leave it English when `language` is `ko`.
- **If `CLAUDE.md` does not exist** → Write it with the filled template (the `<!-- guild:start -->`…`<!-- guild:end -->` block).
- **If it exists**:
  - If it already contains a `<!-- guild:start -->` marker → replace only the content between `<!-- guild:start -->` and `<!-- guild:end -->` (Edit tool), preserving everything else.
  - Else → append the filled Guild block (with markers) to the end, preserving all existing content.

### 5. settings.json (key-level merge — preserve existing)
- Read `<<SKILL_DIR>>/templates/settings.json.tmpl`. **It contains no placeholders and is already valid JSON as shipped** — its `permissions.allow` lists only the **eight** commands Guild itself always needs — `gh`, `git`, `jq`, `ls`, and `python3`, `bash`, `chmod`, `ps`. ⚠ **Do not trim it to four.** `python3` is how `sprint run` starts the engine's supervisor (`python3 -I <<SKILL_DIR>>/engine/engine.py sprint run …`, `commands/engine/sprint.md`) — removing it makes `/gld sprint run` prompt or fail. `bash`, `chmod` and `ps` were what the 0.98.7 generated supervisor needed (launch, the renderer's `chmod`, the duplicate-run guard); the shipped template keeps them unchanged in this edition.
- **The engine writes it** — its own Bash calls, after step 2's put (it reads `harness.json`): `python3 -I <<SKILL_DIR>>/engine/engine.py harness install --repo-dir <repo-root> --mode init --only settings` (a dry run: show its line), then the same with `--apply`. Everything below is what that command does; you never Read-merge-Write `.claude/settings.json` yourself.
- **One `"Bash(<bin>:*)"` element is appended to `permissions.allow` per distinct binary this repo's verification commands use.** They come from `harness.json` `commands.test`/`lint`/`typecheck`/`build`: each value is either a single command string or a normalized **array** of steps (Section 2's rule — e.g. `["flutter analyze", "npx remark . --quiet --frail"]` uses **two** distinct binaries, `flutter` and `npx`). The first word of each step, deduped against what is already listed. Missing one only costs a permission prompt on every lint/test run — not a broken file.
  - ⚠ Earlier versions of this template carried a `{{ADDITIONAL_BIN_ENTRIES}}` slot that the model had to fill with a **raw JSON fragment including its own leading comma** (`,\n      "Bash(npx:*)"`). Getting that wrong produced an unparseable `settings.json`, which silently took the gate hooks down with it — the whole enforcement layer, lost to a comma. Adding array elements to an already-valid document has no such failure mode. Do not reintroduce a fragment placeholder here.
- The template also wires the two **`PreToolUse` gate hooks** (step 6 covers the third, authoritative wiring): `Bash` → `gate_precommit.py` early warning (fires on every Bash call; the script's own `is_git_commit()` decides whether it is a commit), and `Edit|Write|MultiEdit` → `--guard-config` (asks before the gate's own off-switch or rule files are edited). Both carry a `timeout`.
- **If `.claude/settings.json` does not exist** → the engine writes the template (`write`).
- **If it exists** → JSON has no comment markers, so it merges by key (`merge`): it unions `permissions.allow` and `permissions.ask` (dedupe), and **unions both Guild gate hook entries into `hooks.PreToolUse`** — the `{matcher:"Bash", … gate_precommit.py}` early-warning entry and the `{matcher:"Edit|Write|MultiEdit", … --guard-config}` control-file guard — appending each only if an equivalent is not already present (dedupe by matcher and command string, which includes the mode flag); **all other existing hooks and keys are preserved**, written back with a 2-space indent. A file that is no JSON object is `held` — nothing merged; report it in P4 (the gate hooks are not wired until a person repairs it).
- The template's `permissions.ask` list makes two invariants mechanical rather than advisory: `gh pr merge` (INV1 — a human, never an automated run, merges) and the destructive `git push --force` / `reset --hard` / `clean` / `branch -D` / `push origin --delete` family (INV3 — everything reversible; the last two are `sprint retro` Phase 7's cleanup, so a deletion is confirmed by the harness, not by prose alone). Claude Code evaluates `deny > ask > allow`, so these override the broad `Bash(git:*)` / `Bash(gh:*)` allowances above them.

### 6. git pre-commit hook (the authoritative enforcement layer)

`PreToolUse` fires *before* a command runs, so a compound `echo <secret> > f && git add f && git commit -m x` commits content that does not exist yet at hook time — no `git diff`/`git status` can see it. **Verified: that shape, and `sed -i '' 's/assert//g' t_test.py && git commit -am x`, both bypassed the pre-`0.41` gate entirely.** The git hook closes it because git runs it with the index final. Install it here:

1. **Resolve the hook path — do NOT hardcode `.git/hooks/`** (its own Bash call):
   ```bash
   git rev-parse --git-path hooks/pre-commit
   ```
   Hold the literal it prints and use it for every step below. In a **git worktree** `.git` is a *file* (a `gitdir:` pointer), not a directory, so a literal `.git/hooks/…` path does not exist there and every step would silently target nothing — the 0.98.7 `batch.md` hit exactly this with `info/exclude`. `--git-path` resolves correctly from a normal checkout and a worktree alike (worktrees share the main checkout's hooks, which is what we want: one gate for all of them).
2. **Ask who owns the existing hook** — this decides everything below. Pass the resolved path to the detector **as an argument** (its own Bash call — the plugin's copy, substituting the literal resolved path):
   ```bash
   python3 <<SKILL_DIR>>/gates/gate_precommit.py --detect-hook-manager <resolved-path>
   ```
   ⚠ **By argument, never "stdin = the hook's text".** The Bash tool runs every command with stdin at `/dev/null`, so the old stdin form always read nothing and answered `none` — and on a lefthook/husky repo `none` is the path that overwrites the manager's hook, which its next `install` silently erases along with the gate. The plugin's copy is used because the repo's copy can lag (`update` may skip refreshing it), and a lagging script ignores the path argument.
   It prints one word: `absent` · `guild` · `none` · or a manager name (`lefthook` / `husky` / `pre-commit` / `overcommit` / `simple-git-hooks`). **Exit non-zero, or any other output, is not an answer**: do not install a hook on it — stop this step and report the detector's error.
   With no hook file it also reads the checkout's **committed** manager config (`lefthook.yml` and its variants, `.husky/pre-commit`, `.pre-commit-config.yaml`, `.overcommit.yml`) — a fresh clone where `lefthook install` never ran answers `lefthook`, not `absent`, so the gate is registered in the config (step 2b) instead of a hook the next `lefthook install` replaces. Tell the human the manager is not installed in this clone yet (nothing runs at commit until its install).

   - **`absent`** → no hook yet; nothing to move aside. Continue to step 3.
   - **`guild`** → already ours; overwrite in place at step 3.
   - **`none`** (a hand-written hook) → it is moved aside so the shim can chain to it — **by the engine at step 3** (`move <resolved-path> → <resolved-path>.local` in its lines; never a `mv` of yours: the hooks folder is protected). It is a plain rename, not `git mv`: hook files live inside `.git/` and are not version-controlled. Note the rename for the P4 summary; the repo's own hook still runs **first**, before Guild's checks. Then continue to step 3.
   - **A manager name** → **do NOT take the hook file over. Skip steps 3–4 entirely** and register the gate as one of that manager's commands instead (step 2b).

### 2b. Managed repo — register, don't take over

`lefthook`, `husky`, `pre-commit` and friends **generate** `.git/hooks/pre-commit` and rewrite it on their next `install`. A Guild shim placed there survives exactly until then, and afterwards the enforcement layer is gone **with no signal** — the worst shape of failure this gate can have. Registering as one of the manager's commands is strictly better: the manager keeps owning the hook file as it expects, and because its config **is committed**, the gate then travels with a clone — which the `.git/hooks/` path never does, so the fresh-clone caveat below does not apply on this path.

Editing the repo's hook config is a change to the human's own tooling, so **show the exact diff and get confirmation** (INV1) before writing. These files are protected too (`lefthook.yml`, `.husky/`, `.pre-commit-config.yaml`) and no engine command writes them: this is the one write of init that needs a person at the prompt — where nobody can approve it, the write is refused; report the gate as **not registered** (P4: partial) with the exact lines to add, and `harness install … --only hook` then says `held` until it is. The command to register, in every manager, is:

```
python3 .claude/guild/gates/scripts/gate_precommit.py --git-hook
```

A non-zero exit must fail the commit — that is the default in every manager below; do not add flags that swallow it.

- **lefthook** → add a command under `pre-commit.commands` in `lefthook.yml` (or `.lefthook.yml`). Additive: preserve every existing command and the file's `parallel:` setting. The gate is read-only, so it is safe under `parallel: true`.
  ```yaml
  pre-commit:
    commands:
      guild-gate:
        run: python3 .claude/guild/gates/scripts/gate_precommit.py --git-hook
  ```
- **husky** → append the command as a new line to `.husky/pre-commit`, preserving what is there.
- **pre-commit** (the Python framework) → add a `repo: local` hook to `.pre-commit-config.yaml` with `language: system` and `always_run: true` (it must run even when no matching file changed — the gate scans the whole staged set).
- **simple-git-hooks / overcommit / anything else** → do not guess the schema. Report the manager, print the command above, and ask the human to add it; record it in P4 as a readiness gap until they confirm.

After registering, still run step 5's `core.hooksPath` check — a manager may set it, and that is fine here (the manager's own hook lives there and now carries Guild's command).
3. **The engine installs the shim** — its own Bash calls, a dry run then the same with `--apply`:
   ```bash
   python3 -I <<SKILL_DIR>>/engine/engine.py harness install --repo-dir <repo-root> --mode init --only hook
   ```
   It runs the same detector on the same `git rev-parse --git-path` path, copies `<<SKILL_DIR>>/gates/pre-commit.sh`
   there verbatim and makes it executable (`write … the gate shim, executable`; a hand-written hook first moves to
   `.local`). Its answer must agree with step 2's word: `absent` / `guild` / `none` → a `write`/`update` line (or
   `keep` when it is in place already); a manager → `held`, and nothing is written over the manager's hook (step 2b).
4. **Executable is not optional** — git **silently ignores** a non-executable hook, which leaves the enforcement layer
   installed-but-inert and indistinguishable from installed-and-working. The engine sets the bit; never `chmod` it
   yourself (protected folder). A shim that is in place but not executable is a `write` line again — re-run step 3.
5. **Verify it is live** (its own Bash call); the output must be empty:
   ```bash
   git config --get core.hooksPath
   ```
   A non-empty value means the repo redirects hooks elsewhere (husky and similar do this) — Guild's hook will **never run**, wherever it was installed. Do not fight it: report this in P4 as a readiness gap ("`core.hooksPath` is set to `<value>`; copy the Guild hook there, or chain to it from the hook already there, to enable the commit gate"), and note that until then only the advisory `PreToolUse` layer is active.

⚠ **On the step-3 path only (`none`/`guild`), `.git/hooks/` is not tracked by git**, so that install is per-clone: a fresh clone has the harness files but no hook until someone runs `/gld update`. Say so in P4. **On the 2b managed path this does not apply** — the manager's config is committed, so the gate travels with the clone; say *that* in P4 instead, rather than warning about a limitation this repo does not have.

⚠ Either way, `git commit --no-verify` skips it, as it skips every git hook — Guild's gate raises the cost of a mistake, it is not a boundary against a determined bypass.

### 7. GitHub labels (skip if P0 found no GitHub repo)
No GitHub repository (P0 step 4) → `n/a`, run no `gh`; GitHub unreadable → not done (P4: partial). Otherwise create the ten `guild:*` labels. Run each as its own Bash call; if any fails, report which and continue (labels are not transactional in M1 — they are idempotent with `--force`):
```bash
gh label create "guild:analyze" --color "1d76db" --description "Guild: Analyze stage" --force
gh label create "guild:design" --color "0e8a16" --description "Guild: Design stage" --force
gh label create "guild:qa" --color "fbca9e" --description "Guild: QA stage (holistic)" --force
gh label create "guild:done" --color "0075ca" --description "Guild: Done" --force
gh label create "guild:child" --color "d4c5f9" --description "Guild: Child Issue" --force
gh label create "guild:children" --color "c5def5" --description "Guild: Split parent — children being driven" --force
gh label create "guild:harness" --color "5319e7" --description "Guild: Harness readiness gap (from readiness audit)" --force
gh label create "guild:needs-human" --color "b60205" --description "Guild: Paused — needs a human decision (unattended run)" --force
gh label create "guild:sprint" --color "0052cc" --description "Guild: Sprint tracking Issue" --force
gh label create "guild:ready" --color "5319e7" --description "Guild (gld) ready: the flow may start it" --force
```
(`guild:ready` is the way into the flow (`commands/flow.md`): a person labels an Issue with it in GitHub, and `gh issue edit --add-label` / the web UI cannot put a label the repository does not have — so it exists from init on, not only after the first `/gld plan` or maintenance run made it (1.5.6 G5; `/gld update` brings it to a repository initialized before, through this block). No `guild:execute` / `guild:test` (1.5.7 D): they were the 0.98.7 spine's execute and test stages, and the engine never puts either on an Issue (its own step labels come from `set_stage_label`, which makes a label the first time a step needs it) — a repository initialized from 1.5.7 on does not get them. One that already has them keeps them: neither init nor `/gld update` deletes a label, and `/gld rollback stage` on a 0.98.7 Issue still moves it onto them. `guild:harness` labels the remediation issues that P3.5's readiness audit proposes. `guild:needs-human` marks an Issue whose engine stopped for a human (`needs_human`, attended or unattended — the engine adds it and takes it off when the Issue runs again); the human answers with `/gld resume`.)

---

### P2.9 Engine settings — `.claude/guild/config.json` (S4-init)

The engine (`/gld dev`) runs only commands that stand in this file. **You never write it, never edit it and never make up a command text**: `engine.py init` takes every command from a file of the repository (0.98.x settings → CI → lefthook → manifests) or from the human's own words, and keeps the draft outside the repository until it is checked. You show questions and pass the answers on — nothing else.

Hold the literal `OWNER/REPO` (P0 step 4) and the repository root (`git rev-parse --show-toplevel`). Without a GitHub repository skip P2.9 and say so in P4 (`n/a`); with GitHub unreadable (P0 step 4) P2.9 is skipped too and is **not done** — P4 says init is partial. Every command is one Bash call; `--json` output is for you, show the human a summary in the `$1` language.

0. **Pre-checks**: `python3 -I <<SKILL_DIR>>/engine/engine.py init doctor --repo OWNER/REPO --checkout REPO_ROOT --json`
   - `settings: "present"` (the settings exist already — a normal state, exit 0) → they are never overwritten: run `init propose --compare --repo OWNER/REPO --checkout REPO_ROOT --json`, show the differences (`loosened: true` first) and end P2.9. Nothing is written. A `pr_title` row compares the committed rule with the rule CI's PR title check gives (`changed` — a title rule protects nothing; the human decides whether the settings follow CI). `kept[]` lists, apart from the differences, the committed values only a human gives (an answer this machine has not recorded — `test-command`, `command-conflict`, `pr-title`, `followups-dry-run`, `toolchain` read back from the settings, and the path rule lines a human added or narrowed — `risk-add` (a risk / irreversible line that still matches a tracked file) and `narrow-glob` (a test-code / safety-net candidate narrowed or dropped), read back too — or a key init never drafts: `features`, `allowed_models`, `allowed_efforts`, an irreversible level raised above its default): show them as "kept as committed", never as removed. A committed path rule line no tracked file matches stays a row with `note` "matches no tracked file of HEAD" — its reason in the repository is gone: say so, the human decides whether to delete it. A value that widens what runs or lowers a protection (sandbox exceptions, quarantine, `not_checked_locally`, `outside_checks`, an approved registry host, a lowered level, a dropped risk / irreversible candidate) stays a `stricter` row; `notes[]` says when the path rule lines could not be read back.
   - Any check fails (exit 4; `settings: "legacy"` = 0.98.x settings not migrated yet) → show it and end P2.9 (the harness part stays). Exit 4 with `exists from stage 4` → this engine has no init yet: skip P2.9 and say so.
1. **Draft**: `init propose --repo OWNER/REPO --checkout REPO_ROOT --json`. Show: the commands with their `description` (where each text comes from), `warnings`, `unusable` templates, `roles_missing`, and where `report.md` is. The draft is of the commit at HEAD.
2. **Questions**: ask **exactly** the entries of `questions` (all but `followups-dry-run`, which is never asked — see the table) — nothing more, nothing fewer, no default you pick yourself. One `AskUserQuestion` per entry (text + `choices`; a question with `choices: null` is free text the human types). `required: true` must be answered; `required: false` (`risk-rules`, `narrow-glob`, `risk-add` and the questions after a red check) may be skipped — an unjudged line **stays in**, an unnarrowed glob stays as it is, nothing is added.
   | question | asked when |
   |---|---|
   | `test-command` | no test command was found anywhere — the human writes it |
   | `command-conflict` | the sources give different texts for one command — the human picks one by its id |
   | `not-local` | a CI step cannot run here (secrets, another platform, deploy), or a command is red on the base |
   | `sandbox-exception` | the engine measured that an exception makes a red command green |
   | `quarantine` | a command is red on the base and the human knows the test — the human writes the command text that leaves it out |
   | `risk-rules` | a path looks like a security / data / irreversible area — line by line |
   | `registry-host` | packages come from a host outside the default table |
   | `toolchain` | the SDK copy has several possible sources, or none |
   | `pr-title` | a pull-request workflow checks the PR title (a step that reads `github.event.pull_request.title`, or a title-check action with a regexp) — the human picks the candidate (its pattern and the template → type word table) the engine's PR titles follow, or `none` |
   | `risk-add` | always (optional) — a risk / irreversible rule line the path names missed: ask the human once whether there is one. The item is the line, `risk:<security\|data-migration>:<glob>` or `irreversible:<external-side-effect\|hard-to-revert\|human-executed>:<glob>`, in the human's words; `--note` is its reason (required). `withdraw` takes a line back |
   | `narrow-glob` | a `test-code` / `safety-net` glob candidate, line by line — the human may narrow it: `keep`, `drop`, or narrower globs (space-separated, free text). A wider glob, or one the engine cannot prove narrower, is refused |
   | `followups-dry-run` | **never asked** (optional; no answer = `create`: the engine really creates the follow-up Issues it recommends). Only when the human asks on their own for records only (e.g. a validation repository): `init answer … --question followups-dry-run --answer dry-run --note "<who, why>"` — or, after init, the line `"followups_dry_run": true` in `.claude/guild/config.json`, committed |

   Record each answer at once: `init answer --repo OWNER/REPO --checkout REPO_ROOT --question <id> [--item <item>] (--answer <text> | --answer-file <path>) --note "<who answered and why, in their words>" --json`. Put a free text (a command) into a file with the Write tool and use `--answer-file`. A refused answer changed nothing — show the reason and ask again. **Never answer for the human** — not even when the choice looks obvious.
3. **Check**: tell the human first that this runs every named command on the base commit (minutes) and then the paid role canaries (at most $5 in total). Run it **outside the conversation's sandbox** (`dangerouslyDisableSandbox: true`, F4) and **in the background** (`run_in_background: true`, timeout 7200000), then read its output: `init check --repo OWNER/REPO --checkout REPO_ROOT --json`.
   - `ok: true` → step 4.
   - base red → show the red commands and the new `questions` (step 2 rules), record the answers, and check again. No answer fits → the repository has to be repaired first; end P2.9 and say so. A `problem` (worktree, prepare, settings, srt-canary, engine-error, 1.5.7 srt-not-started — srt did not start a command on a loaded machine: check again when it is less loaded) is shown as it is.
   - a canary failed → show its note and end P2.9. Never retry a failed canary: a human looks at it.
4. **Write**: `init write --repo OWNER/REPO --checkout REPO_ROOT --json` — writes `config.json`, `procedures/*.yaml` and `roles/leader.md` under `.claude/guild/`, exactly what the check passed, and refuses when any of them exists. Then tell the human to read `report.md` and **commit** them: the engine reads its settings only from a commit. Do not edit the written files: a change by hand needs a new check.
5. **Checks a person runs outside the engine** (optional, never asked; default none): after the write, tell the human once that the engine never passes an acceptance criterion without evidence — one that only a check the sandbox cannot run proves (a debug APK size, an e2e browser without the `browser` exception, an external network call) stops the Issue for a person. If the human wants such criteria to go on and be listed in the pull request for a person instead, they add the kinds of check themselves to `.claude/guild/config.json` and commit: `"outside_checks": [{"name": "apk-size", "what": "<what it measures>", "cmd": "<what a person runs>"}]` (`name` kebab-case, unique; `note` optional). You never add one yourself; a kind that is not listed is as before.
6. **Feature switches** (never asked): `init write` writes no `features` — every switch stays at this version's default (the draft's `features:` line shows each one; README "Feature switches" says what each changes and its default). Tell the human once that a switch is turned on or kept off in the engine settings (`.claude/guild/config.json` `"features"`, committed — `/gld config` says how), never by init.
7. **An e2e browser** (1.4.2, never asked, macOS): when the repository's `e2e` command is Playwright on Chromium and left the commands as `not-checked-locally`, tell the human once that the engine can start the browser itself — `sandbox_exceptions.browser`, a one-time install on this machine and an `e2e` command that is green on the base (README "Sandbox exceptions" has the lines). They write it by a pull request of their own; you never add a sandbox exception the engine did not measure and they did not approve.
8. **The maintenance collector's commands** (1.5.0, never asked; default none): tell the human once that with `features.maintenance` (requires `flow`) the flow files security and dependency Issues itself (`commands/engine/maintenance.md`), from GitHub's Dependabot alerts and pull requests, and — when the settings name them — from `commands.audit` (e.g. `pnpm audit --prod --json`) and `commands.outdated` (e.g. `pnpm outdated --format json`, `flutter pub outdated --json`). `init` writes neither: the human adds them by a settings pull request (`/gld config`). Only the collector runs them (on a worktree of the default line, with the repository's `registry_hosts`); the base check never does — an audit is non-zero exactly when it finds something.

---

## P0b — A 0.98.x install in this folder (readiness T2, parity P4 · R4-13 H1)

P0 step 3 found `.claude/guild/config.json` and no `harness.json`. A 0.98.x Guild keeps its settings in that file
(`version`, `roles`, `commands`, `visual`, `gates`, `sprint` with its history …) — the engine cannot read it, and
init must neither fail on it nor write over anything the 0.98.x Guild left (role files, CLAUDE.md, standards,
knowledge, the evolve ledger, memory, the gate's rules). The engine moves it — dry run, the human confirms, then the
real run. Hold `<owner>/<repo>` (P0 step 4 — run it now if it has not run; no GitHub repository → `local/<folder name>`,
and the dry run's `labels` line then says they were not read). When GitHub must not be read from this session (a
trial run by a coordinator), add `--no-labels` to both calls: no GitHub call at all, and the `labels` line says
`not asked: --no-labels` — P2 step 7 makes the labels either way.

1. **Dry run** (its own Bash call; reads the checkout and GitHub's label list once, writes nothing):
   ```bash
   python3 -I <<SKILL_DIR>>/engine/engine.py init migrate --repo <owner>/<repo> --json
   ```
   - `state: none` / `initialized` and `inherit_from: null` → nothing to migrate: back to P0 (step 2 when
     `harness.json` exists, else P1). A `notes[]` line saying the development channel's folder is left over: show it.
   - `inherit_from` set (C12 — the retired development channel's validated engine settings, with or without a 0.98.x
     `config.json`): the plan below also has `replace` config.json (those engine settings: how many old names it
     renames, `followups_dry_run` taken out — follow-up Issues are filed from now on), `write` procedures/ (moved,
     content the same), a role file it carries or not (`notes[]`), and `delete` for every file of the old folder.
     Show those lines too and say that **P2.9 is not needed** — the engine settings are already the validated ones.
   - `state: migrated` → moved already on this machine: offer **P2.9 alone** (P0 step 2).
   - exit 4 (`refused: …`) → show the line and **stop**; nothing was written. (A `harness.json` without this
     machine's record, a `config.json` that is no JSON object, a `sprint.history` that is no list — a human decides.)
   - `state: legacy` → show the human the plan, **in the `$1` language**, line by line from the answer: every
     `changes[]` entry (`write` harness.json — the version it keeps, language, roles, commands, capacity, how many
     history entries are copied as they are; `change` config.json — `gates` taken out, and when it says `gates.enabled was false` say
     plainly that **the commit gate was off and will be on**; `update` the gate script; `hook`; `add` .gitignore
     lines), every `kept[]` line, the `labels` line, `not_carried[]` (what harness.json does not take and why),
     `notes[]`, and the `backup` folder. Say that `config.json` stays the 0.98.x file until P2.9 replaces it, and that
     the engine refuses to run an Issue until then.
2. **Confirm** — one `AskUserQuestion`: migrate now (the plan above) / not now. Not now → stop; nothing was written.
   Never migrate in an unattended run.
3. **Run it** — its own Bash call, **outside the sandbox** (`dangerouslyDisableSandbox: true`: it rewrites the
   pre-commit hook under `.git/`, as step 6 does):
   ```bash
   python3 -I <<SKILL_DIR>>/engine/engine.py init migrate --repo <owner>/<repo> --apply
   ```
   Exit 4 → show its line; whatever it had written is put back from the backup. Exit 0 → it copied every file it
   changed into the backup folder first (`manifest.json` there lists them — undo = copy them back and delete
   `harness.json`), then wrote them.
4. **Then**, skipping P1, P1.5 and the rest of P2 (every file they would write exists and is kept):
   - P2 step 2 with `init roles` — only to report the role files (a missing one is written only where the channel
     writes role files — composed into a stage from step 1's `harness stage` and put with `harness put --mode init`;
     existing ones are never touched);
   - then `init profiles --apply` (P2 step 2's last item) — the role profiles of the role files that exist (a
     missing one is written, an existing one's plugin keys refreshed; a carried role text there is kept);
   - P2 step 7 (labels — `--force` keeps the existing ones and refreshes their color
     and description);
   - Ask the human to **commit** the migration (harness.json, the changed config.json / .gitignore / gate script, a
     changed hook-manager config, the role profiles) — P2.9's draft is of the commit at HEAD;
   - with `inherit_from` set: ask the human to commit the changed **and deleted** files too, then only `init doctor`
     (its `settings` line says they are present — expected) and, if the human wants, `init propose --compare`
     (nothing is written); **no** P2.9 — skip the next item;
   - **P2.9 in full** — `init doctor` now says `settings: "absent"`; the draft tool reads the 0.98.x `commands`, `visual`
     and `engine` keys from the committed `config.json`; `init write` replaces that file with the engine settings
     (one more copy of it goes into the backup folder first) and writes `procedures/`, `roles/leader.md`;
   - P4 reports the migration's lines (what was written, kept, not carried, the backup folder) in the summary, and
     says the next step is **`/gld update`**: `harness.json` keeps the version the 0.98.x settings had (or `0.0.0`),
     never this plugin's — neither the migration nor this step writes the `CLAUDE.md` block, the role personas'
     central region or the settings.json hooks, and `update` brings them and then bumps the version (update.md step 2
     `Config`). A version stamped here would have made that update stop at "최신입니다".

---

## P3 — Confirm pass (optional, skippable)

Offer to confirm the drafted standards now (draft→confirm→enforce):
- Show the user each `docs/standards/*.md` draft summary.
- For each, ask: keep as `draft`, or flip to `confirmed`? (Skippable — "confirm later with a manual edit or a future audit.")
- On confirm: change the file's frontmatter `status: draft` → `status: confirmed`.
- Confirming a *standards doc* (`charter.md`, `architecture.md`, etc.) never itself toggles any gate — these are advisory, read by roles as judgment context, not mechanically enforced. (The gates that *do* mechanically block — `gate_precommit.py`'s secret/verification checks — are wired separately in P2 steps 1/5/6 above and are already `status: confirmed` from day one, independent of this pass.) So this step only sets intent — but it is the honest place to lock standards while the human is in the loop.

Default if the user skips: everything stays `draft`.

---

## P3.5 — Harness readiness audit + remediation proposals

Run a **full readiness diagnostic** (the first run of what `/gld audit` will later repeat) so the user knows what the project is missing for `/gld` to work well, and can turn gaps into issues. Skippable, but on by default.

### 1. Diagnose (read-only)
Spawn the readiness atom as a sub-agent:
- `subagent_type`: `general-purpose`, `model`: `sonnet`, `description`: `readiness audit`
- `prompt`:
  > Read `<<SKILL_DIR>>/commands/atoms/audit_readiness.md` and execute it. Use the P1 scan findings for this repo: <inline the six findings summaries, incl. hotspot>. GitHub: <`<owner>/<repo>` · "no GitHub repository" · "GitHub unreadable — <gh error>", from P0 step 4>. Return exactly one `>>> RESULT <<<` line with the findings JSON.
  > `GATE_SCRIPT` = `<<SKILL_DIR>>/gates/gate_precommit.py` — substitute the resolved absolute path into this line before spawning; the sub-agent cannot resolve `<<SKILL_DIR>>` itself, and the atom's secret and hook checks need it.

Parse the findings JSON. Groups: 검증 신호 · 정적 게이트 · CI · GitHub 워크플로 · 위생.

### 2. Report (always)
Render a readiness report grouped by category, each gap as `[SEVERITY] title — why(Guild에 필요한 이유) → remediation`. **On screen, show only BLOCKER/MAJOR gaps plus the summary count** (MINOR as a count — Step 4 says why); the persisted file below carries every gap, MINOR included. Then **persist** it (in the config `language`) so it is not lost and a future `/gld audit` can diff against it: Write it into the stage as `<stage>/guild/readiness-report.md`, then put it — `harness put --repo-dir <repo-root> --mode init --stage <stage>` (a dry run, then `--apply`; the files step 2 put show as `keep`) — so it lands at `.claude/guild/readiness-report.md`. Include a header noting the scan date and that hygiene checks are a **light heuristic**.

### 3. 위생 deep scan (opt-in)
If the hygiene group ran only the light heuristic, offer: "전용 시크릿 스캐너(gitleaks)로 정밀 검사할까요? (미설치 시 설치 동의를 받습니다)".
- On yes + not installed → ask explicit consent to install (system change), then install via the platform's package manager as its own simple Bash call (e.g. `brew install gitleaks`). If the user declines the install → skip deep scan, keep light findings.
- Run `gitleaks detect` (read-only, its own Bash call) and fold new findings into the report. **Never print secret values** — reference file/line only.

### 4. Remediation (a stated verdict per gap, then one confirm — INV1)
Every **BLOCKER/MAJOR** gap gets **exactly one verdict, stated before any question** — the same binary discipline as `review.md` Step 4 and `audit.md`'s `이슈 생성 필요` / `지금은 불필요`. Never present a menu of handling options and ask the human to pick ("어떻게 처리할까요?") — that hands back the very call this step exists to make. **Dedup first**, so the verdict is true when it is said: search open issues for a `guild:harness` issue carrying the same gap `id` marker (`<!-- guild:harness:<id> -->`), e.g. `gh issue list --repo <owner>/<repo> --label guild:harness --state open --search "guild:harness:<id> in:body" --json number,title`. The verdict is then mechanical:
- **`등록 불필요 — #<n>이 이미 다룸`** — the dedup found one.
- **`로컬 수정으로 해결`** — only when a **safe, reversible** local edit closes the gap **completely** (e.g. `gate-hook-not-executable` → `harness install --repo-dir <repo-root> --mode init --only hook --apply`, which makes the hook it names executable). Nothing is left to track, so no Issue.
- **`이슈 등록 필요`** — every other BLOCKER/MAJOR gap. This includes a **committed or inline secret**. For `committed-secret-file` the local part (`.gitignore` + `git rm --cached <file>`) is offered in the same confirm; for `inline-secret` the file is ordinary source, so **never** offer `git rm --cached` (the next commit would delete the source file) — its local part is guide-only: move the token out of the source into env/config. Either way the local part does not close the gap — history purge and key rotation are irreversible (INV3) / external and stay **guide-only** (print the steps; **NEVER auto-run** `git filter-branch`/filter-repo or rotate keys), and the tracking Issue is what records that they are still owed.

**No GitHub repo** (P0 step 4 continued in harness-only mode) → there is nowhere to register an Issue and nothing to dedup against, so `이슈 등록 필요` is not a verdict this run can keep: skip the dedup, give such gaps **`기록만 — GitHub 레포 없음`** (the report on disk is their record), and still offer `로컬 수정으로 해결` items.
**GitHub unreadable** (P0 step 4) is not that case: the repository exists, so the gap still needs its Issue and the dedup cannot run now. Keep **`이슈 등록 필요`**, create nothing, and list those gaps in P4 as not registered yet (the `gh` error, and `/gld audit` registers them once `gh` works).

Hedging words ("권장", "선택", "가능하면", "검토 바람") are **banned in the verdict**. **MINOR gaps are not presented** — no item, no "참고로": by the rubric they are nice-to-haves, and listing them dilutes the gaps that need action. They get exactly one line, `등록 불필요 <n>건 (MINOR — 리포트에만 기록)`, printed even when `<n>` is 0; the full list stays in `.claude/guild/readiness-report.md`. If the human asks for them, show them then — do not offer.

One batched prompt (localized per `config.language`):
```
[BLOCKER] no-test-command — <왜 Guild에 필요한지> → 이슈 등록 필요
[BLOCKER] committed-secret-file — <file> → 이슈 등록 필요 (+ 로컬: .gitignore 추가 · git rm --cached)
[BLOCKER] inline-secret — <file>:<line> → 이슈 등록 필요 (+ 안내: 토큰을 env/config로 옮김)
[MAJOR] no-ci — <왜> → 등록 불필요 — #12가 이미 다룸
[BLOCKER] gate-hook-not-executable — <왜> → 로컬 수정으로 해결
등록 불필요 3건 (MINOR — 리포트에만 기록)
위 판정대로 진행할까요? (항목별로 빼거나 바꿀 수 있습니다)
```
On confirmation, carry out each confirmed item:
- **`이슈 등록 필요`** → via the temp-file pattern, `gh issue create --body-file <path> --label guild:harness` (+ `type:refactor`/`type:chore` if those labels exist — `gh label list --limit 200 --json name`). Title = the gap; body = the `<!-- guild:harness:<id> -->` marker · gap · why it helps Guild · acceptance criteria (for a secret: the guide-only purge/rotation steps). ⚠ **Verify each create landed** (`_handoff.md` Section F): no URL printed means the Issue does not exist — say so for that gap; never list it as created. These issues are then developable with `/gld dev`.
- **`로컬 수정으로 해결`**, and `committed-secret-file`'s local part (`.gitignore` + `git rm --cached`) → apply it; `git rm --cached` is a staging change, so name the file before running it. `inline-secret`'s local part is **printed as guidance only, never applied** — init does not edit application source.

Items the human leaves out are not an error. If the human skips remediation entirely, the report on disk still records everything.

---

## P3.9 — Placeholder sweep (deterministic, before reporting success)

Output convention 2 says never to leave a literal `{{TOKEN}}` in a generated file, but nothing
verified it. A surviving `{{CODE_STYLE}}` in a standard is not cosmetic: every role reads that file
as a hard constraint, and it teaches the model that the repo's style is the
literal string `{{CODE_STYLE}}`. Check, don't assume — one Bash call:

```bash
grep -rn "{{" docs/standards CLAUDE.md .claude/settings.json
```
When step 2 wrote role files, grep those files too (`grep -n "{{" <the agent files this run wrote>`) and confirm the
persona skeleton survived the write — **only for the files this run wrote** (a pre-existing file is kept as it is), one
Bash call; skip it when the run wrote none (`--file` with no argument is a usage error, exit 64):
```bash
python3 <<SKILL_DIR>>/commands/atoms/persona_migrate.py --mode check --anchor '<the project-specialization heading this run rendered>' --file <the agent files this run wrote>
```
Every line must start with `ok:`; exit `3` = a `FAIL:` — `update.md` rule 3b maps each `FAIL:` string to its cause and
repair. `--anchor` is required even for `ko` (pass the heading you rendered). Fix the file before reporting success.

- **No output** → clean; proceed to P4.
- **Any hit** → for each, fill it now from the P1 scans / P1.5 interview, or replace it with an
  explicit localized note (`(미정 — 추후 확정)` / `(TBD)`). Re-run the grep until it is empty.
  Report in P4 which files needed a second pass — a token that survived the first write is a
  signal about that template, worth a `/gld contribute` flag if it keeps happening.

Also confirm the settings file actually parses (its own Bash call — a malformed `settings.json`
silently disables the gate hooks it carries):

```bash
python3 -m json.tool .claude/settings.json
```

Non-zero exit → fix it before reporting success; the harness is not installed until this parses.

---

## P4 — Summary

**Report what verification shows, never what was intended.** Each line below states that something exists on disk — so check it before writing it (P3.9 already confirmed the generated files carry no leftover placeholders and that `settings.json` parses; `git status` confirms the harness is visible to git). An install reported as complete when a step silently failed is worse than an obvious failure: the human then believes the enforcement layer is in place when it is not. If anything from the completeness set is missing, say which, and that init is **partial** — do not round up to success.

Report what was installed:
- Engine settings (P2.9): written and checked (`config.json`, the usable templates, `roles/leader.md` — **not committed yet**: the human reads `report.md` and commits), or why not (which question is open, which command is red, which canary failed). Name `unusable` templates and `not_checked_locally`.
- Roles: which role files this run wrote (`write`), which existed and were kept (with their `differences`), which are still missing (`roles_missing`) — with `writes_role_files: false` none is written.
- Standards: 5 drafts at `docs/standards/` (note which are `draft` vs `confirmed`).
- Harness: `CLAUDE.md` (created or merged), `.claude/settings.json` (created or merged), `.claude/guild/` state skeleton. Note whether `.gitignore` was reconciled (P2 step 0) so `.claude/` harness is committable — and confirm the harness is visible to git (`git status` shows it), since ignored files silently look "not created".
- ⑥ Knowledge baseline: `.claude/guild/knowledge/index.md` + `facts/` seeded from the scans (hotspots · co-change · coupling) — or why not: `index.md` existed and was kept. Note the seeded slice count; `evolve` grows it from here.
- 강제층 게이트 (M3): `.claude/guild/gates/scripts/gate_precommit.py`, wired three ways — `.git/hooks/pre-commit` (**authoritative**), `PreToolUse(Bash)` (early warning), `PreToolUse(Edit|Write)` (control-file guard). Blocks committing secrets / weakening verification; + PreToolUse 가 명령 줄 텍스트의 백틱 치환·Issue 본문 묶음 저장을 막음 (`shell-text` · `bodies-save`). No off-switch in guild-plugin's settings (a person's emergency switch only — `_invariants.md`). **State the two honest limits**: `.git/hooks/` is not tracked, so a fresh clone needs `/gld update` to reinstall the hook; and `git commit --no-verify` skips it. If step 6 found a non-empty `core.hooksPath`, say that the authoritative layer is **not** active and what to do about it.
- Labels: 11 `guild:*` (analyze, design, execute, test, qa, done, child, children, harness, needs-human, sprint) (or "skipped — no GitHub repo": `n/a`, not partial; or "not done — GitHub unreadable: `<gh error>`": partial).
- Readiness audit (P3.5): report at `.claude/guild/readiness-report.md` — summarize the gap counts (BLOCKER/MAJOR/MINOR) and list any `guild:harness` issues created (by number — only those whose create printed a URL), local fixes applied, and `이슈 등록 필요` gaps the human left out.
- Next steps: "`/gld dev <issue>` to develop a GitHub Issue end-to-end (including any `guild:harness` remediation issues). `/gld status <issue>` to check progress. Day-1 agents are intentionally rough — they improve as you work (evolve, a later milestone)."

---

## Partial-failure repair (not a hard dead-end)

`init` is additive and idempotent per-file. If it is interrupted, re-running detects `.claude/guild/harness.json` at P0 and reports "already initialized." To repair a partial install, the completeness set is everything P2 creates: `harness.json` + (P2.9) `config.json`, `procedures/*.yaml`, `roles/leader.md` + the role profiles `init profiles` names (`roles/<role>.md`) + 5 standards + `docs/adr/0000-template.md` + `docs/specs/.gitkeep` + CLAUDE.md guild block + settings.json allowlist **+ both PreToolUse gate hooks + an executable `.git/hooks/pre-commit`** + the `guild:*` labels created by P2 §7 (currently 11) (⚠ with **no GitHub repository** — P0 step 4 — the labels and P2.9's files are `n/a` for this repo, not missing pieces; with GitHub **unreadable** they are missing) + `knowledge/` baseline (index.md + facts/ — only where the channel writes knowledge) + `gates/` (gate_precommit.py + rules + dismissed.md + findings.json) + `evolution-log.md` + `overlay/.gitkeep` + `.claude/guild/.gitignore` + `memory/.gitkeep`. Re-running does not auto-repair in M1 (P0 stops early) — instead, report any missing pieces from the completeness set in P4 so the user can address them, or delete `.claude/guild/harness.json` to force a clean re-init. P2.9 alone can be repeated at any time while `config.json` does not exist (`/gld init` resumes its draft and answers).

## Hard rules (safety)
- **Additive only** (INV4): existing files are merged/preserved, never clobbered — `init` writes only the missing role files `init roles` names (none where the channel does not write role files), never rewrites one it did not create, and never overwrites engine settings. CLAUDE.md via markers; settings.json via key union; existing `docs/standards/*` are not overwritten.
- **No command text from you** (§7.10): the engine settings come from `engine.py init` only; an answer is the human's own words.
- **Read-only scans** (P1) — no code changes during analysis.
- All Bash per `_bash_rules.md`; all file bodies via the Write/Edit tools — and **nothing under `.claude/` or the git hooks folder with them**: there you compose into the stage and `engine.py harness put` writes it, or `engine.py harness install` writes the plugin's files (`commands/engine/harness.md`). The one exception is step 2b's hook-manager config, which a person approves.
- **Work where the files go — nowhere else.** A template is Read and its filled text written with one Write at its destination: the stage (`harness stage`) for a `.claude/` file, the repository path otherwise (P2 step 1). No working copy, no helper script, no folder of your own (a `/tmp/…` you make, anything inside `<<SKILL_DIR>>`), no Bash `cp`/`mv`/`mkdir`/`touch` outside the repository, the stage included — Claude Code asks before such a write, and a run nobody answers refuses it (1.5.1 sandbox: a `cp` of the role templates into the stage and of `CLAUDE.md.tmpl` into a `/tmp` folder of the model's own were both refused).
- **A refused write stays refused.** Claude Code protects `.claude/` and the git hooks folder: each write there waits for a person's approval, and a run where nobody can answer (`claude -p`) refuses it. Then stop that item and report it with its path — never retry it another way: no script you write, no copy staged in another folder, no other tool or shell command for the same path. (The engine commands this file names — `engine.py init …`, `engine.py harness …` — write there by design; that is not a retry. A `refuse` line of `harness put` is not a refused write either: fix the staged file it names and put again.) Re-run where a person approves, or name the missing items in P4.

> **Edition values (readiness T2):** role files (`.claude/agents/*.md`) are written where `writes_role_files` is on — this edition. (Placed at the end so `init.md:163`-style line citations stay valid.)
