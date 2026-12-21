# Account purge scheduling

Status: **prepared, not scheduled.** Nothing here has been applied in production. Scheduling and enabling are operator actions that need the product owner's approval.

## What exists

`backend/scripts/purge_deleted_accounts.py`:

| Mode | Command | Effect |
|---|---|---|
| Dry run (default) | `python -m scripts.purge_deleted_accounts` | Counts due deletion requests and how many are under a legal hold. Changes nothing. |
| Dry run, machine-readable | `python -m scripts.purge_deleted_accounts --json` | One JSON line: `event`, `mode`, `at`, `due`, `held`, `completed`, `skipped`. Request ids and counts only, never personal data. |
| Execute | `python -m scripts.purge_deleted_accounts --execute` | **Refused (exit code 2)** unless `ACCOUNT_PURGE_ENABLED=true`, which the configuration refuses outside `APP_ENV=test`. |

Safety properties, each covered by tests:
- Held accounts are never purged (`test_legal_hold.py`, `test_legal_hold_postgres.py`).
- Each due request is locked (`FOR UPDATE`) and re-checked, so two overlapping runs cannot purge the same request twice. A cancelled request is skipped (`test_account_deletion.py`).
- The user row is locked before the hold check, so a hold placed during a run either is seen or waits for that run to finish.
- Platform administrators and the only administrator of an organisation are skipped.

## Stage 1: scheduled dry run (safe, needs an operator)

The dry run changes nothing, so it can be scheduled before the policy is approved. It gives the owner evidence of how many requests are waiting.

Example, for the operator to review (Fly.io scheduled Machine; not run by this change):

```text
fly machine run <current release image> \
  --app <app> --schedule daily --restart no \
  --command "python -m scripts.purge_deleted_accounts --json"
```

The Machine needs the same `DATABASE_URL` secret as the app (read-only would be enough for a dry run, but the application role in use today has write access; see the readiness report). Check the image tag and secrets against `docs/deployment/enterprise-operations-checklist.md` before running.

Alert (to configure in the log tool): `event=account_purge` missing for more than 2 days; or `due` greater than 0 for more than 7 days while the purge is locked, as a reminder that users are waiting.

## Stage 2: enabling execution (blocked)

Blocked until:
1. the product owner approves `docs/privacy/retention-and-deletion-policy.md` (retention periods, grace period, legal-hold procedure);
2. a reviewed code change lifts the configuration lock for production;
3. a dry run against production reports the expected counts;
4. a fresh, restore-tested backup exists (the purge is irreversible).

Then switch the scheduled command to `--execute --json` and watch the first run.
