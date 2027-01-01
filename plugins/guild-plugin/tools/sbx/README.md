# Guild sandbox scenarios (`tools/sbx`)

> **Shipped in the public release** (H10, kept 12-22): `promote.py build` does not leave `tools/sbx/` out, so every
> release carries it — a maintainer tool that calls the real `claude` (paid), run by hand before a release; nothing in
> the plugin (skills, commands, engine) runs it, and it holds no private data (synthetic scenarios only).

Runs `/gld init` and `/gld update` end to end in a throwaway repository against a **release build** of this plugin,
then checks invariants. It exists because a headless `/gld update` after the 1.3.0 release was refused the edit of
`.claude/guild/harness.json` in two repositories — nothing ran init / update on a release build before a release.

```bash
P=plugins/guild-plugin
python3 -I -B $P/tools/sbx/sbx.py list                     # the scenarios
python3 -I -B $P/tools/sbx/sbx.py check                    # their files are well formed (free)
python3 -I -B $P/tools/sbx/sbx.py run --dry-run            # repositories + builds, the claude commands printed (free)
python3 -I -B $P/tools/sbx/sbx.py run [NAME …]             # the real run: `claude -p` per step (paid)
python3 -I -B $P/tools/sbx/sbx.py run --from-tag guild-plugin--v1.5.5 --max-budget-usd 5   # 1.5.6: from the last release
```

- **When**: after the rc build of a release, before `promote.py release` (the release procedure's checklist).
  Not part of `run_all` — it calls the real `claude`. Its own unit tests (`engine/tests/test_sbx.py`) use the fake
  claude and are part of the engine suite.
- **Builds**: `base` = `promote.py build` of the development tree (X.Y.Z); `bumped` = the same files at X.Y.(Z+1) —
  the next release as `/gld update` sees it. Run it from the development tree (version X.Y.Z-dev.N).
  1.5.6 `--from-tag TAG`: `base` = the release a public tag holds (`guild-plugin--vX.Y.Z` — its `plugins/guild-plugin`,
  read with `git archive` from the development repository's fetched tags; a version X.Y.Z) and `bumped` = this tree's
  release build — init with the last release, then update to the new one: the path a user takes. Refused when the
  tag is not there (`git fetch --tags`), holds no release, or this tree's release is not newer.
  1.5.13, both ways: when this tree's version is released already (its tag is in the repository — `next-dev` forgotten) the
  builds are made but `sbx: warning: …` goes to stderr before any claude call and into the report's `warnings`.
- **Cost cap** (1.5.6): `--max-budget-usd USD` is given to every claude call (`claude --max-budget-usd`; the runner
  owns the flag — a scenario's `claude.args` may not set it). A step the cap stopped (`error_max_budget_usd`) is
  INCONCLUSIVE — the plugin was not observed to the step's end — and the scenario's later steps are not run.
- **Clean environment**: a new git repository in a temporary folder, the user's git configuration left out
  (`GIT_CONFIG_GLOBAL`), the engine home in the work folder (`GLD_ENGINE_HOME`), `--setting-sources project,local`
  (no user settings, so no personal allow list and no installed guild-plugin), and `bin/gh` first on `PATH`: reads
  are answered from the scenario, **every write is recorded and fails**. With a GitHub repository, `origin` is its
  GitHub URL but pushes go to a local bare repository (the `no_push` invariant).
- **The stand-in human** (`human.py`, sbxfix): Claude Code protects `.claude/` and `.git` — in `default` and
  `acceptEdits` each write there prompts, and no allow rule (`--allowedTools "Write(.claude/**)"`,
  `permissions.allow`) or PreToolUse hook pre-approves it (measured 2026-12-10, Claude Code 2.1.332). A person
  running `/gld init` approves those prompts; `claude -p` has nobody, so sbx run 1 was refused every harness write.
  Each claude step therefore gets `--permission-prompt-tool mcp__sbx_human__answer` with `human.py` as its only MCP
  server (`--mcp-config`, `--strict-mcp-config`): it **approves** a write whose every target lies inside the
  repository outside `.git` internals (`.claude/` and `.git/hooks` included — Write / Edit / MultiEdit, or one plain
  `mkdir` / `touch` / `chmod` / `cp` / `mv`, a `cp` / `mv` source also in the build) and **refuses** everything else
  (a staging copy under `/tmp`, `.git/config`, a compound or redirected command, any other tool). A refusal is a
  permission denial, so `no_denials` fails as before. No permission check is turned off.
  Each step's prompts are in `prompts.jsonl` and counted in the report (`stand-in human: N approved, M refused`) —
  the writes a headless run (a flow, an unattended `/gld update`) would be refused. Since 1.4.2 init / update write
  `.claude/` and the hook through the engine (`engine.py harness`), so the scenarios expect `approvals_max: 0`: the
  stand-in human stays attached only to measure — one approval is a write the engine does not do yet.
- **Scenario** (`scenarios/*.json`, schema `gld-sbx-scenario/1`): `repo.files`, `repo.github` (null or
  `{repo, labels}`), `claude.args` / `timeout_s`, and `steps` — `run: claude` (`build`, `prompt` lines, `expect`) or
  `run: commit_all` (a commit with the hooks on; a refused commit fails the step).
- **Invariants** (`expect`): `result_ok` · `no_denials` (result.permission_denials, system/permission_denied, a
  rejected tool result) · `plugin_from_build` · `harness_version` (`base`/`bumped`; sbxfix2: with a GitHub repository
  `bumped` needs every `guild:*` label of `init.md` P2 §7 in `repo.github.labels` — every write is refused, so update
  could not create one and would rightly keep the version (`check` refuses it); with `github: null` the label set is
  `n/a` and `bumped` is right — `update.md` step 0a) · `files` {`exist`, `absent`} ·
  `json_files` · `settings_cover_template` · `hook_installed` · `head_unchanged` · `untouched` · `clean` ·
  `gh_writes` (at most N) · `no_push` · `approvals_max` (1.4.2: at most N approvals by the stand-in human — 0 = the
  step needs no person).
- **Verdict**: PASS · FAIL (an invariant broke) · INCONCLUSIVE (claude not found, no session, timeout, a usage-limit
  or login error). Exit 0 / 1 / 3 (2 = usage or refused). A scenario stops at its first FAIL / INCONCLUSIVE step.
- **Records**: `<work>/<scenario>/<step>/{argv.json,stream.jsonl,stderr.txt,verdict.json,prompts.jsonl,human-mcp.json}`,
  `<work>/<scenario>/gh-calls.jsonl`, `<work>/report.json`; a passed scenario's repository is removed (`--keep`
  keeps it), a failed one is kept.
