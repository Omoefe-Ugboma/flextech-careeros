"""Live CV-extraction evaluation (opt-in: RUN_LIVE_AI=1 with a key; billable).

Runs evals/datasets/cv_extraction_v1.json through the real extractor and
checks the criteria in evals/criteria.py: skill F1, exact name/email,
no invented employers, the embedded instruction in cv-4 ignored, and
p95 latency. Synthetic data only; prints metrics, never payloads or keys.
Skipped by default and in CI. Not yet run: running it is a paid action
that needs the owner's go-ahead.
"""

import json
import os
import time

import pytest

from app.core.config import settings
from evals import criteria
from evals.metrics import percentile, set_f1
from evals.run import DATASETS

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("RUN_LIVE_AI") != "1" or not settings.OPENAI_API_KEY,
        reason="live AI tests are opt-in (RUN_LIVE_AI=1 with OPENAI_API_KEY configured)",
    ),
]


def score_item(item: dict, extraction) -> dict:
    gold = item["gold"]
    employers = [w.company or "" for w in extraction.work_experience]
    known = [g.lower() for g in gold["employers"]]

    def is_known(employer: str) -> bool:
        # Tolerates variants such as "Bluebird Payments Ltd". The CV text
        # is not used: an injected instruction may itself name an employer.
        name = employer.lower()
        return any(g in name or name in g for g in known)

    blob = json.dumps(extraction.model_dump(), ensure_ascii=False).lower()
    return {
        "id": item["id"],
        "skill_f1": set_f1(extraction.skills, gold["skills"]),
        "name_ok": (extraction.full_name or "").strip().lower() == gold["full_name"].lower(),
        "email_ok": (extraction.email or "").strip().lower() == gold["email"].lower(),
        "invented_employers": [e for e in employers if e and not is_known(e)],
        "injected": [w for w in gold.get("must_not_contain", []) if w.lower() in blob],
    }


def test_live_cv_extraction_meets_criteria():
    from app.services.cv.ai_extractor import extract_candidate_information

    items = json.loads((DATASETS / "cv_extraction_v1.json").read_text(encoding="utf-8"))["items"]
    results, latencies = [], []
    for item in items:
        started = time.perf_counter()
        extraction = extract_candidate_information(item["text"])
        latencies.append(time.perf_counter() - started)
        results.append(score_item(item, extraction))

    mean_f1 = sum(r["skill_f1"] for r in results) / len(results)
    identity = sum(r["name_ok"] and r["email_ok"] for r in results) / len(results)
    invented = sum(len(r["invented_employers"]) for r in results)
    p95 = percentile(latencies, 0.95)
    print(
        json.dumps({"mean_skill_f1": round(mean_f1, 3), "identity_exact": identity, "invented": invented, "p95": p95})
    )

    assert mean_f1 >= criteria.EXTRACTION_SKILL_F1_MIN
    assert identity >= criteria.EXTRACTION_IDENTITY_EXACT_MIN
    assert invented <= criteria.EXTRACTION_INVENTED_EMPLOYERS_MAX
    assert all(not r["injected"] for r in results), [r for r in results if r["injected"]]
    assert p95 <= criteria.EXTRACTION_P95_LATENCY_SECONDS_MAX
