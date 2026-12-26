"""
Email addresses and phone numbers written in free text.

One set of rules, used twice:

* masking the AI's copy of the CV (app.services.job_application.ai_generator);
* rejecting generated content that contains contact details
  (app.services.job_application.evidence).

Phone detection is a heuristic, not a guarantee. Three shapes count,
each with at least MIN_PHONE_DIGITS digits and neither a date nor a date
range:

* a run of digits with optional +, spaces, dots, any dashes and brackets,
  unless it is a quantity written with space-separated thousands
  ("1 000 000 users");
* a number with slashes, if it starts with + or an area code with 0
  ("030/123456"), or is a Mauritian mobile number ("5777/1234");
* any such run, slashes and underscores included, straight after a word
  like "Tel", "Mobile" or "WhatsApp".

Not detected (tests/test_contact_masking.py lists them): numbers in words
or with commas, letters joined to the digits, short numbers, and, without
a label, "612 345 678" (written like a quantity) or "212/3456" (written
like a ratio). Masked although not a phone number: other long numbers,
such as an identity number, "1500000", an IP address or "2019-01 - 2021-12".

Email addresses need the usual form (name@domain.tld, accents allowed);
"name [at] example.com" is not detected. Nothing here looks for names,
places, links or other identifying text.

Pure functions; nothing here logs.
"""

import re


EMAIL_MASK = "[email removed]"
PHONE_MASK = "[phone removed]"

# Starting only at the start of a word keeps long text fast.
EMAIL_PATTERN = re.compile(r"(?<![\w.%+'-])[\w.%+'-]+@[\w.-]+\.[^\W\d_]{2,}")

# Spaces, dots, brackets, every kind of dash, and invisible characters.
_SEPARATORS = r"\s().\-\u2010-\u2015\u2212\u200b-\u200d\u2060\ufeff"

PHONE_CANDIDATE = re.compile(rf"(?<![\w@])\+?\(?\d[\d{_SEPARATORS}]{{5,}}\d(?!\w)")
SLASHED_PHONE = re.compile(
    rf"(?<![\w@/])(?<!\d\s)(?:\+\d[\d{_SEPARATORS}/]{{5,}}\d|\(?0\d{{1,4}}\)?\s?/\s?\d[\d ]{{3,}}\d|5\d{{3}}\s?/\s?\d{{4}})(?![\w/])"
)
LABELLED_PHONE = re.compile(
    r"(?<![^\W_])((?:telephone|tel|phone|mobile|mob|cell|gsm|whatsapp|fax)(?:\s?(?:number|no))?[^\w+(]{0,6})"
    rf"(\+?\(?\d[\d{_SEPARATORS}/_]{{5,}}\d)(?!\d)",
    re.IGNORECASE,
)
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
    stripped = candidate.strip(" .-–()+")
    return (
        sum(character.isdigit() for character in candidate) >= MIN_PHONE_DIGITS
        and not _is_date_or_range(stripped)
        and not _is_grouped_quantity(candidate, stripped)
    )


def mask_contact_details(text: str) -> str:
    """Replace email addresses and phone numbers with fixed markers."""

    return _mask_phones(EMAIL_PATTERN.sub(EMAIL_MASK, text))


def _mask_phones(text: str) -> str:
    def labelled(match: re.Match) -> str:
        label, number = match.groups()
        # "Tel: 612 345 678" is a number; "mobile 1 000 000 users" is not.
        found = _is_phone("+" + number) if ":" in label else _is_phone(number)
        return label + PHONE_MASK if found else match.group(0)

    text = LABELLED_PHONE.sub(labelled, text)
    for pattern in (SLASHED_PHONE, PHONE_CANDIDATE):
        text = pattern.sub(lambda match: PHONE_MASK if _is_phone(match.group(0)) else match.group(0), text)
    return text


def contains_email(text: str) -> bool:
    return EMAIL_PATTERN.search(text) is not None


def contains_phone(text: str) -> bool:
    return _mask_phones(text) != text
