# Stage 2 — Metadata & Google Sheets + outbox (Implementation Plan)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the metadata form and the `/api/submit` write path so a captured photo becomes a reviewed receipt: validate → write outbox sidecar → write the row into the property's year tab → move the photo to its final home. A durable outbox preserves the photo and typed data if Google Sheets is unreachable.

**Architecture:** The receipt's second request, `POST /api/submit`, resolves a collision-free filename, persists a `{id}.json` sidecar next to the pending `{id}.jpg`, then writes the row into Google Sheets. Writing does **not** append or insert rows — it finds the first empty **Date** cell in the year tab and updates cells `A:F` in place, because each sheet has a summary table to the right that row insertion would disrupt. A missing year tab is created by duplicating the latest existing year tab (carrying its header + summary formulas) and clearing only its data values. On a Sheets failure the `.jpg`+`.json` pair stays in the outbox; on success the photo moves to `PHOTO_ROOT/{property}/{YYYY-MM}/{file}` and the sidecar is deleted.

**Tech Stack:** Python 3.12+ (dev box runs 3.14) · FastAPI · Pydantic v2 / pydantic-settings · gspread 6.2 + google-auth · pytest / pytest-asyncio. Frontend: strict TypeScript · Vite · vitest.

**Source specs:**
- Base design: `docs/superpowers/specs/2026-07-13-receipt-tracker-design.md`
- Stage 2 Sheets addendum (authoritative where it differs): `docs/superpowers/specs/2026-07-14-stage-2-sheets-addendum.md`

**Supersedes:** Tasks 8 and 13 of `docs/superpowers/plans/2026-07-13-receipt-tracker.md` (which were written against the original append/blank-tab design). This document is the authoritative Stage 2 plan.

**Branch:** work is on `receipt-tracker-stage2` (already created).

## Already done (do not redo)

These were applied and committed during Stage 2 brainstorming — verify, don't repeat:
- `backend/app/categories.py` already holds the **short** 13-item labels (`Advertising, Insurance, Interest, Office expenses, Professional fees, Management, Maintenance, Property taxes, Travel, Utilities, Motor vehicle, Other, Capital expense`) and `backend/tests/test_categories.py` asserts them.
- `.env` (gitignored) already has the two real properties `burma-rd` and `victoria-ave` with spreadsheet IDs.

## Global Constraints

Every task's requirements implicitly include this section. Values are copied verbatim from the specs.

- **Small and readable beats clever.** No database; filesystem + Google Sheets are the source of truth.
- **Python:** type hints + Pydantic throughout. **Frontend:** strict TypeScript (`npm run build` is the type-check gate).
- **Python 3.14 field-shadowing gotcha:** a Pydantic model field named `date` must be annotated `datetime.date` with `import datetime` — never `from datetime import date` (it crashes on import under the dev box's Python 3.14). Already applied to `ReceiptFields`; **apply to `SubmitRequest.date`**.
- **Write ordering on submit:** sidecar write → Sheets write → on success move photo + delete sidecar; on Sheets failure leave the `.jpg`+`.json` pair in the outbox. Photos are never auto-deleted.
- **Sheets write = in-place cell update, never append/insert.** Find the first empty **Date** cell (column A, from row 2) and update `A{r}:F{r}`. A summary table sits to the right of column F (with a spacer column); code only ever touches A–F.
- **Missing year tab:** duplicate the latest existing year tab (highest 4-digit title), then clear **values only** in `A2:F` (preserving header row 1, the summary table, and the Category dropdown). Never create a blank header-only tab.
- **Sheet layout:** one spreadsheet per property; one tab per calendar year, tab title = 4-digit year; row 1 header `Date | Amount | Category | Description | Photo filename | Entered at`; data from row 2. Property is implicit per-spreadsheet (no property column).
- **Values written with `USER_ENTERED`** so Amount is a real number and Date a real date; `Category` text must exactly match the sheet's dropdown values.
- **Amount:** single CAD total, positive, two decimals. **Description:** required, non-empty (it is the filename slug).
- **Timezone:** `America/Edmonton` default (`TZ`) for "today" and `Entered at`. `tzdata` must be a backend dependency (the runtime image `python:3.12-slim` ships none, and `ZoneInfo` raises without it).
- **Filename:** `{YYYY-MM-DD}-{slug}.jpg` from the **receipt date**; slug lowercased, ASCII-folded, hyphenated, ≤40 chars; collisions get `-2`, `-3`, … suffixes.
- **Sheets access uses only the `spreadsheets` scope** (sheets are shared explicitly with the service account, so Drive API is not needed). Blocking gspread calls run in a threadpool.
- **Service-account JSON** is mounted, never committed or baked into the image (`service-account*.json` is gitignored at any path).
- **Config-driven properties** — never hardcode the count.

## File Structure (Stage 2 touch list)

```
backend/app/
├── naming.py      # NEW: slugify, build_filename, unique_filename, final_relative_path
├── sheets.py      # NEW: HEADER, tab_name_for_date, first_empty_data_row,
│                  #      get_or_create_year_worksheet, write_row, SheetsAppender, build_client
├── storage.py     # MODIFY: add write_sidecar/read_sidecar/delete_sidecar/finalize
├── models.py      # MODIFY: add SubmitRequest (datetime.date!), SubmitResponse
├── deps.py        # MODIFY: add get_appender, now_iso
├── pyproject.toml # MODIFY: add tzdata dependency
├── main.py        # MODIFY: register the submit router
└── api/submit.py  # NEW: POST /api/submit
frontend/src/
├── form.ts        # NEW: todayInEdmonton, validateForm
├── types.ts       # MODIFY: add SubmitPayload
├── api.ts         # MODIFY: add postSubmit
└── main.ts        # MODIFY: metadata form + submit + retry + double-submit guard
README.md          # MODIFY: Google Cloud, sheet sharing, Nginx, env reference, outbox recovery
```

---

## Task 1: Naming helpers (slug, filename, collision, path)

**Files:**
- Create: `backend/app/naming.py`, `backend/tests/test_naming.py`

**Interfaces:**
- Produces:
  - `def slugify(text: str, max_len: int = 40) -> str`
  - `def build_filename(receipt_date: date, description: str) -> str` → `"{YYYY-MM-DD}-{slug}.jpg"`
  - `def unique_filename(desired: str, exists: Callable[[str], bool]) -> str` → adds `-2`, `-3`, …
  - `def final_relative_path(property_key: str, receipt_date: date, filename: str) -> Path`

- [ ] **Step 1: Write the failing test `backend/tests/test_naming.py`**

```python
from datetime import date
from pathlib import Path
from app.naming import slugify, build_filename, unique_filename, final_relative_path


def test_slugify_basic():
    assert slugify("Home Depot — furnace filter!") == "home-depot-furnace-filter"

def test_slugify_ascii_folds_and_truncates():
    assert slugify("Café Réno") == "cafe-reno"
    assert len(slugify("word " * 50, max_len=40)) <= 40
    assert not slugify("x " * 40, max_len=40).endswith("-")

def test_slugify_empty_fallback():
    assert slugify("!!!") == "receipt"

def test_build_filename():
    assert build_filename(date(2025, 12, 14), "Furnace filter") == "2025-12-14-furnace-filter.jpg"

def test_unique_filename_no_collision():
    assert unique_filename("a.jpg", lambda n: False) == "a.jpg"

def test_unique_filename_with_collisions():
    taken = {"a.jpg", "a-2.jpg"}
    assert unique_filename("a.jpg", lambda n: n in taken) == "a-3.jpg"

def test_final_relative_path():
    p = final_relative_path("burma-rd", date(2025, 12, 14), "2025-12-14-x.jpg")
    assert p == Path("burma-rd") / "2025-12" / "2025-12-14-x.jpg"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && .venv/Scripts/python.exe -m pytest tests/test_naming.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.naming'`.

- [ ] **Step 3: Write `backend/app/naming.py`**

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && .venv/Scripts/python.exe -m pytest tests/test_naming.py -q`
Expected: PASS (7 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/naming.py backend/tests/test_naming.py
git commit -m "feat: filename slug, build, collision, and path helpers"
```

---

## Task 2: Google Sheets — first-empty-row write + duplicate-and-clear

**Files:**
- Create: `backend/app/sheets.py`, `backend/tests/test_sheets.py`

**Interfaces:**
- Produces:
  - `HEADER: list[str]` = `["Date", "Amount", "Category", "Description", "Photo filename", "Entered at"]`
  - `class SheetsError(RuntimeError)`
  - `def tab_name_for_date(d: date) -> str` → `str(d.year)`
  - `def first_empty_data_row(worksheet) -> int` — first row (≥2) whose column-A cell is empty
  - `def get_or_create_year_worksheet(spreadsheet, year_title: str)` → worksheet; creates by duplicate-and-clear if missing; raises `SheetsError` if there is no year tab to copy
  - `def write_row(worksheet, row_index: int, row: list) -> None` — `USER_ENTERED` update of `A{r}:F{r}`
  - `class SheetsAppender` with `__init__(self, client)` and `def append_receipt(self, spreadsheet_id: str, receipt_date: date, row: list) -> None`
  - `def build_client(credentials_path: Path)` → authorized gspread client (not unit-tested)
- The gspread duck-type the code relies on (tests use fakes): a `client` has `open_by_key(id) -> spreadsheet`; a `spreadsheet` has `worksheets()`; a `worksheet` has `.title`, `col_values(col)`, `update(values, range_name, value_input_option=...)`, `batch_clear(ranges)`, `duplicate(new_sheet_name=...)`. Signatures match gspread 6.2 (verified: `update` takes values first then range_name; `batch_clear` clears values only).

- [ ] **Step 1: Write the failing test `backend/tests/test_sheets.py`**

```python
import copy
import re
from datetime import date

import pytest

from app.sheets import (
    HEADER, SheetsError, tab_name_for_date, first_empty_data_row,
    get_or_create_year_worksheet, write_row, SheetsAppender,
)


class FakeWorksheet:
    def __init__(self, title, rows=None):
        self.title = title
        self.cells: dict[int, list] = {}          # 1-indexed row -> list of cell values
        self.cleared: list[str] = []
        self._parent = None
        if rows:
            for idx, r in enumerate(rows, start=1):
                self.cells[idx] = list(r)

    def col_values(self, col):                     # gspread: values up to last non-empty, 1-indexed col
        if not self.cells:
            return []
        out = []
        for r in range(1, max(self.cells) + 1):
            row = self.cells.get(r, [])
            out.append(row[col - 1] if len(row) >= col else "")
        while out and (out[-1] is None or out[-1] == ""):
            out.pop()
        return out

    def update(self, values, range_name=None, value_input_option=None):
        m = re.match(r"[A-Z]+(\d+):[A-Z]+\d+", range_name)
        self.cells[int(m.group(1))] = list(values[0])

    def batch_clear(self, ranges):                 # values only; header (row 1) survives
        self.cleared.extend(ranges)
        for r in list(self.cells):
            if r >= 2:
                del self.cells[r]

    def duplicate(self, insert_sheet_index=None, new_sheet_id=None, new_sheet_name=None):
        return self._parent._register_duplicate(self, new_sheet_name)


class FakeSpreadsheet:
    def __init__(self, tabs):
        self._ws = dict(tabs)
        for ws in self._ws.values():
            ws._parent = self

    def worksheets(self):
        return list(self._ws.values())

    def _register_duplicate(self, template, new_name):
        ws = FakeWorksheet(new_name)
        ws.cells = copy.deepcopy(template.cells)
        ws._parent = self
        self._ws[new_name] = ws
        return ws


class FakeClient:
    def __init__(self, ss):
        self.ss = ss

    def open_by_key(self, _id):
        return self.ss


def _row(d="2025-12-14"):
    return [d, 42.5, "Utilities", "Gas", "2025-12-14-gas.jpg", "2026-01-02T09:00:00-07:00"]


def test_tab_name_uses_year():
    assert tab_name_for_date(date(2025, 12, 14)) == "2025"

def test_first_empty_row_on_header_only_tab_is_2():
    ws = FakeWorksheet("2025", rows=[HEADER])
    assert first_empty_data_row(ws) == 2

def test_first_empty_row_after_existing_data():
    ws = FakeWorksheet("2025", rows=[HEADER, _row("2025-01-01"), _row("2025-01-02")])
    assert first_empty_data_row(ws) == 4

def test_first_empty_row_finds_gap_in_date_column():
    ws = FakeWorksheet("2025", rows=[HEADER, _row("2025-01-01"),
                                     ["", "", "", "", "", ""], _row("2025-01-03")])
    assert first_empty_data_row(ws) == 3

def test_write_row_updates_A_to_F():
    ws = FakeWorksheet("2025", rows=[HEADER])
    write_row(ws, 2, _row())
    assert ws.cells[2] == _row()

def test_get_or_create_returns_existing_year_tab():
    existing = FakeWorksheet("2025", rows=[HEADER])
    ss = FakeSpreadsheet({"2025": existing})
    assert get_or_create_year_worksheet(ss, "2025") is existing

def test_get_or_create_duplicates_latest_and_clears_data():
    ss = FakeSpreadsheet({
        "2024": FakeWorksheet("2024", rows=[HEADER, _row("2024-05-01")]),
        "2025": FakeWorksheet("2025", rows=[HEADER, _row("2025-05-01")]),
    })
    new = get_or_create_year_worksheet(ss, "2026")
    assert new.title == "2026"
    assert new.cells[1] == HEADER            # header carried over from the duplicate
    assert list(new.cells) == [1]            # data rows cleared
    assert "A2:F" in new.cleared             # values-only clear preserves the dropdown

def test_get_or_create_raises_without_a_year_tab_to_copy():
    ss = FakeSpreadsheet({"Summary": FakeWorksheet("Summary", rows=[["stuff"]])})
    with pytest.raises(SheetsError):
        get_or_create_year_worksheet(ss, "2026")

def test_append_receipt_writes_first_empty_row():
    ws = FakeWorksheet("2025", rows=[HEADER, _row("2025-01-01")])
    appender = SheetsAppender(FakeClient(FakeSpreadsheet({"2025": ws})))
    appender.append_receipt("SID", date(2025, 12, 14), _row())
    assert ws.cells[3] == _row()             # written into row 3 (first empty)

def test_december_receipt_entered_in_january_uses_prior_year_tab():
    ws = FakeWorksheet("2025", rows=[HEADER])
    appender = SheetsAppender(FakeClient(FakeSpreadsheet({"2025": ws})))
    appender.append_receipt("SID", date(2025, 12, 31), _row("2025-12-31"))
    assert ws.cells[2][0] == "2025-12-31"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && .venv/Scripts/python.exe -m pytest tests/test_sheets.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.sheets'`.

- [ ] **Step 3: Write `backend/app/sheets.py`**

```python
from datetime import date
from pathlib import Path

from gspread.utils import ValueInputOption

HEADER: list[str] = ["Date", "Amount", "Category", "Description", "Photo filename", "Entered at"]


class SheetsError(RuntimeError):
    """Raised when the sheet cannot satisfy a write (e.g. no year tab to copy)."""


def tab_name_for_date(d: date) -> str:
    return str(d.year)


def first_empty_data_row(worksheet) -> int:
    """First row (>= 2) whose Date cell (column A) is empty. Row 1 is the header."""
    dates = worksheet.col_values(1)  # trimmed at the last non-empty cell
    for i in range(1, len(dates)):   # i == 1 -> row 2
        value = dates[i]
        if value is None or str(value).strip() == "":
            return i + 1
    return len(dates) + 1


def get_or_create_year_worksheet(spreadsheet, year_title: str):
    by_title = {ws.title: ws for ws in spreadsheet.worksheets()}
    if year_title in by_title:
        return by_title[year_title]
    year_tabs = sorted((t for t in by_title if len(t) == 4 and t.isdigit()), key=int)
    if not year_tabs:
        raise SheetsError(f"No existing year tab to duplicate for {year_title!r}")
    template = by_title[year_tabs[-1]]
    new_ws = template.duplicate(new_sheet_name=year_title)
    # Clear values only (not formatting/validation): keeps the header, the summary
    # table to the right, and the Category dropdown on the emptied cells.
    new_ws.batch_clear(["A2:F"])
    return new_ws


def write_row(worksheet, row_index: int, row: list) -> None:
    worksheet.update([row], f"A{row_index}:F{row_index}",
                     value_input_option=ValueInputOption.user_entered)


class SheetsAppender:
    def __init__(self, client):
        self._client = client

    def append_receipt(self, spreadsheet_id: str, receipt_date: date, row: list) -> None:
        spreadsheet = self._client.open_by_key(spreadsheet_id)
        worksheet = get_or_create_year_worksheet(spreadsheet, tab_name_for_date(receipt_date))
        write_row(worksheet, first_empty_data_row(worksheet), row)


def build_client(credentials_path: Path):
    import gspread
    from google.oauth2.service_account import Credentials

    # Sheets are shared explicitly with the service account, so only the
    # spreadsheets scope is needed (no Drive API).
    scopes = ["https://www.googleapis.com/auth/spreadsheets"]
    creds = Credentials.from_service_account_file(str(credentials_path), scopes=scopes)
    return gspread.authorize(creds)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && .venv/Scripts/python.exe -m pytest tests/test_sheets.py -q`
Expected: PASS (10 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/sheets.py backend/tests/test_sheets.py
git commit -m "feat: Sheets first-empty-row write and duplicate-and-clear year tabs"
```

---

## Task 3: Outbox storage — sidecar read/write + finalize move

**Files:**
- Modify: `backend/app/storage.py`
- Modify: `backend/tests/test_storage.py` (add cases)

**Interfaces:**
- Consumes: existing `save_pending`, `pending_photo_path` (Stage 1)
- Produces (added to `storage.py`):
  - `def write_sidecar(pending_root: Path, id: str, meta: dict) -> None` → writes `{id}.json`
  - `def read_sidecar(pending_root: Path, id: str) -> dict | None`
  - `def delete_sidecar(pending_root: Path, id: str) -> None`
  - `def finalize(pending_root: Path, photo_root: Path, id: str, rel_path: Path) -> Path` → moves `{id}.jpg` to `photo_root/rel_path`, returns the final path

- [ ] **Step 1: Add failing tests to `backend/tests/test_storage.py`**

Append (keep the existing Stage 1 tests):
```python
from pathlib import Path
from app.storage import (write_sidecar, read_sidecar, delete_sidecar, finalize,
                         save_pending, pending_photo_path)


def test_sidecar_roundtrip_and_delete(tmp_path: Path):
    write_sidecar(tmp_path, "id1", {"amount": 42.5, "category": "Travel"})
    assert read_sidecar(tmp_path, "id1")["amount"] == 42.5
    delete_sidecar(tmp_path, "id1")
    assert read_sidecar(tmp_path, "id1") is None


def test_delete_missing_sidecar_is_noop(tmp_path: Path):
    delete_sidecar(tmp_path, "nope")  # must not raise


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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && .venv/Scripts/python.exe -m pytest tests/test_storage.py -q`
Expected: FAIL — `ImportError: cannot import name 'write_sidecar' from 'app.storage'`.

- [ ] **Step 3: Extend `backend/app/storage.py`**

Add `import json` and `import shutil` to the top imports (the file already imports `secrets` and `from pathlib import Path`; keep one copy of each import). Then append:
```python
def _sidecar_path(pending_root: Path, id: str) -> Path:
    return Path(pending_root) / f"{id}.json"


def write_sidecar(pending_root: Path, id: str, meta: dict) -> None:
    root = Path(pending_root)
    root.mkdir(parents=True, exist_ok=True)
    _sidecar_path(root, id).write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && .venv/Scripts/python.exe -m pytest tests/test_storage.py -q`
Expected: PASS (all storage tests, old + new).

- [ ] **Step 5: Commit**

```bash
git add backend/app/storage.py backend/tests/test_storage.py
git commit -m "feat: outbox sidecar read/write/delete and finalize move"
```

---

## Task 4: Submit request/response models + validation

**Files:**
- Modify: `backend/app/models.py`
- Create: `backend/tests/test_models.py`

**Interfaces:**
- Consumes: `CATEGORIES` (existing)
- Produces:
  - `class SubmitRequest(BaseModel)`: `id: str`, `property: str`, `date: datetime.date`, `amount: float`, `category: str`, `description: str`; validators enforce amount > 0 rounded to 2 dp, category ∈ CATEGORIES, description non-empty (trimmed)
  - `class SubmitResponse(BaseModel)`: `ok: bool`, `filename: str`, `error: str | None = None`

**CRITICAL:** annotate the date field as `datetime.date` (the file already does `import datetime` for `ReceiptFields`). Do **not** write `from datetime import date` — it crashes on import under the dev box's Python 3.14.

- [ ] **Step 1: Write the failing test `backend/tests/test_models.py`**

```python
import pytest
from pydantic import ValidationError
from app.models import SubmitRequest


def _base(**over):
    data = {"id": "x", "property": "burma-rd", "date": "2025-12-14",
            "amount": 42.505, "category": "Utilities", "description": "  Gas  "}
    data.update(over)
    return data

def test_amount_rounded_to_two_decimals():
    assert SubmitRequest(**_base()).amount == 42.5

def test_description_trimmed():
    assert SubmitRequest(**_base()).description == "Gas"

def test_date_parses_to_date():
    import datetime
    assert SubmitRequest(**_base()).date == datetime.date(2025, 12, 14)

def test_rejects_empty_description():
    with pytest.raises(ValidationError):
        SubmitRequest(**_base(description="   "))

def test_rejects_non_positive_amount():
    with pytest.raises(ValidationError):
        SubmitRequest(**_base(amount=0))

def test_rejects_unknown_category():
    with pytest.raises(ValidationError):
        SubmitRequest(**_base(category="Snacks"))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && .venv/Scripts/python.exe -m pytest tests/test_models.py -q`
Expected: FAIL — `ImportError: cannot import name 'SubmitRequest'`.

- [ ] **Step 3: Append to `backend/app/models.py`**

The file already starts with `import datetime` and `from pydantic import BaseModel`. Add the validator import and the models:
```python
import re
from decimal import Decimal
from pydantic import field_validator
from app.categories import CATEGORIES


class SubmitRequest(BaseModel):
    id: str
    property: str
    date: datetime.date  # NOTE: datetime.date, not `from datetime import date` (Py 3.14 shadowing)
    amount: float
    category: str
    description: str

    @field_validator("id")
    @classmethod
    def _valid_id(cls, v: str) -> str:
        # ids are server-generated as secrets.token_hex(8) (16 lowercase hex).
        # Validate the shape so a client-supplied id can't traverse the outbox path.
        if not re.fullmatch(r"[0-9a-f]{16}", v):
            raise ValueError("invalid id")
        return v

    @field_validator("amount")
    @classmethod
    def _positive_two_dp(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("amount must be positive")
        # Round via Decimal(str(v)) so a float like 42.505 (stored slightly high)
        # rounds to 42.50, not 42.51 as plain round() would; wrap back to float so
        # the value stays JSON/gspread-serializable.
        return float(Decimal(str(v)).quantize(Decimal("0.01")))

    @field_validator("description")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("description is required")
        return v

    @field_validator("category")
    @classmethod
    def _known_category(cls, v: str) -> str:
        if v not in CATEGORIES:
            raise ValueError("unknown category")
        return v


class SubmitResponse(BaseModel):
    ok: bool
    filename: str
    error: str | None = None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && .venv/Scripts/python.exe -m pytest tests/test_models.py -q`
Expected: PASS (6 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/models.py backend/tests/test_models.py
git commit -m "feat: submit request validation and response model"
```

---

## Task 5: `/api/submit` endpoint (sidecar → Sheets write → finalize) + tzdata

**Files:**
- Modify: `backend/pyproject.toml` (add `tzdata`)
- Modify: `backend/app/deps.py` (add `get_appender`, `now_iso`)
- Create: `backend/app/api/submit.py`, `backend/tests/test_submit.py`
- Modify: `backend/app/main.py` (register the router)

**Interfaces:**
- Consumes: `SubmitRequest`/`SubmitResponse` (Task 4), `naming` (Task 1), `SheetsAppender`/`build_client` (Task 2), `storage` sidecar/finalize (Task 3)
- Produces:
  - `def get_appender() -> SheetsAppender` in `deps.py` (built lazily from credentials)
  - `def now_iso(tz: str) -> str` in `deps.py` — current time in the configured tz, ISO seconds
  - route `POST /api/submit`
- The route injects the appender via `Depends(get_appender)` so tests override it through `app.dependency_overrides`.

- [ ] **Step 1: Add `tzdata` to `backend/pyproject.toml`**

In the `dependencies = [...]` list, add the line (alongside the existing entries):
```toml
    "tzdata>=2024.1",
```
Rationale: `now_iso` uses `zoneinfo.ZoneInfo(settings.tz)`; the `python:3.12-slim` runtime image ships no OS tzdata, so without this dependency it raises `ZoneInfoNotFoundError` in the container. (Then reinstall so the dev venv matches: `cd backend && .venv/Scripts/python.exe -m pip install -e ".[dev]"`.)

- [ ] **Step 2: Add helpers to `backend/app/deps.py`**

Add these imports and functions (the file already has `from functools import lru_cache`, `from app.config import Settings`, and `get_settings`):
```python
from datetime import datetime
from zoneinfo import ZoneInfo
from app.sheets import SheetsAppender, build_client


@lru_cache
def get_appender() -> SheetsAppender:
    settings = get_settings()
    if settings.google_application_credentials is None:
        raise RuntimeError("GOOGLE_APPLICATION_CREDENTIALS is not configured")
    return SheetsAppender(build_client(settings.google_application_credentials))


def now_iso(tz: str) -> str:
    return datetime.now(ZoneInfo(tz)).isoformat(timespec="seconds")
```

- [ ] **Step 3: Write the failing test `backend/tests/test_submit.py`**

```python
import io, json
from PIL import Image
from fastapi.testclient import TestClient


class FakeAppender:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []
    def append_receipt(self, spreadsheet_id, receipt_date, row):
        if self.fail:
            raise RuntimeError("Sheets down")
        self.calls.append((spreadsheet_id, receipt_date, row))


def _setup(monkeypatch, tmp_path, appender):
    props = [{"key": "burma-rd", "name": "Burma Rd", "spreadsheet_id": "SID"}]
    monkeypatch.setenv("PHOTO_ROOT", str(tmp_path / "photos"))
    monkeypatch.setenv("PENDING_ROOT", str(tmp_path / "pending"))
    monkeypatch.setenv("PROPERTIES", json.dumps(props))
    from app.deps import get_settings, get_appender
    get_settings.cache_clear()
    from app.main import app
    app.dependency_overrides[get_appender] = lambda: appender
    return TestClient(app), tmp_path


def _capture(client) -> str:
    buf = io.BytesIO(); Image.new("RGB", (900, 700), (1, 2, 3)).save(buf, "JPEG"); buf.seek(0)
    r = client.post("/api/capture", data={"property": "burma-rd"},
                    files={"photo": ("r.jpg", buf, "image/jpeg")})
    return r.json()["id"]


def _payload(id):
    return {"id": id, "property": "burma-rd", "date": "2025-12-14",
            "amount": 42.5, "category": "Utilities", "description": "Gas bill"}


def test_submit_writes_row_and_finalizes(monkeypatch, tmp_path):
    appender = FakeAppender()
    client, root = _setup(monkeypatch, tmp_path, appender)
    id = _capture(client)
    r = client.post("/api/submit", json=_payload(id))
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["filename"] == "2025-12-14-gas-bill.jpg"
    _, _, row = appender.calls[0]
    assert row[1] == 42.5 and row[4] == "2025-12-14-gas-bill.jpg"
    final = root / "photos" / "burma-rd" / "2025-12" / "2025-12-14-gas-bill.jpg"
    assert final.exists()
    assert not (root / "pending" / f"{id}.jpg").exists()
    assert not (root / "pending" / f"{id}.json").exists()


def test_submit_failure_keeps_outbox(monkeypatch, tmp_path):
    appender = FakeAppender(fail=True)
    client, root = _setup(monkeypatch, tmp_path, appender)
    id = _capture(client)
    r = client.post("/api/submit", json=_payload(id))
    assert r.status_code == 502
    assert r.json()["ok"] is False
    assert (root / "pending" / f"{id}.jpg").exists()
    assert (root / "pending" / f"{id}.json").exists()


def test_submit_unknown_id_is_404(monkeypatch, tmp_path):
    client, _ = _setup(monkeypatch, tmp_path, FakeAppender())
    r = client.post("/api/submit", json=_payload("deadbeef"))
    assert r.status_code == 404


def test_submit_unknown_property_is_400(monkeypatch, tmp_path):
    client, _ = _setup(monkeypatch, tmp_path, FakeAppender())
    r = client.post("/api/submit", json={**_payload("x"), "property": "ghost"})
    assert r.status_code == 400
```

- [ ] **Step 4: Run test to verify it fails**

Run: `cd backend && .venv/Scripts/python.exe -m pytest tests/test_submit.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.api.submit'`.

- [ ] **Step 5: Write `backend/app/api/submit.py`**

```python
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.config import Settings
from app.deps import get_settings, get_appender, now_iso
from app.models import SubmitRequest, SubmitResponse
from app.naming import build_filename, unique_filename, final_relative_path
from app.sheets import SheetsAppender
from app.storage import pending_photo_path, write_sidecar, delete_sidecar, finalize

log = logging.getLogger("receipts.submit")
router = APIRouter()


@router.post("/api/submit", response_model=SubmitResponse)
async def submit(
    req: SubmitRequest,
    settings: Settings = Depends(get_settings),
    appender: SheetsAppender = Depends(get_appender),
):
    prop = settings.property_by_key(req.property)
    if prop is None:
        raise HTTPException(status_code=400, detail="Unknown property")
    if not pending_photo_path(settings.pending_root, req.id).exists():
        raise HTTPException(status_code=404, detail="No pending photo for this id")

    # Resolve a collision-free final filename against the destination folder.
    dest_dir = Path(settings.photo_root) / prop.key / f"{req.date:%Y-%m}"
    filename = unique_filename(
        build_filename(req.date, req.description),
        lambda n: (dest_dir / n).exists(),
    )
    rel = final_relative_path(prop.key, req.date, filename)

    entered_at = now_iso(settings.tz)
    row = [req.date.isoformat(), req.amount, req.category, req.description, filename, entered_at]

    # 1) Persist metadata to the outbox — the receipt is now fully captured on disk.
    await run_in_threadpool(write_sidecar, settings.pending_root, req.id, {
        "property": req.property, "date": req.date.isoformat(), "amount": req.amount,
        "category": req.category, "description": req.description,
        "filename": filename, "entered_at": entered_at,
    })

    # 2) Write the row (the risky op). Failure leaves the outbox pair intact.
    try:
        await run_in_threadpool(appender.append_receipt, prop.spreadsheet_id, req.date, row)
    except Exception as e:
        log.exception("Sheets write failed; leaving outbox pair for id=%s", req.id)
        return JSONResponse(
            status_code=502,
            content=SubmitResponse(ok=False, filename=filename, error=str(e)).model_dump(),
        )

    # 3) The row is now durably written, so the sidecar (which means "row not yet
    #    written") is stale — delete it FIRST so a future replay task can never
    #    re-append this receipt. Then move the photo. Both steps are non-fatal;
    #    the row is already safe.
    try:
        await run_in_threadpool(delete_sidecar, settings.pending_root, req.id)
    except Exception:
        log.exception("Row written but sidecar delete failed for id=%s", req.id)
    try:
        await run_in_threadpool(finalize, settings.pending_root, settings.photo_root, req.id, rel)
    except Exception:
        log.exception("Row written but photo move failed for id=%s; photo left orphaned in pending", req.id)

    return SubmitResponse(ok=True, filename=filename)
```

- [ ] **Step 6: Register the router in `backend/app/main.py`**

Change the API import and add the include (after the existing `include_router` calls):
```python
from app.api import capture, meta, submit
# ...
app.include_router(submit.router)
```

- [ ] **Step 7: Run the full backend suite**

Run: `cd backend && .venv/Scripts/python.exe -m pytest -q`
Expected: PASS (all backend tests).

- [ ] **Step 8: Commit**

```bash
git add backend/pyproject.toml backend/app/deps.py backend/app/api/submit.py backend/app/main.py backend/tests/test_submit.py
git commit -m "feat: submit endpoint with outbox, Sheets write, finalize; add tzdata"
```

---

## Task 6: Frontend — metadata form, submit, retry, double-submit guard

**Files:**
- Create: `frontend/src/form.ts`, `frontend/src/form.test.ts`
- Modify: `frontend/src/types.ts` (add `SubmitPayload`), `frontend/src/api.ts` (add `postSubmit`), `frontend/src/api.test.ts` (add tests), `frontend/src/main.ts` (form + submit flow)

**Interfaces:**
- Consumes: `POST /api/submit`, `config.categories` from `GET /api/config`
- Produces:
  - `interface SubmitPayload { id: string; property: string; date: string; amount: number; category: string; description: string }`
  - `function postSubmit(p: SubmitPayload): Promise<{ ok: boolean; filename: string; error?: string }>`
  - `function todayInEdmonton(now?: Date): string` (YYYY-MM-DD)
  - `function validateForm(input): { ok: true; payload: SubmitPayload } | { ok: false; message: string }`

- [ ] **Step 1: Write failing tests in `frontend/src/form.test.ts`**

```typescript
import { describe, it, expect } from "vitest";
import { validateForm } from "./form";

const base = { id: "x", property: "burma-rd", date: "2025-12-14",
  amount: "42.50", category: "Utilities", description: "Gas" };

describe("validateForm", () => {
  it("accepts valid input and parses amount to number", () => {
    const r = validateForm(base);
    expect(r.ok).toBe(true);
    if (r.ok) expect(r.payload.amount).toBe(42.5);
  });
  it("rejects empty description", () => {
    expect(validateForm({ ...base, description: "  " }).ok).toBe(false);
  });
  it("rejects non-positive or non-numeric amount", () => {
    expect(validateForm({ ...base, amount: "0" }).ok).toBe(false);
    expect(validateForm({ ...base, amount: "abc" }).ok).toBe(false);
  });
  it("rejects missing category", () => {
    expect(validateForm({ ...base, category: "" }).ok).toBe(false);
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npm test`
Expected: FAIL — cannot resolve `./form`.

- [ ] **Step 3: Add `SubmitPayload` to `frontend/src/types.ts`**

```typescript
export interface SubmitPayload {
  id: string; property: string; date: string;
  amount: number; category: string; description: string;
}
```

- [ ] **Step 4: Write `frontend/src/form.ts`**

```typescript
import type { SubmitPayload } from "./types";

export function todayInEdmonton(now: Date = new Date()): string {
  // en-CA yields YYYY-MM-DD; timeZone pins it to Mountain regardless of device tz.
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Edmonton", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(now);
}

interface FormInput {
  id: string; property: string; date: string;
  amount: string; category: string; description: string;
}

export type ValidateResult =
  | { ok: true; payload: SubmitPayload }
  | { ok: false; message: string };

export function validateForm(f: FormInput): ValidateResult {
  const description = f.description.trim();
  if (!description) return { ok: false, message: "Description is required." };
  if (!f.category) return { ok: false, message: "Pick a category." };
  const amount = Number(f.amount);
  if (!Number.isFinite(amount) || amount <= 0)
    return { ok: false, message: "Amount must be a positive number." };
  if (!f.date) return { ok: false, message: "Date is required." };
  return { ok: true, payload: {
    id: f.id, property: f.property, date: f.date,
    amount: Math.round(amount * 100) / 100, category: f.category, description,
  } };
}
```

- [ ] **Step 5: Add `postSubmit` to `frontend/src/api.ts`**

```typescript
import type { SubmitPayload } from "./types";

export interface SubmitResult { ok: boolean; filename: string; error?: string; }

export async function postSubmit(p: SubmitPayload): Promise<SubmitResult> {
  const res = await fetch("/api/submit", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(p),
  });
  const body = (await res.json().catch(() => ({}))) as Partial<SubmitResult>;
  if (!res.ok) {
    // A 502 from a Sheets outage still carries {ok:false, filename, error}.
    throw new Error(body.error ?? `Submit failed: ${res.status}`);
  }
  return body as SubmitResult;
}
```

- [ ] **Step 6: Add tests to `frontend/src/api.test.ts`**

```typescript
import { postSubmit } from "./api";

it("postSubmit posts JSON and returns result", async () => {
  vi.stubGlobal("fetch", vi.fn(async () =>
    new Response(JSON.stringify({ ok: true, filename: "f.jpg" }), { status: 200 })));
  const r = await postSubmit({ id: "x", property: "p", date: "2025-12-14",
    amount: 1, category: "Travel", description: "d" });
  expect(r.filename).toBe("f.jpg");
});

it("postSubmit throws on 502 with server error message", async () => {
  vi.stubGlobal("fetch", vi.fn(async () =>
    new Response(JSON.stringify({ ok: false, filename: "f.jpg", error: "Sheets down" }),
      { status: 502 })));
  await expect(postSubmit({ id: "x", property: "p", date: "2025-12-14",
    amount: 1, category: "Travel", description: "d" })).rejects.toThrow("Sheets down");
});
```

- [ ] **Step 7: Run tests to verify they pass**

Run: `cd frontend && npm test`
Expected: PASS (form tests + api tests, old + new).

- [ ] **Step 8: Extend `frontend/src/main.ts`** — route a successful capture into the metadata form

Add these imports at the top:
```typescript
import { validateForm, todayInEdmonton } from "./form";
import { postSubmit } from "./api";
import type { ReceiptFields } from "./types";
```
Add these functions:
```typescript
function labeled(text: string, control: HTMLElement): HTMLElement {
  return el("label", {}, el("span", { textContent: text }), control);
}

function renderForm(property: string, id: string, fields: ReceiptFields): void {
  clear(root);
  const date = el("input", { type: "date", value: fields.date ?? todayInEdmonton() });
  const amount = el("input", { type: "number", inputMode: "decimal", step: "0.01",
    placeholder: "Amount", value: fields.amount != null ? String(fields.amount) : "" });
  const category = el("select");
  category.append(el("option", { value: "", textContent: "Select category…" }));
  for (const c of config.categories)
    category.append(el("option", { value: c, textContent: c, selected: c === fields.category }));
  const description = el("input", { type: "text", placeholder: "Description",
    value: fields.description ?? "" });
  const msg = el("p", { className: "error" });
  const submitBtn = el("button", { textContent: "Save receipt" });

  submitBtn.onclick = async () => {
    const check = validateForm({ id, property, date: date.value, amount: amount.value,
      category: category.value, description: description.value });
    if (!check.ok) { msg.textContent = check.message; return; }
    submitBtn.disabled = true;                 // double-submit guard
    msg.textContent = "";
    try {
      const res = await postSubmit(check.payload);
      renderDone(property, res.filename);
    } catch (e) {
      msg.textContent = `${e}. Your entry is safe — press Save to retry.`;
      submitBtn.disabled = false;              // retry reuses the pending photo server-side
    }
  };

  root.append(el("h1", { textContent: "Receipt details" }),
    labeled("Date", date), labeled("Amount (CAD)", amount),
    labeled("Category", category), labeled("Description", description),
    msg, submitBtn);
}

function renderDone(property: string, filename: string): void {
  clear(root);
  root.append(el("h1", { textContent: "Saved ✓" }),
    el("p", { textContent: `Recorded ${filename}.` }),
    el("button", { textContent: "Add another", onclick: () => renderCapture(property) }));
}
```
Then change the success branch of `upload()` so that instead of rendering the old Stage-1 "Saved" screen it calls:
```typescript
    renderForm(property, res.id, res.fields);
```

- [ ] **Step 9: Verify the strict type-check build**

Run: `cd frontend && npm run build`
Expected: `tsc` passes (strict, no errors) and `dist/` is produced.

- [ ] **Step 10: Manual end-to-end** (requires a real service-account key + the two test sheets shared to it — see Task 7 / README)

Set `GOOGLE_APPLICATION_CREDENTIALS` to a local `backend/service-account.json`, run the backend and `npm run dev`, then: capture → fill the form → **Save** → confirm a row lands in the first empty Date row of the correct year tab and the photo moved from `pending/` into `photos/<property>/<YYYY-MM>/`. Then point one property's `spreadsheet_id` at an unshared sheet and confirm Save shows an error and the `.jpg`+`.json` pair remain in `pending/`.

- [ ] **Step 11: Commit**

```bash
git add frontend/src
git commit -m "feat: metadata form, submit with retry and double-submit guard"
```

---

## Task 7: README — Google Cloud, sheet sharing, Nginx, env reference, outbox recovery

**Files:**
- Modify: `README.md`

**Interfaces:** none (documentation).

- [ ] **Step 1: Append the operational sections to `README.md`**

````markdown
## Google Cloud setup (Google Sheets access)

1. Create a Google Cloud project and enable the **Google Sheets API**. (Drive API
   is not needed — each spreadsheet is shared explicitly with the service account.)
2. Create a **service account**; under *Keys*, add a **JSON key** and download it.
   This file is your `service-account.json`.
3. Copy the service account's email (`...@<project>.iam.gserviceaccount.com`).
4. For **each** property spreadsheet, click **Share** and grant that email
   **Editor**. The app only sees spreadsheets shared with it.
5. Put each spreadsheet's ID (the long token in its URL, between `/d/` and `/edit`)
   into `PROPERTIES`.

### Where the key file goes

- **Local development (Windows):** save it as `backend/service-account.json` and
  set `GOOGLE_APPLICATION_CREDENTIALS` to that path when running uvicorn locally.
  (`service-account*.json` is gitignored at any path.)
- **Docker / Unraid:** place it at
  `/mnt/user/appdata/receipts/service-account.json`; `docker-compose.yml` mounts
  it read-only to `/secrets/service-account.json`, matching `.env`.

### How year tabs and rows are written

Each spreadsheet has one tab per calendar year (tab title = the year), with the
header in row 1 (`Date | Amount | Category | Description | Photo filename | Entered at`)
and a summary table to the right of the data. The app **writes into the first
empty Date row** of the year tab — it never inserts rows, so the summary table is
never shifted. If a receipt's year has no tab yet, the app duplicates the latest
existing year tab (keeping its header and summary formulas) and clears the copy's
data values. The **Category** column has a dropdown; its allowed values must match
the app's category labels exactly, or written cells show a validation warning.

## Nginx location block (HTTPS terminated upstream)

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    client_max_body_size 25m;   # allow full-size phone photos
}
```

## Environment variable reference

| Variable | Required | Description |
|----------|----------|-------------|
| `PHOTO_ROOT` | yes | Final photo store (persistent bind mount). |
| `PENDING_ROOT` | yes | Durable outbox; **same volume** as `PHOTO_ROOT`. |
| `TZ` | no (default `America/Edmonton`) | Timezone for "today" and `Entered at`. |
| `GOOGLE_APPLICATION_CREDENTIALS` | yes (Stage 2+) | Path to the mounted service-account JSON. |
| `PROPERTIES` | yes | JSON array of `{key, name, spreadsheet_id}`. |
| `VLM_ENABLED` | no (default `false`) | Turn AI extraction on/off (Stage 3). |
| `VLM_ENDPOINT` | if enabled | OpenAI-compatible base URL. |
| `VLM_MODEL` | if enabled | Model name. |
| `VLM_API_KEY` | no | Blank for open Lemonade; set for cloud/secured endpoints. |
| `VLM_TIMEOUT` | no (default `5`) | Seconds before extraction gives up (empty form). |

## Recovering a failed submit (outbox)

If Google Sheets is unreachable, the photo **and** the entered data stay on disk
as a `{id}.jpg` + `{id}.json` pair under `PENDING_ROOT`. Nothing is lost. Press
**Save** again to retry, or re-enter later. (A future task can automate replaying
the outbox once Sheets is reachable.)
````

- [ ] **Step 2: Commit**

```bash
git add README.md
git commit -m "docs: Google Cloud, sheet sharing, year-tab behavior, Nginx, env, outbox recovery"
```

---

> ### 🚦 STAGE 2 GATE
> Deliverable: a full capture → review → submit cycle that writes the correct row into the first empty Date row of the property's year tab (creating the tab by duplicate-and-clear when missing) and finalizes the photo, with the durable outbox and retry on failure. **Get sign-off before starting Stage 3.**

---

## Self-review notes (plan author)

**Spec + addendum coverage:**
- Short category labels — already committed; referenced in "Already done" and used unchanged (Task 4 validation, Task 6 dropdown from `/api/config`).
- Sheet layout (header row 1, cols A–F, summary right of F+gap) — encoded in Task 2 (`first_empty_data_row`, `write_row` A:F) and documented in Task 7.
- First-empty-Date-row write, never append/insert — Task 2 `first_empty_data_row` + `write_row`; tested incl. gap-in-Date case.
- `USER_ENTERED` values — Task 2 `write_row`.
- Duplicate-latest-and-clear for a missing year tab, values-only clear preserving the dropdown — Task 2 `get_or_create_year_worksheet`; tested incl. the no-year-tab error path.
- Category dropdown exact-match requirement — Global Constraints + README (Task 7).
- Spreadsheets-only scope (no Drive API) — Task 2 `build_client`; README (Task 7).
- Submit flow ordering (sidecar → write → finalize; failure leaves outbox) — Task 5; tested (success, 502-keeps-outbox, 404, 400).
- Filename slug/collision/path from receipt date — Task 1.
- TZ Edmonton for `Entered at` / "today" — Task 5 `now_iso`, Task 6 `todayInEdmonton`.
- Service-account never committed; local vs Docker placement — README (Task 7); gitignore verified during brainstorming.

**Bug fixes vs the original 2026-07-13 plan (carried in deliberately):**
- `SubmitRequest.date` uses `datetime.date`, not `from datetime import date` (Python 3.14 shadowing crash) — Task 4, flagged CRITICAL.
- `tzdata` added to `pyproject.toml` before `ZoneInfo` is used in the container — Task 5 Step 1.
- gspread 6.2 `update(values, range_name, ...)` argument order (values first) — Task 2 `write_row`.

**Type consistency:** `SheetsAppender.append_receipt(spreadsheet_id, receipt_date, row)` identical in Task 2 and consumed in Task 5; `build_filename`/`unique_filename`/`final_relative_path` signatures identical in Task 1 and used in Task 5; frontend `SubmitPayload` shared across `types.ts`/`form.ts`/`api.ts` (Task 6).
