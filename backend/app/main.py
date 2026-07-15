from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import capture, meta, submit

app = FastAPI(title="Receipt Tracker")
app.include_router(meta.router)
app.include_router(capture.router)
app.include_router(submit.router)

# Serve the built frontend (mounted last so /api and /health win).
_frontend = Path(__file__).resolve().parent.parent / "static"
if _frontend.is_dir():
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="static")
