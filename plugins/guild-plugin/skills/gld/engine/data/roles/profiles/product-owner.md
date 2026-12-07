---json
{
  "format": 1,
  "role": "product-owner",
  "class": "judge",
  "tools": ["Read", "Write", "code-query"],
  "model": {"default": ["opus", "medium"]},
  "session_budget_usd": 8.0,
  "writes": ["docs/specs/{issue}/product.md"],
  "judgment": 1,
  "from_stage": 3,
  "instructions": ".claude/agents/product-owner.md"
}
---
