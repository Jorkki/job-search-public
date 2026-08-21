"""The /healthz liveness probe must be unauthenticated and return 200."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACKER_DB", str(tmp_path / "tracker.db"))
    import app.db.tracker as tracker
    monkeypatch.setattr(tracker, "DB_PATH", tmp_path / "tracker.db")
    from app.web.main import app
    return TestClient(app)


def test_healthz_ok_without_auth(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
