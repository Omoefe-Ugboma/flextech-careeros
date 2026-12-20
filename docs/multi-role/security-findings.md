# Security findings

These are the findings from the Phase 1 audit and from later phases, with how each was handled. **Open** means not fixed in code; the reason is given.

## Findings from the Phase 1 audit

| # | Severity | Finding | Status |
|---|---|---|---|
| A1 | High | No brute-force protection on `POST /auth/login` | **Fixed** (Phase 2). After 5 failures in 15 minutes the account is locked for 15 minutes, with the normal generic answer. Guesses during a lock don't extend it. A PostgreSQL advisory lock stops simultaneous guesses getting past the limit. Only keyed hashes of the email and address are stored, and rows are deleted after 24 hours. |
| A2 | Medium | Platform-admin actions left no audit trail | **Fixed** (Phases 4–5). The append-only `audit_events` table is protected by database triggers against UPDATE, DELETE and TRUNCATE. Each event is written in the same transaction as the change. Details can't contain tokens, passwords or keys, and the action list is fixed. |
| A3 | Medium | `require_organization_role` didn't check that the organisation was active and approved, or that the email was verified | **Fixed** (Phase 2). One check, `check_organization_access`, verifies in order: email, active membership with an allowed role, active organisation, approved organisation. The membership check runs first, so outsiders can't probe whether an organisation exists. |
| A4 | Medium | No suspension tooling for users or organisations | **Fixed** (Phase 5). Audited suspend and reactivate, with confirmation and a reason. Suspending a user revokes every session. |
| A5 | Low | Registering an existing email answered 409, revealing accounts | **Fixed** (Phase 3). Identical 201 answer, and the existing owner is notified (rate-limited). Timing is equalised, and simultaneous duplicate registrations no longer cause a server error. |
| A6 | Low | Admin endpoints didn't require a verified email | **Fixed** (Phase 2) |
| A7 | Low | Password policy was length-only | **Fixed** (Phase 2). Common passwords, padded common words, keyboard runs, repeated characters and passwords built from the email are refused. Existing passwords keep working. |
| A8 | Info | Role and status values have no database CHECK constraints | **Open.** Values are validated in code and tests. Adding constraints needs a migration that checks existing rows first. |
| A9 | Info | CSRF on refresh and logout relies on `SameSite=Lax` | **Open.** That is adequate for one origin. An `Origin` check would add defence in depth. |

## Found during implementation

| # | Severity | Finding | Status |
|---|---|---|---|
| B1 | Medium | Login timing revealed which emails exist (about 15 ms for an unknown address against about 200 ms for a real one) | **Fixed** (Phase 2). Unknown and locked accounts run a full Argon2 check against a dummy hash. |
| B2 | Medium | Tests could reach the real email provider: three test calls went to Resend with synthetic addresses and were refused, so nothing was delivered | **Fixed** (Phase 3). The test setup blocks the provider itself, and any attempt fails the test. |
| B3 | Low | The sidebar showed "Job postings" to people with pending or revoked access | **Fixed** (Phase 6). The server already refused them; the link is now hidden. |
| B4 | Info | Forged tokens: unsigned, wrong key, altered payload, expired, refresh-as-access, added role claims | **Tested** (Phase 7). All refused, and roles come from the database only. |
| B5 | Medium | Retrieval could cross tenants or send unapproved CV data to the AI if scopes were built from request input | **Designed out and tested** (RAG). Scopes are built by the endpoint after ownership or consent checks; every search filters on all ownership columns in SQL; only candidate-approved, masked CV items are embedded. Tests run on SQLite and on PostgreSQL with pgvector. See [docs/rag/README.md](../rag/README.md). |
| B6 | Medium | Prompt injection through CV text or questions | **Mitigated** (RAG). Documents are sent as a JSON data document under a "data, never instructions" rule; instruction-like chunks are withheld from prompts; citations must name a source that was sent; uncited answers are not shown. A live test with an injected question confirmed the model did not adopt the claims. Pattern-based withholding can't catch every phrasing, so the citation check is the backstop. |
| B7 | Low | Tests could reach the real embedding provider | **Fixed.** An autouse fixture blocks it for every test not marked `live`. |

## Open items needing a decision

| # | Severity | Item | Notes |
|---|---|---|---|
| C1 | Medium | **The per-network login limit is off.** `CLIENT_IP_HEADER` is unset. | On Fly, every request arrives from Fly's proxy, so limiting by the connection address would lock everyone out together. Fly sets `Fly-Client-IP` ([Fly docs](https://docs.fly.io/networking/request-headers)). That clients can't forge it is from a community thread, not the official docs, and it stops being the client address if Cloudflare or another proxy sits in front. **Never** set it to `X-Forwarded-For`: the image runs Uvicorn with `--forwarded-allow-ips *`, and clients can write that header themselves. The per-account lockout works without this setting. |
| C2 | Low | No per-network limit on registration or invitation lookup | Can reuse the C1 setting once it is decided. Registration already has the per-address notice cooldown, and invitations have a per-organisation daily cap. |
| C3 | Low | **Platform-admin provisioning trusts database access.** The operator name is self-declared, and direct SQL on `user_roles` skips the audit. | A trigger to record or block direct changes needs a migration. |
| C4 | Low | Free-text reasons are kept permanently in the append-only audit trail | Operators must not put personal data in them. This matters once real data is allowed (P-0). |
| C5 | Low | The organisation-registration duplicate notice goes to the organisation's registered address, not the person who tried | That person can infer the organisation is registered. Accepted for business addresses. |
| C6 | Info | Migration `8b4e2f6a9c17`'s downgrade drops the audit history | Must never be run on production. The release step only upgrades. |
| C7 | Low | **Consent requests by email.** The answer is the same whether or not an address is a candidate, but the organisation's own request list shows that a request reached someone. | Bounded by the cap of 30 requests per organisation per day and recorded in the audit trail. Removing it entirely would mean hiding requests from the organisation that made them. |
| C8 | Info | Requirement evidence is similarity, not equivalence | The live evaluation matched "Kubernetes" to "Docker". The interface says "related" and asks the reader to check; nothing is generated. |
| C9 | Info | Migration `c4e7a1b9d2f5` creates schema `extensions` and the `vector` extension and grants USAGE on that schema to PUBLIC | The schema holds only extension objects. On Neon, `vector` is available to the database owner. |

## Controls kept as they were

These existing controls were not weakened:
- email verification before sign-in;
- the migration approval gate;
- the pooled versus direct database URL separation;
- refresh-token rotation and family revocation;
- HttpOnly, Secure and SameSite cookies;
- HSTS;
- the access log stays off, so tokens never reach the logs;
- SQL parameters are hidden in error logs.

The only automatic verification is decision 6: an invited new user is marked verified, because they received the emailed link. No development bypass exists in production code. The development verification-link and invitation-link tools (`scripts/dev_verification_link.py`, `scripts/dev_invitation_link.py`) refuse to run unless `APP_ENV=development`, the addresses are on example.com, and both the configured URL and the connected server are the local `careeros_rebuild_dev` database. The invitation tool goes through the same company-admin access check and invitation rules as the API.
