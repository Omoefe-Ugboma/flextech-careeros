# Release-day checklist: `0ca1e90`

**Status: NOT APPROVED. Do not start section 2 without the owner's explicit approval.** Commands are in the [release package](release-package-0ca1e90.md). Stop at the first item that fails.

## 1. Owner, before approval

- [ ] Fly: payment card added, spend alert set. The welcome credit expires 26 December 2026
- [x] Neon: Free plan, 6-hour history window, one branch (`production`). Confirmed 2026-12-22
- [ ] Approval given in writing for commit `0ca1e90`, the nine migrations and rollback to v19

## 2. Before the release

- [ ] Fly logs show no new "Trial machine stopping" message
- [ ] Production still v19, digest `sha256:28263378...`, database `c4e7a1b9d2f5`, 28 tables
- [ ] **MANDATORY GATE.** Owner: Neon branch `before-b9e4a6d2f0c5` created from production
- [ ] **MANDATORY GATE.** Owner: encrypted backup run, ends with `BACKUP VERIFIED`; file: ____________
- [ ] Owner: `.gpg` and `.sha256` copied off this computer; passphrase in the password manager
- [ ] CV volume snapshot created
- [ ] `git rev-parse` of the release worktree is `0ca1e902efcd3f668d5cda53a1d4642c0bd0117a`
- [ ] Image pushed; digest is `sha256:af196e5c...`

**No deployment or migration unless both mandatory gates are ticked, even with approval.**

## 3. Release

- [ ] Start time (UTC): ____________ (data can be rewound to this point for 6 hours only)
- [ ] `MIGRATION_APPROVED_REVISION=b9e4a6d2f0c5` staged; no other secret or setting changed
- [ ] `fly deploy` with the pushed image ends with exit code 0

## 4. Verify

- [ ] Fly reports digest `sha256:8d8cabcb...`
- [ ] `/health` 200; `/health/ready` returns `{"status":"ready"}`
- [ ] `/api/v1/config` returns `"data_mode":"demo"`; the banner shows the exact warning
- [ ] Smoke check: 21 passed, 0 failed
- [ ] Database at `b9e4a6d2f0c5`; original row counts unchanged except sign-in records
- [ ] CV upload without the synthetic-data confirmation is refused (422)
- [ ] Owner: register an address they own, receive the email, verify, reset the password
- [ ] Logs watched for 30 minutes: no repeated errors

## 5. Roll back if

`/health/ready` fails for 5 minutes, sign-in fails, one organisation can see another's data, or 5xx errors repeat.

- [ ] Run the pinned `fly machine update` command from the package
- [ ] Fly reports `sha256:28263378...`; `/health` 200; smoke check 21 of 21
- [ ] Leave the migrated database as it is

## 6. Afterwards

- [ ] Finish time and downtime recorded: ____________
- [ ] The four older unencrypted backups are kept until the new encrypted backup is verified AND the owner explicitly approves deleting them
- [ ] Real candidate data remains blocked: a separate approval is needed
