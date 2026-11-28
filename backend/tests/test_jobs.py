
from app.models.job_description import JobDescription


def create_discovery_job(
    db,
    title,
    visibility_status,
    processing_status="processed",
):
    job = JobDescription(
        job_title=title,
        company_name="FlexTech Test Company",
        location="Mauritius",
        original_description=(
            "We are seeking a software developer with "
            "Python, FastAPI and PostgreSQL experience."
        ),
        processing_status=processing_status,
        visibility_status=visibility_status,
        extracted_data={
            "required_skills": ["Python", "FastAPI"],
            "preferred_skills": ["Docker"],
            "qualifications": ["Computer Science"],
        },
    )

    db.add(job)
    db.commit()
    db.refresh(job)

    return job


def test_job_seeker_can_discover_published_jobs(
    client,
    test_db,
    authenticated_client,
):
    _, headers = authenticated_client(
        email="discovery-user@example.com",
        role="job_seeker",
    )

    published_job = create_discovery_job(
        test_db,
        "Published Python Developer",
        "published",
    )

    response = client.get(
        "/api/v1/jobs",
        headers=headers,
    )

    assert response.status_code == 200

    jobs = response.json()

    assert len(jobs) == 1
    assert jobs[0]["id"] == published_job.id
    assert jobs[0]["visibility_status"] == "published"


def test_job_discovery_excludes_draft_and_archived_jobs(
    client,
    test_db,
    authenticated_client,
):
    _, headers = authenticated_client(
        email="visibility-user@example.com",
        role="job_seeker",
    )

    create_discovery_job(
        test_db,
        "Published Developer",
        "published",
    )

    create_discovery_job(
        test_db,
        "Draft Developer",
        "draft",
    )

    create_discovery_job(
        test_db,
        "Archived Developer",
        "archived",
    )

    response = client.get(
        "/api/v1/jobs",
        headers=headers,
    )

    assert response.status_code == 200

    jobs = response.json()

    assert len(jobs) == 1
    assert jobs[0]["job_title"] == "Published Developer"


def test_job_discovery_excludes_unprocessed_jobs(
    client,
    test_db,
    authenticated_client,
):
    _, headers = authenticated_client(
        email="processing-user@example.com",
        role="job_seeker",
    )

    create_discovery_job(
        test_db,
        "Processed Developer",
        "published",
    )

    create_discovery_job(
        test_db,
        "Failed Extraction Developer",
        "published",
        processing_status="extraction_failed",
    )

    response = client.get(
        "/api/v1/jobs",
        headers=headers,
    )

    assert response.status_code == 200

    jobs = response.json()

    assert len(jobs) == 1
    assert jobs[0]["job_title"] == "Processed Developer"


def test_job_discovery_rejects_users_without_job_seeker_role(
    client,
    authenticated_client,
):
    _, headers = authenticated_client(
        email="company-user@example.com",
        role="platform_admin",
    )

    response = client.get(
        "/api/v1/jobs",
        headers=headers,
    )

    assert response.status_code == 403


def test_job_discovery_rejects_unauthenticated_users(client):
    response = client.get("/api/v1/jobs")

    assert response.status_code == 401


def test_job_discovery_supports_pagination(
    client,
    test_db,
    authenticated_client,
):
    _, headers = authenticated_client(
        email="pagination-user@example.com",
        role="job_seeker",
    )

    for number in range(3):
        create_discovery_job(
            test_db,
            f"Published Developer {number}",
            "published",
        )

    response = client.get(
        "/api/v1/jobs",
        params={"skip": 0, "limit": 2},
        headers=headers,
    )

    assert response.status_code == 200
    assert len(response.json()) == 2
