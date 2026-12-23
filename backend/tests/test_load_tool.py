"""The load test tool (scripts/load_test.py) touches only what it made,
and its judgement of a run cannot be fooled by the easy mistakes."""

import ast
import subprocess
import sys

import pytest

from scripts import load_test

LOAD_APP = load_test.ROOT / "backend" / "scripts" / "load_app.py"


def test_it_removes_only_its_own_containers(monkeypatch):
    calls = []
    monkeypatch.setattr(load_test, "docker", lambda *args, **kwargs: calls.append(args) or "")
    load_test.remove()
    named = [word for call in calls for word in call if not word.startswith("-") and word not in {"rm", "network"}]
    assert named and all(name.startswith("careeros-load") for name in named)


def test_its_ports_are_only_on_this_computer():
    source = open(load_test.__file__, encoding="utf-8").read()
    published = [part for part in source.split('"-p", ')[1:]]
    assert len(published) == 2 and all(part.startswith('f"127.0.0.1:') for part in published)


def test_the_tools_name_no_outside_service():
    for path in (load_test.__file__, LOAD_APP):
        texts = [
            node.value
            for node in ast.walk(ast.parse(open(path, encoding="utf-8").read()))
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        ]
        assert not [t for t in texts for host in ("neon.tech", "fly.dev", "fextech", "openai.com") if host in t]


def test_only_deliberate_refusals_are_accepted():
    assert load_test.DESIGNED == {"ai_busy", "server_busy"}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"APP_ENV": "production"}, "APP_ENV must be 'test'"),
        ({"AI_PROVIDER": "openai"}, "AI_PROVIDER 'fake'"),
        ({}, "must end in '_e2e'"),
    ],
)
def test_the_seed_refuses_anything_but_a_test_database(change, message):
    env = {
        "APP_ENV": "test",
        "AI_PROVIDER": "fake",
        "DATABASE_URL": "postgresql+psycopg://u:p@localhost/careeros_rebuild_dev",
        "E2E_PASSWORD": "x" * 16,
        "JWT_SECRET_KEY": "k" * 40,
        "OPENAI_API_KEY": "fake-ai-test-mode",
        "CAREEROS_IGNORE_ENV_FILE": "1",
        "PYTHONPATH": str(load_test.ROOT / "backend"),
        "SYSTEMROOT": "C:\\Windows",
    } | change
    done = subprocess.run(
        [sys.executable, str(LOAD_APP), "seed", "1"],
        cwd=load_test.ROOT / "backend", env=env, capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    assert done.returncode != 0
    assert message in done.stdout + done.stderr
