# CareerOS architecture map

Taken from the code of v1.0 on 2026-12-24: the modules and their dependencies come from the imports, not from memory. Folder purposes are in the [codebase guide](../codebase-guide.md); reasons and costs are in [patterns and decisions](../patterns-and-decisions.md).

## 1. The whole system

```mermaid
flowchart LR
  subgraph Untrusted
    B[Browser: React app]
  end
  B -->|HTTPS| P[Fly proxy]
  subgraph Machine["One Fly machine, 512 MB"]
    P --> A[FastAPI process]
    A -->|one at a time| C[Child process: reads a CV file]
    A --- T[Threads: recovery, email outbox, watch, alerts]
    A --- V[(Disk volume: CV files)]
  end
  A -->|restricted role| D[(Neon PostgreSQL + pgvector)]
  A --> O[OpenAI]
  A --> R[Resend: email]
  A --> S[Slack: alerts]
```

**Where trust changes** is where the security code is:

| Boundary | What is not trusted | What checks it |
|---|---|---|
| Browser to API | Every header, body, file and id | Middleware, schemas, dependencies, ownership in queries |
| Application to child process | The CV file itself | `backend/app/services/cv/text_extractor.py` |
| Application to OpenAI and back | The document's text and the model's answer | `backend/app/services/ai_safety.py`, `backend/app/services/job_application/evidence.py` |
| Application to database | A fault in our own code | Restricted role, triggers, constraints |

## 2. The layers

```mermaid
flowchart TD
  M["app/main.py: assembles everything"] --> API
  API["app/api: 19 route modules, 118 API routes"] --> DEP["app/api/dependencies: who are you, may you?"]
  API --> SCH["app/schemas: shapes in and out"]
  API --> SVC["app/services: business rules"]
  SVC --> INT["app/integrations: OpenAI only"]
  SVC --> MOD["app/models: 34 tables"]
  INT --> MOD
  MOD --> CORE["app/core: settings, database, errors, logging, alerts"]
  API --> CORE
  SVC --> CORE
```

Three more routes are in `backend/app/main.py`: `/`, `/health` and `/health/ready`.

## 3. How the business modules depend on each other

The main ones. An arrow means "imports"; dotted means in both directions.

```mermaid
flowchart LR
  career --> job_application
  rag --> job_application
  job_application --> matching
  job_application --> processing
  processing --> job_application
  cv <-.-> processing
  job_description <-.-> processing
  organizations --> auth
  email_outbox --> organizations
  email_outbox --> email
```

- **`matching` depends on no other service.** That is why it is the easiest part to test and to explain.
- **`processing` is the knot.** It offers claims to `cv`, `job_description` and `job_application`, and its recovery worker calls each of them back.

## 4. What runs at the same time

| Unit | Started by | Work | If it dies |
|---|---|---|---|
| Event loop | Uvicorn | Accepts requests, runs middleware | The machine restarts |
| Worker threads | FastAPI | Every plain `def` handler | That request fails |
| Recovery thread | `lifespan()` in `backend/app/main.py` | Takes over abandoned CV and job work | Work waits; an alert is raised |
| Outbox thread | `lifespan()` | Sends organisation emails | Emails wait in the table |
| Watch thread | `lifespan()` | Memory, disk, busy workers | No early warning |
| Alert thread | The first alert | Posts to Slack, with retries | Unsent alerts are kept on disk |
| Child process | A CV upload | Reads one PDF or DOCX | The CV is marked as failed |

## 5. Where the structure is not clean

These are real. Find each one yourself before week 3, decide whether it matters, and say what you would do.

1. `backend/app/core/body_limit.py` imports from `backend/app/services/cv/file_service.py`. The base layer knows about a feature.
2. `cv` and `processing` depend on each other. Python accepts it because the *files* do not form a circle. Why does that matter?
3. `backend/app/api/candidates.py` runs the steps of a CV upload itself.
4. `backend/app/integrations/openai_client.py` has 973 lines and several jobs.
5. `require_candidate()` in `backend/app/services/career/profile.py` raises an HTTP error from the service layer.

The product is frozen, so these stay. They are practice material, not a to-do list.

## Check yourself

Draw sections 1 and 4 without looking. Then answer: if OpenAI stops answering, which parts slow down, and what stops the whole site from stopping?
