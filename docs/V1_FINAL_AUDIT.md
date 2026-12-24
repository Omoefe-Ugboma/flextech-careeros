# CareerOS v1.0: final engineering audit

2026-12-24. The single audit defined by the [v1.0 milestone](V1_COMPLETION_MILESTONE.md). Local work with synthetic data only. **Nothing in production was read or changed.** It is an internal review, not an independent penetration test.

> **After the audit, 2026-12-24.** The owner accepted the class 2 risks and the recovery targets below, **for a synthetic-data demonstration only: not for real candidates, commercial operation or unrestricted public use.** For D-6 they chose to read one CV at a time. That changed the application, so **the release candidate is now `a1ad5e0`**, not `d6abe60`: [release package, new measurements and results](deployment/release-package-v1.0.md). The rest of this page is the audit as it was made.

## Verdict: ENGINEERING COMPLETE

No development work remains inside the agreed v1.0 boundary. The defects this audit found are fixed and retested, and every acceptance test that can run before a release has passed on one image, with the two limits stated under A-6 and A-10.

**CareerOS v1.0 itself is not complete yet.** The milestone also needs the release, the owner's tasks below and seven stable days in production. None of those has happened. Production still runs v21, without any Phase 5 protection.

| Release candidate | |
|---|---|
| Commit | `d6abe60` (later commits change documents and the CI summary only) |
| Image | `careeros-rel:d6abe60`, `sha256:202313dd4558c628a88ab8e8a163391d7c7456b79cfe8f79d0468f54b620110c` |
| Version | 1.0.0. The tag `v1.0.0` is made only after A-12 passes |
| Database | From `b9e4a6d2f0c5` to `c6e2f8a4d1b9`: two migrations, each adding one table |

## What the audit found and fixed

One round of fixes. No feature was added.

| ID | Severity | Defect | Fix |
|---|---|---|---|
| F-1 | High | A resource-exhaustion weakness in how requests are received | Every request is now bounded, and checked while it arrives |
| F-2 | High | Registration kept the only password-check turn, and a database connection, while waiting for the email provider. With a slow provider everyone's sign-in waited too. **Introduced by workstream 4** | Both are given back before the email is sent. Sign-in during a slow email: 6.3 seconds before, 0.3 after |
| F-3 | Medium | Numbers or characters that the database cannot hold gave a server error on about 60 routes. With the new alerts, a visitor could have raised false CRITICAL alarms | A clear refusal (422). 7,745 hostile requests over every route: no server error |
| F-4 | Medium | Some malformed page addresses gave a server error, without signing in | 404 |
| F-5 | Low | Broken Unicode could be saved in a profile and then break every later reading of it | Refused on arrival |

Permanent tests: `test_request_limits.py`, `test_hostile_values_postgres.py` and `test_serve.py`. Run against the code before the fixes, 11 of them fail.

## Acceptance checklist

| ID | Test | Result | Evidence |
|---|---|---|---|
| A-1 | All suites and CI | **Pass** | Table below |
| A-2 | Every route called as every role | **Pass** | 118 API routes and 6 kinds of visitor, `test_role_matrix.py`. Reading another organisation's data: `test_tenant_isolation.py` |
| A-3 | Upgrade from the v21 database, then v21 on the result | **Pass** | Smoke check 21 of 21 for both versions; uploads, deletion, registration and reset work in both |
| A-4 | Restricted database role | **Pass** | Both versions ran with it. Changing audit rows is refused. The web process no longer holds the owner's connection (v21 does) |
| A-5 | Visitor and AI limits, simultaneous requests and restarts | **Pass** | PostgreSQL tests; the visitor limit still held after the application was killed and restarted |
| A-6 | Busiest moment, three runs | **Pass, with an open risk** | Never killed; at least 109 MB free by the cautious estimate. **With crafted CVs the 64 MB target is not met**: 58 MB this time, 39 MB in workstream 4 (D-6) |
| A-7 | 30 people for 5 minutes | **Pass** | No server errors; at least 89 MB free by the cautious estimate. 8 of 142 sign-ins were asked to try again |
| A-8 | Killed during a CV extraction, a draft and an email | **Pass** | All three at once: the extraction resumed and finished, the email was sent once, the draft was marked interrupted, not billed again, and could be asked for again |
| A-9 | Database and CV files restored together | **Pass in isolation** | 48 of 48 checks. 37 seconds on a busy computer, 25 to 28 before. Not on Neon or Fly (P-5) |
| A-10 | Simulated failure | **Pass to a test receiver** | A real out-of-memory kill was reported. **No alert can reach the owner until a channel is connected** |
| A-11 | Dependency audit and security review | **Pass** | npm and pip audits clean in CI. CVE-2026-156183 is **mitigated, not fixed**; `pypdf` 7.4.2 is still the latest |
| A-12 | After the release | **Not run** | Needs the release |

Free memory is measured on a development computer and corrected for what the live machine's own system uses. It must be read once on Fly.

### Test results

| Suite | Result |
|---|---|
| Backend | 3,057 collected, 0 failed, 311 not run here |
| PostgreSQL | 284 passed |
| Frontend | 353 passed |
| Browser | 35 passed |
| Backend on Linux, as in CI | 4 complete runs, each 2,763 passed and 0 failed |
| CI | [7 of 7 jobs passed](https://github.com/Omoefe-Ugboma/flextech-careeros/actions/runs/51434818590) on `35a9297`, which has the same application code. The run before it failed: see below |

The 311: 284 are the PostgreSQL tests, run separately. 17 need Linux and run in CI. 7 make paid AI calls. 3 are expected failures kept visible: an old matching method kept for comparison, and two for prompt-injection detection below target (AI-3).

**One CI failure is unexplained.** The [first run](https://github.com/Omoefe-Ugboma/flextech-careeros/actions/runs/51427137280) failed in the backend job. The same code then passed in CI, in the 4 Linux runs above and in 50 repeats spread over the timing-sensitive tests, so it is intermittent. GitHub shows that log only to signed-in users, so **the failing test is not known**. The owner can open the run while signed in and read its name. CI now shows the name and reason of a failed test on the public page.

## Requirements

| Requirements | State |
|---|---|
| SR-1, SR-2, SR-5, SR-6, SR-7, RR-1, OR-4 | Met |
| SR-3, SR-4, RR-2, RR-4 | Built and proven locally; met when released and configured |
| RR-3 | Built. Met for the approved test; D-6 open |
| OR-1 | Built; needs a channel and an outside monitor |
| OR-2 | Met in isolation |
| OR-3, OR-5 | **Open: owner** |

The seven workstreams were checked against their documents. The gaps found: the release order was spread over several guides (now below), and workstream 4 did not test a slow email provider (F-2).

## Every open risk, classified

### 1. Blocks v1.0

| Risk | What closes it |
|---|---|
| Phase 5 is not in production. This includes v21's weakness when many people sign in at once (D-4), and S-1, S-2, C-3, P-8 and D-5 | The release and its settings |
| F-1 to F-5 are not in production | The same release |
| Nobody is told when production fails (P-2) | Alert channel and outside monitor |
| Encrypted backups are on one computer (B-1, OR-3) | Owner copies them elsewhere |
| OpenAI's hard limit and Fly's alert are not confirmed (C-1, C-2, OR-5) | Owner sets them |

### 2. Operational risks to accept for the synthetic demonstration

**These need the owner's written acceptance. Listing them here is not acceptance.**

| Risk | Note |
|---|---|
| D-6: crafted CVs at the busiest moment miss the 64 MB target | **Unresolved.** The application stayed up in both tests. Options: one CV at a time (free, slower) or 1 GB ($3.41 a month more) |
| B-4: CV files have no independent copy | Up to a day of uploads can be lost, or all of them with the Fly account |
| B-2, P-5: dumps are made by hand; no restore rehearsed on Neon or Fly | Neon keeps 6 hours |
| B-5, P-7: a restore undoes later deletions and withdrawn consent | Repeated by hand |
| D-2: `pypdf` has no fixed release | Contained by the memory limit |
| P-1: one machine | A failure or a release interrupts everyone |
| S-6: registering an existing address again answers faster | Accepted earlier |
| B-3: four older backups are not encrypted | Kept until the owner approves deletion |
| A large CV can time out at the busiest moment | It is kept and can be retried |

### 3. Before real candidates or commercial use

G-1, G-2, G-4, N-1 (retention, legal holds, privacy notice); AI-3, AI-4, AI-5 (injection, accuracy, fairness); SEC-1, SEC-2, SEC-3 (penetration test, administrator second factor, malware scan). B-2, B-4, B-5, P-5 and D-6 must then be closed, not only accepted. [Release conditions](deployment/real-data-release.md).

### 4. Optional, outside v1.0

A second machine, object storage, a job queue, pages in the administrator's organisation list, the Docker image-store switch.

## Release prerequisites, in order

Each step that changes production needs approval. Stop at the first failure.

| # | Step | Who |
|---|---|---|
| 1 | Decide the items in the next section; copy the encrypted backup elsewhere; set the OpenAI and Fly limits | Owner |
| 2 | Confirm production is still v21 at `b9e4a6d2f0c5`. New Neon branch, CV volume snapshot, and an encrypted backup ending in `BACKUP VERIFIED` | Owner, with help |
| 3 | Push the exact image above and check its digest | Release |
| 4 | Stage `MIGRATION_APPROVED_REVISION=c6e2f8a4d1b9`, deploy, run the smoke check | Release |
| 5 | Create the restricted role and switch to it: [guide](security/database-security.md) | Release |
| 6 | Set `CLIENT_IP_HEADER=Fly-Client-IP` and check it at once: [guide](operations/visitor-address-and-rate-limits.md) | Release; owner tests by phone |
| 7 | Set `ALERT_WEBHOOK_URL`, send a test alert, start the outside monitor (every 4 hours): [guide](operations/monitoring-and-incident-response.md) | Owner and release |
| 8 | A-12, then the tag `v1.0.0` and an acceptance record | Release |
| 9 | Seven consecutive stable days. **Not claimed until they have passed** | Owner |

**Settings that arrive with the image, as defaults in code:** AI limits of $0.50 a day and $4.00 a month (`AI_DAILY_BUDGET_USD=0` stops all AI), a 15-second query limit, one password check at a time, daily email shares, request size limits, and resource checks. `fly.toml` needs no change. **Settings that must be added:** steps 5, 6 and 7. Until then those protections are off.

**Way back:** unset `CLIENT_IP_HEADER`, then return to v21 with `fly machine update`, not `fly deploy`: v21's release step refuses the newer database. v21 ran correctly on the migrated database in A-3.

## Decisions only the owner can make

1. Approve the release: commit, image, two migrations, way back.
2. Accept the risks in class 2 in writing, or choose an option for D-6.
3. Recovery targets. Proposed: lose at most 24 hours of CV files, and be back within 4 working hours.
4. Alert channel, outside monitor, who is contacted and how fast.
5. Where the backup copy is kept, and later whether the four older backups may be deleted.
6. OpenAI hard limit ($5 suggested) and Fly alert ($4 suggested).

## After this audit

The milestone's [freeze](V1_COMPLETION_MILESTONE.md#8-the-freeze) applies: no new phase and no new feature. Work moves to the [learning programme](learning/README.md).
