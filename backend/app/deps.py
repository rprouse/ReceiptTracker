from functools import lru_cache
from datetime import datetime
from zoneinfo import ZoneInfo

from app.categories import CATEGORIES
from app.config import Settings
from app.extraction import NullExtractor, OpenAICompatExtractor
from app.sheets import SheetsAppender, build_client


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_appender() -> SheetsAppender:
    settings = get_settings()
    if settings.google_application_credentials is None:
        raise RuntimeError("GOOGLE_APPLICATION_CREDENTIALS is not configured")
    return SheetsAppender(build_client(settings.google_application_credentials))


# NOTE: cached — a future test that enables the VLM for a real (non-overridden) call must call get_extractor.cache_clear().
@lru_cache
def get_extractor() -> NullExtractor | OpenAICompatExtractor:
    settings = get_settings()
    if not settings.vlm_enabled or not settings.vlm_endpoint or not settings.vlm_model:
        return NullExtractor()
    return OpenAICompatExtractor(
        endpoint=settings.vlm_endpoint, model=settings.vlm_model,
        api_key=settings.vlm_api_key, timeout=settings.vlm_timeout,
        categories=CATEGORIES)


def now_iso(tz: str) -> str:
    return datetime.now(ZoneInfo(tz)).isoformat(timespec="seconds")
