# CareerOS enterprise completion programme: engineering report

Date 2026-12-21. Branch `rebuild-v2`. The work is committed on `rebuild-v2` in feature commits (see "Commits" below) and pushed without force. **Nothing was deployed.** Production (Fly v19, `rel-65fb297`, database `c4e7a1b9d2f5`) was not touched: no production database records, secrets or deployments. All tests use synthetic data on local databases:

- `careeros_rebuild_test`;
- a throwaway `careeros_rebuild_e2e`;
- SQLite.

The development database was not written.

## Final results (actual runs, this session)

| Suite | Result |
|---|---|
| Ruff lint, Ruff format check (backend) | All checks passed; 309 files formatted |
| Backend on SQLite (`pytest`) | **2184 passed, 0 failed, 177 skipped**. The skips are the 172 opt-in PostgreSQL tests and 5 opt-in live-provider tests; none of the new tests is skipped on SQLite. Run with `OPENAI_API_KEY` and `RESEND_API_KEY` empty |
| Backend on PostgreSQL 16 + pgvector (`pytest -m postgres`, `careeros_rebuild_test`) | **172 passed, 0 failed** (PostgreSQL 16 + pgvector, `careeros_rebuild_test`; includes the 3 new migration round trips and the schema-drift check) |
| Frontend: ESLint, `tsc -b`, `vite build` | Clean, clean, built |
| Frontend Vitest | **324 passed of 324** in 26 files |
| Playwright (built app + real backend + PostgreSQL `_e2e` + fake AI + file email sink) | **33 passed of 33**: 13 desktop journeys, 16 responsive (4 roles × 1440/768/430/375 px), 4 role-access |
| Role matrix (`test_role_matrix.py`, every route as every role) | 113 passed (110 routes) |
| Alembic | One head, `9d3b6f2a8c41`; chain `c4e7a1b9d2f5 → 5c2d7e9a1f03 → 7a1e4c8b2d56 → 9d3b6f2a8c41` |

Not run: the live OpenAI tests (`RUN_LIVE_AI=1`, billable), and any production check. The first GitHub Actions run follows the push of these commits; its result is reported with the push, not in this file.

**Honesty notes**
- A Vitest test (`EmployerJobsEdit`) failed once while the backend suite ran in parallel. It passed 3 of 3 times alone and in 2 further full runs. I traced it to Testing Library's 1-second default wait and raised the shared wait to 3 s (`src/test/setup.ts`). No assertion changed.
- One PostgreSQL drift failure happened mid-run, while the H migration was being written. It passed when rerun with the finished code.

## Commits

Each commit was tested on its own, in a clean worktree, with the CI environment (no `backend/.env`):
- Ruff;
- that feature's backend tests on SQLite and PostgreSQL;
- `tsc`, ESLint and Vitest;
- the feature's Playwright specs against that commit's own build.

Files shared by several features hold only their own feature's changes in each commit.

| Commit | Purpose |
|---|---|
| `0cd2b90` | Ruff lint configuration and fixes |
| `99568c0` | Ruff format of the backend |
| `2c5c850` | GitHub Actions CI and synthetic backend test infrastructure (fake AI, email sink, e2e seed and server) |
| `7c5d6aa` | React Testing Library and Playwright foundations |
| `da32d04` | B consent history |
| `70d0966` | C personal data export |
| `1d3b688` | A job editing |
| `298a0ba` | E failed extraction retry (migration `5c2d7e9a1f03`) |
| `084bbb3` | D organisation profile editing (migration `7a1e4c8b2d56`) |
| `4b050c7` | H staged account deletion, purge locked (migration `9d3b6f2a8c41`) |
| `8cdf718` | Responsive fixes and remaining browser acceptance tests |
| (this commit) | Documentation and this report |

## Per feature

### A. Job editing UI

- **Files:**
  - frontend/src/lib/employerJobs.ts: `updateJob`, `draftFromJob`, `changedFields`, `canEdit`.
  - frontend/src/pages/EmployerJobsPage.tsx and .css: shared `JobFields` and the edit form.
  - Tests: `employerJobs.test.ts`, `pages/__tests__/EmployerJobsEdit.test.tsx`, `e2e/jobs.spec.ts`.
- **Backend:** the existing PATCH. It now clears `processing_failure_reason` when an edit re-extracts.
- **Database:** none.
- **Security:**
  - only changed fields are sent;
  - the server enforces the organisation scope;
  - Playwright proves another organisation's admin can neither see nor edit Northwind's jobs.
- **Tests:** helpers 17/17; component 5/5; Playwright 3 (edit and re-extract with publish and re-edit to draft; cross-organisation isolation; failed-extraction retry).
- **Limitations:** edit, publish and archive are still not written to `audit_events`.

### B. Consent audit history

- **Files:**
  - backend: app/services/consent_history.py, app/schemas/consent_history.py; api/candidate_access.py (two routes plus `record_view`), api/assistant.py (evidence views), api/admin.py (`/admin/consent-events`);
  - frontend: lib/consentHistory.ts, components/consent/ConsentHistory.tsx, used in SharingPage, EmployerCandidatesPage and AdminAuditPage;
  - tests: test_consent_history.py, test_consent_history_postgres.py, ConsentHistory.test.tsx, e2e/consent.spec.ts.
- **Database:** none. New event types go in the existing `candidate_access_audit_events`.
- **Security:**
  - a candidate sees their own events, naming organisations but not staff members;
  - company admins see their organisation's history, naming a candidate only while they share;
  - recruiters cannot see the history;
  - platform admins see everything;
  - view events are de-duplicated over 10 minutes.
- **Tests:** 18 passed; PostgreSQL 2 passed; component 7/7; Playwright 1 (request, grant, view, revoke, then each audience's history).
- **Limitations:** the earlier audit docs claimed views were recorded. They were not until now, and the inventory has been corrected.

### C. Candidate data export

- **Files:** app/services/account_export.py, app/api/account.py; SettingsPage `DataExportCard`, lib/accountApi.ts; test_account_export.py, SettingsExport.test.tsx, e2e/account.spec.ts.
- **Database:** none.
- **Security:**
  - the ZIP holds only the caller's own data;
  - no password hash, processing tokens, internal paths, staff names or search chunks;
  - CV files are read only from inside the CV store;
  - 3 per hour (429 with Retry-After);
  - audited as `user.data_exported` with counts only;
  - `Cache-Control: no-store`.
- **Tests:** 8 passed; component 3/3; Playwright 2 (candidate and recruiter download and inspect their ZIP).

### D. Organisation profile editing with re-approval

- **Files:**
  - backend: models/organization_profile_change.py, migration `7a1e4c8b2d56`, schemas/organization_profile.py, services/organizations/profile.py, api/organization_profile.py, three routes in api/admin.py, audit actions;
  - frontend: lib/organizationProfile.ts, pages/OrganisationProfilePage.tsx (`/organisation/profile`, plus nav item), pages/admin/ProfileChangeReview.tsx;
  - tests: test_organization_profile.py, test_organization_profile_postgres.py, OrganisationProfile.test.tsx, e2e/organisation.spec.ts.
- **Database:** new table `organization_profile_changes`, with a partial unique index (one pending change per organisation) and a status check.
- **Security:**
  - company admins only (recruiters read; candidates refused);
  - name and website wait for a platform admin, and candidates keep seeing the old name until approval;
  - website must be `https://` with a dotted host and no userinfo (`javascript:` and `http:` refused);
  - company email is not editable;
  - extra fields return 422;
  - approve and reject need confirmation; rejecting needs a reason.
- **Tests:** 25 passed; PostgreSQL 3 passed; component 8/8; Playwright 2 (edit, review, approve and the new name shown to candidates; recruiter read-only with the candidate kept out).
- **Behaviour added after review of the roadmap:** an approved name is copied to the organisation's job postings. Candidates' own application and interview snapshots keep the name they were created with.

### E. Failed extraction retry

- **Files:**
  - backend: models/extraction_attempt.py, migration `5c2d7e9a1f03`, services/processing/retry.py and history.py, `claim_for_retry` in claims.py, outcome recording in cv/processing.py and job_description/processing.py, recovery.py, 4 routes, a config setting;
  - frontend: lib/extractionRetry.ts, components/processing/ExtractionRetry.tsx (CVPage, EmployerJobsPage);
  - tests: test_extraction_retry.py, test_extraction_retry_postgres.py, ExtractionRetry.test.tsx, e2e/jobs.spec.ts.
- **Database:** new table `extraction_attempts`; nullable `processing_failure_reason` on `cv_documents` and `job_descriptions`.
- **Security and safety:**
  - 3 user retries;
  - a configurable cooldown (429 with Retry-After);
  - permanent failures are not retryable;
  - approved and archived items are refused, so approved data is never overwritten;
  - duplicate processing is prevented by a single conditional UPDATE claim (PostgreSQL 8-thread race test: exactly one winner);
  - AI usage is reserved before the claim and refunded if the claim is lost;
  - AI failures return 503 with a clear message.
- **Tests:** 26 passed; PostgreSQL 3 passed; component 8/8; Playwright 1 (job fails twice through the fake AI, then the user's retry succeeds).
- **Limitations:** no browser test for the CV retry. It is covered by backend and component tests.

### F. Component and browser test coverage

- **Files:**
  - frontend/src/test/render.tsx, fakes.ts, setup.ts;
  - 8 page and component test files;
  - frontend/playwright.config.ts, e2e/*.spec.ts (7 specs), e2e/helpers.ts;
  - backend/scripts/seed_e2e.py (synthetic seed), scripts/e2e_server.py (throwaway stack), app/integrations/fake_ai.py (deterministic AI, test only), email sink in services/email.py (test only).
- **Security:**
  - the fake AI and email sink are refused outside `APP_ENV=test`;
  - the seed refuses any database not named `*_e2e`;
  - Playwright retries are disabled, so a flaky test cannot hide a failure.
- **Results:** Playwright 33/33, including responsive checks for all four roles at 4 widths and role-access checks.
- **Bugs found and fixed:**
  - the CV page overflowed by up to 198 px on phones: an inline grid override defeated the responsive rule;
  - card headers squeezed titles on narrow screens;
  - the shared `Modal` stole focus from inputs on every render when given an inline `onClose`. This affected any modal with a text field and was found by the deletion component test.

### G. GitHub Actions CI

- **Files:** .github/workflows/ci.yml, .github/scripts/junit_summary.py, frontend/.nvmrc.
- **Jobs:**
  - a guard that refuses production hosts and live-looking keys;
  - Ruff;
  - backend on SQLite;
  - backend on PostgreSQL (pgvector service container);
  - frontend lint, TypeScript, Vitest and build;
  - Playwright.
- **Security:** actions pinned by SHA; synthetic credentials only; no repository secrets used.
- **Limitations:** the workflow has **not run on GitHub yet**. Its first run follows a push.

### H. Account deletion and retention

- **Files:**
  - docs/privacy/retention-and-deletion-policy.md (proposal);
  - backend: models/account_deletion_request.py, migration `9d3b6f2a8c41`, services/account_deletion.py, api/account.py (3 routes), schemas/account.py, scripts/purge_deleted_accounts.py, settings `ACCOUNT_DELETION_GRACE_DAYS` and `ACCOUNT_PURGE_ENABLED` (refused outside test);
  - the paused filter in candidate_access_service.py, consent_history.py and organization_insights.py;
  - frontend: SettingsPage `DeleteAccountCard`, lib/accountApi.ts, "Not sharing at present" for employers;
  - tests: test_account_deletion.py, test_account_deletion_postgres.py, SettingsDeletion.test.tsx, e2e/deletion.spec.ts.
- **Database:** new table `account_deletion_requests`, with a partial unique index (one scheduled request per user).
- **Security:**
  - requesting needs the password and the exact phrase;
  - all sessions are revoked;
  - organisations stop seeing the candidate at once: profile, CVs and evidence return 404, requests show as "paused", and new requests by id or email cannot reach them;
  - stored consent is unchanged, so a cancel restores sharing;
  - platform admins and sole company admins are refused;
  - an unreadable password hash fails closed;
  - the purge is a dry run by default. `--execute` needs `ACCOUNT_PURGE_ENABLED`, which configuration refuses outside `APP_ENV=test`, so **production cannot purge**;
  - the purge deletes CV files only inside the CV store, runs file deletion after commit, anonymises rather than deletes the user (so audit references stay valid), and skips anyone who has become a sole admin.
- **Tests:** 15 passed; PostgreSQL 3 passed (round trip, constraints, and a purge against the real foreign keys and the Phase 3.8 append-only audit guards); component 5/5; Playwright 3.
- **Limitations and owner decisions:**
  - retention periods (policy section 7);
  - legal hold (not built);
  - invitation rows keep invitee emails;
  - no scheduled purge.

## Deliverables

| # | Deliverable | Location |
|---|---|---|
| 1 | Completed features | sections A–H above |
| 2 | Feature inventory | docs/quality/CAREEROS_FEATURE_INVENTORY.md (update section and entries O07, O10, N01, N03, N05, N06, C17, C18, X11) |
| 3 | API inventory | docs/quality/CAREEROS_API_INVENTORY.md (110 routes; new section) |
| 4 | Test coverage matrix | docs/quality/CAREEROS_TEST_COVERAGE_MATRIX.md (update section) |
| 5 | Roadmap | docs/quality/CAREEROS_PRODUCT_GAP_ROADMAP.md (status table) |
| 6 | CI configuration | .github/workflows/ci.yml |
| 7 | Browser acceptance suite | frontend/e2e/, frontend/playwright.config.ts |
| 8 | Synthetic seed tooling | backend/scripts/seed_e2e.py, backend/scripts/e2e_server.py, backend/app/integrations/fake_ai.py |
| 9 | Retention and deletion policy proposal | docs/privacy/retention-and-deletion-policy.md |
| 10 | Deployment and operations checklist | docs/deployment/enterprise-operations-checklist.md |
| 11 | This report | docs/quality/CAREEROS_ENGINEERING_COMPLETION_REPORT.md |

## Decisions that need the product owner

1. Retention and deletion policy (all periods, grace period, legal hold), then lifting the purge lock.
2. Production migration approval for `9d3b6f2a8c41` (three additive migrations), after backup.
3. Product defaults built here:
   - material fields are name and website;
   - retry: 3 retries with a 60 s cooldown;
   - export: 3 an hour;
   - organisation consent history for company admins only;
   - candidates see organisations, not staff names.
4. Production release: a separate, reviewed operation after CI passes and the migration backup and rollback plan are approved.
