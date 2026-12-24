# CareerOS source-code learning map

Every source file of v1.0, in the order to learn it: 303 files, 48,326 lines. Counted by a script on 2026-12-24, which also checked that no file is missing. **Bold numbers** are the lines of files with 400 or more: read those in parts, starting with the function the [programme](../programme.md) names.

What each folder is for is in the [codebase guide](../codebase-guide.md). You do not read every line. Each week has a few files to know well; the others you should be able to find, and say what they do in one sentence.

## Size of each week

| Week | Theme | Lines |
|---|---|---|
| 1 | The assembly | 426 |
| 2 | Plain Python | 1,693 |
| 3 | Objects, patterns and clean code | 1,672 |
| 4 | FastAPI and API design | 4,352 |
| 5 | Data | 3,896 |
| 6 | Transactions and concurrency | 1,608 |
| 7 | Identity, permissions and tenants | 6,507 |
| 8 | Work that survives failure | 1,751 |
| 9 | Application security and privacy | 1,386 |
| 10 | React and TypeScript | 5,327 |
| 11 | Frontend sessions, forms and large pages | 9,561 |
| 12 | Calling an AI | 3,500 |
| 13 | Retrieval and evaluation | 1,727 |
| 14 | Testing, delivery and operations | 4,920 |

Weeks 15 and 16 have no new files: system design and mock interviews use all of them.

## How to read a file you have never seen

1. Read the comment at the top and the names of the functions. Guess what it does.
2. Find who calls it: search for its name.
3. Read its test. Tests show the intended behaviour and the strange cases.
4. Only then read the code, from the public function inwards.
5. Close it and explain it aloud in one minute.

## The files

### Week 1: The assembly

| Why together | Files |
|---|---|
| How the application is put together | `backend/app/`: `main.py`, `serve.py` |
| The frontend's entrance | `frontend/src/`: `main.tsx`, `App.tsx` |

### Week 2: Plain Python

| Why together | Files |
|---|---|
| Rules with no web or database: the best place to learn Python | `backend/app/services/matching/`: `score_calculator.py`, `skill_normalisation.py`, `skill_matcher.py`, `experience_matcher.py`, `qualification_parser.py`, `qualification_matcher.py` |
| Data classes, closures, `deque`, threads | `backend/app/core/`: `alerts.py` **500**, `cancellation.py` |

### Week 3: Objects, patterns and clean code

| Why together | Files |
|---|---|
| Combining the matchers into one explained result | `backend/app/services/matching/`: `explainable.py` **477**, `match_engine.py`, `match_service.py` |
| An error hierarchy | `backend/app/core/`: `errors.py` |
| Text for people, kept apart from sending | `backend/app/services/`: `email_templates.py`, `email.py` |

### Week 4: FastAPI and API design

| Why together | Files |
|---|---|
| What surrounds every request | `backend/app/core/`: `request_context.py`, `body_limit.py`, `security_headers.py`, `unusable_text.py`, `logging_config.py` |
| Settings that refuse to be wrong | `backend/app/core/`: `config.py` **577**, `release_controls.py` |
| Smaller route modules first | `backend/app/api/`: `public_config.py`, `workspace.py`, `career.py`, `jobs.py`, `candidate_job_matches.py`, `application_tracking.py` |
| Then the large ones | `backend/app/api/`: `candidates.py` **735**, `job_descriptions.py` **455** |
| Shapes in and out | `backend/app/schemas/`: `account.py`, `application_generation.py`, `application_tracking.py`, `assistant.py`, `auth.py`, `candidate.py`, `candidate_access.py`, `candidate_job_match.py`, `career.py`, `consent_history.py`, `cv_document.py`, `cv_extraction.py`, `interview_preparation.py`, `invitations.py`, `job_application.py`, `job_description.py`, `organization_profile.py`, `platform_admin.py`, `profile_details.py` |

### Week 5: Data

| Why together | Files |
|---|---|
| Connection, session, base class | `backend/app/core/`: `database.py`, `database_test.py` |
| All tables | `backend/app/models/`: `__init__.py`, `account_deletion_request.py`, `ai_spend_event.py`, `ai_usage_event.py`, `application_tracking_event.py`, `audit_event.py`, `audit_guards.py`, `candidate.py`, `candidate_access_audit_event.py`, `candidate_job_match.py`, `candidate_organization_access.py`, `cv_document.py`, `document_chunk.py`, `email_outbox.py`, `email_verification_token.py`, `extraction_attempt.py`, `interview_preparation.py`, `job_application.py`, `job_application_approval.py`, `job_application_event.py`, `job_description.py`, `legal_hold.py`, `login_attempt.py`, `organization.py`, `organization_invitation.py`, `organization_membership.py`, `organization_profile_change.py`, `password_reset_token.py`, `rate_limit_event.py`, `refresh_token.py`, `refresh_token_family.py`, `registration_attempt.py`, `saved_job.py`, `user.py`, `user_preference.py`, `user_role.py`, `vector_type.py` |
| Reading a lot with few queries | `backend/app/services/career/`: `__init__.py`, `insights.py` **811**, `interview.py`, `profile.py`, `tracking.py` |

### Week 6: Transactions and concurrency

| Why together | Files |
|---|---|
| The application state machine: create, edit, approve | `backend/app/api/`: `job_applications.py`<br>`backend/app/services/job_application/`: `service.py` **529**, `snapshots.py`, `editing.py`, `approval.py`, `review.py`, `contact_details.py` |

### Week 7: Identity, permissions and tenants

| Why together | Files |
|---|---|
| Who are you, may you | `backend/app/api/dependencies/`: `auth.py`, `authorization.py` |
| Sign-in, sessions, reset | `backend/app/api/`: `auth.py` **792**<br>`backend/app/services/auth/`: `company_registration.py`, `devices.py`, `email_verification.py`, `login.py`, `login_throttle.py`, `password.py`, `password_policy.py`, `password_reset.py`, `rate_limits.py`, `refresh.py` **558**, `registration.py`, `registration_throttle.py`, `token.py` |
| Organisations and their members | `backend/app/api/`: `organization_insights.py`, `organization_members.py`, `organization_profile.py`, `invitations.py`<br>`backend/app/services/organizations/`: `invitations.py` **488**, `notifications.py`, `profile.py` |
| Consent | `backend/app/api/`: `candidate_access.py`<br>`backend/app/services/`: `candidate_access_service.py` **474**, `consent_history.py` |
| Administration | `backend/app/api/`: `admin.py` **474**<br>`backend/app/services/`: `platform_admin.py` |

### Week 8: Work that survives failure

| Why together | Files |
|---|---|
| Claims, recovery, retry | `backend/app/services/processing/`: `claims.py`, `history.py`, `recovery.py` **592**, `retry.py` |
| Their two users | `backend/app/services/cv/`: `processing.py`<br>`backend/app/services/job_description/`: `processing.py` |
| Email that is not lost | `backend/app/services/`: `email_outbox.py` |
| Watching the process | `backend/app/core/`: `ops_watch.py` |

### Week 9: Application security and privacy

| Why together | Files |
|---|---|
| Hostile files | `backend/app/services/cv/`: `file_service.py`, `text_extractor.py` |
| Whose request is this | `backend/app/core/`: `client_ip.py` |
| A person's rights, and the record of what was done | `backend/app/api/`: `account.py`<br>`backend/app/services/`: `account_deletion.py`, `account_export.py`, `legal_hold.py`, `audit.py` |

### Week 10: React and TypeScript

| Why together | Files |
|---|---|
| Building blocks | `frontend/src/components/ui/`: `Charts.tsx`, `Icon.tsx`, `primitives.tsx`, `toast-context.ts`, `ToastProvider.tsx`<br>`frontend/src/types/`: `application.ts`, `auth.ts`, `candidate.ts`, `career.ts`, `cv.ts`, `job.ts`<br>`frontend/src/lib/`: `format.ts`, `useAsync.ts`<br>`frontend/src/`: `vite-env.d.ts` |
| One page completely, then its neighbours | `frontend/src/pages/`: `JobsPage.tsx`, `JobDetailPage.tsx`, `DashboardPage.tsx`, `AnalyticsPage.tsx`, `SkillGapPage.tsx`, `NotificationsPage.tsx`, `InterviewsPage.tsx`, `InterviewDetailPage.tsx`, `ProfilePage.tsx` **645**<br>`frontend/src/lib/`: `useJobActions.ts`, `careerApi.ts`<br>`frontend/src/components/jobs/`: `JobMatchResults.tsx` **744** |
| The frame and navigation | `frontend/src/components/layout/`: `AppShell.tsx`, `AuthLayout.tsx`, `RoleGate.tsx`<br>`frontend/src/lib/`: `navigation.ts`, `roles.ts`<br>`frontend/src/context/`: `workspace-context.ts` |

### Week 11: Frontend sessions, forms and large pages

| Why together | Files |
|---|---|
| The session across tabs | `frontend/src/lib/`: `api.ts`, `session.ts` **400**, `redirect.ts`, `signInError.ts`, `sessions.ts`<br>`frontend/src/context/`: `AuthContext.tsx`, `auth-context.ts`, `useAuth.ts` |
| Forms | `frontend/src/pages/`: `LoginPage.tsx`, `RegisterPage.tsx`, `CandidateRegisterPage.tsx`, `OrganisationRegisterPage.tsx`, `ForgotPasswordPage.tsx`, `ResetPasswordPage.tsx`, `VerifyEmailPage.tsx`, `InvitationAcceptPage.tsx`<br>`frontend/src/lib/`: `registration.ts`, `invitations.ts`<br>`frontend/src/components/auth/`: `RegistrationSent.tsx` |
| The largest screens | `frontend/src/pages/`: `CVPage.tsx` **403**, `CVReviewForm.tsx` **626**, `ApplicationDetailPage.tsx` **1064**, `ApplicationsPage.tsx`<br>`frontend/src/components/applications/`: `ApplicationApproval.tsx`, `ApplicationContentView.tsx`, `ApplicationEditor.tsx`, `ApplicationHistory.tsx`, `ApplicationTracking.tsx`<br>`frontend/src/lib/`: `applicationLabels.ts`, `applicationReview.ts`, `applicationsApi.ts`, `extractionRetry.ts`<br>`frontend/src/components/processing/`: `ExtractionRetry.tsx` |
| Settings, employers and administrators | `frontend/src/pages/`: `SettingsPage.tsx` **400**, `SharingPage.tsx`, `EmployerCandidatesPage.tsx`, `EmployerHome.tsx`, `EmployerJobsPage.tsx`, `TeamPage.tsx`, `OrganisationProfilePage.tsx`<br>`frontend/src/lib/`: `accountApi.ts`, `publicConfig.ts`, `adminApi.ts`, `consentApi.ts`, `consentHistory.ts`, `employerJobs.ts`, `teamApi.ts`, `organizationProfile.ts`<br>`frontend/src/pages/admin/`: `AdminAuditPage.tsx`, `AdminOrganisationsPage.tsx`, `AdminOverviewPage.tsx`, `AdminUsersPage.tsx`, `ConfirmActionModal.tsx`, `ProfileChangeReview.tsx`<br>`frontend/src/components/consent/`: `ConsentHistory.tsx` |

### Week 12: Calling an AI

| Why together | Files |
|---|---|
| The only way out to OpenAI | `backend/app/integrations/`: `__init__.py`, `openai_client.py` **973**, `ai_budget.py`, `fake_ai.py`<br>`backend/app/services/`: `ai_usage.py` |
| Documents are data, not instructions | `backend/app/services/`: `ai_safety.py`<br>`backend/app/services/cv/`: `ai_extractor.py`<br>`backend/app/services/job_description/`: `ai_extractor.py`<br>`frontend/src/components/ai/`: `ExtractionReviewNote.tsx`<br>`frontend/src/lib/`: `extractionReview.ts` |
| Drafting, and checking the draft | `backend/app/services/job_application/`: `ai_generator.py`, `generation.py` **978**, `evidence.py` |

### Week 13: Retrieval and evaluation

| Why together | Files |
|---|---|
| From document to grounded answer | `backend/app/services/rag/`: `__init__.py`, `answering.py`, `chunking.py`, `embedder.py`, `evidence.py`, `indexing.py`, `labels.py`, `retrieval.py`<br>`backend/app/integrations/`: `embeddings.py`<br>`backend/app/api/`: `assistant.py`, `interview_preparations.py`<br>`frontend/src/pages/`: `AssistantPage.tsx`<br>`frontend/src/lib/`: `assistantApi.ts`<br>`frontend/src/components/rag/`: `EvidenceList.tsx` |
| Measuring quality | `backend/evals/`: `__init__.py`, `criteria.py`, `metrics.py`, `offline.py`, `pipeline.py`, `run.py` |

### Week 14: Testing, delivery and operations

| Why together | Files |
|---|---|
| Operator commands | `backend/scripts/`: `ai_spend.py`, `check_openai_config.py`, `check_visitor_address.py`, `database_role.py`, `dev_invitation_link.py`, `dev_verification_link.py`, `e2e_server.py`, `grant_platform_admin.py`, `load_app.py`, `load_probe.py`, `load_test.py` **484**, `platform_admin_provisioning.py`, `purge_deleted_accounts.py`, `rag_evaluate.py`, `recover_processing.py`, `recovery_app.py`, `recovery_rehearsal.py` **460**, `release_migrate.py`, `revoke_platform_admin.py`, `seed_demo.py`, `seed_e2e.py`, `send_test_alert.py`, `smoke_check.py`, `transfer_company_admin.py`, `update_company_admin_email.py`, `verify_restore.py` |
| Browser journeys | `frontend/e2e/`: `account.spec.ts`, `consent.spec.ts`, `cv-retry.spec.ts`, `deletion.spec.ts`, `helpers.ts`, `jobs.spec.ts`, `organisation.spec.ts`, `responsive.spec.ts`, `sessions.spec.ts`, `smoke.spec.ts` |

## Tests and everything else

| What | Where | When |
|---|---|---|
| Backend tests: 149 files, of which 29 need PostgreSQL | `backend/tests` | Every week, beside the code they test; as a subject in week 14 |
| Frontend tests: 32 files, and their helpers | `frontend/src`, `frontend/src/test` | Weeks 10, 11 and 14 |
| Database changes: 34 files | `backend/migrations/versions` | Week 5 |
| AI test data | `backend/evals/datasets` | Week 13 |
| Image, start-up, hosting | `Dockerfile`, `fly.toml`, `deploy` | Week 14 |
| CI | `.github/workflows/ci.yml` | Week 14 |
