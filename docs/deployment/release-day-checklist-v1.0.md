# Prerequisites and release-day checklist: CareerOS v1.0

**Status, 2026-12-24: NOT READY. Deployment is not approved.** Production stays on v21. Commands for the release itself are in the [release package](release-package-v1.0.md).

"Confirmed" means that it was seen in the provider's own page, command or file on the date given. What someone remembers does not count.

## 1. Prerequisites

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | CI for the release preparation | **Confirmed** | [Run 51550927089](https://github.com/Omoefe-Ugboma/flextech-careeros/actions/runs/51550927089): 7 of 7 jobs, commit `29e64de` |
| 2 | OpenAI: $5 hard limit, $3 alert | **Confirmed** | 2026-12-24, OpenAI's Limits page: $5.00, "Limit enforced", alerts at $3, $4.80 and $5; $0.02 used this month. The live application's key belongs to that organisation and project. The account the owner signed in with is the only one marked Owner (section 2) |
| 2a | OpenAI: who the other accounts belong to | **Not identified**: open risk, does not block a synthetic demonstration | The owner's answers, 2026-12-24: the other personal account is a member but not an owner or administrator, and whose it is is **not confirmed**; both service accounts are **not identified**. No member, service account or key is changed. The $5 limit covers whatever they use |
| 3 | Fly: $4 alert | **Confirmed** | Created 2026-12-24 with the owner's approval; `fly billing alert` then showed $4.00, not reached. It goes to the organisation's only administrator (the owner) and its billing email. **Open: the billing email is shown only in the dashboard** |
| 4 | Slack: workspace, private channel `careeros-alerts`, phone notification seen. No webhook yet | **Pending: not started** | The owner's answer, 2026-12-24: workspace, channel and phone test not yet done. Needed for step E and the `v1.0.0` tag, not for steps A to D |
| 5 | UptimeRobot: account, email verified, **no monitor** | **Pending: not started** | The owner's answer, 2026-12-24: account not yet verified, empty list not yet confirmed. Needed for step F, not for steps A to E |
| 6 | Neon branch `before-c6e2f8a4d1b9` | **Confirmed** | Seen in Neon's console, never expires |
| 7 | Neon's allowance is enough for the outside monitor | **Pending** | Started 2026-12-24 09:33 UTC, ends 2026-12-31: section 3 |
| 8 | New encrypted backup | **Pending** | Release day only |
| 9 | Second copy, away from this computer | **Blocked** until 8 is done | |
| 10 | CV snapshot | **Pending** | A new one on release day: section 4 |
| 11 | Written deployment approval | **Pending** | |
| 12 | Release candidate checked again | **Confirmed** | 2026-12-24: [results](release-package-v1.0.md#7-test-results) |

## 2. Spending controls

**OpenAI** ([guide](https://developers.openai.com/api/docs/guides/spend-limits)). platform.openai.com → Settings → Organization → Limits → Spend. Three things must be visible:

1. Monthly spend limit: $5.
2. **"Enforce a hard limit" is on.** Without it, $5 is only a notification.
3. An alert at $3.

The limit covers the whole organisation. On 2026-12-24 Settings → Organization → People showed one Owner (the project's owner), one other personal account without that mark, and two service accounts, which are keys for programs and not people. Whatever they use counts towards the same $5. **Who the other three belong to is not known** until the owner confirms it. Nothing was changed. The page does not say who receives the alerts.

A small amount can still go over, because enforcement is not instant. When the limit is reached, AI features stop until the next month; everything else works.

**Fly** ([guide](https://docs.fly.io/about/billing)). Fly dashboard → Billing → the organisation → Spend Alert. It sends an email at 90% and at 100% ($3.60 and $4). **It stops nothing.** To read it:

```powershell
fly billing alert
```

Seen on 2026-12-24: December's use is $0.31, covered by a welcome credit of which $0.69 is left. **That credit expires on 26 December 2026.** Later use is charged to the card.

## 3. Neon: the quiet week

Free plan: 100 compute hours for each billing period. **When they run out, the database stops and the site is down** until the next period or a paid plan.

**What uses it.** The database costs 0.25 for each hour awake. Every visit, including a bot's, wakes the machine for about 6 minutes, and Neon sleeps about 5 minutes after that. **A signed-in CareerOS page left open calls the application every minute, so nothing sleeps.**

**Starting point:** 17.86 hours used from 19 to 24 December, about 3.7 a day. That period includes two releases and their testing.

**During the seven days:** close every CareerOS tab, run no tests against the live site, and do not release. Once a day at about the same time, open the Neon console → `my-neon-project` → Usage → Compute, and write the figure here. Reading it does not wake the database; the SQL editor and the Tables page do. The figure is updated late, so read it at about the same time each day. If the total falls, a new billing period has begun: write that down and count from the new figure.

| Day | Date and time | Compute hours in total | Since the day before |
|---|---|---|---|
| 0 | 2026-12-24 09:33 UTC | 17.86 | |
| 1 | | | |
| 2 | | | |
| 3 | | | |
| 4 | | | |
| 5 | | | |
| 6 | | | |
| 7 | | | |

**Decision.** Average of the seven days × 30, plus 46 for an hourly monitor:

| Average a day | Month with an hourly monitor | Decision |
|---|---|---|
| Up to 1.1 | Up to 80 | Hourly checks |
| 1.1 to 2.2 | About 80 with a check every 4 hours | Every 4 hours (about 12 hours of use a month) |
| More | Over 80 | No monitor on the Free plan. Find the traffic, or consider the paid plan: $0.106 an hour, so about $16 for 150 hours (owner decision) |

If the total passes **70** before the period ends, stop optional use and decide at once. The console's Billing page shows when the period ends; that date is not confirmed yet.

**The owner chose to measure before the release**, so the earliest release is after the reading on 2026-12-31. Until then v21 keeps its known weaknesses. Any release or test on the live site restarts the week.

Until the monitor is on, nobody is told when the site cannot start. v1.0 cannot be called complete before the monitor works (OR-1).

## 4. Release day, in order

Do 1 to 5 within an hour before deploying. If more than an hour passes, or anyone changes data, repeat 2 to 4.

- [ ] **1. Quiet.** Nobody uses the site. Production is still v21 and `/health/ready` is 200
- [ ] **2. CV snapshot**, then its status must be `created`

  ```powershell
  fly volumes snapshots create vol_rklzom1gdzgz1y2v --app careeros-demo
  ```

  ```powershell
  fly volumes snapshots list vol_rklzom1gdzgz1y2v --app careeros-demo
  ```

- [ ] **3. Encrypted backup.** The owner types the passphrase in their own terminal. It must end with `BACKUP VERIFIED`

  ```powershell
  & "C:\Program Files\Git\bin\bash.exe" deploy/backup-production.sh "C:\Users\HP\Desktop\Interview\REA\careeros-backups"
  ```

- [ ] **4. Second copy**, with the copy command in the [release package](release-package-v1.0.md#commands-for-the-owner). For a USB drive: eject it and plug it in again, so that the drive is read and not the computer's memory. For a cloud folder: wait until it says it is synchronised, and check on the provider's website that three files are there. Then check it, with the folder of the copy as the second one. It must end with `SECOND COPY VERIFIED` and count 34 tables

  ```powershell
  & "C:\Program Files\Git\bin\bash.exe" deploy/check-backup-copy.sh "C:\Users\HP\Desktop\Interview\REA\careeros-backups" $to
  ```

- [ ] **5. Neon branch.** If production's data changed since 2026-12-24 08:59 UTC, make another from `production` with a new name, Auto-delete set to Never
- [ ] **6. Approval.** The owner approves the deployment in writing, naming `a1ad5e0`
- [ ] **7. Release:** section 5

**When the CV snapshot must be new:** always on release day, and again if the release moves by more than an hour or a CV was uploaded or deleted since. The one from 2026-12-24 06:34 UTC (`vs_eY5Z6NPok0e5t7Kzyky9`) is a spare and expires about 29 December. Snapshots are kept 5 days, so the release-day one is gone before the seven days of observation end; Fly's daily ones continue.

**Never delete or overwrite** a backup, branch or snapshot during this work.

## 5. The release

Commands and way back for each step: [release package](release-package-v1.0.md#3-deployment-and-configuration-in-order). **One approval at a time. Stop at the first failure.**

| What | Exact value |
|---|---|
| Commit | `a1ad5e0` |
| Image to push | `sha256:e5c5494dea8420b4952865a060aa45d008ff3e378cd0803e7fd2c5834e85df95` |
| Digest that Fly reports afterwards | `sha256:51b20166682c85e08a8fbe7dade4ebad024934e86e6a5a93fe0fbe6f35ae065c` |
| Database before and after | `b9e4a6d2f0c5` → `c6e2f8a4d1b9`, through `a7d3c9e1f5b8` |
| Image to return to (v21) | `sha256:54095397aac6cfd15b34c705ebaedd8b6d7635a152797cb2ba035bcbdef8a9ae` |

**A. Image**

- [ ] Pushed as `rel-a1ad5e0`; the push reports the digest above

**B. Deploy and migrate**

- [ ] `MIGRATION_APPROVED_REVISION=c6e2f8a4d1b9` staged; no other setting changed
- [ ] Deployment ended without an error; start and finish time written down
- [ ] `fly image show` reports the digest above; `/health/ready` is 200
- [ ] Database at `c6e2f8a4d1b9`, 36 tables
- [ ] Smoke check: 21 passed, 0 failed
- [ ] `/api/v1/config` says `demo`; the banner reads exactly "Demo: synthetic data only. Do not upload a real CV or personal information."; an upload without the synthetic-data confirmation is refused

**C. Restricted database role**

- [ ] Role created and its connection staged; no password was shown
- [ ] After the restart, the role check says `restricted as designed`
- [ ] Smoke check again: 21 passed

**D. Visitor-address limits**

- [ ] `CLIENT_IP_HEADER=Fly-Client-IP` set, and the check run at once: `SAFE`
- [ ] The owner signs in from a phone on mobile data. If it is refused, or the check says `NOT SAFE`: unset it at once

**E. Alerts**

- [ ] The owner creates the Slack webhook and types it at the hidden prompt. It is never pasted in chat
- [ ] The test alert arrives on the owner's phone

**F. Outside monitor**, only with the interval decided in section 3

- [ ] The monitor is set to that interval, not to 5 minutes, and its test message arrives

**After A to E**

- [ ] The live machine's free memory is read once and written down (target: at least 64 MB)
- [ ] `python -m scripts.ai_spend` reports the limits $0.50 a day and $4.00 a month
- [ ] Logs watched for 30 minutes: no repeated errors
- [ ] Tag `v1.0.0` and acceptance record
- [ ] Seven-day observation started. **Not claimed until it has passed**

**Go back to v21 if** `/health/ready` fails for 5 minutes, sign-in fails, one organisation can see another's data, or server errors repeat. If step D was done, unset `CLIENT_IP_HEADER` first. Then:

```powershell
fly machine update d8d97e70f256d8 --app careeros-demo --image registry.fly.io/careeros-demo@sha256:54095397aac6cfd15b34c705ebaedd8b6d7635a152797cb2ba035bcbdef8a9ae --yes
```

- [ ] `fly image show` reports `sha256:96d2e0fed2684c34e35c294e2d00d4007d8c28ea55d8f60d4f08d45494dabdf1`: the image inside the one above
- [ ] `/health/ready` is 200 and the smoke check passes on v21. Leave the new tables. **Never `fly deploy` v21:** its release step refuses the newer database
