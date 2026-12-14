"""
Candidate review of application content (Phase 1, milestone 3).

The review screen shows each fit-point statement beside its evidence,
so the candidate can judge whether the evidence really supports it
(the evidence checks prove only that each quote is in the cited CV
entry, not that it is relevant).

build_evidence_sources gives the client the CV entries that the
content cites, and nothing else: never the whole CV snapshot. Entries
come from evidence.iter_cv_items, the same allowlisted items the AI
saw and the quotes were checked against, so the full name, contact
details and locations are never included.

Pure functions: no database, no AI, no logging of content.
"""

import re
from typing import Any

from app.services.job_application.evidence import iter_cv_items


# "work_experience[0].responsibilities[1]" -> parent "work_experience[0]"
RESPONSIBILITY_LABEL = re.compile(r"^(work_experience\[\d+\])\.responsibilities\[\d+\]$")


def _cited_source_ids(content: dict[str, Any] | None) -> list[str]:
    """Source IDs cited by the content's fit points, in order of first
    citation. Tolerates malformed content: a read must never fail, so
    anything that is not the expected dict or list is skipped."""

    if not isinstance(content, dict):
        return []

    fit_points = content.get("fit_points")
    if not isinstance(fit_points, list):
        return []

    cited: list[str] = []

    for fit_point in fit_points:
        if not isinstance(fit_point, dict):
            continue

        evidence_list = fit_point.get("evidence")
        if not isinstance(evidence_list, list):
            continue

        for evidence in evidence_list:
            if not isinstance(evidence, dict):
                continue

            source_id = evidence.get("source_id")
            if isinstance(source_id, str) and source_id not in cited:
                cited.append(source_id)

    return cited


def _section(source_id: str) -> str:
    return source_id.split("[", 1)[0]


def build_evidence_sources(
    content: dict[str, Any] | None,
    cv_snapshot: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """
    Return ``{source_id: {"section", "fields", "parent"}}`` for every CV
    item cited in ``content``.

    ``fields`` are the item's quotable fields. ``parent`` gives a
    responsibility the job it belongs to (that entry's fields), and is
    None otherwise. A cited ID that is not in the snapshot is left
    out. A malformed snapshot gives no sources rather than a failed
    read.
    """

    cited = _cited_source_ids(content)

    if not cited or not isinstance(cv_snapshot, dict):
        return {}

    try:
        items = dict(iter_cv_items(cv_snapshot))
    except (TypeError, AttributeError):
        # A section of the wrong type (for example an integer where a
        # list is expected). iter_cv_items is shared with generation
        # and is left unchanged; a read must still succeed.
        return {}

    sources: dict[str, dict[str, Any]] = {}

    for source_id in cited:
        fields = items.get(source_id)

        if fields is None:
            continue

        parent = None
        match = RESPONSIBILITY_LABEL.match(source_id)
        if match:
            parent = items.get(match.group(1))

        sources[source_id] = {
            "section": _section(source_id),
            "fields": dict(fields),
            "parent": dict(parent) if parent is not None else None,
        }

    return sources
