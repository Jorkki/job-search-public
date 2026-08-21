"""
Unit tests for app.db.tracker — all run against a tmp SQLite file.

Each test gets a fresh DB via the `db` fixture which patches DB_PATH.
"""

import pytest

import app.db.tracker as tracker


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    """Redirect DB_PATH to a throwaway file for every test."""
    monkeypatch.setattr(tracker, "DB_PATH", tmp_path / "tracker.db")


def _add(**kwargs):
    defaults = dict(title="Engineer", company="Acme", url="https://example.com/1")
    defaults.update(kwargs)
    return tracker.add(**defaults)


# ---------------------------------------------------------------------------
# add / get
# ---------------------------------------------------------------------------

class TestAddGet:
    def test_add_and_get(self):
        job_id = _add(title="Data Lead", company="FinnCorp")
        row = tracker.get(job_id)
        assert row["title"] == "Data Lead"
        assert row["company"] == "FinnCorp"
        assert row["status"] == "bookmarked"

    def test_add_returns_unique_ids(self):
        id1 = _add(url="https://example.com/a")
        id2 = _add(url="https://example.com/b")
        assert id1 != id2

    def test_get_nonexistent_returns_none(self):
        assert tracker.get(9999) is None


# ---------------------------------------------------------------------------
# list_all
# ---------------------------------------------------------------------------

class TestListAll:
    def test_active_only(self):
        id1 = _add(url="https://example.com/1")
        id2 = _add(url="https://example.com/2")
        tracker.deactivate(id2)
        rows = tracker.list_all()
        ids = [r["id"] for r in rows]
        assert id1 in ids
        assert id2 not in ids

    def test_status_filter(self):
        id1 = _add(url="https://example.com/1", status="bookmarked")
        id2 = _add(url="https://example.com/2", status="applied")
        rows = tracker.list_all(status_filter="applied")
        ids = [r["id"] for r in rows]
        assert id2 in ids
        assert id1 not in ids

    def test_sort_score_desc_nulls_last(self):
        id_high = _add(url="https://example.com/1")
        id_low  = _add(url="https://example.com/2")
        id_null = _add(url="https://example.com/3")
        tracker.update_ai(id_high, score=90, summary=[], cover_letter=None)
        tracker.update_ai(id_low,  score=40, summary=[], cover_letter=None)
        rows = tracker.list_all(sort="score")
        ids = [r["id"] for r in rows]
        assert ids.index(id_high) < ids.index(id_low)
        assert ids.index(id_low) < ids.index(id_null)

    def test_sort_company_asc(self):
        id_z = _add(url="https://example.com/1", company="Zebra")
        id_a = _add(url="https://example.com/2", company="Alpha")
        rows = tracker.list_all(sort="company")
        companies = [r["company"] for r in rows]
        assert companies.index("Alpha") < companies.index("Zebra")


# ---------------------------------------------------------------------------
# set_status
# ---------------------------------------------------------------------------

class TestSetStatus:
    def test_applied_stamps_date_applied(self):
        job_id = _add()
        tracker.set_status(job_id, "applied")
        row = tracker.get(job_id)
        assert row["date_applied"] is not None
        assert row["date_replied"] is None

    def test_rejected_stamps_date_replied(self):
        job_id = _add()
        tracker.set_status(job_id, "rejected")
        row = tracker.get(job_id)
        assert row["date_replied"] is not None

    def test_invalid_status_raises(self):
        job_id = _add()
        with pytest.raises(ValueError):
            tracker.set_status(job_id, "banana")


# ---------------------------------------------------------------------------
# add_note
# ---------------------------------------------------------------------------

class TestAddNote:
    def test_first_note(self):
        job_id = _add()
        tracker.add_note(job_id, "First note")
        row = tracker.get(job_id)
        assert "First note" in row["notes"]

    def test_second_note_appended(self):
        job_id = _add()
        tracker.add_note(job_id, "Note A")
        tracker.add_note(job_id, "Note B")
        row = tracker.get(job_id)
        assert "Note A" in row["notes"]
        assert "Note B" in row["notes"]


# ---------------------------------------------------------------------------
# deactivate / restore / reactivate_if_deleted
# ---------------------------------------------------------------------------

class TestDeactivate:
    def test_soft_delete_hides_row(self):
        job_id = _add()
        tracker.deactivate(job_id)
        assert job_id not in [r["id"] for r in tracker.list_all()]

    def test_restore_brings_row_back(self):
        job_id = _add()
        tracker.deactivate(job_id)
        tracker.restore(job_id)
        assert job_id in [r["id"] for r in tracker.list_all()]

    def test_reactivate_if_deleted_returns_id(self):
        url = "https://example.com/reactivate"
        job_id = _add(url=url)
        tracker.deactivate(job_id)
        result = tracker.reactivate_if_deleted(url)
        assert result == job_id
        assert job_id in [r["id"] for r in tracker.list_all()]

    def test_reactivate_if_deleted_active_row_returns_none(self):
        url = "https://example.com/active"
        _add(url=url)
        assert tracker.reactivate_if_deleted(url) is None

    def test_deactivate_many(self):
        id1 = _add(url="https://example.com/1")
        id2 = _add(url="https://example.com/2")
        id3 = _add(url="https://example.com/3")
        tracker.deactivate_many([id1, id2])
        active = [r["id"] for r in tracker.list_all()]
        assert id1 not in active
        assert id2 not in active
        assert id3 in active


# ---------------------------------------------------------------------------
# update_ai — COALESCE behaviour
# ---------------------------------------------------------------------------

class TestUpdateAi:
    def test_sets_description(self):
        job_id = _add()
        tracker.update_ai(job_id, score=75, summary=["Good fit"], cover_letter=None,
                          description="Full job text here.")
        assert tracker.get(job_id)["description"] == "Full job text here."

    def test_coalesce_does_not_overwrite_existing_description(self):
        job_id = _add()
        tracker.update_ai(job_id, score=75, summary=[], cover_letter=None,
                          description="Original text.")
        tracker.update_ai(job_id, score=80, summary=[], cover_letter=None,
                          description=None)
        assert tracker.get(job_id)["description"] == "Original text."

    def test_sets_salary_and_estimated_flag(self):
        job_id = _add()
        tracker.update_ai(job_id, score=70, summary=[], cover_letter=None,
                          salary="€60–80k/yr", salary_estimated=True)
        row = tracker.get(job_id)
        assert row["ai_salary"] == "€60–80k/yr"
        assert row["ai_salary_estimated"] == 1


# ---------------------------------------------------------------------------
# list_applied_months
# ---------------------------------------------------------------------------

class TestListAppliedMonths:
    def test_returns_months_for_applied_jobs(self):
        id1 = _add(url="https://example.com/1")
        id2 = _add(url="https://example.com/2")
        tracker.set_status(id1, "applied")
        tracker.set_status(id2, "applied")
        months = tracker.list_applied_months()
        assert len(months) >= 1
        assert all("-" in m for m in months)

    def test_excludes_non_applied(self):
        _add()
        assert tracker.list_applied_months() == []
