# Deploying the CareerOS demo: Fly.io + Neon

The result is a public HTTPS demo of CareerOS on **synthetic data only**. P-0 is not signed off, so no real candidate data may be used, and every page shows a banner saying so.

**Cost**, from the official pricing pages read on 2026-12-17:

| Item | Monthly cost |
|---|---|
| Fly.io machine (shared-cpu-1x, 512 MB) | $3.69, while running |
| 1 GB volume for CV files | $0.15 |
| Neon free Postgres (1 GB, permanent, no card) | $0 |
| **Total** | about **$3.84** |

That total is inside Fly's **$5 monthly free allowance**, which applies once a card is on the account. The machine also stops when idle, which lowers its cost further. Your only cost is a custom domain, if you want one.

**Everything marked "you" involves your accounts or secrets.** Type secret values only into your own terminal or the provider's console, never into chat or a file in this repository.

## Architecture

```
Browser ──HTTPS──> Fly.io proxy ──> one machine (Docker image)
                                      ├─ uvicorn app.serve:app
                                      │    ├─ /api/v1/*      FastAPI (unchanged API)
                                      │    ├─ /health        health check
                                      │    └─ everything else → built React app (SPA fallback)
                                      └─ volume /app/backend/storage   (uploaded CV files)
                         Neon Postgres (TLS) <── DATABASE_URL (restricted app role)
                                             <── ALEMBIC_DATABASE_URL (owner role, migrations only)
                         OpenAI API (store=false) <── OPENAI_API_KEY
```

The frontend and API share one origin:
- the refresh cookie stays first-party (`HttpOnly`, `Secure`, `SameSite=Lax`, path `/api/v1/auth`);
- no cross-origin requests are needed.

## Files

| File | Purpose |
|---|---|
| `Dockerfile` | Builds the React app, then a Python 3.12 runtime serving it with the API; runs as an unprivileged user |
| `deploy/entrypoint.sh` | Gives that user the mounted CV volume, then drops root |
| `.dockerignore` | Keeps `.env` files, local databases, `node_modules`, tests and docs out of the image |
| `fly.toml` | App, region (London), volume, health check, auto-stop, migrations as the release step, approved AI settings |
| `deploy/neon-app-role.sql` | Restricted database role for the running app (audit guards hold against the app's own credentials) |
| `backend/scripts/seed_demo.py` | Synthetic demo accounts, CV and jobs |

## 1. Install the Fly CLI and sign in (you)

```powershell
iwr https://fly.io/install.ps1 -useb | iex
```

```powershell
fly auth signup
```

Add a card in the Fly dashboard to get the $5 monthly allowance. Fly's pages disagree on whether new free organisations need a card at all; assume yes.

## 2. Create the Neon database (you)

1. Sign up at https://neon.com (free plan, no card).
2. Create a project with Postgres 16, in the region closest to London.
3. **Owner connection strings:** under Connect, for the default role (`neondb_owner`), copy **two** strings and keep them exactly as Neon shows them:
   - with **Connection pooling off** (the host has no `-pooler`): this becomes **`ALEMBIC_DATABASE_URL`**, for migrations;
   - with pooling **on** (the host contains `-pooler`): this becomes **`DATABASE_URL`** for the first deploy.

   The app converts the `postgresql://` prefix itself.
4. **App role:** under Roles, create a role named **`careeros_app`**. Neon shows its password once; keep it in your password manager.

## 3. Create the Fly app and volume (you)

Fly app names are global, so `careeros-demo` may be taken. If it is, choose another name and put it in `fly.toml` in three places: `app`, `FRONTEND_URL` and `CORS_ORIGINS`.

From the repository root:

```powershell
fly apps create careeros-demo
```

```powershell
fly volumes create careeros_storage --region lhr --size 1 --app careeros-demo
```

## 4. Set secrets (you)

Generate a JWT signing key locally:

```powershell
backend\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```

Then set the secrets. Paste the values yourself; they're stored encrypted by Fly, and the app never prints them.

**First deploy:** `DATABASE_URL` uses the owner string too. The app role has no privileges until the tables exist (step 6).

```powershell
fly secrets set --stage --app careeros-demo DATABASE_URL="<owner pooled string>" ALEMBIC_DATABASE_URL="<owner direct string>" JWT_SECRET_KEY="<generated key>" OPENAI_API_KEY="<your key>" DEMO_PASSWORD="<12+ character demo password>"
```

- **Shell history:** `--stage` stores the secrets without restarting anything. A value typed into the command above stays in your PowerShell history. To avoid that, set each secret with the hidden-input command in the release runbook ("Entering a secret value safely"); it also refuses an empty value. Don't use `Read-Host -MaskInput` on Windows PowerShell 5.1: it doesn't exist there, and the secret ends up empty.
- **No AI key:** the demo still works for browsing, matching and the employer screen, but CV extraction and generation are unavailable.

## 5. Deploy

```powershell
fly deploy --app careeros-demo
```

What happens:
1. Fly builds the image on its own builder; Docker isn't needed on your PC.
2. It runs the release step (`python -m scripts.release_migrate`). It creates the tables in Neon only if `MIGRATION_APPROVED_REVISION` is set to this image's head revision; otherwise it stops the release with an explanation and changes nothing. See the release runbook, section 3.
3. It starts the machine.

Check:

```powershell
fly status --app careeros-demo
```

```powershell
curl.exe https://careeros-demo.fly.dev/health
```

`/health` should return `{"status":"healthy"}`.

## 6. Switch the app to the restricted role (you)

1. In the Neon SQL editor, connected as `neondb_owner`, run `deploy/neon-app-role.sql`. The final query should show only `INSERT, SELECT` on `job_application_approvals` and `job_application_events`.
2. Build the **app** connection string: the **pooled** (`-pooler`) host and database, with user `careeros_app` and its password, and `?sslmode=require`.
3. Point the app at it:

   ```powershell
   fly secrets set --app careeros-demo DATABASE_URL="<careeros_app string>"
   ```

   Or enter it hidden, with the runbook's "Entering a secret value safely" command (`NAME` = `DATABASE_URL`). Setting a secret restarts the machine. Migrations keep using `ALEMBIC_DATABASE_URL`, the owner role.

## 7. Demo data (automatic)

With `DEMO_SEED = "true"` in `fly.toml`, the container creates the synthetic demo data at start-up if it's missing:
- `demo.candidate@example.com`: Alex Synthetic, with an approved CV;
- `demo.employer@example.com`: Demo Widgets Ltd, with 4 published jobs.

Both accounts use your `DEMO_PASSWORD` secret.
- **Safe on every start:** the seed is idempotent. It never resets an account or a password, and a failure never blocks start-up.
- **Checking it ran:** look for `Created:` or `Demo data already present` in `fly logs`.
- **Real use:** remove `DEMO_SEED` once P-0 allows real data.

## 8. Custom domain (optional, you)

Point the domain at Fly:

```powershell
fly certs add careers.yourdomain.com --app careeros-demo
```

1. Add the DNS records Fly prints at your domain registrar.
2. Set `FRONTEND_URL` and `CORS_ORIGINS` in `fly.toml` to `https://careers.yourdomain.com`.
3. Run `fly deploy` again.

The first 10 certificates per organisation are free.

## 9. Before showing it

- [ ] The site opens on HTTPS and shows the demo banner.
- [ ] Both demo accounts can sign in.
- [ ] Discover Jobs → **Match my CV** works. No AI call is made: matching is deterministic.
- [ ] **One** live check of an AI feature, which costs well under $0.01: either prepare and generate one application, or post one job as the employer.
- [ ] The OpenAI spending limit and alert (S-0) are still set.
- [ ] Fly dashboard → Billing shows usage inside the free allowance.

## Operating notes

- **Cold start:** the machine stops after a few idle minutes. The next visit takes a few seconds while it starts. Before an interview, open the site a minute early.
- **Registration:** new accounts need email verification. Without `RESEND_API_KEY`, no email is sent, so use the demo accounts. Adding a Resend key, which has a free tier, enables sign-ups.
- **Logs:**

  ```powershell
  fly logs --app careeros-demo
  ```

  The logs are structured JSON. AI calls log usage only, never content.
- **Rollback:** `fly releases --app careeros-demo`, then `fly deploy --image <previous image>`.
- **Data:** synthetic only, until P-0 (`docs/phase-4.1/p0-retention-checklist.md`) is signed off.
