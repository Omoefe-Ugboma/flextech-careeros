# Data retention: job applications, approvals and audit events

Phase 3.8 (approval and audit integrity). Applies to the PostgreSQL database from migration `3f8a1c2d9b47`. The SQLite database used by the test suite has equivalent guards (`backend/app/models/audit_guards.py`).

## What is kept, and for how long

| Record | Kept | Can the application change or delete it? |
|---|---|---|
| `job_application_events` (the audit trail) | **Indefinitely.** It survives the deletion of its application and of the acting user. | No. `UPDATE`, `DELETE` and `TRUNCATE` are refused by the database. |
| `job_application_approvals` (exact approved content) | **As long as its application exists.** It is deleted together with the application. | No. Refused as above, except the deletion that comes from deleting the application. |
| Approvals whose `application_id` was already NULL before Phase 3.8 ("legacy orphans") | **Indefinitely**, unchanged. | No. They can't be deleted at all (see below). |

The only changes the database allows to these two tables are the ones a deletion elsewhere makes through the foreign keys:
- an approval is deleted when its application no longer exists (`ON DELETE CASCADE`);
- an event's `application_id` becomes NULL when its application no longer exists;
- `actor_user_id` (on approvals and events) becomes NULL when that user no longer exists.

In each case every other column must stay exactly as it was. Each event and approval also keeps `application_id_snapshot` and `actor_user_id_snapshot`, so the original ids stay readable after the references are NULLed.

## What happens when something is deleted

No API endpoint deletes these records today. This table describes the database's foreign keys, which apply to any deletion (for example, by an administrator).

| Deleted | Its applications | Their approvals | Their events | Other effects |
|---|---|---|---|---|
| An application | deleted | **deleted** (including the current one) | **kept**, `application_id` → NULL | none |
| A candidate | deleted (directly, and through the candidate's CVs) | **deleted** | **kept**, `application_id` → NULL | the candidate's CVs and matches are deleted |
| A CV | deleted | **deleted** | **kept**, `application_id` → NULL | the CV's matches are deleted; the candidate is kept |
| A job with applications | **refused** (`ON DELETE RESTRICT`); nothing changes | | | |
| A job without applications | — | — | — | its matches are deleted |
| A user | kept | kept, `actor_user_id` → NULL | kept, `actor_user_id` → NULL | `candidates.user_id` → NULL; the candidate is kept |
| A user who requested candidate access | **refused**; nothing changes | | | |

Proven by `backend/tests/test_audit_integrity_postgres.py` (acceptance criteria AC-1 to AC-8).

## Legacy orphaned approvals

Before Phase 3.8, deleting an application set its approvals' `application_id` to NULL instead of deleting them. Such rows are "legacy orphans".

- **Count:** the development database (`careeros_rebuild_dev`, checked read-only on 2026-12-16) is at revision `b5d18e6c3a90` and has no approvals table, so it has **0** orphans. No other database has been checked; there is no production database yet.
- **Preservation:** migration `3f8a1c2d9b47` never deletes or rewrites them. It locks the affected tables, records their count and a SHA-256 checksum of every column (including `approved_content`) before its changes, and checks both again afterwards. Any difference makes the migration fail and roll back completely. Only the count and checksum are logged, never the content.
- **Immutability:** afterwards they can't be updated or deleted. The only exception is the same one as for every approval: `actor_user_id` becomes NULL if that user is deleted.
- **Retention:** kept indefinitely.

## Future authorised purge (not built)

No purge tool exists. Removing legacy orphans, or any audit record, is a separate, explicitly authorised maintenance task:

1. Get written authorisation naming the rows (by id) and the reason.
2. Use the **owner/migration role** (see `docs/deployment-database-roles.md`); the application role can't do it.
3. In **one transaction**:
   ```sql
   BEGIN;
   ALTER TABLE job_application_approvals DISABLE TRIGGER guard_job_application_approvals;
   DELETE FROM job_application_approvals WHERE id IN (...) AND application_id IS NULL;
   ALTER TABLE job_application_approvals ENABLE TRIGGER guard_job_application_approvals;
   COMMIT;
   ```
   Disable only that one trigger, on that one table, and re-enable it before committing.
4. Record what was removed (ids, count), when, by whom and on whose authority.

## Known gap: erasure

Deleting a **user** doesn't delete the **candidate** linked to them: `candidates.user_id` becomes NULL and the candidate's profile, CVs, applications, approvals and events remain. A request to erase a person's data therefore needs the candidate deleted as well (which deletes their applications and approvals, and keeps their events with the application reference NULLed). Events keep `application_id_snapshot` and `actor_user_id_snapshot` and the event `details`; whether those may be kept after an erasure request is a policy decision outside Phase 3.8.
