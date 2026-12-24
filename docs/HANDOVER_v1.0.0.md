# CareerOS v1.0: project handover

Written 2026-12-24, when development closed. **v1.0 is live with synthetic data only. Its final acceptance is not complete**: see [outstanding tasks](#outstanding-operational-tasks). Details stay in the linked documents, so that each fact has one home.

## Production now

Checked on 2026-12-24 at 20:17 UTC, without changing anything.

| Item | State |
|---|---|
| Version | v1.0, commit `a1ad5e0`, image `rel-a1ad5e0` |
| Health | Live and healthy: site, database and Fly's own check |
| Database | `c6e2f8a4d1b9`, 36 tables |
| Restricted database role | Active: `careeros_app`, "restricted as designed" |
| Visitor-address protection | Active: checked from outside on Fly |
| Data | Synthetic only. Real data is refused by the code |
| Slack webhook | Connected. No message sent yet |

## Outstanding operational tasks

**None of these is complete.**

| Task | State | Who |
|---|---|---|
| Slack test notification | Not approved, not confirmed | Owner approves, then looks at the phone |
| UptimeRobot monitor | Pending. Must be a **Keyword** monitor, every 4 hours: [settings](deployment/release-package-v1.0.md#5-monitoring-prepared-but-not-connected) | Owner |
| Git tag `v1.0.0` on `a1ad5e0` | Pending final acceptance | Owner approves |
| Seven stable days | Not started; start to be agreed: [what to record](deployment/release-day-checklist-v1.0.md) | Owner |
| Other members and service accounts of the OpenAI account | Not identified; nothing changed | Owner |
| Four older unencrypted backups | Kept; no approval to delete | Owner |

## Architecture

One FastAPI process serves the API and the built React application from one address. PostgreSQL holds the data, vectors, work ownership and unsent emails. CV files are on one disk volume. OpenAI and Resend are called from the server only.

[Architecture map](learning/maps/architecture-map.md) · [System architecture](architecture/system-architecture.md) · [Database and API map](learning/maps/database-and-api-map.md) · [Why it was built this way](learning/patterns-and-decisions.md)

## Production and infrastructure

| Part | Where |
|---|---|
| Application | Fly.io, London, one machine with 512 MB. Stops when idle |
| Database | Neon, PostgreSQL 18, Free plan |
| Email, AI, alerts | Resend, OpenAI, Slack |
| Address | `fextechcareeros.com` |

[Every setting](operations/production-configuration.md) · [Costs](operations/operating-costs.md) · [Release runbook](deployment/release-runbook.md)

## Security

- Short access tokens held in memory; refresh tokens in an HttpOnly cookie, replaced at each use, with theft detection.
- Every request checks the session, the role and the ownership of the record. A test calls every route as every role.
- The application's database role cannot change audit history or create tables.
- Limits per visitor, per account and per day. AI spending stops at $0.50 a day and $4.00 a month.
- Uploaded files are read in a separate process with time and memory limits.

[Assessment](security/security-assessment.md) · [Database security](security/database-security.md) · [Visitor limits](operations/visitor-address-and-rate-limits.md). There has been **no independent penetration test**.

## Testing

On the released version: backend 3,059 tests collected with none failing, PostgreSQL 284 passed, frontend 353, browser 35. CI has seven jobs. [Results and one unexplained old failure](deployment/release-package-v1.0.md#7-test-results).

## Known limitations

- One machine: a failure or a release interrupts everyone.
- One CV is read at a time. With many uploads at once, some must be tried again.
- CV files have no copy outside Fly.
- The accuracy of the live AI model and the fairness of matching are not measured.
- CVE-2026-156183 is mitigated, not fixed.
- Memory under load and a successful CV upload were not tested on Fly with v1.0.
- Real candidate data needs legal and owner decisions first: [conditions](deployment/real-data-release.md).

[All risks](operations/risk-register.md)

## Recovery

| Situation | Do this |
|---|---|
| v1.0 misbehaves | Return to v21 with [these commands](deployment/release-package-v1.0.md#4-rollback). **Never run on Fly.** Never use `fly deploy` for it |
| Data is damaged | [Complete recovery](operations/backup-and-disaster-recovery.md), rehearsed locally, not on Neon and Fly |
| Something else is wrong | [Incident guide](operations/monitoring-and-incident-response.md) |

The backup `prod-20261224T130440Z` is encrypted, verified, and has a verified second copy. It was made **before** the v1.0 database change: make a new one in the first week. Only the owner has the passphrase; if it is lost, the backups cannot be read.

## Rules from now on

The product is [frozen](V1_COMPLETION_MILESTONE.md#8-the-freeze): only security fixes, broken v1.0 behaviour, forced provider changes and documentation. No deployment, migration, secret, infrastructure change or production message without the owner's approval. Learning happens in a separate copy: [the programme](learning/programme.md).
