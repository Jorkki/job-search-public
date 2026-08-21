"""
Analysis cache — persists Claude AI results keyed by job URL.

Stored in data/analysis_cache.db so the same job is never analysed twice,
saving API tokens across repeated runs.
"""

import json
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import List, Optional

CACHE_DB = Path("data/analysis_cache.db")

_CREATE = """
CREATE TABLE IF NOT EXISTS analysis_cache (
    url          TEXT PRIMARY KEY,
    score        INTEGER,
    summary      TEXT,
    flags        TEXT,
    cover_letter TEXT,
    keywords     TEXT,
    cv_suggestions TEXT,
    cached_at    TEXT NOT NULL
);
"""

_MIGRATIONS = [
    "ALTER TABLE analysis_cache ADD COLUMN keywords TEXT",
    "ALTER TABLE analysis_cache ADD COLUMN cv_suggestions TEXT",
    "ALTER TABLE analysis_cache ADD COLUMN salary TEXT",
    "ALTER TABLE analysis_cache ADD COLUMN salary_estimated INTEGER DEFAULT 0",
    "ALTER TABLE analysis_cache ADD COLUMN description TEXT",
]


@contextmanager
def _conn():
    CACHE_DB.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(CACHE_DB)
    con.row_factory = sqlite3.Row
    try:
        con.execute(_CREATE)
        for sql in _MIGRATIONS:
            try:
                con.execute(sql)
            except sqlite3.OperationalError:
                pass
        con.commit()
        yield con
        con.commit()
    finally:
        con.close()


def get_cached(url: str) -> Optional[dict]:
    """Return stored analysis for this URL, or None if not cached."""
    with _conn() as con:
        row = con.execute(
            "SELECT * FROM analysis_cache WHERE url = ?", (url,)
        ).fetchone()
    if not row:
        return None
    return {
        "match_score":      row["score"],
        "summary":          json.loads(row["summary"])        if row["summary"]        else [],
        "flags":            json.loads(row["flags"])          if row["flags"]          else [],
        "cover_letter":     row["cover_letter"],
        "keywords":         json.loads(row["keywords"])       if row["keywords"]       else [],
        "cv_suggestions":   json.loads(row["cv_suggestions"]) if row["cv_suggestions"] else [],
        "salary":           row["salary"],
        "salary_estimated": bool(row["salary_estimated"]),
        "description":      row["description"],
    }


def save_cached(
    url: str,
    score: Optional[int],
    summary: List[str],
    flags: List[str],
    cover_letter: Optional[str],
    keywords: Optional[List[str]] = None,
    cv_suggestions: Optional[List[str]] = None,
    salary: Optional[str] = None,
    salary_estimated: bool = False,
    description: Optional[str] = None,
) -> None:
    """Persist analysis results so they can be reused on future runs."""
    with _conn() as con:
        con.execute(
            """INSERT OR REPLACE INTO analysis_cache
               (url, score, summary, flags, cover_letter, keywords, cv_suggestions,
                salary, salary_estimated, description, cached_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (url, score, json.dumps(summary), json.dumps(flags), cover_letter,
             json.dumps(keywords or []), json.dumps(cv_suggestions or []),
             salary, int(salary_estimated), description,
             date.today().isoformat()),
        )
