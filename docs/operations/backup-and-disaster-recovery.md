# Backup and disaster recovery runbook

**Status, 2026-12-24:** a complete recovery of the database and CV files together was [rehearsed in isolation](../phase-5/06-recovery-rehearsal.md) with synthetic data, and passed. **It has not been rehearsed on Neon or on a Fly volume.** Recovery targets are agreed for the synthetic demonstration only.

## What is backed up

| Data | Backup | To confirm |
|---|---|---|
| Database | Neon point-in-time restore: 6 hours on Free. An encrypted dump before each release, **made by hand** | No scheduled dump: damage noticed after 6 hours goes back to the last manual dump |
| CV files | Fly daily volume snapshots, kept 5 days | **There is no copy outside Fly**, and up to a day of uploads can be lost |
| Application | Fly release images; Git | — |
| Secrets | **Not backed up by CareerOS** | The owner keeps them in a password manager |

The database and CV files are backed up separately, so a restore can leave a CV row without its file, or a file without a row. Restore both to the closest times, then let the check below list what does not fit.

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

## Recovery point and time

**Agreed by the owner on 2026-12-24, for the synthetic demonstration only:** lose at most 24 hours of CV files, and be back within 4 working hours. The second has not been proven on Neon and Fly.

| | Database | CV files |
|---|---|---|
| Most that can be lost, using Neon's 6-hour window or Fly's snapshots | Seconds | Up to 24 hours of uploads |
| If the damage is noticed after 6 hours | Everything since the last **manual** dump | Up to 24 hours; after 5 days, everything |
| If Neon or Fly is lost altogether | Everything since the last manual dump | **Everything** |

The rehearsed technical steps took under 30 seconds for 200 people and 100 MB of CVs on one computer. A real recovery adds noticing the problem, deciding, creating a Neon branch and a Fly volume, network transfer and approvals: **that time has not been measured.**

## Who does what

| Person | Responsibility |
|---|---|
| Owner | Decides to recover and to which time; approves every production step; holds the backup passphrase and the provider accounts; decides what to tell users |
| Operator | Runs the steps below in order, records each time and result, and stops at the first check that fails |

One person does both today, so nobody else can recover the service.

## Before you start

- The passphrase, and access to Neon and Fly.
- Docker, Git Bash (with `gpg`), and this repository with `backend/.venv`.
- A **new, empty** place to restore into. Never restore over the existing database or volume: they are the evidence, and the way back.
- The application image that matches the backup's migration revision, or a newer one.

## Complete recovery, step by step

The commands use the names of the parts, not real addresses. Steps 4 to 9 are the ones rehearsed.

1. **Stop writes** if data is being damaged: `fly scale count 0 --app careeros-demo`. Record the time.
2. **Choose the restore point:** just before the damage, inside Neon's window if possible.
3. **Create the new places**, with the owner's approval: a new Neon branch from that time (then skip step 5), or a new empty Neon database; and a new Fly volume from the closest snapshot:

   ```powershell
   fly volumes snapshots list <volume-id>
   ```

   ```powershell
   fly volumes create careeros_storage --snapshot-id <snapshot-id> --region lhr --size 1 --app careeros-demo
   ```

4. **Check the backup before using it.** In Git Bash, in its folder. Expected: `OK`. Anything else: use another backup.

   ```bash
   sha256sum -c prod-20261223T123302Z.dump.gpg.sha256
   ```

5. **Restore the database.** Set `TARGET` to the new database's owner connection in your own terminal, without showing it. `--single-transaction` means that a damaged backup leaves nothing behind instead of half a database.

   ```bash
   export MSYS_NO_PATHCONV=1; set -o pipefail
   IFS= read -rsp "New database (owner connection): " TARGET; echo; export TARGET
   IFS= read -rsp "Backup passphrase: " P; echo
   gpg --batch --quiet --no-symkey-cache --pinentry-mode loopback --passphrase-fd 3 --decrypt prod-20261223T123302Z.dump.gpg 3< <(printf '%s' "$P") | docker run -i --rm -e TARGET pgvector/pgvector:pg18 sh -c 'pg_restore -d "$TARGET" --no-owner --no-comments --exit-on-error --single-transaction' && echo RESTORED || echo "FAILED: do not use this database"
   unset P TARGET
   ```

   Expected: `RESTORED`. The connection must start with `postgresql://`, without `+psycopg`, and be the direct one, not the pooled one. **The image's PostgreSQL version must be the server's** (18 today): newer tools fail on an older server with `unrecognized configuration parameter`. The role must be allowed to create the `vector` extension: Neon's owner role is; on another server an administrator must allow it.

6. **Verify the database and files together** where both can be reached: on the machine that has the new volume.

   ```bash
   python -m scripts.verify_restore verify --url-env RESTORED_DB_URL --storage storage/cvs --manifest manifest.json
   ```

   **Only `RECOVERY VERIFIED: database and CV files` is a complete recovery.** `restore verified` with `DATABASE ONLY` is half of one. For a restore point later than the manifest, add `--allow-newer-rows`: contents are then not compared.

7. **Restrict the application's role** if it is in use: `python -m scripts.database_role apply`, then `check`. Backups never contain privileges, so this is always needed. On a new server the role does not exist: use `create` through `deploy/create-app-role.sh`.
8. **Sign everyone out.** Sessions that ended after the backup are alive again. As the owner role, on the restored database only:

   ```sql
   UPDATE refresh_token_families SET revoked_at = now(), revoked_reason = 'user_revoked' WHERE revoked_at IS NULL
   ```

   **Changing `JWT_SECRET_KEY` does not do this:** the rehearsal proved that an old session still works after it.

9. **Start and check.** With the owner's approval, set `DATABASE_URL` and `ALEMBIC_DATABASE_URL` with the release runbook's hidden-input commands, and start one machine on the new volume. Check `/health/ready`, run the smoke check, sign in as a synthetic candidate and download a CV. One `unclean_restart` alert is expected (from the Phase 5 release): the snapshot was taken while the application ran.
10. **Repeat what the restore undid** (next section), record the times, and keep the old database and volume until the owner approves their removal.

### What a restore undoes

Everything done after the restore point is undone, including things people relied on:

| Undone | Do |
|---|---|
| Consent a candidate **withdrew** is granted again | Compare the consent history with the old database, if it can still be read, and withdraw it again. Otherwise tell the organisations and candidates concerned |
| Deleted CVs and purged accounts are back | Compare `user.deletion_completed` audit events, and delete again. (Purging is locked today, so there are none) |
| A changed password is the old one again; a suspended account is active | Suspend it again. Ask those people to reset their password |
| Used reset or verification links work again until they expire | None: they are short-lived |
| Today's count of AI spending and rate limits goes back | At most one more day's AI limit can be spent |
| Undelivered organisation notices younger than 72 hours may be sent twice | None |

### When the check finds a problem

| Message | Meaning | Do |
|---|---|---|
| `file missing` | The CV row is newer than the file backup | Try the next snapshot. Otherwise ask the person to upload again: the application says the file is no longer available |
| `file(s) belong to no CV row` | The file is newer than the database backup, or its CV was deleted | Keep until reviewed. **It may be a CV someone deleted**, and nobody can see it in the application |
| `file contents differ`, `file has … bytes` | Damaged file | Another snapshot |
| `contents differ`, `row count differs` | Damaged or different data | Another backup. While making a backup: something changed during it, so make it again |
| `index`, `constraint`, `trigger` or `function` `missing` or `differs` | The structure is incomplete | Do not use it: restore again into a new database |
| `sequence behind` | New rows would collide with existing ones | The same |
| `older manifest` | The manifest is from before 24 December 2026 and holds counts only | Accept, knowing contents were not compared |

## Recording a manifest

A manifest is the only proof of what a complete recovery must contain. It holds no personal data. `deploy/backup-production.sh` makes one for the **database only**. Including the CV files needs a place that has both, so on the machine, from the Phase 5 release onwards:

```bash
python -m scripts.verify_restore manifest --url-env DATABASE_URL --storage storage/cvs --out -
```

Make it at the same time as the volume snapshot. Exit codes for both commands: 0 good, 1 problems found, 2 wrong usage or no connection.

## Rehearsing it again

This makes its own containers, volumes and synthetic data, removes only those, and takes about 3 minutes. It never touches production or an existing backup:

```powershell
python -m scripts.recovery_rehearsal --image IMAGE
```

Expected: `REHEARSAL PASSED`. For v21, add `--tools-image` with a newer image.

## Restore drill

Every quarter, and before real data is accepted: restore into a scratch Neon branch, verify it, sign in with a synthetic account, record the time taken, then delete the branch.

| Date | Restore point | Result | Time taken | Done by |
|---|---|---|---|---|
| 2026-12-24 | Synthetic data, isolated containers | Passed, 3 of 3 ([record](../phase-5/06-recovery-rehearsal.md)) | 25 to 28 seconds, technical steps only | Claude, for the owner |
| Neon and Fly: not yet done | | | | |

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
