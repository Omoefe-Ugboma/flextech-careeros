"""
Signed-in devices: listing and revoking one's own sessions, and access
tokens bound to their session (refused as soon as it is revoked).

Synthetic users only.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.models.audit_event import AuditEvent
from app.models.refresh_token_family import RefreshTokenFamily
from app.models.user import User
from app.services.auth.devices import device_label
from app.services.auth.password import hash_password
from app.services.auth.token import create_access_token, decode_access_token

PASSWORD = "Synthetic-pass-123"
FIREFOX_LINUX = "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"
CHROME_WINDOWS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
SAFARI_IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
)


def make_user(test_db, email="devices@example.com") -> User:
    user = User(email=email, hashed_password=hash_password(PASSWORD), is_active=True, is_verified=True)
    test_db.add(user)
    test_db.commit()
    return user


def sign_in(client, email="devices@example.com", agent=FIREFOX_LINUX) -> tuple[dict, str]:
    """Returns (Authorization header, raw refresh token) for a new session."""
    client.cookies.clear()
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": PASSWORD},
        headers={"User-Agent": agent},
    )
    assert response.status_code == 200, response.text
    refresh = response.cookies.get("refresh_token")
    assert refresh
    client.cookies.clear()
    return {"Authorization": f"Bearer {response.json()['access_token']}"}, refresh


def refresh(client, raw):
    client.cookies.clear()
    client.cookies.set("refresh_token", raw, path="/api/v1/auth")
    try:
        return client.post("/api/v1/auth/refresh")
    finally:
        client.cookies.clear()


# --- Device labels --------------------------------------------------------


@pytest.mark.parametrize(
    "agent, label",
    [
        (FIREFOX_LINUX, "Firefox on Linux"),
        (CHROME_WINDOWS, "Chrome on Windows"),
        (SAFARI_IPHONE, "Safari on iOS"),
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36 Edg/131.0",
            "Edge on Windows",
        ),
        (
            "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36",
            "Chrome on Android",
        ),
        ("curl/8.0", "Unknown device"),
        ("", "Unknown device"),
        (None, "Unknown device"),
    ],
)
def test_device_label_keeps_only_browser_and_system(agent, label):
    assert device_label(agent) == label


# --- Session-bound access tokens --------------------------------------------


def test_sign_in_binds_the_access_token_to_its_session(client, test_db):
    user = make_user(test_db)
    headers, _ = sign_in(client)

    payload = decode_access_token(headers["Authorization"].split()[1])
    family = test_db.query(RefreshTokenFamily).filter_by(user_id=user.id).one()
    assert payload["sid"] == family.id
    assert family.device_label == "Firefox on Linux"


def test_refresh_keeps_the_binding_and_records_last_use(client, test_db):
    make_user(test_db)
    _, raw = sign_in(client)

    response = refresh(client, raw)
    assert response.status_code == 200

    family = test_db.query(RefreshTokenFamily).populate_existing().one()
    assert decode_access_token(response.json()["access_token"])["sid"] == family.id
    assert family.last_used_at is not None


def test_access_token_stops_working_once_its_session_is_signed_out(client, test_db):
    make_user(test_db)
    headers, raw = sign_in(client)
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200

    client.cookies.set("refresh_token", raw, path="/api/v1/auth")
    assert client.post("/api/v1/auth/logout").status_code in (200, 204)
    client.cookies.clear()

    # Before sessions were bound this token kept working until it expired.
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_password_change_ends_every_access_token_at_once(client, test_db):
    make_user(test_db)
    laptop, _ = sign_in(client)
    phone, _ = sign_in(client, agent=SAFARI_IPHONE)

    response = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": PASSWORD, "new_password": "Another-synthetic-pass-456"},
        headers=laptop,
    )
    assert response.status_code == 204
    assert client.get("/api/v1/auth/me", headers=laptop).status_code == 401
    assert client.get("/api/v1/auth/me", headers=phone).status_code == 401


def test_a_token_naming_another_users_session_is_refused(client, test_db):
    make_user(test_db)
    other = make_user(test_db, "someone-else@example.com")
    sign_in(client)
    family = test_db.query(RefreshTokenFamily).one()

    forged_binding = create_access_token(other.id, family.id)
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged_binding}"})
    assert response.status_code == 401


def test_a_token_for_an_unknown_or_expired_session_is_refused(client, test_db):
    user = make_user(test_db)
    unknown = create_access_token(user.id, 999_999)
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {unknown}"}).status_code == 401

    headers, _ = sign_in(client)
    family = test_db.query(RefreshTokenFamily).one()
    family.absolute_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    test_db.commit()
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_a_non_numeric_session_claim_is_refused(client, test_db):
    import jwt

    from app.core.config import settings

    user = make_user(test_db)
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {"sub": str(user.id), "iat": now, "exp": now + timedelta(minutes=5), "type": "access", "sid": "x"},
        settings.JWT_SECRET_KEY,
        algorithm="HS256",
    )
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


# --- Listing ----------------------------------------------------------------


def test_list_shows_only_my_active_sessions_and_marks_this_one(client, test_db):
    make_user(test_db)
    make_user(test_db, "someone-else@example.com")
    sign_in(client, "someone-else@example.com", CHROME_WINDOWS)
    _, old_raw = sign_in(client, agent=SAFARI_IPHONE)
    headers, _ = sign_in(client, agent=FIREFOX_LINUX)

    # An ended session is not listed.
    client.cookies.set("refresh_token", old_raw, path="/api/v1/auth")
    client.post("/api/v1/auth/logout")
    client.cookies.clear()
    sign_in(client, agent=CHROME_WINDOWS)

    response = client.get("/api/v1/auth/sessions", headers=headers)
    assert response.status_code == 200
    sessions = response.json()
    assert [s["device_label"] for s in sessions] == ["Chrome on Windows", "Firefox on Linux"]
    assert [s["current"] for s in sessions] == [False, True]
    assert set(sessions[0]) == {"id", "device_label", "created_at", "last_used_at", "expires_at", "current"}


def test_listing_requires_sign_in(client):
    assert client.get("/api/v1/auth/sessions").status_code == 401


# --- Revoking ---------------------------------------------------------------


def test_revoke_one_other_session(client, test_db):
    user = make_user(test_db)
    _, phone_raw = sign_in(client, agent=SAFARI_IPHONE)
    phone_id = test_db.query(RefreshTokenFamily).one().id
    laptop, _ = sign_in(client)

    response = client.delete(f"/api/v1/auth/sessions/{phone_id}", headers=laptop)
    assert response.status_code == 204

    assert refresh(client, phone_raw).status_code == 401
    assert client.get("/api/v1/auth/me", headers=laptop).status_code == 200
    family = test_db.get(RefreshTokenFamily, phone_id, populate_existing=True)
    assert family.revoked_reason == "user_revoked"

    event = test_db.query(AuditEvent).filter_by(action="user.sessions_revoked").one()
    assert event.actor_user_id == user.id and event.subject_user_id == user.id
    assert event.details == {"scope": "one", "session_id": phone_id, "count": 1}


def test_another_users_session_cannot_be_revoked_and_is_not_disclosed(client, test_db):
    make_user(test_db)
    make_user(test_db, "someone-else@example.com")
    sign_in(client, "someone-else@example.com", CHROME_WINDOWS)
    theirs = test_db.query(RefreshTokenFamily).one().id
    mine, _ = sign_in(client)

    for session_id in (theirs, 999_999):
        response = client.delete(f"/api/v1/auth/sessions/{session_id}", headers=mine)
        assert response.status_code == 404
        assert response.json()["detail"] == "Session not found."
    assert test_db.get(RefreshTokenFamily, theirs, populate_existing=True).revoked_at is None
    assert test_db.query(AuditEvent).filter_by(action="user.sessions_revoked").count() == 0


def test_revoking_an_ended_session_answers_404(client, test_db):
    make_user(test_db)
    headers, _ = sign_in(client)
    _, other_raw = sign_in(client, agent=SAFARI_IPHONE)
    other_id = max(f.id for f in test_db.query(RefreshTokenFamily).all())

    assert client.delete(f"/api/v1/auth/sessions/{other_id}", headers=headers).status_code == 204
    assert client.delete(f"/api/v1/auth/sessions/{other_id}", headers=headers).status_code == 404


def test_revoking_this_session_signs_it_out(client, test_db):
    make_user(test_db)
    headers, _ = sign_in(client)
    this_id = test_db.query(RefreshTokenFamily).one().id

    response = client.delete(f"/api/v1/auth/sessions/{this_id}", headers=headers)
    assert response.status_code == 204
    assert "refresh_token=" in response.headers.get("set-cookie", "")
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_sign_out_other_devices_keeps_this_one(client, test_db):
    make_user(test_db)
    _, phone_raw = sign_in(client, agent=SAFARI_IPHONE)
    tablet, _ = sign_in(client, agent=CHROME_WINDOWS)
    laptop, laptop_raw = sign_in(client)

    response = client.post("/api/v1/auth/sessions/revoke-others", headers=laptop)
    assert response.status_code == 200
    assert response.json() == {"revoked": 2}

    assert client.get("/api/v1/auth/me", headers=laptop).status_code == 200
    assert refresh(client, laptop_raw).status_code == 200
    assert client.get("/api/v1/auth/me", headers=tablet).status_code == 401
    assert refresh(client, phone_raw).status_code == 401

    event = test_db.query(AuditEvent).filter_by(action="user.sessions_revoked").one()
    assert event.details == {"scope": "others", "count": 2}

    # Nothing left to sign out: no change, no audit event.
    again = client.post("/api/v1/auth/sessions/revoke-others", headers=laptop)
    assert again.json() == {"revoked": 0}
    assert test_db.query(AuditEvent).filter_by(action="user.sessions_revoked").count() == 1


def test_sign_out_other_devices_needs_a_bound_session(client, test_db):
    user = make_user(test_db)
    sign_in(client)
    unbound = {"Authorization": f"Bearer {create_access_token(user.id)}"}

    response = client.post("/api/v1/auth/sessions/revoke-others", headers=unbound)
    assert response.status_code == 409
    assert test_db.query(RefreshTokenFamily).filter(RefreshTokenFamily.revoked_at.is_(None)).count() == 1


def test_no_ip_address_or_raw_user_agent_is_stored(client, test_db):
    make_user(test_db)
    sign_in(client, agent=FIREFOX_LINUX + " SyntheticMarker/1.0")
    family = test_db.query(RefreshTokenFamily).one()
    stored = " ".join(str(getattr(family, column.key)) for column in RefreshTokenFamily.__table__.columns)
    assert "SyntheticMarker" not in stored
    assert "testclient" not in stored and "127.0.0.1" not in stored
