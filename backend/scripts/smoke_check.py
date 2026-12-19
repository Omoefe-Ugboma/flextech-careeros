"""Post-deployment smoke check for a CareerOS deployment.

    python -m scripts.smoke_check https://careeros-demo.fly.dev

Read-only apart from one sign-in and sign-out of the synthetic demo
candidate. The demo password is read from the DEMO_PASSWORD environment
variable and never printed; without it the signed-in checks are skipped
(and reported as skipped, never as passed). No AI call is made and no
email is sent. Exit code 0 only if every check that ran passed.
"""

import os
import sys

import httpx

DEMO_EMAIL = "demo.candidate@example.com"
EXPECTED_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
}


def main(base: str) -> int:
    base = base.rstrip("/")
    results: list[tuple[str, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, "PASS" if ok else "FAIL"))
        print(f"{'PASS' if ok else 'FAIL'}  {name}{'  - ' + detail if detail else ''}")

    with httpx.Client(base_url=base, timeout=30, follow_redirects=False) as client:
        health = client.get("/health")
        check("backend health", health.status_code == 200 and health.json().get("status") == "healthy",
              str(health.status_code))

        if base.startswith("https://"):
            plain = httpx.get("http://" + base[len("https://"):] + "/health", timeout=30, follow_redirects=False)
            check("plain HTTP redirects to HTTPS", plain.status_code in (301, 302, 307, 308), str(plain.status_code))
            check("HSTS header", "max-age=" in health.headers.get("strict-transport-security", ""))

        home = client.get("/")
        check("frontend loads", home.status_code == 200 and "text/html" in home.headers.get("content-type", ""),
              str(home.status_code))
        for name, value in EXPECTED_HEADERS.items():
            check(f"header {name}", home.headers.get(name) == value)
        check("content security policy", "default-src 'self'" in home.headers.get("content-security-policy", ""))
        for path in ("/docs", "/openapi.json"):
            check(f"{path} is not published", client.get(path).status_code == 404)
        check("API refuses anonymous access", client.get("/api/v1/me/dashboard").status_code == 401)
        check("unknown API path is a JSON 404", "json" in client.get("/api/v1/nope").headers.get("content-type", ""))

        password = os.environ.get("DEMO_PASSWORD")
        if not password:
            results.append(("signed-in checks", "SKIPPED"))
            print("SKIPPED  signed-in checks (DEMO_PASSWORD not set)")
        else:
            login = client.post("/api/v1/auth/login", json={"email": DEMO_EMAIL, "password": password})
            check("demo candidate signs in", login.status_code == 200, str(login.status_code))
            if login.status_code == 200:
                cookie = login.headers.get("set-cookie", "").lower()
                check("refresh cookie is HttpOnly, Secure, SameSite=Lax",
                      all(part in cookie for part in ("httponly", "secure", "samesite=lax")))
                headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
                for path in ("/api/v1/auth/me", "/api/v1/me/dashboard", "/api/v1/jobs/search",
                             "/api/v1/candidates/me/cvs", "/api/v1/job-applications"):
                    response = client.get(path, headers=headers)
                    check(f"GET {path}", response.status_code == 200, str(response.status_code))
                jobs = client.get("/api/v1/jobs/search", headers=headers).json()
                listed = jobs.get("items") or jobs.get("jobs") or []
                check("demo jobs are labelled synthetic", bool(listed) and all(j["source"] == "synthetic" for j in listed))
                check("sign out", client.post("/api/v1/auth/logout").status_code in (200, 204))

    failed = [name for name, outcome in results if outcome == "FAIL"]
    skipped = [name for name, outcome in results if outcome == "SKIPPED"]
    passed = len(results) - len(failed) - len(skipped)
    print(f"\n{passed} passed, {len(failed)} failed, {len(skipped)} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
