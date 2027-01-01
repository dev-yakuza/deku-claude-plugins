#!/usr/bin/env -S python3 -I -B
"""Step contracts from the templates — 1.2.0 S2 (target-design §2, migration-plan ①).

    python3 -I -B tools/gen_contracts.py           write data/steps/<id>.json
    python3 -I -B tools/gen_contracts.py --check   exit 1 when the committed files differ from a new generation

Reads data/start.json, data/templates/*.json and data/catalog.json — the files the engine still reads — and
writes one contract per step id (schemas/step-contract). 1.2.0 L7: data/switches/<switch>.json says what a feature
switch changes in a step; its block for a step is copied into that contract's `switches.<switch>`. Nothing in the engine reads the contracts yet; this tool
and tests/test_contracts_cover_templates.py are their only readers.

Mechanical, no judgement:
  - kind and its value (role / command / check / op) from the step; one id must have one kind and value everywhere;
  - reads / writes / checks / on_fail = the step's inputs / outputs / checks / on_fail as written (1.2.0 C1, F12: a
    work-role step whose outputs are `[]` writes `{"artifact": "code.change"}` — the change set the registry says it
    makes; the templates are given back without it). Equal in every
    source → at the top; different → in each source's `templates.<name>` entry (none at the top). Absent → absent;
  - `templates.<name>.at` = the step's index in that file, `from_stage` = the first engine stage whose view of the
    file has the step, a read's `from_stage` = the first stage that gives that input. The views are the engine's
    own (instructions.load_start_procedure / load_default_template per stage); a view that is not "the file
    without some steps and inputs" stops the tool (the format could not say it);
  - `catalog` = the entry's index, class and summary;
  - `switches.<switch>` = the step's block of data/switches/<switch>.json as written (its templates must be the
    step's, and every check it names is described in instructions.CHECK_CATALOG or in its own `check_catalog`,
    never in both);
  - generated copies of engine code: `judgment` (by kind; plan-gate is the I1 machine rule in stage 1),
    `tools` (defaults.TOOLS by roles.role_class), `task` (the files instructions.task_text / leader_task_text
    read, with their stages), `command.plugin` (a run name that is a codes.PluginCommand).

Before writing, the tool assembles every source back from the contracts and every stage (`assemble_template`,
`assemble_catalog`) and stops unless they equal the engine's views — what it writes always gives the files back.
A contract file without `generated_from` is written by hand: never written, compared or removed here.
"""

import argparse
import json
import os
import sys

ENGINE_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, ENGINE_ROOT)

from gxengine import codes, defaults, instructions, roles  # noqa: E402

DATA_DIR = os.path.join(ENGINE_ROOT, "data")
STEPS_DIR = os.path.join(DATA_DIR, "steps")
START = "start"
START_FILE = "data/start.json"
CATALOG_FILE = "data/catalog.json"
TEMPLATE_FILE = "data/templates/{}.json"
SWITCHES_DIR = os.path.join(DATA_DIR, "switches")
SWITCH_FILE = "data/switches/{}.json"
STAGES = tuple(range(1, codes.STAGE4 + 1))
KIND_KEYS = tuple(codes.StepKind.values())
FIELDS = (("inputs", "reads"), ("outputs", "writes"), ("checks", "checks"), ("on_fail", "on_fail"))
CATALOG_KEYS = ("id", "role", "class", "inputs", "outputs", "checks", "on_fail", "summary")
CONTRACT_KEYS = ("format", "id", "generated_from", "kind", "judgment", "role", "command", "check", "op", "tools",
                 "task", "reads", "writes", "checks", "on_fail", "templates", "catalog", "switches")
FORMAT = 1
_MISSING = object()

JUDGMENT = {codes.StepKind.ROLE.value: 1, codes.StepKind.RUN.value: 0, codes.StepKind.OP.value: 0,
            codes.StepKind.CHECK.value: 2}
"""0 engine, 1 role, 2 leader, 3 human (target-design §2.1) by kind."""
JUDGMENT_BY_STAGE = {codes.CheckKind.PLAN_GATE.value: [{"value": 0, "stages": [1]},
                                                      {"value": 2, "stages": [s for s in STAGES if s >= 2]}]}
"""Stage 1's plan step is the I1 machine rule (acparse.plan_rule_stop, data/start.json description); from stage 2
the leader's plan gate."""


class GenError(Exception):
    """The sources cannot be written as contracts of this format (an engine data change the tool does not know)."""


# --- the sources --------------------------------------------------------------------

def _read(rel):
    with open(os.path.join(ENGINE_ROOT, rel), encoding="utf-8") as f:
        return f.read()


def template_names():
    """The plugin templates (every one an engine of the last stage has)."""
    return list(instructions.default_template_names(STAGES[-1]))


def source_file(name):
    return START_FILE if name == START else TEMPLATE_FILE.format(name)


def source_names():
    return [START] + template_names()


def _view(name, stage):
    """The engine's view of a source at `stage` (None: the stage has no such template)."""
    if name == START:
        return instructions.load_start_procedure(stage)
    try:
        return instructions.load_default_template(name, stage)
    except KeyError:
        return None


def header(name):
    """The source's file without its steps (format, template, version, description in file order)."""
    doc = json.loads(_read(source_file(name)))
    return {k: v for k, v in doc.items() if k != "steps"}


def catalog_header():
    doc = json.loads(_read(CATALOG_FILE))
    return {k: v for k, v in doc.items() if k != "entries"}


def _kind(step):
    kinds = [k for k in KIND_KEYS if k in step]
    if len(kinds) != 1:
        raise GenError(f"step {step.get('id')!r}: not one kind {kinds}")
    return kinds[0]


def _observe(name):
    """{step id: {"at", "from_stage", "step" (the file's dict), "reads" (None: no inputs)}} of one source."""
    full = json.loads(_read(source_file(name)))
    views = {s: _view(name, s) for s in STAGES}
    if views[STAGES[-1]] != full:
        raise GenError(f"{source_file(name)}: the stage-{STAGES[-1]} view is not the file")
    out = {}
    for at, step in enumerate(full["steps"]):
        sid = step["id"]
        here = {s: next((x for x in views[s]["steps"] if x["id"] == sid), None) if views[s] else None for s in STAGES}
        present = [s for s in STAGES if here[s] is not None]
        if not present or present != list(range(present[0], STAGES[-1] + 1)):
            raise GenError(f"{name}/{sid}: present in stages {present} — not 'from a stage on'")
        first = present[0]
        reads = None
        if "inputs" in step:
            reads = []
            for p in step["inputs"]:
                have = [s for s in present if p in (here[s].get("inputs") or ())]
                if not have or have != list(range(have[0], STAGES[-1] + 1)):
                    raise GenError(f"{name}/{sid}: input {p!r} in stages {have} — not 'from a stage on'")
                reads.append(dict({"path": p}, **({"from_stage": have[0]} if have[0] > first else {})))
        out[sid] = {"at": at, "from_stage": first, "step": step, "reads": reads}
    return out


# --- contracts ----------------------------------------------------------------------

CHANGE_SET = "code.change"
"""1.2.0 C1 (target-design §2.1, F12): the registry artifact a work-role step without outputs makes."""


def _writes(role, outputs):
    """A step's `writes`: its outputs as `path` items; none, and a work role → the change set it makes (C1)."""
    out = [{"path": p} for p in outputs]
    if not out and role and roles.role_class(role) == codes.RoleClass.WORK.value:
        out = [{"artifact": CHANGE_SET}]
    return out


def _field_value(step, key, reads):
    if key not in step:
        return _MISSING
    if key == "inputs":
        return reads
    if key == "outputs":
        return _writes(step.get("role"), step[key])
    return step[key]


def _task(kind, sid, check):
    """The data files instructions read for the step's task text, with the stages that read each."""
    parts = []
    if kind == codes.StepKind.ROLE.value:
        cand = [(f"tasks/{sid}.md", list(STAGES)),
                (f"{instructions.STAGE3_TASKS_DIR}/{sid}.md", [s for s in STAGES if s >= 3]),
                (f"{instructions.STAGE4_TASKS_DIR}/{sid}.md", [s for s in STAGES if s >= codes.STAGE4])]
    elif kind == codes.StepKind.CHECK.value and check in instructions.LEADER_TASK_FILES:
        stem = instructions.LEADER_TASK_FILES[check][0]
        rel3 = f"{instructions.LEADER_STAGE3_DIR}/{stem}.md"
        has3 = os.path.isfile(os.path.join(DATA_DIR, rel3))
        cand = [(f"tasks/{stem}.md", [s for s in STAGES if s >= 2 and (s < 3 or not has3)]),
                (rel3, [s for s in STAGES if s >= 3]),
                (f"{instructions.LEADER_STAGE4_DIR}/{stem}.md", [s for s in STAGES if s >= codes.STAGE4])]
    else:
        return []
    for rel, stages in cand:
        if stages and os.path.isfile(os.path.join(DATA_DIR, rel)):
            parts.append({"file": rel, "stages": stages})
    return parts


def _kind_fields(kind, value):
    if kind == codes.StepKind.ROLE.value:
        return {"role": value, "tools": list(defaults.TOOLS[roles.role_class(value)])}
    if kind == codes.StepKind.RUN.value:
        return {"command": {"plugin" if value in codes.PluginCommand.values() else "named": value}}
    return {kind: value}


def _contract(sid, uses, entry):
    """uses = [(source name, observation)]; entry = (index, catalog dict) or None."""
    kinds = set()
    for name, ob in uses:
        k = _kind(ob["step"])
        kinds.add((k, ob["step"][k]))
    if entry is not None:
        kinds.add((codes.StepKind.ROLE.value, entry[1]["role"]))
    if len(kinds) != 1:
        raise GenError(f"step {sid!r}: different kinds or values {sorted(kinds)} — one contract cannot hold them")
    kind, value = kinds.pop()
    c = {"format": FORMAT, "id": sid,
         "generated_from": [source_file(n) for n, _ in uses] + ([CATALOG_FILE] if entry is not None else []),
         "kind": kind,
         "judgment": JUDGMENT_BY_STAGE.get(value, JUDGMENT[kind]) if kind == codes.StepKind.CHECK.value
         else JUDGMENT[kind]}
    c.update(_kind_fields(kind, value))
    task = _task(kind, sid, value)
    if task:
        c["task"] = task
    per = {n: {} for n, _ in uses}
    for key, field in FIELDS:
        vals = [(n, _field_value(ob["step"], key, ob["reads"])) for n, ob in uses]
        if entry is not None:
            raw = entry[1]
            vals.append((None, _writes(raw.get("role"), raw[key]) if key == "outputs"
                         else [{"path": p} for p in raw[key]] if key == "inputs" else raw[key]))
        if all(v == vals[0][1] for _, v in vals):
            if vals[0][1] is not _MISSING:
                c[field] = vals[0][1]
            continue
        for n, v in vals:
            if n is None:
                raise GenError(f"step {sid!r}: a catalog step in a template too")
            if v is not _MISSING:
                per[n][field] = v
    if uses:
        c["templates"] = {}
        for n, ob in uses:
            e = {"at": ob["at"]}
            if ob["from_stage"] > STAGES[0]:
                e["from_stage"] = ob["from_stage"]
            e.update(per[n])
            c["templates"][n] = e
    if entry is not None:
        c["catalog"] = {"at": entry[0], "class": entry[1]["class"], "summary": entry[1]["summary"]}
    return {k: c[k] for k in CONTRACT_KEYS if k in c}


def build_contracts():
    """{step id: contract} from the sources, checked: assembling them back gives every view and the catalog."""
    obs = {n: _observe(n) for n in source_names()}
    entries = json.loads(_read(CATALOG_FILE))["entries"]
    ids = []
    for n in source_names():
        ids += [i for i in obs[n] if i not in ids]
    ids += [e["id"] for e in entries if e["id"] not in ids]
    cat = {e["id"]: (i, e) for i, e in enumerate(entries)}
    out = {}
    for sid in ids:
        uses = [(n, obs[n][sid]) for n in source_names() if sid in obs[n]]
        out[sid] = _contract(sid, uses, cat.get(sid))
    _self_check(out)
    files = switch_files()
    for name, steps in files:
        others = {c for n, st in files if n != name for b in st.values() for c in b.get("check_catalog", {})}
        for sid, block in steps.items():
            if sid not in out:
                raise GenError(f"{SWITCH_FILE.format(name)}: no step {sid!r}")
            out[sid] = _with_switch(out[sid], name, block, others)
    return out


def switch_files():
    """[(switch name, {step id: block})] of data/switches/<switch>.json, by file name."""
    if not os.path.isdir(SWITCHES_DIR):
        return []
    return [(f[:-len(".json")], json.loads(_read(SWITCH_FILE.format(f[:-len(".json")])))["steps"])
            for f in sorted(os.listdir(SWITCHES_DIR)) if f.endswith(".json")]


def _with_switch(contract, name, block, others=()):
    """`contract` with the switch block; a check it names is in CHECK_CATALOG, its own check_catalog or (1.3.0 C1)
    `others` — another switch file's catalog (code-comments' list is role-text-v2's plus its own check)."""
    where = f"{SWITCH_FILE.format(name)} {contract['id']}"
    own = block.get("check_catalog", {})
    if set(own) & set(instructions.CHECK_CATALOG):
        raise GenError(f"{where}: {sorted(set(own) & set(instructions.CHECK_CATALOG))} already in CHECK_CATALOG")
    named = set()
    for t, entry in block["templates"].items():
        if t not in contract.get("templates", {}):
            raise GenError(f"{where}: the step is not in template {t!r}")
        named |= set(entry["checks"])
    if named - set(instructions.CHECK_CATALOG) - set(own) - set(others) or set(own) - named:
        raise GenError(f"{where}: checks named {sorted(named)}, described here {sorted(own)}")
    c = dict(contract, generated_from=contract["generated_from"] + [SWITCH_FILE.format(name)],
             switches=dict(contract.get("switches", {}), **{name: block}))
    return {k: c[k] for k in CONTRACT_KEYS if k in c}


def _self_check(contracts):
    for name in source_names():
        for s in STAGES:
            want = _view(name, s)
            got = assemble_template(contracts, name, s, header(name))
            if got != want:
                raise GenError(f"{name} stage {s}: the contracts do not give the engine's view back")
    if assemble_catalog(contracts, catalog_header()) != json.loads(_read(CATALOG_FILE)):
        raise GenError("the contracts do not give data/catalog.json back")


# --- assembling back ------------------------------------------------------------------

def _get(contract, entry, field):
    if field in entry:
        return entry[field]
    return contract.get(field, _MISSING)


def kind_value(contract):
    k = contract["kind"]
    if k == codes.StepKind.ROLE.value:
        return contract["role"]
    if k == codes.StepKind.RUN.value:
        cmd = contract["command"]
        return cmd.get("named", cmd.get("plugin"))
    return contract[k]


def step_of(contract, name, stage):
    """The raw step (template key order) of `contract` in source `name` at `stage`, or None when not there."""
    entry = contract.get("templates", {}).get(name)
    if entry is None or entry.get("from_stage", STAGES[0]) > stage:
        return None
    raw = {"id": contract["id"], contract["kind"]: kind_value(contract)}
    for key, field in FIELDS:
        v = _get(contract, entry, field)
        if v is _MISSING:
            continue
        if key == "inputs":
            v = [r["path"] for r in v if r.get("from_stage", STAGES[0]) <= stage]
        elif key == "outputs":
            v = [w["path"] for w in v if "path" in w]
        raw[key] = v
    return raw


def assemble_template(contracts, name, stage, head):
    """Source `name` (a template or `start`) as an engine of `stage` reads it, from the contracts and the file's
    header (format, template, version, description). None when the stage has no step of it (no such template)."""
    found = []
    for c in contracts.values():
        raw = step_of(c, name, stage)
        if raw is not None:
            found.append((c["templates"][name]["at"], raw))
    if not found:
        return None
    out = dict(head)
    out["steps"] = [raw for _, raw in sorted(found, key=lambda x: x[0])]
    return out


def assemble_catalog(contracts, head):
    """data/catalog.json from the contracts and its header (format, version)."""
    found = []
    for c in contracts.values():
        if "catalog" not in c:
            continue
        cat = c["catalog"]
        raw = {"id": c["id"], "role": c["role"], "class": cat["class"],
               "inputs": [r["path"] for r in c["reads"]], "outputs": [w["path"] for w in c["writes"] if "path" in w],
               "checks": c["checks"], "on_fail": c["on_fail"], "summary": cat["summary"]}
        found.append((cat["at"], {k: raw[k] for k in CATALOG_KEYS}))
    out = dict(head)
    out["entries"] = [raw for _, raw in sorted(found, key=lambda x: x[0])]
    return out


def task_parts(contract, stage):
    """The task files of `contract` an engine of `stage` reads, in order."""
    return [p["file"] for p in contract.get("task", ()) if stage in p["stages"]]


# --- files --------------------------------------------------------------------------

def dumps(contract):
    return json.dumps(contract, indent=2, ensure_ascii=False) + "\n"


def generate():
    """{file name: text} of every generated contract."""
    return {f"{sid}.json": dumps(c) for sid, c in build_contracts().items()}


def committed(steps_dir=STEPS_DIR):
    """{file name: text} of the generated contracts in `steps_dir` (files with `generated_from`)."""
    out = {}
    if not os.path.isdir(steps_dir):
        return out
    for f in sorted(os.listdir(steps_dir)):
        if not f.endswith(".json"):
            continue
        with open(os.path.join(steps_dir, f), encoding="utf-8") as fh:
            text = fh.read()
        try:
            generated = "generated_from" in json.loads(text)
        except ValueError:
            generated = True               # unreadable: compared (and replaced) like a generated file
        if generated:
            out[f] = text
    return out


def differences(steps_dir=STEPS_DIR):
    """[(file name, "missing" | "stale" | "extra")] between a new generation and `steps_dir`."""
    new, old = generate(), committed(steps_dir)
    out = [(f, "missing") for f in sorted(set(new) - set(old))]
    out += [(f, "stale") for f in sorted(set(new) & set(old)) if new[f] != old[f]]
    out += [(f, "extra") for f in sorted(set(old) - set(new))]
    return out


def write(steps_dir=STEPS_DIR):
    new = generate()
    os.makedirs(steps_dir, exist_ok=True)
    for f in committed(steps_dir):
        if f not in new:
            os.remove(os.path.join(steps_dir, f))
    for f, text in new.items():
        with open(os.path.join(steps_dir, f), "w", encoding="utf-8") as fh:
            fh.write(text)
    return sorted(new)


def main(argv=None):
    ap = argparse.ArgumentParser(description="data/steps/<id>.json from the templates and the catalog (1.2.0 S2)")
    ap.add_argument("--check", action="store_true", help="compare only; exit 1 when a file differs")
    args = ap.parse_args(argv)
    try:
        if args.check:
            diff = differences()
            for f, what in diff:
                print(f"{what}: data/steps/{f}")
            if diff:
                print("run python3 -I -B tools/gen_contracts.py")
            return 1 if diff else 0
        names = write()
    except GenError as e:
        print(f"gen_contracts: {e}", file=sys.stderr)
        return 2
    print(f"{len(names)} contracts in data/steps/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
