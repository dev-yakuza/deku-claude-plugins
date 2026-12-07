"""The engine's step modules (1.2.0 D3, design target-design §1 `steps`): a run whose hand-written contract names a
`checker` is judged by gxengine/steps/<checker>.py. contracts.run_checker loads it — no module imports a step module
directly.

A step module has one entry, `check(inp: Input) -> Result`. It reads what it needs through `inp` (the procedure, the
Issue's attempt records), writes nothing itself (the runner writes Result.lines as the attempt's run log and
Result.summary into facts.run.checker) and does not raise for a record it cannot read: it says so in the summary.

Layer L3 (step mechanics, imports L0 / L1 only); target layer steps.
"""

import json
import os

from .. import fsafe, schema

RECORD_MAX_BYTES = 16 * 1024 * 1024


class Input:
    """What runner.run_step gives a checker.

    issue      the Issue number
    step       the run step (procedure.Step)
    attempt    its attempt number
    stage      the engine stage
    procedure  the parsed procedure the step belongs to
    records    the engine records folder (every read stays under it, no link followed)
    runs       the Issue's runs/ folder: runs/<step>/<attempt>/ are the attempt folders
    worktree   1.2.0 R7: the Issue's worktree, for a checker that reads a document the steps before it wrote (read
               only); None when the runner does not give it — such a checker raises (the run is infra, never a pass)
    """

    def __init__(self, *, issue, step, attempt, stage, procedure, records, runs, worktree=None):
        self.issue, self.step, self.attempt, self.stage = issue, step, attempt, stage
        self.procedure, self.records, self.runs, self.worktree = procedure, records, runs, worktree

    def attempts(self, step_id):
        """The attempt numbers recorded for `step_id`, ascending ([] when it has none)."""
        try:
            names = os.listdir(os.path.join(self.runs, step_id))
        except (FileNotFoundError, NotADirectoryError):
            return []
        return sorted(int(n) for n in names if n.isdigit() and not n.startswith("0"))

    def read_record(self, step_id, attempt, name, schema_name):
        """The JSON record runs/<step>/<attempt>/<name>, valid against schemas/<schema_name>. FileNotFoundError when
        absent; OSError, ValueError (not UTF-8 / JSON), schema.ValidationError or fsafe.UnsafePath otherwise."""
        path = os.path.join(self.runs, step_id, str(attempt), name)
        raw = fsafe.read_bytes(path, root=self.records, max_bytes=RECORD_MAX_BYTES)
        obj = json.loads(raw.decode("utf-8"))
        schema.validate(obj, schema_name)
        return obj


class Result:
    """What a checker found.

    passed   True = the run step is done; False = check-failed with `detail` (a codes.CheckFailedReason value)
    summary  a JSON object — facts.run.checker.summary
    lines    the text of the attempt's run log, one line each
    """

    def __init__(self, passed, summary, lines, detail=None):
        if not isinstance(passed, bool) or (not passed and not detail):
            raise ValueError("a checker result is passed=True, or passed=False with a detail")
        self.passed, self.summary, self.lines, self.detail = passed, summary, list(lines), detail
