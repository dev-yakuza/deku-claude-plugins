# /gld dashboard — the engine's pages in a browser (1.3.0)

Show the human where the engine dashboard is and make sure it stays fresh. The dashboard is a folder of static HTML
pages the engine draws from its records (`commands/engine/dashboard.md`): every repository's board, the running
engines and their agents, the review inbox, each Issue's steps, the verified results, cost and incidents. **Read
only** — no GitHub call, no session, nothing in the repository changes.

`$1` (optional): `once` = draw the pages once, no watcher.

> **Bash**: `<<SKILL_DIR>>/commands/atoms/_bash_rules.md` — each call its own Bash call.
> **Output language**: `config.language` (`_handoff.md` Section K); paths and commands stay as they are.

## Step 1 — Start or find it

- `$1` = `once`:
  ```bash
  python3 -I <<SKILL_DIR>>/engine/engine.py dashboard build
  ```
- otherwise — a watcher keeps the pages fresh and stops by itself after 30 minutes with nothing running and nothing
  changed (`already running` when one does):
  ```bash
  python3 -I <<SKILL_DIR>>/engine/engine.py dashboard watch --detach
  ```

A `refused: …` line → show it and stop.

## Step 2 — Tell the human

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py dashboard path
```

Show the `dashboard:` path as a `file://` link to open in a browser, and the `watcher:` line. Say in one line each:

- the board, the running engines and a running Issue's page refresh every 10 seconds; the others when reopened;
- times are this machine's time zone; costs are the CLI's estimates, not the bill;
- the pages carry Issue titles and role notes (a private repository's too) — the folder (`~/.gld/dashboard`, 0700)
  is not to be shared;
- a tool outside the engine (omc) reads `engine.py feed …` (`commands/engine/feed.md`) or the `feed.json` beside the
  pages, not the HTML.
- every Issue page opens with its head line from the records (column, PR, cost, how long, how often sent back); with
  `features.local-llm` and this machine's local model on (`commands/engine/llm.md`) it also shows the local model's
  checked 「경위」 and a red run's 「실패: kind (추정)」 — a summary, never the engine's judgement.

With the repository switch `features.dashboard` on (the engine settings `.claude/guild/config.json` committed on the default line — `origin/HEAD`, `origin/main`, …, never the branch checked out; off by default), `/gld dev`,
`/gld resume` and `/gld sprint run` start the watcher themselves and print the `dashboard:` line.
