"""1.2.0 L1: policy.limits — the caps and budgets of one Issue, from one table (design target-design §4.2 `limits`,
plan-4-5 §3.2 L1).

Same-behaviour stage. Today each cap is a constant of its own (defaults.LEADER_CALLS_MAX, PLAN_GATE_RERUN_MAX,
DONE_GATE_RERUN_MAX, CATALOG_ADDS_MAX, DEFER_MAX, FOLLOWUPS_MAX, DEVELOPER_RESUME_MAX, TOTAL_ATTEMPTS_PER_STEP,
SOFT_BUDGET_USD, ABSOLUTE_BUDGET_USD), a number every template step writes (on_fail.max) or a rule in code (the
leader's on-fail rerun and the soft-budget rerun, once each). This module gives the same values from
data/policy/limits.json. L2: the count caps are read from here — steps and apps call value(), the modules below the
policy layer read the same rows through defaults.cap (they may not import policy); the constants are gone (the
budgets' wiring is L3's). L3: the soft
budget has `shapes` rows (template x size, from the M1 prediction table) — only a call that gives a shape sees them.

  value(name, mode, shape)   the cap: a count, or USD for a budget. `mode` (codes.RunMode value) is required for a
                             cap that differs by run mode, checked when given for any other; `shape` = {"template",
                             "size"} (optional) picks a `shapes` row of the cap — the soft budget's (L3), per template x
                             size; without a shape, or none matching, the cap's flat value
  explain(name, ctx)         the sentence a leader or role text says about the cap, filled from the table: ctx
                             "mode" / "shape" as for value, "used" (a count / USD used in the cap's count) adds the
                             used / left clause, "counted" (a key of `counted_text`; 1.2.0 L2) says the count the
                             caller applies instead of the row's (features.leader-limits counts per review round)
  names()                    the caps, in table order
  expand(text)               1.5.6 G5 (E20 kind): a task text's {{limit:<name>}} (the count cap as a word: "five") and
                             {{limit-times:<name>}} ("once", "twice", "three times") filled from value(name) — what a
                             hand-written sentence of a leader text said as a number the repository may lower

1.4.0 P7: value() takes the lower of the table's and the repository's `limit:<name>` contract override of the Issue
this process runs (defaults.limit_overlay — the driver sets it with features.repo-contracts on; empty otherwise).

Pure module: no git, no state, no files but the table (read once). An unknown cap, mode or size is a ValueError (fail
closed: a typo must not drop a cap).
"""

import json
import os
import re

from .. import codes, defaults

TABLE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data",
                          "policy", "limits.json")
FORMAT = 1
COUNT, USD = "count", "usd"
_NAME = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")

_TABLE = []


def table():
    """data/policy/limits.json (read once)."""
    if not _TABLE:
        with open(TABLE_FILE, encoding="utf-8") as fh:
            got = json.load(fh)
        if got.get("format") != FORMAT:
            raise ValueError(f"{TABLE_FILE}: format {got.get('format')!r}, expected {FORMAT}")
        _TABLE.append(got)
    return _TABLE[0]


def names():
    """The caps of the table, in table order."""
    return tuple(table()["limits"])


def _row(name):
    rows = table()["limits"]
    if name not in rows:
        raise ValueError(f"unknown limit {name!r} (one of {', '.join(rows)})")
    return rows[name]


def _mode(mode):
    if mode is not None and mode not in codes.RunMode.values():
        raise ValueError(f"unknown run mode {mode!r}")
    return mode


def _shape_keys(shape):
    """The `shapes` keys a shape matches, most specific first."""
    if shape is None:
        return ()
    if not isinstance(shape, dict) or set(shape) - {"template", "size"}:
        raise ValueError(f"bad shape {shape!r} (a dict of template and size)")
    template, size = shape.get("template"), shape.get("size")
    if template is not None and (not isinstance(template, str) or not _NAME.match(template)):
        raise ValueError(f"bad template {template!r}")
    if size is not None and size not in codes.Size.values():
        raise ValueError(f"unknown size {size!r}")
    keys = []
    if template is not None and size is not None:
        keys.append(f"{template}/{size}")
    if template is not None:
        keys.append(template)
    if size is not None:
        keys.append(f"*/{size}")
    return tuple(keys)


def _pick(entry, name, mode):
    """A number, or the run mode's number of a by-mode object."""
    if isinstance(entry, dict):
        if mode is None:
            raise ValueError(f"limit {name!r} differs by run mode — give the mode")
        return entry[mode]
    return entry


def value(name, mode=None, shape=None):
    """The cap `name` for this run mode and Issue shape (see the module docstring)."""
    row = _row(name)
    mode = _mode(mode)
    shapes = row.get("shapes") or {}
    got = None
    for key in _shape_keys(shape):
        if key in shapes:
            got = _pick(shapes[key], name, mode)
            break
    if got is None:
        got = _pick(row["by_mode"] if "by_mode" in row else row["value"], name, mode)
    lower = defaults.limit_overlay().get(name)            # 1.4.0 P7: a repository's limit override, only lower
    return got if lower is None else min(got, _pick(lower, name, mode))


def _shown(n, unit):
    if unit == USD:
        return f"${n:.2f}"
    return str(n)


def _word(n, unit):
    if unit == COUNT and isinstance(n, int) and 0 <= n < len(_WORDS):
        return _WORDS[n]
    return _shown(n, unit)


def explain(name, ctx=None):
    """The sentence of cap `name` (its `text`), filled from the table — see the module docstring."""
    ctx = ctx or {}
    unknown = set(ctx) - {"mode", "shape", "used", "counted"}
    if unknown:
        raise ValueError(f"unknown explain context {sorted(unknown)}")
    row = _row(name)
    n = value(name, ctx.get("mode"), ctx.get("shape"))
    unit = row["unit"]
    counted = ctx.get("counted", row["counted"])
    if counted not in table()["counted_text"]:
        raise ValueError(f"unknown count {counted!r}")
    text = row["text"].format(max=_shown(n, unit), max_word=_word(n, unit), counted=table()["counted_text"][counted])
    used = ctx.get("used")
    if used is None:
        return text
    if isinstance(used, bool) or not isinstance(used, (int, float)) or used < 0:
        raise ValueError(f"bad used {used!r}")
    left = max(n - used, 0)
    if unit == USD:
        left = round(left, 2)
    return text + table()["used_text"].format(used=_shown(used, unit), left=_shown(left, unit))


TOKEN = re.compile(r"\{\{limit(-times)?:([a-z0-9-]+)\}\}")
"""1.5.6 G5 (E20 kind): a count cap in a task text — {{limit:<name>}} or {{limit-times:<name>}} (expand)."""
_TIMES = {1: "once", 2: "twice"}


def times(n):
    """A count as a number of times: once, twice, three times … (a number from eleven on)."""
    return _TIMES.get(n) or f"{_word(n, COUNT)} times"


def expand(text):
    """1.5.6 G5 (E20 kind): `text` with its {{limit:<name>}} / {{limit-times:<name>}} tokens filled from value(name) —
    the table's cap, lowered by the repository's `limit:<name>` override of the Issue this process runs
    (defaults.limit_overlay). Before it the leader texts wrote the table's number by hand, and an Issue whose repository
    lowered the cap read a count the engine no longer allowed. A text without the tokens is returned unchanged; a
    cap that is not a count is a ValueError (fail closed)."""
    if "{{limit" not in text:
        return text

    def fill(m):
        name = m.group(2)
        if _row(name)["unit"] != COUNT:
            raise ValueError(f"limit {name!r} is not a count cap")
        n = value(name)
        return times(n) if m.group(1) else _word(n, COUNT)
    return TOKEN.sub(fill, text)
