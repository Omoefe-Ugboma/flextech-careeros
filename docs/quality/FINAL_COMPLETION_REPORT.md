# Final completion report

2026-12-22, branch `rebuild-v2`. Synthetic data only. Nothing was deployed, no production database, secret or setting was touched, and no paid AI call was made. Production is still v19 (`rel-65fb297`, database `c4e7a1b9d2f5`).

## Outcome

- **Demonstration release:** ready for the owner's decision, after four pre-release steps ([assessment](ENTERPRISE_READINESS_ASSESSMENT.md)).
- **Real candidate data:** not ready. The code refuses it.

## Features

| | Count |
|---|---|
| Reviewed | 69 |
| COMPLETE (working in production or CI) | 39 |
| COMPLETE LOCALLY | 24 |
| PENDING EXTERNAL VERIFICATION | 5: emailed verification, reset and invitation links, email delivery, alerts |
| PENDING OWNER APPROVAL | 1: permanent account deletion |
| BLOCKED | 0 |

Per feature: [feature inventory](CAREEROS_FEATURE_INVENTORY.md). Not built, by choice: billing, multi-factor sign-in, organisation closure, external job boards.

## What this work changed

| Commit | Change |
|---|---|
| `a70b8a5` | Prompt-injection hold-out v3, written before the detector changed |
| `651e053` | AI defaults match the approved configuration |
| `1d71fb7` | Durable organisation notices; operational alerts; password-reset and verification requests no longer reveal accounts by timing |
| `b7a921b` | Index on every foreign key |
| `361c299` | Users can see their AI usage and limits |
| `1706d35` | Wider prompt-injection review signals |
| `d5e7d83` | Operator script tests; dependency audit in CI |
| `97d2f0a` | Architecture, security, operations and governance documents |

**Two faults found and corrected in the documents:** the rollback instructions would have failed after a migration, because the old image refuses a newer database; and a legal hold does not stop a candidate deleting a single CV (G-4, a legal decision).

## Security findings

Eleven recorded: seven resolved in code (S-3, S-4, S-5, S-7, S-8, S-9, R-1), S-1 waiting for the owner, S-2 waiting for an outside check, and S-6 (low) and AI-3 open. No known vulnerable dependencies. Detail: [security assessment](../security/security-assessment.md). No independent penetration test has been done.

## AI evaluation

Matching, grounded answers and fabricated-quote checks meet their criteria offline. Review signals now find 25 of 30 hold-out injections, up from 1 of 30, with 1 false alarm in 30. That is **below the 0.90 criterion**. Live accuracy, real-model injection behaviour, cost and fairness are not measured. Detail: [AI evaluation report](AI_EVALUATION_REPORT.md).

## Test results (local)

| Suite | Result |
|---|---|
| Backend, SQLite (2,718 collected) | 2,457 passed, 258 skipped, 3 expected failures, 0 failed |
| Backend, PostgreSQL + pgvector (251) | 251 passed |
| Frontend, Vitest | 351 passed |
| Playwright: journeys, roles, desktop, tablet and two phone sizes | 35 passed |
| TypeScript, ESLint, Ruff | Clean |
| Role matrix | 121 routes, every role |
| Migrations, empty database | Up, down to production's revision, and up again: clean; one head |
| Migrations, about 221,000 synthetic rows | 8–11 s each way; row counts unchanged |
| Data modes over HTTP | Demo accepts only the synthetic-data confirmation. Live refused at start-up in production and development |
| Backup and restore script | Tested on local copies, not on Neon |
| Load, one local process | 10 users: 95 requests/s, p95 154 ms. 30 users: 79 requests/s, p95 456 ms. No errors |
| Live AI | **Not run** (paid) |

- Skipped: the 251 PostgreSQL tests, run separately, and 7 paid live-AI tests.
- Expected failures: two unmet prompt-injection criteria, and the old matching model kept for comparison.
- Suites ran in parallel parts; the parts add up to the number collected.

## Migrations

Nine pending, all additive. Head `b9e4a6d2f0c5`. PENDING OWNER APPROVAL.

## GitHub Actions

The result for this push is added in the following commit.

## Decisions for the owner

1. Release the demonstration: approve the migrations after a verified backup.
2. Retention policy and grace period, then enabling permanent deletion.
3. Legal-hold procedure, including CV deletion during a hold.
4. Apply the restricted database role.
5. Registration limits (10 an hour per address, 300 in total).
6. A paid live AI evaluation, and model prices.
7. Alert channel, outside monitor, and whether to keep one machine running.
8. Recovery targets and a quarterly restore drill.
9. Machine size or worker count; database statement timeout.
10. Whether organisation emails include the reviewer's reason.
11. Real-data release, last, after every condition is met.

## Outside dependencies

Neon (role, restore window, drill), Fly (client address header, rollback rehearsal, snapshot retention), Resend (verified sender, readable test mailbox), OpenAI (paid run, spending limit), a chat webhook and an uptime monitor, and legal advice.

## Final checklist

| Item | Status |
|---|---|
| 1 Feature inventory | COMPLETE |
| 2 API inventory | COMPLETE |
| 3 Architecture | COMPLETE |
| 4 Security assessment | COMPLETE |
| 5 AI evaluation report | COMPLETE |
| 6 Privacy and retention policy | PENDING OWNER APPROVAL |
| 7 Legal-hold procedure | PENDING OWNER APPROVAL |
| 8 Database security guide | COMPLETE; applying it is PENDING OWNER APPROVAL |
| 9 Backup and recovery runbook | COMPLETE; drill PENDING EXTERNAL VERIFICATION |
| 10 Deployment and rollback runbook | COMPLETE; rollback rehearsal PENDING EXTERNAL VERIFICATION |
| 11 Monitoring and incident runbook | COMPLETE; contacts PENDING OWNER APPROVAL |
| 12 Readiness assessment | COMPLETE |
| 13 This report | COMPLETE |
| Application functionality | COMPLETE LOCALLY |
| Security fixes in code | COMPLETE LOCALLY |
| Prompt-injection detection | Criterion not met; live test PENDING OWNER APPROVAL |
| Durable notices and email retries | COMPLETE LOCALLY |
| Alerting | PENDING EXTERNAL VERIFICATION |
| Demonstration controls and banner | COMPLETE LOCALLY |
| Test programme | COMPLETE LOCALLY, except paid live AI |
| Push and CI | In progress |
| Production deployment | PENDING OWNER APPROVAL |
| Real candidate data | BLOCKED until every release condition is met |
