"""Functions run in the parser's child process by test_cv_parse_limits.py.

They live in an importable module (not the test file) because the
child process is started with "spawn" and imports its target by name.
"""

import time


def hang(file_path, max_pages, max_chars):
    time.sleep(60)
    return "never returned"


def crash(file_path, max_pages, max_chars):
    import os

    os._exit(3)


def slow_ok(file_path, max_pages, max_chars):
    time.sleep(0.5)
    return "slow but fine"


def fail_with_message(file_path, max_pages, max_chars):
    raise RuntimeError("cannot parse P41-PARSE-MARKER-71ab")
