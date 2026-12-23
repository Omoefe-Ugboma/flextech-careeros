# Recommended roadmap after v21

**Scope is now set by the approved [v1.0 completion milestone](../V1_COMPLETION_MILESTONE.md).** Phases 6 to 8 below are optional, separate decisions, and are not planned work.

**Phase 5 was approved on 2026-12-23 for local work only; workstreams 1 (database role), 2 (rate limits), 3 (AI spending), 4 (memory and performance), 5 (monitoring and alerts), 6 (recovery rehearsal) and 7 ([final audit](../V1_FINAL_AUDIT.md)) are complete locally and not released. Later phases are PROPOSED.** Order: security, reliability, privacy, business value. Each phase ends with evidence and an owner decision.

## Phase 5: Production hardening (recommended next)

Makes the existing service safe to operate. No new user features.

| Order | Work | Closes | Kind | Owner needed for |
|---|---|---|---|---|
| 1 | Copy the encrypted backup off the computer; set the OpenAI hard limit and Fly alert | B-1, C-2, part of C-1 | Account settings | All of it |
| 2 | Move the application to the restricted database role | S-1 | Production change; script tested | Creating the role; approval |
| 3 | Check how Fly reports visitor addresses, then turn on per-address limits and lower the registration limit | S-2, C-3 | Production setting | Approval |
| 4 | Outside uptime monitor and alert channel, tested on a separate app | P-2 | Accounts and one secret | Choosing the services |
| 5 | More room for memory: one CV reader (free, slower at busy times) or a 1 GB machine | D-4 | Production setting | Choosing cost or speed |
| 6 | Restore drills on Neon and for the CV volume; a weekly backup routine | P-5, B-2 | Rehearsal, no production change | Agreeing recovery targets |
| 7 | Daily AI limit across all users, a database statement timeout (already built, switched off), and a memory warning | C-1, P-8 | Small code change | Release approval |
| 8 | Adopt the fixed `pypdf` when it is released, and make that release the new fallback | D-2, D-5 | Small code change | Release approval |

**Finished when:** S-1, S-2, P-2 and P-5 have recorded evidence, a test alert has reached the owner, and a backup exists in two places.

## Phase 6: Privacy and trust

Mostly decisions. Legal advice can start during Phase 5.

1. Approve the retention periods, legal-hold procedure and privacy notice (G-1, G-2, G-4, N-1).
2. Run one small paid AI evaluation against the fixed criteria (AI-3, AI-4), and design the fairness review (AI-5).
3. Multi-factor sign-in for administrators (SEC-2), and a decision on malware scanning (SEC-3).
4. Independent penetration test, then fix what it finds (SEC-1).

**Finished when:** every release condition is signed off. Only then can the owner approve real data, as a separate decision.

## Phase 7: Controlled pilot

1. One friendly organisation, a small number of consenting candidates, a fixed end date.
2. Measure completion, corrections to AI results, support requests and cost per user.
3. Load test at the expected size; move Neon to a paid plan with a spending limit.

**Finished when:** the measures show whether people get value, and the owner decides to continue, change or stop.

## Phase 8: Commercial launch

Pricing and billing, customer terms, organisation closure, support and status page, and a second machine if the recovery targets need it. The pilot should decide which features come next.

## Not recommended now

New AI features, job-board connections, microservices or Kubernetes. None closes a risk above, and the pilot may show that something else matters more.
