"""Numbers and characters PostgreSQL cannot hold, in every address and
query parameter of every route: a clear refusal, never a server error,
which would also raise an alert (final audit)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.database import get_db
from app.main import app

from test_processing_postgres import TEST_DATABASE_URL, pg, pg_engine  # noqa: F401  (fixtures)
from test_role_matrix import MATRIX, PERSONAS, fill, world  # noqa: F401  (fixture)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]


@pytest.fixture
def test_db(pg, pg_engine):  # noqa: F811
    with sessionmaker(bind=pg_engine, autoflush=False)() as db:
        yield db


def test_no_route_answers_a_hostile_value_with_a_server_error(world, pg_engine):  # noqa: F811
    headers, ids = world
    sessions = sessionmaker(bind=pg_engine, autoflush=False)

    def database():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = database
    client = TestClient(app, raise_server_exceptions=False)
    schema = app.openapi()["paths"]
    broken, reached = [], set()
    try:
        for method, path, allowed in MATRIX:
            parameters = [(p["name"], p["in"]) for p in schema[path][method.lower()].get("parameters", [])]
            who = headers[next(p for p in sorted(PERSONAS, reverse=True) if p in allowed or not allowed)]
            for name, place in parameters:
                for value in ("2147483648", "9" * 21, "%00"):
                    query = {"organization_id": ids["organization_id"]} if "organization_id" in str(parameters) else {}
                    url = path
                    if place == "path":
                        url = url.replace("{" + name + "}", value)
                    else:
                        query[name] = value
                    url = fill(url, ids) + "?" + "&".join(f"{k}={v}" for k, v in query.items())
                    body = {} if method in ("GET", "DELETE") else {"json": {}}
                    status = client.request(method, url, headers=who, **body).status_code
                    if status != 401:
                        reached.add((method, path))
                    if status >= 500:
                        broken.append((method, path, name, value, status))
    finally:
        app.dependency_overrides.clear()
    assert broken == []
    assert len(reached) > 60
