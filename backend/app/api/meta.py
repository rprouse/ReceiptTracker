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
