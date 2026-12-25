# Data retention and account deletion: proposed policy

**Status: PENDING OWNER APPROVAL (proposal, not approved).** Every retention period below is a recommendation for the product owner, with legal review. Until the owner approves this policy:

- users can **request** account deletion. The request is staged and reversible: nothing is erased.
- the irreversible **purge is locked**. `ACCOUNT_PURGE_ENABLED` is refused outside `APP_ENV=test`, so production cannot purge until a reviewed code change lifts the lock.

Related: [`docs/data-retention.md`](../data-retention.md) covers the append-only application audit tables (Phase 3.8). This document supersedes its "Known gap: erasure" section once approved.

## 1. Principles

1. **Erase personal data; keep accountability.** On erasure, a person's content is deleted: profile, CVs, extracted text, applications and preparation notes. Security and consent audit records are kept, with the person's identity removed or reduced to an internal id. This lets CareerOS still show who was granted access to what, and when.
2. **Staged, not instant.** A deletion request starts a grace period. The account is signed out everywhere and hidden from organisations straight away, but nothing is erased until the period ends. The user can cancel during that time.
3. **Purge only what the policy names**, using code that is tested against isolated databases. No manual SQL deletes in production.
4. **Backups age out.** Erased data remains in database backups until they expire. The backup window is part of the policy.

## 2. Retention schedule (proposed)

| Data | Where | Kept while the account is active | After a deletion request | After purge | Proposed basis (to confirm) |
|---|---|---|---|---|---|
| Candidate profile (name, contact details, headline, summary, profile details) | `candidates` | Yes | Hidden from organisations; kept during the grace period | **Deleted** | Contract / consent |
| CV files | `storage/cvs` (volume) | Yes | Kept during the grace period | **Deleted from storage** | Contract / consent |
| CV extracted text, AI-extracted and approved data | `cv_documents` | Yes | Kept during the grace period | **Deleted** (with the CV row) | Contract / consent |
| Search chunks and embeddings | `document_chunks` | Yes | Kept | **Deleted** (cascade) | Derived data |
| Job matches, saved jobs, interview preparations, tracking notes | their tables | Yes | Kept | **Deleted** (cascade) | Contract |
| Applications (drafts, generated and approved content) | `job_applications`, `job_application_approvals` | Yes | Kept | **Deleted** (cascade) | Contract |
| Application audit events | `job_application_events` | Indefinitely (append-only) | Kept | **Kept** with `application_id` NULL; ids, codes and versions only, no content | Accountability. **Owner to confirm** "indefinitely" versus 6 years |
| Consent records: organisation access requests and decisions | `candidate_organization_access` | Yes | Sharing **paused**: organisations see nothing | **Deleted** (cascade) | Consent |
| Consent audit history | `candidate_access_audit_events` | Yes | Kept | **Kept 6 years** with `candidate_id` NULL; ID snapshots only, no names | Proof of consent / legal claims (UK limitation period 6 years) |
| Platform audit events | `audit_events` | 6 years | Kept | **Kept 6 years**; the user row they point to is anonymised | Security accountability |
| Account (email, name, password hash) | `users` | Yes | Kept; signed out everywhere | **Anonymised**: placeholder email, no name, unusable password, inactive. The row stays so audit references remain valid | Account management |
| Roles, preferences, organisation memberships | their tables | Yes | Kept | **Deleted** | Account management |
| Sessions, verification and reset tokens | token tables | Until expiry | **Revoked** at request time | **Deleted** | Security |
| AI usage counters | `ai_usage_events` | 24-hour window used; rows kept | Kept | **Deleted** | Abuse prevention |
| AI spending records (not released) | `ai_spend_events` (time, operation, model, amounts; no user, no content) | Kept: not personal data | Kept | Kept | Cost control |
| Login attempts | `login_attempts` (hashed keys, no email) | Deleted after 24 hours by default (`LOGIN_ATTEMPT_RETENTION_HOURS`), as new sign-ins arrive | n/a | n/a | Security |
| Personal data export audit | `audit_events` (`user.data_exported`) | 6 years (counts only) | Kept | Kept | Accountability |
| Organisation records | `organizations` | While the organisation exists | n/a (no organisation deletion flow yet) | n/a | Contract. **Organisation closure is a separate, manual process** (see section 6) |
| Organisation profile change requests | `organization_profile_changes` | While the organisation exists | n/a | n/a | Accountability |
| Recruiter access requests made by staff | `candidate_organization_access.requested_by_user_id` | Yes | If a staff member asks for deletion, their account is anonymised and the requests stay (`RESTRICT` prevents removing the user row) | Kept, pointing to the anonymised account | Consent records |
| Job descriptions | `job_descriptions` | While published or draft; **proposal: archived jobs kept 24 months** (not implemented) | n/a | n/a | Contract |
| Emails sent (verification, reset, invitations) | Resend (provider) | Provider's retention | n/a | n/a | **Owner to check the provider's retention setting** |
| Registration attempts | `registration_attempts` (hashed client key, no email) | Only while the rate-limit window needs them | n/a | n/a | Abuse prevention |
| Rate-limit counts (not released) | `rate_limit_events` (hashed network or account key, or an organisation number; no address or email) | Two days, deleted as new actions are counted | n/a | n/a | Abuse prevention |
| Known-browser cookie (not released) | `known_device`, in the visitor's browser: a time and a signature, no name or email. Exempts that browser from the shared-network sign-in limit | 90 days | n/a | n/a | Abuse prevention |
| Undelivered organisation notices | `email_outbox` (ids only: no address or message) | Until sent; an undeliverable one stays, marked failed. **Owner to decide** how long | Kept | **Deleted** | Service messages |
| Database backups | Neon point-in-time restore | **Proposal: at most 7 days** history window | Contain data until they age out | Contain data until they age out | Disaster recovery. Tell users erased data persists in backups for up to the window |

## 3. Who can request deletion (implemented, staged)

| Account | Can request? | Why |
|---|---|---|
| Candidate (job seeker) | Yes | Their own data |
| Recruiter | Yes | Membership is removed at purge |
| Company admin | Yes, **unless they are the only active administrator** of an active organisation | Otherwise the organisation is left without an administrator; they must invite another administrator first |
| Platform admin | **No** | Platform access must be removed first by an operator (`backend/scripts/revoke_platform_admin.py`), so administration is never removed by accident |

Requesting needs the current password and the confirmation phrase `DELETE MY ACCOUNT`. Effects at request time, all of them reversible:

- the account is signed out everywhere (refresh sessions revoked);
- organisations immediately stop seeing the candidate's profile, CVs and comparisons, and are no longer shown their name. The consent rows are **not** changed, so cancelling restores sharing exactly as it was;
- an audit event `user.deletion_requested` is recorded.

Cancel: sign in during the grace period and cancel on the Settings page (`user.deletion_cancelled`). Sharing resumes.

**Grace period (proposal): 30 days** (`ACCOUNT_DELETION_GRACE_DAYS`).

## 4. Purge (implemented, locked)

`backend/scripts/purge_deleted_accounts.py`:

- runs as a **dry run by default**. It lists the due requests (ids and counts only, never personal data) and changes nothing;
- `--execute` also needs `ACCOUNT_PURGE_ENABLED=true`, which the configuration refuses unless `APP_ENV=test`. **Production cannot purge** until the owner approves this policy and a reviewed change lifts the lock;
- for each due request, in one transaction: deletes the candidate (and everything that cascades from it), deletes CV files from storage, deletes roles, preferences, memberships, tokens and AI usage, anonymises the user row, marks the request `completed`, and records `user.deletion_completed` (ids and counts only);
- is idempotent: a completed request is never processed twice, and a cancelled one never.

## 5. Account recovery and legal holds

- **Recovery:** possible only during the grace period, by signing in and cancelling. After the purge the account cannot be recovered, including by support.
- **Legal hold (mechanism implemented 2026-12-22; use is a legal decision):** a platform administrator can place a hold on an account (Admin → Users → Legal hold, reason required) and release it the same way. Both are audited with the reason. While a hold is active, the purge skips the account even when its deletion is due; the dry run reports how many due requests are held. Nothing else changes: the user can still sign in, export, and request or cancel deletion, and is **not told** about the hold. The hold applies whether it was placed before or after the deletion request. It has no expiry: it lasts until released.
  **Owner and legal to decide:** who may place holds, what evidence is required, whether and when the user is told, and how holds are reviewed. The code does not set any period.
- **Data subject requests:** a personal data export (Settings → Download my data) is available at any time before the purge.

## 6. Organisations (out of scope for automatic deletion)

There is no self-service organisation deletion. Closing an organisation is a manual, owner-authorised process. Proposed steps:

1. suspend it;
2. archive its jobs;
3. remove its memberships;
4. after the retention period, delete it.

Its jobs with applications cannot be deleted while candidates' applications reference them (`RESTRICT`). They stay archived until those candidates are purged. **Owner to decide** the organisation retention period (proposal: 24 months after closure).

## 7. Decisions needed from the product owner

1. Approve or change each retention period in section 2, especially: the consent audit history (6 years); application audit events (indefinitely versus 6 years); archived jobs (24 months); backup window (7 days).
2. Approve the 30-day grace period.
3. Approve or change the drafted [legal-hold procedure](legal-hold-procedure.md) (who places holds, evidence, review, disclosure to the user).
4. Confirm the provider (Resend) email retention setting.
5. Approve enabling the purge in production (a code change to the configuration lock, then a scheduled job), after a dry run against production that reports counts only.
