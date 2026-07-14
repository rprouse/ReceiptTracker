import io, json
from PIL import Image
from fastapi.testclient import TestClient


def _client(monkeypatch, tmp_path):
    props = [{"key": "house-a", "name": "House A", "spreadsheet_id": "SID"}]
    monkeypatch.setenv("PHOTO_ROOT", str(tmp_path / "photos"))
    monkeypatch.setenv("PENDING_ROOT", str(tmp_path / "pending"))
    monkeypatch.setenv("PROPERTIES", json.dumps(props))
    from app.deps import get_settings
    get_settings.cache_clear()
    from app.main import app
    return TestClient(app), tmp_path / "pending"


def _upload():
    buf = io.BytesIO()
    Image.new("RGB", (2500, 1200), (10, 20, 30)).save(buf, format="JPEG")
    buf.seek(0)
    return buf


def test_capture_saves_photo_and_returns_empty_fields(monkeypatch, tmp_path):
    client, pending = _client(monkeypatch, tmp_path)
    r = client.post("/api/capture",
                    data={"property": "house-a"},
                    files={"photo": ("r.jpg", _upload(), "image/jpeg")})
    assert r.status_code == 200
    body = r.json()
    assert body["id"]
    assert body["fields"] == {"date": None, "amount": None,
                              "category": None, "description": None}
    saved = pending / f"{body['id']}.jpg"
    assert saved.exists()
    from PIL import Image as I
    assert max(I.open(saved).size) == 2000  # downscaled


def test_capture_rejects_unknown_property(monkeypatch, tmp_path):
    client, _ = _client(monkeypatch, tmp_path)
    r = client.post("/api/capture",
                    data={"property": "ghost"},
                    files={"photo": ("r.jpg", _upload(), "image/jpeg")})
    assert r.status_code == 400
