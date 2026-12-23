"""Check, from outside, that a visitor cannot choose the address the
rate limits count. Local tests cannot show what a live proxy does with a
forged header; this can.

    python -m scripts.check_visitor_address https://example.com --attempts 25

It asks for a password reset for an address that has no account, so no
email is sent, with a different forged Fly-Client-IP each time. Run it
only against your own deployment, with CLIENT_IP_HEADER set there and
--attempts above EMAIL_REQUEST_MAX_PER_CLIENT (20 by default). It uses
up your own network's hourly allowance for reset emails.

Exit 0: forged addresses gain nothing. Exit 1: they do, or honest
requests are refused: unset CLIENT_IP_HEADER.
"""

import argparse
import sys

import httpx

PATH = "/api/v1/auth/forgot-password"
BODY = {"email": "visitor-address-check@example.com"}


def verdict(honest: int, forged: list[int]) -> tuple[bool, str]:
    if honest == 400:
        return False, "honest requests are refused: the proxy does not send one usable Fly-Client-IP"
    if honest not in (200, 429):
        return False, f"the honest request got {honest}: cannot tell"
    if set(forged) - {200, 400, 429}:
        return False, f"unexpected answers {sorted(set(forged))}: cannot tell"
    if set(forged) == {400}:
        return True, "a forged copy is passed on beside the real one, and the application refuses it"
    if forged[-1] == 429:
        return True, "a forged copy is ignored: the attempts were counted together and stopped"
    return False, "forged addresses were NOT stopped: the limit is off, or a visitor can choose the address"


def main(argv: list[str] | None = None, client: httpx.Client | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base_url")
    parser.add_argument("--attempts", type=int, default=25, choices=range(2, 101), metavar="2-100")
    arguments = parser.parse_args(argv)
    url = arguments.base_url.rstrip("/") + PATH
    with client or httpx.Client(timeout=30) as http:
        honest = http.post(url, json=BODY).status_code
        forged = [
            # 198.51.100.0/24 is reserved for documentation: nobody's address.
            http.post(url, json=BODY, headers={"Fly-Client-IP": f"198.51.100.{n + 1}"}).status_code
            for n in range(arguments.attempts)
        ]
    safe, explanation = verdict(honest, forged)
    counts = ", ".join(f"{code}: {forged.count(code)}" for code in sorted(set(forged)))
    print(f"honest request: {honest}; forged requests by answer: {counts}")
    print(("SAFE: " if safe else "NOT SAFE: ") + explanation)
    if safe:
        print("Now open the site from another network, such as a phone: it must still work.")
    return 0 if safe else 1


if __name__ == "__main__":
    sys.exit(main())
