"""What the recovery rehearsal runs INSIDE its containers
(scripts/recovery_rehearsal.py). Test environments and synthetic data only.

    python recovery_app.py seed COUNT   accounts, each with its own CV file
    python recovery_app.py before       use the application before the backup
    python recovery_app.py late         one more CV, after the backup
    python recovery_app.py check        is everything back, and does it work?

/state/state.json carries what "check" must find again.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import sys
import zipfile
from pathlib import Path

if os.environ.get("APP_ENV") != "test" or os.environ.get("AI_PROVIDER") != "fake":
    sys.exit("recovery_app: APP_ENV must be 'test' and AI_PROVIDER 'fake'.")

STATE = Path("/state/state.json")
SIZES = (0, 40_000, 200_000, 700_000, 1_500_000)  # added to a small document
CASEY = "casey.candidate@example.com"


def document(number: int, path: Path) -> int:
    """A real, readable DOCX that is unlike every other one."""
    from scripts import seed_e2e

    seed_e2e.build_docx(seed_e2e.cv_document_text(seed_e2e.CASEY_CV) + f"\nReference {number}", path)
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr("word/media/photo.bin", random.Random(number).randbytes(SIZES[number % len(SIZES)]))
    return path.stat().st_size


def seed(count: int) -> None:
    from app.core.database import SessionLocal
    from app.models import Candidate, CVDocument
    from app.models.user import User
    from app.models.user_role import UserRole
    from app.services.auth.password import hash_password
    from scripts import seed_e2e

    if seed_e2e.main() != 0:
        sys.exit(1)
    hashed = hash_password(os.environ["E2E_PASSWORD"])
    with SessionLocal() as db:
        for number in range(count):
            email = f"person{number:04d}@example.com"
            user = User(email=email, full_name="Synthetic Person", hashed_password=hashed, is_active=True)
            user.is_verified = True
            db.add(user)
            db.flush()
            db.add(UserRole(user_id=user.id, role="job_seeker"))
            candidate = Candidate(user_id=user.id, full_name="Synthetic Person", email=email)
            db.add(candidate)
            db.flush()
            path = Path("storage/cvs") / f"{random.Random(number).getrandbits(128):032x}.docx"
            db.add(
                CVDocument(
                    candidate_id=candidate.id, is_active=True, original_filename=f"cv-{number}.docx",
                    stored_filename=path.name, file_path=path.as_posix(), file_type="docx",
                    file_size=document(number, path), processing_status="processed",
                    extracted_data=seed_e2e.CASEY_CV, review_status="approved", approved_data=seed_e2e.CASEY_CV,
                )
            )  # fmt: skip
        db.commit()


class Person:
    def __init__(self, email: str, password: str | None = None) -> None:
        import httpx

        self.http = httpx.Client(base_url="http://app:8080", timeout=90)
        self.answer = self.http.post(
            "/api/v1/auth/login", json={"email": email, "password": password or os.environ["E2E_PASSWORD"]}
        )
        if self.answer.status_code == 200:
            self.http.headers["Authorization"] = f"Bearer {self.answer.json()['access_token']}"

    def get(self, url: str):
        return self.http.get(f"/api/v1{url}")

    def upload(self, number: int):
        path = Path(f"/tmp/upload-{number}.docx")
        document(number, path)
        me = self.get("/candidates/me").json()["id"]
        return self.http.post(
            f"/api/v1/candidates/{me}/cv",
            data={"data_acknowledgement": "synthetic_data"},
            files={"file": ("uploaded.docx", path.read_bytes())},
        )

    def files(self) -> dict[str, str]:
        """Every CV of this person, downloaded: id -> SHA-256."""
        return {
            str(cv["id"]): hashlib.sha256(self.get(f"/candidates/me/cvs/{cv['id']}/download").content).hexdigest()
            for cv in self.get("/candidates/me/cvs").json()
        }


def before() -> None:
    casey = Person(CASEY)
    if casey.upload(9001).status_code != 201:
        sys.exit("the upload before the backup failed")
    job = casey.get("/jobs").json()[0]["id"]
    made = casey.http.post("/api/v1/job-applications", json={"job_description_id": job})
    if made.status_code not in (200, 201):
        sys.exit(f"the application before the backup failed: {made.status_code}")
    pages = ["/candidates/me/cvs", "/candidates/me", "/job-applications", "/jobs", "/me/dashboard"]
    STATE.write_text(
        json.dumps(
            {
                "files": casey.files(),
                "pages": {page: casey.get(page).json() for page in pages},
                "cookies": {cookie.name: cookie.value for cookie in casey.http.cookies.jar},
                "person": Person("person0003@example.com").files(),
            }
        )
    )


def late() -> None:
    answer = Person(CASEY).upload(9002)
    state = json.loads(STATE.read_text())
    STATE.write_text(json.dumps(state | {"late": answer.json()["id"]}))


def check() -> int:
    state, results = json.loads(STATE.read_text()), {}
    casey = Person(CASEY)
    results["a restored account signs in"] = casey.answer.status_code == 200
    results["a wrong password is refused"] = Person(CASEY, "Not-the-password-1").answer.status_code == 401
    for page, content in state["pages"].items():
        results[f"unchanged: {page}"] = casey.get(page).json() == content
    results["every CV downloads with its original contents"] = casey.files() == state["files"]
    other = Person("person0003@example.com")
    results["another person's CV too"] = other.files() == state["person"] and bool(state["person"])
    theirs = next(iter(state["files"]))
    refused = other.get(f"/candidates/me/cvs/{theirs}/download").status_code
    results["nobody can download someone else's CV"] = refused == 404
    results["the CV uploaded after the backup is gone"] = str(state["late"]) not in casey.files()

    new = casey.upload(9003)
    body = new.json()
    results["a new CV is stored and read"] = new.status_code == 201 and body.get("processing_status") == "processed"
    number = body.get("id", 0)
    results["its number does not collide"] = number not in map(int, state["files"])
    expected = hashlib.sha256(Path("/tmp/upload-9003.docx").read_bytes()).hexdigest()
    results["it downloads unchanged"] = casey.files().get(str(number)) == expected
    results["it can be deleted"] = casey.http.delete(f"/api/v1/candidates/me/cvs/{number}").status_code == 204
    gone = casey.get(f"/candidates/me/cvs/{number}/download").status_code
    results["and is then gone"] = gone == 404
    recruiter = Person("rita.recruiter@example.com")
    results["a recruiter signs in"] = recruiter.answer.status_code == 200
    print(json.dumps(results))
    return 0 if all(results.values()) else 1


def refresh() -> None:
    """Does a session from before the disaster still work? Prints the status."""
    import httpx

    cookies = json.loads(STATE.read_text())["cookies"]
    answer = httpx.post("http://app:8080/api/v1/auth/refresh", cookies=cookies, timeout=30)
    print(answer.status_code)


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "seed":
        seed(int(sys.argv[2]))
    elif action in ("before", "late", "check", "refresh"):
        sys.exit({"before": before, "late": late, "check": check, "refresh": refresh}[action]())
    else:
        sys.exit("usage: recovery_app.py seed COUNT | before | late | check | refresh")
