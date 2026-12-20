# Manual testing: the four roles

These tests run locally, against the local Docker PostgreSQL (`careeros-rebuild-db`, `127.0.0.1:5436`), with synthetic `@example.com` addresses only. They don't touch Fly, Neon or real email.

## 0. Setup (once)

**Database.** The local dev database `careeros_rebuild_dev` is at `3f8a1c2d9b47`, and the multi-role code needs head `8b4e2f6a9c17`. Every migration in between is additive (`9d3e5b7a1c20` career workspace, then the three multi-role ones), but this still changes your dev database, so back it up first. The dump is made inside the container, which already knows its credentials, checked there, then copied out. Windows PowerShell 5.1 redirection would corrupt a binary dump, which is why it isn't piped:

```powershell
docker exec careeros-rebuild-db sh -c 'pg_dump -U "$POSTGRES_USER" -d careeros_rebuild_dev --format=custom --file /tmp/before.dump && pg_restore --list /tmp/before.dump > /dev/null && echo "dump OK"'; docker cp careeros-rebuild-db:/tmp/before.dump careeros_rebuild_dev-before-multirole.dump
```

It must print `dump OK`.

**Backend environment.** `backend/.env` doesn't point at the local database, and it holds a live email key. So for this session, override both in the terminal that runs the backend. Environment variables take precedence over `.env`. Type the local connection string at the hidden prompt; it's in the form `postgresql+psycopg://<user>:<password>@127.0.0.1:5436/careeros_rebuild_dev`, with the values from your Docker setup:

```powershell
$s = Read-Host -AsSecureString "Local dev DATABASE_URL"; $env:DATABASE_URL = (New-Object System.Management.Automation.PSCredential "x", $s).GetNetworkCredential().Password; Remove-Variable s; $env:ALEMBIC_DATABASE_URL = $env:DATABASE_URL; $env:APP_ENV = "development"; $env:RESEND_API_KEY = ""; $env:COOKIE_SECURE = "false"
```

In the same terminal, apply the migrations, then start the backend:

```powershell
cd backend; .venv\Scripts\python.exe -m alembic upgrade head; .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

Start the frontend the usual way (`npm --prefix frontend run dev`) and open `http://localhost:5173`.

**Getting verification links without email.** With `RESEND_API_KEY` empty no email is sent. For an `@example.com` account, a second terminal with the same environment variables prints a fresh link:

```powershell
cd backend; .venv\Scripts\python.exe -m scripts.dev_verification_link someone@example.com
```

That tool refuses to run unless `APP_ENV=development` and the database is `careeros_rebuild_dev`.

**Getting invitation links without email.** Run this from the same kind of second terminal. It does exactly what the administrator's Invite button does (same access checks, same rules, same audit event) and prints the link instead of emailing it:

```powershell
cd backend; .venv\Scripts\python.exe -m scripts.dev_invitation_link rex@example.com --by ada@example.com
```

It refuses to run unless `APP_ENV=development`, both addresses are on example.com, and the database is `careeros_rebuild_dev` with the multi-role migrations applied. The `--by` account must be a verified company admin of an approved organisation. Each run creates a new invitation, which replaces any open one to the same address. Add `--organization-id <id>` only if the admin runs several organisations.

Use the password `Blue-kettle-orbit-71` (or any passphrase) for every test account. Common passwords are refused by design.

## 1. Platform administrator

| # | Step | Expected |
|---|---|---|
| 1.1 | Register `ops@example.com` at `/register` → "I am looking for a job". Verify with the dev link. | "Check your email" page, then verified |
| 1.2 | `cd backend; .venv\Scripts\python.exe -m scripts.grant_platform_admin ops@example.com --reason "Local manual test" --operator "<you>"`, then type the email again | "granted" |
| 1.3 | Run 1.2 again | Refused: already a platform admin |
| 1.4 | Sign in as `ops@example.com` | Lands on `/admin`. The sidebar has a Platform section (Overview, Organisations, Users, Audit log). |
| 1.5 | Overview | Counts match the data; nothing is invented |
| 1.6 | Audit log | "Platform admin granted" with your reason |
| 1.7 | `revoke_platform_admin ops@example.com …` while ops is the only admin | Refused: last platform administrator |

## 2. Company administrator

| # | Step | Expected |
|---|---|---|
| 2.1 | `/register` → "I represent an organisation". Fill the form with `ada@example.com` and an organisation address on example.com. | "Check your email" page |
| 2.2 | Submit the same form again | Same page; nothing new is created (check the Users list later) |
| 2.3 | Sign in before verifying | Refused, with an offer to resend the link |
| 2.4 | Verify with the dev link, then sign in | Home shows "awaiting review"; no Job postings or Team links |
| 2.5 | Open `/employer/jobs` and `/organisation/team` directly | Refused or "not available"; the API answers 403 |
| 2.6 | As ops: Organisations → Pending → Approve | Approved; audit "Organisation approved" |
| 2.7 | As Ada, reload | Home shows the organisation; sidebar has Job postings and Team & invitations |
| 2.8 | Open `/admin` | "This page is not available to your account" |
| 2.9 | Team & invitations → invite `not-an-email` | Inline error, nothing sent |

## 3. Recruiter

| # | Step | Expected |
|---|---|---|
| 3.1 | As Ada, invite `rex@example.com` on Team & invitations | Listed as pending, with a note that the email couldn't be sent (no email key locally); the response never shows the token |
| 3.2 | Run `dev_invitation_link rex@example.com --by ada@example.com` | Prints one link. On reload, Ada's list shows a fresh pending invitation; the one from 3.1 was replaced. |
| 3.3 | Open the link in a private window (signed out) | Shows the organisation and offers "create account" |
| 3.4 | Create the account with a name and password | Signed in and lands on the recruiter home; Job postings is visible, Team isn't |
| 3.5 | Open the same link again | "already used" |
| 3.6 | Run the tool twice for `rex2@example.com`, then open the first link | "no longer valid" (replaced) |
| 3.7 | Run the tool with `--by rex@example.com` | Refused: the recruiter can't invite |
| 3.8 | Open `/organisation/team` as Rex | Not available; the API answers 403 |
| 3.9 | As Ada, remove Rex (confirm) | Rex's next page load shows "No longer available" |
| 3.10 | Existing-account path: register `cal2@example.com` as a candidate and verify, run the tool for that address, then open the link signed in as Cal2 | Offers "accept"; afterwards Cal2 sees both the candidate and the employer areas |

## 4. Candidate

| # | Step | Expected |
|---|---|---|
| 4.1 | Register `cal@example.com` as a job seeker with password `Password2024!` | Refused: too common |
| 4.2 | Register with a passphrase and verify | Signs in to the candidate dashboard; no Employer or Platform links |
| 4.3 | Open `/employer/jobs`, `/organisation/team` and `/admin` | Each refused; nothing loads |
| 4.4 | Sign in with the wrong password 5 times, then the right one | Still "Invalid email or password" (locked for 15 minutes) |
| 4.5 | As ops: Users → search "cal" → Suspend, with no reason | Refused: a reason is required |
| 4.6 | Suspend with a reason | Cal's open session ends on the next action; signing in says the account is inactive |
| 4.7 | Reactivate | Cal can sign in again |
| 4.8 | Audit log | User suspended and User reactivated, with the reason |

## 5. Organisation suspension

| # | Step | Expected |
|---|---|---|
| 5.1 | As ops: suspend Ada's organisation, with a reason | Ada's next page load shows "No longer available" |
| 5.2 | Reactivate | Ada's access returns |

## 6. Production smoke checks (after an approved deploy)

Use synthetic accounts only. Don't create a production platform admin unless the owner has approved it (decision 7).

1. Run the existing automated smoke check (release runbook, section 5).
2. Register a test candidate with an address you own. The email arrives only if `RESEND_API_KEY` and a verified sender are set.
3. Signed out, these must answer 401:
   - `GET https://careeros-demo.fly.dev/api/v1/admin/metrics`
   - `GET https://careeros-demo.fly.dev/api/v1/me/workspace`
4. Signed in as the test candidate, `/admin` must show "not available" and the API must answer 403.
5. `fly logs`: no tracebacks.

## Restoring the dev database afterwards

To return `careeros_rebuild_dev` to its earlier state, stop the backend first (dropping a database fails while anything is connected). Then copy the dump into the container and rebuild the database from it. This deletes everything created during testing, including the tables the newer migrations added:

```powershell
docker cp careeros_rebuild_dev-before-multirole.dump careeros-rebuild-db:/tmp/before.dump; docker exec careeros-rebuild-db sh -c 'dropdb -U "$POSTGRES_USER" careeros_rebuild_dev && createdb -U "$POSTGRES_USER" careeros_rebuild_dev && pg_restore -U "$POSTGRES_USER" -d careeros_rebuild_dev /tmp/before.dump; echo "restore exit $?"; rm /tmp/before.dump'
```

It must print `restore exit 0`, and `alembic_version` is back at `3f8a1c2d9b47`. Dropping and recreating is needed because `pg_restore --clean` only removes objects that are in the dump: the newer tables would stay, and their foreign keys would block the restore. This backup and restore cycle was tested on a scratch copy of the dev database.
