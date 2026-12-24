# Phase 5, workstream 6: full recovery rehearsal

Status: **COMPLETE IN ISOLATION 2026-12-24.** Production, its database, its CV files and the existing backups were not read, changed or deleted. How to recover: [runbook](../operations/backup-and-disaster-recovery.md).

**What this proves:** the backup format, the commands and the checks work, and the recovered application is usable. **What it does not prove:** creating a Neon branch, restoring a Fly volume snapshot, or how long those take. That needs a drill on those services, with approval (P-5).

## What was rehearsed

`backend/scripts/recovery_rehearsal.py` builds a synthetic system with the real image, backs it up, switches it off and recovers it into a new database and a new volume.

- **Database backup:** the real `deploy/backup-production.sh`, with encryption, pointed at the synthetic source.
- **CV backup:** an archive of the volume, standing in for Fly's snapshot. Writes were stopped first, so both backups hold the same moment.
- **After the backup** one more CV was uploaded, to show what is lost.
- **Recovery** used an owner role that is not a superuser, then the restricted role for the application, in 472 MB.

## Measurements

200 synthetic people, 203 CV files (100 MB), about 850 rows, on one development computer. Seconds:

| Step | New version, run 1 | New version, run 2 | v21 |
|---|---|---|---|
| Prepare a new database server | 3.8 | 3.8 | 3.4 |
| Check the backups' checksums | 2.2 | 2.2 | 2.3 |
| Restore the database | 0.9 | 0.8 | 0.9 |
| Restore the CV files | 3.4 | 3.4 | 3.3 |
| Verify both | 3.0 | 2.8 | 2.9 |
| Create the restricted role | 2.9 | 2.8 | 2.8 |
| Start the application until ready | 5.6 | 6.0 | 5.0 |
| Check it as its users | 5.8 | 4.7 | 4.4 |
| **Complete recovery** | **27.7** | **26.5** | **24.9** |
| *Making both backups* | *19.2* | *18.5* | *17.4* |

These are machine times. They leave out noticing the problem, deciding, approvals, and Neon's and Fly's own work. **They are not a promise of recovery time.**

## The recovered application

All of these passed in every run, 48 checks in total with the refusals below:

- A restored account signs in; a wrong password is refused; a recruiter signs in.
- CV details, profile, applications, jobs and dashboard are identical to before.
- Every CV downloads with its original contents; nobody can download someone else's.
- A new CV can be uploaded, read by the (stand-in) AI, downloaded and deleted, and its number does not collide.
- The application uses the restricted role, which cannot change audit history.
- The CV uploaded after the backup is gone, as expected.

## Bad backups are refused

| Backup | Result |
|---|---|
| Dump cut short, damaged, empty or missing; wrong passphrase | The restore fails and leaves **no** tables behind |
| CV archive cut short; one or all files missing | Refused, naming each CV |
| A CV cut short, changed without changing its size, or swapped with another | Refused |
| A table emptied, one value changed, a CV row missing | Refused |
| An index, a relationship or an audit guard missing; numbering reset | Refused |
| CV files not checked, no manifest, or nothing restored | Refused |

## Problems found and fixed

| Found | Fix |
|---|---|
| The check compared row **counts** only. Changed values, lost indexes and reset numbering passed | It now compares contents, structure and numbering |
| Nothing compared CV files with the database | It does now: location, size, type and SHA-256 |
| A database restored without its CV files could be reported as verified | Only `RECOVERY VERIFIED` means complete; otherwise the answer says `DATABASE ONLY` |
| A failed restore could leave half a database | `--single-transaction` |
| **The runbooks said that changing the signing key signs everyone out. It does not** | Corrected in three places, with a command that does, tried here |
| Newer restore tools fail on an older server. CI found this: its computer had other versions than the test server | The runbook says so, and CI uses the server's own tools |
| Nothing said what a restore undoes: withdrawn consent, deletions, password changes | Listed, with what to do |

No application code, migration or dependency changed. v21 is unaffected, and its existing manifests still work.

## Permanent tests

| Test | Where |
|---|---|
| `test_verify_recovery_files.py`: every kind of damaged file, and the verdict | Every run |
| `test_verify_restore_postgres.py`: a real dump and restore, a cut-short one, and damage that keeps the row counts | CI with PostgreSQL; it cannot be skipped there |
| `test_recovery_rehearsal.py`: the tool removes only its own things, and the runbook holds the rehearsed commands | Every run |
| `scripts/recovery_rehearsal.py`: the whole rehearsal | By hand, about 3 minutes, needs Docker |

## Test results

| Suite | Result |
|---|---|
| Backend | 3,045 collected, 0 failed, 310 skipped (mostly the PostgreSQL tests, which run separately) |
| PostgreSQL | 283 passed, 0 skipped |
| Frontend | 353 passed |
| Browser | 35 passed |
| Full rehearsal | 3 of 3 passed, 48 checks each: the new version twice, v21 once |
| The runbook's restore command, exactly as written | A good backup restored; a cut-short one left nothing |

## Limits and open risks

- **Not rehearsed on Neon or Fly** (P-5). The rehearsal server was set to let its owner create the `vector` extension, as Neon does.
- **CV files have no copy outside Fly** (B-4), and up to a day of uploads can be lost.
- **No scheduled database dump** (B-2), and **every dump is on one computer** (B-1).
- **A restore undoes withdrawn consent and deletions** (B-5). Repeating them is manual, and needs the old database.
- The existing production backups were not opened again here, by instruction. They hold counts-only manifests.
- Each stored CV has no checksum in the database, so damage from **before** a backup is found only if it changes the size or type.
- Crafted CVs at the busiest moment were an unresolved capacity risk (D-6) when this was written; since mitigated.
