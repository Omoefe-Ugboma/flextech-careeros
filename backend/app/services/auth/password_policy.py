"""Rules for a NEW password, beyond the 12-128 character length the
request schemas enforce (Phase 2).

Following current guidance (NIST SP 800-63B, OWASP): no composition
rules such as "one capital and one symbol". Instead, refuse passwords
that are commonly used or easy to guess. Only new passwords are checked
(registration, reset, change); existing passwords keep working.

Refused:
* a well-known password, or one that is a common word or keyboard
  pattern with only digits and symbols added ("Password2024!");
* one character repeated, or a straight run ("123456789012",
  "abcdefghijkl");
* the account's email address, or its part before the @, as most of
  the password;
* the product's own name with only digits and symbols added.
"""

import re

PASSWORD_TOO_COMMON = (
    "This password is too common or too easy to guess. Choose a longer phrase of several unrelated words."
)
PASSWORD_CONTAINS_EMAIL = "Your password must not be based on your email address."

# Words and patterns that, with only digits and symbols around them,
# make a weak password. Compared after lower-casing and removing digits,
# symbols and spaces.
_WEAK_CORES = frozenset(
    """
    password passw0rd pass passwd secret letmein welcome welcomeback admin administrator
    login qwerty qwertyuiop qwertyuiopasdfghjkl asdfghjkl zxcvbnm qwertz azerty
    iloveyou trustno monkey dragon football baseball soccer princess sunshine
    master superman batman shadow starwars pokemon whatever freedom abc abcdef
    changeme default guest test testing user username hello hellothere
    careeros flextech career careers job jobs jobseeker recruiter company
    london summer winter spring autumn
    """.split()
)

# Well-known passwords of 12 or more characters (shorter ones are
# already refused by the length rule). Compared lower-cased.
_COMMON_PASSWORDS = frozenset(
    """
    123456789012 1234567890123 12345678901234 123456789123 1234567891011
    111111111111 000000000000 qwertyuiopas qwerty123456 1q2w3e4r5t6y
    1qaz2wsx3edc qazwsxedcrfv zaq12wsxcde3 passwordpassword
    iloveyou1234 letmeinplease correcthorsebatterystaple
    """.split()
)

_KEYBOARD_ROWS = ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm", "abcdefghijklmnopqrstuvwxyz")


def _is_run(text: str) -> bool:
    """One repeated character, or a forward or backward run along a
    keyboard row or the alphabet (wrapping allowed)."""
    if len(set(text)) == 1:
        return True
    for row in _KEYBOARD_ROWS:
        doubled = row + row
        if text in doubled or text[::-1] in doubled:
            return True
    return False


_LEET = str.maketrans({"@": "a", "4": "a", "3": "e", "1": "i", "!": "i", "0": "o", "$": "s", "5": "s", "7": "t"})


def _letter_cores(lowered: str) -> set[str]:
    """The letters a password is built on, read two ways: its letters
    only; and, after removing leading and trailing digits and symbols,
    with look-alike characters mapped back to letters ("p@ssw0rd!2024"
    -> "password"). Empty readings are dropped: a password of digits
    and symbols only is judged by the run and common-password checks."""
    letters_only = re.sub(r"[^a-z]", "", lowered)
    middle = re.sub(r"^[^a-z]+|[^a-z]+$", "", lowered)
    unleeted = re.sub(r"[^a-z]", "", middle.translate(_LEET))
    return {core for core in (letters_only, unleeted) if core}


def password_problem(password: str, email: str | None = None) -> str | None:
    """Why this new password is refused, or None if it is acceptable."""
    lowered = password.lower()
    if lowered in _COMMON_PASSWORDS or _is_run(lowered):
        return PASSWORD_TOO_COMMON

    for core in _letter_cores(lowered):
        if core in _COMMON_PASSWORDS or core in _WEAK_CORES:
            return PASSWORD_TOO_COMMON
        if len(core) >= 3 and _is_run(core):
            return PASSWORD_TOO_COMMON
        # A weak word repeated ("passwordpassword1").
        for word in _WEAK_CORES:
            if len(word) >= 4 and len(core) > len(word) and core == word * (len(core) // len(word)):
                return PASSWORD_TOO_COMMON

    if email:
        address = email.strip().lower()
        local = address.split("@", 1)[0]
        letters_digits = re.sub(r"[^a-z0-9]", "", lowered)
        local_core = re.sub(r"[^a-z0-9]", "", local)
        if address in lowered or (
            len(local_core) >= 4 and local_core in letters_digits and len(local_core) * 2 >= len(letters_digits)
        ):
            return PASSWORD_CONTAINS_EMAIL

    return None
