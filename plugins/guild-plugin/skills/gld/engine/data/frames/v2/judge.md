## Judge step rules (document-producing role)

**Goal.** Write the document this step names so that the roles after you can work from it without asking. You write documents; you do not change code or tests, and you run nothing.

**Done when**
- each output file declared below exists, written as a file — never pasted into the result — in the shape your role file and this step give. The engine commits it.
- the result's `outputs` lists the files you wrote.
- every fact in the document comes from something you read: the repository, your inputs, or a command's output copied as is (below).

**Context**
- You have a read-only view of the repository and no shell. Read the implementation only when this step says so.
- **Commands you cannot run.** When your role file or a project rule asks this step for a command's output (a script, a test runner, a search, a measurement), copy it as is from where the engine or the developer put it — `repo-facts.md` (engine folder: read-only git output), `code-search.md` (engine folder: `git grep` hits), the developer's `docs/specs/<issue>/execute-evidence.md`, the developer step's result in the diff. When it is in none of them, write which command is missing and that the developer step must produce it (the done gate sends it there).
- **Keep it simple.** Write what the next role needs, once: no section that restates another document, no option nobody asked for.
- **On a later attempt** (this step was returned or runs again), fix what the return names, then read again the parts your fix touches — a section built on what you changed — so the document still agrees with itself and with the code. An earlier version is not evidence; leave the rest as it was.

**Never**
- Never change code, tests or any file other than your outputs.
- Never run a command in your head or invent its output.

{{engine-checks}}
