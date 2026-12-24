# Phase 5, workstream 4: memory, query time limits and performance

Status: **COMPLETE LOCALLY 2026-12-23, not released.** Since 2026-12-24 one CV is read at a time, by the owner's decision, and the target is met for crafted CVs too: [measurements](../deployment/release-package-v1.0.md#6-evidence-for-one-cv-at-a-time). The figures below are with two at a time. Nothing in production was changed.

## How it was measured

`backend/scripts/load_test.py` runs the real production image in a container with production's limits: 472 MB of memory (what a 512 MB Fly machine offers), no swap, one CPU, and the settings in `fly.toml`. PostgreSQL 18, synthetic people and a stand-in AI that takes 3 seconds run beside it. Memory is read from the kernel about 50 times a second, from outside the container.

**Free memory** is 472 MB, less the most the container used, less what the machine's own system needs. That last part is an estimate from one reading of the live machine, so two figures are given: 59 MB (likely) and 94 MB (cautious).

| Scenario | What happens at once |
|---|---|
| `signins` | Everyone signs in at the same moment, again and again |
| `peak` | 10 simultaneous sign-ins, 3 people uploading large CVs (2 are read at a time), 2 asking AI questions |
| `hostile` | The same, with every CV crafted to use as much memory as possible |
| `mixed` | 30 people browsing, signing in, registering, uploading, asking and drafting |

## What was wrong, and the fix

| Finding | Fix |
|---|---|
| Each password check needs 64 MB by design, and any number could run together. Memory therefore grew with the number of people signing in | Checks take turns: one at a time, up to 20 waiting, for up to 20 seconds. Beyond that the answer is "CareerOS is busy" (503), before anything is counted or changed. **The strength of the password hashing is unchanged** |
| Sign-in held a database connection while checking the password. An AI draft held one for up to 10 seconds while waiting for a free AI slot; 9.7 seconds was measured | Both now wait without a connection |
| The limit on slow queries was built but off | On: 15 seconds. A stopped query, or no free connection, gives 503 "busy" instead of a server error |
| Found later, by the final audit: registration kept its password turn while waiting for the email provider | The turn and the connection are given back first ([F-2](../V1_FINAL_AUDIT.md)) |
| `/health` needed a free worker thread. If all were busy, Fly could restart a healthy machine | It no longer needs one |
| The data export ran 4 queries for each application and one for each job, and built the whole file, CVs included, in memory | One query for each kind of record (sharing history: one page of 100 at a time, as before). Beyond 1 MB the file is on disk |
| The administrator's organisation list ran 2 to 4 queries for each organisation | One query for all administrators |
| A busy answer at sign-in told people to check their password | It now says the service is busy |

No database migration, no new dependency, no new service.

## Results: memory

Limit 472 MB; target at least 64 MB free. The peak was run three times and the 5-minute test twice.

| Test | Most used | Free (likely) | Free (cautious) | Server errors |
|---|---|---|---|---|
| 10 sign-ins at once | 184 MB | 229 MB | 194 MB | 0 |
| 30 sign-ins at once | 190 MB | 223 MB | 188 MB | 0; 27 of 90 told to try again |
| Peak, run 1 | 257 MB | 156 MB | 121 MB | 0 |
| Peak, run 2 | 265 MB | 148 MB | 113 MB | 0 |
| Peak, run 3 | 263 MB | 150 MB | 115 MB | 0 |
| 30 people for 5 minutes, run 1 | 272 MB | 141 MB | 106 MB | 0 |
| 30 people for 5 minutes, run 2 | 282 MB | 131 MB | 96 MB | 0 |
| Peak with hostile CVs | 339 MB | 74 MB | **39 MB** | 0 |

**The approved peak and the 5-minute test pass with either figure.** The hostile case is harder than the approved test. It stayed up, but **it does not meet the 64 MB target**: the cautious figure is 39 MB. It is kept as an unresolved capacity risk, D-6 in the [risk register](../operations/risk-register.md).

**No memory leak was found.** In the second 5-minute run the least memory in use, minute by minute, was 113, 144, 162, 172, 162 and 153 MB: it rises as the application warms up, then falls again. Five minutes cannot rule out a very slow leak; the seven days of observation after the release will.

## Results: speed

30 people for 5 minutes, on one CPU, first run / second run. AI times include the 3-second stand-in for each call. The second run was slower throughout; the computer was doing other work before it, but the cause was not established.

| Action | Requests | Typical | 95% within | Refused as busy |
|---|---|---|---|---|
| Open a page | 1,027 / 815 | 0.2 / 0.9 s | 1.2 / 3.3 s | 0 / 0 |
| Sign in | 170 / 122 | 1.9 / 6.5 s | 12.6 / 20.3 s | 8 / 10 |
| Register | 59 / 60 | 2.0 / 8.0 s | 12.9 / 22.5 s | 0 / 4 |
| Upload and read a CV | 84 / 60 | 21.5 / 28.4 s | 37.6 / 53.9 s | Stored but not read, to be retried: 18 / 13 |
| AI question | 108 / 65 | 19.5 / 20.5 s | 29.1 / 31.0 s | 45 / 13 |
| AI draft | 45 / 36 | 12.0 / 11.4 s | 13.9 / 20.9 s | 8 / 10 |
| Health check | 281 / 263 | 0.03 / 0.09 s | 0.2 / 0.4 s | 0 / 0 |

The site stays up, but at 30 busy people it is slow: **the single CPU and the two AI calls allowed at a time are the bottleneck**, not memory or the database. Fly's shared CPU is slower than the one used here. With 40% of a CPU, 10 simultaneous sign-ins all succeeded in at most 10.3 seconds.

## Results: database

- **Connections:** all 15 were in use at the busiest moment and nobody was refused. The longest any request kept one without using it fell from 9.7 seconds to between 1.7 and 2.7. None was left open after any run, so no leak was found. The pool stays at 5 + 10: one CPU cannot use more.
- **Slow queries:** 52 of the 57 read endpoints were timed against a database far larger than today's (5,000 people and jobs, 50,000 rows in each log table). The other five, which need an organisation with access to a candidate or an AI call, were not. No single statement took more than 50 ms. Only the two pages below were slow, because of the number of statements, not any one of them. **No index was added, because no measurement called for one.**

| Page | Statements before | After | Time before | After |
|---|---|---|---|---|
| Data export | 2,216 | 320 | 6.2 s | 2.9 s |
| Organisation list, 250 waiting | 1,259 | 5 | 2.0 s | 0.05 s |

The 300 statements left in the export read one person's 10,000 sharing events, 100 at a time: an extreme made for this test. An ordinary export needs about 20.

With Neon each statement is also a trip over the network, so fewer statements help more there than these local times show. The time limit itself adds one short statement to each transaction.

- **Why 15 seconds:** hundreds of times longer than the slowest statement measured, and shorter than the 30 seconds a request may wait for a connection. Waiting for a lock counts towards it. Migrations are not affected.

## Is the machine large enough?

**Yes, for the approved v1.0 tests; not proven for hostile CVs (D-6). No upgrade is recommended for the demonstration.** By the cautious figure, the approved peak leaves at least 113 MB free and the 5-minute test 96, against a target of 64.

| Option | Cost in London | When |
|---|---|---|
| Keep 512 MB | $4.19 a month if it never stops; today it stops when idle | **Recommended** |
| Read one CV at a time (`CV_PARSE_MAX_PROCESSES=1`) | Free; CVs queue at busy times | **Chosen by the owner, 2026-12-24** |
| 1 GB | $7.60 a month if it never stops: $3.41 more | Before real candidates, or if production's free memory falls below 64 MB |

Prices from Fly's own page, read 2026-12-23, before tax.

## Permanent tests

| Test | Where it runs |
|---|---|
| `test_busy_limits.py`: turns, refusals that change nothing, no connection held while waiting, busy answers, health check, real memory of 10 checks at once | Every run; the memory test on Linux (CI) |
| `test_busy_limits_postgres.py`: 30 people on 3 connections; every connection returns; a stopped query is answered as busy | CI, with PostgreSQL |
| `test_query_counts.py`: statements do not grow with the data; exports are complete | Every run |
| `test_load_tool.py`: the load tool touches only its own containers | Every run |
| `scripts/load_test.py` | By hand before a release, because it needs Docker and several minutes |

To repeat the approved tests, from `backend`:

```powershell
python -m scripts.load_test --image IMAGE --scenario peak --seconds 45
python -m scripts.load_test --image IMAGE --scenario mixed
```

It exits with an error if the application is killed, answers with a server error, leaves a connection open, or has less than 64 MB free (`--os-mb 94` applies the cautious figure).

## Test results

| Suite | Result |
|---|---|
| Backend | 2,922 collected, 0 failed, 303 skipped (mostly the PostgreSQL tests, which run separately) |
| PostgreSQL | 276 passed |
| Frontend | 353 passed |
| Browser | 35 passed |
| v21 image on the new database, restricted role | Smoke check 21 of 21 |
| New image, restricted role | Smoke check 21 of 21; workstreams 1 to 3 rechecked |

## Known limits

- Measured on a development computer, not on Fly. The free memory on the live machine must be read once after the release.
- Password checks run one at a time, so a flood of sign-ins delays real ones until the queue refuses them. The visitor limits from workstream 2 are the protection against that, and need `CLIENT_IP_HEADER`.
- **At the busiest moment a large CV may not be read within its 20-second limit**, because sign-ins compete for the one CPU. In repeats on 2026-12-23, 2 of 5 timed out in each of two runs. The file is kept and its owner can try again.
- The administrator's organisation list has no pages. It is quick with 500 organisations.
