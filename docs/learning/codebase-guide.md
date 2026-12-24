# Codebase guide

How the code is organised, and what happens inside it for the requests that matter most. Paths starting `app/` are under `backend/`; paths starting `src/` are under `frontend/`. Written against commit `d666282`; file names checked again against v1.0 on 2026-12-24.

## 1. The rule behind the folders

A request travels one way, and each layer has one job:

```
src/pages → src/lib/*Api.ts → HTTP → app/api → app/services → app/models → PostgreSQL
                                                    └→ app/integrations → OpenAI
```

| Folder | Its one job | Should not contain |
|---|---|---|
| `app/api` | Turn HTTP into a function call: route, permission, status code | Long business rules |
| `app/schemas` | The shape of what comes in and goes out | Database access |
| `app/services` | Business rules | Route definitions |
| `app/models` | Tables and their constraints | Decisions |
| `app/integrations` | Calls to OpenAI | Knowledge of candidates or jobs |
| `app/core` | Things every part needs: settings, database, errors, logging | Features |

The rule has exceptions. `app/api/candidates.py` runs the steps of a CV upload itself, and some services raise HTTP errors directly. Being able to point at these, and say what you would do about them, is worth more in an interview than claiming perfection.

## 2. Backend map

### `app/core`

| File | What it does |
|---|---|
| `app/core/config.py` | Every setting, validated at start-up. A dangerous combination stops the application from starting |
| `app/core/database.py` | Engine, connection pool, `get_db()` (one session per request), optional query time limit |
| `app/core/errors.py` | One shape for every error: `detail`, `code`, `request_id` |
| `app/core/request_context.py` | Request id, access log, last-resort 500 |
| `app/core/logging_config.py` | JSON logs |
| `app/core/security_headers.py` | Security headers on every response |
| `app/core/client_ip.py` | The visitor's address, from one trusted header |
| `app/core/release_controls.py` | Demonstration mode, and why real data is refused |
| `app/core/alerts.py` | Decides when a problem deserves an alert, and delivers it: thresholds, repeats, retries, restarts |
| `app/core/ops_watch.py` | Watches memory, disk, worker threads and background work |

### `app/services`

| Folder or file | What it does | Read first |
|---|---|---|
| `app/services/auth` | Registration, sign-in, sessions, throttling, reset | `app/services/auth/refresh.py` |
| `app/services/cv` | Save, read and extract a CV | `app/services/cv/processing.py` |
| `app/services/job_description` | Extract a job's requirements | `app/services/job_description/processing.py` |
| `app/services/matching` | Score a CV against a job, with reasons | `app/services/matching/explainable.py` |
| `app/services/job_application` | Draft, check, edit and approve an application | `app/services/job_application/generation.py` |
| `app/services/processing` | Ownership of long work, crash recovery, retry | `app/services/processing/claims.py` |
| `app/services/rag` | Answers and evidence from stored documents | `app/services/rag/retrieval.py` |
| `app/services/career` | Dashboard, analytics, tracking, interview preparation | `app/services/career/insights.py` |
| `app/services/organizations` | Invitations, membership, profile review | `app/services/organizations/invitations.py` |
| `app/services/ai_safety.py` | Cleaning, isolating and checking documents sent to the AI | |
| `app/services/email_outbox.py` | Emails that survive a crash | |
| `app/services/account_deletion.py`, `app/services/legal_hold.py` | Staged deletion, and pausing it | |

### The other parts

| Path | What it does |
|---|---|
| `app/main.py` | Builds the application: middleware, routers, background workers, health checks |
| `app/serve.py` | What production runs: the API plus the built frontend |
| `app/integrations/openai_client.py` | **The only route to OpenAI**: concurrency, deadline, retry, logging |
| `app/integrations/ai_budget.py` | The spending limit |
| `app/integrations/fake_ai.py` | A free stand-in for OpenAI |
| `backend/migrations/versions` | 34 database changes |
| `backend/scripts` | Operator commands, such as `backend/scripts/release_migrate.py` and `backend/scripts/smoke_check.py` |

## 3. The data

34 tables, in six groups:

| Group | Main tables |
|---|---|
| Identity | `users`, `user_roles`, `refresh_token_families`, `refresh_tokens` |
| Organisations | `organizations`, `organization_memberships`, `organization_invitations` |
| Candidates and jobs | `candidates`, `cv_documents`, `job_descriptions`, `candidate_job_matches` |
| Applications | `job_applications`, `job_application_approvals`, `job_application_events` |
| Consent and audit | `candidate_organization_access`, `candidate_access_audit_events`, `audit_events` |
| Machinery | `document_chunks`, `email_outbox`, `ai_usage_events`, `rate_limit_events`, `ai_spend_events` |

Three ideas explain most of it:

1. **Extracted is not approved.** A CV has `extracted_data` (what the AI said) and `approved_data` (what the candidate confirmed). Only approved data is used later.
2. **Applications keep copies.** A snapshot of the CV and the job is taken when the application is created, so later edits cannot change what was approved.
3. **History only grows.** Database triggers refuse changes to approvals and events.

## 4. Five requests, step by step

### A. Any signed-in request

1. `app/main.py` runs the middleware: security headers, then CORS, then request id and logging.
2. FastAPI finds the route and resolves what it depends on.
3. `get_auth_context()` in `app/api/dependencies/auth.py` checks the token's signature and expiry, that the user is active, and that the **session** has not been ended.
4. `require_platform_role()` or `require_verified_organization_role()` checks the role.
5. The handler checks **ownership** in the query itself: `Candidate.user_id == current_user.id`. Someone else's record gives 404, not 403, so its existence is not revealed.
6. `get_db()` closes the session at the end.

### B. Sign in, then refresh

1. `login()` in `app/api/auth.py` checks the limits, then the password (Argon2). Before either, the request takes a turn (`services/auth/password.py`): each check needs 64 MB, so they run one at a time.
2. `start_session()` creates a **family** (one sign-in) and its first refresh token. Only the hash is stored.
3. The browser gets an access token in the response, kept in memory, and the refresh token in an HttpOnly cookie.
4. When a request gets 401, `src/lib/api.ts` calls `refreshSession()` in `src/lib/session.ts` once and repeats the request.
5. `_decide()` in `app/services/auth/refresh.py` locks the family and gives a **new** refresh token. An old token used again means it was copied: the whole family ends.
6. The new token stays *pending* until it is used. So if the response was lost, the browser can safely ask again within 120 seconds.

### C. Upload a CV

1. `upload_candidate_cv()` checks ownership and the synthetic-data confirmation **before** saving anything.
2. `save_cv_file()` checks type and size. `ai_usage.reserve` counts the user's daily allowance.
3. The row is inserted **already claimed**: it carries a random token saying who is working on it.
4. The text is read in a **child process** (`run_in_child()`), limited in time and memory, because a hostile PDF could hang or exhaust the parser.
5. `write_if_owner()` saves the text only if the token still matches.
6. `extract_candidate_information()` calls the AI. **No database transaction is open** while it waits.
7. Values that do not appear in the CV are marked for review. The candidate corrects and approves.

If the process dies anywhere after step 3, the recovery worker finds the old claim and continues.

### D. Draft and approve an application

1. `generate_for_candidate()` takes an AI slot **first**. If none is free the user gets 503 and nothing is counted.
2. `request_generation()` locks the row, checks the state, sets a new token and counts one generation.
3. One AI call. There is no automatic retry, because each may be billed.
4. The code checks each fit point's quote against the approved CV. The AI is not trusted to have quoted correctly.
5. The candidate edits. Any change clears an earlier approval.
6. `approve_application()` compares the **version and hash** of what the candidate saw with what is stored, then writes a permanent copy. Nothing is sent to an employer.

### E. Ask a question about my documents

1. `ask()` in `app/services/rag/answering.py` makes sure the approved CV is indexed: one chunk for each item.
2. The question becomes a vector.
3. `search()` compares it with stored vectors **inside a scope**: this CV and this candidate, as a database condition.
4. If nothing is similar enough, the answer is "not found" and **no text is generated**.
5. Otherwise the AI answers from the numbered sources. An answer that cites none of them is thrown away.

## 5. Every AI call

All go through `call_with_deadline()` in `app/integrations/openai_client.py`:

```
free slot? → budget reserved? → send, with a hard time limit → log numbers only → settle the real cost
   503           503                    retry only temporary failures
```

## 6. Frontend map

| Path | What it does |
|---|---|
| `src/App.tsx` | All routes. Pages load only when visited |
| `src/pages` | One component for each screen |
| `src/components` | Shared parts. `src/components/ui/primitives.tsx` holds the basic ones |
| `src/lib` | API calls and rules without any display code, so they are easy to test |
| `src/lib/session.ts` | Sessions across tabs. The hardest file in the frontend |
| `src/context/AuthContext.tsx` | Who is signed in |
| `src/components/layout/RoleGate.tsx` | Hides pages by role. **Convenience, not security**: the API decides |
| `src/lib/useAsync.ts` | Loading, error and data for a page. There is no state library |

## 7. Tests

| Where | What it proves |
|---|---|
| `backend/tests/test_*.py` | Rules and API, on SQLite: fast |
| `backend/tests/test_*_postgres.py` | What SQLite cannot show: locks, triggers, roles, real concurrency |
| `backend/tests/test_role_matrix.py` | Every route as every role |
| `src/**/*.test.ts` | Frontend rules and components |
| `frontend/e2e` | Whole journeys in a real browser |
| `backend/evals` | Quality of matching, retrieval and safety signals |
