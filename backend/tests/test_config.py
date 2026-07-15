import json
from pathlib import Path
from app.config import Settings

def _env(monkeypatch, **kw):
    for k, v in kw.items():
        monkeypatch.setenv(k, v)

def test_properties_parsed_from_json_env(monkeypatch):
    props = [{"key": "house-a", "name": "House A", "spreadsheet_id": "SID1"}]
    _env(monkeypatch, PHOTO_ROOT="/data/photos", PENDING_ROOT="/data/pending",
         PROPERTIES=json.dumps(props))
    s = Settings()
    assert len(s.properties) == 1
    assert s.properties[0].name == "House A"
    assert s.property_by_key("house-a").spreadsheet_id == "SID1"

def test_defaults(monkeypatch):
    _env(monkeypatch, PHOTO_ROOT="/data/photos", PENDING_ROOT="/data/pending",
         PROPERTIES="[]")
    s = Settings()
    assert s.tz == "America/Edmonton"
    assert s.vlm_enabled is False
    assert s.vlm_timeout == 30.0
    assert s.property_by_key("nope") is None
    assert isinstance(s.photo_root, Path)
