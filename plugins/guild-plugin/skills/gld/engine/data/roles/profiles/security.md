---json
{
  "format": 1,
  "role": "security",
  "class": "judge",
  "tools": ["Read", "Write", "code-query"],
  "model": {
    "phases": {"threat-model": ["opus", "high"], "review": ["opus", "high"]}
  },
  "session_budget_usd": 8.0,
  "writes": ["docs/specs/{issue}/threat-model.md"],
  "judgment": 1,
  "from_stage": 3,
  "instructions": ".claude/agents/security.md"
}
---
