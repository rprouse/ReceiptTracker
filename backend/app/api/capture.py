import logging

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from PIL import UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

from app.config import Settings
from app.deps import get_extractor, get_settings
from app.images import process_image
from app.models import CaptureResponse
from app.storage import save_pending

log = logging.getLogger("receipts.capture")

router = APIRouter()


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
    except (UnidentifiedImageError, OSError):
        log.warning("Image decode failed for property=%s", property, exc_info=True)
        raise HTTPException(status_code=400, detail="Unreadable image")
    id = await run_in_threadpool(save_pending, settings.pending_root, processed)
    fields = await extractor.extract(processed)
    return CaptureResponse(id=id, fields=fields)
