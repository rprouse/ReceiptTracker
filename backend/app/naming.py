import re
import unicodedata
from datetime import date
from pathlib import Path
from typing import Callable


def slugify(text: str, max_len: int = 40) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    slug = slug[:max_len].strip("-")
    return slug or "receipt"


def build_filename(receipt_date: date, description: str) -> str:
    return f"{receipt_date.isoformat()}-{slugify(description)}.jpg"


def unique_filename(desired: str, exists: Callable[[str], bool]) -> str:
    if not exists(desired):
        return desired
    stem, dot, ext = desired.rpartition(".")
    n = 2
    while True:
        candidate = f"{stem}-{n}.{ext}" if dot else f"{desired}-{n}"
        if not exists(candidate):
            return candidate
        n += 1


def final_relative_path(property_key: str, receipt_date: date, filename: str) -> Path:
    return Path(property_key) / f"{receipt_date:%Y-%m}" / filename
