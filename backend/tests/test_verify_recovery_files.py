"""The CV-file half of the recovery check (scripts/verify_restore.py), and
its verdict. No database needed: the rows are given. Synthetic data only."""

import copy
import json
from types import SimpleNamespace

import pytest

from scripts import verify_restore

DATABASE = {
    "alembic_revision": "abc",
    "tables": {"cv_documents": 2},
    "triggers": [],
    "extensions": [],
    "contents": {"cv_documents": "d1"},
    "definitions": {"index": {"ix": "on a"}, "constraint": {}, "trigger definition": {}, "function": {}},
    "sequences": {"cv_documents_id_seq": 2},
}


@pytest.fixture
def storage(tmp_path):
    folder = tmp_path / "storage" / "cvs"
    folder.mkdir(parents=True)
    (folder / "a.pdf").write_bytes(b"%PDF-synthetic one")
    (folder / "b.docx").write_bytes(b"PK synthetic two")
    (folder / ".gitkeep").write_bytes(b"")
    return folder


def row(number, name, size, kind, folder="storage/cvs"):
    return SimpleNamespace(id=number, file_path=f"{folder}/{name}", file_size=size, file_type=kind)


ROWS = [row(1, "a.pdf", 18, "pdf"), row(2, "b.docx", 16, "docx")]


def system(storage, rows=ROWS, **changes):
    return copy.deepcopy(DATABASE) | {"cv_files": verify_restore._cv_files(rows, storage)} | changes


def verdict(monkeypatch, capsys, tmp_path, expected, actual, *flags):
    """What the operator sees, and the exit code."""
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(expected), encoding="utf-8")
    monkeypatch.setattr(verify_restore, "_engine", lambda name: SimpleNamespace(dispose=lambda: None))
    monkeypatch.setattr(verify_restore, "collect", lambda engine, storage=None: actual)
    code = verify_restore.main(["verify", "--url-env", "X", "--manifest", str(path), *flags])
    return code, capsys.readouterr().out


def test_a_complete_recovery_is_the_only_one_called_so(storage, monkeypatch, capsys, tmp_path):
    code, said = verdict(monkeypatch, capsys, tmp_path, system(storage), system(storage))
    assert code == 0 and "RECOVERY VERIFIED: database and CV files" in said


def test_a_file_backup_holds_no_personal_data(storage):
    text = json.dumps(system(storage))
    assert "synthetic one" not in text and str(storage) not in text


@pytest.mark.parametrize(
    ("spoil", "expected"),
    [
        (lambda s: (s / "a.pdf").unlink(), "CV 1: file missing"),
        (lambda s: (s / "a.pdf").write_bytes(b"%PDF-short"), "CV 1: file has 10 bytes, the row says 18"),
        (lambda s: (s / "a.pdf").write_bytes(b"%PDF-synthetic 0ne"), "CV 1: file contents differ"),
        (lambda s: (s / "a.pdf").write_bytes(b"x" * 18), "CV 1: file is not the pdf the row says"),
        (lambda s: [f.unlink() for f in s.iterdir()], "CV 2: file missing"),
        (lambda s: ((s / "a.pdf").unlink(), (s / "a.pdf").mkdir()), "CV 1: file missing"),
    ],
)
def test_a_damaged_file_is_never_a_success(storage, monkeypatch, capsys, tmp_path, spoil, expected):
    before = system(storage)
    spoil(storage)
    code, said = verdict(monkeypatch, capsys, tmp_path, before, system(storage))
    assert code == 1 and expected in said and "RESTORE NOT VERIFIED" in said
    assert "RECOVERY VERIFIED" not in said and "restore verified" not in said


@pytest.mark.parametrize("folder", ["storage/cvs/..", "/etc", "storage", "storage/cvs/deeper", "C:/other"])
def test_a_path_outside_the_storage_folder_is_a_problem(storage, folder):
    found = verify_restore._cv_files([row(1, "a.pdf", 18, "pdf", folder)], storage)
    assert found["documents"]["1"]["problem"] == "its path is outside the CV storage folder"
    assert found["documents"]["1"]["sha256"] is None


def test_paths_written_on_windows_are_understood(storage):
    windows = SimpleNamespace(id=1, file_path="storage\\cvs\\a.pdf", file_size=18, file_type="pdf")
    assert verify_restore._cv_files([windows], storage)["documents"]["1"]["problem"] is None


def test_a_database_without_its_files_is_not_a_recovery(storage, monkeypatch, capsys, tmp_path):
    database_only = copy.deepcopy(DATABASE)
    code, said = verdict(monkeypatch, capsys, tmp_path, system(storage), database_only)
    assert code == 1 and "CV files not checked" in said
    # With a database-only manifest the answer is honest about its reach.
    code, said = verdict(monkeypatch, capsys, tmp_path, database_only, database_only)
    assert code == 0 and "DATABASE ONLY" in said and "RECOVERY VERIFIED" not in said


def test_a_cv_uploaded_after_the_backup_is_mentioned_not_hidden(storage, monkeypatch, capsys, tmp_path):
    before = system(storage)
    (storage / "later.pdf").write_bytes(b"%PDF-later")
    code, said = verdict(monkeypatch, capsys, tmp_path, before, system(storage))
    assert code == 0 and "1 file(s) belong to no CV row" in said


def test_damage_that_was_backed_up_is_still_damage(storage, monkeypatch, capsys, tmp_path):
    (storage / "a.pdf").unlink()
    code, said = verdict(monkeypatch, capsys, tmp_path, system(storage), system(storage))
    assert code == 1 and "file missing (already so when backed up)" in said


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"contents": {"cv_documents": "other"}}, "contents differ: cv_documents"),
        ({"sequences": {"cv_documents_id_seq": 1}}, "sequence behind"),
        ({"sequences": {}}, "sequence behind"),
        ({"definitions": DATABASE["definitions"] | {"index": {}}}, "index missing or not valid: ix"),
        ({"definitions": DATABASE["definitions"] | {"index": {"ix": "on b"}}}, "index differs: ix"),
    ],
)
def test_the_same_row_counts_are_not_enough(storage, monkeypatch, capsys, tmp_path, change, expected):
    code, said = verdict(monkeypatch, capsys, tmp_path, system(storage), system(storage, **change))
    assert code == 1 and expected in said


def test_a_later_restore_point_does_not_claim_the_contents(storage, monkeypatch, capsys, tmp_path):
    later = system(storage, contents={"cv_documents": "other"})
    code, said = verdict(monkeypatch, capsys, tmp_path, system(storage), later, "--allow-newer-rows")
    assert code == 0 and "contents not compared" in said and "counts and contents match" not in said


def test_a_manifest_from_before_still_works_and_says_its_limits(monkeypatch, capsys, tmp_path):
    """The encrypted backup of 2026-12-23 has one of these."""
    old = {key: DATABASE[key] for key in ("alembic_revision", "tables", "triggers", "extensions")}
    code, said = verdict(monkeypatch, capsys, tmp_path, old, copy.deepcopy(DATABASE))
    assert code == 0 and "older manifest" in said and "DATABASE ONLY" in said


def test_recording_a_damaged_source_is_reported(storage, monkeypatch, capsys, tmp_path):
    (storage / "a.pdf").unlink()
    damaged = system(storage)
    monkeypatch.setattr(verify_restore, "_engine", lambda name: SimpleNamespace(dispose=lambda: None))
    monkeypatch.setattr(verify_restore, "collect", lambda engine, storage=None: damaged)
    code = verify_restore.main(["manifest", "--url-env", "X", "--storage", str(storage), "--out", "-"])
    out = capsys.readouterr()
    assert code == 1 and "ALREADY DAMAGED" in out.err
    assert json.loads(out.out)["cv_files"]["documents"]["1"]["problem"] == "file missing"


def test_a_missing_storage_folder_is_a_usage_error(tmp_path):
    with pytest.raises(verify_restore.UsageError, match="does not exist"):
        verify_restore.collect(None, tmp_path / "nothing")
