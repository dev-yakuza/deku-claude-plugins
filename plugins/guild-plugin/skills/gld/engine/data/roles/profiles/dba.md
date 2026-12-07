---json
{
  "format": 1,
  "role": "dba",
  "class": "judge",
  "tools": ["Read", "Write", "code-query"],
  "model": {
    "phases": {"data-design": ["sonnet", "high"], "review": ["sonnet", "high"]}
  },
  "session_budget_usd": 8.0,
  "writes": ["docs/specs/{issue}/data.md"],
  "judgment": 1,
  "from_stage": 3,
  "instructions": ".claude/agents/dba.md"
}
---
