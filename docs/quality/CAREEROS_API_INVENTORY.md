# CareerOS API inventory

Generated on 2026-12-21 from the application code itself: every route was read from the FastAPI routers in `backend/app/api/`, its dependency tree walked for authorisation checks, and every handler that relies only on sign-in was read for its own ownership or membership check. Frontend callers were found by searching `frontend/src` for each path, then checked by hand where paths are built from pieces.

**93 routes** in 16 router modules, plus `/health` and the single-page-app fallback. **Update 2026-12-21: 110 routes** (17 added, 2 new router modules, `account.py` and `organization_profile.py`). See "Routes added by the enterprise completion programme" at the end. They are not deployed. Code: branch `rebuild-v2` at `69f4741`; production (Fly v19) runs `65fb297`, whose application code is identical.

**Current total, 2026-12-22: 118 API routes**, plus `/`, `/health` and `/health/ready`. All 121 are called as every role in `backend/tests/test_role_matrix.py`. The dated sections at the end list what each phase added.

## Access levels (server-enforced)

| Access | Enforced by | Routes |
|---|---|---|
| Public | no auth dependency; login throttling, uniform answers and token checks in the handlers | 11 |
| Signed in | `get_current_user` (valid access token, active account) plus a check in the handler | 26 |
| Candidate | `require_platform_role(['job_seeker'])`, some with `require_verified_platform_role` | 28 |
| Company admin or recruiter | `require_verified_organization_role(['company_admin','recruiter'])`: active membership of `organization_id`, organisation verified and active | 12 |
| Company admin | `require_verified_organization_role(['company_admin'])` | 5 |
| Platform admin | `require_platform_role(['platform_admin'])` + `require_verified_platform_role` | 11 |

Every route is also listed with its expected access in `backend/tests/test_role_matrix.py`, which calls each one as every role.

## `candidates.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| POST | `/api/v1/candidates` | `create_candidate` (line 56) | Candidate | body: `CandidateCreate` | App.tsx, components/layout/AppShell.tsx, lib/careerApi.ts, lib/navigation.ts, pages/EmployerHome.tsx |
| GET | `/api/v1/candidates/me` | `get_my_candidate_profile` (line 89) | Signed in; own candidate record only (404 otherwise) | — | lib/careerApi.ts |
| GET | `/api/v1/candidates/me/cvs` | `get_my_cv_documents` (line 110) | Signed in; own candidate record only (404 otherwise) | — | lib/careerApi.ts |
| GET | `/api/v1/candidates/{candidate_id}` | `get_candidate` (line 138) | Signed in; own candidate record only (404 otherwise) | — | lib/careerApi.ts, lib/consentApi.ts |
| PUT | `/api/v1/candidates/{candidate_id}` | `update_candidate` (line 162) | Signed in; own candidate record only (404 otherwise) | body: `CandidateUpdate` | lib/careerApi.ts, lib/consentApi.ts |
| POST | `/api/v1/candidates/{candidate_id}/cv` | `upload_candidate_cv` (line 201) | Signed in; own candidate record only (404 otherwise) | file upload | pages/CVPage.tsx |
| GET | `/api/v1/candidates/{candidate_id}/cv/{cv_document_id}` | `get_candidate_cv` (line 299) | Signed in; own candidate record only (404 otherwise) | — | — (the CV list returns the same data) |
| POST | `/api/v1/candidates/{candidate_id}/cv/{cv_document_id}/approve` | `approve_candidate_cv` (line 343) | Signed in; own candidate record only (404 otherwise) | body: `app.schemas.cv_extraction.CVExtraction | None` | pages/CVReviewForm.tsx |
| POST | `/api/v1/candidates/{candidate_id}/cv/{cv_document_id}/activate` | `activate_candidate_cv` (line 471) | Signed in; own candidate record only (404 otherwise) | — | pages/CVPage.tsx |
| GET | `/api/v1/candidates/me/details` | `get_my_profile_details` (line 572) | Signed in; own candidate record only (404 otherwise) | — | lib/careerApi.ts |
| PUT | `/api/v1/candidates/me/details` | `put_my_profile_details` (line 584) | Candidate | body: `ProfileDetails` | lib/careerApi.ts |
| GET | `/api/v1/candidates/me/completeness` | `get_my_profile_completeness` (line 598) | Signed in; own candidate record only (404 otherwise) | — | — (the same data comes with `/candidates/me/details`) |
| GET | `/api/v1/candidates/me/cvs/{cv_document_id}/download` | `download_my_cv` (line 638) | Signed in; own candidate record only (404 otherwise) | — | lib/careerApi.ts |
| DELETE | `/api/v1/candidates/me/cvs/{cv_document_id}` | `delete_my_cv` (line 657) | Candidate | — | lib/careerApi.ts |

## `job_descriptions.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| POST | `/api/v1/job-descriptions` | `create_job_description` (line 38) | Company admin or recruiter of a verified organisation | query: organization_id; body: `JobDescriptionCreate` | lib/employerJobs.ts |
| GET | `/api/v1/job-descriptions` | `list_job_descriptions` (line 125) | Company admin or recruiter of a verified organisation | query: organization_id | lib/employerJobs.ts |
| GET | `/api/v1/job-descriptions/{job_description_id}` | `get_job_description` (line 145) | Company admin or recruiter of a verified organisation | query: organization_id | — (no screen) |
| PATCH | `/api/v1/job-descriptions/{job_description_id}` | `update_job_description` (line 171) | Company admin or recruiter of a verified organisation | query: organization_id; body: `JobDescriptionUpdate` | lib/employerJobs.ts `updateJob` (EmployerJobsPage edit form; gap G1 closed 2026-12-21) |
| POST | `/api/v1/job-descriptions/{job_description_id}/publish` | `publish_job_description` (line 277) | Company admin or recruiter of a verified organisation | query: organization_id | lib/employerJobs.ts |
| POST | `/api/v1/job-descriptions/{job_description_id}/archive` | `archive_job_description` (line 339) | Company admin or recruiter of a verified organisation | query: organization_id | lib/employerJobs.ts |

## `candidate_job_matches.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| GET | `/api/v1/candidate-job-matches` | `list_candidate_job_matches` (line 25) | Candidate | — | lib/useJobActions.ts |
| POST | `/api/v1/candidate-job-matches` | `create_candidate_job_match` (line 49) | Candidate | body: `CandidateJobMatchCreate` | lib/useJobActions.ts |

## `auth.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| POST | `/api/v1/auth/register` | `register` (line 175) | Public | body: `UserRegister` | lib/registration.ts |
| POST | `/api/v1/auth/register/company` | `register_company_endpoint` (line 218) | Public | body: `CompanyRegister` | lib/registration.ts |
| POST | `/api/v1/auth/verify-email` | `verify_user_email` (line 263) | Public | body: `EmailVerificationRequest` | pages/VerifyEmailPage.tsx |
| POST | `/api/v1/auth/resend-verification` | `resend_user_verification` (line 286) | Public | body: `ResendVerificationRequest` | lib/careerApi.ts |
| POST | `/api/v1/auth/forgot-password` | `forgot_password` (line 332) | Public | body: `ForgotPasswordRequest` | lib/careerApi.ts |
| POST | `/api/v1/auth/reset-password` | `reset_password` (line 384) | Public | body: `ResetPasswordRequest` | lib/careerApi.ts |
| POST | `/api/v1/auth/login` | `login` (line 428) | Public | body: `UserLogin` | context/AuthContext.tsx, test/fakes.ts |
| GET | `/api/v1/auth/me` | `get_my_profile` (line 518) | Signed in | — | context/AuthContext.tsx, test/fakes.ts |
| POST | `/api/v1/auth/refresh` | `refresh_access_token` (line 529) | Public | — | lib/session.ts, test/fakes.ts |
| POST | `/api/v1/auth/logout` | `logout` (line 573) | Public | — | context/AuthContext.tsx, lib/session.ts, test/fakes.ts |
| POST | `/api/v1/auth/change-password` | `change_password` (line 600) | Signed in | body: `ChangePasswordRequest` | lib/careerApi.ts |

## `candidate_access.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| POST | `/api/v1/candidate-access/requests` | `request_candidate_access` | Company admin or recruiter of a verified organisation. Always 202 with the same answer; asks again only a candidate who once shared with the organisation | query: organization_id; body: `CandidateAccessRequestCreate` | not used by the website |
| GET | `/api/v1/candidate-access/requests/mine` | `get_my_candidate_access_requests` (line 93) | Signed in; caller's own candidate requests | — | lib/consentApi.ts |
| POST | `/api/v1/candidate-access/requests/by-email` | `request_candidate_access_by_email` (line 112) | Company admin or recruiter of a verified organisation | query: organization_id; body: `CandidateAccessRequestByEmail` | lib/consentApi.ts |
| GET | `/api/v1/candidate-access/requests` | `get_organization_access_requests` (line 142) | Company admin or recruiter of a verified organisation | query: organization_id | lib/consentApi.ts |
| PATCH | `/api/v1/candidate-access/requests/{access_request_id}/decision` | `decide_candidate_access_request` (line 158) | Signed in; caller's own candidate requests | body: `CandidateAccessDecision` | lib/consentApi.ts |
| GET | `/api/v1/candidate-access/candidates/{candidate_id}` | `get_candidate_profile_for_organization` (line 191) | Company admin or recruiter of a verified organisation | query: organization_id | lib/consentApi.ts |
| GET | `/api/v1/candidate-access/candidates/{candidate_id}/cvs` | `get_candidate_approved_cvs_for_organization` (line 220) | Company admin or recruiter of a verified organisation | query: organization_id | lib/consentApi.ts |

## `jobs.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| GET | `/api/v1/jobs` | `discover_jobs` (line 26) | Candidate | query: skip, limit | App.tsx, components/applications/ApplicationApproval.tsx, components/layout/AppShell.tsx, lib/navigation.ts, pages/ApplicationDetailPage.tsx, pages/ApplicationsPage.tsx, pages/DashboardPage.tsx, pages/EmployerHome.tsx, pages/InvitationAcceptPage.tsx, pages/JobDetailPage.tsx, pages/SkillGapPage.tsx |
| GET | `/api/v1/jobs/search` | `search_jobs` (line 87) | Candidate | query: q, location, employment_type, seniority, skill, source, saved_only, sort, skip, limit | lib/careerApi.ts |
| GET | `/api/v1/jobs/{job_id}` | `get_job` (line 194) | Candidate | — | App.tsx, lib/careerApi.ts, pages/DashboardPage.tsx, pages/InterviewDetailPage.tsx, pages/JobDetailPage.tsx, pages/JobsPage.tsx, pages/SkillGapPage.tsx |
| PUT | `/api/v1/jobs/{job_id}/save` | `save_job` (line 227) | Candidate | — | lib/careerApi.ts |
| DELETE | `/api/v1/jobs/{job_id}/save` | `unsave_job` (line 248) | Candidate | — | lib/careerApi.ts |

## `admin.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| GET | `/api/v1/admin/organizations` | `list_pending_organizations` (line 23) | Platform admin (verified email) | query: status_filter | lib/adminApi.ts |
| POST | `/api/v1/admin/organizations/{organization_id}/approve` | `approve_organization` (line 73) | Platform admin (verified email) | — | lib/adminApi.ts |
| POST | `/api/v1/admin/organizations/{organization_id}/reject` | `reject_organization` (line 155) | Platform admin (verified email) | body: `Confirmation` | lib/adminApi.ts |
| POST | `/api/v1/admin/organizations/{organization_id}/suspend` | `suspend_organization` (line 242) | Platform admin (verified email) | body: `ConfirmationWithReason` | lib/adminApi.ts |
| POST | `/api/v1/admin/organizations/{organization_id}/reactivate` | `reactivate_organization` (line 255) | Platform admin (verified email) | body: `Confirmation` | lib/adminApi.ts |
| GET | `/api/v1/admin/users` | `list_users` (line 266) | Platform admin (verified email) | query: q, status_filter, role, limit, offset | App.tsx, components/layout/AppShell.tsx, lib/navigation.ts, pages/admin/AdminOverviewPage.tsx |
| GET | `/api/v1/admin/users/{user_id}` | `get_user` (line 280) | Platform admin (verified email) | — | — (the user list carries the same fields) |
| POST | `/api/v1/admin/users/{user_id}/suspend` | `suspend_user` (line 292) | Platform admin (verified email) | body: `ConfirmationWithReason` | lib/adminApi.ts |
| POST | `/api/v1/admin/users/{user_id}/reactivate` | `reactivate_user` (line 306) | Platform admin (verified email) | body: `Confirmation` | lib/adminApi.ts |
| GET | `/api/v1/admin/audit-events` | `list_audit_events` (line 317) | Platform admin (verified email) | query: action, organization_id, actor_user_id, subject_user_id, before_id, limit | lib/adminApi.ts |
| GET | `/api/v1/admin/metrics` | `platform_metrics` (line 336) | Platform admin (verified email) | — | lib/adminApi.ts |

## `job_applications.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| POST | `/api/v1/job-applications` | `create_job_application` (line 32) | Candidate (verified email) | body: `JobApplicationCreate` | lib/applicationsApi.ts |
| GET | `/api/v1/job-applications` | `list_job_applications` (line 54) | Candidate (verified email) | query: skip, limit | lib/applicationsApi.ts |
| GET | `/api/v1/job-applications/{application_id}` | `get_job_application` (line 68) | Candidate (verified email) | — | lib/applicationsApi.ts |
| POST | `/api/v1/job-applications/{application_id}/generate` | `generate_job_application_content` (line 81) | Candidate (verified email) | body: `JobApplicationGenerateRequest` | lib/applicationsApi.ts |
| PUT | `/api/v1/job-applications/{application_id}/content` | `update_job_application_content` (line 101) | Candidate (verified email) | body: `JobApplicationContentUpdate` | lib/applicationsApi.ts |
| POST | `/api/v1/job-applications/{application_id}/approve` | `approve_job_application` (line 125) | Candidate (verified email) | body: `JobApplicationApproveRequest` | lib/applicationsApi.ts |
| POST | `/api/v1/job-applications/{application_id}/withdraw` | `withdraw_job_application` (line 149) | Candidate (verified email) | — | lib/applicationsApi.ts |
| GET | `/api/v1/job-applications/{application_id}/history` | `get_job_application_history` (line 162) | Candidate (verified email) | — | lib/applicationsApi.ts |

## `application_tracking.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| GET | `/api/v1/job-applications/{application_id}/tracking` | `get_tracking` (line 20) | Candidate | — | lib/careerApi.ts |
| POST | `/api/v1/job-applications/{application_id}/tracking` | `add_tracking_event` (line 30) | Candidate | body: `TrackingEventCreate` | lib/careerApi.ts |
| POST | `/api/v1/job-applications/{application_id}/tracking/{event_id}/follow-up-done` | `complete_follow_up` (line 46) | Candidate | — | lib/careerApi.ts |

## `interview_preparations.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| GET | `/api/v1/interview-preparations` | `list_preparations` (line 23) | Candidate | — | lib/careerApi.ts |
| POST | `/api/v1/interview-preparations` | `create_preparation` (line 39) | Candidate | body: `InterviewPreparationCreate` | lib/careerApi.ts |
| GET | `/api/v1/interview-preparations/{preparation_id}` | `get_preparation` (line 49) | Candidate | — | lib/careerApi.ts |
| PATCH | `/api/v1/interview-preparations/{preparation_id}` | `update_preparation` (line 59) | Candidate | body: `InterviewPreparationUpdate` | lib/careerApi.ts |
| DELETE | `/api/v1/interview-preparations/{preparation_id}` | `delete_preparation` (line 71) | Candidate | — | lib/careerApi.ts |

## `career.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| GET | `/api/v1/me/dashboard` | `get_dashboard` (line 31) | Signed in; caller's own data | — | lib/careerApi.ts |
| GET | `/api/v1/me/analytics` | `get_analytics` (line 39) | Signed in; caller's own data | query: days | lib/careerApi.ts |
| GET | `/api/v1/me/activity` | `get_activity` (line 50) | Signed in; caller's own data | query: limit | lib/careerApi.ts |
| GET | `/api/v1/me/notifications` | `get_notifications` (line 59) | Signed in; caller's own data | — | lib/careerApi.ts |
| POST | `/api/v1/me/notifications/read` | `mark_notifications_read` (line 67) | Signed in; caller's own data | — | lib/careerApi.ts |
| GET | `/api/v1/me/preferences/notifications` | `get_notification_preferences` (line 75) | Signed in; caller's own data | — | lib/careerApi.ts |
| PUT | `/api/v1/me/preferences/notifications` | `put_notification_preferences` (line 83) | Signed in; caller's own data | body: `NotificationPreferences` | lib/careerApi.ts |
| GET | `/api/v1/me/skill-gap` | `get_skill_gap` (line 92) | Signed in; caller's own data | — | lib/careerApi.ts |

## `workspace.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| GET | `/api/v1/me/workspace` | `get_workspace` (line 43) | Signed in; caller's own data | — | lib/employerJobs.ts |

## `organization_members.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| POST | `/api/v1/organizations/{organization_id}/invitations` | `invite_recruiter` (line 51) | Company admin of a verified organisation | body: `InvitationCreate` | lib/teamApi.ts |
| GET | `/api/v1/organizations/{organization_id}/invitations` | `list_invitations` (line 96) | Company admin of a verified organisation | — | lib/teamApi.ts |
| POST | `/api/v1/organizations/{organization_id}/invitations/{invitation_id}/revoke` | `revoke_invitation` (line 105) | Company admin of a verified organisation | — | lib/teamApi.ts |
| GET | `/api/v1/organizations/{organization_id}/members` | `list_members` (line 131) | Company admin of a verified organisation | — | lib/teamApi.ts |
| POST | `/api/v1/organizations/{organization_id}/members/{user_id}/revoke` | `revoke_member` (line 140) | Company admin of a verified organisation | body: `MembershipRevoke` | lib/teamApi.ts |

## `invitations.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| POST | `/api/v1/invitations/lookup` | `look_up_invitation` (line 49) | Public | body: `InvitationToken` | lib/invitations.ts |
| POST | `/api/v1/invitations/accept` | `accept_invitation` (line 58) | Signed in; invitation must match the caller's email | body: `InvitationToken` | App.tsx, lib/invitations.ts |
| POST | `/api/v1/invitations/accept-new` | `accept_invitation_with_new_account` (line 72) | Public | body: `InvitationAcceptNew` | lib/invitations.ts |

## `organization_insights.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| GET | `/api/v1/organizations/{organization_id}/insights` | `organization_insights` (line 99) | Signed in; active member of the organisation (`_member`) | — | lib/consentApi.ts |

## `assistant.py`

| Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|
| POST | `/api/v1/assistant/ask` | `ask_my_documents` (line 51) | Candidate | body: `AskRequest` | lib/assistantApi.ts |
| GET | `/api/v1/jobs/{job_id}/evidence` | `my_evidence_for_job` (line 65) | Candidate | — | lib/assistantApi.ts |
| GET | `/api/v1/candidate-access/candidates/{candidate_id}/evidence` | `shared_candidate_evidence` (line 78) | Company admin or recruiter of a verified organisation | query: organization_id, job_id | lib/assistantApi.ts |

## Outside the routers

| Method | Path | Where | Access |
|---|---|---|---|
| GET | `/health` | `app/main.py` | Public (Fly health check) |
| GET | `/` and any non-API path | `app/serve.py` | Public: serves the built React app with an `index.html` fallback |
| GET | `/docs`, `/redoc`, `/openapi.json` | FastAPI | Turned off when `APP_ENV=production` |

## Routes with no frontend screen

- `PATCH /api/v1/job-descriptions/{id}` and `GET /api/v1/job-descriptions/{id}`: job editing exists and is tested in the API, but the employer screen cannot edit a job (gap G1).
- `GET /api/v1/candidates/me/completeness`, `GET /api/v1/candidates/{id}/cv/{cv_id}`, `GET /api/v1/admin/users/{id}`: the screens get the same data from other endpoints; not gaps.


## Routes added by the enterprise completion programme (2026-12-21, deployed in v20)

Each one is listed in `backend/tests/test_role_matrix.py`, which calls it as every role: 113 tests, all passed. Line numbers are omitted because the files are still changing; search for the handler name.

| Feature | Method | Path | Handler | Access | Inputs | Frontend caller |
|---|---|---|---|---|---|---|
| B consent history | GET | `/api/v1/candidate-access/history/mine` | `my_consent_history` (candidate_access.py) | Candidate; own events only | query: limit, offset, event_type, since, until | lib/consentHistory.ts (SharingPage) |
| B | GET | `/api/v1/candidate-access/history` | `organization_consent_history` | Company admin of a verified organisation | query: organization_id + filters | lib/consentHistory.ts (EmployerCandidatesPage) |
| B | GET | `/api/v1/admin/consent-events` | `list_consent_events` (admin.py) | Platform admin | query: organization_id, candidate_id, filters | lib/consentHistory.ts (AdminAuditPage) |
| C data export | GET | `/api/v1/account/export` | `export_my_data` (account.py) | Signed in; own data only; 3 an hour (429 + Retry-After) | — | lib/accountApi.ts (SettingsPage) |
| H deletion | GET | `/api/v1/account/deletion` | `deletion_status` | Signed in | — | lib/accountApi.ts |
| H | POST | `/api/v1/account/deletion` | `request_deletion` | Signed in; refused (409) for platform admins and sole company admins; 400 for a wrong password or phrase | body: password, confirmation | lib/accountApi.ts |
| H | DELETE | `/api/v1/account/deletion` | `cancel_deletion` | Signed in; 404 if none is scheduled | — | lib/accountApi.ts |
| E retry | GET | `/api/v1/candidates/me/cvs/{cv_document_id}/extraction` | `my_cv_extraction_status` (candidates.py) | Candidate; own CV only (404 otherwise) | — | lib/extractionRetry.ts |
| E | POST | `/api/v1/candidates/me/cvs/{cv_document_id}/retry` | `retry_my_cv` | Candidate; own CV; 409 refused, 429 cooldown, 503 AI unavailable | — | lib/extractionRetry.ts (CVPage) |
| E | GET | `/api/v1/job-descriptions/{job_description_id}/extraction` | `job_extraction_status` (job_descriptions.py) | Company admin or recruiter of the job's verified organisation | query: organization_id | lib/extractionRetry.ts |
| E | POST | `/api/v1/job-descriptions/{job_description_id}/retry-extraction` | `retry_job_extraction` | As above; 409, 429, 503 | query: organization_id | lib/extractionRetry.ts (EmployerJobsPage) |
| D profile | GET | `/api/v1/organizations/{organization_id}/profile` | `get_profile` (organization_profile.py) | Company admin or recruiter of the organisation | — | lib/organizationProfile.ts |
| D | PATCH | `/api/v1/organizations/{organization_id}/profile` | `update_profile` | Company admin; extra fields refused (422); 409 on a concurrent pending change | body: name, website, contact_phone, description | lib/organizationProfile.ts |
| D | DELETE | `/api/v1/organizations/{organization_id}/profile/pending-change` | `withdraw_pending_change` | Company admin | — | lib/organizationProfile.ts |
| D | GET | `/api/v1/admin/organization-profile-changes` | `list_profile_changes` (admin.py) | Platform admin | query: status (pending, all) | lib/organizationProfile.ts (ProfileChangeReview) |
| D | POST | `/api/v1/admin/organization-profile-changes/{change_id}/approve` | `approve_profile_change` | Platform admin | body: confirm, reason (optional) | lib/organizationProfile.ts |
| D | POST | `/api/v1/admin/organization-profile-changes/{change_id}/reject` | `reject_profile_change` | Platform admin | body: confirm, reason (required) | lib/organizationProfile.ts |

Changed behaviour on existing routes:

- `GET /candidate-access/requests` can return `access_status: "paused"` (a candidate with a scheduled deletion; no identity).
- The consented profile, CV and evidence reads now record a view event and return 404 for a paused candidate.
- Requests by email or id silently skip, or return 404 for, a paused candidate.

## Routes added by Enterprise Readiness Phase 2 (2026-12-21, deployed in v20)

**116 API routes** (6 added), plus the new `/health/ready`. Every one is in `backend/tests/test_role_matrix.py`, which lists 119 entries (the API routes, `/`, `/health` and `/health/ready`).

| Workstream | Method | Path | Handler | Access | Input | Frontend |
|---|---|---|---|---|---|---|
| Sessions | GET | `/api/v1/auth/sessions` | `list_my_sessions` (auth.py) | Signed in; own sessions only | — | lib/sessions.ts (Settings, "Signed-in devices") |
| Sessions | DELETE | `/api/v1/auth/sessions/{session_id}` | `revoke_my_session` | Signed in; 404 for another user's or an inactive session; clears the cookie when it is the current one | — | lib/sessions.ts |
| Sessions | POST | `/api/v1/auth/sessions/revoke-others` | `revoke_my_other_sessions` | Signed in; 409 if the access token carries no session id | — | lib/sessions.ts |
| Legal hold | GET | `/api/v1/admin/users/{user_id}/legal-hold` | `get_legal_hold` (admin.py) | Platform admin | — | lib/adminApi.ts |
| Legal hold | POST | `/api/v1/admin/users/{user_id}/legal-hold` | `place_legal_hold` | Platform admin; not on their own account; 409 if already held | body: `ConfirmationWithReason` | lib/adminApi.ts (AdminUsersPage) |
| Legal hold | POST | `/api/v1/admin/users/{user_id}/legal-hold/release` | `release_legal_hold` | Platform admin; 409 if not held | body: `ConfirmationWithReason` | lib/adminApi.ts |
| Ops | GET | `/health/ready` | `readiness_check` (main.py) | Public; 200 or 503, no detail | — | — (for monitors) |

Changed behaviour on existing routes:

- Access tokens carry the refresh family id (`sid`). A token whose session was revoked, signed out, rotated away by a password change or past its absolute expiry is refused (401) at once, not at expiry. Tokens without `sid` (issued before this release) are still accepted until they expire (15 minutes).
- Sign-in records a coarse device label ("Chrome on Windows"), never the raw user agent or the address.
- Job create, update, publish and archive write audit events (`job.created`, `job.updated`, `job.published`, `job.archived`).
- Organisation approve, reject, suspend and reactivate, and a company admin's email verification while their organisation is pending, email the organisation's company admins (never the admin's reason).
- `GET /admin/users` returns `legal_hold` on each user.

## Routes added or changed by Phase 3 (2026-12-22, deployed in v20)

**117 API routes** (1 added). `backend/tests/test_role_matrix.py` lists 120 entries (the API routes, `/`, `/health` and `/health/ready`).

| Workstream | Method | Path | Handler | Access | Input | Frontend |
|---|---|---|---|---|---|---|
| Release controls | GET | `/api/v1/config` | `public_config` (public_config.py) | Public; no personal data | — | lib/publicConfig.ts (`usePublicConfig`: demo banner, privacy banner, CV upload notice) |

The response gives `data_mode` (`demo` or `live`), `cv_upload_acknowledgement` (the exact value a CV upload must send) and `privacy_notice` (URL and version, when both are configured). A frontend setting alone can never enable live mode: the banner shows unless the backend reports `live`, and the backend refuses `live` at start-up until the release conditions in [real-data-release.md](../deployment/real-data-release.md) are met.

Changed behaviour on existing routes:

- `POST /api/v1/auth/register` and `POST /api/v1/auth/register/company` count every attempt and return **429** with `Retry-After` beyond `REGISTRATION_MAX_PER_CLIENT` per client address or `REGISTRATION_MAX_GLOBAL` in total per `REGISTRATION_WINDOW_MINUTES`. The client address comes from `CLIENT_IP_HEADER` only when it is configured, and must parse as one IP address.
- **Phase 5, not released:** sign-in, registration, `forgot-password`, `resend-verification`, `verify-email`, `reset-password`, `invitations/lookup` and `invitations/accept-new` return **429** beyond their limit per address, and **400** when `CLIENT_IP_HEADER` is set and the header is missing, repeated or not one public address. Registration also returns 429 when the day's share of emails is used. See [visitor addresses and rate limits](../operations/visitor-address-and-rate-limits.md).
- `POST /api/v1/candidates/{candidate_id}/cv` requires the form field `data_acknowledgement` with the value `GET /api/v1/config` gives (`synthetic_data` in demo mode, `privacy_notice:<version>` in live mode). Without it: 422, nothing stored. Accepted uploads record `cv.upload_acknowledged`.
- CV and job extractions store a `_review` block in `extracted_data` (review signals and values not found in the source text). It is shown as a caution to the reviewer and never reaches approved data (schemas ignore unknown keys; the frontend strips it before approving).
- Matches return the explainable v2 scoring: criteria without evidence count as unmet, not as matched, and `assessment_completeness` and per-criterion outcomes are shown.

## Added or changed by the completion mandate (2026-12-22, deployed in v20)

| Method | Path | Handler | Access | Input | Frontend |
|---|---|---|---|---|---|
| GET | `/api/v1/account/ai-usage` | `my_ai_usage` (account.py) | Signed in; own usage only | — | lib/accountApi.ts (Settings, "AI usage") |

Changed behaviour on existing routes. No request or response format changed.

- `POST /api/v1/auth/forgot-password` and `POST /api/v1/auth/resend-verification` do all account work after answering. A failure there is logged, and the caller still gets the usual 200 answer.
- Organisation approve, reject, suspend, reactivate and email verification save their notices in the same transaction as the change.
- `POST .../cv` and job extraction store review signals from policy `ai-safety-v2`, with two new signal names (`output_control`, `machine_addressed`).
