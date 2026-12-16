"""
L-4 server: the real backend on a fresh scratch SQLite database, seeded
from l4-seed.json (synthetic records extracted in L-2 and L-3), for
generation, review, editing and approval in the browser.

    python serve_l4.py --dry    fake provider, placeholder key, no network
    python serve_l4.py --live   real provider: at most 2 generation calls

Run from backend/ with PYTHONPATH=. ; listens on 127.0.0.1:8799 only.
The test sign-in is written to l4-test-login.txt (scratch only).
"""

import json
import os
import secrets
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = 8799
FRONTEND = "http://localhost:5299"
MAX_CALLS = 2
MODEL = "gpt-6-luna"
OUTPUT_CAP = 16000  # generation cap for this run only; room for reasoning
LOGIN_EMAIL = "l4.synthetic@example.com"


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode not in ("--dry", "--live"):
        print("usage: serve_l4.py --dry | --live")
        return 2

    db_file = HERE / f"l4-{mode[2:]}.sqlite3"
    if db_file.exists():
        db_file.unlink()  # this launcher's own scratch file only

    # Before the app is imported: the environment beats backend/.env.
    os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    os.environ["PROCESSING_RECOVERY_ENABLED"] = "false"
    os.environ["OPENAI_MAX_RETRIES"] = "0"
    os.environ["OPENAI_GENERATION_MAX_RETRIES"] = "0"
    os.environ["OPENAI_GENERATION_MODEL"] = MODEL
    os.environ["OPENAI_GENERATION_MAX_OUTPUT_TOKENS"] = str(OUTPUT_CAP)
    os.environ["CORS_ORIGINS"] = FRONTEND
    os.environ["FRONTEND_URL"] = FRONTEND
    if mode == "--dry":
        os.environ["OPENAI_API_KEY"] = "dry-run-placeholder"

    import uvicorn
    from sqlalchemy.orm import sessionmaker

    from app.core import database
    from app.core.config import settings
    from app.integrations import openai_client
    from app.main import app
    from app.models import Candidate, CVDocument, JobDescription
    from app.models.user import User
    from app.models.user_role import UserRole
    from app.services.auth.password import hash_password
    from app.services.job_application import ai_generator

    url = database.engine.url
    if url.get_backend_name() != "sqlite" or Path(url.database).resolve() != db_file.resolve():
        print(f"REFUSED: engine is not the scratch file ({url.get_backend_name()})")
        return 3
    if settings.generation_model != MODEL or settings.OPENAI_GENERATION_MAX_OUTPUT_TOKENS != OUTPUT_CAP:
        print("REFUSED: model configuration not applied")
        return 3
    if settings.PROCESSING_RECOVERY_ENABLED or settings.OPENAI_GENERATION_MAX_RETRIES != 0:
        print("REFUSED: recovery on or retries not 0")
        return 3

    # --- seed ---------------------------------------------------------------
    seed = json.loads((HERE / "l4-seed.json").read_text(encoding="utf-8"))
    database.Base.metadata.create_all(bind=database.engine)
    Session = sessionmaker(bind=database.engine, autoflush=False, autocommit=False)
    password = secrets.token_urlsafe(18)

    with Session() as db:
        user = User(email=LOGIN_EMAIL, hashed_password=hash_password(password),
                    is_active=True, is_verified=True)
        db.add(user)
        db.flush()
        db.add(UserRole(user_id=user.id, role="job_seeker"))
        candidate = Candidate(user_id=user.id, full_name="Alex Synthetic", email=LOGIN_EMAIL)
        db.add(candidate)
        db.flush()
        db.add(CVDocument(
            candidate_id=candidate.id, is_active=True,
            original_filename=seed["cv"]["original_filename"],
            stored_filename="l4-synthetic-cv.docx", file_path="storage/l4-synthetic-cv.docx",
            file_type="docx", file_size=1024, processing_status="processed",
            extracted_data=seed["cv"]["approved_data"],
            review_status="approved", approved_data=seed["cv"]["approved_data"],
        ))
        for job in seed["jobs"]:
            db.add(JobDescription(processing_status="processed", visibility_status="published", **job))
        db.commit()

    (HERE / "l4-test-login.txt").write_text(
        f"L-4 scratch test sign-in (synthetic, this run only)\nemail: {LOGIN_EMAIL}\npassword: {password}\n",
        encoding="utf-8")

    # --- provider: real (guarded) or fake ------------------------------------
    calls = []

    if mode == "--live":
        if not settings.OPENAI_API_KEY:
            print("REFUSED: no key set")
            return 3
        real = openai_client.get_openai_client()
        real_parse = real.responses.parse

        def guarded_parse(**kwargs):
            if len(calls) >= MAX_CALLS:
                print("L-4 call guard: limit reached, request NOT sent", flush=True)
                raise RuntimeError("L-4 call guard: call limit reached, not sent")
            calls.append(kwargs["model"])
            print(f"provider call {len(calls)} of {MAX_CALLS} ({kwargs['model']}, "
                  f"max_output_tokens={kwargs['max_output_tokens']}, store={kwargs['store']}, "
                  f"request bytes={request_bytes(kwargs)})", flush=True)
            return real_parse(**kwargs)

        real.responses.parse = guarded_parse
    else:
        from types import SimpleNamespace
        from app.schemas.application_generation import (
            ApplicationGenerationOutput, EvidenceReference, GeneratedFitPoint)

        skill = seed["cv"]["approved_data"]["skills"][0]

        def fake_parse(**kwargs):
            calls.append(kwargs["model"])
            print(f"fake provider call {len(calls)} ({kwargs['model']}, "
                  f"max_output_tokens={kwargs['max_output_tokens']}, store={kwargs['store']}, "
                  f"request bytes={request_bytes(kwargs)})", flush=True)
            output = ApplicationGenerationOutput(
                cover_letter="Dear hiring team, this is a dry-run cover letter for testing only.",
                fit_points=[GeneratedFitPoint(
                    statement=f"Works with {skill} (dry run).", requirement_id="required_skills[0]",
                    evidence=[EvidenceReference(source_id="skills[0]", quote=skill)])],
            )
            return SimpleNamespace(
                output_parsed=output, status="completed", id="resp_dry", _request_id="req_dry",
                usage=SimpleNamespace(input_tokens=0, output_tokens=0,
                                      input_tokens_details=None, output_tokens_details=None))

        fake = SimpleNamespace(responses=SimpleNamespace(parse=fake_parse))
        ai_generator.get_openai_client = lambda: fake

    def request_bytes(kwargs):
        return openai_client.request_size_bytes(openai_client.request_body(
            kwargs["model"], kwargs["input"], kwargs["text_format"],
            kwargs["max_output_tokens"], kwargs["metadata"]["operation"]))

    print(f"database: scratch SQLite {db_file.name} (verified); model {MODEL}, cap {OUTPUT_CAP}; "
          f"mode {mode[2:]}; serving on 127.0.0.1:{PORT}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
