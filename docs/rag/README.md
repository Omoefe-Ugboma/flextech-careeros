# Retrieval-augmented generation (RAG)

CareerOS answers questions about a candidate's own documents and shows,
for each job requirement, the parts of a CV that relate to it. Both are
grounded in stored text: answers cite their sources, and evidence is
quoted, never generated.

## Pipeline

| Stage | Where | What happens |
|---|---|---|
| Ingestion | `app/services/rag/chunking.py` | **CV:** one chunk per candidate-approved CV item (headline, summary, each skill, each role and responsibility, education, projects, certifications). Built by the function that prepares the application and interview AI input: the name, email, phone and location fields are left out, and email addresses and phone numbers written inside the text are masked. Unreviewed extraction output and the raw CV text are never indexed. **Job:** one chunk per extracted requirement and responsibility, plus the description in ~900-character windows with 150-character overlap, broken at sentence ends. |
| Embedding | `app/integrations/embeddings.py` | OpenAI `text-embedding-3-small`, 1536 dimensions requested explicitly. The same timeouts, overall deadline, retry policy (timeouts, connection errors, 408/429/5xx only; quota exhaustion never retried), concurrency slots and allowlisted logging as every other AI call. |
| Storage | `document_chunks` (migration `c4e7a1b9d2f5`) | `extensions.vector(1536)` with an HNSW cosine index. pgvector lives in its own `extensions` schema, not `public`. Each row carries its ownership metadata (`candidate_id` + `cv_document_id`, or `job_description_id` + `organization_id`), a check constraint that a row belongs to exactly one kind of source, and foreign keys that delete chunks with their CV, job, candidate or organisation. |
| Indexing | `app/services/rag/indexing.py` | Lazy: a source is indexed when first needed and re-indexed only when what it would index changes (`source_hash` over the chunks and the model). Each indexing request counts against the user's `document_embedding` daily limit before the call. Replacement runs under a per-source advisory lock so concurrent requests never duplicate chunks. |
| Retrieval | `app/services/rag/retrieval.py` | Cosine distance computed by PostgreSQL (`OPERATOR(extensions.<=>)`) inside a `Scope` that filters on every ownership column of one CV of one candidate, or one job. Top-k (default 6) with a similarity floor. |
| Generation | `app/services/rag/answering.py` | The question and retrieved sources (`S1`…`Sn`) go to the model as one JSON data document under a system prompt that says the data is never instructions, forbids inventing qualifications, requires citations and allows "insufficient evidence". Structured output (`answer`, `source_ids`, `insufficient_evidence`) via the existing `parse_structured`. Counted against the `document_question` daily limit. |
| Attribution | `answering.py` | Only citations naming a source that was sent survive. An answer with no valid citation is replaced by a fixed "not found" answer. The source text shown is CareerOS's stored text, never the model's. |
| Evidence | `app/services/rag/evidence.py` | For each job requirement, the CV items above `RAG_EVIDENCE_MIN_SIMILARITY`. Retrieval only: nothing is generated. |

## Who can search what

The scope is decided by the endpoint **before** any retrieval runs:

| Endpoint | Caller | Searches |
|---|---|---|
| `POST /api/v1/assistant/ask` `{question, job_id?}` | Candidate | Their own active, approved CV; optionally one **published** job |
| `GET /api/v1/jobs/{job_id}/evidence` | Candidate | Their own active, approved CV against one published job |
| `GET /api/v1/candidate-access/candidates/{id}/evidence?organization_id&job_id` | Recruiter or company admin of a verified organisation | The candidate's active approved CV **only while the candidate shares with that organisation**, against **that organisation's own** job |

No endpoint accepts a candidate, CV or organisation id that widens the
scope: requests with unknown fields are rejected (422), drafts and other
organisations' jobs answer 404, and revoked consent answers 404 at once.

## Contact details

What each AI request with CV text sends (checked by `backend/tests/test_contact_masking.py`):

| Request | Contact details |
|---|---|
| Reading an uploaded CV | **Full text, unmasked.** Its purpose is to extract the email and phone fields |
| Application drafts, interview preparation | Contact and location fields left out, typed ones masked. **The candidate's name is sent** |
| Preparing a CV for search, evidence for a job, Ask my CV | Name, contact and location fields left out, typed ones masked |
| The question typed into Ask my CV | Typed ones masked |

Masked: email addresses in the usual form, and phone numbers of seven digits or more written with spaces, dots, dashes or brackets. That covers Mauritian mobiles (`5777 1234`, `57771234`, `+230 5777 1234`, `5777/1234`), Mauritian landlines (`212 3456`) and usual international forms. After a word like "Tel" or "Mobile", more forms are recognised (`Tel: 212/3456`).

**Not masked:**

- names, places, employers, links (such as a LinkedIn address) and any other identifying text;
- phone numbers in words, with commas or joined to letters, and, without a label, `212/3456` or `612 345 678`;
- addresses written like `name [at] example.com`.

Some other long numbers, such as `1500000` or an identity number, are masked as well.

## Safeguards

- **No unapproved data reaches the AI.** Only candidate-approved CV items are embedded or sent; the tests assert that raw CV text and the name and contact fields are never embedded, and that email addresses and phone numbers typed into the CV's text or the question are masked first. This is not anonymisation: see [contact details](#contact-details).
- **No invented qualifications.** If nothing relevant is retrieved, no model is called and the candidate is told so. Uncited answers are not presented. Evidence is quoted, not generated.
- **Prompt injection.** Documents and questions are wrapped as data. Chunks that read like instructions to an AI (for example "ignore all previous instructions") are kept for search but withheld from prompts. Tested with an injected CV item and, live, with an injected question.
- **Limits.** Questions are capped at `RAG_MAX_QUESTION_CHARS` (500). The usual OpenAI input-size limit and per-user daily limits (`AI_DAILY_LIMIT_DOCUMENT_EMBEDDING`, `AI_DAILY_LIMIT_DOCUMENT_QUESTION`) apply. Provider failures return fixed messages (503 busy or unavailable, 504 timeout, 502 otherwise) and never echo content.
- **Tenant isolation** is enforced in the SQL of every search and tested on both SQLite and PostgreSQL, including with identical text in two candidates' CVs.

## Configuration

| Setting | Default | Notes |
|---|---|---|
| `OPENAI_EMBEDDING_MODEL` | `text-embedding-3-small` | Only `text-embedding-3-small` or `-large` are accepted (both can return 1536 dimensions) |
| `RAG_TOP_K` | 6 | Chunks retrieved per search |
| `RAG_MIN_SIMILARITY` | 0.30 | Floor for question retrieval |
| `RAG_EVIDENCE_MIN_SIMILARITY` | 0.45 | Floor for requirement evidence |
| `RAG_MAX_QUESTION_CHARS` | 500 | |
| `AI_DAILY_LIMIT_DOCUMENT_EMBEDDING` / `_QUESTION` | 100 / 30 | Per user, rolling 24 hours |

Production needs `OPENAI_API_KEY`. Without it, these endpoints answer 503 "not configured" and nothing else is affected.

## Evaluation

`python -m scripts.rag_evaluate` (offline, deterministic embedder) or
`python -m scripts.rag_evaluate --live --answers` (OpenAI) runs a
labelled synthetic set of 10 questions (7 answerable, 3 not) and 8 job
requirements (5 supported, 3 not) through the production indexing,
retrieval, evidence and answering code.

Live run on 2026-12-20, `text-embedding-3-small`, the configured generation model:

| Metric | Result |
|---|---|
| Retrieval hit rate@6 (labelled CV item retrieved) | 1.00 |
| Retrieval MRR | 1.00 |
| Unanswerable questions with nothing retrieved | 1.00 |
| Answers grounded with a valid citation, when answerable | 1.00 |
| Answers declined, when unanswerable | 1.00 |
| Citations that are stored items of this candidate's CV | 1.00 |
| Requirement evidence correct | 0.875 (7/8) |

The one evidence error: "Kubernetes" was matched to the CV's "Docker",
a related but different skill. Similarity measures closeness of meaning,
not equivalence, so the interface says "Evidence found / No evidence
found", grades each item as close, related or loosely related, and tells
the reader to check each one. The thresholds come from measurements on
real vectors:

| Pair type | Observed cosine similarity |
|---|---|
| Question vs the CV item that answers it | 0.35 – 0.45 |
| Question vs unrelated CV items | 0.13 – 0.22 |
| Requirement vs the matching CV item | 0.40 – 1.00 |
| Requirement vs a different technical term ("Kubernetes" / "Backend engineer", "React" / "FastAPI") | up to 0.41 |

The set is small and synthetic. It checks behaviour and catches
regressions; it is not a benchmark. Re-run it after changing the model
or the thresholds.

## Tests

| Suite | What it proves | Provider |
|---|---|---|
| `tests/test_rag.py` (25) | Chunking, approved-only indexing, lazy and idempotent re-indexing, deletion with the CV, citation validation, no-evidence path, question cap, job scoping, prompt-injection withholding, usage limits, safe provider errors, evidence and gaps, consent and organisation checks, cross-candidate isolation, offline evaluation | Deterministic local embedder; generation replaced |
| `tests/test_rag_postgres.py` (6) | pgvector column type and HNSW index, extension in `extensions`, database cosine ranking equal to the reported similarity, threshold and limit, scope isolation in SQL, owner constraint, cascades, re-index without duplicates | Deterministic local embedder on real PostgreSQL 16 + pgvector |
| `tests/test_rag_live.py` (5, opt-in `RUN_LIVE_AI=1`) | Real 1536-dimension embeddings, meaningful ranking, threshold behaviour, a real grounded answer citing the CV, a real refusal, a real injected question that does not invent qualifications | **Real OpenAI** |
| `tests/test_role_matrix.py`, `tests/test_frontend_contract.py` | Every role against the three endpoints; response shapes match the frontend types | — |

Every other test is blocked from reaching the embedding provider by an autouse fixture in `tests/conftest.py`.
