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


def record_overlap(file_path, max_pages, max_chars):
    """Answers "alone", or "overlap" if another process is in here too."""
    import os

    marker = file_path + ".busy"
    try:
        os.close(os.open(marker, os.O_CREAT | os.O_EXCL))
    except FileExistsError:
        return "overlap"
    time.sleep(0.5)
    os.remove(marker)
    return "alone"


def fail_with_message(file_path, max_pages, max_chars):
    raise RuntimeError("cannot parse P41-PARSE-MARKER-71ab")


# Attempts to get round the limits (Linux; test_cv_parse_memory.py).


def current_limits(file_path, max_pages, max_chars):
    import resource

    return f"{resource.getrlimit(resource.RLIMIT_AS)} {resource.getrlimit(resource.RLIMIT_NPROC)}"


def allocate(megabytes, max_pages, max_chars):
    return f"allocated {len(bytearray(int(megabytes) * 1024 * 1024))}"


def _attempt(action):
    try:
        action()
    except Exception as exc:
        return type(exc).__name__
    return "SUCCEEDED"


def raise_limits(file_path, max_pages, max_chars):
    import resource

    unlimited = (resource.RLIM_INFINITY, resource.RLIM_INFINITY)
    return " ".join(
        _attempt(lambda which=which: resource.setrlimit(which, unlimited))
        for which in (resource.RLIMIT_AS, resource.RLIMIT_NPROC)
    )


def start_processes(file_path, max_pages, max_chars):
    import multiprocessing
    import os
    import subprocess
    import sys
    import threading

    def fork():
        if os.fork() == 0:
            os._exit(0)

    return " ".join(
        _attempt(action)
        for action in (
            fork,
            lambda: subprocess.run([sys.executable, "-c", ""], check=False),
            lambda: multiprocessing.get_context("spawn").Process(target=time.sleep, args=(0,)).start(),
            lambda: threading.Thread(target=time.sleep, args=(0,)).start(),
        )
    )


def ignore_sigterm(file_path, max_pages, max_chars):
    import signal

    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(60)
    return "never returned"
