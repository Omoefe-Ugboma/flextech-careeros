# Enterprise deployment and operations checklist

For the release that carries the enterprise completion programme (features A–H), Enterprise Readiness Phase 2 (sessions, job audit, organisation emails, legal hold, production guards, readiness check) and Phase 3 (explainable matching, data mode, consent-history guard, registration limit, least-privilege role, AI review signals, email retries, pool settings, restore check; section 9). **Nothing in this checklist has been done in production.** Production is still v19 (`rel-65fb297`, database at `c4e7a1b9d2f5`). Each step that changes production needs the product owner's explicit approval at that time.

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
  - `e2e` (Playwright, 35 tests).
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

Nine additive migrations go after the production head `c4e7a1b9d2f5`:

| Revision | Feature | Change | Locks |
|---|---|---|---|
| `5c2d7e9a1f03` | E retry | New table `extraction_attempts`; nullable column `processing_failure_reason` on `cv_documents` and `job_descriptions` | `lock_timeout` 5 s; ADD COLUMN nullable (metadata only) |
| `7a1e4c8b2d56` | D organisation profile | New table `organization_profile_changes` with a partial unique index | New table only |
| `9d3b6f2a8c41` | H deletion | New table `account_deletion_requests` with a partial unique index | New table only |
| `b3e8f1c6a2d9` | Sessions | Nullable `last_used_at`, `device_label` on `refresh_token_families`; the `revoked_reason` CHECK gains `user_revoked` | ADD COLUMN nullable; dropping and re-adding the CHECK scans the table once under an ACCESS EXCLUSIVE lock (small table). Its downgrade fails while `user_revoked` rows exist (tested) |
| `d6a2c9e4f817` | Legal hold | New table `legal_holds` with a partial unique index | New table only |
| `e2b7d4a9c3f1` | Phase 3: consent history append-only | Guard function and `BEFORE UPDATE OR DELETE` / `BEFORE TRUNCATE` triggers on `candidate_access_audit_events` (only the foreign-key `SET NULL` of a deleted row's reference is allowed) | `CREATE TRIGGER` takes a brief SHARE ROW EXCLUSIVE lock; no rows change |
| `f4c1a8e6b2d7` | Phase 3: registration limit | New table `registration_attempts` (id, `client_key`, `created_at`) with an index | New table only |
| `a8d3f5c1e9b4` | Durable organisation notices | New table `email_outbox` (ids only) | New table only |
| `b9e4a6d2f0c5` | Foreign-key indexes | 11 indexes on 7 tables, 4 of them already in production | `CREATE INDEX` blocks writes to each table while it builds (seconds at most at current sizes); `lock_timeout` 5 s |

No existing row is changed. Each migration has a downgrade. Verified on PostgreSQL 16 + pgvector:
- downgrade and re-upgrade round trips (`test_*_postgres.py`);
- the schema-drift check `test_migrated_schema_matches_the_models`.

The single head was checked with `alembic heads` (it shows `b9e4a6d2f0c5`).

- [ ] Confirm the Neon target (runbook section 3, step 1).
- [ ] `alembic heads` shows exactly `b9e4a6d2f0c5`.
- [ ] Record a manifest of production **before** the backup, read-only (section 9.4), so the backup can be verified against it.
- [ ] Neon branch backup and a verified `pg_dump` (runbook step 3; use the file name `careeros-before-b9e4a6d2f0c5.dump`).
- [ ] **Owner approval**, then stage `MIGRATION_APPROVED_REVISION=b9e4a6d2f0c5` (runbook step 5). The gate applies all nine migrations in one release only when that exact head is approved.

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
- **Readiness:** point an uptime monitor at `/health/ready` once an hour (503 means the instance cannot reach the database). Checking every few minutes [uses up Neon's free allowance](../operations/monitoring-and-incident-response.md). Fly's own check stays on `/health`.
- **Backups:** the Neon point-in-time window determines how long erased data persists in backups. The proposed window is 7 days (decision 1).

## 7. Rollback

- **Application:** return to the previous image (v19, `rel-65fb297`) with `fly machine update`, **not** `fly deploy`: v19's release step refuses the newer schema ([runbook](release-runbook.md), section 9). Its code does not read the new tables or columns, so it runs on the migrated schema. v19 ignores the new `sid` claim; families revoked as `user_revoked` stay revoked under v19. Legal holds are not honoured by v19's purge script, but its purge is locked too.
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

## 9. Phase 3 additions

**Nothing here has been done in production.** Each item that changes production needs the owner's approval at that time.

### 9.1 Decisions (Phase 3)

| # | Decision | Default built |
|---|---|---|
| 10 | Registration limit values | 10 an hour per client address, 300 an hour in total (`REGISTRATION_*`) |
| 11 | After the Phase 5 release, set `CLIENT_IP_HEADER=Fly-Client-IP` and check it at once ([steps](../operations/visitor-address-and-rate-limits.md)) (S-2) | Unset: per-address limits fall back to the global limit only |
| 12 | Apply the least-privilege role script `deploy/neon-app-role.sql` (S-1) | Not applied; the app still uses the owner role |
| 13 | Statement timeout | Off in v21. 15 seconds from the Phase 5 release ([why](../phase-5/04-memory-timeouts-and-performance.md)) |
| 14 | Real-data release (`DATA_MODE=live`) | Refused in code until `REAL_DATA_RELEASE_APPROVED` is changed in a reviewed commit; see [real-data-release.md](real-data-release.md) |

### 9.2 Settings (all optional; defaults are safe)

| Setting | Default | Range | Notes |
|---|---|---|---|
| `DATA_MODE` | `demo` | `demo`, `live` | `live` is refused at start-up until the release conditions are met |
| `REGISTRATION_WINDOW_MINUTES` / `REGISTRATION_MAX_PER_CLIENT` / `REGISTRATION_MAX_GLOBAL` | 60 / 10 / 300 | see config | 429 with `Retry-After` when exceeded |
| `EMAIL_SEND_ATTEMPTS` / `EMAIL_RETRY_BACKOFF_SECONDS` | 3 / 0.5 | 1–5 / 0–10 | Transient failures only, one idempotency key per message |
| `EMAIL_TIMEOUT_SECONDS` / `EMAIL_SEND_DEADLINE_SECONDS` | 10 / 25 | 1–60 / 1–120 | Bounds how long a request can wait on email. The deadline must exceed twice the timeout plus the backoff, or a timed-out attempt is never retried |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_TIMEOUT_SECONDS` | 5 / 10 / 30 | see config | SQLAlchemy's defaults; per process. Measured locally, a larger pool did not raise throughput (CPU-bound) |
| `DB_POOL_RECYCLE_SECONDS` | 1800 | 60–86400 | New: replaces connections closed by the pooler |
| `DB_STATEMENT_TIMEOUT_MS` | 15000 (v21: 0, off) | 0–600000 | `SET LOCAL` per transaction; safe behind Neon's pooler. Migrations are not affected |
| `PASSWORD_HASH_MAX_CONCURRENT` / `_MAX_WAITING` / `_WAIT_SECONDS` | 1 / 20 / 20 | 1–16 / 0–35 / up to 60 | After v21. Each password check needs 64 MB. Beyond the queue: 503 `server_busy` |

### 9.3 Least-privilege role (S-1), after decision 12

Follow [database security](../security/database-security.md). Do not create the role in the Neon console: it would not be restricted.

See [deployment-database-roles.md](../deployment-database-roles.md).

### 9.4 Verifying a backup or restore

`backend/scripts/verify_restore.py` compares a restored database with a manifest of the source. Both commands are read-only. The URL is read from an environment variable you set in your own terminal; it is never printed.

```powershell
python -m scripts.verify_restore manifest --url-env SOURCE_DB_URL --out before.json
```

```powershell
python -m scripts.verify_restore verify --url-env RESTORED_DB_URL --manifest before.json
```

It checks the revision, row counts, contents, indexes, constraints, triggers, functions, sequences and extensions, all from one snapshot, and with `--storage storage/cvs` every CV file. It does **not** check grants: after a restore, also re-run the role script and the smoke check. Full procedure: [recovery runbook](../operations/backup-and-disaster-recovery.md). Add `--allow-newer-rows` for a point-in-time restore taken after the manifest. Exit 0 means verified, 1 differences, 2 a usage or connection error. Restore a Neon branch or a `pg_restore` into a scratch database, never into production.

### 9.5 Rollback (Phase 3)

- **Application:** the previous image runs on the migrated schema; it does not read `registration_attempts`. It has no registration limit or data-mode endpoint, and its frontend shows the demo banner unconditionally.
- **Schema:** `e2b7d4a9c3f1` and `f4c1a8e6b2d7` downgrade cleanly (tested round trip). Downgrading `e2b7d4a9c3f1` removes the consent-history guard; prefer to leave it.
- **Role:** to undo the role change, point `DATABASE_URL` back at the owner role (the app works with either).

## 10. Completion-mandate additions (2026-12-22)

| Item | Production step | Status |
|---|---|---|
| Alerts (`ALERT_WEBHOOK_URL`, a secret; optional thresholds) | [Setting up alerts](../operations/monitoring-and-incident-response.md) | PENDING EXTERNAL VERIFICATION |
| Durable notices (`EMAIL_OUTBOX_MAX_AGE_HOURS`, default 72) | None. Uses the same switch as crash recovery (`PROCESSING_RECOVERY_ENABLED`) | COMPLETE LOCALLY |
| Password-reset and verification emails sent after the response | None | COMPLETE LOCALLY |
| Settings → AI usage | None | COMPLETE LOCALLY |
| Idle machine stops (`min_machines_running = 0`) | Owner decides whether to keep one running, so retries and alerts are not delayed (cost) | PENDING OWNER APPROVAL |
