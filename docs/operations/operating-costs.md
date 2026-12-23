# Operating costs

Assessed 2026-12-22, in USD before tax. Prices come from the providers' own pages that day. **User numbers are modelled, not measured:** production has nine accounts and 17 recorded AI requests, all on 20 December 2026.

## Monthly estimate

| | Personal demonstration (up to 5 users) | Pilot (100 active) | Early commercial (1,000 active) |
|---|---|---|---|
| OpenAI, planned | 0.21 | 4.17 | 41.65 |
| OpenAI, every request at its size limit | 1.17 | 23.45 | 234.45 |
| Resend | 0 (Free) | 0 (Free) | 20 (Pro) |
| Fly, with a card | 0 (inside $5) | 0 (inside $5) | 8 to 11 (1 GB machine, 20 GB data) |
| Neon | 0 (Free) | 10 to 19 (Launch) | 19 to 77 (Launch) |
| **Total, likely** | **Under 1** | **About 15** | **About 110** |
| **Total, high** | **About 1** | **About 45** | **About 340** |

500 active users: OpenAI 20.83 planned, 117.22 high. Not included: domain, tax, support, monitoring, legal or compliance work. A pilot or commercial use with real candidates needs separate release approval. One machine has not been load-tested for 1,000 users.

## OpenAI assumptions

`gpt-6-luna`: $0.10 per million input tokens ($0.125 when written to the cache), $0.50 per million output (reasoning included). `text-embedding-3-small`: $0.02 per million.

| Per active user per month | Requests | Planned tokens in / out | Planned cost each | Cost each at the limit |
|---|---|---|---|---|
| CV extraction | 2 | 4,000 / 3,000 | 0.0019 | 0.0070 |
| Job-description extraction | 10 | 2,000 / 2,000 | 0.0012 | 0.0070 |
| Matching | Any | None: rule-based | 0 | 0 |
| Application draft | 8 | 3,000 / 2,500 | 0.0016 | 0.0060 |
| Interview preparation | 2 | 3,000 / 2,500 | 0.0016 | 0.0060 |
| Document question | 15 | 2,500 / 800 | 0.0007 | 0.0048 |
| Embeddings | 30 | 1,000 / 0 | 0.00002 | 0.0006 |

## Controls

| Service | In place | Missing |
|---|---|---|
| OpenAI | Daily limits per user (20 CVs, 50 job descriptions, 30 drafts, 10 interview preparations, 100 embeddings, 30 questions); token limits; two calls at a time | In v21, any limit across all users: $0.50 a day and $4 a month are built but [not released](../phase-5/03-ai-spending-controls.md). One user at every limit costs about $0.94 a day ($1.43 if every extraction is retried). OpenAI offers enforced hard limits |
| Resend | Free plan stops at 100 a day and 3,000 a month; no payment method | In v21 registration allows 300 an hour, so sign-ups can use up the day's emails. Daily shares (50 for registration, 25 for resets) are built but not released |
| Fly | One machine, no automatic scaling | A cap: Fly offers alerts only |
| Neon | Free plan suspends rather than charges | None on Free. On Launch, set a spending limit |

CareerOS checks for unfinished work every 60 seconds, so Neon stays awake while the Fly machine runs. The Free allowance (100 compute hours) covers about 400 hours at the smallest size: about 13 hours a day.

## Monthly checklist

Do this on the 1st of each month and note the figures below.

- [ ] **Fly** (Dashboard, Billing): amount so far, spend alert still set, one machine and one volume only.
- [ ] **OpenAI** (Usage and Limits): amount so far, hard limit and alert still set, no unexpected model or key.
- [ ] **Neon** (Project, Usage): compute hours of 100, storage of 1 GB, still on Free.
- [ ] **Resend** (Usage): emails of 3,000, any day near 100, bounces and complaints.
- [ ] **Domain**: renewal date and automatic renewal.
- [ ] Compare the total with last month. Look into any rise above $5 or 50%.
- [ ] Look for unexpected new accounts: open registration can cause email and AI use.
- [ ] Take a backup, copy it off the computer, and check the copy.
- [ ] Check for a new `pypdf` release that fixes CVE-2026-156183.

| Month | Fly | OpenAI | Neon hours | Resend emails | Total | Notes |
|---|---|---|---|---|---|---|
| 2027-01 | | | | | | |

**Still to do once:** set the Fly spend alert ($4) and the OpenAI hard limit ($5) and alert ($3). Neither is confirmed. If costs rise unexpectedly, lower the OpenAI hard limit first: AI features stop and the rest keeps working.

## Recommended limits

| | Demonstration | Pilot | Commercial |
|---|---|---|---|
| OpenAI project hard limit / alert | $5 / $3 | $25 / $15 | $100 / $60, then review |
| Fly spend alert | $4 | $4 | $15 |
| Resend | Free | Free | Pro, pay-as-you-go off |
| Neon spending limit | Free | Launch, $25 | Launch, $80 |

Set the application's own limits (`AI_DAILY_BUDGET_USD`, `AI_MONTHLY_BUDGET_USD`, after the Phase 5 release) so the month stays below OpenAI's hard limit: $0.50 and $4 for the demonstration, $2 and $20 for a pilot, then review. When an OpenAI hard limit is reached, AI features fail until it is raised or the month ends; the rest of the application is unaffected.
