from functools import lru_cache
from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import Settings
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


def now_iso(tz: str) -> str:
    return datetime.now(ZoneInfo(tz)).isoformat(timespec="seconds")
