# FLOW RETRO (a checkpoint's look back — metrics, then evolve when it is due)

**A short retro for a flow checkpoint.** It does not change `commands/sprint/retro.md`: it takes that retro's metric
definitions (Phase 2) to one checkpoint segment and hands to `commands/evolve.md` the way its Phase 5 does. There is no
capacity calibration (a flow has no capacity — its caps are run flags, and with `features.retro-tune` the engine's own
small adjustments, shown in Phase 1: nothing to ask), no tracker to close and no records prune to approve.

`$1` = the segment `K` (default: the last one the flow closed).

> **Bash**: `<<SKILL_DIR>>/commands/atoms/_bash_rules.md` — one command per Bash call. **Output language**:
> `config.language`; machine tokens stay ASCII. Read only until Phase 2.

---

## Phase 1 — The segment's metrics

1. `python3 -I <<SKILL_DIR>>/engine/engine.py flow report --repo OWNER/REPO --json --segment K` — the items with
   their outcomes, stops and `stop_cause` (engine / issue / label), costs and the leader's decisions.
2. `python3 -I <<SKILL_DIR>>/engine/engine.py flow facts --repo OWNER/REPO --json --segment K` — cycle, review wait
   and human wait per item (the sprint facts' definitions), the waits by reason.
3. Summarise for the human, as `commands/sprint/retro.md` Phase 2 defines them: done / stopped / failed, the stop
   causes (engine-caused stops are engine work, not the Issue's), cost per item, cycle and review wait (median), the
   human waits, the waits by reason (merge and human waits say the caps bound the flow), the engine incidents the
   checkpoint comment named. Numbers from the two outputs only — never a guess.
4. **The engine's own adjustments** — `flow report`'s `adjustments` is not empty: end the summary with a table of every
   one of them — what (`knob`), from → to, its `state` (`applied` not measured yet · `kept` · `inconclusive` it stays ·
   `reverted` taken back · `pinned` the human's flag replaced it · `suggested` too far from the default, not applied),
   when — and what is `frozen` (`tune.frozen`). Empty → no table. Nothing is asked: say once that
   `/gld flow tune revert` takes the last one back and `/gld flow tune freeze <cap>` keeps the engine off it. The
   human's own call — never run either without their word.

## Phase 2 — Evolve when it is due

`flow report`'s `flow.evolve_due` true (5 or more unprocessed evolve signals and no `gld/evolve-<n>` PR open) →
read `<<SKILL_DIR>>/commands/evolve.md` and follow it as it is — its result is a pull request, and that PR is the
question (the human merges it or closes it with a reason). The signals are not narrowed to the segment (as
`sprint retro`). Not due → say so and end.
