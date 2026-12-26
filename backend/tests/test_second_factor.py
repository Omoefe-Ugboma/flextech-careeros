"""Two-step sign-in for platform administrators: codes, sessions,
limits, recovery and the operator's reset. Synthetic users only."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.models.audit_event import AuditEvent
from app.models.refresh_token_family import RefreshTokenFamily
from app.models.second_factor import SecondFactorRecoveryCode, UserSecondFactor
from app.services.auth import second_factor
from scripts import reset_second_factor
from scripts.platform_admin_provisioning import run as run_script

from test_platform_admin import make_user
from test_sessions import PASSWORD, refresh, sign_in

URL = "/api/v1/auth/second-factor"
ADMIN = "admin@example.com"
METRICS = "/api/v1/admin/metrics"


@pytest.fixture
def clock(monkeypatch):
    """The time codes are made and checked at; move it to get a new code."""

    class Clock:
        now = datetime.now(timezone.utc).replace(microsecond=0)

        def forward(self, seconds=second_factor.STEP_SECONDS):
            self.now += timedelta(seconds=seconds)

    clock = Clock()
    monkeypatch.setattr(second_factor, "_now", lambda: clock.now)
    return clock


@pytest.fixture
def admin(test_db, monkeypatch):
    monkeypatch.setattr(settings, "SECOND_FACTOR_KEY", "second-factor-key-for-tests-only-000000")
    return make_user(test_db, ADMIN, roles=["platform_admin"], password=PASSWORD)


def code(db, user, clock):
    db.expire_all()
    factor = db.get(UserSecondFactor, user.id)
    return second_factor.code_at(second_factor.secret_for(user.id, factor.salt), second_factor.step_of(clock.now))


def turn_on(client, db, user, clock):
    """Returns (this session's headers, its refresh token, recovery codes)."""
    headers, raw = sign_in(client, user.email)
    assert client.post(f"{URL}/setup", json={"password": PASSWORD}, headers=headers).status_code == 200
    done = client.post(f"{URL}/confirm", json={"code": code(db, user, clock)}, headers=headers)
    assert done.status_code == 200, done.text
    clock.forward()
    return headers, raw, done.json()["recovery_codes"]


def refused(response, status, error):
    assert (response.status_code, response.json()["code"]) == (status, error), response.text


@pytest.mark.parametrize(
    "seconds, expected",
    [(59, "287082"), (1111111109, "081804"), (1111111111, "050471"), (1234567890, "005924"), (2000000000, "279037"),
     (20000000000, "353130")],
)  # fmt: skip
def test_codes_match_the_published_rfc_6238_values(seconds, expected):
    assert second_factor.code_at(b"12345678901234567890", seconds // 30) == expected


def test_the_setup_key_gives_the_codes_the_server_expects(client, test_db, admin, clock):
    import base64

    headers, _ = sign_in(client, ADMIN)
    setup = client.post(f"{URL}/setup", json={"password": PASSWORD}, headers=headers).json()
    assert f"secret={setup['key']}" in setup["uri"] and setup["uri"].startswith("otpauth://totp/")
    app_code = second_factor.code_at(base64.b32decode(setup["key"]), second_factor.step_of(clock.now))
    assert app_code == code(test_db, admin, clock)
    # The database alone does not reveal it.
    assert setup["key"] not in str(vars(test_db.get(UserSecondFactor, admin.id)))


def test_nothing_changes_until_the_first_code_is_confirmed(client, test_db, admin, clock):
    headers, _ = sign_in(client, ADMIN)
    assert client.get(METRICS, headers=headers).status_code == 200
    client.post(f"{URL}/setup", json={"password": PASSWORD}, headers=headers)
    refused(client.post(f"{URL}/confirm", json={"code": "000000"}, headers=headers), 400, "second_factor_code_refused")
    assert client.get(METRICS, headers=headers).status_code == 200
    assert client.get(URL, headers=headers).json() == {
        "enabled": False, "available": True, "required": False, "recovery_codes_left": 0}  # fmt: skip


def test_a_password_alone_is_not_enough_once_it_is_on(client, test_db, admin, clock):
    first, _, codes = turn_on(client, test_db, admin, clock)
    assert len(set(codes)) == 10
    assert client.get(METRICS, headers=first).status_code == 200

    second, raw = sign_in(client, ADMIN)  # someone with the password only
    assert client.get("/api/v1/auth/me", headers=second).json()["second_factor_due"] is True
    for method, path in [
        ("get", METRICS), ("get", "/api/v1/me/workspace"), ("get", "/api/v1/account/export"),
        ("post", "/api/v1/auth/change-password"), ("get", "/api/v1/auth/sessions"),
        ("post", "/api/v1/auth/sessions/revoke-others"), ("post", f"{URL}/setup"), ("post", f"{URL}/disable"),
        ("post", f"{URL}/recovery-codes"),
    ]:  # fmt: skip
        refused(getattr(client, method)(path, headers=second), 403, "second_factor_required")

    assert client.post(f"{URL}/verify", json={"code": code(test_db, admin, clock)}, headers=second).status_code == 204
    assert client.get(METRICS, headers=second).status_code == 200
    assert client.get("/api/v1/auth/me", headers=second).json()["second_factor_due"] is False
    # Renewing the session keeps it; a new sign-in does not inherit it.
    renewed = refresh(client, raw).json()["access_token"]
    assert client.get(METRICS, headers={"Authorization": f"Bearer {renewed}"}).status_code == 200
    third, _ = sign_in(client, ADMIN)
    refused(client.get(METRICS, headers=third), 403, "second_factor_required")


def test_a_code_works_once_and_only_near_its_time(client, test_db, admin, clock):
    turn_on(client, test_db, admin, clock)
    used = code(test_db, admin, clock)
    first, _ = sign_in(client, ADMIN)
    assert client.post(f"{URL}/verify", json={"code": used}, headers=first).status_code == 204
    second, _ = sign_in(client, ADMIN)
    refused(client.post(f"{URL}/verify", json={"code": used}, headers=second), 400, "second_factor_code_refused")

    clock.forward(30)
    late = code(test_db, admin, clock)
    clock.forward(30)  # one step late is accepted
    assert client.post(f"{URL}/verify", json={"code": late}, headers=second).status_code == 204
    old = code(test_db, admin, clock)
    clock.forward(60)  # two are not
    third, _ = sign_in(client, ADMIN)
    refused(client.post(f"{URL}/verify", json={"code": old}, headers=third), 400, "second_factor_code_refused")


def test_guessing_is_limited_for_the_account_not_the_session(client, test_db, admin, clock):
    turn_on(client, test_db, admin, clock)
    right = code(test_db, admin, clock)
    wrong = str((int(right) + 1) % 10**6).zfill(6)
    # Not one of the neighbouring valid codes by chance.
    factor = test_db.get(UserSecondFactor, admin.id)
    if second_factor._matching_step(second_factor.secret_for(admin.id, factor.salt), wrong, clock.now) is not None:
        wrong = str((int(right) + 2) % 10**6).zfill(6)
    sessions = [sign_in(client, ADMIN)[0] for _ in range(2)]
    for n in range(second_factor.ATTEMPTS_PER_WINDOW):
        answer = client.post(f"{URL}/verify", json={"code": wrong}, headers=sessions[n % 2])
        refused(answer, 400, "second_factor_code_refused")
    blocked = client.post(f"{URL}/verify", json={"code": right}, headers=sessions[0])
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0


def test_a_recovery_code_works_once(client, test_db, admin, clock):
    _, _, codes = turn_on(client, test_db, admin, clock)
    first, _ = sign_in(client, ADMIN)
    typed = codes[0].lower().replace("-", " ")
    assert client.post(f"{URL}/verify", json={"code": typed}, headers=first).status_code == 204
    assert client.get(URL, headers=first).json()["recovery_codes_left"] == 9
    assert test_db.scalar(select(AuditEvent).where(AuditEvent.action == "user.second_factor_recovery_used"))
    second, _ = sign_in(client, ADMIN)
    refused(client.post(f"{URL}/verify", json={"code": codes[0]}, headers=second), 400, "second_factor_code_refused")
    # Stored only as hashes.
    stored = test_db.scalars(select(SecondFactorRecoveryCode.code_hash)).all()
    assert not {c.replace("-", "") for c in codes} & set(stored)


def test_new_recovery_codes_replace_the_old_ones_and_need_the_app(client, test_db, admin, clock):
    headers, _, old = turn_on(client, test_db, admin, clock)
    refused(client.post(f"{URL}/recovery-codes", json={"code": old[0]}, headers=headers), 400,
            "second_factor_code_refused")  # fmt: skip
    new = client.post(f"{URL}/recovery-codes", json={"code": code(test_db, admin, clock)}, headers=headers).json()
    assert len(new["recovery_codes"]) == 10
    other, _ = sign_in(client, ADMIN)
    refused(client.post(f"{URL}/verify", json={"code": old[1]}, headers=other), 400, "second_factor_code_refused")
    assert client.post(f"{URL}/verify", json={"code": new["recovery_codes"][0]}, headers=other).status_code == 204


def test_turning_it_off_needs_the_password_and_a_code(client, test_db, admin, clock, monkeypatch):
    headers, _, _ = turn_on(client, test_db, admin, clock)

    def turn_off(password=PASSWORD, value=None):
        body = {"password": password, "code": value or code(test_db, admin, clock)}
        return client.post(f"{URL}/disable", json=body, headers=headers)

    assert turn_off(password="not-the-password").status_code == 400
    refused(turn_off(value="ABCDEFGH"), 400, "second_factor_code_refused")
    monkeypatch.setattr(settings, "ADMIN_SECOND_FACTOR_REQUIRED", True)
    refused(turn_off(), 409, "second_factor_not_allowed")
    monkeypatch.setattr(settings, "ADMIN_SECOND_FACTOR_REQUIRED", False)
    assert turn_off().status_code == 204
    other, _ = sign_in(client, ADMIN)
    assert client.get(METRICS, headers=other).status_code == 200


def test_when_required_administration_is_closed_until_it_is_set_up(client, test_db, admin, clock, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_SECOND_FACTOR_REQUIRED", True)
    headers, _ = sign_in(client, ADMIN)
    refused(client.get(METRICS, headers=headers), 403, "second_factor_setup_required")
    assert client.get("/api/v1/me/workspace", headers=headers).status_code == 200
    headers, _, _ = turn_on(client, test_db, admin, clock)
    assert client.get(METRICS, headers=headers).status_code == 200


def test_only_platform_administrators_set_it_up(client, test_db, admin, clock, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_SECOND_FACTOR_REQUIRED", True)
    make_user(test_db, "casey@example.com", roles=["job_seeker"], password=PASSWORD)
    headers, _ = sign_in(client, "casey@example.com")
    assert client.get(URL, headers=headers).json()["available"] is False
    assert client.get(URL, headers=headers).json()["required"] is False
    refused(client.post(f"{URL}/setup", json={"password": PASSWORD}, headers=headers), 409, "second_factor_not_allowed")
    assert client.get("/api/v1/me/workspace", headers=headers).status_code == 200


def test_setup_needs_the_password_and_the_server_key(client, test_db, admin, clock, monkeypatch):
    headers, _ = sign_in(client, ADMIN)
    assert client.post(f"{URL}/setup", json={"password": "wrong-password"}, headers=headers).status_code == 400
    monkeypatch.setattr(settings, "SECOND_FACTOR_KEY", None)
    assert client.get(URL, headers=headers).json()["available"] is False
    refused(client.post(f"{URL}/setup", json={"password": PASSWORD}, headers=headers), 503, "second_factor_unavailable")


def test_losing_the_server_key_never_opens_the_account(client, test_db, admin, clock, monkeypatch):
    _, _, codes = turn_on(client, test_db, admin, clock)
    monkeypatch.setattr(settings, "SECOND_FACTOR_KEY", None)
    headers, _ = sign_in(client, ADMIN)
    refused(client.get(METRICS, headers=headers), 403, "second_factor_required")
    refused(client.post(f"{URL}/verify", json={"code": "123456"}, headers=headers), 503, "second_factor_unavailable")
    # Recovery codes do not depend on it.
    assert client.post(f"{URL}/verify", json={"code": codes[0]}, headers=headers).status_code == 204


def test_the_operator_reset_signs_out_and_is_audited(client, test_db, admin, clock, capsys):
    headers, _, codes = turn_on(client, test_db, admin, clock)
    make_session = sessionmaker(bind=test_db.get_bind())
    argv = [ADMIN, "--reason", "Lost phone, identity checked by call", "--operator", "Jane Doe", "--yes"]
    reset = dict(
        argv=argv, session_factory=make_session, verb="reset two-step sign-in", done="two-step sign-in removed:"
    )
    assert run_script(reset_second_factor.reset, **reset) == 0
    assert "Done: two-step sign-in removed: user" in capsys.readouterr().out
    test_db.expire_all()
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    assert test_db.scalar(select(func.count()).select_from(SecondFactorRecoveryCode)) == 0
    event = test_db.scalar(select(AuditEvent).where(AuditEvent.action == "user.second_factor_reset"))
    assert event.details["operator"] == "Jane Doe"
    assert test_db.scalar(select(func.count()).select_from(RefreshTokenFamily).where(
        RefreshTokenFamily.revoked_at.is_(None))) == 0  # fmt: skip
    assert run_script(reset_second_factor.reset, **reset) == 1
    assert "has no second factor" in capsys.readouterr().out


def test_no_secret_or_code_is_logged(client, test_db, admin, clock, log_capture):
    headers, _ = sign_in(client, ADMIN)
    setup = client.post(f"{URL}/setup", json={"password": PASSWORD}, headers=headers).json()
    value = code(test_db, admin, clock)
    codes = client.post(f"{URL}/confirm", json={"code": value}, headers=headers).json()["recovery_codes"]
    client.post(f"{URL}/verify", json={"code": "not-a-code-9"}, headers=headers)
    for secret in (setup["key"], value, "not-a-code-9", *codes):
        assert secret not in log_capture.text
