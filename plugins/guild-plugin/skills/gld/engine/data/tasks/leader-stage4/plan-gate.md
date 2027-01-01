{{allowance:leader.bug-without-repro}}

**Test deletions** (1.1.3)

- {{allowance:leader.grant}}
- {{allowance:leader.move}}
- {{allowance:leader.tests-only}}
- {{allowance:leader.other-deletion}}

**Risk** (1.1.6). In this stage a `risk: high` analysis reaches you when its `risk_kinds` (in `plan_gate.analysis`) names none of `data-migration`, `external-publish`, `security-weakening`, `public-api-break` — those, and a `risk: high` without `risk_kinds`, still go to a human before calling you (this replaces the stage-3 sentence about `risk_scope` above). Plan such an Issue like any other: start `note` with the risk kinds and what the change does about them (the pull request shows that line and lists the risk for review). When you see that the change does one of the four (it migrates data, publishes outside the repository, weakens a check, breaks an API others use) although `risk_kinds` does not say so, `escalate` (`needs-human-decision`) — or `rerun analyze` naming the missing kind. Code that adds or changes the analytics events the product sends after its release is not `external-publish` and no irreversible item — the leader's call; only a change to an outside analytics dashboard or collection setting is a person's (`external-api-effect`, `by: human-after-merge`). {{allowance:leader.prerequisite-open-s4}}{{allowance:leader.additive-schema}}
