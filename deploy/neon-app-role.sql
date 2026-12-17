-- CareerOS on Neon: give the running app a restricted role (Phase 3.8
-- design, docs/deployment-database-roles.md), so the audit guards hold
-- against the application's own credentials.
--
-- Roles:
--   neondb_owner  Neon's default role. Owns the schema; runs migrations
--                 (ALEMBIC_DATABASE_URL). Never used by the running app.
--   careeros_app  Create it first in the Neon console (Roles -> New role;
--                 Neon generates and shows the password once). Used in
--                 DATABASE_URL by the app and the recovery worker.
--
-- Run in the Neon SQL editor, connected as neondb_owner, AFTER the first
-- `fly deploy` has applied the migrations. Safe to run again.

REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO careeros_app;

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO careeros_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO careeros_app;

-- Audit records: insert and read only.
REVOKE UPDATE, DELETE, TRUNCATE, TRIGGER, REFERENCES
  ON job_application_approvals, job_application_events FROM careeros_app;

-- Tables created by later migrations follow the same rules.
ALTER DEFAULT PRIVILEGES FOR ROLE neondb_owner IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO careeros_app;
ALTER DEFAULT PRIVILEGES FOR ROLE neondb_owner IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO careeros_app;

-- Check (expected: approvals/events show only INSERT and SELECT).
SELECT table_name, string_agg(privilege_type, ', ' ORDER BY privilege_type) AS privileges
FROM information_schema.role_table_grants
WHERE grantee = 'careeros_app'
  AND table_name IN ('job_application_approvals', 'job_application_events', 'job_applications')
GROUP BY table_name
ORDER BY table_name;
