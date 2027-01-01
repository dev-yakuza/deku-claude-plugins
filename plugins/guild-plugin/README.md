# Guild Plugin

A self-evolving **agent organization** for Claude Code. Guild builds an operating environment (a *harness*) into your repository, develops GitHub Issues through a spec-driven flow performed by a per-repo team of specialized role agents, and **co-evolves your codebase and your agent team** from real usage.

> Successor to `sdd-plugin` and `skill-quality-plugin`. — *"a leveling-up agent guild."*

[한국어](./README.ko.md) · [日本語](./README.ja.md)

## Concept

- **Harness** — the operating environment Guild installs: `CLAUDE.md`, settings, a roster of role agents, a ⑥ knowledge base, standards drafts, and a deterministic commit gate.
- **Organization** — a per-repo team of **16 role agents** (spine: leader · tech-lead · developer · tester · qa; plus conditional specialists — designer, security, dba, i18n, …) that collaborate across the spine and are specialized to *your* project.
- **Two loops** — the **Inner loop** develops code (`analyze → design → execute → test → qa`); the **Outer loop** (`evolve`) reads real traces and grows the agents, knowledge, and gates.
- **Co-evolution** — both the codebase (the product) and the Guild (the developer) improve from usage. `evolve` distills traces into reviewed, human-approved improvements.

## Install

```bash
claude /plugin marketplace add dev-yakuza/deku-claude-plugins
claude /plugin install deku-claude-plugins@guild-plugin
```

## Quick Start

```bash
/gld init            # Analyze & onboard the repo → harness + founding Guild agents + standards + ⑥ baseline + readiness audit → guild:harness issues (one-time)
/gld dev 123         # Develop GitHub Issue #123 end-to-end (auto-selects feature/bug/refactor)
/gld status 123      # Inspect progress   ·   /gld resume 123 to continue
/gld audit           # Read-only health check of harness + team + codebase
/gld evolve --dry-run  # Propose how the Guild should grow (no changes)
```

**`init` and `update` write `.claude/` through the engine (1.4.2).** Claude Code protects `.claude/` and `.git/hooks/`: a Write or Edit there asks a person, and no allow rule (`permissions.allow`, `--allowedTools "Edit(.claude/**)"`) or hook pre-approves it. So the commands never write there with their own tools: the engine (`engine.py harness install` / `put` / `version` — `skills/gld/commands/engine/harness.md`) writes a closed list of files after checking them, a dry run first and `--apply` after the confirm, and the same commands run in `claude -p`. Two writes still need a person at the prompt — registering the gate in a hook manager's config (lefthook, husky, pre-commit) and moving a local gate extension to `gates/scripts/local/`; where nobody answers they are refused and reported, and `update` keeps the old version. Never turn the check off for it.

## Commands

**Setup** — `init [lang]` (one-time onboarding, harness build + readiness audit) · `onboard [area]` (guided codebase tour for a human maintainer) · `config` (dials, off-switches) · `update [--check]` (adopt central improvements, preserve local evolution)

**Develop** (spine: analyze → design → execute → test → qa — `execute` always runs a read-only **external auditor** over the developer's diff before the PR opens; `BLOCKER` findings loop back and the fix is re-verified by `test`/`qa`, while `review` re-runs the same auditor outside the flow as the independent measure of whether the in-flow one is working) — `plan <doc|epic-issue> [--create]` (decompose an epic/design doc into a dependency-ordered Issue backlog) · `dev <issue>` (full flow, auto-selects the execute variant) · `review <issue|PR>` (guided pair-review + adversarial pre-scan, accepts an Issue or a PR number directly) · `resume` · `status`

**Diagnose & grow** — `audit` (read-only, routes to evolve/refactor) · `evolve [--dry-run]` (scan → adversarial panel → apply in its own worktree with backup/rollback/provenance/ledger → one PR through your repo's hooks — you approve by merging; `--dry-run` = proposals only. You start it — the one exception is a flow checkpoint in a repository that turned `features.flow-evolve` on: the flow runs it and it ends at the PR all the same) · `contribute` (upstream a flow improvement)

**On-demand & observe** — `rollback <target>` (non-destructive undo) · `ask <question>` (cited Q&A over standards + ⑥) · `monitoring [--html]` (state snapshot) · `dashboard [once]` (the engine's pages in a browser: boards, running engines, review inbox — read only) · `watch [once|report]` (1.4.0: the engine's repeated problems in its own records, no model — for the session improving Guild itself)

**Iteration** — `sprint plan` (one goal, filled to `capacity` — goal picks first, then other ready work; attended, it asks one-answer decision questions that turn waiting issues into ready ones (`--no-ask` skips them); it never shrinks capacity from past sprints — choose this sprint's issues, order them by dependency (goal work first on ties), open a tracking Issue — reserving one slot for an evidence-backed refactor of the code the sprint touches — with a safety net of characterization tests (and visual cases where VRT runs) added first, green on the unchanged code, where that code is under-tested; or, when no refactor qualifies, a safety-net-only slot for an under-tested hotspot; left empty with a recorded reason when nothing qualifies. Lint rules stay with `evolve`) · `sprint run` (develop them unattended into dependency-ordered **PR stacks**, one git worktree per issue, rate-limit resilient: a reset within 4h is waited out, a longer one blocks that member for the re-run to pick up — you review and merge concurrently) · `sprint daily` (what to merge and in what order, what's waiting on you, what broke) · `sprint sync` (on a squash-only repo, after you merge a lower PR: merges the default branch into the stacked PRs above it, verifies, pushes and readies them — a dependency that changed in review is left to you) · `sprint board` (mirror the sprint onto a GitHub Projects kanban — `Issues → Backlog → Ready → In progress → Blocked → In review → Done` — set up once, written by `plan`, `sync` and — 1.5.7 `features.board-cards` — the engine's `sprint run` and `flow run` thereafter) · `sprint retro` (metrics → capacity calibration → evolve → close the sprint). **Flow (1.4.0, `features.flow`)** — `flow run` takes one Ready Issue (`guild:ready`) after the other, unattended and one at a time, without a sprint: it waits while 3 engine PRs wait for your merge or 3 stops wait for your answer, never spends over the run's budget, and every 5 done items writes a checkpoint (`flow retro` looks back and hands to `evolve` when it is due) · `flow status` · `flow queue` · `flow answer` · `flow stop`

**Continuing a sprint that Guild 0.98.7 planned.** The engine reads its tracking Issue (the member table and plan hash are the same format) but does not take over what 0.98.7 did: a member counts as finished only from this machine's engine record or from its Issue being closed as completed — 0.98.7 labels, branches and PRs are not read. Review and merge or close the 0.98.7 member PRs **before** `sprint run`: a member an open PR already closes is refused (`open-closing-pr`), never developed a second time. Close a merged member's Issue if a stacked merge left it open, take `guild:done` off a member you want redeveloped, make sure the 0.98.7 supervisor is not running, and give the window with `--window` — `sprint run` shows this checklist. After the engine has run the tracker, `sprint daily` and `sprint retro` do not read the 0.98.7 `.sprint-logs/<tracker>/failures.jsonl`: those events are from before the engine.

## What changed in 1.2.0

1.2.0 keeps a short list of absolute lines and lets the roles and the leader decide the rest — then checks the result and shows it in the pull request. Almost every change below is behind a [feature switch](#feature-switches) — eight of them are on by default (the table's `on` rows): with a switch off, that part runs as in 1.1.x.

| Area | 1.1.x | 1.2.0 | Switch |
|---|---|---|---|
| Who decides | rules for who answers what were spread over the code | one judgment table: the engine (mechanical checks), the leader (judgment calls), a human (data migration, external publishing, weakening security, breaking a public API) | — (same answers, one table) |
| Absolute lines | — | what no switch and no leader lifts: a committed secret, an edit of the engine's control files, a test run narrowed with `.only` and the like, production code in a safety-net step, the absolute cost cap, and the human's kinds above | — |
| Allow, then check | a test, CI / config / golden or another step's file changed outside the rules was refused | the developer may change it and declares why; the engine compares the declaration with the branch, an undeclared change goes back once, then to the leader at the done gate; the PR lists what was declared and what was not | `disclosure` + `allow-test-change` / `allow-config-change` / `allow-foreign-file` |
| Risk | an analysis that asked for a split or a prerequisite narrowed the leader's answers; a bug that was not reproduced stopped for a human | those go to the leader with its full answers; the human's kinds and irreversible changes still stop for a human | `risk-to-leader` |
| Steps | the template's steps all ran; the leader could add catalog steps | `review-design` runs for medium / large work or a structure decision, `qa` when there is a UI or user-flow surface; the leader may drop `design`, `review-design` or `qa` at the plan gate — a dropped step comes back if the change needs it; the work log says what was picked | `stage-select` |
| Docs / config only | the full procedure | an Issue that changes only documents or only configuration skips the test-case, design / diagnose and review-design steps and `qa` (the test review too when no test changed); if the change turns out to touch code, they come back | `stage-select` |
| At a limit | at a reached cap the leader could no longer rerun — the Issue went to a human | the leader decides once more per cap and round — one more try (`once-more`) or the rest as a follow-up Issue (`split`); only then a human | `leader-limits` |
| Soft budget | one amount per run mode | per template and size (never above the old amount); the leader still answers the stop, the absolute budget is still a human's | `leader-limits` |
| Role instructions | checklists | goal, done-when, context and never, with the engine's checks after the role; the design review checks simplicity and consistency (a better departure from the design is no finding) | `role-text-v2` |
| Design document | free form | a fixed outline (spec, direction, decisions, files and boundaries, structure fit) checked by the engine; it can send the design back twice | `role-text-v2` + `stage-select` |
| Code queries | judge roles read what they were given | judge roles may query the code read-only through the engine's gate (`gldq`) | `code-mode` |
| Work notes | each session started from its inputs | a session's facts with `path:line` evidence, checked at HEAD, go to the next session | `work-notes` |
| Methods | — | the analysis picks a way of working per kind of work, the leader confirms it at the plan gate, the work log says why | `methods` |
| Re-review | a review that ran again re-read the whole branch | it reads the change since its last pass (the done gate still reads the whole diff) | `delta-review` |
| Review diff | the review roles' diff included the Issue's working documents | they are left out (listed at the top); the roles still get them as inputs | `slim-review-diff` |
| PR body / work log | a short PR body and the work log as the PR's first comment (1.1.6) | the work log also shows each session's model and effort and why; with `disclosure`, the declarations, a large complexity increase and the leader's larger decisions get a line | model / effort: — · the rest: `disclosure` |
| `evolve` | each proposal approved one by one, applied to the checked-out branch | applied in its own worktree, committed through the repository's hooks and opened as one pull request — merging it is the approval | — |
| `rollback` | an engine Issue, a commit or a merged PR | the same; an `evolve` pull request is closed (open) or its run reverted (merged) | — |

## Upgrading from 1.1.x

1. Update `guild-plugin` from its marketplace (`/plugin`).
2. In each repository, run `/gld update`. It refreshes the harness (gate script, hooks, settings, the central part of the role personas) as working-tree changes, and merges a new plugin edition of a procedure template into `.claude/guild/procedures/` — the repository's own steps and edits kept, a conflict left to a person with nothing written, and refreshes the plugin's region of a leader text copy (1.5.14); review them and merge them through a pull request. 1.1.x engine settings (`.claude/guild/config.json`), engine records (`~/.gld/records`) and a repository without role profiles are read as they are — nothing to migrate.
3. Switches: every 1.2.0 switch is listed under [Feature switches](#feature-switches) with its default. A repository that already wrote `"features"` keeps what it wrote. To keep one off, write `false` for it in the engine settings (`.claude/guild/config.json`) and merge that through a pull request.
4. An Issue stopped under 1.1.x is answered with `/gld resume <N>` as before; its stop keeps the answers it had. Every answer and where it is offered: [`commands/engine/resume.md`](skills/gld/commands/engine/resume.md#answers).

## Safety (the invariants)

Guild is a self-modifying system, so safety is deterministic, not advisory:

- **INV1 — application always needs human approval.** Triggers auto-fire; changes never apply unattended (evolve's changes arrive as one PR you merge; HR and every gate are human-gated).
- **INV2 — nothing weakens verification.** A change that deletes/weakens a test or gate is hard-blocked (commit gate + evolve validation).
- **INV3 — everything is reversible** (git · `/gld rollback` · evolve auto-rollback on validation failure).
- **INV4 — additive, never clobbers** local evolution (agents, knowledge, standards, overlay).
- **INV5 — nothing leaves the machine un-sanitized** (`contribute` sanitizes + dedups + human-reviews before any upstream send).
- **INV6 — draft→confirm→enforce.** Auto-generated gate rules (e.g. structure/boundary rules) start `status: draft` (WARN-only) and only start blocking once a human confirms them (`status: confirmed`); the two universal secret/verification gates are non-hallucinated so `init` installs them pre-confirmed.
- **Off-switch** — `/gld config` pauses automation and gate blocking.

A **deterministic commit gate** blocks committing secrets or weakening verification. It runs
as a `.git/hooks/pre-commit` (authoritative — git runs it with the index final, so a compound
`create-and-commit` in one call is caught) plus a `PreToolUse` early-warning pass that gives
the agent a specific reason before it spends a turn.

**Its honest limits**, because a gate described as more than it is hides a real gap:
`git commit --no-verify` skips it, as it skips every git hook; `.git/hooks/` is untracked, so
a fresh clone needs `/gld update` to reinstall it (1.5.14: `/gld status` and the start of `/gld dev`, `/gld resume`
and `/gld flow run` say so when it is missing, and say `/gld update` when the harness is older than the plugin —
or that a newer plugin exists when it is newer; nothing is installed by itself); it never fires if the repo sets
`core.hooksPath`; and it does not inspect history already written. Editing the gate's own
off-switch or rule files prompts for human confirmation rather than being blocked outright —
turning the gate off is a legitimate action, it just should not be a side effect. The gate
raises the cost of a mistake; it is not a boundary against a determined bypass.

**A repository with a gate suite of its own.** Some repositories test this gate themselves: the suite runs it
against throwaway repositories under `$TMPDIR`. Started from a Claude Code session, such a suite inherits the
session's `CLAUDE_PROJECT_DIR`, and the early-warning pass deliberately lets alone a commit whose repository lies
outside that folder (`outside_project()` — a role must not reach another repository through the hook). Every
throwaway repository is outside, so every case that expects a block fails (omc: 188 of 294 in a session, 294 of 294
in a terminal). The suite gives its child processes an environment without `CLAUDE_PROJECT_DIR` (or with it set to
the throwaway repository); nothing in the engine or the gate changes for it.

**Visual regression (golden / VRT).** When a repo already has golden tests or screenshot
VRT, Guild uses them as review evidence: for a UI Issue the tester writes *visual cases*
(screen · state · theme · size) alongside behavior cases, the developer turns them into
baselines, the test stage runs `commands.vrt`, the designer opens the images at QA, and the PR
gets a **visual changes** section that points the reviewer at GitHub's image diff. Rewriting an
existing baseline changes the expected value, so it must carry a reason in the PR, and the
commit gate **warns** (never blocks) on it — configured by `visual.baselines`, a `visual` block that this
edition does not write (neither `harness.json` nor the engine's settings has one); the engine
knows golden images from its own path rules and lists every rewritten image in the PR body. Files under `visual.tests` count as tests: deleting or skipping one blocks, and a
net drop of screenshot/golden matcher calls warns (that one in every repo). Guild does not install a visual test tool; `audit` reports the gap for a UI repo.

## Reference

### What Guild is
Guild installs a **harness** into the target repo and grows a per-repo agent organization — **the Guild** — of role agents that develop the codebase. The codebase (**결과물**) and the Guild (**개발자**) co-evolve. The harness combines an **advisory** layer (standards, knowledge, agent roster) with a **deterministic enforcement layer**: `init` installs a commit gate — authoritative as a `.git/hooks/pre-commit`, plus a `PreToolUse` early-warning pass — confirmed = block on secrets/verification-weakening from day one (further, stack-specific rules start `status: draft` = WARN-only until a human confirms them — INV6 draft→confirm→enforce). The six invariants are defined in one place: `<<SKILL_DIR>>/commands/atoms/_invariants.md`, which also states the gate's honest limits (`--no-verify` bypasses it; `.git/hooks/` does not survive a clone). The `evolve` growth loop reads traces and proposes how the Guild should grow; its changes arrive as one pull request the human reviews and merges — never auto-applied (INV1). Full unattended autonomy (`sprint`) is built and **not readiness-gated** (see the note above): `run`'s preflight blocks only on what makes the flow meaningless — a repo with no way to *run* tests — and warns on everything else. The human still reviews and merges every PR (INV1).

### The Guild (per-repo agent organization)
- The **leader** is not a separate spawned subagent — the main session **embodies** the leader role (loaded from `.claude/agents/leader.md`): it assembles the team for a task, delegates to roles, arbitrates, and judges completion.
- Roles collaborate across stages (not a 1-role-per-stage pipeline): the tech-lead sets technical direction, drafts the skeleton, and later checks conformance; tester writes test cases from acceptance criteria before implementation; developer fills the skeleton.

### The spine (invariant)
```
analyze → design → execute → test → qa
                    └ execute variant by work type: implement (feature) | debug (bug) | refactor (refactor)
```
- `test` = automated correctness (tester, verify gate). `qa` = holistic quality (qa role, exploratory/E2E/user-flow, risk-based). `qa` marks `guild:done`.
- The **execute** stage always runs a persona-less **external auditor** on the developer's diff before the PR opens (`commands/atoms/_execute_spine.md` Step 3.5a): read-only, severity-tagged findings, `BLOCKER` blocks and loops back so the fix is still verified by `test`/`qa`. `/gld review` runs the same auditor again *outside* `dev` — duplicated on purpose, as the independent measure of whether the in-spine one is working.
- Conditional participants + **gate reviews** the leader inserts before advancing when risk matches: designer (UI → design + a UI/UX review gate), security (→ a security review gate), infra (CI/CD·deploy·env·IaC → an execute review gate; **review-only — never authors its own diff**). Those three gate roles are the ones that can block a stage *by trigger* — plus the always-on external auditor above, whose `BLOCKER` blocks the same way; the remaining specialists participate without a gate. Full roster and triggers: `commands/atoms/_handoff.md` Section G.
- Work type comes from the issue's `type:` label; `analyze` may reclassify. The execute variant is chosen accordingly — `implement` (feature), `debug` (bug), or `refactor` (refactor) — see the spine diagram above.
- `/gld dev <issue>` runs the whole spine and auto-selects the execute variant. 1.2.0 has no command per stage (the 0.98.7 `analyze`·`design`·`implement`·`debug`·`refactor`·`test`·`qa` and `batch` are removed; many Issues: `sprint run`).

### Repo layout Guild manages
```
CLAUDE.md                      # advisory: repo map + verification commands + knowledge routing
.claude/settings.json          # permission allowlist + PreToolUse commit-gate hook
.claude/agents/                # role agents (the Guild)
.claude/guild/
  harness.json                 # settings of the Guild commands (managed by /gld config)
  config.json                  # engine settings — made by /gld init (P2.9); never edit by hand, never put harness.json keys here
  knowledge/                   # ⑥ codebase facts: index.md (always loaded) + facts/ (retrieved relevant-only). init seeds a baseline; evolve grows it
  memory/                      # ④ episodic working tier (gitignored → local per-clone, low-trust): ground-truth.jsonl (captured signals, read at runtime by pre-flight Item 8) + consolidated.jsonl (archive of entries evolve grew into ③/⑥) + gate-firings.jsonl (gate firing log feeding the evolve rule scorecard) + review-nudge-state.json (review's evolve-nudge cooldown, a single repo-global {count, runs} at the last nudge, so the 충분 state doesn't nudge every review — deliberately NOT keyed by PR: since the common workflow is one PR per issue, a per-PR key made nearly every review "first time" and nudged anyway; the global key accepts a rare, self-healing race between two PRs reviewed close together instead)
  gates/                       # 강제층 (enforcement layer): scripts/gate_precommit.py — the commit gate, run three ways (.git/hooks/pre-commit = authoritative · PreToolUse(Bash) = early warning · PreToolUse(Edit|Write) --guard-config = asks before its own off-switch/rules are edited) + rules/secrets.md, rules/verification.md (the human-readable declaration of what the gate enforces — the checks themselves are hardcoded, since they are universal and non-hallucinated) + rules/boundaries.md (the one data-driven rule file: `- forbid:` lines, frontmatter status: draft → WARN-only until confirmed — INV6) + dismissed.md (accepted-risk registry) + findings.json (open violations)
  overlay/                     # flow-policy override surface (empty by default; /gld contribute upstreams diffs here)
  evolution-log.md             # evolution ledger — evolve keeps its newest runs here
  evolution-log.archive.md     # older runs, moved by evolve (read through ledger.py, never whole)
  contracts/                   # 1.4.0, features.repo-contracts: overrides.json + text/ — this repository's additions to the engine's step contracts (evolve PRs only; /gld update never writes it)
docs/standards/                # charter, architecture, conventions, quality-bar, verification (init drafts; status: draft|confirmed)
docs/adr/ , docs/specs/
```

## How it stores state

| What | Where |
|---|---|
| Development state (stages, outputs) | GitHub Issues/PRs + `guild:*` labels |
| Role agents (habits) | `.claude/agents/*.md` |
| Codebase facts (⑥, retrieved relevant-only) | `.claude/guild/knowledge/` |
| Raw episodic memory | `.claude/guild/memory/` (gitignored) |
| Evolution ledger + gates + config | `.claude/guild/` |
| Curated standards (charter, architecture, …) | `docs/standards/` |

### Feature switches

A large new capability ships switched off. A repository turns it on in its engine settings (`.claude/guild/config.json`, committed — the engine reads the base commit's file): `"features": {"epics": true}`; once it has been checked, a later version makes it the default, and a repository that wrote `false` keeps it off. A switch with a *requires* has no effect while one of those switches is off (the settings are not refused; `status` says so). Names a version does not know are ignored. `engine.py init doctor` and `status` show every switch, on or off and why.

| Switch | Default | Requires | What it turns on |
|---|---|---|---|
| `epics` | `off` | — | 1.1.0 — `/gld dev <epic>` runs the children in order, waits for their merges and closes the parent after an integration check; off, an epic is refused and its children are developed one by one |
| `triage` | `off` | — | a follow-up Issue the engine creates waits for a triage meeting (`guild:triage`, `engine.py triage`) that decides when it is done |
| `disclosure` | `on` | — | the developer declares what departs from a rule or the design; the engine compares it with the branch and the PR shows both |
| `slim-review-diff` | `on` | — | the review roles' diff leaves out the Issue's own working documents (`docs/specs/<N>/`), which they get as inputs anyway |
| `allow-test-change` | `on` | `disclosure` | a test changed, deleted, weakened or skipped with a declared reason is checked, not refused |
| `allow-config-change` | `off` | `disclosure` | a CI, configuration or golden change with a declared reason; the leader judges a loosening |
| `allow-foreign-file` | `on` | `disclosure` | a file another step owns, changed with a declared reason; the leader judges it at the done gate |
| `risk-to-leader` | `on` | `disclosure` | a risk that is not a human's decision goes to the leader instead of stopping for a human |
| `role-text-v2` | `on` | `disclosure` | the second edition of the role instructions (goal, done-when, context, never) with the engine's checks after a role, and the simplicity-consistency check of the design review |
| `code-mode` | `off` | — | the judge roles query the code read-only through the engine's gate (`gldq`) |
| `work-notes` | `off` | — | a session's facts with `path:line` evidence, checked and handed to the next session |
| `methods` | `off` | — | the analysis picks a way of working per kind of work, the leader confirms it at the plan gate, the work log says why |
| `leader-limits` | `on` | — | limits per review round; at a limit the leader decides once more (one more use, or a follow-up Issue); the soft budget is set per template and size |
| `stage-select` | `off` | `disclosure` + `role-text-v2` | the optional steps are picked from the analysis (a docs-only or config-only change takes a short path) and the leader may drop one |
| `delta-review` | `on` | — | a review that runs again after a pass reads only the change since that pass |
| `code-comments` | `on` | `disclosure` + `role-text-v2` | 1.3.0 — comments only for what the code cannot say: a rule in the developer's instructions, the design review's `code-comments` check, and the engine's comment facts (tracking metadata, commented-out code) shown to the review, the leader and the PR; it blocks nothing |
| `test-files-not-irreversible` | `on` | — | 1.3.0 — a test file under an irreversible path rule of the hard-to-revert or human-executed kind is not an irreversible change (no `guild:irreversible` label; logged), unless the rule names the test itself |
| `dashboard` | `off` | — | 1.3.0 — `dev`, `resume` and `sprint run` start the dashboard watcher when none runs and print where its pages are (`engine.py dashboard`) |
| `review-feed` | `off` | — | 1.3.0 — `/gld review` opens with what the engine verified (evidence runs, mutations, review verdicts, the done gate — `engine.py feed review`) before its walkthrough |
| `evidence-facts` | `on` | — | 1.3.0 — where evidence runs on this machine (the test runner, and whether the `e2e` command runs here or is not checked locally) told to the plan-gate leader, diagnose and reproduce; it blocks nothing |
| `e2e-evidence` | `off` | `evidence-facts` | 1.3.0 — a reproduction inside `commands.e2e.collects` runs with the `e2e` command (Playwright, Cypress, flutter integration_test); off by default: on macOS no browser starts inside the sandbox — 1.4.2: the `browser` exception gives the `e2e` command one (Sandbox exceptions, below) |
| `evolve-aftermath` | `off` | — | 1.3.0 — `/gld evolve`'s signals also hold what became of the engine's merged PRs: follow-up fixes that changed their lines, and reverts (`engine.py metrics aftermath`) |
| `local-llm` | `off` | — | 1.3.0 — this machine's local model (Ollama, loopback only; `engine.py llm setup` must turn it on for the machine too) summarises and classifies this repository's record texts for the dashboard — an Issue's story, why a red run failed — never a judgement, a GitHub write or a role's instruction (`commands/engine/llm.md`) |
| `knowledge` | `off` | — | 1.3.0 — a writing step and the leader's plan gate get `in/knowledge.md`: what earlier Issues decided and found, and the curated knowledge, matched by the engine within a token budget (`engine.py knowledge`; collected without a switch, locally) |
| `human-evidence` | `off` | `evidence-facts` | 1.3.0 — a reproduction inside `outside_checks[].collects` is run by a person with the engine's evidence helper outside the sandbox (`engine.py evidence run` in a terminal: before the fix red, after it green), and the engine judges its logs; off by default: never run on a real Issue yet |
| `repo-contracts` | `off` | — | 1.4.0 — the engine applies the repository's `.claude/guild/contracts/overrides.json` at the Issue's base: additions and tightenings of the plugin's allow-list only (task text appended, checks / reads added, steps always kept, caps lowered, methods added), brought in by an evolve PR; an invalid file refuses the start (`engine.py contracts check`) |
| `goal-proposals` | `off` | — | 1.4.0 — `/gld evolve` reads the repository's goals (`.claude/guild/goals.md`, else the charter; `engine.py goals show`), proposes the work a goal lacks and opens it as `guild:proposal` issues (`engine.py evolve issues`, at most 3 a run, 4 open engine proposal issues in all); a person adopts one by taking the label off — the engine never starts or closes one; `/gld evolve --goals-only` runs that phase alone |
| `watch-issues` | `off` | — | 1.4.0 — `engine.py watch file-issue` opens a repeated problem of this repository's environment that watch found (a red default branch, a flaky test, a tool) as one `guild:watch` issue here — or one count comment on the open one; at most 3 open and 2 new a week, not again within 30 days of a close |
| `flow` | `off` | — | 1.4.0 — `/gld flow`: one Ready Issue (`guild:ready`) after the other, unattended, one at a time — it waits when the open engine pull requests or the stops waiting for a person reach their caps and never spends over the run's budget (`engine.py flow run`); on, a person still starts it |
| `flow-evolve` | `off` | `flow` | 1.4.0 — at a flow checkpoint where evolve is due (and no `--retro` conversation runs it), the engine runs `/gld evolve` itself as a headless session (`GLD_UNATTENDED=1`, no permission bypassed, its own $20 cap counted in the run's budget) up to its pull request — the merge stays yours. Off, the checkpoint only says evolve is due |
| `health-facts` | `off` | — | 1.4.0 — code health facts, never a stop or a question: the plan-gate leader gets the repository's trend and the hotspots of the paths the Issue names (`plan_gate.health`), the design author `in/health.md`, the done-gate leader what the change did to them (`done_gate.health`), the work log a 「코드 건강」 fold; a base commit without a snapshot is scanned once (`engine.py health scan`, a few seconds); off by default until two repositories ran with it |
| `health-propose` | `off` | `health-facts` | 1.4.0 — refactor / safety-net Issues from the code health hotspots (1.4.1: and from `shortcut:` comments that name no revisit condition), under caps (2 open, 1 a cycle, 4 in 30 days, 20% of the started Issues, a folder cooling 60 / 90 days): `engine.py health propose` writes the deterministic Issue drafts (no model session) and opens them as `guild:health` Issues through the proposal-Issue device of `engine.py evolve issues` (its ledger, duplicates and declines; 4 open engine proposals of goal-proposals and health-propose together); the sprint's refactor slot drafts from `health candidates` instead of reading git itself; off by default until the closed-unmerged share is seen |
| `evolve-method` | `off` | `repo-contracts` | 1.4.0 — `/gld evolve` reads the method statistics (`engine.py metrics methods`), the code health trend and the declined health Issues as signals and proposes `method` changes: a stricter step contract of this repository as one contract override (by PR — the merge is yours), a drop or a loosening only as a proposal for a person (the overrides carry no loosening); a statistic flagged in two repositories is the engine's, never this repository's |
| `review-lean` | `off` | — | 1.4.1 — the independent auditor of `/gld review` and of the engine's audit step adds a third axis `lean`: dead code or an unused option, a helper this repository already has (named), a new dependency the standard library or an installed one covers, near-copies that must change together — only what the diff adds, with its evidence; MINOR, a shipped new dependency MAJOR; a `shortcut: <limit>, <when to revisit>` comment is a decision, not a finding |
| `knowledge-triggers` | `off` | `knowledge` | 1.4.1 — when an attempt is sent back (a failed test or check, an output-format retry), the ⑥ facts whose `- **Applies**:` line names an error string or a command of that failure are put at the end of its `in/failure-summary.md` (at most 3, 1,500 bytes; nothing matched — the summary as before). evolve's ⑥ fact proposals carry the line (`check-proposal --repo-dir` checks it) |
| `knowledge-usage` | `off` | `knowledge` | 1.4.1 — a role session given knowledge (`in/knowledge.md`, or the knowledge at the end of `in/failure-summary.md`) may name in its result the items that changed what it did (`knowledge_used`, one line each); the engine logs it (`knowledge-used`) and counts per item how often it was given and used (`engine.py knowledge usage`); `/gld evolve` sees ⑥ facts given 10 times since last used as densify candidates (removal stays your merge) |
| `maintenance` | `off` | `flow` | 1.5.0 — the flow's maintenance slot: at the flow's start and every checkpoint `engine.py maintenance file` turns a high / critical security alert with a fixed version (GitHub's Dependabot alerts, or `commands.audit`) into a `guild:maintenance` Issue at the head of the queue, and the open Dependabot pull requests and `commands.outdated` into one rolling dependency Issue (patch / minor) that starts in at most 2 of 10 starts; majors and ecosystems the sandbox cannot reach go on a list for a person. Nothing is written on Dependabot's pull requests — the engine's PR says it supersedes them and Dependabot closes its own after the merge |
| `retro-tune` | `off` | `flow` | 1.5.0 — at a checkpoint the flow moves at most one of its own caps (`--max-open-prs`, `--max-human-waits`, `--every`) by one step when the segment's waits say so, measures it at the next checkpoint and takes it back when it got worse (taken back twice → left alone); a flag you give `flow run` always wins, nothing farther than two from the default is applied, money and safety limits are never touched. Only this machine's flow records change; each change is in the checkpoint comment, `/gld flow status` and `/gld flow retro`, and `/gld flow tune revert` takes one back. See first what it would have done: `engine.py flow tune --dry-run` |
| `delete-orphan-goldens` | `off` | `disclosure` + `allow-test-change` | 1.5.0 — a golden (a file under a `verification` rule of category `golden`, such as a baseline image) that only the tests this Issue deletes or changes named may be deleted with them: the developer declares it `golden-orphaned`, and `verification-frozen` records the deletion instead of failing once the engine finds no tracked file of the branch naming it (its file name, or for a name a test computes the stem before its last `_` / `-`; the engine's `docs/specs/` documents aside) and, at the base, only those test files did. The PR's disclosure line lists the deleted goldens with that evidence; the done-gate leader judges each basis. A golden something else still names, a modified golden and CI / runner / comparison files keep the rule of before (those stay `allow-config-change`'s) |
| `flow-aftercare` | `off` | `flow` | 1.5.6 — the flow's work after its pull requests: while `flow run` runs it reads them every 10 minutes (at most 40 GitHub reads a time). A merged PR whose Issue GitHub left open (the PR did not target the default branch, or its `Closes` line was removed) is closed as completed with one comment saying why — never an Issue a person reopened, never twice; the closed Issue's `guild:ready`, `guild:needs-human` and step labels are taken off. A merge, a review asking for changes, new review comments, a failed CI run, a stop waiting for you and (1.5.13) an Issue that has waited 7 days or more for its prerequisites (`prerequisite-wait` — never expired, never lifted) are said in one comment on the flow tracker and one macOS notification. Nothing is pushed, merged, retargeted or deleted; the sprint is unchanged. See `engine.py flow facts` and the dashboard's flow page |
| `board-cards` | `on` | — | 1.5.7 — with a sprint board set up (`/gld sprint board --setup`; nothing happens without one) `sprint run` and `flow run` move an Issue's card on it: `In progress` when it starts, `Blocked` with the `Needs human` token when it stops for you or fails, `In review` when its PR is open, `Done` when the PR is merged (read at most every 10 minutes, 10 PRs a time) or the Issue is closed. Only the board's column field and `Needs human` are written (Guild's own project); a card the board lacks is added, never twice. A write that fails never stops the run — it is recorded (`engine.py sprint status`, `flow facts`) and tried again at the next chance, three times. `false` turns it off with a board set up |
| `triage-auto` | `off` | `triage` | 1.5.7 — the triage meeting opens by itself when new follow-up Issues wait: between two members of a `sprint run` (R1, before the next member starts, inside the window), at the end of a sprint run (R2 — finished, past its window or halted; not after `sprint stop`) after a `/gld dev` or `/gld resume` outside a sprint or flow (R3, after the Issue's lock is released) and, in a `flow run`, after an item before the next one starts (and at the flow's end; not after `flow stop`). It opens only when that work made a new follow-up Issue — no new one, no meeting and no session. Each meeting costs its sessions, at most `triage_meeting_max_usd` (default $3; a meeting that would go over is not held and the queue waits); a meeting that cannot be held never changes the run. `this-sprint` is never offered yet (no member is added to a running sprint). Unattended, it writes only the decision comment and guild labels: a `close` / `duplicate` decision gets its comment but the Issue stays open for a person to close, and no pull request body is edited (each is recorded as withheld in the meeting's record). Turn it on with both: `"features": {"triage": true, "triage-auto": true}`. Off, `engine.py triage` stays the way to hold one |
| `transient-infra-stop` | `on` | — | 1.5.7 — an outside failure that may pass on its own is reported as what it is: GitHub still failing after the engine's retries (an outage at the start of a run too), the sandbox (srt) not starting a command three times on a loaded machine, or a git remote that does not answer stops the Issue `infra-stop` (not `engine-error`) with what failed, and a sprint or flow it ends halts `infra-stop` (no engine incident). Answer it the same way: `/gld resume N` (rerun) once it answers. `false` brings back `engine-error` |
| `prerequisite-wait` | `off` | — | 1.5.7 — when the plan gate stops because the analysis says `prerequisite: open — #N` (or the Issue's `Depends on` line names #N) and every named Issue / pull request of this repository is still open, the Issue does not ask anyone: it waits as `prerequisite-wait` (no `guild:needs-human` label, not in a person's queue; `engine.py status`, the feed's `stop.prerequisites` and the dashboard's table list it). Nobody has to answer: `/gld resume N` without an answer, the next `sprint run` / `flow run` / epic member look again (one GitHub read each) — all merged (a pull request merged, an Issue closed as completed), the engine starts again from analyze on the merged base; one closed as not planned, a pull request closed without a merge or a missing number, the plan gate goes to a person as before. A person may still answer it like a plan gate (`plan`, `rerun`, `close-as-decided`, `escalate`). Off, the plan gate asks the leader / a person as before |
| `plan-decision-reuse` | `off` | — | 1.5.7 — a plan-gate decision of yours is not asked again: when you answered `plan` at a plan gate and the plan gate comes back for the same Issue (a rerun of `analyze`, a PR review, or `/gld rollback` and a new `/gld dev`) with an analysis of the same type whose risk kinds and acceptance criteria are the ones you decided on or fewer (each criterion compared by its text; a changed or new one, a new risk kind or another type asks you again), the leader is called with your decision — your note, template and `--add` steps, which it must keep — instead of the risk-high stop coming to you; it may still `rerun analyze` or escalate, never close the Issue. The engine log says `human-decision-reused` |
| `plan-notes-to-done-gate` | `off` | — | 1.5.7 — a deferral you wrote at the plan gate is not asked again at the done gate: when you answer `plan` at a plan gate with a note that names acceptance criteria (`AC #2 goes to a follow-up`), the engine keeps those AC ids with each criterion's text; the done-gate leader then sees your note and may approve with such a criterion left `unmet` when your note deferred it — only an AC your note named and whose text has not changed since, never another. The engine opens one follow-up Issue for those criteria and the PR's AC section says they are not in it. Without it a criterion left unmet is a rerun or a question to you, as before |
| `bug-route` | `on` | `disclosure` + `risk-to-leader` | 1.5.7 — a bug whose fix changes no production code is planned on a template without `repro-red` instead of `bug`: `changes: tests-only` (only existing tests change — a test's own wait, isolation or order, an out-of-date expected value) on `refactor`, with the existing tests as the net; `docs-only` / `config-only` (with `stage-select`) on `feature`. When the defect is the test file itself, the bug template's reproduction would be the very file the fix changes, so `repro-red` could never be red after the fix (it used to end in a person's `rerun analyze`). The developer declares `fix-without-repro` (and each changed test), and the PR lists them. `bug` is offered as before when no template of that row can run in the repository. `false` keeps `bug` |
| `additive-schema` | `off` | — | 1.5.7 — a schema change that only adds (a new table or column; nothing that exists altered, dropped or renamed; a migration test) is planned by the leader instead of stopping for you like `data-migration`: the analysis writes `risk_kinds: additive-schema` and a `## Schema change` section (the migration files, what is added, the migration test — its word for the expected migration diff), and the leader's plan must add `data-design` and `data-review` (the engine refuses one without them; without both usable in the catalog the risk stays yours). The PR lists the schema change first in its review list. The engine checks the analysis' word: when the branch's diff drops, renames or alters a table or column, rewrites rows in a named migration, or removes a table definition from one, it stops for you as a hard-to-revert change (`destructive-migration`, the file and the line) — a false hit is answered with `continue`. A binary database file is not read. Turn it on with `"features": {"additive-schema": true}` |
| `test-change-reuse` | `off` | — | 1.5.8 — an `--allow-test-change` of yours is not asked again after `/gld rollback`: when the new `/gld dev` of the same Issue changes base verification files again and every file the `verification-frozen` check would fail on is one you allowed before the rollback, with the same content at the base (the same files or fewer), the engine allows them again — the log says `human-decision-reused` (kind `test-change`) and the PR names whose decision it carries. A file you did not allow, a deletion or rename, or a file the base changed since stops as before. Only allowances you gave while the switch was on count (the engine keeps each file's base content with them) |
| `done-approval-reuse` | `off` | — | 1.5.8 — your done-gate `approve` is not asked again after a PR review: when you approved at the done gate, ran `--pr-review`, and the done gate comes again with the same analysis (type, risk, risk kinds and every acceptance criterion's text), no new plan and nothing irreversible detected, the done-gate leader gets your approval (its note and the HEAD you approved) with what changed since, and may approve on your grounds — leaving `unmet` only a criterion you approved over then; the log says `human-decision-reused` (kind `done-gate-approve`) and the PR's AC section names those criteria. A change beyond the review is the leader's to judge on its own (a rerun, or a question about that new thing only). Only approvals you gave while the switch was on count |
| `worktree-cleanup` | `on` | — | 1.5.9 — the engine's Issue worktrees (`.gld-<repo>-<N>` next to your checkout) are removed when their work is over, so they stop piling up: with `flow-aftercare` on, the flow removes the worktree of a pull request it sees merged or closed without a merge; retro's `records prune` removes the worktree of each member it prunes. Only a worktree with nothing git would lose (no uncommitted change, no untracked file — ignored files are fine), no engine running on its Issue, on the engine's own path and branch `gld/<N>`, and no commit GitHub does not have (that one is kept and the flow says so) — your own worktrees are never touched. Only the folder and git's registration of it go: the branch `gld/<N>` always stays, so `git worktree add ../.gld-<repo>-<N> gld/<N>` brings it back. `engine.py records worktrees --checkout .` lists every engine worktree with what would happen to it (also the ones idle for 14 days with no open PR) and removes only the ones you `--pick` with `--apply`. `false` keeps every Issue worktree as before |
| `local-test-cases` | `off` | — | 1.5.11 — the engine's test-cases session runs on this machine's local model first (Ollama, loopback; `engine.py llm setup --review --steps …,test-cases` must have passed its smoke with num_ctx about 64k): only when its estimated input fits `review.size_ratio` × num_ctx and the machine's heavy-run lock is free at once — otherwise, or with no server, the Claude session at once. A context overflow, a runaway, its own 15-minute limit, no output, no result, no document or a failed `ac-coverage` check undo what it wrote and the Claude session runs in the same attempt — no question, no extra attempt. `/gld status`, the digest ledger and `metrics` count its answers and fallbacks with their reasons (`commands/engine/llm.md`). The review seats stay on Claude |

**Turning one off.** 1.2.0 turns the eight `on` rows above `code-comments` on by default, 1.3.0 `code-comments`, `test-files-not-irreversible` and `evidence-facts` too; a switch the settings do not name takes its default. Write `false` for one in `.claude/guild/config.json` and commit it through a pull request: `"features": {"delta-review": false}`. The engine reads the default branch's file, so the change counts from the next run after the merge.

### Sandbox exceptions

The engine's runs (the repository's named commands) are sandboxed. A repository opens what its commands need in `.claude/guild/config.json` `sandbox_exceptions` — a person writes them and merges them: the engine reads the base commit's file, so a branch cannot open anything for itself. Absent = closed; a judge role never gets one.

| Exception | What it opens | For |
|---|---|---|
| `allow_hosts` | these network hosts, besides `registry_hosts` | runs, the developer |
| `allow_write` | these folders for writing (`{user_tmp}` = the macOS user temp folder) | runs, the developer |
| `allow_local_binding` | a server on a local port, and connections to this machine | runs, the developer |
| `weaker_network_isolation` | the macOS trust service (TLS of some tools) | runs, the developer |
| `browser` | 1.4.2, macOS — a Chromium for the `e2e` command: `playwright-chromium@<version>`, the exact Playwright version of the repository; needs `allow_local_binding` | runs of `commands.e2e` only |

**The e2e browser (1.4.2).** On macOS Chromium cannot start in the sandbox. With `browser` the engine starts it beside each run of the `e2e` command and ends it with the run; the command itself stays in the same sandbox as every other and Playwright's test runner connects to that browser (`PW_TEST_CONNECT_WS_ENDPOINT` — no repository file changes). The browser has a boundary of its own: the sandbox's profile with no outside host and one writable temp folder, plus two fixed rules for the Mach names Chromium registers. Its Playwright is one **you** install once per machine and version, never the repository's `node_modules`, which a role can change:

```bash
npm install --prefix ~/.gld/playwright/1.59.1 --ignore-scripts playwright-core@1.59.1
node ~/.gld/playwright/1.59.1/node_modules/playwright-core/cli.js install chromium-headless-shell
```

```json
"commands": {"e2e": {"cmd": "pnpm build:e2e && pnpm test:e2e", "collects": ["e2e/**/*.spec.ts"]}},
"sandbox_exceptions": {"allow_local_binding": true, "browser": "playwright-chromium@1.59.1"}
```

- `e2e` is then checked locally: take its entry out of `not_checked_locally`, keep (or add) the `e2e` step in `.claude/guild/procedures/*.yaml`, and make the command green on the default branch first — the base check runs it (`engine.py base-check`). With `e2e-evidence` on, a reproduction inside `collects` is an engine run too.
- Pages cannot reach outside hosts (web fonts, analytics): a test that asserts "no console error" has to block or stub them, and a failure that depends on one (a layout that moves while a web font arrives) does not show here — green is then no proof.
- Chromium only. `launchOptions` of the Playwright config (arguments, channel, headed) have no effect on a browser that already runs, and a command that drops its environment (turbo's strict mode) must pass the variable on.
- When the repository updates Playwright, change the version here in the same pull request. An engine before 1.4.2 refuses the key.

**What the sandbox still cannot do (1.4.3).** No browser starts in a role session: a repository script that drives Chrome or Playwright (rasterising an SVG, a screenshot, an OG image) cannot run there. The plan-gate leader is told so and decides where that part goes before any role meets it — an e2e test the engine runs (with `browser` above), a registered `outside_checks` entry, or the manual checklist for a person. And a review cannot open every changed file: files git calls binary (images, fonts) are not required in the audit's `reviewed`; the ones it could not open are listed in the pull request under 「엔진 밖에서 사람이 확인할 것」 as checkboxes for a person — the engine no longer stops for them.

### Repository contract overrides (1.4.0, `repo-contracts`)

A repository changes how the engine runs its steps only by a **difference** — `.claude/guild/contracts/overrides.json`
and the texts it names: a sentence appended to one step's task, a check or a document added to a step, a step stage
selection must always keep, a cap lowered, a method of its own. Only additions and tightenings on the plugin's
allow-list; nothing removes, replaces or raises (loosening is a plugin default, a person's decision). The file comes
in only through a `/gld evolve` pull request a person merges (proposal kind `override`), the engine reads it at each
Issue's base with the switch on, refuses to start on an invalid one, and records what each Issue and session ran
with (state, brief, digest `ov`, the work log, `feed issue`). `engine.py contracts check` shows the file's state —
`current`, `stale` after a plugin upgrade (still applied), `redundant`, `unknown-target`, `invalid` — and the
procedure / role profile copies that drift from the plugin; `/gld update` prints it, `engine.py contracts report`
shows each entry's reach. Replay (`--variant override --override FILE`) and the evaluation set (`--override FILE`)
try a file before it is proposed. Details: `skills/gld/commands/engine/contracts.md`.

### Feed v1 (for tools) and the dashboard

`engine.py feed snapshot | issue | review | sprint | watch` prints the engine records as JSON in one promised shape,
**feed v1** (`skills/gld/engine/data/feed/v1-fields.json`, `schemas/feed-v1-*.schema.json`): read only, no network,
no session. `engine.py dashboard build | watch | path` draws static HTML pages from it in `~/.gld/dashboard/` (no
server, no JavaScript) — `/gld dashboard` opens them. `status --json` is **not** part of the promise; an outside tool
reads the feed (`commands/engine/feed.md`).

- **The promise** (from the 1.3.0 release; during 1.3.0-dev a field may still change): the envelope (`schema`
  "gld-feed", `version`, `minor`, `kind`, `generated_at`, `engine`, `cursor`, `text`, `problems`, `data`), every
  field's name and type, the closed value lists (`kind`, board `column`, attempt `state`, review-inbox `why`), the
  command and argument names and the exit codes (0 · 2 bad arguments · 4 refused). A new field or kind raises `minor`
  only — ignore what you do not know, and show an unknown value of an open list (step ids, reason codes, roles,
  events, templates) as it is. A breaking change raises `version`, and for one minor version `--schema 1` still gives
  the old shape. Not promised: the content of text fields, the wording of `problems[].detail`, array order (but
  Issues newest first and steps in state order).
- **What never leaves the records:** absolute paths (`$GLD`, `$RECORDS`, `~` instead), the remote URL, session and
  comment ids, the roles' instructions, settings / sandbox files, stop and leader notes, a human's answer text, the
  security findings' text (a count only). Texts are redacted and capped.
- **A private repository:** the feed marks it (`repos[].private`) but keeps its titles and notes in the text fields.
  **Whenever a feed output leaves this machine, pass `--no-text`** (every text field null), and do not share the
  dashboard folder.
- **Polling:** `feed snapshot --changed-since <cursor>` answers only what changed since that output;
  `feed watch` streams JSON lines (the snapshot, then the changes).

### Local model (optional, 1.3.0)

A local model on this machine (Ollama, loopback only — `qwen4:35b-a3b-q4_K_M` by default; the plugin installs neither,
`ollama pull …` it yourself) can compress and classify **text fields of the engine records** for people: an Issue's
story on its dashboard page, why a red run failed (`lint`, `doc-lint` … — the rules first, the model only where they
say `unknown`), a class hint for a stop `metrics` leaves unclassified, the kind of a person's review comment in
`evolve signals`, a sprint's story. **Never** a judgement, a route, a GitHub write or a role's instruction: an engine
run never waits for it, calls it or reads it, and with the model off or wrong the engine runs byte for byte the same.

- **Two switches, both on:** the repository's `features.local-llm` (off by default) and this machine's
  `~/.gld/llm.json` (`engine.py llm setup` writes it after checking the model; no file = off). `GLD_LLM=off` turns
  everything off at once. Off, every page and output is as before.
- **Checked or not shown:** an answer is a closed value or a short text that passes its checks (numbers and `#N` that
  are in the input, no word of how it ended — the state comes from the records' head line, a quoted line exactly as
  it is). A failure is the fallback (the head line, the rule's kind, no hint), never a retry at once and never Claude.
- **A heavy job:** one batch at a time, only while no engine or sprint runs (mode `idle`), never beside another
  loaded model, the machine's heavy-run lock tried once and held at most 90 s / 6 calls, the model unloaded after.
  `engine.py llm worker` keeps it going (a dashboard watcher starts one); answers live in `~/.gld/llm/` (0600), never
  in the records.
- `engine.py llm status | setup | run | worker | eval | eval-set` — `skills/gld/commands/engine/llm.md`.

### Watch — the engine's own repeated problems (1.4.0)

`/gld watch` is for the session that improves Guild itself. `engine.py watch scan` reads records the engine already
has — incidents, every Issue's stops, attempts and cost, a person's reruns, the engine proposals box — with **no
model**, groups the same problem at the same place into one finding (`w:<sha12>`, `~/.gld/watch/findings.jsonl`) and
raises it after 2 occurrences since the last fix of that place. `watch wait` runs in the background and ends only when
a new finding is raised, so a session spends nothing while it waits. `watch next` computes the allowed next step per
finding kind — L0 the coordinator's shadow judgment (`watch mark`, `watch report`: precision and recall), L1 a proposal
file, L2 an experiment draft in the engine development tree — raised by success rate only; it never starts evolve and
never changes the engine. A repository's environment problem (a red default branch, a flaky test) is that
repository's: with `features.watch-issues` on, `watch file-issue` opens one `guild:watch` issue there.
Calls: `skills/gld/commands/engine/watch.md`.

### Code health and method statistics (1.4.0)

The engine measures a repository's **code health** itself — no outside tool, no model session — and keeps it in the
engine home, never in the repository (`skills/gld/commands/engine/health.md`):

- `engine.py health scan --repo O/N --git DIR` — the default line's commit, measured once (a few seconds): per
  production file the long functions, nesting, duplicated lines, change and fix frequency over 90 days, the test link
  and the import graph with its cycles, a hotspot score. `health show` · `health trend` (the newest against the median
  of 30–90 days before) read what was kept.
- `engine.py health candidates --repo O/N --github` — the refactor / safety-net Issue candidates in score order and how
  many the caps allow now (2 open, 1 a cycle, 4 in 30 days, 2 of the last 10 started, a folder cooling 60 / 90 days).
  Read only.
- `engine.py metrics methods` — per template × step from the engine records: retry share, returns, cost share,
  findings → change, escapes, with drop / add candidates; a flag in two repositories is the engine's, not a
  repository's.
- Two switches, both off: `health-facts` gives the leader (plan and done gate) and the design author the facts —
  never a stop or a question; `health-propose` writes the health Issues' drafts and lets the sprint's refactor slot
  draft from the candidates; the Issues open through `evolve issues`' device (`--dry-run`: a report). A person merges every health PR, and
  closing a health Issue without a merge cools its folder for 90 days.
- **Operating it:** run `health scan` after a batch of merges (a sprint's retro, the flow's every N Issues), read
  `health trend` there, and `metrics methods` before `/gld evolve`; turn `health-facts` on in one repository for
  five Issues before the next. Replaying a recorded plan / done gate with the facts: `engine.py replay run --variant
  health` (paid; the facts as of that session, nothing after it).

## License

MIT
