# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A personal, capture-only PWA for photographing rental-property expense receipts. It saves each photo to disk and appends a row to that property's Google Sheet. Single-user, private network only (behind Nginx + Tailscale). **No database** — the filesystem and Google Sheets are the source of truth.

## Staged delivery — read these before non-trivial work

The project is built in three sign-off-gated stages. The design and the task-by-task plan are the authoritative context; skim them before changing behavior:

- Spec: `docs/superpowers/specs/2026-07-13-receipt-tracker-design.md`
- Plan: `docs/superpowers/plans/2026-07-13-receipt-tracker.md`

Status: **All three stages are implemented** — Stage 1 (capture & store), Stage 2 (metadata form + `/api/submit` + Google Sheets + durable outbox), and Stage 3 (VLM extraction). The staged, sign-off-gated delivery is complete; keep that same discipline (spec → plan → gated review) for future stage-like changes.

## Commands

The dev machine is **Windows**; a project-local venv lives at `backend/.venv`. Use its interpreter directly (activation is unnecessary and error-prone across shells).

```bash
# Backend setup (once)
cd backend && python -m venv .venv && .venv/Scripts/python.exe -m pip install -e ".[dev]"

# Backend tests (all / single)
cd backend && .venv/Scripts/python.exe -m pytest -q
cd backend && .venv/Scripts/python.exe -m pytest tests/test_capture.py::test_capture_rejects_non_image_blob -v

# Frontend (from frontend/)
npm install
npm test                 # vitest, runs once
npm run build            # tsc (strict typecheck) + vite build -> dist/  (this is the type-check gate)
npm run dev              # dev server, proxies /api and /health to http://localhost:8000

# Run the backend alone (serves /api; also serves frontend/../static if built into it)
cd backend && PHOTO_ROOT=./data/photos PENDING_ROOT=./data/pending \
  PROPERTIES='[{"key":"house-a","name":"House A","spreadsheet_id":"x"}]' \
  .venv/Scripts/python.exe -m uvicorn app.main:app --reload

# Full container (builds frontend, copies dist into the image, runs uvicorn)
docker compose build && docker compose up -d      # needs a filled .env (copy from .env.example)
```

There is no linter configured; the strict-TypeScript `npm run build` and pytest are the checks.

## Architecture

One FastAPI container serves the built Vite frontend as static files (no CORS) and exposes `/api`. The backend is decomposed by responsibility, not layer — each `backend/app/*.py` module is one focused unit (`config`, `categories`, `images`, `naming`, `storage`, `sheets`, `extraction`, `models`, `deps`, plus thin route files under `api/`).

**A receipt is two requests, not one** (see the spec's "Per-receipt flow"):
1. `POST /api/capture` (multipart: `photo` + `property`) — EXIF-orient, downscale (~2000px longest edge, JPEG q85), strip metadata, save to `PENDING_ROOT/{id}.jpg`, then (when the VLM is enabled) call it and return extracted `fields`. Returns `{id, fields}`; `fields` is empty when the VLM is disabled, times out, or errors — extraction never blocks or is required. The photo is saved **before** any VLM call so it is never lost.
2. `POST /api/submit` — write a `{id}.json` metadata sidecar, append the Sheet row, then on success move the photo to `PHOTO_ROOT/{property}/{YYYY-MM}/{date}-{slug}.jpg` and delete the sidecar.

**Durable outbox — the load-bearing design decision.** `PENDING_ROOT` is a durable outbox that MUST be on the same persistent volume as `PHOTO_ROOT`. On a Sheets outage the `.jpg`+`.json` pair stays there so nothing is lost; recovery is retry-now plus a future replay task. Photos are never auto-deleted. This is why `/api/submit` appends to Sheets *before* moving the photo out of pending (spec "Durability & outbox").

**Google Sheets:** one spreadsheet per property, one tab per calendar year chosen by the **receipt date** (so a December receipt entered in January lands on the prior-year tab); a missing tab is created with a header row. Columns are exactly `Date | Amount | Category | Description | Photo filename | Entered at`. Property is implicit per-spreadsheet — there is no property column.

**Config is env-driven.** `PROPERTIES` is a JSON array of `{key, name, spreadsheet_id}` parsed by pydantic-settings — never hardcode the property count. See `.env.example` and the README for the full env reference. `GET /api/config` returns properties (key+name only, never `spreadsheet_id`) and the fixed 13-item category list.

## Conventions and non-obvious gotchas

- **Python 3.14 + Pydantic:** a model field literally named `date` with `from datetime import date` crashes on import under Python 3.14 (annotation shadowing). Dev, CI, and the container all run 3.14, so this affects every environment. Use `import datetime` and annotate as `datetime.date` (field name/JSON key stay `date`). Applied in `models.py` for both `ReceiptFields.date` and `SubmitRequest.date`.
- **tzdata in Docker:** the runtime image `python:3.14-slim` ships no OS tzdata, so `tzdata` is a `backend/pyproject.toml` dependency — keep it. Without it, `zoneinfo.ZoneInfo(settings.tz)` (the `Entered at` timestamp / `now_iso`) raises `ZoneInfoNotFoundError` in the container (the dev box works regardless).
- **VLM endpoint from Docker:** the container can't reach the host's `localhost`. `VLM_ENDPOINT` must use `host.docker.internal:11434/v1` (Docker Desktop) / a `host-gateway` `extra_hosts` entry (Linux/Unraid) / the host's LAN IP, and Lemonade must bind `0.0.0.0`. `.env.example` ships `localhost` (correct only for running the backend directly, not in a container). Recreate the container after `.env` edits.
- **Settings via dependency injection:** routes read config through `Depends(get_settings)` (an `lru_cache`'d function), not a module-level `Settings()`. Tests set env vars then call `get_settings.cache_clear()` before importing `app.main`. Preserve this — don't capture settings at import time.
- **Static mount order:** in `main.py`, `StaticFiles` is mounted at `/` *after* the API routers and guarded by `is_dir()`, so `/api/*` and `/health` still resolve and tests work without a built frontend.
- **Camera:** `<input type="file" accept="image/*">` with `capture` set via `setAttribute("capture","environment")` (it's a content attribute, not a typed IDL property — do not pass it through the typed `el()` props). This launches the phone's native camera; it is intentionally not `getUserMedia`. Only opens the camera on mobile (desktop falls back to a file picker).
- **Service worker** (`frontend/public/sw.js`) caches the app shell for installability but must **never** cache `/api` or `/health`, and only handles GET.
- **Frontend `tsconfig.json`** uses `noEmit: true` (Vite bundles) and excludes `*.test.ts` from the build type-check (vitest transforms tests via esbuild); production source stays fully strict-checked.
- **Secrets:** the Google service-account JSON is mounted read-only at runtime and never copied into the image or committed; `.gitignore` excludes `service-account*.json`, `credentials*.json`, `.env`, and `/data/`.
