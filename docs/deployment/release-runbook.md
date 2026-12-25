# CareerOS release runbook (Fly.io + Neon)

This complements [fly-neon-guide.md](fly-neon-guide.md), which has the account setup steps. This runbook covers what must be true before, during and after a release, and how to recover.

**Data:** synthetic only until P-0 (`docs/phase-4.1/p0-retention-checklist.md`) is signed off. Every page shows the demo banner (`VITE_DEMO_MODE=true` in the image).

**Current release (v1.0, 2026-12-24):** [acceptance record](release-acceptance-v1.0.0.md), [release package](release-package-v1.0.md), [checklist and results](release-day-checklist-v1.0.md).

**Related:** [checklist used for v20](enterprise-operations-checklist.md), [backup and recovery](../operations/backup-and-disaster-recovery.md), [monitoring and incidents](../operations/monitoring-and-incident-response.md), [database roles](../security/database-security.md).

## 1. What the release contains

### Release record: v21, 2026-12-23 (replaced by v1.0)

Security fix, approved by the owner: `pypdf` 7.4.2 and the CV parser memory limit ([evidence](../security/pypdf-memory-exhaustion.md)). Synthetic data only. Times are UTC. Git tag `v21`; [acceptance report](release-acceptance-v21.md).

| Item | Value |
|---|---|
| Commit | `f485da07a0ca9446d162d3d622ae31a001e52da5` (CI run 51165072591: success) |
| Image | `careeros-rel:f485da0`, pushed as `rel-f485da0` with digest `sha256:54095397aac6cfd15b34c705ebaedd8b6d7635a152797cb2ba035bcbdef8a9ae`; Fly reports `sha256:96d2e0fed2684c34e35c294e2d00d4007d8c28ea55d8f60d4f08d45494dabdf1` |
| Difference from v20 | `pypdf`, `text_extractor.py`, one limit in `config.py`. Same packages otherwise, same frontend apart from line endings |
| Encrypted backup | `prod-20261223T123302Z.dump.gpg`, production read at 12:34:02; checksum and test restore verified (34 tables) |
| CV storage snapshot | `<snapshot-id>`, status `created`, 12:35:36 |
| Deployment | 12:38:17 to 12:38:57, exit 0. About 10 seconds of interruption, measured from outside |
| Database | No migration: still `b9e4a6d2f0c5`, 34 tables. No setting or secret changed |
| Checks on the live site | Smoke check 21 of 21; PDF and Word tests passed; demo mode and banner confirmed |
| 30-minute watch | 172 of 172 readiness checks on both addresses, slowest 1.03 s; no server error, restart or out-of-memory kill |
| Rollback | `fly machine update` to v20: [command](../operations/backup-and-disaster-recovery.md#emergency-rollback-of-the-application). This brings the vulnerabilities back |

### Release record: v20, 2026-12-22 (replaced by v21)

Deployed and accepted for demonstration with synthetic data: [acceptance record](release-acceptance-v20.md). Commit `0ca1e90`, image `rel-0ca1e90`.

Everything on `rebuild-v2` after v19, up to that commit. Migration head **`b9e4a6d2f0c5`**: nine additive migrations after v19's `c4e7a1b9d2f5`, listed in the checklist, section 3. On a synthetic database of about 221,000 rows they took 8–11 seconds in each direction and changed no row count.

### Earlier release (history)

| Area | State |
|---|---|
| Migration head | `9d3e5b7a1c20` (career workspace), on top of `3f8a1c2d9b47` (audit integrity) |
| New tables | `saved_jobs`, `application_tracking_events`, `interview_preparations`, `user_preferences`, `ai_usage_events` |
| New columns | `candidates.profile_details` (JSON, default `{}`), `job_descriptions.source` (default `manual`, backfilled) |
| Migration character | Additive only: no existing row deleted, no existing column changed or dropped. The downgrade drops only what the upgrade created. |

### Release record: v19, 2026-12-20 (multi-role accounts, consent, insights and RAG)

Deployed and accepted. Commit `65fb297` on `rebuild-v2`; Fly release **v19**, image `registry.fly.io/careeros-demo:rel-65fb297` (`sha256:2826337898fffd6cea29d77b09fb06aa626b7a80714a5bf9aa1b289ee2f07bd2`).

| Step | Result |
|---|---|
| Database | Neon endpoint `ep-floral-silence-bjuyc1li` (eu-west-2), database `neondb`, schema `public`, PostgreSQL 18.7. App and migrations both connect as `neondb_owner` (pooled and direct host); no `careeros_app` role exists, so no grants were needed. pgvector 0.8.7 available, installed by the migration. |
| Backup | Logical `pg_dump` (PostgreSQL 18 client, custom format) taken immediately before deploying: `prod-20261220T204827Z.dump`, 20:48:40 UTC, WAL `0/2166C80`, revision `9d3e5b7a1c20`. Verified by restoring into a scratch PostgreSQL 18 and comparing exact row counts of all 25 tables with production: identical. An earlier dump `prod-20261220T203550Z.dump` was verified the same way. Kept outside the repository by the operator. Neon point-in-time restore to before 20:51 UTC is the second recovery path. |
| Rehearsal | Both dumps restored locally and upgraded `9d3e5b7a1c20 → c4e7a1b9d2f5`: existing row counts unchanged, four new empty tables, `vector` in `extensions`, HNSW index present. The production image's release step refused without approval (exit 1) and migrated with it. |
| Release | `MIGRATION_APPROVED_REVISION=c4e7a1b9d2f5` staged, `fly deploy`; release step applied the four migrations ("database now at c4e7a1b9d2f5"); machine healthy. |
| Acceptance | `https://fextechcareeros.com`, from inside the machine: 69 PASS, 0 FAIL, 3 informational. Real `gpt-6-luna` CV and job extraction, application draft (left as draft), interview preparation; real `text-embedding-3-small` vectors in Neon pgvector (1536 dimensions), job evidence, grounded answer and declined unanswerable question; consent request, grant, recruiter view and comparison, revocation; role and organisation isolation; registration, unverified sign-in refused, resend verification, reset request, organisation registration pending, recruiter invitation; Resend accepted a direct test message. Test records removed afterwards. |

The checklist below is kept for the next release.

### Release checklist used for v19

Production is at `9d3e5b7a1c20`. This release adds five migrations on top of it. Section 3 applies, with the approval naming the new head:

| Revision | Adds |
|---|---|
| `5c8e1f3a7b24` | `login_attempts` table (sign-in throttling) |
| `7a2d4c9e1f63` | Nullable columns: `users.full_name`, `users.registration_notice_sent_at`, `organizations.contact_phone`, `organizations.registration_notice_sent_at` |
| `8b4e2f6a9c17` | `organization_invitations` and `audit_events` tables, plus append-only triggers on `audit_events` |
| `c4e7a1b9d2f5` (head) | Schema `extensions` and the `vector` extension in it (if missing), `GRANT USAGE ON SCHEMA extensions TO PUBLIC`, the `document_chunks` table with an HNSW index, and two more allowed values in the `ai_usage_events.operation` check. Additive; no existing row changes. |

**Before deploying (operator):**

1. **Backup.** Create a Neon branch (or note the point-in-time restore timestamp) of the production database. Record its name.
2. **pgvector.** Neon provides `vector`; the migration runs `CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions` as `neondb_owner` (the `ALEMBIC_DATABASE_URL` role). To check first: `SELECT name, default_version FROM pg_available_extensions WHERE name = 'vector';` should return one row.
3. **OpenAI.** `fly secrets set --stage OPENAI_API_KEY=...` (enter it through the secret-input method in section 2; never in a file). Without it, every AI feature answers 503 "not configured" and nothing else is affected.
4. **Approval.** `fly secrets set --stage MIGRATION_APPROVED_REVISION=c4e7a1b9d2f5`.
5. **Email.** Confirm the `EMAIL_FROM` domain is verified in Resend, or verification and reset emails won't arrive.
6. **Deploy** from a clean commit: `fly deploy`. The release step migrates `9d3e5b7a1c20 → c4e7a1b9d2f5` and then the machine starts.

- **Never downgrade `8b4e2f6a9c17` or later on production.** Its downgrade drops the audit history.
- **Database role:** if the app runs as the restricted `careeros_app` role, grant it read/write on `login_attempts`, `organization_invitations`, `audit_events` (insert and select only) and `document_chunks`, and USAGE on their sequences. See [readiness-report.md](../multi-role/readiness-report.md), deployment gaps.
- **Links in emails** now use `https://fextechcareeros.com` (`fly.toml` `FRONTEND_URL`); `careeros-demo.fly.dev` stays an allowed origin.
- **Behaviour changes users will notice:**
  - a name is required at registration;
  - duplicate registrations get the normal "check your email" answer;
  - the reject endpoint needs `{"confirm": true}`;
  - `grant_platform_admin` needs `--reason` and `--operator`;
  - new: candidate profile sharing by email request, organisation insights, "Ask my CV" and CV evidence per job ([docs/rag/README.md](../rag/README.md)).
- **After deploying**, run the smoke checks in [manual-testing.md](../multi-role/manual-testing.md), "Production smoke checks", plus: `/health` is 200; `POST /api/v1/assistant/ask` without a token is 401; signed in as a candidate with an approved CV, "Find evidence" on a job returns evidence.

## 2. Configuration

### Secrets: set with `fly secrets`, never in files

| Name | Needed for | Notes |
|---|---|---|
| `DATABASE_URL` | the app | Neon **pooled** host (`...-pooler...`). The owner role on the first deploy, then the restricted `careeros_app` role (guide step 6). |
| `ALEMBIC_DATABASE_URL` | the release step (migrations) | Neon **direct** host (no `-pooler`), owner role (`neondb_owner`). The release step refuses a pooled host. |
| `MIGRATION_APPROVED_REVISION` | approving a migration | Set to the exact head revision **only after** the section 3 checks. Without it, a deploy that needs a migration is refused and nothing changes. |
| `JWT_SECRET_KEY` | sign-in tokens | 32+ random bytes; changing it does **not** end existing sessions |
| `DEMO_PASSWORD` | synthetic demo accounts | 12+ characters |
| `OPENAI_API_KEY` | AI features | Optional. Without it, AI requests are refused with a clear "not available" message and nothing is counted. |
| `RESEND_API_KEY` | email delivery | Optional. Without it, registration says plainly that no email was sent. |

### Entering secret values safely (Windows PowerShell 5.1)

These commands are written for **Windows PowerShell 5.1**, the version built into Windows. They also work in PowerShell 7. Check yours with `$PSVersionTable.PSVersion`.

**Rules every command below follows:**
- **Hidden input:** a value is typed at a hidden `Read-Host -AsSecureString` prompt, or generated without being displayed. It never appears on screen, in your shell history or in a command's arguments; `fly secrets import` reads it from standard input.
- **Trimming:** surrounding spaces and line breaks are removed. A pasted value often carries a trailing space, and a trailing space in `DATABASE_URL` once broke every sign-in.
- **Refusal:** an empty value, or one in the wrong form, is refused and the secret is left unchanged. The refusal message never repeats the value.
- **Staging:** every command uses `--stage`, so nothing restarts until you apply the change (see "Which Fly commands restart the app" below).
- **No `-MaskInput`:** never use `Read-Host -MaskInput`. It is PowerShell 7 only; in 5.1 it fails before you can type, and the command then stores an **empty** secret that Fly still lists as "Deployed".

**Database URLs.** Copy each string from Neon (Connect) exactly as shown, including `?sslmode=require&channel_binding=require`. The commands refuse:
- a value that isn't a PostgreSQL URL;
- a value with no `sslmode=require` (or `verify-ca` / `verify-full`);
- the wrong host type.

`DATABASE_URL` must be the **pooled** host (contains `-pooler`): the owner role for the first deploy, then the `careeros_app` role (guide step 6).

```powershell
$s = Read-Host -AsSecureString "Neon POOLED connection string (DATABASE_URL)"; $v = (New-Object System.Management.Automation.PSCredential "x", $s).GetNetworkCredential().Password.Trim(); Remove-Variable s; if ($v -match '^postgres(ql)?://' -and $v -match 'sslmode=(require|verify-ca|verify-full)' -and $v -match '-pooler\.') { "DATABASE_URL=$v" | fly secrets import --stage --app careeros-demo } else { "Refused (empty, not a TLS PostgreSQL URL, or not the -pooler host): secret left unchanged" }; Remove-Variable v
```

`ALEMBIC_DATABASE_URL` must be the **direct** host (no `-pooler`) with the owner role. The release step refuses a pooled host too.

```powershell
$s = Read-Host -AsSecureString "Neon DIRECT owner connection string (ALEMBIC_DATABASE_URL)"; $v = (New-Object System.Management.Automation.PSCredential "x", $s).GetNetworkCredential().Password.Trim(); Remove-Variable s; if ($v -match '^postgres(ql)?://' -and $v -match 'sslmode=(require|verify-ca|verify-full)' -and $v -notmatch '-pooler\.') { "ALEMBIC_DATABASE_URL=$v" | fly secrets import --stage --app careeros-demo } else { "Refused (empty, not a TLS PostgreSQL URL, or a -pooler host): secret left unchanged" }; Remove-Variable v
```

**JWT signing key.** This generates a new random key and stores it without ever displaying it. Changing it does not end existing sessions: a browser that is signed in gets a new token with its refresh cookie. To [sign everyone out](../operations/backup-and-disaster-recovery.md#complete-recovery-step-by-step), see step 8 there.

```powershell
$v = (backend\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))").Trim(); if ($v.Length -eq 64) { "JWT_SECRET_KEY=$v" | fly secrets import --stage --app careeros-demo } else { "Key generation failed: secret left unchanged" }; Remove-Variable v
```

**Resend API key.** Paste it from the Resend dashboard (API Keys); a key with "Sending access" only is enough. Keys start with `re_`.

```powershell
$s = Read-Host -AsSecureString "Resend API key"; $v = (New-Object System.Management.Automation.PSCredential "x", $s).GetNetworkCredential().Password.Trim(); Remove-Variable s; if ($v -like 're_*') { "RESEND_API_KEY=$v" | fly secrets import --stage --app careeros-demo } else { "Refused (empty or not a Resend key): secret left unchanged" }; Remove-Variable v
```

**Demo password** (demo deployments only), at least 12 characters:

```powershell
$s = Read-Host -AsSecureString "Demo password (12+ characters)"; $v = (New-Object System.Management.Automation.PSCredential "x", $s).GetNetworkCredential().Password.Trim(); Remove-Variable s; if ($v.Length -ge 12) { "DEMO_PASSWORD=$v" | fly secrets import --stage --app careeros-demo } else { "Refused (shorter than 12 characters): secret left unchanged" }; Remove-Variable v
```

Changing `DEMO_PASSWORD` after the seed has run doesn't change the existing demo accounts' passwords: the seed only creates missing data. To give `demo.candidate@example.com` the new value, run `python -m scripts.demo_credentials close --execute`.

**Any other secret** (for example `OPENAI_API_KEY`). Replace `NAME` in both places:

```powershell
$s = Read-Host -AsSecureString "Value for NAME"; $v = (New-Object System.Management.Automation.PSCredential "x", $s).GetNetworkCredential().Password.Trim(); Remove-Variable s; if ($v) { "NAME=$v" | fly secrets import --stage --app careeros-demo } else { "Nothing entered: secret left unchanged" }; Remove-Variable v
```

`MIGRATION_APPROVED_REVISION` is not a secret value, just a revision id, so it is set directly. It still means approval and follows section 3.

**Confirming a secret arrived, without revealing it.** `fly secrets list` shows names and "Deployed", even for an empty value, so check the length the running app sees. The output is a number only; `0` means empty or missing. The `--%` token makes PowerShell 5.1 pass the nested quotes to `fly` unchanged; without it the command fails. Replace `NAME`:

```powershell
fly --% ssh console --app careeros-demo -C "python -c \"import os; print(len(os.environ.get('NAME', '')))\""
```

### Which Fly commands restart the app

| Command | Restarts the app? | What it does |
|---|---|---|
| `fly secrets import --stage …`, `fly secrets set --stage …`, `fly secrets unset --stage …` | **No** | Stores the change only. It takes effect at the next `fly secrets deploy` or `fly deploy`. |
| `fly secrets deploy --app careeros-demo` | **Yes** | Applies the staged secrets: a new release of the **current** image, so the machine restarts. |
| `fly secrets import` / `set` / `unset` **without** `--stage` | **Yes** | Stores the change and applies it at once, like the two rows above together. |
| `fly deploy --app careeros-demo --ha=false` | **Yes** | Builds a new image, runs the release step (the migration gate in section 3), then replaces the machine. Staged secrets go live with it. |
| `fly machine restart <id> --app careeros-demo` | **Yes** | Restarts with the same image and secrets. |
| `fly secrets list`, `fly releases`, `fly status`, `fly logs`, the length check above | **No** | Read-only. |

**Migrations:** any change that creates a release runs on a machine start, so treat every "Yes" above as a possible migration. The release step migrates only if `MIGRATION_APPROVED_REVISION` names this image's head revision, and only over the direct URL. Otherwise it changes nothing (database already current) or refuses, and the running version stays.

### Plain settings in `fly.toml`

Neon shows both connection strings under Connect, with a "Connection pooling" toggle. Copy them as given (`postgresql://...?sslmode=require&channel_binding=require`): the app converts the prefix to its psycopg driver itself, and turns off automatic prepared statements on pooled hosts.

`APP_ENV=production`, `COOKIE_SECURE=true`, `FRONTEND_URL` and `CORS_ORIGINS` (both the public HTTPS address), AI model and limit settings, and `DEMO_SEED`.

Optional per-user AI limits over a rolling 24 hours, shown here with their defaults:

| Setting | Default |
|---|---|
| `AI_DAILY_LIMIT_CV_EXTRACTION` | 20 |
| `AI_DAILY_LIMIT_JOB_DESCRIPTION_EXTRACTION` | 50 |
| `AI_DAILY_LIMIT_APPLICATION_GENERATION` | 30 |
| `AI_DAILY_LIMIT_INTERVIEW_PREPARATION` | 10 |

`EMAIL_FROM` defaults to Resend's shared test sender, `onboarding@resend.dev`. That sender delivers **only to the Resend account owner's own address**. To email other people, verify a domain in Resend (DNS records at your registrar), then set `EMAIL_FROM="FlexTech CareerOS <no-reply@your-domain>"` in `fly.toml`.

### HTTPS, cookies and CORS

- Fly terminates TLS. `force_https = true` redirects plain HTTP.
- The app sends HSTS (`max-age=31536000`) because `COOKIE_SECURE=true`.
- Frontend and API share one origin, so the refresh cookie (`HttpOnly`, `Secure`, `SameSite=Lax`, path `/api/v1/auth`) is first-party and CORS only needs the public address.
- With a custom domain, change `FRONTEND_URL` and `CORS_ORIGINS` together.

### Logging

- The image runs Uvicorn with `--no-access-log`: its access log would write reset and verification tokens (carried in the URL query string) to the logs.
- The app's own structured request log records method, path, status and request id, never query strings or bodies.

## 3. Migration safety: before any deploy that changes the schema

`fly.toml` runs `python -m scripts.release_migrate` as the release step of every deploy:
- **Database current:** it does nothing.
- **Database behind:** it migrates **only** when `MIGRATION_APPROVED_REVISION` names exactly this image's head revision.
- **Otherwise:** it refuses, the release is aborted and the running version stays.

Follow these steps before setting the approval:

1. **Confirm the target.** In the Neon console, check that the branch and database in `ALEMBIC_DATABASE_URL` are the production ones.
2. **Verify the chain.** Run these locally, with no database connection needed:

   ```powershell
   backend\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini heads
   ```

   ```powershell
   backend\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini history -r c4e7a1b9d2f5:head
   ```

   The output must show one head and the expected revisions.
3. **Back up, then verify the backup.**
   - Create a Neon branch from production (Console → Branches → Create branch). It's an instant copy you can restore from or connect to.
   - Additionally, take a `pg_dump` to a location you control. Run it in your own terminal, so the connection string never enters chat or a file in the repository:

     ```powershell
     pg_dump --format=custom --no-owner --file careeros-before-b9e4a6d2f0c5.dump "<owner connection string without +psycopg>"
     ```

   - Verify the dump:

     ```powershell
     pg_restore --list careeros-before-b9e4a6d2f0c5.dump
     ```

     It must list the tables and exit with code 0.
4. **Confirm it is safe.** The migrations are additive: see section 1. They were verified on disposable PostgreSQL 16:
   - upgrade from empty;
   - upgrade of a populated historical schema;
   - downgrade, then re-upgrade;
   - `alembic check` reported no drift.
5. **Approve, then deploy.** Only the project owner approves a production migration. The approval is this secret, staged so nothing restarts:

   ```powershell
   fly secrets set --stage --app careeros-demo MIGRATION_APPROVED_REVISION=b9e4a6d2f0c5
   ```

   An approval names one revision, so it can never let a later migration through. You may leave it set, or remove it once the release succeeds:

   ```powershell
   fly secrets unset --stage --app careeros-demo MIGRATION_APPROVED_REVISION
   ```

For the **first** deploy, the Neon database is empty, so there is nothing to back up. Steps 1, 2 and 5 still apply.

## 4. Deploy

Follow guide sections 3 to 6, then run section 5 below.

## 5. Post-deployment verification

1. Run the automated smoke check from the repository. It is read-only apart from one sign-in and sign-out, makes no AI call and sends no email. Type the password at the hidden prompt: it's passed to the check through an environment variable that exists only for this command, and is removed afterwards. It signs in as the seeded demo candidate (`DEMO_PASSWORD`):

   ```powershell
   $s = Read-Host -AsSecureString "Demo password"; $env:DEMO_PASSWORD = (New-Object System.Management.Automation.PSCredential "x", $s).GetNetworkCredential().Password; Remove-Variable s; if ($env:DEMO_PASSWORD) { backend\.venv\Scripts\python.exe -m scripts.smoke_check https://careeros-demo.fly.dev } else { "Nothing entered: smoke check not run" }; Remove-Item Env:DEMO_PASSWORD -ErrorAction SilentlyContinue
   ```

   Or, once a dedicated verified test account with synthetic data exists, as that account (both variables are needed; the address and password are never printed):

   ```powershell
   $env:SMOKE_EMAIL = (Read-Host "Test account email").Trim(); $s = Read-Host -AsSecureString "Test account password"; $env:SMOKE_PASSWORD = (New-Object System.Management.Automation.PSCredential "x", $s).GetNetworkCredential().Password; Remove-Variable s; if ($env:SMOKE_EMAIL -and $env:SMOKE_PASSWORD) { backend\.venv\Scripts\python.exe -m scripts.smoke_check https://careeros-demo.fly.dev } else { "Email or password missing: smoke check not run" }; Remove-Item Env:SMOKE_EMAIL, Env:SMOKE_PASSWORD -ErrorAction SilentlyContinue
   ```

   It checks:
   - health and the HTTPS redirect;
   - HSTS and the other security headers;
   - that the frontend loads and `/docs` is not published;
   - anonymous refusal;
   - sign-in, the cookie flags, the dashboard, jobs, CVs and applications;
   - that every listed job has a known source label, and, for the demo candidate, that the seeded synthetic jobs are there;
   - sign-out.

   Checks that cannot apply are reported as SKIPPED with the reason, never as passed: no published jobs, or no candidate profile yet on a fresh test account. For the demo candidate both of those are failures, because the seed creates them. Setting only one of `SMOKE_EMAIL` / `SMOKE_PASSWORD` is a failure.
2. Manual checks in a browser:
   - registration of a test address you own;
   - the email arrives (only if `RESEND_API_KEY` and a verified sender are set);
   - verifying the email, then signing in.
3. CV upload with the synthetic CV only. A real AI extraction makes one billable call; run it only if you approve the spend.
4. `fly logs`: no `ERROR` lines other than deliberate "not configured" refusals, and no tracebacks.

## 6. Backup and recovery

| What | How | Recovery |
|---|---|---|
| Database | Neon point-in-time restore (the window depends on your plan: check Console → Settings), plus a Neon branch and a `pg_dump` before every migration | Restore a branch to a point in time, or `pg_restore` into a new database and switch `DATABASE_URL` |
| CV files (volume `careeros_storage`) | Fly takes automatic daily volume snapshots (check retention under the volume in the Fly dashboard) | `fly volumes snapshots list <volume-id>`, then create a new volume from a snapshot |
| Application | Every deploy is a Fly release | `fly releases --app careeros-demo`, then follow section 9. After a migration, `fly deploy` with the old image is refused. |

Test a restore once, into a scratch Neon branch, before relying on it, and verify it with `backend/scripts/verify_restore.py`: record a read-only manifest of the source first, then compare the restored copy with it (revision, every table's row count, the append-only guard triggers, extensions). Commands: [enterprise-operations-checklist.md](enterprise-operations-checklist.md), section 9.4.

**Recovery objectives** ([agreed for the demonstration](../operations/backup-and-disaster-recovery.md#recovery-point-and-time)). With the current setup the expected recovery point is the Neon point-in-time window (seconds of data loss, within that window) and the recovery time is how long it takes to restore a branch and switch `DATABASE_URL` (minutes, by hand).

**Background work after a restart.** CV and job extractions are leases in the database: the recovery worker started with the app takes over any claim older than `PROCESSING_RECOVERY_TIMEOUT_SECONDS`, so a crash or redeploy loses no queued work (it may repeat one AI call). Application generation is never repeated automatically.

## 7. Monitoring

- **Fly health check:** `GET /health` every 30 s; an unhealthy machine is restarted. Fly also shows machine state, memory and restarts in the dashboard.
- **Logs:** `fly logs --app careeros-demo`. The logs are structured JSON with a request id on every line, and the client sees the same id as "Reference" on errors.
- **Cost:** an OpenAI spending limit and alert (S-0), the per-user AI limits above, and Fly billing alerts.
- **Alerts:** see [monitoring and incident response](../operations/monitoring-and-incident-response.md).
- **Needed before real data:** an external uptime monitor on `https://<app>/health/ready`. Note that the machine auto-stops when idle, so the first check after idling may be slow. Check hourly, not every few minutes, on Neon's Free plan ([why](../operations/monitoring-and-incident-response.md)).

## 8. Documentation validation checklist

Run this after changing any command in this runbook or the Fly/Neon guide, and before relying on it for a release.

1. **No unsupported input.** This must print nothing:

   ```powershell
   Select-String -Path docs\deployment\*.md, docs\career-workspace-handover.md -Pattern 'Read-Host -MaskInput' | Where-Object { $_.Line -notmatch 'never use|no `Read-Host -MaskInput`|PowerShell 7 only' }
   ```

2. **No secret value on a command line.** No `fly secrets set` line gives a value for `DATABASE_URL`, `ALEMBIC_DATABASE_URL`, `JWT_SECRET_KEY`, `RESEND_API_KEY`, `OPENAI_API_KEY` or `DEMO_PASSWORD`. Every such secret uses a hidden prompt or a generated value piped into `fly secrets import`. This must print nothing:

   ```powershell
   Select-String -Path docs\deployment\*.md, docs\career-workspace-handover.md -Pattern 'secrets set .*(DATABASE_URL|JWT_SECRET_KEY|API_KEY|DEMO_PASSWORD)\s*='
   ```

3. **Empty input refused.** Every secret command has an `if (...) { ... } else { "...left unchanged" }` guard. Every smoke-check command runs only when its password is non-empty.
4. **Tested on Windows PowerShell 5.1.** Each changed command has been run there (`$PSVersionTable.PSVersion` shows 5.1), with `fly` replaced by a harmless stand-in that prints only the received name and value length.
5. **Restart behaviour stated.** Each command says whether it stages (`--stage`) or applies at once, matching "Which Fly commands restart the app".
6. **Safeguards intact.**
   - Section 3 still requires the backup and checks before `MIGRATION_APPROVED_REVISION` is set.
   - `fly.toml` still runs `python -m scripts.release_migrate`.
   - The pooled and direct URL guards are still in place.
7. **After a real change:** the length check prints a number above `0` for every secret you set, and `fly secrets list` shows the expected names.

## 9. Rollback

**For v21, use the [emergency rollback](../operations/backup-and-disaster-recovery.md#emergency-rollback-of-the-application).** It returns to v20 and brings the PDF vulnerabilities back. The steps below are the general rules; the examples are from the v20 release.

Rolling back production needs the owner's approval, except to contain an incident already in progress.

1. **Refused release step:** nothing changed. The old version is still serving.
2. **Bad release, schema not changed by it:** `fly deploy --app careeros-demo --ha=false --image <previous image>`.
3. **Bad release after its migrations ran** (as in the v20 release): `fly deploy` with the old image **does not work**. That image's release step finds a revision it does not know and refuses ("unknown to this image"). Change the machine's image directly, which does not run the release step:

   ```powershell
   fly machine list --app careeros-demo
   ```

   ```powershell
   fly machine update <machine-id> --app careeros-demo --image registry.fly.io/careeros-demo:rel-65fb297
   ```

   v19 runs on the migrated schema, because every pending migration only adds. On 2026-12-22 the exact v19 image from Fly was run locally: its release step refused the migrated database, and it passed the smoke check there. The machine command was rehearsed on a separate Fly app the same day. Use the pinned command in the [release package](release-package-0ca1e90.md).
4. **Schema:** leave it. Downgrading drops retry history, pending organisation changes, deletion requests, legal holds and unsent notices, so it needs a backup and separate approval.
5. **Data mode:** set `DATA_MODE=demo`.
6. Afterwards: `/health/ready`, the smoke check, and a note in the incident record.
