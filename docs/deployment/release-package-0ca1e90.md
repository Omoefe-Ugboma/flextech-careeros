# Release package: controlled demonstration release (`0ca1e90`)

Prepared 2026-12-22. **Status: PENDING OWNER APPROVAL. Nothing here has been run in production.** Synthetic data only; `DATA_MODE` stays `demo`.

| Item | Value |
|---|---|
| Commit to deploy | `0ca1e902efcd3f668d5cda53a1d4642c0bd0117a` on `rebuild-v2` (CI run 51004020101: seven of seven jobs passed) |
| Now in production | v19, image `careeros-demo:rel-65fb297`, database `c4e7a1b9d2f5` |
| New image label | `rel-0ca1e90` |
| Migrations | Nine, additive, `c4e7a1b9d2f5` to `b9e4a6d2f0c5` |
| Verified backup | `careeros-backups/prod-20261222T140539Z.dump`, SHA-256 `4bf23ae57392dce03502b24cc08c4525299a3b6f5978739fb3ff5e745bfa2062`; restored and matched: 28 tables, 306 rows, 6 triggers |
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

1. Add a payment card in Fly. Without one, Fly stops the machine every 5 minutes.
2. Take and verify a new backup, and create a Neon branch in the console.
3. Confirm the live version is still v19 and the database is still at `c4e7a1b9d2f5`.

## Deploy

From a clean export of the commit, not the working folder:

```powershell
git worktree add ..\careeros-release-0ca1e90 0ca1e90
```

```powershell
fly secrets set --stage --app careeros-demo MIGRATION_APPROVED_REVISION=b9e4a6d2f0c5
```

```powershell
fly deploy ..\careeros-release-0ca1e90 --config ..\careeros-release-0ca1e90\fly.toml --app careeros-demo --ha=false --image-label rel-0ca1e90
```

If the release step refuses or fails, v19 keeps running.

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
fly machine update d8d97e70f256d8 --app careeros-demo --image registry.fly.io/careeros-demo:rel-65fb297
```

Leave the migrated schema in place. Restoring the database loses everything written since the backup, so it is a last resort and needs separate approval. The machine command itself has not been rehearsed on Fly.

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
