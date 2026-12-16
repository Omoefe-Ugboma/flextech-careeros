# Phase 4.1: corrections report

Five review findings: each is mapped to its change and its test evidence. All work was offline: no live OpenAI call, no API key accessed, nothing staged, committed or pushed, no branch switched. `.env`, `backend/.env`, `frontend/.env.local`, `.claude/` and dependencies were not changed. `careeros_rebuild_dev` was not touched.

## Results

| Run | Result |
|---|---|
| New tests (`tests/test_openai_corrections.py`) | 55 passed (`evidence/corrections-targeted.txt`) |
| Full SQLite suite | 1,463 passed, 135 skipped, 0 failed, exit 0 (`evidence/sqlite-full-usage-fix.txt`; after the refund change: `sqlite-full-refund.txt`, 1,461 passed; the run before the refund change: `sqlite-full-corrections.txt`, 1,449 passed) |
| Guarded PostgreSQL suite | 135 passed, exit 0. All 16,792 destructive statements ran on `careeros_rebuild_test` @ 127.0.0.1:5436, 0 refused. Revision `3f8a1c2d9b47` before and after, 0 model/schema differences (`evidence/pg-full-refund.txt`; earlier run: `pg-full-corrections.txt`, also 135 passed) |
| Frontend | Not re-run: these corrections changed no frontend file. The earlier Phase 4.1 run passed `tsc -b`, `eslint` and the build. |

SQLite count: 1,413 before, minus 5 byte-size tests moved out of `test_openai_safety.py` (their replacements are stronger), plus 41 new tests, gives 1,449. The refund change then replaced 3 truncation tests with 15, giving 1,461. The usage-logging fix (v4) added 2, giving 1,463.

## Finding 1: generation allowance and busy handling

**Busy (corrected).**
- `openai_client.reserved_call_slot()` takes a concurrency slot before any work.
- The first AI attempt in that context uses the slot, and its helper thread releases it when the request ends. If no attempt is made, the slot is released on exit.
- `generation.generate_for_candidate` reserves the slot **before** `request_generation` counts anything.
- If no slot is free, the request is refused with HTTP 503, code `ai_busy`, header `Retry-After: 5`. Nothing is counted, no event is written and no claim is made, like the existing refusals.
- No allowance is used, so there is nothing to refund and a double refund cannot happen.

Tests:
- `test_busy_generation_is_refused_with_503_and_nothing_counted` checks the count, state, version, token and events are unchanged, no provider call is made, and a retry afterwards counts exactly once.
- `test_the_reserved_slot_is_used_by_the_call_and_returned` checks the call uses the reserved slot and gives it back.
- `test_a_refused_request_returns_its_reserved_slot` checks a 409 refusal doesn't leak the slot.

**Truncated generation (corrected after your decision: give the allowance back, exactly once).**
- **What counts as truncated.** `parse_structured` raises the new `AIOutputTruncatedError`, a subclass of `InvalidAIResponseError`, only when the response is `incomplete` with reason `max_output_tokens`. The SDK's `LengthFinishReasonError` counts too, via `is_output_truncated()`.
- **What stays counted.** Every other invalid response is an ordinary failure and stays counted, as Phase 3.9 requires: incomplete for a content filter, incomplete with no reason, no parsed output, validation failure, timeout, deadline, provider error, quota and unexpected errors.
- **Exactly once.** `generation._save_failure(..., return_allowance=True)` subtracts 1 from `generation_count` in the same conditional UPDATE that records `generation_failed` and clears the claim token. That UPDATE also requires the `generation_count` this claim set, which is the same fencing the interruption path uses. A repeat call, a stale worker, or a later interruption or recovery pass matches no row, so the allowance is given back at most once. The event records `allowance_returned: true`; failure reason and status are unchanged.
- **Nothing persisted.** Content, `content_version`, status, `generated_content` and the current approval are never written from a truncated response, so the approved version is kept.
- **Usage recorded separately.** The "AI request" line for a truncated response still records its usage (`usage_*`, `response_id`) from the response kept on the error. The error itself is never logged or shown.
- **Unchanged Phase 3.9 behaviour.** Success, every other failure, the deadline waiter (always `deadline_exceeded`, never refunded) and interruption are unchanged. All Phase 3.9 tests pass unmodified.

Tests in `tests/test_openai_corrections.py`:
- `test_truncated_regeneration_saves_nothing_and_refunds_only_at_the_token_limit`, 5 forms:
  - refunded: incomplete at `max_output_tokens`, and `LengthFinishReasonError`;
  - stay counted: content filter, incomplete with no reason, no parsed output.
- `test_truncation_refund_happens_exactly_once`: a second save, then an interruption, change nothing; one refund event.
- `test_a_stale_worker_cannot_refund`.
- `test_successful_generation_is_counted_and_not_refunded`.
- `test_ordinary_failures_stay_counted`, 6 kinds: timeout, server error, quota, validation, content filter and unexpected.
- `test_truncated_response_usage_is_still_logged`.
- `test_length_finish_reason_error_usage_is_logged_and_refunded_once` (v4), with 2 forms of synthetic usage: the Chat Completions form the SDK attaches, and the Responses form from the existing test helper.

**v4 fix (final review finding).**
- **Problem:** for `openai.LengthFinishReasonError`, `log_ai_attempt()` did not read usage.
- **Fix:** when `is_output_truncated(exc)` is true, it now reads usage from `exc.response` (`AIOutputTruncatedError`) or `exc.completion` (`LengthFinishReasonError`). It accepts the Responses names (`input_tokens`, …) and falls back to the Chat Completions names (`prompt_tokens`, `completion_tokens`, `*_tokens_details`).
- **Allowlist unchanged:** only the allowlisted numbers and ids are read. The exception message, which quotes the usage object, is never logged. The test checks this, and that the allowance is refunded exactly once.
- **Scope:** only `openai_client.py` and the test file changed. `generation.py` and the database code are unchanged since v3, so the PostgreSQL suite was not re-run. Its v3 result (135 passed, `pg-full-refund.txt`) stands.

## Finding 2: complete request size

- `request_body(...)` builds the body exactly as sent: `model`, `input`, `text.format` (the SDK's own `type_to_text_format_param`, the strict structured-output format with its name and schema), `store`, `max_output_tokens` and `metadata`.
- `request_size_bytes(body)` measures its UTF-8 JSON length. Default separators make it at least as long as the SDK's own serialisation.
- The character limits are unchanged and checked first. A request over either limit raises `AIInputTooLargeError` before any call. Input is never cut.

Tests:
- `test_the_measured_body_is_the_body_that_is_sent`, for all 3 operations: every field sent is measured, with the same values.
- `test_the_size_includes_format_and_schema_metadata`.
- `test_byte_budget_boundary_for_every_operation`, for all 3: one byte under the measured size is refused with no call; exactly at the size, the request is sent.
- `test_size_counts_utf8_bytes`: ASCII, accented, CJK and emoji text.
- `test_character_limits_still_apply_first`.
- `test_input_is_never_cut`.

## Finding 3: logging on every path

- `test_generation_logging_paths_are_clean` runs through the real endpoint for 11 paths: success, timeout then success, timeout, rate limit then success, quota, auth, server error, validation failure, truncated, content filter, and unexpected exception.
- Every "AI request" line uses only allowlisted fields (`ATTEMPT_LOG_FIELDS`), with operation, model, attempt and outcome present. Logs never contain the marker content, the fake API key, the system prompt, or any `exception`/traceback text.
- `test_cv_and_job_extraction_logging_paths_are_clean` does the same for CV and job extraction: success, timeout, validation, unexpected and auth.
- `test_busy_refusal_logs_no_content`.
- These add to the existing 83 Phase 4.1 safety tests (AC-6/AC-7).

## Finding 4: truncation end to end, nothing persisted

- **CV upload:** `test_cv_upload_with_truncated_output_saves_nothing`.
- **Job description:**
  - `test_job_description_with_truncated_output_saves_nothing` covers 3 forms of truncation: incomplete status, length error, and no parsed output.
  - `test_job_description_good_then_truncated_never_stores_the_truncated_data` checks an edit never stores truncated data.
- **Generation:** `test_truncated_regeneration_keeps_the_approved_version_intact` (3 forms). Content, `content_version`, status, current approval and `generated_content` are unchanged. The claim is released. The outcome is `generation_failed` with reason `invalid_ai_response`. There is exactly 1 call (no retry), no content in the response or logs, and the count stays as Finding 1 describes.

## Finding 5: inventory and regression

**Why the earlier list and the 18-file diff differed.** The diff had 18 entries: 11 modified files, 4 new code and test files, and 3 new documents (report plus 2 evidence files). The file list also named the Revision 2 plan, which the diff left out because it was reviewed separately. Both are reconciled in `06-file-list.md`.

**Files these corrections added or changed** (including the refund change, which touched `generation.py`, `openai_client.py` and the new test file):
- `generation.py`
- `openai_client.py`
- `tests/test_openai_safety.py` (a Phase 4.1 file)
- new `tests/test_openai_corrections.py`
- the two reports and three evidence files

**`generation.py` is now a mixed file** (it already held Phase 3.9 work). Its pre-4.1 rebuild matches the hash recorded before Phase 3.8 exactly: `466fa3022a9e…`.

**The three existing tests (Phase 4.1, unchanged by these corrections):**
- `conftest.py`: a fixture that resets the AI slots for each test. Nothing was removed.
- `test_ai_failure_logging.py`: two assertions changed from requiring traceback text to requiring frames only and no `exception` field. This is stricter, in line with "never log exception text". The same 13 tests.
- `test_cv_extraction.py`: calls `parse_document` directly, because parsing now runs in a child process; the expected text is unchanged. The same 1 test.

**Phase 3.7–3.9 tests not weakened or removed:**
- Every test file in the pre-3.8 hash snapshot is byte-identical, except 4 Phase 3.8 files.
- Of those 4, 3 are byte-identical to the Phase 3.8 review package.
- The other 2 (`test_job_applications_postgres.py`, `test_pg_cleanup_checks.py`) were last changed before the Phase 4.1 plan was written.
- Phase 4.1 changed no Phase 3.x test file.
- Assertions removed relative to HEAD in other test files date from the approved Phase 3.9 work and are unchanged since the snapshot.

## Unresolved

1. None from the five findings. The truncated-generation allowance is now implemented as you decided.
2. There is an existing order dependence: `test_application_deadline_overlap` fails if run straight after `test_ai_deadline`. It passes in the suite order and on its own. It was not caused by Phase 4.1.
