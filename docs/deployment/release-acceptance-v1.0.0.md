# Production acceptance record: v1.0.0 (`a1ad5e0`)

**Status: DRAFT. Released on 2026-12-24 and under observation; not accepted yet.** Synthetic data only. Real candidate data and commercial recruitment are not approved and stay blocked. Times are UTC.

## What is running

| Item | Value |
|---|---|
| Fly | App `careeros-demo`, one machine `d8d97e70f256d8` (London), 512 MB, health check passing |
| Commit | `a1ad5e01ff03ae2f36a511f0892d217b79a6f994`. Later commits change release scripts, one test and documents, not the application |
| Image | `rel-a1ad5e0`, `sha256:e5c5494dea8420b4952865a060aa45d008ff3e378cd0803e7fd2c5834e85df95`. Fly reports the image inside it, `sha256:51b20166682c85e08a8fbe7dade4ebad024934e86e6a5a93fe0fbe6f35ae065c` |
| Database | `c6e2f8a4d1b9`, 36 tables; the application connects as `careeros_app` |
| Data mode | `demo`; `REAL_DATA_RELEASE_APPROVED` is `False` |
| Went online | 2026-12-24 17:53:58, after about three and a half minutes offline |

## Recovery points

| Item | Value |
|---|---|
| Encrypted backup | `prod-20261224T130440Z`: exact match with production immediately before the migrations |
| Second copy | The owner's OneDrive: downloaded, decrypted and restored in memory, `SECOND COPY VERIFIED` |
| CV snapshot | `vs_VoLBz4wKJRyLTjbAApzJR`, 17:42:06, kept 5 days |
| Neon branch | `before-c6e2f8a4d1b9`, does not expire |
| Way back | v21 with [`fly machine update`](release-package-v1.0.md#4-rollback). **Never run on Fly** |

## Acceptance test A-12

| Check | Result |
|---|---|
| Smoke check | PASS, 21 of 21, also from outside after the last setting |
| Visitor address on Fly | PASS, `SAFE`; the owner signed in from a phone over mobile data |
| Database role | PASS, `restricted as designed` |
| One test alert reaches the owner | **PENDING**: the Slack webhook is connected (2026-12-24, valid format, read by the application), but sending the test needs the owner's approval |

Also passed: `RELEASE CHECKS PASSED` (280 to 283 MB of memory free at rest, demo mode, one CV at a time, AI limits $0.50 and $4.00, six CV upload rules, nothing stored) and the exact warning banner.

CI: 7 of 7 on the later commits of the branch. The first run on the release candidate failed on one outdated test, [explained here](release-package-v1.0.md#7-test-results); tests are not in the image.

## Open before the tag `v1.0.0`

- [x] Alert channel connected, 2026-12-24
- [ ] The owner approves one test alert and sees it on the phone
- [ ] Outside monitor running, and its test message seen
- [ ] The owner approves the tag

## Limits of this evidence

- The seven-day observation has not started; its start is to be agreed. **It is not claimed until it has passed.**
- Not tested on Fly: the rollback to v21, a successful CV upload on v1.0, and memory under load.
- Uploads are often not read at the first attempt when many arrive at once (D-7).
- CVE-2026-156183 is mitigated, not fixed.
- Whose the other members and service accounts of the OpenAI account are is not known. Nothing was changed.
- No independent penetration test.
