"""
Työmarkkinatori (tyomarkkinatori.fi) scraper.

Uses the public job search URL — no API key required. The site is accessible
from Finnish IP addresses; it blocks non-Finnish IPs at the CDN level.

URL pattern:
  https://tyomarkkinatori.fi/henkiloasiakkaat/avoimet-tyopaikat?q={keyword}&p={page}&ps=30

The page is JavaScript-rendered (Magnolia CMS + widget-loader), so Playwright
is required. Run with --debug to save the rendered HTML for selector inspection.
"""

import logging
import re
import time
from pathlib import Path
from typing import List, Optional

from bs4 import BeautifulSoup

from app.models.job import Job

logger = logging.getLogger(__name__)

BASE_URL = "https://tyomarkkinatori.fi/henkiloasiakkaat/avoimet-tyopaikat"
SOURCE = "tyomarkkinatori"

PAGE_SIZE = 30


class TyomarkkinatoriScraper:
    """Scraper for Finland's official job portal, tyomarkkinatori.fi."""

    def __init__(self, debug_html_dir: Optional[Path] = None):
        self.debug_html_dir = debug_html_dir
        if debug_html_dir:
            debug_html_dir.mkdir(parents=True, exist_ok=True)

    def search(self, keyword: str = "", max_pages: int = 2, delay: float = 1.5) -> List[Job]:
        """Search for jobs matching `keyword`. Returns up to max_pages * 30 jobs."""
        jobs: List[Job] = []
        seen: set = set()

        for page in range(max_pages):
            url = self._build_url(keyword, page)
            logger.info("Tyomarkkinatori: fetching page %d — %s", page, url)

            html = self._fetch(url)

            if html is None:
                logger.warning(
                    "Tyomarkkinatori: could not fetch page %d "
                    "(site may be blocking non-Finnish IPs — try from home network)",
                    page,
                )
                break

            if self.debug_html_dir:
                safe_kw = (keyword or "all").replace(" ", "_")
                fname = f"tyomarkkinatori_{safe_kw}_p{page}.html"
                (self.debug_html_dir / fname).write_text(html, encoding="utf-8")
                logger.info("Tyomarkkinatori: saved debug HTML → %s", fname)

            page_jobs = self._parse(html)
            logger.info(
                "Tyomarkkinatori: keyword=%r page=%d → %d jobs",
                keyword, page, len(page_jobs),
            )

            if not page_jobs:
                if page == 0:
                    logger.warning(
                        "Tyomarkkinatori: 0 jobs on first page — "
                        "run with --debug and inspect tyomarkkinatori_*.html "
                        "to find the correct CSS selectors"
                    )
                break

            for job in page_jobs:
                if job.url not in seen:
                    seen.add(job.url)
                    jobs.append(job)

            if page < max_pages - 1:
                time.sleep(delay)

        return jobs

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_url(self, keyword: str, page: int) -> str:
        from urllib.parse import quote
        params = f"p={page}&ps={PAGE_SIZE}"
        if keyword:
            params += f"&q={quote(keyword)}"
        return f"{BASE_URL}?{params}"

    def _fetch(self, url: str) -> Optional[str]:
        """Render with Playwright using a two-pass approach.

        Tyomarkkinatori uses Cookiebot blockingmode=auto which prevents widget
        scripts from executing until consent is given. After clicking consent
        on the first load the session cookie is set, so a second navigation to
        the same URL loads all scripts cleanly without any blocking.
        """
        try:
            from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
        except ImportError:
            logger.error('Playwright not installed. Install the scrape extra: '
                         'pip install -e ".[scrape]" && playwright install chromium')
            return None

        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=True,
                    args=["--disable-blink-features=AutomationControlled"],
                )
                page = browser.new_page(
                    user_agent=(
                        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0.0.0 Safari/537.36"
                    )
                )
                page.add_init_script(
                    "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
                )

                # --- Pass 1: accept cookie consent ---
                logger.debug("Tyomarkkinatori: pass 1 — accepting cookie consent")
                page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                try:
                    page.wait_for_load_state("networkidle", timeout=10_000)
                except PWTimeout:
                    pass

                # Click Cookiebot accept button
                consented = False
                for sel in [
                    "button#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
                    "#CybotCookiebotDialogBodyButtonAccept",
                    "button:has-text('Hyväksy kaikki')",
                    "button:has-text('Salli kaikki')",
                ]:
                    try:
                        btn = page.wait_for_selector(sel, timeout=3_000)
                        if btn:
                            btn.click()
                            page.wait_for_timeout(500)
                            consented = True
                            logger.debug("Tyomarkkinatori: consent clicked via %r", sel)
                            break
                    except PWTimeout:
                        continue

                if not consented:
                    # Try JS API fallback
                    for js in ["Cookiebot.submitCustomConsent(true,true,true)",
                               "CookieConsent.acceptAllCategories()"]:
                        try:
                            page.evaluate(js)
                            consented = True
                            logger.debug("Tyomarkkinatori: consent via JS: %s", js)
                            break
                        except Exception:
                            continue

                # --- Pass 2: reload now that consent cookie is set ---
                logger.debug("Tyomarkkinatori: pass 2 — reloading with consent cookie set")
                page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                try:
                    page.wait_for_load_state("networkidle", timeout=12_000)
                except PWTimeout:
                    pass

                # Wait for the results list, then for the count header (h2) which
                # appears once the API fetch completes. Job cards render in a second
                # async pass after the h2, so we give React a fixed window to paint.
                try:
                    page.wait_for_selector("#tmt-haku-search-results-list", timeout=20_000)
                    logger.debug("Tyomarkkinatori: results list appeared")
                    page.wait_for_selector("#tmt-haku-search-results-list h2", timeout=10_000)
                    logger.debug("Tyomarkkinatori: count header appeared — waiting for job cards to render")
                    page.wait_for_timeout(5_000)
                except PWTimeout:
                    logger.debug("Tyomarkkinatori: timed out waiting for results — capturing anyway")
                    page.wait_for_timeout(3_000)

                html = page.content()
                browser.close()
                return html

        except Exception as exc:
            logger.error("Tyomarkkinatori: Playwright error: %s", exc)
            return None

    def _parse(self, html: str) -> List[Job]:
        soup = BeautifulSoup(html, "lxml")

        # Sanity-check: warn if the results container is missing entirely.
        if not soup.select_one("#tmt-haku-search-results-list"):
            logger.debug(
                "Tyomarkkinatori: #tmt-haku-search-results-list not found — "
                "likely an empty page or end of results"
            )
            return []

        # Search the full page rather than scoping to the results div: lxml may
        # restructure the DOM when parsing Playwright-rendered HTML, silently
        # moving job-card elements outside the results container.
        # UUID-based href pattern is specific enough to exclude navigation links.
        _job_href = re.compile(r"/avoimet-tyopaikat/[0-9a-f]{8}-[0-9a-f]{4}")
        links = soup.find_all("a", href=_job_href)
        if not links:
            logger.warning("Tyomarkkinatori: results container present but no UUID job links found")
            return []

        logger.debug("Tyomarkkinatori: found %d job links", len(links))
        jobs = []
        for link in links:
            job = self._parse_card(link)
            if job:
                jobs.append(job)
        return jobs

    def _parse_card(self, link) -> Optional[Job]:
        """Parse one job from its anchor tag. Card structure:
           div.card
             h3 → a[href]                        ← link (our entry point)
             div → ul
               li → span                         ← company (span-wrapped)
               li                                ← "Julkaistu <date>" (plain text)
             div → div[data-icon=location] + div → span  ← location
        """
        try:
            href = link.get("href", "")
            if not href:
                return None
            url = f"https://tyomarkkinatori.fi{href}" if href.startswith("/") else href
            title = link.get_text(strip=True)
            if not title:
                return None

            # Walk up: link → h3 → card div
            card = link.parent  # h3
            if card:
                card = card.parent  # card div

            company = ""
            date_posted = None
            location = ""

            if card:
                # Company and date live in the FIRST ul only. Later uls hold
                # employment-type tags (Virkasuhde, Vuokratyö, etc.).
                # Company li always wraps the name in a <span>; date li is plain text.
                first_ul = card.select_one("ul")
                if first_ul:
                    for li in first_ul.find_all("li", recursive=False):
                        text = li.get_text(strip=True)
                        if text.startswith("Julkaistu"):
                            date_posted = text.replace("Julkaistu", "").strip()
                        elif li.find("span") and not company:
                            company = text

                # Location sits next to the location-pin SVG icon, in a sibling div.
                loc_svg = card.select_one("[data-icon='location']")
                if loc_svg:
                    icon_wrapper = loc_svg.parent  # div wrapping just the SVG
                    text_div = icon_wrapper.find_next_sibling()
                    if text_div:
                        location = text_div.get_text(strip=True)

            return Job(
                title=title,
                company=company,
                location=location,
                url=url,
                date_posted=date_posted,
                source=SOURCE,
            )

        except Exception as exc:
            logger.debug("Tyomarkkinatori: parse error: %s", exc)
            return None
