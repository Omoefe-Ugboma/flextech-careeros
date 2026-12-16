# Phase 4.1 offline implementation report

- **Date:** 2026-12-16
- **Plan:** `phase-4.1-implementation-plan.md`, Revision 2. SHA-256 `27cb67a3ebd6020e54f05411e133c266002555b7ee6d9b0c7917d5f313c832b1`.
- **Authority:** implemented on the project owner's instruction to proceed quickly ("move and finish the project as soon as possible"), using the plan's recommended decisions D1–D8. Revision 2 had not received independent approval; this report is for that review.
- **Not done:** no API key was accessed, no OpenAI call was made, and nothing is staged or committed.
- **Still gated:** live verification (§6 of the plan) needs prerequisite S-0, the key, and approval of each live run. Real candidate data needs prerequisite P-0.

## What was built

| Plan item | Implementation |
|---|---|
| P1 `store=False`; no user identifier | `openai_client.parse_structured`, the only call path for all three operations and the check script. It sends `store=False`, `max_output_tokens`, and `metadata={"operation": …}`; never `safety_identifier` or `user` |
| P2 data-only rule | added to both extraction prompts (existing wording kept) |
| C1 output cap and truncation | `OPENAI_EXTRACTION_MAX_OUTPUT_TOKENS` = 4000, `OPENAI_GENERATION_MAX_OUTPUT_TOKENS` = 3000. An `incomplete` status, a missing parsed output, or `LengthFinishReasonError` raises inside the attempt and is never retried or returned |
| C2 input limits | `OPENAI_MAX_CV_CHARS` = 60000 and `OPENAI_MAX_JOB_CHARS` = 30000. `OPENAI_MAX_INPUT_TOKENS` = 40000 is compared against the UTF-8 byte size of model, input and schema. Over a limit, `AIInputTooLargeError` is raised before any request |
| C3 concurrency | `OPENAI_MAX_CONCURRENT_CALLS` = 4 and `OPENAI_SLOT_WAIT_SECONDS` = 10. The slot is taken before the helper thread starts and released by that thread only when the request ends. With no slot free: `AIBusyError` (`ai_busy`), and no request is sent |
| §2.5 retries | The SDK's own retries stay at 0. Quota and billing 429s are never retried (`provider_quota_exhausted`); 400, 401, 403, 404 and 422 were already not retried |
| O1–O3 logging | One `AI request` line per attempt, using the `ATTEMPT_LOG_FIELDS` allowlist only. Unexpected errors log `traceback_frames` (file:line:function), never the message or a full traceback |
| K2 check script | `scripts/check_openai_config.py`. Without `--live` there is no client and no network. With `--live` it makes exactly one call: 64 output tokens, no retries |
| K3 | `backend/.env.example` documents the new settings, with no secrets |
| K4 models | `OPENAI_EXTRACTION_MODEL` and `OPENAI_GENERATION_MODEL`, falling back to `OPENAI_MODEL`, then to `gpt-4.1-mini`. Values are trimmed and must match `[A-Za-z0-9._:-]{1,100}`; anything else stops start-up with an error naming the setting |
| §2.6 parsing | `text_extractor.run_in_child`: a spawned child process, terminated after `CV_PARSE_TIMEOUT_SECONDS` = 20; at most `CV_PARSE_MAX_PROCESSES` = 2. It refuses PDFs over `CV_MAX_PDF_PAGES` = 20 before reading any text, refuses encrypted PDFs, stops early when text is too long, and checks DOCX archive limits (2000 entries, 50 MB, ratio 100:1). It reports fixed reason codes only, and notices a crashed child at once |

## Files

**New:**
- `backend/scripts/check_openai_config.py`
- `backend/tests/test_openai_safety.py` (83 tests)
- `backend/tests/test_cv_parse_limits.py` (15 tests)
- `backend/tests/parse_helpers.py`
- this report

**Changed:**
- `backend/app/core/config.py`
- `backend/app/integrations/openai_client.py`
- `backend/app/services/cv/ai_extractor.py`
- `backend/app/services/job_description/ai_extractor.py`
- `backend/app/services/job_application/ai_generator.py`
- `backend/app/services/cv/text_extractor.py`
- `backend/app/services/cv/processing.py`: logs the parser's reason code
- `backend/.env.example`

**Existing tests changed** (none from Phase 3.7, 3.8 or 3.9):
- `tests/conftest.py`: an autouse fixture gives each test a fresh set of AI slots. Abandoned fake calls from earlier tests legitimately keep theirs.
- `tests/test_ai_failure_logging.py`: two assertions now expect `traceback_frames` and **no** full traceback. This is the review's correction 6, which reverses what these tests used to require.
- `tests/test_cv_extraction.py`: calls `parse_document` in-process, because a monkeypatch can't reach the child process.

## Results

| Check | Result |
|---|---|
| New Phase 4.1 tests | 83 + 15 passed |
| Full SQLite backend suite | **1,413 passed, 135 skipped, 0 failed**, 103 s (before Phase 4.1: 1,315 passed) |
| Full guarded PostgreSQL suite (`careeros_rebuild_test` only) | **135 passed**, 223 s; guard 16,792 statements, all `careeros_rebuild_test`@127.0.0.1:5436, 0 refused; ends at head `3f8a1c2d9b47`, 0 model/schema differences |
| Frontend `tsc -b`, `eslint .`, `npm run build` | exit 0, exit 0, built (no frontend change) |

## Deviations from Revision 2

1. **AC-2 and D3, truncated generation (corrected after your decision).** A generation whose output stopped at the output-token limit now gives its allowance back, exactly once. All other failures stay counted, as Phase 3.9 requires. See `phase-4.1-corrections-report.md`, Finding 1.
2. **Busy generation (corrected).** Generation now reserves the provider slot **before** the generation is counted. If no slot is free, the request is refused with **HTTP 503 `ai_busy`** (`Retry-After: 5`): nothing counted, no event, no claim. No allowance is used, so there is nothing to refund and no double refund is possible. CV and job extraction have no allowance; busy still shows there as `extraction_failed`.
3. **Log field names.** Usage is logged as `usage_input`, `usage_output`, `usage_cached_input` and `usage_reasoning`, not `*_tokens`. The existing log formatter masks any field containing "token" as a possible secret; this was found by the tests.
4. **AC-2 end to end (corrected).** It is now tested end to end through CV upload, job-description creation and editing, and application regeneration (`tests/test_openai_corrections.py`).
5. **Ordering finding (existing, not caused by Phase 4.1):** `test_application_deadline_overlap` fails if run straight after `test_ai_deadline`, whose abandoned 5-second helper threads are still alive. It passes in the normal suite order and on its own.

## Not yet done (by design)

- L-1 to L-6 live runs: they need S-0 (hard limit and alert), the key in `backend/.env` (added by you), and per-run approval.
- P-0 retention confirmation before any real candidate data.
