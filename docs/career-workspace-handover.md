# Career workspace: engineering handover

Branch `rebuild-v2`, working tree (nothing staged or committed). Date: 2026-12-19.

This release turns CareerOS from separate screens into a single career workspace. It adds:

- an application shell and a design system;
- a dashboard and analytics with real metrics;
- a structured profile;
- job search and saved jobs, with labelled job sources;
- skill-gap analysis;
- application progress tracking;
- interview preparation;
- notifications and settings;
- password change and reset, and honest messages about email delivery.

## 1. Status

### Completed and verified

The "Verified" column means one of these:

- **Tests**: backend or frontend automated tests.
- **Browser**: a browser walkthrough against a throwaway migrated PostgreSQL database with synthetic seed data.
- **API**: checked with curl.

**Frontend (shell, account and profile)**

| Area | What exists | Verified |
|---|---|---|
| Design system | Navy sidebar shell, light surfaces, token-based `styles/theme.css`, UI primitives, toasts, modals, accessible SVG charts (each with a screen-reader table), responsive at mobile width, reduced-motion support | Browser (desktop + 375 px) |
| Auth | Login with "resend verification" when sign-in is refused, registration that says whether the email was actually sent, forgot / reset password, change password (revokes every session, then signs out) | Tests + browser |
| Dashboard | Real counts only: profile %, CVs, jobs, matches, pipeline funnel, top missing skills, next actions, recent activity; employer-only view | Browser |
| Profile | Personal details plus structured experience, education, skills, languages, certifications, projects, links and career preferences; weighted completeness checklist | Tests + browser (save) |
| CV documents | An account without a profile now sees "create your profile first" instead of "Could not load your CV documents"; drag-and-drop upload; download; delete with confirmation (refused for the active CV, a CV being processed, or a CV used by an application) | Tests + API (download headers, 409 on active, 404 on others) |

**Frontend (jobs, applications and insights)**

| Area | What exists | Verified |
|---|---|---|
| Job discovery | Search, location / type / seniority / source / skill filters, saved-only, sort (newest, best match, title, oldest), source badges ("Synthetic demo" is never shown as a real vacancy) | Tests + browser |
| Job detail | Extracted requirements ("not stated" rather than guessed), original description, save, explainable match breakdown, prepare application, prepare for interview | Browser |
| Skill gap | Missing required / preferred skills ranked by how many matched jobs need them, strengths, deterministic recommendations, per-job coverage table | Tests (real matcher) + browser |
| Applications | Board and list views by stage; existing review, edit, approve and withdraw flow unchanged | Browser |
| Tracking | Timeline per application: you record "submitted" (only after approval, only once), then interview / offer / rejected, notes and follow-up reminders; nothing is ever sent to an employer | Tests + browser |
| Interview prep | Pick a job, then AI questions grounded in the approved CV; evidence text comes from the CV, not the AI; practice answers with status, notes, readiness, delete | Tests (mocked AI) |
| Analytics | 7 / 30 / 90 / 365-day activity chart, pipeline funnel, score bands, interview readiness | Browser |
| Notifications | Bell dropdown (refreshes when opened) and full page; CV, application and follow-up events; preferences per category; in-app only | Tests + browser |
| Settings | Account, change password, notification switches, honest integrations status, privacy notes | Browser |

**Backend**

| Area | What exists | Verified |
|---|---|---|
| New endpoints | `/api/v1/me/*` (dashboard, analytics, activity, notifications, preferences, skill-gap), `/candidates/me/details`, `/completeness`, CV download / delete, `/jobs/search`, `/jobs/{id}`, `/jobs/{id}/save`, application tracking, interview preparations, `/auth/change-password` | 35 tests in `test_career_workspace.py`, plus 2 in `test_auth_api.py` |
| Migration | `9d3e5b7a1c20_career_workspace` (additive only): `candidates.profile_details`, `job_descriptions.source` with a backfill, plus tables `saved_jobs`, `application_tracking_events`, `interview_preparations`, `user_preferences` | Upgrade → `alembic check` clean → downgrade → re-upgrade, on a throwaway container |

### Bugs found and fixed during verification

- **Empty skill gap and dashboard skill counts.** The skill gap and the dashboard's matched / missing counts read a flat match shape, but the matcher stores `skills.required_skills.*` and `skills.preferred_skills.*`. Fixed, and the test fixtures now use the real shape. A new test runs the real matching endpoint end-to-end.
- **Stale notifications dropdown.** The dropdown showed the last 60-second poll. It now reloads when opened.
- **Follow-up times.** Follow-up reminders said "10 h ago"; they now say "Due 19 Dec" (shown as a UTC date). "Mark all read" checked the wrong notification kind.
- **Menu button on desktop.** The mobile menu button showed on desktop because of a CSS specificity clash.
- **Lint errors.** Three `set-state-in-effect` errors were fixed structurally (no suppressions). Pages now load on demand, which cut the main bundle from 545 kB to 277 kB and removed the size warning.

### Partial or limited

- **Clearer "AI not configured" message.** On Generate, the existing application page shows "outcome unknown" when AI isn't configured. The server answers 503 before anything changes, but the page's Phase 3.7 guard treats every 5xx as ambiguous, on purpose. I left that safeguard untouched. Suggested fix, to review before doing it: give `ConfigurationError` its own code (`ai_not_configured`) and treat only that code as definite. The new interview-prep screen already shows the server's message.
- **Seniority** comes from the job title only (deterministic regex). Jobs whose title doesn't state a level are left unclassified.
- **Notifications are in-app only.** No notification emails are sent.
- **No external job boards.** The `imported` source value and badge exist, but there is no provider integration.

### Blocked: needs the owner

See section 5.

## 2. Test results (final run, after all fixes)

| Check | Command (from the folder shown) | Result |
|---|---|---|
| Backend suite | `backend`: `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` | **1549 passed, 135 skipped** (PostgreSQL-only tests skip without `TEST_DATABASE_URL`) |
| Type-check | `frontend`: `npx tsc -b` | exit 0 |
| Lint | `frontend`: `npm run lint` | 0 problems |
| Unit tests | `frontend`: `npx vitest run` | **120 passed** (7 files; new: `format.test.ts`, `careerApi.test.ts`) |
| Build | `frontend`: `npm run build` | OK, no warnings |

## 3. Running locally

```powershell
cd backend; .venv\Scripts\python.exe -m alembic upgrade head   # only after the owner approves (see section 5)
cd backend; .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
cd frontend; npm run dev
```

The frontend's `VITE_API_BASE_URL` must point at the backend port (8001).

**Synthetic demo data** (for an empty or demo database only):

Type the password at the hidden prompt (Windows PowerShell 5.1 compatible). It stays out of your history and is removed after the seed runs:

```powershell
$s = Read-Host -AsSecureString "Demo password (12+ characters)"; $env:DEMO_PASSWORD = (New-Object System.Management.Automation.PSCredential "x", $s).GetNetworkCredential().Password.Trim(); Remove-Variable s; if ($env:DEMO_PASSWORD.Length -ge 12) { Push-Location backend; .venv\Scripts\python.exe scripts\seed_demo.py --synthetic-data-only; Pop-Location } else { "Refused (shorter than 12 characters): seed not run" }; Remove-Item Env:DEMO_PASSWORD -ErrorAction SilentlyContinue
```

## 4. Safety properties kept

- AI receives the CV and job as data, never as instructions.
- Reading an uploaded CV sends its full text to the AI. Every later AI call masks email addresses and recognised phone numbers; names, places and other identifying text are not masked ([limits](rag/README.md#contact-details)).
- Requests use `store=False` and the existing deadline, slot and failure-classification code. No new AI provider was added.
- Every CV, application, tracking and interview endpoint is owner-scoped. Another user's records return 404 (covered by tests).
- "Submitted" is only recorded by the user; CareerOS never sends anything to an employer.
- No email delivery is claimed unless it actually happened.
- Nothing logs CV content, passwords or tokens.

## 5. Owner authorisation needed

1. **Apply migration `9d3e5b7a1c20` to `careeros_rebuild_dev`.** Take a backup first (`pg_dump -Fc`), as for the last migration. Until this is done, the new screens fail against the dev database, because the columns and tables don't exist yet.
2. **Email delivery.** A `RESEND_API_KEY` and a verified sending domain (`EMAIL_FROM`). Until then, use `scripts/dev_verification_link.py` for `@example.com` test accounts.
3. **AI.** `OPENAI_API_KEY`, needed for CV extraction, application generation and interview preparation.
4. **External job boards.** Provider choice and credentials, if wanted.
5. **Real candidate data.** Still blocked until P-0 is signed off.
6. **Committing and pushing** this work.

## 6. Housekeeping

- Removed five stylesheets nothing imports any more: `App.css`, `index.css`, and the old Jobs / Applications / Profile page CSS. They remain in git history.
- The throwaway verification container (`careeros-migrationcheck`, started with `--rm`) has been stopped, which removed it. Its credentials file was deleted.
- `careeros-rebuild-db` and `careeros-postgres` were not touched.
- `frontend/dist` (a build output) was deleted after the build checks.
