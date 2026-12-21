"""/health/ready: database reachability, without leaking why it failed."""

import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.database import get_db
from app.main import app


class BrokenSession:
    def execute(self, *args, **kwargs):
        raise OperationalError("SELECT 1", {}, Exception("password authentication failed for user secret_user"))


@pytest.fixture
def broken_database():
    app.dependency_overrides[get_db] = lambda: BrokenSession()
    yield
    app.dependency_overrides.pop(get_db, None)


def test_ready_when_the_database_answers(client):
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_503_without_details_when_the_database_is_unreachable(broken_database, caplog):
    with caplog.at_level(logging.WARNING):
        with TestClient(app, raise_server_exceptions=False) as raw:
            response = raw.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    assert "secret_user" not in response.text
    assert "secret_user" not in caplog.text


def test_liveness_does_not_depend_on_the_database(broken_database):
    with TestClient(app, raise_server_exceptions=False) as raw:
        assert raw.get("/health").status_code == 200
