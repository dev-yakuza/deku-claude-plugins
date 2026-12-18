**Goal.** Turn the Issue into `docs/specs/<issue>/analysis.md`, exactly as your role file prescribes (machine fields, `## Acceptance criteria`, `## Requirement map`, `## Assumptions`). Every later role works from it, so a requirement you drop or blur here is lost silently.

**Done when**
- Nothing is missing: every requirement of the Issue and of its collaborators' comments is a row of `## Requirement map` with at least one acceptance criterion. A requirement you leave out keeps its row, with a criterion that states the exclusion.
- Each acceptance criterion is one observable result that a test, a script or a short human check can decide, in your role file's form. It names real things — you read the code the Issue touches before you wrote it — and it includes the failure and edge behaviour the Issue implies. A result only a run outside this machine shows — the whole e2e suite or a job only CI runs (the repository's verification standard says where each check runs), a request to an outside host, a deploy — is a criterion a person or the pull request's CI checks before the merge: say so in it, and never ask for that run's raw output here.
- No fact is left "to be confirmed" that your inputs answer (below); one that stays says which lookup failed or was skipped.
- The machine field `type` is the work the acceptance criteria call for.{{stage-select:analyze.fields}}
- Every choice you made between readings is a line of `## Assumptions` a human can read and disagree with.

**Context**
- Start from `issue.md` in the engine folder: the Issue body, the collaborators' comments and the state of every Issue it references.
- `github-facts.md` (engine folder) holds what the engine looked up on GitHub for you — the related Issues (parent, dependencies, references, the siblings a parent or tracker lists with this one) and their state, the open pull requests that close them with the files each changes, open pull requests that change this Issue's paths, open Issues that mention its code tokens. Answer a question about a sibling, an overlap or an open change from it. `code-search.md` (engine folder), when you have it, holds the engine's `git grep` hits of the Issue's code tokens: answer "where is this used" from it and from reading those files. A fact stays "to be confirmed" only when neither file holds it.
- When this step was returned (see "Returned" below), fix exactly the listed problems and keep the rest of the document as it was — then read the requirement map and the assumptions again, so they still agree with the criteria you changed.
- When `leader-decision.md` is present, it is the human's answer to your earlier question: follow it.

**Never**
- Never guess through a real ambiguity. A dimension you cannot narrow to one reading, whose wrong guess wastes the implementation, is `status: blocked` with `blocked_by.kind: ambiguous` and a note naming the dimension and the choice needed. Everything smaller becomes an explicit assumption.
