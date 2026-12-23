"""Many requests at once against real PostgreSQL and a small connection
pool (Phase 5, workstream 4): nobody gets a server error, a stopped
query is a clear "busy", and every connection comes back."""

import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.database import get_db, install_statement_timeout
from app.main import app
from app.models.user import User
from app.services.auth import password

from test_processing_postgres import TEST_DATABASE_URL, pg, pg_engine  # noqa: F401  (fixtures)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

WORD = "Synthetic-pass-9184"


@pytest.fixture
def small(pg):  # noqa: F811
    """The application on three connections, with its own statement limit."""
    engine = create_engine(TEST_DATABASE_URL, pool_size=2, max_overflow=1, pool_timeout=20)
    sessions = sessionmaker(bind=engine, autoflush=False)
    install_statement_timeout(sessions, 5000)

    def database():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = database
    yield engine, sessions
    app.dependency_overrides.clear()
    engine.dispose()


def test_thirty_people_at_once_get_answers_and_every_connection_returns(small):
    engine, sessions = small
    hashed = password.hash_password(WORD)
    with sessions() as db:
        db.add_all(
            User(email=f"p{n}@example.com", hashed_password=hashed, is_active=True, is_verified=True) for n in range(30)
        )
        db.commit()

    together = threading.Barrier(30)
    answers = Counter()

    def person(number):
        client = TestClient(app, raise_server_exceptions=False)
        together.wait(30)
        # Every third person mistypes: errors must return connections too.
        word = WORD if number % 3 else "wrong-password-1"
        response = client.post("/api/v1/auth/login", json={"email": f"p{number}@example.com", "password": word})
        found = [f"{response.status_code} {response.json().get('code', '') if response.status_code == 503 else ''}"]
        if response.status_code == 200:
            headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
            found += [f"page {client.get('/api/v1/auth/me', headers=headers).status_code}" for _ in range(3)]
        return found

    with ThreadPoolExecutor(30) as pool:
        for found in pool.map(person, range(30)):
            answers.update(found)

    assert set(answers) <= {"200 ", "401 ", "503 server_busy", "page 200"}, answers
    assert answers["200 "] > 0 and answers["page 200"] == 3 * answers["200 "]
    assert engine.pool.checkedout() == 0
    assert (password.turns.running, password.turns.waiting) == (0, 0)
    with sessions() as db:
        left_open = text(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
            "AND pid <> pg_backend_pid() AND state LIKE 'idle in transaction%'"
        )
        assert db.scalar(left_open) == 0


def test_a_stopped_query_is_busy_and_its_connection_is_usable_again(small):
    engine, sessions = small
    install_statement_timeout(sessions, 200)

    def slow():
        with sessions() as db:
            db.execute(text("SELECT pg_sleep(3)"))
            yield db

    fast = app.dependency_overrides[get_db]
    app.dependency_overrides[get_db] = slow
    client = TestClient(app, raise_server_exceptions=False)
    body = {"email": "nobody@example.com", "password": WORD}
    response = client.post("/api/v1/auth/login", json=body)
    assert (response.status_code, response.json()["code"]) == (503, "server_busy")
    assert "pg_sleep" not in response.text
    assert engine.pool.checkedout() == 0

    app.dependency_overrides[get_db] = fast
    assert client.post("/api/v1/auth/login", json=body).status_code == 401
