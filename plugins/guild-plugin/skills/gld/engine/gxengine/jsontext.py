"""JSON numbers that keep the text they were written with (FC M1, C11 — readiness/v110/rollback-cleanups.md).

`json.loads` + `json.dumps` turns `0.10` into `0.1` and `1e-7` into `1e-07`: the value is the same, the diff a human
reviews is not. `loads` reads every non-integer number as a `Number` (a float that remembers its text); `dumps` writes
a `Number` with that text. Everything else is plain `json`. Used where the engine rewrites a file a human wrote or will
review: `init migrate` (initharness) and the settings draft (tools/convert_config.py, the text `init write` commits).
"""

import json
import re

_MARK = "\x00gld-number:"
_BACK = re.compile(r'"\\u0000gld-number:([-+.0-9eE]+)\\u0000"')


class Number(float):
    """A float read from JSON text, with that text (`text`)."""

    def __new__(cls, text):
        self = super().__new__(cls, text)
        self.text = text if isinstance(text, str) else repr(float(text))       # a copy: its state follows
        return self


def loads(text, **kw):
    """json.loads with every non-integer number a Number."""
    return json.loads(text, parse_float=Number, **kw)


def _has_nul(obj):
    if isinstance(obj, str):
        return "\x00" in obj
    if isinstance(obj, dict):
        return any(_has_nul(k) or _has_nul(v) for k, v in obj.items())
    if isinstance(obj, (list, tuple)):
        return any(_has_nul(v) for v in obj)
    return False


def _marked(obj):
    if isinstance(obj, Number) and obj.text != repr(float(obj)):
        return _MARK + obj.text + "\x00"
    if isinstance(obj, dict):
        return {k: _marked(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_marked(v) for v in obj]
    return obj


def dumps(obj, **kw):
    """json.dumps with every Number written with its own text. An object that holds a NUL character in a string is
    written with plain numbers (the values are the same either way)."""
    if _has_nul(obj):
        return json.dumps(obj, **kw)
    return _BACK.sub(r"\1", json.dumps(_marked(obj), **kw))
