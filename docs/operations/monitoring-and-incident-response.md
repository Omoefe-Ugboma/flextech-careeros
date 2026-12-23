# Monitoring and incident response runbook

**Status, 2026-12-23: nobody is told when production fails.** The alerting code is live but has no channel (`ALERT_WEBHOOK_URL` is not set), and there is no outside monitor. Names and response times are PENDING OWNER APPROVAL.

## Current limitations

| Limitation | Effect |
|---|---|
| No outside uptime monitor | An outage is found only when someone visits |
| No alert channel | Server errors and database failures are only written to the log |
| Logs are read by hand with `fly logs`, which returns only recent lines | Older evidence may be lost. During the v21 release the first three minutes of application logs were not captured |
| No memory or capacity alert | An attack that comes close to the memory limit would pass unnoticed |
| The machine stops when idle | No retries, recovery work or alerts while it is stopped, and a slow first visit |
| No confirmed spending alert at Fly or OpenAI | Unexpected cost is found on the bill |
| Incident contacts are blank | Nobody is named to respond |

## What is watched

| Signal | Source | Alert |
|---|---|---|
| Server errors | App | 5 unexpected 5xx answers in 5 minutes (503 excluded) |
| Database unreachable | App, on `/health/ready` | First failure |
| Organisation notice undeliverable | App | After 72 hours of retries |
| Site down | **Outside monitor, not set up** | Set to alert after 2 failed checks |
| Unhealthy machine | Fly, `/health` every 30 s | Fly restarts it |
| AI and hosting cost | OpenAI and Fly billing alerts | Owner sets amounts |

An app alert is always logged as `ops_alert`. It is also posted to `ALERT_WEBHOOK_URL` when set. It holds the condition, a count and the machine id, and no personal data. Each condition alerts at most once every 15 minutes per process.

**Two limits.** A stopped app cannot alert, so the outside monitor is essential. `/health/ready` raises an alert only when something calls it, so point that monitor there. The production machine stops when idle: a frequent check keeps it running, which may add cost (P-6).

## Setting up alerts (owner)

1. Create an incoming webhook in the team's chat tool. The app posts JSON with a `text` field, the format Slack-compatible webhooks accept.
2. Store the URL as the Fly secret `ALERT_WEBHOOK_URL`, using the runbook's hidden-input command. Anyone holding it can post to the channel.
3. Add an outside monitor on `https://<app>/health/ready`, expecting 200.
4. Test: point a staging copy at a wrong database and confirm both alerts arrive. Do not test on production.

| Setting | Default |
|---|---|
| `ALERT_5XX_THRESHOLD` | 5 |
| `ALERT_WINDOW_SECONDS` | 300 |
| `ALERT_COOLDOWN_SECONDS` | 900 |
| `EMAIL_OUTBOX_MAX_AGE_HOURS` | 72 |

## Severity (suggested)

| Level | Example | Response |
|---|---|---|
| 1 | Personal data exposed, site down, data loss | Now |
| 2 | Sign-in, upload or AI failing for many people | Same day |
| 3 | One feature degraded, workaround exists | Next working day |

## Handling an incident

1. **Record** the start time and what was seen. Name one person in charge.
2. **Check**: `fly status`, `fly logs`, `/health/ready`, and the Neon, OpenAI and Resend status pages. A user's error reference matches `request_id` in the logs.
3. **Contain**: roll back a bad release, or stop the app if data is at risk.
4. **Fix**, then confirm with the smoke check.
5. **Tell** those affected. The owner decides the wording.
6. **Review** within a week: cause, how it was found, what prevents a repeat.

## Common alerts

| Alert | Likely cause | Action |
|---|---|---|
| `server_errors` | New release, database trouble | Search logs for `Unhandled exception`; roll back if it began with a release |
| `database_unreachable` | Neon outage, wrong or rotated secret | Check Neon; check the secret's length, never its value |
| `email_undeliverable` | Resend key, sender domain or quota | Fix it. Failed rows are not retried: contact those organisations directly |
| Many 429s on sign-in | Password guessing | Confirm the per-address limit is on (S-2) |
| `email_share_used`, `Rate limit reached` or `Client address header refused` (after the Phase 5 release) | Mass sign-ups, or a forged or missing address header | [Visitor addresses and rate limits](visitor-address-and-rate-limits.md) |
| Many 503 `server_busy` (after the Phase 5 release) | More sign-ins than the server can check, or a slow database. The log says which: `Password check refused: too many at once`, or `Database busy` with the reason | If sign-ins: look for guessing (many 429s). If the database: check Neon's status and the slow query. Do not raise `PASSWORD_HASH_MAX_CONCURRENT` without more memory: each one needs 64 MB |
| `ai_budget_warning`, `ai_budget_reached` (after the Phase 5 release) | Heavy use, or abuse of AI features | `python -m scripts.ai_spend` shows where the money went. Wait for midnight UTC, or raise the limit if the use is genuine |
| AI requests failing | OpenAI outage, spending limit, retired model | `python -m scripts.check_openai_config` (no call made) |

## Suspected breach

1. Preserve evidence: export logs, and take a Neon branch. Do not delete anything.
2. Rotate affected secrets. Changing `JWT_SECRET_KEY` signs everyone out.
3. Suspend affected accounts (Admin → Users), and check the audit log.
4. Tell the owner and their legal adviser at once. **They decide on notifying a regulator or individuals.** UK GDPR sets a 72-hour limit for reportable breaches, so start the clock when the breach is known.

## Contacts

| Role | Name | Contact |
|---|---|---|
| Incident lead | Owner to fill in | |
| Legal or data protection | Owner to fill in | |
| Fly, Neon, Resend, OpenAI accounts | Owner to fill in | |
