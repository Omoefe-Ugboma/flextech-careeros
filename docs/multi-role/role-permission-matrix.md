# Role and permission matrix

## The four roles

| Role | Stored in | How someone gets it | Scope |
|---|---|---|---|
| Job seeker (candidate) | `user_roles.role = 'job_seeker'` | Public registration at `/register/candidate` | Their own profile, CVs, applications and consent decisions |
| Recruiter | `organization_memberships.role = 'recruiter'` | **Only** by accepting an invitation from their organisation's administrator | One organisation's jobs and consented candidates |
| Company administrator | `organization_memberships.role = 'company_admin'` | Public organisation registration; usable only after email verification **and** platform approval | Everything a recruiter can do in their organisation, plus the team |
| Platform administrator | `user_roles.role = 'platform_admin'` | **Only** the audited provisioning script; no registration, no API | Organisation approval, user suspension, audit log, metrics |

Platform roles and organisation roles are separate. One person can hold several, for example a candidate who accepts a recruiter invitation is both.

Roles are read from the database on every request. Nothing in the access token grants a role: a token with an added `role` claim is ignored (tested in `test_token_forgery.py`).

## Conditions checked on every request

| Check | Applies to |
|---|---|
| Valid, unexpired access token naming an existing user | Every signed-in endpoint |
| Account active (`is_active`); suspension ends all sessions | Every signed-in endpoint |
| Email verified | Platform-admin endpoints and every organisation endpoint |
| Active membership with an allowed role | Organisation endpoints (checked first, so outsiders get the same 403 whatever the organisation's state) |
| Organisation active | Organisation endpoints |
| Organisation approved (`is_verified`) | Organisation endpoints that need it (jobs, candidate access, team) |
| Ownership of the record | Candidate endpoints: another person's record answers 404 |

The frontend's `RoleGate` and sidebar only decide what is shown. The server makes every access decision.

## Endpoint matrix

All paths are under `/api/v1`. This table is the same as the `MATRIX` in [`backend/tests/test_role_matrix.py`](../../backend/tests/test_role_matrix.py). That test calls every endpoint as each of six callers and fails if a route is added without an entry. It also fails if a caller outside the allowed set gets anything but 401, 403 or 404, or if an allowed caller is refused.

Key: ✅ allowed · — refused (401 signed out; 403 wrong role; 404 not their record) · *own* = allowed, but only ever their own data

| Endpoint | Signed out | Candidate | Recruiter | Company admin | Other org's admin | Platform admin |
|---|---|---|---|---|---|---|
| `GET /`, `GET /health` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `POST /auth/register`, `/auth/register/company`, `/auth/verify-email`, `/auth/resend-verification`, `/auth/forgot-password`, `/auth/reset-password`, `/auth/login`, `/auth/logout` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `POST /auth/refresh` | needs the refresh cookie (bearer tokens are not accepted) | | | | | |
| `POST /invitations/lookup`, `/invitations/accept-new` | ✅ (the link is the credential) | ✅ | ✅ | ✅ | ✅ | ✅ |
| `GET /auth/me`, `POST /auth/change-password`, `GET /me/workspace`, notifications and notification preferences | — | *own* | *own* | *own* | *own* | *own* |
| `GET /me/dashboard`, `/me/analytics`, `/me/activity`, `/candidates/me/completeness`, `/candidate-access/requests/mine` | — | *own* | *own* (empty) | *own* (empty) | *own* (empty) | *own* (empty) |
| `POST /invitations/accept` | — | ✅ if signed in as the invited address | same | same | same | same |
| Candidate profile and CVs: `/candidates`, `/candidates/me…`, `/candidates/{id}…` | — | *own* | — | — | — | — |
| Consent decision: `PATCH /candidate-access/requests/{id}/decision` | — | *own* | — | — | — | — |
| Matching, skill gap, job discovery, saved jobs: `/candidate-job-matches`, `/me/skill-gap`, `/jobs…` | — | ✅ | — | — | — | — |
| Document questions and CV evidence: `POST /assistant/ask`, `GET /jobs/{id}/evidence` | — | *own* approved CV, published jobs only | — | — | — | — |
| Applications and interview preparation: `/job-applications…`, `/interview-preparations…` | — | *own* | — | — | — | — |
| Job postings: `/job-descriptions…` (6 endpoints) | — | — | ✅ own org | ✅ own org | — | — |
| Candidate access: `POST /candidate-access/requests` (only reaches a candidate who once shared with this organisation), `GET /candidate-access/candidates/{id}`, `…/cvs`, `…/evidence` (the organisation's own job) | — | — | ✅ own org, consented candidates only | ✅ same | — | — |
| Consent requests by email and the organisation's request list: `POST /candidate-access/requests/by-email`, `GET /candidate-access/requests` | — | — | ✅ own org | ✅ own org | — | — |
| Organisation insights: `GET /organizations/{id}/insights` | — | — | ✅ own org | ✅ own org | — | — |
| Team: `/organizations/{id}/invitations` (list, create, revoke), `/organizations/{id}/members` (list, revoke) | — | — | — | ✅ own org | — | — |
| Platform: `/admin/organizations` (list, approve, reject, suspend, reactivate), `/admin/users` (list, detail, suspend, reactivate), `/admin/audit-events`, `/admin/metrics` | — | — | — | — | — | ✅ |

89 endpoints in total.

### Notes

- **Recruiters and company admins** are refused on every organisation endpoint until their email is verified, their membership is active, and the organisation is active and approved.
- **Company admins cannot grant platform roles.** No endpoint grants any platform role. Invitations always create `recruiter`; a request naming a role is rejected with 422.
- **Team management** can only revoke recruiters. Administrator memberships, the caller's own membership and other organisations' members are out of reach.
- **Platform admins** can't suspend themselves or another platform admin through the API. Removing a platform admin is script-only and refuses to remove the last one.
- **Platform admins are not organisation members** and get 403 on organisation endpoints like anyone else outside the organisation.
- **Requests by email answer the same** (202, fixed message) whether or not the address belongs to a candidate, and so do requests by number. The candidate is looked up only after the answer is sent. Every request counts towards one limit of 30 per organisation in 24 hours, whether or not it reaches anyone. A candidate is named in the organisation's request list only while they are sharing. The organisation's own list does show that a request reached someone, which bounds (but does not remove) what an organisation can learn about an address; the cap and the audit trail limit it.
- **Retrieval is scoped before it runs.** A candidate searches only their own active approved CV and published jobs; an organisation searches a candidate's approved CV only while that candidate shares with it, and only against the organisation's own jobs. See [docs/rag/README.md](../rag/README.md).
- `DELETE /jobs/{id}/save` answers 204 for a job that was never saved (idempotent). It reveals nothing.
