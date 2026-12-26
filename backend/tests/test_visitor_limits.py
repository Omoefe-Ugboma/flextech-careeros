"""Visitor addresses and rate limits on public endpoints (Phase 5).

Permanent security regression tests: a visitor cannot choose the address
the limits count, every public endpoint is limited or listed as exempt
with a reason, and sign-ups cannot use up the emails that password
resets need. Synthetic data only; email delivery is stubbed.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from starlette.requests import Request

from app.api import auth as auth_api
from app.core.client_ip import AddressRefused, network_of, visitor_address
from app.core.config import Settings, settings
from app.main import app
from app.models.email_verification_token import EmailVerificationToken
from app.models.password_reset_token import PasswordResetToken
from app.models.rate_limit_event import RateLimitEvent
from app.models.user import User
from app.models.user_role import UserRole
from app.services.auth import demo, login_throttle, rate_limits
from app.services.auth.password import hash_password

AUTH = "/api/v1/auth"
PASSWORD = "Blue-kettle-orbit-71"
WRONG = "not-the-password-123"
OFFICE = "203.0.113.5"
BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def trusted(monkeypatch):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "Fly-Client-IP")


@pytest.fixture
def sent(monkeypatch):
    """Every email the public endpoints would send."""
    emails = []
    for name in ("send_verification_email", "send_password_reset_email", "send_registration_notice_email"):
        monkeypatch.setattr(auth_api, name, lambda _name=name, **kwargs: emails.append((_name, kwargs["recipient"])))
    return emails


@pytest.fixture
def account(test_db):
    def make(email, verified=True):
        user = User(email=email, hashed_password=hash_password(PASSWORD), is_active=True, is_verified=verified)
        test_db.add(user)
        test_db.flush()
        test_db.add(UserRole(user_id=user.id, role="job_seeker"))
        test_db.commit()
        return user

    return make


def ip(address):
    return {"Fly-Client-IP": address}


def request_with(*headers):
    raw = [(name.lower().encode(), value.encode("latin-1")) for name, value in headers]
    return Request({"type": "http", "headers": raw})


def sign_in(client, email, password, headers):
    return client.post(f"{AUTH}/login", json={"email": email, "password": password}, headers=headers)


def candidate(n):
    return {"full_name": f"Synthetic {n}", "email": f"synthetic{n}@example.com", "password": PASSWORD}


# --- Which header may be trusted -----------------------------------------------------------


@pytest.mark.parametrize("name", ["X-Forwarded-For", "X-Real-IP", "Forwarded", "CF-Connecting-IP", "Fly-Client-IP2"])
def test_a_header_the_visitor_could_choose_cannot_be_configured(name):
    with pytest.raises(ValidationError, match="must be Fly-Client-IP or unset"):
        Settings(CLIENT_IP_HEADER=name)


def test_the_trusted_header_name_is_accepted_in_any_case_and_blank_means_unset():
    assert Settings(CLIENT_IP_HEADER=" fly-client-ip ").CLIENT_IP_HEADER == "Fly-Client-IP"
    assert Settings(CLIENT_IP_HEADER="").CLIENT_IP_HEADER is None


def test_no_other_code_reads_the_peer_or_a_forwarding_header():
    """uvicorn fills request.client from X-Forwarded-For, so using it
    anywhere would trust the visitor."""
    offenders = [
        path.name
        for path in (BACKEND / "app").rglob("*.py")
        if path.name != "client_ip.py"
        and any(word in path.read_text(encoding="utf-8").lower() for word in ("request.client", "x-forwarded-for"))
    ]
    assert offenders == []


# --- Reading the address -------------------------------------------------------------------


@pytest.mark.parametrize(
    "value, reason",
    [
        ("", "malformed"),
        ("unknown", "malformed"),
        ("203.0.113.5, 198.51.100.7", "malformed"),
        ("203.0.113.5:443", "malformed"),
        ("[2001:db8::1]", "malformed"),
        ("203.0.113.005", "malformed"),
        ("3405803781", "malformed"),
        ("0x7f.0.0.1", "malformed"),
        ("203.0.113.5/32", "malformed"),
        ("fe80::1%eth0", "malformed"),
        ("2" * 5000, "malformed"),
        ("\u00b2\u00b2.0.113.5", "malformed"),
        ("127.0.0.1", "not_public"),
        ("10.1.2.3", "not_public"),
        ("172.16.0.9", "not_public"),
        ("192.168.1.1", "not_public"),
        ("169.254.169.254", "not_public"),
        ("0.0.0.0", "not_public"),
        ("255.255.255.255", "not_public"),
        ("::1", "not_public"),
        ("::", "not_public"),
        ("fdaa:0:1::3", "not_public"),
        ("::ffff:10.1.2.3", "not_public"),
    ],
)
def test_values_that_are_not_one_public_address_are_refused(trusted, value, reason):
    with pytest.raises(AddressRefused) as refused:
        visitor_address(request_with(("Fly-Client-IP", value)))
    assert refused.value.reason == reason


def test_a_missing_or_repeated_header_is_refused(trusted):
    with pytest.raises(AddressRefused, match="missing"):
        visitor_address(request_with(("X-Forwarded-For", OFFICE)))
    for second in (OFFICE, "198.51.100.7"):  # even two that agree
        with pytest.raises(AddressRefused, match="repeated"):
            visitor_address(request_with(("Fly-Client-IP", OFFICE), ("fly-client-ip", second)))


def test_one_visitor_has_one_key_however_the_address_is_written(trusted):
    assert visitor_address(request_with(("Fly-Client-IP", "::ffff:203.0.113.5"))) == OFFICE
    # Everything in one IPv6 /64 counts together; another /64 does not.
    assert network_of("2001:db8:1:2::1") == network_of("2001:db8:1:2:ffff::9") == "2001:db8:1:2::/64"
    assert network_of("2001:db8:1:3::1") != network_of("2001:db8:1:2::1")


# --- Every public endpoint -----------------------------------------------------------------

LIMITED = {
    ("post", f"{AUTH}/login"): {"email": "a@example.com", "password": WRONG},
    ("post", f"{AUTH}/demo"): {"persona": "candidate"},
    ("post", f"{AUTH}/register"): candidate(1),
    ("post", f"{AUTH}/register/company"): {
        "company_name": "Synthetic Org",
        "company_email": "hiring@org.example.com",
        "contact_phone": "+44 20 7946 0000",
        "admin_full_name": "Admin",
        "admin_email": "admin@org.example.com",
        "password": PASSWORD,
    },
    ("post", f"{AUTH}/forgot-password"): {"email": "a@example.com"},
    ("post", f"{AUTH}/resend-verification"): {"email": "a@example.com"},
    ("post", f"{AUTH}/verify-email"): {"token": "x" * 40},
    ("post", f"{AUTH}/reset-password"): {"token": "x" * 40, "new_password": PASSWORD},
    ("post", "/api/v1/invitations/lookup"): {"token": "x" * 40},
    ("post", f"{AUTH}/registration-invitation/lookup"): {"token": "x" * 40},
    ("post", "/api/v1/invitations/accept-new"): {"token": "x" * 40, "full_name": "New Person", "password": PASSWORD},
}
EXEMPT = {
    ("post", f"{AUTH}/refresh"): "needs a random session token; limiting it would sign people out",
    ("post", f"{AUTH}/logout"): "needs a random session token; only ends that session",
    ("get", "/api/v1/config"): "fixed public settings",
    ("get", "/"): "fixed answer",
    ("get", "/health"): "platform checks",
    ("get", "/health/ready"): "platform checks",
}


def test_every_public_endpoint_is_limited_or_exempt_for_a_reason():
    """A new endpoint that needs no sign-in fails here until decided."""
    public = {
        (method, path)
        for path, operations in app.openapi()["paths"].items()
        for method, operation in operations.items()
        if not operation.get("security")
    }
    assert public == set(LIMITED) | set(EXEMPT)


@pytest.mark.parametrize("endpoint", LIMITED, ids=lambda endpoint: endpoint[1])
def test_limited_endpoints_refuse_an_untrustworthy_address(
    client, trusted, sent, test_db, log_capture, endpoint, monkeypatch
):
    monkeypatch.setattr(settings, "DEMO_LOGIN_ENABLED", True)
    path, body = endpoint[1], LIMITED[endpoint]
    for headers in (
        {},
        {"X-Forwarded-For": OFFICE},
        ip("198.51.100.7, 203.0.113.5"),
        ip("10.0.0.1"),
        [("Fly-Client-IP", "198.51.100.7"), ("Fly-Client-IP", OFFICE)],
    ):
        refused = client.post(path, json=body, headers=headers)
        assert refused.status_code == 400
        assert refused.json()["detail"] == "Your connection could not be verified. Please try again."
    assert sent == [] and test_db.scalar(select(func.count()).select_from(User)) == 0
    assert "198.51.100.7" not in log_capture.text and OFFICE not in log_capture.text


@pytest.mark.parametrize("endpoint", LIMITED, ids=lambda endpoint: endpoint[1])
def test_other_headers_do_not_change_the_counted_address(client, trusted, sent, monkeypatch, endpoint):
    """Rotating every header a visitor can choose gains no attempts."""
    path, body = endpoint[1], LIMITED[endpoint]
    for name in (
        "LOGIN_MAX_CLIENT_FAILURES",
        "REGISTRATION_MAX_PER_CLIENT",
        "EMAIL_REQUEST_MAX_PER_CLIENT",
        "LINK_USE_MAX_PER_CLIENT",
    ):
        monkeypatch.setattr(settings, name, 3)
    monkeypatch.setattr(settings, "DEMO_LOGIN_ENABLED", True)
    monkeypatch.setattr(demo, "ENTRIES_PER_VISITOR_PER_HOUR", 3)

    def call(n, address=OFFICE):
        other = f"198.51.100.{n}"
        forged = {
            "X-Forwarded-For": other,
            "X-Real-IP": other,
            "Forwarded": f"for={other}",
            "True-Client-IP": other,
            "CF-Connecting-IP": other,
            "X-Client-IP": other,
            "Via": other,
            "User-Agent": f"agent-{n}",
            "Cookie": f"known_device={1790000000 + n}.{'a' * 64}",
        }
        return client.post(path, json=body, headers={**forged, **ip(address)})

    assert 429 not in [call(n).status_code for n in range(3)]
    refused = call(9)
    assert refused.status_code == 429 and int(refused.headers["Retry-After"]) > 0
    assert call(10, "198.51.100.200").status_code != 429  # a different visitor is not affected


def test_moving_inside_an_ipv6_allocation_does_not_reset_the_count(client, trusted, sent, monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_REQUEST_MAX_PER_CLIENT", 2)

    def ask(address):
        return client.post(f"{AUTH}/forgot-password", json={"email": "a@example.com"}, headers=ip(address)).status_code

    assert [ask(f"2001:db8:1:1::{n}") for n in range(1, 4)] == [200, 200, 429]
    # A new /64 each time: the /48 allows four times as many, then stops.
    assert [ask(f"2001:db8:1:{n}::1") for n in range(2, 9)] == [200] * 6 + [429]
    assert ask("2001:db8:2:1::1") == 200


def test_without_a_trusted_header_no_header_has_any_effect(client, monkeypatch, sent):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", None)
    monkeypatch.setattr(settings, "EMAIL_REQUEST_MAX_PER_CLIENT", 1)
    for value in ("junk", OFFICE, OFFICE, "10.0.0.1"):
        answer = client.post(f"{AUTH}/forgot-password", json={"email": "a@example.com"}, headers=ip(value))
        assert answer.status_code == 200


# --- Shared networks -------------------------------------------------------------------------


def test_successful_sign_ins_never_use_up_a_shared_address(client, trusted, account, monkeypatch, test_db):
    monkeypatch.setattr(settings, "LOGIN_MAX_CLIENT_FAILURES", 5)
    account("worker@example.com")
    for _ in range(12):
        client.cookies.clear()
        assert sign_in(client, "worker@example.com", PASSWORD, ip(OFFICE)).status_code == 200
    assert test_db.scalar(select(func.count()).select_from(RateLimitEvent)) == 0


def test_an_attacker_on_the_same_network_cannot_lock_out_a_known_browser(client, trusted, account, monkeypatch):
    monkeypatch.setattr(settings, "LOGIN_MAX_CLIENT_FAILURES", 5)
    account("worker@example.com")
    account("newcomer@example.com")
    assert sign_in(client, "worker@example.com", PASSWORD, ip(OFFICE)).status_code == 200
    known = client.cookies["known_device"]
    client.cookies.clear()

    for n in range(5):
        assert sign_in(client, f"guess{n}@example.com", WRONG, ip(OFFICE)).status_code == 401
    assert sign_in(client, "guess9@example.com", WRONG, ip(OFFICE)).status_code == 429
    assert sign_in(client, "newcomer@example.com", PASSWORD, ip(OFFICE)).status_code == 429

    def with_cookie(email, password, cookie):
        client.cookies.clear()
        return sign_in(client, email, password, {**ip(OFFICE), "Cookie": f"known_device={cookie}"}).status_code

    assert with_cookie("worker@example.com", PASSWORD, known) == 200
    # The cookie works for its own account only, and only unaltered.
    assert with_cookie("newcomer@example.com", PASSWORD, known) == 429
    issued, signature = known.split(".")
    for altered in (f"{int(issued) + 1}.{signature}", f"{issued}.{'0' * 64}", "junk", f"{issued}.\u00e9"):
        assert login_throttle.is_known_device(altered, "worker@example.com") is False


def test_a_known_browser_is_still_stopped_by_the_account_lock(client, trusted, account):
    account("worker@example.com")
    assert sign_in(client, "worker@example.com", PASSWORD, ip(OFFICE)).status_code == 200
    for _ in range(settings.LOGIN_MAX_ACCOUNT_FAILURES):
        assert sign_in(client, "worker@example.com", WRONG, ip(OFFICE)).status_code == 401
    assert sign_in(client, "worker@example.com", PASSWORD, ip(OFFICE)).status_code == 401


def test_the_device_cookie_expires_and_reveals_nothing(client, trusted, account, monkeypatch):
    account("worker@example.com")
    answer = sign_in(client, "worker@example.com", PASSWORD, ip(OFFICE))
    [header] = [c for c in answer.headers.get_list("set-cookie") if c.startswith("known_device=")]
    assert "HttpOnly" in header and "SameSite=lax" in header and "worker" not in header
    known = client.cookies["known_device"]
    later = datetime.now(timezone.utc) + timedelta(days=login_throttle.KNOWN_DEVICE_DAYS, minutes=1)
    monkeypatch.setattr(login_throttle, "_now", lambda: later)
    assert login_throttle.is_known_device(known, "worker@example.com") is False


# --- The daily email allowance ----------------------------------------------------------------


def test_the_default_shares_fit_resends_free_allowance():
    fields = Settings.model_fields
    shares = fields["VERIFICATION_EMAILS_PER_DAY"].default + fields["RESET_EMAILS_PER_DAY"].default
    assert shares <= 75  # of 100: the rest is for invitations, notices and received mail


def test_registration_stops_at_its_daily_share_and_resets_still_work(client, sent, account, monkeypatch, test_db):
    """From different addresses, as a distributed attack would be."""
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "Fly-Client-IP")
    monkeypatch.setattr(settings, "VERIFICATION_EMAILS_PER_DAY", 3)
    account("real@example.com")
    alerted = []
    monkeypatch.setattr(rate_limits.alerts.monitor, "raise_alert", lambda condition: alerted.append(condition))
    codes = [
        client.post(f"{AUTH}/register", json=candidate(n), headers=ip(f"198.51.100.{n}")).status_code for n in range(5)
    ]
    assert codes == [201, 201, 201, 429, 429]
    # An existing address gets the same refusal: nothing is revealed.
    refused = client.post(f"{AUTH}/register", json={**candidate(1), "email": "real@example.com"}, headers=ip(OFFICE))
    assert refused.status_code == 429 and "limit for today" in refused.json()["detail"]
    assert test_db.scalar(select(func.count()).select_from(User)) == 4  # nothing created past the limit
    assert alerted and set(alerted) == {"email_share_used"}

    assert (
        client.post(f"{AUTH}/forgot-password", json={"email": "real@example.com"}, headers=ip(OFFICE)).status_code
        == 200
    )
    assert sent[-1] == ("send_password_reset_email", "real@example.com")


def test_a_refused_password_does_not_use_the_daily_share(client, sent, test_db):
    weak = client.post(f"{AUTH}/register", json={**candidate(1), "password": "password1234"})
    assert weak.status_code == 400 and rate_limits.used_today(test_db, rate_limits.VERIFICATION_EMAILS) == 0


def test_one_address_cannot_use_the_whole_registration_share(client, trusted, sent, monkeypatch):
    monkeypatch.setattr(settings, "REGISTRATION_MAX_PER_CLIENT_PER_DAY", 2)
    codes = [client.post(f"{AUTH}/register", json=candidate(n), headers=ip(OFFICE)).status_code for n in range(3)]
    assert codes == [201, 201, 429]
    assert client.post(f"{AUTH}/register", json=candidate(7), headers=ip("198.51.100.7")).status_code == 201


def test_the_reset_share_is_silent_and_unknown_addresses_do_not_use_it(
    client, sent, account, monkeypatch, test_db, log_capture
):
    monkeypatch.setattr(settings, "RESET_EMAILS_PER_DAY", 2)
    for n in range(3):
        account(f"real{n}@example.com")

    def ask(email):
        answer = client.post(f"{AUTH}/forgot-password", json={"email": email})
        return answer.status_code, answer.json()["message"]

    unknown = {ask(f"nobody{n}@example.com") for n in range(5)}
    assert rate_limits.used_today(test_db, rate_limits.RESET_EMAILS) == 0
    answers = {ask(f"real{n}@example.com") for n in range(3)}
    assert len(answers | unknown) == 1  # the same answer for everyone, sent or not
    assert len(sent) == 2
    assert test_db.scalar(select(func.count()).select_from(PasswordResetToken)) == 2
    assert log_capture.find("Password reset email not sent: daily limit")
    assert "real2@example.com" not in log_capture.text


def test_one_account_can_be_sent_only_a_few_reset_emails_a_day(client, sent, account, test_db):
    account("real@example.com")
    for _ in range(settings.ACCOUNT_EMAILS_PER_DAY + 3):
        client.post(f"{AUTH}/forgot-password", json={"email": "real@example.com"})
        # Past the per-minute and per-hour limits, still the same day.
        for token in test_db.scalars(select(PasswordResetToken)):
            token.created_at = token.created_at - timedelta(hours=2)
        test_db.commit()
    assert len(sent) == settings.ACCOUNT_EMAILS_PER_DAY


def test_past_the_resend_limit_the_last_link_keeps_working(client, sent, account, monkeypatch, test_db):
    """Otherwise anyone could cancel someone's link by asking again."""
    monkeypatch.setattr(settings, "ACCOUNT_EMAILS_PER_DAY", 2)
    account("new@example.com", verified=False)
    for _ in range(4):
        assert client.post(f"{AUTH}/resend-verification", json={"email": "new@example.com"}).status_code == 200
        for token in test_db.scalars(select(EmailVerificationToken)):
            token.created_at = token.created_at - timedelta(minutes=2)
        test_db.commit()
    assert len(sent) == 2
    unused = select(func.count()).select_from(EmailVerificationToken).where(EmailVerificationToken.used_at.is_(None))
    assert test_db.scalar(unused) == 1


# --- Counting -----------------------------------------------------------------------------------


def test_the_daily_share_follows_the_utc_calendar_day(test_db):
    limit = [rate_limits.Limit("s", rate_limits.EVERYONE, 1)]
    evening = datetime(2026, 12, 1, 23, 30, tzinfo=timezone.utc)
    rate_limits.take(test_db, limit, evening)
    with pytest.raises(rate_limits.RateLimited) as refused:
        rate_limits.take(test_db, limit, evening + timedelta(minutes=20))
    assert refused.value.retry_after_seconds == 601
    rate_limits.take(test_db, limit, evening + timedelta(minutes=31))


def test_a_refused_action_is_counted_against_no_limit(test_db):
    hour = timedelta(hours=1)
    rate_limits.take(test_db, [rate_limits.Limit("b", "k", 1, hour)])
    with pytest.raises(rate_limits.RateLimited):
        rate_limits.take(test_db, [rate_limits.Limit("a", "k", 9, hour), rate_limits.Limit("b", "k", 1, hour)])
    assert test_db.scalar(select(func.count()).select_from(RateLimitEvent)) == 1


def test_old_rows_are_deleted_and_no_address_or_email_is_stored(client, trusted, sent, test_db):
    old = datetime.now(timezone.utc) - timedelta(days=3)
    rate_limits.take(test_db, [rate_limits.Limit("s", "k", 1, timedelta(hours=1))], old)
    client.post(f"{AUTH}/register", json=candidate(1), headers=ip(OFFICE))
    rows = test_db.scalars(select(RateLimitEvent)).all()
    assert rows and all(row.scope != "s" for row in rows)
    assert all(row.key == "all" or len(row.key) == 64 for row in rows)
    assert not any(OFFICE in row.key or "synthetic" in row.key for row in rows)
