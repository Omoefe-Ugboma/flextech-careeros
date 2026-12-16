# L-1 approval card, revision 2: config check on gpt-6-luna

- **Status:** prepared 2026-12-16. **Not run.** Needs your explicit approval.
- **Why again:** L-1 passed on `gpt-4.1-mini` (`L-1-output.txt`), which is deprecated (see `model-assessment.md`). The approved order is repeated on the final model.
- **Prerequisite:** your explicit confirmation that S-0 is set (a hard spending limit and alert in the OpenAI dashboard).
- **Code change (approved 2026-12-16):** the check script's output cap went from 64 to 2,000, because reasoning tokens count against it. `scripts/check_openai_config.py` now has SHA-256 `8827ae7bfd9d8974cf787c289831f2a699cd75409c24bda03887b97323568ec9`. The matching assertion in `tests/test_openai_safety.py` was updated, and 133 related tests pass.

| | |
|---|---|
| **Command** | `python -m scripts.check_openai_config --live`, with `OPENAI_EXTRACTION_MODEL=gpt-6-luna`, `OPENAI_MAX_RETRIES=0` and `OPENAI_GENERATION_MAX_RETRIES=0` set in that process's environment only (no file or `.env` change) |
| **Calls** | Exactly 1, `max_retries=0`, no automatic re-run |
| **Model** | `gpt-6-luna`, default reasoning effort (medium) |
| **Request** | `store=False`, `metadata.operation=config_check`, no user identifier |
| **Input** | The fixed synthetic sentence "Synthetic check: the sky in this sentence is blue." The request is 528 bytes, so at most 528 input tokens |
| **Output cap** | 2,000 tokens, including reasoning |
| **Price** | $0.10 input and $0.50 output per 1M tokens (OpenAI pricing and model pages, 2026-12-16; checked again before the run) |
| **Expected cost** | Under $0.0005 |
| **Maximum cost** | **$0.00105** |

## What it proves

- The key works with `gpt-6-luna`.
- The provider accepts `store=False` and `metadata` for this model. The documentation doesn't say so, so this run is the check.
- Structured output is valid.
- Reasoning tokens are reported (`usage_reasoning`).
- Logging stays on the allowlist.

## Stop conditions (any one)

- The call fails, including a rejected parameter or truncation at 2,000 tokens.
- More than 1 call is made.
- More than 528 input tokens or 2,000 output tokens are used.
- Any log line is outside the allowlist, or the key or any authorisation header appears in the output.
- The S-0 alert email arrives.

## Next

If L-1 passes, an L-2 revision-2 card (3 synthetic CVs on `gpt-6-luna`, extraction cap 16,000) follows, then L-3 revision 2.

## Result (run 2026-12-16 13:03 UTC, approved by the project owner, S-0 confirmed): PASSED

| Check | Card limit | Actual |
|---|---|---|
| Calls | 1 | 1 (`POST /v1/responses`, HTTP 200) |
| Input tokens | ≤ 528 | 60 |
| Output tokens (incl. reasoning) | ≤ 2,000 | 13 (reasoning 0) |
| Cost | ≤ $0.00105 | $0.0000125 |
| Structured output | valid | valid |

- `gpt-6-luna` accepted `store=False` and `metadata`: no parameter was rejected.
- Logs: one "AI request" line with allowlisted fields only, plus the HTTP client's endpoint/status line. No key, authorisation header or content.
- No stop condition fired. Evidence: `L-1-gpt-6-luna-output.txt`.
- Note: reasoning tokens were 0 on this trivial sentence at default effort, so real reasoning use will be measured by L-2 and L-3.
