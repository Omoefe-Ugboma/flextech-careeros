"""Load test: a real image, in containers with production's limits.

    python -m scripts.load_test --image careeros:local --scenario mixed

It starts its own PostgreSQL and application containers (names beginning
careeros-load), seeds synthetic accounts, applies the load, prints one
JSON report and removes only what it started. The application gets the
settings in fly.toml, 472 MB, no swap and one CPU. AI is a stand-in that
takes 3 seconds; no provider is contacted and nothing is billed.

Scenarios (docs/V1_COMPLETION_MILESTONE.md):

    signins   --users people sign in at the same moment, again and again
    peak      two large CVs being read, 10 sign-ins at once and AI requests
    mixed     --users people for --seconds: sign-in, registration, CV
              uploads, AI requests and ordinary pages

Exit code 1 when the application was killed or restarted, answered with
an unexpected server error, or left less memory than --min-free-mb.

Memory is what the container cannot give back: everything except file
cache, read from the kernel about 50 times a second. The live machine also
holds an operating system, --os-mb, which is subtracted from what is free.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import secrets
import subprocess
import sys
import threading
import time
import tomllib
from collections import Counter, defaultdict
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "careeros-load"
NETWORK, DATABASE, APP, SAMPLER = PREFIX, f"{PREFIX}-db", f"{PREFIX}-app", f"{PREFIX}-sampler"
APP_PORT, DB_PORT = 8766, 5439
# Refusals the application is designed to give when it is busy.
DESIGNED = {"ai_busy", "server_busy"}
PAGES = ["/api/v1/auth/me", "/api/v1/me/workspace", "/api/v1/me/dashboard", "/api/v1/jobs", "/api/v1/me/notifications"]

SAMPLE = r"""
import json, os, sys, time
cid = sys.argv[1]
v2 = [p for p in (f"/cg/docker/{cid}", f"/cg/system.slice/docker-{cid}.scope") if os.path.exists(p + "/memory.current")]
base = v2[0] if v2 else f"/cg/memory/docker/{cid}"
usage, cache, shmem = ("memory.current", "file", "shmem") if v2 else ("memory.usage_in_bytes", "total_cache", "total_shmem")
def used():
    stat = dict(line.split()[:2] for line in open(f"{base}/memory.stat"))
    return int(open(f"{base}/{usage}").read()) - int(stat[cache]) + int(stat[shmem])
def kills():
    lines = open(f"{base}/" + ("memory.events" if v2 else "memory.oom_control"))
    return next((int(line.split()[1]) for line in lines if line.startswith("oom_kill ")), 0)
peak = 0; last = time.time()
while True:
    try:
        now = used(); peak = max(peak, now)
        if time.time() - last > 0.5:
            print(json.dumps({"now": now, "peak": peak, "kills": kills()}), flush=True); last = time.time()
    except (OSError, ValueError): pass
    time.sleep(0.02)
"""


def docker(*args: str, check: bool = True, **kwargs) -> str:
    done = subprocess.run(
        ["docker", *args], capture_output=True, text=True, env={**os.environ, "MSYS_NO_PATHCONV": "1"}, **kwargs
    )
    if check and done.returncode:
        raise RuntimeError(f"docker {args[0]} failed: {done.stderr[-600:]}{done.stdout[-300:]}")
    return done.stdout.strip()


def remove() -> None:
    docker("rm", "-f", APP, DATABASE, SAMPLER, check=False)
    docker("network", "rm", NETWORK, check=False)


def percentile(values: list[float], q: float) -> float | None:
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))] * 1000) if ordered else None


class Stack:
    def __init__(self, args) -> None:
        self.args, self.password = args, "Aa1!" + secrets.token_hex(10)
        self.samples: list[dict] = []
        self.connections: list[tuple[int, int]] = []
        self.held = (0.0, "")
        self.stop = threading.Event()

    def start(self) -> None:
        a = self.args
        db_password = secrets.token_hex(16)
        docker("network", "create", NETWORK)
        docker(
            "run", "-d", "--name", DATABASE, "--network", NETWORK, "--tmpfs", "/var/lib/postgresql",
            "-p", f"127.0.0.1:{DB_PORT}:5432", "-e", "POSTGRES_USER=load", "-e", f"POSTGRES_PASSWORD={db_password}",
            "-e", "POSTGRES_DB=careeros_load_e2e", "pgvector/pgvector:pg18",
            "-c", "shared_preload_libraries=pg_stat_statements",
        )  # fmt: skip
        for _ in range(60):
            ready = ["exec", DATABASE, "psql", "-h", "127.0.0.1", "-U", "load", "-d", "careeros_load_e2e", "-c"]
            sql = "CREATE SCHEMA IF NOT EXISTS extensions; CREATE EXTENSION IF NOT EXISTS pg_stat_statements"
            if "CREATE" in docker(*ready, sql, check=False):
                break
            time.sleep(1)
        self.dsn = f"postgresql://load:{db_password}@127.0.0.1:{DB_PORT}/careeros_load_e2e"
        url = f"postgresql+psycopg://load:{db_password}@{DATABASE}:5432/careeros_load_e2e"
        env = {k: str(v) for k, v in tomllib.loads((ROOT / "fly.toml").read_text(encoding="utf-8"))["env"].items()}
        env |= {
            "APP_ENV": "test", "AI_PROVIDER": "fake", "OPENAI_API_KEY": "fake-ai-test-mode", "DEMO_SEED": "false",
            "RESEND_API_KEY": "", "EMAIL_SINK_DIR": "/tmp/emails", "JWT_SECRET_KEY": secrets.token_hex(32),
            "E2E_PASSWORD": self.password, "DATABASE_URL": url, "CLIENT_IP_HEADER": "Fly-Client-IP",
            "LOAD_AI_SECONDS": str(a.ai_seconds), "PYTHONPATH": "/app/backend:/load", "COOKIE_SECURE": "false",
            # Counted limits are raised: this measures capacity, not limits.
            "REGISTRATION_MAX_GLOBAL": "100000", "VERIFICATION_EMAILS_PER_DAY": "1000000",
            "AI_DAILY_BUDGET_USD": "1000", "AI_MONTHLY_BUDGET_USD": "10000",
            "AI_DAILY_LIMIT_CV_EXTRACTION": "1000", "AI_DAILY_LIMIT_DOCUMENT_QUESTION": "1000",
            "AI_DAILY_LIMIT_APPLICATION_GENERATION": "1000",
        } | dict(pair.split("=", 1) for pair in a.env)  # fmt: skip
        options = ["--network", NETWORK, "-v", f"{ROOT / 'backend' / 'scripts' / 'load_app.py'}:/load/load_app.py:ro"]
        for key, value in env.items():
            options += ["-e", f"{key}={value}"]
        docker(
            "run", "-d", "--name", APP, *options, "-p", f"127.0.0.1:{APP_PORT}:8080", "--cpus", str(a.cpus),
            "--memory", f"{a.memory_mb}m", "--memory-swap", f"{a.memory_mb}m", "--entrypoint", "sh", a.image, "-c",
            "python -m alembic upgrade head && python /load/load_app.py seed 60 && chown -R careeros storage && "
            "exec entrypoint.sh uvicorn load_app:app --host 0.0.0.0 --port 8080 --proxy-headers --no-access-log",
        )  # fmt: skip
        self.base = f"http://127.0.0.1:{APP_PORT}"
        for _ in range(120):
            try:
                if httpx.get(f"{self.base}/health/ready", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError("the application did not start: " + docker("logs", "--tail", "15", APP, check=False))
        container = docker("inspect", "-f", "{{.Id}}", APP)
        # Reads the kernel's counters from outside, so measuring adds nothing.
        docker(
            "run", "-d", "--name", SAMPLER, "-v", "/sys/fs/cgroup:/cg:ro", "--entrypoint", "python", a.image,
            "-u", "-c", SAMPLE, container,
        )  # fmt: skip
        threading.Thread(target=self._watch_connections, daemon=True).start()
        time.sleep(3)
        self.idle = self.memory()["now"]

    def memory(self) -> dict:
        lines = docker("logs", "--tail", "1", SAMPLER, check=False).splitlines()
        return json.loads(lines[-1]) if lines else {"now": 0, "peak": 0, "kills": 0}

    def floor_over_time(self, parts: int = 6) -> list[int]:
        """The least memory used in each part of the run, in MB. A leak
        keeps raising it; ordinary growth levels off."""
        used = [json.loads(line)["now"] for line in docker("logs", SAMPLER, check=False).splitlines()]
        size = max(1, len(used) // parts)
        return [
            round(min(used[i : i + size]) / 1024 / 1024) for i in range(0, size * parts, size) if used[i : i + size]
        ]

    def _watch_connections(self) -> None:
        import psycopg

        sql = (
            "SELECT count(*), count(*) FILTER (WHERE state LIKE 'idle in transaction%') FROM pg_stat_activity "
            "WHERE datname = current_database() AND pid <> pg_backend_pid() AND backend_type = 'client backend'"
        )
        # A request that waits for something else while it holds a
        # transaction shows here as a long time since its last statement.
        held = (
            "SELECT extract(epoch FROM clock_timestamp() - state_change), left(query, 140) FROM pg_stat_activity "
            "WHERE datname = current_database() AND state LIKE 'idle in transaction%' ORDER BY 1 DESC LIMIT 1"
        )
        with psycopg.connect(self.dsn, autocommit=True) as db:
            while not self.stop.wait(0.25):
                self.connections.append(db.execute(sql).fetchone())
                longest = db.execute(held).fetchone()
                if longest and longest[0] > self.held[0]:
                    self.held = (float(longest[0]), " ".join(longest[1].split()))


class Load:
    """Counts every answer. ``bad`` holds only what should never happen."""

    def __init__(self, stack: Stack) -> None:
        self.stack, self.lock = stack, threading.Lock()
        self.times: dict[str, list[float]] = defaultdict(list)
        self.answers: dict[str, Counter] = defaultdict(Counter)
        self.bad: Counter = Counter()

    def client(self, number: int) -> httpx.Client:
        address = f"203.0.113.{number % 250 + 1}"
        # Shorter than the server's 5 seconds, so no request is sent on a
        # connection the server is closing at that moment.
        kept = httpx.Limits(keepalive_expiry=2)
        return httpx.Client(base_url=self.stack.base, timeout=90, limits=kept, headers={"Fly-Client-IP": address})

    def call(self, client: httpx.Client, name: str, method: str, url: str, **kwargs) -> httpx.Response | None:
        started = time.perf_counter()
        try:
            response = client.request(method, url, **kwargs)
            answer = str(response.status_code)
            if response.status_code >= 400:
                answer += f" {response.json().get('code', '')}"
        except (httpx.HTTPError, ValueError) as exc:
            response, answer = None, type(exc).__name__
        with self.lock:
            self.times[name].append(time.perf_counter() - started)
            self.answers[name][answer] += 1
            if response is None or (response.status_code >= 500 and answer.partition(" ")[2] not in DESIGNED):
                self.bad[f"{name}: {answer}"] += 1
        return response

    def sign_in(self, client: httpx.Client, number: int) -> bool:
        body = {"email": f"load{number:03d}@example.com", "password": self.stack.password}
        response = self.call(client, "sign_in", "POST", "/api/v1/auth/login", json=body)
        if response is None or response.status_code != 200:
            return False
        client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
        return True

    def upload(self, client: httpx.Client, content: bytes, extension: str) -> None:
        me = self.call(client, "page", "GET", "/api/v1/candidates/me")
        if me is None or me.status_code != 200:
            return
        response = self.call(
            client, "cv_upload", "POST", f"/api/v1/candidates/{me.json()['id']}/cv",
            data={"data_acknowledgement": "synthetic_data"}, files={"file": (f"cv.{extension}", content)},
        )  # fmt: skip
        if response is not None and response.status_code == 201:
            body = response.json()
            with self.lock:
                self.answers["cv_result"][body.get("processing_failure_reason") or body["processing_status"]] += 1

    def ask(self, client: httpx.Client) -> None:
        body = {"question": "What experience do I have with Python?"}
        self.call(client, "ai_question", "POST", "/api/v1/assistant/ask", json=body)

    def draft(self, client: httpx.Client, job: int) -> None:
        made = self.call(client, "application", "POST", "/api/v1/job-applications", json={"job_description_id": job})
        mine = self.call(client, "page", "GET", "/api/v1/job-applications") if made is not None else None
        if mine is not None and mine.status_code == 200 and mine.json():
            url = f"/api/v1/job-applications/{random.choice(mine.json())['id']}"
            item = self.call(client, "page", "GET", url)
            if item is not None and item.status_code == 200:
                body = {"content_version": item.json()["content_version"]}
                self.call(client, "ai_draft", "POST", f"{url}/generate", json=body)

    def register(self, client: httpx.Client) -> None:
        body = {
            "full_name": "Load Tester",
            "email": f"new-{secrets.token_hex(6)}@example.com",
            "password": self.stack.password,
        }
        self.call(client, "registration", "POST", "/api/v1/auth/register", json=body)

    def health(self, stop: threading.Event) -> None:
        with self.client(249) as client:
            while not stop.wait(1):
                self.call(client, "health", "GET", "/health")


def documents(hostile: bool = False) -> list[tuple[bytes, str]]:
    """Large but ordinary CVs: 20 dense pages, and photo CVs near 5 MB.
    Or crafted ones, each made to use all the memory a parser may have."""
    sys.path.insert(0, str(ROOT / "backend" / "tests"))
    import hostile_documents as make

    if hostile:
        pdfs = [make.HOSTILE_PDFS[name][1]() for name in ("open_brackets", "to_unicode_streams", "type1_fonts")]
        return [*((content, "pdf") for content in pdfs), (make.hostile_docx(), "docx")]
    return [
        (make.realistic_pdf(20), "pdf"),
        (make.realistic_pdf(2, (1100, 1100)), "pdf"),
        (make.realistic_docx(600), "docx"),
        (make.realistic_docx(60, (1100, 1100)), "docx"),
    ]


def finished_cvs(dsn: str, limit: float = 300) -> tuple[dict, int]:
    """What became of every upload, once none is waiting (or after
    ``limit`` seconds), and how long that took."""
    import psycopg

    started = time.time()
    with psycopg.connect(dsn, autocommit=True) as db:
        while True:
            counts = dict(
                db.execute(
                    "SELECT coalesce(processing_failure_reason, processing_status), count(*) FROM cv_documents "
                    "WHERE stored_filename NOT LIKE 'load-%' GROUP BY 1"
                ).fetchall()
            )
            if not {"uploaded", "text_extracted"} & set(counts) or time.time() - started > limit:
                return counts, round(time.time() - started)
            time.sleep(1)


def repeat(target, count: int, first: int, stop: threading.Event) -> list[threading.Thread]:
    def run(number: int) -> None:
        while not stop.is_set():
            target(number)

    threads = [threading.Thread(target=run, args=(first + i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    return threads


def signins(load: Load, users: int, stop: threading.Event) -> list[threading.Thread]:
    together = threading.Barrier(users)

    def run(number: int) -> None:
        with load.client(number) as client:
            while not stop.is_set():
                try:
                    together.wait(60)
                except threading.BrokenBarrierError:
                    return
                load.sign_in(client, number)
        together.abort()

    threads = [threading.Thread(target=run, args=(i,)) for i in range(users)]
    for thread in threads:
        thread.start()
    return threads


def peak(load: Load, users: int, stop: threading.Event, hostile: bool = False) -> list[threading.Thread]:
    files = documents(hostile)

    def upload(number: int) -> None:
        with load.client(number) as client:
            if load.sign_in(client, number):
                for content, extension in files:
                    if not stop.is_set():
                        load.upload(client, content, extension)

    def question(number: int) -> None:
        with load.client(number) as client:
            if load.sign_in(client, number):
                for _ in range(5):
                    if not stop.is_set():
                        load.ask(client)

    return signins(load, users, stop) + repeat(upload, 3, 40, stop) + repeat(question, 2, 50, stop)


def mixed(load: Load, users: int, stop: threading.Event) -> list[threading.Thread]:
    files = documents()
    actions = ["page"] * 68 + ["sign_in"] * 8 + ["register"] * 5 + ["upload"] * 7 + ["ask"] * 8 + ["draft"] * 4

    def person(number: int) -> None:
        pick = random.Random(number * 7919 + int(time.time()))
        with load.client(number) as client:
            if not load.sign_in(client, number):
                stop.wait(2)
                return
            for _ in range(40):
                if stop.wait(pick.uniform(0.5, 5)):
                    return
                action = pick.choice(actions)
                if action == "page":
                    load.call(client, "page", "GET", pick.choice(PAGES))
                elif action == "sign_in":
                    load.sign_in(client, number)
                elif action == "register":
                    load.register(client)
                elif action == "upload":
                    load.upload(client, *pick.choice(files))
                elif action == "ask":
                    load.ask(client)
                else:
                    load.draft(client, pick.randint(1, 3))

    return repeat(person, users, 0, stop)


def hostile(load: Load, users: int, stop: threading.Event) -> list[threading.Thread]:
    """The peak, with every uploaded CV an attack."""
    return peak(load, users, stop, hostile=True)


SCENARIOS = {"signins": signins, "peak": peak, "hostile": hostile, "mixed": mixed}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", required=True)
    parser.add_argument("--scenario", choices=SCENARIOS, required=True)
    parser.add_argument("--users", type=int, help="default: 10, or 30 for mixed")
    parser.add_argument("--seconds", type=float, help="default: 30, or 300 for mixed")
    parser.add_argument("--memory-mb", type=int, default=472)
    parser.add_argument("--cpus", type=float, default=1)
    parser.add_argument("--os-mb", type=int, default=59)
    parser.add_argument("--min-free-mb", type=int, default=64)
    parser.add_argument("--ai-seconds", type=float, default=3)
    parser.add_argument("--env", action="append", default=[], metavar="NAME=VALUE")
    parser.add_argument("--statements", action="store_true", help="add the slowest SQL statements to the report")
    args = parser.parse_args(argv)
    users = args.users or (30 if args.scenario == "mixed" else 10)
    seconds = args.seconds or (300 if args.scenario == "mixed" else 30)

    remove()
    crashed: list[str] = []
    # A simulated person that crashed would make the load look lighter.
    threading.excepthook = lambda info: crashed.append(f"{info.exc_type.__name__}: {info.exc_value}")
    stack = Stack(args)
    try:
        stack.start()
        load, stop = Load(stack), threading.Event()
        checks = threading.Thread(target=load.health, args=(stop,))
        checks.start()
        started = time.time()
        threads = SCENARIOS[args.scenario](load, users, stop)
        while time.time() - started < seconds:
            time.sleep(0.5)
        stop.set()
        for thread in [*threads, checks]:
            thread.join(120)
        duration = time.time() - started
        time.sleep(4)
        final, waited = finished_cvs(stack.dsn)
        memory = stack.memory()
        stack.stop.set()
        state = json.loads(docker("inspect", "-f", "{{json .State}}", APP))
        logs = docker("logs", APP, check=False)
        mb = lambda value: round(value / 1024 / 1024)  # noqa: E731
        free = args.memory_mb - args.os_mb - mb(memory["peak"])
        settled = stack.connections[-8:] or [(0, 0)]
        report = {
            "image": args.image,
            "scenario": args.scenario,
            "users": users,
            "seconds": round(duration),
            "memory_mb": {
                "limit": args.memory_mb,
                "idle_before": mb(stack.idle),
                "peak": mb(memory["peak"]),
                "after": mb(memory["now"]),
                "least_used_over_time": stack.floor_over_time(),
                "free_at_peak_on_live_machine": free,
            },
            "killed": bool(memory["kills"] or state["OOMKilled"] or not state["Running"]),
            "unexpected": dict(load.bad),
            "load_test_faults": crashed,
            "tracebacks": logs.count("Traceback (most recent call last)"),
            "database_connections": {
                "most": max((c[0] for c in stack.connections), default=0),
                "most_idle_in_transaction": max((c[1] for c in stack.connections), default=0),
                "idle_in_transaction_after": min(c[1] for c in settled),
                "longest_idle_in_transaction_ms": round(stack.held[0] * 1000),
                "its_last_statement": stack.held[1],
            },
            "requests": {
                name: {
                    "count": len(values),
                    "p50_ms": percentile(values, 0.5),
                    "p95_ms": percentile(values, 0.95),
                    "max_ms": percentile(values, 1),
                    "answers": dict(load.answers[name]),
                }
                for name, values in sorted(load.times.items())
            },
            "cv_results": dict(load.answers["cv_result"]),
            # With CV_QUEUE_ENABLED the answer above comes before the CV is read.
            "cv_finally": final,
            "cv_finished_after_load_seconds": waited,
        }
        if args.statements:
            import psycopg

            with psycopg.connect(stack.dsn) as db:
                rows = db.execute(
                    "SELECT calls, round(mean_exec_time::numeric, 2), round(max_exec_time::numeric, 1), left(query, 160) "
                    "FROM pg_stat_statements WHERE dbid = (SELECT oid FROM pg_database WHERE datname = "
                    "current_database()) AND calls > 3 ORDER BY total_exec_time DESC LIMIT 15"
                ).fetchall()
            report["statements"] = [
                {"calls": c, "mean_ms": float(m), "max_ms": float(x), "sql": " ".join(q.split())} for c, m, x, q in rows
            ]
        left_open = report["database_connections"]["idle_in_transaction_after"]
        report["passed"] = (
            not (report["killed"] or load.bad or crashed or report["tracebacks"] or left_open)
            and free >= args.min_free_mb
        )
        print(json.dumps(report, indent=2))
        return 0 if report["passed"] else 1
    finally:
        stack.stop.set()
        remove()


if __name__ == "__main__":
    sys.exit(main())
