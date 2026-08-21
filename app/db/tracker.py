"""
SQLite-backed application tracker.

Database is stored at ./data/tracker.db (created automatically).

Schema:
  applications — one row per tracked job application
"""

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import List, Optional

DB_PATH = Path(os.getenv("TRACKER_DB", "data/tracker.db"))

STATUSES = ["bookmarked", "applied", "interviewing", "offer", "rejected", "withdrawn"]

CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS applications (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title           TEXT    NOT NULL,
    company         TEXT    NOT NULL,
    location        TEXT,
    url             TEXT    UNIQUE,
    work_type       TEXT,
    status          TEXT    NOT NULL DEFAULT 'bookmarked',
    score           INTEGER,
    date_added      TEXT    NOT NULL,
    date_applied    TEXT,
    date_replied    TEXT,
    date_deadline   TEXT,
    notes           TEXT,
    ai_summary        TEXT,
    ai_cover_letter   TEXT,
    ai_keywords       TEXT,
    ai_cv_suggestions TEXT,
    is_active         INTEGER NOT NULL DEFAULT 1
);
"""

_MIGRATIONS = [
    "ALTER TABLE applications ADD COLUMN ai_summary TEXT",
    "ALTER TABLE applications ADD COLUMN ai_cover_letter TEXT",
    "ALTER TABLE applications ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1",
    "ALTER TABLE applications ADD COLUMN ai_keywords TEXT",
    "ALTER TABLE applications ADD COLUMN ai_cv_suggestions TEXT",
    "ALTER TABLE applications ADD COLUMN date_deadline TEXT",
    "ALTER TABLE applications ADD COLUMN ai_salary TEXT",
    "ALTER TABLE applications ADD COLUMN ai_salary_estimated INTEGER DEFAULT 0",
    "ALTER TABLE applications ADD COLUMN description TEXT",
]


@contextmanager
def _conn():
    DB_PATH.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        con.execute(CREATE_TABLE)
        for sql in _MIGRATIONS:
            try:
                con.execute(sql)
            except sqlite3.OperationalError:
                pass  # column already exists
        con.commit()
        yield con
        con.commit()
    finally:
        con.close()


# ---------------------------------------------------------------------------
# Write operations
# ---------------------------------------------------------------------------

def add(
    title: str,
    company: str,
    location: str = "",
    url: str = "",
    work_type: str = "",
    status: str = "bookmarked",
    score: Optional[int] = None,
    notes: str = "",
    date_deadline: str = "",
    ai_summary: Optional[str] = None,
    ai_cover_letter: Optional[str] = None,
    ai_keywords: Optional[str] = None,
    ai_cv_suggestions: Optional[str] = None,
    ai_salary: Optional[str] = None,
    ai_salary_estimated: int = 0,
    description: Optional[str] = None,
) -> int:
    """Insert a new application. Returns the new row id."""
    with _conn() as con:
        cur = con.execute(
            """INSERT INTO applications
               (title, company, location, url, work_type, status, score, date_added, notes,
                date_deadline, ai_summary, ai_cover_letter, ai_keywords, ai_cv_suggestions,
                ai_salary, ai_salary_estimated, description)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (title, company, location, url, work_type, status, score, date.today().isoformat(),
             notes, date_deadline or None, ai_summary, ai_cover_letter, ai_keywords, ai_cv_suggestions,
             ai_salary, int(ai_salary_estimated), description),
        )
        return cur.lastrowid


def set_status(app_id: int, status: str) -> bool:
    """Update status. Sets date_applied or date_replied as appropriate."""
    if status not in STATUSES:
        raise ValueError(f"Invalid status '{status}'. Choose from: {', '.join(STATUSES)}")

    today = date.today().isoformat()
    with _conn() as con:
        if status == "applied":
            con.execute(
                "UPDATE applications SET status = ?, date_applied = ? WHERE id = ?",
                (status, today, app_id),
            )
        elif status in ("interviewing", "offer", "rejected"):
            con.execute(
                "UPDATE applications SET status = ?, date_replied = ? WHERE id = ?",
                (status, today, app_id),
            )
        else:
            con.execute(
                "UPDATE applications SET status = ? WHERE id = ?",
                (status, app_id),
            )
        return con.total_changes > 0


def add_note(app_id: int, note: str) -> bool:
    """Append a timestamped note to an application."""
    stamped = f"[{date.today().isoformat()}] {note}"
    with _conn() as con:
        row = con.execute("SELECT notes FROM applications WHERE id = ?", (app_id,)).fetchone()
        if not row:
            return False
        existing = row["notes"] or ""
        updated = f"{existing}\n{stamped}".strip()
        con.execute("UPDATE applications SET notes = ? WHERE id = ?", (updated, app_id))
        return True


def update_ai(app_id: int, score: Optional[int],
              summary: Optional[List[str]], cover_letter: Optional[str],
              keywords: Optional[List[str]] = None,
              cv_suggestions: Optional[List[str]] = None,
              salary: Optional[str] = None,
              salary_estimated: bool = False,
              description: Optional[str] = None) -> bool:
    with _conn() as con:
        con.execute(
            """UPDATE applications
               SET score = ?, ai_summary = ?, ai_cover_letter = ?,
                   ai_keywords = ?, ai_cv_suggestions = ?,
                   ai_salary = ?, ai_salary_estimated = ?,
                   description = COALESCE(?, description)
               WHERE id = ?""",
            (score, json.dumps(summary) if summary else None, cover_letter,
             json.dumps(keywords) if keywords else None,
             json.dumps(cv_suggestions) if cv_suggestions else None,
             salary, int(salary_estimated),
             description, app_id),
        )
        return con.total_changes > 0


def update(app_id: int, title: str, company: str, location: str,
           url: str, work_type: str, date_deadline: str = "") -> bool:
    with _conn() as con:
        con.execute(
            """UPDATE applications
               SET title = ?, company = ?, location = ?, url = ?, work_type = ?, date_deadline = ?
               WHERE id = ?""",
            (title, company, location, url, work_type, date_deadline or None, app_id),
        )
        return con.total_changes > 0


def deactivate(app_id: int) -> bool:
    """Mark an application as inactive (soft delete). The URL stays in the DB
    so re-scraping the same job won't re-add it to the tracker."""
    with _conn() as con:
        con.execute("UPDATE applications SET is_active = 0 WHERE id = ?", (app_id,))
        return con.total_changes > 0


def deactivate_many(ids: List[int]) -> int:
    """Soft-delete multiple applications at once. Returns count deactivated."""
    if not ids:
        return 0
    placeholders = ",".join("?" * len(ids))
    with _conn() as con:
        con.execute(
            f"UPDATE applications SET is_active = 0 WHERE id IN ({placeholders})", ids
        )
        return con.total_changes


def restore(app_id: int) -> bool:
    """Re-activate a previously deactivated application."""
    with _conn() as con:
        con.execute("UPDATE applications SET is_active = 1 WHERE id = ?", (app_id,))
        return con.total_changes > 0


def update_ai_by_url(url: str, score, ai_summary, ai_cover_letter,
                     ai_keywords, ai_cv_suggestions,
                     ai_salary=None, ai_salary_estimated=0,
                     description=None) -> bool:
    """Update AI fields for an existing row matched by URL. Values are raw strings (JSON-encoded lists)."""
    with _conn() as con:
        con.execute(
            """UPDATE applications
               SET score = ?, ai_summary = ?, ai_cover_letter = ?,
                   ai_keywords = ?, ai_cv_suggestions = ?,
                   ai_salary = ?, ai_salary_estimated = ?,
                   description = COALESCE(?, description)
               WHERE url = ? AND is_active = 1""",
            (score, ai_summary, ai_cover_letter, ai_keywords, ai_cv_suggestions,
             ai_salary, int(ai_salary_estimated) if ai_salary_estimated is not None else 0,
             description, url),
        )
        return con.total_changes > 0


def update_description(app_id: int, description: str) -> bool:
    """Store the fetched job posting text for a tracked application."""
    with _conn() as con:
        con.execute("UPDATE applications SET description = ? WHERE id = ?",
                    (description, app_id))
        return con.total_changes > 0


def reactivate_if_deleted(url: str) -> Optional[int]:
    """If a URL exists with is_active=0, re-activate it and return its id.
    Returns None if the URL doesn't exist or is already active."""
    if not url:
        return None
    with _conn() as con:
        row = con.execute(
            "SELECT id, is_active FROM applications WHERE url = ?", (url,)
        ).fetchone()
        if row and row["is_active"] == 0:
            con.execute("UPDATE applications SET is_active = 1 WHERE id = ?", (row["id"],))
            return row["id"]
        return None


def set_deadline(app_id: int, deadline: str) -> bool:
    """Set the application deadline date (YYYY-MM-DD). Pass empty string to clear."""
    with _conn() as con:
        con.execute("UPDATE applications SET date_deadline = ? WHERE id = ?",
                    (deadline or None, app_id))
        return con.total_changes > 0


# ---------------------------------------------------------------------------
# Read operations
# ---------------------------------------------------------------------------

def list_applied_months() -> List[str]:
    """Return distinct YYYY-MM strings where date_applied is set, newest first."""
    with _conn() as con:
        rows = con.execute(
            "SELECT DISTINCT strftime('%Y-%m', date_applied) AS m "
            "FROM applications WHERE date_applied IS NOT NULL AND is_active = 1 ORDER BY m DESC"
        ).fetchall()
        return [r["m"] for r in rows if r["m"]]


_SORT_ORDERS = {
    "score":    "score DESC NULLS LAST, date_added DESC",
    "company":  "company ASC, date_added DESC",
    "deadline": "CASE WHEN date_deadline IS NULL THEN 1 ELSE 0 END, date_deadline ASC",
    "added":    "date_added DESC",
}


def list_all(status_filter: Optional[str] = None,
             month_filter: Optional[str] = None,
             sort: Optional[str] = None) -> List[sqlite3.Row]:
    clauses, params = ["is_active = 1"], []
    if status_filter:
        clauses.append("status = ?")
        params.append(status_filter)
    if month_filter:
        clauses.append("strftime('%Y-%m', date_applied) = ?")
        params.append(month_filter)
    where = f"WHERE {' AND '.join(clauses)}"
    order = _SORT_ORDERS.get(sort or "", _SORT_ORDERS["added"])
    with _conn() as con:
        return con.execute(
            f"SELECT * FROM applications {where} ORDER BY {order}", params
        ).fetchall()


def get(app_id: int) -> Optional[sqlite3.Row]:
    """Return a single application by id regardless of active state."""
    with _conn() as con:
        return con.execute(
            "SELECT * FROM applications WHERE id = ?", (app_id,)
        ).fetchone()
