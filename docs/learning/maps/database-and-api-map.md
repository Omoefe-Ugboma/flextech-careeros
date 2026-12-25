# CareerOS database and API map

Generated on 2026-12-24 from the v1.0 code. Tables and delete rules come from the SQLAlchemy models. The tables behind each route were **recorded while the backend tests ran**, not guessed.

## 1. The core tables

```mermaid
erDiagram
  users ||--o| candidates : "is"
  users ||--o{ user_roles : "has"
  users ||--o{ refresh_token_families : "signs in"
  refresh_token_families ||--o{ refresh_tokens : "rotates"
  users ||--o{ organization_memberships : "belongs"
  organizations ||--o{ organization_memberships : "has"
  organizations ||--o{ job_descriptions : "posts"
  candidates ||--o{ cv_documents : "uploads"
  candidates ||--o{ saved_jobs : "saves"
  job_descriptions ||--o{ saved_jobs : "saved as"
  cv_documents ||--o{ candidate_job_matches : "scored in"
  job_descriptions ||--o{ candidate_job_matches : "scored in"
  candidates ||--o{ job_applications : "prepares"
  job_descriptions ||--o{ job_applications : "for"
  job_applications ||--o{ job_application_approvals : "approved as"
  job_applications ||--o{ job_application_events : "history"
  candidates ||--o{ candidate_organization_access : "consents"
  organizations ||--o{ candidate_organization_access : "asks"
  cv_documents ||--o{ document_chunks : "indexed as"
  job_descriptions ||--o{ document_chunks : "indexed as"
```

## 2. All 34 tables

"Delete rule" is what the database does to this row when the row it points to is deleted. **CASCADE**: deleted too. **SET NULL**: kept, link removed. **RESTRICT**: the deletion is refused.

| Group | Table | Points to (delete rule) |
|---|---|---|
| Identity | `users` | – |
| | `user_roles`, `user_preferences` | user (CASCADE) |
| | `refresh_token_families` | user (CASCADE) |
| | `refresh_tokens` | user, family (CASCADE); parent token (SET NULL) |
| | `email_verification_tokens`, `password_reset_tokens` | user (CASCADE) |
| Organisations | `organizations` | – |
| | `organization_memberships` | user, organisation (CASCADE) |
| | `organization_invitations` | organisation (CASCADE); inviter, revoker, accepter (SET NULL) |
| | `organization_profile_changes` | organisation (CASCADE); requester, reviewer (SET NULL) |
| Candidates and jobs | `candidates` | user (SET NULL) |
| | `cv_documents` | candidate (CASCADE) |
| | `job_descriptions` | organisation (**RESTRICT**) |
| | `saved_jobs` | candidate, job (CASCADE) |
| | `candidate_job_matches` | candidate, CV, job (CASCADE) |
| | `extraction_attempts` | CV, job (CASCADE); requester (SET NULL) |
| | `document_chunks` | CV, job, candidate, organisation (CASCADE) |
| Applications | `job_applications` | candidate, CV (CASCADE); job (**RESTRICT**); current approval (SET NULL) |
| | `job_application_approvals` | application (CASCADE); actor (SET NULL) |
| | `job_application_events` | application, actor (SET NULL) |
| | `application_tracking_events` | application (CASCADE) |
| | `interview_preparations` | candidate, job (CASCADE); CV (SET NULL) |
| Consent and audit | `candidate_organization_access` | candidate, organisation (CASCADE); requester (**RESTRICT**) |
| | `candidate_access_audit_events` | candidate, organisation, actor (SET NULL) |
| | `audit_events` | none on purpose: history must outlive what it describes |
| | `account_deletion_requests` | user (SET NULL) |
| | `legal_holds` | user, placer, releaser (SET NULL) |
| Machinery | `email_outbox` | user, organisation (CASCADE) |
| | `ai_usage_events` | user (CASCADE) |
| | `ai_spend_events`, `rate_limit_events`, `login_attempts`, `registration_attempts` | none |

Production has two more: `alembic_version`, which records the schema version, and `playing_with_neon`, a sample made by Neon that CareerOS never uses.

**Three things to notice**

1. **24 foreign keys point to `users`.** Deleting a person touches most of the system, which is why deletion has its own service: `backend/app/services/account_deletion.py`.
2. **History uses SET NULL or no link; working data uses CASCADE.** The delete rule tells you what the business wants to keep.
3. **Some rules are partial unique indexes**: one active CV per candidate, one open application per job, one pending invitation. Find them with a search for `postgresql_where` in `backend/app/models`.

## 3. Every API route and its tables

How to read it:

- "Who" is what the route's dependency checks. **"Signed in" is rarely the whole rule:** ownership or membership is then checked in the handler or the query.
- Checks of the user, role and session are left out, because nearly every route does them. Where such a table is written, it is shown.
- The tests share one database session, which can answer a repeated read from memory. A read may therefore be missing; a write is not affected.

### `backend/app/api/account.py`

Frontend: `accountApi.ts`; `SettingsPage`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| GET `/account/export` | Signed in | `audit_events` | `ai_usage_events`, `application_tracking_events`, `candidate_access_audit_events`, `candidate_job_matches`, `candidate_organization_access`, `candidates`, `cv_documents`, `interview_preparations`, `job_application_approvals`, `job_application_events`, `job_applications`, `job_descriptions`, `organization_memberships`, `organizations`, `saved_jobs`, `user_preferences` |
| GET `/account/ai-usage` | Signed in | – | `ai_usage_events` |
| GET `/account/deletion` | Signed in | – | `account_deletion_requests`, `organization_memberships`, `organizations` |
| POST `/account/deletion` | Signed in | `account_deletion_requests`, `audit_events`, `refresh_token_families`, `refresh_tokens` | `organization_memberships`, `organizations` |
| DELETE `/account/deletion` | Signed in | `account_deletion_requests`, `audit_events` | `organization_memberships`, `organizations` |

### `backend/app/api/admin.py`

Frontend: `adminApi.ts`, `organizationProfile.ts`; `pages/admin`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| GET `/admin/organizations` | Platform admin | – | `organization_memberships`, `organizations` |
| POST `/admin/organizations/{organization_id}/approve` | Platform admin | `audit_events`, `email_outbox`, `organization_memberships`, `organizations` | – |
| POST `/admin/organizations/{organization_id}/reject` | Platform admin | `audit_events`, `email_outbox`, `organization_memberships`, `organizations` | – |
| POST `/admin/organizations/{organization_id}/suspend` | Platform admin | `audit_events`, `email_outbox`, `organizations` | `organization_memberships` |
| POST `/admin/organizations/{organization_id}/reactivate` | Platform admin | `audit_events`, `email_outbox`, `organizations` | `organization_memberships` |
| GET `/admin/users` | Platform admin | – | `legal_holds`, `organization_memberships`, `organizations` |
| GET `/admin/users/{user_id}` | Platform admin | – | `legal_holds`, `organization_memberships`, `organizations` |
| POST `/admin/users/{user_id}/suspend` | Platform admin | `audit_events`, `refresh_token_families`, `refresh_tokens`, `users` | `legal_holds`, `organization_memberships`, `organizations` |
| POST `/admin/users/{user_id}/reactivate` | Platform admin | `audit_events`, `users` | `legal_holds`, `organization_memberships`, `organizations` |
| GET `/admin/users/{user_id}/legal-hold` | Platform admin | – | `legal_holds` |
| POST `/admin/users/{user_id}/legal-hold` | Platform admin | `audit_events`, `legal_holds` | – |
| POST `/admin/users/{user_id}/legal-hold/release` | Platform admin | `audit_events`, `legal_holds` | – |
| GET `/admin/audit-events` | Platform admin | – | `audit_events`, `organizations` |
| GET `/admin/organization-profile-changes` | Platform admin | – | `organization_profile_changes`, `organizations` |
| POST `/admin/organization-profile-changes/{change_id}/approve` | Platform admin | `audit_events`, `job_descriptions`, `organization_profile_changes`, `organizations` | – |
| POST `/admin/organization-profile-changes/{change_id}/reject` | Platform admin | `audit_events`, `organization_profile_changes` | `organizations` |
| GET `/admin/consent-events` | Platform admin | – | `candidate_access_audit_events`, `organizations` |
| GET `/admin/metrics` | Platform admin | – | `audit_events`, `organization_invitations`, `organization_memberships`, `organizations` |

### `backend/app/api/application_tracking.py`

Frontend: `careerApi.ts`; `ApplicationTracking`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| GET `/job-applications/{application_id}/tracking` | Job seeker | – | `application_tracking_events`, `candidates`, `job_applications` |
| POST `/job-applications/{application_id}/tracking` | Job seeker | `application_tracking_events` | `candidates`, `job_applications` |
| POST `/job-applications/{application_id}/tracking/{event_id}/follow-up-done` | Job seeker | `application_tracking_events` | `candidates`, `job_applications` |

### `backend/app/api/assistant.py`

Frontend: `assistantApi.ts`; `AssistantPage`, `JobDetailPage`, `EmployerCandidatesPage`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| POST `/assistant/ask` | Job seeker | `ai_usage_events`, `document_chunks` | `candidates`, `cv_documents`, `job_descriptions` |
| GET `/jobs/{job_id}/evidence` | Job seeker | `ai_usage_events`, `document_chunks` | `candidates`, `cv_documents`, `job_descriptions` |
| GET `/candidate-access/candidates/{candidate_id}/evidence` | Company admin or Recruiter of the organisation | `ai_usage_events`, `candidate_access_audit_events`, `document_chunks` | `account_deletion_requests`, `candidate_organization_access`, `candidates`, `cv_documents`, `job_descriptions`, `organization_memberships`, `organizations` |

### `backend/app/api/auth.py`

Frontend: `session.ts`, `AuthContext.tsx`, `registration.ts`, `sessions.ts`, `careerApi.ts`; sign-in, registration and `SettingsPage`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| POST `/auth/register` | Anyone | `email_verification_tokens`, `rate_limit_events`, `registration_attempts`, `user_roles`, `users` | – |
| POST `/auth/register/company` | Anyone | `email_verification_tokens`, `organization_memberships`, `organizations`, `rate_limit_events`, `registration_attempts`, `users` | – |
| POST `/auth/verify-email` | Anyone | `email_outbox`, `email_verification_tokens`, `rate_limit_events`, `users` | `organization_memberships`, `organizations` |
| POST `/auth/resend-verification` | Anyone | `email_verification_tokens`, `rate_limit_events` | – |
| POST `/auth/forgot-password` | Anyone | `password_reset_tokens`, `rate_limit_events` | – |
| POST `/auth/reset-password` | Anyone | `password_reset_tokens`, `rate_limit_events`, `refresh_token_families`, `refresh_tokens`, `users` | – |
| POST `/auth/login` | Anyone | `login_attempts`, `rate_limit_events`, `refresh_token_families`, `refresh_tokens`, `users` | – |
| GET `/auth/me` | Signed in | – | – |
| POST `/auth/refresh` | Anyone | `refresh_token_families`, `refresh_tokens` | – |
| POST `/auth/logout` | Anyone | `refresh_token_families`, `refresh_tokens` | – |
| POST `/auth/change-password` | Signed in | `refresh_token_families`, `refresh_tokens`, `users` | – |
| GET `/auth/sessions` | Signed in | – | – |
| DELETE `/auth/sessions/{session_id}` | Signed in | `audit_events`, `refresh_token_families`, `refresh_tokens` | – |
| POST `/auth/sessions/revoke-others` | Signed in | `audit_events`, `refresh_token_families`, `refresh_tokens` | – |

### `backend/app/api/candidate_access.py`

Frontend: `consentApi.ts`; `SharingPage`, `EmployerCandidatesPage`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| POST `/candidate-access/requests` | Company admin or Recruiter of the organisation | `candidate_access_audit_events`, `candidate_organization_access`, `rate_limit_events` | `account_deletion_requests`, `candidates`, `organization_memberships`, `organizations` |
| GET `/candidate-access/requests/mine` | Signed in | – | `candidate_organization_access`, `candidates`, `organizations` |
| POST `/candidate-access/requests/by-email` | Company admin or Recruiter of the organisation | `candidate_access_audit_events`, `candidate_organization_access`, `rate_limit_events` | `account_deletion_requests`, `candidates`, `organization_memberships`, `organizations` |
| GET `/candidate-access/requests` | Company admin or Recruiter of the organisation | – | `account_deletion_requests`, `candidate_organization_access`, `candidates`, `organization_memberships`, `organizations` |
| PATCH `/candidate-access/requests/{access_request_id}/decision` | Signed in | `candidate_access_audit_events`, `candidate_organization_access` | `candidates` |
| GET `/candidate-access/candidates/{candidate_id}` | Company admin or Recruiter of the organisation | `candidate_access_audit_events` | `account_deletion_requests`, `candidate_organization_access`, `candidates`, `organization_memberships`, `organizations` |
| GET `/candidate-access/candidates/{candidate_id}/cvs` | Company admin or Recruiter of the organisation | `candidate_access_audit_events` | `account_deletion_requests`, `candidate_organization_access`, `candidates`, `cv_documents`, `organization_memberships`, `organizations` |
| GET `/candidate-access/history/mine` | Job seeker | – | `candidate_access_audit_events`, `candidates`, `organizations` |
| GET `/candidate-access/history` | Company admin of the organisation | – | `account_deletion_requests`, `candidate_access_audit_events`, `candidate_organization_access`, `candidates`, `organization_memberships`, `organizations` |

### `backend/app/api/candidate_job_matches.py`

Frontend: `useJobActions.ts`; `JobsPage`, `JobDetailPage`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| GET `/candidate-job-matches` | Job seeker | – | `candidate_job_matches`, `candidates` |
| POST `/candidate-job-matches` | Job seeker | `candidate_job_matches` | `candidates`, `cv_documents` |

### `backend/app/api/candidates.py`

Frontend: `careerApi.ts`, `extractionRetry.ts`; `CVPage`, `CVReviewForm`, `ProfilePage`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| POST `/candidates` | Job seeker | `candidates` | – |
| GET `/candidates/me` | Signed in | – | `candidates` |
| GET `/candidates/me/cvs` | Signed in | – | `candidates`, `cv_documents` |
| GET `/candidates/{candidate_id}` | Signed in | – | `candidates` |
| PUT `/candidates/{candidate_id}` | Signed in | `candidates` | – |
| POST `/candidates/{candidate_id}/cv` | Signed in | `ai_spend_events`, `ai_usage_events`, `audit_events`, `cv_documents`, `extraction_attempts` | `candidates` |
| GET `/candidates/{candidate_id}/cv/{cv_document_id}` | Signed in | – | `candidates`, `cv_documents` |
| POST `/candidates/{candidate_id}/cv/{cv_document_id}/approve` | Signed in | `candidates`, `cv_documents` | – |
| POST `/candidates/{candidate_id}/cv/{cv_document_id}/activate` | Signed in | `cv_documents` | `candidates` |
| GET `/candidates/me/details` | Signed in | – | `candidates` |
| PUT `/candidates/me/details` | Job seeker | `candidates` | – |
| GET `/candidates/me/completeness` | Signed in | – | `candidates` |
| GET `/candidates/me/cvs/{cv_document_id}/download` | Signed in | – | `candidates`, `cv_documents` |
| GET `/candidates/me/cvs/{cv_document_id}/extraction` | Signed in | – | `candidates`, `cv_documents`, `extraction_attempts` |
| POST `/candidates/me/cvs/{cv_document_id}/retry` | Signed in | `ai_usage_events`, `cv_documents`, `extraction_attempts` | `candidates` |
| DELETE `/candidates/me/cvs/{cv_document_id}` | Job seeker | `cv_documents`, `document_chunks` | `candidates`, `job_applications` |

### `backend/app/api/career.py`

Frontend: `careerApi.ts`; `DashboardPage`, `AnalyticsPage`, `NotificationsPage`, `SkillGapPage`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| GET `/me/dashboard` | Signed in | – | `candidate_job_matches`, `candidates`, `cv_documents`, `interview_preparations`, `job_applications`, `job_descriptions`, `saved_jobs` |
| GET `/me/analytics` | Signed in | – | `candidate_job_matches`, `candidates`, `cv_documents`, `interview_preparations`, `job_applications`, `job_descriptions` |
| GET `/me/activity` | Signed in | – | `application_tracking_events`, `candidate_job_matches`, `candidates`, `cv_documents`, `interview_preparations`, `job_application_events`, `job_applications`, `job_descriptions` |
| GET `/me/notifications` | Signed in | – | `application_tracking_events`, `candidates`, `cv_documents`, `job_application_events`, `job_applications`, `job_descriptions`, `user_preferences` |
| POST `/me/notifications/read` | Signed in | `user_preferences` | – |
| GET `/me/preferences/notifications` | Signed in | – | `user_preferences` |
| PUT `/me/preferences/notifications` | Signed in | `user_preferences` | – |
| GET `/me/skill-gap` | Signed in | – | `candidate_job_matches`, `candidates`, `cv_documents`, `job_descriptions`, `saved_jobs` |

### `backend/app/api/interview_preparations.py`

Frontend: `careerApi.ts`; `InterviewsPage`, `InterviewDetailPage`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| GET `/interview-preparations` | Job seeker | – | `candidates`, `interview_preparations` |
| POST `/interview-preparations` | Job seeker | `ai_usage_events`, `interview_preparations` | `candidates`, `cv_documents`, `job_descriptions` |
| GET `/interview-preparations/{preparation_id}` | Job seeker | – | `candidates`, `interview_preparations` |
| PATCH `/interview-preparations/{preparation_id}` | Job seeker | `interview_preparations` | `candidates` |
| DELETE `/interview-preparations/{preparation_id}` | Job seeker | `interview_preparations` | `candidates` |

### `backend/app/api/invitations.py`

Frontend: `invitations.ts`; `InvitationAcceptPage`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| POST `/invitations/lookup` | Anyone | `rate_limit_events` | `organization_invitations`, `organizations` |
| POST `/invitations/accept` | Signed in | `audit_events`, `organization_invitations`, `organization_memberships` | – |
| POST `/invitations/accept-new` | Anyone | `audit_events`, `organization_invitations`, `organization_memberships`, `rate_limit_events`, `users` | `organizations` |

### `backend/app/api/job_applications.py`

Frontend: `applicationsApi.ts`; `ApplicationsPage`, `ApplicationDetailPage`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| POST `/job-applications` | Job seeker | `job_application_events`, `job_applications` | `candidates`, `cv_documents`, `job_descriptions` |
| GET `/job-applications` | Job seeker | – | `candidates`, `job_application_approvals`, `job_applications` |
| GET `/job-applications/{application_id}` | Job seeker | – | `candidates`, `job_applications`, `job_descriptions` |
| POST `/job-applications/{application_id}/generate` | Job seeker | `ai_spend_events`, `ai_usage_events`, `job_application_events`, `job_applications` | `candidates`, `job_application_approvals`, `job_descriptions` |
| PUT `/job-applications/{application_id}/content` | Job seeker | `job_application_events`, `job_applications` | `candidates`, `job_application_approvals`, `job_descriptions` |
| POST `/job-applications/{application_id}/approve` | Job seeker | `job_application_approvals`, `job_application_events`, `job_applications` | `candidates`, `job_descriptions` |
| POST `/job-applications/{application_id}/withdraw` | Job seeker | `job_application_events`, `job_applications` | `candidates`, `job_descriptions` |
| GET `/job-applications/{application_id}/history` | Job seeker | – | `candidates`, `job_application_approvals`, `job_application_events`, `job_applications` |

### `backend/app/api/job_descriptions.py`

Frontend: `employerJobs.ts`, `extractionRetry.ts`; `EmployerJobsPage`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| POST `/job-descriptions` | Company admin or Recruiter of the organisation | `ai_spend_events`, `ai_usage_events`, `audit_events`, `extraction_attempts`, `job_descriptions` | `organization_memberships`, `organizations` |
| GET `/job-descriptions` | Company admin or Recruiter of the organisation | – | `job_descriptions`, `organization_memberships`, `organizations` |
| GET `/job-descriptions/{job_description_id}` | Company admin or Recruiter of the organisation | – | `job_descriptions`, `organization_memberships`, `organizations` |
| PATCH `/job-descriptions/{job_description_id}` | Company admin or Recruiter of the organisation | `ai_spend_events`, `audit_events`, `extraction_attempts`, `job_descriptions` | `organization_memberships`, `organizations` |
| POST `/job-descriptions/{job_description_id}/publish` | Company admin or Recruiter of the organisation | `audit_events`, `job_descriptions` | `organization_memberships`, `organizations` |
| POST `/job-descriptions/{job_description_id}/archive` | Company admin or Recruiter of the organisation | `audit_events`, `job_descriptions` | `organization_memberships`, `organizations` |
| GET `/job-descriptions/{job_description_id}/extraction` | Company admin or Recruiter of the organisation | – | `extraction_attempts`, `job_descriptions`, `organization_memberships`, `organizations` |
| POST `/job-descriptions/{job_description_id}/retry-extraction` | Company admin or Recruiter of the organisation | `ai_usage_events`, `extraction_attempts`, `job_descriptions` | `organization_memberships`, `organizations` |

### `backend/app/api/jobs.py`

Frontend: `careerApi.ts`; `JobsPage`, `JobDetailPage`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| GET `/jobs` | Job seeker | – | `job_descriptions` |
| GET `/jobs/search` | Job seeker | – | `candidate_job_matches`, `candidates`, `job_applications`, `job_descriptions`, `saved_jobs` |
| GET `/jobs/{job_id}` | Job seeker | – | `candidate_job_matches`, `candidates`, `job_applications`, `job_descriptions`, `saved_jobs` |
| PUT `/jobs/{job_id}/save` | Job seeker | `saved_jobs` | `candidates`, `job_descriptions` |
| DELETE `/jobs/{job_id}/save` | Job seeker | `saved_jobs` | `candidates` |

### `backend/app/api/organization_insights.py`

Frontend: `consentApi.ts`; `EmployerCandidatesPage`, `EmployerHome`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| GET `/organizations/{organization_id}/insights` | Signed in | – | `account_deletion_requests`, `audit_events`, `candidate_access_audit_events`, `candidate_organization_access`, `candidates`, `job_descriptions`, `organization_invitations`, `organization_memberships`, `organizations` |

### `backend/app/api/organization_members.py`

Frontend: `teamApi.ts`; `TeamPage`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| POST `/organizations/{organization_id}/invitations` | Company admin of the organisation | `audit_events`, `organization_invitations` | `organization_memberships`, `organizations` |
| GET `/organizations/{organization_id}/invitations` | Company admin of the organisation | – | `organization_invitations`, `organization_memberships`, `organizations` |
| POST `/organizations/{organization_id}/invitations/{invitation_id}/revoke` | Company admin of the organisation | `audit_events`, `organization_invitations` | `organization_memberships`, `organizations` |
| GET `/organizations/{organization_id}/members` | Company admin of the organisation | – | `organization_memberships`, `organizations` |
| POST `/organizations/{organization_id}/members/{user_id}/revoke` | Company admin of the organisation | `audit_events`, `organization_memberships` | `organizations` |

### `backend/app/api/organization_profile.py`

Frontend: `organizationProfile.ts`; `OrganisationProfilePage`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| GET `/organizations/{organization_id}/profile` | Company admin or Recruiter of the organisation | – | `organization_memberships`, `organization_profile_changes`, `organizations` |
| PATCH `/organizations/{organization_id}/profile` | Company admin of the organisation | `audit_events`, `organization_profile_changes`, `organizations` | `organization_memberships` |
| DELETE `/organizations/{organization_id}/profile/pending-change` | Company admin of the organisation | `audit_events`, `organization_profile_changes` | `organization_memberships`, `organizations` |

### `backend/app/api/public_config.py`

Frontend: `publicConfig.ts`; `App.tsx`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| GET `/config` | Anyone | – | – |

### `backend/app/api/workspace.py`

Frontend: `employerJobs.ts`; `AppShell`

| Route | Who | Writes | Also reads |
|---|---|---|---|
| GET `/me/workspace` | Signed in | – | `organization_memberships`, `organizations` |

### Other

`/health` uses no database. `/health/ready` runs `SELECT 1`. `GET /config` reads settings only.

## Exercises

1. Pick a table. Find every route that writes it. Is the number a problem?
2. Which reads also write, and why? (Look for `GET` routes with something under "Writes".)
3. Choose a "Signed in" route and find the exact line that stops another user.
