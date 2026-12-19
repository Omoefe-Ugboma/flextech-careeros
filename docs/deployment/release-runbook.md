# CareerOS release runbook (Fly.io + Neon)

This complements [fly-neon-guide.md](fly-neon-guide.md), which has the account setup steps. This runbook covers what must be true before, during and after a release, and how to recover.

**Data:** synthetic only until P-0 (`docs/phase-4.1/p0-retention-checklist.md`) is signed off. Every page shows the demo banner (`VITE_DEMO_MODE=true` in the image).

## 1. What the release contains

| Area | State |
|---|---|
| Migration head | `9d3e5b7a1c20` (career workspace), on top of `3f8a1c2d9b47` (audit integrity) |
| New tables | `saved_jobs`, `application_tracking_events`, `interview_preparations`, `user_preferences`, `ai_usage_events` |
| New columns | `candidates.profile_details` (JSON, default `{}`), `job_descriptions.source` (default `manual`, backfilled) |
| Migration character | Additive only: no existing row deleted, no existing column changed or dropped. The downgrade drops only what the upgrade created. |

## 2. Configuration

### Secrets: set with `fly secrets`, never in files

| Name | Needed for | Notes |
|---|---|---|
| `DATABASE_URL` | the app | Restricted `careeros_app` role after the first deploy (guide step 6) |
| `ALEMBIC_DATABASE_URL` | the release step (migrations) | Owner role (`neondb_owner`) |
| `JWT_SECRET_KEY` | sign-in tokens | 32+ random bytes; changing it signs everyone out |
| `DEMO_PASSWORD` | synthetic demo accounts | 12+ characters |
| `OPENAI_API_KEY` | AI features | Optional. Without it, AI requests are refused with a clear "not available" message and nothing is counted. |
| `RESEND_API_KEY` | email delivery | Optional. Without it, registration says plainly that no email was sent. |

### Plain settings in `fly.toml`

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

`fly.toml` runs `alembic upgrade head` as the **release step of every deploy**. Deploying is therefore a production migration whenever the image contains a new revision. Follow these steps every time:

1. **Confirm the target.** In the Neon console, check that the branch and database in `ALEMBIC_DATABASE_URL` are the production ones.
2. **Verify the chain.** Run these locally, with no database connection needed:

   ```powershell
   backend\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini heads
   ```

   ```powershell
   backend\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini history -r 3f8a1c2d9b47:head
   ```

   The output must show one head and the expected revisions.
3. **Back up, then verify the backup.**
   - Create a Neon branch from production (Console → Branches → Create branch). It's an instant copy you can restore from or connect to.
   - Additionally, take a `pg_dump` to a location you control. Run it in your own terminal, so the connection string never enters chat or a file in the repository:

     ```powershell
     pg_dump --format=custom --no-owner --file careeros-before-9d3e5b7a1c20.dump "<owner connection string without +psycopg>"
     ```

   - Verify the dump:

     ```powershell
     pg_restore --list careeros-before-9d3e5b7a1c20.dump
     ```

     It must list the tables and exit with code 0.
4. **Confirm it is safe.** The migration is additive: see section 1. It was verified on disposable PostgreSQL 16:
   - upgrade from empty;
   - upgrade of a populated historical schema;
   - downgrade, then re-upgrade;
   - `alembic check` reported no drift.
5. **Approve, then deploy.** Only the project owner approves a production migration.

For the **first** deploy, the Neon database is empty, so there is nothing to back up. Steps 1, 2 and 5 still apply.

## 4. Deploy

Follow guide sections 3 to 6, then run section 5 below.

## 5. Post-deployment verification

1. Run the automated smoke check from the repository. It is read-only apart from one demo sign-in and sign-out, makes no AI call and sends no email:

   ```powershell
   $env:DEMO_PASSWORD = Read-Host -MaskInput "Demo password"; backend\.venv\Scripts\python.exe -m scripts.smoke_check https://careeros-demo.fly.dev; Remove-Item Env:DEMO_PASSWORD
   ```

   It checks:
   - health and the HTTPS redirect;
   - HSTS and the other security headers;
   - that the frontend loads and `/docs` is not published;
   - anonymous refusal;
   - demo sign-in, the dashboard, jobs, CVs and applications;
   - that demo jobs are labelled synthetic;
   - sign-out.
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
| Application | Every deploy is a Fly release | `fly releases --app careeros-demo`, then `fly deploy --image <previous image>`. If the schema changed, roll the database back only from the pre-migration backup, after approval. |

Test a restore once, into a scratch Neon branch, before relying on it.

## 7. Monitoring

- **Fly health check:** `GET /health` every 30 s; an unhealthy machine is restarted. Fly also shows machine state, memory and restarts in the dashboard.
- **Logs:** `fly logs --app careeros-demo`. The logs are structured JSON with a request id on every line, and the client sees the same id as "Reference" on errors.
- **Cost:** an OpenAI spending limit and alert (S-0), the per-user AI limits above, and Fly billing alerts.
- **Optional:** an external uptime monitor on `https://<app>/health`. Note that the machine auto-stops when idle, so the first check after idling may be slow.
