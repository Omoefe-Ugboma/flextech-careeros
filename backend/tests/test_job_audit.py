"""Job posting lifecycle in the audit trail: create, edit, publish and
archive are recorded with the actor and organisation. Only field names
are recorded for an edit, never the job's content. Refused changes
record nothing. Synthetic data only."""

from unittest.mock import Mock

from app.models.audit_event import AuditEvent

from test_job_descriptions import create_job, create_verified_company_member, successful_extraction


def events(test_db, action=None):
    query = test_db.query(AuditEvent).order_by(AuditEvent.id)
    if action:
        query = query.filter_by(action=action)
    return query.populate_existing().all()


def test_full_lifecycle_is_audited(client, test_db, authenticated_client, monkeypatch):
    organization, headers = create_verified_company_member(authenticated_client, test_db)
    params = {"organization_id": organization.id}

    job_id = create_job(client, headers, organization.id, monkeypatch).json()["id"]
    assert client.post(f"/api/v1/job-descriptions/{job_id}/publish", params=params, headers=headers).status_code == 200

    response = client.patch(
        f"/api/v1/job-descriptions/{job_id}",
        params=params,
        json={"job_title": "Senior Synthetic Engineer", "location": "Port Louis, Mauritius"},
        headers=headers,
    )
    assert response.status_code == 200
    assert client.post(f"/api/v1/job-descriptions/{job_id}/publish", params=params, headers=headers).status_code == 200
    assert client.post(f"/api/v1/job-descriptions/{job_id}/archive", params=params, headers=headers).status_code == 200

    trail = events(test_db)
    assert [e.action for e in trail] == ["job.created", "job.published", "job.updated", "job.published", "job.archived"]
    actor = trail[0].actor_user_id
    assert actor is not None
    assert all(e.actor_user_id == actor and e.organization_id == organization.id for e in trail)
    assert all(e.details["job_description_id"] == job_id for e in trail)

    edit = trail[2]
    # location was unchanged, so only the title is listed.
    assert edit.details == {
        "job_description_id": job_id,
        "changed_fields": ["job_title"],
        "previous_status": "published",
        "description_changed": False,
    }
    assert "Senior Synthetic Engineer" not in str(edit.details)


def test_description_edit_records_the_change_but_not_the_text(client, test_db, authenticated_client, monkeypatch):
    organization, headers = create_verified_company_member(authenticated_client, test_db)
    job_id = create_job(client, headers, organization.id, monkeypatch).json()["id"]
    new_text = "Synthetic role: build services in Python and PostgreSQL for five years of experience."
    monkeypatch.setattr(
        "app.services.job_description.processing.extract_job_requirements",
        Mock(return_value=successful_extraction()),
    )
    response = client.patch(
        f"/api/v1/job-descriptions/{job_id}",
        params={"organization_id": organization.id},
        json={"original_description": new_text},
        headers=headers,
    )
    assert response.status_code == 200

    (edit,) = events(test_db, "job.updated")
    assert edit.details["changed_fields"] == ["original_description"]
    assert edit.details["description_changed"] is True
    assert edit.details["previous_status"] == "draft"
    assert new_text not in str(edit.details)


def test_refused_changes_record_nothing(client, test_db, authenticated_client, monkeypatch):
    organization, headers = create_verified_company_member(authenticated_client, test_db)
    other, other_headers = create_verified_company_member(authenticated_client, test_db, email="other@example.com")
    job_id = create_job(client, headers, organization.id, monkeypatch).json()["id"]
    before = len(events(test_db))

    # Archive a draft (409), publish twice (second is 409), another
    # organisation's admin (404), and edit after archiving (409).
    params = {"organization_id": organization.id}
    assert client.post(f"/api/v1/job-descriptions/{job_id}/archive", params=params, headers=headers).status_code == 409
    assert (
        client.post(
            f"/api/v1/job-descriptions/{job_id}/publish", params={"organization_id": other.id}, headers=other_headers
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/v1/job-descriptions/{job_id}",
            params={"organization_id": other.id},
            json={"job_title": "Hijacked"},
            headers=other_headers,
        ).status_code
        == 404
    )
    assert len(events(test_db)) == before

    client.post(f"/api/v1/job-descriptions/{job_id}/publish", params=params, headers=headers)
    assert client.post(f"/api/v1/job-descriptions/{job_id}/publish", params=params, headers=headers).status_code == 409
    client.post(f"/api/v1/job-descriptions/{job_id}/archive", params=params, headers=headers)
    assert (
        client.patch(
            f"/api/v1/job-descriptions/{job_id}", params=params, json={"job_title": "Late"}, headers=headers
        ).status_code
        == 409
    )
    assert [e.action for e in events(test_db)][before:] == ["job.published", "job.archived"]


def test_recruiters_are_recorded_as_the_actor(client, test_db, authenticated_client, monkeypatch):
    organization, headers = create_verified_company_member(
        authenticated_client, test_db, email="recruiter@example.com", role="recruiter"
    )
    response = create_job(client, headers, organization.id, monkeypatch)
    assert response.status_code == 201
    (created,) = events(test_db, "job.created")
    assert created.organization_id == organization.id and created.actor_user_id is not None
