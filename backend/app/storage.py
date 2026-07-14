import secrets
from pathlib import Path


def pending_photo_path(pending_root: Path, id: str) -> Path:
    return Path(pending_root) / f"{id}.jpg"


def save_pending(pending_root: Path, image_bytes: bytes) -> str:
    root = Path(pending_root)
    root.mkdir(parents=True, exist_ok=True)
    id = secrets.token_hex(8)
    pending_photo_path(root, id).write_bytes(image_bytes)
    return id
