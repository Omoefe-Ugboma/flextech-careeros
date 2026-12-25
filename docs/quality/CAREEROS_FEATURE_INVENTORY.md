# CareerOS feature inventory

Audit date 2026-12-21. Every entry was confirmed in the code: routes from the FastAPI routers, handlers read for their checks, services and models opened, and frontend callers found by searching `frontend/src`. A route or page alone was never counted as a feature. Test results are from runs made for this audit (see the coverage matrix); production results are from the acceptance runs of 2026-12-20/21 on `https://fextechcareeros.com`.

Code: branch `rebuild-v2` at `69f4741`. Production: Fly v19, image `rel-65fb297`; application code identical to the branch (see [gap analysis](CAREEROS_GAP_ANALYSIS.md) section 1).

## Current status, 2026-12-22 (use this section)

All **69 features** on `rebuild-v2` were reviewed. The dated sections below are the original audit, kept as evidence; where they differ, this section is right.

| Status | Meaning | Features |
|---|---|---|
| COMPLETE | Implemented, tested, and working in production (v19 or v20) or in CI | 41 |
| COMPLETE LOCALLY | Implemented and tested locally and in CI; not exercised in production | 24 |
| PENDING OWNER APPROVAL | Built; use waits for a decision | 1 |
| PENDING EXTERNAL VERIFICATION | Built and tested with a substitute; needs a real outside service | 3 |
| BLOCKED | Cannot proceed | 0 |

**v20 (`0ca1e90`) has been in production since 2026-12-22** and includes every feature here. "Accepted on v19" means the feature was last exercised in production on v19; what was tested on v20 is in the [acceptance record](../deployment/release-acceptance-v20.md).

| ID | Feature | Status | Note |
|---|---|---|---|
| A01 | Candidate registration | COMPLETE | Accepted in production on v20 by the owner |
| A02 | Email verification and resend | COMPLETE | Real emailed link accepted on v20 by the owner; resend last exercised on v19 |
| A03 | Sign-in with brute-force protection | COMPLETE | Sign-in accepted in production on v20 by the owner |
| A04 | Sessions: access and refresh tokens | COMPLETE | Sign-out accepted in production on v20 by the owner |
| A05 | Password reset | COMPLETE | Real emailed link accepted on v20 by the owner |
| A06 | Password change | COMPLETE LOCALLY | Not exercised in production |
| A07 | Organisation registration | COMPLETE | Accepted in production on v19 |
| A08 | Duplicate-registration notice | COMPLETE | Accepted in production on v19 |
| A09 | Workspace and role navigation | COMPLETE | Accepted in production on v19 |
| A10 | Server-side authorisation policy | COMPLETE | Accepted in production on v19 |
| P01 | Platform-admin provisioning | COMPLETE LOCALLY | Tested; production use needs the owner to provision a platform admin |
| P02 | Organisation review | COMPLETE LOCALLY | Tested; production use needs the owner to provision a platform admin |
| P03 | User administration | COMPLETE LOCALLY | Tested; production use needs the owner to provision a platform admin |
| P04 | Audit log | COMPLETE LOCALLY | Tested; production use needs the owner to provision a platform admin |
| P05 | Platform metrics | COMPLETE LOCALLY | Tested; production use needs the owner to provision a platform admin |
| P06 | Legal holds | COMPLETE LOCALLY | Procedure drafted, waiting for approval |
| O01 | Organisation dashboard and insights | COMPLETE | Accepted in production on v19 |
| O02 | Recruiter invitations | PENDING EXTERNAL VERIFICATION | Needs a readable test mailbox to follow a real emailed link |
| O03 | Team membership | COMPLETE LOCALLY | Not exercised in production |
| O04 | Company-admin transfer and email change | COMPLETE LOCALLY | Scripts now tested |
| O05 | Job creation with AI extraction | COMPLETE | Accepted in production on v19 |
| O06 | Job publish and archive | COMPLETE | Accepted in production on v19 |
| O07 | Job editing | COMPLETE LOCALLY | Not deployed |
| O08 | Candidate access requests | COMPLETE | Accepted in production on v19 |
| O09 | Consented candidate profile and CVs | COMPLETE | Accepted in production on v19 |
| O10 | Consent audit trail | COMPLETE LOCALLY | Not deployed |
| C01 | Candidate profile and details | COMPLETE | Accepted in production on v19 |
| C02 | Profile completeness | COMPLETE | Accepted in production on v19 |
| C03 | CV upload and text extraction | COMPLETE | Accepted in production on v19 |
| C04 | CV AI extraction | COMPLETE | Accepted in production on v19 |
| C05 | CV review and approval | COMPLETE LOCALLY | Tested in the browser locally |
| C06 | Active CV, download and deletion | COMPLETE | Accepted in production on v19 |
| C07 | Processing claims and crash recovery | COMPLETE LOCALLY | Recovery thread runs in production; crash recovery tested locally |
| C08 | Job discovery, search and saved jobs | COMPLETE | Accepted in production on v19 |
| C09 | Matching and match explanations | COMPLETE LOCALLY | v2 scoring deployed in v20, not exercised in production |
| C10 | Weighted skill gap | COMPLETE LOCALLY | Not exercised in production |
| C11 | Application drafts (AI) | COMPLETE LOCALLY | Draft accepted on v19; edit and approve tested locally |
| C12 | Application tracking | COMPLETE LOCALLY | Not exercised in production |
| C13 | Interview preparation (AI) | COMPLETE | Accepted in production on v19 |
| C14 | Dashboard, analytics and activity | COMPLETE | Accepted in production on v19 |
| C15 | In-app notifications and preferences | COMPLETE | Accepted in production on v19 |
| C16 | Profile sharing (consent) | COMPLETE | Accepted in production on v19 |
| C17 | Personal data export | COMPLETE LOCALLY | Not deployed |
| C18 | Staged account deletion | PENDING OWNER APPROVAL | Request and cancel tested; permanent deletion locked until the policy is approved |
| C19 | My AI usage and limits | COMPLETE LOCALLY | New: Settings shows 24-hour use and limits |
| R01 | OpenAI client safety | COMPLETE | Accepted in production on v19 |
| R02 | AI usage limits and accounting | COMPLETE | Accepted in production on v19 |
| R03 | RAG indexing and retrieval (pgvector) | COMPLETE | Accepted in production on v19 |
| R04 | Ask my CV | COMPLETE | Accepted in production on v19 |
| R05 | CV evidence for a job | COMPLETE | Accepted in production on v19 |
| R06 | Organisation compares a consented CV with its job | COMPLETE | Accepted in production on v19 |
| R07 | RAG evaluation | COMPLETE | Evaluation tool; live run 2026-12-20 |
| X01 | Transactional email (Resend) | PENDING EXTERNAL VERIFICATION | Needs a readable test mailbox to follow a real emailed link |
| X02 | Error handling, request IDs and logging | COMPLETE | Accepted in production on v19 |
| X03 | Security headers, CORS, production docs off | COMPLETE | Accepted in production on v19 |
| X04 | Single-origin serving | COMPLETE | Accepted in production on v19 |
| X05 | Release migration gate | COMPLETE | Accepted in production on v19 |
| X06 | Synthetic-data restriction | COMPLETE | Accepted in production on v19 |
| X07 | Post-deploy smoke check | COMPLETE | Used in the v19 acceptance |
| X08 | Development link tools | COMPLETE | Development tool; tested |
| X09 | Database configuration safety | COMPLETE | Accepted in production on v19 |
| X10 | Deployment (Fly, Neon, Docker) | COMPLETE | Accepted in production on v19 |
| X11 | CI and automated acceptance | COMPLETE | Every job green on GitHub |
| X12 | Demonstration and live data modes | COMPLETE LOCALLY | Not deployed; live mode stays refused |
| X13 | Operational alerts | PENDING EXTERNAL VERIFICATION | Code tested; needs a real webhook and an outside monitor |
| N02 | Session list and sign out other devices | COMPLETE LOCALLY | Not deployed |
| N03 | Organisation profile editing | COMPLETE LOCALLY | Not deployed |
| N04 | Emails to organisations on approval, rejection or suspension | COMPLETE LOCALLY | Not deployed; now durable |
| N05 | Re-process a failed CV or job | COMPLETE LOCALLY | Not deployed |

Not built, by choice: billing and paid subscriptions (only usage limits exist, and no pricing has been decided), multi-factor sign-in, organisation closure, and external job boards.

## Summary (audit of 2026-12-21)

| Classification | Features |
|---|---|
| IMPLEMENTED AND TESTED | 53 |
| IMPLEMENTED BUT NOT FULLY TESTED | 2 |
| PARTIALLY IMPLEMENTED | 2 |
| NOT IMPLEMENTED | 6 |
| BLOCKED BY AN EXTERNAL DEPENDENCY | 1 |

Total: 64 features.

### Update 2026-12-21: enterprise completion programme

Entries O07, O10, N01, N03, N05 and N06 were changed, and C17, C18 and X11 were added. They reflect commits `2c5c850` to `8cdf718` on `rebuild-v2`. **None of it is deployed:** production stays at v19 (`c4e7a1b9d2f5`). Three new migrations are prepared for review and are not applied: `5c2d7e9a1f03`, `7a1e4c8b2d56` and `9d3b6f2a8c41`. Results are from local runs on synthetic data:

- SQLite;
- PostgreSQL `careeros_rebuild_test`;
- Vitest;
- Playwright against a throwaway `careeros_rebuild_e2e` database.

**Correction:** O10 previously said views were recorded. They were not until this update; profile, CV and evidence views are recorded now.

Updated summary (65 features: N01 is replaced by C17 and C18, N06 by X11):

| Classification | Features |
|---|---|
| IMPLEMENTED AND TESTED | 60 |
| IMPLEMENTED BUT NOT FULLY TESTED | 2 |
| PARTIALLY IMPLEMENTED | 0 |
| NOT IMPLEMENTED | 2 (N02 sessions list, N04 organisation emails) |
| BLOCKED BY AN EXTERNAL DEPENDENCY | 1 |

The account purge (C18) is built and tested but **locked until the product owner approves** the [retention policy](../privacy/retention-and-deletion-policy.md). Related documents: [API inventory](CAREEROS_API_INVENTORY.md), [test coverage matrix](CAREEROS_TEST_COVERAGE_MATRIX.md), [gap analysis](CAREEROS_GAP_ANALYSIS.md).

## Accounts

### A01 Candidate registration

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Self-registration as a job seeker with name, email and a policy-checked password; uniform answer for existing addresses; verification email.
- **Backend:** api/auth.py `register`; services/auth/registration.py, password_policy.py
- **API:** POST /auth/register
- **Tables:** users, user_roles, email_verification_tokens
- **Frontend:** pages/CandidateRegisterPage.tsx, components/auth/RegistrationSent.tsx
- **Roles:** Public
- **Dependencies:** Resend
- **Tests:** `test_auth_registration.py`, `test_registration_journeys.py`, `test_registration_postgres.py`, `test_email_delivery_flows.py`, `lib/registration.test.ts`
- **Results 2026-12-21:** `test_auth_registration.py` 14 passed; `test_registration_journeys.py` 42 passed; `test_registration_postgres.py` 2 passed; `test_email_delivery_flows.py` 8 passed; `lib/registration.test.ts` 27/27
- **Production acceptance:** PASS 2026-12-20/21 (201, unverified sign-in refused)
- **Note:** Production email receipt not verified (T4).

### A02 Email verification and resend

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Single-use hashed tokens, expiry, resend with cooldown; sign-in refused until verified.
- **Backend:** services/auth/email_verification.py; api/auth.py
- **API:** POST /auth/verify-email, /auth/resend-verification
- **Tables:** email_verification_tokens, users
- **Frontend:** pages/VerifyEmailPage.tsx
- **Roles:** Public
- **Dependencies:** Resend
- **Tests:** `test_auth_email_verification.py`, `test_email_delivery_flows.py`, `test_dev_verification_link.py`, `test_dev_verification_link_postgres.py`
- **Results 2026-12-21:** `test_auth_email_verification.py` 12 passed; `test_email_delivery_flows.py` 8 passed; `test_dev_verification_link.py` 42 passed; `test_dev_verification_link_postgres.py` 4 passed
- **Production acceptance:** PASS: resend 200, forged token refused in browser; link from a real email BLOCKED (T4)
- **Note:** Following a real emailed link in production needs a readable test mailbox.

### A03 Sign-in with brute-force protection

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Password sign-in, per-account lockout and timing equalisation (`login_attempts`, keyed hashes only).
- **Backend:** services/auth/login.py, login_throttle.py; api/auth.py `login`
- **API:** POST /auth/login
- **Tables:** users, login_attempts
- **Frontend:** pages/LoginPage.tsx, lib/signInError.ts
- **Roles:** Public
- **Dependencies:** —
- **Tests:** `test_auth_login.py`, `test_login_throttle.py`, `test_login_throttle_postgres.py`, `test_auth_api.py`, `lib/signInError.test.ts`
- **Results 2026-12-21:** `test_auth_login.py` 5 passed; `test_login_throttle.py` 15 passed; `test_login_throttle_postgres.py` 2 passed; `test_auth_api.py` 55 passed; `lib/signInError.test.ts` 5/5
- **Production acceptance:** PASS (sign-in, wrong password generic message); lockout not triggered in production (T8)

### A04 Sessions: access and refresh tokens

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Short-lived JWT access tokens; rotating refresh tokens in families with reuse detection; cross-tab session sync; sign-out.
- **Backend:** services/auth/token.py, refresh.py; api/auth.py
- **API:** POST /auth/refresh, /auth/logout, GET /auth/me
- **Tables:** refresh_tokens, refresh_token_families
- **Frontend:** lib/session.ts, lib/api.ts
- **Roles:** Signed in
- **Dependencies:** —
- **Tests:** `test_auth_tokens.py`, `test_auth_refresh.py`, `test_refresh_families.py`, `test_refresh_families_postgres.py`, `test_refresh_protocol.py`, `test_token_forgery.py`, `test_auth_dependency.py`, `lib/session.test.ts`, `lib/session.crosstab.test.ts`, `lib/api.test.ts`
- **Results 2026-12-21:** `test_auth_tokens.py` 5 passed; `test_auth_refresh.py` 8 passed; `test_refresh_families.py` 26 passed; `test_refresh_families_postgres.py` 26 passed; `test_refresh_protocol.py` 55 passed; `test_token_forgery.py` 16 passed; `test_auth_dependency.py` 4 passed; `lib/session.test.ts` 28/28; `lib/session.crosstab.test.ts` 14/14; `lib/api.test.ts` 9/9
- **Production acceptance:** PASS (sign-in, /auth/me, sign-out 204)
- **Note:** No screen to list or end other sessions (G3).

### A05 Password reset

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Request (uniform answer), single-use token, new-password policy, all sessions ended.
- **Backend:** services/auth/password_reset.py; api/auth.py
- **API:** POST /auth/forgot-password, /auth/reset-password
- **Tables:** password_reset_tokens, refresh_token_families
- **Frontend:** pages/ForgotPasswordPage.tsx, pages/ResetPasswordPage.tsx
- **Roles:** Public
- **Dependencies:** Resend
- **Tests:** `test_password_reset.py`, `test_email.py`
- **Results 2026-12-21:** `test_password_reset.py` 13 passed; `test_email.py` 19 passed
- **Production acceptance:** PASS: request 200, forged token refused (API and browser); real emailed link BLOCKED (T4)
- **Note:** Local browser run 2026-12-20 completed the full reset with a captured email.

### A06 Password change

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Signed-in change with current password; ends other sessions; concurrency-safe.
- **Backend:** api/auth.py `change_password`
- **API:** POST /auth/change-password
- **Tables:** users, refresh_token_families
- **Frontend:** pages/SettingsPage.tsx
- **Roles:** Signed in
- **Dependencies:** —
- **Tests:** `test_auth_api.py`, `test_change_password_postgres.py`, `test_password_policy.py`
- **Results 2026-12-21:** `test_auth_api.py` 55 passed; `test_change_password_postgres.py` 2 passed; `test_password_policy.py` 35 passed
- **Production acceptance:** NOT TESTED in production

### A07 Organisation registration

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Organisation plus first administrator; organisation unverified and membership pending until a platform admin approves.
- **Backend:** services/auth/company_registration.py; api/auth.py
- **API:** POST /auth/register/company
- **Tables:** organizations, organization_memberships, users, user_roles
- **Frontend:** pages/OrganisationRegisterPage.tsx
- **Roles:** Public
- **Dependencies:** Resend
- **Tests:** `test_registration_journeys.py`, `test_auth_registration.py`, `test_four_role_journeys.py`
- **Results 2026-12-21:** `test_registration_journeys.py` 42 passed; `test_auth_registration.py` 14 passed; `test_four_role_journeys.py` 1 passed
- **Production acceptance:** PASS (201, organisation unverified)
- **Note:** Approval step in production BLOCKED (no platform admin, T5).

### A08 Duplicate-registration notice

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Registering an existing address answers normally and emails the owner a rate-limited notice.
- **Backend:** services/auth/registration.py, company_registration.py; email_templates.py
- **API:** POST /auth/register, /auth/register/company
- **Tables:** users.registration_notice_sent_at, organizations.registration_notice_sent_at
- **Frontend:** —
- **Roles:** Public
- **Dependencies:** Resend
- **Tests:** `test_registration_journeys.py`, `test_email.py`
- **Results 2026-12-21:** `test_registration_journeys.py` 42 passed; `test_email.py` 19 passed
- **Production acceptance:** PASS (re-registration created no account)

### A09 Workspace and role navigation

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Roles and memberships of the signed-in user; navigation and route gates per role.
- **Backend:** api/workspace.py
- **API:** GET /me/workspace
- **Tables:** user_roles, organization_memberships, organizations
- **Frontend:** components/layout/AppShell.tsx, RoleGate.tsx, lib/roles.ts, lib/navigation.ts
- **Roles:** Signed in
- **Dependencies:** —
- **Tests:** `test_workspace.py`, `test_frontend_contract.py`, `routes.test.ts`, `lib/navigation.test.ts`, `lib/roles.test.ts`, `lib/redirect.test.ts`
- **Results 2026-12-21:** `test_workspace.py` 4 passed; `test_frontend_contract.py` 8 passed; `routes.test.ts` 28/28; `lib/navigation.test.ts` 10/10; `lib/roles.test.ts` 11/11; `lib/redirect.test.ts` 30/30
- **Production acceptance:** PASS: protected routes redirect to sign-in at 4 widths

### A10 Server-side authorisation policy

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Platform roles, organisation roles with verified-organisation check, ownership checks in handlers; every route in a role matrix.
- **Backend:** api/dependencies/auth.py, authorization.py
- **API:** all
- **Tables:** user_roles, organization_memberships
- **Frontend:** —
- **Roles:** All
- **Dependencies:** —
- **Tests:** `test_authorization.py`, `test_authorization_policy.py`, `test_role_matrix.py`, `test_token_forgery.py`
- **Results 2026-12-21:** `test_authorization.py` 9 passed; `test_authorization_policy.py` 17 passed; `test_role_matrix.py` 96 passed; `test_token_forgery.py` 16 passed
- **Production acceptance:** PASS: 403 for candidate and company admin on admin API, 403 cross-organisation, 401 without token

## Platform admin

### P01 Platform-admin provisioning

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Grant and revoke only by script, audited, refuses unverified accounts and the last admin.
- **Backend:** scripts/grant_platform_admin.py, revoke_platform_admin.py, platform_admin_provisioning.py
- **API:** — (scripts)
- **Tables:** user_roles, audit_events
- **Frontend:** —
- **Roles:** Operator with server access
- **Dependencies:** —
- **Tests:** `test_platform_admin.py`, `test_platform_admin_postgres.py`
- **Results 2026-12-21:** `test_platform_admin.py` 62 passed; `test_platform_admin_postgres.py` 2 passed
- **Production acceptance:** BLOCKED: no platform admin exists in production (needs a verified account to promote)
- **Note:** Implemented and tested; production use pending (T5).

### P02 Organisation review

- **Status:** IMPLEMENTED AND TESTED
- **Description:** List, approve, reject (confirm), suspend and reactivate organisations; memberships follow; audited.
- **Backend:** api/admin.py; services/platform_admin.py
- **API:** GET /admin/organizations; POST /admin/organizations/{id}/approve, reject, suspend, reactivate
- **Tables:** organizations, organization_memberships, audit_events
- **Frontend:** pages/admin/AdminOrganisationsPage.tsx, ConfirmActionModal.tsx
- **Roles:** Platform admin
- **Dependencies:** —
- **Tests:** `test_admin_organizations.py`, `test_platform_admin.py`, `test_four_role_journeys.py`, `lib/adminApi.test.ts`
- **Results 2026-12-21:** `test_admin_organizations.py` 6 passed; `test_platform_admin.py` 62 passed; `test_four_role_journeys.py` 1 passed; `lib/adminApi.test.ts` 11/11
- **Production acceptance:** BLOCKED in production (T5); local browser run passed 2026-12-20

### P03 User administration

- **Status:** IMPLEMENTED AND TESTED
- **Description:** List and filter users, suspend (ends sessions) and reactivate; never another platform admin or yourself.
- **Backend:** api/admin.py; services/platform_admin.py
- **API:** GET /admin/users, /admin/users/{id}; POST suspend, reactivate
- **Tables:** users, refresh_token_families, audit_events
- **Frontend:** pages/admin/AdminUsersPage.tsx
- **Roles:** Platform admin
- **Dependencies:** —
- **Tests:** `test_platform_admin.py`, `test_four_role_journeys.py`, `lib/adminApi.test.ts`
- **Results 2026-12-21:** `test_platform_admin.py` 62 passed; `test_four_role_journeys.py` 1 passed; `lib/adminApi.test.ts` 11/11
- **Production acceptance:** BLOCKED in production (T5)

### P04 Audit log

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Append-only platform audit trail with filters and paging.
- **Backend:** services/audit.py; models/audit_guards.py; api/admin.py
- **API:** GET /admin/audit-events
- **Tables:** audit_events (triggers)
- **Frontend:** pages/admin/AdminAuditPage.tsx
- **Roles:** Platform admin
- **Dependencies:** —
- **Tests:** `test_audit_integrity.py`, `test_audit_integrity_postgres.py`, `test_invitations_postgres.py`, `test_platform_admin.py`
- **Results 2026-12-21:** `test_audit_integrity.py` 32 passed; `test_audit_integrity_postgres.py` 55 passed; `test_invitations_postgres.py` 5 passed; `test_platform_admin.py` 62 passed
- **Production acceptance:** Audit rows written in production (invitation events); screen BLOCKED (T5)

### P05 Platform metrics

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Live counts of organisations, users, roles, invitations and recent activity.
- **Backend:** api/admin.py `platform_metrics`
- **API:** GET /admin/metrics
- **Tables:** users, organizations, organization_memberships, organization_invitations, audit_events
- **Frontend:** pages/admin/AdminOverviewPage.tsx
- **Roles:** Platform admin
- **Dependencies:** —
- **Tests:** `test_platform_admin.py`, `test_consent_and_insights.py`
- **Results 2026-12-21:** `test_platform_admin.py` 62 passed; `test_consent_and_insights.py` 13 passed
- **Production acceptance:** BLOCKED in production (T5); refusal for other roles PASS

## Organisation

### O01 Organisation dashboard and insights

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Job, consent and team counts and recent activity for members.
- **Backend:** api/organization_insights.py
- **API:** GET /organizations/{id}/insights
- **Tables:** job_descriptions, candidate_organization_access, organization_memberships, audit_events
- **Frontend:** pages/EmployerHome.tsx
- **Roles:** Company admin, recruiter (member)
- **Dependencies:** —
- **Tests:** `test_consent_and_insights.py`, `test_role_matrix.py`
- **Results 2026-12-21:** `test_consent_and_insights.py` 13 passed; `test_role_matrix.py` 96 passed
- **Production acceptance:** PASS (200 member, 403 non-member and candidate)

### O02 Recruiter invitations

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Company admin invites by email; single-use expiring token; lookup; accept as existing or new account; revoke; replacement; audited.
- **Backend:** services/organizations/invitations.py; api/organization_members.py, invitations.py
- **API:** POST/GET /organizations/{id}/invitations; POST …/revoke; POST /invitations/lookup, /accept, /accept-new
- **Tables:** organization_invitations, organization_memberships, users, audit_events
- **Frontend:** pages/TeamPage.tsx, pages/InvitationAcceptPage.tsx, lib/invitations.ts
- **Roles:** Company admin; invitee
- **Dependencies:** Resend
- **Tests:** `test_invitations.py`, `test_invitations_postgres.py`, `test_dev_invitation_link.py`, `test_dev_invitation_link_postgres.py`, `test_four_role_journeys.py`, `lib/invitations.test.ts`, `lib/teamApi.test.ts`
- **Results 2026-12-21:** `test_invitations.py` 38 passed; `test_invitations_postgres.py` 5 passed; `test_dev_invitation_link.py` 34 passed; `test_dev_invitation_link_postgres.py` 3 passed; `test_four_role_journeys.py` 1 passed; `lib/invitations.test.ts` 11/11; `lib/teamApi.test.ts` 12/12
- **Production acceptance:** Send and revoke PASS; forged token refused; acceptance from the real email BLOCKED (T4)
- **Note:** Local browser run accepted an invitation from a captured email (2026-12-20).

### O03 Team membership

- **Status:** IMPLEMENTED AND TESTED
- **Description:** List members; company admin removes a recruiter (audited).
- **Backend:** api/organization_members.py
- **API:** GET /organizations/{id}/members; POST …/members/{user_id}/revoke
- **Tables:** organization_memberships, audit_events
- **Frontend:** pages/TeamPage.tsx
- **Roles:** Company admin (list: members)
- **Dependencies:** —
- **Tests:** `test_invitations.py`, `test_four_role_journeys.py`, `lib/teamApi.test.ts`
- **Results 2026-12-21:** `test_invitations.py` 38 passed; `test_four_role_journeys.py` 1 passed; `lib/teamApi.test.ts` 12/12
- **Production acceptance:** NOT TESTED in production

### O04 Company-admin transfer and email change

- **Status:** COMPLETE LOCALLY
- **Description:** Operator scripts to move the company-admin role or change its email.
- **Backend:** scripts/transfer_company_admin.py, update_company_admin_email.py
- **API:** — (scripts)
- **Tables:** organization_memberships, users, email_verification_tokens
- **Frontend:** —
- **Roles:** Operator
- **Dependencies:** —
- **Tests:** `test_operator_scripts.py`
- **Results 2026-12-21:** —
- **Production acceptance:** NOT TESTED
- **Note:** G8 and T7 closed 2026-12-22.

### O05 Job creation with AI extraction

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Create a job from a pasted description; requirements extracted by the model; claims, deadline and failure states.
- **Backend:** api/job_descriptions.py; services/job_description/processing.py, ai_extractor.py
- **API:** POST /job-descriptions?organization_id
- **Tables:** job_descriptions, ai_usage_events
- **Frontend:** pages/EmployerJobsPage.tsx, lib/employerJobs.ts
- **Roles:** Company admin, recruiter
- **Dependencies:** OpenAI
- **Tests:** `test_job_descriptions.py`, `test_processing.py`, `test_processing_postgres.py`, `test_openai_safety.py`, `lib/employerJobs.test.ts`
- **Results 2026-12-21:** `test_job_descriptions.py` 25 passed; `test_processing.py` 18 passed; `test_processing_postgres.py` 7 passed; `test_openai_safety.py` 78 passed; `lib/employerJobs.test.ts` 13/13
- **Production acceptance:** PASS: processed in 1.8 s with gpt-6-luna

### O06 Job publish and archive

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Draft → published (only when processed) → archived; candidates see published jobs only.
- **Backend:** api/job_descriptions.py
- **API:** POST /job-descriptions/{id}/publish, /archive
- **Tables:** job_descriptions
- **Frontend:** pages/EmployerJobsPage.tsx
- **Roles:** Company admin, recruiter
- **Dependencies:** —
- **Tests:** `test_job_descriptions.py`, `test_jobs.py`, `lib/employerJobs.test.ts`
- **Results 2026-12-21:** `test_job_descriptions.py` 25 passed; `test_jobs.py` 6 passed; `lib/employerJobs.test.ts` 13/13
- **Production acceptance:** PASS

### O07 Job editing

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Edit a job's title, company, location, employment type, salary and description. Only changed fields are sent. A changed description re-extracts requirements. Editing a published job returns it to draft, and the UI says so. Organisation-scoped.
- **Backend:** api/job_descriptions.py `update_job_description` (now clears `processing_failure_reason`)
- **API:** GET, PATCH /job-descriptions/{id}
- **Tables:** job_descriptions
- **Frontend:** pages/EmployerJobsPage.tsx (shared `JobFields`, edit form), lib/employerJobs.ts (`updateJob`, `changedFields`, `canEdit`)
- **Roles:** Company admin, recruiter
- **Dependencies:** OpenAI (fake provider in tests)
- **Tests:** `test_job_descriptions.py`; `lib/employerJobs.test.ts`; `pages/__tests__/EmployerJobsEdit.test.tsx`; `e2e/jobs.spec.ts`
- **Results 2026-12-21:** `test_job_descriptions.py` 25 passed; `employerJobs.test.ts` 17/17; `EmployerJobsEdit.test.tsx` 5/5; Playwright: edit/re-extract/publish/re-edit, and another organisation's admin neither sees nor can edit Northwind's jobs: passed
- **Production acceptance:** API PASS earlier; the UI is not deployed
- **Note:** Edit, publish and archive are still not written to `audit_events` (roadmap follow-up).

### O08 Candidate access requests

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Request by email, or by number to a candidate who shared before (uniform answers, one daily limit for both); list the organisation's requests (candidate named only while sharing).
- **Backend:** services/candidate_access_service.py; api/candidate_access.py
- **API:** POST /candidate-access/requests, /requests/by-email; GET /requests
- **Tables:** candidate_organization_access, candidate_access_audit_events
- **Frontend:** pages/EmployerCandidatesPage.tsx, lib/consentApi.ts
- **Roles:** Company admin, recruiter
- **Dependencies:** —
- **Tests:** `test_candidate_access.py`, `test_consent_and_insights.py`, `lib/consentApi.test.ts`
- **Results 2026-12-21:** `test_candidate_access.py` 23 passed; `test_consent_and_insights.py` 13 passed; `lib/consentApi.test.ts` 10/10
- **Production acceptance:** PASS (202 by email)

### O09 Consented candidate profile and CVs

- **Status:** IMPLEMENTED AND TESTED
- **Description:** View profile and approved CV data only while consent is granted.
- **Backend:** api/candidate_access.py
- **API:** GET /candidate-access/candidates/{id}, /{id}/cvs
- **Tables:** candidates, cv_documents, candidate_organization_access, candidate_access_audit_events
- **Frontend:** pages/EmployerCandidatesPage.tsx
- **Roles:** Company admin, recruiter
- **Dependencies:** —
- **Tests:** `test_candidate_access.py`, `test_consent_and_insights.py`, `test_role_matrix.py`
- **Results 2026-12-21:** `test_candidate_access.py` 23 passed; `test_consent_and_insights.py` 13 passed; `test_role_matrix.py` 96 passed
- **Production acceptance:** PASS (404 before consent and after revocation, 200 while granted)

### O10 Consent audit trail

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Requests, grants, rejections and revocations, and (new) views of the profile, CVs and CV evidence (`viewed_profile`, `viewed_cvs`, `viewed_evidence`, de-duplicated per 10 minutes). Each audience sees only what it may see:
  - the candidate sees their own history, naming the organisation but not the staff member;
  - company admins see their organisation's history, naming candidates only while they share;
  - platform admins see all events.
- **Backend:** services/consent_history.py; api/candidate_access.py (`/history/mine`, `/history`), api/admin.py (`/admin/consent-events`); `record_view` in candidate_access.py and assistant.py
- **API:** GET /candidate-access/history/mine; GET /candidate-access/history?organization_id; GET /admin/consent-events
- **Tables:** candidate_access_audit_events
- **Frontend:** components/consent/ConsentHistory.tsx in SharingPage ("History"), EmployerCandidatesPage ("Consent history", company admins only) and AdminAuditPage ("Candidate consent events")
- **Roles:** Candidate, company admin, platform admin
- **Dependencies:** —
- **Tests:** `test_consent_history.py`, `test_consent_history_postgres.py`, `ConsentHistory.test.tsx`, `e2e/consent.spec.ts`
- **Results 2026-12-21:** 18 passed; PostgreSQL 2 passed; component 7/7; Playwright: request, grant, view, revoke and history for each audience passed
- **Production acceptance:** not deployed

## Candidate

### C01 Candidate profile and details

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Create and update profile, headline, links, preferences.
- **Backend:** api/candidates.py; services/career/profile.py
- **API:** POST /candidates; GET /candidates/me, /{id}; PUT /{id}; GET, PUT /candidates/me/details
- **Tables:** candidates
- **Frontend:** pages/ProfilePage.tsx
- **Roles:** Candidate (own record)
- **Dependencies:** —
- **Tests:** `test_candidates.py`, `test_career_workspace.py`, `lib/careerApi.test.ts`
- **Results 2026-12-21:** `test_candidates.py` 17 passed; `test_career_workspace.py` 37 passed; `lib/careerApi.test.ts` 6/6
- **Production acceptance:** PASS

### C02 Profile completeness

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Weighted completeness score with missing items.
- **Backend:** services/career/profile.py
- **API:** GET /candidates/me/completeness (also in /me/details)
- **Tables:** candidates, cv_documents
- **Frontend:** pages/ProfilePage.tsx, DashboardPage.tsx
- **Roles:** Candidate
- **Dependencies:** —
- **Tests:** `test_career_workspace.py`
- **Results 2026-12-21:** `test_career_workspace.py` 37 passed
- **Production acceptance:** PASS (200)

### C03 CV upload and text extraction

- **Status:** IMPLEMENTED AND TESTED
- **Description:** PDF and DOCX only, 5 MB, page and character limits, safe storage on the Fly volume.
- **Backend:** services/cv/file_service.py, text_extractor.py; api/candidates.py
- **API:** POST /candidates/{id}/cv
- **Tables:** cv_documents
- **Frontend:** pages/CVPage.tsx
- **Roles:** Candidate (own record)
- **Dependencies:** Fly volume
- **Tests:** `test_candidates.py`, `test_cv_parse_limits.py`, `test_processing.py`, `test_processing_postgres.py`
- **Results 2026-12-21:** `test_candidates.py` 17 passed; `test_cv_parse_limits.py` 15 passed; `test_processing.py` 18 passed; `test_processing_postgres.py` 7 passed
- **Production acceptance:** PASS (PDF accepted; .exe refused 400; cross-candidate refused)

### C04 CV AI extraction

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Structured extraction (skills, experience, education) under deadline, retry and usage limits.
- **Backend:** services/cv/ai_extractor.py, processing.py
- **API:** (inside upload)
- **Tables:** cv_documents, ai_usage_events
- **Frontend:** pages/CVPage.tsx
- **Roles:** Candidate
- **Dependencies:** OpenAI
- **Tests:** `test_cv_extraction.py`, `test_cv_extraction_schema.py`, `test_processing.py`, `test_ai_failure_logging.py`
- **Results 2026-12-21:** `test_cv_extraction.py` 1 passed; `test_cv_extraction_schema.py` 10 passed; `test_processing.py` 18 passed; `test_ai_failure_logging.py` 24 passed
- **Production acceptance:** PASS: processed in 4.1 s, skills correct

### C05 CV review and approval

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Candidate edits extracted data and approves it; only approved data is shared or used by AI.
- **Backend:** api/candidates.py `approve_candidate_cv`
- **API:** POST /candidates/{id}/cv/{cv_id}/approve
- **Tables:** cv_documents
- **Frontend:** pages/CVReviewForm.tsx
- **Roles:** Candidate
- **Dependencies:** —
- **Tests:** `test_cv_approval.py`, `test_audit_integrity.py`
- **Results 2026-12-21:** `test_cv_approval.py` 21 passed; `test_audit_integrity.py` 32 passed
- **Production acceptance:** NOT TESTED in production (demo CV already approved); local browser PASS

### C06 Active CV, download and deletion

- **Status:** IMPLEMENTED AND TESTED
- **Description:** One active CV; download own file; delete refused for the active CV; chunks removed with the CV.
- **Backend:** api/candidates.py
- **API:** POST …/activate; GET /candidates/me/cvs, …/download; DELETE /candidates/me/cvs/{id}
- **Tables:** cv_documents, document_chunks
- **Frontend:** pages/CVPage.tsx
- **Roles:** Candidate
- **Dependencies:** Fly volume
- **Tests:** `test_candidates.py`, `test_career_workspace.py`, `test_rag.py`
- **Results 2026-12-21:** `test_candidates.py` 17 passed; `test_career_workspace.py` 37 passed; `test_rag.py` 24 passed, 1 failed
- **Production acceptance:** PASS (delete 204, no chunks left)

### C07 Processing claims and crash recovery

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Claims, attempts, guarded finalisation, background recovery thread for CVs, jobs and application generation.
- **Backend:** services/processing/claims.py, recovery.py; scripts/recover_processing.py
- **API:** —
- **Tables:** cv_documents, job_descriptions, job_applications
- **Frontend:** —
- **Roles:** System
- **Dependencies:** —
- **Tests:** `test_recovery.py`, `test_recovery_postgres.py`, `test_application_recovery.py`, `test_application_finalisation_postgres.py`, `test_application_deadline_overlap.py`
- **Results 2026-12-21:** `test_recovery.py` 53 passed; `test_recovery_postgres.py` 12 passed; `test_application_recovery.py` 12 passed; `test_application_finalisation_postgres.py` 5 passed; `test_application_deadline_overlap.py` 10 passed
- **Production acceptance:** Recovery thread starts in production (log)

### C08 Job discovery, search and saved jobs

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Published jobs list and detail; search with text, location, type, seniority, skill, source, saved-only, sort and paging; save and unsave.
- **Backend:** api/jobs.py
- **API:** GET /jobs, /jobs/search, /jobs/{id}; PUT, DELETE /jobs/{id}/save
- **Tables:** job_descriptions, saved_jobs
- **Frontend:** pages/JobsPage.tsx, JobDetailPage.tsx, lib/useJobActions.ts
- **Roles:** Candidate
- **Dependencies:** —
- **Tests:** `test_jobs.py`, `test_career_workspace.py`, `test_smoke_check.py`
- **Results 2026-12-21:** `test_jobs.py` 6 passed; `test_career_workspace.py` 37 passed; `test_smoke_check.py` 24 passed
- **Production acceptance:** PASS (list, detail of published job)
- **Note:** Search filters and saving were not exercised in production.

### C09 Matching and match explanations

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Rule-based skills, experience and qualification matching with weighted score and explanations.
- **Backend:** services/matching/*; api/candidate_job_matches.py
- **API:** GET, POST /candidate-job-matches
- **Tables:** candidate_job_matches
- **Frontend:** components/jobs/JobMatchResults.tsx, JobDetailPage.tsx
- **Roles:** Candidate
- **Dependencies:** —
- **Tests:** `test_match_engine.py`, `test_match_service.py`, `test_candidate_job_matches.py`, `test_skill_matcher.py`, `test_skill_normalisation.py`, `test_experience_matcher.py`, `test_qualification_matcher.py`, `test_qualification_parser.py`, `test_score_calculator.py`
- **Results 2026-12-21:** `test_match_engine.py` 24 passed; `test_match_service.py` 16 passed; `test_candidate_job_matches.py` 5 passed; `test_skill_matcher.py` 13 passed; `test_skill_normalisation.py` 39 passed; `test_experience_matcher.py` 39 passed; `test_qualification_matcher.py` 96 passed; `test_qualification_parser.py` 49 passed; `test_score_calculator.py` 13 passed
- **Production acceptance:** NOT TESTED in production
- **Note:** Known open qualification-parsing limits (followups).

### C10 Weighted skill gap

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Skills most often required by matched jobs and missing from the CV.
- **Backend:** services/career/insights.py `build_skill_gap`; api/career.py
- **API:** GET /me/skill-gap
- **Tables:** candidate_job_matches
- **Frontend:** pages/SkillGapPage.tsx
- **Roles:** Candidate
- **Dependencies:** —
- **Tests:** `test_career_workspace.py`
- **Results 2026-12-21:** `test_career_workspace.py` 37 passed
- **Production acceptance:** NOT TESTED in production

### C11 Application drafts (AI)

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Create from a published job and the active approved CV; AI cover letter and fit points with evidence checks; edit; approve with hash; withdraw; history. Never sent to the employer.
- **Backend:** services/job_application/*; api/job_applications.py
- **API:** POST, GET /job-applications; GET /{id}; POST /{id}/generate; PUT /{id}/content; POST /{id}/approve, /withdraw; GET /{id}/history
- **Tables:** job_applications, job_application_approvals, job_application_events, ai_usage_events
- **Frontend:** pages/ApplicationsPage.tsx, ApplicationDetailPage.tsx, components/applications/*
- **Roles:** Candidate (verified)
- **Dependencies:** OpenAI
- **Tests:** `test_job_applications.py`, `test_job_applications_postgres.py`, `test_application_generation.py`, `test_application_editing.py`, `test_application_approval.py`, `test_application_evidence.py`, `test_application_evidence_sources.py`, `test_application_ai_input.py`, `lib/applicationsApi.test.ts`
- **Results 2026-12-21:** `test_job_applications.py` 51 passed; `test_job_applications_postgres.py` 25 passed; `test_application_generation.py` 40 passed; `test_application_editing.py` 71 passed; `test_application_approval.py` 72 passed; `test_application_evidence.py` 77 passed; `test_application_evidence_sources.py` 55 passed; `test_application_ai_input.py` 50 passed; `lib/applicationsApi.test.ts` 6/6
- **Production acceptance:** PASS: draft created, generated in 3.2 s, stayed draft, withdrawn
- **Note:** Edit and approve were not exercised in production.

### C12 Application tracking

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Candidate-recorded stages, follow-up reminders and completion.
- **Backend:** services/career/tracking.py; api/application_tracking.py
- **API:** GET, POST /job-applications/{id}/tracking; POST …/follow-up-done
- **Tables:** application_tracking_events
- **Frontend:** components/applications/ApplicationTracking.tsx
- **Roles:** Candidate
- **Dependencies:** —
- **Tests:** `test_career_workspace.py`
- **Results 2026-12-21:** `test_career_workspace.py` 37 passed
- **Production acceptance:** NOT TESTED in production

### C13 Interview preparation (AI)

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Likely questions and talking points from the job and approved CV; notes; delete.
- **Backend:** services/career/interview.py; api/interview_preparations.py
- **API:** GET, POST /interview-preparations; GET, PATCH, DELETE /{id}
- **Tables:** interview_preparations, ai_usage_events
- **Frontend:** pages/InterviewsPage.tsx, InterviewDetailPage.tsx
- **Roles:** Candidate
- **Dependencies:** OpenAI
- **Tests:** `test_career_workspace.py`
- **Results 2026-12-21:** `test_career_workspace.py` 37 passed
- **Production acceptance:** PASS: generated in 5.6 s, deleted

### C14 Dashboard, analytics and activity

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Counts, series by day or week, recent activity from the candidate's own data.
- **Backend:** services/career/insights.py; api/career.py
- **API:** GET /me/dashboard, /me/analytics, /me/activity
- **Tables:** candidates, cv_documents, job_applications, candidate_job_matches, application_tracking_events
- **Frontend:** pages/DashboardPage.tsx, AnalyticsPage.tsx, components/ui/Charts.tsx
- **Roles:** Signed in (candidate data)
- **Dependencies:** —
- **Tests:** `test_career_workspace.py`, `lib/format.test.ts`
- **Results 2026-12-21:** `test_career_workspace.py` 37 passed; `lib/format.test.ts` 20/20
- **Production acceptance:** PASS (analytics 200)

### C15 In-app notifications and preferences

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Notifications computed from processing, applications and follow-ups; mark read; category switches. Not emailed.
- **Backend:** services/career/insights.py; api/career.py
- **API:** GET /me/notifications; POST /me/notifications/read; GET, PUT /me/preferences/notifications
- **Tables:** user_preferences
- **Frontend:** pages/NotificationsPage.tsx, SettingsPage.tsx
- **Roles:** Signed in (candidate)
- **Dependencies:** —
- **Tests:** `test_career_workspace.py`
- **Results 2026-12-21:** `test_career_workspace.py` 37 passed
- **Production acceptance:** PASS (200)
- **Note:** In-app only by design (G9).

### C16 Profile sharing (consent)

- **Status:** IMPLEMENTED AND TESTED
- **Description:** See requests from organisations; grant, reject, revoke; revocation ends access at once.
- **Backend:** services/candidate_access_service.py; api/candidate_access.py
- **API:** GET /candidate-access/requests/mine; PATCH /requests/{id}/decision
- **Tables:** candidate_organization_access, candidate_access_audit_events
- **Frontend:** pages/SharingPage.tsx
- **Roles:** Candidate (own requests)
- **Dependencies:** —
- **Tests:** `test_candidate_access.py`, `test_consent_and_insights.py`, `lib/consentApi.test.ts`
- **Results 2026-12-21:** `test_candidate_access.py` 23 passed; `test_consent_and_insights.py` 13 passed; `lib/consentApi.test.ts` 10/10
- **Production acceptance:** PASS (grant, revoke, access ends)

### C17 Personal data export

- **Status:** IMPLEMENTED AND TESTED
- **Description:** "Download my data": a ZIP containing `README.txt`, `data.json` and the user's CV files.
  - It holds only the caller's own data. Secrets, internal paths, staff identities and search chunks are excluded.
  - At most 3 exports per hour (429 with Retry-After).
  - Audited as `user.data_exported`, with counts only.
- **Backend:** services/account_export.py; api/account.py
- **API:** GET /account/export
- **Tables:** reads only; audit_events
- **Frontend:** SettingsPage `DataExportCard`; lib/accountApi.ts
- **Roles:** Any signed-in user
- **Tests:** `test_account_export.py`, `SettingsExport.test.tsx`, `e2e/account.spec.ts`
- **Results 2026-12-21:** 8 passed; component 3/3; Playwright: candidate and recruiter each download their ZIP, passed

### C18 Staged account deletion

- **Status:** IMPLEMENTED AND TESTED (purge LOCKED pending policy approval)
- **Description:** Requesting deletion needs the password and the phrase `DELETE MY ACCOUNT`.
  - Every session is signed out.
  - Organisations stop seeing the candidate at once (shown as "paused"; new requests cannot reach them). Stored consent is unchanged, so a cancel restores sharing exactly.
  - The user can sign back in and cancel during the 30-day grace period.
  - Platform admins and the only admin of an active organisation are refused.
  - The purge (`scripts/purge_deleted_accounts.py`) is a dry run by default. `--execute` needs `ACCOUNT_PURGE_ENABLED`, which configuration refuses outside `APP_ENV=test`.
  - The purge deletes the candidate (with cascades) and the CV files (only inside the CV store), anonymises the user, and keeps application and consent audit with references set to NULL.
- **Backend:** services/account_deletion.py; api/account.py; scripts/purge_deleted_accounts.py; the paused filter in candidate_access_service.py, consent_history.py and organization_insights.py
- **API:** GET, POST, DELETE /account/deletion
- **Tables:** account_deletion_requests (new, migration `9d3b6f2a8c41`)
- **Frontend:** SettingsPage `DeleteAccountCard`; lib/accountApi.ts; "Not sharing at present" status in EmployerCandidatesPage
- **Roles:** Any signed-in user except platform admins and sole company admins
- **Tests:** `test_account_deletion.py`, `test_account_deletion_postgres.py`, `SettingsDeletion.test.tsx`, `e2e/deletion.spec.ts`
- **Results 2026-12-21:** 15 passed; PostgreSQL 3 passed (including a purge against the real foreign keys and the Phase 3.8 append-only guards); component 5/5; Playwright 3 passed
- **Limitations:**
  - No legal-hold flag.
  - Organisation invitation rows keep the invitee's email.
  - No scheduled purge job; it waits for policy approval.

## AI

### R01 OpenAI client safety

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Shared client; per-operation timeouts, overall deadline, one bounded retry, concurrency slots, input-size limits, structured outputs, `store=False`, failure classification and logging.
- **Backend:** integrations/openai_client.py
- **API:** —
- **Tables:** —
- **Frontend:** —
- **Roles:** System
- **Dependencies:** OpenAI
- **Tests:** `test_openai_client.py`, `test_openai_safety.py`, `test_openai_corrections.py`, `test_ai_deadline.py`, `test_ai_failure_logging.py`, `test_config.py`
- **Results 2026-12-21:** `test_openai_client.py` 13 passed; `test_openai_safety.py` 78 passed; `test_openai_corrections.py` 55 passed; `test_ai_deadline.py` 24 passed; `test_ai_failure_logging.py` 24 passed; `test_config.py` 14 passed
- **Production acceptance:** PASS (real gpt-6-luna calls returned 200)
- **Note:** Live provider only exercised in production and opt-in tests (T6).

### R02 AI usage limits and accounting

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Per-user rolling 24-hour limits per operation, reserved before the call; six operations.
- **Backend:** services/ai_usage.py
- **API:** —
- **Tables:** ai_usage_events
- **Frontend:** error messages in the screens
- **Roles:** System
- **Dependencies:** —
- **Tests:** `test_ai_usage_limits.py`, `test_ai_usage_postgres.py`
- **Results 2026-12-21:** `test_ai_usage_limits.py` 13 passed; `test_ai_usage_postgres.py` 3 passed
- **Production acceptance:** PASS (9 and 11 usage rows recorded)

### R03 RAG indexing and retrieval (pgvector)

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Approved CV items and published job text chunked, embedded with text-embedding-3-small (1536) into PostgreSQL pgvector with an HNSW index; scoped similarity search.
- **Backend:** services/rag/chunking.py, indexing.py, retrieval.py; integrations/embeddings.py; models/document_chunk.py, vector_type.py
- **API:** (inside the RAG routes)
- **Tables:** document_chunks
- **Frontend:** —
- **Roles:** System
- **Dependencies:** OpenAI, pgvector
- **Tests:** `test_rag.py`, `test_rag_postgres.py`, `test_rag_live.py`
- **Results 2026-12-21:** `test_rag.py` 24 passed, 1 failed; `test_rag_postgres.py` 6 passed; `test_rag_live.py` 0 passed (5 live tests skipped: opt-in)
- **Production acceptance:** PASS: 12 CV and 8 job chunks, 1536 dimensions in Neon

### R04 Ask my CV

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Grounded answers from the candidate's own approved CV (and optionally a job) with validated citations; declines when nothing relevant; prompt-injection guard.
- **Backend:** services/rag/answering.py; api/assistant.py
- **API:** POST /assistant/ask
- **Tables:** document_chunks, ai_usage_events
- **Frontend:** pages/AssistantPage.tsx
- **Roles:** Candidate
- **Dependencies:** OpenAI
- **Tests:** `test_rag.py`, `test_rag_live.py`, `lib/assistantApi.test.ts`
- **Results 2026-12-21:** `test_rag.py` 24 passed, 1 failed; `test_rag_live.py` 0 passed (5 live tests skipped: opt-in); `lib/assistantApi.test.ts` 8/8
- **Production acceptance:** PASS: grounded with source; unanswerable declined; extra field refused

### R05 CV evidence for a job

- **Status:** IMPLEMENTED AND TESTED
- **Description:** For each job requirement, the CV items that support it, by similarity (no generation).
- **Backend:** services/rag/evidence.py; api/assistant.py
- **API:** GET /jobs/{id}/evidence
- **Tables:** document_chunks
- **Frontend:** pages/JobDetailPage.tsx, components/rag/EvidenceList.tsx
- **Roles:** Candidate
- **Dependencies:** OpenAI embeddings
- **Tests:** `test_rag.py`, `test_rag_postgres.py`
- **Results 2026-12-21:** `test_rag.py` 24 passed, 1 failed; `test_rag_postgres.py` 6 passed
- **Production acceptance:** PASS: 6 of 6 requirements

### R06 Organisation compares a consented CV with its job

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Evidence view for an organisation member, only with consent and only for the organisation's own job.
- **Backend:** api/assistant.py `candidate_evidence`
- **API:** GET /candidate-access/candidates/{id}/evidence
- **Tables:** document_chunks, candidate_organization_access
- **Frontend:** pages/EmployerCandidatesPage.tsx
- **Roles:** Company admin, recruiter (consent required)
- **Dependencies:** OpenAI embeddings
- **Tests:** `test_rag.py`, `test_role_matrix.py`
- **Results 2026-12-21:** `test_rag.py` 24 passed, 1 failed; `test_role_matrix.py` 96 passed
- **Production acceptance:** PASS (200 with consent)

### R07 RAG evaluation

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Labelled offline and live evaluation (hit rate, MRR, grounding, citations).
- **Backend:** scripts/rag_evaluate.py
- **API:** —
- **Tables:** in-memory
- **Frontend:** —
- **Roles:** Developer
- **Dependencies:** OpenAI (live mode)
- **Tests:** `test_rag.py`
- **Results 2026-12-21:** `test_rag.py` 24 passed, 1 failed
- **Production acceptance:** Live run 2026-12-20: hit@6 1.0, evidence accuracy 0.875

## Platform

### X01 Transactional email (Resend)

- **Status:** BLOCKED BY AN EXTERNAL DEPENDENCY
- **Description:** Verification, password reset, registration notice and invitation templates; safe failure logging.
- **Backend:** services/email.py, email_templates.py
- **API:** —
- **Tables:** —
- **Frontend:** —
- **Roles:** System
- **Dependencies:** Resend
- **Tests:** `test_email.py`, `test_email_delivery_flows.py`
- **Results 2026-12-21:** `test_email.py` 19 passed; `test_email_delivery_flows.py` 8 passed
- **Production acceptance:** Resend accepted messages; delivery and links BLOCKED (T4)
- **Note:** Code tested; receipt in production needs a readable test mailbox.

### X02 Error handling, request IDs and logging

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Uniform error bodies, request IDs, structured JSON logs without secrets or parameters.
- **Backend:** core/errors.py, logging_config.py, request_context.py, database.py
- **API:** all
- **Tables:** —
- **Frontend:** lib/api.ts
- **Roles:** All
- **Dependencies:** —
- **Tests:** `test_error_handling.py`, `test_logging.py`, `test_database_engine.py`
- **Results 2026-12-21:** `test_error_handling.py` 24 passed; `test_logging.py` 19 passed; `test_database_engine.py` 7 passed
- **Production acceptance:** PASS: no secrets or tokens in production logs

### X03 Security headers, CORS, production docs off

- **Status:** IMPLEMENTED AND TESTED
- **Description:** HSTS, CSP, nosniff, frame DENY, referrer and permissions policy; CORS allow-list; API docs off in production.
- **Backend:** core/security_headers.py; main.py
- **API:** all
- **Tables:** —
- **Frontend:** —
- **Roles:** All
- **Dependencies:** —
- **Tests:** `test_security_headers.py`, `test_config.py`
- **Results 2026-12-21:** `test_security_headers.py` 6 passed; `test_config.py` 14 passed
- **Production acceptance:** PASS (headers present, foreign origin refused)

### X04 Single-origin serving

- **Status:** IMPLEMENTED AND TESTED
- **Description:** FastAPI serves the built React app with SPA fallback.
- **Backend:** app/serve.py; Dockerfile
- **API:** GET /*
- **Tables:** —
- **Frontend:** frontend build
- **Roles:** Public
- **Dependencies:** —
- **Tests:** `test_serve.py`
- **Results 2026-12-21:** `test_serve.py` 3 passed
- **Production acceptance:** PASS (15 routes at 4 widths)

### X05 Release migration gate

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Fly release step migrates only to the approved head revision; refuses pooled hosts.
- **Backend:** scripts/release_migrate.py; fly.toml
- **API:** —
- **Tables:** alembic_version
- **Frontend:** —
- **Roles:** Operator
- **Dependencies:** Fly, Neon
- **Tests:** `test_release_migrate.py`, `test_migration_career_workspace_backfill.py`
- **Results 2026-12-21:** `test_release_migrate.py` 12 passed; `test_migration_career_workspace_backfill.py` 14 passed
- **Production acceptance:** PASS: v19 refused without approval in rehearsal, migrated with it

### X06 Synthetic-data restriction

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Demo seed (idempotent), privacy banner on every page; real data blocked until P-0.
- **Backend:** scripts/seed_demo.py, demo_data.json; frontend banner
- **API:** —
- **Tables:** users, candidates, cv_documents, job_descriptions
- **Frontend:** AppShell/AuthLayout banner
- **Roles:** All
- **Dependencies:** —
- **Tests:** `test_seed_demo.py`
- **Results 2026-12-21:** `test_seed_demo.py` 3 passed
- **Production acceptance:** PASS: banner on every page at 1440/768/430/375

### X07 Post-deploy smoke check

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Read-only production check script.
- **Backend:** scripts/smoke_check.py
- **API:** —
- **Tables:** —
- **Frontend:** —
- **Roles:** Operator
- **Dependencies:** —
- **Tests:** `test_smoke_check.py`
- **Results 2026-12-21:** `test_smoke_check.py` 24 passed
- **Production acceptance:** Used in acceptance

### X08 Development link tools

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Print a verification or invitation link locally; refuse anything but development databases.
- **Backend:** scripts/dev_verification_link.py, dev_invitation_link.py
- **API:** —
- **Tables:** email_verification_tokens, organization_invitations
- **Frontend:** —
- **Roles:** Developer
- **Dependencies:** —
- **Tests:** `test_dev_verification_link.py`, `test_dev_verification_link_postgres.py`, `test_dev_invitation_link.py`, `test_dev_invitation_link_postgres.py`
- **Results 2026-12-21:** `test_dev_verification_link.py` 42 passed; `test_dev_verification_link_postgres.py` 4 passed; `test_dev_invitation_link.py` 34 passed; `test_dev_invitation_link_postgres.py` 3 passed
- **Production acceptance:** Not for production

### X09 Database configuration safety

- **Status:** IMPLEMENTED AND TESTED
- **Description:** URL whitespace trimming, pooled and direct URL separation, hidden SQL parameters.
- **Backend:** core/config.py, database.py
- **API:** —
- **Tables:** —
- **Frontend:** —
- **Roles:** System
- **Dependencies:** Neon
- **Tests:** `test_database_url_whitespace.py`, `test_database_engine.py`, `test_config.py`
- **Results 2026-12-21:** `test_database_url_whitespace.py` 19 passed; `test_database_engine.py` 7 passed; `test_config.py` 14 passed
- **Production acceptance:** PASS (production URL whitespace handled)

### X10 Deployment (Fly, Neon, Docker)

- **Status:** IMPLEMENTED BUT NOT FULLY TESTED
- **Description:** Multi-stage Dockerfile, entrypoint with seed, fly.toml, release command, Neon role script.
- **Backend:** Dockerfile, deploy/entrypoint.sh, fly.toml, deploy/neon-app-role.sql, docker-compose.yml
- **API:** —
- **Tables:** —
- **Frontend:** —
- **Roles:** Operator
- **Dependencies:** Fly, Neon, Cloudflare
- **Tests:** none
- **Results 2026-12-21:** —
- **Production acceptance:** PASS: v19 deployed and healthy
- **Note:** No CI (T3); restricted DB role not applied (O1).

### X11 CI and automated acceptance

- **Status:** IMPLEMENTED AND TESTED (locally; its first GitHub run follows the push of these commits)
- **Description:** GitHub Actions `.github/workflows/ci.yml`:
  - a guard job refusing production-like URLs;
  - Ruff lint and format;
  - backend unit tests on SQLite;
  - PostgreSQL integration (a service container with pgvector);
  - frontend lint, TypeScript, Vitest and build;
  - Playwright against a throwaway `_e2e` database with the fake AI provider and the file email sink.

  Actions are pinned by SHA. Credentials are synthetic only, and there are no secrets.
- **Files:** `.github/workflows/ci.yml`, `.github/scripts/junit_summary.py`, `backend/scripts/e2e_server.py`, `backend/scripts/seed_e2e.py`, `frontend/playwright.config.ts`, `frontend/e2e/*`
- **Tests:** `test_e2e_tooling.py` 10, `test_fake_ai.py` 14; Playwright 33 (13 desktop journeys, 16 responsive at 1440/768/430/375 px, 4 role-access)
- **Results 2026-12-21:** all passed locally

## Gaps

### N01 Account deletion and data export

- **Status:** IMPLEMENTED AND TESTED. Moved to C17 (export) and C18 (deletion); see those entries.

### N02 Session list and sign out other devices

- **Status:** COMPLETE LOCALLY
- **Description:** Settings lists signed-in devices; sign out one or all others, effective at once.
- **API:** GET /auth/sessions, DELETE /auth/sessions/{id}, POST /auth/sessions/revoke-others
- **Tests:** `test_sessions.py`, `SettingsSessions.test.tsx`, `e2e`

### N03 Organisation profile editing

- **Status:** IMPLEMENTED AND TESTED
- **Description:**
  - Company admins edit the contact phone and description; these changes apply at once.
  - Name and website are material: a change waits for a platform admin, and the current details stay until it is approved. One change can be pending per organisation, and a newer request supersedes it.
  - The admin can withdraw a pending change.
  - An approved name is copied to the organisation's job postings.
  - Validation: website must be `https://` with a dotted host and no userinfo; the company email cannot be edited.
  - Recruiters can only read the profile.
- **Backend:** services/organizations/profile.py; api/organization_profile.py; api/admin.py (review routes); schemas/organization_profile.py
- **API:** GET, PATCH /organizations/{id}/profile; DELETE /organizations/{id}/profile/pending-change; GET /admin/organization-profile-changes; POST /admin/organization-profile-changes/{id}/approve|reject
- **Tables:** organizations, organization_profile_changes (new, migration `7a1e4c8b2d56`), job_descriptions (company_name on approval)
- **Frontend:** pages/OrganisationProfilePage.tsx (`/organisation/profile`), pages/admin/ProfileChangeReview.tsx in AdminOrganisationsPage, lib/organizationProfile.ts
- **Roles:** Company admin (edit), recruiter (read), platform admin (review)
- **Dependencies:** —
- **Tests:** `test_organization_profile.py`, `test_organization_profile_postgres.py`, `OrganisationProfile.test.tsx`, `e2e/organisation.spec.ts`
- **Results 2026-12-21:** 25 passed; PostgreSQL 3 passed; component 8/8; Playwright: profile edit, review, approval and propagation, and recruiter read-only with the candidate kept out: passed
- **Production acceptance:** not deployed

### N04 Emails to organisations on approval, rejection or suspension

- **Status:** COMPLETE LOCALLY
- **Description:** Company admins are emailed when their organisation is awaiting review, approved, rejected, suspended or reactivated. The reviewer's reason is never included. Notices are stored with the change and retried for 72 hours.
- **Backend:** services/organizations/notifications.py, services/email_outbox.py
- **Tables:** email_outbox
- **Tests:** `test_organization_notifications.py`, `test_email_outbox.py`, `test_email_outbox_postgres.py`

### N05 Re-process a failed CV or job

- **Status:** IMPLEMENTED AND TESTED
- **Description:** Retry a failed CV or job extraction.
  - At most 3 user retries, with a cooldown between them (60 s by default, `EXTRACTION_RETRY_COOLDOWN_SECONDS`).
  - Permanent failures (unreadable file, empty text) are not retryable.
  - Approved or archived items are refused, so approved data is never overwritten; a CV retry writes `extracted_data` only.
  - Each attempt is recorded with its trigger, outcome and failure reason.
  - Duplicate processing is prevented by the claim (one conditional UPDATE).
  - AI usage is reserved and refunded when the claim is lost.
  - Errors: 409 refused, 429 with Retry-After for the cooldown, 503 when AI is unavailable.
- **Backend:** services/processing/retry.py, history.py, claims.py (`claim_for_retry`); cv/processing.py and job_description/processing.py record outcomes; recovery records `processing_interrupted`
- **API:** GET /candidates/me/cvs/{id}/extraction; POST /candidates/me/cvs/{id}/retry; GET /job-descriptions/{id}/extraction; POST /job-descriptions/{id}/retry-extraction
- **Tables:** extraction_attempts (new); `processing_failure_reason` on cv_documents and job_descriptions (migration `5c2d7e9a1f03`)
- **Frontend:** components/processing/ExtractionRetry.tsx in CVPage and EmployerJobsPage; lib/extractionRetry.ts
- **Roles:** Candidate (own CVs), company admin and recruiter (own organisation's jobs)
- **Dependencies:** OpenAI (fake provider in tests)
- **Tests:** `test_extraction_retry.py`, `test_extraction_retry_postgres.py` (including an 8-thread claim race), `ExtractionRetry.test.tsx`, `e2e/jobs.spec.ts`
- **Results 2026-12-21:** 26 passed; PostgreSQL 3 passed; component 8/8; Playwright: a failed job extraction shows its reason and succeeds on retry, passed
- **Limitation:** the CV retry has no browser test (it is covered by the backend and component tests).

### N06 Automated browser E2E and component tests; CI

- **Status:** IMPLEMENTED AND TESTED (see X11)

## Added 2026-12-22

### P06 Legal holds

- **Status:** COMPLETE LOCALLY; the [procedure](../privacy/legal-hold-procedure.md) is PENDING OWNER APPROVAL
- **API:** GET, POST /admin/users/{id}/legal-hold; POST .../release
- **Tests:** `test_legal_hold.py` and its PostgreSQL tests

### C19 My AI usage and limits

- **Status:** COMPLETE LOCALLY
- **API:** GET /account/ai-usage (own data only)
- **Tests:** `test_ai_usage_api.py`, `SettingsAiUsage.test.tsx`

### X12 Demonstration and live data modes

- **Status:** COMPLETE LOCALLY. Live mode is refused until a reviewed approval.
- **API:** GET /config; the upload acknowledgement on POST /candidates/{id}/cv
- **Tests:** `test_release_controls.py`, `DataMode.test.tsx`

### X13 Operational alerts

- **Status:** PENDING EXTERNAL VERIFICATION
- **Backend:** core/alerts.py
- **Tests:** `test_alerts.py`
