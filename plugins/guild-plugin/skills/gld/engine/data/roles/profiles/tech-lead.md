---json
{
  "format": 1,
  "role": "tech-lead",
  "class": "judge",
  "tools": ["Read", "Write", "code-query"],
  "model": {
    "phases": {
      "design": ["sonnet", "high"],
      "review": ["sonnet", "medium"],
      "diagnose": ["sonnet", "high"]
    },
    "phases_from_stage": {"diagnose": 3}
  },
  "session_budget_usd": 8.0,
  "writes": ["docs/specs/{issue}/diagnosis.md", "docs/specs/{issue}/skeleton.md"],
  "judgment": 1,
  "instructions": ".claude/agents/tech-lead.md"
}
---
