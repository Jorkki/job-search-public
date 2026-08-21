"""
Unit tests for the Duunitori HTML parser.

These tests run without network access — they use a minimal HTML fixture
that mimics Duunitori's job card structure.

To update the fixture with real HTML:
  1. Run the scraper locally with --debug
  2. Copy a <a class="job-card"> block from debug_html/*.html
  3. Replace SAMPLE_HTML below
"""

import pytest
from bs4 import BeautifulSoup

from app.scrapers.duunitori import DuunitoriScraper, WorkType
from app.models.job import Job


# ---------------------------------------------------------------------------
# HTML fixture — mirrors Duunitori's actual job box markup (verified against
# live HTML on 2026-05-28).
# ---------------------------------------------------------------------------
SAMPLE_JOB_CARD_HTML = """
<html><body>

  <div class="grid grid--middle job-box job-box--lg">
    <a class="job-box__hover gtm-search-result"
      data-company="Acme Oy"
      href="/tyopaikat/tyo/senior-python-developer-12345">Senior Python Developer</a>
    <div class="job-box__content">
      <h3 class="job-box__title">Senior Python Developer</h3>
      <span class="job-box__job-location"><span>Helsinki, Uusimaa –</span></span>
      <span class="job-box__job-posted">Julkaistu 20.5.</span>
    </div>
    <div class="job-box__icon-container">
      <a class="job-box__icon js-save-favorite"
        href="/tyopaikat/tyo/senior-python-developer-12345/lisaa_suosikkeihin">
        <span class="icons__label">Lisää</span>
      </a>
    </div>
  </div>

  <div class="grid grid--middle job-box job-box--lg">
    <a class="job-box__hover gtm-search-result"
      data-company="DataCorp Finland"
      href="/tyopaikat/tyo/data-engineer-67890">Data Engineer</a>
    <div class="job-box__content">
      <h3 class="job-box__title">Data Engineer</h3>
      <span class="job-box__job-location"><span>Espoo –</span></span>
      <span class="job-box__job-posted">Julkaistu 19.5.</span>
    </div>
  </div>

</body></html>
"""

SAMPLE_NO_JOBS_HTML = """
<html><body>
  <div class="no-results">Ei hakutuloksia</div>
</body></html>
"""


@pytest.fixture
def scraper():
    return DuunitoriScraper()


class TestParser:
    def test_parses_two_job_cards(self, scraper):
        jobs = scraper._parse_jobs(SAMPLE_JOB_CARD_HTML, WorkType.HYBRID)
        assert len(jobs) == 2

    def test_first_job_fields(self, scraper):
        jobs = scraper._parse_jobs(SAMPLE_JOB_CARD_HTML, WorkType.HYBRID)
        job = jobs[0]
        assert job.title == "Senior Python Developer"
        assert job.company == "Acme Oy"
        assert "Helsinki" in job.location
        assert job.url == "https://duunitori.fi/tyopaikat/tyo/senior-python-developer-12345"
        assert job.date_posted == "20.5."
        assert job.work_type == "hybrid_work"
        assert job.source == "duunitori"

    def test_second_job_fields(self, scraper):
        jobs = scraper._parse_jobs(SAMPLE_JOB_CARD_HTML, WorkType.REMOTE)
        job = jobs[1]
        assert job.title == "Data Engineer"
        assert job.company == "DataCorp Finland"
        assert job.url.endswith("67890")

    def test_no_results_returns_empty_list(self, scraper):
        jobs = scraper._parse_jobs(SAMPLE_NO_JOBS_HTML, WorkType.ANY)
        assert jobs == []

    def test_job_short_display(self, scraper):
        jobs = scraper._parse_jobs(SAMPLE_JOB_CARD_HTML, WorkType.HYBRID)
        short = jobs[0].short()
        assert "Senior Python Developer" in short
        assert "Acme Oy" in short

    def test_job_to_dict(self, scraper):
        jobs = scraper._parse_jobs(SAMPLE_JOB_CARD_HTML, WorkType.REMOTE)
        d = jobs[0].to_dict()
        assert d["title"] == "Senior Python Developer"
        assert d["source"] == "duunitori"
        assert isinstance(d["ai_flags"], list)
