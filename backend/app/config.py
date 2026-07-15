from pathlib import Path
from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict


class Property(BaseModel):
    key: str
    name: str
    spreadsheet_id: str


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    photo_root: Path
    pending_root: Path
    tz: str = "America/Edmonton"
    google_application_credentials: Path | None = None
    properties: list[Property] = []

    vlm_enabled: bool = False
    vlm_endpoint: str | None = None
    vlm_model: str | None = None
    vlm_api_key: str | None = None
    vlm_timeout: float = 30.0   # was 5.0; local VLM inference on an image is slow

    def property_by_key(self, key: str) -> Property | None:
        return next((p for p in self.properties if p.key == key), None)
