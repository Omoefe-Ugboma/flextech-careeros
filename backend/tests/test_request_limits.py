"""What one request may cost the server (final audit): its size, the text
in it, and how long it may hold what other people need."""

import asyncio
import json
import threading

import pytest

from app.api import auth
from app.core import body_limit
from app.services.auth import password

GOOD_PASSWORD = "Synthetic-pass-9184"
LOGIN = "/api/v1/auth/login"
REFUSED_TEXT = "The text contains a character that cannot be used."
UPLOAD = "/api/v1/candidates/1/cv"


def in_pieces(total, seen, piece=64 * 1024):
    """A body whose size is not announced. Counts what the server took."""
    for _ in range(total // piece):
        seen.append(piece)
        yield b"a" * piece


@pytest.mark.parametrize("path, limit", [(LOGIN, body_limit.MAX_BODY_BYTES), (UPLOAD, body_limit.MAX_UPLOAD_BYTES)])
def test_a_body_beyond_the_limit_is_refused(client, path, limit):
    announced = client.post(path, content=b"a" * (limit + 1), headers={"Content-Type": "application/json"})
    assert (announced.status_code, announced.json()["code"]) == (413, "payload_too_large")
    assert announced.json()["request_id"] == announced.headers["X-Request-ID"]
    unannounced = client.post(path, content=in_pieces(4 * limit, []), headers={"Content-Type": "application/json"})
    assert (unannounced.status_code, unannounced.json()["code"]) == (413, "payload_too_large")


def test_a_form_beyond_the_limit_is_refused_while_it_arrives(client):
    kind = {"Content-Type": "multipart/form-data; boundary=b"}
    head = b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n'

    def body():
        yield head
        yield from in_pieces(4 * body_limit.MAX_UPLOAD_BYTES, [])

    assert client.post(UPLOAD, content=body(), headers=kind).status_code == 413


def test_reading_stops_at_the_limit():
    """The rest of an unannounced body is never taken into memory."""
    taken = []

    async def receive():
        taken.append(1)
        return {"type": "http.request", "body": b"a" * 65536, "more_body": True}

    async def reads_everything(scope, receive, send):
        while (await receive())["more_body"]:
            pass

    scope = {"type": "http", "method": "POST", "path": LOGIN, "headers": []}
    with pytest.raises(Exception, match="413"):
        asyncio.run(body_limit.BodyLimitMiddleware(reads_everything)(scope, receive, None))
    assert len(taken) == body_limit.MAX_BODY_BYTES // 65536 + 1


def test_the_largest_allowed_cv_still_arrives(client, authenticated_client):
    """Refused for what it contains, not for its size."""
    _, headers = authenticated_client()
    created = client.post(
        "/api/v1/candidates", json={"full_name": "Ann Example", "email": "ann@example.com"}, headers=headers
    )
    assert created.status_code == 201, created.text
    five_megabytes = b"x" * (5 * 1024 * 1024)
    answer = client.post(
        f"/api/v1/candidates/{created.json()['id']}/cv",
        files={"file": ("cv.pdf", five_megabytes, "application/pdf")},
        data={"data_acknowledgement": "synthetic_data"},
        headers=headers,
    )
    assert (answer.status_code, answer.json()["detail"]) == (400, "The uploaded file is not a valid PDF.")


@pytest.mark.parametrize("bad", ["a\x00b", "a\ud800b"])
def test_text_that_cannot_be_stored_is_refused_and_ordinary_text_is_not(client, authenticated_client, bad):
    _, headers = authenticated_client()
    kind = {**headers, "Content-Type": "application/json"}

    def create(name, summary):
        return client.post(
            "/api/v1/candidates",
            content=json.dumps({"full_name": name, "email": "ann@example.com", "professional_summary": summary}),
            headers=kind,
        )

    refused = create("Ann Example", bad)
    assert (refused.status_code, refused.json()["detail"]) == (422, REFUSED_TEXT)
    nested = client.put("/api/v1/candidates/me/details", content=json.dumps({"skills": [bad]}), headers=kind)
    assert (nested.status_code, nested.json()["detail"]) == (422, REFUSED_TEXT)
    # Emoji are surrogate pairs in JSON, and a written "\\u0000" is plain text.
    assert create("Ann Example", "Synthetic 😀 العربية \\u0000 \\ud800").status_code == 201


@pytest.mark.parametrize("company", [False, True])
def test_a_slow_email_does_not_hold_up_other_sign_ins(client, test_db, monkeypatch, company):
    """Registration waits for the email provider without the password turn
    or an open transaction."""
    seen = []
    monkeypatch.setattr(
        auth,
        "send_verification_email",
        lambda **kwargs: seen.append((password.turns.running, test_db.in_transaction(), kwargs["recipient"])),
    )
    path, body = "/api/v1/auth/register", {"full_name": "Ann Example", "email": "ann@example.com"}
    if company:
        path += "/company"
        body = {
            "company_name": "Example Ltd",
            "company_email": "hr@example.com",
            "contact_phone": "+44 20 7946 0000",
            "admin_full_name": "Ann Example",
            "admin_email": "ann@example.com",
        }
    assert client.post(path, json={**body, "password": GOOD_PASSWORD}).status_code == 201
    assert seen == [(0, False, "ann@example.com")]
    # The same for someone who already has an account.
    monkeypatch.setattr(auth, "send_registration_notice_email", lambda **kwargs: seen.append(password.turns.running))
    assert client.post(path, json={**body, "password": GOOD_PASSWORD}).status_code == 201
    assert seen[1:] in ([0], [])  # a notice may be on its cooldown
    assert password.turns.running == 0


def test_a_turn_given_back_early_is_given_back_once(monkeypatch):
    monkeypatch.setattr(password.settings, "PASSWORD_HASH_MAX_CONCURRENT", 1)
    with password.password_slot():
        password.release_password_slot()
        password.release_password_slot()
        assert password.turns.running == 0
        other = threading.Thread(target=lambda: password.turns.take())
        other.start()
        other.join(5)
        assert password.turns.running == 1  # someone else has it now
    assert password.turns.running == 1  # and keeps it
    password.turns.give_back()
