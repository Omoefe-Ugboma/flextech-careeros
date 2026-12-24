"""What the smoke check does not cover, right after a release. Run by check-release.sh
INSIDE the running machine, against the public address.

Free memory; demo mode; one CV at a time; spending limits; database revision
and tables; and the CV upload limits, with made-up files that must all be
refused. Nothing is uploaded: every file breaks a rule, and the CV list must
be the same afterwards. Prints no personal data and no secret.
"""

import os
import sys

available = next(int(line.split()[1]) // 1024 for line in open("/proc/meminfo") if line.startswith("MemAvailable"))

sys.path[:0] = [os.getcwd(), "/app/backend"]
import httpx  # noqa: E402
from app.core import release_controls  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from scripts.smoke_check import choose_account  # noqa: E402
from sqlalchemy import text  # noqa: E402

HEAD, TABLES = "c6e2f8a4d1b9", 36
failed = 0


def check(name, ok, seen):
    global failed
    failed += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {seen}")


check("free memory at least 64 MB", available >= 64, f"{available} MB")
check(
    "demo mode, real data not approved",
    (settings.DATA_MODE, release_controls.REAL_DATA_RELEASE_APPROVED) == ("demo", False),
    settings.DATA_MODE,
)
check("one CV at a time", settings.CV_PARSE_MAX_PROCESSES == 1, settings.CV_PARSE_MAX_PROCESSES)
limits = (str(settings.AI_DAILY_BUDGET_USD), str(settings.AI_MONTHLY_BUDGET_USD))
check("AI limits a day and a month", limits == ("0.50", "4.00"), limits)
with SessionLocal() as db:
    revision = db.scalar(text("SELECT version_num FROM alembic_version"))
    tables = db.scalar(
        text("SELECT count(*) FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace")
    )
check("database revision and tables", (revision, tables) == (HEAD, TABLES), f"{revision}, {tables}")

with httpx.Client(base_url=sys.argv[1], timeout=60) as client:
    ready = client.get("/health/ready")
    check("ready", ready.status_code == 200, ready.status_code)
    config = client.get("/api/v1/config").json()
    check(
        "public config says synthetic data",
        (config["data_mode"], config["cv_upload_acknowledgement"]) == ("demo", "synthetic_data"),
        config["data_mode"],
    )
    account = choose_account(os.environ)
    login = client.post("/api/v1/auth/login", json={"email": account.email, "password": account.password})
    if login.status_code != 200:
        check("demo sign-in", False, login.status_code)
        sys.exit(1)
    client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
    me = client.get("/api/v1/candidates/me").json()["id"]
    before = client.get("/api/v1/candidates/me/cvs").json()

    def upload(name, filename, content, acknowledgement, expected):
        data = {"data_acknowledgement": acknowledgement} if acknowledgement else {}
        answer = client.post(f"/api/v1/candidates/{me}/cv", files={"file": (filename, content)}, data=data)
        check(f"refused: {name}", answer.status_code == expected, answer.status_code)

    five = 5 * 1024 * 1024
    upload("no synthetic-data confirmation", "synthetic.txt", b"synthetic", None, 422)
    upload("not a PDF or DOCX", "synthetic.txt", b"synthetic", "synthetic_data", 400)
    upload("PDF by name only", "synthetic.pdf", b"synthetic", "synthetic_data", 400)
    upload("empty file", "synthetic.pdf", b"", "synthetic_data", 400)
    upload("one byte over 5 MB", "synthetic.pdf", b"x" * (five + 1), "synthetic_data", 413)
    upload("6 MB", "synthetic.pdf", b"x" * (five + 1024 * 1024), "synthetic_data", 413)
    after = client.get("/api/v1/candidates/me/cvs").json()
    check(
        "nothing was stored",
        [c["id"] for c in before] == [c["id"] for c in after],
        f"{len(after)} CVs before and after",
    )
    client.post("/api/v1/auth/logout")
print("RELEASE CHECKS PASSED" if not failed else f"{failed} CHECK(S) FAILED")
sys.exit(1 if failed else 0)
