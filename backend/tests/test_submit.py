import io, json
from PIL import Image
from fastapi.testclient import TestClient


class FakeAppender:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []
    def append_receipt(self, spreadsheet_id, receipt_date, row):
        if self.fail:
            raise RuntimeError("Sheets down")
        self.calls.append((spreadsheet_id, receipt_date, row))


def _setup(monkeypatch, tmp_path, appender):
    props = [{"key": "burma-rd", "name": "Burma Rd", "spreadsheet_id": "SID"}]
    monkeypatch.setenv("PHOTO_ROOT", str(tmp_path / "photos"))
    monkeypatch.setenv("PENDING_ROOT", str(tmp_path / "pending"))
    monkeypatch.setenv("PROPERTIES", json.dumps(props))
    from app.deps import get_settings, get_appender
    get_settings.cache_clear()
    from app.main import app
    app.dependency_overrides[get_appender] = lambda: appender
    return TestClient(app), tmp_path


def _capture(client) -> str:
    buf = io.BytesIO(); Image.new("RGB", (900, 700), (1, 2, 3)).save(buf, "JPEG"); buf.seek(0)
    r = client.post("/api/capture", data={"property": "burma-rd"},
                    files={"photo": ("r.jpg", buf, "image/jpeg")})
    return r.json()["id"]


def _payload(id):
    return {"id": id, "property": "burma-rd", "date": "2025-12-14",
            "amount": 42.5, "category": "Utilities", "description": "Gas bill"}


def test_submit_writes_row_and_finalizes(monkeypatch, tmp_path):
    appender = FakeAppender()
    client, root = _setup(monkeypatch, tmp_path, appender)
    id = _capture(client)
    r = client.post("/api/submit", json=_payload(id))
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["filename"] == "2025-12-14-gas-bill.jpg"
    _, _, row = appender.calls[0]
    assert row[1] == 42.5 and row[4] == "2025-12-14-gas-bill.jpg"
    final = root / "photos" / "burma-rd" / "2025-12" / "2025-12-14-gas-bill.jpg"
    assert final.exists()
    assert not (root / "pending" / f"{id}.jpg").exists()
    assert not (root / "pending" / f"{id}.json").exists()


def test_submit_failure_keeps_outbox(monkeypatch, tmp_path):
    appender = FakeAppender(fail=True)
    client, root = _setup(monkeypatch, tmp_path, appender)
    id = _capture(client)
    r = client.post("/api/submit", json=_payload(id))
    assert r.status_code == 502
    assert r.json()["ok"] is False
    assert (root / "pending" / f"{id}.jpg").exists()
    assert (root / "pending" / f"{id}.json").exists()


def test_submit_unknown_id_is_404(monkeypatch, tmp_path):
    client, _ = _setup(monkeypatch, tmp_path, FakeAppender())
    r = client.post("/api/submit", json=_payload("0123456789abcdef"))
    assert r.status_code == 404


def test_submit_unknown_property_is_400(monkeypatch, tmp_path):
    client, _ = _setup(monkeypatch, tmp_path, FakeAppender())
    r = client.post("/api/submit", json={**_payload("0123456789abcdef"), "property": "ghost"})
    assert r.status_code == 400
