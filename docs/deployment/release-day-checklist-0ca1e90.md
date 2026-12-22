# Release-day checklist: `0ca1e90`

**Status: FINAL, NOT APPROVED.** Nothing in sections 2 to 6 may run without the owner's explicit approval. Work in order and stop at the first item that fails. Background and recovery steps: [release package](release-package-0ca1e90.md).

Commands are for PowerShell, in the repository folder. "Owner" items cannot be done by anyone else.

| Fixed values | |
|---|---|
| Commit | `0ca1e902efcd3f668d5cda53a1d4642c0bd0117a` |
| Image to push | `sha256:af196e5c0662fa094cbf432596f8d82184cc61ffae9db86911be8389eee7eeb8` |
| Digest Fly then reports | `sha256:8d8cabcb2fa59cd0d0dff9980918e1a7bd890cfa26bc4bc19204b327bad0ffb8` |
| Database before / after | `c4e7a1b9d2f5` / `b9e4a6d2f0c5` (nine migrations) |
| Rollback image (v19) | `sha256:2826337898fffd6cea29d77b09fb06aa626b7a80714a5bf9aa1b289ee2f07bd2` |

## 1. Decisions and accounts

- [x] Neon: Free, 6-hour history window, one branch (`production`). Confirmed 2026-12-22
- [x] Resend: stays on Free for this release; 24 of 3,000 used, no payment method. Confirmed 2026-12-22
- [ ] Owner: Fly card decision. **No card, no release.** The welcome credit expires 26 December 2026
- [ ] Owner: Fly spend alert set ($4 suggested)
- [ ] Owner: OpenAI hard limit on ($5 suggested). Recommended, not a technical blocker
- [ ] Owner: written approval for commit `0ca1e90`, the nine migrations, and rollback to v19 if the release fails

## 2. Safety gates

- [ ] Fly logs show the app running longer than 5 minutes, with no new "Trial machine stopping"
- [ ] Production still v19 (rollback digest above), database `c4e7a1b9d2f5`, 28 tables
- [ ] **MANDATORY GATE.** Owner: Neon branch `before-b9e4a6d2f0c5` created from the current state of `production`
- [ ] **MANDATORY GATE.** Owner: encrypted backup ends with `BACKUP VERIFIED`. File: ____________

  ```powershell
  & "C:\Program Files\Git\bin\bash.exe" deploy/backup-production.sh ../careeros-backups
  ```

- [ ] Owner: `.gpg` and `.sha256` copied off this computer; passphrase saved in the password manager
- [ ] CV volume snapshot created

  ```powershell
  fly volumes snapshots create vol_rklzom1gdzgz1y2v --app careeros-demo
  ```

**No deployment or migration unless both mandatory gates are ticked, even with approval.** If more than an hour passes after the backup, take it again.

## 3. Prepare the image

- [ ] Release folder created; its commit is the one above

  ```powershell
  git worktree add ..\careeros-release-0ca1e90 0ca1e90
  ```

- [ ] Rehearsed image pushed; digest matches "Image to push"

  ```powershell
  fly auth docker
  ```

  ```powershell
  docker tag careeros-rel:0ca1e90 registry.fly.io/careeros-demo:rel-0ca1e90
  ```

  ```powershell
  docker push registry.fly.io/careeros-demo:rel-0ca1e90
  ```

## 4. Release

- [ ] Start time (UTC): ____________ (Neon can rewind to this point for 6 hours only)
- [ ] Migration approval staged; no other setting changed

  ```powershell
  fly secrets set --stage --app careeros-demo MIGRATION_APPROVED_REVISION=b9e4a6d2f0c5
  ```

- [ ] Deploy ends without an error

  ```powershell
  fly deploy --config ..\careeros-release-0ca1e90\fly.toml --app careeros-demo --ha=false --image registry.fly.io/careeros-demo:rel-0ca1e90
  ```

If it fails: v19 should still be running. Check the image and the database revision before anything else. If the database is still at `c4e7a1b9d2f5`, set the staged approval back to that value.

## 5. Verify

- [ ] `fly image show --app careeros-demo` reports the expected digest
- [ ] `/health` 200; `/health/ready` returns `{"status":"ready"}`
- [ ] `/api/v1/config` returns `"data_mode":"demo"`; the banner reads exactly "Demo: synthetic data only. Do not upload a real CV or personal information."
- [ ] Smoke check: 21 passed, 0 failed

  ```powershell
  fly ssh console --app careeros-demo -C "python -m scripts.smoke_check https://fextechcareeros.com"
  ```

- [ ] Database at `b9e4a6d2f0c5`; row counts match the backup, except sign-in records
- [ ] CV upload without the synthetic-data confirmation is refused (422)
- [ ] Owner: register an address they own, receive the email, verify, reset the password
- [ ] Logs watched for 30 minutes: no repeated errors

Uploading a CV with the confirmation, or drafting an application, makes a paid OpenAI request (under $0.01 each). Only with the owner's agreement.

## 6. Roll back if

`/health/ready` fails for 5 minutes, sign-in fails, one organisation can see another's data, or 5xx errors repeat.

- [ ] Return to v19 (about 19 seconds in rehearsal)

  ```powershell
  fly machine update d8d97e70f256d8 --app careeros-demo --image registry.fly.io/careeros-demo@sha256:2826337898fffd6cea29d77b09fb06aa626b7a80714a5bf9aa1b289ee2f07bd2 --yes
  ```

- [ ] Fly reports the v19 digest; `/health` 200; smoke check 21 of 21. v19 has no `/health/ready` or `/api/v1/config`
- [ ] Leave the migrated database as it is. Restoring data is a separate decision for the owner

## 7. Afterwards

- [ ] Finish time and downtime recorded: ____________
- [ ] Report delivered to the owner, with anything that did not pass
- [ ] The four older unencrypted backups are kept until the new encrypted backup is verified AND the owner explicitly approves deleting them
- [ ] Real candidate data remains blocked: a separate approval is needed
