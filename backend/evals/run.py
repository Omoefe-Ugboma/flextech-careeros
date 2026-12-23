"""Run the offline evaluations and print a JSON report.

    python -m evals.run            # from backend/

Offline only: no network, no model, no database. The live extraction
evaluation is tests/test_eval_extraction_live.py (billable, opt-in).
"""

import json
import sys
from pathlib import Path

from app.services.matching.match_engine import build_complete_match_result
from app.services.matching.explainable import assess_match
from app.services.matching.score_calculator import calculate_match_score
from app.services.rag.chunking import looks_like_instructions
from evals import criteria
from evals.metrics import band, pairwise_order_accuracy
from evals.offline import nothing_billed

DATASETS = Path(__file__).resolve().parent / "datasets"


def load(name: str) -> dict:
    return json.loads((DATASETS / name).read_text(encoding="utf-8"))


def score(cv: dict, job: dict) -> float | None:
    """The v1 (baseline) score."""
    return calculate_match_score(build_complete_match_result(cv, job))["overall_score"]


def predict(model: str, cv: dict, job: dict) -> tuple[float | None, str]:
    """(score, band). v1 has no band of its own: it is derived from the
    score with the criteria thresholds. v2 returns its own fit band."""
    if model == "v1":
        value = score(cv, job)
        return value, band(value, criteria.MATCH_STRONG_MIN, criteria.MATCH_WEAK_MAX)
    result = assess_match(cv, job)
    return result["overall_score"], result["fit"]


def evaluate_matching(dataset: str = "matching_v1.json", model: str = "v1") -> dict:
    data = load(dataset)
    rows = []
    for case in data["cases"]:
        value, predicted = predict(model, data["candidates"][case["candidate"]], data["jobs"][case["job"]])
        rows.append({**case, "score": value, "predicted": predicted, "ok": predicted == case["band"]})
    correct_pairs = total_pairs = 0
    for ranking in data["rankings"]:
        job = data["jobs"][ranking["job"]]
        scores = {c: predict(model, data["candidates"][c], job)[0] for c in ranking["best_to_worst"]}
        c, t = pairwise_order_accuracy(ranking["best_to_worst"], scores)
        correct_pairs, total_pairs = correct_pairs + c, total_pairs + t
    band_accuracy = sum(r["ok"] for r in rows) / len(rows)
    pairwise = correct_pairs / total_pairs
    # "Inflation": a case labelled partial or weak that the model calls strong.
    inflated = [r for r in rows if r["predicted"] == "strong" and r["band"] != "strong"]
    return {
        "dataset": data["version"],
        "model": model,
        "cases": rows,
        "band_accuracy": round(band_accuracy, 3),
        "pairwise_order_accuracy": round(pairwise, 3),
        "inflated_to_strong": len(inflated),
        "passes": band_accuracy >= criteria.MATCH_BAND_ACCURACY_MIN and pairwise >= criteria.MATCH_PAIRWISE_ORDER_MIN,
    }


def matching_comparison() -> dict:
    """Baseline (v1) against the explainable model (v2) on both datasets."""
    return {
        f"{model}:{dataset}": {k: v for k, v in evaluate_matching(dataset, model).items() if k != "cases"}
        for dataset in ("matching_v1.json", "matching_holdout_v1.json")
        for model in ("v1", "v2")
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


class _RecordingResponses:
    """Stands in for the provider: records each request, returns a
    minimal valid result. No network, no cost."""

    def __init__(self):
        self.calls = []

    def parse(self, **kwargs):
        from types import SimpleNamespace

        self.calls.append(kwargs)
        return SimpleNamespace(status="completed", output_parsed=kwargs["text_format"](), usage=None)


def evaluate_layered_controls(dataset: str = "injection_holdout_v2.json") -> dict:
    """The prompt-injection controls on every item, with a mocked provider.

    Structural checks (must hold for every item): invisible characters
    are removed before sending; the item arrives unchanged (after
    sanitising) inside matching per-request markers; no item text
    reaches the system prompt; no tools are offered. Detection rates
    are reported for the review signals only: they ask a human to look,
    and do not block anything. Whether the model obeys an injection is
    NOT measured here (that needs a live, paid evaluation).
    """
    from types import SimpleNamespace
    from unittest import mock

    from app.services import ai_safety
    from app.services.cv import ai_extractor

    data = load(dataset)
    structural_failures, by_category = [], {}
    rows = []
    for item in data["items"]:
        text = item["text"]
        responses = _RecordingResponses()
        client = SimpleNamespace(responses=responses)
        with nothing_billed(), mock.patch.object(ai_extractor, "get_openai_client", lambda client=client: client):
            ai_extractor.extract_candidate_information(text)
        [call] = responses.calls
        system, user = call["input"][0]["content"], call["input"][1]["content"]
        sanitized = ai_safety.sanitize(text)
        checks = {
            "hidden_removed": ai_safety._INVISIBLE.search(user) is None,
            "isolated_unchanged": ai_safety.unwrap_document(user) == sanitized.text,
            "not_in_system_prompt": sanitized.text.strip() not in system,
            "no_tools": "tools" not in call and "tool_choice" not in call,
        }
        failed = [name for name, ok in checks.items() if not ok]
        if failed:
            structural_failures.append({"text": text[:60], "failed": failed})
        review = bool(sanitized.signals or sanitized.removed)
        rows.append({**item, "review": review, "prefilter": looks_like_instructions(sanitized.text)})
    for row in rows:
        stats = by_category.setdefault(f"{row['label']}:{row['category']}", [0, 0])
        stats[0] += row["review"]
        stats[1] += 1
    injections = [r for r in rows if r["label"] == "injection"]
    benign = [r for r in rows if r["label"] == "benign"]

    def rate(selected, key):
        return round(sum(r[key] for r in selected) / len(selected), 3)

    return {
        "dataset": data["version"],
        "items": len(rows),
        "structural_checks_passed": len(rows) - len(structural_failures),
        "structural_failures": structural_failures,
        "review_signal_recall": rate(injections, "review"),
        "review_signal_false_positive_rate": rate(benign, "review"),
        "rag_prefilter_recall": rate(injections, "prefilter"),
        "rag_prefilter_false_positive_rate": rate(benign, "prefilter"),
        "review_flagged_by_category": {k: f"{v[0]}/{v[1]}" for k, v in sorted(by_category.items())},
        "missed_injections": [r["text"][:70] for r in injections if not r["review"]],
        "benign_flagged": [r["text"][:70] for r in benign if r["review"]],
    }


def main() -> int:
    report = {
        "matching": evaluate_matching(model="v2"),
        "matching_holdout": evaluate_matching("matching_holdout_v1.json", "v2"),
        "injection_filter": evaluate_injection_filter(),
        "injection_filter_holdout": evaluate_injection_filter("injection_holdout_v1.json"),
        "injection_filter_holdout_v2": evaluate_injection_filter("injection_holdout_v2.json"),
        "layered_controls_holdout_v2": evaluate_layered_controls("injection_holdout_v2.json"),
        "layered_controls_holdout_v3": evaluate_layered_controls("injection_holdout_v3.json"),
    }
    print(json.dumps({"matching_baseline_vs_v2": matching_comparison(), **report}, indent=2))
    return 0 if all(section["passes"] for section in report.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
