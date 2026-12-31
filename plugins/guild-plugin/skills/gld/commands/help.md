# /gld help

**Resolve the installed plugin version first** (its own Read call — do NOT hardcode a version string below): Read `<<SKILL_DIR>>/../../.claude-plugin/plugin.json` and take its `version` field; substitute it for `<PLUGIN_VERSION>` below. A hardcoded literal here goes stale the moment the plugin ships a new version.

Print the following usage overview to the user (adapt formatting to the terminal).

```
Guild (/gld) — a self-evolving agent organization for your repo.
Codebase, agent team, AND you (the overseer) co-evolve.

In this version (<PLUGIN_VERSION>)
  Spine        analyze → design → execute → test → qa, run by per-repo role agents
               (leader convenes specialists by risk) + mid-execute resume
  Intake       plan: a design-doc or epic → a dependency-ordered dev-unit backlog
  Outer loop   evolve (HITL apply) · audit · contribute/update (central↔repo)
               · sprint (plan/run/daily/sync/board — an iteration container, PR stacks, worktree
               isolation) · multi-PR child orchestration
  Memory       ⑥ knowledge · ④ working memory (evolve consolidates) · agent↔agent
               capture · ② standards lifecycle (drift sync + draft→confirmed)
  Enforcement  commit gate (below) · rule lifecycle: gate firing-log → evolve rule
               scorecard → a report line (evolve never demotes or retires a check)
  For you      ③ human-growth engine (onboard + WHY-teaching in review/evolve/dev)
               · qa Manual Test Checklist in the PR body (automation-impossible only)
  Guards       adversarial review — always-on external auditor at execute, and
               the same auditor again at /gld review (the outside yardstick)
               · data-sufficiency gate (evolve blocks on thin data · audit
               banner · review→evolve nudge)

Commit gate (deterministic enforcement layer)
  Authoritative  .git/hooks/pre-commit — blocks a commit carrying a secret or
                 weakening verification (stack-specific rules start draft = warn only)
  Early warning  PreToolUse(Bash) — the same check before the command runs
  Self-guard     PreToolUse(Edit|Write) — asks before its own off-switch/rules are edited
  Managed repo   if lefthook/husky/pre-commit owns the hook, Guild registers itself as
                 one of their commands instead of taking the file over (their config is
                 committed, so the gate then travels with a clone)
  Limits         `git commit --no-verify` skips it · on the unmanaged path `.git/hooks/`
                 is untracked, so a fresh clone needs `/gld update`
  Off-switch     none in guild-plugin (always on)  ·  health check: /gld audit harness

Setup
  /gld init [lang]        Analyze & onboard → harness + Guild (agents) + standards + readiness audit (gaps → guild:harness issues) (one-time)
  /gld config [flags]     Show / adjust Guild settings — --language=<code> | --evolve-nudge=<on|off> (the review-stage "run evolve" reminder)
  Feature switches        1.2.0's new behaviour is per repository, in the engine settings (.claude/guild/config.json "features", merged
                          through a PR) — the README's "Feature switches" table lists each with its default; /gld config says how to see them
  /gld update [--check|--migrate-personas]
                          Adopt newer central Guild improvements, preserving local evolution (also reinstalls the git hook after a fresh clone)

Develop (spine: analyze → design → execute → test → qa — the engine runs every stage; 1.2.0 has no command per stage)
  /gld dev <epic>         1.1.0, features.epics on: the epic engine runs its children in order (stacks, waits for merges), then an integration check closes the parent; `engine.py epic check` shows what it would start
  /gld plan <doc|issue>   Intake (upstream of the spine): decompose a design-doc FILE or an epic ISSUE into a dependency-ordered dev-unit backlog. Default dry-run; --create to make the issues (file → flat + area labels; issue → children under it for /gld dev orchestration)
  /gld dev <issue>        Run the full flow on a GitHub Issue (auto-selects execute variant; leader convenes specialists by risk)
  /gld dev <issue> --base <PR>   1.5.11: your own stack — the Issue starts on the head branch of the open pull request <PR> and its pull request targets it (a draft in a squash-only repository); /gld sprint sync --issue <issue> follows <PR> (new commits, merged)
  /gld review <issue|pr>  Guided pair-programming walkthrough of the PR (pass the issue number — auto-resolves its PR — or a PR number directly) (+ adversarial pre-scan: fresh external auditor on Standards/Spec axes — the same auditor execute already ran, re-run here as the independent measure of whether dev is improving) — one change-unit at a time, explains why, pauses to discuss
  /gld resume <issue>     Auto-detect stage and continue
  /gld status <issue>     Show current progress
  /gld sprint plan        One goal, filled to capacity: goal picks, then other ready work; attended, one-answer decision questions turn waiting issues into ready ones. Orders by dependency (goal first on ties), opens the tracking Issue, commits + pushes the PO/tech-lead verdicts (dry-run; --create to create; --no-ask to skip the questions)
  /gld sprint run         Develop the members unattended to PRs — dependency-ordered, PR-stacked, one git worktree per issue. A rate limit whose reset is within 4h is waited out; a longer one blocks that member and the re-run picks it up. No args = resume the active sprint. --readiness shows the preflight
  /gld sprint daily       Status: what to merge and in what order, what's waiting on you, what broke, the engine's follow-ups waiting for a triage meeting and the command that holds one (read-only; also where a bare `/gld sprint` goes)
  /gld sprint sync        After a merge: on a squash-only repo merge the default branch into the stacked PRs above it, verify, push, ready them; with a board, move merged members' cards to Done (--check = report only)
  /gld sprint retro       Metrics, capacity calibration, evolve, close the sprint, clean up its worktrees and branches (--cleanup <tracker> = cleanup alone for a closed sprint)
  /gld sprint board       Set up / inspect / reset the GitHub Projects kanban (optional)
  /gld flow run           1.4.0 (features.flow): one Ready Issue (guild:ready) after the other, unattended, one at a time — waits when 3 engine PRs are open or 3 stops wait for you, never spends over --max-usd; asks once before it starts (--unattended, --retro, --window)
  /gld flow [status]      The flow's state, caps, running item, recent items and queue (read only; also where a bare `/gld flow` goes) · queue · stop · answer <issue> · retro (a checkpoint's metrics, then evolve when due) · tune (the caps the checkpoints changed by themselves: look, take back)

Diagnose & grow (Outer Loop)
  /gld audit [dim]        Read-only health check — grades harness+team+codebase, routes to evolve (dev weakness) / refactor (codebase). Makes no changes. dim = harness | team | knowledge | standards | evolution | codebase (empty = all)
  /gld evolve [--dry-run|--apply]  Grow the Guild: scan traces → rank → adversarial panel → apply in its own worktree (backup·auto-rollback·provenance·ledger) → one PR through the repo's hooks; you approve by merging. --dry-run = propose only (no changes)
  /gld contribute         Upstream a proven flow improvement to the central plugin (sanitize · dedup · human review before send)

On-demand & observe
  /gld rollback <target>  Safely undo a Guild change (git revert / close PR / reset stage) — non-destructive, confirms first; an engine Issue number → the engine's rollback (closes its PR, deletes gld/N — kept when no PR was opened, unless you ask —, removes the worktree, archives the records — then /gld dev N starts over)
  /gld ask <question>     Cited Q&A over standards + ⑥ knowledge (no guessing)
  /gld onboard [area]     Guided, paced tour of the codebase for a human — teaches the WHY/principles from standards + ⑥ knowledge + hotspots, one stop per turn (ramps a new maintainer)
  /gld monitoring [section] [--html]  Terminal snapshot: Guild 조직 · ⑥/④ status · evolution history · gates · active work · the engine (running, waiting on you, 30-day outcomes and cost, incidents). section = org|knowledge|gates|work|evolution|standards|engine; --html also writes a self-contained dashboard file
  /gld dashboard [once]   1.3.0: the engine's pages in a browser — every repository's board, the running engines and their agents, the review inbox, each Issue's steps and verified results, cost; static files in ~/.gld/dashboard kept fresh by a watcher (read only; features.dashboard on: dev / resume / sprint run start it); with this machine's local model and features.local-llm on, an Issue's story and why a red run failed show there too (engine.py llm — commands/engine/llm.md)
  /gld watch [once|report] 1.4.0: the engine watches its own records — repeated problems found with no model (incidents, stops, retries, cost, reruns), a background wait that wakes the session only on a new one, the allowed next step per finding (shadow judgment → proposal → experiment draft by success rate; never starts evolve); features.watch-issues on: a repository environment problem becomes one guild:watch issue there

  /gld help               This help
```

After printing, if the current repo has no `.claude/guild/` directory, add one line: "This repo is not initialized yet — run `/gld init` to set up Guild."
