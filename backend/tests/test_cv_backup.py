"""The CV file backup: complete or refused, checked file by file, and
restored only into an empty folder. Synthetic files only."""

import base64
import io
import tarfile

import pytest
from sqlalchemy.orm import sessionmaker

from app.models import Candidate, CVDocument, User
from scripts import cv_backup


@pytest.fixture
def source(test_db, tmp_path):
    storage = tmp_path / "storage" / "cvs"
    storage.mkdir(parents=True)
    ledger = tmp_path / "storage" / "ops" / "erased-accounts.jsonl"
    ledger.parent.mkdir()
    ledger.write_text('{"user_id": 1}\n')
    choices = ledger.with_name("withdrawn-choices.jsonl")
    choices.write_text('{"kind": "cv_deleted"}\n')
    user = User(email="casey@example.com", hashed_password="x", is_active=True, is_verified=True)
    test_db.add(user)
    test_db.flush()
    candidate = Candidate(user_id=user.id, full_name="Casey", email=user.email)
    test_db.add(candidate)
    test_db.flush()
    for n, folder in enumerate(("storage/cvs/", "storage\\cvs\\")):
        content = b"%PDF-1.4 synthetic " + bytes(range(256)) * (n + 1)
        (storage / f"file{n}.pdf").write_bytes(content)
        test_db.add(
            CVDocument(
                candidate_id=candidate.id, original_filename="Casey real name.pdf", stored_filename=f"file{n}.pdf",
                file_path=f"{folder}file{n}.pdf", file_type="pdf", file_size=len(content),
                processing_status="processed",
            )
        )  # fmt: skip
    (storage / "orphan.pdf").write_bytes(b"%PDF- someone erased")
    test_db.commit()
    factory = sessionmaker(bind=test_db.get_bind())

    def export():
        out = io.BytesIO()
        cv_backup.export(out, factory, storage, [ledger, choices])
        return out.getvalue()

    export.storage, export.ledger, export.choices, export.factory = storage, ledger, choices, factory
    return export


def test_a_backup_restores_every_file_exactly(source, tmp_path):
    archive = source()
    assert b"Casey real name" not in archive and b"someone erased" not in archive
    manifest = cv_backup.check(io.BytesIO(archive))
    assert manifest["not_in_database"] == 1 and len(manifest["files"]) == 4
    into = tmp_path / "restored"
    cv_backup.check(io.BytesIO(archive), into)
    assert sorted(p.name for p in (into / "cvs").iterdir()) == ["file0.pdf", "file1.pdf"]
    for path in (into / "cvs").iterdir():
        assert path.read_bytes() == (source.storage / path.name).read_bytes()
    assert (into / "ops" / "erased-accounts.jsonl").read_bytes() == source.ledger.read_bytes()
    assert (into / "ops" / "withdrawn-choices.jsonl").read_bytes() == source.choices.read_bytes()


def test_a_missing_or_damaged_file_refuses_the_backup(source):
    (source.storage / "file1.pdf").write_bytes(b"%PDF- cut short")
    with pytest.raises(cv_backup.BackupProblem, match="1 CV file"):
        source()
    (source.storage / "file0.pdf").unlink()
    with pytest.raises(cv_backup.BackupProblem, match="2 CV file"):
        source()


def test_every_kind_of_damage_is_found(source):
    archive = source()
    changed = bytearray(archive)
    changed[archive.index(b"%PDF-1.4 synthetic") + 30] ^= 1
    for damaged in (
        bytes(changed),
        archive[:1500],
        archive[: archive.index(b'{"user_id"') + 4],
        b"",
        b"not an archive" * 100,
    ):
        with pytest.raises(cv_backup.BackupProblem):
            cv_backup.check(io.BytesIO(damaged))


@pytest.mark.parametrize("name", ["cvs/../../evil.pdf", "/etc/evil", "other/evil.pdf", "cvs/a/b.pdf", "cvs/extra.pdf"])
def test_an_archive_cannot_write_anywhere_else(source, tmp_path, name):
    out = io.BytesIO()
    with tarfile.open(fileobj=io.BytesIO(source())) as original, tarfile.open(fileobj=out, mode="w") as forged:
        cv_backup._add(forged, "manifest.json", original.extractfile("manifest.json").read())
        cv_backup._add(forged, name, b"evil")
    into = tmp_path / "restored"
    with pytest.raises(cv_backup.BackupProblem):
        cv_backup.check(io.BytesIO(out.getvalue()), into)
    assert not list(tmp_path.rglob("*evil*")) and not list(tmp_path.rglob("extra.pdf"))


def test_restoring_never_overwrites(source, tmp_path):
    into = tmp_path / "restored"
    (into / "cvs").mkdir(parents=True)
    (into / "cvs" / "existing.pdf").write_bytes(b"keep")
    with pytest.raises(cv_backup.BackupProblem, match="not empty"):
        cv_backup.check(io.BytesIO(source()), into)
    assert [p.name for p in (into / "cvs").iterdir()] == ["existing.pdf"]


def test_the_text_form_is_the_same_archive(source):
    archive, out = source(), io.BytesIO()
    writer = cv_backup._Base64Out(out)
    for start in range(0, len(archive), 1000):
        writer.write(archive[start : start + 1000])
    writer.close()
    assert base64.b64decode(out.getvalue()) == archive


def test_an_empty_system_can_be_backed_up(test_db, tmp_path):
    out = io.BytesIO()
    factory = sessionmaker(bind=test_db.get_bind())
    cv_backup.export(out, factory, tmp_path / "cvs", [tmp_path / "none.jsonl"])
    assert len(cv_backup.check(io.BytesIO(out.getvalue()))["files"]) == 1
