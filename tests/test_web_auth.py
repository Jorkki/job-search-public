"""
Tests for the fail-closed HTTP Basic Auth guard on the tracker web UI.

The guard must never silently disable itself: unless TRACKER_DEV=1 is set,
missing TRACKER_USER/TRACKER_PASS returns 503 rather than serving the UI open.
"""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACKER_DB", str(tmp_path / "tracker.db"))
    # Start each test from a clean auth-env slate
    for var in ("TRACKER_DEV", "TRACKER_USER", "TRACKER_PASS"):
        monkeypatch.delenv(var, raising=False)
    import app.db.tracker as tracker
    monkeypatch.setattr(tracker, "DB_PATH", tmp_path / "tracker.db")
    from app.web.main import app
    return TestClient(app), monkeypatch


def test_prod_without_credentials_fails_closed(client):
    c, _ = client
    assert c.get("/").status_code == 503


def test_prod_with_credentials_requires_auth_header(client):
    c, mp = client
    mp.setenv("TRACKER_USER", "user")
    mp.setenv("TRACKER_PASS", "pw")
    assert c.get("/").status_code == 401


def test_prod_with_correct_credentials_allows(client):
    c, mp = client
    mp.setenv("TRACKER_USER", "user")
    mp.setenv("TRACKER_PASS", "pw")
    assert c.get("/", auth=("user", "pw")).status_code == 200


def test_prod_with_wrong_credentials_rejected(client):
    c, mp = client
    mp.setenv("TRACKER_USER", "user")
    mp.setenv("TRACKER_PASS", "pw")
    assert c.get("/", auth=("user", "nope")).status_code == 401


def test_dev_mode_disables_auth(client):
    c, mp = client
    mp.setenv("TRACKER_DEV", "1")
    assert c.get("/").status_code == 200


def test_partial_credentials_still_fail_closed(client):
    c, mp = client
    mp.setenv("TRACKER_USER", "user")  # PASS deliberately unset
    assert c.get("/").status_code == 503
