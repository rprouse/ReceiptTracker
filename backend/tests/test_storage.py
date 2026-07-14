from pathlib import Path
from app.storage import save_pending, pending_photo_path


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
