import json
from fastapi.testclient import TestClient


def _client(monkeypatch, tmp_path):
    props = [{"key": "house-a", "name": "House A", "spreadsheet_id": "SID"}]
    monkeypatch.setenv("PHOTO_ROOT", str(tmp_path / "photos"))
    monkeypatch.setenv("PENDING_ROOT", str(tmp_path / "pending"))
    monkeypatch.setenv("PROPERTIES", json.dumps(props))
    from app.deps import get_settings
    get_settings.cache_clear()
    from app.main import app
    return TestClient(app)


def test_health(monkeypatch, tmp_path):
    r = _client(monkeypatch, tmp_path).get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_config_lists_properties_and_categories(monkeypatch, tmp_path):
    r = _client(monkeypatch, tmp_path).get("/api/config")
    body = r.json()
    assert body["properties"] == [{"key": "house-a", "name": "House A"}]
    assert len(body["categories"]) == 13
