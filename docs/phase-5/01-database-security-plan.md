# Phase 5, workstream 1: database roles and audit protection

Design and plan, 2026-12-23. Local work only. **Nothing in production changes without separate approval.** Closes S-1 when the production steps at the end are approved and done.

## Problem

Production connects as `neondb_owner`, which owns every table. Anyone who gains that connection, or a serious fault in the application, could switch off the append-only triggers and rewrite audit history.

`deploy/neon-app-role.sql` already defines a restricted role. Reviewing it against v21 and Neon's documentation (read 2026-12-23) found five gaps:

| # | Gap | Effect |
|---|---|---|
| 1 | **The guide says to create the role in the Neon console.** Neon adds console roles to `neon_superuser`, which includes `pg_write_all_data`, `CREATEROLE` and `BYPASSRLS`. The membership cannot be revoked with SQL | The restriction would look applied, and the script's own check would show the right grants, but the role could still write to every table |
| 2 | The running application's environment holds `ALEMBIC_DATABASE_URL`, the owner's connection | Code running inside the application could read it and go around the restriction |
| 3 | The script must be run again by hand after each migration | A new audit table would stay changeable if someone forgets |
| 4 | Nothing checks the role's *effective* privileges, including inherited ones | Gap 1 would go unnoticed |
| 5 | The browser tests run as the owner | A feature that needs a missing privilege would be found only in production |

## Design

| Part | Change |
|---|---|
| `deploy/neon-app-role.sql` | Refuses a role that belongs to any other role, owns anything or has special attributes. Also removes the right to create temporary tables |
| `backend/scripts/database_role.py` (new) | `check`: reads effective privileges, changes nothing. `apply`: runs the SQL as the owner. `create`: creates the role with SQL and a generated password, applies and checks the privileges, and writes the new `DATABASE_URL` only into a pipe, never to a screen |
| `scripts/release_migrate.py` | After an approved migration, reapplies the privileges if the role exists. If that fails, the release stops |
| `deploy/entrypoint.sh` | Removes `ALEMBIC_DATABASE_URL` before starting the web application. The release step and the backup script still have it |
| `scripts/e2e_server.py` | Serves the browser tests as a restricted role, so CI proves every tested journey works with it |

No migration, new package or architecture change. No table or row changes.

## Compatibility

- The new code works with either role, so it can be released before or after the switch.
- v21 must also work with the restricted role, because it would be the fallback. This is tested with the exact v21 image.

## Tests

1. Existing role tests, plus: a role with inherited write access is refused; temporary tables are refused; `check` fails for an owner and for an inherited privilege.
2. A guarded table added by a later migration is restricted by the release step.
3. The running container has no owner connection in its environment.
4. The exact v21 image and the new one pass the smoke check with the restricted role, including start-up seeding and a CV upload.
5. All browser journeys pass with the restricted role.
6. Full SQLite, PostgreSQL and frontend suites.

## What this does not solve

- The restricted role can still **add** audit rows, so a compromised application could add false ones. It cannot change or remove existing ones.
- The owner role can still change anything. Its connection stays in Fly's secrets, because releases need it, and an administrator can read it.
- Ordinary tables remain changeable by the application, as it needs.

## Production steps (each needs approval; not part of this work)

Purpose: close S-1. Cost: none. Risk: a missing privilege would break a feature, and the switch restarts the application (about 10 seconds). Rollback: set `DATABASE_URL` back to the owner's pooled connection; the role can stay.

1. Take and verify a backup.
2. Create the role with `database_role create`, which stages the new secret without restarting anything.
3. Apply the staged secret, then run the smoke check and `database_role check`.
4. Release the new image, so that the owner's connection leaves the application's environment.

## Result, 2026-12-23: COMPLETE LOCALLY

Everything in the design is built. Production is unchanged.

| Check | Result |
|---|---|
| Role tests on PostgreSQL 16 and 18, with an owner that is not a superuser | 65 passed on each |
| Role with inherited write access, as Neon's console gives | The direct grants still look right; the new check finds it and the script refuses it |
| New audit table added later | Restricted by the release step; if that fails, the release stops |
| Exact v21 image with the restricted role | Smoke check 21 of 21; seeding, CV upload and deletion, registration and password reset work; no permission errors |
| New image with the restricted role | The same |
| Owner's connection in the web process | v21: present. New image: absent. Operator sessions still have it |
| Role-creation script, with stand-ins for Fly | Role created, checked and staged; neither password shown |
| Browser journeys as the restricted role | 35 of 35 |
| PostgreSQL suite | 266 passed |

**Not tested:** Neon itself. Creating the role through Neon and connecting with it through Neon's connection pooler are first proven in production step 2, which checks the role before putting it in use and restarts nothing.
