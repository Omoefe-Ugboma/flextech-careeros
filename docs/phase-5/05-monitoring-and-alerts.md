# Phase 5, workstream 5: error monitoring and alerts

Status: **COMPLETE LOCALLY 2026-12-23, not released and not connected.** Nothing in production was changed, no alert provider was contacted, and no real channel exists yet. What each alert means and what to do: [runbook](../operations/monitoring-and-incident-response.md).

## What went undetected

| Found in v21 | Now |
|---|---|
| An alert was sent once. If that failed it was lost, and the next 15 minutes were muted | Kept until accepted, retried for 24 hours, in order |
| A crash, or running out of memory, was never reported. In a crash loop other alerts repeated at every start | Reported at the next start. Cooldowns survive restarts |
| A database failure was reported only if something called `/health/ready` | Background work notices it within about 2 minutes, without a visitor |
| Only 5 server errors in 5 minutes counted: on a quiet site a permanent fault could go unseen | A single unexpected error is reported, with its route |
| A rejected OpenAI key, a used-up quota or an outage only marked records as failed | Reported: at once if every request is refused, otherwise after repeated failures |
| Failed verification, reset and invitation emails were only logged | The same |
| Requests turned away as busy, missing settings, failing or dead background work: only logged | Reported |
| Memory, disk space and stuck workers were not watched | Checked every 2 seconds (disk: every minute) |
| A download that broke half way counted as a success | Counted as an error |
| **A successful alert would have written the channel's secret URL into the logs**, because the HTTP library logs every address it calls. It never happened: no channel was set | That logging is off |

## Design

- `app/core/alerts.py` holds one table of 20 conditions (19 problems and a test): severity, fixed text, first step and threshold. `app/core/ops_watch.py` is one small thread that watches resources. The rest is one-line reports where failures already were handled.
- State is one small file and a marker in `storage/ops`, on the existing volume. **No migration, dependency, service or cost.**
- Reporting never waits for the network and never raises into the code that reports. A full or unwritable disk, or a damaged state file, only loses the memory of past alerts.
- `python -m scripts.send_test_alert` proves that a channel works.
- v21 ignores the new files, so it remains the way back.

## Evidence: drills in isolation

The production image ran with production's memory limit (472 MB) and `fly.toml` settings, on a network with no internet access, with a throwaway PostgreSQL 18 and an HTTPS test receiver. All keys and data were synthetic.

| Failure caused | Result |
|---|---|
| AI provider unreachable, 3 CV uploads | Uploads stored; one `ai_failing` |
| Email provider unreachable, 3 resets and 3 registrations | Requests succeeded; one `email_failing` |
| A database table missing, 6 requests | One `server_error` naming `/api/v1/jobs/{job_id}`, one `server_errors` |
| Memory filled while the receiver was down | `memory_low` (40 MB free) and its `[RESOLVED]` arrived after the receiver returned |
| Database stopped, no visitors | `database_unreachable` after 104 seconds; `[RESOLVED]` about 2 minutes after it returned |
| **Real out-of-memory kill** (the limit on simultaneous password checks was raised for this test only) | Container restarted once by itself; one `unclean_restart` |
| 3 more kills in a row | No further message; 3 recorded as held back |
| Normal stop and start | Not reported as a crash |
| v21 started on the same volume | Ready |
| Search of all messages and logs for the passwords, keys, webhook address, names, emails and CV text used | None found |

**Found by the drill and fixed:** after the receiver's outage, `[RESOLVED]` arrived before the alert it resolved. Messages now keep their order; a permanent test covers it.

**A limit the drill showed:** in the real out-of-memory kill, memory filled faster than the 2-second check, so `memory_low` was not sent first. Only the crash was reported.

## Permanent tests

`backend/tests/test_alert_delivery.py`, with a receiver on this computer (`alert_receiver.py`), runs in every CI run. It covers thresholds, repeats, recovery messages, retries, order, restarts, damaged state, privacy, each kind of failure, and the real application killed and restarted as a separate process. One test fails if an alert is missing from the runbook. Tests can never reach a real channel.

## Test results

| Suite | Result |
|---|---|
| Backend | 3,005 collected, 303 skipped (mostly the PostgreSQL tests, which run separately). 1 failed in the full run, a new test; see below |
| PostgreSQL | 276 passed |
| Frontend | 353 passed |
| Browser | 35 passed |
| v21 image on the new database, restricted role | Smoke check 21 of 21 |
| New image, restricted role | Smoke check 21 of 21; workstreams 1 to 4 rechecked |
| Busiest moment repeated 3 times with the new image | Never killed; at least 64 MB free by the cautious estimate |

**Two of the new tests were unreliable on a heavily loaded computer, and were corrected.** One did not wait for the restarted application; the other read the state file while Windows was replacing it. The application was not at fault, and no assertion was removed. The part of the suite that had failed then passed in full, and the alert tests passed 10 times in a row under load.

## Known limits

- **Nobody is notified until the owner approves a release, a channel and an outside monitor.** [What that needs](../operations/monitoring-and-incident-response.md).
- An application that is down cannot report it; only an outside monitor can. On Neon's Free plan it should check hourly, so an outage may take up to 2 hours to be noticed.
- No real provider was tested, including whether it accepts the extra fields in the message.
- Tested in containers, not on Fly. The first real test alert is part of the release (A-12).
- **Crafted CVs at the busiest moment were an unresolved capacity risk when this was written; since mitigated** (D-6 in the [risk register](../operations/risk-register.md)): 39 MB free by the cautious estimate, against a target of 64. The new low-memory alert would report it; it does not solve it.
