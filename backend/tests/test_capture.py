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


def test_capture_rejects_non_image_blob(monkeypatch, tmp_path):
    """Regression test: non-image blobs should be rejected with 400, not swallowed as 500."""
    client, _ = _client(monkeypatch, tmp_path)
    bad_blob = io.BytesIO(b"this is not an image")
    r = client.post("/api/capture",
                    data={"property": "house-a"},
                    files={"photo": ("bad.jpg", bad_blob, "image/jpeg")})
    assert r.status_code == 400
    assert "Unreadable image" in r.json()["detail"]


def test_capture_prefills_from_extractor(monkeypatch, tmp_path):
    from app.models import ReceiptFields
    class StubExtractor:
        async def extract(self, image_bytes):
            return ReceiptFields(amount=9.99, category="Travel", description="Taxi")
    client, _ = _client(monkeypatch, tmp_path)
    from app.deps import get_extractor
    from app.main import app
    app.dependency_overrides[get_extractor] = lambda: StubExtractor()
    r = client.post("/api/capture", data={"property": "house-a"},
                    files={"photo": ("r.jpg", _upload(), "image/jpeg")})
    app.dependency_overrides.clear()
    body = r.json()
    assert body["fields"]["amount"] == 9.99
    assert body["fields"]["category"] == "Travel"
