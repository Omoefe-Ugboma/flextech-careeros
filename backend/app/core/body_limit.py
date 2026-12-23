"""Refuses request bodies larger than any page of the application sends.

The framework reads a whole body before it checks who is asking, so
without a limit one request decides how much memory the server uses.
Both the announced and the received size are checked: a request need not
announce its size, and is not trusted when it does.
"""

import logging
import re

from fastapi import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import build_error_body, code_for_status
from app.services.cv.file_service import MAX_FILE_SIZE

logger = logging.getLogger("app.errors")

MAX_BODY_BYTES = 1024 * 1024
# The CV itself, plus the form around it.
MAX_UPLOAD_BYTES = MAX_FILE_SIZE + 64 * 1024
_UPLOAD = re.compile(r"/api/v1/candidates/[^/]+/cv")
MESSAGE = "This request is too large."
UPLOAD_MESSAGE = "The file is too large. The maximum size is 5 MB."


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        upload = scope["method"] == "POST" and _UPLOAD.fullmatch(scope["path"]) is not None
        limit, message = (MAX_UPLOAD_BYTES, UPLOAD_MESSAGE) if upload else (MAX_BODY_BYTES, MESSAGE)

        announced = next((value for name, value in scope["headers"] if name == b"content-length"), b"")
        if announced.isdigit() and int(announced[:20]) > limit:
            logger.warning("Request refused: too large")
            request_id = scope.get("state", {}).get("request_id")
            # The rest of the body is not read, so the connection cannot be reused.
            refusal = JSONResponse(
                build_error_body(code_for_status(413), message, request_id), 413, headers={"Connection": "close"}
            )
            await refusal(scope, receive, send)
            return

        received = 0

        async def counted() -> Message:
            nonlocal received
            event = await receive()
            if event["type"] == "http.request":
                received += len(event.get("body", b""))
                if received > limit:
                    logger.warning("Request refused: too large")
                    # FastAPI passes its own HTTPException on unchanged.
                    raise HTTPException(status_code=413, detail=message, headers={"Connection": "close"})
            return event

        await self.app(scope, counted, send)
