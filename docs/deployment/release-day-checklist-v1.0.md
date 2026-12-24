# Prerequisites and release-day checklist: CareerOS v1.0

**Status, 2026-12-24: **v1.0 was deployed on 2026-12-24 at 17:53 UTC**: [result](#release-result-2026-12-24).** Production stays on v21. Commands for the release itself are in the [release package](release-package-v1.0.md).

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
| 6 | Neon branch `before-c6e2f8a4d1b9` | **Confirmed** | Seen in Neon's console, never expires. At 10:30 UTC no production row had been added or updated since it was made |
| 7 | Neon's allowance is enough for the outside monitor | **Moved to after the release** by the owner, 2026-12-24 | Needed for step F only: section 3 |
| 8 | New encrypted backup | **Confirmed** | `prod-20261224T130440Z`, read 2026-12-24 13:10 UTC, `BACKUP VERIFIED`, SHA-256 `c1a8a93684299b17ef58eeb17996c39283d0570efcfd5757a77cf69fb7732ccb`. Exact match with production at 14:34 and 14:37 UTC: 34 tables, 329 rows, all contents, 146 indexes, 113 constraints, 8 triggers, 5 functions, 32 sequences. Compared once more just before deployment: section 4 |
| 9 | Second copy, away from this computer | **Confirmed** | `SECOND COPY VERIFIED`, 2026-12-24 14:39 UTC. Downloaded from the owner's OneDrive website; all three files identical to the originals; decrypted with the owner's passphrase and restored in memory: `EXACT MATCH`. Columns fingerprint `28359bd2ea033cd14d490894915ee18c47337176106b6aaf438f389ca819ed79`, the same as production's |
| 10 | CV snapshot | **Confirmed** | `vs_VoLBz4wKJRyLTjbAApzJR`, 2026-12-24 17:42:06 UTC, 10 minutes before the deployment; kept 5 days |
| 11 | Written deployment approval | **Confirmed** | 2026-12-24, for steps 1 to 7 |
| 12 | Release candidate checked again | **Confirmed** | 2026-12-24, twice: [results](release-package-v1.0.md#7-test-results). At 10:30 UTC: same digest, 18 of 18 rehearsal checks, production healthy on v21 at `b9e4a6d2f0c5`, demo mode |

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

## 3. Neon: compute hours

Free plan: 100 compute hours for each billing period. **When they run out, the database stops and the site is down** until the next period or a paid plan.

**What uses it.** The database costs 0.25 for each hour awake. Every visit, including a bot's, wakes the machine for about 6 minutes, and Neon sleeps about 5 minutes after that. **A signed-in CareerOS page left open calls the application every minute, so nothing sleeps.**

**Readings before the release, 2026-12-24:** 17.86 at 09:33 UTC, 18.38 at 10:30 UTC. That is about 3.7 a day since 19 December, a period that includes two releases and their testing.

**The owner moved the quiet week to after the release** (2026-12-24). What follows from that:

- Normal use is **not known** on release day. The monitor's interval is an estimate until the week ends.
- The quiet week and the seven days of observation run together. Release work on the first day is not normal use, so day 0 is read after the last release step.
- The monitor's own use is known and is subtracted.
- **At the old rate of 3.7 a day the allowance would run out in about 22 days even without a monitor.** A quiet site should use far less, but this is not measured.

**Interval, calculated from 81.6 hours left and 26 days to 19 January** (one month after the project was created; Neon's page does not show the date, so this is an assumption):

| Interval | Monitor uses | Left for everything else |
|---|---|---|
| 5 minutes (the default) | About 6 a day | **Nothing: the site would stop within about 14 days** |
| 60 minutes | About 1.5 a day | 1.6 a day |
| **4 hours: start with this** | About 0.4 a day | 2.7 a day |

With 4 hours, an outage can go unnoticed for about 4 hours, or 8 if the provider waits for a second failure. The application's own alerts to Slack do not depend on this interval, but they cannot report a site that does not start.

**During the seven days:** close every CareerOS tab except for planned checks. Once a day, open the Neon console → `my-neon-project` → Usage → Compute, and write the figure here. That page does not wake the database; the SQL editor and the Tables page do. If the total falls, a new billing period has begun.

| Day | Date and time | Compute hours in total | Since the day before | Without the monitor |
|---|---|---|---|---|
| 0 | After the last release step | | | |
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |
| 4 | | | | |
| 5 | | | | |
| 6 | | | | |
| 7 | | | | |

**Decision after day 7**, from the average without the monitor:

| Average a day | Decision |
|---|---|
| Up to 1.1 | Hourly checks are possible |
| 1.1 to 2.2 | Stay at 4 hours |
| More | Pause the monitor and find the traffic, or consider the paid plan: $0.106 an hour, so about $16 for 150 hours (owner decision) |

**Do not wait for day 7 if** the total passes **70**, or one day without release work uses more than 3: pause the monitor and decide at once.

## 4. Release day, in order

The CV snapshot must be less than an hour old at deployment. **The database backup no longer has a time limit.** On 2026-12-24 the owner replaced it with an exact comparison (step 7), on these conditions: everything is compared; nothing can be written between the comparison and the deployment; any difference stops the release and needs a new verified backup; the check of the second copy stays a separate requirement.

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

- [ ] **4. Second copy**, with the copy command in the [release package](release-package-v1.0.md#commands-for-the-owner). For a USB drive: eject it and plug it in again, so that the drive is read and not the computer's memory. For a cloud folder: wait until it says it is synchronised, and check on the provider's website that three files are there. Then check it, with the folder of the copy as the second one. It restores the copy in memory and compares it with its manifest. It must end with `EXACT MATCH` and `SECOND COPY VERIFIED`. Keep the columns fingerprint that it prints

  ```powershell
  & "C:\Program Files\Git\bin\bash.exe" deploy/check-backup-copy.sh "C:\Users\HP\Desktop\Interview\REA\careeros-backups" $to
  ```

- [ ] **5. Neon branch.** Compare the backup's row counts and dates again. If production's data changed since 2026-12-24 08:59 UTC, make another from `production` with a new name, Auto-delete set to Never
- [ ] **6. Approval.** The owner approves the deployment in writing, naming `a1ad5e0`
- [ ] **7a. Offline drill** (needs approval; the site is offline for a minute or two). Fly's traffic block has only been tested against a stand-in. This proves it on the real application **before** anything else changes: offline, checked from outside, and back online on v21. It must end with `DRILL PASSED`; if not, nothing is deployed

  ```powershell
  & "C:\Program Files\Git\bin\bash.exe" deploy/compare-production.sh "C:\Users\HP\Desktop\Interview\REA\careeros-backups\prod-20261224T130440Z.manifest.json" --drill
  ```

- [ ] **7b. Offline, final comparison, deployment and migrations, as one command** (same approval). First push the image and stage the migration approval (section 5, A and B). Wait 3 minutes after the drill. Then:

  ```powershell
  & "C:\Program Files\Git\bin\bash.exe" deploy/compare-production.sh "C:\Users\HP\Desktop\Interview\REA\careeros-backups\prod-20261224T130440Z.manifest.json" 28359bd2ea033cd14d490894915ee18c47337176106b6aaf438f389ca819ed79 --release
  ```

  | It does | It goes on only if |
  |---|---|
  | Checks the machine | There is exactly one, on v21's image |
  | Turns off traffic and stops the machine: requests, both background workers and the start-up seed are one process there | Fly reports `stopped` and `cordoned`; both addresses refuse requests; requests do not start it |
  | Compares production with the backup | Everything matches. For 20 seconds before, during and 11 seconds after, no row was written in this database and no other session had a transaction open |
  | Deploys at once: `fly deploy` runs the two migrations and then replaces the version. **It leaves a stopped machine stopped, without a health check** | It ends without an error, with the approved image |
  | Compares again before the new version starts | The new version is stopped and blocked, before and after this comparison. If Fly started it too early, it is stopped again and the release ends there. Everything in the backup is still there unchanged. This shows a write made between the comparison and the migrations |
  | Turns traffic on and starts v1.0 | Both addresses answer `/health/ready` |

  It ends with `DEPLOYED`. **Any failure stops it.** If nothing was changed, v21 goes back online by itself. After the migrations the site stays offline until the rollback (section 5) or a decision.

  **Neon rule, from the start of 7a until the owner is told that the release is finished:** nobody opens Neon's SQL editor or Tables page, resets or restores a branch, or connects any other program to the production database. Neon cannot block its owner, so this is a rule and not a lock. The comparisons detect a write; they do not prevent it.
- [ ] **8. Release:** section 5

**When the CV snapshot must be new:** always on release day, and again if the release moves by more than an hour or a CV was uploaded or deleted since. The one from 2026-12-24 06:34 UTC (`vs_eY5Z6NPok0e5t7Kzyky9`) is a spare and expires about 29 December. Snapshots are kept 5 days, so the release-day one is gone before the seven days of observation end; Fly's daily ones continue.

**Never delete or overwrite** a backup, branch or snapshot during this work.

**Site does not come back** after the drill or a failed comparison, with v21's database still unchanged: deploy v21 again. This is safe only **before** the migrations.

```powershell
fly deploy --config ..\careeros-release-f485da0\fly.toml --app careeros-demo --ha=false --image registry.fly.io/careeros-demo:rel-f485da0
```

**One table is not ours.** Production has 34 tables, of which 33 belong to CareerOS v21. `playing_with_neon` (10 rows) is not made by any migration; its name is that of Neon's sample table. It is harmless, it is in the backup, and it stays. After the release: 36 tables.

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
- [ ] The command in section 4, step 7b, ended with `DEPLOYED`; start and finish time written down
- [ ] `fly machine list --app careeros-demo` shows one machine. If the site is not online, these two put it back:

  ```powershell
  fly machine uncordon d8d97e70f256d8 --app careeros-demo
  ```

  ```powershell
  fly machine start d8d97e70f256d8 --app careeros-demo
  ```

- [ ] `fly image show` reports the digest above; `/health/ready` is 200
- [ ] Release checks: health check passing, 512 MB machine, at least 64 MB free, demo mode, one CV at a time, AI limits, database at `c6e2f8a4d1b9` with 36 tables, and six files that break a CV upload rule all refused. It must end with `RELEASE CHECKS PASSED`; it stores no file

  ```powershell
  & "C:\Program Files\Git\bin\bash.exe" deploy/check-release.sh
  ```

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

**F. Outside monitor**, starting at 4 hours (section 3)

- [ ] The monitor is set to 4 hours, not to 5 minutes, and its test message arrives

**After A to E**

- [ ] The release checks pass once more; free memory written down (target: at least 64 MB)
- [ ] `python -m scripts.ai_spend` reports the limits $0.50 a day and $4.00 a month
- [ ] Logs watched for 30 minutes: no repeated errors
- [ ] Tag `v1.0.0` and acceptance record
- [ ] Neon day 0 read and written in section 3
- [ ] Seven-day observation started. **Not claimed until it has passed**, so on release day the status is "released, under observation"

**Go back to v21 if** `/health/ready` fails for 5 minutes, sign-in fails, one organisation can see another's data, or server errors repeat. If step D was done, unset `CLIENT_IP_HEADER` first. Then run this, and the two commands that put the site back online:

```powershell
fly machine update d8d97e70f256d8 --app careeros-demo --image registry.fly.io/careeros-demo:rel-f485da0 --yes
```

- [ ] `fly image show` reports `sha256:96d2e0fed2684c34e35c294e2d00d4007d8c28ea55d8f60d4f08d45494dabdf1`: v21, exactly what ran before the release
- [ ] `/health/ready` is 200 and the smoke check passes on v21. Leave the new tables. **Never `fly deploy` v21:** its release step refuses the newer database

## Release result, 2026-12-24

Times in UTC. Every step passed at the first attempt.

| Step | Result |
|---|---|
| Offline drill | `DRILL PASSED`, 17:47. The traffic block and the return of v21 work on Fly |
| Image | Pushed; the registry reports `sha256:e5c5494dea8420b4952865a060aa45d008ff3e378cd0803e7fd2c5834e85df95` |
| Migration approval | Staged; v21 did not restart |
| Final comparison, site offline | `EXACT MATCH` with `prod-20261224T130440Z`: 34 tables, 329 rows, no write, no open transaction |
| Deployment and migrations | 17:52:27. `b9e4a6d2f0c5` → `c6e2f8a4d1b9`, 36 tables. Before v1.0 started: everything in the backup unchanged |
| Site online with v1.0 | 17:53:58, after about three and a half minutes offline. Fly reports `sha256:51b20166682c85e08a8fbe7dade4ebad024934e86e6a5a93fe0fbe6f35ae065c` |
| Smoke check; release checks | 21 passed, 0 failed; `RELEASE CHECKS PASSED`. 280 MB free, at rest |
| Restricted role | The application connects as `careeros_app` and cannot create tables: `restricted as designed`. Both checks passed again, 283 MB free |
| Visitor addresses | `SAFE`: 25 forged requests were counted together, the last 6 refused |
| Sign-in from a phone on mobile data | **PASSED**, confirmed by the owner: dashboard, profile, CV processing and activity shown, warning visible |
| Checks after step D | At 18:43 the release check stopped at the demo sign-in (400). Cause: it ran inside the machine, whose own address is not public, and the application refuses that by design. Visitors were not affected. The check now signs in from outside: 21 passed, 0 failed, `RELEASE CHECKS PASSED` |

**Not done:** the rollback to v21 was not needed and stays **untested on Fly**. A successful CV upload on Fly was not tried. The alert channel, the outside monitor, the tag `v1.0.0` and the seven days are open.
