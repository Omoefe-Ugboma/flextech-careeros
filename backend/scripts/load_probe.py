"""A small concurrent load probe for a NON-production CareerOS stack.

    python -m scripts.load_probe --base-url http://127.0.0.1:8765 \
        --password <synthetic password> --users 20 --seconds 30

Signs in synthetic e2e accounts (backend/scripts/seed_e2e.py), then each
virtual user repeatedly calls read-only endpoints for its role, and the
probe reports p50/p95/p99 latency, throughput and errors per endpoint as
one JSON document. It sends no writes beyond sign-in.

It refuses any base URL that is not localhost/127.0.0.1, so it cannot be
pointed at production by mistake. Results on a developer machine are
indicative only: they say nothing about the production hardware, network
or Neon pooler.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from collections import defaultdict
from urllib.parse import urlparse

import httpx

ACCOUNTS = {
    "candidate": ["casey.candidate@example.com", "dana.candidate@example.com"],
    "company_admin": ["ada.admin@example.com", "bo.admin@example.com"],
    "recruiter": ["rita.recruiter@example.com"],
    "platform_admin": ["paula.platform@example.com"],
}
ENDPOINTS = {
    "candidate": ["/api/v1/auth/me", "/api/v1/me/workspace", "/api/v1/me/dashboard", "/api/v1/jobs"],
    "company_admin": ["/api/v1/auth/me", "/api/v1/me/workspace", "/api/v1/job-descriptions?organization_id={org}"],
    "recruiter": ["/api/v1/auth/me", "/api/v1/me/workspace", "/api/v1/job-descriptions?organization_id={org}"],
    "platform_admin": ["/api/v1/auth/me", "/api/v1/admin/metrics", "/api/v1/admin/organizations"],
}
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))] * 1000, 1)


def sign_in(client: httpx.Client, email: str, password: str) -> tuple[dict, int | None]:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    response.raise_for_status()
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    workspace = client.get("/api/v1/me/workspace", headers=headers).json()
    organizations = workspace.get("organizations") or []
    return headers, (organizations[0]["id"] if organizations else None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--users", type=int, default=20)
    parser.add_argument("--seconds", type=float, default=30)
    args = parser.parse_args(argv)

    if urlparse(args.base_url).hostname not in LOCAL_HOSTS:
        print("Refused: the load probe only runs against a local stack.", file=sys.stderr)
        return 2

    roles = [role for role in ACCOUNTS for _ in ACCOUNTS[role]]
    sessions = []
    with httpx.Client(base_url=args.base_url, timeout=30) as client:
        for role in ACCOUNTS:
            for email in ACCOUNTS[role]:
                headers, org = sign_in(client, email, args.password)
                sessions.append((role, headers, org))

    latencies: dict[str, list[float]] = defaultdict(list)
    errors: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    lock = threading.Lock()
    stop_at = time.perf_counter() + args.seconds

    def user(index: int) -> None:
        role, headers, org = sessions[index % len(sessions)]
        paths = [p.format(org=org) for p in ENDPOINTS[role]]
        with httpx.Client(base_url=args.base_url, timeout=30, headers=headers) as client:
            i = 0
            while time.perf_counter() < stop_at:
                path = paths[i % len(paths)]
                key = path.split("?")[0]
                started = time.perf_counter()
                try:
                    status = client.get(path).status_code
                except httpx.HTTPError as exc:
                    status = type(exc).__name__
                elapsed = time.perf_counter() - started
                with lock:
                    latencies[key].append(elapsed)
                    if status != 200:
                        errors[key][str(status)] += 1
                i += 1

    threads = [threading.Thread(target=user, args=(n,)) for n in range(args.users)]
    started = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    duration = time.perf_counter() - started

    every = [v for values in latencies.values() for v in values]
    report = {
        "users": args.users,
        "seconds": round(duration, 1),
        "requests": len(every),
        "throughput_rps": round(len(every) / duration, 1),
        "error_count": sum(sum(e.values()) for e in errors.values()),
        "p50_ms": percentile(every, 0.50),
        "p95_ms": percentile(every, 0.95),
        "p99_ms": percentile(every, 0.99),
        "endpoints": {
            key: {
                "requests": len(values),
                "p50_ms": percentile(values, 0.50),
                "p95_ms": percentile(values, 0.95),
                "errors": dict(errors.get(key, {})),
            }
            for key, values in sorted(latencies.items())
        },
        "roles_signed_in": sorted(set(roles)),
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
