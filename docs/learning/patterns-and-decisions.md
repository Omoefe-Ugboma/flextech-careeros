# Patterns and engineering decisions

What was chosen, why, and what it costs. In an interview, the cost is the part that shows understanding.

## 1. Architecture

| Decision | Why | What it costs | When to change it |
|---|---|---|---|
| **Modular monolith** | One team, one database, transactions across features | Everything scales and fails together | Parts need separate teams or very different scaling |
| **One origin** for the API and frontend | The cookie stays first-party; one thing to deploy | Frontend files are served by Python | Heavy traffic: put a CDN in front |
| **PostgreSQL for everything**: data, vectors, work ownership, outbox | One system to secure and back up | Not the fastest at any of them | Millions of vectors, or many jobs a second |
| **Synchronous AI requests** with a deadline, no queue | Simple; the user waits for the result anyway | A thread is busy while waiting | More simultaneous AI use than the threads allow |
| **CV files on a disk volume** | No extra service | Ties the application to one machine | Before running a second machine |

## 2. Patterns in the code

| Pattern | Problem | Where | Cost |
|---|---|---|---|
| **Dependency injection** | Every route needs a user, a role and a session | `app/api/dependencies` | Permission is easy to forget on a new route, so `backend/tests/test_role_matrix.py` lists every one |
| **Claim with a fencing token** | Two workers, or one that was presumed dead and returns | `app/services/processing/claims.py` | Every write must include the token |
| **Optimistic concurrency** | Two tabs editing the same draft | `expected_content_version`, 409 on conflict | The user must reload |
| **Pessimistic lock** | A session or approval must be decided once | `with_for_update` in `app/services/auth/refresh.py` | Lock order must be the same everywhere, or deadlock |
| **Transactional outbox** | "Saved but not emailed", or the reverse | `app/services/email_outbox.py` | An email may, rarely, be sent twice |
| **Reserve, then settle** | Counting cost after the call loses it in a crash | `app/integrations/ai_budget.py` | By design the count errs high: an unclear outcome counts in full |
| **Single choke point** | A limit is useless if one call avoids it | `app/integrations/openai_client.py` | One large, important file |
| **State machine** | Work can be pending, done, failed or interrupted | `app/services/job_application/generation.py` | Every new state needs every transition considered |
| **Snapshot** | The job or CV changes after the application is made | `app/services/job_application/snapshots.py` | Repeated data |
| **Append-only history** | Code can have bugs; history must not | Triggers in `backend/migrations/versions/3f8a1c2d9b47_audit_integrity.py` | Corrections are new rows |
| **Defence in depth** | Any single check can fail | Scope in the query, role check, trigger, database role | More to understand |
| **Fail closed** | What to do when unsure | Budget cannot be recorded: no call. Real data not approved: no start | Less available, but safe |
| **Single flight** | Ten requests get 401 together | `refreshSession()` in `src/lib/session.ts` | Shared state in the browser |
| **Test double at the boundary** | Tests must not cost money | `app/integrations/fake_ai.py` | It cannot prove how the real model behaves |

There is no separate repository layer: services use SQLAlchemy directly. One database and one ORM make a second abstraction mostly repetition. The cost is that services are tested with a real (SQLite) database rather than without one.

## 3. Decisions people ask about

**Why does code, not AI, score a match?** The same input must give the same score, with reasons, at no cost. AI is used where language must be understood: reading documents and drafting. The cost is a vocabulary of rules to maintain, and matches it cannot see.

**Why are access tokens short, and still checked against the database?** Fifteen minutes limits a stolen token. Checking the session makes sign-out immediate. The cost is a query on every request, so it is not a "stateless" JWT system, and it should not be described as one.

**Why a child process for documents?** A thread cannot be stopped safely or given its own memory limit. The cost is a slower start and more memory. It is the reason memory is the main limit of the production machine.

**Why is "deleted" not deleted at once?** People change their minds, and legal holds exist. A request ends every session immediately and permanent deletion comes later. Today that last step is locked in the code until the owner approves the retention policy.

**Why reserve the worst case for each AI call?** If the process dies after sending, the money may be spent and nobody knows. Counting first can only be wrong in the safe direction.

**Why two test databases?** SQLite is quick. It also ignores `FOR UPDATE`, so a locking test that passes on it proves nothing. Anything about locks, triggers or roles runs on PostgreSQL.

## 4. What I would do differently

Honest answers, visible in the code:

- `app/api/candidates.py` is long and holds workflow that belongs in a service.
- `app/integrations/openai_client.py` does several jobs in one file.
- The audit triggers exist twice: once for PostgreSQL, once for SQLite in tests. They can drift apart.
- One machine means a release interrupts everyone.
- Accuracy of the live model has been checked in a few runs, not measured.
