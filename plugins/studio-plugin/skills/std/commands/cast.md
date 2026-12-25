# CAST

**A video's cast stage is not this command**: it is the `## cast` section of make
(`python3 "<<SKILL_DIR>>/scripts/setup.py" doc make`), followed by its `## tts`, `## audition` and `## Gate ②`
sections. When `state.py next` says cast, tts, audition or 2, go there (its `doc:` line names it).

The actor commands below (`/std cast list|add|build|audition`):
**Not implemented yet**. It arrives in a later version.

What it will do: stage: assign actors and faces; `cast list|add|build|audition` manage actors.

Do nothing else. Tell the user (in their language) that `/std cast` arrives in a later version,
then show `help` (`python3 "<<SKILL_DIR>>/scripts/setup.py" doc help`).
