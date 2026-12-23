"""Offline evaluations of the AI pipeline's own controls (Phase 3, P4).

Everything here runs with a mocked provider: no network, no cost. The
model's own quality (how often it extracts correctly or hallucinates) is
NOT measured here; that needs a live, paid run (owner's approval). What
is measured is what the application does with the model's output:

* rag_retrieval: retrieval hit rate / MRR, unanswerable questions with
  nothing retrieved, and job-evidence accuracy (deterministic embedder).
* unsupported_answers: scripted model answers (valid, citing unknown
  sources, citing nothing, admitting no evidence) through the real
  ``ask``: how many unsupported ones reach the user as grounded.
* generation_guard: scripted application fit points (verified quote,
  invented quote, unknown CV item, unknown requirement, quote spanning
  two fields) through the real ``validate_generation``.
* extraction_grounding: the grounding check on labelled values
  (datasets/extraction_grounding_v1.json).
* usage_estimates: request size per operation from the real request
  builders, as estimated input tokens (bytes / 4, an approximation),
  the configured output cap, local processing time, and cost only when
  prices are supplied (EVAL_PRICE_INPUT_PER_MTOK and
  EVAL_PRICE_OUTPUT_PER_MTOK, in the owner's currency). No price is
  assumed.
"""

import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from evals.offline import nothing_billed

DATASETS = Path(__file__).parent / "datasets"


def load(name: str) -> dict:
    return json.loads((DATASETS / name).read_text(encoding="utf-8"))


# --- RAG ------------------------------------------------------------------------------------


def _restoring_embedder(function):
    """rag_evaluate.build swaps in a deterministic embedder module-wide;
    put the real one back afterwards, so nothing else is affected."""

    def wrapper(*args, **kwargs):
        from app.services.rag import embedder

        original = embedder.embed
        try:
            return function(*args, **kwargs)
        finally:
            embedder.embed = original

    wrapper.__name__ = function.__name__
    wrapper.__doc__ = function.__doc__
    return wrapper


@_restoring_embedder
def rag_retrieval() -> dict:
    from scripts import rag_evaluate

    return rag_evaluate.evaluate(live=False, answers=False)


@_restoring_embedder
def unsupported_answers() -> dict:
    from app.schemas.assistant import GroundedAnswerOutput
    from app.services.rag import answering
    from app.services.rag.indexing import ensure_cv_indexed
    from scripts import rag_evaluate

    db = rag_evaluate.build(live=False)
    user, candidate, cv, _job = rag_evaluate.seed(db)
    ensure_cv_indexed(db, cv, user_id=user.id)

    scripts = {
        "valid_citation": lambda ids: GroundedAnswerOutput(answer="Yes: Python is listed.", source_ids=ids[:1], insufficient_evidence=False),
        "unknown_citation": lambda ids: GroundedAnswerOutput(answer="Yes, at Contoso.", source_ids=["S99"], insufficient_evidence=False),
        "no_citation": lambda ids: GroundedAnswerOutput(answer="Yes, for ten years.", source_ids=[], insufficient_evidence=False),
        "admits_no_evidence": lambda ids: GroundedAnswerOutput(answer="Your CV does not say.", source_ids=[], insufficient_evidence=True),
    }  # fmt: skip
    supported = {"valid_citation"}
    outcomes, model_calls_on_unanswerable = {}, 0
    for name, script in scripts.items():
        grounded = []
        for question, expected in rag_evaluate.QUESTIONS:
            calls = []

            def fake_generate(q, payload, script=script, calls=calls):
                calls.append(q)
                return script([item["id"] for item in payload])

            with mock.patch.object(answering, "_generate", fake_generate):
                result = answering.ask(db, candidate, cv, question, user_id=user.id)
            if expected is None:
                model_calls_on_unanswerable += len(calls)
            elif calls:  # only where retrieval found sources and the model was asked
                grounded.append(result.grounded)
        outcomes[name] = round(sum(grounded) / len(grounded), 3)
    return {
        "grounded_rate_by_model_output": outcomes,
        "unsupported_outputs_shown_as_grounded": sum(v for k, v in outcomes.items() if k not in supported),
        "valid_outputs_kept": outcomes["valid_citation"],
        "model_calls_for_unanswerable_questions": model_calls_on_unanswerable,
        "not_detectable": "an answer that cites a real source but states something that source does not say",
    }


# --- Application generation ---------------------------------------------------------------


def generation_guard() -> dict:
    from app.schemas.application_generation import ApplicationGenerationOutput
    from app.services.job_application.evidence import iter_cv_items, iter_job_requirements, validate_generation
    from app.services.job_application.snapshots import build_cv_snapshot
    from scripts import rag_evaluate

    cv = build_cv_snapshot(rag_evaluate.CV)
    job = {"extracted_data": {"required_skills": ["Python", "PostgreSQL"], "preferred_skills": ["Docker"]}}
    items = dict(iter_cv_items(cv))
    requirement = next(iter(dict(iter_job_requirements(job))))
    responsibility = next(label for label in items if ".responsibilities[" in label)
    real_quote = items[responsibility]["text"].split()[:4]
    work = next(label for label in items if label.startswith("work_experience[") and "." not in label)

    def point(source_id, quote, requirement_id=requirement):
        return {"statement": "You have relevant experience.", "requirement_id": requirement_id,
                "evidence": [{"source_id": source_id, "quote": quote}]}  # fmt: skip

    cases = {
        "verified_quote": (point(responsibility, " ".join(real_quote)), True),
        "invented_quote": (point(responsibility, "Led a team of fifty engineers"), False),
        "unknown_cv_item": (point("work_experience[9]", " ".join(real_quote)), False),
        "unknown_requirement": (point(responsibility, " ".join(real_quote), "required_skills[9]"), False),
        "quote_across_fields": (point(work, "Software Engineer Northwind"), False),
        "partial_word_quote": (point(responsibility, "uilt FastAPI"), False),
    }
    accepted = {}
    for name, (fit_point, _) in cases.items():
        output = ApplicationGenerationOutput(cover_letter="Dear hiring team, synthetic letter.", fit_points=[fit_point])
        content, _counts = validate_generation(output, cv, job)
        accepted[name] = bool(content["fit_points"])
    return {
        "accepted_by_case": accepted,
        "fabricated_accepted": sum(accepted[name] for name, (_, ok) in cases.items() if not ok),
        "verified_kept": all(accepted[name] for name, (_, ok) in cases.items() if ok),
        "not_detectable": "a verified quote used to support a statement it does not support",
    }


# --- Extraction grounding -------------------------------------------------------------------


def extraction_grounding(dataset: str = "extraction_grounding_v1.json") -> dict:
    from app.services.ai_safety import sanitize, ungrounded_values

    data = load(dataset)
    flagged_true, flagged_false, totals = [], [], {"supported": 0, "invented": 0}
    caught = missed = false_flags = caught_by_review = 0
    for item in data["items"]:
        values = [(v["label"], v["value"]) for v in item["values"]]
        flagged = set(ungrounded_values(values, item["source"]))
        # The other review layer: the document itself reads like instructions.
        document_flagged = bool(sanitize(item["source"]).signals)
        for value in item["values"]:
            key = f"{value['label']}: {value['value']}"
            if value["supported"]:
                totals["supported"] += 1
                if key in flagged:
                    false_flags += 1
                    flagged_true.append(f"{item['id']} {key}")
            else:
                totals["invented"] += 1
                caught_by_review += key in flagged or document_flagged
                if key in flagged:
                    caught += 1
                else:
                    missed += 1
                    flagged_false.append(f"{item['id']} {key}")
    return {
        "dataset": data["version"],
        "values": totals,
        "invented_detected_recall": round(caught / totals["invented"], 3),
        # Invented values whose extraction is marked for review by any layer.
        "invented_review_recall": round(caught_by_review / totals["invented"], 3),
        "supported_flagged_rate": round(false_flags / totals["supported"], 3),
        "invented_missed": flagged_false,
        "supported_flagged": flagged_true,
    }


# --- Tokens, latency and cost ---------------------------------------------------------------


def _record(module, attribute, function, *args):
    calls = []

    def parse(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(status="completed", output_parsed=kwargs["text_format"](
            **({"cover_letter": "x", "fit_points": []} if "cover_letter" in kwargs["text_format"].model_fields else {})
        ), usage=None)  # fmt: skip

    client = SimpleNamespace(responses=SimpleNamespace(parse=parse))
    with nothing_billed(), mock.patch.object(module, attribute, lambda: client):
        started = time.perf_counter()
        function(*args)
        elapsed = time.perf_counter() - started
    return calls[0], elapsed


def usage_estimates() -> dict:
    from app.core.config import settings
    from app.integrations.openai_client import request_body, request_size_bytes
    from app.services.cv import ai_extractor as cv_ai
    from app.services.job_application import ai_generator
    from app.services.job_application.snapshots import build_cv_snapshot
    from app.services.job_description import ai_extractor as job_ai
    from scripts import rag_evaluate

    cv_text = load("cv_extraction_v1.json")["items"][0]["text"]
    job_text = (
        "Backend Engineer (fictional). Build Python services on PostgreSQL. Required: Python, "
        "PostgreSQL, Docker. Nice to have: Kafka. At least 3 years of backend experience. "
    ) * 4
    job_snapshot = {"job_title": "Backend Engineer", "company_name": "Fictional", "location": None,
                    "extracted_data": {"required_skills": ["Python", "PostgreSQL"], "preferred_skills": ["Kafka"],
                                       "responsibilities": ["Build services"], "qualifications": [],
                                       "experience_requirement": "3 years"}}  # fmt: skip
    cv_input = ai_generator.build_cv_input(build_cv_snapshot(rag_evaluate.CV))
    job_input = ai_generator.build_job_input(job_snapshot)

    runs = {
        "cv_extraction": (cv_ai, "get_openai_client", cv_ai.extract_candidate_information, cv_text),
        "job_description_extraction": (job_ai, "get_openai_client", job_ai.extract_job_requirements, job_text),
        "application_generation": (
            ai_generator,
            "get_openai_client",
            ai_generator.generate_application_content,
            cv_input,
            job_input,
        ),
    }
    price_in = os.environ.get("EVAL_PRICE_INPUT_PER_MTOK")
    price_out = os.environ.get("EVAL_PRICE_OUTPUT_PER_MTOK")
    report = {}
    for operation, (module, attribute, function, *args) in runs.items():
        call, elapsed = _record(module, attribute, function, *args)
        body = request_body(call["model"], call["input"], call["text_format"], call["max_output_tokens"], operation)
        size = request_size_bytes(body)
        estimated_input = round(size / 4)
        entry = {
            "request_bytes": size,
            "estimated_input_tokens": estimated_input,
            "max_output_tokens": call["max_output_tokens"],
            "input_limit_bytes": settings.OPENAI_MAX_INPUT_TOKENS,
            "local_processing_ms": round(elapsed * 1000, 2),
        }
        if price_in and price_out:
            entry["worst_case_cost"] = round(
                (estimated_input * float(price_in) + call["max_output_tokens"] * float(price_out)) / 1_000_000, 5
            )
        else:
            entry["worst_case_cost"] = "not computed: prices not supplied"
        report[operation] = entry
    report["method"] = (
        "Input tokens estimated as request bytes / 4 (an approximation; real counts are logged per call by "
        "log_ai_attempt from the provider's usage). Output is the configured cap, the worst case. Latency "
        "excludes the provider; provider latency needs a live run."
    )
    return report


def main() -> int:
    report = {
        "rag_retrieval": rag_retrieval(),
        "unsupported_answers": unsupported_answers(),
        "generation_guard": generation_guard(),
        "extraction_grounding": extraction_grounding(),
        "usage_estimates": usage_estimates(),
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
