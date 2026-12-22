# Backup and disaster recovery runbook

**Status:** the procedure and verification script are COMPLETE LOCALLY. The Neon restore window, the Fly snapshot retention and a restore drill are PENDING EXTERNAL VERIFICATION. Recovery targets are PENDING OWNER APPROVAL.

## What is backed up

| Data | Backup | To confirm |
|---|---|---|
| Database | Neon point-in-time restore; a Neon branch and a `pg_dump` before each migration | Confirmed 2026-12-22: 6 hours, Free plan |
| CV files | Fly daily volume snapshots | Snapshot retention |
| Application | Fly release images; Git | — |
| Secrets | **Not backed up by CareerOS** | The owner keeps them in a password manager |

The database and CV files are backed up separately, so a restore can leave a CV row without its file, or a file without a row. Restore both to the closest times.

## Recovery targets

None are agreed, and none are promised here. Suggested starting point for the owner to change: lose at most 24 hours of CV files, minutes of database changes, and be back within 4 hours during working hours.

## Restoring the database

1. Decide the restore time, and stop writes if data is being damaged: `fly scale count 0 --app careeros-demo`.
2. In Neon, create a **new branch** from that time. Do not overwrite the original.
3. Verify it (below).
4. With the owner's approval, set `DATABASE_URL` and `ALEMBIC_DATABASE_URL` to the new branch, using the hidden-input commands in the release runbook.
5. Run `deploy/neon-app-role.sql` again if the restricted role is in use.
6. Start the app, check `/health/ready`, run the smoke check.
7. **Repeat erasures.** An account purged after the restore time is back. Compare `user.deletion_completed` audit events in the old database, and purge those accounts again. (The purge is currently locked, so there are none.)
8. Undelivered organisation notices in the restored copy may be sent again if they are less than 72 hours old.

## Verifying a restore

`backend/scripts/verify_restore.py` is read-only. Set each URL in your own terminal; it is never printed.

```powershell
python -m scripts.verify_restore manifest --url-env SOURCE_DB_URL --out before.json
```

```powershell
python -m scripts.verify_restore verify --url-env RESTORED_DB_URL --manifest before.json
```

It compares the migration revision, exact row counts, active triggers and extensions. It does not compare contents, indexes or grants. Exit codes: 0 match, 1 difference, 2 wrong usage. Add `--allow-newer-rows` when the restore is later than the manifest.

## Restoring CV files

```powershell
fly volumes snapshots list <volume-id>
```

Create a volume from the chosen snapshot in the same region, then attach it in place of the old one.

## Restore drill

Every quarter, and before real data is accepted: restore into a scratch Neon branch, verify it, sign in with a synthetic account, record the time taken, then delete the branch.

| Date | Restore point | Result | Time taken | Done by |
|---|---|---|---|---|
| Not yet done | | | | |

## Disaster scenarios

| Event | First action |
|---|---|
| Bad release | Return to the previous image; the command depends on whether migrations ran ([release runbook](../deployment/release-runbook.md), section 9) |
| Bad migration | Keep the previous image running; restore from the pre-migration branch only if data is wrong |
| Data deleted or damaged | Stop writes, then restore to just before it |
| Neon region unavailable | Wait, or `pg_restore` the latest dump into another region |
| Lost volume | New volume from the latest snapshot |
| Leaked secret | Rotate it (monitoring runbook, "Suspected breach") |
