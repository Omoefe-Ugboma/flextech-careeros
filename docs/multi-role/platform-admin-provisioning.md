# Runbook: granting and removing platform administrators

Platform administrators can approve and suspend organisations, suspend users and read the audit log. The role can only be given or taken away with the two scripts below. No API endpoint does it (a test enforces this) and no registration path creates it.

**Production:** no platform administrator is created in production without the product owner's explicit written approval (decision 7). Record that approval somewhere you can find again, and quote it in `--reason`.

## Rules the scripts enforce

- The account must already exist, be active and have a verified email. Create it through normal candidate registration and verify it first.
- Granting is refused if the account already has the role.
- Removing is refused for the last remaining platform administrator, even when two removals run at the same moment (row locks).
- Both scripts require `--reason` (why) and `--operator` (who). Each also needs the email typed a second time, or `--yes` for scripted runbooks.
- The role change and its audit event (`platform_admin.granted` / `platform_admin.revoked`) are written in one transaction. Both happen or neither does.

## Grant

From the `backend` folder, with the target environment's database settings:

```powershell
.venv\Scripts\python.exe -m scripts.grant_platform_admin person@example.com --reason "Approved by <owner> on <date>: <purpose>" --operator "<your name>"
```

The script asks you to type the email again, then prints the outcome.

## Remove

```powershell
.venv\Scripts\python.exe -m scripts.revoke_platform_admin person@example.com --reason "<why>" --operator "<your name>"
```

Removing the role doesn't suspend the account: it stays a normal user. To also block the person, remove the role first, then suspend the account from the platform console. The API refuses to suspend a platform admin.

## Running against production (only after approval)

The scripts use the environment's `DATABASE_URL`. On Fly that is already set inside the machine, so nothing secret passes through your terminal. Open a shell on the machine:

```powershell
fly ssh console --app careeros-demo
```

Then, inside that shell (the image keeps the backend in `/app/backend`):

```sh
cd /app/backend && python -m scripts.grant_platform_admin person@example.com --reason "<reason>" --operator "<name>"
```

The typed confirmation works in this interactive shell, so `--yes` isn't needed. Type `exit` to leave.

The machine's database role needs write access to `user_roles` and `audit_events`. See the database-role item in [readiness-report.md](readiness-report.md).

Afterwards, sign in as that person and confirm `/admin` opens. The grant appears in **Audit log** as "Platform admin granted".

## Limits

- **The operator name is self-declared.** Anyone with database access can type any name.
- **Direct SQL bypasses the audit.** A role inserted straight into `user_roles` with SQL leaves no audit event. Database access is the real control; a trigger that records or blocks direct changes would need a new migration (not built).
- **Reasons are stored permanently** in the append-only audit trail. Don't put personal data in them.
