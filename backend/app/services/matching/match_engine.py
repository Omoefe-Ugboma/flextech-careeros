
import re

from app.services.matching.skill_matcher import (
    build_complete_skill_match_result,
)

from app.services.matching.qualification_matcher import (
    assess_qualification,
)

from app.services.matching.qualification_parser import (
    extract_academic_level,
    extract_academic_field,
)

from app.services.matching.experience_matcher import (
    assess_experience,
)


def build_qualification_match_result(
    approved_cv: dict,
    qualifications: list[str],
) -> dict:

    if not qualifications:
        return {
            "status": "not_required",
            "reason": "No academic qualification requirement specified",
            "requirements": [],
        }

    results = []

    for requirement in qualifications:
        normalized_requirement = requirement.lower()

        required_level = extract_academic_level(requirement)
        required_field = extract_academic_field(requirement)

        has_equivalent_experience = bool(
            re.search(
                r"\bequivalent\s+(?:(?:practical|professional|relevant)\s+)?experience\b",
                normalized_requirement,
            )
        )

        if (
            required_level is None
            and "degree in" in normalized_requirement
        ):
            required_level = "bachelor"

        if required_level is None:
            results.append({
                "requirement": requirement,
                "status": "unknown",
                "reason": "Academic qualification level could not be identified",
                "requirements": [],
                "related_evidence": [],
            })
            continue

        academic_assessment = assess_qualification(
            education=approved_cv.get("education", []),
            required_level=required_level,
            required_field=required_field,
        )

        if has_equivalent_experience:
            results.append({
                "requirement": requirement,
                "academic_requirement": {
                    "status": academic_assessment["status"],
                    "required_level": required_level,
                    "required_field": required_field,
                    "reason": academic_assessment["reason"],
                    "evidence": academic_assessment["evidence"],
                    "related_evidence": academic_assessment["related_evidence"],
                },
                "equivalent_experience": {
                    "status": "unknown",
                    "reason": (
                        "The vacancy permits equivalent practical experience, "
                        "but does not define a measurable experience threshold "
                        "or assessment criteria"
                    ),
                },
            })
        else:
            results.append({
                "requirement": requirement,
                "required_level": required_level,
                "required_field": required_field,
                **academic_assessment,
            })

    requirement_statuses = []

    for result in results:
        if "academic_requirement" in result:
            academic_status = result["academic_requirement"]["status"]
            experience_status = result["equivalent_experience"]["status"]

            if (
                academic_status == "met"
                or experience_status == "met"
            ):
                requirement_statuses.append("met")

            elif (
                academic_status == "not_met"
                and experience_status == "not_met"
            ):
                requirement_statuses.append("not_met")

            else:
                requirement_statuses.append("unknown")

        else:
            requirement_statuses.append(result["status"])

    if all(status in ("met", "not_required") for status in requirement_statuses):
        overall_status = "met"
    elif "not_met" in requirement_statuses:
        overall_status = "not_met"
    else:
        overall_status = "unknown"

    return {
        "status": overall_status,
        "requirements": results,
    }


def build_complete_match_result(
    approved_cv: dict,
    job_data: dict,
) -> dict:

    skill_results = build_complete_skill_match_result(
        approved_cv=approved_cv,
        required_skills=job_data.get("required_skills", []),
        preferred_skills=job_data.get("preferred_skills", []),
    )

    qualification_results = build_qualification_match_result(
        approved_cv=approved_cv,
        qualifications=job_data.get("qualifications", []),
    )

    experience_results = assess_experience(
        work_experience=approved_cv.get("work_experience", []),
        required_experience=job_data.get("experience_requirement"),
    )

    return {
        "skills": skill_results,
        "qualifications": qualification_results,
        "experience": experience_results,
    }
