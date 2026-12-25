# Demo account access

Status: built and tested in December 2026. The entrance is switched off by default.

![The sign-in page with the four people](screenshots/demo-sign-in.png)

## Why view-only

A demo password shared with visitors would let any of them change the data, use paid AI, send email or lock
the others out. Different passwords would not help, and blocking changes alone would not stop AI spending,
because some pages that only show data can also use AI. So the server refuses all of it.

## How it works: view-only demo accounts, opened without a password

1. **"Explore the demo" on the sign-in page** offers four people:

   | Choice | Account | Shows |
   |---|---|---|
   | Experienced candidate | Amara Vossbury | Full dashboard, matches, applications, interview preparation |
   | New candidate | Jonah Whitlowe | CV waiting for review, one unreadable CV |
   | Recruiter | Idris Fenmoor | Jobs, candidates who share a profile |
   | Company administrator | Rosalind Tembrook | Team, invitations, organisation |

   The server accepts only these four. The other nine accounts fill the platform and cannot be opened by visitors.

2. **No password is shared, because visitors never get one.** Every account gets its own random password of 256 bits. It is hashed, then discarded, so nobody knows it and it is never printed, stored or committed.

3. **If one person needs a password,** the owner runs `python -m scripts.demo_credentials issue <address>`. It shows a new password once, and only on a terminal. The account stays view-only. `python -m scripts.demo_credentials close --execute` replaces every demo password with an unknown one.

4. **Demo accounts are view-only, enforced on the server.** Any request that would change something is refused with "This demo account is view-only", except signing out and renewing the session. The rule is in the one place every signed-in request passes through, so new features are covered from the start.

5. **Demo accounts cannot use AI.** The shared function that counts every user's AI request refuses them. This covers the evidence pages too. Crash recovery ends a demo account's unfinished work without AI. Site-wide spending limits do not change.

6. **No email goes to demo addresses.** Password reset, verification and notice emails to `demo.example.com` are not sent, and an existing reset link no longer works. The visitor sees the same answer as before. Registering with such an address is refused.

7. **No administration.** The platform administrator role has no effect on a demo account, such an account cannot be opened, and the command that grants the role refuses demo addresses.

8. **Limits.** A demo session ends after 2 hours. One visitor address can start 20 an hour, and the site 300 a day.

   **Visitors are kept apart.** Many people share one account, so the device list shows only the visitor's own session. Downloading the account's data is refused, because that file lists other sessions.

9. **An off switch.** `DEMO_LOGIN_ENABLED` is off by default. Turning it on in production is a separate approval.

## How an account is recognised

By its address: verified, and ending in `demo.example.com`, which nobody can receive email on or verify. The two older demo accounts are named individually. No database change is needed.

## Accounts from the first demo seed

`seed_demo.py` creates one candidate and one employer. Both follow the same view-only rules. The candidate uses the
`DEMO_PASSWORD` secret, for the release checks; the employer gets a password nobody knows.

## The four experiences

**Experienced candidate, Amara**

![Amara's dashboard](screenshots/amara-dashboard.png)

**New candidate, Jonah**

![Jonah's dashboard](screenshots/jonah-dashboard.png)

**Recruiter, Idris**

![Idris's dashboard](screenshots/idris-home.png)

**Company administrator, Rosalind**

![Rosalind's dashboard](screenshots/rosalind-home.png)

**A refused change:** Rosalind tries to invite someone. No invitation is made and no email is sent.

![The refused invitation](screenshots/demo-change-refused.png)

[On a phone](screenshots/demo-phone.png)

## What visitors lose

They cannot upload a CV, run a match or draft an application as a demo person. They can still register an account of their own, under today's limits. For an interview, the owner can show those actions from their own account.

## Alternatives considered

| Option | Why not |
|---|---|
| 13 separate passwords, given out | Visitors could still email strangers, spend AI money and damage the data |
| A private copy of the data for each visitor | Allows editing, but needs copying, cleaning up and much more code |
| Allow some changes, such as saving a job | Visitors would see and undo each other's changes |

## What changed

| Area | Change |
|---|---|
| Sign-in | One new endpoint, `POST /api/v1/auth/demo`, and one rule in the existing session check |
| AI counting, crash recovery, email, registration, reset links, data export, administrator command | One check in each |
| Seed commands | Random password for each account; the showcase no longer uses `DEMO_PASSWORD` |
| New command | `scripts/demo_credentials.py` |
| Website | The choice on the sign-in page, and a "view-only" message |

No new service, paid resource or database migration.

## What the tests prove

`backend/tests/test_demo_accounts.py` and `frontend/e2e/demo.spec.ts`:

- Every changing endpoint, listed automatically from the application, refuses all demo accounts.
- Every AI path refuses them, evidence pages included.
- No email is produced for any demo address by any route.
- Only the four listed people can be opened, and nothing can be opened with the switch off.
- Administration and other organisations stay closed.
- Ordinary accounts behave exactly as before.
- No two accounts share a password, and none appears in output or logs.
