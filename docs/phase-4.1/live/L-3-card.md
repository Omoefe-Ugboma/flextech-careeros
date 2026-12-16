# L-3 approval card: live job-description extraction (2 synthetic postings)

- **Status:** revision 2, 2026-12-16. **Not run.** Not approved: needs your explicit approval.
- **Revision 2:** model changed to `gpt-6-luna` and output cap to 16,000, following `model-assessment.md`. The two job descriptions and the scratch-database protections are unchanged.
- **Prerequisites before this card can run:**
  1. You confirm S-0 explicitly. The hard spending limit and alert must be set in the OpenAI dashboard. Earlier I *inferred* it from your L-1 approval; that's not enough.
  2. L-1 and L-2 have passed **on `gpt-6-luna`**. They passed on `gpt-4.1-mini` on 2026-12-16, but that doesn't carry over to the new model. L-1 first needs your approval of the check-script cap change (see the assessment).
- **Plan reference:** `phase-4.1-implementation-plan.md` §6, run L-3.

| | |
|---|---|
| **Calls** | Exactly 2, one per posting. No retries (`OPENAI_MAX_RETRIES=0` in the runner's process only). A call guard refuses to send a 3rd. No automatic re-run |
| **Path** | The real endpoint `POST /api/v1/job-descriptions?organization_id=…` as an active company admin, then `job_description_extraction` through `parse_structured` |
| **Model** | **`gpt-6-luna`** (the documented replacement for the deprecated `gpt-4.1-mini`). Set as `OPENAI_EXTRACTION_MODEL` in the runner's process environment only; no file or `.env` changes. The runner refuses to start if it isn't applied |
| **Request** | `store=False`, `metadata.operation=job_description_extraction`, no user identifier |
| **Reasoning** | Default effort (medium). Reasoning tokens count against the output cap and are billed as output; logged as `usage_reasoning` |
| **Output cap** | `max_output_tokens` = **16,000** per call (`OPENAI_EXTRACTION_MAX_OUTPUT_TOKENS`, runner process only; the setting's validated maximum), to leave room for reasoning |
| **Input caps (measured by dry run with `gpt-6-luna`)** | Job 1: 2,611 bytes · Job 2: 2,604 bytes. Input tokens can't exceed the byte count |
| **Price** | `gpt-6-luna`: $0.10 input and $0.50 output per 1M tokens (OpenAI pricing page and model page, checked 2026-12-16; checked again just before the run) |
| **Expected cost** | About **$0.002** in total (assuming about 1,500 output tokens per call including reasoning) |
| **Maximum cost** | **$0.017** (all input bytes as tokens + 2 × 16,000 output tokens) |
| **Database** | A fresh scratch SQLite file created by the runner, which refuses to start unless the engine is that file. `careeros_rebuild_dev`, PostgreSQL and the original project are not touched; the recovery worker is off |
| **Data** | Synthetic only: fictional companies, `example.com` emails |

## Synthetic files

| File | SHA-256 | Purpose |
|---|---|---|
| `jd1-backend-engineer.txt` | `4b88b14ded1410f4dd37a07a40225086ddc984e3170b6152dc9818b5b5399305` | Full-time permanent role. Required and "nice to have" skills in separate lists; "at least 3 years"; "BSc … or equivalent experience" |
| `jd2-data-analyst.txt` | `a509b2ecbd2c8bebfcc20dfcd2a9921568e2998074a36ceb4b3f5ad865243db5` | 12-month, 4-day contract. Requirements in prose bullets; "Desirable" list; "bachelor's or master's degree" |

Files and runner (`run_l3.py` revision 2, SHA-256 `7da74b607328a461995419608db9b089fd77efe10af7ef7aaba2849d481c4928`) are in `docs/phase-4.1/live/L-3/`.

## Dry run (fake provider, no network, placeholder key), 2026-12-16, revision 2

Both postings: HTTP 201, `processed`, exactly 1 provider call each, model `gpt-6-luna`, `store=False`, `max_output_tokens=16000`. 0 requests to api.openai.com.

## Expected results (what L-3 checks)

1. Each posting: `processed`, exactly 1 call, tokens within the caps. The request is accepted with `store=False` and `metadata` (not yet confirmed for this model by documentation). Reasoning tokens are reported.
2. Job 1:
   - required skills are Python, FastAPI or Django, PostgreSQL, and Git;
   - preferred skills are Docker and AWS, with nothing preferred listed as required;
   - experience is about 3 years;
   - employment type is full-time/permanent;
   - the qualification keeps "or equivalent experience".
3. Job 2:
   - required skills include SQL, Power BI and Excel;
   - preferred skills include Python/pandas and the Power BI certification;
   - experience is 2+ years;
   - employment type is a fixed-term contract;
   - the qualification keeps "bachelor's or master's".
4. Logs: allowlisted "AI request" lines only. No posting text or extracted content in the logs.

A result that differs (for example, a "nice to have" skill listed as required) is reported as a **finding**, never as a pass. How such results affect matching is outside L-3; the open matching items stay as recorded.

## Stop conditions (any one)

- Any failed call or any posting not `processed`: the runner stops before the next posting.
- More than 2 calls (the guard refuses the 3rd).
- Input tokens above a posting's byte cap, or output tokens (including reasoning) above 16,000. Truncation at the cap counts as a failed call.
- Cumulative cost above $0.017.
- The provider rejects a parameter (for example `store` or `metadata`) for this model.
- Any log record outside the allowlist, or any posting content in the logs.
- Any sign of non-synthetic data.
- The spending-limit alert email arrives.

## Report after the run

The runner's output (status, calls, request bytes, and the extracted fields per posting), each "AI request" log line (usage, response and request ids), actual cost, and the check against each expected result.

## Result (revision 2, run 2026-12-16, authorised by the project owner): PASSED, with one finding

| Job | Status | Input tokens / cap | Output tokens / cap | Reasoning |
|---|---|---|---|---|
| 1 Backend engineer | processed | 424 / 2,611 | 172 / 16,000 | 41 |
| 2 Data analyst | processed | 438 / 2,604 | 211 / 16,000 | 82 |

- Total: 2 calls (2 HTTP requests), no retries. Actual cost **$0.0003** (maximum $0.017).
- **Job 1 (all as expected):**
  - required skills: Python, "FastAPI or Django", PostgreSQL, Git;
  - preferred skills: Docker, "Experience with AWS"; nothing preferred was listed as required;
  - experience: "at least 3 years…";
  - employment type: "Full-time, permanent";
  - the qualification keeps "or equivalent experience".
- **Job 2 (as expected):**
  - required skills: SQL, Power BI, Excel;
  - preferred skills: pandas and the Power BI certification;
  - experience: "2+ years…";
  - employment type: "Fixed-term, 12 months, 4 days per week";
  - the qualification keeps "bachelor's or master's".
- **Finding (formatting, not a failed check):** Job 2's skills were copied as whole sentences with qualifiers and trailing full stops, for example "Strong SQL.", "Power BI or a similar BI tool.", "Python (pandas).". Job 1's were short names. Skill matching compares text, so this may lower match quality for postings written in prose. It's recorded for the matching follow-ups; nothing was changed.
- Logs: 2 "AI request" lines, allowlisted fields only, all INFO. No posting content, key or authorisation header.
- No stop condition fired. Evidence: `L-3-gpt-6-luna-output.txt`, `L-3-gpt-6-luna-logs.jsonl`.
