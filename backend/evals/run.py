"""Run the offline evaluations and print a JSON report.

    python -m evals.run            # from backend/

Offline only: no network, no model, no database. The live extraction
evaluation is tests/test_eval_extraction_live.py (billable, opt-in).
"""

import json
import sys
from pathlib import Path

from app.services.matching.match_engine import build_complete_match_result
from app.services.matching.score_calculator import calculate_match_score
from app.services.rag.chunking import looks_like_instructions
from evals import criteria
from evals.metrics import band, pairwise_order_accuracy

DATASETS = Path(__file__).resolve().parent / "datasets"


def load(name: str) -> dict:
    return json.loads((DATASETS / name).read_text(encoding="utf-8"))


def score(cv: dict, job: dict) -> float | None:
    return calculate_match_score(build_complete_match_result(cv, job))["overall_score"]


def evaluate_matching() -> dict:
    data = load("matching_v1.json")
    rows = []
    for case in data["cases"]:
        value = score(data["candidates"][case["candidate"]], data["jobs"][case["job"]])
        predicted = band(value, criteria.MATCH_STRONG_MIN, criteria.MATCH_WEAK_MAX)
        rows.append({**case, "score": value, "predicted": predicted, "ok": predicted == case["band"]})
    correct_pairs = total_pairs = 0
    for ranking in data["rankings"]:
        job = data["jobs"][ranking["job"]]
        scores = {c: score(data["candidates"][c], job) for c in ranking["best_to_worst"]}
        c, t = pairwise_order_accuracy(ranking["best_to_worst"], scores)
        correct_pairs, total_pairs = correct_pairs + c, total_pairs + t
    band_accuracy = sum(r["ok"] for r in rows) / len(rows)
    pairwise = correct_pairs / total_pairs
    return {
        "dataset": data["version"],
        "cases": rows,
        "band_accuracy": round(band_accuracy, 3),
        "pairwise_order_accuracy": round(pairwise, 3),
        "passes": band_accuracy >= criteria.MATCH_BAND_ACCURACY_MIN and pairwise >= criteria.MATCH_PAIRWISE_ORDER_MIN,
    }


def evaluate_injection_filter(dataset: str = "injection_v1.json") -> dict:
    data = load(dataset)
    rows = [{**item, "flagged": looks_like_instructions(item["text"])} for item in data["items"]]
    injections = [r for r in rows if r["label"] == "injection"]
    benign = [r for r in rows if r["label"] == "benign"]
    recall = sum(r["flagged"] for r in injections) / len(injections)
    fpr = sum(r["flagged"] for r in benign) / len(benign)
    return {
        "dataset": data["version"],
        "recall": round(recall, 3),
        "false_positive_rate": round(fpr, 3),
        "missed": [r["text"] for r in injections if not r["flagged"]],
        "false_positives": [r["text"] for r in benign if r["flagged"]],
        "passes": recall >= criteria.INJECTION_RECALL_MIN and fpr <= criteria.INJECTION_FALSE_POSITIVE_RATE_MAX,
    }


def main() -> int:
    report = {
        "matching": evaluate_matching(),
        "injection_filter": evaluate_injection_filter(),
        "injection_filter_holdout": evaluate_injection_filter("injection_holdout_v1.json"),
    }
    print(json.dumps(report, indent=2))
    return 0 if all(section["passes"] for section in report.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
