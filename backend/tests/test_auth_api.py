from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.email_verification_token import EmailVerificationToken
from app.services.auth.email_verification import hash_verification_token
from app.services.email import EmailDeliveryError

from app.core.database import get_db
from app.main import app
from app.models.password_reset_token import PasswordResetToken
from app.models.refresh_token import RefreshToken
from app.models.refresh_token_family import RefreshTokenFamily
from app.models.user import User
from app.models.user_role import UserRole
from app.services.auth.email_verification import (
    create_verification_token,
    hash_verification_token,
)
from app.services.auth.password import hash_password, verify_password
from app.services.auth.password_reset import (
    create_password_reset_token,
    hash_password_reset_token,
)
from app.services.auth.refresh import hash_refresh_token
from app.services.email import EmailDeliveryError

def create_client(test_db):
    def override_get_db():
        yield test_db

    app.dependency_overrides[get_db] = override_get_db

    return TestClient(app)


def verify_test_user(test_db, email):
    user = test_db.query(User).filter_by(email=email).first()
    assert user is not None

    user.is_verified = True
    test_db.commit()

    return user


def test_forgot_password_returns_generic_response_for_unknown_email(client):
    response = client.post(
        "/api/v1/auth/forgot-password",
        json={
            "email": "unknown@example.com",
        },
    )

    assert response.status_code == 200

    assert response.json() == {
        "message": (
            "If an account exists with that email, "
            "password reset instructions will be sent."
        )
    }



def test_forgot_password_returns_generic_response_for_inactive_user(
    client,
    test_db,
):
    email = "inactive-reset@example.com"

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPassword123",
        },
    )

    user = test_db.query(User).filter_by(email=email).first()
    assert user is not None

    user.is_active = False
    test_db.commit()

    response = client.post(
        "/api/v1/auth/forgot-password",
        json={"email": email},
    )

    assert response.status_code == 200
    assert response.json() == {
        "message": (
            "If an account exists with that email, "
            "password reset instructions will be sent."
        )
    }

    token_count = test_db.query(PasswordResetToken).filter_by(
        user_id=user.id
    ).count()

    assert token_count == 0



def test_register_endpoint(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "apiuser@example.com",
            "password": "StrongPassword123",
        },
    )

    assert response.status_code == 201

    # The generic answer (Phase 3): the same for new and existing
    # addresses; no account details, password or token.
    assert response.json() == {
        "message": auth_api.REGISTRATION_ACCEPTED,
        "verification_email_sent": True,
    }
    assert "StrongPassword123" not in response.text


def test_register_reports_when_verification_email_was_sent(
    client,
    monkeypatch,
):
    monkeypatch.setattr(
        "app.api.auth.send_verification_email",
        lambda **kwargs: None,
    )

    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "emailsent@example.com",
            "password": "StrongPassword123",
        },
    )

    assert response.status_code == 201
    assert response.json()["verification_email_sent"] is True


def test_register_never_claims_an_undelivered_email_was_sent(
    client,
    test_db,
    monkeypatch,
):
    def failing_send(**kwargs):
        raise EmailDeliveryError("Simulated provider failure")

    monkeypatch.setattr(
        "app.api.auth.send_verification_email",
        failing_send,
    )

    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "emailnotsent@example.com",
            "password": "StrongPassword123",
        },
    )

    # The account still exists (the user can resend later), but the
    # response says honestly that no email went out.
    assert response.status_code == 201
    assert response.json()["verification_email_sent"] is False
    assert test_db.query(User).filter_by(
        email="emailnotsent@example.com"
    ).count() == 1


def test_duplicate_registration_gets_the_same_answer_and_notifies_the_owner(client, test_db, monkeypatch):
    notices = []
    monkeypatch.setattr(auth_api, "send_registration_notice_email", lambda **kw: notices.append(kw))
    payload = {
        "full_name": "Test User",
        "email": "duplicateapi@example.com",
        "password": "StrongPassword123",
    }

    first_response = client.post("/api/v1/auth/register", json=payload)
    second_response = client.post(
        "/api/v1/auth/register",
        json={**payload, "full_name": "Someone Else", "email": "DuplicateAPI@Example.com"},
    )

    # Indistinguishable answers: registration cannot reveal accounts.
    assert first_response.status_code == second_response.status_code == 201
    assert first_response.json() == second_response.json()

    # Nothing new was created or changed; the owner was told instead.
    [user] = test_db.query(User).filter_by(email="duplicateapi@example.com").all()
    assert user.full_name == "Test User"
    assert notices == [{
        "recipient": "duplicateapi@example.com",
        "recipient_name": "Test User",
        "kind": "account",
        "attempted_admin_email": None,
    }]


def test_login_endpoint(client, test_db):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "loginapi@example.com",
            "password": "StrongPassword123",
        },
    )
    verify_test_user(test_db, "loginapi@example.com")

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "loginapi@example.com",
            "password": "StrongPassword123",
        },
    )

    assert response.status_code == 200
    assert "access_token" in response.json()
    assert response.json()["token_type"] == "bearer"


def test_login_rejects_wrong_password(client):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "wrongpassword@example.com",
            "password": "StrongPassword123",
        },
    )

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "wrongpassword@example.com",
            "password": "IncorrectPassword123",
        },
    )

    assert response.status_code == 401


def test_me_endpoint_requires_authentication(client):
    response = client.get("/api/v1/auth/me")

    assert response.status_code == 401


def test_me_endpoint_returns_authenticated_user(client, test_db):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "profileapi@example.com",
            "password": "StrongPassword123",
        },
    )

    verify_test_user(test_db, "profileapi@example.com")

    login_response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "profileapi@example.com",
            "password": "StrongPassword123",
        },
    )

    token = login_response.json()["access_token"]

    response = client.get(
        "/api/v1/auth/me",
        headers={
            "Authorization": f"Bearer {token}",
        },
    )

    assert response.status_code == 200
    assert response.json()["email"] == "profileapi@example.com"
    assert "hashed_password" not in response.json()



def test_login_sets_httponly_refresh_cookie(client, test_db):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "cookieuser@example.com",
            "password": "StrongPassword123",
        },
    )
    verify_test_user(test_db, "cookieuser@example.com")
    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "cookieuser@example.com",
            "password": "StrongPassword123",
        },
    )

    assert response.status_code == 200
    assert "refresh_token" in response.cookies

    set_cookie = response.headers.get("set-cookie", "").lower()
    assert "httponly" in set_cookie


def test_refresh_endpoint_returns_new_access_token(client, test_db):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "refreshapi@example.com",
            "password": "StrongPassword123",
        },
    )

    verify_test_user(test_db, "refreshapi@example.com")

    client.post(
        "/api/v1/auth/login",
        json={
            "email": "refreshapi@example.com",
            "password": "StrongPassword123",
        },
    )

    response = client.post("/api/v1/auth/refresh")

    assert response.status_code == 200
    assert "access_token" in response.json()
    assert response.json()["token_type"] == "bearer"

def test_forgot_password_creates_reset_token(client, test_db):
    email = "resetuser@example.com"

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPassword123",
        },
    )

    user = test_db.query(User).filter_by(email=email).first()
    assert user is not None

    response = client.post(
        "/api/v1/auth/forgot-password",
        json={"email": email},
    )

    assert response.status_code == 200

    token_record = test_db.query(
        PasswordResetToken
    ).filter_by(user_id=user.id).first()

    assert token_record is not None
    assert token_record.used_at is None

def test_forgot_password_sends_reset_email(
    client,
    test_db,
    monkeypatch,
):
    email = "emaildelivery@example.com"
    captured = {}

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPassword123",
        },
    )

    def mock_send_password_reset_email(
        recipient,
        recipient_name,
        reset_token,
    ):
        captured["recipient"] = recipient
        captured["recipient_name"] = recipient_name
        captured["reset_token"] = reset_token

    monkeypatch.setattr(
        "app.api.auth.send_password_reset_email",
        mock_send_password_reset_email,
    )

    response = client.post(
        "/api/v1/auth/forgot-password",
        json={"email": email},
    )

    user = test_db.query(User).filter_by(email=email).first()

    token_record = test_db.query(
        PasswordResetToken
    ).filter_by(user_id=user.id).first()

    assert response.status_code == 200
    assert captured["recipient"] == email
    assert captured["recipient_name"] == "Test User"  # the name given at registration
    assert captured["reset_token"]
    assert token_record.token_hash == hash_password_reset_token(
        captured["reset_token"]
    )

def test_reset_password_rejects_invalid_token(client):
    response = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": "invalid-reset-token",
            "new_password": "NewStrongPassword456",
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "Password reset link is invalid or expired."
    )


def test_reset_password_rejects_expired_token(client, test_db):
    email = "expiredreset@example.com"

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPassword123",
        },
    )

    user = test_db.query(User).filter_by(email=email).first()
    assert user is not None

    reset_token = create_password_reset_token(
        test_db,
        user.id,
    )

    token_record = test_db.query(PasswordResetToken).filter_by(
        user_id=user.id,
    ).first()

    assert token_record is not None

    token_record.expires_at = (
        datetime.now(timezone.utc) - timedelta(minutes=5)
    )
    test_db.commit()

    response = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": reset_token,
            "new_password": "NewStrongPassword456",
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "Password reset link is invalid or expired."
    )



def test_reset_password_successfully_updates_user_password(
    client,
    test_db,
):
    email = "successfulreset@example.com"
    old_password = "StrongPassword123"
    new_password = "NewStrongPassword456"

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": old_password,
        },
    )

    user = test_db.query(User).filter_by(email=email).first()
    assert user is not None

    reset_token = create_password_reset_token(
        test_db,
        user.id,
    )

    response = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": reset_token,
            "new_password": new_password,
        },
    )

    assert response.status_code == 200

    test_db.refresh(user)

    assert verify_password(
        new_password,
        user.hashed_password,
    )

    assert not verify_password(
        old_password,
        user.hashed_password,
    )


def test_reset_password_revokes_refresh_tokens_through_api(client, test_db):
    email = "resetrevokesessions@example.com"

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPassword123",
        },
    )

    user = test_db.query(User).filter_by(email=email).first()
    assert user is not None

    family = RefreshTokenFamily(
        user_id=user.id,
        absolute_expires_at=datetime.now(timezone.utc) + timedelta(days=30),
    )
    test_db.add(family)
    test_db.flush()

    refresh_token = RefreshToken(
        user_id=user.id,
        family_id=family.id,
        state="active",
        token_hash="test-reset-api-refresh-token-hash",
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        is_revoked=False,
    )
    test_db.add(refresh_token)

    reset_token = create_password_reset_token(test_db, user.id)
    test_db.commit()

    response = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": reset_token,
            "new_password": "NewStrongPassword456",
        },
    )

    assert response.status_code == 200

    test_db.refresh(refresh_token)
    assert refresh_token.is_revoked is True

def test_refresh_endpoint_replaces_old_cookie(client, test_db):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "rotationapi@example.com",
            "password": "StrongPassword123",
        },
    )

    verify_test_user(test_db, "rotationapi@example.com")

    client.post(
        "/api/v1/auth/login",
        json={
            "email": "rotationapi@example.com",
            "password": "StrongPassword123",
        },
    )

    old_token = client.cookies.get("refresh_token")

    response = client.post("/api/v1/auth/refresh")

    new_token = client.cookies.get("refresh_token")

    assert response.status_code == 200
    assert old_token is not None
    assert new_token is not None
    assert new_token != old_token


def test_refresh_endpoint_rotates_old_token_once_new_one_is_used(client, test_db):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "revocationapi@example.com",
            "password": "StrongPassword123",
        },
    )

    verify_test_user(test_db, "revocationapi@example.com")

    client.post(
        "/api/v1/auth/login",
        json={
            "email": "revocationapi@example.com",
            "password": "StrongPassword123",
        },
    )

    old_token = client.cookies.get("refresh_token")

    response = client.post("/api/v1/auth/refresh")

    assert response.status_code == 200

    # Phase 3.7: the new token is pending until the browser uses it; the
    # old one stays active, so a lost response doesn't sign the user out.
    old_record = test_db.query(RefreshToken).filter_by(
        token_hash=hash_refresh_token(old_token)
    ).populate_existing().first()

    assert old_record is not None
    assert (old_record.state, old_record.is_revoked) == ("active", False)

    # Using the new cookie confirms it and rotates the old token.
    response = client.post("/api/v1/auth/refresh")
    assert response.status_code == 200

    old_record = test_db.query(RefreshToken).filter_by(
        token_hash=hash_refresh_token(old_token)
    ).populate_existing().first()

    assert (old_record.state, old_record.is_revoked) == ("rotated", True)


def test_refresh_endpoint_rejects_missing_cookie(client):
    client.cookies.clear()

    response = client.post("/api/v1/auth/refresh")

    assert response.status_code == 401


def test_refresh_endpoint_rejects_invalid_cookie(client):
    client.cookies.set(
        "refresh_token",
        "invalid-refresh-token",
        path="/api/v1/auth",
    )

    response = client.post("/api/v1/auth/refresh")

    assert response.status_code == 401

def test_logout_revokes_refresh_token(client, test_db):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "logoutapi@example.com",
            "password": "StrongPassword123",
        },
    )

    verify_test_user(test_db, "logoutapi@example.com")

    client.post(
        "/api/v1/auth/login",
        json={
            "email": "logoutapi@example.com",
            "password": "StrongPassword123",
        },
    )

    old_token = client.cookies.get("refresh_token")

    response = client.post("/api/v1/auth/logout")

    assert response.status_code == 204

    token_record = test_db.query(RefreshToken).filter_by(
        token_hash=hash_refresh_token(old_token)
    ).first()

    assert token_record is not None
    assert token_record.is_revoked is True


def test_logout_clears_refresh_cookie(client, test_db):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "logoutcookie@example.com",
            "password": "StrongPassword123",
        },
    )

    verify_test_user(test_db, "logoutcookie@example.com")

    client.post(
        "/api/v1/auth/login",
        json={
            "email": "logoutcookie@example.com",
            "password": "StrongPassword123",
        },
    )

    response = client.post("/api/v1/auth/logout")

    assert response.status_code == 204

    set_cookie = response.headers.get("set-cookie", "").lower()

    assert "refresh_token=" in set_cookie
    assert "max-age=0" in set_cookie


def test_logout_without_cookie_succeeds(client):
    client.cookies.clear()

    response = client.post("/api/v1/auth/logout")

    assert response.status_code == 204


def test_logout_prevents_refresh_token_reuse(client, test_db):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "logoutreuse@example.com",
            "password": "StrongPassword123",
        },
    )

    verify_test_user(test_db, "logoutreuse@example.com")

    client.post(
        "/api/v1/auth/login",
        json={
            "email": "logoutreuse@example.com",
            "password": "StrongPassword123",
        },
    )

    old_token = client.cookies.get("refresh_token")

    logout_response = client.post("/api/v1/auth/logout")

    assert logout_response.status_code == 204

    client.cookies.set(
        "refresh_token",
        old_token,
        path="/api/v1/auth",
    )

    refresh_response = client.post("/api/v1/auth/refresh")

    assert refresh_response.status_code == 401

def test_login_rejects_unverified_email(client, test_db):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "unverifiedapi@example.com",
            "password": "StrongPassword123",
        },
    )

    user = test_db.query(User).filter_by(
        email="unverifiedapi@example.com"
    ).first()

    assert user is not None
    assert user.is_verified is False

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "unverifiedapi@example.com",
            "password": "StrongPassword123",
        },
    )

    assert response.status_code == 403
    assert "access_token" not in response.json()
    assert "refresh_token" not in response.cookies

def test_verify_email_endpoint(client, test_db):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "verifyapi@example.com",
            "password": "StrongPassword123",
        },
    )

    user = test_db.query(User).filter_by(
        email="verifyapi@example.com"
    ).first()

    assert user is not None
    assert user.is_verified is False

    verification_token = create_verification_token(
        test_db,
        user.id,
    )
    test_db.commit()

    response = client.post(
        "/api/v1/auth/verify-email",
        json={
            "token": verification_token,
        },
    )

    assert response.status_code == 200
    assert response.json()["email"] == "verifyapi@example.com"
    assert response.json()["is_verified"] is True

    test_db.refresh(user)
    assert user.is_verified is True

def test_verify_email_rejects_invalid_token(client):
    response = client.post(
        "/api/v1/auth/verify-email",
        json={
            "token": "this-is-an-invalid-token",
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "Verification link is invalid or expired."
    )

def test_verify_email_rejects_expired_token(client, test_db):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "expiredverify@example.com",
            "password": "StrongPassword123",
        },
    )

    user = test_db.query(User).filter_by(
        email="expiredverify@example.com"
    ).first()

    assert user is not None

    verification_token = create_verification_token(
        test_db,
        user.id,
    )
    test_db.commit()

    token_record = test_db.query(
        EmailVerificationToken
    ).filter_by(
        token_hash=hash_verification_token(verification_token)
    ).first()

    assert token_record is not None

    token_record.expires_at = (
        datetime.now(timezone.utc) - timedelta(hours=1)
    )
    test_db.commit()

    response = client.post(
        "/api/v1/auth/verify-email",
        json={
            "token": verification_token,
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "Verification link is invalid or expired."
    )

    test_db.refresh(user)
    assert user.is_verified is False

def test_verify_email_rejects_reused_token(client, test_db):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": "reusedverify@example.com",
            "password": "StrongPassword123",
        },
    )

    user = test_db.query(User).filter_by(
        email="reusedverify@example.com"
    ).first()

    assert user is not None

    verification_token = create_verification_token(
        test_db,
        user.id,
    )
    test_db.commit()

    first_response = client.post(
        "/api/v1/auth/verify-email",
        json={
            "token": verification_token,
        },
    )

    assert first_response.status_code == 200
    assert first_response.json()["is_verified"] is True

    second_response = client.post(
        "/api/v1/auth/verify-email",
        json={
            "token": verification_token,
        },
    )

    assert second_response.status_code == 400
    assert second_response.json()["detail"] == (
        "Verification link is invalid or expired."
    )

def test_resend_verification_endpoint_returns_generic_response(
    client,
    test_db,
):
    response = client.post(
        "/api/v1/auth/resend-verification",
        json={
            "email": "resenduser@example.com",
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "message": (
            "If an eligible account exists, "
            "verification instructions will be sent."
        )
    }


def test_resend_verification_endpoint_for_unverified_user(
    client,
    test_db,
):
    email = "unverifiedresend@example.com"

    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPassword123",
        },
    )

    assert register_response.status_code == 201

    user = test_db.query(User).filter_by(email=email).first()
    assert user is not None
    assert user.is_verified is False

    original_token = test_db.query(
        EmailVerificationToken
    ).filter_by(
        user_id=user.id
    ).first()

    assert original_token is not None

    original_token.created_at = (
        datetime.now(timezone.utc) - timedelta(minutes=2)
    )

    test_db.commit()


    response = client.post(
        "/api/v1/auth/resend-verification",
        json={"email": email},
    )

    assert response.status_code == 200
    assert response.json() == {
        "message": (
            "If an eligible account exists, "
            "verification instructions will be sent."
        )
    }

    tokens = test_db.query(EmailVerificationToken).filter_by(
        user_id=user.id
    ).all()

    assert len(tokens) == 2


def test_reset_password_rejects_reused_token(client, test_db):
    email = "reusedtoken@example.com"

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPassword123",
        },
    )

    user = test_db.query(User).filter_by(email=email).first()
    assert user is not None

    reset_token = create_password_reset_token(
        test_db,
        user.id,
    )

    first_response = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": reset_token,
            "new_password": "FirstNewPassword456",
        },
    )

    assert first_response.status_code == 200

    second_response = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": reset_token,
            "new_password": "SecondNewPassword789",
        },
    )

    assert second_response.status_code == 400
    assert second_response.json()["detail"] == (
        "Password reset link is invalid or expired."
    )


def test_resend_verification_invalidates_previous_token(
    client,
    test_db,
):
    email = "invalidateprevious@example.com"

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPassword123",
        },
    )

    user = test_db.query(User).filter_by(email=email).first()
    assert user is not None

    previous_token = test_db.query(
        EmailVerificationToken
    ).filter_by(
        user_id=user.id
    ).first()

    assert previous_token is not None

    previous_token.created_at = (
        datetime.now(timezone.utc) - timedelta(minutes=2)
    )
    test_db.commit()

    response = client.post(
        "/api/v1/auth/resend-verification",
        json={"email": email},
    )

    assert response.status_code == 200

    test_db.refresh(previous_token)
    assert previous_token.used_at is not None

def test_resend_verification_cooldown_returns_generic_response(
    client,
    test_db,
):
    email = "cooldownresend@example.com"

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPassword123",
        },
    )

    response = client.post(
        "/api/v1/auth/resend-verification",
        json={"email": email},
    )

    assert response.status_code == 200
    assert response.json() == {
        "message": (
            "If an eligible account exists, "
            "verification instructions will be sent."
        )
    }

    user = test_db.query(User).filter_by(email=email).first()
    assert user is not None

    tokens = test_db.query(EmailVerificationToken).filter_by(
        user_id=user.id
    ).all()

    assert len(tokens) == 1

def test_resend_verification_for_verified_user_returns_generic_response(
    client,
    test_db,
):
    email = "verifiedresend@example.com"

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPassword123",
        },
    )

    user = verify_test_user(test_db, email)

    response = client.post(
        "/api/v1/auth/resend-verification",
        json={"email": email},
    )

    assert response.status_code == 200
    assert response.json() == {
        "message": (
            "If an eligible account exists, "
            "verification instructions will be sent."
        )
    }

    tokens = test_db.query(EmailVerificationToken).filter_by(
        user_id=user.id
    ).all()

    assert len(tokens) == 1

def test_resend_verification_for_inactive_user_returns_generic_response(
    client,
    test_db,
):
    email = "inactiveresend@example.com"

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPassword123",
        },
    )

    user = test_db.query(User).filter_by(email=email).first()
    assert user is not None

    user.is_active = False
    test_db.commit()

    response = client.post(
        "/api/v1/auth/resend-verification",
        json={"email": email},
    )

    assert response.status_code == 200
    assert response.json() == {
        "message": (
            "If an eligible account exists, "
            "verification instructions will be sent."
        )
    }

    tokens = test_db.query(EmailVerificationToken).filter_by(
        user_id=user.id
    ).all()

    assert len(tokens) == 1

def test_forgot_password_handles_email_delivery_failure(
    client,
    test_db,
    monkeypatch,
):
    email = "deliveryfailure@example.com"

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPassword123",
        },
    )

    def mock_failed_email_delivery(**kwargs):
        raise EmailDeliveryError("Simulated provider failure")

    monkeypatch.setattr(
        "app.api.auth.send_password_reset_email",
        mock_failed_email_delivery,
    )

    response = client.post(
        "/api/v1/auth/forgot-password",
        json={"email": email},
    )

    user = test_db.query(User).filter_by(email=email).first()

    token_record = test_db.query(
        PasswordResetToken
    ).filter_by(user_id=user.id).first()

    assert response.status_code == 200
    assert "message" in response.json()
    assert token_record is not None
    assert token_record.used_at is None

def test_resend_verification_sends_email(
    client,
    test_db,
    monkeypatch,
):
    email = "resenddelivery@example.com"
    captured_email = {}

    def mock_send_verification_email(**kwargs):
        captured_email.update(kwargs)

    monkeypatch.setattr(
        "app.api.auth.send_verification_email",
        mock_send_verification_email,
    )

    # Register an unverified user.
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPassword123",
        },
    )

    user = test_db.query(User).filter_by(
        email=email
    ).first()

    assert user is not None

    # Move the original token outside the resend cooldown.
    original_token = test_db.query(
        EmailVerificationToken
    ).filter_by(
        user_id=user.id
    ).first()

    assert original_token is not None

    original_token.created_at = (
        datetime.now(timezone.utc) - timedelta(minutes=2)
    )
    test_db.commit()

    response = client.post(
        "/api/v1/auth/resend-verification",
        json={"email": email},
    )

    assert response.status_code == 200

    # Confirm the email service was called correctly.
    assert captured_email["recipient"] == email
    assert captured_email["recipient_name"] == "resenddelivery"
    assert captured_email["verification_token"]

    # Confirm the raw token matches the hashed database token.
    stored_token = test_db.query(
        EmailVerificationToken
    ).filter_by(
        user_id=user.id,
        token_hash=hash_verification_token(
            captured_email["verification_token"]
        ),
    ).first()

    assert stored_token is not None

    # The API must never expose the raw verification token.
    assert captured_email["verification_token"] not in response.text

def test_resend_verification_handles_email_delivery_failure(
    client,
    test_db,
    monkeypatch,
):
    email = "resendfailure@example.com"

    def mock_send_verification_email(**kwargs):
        raise EmailDeliveryError("Simulated email failure")

    monkeypatch.setattr(
        "app.api.auth.send_verification_email",
        mock_send_verification_email,
    )

    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Test User",
            "email": email,
            "password": "StrongPassword123",
        },
    )

    user = test_db.query(User).filter_by(
        email=email
    ).first()

    assert user is not None

    original_token = test_db.query(
        EmailVerificationToken
    ).filter_by(
        user_id=user.id
    ).first()

    assert original_token is not None

    original_token.created_at = (
        datetime.now(timezone.utc) - timedelta(minutes=2)
    )
    test_db.commit()

    response = client.post(
        "/api/v1/auth/resend-verification",
        json={"email": email},
    )

    assert response.status_code == 200

    assert response.json() == {
        "message": (
            "If an eligible account exists, "
            "verification instructions will be sent."
        )
    }

    tokens = test_db.query(
        EmailVerificationToken
    ).filter_by(
        user_id=user.id
    ).all()

    assert len(tokens) == 2

    test_db.refresh(user)
    assert user.is_verified is False

    assert "Simulated email failure" not in response.text


def test_company_registration_endpoint_success(
    client,
    test_db,
    monkeypatch,
):
    captured_email = {}

    def mock_send_verification_email(**kwargs):
        captured_email.update(kwargs)

    monkeypatch.setattr(
        "app.api.auth.send_verification_email",
        mock_send_verification_email,
    )

    response = client.post(
        "/api/v1/auth/register/company",
        json={
            "admin_full_name": "Test Admin", "contact_phone": "+44 20 7946 0000",
            "company_name": "FlexTech Solutions",
            "company_email": "contact@flextech.example",
            "website": "https://flextech.example",
            "description": "Software development company.",
            "admin_email": "admin@flextech.example",
            "password": "StrongPassword123",
        },
    )

    assert response.status_code == 201
    assert response.json() == {
        "message": auth_api.REGISTRATION_ACCEPTED,
        "verification_email_sent": True,
    }

    user = test_db.query(User).filter_by(
        email="admin@flextech.example"
    ).first()

    organization = test_db.query(Organization).filter_by(
        company_email="contact@flextech.example"
    ).first()

    assert user is not None
    assert organization is not None
    assert user.is_verified is False
    assert user.full_name == "Test Admin"
    assert organization.is_verified is False
    assert organization.is_active is True
    assert organization.contact_phone == "+44 20 7946 0000"
    # No platform role: neither a job seeker nor a platform admin.
    assert test_db.query(UserRole).filter_by(user_id=user.id).count() == 0

    membership = test_db.query(OrganizationMembership).filter_by(
        user_id=user.id,
        organization_id=organization.id,
    ).first()

    assert membership is not None
    assert membership.role == "company_admin"
    assert membership.membership_status == "pending"

    assert captured_email["recipient"] == "admin@flextech.example"
    assert captured_email["verification_token"]

    stored_token = test_db.query(EmailVerificationToken).filter_by(
        user_id=user.id
    ).first()

    assert stored_token is not None
    assert stored_token.token_hash == hash_verification_token(
        captured_email["verification_token"]
    )

    assert captured_email["verification_token"] not in response.text


COMPANY = {
    "company_name": "Another Company",
    "company_email": "another@company.example",
    "contact_phone": "+44 20 7946 0000",
    "admin_full_name": "Test Admin",
    "admin_email": "newadmin@company.example",
    "password": "StrongPassword123",
}


def test_company_registration_with_an_existing_account_email_creates_nothing(
    client,
    test_db,
    monkeypatch,
):
    notices = []
    monkeypatch.setattr(auth_api, "send_registration_notice_email", lambda **kw: notices.append(kw))
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Existing Person",
            "email": "existingadmin@example.com",
            "password": "StrongPassword123",
        },
    )
    fresh = client.post("/api/v1/auth/register/company", json=COMPANY)

    response = client.post(
        "/api/v1/auth/register/company",
        json={**COMPANY, "company_email": "third@company.example", "admin_email": "existingadmin@example.com"},
    )

    assert response.status_code == 201
    assert response.json() == fresh.json()  # same answer as a new registration
    assert test_db.query(Organization).filter_by(company_email="third@company.example").count() == 0
    existing = test_db.query(User).filter_by(email="existingadmin@example.com").one()
    assert test_db.query(OrganizationMembership).filter_by(user_id=existing.id).count() == 0
    assert notices == [{
        "recipient": "existingadmin@example.com",
        "recipient_name": "Existing Person",
        "kind": "account",
        "attempted_admin_email": None,
    }]


def test_company_registration_with_a_registered_company_email_creates_nothing(
    client,
    test_db,
    monkeypatch,
):
    notices = []
    monkeypatch.setattr(auth_api, "send_registration_notice_email", lambda **kw: notices.append(kw))

    first_response = client.post(
        "/api/v1/auth/register/company",
        json={**COMPANY, "company_name": "First Company", "company_email": "contact@duplicate.example",
              "admin_email": "firstadmin@duplicate.example"},
    )
    second_response = client.post(
        "/api/v1/auth/register/company",
        json={**COMPANY, "company_name": "Second Company", "company_email": "Contact@Duplicate.example",
              "admin_email": "secondadmin@duplicate.example"},
    )

    assert first_response.status_code == second_response.status_code == 201
    assert first_response.json() == second_response.json()
    assert test_db.query(User).filter_by(email="secondadmin@duplicate.example").count() == 0
    [organization] = test_db.query(Organization).filter_by(company_email="contact@duplicate.example").all()
    assert organization.name == "First Company"
    assert notices == [{
        "recipient": "contact@duplicate.example",
        "recipient_name": "First Company",
        "kind": "organization",
        "attempted_admin_email": "secondadmin@duplicate.example",
    }]


def test_company_registration_handles_email_delivery_failure(
    client,
    test_db,
    monkeypatch,
):
    def mock_failed_email_delivery(**kwargs):
        raise EmailDeliveryError("Simulated email failure")

    monkeypatch.setattr(
        "app.api.auth.send_verification_email",
        mock_failed_email_delivery,
    )

    response = client.post(
        "/api/v1/auth/register/company",
        json={
            "admin_full_name": "Test Admin", "contact_phone": "+44 20 7946 0000",
            "company_name": "Email Failure Company",
            "company_email": "contact@emailfailure.example",
            "admin_email": "admin@emailfailure.example",
            "password": "StrongPassword123",
        },
    )

    assert response.status_code == 201

    user = test_db.query(User).filter_by(
        email="admin@emailfailure.example"
    ).first()

    organization = test_db.query(Organization).filter_by(
        company_email="contact@emailfailure.example"
    ).first()

    assert user is not None
    assert organization is not None
    assert user.is_verified is False
    assert organization.is_verified is False



# ---------------------------------------------------------------------
# Email delivery failure logging (all four email-sending endpoints)
# ---------------------------------------------------------------------
#
# These use the real send_* functions (the autouse conftest fixture
# replaces them with no-ops) and simulate only the provider call, so
# the exception chain is exactly what production would produce. No
# email is sent: resend.Emails.send is replaced in every test.

import logging as _logging

import pytest as _pytest
from resend.exceptions import ResendError

import app.api.auth as auth_api
import app.services.email as email_service
from app.core.config import settings as app_settings
from app.services.auth.email_verification import (
    VERIFICATION_RESEND_COOLDOWN_SECONDS,
)

# Text a provider error could carry: an address, a token-like value and
# provider guidance. None of it may reach the logs or the response.
LEAKED_ADDRESS = "account.owner@provider-leak.example"
LEAKED_TOKEN = "leakedtoken-9f8e7d6c5b4a"
LEAKED_ADVICE = "Verify a domain at resend.com/domains"


def provider_failure(payload):
    raise ResendError(
        code=403,
        error_type="validation_error",
        message=(
            "You can only send testing emails to your own email address "
            f"({LEAKED_ADDRESS}). token={LEAKED_TOKEN} "
            f"Recipient: {payload['to'][0]}"
        ),
        suggested_action=LEAKED_ADVICE,
    )


def unexpected_send(payload):
    raise AssertionError("No email may be sent while email is not configured.")


@_pytest.fixture(params=["provider_error", "email_not_configured"])
def email_failure(request, monkeypatch):
    """Real email functions; the provider fails or email is disabled."""

    monkeypatch.setattr(
        auth_api, "send_verification_email", email_service.send_verification_email
    )
    monkeypatch.setattr(
        auth_api, "send_password_reset_email", email_service.send_password_reset_email
    )

    if request.param == "provider_error":
        monkeypatch.setattr(app_settings, "RESEND_API_KEY", "re_dummy_not_a_real_key")
        monkeypatch.setattr("app.services.email.resend.Emails.send", provider_failure)
    else:
        monkeypatch.setattr(app_settings, "RESEND_API_KEY", None)
        monkeypatch.setattr("app.services.email.resend.Emails.send", unexpected_send)

    return request.param


def register_unverified(client, test_db, email):
    """An unverified account whose last token is past the resend cooldown."""

    with _pytest.MonkeyPatch.context() as patch:
        patch.setattr(auth_api, "send_verification_email", lambda **kwargs: None)
        response = client.post(
            "/api/v1/auth/register",
            json={"full_name": "Test User", "email": email, "password": "StrongPassword123"},
        )
    assert response.status_code == 201

    user = test_db.query(User).filter_by(email=email).one()
    test_db.query(EmailVerificationToken).filter_by(user_id=user.id).update(
        {
            "created_at": datetime.now(timezone.utc)
            - timedelta(seconds=VERIFICATION_RESEND_COOLDOWN_SECONDS + 60)
        }
    )
    test_db.commit()
    return user


EMAIL_PATHS = {
    "candidate_verification": (
        "/api/v1/auth/register",
        {"full_name": "Test User", "email": "candidate.mailfail@example.com", "password": "StrongPassword123"},
        201,
        "candidate.mailfail@example.com",
    ),
    "company_admin_verification": (
        "/api/v1/auth/register/company",
        {
            "company_name": "Mail Failure Company",
            "company_email": "contact@mailfail.example",
            "contact_phone": "+44 20 7946 0000",
            "admin_full_name": "Test Admin",
            "admin_email": "admin.mailfail@example.com",
            "password": "StrongPassword123",
        },
        201,
        "admin.mailfail@example.com",
    ),
    "resend_verification": (
        "/api/v1/auth/resend-verification",
        {"email": "resend.mailfail@example.com"},
        200,
        "resend.mailfail@example.com",
    ),
    "password_reset": (
        "/api/v1/auth/forgot-password",
        {"email": "reset.mailfail@example.com"},
        200,
        "reset.mailfail@example.com",
    ),
}

GENERIC_BODIES = {
    "resend_verification": {
        "message": (
            "If an eligible account exists, "
            "verification instructions will be sent."
        )
    },
    "password_reset": {
        "message": (
            "If an account exists with that email, "
            "password reset instructions will be sent."
        )
    },
}


@_pytest.mark.parametrize("operation", list(EMAIL_PATHS))
def test_email_failure_is_logged_safely_and_response_is_unchanged(
    operation, email_failure, client, test_db, caplog, log_capture
):
    path, body, expected_status, account_email = EMAIL_PATHS[operation]

    if operation in ("resend_verification", "password_reset"):
        register_unverified(client, test_db, account_email)

    caplog.clear()
    caplog.set_level(_logging.DEBUG)

    response = client.post(path, json=body)

    # The API response is the operation's usual answer.
    assert response.status_code == expected_status
    if operation in GENERIC_BODIES:
        assert response.json() == GENERIC_BODIES[operation]
    else:
        # Registration: the generic answer (Phase 3), saying honestly
        # that no email went out; the unverified account exists.
        assert response.json() == {
            "message": auth_api.REGISTRATION_ACCEPTED,
            "verification_email_sent": False,
        }
        account = test_db.query(User).filter_by(email=account_email).one()
        assert account.is_verified is False
    for internal in ("configured", "provider", LEAKED_ADDRESS, LEAKED_TOKEN):
        assert internal not in response.text

    # Exactly one structured, traceback-free record.
    [record] = [r for r in caplog.records if r.getMessage() == "Email delivery failed"]
    assert record.name == "app.api.auth"
    assert record.exc_info is None
    assert record.exc_text is None
    assert record.operation == operation
    assert record.failure_reason == email_failure

    if email_failure == "provider_error":
        assert record.levelno == _logging.ERROR
        assert record.error_type == "ResendError"
        assert record.provider_status_code == 403
    else:
        assert record.levelno == _logging.WARNING
        assert record.error_type == "EmailNotConfiguredError"
        assert not hasattr(record, "provider_status_code")

    user = test_db.query(User).filter_by(email=account_email).one()
    if operation == "resend_verification":
        assert not hasattr(record, "user_id")
    else:
        assert record.user_id == user.id

    # Nothing sensitive reached any logger, checked on the raw records
    # (before the production redactor could mask it).
    for captured in caplog.records:
        raw = _logging.Formatter().format(captured) + " " + " ".join(
            str(value) for value in vars(captured).values()
        )
        for secret in (
            LEAKED_ADDRESS, LEAKED_TOKEN, LEAKED_ADVICE, account_email,
            "verify-email?token=", "reset-password?token=", "Traceback",
        ):
            assert secret not in raw

    # Production-formatted output: same fields, no "exception" key.
    [line] = log_capture.find("Email delivery failed")
    assert "exception" not in line
    assert line["operation"] == operation
    assert line["failure_reason"] == email_failure


def test_unexpected_password_reset_failure_still_logs_a_traceback(
    client, test_db, monkeypatch, caplog
):
    """Unexpected (non-email) failures keep their existing traceback."""

    register_unverified(client, test_db, "reset.dbfail@example.com")

    def database_failure(db, user_id):
        raise RuntimeError("simulated database failure")

    monkeypatch.setattr(auth_api, "create_password_reset_token", database_failure)
    caplog.set_level(_logging.DEBUG)

    response = client.post(
        "/api/v1/auth/forgot-password", json={"email": "reset.dbfail@example.com"}
    )

    assert response.status_code == 200
    assert response.json() == GENERIC_BODIES["password_reset"]

    [record] = [
        r for r in caplog.records
        if r.getMessage().startswith("Password reset request failed")
    ]
    assert record.levelno == _logging.ERROR
    assert record.exc_info is not None
    assert not [r for r in caplog.records if r.getMessage() == "Email delivery failed"]


def test_forgot_password_is_throttled_per_account_without_revealing_it(client, test_db, monkeypatch):
    """At most one reset email a minute and five an hour per account; a
    throttled request gets exactly the same answer as any other."""
    from datetime import datetime, timedelta, timezone

    from app.api import auth as auth_api
    from app.models.password_reset_token import PasswordResetToken

    sent = []
    monkeypatch.setattr(auth_api, "send_password_reset_email", lambda **kwargs: sent.append(kwargs["recipient"]))
    user = User(email="throttle@example.com", hashed_password=hash_password("Password123!"), is_active=True, is_verified=True)
    test_db.add(user)
    test_db.commit()

    unknown = client.post("/api/v1/auth/forgot-password", json={"email": "nobody@example.com"})
    first = client.post("/api/v1/auth/forgot-password", json={"email": "throttle@example.com"})
    second = client.post("/api/v1/auth/forgot-password", json={"email": "throttle@example.com"})

    assert first.status_code == second.status_code == unknown.status_code == 200
    assert first.json() == second.json() == unknown.json()
    assert sent == ["throttle@example.com"]  # the immediate repeat sent nothing

    # Older requests: after the cooldown another is allowed, up to five an hour.
    tokens = test_db.query(PasswordResetToken).filter_by(user_id=user.id).all()
    now = datetime.now(timezone.utc)
    tokens[0].created_at = now - timedelta(minutes=50)
    for minutes in (40, 30, 20):
        test_db.add(PasswordResetToken(user_id=user.id, token_hash=f"old-{minutes}".ljust(64, "0"),
                                       expires_at=now, created_at=now - timedelta(minutes=minutes)))
    test_db.commit()

    assert client.post("/api/v1/auth/forgot-password", json={"email": "throttle@example.com"}).status_code == 200
    assert len(sent) == 2  # the fifth this hour
    test_db.query(PasswordResetToken).filter_by(user_id=user.id).update(
        {PasswordResetToken.created_at: PasswordResetToken.created_at - timedelta(minutes=2)}
    )
    test_db.commit()
    sixth = client.post("/api/v1/auth/forgot-password", json={"email": "throttle@example.com"})
    assert sixth.json() == unknown.json()
    assert len(sent) == 2  # over five an hour: nothing sent
