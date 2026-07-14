# Project brief: Personal receipt tracker for rental properties

You are helping me design and build a small personal-use app. Before writing any code, review this brief critically. You are expected to push back on any design decision here that you think is wrong, over-complicated, or under-specified, and to ask clarifying questions during the design process. Do not treat this document as final instructions - treat it as a starting position from a technically strong client. Challenge it where warranted, then we agree on a design, then we build.

## What the app does

I photograph paper receipts for expenses on my two rental properties, enter basic details, and the app:

- Saves the photo to a directory on the server (Docker bind mount, backed by my Unraid array)
- Appends a row to the correct Google Sheet for that property

Captured per receipt: photo, date, amount, category, short description, and which property it belongs to.

This is for personal use only, on my private network behind an existing Nginx reverse proxy that terminates HTTPS. No user accounts, no multi-tenancy, no public exposure. Keep it simple and boring.

## Tech stack (starting position - challenge if you disagree)

- Backend: Python + FastAPI, one Docker container, also serving the built frontend as static files so there is no CORS
- Frontend: vanilla TypeScript + Vite, single page, installable PWA (manifest + minimal service worker so it gets a home screen icon; offline support is NOT required)
- Camera: `<input type="file" accept="image/*" capture="environment">` - native Android camera app, no getUserMedia
- Google Sheets: service account + gspread; the JSON key is mounted into the container, never baked into the image or committed
- Storage: photos written under a bind-mounted path, organized by property and month, e.g. `/data/photos/{property}/{YYYY-MM}/{YYYY-MM-DD}-{slug-of-description}.jpg`
- Config via environment variables: spreadsheet IDs per property, photo root path, later the VLM endpoint
- HTTPS, auth, and network access are handled outside the app (Nginx + Tailscale). The app listens on plain HTTP on one port.

## Build in three stages

Deliver working, testable software at the end of each stage. Do not start a later stage until I have signed off on the previous one.

### Stage one - capture and store

- PWA shell with property selector (two properties, names configurable) and camera capture
- Photo preview and retake before submitting
- Backend endpoint that receives the photo plus property, writes it to the correct directory with the naming convention
- Downscale/re-encode the image server-side to a sensible size (receipts do not need 12 MP) but keep quality high enough for OCR later
- Basic success/error feedback in the UI

### Stage two - metadata and Google Sheets

- Form fields: date (default today), amount, category (dropdown, list below), short description
- On confirm, and only on confirm: append the row to the property's spreadsheet and save the photo. A retaken or abandoned photo must never create a row or leave an orphaned file
- Each property has its own spreadsheet (same column format). Within each spreadsheet there is one tab per calendar year; the app picks the tab from the receipt date and must handle the tab not existing yet (propose: create it with a header row)
- Proposed columns - challenge or refine: Date | Amount | Category | Description | Photo filename | Entered at
- Store the photo filename in the row so a receipt can be traced back to its image

### Stage three - AI extraction

- After photo capture, the backend sends the (downscaled) image to a local VLM via an OpenAI-compatible chat completions endpoint (Lemonade Server running Qwen3-VL on my LAN; endpoint and model name via env vars)
- The VLM extracts date, amount, and suggests a category from the fixed list plus a one-line description; response must be strict JSON
- Extracted values pre-fill the form; I always review and confirm before anything is written
- If the VLM endpoint is down or slow (timeout of a few seconds), the form simply comes up empty - extraction is a convenience, never a dependency

## Expense categories

Fixed dropdown list based on the CRA T776 rental expense lines:

- Advertising
- Insurance
- Interest and bank charges
- Office expenses
- Professional fees (legal and accounting)
- Management and administration fees
- Repairs and maintenance
- Property taxes
- Travel
- Utilities
- Motor vehicle expenses
- Other expenses
- Capital expense (CCA)

The last item is not a T776 operating expense line; it is there so capital items (appliances, renovations) can be flagged for separate CCA treatment at tax time. If you think this should be modeled differently (e.g. a current/capital toggle instead of a category), raise it during design.

## Engineering expectations

- Small and readable beats clever. This should stay a codebase one person can fully understand in an evening
- Type hints and Pydantic models on the backend; strict TypeScript on the frontend
- A `docker-compose.yml` I can adapt to an Unraid template, with all mounts and env vars documented in the README
- README covering: Google Cloud service account setup, sharing the spreadsheets with the service account, Nginx location block example, and env var reference
- Sensible error handling: a failed Sheets append must not lose the photo or the entered data; tell me what happened and let me retry
- No database unless you can convince me one is needed. The spreadsheets and the filesystem are the source of truth
- Tests where they pay for themselves (filename generation, tab selection by date, VLM JSON parsing) - do not chase coverage

Start by reviewing this brief and telling me what you would change, what is unclear, and what decisions I have not thought about (I expect there are several, e.g. duplicate submissions, currency handling, what happens on December receipts entered in January). Then propose the Stage one design.