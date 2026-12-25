"""Nobody can find out which candidates exist by asking for access
(risk SEC-4): not from the answer, its status, its speed, the limit, or
the organisation's own request list. By number or by email."""

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import delete, func, select

from app.api import candidate_access as api
from app.models import CandidateAccessAuditEvent, CandidateOrganizationAccess
from app.models.organization_membership import OrganizationMembership
from app.models.rate_limit_event import RateLimitEvent
from app.models.user import User
from app.schemas.candidate_access import CandidateAccessRequestByEmail, CandidateAccessRequestCreate
from app.services import candidate_access_service as service

from test_consent_and_insights import ask, world  # noqa: F401  (fixture)

URL = "/api/v1/candidate-access/requests"
NOBODY = 2_000_000


def by_number(client, w, who, number, org="a"):
    return client.post(
        URL, headers=w[who] if who else {}, params={"organization_id": w[org]}, json={"candidate_id": number}
    )


def seen(response):
    """Everything an answer shows, apart from its own reference number."""
    ignored = {"x-request-id", "date"}
    headers = {k: v for k, v in response.headers.items() if k.lower() not in ignored}
    body = {k: v for k, v in response.json().items() if k != "request_id"}
    return response.status_code, body, headers


def count(w, model):
    return w["test_db"].scalar(select(func.count()).select_from(model))


def share(client, w, who="rex", org="a"):
    """Cal is asked by email and agrees."""
    ask(client, w, who, "cal@example.com", org=org)
    return decide(client, w, "granted")


def decide(client, w, decision):
    [mine] = client.get(f"{URL}/mine", headers=w["cal"]).json()
    answer = client.patch(f"{URL}/{mine['id']}/decision", headers=w["cal"], json={"decision": decision})
    assert answer.status_code == 200
    return mine["id"]


def listed(client, w, who="rex", org="a"):
    return client.get(URL, headers=w[who], params={"organization_id": w[org]}).json()


# --- An approved organisation guessing ----------------------------------------


def test_sweeping_numbers_reveals_and_does_nothing(client, world):  # noqa: F811
    real, unused = world["cal_id"], NOBODY
    assert seen(by_number(client, world, "rex", real)) == seen(by_number(client, world, "rex", unused))
    for number in range(1, 20):
        assert by_number(client, world, "ada", number).status_code == 202
    # Not through the organisation's own pages either.
    assert listed(client, world) == []
    insights = client.get(f"/api/v1/organizations/{world['a']}/insights", headers=world["rex"]).json()
    assert insights["candidate_access"]["pending"] == 0 and insights["activity"] == []
    # And no candidate was bothered.
    assert client.get(f"{URL}/mine", headers=world["cal"]).json() == []
    assert (count(world, CandidateOrganizationAccess), count(world, CandidateAccessAuditEvent)) == (0, 0)


def test_the_limit_is_shared_by_both_ways_of_asking(client, world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(service, "ACCESS_REQUESTS_PER_ORGANIZATION_PER_DAY", 3)
    assert by_number(client, world, "rex", world["cal_id"]).status_code == 202
    assert by_number(client, world, "ada", NOBODY).status_code == 202
    assert ask(client, world, "rex", "nobody@example.com").status_code == 202
    refused = [
        by_number(client, world, "rex", world["cal_id"]),
        by_number(client, world, "rex", NOBODY),
        ask(client, world, "ada", "cal@example.com"),
        ask(client, world, "ada", "nobody@example.com"),
    ]
    assert {r.status_code for r in refused} == {429}
    assert len({r.json()["detail"] for r in refused}) == 1
    assert all(int(r.headers["retry-after"]) > 0 for r in refused)
    assert count(world, CandidateOrganizationAccess) == 0
    # Another organisation keeps its own allowance.
    assert ask(client, world, "bob", "cal@example.com", org="b").status_code == 202


def test_the_default_limit(client, world):  # noqa: F811
    assert service.ACCESS_REQUESTS_PER_ORGANIZATION_PER_DAY == 30
    codes = [by_number(client, world, "rex", n).status_code for n in range(1, 33)]
    assert codes == [202] * 30 + [429] * 2


@pytest.mark.parametrize(
    "endpoint, known, unknown",
    [
        ("request_candidate_access", lambda w: w["cal_id"], NOBODY),
        ("request_candidate_access_by_email", lambda w: "cal@example.com", "nobody@example.com"),
    ],
)
def test_no_candidate_is_looked_for_before_the_answer(world, monkeypatch, endpoint, known, unknown):  # noqa: F811
    """So the time taken cannot differ. Only the limit is touched first."""

    class NoDatabase:
        def __getattr__(self, name):
            raise AssertionError(f"the database was used before the response ({name})")

    taken = []
    monkeypatch.setattr(api, "take_access_request", lambda db, organization_id: taken.append(organization_id))
    user, answers, tasks = User(id=1), [], []
    for value in (known(world), unknown):
        body = (
            CandidateAccessRequestCreate(candidate_id=value)
            if isinstance(value, int)
            else CandidateAccessRequestByEmail(email=value)
        )
        background = BackgroundTasks()
        answers.append(getattr(api, endpoint)(body, background, world["a"], NoDatabase(), user))
        tasks.append([task.func for task in background.tasks])
    assert answers[0] == answers[1] and tasks[0] == tasks[1] and len(tasks[0]) == 1
    assert taken == [world["a"]] * 2


def test_a_guessed_number_costs_the_same_work_either_way(client, world, monkeypatch):  # noqa: F811
    """Even after the response, a stranger's number and an unused one do the same."""
    monkeypatch.setattr(
        service, "create_candidate_access_request", lambda *a, **k: pytest.fail("a stranger was looked up")
    )
    for number in (world["cal_id"], NOBODY):
        assert by_number(client, world, "rex", number).status_code == 202


def test_failures_after_the_answer_stay_silent(client, world, monkeypatch):  # noqa: F811
    def broken(*args, **kwargs):
        raise RuntimeError("synthetic")

    monkeypatch.setattr(service, "create_candidate_access_request", broken)
    assert seen(ask(client, world, "rex", "cal@example.com")) == seen(ask(client, world, "rex", "nobody@example.com"))
    assert count(world, CandidateOrganizationAccess) == 0


@pytest.mark.parametrize("value", [0, -1, 2**31, 2**63, 10**30, "1 OR 1=1", None, [1], 1.5])
def test_impossible_numbers_are_refused_before_anything_is_counted(client, world, value):  # noqa: F811
    assert by_number(client, world, "rex", value).status_code == 422
    assert count(world, RateLimitEvent) == 0


# --- People who may not ask -----------------------------------------------------


@pytest.mark.parametrize(
    "who, org, expected", [(None, "a", 401), ("cal", "a", 403), ("bob", "a", 403), ("pat", "pending", 403)]
)
def test_outsiders_learn_nothing_and_spend_nothing(client, world, who, org, expected):  # noqa: F811
    answers = [by_number(client, world, who, n, org=org) for n in [world["cal_id"], NOBODY, *range(1, 41)]]
    assert {a.status_code for a in answers} == {expected}
    assert len({a.json()["detail"] for a in answers}) == 1
    # They cannot use up the organisation's allowance.
    assert count(world, RateLimitEvent) == 0
    assert (count(world, CandidateOrganizationAccess), count(world, CandidateAccessAuditEvent)) == (0, 0)


@pytest.mark.parametrize("token", ["", "Bearer", "Bearer x.y.z", "Basic cmV4OnB3"])
def test_a_broken_sign_in_is_refused_alike(client, world, token):  # noqa: F811
    answers = [
        client.post(
            URL, headers={"Authorization": token}, params={"organization_id": world["a"]}, json={"candidate_id": n}
        )
        for n in (world["cal_id"], NOBODY)
    ]
    assert seen(answers[0]) == seen(answers[1]) and answers[0].status_code == 401


def test_a_removed_recruiter_cannot_ask_again(client, world):  # noqa: F811
    share(client, world)
    db = world["test_db"]
    rex = db.scalar(select(User.id).where(User.email == "rex@acme.example.com"))
    db.execute(delete(OrganizationMembership).where(OrganizationMembership.user_id == rex))
    db.commit()
    assert by_number(client, world, "rex", world["cal_id"]).status_code == 403


# --- Legitimate requests still work, and consent still decides --------------------


def test_asking_by_email_still_leads_to_sharing(client, world):  # noqa: F811
    share(client, world)
    [row] = listed(client, world)
    assert (row["candidate_id"], row["access_status"]) == (world["cal_id"], "granted")


def test_a_candidate_who_shared_before_can_be_asked_again_by_number(client, world):  # noqa: F811
    share(client, world)
    decide(client, world, "revoked")
    answer = by_number(client, world, "rex", world["cal_id"])
    assert seen(answer) == seen(by_number(client, world, "rex", NOBODY))
    # Asked, not granted: the candidate decides, and nothing shows until then.
    [row] = listed(client, world)
    assert (row["access_status"], row["candidate_id"], row["candidate_name"]) == ("pending", None, None)
    page = f"/api/v1/candidate-access/candidates/{world['cal_id']}"
    assert client.get(page, headers=world["rex"], params={"organization_id": world["a"]}).status_code == 404
    decide(client, world, "granted")
    assert client.get(page, headers=world["rex"], params={"organization_id": world["a"]}).status_code == 200


def test_a_number_learnt_by_one_organisation_is_useless_to_another(client, world):  # noqa: F811
    share(client, world)
    assert by_number(client, world, "bob", world["cal_id"], org="b").status_code == 202
    assert listed(client, world, "bob", "b") == []
    assert len(client.get(f"{URL}/mine", headers=world["cal"]).json()) == 1


def test_a_refused_request_does_not_teach_the_number(client, world):  # noqa: F811
    """The organisation knows the email. Guessing must not link it to a number."""
    ask(client, world, "rex", "cal@example.com")
    decide(client, world, "rejected")
    assert by_number(client, world, "rex", world["cal_id"]).status_code == 202
    assert listed(client, world)[0]["access_status"] == "rejected"


def test_asking_again_while_sharing_changes_nothing(client, world):  # noqa: F811
    share(client, world)
    assert by_number(client, world, "rex", world["cal_id"]).status_code == 202
    assert listed(client, world)[0]["access_status"] == "granted"
