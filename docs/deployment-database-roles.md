# Deployment: database roles and the audit guards

Phase 3.8. **Documentation only:** nothing here has been run. No role, credential, privilege or environment file has been created or changed.

## What the database guards guarantee

Migration `3f8a1c2d9b47` adds triggers that refuse direct `UPDATE`, `DELETE` and `TRUNCATE` on `job_application_approvals` and `job_application_events` (see `docs/data-retention.md`).

**They hold only against a role that is neither the owner of those tables nor a superuser.**
- The **table owner** can run `ALTER TABLE … DISABLE TRIGGER` (demonstrated in the Phase 3.8 experiment).
- A **superuser** can do that, and can also set `session_replication_role = replica`, which skips ordinary triggers.

**Today's development and test role, `careeros_rebuild`, is a superuser and owns every table.** Until the roles below are deployed, the guards protect against application bugs and mistaken SQL, **not** against anyone holding these credentials. The statement-level `TRUNCATE` guard is a second line of defence; the first is that the application role has no `TRUNCATE` privilege.

## Intended roles

### Owner/migration role (for example `careeros_owner`)
- Owns the schema, every table, sequence, function and trigger.
- Runs Alembic only: set `ALEMBIC_DATABASE_URL` to this role's URL when running migrations. When it is unset, Alembic uses `DATABASE_URL`.
- Never used by the running application or the recovery worker.
- Is the only role that may carry out an authorised purge (`docs/data-retention.md`).

### Restricted application role (for example `careeros_app`)
- `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`; owns nothing.
- `USAGE` on the schema.
- `SELECT, INSERT, UPDATE, DELETE` on ordinary tables.
- **Only `SELECT, INSERT` on `job_application_approvals` and `job_application_events`.**
- `USAGE, SELECT` on sequences.
- **Never `TRUNCATE`, `TRIGGER` or `REFERENCES` on any table.**
- Used in `DATABASE_URL` by the application and the recovery worker.

### Deployment SQL (to run at deployment, as a superuser; not run now)
```sql
-- Roles (passwords set by the operator, never committed)
CREATE ROLE careeros_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE careeros_app   LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;

-- Ownership: the owner role owns the database objects
ALTER SCHEMA public OWNER TO careeros_owner;
-- (and ALTER TABLE / SEQUENCE / FUNCTION ... OWNER TO careeros_owner for every existing object)

-- Application role privileges
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO careeros_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO careeros_app;
REVOKE UPDATE, DELETE, TRUNCATE, TRIGGER, REFERENCES
  ON job_application_approvals, job_application_events FROM careeros_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO careeros_app;

-- Future objects created by the owner (migrations) follow the same rules
ALTER DEFAULT PRIVILEGES FOR ROLE careeros_owner IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO careeros_app;
ALTER DEFAULT PRIVILEGES FOR ROLE careeros_owner IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO careeros_app;
```
New audit-style tables added later must have their `UPDATE`/`DELETE` grants revoked explicitly, as above.

**Not for the test database.** The `ALTER DEFAULT PRIVILEGES … IN SCHEMA public` statements create default privileges tied to schema `public`. The PostgreSQL test clean-up (`backend/tests/pg_cleanup.py`) drops and rebuilds `public` before each test, which would lose them, so it **refuses to run** while any exist (acceptance criterion AC-39). Apply this SQL to deployed databases only, never to `careeros_rebuild_test`.

## Cascades under the restricted role (not yet verified here)

Foreign-key actions (`ON DELETE CASCADE`, `SET NULL`) run with the rights of the **referencing table's owner**, not of the role that issued the delete. That is documented PostgreSQL behaviour, so the application role needs no `UPDATE` or `DELETE` on the audit tables for deletions to cascade. It was **not tested** in Phase 3.8, because creating roles was out of scope.

**Check to run once the roles exist** (on a test database, as `careeros_app`):
1. Delete an application that has approvals and events: it must succeed; the approvals are deleted and the events kept with `application_id` NULL.
2. `DELETE FROM job_application_events WHERE id = …`: must fail with *permission denied* (privilege), before the guard is even reached.
3. `TRUNCATE job_application_events`: must fail with *permission denied*.
4. `ALTER TABLE job_application_events DISABLE TRIGGER ALL`: must fail (*must be owner*).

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
