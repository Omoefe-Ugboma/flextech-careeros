"""GET /account/ai-usage: the caller's own rolling 24-hour AI usage."""

from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.models.ai_usage_event import AI_USAGE_OPERATIONS, AIUsageEvent
from app.models.user import User

URL = "/api/v1/account/ai-usage"


def add(test_db, user_id, operation, hours_ago):
    created = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
    test_db.add(AIUsageEvent(user_id=user_id, operation=operation, created_at=created))
    test_db.commit()
    return created


class Caller:
    def __init__(self, client, user, headers):
        self.id, self._client, self._headers = user.id, client, headers

    def get(self, url):
        return self._client.get(url, headers=self._headers)


@pytest.fixture
def me(client, authenticated_client):
    return Caller(client, *authenticated_client())


def items(client):
    response = client.get(URL)
    assert response.status_code == 200
    return {item["operation"]: item for item in response.json()["items"]}


def test_requires_sign_in(client):
    assert client.get(URL).status_code == 401


def test_every_operation_is_listed_with_its_limit(me):
    listed = items(me)
    assert set(listed) == set(AI_USAGE_OPERATIONS)
    assert listed["cv_extraction"]["limit"] == settings.AI_DAILY_LIMIT_CV_EXTRACTION
    assert all(item["used"] == 0 and item["next_available_at"] is None for item in listed.values())


def test_counts_only_my_requests_in_the_last_24_hours(test_db, me):
    other = User(email="other-usage@example.com", hashed_password="x", is_active=True, is_verified=True)
    test_db.add(other)
    test_db.commit()
    add(test_db, me.id, "cv_extraction", 1)
    add(test_db, me.id, "cv_extraction", 25)
    add(test_db, other.id, "cv_extraction", 1)
    assert items(me)["cv_extraction"]["used"] == 1


def test_at_the_limit_it_says_when_the_next_request_is_possible(test_db, me, monkeypatch):
    monkeypatch.setattr(settings, "AI_DAILY_LIMIT_CV_EXTRACTION", 2)
    oldest = add(test_db, me.id, "cv_extraction", 5)
    add(test_db, me.id, "cv_extraction", 2)
    item = items(me)["cv_extraction"]
    assert item["used"] == item["limit"] == 2
    assert datetime.fromisoformat(item["next_available_at"]) == oldest + timedelta(hours=24)


def test_an_operation_that_is_turned_off_has_no_next_time(me, monkeypatch):
    monkeypatch.setattr(settings, "AI_DAILY_LIMIT_DOCUMENT_QUESTION", 0)
    item = items(me)["document_question"]
    assert (item["limit"], item["next_available_at"]) == (0, None)
