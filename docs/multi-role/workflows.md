# Registration and account workflows

The diagrams use Mermaid, which GitHub renders.

## 1. Candidate registration

```mermaid
sequenceDiagram
    actor C as Candidate
    participant F as Frontend /register/candidate
    participant A as API
    participant E as Email
    C->>F: name, email, password
    F->>A: POST /auth/register
    alt new email
        A->>A: create user (unverified) + job_seeker role
        A->>E: verification link (24 h, single use, stored hashed)
    else email already registered
        A->>A: create nothing, change nothing
        A->>E: notice to the existing owner (at most once an hour)
    end
    A-->>F: 201, identical body in both cases
    F-->>C: "Check your email" (never says an account was created)
    C->>F: opens link
    F->>A: POST /auth/verify-email
    A-->>F: verified
    C->>A: POST /auth/login → access token (15 min) + refresh cookie
```

- The password must be 12–128 characters and pass the common-password check: no well-known passwords, keyboard runs or the email address.
- Extra fields such as `role` or `is_verified` are rejected with 422. New accounts only ever get `job_seeker`.
- Signing in before verifying is refused. After 5 wrong passwords in 15 minutes the account is locked for 15 minutes. While locked, the answer is the same as for a wrong password.

## 2. Organisation registration and approval

```mermaid
sequenceDiagram
    actor O as Organisation representative
    participant A as API
    participant E as Email
    actor P as Platform admin
    O->>A: POST /auth/register/company (organisation details + administrator name, email, password)
    A->>A: organisation (active, not approved), user (unverified, no platform role), company_admin membership (pending)
    A->>E: verification link to the administrator
    A-->>O: 201 (same answer if the email already exists)
    O->>A: verify email, sign in
    A-->>O: workspace shows "awaiting review"; every organisation endpoint answers 403
    P->>A: GET /admin/organizations (pending queue)
    alt approve (administrator's email must be verified)
        P->>A: POST /admin/organizations/{id}/approve
        A->>A: organisation approved, membership active, audit "organization.approved"
        O->>A: jobs, candidate access and team now available
    else reject
        P->>A: POST …/reject {"confirm": true, "reason"?}
        A->>A: organisation inactive, audit "organization.rejected"
    end
```

### Organisation states

Derived from the existing `is_active` and `is_verified` columns (decision 4), so no existing row was rewritten.

```mermaid
stateDiagram-v2
    [*] --> Pending: registration
    Pending --> Approved: approve
    Pending --> Rejected: reject (confirm)
    Approved --> Suspended: suspend (confirm + reason)
    Suspended --> Approved: reactivate (confirm)
```

| State | `is_active` | `is_verified` | Members can work |
|---|---|---|---|
| Pending | true | false | No |
| Approved | true | true | Yes |
| Suspended | false | true | No. Memberships are kept, so reactivating restores access. |
| Rejected | false | false | No |

Every transition is written to the audit trail in the same transaction.

## 3. Recruiter invitation

```mermaid
sequenceDiagram
    actor CA as Company admin
    participant A as API
    participant E as Email
    actor R as Recruiter
    CA->>A: POST /organizations/{id}/invitations {"email"}
    Note over A: verified admin, active membership,<br/>approved active organisation;<br/>max 50 a day per organisation
    A->>A: random 48-byte token; only its hash stored; expires in 72 h; replaces any open invitation to the same address
    A->>E: link to /invitations/accept?token=…
    A-->>CA: 201 (the token is never in the response)
    R->>A: POST /invitations/lookup → organisation, email, whether an account exists
    alt no account yet
        R->>A: POST /invitations/accept-new {token, full_name, password}
        A->>A: user with the invited email, marked verified (decision 6), no platform role
    else existing account
        R->>A: sign in as the invited address (verified), POST /invitations/accept {token}
        Note over A: signed in as anyone else → 403, invitation stays usable
    end
    A->>A: recruiter membership active; invitation used; audit events
    A-->>R: can use job postings at once
```

Refusals:

| Situation | Answer |
|---|---|
| Unknown token | 404 |
| Expired, withdrawn or already used | 410, with the reason |
| Signed in as a different address | 403 |
| Existing account not verified | refused; verify first. This keeps someone else's password from being trusted. |
| Organisation suspended after the invitation was sent | refused |
| Suspended membership | not reopened by an invitation (a revoked one can be) |
| Two simultaneous acceptances of one link | one succeeds; a row lock refuses the other |

The administrator can list invitations, withdraw an unused one, list members and revoke a recruiter. Revoking needs `{"confirm": true}`, and the recruiter loses access on their next request.

## 4. Platform administrator provisioning

There is no registration path and no API endpoint. See [platform-admin-provisioning.md](platform-admin-provisioning.md).

```mermaid
flowchart LR
    A[Person registers as a candidate<br/>and verifies their email] --> B{Owner approves<br/>in writing}
    B -->|yes| C[Operator runs grant_platform_admin<br/>--reason --operator, retypes the email]
    C --> D[(user_roles + audit event<br/>in one transaction)]
    D --> E[Signs in: lands on /admin]
```

## 5. Suspension

| Action | Who | Effect |
|---|---|---|
| Suspend a user | Platform admin; confirmation and reason required | `is_active = false`; every refresh session revoked; the next request answers 401; sign-in answers 403 "This account is inactive" (only after the right password) |
| Reactivate a user | Platform admin, confirmation | Can sign in again |
| Suspend an organisation | Platform admin; approved organisations only; confirmation and reason | Every member is refused on their next request |
| Revoke a recruiter | Company admin, confirmation | That membership only |
| Remove a platform admin | Operator script only | Refused for the last platform admin |

Self-suspension and suspending another platform admin are refused through the API.
