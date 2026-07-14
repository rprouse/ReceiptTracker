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
