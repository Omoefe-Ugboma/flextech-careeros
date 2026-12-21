"""The post-deploy smoke check: account choice, job-source and CV-list
outcomes, and that it never prints credentials. Runs against a fake
deployment (httpx.MockTransport); nothing touches the network."""

import json

import httpx
import pytest

from app.models.job_description import JOB_SOURCES
from scripts import smoke_check
from scripts.smoke_check import FAIL, PASS, SKIPPED, choose_account, cv_list_outcome, job_source_outcome

BASE = "https://careeros.test"
SECURE_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "content-security-policy": "default-src 'self'",
    "strict-transport-security": "max-age=31536000",
}


def test_known_sources_match_the_model():
    assert smoke_check.KNOWN_JOB_SOURCES == JOB_SOURCES


# --- account choice --------------------------------------------------------


def test_test_account_is_preferred_over_the_demo_candidate():
    account = choose_account({"SMOKE_EMAIL": " qa@example.com ", "SMOKE_PASSWORD": "pw-1", "DEMO_PASSWORD": "demo-pw"})
    assert (account.email, account.password, account.is_demo) == ("qa@example.com", "pw-1", False)


def test_demo_candidate_is_used_without_a_test_account():
    account = choose_account({"DEMO_PASSWORD": "demo-pw"})
    assert (account.email, account.is_demo) == (smoke_check.DEMO_EMAIL, True)


@pytest.mark.parametrize("env", [{"SMOKE_EMAIL": "qa@example.com"}, {"SMOKE_PASSWORD": "pw", "DEMO_PASSWORD": "d"}])
def test_half_a_test_account_is_refused_not_replaced_by_the_demo(env):
    assert "together" in choose_account(env)


def test_no_credentials_means_no_account():
    assert isinstance(choose_account({}), str)


def test_account_repr_hides_credentials():
    text = repr(choose_account({"SMOKE_EMAIL": "qa@example.com", "SMOKE_PASSWORD": "pw-secret"}))
    assert "pw-secret" not in text and "qa@example.com" not in text


# --- job sources ------------------------------------------------------------


def test_empty_job_list_is_skipped_for_a_test_account_and_fails_for_the_demo():
    assert job_source_outcome([], is_demo=False)[0] == SKIPPED
    assert job_source_outcome([], is_demo=True)[0] == FAIL


@pytest.mark.parametrize("jobs", [[{"source": None}], [{}], [{"source": "synthetic"}, {"source": "scraped"}]])
def test_missing_or_unknown_labels_fail(jobs):
    outcome, detail = job_source_outcome(jobs, is_demo=False)
    assert outcome == FAIL and "missing or unknown" in detail


def test_labelled_jobs_pass_with_counts():
    assert job_source_outcome(
        [{"source": "employer"}, {"source": "synthetic"}, {"source": "synthetic"}], is_demo=False
    ) == (PASS, "employer 1, synthetic 2")


def test_demo_deployment_needs_its_synthetic_jobs():
    assert job_source_outcome([{"source": "employer"}], is_demo=True)[0] == FAIL
    assert job_source_outcome([{"source": "synthetic"}], is_demo=True)[0] == PASS


# --- CV list ----------------------------------------------------------------


def missing_profile():
    return httpx.Response(404, json={"detail": "Candidate profile not found."})


def test_missing_candidate_profile_is_skipped_for_a_test_account_only():
    assert cv_list_outcome(missing_profile(), is_demo=False)[0] == SKIPPED
    assert cv_list_outcome(missing_profile(), is_demo=True)[0] == FAIL


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404, json={"detail": "Not Found"}),
        httpx.Response(500, text="oops"),
        httpx.Response(401, json={"detail": "Not authenticated"}),
    ],
)
def test_other_cv_list_errors_fail(response):
    assert cv_list_outcome(response, is_demo=False)[0] == FAIL


def test_cv_list_passes():
    assert cv_list_outcome(httpx.Response(200, json=[{"id": 1}]), is_demo=False) == (PASS, "1 CVs")


# --- whole run against a fake deployment -------------------------------------


def fake_deployment(*, jobs, cv_response, accept=("qa@example.com", "pw-secret")):
    seen = {"logins": []}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.scheme == "http":
            return httpx.Response(301, headers={"location": BASE + path})
        if path == "/health":
            return httpx.Response(200, json={"status": "healthy"}, headers=SECURE_HEADERS)
        if path == "/":
            return httpx.Response(200, text="<html></html>", headers={**SECURE_HEADERS, "content-type": "text/html"})
        if path == "/api/v1/auth/login":
            body = json.loads(request.content)
            seen["logins"].append(body["email"])
            if (body["email"], body["password"]) != accept:
                return httpx.Response(401, json={"detail": "Invalid email or password."})
            return httpx.Response(
                200,
                json={"access_token": "tok"},
                headers={"set-cookie": "refresh=r; HttpOnly; Secure; SameSite=Lax; Path=/"},
            )
        if path == "/api/v1/auth/logout":
            return httpx.Response(204)
        if path.startswith("/api/v1/") and request.headers.get("authorization") != "Bearer tok":
            return httpx.Response(401 if path != "/api/v1/nope" else 404, json={"detail": "x"})
        if path == "/api/v1/jobs/search":
            return httpx.Response(200, json={"total": len(jobs), "items": jobs})
        if path == "/api/v1/candidates/me/cvs":
            return cv_response
        if path in ("/api/v1/auth/me", "/api/v1/me/dashboard", "/api/v1/job-applications"):
            return httpx.Response(200, json={})
        return httpx.Response(404, json={"detail": "Not Found"})

    return httpx.MockTransport(handler), seen


def run(capsys, env, **deployment):
    transport, seen = fake_deployment(**deployment)
    code = smoke_check.main(BASE, env=env, transport=transport)
    return code, capsys.readouterr().out, seen


def test_fresh_test_account_with_no_jobs_and_no_profile_passes_with_skips(capsys):
    code, out, seen = run(
        capsys, {"SMOKE_EMAIL": "qa@example.com", "SMOKE_PASSWORD": "pw-secret"}, jobs=[], cv_response=missing_profile()
    )
    assert code == 0
    assert "SKIPPED  every listed job has a known source label  - no published jobs to check" in out
    assert "SKIPPED  GET /api/v1/candidates/me/cvs  - the test account has no candidate profile yet" in out
    assert seen["logins"] == ["qa@example.com"]
    assert "pw-secret" not in out and "qa@example.com" not in out


def test_unlabelled_job_fails_the_run(capsys):
    code, out, _ = run(
        capsys,
        {"SMOKE_EMAIL": "qa@example.com", "SMOKE_PASSWORD": "pw-secret"},
        jobs=[{"source": "employer"}, {"source": None}],
        cv_response=httpx.Response(200, json=[]),
    )
    assert code == 1 and "FAIL  every listed job has a known source label  - 1 of 2" in out


def test_demo_candidate_run_needs_seeded_data(capsys):
    env = {"DEMO_PASSWORD": "demo-secret-pw"}
    accept = (smoke_check.DEMO_EMAIL, "demo-secret-pw")
    code, out, _ = run(
        capsys, env, accept=accept, jobs=[{"source": "synthetic"}], cv_response=httpx.Response(200, json=[{"id": 1}])
    )
    assert code == 0 and "demo-secret-pw" not in out
    code, out, _ = run(capsys, env, accept=accept, jobs=[], cv_response=missing_profile())
    assert code == 1 and "demo seed should have created" in out and "has no candidate profile" in out


def test_wrong_password_fails_and_skips_the_rest(capsys):
    code, out, _ = run(
        capsys, {"SMOKE_EMAIL": "qa@example.com", "SMOKE_PASSWORD": "wrong-pw"}, jobs=[], cv_response=missing_profile()
    )
    assert code == 1 and "FAIL  test account (SMOKE_EMAIL) signs in  - 401" in out
    assert "jobs/search" not in out and "wrong-pw" not in out


def test_no_credentials_skips_signed_in_checks_without_failing(capsys):
    code, out, seen = run(capsys, {}, jobs=[], cv_response=missing_profile())
    assert code == 0 and seen["logins"] == [] and "SKIPPED  signed-in checks" in out


def test_half_configured_test_account_fails_without_signing_in(capsys):
    code, out, seen = run(
        capsys, {"SMOKE_EMAIL": "qa@example.com", "DEMO_PASSWORD": "d" * 12}, jobs=[], cv_response=missing_profile()
    )
    assert code == 1 and seen["logins"] == [] and "must be set together" in out
