"""1.5.0 item 1 (design/guild/24-redesign/v150/1-retro-tune-design.md) — the flow's small adjustments: which cap of
data/tune/knobs.json a checkpoint changes by one step, how the next checkpoint judges it, and the ledger that says so.

No LLM, GitHub, git or clock: the rules are data/tune/rules.json, the facts are the segment files (flow/segments/<k>.json)
the flow writes, the time is the caller's. `flow` calls it (features.retro-tune; `flow tune`), `feed` reads the ledger.

The ledger (flow/tune.jsonl, append only, schema flow-tune-line, codes.TuneKind) is the one record: the value a cap has
is its last `applied` / `reverted` / `pinned` line (values), so taking one back is one more line — nothing is edited, no
file of the repository and nothing on GitHub is written (RT-3).

checkpoint(segment, previous, limits, rows, at=, halts=, pinned=) — pure: the lines a closing segment adds:
  1. each adjustment not judged yet is evaluated once `evaluate.segments` checkpoints passed (judge): kept, worse,
     inconclusive. Worse → taken back at once (and frozen the `freeze_after_reverts`-th time), and nothing else changes at
     this checkpoint. One still being measured → nothing changes either.
  2. else the first knob whose rule holds moves one step (propose): not a pinned one (the person gave its flag for this
     run), not a frozen one, not within the cooldown, never past its min / max; farther than `default_span` from its
     default it is only suggested. At most one change a checkpoint (12-01: one at a time, then measure).

A person's side (flow tune revert | freeze | unfreeze | reset): human_revert / human_freeze / human_unfreeze / human_reset
return the lines to append or raise TuneError. Layer: L3 (apps).
"""

import calendar
import json
import os
import time

from . import codes, defaults, fsafe, schema, store

ENGINE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KNOBS_FILE = os.path.join(ENGINE_DIR, "data", "tune", "knobs.json")
RULES_FILE = os.path.join(ENGINE_DIR, "data", "tune", "rules.json")
FORMAT = 1
K, V = codes.TuneKind, codes.TuneVerdict
SETS = (K.APPLIED.value, K.REVERTED.value, K.PINNED.value)
"""The kinds that set a cap's value."""
OPS = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b}
MEASURES = ("merge_wait_share", "human_wait_share", "review_wait_h", "review_closed", "answer_wait_h", "answer_closed",
            "not_due_streak", "signals_over_threshold", "signals_fell", "share_full", "share_full_streak", "share_left",
            "share_starts")
ENGINE, HUMAN = "engine", "human"
RECENT = 10
"""How many adjustments the feed, status and report show."""


class TuneError(ValueError):
    """A table or a ledger that cannot be used, or an answer a person's command gets (refused)."""


# --- the tables -------------------------------------------------------------------------------------------------------

_TABLES = []


def load_tables(knobs_path=KNOBS_FILE, rules_path=RULES_FILE):
    """{knobs: [{name, default (the number), min, max, step, predict}], rules, evidence, cooldown_segments, default_span,
    freeze_after_reverts, evaluate} — read once. TuneError when one is not usable."""
    own = (knobs_path, rules_path) == (KNOBS_FILE, RULES_FILE)
    if own and _TABLES:
        return _TABLES[0]
    got = []
    for path in (knobs_path, rules_path):
        try:
            with open(path, encoding="utf-8") as f:
                t = json.load(f)
        except (OSError, ValueError) as e:
            raise TuneError(f"{path}: {e}") from None
        if not isinstance(t, dict) or t.get("format") != FORMAT:
            raise TuneError(f"{path}: not a tune table (format {FORMAT})")
        got.append(t)
    raw, rules = got
    try:
        knobs = [dict(k, default=getattr(defaults, k["default"])) for k in raw["knobs"]]
        out = {"knobs": knobs, **{k: rules[k] for k in ("rules", "evidence", "cooldown_segments", "default_span",
                                                         "freeze_after_reverts", "evaluate")}}
        if [k["name"] for k in knobs] != list(out["rules"]):
            raise TuneError(f"{rules_path}: the rules are not the knobs of {knobs_path}, in their order")
        for k in knobs:
            if not k["min"] <= k["default"] <= k["max"]:
                raise TuneError(f"{knobs_path}: {k['name']}: the default is outside min / max")
            for way in ("up", "down"):
                for measure, op, _ in out["rules"][k["name"]][way]:
                    if measure not in MEASURES or op not in OPS:
                        raise TuneError(f"{rules_path}: {k['name']}.{way}: unknown condition {measure} {op}")
                if k["predict"][way]["metric"] not in MEASURES or k["predict"][way]["better"] not in ("lower", "higher"):
                    raise TuneError(f"{knobs_path}: {k['name']}: unknown prediction")
        unknown = sorted(set(out["evaluate"]["halts_exempt"]) - set(codes.FlowHalt.values()))
        if unknown:                                                   # 1.5.6 E7: a misspelt halt never exempts
            raise TuneError(f"{rules_path}: evaluate.halts_exempt: not a flow halt: {', '.join(unknown)}")
    except (KeyError, TypeError, AttributeError) as e:
        raise TuneError(f"tune tables: {type(e).__name__}: {e}") from None
    if own:
        _TABLES.append(out)
    return out


def knob_names(tables=None):
    return [k["name"] for k in (tables or load_tables())["knobs"]]


# --- the facts ----------------------------------------------------------------------------------------------------------

def _seconds(a, b):
    """b - a of two engine timestamps, None when one is not one (or they run backwards)."""
    try:
        x, y = (calendar.timegm(time.strptime(str(t)[:19], "%Y-%m-%dT%H:%M:%S")) for t in (a, b))
    except (TypeError, ValueError):
        return None
    return float(y - x) if y >= x else None


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return None if not n else float(xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2)


def wait_median(pairs):
    """(median seconds or None, ended) of [(seconds, still open)]. An open wait is a lower bound: it says something only
    when it is already longer than the median of the ended ones — a pull request opened a minute ago is no fast review."""
    ended = [s for s, open_ in pairs if not open_]
    mid = _median(ended)
    return _median(ended + [s for s, open_ in pairs if open_ and (mid is None or s > mid)]), len(ended)


def wait_facts(items):
    """The segment file's `facts` (but `unread`) from `flow facts` items (flow.facts_object): the median review wait and the median wait
    for a person's answer, and how many of each ended."""
    def of(key, open_key):
        return wait_median([(i[key], bool(i[open_key])) for i in items if i.get(key) is not None])
    (review, reviewed), (answer, answers) = of("review_wait_s", "review_open"), of("human_wait_s", "human_ongoing")
    return {"review_wait_median_s": review, "review_closed": reviewed, "answer_wait_median_s": answer,
            "answer_closed": answers}


NO_FACTS = {"review_wait_median_s": None, "review_closed": 0, "answer_wait_median_s": None, "answer_closed": 0,
            "unread": None}


def measures(segment, previous=(), tables=None):
    """The MEASURES of a closed segment (rules.json `about`); `previous` = the earlier segments, oldest first. None =
    not measurable: its condition is false. The shares count the closing run's items only — the waits in the file are
    that run's (F1-6)."""
    t = tables or load_tables()
    out = dict.fromkeys(MEASURES)
    runs, waits = segment.get("runs") or (), segment.get("waits") or {}
    mine = [s for m in segment.get("members") or () if runs and m.get("run") == max(runs)
            and (s := _seconds(m.get("started"), m.get("ended"))) is not None]
    merge, human = float(waits.get("merge") or 0.0), float(waits.get("human") or 0.0)
    whole = sum(mine) + merge + human
    if len(mine) >= t["evidence"]["share_items_min"] and whole > 0:
        out["merge_wait_share"], out["human_wait_share"] = round(merge / whole, 4), round(human / whole, 4)
    facts = segment.get("facts") or NO_FACTS
    for key, src in (("review_wait_h", "review_wait_median_s"), ("answer_wait_h", "answer_wait_median_s")):
        if facts.get(src) is not None:
            out[key] = round(facts[src] / 3600, 3)
    out["review_closed"], out["answer_closed"] = facts.get("review_closed", 0), facts.get("answer_closed", 0)
    signals, streak = [s.get("evolve_signals") for s in (*previous, segment)], 0
    for n in reversed(signals):
        if n is None or n >= defaults.FLOW_EVOLVE_SIGNALS:
            break
        streak += 1
    out["not_due_streak"] = streak
    if signals[-1] is not None:
        out["signals_over_threshold"] = round(signals[-1] / defaults.FLOW_EVOLVE_SIGNALS, 3)
        if len(signals) > 1 and signals[-2] is not None:
            out["signals_fell"] = int(signals[-1] < signals[-2])
    shares = [_share(s) for s in (*previous, segment)]
    if shares[-1] is not None:
        out["share_full"] = len(shares[-1]["skipped"])
        out["share_left"] = max(0, shares[-1]["max"] - shares[-1]["used"])
        out["share_starts"] = shares[-1]["starts"]
    streak = 0
    for sh in reversed(shares):
        if sh is None or not sh["skipped"]:
            break
        streak += 1
    out["share_full_streak"] = streak
    return out


def _share(segment):
    """The segment's maintenance share facts {used, max, starts, skipped} (flow checkpoint, features.maintenance), or
    None — written before 1.5.0 rt7, the switch off, or not a usable one."""
    sh = (segment.get("maintenance") or {}).get("share") if isinstance(segment.get("maintenance"), dict) else None
    if not isinstance(sh, dict) or not all(isinstance(sh.get(k), int) for k in ("used", "max", "starts")) \
            or not isinstance(sh.get("skipped"), list):
        return None
    return sh


# --- the ledger -------------------------------------------------------------------------------------------------------------

def read(fp):
    """The ledger's lines ([] without one). TuneError for a line that is not one (the caller changes nothing then)."""
    try:
        data = fsafe.read_bytes(fp.tune, root=store._root(fp), max_bytes=store.MAX_RECORD_BYTES)
    except (FileNotFoundError, NotADirectoryError):
        return []
    except (OSError, fsafe.UnsafePath) as e:
        raise TuneError(f"tune.jsonl: {e}") from None
    try:
        return [schema.validate(json.loads(x), "flow-tune-line") for x in data.decode("utf-8").split("\n") if x.strip()]
    except (ValueError, schema.ValidationError) as e:
        raise TuneError(f"tune.jsonl: {e}") from None


def append(fp, rows):
    """Write `rows` at the ledger's end (each checked against the schema first)."""
    rows = [schema.validate(json.loads(json.dumps(r)), "flow-tune-line") for r in rows]
    if not rows:
        return
    fsafe.make_dirs(fp.dir, root=store._root(fp))
    for r in rows:
        fsafe.append_line(fp.tune, json.dumps(r, ensure_ascii=False, separators=(",", ":")), root=store._root(fp))


def _line(kind, at, segment, knob, **fields):
    return {"format": FORMAT, "at": at, "kind": kind.value, "segment": segment, "knob": knob,
            **{k.rstrip("_"): v for k, v in fields.items()}}


def values(rows):
    """{knob: {value, id}} of the knobs the ledger sets: the last applied / reverted / pinned line's value; `id` = the
    adjustment in force (None after a revert or a person's flag)."""
    out = {}
    for r in rows:
        if r["kind"] in SETS:
            out[r["knob"]] = {"value": r["to"], "id": r["id"] if r["kind"] == K.APPLIED.value else None}
    return out


def frozen(rows):
    """The knobs no checkpoint changes until a person unfreezes them, sorted."""
    out = set()
    for r in rows:
        if r["kind"] == K.FROZEN.value:
            out.add(r["knob"])
        elif r["kind"] == K.UNFROZEN.value:
            out.discard(r["knob"])
    return sorted(out)


def unjudged(rows):
    """The applied lines in force without an evaluated line."""
    held, judged = values(rows), {r["id"] for r in rows if r["kind"] == K.EVALUATED.value}
    return [r for r in rows if r["kind"] == K.APPLIED.value and held[r["knob"]]["id"] == r["id"] and r["id"] not in judged]


def _reverts(rows, knob):
    """How often an adjustment of `knob` was taken back since it was last unfrozen (a reset does not count)."""
    n = 0
    for r in rows:
        if r["knob"] == knob:
            n = 0 if r["kind"] == K.UNFROZEN.value else n + (r["kind"] == K.REVERTED.value and not r.get("reset"))
    return n


def _take_back(rows, applied, at, segment, by, tables):
    """The reverted line of `applied` (and the frozen one, the freeze_after_reverts-th time)."""
    knob = applied["knob"]
    out = [_line(K.REVERTED, at, segment, knob, id=applied["id"], from_=values(rows)[knob]["value"], to=applied["from"],
                 by=by)]
    if knob not in frozen(rows) and _reverts([*rows, *out], knob) >= tables["freeze_after_reverts"]:
        out.append(_line(K.FROZEN, at, segment, knob, by=ENGINE))
    return out


# --- a checkpoint ------------------------------------------------------------------------------------------------------------

def judge(applied, after, halts, at, segment, tables):
    """The evaluated line of `applied` at this checkpoint: worse when the flow halted since it was applied for a reason
    outside halts_exempt (`why` halt:<code>), or its metric is worse than before by more than worse_ratio; kept when it
    is better; inconclusive otherwise, and when it cannot be measured."""
    rule, predict = tables["evaluate"], applied["predict"]
    b, a = predict["before"], after.get(predict["metric"])
    why, verdict = "metric", V.INCONCLUSIVE
    halted = [h for ts, h in halts if ts >= applied["at"] and h not in rule["halts_exempt"]]
    if halted:
        why, verdict = f"halt:{halted[0]}", V.WORSE
    elif a is None or b is None:
        why = "not-measured"
    else:
        sign = 1 if predict["better"] == "lower" else -1
        worse_by = sign * (a - b)
        if worse_by < 0:
            verdict = V.KEPT
        elif worse_by > abs(b) * rule["worse_ratio"]:
            verdict = V.WORSE
    return _line(K.EVALUATED, at, segment, applied["knob"], id=applied["id"], verdict=verdict.value,
                 metric=predict["metric"], before=b, after=a, why=why)


def propose(segment, now, limits, rows, at, pinned, tables):
    """The lines of the first knob whose rule holds: an applied one, after the suggested ones it passed on the way."""
    k, out, still = segment["segment"], [], frozen(rows)
    for spec in tables["knobs"]:
        knob, cur = spec["name"], limits.get(spec["name"])
        if cur is None:                                 # not a cap of this run (maintenance_share: features.maintenance)
            continue
        touched = [r["segment"] for r in rows if r["knob"] == knob and r["kind"] in (*SETS, K.SUGGESTED.value)]
        if knob in pinned or knob in still or (touched and k - touched[-1] <= tables["cooldown_segments"]):
            continue
        for way, sign in (("up", 1), ("down", -1)):
            conds = tables["rules"][knob][way]
            if not all(now[m] is not None and OPS[op](now[m], n) for m, op, n in conds):
                continue
            to = cur + sign * spec["step"]
            if not spec["min"] <= cur <= spec["max"] or not spec["min"] <= to <= spec["max"]:
                break                                   # at its end, or a person's value outside the range
            predict = dict(spec["predict"][way], before=now[spec["predict"][way]["metric"]])
            far = abs(to - spec["default"]) > tables["default_span"]
            out.append(_line(K.SUGGESTED if far else K.APPLIED, at, k, knob, id=f"t:{k}:{knob}", from_=cur, to=to,
                             rule={m: now[m] for m, _, _ in conds}, predict=predict))
            if not far:
                return out
            break
    return out


def checkpoint(segment, previous, limits, rows, *, at, halts=(), pinned=(), tables=None):
    """The ledger lines a closing segment adds (module docstring). `previous`: the earlier segments, oldest first;
    `limits`: the caps in force; `rows`: the ledger; `halts`: [(ts, FlowHalt)] of the flow log; `pinned`: the knobs the
    person gave as flags for this run."""
    t = tables or load_tables()
    now, k, out = measures(segment, previous, t), segment["segment"], []
    changed = False
    for applied in unjudged(rows):
        if k - applied["segment"] < t["evaluate"]["segments"]:
            return out
        line = judge(applied, now, halts, at, k, t)
        out.append(line)
        if line["verdict"] == V.WORSE.value:
            out += _take_back([*rows, *out], applied, at, k, ENGINE, t)
            changed = True
    if changed or len(previous) < t["evidence"]["previous_segments"] \
            or len(segment.get("members") or ()) < limits["every"]:
        return out
    return out + propose(segment, now, limits, [*rows, *out], at, pinned, t)


def pin(rows, pinned, *, at, segment):
    """The pinned lines for a person's flags ({knob: value}) of knobs the ledger holds at something else — after the run
    the flag's value is the earlier one, not an adjustment of before it."""
    held = values(rows)
    return [_line(K.PINNED, at, segment, knob, to=v, by=HUMAN) for knob, v in pinned.items()
            if knob in held and (held[knob]["id"] is not None or held[knob]["value"] != v)]


# --- a person's word ----------------------------------------------------------------------------------------------------------

def _known(knob, tables):
    if knob not in knob_names(tables):
        raise TuneError(f"{knob!r} is not one of {', '.join(knob_names(tables))}")


def human_revert(rows, ident=None, *, at, segment, tables=None):
    """Take back the adjustment `ident` (none: the last one in force). It must be in force: one that a later line
    replaced has nothing to take back."""
    t = tables or load_tables()
    force = {v["id"] for v in values(rows).values()} - {None}
    mine = [r for r in rows if r["kind"] == K.APPLIED.value and r["id"] in force and ident in (None, r["id"])]
    if not mine:
        raise TuneError("no adjustment is in force" if ident is None else f"{ident} is not an adjustment in force")
    return _take_back(rows, mine[-1], at, segment, HUMAN, t)


def human_reset(rows, *, at, segment, tables=None):
    """Every knob the ledger moved off its default goes back to it (not counted toward freezing)."""
    t = tables or load_tables()
    held = values(rows)
    return [_line(K.REVERTED, at, segment, s["name"], id=held[s["name"]]["id"], from_=held[s["name"]]["value"],
                  to=s["default"], by=HUMAN, reset=True)
            for s in t["knobs"] if s["name"] in held and held[s["name"]]["value"] != s["default"]]


def human_freeze(rows, knob, *, at, segment, tables=None):
    _known(knob, tables)
    if knob in frozen(rows):
        raise TuneError(f"{knob} is frozen already")
    return [_line(K.FROZEN, at, segment, knob, by=HUMAN)]


def human_unfreeze(rows, knob, *, at, segment, tables=None):
    _known(knob, tables)
    if knob not in frozen(rows):
        raise TuneError(f"{knob} is not frozen")
    return [_line(K.UNFROZEN, at, segment, knob, by=HUMAN)]


# --- what is shown --------------------------------------------------------------------------------------------------------------

def adjustments(rows, recent=RECENT):
    """The last `recent` adjustments and suggestions, oldest first: {id, knob, from, to, state, at} — state: suggested,
    applied (not measured yet), kept, inconclusive, reverted, or pinned (a person's flag replaced it); `at` = its last
    line's time."""
    out, force = {}, {}
    for r in rows:
        kind, knob = r["kind"], r["knob"]
        if kind in (K.APPLIED.value, K.SUGGESTED.value):
            out[r["id"]] = {"id": r["id"], "knob": knob, "from": r["from"], "to": r["to"], "state": kind, "at": r["at"]}
        elif kind == K.EVALUATED.value and r["id"] in out:
            out[r["id"]].update(state=r["verdict"], at=r["at"])
        elif kind in (K.REVERTED.value, K.PINNED.value) and force.get(knob) in out:
            out[force[knob]].update(state=kind, at=r["at"])
        if kind in SETS:
            force[knob] = r["id"] if kind == K.APPLIED.value else None
    return list(out.values())[-recent:]


def summary(rows):
    """`flow status` / `flow report`: {active: the adjustments in force, frozen, last: the last one of all or None} —
    None without a ledger."""
    if not rows:
        return None
    every = adjustments(rows, len(rows))
    force = {v["id"] for v in values(rows).values()} - {None}
    return {"active": [a for a in every if a["id"] in force], "frozen": frozen(rows), "last": every[-1] if every else None}


def _num(x):
    return "—" if x is None else f"{x:g}"


def line_text(r):
    """One ledger line in codes and numbers (the checkpoint comment, `flow tune`)."""
    kind, knob = r["kind"], r["knob"]
    if kind in (K.APPLIED.value, K.SUGGESTED.value):
        why = ", ".join(f"{m} {_num(v)}" for m, v in r["rule"].items())
        return f"{knob} {r['from']}→{r['to']} ({why})" + (" — suggested only" if kind == K.SUGGESTED.value else "")
    if kind == K.EVALUATED.value:
        return (f"eval {r['id']} {r['verdict']} ("
                + (r["why"] if r["why"] != "metric" else f"{r['metric']} {_num(r['before'])}→{_num(r['after'])}") + ")")
    if kind == K.REVERTED.value:
        return f"{knob} {r['from']}→{r['to']} taken back by the {r['by']}"
    if kind == K.PINNED.value:
        return f"{knob} {r['to']} by a person's flag"
    return f"{knob} {kind} by the {r['by']}"
