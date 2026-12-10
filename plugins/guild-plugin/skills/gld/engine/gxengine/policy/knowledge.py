"""1.3.0 K1: policy.knowledge — what features.knowledge gives a session (design/guild/24-redesign/v130/
k1-knowledge-design.md §3.3).

  SWITCH                  the feature switch's name (features.KNOWN); a caller puts it among a text's switches when the
                          session got in/knowledge.md
  TRIGGERS_SWITCH         1.4.1: features.knowledge-triggers (requires SWITCH) — driver._knowledge_triggers
  USAGE_SWITCH, USED_HINT 1.4.1: features.knowledge-usage (requires SWITCH) and the line in/knowledge.md and the
                          failure's knowledge end with — the result's `knowledge_used` (results.KNOWLEDGE_USED_PROPERTY)
  expand(text, switches)  `text` with every {{knowledge:<key>}} filled from data/policy/knowledge.json `texts`: `on` with
                          SWITCH among `switches`, else `off` (the text of before, byte for byte); ValueError for a key
                          the table lacks
  role_brief(role)        the brief row of a writing role ({query, paths, budget, kinds, trust}) or None
  leader_brief(situation) the row of the leader's calls (`calls`) when the situation gets one, else None
  table()                 the table (read once, checked)

Pure: no git, no state, no file but the table.
"""

import json
import os
import re

TABLE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data",
                          "policy", "knowledge.json")
FORMAT = 1
SWITCH = "knowledge"
TRIGGERS_SWITCH = "knowledge-triggers"   # 1.4.1 know ①: knowledge whose Applies trigger a failure matches (requires SWITCH)
USAGE_SWITCH = "knowledge-usage"         # 1.4.1 know ②: a session names the knowledge it used (requires SWITCH)
USED_HINT = ("If an item above changed what you did, name it in your result's `knowledge_used`: "
             "{\"id\": \"k:…\", \"how\": one line — what it changed}. Leave the field out when none did.")
IN_FILE = "knowledge.md"
FRAME_TEXT, CALL_TEXT = "frame", "call"
"""The `texts` keys: the common frame's rule 2 ({{knowledge:frame}}) and the leader frame's rule 5 ({{knowledge:call}})."""
TEXT_TOKEN = re.compile(r"\{\{knowledge:([a-z0-9.-]+)\}\}")
ROW_KEYS = ("query", "paths", "budget", "kinds", "trust")
_TABLE = []


def table():
    """data/policy/knowledge.json (read once, checked)."""
    if not _TABLE:
        with open(TABLE_FILE, encoding="utf-8") as fh:
            t = json.load(fh)
        if t.get("format") != FORMAT:
            raise ValueError(f"{TABLE_FILE}: format {t.get('format')!r}, expected {FORMAT}")
        for key, row in (t.get("texts") or {}).items():
            if not isinstance(row, dict) or not all(isinstance(row.get(s), str) for s in ("on", "off")):
                raise ValueError(f"{TABLE_FILE}: texts.{key} needs an `on` and an `off` text")
        briefs = t.get("briefs") or {}
        for row in list((briefs.get("roles") or {}).values()) + [briefs.get("calls") or {}]:
            if not all(k in row for k in ROW_KEYS) or not isinstance(row["budget"], int) or row["budget"] < 0:
                raise ValueError(f"{TABLE_FILE}: a brief row needs {', '.join(ROW_KEYS)} (budget ≥ 0)")
        _TABLE.append(t)
    return _TABLE[0]


def text(key, on):
    rows = table().get("texts") or {}
    if key not in rows:
        raise ValueError(f"no knowledge text {key!r}")
    return rows[key]["on" if on else "off"]


def expand(text_, switches=()):
    """`text_` with its {{knowledge:<key>}} tokens filled — see the module docstring."""
    if "{{knowledge:" not in text_:
        return text_
    on = SWITCH in (switches or ())
    return TEXT_TOKEN.sub(lambda m: text(m.group(1), on), text_)


def role_brief(role):
    row = ((table().get("briefs") or {}).get("roles") or {}).get(role)
    return {k: row[k] for k in ROW_KEYS} if row else None


def leader_brief(situation):
    row = (table().get("briefs") or {}).get("calls") or {}
    return {k: row[k] for k in ROW_KEYS} if situation in (row.get("situations") or ()) else None
