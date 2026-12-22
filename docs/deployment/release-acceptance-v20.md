# Production acceptance record: v20 (`0ca1e90`)

**Status: ACCEPTED for demonstration with synthetic data, 2026-12-22.** Real candidate data is not approved and stays blocked. All times are UTC.

## What is running

| Item | Value |
|---|---|
| Fly release | v20, app `careeros-demo`, machine `d8d97e70f256d8` (London) |
| Commit | `0ca1e902efcd3f668d5cda53a1d4642c0bd0117a` (CI run 51004020101: seven of seven jobs passed) |
| Image | `careeros-demo:rel-0ca1e90`. Pushed digest `sha256:af196e5c0662fa094cbf432596f8d82184cc61ffae9db86911be8389eee7eeb8`; Fly reports the image inside it, `sha256:8d8cabcb2fa59cd0d0dff9980918e1a7bd890cfa26bc4bc19204b327bad0ffb8` |
| Database | `b9e4a6d2f0c5`, 34 tables |
| Data mode | `demo`; `REAL_DATA_RELEASE_APPROVED` is `False` |

## Release

| Step | Result |
|---|---|
| Owner approval | Given 2026-12-22, for the release, the nine migrations and rollback to v19 on failure |
| Neon branch | `before-b9e4a6d2f0c5`, copied from `production` at 18:41:43, never expires, schema identical |
| Encrypted backup | `prod-20261222T183330Z.dump.gpg`, production read at 18:48:59, restored and matched: 28 tables, 307 rows, 6 triggers |
| CV storage snapshot | `vs_3By9LVgjKAnySDj99DbkO`, created about 18:54, kept 5 days |
| Deployment | 18:57:09 to 18:57:52, exit 0; the release step applied nine migrations |
| Interruption | About 8 seconds, measured from outside |
| Configuration change | `MIGRATION_APPROVED_REVISION` only |
| Rollback | Not needed |

## Technical checks (run by Claude Code)

| Check | Result |
|---|---|
| `/health` and `/health/ready`, both addresses | PASS |
| Smoke check over the public address | PASS: 21 passed, 0 failed |
| `/api/v1/config` reports `demo` | PASS |
| Banner reads exactly "Demo: synthetic data only. Do not upload a real CV or personal information." | PASS |
| CV upload without the synthetic-data confirmation, and with a wrong one | PASS: both refused (422), no row or file stored, no AI request |
| Existing data | PASS: all 28 tables present, row counts equal the backup except sign-in records. `login_attempts` fell from 29 to 2 because each sign-in deletes expired attempts, as in v19 |
| Logs and readiness after release | PASS: watched 18:59 to 19:29; 85 of 85 readiness requests succeeded and no application errors were logged. The only errors were connection failures during the restart (18:57:43 to 18:57:48) |

## Owner acceptance tests

Carried out and reported by the owner on `https://fextechcareeros.com`, 2026-12-22, with real emails.

| Test | Result |
|---|---|
| Registration: new account created | PASS |
| Email verification: email arrived, link worked | PASS |
| Authentication: dashboard loaded; sign-in with the new password worked | PASS |
| Sign-out: no errors | PASS |
| Password reset: email arrived, link worked, password changed | PASS |

Production held one more user afterwards (9 to 10), which agrees with one registration.

## Not tested on v20 in production

- AI features: CV extraction, matching, application drafts, interview preparation. Each makes a paid request; the owner asked for none.
- Resending a verification email, organisation registration, recruiter invitations and consent, and platform administration.
- Several users at once, or sustained load.

These passed in CI or in the local acceptance run (42 of 42, with a test AI provider). That is not production evidence.

## Open security finding: `pypdf` 7.0.0

Found after the release, 2026-12-22. The CI dependency audit passed at 16:05 and failed on the next run (51149487691), with no dependency changed: CVE-2026-150312 (GHSA-vxwm-8m4v-3m2w), fixed in `pypdf` 7.2.0. All other CI jobs passed.

- **Effect:** a crafted PDF can make CV text extraction use a large amount of memory. The advisory describes loss of availability, not data exposure. The machine has 512 MB, so an attack could slow or restart the site.
- **What limits it:** uploads need a signed-in account and the synthetic-data confirmation, files are at most 5 MB and 20 pages, and parsing runs in a separate process with a time limit. That process has no memory limit.
- **v19 has the same version**, so rolling back does not help.
- **Update, 2026-12-23:** a second issue, CVE-2026-156183, has no fixed release. `pypdf` 7.4.2 and an enforced memory limit are ready on `rebuild-v2` and **not deployed**: [evidence](../security/pypdf-memory-exhaustion.md), [pending release](release-runbook.md#pending-release-security-fix-f485da0-not-deployed).

## Outstanding before real candidate data

The release conditions in [real-data-release.md](real-data-release.md). None is signed off.

| Id | Condition | State |
|---|---|---|
| S-1 | Restricted database role in production | Script rehearsed; production still connects as the owner role |
| S-2 | Trusted client IP header | `CLIENT_IP_HEADER` unset; must be verified on Fly first |
| G-1 | Retention and deletion policy | Owner decision |
| G-2 | Legal-hold procedure | Drafted; owner decision |
| N-1 | Privacy notice wording | Owner, and legal as they decide |
| AI-4 | Live AI quality evaluation | Not run; needs approval for paid requests |
| P-2 | Alerting on readiness and errors | No webhook or outside monitor |
| P-5 | Restore drill and backup window | Backup restored and verified 2026-12-22; Neon window 6 hours on Free. Owner sign-off needed |

Also before a paid pilot: an app-wide AI spending limit, prompt-injection detection (83% against a 90% target), and hosting plans that suit the load ([operating costs](../operations/operating-costs.md)).

## Owner housekeeping

- Fly spend alert ($4 suggested): not set when last seen, 2026-12-22 18:52.
- OpenAI hard limit ($5 suggested): not confirmed.
- Copy the encrypted backup and its checksum off the computer that made it.
- Four older unencrypted backups are kept until the owner explicitly approves deleting them.
