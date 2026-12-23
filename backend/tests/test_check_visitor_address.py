"""The live check tells a safe proxy from an unsafe one. The real
application answers; a stand-in plays each way a proxy could treat a
forged Fly-Client-IP."""

import httpx
import pytest

from app.core.config import settings
from scripts import check_visitor_address

REAL = "203.0.113.5"


def run(client, treat):
    def handle(request):
        forged = request.headers.get("fly-client-ip")
        answer = client.post(request.url.path, json={"email": "nobody@example.com"}, headers=treat(forged))
        return httpx.Response(answer.status_code)

    http = httpx.Client(transport=httpx.MockTransport(handle))
    return check_visitor_address.main(["https://synthetic.example", "--attempts", "8"], http)


@pytest.fixture(autouse=True)
def small_limit(monkeypatch):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "Fly-Client-IP")
    monkeypatch.setattr(settings, "EMAIL_REQUEST_MAX_PER_CLIENT", 4)


@pytest.mark.parametrize(
    "treat, code, says",
    [
        (lambda forged: {"Fly-Client-IP": REAL}, 0, "is ignored"),
        (lambda forged: [("Fly-Client-IP", v) for v in (forged, REAL) if v], 0, "the application refuses it"),
        (lambda forged: {"Fly-Client-IP": forged or REAL}, 1, "NOT stopped"),
        (lambda forged: {}, 1, "honest requests are refused"),
    ],
    ids=["replaced", "added beside", "believed", "never sent"],
)
def test_each_way_a_proxy_could_treat_a_forged_header(client, capsys, treat, code, says):
    assert run(client, treat) == code
    assert says in capsys.readouterr().out


def test_it_reports_that_the_limit_is_off(client, capsys, monkeypatch):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", None)
    assert run(client, lambda forged: {"Fly-Client-IP": REAL}) == 1
    assert "the limit is off" in capsys.readouterr().out
