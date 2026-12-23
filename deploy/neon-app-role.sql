-- CareerOS: least-privilege role for the running application (Phase 3,
-- docs/deployment-database-roles.md). Tested by
-- backend/tests/test_database_roles_postgres.py on a scratch database.
--
-- Roles:
--   owner         The role that owns the schema and runs migrations
--                 (ALEMBIC_DATABASE_URL). On Neon: neondb_owner. Run this
--                 script connected as that role. Never used by the app.
--   careeros_app  Used in DATABASE_URL by the app and the recovery worker.
--                 Created with SQL by backend/scripts/database_role.py.
--                 NEVER create it in the Neon console, CLI or API: Neon
--                 adds those roles to neon_superuser, which can write to
--                 every table and cannot be revoked. Refused below.
--
-- backend/scripts/release_migrate.py runs this again after every approved
-- migration (it is idempotent). It changes privileges only:
-- no row, table or credential.
--
-- What the application role gets:
--   * USAGE on the schemas public and extensions; it cannot create objects.
--   * SELECT, INSERT, UPDATE, DELETE on ordinary tables.
--   * SELECT, INSERT only on every audit table (any table carrying an
--     append-only guard trigger: guard_* or refuse_audit_truncate()).
--     Foreign-key cascades still work: they run as the table owner.
--   * SELECT only on alembic_version.
--   * Never TRUNCATE, TRIGGER or REFERENCES; never ownership, so it cannot
--     disable a trigger; no temporary tables; and it is not a superuser, so it cannot set
--     session_replication_role to skip triggers.

-- Refuse a role whose power does not come from the grants below.
DO $$
DECLARE app pg_roles;
BEGIN
  SELECT * INTO STRICT app FROM pg_roles WHERE rolname = 'careeros_app';
  IF app.rolsuper OR app.rolcreatedb OR app.rolcreaterole OR app.rolreplication OR app.rolbypassrls THEN
    RAISE EXCEPTION 'careeros_app has special attributes: create it with SQL, not in the Neon console';
  END IF;
  IF EXISTS (SELECT 1 FROM pg_auth_members WHERE member = app.oid) THEN
    RAISE EXCEPTION 'careeros_app belongs to another role: create it with SQL, not in the Neon console';
  END IF;
  IF EXISTS (SELECT 1 FROM pg_shdepend WHERE refclassid = 'pg_authid'::regclass
             AND refobjid = app.oid AND deptype = 'o') THEN
    RAISE EXCEPTION 'careeros_app owns database objects';
  END IF;
END
$$;

REVOKE ALL ON SCHEMA public FROM PUBLIC;
DO $$
BEGIN
  EXECUTE format('REVOKE CREATE, TEMPORARY ON DATABASE %I FROM PUBLIC, careeros_app', current_database());
END
$$;
GRANT USAGE ON SCHEMA public TO careeros_app;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'extensions') THEN
    GRANT USAGE ON SCHEMA extensions TO careeros_app;
  END IF;
END
$$;

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO careeros_app;
REVOKE TRUNCATE, TRIGGER, REFERENCES ON ALL TABLES IN SCHEMA public FROM careeros_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO careeros_app;

-- Migration bookkeeping: read only (the readiness check may read it).
REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM careeros_app;

-- Audit tables, found from their guard triggers, so a guarded table added
-- by a later migration is covered when this script is run again.
DO $$
DECLARE audit_table regclass;
BEGIN
  FOR audit_table IN
    SELECT DISTINCT t.tgrelid::regclass
    FROM pg_trigger t
    JOIN pg_proc p ON p.oid = t.tgfoid
    JOIN pg_class c ON c.oid = t.tgrelid
    WHERE NOT t.tgisinternal
      AND c.relnamespace = 'public'::regnamespace
      AND (p.proname LIKE 'guard\_%' OR p.proname IN ('refuse_audit_truncate', 'refuse_audit_change'))
  LOOP
    EXECUTE format('REVOKE UPDATE, DELETE ON %s FROM careeros_app', audit_table);
  END LOOP;
END
$$;

-- Tables created by later migrations (as this owner) are usable at once;
-- re-running this script then restricts any new audit table.
DO $$
BEGIN
  EXECUTE format(
    'ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO careeros_app',
    current_user);
  EXECUTE format(
    'ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO careeros_app',
    current_user);
END
$$;

-- Check: every audit table should show only "INSERT, SELECT".
SELECT g.table_name, string_agg(g.privilege_type, ', ' ORDER BY g.privilege_type) AS privileges
FROM information_schema.role_table_grants g
WHERE g.grantee = 'careeros_app'
  AND g.table_name IN ('audit_events', 'candidate_access_audit_events', 'job_application_approvals',
                       'job_application_events', 'alembic_version')
GROUP BY g.table_name
ORDER BY g.table_name;
