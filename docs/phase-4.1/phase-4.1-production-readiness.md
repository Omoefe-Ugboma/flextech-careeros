# Phase 4.1 closure and production-readiness report

- **Date:** 2026-12-16.
- **Status:** Phase 4.1 offline implementation and live verification (L-1 to L-6) are complete and accepted by the project owner.
- **This report:** records the five outstanding decisions. It is a **proposal awaiting approval**.
- **What did not change:** no code, configuration, `.env`, `backend/.env`, `.claude/` or database was changed, and nothing was staged, committed or pushed.
- **Companion documents:**
  - `live/live-verification-report.md`;
  - `F-1-skill-normalisation-proposal.md`.

---

## Decision 1: permanent model

- **Model:** `gpt-6-luna`, at its default reasoning effort, with no new reasoning setting and no code change.
- **Configuration:** a setting change only, and the project owner makes it in `backend/.env`.
- **What the code does today:**
  - CV extraction and job-description extraction share one model setting and one output cap ("extraction").
  - Application generation has its own.
  - Both fall back to `OPENAI_MODEL`, whose code default is still the deprecated `gpt-4.1-mini`. So **`OPENAI_MODEL` must be set explicitly**.

| Variable | Recommended value | Applies to | Current code default |
|---|---|---|---|
| `OPENAI_MODEL` | `gpt-6-luna` | Fallback for all operations, and the config check script | `gpt-4.1-mini` (deprecated) |
| `OPENAI_EXTRACTION_MODEL` | `gpt-6-luna` | CV extraction **and** job-description extraction | unset → `OPENAI_MODEL` |
| `OPENAI_GENERATION_MODEL` | `gpt-6-luna` | Application generation | unset → `OPENAI_MODEL` |
| `OPENAI_EXTRACTION_MAX_OUTPUT_TOKENS` | `6000` (Decision 2) | CV and job extraction | 4000 |
| `OPENAI_GENERATION_MAX_OUTPUT_TOKENS` | `4000` (Decision 2) | Application generation | 3000 |
| `OPENAI_MAX_INPUT_TOKENS` | `40000` (unchanged; see O-3) | All operations (request byte budget) | 40000 |
| `OPENAI_MAX_CV_CHARS` | `32000` (see O-3) | CV text | 60000 |
| `OPENAI_MAX_JOB_CHARS` | `30000` (unchanged) | Job description text | 30000 |
| `OPENAI_MAX_RETRIES` | `1` (unchanged) | Extraction | 1 |
| `OPENAI_GENERATION_MAX_RETRIES` | `0` (unchanged) | Generation | 0 |
| `OPENAI_TIMEOUT_SECONDS`, `OPENAI_CONNECT_TIMEOUT_SECONDS`, `OPENAI_DEADLINE_SECONDS` | `60`, `5`, `132` (unchanged) | All | same |
| `OPENAI_MAX_CONCURRENT_CALLS`, `OPENAI_SLOT_WAIT_SECONDS` | `4`, `10` (unchanged) | All | same |

The live calls took 3.4 to 8.0 seconds, well inside the 60-second timeout and the 132-second deadline.

**After editing `backend/.env`:** run `python -m scripts.check_openai_config` (1 call, about $0.00001). It confirms the key and model. This is a paid call, so it is the project owner's to run.

---

## Decision 2: token caps

**Live evidence on `gpt-6-luna`**

| Operation | Calls | Max input tokens (request bytes) | Max output tokens | Reasoning tokens | Current cap |
|---|---|---|---|---|---|
| CV extraction (L-2, L-5) | 4 | 1,183 (6,020) | 476 | 59–70 | 4,000 |
| Job extraction (L-3) | 2 | 438 | 211 | 41–82 | 4,000 (shared) |
| Application generation (L-4) | 2 | 1,255 (5,765) | 626 | 233–250 | 3,000 |
| Config check (L-1) | 1 | 60 | 13 | 0 | 2,000 (in code) |

**Limit of the evidence:** the synthetic CVs and job descriptions were each about one page. They show the model's behaviour and reasoning ratio, but not a worst-case document. The proposed caps therefore come from the largest output the schemas allow, not only from the observed maximum.

| Operation | Proposed cap | Margin over observed | Justification |
|---|---|---|---|
| Extraction (CV and job) | **6,000** (from 4,000) | 12.6× | Output grows with the document. A dense multi-page CV (8–10 jobs with responsibilities, several degrees and projects) can produce about 2,500–3,500 tokens of JSON. Reasoning was 12–40% of output for extraction. 4,000 could truncate such a CV, and a truncated extraction fails with no partial save, so the candidate's upload fails. 6,000 covers that case with headroom. |
| Generation | **4,000** (from 3,000) | 6.4× | Output is bounded by the schema: a cover letter of at most 5,000 characters (about 1,250 tokens) plus at most 5 fit points with quotes (about 750), about 2,100 in all. Reasoning was 37–60% of output here, so a maximum-length answer could need about 3,300. 3,000 leaves no margin; 4,000 does. A truncation still returns the generation allowance exactly once (Phase 4.1 rule), so the candidate loses nothing. |
| Input byte budget | **40,000** (unchanged) | 6.6× | Largest request was 6,020 bytes. The budget limits the worst-case input cost to $0.004 per call. |
| Config check | **2,000** (unchanged, approved) | 154× | Fixed in code; 1 call per manual check. |

**Worst-case cost per call at the proposed caps** (at $0.10 input and $0.50 output per 1M tokens):
- Extraction: 40,000 input + 6,000 output = **$0.007**, or $0.014 with its 1 retry.
- Generation: 40,000 input + 4,000 output = **$0.006**, with no retry.

A cap is a ceiling, not a cost. Typical calls cost $0.0001–$0.0004.

**O-3, input limits are inconsistent (configuration only).**
- `OPENAI_MAX_CV_CHARS` is 60,000, but the whole request must fit 40,000 bytes.
- The prompt and schema take about 4,800 bytes, so a CV over about 35,000 characters is refused by the generic byte budget, never by the clearer "CV too long" limit.
- Proposal: set `OPENAI_MAX_CV_CHARS=32000`, so the CV-specific limit is the one that applies and leaves room for the request around it.
- The alternative, raising `OPENAI_MAX_INPUT_TOKENS` to about 70,000, raises the worst-case cost.
- Job descriptions (30,000 plus overhead) fit already, as long as the text is ASCII.

**Note:** the extraction cap is shared. Raising it for CVs also raises it for job descriptions, which is harmless: their output is small.

---

## Decision 3: P-0 retention readiness checklist

Source: OpenAI, "Data controls in the OpenAI platform", https://developers.openai.com/api/docs/guides/your-data, read 2026-12-16. **No real candidate data is processed until every "Required" item is resolved.**

### A. Responses API application state
- [x] Every call sends `store=false`. This is enforced in `parse_structured` and covered by tests. The page gives a 30-day application-state retention **by default or with `store=true`**.
- [x] L-6: the project owner confirmed no stored responses in the dashboard.
- [x] Not used: background mode, conversations, files, vector stores, containers.
- [ ] **Required:** confirm in the dashboard (project → data controls) that no project-level logging setting overrides this, for the production project and key.

### B. Abuse-monitoring retention
- [ ] **Required decision:** by default, API inputs and outputs are kept in abuse-monitoring logs **for up to 30 days**. Longer is possible where law or harm prevention requires it.
  - **`store=false` does not change this.**
  - So CV text, job text and generated content are held by OpenAI for up to 30 days unless ZDR or MAM is approved.
  - Either accept this with a DPA and candidate notice (sections E and F), or apply for C or D.

### C. Zero Data Retention (ZDR) eligibility
- **What it is:** customer content is excluded from abuse-monitoring logs, and `store` is always treated as false.
- **How to get it:** **only with prior approval by OpenAI** and acceptance of extra requirements, through OpenAI sales.
- **Fit for this application:** `/v1/responses` is listed as eligible (with limitations). This application uses none of the features listed as ineligible: conversations, threads, assistants, files, vector stores, batches, fine-tuning.
- [ ] **Required if chosen:** confirm with OpenAI that the **structured outputs** used by this application are covered. The page does not say either way.

### D. Modified Abuse Monitoring (MAM) eligibility
- **What it is:** content is excluded from abuse-monitoring logs across all API endpoints. Rare image and file safety classifiers are the exception, and this application sends neither.
- **How to get it:** same prior approval as ZDR.
- **Compared with ZDR:** an alternative that excludes content from monitoring logs without ZDR's endpoint limits.
- **Even with ZDR or MAM:** the page notes that specific safety-retention programmes can still keep content for review.

### E. Organisational and contractual requirements
- [ ] **Required:** a Data Processing Addendum with OpenAI covering CV data, with OpenAI recorded as a sub-processor. The DPA is not on the data-controls page; it comes from OpenAI's business terms.
- [ ] **Required:** confirm the organisation has **not opted in** to sharing API data for training. API data is not used for training by default.
- [ ] **Required:** a lawful basis and a DPIA for AI processing of candidate CVs (special-category data can appear in CVs).
- [ ] **Required:** a candidate-facing privacy notice covering AI processing, OpenAI as processor, and the retention above.
- [ ] **Decide:** data residency. OpenAI has a separate data-residency guide (not yet reviewed) if UK or EU residency is required.
- [ ] **Decide:** who in the organisation can see API usage and logs in the OpenAI dashboard.
- [x] Spending limit and alert (S-0) in place.

### F. CareerOS's own retention
- [ ] **Required:** confirm the application's own retention for CVs, extracted data, applications and audit records (see `docs/data-retention.md`), and that it is consistent with the privacy notice.

**P-0 is resolved when:**
- A, B and E are ticked;
- C or D is either approved or consciously declined, with the 30-day abuse-monitoring retention disclosed;
- F is confirmed.

---

## Decision 4: F-1 skill extraction

- **Status:** F-1 stays **open and tracked**. Nothing was changed.
- **Proposal:** `F-1-skill-normalisation-proposal.md`. It keeps the original extracted text unchanged and adds a deterministic canonical key for matching only. That means no AI call, no new data sent, and no migration.
- **Examples:** "SQL", "Strong SQL." and "Advanced SQL" all map to `sql`, with qualifiers `strong` and `advanced` kept as context.
- **Scheduling:** it needs its own plan and approval in a later phase.

---

## Decision 5: Git protection

- **Inspected:** `rebuild-v2` at `7856439`.
- **Working tree:** 47 modified tracked files and 109 untracked files (156 in all).
- **Staged:** nothing.
- **Untracked databases and environment files:** none. The scratch SQLite files and test sign-in files live in the session scratchpad, outside the repository.

### Excluded

| Path | Reason |
|---|---|
| `.claude/launch.json` | Local configuration, never staged |
| `backend/.env`, `frontend/.env.local` | Secrets; not in the change list (ignored) |
| Scratch databases, test sign-in files, dry-run logs | Outside the repository |

### Needs your decision before staging

| Path | Why |
|---|---|
| `backend/.env.example` | Named "env", but a **template**: it adds only the names and defaults of the 17 new settings from Phases 3.7–4.1 and changes no credential. It contains an example database URL (local test port 5436, a 13-character password) that is **already committed at HEAD**, so staging it does not newly expose anything. **Recommend including it**, so the new settings are documented, once you confirm that the example password is not a real one. I have not compared it with `backend/.env`. If you'd rather not, exclude it. |
| `frontend/package.json`, `frontend/package-lock.json` | Add `vitest ^5.1.2` (dev) and a `test` script from Phase 3.7's frontend tests. A dependency change, already reviewed in 3.7. **Recommend including them**, or the frontend tests cannot run. |

### Secret scan of every proposed file

A pattern scan looked for API keys, bearer tokens, private keys and database URLs with credentials. Values were not printed.

| Files | Finding |
|---|---|
| 13 evidence logs (`docs/phase-3.8/evidence/*`, `docs/phase-4.1/evidence/pg-full*.txt`) | Database URLs with the **password masked**; host, port and database `careeros_rebuild_test` only |
| `backend/tests/test_openai_*.py` | Fake `sk-` test keys |
| `backend/tests/test_recovery.py`, `backend/tests/test_refresh_families.py` | Placeholder test URLs whose credentials already appear in committed test files |

No real secret was found.

The live evidence holds synthetic data only. It includes:
- `.docx` CVs for fictional people (on example.com, with 555 numbers);
- logs with provider response ids.

### Proposed staging list (explicit paths; not run)

**Backend: application code (21)**
```
backend/app/api/auth.py
backend/app/core/config.py
backend/app/core/errors.py
backend/app/integrations/openai_client.py
backend/app/models/__init__.py
backend/app/models/audit_guards.py
backend/app/models/job_application.py
backend/app/models/job_application_approval.py
backend/app/models/refresh_token.py
backend/app/models/refresh_token_family.py
backend/app/services/auth/login.py
backend/app/services/auth/password_reset.py
backend/app/services/auth/refresh.py
backend/app/services/cv/ai_extractor.py
backend/app/services/cv/processing.py
backend/app/services/cv/text_extractor.py
backend/app/services/job_application/ai_generator.py
backend/app/services/job_application/generation.py
backend/app/services/job_application/service.py
backend/app/services/job_description/ai_extractor.py
backend/app/services/processing/recovery.py
```

**Backend: migrations and scripts (4)**
```
backend/migrations/env.py
backend/migrations/versions/3f8a1c2d9b47_audit_integrity.py
backend/migrations/versions/e7a99196dc73_add_refresh_token_families.py
backend/scripts/check_openai_config.py
```

**Backend: tests (26)**
```
backend/tests/conftest.py
backend/tests/parse_helpers.py
backend/tests/pg_cleanup.py
backend/tests/test_ai_deadline.py
backend/tests/test_ai_failure_logging.py
backend/tests/test_application_deadline_overlap.py
backend/tests/test_application_finalisation_postgres.py
backend/tests/test_application_generation.py
backend/tests/test_application_recovery.py
backend/tests/test_audit_integrity.py
backend/tests/test_audit_integrity_postgres.py
backend/tests/test_auth_api.py
backend/tests/test_auth_login.py
backend/tests/test_auth_refresh.py
backend/tests/test_cv_extraction.py
backend/tests/test_cv_parse_limits.py
backend/tests/test_job_applications_postgres.py
backend/tests/test_openai_corrections.py
backend/tests/test_openai_safety.py
backend/tests/test_password_reset.py
backend/tests/test_pg_cleanup_checks.py
backend/tests/test_processing_postgres.py
backend/tests/test_recovery.py
backend/tests/test_refresh_families.py
backend/tests/test_refresh_families_postgres.py
backend/tests/test_refresh_protocol.py
```

**Frontend (18)**
```
frontend/src/App.css
frontend/src/App.tsx
frontend/src/context/AuthContext.tsx
frontend/src/context/auth-context.ts
frontend/src/lib/api.ts
frontend/src/lib/api.test.ts
frontend/src/lib/applicationLabels.ts
frontend/src/lib/redirect.ts
frontend/src/lib/redirect.test.ts
frontend/src/lib/session.ts
frontend/src/lib/session.test.ts
frontend/src/lib/session.crosstab.test.ts
frontend/src/pages/ApplicationDetailPage.tsx
frontend/src/pages/JobsPage.tsx
frontend/src/pages/LoginPage.tsx
frontend/src/test/fakes.ts
frontend/src/types/application.ts
frontend/vite.config.ts
```

**Documentation and evidence:** every untracked path under the folders below, file by file as `git status` lists them, with no other files:
```
docs/data-retention.md
docs/deployment-database-roles.md
docs/phase-3.7/   (3 documents + 8 evidence files)
docs/phase-3.8/   (2 documents + 20 evidence files)
docs/phase-4.1/   (6 documents including this report + 8 evidence files + live/ 34 files)
```

Totals: 69 code, test and config paths, 2 + 11 + 22 + 48 = 83 documentation paths, and 3 on your decision. That is 155 of the 156 entries in `git status`; the one left out is `.claude/launch.json`.

**On your decision:**
```
backend/.env.example
frontend/package.json
frontend/package-lock.json
```

### Committing

- Stage with explicit paths only (`git add -- <paths>`), **never `git add .` or `-A`**.
- Check `git diff --cached --name-only` against this list before committing.
- I recommend **one commit per phase** (3.7 auth and refresh families; 3.8 audit integrity; 3.9 and 4.1 AI safety, generation and live evidence), with the exact file split prepared for your review.
- Several files changed in more than one phase, so a per-phase split needs partial staging, or a single combined commit.
- **Push:** only to `rebuild-v2`, never to `main`, and only on your instruction.

---

## Summary of what awaits your approval

1. **Decision 1:** set the model variables in `backend/.env` yourself, including `OPENAI_MODEL`, then run the config check.
2. **Decision 2:**
   - extraction cap 6,000;
   - generation cap 4,000;
   - input budget unchanged;
   - `OPENAI_MAX_CV_CHARS` set to 32,000 to fix O-3.
3. **Decision 3:** complete the P-0 checklist. Real candidate data stays blocked until then.
4. **Decision 4:** F-1 stays open; the proposal awaits scheduling.
5. **Decision 5:**
   - the staging list;
   - include or exclude `backend/.env.example` and the frontend package files;
   - commit structure (per phase or combined).

---

## Approval record

**2026-12-16:** the project owner approved all five decisions as proposed ("Approve all five").

| # | Approved | Who acts next |
|---|---|---|
| 1 | `gpt-6-luna` as the permanent model at default reasoning effort, with no new reasoning setting. Set `OPENAI_MODEL`, `OPENAI_EXTRACTION_MODEL` and `OPENAI_GENERATION_MODEL`. | Project owner edits `backend/.env`, then runs the config check (1 paid call) |
| 2 | `OPENAI_EXTRACTION_MAX_OUTPUT_TOKENS=6000`, `OPENAI_GENERATION_MAX_OUTPUT_TOKENS=4000`, `OPENAI_MAX_INPUT_TOKENS=40000` (unchanged), `OPENAI_MAX_CV_CHARS=32000` (O-3) | Project owner, in `backend/.env`. Code defaults and `.env.example` are unchanged. |
| 3 | P-0 checklist as written. Real candidate data stays blocked until P-0 is resolved. | Project owner and organisation |
| 4 | F-1 stays open; the normalisation proposal awaits scheduling in a later phase | Future phase plan |
| 5 | The staging list of 155 explicit paths, excluding `.claude/launch.json`. It includes `backend/.env.example`, `frontend/package.json` and `frontend/package-lock.json`. Approving it is taken as confirming that the example password in `.env.example` is not a real credential. | Staging and committing only on the project owner's separate instruction; commit structure still to be chosen |

This approval does not authorise staging, committing or pushing. No code, configuration, `.env`, `.claude/`, database or Git state was changed in recording it.
