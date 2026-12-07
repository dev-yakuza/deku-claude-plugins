# STAGES SIMULATE — the step selection rules on past Issues (`engine.py stages simulate`, 1.2.0 L4)

**Read-only.** One call applies the step selection rules (`data/policy/stage-select.json`, read by `policy.stages`) to
every finished or stopped Issue of the engine records, as if the engine had chosen the steps with them. It changes
nothing: it reads `~/.gld/records` (no running Issue, no rolled-back folder) and writes only the `--md` / `--json`
files it is given, and refuses one inside the records. Nothing in the engine chooses steps with these rules yet — the
simulation is the evidence for switching them on (1.2.0 L6).

```bash
python3 -I <<SKILL_DIR>>/engine/engine.py stages simulate --repo OWNER/REPO --md OUT --json OUT
```

Options: `--records DIR` (default `<engine home>/records`) · `--repo OWNER/REPO` (one each; default every repository)
· `--since YYYY-MM-DD` / `--until YYYY-MM-DD` (Issues started in that window) · `--md OUT` · `--json OUT` (`-` =
standard output). Without `--json -` it prints one line: Issues, Issues with a dropped step, saved cost, missed.

| Per Issue | From |
|---|---|
| analysis (size, changes, …) | the last plan attempt's `in/leader-input.json` `plan_gate.analysis` — none on an early engine: its rules are unknown and keep the step |
| the change | `facts.changed_files` of the attempt that ended last, without the Issue's own `docs/specs/<N>/` |
| the template | `state.procedure.template` (the plugin's template file); an earlier template of the Issue's `procedure-written` lines is asked the template rules only |

- **Saved** = the cost of the dropped step's sessions (`facts.session.cost_usd`). What the step caused after it
  (a back-to, a developer attempt) and what a missed finding would cost later are not counted.
- **Missed** = the dropped step's findings whose file the next developer attempt changed — the `metrics`
  review-effect rule (findings → change). An author step (test-cases, design) has no findings to miss.
- **Unknown** = Issues where a rule could not tell (no analysis field, no change) — the step stays there.
- Groups: every Issue, and the Issues of engine 1.1.6 and later.
