# Monitoring and incident response runbook

**Status, 2026-12-24: connected, not proven.** The alert channel (Slack) is set in production, but no message has been sent through it. There is no outside monitor yet, so a site that is completely down tells nobody. Response times and contacts are PENDING OWNER APPROVAL.

## How it works

1. The application notices a problem, logs it as `ops_alert`, and posts a message to `ALERT_WEBHOOK_URL` if that is set.
2. The message gives the severity, what happened, the first step, and a name to look up in the table below.
3. A message that cannot be delivered is retried for 24 hours, also after a restart.
4. When a problem that can be seen to end does end, one `[RESOLVED]` message follows.

Example:

> [CRITICAL] CareerOS: the database cannot be reached. First step: check Neon's status page and the project's compute allowance. Guide: database_unreachable. 2026-12-23 17:10 UTC

**No storms.** A problem that continues is repeated after 15 minutes, then 1 hour, then every 4 hours, and each message says how many were held back. That is 5 messages in the first 12 hours, not hundreds. Restarting does not reset this.

**Private.** A message holds fixed text, a count, the machine id and at most one code, such as a reason or a route without its ids. It never holds a name, address, password, token, CV text or the text of an error.

## Severity and escalation (suggested)

| Severity | Meaning | Look at it | If nobody has within that time |
|---|---|---|---|
| CRITICAL | The site is down, about to fail, or a main function is off for everyone | Within 1 hour, in waking hours | Call the second contact |
| WARNING | One function is degraded, or a single error | The same day | Treat as CRITICAL if it repeats for a day |
| RESOLVED | It ended without action | Next working day: find the cause | |

Suspected exposure of personal data is always CRITICAL, whatever the alert says: go to [Suspected breach](#suspected-breach). One person runs CareerOS today, so there is no night cover, and **the second contact is not named yet**.

## Every alert

| Name | Severity | Sent when | What to do |
|---|---|---|---|
| `unclean_restart` | CRITICAL | The application starts and finds that the last run never shut down | `fly logs` and `fly status`. If `memory_low` came first, it ran out of memory: see that row. If it began with a release, roll back |
| `database_unreachable` | CRITICAL | A readiness check fails, or 3 other failures in 5 minutes. Background work checks every minute, so no visitor is needed | Neon's status page and compute allowance; then whether the secret was changed (check its length, never its value) |
| `memory_low` | CRITICAL | Less than 64 MB free | Look for many sign-ins or uploads at once. If it continues, the machine is too small: 1 GB costs about $3.41 a month more (owner decision). See D-4 in the [risk register](risk-register.md) |
| `workers_exhausted` | CRITICAL | Requests waited for a free worker for about 10 seconds | Look for a high `duration_ms` and `Database busy` in the logs |
| `server_errors` | CRITICAL | 5 server errors in 5 minutes | Search the logs for `ERROR`. Roll back if it began with a release |
| `email_refused` | CRITICAL | Resend rejects the key, its quota is used up, or no key is set | Resend: API key, sender domain, quota. Nobody can verify an account or reset a password until it is fixed |
| `configuration_error` | CRITICAL | A request needs a setting that is missing or wrong | Search the logs for `Configuration error`: it names the setting |
| `server_error` | WARNING | A single unexpected error. The message names the route | Search the logs at that time. The user's error reference is the `request_id` |
| `server_busy` | WARNING | 10 requests turned away in 5 minutes | The log says why. `Password check refused`: look for password guessing (many 429s). `Database busy`: check Neon and the slow query. `parse_busy`: many CVs at once, because one is read at a time; their owners can retry. Do not raise `PASSWORD_HASH_MAX_CONCURRENT` without more memory: each one needs 64 MB |
| `background_work_failing` | WARNING | 3 failed rounds in a row, 5 failures in 5 minutes, or the background thread died | Search the logs for `Processing recovery` and `Outbox`. If it says `stopped`, restart the application |
| `storage_low` | WARNING | Less than 10% of the CV volume is free | `fly volumes list`. Enlarging it costs money: owner decision |
| `cv_reading_failing` | WARNING | 5 CVs in a row, or in 5 minutes, could not be read | `parse_timeout` with many sign-ins at that time: the server was busy, and users can retry. One account sending many: crafted files, suspend it. Many accounts: a fault, look for a recent release |
| `ai_refused` | WARNING | OpenAI rejects the key, or its spending limit is reached | OpenAI's console. `python -m scripts.check_openai_config` makes no paid call |
| `ai_failing` | WARNING | 3 AI requests in a row, or 5 in 5 minutes, failed | OpenAI's status page. Everything else keeps working, and users can retry |
| `email_failing` | WARNING | 3 emails in a row, or 5 in 5 minutes, could not be sent | Resend's status page and logs |
| `email_undeliverable` | WARNING | An organisation notice failed for 72 hours | Contact that organisation directly: it is not retried again |
| `email_share_used` | WARNING | Today's share of registration or reset emails is used | Look for mass sign-ups: [visitor addresses and rate limits](visitor-address-and-rate-limits.md) |
| `ai_budget_warning` | WARNING | 80% of the daily or monthly AI limit is used | `python -m scripts.ai_spend` shows where it went |
| `ai_budget_reached` | WARNING | The AI limit is reached and AI requests are refused | The same. Wait for midnight UTC, or raise the limit if the use is genuine |
| `test` | WARNING | Someone ran the test script | Nothing |

These are not alerts, but are worth searching for: many 429s on sign-in (password guessing), and `Client address header refused` (a forged or missing address header).

## Settings

| Setting | Default | Meaning |
|---|---|---|
| `ALERT_WEBHOOK_URL` | Not set | Where messages go. Set in production since 2026-12-24. **A secret**: whoever has it can post to the channel |
| `ALERT_5XX_THRESHOLD` | 5 | Server errors in the window before `server_errors` |
| `ALERT_WINDOW_SECONDS` | 300 | The window |
| `ALERT_COOLDOWN_SECONDS` | 900 | The first repeat; later ones wait 4 and 16 times as long |
| `ALERT_MIN_FREE_MEMORY_MB` | 64 | Below this, `memory_low` |
| `ALERT_MIN_FREE_STORAGE_PERCENT` | 10 | Below this, `storage_low` |
| `ALERT_STATE_DIR` | `storage/ops` | Unsent messages and the crash marker, on the CV volume. Blank: memory only |

## Connecting a channel (owner; NOT done, needs approval)

| | Alert channel | Outside monitor |
|---|---|---|
| Purpose | Carries the messages above | Notices when the application is down and cannot speak for itself |
| Needs | An incoming webhook in a chat tool | An account with an uptime service |
| Cost | Check the provider's free plan before choosing | The same, plus the effect on Neon below |
| Risk | The provider sees the messages, which hold no personal data. A leaked URL lets others post | Checking too often can use up Neon's allowance |
| Way back | Remove the secret | Pause the monitor |

Suggested providers, settings and commands: [release package](../deployment/release-package-v1.0.md#5-monitoring-prepared-but-not-connected).

**Channel**

1. Create an incoming webhook that accepts JSON with a `text` field (the Slack format). The application also sends `condition`, `count` and `machine`: **whether a given provider accepts the extra fields must be checked with the test below.** Discord expects a different field and does not work as it is.
2. Store the URL as the Fly secret `ALERT_WEBHOOK_URL` with the [release runbook](../deployment/release-runbook.md)'s hidden-input command. This restarts the application.
3. Run `python -m scripts.send_test_alert` on the machine. It never prints the URL. **The test passes only when a person sees the message.**
4. Make the channel notify a phone, or a CRITICAL message will wait until someone looks.

**Outside monitor**

Check `https://fextechcareeros.com/health/ready` **every 4 hours** to start with (owner's decision, 2026-12-24), and allow 30 seconds for a sleeping machine to start. [Settings](../deployment/release-package-v1.0.md#5-monitoring-prepared-but-not-connected).

**It must ask with GET.** The address answers HEAD with 405, which a monitor reads as down. UptimeRobot's free HTTP monitor uses HEAD; its keyword monitor uses GET.

Do not check every few minutes on Neon's Free plan. Any check wakes the machine, whose background work keeps Neon awake:

| Check | Neon awake | Compute hours a month at the smallest size (0.25) | Free allowance |
|---|---|---|---|
| Every 5 minutes | Always, 730 hours | About 183 | 100: **used up after about 17 days, and the site goes down** |
| Every hour | About 15 minutes each time (estimate) | About 46, plus real visits | Enough |

With 4 hours, an outage may take about 4 hours to be noticed. Faster notice needs a paid Neon plan. After the first week, compare the real use in Neon's console with the estimate.

## Known limitations

| Limitation | Effect |
|---|---|
| An application that is down, or cannot start, sends nothing | Only the outside monitor notices |
| The machine stops when idle | No checks, retries or alerts while it is stopped. They continue at the next visit |
| A sudden loss of memory can kill the application before `memory_low` is sent | It is saved to disk first where possible, and `unclean_restart` follows. Memory is read every 2 seconds, so a faster rise is only reported as a crash |
| `unclean_restart` cannot tell a crash from a machine that Fly's host stopped without notice | Check `fly status` |
| Logs are read by hand with `fly logs`, which returns only recent lines | Older evidence may be lost |
| Attackers are not detected as such | 429s and failed sign-ins are logged, not alerted |
| No confirmed spending alert at Fly or OpenAI | Unexpected cost is found on the bill (C-1, C-2) |

## Handling an incident

1. **Record** the start time and what was seen. Name one person in charge.
2. **Check**: the row above, `fly status`, `fly logs`, `/health/ready`, and the Neon, OpenAI and Resend status pages.
3. **Contain**: roll back a bad release, or stop the application if data is at risk.
4. **Fix**, then confirm with the smoke check and the `[RESOLVED]` message, if that alert has one.
5. **Tell** those affected. The owner decides the wording.
6. **Review** within a week: cause, how it was found, what prevents a repeat.

`database_unreachable`, `memory_low`, `workers_exhausted`, `storage_low`, `background_work_failing`, `cv_reading_failing`, and the AI and email failures send `[RESOLVED]`. The others do not, because nothing shows that they have ended.

## Suspected breach

1. Preserve evidence: export logs, and take a Neon branch. Do not delete anything.
2. Rotate affected secrets. Changing `JWT_SECRET_KEY` does **not** end existing sessions; the [command in step 8](backup-and-disaster-recovery.md#complete-recovery-step-by-step) does. Do both.
3. Suspend affected accounts (Admin → Users), and check the audit log.
4. Tell the owner and their legal adviser at once. **They decide on notifying a regulator or individuals.** UK GDPR sets a 72-hour limit for reportable breaches, so start the clock when the breach is known.

## Contacts

| Role | Name | Contact |
|---|---|---|
| Incident lead | Owner to fill in | |
| Second contact | Owner to fill in | |
| Legal or data protection | Owner to fill in | |
| Fly, Neon, Resend, OpenAI accounts | Owner to fill in | |
