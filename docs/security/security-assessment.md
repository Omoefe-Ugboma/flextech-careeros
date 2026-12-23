# Security assessment

Branch `rebuild-v2`, updated 2026-12-24 for the [final audit](../V1_FINAL_AUDIT.md); production is still v21. An internal review by the development process, using code reading and automated tests. **It is not an independent penetration test**, which is recommended before real candidate data is accepted.

"Tested" means an automated test asserts the property. "Reviewed" means the code was read and no test covers it.

## Controls

| Area | Control | Basis |
|---|---|---|
| Passwords | Argon2 hashing; length and common-password policy | Tested: `test_auth_password`, `test_password_policy` |
| Sign-in | Per-account lock with one generic message; per-address limit when `CLIENT_IP_HEADER` is set | Tested: `test_login_throttle*` |
| Sessions, JWT, cookies | Rotation with reuse detection, immediate revocation, HttpOnly/SameSite/Secure cookie, 32-character minimum key in production | Tested: `test_auth_refresh`, `test_refresh_*`, `test_sessions`, `test_token_forgery`, `test_production_guards` |
| Account recovery | Hashed single-use tokens; reset revokes all sessions; request cooldown; same answer at the same speed for every address | Tested: `test_password_reset`, `test_account_enumeration` |
| Role access | Every route called as every role (121 entries, 118 API routes) | Tested: `test_role_matrix` |
| Tenant isolation | Every GET route swept for another tenant's data, plus id guessing | Tested: `test_tenant_isolation` |
| CSRF | State changes need a Bearer token, which another site cannot read; the refresh cookie is SameSite=Lax and path-limited | Reviewed |
| XSS | React escaping, no `dangerouslySetInnerHTML`, strict CSP, escaped emails | Tested: `test_security_headers`, `test_email`, `test_organization_notifications`; absence of raw HTML reviewed |
| SQL injection | ORM and bound parameters | Reviewed |
| Uploads | Size, type by content, page and zip-bomb limits; encrypted files refused; parsed in a child process with a timeout and, on Linux, a 128 MB memory limit and no new processes; at most two at once | Tested: `test_cv_parse_limits`, `test_cv_parse_memory` |
| Rate limits | Sign-in, registration, reset, verification, invitations, export, AI use | Tested per feature |
| Request size and content | 1 MB, or 5 MB plus the form for a CV; text and numbers that cannot be stored are refused | Tested: `test_request_limits`, `test_hostile_values_postgres` |
| Audit history | Append-only database triggers on four tables | Tested: `test_audit_integrity*`, `test_consent_history_guard_postgres` |
| Database privileges | Restricted application role script | Tested: `test_database_roles_postgres`. **Not applied in production** |
| Secrets | None in the repository; hidden from settings output and logs; CI refuses production hosts and key-shaped values | Tested: CI `guard`, `test_production_guards` |
| Personal data in logs | Emails, tokens and keys redacted; errors return a reference id | Tested: `test_logging`, `test_error_handling` |
| AI input and output | See [AI evaluation report](../quality/AI_EVALUATION_REPORT.md) | Tested offline |
| Dependencies | `pip-audit` and `npm audit` in CI: clean at `f485da0`. The audit does not list CVE-2026-156183, which is mitigated, not fixed (D-2) | Tested in CI |

## Findings

| ID | Severity | Finding | Resolution | Status |
|---|---|---|---|---|
| S-1 | High | The application connects to production as the owner of the tables, which can bypass the audit guards. Confirmed in production 2026-12-23 | Role, checks and tests ready, including v21 running with it: [database-security.md](database-security.md) | COMPLETE LOCALLY; PENDING OWNER APPROVAL to apply |
| S-2 | High | Per-address limits are off unless `CLIENT_IP_HEADER` is set. Confirmed not set in production 2026-12-23 | Strict reading of one trusted header, limits on every public account endpoint, and a script that checks the live site: [guide](../operations/visitor-address-and-rate-limits.md). Not released. What Fly does with a forged header is still unverified | COMPLETE LOCALLY; PENDING EXTERNAL VERIFICATION |
| S-3 | Medium | Registration had no rate limit | Per-address and global limits | COMPLETE LOCALLY |
| S-4 | Low | Access tokens from before the release carry no session id | Expires 15 minutes after the release | COMPLETE LOCALLY |
| S-5 | Medium | Password reset and resend-verification took longer for real accounts, revealing who has one | All account work now happens after the response | COMPLETE LOCALLY |
| S-6 | Low | Registering the same address repeatedly: once the owner has been notified, a repeat attempt sends no email and answers faster | Content is identical; limited by S-3's rate limit and by emails to the owner. Removing it means changing the documented `verification_email_sent` answer | Open, accepted for now |
| S-7 | Medium | An access token outlived its revoked session by up to 15 minutes | Session checked on every request | COMPLETE LOCALLY |
| S-8 | Medium | No minimum signing-key length in production | Start-up guard. The production key meets it (length checked 2026-12-23) | COMPLETE |
| S-9 | Medium | Consent history could be edited by application SQL | Append-only triggers | COMPLETE LOCALLY |
| R-1 | High | Real-data processing could be enabled by configuration alone | Refused until a reviewed code change | COMPLETE LOCALLY |
| D-1a | High | CVE-2026-150312: crafted character maps in a PDF exhaust memory | Fixed upstream in `pypdf` 7.2.0; 7.4.2 is live: [evidence](pypdf-memory-exhaustion.md) | FIXED in v21 |
| D-1b | High | GHSA-q6rc-4jr6-xr5p: a related character-map problem | Fixed upstream in 7.3.1; 7.4.2 is live | FIXED in v21 |
| D-2 | High | CVE-2026-156183: decoded streams kept in memory, through `pypdf` 7.4.2 | No official release contains the fix (checked 2026-12-23: 7.4.2 is the latest). Contained by the parser memory limit | **MITIGATED, NOT FIXED** |
| D-3 | High | A crafted Word file of about 5 MB can use 1.8 GB. No advisory | Same memory limit | MITIGATED in v21 |
| D-4 | High | Memory capacity when password checks and CV reading coincide | Password checks take turns, with a bounded queue: [evidence](../phase-5/04-memory-timeouts-and-performance.md) | COMPLETE LOCALLY; not in v21 |
| D-5 | High | Rollback: v20 has `pypdf` 7.0.0 and no memory limit, so returning to it brings D-1a, D-1b, D-2 and D-3 back in full | Emergency use only: [rollback](../operations/backup-and-disaster-recovery.md#emergency-rollback-of-the-application) | Accepted while v20 is the only fallback |
| F-1 to F-5 | High to Low | Found by the final audit: resource use, waits for email, server errors from unusable values | [Details](../V1_FINAL_AUDIT.md) | COMPLETE LOCALLY; not in v21 |
| AI-3 | Medium | Prompt injection cannot be reliably detected | Structural limits and human review; review signals improved. No real model tested | Open |

## CV reader memory limit

Each CV is read in its own process, which Linux limits to 128 MB of address space and no child processes. At most two run at once, for 20 seconds each. The limits are fixed in code, and a file is refused if they cannot be set. They depend on Linux and on the application running without administrator rights, and do not apply when the backend runs directly on Windows. Design, measurements and tests: [pypdf-memory-exhaustion.md](pypdf-memory-exhaustion.md).

## Prompt injection: what is and is not protected

A document cannot call a tool, change the output format, reach another user's data or submit anything. It **can** still influence the values a model returns. Pattern signals miss some attacks and are easy to evade by design, so they only ask for review. This is a reduced risk, not a solved one.

## Not covered

- Independent penetration test.
- Provider consoles. The live settings were read on 2026-12-23: [production configuration](../operations/production-configuration.md).
- Malware scanning of uploads. Files are parsed in a separate process and served only as downloads to people allowed to see them.
- Multi-factor sign-in: not built. Recommended for platform administrators before real data.
