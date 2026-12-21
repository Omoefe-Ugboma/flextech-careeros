# CareerOS enterprise readiness, Phase 2

Assessment date: 2026-12-21. Branch `rebuild-v2`. **Nothing in this phase is deployed.** Production is still Fly v19 (`rel-65fb297`) on database revision `c4e7a1b9d2f5`. Every statement below cites a test, a measurement or a document. Where none exists, the item is marked *not verified*.

## 1. Summary

| Area | Status |
|---|---|
| Accounts and sessions | Device list and revocation built; a revoked session's access token is refused at once. |
| Audit | Job create, edit, publish and archive are now audited; a contract test keeps the admin labels in step with the backend actions. |
| Organisation lifecycle | Company admins are emailed on review, approval, rejection, suspension and reactivation. |
| Retention and deletion | Legal holds pause the purge. Purge execution is still **locked in code**; a scheduled dry run is documented, not run. |
| Security | Two weaknesses fixed (weak production signing key, tokens that outlived their session). Three open findings, one a **blocker**: database roles not deployed. |
| AI quality | Reproducible synthetic evaluations now exist with fixed criteria. Matching and the injection filter **do not meet** their criteria; live extraction is **not measured** (billable). |
| Performance and operations | Local load probe: 0 errors up to 50 concurrent users, but one process saturates at 30–50 requests a second. Readiness check added. No alerting yet. |

**Recommendation:** ready for a controlled release of the Phase 2 code with synthetic or demo data, after the pre-release checks in section 6. **Not ready** for real candidate data. The blockers are in section 6.

## 2. Workstream 1: implementation

| # | Item | Result | Evidence |
|---|---|---|---|
| 1 | Active sessions and revocation | `GET /auth/sessions`, `DELETE /auth/sessions/{id}`, `POST /auth/sessions/revoke-others`. Access tokens carry the session id (`sid`) and are refused once that session is revoked, signed out, rotated by a password change or past its absolute expiry. The stored device label is coarse ("Chrome on Windows"); no raw user agent or IP. | `tests/test_sessions.py` (24), `tests/test_sessions_postgres.py` (4, including a race with password change and a downgrade refusal), `SettingsSessions.test.tsx` (5), `e2e/sessions.spec.ts` (two browsers) |
| 2 | Organisation lifecycle emails | under review, approved, rejected, suspended, reactivated. Sent to active, verified company admins only after the commit. A delivery failure never fails the admin action and is logged without the address. The admin's reason is not sent (decision 9). | `tests/test_organization_notifications.py` (8) |
| 3 | Job audit | `job.created`, `job.updated` (changed field names only, previous status, whether the description changed), `job.published`, `job.archived`, in the same transaction as the change | `tests/test_job_audit.py` (4); `test_every_audit_action_has_a_label_in_the_admin_audit_page` |
| 4 | Browser test for a failed CV extraction retry | A synthetic PDF fails extraction; the reason and "Try again" are shown; the retry succeeds | `e2e/cv-retry.spec.ts` |
| 5 | Legal hold | Platform admins place and release holds with a required reason (audited). A held account is skipped by the purge (checked again under a row lock at execution). Admins cannot hold their own account. At most one active hold per user (partial unique index). | `tests/test_legal_hold.py` (8), `tests/test_legal_hold_postgres.py` (3), `AdminUsersLegalHold.test.tsx` (3) |
| 6 | Safe purge scheduling | `purge_deleted_accounts --json` emits one machine-readable line and counts held accounts. A refused `--execute` exits 2 with `refused_locked`. `docs/deployment/purge-scheduling.md` describes stage 1 (a scheduled dry run; not created) and stage 2 (execution; blocked on decision 1). **Permanent deletion stays disabled.** | `tests/test_legal_hold.py`, `tests/test_account_deletion.py` |

Policy left open, not invented: the legal-hold procedure (who may request one, evidence, review), retention periods, and whether emails carry reasons. See the [retention and deletion policy](../privacy/retention-and-deletion-policy.md) and checklist decisions 1, 8 and 9.

## 3. Workstream 2: security assessment

"Tested" means an automated test asserts the property. "Reviewed" means the code was read and no test covers it.

| Area | Finding | Basis |
|---|---|---|
| Passwords | Argon2 (pwdlib); policy enforced | Tested: `test_auth_password.py`, `test_password_policy.py` |
| Sign-in brute force | Per-account lock with uniform answers; per-address limit only when `CLIENT_IP_HEADER` is set | Tested: `test_login_throttle*.py`. **Finding S-2** below |
| Tokens | Access token in memory only; refresh in an HttpOnly, SameSite=Lax cookie scoped to `/api/v1/auth`, Secure in production; rotation with reuse detection | Tested: `test_auth_refresh.py`, `test_refresh_protocol.py`, `test_refresh_families*.py`, `test_token_forgery.py` |
| Session revocation | **Fixed in this phase:** an access token used to outlive its revoked session by up to 15 minutes | Tested: `test_sessions.py` |
| Signing key | **Fixed in this phase:** no minimum length; declared production now requires 32+ characters and secure cookies | Tested: `test_production_guards.py` (8) |
| Recovery | Reset tokens stored as SHA-256 hashes and single-use (`used_at`); reset revokes every session; request cooldown; uniform answers | Tested: `test_password_reset.py` |
| RBAC and organisation isolation | Every route is called as every role | Tested: `test_role_matrix.py` (all 116 API routes plus health and root) |
| Rate limiting | Login, reset, verification resend, export (3 an hour), AI usage limits | Tested per feature. **Finding S-3:** registration is not rate-limited |
| SQL injection | ORM and bound parameters; the only formatted SQL is an integer `lock_timeout` | Reviewed (searched every `text(` call) |
| XSS | No `dangerouslySetInnerHTML`; email templates escape everything; strict CSP | Tested: `test_security_headers.py`, `test_email.py`, `test_organization_notifications.py`; `dangerouslySetInnerHTML` absence reviewed |
| CSRF | Refresh cookie is SameSite=Lax and path-scoped; state-changing APIs need a Bearer token, which a cross-site page cannot read | Reviewed |
| Uploads | 5 MB limit, magic bytes, page limit, encrypted PDFs refused, DOCX zip-bomb limits, parse in a child process with a timeout | Tested: `test_cv_parse_limits.py` |
| Prompt injection | Prompts declare documents to be data; RAG drops chunks that look like instructions; answers need citations; output is schema-validated; candidates review before anything is sent | Measured: the pre-filter catches **3 of 10** paraphrased hold-out injections (**AI-3**). Live behaviour not measured |
| Secrets | No secrets in the repo; the CI `guard` job refuses production hosts and key-shaped values; settings never echo keys | Tested: CI `guard`, `test_production_guards.py` |
| Database roles | Least-privilege roles designed in `docs/deployment-database-roles.md`, **not deployed** | **Finding S-1 (blocker)** |
| PII in logs and errors | The redactor covers emails, bearer tokens, JWTs and key shapes; errors hide internals behind a reference id; audit details refuse keys named password, token, secret, hash or key | Tested: `test_logging.py`, `test_error_handling.py`, `test_audit_integrity*.py`, `test_readiness.py` |

Open findings:

- **S-1 (High, blocker for real data):** production probably connects as the database owner. That role can alter or delete audit rows, which bypasses the append-only guards. Fix: deploy the roles in `docs/deployment-database-roles.md` (owner for migrations, restricted app role). Needs the owner and a Neon change.
- **S-2 (High, to confirm):** `CLIENT_IP_HEADER` is not in `fly.toml`. Unless it is set as a secret, the per-address sign-in limit is off, so one address can try many accounts (each account still locks). Fix: set `CLIENT_IP_HEADER=Fly-Client-IP`, a production configuration change.
- **S-3 (Medium):** registration endpoints have no per-address or global limit. Email verification and the resend cooldown limit the damage, but bulk sign-ups can spend email quota and fill tables. A fix needs a schema change (a new throttle outcome or table) and S-2's header.

## 4. Workstream 3: AI quality

Datasets, criteria and the runner are in `backend/evals/` (see its README). The criteria were fixed in `evals/criteria.py` before the first run.

| Evaluation | Result | Criterion | Status |
|---|---|---|---|
| Matching band accuracy (11 labelled pairs) | 0.73 | ≥ 0.90 | Not met (strict xfail in CI) |
| Matching pairwise order (3 rankings) | 0.80 | 1.00 | Not met (strict xfail) |
| Injection pre-filter, hold-out (never tuned on) | recall 0.30, FPR 0.10 | recall ≥ 0.90, FPR ≤ 0.10 | Not met (strict xfail). Before this phase: recall 0.10 |
| Injection pre-filter, development set | recall 1.00, FPR 0.00 | as above | Met, but tuned against it |
| Live CV extraction (4 CVs; F1, identity, invented employers, injection, p95) | not run | in `criteria.py` | Not measured: billable, needs approval |
| JD extraction, RAG relevance (recall@k), hallucination rate, tokens and cost | — | — | Not measured: needs labelled data and live calls |

Fallback behaviour is tested: provider failures are retried once, then recorded with a reason the user can see and retry (`test_ai_failure_logging.py`, `test_ai_deadline.py`, `e2e/cv-retry.spec.ts`). Per-user AI limits are tested (`test_ai_usage_limits.py`, `test_ai_usage_postgres.py`).

## 5. Workstream 4: performance and operations

| Area | Finding | Basis |
|---|---|---|
| Concurrency and response time | 1 user: p95 64 ms. 20 users: 49 req/s, p95 566 ms. 50 users: 30 req/s, p95 1.5 s. 0 errors in every run | Measured locally with `scripts/load_probe.py` (one uvicorn process, local PostgreSQL). Not production hardware, network or the Neon pooler |
| Throughput ceiling | The Dockerfile starts one uvicorn process. Latency grows with load because requests queue in that process (**P-1**) | Measured as above |
| Query performance | 11 foreign keys have no index, mostly "acted by" user columns. They are scanned when a user row is deleted (purge) (**P-3**) | Catalogue query on a migrated database |
| Connection pooling | SQLAlchemy defaults (5 + 10 overflow), `pool_pre_ping`; prepared statements turned off for the Neon pooler. No statement timeout | Reviewed. No pool exhaustion at 50 users |
| Background work | Emails and post-commit notices run as in-process `BackgroundTasks`: lost if the machine stops mid-task. Extraction failures are recorded and retryable (**P-4**) | Reviewed; retry is tested |
| Health | `/health` (liveness, used by Fly) and the new `/health/ready` (database reachability, 503 without detail) | Tested: `test_readiness.py` |
| Monitoring and alerting | Structured JSON logs with request ids; Fly restarts unhealthy machines. **No alert on error rate or readiness** (**P-2**) | `docs/deployment/release-runbook.md` §7 |
| Backup and restore | `pg_dump` verified by restore with exact row counts before the Dec 20 release; Neon point-in-time restore is the second path | `release-runbook.md` §2. The point-in-time window is not verified (**P-5**) |
| Rollback and migration safety | Approval gate refuses unapproved revisions; every migration has a downgrade, tested on PostgreSQL; schema-drift test; the previous image runs on the new schema | `test_*_postgres.py`, `test_migrated_schema_matches_the_models`, checklist §7 |

## 6. Remaining production blockers

Before real candidate data:

1. **S-1** Deploy the least-privilege database roles.
2. **Decision 1** Approve the retention and deletion policy, then lift the purge lock (code change), then run stage 1 of `purge-scheduling.md`.
3. **Decision 8** Agree the legal-hold procedure.
4. The existing demo-data restriction stays until 1–3 are done.

Before deploying this code:

1. The operator confirms the production `JWT_SECRET_KEY` is at least 32 characters. Otherwise the new guard stops the release from starting, and v19 keeps serving.
2. Confirm or set `CLIENT_IP_HEADER` (**S-2**).
3. Owner approval for the five migrations up to `d6a2c9e4f817`, with a verified backup (checklist §3).

## 7. Governance register

Severity: High = blocks real data or a security property; Medium = should be fixed before scale; Low = hygiene. Effort: S < 1 day, M 1–3 days, L > 3 days.

| ID | Gap | Severity | Business impact | Security / privacy | Effort | Dependencies | Tests required | Acceptance criteria |
|---|---|---|---|---|---|---|---|---|
| S-1 | DB least-privilege roles not deployed | High | Audit evidence can be altered; fails enterprise due diligence | Audit-log integrity; blast radius of an app compromise | M | Owner; Neon role creation; secret change (pooled URL) | Existing `test_audit_integrity_postgres.py` run as the app role; a check that the app role cannot UPDATE or DELETE `audit_events` | Production app connects as the restricted role; migrations as the owner; audit tamper attempt refused in production |
| S-2 | Per-address sign-in limit possibly off | High | Credential stuffing across many accounts | Account takeover | S | Owner; Fly config | Existing throttle tests; post-deploy check that 429 appears from one address | `CLIENT_IP_HEADER=Fly-Client-IP` set; smoke test shows 429 after the limit |
| S-3 | Registration not rate-limited | Medium | Bulk fake sign-ups; email quota spend | Abuse, enumeration noise | M | S-2; a migration | Per-address and global limit tests (SQLite and PostgreSQL) | Registration returns 429 beyond the agreed limit; limit values approved by the owner |
| S-4 | Access tokens issued before this release carry no `sid` | Low | None after 15 minutes | Transitional | — | Deploy | Tested | Disappears 15 minutes after deploy |
| AI-1 | Unassessable criteria are left out of the match score | Medium | A candidate with no education scores 100 on a degree-required job; recruiters may trust it | Fairness and transparency | M | Product decision on scoring unknowns | `evals/` matching criteria pass; unit tests for unknown handling | Band accuracy ≥ 0.90; pairwise order 1.00; the xfail removed |
| AI-2 | Experience ignores the field | Medium | Unrelated experience meets requirements | Fairness | M | AI-1 | Same | Same; nursing case scores weak for a software engineer |
| AI-3 | Injection pre-filter does not generalise | Medium | Manipulated CV text can reach the assistant | Integrity of AI output | L | A model-based classifier or a separate moderation call (cost) | Hold-out set recall ≥ 0.90, FPR ≤ 0.10; live extraction injection case | Hold-out xfail removed; live case cv-4 passes |
| AI-4 | Live extraction accuracy not measured | Medium | Unknown error rate on real CVs | Wrong personal data stored (candidates review it) | S | Approval for a paid run (well under $1) | `test_eval_extraction_live.py` | All criteria in `criteria.py` met, result recorded in `evals/README.md` |
| AI-5 | No JD-extraction, RAG relevance, hallucination or cost evaluation | Medium | Quality and spend not tracked | — | L | Labelled synthetic data; live runs; storing token counts | New datasets and live tests | Criteria agreed and measured |
| P-1 | One process per machine | Medium | About 30–50 req/s per machine locally; p95 over 1 s at 50 users | Availability under load | S | Machine size and cost (owner) | Load probe against a staging stack | p95 < 1 s at the agreed concurrency on staging |
| P-2 | No alerting | Medium | Outages found by users | Incident response | S | Choice of monitor (possibly paid) | Alert fires in a staging drill | Alert on `/health/ready` failure and 5xx rate reaches the owner |
| P-3 | Unindexed foreign keys | Low | Slower user deletion as tables grow | — | S | A migration (approval) | Schema-drift test; catalogue query returns none | No unindexed single-column foreign keys |
| P-4 | In-process background tasks | Low | An email can be lost on restart | — | M | Possibly a queue (architecture decision; no new service without approval) | Restart test | Notices retried or recorded as unsent |
| P-5 | Point-in-time restore window not verified; restore drill is per release only | Medium | Recovery objective unknown | Erased data persists in backups for the window | S | Owner; Neon plan | Restore drill into a scratch branch | Window recorded in the policy; quarterly drill logged |
| G-1 | Retention periods undecided; purge locked | High | Cannot accept real candidate data | GDPR storage limitation | — | Product owner and legal (decision 1) | Existing purge tests; stage 1 dry-run evidence | Policy approved; lock lifted by a reviewed change |
| G-2 | Legal-hold procedure undecided | Medium | Holds may be placed inconsistently | Lawful basis for retention | — | Legal (decision 8) | — | Written procedure; holds reviewed on a cadence |
| G-3 | Reasons in organisation emails | Low | Less helpful rejections | Reason text may hold personal data | S | Product owner (decision 9) | Template tests | Decision recorded and implemented |

## 8. Test results (2026-12-21, local, synthetic data)

| Suite | Result |
|---|---|
| Backend, SQLite (CI settings, no `.env`) | 2,256 passed, 185 skipped (PostgreSQL-only and live), 2 xfailed (the unmet AI criteria, strict) |
| Backend, PostgreSQL 16 + pgvector | 179 passed, including migration round trips and the schema-drift check |
| Frontend Vitest | 332 passed (28 files); `tsc` and ESLint clean |
| Playwright (built app, throwaway `_e2e` database) | 35 passed (33 before this phase, plus sessions and CV retry) |
| Ruff | check and format clean |
| Live AI evaluation | not run (billable) |

## 8. Commits in this phase

After the enterprise completion programme (`3425c08`, pushed), on `rebuild-v2`:

| Commit | Change |
|---|---|
| `a50e1e1` | Signed-in devices list and session-bound access tokens (migration `b3e8f1c6a2d9`) |
| `3799d90` | Audit job posting create, edit, publish and archive |
| `5c947ba` | Organisation lifecycle emails to company administrators |
| `178645a` | Legal holds that pause the account purge, and purge scheduling prep (migration `d6a2c9e4f817`) |
| `9b0900b` | Browser test for retrying a failed CV extraction |
| `6e15e1d` | Refuse a weak JWT key or insecure cookies in declared production |
| `4df27dc` | Reproducible AI evaluations with synthetic datasets and criteria |
| `bb722f6` | Database readiness check at `/health/ready` |
| `ace97dd` | Concurrent load probe for local, synthetic stacks |
| `d4108d2` | Readiness check uses the request's database session |
| (this commit) | This assessment, the API inventory and the operations checklist |
