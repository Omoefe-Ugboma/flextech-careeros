# Production acceptance report: v21 (`f485da0`)

**Status: ACCEPTED by the owner on 2026-12-23, for demonstration with synthetic data only.** Real candidate data is not approved and stays blocked. Times are UTC.

## What is running

Checked again on 2026-12-23 at 13:52.

| Item | Value |
|---|---|
| Fly release | v21, app `careeros-demo`, machine `d8d97e70f256d8` (London), healthy |
| Commit | `f485da07a0ca9446d162d3d622ae31a001e52da5`, preserved as Git tag **`v21`** |
| CI | Run 51165072591: seven of seven jobs passed |
| Image | `careeros-demo:rel-f485da0`, `sha256:54095397aac6cfd15b34c705ebaedd8b6d7635a152797cb2ba035bcbdef8a9ae`. Fly reports the image inside it, `sha256:96d2e0fed2684c34e35c294e2d00d4007d8c28ea55d8f60d4f08d45494dabdf1` |
| Database | `b9e4a6d2f0c5`, 34 tables, unchanged from v20 |
| Data mode | `demo`; `REAL_DATA_RELEASE_APPROVED` is `False` |

The image is kept in Fly's registry and on the owner's computer.

## What changed from v20

A security release: `pypdf` 7.0.0 to 7.4.2, a 128 MB memory limit for each CV reader, and at most two readers. No migration, setting or secret changed.

| Issue | Status |
|---|---|
| CVE-2026-150312 | Fixed |
| GHSA-q6rc-4jr6-xr5p | Fixed |
| CVE-2026-156183 | **Mitigated, not fixed.** No official release contains the fix |

## Release and checks

| Step | Result |
|---|---|
| Encrypted backup | `prod-20261223T123302Z.dump.gpg`, restored and matched, under 5 minutes old at deployment |
| CV storage snapshot | `vs_wn597BpYwkq5s6j0X5Lpp`, `created` |
| Deployment | 12:38:17 to 12:38:57; about 10 seconds of interruption; no rollback |
| Smoke check | 21 of 21 |
| Demonstration mode and banner | PASS, exact wording |
| Normal PDF and Word CVs | PASS, read and processed with real AI requests |
| Crafted and malformed files | PASS: 6 of 6 refused, each in under a second; no restart |
| 30-minute watch | 172 of 172 readiness checks; no out-of-memory kill |
| Full test suites before release | Backend 2,752 collected with no failures, PostgreSQL 251, frontend 351, browser 35 |

## Limits of this evidence

- Simultaneous attacks were tested on the release image, not in production.
- Application logs from 12:38:57 to 12:42:14 were not captured. Readiness checks covered that time.
- The owner's manual tests of registration, email and password reset were made on v20. v21 did not change those features.
- Not tested in production: application drafts, interview preparation, organisation registration, invitations and consent, platform administration, several users at once.
- No independent penetration test.

## Related

[Production configuration](../operations/production-configuration.md) · [Risk register](../operations/risk-register.md) · [Commercial readiness](../quality/COMMERCIAL_READINESS_GAPS.md) · [Roadmap](../quality/NEXT_PHASE_ROADMAP.md) · [Security evidence](../security/pypdf-memory-exhaustion.md) · [Backup and rollback](../operations/backup-and-disaster-recovery.md)
