# CareerOS product gap roadmap

Status: **implemented locally, not deployed (update 2026-12-21).** All seven gaps were built on `rebuild-v2` in commits `2c5c850` to `8cdf718`, with tests; see the status table below and the [completion report](CAREEROS_ENGINEERING_COMPLETION_REPORT.md). The account purge (Gap 3, stage B) is built but **locked** until the owner approves the [retention and deletion policy](../privacy/retention-and-deletion-policy.md). The original proposal text follows unchanged, for reference.

Originally: **proposal for review**. No gap below had been implemented. Written 2026-12-21 from the audit in [CAREEROS_GAP_ANALYSIS.md](CAREEROS_GAP_ANALYSIS.md) and a second reading of the code named in each section (branch `rebuild-v2`, `6cbfa2d`).

Ground rules for every gap: keep the modular monolith (FastAPI routers → services → SQLAlchemy models; React pages → `lib/*Api.ts`); enforce access on the server, never only in the UI; additive, reversible Alembic migrations behind the existing release approval gate; synthetic data only; no change to production until each gap is reviewed and approved for release.

Effort is in developer-days for one engineer who knows the codebase, including tests and documentation. S ≤ 2 days, M 3–5 days, L 6–10 days.

## Status 2026-12-21

| Gap | Status | Where it differs from the proposal |
|---|---|---|
| 7 CI | Done: `.github/workflows/ci.yml`. First GitHub run follows the push of these commits | It also runs Playwright with a synthetic seed and the fake AI provider |
| 6A component foundation | Done: RTL and jsdom helpers, 8 page and component test files, Playwright scaffold | — |
| 2 consent history | Done | Views are now recorded (`viewed_profile`, `viewed_cvs`, `viewed_evidence`, de-duplicated over 10 min). Organisation history is shown to company admins only |
| 3A export | Done | 3 an hour |
| 1 job editing | Done | Editing a published job returns it to draft (existing backend rule), and the UI says so |
| 5 retry | Done | Cooldown is configurable (`EXTRACTION_RETRY_COOLDOWN_SECONDS`, default 60 s) |
| 4 organisation profile | Done | An approved name is also copied to the organisation's job postings |
| 3B deletion | Request, cancel and pause done; purge built, tested and **locked** | Organisations see "paused" rather than revoked, so a cancel restores sharing exactly |
| 6B role journeys | Done: 33 Playwright tests, including 16 responsive (4 roles × 4 widths) and 4 role-access | They found and fixed two layout bugs (CV page and card headers on phones) |

Still open:
- N02 sessions list;
- N04 organisation emails;
- auditing of job edit, publish and archive;
- a CV retry browser test;
- legal hold;
- scheduling the purge after approval.

## Recommended sequence

| Order | Item | Why this position | Effort |
|---|---|---|---|
| 1 | **Gap 7: CI pipeline** | Every later change is checked automatically; no product risk; no secrets needed | S (2 d) |
| 2 | **Gap 6, stage A: component testing foundation** (React Testing Library, jsdom, first page tests, Playwright scaffold with one smoke journey) | The following gaps can ship with UI tests from the start | M (4 d) |
| 3 | **Gap 2: consent history** | Privacy transparency; read-only over data that already exists; low risk | M (3 d) |
| 4 | **Gap 3, stage A: personal data export** | Data-protection right; read-only; no retention decision needed | M (4 d) |
| 5 | **Gap 1: job editing screen** | Backend complete; completes an existing workflow | S (2 d) |
| 6 | **Gap 5: retry failed extraction** | Completes the CV and job workflows; reuses the claim and recovery machinery | M (5 d) |
| 7 | **Gap 4: organisation profile editing** | Needs a re-approval rule and a small migration | M (5 d) |
| 8 | **Gap 3, stage B: account deletion** | Highest-risk change; **blocked until the retention and deletion policy (P-0) is approved** | L (8 d) |
| 9 | **Gap 6, stage B: full role journeys in Playwright** | Grows with each gap above; completed last across all four roles | L (6 d) |

Total about 39 developer-days. Items 3, 4 and 5 are independent and can run in parallel once items 1 and 2 are in place.

---

## Gap 1: Job editing screen

**Business objective.** An organisation can correct a job (title, location, description) without archiving it and creating a new one.

**Current implementation.**
- `PATCH /api/v1/job-descriptions/{id}?organization_id=` (`backend/app/api/job_descriptions.py` `update_job_description`) is complete and tested (`test_job_descriptions.py`).
  - Access is company admin or recruiter of a verified organisation.
  - Other organisations' jobs return 404, and archived jobs return 409.
  - Every edit returns the job to `draft`, so it must be published again.
  - A changed description resets extraction under a new processing claim.
- The editable fields are defined in `JobDescriptionUpdate`: `job_title` (2–255 characters), `location` (up to 255) and `original_description` (at least 50 characters).
- No frontend caller exists. `frontend/src/lib/employerJobs.ts` lists, creates, publishes and archives jobs only.

**Backend changes.** None required. Job create, edit, publish and archive are not written to `audit_events` today; adding audit events for all four is an optional, separate decision.

**Frontend changes.**
- Add `updateJob(orgId, jobId, patch)` and `getJob(orgId, jobId)` to `lib/employerJobs.ts`.
- On `EmployerJobsPage`, add an **Edit** action for draft and published jobs (hidden for archived ones). It opens a form pre-filled from `GET /job-descriptions/{id}`, built with react-hook-form like the create form.
- Validate the fields to match the schema, and send only the fields that changed.
- Before saving a published job, show a warning: "Saving returns the job to draft. Publish it again to show it to candidates."
- If the description changed, show the processing state and poll as the create flow does.
- Errors:
  - 409 (archived) → message;
  - 404 → "This job no longer exists";
  - 422 → field errors.

**Database changes.** None.

**Security and privacy.**
- Isolation stays server-side through `organization_id` membership and the job's own `organization_id`.
- The UI hides Edit for archived jobs, but the 409 remains the real control.

**Dependencies.** Gap 6 stage A, for the component tests.

**Acceptance criteria.**
1. A company admin and a recruiter of the owning organisation can edit a draft or published job; the form shows the current values.
2. After saving, the job is a draft and the list shows it. A changed description is re-extracted, and the new requirements appear once processing ends.
3. Archived jobs cannot be edited: no Edit action, and the API returns 409.
4. A member of organisation B cannot load or edit organisation A's job (404).
5. Invalid input shows field errors and sends nothing.

**Automated tests.**
- Backend: existing tests, plus one for recruiter (not only company admin) edit access if not already covered.
- Component tests:
  - pre-fill;
  - validation;
  - draft warning;
  - 409 and 404 messages;
  - only changed fields sent.
- `lib/employerJobs.test.ts`: request shape.
- Playwright: recruiter edits a published job, sees it as a draft and publishes it again.

**Effort.** S (2 days). **Priority.** 5.

---

## Gap 2: Consent history

**Business objective.** Candidates can see who asked for their data, what they decided and when each organisation viewed it. Organisations can show that their access was consented. This supports transparency and accountability for personal data.

**Current implementation.**
- `candidate_access_audit_events` (`backend/app/models/candidate_access_audit_event.py`) is written by `services/candidate_access_service.py` on every request, decision, revocation and profile, CV or evidence view.
- Columns: `candidate_id`, `organization_id` and `actor_user_id`, each with an immutable `*_snapshot`, plus `event_type`, `previous_status`, `new_status`, `details` and `occurred_at`. The nullable foreign keys use `SET NULL`, so history survives deletions.
- No route reads the table. The platform audit log (`audit_events`) does not include consent events.

**Backend changes.**
- Add a read service `services/consent_history.py` with three scoped queries, each paginated (`limit`/`offset`, newest first) and filterable by `event_type` and date range:
  - **Candidate:** `GET /api/v1/candidate-access/history/mine`, job seeker only. Returns events whose `candidate_id_snapshot` is the caller's candidate.
    - Fields: organisation name (current, or "Deleted organisation"), event type, previous and new status, and time.
    - Actor: shown as "<Organisation> team member" for organisation staff; the candidate is shown as "You".
    - Recruiters' personal names and emails are **not** returned to candidates. This needs a product decision: some regimes expect the organisation, not the individual, to be named.
  - **Organisation:** `GET /api/v1/candidate-access/history?organization_id=`, company admin only. Returns events whose `organization_id_snapshot` is the organisation's.
    - Candidate name is shown **only while access is currently granted**. Otherwise it shows "Candidate #<request id>", which is the same rule the request list already applies.
    - The actor's name is shown for its own staff.
  - **Platform admin:** `GET /api/v1/admin/consent-events`. All events, filterable by organisation; returns identifiers, not candidate names.
- Add response schemas in `schemas/consent_history.py`.
- Change nothing in the write path or the table.

**Frontend changes.**
- `SharingPage`: a "History" section with a timeline per organisation.
- `EmployerCandidatesPage` (company admin): a "Consent history" tab.
- `AdminAuditPage`: a "Consent events" filter or tab.
- All three get empty, loading and error states.

**Database changes.** None expected. If paging is slow, add an index on `(candidate_id_snapshot, occurred_at)` and `(organization_id_snapshot, occurred_at)` in an additive migration; check whether such indexes already exist first.

**Security and privacy.**
- The core rule is that an organisation must never learn a candidate's identity through the history after consent was refused or revoked. Tests must prove this.
- Recruiters do not see the organisation-wide history (company admin only), matching the team-management boundary. This needs a decision; recruiters could see only events they caused.
- The `details` JSON is filtered through an allow-list before it is returned.

**Dependencies.** Gap 6 stage A.

**Acceptance criteria.**
1. A candidate sees every request, grant, rejection, revocation and view involving them, with time and organisation, and nothing about other candidates.
2. A company admin sees their organisation's events. The candidate's name appears only while access is granted, and pending, rejected or revoked entries show no name, email or CV data.
3. A recruiter, a candidate or a member of another organisation gets 403 or 404 on the organisation history.
4. A platform admin can filter all events by organisation.
5. Existing audit rows are unchanged, and no route updates or deletes them.

**Automated tests.**
- Backend access matrix:
  - every role against each route;
  - cross-organisation 404;
  - candidate A cannot see candidate B's history.
- Backend privacy tests: no name or email after revocation or rejection, and `details` allow-listed.
- PostgreSQL paging test.
- Add the new routes to `test_role_matrix.py`.
- Frontend component tests for the timeline and its states.
- Playwright: a candidate revokes consent and sees it in History; the company admin sees the revocation without the candidate's name.

**Effort.** M (3 days). **Priority.** 3.

---

## Gap 3: Personal data export and account deletion

**Business objective.** Users can obtain a copy of their personal data and close their account. This is a precondition (P-0) for accepting real candidate data.

**Current implementation.**
- No export or deletion route exists.
- How rows are linked on deletion:
  - **Cascade:** most child rows of `users` (8 foreign keys) and of `candidates` (7 foreign keys).
  - **SET NULL:** audit and history tables keep a snapshot, and `candidates.user_id` is also SET NULL, so deleting a user would leave an orphaned candidate with CVs. Deletion must therefore remove the candidate explicitly.
  - **RESTRICT:** `candidate_organization_access.requested_by_user_id` means a recruiter who requested access cannot be deleted without handling those rows. `job_applications.job_description_id` and `job_descriptions.organization_id` are also RESTRICT.
  - **Append-only triggers:** `job_application_approvals` and `job_application_events` allow only the cascade and SET-NULL patterns (`models/audit_guards.py` and migration `3f8a1c2d9b47`).
- CV files live on the Fly volume (`cv_documents.file_path`), so deleting the database row does not remove the file.

### Stage A: export

**Backend.**
- Add `GET /api/v1/me/export`: signed in, rate-limited (for example 3 per 24 hours, with the counter kept like `ai_usage_events` or in a new small table). It returns a ZIP containing:
  - `account.json`: user, roles, memberships and preferences. Password hash and token hashes are excluded.
  - `candidate.json`: profile.
  - `cvs/`: original files plus extracted and approved data.
  - `applications.json`: drafts, content, approvals, events and tracking.
  - `interviews.json`, `saved_jobs.json` and `matches.json`.
  - `consent.json`: requests, decisions and the history from Gap 2.
  - `ai_usage.json`: counts only.
- Organisation staff also get their membership records and the invitations they sent, **with no candidate data from their organisation's work**. That data belongs to the organisation and the candidate.
- The service is `services/account/export.py`. It builds every query from `current_user.id` only, with no IDs taken from the request.
- The ZIP is streamed with `Content-Disposition: attachment` and `Cache-Control: no-store`, and is never written to shared storage.
- An `audit_events` row `account.export` is written.

**Frontend.** In Settings, add a "Download my data" button with an explanation and a progress state.

### Stage B: deletion (blocked on policy)

**Policy needed first:** `docs/privacy/retention-and-deletion-policy.md`, approved by the project owner. It must decide:
- the grace period (recommended 14 days, cancellable by signing in);
- what is erased versus anonymised versus kept, and for how long:
  - audit snapshots keep IDs only;
  - `ai_usage_events` kept until their 24-hour window ends, or anonymised;
  - application approval records follow their applications;
- treatment of organisation staff and a sole company admin (refuse until the role is transferred);
- treatment of platform admins (refuse; deprovision with `revoke_platform_admin` first);
- removal of backups (backups age out under Neon's retention; document this).

**Backend.**
- Add `POST /api/v1/me/deletion-request`. It requires the current password plus the typed phrase "DELETE MY ACCOUNT", and verified email.
  - The account moves to `deletion_pending`; all refresh families are revoked; `audit_events` gets `account.deletion_requested`; an email is sent with a cancel link.
- Add `POST /api/v1/me/deletion-request/cancel`.
- Add a scheduled purge: a script plus a Fly scheduled machine or a release-time job, **only after approval**. For each due account, in one transaction:
  1. delete CV files from the volume;
  2. delete document chunks, interview preparations, saved jobs, matches, tracking, applications (cascade through approvals and events under the trigger rules), access grants (revoked first, so the organisation loses access) and the candidate row;
  3. handle RESTRICT rows: reassign `requested_by_user_id` to the organisation's company admin, or make the column nullable (a migration decision for the policy);
  4. anonymise or delete the user row according to the policy;
  5. write `audit_events` `account.deleted` with IDs only.
- Refuse deletion for platform admins and sole company admins with a clear message.

**Database changes (stage B).**
- `users.deletion_requested_at` and `users.deletion_scheduled_for`, or a `account_deletion_requests` table.
- Possibly `candidate_organization_access.requested_by_user_id` becomes nullable with SET NULL and a snapshot.
- All changes additive, with a reviewed migration plan.

**Frontend.**
- Settings → "Delete account", a danger zone:
  - an explanation of what is deleted and kept;
  - a password field and the typed confirmation phrase;
  - a final confirm modal (reuse `ConfirmActionModal`);
  - a banner during the grace period with a Cancel action.

**Security and privacy.**
- Export and delete act only on the caller's own data; IDs are never taken from input.
- Re-authentication with the password is required for deletion; the export rate limit stops repeated scraping of a stolen session.
- No other candidate's data appears in any export. Tests seed two candidates and two organisations and compare.
- **Nothing destructive runs in production until the policy and migration plan are approved separately.** The purge job ships disabled behind a setting until then.

**Dependencies.**
- Stage A depends on Gap 2 (history in the export) and Gap 6 stage A.
- Stage B depends on the policy approval, the email template, and Gap 7 (the PostgreSQL suite in CI must cover the trigger interactions).

**Acceptance criteria.**
- Export:
  1. A candidate downloads a ZIP with every listed section, and it contains no other user's data.
  2. A second user's export contains none of the first user's records.
  3. Password and token hashes are absent.
  4. Rate limit returns 429.
  5. The export is audited.
- Deletion:
  1. Wrong password or phrase → refused, and nothing changes.
  2. A request revokes sessions immediately, and cancellation restores sign-in.
  3. After the grace period, the purge removes or anonymises exactly what the policy lists, including files.
  4. Organisations immediately lose consented access.
  5. Audit tables keep snapshots, the append-only triggers stay intact, and the PostgreSQL run has no foreign-key violations.
  6. Platform admin and sole company admin are refused.

**Automated tests.**
- Export: content snapshot per role; cross-user isolation; excluded fields; rate limit; audit row.
- Deletion: confirmation rules; cancellation; purge on SQLite **and PostgreSQL** (triggers, RESTRICT and SET NULL paths); file removal against a temporary directory; refusal cases.
- Add the new routes to `test_role_matrix.py`.
- Component tests for the danger zone.
- Playwright: a candidate exports their data; a candidate requests deletion and cancels.

**Effort.** Stage A M (4 days); stage B L (8 days, after the policy). **Priority.** Stage A 4; stage B 8 (blocked).

---

## Gap 4: Organisation profile editing

**Business objective.** Organisations keep their public details accurate without contacting the platform.

**Current implementation.**
- `organizations` has `name`, `company_email`, `website`, `contact_phone`, `description`, `is_active`, `is_verified`, and timestamps.
- These are set at registration (`services/auth/company_registration.py`). No update route or screen exists, and platform admins can approve, reject, suspend and reactivate an organisation but not edit it.

**Backend changes.**
- Add `GET /api/v1/organizations/{id}/profile` (members) and `PATCH /api/v1/organizations/{id}/profile` (company admin only), with an `OrganizationProfileUpdate` schema:
  - name 2–255 characters;
  - website `https://` URL up to 255;
  - phone in the same format as registration;
  - description up to 2,000 characters;
  - `company_email` changeable only through a verification step, or left out of this gap (recommended: out, use the existing script).
- **Material changes** (`name`, `website`): the organisation keeps operating, but the change goes into a pending state for platform-admin review (recommended); immaterial ones (`description`, `contact_phone`) apply at once. Recommended design:
  - store proposed material values in a new `organization_profile_changes` row (`pending`, `approved`, `rejected`);
  - the platform admin approves or rejects from the Organisations screen;
  - this avoids suspending a live organisation over a typo.
- Write `audit_events` `organization.profile_updated` and `organization.profile_change_reviewed`, holding the changed field names and the old and new values for material fields.

**Frontend changes.**
- A new page `/organisation/profile`: company admins can edit; recruiters see the profile read-only. Show the pending material change with its status.
- `AdminOrganisationsPage`: a pending-changes badge and an approve or reject action with a confirmation modal.

**Database changes.**
- New table `organization_profile_changes` (id, organization_id foreign key CASCADE, proposed values JSON, status, requested_by_user_id SET NULL plus snapshot, reviewed_by_user_id, timestamps). An additive migration.

**Security and privacy.**
- Recruiters get 403 on PATCH, and members of other organisations get 404.
- The name shown to candidates in consent requests changes only after approval, so a change cannot be used to mislead candidates.
- Validate URLs to stop `javascript:` links.

**Dependencies.** Gap 6 stage A. It is independent of other gaps.

**Acceptance criteria.**
1. A company admin updates the description and phone, and they apply immediately and are audited.
2. A company admin changes the name: the old name stays visible until a platform admin approves, then the new name shows everywhere.
3. A recruiter can view but not change the profile (403).
4. Another organisation's admin gets 404.
5. Invalid values (bad URL, a name that is too long) give 422 with field messages.

**Automated tests.**
- Backend: role matrix additions, validation table, material versus immaterial flow, approval and rejection, audit rows, cross-organisation isolation, and a PostgreSQL migration test.
- Component tests: the form and the pending state.
- Playwright: an admin edits the profile; the platform admin approves the name change.

**Effort.** M (5 days). **Priority.** 7.

---

## Gap 5: Retry failed CV and job extraction

**Business objective.** A transient AI failure does not force a new upload or a new job. Users recover in one click, without uncontrolled cost.

**Current implementation.**
- **Status values:** `processing_status` on `cv_documents` and `job_descriptions` moves `uploaded` → `text_extracted` → `processed`, or `failed` (jobs start at `pending`).
- **Claims:** `services/processing/claims.py` provides claim tokens, `processing_attempts`, and guarded finalisation.
- **Recovery:** `services/processing/recovery.py` retries only *abandoned* claims, up to `PROCESSING_MAX_ATTEMPTS` (default 3), then marks them failed.
- **Usage limits:** `services/ai_usage.reserve()` limits per-user AI operations over 24 hours.
- No user-triggered retry exists. A failed CV needs a new upload; a failed job needs an edit to its description (which re-extracts) or a new job.

**Backend changes.**
- Add `POST /api/v1/candidates/{candidate_id}/cv/{cv_id}/retry` (own record) and `POST /api/v1/job-descriptions/{id}/retry?organization_id=` (company admin or recruiter).
- Shared service `services/processing/retry.py`:
  1. lock the row;
  2. require `processing_status == "failed"`; anything else → 409, which stops double processing and stops retrying processed or approved data;
  3. require `processing_attempts` under a user-retry cap (new setting `PROCESSING_MAX_USER_RETRIES`, default 3 per content); above the cap → 429 with "Upload the CV again or contact support";
  4. require a cooldown since the last attempt (for example 60 seconds);
  5. call `ai_usage.reserve()` for the operation, so the daily limits apply unchanged;
  6. take a **new claim** with `new_claim_values()` while keeping the attempt count;
  7. commit, then run the same processing function the upload or create path uses, reusing the stored file and text. The original file is never touched.
- CVs with `review_status == "approved"` are never retried. Retry applies to failed extraction only, which by construction has no approved data, so approved information cannot be overwritten. A test proves it.
- Record each retry in the existing processing log, and add `cv.retry_requested` or `job.retry_requested` to `audit_events` or the job events, whichever is consistent with the existing logging.
- Store a short failure reason category, such as `provider_unavailable`, `timeout`, `invalid_output` or `unreadable_file`, if not already stored, so the UI can say whether retrying is useful. An unreadable or image-only file must not offer retry.

**Frontend changes.**
- `CVPage` and `EmployerJobsPage`: show a failed state with a plain reason and a **Retry** button (disabled during the cooldown and after the cap), then poll the status as uploads do.
- Messages:
  - "We couldn't read this file. Upload a text-based PDF or DOCX" (no retry);
  - "The AI service was unavailable. Try again";
  - "Retry limit reached".

**Database changes.**
- Possibly `processing_failure_reason` (string) on both tables, and `processing_retry_count` if `processing_attempts` cannot be reused cleanly. Both additive, with defaults.

**Security and privacy.**
- Ownership comes from the same dependencies as the existing CV and job routes.
- Costs stay bounded by the cap, the cooldown and the daily AI limits.
- No file is re-uploaded or exposed; the retry uses the stored file path internally.

**Dependencies.** None. Gap 6 stage A is needed for the component tests.

**Acceptance criteria.**
1. A failed CV or job can be retried by its owner and reaches `processed` with a fake provider.
2. Retrying anything not `failed` → 409. Two simultaneous retries → exactly one processing run (proved on PostgreSQL).
3. The cap and the cooldown are enforced (429), and daily AI limits still apply.
4. Another candidate's CV or another organisation's job → 404.
5. Approved CV data is unchanged by any retry path, and the original file is unchanged (checked by hash).
6. Unreadable files show no Retry action.

**Automated tests.**
- Backend: state machine table; ownership; cap and cooldown; AI limit interaction; approved-data immutability; file hash unchanged.
- PostgreSQL: concurrent retry (two sessions, one wins); recovery-thread interaction with a retried claim.
- Component tests: failed states and the button rules.
- Playwright with a fake-failure switch available only in the test build: the first extraction fails, Retry succeeds.

**Effort.** M (5 days). **Priority.** 6.

---

## Gap 6: Automated component and browser testing

**Business objective.** Regressions in screens and journeys are caught automatically, not only by manual browser runs.

**Current implementation.**
- Vitest 259 tests in 18 files: `lib/` logic and route tables only.
- `vite.config.ts` sets `test.environment: 'node'`.
- No DOM library, no React Testing Library, no Playwright.
- Browser journeys were run by hand through the Claude browser pane on 2026-12-20/21.

**Tool choice (evaluated).**
- **Component tests:** keep Vitest, the existing runner. Add `@testing-library/react`, `@testing-library/user-event`, `@testing-library/jest-dom` and `jsdom`, with the environment switched per file (`// @vitest-environment jsdom`), so the 259 node tests are unchanged.
  - Rejected: Vitest browser mode (heavier, needs Playwright browsers for unit tests); Cypress component testing (a second runner).
- **Browser end-to-end:** add `@playwright/test`. It is the standard for this stack, runs Chromium, Firefox and WebKit headless in CI, has device viewports for the 1440/768/430/375 checks, has a trace viewer for failures, and needs no extra service.
  - Rejected: Cypress (a second paradigm, weaker multi-tab and WebKit support).
- **API mocking for component tests:** stub `lib/api.ts` (the axios instance) per test with `vi.mock`, rather than adding MSW. Revisit MSW only if stubs become repetitive.

**Backend changes.**
- A test-only seed command `scripts/seed_e2e.py` that builds the synthetic dataset from the audit (section 7 of the gap analysis) through the services.
  - It refuses to run unless `APP_ENV=test` and the database name ends in `_e2e` or `_test`.
- A test-only email sink: in `APP_ENV=test` the email service writes messages to a table or a directory that Playwright reads for verification, reset and invitation links.
  - This removes the dependency on a real mailbox (blocker T4) for automated runs. It is never enabled outside test.
- A fake AI mode for `APP_ENV=test`, reusing the fake clients from the backend tests, so browser runs are deterministic and free.

**Frontend changes.**
- `src/test/setup.ts` (jest-dom matchers) and a render helper with a router and session context.
- Component tests first for: Login, CandidateRegister and OrganisationRegister forms (validation), RoleGate and protected routes, CVReviewForm, ApplicationDetail actions, Sharing grant and revoke, EmployerJobs create and publish, Team invite, admin Organisations confirm modal. Each covers loading, empty, error (401, 403, 404, 409, 422, 429, 5xx) and success states.
- `e2e/` with Playwright config:
  - start the backend (test settings, PostgreSQL test database, fake AI, email sink) and the built frontend served by FastAPI;
  - run 4 viewport projects for the layout checks;
  - organise journeys per role.

**Journeys (stage B).**
- **Candidate:** register → verify (email sink) → profile → upload CV → review and approve → search, save and match → draft, generate, edit and approve an application → tracking → interview preparation → Ask my CV → grant and revoke consent → export (after Gap 3A).
- **Company admin:** register organisation → (platform admin approves) → invite recruiter → create, edit and publish a job → request candidate access → view consented profile and evidence → consent history.
- **Recruiter:** accept invitation (new and existing account) → create job → cannot manage team (403 UI and API).
- **Platform admin** (seeded through the provisioning service in the test database): approve, reject, suspend and reactivate organisations; suspend a user; audit log filters; metrics.
- **Cross-cutting:**
  - protected-route redirects;
  - cross-tab sign-out;
  - layout at 1440/768/430/375 (no horizontal overflow, navigation usable, banner visible);
  - error pages;
  - API error rendering.

**Database changes.** None in the product. A separate `careeros_rebuild_e2e` database locally and an isolated service container in CI.

**Security and privacy.**
- Synthetic accounts only (`@example.test`).
- The email sink and fake AI exist only when `APP_ENV=test`; startup refuses them in `production`, and a test asserts this.
- Playwright never targets production.

**Dependencies.** Gap 7 (to run in CI). Stage B grows with Gaps 1–5.

**Acceptance criteria.**
1. `npm test` runs the existing 259 tests plus the component tests; every page listed above has at least one rendering test covering success and one error state.
2. `npx playwright test` runs every journey green against a fresh local stack built from the synthetic seed, in under 10 minutes.
3. Layout checks run at the four widths.
4. Failures produce traces and screenshots as CI artifacts.
5. Nothing in the suites uses a real email address, a real AI key or production.

**Automated tests.** These are the deliverable, plus a guard test that the test-only modes are impossible with `APP_ENV=production`.

**Effort.** Stage A M (4 days: setup, first ~40 component tests, Playwright scaffold, one smoke journey). Stage B L (6 days: all four roles and responsive checks). **Priority.** Stage A 2; stage B 9 (continuous).

---

## Gap 7: Continuous integration

**Business objective.** Every push and pull request is checked automatically, so a red build blocks a bad change before review or deployment.

**Current implementation.**
- **No `.github/` directory**; the repository has no existing workflow to extend, so the pipeline is new.
- Suites run by hand. Every check runs clean today:
  - backend SQLite (`pytest`);
  - PostgreSQL (`pytest -m postgres` with `TEST_DATABASE_URL`);
  - frontend `npm run lint` (ESLint, passes as of 2026-12-21);
  - `tsc -b` (passes);
  - `npm test` (Vitest);
  - `npm run build`.
- **No Python linter or type checker is configured** (no ruff, flake8 or mypy in `requirements.txt`, no `pyproject.toml`).

**Pipeline design.** A new `.github/workflows/ci.yml`, triggered on `push` to `rebuild-v2` and `main` and on `pull_request`. It uses least-privilege `permissions: contents: read` and `concurrency` that cancels superseded runs.

| Job | Steps | Notes |
|---|---|---|
| `backend-static` | Python 3.12 → `pip install -r backend/requirements.txt` → `python -m compileall -q backend/app` → `alembic heads` must show exactly one head | Python linting: **not configured**. Recommend adding `ruff check` with a minimal rule set as a separate, owner-approved change; until then compileall plus the single-head check |
| `backend-tests` | `pytest -q --junitxml=…` on SQLite with `OPENAI_API_KEY=""` and `RESEND_API_KEY=""` | The D1 fix makes this environment-independent |
| `backend-postgres` | Service container `pgvector/pgvector:pg16` with throwaway credentials defined in the workflow (not secrets, the database exists only inside the job) → `alembic upgrade head` against it → `pytest -m postgres --junitxml=…` | Isolated; can never reach Neon because no production URL exists in CI |
| `frontend` | Node 22 (as in the `Dockerfile`; no `.nvmrc` or `engines` field exists yet) → `npm ci` → `npm run lint` → `npx tsc -b` → `npm test -- --reporter=junit` → `npm run build` | |
| `e2e` (after Gap 6) | Build frontend → start backend with test settings, PostgreSQL service, fake AI, email sink → seed → `npx playwright test` | On pull requests and nightly; uploads traces |
| `report` | `actions/upload-artifact` for JUnit XML and Playwright reports; a test summary in the job summary | |

**Backend and frontend changes.**
- None to product code. Add `.nvmrc` with 22 to match the `Dockerfile`.
- Possibly mark the live AI test and machine-specific tests clearly (they already are opt-in).

**Database changes.** None.

**Security and privacy.**
- No repository secrets are required for any job: AI and email keys stay empty, and tests use fakes.
- `DATABASE_URL` and `TEST_DATABASE_URL` point only at the job's service container.
- A guard step fails the job if any of these environment variables contains `neon.tech`, `fly.dev` or `fextechcareeros.com`.
- Third-party actions are pinned to commit SHAs.
- The workflow has **no deploy step**. Fly deployment stays manual under the release runbook and its migration approval gate.
- Logs: pytest and Vitest print no secrets (checked in the audit); the workflow does not `echo` environment variables.

**Dependencies.** None. It is the first item. Requires GitHub Actions to be enabled on `Omoefe-Ugboma/flextech-careeros`, and the minutes quota on a private repository should be checked.

**Acceptance criteria.**
1. A push to `rebuild-v2` runs all jobs.
2. The SQLite, PostgreSQL and frontend jobs are green on the current code (expected: 2051 passed and 166 skipped on SQLite; 161 passed on PostgreSQL; 259 Vitest).
3. A deliberately failing test on a branch turns the run red, and the failing test is named in the summary.
4. JUnit artifacts are downloadable.
5. No job references a secret or a production host, and the guard step proves it.
6. Fly deployment is unchanged.

**Automated tests.** The pipeline itself, plus the guard step. Verify by one deliberate failure on a throwaway branch, reverted.

**Effort.** S (2 days, including the first green run and branch protection advice). **Priority.** 1.

---

## Cross-cutting risks

| Risk | Mitigation |
|---|---|
| Account deletion interacts with append-only triggers and RESTRICT keys | PostgreSQL tests in CI before any purge code merges; purge disabled by default |
| Test-only modes (email sink, fake AI) leaking into production | Allowed only when `APP_ENV=test`; startup refusal and a guard test |
| Consent history revealing identities | Name shown only while access is granted; explicit tests |
| Retry cost | Cap, cooldown and the existing daily AI limits |
| Scope creep in Gap 4 (email change, logo) | Out of scope; company email stays a script operation |
| Open product decisions | Listed below; each needs the owner's answer before its gap starts |

## Decisions needed from the project owner

1. Gap 2: whether candidates see the recruiter's name or only the organisation, and whether recruiters see any history.
2. Gap 3: the retention and deletion policy (grace period, what is anonymised, how backups age out). Stage B cannot start without it.
3. Gap 4: which fields are "material" and need re-approval (recommended: name and website).
4. Gap 5: the user-retry cap and cooldown (recommended 3 and 60 seconds).
5. Gap 7: whether to add `ruff` as the Python linter, and whether `main` gets branch protection that requires CI.
