# Multi-role work: deployment-readiness report

Date: 2026-12-20. Branch `rebuild-v2`. Nothing is committed, pushed or deployed. Production (Fly `careeros-demo`, Neon) is unchanged at migration `9d3e5b7a1c20`.

## Verdict

**Not production-ready. Ready for an approved deployment to the existing synthetic-data demo once the blockers below are cleared.**

All four roles work end to end through the API, and every access rule is covered by tests that were run and passed. That is not the same as production-ready. Blockers 1 to 3 below are enough on their own to stop anyone registering and using the system in production today.

### Blockers before a useful deployment

| # | Blocker | Why it blocks | Owner |
|---|---|---|---|
| 1 | **Email delivery isn't configured in production.** The `RESEND_API_KEY` Fly secret is empty and no Resend domain is verified. | Without the email, nobody can verify, so no candidate or organisation administrator can sign in. Invitations can't be delivered either. | Product owner: set the key and verify a domain |
| 2 | **There is no platform administrator in production.** | No organisation can be approved, so no company admin or recruiter can work. | Product owner: written approval, then the [provisioning runbook](platform-admin-provisioning.md) |
| 3 | **The three migrations need approval.** The approval must name `8b4e2f6a9c17`. | The release step refuses to deploy without it, which is correct. | Product owner, after release-runbook section 3 (backup and checks) |
| 4 | **Database role permissions are unconfirmed for the new tables.** | If the app connects as the restricted `careeros_app` role, the three new tables get its permissions only if default privileges exist for the role that runs the migration. Otherwise sign-in fails, because it writes `login_attempts`. | Check after migrating (see the deployment gaps below) |

### Conditions for real (non-synthetic) users

- **P-0 data-retention sign-off** (`docs/phase-4.1/p0-retention-checklist.md`). The demo banner stays until then.
- A decision on `CLIENT_IP_HEADER` (security finding C1). Until then only the per-account lockout protects sign-in.
- An end-to-end browser test of all four roles against a real backend. So far that has only been done against a mock API.
- Resetting the Neon owner password, if it hasn't been done yet (carried over from the earlier deployment work).

## Test results (all actually run on 2026-12-20, after consent, insights and RAG were added)

| Suite | Result |
|---|---|
| Backend, full regression on SQLite | **2051 passed**, 166 skipped. The skipped tests are the PostgreSQL-only ones (next row) and 5 opt-in live-provider tests (row after). |
| Backend, PostgreSQL-only tests on the local `careeros_rebuild_test` (PostgreSQL 16 + pgvector) | **161 passed** |
| Live provider tests (`RUN_LIVE_AI=1`): real OpenAI embeddings and generation, synthetic data | **5 passed** |
| RAG evaluation, live (`scripts.rag_evaluate --live --answers`) | Retrieval hit rate@6 1.00, MRR 1.00; answers grounded 1.00, declined when unanswerable 1.00, citations valid 1.00; requirement evidence 0.875 (one related-skill false positive), see [docs/rag/README.md](../rag/README.md) |
| Migrations on local PostgreSQL: upgrade head, downgrade one, upgrade head, `alembic check` | Passed for head `c4e7a1b9d2f5`; no drift between models and migrations |
| Frontend type check, lint, production build | All pass |
| Frontend unit tests (Vitest) | **259 of 259** pass |
| Browser end-to-end on the real backend (scratch SQLite; only the OpenAI client and the Resend SDK call replaced by local fakes) | Passed: organisation registration and email verification; platform-admin approval; job create, extract and publish; recruiter invitation and acceptance; candidate registration, verification, profile, CV upload, extraction, review, approval and activation; CV evidence per job; grounded question and "not found" answer; consent request, grant, recruiter profile view and job comparison, revocation; password reset (old password refused, new accepted); audit log and platform metrics |

Tests were also checked against deliberately broken code. Each of these mutations made tests fail:
- lockout, timing fix, per-address limit and advisory lock removed;
- invitation ownership, single-use and expiry checks and both row locks removed;
- session revocation on suspension removed;
- the platform-admin protection, search escaping and the last-admin rule and lock removed;
- approval auditing and reject confirmation removed;
- an admin guard replaced;
- recruiters allowed onto team endpoints;
- the team link shown to everyone;
- a registration route moved behind sign-in;
- frontend and backend field drift in either direction.

Two mutations didn't fail any test, because a second protection covers the same case:
- the duplicate-account check on invitation acceptance (the database's unique email still blocks it);
- the "not yourself" check on suspension (the platform-admin protection blocks it).

### Coverage of the assignment's test list

| Requirement | Where |
|---|---|
| Registration, duplicate email, invalid credentials | `test_auth_registration.py`, `test_registration_journeys.py`, `test_registration_postgres.py`, `test_auth_api.py` |
| Email verification and expired verification token | `test_auth_email_verification.py`, `test_auth_api.py` |
| Password recovery | `test_password_reset.py`, `test_email_delivery_flows.py` |
| Refresh-token rotation, logout and revocation | `test_refresh_protocol.py` and the refresh tests (pre-existing, unchanged, passing) |
| Suspended account sign-in | `test_platform_admin.py`, `test_four_role_journeys.py`, `test_auth_dependency.py` |
| Every authorization item | `test_role_matrix.py` (89 endpoints × 6 callers), `test_four_role_journeys.py`, `test_authorization*.py`, `test_platform_admin.py`, `test_invitations.py`, `test_token_forgery.py` |
| Every invitation item | `test_invitations.py`, `test_invitations_postgres.py` |
| Frontend: routes, dashboard routing, protected routes, sessions, role navigation, API errors | `routes.test.ts`, `navigation.test.ts`, `roles.test.ts`, `redirect.test.ts`, `session.test.ts`, `signInError.test.ts`, `invitations.test.ts`, `teamApi.test.ts`, `adminApi.test.ts`; field agreement in `test_frontend_contract.py` |

## Migrations

All four are additive. No existing table, column or row is dropped or rewritten, and existing accounts keep working, including ones with no name. Each was tested upgrade, downgrade, upgrade on local PostgreSQL with existing rows preserved.

| Revision | Revises | Adds | Downgrade |
|---|---|---|---|
| `5c8e1f3a7b24` | `9d3e5b7a1c20` | `login_attempts`: keyed hashes only, no emails or IP addresses; rows older than 24 hours are deleted | Drops the table |
| `7a2d4c9e1f63` | `5c8e1f3a7b24` | Nullable `users.full_name`, `users.registration_notice_sent_at`, `organizations.contact_phone`, `organizations.registration_notice_sent_at` | Drops the four columns |
| `8b4e2f6a9c17` | `7a2d4c9e1f63` | `organization_invitations`; `audit_events`; one trigger function and two triggers making `audit_events` append-only (reusing the existing truncate guard) | Drops them, **including the audit history**: never run on production |
| `c4e7a1b9d2f5` | `8b4e2f6a9c17` | Schema `extensions` and `vector` in it (if missing), USAGE on that schema to PUBLIC; `document_chunks` with an HNSW cosine index; two more allowed AI usage operations | Drops `document_chunks` and restores the narrower check; leaves the extension |

The local dev database `careeros_rebuild_dev` was deliberately left at `3f8a1c2d9b47` throughout. The manual-testing guide explains how to back it up and upgrade it.

## Files changed

Everything is uncommitted in the working tree.

**Backend, modified:**
- `app/api/admin.py`
- `app/api/auth.py`
- `app/api/dependencies/authorization.py`
- `app/core/config.py`
- `app/main.py`
- `app/models/__init__.py`, `audit_guards.py`, `organization.py`, `user.py`
- `app/schemas/auth.py`
- `app/services/auth/company_registration.py`, `login.py`, `registration.py`
- `app/services/email.py`, `email_templates.py`
- `scripts/grant_platform_admin.py`

**Backend, new:**
- `app/api/invitations.py`, `organization_members.py`
- `app/models/audit_event.py`, `login_attempt.py`, `organization_invitation.py`
- `app/schemas/invitations.py`, `platform_admin.py`
- `app/services/audit.py`, `platform_admin.py`
- `app/services/auth/login_throttle.py`, `password_policy.py`
- `app/services/organizations/__init__.py`, `invitations.py`
- the three migrations
- `scripts/platform_admin_provisioning.py`, `revoke_platform_admin.py`
- `scripts/dev_invitation_link.py` (development only, added after Phase 8)

**Backend tests, modified.** No assertion was removed or loosened; three duplicate-email tests now check the new behaviour more strictly:
- `conftest.py`, `pg_cleanup.py`
- `test_admin_organizations.py`
- `test_auth_api.py`, `test_auth_registration.py`
- `test_authorization.py`
- `test_dev_verification_link.py`
- `test_email_delivery_flows.py`
- `test_error_handling.py`

**Backend tests, new:**
- `test_authorization_policy.py`
- `test_login_throttle.py`, `test_login_throttle_postgres.py`
- `test_password_policy.py`
- `test_registration_journeys.py`, `test_registration_postgres.py`
- `test_invitations.py`, `test_invitations_postgres.py`
- `test_platform_admin.py`, `test_platform_admin_postgres.py`
- `test_role_matrix.py`
- `test_four_role_journeys.py`
- `test_frontend_contract.py`
- `test_token_forgery.py`
- `test_dev_invitation_link.py`, `test_dev_invitation_link_postgres.py`

**Frontend, modified:**
- `App.tsx`
- `components/layout/AppShell.tsx`
- `context/workspace-context.ts`
- `pages/DashboardPage.tsx`, `LoginPage.tsx`, `RegisterPage.tsx`
- `styles/theme.css`
- `types/auth.ts`

**Frontend, new:**
- `components/auth/RegistrationSent.tsx`
- `components/layout/RoleGate.tsx`
- `lib/adminApi.ts`, `invitations.ts`, `navigation.ts`, `registration.ts`, `roles.ts`, `signInError.ts`, `teamApi.ts`, each with its test
- `routes.test.ts`
- `pages/CandidateRegisterPage.tsx`, `OrganisationRegisterPage.tsx`, `InvitationAcceptPage.tsx`, `EmployerHome.tsx`, `TeamPage.tsx`
- `pages/admin/AdminOverviewPage.tsx`, `AdminOrganisationsPage.tsx`, `AdminUsersPage.tsx`, `AdminAuditPage.tsx`, `ConfirmActionModal.tsx`

**Docs:**
- new `docs/multi-role/` (this folder);
- `docs/deployment/release-runbook.md` gained a "Next release" section.

That runbook, `fly-neon-guide.md` and `career-workspace-handover.md` also hold uncommitted edits from the earlier PowerShell secret-entry task.

## Deployment gaps

**Deployed on 2026-12-20 as Fly release v19** (see the release record in [release-runbook.md](../deployment/release-runbook.md)). Production connects as `neondb_owner`, so gap 1 below did not apply; a restricted application role is still a recommended hardening step.


1. **Database permissions for the new tables.** No migration grants permissions. `docs/deployment-database-roles.md` sets default privileges for tables created by `careeros_owner`, while the runbook runs migrations as `neondb_owner`. If production connects as `careeros_app`, check right after migrating, in the Neon SQL editor:

   ```sql
   select table_name, privilege_type from information_schema.role_table_grants
   where grantee = 'careeros_app' and table_name in ('login_attempts','organization_invitations','audit_events');
   ```

   Each table needs SELECT, INSERT, UPDATE and DELETE. The audit triggers still refuse UPDATE and DELETE on `audit_events`. If the grants are missing, apply the `GRANT … ON ALL TABLES` statement from `deployment-database-roles.md`. If production still connects as the owner, nothing is needed.
2. **Behaviour changes for existing clients:**
   - reject now needs `{"confirm": true}`;
   - registration needs a name (organisation registration also a phone);
   - duplicate registrations return 201 instead of 409;
   - `grant_platform_admin` needs `--reason` and `--operator`.

   The frontend in this branch matches. Only an outside client using the old forms would break.
3. **Rollback:** an application rollback after migrating works, because older code ignores the new tables and nullable columns. Never downgrade the schema on production.

## Known gaps in the work

| Gap | Effect | Proposed fix |
|---|---|---|
| No real browser end-to-end test against a running backend | Screens are proven against a mock API and by contract tests, not driven end to end | Run [manual-testing.md](manual-testing.md) locally, or approve a scripted browser run with a local backend and test-only settings |
| No component (DOM) tests | Page rendering isn't unit-tested; logic, routes and contracts are | Add a DOM testing library: a new dev dependency, needs approval |
| No per-network limit on registration or invitation lookup | Relies on per-address cooldowns and caps | Turn on with C1 (`CLIENT_IP_HEADER`) |
| Provisioning trusts database access (C3) | Direct SQL skips the audit | A trigger on `user_roles`: needs a migration |
| No database CHECK constraints on role and status values (A8) | Code and tests are the only guard | A migration that checks existing rows first |
| The audit table scrolls sideways on narrow screens | Cosmetic | A responsive layout |
| Older pages aren't in the frontend contract test | Drift on those pages isn't caught automatically | Extend `test_frontend_contract.py` |

## Readiness against the assignment's criteria

| Criterion | State |
|---|---|
| Four roles with correct registration paths | ✅ Built and tested |
| Recruiters by invitation only; platform admins by audited provisioning only | ✅ Tests enforce that no other route exists |
| Organisation approval before access | ✅ |
| Server-side authorization on every endpoint | ✅ All 89 endpoints, 6 callers each |
| Role-specific dashboards with real data only | ✅ Counts read from the API; nothing invented |
| Audit trail for administrative actions | ✅ Append-only, enforced by the database |
| Security tests (forgery, brute force, enumeration, privilege escalation) | ✅ |
| Full regression suite passing | ✅ (results above) |
| Verified in a deployed environment | ❌ Not deployed; blockers 1 to 4 |
| Real users | ❌ P-0 sign-off, C1 decision, end-to-end browser run |
