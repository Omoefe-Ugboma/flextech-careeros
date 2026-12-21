"""New-password rules (Phase 2): common and guessable passwords are
refused with a clear 400 everywhere a new password is chosen; strong
passwords, passphrases and existing passwords are unaffected."""

import pytest

from app.models.user import User
from app.models.user_role import UserRole
from app.services.auth.password import hash_password
from app.services.auth.password_policy import (
    PASSWORD_CONTAINS_EMAIL,
    PASSWORD_TOO_COMMON,
    password_problem,
)

WEAK = [
    "Password2024!",
    "p@ssw0rd!2024",
    "P4ssw0rd12345",
    "123456789012",
    "098765432109",
    "abcdefghijkl",
    "lkjihgfedcba",
    "qwertyuiopas",
    "aaaaaaaaaaaa",
    "Welcome2024!!",
    "!!Summer2024!!",
    "passwordpassword1",
    "CareerOS2024!!",
    "letmein123456",
    "QWERTY123456!",
    "correct horse battery staple",
    "iloveyou1234",
]
STRONG = [
    "Blue-kettle-orbit-71",
    "7#2$9!4%1^6&x",
    "x8$kQ2!q9z7#m",
    "MyPassword is long and silly 2024",
    "Tr0ub4dor&3-horse-staple",
    "StrongPassword123",
    "ValidPassword123!",
    "mountain lantern 93 velvet",
]


@pytest.mark.parametrize("password", WEAK)
def test_weak_passwords_are_refused(password):
    assert password_problem(password) == PASSWORD_TOO_COMMON


@pytest.mark.parametrize("password", STRONG)
def test_strong_passwords_and_passphrases_are_accepted(password):
    assert password_problem(password) is None


@pytest.mark.parametrize("password", ["joebloggs2024!!", "JoeBloggs#2024", "x joe.bloggs@example.com y"])
def test_password_based_on_the_email_is_refused(password):
    assert password_problem(password, "Joe.Bloggs@example.com") == PASSWORD_CONTAINS_EMAIL


def test_short_email_names_do_not_block_ordinary_passwords():
    assert password_problem("Blue-kettle-orbit-71", "al@example.com") is None
    assert password_problem("Blue-kettle-orbit-71", "blue@example.com") is None  # a small part only


# --- every endpoint that sets a new password ---------------------------------------


def test_register_refuses_a_weak_password_and_creates_nothing(client, test_db):
    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Test User", "email": "weak@example.com", "password": "Password2024!"},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == PASSWORD_TOO_COMMON
    assert test_db.query(User).filter_by(email="weak@example.com").first() is None
    assert "Password2024!" not in response.text


def test_register_refuses_a_password_based_on_the_email(client):
    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Test User", "email": "joebloggs@example.com", "password": "joebloggs2024!!"},
    )
    assert (response.status_code, response.json()["detail"]) == (400, PASSWORD_CONTAINS_EMAIL)


def test_company_registration_refuses_a_weak_password(client, test_db):
    response = client.post(
        "/api/v1/auth/register/company",
        json={
            "admin_full_name": "Test Admin",
            "contact_phone": "+44 20 7946 0000",
            "company_name": "Weak Ltd",
            "company_email": "hiring@weak.example.com",
            "admin_email": "admin@weak.example.com",
            "password": "Welcome2024!!",
        },
    )
    assert (response.status_code, response.json()["detail"]) == (400, PASSWORD_TOO_COMMON)
    assert test_db.query(User).filter_by(email="admin@weak.example.com").first() is None


def test_reset_password_refuses_a_weak_password(client):
    response = client.post("/api/v1/auth/reset-password", json={"token": "any-token", "new_password": "123456789012"})
    assert (response.status_code, response.json()["detail"]) == (400, PASSWORD_TOO_COMMON)


def test_change_password_refuses_a_weak_password_and_keeps_the_old_one(authenticated_client, client, test_db):
    user, headers = authenticated_client(email="changer@example.com")
    user.hashed_password = hash_password("Blue-kettle-orbit-71")
    test_db.commit()

    response = client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"current_password": "Blue-kettle-orbit-71", "new_password": "changer2024!!!"},
    )

    assert (response.status_code, response.json()["detail"]) == (400, PASSWORD_CONTAINS_EMAIL)
    test_db.refresh(user)
    from app.services.auth.password import verify_password

    assert verify_password("Blue-kettle-orbit-71", user.hashed_password)


def test_existing_weak_passwords_still_sign_in(client, test_db):
    """The rules apply to new passwords only: nobody is locked out."""
    user = User(
        email="legacy@example.com", hashed_password=hash_password("Password2024!"), is_active=True, is_verified=True
    )
    test_db.add(user)
    test_db.flush()
    test_db.add(UserRole(user_id=user.id, role="job_seeker"))
    test_db.commit()
    response = client.post("/api/v1/auth/login", json={"email": "legacy@example.com", "password": "Password2024!"})
    assert response.status_code == 200
