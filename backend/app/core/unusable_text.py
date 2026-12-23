"""Refuses JSON text that cannot be stored or sent back: a NUL character
or half of a surrogate pair. PostgreSQL refuses a NUL, and broken Unicode
could be saved in a JSON column and then break every reading of it."""

import re

from fastapi import HTTPException, Request

_UNUSABLE = re.compile("[\x00\ud800-\udfff]")


async def refuse_unusable_text(request: Request) -> None:
    """For the whole application. FastAPI has already read the body, so
    this waits for nothing; anything that is not JSON is left to it."""
    if "json" not in request.headers.get("content-type", ""):
        return
    try:
        waiting = [await request.json()]
    except (ValueError, RecursionError):
        return
    while waiting:
        value = waiting.pop()
        if isinstance(value, dict):
            waiting += [*value, *value.values()]
        elif isinstance(value, list):
            waiting += value
        elif isinstance(value, str) and _UNUSABLE.search(value):
            raise HTTPException(status_code=422, detail="The text contains a character that cannot be used.")
