"""Rehearse a complete recovery: database and CV files, in isolation.

    python -m scripts.recovery_rehearsal --image careeros:local

Everything happens in containers, volumes and a temporary folder that it
creates itself (names beginning careeros-recovery) and removes at the end.
It refuses to start if one of those names is already in use. It never
contacts production, never reads an existing backup and uses synthetic
data only. Needs Docker, Bash and gpg (on Windows: Git Bash).

1. A source system: synthetic accounts, each with its own CV file, used
   through the real application.
2. A backup, with deploy/backup-production.sh (encrypted) for the database
   and an archive for the CV volume. One more CV is uploaded afterwards.
3. The disaster: the source is switched off. Recovery into a NEW database,
   by a role that is not a superuser, and a NEW volume; the check; the
   restricted role; the application. Each step is timed.
4. The application, checked as its users use it.
5. Damaged, incomplete and missing backups: every one must be refused.

Exit code 1 if anything did not go exactly as it should.

--tools-image: where the recovery tools come from, when --image is an
older version of the application that does not have them (v21).
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "careeros-recovery"
NETWORK, SOURCE_DB, NEW_DB, APP = PREFIX, f"{PREFIX}-source", f"{PREFIX}-new", f"{PREFIX}-app"
SOURCE_FILES, NEW_FILES, SPOILT_FILES = f"{PREFIX}-cvs-source", f"{PREFIX}-cvs-new", f"{PREFIX}-cvs-spoilt"
VOLUMES = (SOURCE_FILES, NEW_FILES, SPOILT_FILES)
# Inside the container too, so one address works there and on this computer.
SOURCE_PORT = 5440
DATABASE = "careeros_recovery_e2e"
OWNER = "recovery_owner"
POSTGRES = "pgvector/pgvector:pg18"
STORAGE = "/app/backend/storage"

# The runbook's command, tried here. A new signing key does NOT do this.
SIGN_OUT_EVERYONE = (
    "UPDATE refresh_token_families SET revoked_at = now(), revoked_reason = 'user_revoked' WHERE revoked_at IS NULL"
)

# SQL that spoils a restored copy, and what the check must say.
SPOILT_DATABASE = {
    "one table is empty": ("DELETE FROM user_roles", "row count differs: user_roles"),
    "one value was changed": ("UPDATE cv_documents SET original_filename = 'x' WHERE id = 5", "contents differ: cv_"),
    "an index is missing": ("DROP INDEX ix_cv_documents_candidate_id", "index missing"),
    "numbering starts again": ("ALTER SEQUENCE cv_documents_id_seq RESTART", "sequence behind: cv_documents_id_seq"),
    "the audit guard is off": ("ALTER TABLE audit_events DISABLE TRIGGER ALL", "trigger missing or disabled"),
    "a relationship is not enforced": (
        "ALTER TABLE cv_documents DROP CONSTRAINT cv_documents_candidate_id_fkey",
        "constraint missing",
    ),
    "a CV row is missing": ("DELETE FROM cv_documents WHERE id = 5", "CV 5: row missing"),
}
# Shell commands run in a copy of the restored files; $F is one CV.
SPOILT_FILES_BY = {
    "all CV files are missing": ("rm -f *.docx", "file missing"),
    "one CV file is missing": ('rm "$F"', "file missing"),
    "one CV file is cut short": ('truncate -s 1000 "$F"', "file has 1000 bytes"),
    "one CV file is damaged, same size": (
        'printf X | dd of="$F" bs=1 seek=900 conv=notrunc 2>/dev/null',
        "file contents differ",
    ),
    "two CV files were swapped": (
        'G=$(ls *.docx | tail -1); mv "$F" t; mv "$G" "$F"; mv t "$G"',
        "bytes, the row says",
    ),
}


def run(*command: str, check: bool = True, input: str = "", env: dict | None = None) -> subprocess.CompletedProcess:
    # Bytes, not text: on Windows, text input would end its lines with \r\n,
    # and a passphrase would silently gain a character.
    done = subprocess.run(
        command, capture_output=True, input=input.encode(), env={**os.environ, "MSYS_NO_PATHCONV": "1", **(env or {})}
    )  # fmt: skip
    done.stdout, done.stderr = (part.decode(errors="replace") for part in (done.stdout, done.stderr))
    if check and done.returncode:
        raise RuntimeError(f"{' '.join(command[:4])} failed: {done.stdout[-500:]}{done.stderr[-800:]}")
    return done


def docker(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return run("docker", *args, check=check)


def bash() -> str:
    """On Windows, "bash" alone can be the one that belongs to WSL."""
    git = Path(os.environ.get("ProgramFiles", "")) / "Git" / "bin" / "bash.exe"
    return str(git) if sys.platform == "win32" and git.exists() else "bash"


def in_use() -> list[str]:
    names = docker("ps", "-a", "--format", "{{.Names}}").stdout.split()
    names += (
        docker("volume", "ls", "-q").stdout.split() + docker("network", "ls", "--format", "{{.Name}}").stdout.split()
    )
    return sorted(name for name in names if name.startswith(PREFIX))


def remove() -> None:
    docker("rm", "-f", APP, SOURCE_DB, NEW_DB, check=False)
    docker("volume", "rm", *VOLUMES, check=False)
    docker("network", "rm", NETWORK, check=False)


class Rehearsal:
    def __init__(self, args, folder: Path) -> None:
        self.args, self.folder = args, folder
        self.tools = args.tools_image or args.image
        self.set = folder / "set"
        self.set.mkdir()
        self.set.chmod(0o777)  # the containers' user is not this one
        self.passphrase, self.owner_password = secrets.token_hex(16), secrets.token_hex(16)
        self.times: dict[str, float] = {}
        self.results: dict[str, bool] = {}
        fly = tomllib.loads((ROOT / "fly.toml").read_text(encoding="utf-8"))["env"]
        self.env = {key: str(value) for key, value in fly.items()} | {
            "APP_ENV": "test", "AI_PROVIDER": "fake", "OPENAI_API_KEY": "fake-ai-test-mode", "RESEND_API_KEY": "",
            "DEMO_SEED": "false", "EMAIL_SINK_DIR": "/tmp/emails", "COOKIE_SECURE": "false",
            "JWT_SECRET_KEY": secrets.token_hex(32), "E2E_PASSWORD": "Aa1!" + secrets.token_hex(10),
            "PYTHONPATH": "/app/backend:/recovery",
        }  # fmt: skip

    # --- Small tools ---

    def expect(self, what: str, ok: bool, detail: str = "") -> None:
        self.results[what] = bool(ok)
        print(f"  {'OK ' if ok else 'BAD'}  {what}" + (f": {detail.strip()[:300]}" if not ok else ""), flush=True)

    def timed(self, name: str, action):
        started = time.perf_counter()
        value = action()
        self.times[name] = round(time.perf_counter() - started, 1)
        print(f"  {self.times[name]:6.1f} s  {name}", flush=True)
        return value

    def options(self, files: str, **more: str) -> list[str]:
        found = ["--network", NETWORK, "-v", f"{files}:{STORAGE}", "-v", f"{self.set}:/state"]
        found += ["-v", f"{ROOT / 'backend' / 'scripts' / 'recovery_app.py'}:/recovery/recovery_app.py:ro"]
        for key, value in {**self.env, **more}.items():
            found += ["-e", f"{key}={value}"]
        return found

    def tool(self, *command: str, image: str = "", files: str = SOURCE_FILES, check: bool = True, **env: str):
        """One command in a new container, as the entrypoint's ordinary user."""
        return docker("run", "--rm", *self.options(files, **env), image or self.tools, *command, check=check)

    def database(self, name: str, *extra: str) -> None:
        docker(
            "run", "-d", "--name", name, "--network", NETWORK, "--tmpfs", "/var/lib/postgresql", *extra,
        )  # fmt: skip
        for _ in range(60):
            port = str(SOURCE_PORT) if name == SOURCE_DB else "5432"
            if docker("exec", name, "pg_isready", "-q", "-h", "127.0.0.1", "-p", port, check=False).returncode == 0:
                return
            time.sleep(0.5)
        raise RuntimeError(f"{name} did not start")

    def sql(self, statement: str, database: str = DATABASE, role: str = "postgres") -> str:
        command = ["psql", "-qAt", "-v", "ON_ERROR_STOP=1", "-U", role, "-d", database, "-c", statement]
        return docker("exec", NEW_DB, *command).stdout.strip()

    def new_url(self, database: str = DATABASE) -> str:
        return f"postgresql+psycopg://{OWNER}:{self.owner_password}@{NEW_DB}:5432/{database}"

    def start_app(self, files: str, url: str, **env: str) -> None:
        docker(
            "run", "-d", "--name", APP, "--network-alias", "app", "--memory", "472m", "--memory-swap", "472m",
            *self.options(files, DATABASE_URL=url, **env), self.args.image,
        )  # fmt: skip
        probe = "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/health/ready', timeout=2)"
        for _ in range(120):
            if docker("exec", APP, "python", "-c", probe, check=False).returncode == 0:
                return
            time.sleep(0.5)
        raise RuntimeError("the application did not start: " + docker("logs", "--tail", "15", APP).stderr[-600:])

    def act(self, action: str, files: str, check: bool = True):
        return self.tool("python", "/recovery/recovery_app.py", action, image=self.args.image, files=files, check=check)

    def verify(
        self, database: str = DATABASE, files: str = NEW_FILES, folder: str = "storage/cvs", manifest="manifest.json"
    ):
        done = self.tool(
            "python", "-m", "scripts.verify_restore", "verify", "--url-env", "RESTORED", "--manifest",
            f"/state/{manifest}", *(["--storage", folder] if folder else []),
            files=files, check=False, RESTORED=self.new_url(database),
        )  # fmt: skip
        return done.returncode, done.stdout + done.stderr

    # --- 1 and 2: the source and its backup ---

    def prepare(self) -> None:
        docker("network", "create", NETWORK)
        for volume in VOLUMES:
            docker("volume", "create", volume)
        password = secrets.token_hex(16)
        self.database(
            SOURCE_DB, "-p", f"127.0.0.1:{SOURCE_PORT}:{SOURCE_PORT}", "-e", f"POSTGRES_PASSWORD={password}",
            "-e", f"POSTGRES_DB={DATABASE}", POSTGRES, "-c", f"port={SOURCE_PORT}",
        )  # fmt: skip
        ready = ["exec", SOURCE_DB, "psql", "-qAt", "-p", str(SOURCE_PORT), "-U", "postgres", "-d", DATABASE, "-c"]
        docker(*ready, "CREATE SCHEMA extensions")
        self.source_url = f"postgresql+psycopg://postgres:{password}@{SOURCE_DB}:{SOURCE_PORT}/{DATABASE}"
        self.host_url = f"postgresql://postgres:{password}@127.0.0.1:{SOURCE_PORT}/{DATABASE}"
        self.tool("python", "-m", "alembic", "upgrade", "head", image=self.args.image, DATABASE_URL=self.source_url)
        self.tool(
            "python", "/recovery/recovery_app.py", "seed", str(self.args.people), image=self.args.image,
            DATABASE_URL=self.source_url,
        )  # fmt: skip
        self.start_app(SOURCE_FILES, self.source_url)
        self.act("before", SOURCE_FILES)
        docker("stop", "-t", "10", APP)  # writes stop, so both backups hold one moment

    def back_up(self) -> None:
        def database() -> str:
            done = run(
                bash(), str(ROOT / "deploy" / "backup-production.sh"), str(self.set),
                input=f"{self.passphrase}\n{self.passphrase}\n",
                env={"BACKUP_TEST_URL": self.host_url, "BACKUP_TEST_NETWORK": f"container:{SOURCE_DB}"},
            )  # fmt: skip
            return done.stdout

        def files() -> None:
            self.tool(
                "python", "-m", "scripts.verify_restore", "manifest", "--url-env", "SOURCE", "--storage", "storage/cvs",
                "--out", "/state/manifest.json", SOURCE=self.source_url,
            )  # fmt: skip
            self.tool(
                "sh",
                "-c",
                "tar -C storage -cf /state/cv-files.tar cvs && cd /state && sha256sum cv-files.tar > cv-files.tar.sha256",
            )

        said = self.timed("back up the database, with its own restore test", database)
        self.expect("the backup script reports success", "BACKUP VERIFIED" in said and "TEST SOURCE" in said, said)
        self.timed("record the manifest and archive the CV files", files)
        self.dump = next(self.set.glob("prod-*.dump.gpg"))
        docker("start", APP)
        time.sleep(3)
        for _ in range(20):
            if self.act("late", SOURCE_FILES, check=False).returncode == 0:
                break
            time.sleep(1)
        docker("rm", "-f", APP)
        docker("stop", "-t", "5", SOURCE_DB)

    # --- 3: recovery ---

    def restore_dump(self, dump: Path, database: str, passphrase: str = "") -> subprocess.CompletedProcess:
        """The runbook's command: nothing is kept unless all of it arrives."""
        script = (
            "set -o pipefail; gpg --batch --quiet --no-symkey-cache --pinentry-mode loopback --passphrase-fd 3 "
            '--decrypt "$DUMP" 3< <(printf \'%s\' "$PASS") | docker exec -i "$TARGET" pg_restore -U "$ROLE" '
            '-d "$DATABASE" --no-owner --no-comments --exit-on-error --single-transaction'
        )
        env = {"DUMP": dump.as_posix(), "PASS": passphrase or self.passphrase, "TARGET": NEW_DB, "ROLE": OWNER}
        return run(bash(), "-c", script, check=False, env={**env, "DATABASE": database})

    def recover(self) -> None:
        started = time.perf_counter()

        def new_server() -> None:
            self.database(NEW_DB, "-e", f"POSTGRES_PASSWORD={secrets.token_hex(16)}", POSTGRES)
            # As on Neon, where the owner may create this extension without
            # being a superuser. Elsewhere an administrator must do it.
            trust = "echo trusted = true >> $(pg_config --sharedir)/extension/vector.control"
            docker("exec", NEW_DB, "sh", "-c", trust)
            self.sql(f"CREATE ROLE {OWNER} LOGIN CREATEROLE CREATEDB PASSWORD '{self.owner_password}'", "postgres")
            self.sql(f"CREATE DATABASE {DATABASE} OWNER {OWNER}", "postgres")

        def checksums() -> bool:
            lines = "sha256sum -c *.sha256"
            return self.tool("sh", "-c", f"cd /state && {lines}", check=False).returncode == 0

        def files() -> None:
            self.tool("sh", "-c", "tar -C storage -xf /state/cv-files.tar", files=NEW_FILES)

        def role() -> str:
            address = self.new_url()
            made = self.tool(
                "python", "-m", "scripts.database_role", "create", DATABASE_URL=address, ALEMBIC_DATABASE_URL=address
            )
            return made.stdout.strip().removeprefix("DATABASE_URL=")

        self.timed("prepare a new database server", new_server)
        self.expect("both backups match their checksums", self.timed("check the backups' checksums", checksums))
        done = self.timed("restore the database", lambda: self.restore_dump(self.dump, DATABASE))
        self.expect("the database restores into an empty database", done.returncode == 0, done.stderr)
        self.timed("restore the CV files", files)
        code, said = self.timed("verify the database and CV files", self.verify)
        self.expect("the check reports a complete recovery", code == 0 and "RECOVERY VERIFIED" in said, said)
        print("    " + said.strip().replace("\n", "\n    "), flush=True)
        if not all(self.results.values()):
            raise RuntimeError("the recovery failed; nothing after it would mean anything")
        self.app_url = self.timed("create the restricted role", role)
        self.timed("start the application until it is ready", lambda: self.start_app(
            NEW_FILES, self.app_url, JWT_SECRET_KEY=secrets.token_hex(32)))  # fmt: skip
        done = self.timed("check the application as its users", lambda: self.act("check", NEW_FILES, check=False))
        self.times["COMPLETE RECOVERY"] = round(time.perf_counter() - started, 1)
        print(f"  {self.times['COMPLETE RECOVERY']:6.1f} s  COMPLETE RECOVERY", flush=True)
        try:
            for what, ok in json.loads(done.stdout.strip().splitlines()[-1]).items():
                self.expect(what, ok)
        except (ValueError, IndexError):
            self.expect("the application check ran", False, done.stdout + done.stderr[-300:])

    def after(self) -> None:
        role = self.tool("python", "-m", "scripts.database_role", "check", check=False, DATABASE_URL=self.app_url)
        self.expect("the application's role is restricted", role.returncode == 0, role.stderr)
        self.expect("the application really uses it", self.sql(
            "SELECT count(*) > 0 FROM pg_stat_activity WHERE usename = 'careeros_app'") == "t")  # fmt: skip
        status = self.act("refresh", NEW_FILES).stdout.strip()
        self.expect("a new signing key alone does not sign people out", status == "200", status)
        self.sql(SIGN_OUT_EVERYONE, role=OWNER)
        status = self.act("refresh", NEW_FILES).stdout.strip()
        self.expect("the runbook's command signs everyone out", status == "401", status)
        docker("rm", "-f", APP)

    # --- 5: backups that must be refused ---

    def refusals(self) -> None:
        self.sql(f"CREATE DATABASE clean OWNER {OWNER}", "postgres")
        restored = self.restore_dump(self.dump, "clean")
        self.expect("a second restore gives the same result", restored.returncode == 0 and self.untar("clean"))
        good = self.dump.read_bytes()
        middle = len(good) // 2
        spoilt = {
            "the dump is cut short": good[:middle],
            "the dump is damaged": good[:middle] + bytes([good[middle] ^ 255]) + good[middle + 1 :],
            "the dump is empty": b"",
            "the dump is missing": None,
        }
        for number, (what, content) in enumerate(spoilt.items()):
            copy = self.set / f"spoilt{number}.gpg"
            if content is not None:
                copy.write_bytes(content)
            self.refused_dump(what, copy, f"spoilt{number}")
        self.refused_dump("the passphrase is wrong", self.dump, "spoilt9", passphrase="not-the-passphrase")

        archive = (self.set / "cv-files.tar").read_bytes()
        (self.set / "short.tar").write_bytes(archive[: len(archive) // 2])
        done = self.tool("sh", "-c", "mkdir -p storage/short && tar -C storage/short -xf /state/short.tar",
                         files=SPOILT_FILES, check=False)  # fmt: skip
        code, said = self.verify("clean", SPOILT_FILES, "storage/short/cvs")
        self.expect(
            "refused: the CV archive is cut short", done.returncode != 0 and code == 1 and "file missing" in said, said
        )
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(self.spoil_database, enumerate(SPOILT_DATABASE.items())))
            list(pool.map(self.spoil_files, enumerate(SPOILT_FILES_BY.items())))
        for what, options, expected in (
            ("the CV files were not checked at all", {"folder": ""}, "CV files not checked"),
            ("the CV folder does not exist", {"folder": "storage/nothing"}, "folder does not exist"),
            ("the manifest is missing", {"manifest": "nothing.json"}, "manifest could not be read"),
            ("the database was never restored", {"database": "spoilt3"}, "table missing"),
        ):
            code, said = self.verify(**{"database": "clean", "files": SPOILT_FILES, **options})
            self.refused(what, code, said, expected)

    def untar(self, database: str) -> bool:
        self.tool("sh", "-c", "tar -C storage -xf /state/cv-files.tar", files=SPOILT_FILES)
        return self.verify(database, SPOILT_FILES)[0] == 0

    def refused(self, what: str, code: int, said: str, expected: str) -> None:
        self.expect(f"refused: {what}", code in (1, 2) and "VERIFIED:" not in said.replace("NOT VERIFIED:", "")
                    and "restore verified" not in said and expected in said, said)  # fmt: skip

    def refused_dump(self, what: str, dump: Path, database: str, passphrase: str = "") -> None:
        self.sql(f"CREATE DATABASE {database} OWNER {OWNER}", "postgres")
        done = self.restore_dump(dump, database, passphrase)
        left = self.sql("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'", database)
        self.expect(f"refused: {what}, and nothing is left behind", done.returncode != 0 and left == "0",
                    f"exit {done.returncode}, {left} tables")  # fmt: skip

    def spoil_database(self, item) -> None:
        number, (what, (statement, expected)) = item
        name = f"copy{number}"
        with self.copying:
            self.sql(f"CREATE DATABASE {name} TEMPLATE clean OWNER {OWNER}", "postgres")
        self.sql(f"SET session_replication_role = replica; {statement}", name)
        self.refused(what, *self.verify(name, SPOILT_FILES), expected)

    def spoil_files(self, item) -> None:
        number, (what, (command, expected)) = item
        folder = f"storage/copy{number}"
        self.tool("sh", "-c", f"cp -r storage/cvs {folder} && cd {folder} && F=$(ls *.docx | head -1) && {command}",
                  files=SPOILT_FILES)  # fmt: skip
        self.refused(what, *self.verify("clean", SPOILT_FILES, folder), expected)

    def go(self) -> dict:
        import threading

        self.copying = threading.Lock()  # one copy of a template at a time
        print("1 The source system", flush=True)
        self.timed("build the source system", self.prepare)
        print("2 The backup", flush=True)
        self.back_up()
        print("3 Recovery", flush=True)
        self.recover()
        self.after()
        print("4 Backups that must be refused", flush=True)
        self.timed("try every damaged backup", self.refusals)
        manifest = json.loads((self.set / "manifest.json").read_text(encoding="utf-8"))
        files = manifest["cv_files"]["documents"].values()
        return {
            "image": self.args.image,
            "revision": manifest["alembic_revision"],
            "rows": sum(manifest["tables"].values()),
            "cv_files": len(files),
            "cv_megabytes": round(sum(entry["size"] for entry in files) / 1024 / 1024, 1),
            "encrypted_dump_bytes": self.dump.stat().st_size,
            "seconds": self.times,
            "checks": len(self.results),
            "failed": [what for what, ok in self.results.items() if not ok],
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", required=True, help="the application to back up and recover")
    parser.add_argument("--tools-image", help="where the recovery tools are, if --image is older than they are")
    parser.add_argument("--people", type=int, default=200, help="synthetic accounts, each with one CV file")
    args = parser.parse_args(argv)
    if args.people < 5:
        parser.error("--people must be at least 5")
    if already := in_use():
        print(f"refused: already in use: {', '.join(already)}. Look at them before removing them.", file=sys.stderr)
        return 2
    folder = Path(tempfile.mkdtemp(prefix="careeros-recovery-"))
    try:
        report = Rehearsal(args, folder).go()
    finally:
        remove()
        shutil.rmtree(folder, ignore_errors=True)
    print(json.dumps(report, indent=2))
    print("REHEARSAL " + ("FAILED" if report["failed"] else "PASSED"))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
