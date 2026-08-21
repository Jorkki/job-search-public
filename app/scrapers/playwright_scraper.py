"""
Shared Playwright helper for JavaScript-rendered career sites.

Usage:
    from app.scrapers.playwright_scraper import get_rendered_html
    html = get_rendered_html("https://example.com/jobs", wait_for="css:.job-card")
"""

import logging
from typing import Optional

logger = logging.getLogger(__name__)


def get_rendered_html(
    url: str,
    wait_for: Optional[str] = None,
    wait_seconds: float = 3.0,
    scroll: bool = True,
    accept_cookies: bool = True,
    click_selector: Optional[str] = None,
    open_search_selector: Optional[str] = None,
    fill_selector: Optional[str] = None,
    fill_value: Optional[str] = None,
) -> Optional[str]:
    """
    Load a URL with a headless Chromium browser, wait for JS to render,
    and return the final HTML.

    Args:
        url:                  Page URL to load
        wait_for:             CSS selector to wait for before returning (optional)
        wait_seconds:         Extra seconds to wait after page load for lazy JS
        scroll:               Scroll to bottom to trigger lazy-loaded content
        accept_cookies:       Click common cookie consent buttons (unblocks content on SPAs)
        click_selector:       Click this element before capturing HTML (e.g. a "show results" button)
        open_search_selector: Click this element first to reveal fill_selector (e.g. a button
                               that opens a search dialog whose input doesn't exist until then)
        fill_selector:        Type fill_value into this input and press Enter (for SPA search boxes
                               whose results are driven by client-side state, not a URL query param)
        fill_value:           Text to type into fill_selector
    """
    try:
        from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
    except ImportError:
        logger.error(
            'Playwright not installed. Install the scrape extra: '
            'pip install -e ".[scrape]" && playwright install chromium'
        )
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
            # Hide headless indicators so SPA frameworks don't skip rendering
            page.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
            )
            page.goto(url, wait_until="domcontentloaded", timeout=30_000)

            # Wait for network to go idle so AJAX/API calls (job listings) complete
            try:
                page.wait_for_load_state("networkidle", timeout=12_000)
            except PWTimeout:
                logger.debug("networkidle not reached — continuing anyway")

            # Accept cookie consent banners so content isn't blocked
            if accept_cookies:
                _accept_cookie_consent(page, PWTimeout)

            # Optionally drive a real search box instead of a URL query param —
            # some SPAs (e.g. S-ryhmä's HrFeedWidget) fetch their job feed via a
            # client-side call that ignores window.location entirely.
            if fill_selector and fill_value:
                # Some search inputs live inside a dialog that only renders once
                # opened (e.g. Valtiolle's <tip-filters-dialog>), so the trigger
                # must be clicked before the input exists in the DOM at all.
                if open_search_selector:
                    try:
                        trigger = page.wait_for_selector(open_search_selector, timeout=6_000)
                        if trigger:
                            trigger.click()
                            logger.debug("Clicked %r to open search dialog", open_search_selector)
                    except PWTimeout:
                        logger.debug("open_search_selector %r not found — skipping", open_search_selector)

                try:
                    box = page.wait_for_selector(fill_selector, timeout=8_000)
                    if box:
                        box.fill(fill_value)
                        box.press("Enter")
                        logger.debug("Filled %r with %r — waiting for results to update", fill_selector, fill_value)
                        try:
                            page.wait_for_load_state("networkidle", timeout=8_000)
                        except PWTimeout:
                            page.wait_for_timeout(1_500)
                except PWTimeout:
                    logger.debug("fill_selector %r not found — skipping search input", fill_selector)

            # Optionally click a button to trigger job listing load (e.g. Nordea "see results")
            if click_selector:
                try:
                    btn = page.wait_for_selector(click_selector, timeout=6_000)
                    if btn:
                        btn.click()
                        logger.debug("Clicked %r — waiting for results to load", click_selector)
                        try:
                            page.wait_for_load_state("networkidle", timeout=8_000)
                        except PWTimeout:
                            pass
                except PWTimeout:
                    logger.debug("click_selector %r not found — skipping click", click_selector)

            if wait_for:
                try:
                    page.wait_for_selector(wait_for, timeout=20_000)
                except PWTimeout:
                    logger.debug("Selector %r not found within timeout — continuing anyway", wait_for)

            if scroll:
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                try:
                    page.wait_for_load_state("networkidle", timeout=5_000)
                except PWTimeout:
                    pass

            page.wait_for_timeout(int(wait_seconds * 1000))
            html = page.content()
            browser.close()
            return html

    except Exception as exc:
        logger.error("Playwright error fetching %s: %s", url, exc)
        return None


def _accept_cookie_consent(page, PWTimeout) -> None:
    """Click cookie accept buttons if a consent banner is present."""
    # Common accept-all button patterns (Finnish + English)
    selectors = [
        "button#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",  # Cookiebot
        "#CybotCookiebotDialogBodyButtonAccept",                         # Cookiebot alt
        "button[data-testid='accept-all']",
        "button[data-testid='cookie-accept']",
        "#uc-btn-accept-banner",                         # Usercentrics banner
        ".uc-btn-accept-banner",
        "button.uc-list-button__accept-all",
        "[data-testid='uc-accept-all-button']",
        "ip-button:has-text('Hyväksy')",                 # valtiolle.fi web component
        "ip-button:has-text('Accept')",
        "button:has-text('Hyväksy kaikki')",             # Finnish
        "button:has-text('Salli kaikki')",
        "button:has-text('Hyväksy')",
        "button:has-text('Accept all')",
        "button:has-text('Accept All')",
        "button:has-text('Allow all')",
    ]
    for sel in selectors:
        try:
            btn = page.wait_for_selector(sel, timeout=2_000)
            if btn:
                btn.click()
                # Wait for scripts that were blocked by consent to fire and finish loading
                try:
                    page.wait_for_load_state("networkidle", timeout=8_000)
                except PWTimeout:
                    page.wait_for_timeout(1_500)
                logger.debug("Accepted cookie consent via %r", sel)
                return
        except PWTimeout:
            continue
        except Exception:
            continue

    # No button found — try Cookiebot's JavaScript API directly.
    # This handles cases where the banner hasn't appeared yet or has non-standard markup.
    for js in [
        "Cookiebot.submitCustomConsent(true, true, true)",   # Cookiebot v2/v3
        "CookieConsent.acceptAllCategories()",               # Cookiebot v4
        "window.__cmp && window.__cmp('setConsent', null, null)",
    ]:
        try:
            page.evaluate(js)
            try:
                page.wait_for_load_state("networkidle", timeout=8_000)
            except PWTimeout:
                page.wait_for_timeout(1_500)
            logger.debug("Accepted cookie consent via JS: %s", js)
            return
        except Exception:
            continue
