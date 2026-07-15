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
