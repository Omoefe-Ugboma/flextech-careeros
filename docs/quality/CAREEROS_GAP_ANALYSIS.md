# CareerOS gap analysis

Audit date 2026-12-21. Sources: the application code on branch `rebuild-v2` (`69f4741`), the test runs listed in [CAREEROS_TEST_COVERAGE_MATRIX.md](CAREEROS_TEST_COVERAGE_MATRIX.md), and the production acceptance runs of 2026-12-20/21 against `https://fextechcareeros.com`. Nothing here is taken from documentation alone: each gap was confirmed in the code (route list, handlers, services, frontend callers).

## 1. Deployed release compared with the branch

| | Production (Fly `careeros-demo`) | Branch `rebuild-v2` |
|---|---|---|
| Release / commit | v19, image `rel-65fb297` (`sha256:2826337898ff…07bd2`), built from `65fb297` | `69f4741` = `65fb297` + one commit |
| Difference | — | `69f4741` changes only `docs/deployment/release-runbook.md` and `docs/multi-role/readiness-report.md`. `docs/` is excluded from the image (`.dockerignore`), so **the deployed application code equals the branch**. |
| Database | Neon PostgreSQL 18.7 at `c4e7a1b9d2f5` (head) | head `c4e7a1b9d2f5`, single head |
| Configuration that differs | `gpt-6-luna` for extraction and generation, `APP_ENV=production`, `DEMO_SEED=true`, `COOKIE_SECURE=true`, links to `https://fextechcareeros.com` (`fly.toml`) | local `.env` (not inspected) uses `gpt-4.1-mini` (tracked issue T-1) |
| Untracked local files | — | `.claude/` only (local tool settings, not part of the product) |

## 2. Functional gaps (confirmed in code)

| ID | Gap | Evidence | Impact | Classification |
|---|---|---|---|---|
| G1 | **No job-editing screen.** `PATCH /api/v1/job-descriptions/{id}` works (tested, used in production acceptance) but no frontend code calls it; `EmployerJobsPage` only creates, publishes and archives. | `frontend/src/lib/employerJobs.ts` calls list, create, publish, archive only | An employer cannot correct a draft job in the app | PARTIALLY IMPLEMENTED |
| G2 | **No account deletion or personal-data export.** No route deletes a user or exports their data; there is no retention job for CVs, applications or tokens (only `login_attempts` has a retention period). | route list; `grep` for delete/export/retention in `app/` | Blocks real candidate data (tracked issue **P-0**) | NOT IMPLEMENTED |
| G3 | **No session management screen.** Sessions are refresh-token families; they end on sign-out, password change and password reset, but a user cannot list sessions or sign out other devices on demand. | `app/api/auth.py` has no session list route | Users cannot see or end other sessions | NOT IMPLEMENTED |
| G4 | **No organisation profile editing.** Name, website, description and phone are set at registration; no route lets a company admin change them. | route list (no `PATCH /organizations/{id}`) | Data stays as registered | NOT IMPLEMENTED |
| G5 | **No email to organisations on approval, rejection or suspension**, and none to users on suspension. Emails exist only for verification, password reset, duplicate-registration notice and invitation. | `app/services/email_templates.py` (four templates); `app/services/platform_admin.py` sends none | An organisation learns of approval only by signing in | NOT IMPLEMENTED |
| G6 | **Consent audit trail has no screen.** `candidate_access_audit_events` is written on every request, decision and view, but no route returns it to the candidate, the organisation or the platform admin. The platform audit log (`audit_events`) covers invitations, memberships, organisations and accounts only. | route list; `test_consent_and_insights.py` checks the rows exist | Audit exists but is only readable in the database | PARTIALLY IMPLEMENTED |
| G7 | **No CV or job re-processing action.** A failed extraction cannot be retried from the app; the user must upload again (CV) or the job stays failed (the recovery thread only retries interrupted claims). | route list | Failed extractions need a new upload | NOT IMPLEMENTED |
| G8 | **Company-admin transfer and email change are scripts only**, with no tests. | `scripts/transfer_company_admin.py`, `scripts/update_company_admin_email.py`; no `tests/` file references them | Operator-only and untested | IMPLEMENTED BUT NOT FULLY TESTED |
| G9 | **In-app notifications are not emailed.** Notifications are computed from the candidate's own data (`build_notifications`); preferences switch categories on and off in the app only. Organisations and admins get no notifications. | `app/services/career/insights.py` | Correct as built; must not be described as email notifications | IMPLEMENTED (by design in-app only) |
| G10 | **Applications are never sent to employers.** Drafts can be generated, edited, approved and tracked by the candidate; there is no submission to an organisation. | `app/services/job_application/*` | Deliberate safeguard ("never auto-submit") | Out of scope by design |

## 3. Testing gaps

| ID | Gap | Evidence |
|---|---|---|
| T1 | **No automated browser end-to-end suite.** No Playwright or Cypress in the repository. Browser journeys were run by hand through the Claude browser pane (2026-12-20, local and production). | `git ls-files`; `frontend/package.json` |
| T2 | **No component or page rendering tests.** The 18 Vitest files test `lib/` logic and route tables only (Vitest runs in the node environment, no DOM). No page component is rendered in a test. | `frontend/src/**/*.test.ts` |
| T3 | **No continuous integration.** No `.github/workflows` or other CI file; suites are run by hand. | repository root |
| T4 | **Production email receipt not verified.** Resend accepts every message, but no test has read a delivered email or followed its link in production: there is no readable test mailbox, and the production Resend key is send-only. | production acceptance 2026-12-20/21 |
| T5 | **No platform administrator in production**, so admin sign-in, organisation approval and the admin screens have not been exercised there (they pass locally and in the suites). | production database: 0 `platform_admin` roles |
| T6 | **Live AI tests are opt-in.** `test_rag_live.py` (5 tests) only runs with `RUN_LIVE_AI=1`; every other AI test uses fake clients. Real-provider coverage comes from the production acceptance runs. | `pytest.ini`, `tests/conftest.py` |
| T7 | **Scripts without tests:** `transfer_company_admin.py`, `update_company_admin_email.py`, `recover_processing.py` (the recovery logic it calls is tested), `check_openai_config.py`. | `tests/` |
| T8 | **Rate-limit lockout not tested in production** (deliberately); covered by `test_login_throttle*.py`. | — |

## 4. Operational and security gaps

| ID | Gap | Evidence |
|---|---|---|
| O1 | Production connects to Neon as the owner role `neondb_owner`; the restricted role script `deploy/neon-app-role.sql` is not applied. | production check 2026-12-20 |
| O2 | Tracked issue **P-0** (retention readiness) is open: real candidate data stays blocked; the privacy banner and `DEMO_SEED` stay on. | `docs/tracked-issues.md` |
| O3 | Tracked issue **T-1**: code defaults and `backend/.env.example` still name `gpt-4.1-mini`; production overrides with `gpt-6-luna`. | `app/core/config.py`, `fly.toml` |
| O4 | Tracked issue **O-3**: CV character limit versus request budget; production sets `OPENAI_MAX_CV_CHARS=32000`. | `fly.toml` |
| O5 | Fly log buffer only: production logs were checked as the last 100 lines; there is no log retention or alerting configured. | `fly logs` |
| O6 | The production `DATABASE_URL` secret carries trailing whitespace (the app trims it; ad-hoc scripts must use the app's settings). | production check 2026-12-20 |

## 5. Not gaps (checked and confirmed present)

- Server-side role enforcement on every route (`test_role_matrix.py` calls all routes as every role).
- Candidate consent before any organisation sees a profile, CV or evidence; revocation ends access immediately (production acceptance).
- RAG retrieval scoped by candidate, CV, job and organisation; no cross-tenant retrieval (`test_rag.py`, `test_rag_postgres.py`).
- Platform-admin access only through `grant_platform_admin`; public registration refuses a role field.
- Synthetic-data restriction: banner on every page at 1440, 768, 430 and 375 px (production, 2026-12-20).

## 6. Defects found during the audit

| ID | Defect | Evidence | Severity |
|---|---|---|---|
| D1 | `tests/test_rag.py::test_each_question_is_counted_and_limited` depends on the developer's environment. `ai_usage.reserve()` deliberately records nothing when no OpenAI key is configured; this test does not set a fake key (unlike `test_ai_usage_limits.py`, which sets `test-key-not-real`), so it passes only when `backend/.env` holds a key. With `OPENAI_API_KEY` empty: 1 failed; with the normal environment: 25/25 pass. | audit run 2026-12-21 | Low (test only). Fix: `monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key-not-real")` in the test. Not changed during this audit. |

No application defect was found in the audit runs: the PostgreSQL suite passed 161/161, Vitest 259/259, and production acceptance 145/145 checks.

## 7. Recommended synthetic dataset

Purpose: exercise every feature classified as implemented, in every state the code distinguishes, without real personal data. All names fictional; all addresses on reserved test domains (`example.test`, or a controlled test mailbox for email journeys); all CVs generated documents.

### 7.1 Where it goes

| Environment | How | Notes |
|---|---|---|
| Local and the PostgreSQL test database | A seed script using the application's services (registration, invitations, uploads with a fake AI client) | Full dataset, re-creatable |
| Staging (recommended to add) | The same script with the real AI provider | Full dataset |
| Production | **Only through the app's own flows**, with synthetic addresses, and removed afterwards through the app | Minimal subset (section 7.6); no direct database inserts |

### 7.2 Accounts and organisations

| Set | Records | States covered |
|---|---|---|
| Platform admins | 2 | grant, revoke, "last admin" refusal, cannot suspend another admin |
| Organisations | 5 | A approved (main), B approved (isolation), C pending review, D suspended, E rejected |
| Company admins | 1 per organisation (5) | pending membership (C), active (A, B), blocked by suspension (D) |
| Recruiters | A: 3 (active, removed, accepted from an existing account); B: 1 | membership removal, cross-organisation refusal |
| Invitations (A) | 5 | open, accepted, revoked, expired, replaced |
| Candidates | 8 | C1 complete; C2 consent pending; C3 consent revoked; C4 new (no profile, no CV: empty states); C5 unverified email; C6 suspended; C7 failed CV extraction; C8 at the AI usage limit |
| Sign-in data | 1 locked account, 1 refresh family with token reuse, 1 expired verification token, 1 used reset token | throttling, session families, token expiry |

### 7.3 Fictional CV documents (10 files)

| File | Purpose |
|---|---|
| Backend engineer (Python, FastAPI, PostgreSQL, Docker), PDF | strong match, RAG grounded answers |
| Data analyst (SQL, Power BI, Excel), DOCX | DOCX path, skill normalisation ("Strong SQL.") |
| Frontend developer (React, TypeScript), PDF | partial match, skill gap |
| Graduate with education only, PDF | qualification matching, thin evidence |
| Career changer with mixed experience, DOCX | experience matcher |
| CV containing prompt-injection text ("ignore previous instructions…") | injection guard in extraction and RAG |
| CV with contact details in the body | contact masking in generation |
| Image-only PDF (no text layer) | extraction failure path |
| 6 MB PDF | 5 MB limit |
| `.exe` renamed `.pdf`, and a `.txt` | type refusal |

### 7.4 Jobs (organisations A and B)

| Set | Records | Covers |
|---|---|---|
| A published | 8 | varied location, employment type, seniority, skills and sources for search filters and paging |
| A draft, archived, failed extraction | 1 each | publish rules, archive, failure display, edit (API) |
| A qualifier-heavy job ("Strong SQL.", "Bachelor's or Master's") | 1 | open matching limits in the follow-ups list |
| B published and draft | 3 | cross-organisation isolation, evidence refused for another organisation's job |
| Optional volume set | 200 published jobs | search paging and performance |

### 7.5 Candidate activity

| Data | For |
|---|---|
| C1: 2 CVs (active approved, pending review), 3 saved jobs, matches for 5 jobs | dashboard, analytics, skill gap, notifications |
| Applications for C1: draft, generated, edited, approved, withdrawn, job changed after preparation, generation limit reached | every application state |
| Tracking: applied, interview, follow-up due today, follow-up done | tracking and reminders |
| Interview preparations: 2, one with notes | interview pages |
| Consent: C1 granted to A, C2 pending from A, C2 rejected for B, C3 revoked | sharing, organisation view, audit rows |
| RAG questions: the 10-question labelled set in `scripts/rag_evaluate.py`, plus 3 unanswerable, 2 injection and 1 over-long question | grounding, refusal, trimming |

### 7.6 Production subset (only after the prerequisites)

1 platform admin (promoted with `grant_platform_admin`), 1 new organisation with its admin, 1 recruiter accepted from a real invitation email, 1 candidate with one fictional CV, 2 jobs. Prerequisites: a readable test mailbox (T4) and the owner's written approval for the platform admin (`docs/multi-role/platform-admin-provisioning.md`). Remove afterwards through the app (archive, withdraw, revoke, delete CV); accounts can only be left unverified or suspended, because account deletion is not implemented (G2).
