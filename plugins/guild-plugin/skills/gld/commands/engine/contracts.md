# CONTRACTS — a repository's contract overrides (`engine.py contracts`, 1.4.0 P1)

A repository changes the engine's contracts only by a **difference** — `.claude/guild/contracts/overrides.json`
(`schemas/contract-override`, `format: 1`) and the texts it names under `.claude/guild/contracts/text/`. Each entry
adds to or tightens one target of the plugin's allow-list (`engine/data/overrides/catalog.json`); nothing removes,
replaces or raises. The files are control files: a running role never writes them — an evolve pull request a person
merges brings them in. The engine reads them at the Issue's base commit, and only with the feature switch `repo-contracts` on
(off by default).

| Target | Op | What it does | Limits |
|---|---|---|---|
| `task:<step>` | `append` (`text`) | a text after the step's task text, in a section `## Repository guidance (repository contract <id>)` that says the frame wins | 2 KB an entry, 6 KB a step; no `{{`, no weakening words, no heading of level 1–2 or one named like the engine's |
| `step:<step>.checks` | `add` (`value`: check ids) | checks added to a review step of the procedure | the plugin's check catalog only |
| `step:<step>.reads` | `add` (`value`: paths) | inputs added to a role step | `docs/…` (no control file) or `in:<engine file>` |
| `limit:<name>` | `set` (`value`) | a cap lowered | counts: plugin value or less, at least 1; `soft-budget`: `{mode: usd}`, at most the plugin's, at least half of it; never `absolute-budget` |
| `method:<kind>` | `add` (`text`: `text/method-<id>.md`) | a repository method among the kind's candidates | — |

`stage-select.always` is retired (1.5.7 D, H9 — decided 2026-12-23): it kept no step (a step a selection rule or the
leader may drop was refused, the others are never dropped), and a later plugin rule on its step would have made the
whole file invalid and the start refused. An entry that still names it is `unknown-target` — not applied, listed in
`contracts check` and the run's skipped overrides, the run goes on; evolve proposes deleting it.

Each entry carries `against: {plugin, sha256}` — the plugin's own contract of the target when it was written
(`overrides.plugin_sha`) — `why`, `evidence` and `by` (`evolve #n`, or `human` for a hand-written one).

## Where the engine applies them (switch on)

| Target | Applied to |
|---|---|
| `task:<step>` | the session's instruction: the section right after the task text, before the attempt's part |
| `step:<step>.checks` / `.reads` | the start procedure and every template (a repository procedure copy too), after the switches' checks — the template rules check the result again, a template that fails them is unusable |
| `limit:<name>` | the cap while the Issue runs — the lower of the plugin's (a soft-budget shape row included) and the entry's: every count the engine keeps, the leader's sentences of the caps, every step's `on_fail` max (`limit:on-fail`), the soft budget (`limit:soft-budget`). A cap whose plugin value is the floor already (1: `on-fail-rerun`, `soft-budget-rerun`, `defer`) can only be `redundant` |
| `method:<kind>` | with `features.methods` on too: the method `<id>` of `text/method-<id>.md` among the kind's candidates — always offered after the plugin's (in:methods.md of the step that writes analysis.md), accepted by `ac-format` (`--repo-methods <id>:<kind>`), its text the procedure the later steps get when the Issue uses it. An id of the plugin's methods is invalid |

A session an entry touched records it in its brief (`overrides`: the ids, the appended texts' sha256, the commit and
the manifest blob); the Issue's state records the entries applied, stale and skipped — the digest line's `ov` (the
manifest blob's first 12), the work log's 「단계 이력」 line 「계약서 덮어쓰기」 (applied, stale, skipped; the PR body does
not change) and `feed issue`'s `overrides` show them.

## Replay (`engine.py replay`)

A `rebuilt` replay (and every variant that writes the instruction again) gives a role session the texts its brief
says it got (`overrides`: the commit, the ids, each text's sha256), read from the manifest at that commit of the
checkout — a session whose commit or text is not there is skipped (`skip: rebuild`), never replayed without them.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py replay run --plan PLAN.json --variant override --override DIR/overrides.json
```

`--variant override --override FILE` (the two go together): FILE is a contract overrides file on this machine with its
texts beside it as in the repository (`DIR/text/…`), checked as the engine's start checks it (an invalid one refuses
the run). Each recorded role session gets the file's `task:` appends of its step instead of the ones it had and its
step's `step:` adds (inputs, checks), the instruction written again; a leader session, or one the file does not touch
and that had none, is not applicable. run.json `overrides` names the file, its sha256 and the entries applied; each
session row has `overrides` {recorded: the manifest blob it had, file_sha256}. A cap (`limit:`) or a method is no
session's text: the file's entries of those change nothing in a replay.

The file is one repository's (1.5.0 M1-D2): with a sample of several repositories (`--repo` each, or a plan of them)
give `--override O/N=FILE` once per repository — each session gets its repository's file. A bare `FILE` is the
repository of the checkout it is in (its origin), else the sample's one repository; a file whose repository cannot be
told, one its origin contradicts, one of no sampled repository and a sampled repository with none are refused before
anything runs. run.json `overrides` of several: file null, the sha256 of all, the entries any applies, `repos`.

## Verdicts (`contracts check` and the engine's start: the same function)

| Verdict | When | The engine |
|---|---|---|
| `current` | the target's plugin contract is the one it was written against | applies it |
| `stale` | the plugin's contract changed since (an add / append keeps its meaning) | applies it, reports it |
| `redundant` | a limit the plugin is already as strict about | does not apply it (a deletion for evolve to propose) |
| `unknown-target` | today's plugin has no such target | does not apply it, reports it (the run goes on) |
| `invalid` | outside the allow-list, a raise, a bad text, a missing text file, a file that does not fit the schema | refuses to start the Issue (exit 4) while the switch is on |

## check — read only

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py contracts check --repo-dir REPO_ROOT
python3 -I <<SKILL_DIR>>/engine/engine.py contracts check --repo-dir REPO_ROOT --rev origin/main --json
```

Reads one commit of the checkout (`--rev`; default the first of `origin/HEAD`, `origin/main`, `origin/master`, `main`,
`master`, `HEAD` that resolves) — never the working folder — and prints:

- the switch (`repo-contracts` in the `features` of that commit's settings) — off: "the engine does not read the file";
- one row per override entry: id, target, op, verdict, problems;
- the procedure copies (`.claude/guild/procedures/<name>.yaml|json`) that differ from the plugin's template — the
  plugin's steps a copy lacks, its own steps, the common steps that changed. The engine reads such a copy whole
  instead of the plugin's template; 1.4.0 reports this only (converting a copy into overrides changes the
  repository's runs — a person decides). 1.5.14 U: a *new plugin edition* of a template reaches the copy through
  `/gld update` (`harness install` part `procedures` — merged from the edition the copy's `version` names,
  `commands/engine/harness.md`); what this table shows is the difference that stays — the repository's own;
- the role profile copies (`.claude/guild/roles/<role>.md` with a JSON head) whose fields are not the plugin
  profile's.

Exit 0; 1 when an entry or the file is invalid; 4 when no commit resolves.

## report — read only (1.4.0 P14)

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py contracts report --repo OWNER/REPO --repo-dir REPO_ROOT
```

Each entry's reach in the engine's records (`--records DIR`, default `<engine home>/records`; records and digest only,
no model): the Issues that ran with it (`state.overrides.applied` — only the Issues started with the switch on count),
the sessions it touched (the brief's `overrides.ids`), both within the last `--last N` such Issues (default 10), the
review sessions whose result fails a check a `step:<id>.checks` entry added (candidates for 「맞음」 — whether the
leader or a person took them is the reader's), and **unreached**: with at least N such Issues, an entry that touched no
session in them (no Issue for a `limit:` or `method:`) — a deletion to propose. `--repo-dir`
(at `--rev`) lists the file's entries, an entry the records never name included; without it, every id the records
name (target `?`). `--json` the report as JSON. Exit 0; 4 when the records folder or the commit is not there.

With the switch on in the repository's settings on its default line, `engine.py evolve signals` has the source
`contracts`: `override-stale` / `override-redundant` / `override-unknown-target` / `override-invalid` (the file there
as `contracts check` judges it) and `override-unreached` (this report) — ids `contracts:<verdict>:<id>:<sha12>`, which
a proposal may cite as evidence.
