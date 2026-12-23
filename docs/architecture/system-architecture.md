# CareerOS system architecture

As built on `rebuild-v2`, updated 2026-12-23. Production runs v21. Parts marked † arrived with v20. Phase 5 parts (restricted database role, `core/client_ip`, `services/auth/rate_limits`, `integrations/ai_budget`) are built but not released. For a guided tour of the code, see the [codebase guide](../learning/codebase-guide.md).

## Overview

A modular monolith: one FastAPI process serves the API and the built React app from one origin, backed by one PostgreSQL database.

```mermaid
flowchart LR
  B[Browser: React 19] -->|HTTPS, same origin| F[Fly proxy: TLS]
  F --> A[FastAPI process]
  A --> D[(PostgreSQL + pgvector, Neon)]
  A --> V[(CV files, Fly volume)]
  A -->|structured output, no tools| O[OpenAI]
  A -->|HTTPS| R[Resend email]
  A -->|"optional https webhook †"| W[Alert channel]
```

| Layer | Technology | Where |
|---|---|---|
| Frontend | React 19, TypeScript, Vite | `frontend/src` (`pages`, `components`, `context`, `lib`) |
| API | FastAPI routers, Pydantic schemas | `backend/app/api`, `app/schemas` |
| Business rules | Plain Python services | `backend/app/services` |
| Data | SQLAlchemy models (34 tables; 32 in v21), Alembic | `backend/app/models`, `backend/migrations` |
| External services | OpenAI, Resend | `app/integrations/openai_client.py`, `app/services/email.py` |

## Modules

| Module | Responsibility |
|---|---|
| `services/auth` | Registration, sign-in throttling, session families and rotation, verification, password reset |
| `services/organizations` | Profile changes, membership, lifecycle notices |
| `services/cv`, `services/job_description` | Upload checks, text extraction in a child process, AI extraction |
| `services/matching` | Deterministic, explainable scoring (v2 †). No AI call |
| `services/job_application`, interview preparation | AI drafts with verified quotes; candidate approval |
| `services/rag` | Chunking, embeddings, retrieval, grounded answers |
| `services/processing` | Leased claims and the recovery worker |
| `services/email_outbox` † | Durable organisation notices |
| `services/account_deletion`, `account_export`, `legal_hold` † | Data subject functions |
| `services/audit` | One writer for platform audit events |
| `core` | Settings, database, logging, errors, alerts †, release controls † |

## Request path

Middleware assigns a request id, logs method, path, status and time (never query strings or bodies), adds security headers and applies CORS. Dependencies then authenticate the access token, check its session is still active, and enforce the role. Each handler checks ownership or organisation membership. The frontend only decides what to show; it is never the control.

## Sign-in sessions

- Access token: a 15-minute JWT held in browser memory, tied to its session (`sid` †).
- Refresh token: HttpOnly, SameSite=Lax cookie limited to `/api/v1/auth`, Secure in production, stored hashed, rotated with reuse detection.
- Password change, reset, suspension and deletion requests revoke every session.

## Background work

| Work | How it survives a crash |
|---|---|
| CV and job extraction | Lease in the row; the recovery worker takes over expired leases |
| Application generation | Never repeated automatically; marked interrupted so the candidate can choose |
| Organisation notices † | Row in `email_outbox`, written in the same transaction as the change; retried with backoff for 72 hours |
| Password-reset and verification emails | Sent after the response; a crash loses that email and the user asks again |

Both workers are threads in the web process. They are safe with several processes because every claim is one conditional update. **They run only while a machine is running.** `fly.toml` lets the only machine stop when idle, so a pending retry waits for the next visitor (risk P-6).

## AI data flow

1. Text is extracted locally, and invisible characters are removed.
2. The document goes to the model between random per-request markers, after rules that call it data. No tools, a fixed output schema, `store=False`.
3. Values missing from the source text and instruction-like text raise review signals.
4. The candidate reviews and approves an extraction before it is used, and approves a draft. CareerOS never submits an application.

## Data mode †

`DATA_MODE=demo` is the default. `live` is refused at start-up unless a reviewed code change approves it: see [real-data-release.md](../deployment/real-data-release.md).

## Decisions

| Decision | Reason |
|---|---|
| Keep the monolith; no queue, microservices or Kubernetes | Database leases and the outbox cover the durable work. Measured load is CPU-bound in one process, which more workers or a larger machine solve |
| PostgreSQL for vectors and jobs | One system to back up, restore and secure |
| Deterministic matching | Explainable, repeatable, and free per match |

## Limits

- One process per machine: about 50–95 requests a second in local tests, varying by run (P-1).
- CV files are on one volume, so more than one machine needs shared object storage first.
