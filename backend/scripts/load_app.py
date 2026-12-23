"""What the load test runs INSIDE its containers (scripts/load_test.py).

    python load_app.py seed 40      synthetic accounts, each with an approved CV
    uvicorn load_app:app            the real application, with a slower fake AI

The deterministic fake AI answers at once; a real provider takes seconds,
and it is that wait which holds threads and AI slots. LOAD_AI_SECONDS is
added to every fake answer. Test environments only.
"""

from __future__ import annotations

import os
import sys
import time

if os.environ.get("APP_ENV") != "test" or os.environ.get("AI_PROVIDER") != "fake":
    sys.exit("load_app: APP_ENV must be 'test' and AI_PROVIDER 'fake'.")


def seed(count: int) -> None:
    from pathlib import Path

    from app.core.database import SessionLocal
    from app.models import Candidate, CVDocument
    from app.models.user import User
    from app.models.user_role import UserRole
    from app.services.auth.password import hash_password
    from scripts import seed_e2e

    if seed_e2e.main() != 0:
        sys.exit(1)
    hashed = hash_password(os.environ["E2E_PASSWORD"])
    path = Path("storage/cvs/load-cv.docx")
    size = seed_e2e.build_docx(seed_e2e.cv_document_text(seed_e2e.CASEY_CV), path)
    with SessionLocal() as db:
        for number in range(count):
            email = f"load{number:03d}@example.com"
            user = User(email=email, full_name="Load Tester", hashed_password=hashed, is_active=True, is_verified=True)
            db.add(user)
            db.flush()
            db.add(UserRole(user_id=user.id, role="job_seeker"))
            candidate = Candidate(user_id=user.id, full_name="Load Tester", email=email)
            db.add(candidate)
            db.flush()
            db.add(
                CVDocument(
                    candidate_id=candidate.id,
                    is_active=True,
                    original_filename="cv.docx",
                    stored_filename=f"load-{number}.docx",
                    file_path=path.as_posix(),
                    file_type="docx",
                    file_size=size,
                    processing_status="processed",
                    extracted_data=seed_e2e.CASEY_CV,
                    review_status="approved",
                    approved_data=seed_e2e.CASEY_CV,
                )
            )
        db.commit()


if __name__ == "__main__":
    if sys.argv[1:2] != ["seed"]:
        sys.exit("usage: load_app.py seed COUNT")
    seed(int(sys.argv[2]))
else:
    from app.integrations import fake_ai
    from app.serve import app  # noqa: F401

    def _slow(original):
        def call(self, **kwargs):
            time.sleep(float(os.environ.get("LOAD_AI_SECONDS", "3")))
            return original(self, **kwargs)

        return call

    fake_ai._Responses.parse = _slow(fake_ai._Responses.parse)
