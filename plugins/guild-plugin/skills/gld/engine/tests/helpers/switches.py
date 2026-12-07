"""1.2.0 K1 (v120/k1-switch-table.md "K1 — 1.2.0 기본값"): eight feature switches are on by default.

A test written before K1 says which switches it turns on and relied on every other being off (the default then). It
keeps that meaning by writing the others off, the way a repository does in `.claude/guild/config.json`:

    S.config(features=pinned({"disclosure": True}))    # disclosure on, every other K1 switch written false

`pinned()` alone is the engine of before K1 — every switch off. The defaults themselves are tested with no `features`
at all (test_features.Table.test_the_k1_defaults and a default case beside each switch's off case).
"""

from gxengine import features

DEFAULT_ON = tuple(name for name, spec in features.KNOWN.items() if spec["default"])


def pinned(feats=None):
    """`feats` (None: none) with every switch that is on by default and not named in it written false."""
    return dict(dict.fromkeys(DEFAULT_ON, False), **(feats or {}))
