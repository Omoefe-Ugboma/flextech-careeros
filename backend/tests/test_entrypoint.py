"""deploy/entrypoint.sh gives the web application no database owner connection."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ENTRYPOINT = Path(__file__).resolve().parents[2] / "deploy" / "entrypoint.sh"


@pytest.mark.skipif(sys.platform == "win32", reason="runs a POSIX shell script")
@pytest.mark.parametrize(("program", "kept"), [("uvicorn", False), ("python", True)])
def test_only_the_web_application_loses_the_owner_connection(tmp_path, program, kept):
    fake = tmp_path / program
    fake.write_text("#!/bin/sh\nenv\n", encoding="utf-8")
    fake.chmod(0o755)
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "ALEMBIC_DATABASE_URL": "owner-connection",
        "DATABASE_URL": "app-connection",
    }
    # As root the script also changes user and file ownership: not for a test.
    if os.getuid() == 0:
        pytest.skip("needs an ordinary user")
    result = subprocess.run(["sh", str(ENTRYPOINT), program], env=env, capture_output=True, text=True, check=True)
    assert "DATABASE_URL=app-connection" in result.stdout.splitlines()
    assert ("ALEMBIC_DATABASE_URL=owner-connection" in result.stdout.splitlines()) is kept
