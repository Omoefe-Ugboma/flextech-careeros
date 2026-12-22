# Enterprise readiness, Phase 3: security, AI reliability and production readiness

Date 2026-12-22. Branch `rebuild-v2`, from `14ef412` (Phase 2, pushed, CI green) to the commit that adds this report (section 2). **Local work only.** Nothing was deployed. No production database, secret or configuration was touched, no paid AI call was made, no real candidate data was used, and permanent deletion stays locked. Production is still v19 (`rel-65fb297`, database `c4e7a1b9d2f5`). The plan and the assessment it started from are in [PHASE3_PLAN.md](PHASE3_PLAN.md).

## 1. Summary

| Priority | Outcome |
|---|---|
| P1 Matching | Explainable model v2: missing evidence is never a match, experience counts only relevant roles, and a candidate cannot be "strong" while a mandatory criterion is missing. Hold-out band accuracy 0.769 → 1.00, with 3 inflated matches → 0 |
| P2 AI security | Six layers: input sanitising, document isolation, instruction/data separation, no tools, output grounding checks, human review with review signals. **The problem is not solved**: review signals catch 25% of hold-out injections, the RAG pre-filter 8%, and no real model was tested against them |
| P3 Security | Consent history append-only in the database; least-privilege role script proven on PostgreSQL; registration limited; client address validated; tenant isolation swept over every GET route (no leak found) |
| P4 Evaluation | Offline, reproducible evaluations for matching, injection, RAG retrieval, unsupported answers, fabricated evidence, extraction grounding and usage. Live CV and JD extraction are written but **not run** (paid) |
| P5 Reliability | Email retries under an idempotency key; configurable pool and statement timeout; restore verification script; load measured. No new infrastructure: the evidence does not call for it |
| Release controls | Real-data processing is refused by the backend until a reviewed code change and the owner's notice settings exist. The demo banner cannot be removed by a frontend setting alone |

## 2. Changes and commits

All are local feature-level commits on `rebuild-v2`, not pushed.

| Commit | Change |
|---|---|
| `bc6f237` | Explainable candidate-job scoring (v2), the matching hold-out set and the Phase 3 plan |
| `d5647ef` | Match outcomes, reasons, fit band and mandatory gaps in the UI; older saved matches still render |
| `12a3d40` | Type fix in the match results test (TS2322) |
| `de21091` | Backend-controlled data mode, `GET /api/v1/config`, server-checked CV upload acknowledgement, release conditions in code |
| `817bf6e` | Consent history append-only (migration `e2b7d4a9c3f1`) |
| `75e9a21` | Registration rate limit (migration `f4c1a8e6b2d7`) and validated client address |
| `e8f8005` | Least-privilege application role script, tested end to end on PostgreSQL |
| `d2f3d70` | Cross-tenant isolation sweep over every GET route |
| `16b9cb7` | Prompt-injection hold-out set v2 (committed before use) |
| `23664d5` | Layered prompt-injection controls with review signals |
| `eee1be1` | Extraction-grounding dataset (committed before use) |
| `8c3c603` | Offline evaluations of the pipeline's controls |
| `7d49103` | Email delivery retries and a configurable database pool |
| `3c32882` | Restore verification script |
| `1ffbc3b` | Fixes from the final review: email timeouts are retried under the default deadline; the restore check uses one snapshot, rejects disabled guard triggers and reports usage errors as exit 2; the fake AI provider counts failures per document |
| (this commit) | Documentation: this report, the operations checklist (section 9), runbook, API inventory, evaluation README |

Deviation from the plan: step 7 proposed setting `CLIENT_IP_HEADER=Fly-Client-IP` in `fly.toml`. It was **not** done. `fly.toml` is production configuration, and the Phase 2 approval says not to assume the header is correct. The code now validates the header value; setting it stays an owner step after verification (S-2).

## 3. AI evaluation: baseline versus new

Full tables and method: [backend/evals/README.md](../../backend/evals/README.md). Synthetic data, mocked providers, deterministic embedder.

| Evaluation | Baseline | Phase 3 | Criterion |
|---|---|---|---|
| Matching band accuracy, hold-out (13 pairs) | 0.769 | **1.00** | ≥ 0.90, met |
| Matching pairwise order, hold-out | 0.778 | **1.00** | 1.00, met |
| Inflated to "strong", hold-out | 3 | **0** | 0, met |
| Matching band accuracy, development | 0.727 | 0.909 | met |
| Injection: request built with every structural control, hold-out v2 (44) | not measured | 44/44 | Says nothing about how a real model responds |
| Injection: review signal, hold-out v2 | — | recall 0.25, FPR 0.10 | hint only |
| Injection: RAG pre-filter, hold-out v2 | — | recall 0.083, FPR 0.00 | recall ≥ 0.90, **not met** (xfail kept) |
| Unsupported answers shown as grounded | not measured | 0 | 0, met |
| Fabricated evidence quotes accepted | not measured | 0 of 5 kinds | 0, met |
| Invented extracted values flagged for review | not measured | 1.00 (0.90 by grounding alone); 12% of supported values also flagged | hint only |
| RAG retrieval, deterministic embedder | not measured | hit@6 0.429, MRR 0.429; unanswerable retrieve nothing 1.00 | live embedder needed |
| Tokens per call (estimated) | not measured | CV ~1,548, job ~746, generation ~1,226 input; output caps 4,000 / 4,000 / 3,000 | cost needs prices |
| Live CV and JD extraction accuracy, provider latency | not measured | **not run** | paid; needs approval |

**Prompt injection remains an open gap.** 18 of 24 hold-out injections raise no signal at all: every plain, scoring, indirect, exfiltration and multilingual case, and half the boundary spoofs. The controls limit what an injection can do (no tools, fixed schema, no automatic submission), but it could still influence the *values* a model returns, and a reviewer would get no warning in most cases. Whether the production model obeys such text has not been measured: that needs a paid live run.

Limits: the hold-out sets are small and synthetic, so a perfect matching score shows that the known defects are fixed, not that matching is accurate on real CVs. Offline checks cannot detect an answer that cites a real source but misstates it.

## 4. Security test results

| Control | Evidence | Result |
|---|---|---|
| App role cannot alter audit history | `test_database_roles_postgres.py`: throwaway owner and app roles, migrate as owner, run `deploy/neon-app-role.sql`, then attempt UPDATE, DELETE and TRUNCATE on every guarded table, DDL, TRIGGER and `alembic_version` writes as the app role | 38 passed; every attempt refused; normal app writes allowed; roles and databases dropped afterwards |
| Consent history append-only | `test_consent_history_guard_postgres.py` | UPDATE, DELETE and TRUNCATE refused; the foreign-key SET NULL on deletion still works |
| Organisation and candidate isolation | `test_tenant_isolation.py`: every GET route in the role matrix as tenant A's candidate, recruiter and admin, looking for tenant B markers; 9 id-guessing cases | 10 passed; no leak; positive control saw A's own data on ≥ 8 routes |
| Registration limit | `test_registration_throttle.py` (14), PostgreSQL race of 12 threads against a limit of 5 | Exactly 5 recorded; 429 with `Retry-After` after the limit |
| Trusted client address | header values must parse as one IP; lists and junk are refused | tested |
| Session revocation, JWT, secure cookies | the Phase 2 suites (sessions, `sid` claim, production guards) unchanged and passing | passed |
| Real-data controls | `test_release_controls.py` (21), `DataMode.test.tsx` (8), e2e upload, and a check over HTTP against two running local stacks | `DATA_MODE=live` refused at start-up in production and development, even with a notice configured. Demo mode: only `synthetic_data` accepted (201), five other values 422. Live mode (possible only in `APP_ENV=test`): only the current notice version accepted; `synthetic_data` and an old version 422 |
| No AI tools; documents isolated | `test_ai_safety.py` (27), `test_openai_safety` | every request: no tools, `store=False`, document in a random boundary, invisible characters removed |

The upload acknowledgement is the user's statement. The server checks that it was made, not that the CV really is synthetic.

## 5. Performance and reliability

**Load (local, indicative only).** One uvicorn worker, as in production, against the throwaway e2e stack on a developer laptop. The probe client shared the CPU. Read-only endpoints for all four roles.

| Users | Pool | Throughput | p50 | p95 | p99 | Errors |
|---|---|---|---|---|---|---|
| 10 | 5 + 10 | 66.8 req/s | 129 ms | 210 ms | 253 ms | 0 |
| 30 | 5 + 10 | 47.7 req/s | 428 ms | 662 ms | 826 ms | 0 |
| 30 | 20 + 20 | 43.1 req/s | 458 ms | 764 ms | 1,205 ms | 0 |

A larger pool did not help, so one process is CPU-bound before it is connection-bound. The pool defaults stay. Scaling means more workers or machines (an owner cost decision), not new infrastructure.

| Area | State after Phase 3 |
|---|---|
| Background work | AI processing durable: leased claims and a recovery worker (CAS updates, safe with any number of workers). Organisation notices still use in-process background tasks: a crash can lose one (P-4) |
| Email | Transient failures (rate limit, 5xx, network, timeout) retried up to twice with backoff under one idempotency key; an attempt that times out (10 s) is retried once; permanent failures not retried; no retry starts that could pass the 25 s deadline. Sending is inline, so the request waits; see S-5 |
| Health checks | `/health` (liveness, Fly) and `/health/ready` (database) |
| Pooling | Configurable; recycle after 30 minutes; optional `SET LOCAL statement_timeout`, proven on PostgreSQL to cancel a runaway query without leaking to the connection |
| Backup and restore | `scripts/verify_restore.py`: read-only, single-snapshot manifest and comparison (revision, row counts, enabled triggers, extensions); tested against an exact copy and five kinds of damage. It compares counts, not contents, and was tested on local template copies, not on a Neon restore |
| DR and rollback | Runbook §6 and checklist §9.5. Recovery objectives are described, not promised: the owner should agree them (P-5) |
| Monitoring and alerting | Unchanged: logs and health checks. No alert yet (P-2) |
| Concurrency | Registration limit, recovery claims and session rotation each proven under concurrent PostgreSQL transactions |

Not introduced: a queue, a worker service, microservices or Kubernetes. The only gap a queue would close is P-4, and a crash during a notice is rare and visible in the logs.

## 6. Documentation updated

- [enterprise-operations-checklist.md](../deployment/enterprise-operations-checklist.md): seven migrations, head `f4c1a8e6b2d7`, section 9 (decisions, settings, role script, restore check, rollback).
- [release-runbook.md](../deployment/release-runbook.md) §6: restore verification, recovery objectives, background work after a restart.
- [real-data-release.md](../deployment/real-data-release.md): release conditions and how live mode is enabled.
- [deployment-database-roles.md](../deployment-database-roles.md) and [fly-neon-guide.md](../deployment/fly-neon-guide.md): the role script.
- [CAREEROS_API_INVENTORY.md](CAREEROS_API_INVENTORY.md): `GET /api/v1/config`, the registration 429, the upload acknowledgement, the review block.
- [backend/evals/README.md](../../backend/evals/README.md): datasets, results, criteria changes.

## 7. Risk register (updated)

Closed or reduced in Phase 3; the rest carry over from [ENTERPRISE_READINESS_PHASE2.md](ENTERPRISE_READINESS_PHASE2.md) §7 unchanged.

| ID | Gap | Phase 3 status | What remains |
|---|---|---|---|
| S-1 | Least-privilege roles not deployed | **Ready**: script proven on PostgreSQL; consent history now guarded too | Owner applies it in Neon and switches `DATABASE_URL` (decision 12) |
| S-2 | Per-address limits possibly off | **Reduced**: header values validated | Owner verifies Fly's `Fly-Client-IP` handling and sets `CLIENT_IP_HEADER` (decision 11) |
| S-3 | Registration not rate-limited | **Closed in code** | Owner approves the limit values (decision 10); deploy |
| AI-1 | Unassessable criteria left out of the score | **Closed** | — |
| AI-2 | Experience ignores the field | **Closed** | — |
| AI-3 | Prompt injection: detection does not generalise | **Open**, impact reduced by structural layers. Hold-out recall 0.25 (review signals) and 0.083 (RAG pre-filter) against a 0.90 criterion | Live injection run against the production model; decide on a model-based classifier (cost). Human review remains the main control |
| AI-4 | Live extraction accuracy not measured | Open | Approve a small paid run (decision 15) |
| AI-5 | No JD, RAG, hallucination or cost evaluation | **Mostly closed** offline | Live JD run; real token counts and prices |
| P-1 | One process per machine | Measured: CPU-bound | Machine size or worker count (owner, cost) |
| P-2 | No alerting | Open | Choose a monitor |
| P-4 | In-process background tasks | **Reduced**: email retries | A crash during a notice can still lose it |
| P-5 | Restore window and drills | **Reduced**: verification script | Owner records the window and agrees objectives |
| S-5 | Password-reset requests send email inline, so a request for a known address takes longer than for an unknown one | New to the register; existed before Phase 3. Retries lengthen the difference while the provider is failing | Send after the response (ties in with P-4), or equalise the timing |
| R-1 | Real-data processing could be enabled by configuration alone | **Closed**: refused in code until a reviewed change | — |
| G-1, G-2 | Retention and legal-hold procedure | Open | Product owner and legal |

## 8. Production-readiness assessment

**For a demonstration with synthetic data:** the code is a release candidate, not yet released. Remaining: push and a green CI run, the operator confirms the production `JWT_SECRET_KEY` is at least 32 characters, and the owner approves the seven migrations with a verified backup. The guards, banners and acknowledgement keep it a demonstration.

**For real candidate data:** not ready. The code refuses it until all of these are done:
1. S-1, the least-privilege role, applied.
2. S-2, the client-address header verified and set.
3. G-1 and G-2, retention and legal-hold decisions, then the purge lock lifted by a reviewed change.
4. AI-4, a live extraction run within the criteria, and AI-3, a live injection run with an accepted result.
5. P-2, an alert on readiness failures and 5xx rate.
6. P-5, the restore window recorded and a restore drill passed with `verify_restore.py`.
7. A published privacy notice, its URL and version configured.
8. Then a reviewed commit sets `REAL_DATA_RELEASE_APPROVED`, and the owner sets `DATA_MODE=live`.

## 9. Owner decisions outstanding

| # | Decision |
|---|---|
| 1 | Retention and deletion policy; purge lock (carried over) |
| 8 | Legal-hold procedure (carried over) |
| 9 | Reasons in organisation emails (carried over) |
| 10 | Registration limits: 10 an hour per address and 300 an hour in total, or other values |
| 11 | Verify `Fly-Client-IP` handling, then set `CLIENT_IP_HEADER` |
| 12 | Apply `deploy/neon-app-role.sql` and move the app to the restricted role |
| 13 | Statement timeout value (off by default; 30 s suggested) |
| 14 | Real-data release, after the conditions in section 8 |
| 15 | A paid live evaluation run (CV and JD extraction, injection), and the model prices for cost estimates |
| 16 | Monitoring and alerting service; machine size and worker count |
| 17 | Recovery objectives (RPO and RTO) |
| — | Pushing the Phase 3 commits, then the release itself: separate approvals |

## 10. Test results (2026-12-22, local, synthetic data)

Run on the code of `1ffbc3b`.

| Suite | Result |
|---|---|
| Backend, SQLite (2,646 collected) | 2,388 passed, 256 skipped, 2 expected failures, 0 failed |
| Backend, PostgreSQL 16 + pgvector (249 collected) | 249 passed |
| Frontend, Vitest (31 files) | 349 passed |
| TypeScript, ESLint, Ruff check and format | clean |
| Playwright (desktop and responsive) | 35 passed |
| Migrations | one head, `f4c1a8e6b2d7`; empty → `c4e7a1b9d2f5` (production) → head → `c4e7a1b9d2f5` → head, clean |

- The skipped tests are the 249 PostgreSQL tests, which ran separately, and 7 opt-in live AI tests, which were **not** run.
- The 2 expected failures are the strict xfails for the unmet prompt-injection criterion (AI-3).
- The backend suites ran as parallel shards by file; the totals equal the number of tests collected. Each PostgreSQL shard had its own throwaway database, dropped afterwards.
- The first full Playwright run had 2 failures (extraction retry, CV and job). The cause was the fake AI provider, not the application; fixed in `1ffbc3b`, then the whole suite was rerun.
- The migration round trip ran on an empty schema. Production data volumes were not rehearsed for the seven pending migrations.
