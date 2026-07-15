from pathlib import Path
from app.storage import (write_sidecar, read_sidecar, delete_sidecar, finalize,
                         save_pending, pending_photo_path)


def test_save_pending_writes_file_and_returns_id(tmp_path: Path):
    id = save_pending(tmp_path, b"\xff\xd8fakejpeg")
    assert id
    p = pending_photo_path(tmp_path, id)
    assert p.exists()
    assert p.read_bytes() == b"\xff\xd8fakejpeg"
    assert p.suffix == ".jpg"


def test_ids_are_unique(tmp_path: Path):
    a = save_pending(tmp_path, b"a")
    b = save_pending(tmp_path, b"b")
    assert a != b


def test_save_pending_creates_dir(tmp_path: Path):
    nested = tmp_path / "pending"
    id = save_pending(nested, b"x")
    assert pending_photo_path(nested, id).exists()


def test_sidecar_roundtrip_and_delete(tmp_path: Path):
    write_sidecar(tmp_path, "id1", {"amount": 42.5, "category": "Travel"})
    assert read_sidecar(tmp_path, "id1")["amount"] == 42.5
    delete_sidecar(tmp_path, "id1")
    assert read_sidecar(tmp_path, "id1") is None


def test_delete_missing_sidecar_is_noop(tmp_path: Path):
    delete_sidecar(tmp_path, "nope")  # must not raise


def test_sidecar_preserves_non_ascii(tmp_path: Path):
    write_sidecar(tmp_path, "u1", {"description": "café münü 日本語 €"})
    assert read_sidecar(tmp_path, "u1")["description"] == "café münü 日本語 €"


def test_finalize_moves_photo(tmp_path: Path):
    pending = tmp_path / "pending"
    photos = tmp_path / "photos"
    id = save_pending(pending, b"jpeg")
    rel = Path("burma-rd") / "2025-12" / "2025-12-14-x.jpg"
    final = finalize(pending, photos, id, rel)
    assert final == photos / rel
    assert final.exists()
    assert final.read_bytes() == b"jpeg"
    assert not pending_photo_path(pending, id).exists()  # moved, not copied
