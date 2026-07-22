# Receipt Tracker

[![ci](https://github.com/rprouse/ReceiptTracker/actions/workflows/ci.yml/badge.svg)](https://github.com/rprouse/ReceiptTracker/actions/workflows/ci.yml) [![publish](https://github.com/rprouse/ReceiptTracker/actions/workflows/publish.yml/badge.svg)](https://github.com/rprouse/ReceiptTracker/actions/workflows/publish.yml)

<img src="img/receipt.png" width=64 align="left" style="padding-right: 8px"> Personal, capture-only PWA for photographing rental-property receipts. Stores each photo on disk and appends a row to the property's Google Sheet. No accounts, no database, private network only.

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

## Continuous integration & publishing

Three GitHub Actions workflows live in `.github/workflows/`:

- **`tests.yml`** — reusable (`workflow_call`); runs backend `pytest` and the
  frontend `npm run build` (strict `tsc` typecheck) + `npm test` (vitest).
- **`ci.yml`** — on every pull request to `main`: runs `tests.yml` and builds
  the Docker image (without pushing) to catch Dockerfile breakage before merge.
- **`publish.yml`** — on every push to `main`: re-runs `tests.yml`, then builds
  and pushes the image to Docker Hub `rprouse/receipt-tracker` (tags `latest`
  and `sha-<short>`, `linux/amd64`). Builds reuse a buildx GitHub Actions layer
  cache, so unchanged layers are near-instant.

### One-time setup

The publish workflow needs a Docker Hub access token:

1. At hub.docker.com → **Account Settings → Security → New Access Token**,
   create a token with **Read/Write** scope.
2. Add two GitHub Actions repository secrets (Settings → Secrets and variables
   → Actions), or via the CLI:
   ```bash
   gh secret set DOCKERHUB_USERNAME --body "rprouse"
   gh secret set DOCKERHUB_TOKEN     # paste the access token when prompted
   ```

The public `rprouse/receipt-tracker` repository is created automatically on the
first push. To deploy, pull the new image on the host and recreate the
container (`docker compose pull && docker compose up -d`).

## Deployment (Docker / Unraid)

Copy `.env.example` to `.env`, fill it in, and adjust the volume paths in
`docker-compose.yml`, then `docker compose up -d --build`. `PHOTO_ROOT` and
`PENDING_ROOT` **must** be on the same persistent volume.

### Local testing with Docker Compose (Windows / Docker Desktop)

`docker-compose.yml` uses Unraid host paths (`/mnt/user/appdata/receipts/...`)
that don't exist on a dev box. Rather than editing that file, add a
`docker-compose.override.yml` next to it — Compose merges it automatically. It is
gitignored (it holds machine-local paths, and a committed override would clobber
the deploy paths). Only the **host** side of each volume changes; the container
paths stay the same, so `.env` needs no edits.

```yaml
# docker-compose.override.yml  (local only; gitignored)
services:
  receipt-tracker:
    volumes:
      - ./data/photos:/data/photos
      - ./data/pending:/data/pending
      - ./secrets/service-account.json:/secrets/service-account.json:ro
```

Then:

1. Put your key at `secrets/service-account.json` **before** starting. Docker
   Desktop needs a single-file bind target to exist first — if it's missing,
   Docker creates an empty *directory* there and credential loading fails.
   (`service-account*.json` is gitignored.)
2. Make sure the Google Sheets API is enabled and both spreadsheets are shared
   (Editor) with the service-account email (see *Google Cloud setup* below).
   The committed `.env` already carries the real `PROPERTIES` spreadsheet IDs.
3. `docker compose build && docker compose up -d`, then open
   <http://localhost:8000>.
4. Follow logs with `docker compose logs -f receipt-tracker`.

Photos land locally under `./data/photos` and `./data/pending` (both gitignored).
`docker compose` reads the repo-root `.env` and injects it as environment
variables, so there is no need to copy `.env` into `backend/` — that only matters
for running `uvicorn` locally without Docker.

## Environment variables

See `.env.example`. `PROPERTIES` is a JSON array of `{key, name, spreadsheet_id}`.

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
| `GOOGLE_APPLICATION_CREDENTIALS` | yes | Path to the mounted service-account JSON. |
| `PROPERTIES` | yes | JSON array of `{key, name, spreadsheet_id}`. |
| `VLM_ENABLED` | no (default `false`) | Turn AI extraction on/off. |
| `VLM_ENDPOINT` | if enabled | Lemonade OpenAI-compatible `/v1` base, e.g. `http://localhost:11434/v1` (not the Ollama `/api` routes). |
| `VLM_MODEL` | if enabled | Vision GGUF, e.g. `Qwen3-VL-4B-Instruct-GGUF`. |
| `VLM_API_KEY` | no | Blank for open Lemonade; set for cloud/secured endpoints. |
| `VLM_TIMEOUT` | no (default `30`) | Seconds before extraction gives up (empty form). |

## Recovering a failed submit (outbox)

If Google Sheets is unreachable, the photo **and** the entered data stay on disk
as a `{id}.jpg` + `{id}.json` pair under `PENDING_ROOT`. Nothing is lost. Press
**Save** again to retry, or re-enter later. (A future task can automate replaying
the outbox once Sheets is reachable.)

## AI extraction (Lemonade)

Optional. Pre-fills the receipt form from a local [Lemonade](https://lemonade-server.ai)
vision model over its OpenAI-compatible API. Extraction never blocks submission: on
timeout or error the form simply comes up empty.

1. Run Lemonade and load a **vision** model, e.g. `Qwen3-VL-4B-Instruct-GGUF`.
2. Use the **OpenAI-compatible `/v1` routes**, not the Ollama-native `/api` routes
   (vision requests fail on the latter). Point `VLM_ENDPOINT` at `.../v1`
   (`http://localhost:11434/v1` on the dev box; if `/v1` 404s there, use Lemonade's
   dedicated OpenAI port, `13305` on current builds or `8000` on older ones).
   **Running the app in Docker?** The container can't reach the host's `localhost`.
   Use `http://host.docker.internal:11434/v1` (Docker Desktop provides this
   natively; on a Linux/Unraid host add `extra_hosts: ["host.docker.internal:host-gateway"]`
   to the compose service), or the host's LAN IP if Lemonade runs on another machine.
   Either way, Lemonade must bind `0.0.0.0` (not just `127.0.0.1`) to accept the
   connection. Recreate the container after changing `.env` (`docker compose up -d`) —
   `env_file` is read only at container start.
3. **Raise the context size to 16K.** The model default (4096) truncates the image —
   a ~2000px receipt is ~2–5K visual tokens on its own. Use 32K only for the 30B model.
4. Qwen-VL may need `--llamacpp-args "--image-min-tokens 1024"` for reliable reading.
5. If extraction quality is poor, climb the model ladder (each a one-line `VLM_MODEL`
   change): `Qwen3-VL-4B-Instruct-GGUF` → `Qwen3-VL-8B-Instruct-GGUF` →
   `Qwen3-VL-30B-A3B-Thinking` (last resort — its reasoning trace adds latency and can
   pollute JSON extraction).
