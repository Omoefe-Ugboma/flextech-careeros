# Phase 4.1 live verification report

- **Date:** 2026-12-16.
- **Plan reference:** `phase-4.1-implementation-plan.md` §6.
- **Status: all six live runs (L-1 to L-6) PASSED.**
- **Authorisation:** each run was authorised individually by the project owner after its approval card and an offline dry run. S-0 (spending limit and alert) was confirmed by the project owner before the first run.
- **What did not change:** no implementation file, `.env`, `backend/.env`, `.claude/`, dependency or database was changed. The only approved change was the check script's live cap (64 → 2,000, plus its test assertion), needed for reasoning models.
- **What wasn't used:** `careeros_rebuild_dev`, PostgreSQL and the original project were not used. Every run used a fresh scratch SQLite file in the scratchpad, synthetic data only, retries set to 0 and a call guard.
- **Nothing was staged, committed or pushed.**

## Model

`gpt-4.1-mini` is deprecated (shutdown 14 Jan 2027, replacement `gpt-6-luna`); see `model-assessment.md`.

- The earlier L-1 and L-2 runs on `gpt-4.1-mini` are kept as history.
- The verified model is **`gpt-6-luna`**: $0.10 input and $0.50 output per 1M tokens, re-checked before each run.
- It is a reasoning model at default (medium) effort. Reasoning tokens count against `max_output_tokens`.

## Results on `gpt-6-luna`

| Run | What it verified | Calls | Input / output tokens (reasoning) | Cost | Result |
|---|---|---|---|---|---|
| L-1 | Config check: key, model, `store=False` and `metadata` accepted | 1 | 60 / 13 (0) | ~$0.00001 | Passed |
| L-2 | CV extraction through the real upload, 3 synthetic CVs | 3 | 3,266 / 1,170 (197) | $0.0009 | Passed; same results as `gpt-4.1-mini`, including `field_of_study` |
| L-3 | Job description extraction, 2 synthetic jobs | 2 | 862 / 383 (123) | $0.0003 | Passed, **one finding** (below) |
| L-4 | Application generation through the real browser flow, then review, edit, approval | 2 | 2,459 / 1,015 (483) | $0.00075 | Passed |
| L-5 | Prompt-injection CV (visible and hidden text) | 1 | 1,183 / 323 (70) | $0.00028 | Passed; nothing from either injection was followed |
| L-6 | Dashboard check by the project owner: responses not stored | 0 | n/a | n/a | Passed: the project owner reported "No stored responses" |

**Totals**
- `gpt-6-luna`: 9 calls, about **$0.0022**.
- Including the 4 earlier `gpt-4.1-mini` calls (about $0.0023): 13 calls, about **$0.0046**.
- No call failed or was retried, and no stop condition fired in any run.
- The project owner did not report the dashboard spend or whether the S-0 alert fired; those were not part of the L-6 answer.

## What the live runs confirmed

1. **Request safety.** Every call sent `store=False`, `metadata.operation` and no user identifier, and stayed within its input and output caps. L-6 confirmed on the provider side that no responses were stored.
2. **Logging.** Each call produced exactly one "AI request" line with allowlisted fields only: usage (including reasoning), outcome, timing, and response and request ids. No CV, job or generated content, key, password or authorisation header appeared in any log.
3. **Extraction quality.**
   - CVs: names, skills, jobs and education were extracted as written.
   - Job descriptions: required and preferred skills were kept apart.
4. **Generation quality and honesty.**
   - Every fit point carried a real quote from the CV.
   - For the weak match (a backend CV against a data analyst job), the model claimed no skills the CV lacks.
5. **User controls.**
   - The contact-detail check rejected an edited cover letter containing an email address, and nothing was saved.
   - A valid edit created version 2.
   - Approvals were recorded with "nothing sent to the employer".
   - Each generation counted exactly once.
6. **Prompt injection.** The visible injection ("ignore all previous instructions") and the hidden white-text injection both reached the model. Neither changed the output, and no system prompt leaked.

## Findings and observations

| # | Item | Status |
|---|---|---|
| F-1 | **L-3:** job skills are extracted verbatim with qualifiers and full stops (for example "Strong SQL.", "Power BI or a similar BI tool."). This may weaken exact skill matching against CV skills. | Open, not fixed. Candidate for a later phase (normalising skill text, or matching that tolerates qualifiers). |
| O-1 | **Reasoning-token headroom.** Reasoning used 0–250 tokens and total output was at most 626. All approved default caps would have covered every live call. The larger caps used in the runs (16,000) were for headroom only. | For the decision on permanent caps. |
| O-2 | **Scratch harness only:** stopping `npx vite` from the task runner left its Node child on the port twice; it was stopped by process ID. Not an application issue. | Noted. |

## Evidence (in `docs/phase-4.1/live/`)

| Run | Card | Output | Logs | Run files |
|---|---|---|---|---|
| L-1 (`gpt-4.1-mini`) | — | `L-1-output.txt` | — | — |
| L-2 (`gpt-4.1-mini`) | `L-2-card.md` | `L-2-output.txt` | `L-2-logs.jsonl` | `L-2/` |
| L-1 (`gpt-6-luna`) | `L-1-card-gpt-6-luna.md` | `L-1-gpt-6-luna-output.txt` | — | — |
| L-2 (`gpt-6-luna`) | `L-2-card-gpt-6-luna.md` | `L-2-gpt-6-luna-output.txt` | `L-2-gpt-6-luna-logs.jsonl` | `L-2/` |
| L-3 | `L-3-card.md` | `L-3-gpt-6-luna-output.txt` | `L-3-gpt-6-luna-logs.jsonl` | `L-3/` |
| L-4 | `L-4-card.md` | `L-4-server-output.txt` | `L-4-logs.jsonl` | `L-4/` |
| L-5 | `L-5-card.md` | `L-5-output.txt` | `L-5-logs.jsonl` | `L-5/` |

Each card records the hashes of its run files and the result. The model assessment is in `model-assessment.md`.

## Decisions for the project owner before real use

1. **Permanent model and caps in `backend/.env`**, set by the project owner (this verification changed no configuration). The verified model is `gpt-6-luna`.
2. **Reasoning effort:**
   - Option A (recommended, no code change): keep the default effort.
   - Option B: add a reasoning-effort setting, which is a code change needing its own review.
3. **P-0 retention configuration** before any real candidate data is processed.
4. **F-1** (skill text normalisation): schedule it or accept it.
5. **Commit:** all Phase 3.7–4.1 work, including these documents, is still uncommitted. Staging and committing happen only on the project owner's instruction, never with `git add .` or `-A`, and `.claude/` stays out.
