**Goal.** Decide what a person still has to check in this change, and write it as the **Manual Test Checklist** to `docs/specs/<issue>/manual-test-checklist.md`. The automated suite, lint, type check and build already ran as engine steps, and E2E only where the procedure has an `e2e` step (a fact says when it has none: then no e2e spec ran here, and a criterion only an e2e run proves is a checklist item): do not repeat the tester's coverage and do not run anything. The diff is `review.diff` (engine folder); the intent is `analysis.md`, `skeleton.md` and `test-cases.md`.

**Done when**
- Check `qa-acceptance` is `pass`: every acceptance criterion is proven by an automated test (cite its case id in `note`) or covered by a checklist item. It is `fail` when one is neither, or when you found a gap a test could close (below).
- The checklist holds everything a person must verify, each a checkbox item: what to verify, and where / how. Every item ends with the tag of the acceptance criteria it checks, in parentheses — `(AC #2)`, or `(AC #2, #3)` for several: the done gate can call a criterion `manual` only when this checklist names it that way.
- When a repository rule asks the QA step for a record (below), `docs/specs/<issue>/qa-report.md` holds it and `outputs` names it.

File format (keep the markers, write the headings and items in the language of the Issue). With no human item, keep both markers and one line saying that everything is proven automatically and no human check is needed:

```
<!-- guild:manual-qa -->
## Manual Test Checklist
Only what automated tests cannot verify:
- [ ] <what to verify> — <where / how> (AC #1)
<!-- /guild:manual-qa -->
```

**Context**
- **Risk first.** From the scope and the criteria, decide which qualities need a person: exploratory flows, real-device or platform behaviour, usability, visual judgement. A tiny contained change gets a light, justified list.
- **A test before a person.** Before an item goes on the list, ask whether the repository's own test framework could prove it (structure, focus order, keyboard handling, state guards, error text; a visual state by a golden test when the repository has them). If it could, it is a coverage gap, not a human item: `qa-acceptance` is `fail`, with a `major` finding naming the test to write — the step goes back to the developer.
- **What is left for a person:** what could not run here (an environment or platform constraint) and every judgement that needs human perception — not what a test or an engine run already proves. When the diff changes an expected image or a comparison setting, one item asks the person to confirm the new expectation is the intended one.
- **The project's QA record.** Only when this repository's rules — `docs/standards/**` conventions, your role file, a done rule — ask the QA step for a record (a QA report, a release-notes section, a check's raw output as evidence), in the form they give; without such a rule leave `docs/specs/<issue>/qa-report.md` out (no failure). A repository file the rule wants changed (release notes, a changelog, code, tests) is the developer step's even when the rule says "in the QA step": when the change lacks it, say so in the report and give a `major` finding naming the file and the rule.
- **Evidence is copied, not summed up.** You have no shell. The output of a read-only git command a rule asks for (the newest tag and its date, a file's last commit on the base branch, after `git fetch origin`) is in `repo-facts.md` (engine folder): the engine ran it just before your session. Copy the `$ git …` line and every output line under it into the section the rule names, then write your judgement under it — a judgement without the lines is not the record. The output of any other command (a verification script, a format or test run) is the developer step's, in `docs/specs/<issue>/execute-evidence.md` (or the file the rule names): copy it the same way. A command the rule asks for that is not in `repo-facts.md`: write exactly which one is missing (the done gate reads that). One missing from the developer's file: write `<command>: developer step — not produced` and give a `major` finding for it.

For example, a rule "the release-notes section says which release this change goes into, from the newest version tag" gives this section of `qa-report.md` — every line under a `$ git` line copied from `repo-facts.md`, none typed:

```markdown
## Release notes
$ git for-each-ref --sort=-creatordate --count=5 '--format=%(refname:short) %(creatordate:iso) %(objectname:short)' 'refs/tags/v[0-9]*'
v2.3.0 2026-11-28 14:02:51 +0900 4be1c07
v2.2.1 2026-11-14 09:40:12 +0900 9d03a5e

$ git log -1 '--format=%H %ai %s' origin/main -- docs/release-notes.md
1f9e0c2d5a7b48e3a1c6f0d9b2e4a8c7d3f5e1b0 2026-11-28 13:58:02 +0900 docs: release notes for 2.3.0

Judgement: v2.3.0 is the newest version tag and the release notes last changed for it, so this change goes into the next release; the diff adds its line under a new heading in docs/release-notes.md.
```

**Never**
- Every checklist item is something the person MUST do: an instruction, never advice — no "recommended", "if possible", "optionally"; translate such words away.
- Never retype, summarise or invent command output.
- Never write a repository file other than your outputs.
