"""Security headers, production API docs and safe access logging."""

import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

from app.core.request_context import RequestContextMiddleware
from app.core.security_headers import BASE_HEADERS, HSTS, SecurityHeadersMiddleware

BACKEND = Path(__file__).resolve().parents[1]
REPOSITORY = BACKEND.parent


def make_client(https):
    app = FastAPI()

    @app.get("/plain")
    def plain():
        return {"ok": True}

    @app.get("/own-policy")
    def own_policy():
        return PlainTextResponse("x", headers={"Referrer-Policy": "same-origin"})

    @app.get("/boom")
    def boom():
        raise RuntimeError("synthetic")

    # As in app.main: the request-context middleware turns an unhandled
    # error into a 500 inside the security headers middleware.
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(SecurityHeadersMiddleware, https=https)
    return TestClient(app, raise_server_exceptions=False)


def test_every_response_carries_the_security_headers(client):
    for response in (client.get("/health"), client.get("/api/v1/does-not-exist"), client.get("/api/v1/auth/me")):
        for name, value in BASE_HEADERS.items():
            assert response.headers.get(name) == value, (response.url, name)
    csp = BASE_HEADERS["content-security-policy"]
    assert "frame-ancestors 'none'" in csp and "script-src 'self'" in csp
    assert "unsafe-eval" not in csp and "script-src 'self' 'unsafe-inline'" not in csp


def test_hsts_only_on_https_deployments():
    assert make_client(https=True).get("/plain").headers["strict-transport-security"] == HSTS
    assert "strict-transport-security" not in make_client(https=False).get("/plain").headers


def test_a_routes_own_header_is_kept_and_errors_are_covered():
    client = make_client(https=False)
    assert client.get("/own-policy").headers["referrer-policy"] == "same-origin"
    assert client.get("/own-policy").headers["x-frame-options"] == "DENY"
    error = client.get("/boom")
    assert error.status_code == 500 and error.headers["x-content-type-options"] == "nosniff"


def test_cv_download_keeps_its_own_headers_without_duplicates(client, test_db, authenticated_client, monkeypatch, tmp_path):
    import app.api.candidates as candidates_api
    from test_job_applications import make_candidate, make_cv

    monkeypatch.setattr(candidates_api, "CV_STORAGE_DIR", tmp_path)
    stored = tmp_path / "synthetic-cv.pdf"
    stored.write_bytes(b"%PDF-1.4 synthetic")
    user, headers = authenticated_client(email="download@example.com")
    cv = make_cv(test_db, make_candidate(test_db, user.id))
    cv.file_path, cv.original_filename, cv.file_type = str(stored), "My CV.pdf", "pdf"
    test_db.commit()

    response = client.get(f"/api/v1/candidates/me/cvs/{cv.id}/download", headers=headers)

    assert response.status_code == 200
    assert response.content == b"%PDF-1.4 synthetic"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"].startswith("attachment")
    assert response.headers.get_list("x-content-type-options") == ["nosniff"]
    assert response.headers["content-security-policy"] == BASE_HEADERS["content-security-policy"]


def test_production_does_not_publish_api_docs():
    checks = textwrap.dedent('''
        import json
        from fastapi.testclient import TestClient
        from app.main import app
        client = TestClient(app)
        print(json.dumps({p: client.get(p).status_code for p in ["/docs", "/redoc", "/openapi.json", "/health"]}))
    ''')
    env = {**os.environ, "APP_ENV": "production", "COOKIE_SECURE": "true", "PYTHONPATH": str(BACKEND)}
    result = subprocess.run([sys.executable, "-c", checks], cwd=BACKEND, env=env,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]
    statuses = result.stdout.strip().splitlines()[-1]
    assert statuses == '{"/docs": 404, "/redoc": 404, "/openapi.json": 404, "/health": 200}'


def test_deployed_server_writes_no_uvicorn_access_log():
    """Uvicorn's access log would write reset and verification tokens
    (they travel in the URL's query string) to the production logs."""
    dockerfile = (REPOSITORY / "Dockerfile").read_text(encoding="utf-8")
    [command] = re.findall(r'^CMD \[(.*)\]$', dockerfile, flags=re.MULTILINE)
    assert '"uvicorn"' in command and '"--no-access-log"' in command
