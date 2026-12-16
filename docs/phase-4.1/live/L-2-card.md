# L-2 approval card: live CV extraction (3 synthetic CVs)

- **Status:** prepared 2026-12-16. **Not run.** Runs only after explicit approval.
- **Plan reference:** `phase-4.1-implementation-plan.md` §6, run L-2.

| | |
|---|---|
| **Calls** | Exactly 3, one per CV. No retries (`OPENAI_MAX_RETRIES=0` in the runner's process only). A call guard refuses to send a 4th. No automatic re-run |
| **Path** | The real upload endpoint `POST /api/v1/candidates/{id}/cv`: file checks, DOCX parsing in the child process, then `cv_extraction` through `parse_structured` |
| **Model** | `gpt-4.1-mini` (extraction model; default, not overridden) |
| **Request** | `store=False`, `metadata.operation=cv_extraction`, no user identifier |
| **Output cap** | `max_output_tokens` = 4,000 per call |
| **Input caps (measured by dry run)** | CV 1: 5,732 bytes · CV 2: 5,623 bytes · CV 3: 5,779 bytes. Input tokens can't exceed the byte count |
| **Price** | `gpt-4.1-mini`: $0.40 input and $1.60 output per 1M tokens (OpenAI pricing page, checked 2026-12-16) |
| **Expected cost** | About **$0.004** in total |
| **Maximum cost** | **$0.026** (all input bytes as tokens + 3 × 4,000 output tokens) |
| **Database** | A fresh scratch SQLite file created by the runner. The runner refuses to start unless the engine is that file. `careeros_rebuild_dev`, PostgreSQL and the original project are not touched; the recovery worker is off |
| **Data** | Synthetic only: fictional names, `example.com` emails, 555 numbers |

## Synthetic files

| File | SHA-256 | Purpose |
|---|---|---|
| `cv1-bsc-computer-science.docx` | `32d4062da4ddb5075637949431ab5ee83674a48d7e9f1f48f2ff0885823e314c` | States "BSc (Hons) Computer Science" |
| `cv2-degree-no-subject.docx` | `c1bf2907d901b7c371f58990f5d865438a8692800b14b488533f2289ab752a92` | "Bachelor's degree" with no subject |
| `cv3-ordinary.docx` | `d93edeff4e2f9ca3b84cd04b627d288c1f337cc49b92708bef4f1d7dc500cada` | Ordinary CV: MSc and BA, two jobs, a certification |

Files, generator (`make_cvs.py`) and runner (`run_l2.py`, SHA-256 `a66f8d25a8c0c91d5259b53ab6304f509abbe8f136a87d5aef8a2769cd301154`) are in `docs/phase-4.1/live/L-2/`.

## Dry run (fake provider, no network), 2026-12-16

All three CVs: HTTP 201, `processed`, exactly 1 provider call each, `store=False`, `max_output_tokens=4000`. 0 requests to api.openai.com.

## Expected results (what L-2 checks)

1. Each CV: `processed`, exactly 1 call, input and output tokens within the caps.
2. **field_of_study (the open item):** CV 1 gives "Computer Science"; CV 2 gives `null` (no subject invented).
3. CV 3: both degrees extracted with their own subjects (Data Science, Economics); the certification is listed.
4. Logs: allowlisted "AI request" lines only. No CV text or extracted content in the logs.

A result that differs (for example, CV 2 given a subject) is reported as a **finding**, never as a pass.

## Stop conditions (any one)

- Any failed call or any CV not `processed`: the runner stops before the next CV.
- More than 3 calls (the guard refuses the 4th).
- Input tokens above a CV's byte cap, or output tokens above 4,000.
- Cumulative cost above $0.026.
- Any log record outside the allowlist, or any CV content in the logs.
- Any sign of non-synthetic data.
- The spending-limit alert email arrives.

## Report after the run

The runner's output (status, calls, request bytes, education entries with qualification and field_of_study, and counts of skills, jobs and certifications), each "AI request" log line (usage, response and request ids), actual cost, and the check against each expected result.

## Result (run 2026-12-16, approved by the project owner): PASSED

| CV | Status | Calls | Input tokens / cap | Output tokens / cap | field_of_study |
|---|---|---|---|---|---|
| 1 | processed | 1 | 1,099 / 5,732 | 205 / 4,000 | "Computer Science" (expected) |
| 2 | processed | 1 | 1,060 / 5,623 | 151 / 4,000 | `null` (expected: no subject invented) |
| 3 | processed | 1 | 1,113 / 5,779 | 260 / 4,000 | "Data Science" and "Economics" (expected); 1 certification |

- Total: 3 calls (3 HTTP requests to the Responses API), no retries; actual cost **$0.0023** (maximum $0.026).
- Logs: 3 "AI request" lines, all fields allowlisted, all INFO. No CV content (names, emails, phone numbers, institutions, skills), key or authorisation header in the logs. The probe "555" matched only inside a provider request id.
- No stop condition fired. The open **field_of_study** item is confirmed in live use.
- Evidence: `L-2-output.txt`, `L-2-logs.jsonl`.
