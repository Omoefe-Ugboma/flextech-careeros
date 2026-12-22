# Deployment: database roles and the audit guards

Step-by-step provisioning: [security/database-security.md](security/database-security.md).

Phase 3.8 design; **Phase 3 (2026-12-22): implemented as `deploy/neon-app-role.sql` and tested end to end** by `backend/tests/test_database_roles_postgres.py` (38 tests) on a throwaway local database. **Nothing has been run against production:** no production role, credential or privilege has been created or changed. Production still connects as the owner role (gap O1, release condition S-1).

## What the database guards guarantee

Append-only guard triggers refuse direct `UPDATE`, `DELETE` and `TRUNCATE` on the four audit tables, allowing only the foreign-key cascades their design permits:

| Table | Migration | Cascade allowed |
|---|---|---|
| `job_application_approvals` | `3f8a1c2d9b47` | rows deleted with their application |
| `job_application_events` | `3f8a1c2d9b47` | `application_id` / `actor_user_id` set to NULL |
| `audit_events` | `8b4e2f6a9c17` and later | none (no foreign keys) |
| `candidate_access_audit_events` (consent history) | `e2b7d4a9c3f1` (Phase 3) | `candidate_id` / `organization_id` / `actor_user_id` set to NULL |

**Triggers hold only against a role that is neither the table owner nor a superuser.** The owner can `ALTER TABLE … DISABLE TRIGGER`; a superuser can also set `session_replication_role = replica`. Today's local development role is a superuser, and production connects as `neondb_owner`. Until the application role below is in use, the guards protect against application bugs and mistaken SQL, not against anyone holding those credentials.

## Roles

### Owner/migration role (`neondb_owner` on Neon)
- Owns the schema and every table, sequence, function and trigger.
- Runs Alembic only (`ALEMBIC_DATABASE_URL`), and runs `deploy/neon-app-role.sql`.
- Never used by the running application or the recovery worker.
- Migrations need no superuser: the test migrates to head as a non-superuser owner. pgvector must already be available to it (Neon allows this; locally a superuser creates the extension in a schema the owner owns).

### Application role (`careeros_app`)
`LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`. It owns nothing. It is used in `DATABASE_URL` by the app and the recovery worker.

| Object | Privileges |
|---|---|
| schemas `public`, `extensions` | `USAGE` only: it cannot create tables or functions |
| ordinary tables | `SELECT, INSERT, UPDATE, DELETE` |
| every audit table (found from its guard triggers) | `SELECT, INSERT` only |
| `alembic_version` | `SELECT` only |
| any table | never `TRUNCATE`, `TRIGGER` or `REFERENCES` |
| sequences | `USAGE, SELECT` |

## Applying it (owner's decision; not done)

1. Create `careeros_app` (Neon console: Roles → New role). The password is shown once and goes straight into the Fly secret; it is never committed.
2. Connected as `neondb_owner`, run `deploy/neon-app-role.sql`. Its final query must show `INSERT, SELECT` for the four audit tables and `SELECT` for `alembic_version`.
3. Set `DATABASE_URL` to the `careeros_app` pooled URL; keep `ALEMBIC_DATABASE_URL` as the owner's direct URL.
4. **Re-run the script after every release that runs a migration.** Default privileges make new tables usable at once; re-running restricts any new audit table (the test checks that every guarded table is covered).

**Not for the shared test database.** The script sets default privileges tied to schema `public`, and `backend/tests/pg_cleanup.py` refuses to run while any exist (AC-39). The roles test therefore uses its own throwaway database and roles, and drops them afterwards.

## What the test proves (as the application role)

- It is not privileged and owns nothing.
- On each audit table: `UPDATE`, `DELETE`, `TRUNCATE`, `ALTER TABLE … DISABLE TRIGGER`, `ALTER TABLE … OWNER` and `DROP TABLE` all fail with *insufficient privilege* (SQLSTATE 42501).
- `SET session_replication_role = replica` fails, so triggers cannot be skipped.
- It cannot create tables or functions, or change `alembic_version`.
- It can append audit events and run the sign-in and registration throttles, which delete expired rows from ordinary tables.
- **Cascades run as the table owner:** deleting an application removes its approvals and keeps its events with `application_id` NULL; deleting a candidate keeps the consent history with `candidate_id` NULL and the snapshot ids intact.
- The script holds no credential, creates no role, and can be run again.

## Running migration 3f8a1c2d9b47: locks and impact

- **Locks:** `ACCESS EXCLUSIVE` on `job_descriptions`, `job_applications`, `job_application_approvals` and `job_application_events`, taken in that order in one `LOCK TABLE` statement **before** anything is read, and held until the migration's transaction ends. Alembic runs a whole `upgrade` in one transaction, so if several revisions are applied together the locks last until the end of the last one.
- **Lock timeout:** 5 seconds. If another transaction holds a conflicting lock (for example an open transaction that has read one of these tables), the migration fails with SQLSTATE `55P03` and rolls back completely, changing nothing. It can simply be re-run.
- **Impact while the locks are held** (milliseconds to seconds at current sizes):
  - every query on those four tables waits, **including reads**: the jobs list and detail, the application list, detail, generation, editing, approval and withdrawal, and the recovery worker's application processing;
  - requests that use only other tables (sign-in, token refresh, profiles, candidates, CVs) carry on, unless they delete a candidate, CV or user, whose cascades reach the locked tables;
  - waiting requests resume when the migration commits or rolls back, unless their own time limits expire first.
- **Rule:** run the migration in a maintenance window, with the application and the recovery worker **stopped**.
- **Preservation check:** the migration logs only `orphaned approvals before/after: count=… checksum=…`. If they differ it raises `orphaned approval check failed` and rolls back.
- **Downgrade** (`alembic downgrade e7a99196dc73`) removes the triggers and functions and restores the previous foreign keys, without changing any row. Approvals already deleted by a cascade can't be restored by a downgrade.
