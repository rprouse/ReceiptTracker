# Design addendum: Stage 2 Google Sheets writing

**Date:** 2026-07-14
**Status:** Approved for planning
**Amends:** `docs/superpowers/specs/2026-07-13-receipt-tracker-design.md`

## Why this addendum

The base design assumed the backend would **append** a row to a year tab and
**create a missing tab with just a header row**. The real spreadsheets don't fit
that: each is a copy of a sheet used manually, already populated, with a
**summary table to the right of the data**. Appending or inserting rows would
shift or break that summary table. This addendum replaces the Sheets-writing
mechanics accordingly. Everything else in Stage 2 (metadata form, `/api/submit`
flow ordering, sidecar/outbox, retry, double-submit guard, `/api/config`,
storage finalize & naming) is unchanged from the base design.

## Category list (short names)

The fixed 13-item category list is replaced with short labels (already applied in
`backend/app/categories.py`). Order is preserved; the last item still flags
capital items for CCA:

```
Advertising · Insurance · Interest · Office expenses · Professional fees ·
Management · Maintenance · Property taxes · Travel · Utilities ·
Motor vehicle · Other · Capital expense
```

These strings are written verbatim into the Sheet's `Category` column. If a
property's summary table aggregates by category label (e.g. `SUMIF`), these
labels must match what the summary references — the user maintains the sheets
and has chosen these deliberately.

**Data validation on the Category column (hard requirement).** The `Category`
column has a data-validation dropdown. Data validation is a UI-entry constraint
only — the Sheets API writes values regardless, and even a "Reject input" rule
does not block a programmatic write. So the write mechanics are unaffected.
However, the 13 labels above **must exactly match the dropdown's allowed values,
character-for-character**; otherwise the written cell shows a validation-warning
flag and any summary formula keyed on those values misses the row. The dropdown
lists in every property sheet must be kept in sync with this list.

## Sheet layout (assumptions the code relies on)

Per property spreadsheet:

- **One tab per calendar year**, tab **title is the 4-digit year** (e.g. `2026`).
- **Row 1 is the header:** `Date | Amount | Category | Description | Photo filename | Entered at`, occupying **columns A–F**.
- **Data starts at row 2.**
- A **summary table sits to the right of column F, separated by a spacer
  column.** The backend therefore only ever reads, writes, or clears **columns
  A–F**, and never touches the summary.

The header order/spelling in the sheets must match the six columns above.

## Writing a row (replaces "append")

1. Open the spreadsheet for the submitted `property`; select the worksheet whose
   **title equals the receipt year** (`YYYY` from the receipt date). If it does
   not exist, create it (see next section).
2. Read **column A (Date)** from row 2 downward. The target row `r` is the
   **first row whose Date cell is empty**.
3. Write the six values into range `A{r}:F{r}` with a **single ranged cell
   update** — *not* `append_row` and *not* `insert_row`. This writes into
   existing grid cells, so no rows are inserted and the summary table is never
   shifted.
4. Use value input option **`USER_ENTERED`** so `Amount` lands as a real number
   (the column sums correctly) and `Date` coerces to a real date in the column's
   format. `Photo filename` and `Category` are plain text; `Entered at` is the
   ISO timestamp string.

Cell values written to `A{r}:F{r}`:

| Col | Value |
|-----|-------|
| A | receipt date, `YYYY-MM-DD` |
| B | amount, positive number, two decimals |
| C | category (one of the 13 short labels) |
| D | description (trimmed, non-empty) |
| E | final photo filename `F` |
| F | `Entered at` — ISO timestamp in `America/Edmonton` |

## Creating a missing year tab (replaces "blank tab + header")

A blank new tab would lack the summary table, so instead:

1. Find the **latest existing year tab** (the highest numeric title) and
   **duplicate** it. The copy carries over the header row *and* the summary-table
   formulas.
2. **Clear the data region** `A2:F<lastRow>` on the copy, clearing **values
   only** (not formatting or data validation), leaving row 1 (header), the
   summary table, and the Category-column dropdown intact.
3. **Rename** the copy to the new 4-digit year.

Duplicating a tab copies its data-validation rules, so a newly created year tab
keeps the Category dropdown automatically; a values-only clear preserves that
dropdown on the emptied cells.

**Assumption to verify against the real sheets:** the summary-table formulas use
references that remain valid in a duplicated tab (they reference their own tab's
columns, not another tab by name). If a real sheet violates this, revisit before
relying on unattended tab creation.

## Submit flow (ordering unchanged)

The base design's ordering is preserved; only the "append" step's mechanics
change:

```
validate → write /data/pending/{id}.json sidecar
         → select year tab (create by duplicate-and-clear if missing)
         → write row (first-empty-Date-row cell update)
             success → move {id}.jpg → PHOTO_ROOT/{property}/{YYYY-MM}/F ; delete sidecar
             failure → leave {id}.jpg + {id}.json in /data/pending (nothing lost)
```

Append-before-move is retained: the photo stays in the durable outbox until the
Sheet write confirms.

## Concurrency

Locating the first-empty Date row and then writing it is not atomic. This is
acceptable: the app is single-user, and the client-side double-submit guard plus
capture-only scope make a racing double-write a practically non-issue (a stray
duplicate is a one-line manual fix in the Sheet, as already noted in the base
design's durability analysis).

## Service-account credentials (Stage 2 deliverable)

Google Sheets access uses a service account. The README must document, and Stage
2 must make testable, the following:

**Google Cloud setup**
1. Create/select a project; enable the **Google Sheets API** (the only API
   needed — sheets are shared explicitly, so Drive API is not required).
2. Create a **service account**; create a **JSON key** and download it — this is
   `service-account.json`.
3. Copy the service account's email (`…@<project>.iam.gserviceaccount.com`).
4. **Share each property spreadsheet** with that email as **Editor**.

**File placement**
- **Local dev (Windows):** save as `backend/service-account.json`; point
  `GOOGLE_APPLICATION_CREDENTIALS` at that path when running uvicorn locally.
- **Docker / Unraid:** place at
  `/mnt/user/appdata/receipts/service-account.json`; compose mounts it read-only
  to `/secrets/service-account.json`, which matches the `.env` value.

**Never committed:** `service-account*.json` and `credentials*.json` are
gitignored at any path (verified with `git check-ignore`); `.env` and `/data/`
are likewise ignored.

**Local-config nuance to resolve in the plan:** `Settings` loads `env_file=".env"`
relative to the current working directory, while the repo `.env` lives at the
repo root and the documented dev command runs uvicorn from `backend/`. The plan
must specify how local runs pick up `PROPERTIES` and `GOOGLE_APPLICATION_CREDENTIALS`
(e.g. inline env vars, running from the repo root, or a `backend/.env`), so Sheets
testing works outside Docker.

## Testing focus (additions to the base design)

- First-empty-Date-row detection: empty tab (writes row 2), partially filled tab,
  and a tab where earlier rows have blank non-Date cells (still keyed off Date).
- Ranged write targets exactly `A{r}:F{r}` and never calls append/insert.
- Year-tab selection by receipt date (incl. December-entered-in-January → prior
  year), and duplicate-and-clear creation of a missing year tab.
- Sheets access is exercised behind a threadpool; blocking `gspread` calls do not
  stall the event loop.
