"""1.3.0 C1: policy.comments — the sentences of features.code-comments (design/guild/24-redesign/v130/
c1-code-comments-design.md §1.2, §2.2, §3.4).

  SWITCH                 the feature switch's name (features.KNOWN) a caller puts among a text's switches when it is
                         in effect
  expand(text, switches) `text` with every {{code-comments:<key>}} filled from data/policy/code-comments.json `texts`:
                         `on` with SWITCH among `switches`, else `off` (empty — the text of before, byte for byte);
                         ValueError for a key the table lacks
  text(key, on)          one sentence of the table (the done-gate paragraph is put in by instructions, not by a token)
  table()                the table (read once, checked: every text has an `on` and an `off`)

Pure: no git, no state, no file but the table.
"""

import json
import os
import re

TABLE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data",
                          "policy", "code-comments.json")
FORMAT = 1
SWITCH = "code-comments"
TEXT_TOKEN = re.compile(r"\{\{code-comments:([a-z0-9.-]+)\}\}")
WORK, REVIEW_DESIGN, DONE_GATE = "work", "review-design", "done-gate"
_TABLE = []


def table():
    """data/policy/code-comments.json (read once, checked)."""
    if not _TABLE:
        with open(TABLE_FILE, encoding="utf-8") as fh:
            t = json.load(fh)
        if t.get("format") != FORMAT:
            raise ValueError(f"{TABLE_FILE}: format {t.get('format')!r}, expected {FORMAT}")
        for key, row in (t.get("texts") or {}).items():
            if not isinstance(row, dict) or not all(isinstance(row.get(s), str) for s in ("on", "off")):
                raise ValueError(f"{TABLE_FILE}: texts.{key} needs an `on` and an `off` text")
        _TABLE.append(t)
    return _TABLE[0]


def text(key, on):
    """The `on` / `off` sentence of `key` (ValueError for a key the table lacks)."""
    rows = table().get("texts") or {}
    if key not in rows:
        raise ValueError(f"no code-comments text {key!r}")
    return rows[key]["on" if on else "off"]


def expand(text_, switches=()):
    """`text_` with its {{code-comments:<key>}} tokens filled — see the module docstring."""
    if "{{code-comments:" not in text_:
        return text_
    on = SWITCH in (switches or ())
    return TEXT_TOKEN.sub(lambda m: text(m.group(1), on), text_)
