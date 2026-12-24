# Engineering mastery programme: 16 weeks

**Goal:** work confidently as a Python backend, AI and full-stack engineer, and defend CareerOS in demanding interviews. About two hours a day, six days a week.

**Before week 1:** the [baseline assessment](baseline-assessment.md). Its result decides where to go slower or faster.

| Keep open | For |
|---|---|
| [Modules](README.md) | What to read each week, and the "break it" exercises |
| [Architecture](maps/architecture-map.md), [source code](maps/source-code-map.md), [database and API](maps/database-and-api-map.md), [one request](maps/request-lifecycle.md) | Finding your way |
| [Interview training](interview-training.md) | Questions with answers, for revision |
| [Progress tracker](progress-tracker.md) | Scores and weak topics |

## A normal week

| Day | Two hours |
|---|---|
| 1 | The business problem, then the code: read and trace it. 30 minutes of algorithms |
| 2 | Line by line through the hardest function. Alternatives, and why they were not chosen |
| 3 | Build: your exercise in the learning copy. 30 minutes of algorithms |
| 4 | Finish and test it. Then your code is reviewed as a senior engineer would |
| 5 | Break it: debugging or a code review of someone else's mistake. 30 minutes of algorithms |
| 6 | Mock interview, 45 to 60 minutes, then feedback and scores |
| 7 | Rest, or repeat the weakest topic |

## How lessons work

1. You try first. I ask before I explain.
2. If you are stuck for 20 minutes, ask for a hint. Hints come in steps: a question, then a direction, then a small example. A full solution comes last, and you then rebuild it the next day without looking.
3. You explain every decision as if to an interviewer: the problem, the choice, its cost, the evidence.
4. During interviews and assessments there is no AI help and no searching.

## Safety rules

- All work happens in the **learning copy** on the `learning` branch, which is never pushed or merged: [set-up](README.md#set-up-a-safe-copy). The product is frozen.
- **Set the test settings in every new terminal.** Without them the application reads your real local settings file.
- Synthetic data only. No production access, no paid AI calls: `backend/app/integrations/fake_ai.py` takes the place of OpenAI.
- No new framework or service unless you can say what it solves that the present code cannot.

## The practice feature

You build one small feature through every layer: **private notes on a job**. A candidate writes a note about a published job; nobody else can ever read it. It grows each week, as real features do.

## Moving on

Each week ends with scores from 0 to 4 ([meaning](progress-tracker.md#scores)). Continue when the week's topics average **3** or more. Below that, use day 7 and the first day of the next week to repeat. Two weeks below 3 in a row: stop and revise the plan.

**Only 12 weeks?** If the baseline shows 3 or more in the topics concerned, join weeks 2 and 3, 10 and 11, 12 and 13, and 14 and 15.

---

## Weeks 1 to 4: foundations

### Week 1. The system and the problem

- **You will be able to** explain what CareerOS does, for whom, and how it is put together, in two minutes and in ten.
- **Study** module 1 and the [architecture map](maps/architecture-map.md). `lifespan()` in `backend/app/main.py`.
- **Build** no code: write the requirements for private notes. Who, what, what must never happen, how you will know it works, what is left out. Then one decision record: a new table, or a column on `saved_jobs`?
- **Debug** find the five places in the architecture map, section 5, before reading their explanation.
- **Algorithms** arrays, strings, hash maps; what big-O means.
- **Git** branch, commit, diff, revert, worktree; read the history of one file.
- **Interview** "Walk me through your project." Follow-ups on every noun you use.
- **Pass** you draw the system from memory and answer "why not microservices?" with a cost and a condition.

### Week 2. Python in depth

- **You will be able to** read and write idiomatic Python: data model, mutability, generators, decorators, context managers, typing, exceptions.
- **Study** `normalise_skill()` and its neighbours in `backend/app/services/matching/skill_normalisation.py`; `AlertMonitor` in `backend/app/core/alerts.py`.
- **Build** the rules for a note as plain functions with tests: trimming, length, forbidden characters, a preview. No web, no database.
- **Debug** a function with a mutable default, and one with a late-binding closure.
- **Algorithms** two pointers, sliding window. Compare with `_recent()` in `backend/app/core/alerts.py`.
- **Interview** Python: 25 minutes of questions, 25 of live coding.
- **Pass** you predict the output of ten short programs and explain each.

### Week 3. Objects, SOLID and patterns

- **You will be able to** say when a class helps and when a function is better, and name patterns only where they solve something.
- **Study** `AppError` in `backend/app/core/errors.py`; `backend/app/services/matching/explainable.py`; [patterns and decisions](patterns-and-decisions.md).
- **Build** the note rules twice, with classes and with functions. Defend the one you keep.
- **Review** the CV upload in `backend/app/api/candidates.py`: which responsibilities does it have, and how would you separate them without changing behaviour?
- **Algorithms** stacks, queues, linked lists.
- **Interview** object-oriented design: a notification system with several channels and failures.
- **Pass** you show one SOLID principle followed and one broken in CareerOS, with the cost of each.

### Week 4. FastAPI and API design

- **You will be able to** design a resource, choose its methods and status codes, and follow a request through middleware and dependencies.
- **Study** module 2 and [one request](maps/request-lifecycle.md). Trace a second route alone.
- **Build** the API for notes: create, read, change, delete. In memory for now. Validation, error shape, documentation at `/docs`.
- **Debug** an `async def` handler that blocks the server; a route hidden by another route's pattern.
- **Algorithms** binary search and its edges.
- **Interview** API design: pagination, idempotency, versioning, errors.
- **Pass** you justify every status code your API returns, and `tests/test_role_matrix.py` makes you declare who may call it.

**Checkpoint 1:** a 60-minute interview on weeks 1 to 4.

## Weeks 5 to 9: the backend

### Week 5. PostgreSQL and SQLAlchemy

- **You will be able to** model data, write joins and window functions, and read a query plan.
- **Study** module 3 and the [database map](maps/database-and-api-map.md). `latest_matches()` in `backend/app/services/career/insights.py`.
- **Build** the table for notes: model, constraints, delete rule, migration up and down. Replace the in-memory version.
- **Debug** an N+1 query, using the method in `backend/tests/test_query_counts.py`; an index that is not used, and why.
- **Algorithms** sorting, intervals. Compare with `backend/app/services/matching/experience_matcher.py`.
- **Interview** SQL live: joins, grouping, "latest row for each", then schema design.
- **Pass** you add a required column to a large live table on paper, step by step, without stopping the site.

### Week 6. Transactions and concurrency

- **You will be able to** explain isolation, locks and lost updates, and choose between optimistic and pessimistic control.
- **Study** module 11. `backend/app/services/job_application/editing.py` and `backend/app/services/job_application/approval.py`.
- **Build** notes with a version number: two tabs edit, the second gets 409. Test it with real threads on PostgreSQL.
- **Debug** a deadlock from two locks taken in a different order.
- **Algorithms** trees: traversal, depth, search trees.
- **Interview** "Two users press the button at the same time": five variations.
- **Pass** you draw a lost update on a timeline and prevent it in two ways.

### Week 7. Identity, permissions and tenants

- **You will be able to** design sign-in with revocation, and prove that tenants are separated.
- **Study** modules 4 and 5, with both "break it" exercises. `_decide()` in `backend/app/services/auth/refresh.py`.
- **Build** the proof that notes are private: another candidate, a recruiter with consent and an administrator all fail to read one. Add the routes to the role matrix.
- **Debug** an endpoint that checks the role but not the owner.
- **Algorithms** recursion and backtracking.
- **Interview** security: tokens, cookies, CSRF, XSS, stolen sessions.
- **Pass** you tell the story of a stolen refresh token from both sides, and say what JWTs do *not* give you.

### Week 8. Work that survives failure

- **You will be able to** design background work with retries, idempotency and recovery, and say when a queue is needed.
- **Study** module 6. `claim()` and `write_if_owner()` in `backend/app/services/processing/claims.py`; `backend/app/services/email_outbox.py`.
- **Build** a reminder on a note, delivered once although the process may die at any line. Use the outbox idea with a fake sender.
- **Debug** a job stuck in "processing"; an email sent twice.
- **Algorithms** heaps and priority queues.
- **Interview** "The provider timed out. Did it happen or not?"
- **Pass** you kill the process at three points of your choosing and predict the state each time.

### Week 9. Application security and privacy

- **You will be able to** think like an attacker, and design for deletion, export and audit.
- **Study** module 7. `run_in_child()` in `backend/app/services/cv/text_extractor.py`; `take()` in `backend/app/services/auth/rate_limits.py`; `backend/app/services/account_deletion.py`.
- **Build** what notes were missing: a daily limit, their place in the data export, and deletion with the account.
- **Review** a pull request with four planted security faults.
- **Algorithms** graphs: breadth-first and depth-first search.
- **Interview** threat-model a file upload in 30 minutes.
- **Pass** you list what an attacker can try with one endpoint and what stops each, including what does not.

**Checkpoint 2:** a 75-minute backend interview: live coding, SQL, and a production incident.

## Weeks 10 and 11: the frontend

### Week 10. React and TypeScript

- **You will be able to** build a page from components, hooks and typed data, and explain when React renders.
- **Study** module 12, first half: `frontend/src/lib/useAsync.ts`, `frontend/src/pages/JobsPage.tsx`, `frontend/src/components/ui/primitives.tsx`.
- **Build** the notes panel on the job page: loading, empty, error and saved states. Usable with the keyboard alone.
- **Debug** a stale closure, an effect that runs for ever, a slow answer that overwrites a newer one.
- **Algorithms** dynamic programming, first steps.
- **Interview** React and TypeScript: live, build a small search box with cancelled requests.
- **Pass** you explain every render of your panel, and make an impossible state impossible with types.

### Week 11. Frontend sessions and larger state

- **You will be able to** manage sessions across tabs and handle conflicts in the interface.
- **Study** module 12, second half: `refreshSession()` in `frontend/src/lib/session.ts`; `frontend/src/components/applications/ApplicationEditor.tsx`.
- **Build** what the user sees on a 409: both versions, and a choice. Component tests, then one browser test.
- **Review** `frontend/src/pages/ApplicationDetailPage.tsx`, over 1,000 lines: how would you divide it, and what could break?
- **Algorithms** dynamic programming on strings.
- **Interview** full-stack: design and partly build a feature from database to screen.
- **Pass** you explain ten simultaneous 401 answers, in one tab and in three.

## Weeks 12 and 13: AI engineering

### Week 12. Calling a model safely

- **You will be able to** integrate a model with structured output, limits, deadlines and checks, and explain why prompts are not protection.
- **Study** modules 8 and 10. `call_with_deadline()` in `backend/app/integrations/openai_client.py`; `backend/app/integrations/ai_budget.py`; `backend/app/services/job_application/evidence.py`.
- **Build** "suggest three questions to ask" from a note and its job, with the fake model: schema, budget, refusal, and a check that nothing was invented.
- **Debug** an answer cut off at the token limit; a cost counted twice.
- **Algorithms** mixed review of weeks 1 to 6.
- **Interview** AI engineering: cost, latency, failure, prompt injection, when *not* to use a model.
- **Pass** you name five controls on spending and what each one misses.

### Week 13. Retrieval and evaluation

- **You will be able to** explain embeddings, chunking, scope and grounding, and measure quality instead of guessing.
- **Study** module 9. `search()` in `backend/app/services/rag/retrieval.py`; `backend/evals/metrics.py`; [the evaluation report](../quality/AI_EVALUATION_REPORT.md).
- **Build** ten test questions with known answers, then recall and precision by hand and by code. Change the chunking and measure again.
- **Debug** a correct answer with the wrong source.
- **Algorithms** top-k and similarity: compare your own version with `_cosine()`.
- **Interview** design a question-answering system over private documents for many companies.
- **Pass** you explain why 83% against a target of 90% was published and not hidden.

**Checkpoint 3:** a 75-minute AI and full-stack interview.

## Weeks 14 to 16: production, design and defence

### Week 14. Testing and delivery

- **You will be able to** choose the right kind of test, read a pipeline, and explain an image and a release.
- **Study** module 13. `.github/workflows/ci.yml`, `Dockerfile`, `backend/scripts/release_migrate.py`, `backend/scripts/load_test.py`.
- **Build** the test plan for notes: what is a unit, integration, PostgreSQL, browser, load and security test here, and what you leave out. Load-test your copy locally.
- **Debug** a test that fails one time in ten.
- **Algorithms** mixed, timed.
- **Interview** testing strategy and CI/CD, then a live code review.
- **Pass** you explain what a green pipeline does *not* prove.

### Week 15. Reliability and system design

- **You will be able to** run an incident, and design systems with numbers: capacity, consistency, caching, availability.
- **Study** [incident guide](../operations/monitoring-and-incident-response.md), [recovery](../operations/backup-and-disaster-recovery.md), [risk register](../operations/risk-register.md), and the system-design questions in [interview training](interview-training.md#system-design-practice).
- **Build** a design document: CareerOS for 100,000 users. What breaks first, in what order you fix it, what it costs. Estimate before you draw.
- **Debug** three incidents on paper, from logs only.
- **Algorithms** mixed, timed.
- **Interview** two system designs of 45 minutes, one unrelated to CareerOS.
- **Pass** you name the first bottleneck with a number and reject one popular technology with a reason.

### Week 16. Defence

- **You will be able to** perform under pressure, and be honest about what you know.
- **Do** a full interview loop over the week: coding, backend, AI, system design, behavioural, and a panel that attacks CareerOS.
- **Prepare** the 30-second, 5-minute and 30-minute versions, for an engineer, a manager and a mixed panel.
- **Repeat** the baseline with new questions, and compare.
- **Pass** an average of 3 or more, and no topic below 2.

---

## How the interviews get harder

| Weeks | Style |
|---|---|
| 1 to 4 | Clear questions, time to think, feedback at once |
| 5 to 9 | Follow-ups on every answer; requirements change halfway |
| 10 to 13 | Vague questions: you must ask. Silence instead of encouragement |
| 14 to 16 | A panel, interruptions, disagreement, feedback only at the end |

## Where each subject is taught

| Subject | Weeks |
|---|---|
| Architecture, modular monolith; requirements | 1, 3, 15 |
| Python, objects; SOLID and clean code; patterns | 2, 3 |
| FastAPI; REST design and errors | 4 |
| PostgreSQL and SQLAlchemy | 5, 6 |
| Authentication, permissions, tenants | 7 |
| Background work and concurrency | 6, 8 |
| Security, privacy, audit, limits, files | 7, 9 |
| React and TypeScript | 10, 11 |
| AI engineering, retrieval, evaluation | 12, 13 |
| Testing | Every week; 14 |
| Git, Docker, CI/CD, cloud | 1, 14 |
| Monitoring, reliability, recovery | 8, 14, 15 |
| System design | 1, 13, 15, 16 |
| Data structures and algorithms | 1 to 15 |

## Be accurate about your part

AI assistance was used to build CareerOS and the history shows it. Say so. An interviewer will respect "AI helped write it; ask me about any line" if you can then answer. There are no real users, no production traffic and no measured AI accuracy: never claim them.
