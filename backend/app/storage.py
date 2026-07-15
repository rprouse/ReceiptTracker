import json
import secrets
import shutil
from pathlib import Path


def pending_photo_path(pending_root: Path, id: str) -> Path:
    return Path(pending_root) / f"{id}.jpg"


def save_pending(pending_root: Path, image_bytes: bytes) -> str:
    root = Path(pending_root)
    root.mkdir(parents=True, exist_ok=True)
    id = secrets.token_hex(8)
    pending_photo_path(root, id).write_bytes(image_bytes)
    return id


def _sidecar_path(pending_root: Path, id: str) -> Path:
    return Path(pending_root) / f"{id}.json"


def write_sidecar(pending_root: Path, id: str, meta: dict) -> None:
    root = Path(pending_root)
    root.mkdir(parents=True, exist_ok=True)
    _sidecar_path(root, id).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def read_sidecar(pending_root: Path, id: str) -> dict | None:
    p = _sidecar_path(pending_root, id)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def delete_sidecar(pending_root: Path, id: str) -> None:
    _sidecar_path(pending_root, id).unlink(missing_ok=True)


def finalize(pending_root: Path, photo_root: Path, id: str, rel_path: Path) -> Path:
    src = pending_photo_path(pending_root, id)
    dest = Path(photo_root) / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    return dest
