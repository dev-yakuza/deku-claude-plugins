---json
{
  "format": 1,
  "role": "infra",
  "class": "judge",
  "tools": ["Read", "Write", "code-query"],
  "model": {
    "phases": {"review": ["sonnet", "medium"]}
  },
  "session_budget_usd": 8.0,
  "writes": [],
  "judgment": 1,
  "from_stage": 3,
  "instructions": ".claude/agents/infra.md"
}
---
