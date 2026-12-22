# WATCH — the engine's repeated problems in its own records (`engine.py watch …`, 1.4.0 G1)

**No model, no GitHub, nothing written in a repository** — `watch file-issue` alone (below) writes one issue or comment
in a repository that turned `features.watch-issues` on. watch reads records that already exist — the engine's
incidents, every Issue's stops, attempts and cost, the digest of an Issue whose folder is gone, a person's reruns, the
switched evolve sources of a repository whose folder it knows, the engine proposals box — and keeps one ledger in the
engine home: `~/.gld/watch/findings.jsonl` (or `GLD_ENGINE_HOME`). watch is for the **engine's own improvement**
(12-01): a problem of a repository's environment is that repository's — watch only classes it `repo-env`.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py watch scan
python3 -I <<SKILL_DIR>>/engine/engine.py watch wait
python3 -I <<SKILL_DIR>>/engine/engine.py watch list
python3 -I <<SKILL_DIR>>/engine/engine.py watch show ID
python3 -I <<SKILL_DIR>>/engine/engine.py watch mark ID --as agree
python3 -I <<SKILL_DIR>>/engine/engine.py watch report
python3 -I <<SKILL_DIR>>/engine/engine.py watch next ID
python3 -I <<SKILL_DIR>>/engine/engine.py watch file-issue ID
```

| Command | Arguments | What it does |
|---|---|---|
| `watch scan` | `[--records DIR]` (default `<engine home>/records`) `[--json OUT]` (`-` = standard output) | every input once; a `finding` line in the ledger for each new or changed finding; prints the counts per status and each finding raised by this scan (`NEW …`) and every source's status |
| `watch wait` | `[--interval S]` (default 60) `[--timeout-min M]` (default 720) `[--records DIR]` | for a session's **background** call (Bash `run_in_background`): every S seconds it stats the records (the dashboard watcher's fingerprint, the proposals box, `config.json` — nothing read) and scans only when they changed (the first tick always). It **ends** as soon as a scan raises a new finding — **exit 0**, the scan's lines printed — so the session is woken by the call ending and spends nothing while it waits; after M minutes with none **exit 3**; another wait holding `~/.gld/watch/lock` (a live process) **exit 3** at once (a dead holder's lock is taken over) |
| `watch list` | `[--all]` (watching and count-only too) `[--json]` | the findings, raised and handled first |
| `watch show` | `ID` (`w:<sha12>`) `[--json]` | one finding: why, first / last, the fixes of its signature, every evidence id, its handlings and marks (exit 1: not in the ledger) |
| `watch mark` | `ID --as agree\|disagree\|missed` `[--kind K]` `[--note TEXT]` | **the shadow comparison** (L0): the coordinator's judgment of a finding, one `mark` line. `agree` / `disagree` only for a finding watch raised; `missed` for one it has but did not raise — or, with `--kind K`, an evidence id (`stop:…`, an incident slug, a PR) of a problem the coordinator found by hand and watch has no finding for. The last mark of a finding counts |
| `watch report` | `[--json]` | per kind: raised (ever), marked, agree, disagree, missed, **precision** = agree / (agree + disagree), **recall** = agree / (agree + missed) (`—` with nothing to divide), and the kind's **level** (below) |
| `watch next` | `ID` `[--json]` | the **allowed next step** of one finding — computed, deterministic, **nothing run**: its kind's level and why, a stop, and the steps (below) |
| `watch file-issue` | `ID` `[--json]` | a raised `repo-env` finding → **one `guild:watch` issue in its repository** (below), only with `features.watch-issues` on that repository's default line. Refused (exit 4) before any GitHub call: not a raised repo-env finding, its folder not in `config.json`, the switch off; GitHub refusing or a secret in the text → exit 4. Prints `created #n` · `commented #n` · `skipped — why` |

| Input | Read from | Finding kind |
|---|---|---|
| incidents | `<engine home>/incidents/*/incident.json`, every occurrence with its engine's fix ids | `engine-defect` · `engine-suspect` |
| stops | every Issue's log through `metrics`' stop classes (`measure.classify`); an Issue whose folder is gone, its digest lines. A stop that is an incident's occurrence counts there only | `engine-stop` (engine-defect · machine · unclassified) · `rule-friction` (rule-candidate · absolute-line) · `repo-env` (env) · `human-judgment` (tier 3, counted only); a gate stop is none |
| attempts · cost | `state.json` steps' latest attempt (the digest's steps), the Issue's cost | `retry-spike` (the same step at 3 attempts or more in 2 Issues or more) · `cost-spike` (an Issue at 3 times its repository's median of the 30 days before it, at least 3 Issues) |
| a person's rerun | `evolve signals`' records source | `human-fix` (`pr-review-rerun` · `comment-rerun`; a PR's review fix needs GitHub — watch reads none) |
| after the merge | `evolve signals`' `aftermath` — the repository's `features.evolve-aftermath` on its default line | `post-merge-fix` |
| knowledge | `evolve signals`' `knowledge-repeat` — `features.knowledge` on | `knowledge-lag` (shown for that repository's evolve; watch never starts one) |
| engine proposals | `<engine home>/proposals/<owner>/<repo>/*.md`, each `## <id>` | `engine-proposal` (the same id in two repositories is one finding) |

- **Repositories**: `~/.gld/watch/config.json` `{"repos": [{"repo": "owner/name", "dir": "/path/to/checkout"}]}` —
  the list lives in the engine home, never in a project. Without it every repository of the records, with no folder:
  `aftermath` and `knowledge` say `없음(폴더 모름)`.
- **One finding** = one kind at one place: `w:<sha12>` of the kind, the place (`code @ step`, a step, an incident's
  signature, a proposal id) and — for `repo-env`, `post-merge-fix`, `knowledge-lag` — the repository. Otherwise the
  same place in two repositories is one finding. Table: `engine/data/watch/classes.json`; class `guild` (a Guild
  defect), `repo-env`, `human-judgment`, `unknown` (an engine stop with unclassified stops in it).
- **Raised** (`status: raised`) when all hold: the kind may be raised (never tier 3: `count-only`); **2 occurrences or
  more counted after the last fix of its signature** (`engine/data/fixed-defects.json`: an occurrence counts when its
  engine had every fix id, or its version is not older than each fix's version — `counted` beside `count`); and no
  open handling (an experiment, an issue — `handled`). Otherwise `watching`, with why.
- **The ledger** (`engine/schemas/watch-finding.schema.json`) is append only: a scan writes a line only for a new or
  changed finding; the last line of an id is its state; an evidence id it already has is not counted again, and pruned
  records never lower a count. Evidence ids name repositories, Issues, times, incident slugs — never a session's text
  or a path of this machine.

## Levels — how far watch may go, per kind (`engine/data/watch/levels.json`)

| Level | What | Up when | Down / stop |
|---|---|---|---|
| L0 shadow | found and classed only; the coordinator marks it (`watch mark`) | every kind starts here | — |
| L1 proposal | the coordinator's session writes `~/.gld/watch/proposals/<sha12>.md` (evidence, the likely cause, where to change) | the kind's precision ≥ 0.7 over ≥ 10 marks | precision < 0.5 → L0 |
| L2 experiment draft | a delegated session patches the engine development tree on `exp/<sha12>`, `engine.py experiment new --evidence w:<sha12> …`, a first replay (`--max-total-usd` always); adopting it is the coordinator's (a small adjustment) or the user's (a structure) | ≥ 5 L1 proposals of the kind, ≥ 0.6 of them moved to experiments | — |
| L3 | unattended adoption — not in 1.4.0 | — | — |

- **Stops**: a finding whose experiments were discarded or inconclusive **2 times** goes no further (12-01: the same
  problem failing twice); one with **3 `disagree` marks** stays at L0.
- **The experiments are written back**: an experiment whose `--evidence` names `w:<sha12>` becomes that finding's
  `experiment` handling (a `handle` line) when watch next reads the ledger (`scan`, `next`) — open until its verdict
  (adopt / adopt-cost → adopted, discard → discarded, inconclusive); while open the finding is `handled`.
- **One at a time**: an experiment, a replay or an evaluation starts only when the heavy-run lock is free and no
  engine, sprint or flow runs (12-08) — `watch next` says when the lock is held.
- **Not the engine's**: a `repo-env` finding is that repository's problem; `knowledge-lag` and `post-merge-fix` are
  shown for that repository's evolve — **watch never starts evolve** (INV1). A user without the engine development tree
  turns an L2 step into one `contribute` candidate line (sent after a person's review).

## Repository environment issues (`watch file-issue`, `features.watch-issues`)

A `repo-env` finding (a red default branch stopping base-check twice, a flaky test, a tool) is the repository's problem,
not the engine's: with the repository's `features.watch-issues` on (`.claude/guild/config.json` on its **default line**,
read from the folder `config.json` names — the working folder's file never counts) the coordinator opens it there. 12-01
touchpoint ②: an issue derived from existing work is made without asking.

- **The issue**: first body line `<!-- guild:watch sig=<sha12> -->`, title `Guild watch: 반복되는 저장소 환경 문제 — <code>
  (<step>)`, the count, first / last day, the place, the evidence as `#n · code · day` of this repository (at most 20),
  how to close it. Labels `guild:watch` (made when missing) and `type:bug` only when the repository has it. No path of
  this machine, no session text.
- **Duplicates**: an open `guild:watch` issue with the marker → one comment `<!-- guild:watch sig=<sha12> count=<n> -->`
  with the count (the same count never twice). A closed one is not made again within **30 days** of its close (`closed_days`).
- **Caps** (decision G-6): at most **3 open** `guild:watch` issues in the repository and **2 new a week** (the ledger's
  issue handlings) — over a cap: `skipped — 상한`. The three numbers are `data/watch/issues.json` (`open_max`,
  `week_max`, `closed_days` — the coordinator changes them there, no code).
- **The ledger**: the issue is the finding's `issue` handling (`open` → the finding is `handled`; a later `file-issue`
  reads its state — `closed` at its close time — and the finding may be raised again). Run `file-issue` again when the
  count grew. `watch next` names the call for a raised repo-env finding when the switch is on, and (1.5.6) for a
  handled one whose count rose above what its open issue last said (the handling's `count` — the body's, then each
  count comment's; a handling line of before 1.5.6 has none: an occurrence after the issue was filed counts).
