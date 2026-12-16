# Phase 3.8 completion report: approval and audit integrity

- **Date:** 2026-12-16
- **Plan:** `docs/phase-3.8/phase-3.8-implementation-plan.md`, Revision 5. SHA-256 `cada4ef8902e83e08a0308be7bd2ed9eba0f5f2526a4787892eac0ee4945cc7e`, re-checked unchanged today.
- **Status:** implementation finished and verified; **awaiting independent review**.
- **Git:** nothing is staged or committed. Branch `rebuild-v2`, HEAD `7856439`.

## 1. Milestone summary

| Milestone | What was done |
|---|---|
| **1. TRUNCATE-free test clean-up** | `backend/tests/pg_cleanup.py`. Before each PostgreSQL test it runs fail-closed checks, then `DROP SCHEMA public CASCADE`, `CREATE SCHEMA public`, restores the owner and ACL, and runs `alembic upgrade head`. Afterwards it verifies the prerequisites baseline and the guard objects. The `pg`/`pg_engine` fixtures use it. |
| **Approved Phase 3.7 adjustment** | Option (b): `test_migration_head_is_the_family_revision` now checks that `e7a99196dc73` is in the applied history. |
| **2. Migration, models, guards** | Migration `3f8a1c2d9b47`: locks, orphan baseline, foreign-key changes, PostgreSQL guard functions and triggers, post-check. Model foreign keys updated. SQLite triggers (`app/models/audit_guards.py`). `ALEMBIC_DATABASE_URL` setting. |
| **3. Audit integrity tests** | SQLite: 32 tests. PostgreSQL: 54 new tests covering deletion behaviour, immutability, bypasses, TRUNCATE, legacy orphans, forced rollbacks, the checksum, migration quality and locking. The existing candidate-deletion test now also asserts approvals are deleted. |
| **4. Documentation** | `docs/data-retention.md` and `docs/deployment-database-roles.md`. |
| **5. Final verification** | Full SQLite suite; full guarded PostgreSQL suite plus 3 repeats; a targeted run for orphan and migration evidence; frontend type-check, lint and build; Git and protected-file checks. |

## 2. Files

**Created (untracked):**
- `backend/migrations/versions/3f8a1c2d9b47_audit_integrity.py`
- `backend/app/models/audit_guards.py`
- `backend/tests/pg_cleanup.py`
- `backend/tests/test_pg_cleanup_checks.py` (19 tests, no database)
- `backend/tests/test_audit_integrity.py` (32 SQLite tests)
- `backend/tests/test_audit_integrity_postgres.py` (56 PostgreSQL tests: 2 from Milestone 1, 54 from Milestone 3)
- `docs/data-retention.md`
- `docs/deployment-database-roles.md`
- `docs/phase-3.8/phase-3.8-completion-report.md` (this file)
- `docs/phase-3.8/evidence/` (see §10)

**Modified:**

| File | Change |
|---|---|
| `backend/app/models/job_application_approval.py` | `application_id` `ondelete="CASCADE"` (was SET NULL); docstring |
| `backend/app/models/job_application.py` | `job_description_id` `ondelete="RESTRICT"` (was CASCADE) |
| `backend/app/models/__init__.py` | imports `audit_guards` |
| `backend/app/core/config.py` | `ALEMBIC_DATABASE_URL: str \| None` (default None, `repr=False`) |
| `backend/migrations/env.py` | uses `ALEMBIC_DATABASE_URL or DATABASE_URL` |
| `backend/tests/test_processing_postgres.py` | fixtures rebuild through `pg_cleanup`; TRUNCATE removed |
| `backend/tests/test_job_applications_postgres.py` | candidate-deletion test also adds an approval and asserts it is deleted |
| `backend/tests/test_refresh_families_postgres.py` | approved option (b) assertion only |

**How this list was checked.** A SHA-256 snapshot of all 67 files that were already changed or untracked was taken after Milestone 1, before the Phase 3.7 adjustment. Comparing it with the working tree now accounts for every file:
- **Snapshot files that changed:** only the Milestone 2/3 files above (`config.py`, `models/__init__.py`, `job_application.py`, `test_job_applications_postgres.py`) and the Phase 3.8 test files.
- **Files outside the snapshot:** only the new Phase 3.8 files, the approved `test_refresh_families_postgres.py`, and `job_application_approval.py` and `migrations/env.py`. Those two were clean in Git before Phase 3.8, so their whole Git diff (16 and 6 lines) is Phase 3.8.

All other snapshot files are byte-identical, including the Phase 3.7/3.9 code and the Revision 5 plan.

## 3. Test commands and results

The guarded runner (`docs/phase-3.8/evidence/tools/run_pg_p38.py.txt`):
- builds `TEST_DATABASE_URL` for `careeros_rebuild_test` and refuses anything other than `127.0.0.1:5436`;
- loads `p38_guard`, which checks the live connection before every DROP, TRUNCATE, ALTER, DELETE, CREATE, GRANT, REVOKE or LOCK, logs each one, and exits with 97 on a mismatch;
- afterwards prints the revision and the differences between the models and the schema.

**Final PostgreSQL runs**, from `backend/`:

```
P38_HEAD=3f8a1c2d9b47 .venv/Scripts/python.exe <scratchpad>/run_pg_p38.py tests -q
```

| Run | Result | Duration | Guard log | Ending state |
|---|---|---|---|---|
| 1 (AC-29 run) | **135 passed**, 0 failed, 0 errors, 0 skipped (1,315 SQLite-only tests deselected) | 210.42 s | 16,792 statements, all `careeros_rebuild_test`@127.0.0.1:5436, **0 refused** | revision `3f8a1c2d9b47` = head, model/schema differences **0**, exit 0 |
| 2 (repeat 1) | **135 passed** | 214.01 s | 16,792, 0 refused, one identity | same, exit 0 |
| 3 (repeat 2) | **135 passed** | 222.86 s | 16,792, 0 refused, one identity | same, exit 0 |
| 4 (repeat 3) | **135 passed** | 224.52 s | 16,792, 0 refused, one identity | same, exit 0 |

- **Intermittent failures:** none. No test was re-run selectively.
- **Runtime:** against the 63 s baseline (81 tests), about 3.4 times longer. The cause is the per-test schema rebuild (138 `DROP SCHEMA public` per run) and the migration round trips.
- **TRUNCATE in the guard log:** 6 per run. These are the AC-16 tests deliberately attempting TRUNCATE; all were refused by the database. No fixture issues TRUNCATE (AC-17).

**Targeted orphan and migration evidence run:**

```
P38_HEAD=3f8a1c2d9b47 .venv/Scripts/python.exe <scratchpad>/run_pg_p38.py \
  tests/test_audit_integrity_postgres.py::test_upgrade_preserves_legacy_orphans_exactly \
  ...::test_a_changed_orphan_makes_the_migration_roll_back \
  ...::test_locks_are_held_from_the_baseline_to_the_post_check \
  ...::test_the_baseline_is_stable_while_the_migration_runs \
  ...::test_a_conflicting_lock_makes_the_migration_time_out_and_roll_back \
  ...::test_upgrade_downgrade_upgrade_on_a_populated_schema \
  -v -o log_cli=true --log-cli-level=INFO
```

Result: **8 passed** in 24.18 s. Guard: 1,358 statements, 0 refused. It ended at head with 0 differences.

**Full SQLite/backend suite:**

```
env -u TEST_DATABASE_URL .venv/Scripts/python.exe -m pytest -p no:cacheprovider -q tests
```

Result: **1,315 passed, 135 skipped**, 0 failed, 112.85 s.
- Before Phase 3.8 the suite was 1,264 passed and 81 skipped.
- 1,264 + 19 synthetic clean-up tests + 32 SQLite audit tests = 1,315 passed.
- The 135 skipped are the PostgreSQL tests (81 existing + 54 new), which run only with `TEST_DATABASE_URL`.

**Frontend** (from `frontend/`; no frontend file was changed in Phase 3.8):

| Command | Result |
|---|---|
| `npx tsc -b` | exit 0 |
| `npx eslint .` | exit 0 |
| `npm run build` | built; `dist/` is ignored by Git |

**Failures during implementation, all corrected and not hidden:**
1. Milestone 1: the no-TRUNCATE test's role pattern matched a `role` column in `CREATE TABLE`. It was narrowed to `^(CREATE|ALTER|DROP) (ROLE|USER|GROUP)`.
2. First Milestone 3 module run, with `-x -p no:logging`: 39 passed, then **1 error**, `fixture 'caplog' not found`. My `-p no:logging` flag disables pytest's log capture. It was re-run without the flag.
3. That run and the following one (54 passed) **left the test database at `e7a99196dc73`, with 4 model/schema differences**. Several tests end below head on purpose. I added a module teardown fixture that rebuilds the schema afterwards. Every later run ends at head with 0 differences.

## 4. Database identity and guard evidence

- **Every PostgreSQL operation was run against** `careeros_rebuild_test` at 127.0.0.1:5436 (the runner prints the URL with the password masked).
- **Guard logs:** each entry records `dbname=careeros_rebuild_test host=127.0.0.1 port=5436 current_database()=careeros_rebuild_test`. Across the four final runs and the evidence run there are 68,526 entries, all with that single identity, and 0 refused.
- **Before and after each run:** `current_database=careeros_rebuild_test`.
- **Untouched:**
  - `careeros_rebuild_dev` was not accessed during implementation. Its single approved read-only query was on 2026-12-16, before Revision 5: revision `b5d18e6c3a90`, no approvals table, so 0 orphans.
  - The original project (`flextech-careeros`), its database (port 5435) and its container were never accessed.

## 5. Alembic upgrade and downgrade evidence

- **`test_upgrade_downgrade_upgrade_on_a_populated_schema`:** upgrade, downgrade to `e7a99196dc73`, upgrade again, on a populated schema.
  - At head the foreign keys are approvals→applications `c` (CASCADE) and applications→jobs `r` (RESTRICT), and all 3 functions and 4 triggers are present.
  - After the downgrade they are `n` (SET NULL) and `c` (CASCADE), with no guard objects.
  - Rows of 6 tables are identical after each step.
- **The migration log** shows `Running downgrade 3f8a1c2d9b47 -> e7a99196dc73` and `Running upgrade e7a99196dc73 -> 3f8a1c2d9b47` (`evidence/orphan-and-migration-evidence.txt`).
- **Every test rebuild** runs the full chain up to `3f8a1c2d9b47`: 138 times per run, 4 runs.
- **After all runs:** revision `3f8a1c2d9b47`, which is head; `compare_metadata` reports 0 differences (also tested, AC-24).

**Orphan count and checksum lines**, copied from the migration's own log in the evidence run:

| Test | before | after | Outcome |
|---|---|---|---|
| AC-19: legacy orphans preserved | `count=2 checksum=d8cba44c…2d1b` | `count=2 checksum=d8cba44c…2d1b` | identical; upgrade committed |
| AC-21(a): extra orphan inserted by the hook | `count=2 checksum=12b98968…c5b5` | `count=3 checksum=3a936b8a…c8a8` | `OrphanCheckFailed`; rolled back to `e7a99196dc73` |
| AC-21(b): only `approved_content` changed | `count=2 checksum=0ed98cdd…aa0b` | `count=2 checksum=07c1a242…87a2` | `OrphanCheckFailed`; rolled back |
| AC-21(c): only `approved_at` changed | `count=2 checksum=65d0cd81…eef6` | `count=2 checksum=c79770d1…d8a5` | `OrphanCheckFailed`; rolled back |
| AC-36: locks held | `count=2 checksum=c018b1b8…c493` | identical | committed |
| AC-37: baseline stable under concurrent attempts | `count=2 checksum=35a410db…02acb` | identical | committed |
| AC-38: conflicting lock | no baseline line; it failed at `LOCK TABLE` | — | `55P03`; rolled back |

The full 64-character values are in the evidence file. Checksums differ between tests because each test builds new synthetic rows with new ids. The synthetic marker string `P38-SYNTHETIC-MARKER-7f3c` appears in **no** evidence file (checked with grep).

## 6. Acceptance criteria

PG = `test_audit_integrity_postgres.py`; SQ = `test_audit_integrity.py`; CL = `test_pg_cleanup_checks.py`. Every test named passed in all four final PostgreSQL runs or in the SQLite run.

| AC | Status | Evidence |
|---|---|---|
| AC-1 | **Passed** | PG `test_deletion_behaviour[AC-1/AC-2…]`: both approvals deleted, including the current one; no error |
| AC-2 | **Passed** | Same test: events kept; `application_id` NULL; snapshot equals the old id; every other column compared and unchanged |
| AC-3 | **Passed** | `test_deletion_behaviour[AC-3…]`: CV, application, match and approvals gone; events kept (both cascade routes exist in the data) |
| AC-4 | **Passed** | `test_deletion_behaviour[AC-4…]`: candidate kept |
| AC-5 | **Passed** | `test_deleting_a_job_with_applications_is_refused` (`23503`, nothing changed); `test_deleting_a_job_without_applications_deletes_its_matches` |
| AC-6 | **Passed** | `test_deletion_behaviour[AC-6…]`: actor NULL on approvals and events; `candidates.user_id` NULL; everything else unchanged |
| AC-7 | **Passed** | `test_deleting_a_user_who_requested_candidate_access_is_refused` (`23503`, nothing changed) |
| AC-8 | **Passed** | Every deletion test compares the control application's rows (`ctrl_*`) unchanged |
| AC-9 | **Passed** | PG `test_update_of_each_column_is_refused` (parametrized over the model's columns of both tables); SQ per-column tests |
| AC-10 | **Passed** | PG `test_no_op_updates_are_refused`; SQ |
| AC-11 | **Passed** | PG `test_direct_deletes_are_refused` (normal approval and orphan); SQ |
| AC-12 | **Passed** | Same, including DELETE without WHERE; SQ |
| AC-13 | **Passed** | PG `test_nulling_references_is_permitted_only_once_the_row_is_deleted`; SQ NULL-ing tests |
| AC-14 | **Passed** | PG `test_bypass_attempts_are_refused`: nested trigger delete, writable CTE, same-transaction edits for both an application and a user |
| AC-15 | **Passed** | SQ stored-trigger-SQL test |
| AC-16 | **Passed** | PG `test_truncate_is_refused`, 5 statements; rows unchanged. Plain `TRUNCATE job_application_approvals` is refused by PostgreSQL itself with `0A000` (the table is referenced by a foreign key) before the trigger is reached; the other four by the guard ("is append-only") |
| AC-17 | **Passed** | PG `test_cleanup_never_truncates_and_starts_from_a_fresh_schema`; 0 fixture TRUNCATEs in the guard logs |
| AC-18 | **Passed** | Statement capture (no DISABLE/ENABLE TRIGGER, no `session_replication_role`); PG `test_guards_are_enabled_and_fire_after_every_rebuild` (`tgenabled='O'`, role `origin`) |
| AC-19 | **Passed** | PG `test_upgrade_preserves_legacy_orphans_exactly`: 2 orphans with marker, `\|`, newline and non-ASCII text; count and checksum identical; every approval row equal including `approved_content::text`; compared in memory only |
| AC-20 | **Passed** | PG `test_legacy_orphans_are_immutable_after_upgrade` |
| AC-21 | **Passed** | PG `test_a_changed_orphan_makes_the_migration_roll_back[count\|approved_content\|approved_at]`: checksum error (not a guard error); revision `e7a99196dc73`; all approvals exact; no guard objects |
| AC-22 | **Passed** | PG `test_upgrade_downgrade_upgrade_on_a_populated_schema` |
| AC-23 | **Passed** | PG `test_guard_functions_pin_their_search_path` |
| AC-24 | **Passed** | PG `test_models_match_the_migrated_schema`; runner reports 0 differences after every run |
| AC-25 | **Passed** | PG `test_migration_refuses_other_dialects`; `test_migration_refuses_unless_the_foreign_key_exists_exactly_once` |
| AC-26 | **Passed** | `docs/data-retention.md`: deletion table, approvals deleted with the application, events kept indefinitely, legacy orphans with the purge procedure, erasure gap. Review by reading |
| AC-27 | **Passed** | `docs/deployment-database-roles.md`: two roles with deployment SQL (not run), SELECT/INSERT only, never TRUNCATE/TRIGGER/REFERENCES, owner/superuser limit, today's role is both, cascade check to run. Review by reading |
| AC-28 | **Passed** | 1,315 passed, 135 skipped, 0 failed |
| AC-29 | **Passed** | §3: run 1 plus 3 repeats, each 135 passed; guard logs; runtime reported |
| AC-30 | **Passed, with two exceptions you authorised** | Phase 3.7/3.9 logic, env files, `.claude/` and dependencies unchanged (§8). No staging, commit, push, fetch or pull. Exceptions: (1) the frontend was **built and checked** (not modified) because your final checklist required it; (2) `careeros_rebuild_dev` was queried read-only once, before implementation, with your approval |
| AC-31 | **Passed** | PG `test_checksum_columns_are_the_model_columns`; `test_checksum_detects_every_kind_of_change` (every column, NULL, adjacent-field shift, row added or removed, key-order invariance) |
| AC-32 | **Passed** | AC-19 and AC-21 tests capture the Alembic log and the exception: only `count=N checksum=<64 hex>` formats; marker absent |
| AC-33 | **Passed** | `pg_cleanup.rebuild_public` verifies the baseline, `plpgsql`, a `DO` block, head, 3 functions and 4 triggers after every rebuild; CL verification-failure tests |
| AC-34 | **Passed** | PG `test_three_rebuilds_in_a_row_preserve_the_prerequisites` (plpgsql 1.0 in `pg_catalog`, `DO` runs, vector available and not installed, owner/ACL, extensions); guard firing after each of 3 rebuilds in `test_guards_are_enabled_and_fire_after_every_rebuild` |
| AC-35 | **Passed** | Statement capture (no EXTENSION, role or settings statements); CL refusal for an extension in `public` |
| AC-36 | **Passed** | PG `test_locks_are_held_from_the_baseline_to_the_post_check` (`pg_locks`, own backend, all four granted at both points). The order comes from the single `LOCK TABLE` statement and was checked by reading the code, not by a test |
| AC-37 | **Passed** | PG `test_the_baseline_is_stable_while_the_migration_runs`: delete, insert, update and read each `55P03`; post-check matched; the application still exists |
| AC-38 | **Passed** | PG `test_a_conflicting_lock_makes_the_migration_time_out_and_roll_back`: `55P03` within the asserted bound of 4 to 15 s (exact time not recorded); rolled back; the other transaction committed |
| AC-39 | **Passed** | CL refusal for default privileges tied to `public`, before any statement; global default privileges allowed |
| AC-40 | **Passed** | CL parametrized refusals (`reporting`, `original_shape`, `pg_temp`, `temp_3`) |
| AC-41 | **Passed** | CL refusals for a temporary view, a foreign-key constraint, a publication and a cast (unrecognised kind); internal dependencies accepted |
| AC-42 | **Passed** | CL recording connection: read-only queries until every check passes; nothing issued after a refusal; messages name catalogue metadata only |

**Failed:** none. **Outstanding:** none, subject to the stated limits of AC-30, AC-36 and AC-38.

## 7. Deviations from Revision 5

1. **Test hook mechanism (AC-21, AC-36, AC-37).** The plan said to monkeypatch the step-5 lookup. Alembic reloads the migration file on every run, so a patched copy is never called. The hook is instead a test-only logging handler on the migration's own `orphaned approvals before/after` records, at the same point: after the locks and the baseline, before the foreign keys change. No production code was added for it.
2. **`pg_engine` builds the schema once**, through the same checked `rebuild_test_schema`, because some existing tests use only the engine.
3. **The clean-up's own `lock_timeout` is set after the checks pass**, so that only read-only queries come first (AC-42).
4. **The whole rebuild runs in one transaction.**
5. **A module teardown fixture** in `test_audit_integrity_postgres.py` rebuilds the schema to head after the module (see §3, failure 3).
6. **AC-16:** for plain `TRUNCATE job_application_approvals`, PostgreSQL refuses before the trigger (`0A000`). The guard message is asserted for the other four statements.
7. **Frontend checks were run** because your final checklist required them. They only read and build; nothing was modified.

## 8. Protected files and Git boundary

- **Git:** `git diff --cached` is empty (0 staged). No commit, push, fetch or pull. HEAD is still `7856439` on `rebuild-v2`. There are 62 status entries.
- **Environment files** (modification dates unchanged): `.env` 2026-12-12, `backend/.env` 2026-12-13, `frontend/.env.local` 2026-12-12, `backend/.env.example` 2026-12-15 (Phase 3.7). None were read.
- **`.claude/`:** unchanged by hash.
- **Dependencies:** `requirements*.txt`, `package.json` and `package-lock.json` unchanged in this phase.
- **Phase 3.7/3.9 production code:** unchanged. Hash comparison against the snapshot shows only the files in §2 differ.
- **Database roles, credentials and privileges:** none created or changed.
- **Clean-up prohibitions:** no TRUNCATE, trigger disabling or `session_replication_role` in the clean-up (statement capture plus guard logs).

## 9. Remaining defects and risks

1. **Guards don't hold against an owner or superuser.** Today's role `careeros_rebuild` is both, so until the roles in `deployment-database-roles.md` are deployed the guards protect against bugs and mistaken SQL, not against anyone with these credentials.
2. **Cascades under a restricted role are not tested.** This is documented PostgreSQL behaviour; the check is written in the deployment document.
3. **`careeros_rebuild_dev` is still at `b5d18e6c3a90`** (not migrated, as instructed). Upgrading it needs separate approval and a maintenance window.
4. **Runtime:** the PostgreSQL suite now takes about 3.5 minutes (baseline 63 s).
5. **The migration locks four tables**, so it must run with the application and recovery worker stopped. A downgrade can't restore approvals already deleted by a cascade.
6. **Erasure gap:** deleting a user keeps the candidate's data (documented; a policy decision).
7. **SQLite runs with foreign keys off.** Its guards model the PostgreSQL rule; real cascade behaviour is proven only on PostgreSQL.
8. **Evidence size:** `docs/phase-3.8/evidence/` is about 11 MB, mostly guard logs. Whether those go into Git is your decision.
9. **Uncommitted work:** Phase 3.7 and Phase 3.8 are both uncommitted in one working tree.

## 10. Evidence folder: `docs/phase-3.8/evidence/`

| File | Content |
|---|---|
| `final-pg-run-1.txt` … `final-pg-run-4.txt` | runner output of the four final PostgreSQL runs |
| `final-pg-guard-run-1.log` … `-4.log` | per-statement guard logs |
| `orphan-and-migration-evidence.txt` and `-guard.log` | targeted run with live migration log (§5) |
| `final-sqlite-full.txt` | full SQLite suite |
| `milestone-1-pg-full.txt`, `milestone-2-existing-pg-at-new-head.txt`, `milestone-3-audit-module-pg.txt` | milestone runs |
| `plan-r4-*.txt`, `plan-r5-cleanup-check-queries.txt` | planning-stage checks |
| `tools/*.txt` | copies of the guarded runner and guard plugins |

These contain synthetic data only, no credentials (checked with grep), and no marker string.
