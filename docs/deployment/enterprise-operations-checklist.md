# Enterprise deployment and operations checklist

For the release that carries the enterprise completion programme (features A–H) and Enterprise Readiness Phase 2 (sessions, job audit, organisation emails, legal hold, production guards, readiness check). **Nothing in this checklist has been done in production.** Production is still v19 (`rel-65fb297`, database at `c4e7a1b9d2f5`). Each step that changes production needs the product owner's explicit approval at that time.

Use it together with [release-runbook.md](release-runbook.md), which explains the release migration gate, backups and secrets in detail.

## 0. Decisions needed before release

| # | Decision | Default built | Who |
|---|---|---|---|
| 1 | Approve or change the [retention and deletion policy](../privacy/retention-and-deletion-policy.md), section 7 | Purge **locked**; requests and cancels work | Product owner + legal |
| 2 | Grace period before purge | 30 days (`ACCOUNT_DELETION_GRACE_DAYS`) | Product owner |
| 3 | Material organisation fields that need review | name, website | Product owner |
| 4 | Retry policy | 3 user retries, 60 s cooldown | Product owner |
| 5 | Export limit | 3 an hour | Product owner |
| 6 | Organisation consent history visible to recruiters? | Company admins only | Product owner |
| 7 | Candidates see the organisation, not the staff member, in their history | Yes | Product owner |
| 8 | Legal-hold procedure: who may request one, evidence, review cadence | Mechanism only; any platform admin, reason required, audited | Product owner + legal |
| 9 | Organisation lifecycle emails: include the reviewer's reason? | No reason sent | Product owner |

## 1. Code and CI

- [ ] Work committed in reviewed, per-feature commits on `rebuild-v2`. Do not stage `.claude/`, `backend/.env` or `frontend/.env.local`.
- [ ] Pushed **without force**. CI (`.github/workflows/ci.yml`) is green on GitHub. It has only run locally, so far, so its first run on GitHub is part of this check:
  - `guard`;
  - `backend-lint` (Ruff);
  - `backend-tests` (SQLite);
  - `backend-postgres` (pgvector service);
  - `frontend` (lint, `tsc`, Vitest, build);
  - `e2e` (Playwright, 33 tests).
- [ ] CI uses synthetic credentials only. The `guard` job fails if the configuration names a production service: a Neon or Fly host, the production domain, or a key shaped like an OpenAI (`sk-`) or Resend (`re_`) key. The test databases are throwaway service containers; the e2e seed and server refuse any database whose name does not end in `_e2e`.
- [ ] Review the merge to `main` through a pull request. No direct pushes.

## 2. Configuration (no new secrets required)

| Setting | Production value | Notes |
|---|---|---|
| `APP_ENV` | `production` | Unchanged |
| `AI_PROVIDER` | unset (`openai`) | `fake` is refused outside `APP_ENV=test` |
| `EMAIL_SINK_DIR` | unset | Refused outside test |
| `ACCOUNT_PURGE_ENABLED` | unset (`false`) | **Refused outside test.** Lifting this lock is a code change, after decision 1 |
| `ACCOUNT_DELETION_GRACE_DAYS` | unset (30) or the approved value | 1–365 |
| `EXTRACTION_RETRY_COOLDOWN_SECONDS` | unset (60) or the approved value | 0–3600 |
| `OPENAI_MAX_RETRIES` | unchanged | Each user retry can make 1 + this many AI calls |

**New start-up guard (Phase 2):** with `APP_ENV=production` declared (fly.toml does), the app refuses to start if `JWT_SECRET_KEY` is shorter than 32 characters or `COOKIE_SECURE` is false.

- [ ] Before deploying, the operator confirms the production `JWT_SECRET_KEY` is at least 32 characters, without printing it. Otherwise the release fails health checks and v19 keeps running. Rotating it signs everyone out.
- [ ] Confirm whether `CLIENT_IP_HEADER` is set as a Fly secret (it is not in fly.toml). If not, the per-address sign-in limit is off and only the per-account lock applies. On Fly the trusted header is `Fly-Client-IP`. Setting it is a production configuration change for the owner.

No secret changes are needed for this release. If any are made, follow the runbook's "Entering secret values safely" section. Never paste values into chat or files.

## 3. Database migrations (approval gate)

Five additive migrations go after the production head `c4e7a1b9d2f5`:

| Revision | Feature | Change | Locks |
|---|---|---|---|
| `5c2d7e9a1f03` | E retry | New table `extraction_attempts`; nullable column `processing_failure_reason` on `cv_documents` and `job_descriptions` | `lock_timeout` 5 s; ADD COLUMN nullable (metadata only) |
| `7a1e4c8b2d56` | D organisation profile | New table `organization_profile_changes` with a partial unique index | New table only |
| `9d3b6f2a8c41` | H deletion | New table `account_deletion_requests` with a partial unique index | New table only |
| `b3e8f1c6a2d9` | Sessions | Nullable `last_used_at`, `device_label` on `refresh_token_families`; the `revoked_reason` CHECK gains `user_revoked` | ADD COLUMN nullable; dropping and re-adding the CHECK scans the table once under an ACCESS EXCLUSIVE lock (small table). Its downgrade fails while `user_revoked` rows exist (tested) |
| `d6a2c9e4f817` | Legal hold | New table `legal_holds` with a partial unique index | New table only |

No existing row is changed. Each migration has a downgrade. Verified on PostgreSQL 16 + pgvector:
- downgrade and re-upgrade round trips (`test_*_postgres.py`);
- the schema-drift check `test_migrated_schema_matches_the_models`.

The single head was checked with `alembic heads` (it shows `d6a2c9e4f817`).

- [ ] Confirm the Neon target (runbook section 3, step 1).
- [ ] `alembic heads` shows exactly `d6a2c9e4f817`.
- [ ] Neon branch backup and a verified `pg_dump` (runbook step 3; use the file name `careeros-before-d6a2c9e4f817.dump`).
- [ ] **Owner approval**, then stage `MIGRATION_APPROVED_REVISION=d6a2c9e4f817` (runbook step 5). The gate applies all five migrations in one release only when that exact head is approved.

## 4. Deploy

- [ ] Deploy per the runbook section 4. The release step migrates; if it refuses, the running version stays.
- [ ] Do not load a test dataset into production. `seed_e2e.py` refuses any database not named `*_e2e`.

## 5. Post-deploy verification (synthetic accounts only)

- [ ] `/health` 200; `/health/ready` 200; `python -m scripts.smoke_check` passes.
- [ ] Settings shows "Signed-in devices" with "This device"; "Sign out" on another device ends that session at once.
- [ ] Platform admin: Users shows the "Legal hold" button (do **not** place a hold on a real account as a test).
- [ ] Candidate: Settings shows "Download my data" (ZIP downloads) and "Delete account" (do **not** submit on a real account).
- [ ] Candidate: Profile sharing shows "History".
- [ ] Company admin: `/organisation/profile` loads. A contact-phone edit applies; a name change shows "Waiting for review".
- [ ] Platform admin: Organisations shows "Name and website changes"; Audit log shows "Candidate consent events".
- [ ] Employer: a failed job shows its reason and "Try again". Do not force a failure in production; this was verified locally.
- [ ] `python -m scripts.purge_deleted_accounts` (dry run) prints a count and changes nothing. `--execute` must be refused.

## 6. Operations

- **Monitoring:**
  - watch for 5xx on `/api/v1/account/*`, `/retry*` and `/organizations/*/profile`;
  - in the Audit log, watch `user.deletion_requested`, `user.data_exported` and `organization.profile_change_requested`.
- **Pending reviews:** platform admins should check "Name and website changes" regularly. Organisations keep their old details until a change is reviewed.
- **Deletion requests:** while the purge is locked, scheduled requests simply wait. The candidates stay hidden from organisations, and the users can cancel. Tell users this when they ask.
- **AI spend:** user retries are capped (3 per item) and counted in AI usage limits; a lost claim refunds the reservation.
- **New audit events:** `user.sessions_revoked`, `user.legal_hold_placed`, `user.legal_hold_released`, `job.created`, `job.updated`, `job.published`, `job.archived`.
- **Readiness:** point an uptime monitor at `/health/ready` (503 means the instance cannot reach the database). Fly's own check stays on `/health`.
- **Backups:** the Neon point-in-time window determines how long erased data persists in backups. The proposed window is 7 days (decision 1).

## 7. Rollback

- **Application:** redeploy the previous image (v19, `rel-65fb297`). Its code does not read the new tables or columns, so it runs on the migrated schema. v19 ignores the new `sid` claim; families revoked as `user_revoked` stay revoked under v19. Legal holds are not honoured by v19's purge script, but its purge is locked too.
- **Schema:** prefer to leave the additive migrations in place. To remove them, `alembic downgrade c4e7a1b9d2f5` with the owner role, after a backup. Note that this **drops**:
  - retry history;
  - pending organisation changes;
  - deletion requests.

  Scheduled deletions would be silently cancelled. Get the owner's approval first.

## 8. Enabling the purge later (separate change, after decision 1)

1. Owner approves the policy in writing (periods, grace, legal hold).
2. A reviewed code change lifts the configuration lock in `check_purge_locked` and adds any approved legal-hold rule.
3. Dry run against production: counts only.
4. Owner approves the first `--execute` run; then schedule it (for example, daily).
5. Record each run (`user.deletion_completed` audit events hold ids and counts only).
