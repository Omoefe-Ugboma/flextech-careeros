# AI spending: how to watch it, change it and stop it

The application refuses AI requests that could take its spending past a daily or monthly limit. Reasons and evidence: [Phase 5, workstream 3](../phase-5/03-ai-spending-controls.md). **Not in production yet:** v21 has only per-user limits.

| Setting | Default | Meaning |
|---|---|---|
| `AI_DAILY_BUDGET_USD` | 0.50 | For everyone together, per UTC day |
| `AI_MONTHLY_BUDGET_USD` | 4.00 | Per UTC calendar month. Keep it below OpenAI's hard limit |

$0.50 pays for about 260 typical CV extractions. If every request were as large as allowed, it would pay for about 60.

**See spending** (read only, no AI call):

```powershell
fly ssh console --app careeros-demo -C "python -m scripts.ai_spend"
```

**Stop all AI at once** (needs the owner's approval; restarts the app, about 10 seconds). The rest of the application keeps working:

```powershell
fly secrets set AI_DAILY_BUDGET_USD=0 --app careeros-demo
```

**Start it again, with the default limit:**

```powershell
fly secrets unset AI_DAILY_BUDGET_USD --app careeros-demo
```

**What users see at the limit:** "AI features have reached their limit for now. Nothing was started. Please try again tomorrow" (or "next month"). Nothing is stored and none of their own daily allowance is used.

**Changing the model.** A model without a price in `backend/app/integrations/ai_budget.py` is refused. Add its price from OpenAI's pricing page in the same release.

**OpenAI's own hard limit is still needed.** In the OpenAI console, set $5 with "Enforce a hard limit" switched on, and an alert at $3. The application cannot see other uses of the key.
