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
| `knowledge` | the engine's knowledge store (`engine.py knowledge`, 1.3.0 K1) — **only when the repository's settings on its default line turn `features.knowledge` on** (as `evolve-aftermath`; the working folder's file does not count); off, no such source | `knowledge-repeat` — an item the engine collected (an engine record or a role's report, never ⑥) seen in 3 Issues or more and still live: a candidate for a ⑥ fact, a lint or a test (the ladder as usual — the store never writes ⑥) |

- **Processed** = the id is in `~/.gld/evolve/<owner>/<repo>/consumed.jsonl` (`consumed`), or the memory entry is in
  `consolidated.jsonl` (`consolidated`). Processed signals are counted (`counts.<kind>.processed`) and listed by id in
  `processed`, never in `signals`. Nothing moves the repository's memory.
- **Ids are stable**: a memory entry's id is a hash of its own fields (the same in both memory files); the others are
  named by what they are (`stop:<issue>:<ts>:<code>`, `rerun:…`, `review-fix:<pr>`, `review-item:<pr>:<kind>:<id>`,
  `digest:<kind>:<issue>:<step>`, `gate:<hash>`, `knowledge:<item id>:<last issue>`). A repeat gets `#2`.
- **A source that could not be read is `없음`** with the reason (`sources.<name>.status` = `missing` / `failed` /
  `skipped`) — never "no signals". GitHub parts that did not answer are listed in `sources.github.unanswered`.

**After the merge (1.3.0 V13, `features.evolve-aftermath`, off by default).** With the switch on in the
repository's settings (its default line), one more source: `aftermath` — what became of the engine's merged PRs
(`engine.py metrics aftermath`): a `post-merge-fix` signal for each follow-up fix that changed lines an engine PR made
within 60 days of its merge (blame of the fix's lines), and a `post-merge-revert` for each revert, with the PR, the
fix PR and the Issue as links. Off, the report has no such source.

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
at the target's file:line). It prints one row per proposal — id, kind, 통과 / 거부, the reasons as `code` text — and
exits **0** when every proposal passes, **1** when one is rejected, **4** (refused) when the file cannot be checked.

| Kind | Must carry |
|---|---|
| `lint` · `test` · `run-step` | `check` {`files` (path, `add`/`edit`/`delete`, `content`, `removes`, and for an `edit` the exact `replace` [{`old`, `new`}] / `append`), `command`, `message` {`why`, `instead`}}; `run-step` also `name` (the `commands.<name>` of the engine's settings, `.claude/guild/config.json`) and `procedures` (`file`, `id`, `run`, `after`) — and the `edit`s of the settings and of each procedure file among `check.files` |
| `prose` | `targets`, `edits` (the exact change at every target file) and `why_not_checkable` — one reason for each of `lint`, `test`, `run-step` |
| `convert` | `check` with `rung` (`lint` / `test` / `run-step`), targets naming the existing rule's `rule:` id |
| `shrink` | `shrink` {`enforced_by`, `green_command` (shows the check green on main), `replace_with` (the one line left, or null)}, targets with `rule:` ids, `edits` |
| `delete` | `delete_reason` {`basis`: `single-evidence` · `counterexample` · `conflict` · `enforced` · `stale`, `detail`, `refs`}, targets with `rule:` ids, `edits` |
| `engine` | nothing in the repository: no `targets`, no `check`, no `edits` (it goes to the proposals box) |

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
- `duplicate-id` — a second proposal with the same `id`.
- `inexact` — what `evolve apply` could not write exactly: an `edit` without `replace` / `append` (or either on an
  `add` / `delete`); a prose / shrink / delete target file without its `edits` entry, or an `edits` file no target
  names; a run-step without the `edit` of `.claude/guild/config.json` or of a procedure file it names.
- `scope` — a path `evolve apply` never writes: of the control files (`.claude/**`, `CLAUDE.md`, `AGENTS.md`) only
  `.claude/agents/**`, `.claude/guild/{knowledge,roles,gates/rules,tools}/**`, `.claude/guild/config.json`,
  `.claude/guild/procedures/*`, the ledger `.claude/guild/evolution-log*.md`, `.claude/guild/overlay/contribute-candidates.md`,
  `CLAUDE.md` and `AGENTS.md` are evolve's; never `.git`, `.github/`, `.husky/`, `.githooks/`, lefthook, pre-commit,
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

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py evolve apply --repo OWNER/REPO --run N
```
1.2.0 E5c — **the engine writes the proposals into the worktree; evolve never edits a worktree file itself.** An
unattended `claude -p` session's Edit / Write tools cannot write `.claude/` (Claude Code protects it even with an
`Edit(<worktree>/**)` allow rule — word_app evolve #33 stopped there with five role / knowledge edits and its ledger
unwritten). The engine is no tool of the session, so it writes them. It needs `proposals.json` to pass
`check-proposal` (else the `proposal` problem, nothing written), then, per proposal but `engine`, in file order:
every file entry of `check.files` and `edits` exactly as the proposal says (`add` → its whole `content`, a new file
starting `#!` executable; no `content` → not written, a follow-up's code; `edit` → each `replace` `old` must be found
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
counts them as processed from then on). A second call after a crash finds the open PR again and marks nothing twice.
Exit **0** PR open · **1** not pushed / not opened (`needs-base-check`, the engine's push check, the hook's or GitHub's
words) · **4** refused.
Options: `--dry-run` (print the PR it would open; push nothing, open nothing) · `--json`.
