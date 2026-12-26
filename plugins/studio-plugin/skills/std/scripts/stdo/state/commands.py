"""state.py's subcommands, classified for the guard (00-plan §3.4): a subcommand not listed as
evidence-free needs a person's answer (closed side)."""

# stage-done records a stage's completion, not a person's decision: evidence-free. M1b (m1-plan §4.1, D-M1-2): entering
# a held state and recording a stage's results need no evidence either; leaving one (unlock), stopping a video
# (abandon) and a person's settings (overlay) do.
EVIDENCE_FREE = frozenset(["next", "record-brief", "loop", "status", "sync", "shown", "stage-done", "credit-preview",
                           "begin", "record-source", "hold", "release-lock", "record-render", "done",
                           # 0.0.28 §13: a person's later pause request; the guard's allow skips it (NO_AUTO)
                           "ask-before",
                           # 0.2.4: records capture.py recheck's result (a URL source), like record-source
                           "record-recheck",
                           # 0.2.9: the board's clip step (reads s2v, records nothing) and the AI credits' tidy-up
                           "clip-status", "clip-pick-preview", "credit-prune"])
# M0b-2: these record a person's decision and consume the guard's evidence (exit 6 without it)
APPROVAL = frozenset(["approve", "reject-source-diff", "repin", "exclude-output", "unlock", "abandon", "overlay",
                      "credit", "clip-pick"])
EVIDENCE = frozenset(["approve", "approve-actor", "credit", "unlock", "abandon", "move", "overlay",
                      "exclude-output", "rollback", "clip-pick"])
IMPLEMENTED = frozenset(["next", "record-brief", "loop", "status", "sync", "stage-done",  # M0b-1
                         "shown", "approve", "reject-source-diff", "repin", "exclude-output", "unlock",
                         # M1b
                         "begin", "record-source", "hold", "release-lock", "record-render", "done", "abandon",
                         "overlay",
                         # M1g
                         "credit", "credit-preview",
                         # 0.0.28
                         "ask-before",
                         # 0.2.4
                         "record-recheck",
                         # 0.2.9
                         "clip-status", "clip-pick-preview", "clip-pick", "credit-prune"])


def needs_evidence(name):
    return name not in EVIDENCE_FREE

# exit codes (also in commands/atoms/_contract.md)
OK, FAIL, USAGE, REFUSED, WAIT, BUSY, NO_EVIDENCE = 0, 1, 2, 3, 4, 5, 6
