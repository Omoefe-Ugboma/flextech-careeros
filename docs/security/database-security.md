# Database security and role provisioning guide

**Status, 2026-12-23: ready and tested locally; PENDING OWNER APPROVAL for production.** No production role, password or privilege has been created or changed. Design and evidence: [Phase 5 plan](../phase-5/01-database-security-plan.md).

**Never create the role in the Neon console, CLI or API.** Neon adds those roles to `neon_superuser`, which can write to every table, including the audit tables, and that membership cannot be revoked with SQL ([Neon documentation](https://neon.com/docs/manage/roles), read 2026-12-23). Earlier versions of this guide were wrong on this point. The role script now refuses such a role.

Design detail, lock behaviour and what the tests prove: [deployment-database-roles.md](../deployment-database-roles.md).

## Roles

| Role | Used for | Can | Cannot |
|---|---|---|---|
| Owner (`neondb_owner`) | Migrations and the role script (`ALEMBIC_DATABASE_URL`, direct host) | Everything in the schema | Must not be used by the running app |
| Application (`careeros_app`) | The app and its workers (`DATABASE_URL`, pooled host) | Read and write ordinary tables; add audit rows | Change or delete audit rows, truncate, create or alter objects, change `alembic_version`, skip triggers |

## Provisioning steps

Each step changes production and needs the owner's approval at that time.

1. Apply the approved migrations first ([release runbook](../deployment/release-runbook.md), section 3).
2. Take and verify a backup.
3. Create the role. This generates its password, restricts it, checks it, and stages the new `DATABASE_URL`. It shows no password and restarts nothing:

   ```powershell
   & "C:\Program Files\Git\bin\bash.exe" deploy/create-app-role.sh
   ```

4. Apply the staged secret. This restarts the app:

   ```powershell
   fly secrets deploy --app careeros-demo
   ```

5. Check `/health/ready` and run the smoke check. Then, on a version that includes this command:

   ```powershell
   fly ssh console --app careeros-demo -C "python -m scripts.database_role check"
   ```

   It must say `restricted as designed`.
6. Record the date and result as evidence for release condition S-1.

After every approved migration, the release step applies the privileges again, so new audit tables are covered. If it cannot, the release stops and the old version keeps running. To do it by hand: `python -m scripts.database_role apply`.

The web application no longer receives the owner's connection. The release step, the backup script and operator sessions still do.

## Rolling back

Point `DATABASE_URL` back at the owner's pooled URL. The app works with either role. The new role can stay; it owns nothing.

## Connection rules

- TLS is always required (`sslmode=require` or stricter).
- The app uses the pooled host, migrations the direct host. The release step refuses the wrong one.
- Connection strings are never printed or logged.
- If the application password may have been exposed, run step 3 with `--new-password`, then step 4 at once: the running app cannot open new connections in between.
