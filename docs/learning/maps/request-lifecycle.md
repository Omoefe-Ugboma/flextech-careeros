# One request from click to database and back

The example is **saving a job**: small enough to follow completely, and it passes through every layer. The SQL was recorded while running `test_save_and_unsave_a_job` in `backend/tests/test_career_workspace.py`.

```mermaid
sequenceDiagram
  participant U as User
  participant R as React page
  participant X as Axios client
  participant M as Middleware
  participant D as Dependencies
  participant H as save_job()
  participant P as PostgreSQL
  U->>R: clicks the bookmark
  R->>X: PUT /api/v1/jobs/7/save
  X->>M: + access token
  M->>D: request id, size check
  D->>P: user? session? role?
  D->>H: current_user, db
  H->>P: candidate, job, already saved?
  H->>P: INSERT, COMMIT
  H-->>X: 204, no body
  X-->>R: promise resolves
  R-->>U: icon filled, "Job saved."
```

## Step by step

| # | Where | What happens | Why it is there |
|---|---|---|---|
| 1 | `toggleSave()` in `frontend/src/pages/JobsPage.tsx` | The click calls the hook with the job and the wanted state | The page decides *what*; the hook knows *how* |
| 2 | `toggleSave()` in `frontend/src/lib/useJobActions.ts` | Refuses without a profile; marks the action busy | The button is disabled, so a double click sends one request |
| 3 | `setJobSaved()` in `frontend/src/lib/careerApi.ts` | `PUT` to save, `DELETE` to remove | One place knows the address |
| 4 | `frontend/src/lib/api.ts` | Axios adds `Authorization: Bearer …`, held only in memory | A script cannot find the token in storage |
| 5 | Fly proxy, then Uvicorn | TLS ends; the request enters the application | |
| 6 | `SecurityHeadersMiddleware` | Will add its headers to the answer | Outermost, so even errors carry them |
| 7 | `CORSMiddleware` | Only matters when the page comes from another address | In production there is one address |
| 8 | `RequestContextMiddleware` in `backend/app/core/request_context.py` | Request id, start of the clock, last-resort 500 | One id connects the user's error with the log |
| 9 | `BodyLimitMiddleware` in `backend/app/core/body_limit.py` | Refuses a body that is too large | The framework would read all of it before asking who you are |
| 10 | Routing | Finds `save_job()`; `job_id` must be a whole number, or 422 | Validation comes from the type hint |
| 11 | `refuse_unusable_text()` | Applies to every route; nothing to check here, there is no JSON | PostgreSQL cannot store a NUL character |
| 12 | `get_db()` in `backend/app/core/database.py` | One database session, shared by everything in this request | FastAPI runs each dependency once per request |
| 13 | `get_auth_context()` in `backend/app/api/dependencies/auth.py` | Signature, expiry, active user, session not ended | 401 if any fails |
| 14 | `require_platform_role(["job_seeker"])` | Looks for the role | 403 if missing |
| 15 | `save_job()` in `backend/app/api/jobs.py` | The business step, below | |
| 16 | The middleware again, in reverse | Status and duration are logged; headers added | |
| 17 | Back in the hook, then the page | Message, busy off, the list is updated in memory | No second request to reload the list |

## The SQL

| # | Statement | Question it answers |
|---|---|---|
| 1 | `SELECT … FROM users WHERE id = ?` | Who is this? |
| 2 | `SELECT … FROM refresh_token_families WHERE id = ?` | Is this sign-in still valid? |
| 3 | `SELECT … FROM user_roles WHERE user_id = ? AND role IN (?)` | May they do this? |
| 4 | `SELECT … FROM candidates WHERE user_id = ?` | Which profile is **theirs**? |
| 5 | `SELECT … FROM job_descriptions WHERE id = ? AND …` | Does the job exist, and is it published and processed? |
| 6 | `SELECT id FROM saved_jobs WHERE candidate_id = ? AND job_description_id = ?` | Already saved? |
| 7 | `INSERT INTO saved_jobs …`, then `COMMIT` | |

Statement 2 is not in the recording: the test's token has no session id. It is read from the code, and real tokens have one. On PostgreSQL each transaction also starts by setting the 15-second query limit.

Notice statement 4. The browser never sends a candidate id, so there is nothing to forge.

## Two tabs save at the same moment

```
Tab A: SELECT → not saved          INSERT → committed → 204
Tab B:   SELECT → not saved                 INSERT → refused by uq_saved_jobs_candidate_job → rollback → 204
```

The check in Python is a convenience. **The unique constraint is the rule.** Both tabs get 204 because the wanted state is reached: the operation is *idempotent*, which is why it is `PUT` and not `POST`.

## When something fails

| Problem | Answer | What the browser does |
|---|---|---|
| Access token expired | 401 | `api.ts` refreshes once and repeats the request; the user sees nothing |
| Session ended elsewhere | 401, and the refresh fails | Back to sign-in |
| Signed in without the job seeker role | 403 | Shows the message |
| Job not published, or does not exist | 404, the same answer for both | Shows the message |
| No profile yet | The page stops it; the API would answer 404 | Shows the message |
| Query longer than 15 seconds, or no connection free | 503 | Shows the message |

## Now trace these yourself

The same method, harder each time. Steps are in the [codebase guide](../codebase-guide.md#4-five-requests-step-by-step); look only after trying.

1. Sign in: where is the password slot taken, and why before the check?
2. Upload a CV: which steps commit, and why more than once?
3. Generate an application: where is no transaction open, and why?
4. Ask a question: where is the candidate's scope applied?

**Questions for a reviewer's eye**

- `save_job()` catches every `IntegrityError` and answers 204. Which other cause could reach that line, and would 204 still be true?
- Two of the seven statements could become one. Which, and is it worth it?
- What would change if this were `async def`?
