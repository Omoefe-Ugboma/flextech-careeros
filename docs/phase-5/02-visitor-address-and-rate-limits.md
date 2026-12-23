# Phase 5, workstream 2: visitor addresses and rate limits

Status: design written 2026-12-23, before the code. Results are at the end.

## What is true today (v21)

- `CLIENT_IP_HEADER` is not set in production, so no limit works per visitor address (S-2).
- Registration allows 300 attempts an hour in total. Resend's free plan allows 100 emails a day, so sign-ups alone could use the day's emails and stop password resets (C-3).
- Password-reset requests, verification resends, email and reset links, and invitation links have no limit per address. One unverified account can request a verification email every minute, all day.
- Simultaneous wrong sign-ins from one address are checked before they are counted, so a burst can pass the limit.

## What the official documentation says (read 2026-12-23)

| Question | Answer | Source |
|---|---|---|
| Who sets `Fly-Client-IP`? | Fly's proxy; it is the address the proxy sees | docs.fly.io/networking/request-headers |
| Is a copy sent by the visitor overwritten? | **Not stated** | the same |
| Is `X-Forwarded-For` safe? | No: Fly says to treat it with caution because it can be spoofed | the same |
| With a CDN in front of Fly? | `Fly-Client-IP` is the CDN's address, so all its visitors look like one | the same |
| Can the proxy be bypassed? | Only from an app in the same Fly organisation, over its private IPv6 network | docs.fly.io/networking/private-networking |
| IPv6 visitors | Not stated | |
| Resend's free allowance | 100 emails per **UTC calendar day**, 3,000 a month; received emails count too; then error 429, with no retry by Resend | resend.com/docs: account quotas and limits; usage limits |

Observed from outside, read only: both hostnames resolve directly to Fly. Cloudflare hosts the DNS but no CDN is in front. The app listens on `0.0.0.0` (IPv4 only), so Fly's private IPv6 network cannot reach it directly.

**Open until checked on Fly:** what the app receives when a visitor sends their own `Fly-Client-IP`. Local tests cannot answer this.

## Design

**Address.** Only `Fly-Client-IP` can be configured; startup refuses any other name, `X-Forwarded-For` included. With it set, a request to a limited endpoint needs exactly one such header holding exactly one public address. Missing, repeated, list, malformed, zoned, private or reserved values get 400 and are logged without the value. IPv4 inside IPv6 counts as the IPv4 address. IPv6 counts per /64, which is what one customer usually has, with a limit four times higher per /48.

**Storage.** One new additive table, `rate_limit_events`: a scope, a keyed hash and a time. No email or address. It is in PostgreSQL because limits must survive restarts and be shared by every process; Redis is not needed for this. v21 ignores the table.

**Limits.** Checked and recorded under advisory locks, so simultaneous requests cannot pass them.

| What | Per address | For everyone or per account |
|---|---|---|
| Wrong sign-ins | 30 in 15 minutes | 5 per account in 15 minutes |
| Registration | 10 an hour, 20 a day | 300 attempts an hour; 50 a UTC day |
| Asking for a reset or verification email | 20 an hour | 5 a day per account; 25 reset emails a UTC day |
| Using email, reset or invitation links | 120 an hour | Links are random and long |

**Resend's 100 a day:** 50 for registration and verification, 25 for password resets, and 25 left for invitations, notices and received mail. Sign-ups can no longer stop password resets. When registration's share is used, registration says so before creating an account that could not be verified. When the reset share is used, the answer stays the usual one, because anything else would reveal who has an account; operators get an alert.

**Shared networks.** Successful sign-ins do not count. A browser that has signed in to an account before carries a signed cookie that exempts it, for that account only, from the address limit; the account lock still applies. Someone attacking from an office network therefore cannot lock out colleagues who use their usual browser.

**Not limited:** session refresh and sign-out (limiting them would sign people out; both need a random token), and the public settings and health pages.

## Compatibility and rollback

One additive migration, needing approval at release as always. Settings are optional with safe defaults. Without `CLIENT_IP_HEADER` the per-address limits stay off, as today, and the daily email shares still work.

## Result, 2026-12-23: COMPLETE LOCALLY, not released

| Check | Result |
|---|---|
| Forged, missing, repeated and malformed headers, sent as raw HTTP to the running server | Refused with 400 |
| Changing `X-Forwarded-For`, `X-Real-IP`, `Forwarded`, `CF-Connecting-IP`, cookies and others on every request | Gains no attempts, on all nine limited endpoints |
| 12 password guesses at once from one address, limit 5 | 5 tried, 7 refused |
| 15 registrations at once from 15 addresses, daily share 7 | 7 accepted, 8 refused |
| Server killed and restarted; two servers on one database | Still limited; counted together |
| Attacker on an office address | A colleague's known browser still signs in; a new browser waits |
| Registration share used up | Password resets still sent; nothing revealed about accounts |
| Exact v21 image on the migrated database, restricted role | Smoke check 21 of 21 |
| New image, restricted role, behind a stand-in proxy | Smoke check 21 of 21; live-check script reports SAFE |
| Suites | Backend 2,846 collected, 0 failed (297 skipped, mostly the PostgreSQL tests); PostgreSQL 271; frontend 352; browser 35 |

**Not proven:** what Fly's live proxy does with a forged `Fly-Client-IP`. The stand-in proxy replaces it because it was written to. Only [the live check](../operations/visitor-address-and-rate-limits.md) answers this, and it needs approval.

**Known limits**

- Many addresses together can use up the 50 daily registrations and pause sign-up until midnight UTC. Password resets are protected. A CAPTCHA or a paid Resend plan would reduce this.
- Someone who knows five account addresses can use up the 25 reset emails.
- Invitations are limited per organisation (50 a day), not in total, so two approved organisations could use the remaining 25 emails.
- A browser that has never signed in waits up to 15 minutes if someone on its network used up the sign-in limit.
- Wrong sign-ins spread over many addresses and many accounts are slowed only by the account lock. How much memory many simultaneous password checks need belongs to workstream 4.
