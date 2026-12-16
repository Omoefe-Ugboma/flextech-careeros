"""
L-3 runner: extract the two synthetic job descriptions through the
real endpoint (POST /api/v1/job-descriptions?organization_id=...), on a
fresh scratch SQLite database. Never touches careeros_rebuild_dev or any other database.

    python run_l3.py --dry    fake provider, no network: measures each
                                 request's byte size (the input cap)
    python run_l3.py --live   real provider: at most 2 calls

Run from backend/ (so `app` imports) with PYTHONPATH=. ; output goes to
stdout, application logs (JSON) to stderr.
"""

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = HERE / "files"
JOBS = [("jd1-backend-engineer.txt", "Backend Python Engineer"), ("jd2-data-analyst.txt", "Data Analyst")]
MAX_CALLS = 2
# Model configuration for this run only (process environment, never a
# file): the replacement model and an output cap with room for its
# default (medium) reasoning tokens, which count against the cap.
MODEL = "gpt-6-luna"
OUTPUT_CAP = 16000  # the setting's validated maximum


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode not in ("--dry", "--live"):
        print("usage: run_l3.py --dry | --live")
        return 2

    db_file = HERE / f"l3-{mode[2:]}.sqlite3"
    if db_file.exists():
        db_file.unlink()  # a fresh scratch file each run (this runner's own file only)

    # Before the app is imported: environment beats backend/.env.
    os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    os.environ["PROCESSING_RECOVERY_ENABLED"] = "false"
    os.environ["OPENAI_MAX_RETRIES"] = "0"
    os.environ["OPENAI_GENERATION_MAX_RETRIES"] = "0"
    os.environ["OPENAI_EXTRACTION_MODEL"] = MODEL
    os.environ["OPENAI_EXTRACTION_MAX_OUTPUT_TOKENS"] = str(OUTPUT_CAP)
    if mode == "--dry":
        # The dry run never uses a real key: this placeholder wins over
        # backend/.env, and the provider is fake.
        os.environ["OPENAI_API_KEY"] = "dry-run-placeholder"

    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from app.core import database
    from app.core.config import settings
    from app.core.logging_config import configure_logging
    from app.integrations import openai_client
    from app.main import app
    from app.models.organization import Organization
    from app.models.organization_membership import OrganizationMembership
    from app.models.user import User
    from app.models.user_role import UserRole
    from app.services.auth.token import create_access_token

    # Safety: the engine must be this runner's scratch SQLite file.
    url = database.engine.url
    if url.get_backend_name() != "sqlite" or Path(url.database).resolve() != db_file.resolve():
        print(f"REFUSED: engine is not the scratch file ({url.get_backend_name()})")
        return 3
    print(f"database: scratch SQLite {db_file.name} (verified)")
    if settings.extraction_model != MODEL or settings.OPENAI_EXTRACTION_MAX_OUTPUT_TOKENS != OUTPUT_CAP:
        print("REFUSED: model configuration not applied")
        return 3
    print(f"model: {settings.extraction_model}, max_output_tokens: {OUTPUT_CAP}")
    if settings.PROCESSING_RECOVERY_ENABLED:
        print("REFUSED: recovery worker enabled")
        return 3

    configure_logging(settings.LOG_LEVEL, settings.LOG_FORMAT)

    database.Base.metadata.create_all(bind=database.engine)
    Session = sessionmaker(bind=database.engine, autoflush=False, autocommit=False)

    # --- provider: real (guarded) or fake ---------------------------------
    calls = []

    if mode == "--live":
        if not settings.OPENAI_API_KEY:
            print("REFUSED: no key set")
            return 3
        real = openai_client.get_openai_client()
        real_parse = real.responses.parse

        def guarded_parse(**kwargs):
            if len(calls) >= MAX_CALLS:
                raise RuntimeError("L-3 call guard: call limit reached, not sent")
            calls.append(kwargs)
            return real_parse(**kwargs)

        real.responses.parse = guarded_parse
    else:
        from types import SimpleNamespace
        from app.schemas.job_description import JobDescriptionExtraction

        def fake_parse(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                output_parsed=JobDescriptionExtraction(), status="completed", id="resp_dry",
                _request_id="req_dry",
                usage=SimpleNamespace(input_tokens=0, output_tokens=0,
                                      input_tokens_details=None, output_tokens_details=None),
            )

        fake = SimpleNamespace(responses=SimpleNamespace(parse=fake_parse))
        openai_client.get_openai_client.cache_clear()
        from app.services.job_description import ai_extractor
        ai_extractor.get_openai_client = lambda: fake

    # --- synthetic company admin and organisation ---------------------------
    with Session() as db:
        user = User(email="l3.admin@example.com", hashed_password="x",
                    is_active=True, is_verified=True)
        db.add(user)
        db.flush()
        db.add(UserRole(user_id=user.id, role="job_seeker"))
        organization = Organization(name="L3 Synthetic Company", company_email="l3.company@example.com",
                                    is_active=True, is_verified=True)
        db.add(organization)
        db.flush()
        db.add(OrganizationMembership(user_id=user.id, organization_id=organization.id,
                                      role="company_admin", membership_status="active"))
        db.commit()
        user_id, organization_id = user.id, organization.id

    headers = {"Authorization": f"Bearer {create_access_token(user_id)}"}
    failures = 0

    with TestClient(app) as client:
        for index, (name, title) in enumerate(JOBS, start=1):
            before = len(calls)
            description = (FILES / name).read_text(encoding="utf-8")
            response = client.post(
                "/api/v1/job-descriptions",
                params={"organization_id": organization_id},
                json={"job_title": title, "original_description": description},
                headers=headers,
            )
            body = response.json()
            made = calls[before:]
            size = None
            if made:
                k = made[0]
                size = openai_client.request_size_bytes(openai_client.request_body(
                    k["model"], k["input"], k["text_format"], k["max_output_tokens"],
                    k["metadata"]["operation"]))
            print(f"\nJob {index}: {name}")
            print(f"  HTTP {response.status_code}, processing_status={body.get('processing_status')}, "
                  f"provider calls={len(made)}, request bytes={size}, "
                  f"model={made[0]['model'] if made else None}, "
                  f"max_output_tokens={made[0]['max_output_tokens'] if made else None}, "
                  f"store={made[0]['store'] if made else None}")
            if mode == "--live":
                extracted = body.get("extracted_data") or {}
                for field in ("required_skills", "preferred_skills", "qualifications",
                              "experience_requirement", "employment_type", "responsibilities"):
                    print(f"  {field}: {extracted.get(field)!r}")
            if body.get("processing_status") != "processed" or len(made) != 1:
                failures += 1
                print("  STOP: not processed with exactly one call")
                break  # stop condition: no further calls

    print(f"\ntotal provider calls: {len(calls)} (limit {MAX_CALLS})")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
