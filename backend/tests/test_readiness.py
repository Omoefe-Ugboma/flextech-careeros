"""/health/ready: database reachability, without leaking why it failed."""

import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

import app.core.database as database
from app.main import app


@pytest.fixture
def raw_client():
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def test_ready_when_the_database_answers(raw_client, monkeypatch):
    monkeypatch.setattr(database, "engine", create_engine("sqlite://"))
    response = raw_client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_503_without_details_when_the_database_is_unreachable(raw_client, monkeypatch, caplog):
    class Broken:
        def connect(self):
            raise OperationalError("SELECT 1", {}, Exception("password authentication failed for user secret_user"))

    monkeypatch.setattr(database, "engine", Broken())
    with caplog.at_level(logging.WARNING):
        response = raw_client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    assert "secret_user" not in response.text
    assert "secret_user" not in caplog.text


def test_liveness_does_not_depend_on_the_database(raw_client, monkeypatch):
    class Broken:
        def connect(self):
            raise OperationalError("SELECT 1", {}, Exception("down"))

    monkeypatch.setattr(database, "engine", Broken())
    assert raw_client.get("/health").status_code == 200
