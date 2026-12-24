# Production configuration (v1.0)

Read from production on 2026-12-23, without changing anything. Secret values are never recorded here. Where a console could not be read, the row says when it was last seen.

## Fly.io

| Item | Value |
|---|---|
| App and machine | `careeros-demo`, one machine `d8d97e70f256d8`, London (`lhr`) |
| Size | `shared-cpu-1x`, 1 CPU, 512 MB, no swap. One application process |
| Image | `rel-a1ad5e0` (v1.0), since 2026-12-24 |
| Addresses | `https://fextechcareeros.com` (certificate issued) and `https://careeros-demo.fly.dev`; HTTPS forced |
| Start and stop | Stops when idle, starts on the next request, no minimum running. Restarts on failure, up to 10 times |
| Health check | `GET /health` every 30 seconds |
| Volume | `vol_rklzom1gdzgz1y2v`, 1 GB, encrypted, almost empty. Daily snapshots kept 5 days |
| Release step | `scripts.release_migrate`; migrates only to the approved revision |
| Plan | Free Plan with a card, last seen 2026-12-22. Fly has no spending cap |

Settings live in [`fly.toml`](../../fly.toml). Secrets set: `DATABASE_URL`, `ALEMBIC_DATABASE_URL`, `JWT_SECRET_KEY` (at least 32 characters: confirmed), `DEMO_PASSWORD`, `MIGRATION_APPROVED_REVISION`, `RESEND_API_KEY`, `EMAIL_FROM`, `OPENAI_API_KEY`, `CLIENT_IP_HEADER`.

| Application setting | Value | Meaning |
|---|---|---|
| `DATA_MODE` | `demo` | Synthetic data only; `REAL_DATA_RELEASE_APPROVED` is `False` |
| `ACCOUNT_PURGE_ENABLED` | `False` | Permanent deletion is off |
| `CLIENT_IP_HEADER` | `Fly-Client-IP` | Limits for each visitor are on, checked from outside on 2026-12-24. A request whose address is not public is refused, so sign-in checks cannot run inside the machine. [Guide](visitor-address-and-rate-limits.md) |
| `ALERT_WEBHOOK_URL` | Set (secret) | Alerts go to the owner's private Slack channel. Set and in a valid format, checked 2026-12-24. **No message has been sent or seen yet** |
| `DB_STATEMENT_TIMEOUT_MS` | 15,000 | A query is stopped after 15 seconds |
| `CV_PARSE_MAX_PROCESSES` | 1 | One CV is read at a time, with up to 128 MB |
| Registration limit | 300 an hour in total | Above Resend's 100 emails a day |

## Neon

| Item | Value | Checked |
|---|---|---|
| Server | PostgreSQL 18.7, pooled connection, TLS required | 2026-12-23 |
| Schema | `c6e2f8a4d1b9`, 36 tables (one, `playing_with_neon`, is Neon's sample) | 2026-12-24 |
| Application role | `careeros_app`: restricted as designed; it cannot create tables. Migrations use the owner role | 2026-12-24 |
| Plan | Free: suspends when the allowance runs out, never charges | 2026-12-22 |
| Restore window | 6 hours, the most Free allows | 2026-12-22 |
| Usage | 17.86 of 100 compute hours since 19 December (9.97 on 2026-12-22); 37 MB of 1 GB | 2026-12-24 |
| Branches | `production`, `before-b9e4a6d2f0c5` (from before v20) and `before-c6e2f8a4d1b9` (from before v1.0); neither copy expires | 2026-12-24 |

## Resend

| Item | Value |
|---|---|
| Plan | Free: 100 emails a day, 3,000 a month, no payment method (confirmed by the owner, 2026-12-22) |
| Sender | Set in `EMAIL_FROM`. Delivery confirmed 2026-12-22, when the owner received verification and reset emails |
| Retries | 3 attempts per send. Organisation notices are retried for 72 hours |

## OpenAI

| Item | Value |
|---|---|
| Models | `gpt-6-luna` for extraction and drafting, `text-embedding-3-small` for search |
| Limits per request | 40,000 input tokens; 6,000 output for extraction, 4,000 for drafting |
| At once | 2 calls |
| Per user in 24 hours | 20 CVs, 50 job descriptions, 30 drafts, 10 interview preparations, 100 embeddings, 30 questions |
| Across all users | $0.50 a day and $4.00 a month in CareerOS; OpenAI's own hard limit is $5 a month |
| Recorded use | 17 on 2026-12-20 and 8 on 2026-12-23. Six of the eight were refused test files that never reached OpenAI |
| Project hard limit | **Not confirmed**; $5 suggested |
