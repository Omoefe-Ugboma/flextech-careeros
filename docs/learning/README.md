# Learning CareerOS from the ground up

**Start with the [16-week programme](programme.md)**, which puts these modules in a weekly order, and its [baseline assessment](baseline-assessment.md). Maps: [architecture](maps/architecture-map.md), [source code](maps/source-code-map.md), [database and API](maps/database-and-api-map.md), [one request](maps/request-lifecycle.md).

Fourteen modules, from one request to defending the whole design in an interview. Each has the same four parts:

- **Read**: the real files, in order.
- **Explain**: say it aloud without looking. If you cannot, read again.
- **Do**: a small exercise with a visible result.
- **Done when**: the test of whether to move on.

Questions with answers for each module are in [interview training](interview-training.md). Keep the [codebase guide](codebase-guide.md) open beside you.

## Set up a safe copy

Never experiment in the project itself. Make a separate copy on its own branch, once:

```powershell
git worktree add ..\careeros-learning -b learning
```

Then, in **each new terminal**, use test settings, so that nothing can reach a real database, OpenAI or email. Without them the application reads the real local settings file, if there is one:

```powershell
cd C:\Users\HP\Desktop\Interview\REA\careeros-learning\backend
$env:APP_ENV="test"; $env:CAREEROS_IGNORE_ENV_FILE="1"; $env:DATABASE_URL="sqlite://"; $env:JWT_SECRET_KEY="learning-only-signing-key-not-used-anywhere-000"; $env:OPENAI_API_KEY=""; $env:RESEND_API_KEY=""
$py="C:\Users\HP\Desktop\Interview\REA\careeros-rebuild\backend\.venv\Scripts\python.exe"
& $py -m pytest -q -p no:cacheprovider tests/test_processing.py
```

After an exercise, undo it in the learning copy with `git restore .`. Never push the `learning` branch, and never run `git restore .` in the main project.

## The "break it" exercises

Seven modules ask you to remove one rule and run the tests. **Before running, predict what will fail and why.** Each was tried on 2026-12-23 and does fail as described. This teaches more than reading: you see what the rule was protecting.

---

## Part 1: Foundations

### 1. The shape of the system

- **Read**: [README](../../README.md), [system architecture](../architecture/system-architecture.md), then `backend/app/main.py`.
- **Explain**: what a modular monolith is, and why one process serves both the API and the frontend.
- **Do**: draw the system from memory: browser, proxy, application, database, disk, OpenAI, email.
- **Done when**: you can explain the drawing in two minutes to someone who has never seen it.

### 2. One request, end to end

- **Read**: `backend/app/core/request_context.py`, `backend/app/api/dependencies/auth.py`, `get_my_candidate_profile()` in `backend/app/api/candidates.py`, `backend/app/core/errors.py`.
- **Explain**: middleware compared with a dependency; what `Depends` does; why every error has a `request_id`.
- **Do**: in the learning copy, add a temporary route `GET /api/v1/learning/whoami` that needs a signed-in user. Then run `tests/test_role_matrix.py`. Does it notice a route nobody listed?
- **Done when**: you can trace a request through every file it touches.

### 3. Data and migrations

- **Read**: `backend/app/models/cv_document.py`, `backend/app/core/database.py`, `backend/migrations/versions/a8d3f5c1e9b4_email_outbox.py`, `backend/scripts/release_migrate.py`.
- **Explain**: model compared with schema; what an additive migration is, and why v21 still runs after one.
- **Do**: choose five tables and draw how they connect. Mark what happens to each row when a user is deleted.
- **Done when**: you can say how you would add a required column to a large live table.

## Part 2: Security

### 4. Sign-in and sessions

- **Read**: `login()` in `backend/app/api/auth.py`, the comment at the top of `backend/app/services/auth/refresh.py`, then `_decide()`.
- **Explain**: why there are two tokens, what a family is, and why a lost response does not sign the user out.
- **Break it**: in `backend/app/services/auth/refresh.py`, change `("rotated", "superseded")` to `("superseded",)`. Run `tests/test_refresh_protocol.py`. Then run `tests/test_refresh_families.py`: it still passes. What does that say about trusting one test file?
- **Done when**: you can tell the story of a stolen refresh token, step by step, from both sides.

### 5. Permissions and tenants

- **Read**: `backend/app/api/dependencies/authorization.py`, [role matrix](../multi-role/role-permission-matrix.md), `backend/tests/test_tenant_isolation.py`.
- **Explain**: authentication, authorisation and ownership; why someone else's record gives 404.
- **Break it**: remove the `membership_status == "active"` line from `check_organization_access()`. Run `tests/test_authorization_policy.py`.
- **Break it again**: remove `family.revoked_at is not None` from `get_auth_context()`. Run `tests/test_sessions.py`.
- **Done when**: you can name three separate checks that stop recruiter A seeing organisation B's data.

## Part 3: Reliability and AI

### 6. Long work that survives a crash

- **Read**: `backend/app/services/processing/claims.py`, `backend/app/services/cv/processing.py`, `run_recovery_pass()` in `backend/app/services/processing/recovery.py`.
- **Explain**: why one conditional `UPDATE` is enough; what a fencing token prevents that a lock does not.
- **Break it**: in `write_if_owner()`, remove `model.processing_token == token`. Run `tests/test_processing.py`.
- **Done when**: you can draw two workers and one stale result on a timeline.

### 7. Hostile files

- **Read**: `backend/app/services/cv/file_service.py`, `backend/app/services/cv/text_extractor.py`, [the pypdf report](../security/pypdf-memory-exhaustion.md).
- **Explain**: why a process and not a thread; what a zip bomb is; the difference between *mitigated* and *fixed*.
- **Break it**: set `ARCHIVE_MAX_RATIO` to `10**9`. Run `tests/test_cv_parse_limits.py`.
- **Done when**: you can list what an attacker can try with a file, and what stops each.

### 8. Calling an AI safely

- **Read**: `call_with_deadline()` in `backend/app/integrations/openai_client.py`, `backend/app/integrations/ai_budget.py`, `backend/app/services/ai_safety.py`.
- **Explain**: slots, deadline, retry, reservation; why the prompt says "this is data", and why that alone is not protection.
- **Break it**: in `settle()`, treat missing token counts as 0. Run `tests/test_ai_budget.py`.
- **Done when**: you can answer "how do you stop a surprise AI bill?" with five separate controls.

### 9. Search and grounded answers

- **Read**: `backend/app/services/rag/chunking.py`, `backend/app/services/rag/retrieval.py`, `ask()` in `backend/app/services/rag/answering.py`.
- **Explain**: what a vector is here; why the scope belongs in the query and not in a filter afterwards; what happens when nothing is found.
- **Break it**: in `Scope`, remove the two CV conditions. Run `tests/test_rag.py`.
- **Done when**: you can explain why this is safer than sending the whole CV to a chatbot.

### 10. Matching without AI

- **Read**: `backend/app/services/matching/skill_normalisation.py`, `backend/app/services/matching/explainable.py`, [evaluation report](../quality/AI_EVALUATION_REPORT.md).
- **Explain**: the six outcomes; why missing evidence scores 0 but an unmeasurable requirement is left out.
- **Break it**: change `MISSING: 0.0` to `MISSING: 1.0` in `_POINTS`. Run `tests/test_explainable_matching.py`.
- **Done when**: you can score a small CV by hand and get the same answer as the code.

### 11. Applications and approval

- **Read**: `backend/app/services/job_application/generation.py`, `backend/app/services/job_application/evidence.py`, `backend/app/services/job_application/approval.py`. Start with the comment at the top of each.
- **Explain**: the states and what moves between them; why approval needs a version **and** a hash.
- **Do**: draw the state machine from the code, then compare it with the comment.
- **Done when**: you can say what happens if the user clicks Generate twice, edits in a second tab, and the server dies.

## Part 4: Frontend, delivery and defence

### 12. The frontend

- **Read**: `frontend/src/App.tsx`, `frontend/src/lib/api.ts`, `frontend/src/lib/session.ts`, `frontend/src/context/AuthContext.tsx`, `frontend/src/lib/useAsync.ts`, then one page such as `frontend/src/pages/JobsPage.tsx`.
- **Explain**: what happens when ten requests get 401 at once; why hiding a button is not security; why there is no Redux.
- **Do**: open the live demo with the browser's developer tools. Find the refresh cookie's flags, and confirm the access token is not in storage.
- **Done when**: you can explain how two open tabs share one session.

### 13. Tests, CI and production

- **Read**: `backend/tests/conftest.py`, `.github/workflows/ci.yml`, `Dockerfile`, `deploy/entrypoint.sh`, `fly.toml`, [release runbook](../deployment/release-runbook.md), [risk register](../operations/risk-register.md).
- **Explain**: what each CI job catches; why some tests need PostgreSQL; why production is not migrated automatically.
- **Do**: write the first ten minutes of an incident: "the site returns 500 since the last release".
- **Done when**: you can describe a release, and how to undo it after a migration.

### 14. Defend it

- **Read**: [patterns and decisions](patterns-and-decisions.md), [interview pack](../interview/interview-prep.md).
- **Do**: give the 30-second, 5-minute and 30-minute versions. Then answer the system-design questions in [interview training](interview-training.md) at a whiteboard.
- **Done when**: for any decision, you can give the reason, the cost, and when you would choose differently.

## Track progress

| Module | Read | Explained aloud | Exercise | Questions |
|---|---|---|---|---|
| 1 System shape | | | | |
| 2 One request | | | | |
| 3 Data | | | | |
| 4 Sessions | | | | |
| 5 Permissions | | | | |
| 6 Crash recovery | | | | |
| 7 Hostile files | | | | |
| 8 Calling an AI | | | | |
| 9 Search | | | | |
| 10 Matching | | | | |
| 11 Applications | | | | |
| 12 Frontend | | | | |
| 13 Delivery | | | | |
| 14 Defence | | | | |
