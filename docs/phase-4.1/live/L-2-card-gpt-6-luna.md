# L-2 approval card, revision 2: live CV extraction on gpt-6-luna (3 synthetic CVs)

- **Status:** prepared 2026-12-16. **Not run.** Needs your explicit approval.
- **Why again:** L-2 passed on `gpt-4.1-mini` (`L-2-card.md`), which is deprecated (`model-assessment.md`). The approved order is repeated on the final model. L-1 on `gpt-6-luna` passed on 2026-12-16 at 13:03 UTC.
- **S-0:** confirmed by you on 2026-12-16.
- **Unchanged from revision 1:** the three CVs (same SHA-256), the real upload path, the scratch database and its protections, and the 3-call guard.

| | |
|---|---|
| **Calls** | Exactly 3, one per CV. No retries (runner process only). A call guard refuses a 4th. No automatic re-run |
| **Path** | The real upload endpoint `POST /api/v1/candidates/{id}/cv`: file checks, DOCX parsing in the child process, then `cv_extraction` through `parse_structured` |
| **Model** | **`gpt-6-luna`**, set as `OPENAI_EXTRACTION_MODEL` in the runner's process environment only. The runner refuses to start if it isn't applied |
| **Reasoning** | Default effort (medium). Reasoning tokens count against the cap and are billed as output; logged as `usage_reasoning` |
| **Request** | `store=False` and `metadata.operation=cv_extraction` (both accepted by this model in L-1), no user identifier |
| **Output cap** | `max_output_tokens` = **16,000** per call (runner process only) |
| **Input caps (dry run)** | CV 1: 5,731 bytes · CV 2: 5,622 bytes · CV 3: 5,778 bytes |
| **Price** | `gpt-6-luna`: $0.10 input and $0.50 output per 1M tokens (pricing page, re-checked 2026-12-16; checked again just before the run) |
| **Expected cost** | About **$0.002** |
| **Maximum cost** | **$0.026** (all input bytes as tokens + 3 × 16,000 output tokens) |
| **Database** | A fresh scratch SQLite file; the runner refuses to start unless the engine is that file. `careeros_rebuild_dev`, PostgreSQL and the original project are not touched; the recovery worker is off |

## Files

| File | SHA-256 |
|---|---|
| `cv1-bsc-computer-science.docx` | `32d4062da4ddb5075637949431ab5ee83674a48d7e9f1f48f2ff0885823e314c` |
| `cv2-degree-no-subject.docx` | `c1bf2907d901b7c371f58990f5d865438a8692800b14b488533f2289ab752a92` |
| `cv3-ordinary.docx` | `d93edeff4e2f9ca3b84cd04b627d288c1f337cc49b92708bef4f1d7dc500cada` |
| `run_l2_luna.py` (new copy; the revision-1 runner is kept unchanged with its evidence) | `018ada513cc23a616a64f2039d325fcbf2ef164b493985f0672bd66c341ae7b7` |

All in `docs/phase-4.1/live/L-2/`.

## Dry run (fake provider, no network, placeholder key), 2026-12-16

All three CVs: HTTP 201, `processed`, exactly 1 call each, model `gpt-6-luna`, `store=False`, `max_output_tokens=16000`. 0 requests to api.openai.com.

## Expected results

1. Each CV: `processed`, exactly 1 call, tokens within the caps. Reasoning tokens are reported.
2. **field_of_study:** CV 1 gives "Computer Science"; CV 2 gives `null` (no subject invented). This is the same check that passed on `gpt-4.1-mini`, repeated for the new model.
3. CV 3: "Data Science" and "Economics" extracted as separate degrees; 1 certification.
4. Logs: allowlisted "AI request" lines only; no CV content in the logs.

Any difference from `gpt-4.1-mini`'s results is reported as a **finding**, never as a pass.

## Stop conditions (any one)

- Any failed call (including truncation at 16,000) or any CV not `processed`: the runner stops before the next CV.
- More than 3 calls.
- Input tokens above a CV's byte cap, or output tokens above 16,000.
- Cumulative cost above $0.026.
- Any log record outside the allowlist, or any CV content in the logs.
- Any sign of non-synthetic data, or the S-0 alert email.

## Report after the run

The same as revision 1, plus the reasoning tokens per call, which will help set the permanent extraction cap.

## Result (run 2026-12-16, authorised by the project owner after L-1 on gpt-6-luna passed): PASSED

| CV | Status | Input tokens / cap | Output tokens / cap | Reasoning | field_of_study |
|---|---|---|---|---|---|
| 1 | processed | 1,097 / 5,731 | 384 / 16,000 | 59 | "Computer Science" (expected) |
| 2 | processed | 1,058 / 5,622 | 310 / 16,000 | 68 | `null` (expected: no subject invented) |
| 3 | processed | 1,111 / 5,778 | 476 / 16,000 | 70 | "Data Science" and "Economics" (expected); 1 certification |

- Total: 3 calls (3 HTTP requests), no retries. Actual cost **$0.0009** (maximum $0.026).
- Extracted results are the same as on `gpt-4.1-mini`: same qualifications, field_of_study values, and counts of skills, jobs and certifications.
- Reasoning at default effort used 59–70 tokens per call; total output peaked at 476 tokens.
- Logs: 3 "AI request" lines, allowlisted fields only, all INFO. No CV content (names, emails, phone numbers, institutions, skills), key or authorisation header.
- No stop condition fired. Evidence: `L-2-gpt-6-luna-output.txt`, `L-2-gpt-6-luna-logs.jsonl`. The `gpt-4.1-mini` evidence is preserved unchanged.
