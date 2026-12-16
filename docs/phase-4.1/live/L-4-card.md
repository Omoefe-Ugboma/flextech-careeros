# L-4 approval card: live application generation, then review, edit and approve in the browser

- **Status:** prepared 2026-12-16. **Not run.** Needs your explicit authorisation.
- **Plan reference:** `phase-4.1-implementation-plan.md` §6, run L-4.
- **Prerequisites met:**
  - S-0 confirmed by you;
  - L-1, L-2 and L-3 revision 2 all passed on `gpt-6-luna`.

| | |
|---|---|
| **Calls** | Exactly 2 generation calls, one per application. No retries (`OPENAI_GENERATION_MAX_RETRIES=0` in the server process only). The server's call guard refuses a 3rd. No regeneration, no automatic re-run |
| **Path** | The real backend and frontend: Discover Jobs, Prepare application, Generate, review, Edit, Approve. Generation runs through `generate_for_candidate`, with the provider slot reserved before counting, then `parse_structured` and the evidence and contact-detail checks |
| **Model** | **`gpt-6-luna`**, set as `OPENAI_GENERATION_MODEL` in the server's process environment only (no file or `.env` change). The server refuses to start if it isn't applied |
| **Reasoning** | Default effort (medium); reasoning tokens count against the cap and are logged as `usage_reasoning` |
| **Request** | `store=False`, `metadata.operation=application_generation`, no user identifier |
| **Output cap** | `max_output_tokens` = **16,000** per call (server process only; the approved default is 3,000). This leaves room for reasoning; L-2 and L-3 used 41–82 reasoning tokens |
| **Input caps (measured by dry run)** | Application 1 (Backend Python Engineer): 5,765 bytes · Application 2 (Data Analyst): 5,533 bytes |
| **Price** | `gpt-6-luna`: $0.10 input and $0.50 output per 1M tokens (pricing page, re-checked 2026-12-16; checked again just before the run) |
| **Expected cost** | About **$0.001** |
| **Maximum cost** | **$0.017** (all input bytes as tokens + 2 × 16,000 output tokens) |

## Environment

- **Backend:** `serve_l4.py --live` on **127.0.0.1:8799**, using a fresh scratch SQLite file that it creates. It refuses to start unless the engine is that file. The recovery worker is off. `careeros_rebuild_dev`, PostgreSQL and the original project are not touched.
- **Frontend:** the existing Vite dev server on **localhost:5299**, with `VITE_API_BASE_URL=http://localhost:8799` set in that process only. No frontend files change.
- **Not using the existing preview entries:** the configured backend reads `backend/.env`, which points at the dev database, and `.claude/` may not be changed. So I start both servers myself and open them in the built-in browser by URL.
- **Seed:** `l4-seed.json`, with no extra API calls:
  - the synthetic CV 1 ("Alex Synthetic") as extracted in L-2 on `gpt-6-luna`;
  - the two synthetic jobs as extracted in L-3 revision 2.
- **Test sign-in:** a scratch account `l4.synthetic@example.com` with a password generated at start-up, written only to a scratch file. It is never shown in chat and exists only in this run's database.

| File | SHA-256 |
|---|---|
| `serve_l4.py` | `ec51b0233f992a7312fd03cc2f2838030eef3190d595eef9459039b032fa970a` |
| `l4-seed.json` | `2d7e2151bea3a6e95c26564a4147317e649dca907dee6e36135f82acd42680ff` |

Both are in `docs/phase-4.1/live/L-4/`.

## Steps in the browser (I drive the built-in browser; you can watch or take over)

1. **Application 1 (Backend Python Engineer):**
   - Prepare application, then Generate. This is **call 1**.
   - Review: each fit point is shown beside its CV evidence.
   - Edit: add an email address to the cover letter, and expect it to be **rejected** with nothing saved.
   - Make a valid edit, which saves version 2.
   - **Approve** version 2. Nothing is sent to anyone.
2. **Application 2 (Data Analyst):**
   - Prepare application, then Generate. This is **call 2**.
   - Review it, then **approve** version 1 without editing.

## Dry run (fake provider, placeholder key, no network), 2026-12-16

All steps worked in the built-in browser:
- sign-in;
- both jobs listed;
- two applications created and generated, with exactly 2 fake calls, model `gpt-6-luna`, cap 16,000 and `store=False`;
- the fit point shown beside its evidence;
- the email edit rejected with "The cover letter contains an email address…" and nothing saved;
- the valid edit saved as version 2;
- version 2 approved ("Nothing has been sent to the employer");
- 4 generations remaining after the first generation.

0 requests to api.openai.com. The logs held no content.

One ERROR line appeared. It came from Windows' asyncio (`ConnectionResetError` 10054 when the browser closed a connection), not from the application, and contained no content.

## Expected results

1. Each generation: one call, tokens within the caps, content saved as version 1, and the generation counted once.
2. The content passes the evidence and contact-detail checks. Unverifiable fit points are dropped, and each kept point shows real CV evidence.
3. The email edit is rejected; the valid edit is saved; both approvals are recorded.
4. Logs: allowlisted "AI request" lines only. No CV, job or generated content, key or sign-in details.

**A generation the checks reject** is a **finding**, not a failure of L-4, and is not regenerated. An example would be the model inventing a contact detail, which is recorded as `generation_failed` and still counted under the Phase 3.9 rule.

**Fit points that are relevant in form but weak in substance** are also reported as findings. An example would be pairing a Python skill with a SQL requirement.

## Stop conditions (any one)

- Any failed or rejected provider call (including truncation at 16,000): stop before the next generation.
- More than 2 calls (the guard refuses a 3rd).
- Input tokens above an application's byte cap, or output tokens above 16,000.
- Cumulative cost above $0.017.
- Any AI log record outside the allowlist, or any content, key or password in any log.
- Any sign of non-synthetic data, or the S-0 alert email.

## Report after the run

- Each "AI request" log line: usage, reasoning, and response and request ids.
- The actual cost.
- The generated cover letters and fit points (synthetic content), with my assessment of evidence quality.
- The edit rejection, the saved version, and both approvals.
- Screenshots.
- At the end the servers are stopped and the scratch data stays in the scratchpad.

## Result (run 2026-12-16 13:33–13:35 UTC, authorised by the project owner): PASSED

| Application | Status | Input tokens / cap | Output tokens / cap | Reasoning | Time |
|---|---|---|---|---|---|
| 1 Backend Python Engineer | generated, edited (v2), approved | 1,255 / 5,765 | 626 / 16,000 | 250 | 8.0 s |
| 2 Data Analyst | generated (v1), approved | 1,204 / 5,533 | 389 / 16,000 | 233 | 4.3 s |

- Total: 2 calls (2 HTTP requests), no retries, no regeneration. Actual cost **$0.00075** (maximum $0.017).
- **Application 1 content:**
  - an accurate cover letter;
  - 5 fit points, each backed by real CV evidence: Python (summary), "FastAPI or Django" (two work-experience quotes), PostgreSQL (work experience), the degree requirement (education), and REST APIs (summary).
- **Application 2 content, honest about a weak match:**
  - the CV has no SQL, Power BI or Excel, and the model claimed none of them;
  - 1 fit point: the Computer Science BSc meets "bachelor's or master's degree in a numerate subject";
  - the cover letter says the background is backend development.
- **Edit and approval:**
  - adding an email address was **rejected** ("The cover letter contains an email address…") and nothing was saved;
  - the valid edit was saved as version 2;
  - both approvals were recorded ("Nothing has been sent to the employer").
- **Database (scratch):**
  - each application `generation_count` = 1, `generated`, `approved`;
  - approvals on version 2 and version 1;
  - events created → generation_requested → generation_completed → (content_edited) → approved;
  - no record of the rejected edit.
- **Logs:** 58 lines, all INFO. 2 "AI request" lines, allowlisted fields only. No CV, job or generated content, key, authorisation header or the test password.
- No stop condition fired. Both servers were stopped afterwards; the scratch data stays in the scratchpad.
- **Reasoning on generation:** 233–250 tokens, total output at most 626. The approved default generation cap (3,000) would have covered this run.
- Evidence: `L-4-server-output.txt`, `L-4-logs.jsonl`.
- **Operational note:** stopping `npx vite` from the task runner left its Node child listening on 5299 (twice). I found it by port and command line and stopped it by process ID. This only affects how the scratch harness is cleaned up, not the application.
