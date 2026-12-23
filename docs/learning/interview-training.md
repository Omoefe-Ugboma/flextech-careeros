# Interview training

Answer aloud **before** opening an answer. A strong answer has four parts: the problem, what you chose, what it costs, and the evidence. Module numbers follow the [curriculum](README.md).

**Be accurate about your own part.** AI assistance was used in building this project, and the commit history shows it. Say so if asked, and be ready to explain any line. That is what the curriculum is for. Never claim real users, measured AI accuracy or production traffic: there are none.

## Foundations (modules 1 to 3)

<details><summary>Why a monolith and not microservices?</summary>

One team and one database, with operations that change several areas in one transaction. Services would add network failures and data consistency problems without solving a problem we have. The cost is that it all scales and fails together. The folders already separate the areas, so one could be extracted if it needed its own scaling.
</details>

<details><summary>What happens between the browser's request and your function?</summary>

The proxy ends TLS. Middleware adds the security headers, handles CORS, assigns a request id and starts the access log. FastAPI matches the route, resolves its dependencies (database session, user, role) and validates the input. Only then does the handler run.
</details>

<details><summary>Many handlers are plain <code>def</code>, not <code>async def</code>. Is that a mistake?</summary>

No. The database driver and AI calls here block. FastAPI runs a plain function in a thread pool, so blocking does not stop the event loop. The same code inside `async def` would freeze every other request. The limit is the number of threads.
</details>

<details><summary>How do you deploy a database change safely?</summary>

Additive first, so the previous version still runs. Here the release step refuses to migrate unless the exact revision was approved, and the old image was tested on the new database. For a required column: add it nullable, write it from the new code, backfill in batches, then add the constraint.
</details>

## Security (modules 4 and 5)

<details><summary>Someone steals a refresh token. What happens?</summary>

Each use replaces the token. When either the thief or the user presents the replaced one, the server sees reuse and ends the whole family, so both must sign in again. Access tokens stop at once too, because each request checks that its session is still active. Until one of them reuses an old token, the theft is not visible. The HttpOnly cookie makes stealing it harder in the first place.
</details>

<details><summary>Is your JWT stateless?</summary>

No, and deliberately. The signature is checked, then the user and session are read from the database. That gives immediate sign-out, at the cost of a query per request.
</details>

<details><summary>Why does another user's record return 404 and not 403?</summary>

403 would confirm that it exists. Ownership is part of the query, so the code cannot tell the difference either.
</details>

<details><summary>How do you know no route is missing a permission check?</summary>

A test holds the expected access for every route and calls each as every role. A route that is not in the list fails the test. That is stronger than review, because it does not depend on anyone remembering.
</details>

<details><summary>What about CSRF?</summary>

Normal requests use a bearer token in a header, which another site cannot add. Only the authentication routes use the cookie. It is SameSite=Lax, so it is not sent with a cross-site POST, and it is limited to that path.
</details>

## Reliability (modules 6, 7 and 11)

<details><summary>Two workers pick up the same CV. What stops them?</summary>

Claiming is one conditional `UPDATE`: set my token where none is set. The database lets exactly one succeed. Each later write also requires the token. So a worker that was presumed dead and wakes up cannot overwrite newer work.
</details>

<details><summary>Why not hold a transaction open during the AI call?</summary>

It would hold a database connection and locks for as long as the provider takes. With 15 connections, a slow provider would stop the whole site.
</details>

<details><summary>Explain the outbox.</summary>

If you save and then send an email, a crash between them loses the email. If you send first, a failed save makes the email untrue. So the email is written as a row in the same transaction, and a worker sends it later. Delivery is at least once. A repeat key lets the provider drop duplicates for 24 hours.
</details>

<details><summary>Why approve by version and hash?</summary>

The version catches an edit in another tab. The hash proves that the text the person saw is the text stored. Together they mean "I approved exactly this".
</details>

<details><summary>Tell me about a vulnerability you handled.</summary>

A PDF library could use unlimited memory on a crafted file, and there was no fixed release. Reading already ran in a child process, so a 128 MB limit was added to it and tested with hostile files inside a production-size container. It is recorded as mitigated, not fixed, and will be closed when an official fix is adopted.
</details>

## AI (modules 8 to 10)

<details><summary>How do you stop the AI inventing experience?</summary>

Fixed output shape; only approved CV data is sent; every fit point must quote the CV, and code checks that the quote exists; the candidate reviews and approves. The cover letter's free text is harder to check, so human approval matters most there.
</details>

<details><summary>How do you defend against prompt injection?</summary>

Assume it can succeed and limit what it can do. The model has no tools and cannot act. Output has a fixed shape. Documents are wrapped in random markers and hidden characters are removed. Suspicious text raises a review signal. Those signals catch 83% on our own test set, below the 90% target, so they are a hint for a person and not a barrier.
</details>

<details><summary>How do you control cost?</summary>

Limits on input and output size, calls at once, use per person each day, and total spending each day and month. The total is reserved before each request and corrected afterwards, so a crash cannot hide spending. The provider's own limit is the last layer. The total limit is built and tested, and waits for the v1.0 release.
</details>

<details><summary>Why is retrieval scoped in the query?</summary>

Filtering afterwards means someone else's data has already been read, and one missing filter leaks it. In the query, a scope without its owner raises an error, so it cannot be forgotten quietly.
</details>

<details><summary>Why not let AI score the match?</summary>

A score that affects people should be repeatable and explainable. Rules give both, for free. The cost is vocabulary: a skill described in unusual words may be missed. Fairness has not been measured, and I would say so.
</details>

## Frontend and delivery (modules 12 and 13)

<details><summary>Ten requests get 401 at the same moment. What happens?</summary>

They share one refresh, then each is repeated once. A browser lock makes tabs take turns too. Without that, several tabs could present the same old token and look like theft.
</details>

<details><summary>Why no state library?</summary>

Most state is server data for one page, which one small hook loads. Who is signed in is a context. I would add a query library when several pages needed to share cached data.
</details>

<details><summary>Why run tests on two databases?</summary>

SQLite makes most tests quick. But it ignores row locks, so concurrency, triggers and roles are tested on PostgreSQL.
</details>

<details><summary>A release breaks production after a migration. What do you do?</summary>

Put the previous image back on the same machine. It was tested on the new database, so the data is not touched. The ordinary deploy command would refuse, because the old release step does not recognise the newer database. Restoring a backup is the last resort, since it loses recent data.
</details>

## System design practice

Draw first, then name the first thing that breaks.

1. **Make it serve 100,000 users.** *Look for:* CV files off the local disk first, then several machines; workers separated from the web process; limits held in memory (AI calls at once) becoming per-machine; the per-request session query; a queue for AI work.
2. **Let employers search all consenting candidates.** *Look for:* consent checked inside the query; an index for filtering and vectors together; what happens to results when consent is withdrawn; fairness; an audit record of who saw whom.
3. **Change AI provider in a week.** *Look for:* one integration file; prices and limits per model; evaluation before and after; how to go back.
4. **Sign-in must work when OpenAI is down.** *Look for:* it already does. Explain why, then find what is still shared: threads, memory and database connections.
5. **Prove to an auditor that history was not changed.** *Look for:* triggers, a restricted role, who holds the owner role, backups kept elsewhere, and what still cannot be proved.

## Debugging practice

Say what you would check, in order.

1. Users in one office are all told "too many attempts".
2. AI features stop at 15:00 and work again at midnight UTC.
3. A CV stays "processing" for an hour.
4. A recruiter sees 403 on their own organisation.
5. The site is slow only when CVs are uploaded.

<details><summary>Where to look</summary>

1. They share one address. `backend/app/core/client_ip.py` and `backend/app/services/auth/rate_limits.py`.
2. The daily spending limit. `backend/scripts/ai_spend.py`.
3. A claim that recovery has not taken over: is the worker running, and is the machine awake? `backend/app/services/processing/recovery.py`.
4. Email not verified, membership not active, or organisation not approved. `check_organization_access()`.
5. Memory and CPU used by the child process. `run_in_child()`.
</details>

## Behavioural stories

Prepare each as situation, action, result, lesson. Use only what really happened.

| Prompt | Material in this project |
|---|---|
| A risk you refused to hide | The vulnerable library, recorded as mitigated and not fixed |
| A failed quality target | Injection signals at 83% against 90%, published and not adjusted |
| Saying no to scope | The [v1.0 milestone](../V1_COMPLETION_MILESTONE.md) and its freeze |
| A decision to keep something simple | No queue and no microservices, with the conditions that would change it |
| Preparing for failure | Testing the old version on the new database before a release |
