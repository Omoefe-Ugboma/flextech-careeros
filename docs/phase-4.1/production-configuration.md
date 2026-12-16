# Production configuration: `gpt-6-luna`

- **Status:** **approved by the project owner on 2026-12-16.** Prepared for the project owner from approved decisions 1 and 2 (`phase-4.1-production-readiness.md`).
- **Who makes the changes:** the project owner. **Nothing here has been applied.**
- **What this guide doesn't do:** it changes no file, makes no API call and processes no real data.
- **P-0 comes first:** configuration can be set now, but **no real candidate data may be processed until P-0 is resolved** (`p0-retention-checklist.md`).

## 1. Values to set in `backend/.env`

Add or replace these lines. Leave every other line unchanged.

```
# Model: gpt-6-luna for every operation (default reasoning effort; no reasoning setting)
OPENAI_MODEL=gpt-6-luna
OPENAI_EXTRACTION_MODEL=gpt-6-luna
OPENAI_GENERATION_MODEL=gpt-6-luna

# Output caps per operation (reasoning tokens count against these)
OPENAI_EXTRACTION_MAX_OUTPUT_TOKENS=6000
OPENAI_GENERATION_MAX_OUTPUT_TOKENS=4000

# Input limits
OPENAI_MAX_INPUT_TOKENS=40000
OPENAI_MAX_CV_CHARS=32000
OPENAI_MAX_JOB_CHARS=30000
```

**Why all three model lines:**
- `OPENAI_EXTRACTION_MODEL` serves **both** CV and job-description extraction.
- `OPENAI_GENERATION_MODEL` serves application generation.
- Both fall back to `OPENAI_MODEL`, whose code default is the **deprecated `gpt-4.1-mini`** (shutdown 14 Jan 2027). Setting all three means nothing can fall back to it.

**Settings to keep at their current values.** The table shows what the live runs and offline tests confirmed.

| Variable | Value | Note |
|---|---|---|
| `OPENAI_MAX_RETRIES` | 1 | Extraction only; worst case two calls per document |
| `OPENAI_GENERATION_MAX_RETRIES` | 0 | Generation is never retried automatically |
| `OPENAI_TIMEOUT_SECONDS` | 60 | Live calls took 3.4–8.0 s |
| `OPENAI_CONNECT_TIMEOUT_SECONDS` | 5 | |
| `OPENAI_DEADLINE_SECONDS` | 132 | `PROCESSING_RECOVERY_TIMEOUT_SECONDS` (600) must stay above deadline + timeout + 30 |
| `OPENAI_MAX_CONCURRENT_CALLS` | 4 | Calls in flight per process; a busy generation gets 503 `ai_busy` |
| `OPENAI_SLOT_WAIT_SECONDS` | 10 | |

## 2. Caps per operation

| Operation | Variable | Cap | Highest observed output (reasoning) | Worst-case cost per call |
|---|---|---|---|---|
| CV extraction | `OPENAI_EXTRACTION_MAX_OUTPUT_TOKENS` | 6,000 | 476 (70) | $0.007 ($0.014 with 1 retry) |
| Job-description extraction | same, shared | 6,000 | 211 (82) | $0.007 ($0.014 with 1 retry) |
| Application generation | `OPENAI_GENERATION_MAX_OUTPUT_TOKENS` | 4,000 | 626 (250) | $0.006 |
| Config check | fixed in code | 2,000 | 13 (0) | < $0.0001 |
| Input, all operations | `OPENAI_MAX_INPUT_TOKENS` (request bytes) | 40,000 | 6,020 bytes | included above |

- **Prices:** $0.10 input and $0.50 output per 1M tokens (checked 2026-12-16).
- **Typical cost:** $0.0001–$0.0004 per call.
- **Reasons for each cap:** see Decision 2 in `phase-4.1-production-readiness.md`.
- **`OPENAI_MAX_CV_CHARS=32000`:** makes the clear "CV too long" message the limit a candidate meets first (finding O-3).
- **Allowed ranges:** the settings refuse values outside these.
  - Output caps: 256–16,000.
  - Character limits: 1,000–500,000.
  - Input budget: 1,000–1,000,000.

## 3. Check the configuration (no API call)

From `backend`, after saving `.env`:

```powershell
.venv\Scripts\python.exe -m scripts.check_openai_config
```

Without `--live`, the check **makes no call**. It prints:
- whether a key is set (yes/no only, never the key);
- the resolved extraction and generation models;
- every limit.

Expected:
- extraction model `gpt-6-luna`;
- generation model `gpt-6-luna`;
- extraction cap 6000;
- generation cap 4000;
- input budget 40000;
- CV characters 32000;
- job characters 30000.

An invalid value stops the check with the name of the setting, never its value.

## 4. Optional live confirmation (1 paid call, your decision)

```powershell
.venv\Scripts\python.exe -m scripts.check_openai_config --live
```

- **What it sends:** one small fixed request (no personal data) to the extraction model, with `store=false` and a 2,000-token cap.
- **What it prints:** only the allowlisted usage fields.
- **Cost:** about $0.00001.
- This is the only step in this guide that calls OpenAI. Run it only if you want to confirm the production key.

## 5. Apply

- Restart the backend. Settings are read at start-up.
- The frontend needs no change.
- The recovery worker and the other settings are unaffected.

## 6. After start-up: what to watch

- **AI log lines:** each call writes one `"AI request"` log line with allowlisted fields: `operation`, `model`, `outcome`, `duration_ms`, `usage_input`, `usage_output`, `usage_reasoning`, and response and request ids. There is never any content.
- **`outcome` other than `success`:**
  - **Truncation** at a cap shows as a failed outcome. For generation, the candidate's allowance is returned exactly once.
  - **Repeated truncation** on real documents would mean a cap is too low. Raise it within the allowed range rather than retrying.
- **Spending:** the OpenAI dashboard limit and alert (S-0) stay in place.

## 7. Roll back

- **To undo:** remove or revert the lines above and restart.
- **Don't roll back to `gpt-4.1-mini`:** it is deprecated, so it isn't a long-term fallback.

## 8. Not covered here

- Code defaults and `backend/.env.example` still show the earlier values (`gpt-4.1-mini`, caps 4,000 and 3,000). Updating them is a separate small change that needs its own approval.
- The approved `backend/.env` values take precedence over them.
