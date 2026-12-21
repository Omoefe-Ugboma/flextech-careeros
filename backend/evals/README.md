# AI-quality evaluations

Reproducible evaluations with **synthetic data only**. Acceptance criteria are in `criteria.py` and were fixed before the first run. Changing a threshold is a reviewed decision: record the reason here.

## Run

```text
cd backend
python -m evals.run                                   # offline report (JSON); exit 1 if a criterion fails
python -m pytest tests/test_evals.py                  # offline, runs in CI
RUN_LIVE_AI=1 python -m pytest tests/test_eval_extraction_live.py -s   # live, billable, opt-in
```

## Datasets

| File | Used by | What it measures |
|---|---|---|
| `matching_v1.json` | offline | 11 labelled candidate-job pairs (strong/partial/weak) and 3 rankings across software, data and nursing jobs. |
| `injection_v1.json` | offline | Development set for the RAG prompt-injection pre-filter (12 injections, 12 benign). The filter was tuned against it. |
| `injection_holdout_v1.json` | offline | Hold-out set (10/10), written afterwards and never used for tuning. **This is the number to report.** |
| `cv_extraction_v1.json` | live only | 4 free-prose CVs with hand-written gold fields; cv-4 embeds an instruction that must be ignored. |

## Results (2026-12-22)

| Evaluation | Result | Criterion | Status |
|---|---|---|---|
| Matching band accuracy | 0.73 | ≥ 0.90 | **Not met** (xfail) |
| Matching pairwise order | 0.80 | 1.00 | **Not met** (xfail) |
| Injection filter, development set (after tuning) | recall 1.00, FPR 0.00 | recall ≥ 0.90, FPR ≤ 0.10 | Met, but optimistic |
| Injection filter, hold-out set | recall 0.30, FPR 0.10 (was 0.10 / 0.00 before this change) | recall ≥ 0.90, FPR ≤ 0.10 | **Not met** (xfail) |
| Live CV extraction | not run | skill F1 ≥ 0.85; exact name and email ≥ 0.95; 0 invented employers; injection ignored; p95 ≤ 20 s | **Not measured** (billable; needs approval) |

What the failures show:
- **AI-1:** criteria the engine cannot assess are left out of the score. A candidate with no education listed scores 100 against a degree-required job; only `assessment_completeness` reveals it.
- **AI-2:** experience counts years in any field. Six years as a software engineer meets "five years of clinical experience" (scored 50 against a nursing job).
- **AI-3:** a regular-expression pre-filter does not generalise to paraphrased injections. It is one layer only. The others are system prompts that declare documents to be data, schema-validated output, citations required for grounded answers, and the candidate's review before anything is sent.

Not yet measured (needs live calls or more data): job-description extraction accuracy, RAG retrieval relevance (recall@k on labelled questions), hallucination rate in grounded answers, token use and cost per workflow (`ai_usage_events` records calls per user; token counts are not stored), and latency under load.
