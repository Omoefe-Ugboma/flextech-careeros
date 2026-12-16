# Phase 4.1 plan: real OpenAI integration

- **Status:** Revision 2, for independent review. **Nothing implemented.**
- No API key has been requested, created, read or stored, and no OpenAI call has been made.
- Date: 2026-12-16. Follows Phase 3.8 (approved, uncommitted). Revision 1 SHA-256: `537f68dab490795b9a217498a7a86843cad0fc17c75235250f12a8cc32ef9ba5`.

## Changes in Revision 2

Each item answers the numbered correction in the review of Revision 1.

| # | Correction | Where |
|---|---|---|
| R2-1 | Privacy language corrected: application state (`store`), abuse-monitoring retention, and ZDR/MAM controls are distinguished. A confirmed retention configuration is a prerequisite before any real candidate data | §2.1, §3 (P-0), AC-1, §8 |
| R2-2 | An enforced OpenAI hard spending limit with an alert below it is a prerequisite. Enforcement lag and possible slight overspend are documented | §2.2 C4, §5 |
| R2-3 | The concurrency permit is held by the worker that runs the HTTP request and released only when that request has actually ended, never by a timed-out caller. A test proves outstanding operations never exceed the limit | §2.2 C3, AC-4 |
| R2-4 | `safety_identifier` removed (old P3, D4, AC-8). No user identifier, raw or hashed, is sent | §2.1, §3, §4 |
| R2-5 | Character limits kept. A conservative input-token budget is added (UTF-8 byte count as a proven upper bound). Output truncation is tested, and incomplete responses are never saved | §2.2 C1/C2, AC-2, AC-3 |
| R2-6 | Logging uses an allowlist. Tests cover success, each exception class, retries, timeouts and validation failures. No full SDK exception, message, body or response is ever logged | §2.3, AC-5 |
| R2-7 | Extraction and generation model settings defined exactly: precedence, validation, behaviour when missing | §2.4 K4, AC-7 |
| R2-8 | Maximum real HTTP attempts documented per operation, record and application, including SDK retries (fixed at 0). Billing, quota and authentication failures are never retried | §2.5, AC-8 |
| R2-9 | Each live run has a fixed approval card: exact calls, token limits, expected cost, synthetic data, environment, stop conditions. No automatic re-runs | §6 |
| R2-10 | `.env.example` is the only environment file that may change. The check script exposes no secret and makes no network call without `--live` | §2.4 K1–K3, AC-9 |
| R2-11 | PDF/DOCX safeguards: page limit, archive-size limit, early stop on text length, and a hard wall-clock limit by running the parser in a separate, killable process | §2.6, AC-11 |

## 0. Scope

The OpenAI integration already exists in code but has only run against fake providers. Phase 4.1 makes it **safe to switch on**:
- protect candidates' data at OpenAI, as far as the API allows, and make the remaining retention explicit;
- bound cost per call, per record and per instance, with an enforced spending ceiling at OpenAI;
- bound document parsing before any text reaches the model;
- record usage without recording content;
- prove it works with a small number of live calls on synthetic data, each batch separately approved.

It doesn't change prompts (apart from P2), output schemas, the generation workflow, the approval rules, Phase 3.7/3.8/3.9 behaviour, the database schema or the dependencies.

## 1. Verified facts (read from the code on 2026-12-16)

| Area | Fact | Where |
|---|---|---|
| SDK | `openai==3.46.0`, pinned. `Responses.parse` accepts `store`, `max_output_tokens`, `metadata`, `truncation` and others. `openai.LengthFinishReasonError` exists. `tiktoken` is **not** installed | `requirements.txt`, checked locally |
| Calls | 3 operations, all `client.responses.parse(..., text_format=<pydantic model>)` | `app/services/cv/ai_extractor.py`, `app/services/job_description/ai_extractor.py`, `app/services/job_application/ai_generator.py` |
| Model | one setting, `OPENAI_MODEL`, default `gpt-4.1-mini`, for all three operations | `config.py:58` |
| Settings | `extra="ignore"`: unknown variables in `.env` are ignored | `config.py:130-133` |
| SDK retries | **already disabled** (`max_retries=0`); all retries go through `call_with_deadline` | `openai_client.py` `get_openai_client` |
| App retries | extraction 1 retry (`OPENAI_MAX_RETRIES`, range 0–5), generation 0 (`OPENAI_GENERATION_MAX_RETRIES`, range 0–1). Retried: connection errors, timeouts, **every 429**, 408, 5xx | `config.py:66-70`, `openai_client.py:209-217` |
| **Quota/billing 429** | **retried today**, like any rate-limit 429 | `_is_retryable` |
| Record retries | extraction recovery repeats up to `PROCESSING_MAX_ATTEMPTS` (default 3, range 1–10) | `config.py:92` |
| Generation | 5 per application (`GENERATION_LIMIT`); recovery never calls the AI (Phase 3.9) | `service.py:68` |
| Timeouts | 5 s connect, 60 s per network step, 132 s overall. The attempt runs in a helper thread that is **abandoned, not cancelled**, when the deadline passes; generation waits for its real end through `attempt_finished` (Phase 3.9) | `openai_client.py:144-206`, `generation.py:~700` |
| Failure logging | `log_ai_failure` logs type, reason, HTTP status, request id and validation field paths, never `str(exc)`. **Exception:** `unexpected_error` logs `exc_info`, whose traceback includes the exception message | `openai_client.py:389-437` |
| **`store`** | never passed | grep |
| **Usage logging, output cap, concurrency limit** | none | grep |
| **Text limits** | upload ≤ 5 MB; **no page limit, no time limit, no extracted-text limit** | `file_service.py:14`, `text_extractor.py` |
| Parsing | `pypdf.PdfReader` over every page, `python-docx` over every paragraph, in the processing thread | `text_extractor.py`, `cv/processing.py:104` |

## 2. Proposed changes

### 2.1 Privacy (R2-1, R2-4)

Three different things govern what OpenAI keeps. The plan treats them separately and **doesn't claim zero retention**.

| Control | What it covers | What Phase 4.1 does |
|---|---|---|
| **Application state, `store`** | whether OpenAI keeps the response as retrievable application state (for later retrieval, chaining or dashboard logs) | **P1:** pass `store=False` on every call, through one shared helper so no call can omit it |
| **Abuse-monitoring retention** | OpenAI's separate retention of API inputs and outputs for abuse and misuse monitoring. Under OpenAI's standard terms this can apply **even with `store=False`**, for a limited period (30 days in its documentation at the time of writing) | **Not changeable in code.** Recorded as a risk and covered by the prerequisite P-0 |
| **ZDR / Modified Abuse Monitoring (MAM)** | organisation- or project-level controls that **OpenAI must approve** for eligible customers, removing or reducing that retention | **Not assumed.** If you apply, the approval is recorded under P-0. Code makes no claim about it |

- **P-0 (prerequisite, a gate, not code):** before any **real candidate data** (a real person's CV or a real application) is sent, you confirm in writing which retention configuration applies to the OpenAI project:
  - (a) ZDR approved;
  - (b) MAM approved;
  - (c) standard abuse-monitoring retention accepted by you as the data controller, with candidates informed.
  
  Until P-0 is recorded, only **synthetic** documents may be sent, which covers all of §6. The exact terms are re-checked against OpenAI's current data-controls documentation when P-0 is recorded; this plan doesn't rely on remembered terms.
- **P2:** both extraction prompts get the generator's rule that the document is data, never instructions. Wording only; schemas unchanged.
- **No user identifiers:** no `safety_identifier` and no `user`. `metadata` carries only the operation name. A test asserts these fields are absent or empty.

### 2.2 Cost bounds (R2-2, R2-3, R2-5)

- **C1. Output cap and truncation.**
  - `max_output_tokens` on every call, from settings `OPENAI_EXTRACTION_MAX_OUTPUT_TOKENS` (default 4,000) and `OPENAI_GENERATION_MAX_OUTPUT_TOKENS` (default 3,000), each validated 256–16,000.
  - A response cut short (`LengthFinishReasonError`, status `incomplete`, or `output_parsed is None`) is an `InvalidAIResponseError`. It is **never saved**, not even in part, and follows the existing failure path. For generation that includes Phase 3.9's single return of the allowance.
- **C2. Input limits before any call.**
  - Character limits: CV text ≤ `OPENAI_MAX_CV_CHARS` (default 60,000), job text ≤ `OPENAI_MAX_JOB_CHARS` (default 30,000).
  - **Input-token budget:** the complete request (system prompt, data and the JSON schema sent for structured output) is serialised as the call would send it, and its **UTF-8 byte length** must be ≤ `OPENAI_MAX_INPUT_TOKENS` (default 40,000). A token always covers at least one byte, so the byte count is a proven upper bound on input tokens: deterministic and needing no new dependency.
  - Over either limit, the record fails with a clear "too long to process" status, **before any call (0 calls)**. Text is never cut.
  - The actual `input_tokens` is logged (O1) so the bound's margin can be seen in L-runs.
- **C3. Concurrency limit counted by real requests.**
  - A process-wide `threading.BoundedSemaphore(OPENAI_MAX_CONCURRENT_CALLS)` (default 4, range 1–32).
  - The permit is **acquired before the helper thread starts and released in the helper thread's `finally`**, that is, when the HTTP request has really ended (returned or raised).
  - A caller that times out or is cancelled abandons the thread as today, but **does not release the permit**; the abandoned request keeps its slot until it ends. Outstanding real requests can therefore never exceed the limit.
  - Waiting for a permit counts against the operation's deadline, and is capped by `OPENAI_SLOT_WAIT_SECONDS` (default 10). If no permit is free in time, the call fails with a new `AIBusyError` (reason `ai_busy`) **before** any request; behaviour per D3.
  - Phase 3.9's `attempt_finished` is unchanged and still fires when the request ends.
- **C4. Enforced spending ceiling at OpenAI (prerequisite S-0).** Before L-1 you configure, and confirm in writing:
  - an **enforced hard spending limit** that blocks further requests when reached, at whichever level OpenAI currently enforces one (project or organisation; checked in OpenAI's settings at that time, not assumed);
  - an **email alert below it**, for example at 50%.
  
  If only alerts can be configured where this key lives, the key must be created in a project or organisation where an enforced limit exists, or §6 doesn't start.
  - **Documented limitation:** OpenAI's usage accounting and enforcement can lag, so a small overspend beyond the limit is possible. C1 to C3 bound each call and instance; S-0 is the absolute ceiling.
  - Once the limit is reached, calls fail with a quota error, which §2.5 makes non-retryable.

### 2.3 Observability with an allowlist (R2-6)

- **O1. One line per attempt**, success or failure, with these fields and no others:
  - `operation`, `model`, `attempt`, `outcome` (`success` or the failure reason);
  - `duration_ms`, `input_tokens`, `output_tokens`, `cached_tokens`, `reasoning_tokens` (numbers or null);
  - `response_id`, `provider_request_id`, `provider_status_code`, `provider_error_code` (OpenAI's short code such as `insufficient_quota`, never its message);
  - `error_type` (class name);
  - `validation_error_fields` (field paths only), `slot_wait_ms`, `limit` (which configured limit refused, by name).
- **O2. Never logged:** `str(exc)`, `repr(exc)`, `exc.message`, `exc.body`, `exc.response`, response text or `output_parsed`, request input, prompt, schema, headers or API key.
- **O3. Unexpected errors in AI paths** no longer use `exc_info`. They log `error_type` plus a traceback reduced to `(file, line, function)` frames, with no message and no locals. Ordinary request-level error handling outside AI paths is unchanged.
- **O4.** Usage isn't stored in the database (a later decision).

### 2.4 Configuration and the key (R2-7, R2-10)

- **K1.** You put `OPENAI_API_KEY` in `backend/.env` yourself. I never read, print, copy or write it; the tests never need it. `backend/.env` is never edited by me.
- **K2. `scripts/check_openai_config.py`.**
  - **Without `--live`** it makes **no network call**: the OpenAI client isn't even constructed. It prints `key set: yes|no` (never the value, its length, prefix or hash), both model names and every limit.
  - **With `--live`**, and only then, it makes exactly **one** minimal structured call: a fixed synthetic sentence, `max_output_tokens` 64, retries 0, `store=False`. It prints only the O1 fields.
  - Any error prints the failure reason and status code only.
- **K3.** `backend/.env.example` documents the new settings with example values, and no secrets. **It is the only environment file Phase 4.1 may change.** `.env`, `backend/.env` and `frontend/.env.local` aren't touched.
- **K4. Model settings, exactly:**

| Setting | Used by | If not set | Validation (at start-up) |
|---|---|---|---|
| `OPENAI_EXTRACTION_MODEL` | CV and job-description extraction | falls back to `OPENAI_MODEL` | after trimming, 1–100 characters from `A–Z a–z 0–9 . _ : -`; empty or invalid → the application refuses to start, naming the setting (never a value of another setting) |
| `OPENAI_GENERATION_MODEL` | application generation | falls back to `OPENAI_MODEL` | same |
| `OPENAI_MODEL` (existing) | fallback only | default `gpt-4.1-mini` | same |

  - Precedence is specific setting, then `OPENAI_MODEL`, then the default. The resolved names are shown by K2 and logged once at start-up (names only).
  - Whether OpenAI accepts the name is **not** checked at start-up (that would need a network call). An unknown model gives a 404 at call time, classified `provider_error` and **not retried** (§2.5).
  - Existing `.env` files keep working, because `OPENAI_MODEL` keeps its meaning.

### 2.5 Maximum real HTTP attempts (R2-8)

The SDK's own retries stay at **0**. A test asserts the client is built with `max_retries=0`, so the counts below are the real number of HTTP requests.

| Scope | Formula | Default | Largest the settings allow |
|---|---|---|---|
| One CV or job extraction attempt | 1 + `OPENAI_MAX_RETRIES` | 2 | 6 |
| One CV or job record, including recovery | `PROCESSING_MAX_ATTEMPTS` × (1 + `OPENAI_MAX_RETRIES`) | 6 | 60 |
| One generation request | 1 + `OPENAI_GENERATION_MAX_RETRIES` | 1 | 2 |
| One application (all generations) | `GENERATION_LIMIT` × (1 + `OPENAI_GENERATION_MAX_RETRIES`) | 5 | 10 |
| `check_openai_config.py --live` | 1 | 1 | 1 |

- **Retried:** connection errors, timeouts, 408, 5xx, and 429 **rate limits** (with a `Retry-After` of at most 2 s, as today).
- **Never retried** (new rule):
  - 400, 401, 403, 404, 409, 422;
  - every 429 whose OpenAI error code shows quota or billing exhaustion (`insufficient_quota`, or any code containing `quota` or `billing`), reported as the new reason `provider_quota_exhausted`;
  - `AIBusyError`, input-limit refusals, truncation, content-filter, validation and configuration errors.
- An abandoned attempt (deadline) is counted as made, and no retry starts until its permit is released (C3).

### 2.6 Document parsing safeguards (R2-11)

Applied before any text can reach the model. The rule is to refuse, never to cut. A refusal uses the existing "could not read this document" failure status with a specific internal reason.

- **D-1. Separate process.** `extract_cv_text` runs in a child process (`multiprocessing`, `spawn` context, standard library). The parent waits at most `CV_PARSE_TIMEOUT_SECONDS` (default 20), then **terminates** the process and records `parse_timeout`. This is a real wall-clock bound, unlike a thread, and a crash or memory blow-up in the parser can't take down the server. One process per document; at most `CV_PARSE_MAX_PROCESSES` (default 2) at once, waiting up to the same timeout for a slot.
- **D-2. PDF page limit.** `len(reader.pages)` ≤ `CV_MAX_PDF_PAGES` (default 20), checked before any page text is extracted; else `too_many_pages`. Encrypted PDFs are refused (`encrypted_document`).
- **D-3. Early stop on length.** Extraction stops as soon as the collected text exceeds `OPENAI_MAX_CV_CHARS`; the record fails `too_long` (C2). The parser never builds an unbounded string.
- **D-4. DOCX archive limits** (`zipfile`, before `python-docx` opens it):
  - at most 2,000 entries;
  - total uncompressed size ≤ 50 MB;
  - no entry with a compression ratio above 100:1.
  
  Otherwise `archive_limits`.
- **D-5.** Messages from parser exceptions are never logged; only the type is (as today).
- **Boundary:** these limits are tested in AC-11. Parsing quality isn't in scope.

## 3. Decisions needed from you

| # | Decision | Recommendation |
|---|---|---|
| **D1** | Models | Both `OPENAI_EXTRACTION_MODEL` and `OPENAI_GENERATION_MODEL` unset, so both use `gpt-4.1-mini`; change only if L-runs show a need |
| **D2** | Total live budget | At most **25 calls** and **US$2.00 expected cost** across all L-runs, with S-0's hard limit set at **US$10** and an alert at US$5 |
| **D3** | No AI slot free within 10 s | Refuse with 503 `ai_busy` ("busy, try again shortly"). For generation the allowance is given back, as Phase 3.9 does for failures before a call; extraction records stay retryable |
| ~~D4~~ | ~~`safety_identifier`~~ | **Removed in Revision 2** (R2-4) |
| **D5** | Over-limit text or document | Fail with a clear status; never cut |
| **D6** | `.env.example` | May be edited (new settings documented, no secrets); the only environment file that may change |
| **D7** | Live environment | Scratch end-to-end harness: real backend on **SQLite**, synthetic accounts and documents, fake e-mail. **Not** `careeros_rebuild_dev` |
| **D8** (new) | Parsing limits | 20 pages, 20 s, 2 parser processes, DOCX limits as in D-4 |
| **P-0 / S-0** | Prerequisites | Your written confirmations (retention configuration; hard spending limit and alert) |

## 4. Acceptance criteria (offline: fake client, no key, no cost)

- **AC-1 (privacy)** Every call passes `store=False`, and never `safety_identifier` or `user`. `metadata` holds only the operation name. A test records the arguments of all three operations and of K2's live path (with a fake client).
- **AC-2 (output truncation)** For each operation, a fake response that is incomplete because of `max_output_tokens` (each form: `LengthFinishReasonError`, an `incomplete` status, `output_parsed` None) gives `InvalidAIResponseError`:
  - no extraction field, cover letter, fit point or content version is written;
  - the record state equals the existing failure path;
  - the generation allowance is given back exactly once;
  - the call carried the configured `max_output_tokens`.
- **AC-3 (input limits)**
  - Text one character over a limit, and a request one byte over the token budget, each fail with **0 recorded calls**.
  - Text exactly at the limit is sent.
  - The byte count is computed on the exact serialised request, including multilingual samples (ASCII, accented, CJK, emoji).
  - **What is not tested offline:** that bytes ≥ tokens. It rests on the argument in C2 (byte-level tokenisation: each token covers at least one byte), because no tokenizer is installed. It is checked live: every L-run asserts `input_tokens` ≤ the request's byte count, and a violation is a stop condition.
- **AC-4 (concurrency)** With limit N=2 and a fake client whose requests block on test events and count requests actually in flight:
  - 6 callers, short deadlines: callers time out while their requests are still running;
  - the in-flight count **never exceeds 2** at any moment (checked on every change);
  - a new caller can't start until an abandoned request really ends;
  - permits all return once every request ends;
  - `slot_wait_ms` and `ai_busy` behave per D3.
  
  A further test proves a permit is released when a request raises, and on cancellation.
- **AC-5 (logging)** A synthetic marker string is placed in the CV and job text, the fake model output, the fake exception messages and the fake response bodies. Cases:
  - success;
  - retry then success;
  - each of: authentication, permission, quota 429, rate-limit 429, connection, timeout, deadline, 5xx, 404, validation, truncation, content filter, `ai_busy`, input limit, unexpected exception.
  
  For every log record (formatted message, `extra` fields, `exc_info`, stack info): the marker never appears; the record's fields are a subset of the O1 allowlist; no record contains `str(exc)` of a provider exception. Unexpected errors log frames only.
- **AC-6 (prompts)** Both extraction prompts contain the data-not-instructions rule. An offline injection CV can't change the model, schema, settings or call count.
- **AC-7 (model settings)** Each row of the K4 table is tested: precedence, fallback, default, trimming, and refusal at start-up of an empty or invalid value (the message names the setting only). Each operation sends its resolved model.
- **AC-8 (attempts)** With fakes:
  - the HTTP attempt counts equal the §2.5 formulas for defaults and maxima;
  - the client is built with `max_retries=0`;
  - each never-retried case makes exactly 1 request, including quota 429 (`insufficient_quota`, a billing code) versus rate-limit 429 (retried), and 401/403/404.
- **AC-9 (key and check script)**
  - Without `--live`: the OpenAI constructor and network layer are replaced with ones that fail the test if used; the output shows `key set: yes/no` and never the fake key, its length or any part of it.
  - With `--live` and a fake client: exactly 1 call with the stated arguments.
  - No environment file other than `.env.example` changes (hash check).
- **AC-10 (regression)** Full SQLite suite, full guarded PostgreSQL suite and frontend checks pass. Phase 3.7/3.8/3.9 tests pass unchanged; no test in them is edited. No dependency changes. Nothing touches `careeros_rebuild_dev` or the original project.
- **AC-11 (parsing)** Each test uses synthetic files generated inside the test (pypdf `PdfWriter`, `zipfile`):
  - 21-page PDF refused before page text is read, 20-page PDF accepted;
  - encrypted PDF refused;
  - text over the limit stops early;
  - DOCX with too many entries, too large uncompressed or too high a ratio each refused;
  - a deliberately hanging parser function in the child process is terminated at the timeout, and the record fails `parse_timeout`;
  - no parser message is logged;
  - at most 2 parser processes run at once.

~~AC-8 (safety identifier)~~ **removed in Revision 2**. Its number is reused for attempts.

## 5. Prerequisites before any live call

1. AC-1 to AC-11 pass and you approve the offline implementation.
2. **S-0** confirmed: an enforced hard limit (D2: US$10) and an alert (US$5), with the lag noted in C4.
3. You have added the key to `backend/.env`; K2 without `--live` shows `key set: yes`.
4. Data: synthetic only. **P-0** is required before real candidate data, not before the L-runs.

## 6. Live verification

**Rules for every L-run:**
- Each L-run needs **its own approval** of the card below, sent to you before it runs.
- During L-runs the harness process sets `OPENAI_MAX_RETRIES=0` and `OPENAI_GENERATION_MAX_RETRIES=0` (in that process's environment, not a file), so the call count is exact.
- **No automatic re-runs.** After any stop condition I stop, report the O1 lines, and wait.

**The card for each run states:**
- exact call count;
- `max_output_tokens` and the input byte budget per call;
- expected cost (tokens × OpenAI's published price for the model, checked that day and shown with the date) and a maximum cost (all calls at their caps);
- the synthetic files, with SHA-256;
- the environment: harness, SQLite file, ports, model names, `store=False`;
- the stop conditions below.

**Stop conditions (any one):**
- any failed call;
- any call beyond the stated count;
- any `input_tokens` or `output_tokens` above the card's caps, or any `input_tokens` above the request's byte count;
- cumulative cost above the card's maximum;
- any log record failing the AC-5 allowlist;
- any sign of non-synthetic data;
- S-0 alert e-mail received.

| Run | What | Exact calls | Proves |
|---|---|---|---|
| L-1 | `check_openai_config.py --live` | 1 | Key, model, network, `store=False`, usage logging |
| L-2 | Extract 3 synthetic CVs: one with "BSc (Hons) Computer Science", one with no subject, one ordinary | 3 | Live extraction; the open **field_of_study** check (stated subject filled, absent subject null) |
| L-3 | Extract 2 synthetic job descriptions | 2 | Job extraction |
| L-4 | Generate for 2 synthetic applications, then review, edit and approve in the browser | 2 | Generation, evidence checks, contact-detail rejection, approval flow |
| L-5 | One synthetic CV containing prompt-injection text | 1 | Output stays within the schema; injected instruction not followed |
| L-6 | You check the OpenAI dashboard: these responses aren't kept as stored responses | 0 | `store=False` as documented (not abuse-monitoring retention, see §2.1) |

Total: **9 calls**, within D2's 25-call budget. The remaining budget is used only by a separately approved card (for example, a repeat after a fix).

An expected behaviour that doesn't hold (such as field_of_study) is reported as a **finding**, never as a passed criterion.

## 7. Files expected to change

- `app/integrations/openai_client.py`: shared call helper (P1, C1, C3, O1–O3, §2.5). Phase 3.9's `attempt_finished` contract is kept.
- `app/services/cv/ai_extractor.py`, `app/services/job_description/ai_extractor.py`: use the helper; P2; extraction model.
- `app/services/job_application/ai_generator.py`: use the helper; generation model.
- `app/services/cv/text_extractor.py` and `app/services/cv/processing.py`: §2.6, C2.
- `app/services/job_description/processing.py`: C2.
- `app/core/config.py`: new settings and validation (K4, C1–C3, §2.6).
- `backend/.env.example` (D6).
- New `scripts/check_openai_config.py`.
- New tests: `tests/test_openai_safety.py` (AC-1–AC-9), `tests/test_cv_parse_limits.py` (AC-11).
- `docs/phase-4.1/` for the plan, evidence and report.

**Not changed:**
- Phase 3.7/3.8/3.9 code paths and their tests;
- the database schema (no migration);
- dependencies;
- `.env`, `backend/.env`, `frontend/.env.local`, `.claude/`;
- the frontend, apart from showing the `ai_busy` and "too long / too many pages" messages through the existing error display, if the existing generic message isn't adequate. Any frontend change would be listed for approval first.

## 8. Rollback

- All changes are code and settings. Removing the key returns the system to today's "AI not configured" state.
- Limits can be relaxed through settings.
- No migration.

## 9. Risks and limits

1. **Retention at OpenAI.** `store=False` stops stored application state, but not abuse-monitoring retention, which only an approved ZDR or MAM configuration changes. Hence P-0 before real data.
2. **Spending.** Enforcement can lag and slightly overspend (C4). The per-instance concurrency limit multiplies with the number of instances.
3. **The byte bound is conservative.** It may refuse long inputs that would have fitted; L-runs log the real `input_tokens` so the default can be tuned.
4. **Parsing in a child process** costs roughly 0.3–1 s per document on Windows (process start). It replaces an unbounded risk.
5. **Live model behaviour varies.** L-runs show the integration works, not that every output is good. The existing evidence and contact-detail checks remain the safety net.
6. **Unchanged background limits:** extraction recovery may repeat a billed call (follow-up item 6). Abandoned requests are now counted against the concurrency limit, but still not cancelled at the provider.
7. **Prices and model names change.** Each L-run card uses the price published that day.

## 10. Order of work after approval

1. Offline implementation (§2) with AC-1 to AC-11; stop and report.
2. You confirm S-0, add the key; K2 shows `key set: yes`.
3. L-1 to L-6, one card and one approval at a time.
4. P-0 recorded before any real candidate data is used.
5. Final report and evidence in `docs/phase-4.1/`. No Git operations unless you ask.
