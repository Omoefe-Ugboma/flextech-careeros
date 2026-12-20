# CareerOS multi-role authentication, authorization and account management

This folder documents the multi-role work (assignment phases 1–8). Nothing described here is deployed: production (Fly app `careeros-demo`, Neon) is still at migration `9d3e5b7a1c20`.

| Document | Contents |
|---|---|
| [role-permission-matrix.md](role-permission-matrix.md) | The four roles, how they are stored, and every API endpoint against every role |
| [workflows.md](workflows.md) | Registration, approval, invitation and provisioning flows, with diagrams |
| [platform-admin-provisioning.md](platform-admin-provisioning.md) | Runbook for granting and removing platform administrators |
| [security-findings.md](security-findings.md) | Findings from the audit and later phases, and how each was handled |
| [manual-testing.md](manual-testing.md) | Step-by-step manual tests for each of the four roles |
| [readiness-report.md](readiness-report.md) | Files changed, migrations, test results, gaps and the production-readiness assessment |

## Phase 1 audit: the starting point

This is what the repository had before the work began, from the read-only audit.

| Area | State before | State now |
|---|---|---|
| Role names | Consistent. Platform roles (`user_roles`): `job_seeker`, `platform_admin`. Organisation roles (`organization_memberships.role`): `company_admin`, `recruiter`. | Unchanged |
| Candidate registration | Email and password only; duplicate email answered 409, revealing that an account exists | Name required; same answer for new and existing emails; the existing owner is told |
| Organisation registration | Backend endpoint only; no contact fields; no frontend | Contact fields, frontend form, pending until a platform admin approves |
| Organisation approval | Approve and reject; no suspend or reactivate; no audit | All four, each audited; reject and suspend need confirmation |
| Sign-in, verification, reset, refresh, logout | Implemented and well tested | Unchanged, plus brute-force protection and a timing fix |
| Brute-force protection | None | Per-account lockout; per-network limit available (off until `CLIENT_IP_HEADER` is set) |
| User suspension | Enforced by `is_active`, but no tooling | Audited suspend and reactivate, ending all sessions |
| Recruiter onboarding | Nothing created a recruiter membership | Invitations: hashed, single-use, 72-hour links, recruiter role only |
| Platform-admin creation | Script with no audit | Audited grant and revoke scripts; the last admin can't be removed; no API path |
| Administrative audit trail | None | Append-only `audit_events`, protected by database triggers |
| Frontend | Candidate-focused, one dashboard | Role-specific navigation, home pages, team page and platform console |

The full audit text, with the endpoint review, is in the Phase 1 report; its security findings are carried into [security-findings.md](security-findings.md).

## Decisions approved by the product owner

1. Nullable `users.full_name`, so existing accounts keep working without a name.
2. Login throttling: 5 failures in 15 minutes locks the account for 15 minutes, with the same generic answer; a per-network limit stored in PostgreSQL.
3. Registration gives the same answer whether or not the email exists, and the existing owner is emailed (at most once an hour).
4. Organisation status stays in the existing `is_active` / `is_verified` columns; the status shown is derived from them.
5. Invitations grant the `recruiter` role only.
6. A new user who accepts an invitation has their email marked verified, since they received the link.
7. No production platform administrator is created without the product owner's explicit approval.
