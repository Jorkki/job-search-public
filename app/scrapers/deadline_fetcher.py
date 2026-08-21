"""
Deadline fetcher — extracts application deadline dates from job listing pages.

Uses plain requests first; falls back to Playwright for JS-rendered pages.
Searches for Finnish/English deadline keywords near date patterns.
"""

import logging
import re
from datetime import date, datetime
from typing import Optional

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "fi-FI,fi;q=0.9,en;q=0.8",
}

KEYWORDS_FI = [
    "hakuaika päättyy",
    "viimeinen hakupäivä",
    "haku päättyy",
    "hakulomake sulkeutuu",
    "hakuaika",
]
KEYWORDS_EN = [
    "application deadline",
    "apply by",
    "apply before",
    "closing date",
    "deadline",
]

ALL_KEYWORDS = KEYWORDS_FI + KEYWORDS_EN

# Finnish DD.MM.YYYY and ISO YYYY-MM-DD
_DATE_FI = re.compile(r'\b(\d{1,2}\.\d{1,2}\.\d{4})\b')
_DATE_ISO = re.compile(r'\b(\d{4}-\d{2}-\d{2})\b')

_WINDOW = 300  # chars to search around a keyword match


def fetch_deadline(url: str) -> Optional[str]:
    """Fetch a job page and extract the application deadline.

    Returns an ISO date string (YYYY-MM-DD) or None if not found.
    """
    if not url:
        return None

    html = _fetch_html(url)
    if not html:
        logger.debug("deadline_fetcher: no HTML for %s", url)
        return None

    text = _extract_text(html)
    if not text:
        return None

    return _parse_deadline(text)


def _fetch_html(url: str) -> Optional[str]:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        html = resp.text
    except requests.RequestException as exc:
        logger.debug("deadline_fetcher: requests failed for %s: %s", url, exc)
        html = None

    if html and len(html) >= 200:
        return html

    logger.debug("deadline_fetcher: short/empty response (%d chars) for %s — trying Playwright",
                 len(html) if html else 0, url)
    try:
        from app.scrapers.playwright_scraper import get_rendered_html
        rendered = get_rendered_html(url, wait_seconds=4.0)
        if rendered:
            return rendered
    except Exception as exc:
        logger.debug("deadline_fetcher: Playwright fallback failed for %s: %s", url, exc)

    return html


def _extract_text(html: str) -> Optional[str]:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "nav", "header", "footer"]):
        tag.decompose()
    text = soup.get_text(separator=" ", strip=True)
    return text if text else None


def _parse_deadline(text: str) -> Optional[str]:
    lower = text.lower()
    candidates = []

    for kw in ALL_KEYWORDS:
        pos = lower.find(kw)
        if pos == -1:
            continue
        window = text[max(0, pos - 50): pos + len(kw) + _WINDOW]
        for m in _DATE_FI.finditer(window):
            parsed = _parse_fi(m.group(1))
            if parsed:
                candidates.append(parsed)
        for m in _DATE_ISO.finditer(window):
            parsed = _parse_iso(m.group(1))
            if parsed:
                candidates.append(parsed)

    if not candidates:
        return None

    today = date.today()
    future = [d for d in candidates if d >= today]
    if future:
        return min(future).isoformat()
    # All dates are past — return the most recent one (job may have expired)
    return max(candidates).isoformat()


def _parse_fi(s: str) -> Optional[date]:
    try:
        return datetime.strptime(s, "%d.%m.%Y").date()
    except ValueError:
        return None


def _parse_iso(s: str) -> Optional[date]:
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None
