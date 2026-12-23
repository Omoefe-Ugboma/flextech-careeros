"""Production entry point: the API plus the built frontend, one origin.

    uvicorn app.serve:app

Serving both from one address keeps the refresh cookie first-party
(SameSite=Lax, path /api/v1/auth) and needs no cross-origin requests.
The API itself is unchanged (app.main); this module only adds static
files and the single-page-app fallback after every API route, so an
API path is never answered with the frontend.

FRONTEND_DIST_DIR names the built frontend (vite build output). When it
is unset or missing, this module serves the API alone.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse

from app.main import app

# Paths the frontend must never answer: the API, its docs and schema.
API_PREFIXES = ("api/", "docs", "redoc", "openapi.json")


def _frontend_dir() -> Path | None:
    configured = os.environ.get("FRONTEND_DIST_DIR", "").strip()
    if not configured:
        return None
    path = Path(configured).resolve()
    return path if (path / "index.html").is_file() else None


FRONTEND_DIR = _frontend_dir()


if FRONTEND_DIR is not None:
    INDEX = FRONTEND_DIR / "index.html"

    # app.main answers "/" with a JSON welcome for API-only use; here the
    # frontend's home page takes its place. /health stays for checks.
    app.router.routes[:] = [
        route
        for route in app.router.routes
        if not (getattr(route, "path", None) == "/" and "GET" in (getattr(route, "methods", None) or ()))
    ]

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        if path.startswith(API_PREFIXES):
            raise HTTPException(status_code=404, detail="Not found.")
        if path:
            try:
                candidate = (FRONTEND_DIR / path).resolve()
                # Only files inside the build directory; never traverse out.
                found = candidate.is_relative_to(FRONTEND_DIR) and candidate.is_file()
            except (OSError, ValueError):  # a name no file can have: too long, or with a NUL
                raise HTTPException(status_code=404, detail="Not found.")
            if found:
                cache = "public, max-age=31536000, immutable" if candidate.parent.name == "assets" else "no-cache"
                return FileResponse(candidate, headers={"Cache-Control": cache})
            # A missing build file (an old bundle after a deploy) is a 404,
            # never the HTML shell served as JavaScript or CSS.
            if path.startswith("assets/"):
                raise HTTPException(status_code=404, detail="Not found.")
        # Client-side routes (/jobs, /applications/3, ...) get the app shell.
        return FileResponse(INDEX, headers={"Cache-Control": "no-cache"})
