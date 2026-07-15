# Design: Personal receipt tracker for rental properties

**Date:** 2026-07-13
**Status:** Approved for planning
**Source brief:** `docs/ProjectBrief.md`

## Purpose

A small, personal-use web app for capturing paper-receipt expenses on two (or
more) rental properties. The user photographs a receipt, reviews auto- or
hand-entered details, and confirms. On confirm the app stores the photo on the
server and appends a row to that property's Google Sheet. It runs on a private
network behind an existing Nginx reverse proxy (HTTPS) and Tailscale. No user
accounts, no multi-tenancy, no public exposure.

The guiding constraint: small and readable beats clever. One person should be
able to understand the whole codebase in an evening.

## Scope

**In scope — capture-only.** The app's single job is creating receipts. Viewing,
correcting, and deleting submitted receipts happen directly in the Google Sheet.
This keeps the "no database; filesystem + Sheets are the source of truth" model
honest.

**Out of scope (for now):**

- Any in-app list, history, edit, or delete of submitted receipts.
- An in-app "pending receipts" recovery screen (see Durability & outbox — the
  durable outbox on disk plus a future replay task covers this instead).
- Automated replay of the outbox back into Sheets (structure is designed now;
  the replay task itself is deferred until it's needed).
- User accounts, auth, TLS — handled outside the app by Nginx + Tailscale.
- Offline support beyond PWA installability.

## Key decisions

These were settled during brainstorming and are the load-bearing choices:

1. **Capture-only scope**, so no database is needed.
2. **Two requests per receipt** (`/api/capture` then `/api/submit`) rather than
   one, because the photo must be persisted early (for AI extraction) but can
   only be correctly named/placed late (once receipt date + description exist).
3. **Durable outbox model**: photos are never lost when Sheets is unavailable,
   and the user's typed metadata is preserved on disk too. This *reversed* an
   earlier "photo-first, append-last" ordering — see Durability & outbox.
4. **Flat 13-item category list** (capital expense is just the 13th item), not a
   separate current/capital flag. One `Category` column.
5. **Single CAD total stored as a number** (no separate tax or currency column),
   so the Sheet column sums correctly.
6. **Config-driven property list** (not hardcoded to two).
7. **Tab selection by receipt date**, which correctly handles a December receipt
   entered in January (it lands on the prior-year tab; `Entered at` records the
   real entry time).
8. **AI extraction is one configurable OpenAI-compatible provider** (Lemonade on
   LAN or a cloud endpoint), never a runtime dependency.

## Architecture

One Docker container running Python + FastAPI. It serves the built Vite frontend
as static files (so there is no CORS) and exposes a small API under `/api`. No
database. Two source-of-truth stores:

- **Filesystem** — photos, under a bind-mounted `PHOTO_ROOT` on the Unraid array.
- **Google Sheets** — one spreadsheet per property, one tab per calendar year,
  accessed via a service account (`gspread`).

Blocking calls (`gspread`, Pillow, the VLM HTTP call) run in a threadpool so they
don't stall the FastAPI event loop.

```
Phone PWA ──HTTPS(Nginx)──▶ FastAPI container ──┬──▶ PHOTO_ROOT (bind mount)
                                                 ├──▶ Google Sheets API (service acct)
                                                 └──▶ (Stage 3) VLM: Lemonade on LAN or cloud
```

## Per-receipt flow

Every receipt is a two-request cycle. Retakes happen client-side *before* the
first request, so they never create server files.

```
1. Select property.
2. Take photo ──▶ client-side preview ──▶ (Retake? loop, no server call)
3. "Use photo" ──▶ CAPTURE POST (photo + property)
       server: EXIF-orient ▸ downscale ▸ re-encode JPEG ▸ save /data/pending/{id}.jpg
               (Stage 3) VLM reads the saved file ▸ strict-JSON extract
       returns { id, fields: { date?, amount?, category?, description? } }
4. Form pre-fills from `fields` (empty in pre-AI stages; date falls back to today).
   User reviews / edits.
5. SUBMIT POST ({ id, property, date, amount, category, description })
       server: resolve final filename F
               write /data/pending/{id}.json  (metadata + F)
               append row (with F) to the property's year tab
                 success → move {id}.jpg ▶ PHOTO_ROOT/{property}/{YYYY-MM}/F ; delete sidecar
                 failure → leave {id}.jpg + {id}.json in /data/pending (nothing lost)
       returns success, or the final filename + error so Retry re-attempts the append
```

## API

### `POST /api/capture`
- **Request:** multipart — `photo` (image file), `property` (id/key).
- **Behavior:** validate the image; honor EXIF orientation; downscale the longest
  edge to ~2000px; re-encode to JPEG (~q85); strip EXIF; save to
  `/data/pending/{id}.jpg` where `id` is a random token. The photo is saved
  **before** the VLM is called. In Stage 3, call the VLM with a short timeout;
  parse strict JSON into extracted fields. Any VLM error/timeout returns empty
  `fields` and never deletes the saved photo.
- **Response:** `{ "id": "<token>", "fields": { "date"?, "amount"?, "category"?, "description"? } }`.
  Pre-Stage-3, `fields` is always empty `{}`.

### `POST /api/submit`
- **Request:** JSON — `{ id, property, date, amount, category, description }`.
- **Behavior:**
  1. Validate inputs (see Validation).
  2. Resolve the final filename `F` (see Storage & naming), collision-checked
     against the property/month folder.
  3. Write `/data/pending/{id}.json` containing the metadata and `F`. At this
     point the receipt is fully captured on disk, independent of Sheets.
  4. Select the year tab from the receipt date; create it with a header row if
     missing. Append the row (with `F`).
  5. On append **success**: move `/data/pending/{id}.jpg` to
     `PHOTO_ROOT/{property}/{YYYY-MM}/F`; delete the sidecar.
  6. On append **failure**: leave `{id}.jpg` + `{id}.json` in `/data/pending`;
     return the resolved `F` and an error.
- **Response:** `{ "ok": true, "filename": "F" }` on success; on failure a
  non-2xx with `{ "ok": false, "filename": "F", "error": "..." }` so the client
  can Retry (re-attempting only the append; the photo is reused).

### `GET /api/config` (support endpoint)
- Returns the property list (names + keys) and the category list so the frontend
  isn't hardcoded. Read from environment configuration.

### `GET /health`
- Liveness probe for Docker/Nginx.

## Durability & outbox

The overriding requirement: **never lose a receipt photo, or the data the user
already typed, just because Google Sheets is unreachable.**

`/data/pending/` is a durable outbox. A `.jpg` + `.json` pair sitting there is a
receipt that has not yet reached the Sheet. This is why the write ordering puts
the **append first**: with the photo held durably in pending until Sheets
confirms, a failed append costs nothing on disk and the photo is never at risk.
(Earlier we considered "photo-first, append-last"; durability flips the optimal
ordering, because the photo's safe home is pending, not its final path.)

Failure analysis:

- **Append fails (common — Sheets down):** photo + sidecar remain in pending.
  Nothing lost. Recoverable by Retry now or replay later.
- **Append succeeds, move fails (rare — local rename):** the row references `F`
  but the photo is still in pending. The photo is not lost, only misplaced; log
  it for a manual/automated fixup.
- **Append succeeded but the response was lost, user retries:** risks a duplicate
  row. Mitigated by a client-side double-submit guard (button disabled during the
  request). A residual stray duplicate is a manual one-line fix in the Sheet
  (single user, capture-only).

Cleanup policy: **photos are never auto-deleted.** Retakes are client-side, so
they create no files. The only stray files are captures that were accepted ("Use
photo") but never submitted; disk is cheap on the Unraid array, so these are
cleaned manually or by the future replay/housekeeping task — never automatically.

Recovery paths:

- **Now:** the Retry button (the client still holds the form) handles the
  immediate case; the durable outbox is the safety net if the app is closed.
- **Later:** a small replay task scans `/data/pending/*.json`, re-appends, and
  finalizes each — exactly the "automate it if it happens enough" path. The
  outbox structure is designed for this now; the task itself is deferred.

## Data model & Sheet format

Columns per property spreadsheet (one tab per calendar year):

```
Date | Amount | Category | Description | Photo filename | Entered at
```

- **Date** — receipt date, ISO `YYYY-MM-DD`. Drives the year tab and the photo
  month folder.
- **Amount** — number, two decimals, positive. CAD implied; no currency column.
  The single total including tax.
- **Category** — one of the fixed 13-item list below.
- **Description** — required, non-empty. Doubles as the filename slug and the
  human traceability handle.
- **Photo filename** — the final filename `F`, so a row traces back to its image.
- **Entered at** — ISO timestamp in `America/Edmonton`.

Property is **implicit in which spreadsheet** the row is written to — no property
column.

### Category list (fixed dropdown, CRA T776)

Advertising · Insurance · Interest and bank charges · Office expenses ·
Professional fees (legal and accounting) · Management and administration fees ·
Repairs and maintenance · Property taxes · Travel · Utilities ·
Motor vehicle expenses · Other expenses · Capital expense (CCA)

The last item is not a T776 operating line; it flags capital items (appliances,
renovations) for separate CCA treatment. Modeled as a flat category by decision.

## Storage & naming

- **Pending (outbox):** `PENDING_ROOT/{id}.jpg` and `PENDING_ROOT/{id}.json`.
- **Final:** `PHOTO_ROOT/{property}/{YYYY-MM}/{YYYY-MM-DD}-{slug}.jpg`, where the
  month folder and date prefix come from the **receipt date**.

`PENDING_ROOT` **must be on the same persistent bind-mounted volume** as
`PHOTO_ROOT` (e.g. both under `/data`, as `/data/pending` and `/data/photos`).
The outbox's whole purpose is surviving a Sheets outage, so it must also survive
a container restart — it cannot live on the container's ephemeral filesystem.
Keeping it a sibling of `PHOTO_ROOT` also makes the final `move` a cheap
same-filesystem rename rather than a cross-device copy.
- **slug:** the description, lowercased, ASCII-folded, non-alphanumerics collapsed
  to single hyphens, trimmed, truncated to ~40 chars.
- **Collisions:** if the target name exists, append `-2`, `-3`, … Two receipts
  with the same property/date/description are otherwise identical filenames, so
  collision handling is always required, independent of any failure path.

## Validation

- **date** — valid ISO date; not absurdly far in the future.
- **amount** — parses to a positive number; normalized to two decimals.
- **category** — must be one of the fixed list.
- **description** — non-empty after trimming.
- **property** — must be a configured property key.
- **id** — a pending photo with that id must exist.

Backend uses type hints and Pydantic models throughout; the frontend uses strict
TypeScript.

## AI extraction (Stage 3)

A single configurable **OpenAI-compatible** provider. This pass targets a **local
Lemonade server** only; a cloud endpoint uses the same code path and can be
switched to later via env vars (YAGNI — not exercised now).

```
VLM_ENABLED   = true|false                    # false -> form always comes up empty
VLM_ENDPOINT  = http://localhost:11434/v1     # Lemonade's OpenAI-compatible /v1 path (see note)
VLM_MODEL     = Qwen3-VL-4B-Instruct-GGUF     # a Qwen3-VL *vision* GGUF
VLM_API_KEY   = <optional>                    # blank for open Lemonade; set if secured
VLM_TIMEOUT   = 30                            # seconds; exceeding it -> empty form
```

**Endpoint — use Lemonade's OpenAI-compatible `/v1` routes, not its Ollama-native
routes.** Lemonade serves both API surfaces on whatever port it binds to; the dev
box runs it on `11434`. Vision requests on the *Ollama-native* routes (`/api/chat`)
are known to fail (incomplete-response / `TransferEncodingError`), so we use the
OpenAI-compatible path: `POST /v1/chat/completions` with a `messages[].content`
array mixing a text prompt and an `image_url` base64 data URL — no server-specific
features required. `VLM_ENDPOINT` is therefore the `/v1` base. If `/v1` returns
404 or fails on `11434`, point it at Lemonade's dedicated OpenAI port instead
(`13305` on current builds, `8000` on older ones).

**Model — a Qwen3-VL *vision* model, not an OCR model.** Extraction is one call
that returns semantic JSON (total, a category from the fixed list, a description),
so it needs instruction-following vision, not raw text transcription. Ladder,
each rung a one-line `VLM_MODEL` change: **`Qwen3-VL-4B-Instruct-GGUF`** (default —
smallest/fastest, lowest latency for the blocking flow) → **`Qwen3-VL-8B-Instruct-GGUF`**
(if the 4B misreads totals/dates or picks bad categories) → **`Qwen3-VL-30B-A3B-Thinking`**
(last resort only; the Thinking reasoning trace adds latency and can pollute the
first-`{`-to-last-`}` JSON extraction, so it would need prompt/`<think>`-stripping
handling). Qwen-VL models in Lemonade may need `--llamacpp-args "--image-min-tokens 1024"`
for reliable text reading. **Context size:** the model's default (4096) is too
small — a ~2000px receipt is ~2,000–5,000 visual tokens on its own, so 4096
truncates the image. Set the Lemonade context to **16K** (16384) for the 4B/8B
models; **32K** only if moving to the 30B model or raising `--image-min-tokens`.
Larger is wasted KV-cache memory for this single-image, single-turn task. The
already-processed ~2000px pending JPEG is sent as-is
(resolution helps read small print; latency is bounded by the timeout, not by
further shrinking).

The extractor sits behind a thin interface, `extract(image) -> ReceiptFields`,
with the OpenAI-compatible implementation as the only one built now. A native
provider (e.g. Anthropic Messages API) could be added later without touching
callers — not built now (YAGNI).

The VLM is prompted to return **strict JSON**: the receipt date, the total
amount, a `category` chosen from the fixed list, and a one-line `description`.
The response is parsed **defensively** (extract the first `{…}`, tolerate code
fences, coerce/validate each field, unknown category → `None`); anything
malformed, missing, or slow yields empty fields. This prompt-and-parse approach
depends on **no** server-side JSON-schema feature, so it works on any Lemonade
model. Extraction is a convenience that pre-fills the form for the user to review
and correct — it is **never** a dependency and never blocks submission.

**Capture blocks on extraction (for now).** `/api/capture` saves the photo, then
awaits the VLM before responding, so the form opens pre-filled; the frontend shows
a "Reading receipt…" state during the wait. This is simple and, because the photo
is already saved, risk-free. If the local-inference wait proves painful, the
deferred upgrade is to return from capture immediately with empty fields and
deliver them over a second channel — **polling** (`GET /api/capture/{id}/fields`)
is preferred over a WebSocket for a single user — with the frontend merging
late-arriving fields without clobbering anything already typed. See Open items.

## Frontend

- Single-page app, **strict TypeScript**, built with Vite, served as static files
  by the backend.
- **PWA:** manifest + a minimal service worker that caches the app shell for
  installability (home-screen icon) but **never** caches `/api` calls. Offline
  support is explicitly not a goal.
- **Camera:** `<input type="file" accept="image/*" capture="environment">` — the
  native camera app, no `getUserMedia`.
- **Flow:** property select → capture → client-side preview with retake → metadata
  form (pre-filled from `/api/capture` in Stage 3) → submit → success/error with
  Retry. Submit button is disabled during the request (double-submit guard).

## Configuration (environment variables)

- `PROPERTIES` — mapping of property key/name → spreadsheet ID (drives the
  config-driven list).
- `PHOTO_ROOT` — bind-mounted root for the final photo store.
- `PENDING_ROOT` — bind-mounted root for the durable outbox (pending photos +
  metadata sidecars). Must be on the same persistent volume as `PHOTO_ROOT`.
- `TZ` — `America/Edmonton` (default) for "today" and `Entered at`.
- `GOOGLE_APPLICATION_CREDENTIALS` — path to the mounted service-account JSON key
  (never baked into the image or committed).
- `VLM_ENABLED`, `VLM_ENDPOINT`, `VLM_MODEL`, `VLM_API_KEY`, `VLM_TIMEOUT` — as
  above (`VLM_ENDPOINT` = Lemonade's OpenAI-compatible `/v1` base, e.g.
  `http://localhost:11434/v1`; `VLM_TIMEOUT` defaults to `30`).

Deliverables include a `docker-compose.yml` (adaptable to an Unraid template)
with all mounts and env vars, and a README covering: Google Cloud service-account
setup, sharing each spreadsheet with the service account, an Nginx location-block
example, and the full env-var reference.

## Build stages

Each stage ships working, testable software and requires sign-off before the next
begins.

### Stage 1 — Capture & store
- PWA shell, property selector, camera capture, client-side preview/retake.
- `POST /api/capture`: EXIF-orient, downscale, re-encode, save to
  `/data/pending/{id}.jpg`; returns `{ id, fields: {} }`.
- Basic success/error feedback.
- Done = an accepted photo lands (downscaled, correctly oriented) in pending.
  No Sheets, no submit yet.

### Stage 2 — Metadata & Sheets + outbox
- Metadata form: date (default today), amount, category dropdown, description.
- `POST /api/submit`: sidecar write → year-tab select/create → append → move &
  finalize on success; leave outbox pair on failure.
- Retry (reuse pending photo), double-submit guard.
- `GET /api/config` for property + category lists.

### Stage 3 — AI extraction
- `POST /api/capture` calls the local Lemonade VLM over its OpenAI-compatible
  `/v1` endpoint, parses strict JSON defensively, and returns pre-fill `fields`.
  Capture blocks on the VLM (form opens pre-filled; "Reading receipt…" state).
- Timeout (default 30s) / error → empty fields; extraction never blocks
  submission or is required.

## Testing

Tests where they pay for themselves — not coverage-chasing:

- Filename generation: slug rules, ASCII folding, truncation, collision suffixes.
- Tab selection by receipt date, including a December receipt entered in January.
- VLM strict-JSON parsing: valid, malformed, missing-field, and extra-field
  responses all handled safely.
- Input validation: amount and date normalization/rejection.

## Open items / future work

- Automated outbox replay task (scan `/data/pending/*.json`, re-append,
  finalize) — deferred until manual retry proves insufficient.
- Optional in-app "pending receipts" recovery screen — only if manual/automated
  recovery proves inconvenient.
- Native (non-OpenAI-compatible) VLM provider adapter — only if wanted.
- Cloud VLM endpoint (same OpenAI-compatible code path, different env) — switch to
  it only if the local model's quality or latency proves inadequate.
- Non-blocking capture: return immediately with empty fields and deliver VLM
  results via **polling** (`GET /api/capture/{id}/fields`), the frontend merging
  them without clobbering typed input — only if the blocking wait proves painful.
