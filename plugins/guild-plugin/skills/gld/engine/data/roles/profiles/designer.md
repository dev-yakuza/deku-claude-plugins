---json
{
  "format": 1,
  "role": "designer",
  "class": "judge",
  "tools": ["Read", "Write", "code-query"],
  "model": {
    "default": ["sonnet", "medium"],
    "phases": {"ux-design": ["sonnet", "high"], "review": ["sonnet", "medium"]},
    "phases_from_stage": {"ux-design": 3, "review": 3}
  },
  "session_budget_usd": 8.0,
  "writes": ["docs/specs/{issue}/ux.md"],
  "judgment": 1,
  "instructions": ".claude/agents/designer.md"
}
---
