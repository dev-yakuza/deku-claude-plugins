# /gld watch — the engine watches its own records (1.4.0)

For the session that improves the engine (Guild) itself. watch finds the engine's **repeated problems** in the records
it already has — incidents, stops, attempts, cost, a person's reruns — **with no model**, and computes what may be done
next (`commands/engine/watch.md`). It never starts `/gld evolve`, never changes an engine file and writes nothing in a
repository — except `watch file-issue` in a repository that turned `features.watch-issues` on.

`$1` (optional): `once` = one scan and the raised findings, no waiting · `report` = the shadow numbers per kind.

> **Bash**: `<<SKILL_DIR>>/commands/atoms/_bash_rules.md` — each call its own Bash call.
> **Output language**: `config.language` (`_handoff.md` Section K); ids, paths and commands stay as they are.

## Step 1 — Scan once

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py watch scan
```

Show its first line and every `NEW` line. A `refused: …` line → show it and stop.

- `$1` = `report`:
  ```bash
  python3 -I <<SKILL_DIR>>/engine/engine.py watch report
  ```
  Show the table (precision, recall and level per kind) and stop.
- `$1` = `once`:
  ```bash
  python3 -I <<SKILL_DIR>>/engine/engine.py watch list
  ```
  Do Step 3 for each `raised` finding, then Step 4's questions, and stop.

## Step 2 — Wait in the background

Run it with the Bash tool's **`run_in_background: true`** — never a shell `&`, `nohup` or a polling loop:

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py watch wait
```

The session is woken when the call **ends**; waiting costs nothing, so do not read its output while it runs.

- exit **0** — a new finding was raised: its `NEW` lines are the output → Step 3.
- exit **3** — the time is up (12 hours) or another wait already runs (another session is watching): say so in one
  line and stop.

## Step 3 — Each raised finding: the allowed next step

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py watch next ID
```

Do only what its `다음:` lines allow (the levels: `commands/engine/watch.md` 「Levels」):

| What `watch next` says | Do |
|---|---|
| L0 — `watch mark ID --as agree\|disagree` | read `watch show ID` (its evidence ids) and the records they name; judge whether it is a real engine problem: `watch mark ID --as agree` or `--as disagree`, `--note` one line why. A problem you found by hand that watch has no finding for: `watch mark <evidence id> --as missed --kind K` |
| L1 — a proposal file | write `~/.gld/watch/proposals/<sha12>.md`: the evidence, the likely cause, where in the engine to change it — no patch |
| L2 — an experiment draft | only in the engine development tree and only when the line does not say the heavy-run lock is held: a delegated session patches `exp/<sha12>`, `engine.py experiment new --evidence w:<sha12> …`, one first replay with `--max-total-usd`. Adopting it is the coordinator's (a small adjustment) or the user's (a structure) — never this step. No engine development tree → one `/gld contribute` candidate line instead |
| 저장소 환경 — and `watch file-issue ID` | the repository's problem, not the engine's: run the call below when the line names it (one `guild:watch` issue, or a count comment on the open one); otherwise leave it |
| `… 의 evolve 할 때 표시만` | one line for that repository's next evolve — **never start evolve** (INV1) |
| 없음 · 기다림 · 멈춤 | nothing |

A repository environment finding whose `다음:` line names it (`features.watch-issues` on in that repository):

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py watch file-issue ID
```

Show its line (`created #n` · `commented #n` · `skipped — why`); a `refused: …` line → show it, go on with the next.

## Step 4 — Questions together, then wait again

Ask the human only about a **tier-3** matter (a product decision no Issue holds) or an automatic step that **failed**
(a refused call, a replay over its budget) — all of them in one message, never one per finding. Then Step 2 again.
