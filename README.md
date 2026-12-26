# FlexTech CareerOS

A career platform. Candidates turn a CV into a reviewed profile, see explained matches with jobs, and prepare honest applications. Organisations post jobs and see candidates who consent. AI drafts; people approve.

**Free to explore, demonstration only: fictional people, jobs and CVs. Do not enter a real CV or personal details.**

| | |
|---|---|
| Frontend | React 19, TypeScript, Vite |
| Backend | Python 3.12, FastAPI, SQLAlchemy, Alembic |
| Database | PostgreSQL with pgvector |
| AI | OpenAI, for extraction, drafting and embeddings. Matching uses no AI |
| Hosting | One container on Fly.io; database on Neon; email through Resend |

## Where to start

| I want to | Read |
|---|---|
| Understand the code | [Codebase guide](docs/learning/codebase-guide.md) |
| Learn it step by step | [16-week programme](docs/learning/programme.md), [maps](docs/learning/maps/architecture-map.md) |
| Take over the project | [Handover](docs/HANDOVER_v1.0.0.md) |
| See the big picture | [System architecture](docs/architecture/system-architecture.md) |
| Know what "finished" means | [v1.0 milestone](docs/V1_COMPLETION_MILESTONE.md), [final audit](docs/V1_FINAL_AUDIT.md) |
| Run it locally | [Manual testing guide](docs/multi-role/manual-testing.md) |
| Release or repair production | [Release runbook](docs/deployment/release-runbook.md), [incident guide](docs/operations/monitoring-and-incident-response.md) |
| See known risks | [Risk register](docs/operations/risk-register.md) |

## Layout

```
backend/app         the application (api, services, models, schemas, core, integrations)
backend/migrations  database changes, in order
backend/tests       backend tests
backend/evals       offline AI quality checks
backend/scripts     operator commands
frontend/src        the React application
frontend/e2e        browser tests
deploy              container start-up, database role and backup scripts
docs                documentation
```

Documents under `docs/phase-*` and most of `docs/quality` are dated history: useful for why something was done, not for how it works today.
