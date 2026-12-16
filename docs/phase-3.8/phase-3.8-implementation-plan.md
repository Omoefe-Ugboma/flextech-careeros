# Phase 3.8: Approval and audit integrity, final implementation plan (revision 5)

| | |
|---|---|
| **Status** | **Revision 5, awaiting independent review.** Revision 4 passed review of the two original blockers, subject to three corrections (migration locking, default privileges, external schema dependencies), made here. No application code, models, tests or migrations have been written. |
| **Date** | 2026-12-16 |
| **Baseline** | `rebuild-v2`, HEAD `7856439`; migration head `e7a99196dc73` |
| **Evidence** | `C:\Users\HP\Desktop\phase-3.8-experiment-evidence\` (PostgreSQL 168/168 and SQLite 210/210 checks; schema clean-up verified by identical fingerprints). Revision 4 checks (read-only, `careeros_rebuild_test` only): extension and privilege inventory, and the new checksum (15/15), in the session scratchpad `phase38\p38_extension_inventory_output.txt` and `phase38\p38_checksum_v2_output.txt`. Revision 5 check (read-only, `careeros_rebuild_test` only): the three fail-closed clean-up queries, in `phase38\p38_r5_checks_output.txt` |
| **Supersedes** | revision 4 (SHA-256 `5be4484f…6b89b`), revision 3 (`6dbb98c2…5653c`), revision 2, and the Phase 3.8 section of the 2026-12-15 plan (approved in principle) |

## Changes in revision 5
- **R5-1, migration locking (§6):** the migration now locks the four affected tables in `ACCESS EXCLUSIVE` mode, under a `lock_timeout`, **before** it calculates the orphan baseline. It holds them through the post-check until the transaction ends. The lock mode, tables and impact on application requests are documented. AC-36 to AC-38 added.
- **R5-2, default privileges (§4):** the clean-up now **refuses to run** if any default privileges are specific to schema `public`, because dropping the schema would lose them. No privileges are restored, changed or deleted. AC-39 added.
- **R5-3, external schema dependencies (§4):** the clean-up now **refuses to run** if any unexpected non-system schema exists, or if any object outside `public` depends on an object in it. AC-40 to AC-42 added.
- **New test files (§8):** the clean-up's checks move into a helper module, `tests/pg_cleanup.py`. Their synthetic tests go in `tests/test_pg_cleanup_checks.py`, which needs no database and runs in the ordinary SQLite suite.
- **Unchanged:** decisions D1 to D5, the trigger design, the checksum, AC-1 to AC-35 (AC-33 gains one cross-reference), the role model and the boundaries.

## Changes in revision 4
- **R4-1, orphan checksum (§5):** now covers **every column, including the actual `approved_content` value**, in an unambiguous length-prefixed encoding, ordered by `id`. Validated read-only with synthetic rows (15/15). Logging rules added. AC-19 and AC-21 updated; AC-31 and AC-32 added.
- **R4-2, test clean-up (§4):** an inventory of `careeros_rebuild_test` showed which extensions and privileges exist. The rebuild now records a prerequisites baseline, restores the `public` schema's owner and privileges, refuses to run if an extension lives in `public`, and verifies after every rebuild that required extensions are intact and usable. AC-33 to AC-35 added.
- **Unchanged:** decisions D1 to D5, the trigger design, the migration operations other than the checksum, acceptance criteria AC-1 to AC-30 (only AC-19 and AC-21 reworded, and AC-17 cross-referenced), the role model and the boundaries.

## 0. Review decisions incorporated (2026-12-16)
| # | Decision | Sections |
|---|---|---|
| D1 | **Approved:** approvals cascade with their application; events survive with `application_id` NULL; actor references are NULLed on user deletion; job deletion is restricted while applications exist; every other event column keeps its original value. | §3, §6 |
| D2 | **Approved (stricter NULL-ing):** setting an event's `application_id` to NULL directly is refused while the application exists, and permitted only once it has been deleted. Tests for both. | §3, §9 |
| D3 | **TRUNCATE must not stay unprotected:** PostgreSQL statement-level TRUNCATE protection on both tables; test clean-up redesigned so it doesn't truncate protected tables; application roles must not have TRUNCATE; row-level protection is not weakened for tests. | §3, §4, §6, §7, §9 |
| D4 | **Legacy orphaned approvals** (`application_id` already NULL): preserved, counted before migration, never deleted or rewritten automatically, kept immutable, and covered by a documented retention and future authorised purge policy. Stop if the migration can't preserve them. | §1, §5, §6 |
| D5 | **Document** application-level protection versus owner or superuser privileges, and the restricted application role versus the owner/migration role. No credentials, roles or environment files are changed. | §7, §8 |

## 1. Verified facts
- **Development database:** a read-only check of `careeros_rebuild_dev` was run once, as approved on 2026-12-16, in a `READ ONLY` transaction ended with `ROLLBACK`:
  - **revision is `b5d18e6c3a90`**;
  - **`job_application_approvals` does not exist** (it is created by `e6505354ac56`, which isn't applied there);
  - **so there are 0 orphaned approvals, by construction.**

  The output and the exact SQL are in the 2026-12-16 review record. Nothing was modified. That check used the earlier checksum definition, which doesn't matter here: with no table, no checksum was computed.
- **No other database has been checked.** There is no production database yet. `careeros_rebuild_test` is rebuilt by the tests, so a count there means nothing.
- **Migrating the development database** later would run `e6505354ac56` (creating an empty approvals table), then `e7a99196dc73`, then this phase's migration. Its orphan check would then see 0 rows. Migrating the development database is **not** part of this phase and needs separate approval.
- **Legacy orphans in any other database are still preserved:** the migration never assumes 0. It counts and checksums any orphaned approvals it finds, and refuses to finish if they change (§5, §6).
- **Test database inventory** (read-only, 2026-12-16, `careeros_rebuild_test` at `e7a99196dc73`):
  - installed extensions: **only `plpgsql` 1.0, in schema `pg_catalog`**;
  - available but **not installed**: `vector` 1.0.0 (pgvector; the container image is `pgvector/pgvector:pg16`), `pgcrypto`, `uuid-ossp`, `pg_trgm`;
  - **no migration creates an extension, and no model uses `vector`**;
  - schema `public`: owner `careeros_rebuild`, default privileges (ACL NULL). This is what the existing module fixture leaves after recreating `public`; a freshly created PostgreSQL 16 database would instead have `public` owned by `pg_database_owner` with `USAGE` for everyone;
  - no database-level or role-level settings, and no default privileges;
  - no other non-system schema.
- **Fail-closed check queries** (read-only, 2026-12-16, `careeros_rebuild_test`, after the six identity checks; output in the scratchpad file named above):
  - unexpected non-system schemas: **none**;
  - default privileges specific to `public`: **none** (there are no default privileges at all);
  - objects outside `public` depending on objects in it: **none**. As a control, the query examined **261** dependencies on objects in `public` and classified every one as internal to `public`, such as triggers, constraints and column defaults of its tables.
- **Database roles:** the development and test role `careeros_rebuild` is a **superuser** and **owns** the tables. The experiment showed that the table owner can disable the guards. This affects what the triggers guarantee (§7).
- **Experiment findings that shaped this plan:**
  - `pg_trigger_depth()` can't tell a cascade from a direct change (both have depth 2);
  - the referenced row's absence can;
  - SQLite foreign-key actions fire triggers, with the parent already invisible;
  - the app's SQLite test suite runs with foreign keys off, so nothing cascades there.

## 2. Acceptance criteria
Every criterion must be shown by a test or document named in §9 or §8, with the results reported.

**Deletion behaviour (D1), on the migrated PostgreSQL schema:**
- **AC-1** Deleting an application deletes all its approvals, **including the one its `current_approval_id` points to**, with no error.
- **AC-2** After AC-1, each of the application's events still exists. `application_id` is NULL, `application_id_snapshot` equals the deleted application's id, and **every other column equals its value before the deletion**.
- **AC-3** Deleting a candidate deletes its CVs, applications (by both routes: candidate→application and candidate→CV→application), matches and approvals. Its events are kept as in AC-2.
- **AC-4** Deleting a CV deletes its applications, matches and approvals. Its events are kept as in AC-2, and the candidate is kept.
- **AC-5** Deleting a job that has applications is refused with SQLSTATE `23503` and changes nothing. Deleting a job without applications succeeds and deletes its matches.
- **AC-6** Deleting a user sets `actor_user_id` to NULL on their approvals and events, and `candidates.user_id` to NULL. Every other column of those rows is unchanged, and the candidate, applications and approvals are kept.
- **AC-7** Deleting a user who requested candidate access is still refused (`23503`) and changes nothing.
- **AC-8** An unrelated control application, with its approvals and events, is unchanged in every scenario of AC-1 to AC-7.

**Direct-change protection (D1, D2), on PostgreSQL and on SQLite:**
- **AC-9** `UPDATE` of **each column** of `job_application_approvals` and `job_application_events` is refused while the referenced rows exist. The column list is generated from the model, so a new column is tested automatically.
- **AC-10** A no-op `UPDATE` of either table is refused.
- **AC-11** `DELETE` of an approval whose application exists is refused, and so is `DELETE` of an approval whose `application_id` is NULL.
- **AC-12** `DELETE` of any event, including `DELETE` with no `WHERE` clause, is refused.
- **AC-13 (D2)** Setting an event's `application_id` to NULL directly is refused while the application exists. It is permitted only after the application has been deleted: on PostgreSQL through the cascade, on SQLite (foreign keys off) by deleting the application row first. The same pair is tested for `actor_user_id` against its user.
- **AC-14** These PostgreSQL bypass attempts are each refused:
  - a `DELETE` of an approval issued from inside another table's trigger (`pg_trigger_depth()` = 2);
  - a writable CTE that deletes an application and also alters its events beyond NULL-ing;
  - deleting an application or user and then editing an approval or event in the same transaction.
- **AC-15** On SQLite, a test confirms that every model column of both tables appears in the stored trigger SQL (`sqlite_master`).

**TRUNCATE (D3):**
- **AC-16** On PostgreSQL, each of these is refused, and the rows are unchanged afterwards:
  - `TRUNCATE job_application_events`;
  - `TRUNCATE job_application_approvals`;
  - `TRUNCATE job_application_approvals CASCADE`;
  - `TRUNCATE job_applications CASCADE`;
  - `TRUNCATE users CASCADE`.
- **AC-17** No PostgreSQL test fixture issues `TRUNCATE`. A test captures the clean-up statements to prove it. Each test starts on a freshly migrated, empty schema at head, with its prerequisites verified (AC-33).
- **AC-18** The clean-up never disables, drops or bypasses a trigger, and never sets `session_replication_role`.

**Legacy orphaned approvals (D4):**
- **AC-19** Set up a schema at `e7a99196dc73` with:
  - at least two orphaned approvals, made the old way (deleting their application under `SET NULL`);
  - one normal approval.

  The orphans' synthetic `approved_content` contains a `|`, a newline, non-ASCII text and a unique marker string. After the upgrade:
  - the orphans' count and the §5 checksum, which covers **every column including `approved_content`**, are **identical** to the values before;
  - each approval row, compared column by column in the test, **including `approved_content::text`**, is unchanged;
  - no approval is deleted.

  The test compares the values in memory and never prints them.
- **AC-20** After the upgrade, `DELETE` and `UPDATE` of an orphaned approval are refused. The only exception is NULL-ing its actor once that user has been deleted.
- **AC-21** Forced failures, each of which must make the migration raise. Afterwards the schema stays at `e7a99196dc73` with every row exactly as before, including the changed orphan's original `approved_content` (complete rollback):
  - **(a) Count mismatch:** the post-check is made to see a different count.
  - **(b) Content change:** a test hook alters **only the `approved_content`** of one orphan between the baseline and the post-check. The hook runs after the baseline (§6 step 4) and before the guards exist, with the step 3 locks held. The error must be the checksum-mismatch error, not a guard error.
  - **(c) Other field change:** as (b), but changing only `approved_at`.
  - **Error messages:** in each case the message gives only the counts and checksums before and after. It must not contain the marker string.

**Migration quality:**
- **AC-22** Upgrade → downgrade → upgrade succeeds on a populated schema. The downgrade deletes or changes no row. After each step the foreign keys are exactly as specified (§6), and the triggers and functions are present after upgrade and absent after downgrade.
- **AC-23** Each of the three functions has a pinned `search_path` (`proconfig` = `search_path=<schema>, pg_temp`).
- **AC-24** `compare_metadata` between the models and the migrated schema reports 0 differences.
- **AC-25** The migration raises on any dialect other than PostgreSQL, and raises if either foreign key isn't found exactly once.

**Documentation (D3, D5):**
- **AC-26** `docs/data-retention.md` describes:
  - the deletion table (AC-1 to AC-7);
  - that approvals are deleted with their application;
  - that events are kept indefinitely;
  - the preservation and immutability of legacy orphans, with the authorised purge procedure;
  - the erasure gap (deleting a user doesn't erase the candidate).
- **AC-27** `docs/deployment-database-roles.md` describes:
  - the owner/migration role and the restricted application role, with the deployment SQL, not run now;
  - that the application role has **only `SELECT, INSERT`** on approvals and events, and **never `TRUNCATE`, `TRIGGER` or `REFERENCES`** on any table;
  - that the guards don't hold against an owner or superuser;
  - that today's role is both;
  - that cascades under a restricted role are documented PostgreSQL behaviour, not yet verified here, with the check to run.

**Verification and boundaries:**
- **AC-28** The full SQLite suite passes (1264 passed and 81 skipped before 3.8, plus the new tests).
- **AC-29** The guarded PostgreSQL suite passes on `careeros_rebuild_test` only, with a guard log of every destructive statement. It is then repeated 3 more times without failure. The runtime is reported against the 63 s baseline.
- **AC-30** None of these is modified or accessed:
  - frontend files, Phase 3.7 or Phase 3.9 logic;
  - `.env`, `backend/.env`, `frontend/.env.local`, `.env.example`;
  - `.claude/`, dependencies;
  - `careeros_rebuild_dev`, the original project or its database.

  No Git staging, commit, push, pull or fetch is made.

**Orphan checksum definition (R4-1):**
- **AC-31** The checksum (§5) covers **every column** of `job_application_approvals`. A test asserts that its column list equals the model's columns, so a new column fails the test until the definition is updated. The checksum must change when:
  - any single column of an orphan changes, tested for each column, including `approved_content`;
  - characters move between two adjacent text fields;
  - a value becomes NULL;
  - a row is added or removed.

  The same JSON value written with its keys in another order is the same stored JSONB value, so it gives the same checksum.
- **AC-32** Approval content is never logged. While the migration runs (in AC-19 and AC-21), a test captures the Alembic log output and every exception message. It asserts that they contain only counts and 64-character hex checksums, and that the synthetic marker string from `approved_content` appears nowhere.

**PostgreSQL test-database prerequisites (R4-2):**
- **AC-33** Before the first rebuild of a test session, the clean-up records a **prerequisites baseline**:
  - the installed extensions (name, version, schema);
  - the owner and privileges (ACL) of schema `public`;
  - database-level and role-level settings;
  - default privileges.

  After **every** rebuild it verifies that:
  - each item equals the baseline;
  - every required extension (today only `plpgsql`) is installed and usable;
  - the schema is at head, with the 3 guard functions and 4 triggers present.

  Any difference fails the test with a message that names only catalogue metadata. The checks that must pass **before** anything is dropped are AC-39 to AC-42.
- **AC-34** One test runs the clean-up **three times in a row** and verifies after each run that:
  - `plpgsql` 1.0 is still installed in `pg_catalog` and usable: a `DO` block runs, and a guard trigger fires and refuses an update;
  - `vector` is still **available** at the same default version and still **not installed**;
  - schema `public` has the baseline owner and ACL;
  - the extension inventory is identical to the baseline.
- **AC-35** The clean-up:
  - never issues `CREATE EXTENSION`, `DROP EXTENSION` or `ALTER EXTENSION`;
  - never changes roles or database settings;
  - **refuses to drop `public` if any extension is installed in it**, because the drop would remove that extension. A unit test of this check uses a synthetic inventory, so no extension is installed in the test database.

  All of its statements run only after the identity checks pass for `careeros_rebuild_test`.

**Migration locking (R5-1):**
- **AC-36** Before calculating the orphan baseline, the migration acquires `ACCESS EXCLUSIVE` locks, under `lock_timeout = '5s'`, on these four tables in this order:
  1. `job_descriptions`
  2. `job_applications`
  3. `job_application_approvals`
  4. `job_application_events`

  It holds them until its transaction ends. A test checks this from inside the migration, using `pg_locks` for the migration's own backend:
  - all four locks are granted at the moment the baseline is calculated;
  - they are still held at the moment of the post-check.
- **AC-37** **The baseline is stable.** A test pauses the migration after the baseline and before the foreign keys change (hook as in AC-21). In the pause, a second connection with `lock_timeout = '1s'` tries:
  - deleting an application, which under the old `SET NULL` key would create a new orphan;
  - inserting an approval;
  - updating an approval;
  - reading `job_applications`.

  Each must fail with SQLSTATE `55P03` (lock not available). The migration then completes, its post-check matches the baseline, and after commit the application still exists.
- **AC-38** If another transaction already holds a conflicting lock on one of the four tables, the migration fails with a lock timeout within about 5 s and changes nothing: the schema stays at `e7a99196dc73` with every row intact. The other transaction is unaffected and can commit. Tested with a second connection holding an open transaction that has read `job_applications`.

**Clean-up refusals (R5-2, R5-3):** these checks run **before every rebuild**, after the identity checks and before any destructive statement.
- **AC-39 (default privileges)** The clean-up refuses if `pg_default_acl` has any entry for schema `public` (`defaclnamespace = 'public'::regnamespace`), because dropping the schema would silently remove it.
  - Global default privileges (not tied to a schema) survive the drop and are still compared with the baseline after each rebuild (AC-33).
  - A synthetic inventory test proves the refusal happens before any `DROP`, `CREATE`, `ALTER`, `GRANT` or `REVOKE` statement is issued.
  - No real privilege is created, changed or deleted, by the clean-up or by the tests.
- **AC-40 (unexpected schemas)** The clean-up refuses if any schema exists other than:
  - `public`, `pg_catalog`, `information_schema` and `pg_toast`;
  - the per-session temporary schemas `pg_temp_N` and `pg_toast_temp_N`.

  A synthetic inventory test proves the refusal, with a schema such as `reporting`, happens before any destructive statement.
- **AC-41 (external dependencies)** The clean-up refuses if any object outside `public` depends on an object in `public` (a normal or automatic dependency in `pg_depend`), unless the dependent object is part of a table in `public`: its trigger, rule, column default, policy or constraint. Unrecognised kinds of object are refused (fail closed). Synthetic inventory tests prove a refusal, before any destructive statement, for each of:
  - a view in a temporary schema that reads a `public` table;
  - a foreign-key constraint on a table in another schema that references a `public` table;
  - a publication that includes a `public` table;
  - a dependency of an unrecognised kind.

  A control inventory holding only internal dependencies is accepted.
- **AC-42** Statement order is proven with a recording connection:
  - the clean-up issues only the read-only catalogue queries until every check (AC-35, AC-39 to AC-41) has passed;
  - on refusal it issues no further statement;
  - the error names only the refused schema, object kind and identity (catalogue metadata, never row data).

  No refusal test creates a schema, privilege, publication or other object in a real database: they use synthetic inventories only.

## 3. Final trigger design
### PostgreSQL: row level
- **`guard_job_application_approvals()`**, `BEFORE UPDATE OR DELETE … FOR EACH ROW`:
  - **DELETE** is allowed only if `OLD.application_id IS NOT NULL` and that application no longer exists. That condition arises only from the cascade of deleting it. Otherwise the function raises `job_application_approvals is append-only`. **An approval whose `application_id` is already NULL (a legacy orphan) can never be deleted** (D4).
  - **UPDATE** is allowed only if `actor_user_id` goes from a value to NULL, that user no longer exists, and the rest of the row is unchanged. The function copies `NEW`, puts back the old actor, and compares the whole row as text (`r::text = OLD::text`).
  - **Everything else is refused**, including no-op updates.
- **`guard_job_application_events()`**, `BEFORE UPDATE OR DELETE … FOR EACH ROW`:
  - **DELETE** is always refused.
  - **UPDATE** is allowed only if at least one of `application_id` or `actor_user_id` goes from a value to NULL **with its referenced row already gone** (the stricter rule, D2), and the rest of the row is unchanged (whole-row comparison).
- **Whole-row comparison** protects any column added later without editing the function. The comparison is exact text, so a JSON rewrite that means the same thing is still refused.
- **No `pg_trigger_depth()`.**
- **Each function pins its search path:** `SET search_path = <schema>, pg_temp`, where `<schema>` is `current_schema()` read and validated by the migration (`public` in practice).

### PostgreSQL: statement level (D3)
- **`refuse_audit_truncate()`**, `BEFORE TRUNCATE … FOR EACH STATEMENT` on both tables, raising `<table> is append-only`.
- **Cascaded TRUNCATE:** `TRUNCATE … CASCADE` of any table that reaches approvals or events is refused too, for example `job_applications`, `users`, `candidates`, `cv_documents` and `job_descriptions`. So no TRUNCATE path can empty the audit tables.
- **This is a second line of defence.** The first is that application roles have no `TRUNCATE` privilege (§7).

### SQLite (test database only; production is PostgreSQL)
- **Four triggers:** `BEFORE DELETE` and `BEFORE UPDATE` on each table, each `WHEN <not allowed> BEGIN SELECT RAISE(ABORT, '<table> is append-only'); END`. The conditions are the same as PostgreSQL's.
- **Generated column list:** SQLite can't compare whole rows, so the `NEW.c IS OLD.c` list is generated from the model's columns when the tables are created (AC-15 guards it).
- **Installation:** `after_create` listeners on the two tables, `DDL(...).execute_if(dialect="sqlite")`. PostgreSQL triggers come only from the migration, because nothing builds a PostgreSQL schema with `create_all`.
- **No TRUNCATE in SQLite.** `DELETE FROM t` without `WHERE` fires the row triggers (AC-12).
- **Foreign keys stay off** in the SQLite suite, as today. Cascade behaviour is tested on PostgreSQL only.

## 4. Revised PostgreSQL test clean-up (D3, R4-2)
### What exists today, and what dropping `public` would remove
- **Today's clean-up:** the shared fixture `pg` in `tests/test_processing_postgres.py`, imported by all six PostgreSQL test files, runs `TRUNCATE <all tables> RESTART IDENTITY CASCADE` before each test. After 3.8 this is refused, as intended. The module fixture `pg_engine` **already** runs `DROP SCHEMA public CASCADE; CREATE SCHEMA public;` and `alembic upgrade head`, once per module.
- **Inventory (§1):** the only installed extension is `plpgsql`, which lives in `pg_catalog`. `DROP SCHEMA public CASCADE` removes only objects in `public` and objects that depend on them, so **today it removes no extension**. `plpgsql`, which the guard functions need, is unaffected. `vector` (pgvector) is available in the image but **not installed and not used**, so nothing pgvector-related exists to lose.
- **What it would remove in future:** an extension installed in `public` belongs to that schema, so `DROP SCHEMA public CASCADE` would drop it, and every object using it. This is documented PostgreSQL behaviour, not tested here, because installing an extension would change the test database's prerequisites. If a future migration installed pgvector in `public`, the rebuild would silently drop it and depend on the migrations to recreate it.
- **What it changes:** recreating `public` gives it the current role as owner and default privileges. Today that matches the baseline (owner `careeros_rebuild`, ACL NULL), because the module fixture has already been doing this. But the clean-up must not assume it.

### Revised clean-up
**Once per test session**, before the first rebuild, after the identity checks, it records a **prerequisites baseline** from the catalogues (metadata only):
- `pg_extension`: name, version and schema of each installed extension;
- schema `public`: owner and ACL;
- `pg_db_role_setting` for this database;
- `pg_default_acl`;
- `pg_available_extensions` for `vector` (default version, installed version).

**Before each test:**
1. **Identity checks:** `assert_safe_test_database` and `current_database()` = `careeros_rebuild_test`, every time.
2. **`SET lock_timeout = '10s'`** on the clean-up connection.
3. **Fail-closed prerequisite checks**, read-only catalogue queries before anything is dropped. If any check fails, the clean-up stops with an error naming only catalogue metadata, and drops nothing:
   - **extensions (AC-35):** no extension may be installed in `public`, and every extension in `REQUIRED_EXTENSIONS = {"plpgsql"}` must be installed;
   - **default privileges (AC-39):** no `pg_default_acl` entry may belong to `public`. Global entries are allowed, because dropping the schema doesn't touch them;
   - **schemas (AC-40):** no schema may exist outside the allow-list;
   - **external dependencies (AC-41):** no object outside `public` may depend on an object in it. The exact query is below.
4. **Rebuild `public`:** `DROP SCHEMA public CASCADE; CREATE SCHEMA public;`.
5. **Restore the baseline owner and ACL of `public`:**
   - `ALTER SCHEMA public OWNER TO <baseline owner>`;
   - if the baseline ACL isn't NULL, `REVOKE ALL ON SCHEMA public FROM PUBLIC`, then one `GRANT` per `aclexplode(<baseline ACL>)` entry.

   The role names come from the catalogue and are quoted with `quote_ident`. Today the baseline is the default, so step 5 changes nothing.
6. **`alembic upgrade head`**, using the clean-up connection.
7. **Verify** (catalogue queries plus one `DO` block; each takes milliseconds):
   - the extension inventory equals the baseline;
   - `DO $$ BEGIN PERFORM 1; END $$` succeeds, proving `plpgsql` runs;
   - `public`'s owner and ACL equal the baseline;
   - database settings and default privileges equal the baseline;
   - `alembic_version` is head;
   - the 3 guard functions and 4 triggers exist.

   Any difference fails the test with a message naming only catalogue metadata (AC-33).

**Exact check queries** (validated read-only on `careeros_rebuild_test`; each returned no rows):
```sql
-- AC-40: unexpected schemas
SELECT n.nspname FROM pg_namespace n
WHERE n.nspname NOT IN ('public', 'pg_catalog', 'information_schema', 'pg_toast')
  AND n.nspname !~ '^pg_(toast_)?temp_[0-9]+$';

-- AC-39: default privileges specific to public
SELECT pg_get_userbyid(d.defaclrole), d.defaclobjtype FROM pg_default_acl d
WHERE d.defaclnamespace = 'public'::regnamespace;

-- AC-41: objects outside public that depend on objects in public
WITH deps AS (
  SELECT d.classid, d.objid, d.objsubid, d.deptype,
         (pg_identify_object(d.classid, d.objid, d.objsubid)).*,
         CASE d.classid
           WHEN 'pg_trigger'::regclass    THEN (SELECT t.tgrelid  FROM pg_trigger t    WHERE t.oid = d.objid)
           WHEN 'pg_rewrite'::regclass    THEN (SELECT r.ev_class FROM pg_rewrite r    WHERE r.oid = d.objid)
           WHEN 'pg_attrdef'::regclass    THEN (SELECT a.adrelid  FROM pg_attrdef a    WHERE a.oid = d.objid)
           WHEN 'pg_policy'::regclass     THEN (SELECT p.polrelid FROM pg_policy p     WHERE p.oid = d.objid)
           WHEN 'pg_constraint'::regclass THEN (SELECT c.conrelid FROM pg_constraint c WHERE c.oid = d.objid)
         END AS owner_rel
  FROM pg_depend d
  WHERE d.deptype IN ('n', 'a')
    AND (pg_identify_object(d.refclassid, d.refobjid, 0)).schema = 'public')
SELECT type, identity, deptype FROM deps
WHERE schema IS DISTINCT FROM 'public'
  AND NOT EXISTS (SELECT 1 FROM pg_class c WHERE c.oid = deps.owner_rel
                  AND c.relnamespace = 'public'::regnamespace);
```
**How the dependency check works:**
- It looks at every normal (`n`) or automatic (`a`) dependency whose referenced object is in `public`.
- It accepts the dependent object only if that object is itself in `public`, or is a trigger, rule, column default, policy or constraint of a table in `public`. All of those are removed with the table anyway.
- Anything else is refused, including kinds the query doesn't recognise, such as a publication membership or a cast. That is fail-closed by construction.
- Internal (`i`) and extension (`e`) dependencies aren't external objects: toast tables and row types are internal, and extensions are covered by AC-35.
- As a control, on the current test database the query examined 261 dependencies and refused none.

**Code structure,** so the refusals can be tested without a database:
- `tests/pg_cleanup.py` has three parts:
  - `read_inventory(conn)`, which only reads the catalogues;
  - `check_prerequisites(inventory, baseline)`, a pure function that returns the list of refusals;
  - `rebuild_public(conn, ...)`, which runs steps 3 to 7 and issues its first destructive statement only after `check_prerequisites` has returned no refusals.
- `tests/test_pg_cleanup_checks.py` feeds `check_prerequisites` and `rebuild_public` synthetic inventories, through a recording fake connection, for AC-39 to AC-42.

**What the clean-up never does:**
- `TRUNCATE`;
- `CREATE`, `DROP` or `ALTER EXTENSION`;
- create, alter or grant roles;
- change database settings;
- disable a trigger, or set `session_replication_role`;
- create, change or delete privileges or default privileges, apart from re-applying `public`'s baseline owner and ACL in step 5;
- drop anything when a check has failed.

**Future extensions (pgvector):** if the application ever needs pgvector, the migration that needs it must run `CREATE EXTENSION IF NOT EXISTS vector`. The extension is then added to `REQUIRED_EXTENSIONS`, with a usability check (`SELECT '[1,2,3]'::vector`), and the rule against extensions in `public` is reviewed then. Installing it in its own schema instead, so that dropping `public` can't touch it, is the alternative. Either option is a separate change needing approval. **No extension is installed in 3.8.**

### Why this is safe, and the alternatives
- **Safe:** `DROP SCHEMA` is DDL. It fires no row or TRUNCATE trigger, so the audit protection is not relaxed for tests (AC-18). Identity sequences restart, as `RESTART IDENTITY` did. The module fixture `pg_engine` keeps its safety checks and engine, and no longer builds the schema itself.
- **Rejected:**
  - rolling back one transaction per test can't isolate the threaded and child-process tests, which commit on separate connections;
  - deleting rows can't remove events (refused by design), and existing tests read whole tables they assume are empty;
  - disabling triggers is ruled out;
  - dropping only the application's tables by name would keep `public` and its extensions, but objects a test left behind would survive between tests, and the list would have to be kept up to date by hand.
- **Cost (measured on today's suite):** about +2.3 s per PostgreSQL test, or roughly +3 minutes over the 63 s baseline. The verification queries add only milliseconds. The cost will be re-measured and reported (AC-29). A faster method would need approval.

## 5. Orphan count and checksum (D4, R4-1)
**Purpose:** prove that the migration leaves every orphaned approval exactly as it was, **every field including `approved_content`**, without ever revealing that content.

**Encoding (canonical and length-prefixed):**
- **Columns,** in this fixed order, which covers every column of the table (AC-31):
  1. `id`
  2. `application_id`
  3. `actor_user_id`
  4. `application_id_snapshot`
  5. `actor_user_id_snapshot`
  6. `content_version`
  7. `approved_content`
  8. `content_hash`
  9. `approved_at`
- **Text form of each value:**
  - integers in their standard decimal text;
  - `content_hash` as stored;
  - `approved_at` as UTC text with microseconds (`YYYY-MM-DDTHH24:MI:SS.US`), so the session time zone can't change the result;
  - **`approved_content` as `approved_content::text`.** The column is `JSONB` on PostgreSQL, which stores a parsed, normalised value; its text output is the canonical, deterministic form of the stored value. Any change to the stored content changes this text. Two writings of the same JSON (key order, spacing) are the same stored value, so they correctly give the same checksum.
- **Field encoding,** with a NULL kept distinct from any value:
  - NULL: the byte `N`;
  - otherwise: the byte `S`, the UTF-8 byte length in decimal, `:`, then the UTF-8 bytes.

  Each field is therefore self-delimiting, so no value can imitate a separator.
- **Rows:** each row is its nine field encodings, concatenated. Rows are concatenated **in `id` order** (the primary key, so the order is unique).
- **Checksum:** the SHA-256 of the resulting bytes, as 64 hex characters. With no rows, it is `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`.

**Exact SQL** (generated from the column list, the same text the migration will use; validated read-only):
```sql
SELECT count(*) AS orphaned_approvals,
  encode(sha256(coalesce(string_agg(
       CASE WHEN a.id::text IS NULL THEN '\x4e'::bytea ELSE '\x53'::bytea || convert_to(octet_length(convert_to(a.id::text, 'UTF8'))::text || ':', 'UTF8') || convert_to(a.id::text, 'UTF8') END
    || CASE WHEN a.application_id::text IS NULL THEN '\x4e'::bytea ELSE '\x53'::bytea || convert_to(octet_length(convert_to(a.application_id::text, 'UTF8'))::text || ':', 'UTF8') || convert_to(a.application_id::text, 'UTF8') END
    || CASE WHEN a.actor_user_id::text IS NULL THEN '\x4e'::bytea ELSE '\x53'::bytea || convert_to(octet_length(convert_to(a.actor_user_id::text, 'UTF8'))::text || ':', 'UTF8') || convert_to(a.actor_user_id::text, 'UTF8') END
    || CASE WHEN a.application_id_snapshot::text IS NULL THEN '\x4e'::bytea ELSE '\x53'::bytea || convert_to(octet_length(convert_to(a.application_id_snapshot::text, 'UTF8'))::text || ':', 'UTF8') || convert_to(a.application_id_snapshot::text, 'UTF8') END
    || CASE WHEN a.actor_user_id_snapshot::text IS NULL THEN '\x4e'::bytea ELSE '\x53'::bytea || convert_to(octet_length(convert_to(a.actor_user_id_snapshot::text, 'UTF8'))::text || ':', 'UTF8') || convert_to(a.actor_user_id_snapshot::text, 'UTF8') END
    || CASE WHEN a.content_version::text IS NULL THEN '\x4e'::bytea ELSE '\x53'::bytea || convert_to(octet_length(convert_to(a.content_version::text, 'UTF8'))::text || ':', 'UTF8') || convert_to(a.content_version::text, 'UTF8') END
    || CASE WHEN a.approved_content::text IS NULL THEN '\x4e'::bytea ELSE '\x53'::bytea || convert_to(octet_length(convert_to(a.approved_content::text, 'UTF8'))::text || ':', 'UTF8') || convert_to(a.approved_content::text, 'UTF8') END
    || CASE WHEN a.content_hash IS NULL THEN '\x4e'::bytea ELSE '\x53'::bytea || convert_to(octet_length(convert_to(a.content_hash, 'UTF8'))::text || ':', 'UTF8') || convert_to(a.content_hash, 'UTF8') END
    || CASE WHEN to_char(a.approved_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US') IS NULL THEN '\x4e'::bytea ELSE '\x53'::bytea || convert_to(octet_length(convert_to(to_char(a.approved_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US'), 'UTF8'))::text || ':', 'UTF8') || convert_to(to_char(a.approved_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US'), 'UTF8') END,
  ''::bytea ORDER BY a.id), ''::bytea)), 'hex') AS checksum_sha256
FROM public.job_application_approvals AS a
WHERE a.application_id IS NULL
```
In the migration, `public.` is replaced by the validated schema name (§6 step 2).

**Validation already done** (read-only, `careeros_rebuild_test`, synthetic rows supplied inside the query, so no table was written): **15/15 checks passed.** They showed that:
- a change to each of the nine columns, one at a time, changes the checksum, **including a one-character change inside `approved_content`**;
- moving characters between adjacent text fields changes it;
- NULL differs from a value;
- different sets of rows differ;
- the same JSON with its keys in another order gives the same checksum;
- no rows gives the empty-input hash;
- the real query runs on the migrated test schema (count 0).

**Logging rule (AC-32):**
- the migration logs, and puts in any error, **only** the count and the checksum, before and after;
- it never logs, prints or puts in an exception any column value, in particular `approved_content`;
- the tests compare row values in memory and never print them.

**Why the earlier version was replaced:** revision 3 excluded `approved_content` and relied on `content_hash` standing for it. That would have missed a direct change to the content that left `content_hash` untouched. It also joined fields with `|` instead of length prefixes. The development-database check of 2026-12-16 used the earlier definition, but the table doesn't exist there, so no checksum was computed and that result stands.

**Retention and purge policy** (in `docs/data-retention.md`):
- legacy orphaned approvals are kept indefinitely and are immutable;
- a purge is a future, separately authorised task, run by the owner role in one transaction that:
  1. disables the guard on that table only;
  2. deletes the named rows;
  3. re-enables the guard;
  4. records what was removed and on whose authority.
- No purge tool is built in 3.8.

## 6. Exact migration operations
New revision `<rev>_audit_integrity.py`, `down_revision = "e7a99196dc73"`, PostgreSQL only. Everything runs in Alembic's single transaction.

**`upgrade()`:**
1. **Dialect:** if it isn't PostgreSQL, raise (AC-25).
2. **Schema:** `schema = SELECT current_schema()`. It must match `^[a-z_][a-z0-9_]*$`, or the migration raises.
3. **Locks (R5-1), before anything is read:**
   ```sql
   SET LOCAL lock_timeout = '5s';
   LOCK TABLE <schema>.job_descriptions, <schema>.job_applications,
              <schema>.job_application_approvals, <schema>.job_application_events
     IN ACCESS EXCLUSIVE MODE;
   ```
4. **Orphan baseline:** count and checksum, using the §5 SQL with the validated schema name. Log **only** these two values (AC-32).
5. **Constraint names:** look up the two foreign keys by column (`job_application_approvals.application_id` and `job_applications.job_description_id`). Each must exist exactly once, or the migration raises. Expected names: `job_application_approvals_application_id_fkey` and `job_applications_job_description_id_fkey`.
6. **Approvals foreign key:**
   ```python
   op.drop_constraint(<a_fk>, "job_application_approvals", type_="foreignkey")
   op.create_foreign_key(<a_fk>, "job_application_approvals", "job_applications",
                         ["application_id"], ["id"], ondelete="CASCADE")
   ```
7. **Applications foreign key:**
   ```python
   op.drop_constraint(<j_fk>, "job_applications", type_="foreignkey")
   op.create_foreign_key(<j_fk>, "job_applications", "job_descriptions",
                         ["job_description_id"], ["id"], ondelete="RESTRICT")
   ```
8. **Approval guard:** `CREATE FUNCTION guard_job_application_approvals() RETURNS trigger LANGUAGE plpgsql SET search_path = <schema>, pg_temp AS $$ … $$`, with the body exactly as tested (experiment report §1), then:
   ```sql
   CREATE TRIGGER guard_job_application_approvals BEFORE UPDATE OR DELETE ON job_application_approvals
     FOR EACH ROW EXECUTE FUNCTION guard_job_application_approvals();
   ```
9. **Event guard:** the same for `guard_job_application_events()`, with the body exactly as tested, and its trigger `guard_job_application_events`.
10. **TRUNCATE guard:**
   ```sql
   CREATE FUNCTION refuse_audit_truncate() RETURNS trigger LANGUAGE plpgsql
     SET search_path = <schema>, pg_temp AS $$ BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END $$;
   CREATE TRIGGER guard_truncate_job_application_approvals BEFORE TRUNCATE ON job_application_approvals
     FOR EACH STATEMENT EXECUTE FUNCTION refuse_audit_truncate();
   CREATE TRIGGER guard_truncate_job_application_events BEFORE TRUNCATE ON job_application_events
     FOR EACH STATEMENT EXECUTE FUNCTION refuse_audit_truncate();
   ```
11. **Orphan check:** recompute the count and checksum, still under the step 3 locks. If either differs from step 4, raise an error whose message holds only the two counts and two checksums. The whole migration then rolls back (AC-21).

The baseline and the check are two small functions in the migration module. AC-21 (b) and (c) need a hook between them, so the test monkeypatches the step-5 lookup to also alter one orphan. AC-37 uses the same hook to pause. No hook exists in the code that runs in production.

**`downgrade()`:**
1. Drop the four triggers and the three functions (`IF EXISTS`).
2. Restore `job_applications.job_description_id` to `ON DELETE CASCADE`.
3. Restore `job_application_approvals.application_id` to `ON DELETE SET NULL`.
4. No row is deleted or rewritten.

**Locks (R5-1):**
- **Mode and tables:** `ACCESS EXCLUSIVE` on `job_descriptions`, `job_applications`, `job_application_approvals` and `job_application_events`. They are taken in that order, parents before children, in one `LOCK TABLE` statement at step 3, before the baseline.
- **Why these tables:**
  - the four are the tables the migration changes: two foreign keys are recreated (the job key also refers to `job_descriptions`), and triggers are created on the two audit tables;
  - locking them first means no other transaction can change an approval, or create a new orphan by deleting an application, between the baseline (step 4) and the post-check (step 11);
  - deleting a candidate, CV or user can reach these tables only through cascades, which need row locks on them, so those deletions wait too;
  - `users`, `candidates` and `cv_documents` aren't locked by the migration.
- **Why `ACCESS EXCLUSIVE` from the start:** it is at least as strong as any lock the later DDL takes on these tables. So the migration never has to upgrade a lock part-way through, which could deadlock against application traffic.
- **How long:** PostgreSQL holds the locks until the transaction ends. Alembic runs the whole `upgrade` in **one** transaction (`env.py`, no `transaction_per_migration`), so if several revisions are applied together, the locks last until the end of the last one. The work under the locks is foreign-key validation and DDL: milliseconds to seconds at current table sizes.
- **`lock_timeout = '5s'`:** a waiting `ACCESS EXCLUSIVE` request also blocks every new request queued behind it. The timeout stops the migration from waiting long behind an open transaction while application traffic piles up behind it. On timeout the migration fails and rolls back, changing nothing (AC-38), and it can be re-run.
- **Impact on concurrent application requests,** while the locks are held:
  - **every** query on the four tables waits, including plain reads. That covers the jobs list and detail, the application list, detail, generation, editing, approval and withdrawal, and the recovery worker's processing of applications;
  - requests that use only other tables, such as sign-in, token refresh, profiles, candidates and CVs, aren't blocked, unless they delete a candidate, CV or user (whose cascades reach the locked tables);
  - waiting requests resume when the migration commits or rolls back. Requests can time out if their own time limits are shorter than the wait.
- **Operational rule** (recorded in `docs/deployment-database-roles.md`): run the migration in a maintenance window, with the application and recovery worker stopped, or at least idle. This was already advisable for the foreign-key changes.

**`migrations/env.py`** (approved 2026-12-15): an optional `ALEMBIC_DATABASE_URL`, used instead of `DATABASE_URL` only when set. A connection passed in by a test still takes priority, so tests can't be redirected. It is declared in `app/core/config.py` as `ALEMBIC_DATABASE_URL: str | None = None`. No environment file is changed.

## 7. Database role separation and its limitations (D5)
**What the triggers guarantee:**
- **Held against:** a role that is **neither the table owner nor a superuser**. They refuse every direct UPDATE, DELETE and TRUNCATE except the permitted NULL-ing and the cascade.
- **Not held against an owner:** `ALTER TABLE … DISABLE TRIGGER` (demonstrated).
- **Not held against a superuser:** that, plus `session_replication_role`.
- **Today's `careeros_rebuild` role is both,** so until the roles are separated the triggers protect against application bugs and mistaken SQL, **not** against someone holding these credentials.

**Intended separation (documented only; no role, credential or setting is created or changed):**
- **Owner/migration role:** owns the schema, tables, functions and triggers. Runs Alembic, through `ALEMBIC_DATABASE_URL`. Never used by the running application.
- **Restricted application role:**
  - `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`; owns nothing;
  - `USAGE` on the schema;
  - `SELECT, INSERT, UPDATE, DELETE` on ordinary tables;
  - **only `SELECT, INSERT` on `job_application_approvals` and `job_application_events`**;
  - `USAGE, SELECT` on sequences;
  - **never `TRUNCATE`, `TRIGGER` or `REFERENCES`** on any table;
  - `ALTER DEFAULT PRIVILEGES` so new tables follow the same rules.

**Limitations:**
- **Cascades under a restricted role are untested here.** Foreign-key cascades run with the table owner's rights, which is documented PostgreSQL behaviour, so the application role needs no `UPDATE` or `DELETE` on the audit tables. Creating a role is out of scope, so the roles document gives the check to run when the roles are created.
- **INSERT stays unrestricted** for roles allowed to insert, so made-up approvals or events could be added. That is outside this phase.
- **The separation protects nothing until it is deployed.**

## 8. Files expected to change
| File | Change |
|---|---|
| `backend/migrations/versions/<rev>_audit_integrity.py` | **new**: §6 |
| `backend/migrations/env.py` | optional `ALEMBIC_DATABASE_URL` |
| `backend/app/core/config.py` | add `ALEMBIC_DATABASE_URL: str \| None = None` (an additive field; no Phase 3.7 setting changed) |
| `backend/app/models/job_application_approval.py` | `application_id` foreign key `ondelete="CASCADE"`; docstring |
| `backend/app/models/job_application.py` | `job_description_id` foreign key `ondelete="RESTRICT"` |
| `backend/app/models/audit_guards.py` | **new**: SQLite trigger DDL generated from the two tables' columns; `after_create` listeners (SQLite only) |
| `backend/app/models/__init__.py` | import `audit_guards` so the listeners are always registered |
| `backend/tests/test_processing_postgres.py` | `pg` fixture: calls `tests/pg_cleanup.py` for the per-test rebuild; no TRUNCATE; `pg_engine` no longer builds the schema itself |
| `backend/tests/pg_cleanup.py` | **new** (R5): `read_inventory`, `check_prerequisites` (pure) and `rebuild_public`, holding the baseline, the fail-closed checks (AC-35, AC-39 to AC-41), the `public` owner and ACL restoration, and the post-rebuild verification (§4) |
| `backend/tests/test_pg_cleanup_checks.py` | **new** (R5): synthetic-inventory tests for AC-35 and AC-39 to AC-42; no database, so they run in the ordinary suite |
| `backend/tests/test_job_applications_postgres.py` | the candidate-deletion test (line 297) also asserts that approvals are deleted |
| `backend/tests/test_audit_integrity.py` | **new**: SQLite tests |
| `backend/tests/test_audit_integrity_postgres.py` | **new**: PostgreSQL tests, including the checksum, clean-up and locking tests (AC-31 to AC-38) |
| `docs/data-retention.md` | **new** (AC-26) |
| `docs/deployment-database-roles.md` | **new** (AC-27), plus the migration's lock impact and maintenance-window rule (R5-1) |

**Not changed:** frontend; Phase 3.7 and Phase 3.9 logic; `.env`, `backend/.env`, `frontend/.env.local`, `.env.example`; `.claude/`; dependencies.

## 9. Test strategy
- **SQLite** (`test_audit_integrity.py`; foreign keys off, as in the suite): AC-9 to AC-13 and AC-15, plus the full existing suite for regressions in the approval, editing, withdrawal, generation, recovery and interruption flows (AC-28).
- **PostgreSQL** (`test_audit_integrity_postgres.py`, migrated schema):
  - AC-1 to AC-14 and AC-16;
  - AC-19 to AC-25, through real downgrades and upgrades with Alembic;
  - fixtures built as in the experiment (two approvals, one current; two events; a match; an unrelated control application), with full before-and-after row comparison;
  - a clean-up capture test for AC-17;
  - **checksum (AC-31):** the column list equals the model; per-column sensitivity on inserted orphans; adjacent-field, NULL and row-set cases; key-order invariance;
  - **no content in logs (AC-32):** Alembic log and exception capture during AC-19 and AC-21;
  - **prerequisites (AC-33 to AC-35):**
    - the baseline is compared after every rebuild by the fixture itself;
    - a test runs three rebuilds in a row and checks `plpgsql` usability (a `DO` block, and a guard trigger refusing an update), `vector` availability, the `public` owner and ACL, and the extension inventory;
    - a statement-capture check that no `EXTENSION`, role or setting statement is issued;
    - a unit test of the check that refuses an extension installed in `public`, using a synthetic inventory;
  - **locking (AC-36 to AC-38):**
    - `pg_locks` checked inside the migration at the baseline and at the post-check;
    - a second connection refused during the pause, for a delete, insert, update and read;
    - a lock-timeout failure that rolls back completely.
- **Clean-up checks without a database** (`test_pg_cleanup_checks.py`, part of the ordinary SQLite suite run):
  - AC-35 and AC-39 to AC-42, each refusal with a synthetic inventory and a recording fake connection;
  - one accepted control inventory;
  - each asserts that no destructive statement was recorded.
- **Runs, in order:**
  1. the focused new tests;
  2. the full SQLite suite;
  3. the guarded PostgreSQL suite with the guard log (database name, host, port and `current_database()` before each destructive statement);
  4. the PostgreSQL suite 3 more times (AC-29).
- **Frontend:** untouched, so frontend checks are skipped, and the report says so.

## 10. Rollback strategy
- **Code:** nothing is committed without approval. Reverting means discarding the files listed in §8.
- **Schema:** `alembic downgrade e7a99196dc73` removes the triggers and functions and restores `SET NULL` and `CASCADE`, without touching rows (AC-22).
- **Data:** approvals deleted by a cascade while 3.8 is live can't be restored by a downgrade. That is the approved retention behaviour (D1). Events keep `application_id_snapshot`.
- **A failed upgrade** rolls back completely in one transaction, including after the orphan check (AC-21) or a lock timeout (AC-38). The locks are released at rollback.
- **A refused clean-up** drops nothing, so there is nothing to roll back. The test run stops with the refusal message (AC-39 to AC-42).
- **Development database:** not migrated in this phase.

## 11. Remaining risks
1. **Test runtime:** the per-test rebuild adds about 3 minutes to the opt-in PostgreSQL suite. The verification queries add milliseconds.
2. **Restricted-role cascades:** documented PostgreSQL behaviour, untested here (§7).
3. **Writable-CTE variants:** those that end in the same state as a cascade weren't tested. That outcome is the permitted state anyway.
4. **INSERT stays unrestricted** (§7).
5. **Guarantees against privileged roles** depend on role separation, which is documentation-only in this phase (§7).
6. **Dropping an extension installed in `public`** (documented PostgreSQL behaviour) is not reproduced here, because doing so would install an extension. The clean-up refuses to run in that situation instead (AC-35).
7. **The test database's `public` schema** already differs from a fresh PostgreSQL 16 default: it has been recreated by the existing fixture, so it is owned by `careeros_rebuild` with default privileges. The clean-up preserves whatever the baseline is and doesn't "repair" it.
8. **The migration blocks the four tables** for its duration, reads included (R5-1). It is short at current sizes. The mitigations are a maintenance window and the 5 s lock timeout. A production-sized timing is outside this phase.
9. **The dependency check is fail-closed**, so an unusual but harmless object outside `public` (for example, another developer's temporary view) makes the clean-up refuse until it is removed by hand. That is intended. The clean-up never removes such objects itself.
10. **The refusal paths are tested only with synthetic inventories**, as requested. No real schema, publication or default privilege is created to exercise them end to end. The check queries themselves were run read-only against the real catalogue (§1).
