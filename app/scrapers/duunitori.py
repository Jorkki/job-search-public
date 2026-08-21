"""
Duunitori.fi scraper.

Fetches job listings from https://duunitori.fi/tyopaikat using URL parameters:
  haku                = keyword search
  alue                = region slug  (e.g. "uusimaa")
  filter_remote_work  = "remote_work" | "hybrid_work" | "on_site"
  page                = page number (1-based)

Usage:
  from app.scrapers.duunitori import DuunitoriScraper, SearchParams, WorkType

  scraper = DuunitoriScraper()
  jobs = scraper.search(SearchParams(keywords=["python", "data"], region="uusimaa"))
"""

import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Set

import requests
from bs4 import BeautifulSoup

from app.models.job import Job

logger = logging.getLogger(__name__)

BASE_URL = "https://duunitori.fi/tyopaikat"

# Realistic browser headers — Duunitori blocks bare Python requests without these
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fi-FI,fi;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "DNT": "1",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}

DEFAULT_IT_KEYWORDS = ["data"]


class WorkType(str, Enum):
    REMOTE = "remote_work"
    HYBRID = "hybrid_work"
    ON_SITE = "on_site"
    ANY = ""  # no filter


@dataclass
class SearchParams:
    """Parameters for a Duunitori job search."""
    keywords: List[str] = field(default_factory=lambda: DEFAULT_IT_KEYWORDS)
    region: Optional[str] = "uusimaa"       # alue= parameter
    work_type: WorkType = WorkType.ANY       # combined remote + hybrid search by default
    max_pages: int = 3                       # pages to fetch per keyword
    delay_seconds: float = 1.5              # polite delay between requests


class DuunitoriScraper:
    """Scrapes job listings from Duunitori.fi."""

    def __init__(self, debug_html_dir: Optional[Path] = None):
        """
        Args:
            debug_html_dir: If set, saves raw HTML responses here for inspection.
        """
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.debug_html_dir = debug_html_dir
        if debug_html_dir:
            debug_html_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def search(self, params: SearchParams) -> list[Job]:
        """
        Run a full search according to params.

        For remote work: searches both remote_work AND hybrid_work and deduplicates.
        For a specific work_type: only that filter.
        """
        if params.work_type == WorkType.ANY:
            # Collect remote + hybrid + on-site in Uusimaa
            work_types = [WorkType.REMOTE, WorkType.HYBRID, WorkType.ON_SITE]
        else:
            work_types = [params.work_type]

        seen_urls: Set[str] = set()
        all_jobs: List[Job] = []

        for keyword in params.keywords:
            for wtype in work_types:
                jobs = self._search_keyword(keyword, params.region, wtype, params.max_pages, params.delay_seconds)
                for job in jobs:
                    if job.url not in seen_urls:
                        seen_urls.add(job.url)
                        all_jobs.append(job)

        logger.info("Total unique jobs found: %d", len(all_jobs))
        return all_jobs

    def search_it_uusimaa(self, include_remote: bool = True) -> list[Job]:
        """Convenience method: IT/data jobs in Uusimaa + remote Finland."""
        params = SearchParams(
            keywords=DEFAULT_IT_KEYWORDS,
            region="uusimaa",
            work_type=WorkType.ANY,
            max_pages=2,
        )
        return self.search(params)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _search_keyword(
        self,
        keyword: str,
        region: Optional[str],
        work_type: WorkType,
        max_pages: int,
        delay: float,
    ) -> List[Job]:
        jobs: List[Job] = []
        for page in range(1, max_pages + 1):
            params: dict = {"haku": keyword, "page": page}
            if region:
                params["alue"] = region
            if work_type and work_type != WorkType.ANY:
                params["filter_remote_work"] = work_type.value

            url = BASE_URL
            logger.debug("Fetching: %s?%s", url, "&".join(f"{k}={v}" for k, v in params.items()))

            try:
                resp = self.session.get(url, params=params, timeout=15)  # type: ignore[arg-type]
                if resp.status_code == 404:
                    break  # no more pages for this work type
                resp.raise_for_status()
            except requests.RequestException as exc:
                logger.warning("Request failed (%s): %s", keyword, exc)
                break

            html = resp.text

            if self.debug_html_dir:
                fname = f"{keyword}_{region}_{work_type.value}_p{page}.html".replace(" ", "_")
                (self.debug_html_dir / fname).write_text(html, encoding="utf-8")
                logger.info("Saved debug HTML: %s", fname)

            page_jobs = self._parse_jobs(html, work_type)
            logger.info("  keyword=%r region=%s wtype=%s page=%d → %d jobs", keyword, region, work_type.value, page, len(page_jobs))

            if not page_jobs:
                break  # no more results

            jobs.extend(page_jobs)

            if page < max_pages:
                time.sleep(delay)

        return jobs

    def _parse_jobs(self, html: str, work_type: WorkType) -> List[Job]:
        """Parse job listings from a search results page."""
        soup = BeautifulSoup(html, "lxml")
        jobs: List[Job] = []

        # Detect zero-results page: Duunitori shows sponsored/featured jobs even
        # when a keyword returns no matches. Check for the results count element.
        count_el = soup.select_one(".job-count, [class*='job-count'], h2.count")
        if count_el:
            count_text = count_el.get_text(strip=True)
            if count_text.startswith("0 "):
                logger.debug("Duunitori: 0 results for this keyword/filter combination — skipping sponsored jobs")
                return []

        # Each job is a <div class="job-box ..."> container.
        # The job link is <a class="job-box__hover"> inside it.
        boxes = soup.select("div.job-box")

        if not boxes:
            logger.warning("No job boxes found — HTML structure may have changed. Enable --debug to inspect.")
            logger.debug("Page snippet: %s", soup.get_text(separator=" ", strip=True)[:300])
            return []

        # Skip boxes that are only sponsored (no keyword match) — these appear
        # when Duunitori has no real results but fills the page with ads.
        non_sponsored = [b for b in boxes if "job-box--sponsored" not in b.get("class", [])]
        if non_sponsored:
            boxes = non_sponsored

        for box in boxes:
            job = self._parse_box(box, work_type)
            if job:
                jobs.append(job)

        return jobs

    def _parse_box(self, box, work_type: WorkType) -> Optional[Job]:
        """Extract job data from a single div.job-box element."""
        try:
            # --- URL + company (on the hover link) ---
            link = box.select_one("a.job-box__hover")
            if not link:
                return None
            href = link.get("href", "")
            if not href or "/lisaa_suosikkeihin" in href:
                return None
            url = f"https://duunitori.fi{href}" if href.startswith("/") else href
            company = link.get("data-company", "").strip() or "Unknown"

            # --- Title ---
            title_el = box.select_one("h3.job-box__title")
            title = title_el.get_text(strip=True) if title_el else link.get_text(strip=True)
            if not title:
                return None

            # --- Location ---
            location_el = box.select_one("span.job-box__job-location")
            location = ""
            if location_el:
                location = location_el.get_text(separator=" ", strip=True).rstrip(" –").strip()

            # --- Date posted ("Julkaistu 26.5." → "26.5.") ---
            date_el = box.select_one("span.job-box__job-posted")
            date_posted = None
            if date_el:
                raw = date_el.get_text(strip=True)
                date_posted = raw.replace("Julkaistu", "").strip()

            return Job(
                title=title,
                company=company,
                location=location,
                url=url,
                date_posted=date_posted,
                work_type=work_type.value if work_type != WorkType.ANY else None,
                source="duunitori",
            )

        except Exception as exc:
            logger.debug("Failed to parse job box: %s", exc)
            return None
