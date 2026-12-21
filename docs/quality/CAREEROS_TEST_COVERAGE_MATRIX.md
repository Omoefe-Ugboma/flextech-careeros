# CareerOS test coverage matrix

Every implemented feature mapped to the tests that exercise it, with the results of the runs made for this audit on 2026-12-21 (branch `rebuild-v2`, `69f4741`), and the production acceptance result. Test kinds: **Unit/API** = pytest on SQLite with the FastAPI test client; **PG** = pytest against PostgreSQL 16 + pgvector (`careeros_rebuild_test`); **FE** = Vitest logic tests (node, no DOM); **Live** = real OpenAI, opt-in; **Prod** = acceptance against `https://fextechcareeros.com`. AI calls in Unit/API and PG tests use fake clients and are not counted as provider integration tests.

## Update 2026-12-21: enterprise completion programme (commits `2c5c850` to `8cdf718`, not deployed)

| Suite | Result |
|---|---|
| Backend on SQLite | **2184 passed, 0 failed, 177 skipped** (172 opt-in PostgreSQL + 5 opt-in live-provider tests); keys empty |
| Backend on PostgreSQL | **172 passed, 0 failed** (PostgreSQL 16 + pgvector, `careeros_rebuild_test`; includes the 3 new migration round trips and the schema-drift check) |
| Ruff lint and format | clean (309 files) |
| Frontend Vitest | **324 passed of 324** in 26 files |
| Frontend ESLint, `tsc -b`, build | clean |
| Playwright (synthetic `_e2e` stack) | **33 passed of 33**: 13 desktop journeys, 16 responsive (4 roles × 1440/768/430/375), 4 role-access |
| Role matrix | 113 passed (110 routes) |

The rows below supersede the ones further down for O07, O10, N01, N03, N05 and N06.

| ID | Feature | Status | Unit/API and PG tests (result) | FE tests | Browser (Playwright) | Missing test |
|---|---|---|---|---|---|---|
| O07 | Job editing | IMPLEMENTED AND TESTED | `test_job_descriptions.py` 25 passed | `employerJobs.test.ts` 17/17<br>`EmployerJobsEdit.test.tsx` 5/5 | `jobs.spec.ts`: edit/re-extract/publish/re-edit; cross-organisation isolation | Audit events for edit and publish (not built) |
| O10 | Consent audit trail and history | IMPLEMENTED AND TESTED | `test_consent_history.py` 18 passed<br>`test_consent_history_postgres.py` 2 passed | `ConsentHistory.test.tsx` 7/7 | `consent.spec.ts`: each audience's history | — |
| C17 | Personal data export | IMPLEMENTED AND TESTED | `test_account_export.py` 8 passed | `SettingsExport.test.tsx` 3/3 | `account.spec.ts`: candidate and recruiter ZIPs | — |
| C18 | Staged account deletion | IMPLEMENTED AND TESTED (purge locked) | `test_account_deletion.py` 15 passed<br>`test_account_deletion_postgres.py` 3 passed | `SettingsDeletion.test.tsx` 5/5 | `deletion.spec.ts`: request, sign-out, cancel; wrong password; sole admin refused | Purge in a deployed environment (locked by policy) |
| N03 | Organisation profile editing | IMPLEMENTED AND TESTED | `test_organization_profile.py` 25 passed<br>`test_organization_profile_postgres.py` 3 passed | `OrganisationProfile.test.tsx` 8/8 | `organisation.spec.ts`: edit, review, approve, propagation; recruiter read-only | — |
| N05 | Retry failed extraction | IMPLEMENTED AND TESTED | `test_extraction_retry.py` 26 passed<br>`test_extraction_retry_postgres.py` 3 passed (8-thread claim race) | `ExtractionRetry.test.tsx` 8/8 | `jobs.spec.ts`: failed job retried successfully | CV retry in the browser |
| X11 | CI and browser acceptance | IMPLEMENTED AND TESTED (locally) | `test_e2e_tooling.py` 10 passed<br>`test_fake_ai.py` 14 passed | `App.routes.test.tsx` 19/19<br>`LoginPage.test.tsx` 6/6 | 33/33 | First run on GitHub Actions |
| T2 | Page rendering tests | Partly closed | — | 8 page and component files | `responsive.spec.ts` | Pages not yet covered: Profile, Skills, Assistant, Applications, Interviews, Analytics |

Still without automated coverage:
- O04 transfer and email-change scripts;
- production email receipt (T4);
- the live OpenAI path (opt-in, billable).

## Suite results (original audit, 2026-12-21 morning)

| Suite | Result |
|---|---|
| Backend on SQLite (`pytest`) | 2050 passed, **1 failed**, 166 skipped (the 161 PostgreSQL tests and 5 opt-in live tests). Run with `OPENAI_API_KEY` empty so nothing could reach a provider. The failure, `test_rag.py::test_each_question_is_counted_and_limited`, depends on a key being configured (defect D1); rerun with the normal environment, `test_rag.py` passes 25/25. |
| Backend on PostgreSQL (`pytest -m postgres`) | 161 passed, 0 failed (PostgreSQL 16 with pgvector 1.0.0, local `careeros_rebuild_test`) |
| Frontend Vitest | 259 passed of 259 in 18 files |
| Live provider (`RUN_LIVE_AI=1`) | not run for this audit; last run 2026-12-20: 5 passed |
| Production acceptance (API, from the machine) | 2026-12-20/21: 79 passed, 0 failed, 4 informational |
| Production acceptance (browser, 1440/768/430/375) | 2026-12-20/21: 66 passed, 0 failed |

## Feature to test mapping

| ID | Feature | Status | Unit/API and PG tests (result) | FE tests | Prod | Missing test |
|---|---|---|---|---|---|---|
| A01 | Candidate registration | IMPLEMENTED AND TESTED | `test_auth_registration.py` 14 passed<br>`test_registration_journeys.py` 42 passed<br>`test_registration_postgres.py` 2 passed<br>`test_email_delivery_flows.py` 8 passed | `lib/registration.test.ts` 27/27 | PASS 2026-12-20/21 (201, unverified sign-in refused) | Browser E2E automation (T1) |
| A02 | Email verification and resend | IMPLEMENTED AND TESTED | `test_auth_email_verification.py` 12 passed<br>`test_email_delivery_flows.py` 8 passed<br>`test_dev_verification_link.py` 42 passed<br>`test_dev_verification_link_postgres.py` 4 passed | — | PASS: resend 200, forged token refused in browser; link from a real email BLOCKED (T4) | Real emailed link in prod (T4) |
| A03 | Sign-in with brute-force protection | IMPLEMENTED AND TESTED | `test_auth_login.py` 5 passed<br>`test_login_throttle.py` 15 passed<br>`test_login_throttle_postgres.py` 2 passed<br>`test_auth_api.py` 55 passed | `lib/signInError.test.ts` 5/5 | PASS (sign-in, wrong password generic message); lockout not triggered in production (T8) | Browser E2E automation (T1) |
| A04 | Sessions: access and refresh tokens | IMPLEMENTED AND TESTED | `test_auth_tokens.py` 5 passed<br>`test_auth_refresh.py` 8 passed<br>`test_refresh_families.py` 26 passed<br>`test_refresh_families_postgres.py` 26 passed<br>`test_refresh_protocol.py` 55 passed<br>`test_token_forgery.py` 16 passed<br>`test_auth_dependency.py` 4 passed | `lib/session.test.ts` 28/28<br>`lib/session.crosstab.test.ts` 14/14<br>`lib/api.test.ts` 9/9 | PASS (sign-in, /auth/me, sign-out 204) | Session list (feature missing) |
| A05 | Password reset | IMPLEMENTED AND TESTED | `test_password_reset.py` 13 passed<br>`test_email.py` 19 passed | — | PASS: request 200, forged token refused (API and browser); real emailed link BLOCKED (T4) | Real emailed link in prod (T4) |
| A06 | Password change | IMPLEMENTED AND TESTED | `test_auth_api.py` 55 passed<br>`test_change_password_postgres.py` 2 passed<br>`test_password_policy.py` 35 passed | — | NOT TESTED in production | Prod check of password change |
| A07 | Organisation registration | IMPLEMENTED AND TESTED | `test_registration_journeys.py` 42 passed<br>`test_auth_registration.py` 14 passed<br>`test_four_role_journeys.py` 1 passed | — | PASS (201, organisation unverified) | Browser E2E automation (T1) |
| A08 | Duplicate-registration notice | IMPLEMENTED AND TESTED | `test_registration_journeys.py` 42 passed<br>`test_email.py` 19 passed | — | PASS (re-registration created no account) | Browser E2E automation (T1) |
| A09 | Workspace and role navigation | IMPLEMENTED AND TESTED | `test_workspace.py` 4 passed<br>`test_frontend_contract.py` 8 passed | `routes.test.ts` 28/28<br>`lib/navigation.test.ts` 10/10<br>`lib/roles.test.ts` 11/11<br>`lib/redirect.test.ts` 30/30 | PASS: protected routes redirect to sign-in at 4 widths | Browser E2E automation (T1) |
| A10 | Server-side authorisation policy | IMPLEMENTED AND TESTED | `test_authorization.py` 9 passed<br>`test_authorization_policy.py` 17 passed<br>`test_role_matrix.py` 96 passed<br>`test_token_forgery.py` 16 passed | — | PASS: 403 for candidate and company admin on admin API, 403 cross-organisation, 401 without token | Browser E2E automation (T1) |
| P01 | Platform-admin provisioning | IMPLEMENTED AND TESTED | `test_platform_admin.py` 62 passed<br>`test_platform_admin_postgres.py` 2 passed | — | BLOCKED: no platform admin exists in production (needs a verified account to promote) | Prod grant (no verified admin account) |
| P02 | Organisation review | IMPLEMENTED AND TESTED | `test_admin_organizations.py` 6 passed<br>`test_platform_admin.py` 62 passed<br>`test_four_role_journeys.py` 1 passed | `lib/adminApi.test.ts` 11/11 | BLOCKED in production (T5); local browser run passed 2026-12-20 | Prod admin screens (T5) |
| P03 | User administration | IMPLEMENTED AND TESTED | `test_platform_admin.py` 62 passed<br>`test_four_role_journeys.py` 1 passed | `lib/adminApi.test.ts` 11/11 | BLOCKED in production (T5) | Prod admin screens (T5) |
| P04 | Audit log | IMPLEMENTED AND TESTED | `test_audit_integrity.py` 32 passed<br>`test_audit_integrity_postgres.py` 55 passed<br>`test_invitations_postgres.py` 5 passed<br>`test_platform_admin.py` 62 passed | — | Audit rows written in production (invitation events); screen BLOCKED (T5) | Prod audit screen (T5) |
| P05 | Platform metrics | IMPLEMENTED AND TESTED | `test_platform_admin.py` 62 passed<br>`test_consent_and_insights.py` 13 passed | — | BLOCKED in production (T5); refusal for other roles PASS | Prod metrics screen (T5) |
| O01 | Organisation dashboard and insights | IMPLEMENTED AND TESTED | `test_consent_and_insights.py` 13 passed<br>`test_role_matrix.py` 96 passed | — | PASS (200 member, 403 non-member and candidate) | Browser E2E automation (T1) |
| O02 | Recruiter invitations | IMPLEMENTED AND TESTED | `test_invitations.py` 38 passed<br>`test_invitations_postgres.py` 5 passed<br>`test_dev_invitation_link.py` 34 passed<br>`test_dev_invitation_link_postgres.py` 3 passed<br>`test_four_role_journeys.py` 1 passed | `lib/invitations.test.ts` 11/11<br>`lib/teamApi.test.ts` 12/12 | Send and revoke PASS; forged token refused; acceptance from the real email BLOCKED (T4) | Accept from the real email in prod (T4) |
| O03 | Team membership | IMPLEMENTED AND TESTED | `test_invitations.py` 38 passed<br>`test_four_role_journeys.py` 1 passed | `lib/teamApi.test.ts` 12/12 | NOT TESTED in production | Browser E2E automation (T1) |
| O04 | Company-admin transfer and email change | IMPLEMENTED BUT NOT FULLY TESTED | — | — | NOT TESTED | Any automated test |
| O05 | Job creation with AI extraction | IMPLEMENTED AND TESTED | `test_job_descriptions.py` 25 passed<br>`test_processing.py` 18 passed<br>`test_processing_postgres.py` 7 passed<br>`test_openai_safety.py` 78 passed | `lib/employerJobs.test.ts` 13/13 | PASS: processed in 1.8 s with gpt-6-luna | Browser E2E automation (T1) |
| O06 | Job publish and archive | IMPLEMENTED AND TESTED | `test_job_descriptions.py` 25 passed<br>`test_jobs.py` 6 passed | `lib/employerJobs.test.ts` 13/13 | PASS | Browser E2E automation (T1) |
| O07 | Job editing | PARTIALLY IMPLEMENTED | `test_job_descriptions.py` 25 passed | — | API PASS (edit draft, other organisation refused) | UI test (no UI) |
| O08 | Candidate access requests | IMPLEMENTED AND TESTED | `test_candidate_access.py` 23 passed<br>`test_consent_and_insights.py` 13 passed | `lib/consentApi.test.ts` 10/10 | PASS (202 by email) | Browser E2E automation (T1) |
| O09 | Consented candidate profile and CVs | IMPLEMENTED AND TESTED | `test_candidate_access.py` 23 passed<br>`test_consent_and_insights.py` 13 passed<br>`test_role_matrix.py` 96 passed | — | PASS (404 before consent and after revocation, 200 while granted) | Browser E2E automation (T1) |
| O10 | Consent audit trail | PARTIALLY IMPLEMENTED | `test_candidate_access.py` 23 passed<br>`test_consent_and_insights.py` 13 passed | — | PASS (rows written) | Read path (no route) |
| C01 | Candidate profile and details | IMPLEMENTED AND TESTED | `test_candidates.py` 17 passed<br>`test_career_workspace.py` 37 passed | `lib/careerApi.test.ts` 6/6 | PASS | Browser E2E automation (T1) |
| C02 | Profile completeness | IMPLEMENTED AND TESTED | `test_career_workspace.py` 37 passed | — | PASS (200) | Browser E2E automation (T1) |
| C03 | CV upload and text extraction | IMPLEMENTED AND TESTED | `test_candidates.py` 17 passed<br>`test_cv_parse_limits.py` 15 passed<br>`test_processing.py` 18 passed<br>`test_processing_postgres.py` 7 passed | — | PASS (PDF accepted; .exe refused 400; cross-candidate refused) | Browser E2E automation (T1) |
| C04 | CV AI extraction | IMPLEMENTED AND TESTED | `test_cv_extraction.py` 1 passed<br>`test_cv_extraction_schema.py` 10 passed<br>`test_processing.py` 18 passed<br>`test_ai_failure_logging.py` 24 passed | — | PASS: processed in 4.1 s, skills correct | Browser E2E automation (T1) |
| C05 | CV review and approval | IMPLEMENTED AND TESTED | `test_cv_approval.py` 21 passed<br>`test_audit_integrity.py` 32 passed | — | NOT TESTED in production (demo CV already approved); local browser PASS | Prod approval of a new CV |
| C06 | Active CV, download and deletion | IMPLEMENTED AND TESTED | `test_candidates.py` 17 passed<br>`test_career_workspace.py` 37 passed<br>`test_rag.py` 24 passed, 1 failed | — | PASS (delete 204, no chunks left) | Browser E2E automation (T1) |
| C07 | Processing claims and crash recovery | IMPLEMENTED AND TESTED | `test_recovery.py` 53 passed<br>`test_recovery_postgres.py` 12 passed<br>`test_application_recovery.py` 12 passed<br>`test_application_finalisation_postgres.py` 5 passed<br>`test_application_deadline_overlap.py` 10 passed | — | Recovery thread starts in production (log) | Browser E2E automation (T1) |
| C08 | Job discovery, search and saved jobs | IMPLEMENTED AND TESTED | `test_jobs.py` 6 passed<br>`test_career_workspace.py` 37 passed<br>`test_smoke_check.py` 24 passed | — | PASS (list, detail of published job) | Prod search filters and saving |
| C09 | Matching and match explanations | IMPLEMENTED AND TESTED | `test_match_engine.py` 24 passed<br>`test_match_service.py` 16 passed<br>`test_candidate_job_matches.py` 5 passed<br>`test_skill_matcher.py` 13 passed<br>`test_skill_normalisation.py` 39 passed<br>`test_experience_matcher.py` 39 passed<br>`test_qualification_matcher.py` 96 passed<br>`test_qualification_parser.py` 49 passed<br>`test_score_calculator.py` 13 passed | — | NOT TESTED in production | Prod match run |
| C10 | Weighted skill gap | IMPLEMENTED AND TESTED | `test_career_workspace.py` 37 passed | — | NOT TESTED in production | Prod skill gap |
| C11 | Application drafts (AI) | IMPLEMENTED AND TESTED | `test_job_applications.py` 51 passed<br>`test_job_applications_postgres.py` 25 passed<br>`test_application_generation.py` 40 passed<br>`test_application_editing.py` 71 passed<br>`test_application_approval.py` 72 passed<br>`test_application_evidence.py` 77 passed<br>`test_application_evidence_sources.py` 55 passed<br>`test_application_ai_input.py` 50 passed | `lib/applicationsApi.test.ts` 6/6 | PASS: draft created, generated in 3.2 s, stayed draft, withdrawn | Browser E2E automation (T1) |
| C12 | Application tracking | IMPLEMENTED AND TESTED | `test_career_workspace.py` 37 passed | — | NOT TESTED in production | Prod tracking |
| C13 | Interview preparation (AI) | IMPLEMENTED AND TESTED | `test_career_workspace.py` 37 passed | — | PASS: generated in 5.6 s, deleted | Browser E2E automation (T1) |
| C14 | Dashboard, analytics and activity | IMPLEMENTED AND TESTED | `test_career_workspace.py` 37 passed | `lib/format.test.ts` 20/20 | PASS (analytics 200) | Browser E2E automation (T1) |
| C15 | In-app notifications and preferences | IMPLEMENTED AND TESTED | `test_career_workspace.py` 37 passed | — | PASS (200) | Browser E2E automation (T1) |
| C16 | Profile sharing (consent) | IMPLEMENTED AND TESTED | `test_candidate_access.py` 23 passed<br>`test_consent_and_insights.py` 13 passed | `lib/consentApi.test.ts` 10/10 | PASS (grant, revoke, access ends) | Browser E2E automation (T1) |
| R01 | OpenAI client safety | IMPLEMENTED AND TESTED | `test_openai_client.py` 13 passed<br>`test_openai_safety.py` 78 passed<br>`test_openai_corrections.py` 55 passed<br>`test_ai_deadline.py` 24 passed<br>`test_ai_failure_logging.py` 24 passed<br>`test_config.py` 14 passed | — | PASS (real gpt-6-luna calls returned 200) | Live tests run only on demand (T6) |
| R02 | AI usage limits and accounting | IMPLEMENTED AND TESTED | `test_ai_usage_limits.py` 13 passed<br>`test_ai_usage_postgres.py` 3 passed | — | PASS (9 and 11 usage rows recorded) | Browser E2E automation (T1) |
| R03 | RAG indexing and retrieval (pgvector) | IMPLEMENTED AND TESTED | `test_rag.py` 24 passed, 1 failed<br>`test_rag_postgres.py` 6 passed<br>`test_rag_live.py` 0 passed (5 live tests skipped: opt-in) | — | PASS: 12 CV and 8 job chunks, 1536 dimensions in Neon | Browser E2E automation (T1) |
| R04 | Ask my CV | IMPLEMENTED AND TESTED | `test_rag.py` 24 passed, 1 failed<br>`test_rag_live.py` 0 passed (5 live tests skipped: opt-in) | `lib/assistantApi.test.ts` 8/8 | PASS: grounded with source; unanswerable declined; extra field refused | Browser E2E automation (T1) |
| R05 | CV evidence for a job | IMPLEMENTED AND TESTED | `test_rag.py` 24 passed, 1 failed<br>`test_rag_postgres.py` 6 passed | — | PASS: 6 of 6 requirements | Browser E2E automation (T1) |
| R06 | Organisation compares a consented CV with its job | IMPLEMENTED AND TESTED | `test_rag.py` 24 passed, 1 failed<br>`test_role_matrix.py` 96 passed | — | PASS (200 with consent) | Browser E2E automation (T1) |
| R07 | RAG evaluation | IMPLEMENTED AND TESTED | `test_rag.py` 24 passed, 1 failed | — | Live run 2026-12-20: hit@6 1.0, evidence accuracy 0.875 | Browser E2E automation (T1) |
| X01 | Transactional email (Resend) | BLOCKED BY AN EXTERNAL DEPENDENCY | `test_email.py` 19 passed<br>`test_email_delivery_flows.py` 8 passed | — | Resend accepted messages; delivery and links BLOCKED (T4) | Read a delivered email and follow its link (T4) |
| X02 | Error handling, request IDs and logging | IMPLEMENTED AND TESTED | `test_error_handling.py` 24 passed<br>`test_logging.py` 19 passed<br>`test_database_engine.py` 7 passed | — | PASS: no secrets or tokens in production logs | Browser E2E automation (T1) |
| X03 | Security headers, CORS, production docs off | IMPLEMENTED AND TESTED | `test_security_headers.py` 6 passed<br>`test_config.py` 14 passed | — | PASS (headers present, foreign origin refused) | Browser E2E automation (T1) |
| X04 | Single-origin serving | IMPLEMENTED AND TESTED | `test_serve.py` 3 passed | — | PASS (15 routes at 4 widths) | Browser E2E automation (T1) |
| X05 | Release migration gate | IMPLEMENTED AND TESTED | `test_release_migrate.py` 12 passed<br>`test_migration_career_workspace_backfill.py` 14 passed | — | PASS: v19 refused without approval in rehearsal, migrated with it | Browser E2E automation (T1) |
| X06 | Synthetic-data restriction | IMPLEMENTED AND TESTED | `test_seed_demo.py` 3 passed | — | PASS: banner on every page at 1440/768/430/375 | Browser E2E automation (T1) |
| X07 | Post-deploy smoke check | IMPLEMENTED AND TESTED | `test_smoke_check.py` 24 passed | — | Used in acceptance | Browser E2E automation (T1) |
| X08 | Development link tools | IMPLEMENTED AND TESTED | `test_dev_verification_link.py` 42 passed<br>`test_dev_verification_link_postgres.py` 4 passed<br>`test_dev_invitation_link.py` 34 passed<br>`test_dev_invitation_link_postgres.py` 3 passed | — | Not for production | Browser E2E automation (T1) |
| X09 | Database configuration safety | IMPLEMENTED AND TESTED | `test_database_url_whitespace.py` 19 passed<br>`test_database_engine.py` 7 passed<br>`test_config.py` 14 passed | — | PASS (production URL whitespace handled) | Browser E2E automation (T1) |
| X10 | Deployment (Fly, Neon, Docker) | IMPLEMENTED BUT NOT FULLY TESTED | — | — | PASS: v19 deployed and healthy | CI pipeline |

## Per-file results (backend)

| Test file | Passed | Failed | Notes |
|---|---|---|---|
| `test_admin_organizations.py` | 6 | 0 |  |
| `test_ai_deadline.py` | 24 | 0 |  |
| `test_ai_failure_logging.py` | 24 | 0 |  |
| `test_ai_usage_limits.py` | 13 | 0 |  |
| `test_ai_usage_postgres.py` | 3 | 0 | runs in the PostgreSQL suite |
| `test_application_ai_input.py` | 50 | 0 |  |
| `test_application_approval.py` | 72 | 0 |  |
| `test_application_deadline_overlap.py` | 10 | 0 |  |
| `test_application_editing.py` | 71 | 0 |  |
| `test_application_evidence.py` | 77 | 0 |  |
| `test_application_evidence_sources.py` | 55 | 0 |  |
| `test_application_finalisation_postgres.py` | 5 | 0 | runs in the PostgreSQL suite |
| `test_application_generation.py` | 40 | 0 |  |
| `test_application_recovery.py` | 12 | 0 |  |
| `test_audit_integrity.py` | 32 | 0 |  |
| `test_audit_integrity_postgres.py` | 55 | 0 | runs in the PostgreSQL suite |
| `test_auth_api.py` | 55 | 0 |  |
| `test_auth_dependency.py` | 4 | 0 |  |
| `test_auth_email_verification.py` | 12 | 0 |  |
| `test_auth_login.py` | 5 | 0 |  |
| `test_auth_password.py` | 4 | 0 |  |
| `test_auth_refresh.py` | 8 | 0 |  |
| `test_auth_registration.py` | 14 | 0 |  |
| `test_auth_tokens.py` | 5 | 0 |  |
| `test_authorization.py` | 9 | 0 |  |
| `test_authorization_policy.py` | 17 | 0 |  |
| `test_candidate_access.py` | 23 | 0 |  |
| `test_candidate_job_matches.py` | 5 | 0 |  |
| `test_candidates.py` | 17 | 0 |  |
| `test_career_workspace.py` | 37 | 0 |  |
| `test_change_password_postgres.py` | 2 | 0 | runs in the PostgreSQL suite |
| `test_config.py` | 14 | 0 |  |
| `test_consent_and_insights.py` | 13 | 0 |  |
| `test_cv_approval.py` | 21 | 0 |  |
| `test_cv_extraction.py` | 1 | 0 |  |
| `test_cv_extraction_schema.py` | 10 | 0 |  |
| `test_cv_parse_limits.py` | 15 | 0 |  |
| `test_database_engine.py` | 7 | 0 |  |
| `test_database_url_whitespace.py` | 19 | 0 |  |
| `test_dev_invitation_link.py` | 34 | 0 |  |
| `test_dev_invitation_link_postgres.py` | 3 | 0 | runs in the PostgreSQL suite |
| `test_dev_verification_link.py` | 42 | 0 |  |
| `test_dev_verification_link_postgres.py` | 4 | 0 | runs in the PostgreSQL suite |
| `test_email.py` | 19 | 0 |  |
| `test_email_delivery_flows.py` | 8 | 0 |  |
| `test_error_handling.py` | 24 | 0 |  |
| `test_experience_matcher.py` | 39 | 0 |  |
| `test_four_role_journeys.py` | 1 | 0 |  |
| `test_frontend_contract.py` | 8 | 0 |  |
| `test_invitations.py` | 38 | 0 |  |
| `test_invitations_postgres.py` | 5 | 0 | runs in the PostgreSQL suite |
| `test_job_applications.py` | 51 | 0 |  |
| `test_job_applications_postgres.py` | 25 | 0 | runs in the PostgreSQL suite |
| `test_job_descriptions.py` | 25 | 0 |  |
| `test_jobs.py` | 6 | 0 |  |
| `test_logging.py` | 19 | 0 |  |
| `test_login_throttle.py` | 15 | 0 |  |
| `test_login_throttle_postgres.py` | 2 | 0 | runs in the PostgreSQL suite |
| `test_match_engine.py` | 24 | 0 |  |
| `test_match_service.py` | 16 | 0 |  |
| `test_migration_career_workspace_backfill.py` | 14 | 0 |  |
| `test_openai_client.py` | 13 | 0 |  |
| `test_openai_corrections.py` | 55 | 0 |  |
| `test_openai_safety.py` | 78 | 0 |  |
| `test_password_policy.py` | 35 | 0 |  |
| `test_password_reset.py` | 13 | 0 |  |
| `test_pg_cleanup_checks.py` | 20 | 0 |  |
| `test_platform_admin.py` | 62 | 0 |  |
| `test_platform_admin_postgres.py` | 2 | 0 | runs in the PostgreSQL suite |
| `test_processing.py` | 18 | 0 |  |
| `test_processing_postgres.py` | 7 | 0 | runs in the PostgreSQL suite |
| `test_qualification_matcher.py` | 96 | 0 |  |
| `test_qualification_parser.py` | 49 | 0 |  |
| `test_rag.py` | 24 | 1 | 1 failure is defect D1 (environment-dependent test); 25/25 pass with the normal environment |
| `test_rag_live.py` | 0 | 0 | 5 live tests skipped (opt-in) |
| `test_rag_postgres.py` | 6 | 0 | runs in the PostgreSQL suite |
| `test_recovery.py` | 53 | 0 |  |
| `test_recovery_postgres.py` | 12 | 0 | runs in the PostgreSQL suite |
| `test_refresh_families.py` | 26 | 0 |  |
| `test_refresh_families_postgres.py` | 26 | 0 | runs in the PostgreSQL suite |
| `test_refresh_protocol.py` | 55 | 0 |  |
| `test_registration_journeys.py` | 42 | 0 |  |
| `test_registration_postgres.py` | 2 | 0 | runs in the PostgreSQL suite |
| `test_release_migrate.py` | 12 | 0 |  |
| `test_role_matrix.py` | 96 | 0 |  |
| `test_score_calculator.py` | 13 | 0 |  |
| `test_security_headers.py` | 6 | 0 |  |
| `test_seed_demo.py` | 3 | 0 |  |
| `test_serve.py` | 3 | 0 |  |
| `test_skill_matcher.py` | 13 | 0 |  |
| `test_skill_normalisation.py` | 39 | 0 |  |
| `test_smoke_check.py` | 24 | 0 |  |
| `test_token_forgery.py` | 16 | 0 |  |
| `test_workspace.py` | 4 | 0 |  |

## Per-file results (frontend)

| Test file | Passed |
|---|---|
| `lib/adminApi.test.ts` | 11 |
| `lib/api.test.ts` | 9 |
| `lib/applicationsApi.test.ts` | 6 |
| `lib/assistantApi.test.ts` | 8 |
| `lib/careerApi.test.ts` | 6 |
| `lib/consentApi.test.ts` | 10 |
| `lib/employerJobs.test.ts` | 13 |
| `lib/format.test.ts` | 20 |
| `lib/invitations.test.ts` | 11 |
| `lib/navigation.test.ts` | 10 |
| `lib/redirect.test.ts` | 30 |
| `lib/registration.test.ts` | 27 |
| `lib/roles.test.ts` | 11 |
| `lib/session.crosstab.test.ts` | 14 |
| `lib/session.test.ts` | 28 |
| `lib/signInError.test.ts` | 5 |
| `lib/teamApi.test.ts` | 12 |
| `routes.test.ts` | 28 |

## Features without automated coverage

- O04 company-admin transfer and email-change scripts (no tests).
- Every page component: no rendering tests (T2). Journeys were checked by hand in the browser on 2026-12-20 (local, full four-role run) and 2026-12-21 (production, public pages).
- Production email receipt and link-following (T4).
