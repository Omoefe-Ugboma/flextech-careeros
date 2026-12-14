"""
Email addresses and phone numbers written in free text.

One set of rules, used twice:

* masking the AI's copy of the CV (app.services.job_application.ai_generator);
* rejecting generated content that contains contact details
  (app.services.job_application.evidence).

Phone detection is a heuristic: a run of digits with optional +,
spaces, dots, dashes and brackets, with at least MIN_PHONE_DIGITS
digits, that is not a date or a date range, and not a quantity
written with space-separated thousands ("1 000 000 users"). Unusual
formats (for example 5777/1234), and a number written exactly like a
quantity without a leading + or 0 (for example "612 345 678"), are
not detected.

Pure functions; nothing here logs.
"""

import re


EMAIL_MASK = "[email removed]"
PHONE_MASK = "[phone removed]"

EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

PHONE_CANDIDATE = re.compile(r"(?<![\w@])\+?\(?\d[\d\s().\-–]{5,}\d(?!\w)")
MIN_PHONE_DIGITS = 7

# One date: 2021-03-15, 15.03.2021, 01.2019 or 2019 (also with / or -).
_DATE_PART = (
    r"(?:\d{4}[./-]\d{1,2}[./-]\d{1,2}"
    r"|\d{1,2}[./-]\d{1,2}[./-]\d{2,4}"
    r"|\d{1,2}[./-]\d{4}"
    r"|\d{4})"
)
# A date, or a range of two: "2019 - 2021", "01.2019 - 12.2021".
DATE_OR_RANGE = re.compile(rf"{_DATE_PART}(?:\s*[-–]\s*{_DATE_PART})?")


def _is_date_or_range(text: str) -> bool:
    if not DATE_OR_RANGE.fullmatch(text):
        return False

    # Every 4-digit group must be a plausible year and every shorter
    # group a plausible day or month, so "5555-0000" (a local phone
    # number) is not read as a year range.
    for group in re.findall(r"\d+", text):
        value = int(group)
        if len(group) == 4:
            if not 1900 <= value <= 2099:
                return False
        elif len(group) <= 2:
            if not 1 <= value <= 31:
                return False
    return True


# Thousands separated by spaces: "1 000 000", "1 250 000". A leading 0
# is not a quantity ("020 794 609" stays a phone number).
GROUPED_QUANTITY = re.compile(r"[1-9]\d{0,2}(?:[ \u00a0]\d{3})+")


def _is_grouped_quantity(candidate: str, stripped: str) -> bool:
    # A leading + marks a phone number ("+33 123 456 789").
    return "+" not in candidate and GROUPED_QUANTITY.fullmatch(stripped) is not None


def _is_phone(candidate: str) -> bool:
    stripped = candidate.strip(" .-–()")
    return (
        sum(character.isdigit() for character in candidate) >= MIN_PHONE_DIGITS
        and not _is_date_or_range(stripped)
        and not _is_grouped_quantity(candidate, stripped)
    )


def mask_contact_details(text: str) -> str:
    """Replace email addresses and phone numbers with fixed markers."""

    text = EMAIL_PATTERN.sub(EMAIL_MASK, text)
    return PHONE_CANDIDATE.sub(
        lambda match: PHONE_MASK if _is_phone(match.group(0)) else match.group(0),
        text,
    )


def contains_email(text: str) -> bool:
    return EMAIL_PATTERN.search(text) is not None


def contains_phone(text: str) -> bool:
    return any(_is_phone(match.group(0)) for match in PHONE_CANDIDATE.finditer(text))
