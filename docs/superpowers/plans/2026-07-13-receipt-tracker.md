# Receipt Tracker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A personal, capture-only PWA that photographs rental-property receipts, stores them on disk, and appends a row to the correct per-property Google Sheet.

**Architecture:** One FastAPI container serves the built Vite/TypeScript frontend as static files (no CORS) and exposes a small `/api`. No database — the filesystem and Google Sheets are the source of truth. Each receipt is two requests: `POST /api/capture` durably saves the downscaled photo (and later runs a VLM), then `POST /api/submit` appends the Sheet row and finalizes the photo. A durable on-disk outbox guarantees photos and typed metadata survive a Sheets outage.

**Tech Stack:** Python 3.12 · FastAPI · Pydantic v2 / pydantic-settings · Pillow (+ pillow-heif) · gspread + google-auth · httpx · pytest / pytest-asyncio. Frontend: TypeScript (strict) · Vite · vitest · vanilla PWA. Docker + docker-compose.

**Source spec:** `docs/superpowers/specs/2026-07-13-receipt-tracker-design.md`

## Global Constraints

Every task's requirements implicitly include this section. Values are copied verbatim from the spec.

- **Small and readable beats clever.** One person should understand the whole codebase in an evening. No database.
- **Python:** type hints + Pydantic models throughout. **Frontend:** strict TypeScript.
- **Photos are never auto-deleted.** `PENDING_ROOT` must be on the same persistent bind-mounted volume as `PHOTO_ROOT`.
- **Write ordering on submit:** write metadata sidecar → append Sheet row → on success move photo to final + delete sidecar; on append failure leave the `.jpg`+`.json` pair in the outbox.
- **Amount:** single CAD total, positive number, two decimals. No currency or tax column.
- **Description:** required, non-empty (it is the filename slug and traceability handle).
- **Timezone:** `America/Edmonton` default (`TZ`), used for "today" and `Entered at`.
- **Images:** honor EXIF orientation, strip EXIF, downscale longest edge to ~2000px, re-encode JPEG quality ~85.
- **Filename:** `{YYYY-MM-DD}-{slug}.jpg` from the **receipt date**; slug lowercased, ASCII-folded, hyphenated, ≤40 chars; collisions get `-2`, `-3`, … suffixes.
- **Sheet:** one spreadsheet per property, one tab per calendar year chosen by **receipt date**, created with a header row if missing. Columns exactly: `Date | Amount | Category | Description | Photo filename | Entered at`. Property is implicit per-spreadsheet (no property column).
- **Categories:** the fixed 13-item list (Task 1), used unchanged everywhere.
- **VLM:** one configurable OpenAI-compatible provider (`VLM_ENABLED`, `VLM_ENDPOINT`, `VLM_MODEL`, `VLM_API_KEY`, `VLM_TIMEOUT`). Strict-JSON output; timeout/error → empty fields; never blocks or is required.
- **Service-account JSON** is mounted, never committed or baked into the image.
- **Service worker** caches the app shell for installability but **never** caches `/api`.
- **Config-driven properties list** — never hardcode two.

## File Structure

```
ReceiptTracker/
├── backend/
│   ├── pyproject.toml
│   └── app/
│   │   ├── __init__.py
│   │   ├── config.py          # Settings + Property (pydantic-settings)
│   │   ├── categories.py      # CATEGORIES: the fixed 13-item list
│   │   ├── models.py          # ReceiptFields, CaptureResponse, SubmitRequest/Response
│   │   ├── images.py          # process_image()
│   │   ├── naming.py          # slugify, build_filename, unique_filename, final_relative_path
│   │   ├── storage.py         # pending save, sidecar r/w/delete, finalize (move)
│   │   ├── sheets.py          # tab_name_for_date, get_or_create_worksheet, SheetsAppender
│   │   ├── extraction.py      # ReceiptFields parsing + OpenAICompatExtractor (Stage 3)
│   │   ├── deps.py            # settings singleton, client construction, threadpool helpers
│   │   ├── main.py            # FastAPI app, routers, static mount
│   │   └── api/
│   │       ├── __init__.py
│   │       ├── capture.py     # POST /api/capture
│   │       ├── submit.py      # POST /api/submit
│   │       └── meta.py        # GET /api/config, GET /health
│   └── tests/                 # pytest, mirrors app/
├── frontend/
│   ├── package.json · tsconfig.json · vite.config.ts
│   ├── index.html
│   ├── public/ (manifest.webmanifest, sw.js, icons/)
│   └── src/ (main.ts, api.ts, types.ts, ui.ts, state.ts, style.css)
├── Dockerfile · docker-compose.yml · .dockerignore · .env.example · .gitignore
└── README.md
```

---

# STAGE 1 — Capture & store

Ships a runnable, installable PWA that captures a photo, previews/retakes it client-side, uploads it, and lands a correctly oriented, downscaled JPEG in the durable pending directory. No Sheets, no submit yet.

## Task 1: Backend scaffold, settings, categories

**Files:**
- Create: `backend/pyproject.toml`, `backend/app/__init__.py`, `backend/app/config.py`, `backend/app/categories.py`
- Create: `backend/tests/__init__.py`, `backend/tests/test_config.py`, `backend/tests/test_categories.py`
- Create: `.gitignore`

**Interfaces:**
- Produces:
  - `class Property(BaseModel)` with `key: str`, `name: str`, `spreadsheet_id: str`
  - `class Settings(BaseSettings)` with `photo_root: Path`, `pending_root: Path`, `tz: str = "America/Edmonton"`, `google_application_credentials: Path | None = None`, `properties: list[Property] = []`, `vlm_enabled: bool = False`, `vlm_endpoint: str | None = None`, `vlm_model: str | None = None`, `vlm_api_key: str | None = None`, `vlm_timeout: float = 5.0`; method `property_by_key(key: str) -> Property | None`
  - `CATEGORIES: list[str]` (13 items, exact strings)

- [ ] **Step 1: Write `backend/pyproject.toml`**

```toml
[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[project]
name = "receipt-tracker"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "fastapi>=0.111",
    "uvicorn[standard]>=0.30",
    "pydantic>=2.7",
    "pydantic-settings>=2.3",
    "python-multipart>=0.0.9",
    "pillow>=10.3",
    "pillow-heif>=0.16",
    "gspread>=6.1",
    "google-auth>=2.30",
    "httpx>=0.27",
]

[project.optional-dependencies]
dev = ["pytest>=8.2", "pytest-asyncio>=0.23"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
pythonpath = ["."]
testpaths = ["tests"]

[tool.setuptools.packages.find]
include = ["app*"]
```

- [ ] **Step 2: Write `.gitignore`**

```gitignore
__pycache__/
*.pyc
.venv/
venv/
.pytest_cache/
node_modules/
dist/
.env
*.local
# never commit secrets or data
service-account*.json
credentials*.json
/data/
```

- [ ] **Step 3: Write the failing tests**

`backend/tests/test_categories.py`:
```python
from app.categories import CATEGORIES

def test_categories_has_thirteen_items():
    assert len(CATEGORIES) == 13

def test_categories_exact_first_and_last():
    assert CATEGORIES[0] == "Advertising"
    assert CATEGORIES[-1] == "Capital expense (CCA)"

def test_categories_contains_repairs():
    assert "Repairs and maintenance" in CATEGORIES
```

`backend/tests/test_config.py`:
```python
import json
from pathlib import Path
from app.config import Settings

def _env(monkeypatch, **kw):
    for k, v in kw.items():
        monkeypatch.setenv(k, v)

def test_properties_parsed_from_json_env(monkeypatch):
    props = [{"key": "house-a", "name": "House A", "spreadsheet_id": "SID1"}]
    _env(monkeypatch, PHOTO_ROOT="/data/photos", PENDING_ROOT="/data/pending",
         PROPERTIES=json.dumps(props))
    s = Settings()
    assert len(s.properties) == 1
    assert s.properties[0].name == "House A"
    assert s.property_by_key("house-a").spreadsheet_id == "SID1"

def test_defaults(monkeypatch):
    _env(monkeypatch, PHOTO_ROOT="/data/photos", PENDING_ROOT="/data/pending",
         PROPERTIES="[]")
    s = Settings()
    assert s.tz == "America/Edmonton"
    assert s.vlm_enabled is False
    assert s.property_by_key("nope") is None
    assert isinstance(s.photo_root, Path)
```

- [ ] **Step 4: Run tests to verify they fail**

Run: `cd backend && python -m pytest -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.categories'` / `app.config`.

- [ ] **Step 5: Write `backend/app/__init__.py`** (empty file) **and `backend/app/categories.py`**

```python
CATEGORIES: list[str] = [
    "Advertising",
    "Insurance",
    "Interest and bank charges",
    "Office expenses",
    "Professional fees (legal and accounting)",
    "Management and administration fees",
    "Repairs and maintenance",
    "Property taxes",
    "Travel",
    "Utilities",
    "Motor vehicle expenses",
    "Other expenses",
    "Capital expense (CCA)",
]
```

- [ ] **Step 6: Write `backend/app/config.py`**

```python
from pathlib import Path
from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict


class Property(BaseModel):
    key: str
    name: str
    spreadsheet_id: str


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    photo_root: Path
    pending_root: Path
    tz: str = "America/Edmonton"
    google_application_credentials: Path | None = None
    properties: list[Property] = []

    vlm_enabled: bool = False
    vlm_endpoint: str | None = None
    vlm_model: str | None = None
    vlm_api_key: str | None = None
    vlm_timeout: float = 5.0

    def property_by_key(self, key: str) -> Property | None:
        return next((p for p in self.properties if p.key == key), None)
```

Note: pydantic-settings JSON-decodes complex fields (`list[Property]`) from the `PROPERTIES` env var automatically.

- [ ] **Step 7: Run tests to verify they pass**

Run: `cd backend && python -m pytest -q`
Expected: PASS (5 tests).

- [ ] **Step 8: Commit**

```bash
git add backend/pyproject.toml backend/app backend/tests .gitignore
git commit -m "feat: backend scaffold with settings and category list"
```

## Task 2: Image processing

**Files:**
- Create: `backend/app/images.py`, `backend/tests/test_images.py`

**Interfaces:**
- Produces: `def process_image(data: bytes, max_edge: int = 2000, quality: int = 85) -> bytes` — returns EXIF-oriented, EXIF-stripped, downscaled JPEG bytes.

- [ ] **Step 1: Write the failing test**

```python
import io
from PIL import Image
from app.images import process_image


def _jpeg_bytes(w: int, h: int, orientation: int | None = None) -> bytes:
    img = Image.new("RGB", (w, h), (120, 180, 60))
    buf = io.BytesIO()
    if orientation is not None:
        exif = img.getexif()
        exif[0x0112] = orientation  # Orientation tag
        img.save(buf, format="JPEG", exif=exif)
    else:
        img.save(buf, format="JPEG")
    return buf.getvalue()


def test_downscales_longest_edge():
    out = process_image(_jpeg_bytes(3000, 1000), max_edge=2000)
    img = Image.open(io.BytesIO(out))
    assert max(img.size) == 2000
    assert img.format == "JPEG"


def test_small_image_not_upscaled():
    out = process_image(_jpeg_bytes(800, 600), max_edge=2000)
    img = Image.open(io.BytesIO(out))
    assert img.size == (800, 600)


def test_applies_exif_orientation_and_strips_it():
    # orientation 6 = rotate 90 CW on display -> a 100x200 becomes 200x100
    out = process_image(_jpeg_bytes(100, 200, orientation=6))
    img = Image.open(io.BytesIO(out))
    assert img.size == (200, 100)
    assert img.getexif().get(0x0112) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_images.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.images'`.

- [ ] **Step 3: Write `backend/app/images.py`**

```python
import io
from PIL import Image, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except Exception:  # pragma: no cover - HEIC support is best-effort
    pass


def process_image(data: bytes, max_edge: int = 2000, quality: int = 85) -> bytes:
    """Return an EXIF-oriented, metadata-stripped, downscaled JPEG."""
    with Image.open(io.BytesIO(data)) as img:
        img = ImageOps.exif_transpose(img)  # bake orientation into pixels
        img = img.convert("RGB")            # drop alpha/mode quirks, strips EXIF on save
        longest = max(img.size)
        if longest > max_edge:
            scale = max_edge / longest
            new_size = (round(img.width * scale), round(img.height * scale))
            img = img.resize(new_size, Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=quality)
        return out.getvalue()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/test_images.py -q`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/images.py backend/tests/test_images.py
git commit -m "feat: server-side image orientation, downscale, re-encode"
```

## Task 3: Pending storage (save + path helpers)

**Files:**
- Create: `backend/app/storage.py`, `backend/tests/test_storage.py`

**Interfaces:**
- Produces:
  - `def save_pending(pending_root: Path, image_bytes: bytes) -> str` — writes `{id}.jpg`, returns the hex `id`
  - `def pending_photo_path(pending_root: Path, id: str) -> Path`

- [ ] **Step 1: Write the failing test**

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_storage.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.storage'`.

- [ ] **Step 3: Write `backend/app/storage.py`**

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/test_storage.py -q`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/storage.py backend/tests/test_storage.py
git commit -m "feat: durable pending photo storage"
```

## Task 4: FastAPI app, /api/capture, /api/config, /health, static mount

**Files:**
- Create: `backend/app/models.py`, `backend/app/deps.py`, `backend/app/main.py`
- Create: `backend/app/api/__init__.py`, `backend/app/api/capture.py`, `backend/app/api/meta.py`
- Create: `backend/tests/test_capture.py`, `backend/tests/test_meta.py`

**Interfaces:**
- Consumes: `process_image` (Task 2), `save_pending` (Task 3), `Settings`/`CATEGORIES` (Task 1)
- Produces:
  - `class ReceiptFields(BaseModel)`: `date: date | None = None`, `amount: float | None = None`, `category: str | None = None`, `description: str | None = None`
  - `class CaptureResponse(BaseModel)`: `id: str`, `fields: ReceiptFields`
  - `def get_settings() -> Settings` (cached) in `deps.py`
  - `app` (FastAPI) in `main.py`; routes `POST /api/capture`, `GET /api/config`, `GET /health`

- [ ] **Step 1: Write `backend/app/models.py`**

```python
from datetime import date
from pydantic import BaseModel


class ReceiptFields(BaseModel):
    date: date | None = None
    amount: float | None = None
    category: str | None = None
    description: str | None = None


class CaptureResponse(BaseModel):
    id: str
    fields: ReceiptFields
```

- [ ] **Step 2: Write `backend/app/deps.py`**

```python
from functools import lru_cache
from app.config import Settings


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

- [ ] **Step 3: Write the failing tests**

`backend/tests/test_meta.py`:
```python
import json
from fastapi.testclient import TestClient


def _client(monkeypatch, tmp_path):
    props = [{"key": "house-a", "name": "House A", "spreadsheet_id": "SID"}]
    monkeypatch.setenv("PHOTO_ROOT", str(tmp_path / "photos"))
    monkeypatch.setenv("PENDING_ROOT", str(tmp_path / "pending"))
    monkeypatch.setenv("PROPERTIES", json.dumps(props))
    from app.deps import get_settings
    get_settings.cache_clear()
    from app.main import app
    return TestClient(app)


def test_health(monkeypatch, tmp_path):
    r = _client(monkeypatch, tmp_path).get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_config_lists_properties_and_categories(monkeypatch, tmp_path):
    r = _client(monkeypatch, tmp_path).get("/api/config")
    body = r.json()
    assert body["properties"] == [{"key": "house-a", "name": "House A"}]
    assert len(body["categories"]) == 13
```

Note the config response omits `spreadsheet_id` — the frontend never needs it.

`backend/tests/test_capture.py`:
```python
import io, json
from PIL import Image
from fastapi.testclient import TestClient


def _client(monkeypatch, tmp_path):
    props = [{"key": "house-a", "name": "House A", "spreadsheet_id": "SID"}]
    monkeypatch.setenv("PHOTO_ROOT", str(tmp_path / "photos"))
    monkeypatch.setenv("PENDING_ROOT", str(tmp_path / "pending"))
    monkeypatch.setenv("PROPERTIES", json.dumps(props))
    from app.deps import get_settings
    get_settings.cache_clear()
    from app.main import app
    return TestClient(app), tmp_path / "pending"


def _upload():
    buf = io.BytesIO()
    Image.new("RGB", (2500, 1200), (10, 20, 30)).save(buf, format="JPEG")
    buf.seek(0)
    return buf


def test_capture_saves_photo_and_returns_empty_fields(monkeypatch, tmp_path):
    client, pending = _client(monkeypatch, tmp_path)
    r = client.post("/api/capture",
                    data={"property": "house-a"},
                    files={"photo": ("r.jpg", _upload(), "image/jpeg")})
    assert r.status_code == 200
    body = r.json()
    assert body["id"]
    assert body["fields"] == {"date": None, "amount": None,
                              "category": None, "description": None}
    saved = pending / f"{body['id']}.jpg"
    assert saved.exists()
    from PIL import Image as I
    assert max(I.open(saved).size) == 2000  # downscaled


def test_capture_rejects_unknown_property(monkeypatch, tmp_path):
    client, _ = _client(monkeypatch, tmp_path)
    r = client.post("/api/capture",
                    data={"property": "ghost"},
                    files={"photo": ("r.jpg", _upload(), "image/jpeg")})
    assert r.status_code == 400
```

- [ ] **Step 4: Run tests to verify they fail**

Run: `cd backend && python -m pytest tests/test_meta.py tests/test_capture.py -q`
Expected: FAIL — `app.main` / `app.api` not importable.

- [ ] **Step 5: Write `backend/app/api/__init__.py`** (empty) **and `backend/app/api/meta.py`**

```python
from fastapi import APIRouter, Depends
from app.categories import CATEGORIES
from app.config import Settings
from app.deps import get_settings

router = APIRouter()


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/api/config")
def config(settings: Settings = Depends(get_settings)) -> dict:
    return {
        "properties": [{"key": p.key, "name": p.name} for p in settings.properties],
        "categories": CATEGORIES,
    }
```

- [ ] **Step 6: Write `backend/app/api/capture.py`**

```python
from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from app.config import Settings
from app.deps import get_settings
from app.images import process_image
from app.models import CaptureResponse, ReceiptFields
from app.storage import save_pending

router = APIRouter()


@router.post("/api/capture", response_model=CaptureResponse)
async def capture(
    photo: UploadFile,
    property: str = Form(...),
    settings: Settings = Depends(get_settings),
) -> CaptureResponse:
    if settings.property_by_key(property) is None:
        raise HTTPException(status_code=400, detail="Unknown property")
    raw = await photo.read()
    try:
        processed = await run_in_threadpool(process_image, raw)
    except Exception:
        raise HTTPException(status_code=400, detail="Unreadable image")
    id = await run_in_threadpool(save_pending, settings.pending_root, processed)
    # Stage 3 will populate fields via the VLM; empty for now.
    return CaptureResponse(id=id, fields=ReceiptFields())
```

- [ ] **Step 7: Write `backend/app/main.py`**

```python
from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import capture, meta

app = FastAPI(title="Receipt Tracker")
app.include_router(meta.router)
app.include_router(capture.router)

# Serve the built frontend (mounted last so /api and /health win).
_frontend = Path(__file__).resolve().parent.parent / "static"
if _frontend.is_dir():
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="static")
```

- [ ] **Step 8: Run tests to verify they pass**

Run: `cd backend && python -m pytest -q`
Expected: PASS (all tasks so far).

- [ ] **Step 9: Commit**

```bash
git add backend/app/models.py backend/app/deps.py backend/app/main.py backend/app/api backend/tests/test_capture.py backend/tests/test_meta.py
git commit -m "feat: FastAPI app with capture, config, and health endpoints"
```

## Task 5: Frontend scaffold + PWA + Stage-1 capture flow

**Files:**
- Create: `frontend/package.json`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, `frontend/index.html`
- Create: `frontend/src/types.ts`, `frontend/src/api.ts`, `frontend/src/state.ts`, `frontend/src/ui.ts`, `frontend/src/main.ts`, `frontend/src/style.css`
- Create: `frontend/public/manifest.webmanifest`, `frontend/public/sw.js`, `frontend/public/icons/icon-192.png`, `frontend/public/icons/icon-512.png`
- Create: `frontend/src/api.test.ts`

**Interfaces:**
- Consumes: `POST /api/capture`, `GET /api/config` (Task 4)
- Produces (in `types.ts`): `interface Property { key: string; name: string }`, `interface ReceiptFields { date: string | null; amount: number | null; category: string | null; description: string | null }`, `interface CaptureResponse { id: string; fields: ReceiptFields }`, `interface AppConfig { properties: Property[]; categories: string[] }`

- [ ] **Step 1: Write `frontend/package.json`**

```json
{
  "name": "receipt-tracker-frontend",
  "private": true,
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc && vite build",
    "preview": "vite preview",
    "test": "vitest run"
  },
  "devDependencies": {
    "typescript": "^5.5.0",
    "vite": "^5.3.0",
    "vitest": "^2.0.0"
  }
}
```

- [ ] **Step 2: Write `frontend/tsconfig.json`** (strict)

```json
{
  "compilerOptions": {
    "target": "ES2022",
    "module": "ESNext",
    "moduleResolution": "bundler",
    "strict": true,
    "noUncheckedIndexedAccess": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "types": ["vite/client"],
    "lib": ["ES2022", "DOM", "DOM.Iterable"]
  },
  "include": ["src"]
}
```

- [ ] **Step 3: Write `frontend/vite.config.ts`** (dev proxy to backend so `/api` works in `vite dev`)

```typescript
import { defineConfig } from "vite";

export default defineConfig({
  server: {
    proxy: {
      "/api": "http://localhost:8000",
      "/health": "http://localhost:8000",
    },
  },
  build: { outDir: "dist" },
});
```

- [ ] **Step 4: Write `frontend/src/types.ts`**

```typescript
export interface Property { key: string; name: string; }
export interface ReceiptFields {
  date: string | null;
  amount: number | null;
  category: string | null;
  description: string | null;
}
export interface CaptureResponse { id: string; fields: ReceiptFields; }
export interface AppConfig { properties: Property[]; categories: string[]; }
```

- [ ] **Step 5: Write the failing test `frontend/src/api.test.ts`**

```typescript
import { describe, it, expect, vi, beforeEach } from "vitest";
import { getConfig, postCapture } from "./api";

beforeEach(() => vi.restoreAllMocks());

describe("api", () => {
  it("getConfig fetches /api/config", async () => {
    const body = { properties: [{ key: "a", name: "A" }], categories: ["X"] };
    vi.stubGlobal("fetch", vi.fn(async () =>
      new Response(JSON.stringify(body), { status: 200 })));
    const cfg = await getConfig();
    expect(cfg.properties[0].name).toBe("A");
  });

  it("postCapture posts multipart and returns the id", async () => {
    const spy = vi.fn(async () =>
      new Response(JSON.stringify({ id: "abc", fields: {
        date: null, amount: null, category: null, description: null } }),
        { status: 200 }));
    vi.stubGlobal("fetch", spy);
    const res = await postCapture(new File(["x"], "r.jpg"), "house-a");
    expect(res.id).toBe("abc");
    const [, init] = spy.mock.calls[0];
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
  });

  it("postCapture throws on non-ok", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("no", { status: 400 })));
    await expect(postCapture(new File(["x"], "r.jpg"), "ghost")).rejects.toThrow();
  });
});
```

- [ ] **Step 6: Run test to verify it fails**

Run: `cd frontend && npm install && npm test`
Expected: FAIL — cannot resolve `./api`.

- [ ] **Step 7: Write `frontend/src/api.ts`**

```typescript
import type { AppConfig, CaptureResponse } from "./types";

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) throw new Error(`Request failed: ${res.status}`);
  return (await res.json()) as T;
}

export async function getConfig(): Promise<AppConfig> {
  return jsonOrThrow<AppConfig>(await fetch("/api/config"));
}

export async function postCapture(photo: File, property: string): Promise<CaptureResponse> {
  const form = new FormData();
  form.append("photo", photo);
  form.append("property", property);
  return jsonOrThrow<CaptureResponse>(
    await fetch("/api/capture", { method: "POST", body: form }));
}
```

- [ ] **Step 8: Run test to verify it passes**

Run: `cd frontend && npm test`
Expected: PASS (3 tests).

- [ ] **Step 9: Write `frontend/src/state.ts`** (simple screen state; the metadata form arrives in Stage 2)

```typescript
export type Screen =
  | { name: "pick-property" }
  | { name: "capture"; property: string }
  | { name: "uploading"; property: string }
  | { name: "done"; property: string; filename: string }
  | { name: "error"; property: string; message: string };
```

- [ ] **Step 10: Write `frontend/index.html`, `frontend/src/style.css`, `frontend/src/ui.ts`, `frontend/src/main.ts`**

`index.html`:
```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
    <meta name="theme-color" content="#1f2937" />
    <link rel="manifest" href="/manifest.webmanifest" />
    <title>Receipt Tracker</title>
  </head>
  <body>
    <main id="app"></main>
    <script type="module" src="/src/main.ts"></script>
  </body>
</html>
```

`src/style.css`:
```css
:root { color-scheme: light dark; font-family: system-ui, sans-serif; }
body { margin: 0; }
#app { max-width: 32rem; margin: 0 auto; padding: 1rem; display: grid; gap: 1rem; }
button { font-size: 1.1rem; padding: 0.75rem 1rem; border-radius: 0.5rem; }
.prop-btn { display: block; width: 100%; }
img.preview { max-width: 100%; border-radius: 0.5rem; }
.error { color: #b91c1c; }
```

`src/ui.ts`:
```typescript
export function clear(root: HTMLElement): void { root.replaceChildren(); }

export function el<K extends keyof HTMLElementTagNameMap>(
  tag: K, props: Partial<HTMLElementTagNameMap[K]> = {}, ...kids: (Node | string)[]
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  Object.assign(node, props);
  node.append(...kids);
  return node;
}
```

`src/main.ts` (Stage-1 flow: pick property → capture → preview/retake → upload → done/error):
```typescript
import "./style.css";
import { getConfig, postCapture } from "./api";
import { clear, el } from "./ui";
import type { AppConfig } from "./types";

const root = document.getElementById("app")!;
let config: AppConfig;

async function boot(): Promise<void> {
  config = await getConfig();
  renderPickProperty();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");
}

function renderPickProperty(): void {
  clear(root);
  root.append(el("h1", { textContent: "Which property?" }));
  for (const p of config.properties) {
    root.append(el("button", {
      className: "prop-btn", textContent: p.name,
      onclick: () => renderCapture(p.key),
    }));
  }
}

function renderCapture(property: string): void {
  clear(root);
  const input = el("input", { type: "file", accept: "image/*" });
  input.setAttribute("capture", "environment");  // `capture` is a content attribute, not a typed IDL property
  const preview = el("img", { className: "preview" });
  const useBtn = el("button", { textContent: "Use photo", disabled: true });
  let file: File | null = null;

  input.onchange = () => {
    file = input.files?.[0] ?? null;
    if (file) { preview.src = URL.createObjectURL(file); useBtn.disabled = false; }
  };
  useBtn.onclick = () => { if (file) upload(property, file); };

  root.append(
    el("h1", { textContent: "Take a photo" }),
    input, preview, useBtn,
    el("button", { textContent: "Back", onclick: renderPickProperty }),
  );
}

async function upload(property: string, file: File): Promise<void> {
  clear(root);
  root.append(el("p", { textContent: "Uploading…" }));
  try {
    const res = await postCapture(file, property);
    clear(root);
    root.append(
      el("h1", { textContent: "Saved" }),
      el("p", { textContent: `Photo stored (id ${res.id}).` }),
      el("button", { textContent: "Another", onclick: () => renderCapture(property) }),
    );
  } catch (e) {
    clear(root);
    root.append(
      el("h1", { textContent: "Upload failed" }),
      el("p", { className: "error", textContent: String(e) }),
      el("button", { textContent: "Retry", onclick: () => renderCapture(property) }),
    );
  }
}

boot();
```

- [ ] **Step 11: Write `frontend/public/manifest.webmanifest`**

```json
{
  "name": "Receipt Tracker",
  "short_name": "Receipts",
  "start_url": "/",
  "display": "standalone",
  "background_color": "#1f2937",
  "theme_color": "#1f2937",
  "icons": [
    { "src": "/icons/icon-192.png", "sizes": "192x192", "type": "image/png" },
    { "src": "/icons/icon-512.png", "sizes": "512x512", "type": "image/png" }
  ]
}
```

- [ ] **Step 12: Write `frontend/public/sw.js`** (installability only; never touches `/api`)

```javascript
const CACHE = "receipt-shell-v1";
const SHELL = ["/", "/manifest.webmanifest"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)));
  self.skipWaiting();
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) =>
    Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))));
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  // Never cache API or health; always go to network.
  if (url.pathname.startsWith("/api") || url.pathname === "/health") return;
  if (event.request.method !== "GET") return;
  event.respondWith(
    caches.match(event.request).then((hit) => hit || fetch(event.request)));
});
```

- [ ] **Step 13: Create placeholder PNG icons**

Generate two solid PNG icons so the manifest resolves (replace with real art later):
```bash
cd frontend/public/icons
python -c "from PIL import Image; Image.new('RGB',(192,192),(31,41,55)).save('icon-192.png'); Image.new('RGB',(512,512),(31,41,55)).save('icon-512.png')"
```

- [ ] **Step 14: Verify the build and run the full flow manually**

Run: `cd frontend && npm run build`
Expected: `tsc` passes (strict, no errors) and `dist/` is produced.

Manual check (two terminals): start backend `cd backend && PHOTO_ROOT=./data/photos PENDING_ROOT=./data/pending PROPERTIES='[{"key":"house-a","name":"House A","spreadsheet_id":"x"}]' python -m uvicorn app.main:app` and frontend `cd frontend && npm run dev`. Open the dev URL, pick a property, take/choose a photo, preview it, press **Use photo**, and confirm the "Saved" screen appears and a downscaled `.jpg` lands in `backend/data/pending/`.

- [ ] **Step 15: Commit**

```bash
git add frontend
git commit -m "feat: PWA capture flow (property select, capture, preview, upload)"
```

## Task 6: Dockerfile, compose, .env.example (Stage 1 deployable)

**Files:**
- Create: `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `.env.example`, `README.md`

**Interfaces:** none (packaging). The image builds the frontend, copies `dist/` to `backend/static/`, and runs uvicorn.

- [ ] **Step 1: Write `.dockerignore`**

```dockerignore
**/__pycache__
**/.pytest_cache
**/node_modules
**/dist
.venv
.git
data
*.md
```

- [ ] **Step 2: Write `Dockerfile`** (multi-stage: build frontend, then backend runtime)

```dockerfile
# --- frontend build ---
FROM node:20-slim AS frontend
WORKDIR /fe
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install
COPY frontend/ ./
RUN npm run build

# --- backend runtime ---
FROM python:3.12-slim
WORKDIR /app
COPY backend/pyproject.toml ./
RUN pip install --no-cache-dir .
COPY backend/app ./app
COPY --from=frontend /fe/dist ./static
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

- [ ] **Step 3: Write `.env.example`**

```dotenv
# Bind-mounted paths (must be on the same persistent volume)
PHOTO_ROOT=/data/photos
PENDING_ROOT=/data/pending

# Local timezone for "today" and the "Entered at" column
TZ=America/Edmonton

# Google service-account key (mounted read-only; never commit the real file)
GOOGLE_APPLICATION_CREDENTIALS=/secrets/service-account.json

# Properties: JSON array. One spreadsheet per property.
PROPERTIES=[{"key":"house-a","name":"House A","spreadsheet_id":"REPLACE_ME"},{"key":"house-b","name":"House B","spreadsheet_id":"REPLACE_ME"}]

# AI extraction (Stage 3). Disabled by default.
VLM_ENABLED=false
VLM_ENDPOINT=http://lemonade.lan:8000/v1
VLM_MODEL=Qwen3-VL
VLM_API_KEY=
VLM_TIMEOUT=5
```

- [ ] **Step 4: Write `docker-compose.yml`**

```yaml
services:
  receipt-tracker:
    build: .
    image: receipt-tracker:latest
    restart: unless-stopped
    ports:
      - "8000:8000"
    env_file: .env
    volumes:
      - /mnt/user/appdata/receipts/photos:/data/photos
      - /mnt/user/appdata/receipts/pending:/data/pending
      - /mnt/user/appdata/receipts/service-account.json:/secrets/service-account.json:ro
```

- [ ] **Step 5: Write `README.md`** (Stage-1 sections; GCP/Sheets/Nginx added in Task 13)

````markdown
# Receipt Tracker

Personal, capture-only PWA for photographing rental-property receipts. Stores
each photo on disk and (Stage 2+) appends a row to the property's Google Sheet.
No accounts, no database, private network only.

## Local development

```bash
# Backend
cd backend
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
PHOTO_ROOT=./data/photos PENDING_ROOT=./data/pending \
  PROPERTIES='[{"key":"house-a","name":"House A","spreadsheet_id":"x"}]' \
  python -m uvicorn app.main:app --reload

# Frontend (separate terminal; proxies /api to :8000)
cd frontend && npm install && npm run dev
```

Run tests: `cd backend && python -m pytest` and `cd frontend && npm test`.

## Deployment (Docker / Unraid)

Copy `.env.example` to `.env`, fill it in, and adjust the volume paths in
`docker-compose.yml`, then `docker compose up -d --build`. `PHOTO_ROOT` and
`PENDING_ROOT` **must** be on the same persistent volume.

## Environment variables

See `.env.example`. `PROPERTIES` is a JSON array of `{key, name, spreadsheet_id}`.
````

- [ ] **Step 6: Verify the image builds and serves**

Run: `docker compose build`
Expected: build succeeds.
Then `docker compose up -d` with a filled `.env`, open `http://<host>:8000`, confirm the app loads and a capture writes to the mounted `pending` volume.

- [ ] **Step 7: Commit**

```bash
git add Dockerfile .dockerignore docker-compose.yml .env.example README.md
git commit -m "chore: containerize app and document Stage 1 deployment"
```

> ### 🚦 STAGE 1 GATE
> Deliverable: an installable PWA that captures, previews/retakes, uploads, and durably stores a downscaled/oriented photo in `PENDING_ROOT`. **Get sign-off before starting Stage 2.**

---

# STAGE 2 — Metadata & Google Sheets + outbox

Adds the metadata form and the `/api/submit` write path: sidecar → append → finalize, with the durable outbox on failure, retry, and the double-submit guard.

## Task 7: Naming (slug, filename, collision, path)

**Files:**
- Create: `backend/app/naming.py`, `backend/tests/test_naming.py`

**Interfaces:**
- Produces:
  - `def slugify(text: str, max_len: int = 40) -> str`
  - `def build_filename(receipt_date: date, description: str) -> str` → `"{YYYY-MM-DD}-{slug}.jpg"`
  - `def unique_filename(desired: str, exists: Callable[[str], bool]) -> str` → adds `-2`, `-3`, …
  - `def final_relative_path(property_key: str, receipt_date: date, filename: str) -> Path`

- [ ] **Step 1: Write the failing test**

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
    p = final_relative_path("house-a", date(2025, 12, 14), "2025-12-14-x.jpg")
    assert p == Path("house-a") / "2025-12" / "2025-12-14-x.jpg"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_naming.py -q`
Expected: FAIL — no module `app.naming`.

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

Run: `cd backend && python -m pytest tests/test_naming.py -q`
Expected: PASS (7 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/naming.py backend/tests/test_naming.py
git commit -m "feat: filename slug, build, collision, and path helpers"
```

## Task 8: Sheets (tab selection + get-or-create + append)

**Files:**
- Create: `backend/app/sheets.py`, `backend/tests/test_sheets.py`

**Interfaces:**
- Produces:
  - `HEADER: list[str]` = `["Date", "Amount", "Category", "Description", "Photo filename", "Entered at"]`
  - `def tab_name_for_date(d: date) -> str` → `str(d.year)`
  - `def get_or_create_worksheet(spreadsheet, title: str, header: list[str])` → worksheet
  - `class SheetsAppender` with `__init__(self, client)` and `def append_receipt(self, spreadsheet_id: str, receipt_date: date, row: list) -> None`
  - `def build_client(credentials_path: Path)` → an authorized gspread client (not unit-tested)
- The `client` object needs `open_by_key(id) -> spreadsheet`; a spreadsheet needs `worksheets()`, `worksheet(title)`, `add_worksheet(title, rows, cols)`; a worksheet needs `title` and `append_row(values, value_input_option=...)`. gspread satisfies this; tests use fakes.

- [ ] **Step 1: Write the failing test**

```python
from datetime import date
from app.sheets import HEADER, tab_name_for_date, get_or_create_worksheet, SheetsAppender


class FakeWorksheet:
    def __init__(self, title):
        self.title = title
        self.rows: list[list] = []
    def append_row(self, values, value_input_option="RAW"):
        self.rows.append(values)


class FakeSpreadsheet:
    def __init__(self):
        self._ws: dict[str, FakeWorksheet] = {}
    def worksheets(self):
        return list(self._ws.values())
    def worksheet(self, title):
        return self._ws[title]
    def add_worksheet(self, title, rows, cols):
        ws = FakeWorksheet(title)
        self._ws[title] = ws
        return ws


class FakeClient:
    def __init__(self, ss):
        self.ss = ss
    def open_by_key(self, _id):
        return self.ss


def test_tab_name_uses_year():
    assert tab_name_for_date(date(2025, 12, 14)) == "2025"

def test_get_or_create_adds_header_when_missing():
    ss = FakeSpreadsheet()
    ws = get_or_create_worksheet(ss, "2025", HEADER)
    assert ws.rows == [HEADER]

def test_get_or_create_reuses_existing_without_new_header():
    ss = FakeSpreadsheet()
    get_or_create_worksheet(ss, "2025", HEADER)
    ws = get_or_create_worksheet(ss, "2025", HEADER)
    assert ws.rows == [HEADER]  # header not duplicated

def test_append_receipt_creates_year_tab_then_appends():
    ss = FakeSpreadsheet()
    appender = SheetsAppender(FakeClient(ss))
    row = ["2025-12-14", 42.5, "Utilities", "Gas", "2025-12-14-gas.jpg", "2026-01-02T09:00:00-07:00"]
    appender.append_receipt("SID", date(2025, 12, 14), row)
    ws = ss.worksheet("2025")
    assert ws.rows == [HEADER, row]

def test_december_receipt_entered_in_january_uses_prior_year_tab():
    ss = FakeSpreadsheet()
    appender = SheetsAppender(FakeClient(ss))
    appender.append_receipt("SID", date(2025, 12, 31), ["2025-12-31", 1.0, "Travel", "x", "f.jpg", "2026-01-05T10:00:00-07:00"])
    assert "2025" in [w.title for w in ss.worksheets()]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_sheets.py -q`
Expected: FAIL — no module `app.sheets`.

- [ ] **Step 3: Write `backend/app/sheets.py`**

```python
from datetime import date
from pathlib import Path

HEADER: list[str] = ["Date", "Amount", "Category", "Description", "Photo filename", "Entered at"]


def tab_name_for_date(d: date) -> str:
    return str(d.year)


def get_or_create_worksheet(spreadsheet, title: str, header: list[str]):
    existing = {ws.title: ws for ws in spreadsheet.worksheets()}
    if title in existing:
        return existing[title]
    ws = spreadsheet.add_worksheet(title=title, rows=1000, cols=len(header))
    ws.append_row(header, value_input_option="USER_ENTERED")
    return ws


class SheetsAppender:
    def __init__(self, client):
        self._client = client

    def append_receipt(self, spreadsheet_id: str, receipt_date: date, row: list) -> None:
        ss = self._client.open_by_key(spreadsheet_id)
        ws = get_or_create_worksheet(ss, tab_name_for_date(receipt_date), HEADER)
        ws.append_row(row, value_input_option="USER_ENTERED")


def build_client(credentials_path: Path):
    import gspread
    from google.oauth2.service_account import Credentials

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive.file",
    ]
    creds = Credentials.from_service_account_file(str(credentials_path), scopes=scopes)
    return gspread.authorize(creds)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/test_sheets.py -q`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/sheets.py backend/tests/test_sheets.py
git commit -m "feat: Google Sheets year-tab selection and row append"
```

## Task 9: Storage — sidecar + finalize (move)

**Files:**
- Modify: `backend/app/storage.py`
- Modify/Create: `backend/tests/test_storage.py` (add cases)

**Interfaces:**
- Produces (added to `storage.py`):
  - `def write_sidecar(pending_root: Path, id: str, meta: dict) -> None` → writes `{id}.json`
  - `def read_sidecar(pending_root: Path, id: str) -> dict | None`
  - `def delete_sidecar(pending_root: Path, id: str) -> None`
  - `def finalize(pending_root: Path, photo_root: Path, id: str, rel_path: Path) -> Path` → moves `{id}.jpg` to `photo_root/rel_path` (creating parents), returns final path

- [ ] **Step 1: Add failing tests to `backend/tests/test_storage.py`**

```python
from pathlib import Path
from app.storage import (save_pending, pending_photo_path, write_sidecar,
                         read_sidecar, delete_sidecar, finalize)


def test_sidecar_roundtrip_and_delete(tmp_path: Path):
    write_sidecar(tmp_path, "id1", {"amount": 42.5, "category": "Travel"})
    assert read_sidecar(tmp_path, "id1")["amount"] == 42.5
    delete_sidecar(tmp_path, "id1")
    assert read_sidecar(tmp_path, "id1") is None

def test_finalize_moves_photo(tmp_path: Path):
    pending = tmp_path / "pending"
    photos = tmp_path / "photos"
    id = save_pending(pending, b"jpeg")
    rel = Path("house-a") / "2025-12" / "2025-12-14-x.jpg"
    final = finalize(pending, photos, id, rel)
    assert final == photos / rel
    assert final.exists()
    assert final.read_bytes() == b"jpeg"
    assert not pending_photo_path(pending, id).exists()  # moved, not copied
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_storage.py -q`
Expected: FAIL — `ImportError: cannot import name 'write_sidecar'`.

- [ ] **Step 3: Append to `backend/app/storage.py`**

```python
import json
import shutil
from pathlib import Path


def _sidecar_path(pending_root: Path, id: str) -> Path:
    return Path(pending_root) / f"{id}.json"


def write_sidecar(pending_root: Path, id: str, meta: dict) -> None:
    root = Path(pending_root)
    root.mkdir(parents=True, exist_ok=True)
    _sidecar_path(root, id).write_text(json.dumps(meta, ensure_ascii=False, indent=2))


def read_sidecar(pending_root: Path, id: str) -> dict | None:
    p = _sidecar_path(pending_root, id)
    return json.loads(p.read_text()) if p.exists() else None


def delete_sidecar(pending_root: Path, id: str) -> None:
    _sidecar_path(pending_root, id).unlink(missing_ok=True)


def finalize(pending_root: Path, photo_root: Path, id: str, rel_path: Path) -> Path:
    src = pending_photo_path(pending_root, id)
    dest = Path(photo_root) / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    return dest
```

(Add `import json`, `import shutil` at the top alongside the existing imports; keep only one copy of each import.)

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/test_storage.py -q`
Expected: PASS (all storage tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/storage.py backend/tests/test_storage.py
git commit -m "feat: outbox sidecar read/write and finalize move"
```

## Task 10: Submit request/response models + validation

**Files:**
- Modify: `backend/app/models.py`
- Create: `backend/tests/test_models.py`

**Interfaces:**
- Produces:
  - `class SubmitRequest(BaseModel)`: `id: str`, `property: str`, `date: date`, `amount: float`, `category: str`, `description: str`; validators enforce amount > 0 rounded to 2 decimals, category ∈ CATEGORIES, description non-empty (trimmed)
  - `class SubmitResponse(BaseModel)`: `ok: bool`, `filename: str`, `error: str | None = None`

- [ ] **Step 1: Write the failing test**

```python
import pytest
from pydantic import ValidationError
from app.models import SubmitRequest


def _base(**over):
    data = {"id": "x", "property": "house-a", "date": "2025-12-14",
            "amount": 42.505, "category": "Utilities", "description": "  Gas  "}
    data.update(over)
    return data

def test_amount_rounded_to_two_decimals():
    assert SubmitRequest(**_base()).amount == 42.5

def test_description_trimmed():
    assert SubmitRequest(**_base()).description == "Gas"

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

Run: `cd backend && python -m pytest tests/test_models.py -q`
Expected: FAIL — `ImportError: cannot import name 'SubmitRequest'`.

- [ ] **Step 3: Append to `backend/app/models.py`**

```python
from pydantic import field_validator
from app.categories import CATEGORIES


class SubmitRequest(BaseModel):
    id: str
    property: str
    date: date
    amount: float
    category: str
    description: str

    @field_validator("amount")
    @classmethod
    def _positive_two_dp(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("amount must be positive")
        return round(v, 2)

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

Run: `cd backend && python -m pytest tests/test_models.py -q`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/models.py backend/tests/test_models.py
git commit -m "feat: submit request validation and response model"
```

## Task 11: /api/submit endpoint (sidecar → append → finalize)

**Files:**
- Modify: `backend/app/deps.py` (add appender + zoneinfo helpers)
- Create: `backend/app/api/submit.py`, `backend/tests/test_submit.py`
- Modify: `backend/app/main.py` (register the router)

**Interfaces:**
- Consumes: `SubmitRequest`/`SubmitResponse` (Task 10), `naming` (Task 7), `SheetsAppender`/`build_client` (Task 8), `storage` sidecar/finalize (Task 9)
- Produces:
  - `def get_appender(settings) -> SheetsAppender` in `deps.py` (built lazily from credentials)
  - `def now_iso(tz: str) -> str` in `deps.py` — current time in the configured tz, ISO seconds
  - route `POST /api/submit`
- The route depends on an injectable appender so tests can override it via `app.dependency_overrides`.

- [ ] **Step 1: Add helpers to `backend/app/deps.py`**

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

- [ ] **Step 2: Write the failing test `backend/tests/test_submit.py`**

```python
import io, json
from pathlib import Path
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
    props = [{"key": "house-a", "name": "House A", "spreadsheet_id": "SID"}]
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
    r = client.post("/api/capture", data={"property": "house-a"},
                    files={"photo": ("r.jpg", buf, "image/jpeg")})
    return r.json()["id"]


def _payload(id):
    return {"id": id, "property": "house-a", "date": "2025-12-14",
            "amount": 42.5, "category": "Utilities", "description": "Gas bill"}


def test_submit_appends_and_finalizes(monkeypatch, tmp_path):
    appender = FakeAppender()
    client, root = _setup(monkeypatch, tmp_path, appender)
    id = _capture(client)
    r = client.post("/api/submit", json=_payload(id))
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["filename"] == "2025-12-14-gas-bill.jpg"
    # row appended with the filename and numeric amount
    _, _, row = appender.calls[0]
    assert row[1] == 42.5 and row[4] == "2025-12-14-gas-bill.jpg"
    # photo finalized under receipt-date folder; pending cleared
    final = root / "photos" / "house-a" / "2025-12" / "2025-12-14-gas-bill.jpg"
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
    # both photo and sidecar remain in the outbox
    assert (root / "pending" / f"{id}.jpg").exists()
    assert (root / "pending" / f"{id}.json").exists()


def test_submit_unknown_id_is_404(monkeypatch, tmp_path):
    client, _ = _setup(monkeypatch, tmp_path, FakeAppender())
    r = client.post("/api/submit", json=_payload("deadbeef"))
    assert r.status_code == 404
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_submit.py -q`
Expected: FAIL — no module `app.api.submit`.

- [ ] **Step 4: Write `backend/app/api/submit.py`**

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
from app.storage import (pending_photo_path, write_sidecar, delete_sidecar, finalize)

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

    # Resolve the collision-free final filename against the destination folder.
    dest_dir = Path(settings.photo_root) / prop.key / f"{req.date:%Y-%m}"
    filename = unique_filename(
        build_filename(req.date, req.description),
        lambda n: (dest_dir / n).exists(),
    )
    rel = final_relative_path(prop.key, req.date, filename)

    entered_at = now_iso(settings.tz)
    row = [req.date.isoformat(), req.amount, req.category, req.description, filename, entered_at]

    # 1) Persist metadata to the outbox — the receipt is now fully captured on disk.
    write_sidecar(settings.pending_root, req.id, {
        "property": req.property, "date": req.date.isoformat(), "amount": req.amount,
        "category": req.category, "description": req.description,
        "filename": filename, "entered_at": entered_at,
    })

    # 2) Append the row (the risky op). Failure leaves the outbox intact.
    try:
        await run_in_threadpool(appender.append_receipt, prop.spreadsheet_id, req.date, row)
    except Exception as e:
        log.exception("Sheets append failed; leaving outbox pair for id=%s", req.id)
        return JSONResponse(status_code=502,
                            content=SubmitResponse(ok=False, filename=filename, error=str(e)).model_dump())

    # 3) Finalize: move photo to its final home and clear the sidecar. The row is
    #    already safe, so a move failure here is logged, not fatal (photo stays in pending).
    try:
        await run_in_threadpool(finalize, settings.pending_root, settings.photo_root, req.id, rel)
        delete_sidecar(settings.pending_root, req.id)
    except Exception:
        log.exception("Row appended but finalize failed for id=%s; photo remains in pending", req.id)

    return SubmitResponse(ok=True, filename=filename)
```

- [ ] **Step 5: Register the router in `backend/app/main.py`**

Add `submit` to the import and include its router:
```python
from app.api import capture, meta, submit
# ...after the existing include_router calls:
app.include_router(submit.router)
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd backend && python -m pytest -q`
Expected: PASS (all backend tests).

- [ ] **Step 7: Commit**

```bash
git add backend/app/deps.py backend/app/api/submit.py backend/app/main.py backend/tests/test_submit.py
git commit -m "feat: submit endpoint with outbox, append, and finalize"
```

## Task 12: Frontend metadata form, submit, retry, double-submit guard

**Files:**
- Modify: `frontend/src/types.ts` (add `SubmitPayload`), `frontend/src/api.ts` (add `postSubmit`), `frontend/src/main.ts` (form + submit flow)
- Modify: `frontend/src/api.test.ts` (add postSubmit tests)
- Create: `frontend/src/form.ts` + `frontend/src/form.test.ts` (pure helpers: today-in-tz, payload builder/validator)

**Interfaces:**
- Produces:
  - `interface SubmitPayload { id: string; property: string; date: string; amount: number; category: string; description: string }`
  - `async function postSubmit(p: SubmitPayload): Promise<{ ok: boolean; filename: string; error?: string }>`
  - `function todayInEdmonton(now?: Date): string` (YYYY-MM-DD)
  - `function validateForm(input): { ok: true; payload: SubmitPayload } | { ok: false; message: string }`

- [ ] **Step 1: Write failing tests in `frontend/src/form.test.ts`**

```typescript
import { describe, it, expect } from "vitest";
import { validateForm } from "./form";

const base = { id: "x", property: "house-a", date: "2025-12-14",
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

- [ ] **Step 3: Write `frontend/src/form.ts`**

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

- [ ] **Step 4: Add `SubmitPayload` to `frontend/src/types.ts`**

```typescript
export interface SubmitPayload {
  id: string; property: string; date: string;
  amount: number; category: string; description: string;
}
```

- [ ] **Step 5: Add `postSubmit` to `frontend/src/api.ts` and its tests to `frontend/src/api.test.ts`**

`api.ts`:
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
    // 502 from a Sheets outage still carries {ok:false, filename, error}.
    throw new Error(body.error ?? `Submit failed: ${res.status}`);
  }
  return body as SubmitResult;
}
```

Add to `api.test.ts`:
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

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd frontend && npm test`
Expected: PASS (form + api tests).

- [ ] **Step 7: Extend `frontend/src/main.ts`** — after a successful capture, show the metadata form pre-filled from `res.fields` (empty until Stage 3), then submit

Replace the `upload` success branch to route into a form. Add these functions and update `upload` to call `renderForm(property, res.id, res.fields)` on success:
```typescript
import { validateForm, todayInEdmonton } from "./form";
import { postSubmit } from "./api";
import type { ReceiptFields } from "./types";

function renderForm(property: string, id: string, fields: ReceiptFields): void {
  clear(root);
  const date = el("input", { type: "date", value: fields.date ?? todayInEdmonton() });
  const amount = el("input", { type: "number", inputMode: "decimal", step: "0.01",
    placeholder: "Amount", value: fields.amount != null ? String(fields.amount) : "" });
  const category = el("select");
  category.append(el("option", { value: "", textContent: "Select category…" }));
  for (const c of config.categories)
    category.append(el("option", { value: c, textContent: c,
      selected: c === fields.category }));
  const description = el("input", { type: "text", placeholder: "Description",
    value: fields.description ?? "" });
  const msg = el("p", { className: "error" });
  const submitBtn = el("button", { textContent: "Save receipt" });

  submitBtn.onclick = async () => {
    const check = validateForm({ id, property, date: date.value, amount: amount.value,
      category: category.value, description: description.value });
    if (!check.ok) { msg.textContent = check.message; return; }
    submitBtn.disabled = true;               // double-submit guard
    msg.textContent = "";
    try {
      const res = await postSubmit(check.payload);
      renderDone(property, res.filename);
    } catch (e) {
      msg.textContent = `${e}. Your entry is safe — press Save to retry.`;
      submitBtn.disabled = false;            // allow retry (photo is reused server-side)
    }
  };

  root.append(el("h1", { textContent: "Receipt details" }),
    labeled("Date", date), labeled("Amount (CAD)", amount),
    labeled("Category", category), labeled("Description", description),
    msg, submitBtn);
}

function labeled(text: string, control: HTMLElement): HTMLElement {
  return el("label", {}, el("span", { textContent: text }), control);
}

function renderDone(property: string, filename: string): void {
  clear(root);
  root.append(el("h1", { textContent: "Saved ✓" }),
    el("p", { textContent: `Recorded ${filename}.` }),
    el("button", { textContent: "Add another", onclick: () => renderCapture(property) }));
}
```

Update `upload`'s success branch to call `renderForm(property, res.id, res.fields)` instead of the old "Saved" screen.

- [ ] **Step 8: Verify build + manual end-to-end**

Run: `cd frontend && npm run build`
Expected: strict `tsc` passes.

Manual (with a real service-account key + a test spreadsheet shared to it, and `GOOGLE_APPLICATION_CREDENTIALS` set): capture → fill the form → Save → confirm a row appears on the correct year tab and the photo moved from `pending/` into `photos/<property>/<YYYY-MM>/`. Then simulate a failure (point `spreadsheet_id` at an unshared sheet): Save → error shown, and the `.jpg`+`.json` pair remain in `pending/`.

- [ ] **Step 9: Commit**

```bash
git add frontend/src
git commit -m "feat: metadata form, submit with retry and double-submit guard"
```

## Task 13: README — Google Cloud, sheet sharing, Nginx, env reference

**Files:**
- Modify: `README.md`

**Interfaces:** none (documentation).

- [ ] **Step 1: Append the operational sections to `README.md`**

````markdown
## Google Cloud setup

1. Create a Google Cloud project and enable the **Google Sheets API** and
   **Google Drive API**.
2. Create a **service account**; under *Keys*, add a **JSON key** and download it.
3. Mount that JSON into the container and point `GOOGLE_APPLICATION_CREDENTIALS`
   at it (see `docker-compose.yml`). Never commit it.
4. For **each** property spreadsheet, click **Share** and share it (Editor) with
   the service account's email (`...@...iam.gserviceaccount.com`). The app only
   sees spreadsheets that have been shared with it.
5. Put each spreadsheet's ID (the long token in its URL) into `PROPERTIES`.

The app creates a tab per calendar year on first use and adds the header row.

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
| `VLM_ENABLED` | no (default `false`) | Turn AI extraction on/off. |
| `VLM_ENDPOINT` | if enabled | OpenAI-compatible base URL (Lemonade or cloud). |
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
git commit -m "docs: Google Cloud, sheet sharing, Nginx, env reference, outbox recovery"
```

> ### 🚦 STAGE 2 GATE
> Deliverable: a full capture → review → submit cycle that appends the correct Sheet row and finalizes the photo, with the durable outbox and retry on failure. **Get sign-off before starting Stage 3.**

---

# STAGE 3 — AI extraction

Adds optional VLM pre-fill to `/api/capture` via one configurable OpenAI-compatible provider. Extraction never blocks submission or is required.

**Finalized Stage 3 configuration (from the revised spec):**
- **Target:** local Lemonade server only this pass (cloud is the same code path, deferred).
- **Endpoint:** Lemonade's **OpenAI-compatible `/v1`** routes — `VLM_ENDPOINT=http://localhost:11434/v1`. Do **not** use the Ollama-native `/api/chat` routes (vision requests fail there). The extractor posts `POST {VLM_ENDPOINT}/chat/completions` with a `messages[].content` array mixing text + an `image_url` base64 data URL.
- **Model:** `Qwen3-VL-4B-Instruct-GGUF` (vision, not OCR). Escalation ladder, each a one-line `VLM_MODEL` change: `4B` → `Qwen3-VL-8B-Instruct-GGUF` → `Qwen3-VL-30B-A3B-Thinking` (last resort).
- **Lemonade context size:** set to **16K** (the model default 4096 truncates a ~2000px receipt, which is ~2–5K visual tokens); 32K only for the 30B model. Qwen-VL may need `--llamacpp-args "--image-min-tokens 1024"` for reliable reading.
- **Timeout:** `VLM_TIMEOUT` default **30s** (env-overridable). Capture **blocks** on the VLM (form opens pre-filled; frontend shows "Reading receipt…").
- **JSON:** prompt-and-parse defensively; no server-side JSON-schema dependency.

These changed only configuration and docs — the Task 14 parser and Task 15 request shape are unchanged. `ReceiptFields` already exists in `models.py` (with `datetime.date | None`, per the Py 3.14 shadowing gotcha), so Task 14 builds on it directly.

## Task 14: VLM strict-JSON parsing (pure)

**Files:**
- Create: `backend/app/extraction.py`, `backend/tests/test_extraction.py`

**Interfaces:**
- Produces:
  - `def parse_vlm_json(content: str, categories: list[str]) -> ReceiptFields` — best-effort; never raises; unknown category → `None`; malformed → all-`None`
  - `def build_prompt(categories: list[str]) -> str`

- [ ] **Step 1: Write the failing test**

```python
from datetime import date
from app.extraction import parse_vlm_json
from app.categories import CATEGORIES


def test_parses_clean_json():
    f = parse_vlm_json('{"date":"2025-12-14","amount":42.5,'
                       '"category":"Utilities","description":"Gas bill"}', CATEGORIES)
    assert f.date == date(2025, 12, 14)
    assert f.amount == 42.5
    assert f.category == "Utilities"
    assert f.description == "Gas bill"

def test_extracts_json_from_code_fence():
    f = parse_vlm_json('```json\n{"amount": 9.99}\n```', CATEGORIES)
    assert f.amount == 9.99
    assert f.date is None

def test_unknown_category_becomes_none():
    f = parse_vlm_json('{"category":"Snacks"}', CATEGORIES)
    assert f.category is None

def test_garbage_returns_all_none():
    f = parse_vlm_json("the receipt total is unclear", CATEGORIES)
    assert f.model_dump() == {"date": None, "amount": None, "category": None, "description": None}

def test_bad_date_is_ignored():
    f = parse_vlm_json('{"date":"Dec 14 2025","amount":1}', CATEGORIES)
    assert f.date is None
    assert f.amount == 1.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_extraction.py -q`
Expected: FAIL — no module `app.extraction`.

- [ ] **Step 3: Write `backend/app/extraction.py` (parsing half)**

```python
import json
import re
from datetime import date

from app.models import ReceiptFields


def build_prompt(categories: list[str]) -> str:
    cats = "\n".join(f"- {c}" for c in categories)
    return (
        "You are reading a photographed expense receipt. Return ONLY strict JSON "
        'with keys: "date" (YYYY-MM-DD), "amount" (number, total including tax), '
        '"category" (exactly one of the list below), "description" (short, one line). '
        "Use null for anything you cannot read. Do not add commentary.\n"
        f"Categories:\n{cats}"
    )


def _extract_json_object(text: str) -> dict | None:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        obj = json.loads(match.group(0))
        return obj if isinstance(obj, dict) else None
    except (json.JSONDecodeError, ValueError):
        return None


def parse_vlm_json(content: str, categories: list[str]) -> ReceiptFields:
    obj = _extract_json_object(content or "")
    if obj is None:
        return ReceiptFields()

    parsed_date: date | None = None
    raw_date = obj.get("date")
    if isinstance(raw_date, str):
        try:
            parsed_date = date.fromisoformat(raw_date)
        except ValueError:
            parsed_date = None

    amount: float | None = None
    raw_amount = obj.get("amount")
    if isinstance(raw_amount, (int, float)):
        amount = float(raw_amount)

    category = obj.get("category")
    if category not in categories:
        category = None

    description = obj.get("description")
    if not isinstance(description, str) or not description.strip():
        description = None
    else:
        description = description.strip()

    return ReceiptFields(date=parsed_date, amount=amount,
                         category=category, description=description)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/test_extraction.py -q`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/app/extraction.py backend/tests/test_extraction.py
git commit -m "feat: strict-JSON VLM response parsing"
```

## Task 15: OpenAI-compatible extractor (timeout → empty)

**Files:**
- Modify: `backend/app/extraction.py`
- Modify: `backend/tests/test_extraction.py`

**Interfaces:**
- Produces:
  - `class OpenAICompatExtractor` with `__init__(self, endpoint, model, api_key, timeout, categories, client=None)` and `async def extract(self, image_bytes: bytes) -> ReceiptFields`
  - `class NullExtractor` with `async def extract(self, image_bytes: bytes) -> ReceiptFields` returning empty (used when disabled)
- `extract` never raises: any HTTP/timeout/parse error → empty `ReceiptFields`. `client` is an optional injected `httpx.AsyncClient` (or transport) for tests.

- [ ] **Step 1: Add failing tests to `backend/tests/test_extraction.py`**

```python
import json
import httpx
import pytest
from app.extraction import OpenAICompatExtractor, NullExtractor
from app.categories import CATEGORIES


def _transport(handler):
    return httpx.MockTransport(handler)


async def test_extractor_returns_parsed_fields():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = {"choices": [{"message": {"content":
            json.dumps({"amount": 12.34, "category": "Travel", "description": "Taxi"})}}]}
        return httpx.Response(200, json=payload)
    client = httpx.AsyncClient(transport=_transport(handler), base_url="http://vlm")
    ex = OpenAICompatExtractor("http://vlm/v1", "m", None, 5.0, CATEGORIES, client=client)
    f = await ex.extract(b"\xff\xd8jpeg")
    assert f.amount == 12.34 and f.category == "Travel"


async def test_extractor_timeout_returns_empty():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("slow")
    client = httpx.AsyncClient(transport=_transport(handler), base_url="http://vlm")
    ex = OpenAICompatExtractor("http://vlm/v1", "m", None, 0.01, CATEGORIES, client=client)
    f = await ex.extract(b"x")
    assert f.model_dump() == {"date": None, "amount": None, "category": None, "description": None}


async def test_extractor_http_error_returns_empty():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")
    client = httpx.AsyncClient(transport=_transport(handler), base_url="http://vlm")
    ex = OpenAICompatExtractor("http://vlm/v1", "m", None, 5.0, CATEGORIES, client=client)
    f = await ex.extract(b"x")
    assert f.amount is None


async def test_null_extractor():
    f = await NullExtractor().extract(b"x")
    assert f.amount is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_extraction.py -q`
Expected: FAIL — cannot import `OpenAICompatExtractor`.

- [ ] **Step 3: Append to `backend/app/extraction.py`**

```python
import base64
import logging
import httpx

log = logging.getLogger("receipts.vlm")


class NullExtractor:
    async def extract(self, image_bytes: bytes) -> ReceiptFields:
        return ReceiptFields()


class OpenAICompatExtractor:
    def __init__(self, endpoint: str, model: str, api_key: str | None,
                 timeout: float, categories: list[str],
                 client: httpx.AsyncClient | None = None):
        self._endpoint = endpoint.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._timeout = timeout
        self._categories = categories
        self._client = client  # injectable for tests

    async def extract(self, image_bytes: bytes) -> ReceiptFields:
        b64 = base64.b64encode(image_bytes).decode("ascii")
        body = {
            "model": self._model,
            "temperature": 0,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": build_prompt(self._categories)},
                    {"type": "image_url",
                     "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                ],
            }],
        }
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        try:
            if self._client is not None:
                resp = await self._client.post(
                    f"{self._endpoint}/chat/completions", json=body,
                    headers=headers, timeout=self._timeout)
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.post(
                        f"{self._endpoint}/chat/completions", json=body, headers=headers)
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            return parse_vlm_json(content, self._categories)
        except Exception:
            log.warning("VLM extraction failed; returning empty fields", exc_info=True)
            return ReceiptFields()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python -m pytest tests/test_extraction.py -q`
Expected: PASS (9 tests total in the file).

- [ ] **Step 5: Commit**

```bash
git add backend/app/extraction.py backend/tests/test_extraction.py
git commit -m "feat: OpenAI-compatible VLM extractor with safe fallback"
```

## Task 16: Wire the extractor into /api/capture (config-gated)

**Files:**
- Modify: `backend/app/deps.py` (extractor factory)
- Modify: `backend/app/api/capture.py` (call the extractor)
- Modify: `backend/app/config.py` (VLM timeout default `5.0` → `30.0`)
- Modify: `backend/tests/test_capture.py` (extraction-on test via dependency override)
- Modify: `backend/tests/test_config.py` (assert new timeout default)
- Modify: `frontend/src/main.ts` ("Reading receipt…" copy)
- Modify: `README.md` (Lemonade setup section + env-table defaults)
- Reference: `.env.example` (finalized VLM values already committed)

**Interfaces:**
- Consumes: `OpenAICompatExtractor`/`NullExtractor` (Task 15)
- Produces: `def get_extractor() -> NullExtractor | OpenAICompatExtractor` in `deps.py`; capture route awaits `extractor.extract(processed)`

- [ ] **Step 1: Bump the VLM timeout default and assert it**

Local inference on an image is slow, so the blocking capture flow needs a realistic default. In `backend/app/config.py`, change the default:
```python
    vlm_timeout: float = 30.0   # was 5.0; local VLM inference on an image is slow
```
Add an assertion to the existing `test_defaults` in `backend/tests/test_config.py`:
```python
    assert s.vlm_timeout == 30.0
```
Run: `cd backend && python -m pytest tests/test_config.py -q`
Expected: PASS.

- [ ] **Step 2: Add the extractor factory to `backend/app/deps.py`**

```python
from app.categories import CATEGORIES
from app.extraction import NullExtractor, OpenAICompatExtractor


@lru_cache
def get_extractor():
    settings = get_settings()
    if not settings.vlm_enabled or not settings.vlm_endpoint or not settings.vlm_model:
        return NullExtractor()
    return OpenAICompatExtractor(
        endpoint=settings.vlm_endpoint, model=settings.vlm_model,
        api_key=settings.vlm_api_key, timeout=settings.vlm_timeout,
        categories=CATEGORIES)
```

- [ ] **Step 3: Add a failing test to `backend/tests/test_capture.py`**

```python
def test_capture_prefills_from_extractor(monkeypatch, tmp_path):
    from app.models import ReceiptFields
    class StubExtractor:
        async def extract(self, image_bytes):
            return ReceiptFields(amount=9.99, category="Travel", description="Taxi")
    client, _ = _client(monkeypatch, tmp_path)
    from app.deps import get_extractor
    from app.main import app
    app.dependency_overrides[get_extractor] = lambda: StubExtractor()
    r = client.post("/api/capture", data={"property": "house-a"},
                    files={"photo": ("r.jpg", _upload(), "image/jpeg")})
    app.dependency_overrides.clear()
    body = r.json()
    assert body["fields"]["amount"] == 9.99
    assert body["fields"]["category"] == "Travel"
```

- [ ] **Step 4: Run test to verify it fails**

Run: `cd backend && python -m pytest tests/test_capture.py::test_capture_prefills_from_extractor -q`
Expected: FAIL — capture still returns empty fields.

- [ ] **Step 5: Update `backend/app/api/capture.py`**

Inject and call the extractor:
```python
from app.deps import get_settings, get_extractor
# ...
@router.post("/api/capture", response_model=CaptureResponse)
async def capture(
    photo: UploadFile,
    property: str = Form(...),
    settings: Settings = Depends(get_settings),
    extractor = Depends(get_extractor),
) -> CaptureResponse:
    if settings.property_by_key(property) is None:
        raise HTTPException(status_code=400, detail="Unknown property")
    raw = await photo.read()
    try:
        processed = await run_in_threadpool(process_image, raw)
    except Exception:
        raise HTTPException(status_code=400, detail="Unreadable image")
    id = await run_in_threadpool(save_pending, settings.pending_root, processed)
    fields = await extractor.extract(processed)  # empty when VLM disabled/unavailable
    return CaptureResponse(id=id, fields=fields)
```

The photo is saved **before** `extractor.extract` runs, so a VLM failure never risks the photo. Capture awaits the VLM (blocking flow); on any error/timeout `extract` returns empty `ReceiptFields` (Task 15), so the response is always well-formed.

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd backend && python -m pytest -q`
Expected: PASS (all backend tests; the earlier "empty fields" test still passes because the default extractor is `NullExtractor`).

- [ ] **Step 7: Frontend — show a brief "Reading receipt…" state during capture**

In `frontend/src/main.ts` `upload()`, the "Uploading…" text already covers the wait; update its copy to `"Reading receipt…"` so the VLM latency reads as intentional. No logic change — the form already pre-fills from `res.fields`, which are now populated when the VLM is enabled.

- [ ] **Step 8: Update the README (Lemonade setup + env-table defaults)**

`.env.example` already holds the finalized values (`VLM_ENABLED=true`, `VLM_ENDPOINT=http://localhost:11434/v1`, `VLM_MODEL=Qwen3-VL-4B-Instruct-GGUF`, `VLM_TIMEOUT=30`). Update the README's VLM env-table rows to match:
```markdown
| `VLM_ENABLED` | no (default `false`) | Turn AI extraction on/off (Stage 3). |
| `VLM_ENDPOINT` | if enabled | Lemonade OpenAI-compatible `/v1` base, e.g. `http://localhost:11434/v1` (not the Ollama `/api` routes). |
| `VLM_MODEL` | if enabled | Vision GGUF, e.g. `Qwen3-VL-4B-Instruct-GGUF`. |
| `VLM_API_KEY` | no | Blank for open Lemonade; set for cloud/secured endpoints. |
| `VLM_TIMEOUT` | no (default `30`) | Seconds before extraction gives up (empty form). |
```
Then add a setup section:
````markdown
## AI extraction (Lemonade) — Stage 3

Optional. Pre-fills the receipt form from a local [Lemonade](https://lemonade-server.ai)
vision model over its OpenAI-compatible API. Extraction never blocks submission: on
timeout or error the form simply comes up empty.

1. Run Lemonade and load a **vision** model, e.g. `Qwen3-VL-4B-Instruct-GGUF`.
2. Use the **OpenAI-compatible `/v1` routes**, not the Ollama-native `/api` routes
   (vision requests fail on the latter). Point `VLM_ENDPOINT` at `.../v1`
   (`http://localhost:11434/v1` on the dev box; if `/v1` 404s there, use Lemonade's
   dedicated OpenAI port, `13305` on current builds or `8000` on older ones).
3. **Raise the context size to 16K.** The model default (4096) truncates the image —
   a ~2000px receipt is ~2–5K visual tokens on its own. Use 32K only for the 30B model.
4. Qwen-VL may need `--llamacpp-args "--image-min-tokens 1024"` for reliable reading.
5. If extraction quality is poor, climb the model ladder (each a one-line `VLM_MODEL`
   change): `Qwen3-VL-4B-Instruct-GGUF` → `Qwen3-VL-8B-Instruct-GGUF` →
   `Qwen3-VL-30B-A3B-Thinking` (last resort — its reasoning trace adds latency and can
   pollute JSON extraction).
````

- [ ] **Step 9: Verify build + manual test with Lemonade**

Run: `cd frontend && npm run build`
Expected: strict `tsc` passes, `dist/` produced.

Manual (VLM on): with `.env` set to the finalized values and Lemonade serving
`Qwen3-VL-4B-Instruct-GGUF` at 16K context, capture a real receipt and confirm the
form pre-fills (date / amount / category / description). If fields are wrong or empty,
raise the context size or climb the model ladder.

Manual (VLM degrades): stop Lemonade (or point `VLM_ENDPOINT` at a dead port) and
confirm capture still succeeds with an **empty** form within `VLM_TIMEOUT` (~30s) and
never errors — the photo still lands in `PENDING_ROOT`.

- [ ] **Step 10: Commit**

```bash
git add backend/app/config.py backend/app/deps.py backend/app/api/capture.py \
  backend/tests/test_config.py backend/tests/test_capture.py \
  frontend/src/main.ts README.md
git commit -m "feat: config-gated local-Lemonade VLM pre-fill on capture"
```

> ### 🚦 STAGE 3 GATE
> Deliverable: capture optionally pre-fills the form from the local Lemonade VLM over its OpenAI-compatible `/v1` API, and always degrades to an empty form (photo still saved) on timeout/error. **Project complete.**

---

## Self-review notes (for the plan author)

- **Spec coverage:** capture-only scope (all tasks); two-request flow (Tasks 4, 11); durable outbox + persistence-on-same-volume (Tasks 3, 9, 11, 6/.env, 13); write ordering sidecar→append→finalize (Task 11); flat 13-item categories (Task 1); single CAD numeric amount (Tasks 10, 11); columns exact (Task 8); property implicit per-spreadsheet (Task 8, config route omits id in Task 4); tab-by-receipt-date incl. Dec-in-Jan (Task 8); config-driven properties (Task 1, 4); TZ Edmonton (Tasks 11 `now_iso`, 12 `todayInEdmonton`); image EXIF/downscale/strip (Task 2); filename slug/collision (Task 7); VLM single OpenAI-compatible provider, strict JSON, timeout→empty, never blocks (Tasks 14–16); service-account never committed (.gitignore Task 1, README Task 13); SW never caches /api (Task 5); README GCP/sharing/Nginx/env (Tasks 6, 13); tests for filename/tab/VLM-parse/validation (Tasks 7, 8, 14, 10). Deferred items (automated replay, in-app pending view, native provider) intentionally omitted.
- **Type consistency:** `ReceiptFields` defined once (Task 4 models.py) and reused by extraction (14–16) and capture (4, 16); `SheetsAppender.append_receipt(spreadsheet_id, receipt_date, row)` signature identical in Tasks 8 and 11; `final_relative_path`/`build_filename`/`unique_filename` signatures identical in Tasks 7 and 11; frontend `SubmitPayload` shared across form.ts/api.ts (Task 12).
