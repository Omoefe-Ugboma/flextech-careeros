# Database security and role provisioning guide

**Status: PENDING OWNER APPROVAL.** The script is written and tested on throwaway PostgreSQL databases. No production role, password or privilege has been created or changed.

Design detail, lock behaviour and what the tests prove: [deployment-database-roles.md](../deployment-database-roles.md).

## Roles

| Role | Used for | Can | Cannot |
|---|---|---|---|
| Owner (`neondb_owner`) | Migrations and the role script (`ALEMBIC_DATABASE_URL`, direct host) | Everything in the schema | Must not be used by the running app |
| Application (`careeros_app`) | The app and its workers (`DATABASE_URL`, pooled host) | Read and write ordinary tables; add audit rows | Change or delete audit rows, truncate, create or alter objects, change `alembic_version`, skip triggers |

## Provisioning steps

Each step changes production and needs the owner's approval at that time.

1. Apply the approved migrations first ([release runbook](../deployment/release-runbook.md), section 3).
2. In the Neon console, create the role `careeros_app`. Copy its password straight into the secret prompt; never into chat or a file.
3. Connected as the owner, run `deploy/neon-app-role.sql`. Its final query must show only `INSERT, SELECT` for the four audit tables and `SELECT` for `alembic_version`.
4. Set `DATABASE_URL` to the `careeros_app` pooled URL with the runbook's hidden-input command. Keep `ALEMBIC_DATABASE_URL` on the owner's direct URL.
5. Apply the staged secret (this restarts the app), then check `/health/ready` and run the smoke check.
6. Record the date and the query result as evidence for release condition S-1.

**Run the script again after every release with a migration**, so new audit tables are restricted. `email_outbox` is an ordinary table and needs no special grant.

## Rolling back

Point `DATABASE_URL` back at the owner's pooled URL. The app works with either role. The new role can stay; it owns nothing.

## Connection rules

- TLS is always required (`sslmode=require` or stricter).
- The app uses the pooled host, migrations the direct host. The release step refuses the wrong one.
- Connection strings are never printed or logged.
- Rotate the application password in Neon if it may have been exposed, then repeat steps 4 and 5.
