"""
Regression tests for the Valtiolle keyword-filter fix (JOB-23).

Root cause: the page ignored a `?q=<keyword>` URL param entirely — filtering
is driven by a client-side dialog (<tip-filters-dialog>) that must be opened
and typed into. Confirmed by parsing 18 live --debug captures (9 keywords x
2 pages) — all keywords returned the same 22 unique titles.

Real selectors were obtained directly from Chrome devtools (not guessed):
  - trigger:      button.search-bar[aria-label='Open job search and
                   filtering dialog'] — plain light DOM
  - search input: #filter-search-input — inside two *open* shadow roots
                   (<tip-filters-dialog> -> <ip-dialog>), so Playwright's
                   selector engine reaches it without extra piercing logic
  - submit:       pressing Enter in the input (confirmed working by the
                   user manually, same as the dedicated "Näytä työpaikat"
                   button)

These tests mock `get_rendered_html` to verify `search()` passes the
correct open_search_selector/fill_selector/fill_value rather than
encoding the keyword into the URL.
"""

from unittest.mock import patch

from app.scrapers.valtiolle import (
    ValtiolleScaper,
    BASE_URL,
    OPEN_SEARCH_SELECTOR,
    SEARCH_INPUT_SELECTOR,
)


@patch("app.scrapers.valtiolle.get_rendered_html", return_value=None)
def test_keyword_opens_dialog_and_fills_real_input(mock_get_html):
    ValtiolleScaper().search(keyword="data lead", max_pages=1)

    args, kwargs = mock_get_html.call_args
    assert args[0] == BASE_URL
    assert kwargs["open_search_selector"] == OPEN_SEARCH_SELECTOR
    assert kwargs["fill_selector"] == SEARCH_INPUT_SELECTOR
    assert kwargs["fill_value"] == "data lead"


@patch("app.scrapers.valtiolle.get_rendered_html", return_value=None)
def test_no_keyword_skips_dialog(mock_get_html):
    ValtiolleScaper().search(keyword="", max_pages=1)

    _, kwargs = mock_get_html.call_args
    assert kwargs["open_search_selector"] is None
    assert kwargs["fill_selector"] is None
    assert kwargs["fill_value"] is None


@patch("app.scrapers.valtiolle.get_rendered_html", return_value=None)
def test_url_never_carries_query_string(mock_get_html):
    """The old code built `?q=<keyword>` into the URL — the page ignores it."""
    ValtiolleScaper().search(keyword="data lead", max_pages=1)

    args, _ = mock_get_html.call_args
    assert "?" not in args[0]


@patch("app.scrapers.valtiolle.get_rendered_html")
def test_pagination_still_uses_page_param(mock_get_html):
    """Pagination is server-side and confirmed working — keep it URL-based."""
    # search() only continues past page 1 if jobs were found, so return HTML
    # with a real <job-card> to keep the loop going.
    mock_get_html.return_value = '<job-card title="X" url="/jobs/x-1/"></job-card>'

    ValtiolleScaper().search(keyword="data lead", max_pages=2, delay=0)

    first_url = mock_get_html.call_args_list[0][0][0]
    second_url = mock_get_html.call_args_list[1][0][0]
    assert first_url == BASE_URL
    assert second_url == f"{BASE_URL}?page=2"
