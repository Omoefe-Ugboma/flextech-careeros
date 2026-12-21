"""Small, dependency-free metric helpers for the evaluations."""

import math
from itertools import combinations


def band(score: float | None, strong_min: float, weak_max: float) -> str:
    if score is None:
        return "unknown"
    if score >= strong_min:
        return "strong"
    if score < weak_max:
        return "weak"
    return "partial"


def pairwise_order_accuracy(best_to_worst: list[str], scores: dict[str, float | None]) -> tuple[int, int]:
    """(correct, total) over every labelled pair a > b: a must score strictly higher."""
    correct = total = 0
    for better, worse in combinations(best_to_worst, 2):
        total += 1
        a, b = scores.get(better), scores.get(worse)
        if a is not None and b is not None and a > b:
            correct += 1
    return correct, total


def set_f1(predicted: list[str], gold: list[str]) -> float:
    p = {x.strip().lower() for x in predicted if x and x.strip()}
    g = {x.strip().lower() for x in gold if x and x.strip()}
    if not p and not g:
        return 1.0
    if not p or not g:
        return 0.0
    tp = len(p & g)
    if tp == 0:
        return 0.0
    precision, recall = tp / len(p), tp / len(g)
    return 2 * precision * recall / (precision + recall)


def percentile(values: list[float], q: float) -> float:
    if not values:
        return math.nan
    ordered = sorted(values)
    index = max(0, math.ceil(q * len(ordered)) - 1)
    return ordered[index]
