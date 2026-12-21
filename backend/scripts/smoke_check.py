"""Post-deployment smoke check for a CareerOS deployment.

    python -m scripts.smoke_check https://careeros-demo.fly.dev

Read-only apart from one sign-in and sign-out. Which account signs in:

* SMOKE_EMAIL and SMOKE_PASSWORD (both set): a dedicated, verified test
  account. Use one holding synthetic data only.
* otherwise DEMO_PASSWORD: the seeded synthetic demo candidate.
* neither: the signed-in checks are skipped (reported as skipped, never
  as passed).

Passwords and the test account's address are never printed. No AI call
is made and no email is sent. Checks that cannot apply (no published
jobs, no candidate profile yet on a test account) are reported as
skipped with the reason. Exit code 0 only if every check that ran passed.
"""

import os
import sys
from collections import Counter
from collections.abc import Mapping

import httpx

DEMO_EMAIL = "demo.candidate@example.com"
# Must match app.models.job_description.JOB_SOURCES (a test checks this);
# copied so the check runs without the application's settings.
KNOWN_JOB_SOURCES = ("employer", "manual", "imported", "synthetic")
CANDIDATE_PROFILE_MISSING = "Candidate profile not found."
EXPECTED_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
}

PASS, FAIL, SKIPPED = "PASS", "FAIL", "SKIPPED"


class Account:
    def __init__(self, email: str, password: str, label: str, is_demo: bool):
        self.email, self.password, self.label, self.is_demo = email, password, label, is_demo

    def __repr__(self) -> str:  # never shows the password or the address
        return f"Account({self.label})"


def choose_account(env: Mapping[str, str]) -> Account | str:
    """The account to sign in with, or the reason the signed-in checks
    cannot run."""
    email = (env.get("SMOKE_EMAIL") or "").strip()
    password = env.get("SMOKE_PASSWORD") or ""
    if email and password:
        return Account(email, password, "test account (SMOKE_EMAIL)", is_demo=False)
    if email or password:
        return "SMOKE_EMAIL and SMOKE_PASSWORD must be set together"
    demo_password = env.get("DEMO_PASSWORD") or ""
    if demo_password:
        return Account(DEMO_EMAIL, demo_password, "demo candidate", is_demo=True)
    return "no SMOKE_EMAIL/SMOKE_PASSWORD or DEMO_PASSWORD set"


def job_source_outcome(listed: list[dict], *, is_demo: bool) -> tuple[str, str]:
    """Every listed job must carry a known source label. An empty list is
    not a pass: it is skipped for a test account, and a failure for the
    demo candidate, whose deployment seeds synthetic jobs."""
    if not listed:
        if is_demo:
            return FAIL, "no published jobs: the demo seed should have created synthetic jobs"
        return SKIPPED, "no published jobs to check"
    unlabelled = [job for job in listed if job.get("source") not in KNOWN_JOB_SOURCES]
    if unlabelled:
        return FAIL, f"{len(unlabelled)} of {len(listed)} jobs have a missing or unknown source label"
    counts = Counter(job["source"] for job in listed)
    if is_demo and not counts.get("synthetic"):
        return FAIL, "no job labelled synthetic: the demo seed's jobs are missing"
    return PASS, ", ".join(f"{source} {count}" for source, count in sorted(counts.items()))


def cv_list_outcome(response: httpx.Response, *, is_demo: bool) -> tuple[str, str]:
    """The CV list answers 404 for an account with no candidate profile
    yet: expected for a fresh test account, a failure for the demo
    candidate (the seed creates one)."""
    if response.status_code == 200 and isinstance(response.json(), list):
        return PASS, f"{len(response.json())} CVs"
    if response.status_code == 404 and _detail(response) == CANDIDATE_PROFILE_MISSING:
        if is_demo:
            return FAIL, "the demo candidate has no candidate profile"
        return SKIPPED, "the test account has no candidate profile yet"
    return FAIL, str(response.status_code)


def _detail(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    return body.get("detail") if isinstance(body, dict) else None


def main(base: str, env: Mapping[str, str] | None = None, transport: httpx.BaseTransport | None = None) -> int:
    env = os.environ if env is None else env
    base = base.rstrip("/")
    results: list[tuple[str, str]] = []

    def record(name: str, outcome: str, detail: str = "") -> None:
        results.append((name, outcome))
        print(f"{outcome}  {name}{'  - ' + detail if detail else ''}")

    def check(name: str, ok: bool, detail: str = "") -> None:
        record(name, PASS if ok else FAIL, detail)

    options = dict(timeout=30, follow_redirects=False, transport=transport)
    with httpx.Client(base_url=base, **options) as client:
        health = client.get("/health")
        check(
            "backend health",
            health.status_code == 200 and health.json().get("status") == "healthy",
            str(health.status_code),
        )

        if base.startswith("https://"):
            with httpx.Client(**options) as plain_client:
                plain = plain_client.get("http://" + base[len("https://") :] + "/health")
            check("plain HTTP redirects to HTTPS", plain.status_code in (301, 302, 307, 308), str(plain.status_code))
            check("HSTS header", "max-age=" in health.headers.get("strict-transport-security", ""))

        home = client.get("/")
        check(
            "frontend loads",
            home.status_code == 200 and "text/html" in home.headers.get("content-type", ""),
            str(home.status_code),
        )
        for name, value in EXPECTED_HEADERS.items():
            check(f"header {name}", home.headers.get(name) == value)
        check("content security policy", "default-src 'self'" in home.headers.get("content-security-policy", ""))
        for path in ("/docs", "/openapi.json"):
            check(f"{path} is not published", client.get(path).status_code == 404)
        check("API refuses anonymous access", client.get("/api/v1/me/dashboard").status_code == 401)
        check("unknown API path is a JSON 404", "json" in client.get("/api/v1/nope").headers.get("content-type", ""))

        account = choose_account(env)
        if isinstance(account, str):
            # A half-configured test account is a mistake, not a choice.
            outcome = FAIL if "together" in account else SKIPPED
            record("signed-in checks", outcome, account)
        else:
            _signed_in_checks(client, account, check, record)

    failed = [name for name, outcome in results if outcome == FAIL]
    skipped = [name for name, outcome in results if outcome == SKIPPED]
    passed = len(results) - len(failed) - len(skipped)
    print(f"\n{passed} passed, {len(failed)} failed, {len(skipped)} skipped")
    return 1 if failed else 0


def _signed_in_checks(client: httpx.Client, account: Account, check, record) -> None:
    login = client.post("/api/v1/auth/login", json={"email": account.email, "password": account.password})
    check(f"{account.label} signs in", login.status_code == 200, str(login.status_code))
    if login.status_code != 200:
        return
    cookie = login.headers.get("set-cookie", "").lower()
    check(
        "refresh cookie is HttpOnly, Secure, SameSite=Lax",
        all(part in cookie for part in ("httponly", "secure", "samesite=lax")),
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    for path in ("/api/v1/auth/me", "/api/v1/me/dashboard", "/api/v1/job-applications"):
        response = client.get(path, headers=headers)
        check(f"GET {path}", response.status_code == 200, str(response.status_code))

    jobs = client.get("/api/v1/jobs/search", headers=headers)
    check("GET /api/v1/jobs/search", jobs.status_code == 200, str(jobs.status_code))
    if jobs.status_code == 200:
        record(
            "every listed job has a known source label",
            *job_source_outcome(jobs.json().get("items") or [], is_demo=account.is_demo),
        )

    record(
        "GET /api/v1/candidates/me/cvs",
        *cv_list_outcome(client.get("/api/v1/candidates/me/cvs", headers=headers), is_demo=account.is_demo),
    )
    check("sign out", client.post("/api/v1/auth/logout").status_code in (200, 204))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
