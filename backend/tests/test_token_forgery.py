"""Phase 7: forged and altered access tokens are refused by the API.

The target is the platform-administration API, where a forged token
would do the most harm. Every variant must get 401 and nothing else.
"""

import base64
import json
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.core.config import settings
from app.models.user import User
from app.models.user_role import UserRole
from app.services.auth.token import ALGORITHM, create_access_token

TARGET = "/api/v1/admin/metrics"


def b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


@pytest.fixture
def admin(test_db):
    user = User(email="ops@example.com", hashed_password="x", is_active=True, is_verified=True)
    test_db.add(user)
    test_db.flush()
    test_db.add(UserRole(user_id=user.id, role="platform_admin"))
    candidate = User(email="cand@example.com", hashed_password="x", is_active=True, is_verified=True)
    test_db.add(candidate)
    test_db.commit()
    return user, candidate


def claims(user_id, **overrides):
    now = datetime.now(timezone.utc)
    return {"sub": str(user_id), "iat": now, "exp": now + timedelta(minutes=5), "type": "access", **overrides}


def test_a_genuine_token_works(client, admin):
    ops, _ = admin
    assert client.get(TARGET, headers={"Authorization": f"Bearer {create_access_token(ops.id)}"}).status_code == 200


def forged_tokens(ops_id, candidate_id):
    genuine_candidate = create_access_token(candidate_id)
    header, payload, signature = genuine_candidate.split(".")
    now = int(datetime.now(timezone.utc).timestamp())
    return {
        # Unsigned token naming the administrator.
        "alg none": f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64({'sub': str(ops_id), 'iat': now, 'exp': now + 300, 'type': 'access'})}.",
        # Signed with a key that is not the server's.
        "wrong key": jwt.encode(claims(ops_id), "not-the-server-key-" + "x" * 32, algorithm=ALGORITHM),
        # A candidate's genuine token with the user id swapped (signature kept).
        "altered payload": f"{header}.{b64({**jwt.decode(genuine_candidate, options={'verify_signature': False}), 'sub': str(ops_id)})}.{signature}",
        # Signature removed.
        "no signature": f"{header}.{payload}.",
        # Expired.
        "expired": jwt.encode(
            claims(
                ops_id,
                iat=datetime.now(timezone.utc) - timedelta(hours=2),
                exp=datetime.now(timezone.utc) - timedelta(hours=1),
            ),
            settings.JWT_SECRET_KEY,
            algorithm=ALGORITHM,
        ),
        # Not an access token.
        "refresh type": jwt.encode(claims(ops_id, type="refresh"), settings.JWT_SECRET_KEY, algorithm=ALGORITHM),
        # No subject, or a user that does not exist.
        "no subject": jwt.encode(
            {k: v for k, v in claims(ops_id).items() if k != "sub"}, settings.JWT_SECRET_KEY, algorithm=ALGORITHM
        ),
        "unknown user": jwt.encode(claims(999_999), settings.JWT_SECRET_KEY, algorithm=ALGORITHM),
        "garbage": "not.a.token",
    }


@pytest.mark.parametrize("variant", list(forged_tokens(1, 2)))
def test_forged_tokens_are_refused(client, admin, variant):
    ops, candidate = admin
    token = forged_tokens(ops.id, candidate.id)[variant]
    response = client.get(TARGET, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401, (variant, response.status_code)


@pytest.mark.parametrize("header", ["", "Bearer", "Bearer ", "Basic b3BzOng=", "bearer"])
def test_malformed_authorization_headers_are_refused(client, admin, header):
    assert client.get(TARGET, headers={"Authorization": header}).status_code == 401


def test_a_token_names_a_user_but_grants_no_role(client, admin):
    """Roles come from the database at each request, never from the token:
    a genuine token with an added role claim is still just a candidate."""
    _, candidate = admin
    token = jwt.encode(
        claims(candidate.id, role="platform_admin", roles=["platform_admin"]),
        settings.JWT_SECRET_KEY,
        algorithm=ALGORITHM,
    )
    assert client.get(TARGET, headers={"Authorization": f"Bearer {token}"}).status_code == 403
