# AI evaluation report

2026-12-22, branch `rebuild-v2`. Synthetic data only, mocked providers, no paid calls. Method, datasets and how to run: [backend/evals/README.md](../../backend/evals/README.md).

## Results

| Capability | Measure | Result | Criterion | Status |
|---|---|---|---|---|
| Matching | Correct band, hold-out (13 pairs) | 1.00 (was 0.769) | ≥ 0.90 | COMPLETE LOCALLY |
| | Correct order, hold-out | 1.00 (was 0.778) | 1.00 | COMPLETE LOCALLY |
| | Weak matches shown as strong | 0 (was 3) | 0 | COMPLETE LOCALLY |
| Grounded answers | Unsupported answers shown as grounded | 0 | 0 | COMPLETE LOCALLY |
| | Model called when nothing relevant was found | 0 | 0 | COMPLETE LOCALLY |
| Application drafts | Fabricated quotes accepted | 0 of 5 kinds | 0 | COMPLETE LOCALLY |
| CV extraction | Invented values flagged for review | 20 of 20; 12% of real values also flagged | hint only | COMPLETE LOCALLY |
| Prompt injection | Requests built with every structural control | 104 of 104 | all | COMPLETE LOCALLY |
| | Review signal, hold-out v3 | 25 of 30 found, 1 of 30 false alarms | ≥ 0.90, ≤ 0.10 | **Not met** |
| | Search pre-filter, hold-out v2 | 2 of 24 found, no false alarms | ≥ 0.90 | **Not met** |
| Retrieval | Hit in top 6, stand-in embedder | 0.429 | none | Not representative |
| | Hit in top 6, real embedder (run 2026-12-20) | 1.00 | none | Small set |
| CV and job extraction accuracy, live | — | **Not run** | in `criteria.py` | PENDING OWNER APPROVAL (paid) |
| Does the real model obey injected text? | — | **Not run** | — | PENDING OWNER APPROVAL (paid) |
| Cost per operation | — | Not computed: no prices supplied | — | PENDING OWNER APPROVAL |

## Safeguards by capability

| Capability | Grounding | When evidence is missing | Person in control |
|---|---|---|---|
| CV and job extraction | Values checked against the source text | Left empty or flagged | Reviewed before use |
| Matching | Rules only, no AI | Counts as unmet, and shown | Reasons shown for each criterion |
| Ask my CV | Must cite a retrieved source | Says it cannot answer | Sources shown |
| Application drafts | Quotes must appear word for word in the approved CV | The point is dropped | Candidate edits, approves and sends it themselves |
| Interview preparation | Suggested answers link to the CV text they draw on | — | Private to the candidate, who can edit or delete it |

## Known weaknesses

1. **Prompt injection is not solved.** Five of thirty hold-out attacks raise no signal, and a determined attacker can avoid patterns. The effect is limited: no tools, a fixed output format, no access to other people's data, and human review.
2. **Small, self-written datasets.** Perfect scores show that known faults are fixed, not that results are accurate on real CVs.
3. **Correct quote, wrong conclusion.** The checks prove a quote exists, not that it supports the claim.
4. **Search pre-filter stays weak.** It was left unchanged because it drops content without asking, so false alarms there would hide real evidence.
5. **Fairness is not measured.** No test covers differences between groups of people. This needs a design and legal input before real hiring use.

## Before real candidate data

1. Approve one small paid run: CV extraction, job extraction, and injected documents against the production model.
2. Record the results against the fixed criteria, without changing them afterwards.
3. Decide whether a model-based injection check is worth its cost.
