"""Feature switches of a repository (the 11-28 distribution decision ④ — design/guild/24-redesign/readiness/transition/
single-name.md §4).

A large new capability ships switched off. A repository turns it on in its engine settings
(`.claude/guild/config.json`, committed — the engine reads the base commit's file):

    "features": {"epics": true}

and once it has been checked there, a later version makes it the default (KNOWN[name]["default"] = True — a
repository that wrote `false` keeps it off).

  - `built`: whether THIS version has the capability's code. A switch that is on for a capability this version
    does not have changes nothing (fail-closed): `enabled` is False and the reason says why.
  - Names this version does not know are accepted and ignored (a newer version's switch must not break an older
    engine reading the same file); `state` lists them so init and status can show a typo.
  - The schema (schemas/repo-config) takes any lower-case name with a boolean value; anything else refuses the
    settings like every other bad key.

⚠ The first public version (1.0.0) refuses any unknown settings key: commit `features` to a repository only after
the version that knows it is released and installed there.
"""

import json

SETTINGS_KEY = "features"
KNOWN = {
    "epics": {
        "default": False,
        "built": True,           # 1.1.0 E1 (readiness/v110/epic.md §4.2); the supervisor itself is E4 — until then an
                                 # epic with the switch on is refused saying so (driver._epic_route)
        "what": "epic Issues (guild:children): the children's order and stack, the parent's integration check",
    },
    "triage": {
        "default": False,
        "built": True,           # 1.2.0 TR1 (readiness/v110/triage.md §2.10): a follow-up the engine creates waits
                                 # for the triage meeting (guild:triage); `engine.py triage` holds the meeting (TR2–TR4)
        "what": "the triage meeting: when each engine-made follow-up Issue is done (next sprint, backlog, close …)",
    },
}


def switches(config):
    """The `features` object of a config (a RepoConfig, its raw dict, or None) — {} when absent."""
    raw = getattr(config, "raw", config) or {}
    got = raw.get(SETTINGS_KEY) if isinstance(raw, dict) else None
    return dict(got) if isinstance(got, dict) else {}


def state(config):
    """{"known": {name: {on, source: repository|default, built, enabled}}, "unknown": [names]}."""
    sw = switches(config)
    known = {}
    for name, spec in KNOWN.items():
        on = bool(sw[name]) if name in sw else spec["default"]
        known[name] = {"on": on, "source": "repository" if name in sw else "default", "built": spec["built"],
                       "enabled": on and spec["built"]}
    return {"known": known, "unknown": sorted(n for n in sw if n not in KNOWN)}


def enabled(config, name):
    """True when the capability `name` runs for this repository: switched on (or on by default) and in this version.
    KeyError for a name the engine does not know (a code error, fail-closed)."""
    spec = KNOWN[name]
    sw = switches(config)
    return bool(sw[name] if name in sw else spec["default"]) and spec["built"]


def off_reason(config, name):
    """Why `name` does not run here, in one clause (for a refusal), or None when it runs."""
    if enabled(config, name):
        return None
    spec, sw = KNOWN[name], switches(config)
    if not spec["built"]:
        on = bool(sw.get(name, spec["default"]))
        return (f"{name} are not supported yet" + (f" (features.{name} is on, but this version has no {name} support)"
                                                    if on else ""))
    return f"{name} are switched off for this repository (features.{name} in .claude/guild/config.json)"


def describe(st):
    """`epics off (default; not in this version)` … for one state() — one line, every known switch."""
    parts = []
    for name, s in st["known"].items():
        word = "on" if s["on"] else "off"
        why = [s["source"]] + ([] if s["built"] else ["not in this version"])
        parts.append(f"{name} {word} ({'; '.join(why)})")
    line = ", ".join(parts)
    if st["unknown"]:
        line += f"; unknown: {', '.join(st['unknown'])} (ignored)"
    return line


def is_default(st):
    """True when nothing differs from the defaults (no switch written, no unknown name)."""
    return not st["unknown"] and all(s["source"] == "default" for s in st["known"].values())


def from_text(text):
    """The state of a config.json text, or None when it is not a JSON object (a display helper — never a gate)."""
    try:
        raw = json.loads(text)
    except (TypeError, ValueError):
        return None
    return state(raw) if isinstance(raw, dict) else None
