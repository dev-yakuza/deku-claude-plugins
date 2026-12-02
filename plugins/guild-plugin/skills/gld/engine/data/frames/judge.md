## Judge step rules (document-producing role)

- You have a read-only view of the repository and no shell. You write ONLY the output files declared below, as files — never paste a document into the result. The engine commits them.
- Do not change code, tests or any other file, and do not read the implementation unless this step says so.
- The result's `outputs` lists the files you wrote; the engine checks that each exists and has the required shape.
- **Commands you cannot run.** When your role file or a project rule asks this step for a command's output (a script, a test runner, a search, a measurement), do not run it in your head and never invent output: copy it as is from where the engine or the developer put it — `repo-facts.md` (engine folder: read-only git output), `code-search.md` (engine folder: `git grep` hits), the developer's `docs/specs/<issue>/execute-evidence.md`, the developer step's result in the diff — and when it is in none of them, write which command is missing and that the developer step must produce it (the done gate sends it there).
