# Backup and disaster recovery runbook

**Status, 2026-12-23:** encrypted production backups are made and verified by restoring them locally. **A restore into Neon and a CV volume restore have never been rehearsed.** Recovery targets are PENDING OWNER APPROVAL.

## What is backed up

| Data | Backup | To confirm |
|---|---|---|
| Database | Neon point-in-time restore: 6 hours on Free. An encrypted dump before each release, **made by hand** | No scheduled dump: damage noticed after 6 hours goes back to the last manual dump |
| CV files | Fly daily volume snapshots, kept 5 days | — |
| Application | Fly release images; Git | — |
| Secrets | **Not backed up by CareerOS** | The owner keeps them in a password manager |

The database and CV files are backed up separately, so a restore can leave a CV row without its file, or a file without a row. Restore both to the closest times.

## Current backups

In `C:\Users\HP\Desktop\Interview\REA\careeros-backups`. Checked 2026-12-23: every file that has a checksum matches it.

| Backup | Size | Encrypted | Checksum | Contents |
|---|---|---|---|---|
| **`prod-20261223T123302Z.dump.gpg`** (latest) | 227,981 bytes | AES256 | OK | v21 data, `b9e4a6d2f0c5`, 34 tables; restored and matched |
| `prod-20261222T183330Z.dump.gpg` | 223,165 bytes | AES256 | OK | Before v20, `c4e7a1b9d2f5`; restored and matched |
| `prod-20261222T145125Z.dump` | 334,859 bytes | **No** | OK | Before v20 |
| `prod-20261222T140539Z.dump` | 334,859 bytes | **No** | OK | Before v20 |
| `prod-20261220T204827Z.dump` | 114,014 bytes | **No** | None made | Before v19 |
| `prod-20261220T203550Z.dump` | 113,928 bytes | **No** | None made | Before v19 |

The latest has two companions: `.dump.gpg.sha256` (97 bytes) and `.manifest.json` (1,757 bytes, row counts only). Its SHA-256 is `95ee1a30b520b15cc19f3be7c54a5e4f98533c1f121849b4f5497652eed4619e`.

Nothing is deleted without the owner's explicit approval. **Every copy is on one computer**, so losing it loses them all.

`careeros-volume-backups` holds copies of two local development databases, not production.

## Copying a backup off the computer

Copy only the `.gpg` file and its two companions. Never copy the unencrypted `.dump` files: they hold account details.

1. Choose a USB drive that is stored elsewhere, or a private cloud folder protected by two-step sign-in. Two different places is better.
2. Set the destination in the first line and run this in PowerShell:

   ```powershell
   $to = "E:\careeros-backups"
   $from = "C:\Users\HP\Desktop\Interview\REA\careeros-backups"
   $name = "prod-20261223T123302Z"
   New-Item -ItemType Directory -Force $to | Out-Null
   Copy-Item "$from\$name.dump.gpg", "$from\$name.dump.gpg.sha256", "$from\$name.manifest.json" -Destination $to
   if ((Get-FileHash "$to\$name.dump.gpg" -Algorithm SHA256).Hash -eq (Get-Content "$to\$name.dump.gpg.sha256").Split(' ')[0]) { "COPY VERIFIED" } else { "COPY FAILED: do not rely on it" }
   ```

3. Rely on the copy only after `COPY VERIFIED`. For a cloud folder, also wait for the upload to finish, then download it once and check it again.
4. Keep the passphrase in a password manager, **never beside the backup**. Without it the backup cannot be opened by anyone.

## Making a new backup

In your own terminal, with Docker running. Type the passphrase only at the script's prompt. If a line starts with `PS`, the script has stopped.

```powershell
& "C:\Program Files\Git\bin\bash.exe" deploy/backup-production.sh ../careeros-backups
```

Only `BACKUP VERIFIED` means it can be used. Suggested: weekly, and before every release.

## Recovery targets

None are agreed, and none are promised here. Suggested starting point for the owner to change: lose at most 24 hours of CV files, minutes of database changes, and be back within 4 hours during working hours.

## Restoring the database

1. Decide the restore time, and stop writes if data is being damaged: `fly scale count 0 --app careeros-demo`.
2. In Neon, create a **new branch** from that time. Do not overwrite the original.
3. Verify it (below).
4. With the owner's approval, set `DATABASE_URL` and `ALEMBIC_DATABASE_URL` to the new branch, using the hidden-input commands in the release runbook.
5. If the restricted role is in use, run `python -m scripts.database_role apply` against the new database, then `check`.
6. Start the app, check `/health/ready`, run the smoke check.
7. **Repeat erasures.** An account purged after the restore time is back. Compare `user.deletion_completed` audit events in the old database, and purge those accounts again. (The purge is currently locked, so there are none.)
8. Undelivered organisation notices in the restored copy may be sent again if they are less than 72 hours old.

### From an encrypted dump

Use this when the damage is older than the 6-hour window. First open the backup in a temporary local database, which touches nothing else. In Git Bash, from the backup folder:

```bash
export MSYS_NO_PATHCONV=1
docker run -d --name restore-check -e POSTGRES_PASSWORD=local-only --network none --tmpfs /var/lib/postgresql:rw,size=1g pgvector/pgvector:pg18
sleep 15; docker exec restore-check createdb -U postgres restored
IFS= read -rsp "Backup passphrase: " P; echo
gpg --batch --quiet --no-symkey-cache --pinentry-mode loopback --passphrase-fd 3 --decrypt prod-20261223T123302Z.dump.gpg 3< <(printf '%s' "$P") | docker exec -i restore-check pg_restore -U postgres -d restored --no-owner --exit-on-error; unset P
docker exec restore-check psql -U postgres -d restored -c "select version_num from alembic_version"
docker rm -f restore-check
```

The decrypt and restore commands were tested on a throwaway backup on 2026-12-23. Do not run this through a PowerShell pipe: it damages binary data.

To recover production, restore the same way into a **new, empty** Neon database, never over the existing one, then continue from step 3 above. This has not been rehearsed on Neon.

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

Create a new volume from the chosen snapshot, in the same region, and leave the old one in place:

```powershell
fly volumes create careeros_storage --snapshot-id <snapshot-id> --region lhr --size 1 --app careeros-demo
```

The machine must then be replaced by one that uses the new volume. Not rehearsed: practise it on a separate app first. The snapshot taken for v21, `vs_wn597BpYwkq5s6j0X5Lpp`, expires about 2026-12-28.

## Restore drill

Every quarter, and before real data is accepted: restore into a scratch Neon branch, verify it, sign in with a synthetic account, record the time taken, then delete the branch.

| Date | Restore point | Result | Time taken | Done by |
|---|---|---|---|---|
| Not yet done | | | | |

## Emergency rollback of the application

**Rolling back to v20 brings back the PDF vulnerabilities:** `pypdf` 7.0.0 and no memory limit on CV readers. A crafted CV could then exhaust the machine's memory and stop the site. Use it only when v21 itself is unusable, and return to a fixed version as soon as possible.

1. Look first: `fly status`, `fly logs` and `/health/ready`. A Neon or OpenAI outage is not fixed by a rollback.
2. Roll back. This does not run the release step, and the database needs no change:

   ```powershell
   fly machine update d8d97e70f256d8 --app careeros-demo --image registry.fly.io/careeros-demo@sha256:af196e5c0662fa094cbf432596f8d82184cc61ffae9db86911be8389eee7eeb8 --yes
   ```

3. Check `/health/ready`, then run the smoke check:

   ```powershell
   fly ssh console --app careeros-demo -C "python -m scripts.smoke_check https://fextechcareeros.com"
   ```

4. While on v20, watch for restarts, and treat a sudden restart after an upload as a possible attack.
5. To return to v21, use the same command with `sha256:54095397aac6cfd15b34c705ebaedd8b6d7635a152797cb2ba035bcbdef8a9ae`.

The command was rehearsed on a separate Fly app on 2026-12-22, with v19. The v20 image passed the smoke check on today's database locally. Both images were confirmed in Fly's registry on 2026-12-23. **Do not go back to v19:** it has the same vulnerability and lacks `/health/ready`.

## Disaster scenarios

| Event | First action |
|---|---|
| Bad release | Return to the previous image; see "Emergency rollback" above |
| Bad migration | Keep the previous image running; restore from the pre-migration branch only if data is wrong |
| Data deleted or damaged | Stop writes, then restore to just before it |
| Neon region unavailable | Wait, or `pg_restore` the latest dump into another region |
| Lost volume | New volume from the latest snapshot |
| Leaked secret | Rotate it (monitoring runbook, "Suspected breach") |
