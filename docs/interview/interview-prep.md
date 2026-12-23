# CareerOS: interview prep pack

Corrected 2026-12-23 to match the code. Practice questions by topic: [interview training](../learning/interview-training.md).

## 1. The 30-second pitch

> CareerOS helps job seekers turn their CV into strong, honest applications.
>
> - A candidate uploads a CV. CareerOS extracts it into a structured profile, which the candidate reviews and approves.
> - It matches the profile against published jobs with a transparent, deterministic score.
> - On request, it drafts a cover letter and "fit points". **Every fit point is tied to a quote from the candidate's own CV and checked by code.** Nothing is sent to an employer until the candidate edits and approves the exact content.
> - Employers post jobs; AI extracts the requirements.
>
> I rebuilt it with a strong focus on security and reliability: token-family refresh rotation, database-enforced audit integrity, and a hardened AI layer. I verified it live with paid calls under strict cost and data controls, and deployed it on Fly.io and Neon.

## 2. Architecture in one picture

```
React 19 + Vite + TypeScript (SPA)
        │ same origin (cookie stays first-party)
FastAPI (Python 3.12) ── SQLAlchemy 2 ── PostgreSQL 18 (Neon) / SQLite and PostgreSQL (tests)
   ├─ auth: JWT access token (memory) + rotating refresh cookie (token families)
   ├─ CV: upload → text extraction in a spawned child process → AI extraction → candidate review/approval
   ├─ jobs: employer posts → AI extraction → publish/archive
   ├─ matching: deterministic weighted score (skills 50 / qualifications 20 / experience 30)
   ├─ applications: generate → evidence checks → edit → approve exact content (hash)
   ├─ recovery worker: claims + tokens; resumes abandoned processing safely
   └─ OpenAI Responses API via one choke point: parse_structured()
Deployed: one Docker image on Fly.io (non-root, health check, volume for CVs), Neon Postgres.
Built and tested, waiting for the v1.0 release: a restricted database role, limits by visitor address, and a total AI spending limit.
```

## 3. Design decisions worth talking about (with trade-offs)

### Authentication (Phase 3.7)
- **Where the tokens live:** a short-lived **access token** in memory, plus a **refresh token** in an `HttpOnly`, `Secure`, `SameSite=Lax` cookie scoped to `/api/v1/auth`. JavaScript can't read the refresh token, and the cookie is only sent to the authentication routes.
- **Rotation with token families:** each refresh issues a new token and invalidates the old one. **Reuse of an old token revokes the whole family**, which detects theft. A short repeat window and a lock absorb legitimate races, for example two browser tabs refreshing at once.
- **Trade-off:** more server state than stateless JWTs, in exchange for real revocation and theft detection.

### Audit integrity (Phase 3.8)
- **Append-only records:** approvals and application events are made append-only by **PostgreSQL triggers**, not just application code. `UPDATE`, `DELETE` and `TRUNCATE` are refused.
- **The guards hold only against a non-owner role.** So a **restricted app role** was built, with only `INSERT` and `SELECT` on those tables, while migrations run as the owner role (`ALEMBIC_DATABASE_URL`). **It is tested but not yet used in production**, so today the triggers protect against mistakes, not against someone holding the application's own database login.
- **Migration safety:** the migration records a **checksum** of the legacy rows before and after. It rolls back on any difference, and takes its locks in a fixed order with a lock timeout.

### AI layer (Phases 3.9 and 4.1): the one you'll be asked about most
- **One choke point:** every call goes through `parse_structured()`. It sends:
  - `store=false`;
  - an operation-specific model and output cap;
  - `metadata.operation`;
  - **no user identifier**;
  - **schema-validated structured output** (Pydantic).
- **Cost bounds:**
  - per-operation output caps (extraction 6,000, generation 4,000; reasoning tokens count against them);
  - a **byte budget over the complete serialised request**, an upper bound on input tokens;
  - character limits on CV and job text;
  - a capped number of generations per application.
- **Concurrency:** a bounded semaphore of provider "slots". A busy generation returns **503 `ai_busy` with `Retry-After`** *before* anything is counted.
- **Truncation:** hitting the output cap is detected. The candidate's generation allowance is **returned exactly once** using a token-fenced conditional `UPDATE`, which is safe against races and double refunds.
- **Hard deadline:** calls run under a hard time limit, so a stuck provider can't hold a request or a database transaction open.
- **Safety of the content itself:**
  - fit points must cite **quotes that exist in the CV**, and the code verifies them;
  - cover letters with contact details are rejected;
  - in **one live test**, the model ignored visible and hidden injected text (L-5). That is a single run, not proof: review signals catch 83% of our test set, against a 90% target.
- **Logging:** one allowlisted line per call: operation, model, outcome, timings, token usage including reasoning, and provider ids. **Never content.**
- **Untrusted documents:** CV parsing runs in a **spawned child process** with time, page and character limits, because parsers are attack surface.

### Matching and F-1
- **Deterministic and explainable:** weighted criteria. **Missing evidence scores 0.** Only requirements that cannot be measured, or that the job does not ask for, are left out. The UI shows the calculation. The first version left out unknowns too, which let an almost empty CV score 100; version 2 fixed that.
- **F-1 skill normalisation:**
  - The problem: AI extracts job skills verbatim, so "Strong SQL." didn't match a CV's "SQL".
  - The fix: a pure, deterministic normaliser that keeps the original text and derives a canonical key. It lifts out qualifiers and years and splits stated alternatives ("FastAPI or Django").
  - It never broadens: "SQL" never becomes "databases".
  - Why not AI: no extra cost, no extra personal data sent, fully testable.

### Human in the loop
- The candidate approves the **exact content** (by hash).
- Any edit or regeneration clears the approval.
- **Nothing is sent to an employer** by generating or approving.

### Deployment
- **One origin:** a single Docker image serves the API and the built SPA, so there are no CORS issues and the cookie stays first-party.
- **Container:**
  - runs as a non-root user;
  - `.dockerignore` keeps `.env` files out of the image;
  - migrations run as Fly's release step;
  - a health check on `/health`;
  - the machine auto-stops when idle, to stay in the free allowance.
- **Database:** Neon free Postgres. The restricted app role waits for the v1.0 release.

## 4. How I verified it (a good story for "how do you ensure quality?")

- **Tests:**
  - on 2026-12-23: about 2,600 backend tests on SQLite and 274 on PostgreSQL;
  - 352 frontend tests and 35 browser journeys;
  - seven CI jobs on every push.
- **Live verification L-1 to L-6:** each paid run had an **approval card** with a hard call limit, a maximum cost and stop conditions. Each also had an offline **dry run with a fake provider**.
  - 13 live calls cost about **$0.0046** in total.
  - They confirmed `store=false`, logging, extraction quality, generation honesty, contact-detail rejection, prompt-injection resistance, and no stored responses in the dashboard.
- **Model deprecation:** I found that `gpt-4.1-mini` was deprecated. I re-ran the verification on `gpt-6-luna`, a reasoning model, and adjusted caps for reasoning tokens.

## 5. Five-minute demo script

1. **(30 s) Home and banner.** "Synthetic data only: real data is gated behind a retention checklist (P-0)."
2. **(60 s) Employer:** sign in as `demo.employer@example.com`, then **Post and manage jobs**.
   - Show the jobs and their extracted requirements.
   - Optionally post a short job (one AI call) and publish it.
3. **(90 s) Candidate:** sign in as `demo.candidate@example.com`, then **Discover Jobs**, then **Match my CV** on Backend Python Engineer.
   - Walk through the score table and why missing evidence scores 0.
   - Point out "FastAPI or Django" being matched (F-1).
4. **(90 s) Prepare application → Generate.**
   - Each fit point shows the CV quote behind it.
   - Click **Edit**, add an email address, and show it being rejected.
   - Make a valid edit and **Approve**: "nothing is sent to the employer".
5. **(30 s) Close:** "Under the hood: one AI choke point with caps, slots, truncation refunds and allowlisted logging; append-only audit tables enforced by the database; rotating refresh tokens."

**Tip:** open the site a minute early. The machine sleeps when idle and takes a few seconds to wake.

## 6. Likely questions, with short answers

1. **Why not let the AI compute the match score?** It must be explainable, repeatable and free. Deterministic code gives the same answer every time, and the UI can show exactly why. AI is used where language understanding is needed: extraction and drafting.
2. **How do you stop the AI inventing experience?** Structured output only. Every fit point must cite a quote that the code finds in the approved CV, and unverifiable points are dropped. The candidate also reviews and approves everything.
3. **How do you control AI cost?**
   - per-operation output caps and a request byte budget;
   - character limits;
   - per-application generation limits;
   - concurrency slots;
   - no automatic retry for generation;
   - a daily and monthly limit for the whole application (built, waiting for the v1.0 release), with OpenAI's own limit behind it;
   - for live tests: approval cards with call guards.
4. **What happens if OpenAI is slow or down?** A hard deadline ends the wait; the request fails cleanly with a safe message. The recovery worker resumes abandoned extraction work using claim tokens, so two workers never both finish the same item.
5. **Why store refresh tokens in a cookie rather than local storage?** `HttpOnly` cookies can't be read by injected scripts. The narrow path and `SameSite=Lax` limit where the cookie is sent. The access token lives only in memory.
6. **What's a token family?** All refresh tokens descended from one login. Reusing an already-rotated token suggests it was copied, so the whole family is revoked and the user must sign in again.
7. **Why database triggers for audit, when the app already never updates those rows?** Defence in depth. Bugs, scripts and mistaken SQL can't rewrite history. Combined with the restricted role (built, not yet in production), even the app's own credentials can't.
8. **How did you handle personal data with OpenAI?**
   - `store=false` and no user identifiers;
   - allowlisted logs only;
   - data minimisation: only the needed text is sent.
   - I documented that abuse-monitoring retention (up to 30 days) is **not** removed by `store=false`. That's why real data is blocked until the P-0 checklist is complete: DPA, privacy notice, and either a ZDR/MAM decision or acceptance of standard retention.
9. **How did you test the AI parts without spending money?** A fake provider for every offline test and dry run. Then a small number of live runs with hard limits, each with its own approval and evidence.
10. **What was the hardest bug?** Possibly the truncation refund. It had to return the generation allowance **exactly once** even with concurrent requests and retries. The fix is a conditional `UPDATE` fenced by the generation token and number, plus usage logging that also reads truncated responses.
11. **How does it scale?**
    - Not horizontally yet: CV files are on one machine's disk, and some limits are held in memory per process.
    - A larger machine is the first step.
    - AI concurrency is bounded per process.
    - The next steps would be a job queue for extraction and generation, object storage for CVs, and connection pooling (Neon's pooler).
12. **What would you improve next?**
    - approval of the retention policy, so that permanent deletion can be switched on;
    - an asynchronous job queue;
    - object storage;
    - a richer skills taxonomy for F-1;
    - an employer applicant view.
13. **Why Fly.io and Neon?** One small container plus free managed Postgres fits the free allowance, with HTTPS, health checks and release-step migrations. Neon gives backups and branching without running a database myself.
14. **How do you keep secrets safe?**
    - secrets only in Fly secrets or local `.env` files;
    - `.dockerignore` excludes env files;
    - settings never `repr` secrets;
    - errors never expose stack traces or SQL details to clients;
    - logs are allowlisted.
15. **Tell me about a trade-off you made.** Synchronous generation in the request, with a deadline, instead of a queue. It's simpler and easy to reason about for a demo-scale app, but it ties up a worker while waiting. I bounded that with slots, `ai_busy` and a hard deadline, and noted a queue as the next step.

## 7. Known limitations (be upfront about these)

- **Real data:** P-0 isn't signed off, so the deployment is demo-only.
- **Erasure:** users can request deletion and lose access at once. Permanent deletion is built but locked until the retention policy is approved.
- **Extraction recovery** may repeat a billed call. That's bounded by attempts and retries.
- **Waiting for the v1.0 release:** the restricted database role, limits by visitor address, and the total AI limit.
- **Not measured:** live AI accuracy and the fairness of matching.
- **Single machine:** CV files live on one Fly volume.
