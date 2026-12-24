# CareerOS v1.0: engineering completion milestone

**Status: APPROVED by the owner on 2026-12-23 as the final engineering boundary,** with the values in section 5. This page is the only definition of "done". **The final audit is finished: [result and evidence](V1_FINAL_AUDIT.md).** Earlier roadmaps and gap lists are history.

Also approved for the release: AI limits of $0.50 a day and $4.00 a month, with $0.00 as the emergency stop. They stay inactive in production until the release itself is approved.

## 1. What "completed" means

CareerOS v1.0 is complete when the **existing** application runs in production as a stable, monitored and recoverable service **for synthetic data**, every acceptance test below has recorded evidence, and its owner can maintain it from the documentation.

No new user feature is needed. These are finished and tested today:

| Area | Included in v1.0 |
|---|---|
| Accounts | Registration, email verification, sign-in, sessions and devices, password reset, data export, deletion requests |
| Candidates | Profile, CV upload and review, job search, explained matching, skill gap, applications with approval, tracking, interview preparation, questions about their own documents, consent and sharing |
| Organisations | Registration and review, invitations, team, profile, job posting, access to consenting candidates |
| Platform administration | Organisation and user control, audit log, legal holds |

**Three separate questions.** Only the first is this milestone.

| Gate | Question | Decided by |
|---|---|---|
| **1. v1.0** | Is the engineering finished? | The evidence on this page |
| 2. Real candidates | May real people use it? | The owner, with legal advice: [release conditions](deployment/real-data-release.md) |
| 3. Commercial use | Should it become a business? | A separate decision |

Gates 2 and 3 stay closed at v1.0. That does not make v1.0 incomplete: real data is refused by the code until gate 2 is approved.

## 2. Mandatory requirements

"Built" means tested locally but not in production.

### Security

| ID | Requirement | State |
|---|---|---|
| SR-1 | Every route checks identity, role and ownership on the server | Met |
| SR-2 | Sessions can be ended at once; a stolen refresh token ends its session | Met |
| SR-3 | The running application cannot change or erase audit history | **Built** (workstream 1) |
| SR-4 | Public endpoints are limited by visitor address and in total | **Built** (workstream 2) |
| SR-5 | Uploaded files are read in isolation, with time, size and memory limits | Met |
| SR-6 | Real candidate data is refused | Met |
| SR-7 | No known Critical or High vulnerability without a fix or a tested mitigation | Met. CVE-2026-156183 is **mitigated, not fixed** |

### Reliability

| ID | Requirement | State |
|---|---|---|
| RR-1 | Interrupted work is recovered or clearly marked, never lost or billed without limit | Met |
| RR-2 | AI spending has a limit for the whole application | **Built** (workstream 3) |
| RR-3 | The application stays within its memory at its busiest supported moment | **Built** ([workstream 4](phase-5/04-memory-timeouts-and-performance.md)). With one CV at a time, crafted CVs at the busiest moment left at least 86 MB in 3 of 3 [local runs](deployment/release-package-v1.0.md#6-evidence-for-one-cv-at-a-time); to be read once on Fly |
| RR-4 | A slow database query is stopped | **Built** (workstream 4): 15 seconds. Off in v21 |

### Operations

| ID | Requirement | State |
|---|---|---|
| OR-1 | A failure in production reaches the owner without anyone looking | **Built** ([workstream 5](phase-5/05-monitoring-and-alerts.md)), **not connected**: no alert channel and no outside monitor |
| OR-2 | The database and CV files have been restored together, and the time recorded | **Met in isolation** ([workstream 6](phase-5/06-recovery-rehearsal.md)); not on Neon or Fly |
| OR-3 | A verified backup exists away from the owner's computer | **Open** (owner) |
| OR-4 | Releases need approval and have a tested way back | Met |
| OR-5 | Provider spending limits are set | **Met** 2026-12-24, [seen at both providers](deployment/release-day-checklist-v1.0.md#1-prerequisites) |

## 3. What blocks completion

This list is closed. Nothing is added to it except by the audit rule in section 5.

| # | Blocker | Closes | Work left |
|---|---|---|---|
| 1 | ~~Memory at the busiest moment is not measured~~ | RR-3, RR-4 | Workstream 4 is complete locally; the final audit repeats the measurement on the release image |
| 2 | Nobody is told when production fails | OR-1 | Workstream 5 is complete locally: alerts reach a test receiver. The owner still has to choose and approve a real channel and an outside monitor |
| 3 | ~~A full recovery has not been rehearsed~~ | OR-2 | Workstream 6 is complete: 3 of 3 rehearsals passed |
| 4 | ~~The finished work has not been audited as a whole~~ | All | Done 2026-12-24: [engineering complete](V1_FINAL_AUDIT.md). A-12 needs the release |
| 5 | Workstreams 1 to 7 are not in production | SR-3, SR-4, RR-2, RR-4 | **One** release, with approval |
| 6 | Three account tasks | OR-3, OR-5 | Owner: copy the encrypted backup elsewhere. Done: OpenAI's $5 hard limit and Fly's $4 alert |

Each workstream ends when its requirement is met. Finding that something *could* be better does not extend it.

## 4. What does not block completion

| Item | Where it goes |
|---|---|
| Retention periods, legal-hold procedure, privacy notice (G-1, G-2, G-4, N-1) | Gate 2 |
| Paid AI accuracy and injection evaluation, fairness review (AI-3, AI-4, AI-5) | Gate 2 |
| Restore drill inside Neon; scheduled backups (P-5, B-2) | Gate 2. The isolated rehearsal in v1.0 comes first |
| Penetration test, administrator multi-factor sign-in, malware scanning (SEC-1 to SEC-3) | Gate 2, recommended |
| A second machine, object storage for CVs, a job queue (P-1, P-7) | Optional |
| Faster answer when registering an existing address (S-6) | Accepted |
| The upstream `pypdf` fix (D-2) | Maintenance: adopt it when an official fixed release exists |
| Deleting the four older backups (B-3); Docker image-store switch | Owner housekeeping |
| Pricing, billing, support desk, status page | Gate 3 |
| New features of any kind | Separate requests |

## 5. Final acceptance tests

Run once against the exact release candidate image, with synthetic data. The values marked * were set by the owner on 2026-12-23.

| ID | Test | Pass |
|---|---|---|
| A-1 | All suites: backend, PostgreSQL, frontend, browser, and CI | 0 failures; no test skipped or weakened to pass |
| A-2 | Every API route called as every role | Every answer as listed |
| A-3 | Upgrade from the v21 database, then run v21 on the result | Data unchanged; both versions pass the smoke check |
| A-4 | Restricted database role | Application works; changing or erasing audit rows is refused |
| A-5 | Visitor limits and AI limit under simultaneous requests and restarts | Never exceeded |
| A-6 | Busiest moment: 2 CVs being read, at least 10 sign-ins at once*, in 472 MB with no swap, three runs | Never killed; at least 64 MB free* |
| A-7 | 30 users at once for 5 minutes*, mixing sign-in, registration, CV uploads and AI requests | No server errors |
| A-8 | Process killed during a CV extraction, an application draft and an email | Each recovered or marked as designed |
| A-9 | Database and CV files restored together | Checks pass; time and data loss recorded |
| A-10 | Simulated failure | An alert reaches the owner |
| A-11 | Dependency audit and one full security review | No open Critical or High without a tested mitigation |
| A-12 | After release: smoke check, visitor-address check on Fly, role check, one test alert | All pass |

**The audit rule.** The final audit happens **once**. A finding blocks v1.0 only if it could expose, lose or corrupt data; bypass sign-in, permissions or consent; allow unlimited cost; or fails a test above. Those are fixed and retested in one round. Everything else goes into the [risk register](operations/risk-register.md) with a level, and does not reopen the milestone.

## 6. Release criteria

1. Every requirement in section 2 is met, or waived in writing by the owner with a reason.
2. A-1 to A-11 have evidence for the exact commit and image to be released.
3. A new encrypted backup is made and verified before the migration.
4. The owner approves the release: purpose, cost, risk and way back.
5. A-12 passes, then the version in `backend/app/main.py` reads `1.0.0` and the commit is tagged `v1.0.0`. The version change is part of the release candidate, made in `d6abe60`.
6. Production runs for 7 consecutive days* with no unexplained server errors or restarts. This is observed after the release and **is not claimed until the seven days have passed**. Learning can start before that.

**The way back** is v21 on the same machine with `fly machine update`. This also removes the old dependency on the vulnerable v20 as fallback (D-5).

## 7. Documentation required

| Need | Document | State |
|---|---|---|
| Start here | [README](../README.md) | Written |
| Structure of the code | [Codebase guide](learning/codebase-guide.md) | Written |
| Architecture | [System architecture](architecture/system-architecture.md) | Current |
| Why it is built this way | [Patterns and decisions](learning/patterns-and-decisions.md) | Written |
| Learning path and practice | [Curriculum](learning/README.md), [interview training](learning/interview-training.md) | Written |
| API | [Inventory](quality/CAREEROS_API_INVENTORY.md) | Current |
| Security and database | [Assessment](security/security-assessment.md), [database security](security/database-security.md) | Current |
| Running it | [Production configuration](operations/production-configuration.md), [monitoring and incidents](operations/monitoring-and-incident-response.md), [AI spending](operations/ai-spending.md), [visitor limits](operations/visitor-address-and-rate-limits.md) | Update with the release |
| Recovering it | [Backup and recovery](operations/backup-and-disaster-recovery.md) | Current |
| Releasing it | [Release runbook](deployment/release-runbook.md) | Update with the release |
| Known risks | [Risk register](operations/risk-register.md) | Current |

At the release, each is checked against the released code, and a v1.0 acceptance record is added.

## 8. The freeze

From the tag onwards, the core product does not change except for:

- a security fix or a fixed dependency;
- a fault that breaks something already in v1.0;
- a provider change that would stop it working, such as a retired AI model;
- corrections to documentation.

Each is the smallest change that solves the problem, with a test. Anything else is a **feature request**: written down, evaluated on its own, and built only if the owner starts it. No further phase is proposed by default.

Learning experiments belong in a separate copy, never on the release branch: see the [curriculum](learning/README.md).
