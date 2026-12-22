# Release package: controlled demonstration release (`0ca1e90`)

Prepared 2026-12-22. **Status: PENDING OWNER APPROVAL. Nothing here has been run in production.** Synthetic data only; `DATA_MODE` stays `demo`.

| Item | Value |
|---|---|
| Commit to deploy | `0ca1e902efcd3f668d5cda53a1d4642c0bd0117a` on `rebuild-v2` (CI run 51004020101: seven of seven jobs passed) |
| Now in production | v19, image `careeros-demo:rel-65fb297` (`sha256:2826337898fffd6cea29d77b09fb06aa626b7a80714a5bf9aa1b289ee2f07bd2`), database `c4e7a1b9d2f5` |
| New image | The rehearsed image, pushed as `rel-0ca1e90`; local digest `sha256:af196e5c0662fa094cbf432596f8d82184cc61ffae9db86911be8389eee7eeb8` |
| Migrations | Nine, additive, `c4e7a1b9d2f5` to `b9e4a6d2f0c5` |
| Verified backup | `careeros-backups/prod-20261222T145125Z.dump`, restored and matched: 28 tables, 306 rows, 6 triggers. A new one is taken just before release |
| Configuration change | One: `MIGRATION_APPROVED_REVISION`. `fly.toml`, Dockerfile and requirements are the same as v19 |
| Expected downtime | About 10 to 60 seconds (estimate). One machine is replaced; it takes about 6 seconds to start. Migrations took 4 seconds on a copy of production |

## Rehearsal evidence (local, no internet access, restored production copy)

- The release step refused with no approval, and with the approval production holds today. Nothing changed.
- With the new approval it applied all nine migrations. All 27 original tables kept the same rows and contents.
- v19's release step refuses the migrated database, so `fly deploy` cannot roll back after migration.
- v19 itself runs on the migrated database: same smoke result as before, no errors.
- The new release runs with the restricted database role: no permission errors.
- Workflow acceptance on the release image: 42 of 42, with the test AI provider and emails written to a local folder.

## Before deploying

1. Owner: add a payment card in Fly. Without one, Fly stops the machine after 5 minutes of running.
2. Owner: in Neon, confirm the history window and create the branch described under "Neon recovery".
3. Take the release-day backup (below). Continue only after `BACKUP VERIFIED`.
4. Confirm the live version is still v19 and the database is still at `c4e7a1b9d2f5`.

## Release-day backup

From Git Bash, in the repository folder. Tested against production on 2026-12-22 (read-only, 74 seconds):

```bash
bash deploy/backup-production.sh ../careeros-backups
```

It takes a read-only dump, writes a checksum, restores into a throwaway database and compares the revision, row counts, triggers and extensions with production. Any failure stops it. A sign-in during the dump can cause a count difference: run it again.

The CV volume is separate. Fly takes a daily snapshot, kept for 5 days. For one at release time:

```powershell
fly volumes snapshots create vol_rklzom1gdzgz1y2v --app careeros-demo
```

**Secure storage.** The dumps hold real email addresses and password hashes, and Windows reports that the disk is not encrypted. The owner makes an encrypted copy, choosing the passphrase when asked:

```powershell
& "C:\Program Files\Git\usr\bin\gpg.exe" --symmetric --cipher-algo AES256 <dump file>
```

- Keep the passphrase in a password manager. Without it the copy cannot be opened.
- Store the `.gpg` file and the `.sha256` file away from this computer. Never put a dump in Git, chat or email.
- Test it: decrypt with `--output test.dump --decrypt <file>.gpg`, compare `Get-FileHash test.dump` with the `.sha256` file, then delete `test.dump`.
- How long to keep dumps is the owner's decision; none has been made.

## Deploy

Push the image that was rehearsed, rather than building a new one:

```powershell
git worktree add ..\careeros-release-0ca1e90 0ca1e90
```

```powershell
fly auth docker
```

```powershell
docker tag careeros-rel:0ca1e90 registry.fly.io/careeros-demo:rel-0ca1e90
```

```powershell
docker push registry.fly.io/careeros-demo:rel-0ca1e90
```

Stop if the pushed digest differs from the one in the table. Then:

```powershell
fly secrets set --stage --app careeros-demo MIGRATION_APPROVED_REVISION=b9e4a6d2f0c5
```

```powershell
fly deploy --config ..\careeros-release-0ca1e90\fly.toml --app careeros-demo --ha=false --image registry.fly.io/careeros-demo:rel-0ca1e90
```

If the release step refuses, v19 keeps running and nothing has changed. If a migration fails, check the database revision before doing anything else.

## Smoke tests

1. `/health` and `/health/ready` return 200; `/health/ready` returns JSON.
2. `/api/v1/config` returns `"data_mode":"demo"`, and every page shows the demonstration banner.
3. The automated check, run inside the machine so the demo password never leaves it (one demo sign-in, no AI call, no email):

   ```powershell
   fly ssh console --app careeros-demo -C "python -m scripts.smoke_check https://fextechcareeros.com"
   ```

4. Database at `b9e4a6d2f0c5`, with the original row counts except new sign-in records.
5. By hand: register an address you own, receive and use the verification email, reset the password.
6. Uploading a synthetic CV makes a paid AI call, so it needs the owner's agreement.

## Rollback

Triggers: `/health/ready` failing for 5 minutes, sign-in failing, any cross-organisation access, or repeated 5xx errors.

```powershell
fly machine update d8d97e70f256d8 --app careeros-demo --image registry.fly.io/careeros-demo@sha256:2826337898fffd6cea29d77b09fb06aa626b7a80714a5bf9aa1b289ee2f07bd2 --yes
```

Then check that `fly image show --app careeros-demo` lists that digest, `/health` returns 200, and the smoke check passes. v19 has no `/health/ready` or `/api/v1/config`, so do not use those after a rollback.

- **Tested 2026-12-22:** this exact image, pulled from Fly by digest, passed the smoke check 21 of 21 on the migrated database. Its files match commit `65fb297`, apart from line endings.
- **Not tested:** the Fly command itself, which needs either production or a second Fly app.
- Do not use `fly deploy` with v19: its release step refuses the migrated database.
- Leave the migrated schema in place.

## Neon recovery

Only for damaged or lost data. A bad release needs the image rollback only.

| Neon plan | History window | Cost of history |
|---|---|---|
| Free | 6 hours, up to 1 GB of changes | None |
| Launch | 1 day by default, up to 7 | $0.20 per GB-month |
| Scale | 1 day by default, up to 30 | $0.20 per GB-month |

Source: neon.com/docs, read 2026-12-22. **The plan in use has not been confirmed.** The database reports a 1 GB size limit, which matches Free. The owner confirms it in the Neon console.

**Before release:** create a branch named `before-b9e4a6d2f0c5` from the current state of the production branch. It keeps the data after the history window passes. Free allows 10 branches per project.

**To recover, with the owner's approval:**

1. Stop the app: `fly machine stop d8d97e70f256d8 --app careeros-demo`. A visit can start it again, so keep this short and recheck.
2. Note the UTC time just before the damage.
3. Preferred: create a new branch at that time and check it with `scripts.verify_restore`. Production is not touched. Then point `DATABASE_URL` (pooled) and `ALEMBIC_DATABASE_URL` (direct) at it.
4. Faster: Postgres database > Backup & Restore > Restore from history, on the production branch itself. This overwrites every database on the branch and interrupts connections. Neon keeps the old state as `<branch>_old_<timestamp>`.
5. If the restored data is at `c4e7a1b9d2f5`, run v19, or approve the migrations again.
6. Outside the window: use the branch made before release, or `pg_restore` the dump into a new database.

Everything written after the chosen time is lost. CV files are not in Neon.

## Fly cost

Prices from docs.fly.io, read 2026-12-22, in USD before any tax. London machine price = $3.69 x 1.1346.

| Item | Running all month |
|---|---|
| Machine, shared-cpu-1x, 512 MB | $4.19 |
| Volume, 1 GB | $0.15 |
| Outbound data | $0.02 per GB |
| Shared IPv4, IPv6, one certificate, snapshots under 10 GB | $0 |
| **Total** | **About $4.35 plus data** |

- With a card, the Free plan covers $5 of usage a month. The machine stops when idle, so normal use should cost less than the table.
- Past $5, the organisation moves to the Developer plan and the whole month is billed, not only the excess. Developer has no spending cap; set a spend alert.
- Without a card there is a one-time $1 credit that expires after 7 days.
- OpenAI, Resend, Neon and the domain are billed separately.

## Known risks

| Risk | Effect | Handling |
|---|---|---|
| Fly account without a card | Machine stops every 5 minutes; service depends on expiring credit | Owner adds a card first |
| App uses the owner database role (S-1) | Wider damage if the app were compromised | Role script rehearsed; apply as a separate change after the release |
| `CLIENT_IP_HEADER` unset (S-2) | No limit per network address; account lock and a global registration limit still apply | Verify on Fly, then set separately |
| No alert webhook or outside monitor | Failures are only seen by looking | Owner supplies a webhook; watch by hand on release day |
| Neon restore window unknown | Recovery may rely on the verified dump | Owner checks the Neon console |
| Live AI quality not measured | Demonstrations may show weak answers | Rehearse the demonstration with synthetic CVs |
| Prompt-injection detection at 83% against a 90% target | Some hostile text is not flagged | Synthetic data only |
