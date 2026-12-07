"""1.2.0: the shared rules of the engine (design target-design §4, layer `policy`).

A policy module knows no step name: it answers a question about a path, a change or a situation, and every check that
asks the same question asks it here. Policy modules import base / infra modules only (target-design §4.2) and no
engine module imports them from below (tests/test_contracts.py PolicyLayer).

- paths (S5, B1) — what kind of path a path is (`classify`), whether a named path is a plain repository path
  (`plain`). The one definition since B1: runner's flaky rule and testchange ask it (their copies are gone); the
  commit gate keeps its own text (its installed copy has no engine beside it), held equal by a test.
- disclosure (D1) — which changes of a branch a role must disclose (`sensitive`), compared with what it declared
  (`cross_check`). Shadow stage: the driver records the report of a developer attempt, nothing decides with it.
- allowance (P-a) — may a test change go: the Issue's allowances (`grants`), whether a seat may give one
  (`may_grant`), whether a judge takes a change (`ruling`) — today's answers of testchange, the leader, the driver,
  the runner's path checks and the commit gate B1 / B2 / B3, from data/policy/allowance.json. A1: testchange's four
  views, driver.REMOVAL_CHECKS / _test_removal_allowances and leader._test_moves `allowed` call it; testchange.apply,
  leader._test_change_bases and the runner's checks still decide themselves; the commit gate keeps its own B1-B3 (its
  installed copy has no engine beside it).
- reviewdiff (D6s) — what a review role's review.diff leaves out: the sections of this Issue's docs/specs/<N>/
  documents that are the step's own inputs (D6s2: `given`), listed in one block at its top (`leave_out`). Pure; the
  driver applies it with features.slim-review-diff on.
- ownership (P-c, C1) — whose file is a path (`owner`), the steps whose outputs claim it for the foreign-output check
  (`claimants`), may a step change it (`may_write`), the steps that own the files they really changed (`file_owned`),
  from data/policy/ownership.json. C1: the engine's ownership lookups call it (procedure's moved out; results keeps the
  git side).
- judgment (P-d, D1) — the judgment level and answers of a situation, from data/policy/judgment.json. D1: the leader's
  rows and narrowing, the driver's not-reproduced / D9 (`to_human`) and irreversible grade call it; with the
  risk-to-leader switch in `facts["switches"]` its `switched` values apply. L10: `large(situation, answer)` — the
  leader decisions of large effect the PR body names (table `large`, output only).

This file imports nothing: `from . import x` here would read as the infra module of that name to the layer tests.
"""
