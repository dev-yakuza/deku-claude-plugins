# DASHBOARD — static HTML pages of the engine records (`engine.py dashboard …`, 1.3.0 D1)

The dashboard is a folder of HTML pages drawn from the feed (`commands/engine/feed.md`): **no server, no port, no
JavaScript, nothing loaded from the network** (a Content-Security-Policy meta allows inline style only; the only
links are `<a href>` to GitHub). It lives in the engine home, outside every repository:
`<engine home>/dashboard/` (folder 0700, files 0600 — like the records). Open `index.html` in a browser.

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py dashboard build
python3 -I <<SKILL_DIR>>/engine/engine.py dashboard watch --detach
python3 -I <<SKILL_DIR>>/engine/engine.py dashboard path
```

| Command | Arguments | What it does |
|---|---|---|
| `dashboard build` | `[--out DIR]` (default `<engine home>/dashboard`; never inside the records) `[--repo OWNER/REPO]…` (a narrowed build — give it its own `--out`) | draws every page once and writes `feed.json` (the snapshot) beside them; prints `dashboard: <index.html> (<n> files written)` |
| `dashboard watch` | `[--interval S]` (default 5) `[--idle-exit MIN]` (default 30; 0 = never) `[--detach]` | keeps the pages fresh: every interval it **stats** the records (each Issue's state.json, log.jsonl, lock; each sprint; the digest; the incidents) and draws again only when something changed or an engine / sprint runs; a page is written only when its text changed (a temporary file, then a rename — a browser never sees half a page). One watcher per folder (`<folder>/lock`; a second one: `locked: …`, exit 3). It ends by itself after `--idle-exit` minutes with nothing running and nothing changed. `--detach` starts it in the background (`watch.log`, `watch.rc` in the folder) — nothing when one already runs: `dashboard watcher started (pid N)` / `already running` |
| `dashboard path` | — | `dashboard: <index.html>` (`not built yet` when it is not there) and `watcher: running (pid N)` / `watcher: not running` |

| Page | Shows |
|---|---|
| `index.html` | the running engines, the review inbox (why, PR, the verified results), one board per repository (columns: running, needs-leader, needs-human, crashed, in-review, stopped, idle, done, closed, rolled-back) |
| `active.html` | each running Issue: the step it is at, its attempt, role, elapsed time, last event, and its steps with the latest agent (model, effort, cost, the stream's last line) |
| `<owner>/<repo>/<N>.html` | one Issue: the head line (`#N · column · PR · $cost · duration · 되돌아감 n회`, from the records), with the local model on its 「경위」 paragraph (`commands/engine/llm.md` — a checked answer only), column, cost, stop and answers, procedure, the person's evidence runs (「사람 실행」 n, when there are any), the repository contract overrides the Issue runs with (applied / stale / skipped — `features.repo-contracts`), steps and their latest attempts, leader decisions, irreversible changes, included fixes, follow-ups, requests, the security findings' count, the last 30 events |
| `<owner>/<repo>/<N>-review.html` | `feed review`: evidence runs (a run that gave no verdict — `evidence-env-failed`, `evidence-not-collected` — is neutral, not a failure; the engine's reason stands beside the exit code; a run with no exit code yet — no facts — is a neutral `—`), mutations, review verdicts, the done gate (no answer is a neutral `—`), disclosure and the comments the branch adds (counts per code / test part, never which lines), the changed files |
| `engine.html` | cost today / 7 / 30 days (per day, role / leader), the running cost, a quota wait, the heavy-run lock, the 「로컬 모델」 line (on / off, model, today's calls, fallback share, last code), the digest per repository (with the person's evidence runs, 「사람 실행」), incidents, the switches per repository |
| `sprints.html`, `<owner>/<repo>/sprint-<T>.html` | the sprints and their members; a sprint's page opens with its head line (`sprint #T · state · 멤버 n · 끝남 · 멈춤 · 막힘 · $cost`) and, with the local model on, its 「경위」 |
| `flow.html` | 1.4.0 F1-9 — only when a repository has a flow (`engine.py flow run`): per repository the state line (what it waits for, the running item, the checkpoint segment, evolve due), the three caps as gauges (open engine pull requests, stops waiting for a person, the budget), the queue and its skips, the recent items (outcome, stop, PR, cost), the checkpoints, the maintenance slot (`features.maintenance`: the dependency share as a gauge, the security Issues open, the rolling dependency Issue), the caps the engine changed itself (1.5.0, only when there is one — 「자동」 beside a gauge whose cap is one) and the waits by reason; the board (`index.html`) gets a 「흐름」 row per flow linking here. Read from flow.json, its segment files and tune.jsonl only |

- A run a person did with the evidence helper shows 「사람 실행」 beside its attempt.
- A red run's attempt shows 「실패: <kind>」 — the rules' kind, or 「(추정)」 for the local model's; a board card shows the
  Issue's story when you point at it. With `<engine home>/llm.json` the watcher also stats the local model's cache and
  draws again the page of an Issue whose answer the worker wrote, and — a repository's `features.local-llm` on — starts
  a local model worker when none runs (`engine.py llm worker`, detached; the watcher never calls the model). A
  model's text is shown as text (escaped).
- The board, `active.html`, a running Issue's page and a running sprint's pages refresh every 10 seconds (meta
  refresh); a finished Issue's page, `engine.html` and the review pages do not.
- Times are shown in this machine's time zone (the records keep UTC); costs are the CLI's API-price estimates.
- The pages carry the same texts as the feed (titles, notes, the last line — redacted): a private repository's
  Issue titles and notes are in them. Do not share the folder.
