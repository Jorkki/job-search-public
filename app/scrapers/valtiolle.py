"""
Valtiolle.fi scraper — Finnish central-government job portal.

All state-sector (valtio) positions in one place. The 2024-redesigned site
is JavaScript-rendered, so Playwright is used. Job URLs follow the pattern:
  https://valtiolle.fi/en/jobs/{title-slug}-{id}/

The page ignores a `?q=` URL param entirely — filtering is driven by a
client-side dialog (<tip-filters-dialog>) that must be opened and typed
into. Both its shadow roots are open, so Playwright can reach the input
directly. Pagination via `?page=` does work server-side, so that stays
URL-based.

Run with --debug to save rendered HTML for selector inspection.
"""

import logging
import time
from pathlib import Path
from typing import List, Optional

from bs4 import BeautifulSoup

from app.models.job import Job
from app.scrapers.playwright_scraper import get_rendered_html

logger = logging.getLogger(__name__)

BASE_URL  = "https://valtiolle.fi/en/jobs/"
SOURCE    = "valtiolle"
COMPANY_DEFAULT = "Finnish Government"

OPEN_SEARCH_SELECTOR = "button.search-bar[aria-label='Open job search and filtering dialog']"
SEARCH_INPUT_SELECTOR = "#filter-search-input"


class ValtiolleScaper:
    """Scraper for valtiolle.fi — all Finnish central-government vacancies."""

    def __init__(self, debug_html_dir: Optional[Path] = None):
        self.debug_html_dir = debug_html_dir
        if debug_html_dir:
            debug_html_dir.mkdir(parents=True, exist_ok=True)

    def search(self, keyword: str = "", max_pages: int = 2, delay: float = 1.5) -> List[Job]:
        """Search valtiolle.fi for jobs matching `keyword`."""
        jobs: List[Job] = []
        seen: set = set()

        for page in range(1, max_pages + 1):
            url = self._build_url(page)
            logger.info("Valtiolle: fetching page %d — %s", page, url)

            html = get_rendered_html(
                url,
                wait_seconds=5.0,
                accept_cookies=True,
                open_search_selector=OPEN_SEARCH_SELECTOR if keyword else None,
                fill_selector=SEARCH_INPUT_SELECTOR if keyword else None,
                fill_value=keyword or None,
            )

            if not html:
                logger.warning("Valtiolle: no HTML returned for page %d", page)
                break

            if self.debug_html_dir:
                safe_kw = (keyword or "all").replace(" ", "_")
                fname = f"valtiolle_{safe_kw}_p{page}.html"
                (self.debug_html_dir / fname).write_text(html, encoding="utf-8")
                logger.info("Valtiolle: saved debug HTML → %s", fname)

            page_jobs = self._parse(html)
            logger.info("Valtiolle: keyword=%r page=%d → %d jobs", keyword, page, len(page_jobs))

            if not page_jobs:
                if page == 1:
                    logger.warning(
                        "Valtiolle: 0 jobs on first page — "
                        "run with --debug and inspect valtiolle_*.html "
                        "to find the correct CSS selectors"
                    )
                break

            for job in page_jobs:
                if job.url not in seen:
                    seen.add(job.url)
                    jobs.append(job)

            if page < max_pages:
                time.sleep(delay)

        return jobs

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_url(self, page: int) -> str:
        return f"{BASE_URL}{'?page=' + str(page) if page > 1 else ''}"

    def _parse(self, html: str) -> List[Job]:
        soup = BeautifulSoup(html, "lxml")

        # valtiolle.fi renders jobs as <job-card> web components.
        # All data is stored as HTML attributes — no class-name guessing needed.
        cards = soup.find_all("job-card")
        if not cards:
            logger.warning(
                "Valtiolle: no <job-card> elements found — "
                "run with --debug and inspect valtiolle_*.html"
            )
            return []

        logger.debug("Valtiolle: found %d <job-card> elements", len(cards))
        return [j for j in (self._parse_card(c) for c in cards) if j]

    def _parse_card(self, card) -> Optional[Job]:
        """Extract job data from <job-card> HTML attributes.

        Observed attributes:
          title, profit-center, url, publication-date, publication-end,
          ext-id, job-id, published
        """
        try:
            title = card.get("title", "").strip()
            if not title:
                return None

            href = card.get("url", "")
            if not href:
                return None
            url = f"https://valtiolle.fi{href}" if href.startswith("/") else href

            company = card.get("profit-center", COMPANY_DEFAULT).strip()
            date_posted = card.get("publication-date", "").strip() or None
            deadline = card.get("publication-end", "").strip() or None

            return Job(
                title=title,
                company=company,
                location="Finland",
                url=url,
                date_posted=date_posted,
                date_deadline=deadline,
                source=SOURCE,
            )

        except Exception as exc:
            logger.debug("Valtiolle: parse error: %s", exc)
            return None
