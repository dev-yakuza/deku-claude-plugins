"""Step contracts — data/steps/<id>.json (schemas/step-contract): the loader, and the part of them the engine reads
(1.2.0 D3, design target-design §2).

Two kinds of contract:
  generated     `generated_from` names the data files tools/gen_contracts.py made it from (S2). It restates the start
                procedure, a template or the catalog step by step; the engine still reads those files — nothing here
                acts on a generated contract, but for one field: 1.2.0 C1 `writes_artifact` reads its `artifact`
                writes (the developer steps' code.change — no template names it), for the red-run return target
                with allow-foreign-file in effect (driver._run_failure_owner).
  hand-written  no `generated_from`. The engine reads these:
                `checker`  a run contract judged by the engine module gxengine/steps/<checker>.py. The procedure step
                           `run: <id>` is then no repository command: run_names() lets procedure.check accept the name,
                           command() gives its entry and runner.run_step calls run_checker — one branch on "the contract
                           has a checker", never on a step id. A repository command of the same name is not run.
                `when`     planned_steps(): the plan answer's revision (stage 3+) gets the step where the condition
                           holds; a template does not name it.

run_checker is the engine's only dynamic import: gxengine.steps.<checker>, nothing else (target-design §1 R2).

Layer L2 (it asks catalog's positions); target layer core. Pure but for reading data/steps (cached per folder).
"""

import copy
import functools
import importlib
import json
import os
import re

from . import catalog as catmod, codes, defaults, schema

STEPS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "steps")
STEPS_PACKAGE = "gxengine.steps"
SCHEMA = "step-contract"
BEFORE_FIRST_REVIEW = "before-first-review"
AFTER = "after"
"""1.2.0 L6 `when.at`: right after the last step of `when.after` the procedure has."""
_RUN = codes.StepKind.RUN.value
_MODULE = re.compile(r"\A[a-z][a-z0-9]*(_[a-z0-9]+)*\Z")


class ContractError(Exception):
    """A data/steps file the engine cannot use (unreadable, not the schema, its id not its file name), or a checker
    module that does not exist."""


@functools.lru_cache(maxsize=None)
def _read(steps_dir):
    out = {}
    for f in sorted(os.listdir(steps_dir)):
        if not f.endswith(".json"):
            continue
        path = os.path.join(steps_dir, f)
        try:
            with open(path, encoding="utf-8") as fh:
                c = json.load(fh)
        except (OSError, ValueError) as e:
            raise ContractError(f"data/steps/{f}: {e}") from None
        errs = schema.errors(c, schema.load_schema(SCHEMA))
        if errs:
            raise ContractError(f"data/steps/{f}: " + "; ".join(errs[:5]))
        if c["id"] != f[:-len(".json")]:
            raise ContractError(f"data/steps/{f}: id {c['id']!r} is not the file name")
        out[c["id"]] = c
    return out


def load(steps_dir=STEPS_DIR):
    """{step id: contract} of every data/steps file (a copy). ContractError for a file the engine cannot use."""
    return copy.deepcopy(_read(steps_dir))


def hand_written(steps_dir=STEPS_DIR):
    """{step id: contract} of the contracts without `generated_from` — the ones the engine reads."""
    return {i: c for i, c in load(steps_dir).items() if "generated_from" not in c}


def checker(run_name, steps_dir=STEPS_DIR):
    """The checker module name of the run `run_name` when a hand-written run contract of that id names one, else
    None (a repository or plugin command)."""
    c = _read(steps_dir).get(run_name)
    if c is None or "generated_from" in c or c["kind"] != _RUN:
        return None
    return c.get("checker")


def writes_artifact(step_id, artifact, steps_dir=STEPS_DIR):
    """1.2.0 C1 (target-design §2.1 `writes`, §3.3-2; F12): does the contract of `step_id` write the registry artifact
    `artifact` (a `writes` item `{"artifact": …}`, at the top or in any of its template entries)? False for a step id
    without a contract (a repository's own step)."""
    c = _read(steps_dir).get(step_id)
    if c is None:
        return False
    parts = [c] + list((c.get("templates") or {}).values())
    return any(w.get("artifact") == artifact for p in parts for w in p.get("writes") or ())


def checker_runs(steps_dir=STEPS_DIR):
    """The run names an engine module judges (hand-written run contracts with a checker), sorted."""
    return sorted(i for i in _read(steps_dir) if checker(i, steps_dir))


def run_names(commands, steps_dir=STEPS_DIR):
    """The names a procedure's `run:` may use: the repository settings' commands, then the checker runs."""
    names = list(commands or ())
    return names + [n for n in checker_runs(steps_dir) if n not in names]


def command(config, name, steps_dir=STEPS_DIR):
    """The named-command entry of a run step ({"cmd", "plugin", "timeout_s"} — RepoConfig.command): a checker run's
    is {"cmd": None, "plugin": None, "checker": <module>, "timeout_s": the default}; KeyError for a name that is
    neither."""
    c = checker(name, steps_dir)
    if c is not None:
        return {"cmd": None, "plugin": None, "checker": c, "timeout_s": defaults.RUN_TIMEOUT_MIN * 60}
    return config.command(name)


def run_checker(name, **inp):
    """Judge a checker run: gxengine.steps.<name>.check(steps.Input(**inp)) → steps.Result. ContractError when the
    module does not exist or has no `check`."""
    if not isinstance(name, str) or not _MODULE.match(name):
        raise ContractError(f"bad checker module name {name!r}")
    pkg = importlib.import_module(STEPS_PACKAGE)
    try:
        mod = importlib.import_module(f"{STEPS_PACKAGE}.{name}")
    except ModuleNotFoundError as e:
        if e.name != f"{STEPS_PACKAGE}.{name}":
            raise
        raise ContractError(f"no checker module {STEPS_PACKAGE}.{name}") from None
    fn = getattr(mod, "check", None)
    if not callable(fn):
        raise ContractError(f"checker module {STEPS_PACKAGE}.{name} has no check()")
    result = fn(pkg.Input(**inp))
    if not isinstance(result, pkg.Result):
        raise ContractError(f"{STEPS_PACKAGE}.{name}.check returned {type(result).__name__}, not steps.Result")
    return result


def _after(procedure, when):
    """1.2.0 L6: the step of `when.after` an `after` contract follows — the last of them the procedure has — or None."""
    return next((s for s in reversed(procedure.step_ids) if s in (when.get("after") or ())), None)


def _position(procedure, at, when=None):
    """The index a `when` step goes to in `procedure`, or None (no developer step / no `after` step, or after the
    gate)."""
    if at == AFTER:                                     # 1.2.0 L6: right after the writing step it checks
        lead = _after(procedure, when or {})
        if lead is None:
            return None
        pos = procedure.index(lead) + 1
        return pos if pos <= catmod.gate_index(procedure) else None
    if at != BEFORE_FIRST_REVIEW:
        raise ContractError(f"unknown `when.at` {at!r}")
    dev = catmod.developer_step(procedure)
    if dev is None:
        return None
    review = catmod.first_review_index(procedure)
    pos = review if review is not None else procedure.index(dev) + 1
    return pos if pos <= catmod.gate_index(procedure) else None


def planned_steps(procedure, stage, enabled, steps_dir=STEPS_DIR):
    """The raw step list of `procedure` with the hand-written `when` contracts that hold put in (id order at one
    position), or None when none goes in — then the procedure stays as it is, byte for byte.

    A contract holds when `stage` ≥ its from_stage, `enabled(feature)` is true for its feature (none: always) — 1.2.0
    L6: and for every one of its `features` — and the procedure has no step of its id yet. Only a checker run is added
    this way (`run: <id>`, no inputs). `before-first-review`: no on_fail — it reports, the procedure does not go back
    for it. 1.2.0 L6 `after`: right after the last step of `when.after` the procedure has (none: not added), with
    on_fail back to that step `back_max` times when the contract says so (design-format after design / diagnose)."""
    put = []
    for sid, c in sorted(_read(steps_dir).items()):
        when = c.get("when")
        if when is None or "generated_from" in c:
            continue
        if stage < when.get("from_stage", 1) or (when.get("feature") and not enabled(when["feature"])):
            continue
        if not all(enabled(f) for f in when.get("features") or ()):           # 1.2.0 L6
            continue
        if sid in procedure.step_ids:
            continue
        if not checker(sid, steps_dir):
            raise ContractError(f"data/steps/{sid}.json: only a checker run is added by `when` (1.2.0 D3)")
        pos = _position(procedure, when["at"], when)
        if pos is not None:
            step = {"id": sid, _RUN: sid}
            if when["at"] == AFTER and when.get("back_max"):
                step["on_fail"] = {"back_to": _after(procedure, when), "max": when["back_max"]}
            put.append((pos, step, None))
    if not put:
        return None
    return catmod.insert(procedure, put)
