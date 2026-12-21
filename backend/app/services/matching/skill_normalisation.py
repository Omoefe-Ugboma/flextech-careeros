"""F-1: deterministic skill normalisation for matching.

Extracted skill text is kept exactly as written (job and CV records are
never changed). This module only derives a canonical key used to compare
skills, so "SQL", "Strong SQL." and "Advanced SQL" all match "sql".

Rules, in order (see docs/phase-4.1/F-1-skill-normalisation-proposal.md):
1. trim, collapse whitespace, drop trailing punctuation;
2. compare in lower case;
3. whole-text aliases first (so "Git/GitHub" stays one skill);
4. lift out "N+ years of ..." and proficiency qualifiers;
5. split stated alternatives ("X or Y", "X / Y", "X (Y or Z)");
6. map aliases; unknown terms keep their cleaned text: nothing is guessed
   or broadened.

No AI call, no I/O: a pure function, safe to run on every request.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

NORMALISER_VERSION = 1

SKILL_ALIASES = {
    # Databases
    "postgres": "postgresql",
    "postgresql": "postgresql",
    "postgre sql": "postgresql",
    "ms sql": "sql server",
    "mssql": "sql server",
    "microsoft sql server": "sql server",
    # JavaScript and frameworks
    "js": "javascript",
    "ts": "typescript",
    "reactjs": "react",
    "react.js": "react",
    "react js": "react",
    "nodejs": "node.js",
    "node js": "node.js",
    "node": "node.js",
    "vuejs": "vue",
    "vue.js": "vue",
    # Version control
    "git/github": "git",
    "git and github": "git",
    "git & github": "git",
    # Cloud and tools
    "k8s": "kubernetes",
    "amazon web services": "aws",
    "gcp": "google cloud",
    "google cloud platform": "google cloud",
    "ms excel": "excel",
    "microsoft excel": "excel",
    "powerbi": "power bi",
    "microsoft power bi": "power bi",
    # Practices
    "ci/cd": "ci/cd",
    "rest": "rest apis",
    "rest api": "rest apis",
    "restful apis": "rest apis",
    "restful api": "rest apis",
    "communication": "communication",
    "communication skills": "communication",
}

# Words that describe a level, not a skill. Matched as whole leading words.
QUALIFIERS = (
    "working knowledge of",
    "hands-on experience with",
    "hands-on experience in",
    "experience with",
    "experience in",
    "experience of",
    "familiarity with",
    "knowledge of",
    "proficiency in",
    "proficiency with",
    "proficient in",
    "proficient with",
    "expertise in",
    "excellent",
    "advanced",
    "strong",
    "good",
    "expert",
    "proven",
    "basic",
)

# Trailing words that only describe the skill ("communication skills").
TRAILING_NOISE = ("skills", "skill", "experience", "knowledge")

_YEARS = re.compile(
    r"^(?:at least\s+|minimum of\s+|min\.?\s+)?(\d{1,2})\s*\+?\s*(?:years?|yrs?)"
    r"(?:'|’)?\s*(?:of\s+)?(?:experience\s+)?(?:with\s+|in\s+|using\s+)?",
)
_SPACE = re.compile(r"\s+")
_TRAILING_PUNCT = re.compile(r"[\s.,;:!?]+$")
_BRACKETS = re.compile(r"^(.*?)\s*\((.*)\)\s*$")
_ALTERNATIVE_SPLIT = re.compile(r"\s+or\s+|\s*/\s*|\s*,\s*")
# A stated alternative that names a kind of tool, not a specific skill.
_GENERIC_ALTERNATIVE = re.compile(r"^(?:a\s+|an\s+|any\s+)?(?:similar|other|equivalent|comparable)\b")


@dataclass(frozen=True)
class NormalisedSkill:
    raw: str
    canonical: str
    qualifier: str | None = None
    years: int | None = None
    alternatives: tuple[str, ...] = field(default_factory=tuple)
    normaliser_version: int = NORMALISER_VERSION

    @property
    def keys(self) -> frozenset[str]:
        """Every canonical key that satisfies this skill."""
        return frozenset(k for k in (self.canonical, *self.alternatives) if k)


def _clean(text: str) -> str:
    return _TRAILING_PUNCT.sub("", _SPACE.sub(" ", text).strip())


def _strip_qualifiers(text: str) -> tuple[str, str | None]:
    found = None
    changed = True
    while changed:
        changed = False
        for qualifier in QUALIFIERS:
            rest = text[len(qualifier) :]
            if text.startswith(qualifier) and rest[:1] in (" ", ","):
                found = found or qualifier
                text = rest.lstrip(" ,")
                changed = True
    return text, found


def _strip_trailing_noise(text: str) -> str:
    for word in TRAILING_NOISE:
        if text.endswith(" " + word):
            return text[: -len(word) - 1].strip()
    return text


def _canonical_term(text: str) -> str:
    text = _clean(text)
    if not text:
        return ""
    if text in SKILL_ALIASES:
        return SKILL_ALIASES[text]
    text, _ = _strip_qualifiers(text)
    text = _strip_trailing_noise(text)
    return SKILL_ALIASES.get(text, text)


def normalise_skill(raw: object) -> NormalisedSkill:
    """Derive the matching key for one extracted skill. Never raises."""
    if not isinstance(raw, str):
        return NormalisedSkill(raw="", canonical="")
    original = raw
    text = _clean(raw).lower()
    if not text:
        return NormalisedSkill(raw=original, canonical="")

    # 3. A whole-text alias wins before any splitting ("git/github").
    if text in SKILL_ALIASES:
        return NormalisedSkill(raw=original, canonical=SKILL_ALIASES[text])

    # 4. Years, then qualifiers.
    years = None
    match = _YEARS.match(text)
    if match:
        years = int(match.group(1))
        text = text[match.end() :].strip()
    text, qualifier = _strip_qualifiers(text)

    # 5. Alternatives: "sql (postgresql or mysql)", "power bi or a similar bi tool".
    alternatives: list[str] = []
    bracket = _BRACKETS.match(text)
    if bracket and bracket.group(1):
        text = bracket.group(1)
        alternatives.extend(_ALTERNATIVE_SPLIT.split(bracket.group(2)))
    parts = _ALTERNATIVE_SPLIT.split(text) if text not in SKILL_ALIASES else [text]
    head, rest = parts[0], parts[1:]
    alternatives = rest + alternatives

    canonical = _canonical_term(head)
    keys: list[str] = []
    for alternative in alternatives:
        alternative = _clean(alternative)
        if not alternative or _GENERIC_ALTERNATIVE.match(alternative):
            continue  # stated, not expanded: "a similar BI tool" is not a skill
        key = _canonical_term(alternative)
        if key and key != canonical and key not in keys:
            keys.append(key)

    if not canonical and keys:
        canonical, keys = keys[0], keys[1:]
    return NormalisedSkill(
        raw=original,
        canonical=canonical,
        qualifier=qualifier,
        years=years,
        alternatives=tuple(keys),
    )
