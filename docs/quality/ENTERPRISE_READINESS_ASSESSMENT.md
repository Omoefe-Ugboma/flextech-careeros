# Enterprise readiness assessment

2026-12-22, branch `rebuild-v2`. Replaces the [Phase 2](ENTERPRISE_READINESS_PHASE2.md) and [Phase 3](ENTERPRISE_READINESS_PHASE3.md) assessments, which stay as the record of that work.

## Verdict

| Question | Answer |
|---|---|
| Can this version replace v19 as a **demonstration with synthetic data**? | **Ready for the owner's release decision**, after the pre-release steps below |
| Can it process **real candidate data**? | **No.** The code refuses it, and the conditions below are not met |

## Readiness by area

| Area | Status | Evidence or gap |
|---|---|---|
| Features | COMPLETE LOCALLY | 69 reviewed: [feature inventory](CAREEROS_FEATURE_INVENTORY.md) |
| Access control and isolation | COMPLETE LOCALLY | [Security assessment](../security/security-assessment.md) |
| Restricted database role | PENDING OWNER APPROVAL | [Database security](../security/database-security.md) |
| Per-address limits | PENDING EXTERNAL VERIFICATION | Fly header behaviour |
| AI quality, offline | COMPLETE LOCALLY, except prompt-injection detection (criterion not met) | [AI evaluation report](AI_EVALUATION_REPORT.md) |
| AI quality, live | PENDING OWNER APPROVAL | Paid run |
| Retention, deletion | PENDING OWNER APPROVAL | [Policy](../privacy/retention-and-deletion-policy.md) |
| Legal hold | PENDING OWNER APPROVAL | [Procedure](../privacy/legal-hold-procedure.md) |
| Background work and email retries | COMPLETE LOCALLY | [Architecture](../architecture/system-architecture.md) |
| Alerts | PENDING EXTERNAL VERIFICATION | [Monitoring](../operations/monitoring-and-incident-response.md) |
| Backup and restore | PENDING EXTERNAL VERIFICATION | [Recovery runbook](../operations/backup-and-disaster-recovery.md) |
| Migrations | COMPLETE LOCALLY | Nine pending; rehearsed empty and with about 221,000 rows |
| Rollback after migrating | PENDING EXTERNAL VERIFICATION | [Runbook](../deployment/release-runbook.md), section 9 |

## Before releasing the demonstration

1. Confirm the production `JWT_SECRET_KEY` has at least 32 characters, by length only. Otherwise the app will not start.
2. Rehearse the rollback command on a staging app. `fly deploy` with the old image is refused once the database is migrated.
3. Take and verify a backup, then approve `b9e4a6d2f0c5`.
4. Approve the registration limits, or change them.

## Before real candidate data

| Condition | Who |
|---|---|
| S-1 Restricted database role in use | Owner |
| S-2 Client address header verified and set | Owner |
| G-1 Retention policy approved; purge enabled by a reviewed change | Owner and legal |
| G-2 Legal-hold procedure approved, including G-4 | Owner and legal |
| N-1 Privacy notice published | Owner and legal |
| AI-4, AI-3 Paid live evaluation run and accepted | Owner |
| P-2 Alerts and outside monitor working | Owner |
| P-5 Restore drill passed; window recorded | Owner |
| Final reviewed commit setting `REAL_DATA_RELEASE_APPROVED` | Owner |

Also recommended, though the code does not enforce them: an independent penetration test, multi-factor sign-in for platform administrators, a fairness review of matching, and a data protection impact assessment. Legal advisers decide which are required.

## Open risks

| ID | Risk | Severity | Next step |
|---|---|---|---|
| S-1 | App may use the owner database role | High | Apply the role script |
| S-2 | Per-address limits off | High | Verify, then set the header |
| AI-3 | Prompt injection can influence extracted values | Medium | Live test; human review stays |
| AI-4 | Live extraction accuracy unknown | Medium | Paid run |
| G-4 | A candidate can delete a CV during a legal hold | Medium | Legal decision |
| P-1 | One process per machine | Medium | Larger machine or more workers |
| P-2 | No outside monitor | Medium | Choose one |
| P-5 | Restore not rehearsed on Neon | Medium | Drill |
| P-6 | Machine stops when idle, so retries and alerts wait | Low | Keep one running (cost) |
| P-7 | Database and CV files are backed up separately | Low | Accept, or move files to object storage |
| S-6 | Repeat registration answers faster | Low | Accepted for now |

Closed by this work: P-3 (unindexed foreign keys), P-4 (lost notices), S-5 (account timing), G8/T7 (untested operator scripts), T-1 and O-3 (old AI defaults).
