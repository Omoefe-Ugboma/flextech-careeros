"""Public registration rate limit (Phase 3) and the trusted client
address. Synthetic data only; email delivery is stubbed."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select
from starlette.requests import Request

from app.api import auth as auth_api
from app.core.config import settings
from app.models.registration_attempt import RegistrationAttempt
from app.models.user import User
from app.services.auth import login_throttle, registration_throttle

REGISTER = "/api/v1/auth/register"
REGISTER_COMPANY = "/api/v1/auth/register/company"
PASSWORD = "Blue-kettle-orbit-71"


@pytest.fixture(autouse=True)
def no_email(monkeypatch):
    monkeypatch.setattr(auth_api, "send_verification_email", lambda **kwargs: None)


@pytest.fixture
def limits(monkeypatch):
    monkeypatch.setattr(settings, "REGISTRATION_MAX_PER_CLIENT", 3)
    monkeypatch.setattr(settings, "REGISTRATION_MAX_GLOBAL", 10)
    monkeypatch.setattr(settings, "REGISTRATION_WINDOW_MINUTES", 60)
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "Fly-Client-IP")


def candidate(n):
    return {"full_name": f"Synthetic {n}", "email": f"synthetic{n}@example.com", "password": PASSWORD}


def company(n):
    return {
        "company_name": f"Synthetic Org {n}",
        "company_email": f"hiring{n}@org.example.com",
        "contact_phone": "+44 20 7946 0000",
        "admin_full_name": f"Admin {n}",
        "admin_email": f"admin{n}@org.example.com",
        "password": PASSWORD,
    }


def ip(address):
    return {"Fly-Client-IP": address}


def test_one_client_is_limited_and_other_clients_are_not(client, test_db, limits):
    for n in range(3):
        assert client.post(REGISTER, json=candidate(n), headers=ip("203.0.113.5")).status_code == 201
    refused = client.post(REGISTER, json=candidate(9), headers=ip("203.0.113.5"))
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) > 0
    assert test_db.scalar(select(User).where(User.email == "synthetic9@example.com")) is None
    assert client.post(REGISTER, json=candidate(10), headers=ip("198.51.100.7")).status_code == 201


def test_duplicate_addresses_count_too_and_the_answer_does_not_reveal_them(client, test_db, limits):
    """Repeating an existing address is counted like any attempt."""
    assert client.post(REGISTER, json=candidate(1), headers=ip("203.0.113.5")).status_code == 201
    assert client.post(REGISTER, json=candidate(1), headers=ip("203.0.113.5")).status_code == 201
    assert client.post(REGISTER, json=candidate(2), headers=ip("203.0.113.5")).status_code == 201
    assert client.post(REGISTER, json=candidate(1), headers=ip("203.0.113.5")).status_code == 429
    assert client.post(REGISTER, json=candidate(3), headers=ip("203.0.113.5")).status_code == 429


def test_candidate_and_company_registration_share_the_limit(client, limits):
    assert client.post(REGISTER_COMPANY, json=company(1), headers=ip("203.0.113.5")).status_code == 201
    assert client.post(REGISTER, json=candidate(1), headers=ip("203.0.113.5")).status_code == 201
    assert client.post(REGISTER_COMPANY, json=company(2), headers=ip("203.0.113.5")).status_code == 201
    assert client.post(REGISTER_COMPANY, json=company(3), headers=ip("203.0.113.5")).status_code == 429


def test_the_global_cap_applies_without_a_client_address(client, test_db, monkeypatch, limits):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", None)
    for n in range(10):
        assert client.post(REGISTER, json=candidate(n)).status_code == 201
    assert client.post(REGISTER, json=candidate(99)).status_code == 429
    assert test_db.scalar(select(func.count()).select_from(RegistrationAttempt)) == 10


def test_the_window_moves_on_and_old_attempts_are_deleted(test_db, limits):
    start = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    for _ in range(3):
        registration_throttle.check_and_record(test_db, "k", now=start)
    with pytest.raises(registration_throttle.RegistrationThrottled) as caught:
        registration_throttle.check_and_record(test_db, "k", now=start + timedelta(minutes=30))
    assert 1790 <= caught.value.retry_after_seconds <= 1801
    registration_throttle.check_and_record(test_db, "k", now=start + timedelta(minutes=61))
    assert test_db.scalar(select(func.count()).select_from(RegistrationAttempt)) == 1


def test_attempts_store_no_address(client, test_db, limits):
    client.post(REGISTER, json=candidate(1), headers=ip("203.0.113.5"))
    row = test_db.scalar(select(RegistrationAttempt))
    assert row.client_key and "203.0.113.5" not in row.client_key and len(row.client_key) == 64


# --- The trusted client address -------------------------------------------------------


def request_with(headers):
    raw = [(name.lower().encode(), value.encode()) for name, value in headers.items()]
    return Request({"type": "http", "headers": raw})


@pytest.mark.parametrize(
    "value, expected",
    [
        ("203.0.113.5", "203.0.113.5"),
        (" 203.0.113.5 ", "203.0.113.5"),
        ("2001:DB8::0:1", "2001:db8::1"),  # normalised: one address, one key
        ("203.0.113.5, 10.0.0.1", None),  # a list (X-Forwarded-For style) is refused
        ("not-an-address", None),
        ("", None),
    ],
)
def test_client_address_accepts_exactly_one_ip(monkeypatch, value, expected):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "Fly-Client-IP")
    assert login_throttle.client_address(request_with({"Fly-Client-IP": value})) == expected


def test_no_header_configured_means_no_client_address(monkeypatch):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", None)
    assert login_throttle.client_address(request_with({"Fly-Client-IP": "203.0.113.5"})) is None
    assert login_throttle.client_key(request_with({"Fly-Client-IP": "203.0.113.5"})) is None


def test_equivalent_spellings_share_one_key(monkeypatch):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "Fly-Client-IP")
    first = login_throttle.client_key(request_with({"Fly-Client-IP": "2001:db8::1"}))
    second = login_throttle.client_key(request_with({"Fly-Client-IP": "2001:DB8:0:0::1"}))
    assert first == second
