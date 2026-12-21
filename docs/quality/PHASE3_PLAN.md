# Phase 3 plan: enterprise security, AI reliability and production readiness

Written 2026-12-21, after reading `ENTERPRISE_READINESS_PHASE2.md` and the code each priority touches. Base commit `14ef412` (pushed, CI green). **Local work only:** no deployment, no production database, no secret change, no paid AI call, no real candidate data, permanent deletion stays locked.

## 1. Assessment (what the code does today)

| Area | Finding | Where |
|---|---|---|
| Matching: missing qualifications | No education on the CV gives status `unknown`, which is left out of the score. A candidate with no degree scores 100 on a degree-required job | `qualification_matcher.assess_qualification`, `score_calculator` |
| Matching: missing experience | No dated roles gives `unknown`, also left out. `test_match_service.py:427` pins this: 1 of 4 skills, a degree and no work history scores 46.43 | `experience_matcher.assess_experience` |
| Matching: unrelated experience | Days are summed across every role regardless of field. Six years of software work meets "five years of clinical experience" | `calculate_total_experience_days` |
| Matching: mandatory vs preferred | Preferred skills are reported but not scored (correct). Qualifications marked "preferred" or "desirable" are treated as mandatory. "Or equivalent experience" always resolves to unknown | `match_engine.build_qualification_match_result` |
| Matching: explanations | Per-criterion status and evidence exist, but there are no plain-language reasons or list of mandatory gaps, and only 4 statuses (no partial, missing evidence or unmet distinction) | `score_calculator` |
| AI: instruction/data separation | System prompts declare documents to be data, but documents are sent raw as the user message with no delimiting. No sanitising of hidden Unicode (zero-width, bidi controls) | `cv/ai_extractor.py`, `job_description/ai_extractor.py`, others |
| AI: tools | No tools are ever passed: every call is a structured-output `responses.parse` with `store=False`. Not covered by a test | `openai_client.parse_structured` |
| AI: output validation | Schema validation only. Nothing checks that extracted names, emails or employers appear in the source document | — |
| AI: human review | Candidates approve extracted CV data before use; employers review job data; applications need approval. No flag tells the reviewer that a document looked manipulated | — |
| DB roles | Designed, never run. The design predates `audit_events` and the consent history (`candidate_access_audit_events`), which has **no** append-only guard | `docs/deployment-database-roles.md` |
| Registration | No rate limit | `api/auth.py` |
| Client IP | `CLIENT_IP_HEADER` absent from `fly.toml`, so the per-address sign-in limit is off on Fly; header values are not validated | `fly.toml`, `login_throttle.client_key` |
| Demo banner | Frontend-only (`VITE_DEMO_MODE`, baked in by the Dockerfile). The backend has no notion of demo mode; nothing stops a real CV being uploaded through the API | `App.tsx`, `Dockerfile` |
| Background work | AI processing is durable (leased claims plus a recovery worker). Emails are sent inline with no retry; organisation notices use in-process `BackgroundTasks` | `services/email.py`, `processing/recovery.py` |
| Pooling | SQLAlchemy defaults, not configurable; no statement timeout | `core/database.py` |

## 2. Prioritised implementation plan

Each step is a feature-level commit with regression tests. Steps marked **(decision)** build the mechanism and leave the value to the product owner.

| # | Priority | Change | Tests | Done when |
|---|---|---|---|---|
| 1 | P1 | Labelled **hold-out** matching dataset, written before any model change | dataset integrity | committed with the model |
| 2 | P1 | Explainable scoring model v2: per-requirement outcomes `verified_match`, `partial_match`, `missing_evidence`, `unmet_mandatory`, `not_assessable` (plus `not_required`). Missing evidence scores 0, never excluded. Experience counts only roles relevant to the requirement. Preferred qualifications are not mandatory. A `fit` band that cannot be "strong" while a mandatory criterion is missing or unmet. Plain-language explanations. v1 kept as the baseline | unit tests per outcome; regression tests for the three defects; baseline-versus-v2 evaluation | v2 meets the criteria in `evals/criteria.py` on both datasets |
| 3 | P1 | Frontend shows outcomes, explanations and mandatory gaps; old saved matches still render | Vitest | — |
| 4 | Release | Backend-controlled data mode (`DATA_MODE=demo` default; `live` refused until a code-level release approval and the owner's notice settings exist). Public config endpoint; the banner follows the backend and fails safe. CV upload requires a server-checked acknowledgement in both modes | backend and Vitest tests for both modes; e2e | direct API upload without the acknowledgement is refused |
| 5 | P3 | Restricted roles: provisioning SQL generator, append-only guard for the consent history (migration), PostgreSQL test that provisions owner and app roles in a scratch database, migrates as owner and proves the app role cannot alter audit history | PostgreSQL | all four checks in the roles doc pass, plus the consent history |
| 6 | P3 | Registration rate limit (per address and global, configurable) **(decision: values)** | SQLite and PostgreSQL | 429 beyond the limit |
| 7 | P3 | Trusted client IP: `CLIENT_IP_HEADER=Fly-Client-IP` in `fly.toml` (takes effect only at the next approved deploy); header values validated as an IP | unit tests | invalid or missing values are not trusted |
| 8 | P3 | Cross-organisation and cross-candidate isolation tests | SQLite | — |
| 9 | P2 | Layered AI defences: sanitise hidden Unicode; isolate each document in a delimited block with a per-request boundary; shared instruction preamble; a test that no request carries tools; output grounding checks that flag invented identity and employers; review flags shown to the reviewer. Expanded, independent injection hold-out | unit tests, evals | no pattern-match claim of completeness |
| 10 | P4 | Evaluations with mocked providers: CV and job extraction (output validation on recorded outputs), RAG retrieval relevance (recall@k with the deterministic embedder), unsupported answers, injection, token and cost estimates. Live versions opt-in only | `tests/test_evals*.py` | reproducible offline report |
| 11 | P5 | Email retry for transient failures; configurable pool and statement timeout; restore-verification script; load probe with more than one worker; runbook updates (alerting, DR, rollback) | unit tests, local measurements | documented evidence |
| 12 | Docs | Architecture and operations docs, risk register, readiness assessment | — | — |

Not planned (no evidence that it is needed): a message queue, a separate worker service, microservices or Kubernetes. The evidence for each is in the final report.
