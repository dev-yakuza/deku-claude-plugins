"""1.4.1 lean ③: policy.lean — the sentence features.review-lean adds to the engine's independent audit (design/guild/
24-redesign/v141/lean-design.md §③).

  SWITCH                 the feature switch's name (features.KNOWN) a caller puts among a text's switches when it is
                         in effect
  expand(text, switches) `text` with every {{review-lean:<key>}} filled from data/policy/review-lean.json `texts`:
                         `on` with SWITCH among `switches`, else `off` (empty — the text of before, byte for byte);
                         ValueError for a key the table lacks

The same four shapes and evidence rule as the `guild:lean-axis` block of commands/review.md Step 2.5 and
commands/atoms/_execute_spine.md 3.5a (the conversation copies). Pure: no git, no state, no file but the table.
"""

import json
import os
import re

TABLE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data",
                          "policy", "review-lean.json")
FORMAT = 1
SWITCH = "review-lean"
TEXT_TOKEN = re.compile(r"\{\{review-lean:([a-z0-9.-]+)\}\}")
_TABLE = []


def table():
    """data/policy/review-lean.json (read once, checked)."""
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


def expand(text_, switches=()):
    """`text_` with its {{review-lean:<key>}} tokens filled — see the module docstring."""
    if "{{review-lean:" not in text_:
        return text_
    on = SWITCH in (switches or ())
    rows = table().get("texts") or {}

    def one(m):
        if m.group(1) not in rows:
            raise ValueError(f"no review-lean text {m.group(1)!r}")
        return rows[m.group(1)]["on" if on else "off"]
    return TEXT_TOKEN.sub(one, text_)
