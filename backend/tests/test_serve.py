"""app.serve: the API and the built frontend from one origin.

Run in a child process: app.serve changes the shared app object, which
must not leak into other tests.
"""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]

CHECKS = textwrap.dedent("""
    import json
    from fastapi.testclient import TestClient
    from app.serve import app
    client = TestClient(app)
    def get(path):
        r = client.get(path)
        return [r.status_code, r.headers.get("content-type", ""), r.text[:60], r.headers.get("cache-control")]
    print(json.dumps({p: get(p) for p in [
        "/", "/jobs", "/applications/3", "/assets/app.js", "/favicon.svg",
        "/health", "/api/v1/does-not-exist", "/api/v1/jobs", "/openapi.json",
        "/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt",
        "/assets/missing-old-bundle.js",
        "/%00", "/assets/%00", "/" + "a" * 300,
    ]}))
""")


def run_checks(tmp_path, dist):
    env = {**os.environ, "FRONTEND_DIST_DIR": str(dist) if dist else "", "PYTHONPATH": str(BACKEND)}
    result = subprocess.run(
        [sys.executable, "-c", CHECKS],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    return json.loads(result.stdout.strip().splitlines()[-1])


def build_dist(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>CareerOS shell</title>")
    (dist / "assets" / "app.js").write_text("console.log('app')")
    (dist / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("outside the build directory")
    return dist


def test_frontend_and_api_share_one_origin(tmp_path):
    r = run_checks(tmp_path, build_dist(tmp_path))
    for path in ("/", "/jobs", "/applications/3"):
        assert r[path][0] == 200 and "CareerOS shell" in r[path][2], path
        assert r[path][3] == "no-cache"
    assert r["/assets/app.js"][0] == 200 and "immutable" in r["/assets/app.js"][3]
    assert r["/favicon.svg"][0] == 200
    # A missing bundle is a 404, not the HTML shell served as JavaScript.
    assert r["/assets/missing-old-bundle.js"][0] == 404
    assert r["/health"][:2] == [200, "application/json"]
    assert r["/openapi.json"][0] == 200 and "application/json" in r["/openapi.json"][1]
    # Unknown API paths stay JSON 404s; protected API paths still need sign-in.
    assert r["/api/v1/does-not-exist"][0] == 404 and "json" in r["/api/v1/does-not-exist"][1]
    assert r["/api/v1/jobs"][0] == 401


def test_never_serves_files_outside_the_build(tmp_path):
    r = run_checks(tmp_path, build_dist(tmp_path))
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"):
        assert "outside the build" not in r[path][2], path


def test_api_only_when_no_frontend_is_configured(tmp_path):
    r = run_checks(tmp_path, None)
    assert r["/"][0] == 200 and "running" in r["/"][2]
    assert r["/jobs"][0] == 404


def test_a_name_no_file_can_have_is_not_a_server_error(tmp_path):
    """Anyone can ask for these, and a server error raises an alert."""
    r = run_checks(tmp_path, build_dist(tmp_path))
    assert r["/%00"][0] == r["/assets/%00"][0] == 404
    assert r["/" + "a" * 300][0] in (200, 404)  # Windows: no such file; Linux: refused as too long
