# Release package: CareerOS v1.0 (`a1ad5e0`)

**Status, 2026-12-24: PREPARED, NOT DEPLOYED. Waiting for the owner's explicit deployment approval.** Production still runs v21. Synthetic data only. Basis: the [final audit](../V1_FINAL_AUDIT.md). Run every command from the repository root, in PowerShell. **Current status of each prerequisite: [checklist](release-day-checklist-v1.0.md).**

## 1. What will be released

| Item | Value |
|---|---|
| Commit | `a1ad5e0` on `rebuild-v2`, checked out in `..\careeros-release-a1ad5e0` |
| Image | `careeros-rel:a1ad5e0`, digest `sha256:e5c5494dea8420b4952865a060aa45d008ff3e378cd0803e7fd2c5834e85df95`. **Not yet in Fly's registry** |
| Digest Fly will report | `sha256:51b20166682c85e08a8fbe7dade4ebad024934e86e6a5a93fe0fbe6f35ae065c` (the image inside it) |
| Migrations | `b9e4a6d2f0c5` → `a7d3c9e1f5b8` → `c6e2f8a4d1b9`. Each adds one empty table; no existing row changes |
| `fly.toml` | Identical to v21 |
| Replaces the audited `d6abe60` | One change to the application: one CV is read at a time (D-6) |

**Production, read on 2026-12-24 without changing anything:** v21, database `b9e4a6d2f0c5` with 34 tables, demo mode, real data not approved, permanent deletion off, no visitor-address header, no alert channel.

## 2. Before deployment

| # | Item | State | Who |
|---|---|---|---|
| 1 | Operational risks and recovery targets accepted, synthetic demonstration only | Done 2026-12-24 | Owner |
| 2 | One CV at a time, measured | Done: [results](#6-evidence-for-one-cv-at-a-time) | Claude |
| 3 | CV snapshot | **A new one is needed within the hour before deployment.** Spare from 2026-12-24: `vs_eY5Z6NPok0e5t7Kzyky9`, kept 5 days | Claude |
| 4 | Encrypted backup | The one from 2026-12-23 12:34 UTC passes its checksum: `prod-20261223T123302Z.dump.gpg`, `95ee1a30b520b15cc19f3be7c54a5e4f98533c1f121849b4f5497652eed4619e`. **Release-day backup: `prod-20261224T130440Z`**, verified 2026-12-24 | **Owner** |
| 5 | **Second copy of that new backup, away from this computer** | **Not done. Blocks the release** | **Owner** |
| 6 | Neon branch `before-c6e2f8a4d1b9` | Done 2026-12-24, about 08:59 UTC: `br-wild-sound-bjq2irv6`, from `production`, data and schema, never expires | Claude, approved by the owner |
| 7 | OpenAI: $5 hard limit, $3 alert | Confirmed 2026-12-24 | Owner |
| 8 | Fly: $4 alert | Created and confirmed 2026-12-24 | Claude, approved by the owner |
| 9 | Deployment approved in writing | **Not given** | **Owner** |

### Commands for the owner

**Backup** (4). It asks for the passphrase and must end with `BACKUP VERIFIED`:

```powershell
& "C:\Program Files\Git\bin\bash.exe" deploy/backup-production.sh "C:\Users\HP\Desktop\Interview\REA\careeros-backups"
```

**Second copy** (5). Set the destination, for example a USB drive, first. It copies the newest encrypted backup with its checksum and manifest, overwrites nothing, and checks the copy:

```powershell
$to = Read-Host "Folder on the other device"
```

```powershell
$from = "C:\Users\HP\Desktop\Interview\REA\careeros-backups"; $f = Get-ChildItem "$from\*.dump.gpg" | Sort-Object Name | Select-Object -Last 1; $n = $f.Name -replace '\.dump\.gpg$',''; "$n.dump.gpg","$n.dump.gpg.sha256","$n.manifest.json" | ForEach-Object { if (Test-Path "$to\$_") { "Already there, not overwritten: $_" } else { Copy-Item "$from\$_" $to } }; if ((Get-FileHash "$to\$n.dump.gpg").Hash -eq (Get-Content "$from\$n.dump.gpg.sha256").Split(' ')[0]) { "COPY VERIFIED: $n" } else { "COPY FAILED" }
```

A copy in a cloud folder also counts, if it survives the loss of this computer. Keep the passphrase somewhere else: without it the copy is useless, and together they protect nothing.

**Neon branch** (6). It holds the data as it was when the branch was made. If production's data changes before the release, make another from `production` with a new name; **set Auto-delete to Never, because the form suggests 1 day.**

**CV snapshot** (3), within the hour before deployment:

```powershell
fly volumes snapshots create vol_rklzom1gdzgz1y2v --app careeros-demo
```

## 3. Deployment and configuration, in order

**Each step needs the owner's approval. Stop at the first failure.**

| Step | Purpose | Expected effect | Check | Way back |
|---|---|---|---|---|
| A. Push the image | Puts it in Fly's registry | None on the site | The digest matches section 1 | None needed |
| B. Deploy with both migrations | v1.0 | A few minutes offline: writes are blocked for the [final comparison](release-day-checklist-v1.0.md#4-release-day-in-order), then the version is replaced. AI limits ($0.50 a day, $4 a month), 15-second query limit, size limits, one sign-in check and one CV at a time all become active | Below | Section 4 |
| C. Restricted database role | The application can no longer change audit history or tables | Creates `careeros_app`; about 10 seconds of interruption | `restricted as designed`, then the smoke check | Point `DATABASE_URL` back to the owner's pooled address ([command](release-runbook.md#entering-secret-values-safely-windows-powershell-51)) |
| D. Visitor addresses | Limits for each visitor | About 10 seconds of interruption. People on one network share its limits | `SAFE`, then the owner signs in from a phone on mobile data | `fly secrets unset CLIENT_IP_HEADER --app careeros-demo` |
| E. Alert channel | Problems reach the owner | About 10 seconds of interruption | The owner sees the test message | `fly secrets unset ALERT_WEBHOOK_URL --app careeros-demo` |
| F. Outside monitor | Notices when the site is down | One visit every 4 hours | The owner receives the provider's test message | Pause the monitor |

**A. Push**

```powershell
fly auth docker
```

```powershell
docker tag careeros-rel:a1ad5e0 registry.fly.io/careeros-demo:rel-a1ad5e0
```

```powershell
docker push registry.fly.io/careeros-demo:rel-a1ad5e0
```

**B. Deploy**

```powershell
fly secrets set --stage --app careeros-demo MIGRATION_APPROVED_REVISION=c6e2f8a4d1b9
```

Then one command takes the site offline, compares, deploys, compares again and starts v1.0 ([what it checks](release-day-checklist-v1.0.md#4-release-day-in-order), step 7b):

```powershell
& "C:\Program Files\Git\bin\bash.exe" deploy/compare-production.sh "C:\Users\HP\Desktop\Interview\REA\careeros-backups\prod-20261224T130440Z.manifest.json" 28359bd2ea033cd14d490894915ee18c47337176106b6aaf438f389ca819ed79 --release
```

```powershell
fly ssh console --app careeros-demo -C "python -m scripts.smoke_check https://fextechcareeros.com"
```

```powershell
& "C:\Program Files\Git\bin\bash.exe" deploy/check-release.sh
```

It must end with `RELEASE CHECKS PASSED`. It includes the smoke check, run from this computer: after step D neither can sign in from inside the machine. Also check: `fly image show` gives the digest in section 1; `/health/ready` is 200; `/api/v1/config` says `demo`; the banner is unchanged; an upload without the synthetic-data confirmation is refused; the database is at `c6e2f8a4d1b9` with 36 tables.

**C. Restricted role**

```powershell
& "C:\Program Files\Git\bin\bash.exe" deploy/create-app-role.sh
```

```powershell
fly secrets deploy --app careeros-demo
```

```powershell
fly ssh console --app careeros-demo -C "python -m scripts.database_role check"
```

**D. Visitor addresses.** Run the second command at once after the first:

```powershell
fly secrets set CLIENT_IP_HEADER=Fly-Client-IP --app careeros-demo
```

```powershell
Push-Location backend; .venv\Scripts\python -m scripts.check_visitor_address https://fextechcareeros.com; Pop-Location
```

**E and F:** section 5.

**After the last step:** read the free memory once at rest, run the smoke check again, then tag `v1.0.0` and write the acceptance record. The seven days start then. **They are not claimed until they have passed.**

## 4. Rollback

Roll back if `/health/ready` fails for 5 minutes, sign-in fails, one organisation can see another's data, or server errors repeat.

- **The release step refuses, or the deployment fails before the new version starts:** the script compares again; if nothing was changed it puts v21 back online. Check the image and database revision first.
- **After the migrations:** use the commands below. **Never `fly deploy` with v21:** its release step refuses the newer database.

Only if step D was done, first:

```powershell
fly secrets unset CLIENT_IP_HEADER --app careeros-demo
```

Then return to v21:

```powershell
fly machine update d8d97e70f256d8 --app careeros-demo --image registry.fly.io/careeros-demo:rel-f485da0 --yes
```

It changes the image only and keeps memory, volume and automatic stop. Then turn traffic on and start it; neither does harm if it was already done:

```powershell
fly machine uncordon d8d97e70f256d8 --app careeros-demo
```

```powershell
fly machine start d8d97e70f256d8 --app careeros-demo --wait
```

Expected: `fly image show --app careeros-demo` reports `sha256:96d2e0fed2684c34e35c294e2d00d4007d8c28ea55d8f60d4f08d45494dabdf1`, `/health/ready` is 200 and the smoke check passes.

**Checked on 2026-12-24, without running it:** the tag is in Fly's registry and is exactly the image that production runs; the machine id, the syntax and the behaviour were read in the installed `fly` 0.5.38 and its source. **Not tested on Fly:** the image change itself. Leave the two new tables: v21 ignores them. v21 works with either database role. Both were tested locally. A rollback also brings back v21's weaknesses, so it is a short stop, not a place to stay. Restoring data is a separate decision.

## 5. Monitoring, prepared but not connected

Providers' pages read 2026-12-24.

| | Alerts from the application | Outside monitor |
|---|---|---|
| Suggested | Slack, Free plan, one incoming webhook | UptimeRobot, Free plan |
| Cost | $0. The Free plan allows 10 apps and keeps 90 days of messages | $0, no card. 50 monitors; its terms allow commercial use |
| Why | It uses the message format the application already sends | It allows hourly checks, a 30-second limit and email alerts |
| Sees | Severity, a fixed text, a count, the machine's id. No personal data | The public address only |
| Not proven | That Slack accepts our three extra fields: its documentation does not say. The test message decides | How quickly its email arrives |

**The owner:** create a private Slack workspace and channel; at api.slack.com create an app, turn on Incoming Webhooks and add one to the channel; install Slack on a phone and set that channel to notify for every message. **The address is a secret: do not paste it in chat or in a document.**

**Then, with approval.** The address is typed at a hidden prompt and refused if it is not a Slack webhook:

```powershell
$s = Read-Host -AsSecureString "Slack webhook address"; $v = (New-Object System.Management.Automation.PSCredential "x", $s).GetNetworkCredential().Password.Trim(); Remove-Variable s; if ($v -like 'https://hooks.slack.com/services/*') { "ALERT_WEBHOOK_URL=$v" | fly secrets import --app careeros-demo } else { "Refused (empty or not a Slack webhook): secret left unchanged" }; Remove-Variable v
```

```powershell
fly ssh console --app careeros-demo -C "python -m scripts.send_test_alert"
```

It passes only when the owner sees the message on the phone.

**UptimeRobot settings:**

| Setting | Value |
|---|---|
| Type and address | **Keyword**, `https://fextechcareeros.com/health/ready`. Not HTTP(s): on the Free plan that asks with HEAD, which this address answers with 405, so it would report the site as down ([UptimeRobot](https://uptimerobot.com/knowledge-hub/monitoring/what-is-http-monitoring/), read 2026-12-24) |
| Keyword | `"status":"ready"`; alert when it does **not** exist |
| Interval | **4 hours to start with. The default of 5 minutes would use up Neon's allowance and take the site down.** UptimeRobot's pages do not say whether 4 hours is offered: if it is not, do not save the monitor, and decide first |
| Timeout | 30 seconds |
| Notify | The owner's email, and the phone app if wanted |

**Neon's allowance:** the owner moved the quiet week to after the release, so 4 hours is an estimate on the safe side. [Calculation, daily readings and when to stop](release-day-checklist-v1.0.md#3-neon-compute-hours).

An outage can go unnoticed for about 4 hours, or 8 if the provider waits for a second failure. In the first week, compare Neon's compute hours with the [estimate](../operations/monitoring-and-incident-response.md#connecting-a-channel-owner-not-done-needs-approval).

## 6. Evidence for one CV at a time

Image `a1ad5e0`, 472 MB, no swap, one CPU. Every CV crafted to use as much memory as possible, uploaded by 3 people while 10 sign in and 2 ask AI questions. "Likely" and "cautious" are the two estimates of what the live machine's own system needs.

| Run | CVs at once | Most used | Free (likely) | Free (cautious) | 64 MB target |
|---|---|---|---|---|---|
| 1 | 1 | 292 MB | 121 MB | 86 MB | Met |
| 2 | 1 | 284 MB | 129 MB | 94 MB | Met |
| 3 | 1 | 290 MB | 123 MB | 88 MB | Met |
| Same image, old setting | 2 | 326 MB | 87 MB | **52 MB** | Not met |

No run was killed or gave a server error. The normal peak now leaves at least 138 MB, and 30 people for 5 minutes 120 MB (cautious). **These are measurements on a development computer. The live machine must be read after the release.**

**What it costs.** Reading takes turns, and a CV waits at most 20 seconds for its own. If the turn does not come, the file is kept and its owner presses retry.

| Test | Not read at the first attempt because the reader was busy |
|---|---|
| Normal peak, three runs | 1 of 16 |
| 30 people for 5 minutes, a large CV about every 4 seconds | **44 of 74** (none with two at a time in the final audit) |

For a demonstration with few visitors this should be rare. **Before real use at that rate, uploads need a larger machine or a proper queue.** A longer wait is not a safe shortcut: the upload request stays open while the CV is read.

## 7. Test results

On commit `a1ad5e0` and its image, 2026-12-24.

| Test | Result |
|---|---|
| Backend | 3,059 collected, 0 failed (the PostgreSQL tests run separately). With the corrected test below, complete on Linux: 2,766 passed, 0 failed |
| PostgreSQL | 284 passed |
| Frontend; browser | 353 passed; 35 passed |
| Upgrade from v21's database, both database roles, v21 on the upgraded database, unapproved migration refused | All 18 checks as expected; smoke check passed on both versions |
| Application killed during a CV, a draft and an email | Passed |
| Crash alert to a test receiver | Arrived. The low-memory warning did not come first: memory ran out faster than it is read, a [known limit](../operations/monitoring-and-incident-response.md#known-limitations) |
| Recovery of database and CV files | 48 of 48 checks, 47 seconds |
| CI | Must pass 7 of 7 on the pushed commits: [runs](https://github.com/Omoefe-Ugboma/flextech-careeros/actions) |

The [first CI run](https://github.com/Omoefe-Ugboma/flextech-careeros/actions/runs/51532389121) failed: a test that runs only on Linux still expected two CV readers. It now checks both settings, each with its own memory ceiling. Tests are not part of the image, so the image did not change.

**Checked again later on 2026-12-24**, on a development computer, without contacting the site:

| Check | Result |
|---|---|
| Image against commit | 267 application files, none different in content. 254 have Windows line endings, because the image was built from a Windows checkout; the start script does not. All tests above ran on this image |
| Settings in the image | Version 1.0.0, demo mode, real data not approved, permanent deletion off, one CV at a time, AI limits $0.50 and $4.00, 15-second query limit, pypdf 7.4.2, exact demo warning present |
| Migrations | One head, `c6e2f8a4d1b9`; two new files since v21, no old one changed |
| `fly.toml` | The same as v21's |
| Upgrade, both database roles, v21 on the upgraded database | 18 of 18 as expected; smoke check 21 of 21 on both versions |
| Image to return to | Fly runs `sha256:96d2e0fe…`, which is the image inside `sha256:54095397…` in section 4 |

One CI failure from the audit is still [unexplained](../V1_FINAL_AUDIT.md#test-results).
