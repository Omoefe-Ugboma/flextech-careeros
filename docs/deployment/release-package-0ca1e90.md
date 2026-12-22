# Release package: controlled demonstration release (`0ca1e90`)

Prepared 2026-12-22. Follow the [release-day checklist](release-day-checklist-0ca1e90.md) on the day. **Status: RELEASED as v20 on 2026-12-22; see the [acceptance record](release-acceptance-v20.md). The text below is the plan as approved.** Synthetic data only; `DATA_MODE` stays `demo`.

| Item | Value |
|---|---|
| Commit to deploy | `0ca1e902efcd3f668d5cda53a1d4642c0bd0117a` on `rebuild-v2` (CI run 51004020101: seven of seven jobs passed) |
| In production before this release | v19, image `careeros-demo:rel-65fb297` (`sha256:2826337898fffd6cea29d77b09fb06aa626b7a80714a5bf9aa1b289ee2f07bd2`), database `c4e7a1b9d2f5` |
| New image | The rehearsed image, pushed as `rel-0ca1e90`; pushed digest `sha256:af196e5c0662fa094cbf432596f8d82184cc61ffae9db86911be8389eee7eeb8`. Fly then reports the image inside it, `sha256:8d8cabcb2fa59cd0d0dff9980918e1a7bd890cfa26bc4bc19204b327bad0ffb8` |
| Migrations | Nine, additive, `c4e7a1b9d2f5` to `b9e4a6d2f0c5` |
| Verified backup | `careeros-backups/prod-20261222T145125Z.dump`, restored and matched: 28 tables, 306 rows, 6 triggers. A new one is taken just before release |
| Configuration change | One: `MIGRATION_APPROVED_REVISION`. `fly.toml`, Dockerfile and requirements are the same as v19 |
| Expected downtime | About 10 to 60 seconds (estimate). Replacing the image on a Fly rehearsal machine left a gap of about 10 seconds; the whole deploy took 28 seconds |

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

The owner runs this in their own PowerShell terminal, in the repository folder, and types a passphrase of 16 or more characters:

```powershell
& "C:\Program Files\Git\bin\bash.exe" deploy/backup-production.sh ../careeros-backups
```

- The dump is encrypted (AES-256) as it is read. Only the encrypted `.dump.gpg`, its checksum and a table-count file are written.
- The script then decrypts that file into an in-memory database and compares it with production. Only `BACKUP VERIFIED` counts.
- A sign-in during the dump can cause a count difference: run it again.
- **Tested 2026-12-22 on a synthetic database:** no readable data in any file; a wrong password, mismatched or short passphrase all fail. The earlier, unencrypted version read production the same way. This version has not yet run against production.
- **Limit:** decrypted data is briefly in memory. Swap is off for the container, but Windows can still page memory to disk.

The CV volume is separate. Fly takes a daily snapshot, kept for 5 days. For one at release time:

```powershell
fly volumes snapshots create vol_rklzom1gdzgz1y2v --app careeros-demo
```

**Secure storage.** Keep the passphrase in a password manager: without it the backup is lost. Copy the `.gpg` and `.sha256` files away from this computer. Never put them in Git, chat or email. How long to keep them is the owner's decision.

To restore into a new, empty database, from Git Bash (gpg asks for the passphrase):

```bash
gpg --decrypt <file>.dump.gpg | docker run -i --rm -e DATABASE pgvector/pgvector:pg18 sh -c 'pg_restore --no-owner --exit-on-error -d "$DATABASE"'
```

**Older dumps.** Four dumps from 20 and 22 December in `careeros-backups` are not encrypted. Encrypting and deleting them needs the owner.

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

Stop if the pushed digest differs from the first digest in the table. Then:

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

- **Rehearsed on Fly 2026-12-22**, in a separate app since deleted: the command ran twice, exit 0, in about 19 seconds with a gap of about 10 seconds. v19 passed the smoke check 21 of 21 on the migrated database. The configuration was identical apart from the image, and the stored CV file was unchanged.
- Do not use `fly deploy` with v19: its release step refuses the migrated database.
- Leave the migrated schema in place.

## Neon recovery

Only for damaged or lost data. A bad release needs the image rollback only.

| Neon plan | History window | Cost of history |
|---|---|---|
| Free | 6 hours, up to 1 GB of changes | None |
| Launch | 1 day by default, up to 7 | $0.20 per GB-month |
| Scale | 1 day by default, up to 30 | $0.20 per GB-month |

Source: neon.com/docs, read 2026-12-22. 

**Confirmed in the Neon console, 2026-12-22:** Free plan; history window **6 hours** (Settings > Postgres > History window), the most Free allows; one branch, `production`, the default; 35.95 MB stored of 1 GB; 9.97 of 100 compute hours used since 19 December. At that pace the allowance would last about 30 days: watch it.

**Before release:** create a branch named `before-b9e4a6d2f0c5` from the current state of the production branch. It keeps the data after the history window passes. Free allows 10 branches per project.

**To recover, with the owner's approval:**

1. Stop the app: `fly machine stop d8d97e70f256d8 --app careeros-demo`. A visit can start it again, so keep this short and recheck.
2. Note the UTC time just before the damage.
3. Preferred: create a new branch at that time and check it with `scripts.verify_restore`. Production is not touched. Then point `DATABASE_URL` (pooled) and `ALEMBIC_DATABASE_URL` (direct) at it.
4. Faster: Postgres database > Backup & Restore > Restore from history, on the production branch itself. This overwrites every database on the branch and interrupts connections. Neon keeps the old state as `<branch>_old_<timestamp>`.
5. If the restored data is at `c4e7a1b9d2f5`, run v19, or approve the migrations again.
6. Outside the window: use the branch made before release, or `pg_restore` the dump into a new database.

Everything written after the chosen time is lost. CV files are not in Neon.

## Fly account: confirmed by the owner, 2026-12-22

Free plan, no card. Welcome credit $1.00, $0.17 used, $0.83 left, **expires 26 December 2026**.

| Question | Answer | Basis |
|---|---|---|
| Is it stopped now? | After every 5 minutes of running; a visit restarts it | Fly's documentation and the live logs |
| What stops on expiry? | No new resources can be created until a card is added | Fly's Free plan page |
| Will the existing machine keep starting? | **Not stated.** Plan for it staying off | A replaced Fly page said machines stay stopped and machines and volumes may be deleted |
| Will it cost anything? | No charge is described without a card | Fly's Free plan page |
| Is a paid plan needed? | No. A card keeps the account on Free, with $5 of usage a month | Fly's Free plan page |

Effect on the release: the migration step runs in a new temporary machine, so **expect a release after the credit expires to fail unless a card is added**. A release without a card before then would leave a live site that may go offline on 26 December, with rollback uncertain. Recommendation: do not release until a card is added.

## Fly cost

Prices from docs.fly.io, read 2026-12-22, in USD before any tax. London machine price = $3.69 x 1.1346.

| Item | Running all month |
|---|---|
| Machine, shared-cpu-1x, 512 MB | $4.19 |
| Volume, 1 GB | $0.15 |
| Outbound data, visitors in Europe or North America | $0.02 per GB |
| Outbound data, visitors in Africa or India | Up to $0.17 per GB ($0.12 to the visitor plus $0.05 between regions) |
| Shared IPv4, IPv6, one certificate, snapshots under 10 GB | $0 |
| **Total** | **About $4.35 plus data** |

- With a card, the Free plan covers $5 of usage a month. The machine stops when idle, so normal use should cost less than the table.
- Past $5, the organisation moves to the Developer plan and the whole month is billed, not only the excess. **There is no spending cap on Free or Developer.** A spend alert only emails, at 90% and 100% of a chosen amount, and can arrive late.
- Organisations created since 9 December 2026 can also be charged during the month when unpaid usage reaches a threshold. It is the same money, charged earlier.
- Prepaid credit without a card (Fly's Agent Plan) stops machines before the credit runs out, so it limits spending, but gives no monthly $5.
- One machine and no automatic scaling, so outbound data is the only Fly cost that can grow without a configuration change.
- Without a card there is a one-time $1 credit that expires after 7 days.
- OpenAI, Resend, Neon and the domain are billed separately.

## Known risks

| Risk | Effect | Handling |
|---|---|---|
| Fly account without a card (**release blocker**) | Machine stops every 5 minutes; the site may go offline when the credit expires on 26 December 2026 | Owner decides whether to add a card; no release before that |
| App uses the owner database role (S-1) | Wider damage if the app were compromised | Role script rehearsed; apply as a separate change after the release |
| `CLIENT_IP_HEADER` unset (S-2) | No limit per network address; account lock and a global registration limit still apply | Verify on Fly, then set separately |
| No alert webhook or outside monitor | Failures are only seen by looking | Owner supplies a webhook; watch by hand on release day |
| Neon restore window is 6 hours | Damage found later cannot be undone from history | Pre-release branch and encrypted backup, both mandatory |
| Live AI quality not measured | Demonstrations may show weak answers | Rehearse the demonstration with synthetic CVs |
| Prompt-injection detection at 83% against a 90% target | Some hostile text is not flagged | Synthetic data only |
