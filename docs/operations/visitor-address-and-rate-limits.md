# Visitor addresses and rate limits

How the limits on public pages work, how to turn on the ones per address, and what to do when someone is refused. Reasons and evidence: [Phase 5, workstream 2](../phase-5/02-visitor-address-and-rate-limits.md).

**In production since 2026-12-24 (v1.0).** The check from outside said `SAFE`.

## Settings

| Setting | Default | Recommended for production |
|---|---|---|
| `CLIENT_IP_HEADER` | unset: no limit per address | `Fly-Client-IP`, only with the live check below |
| `LOGIN_MAX_CLIENT_FAILURES` | 30 per 15 minutes | default |
| `REGISTRATION_MAX_PER_CLIENT` | 10 an hour | default |
| `REGISTRATION_MAX_PER_CLIENT_PER_DAY` | 20 | default; raise for a known event on one network |
| `EMAIL_REQUEST_MAX_PER_CLIENT` | 20 an hour | default |
| `LINK_USE_MAX_PER_CLIENT` | 120 an hour | default |
| `VERIFICATION_EMAILS_PER_DAY` | 50 | default while Resend is on the free plan |
| `RESET_EMAILS_PER_DAY` | 25 | default while Resend is on the free plan |
| `ACCOUNT_EMAILS_PER_DAY` | 5 | default |

The daily limits work without `CLIENT_IP_HEADER`. A day is a UTC calendar day, as Resend counts.

## Turning on the limits per address (needs the owner's approval)

Fly's documentation does not say what happens to a `Fly-Client-IP` sent by a visitor, so it is checked on the live site:

1. Release the version with this feature first, with the setting unset. Nothing changes for visitors except the daily limits.
2. Set it. This restarts the app, about 10 seconds:

   ```powershell
   fly secrets set CLIENT_IP_HEADER=Fly-Client-IP --app careeros-demo
   ```

3. At once, from `backend`, run the check. It sends no email and uses up this network's reset requests for an hour:

   ```powershell
   .venv\Scripts\python -m scripts.check_visitor_address https://fextechcareeros.com
   ```

4. `SAFE`: open the site and sign in from a phone on mobile data. This shows that visitors are told apart.
5. `NOT SAFE`, or the phone is refused: roll back.

   ```powershell
   fly secrets unset CLIENT_IP_HEADER --app careeros-demo
   ```

**Never put a CDN in front of Fly while this is set.** That includes turning on Cloudflare's proxy (the orange cloud) for the domain. Every visitor would then share the CDN's few addresses and be limited together.

## When people are refused

| What they see | Meaning | Action |
|---|---|---|
| "Your connection could not be verified" (400) | The address header was missing, repeated or not one public address. The log line `Client address header refused` gives the reason, never the address | One person: they or their software sent a forged header. Everyone: unset `CLIENT_IP_HEADER` |
| "Too many sign-in attempts" (429) | 30 wrong passwords from that network in 15 minutes | Wait. Browsers that have signed in to the account before are not affected |
| "Too many requests from your network" (429) | An hourly limit | Wait, or raise the setting for a known shared network |
| "Registration has reached its limit for today" (429) | One network's 20, or everyone's 50 | Resets at midnight UTC. If demand is real, consider a paid Resend plan before raising it |
| No reset email arrives, and the log says `Password reset email not sent: daily limit` | The account's 5 or everyone's 25 are used | Resets at midnight UTC |

The alert `email_share_used` means the shared daily emails for registration or resets are used up: look for an attack. Rows in `rate_limit_events` hold keyed hashes, so they show how many, never who. Requests for candidate access are counted by organisation number.

## Rolling back the version

The new table is only added, and v21 ignores it: leave it in place. v21's release step refuses a newer database, so return to v21 with `fly machine update`, as in the [runbook](../deployment/release-runbook.md), not `fly deploy`. Unset `CLIENT_IP_HEADER` first: v21 would accept it, but without these checks.
