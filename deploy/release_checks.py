"""What the smoke check does not cover, right after a release. Run by check-release.sh.

    release_checks.py inside          in the running machine: memory, settings, database
    release_checks.py outside <site>  from another computer: what a visitor meets

The second part cannot run in the machine: once CLIENT_IP_HEADER is set, the
application refuses a sign-in whose address is not public, and a machine that
calls its own public address arrives with a private one.

Free memory; demo mode; one CV at a time; spending limits; database revision
and tables; and the CV upload limits, with made-up files that must all be
refused. Nothing is uploaded: every file breaks a rule, and the CV list must
be the same afterwards. Prints no personal data and no secret.
"""

import os
import sys

sys.path[:0] = [os.getcwd(), "/app/backend"]

HEAD, TABLES = "a3e7b1c5d9f2", 41
failed = 0


def check(name, ok, seen):
    global failed
    failed += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {seen}")


if sys.argv[1] == "inside":
    available = next(int(line.split()[1]) // 1024 for line in open("/proc/meminfo") if line.startswith("MemAvailable"))
    from app.core import release_controls
    from app.core.config import settings
    from app.core.database import SessionLocal
    from sqlalchemy import text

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
else:
    import http.client

    import httpx
    from scripts.smoke_check import choose_account

    with httpx.Client(base_url=sys.argv[2], timeout=60) as client:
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
            if account.is_demo:
                expected = 403  # a demo account may not upload at all
            answer = client.post(f"/api/v1/candidates/{me}/cv", files={"file": (filename, content)}, data=data)
            check(f"refused: {name}", answer.status_code == expected, answer.status_code)

        five = 5 * 1024 * 1024
        upload("no synthetic-data confirmation", "synthetic.txt", b"synthetic", None, 422)
        upload("not a PDF or DOCX", "synthetic.txt", b"synthetic", "synthetic_data", 400)
        upload("PDF by name only", "synthetic.pdf", b"synthetic", "synthetic_data", 400)
        upload("empty file", "synthetic.pdf", b"", "synthetic_data", 400)
        upload("one byte over 5 MB", "synthetic.pdf", b"x" * (five + 1), "synthetic_data", 413)
        # Refused from its announced size, before the content is read: only the headers are sent.
        site = httpx.URL(sys.argv[2])
        connect = http.client.HTTPSConnection if site.scheme == "https" else http.client.HTTPConnection
        connection = connect(site.host, site.port, timeout=30)
        connection.putrequest("POST", f"/api/v1/candidates/{me}/cv")
        connection.putheader("Authorization", client.headers["Authorization"])
        connection.putheader("Content-Type", "multipart/form-data; boundary=x")
        connection.putheader("Content-Length", str(five + 1024 * 1024))
        connection.endheaders()
        status = connection.getresponse().status
        connection.close()
        check("refused: 6 MB, before it is sent", status == 413, status)
        if account.is_demo:
            refused = client.put("/api/v1/me/preferences/notifications", json={}).json().get("code")
            check("demo account is view-only", refused == "demo_view_only", refused)
        after = client.get("/api/v1/candidates/me/cvs").json()
        check(
            "nothing was stored",
            [c["id"] for c in before] == [c["id"] for c in after],
            f"{len(after)} CVs before and after",
        )
        client.post("/api/v1/auth/logout")

print(f"{sys.argv[1]}: all passed" if not failed else f"{failed} CHECK(S) FAILED")
sys.exit(1 if failed else 0)
