# Prerequisites and release-day checklist: CareerOS v1.0

**Status, 2026-12-24: NOT READY. Deployment is not approved.** Production stays on v21. Commands for the release itself are in the [release package](release-package-v1.0.md).

"Confirmed" means that it was seen in the provider's own page, command or file on the date given. What someone remembers does not count.

## 1. Prerequisites

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | CI for the release preparation | **Confirmed** | [Run 51550927089](https://github.com/Omoefe-Ugboma/flextech-careeros/actions/runs/51550927089): 7 of 7 jobs, commit `29e64de` |
| 2 | OpenAI: $5 hard limit, $3 alert | **Confirmed** | 2026-12-24, OpenAI's Limits page: $5.00, "Limit enforced", alerts at $3, $4.80 and $5; $0.02 used this month. The live application's key belongs to that organisation and project. **Open: who receives the alerts, and who else can use or change the account** (section 2) |
| 3 | Fly: $4 alert | **Confirmed** | Created 2026-12-24 with the owner's approval; `fly billing alert` then showed $4.00, not reached. It goes to the organisation's only administrator (the owner) and its billing email. **Open: the billing email is shown only in the dashboard** |
| 4 | Slack account and channel | **Pending** | |
| 5 | UptimeRobot account, no monitor yet | **Pending** | |
| 6 | Neon branch `before-c6e2f8a4d1b9` | **Confirmed** | Seen in Neon's console, never expires |
| 7 | Neon's allowance is enough for the outside monitor | **Pending** | Quiet week not started: section 3 |
| 8 | New encrypted backup | **Pending** | Release day only |
| 9 | Second copy, away from this computer | **Blocked** until 8 is done | |
| 10 | CV snapshot | **Pending** | A new one on release day: section 4 |
| 11 | Written deployment approval | **Pending** | |

## 2. Spending controls

**OpenAI** ([guide](https://developers.openai.com/api/docs/guides/spend-limits)). platform.openai.com → Settings → Organization → Limits → Spend. Three things must be visible:

1. Monthly spend limit: $5.
2. **"Enforce a hard limit" is on.** Without it, $5 is only a notification.
3. An alert at $3.

The limit covers the whole organisation. On 2026-12-24 its project had **three members**: their use counts towards the same $5, and an administrator among them could change the limit. The owner should check Settings → Organization → People, and who receives the alerts.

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

**During the seven days:** close every CareerOS tab, run no tests against the live site, and do not release. Once a day at about the same time, open the Neon console → `my-neon-project` → Usage → Compute, and write the figure here. Reading it does not wake the database; the SQL editor and the Tables page do.

| Day | Date and time | Compute hours in total | Since the day before |
|---|---|---|---|
| 0 | | | |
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

**A quiet week and the week after a release cannot be the same measurement unless nobody tests.** Until the monitor is on, nobody is told when the site cannot start. v1.0 cannot be called complete before the monitor works (OR-1).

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
- [ ] **7. Release:** steps A to F of the [release package](release-package-v1.0.md#3-deployment-and-configuration-in-order), one approval at a time

**When the CV snapshot must be new:** always on release day, and again if the release moves by more than an hour or a CV was uploaded or deleted since. The one from 2026-12-24 06:34 UTC (`vs_eY5Z6NPok0e5t7Kzyky9`) is a spare and expires about 29 December. Snapshots are kept 5 days, so the release-day one is gone before the seven days of observation end; Fly's daily ones continue.

**Never delete or overwrite** a backup, branch or snapshot during this work.
