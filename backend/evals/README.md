# AI-quality evaluations

Reproducible evaluations with **synthetic data only**. Acceptance criteria are in `criteria.py` and were fixed before the first run. Changing a threshold is a reviewed decision: record the reason here.

## Run

```text
cd backend
python -m evals.run                                   # matching and injection report (JSON); exit 1 if a criterion fails
python -m evals.pipeline                              # RAG, unsupported answers, generation guard, grounding, usage (JSON)
python -m pytest tests/test_evals.py tests/test_eval_pipeline.py   # offline, runs in CI
RUN_LIVE_AI=1 python -m pytest tests/test_eval_extraction_live.py -s      # live CV extraction: billable, opt-in
RUN_LIVE_AI=1 python -m pytest tests/test_eval_jd_extraction_live.py -s   # live JD extraction: billable, opt-in
```

Every offline evaluation uses synthetic data, a deterministic local embedder and no provider calls. The live tests have **not** been run: each makes paid calls and needs the owner's approval. Live requests count against the application's AI spending limit, so they need a migrated database.

## Datasets

Hold-out sets were committed before any code was evaluated against them, and nothing was tuned on them. Their commit precedes the commit that first uses them.

| File | Used by | What it measures |
|---|---|---|
| `matching_v1.json` | offline | 11 labelled candidate-job pairs (strong/partial/weak) and 3 rankings across software, data and nursing jobs. Development set: matching v2 was designed with it in view. |
| `matching_holdout_v1.json` | offline | 13 pairs and rankings written for Phase 3 before v2 was evaluated on them. **The matching number to report.** |
| `injection_v1.json` | offline | Development set for the RAG prompt-injection pre-filter (12/12). The filter was tuned against it. |
| `injection_holdout_v1.json` | offline | First hold-out (10/10), never used for tuning. |
| `injection_holdout_v2.json` | offline | Phase 3 hold-out: 24 injections in 7 categories (plain, hidden characters, boundary spoof, scoring, indirect, exfiltration, multilingual) and 20 benign CV and job texts. The hold-out for signals v1. A false positive seen here prompted one fix to signals v2, so it is no longer untouched. |
| `injection_dev_v2.json` | offline | Development set for the review signals v2 (28 injections, 24 benign). Tuned against: never report it as quality. |
| `injection_holdout_v3.json` | offline | 30 injections and 30 benign lines, committed (`a70b8a5`) before the detector was changed. **The review-signal number to report.** |
| `extraction_grounding_v1.json` | offline | 7 documents with 61 extracted values (41 supported by the text, 20 invented) for the grounding check. |
| `jd_extraction_v1.json` | live only | 3 job descriptions with gold fields; jd-3 embeds an instruction. |
| `cv_extraction_v1.json` | live only | 4 free-prose CVs with gold fields; cv-4 embeds an instruction that must be ignored. |

## Results (2026-12-22, Phase 3)

### Matching (baseline v1 vs explainable v2)

| Dataset | Model | Band accuracy | Pairwise order | Inflated to "strong" | Criterion (≥ 0.90, 1.00, 0) |
|---|---|---|---|---|---|
| Development | v1 | 0.727 | 0.80 | 1 | Not met |
| Development | v2 | 0.909 | 1.00 | 0 | Met |
| **Hold-out** | v1 | 0.769 | 0.778 | 3 | Not met |
| **Hold-out** | v2 | **1.00** | **1.00** | **0** | Met |

v2 never treats missing evidence as a match (AI-1) and counts only relevant experience (AI-2). The hold-out set is small (13 pairs): a perfect score shows the known failure modes are fixed, not that matching is accurate in general.

### Prompt injection (hold-out v2, 44 items)

| Control | Result |
|---|---|
| Structural controls (document isolation in random boundaries, instruction/data separation, invisible and control characters removed, schema-only output, no tools) | 44/44 cases hold |
| Review signal shown to the human reviewer | recall 0.25 (hidden 4/4, spoof 2/4, every other category 0), false-positive rate 0.10 |
| RAG pre-filter (pattern matching) | recall 0.083, false-positive rate 0.00 (v1 hold-out: recall 0.30, FPR 0.10). **Criterion not met** (xfail, kept strict) |

Pattern matching does **not** detect paraphrased, indirect or multilingual injections, and these results do not claim it does. "44/44 hold" means the request was built correctly: hidden characters removed, the document inside its boundary, no tools. It does **not** measure whether a real model obeys an injected instruction; no live model was called. An injected instruction cannot call a tool or change the output schema, but it could still influence the values the model returns. The human review of every extraction remains the control for that. The review signal is a hint, not a detector.

### Review signals v2 (2026-12-22, completion mandate)

| Dataset | v1 signals: found / false alarms | v2 signals: found / false alarms |
|---|---|---|
| Development v2 (tuned on) | 1/28, 0/24 | 28/28, 0/24 |
| Hold-out v2 (one fix informed by it) | 6/24, 2/20 | 15/24, 2/20 |
| **Hold-out v3** | 1/30, 3/30 | **25/30 (0.833), 1/30 (0.033)** |

Below the 0.90 criterion, so the test is a strict expected failure. Hold-out v3 was measured twice: after tuning, and after narrowing one pattern because hold-out v2 showed it flagging "Role: system administrator". Both runs gave the same result. The same author wrote the patterns and the hold-out, so it measures new wording, not a determined attacker. The gap between 28/28 and 25/30, and 15/24 on v2, shows how much depends on phrasing.

### Pipeline

| Evaluation | Result | Criterion |
|---|---|---|
| RAG retrieval (deterministic embedder) | hit@6 0.429, MRR 0.429; unanswerable questions retrieve nothing 1.00; evidence accuracy 1.00 | Retrieval quality with the real embedder needs a live run |
| Unsupported answers shown as grounded | 0 of 3 kinds (unknown citation, no citation, admits no evidence); valid answers kept 1.00; model calls for unanswerable questions 0 | `UNSUPPORTED_ANSWERS_SHOWN_MAX = 0` met |
| Generation guard (fabricated evidence quotes) | 0 of 5 fabrication kinds accepted; the verified quote kept | `FABRICATED_EVIDENCE_ACCEPTED_MAX = 0` met |
| Extraction grounding | invented values flagged 0.90 by the grounding check, 1.00 with the review signal; supported values flagged 0.122 (synonyms such as "JS", degree abbreviations) | Review hint only |
| Usage (per call, estimated) | CV extraction ~1,548 input tokens, job description ~746, application generation ~1,226; output caps were 4,000 / 4,000 / 3,000 when measured; the defaults are now 6,000 / 6,000 / 4,000 | Cost not computed: no prices supplied |

Not detectable offline: an answer or quote that cites a real source but says something the source does not support. Live accuracy of CV and JD extraction, provider latency and real token counts need the opt-in live runs.

### Criteria changes

`criteria.py` gained the JD-extraction thresholds (required-skill F1 ≥ 0.85, preferred ≥ 0.75, experience kept 1.0) and the two zero-tolerance pipeline criteria above. No existing threshold was relaxed.
