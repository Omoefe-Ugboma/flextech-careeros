"""Back up the uploaded CV files, which no database backup contains.

    python -m scripts.cv_backup export --base64      on the server: write an archive to
                                                     standard output (deploy/backup-cv-files.sh
                                                     encrypts it as it arrives)
    python -m scripts.cv_backup verify               read an archive from standard input and
                                                     check every file; writes nothing
    python -m scripts.cv_backup restore --into DIR   the same, then write the files into DIR,
                                                     an EMPTY storage folder

The archive holds a manifest, every file that a cv_documents row refers
to, and the lists of erased accounts and withdrawn choices
(app/services/erasure_ledger.py, choice_ledger.py). A
file nobody refers to is counted but not copied: it may belong to
someone who has been erased.

It is complete only if every row has its file, unchanged in size; every
file is compared with its checksum. Only counts are printed.
"""

import argparse
import base64
import hashlib
import io
import json
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import BinaryIO

FORMAT = 1
MANIFEST = "manifest.json"


class BackupProblem(Exception):
    """Safe to print: counts only."""


def _name(file_path: str) -> str:
    return PurePosixPath(file_path.replace("\\", "/")).name


def _expected(session_factory) -> dict[str, int]:
    """Stored file name -> size, for every CV in the database."""
    from sqlalchemy import select

    from app.models.cv_document import CVDocument

    with session_factory() as db:
        return {_name(path): size for path, size in db.execute(select(CVDocument.file_path, CVDocument.file_size))}


def _digest(content: bytes) -> dict:
    return {"size": len(content), "sha256": hashlib.sha256(content).hexdigest()}


def _add(archive: tarfile.TarFile, name: str, content: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(content)
    info.mode = 0o600
    archive.addfile(info, io.BytesIO(content))


def export(out: BinaryIO, session_factory, storage: Path, ledgers: list[Path]) -> dict:
    """Write the archive. Raises BackupProblem, before writing anything,
    if a CV in the database has no file or one of another size."""
    expected = _expected(session_factory)
    files, wrong = {}, []
    for name, size in sorted(expected.items()):
        path = storage / name
        if not path.is_file() or path.stat().st_size != size:
            wrong.append(name)
            continue
        with path.open("rb") as file:
            files[f"cvs/{name}"] = {"size": size, "sha256": hashlib.file_digest(file, "sha256").hexdigest()}
    if wrong:
        still_there = _expected(session_factory)  # not one deleted while we looked
        wrong = [name for name in wrong if name in still_there]
    if wrong:
        raise BackupProblem(f"{len(wrong)} CV file(s) in the database are missing or damaged on the volume")
    lists = {f"ops/{path.name}": path.read_bytes() if path.is_file() else b"" for path in ledgers}
    files |= {name: _digest(content) for name, content in lists.items()}
    unknown = {p.name for p in storage.glob("*") if p.is_file() and p.suffix in (".pdf", ".docx")} - set(expected)
    manifest = {
        "format": FORMAT,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": files,
        "not_in_database": len(unknown),
    }
    with tarfile.open(fileobj=out, mode="w|") as archive:
        _add(archive, MANIFEST, json.dumps(manifest).encode())
        for name in files:
            # A file removed since then ends the export: run it again.
            _add(archive, name, lists[name] if name in lists else (storage / _name(name)).read_bytes())
    return manifest


def check(source: BinaryIO, into: Path | None = None) -> dict:
    """Read a whole archive and compare every file with the manifest.
    With ``into``, write each file there after it has been compared."""
    if into is not None and into.exists() and any(p.is_file() for p in into.rglob("*")):
        raise BackupProblem("the storage folder is not empty; nothing was written")
    try:
        with tarfile.open(fileobj=source, mode="r|") as archive:
            manifest, waiting = None, {}
            for member in archive:
                content = archive.extractfile(member).read() if member.isfile() else None
                if manifest is None:
                    if member.name != MANIFEST or content is None:
                        raise BackupProblem("this is not a CV backup")
                    manifest = json.loads(content)
                    if manifest.get("format") != FORMAT:
                        raise BackupProblem("this backup has an unknown format")
                    waiting = dict(manifest["files"])
                    continue
                folder, _, name = member.name.partition("/")
                if content is None or folder not in ("cvs", "ops") or not name or name != _name(name) or ".." in name:
                    raise BackupProblem("the backup holds something unexpected")
                if waiting.pop(member.name, None) != _digest(content):
                    raise BackupProblem("a file differs from its checksum")
                if into is not None:
                    target = into / folder / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("xb") as file:
                        file.write(content)
    except (tarfile.TarError, EOFError, ValueError, KeyError, TypeError, AttributeError):
        raise BackupProblem("the backup is damaged or incomplete") from None
    if manifest is None or waiting:
        raise BackupProblem("the backup is damaged or incomplete")
    return manifest


def _count(manifest: dict) -> str:
    cvs = [entry["size"] for name, entry in manifest["files"].items() if name.startswith("cvs/")]
    return f"{len(cvs)} CV file(s), {sum(cvs)} bytes, taken {manifest['created_at']}"


class _Base64Out:
    """Text survives a terminal connection that would change bytes."""

    def __init__(self, out: BinaryIO):
        self._out, self._rest = out, b""

    def write(self, data: bytes) -> int:
        data_ready = self._rest + bytes(data)
        whole = len(data_ready) - len(data_ready) % 57
        self._rest = data_ready[whole:]
        self._out.write(base64.encodebytes(data_ready[:whole]))
        return len(data)

    def close(self) -> None:
        self._out.write(base64.encodebytes(self._rest))
        self._out.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("export").add_argument("--base64", action="store_true", help="as text")
    commands.add_parser("verify")
    commands.add_parser("restore").add_argument("--into", type=Path, required=True, help="an empty storage folder")
    args = parser.parse_args(argv)
    try:
        if args.command == "export":
            from app.core.database import SessionLocal
            from app.services import choice_ledger, erasure_ledger
            from app.services.cv.file_service import CV_STORAGE_DIR

            out = _Base64Out(sys.stdout.buffer) if args.base64 else sys.stdout.buffer
            manifest = export(out, SessionLocal, CV_STORAGE_DIR, [erasure_ledger.LEDGER, choice_ledger.LEDGER])
            if args.base64:
                out.close()
            print(f"exported: {_count(manifest)}", file=sys.stderr)
            return 0
        manifest = check(sys.stdin.buffer, args.into if args.command == "restore" else None)
    except BackupProblem as problem:
        print(f"FAILED: {problem}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 (type only: errors can hold paths or connection details)
        print(f"FAILED: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(f"{'restored' if args.command == 'restore' else 'checked'}: {_count(manifest)}")
    if manifest["not_in_database"]:
        print(f"note: {manifest['not_in_database']} file(s) on the volume belong to no CV and were left out")
    return 0


if __name__ == "__main__":
    sys.exit(main())
