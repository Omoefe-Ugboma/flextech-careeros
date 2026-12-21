"""Career workspace: profile details, dashboard, analytics, notifications,
skill gap, job search and saved jobs, application tracking, interview
preparation (AI mocked), CV download/delete and password change.

Synthetic data only. No AI or email call is made.
"""

from datetime import date, datetime, timedelta, timezone

import pytest

from app.models import (
    ApplicationTrackingEvent,
    CandidateJobMatch,
    InterviewPreparation,
    JobApplication,
    SavedJob,
)
from app.models.refresh_token_family import RefreshTokenFamily
from app.schemas.interview_preparation import GeneratedQuestion, InterviewPreparationOutput
from app.services.auth.password import hash_password, verify_password
from app.services.career import interview as interview_service
from tests.test_job_applications import (
    APPROVED_CV_DATA,
    make_candidate,
    make_cv,
    make_job,
)


def make_match(db, candidate, cv, job, score=72.5, missing=("Docker",), matched=("Python",)):
    match = CandidateJobMatch(
        candidate_id=candidate.id,
        cv_document_id=cv.id,
        job_description_id=job.id,
        match_score=score,
        # The shape the matcher stores (services/matching/skill_matcher.py).
        match_results={
            "skills": {
                "required_skills": {
                    "matched_skills": list(matched),
                    "missing_skills": list(missing),
                    "extra_skills": [],
                    "skill_evidence": {},
                    "required_skill_coverage": 50.0,
                },
                "preferred_skills": {
                    "matched_preferred_skills": [],
                    "missing_preferred_skills": ["Kubernetes"],
                    "preferred_skill_coverage": 0.0,
                    "preferred_skill_evidence": {},
                },
            }
        },
    )
    db.add(match)
    db.commit()
    return match


def make_application(db, candidate, cv, job, status="approved"):
    application = JobApplication(
        candidate_id=candidate.id,
        cv_document_id=cv.id,
        job_description_id=job.id,
        status=status,
        processing_status="generated",
        cv_snapshot={"full_name": "Alex Sample"},
        job_snapshot={"job_title": job.job_title},
        job_snapshot_hash="0" * 64,
        content={"cover_letter": "Dear team", "fit_points": []},
    )
    db.add(application)
    db.commit()
    return application


@pytest.fixture
def seeker(test_db, authenticated_client):
    user, headers = authenticated_client(email="alex.sample@example.com")
    candidate = make_candidate(test_db, user.id)
    cv = make_cv(test_db, candidate)
    job = make_job(test_db, title="Senior Python Developer")
    return user, headers, candidate, cv, job


# ------------------------------------------------------------- profile


def test_profile_details_need_a_candidate_profile(client, authenticated_client):
    _, headers = authenticated_client(email="new@example.com")
    assert client.get("/api/v1/candidates/me/details", headers=headers).status_code == 404
    # Completeness still answers (0%) so the dashboard can show it.
    response = client.get("/api/v1/candidates/me/completeness", headers=headers)
    assert response.status_code == 200
    assert response.json()["percent"] == 0


def test_profile_details_are_saved_validated_and_counted(client, seeker):
    _, headers, *_ = seeker
    before = client.get("/api/v1/candidates/me/details", headers=headers).json()

    body = {
        "skills": ["Python", "python", " FastAPI ", "SQL", "Docker", "AWS"],
        "experience": [{"job_title": "Developer", "company": "Example Ltd"}],
        "education": [{"institution": "Example University"}],
        "languages": [{"language": "English", "proficiency": "fluent"}],
        "links": [{"label": "GitHub", "url": "https://github.com/example"}],
        "preferences": {"target_roles": ["Backend Engineer"], "work_arrangements": ["remote"]},
    }
    response = client.put("/api/v1/candidates/me/details", json=body, headers=headers)
    assert response.status_code == 200
    data = response.json()
    # Duplicates (case-insensitive) and whitespace removed.
    assert data["details"]["skills"] == ["Python", "FastAPI", "SQL", "Docker", "AWS"]
    assert data["completeness"]["percent"] > before["completeness"]["percent"]

    again = client.get("/api/v1/candidates/me/details", headers=headers).json()
    assert again["details"]["experience"][0]["company"] == "Example Ltd"


@pytest.mark.parametrize(
    "body",
    [
        {"links": [{"label": "Site", "url": "javascript:alert(1)"}]},
        {"unknown_section": []},
        {"languages": [{"language": "English", "proficiency": "expert"}]},
        {"skills": ["x" * 61]},
        {"experience": [{"job_title": "", "company": "A"}]},
    ],
)
def test_profile_details_reject_invalid_input(client, seeker, body):
    _, headers, *_ = seeker
    response = client.put("/api/v1/candidates/me/details", json=body, headers=headers)
    assert response.status_code == 422


# ------------------------------------------------------------ dashboard


def test_dashboard_for_a_new_account_is_empty_with_a_next_action(client, authenticated_client):
    _, headers = authenticated_client(email="fresh@example.com")
    data = client.get("/api/v1/me/dashboard", headers=headers).json()
    assert data["has_profile"] is False
    assert data["cvs"]["total"] == 0
    assert [a["key"] for a in data["next_actions"]] == ["create_profile"]


def test_dashboard_counts_only_the_users_own_records(client, test_db, seeker, authenticated_client):
    user, headers, candidate, cv, job = seeker
    make_match(test_db, candidate, cv, job, score=80)
    make_application(test_db, candidate, cv, job, status="draft")
    test_db.add(SavedJob(candidate_id=candidate.id, job_description_id=job.id))
    test_db.commit()

    # Another user's data must not be counted.
    other, _ = authenticated_client(email="other@example.com")
    other_candidate = make_candidate(test_db, other.id, email="other@example.com")
    other_cv = make_cv(test_db, other_candidate)
    make_match(test_db, other_candidate, other_cv, job, score=10)

    data = client.get("/api/v1/me/dashboard", headers=headers).json()
    assert data["cvs"]["total"] == 1
    assert data["cvs"]["approved"] == 1
    assert data["cvs"]["has_active"] is True
    assert data["jobs"]["saved"] == 1
    assert data["jobs"]["matched"] == 1
    assert data["jobs"]["best_match"] == 80
    assert data["applications"]["total"] == 1
    assert data["applications"]["awaiting_review"] == 1
    assert data["top_missing_skills"] == [{"key": "Docker", "count": 1}]
    assert "review_applications" in [a["key"] for a in data["next_actions"]]


# ------------------------------------------------- analytics / activity


def test_analytics_only_accepts_fixed_periods(client, seeker):
    _, headers, *_ = seeker
    assert client.get("/api/v1/me/analytics?days=13", headers=headers).status_code == 422
    data = client.get("/api/v1/me/analytics?days=7", headers=headers).json()
    assert len(data["cv_uploads"]) == 7
    assert data["totals"]["cv_uploads"] == 1


def test_analytics_uses_weekly_buckets_for_long_periods(client, seeker):
    _, headers, *_ = seeker
    data = client.get("/api/v1/me/analytics?days=90", headers=headers).json()
    assert len(data["cv_uploads"]) == 13


def test_activity_lists_cv_uploads(client, seeker):
    _, headers, *_ = seeker
    items = client.get("/api/v1/me/activity", headers=headers).json()
    assert any(item["kind"] == "cv" and item["title"] == "CV uploaded" for item in items)


# -------------------------------------------------------- notifications


def test_notifications_unread_until_marked_read(client, test_db, seeker):
    _, headers, candidate, *_ = seeker
    make_cv(test_db, candidate, active=False, review_status="pending_review", approved_data=None)

    data = client.get("/api/v1/me/notifications", headers=headers).json()
    assert data["unread_count"] == 1
    assert data["items"][0]["title"] == "CV ready for review"

    assert client.post("/api/v1/me/notifications/read", headers=headers).status_code == 204
    assert client.get("/api/v1/me/notifications", headers=headers).json()["unread_count"] == 0


def test_notification_preferences_turn_categories_off(client, test_db, seeker):
    _, headers, candidate, *_ = seeker
    make_cv(test_db, candidate, active=False, review_status="pending_review", approved_data=None)
    response = client.put(
        "/api/v1/me/preferences/notifications",
        json={"processing_updates": False, "application_updates": True, "follow_up_reminders": True},
        headers=headers,
    )
    assert response.status_code == 200
    assert client.get("/api/v1/me/notifications", headers=headers).json()["items"] == []


def test_due_follow_up_is_a_reminder(client, test_db, seeker):
    _, headers, candidate, cv, job = seeker
    application = make_application(test_db, candidate, cv, job)
    test_db.add(
        ApplicationTrackingEvent(
            application_id=application.id,
            stage="note",
            occurred_on=date.today(),
            note="Chase recruiter",
            follow_up_on=date.today() - timedelta(days=1),
        )
    )
    test_db.commit()
    client.post("/api/v1/me/notifications/read", headers=headers)
    data = client.get("/api/v1/me/notifications", headers=headers).json()
    reminders = [i for i in data["items"] if i["kind"] == "reminder"]
    assert len(reminders) == 1 and reminders[0]["unread"] is True


# ------------------------------------------------------------ skill gap


def test_skill_gap_is_built_from_matches(client, test_db, seeker):
    _, headers, candidate, cv, job = seeker
    make_match(test_db, candidate, cv, job, missing=("Docker", "AWS"))
    data = client.get("/api/v1/me/skill-gap", headers=headers).json()
    assert data["jobs_analysed"] == 1
    assert {i["skill"] for i in data["missing_skills"]} == {"Docker", "AWS", "Kubernetes"}
    assert data["missing_skills"][0]["jobs_requiring"] == 1
    assert "Python" in data["candidate_skills"]
    assert any("Docker" in r or "AWS" in r for r in data["recommendations"])


def test_skill_gap_and_dashboard_read_the_real_matcher_output(client, test_db, seeker):
    # Runs the real matching endpoint, so the stored result shape is the
    # one the matcher produces, not a hand-written fixture.
    _, headers, candidate, cv, _ = seeker
    job = make_job(
        test_db,
        title="Synthetic Platform Engineer",
        extracted_data={
            "required_skills": ["Python", "Kubernetes"],
            "preferred_skills": ["FastAPI", "Terraform"],
            "qualifications": [],
            "responsibilities": ["Run the platform."],
            "experience_requirement": None,
            "employment_type": None,
        },
    )
    response = client.post(
        "/api/v1/candidate-job-matches",
        headers=headers,
        json={"candidate_id": candidate.id, "cv_document_id": cv.id, "job_description_id": job.id},
    )
    assert response.status_code in (200, 201), response.text

    gap = client.get("/api/v1/me/skill-gap", headers=headers).json()
    row = next(j for j in gap["jobs"] if j["job_description_id"] == job.id)
    assert [s.lower() for s in row["missing_required"]] == ["kubernetes"]
    assert "python" in [s.lower() for s in row["matched_skills"]]
    assert [s.lower() for s in row["missing_preferred"]] == ["terraform"]
    assert row["required_coverage"] == 50.0
    assert "kubernetes" in [i["skill"].lower() for i in gap["missing_skills"]]
    assert "python" in [s["key"].lower() for s in gap["strengths"]]

    dashboard = client.get("/api/v1/me/dashboard", headers=headers).json()
    top = next(m for m in dashboard["top_matches"] if m["job_description_id"] == job.id)
    assert top["matched_skills"] == 1 and top["missing_skills"] == 1


def test_skill_gap_needs_a_profile(client, authenticated_client):
    _, headers = authenticated_client(email="nobody@example.com")
    assert client.get("/api/v1/me/skill-gap", headers=headers).status_code == 404


# ------------------------------------------------- job search and saving


def test_job_search_filters_sorts_and_reports_facets(client, test_db, seeker):
    _, headers, candidate, cv, job = seeker
    junior = make_job(test_db, title="Junior Data Analyst")
    make_job(test_db, title="Hidden Draft", visibility_status="draft")
    make_match(test_db, candidate, cv, junior, score=91)

    data = client.get("/api/v1/jobs/search", headers=headers).json()
    assert data["total"] == 2
    assert set(data["seniorities"]) == {"junior", "senior"}

    assert client.get("/api/v1/jobs/search?seniority=senior", headers=headers).json()["items"][0]["id"] == job.id
    assert client.get("/api/v1/jobs/search?q=analyst", headers=headers).json()["total"] == 1
    assert client.get("/api/v1/jobs/search?skill=fastapi", headers=headers).json()["total"] == 2
    ordered = client.get("/api/v1/jobs/search?sort=match", headers=headers).json()["items"]
    assert ordered[0]["id"] == junior.id and ordered[0]["match_score"] == 91


def test_jobs_show_their_source(client, test_db, seeker):
    _, headers, *_ = seeker
    synthetic = make_job(test_db, title="Fixture Job")
    synthetic.source = "synthetic"
    test_db.commit()
    data = client.get("/api/v1/jobs/search?source=synthetic", headers=headers).json()
    assert [item["source"] for item in data["items"]] == ["synthetic"]


def test_save_and_unsave_a_job(client, test_db, seeker):
    _, headers, _, _, job = seeker
    assert client.put(f"/api/v1/jobs/{job.id}/save", headers=headers).status_code == 204
    assert client.put(f"/api/v1/jobs/{job.id}/save", headers=headers).status_code == 204  # idempotent
    assert test_db.query(SavedJob).count() == 1
    assert client.get("/api/v1/jobs/search?saved_only=true", headers=headers).json()["total"] == 1
    assert client.get(f"/api/v1/jobs/{job.id}", headers=headers).json()["is_saved"] is True
    assert client.delete(f"/api/v1/jobs/{job.id}/save", headers=headers).status_code == 204
    assert test_db.query(SavedJob).count() == 0


def test_unpublished_jobs_cannot_be_viewed_or_saved(client, test_db, seeker):
    _, headers, *_ = seeker
    draft = make_job(test_db, title="Draft", visibility_status="draft")
    assert client.get(f"/api/v1/jobs/{draft.id}", headers=headers).status_code == 404
    assert client.put(f"/api/v1/jobs/{draft.id}/save", headers=headers).status_code == 404


def test_job_search_requires_job_seeker_role(client, authenticated_client):
    _, headers = authenticated_client(email="admin@example.com", role="platform_admin")
    assert client.get("/api/v1/jobs/search", headers=headers).status_code == 403


# --------------------------------------------------------- tracking


def tracking_url(application_id):
    return f"/api/v1/job-applications/{application_id}/tracking"


def test_tracking_requires_an_approved_application(client, test_db, seeker):
    _, headers, candidate, cv, job = seeker
    application = make_application(test_db, candidate, cv, job, status="draft")
    response = client.post(
        tracking_url(application.id),
        json={"stage": "submitted", "occurred_on": str(date.today())},
        headers=headers,
    )
    assert response.status_code == 409
    # A note is allowed on a draft.
    response = client.post(
        tracking_url(application.id),
        json={"stage": "note", "occurred_on": str(date.today()), "note": "Researching the team"},
        headers=headers,
    )
    assert response.status_code == 201


def test_tracking_stage_order(client, test_db, seeker):
    _, headers, candidate, cv, job = seeker
    application = make_application(test_db, candidate, cv, job)
    today = str(date.today())

    def post(stage):
        return client.post(tracking_url(application.id), json={"stage": stage, "occurred_on": today}, headers=headers)

    assert post("interview").status_code == 409  # not submitted yet
    assert post("submitted").status_code == 201
    assert post("submitted").status_code == 409  # only once
    assert post("interview").status_code == 201
    response = post("offer")
    assert response.status_code == 201
    assert response.json()["current_stage"] == "offer"
    assert post("rejected").status_code == 409  # final outcome recorded


def test_tracking_is_private_to_the_owner(client, test_db, seeker, authenticated_client):
    _, _, candidate, cv, job = seeker
    application = make_application(test_db, candidate, cv, job)
    other, other_headers = authenticated_client(email="intruder@example.com")
    make_candidate(test_db, other.id, email="intruder@example.com")
    assert client.get(tracking_url(application.id), headers=other_headers).status_code == 404
    response = client.post(
        tracking_url(application.id),
        json={"stage": "submitted", "occurred_on": str(date.today())},
        headers=other_headers,
    )
    assert response.status_code == 404


def test_follow_up_can_be_completed(client, test_db, seeker):
    _, headers, candidate, cv, job = seeker
    application = make_application(test_db, candidate, cv, job)
    created = client.post(
        tracking_url(application.id),
        json={"stage": "note", "occurred_on": str(date.today()), "follow_up_on": str(date.today())},
        headers=headers,
    ).json()
    event_id = created["events"][0]["id"]
    done = client.post(f"{tracking_url(application.id)}/{event_id}/follow-up-done", headers=headers)
    assert done.status_code == 200
    assert done.json()["events"][0]["follow_up_done"] is True


# ---------------------------------------------------- interview preparation


def fake_output(evidence_ids):
    return InterviewPreparationOutput(
        questions=[
            GeneratedQuestion(
                category="behavioural",
                question="Tell me about an API you built.",
                rationale="Tests the requirement to build APIs.",
                answer_structure=["Situation", "Task", "Action", "Result"],
                cv_evidence_ids=evidence_ids,
            ),
            GeneratedQuestion(
                category="technical",
                question="   ",
                rationale="",
                answer_structure=[],
                cv_evidence_ids=[],
            ),
        ]
    )


def test_interview_preparation_keeps_only_real_cv_evidence(client, test_db, seeker, monkeypatch):
    _, headers, _, _, job = seeker
    captured = {}

    def fake_generate(cv_input, job_input):
        captured["cv"] = cv_input
        captured["job"] = job_input
        return fake_output(["work_experience[0].responsibilities[0]", "invented[9]"])

    monkeypatch.setattr(interview_service, "generate_questions", fake_generate)
    response = client.post("/api/v1/interview-preparations", json={"job_description_id": job.id}, headers=headers)
    assert response.status_code == 201
    data = response.json()

    # The blank question is dropped; the invented evidence id is dropped.
    assert data["question_count"] == 1
    evidence = data["questions"][0]["evidence"]
    assert [e["id"] for e in evidence] == ["work_experience[0].responsibilities[0]"]
    assert evidence[0]["text"] == "Built REST APIs."
    # Contact details never reach the AI input.
    serialised = repr(captured["cv"])
    assert APPROVED_CV_DATA["email"] not in serialised
    assert APPROVED_CV_DATA["phone"] not in serialised


def test_interview_preparation_needs_an_active_approved_cv(client, test_db, authenticated_client):
    user, headers = authenticated_client(email="nocv@example.com")
    make_candidate(test_db, user.id, email="nocv@example.com")
    job = make_job(test_db)
    response = client.post("/api/v1/interview-preparations", json={"job_description_id": job.id}, headers=headers)
    assert response.status_code == 409


def test_interview_preparation_without_ai_configuration_is_503(client, seeker, monkeypatch):
    from app.core.config import settings

    _, headers, _, _, job = seeker
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)
    response = client.post("/api/v1/interview-preparations", json={"job_description_id": job.id}, headers=headers)
    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]


def test_interview_answers_and_privacy(client, test_db, seeker, monkeypatch, authenticated_client):
    _, headers, _, _, job = seeker
    monkeypatch.setattr(interview_service, "generate_questions", lambda c, j: fake_output([]))
    prep = client.post("/api/v1/interview-preparations", json={"job_description_id": job.id}, headers=headers).json()

    url = f"/api/v1/interview-preparations/{prep['id']}"
    response = client.patch(
        url,
        json={"notes": "Practise STAR", "answers": {"q1": {"answer": "At Example Ltd...", "status": "ready"}}},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["ready_count"] == 1
    assert client.patch(url, json={"answers": {"q99": {"answer": "x"}}}, headers=headers).status_code == 422

    other, other_headers = authenticated_client(email="peek@example.com")
    make_candidate(test_db, other.id, email="peek@example.com")
    assert client.get(url, headers=other_headers).status_code == 404
    assert client.delete(url, headers=other_headers).status_code == 404
    assert client.delete(url, headers=headers).status_code == 204
    assert test_db.query(InterviewPreparation).count() == 0


# ---------------------------------------------------------- CV files


def test_active_cv_and_cv_with_applications_cannot_be_deleted(client, test_db, seeker):
    _, headers, candidate, cv, job = seeker
    assert client.delete(f"/api/v1/candidates/me/cvs/{cv.id}", headers=headers).status_code == 409

    used = make_cv(test_db, candidate, active=False)
    make_application(test_db, candidate, used, job)
    assert client.delete(f"/api/v1/candidates/me/cvs/{used.id}", headers=headers).status_code == 409


def test_inactive_cv_can_be_deleted_by_its_owner_only(client, test_db, seeker, authenticated_client):
    _, headers, candidate, _, _ = seeker
    spare = make_cv(test_db, candidate, active=False)
    other, other_headers = authenticated_client(email="thief@example.com")
    make_candidate(test_db, other.id, email="thief@example.com")
    assert client.delete(f"/api/v1/candidates/me/cvs/{spare.id}", headers=other_headers).status_code == 404
    assert client.delete(f"/api/v1/candidates/me/cvs/{spare.id}", headers=headers).status_code == 204


def test_cv_download_refuses_paths_outside_storage(client, test_db, seeker):
    _, headers, _, cv, _ = seeker
    cv.file_path = "../../etc/passwd"
    test_db.commit()
    assert client.get(f"/api/v1/candidates/me/cvs/{cv.id}/download", headers=headers).status_code == 404


# ------------------------------------------------------ password change


def test_change_password_checks_current_and_ends_sessions(client, test_db, authenticated_client):
    user, headers = authenticated_client(email="changer@example.com")
    user.hashed_password = hash_password("old-password-123")
    test_db.add(
        RefreshTokenFamily(user_id=user.id, absolute_expires_at=datetime.now(timezone.utc) + timedelta(days=30))
    )
    test_db.commit()

    wrong = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "not-the-password", "new_password": "new-password-456"},
        headers=headers,
    )
    assert wrong.status_code == 400

    same = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "old-password-123", "new_password": "old-password-123"},
        headers=headers,
    )
    assert same.status_code == 422

    short = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "old-password-123", "new_password": "short"},
        headers=headers,
    )
    assert short.status_code == 422

    ok = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "old-password-123", "new_password": "new-password-456"},
        headers=headers,
    )
    assert ok.status_code == 204
    test_db.refresh(user)
    assert verify_password("new-password-456", user.hashed_password)
    family = test_db.query(RefreshTokenFamily).filter_by(user_id=user.id).one()
    assert family.revoked_at is not None


def test_change_password_verifies_against_the_latest_row_not_a_cached_one(test_db, authenticated_client):
    """The session holds a User loaded before the password was replaced:
    the old password must be refused, because the check reads the row
    afresh under the lock instead of trusting the cached object.

    The replacement is written with raw SQL in the session's open
    transaction, so it is in the database but the identity map still
    holds the stale hash (a commit would expire it and hide the bug).
    Real cross-connection concurrency is in test_change_password_postgres.py.
    """
    from sqlalchemy import text

    from app.models.user import User
    from app.services.auth.password_reset import (
        CurrentPasswordIncorrectError,
        change_user_password,
    )

    user, _ = authenticated_client(email="stale@example.com")
    user.hashed_password = hash_password("old-password-123")
    test_db.commit()
    cached = test_db.get(User, user.id)
    assert verify_password("old-password-123", cached.hashed_password)

    test_db.execute(
        text("UPDATE users SET hashed_password = :h WHERE id = :id"),
        {"h": hash_password("someone-elses-789"), "id": cached.id},
    )
    # Still stale in the identity map.
    assert verify_password("old-password-123", cached.__dict__["hashed_password"])

    with pytest.raises(CurrentPasswordIncorrectError):
        change_user_password(test_db, cached.id, "old-password-123", "attacker-choice-000")

    # Refused and rolled back: the new password was never stored.
    stored = test_db.execute(text("SELECT hashed_password FROM users WHERE id = :id"), {"id": cached.id}).scalar_one()
    assert not verify_password("attacker-choice-000", stored)


def test_change_password_locks_the_user_row_before_verifying(test_db, authenticated_client, monkeypatch):
    """Order of operations: the first read of the user is the locking
    SELECT ... FOR NO KEY UPDATE, and the current password is verified
    only after it. (SQLite ignores row locks; the real lock is exercised
    in test_change_password_postgres.py.)"""
    from sqlalchemy import event

    import app.services.auth.password as password_module
    from app.models.user import User
    from app.services.auth.password_reset import change_user_password

    user, _ = authenticated_client(email="order@example.com")
    user.hashed_password = hash_password("old-password-123")
    test_db.commit()
    user_id = user.id
    test_db.expunge_all()

    steps = []

    def on_execute(state):
        if state.is_select and User in [d.get("entity") for d in state.statement.column_descriptions]:
            lock = state.statement._for_update_arg
            steps.append(("select_user", None if lock is None else ("key_share" if lock.key_share else "update")))

    real_verify = password_module.verify_password

    def recording_verify(plain, hashed):
        steps.append(("verify", None))
        return real_verify(plain, hashed)

    monkeypatch.setattr(password_module, "verify_password", recording_verify)
    event.listen(test_db, "do_orm_execute", on_execute)
    try:
        change_user_password(test_db, user_id, "old-password-123", "new-password-456")
    finally:
        event.remove(test_db, "do_orm_execute", on_execute)

    verify_at = steps.index(("verify", None))
    user_reads_before_verify = [s for s in steps[:verify_at] if s[0] == "select_user"]
    assert user_reads_before_verify == [("select_user", "key_share")], steps
