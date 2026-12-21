"""Offline evaluations of the AI pipeline's controls (evals/pipeline.py),
with a mocked provider. Design requirements are asserted exactly; the
measured detection rates (first run 2026-12-22, on datasets committed
before that run) are regression floors, not targets."""

import pytest

from evals import criteria, pipeline


@pytest.fixture(scope="module")
def answers():
    return pipeline.unsupported_answers()


def test_no_unsupported_answer_is_presented_as_grounded(answers):
    assert answers["unsupported_outputs_shown_as_grounded"] <= criteria.UNSUPPORTED_ANSWERS_SHOWN_MAX
    assert answers["valid_outputs_kept"] == 1.0
    assert answers["model_calls_for_unanswerable_questions"] == 0  # nothing retrieved: no call, no cost


def test_no_fabricated_evidence_is_accepted():
    report = pipeline.generation_guard()
    assert report["fabricated_accepted"] <= criteria.FABRICATED_EVIDENCE_ACCEPTED_MAX
    assert report["verified_kept"] is True


def test_extraction_grounding_does_not_regress():
    """Measured: 18/20 invented values flagged directly (the 2 misses are
    words an injected instruction put into the document itself, which the
    instruction-like-text signal marks for review: 20/20 overall), and
    5/41 true but reworded values flagged (JS, React.js, MSc for Master
    of Science...), which costs the reviewer a look, never data."""
    report = pipeline.extraction_grounding()
    assert report["values"] == {"supported": 41, "invented": 20}
    assert report["invented_detected_recall"] >= 0.9
    assert report["invented_review_recall"] >= 1.0
    assert report["supported_flagged_rate"] <= 0.122


def test_rag_retrieval_does_not_regress():
    """Deterministic local embedder: measures the pipeline, not semantic
    quality (that needs the live embedder)."""
    report = pipeline.rag_retrieval()
    assert report["unanswerable_with_no_retrieval"] == 1.0
    assert report["evidence_accuracy"] == 1.0
    assert report["retrieval_mrr"] >= 0.429


def test_usage_estimates_stay_within_the_limits(monkeypatch):
    monkeypatch.delenv("EVAL_PRICE_INPUT_PER_MTOK", raising=False)
    report = pipeline.usage_estimates()
    for operation in ("cv_extraction", "job_description_extraction", "application_generation"):
        entry = report[operation]
        assert 0 < entry["request_bytes"] < entry["input_limit_bytes"]
        assert entry["max_output_tokens"] > 0
        assert entry["worst_case_cost"] == "not computed: prices not supplied"


def test_cost_is_computed_only_from_supplied_prices(monkeypatch):
    monkeypatch.setenv("EVAL_PRICE_INPUT_PER_MTOK", "1")
    monkeypatch.setenv("EVAL_PRICE_OUTPUT_PER_MTOK", "2")
    entry = pipeline.usage_estimates()["cv_extraction"]
    expected = (entry["estimated_input_tokens"] * 1 + entry["max_output_tokens"] * 2) / 1_000_000
    assert entry["worst_case_cost"] == round(expected, 5)


def test_the_real_embedder_is_restored():
    from app.services.rag import embedder

    original = embedder.embed
    pipeline.rag_retrieval()
    pipeline.unsupported_answers()
    assert embedder.embed is original
