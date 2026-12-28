# EVOLVE SIGNALS — the engine's signal reader (`engine.py evolve signals`, 1.2.0 E1)

**Read-only.** One call gathers every signal `/gld evolve` grows from, each with an `id` and the links to its
evidence. It changes nothing: it reads the repository's memory files, the engine's ledger and records under
`~/.gld/`, and (unless `--no-github`) the engine's pull requests on GitHub. It writes only the `--json` / `--md`
files it is given, and refuses one inside the repository or the records. (The gate's firing-log reader it calls takes
the repository's `gate-firings.lock`, as evolve's own call of that reader does.)

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py evolve signals --repo OWNER/REPO --repo-dir REPO_ROOT --json -
```

Options: `--since YYYY-MM-DD` (signals on or after that day; default all) · `--no-github` (nothing from GitHub) ·
`--records DIR` (default `<engine home>/records`) · `--json OUT` (`-` = standard output) · `--md OUT` (the counts
only, no bodies). Without `--json -` it prints the counts per kind and each source's status.

| Source | Where | Signal kinds |
|---|---|---|
| `ground-truth` | `.claude/guild/memory/ground-truth.jsonl` | the entry's own kind — `correction` · `verify-gap` · `stagnation` · `accepted-risk` |
| `consolidated` | `.claude/guild/memory/consolidated.jsonl` | the same kinds, all **processed** (an earlier evolve moved them) |
| `gate-firings` | the gate's de-duplicating reader (`<<SKILL_DIR>>/gates/gate_precommit.py --firing-log`), never the raw log | `gate-firing` — one per firing row (`rule`, `action`, `file`); `gate_rules` sums the open ones per rule × action |
| `digest` | the engine ledger, through `commands/atoms/scan_engine.py`'s table | `correction` · `escalation` · `loopback` · `friction` |
| `records` | the engine's Issue logs | `pr-review-rerun` / `comment-rerun` — the leader sent the Issue back after a person's PR review / Issue comment (the leader's note is the summary) · `stop` — every needs_human / needs_leader stop with its class (`metrics`' stop classes) |
| `github` | each engine PR (gh, read only, at most 400 calls / 600 s) | `review-fix` — code changed after the PR at a person's request (the `metrics --github` rule) · `review-item` — each person's review, review comment or PR comment, with its body and a link to it (1.3.0 L8: with the machine's local model and `features.local-llm` on, also `llm_kind` — the local model's checked kind of the item and the words it rests on, a clue like `evolve rules`' `clue`, never a decision; `{status: requested}` until the local model worker answered it — `commands/engine/llm.md`) |
| `knowledge` | the engine's knowledge store (`engine.py knowledge`, 1.3.0 K1) — **only when the repository's settings on its default line turn `features.knowledge` on** (as `evolve-aftermath`; the working folder's file does not count); off, no such source | `knowledge-repeat` — an item the engine collected (an engine record or a role's report, never ⑥) seen in 3 Issues or more and still live: a candidate for a ⑥ fact, a lint or a test (the ladder as usual — the store never writes ⑥); 1.4.1, with `features.knowledge-usage` on there too: `knowledge-unused` (id `knowledge:<item>:unused:<N>`, N the last Issue it was given in) — a ⑥ fact given 10 times or more since a session last named it in its result's `knowledge_used` (`engine.py knowledge usage --unused`): a densify candidate, never a removal by itself |

- **Processed** = the id is in `~/.gld/evolve/<owner>/<repo>/consumed.jsonl` (`consumed`), or the memory entry is in
  `consolidated.jsonl` (`consolidated`). Processed signals are counted (`counts.<kind>.processed`) and listed by id in
  `processed`, never in `signals`. Nothing moves the repository's memory.
- **Ids are stable**: a memory entry's id is a hash of its own fields (the same in both memory files); the others are
  named by what they are (`stop:<issue>:<ts>:<code>`, `rerun:…`, `review-fix:<pr>`, `review-item:<pr>:<kind>:<id>`,
  `digest:<kind>:<issue>:<step>`, `gate:<hash>`, `knowledge:<item id>:<last issue>`; the switched sources' below).
A repeat gets `#2`.
- **A source that could not be read is `없음`** with the reason (`sources.<name>.status` = `missing` / `failed` /
  `skipped`) — never "no signals". GitHub parts that did not answer are listed in `sources.github.unanswered`.

**Contract overrides (1.4.0 P14, `features.repo-contracts`, off by default).** With the switch on in the
repository's settings (its default line), one more source: `contracts` — the repository's
`.claude/guild/contracts/overrides.json` there as `engine.py contracts check` judges it (`override-stale`,
`override-redundant`, `override-unknown-target`, `override-invalid` — a cleanup to propose) and the entries that reached
no session (no Issue for a cap or a method) in the last 10 Issues that ran with the switch (`override-unreached` — a
deletion to propose; `engine.py contracts report`). Ids `contracts:<verdict>:<entry id>:<the file's sha256, 12>`.
Off, the report has no such source.

**Method and code health (1.4.0 merge 2 H1-10, `features.evolve-method` — it requires `repo-contracts`; off by
default).** With the switch on in the repository's settings (its default line), three more sources:
`method-stats` — `engine.py metrics methods` over every repository of the records: a flagged template × step of this
repository that is not engine level (`method-drop-candidate`, `method-add-candidate`, `method-retry-high`, with
`apply` p1-override / p1-unsupported / none and the statistics) and a repeated new-template candidate
(`method-template-candidate`); ids `method:<template>:<step>:<flag>`, `method:new-template:<name>:template-candidate`.
A statistic flagged in two repositories or more is the engine's (watch / the experiment ledger) and gives no signal.
`health` — `engine.py health trend` over the engine home's snapshots: a total grown worse (`health-worse`, id
`health:.:<metric>:<snapshot sha, 12>`). `health-rejected` — a `guild:health` issue of the proposal ledger closed as
not planned (`health-rejected:<issue>`, with its path). Off, the report has no such sources.

**After the merge (1.3.0 V13, `features.evolve-aftermath`, off by default).** With the switch on in the
repository's settings (its default line), one more source: `aftermath` — what became of the engine's merged PRs
(`engine.py metrics aftermath`): a `post-merge-fix` signal for each follow-up fix that changed lines an engine PR made
within 60 days of its merge (blame of the fix's lines), and a `post-merge-revert` for each revert, with the PR, the
fix PR and the Issue as links. Off, the report has no such source.

# GOALS SHOW — the repository's goals (`engine.py goals show`, 1.4.0 G1)

**Read-only.** One call reads the repository's goal document **on its default line** (origin/HEAD, origin/main, … —
the commit `features` switches are read at; the working folder's files never count) and gives every goal, non-goal,
value and success metric a stable id. It writes only the `--json` / `--md` files it is given, and refuses one inside
the repository. The engine never writes a goal document — it is a person's (EV1); evolve only adds a `decide:` line.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py goals show --repo OWNER/REPO --repo-dir REPO_ROOT --json -
```

Options: `--ref REF` (another line to read) · `--json OUT` (`-` = standard output; schema
`engine/schemas/goals-v1.schema.json`) · `--md OUT` (the item table). Without `--json -` it prints where the goals
came from and the ids per kind — or, with no goal at all, `목표 문서 없음` and the `decide:` line on its first two lines.

| Order | Source | What is read |
|---|---|---|
| 1 | `.claude/guild/goals.md` | when it exists, the only source of goals, non-goals and values (the charter is not read) |
| 2 | `docs/standards/charter.md` | else: its 「목표 & 우선순위 / Goals」 「논스코프 / Non-goals」 「밸류 / Values」 sections (names: `engine/data/goals/sections.json`, ko · en; 「성공 지표 / Success metrics」 too) |
| 3 | `.claude/guild/fitness.json` `goals[]` | the success metrics: `text`, `baseline`, `target`, and what a person wrote — `current`, `at` |
| 4 | goals.md front matter `sources:` | at most 3 repository-relative `.md` files (roadmaps, plans), 64 KiB each: their headings and list lines (a PDF is not read — a person moves it to markdown) |

- **Items**: a section's list items (numbered too, with their indented continuation lines), or its paragraphs when
  it has no list. `kind` = `goal` · `nongoal` · `value` · `metric` · `source`; `at` = `file:line`.
- **Ids are stable**: `goal:<8 hex>` = a hash of the kind and the text with every blank and the list mark taken out —
  re-wrapping a line or changing `-` to `*` keeps it; changing a word makes a new id.
- **`status`** is the document's front matter (`confirmed` / `draft`): with `draft`, evolve proposes at most one
  `issue` and says "초안 목표 기준". `documents[]` has each file's sha256 (first 12).
- **`empty`** = no goal item (no document, or an empty goal section; an empty goals.md does not fall back to the
  charter): evolve proposes no goal-based work.

# EVOLVE RULES — the engine's rule lister (`engine.py evolve rules`, 1.2.0 E2)

**Read-only, clues only.** One call lays out the repository's prose rules bullet by bullet, so evolve can judge which
to turn into a check, shrink or delete. It judges nothing: every field below is a count or a word match, and the rule
itself is at `file:line`. It writes only the `--json` / `--md` files it is given, and refuses one inside the
repository.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py evolve rules --repo-dir REPO_ROOT --json -
```

Options: `--json OUT` (`-` = standard output) · `--md OUT` (the counts, the single-evidence rules, the duplicate groups
and the clues, no rule text). Without `--json -` it prints the counts.

- **Rule files**: `CLAUDE.md` · `AGENTS.md` · `docs/standards/**/*.md` · `.claude/agents/*.md` ·
  `.claude/guild/roles/*.md` (a pattern with no file is listed in `missing`). A rule is one bullet (`-` `*` `+` `1.`)
  with its continuation lines — not a table row, not inside a code fence — with its `section` (the nearest heading or
  bold-only line) and `block` (`persona` inside the role file's `guild:persona` part, `habits` under
  `guild:persona:habits`).
- **`issues`**: the distinct `#N` / `PR #N` the rule cites — not `evolve #N` (an evolve round), not `AC #N`, not one
  inside `code` (an example). `single_evidence` = exactly one; the top-level `single_evidence` list puts together,
  per issue, every rule that cites only it (one case copied into several files).
- **`duplicate_group`**: rules of different files whose normalised text is alike — character 3-gram Jaccard ≥ 0.5,
  or the shorter one inside the longer ≥ 0.85 — grouped in `duplicates` with each pair's numbers.
- **`enforced_by`**: a clue that a check may already enforce the rule — the rule names one of the repository's checks
  (`command` — a config `commands` name, `script` — a script a command or lefthook runs, `gate-rule` —
  `.claude/guild/gates/rules/*.md`, `guard-test` — `test/**/*guard*`, `lint` — an `analysis_options.yaml` linter rule
  or analyzer error, `lefthook` — a lefthook command, `ci` — a `.github/workflows` file) by its name (`by: name`; a
  one-word name only as `` `code` ``), or uses every one of its two or more words (`by: words`). A clue is not a
  verdict: whether the check covers the rule is evolve's call.
- **`authored`** (1.2.0 EV1, word_app evolve #33): evolve judges only the rules Guild wrote. `human` — the rule is in
  the charter (`charter.md`), or a line of it comes (`git blame -w` of the checkout) from a commit Guild did not make,
  is not committed yet, or cannot be blamed (no git, an untracked file; `sources.authored` says which). Guild's
  commits: a subject naming `evolve #N` (`＃` too), a `(guild)` scope, the commit that adds `.claude/guild/config.json`
  (init — the human words it), a commit carrying `docs/specs/<N>/` (a Guild Issue run). A `human` rule has
  `authored_why` (`charter` · `<sha> <subject>` · `uncommitted` · git's words), is never `single_evidence`, has no
  `enforced_by` and no `duplicate_group` — it is on no list, only counted: `counts.human_excluded` (`--md`:
  `사람 저작 제외`).

# EVOLVE CHECK-PROPOSAL — the proposal checker (`engine.py evolve check-proposal`, 1.2.0 E3)

**Read-only.** evolve writes each proposal as JSON in the form `engine/schemas/evolve-proposal.schema.json` (one
object, or a list of them in one file) and checks it before anyone sees it. The ladder it judges a theme on is
`engine/data/evolve/ladder.json`: `lint` → `test` → `run-step` → `prose`, the first rung that can hold the rule.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py evolve check-proposal PROPOSAL_FILE
```

Options: `--signals FILE` (an `evolve signals --json` output — every evidence id that is not a `rule:` id must be in
it) · `--rules FILE` (an `evolve rules --json` output — every `rule:` id must be in it, and a target's `rule` must be
at the target's file:line) · `--repo-dir DIR` with `--rev REV` (1.4.0 P12 — the repository's checkout, read at REV,
default the first of `origin/HEAD`, `origin/main`, `origin/master`, `main`, `master`, `HEAD` that resolves: an
`override` proposal is checked on its contract overrides and settings there) · `--goals FILE` (1.4.0 G1: an
`engine.py goals show --json` output — needed by an `issue` proposal) · `--all-sections` (1.5.0: the Applies line of
every ⑥ facts section the proposal's files leave, not only of new ones — `fact-applies` below). It prints one row per proposal — id, kind,
통과 / 거부, the reasons as `code` text — and exits **0** when every proposal passes, **1** when one is rejected, **4** (refused) when the file cannot be checked.

| Kind | Must carry |
|---|---|
| `lint` · `test` · `run-step` | `check` {`files` (path, `add`/`edit`/`delete`, `content`, `removes`, and for an `edit` the exact `replace` [{`old`, `new`}] / `append`), `command`, `message` {`why`, `instead`}}; `run-step` also `name` (the `commands.<name>` of the engine's settings, `.claude/guild/config.json`) and `procedures` (`file`, `id`, `run`, `after`) — and the `edit`s of the settings and of each procedure file among `check.files` |
| `prose` | `targets`, `edits` (the exact change at every target file) and `why_not_checkable` — one reason for each of `lint`, `test`, `run-step` |
| `convert` | `check` with `rung` (`lint` / `test` / `run-step`), targets naming the existing rule's `rule:` id |
| `shrink` | `shrink` {`enforced_by`, `green_command` (shows the check green on main), `replace_with` (the one line left, or null)}, targets with `rule:` ids, `edits` |
| `delete` | `delete_reason` {`basis`: `single-evidence` · `counterexample` · `conflict` · `enforced` · `stale`, `detail`, `refs`}, targets with `rule:` ids, `edits` |
| `engine` | nothing in the repository: no `targets`, no `check`, no `edits` (it goes to the proposals box) |
| `override` | 1.4.0 P12: `override` {`entries` (contract override entries — `commands/engine/contracts.md` — each `by: evolve #<n>`, written against today's plugin), `texts` (`{"text/<id>.md": text}` of the ones that need a text), `remove` (ids taken out)}; no `targets`, `check` or `edits`. For a rule of one engine step (a `task:` append instead of a role file's prose), a check or read a step should have, a cap lowered, a method; a lint / test / run-step that can hold it comes first |
| `method` (1.4.0 merge 2 H1-10) | a method change from `method-stats` / `health` / `health-rejected` signals, with `prediction` {`text`, `saved_cost_share`, `escapes_fewer`}: either `override` — one contract override entry, nothing removed (a stricter change: a step check or read, an always-kept step, a lowered cap, a method), applied as an `override` is — or `unsupported` {`reason`: `p1-unsupported`, `change`: `drop-step` · `loosen` · `new-template` · `other`, `target`} — a drop or a loosening P1 does not carry (decision H-12), a proposal for a person, nothing written |
| `issue` (1.4.0 G1) | new work a goal lacks — a `guild:proposal` issue (`evolve issues`), nothing in the repository: `title` (≤120), `work_kind` (`feature` · `bug` · `docs`), `goals` (goal ids), `nongoals_checked` (**every** non-goal id of the document), `effect`, `size` (`S` · `M` · `L`), `risk`, `ac` (2–6 lines); no `targets` / `check` / `edits`. 1.4.0 merge 1: `work_kind` `refactor` — a behaviour-preserving refactor or safety net of one file (H1's health): `path` (the repository file) instead of `goals` / `nongoals_checked`, a `guild:health` issue (EVOLVE ISSUES); another work kind has no `path` |

**What is written is in the proposal (1.2.0 E5c).** `engine.py evolve apply` (below) writes exactly the proposal's
file entries into the run's worktree — an unattended session's Edit tool cannot write `.claude/` (word_app evolve #33).
A file entry is `{path, action}`: `add` writes `content` whole (no `content` = the code is a follow-up issue, nothing
written); `edit` applies `replace` in order — each `old` must be found **exactly once** in the file as the earlier
replacements left it, `new` takes its place (`""` takes it out) — then `append` at the end; `delete` removes the file.
`content` / `removes` of an `edit` are words the weakening check reads, never written.

Every proposal has `id`, `kind`, `summary` and `evidence` (E1 signal ids, E2 `rule:` ids, and the durable findings of evolve's own scans, which no engine output holds: `git:<sha>` — a revert or hotspot commit, `pr:<number>` — a PR closed unmerged, `ci:<workflow>` — a recurring CI failure, `doc:<path>` — a readiness-report gap or a `docs/specs` fact; `--signals` does not look those up). Reason codes:

- `format` — the schema, read against the proposal's own kind (a field another kind owns is "not allowed").
- `script` — a run-step whose `command` runs no file of `check.files` that has its `content`: the script must be in
  the proposal. `procedure` — a procedure line whose `run` is not `check.name`, or whose `file` is not under
  `.claude/guild/procedures/`.
- `message` — a run-step script, or a test written in the proposal, that does not contain `message.instead`: the
  check's failure must say what to write instead. `test-file` — a `test` check without a test file.
- `not-prose-file` — a prose / shrink / delete target that is not a `.md` rule file.
- `delete-basis` — `conflict` without another rule's `rule:` id in `refs`; `single-evidence` without the one issue
  (`#N`, an issue / PR link) — or, with `--rules`, a rule that cites more or fewer than one issue.
- `weakens` — **refused whatever else holds (evolve INV2)**: a shrink / delete of a test, gate or check file; a check
  file deleted or with lines taken out (`removes`, or an `old` line its `new` does not keep); `--no-verify`, `|| true`, `continue-on-error`, a silenced lint
  (`ignore_for_file`, `// ignore:`, `noqa`, `eslint-disable`), a skipped or focused test, or — in a linter's settings
  — a rule turned off / lowered or an `exclude`, in added text, `check.command` or `shrink.green_command`.
  Test, gate and check files: `test/`, `tests/`, `*_test.*`, `test_*.py`, `*.test.*`, `*.spec.*`, …,
  `analysis_options.yaml`, eslint / ruff / flake8 settings, `.claude/guild/gates/`, `.claude/guild/config.json`,
  `.claude/guild/procedures/`, lefthook, pre-commit, husky, `.github/workflows/`.
- `human-authored` — **refused whatever the kind (1.2.0 EV1)**: a target at the charter (`charter.md`) or, with
  `--rules`, at a rule `authored: human`; an edit (`replace` / `removes`) taking out or rewording a line of the
  charter or the first line of a human rule (compared on its start, no bullet mark); a file holding one deleted.
  evolve never deletes, shrinks, points away or rewrites a line a human wrote — without `--rules` only the charter
  is known, so the run checks with it.
- `unknown-evidence` · `unknown-rule` · `target-not-rule` — with `--signals` / `--rules` only (`git:` `pr:` `ci:` `doc:` are never looked up).
- `override` · `contracts-off` · `repo-unknown` (1.4.0 P12, an `override` proposal): `override` — the repository's
  `.claude/guild/contracts/overrides.json` at `--rev` with the proposal applied is one the engine's start would refuse
  (the problems `contracts check` shows), an added entry is not `current` (written against another plugin) or not
  `by: evolve #<n>`, a `texts` file no added entry names, a `remove` id the file does not have; `contracts-off` — that
  commit's settings have `features.repo-contracts` off (the engine would not read it); `repo-unknown` — no
  `--repo-dir` (an override cannot be checked without the repository). A `remove` of an entry still in force (not
  `redundant` / `unknown-target`) without a `delete_reason` is `weakens`; of a `by: human` entry, `human-authored`.
- `method-off` · `method-evidence` · `one-change` (1.4.0 merge 2 H1-10, a `method` proposal; its `override` form, like
  an `override`, needs `--repo-dir`, else `repo-unknown` — an `unsupported` one writes nothing and is checked without
  it, `method-off` then only when `--repo-dir` is given): `method-off` — that commit's settings have `features.evolve-method` off (or
  `repo-contracts`, which it requires); `method-evidence` — no `method:` / `health:` / `health-rejected:` signal id
  among its evidence, or an `unsupported` `drop-step` without a `method:<template>:<step>:drop-candidate` id;
  `one-change` — an `override` of more than one entry, or one that removes (a method change only adds or tightens). Its
  `override` is checked as an `override` proposal's (`override`, `contracts-off`, `weakens`, `human-authored`).
- `fact-applies` (1.4.1 know ①, with `--repo-dir` only, when that commit's settings have `features.knowledge-triggers`
  on — it requires `knowledge`): a new `## ` section a file entry adds to a ⑥ `.claude/guild/knowledge/facts/*.md`
  without one well-formed `- **Applies**:` line — it starts with when / before / after and names at least one
  `path` / `command` / `error` trigger in backticks, an error of 4 characters or more (`commands/atoms/_knowledge.md`
  Section B). Off, or without `--repo-dir`: not checked. 1.5.0 `--all-sections` (an Applies PR over the sections a
  person wrote): whatever the switch, every section of the file as the entry leaves it — with `--repo-dir` the file
  at `--rev` with the entry's replaces applied, else the entry's own text — whose body has an Applies line is
  checked the same way; an old section without one is fine (Applies is optional there). 1.5.6: `evolve apply`,
  `evolve commit` and `evolve pr` check it too, on the run's base (as an `override` proposal) — before, they read the
  base only for an `override` / `method` proposal, so a facts section without its Applies line went through them
  whenever a person had not run `check-proposal --repo-dir` first.
- `duplicate-id` — a second proposal with the same `id`.
- 1.4.0 G1 — the goal rules (`goal:<8 hex>` ids of `engine.py goals show`; `issue:<n>` an existing issue and
  `web:<url>` a page read in the goal phase are an `issue` proposal's evidence only — on another kind `format`):
  `goal-evidence` — an `issue` without a `goal:` id, or without another evidence that is not `web:` (a signal,
  `doc:`, `issue:`); a harness proposal whose evidence is `goal:` / `web:` ids only (a goal alone never changes the
  harness). `goals-file` — an `issue` checked without `--goals`, or with a goals report that has no goal (목표 문서
  없음). `unknown-goal` — a goal id not in `--goals`, or one in `goals` that is not a goal / metric item. `nongoal` —
  a non-goal id of the document missing from `nongoals_checked`, or an id there that is not a non-goal.
  `issue-cap` — the 4th `issue` proposal of the file and after (the 2nd and after when the document is `draft`).
  1.4.0 merge 1 — a `refactor` issue needs no `goal:` id, no `--goals` and no non-goal comparison (a goal or
  non-goal id it does name is still looked up), is not counted by `issue-cap` (its row caps it), and its `path` with a
  `..` part is `format`.
- `inexact` — what `evolve apply` could not write exactly: an `edit` without `replace` / `append` (or either on an
  `add` / `delete`); a prose / shrink / delete target file without its `edits` entry, or an `edits` file no target
  names; a run-step without the `edit` of `.claude/guild/config.json` or of a procedure file it names.
- `scope` — a path `evolve apply` never writes: of the control files (`.claude/**`, `CLAUDE.md`, `AGENTS.md`) only
  `.claude/agents/**`, `.claude/guild/{knowledge,roles,gates/rules,tools}/**`, `.claude/guild/config.json`,
  `.claude/guild/procedures/*`, the ledger `.claude/guild/evolution-log*.md`, `.claude/guild/overlay/contribute-candidates.md`,
  `CLAUDE.md`, `AGENTS.md` and (1.4.0 P13) `.claude/guild/contracts/**` are evolve's; never `.git`, `.github/`, `.husky/`, `.githooks/`, lefthook, pre-commit,
  `CLAUDE.local.md` or a secret path (`.env*`, `*.pem`, `*.p12`, `*.key`).

# EVOLVE WORKTREE · APPLY · COMMIT · PR — the apply path (`engine.py evolve worktree|apply|commit|pr`, 1.2.0 E5 · E5c)

**evolve's changes reach the repository only as a pull request** — the human's review and merge is the approval, and
the repository's own hooks run on the commit and on the push (never `--no-verify`). The checkout evolve is run from is
not touched: no branch switch, no file written. Everything lives in the run folder `<engine home>/evolve/<owner>/<repo>/run-<n>/`
(evolve Phase 0): `proposals.json`, `follow-ups.md`, `signals.json`, `rules.json` are read from it; `worktree.json` and
`pr.json` are written there, and the worktree itself is its `repo/`. 1.2.0 E5c: `ledger-entry.md` (the run's ledger
entry, evolve's) is read from it too, and `applied.json` (what `evolve apply` wrote) is written there.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py evolve worktree --repo OWNER/REPO --repo-dir REPO_ROOT --run N --base BRANCH
```
A fresh worktree on the new branch `gld/evolve-<n>`, made from `refs/remotes/origin/<BRANCH>` of `REPO_ROOT` (fetch
it first) the way the engine makes an Issue's worktree. **Refused** (exit 4) when run `<n>` is taken — a run heading
`evolve #<n>` in the ledger at that base, a branch `gld/evolve-<n>` in the checkout (local or remote-tracking), or one on
the remote (an earlier run's open or closed PR) — or when the remote-tracking ref is missing. The same call for the
same run gives the same worktree back (`resumed`). Options: `--json`.
The repository's `worktree_prepare` files (its settings at the base — e.g. `lib/env/env.dart`, `assets/data.db`, the
files git keeps out of the repository that its hooks need) are copied from `REPO_ROOT` into the new worktree the way an
Issue's worktree gets them — only where git ignores the path there, so the tree stays clean and the commit never holds
one. It prints `prepared: <paths>` (`worktree.json` `prepared`); settings it cannot read, or a glob that finds no file
in `REPO_ROOT` (1.2.0 DC4), print `prepare problem: …` (`worktree.json` `prepare_problem`) — the worktree still stands,
the hook will say what is missing.
1.5.9 E — **an ended run's worktree goes** (`features.worktree-cleanup`, on by default, read from the base's settings;
no settings there: off). A fresh run's call looks at every earlier run's worktree that opened its PR (`pr.json`) and
whose own ledger heading `evolve #<k>` (no other run's number before it on the heading line) is in the base's ledger
or its archive — the entry is inside the run's one commit,
so only its merge brings it there (no GitHub read). Each is removed like an ended Issue's worktree (worktrees.remove:
`git worktree remove` without --force under the shared git lock, never the branch `gld/evolve-<k>`) unless it has a
change git would lose, a commit GitHub does not have (`pr.json`'s sha or a remote-tracking ref), is locked or on
another branch, or its run folder was written in the last hour. It prints `cleared: run <k>'s worktree …` or `kept:
run <k>'s worktree (<why>)`; a failure prints `earlier runs' worktrees not looked at: …` and the new run goes on. A
run with no `pr.json` (it runs, or resumes) is never touched; a closed one is the human's (`records worktrees`, below).
When run `<n>`'s worktree is gone (removed so, or by hand), the same call **makes it again** at the same place from
`gld/evolve-<n>` and copies the `worktree_prepare` files again (`remade: …`); `apply` / `commit` / `pr` on a gone
worktree refuse with that call's line. The branch gone too → refused: start a new run. A run whose recorded checkout
is gone (a worktree made to run evolve from, removed since) is taken on by a checkout of the very repository its
worktree belongs to — the same git common dir (`worktree.json` `common_dir`, recorded since 1.5.9 E and when the
worktree is removed; for an older run, read from the standing worktree's gitfile), never a look-alike clone with the
same remote — and `worktree.json` names it from then on. Files git ignores in a removed worktree (a person's
`.env.local`, build output) go with the folder, as an Issue worktree's do; the `worktree_prepare` copies come back on
a re-make.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py evolve apply --repo OWNER/REPO --run N
```
1.2.0 E5c — **the engine writes the proposals into the worktree; evolve never edits a worktree file itself.** An
unattended `claude -p` session's Edit / Write tools cannot write `.claude/` (Claude Code protects it even with an
`Edit(<worktree>/**)` allow rule — word_app evolve #33 stopped there with five role / knowledge edits and its ledger
unwritten). The engine is no tool of the session, so it writes them. It needs `proposals.json` to pass
`check-proposal` (else the `proposal` problem, nothing written — with the run folder's `goals.json` when there,
1.4.0 G1), then, per proposal but `engine` and `issue` (never written into the repository), in file order:
every file entry of `check.files` and `edits` exactly as the proposal says (`add` → its whole `content`, a new file
starting `#!` executable; no `content` → not written, a follow-up's code; 1.4.0 P13: an `override` → the
repository's `.claude/guild/contracts/overrides.json` as the worktree has it, without its `remove` ids and with its
`entries` added (the whole file written again), each of its `texts`, and the text of a removed entry no entry left
names deleted; `edit` → each `replace` `old` must be found
**exactly once** in the text the replacements before it left, then `append`; `delete` → the file goes). A proposal is
written **whole or not at all**: one `old` not found once (`replace <i> 의 old 가 <k>번 나옴`), an `add` over an
existing file, an `edit` of no file, a path out of `evolvesig.apply_scope` (CHECK-PROPOSAL `scope`) or reached
through a link → that proposal is `not written`, the others are. One written before and unchanged since
(`applied.json`) is `already applied`, so the same call runs again safely. Then each `contribute:` line of
`follow-ups.md` not yet in `.claude/guild/overlay/contribute-candidates.md` is appended as `- <line>` (a new file
starts with its heading). Exit **0** every proposal written or already there · **1** one not written (its line
says why) · **4** refused. Options: `--dry-run` (check only, write nothing) · `--json`.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py evolve apply --repo OWNER/REPO --run N --ledger
```
Appends the run folder's `ledger-entry.md` to `.claude/guild/evolution-log.md` (a new ledger starts `# Evolution
Log`), replacing the entry an earlier `--ledger` call of this run appended — so a fixed entry is written again the
same way — then runs `ledger.py where <n>` on the worktree and prints `ledger: where <n> → exit <k> …`. Not done
(exit 1) when the entry has no run heading `## Run — evolve #<n> (<date>)` or `where` does not exit 0.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py evolve commit --repo OWNER/REPO --run N
```
Stages everything in the worktree, checks it, then makes **one** commit `<type>: evolve #<n> — <k> changes applied`
(`k` = the proposals with a changed file; 1.2.0 E5c — `<type>` follows the repository's PR title rule, the base's
settings `pr_title` that the engine's Issue PRs follow: `chore`, else the first of `docs` and the rule's `prefix` words
its `pattern` takes; none → `chore` and a `warning:` line. Never a scope — the subject is the PR's title) with a plain `git commit` — the repository's pre-commit hooks run. A second
call amends that one commit (the hooks run again). Exit **0** committed · **1** not committed (the problem table, or
the hook's last lines) · **4** refused. Options: `--dry-run` (check only) · `--json`. Problems:

- `proposal` — `proposals.json` does not pass `check-proposal` (with the run's `signals.json` / `rules.json`).
- `stray` — a changed path no proposal names (its `targets`, `check.files`, `check.procedures` files, the engine
  settings `.claude/guild/config.json` of a run-step); the ledger files and `contribute-candidates.md` are allowed.
- `weakens` — the real diff, not the proposal's word: a test, gate or check file deleted or losing a line it does not
  add back, or a weakening line (`--no-verify`, `|| true`, a skip / focus, a silenced lint …) added to a check file.
- `large-check` — a new file over 300 lines, or more than one new test file in one proposal: that code is a
  `follow-up:` line (an issue `/gld dev` builds), not evolve's commit.
- `ledger` — `.claude/guild/evolution-log.md` is unchanged, or `ledger.py where <n>` does not find the run entry.
- 1.4.0 P13, the contract overrides' real diff (base → worktree): `weakens` — an entry of the base gone that the base
  still applies (not `redundant` / `unknown-target`) and no `override` proposal with a `delete_reason` removes, a
  `by: human` entry gone, an entry of the base changed in place (take it out and add a new id); `override` — the
  worktree's file is one the engine's start would refuse (`contracts check`'s problems). An `override` proposal of the
  run is checked on the worktree's base (`check-proposal --repo-dir`'s check) — by `apply`, `commit` and `pr` alike —,
  and the PR body gets the table 「계약서 덮어쓰기」 — id · target · the plugin's value → the new value · why · the pretest (`override.pretest`
  {how: replay / evalset, run, verdict}; none → 시험 안 함 — a `worse` one is never proposed).

It prints `base-check: needed — commands changed: <names>` when the engine settings' `commands` changed (a run-step).

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py evolve pr --repo OWNER/REPO --run N
```
Needs the run's one commit on the base and a clean worktree. When `commands` changed, it also needs a **green
base-check record of exactly that commit** — it prints the call to run first:
`engine.py base-check --repo OWNER/REPO --checkout REPO_ROOT --sha <commit> --config <worktree>/.claude/guild/config.json --json`
(heavy: every named command of the repository, under the engine's heavy-run lock). Then the engine's push checks on
the commit, as an Issue's push has them (a close keyword with an issue reference in the message, the secret scanner on
the log and `git diff -a`; a hit — or a scanner that cannot run — is not pushed), a plain `git push` to
`gld/evolve-<n>` (the repository's pre-push hooks run), the PR to `BRANCH` (title = the commit subject; body = the
proposal table with evidence links, the base check, the shrinks waiting for a green check, the follow-up issue
candidates — `follow-up:` lines and the proposals with no changed file — the `decide:` / `dropped:` / `contribute:`
lines, how to take one item out or undo the run), and the signals the applied proposals rest on, with the
`resolved: <signal id> — <why>` lines of `follow-ups.md`, appended to `consumed.jsonl` (once each; `evolve signals`
counts them as processed from then on — every head `evolve signals` makes: `gt:` `gate:` `digest:` `rerun:` `stop:`
`review-fix:` `review-item:` `aftermath:` `knowledge:` `contracts:` `method:` `health:` `health-rejected:`, the one list
of `evolvesig.SIGNAL_SOURCE_PREFIXES`; 1.4.0 merge 3: before it, `aftermath:` `knowledge:` `contracts:` were never
marked, so they stayed open and kept a flow's `evolve_due` true). A second call after a crash finds the
open PR again and marks nothing twice. 1.4.0 merge 2 H1-11: an applied `method` proposal also gets one `proposed` line
in `~/.gld/evolve/<owner>/<repo>/method-ledger.jsonl` (run, PR, id, its entry ids and targets, evidence, prediction),
and the body a 「방법론 변경의 예상」 table — `engine.py metrics methods --followup` compares it after the merge.
Exit **0** PR open · **1** not pushed / not opened (`needs-base-check`, the engine's push check, the hook's or GitHub's
words) · **4** refused.
Options: `--dry-run` (print the PR it would open; push nothing, open nothing) · `--json`.

# EVOLVE ISSUES — the run's proposal issues (`engine.py evolve issues`, 1.4.0 G1)

**The one device for new work the engine proposes** — G1's goal proposals (`issue` proposals, label `guild:proposal`)
and the rows other proposal kinds add to `engine/data/evolve/issues.json` (1.4.0 merge 1: H1's `refactor` proposals
through a row labelled `guild:health` — see below). It makes issues only: **nothing is applied**
(an unattended run does the same), **nothing is closed by the engine** — a person adopts a proposal by taking its label
off (while the label is on, no engine run starts the issue) or declines it by closing it as not planned.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py evolve issues --repo OWNER/REPO --run N
```

Options: `--kind K` (a row of `issues.json`; default `goal`) · `--dry-run` (the table of what it would make, from the
ledger alone — **no GitHub call**) · `--json`. It reads the run folder: `proposals.json` — the proposals of the row's
kind that pass `check-proposal` with the run's `signals.json`, `rules.json` and `goals.json` (one that does not is a
`검사 거부` row) —, `goals.json` (the goal quoted, a draft document) and `signals.json` (the evidence links).

| Step | What |
|---|---|
| fingerprint | sha256(work kind, the title's words lower-cased and sorted, the goals sorted — and the `path` of a `refactor`), first 12 — the engine's |
| duplicate | the fingerprint open in the ledger (adopted too), or closed within 180 days → not made |
| declined | closed as not planned → not made until the proposal has 2 evidence ids the declined one did not |
| caps (G-6, H-6) | new ones per run ≤ 3 · open proposals naming one goal ≤ 1 · every row's open proposal issues together ≤ 4 — the one open cap (1.4.0 merge 1: a row's own 5 open is gone, the total was below it) → not made, `상한` |
| similar | `gh search issues` for the title's words: an open issue sharing 2 of them → the body names it (`비슷한 이슈: #n`); nothing is blocked (the panel judged it) |
| the issue | first body line `<!-- guild:proposal fp=<fingerprint> run=<n> -->`; the goal quoted with its `goal:` id; effect, size (`L`: to be split), risk, the draft acceptance criteria; the evidence (a signal's https link, `#n`, a doc path, a web page — never a path of this machine or a session's text); how to adopt or decline; a draft document says `초안 목표 기준`. Labels: the row's label, and the work kind's `type:*` label only when the repository has it |

The ledger `~/.gld/evolve/<owner>/<repo>/proposals.jsonl` (append only): a `created` line per issue (fingerprint, run,
issue, goals, evidence, title) and a `state` line whenever a read finds it changed — `open` (the label on), `adopted`
(open, the label off), `done` (closed completed), `declined` (closed not planned). A run that made an issue and
stopped before its ledger line finds it again by its marker. Exit **0**; **4** refused (no run folder, GitHub did not
answer, a secret in what would be sent).

**A `guild:health` row (1.4.0 merge 1, for H1).** A row whose label is `guild:health` takes the `issue` proposals of
work kind `refactor` and nothing else; every other row never takes one. Its issue's first body line is
`<!-- guild:health path=<path> -->` (an open one for the same path is found again, not made twice), the body names the
file and says the behaviour does not change, the ledger line carries the `path`. A leader may start such an issue
(H-7 — the `guild:proposal` start refusal does not apply); it is declined by closing it as not planned. The row must
name its `switch` (the caller's, read on the default branch like the goal row's; a name this version does not know
refuses the table), and `evolve issues` / `outcomes --github` read only their own row's issues. 1.4.0 merge 2: the
shipped table has the row `health` (label `guild:health`, switch `features.health-propose`, ≤ 1 a run, type label
`type:refactor`): `evolve issues --kind health` makes an evolve run's refactor proposals, and `engine.py health
propose` hands H1's deterministic drafts to the same device without a run folder (`commands/engine/health.md`
「Propose」 — the draft's own body, a ledger line with `run` null and `source` health-propose). `evolve outcomes
--kind health` reads that row's issues.

**The `method` row (1.4.0 merge 2 H1-10, decision H-12).** Label `guild:proposal` (the engine never starts it — GP6),
switch `features.evolve-method`, ≤ 1 a run, no type label: it takes a run's `method` proposals that are `unsupported`
(p1-unsupported — a drop or a loosening the repository's contract overrides cannot carry) and never an override one
(that is the PR's). The issue says the change and its target, why it is not a PR, the prediction and the evidence; a
person who takes it changes the plugin default (an engine experiment) or the procedure by hand. Its fingerprint reads
the summary (a method proposal has no title). `evolve issues --kind method` after the PR (commands/evolve.md Phase 6
step 11).

# EVOLVE OUTCOMES — what became of the proposal issues (`engine.py evolve outcomes`, 1.4.0 G1)

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py evolve outcomes --repo OWNER/REPO --github
```

From the ledger `~/.gld/evolve/<owner>/<repo>/proposals.jsonl` — with `--github`, each live issue's state is read
first (reads only; a changed one gets its `state` line). Options: `--kind K` (default `goal`) · `--github` · `--json`
(the file `metrics fitness --outcomes FILE` reads). It prints: issues made · **adoption** = (adopted + done) / made
(adopted = open with the label taken off; done = closed completed) · **decline** = declined (closed not planned) /
made · duplicates (closed as duplicate) · the median days from an issue to the read that found it adopted · the open
ones **nobody answered for 30 days** (`data/evolve/issues.json` `stale_days`; `30일+ 미응답` — the engine never closes them, G-5). Exit 0; 4 refused (GitHub did
not answer). The fitness row `goal-proposal-adoption` (increase, target null) is its adoption; the switch's promotion
(`features.goal-proposals`: two repositories, two evolve runs each, adoption ≥ 0.3, declines after the panel ≤ 0.5)
is read from it.

