"""The recovery rehearsal (scripts/recovery_rehearsal.py) touches only what
it made, and the runbook gives the commands that were rehearsed."""

import ast
import subprocess
import sys

import pytest

from scripts import recovery_rehearsal as rehearsal

GUIDE = rehearsal.ROOT / "docs" / "operations" / "backup-and-disaster-recovery.md"
INSIDE = rehearsal.ROOT / "backend" / "scripts" / "recovery_app.py"


def test_it_removes_only_its_own_things(monkeypatch):
    calls = []
    monkeypatch.setattr(rehearsal, "docker", lambda *args, **kwargs: calls.append(args))
    rehearsal.remove()
    words = {"rm", "network", "volume", "-f"}
    named = [word for call in calls for word in call if word not in words]
    assert len(named) == 7 and all(name.startswith("careeros-recovery") for name in named)


def test_it_refuses_to_start_over_something_that_exists(monkeypatch, capsys):
    monkeypatch.setattr(rehearsal, "in_use", lambda: ["careeros-recovery-cvs-new"])
    monkeypatch.setattr(rehearsal, "remove", lambda: pytest.fail("removed something it did not make"))
    assert rehearsal.main(["--image", "x"]) == 2
    assert "careeros-recovery-cvs-new" in capsys.readouterr().err


def test_a_run_that_breaks_is_not_a_pass(monkeypatch, capsys):
    monkeypatch.setattr(rehearsal, "in_use", lambda: [])
    monkeypatch.setattr(rehearsal, "remove", lambda: None)
    report = {"failed": ["one CV file is missing"]}
    monkeypatch.setattr(rehearsal, "Rehearsal", lambda args, folder: type("R", (), {"go": lambda self: report})())
    assert rehearsal.main(["--image", "x"]) == 1
    assert "REHEARSAL FAILED" in capsys.readouterr().out


def test_the_tools_name_no_outside_service_and_no_real_backup():
    for path in (rehearsal.__file__, INSIDE):
        texts = [
            node.value
            for node in ast.walk(ast.parse(open(path, encoding="utf-8").read()))
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        ]
        outside = ("neon.tech", "fly.dev", "fextech", "openai.com", "careeros-backups", "fly ssh")
        assert not [t for t in texts for host in outside if host in t]


@pytest.mark.parametrize("change", [{"APP_ENV": "production"}, {"AI_PROVIDER": "openai"}])
def test_the_inside_part_runs_only_in_a_test_environment(change):
    env = {"APP_ENV": "test", "AI_PROVIDER": "fake", "SYSTEMROOT": "C:\\Windows"} | change
    done = subprocess.run([sys.executable, str(INSIDE), "check"], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode != 0 and "must be 'test'" in done.stderr


def test_the_runbook_gives_the_rehearsed_commands():
    text = " ".join(GUIDE.read_text(encoding="utf-8").split())
    assert rehearsal.SIGN_OUT_EVERYONE in text
    for part in ("--no-owner --no-comments --exit-on-error --single-transaction", "--storage storage/cvs"):
        assert part in text
