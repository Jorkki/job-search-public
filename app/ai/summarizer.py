"""
AI job summariser.

For each Job:
  1. Fetches the full description from the job listing page
  2. Sends it to the configured LLM provider along with the candidate profile
  3. Returns the job enriched with ai_summary, ai_match_score, ai_flags,
     ai_keywords, ai_cv_suggestions and ai_salary

The provider is pluggable — see app/ai/providers.py.
"""

import json
import logging
import time
from typing import List, Optional

import requests
from bs4 import BeautifulSoup

from app.models.job import Job
from app.ai.profile import load_profile
from app.ai.providers import LLMProvider, ProviderError, resolve
from app.db.cache import get_cached, save_cached

logger = logging.getLogger(__name__)

# Enough headroom for the JSON payload plus any reasoning a thinking-enabled
# model does on the way there.
DEFAULT_MAX_TOKENS = 4096

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "fi-FI,fi;q=0.9,en;q=0.8",
}

SYSTEM_PROMPT_TEMPLATE = """You are a job search assistant helping a candidate find suitable roles.
You will be given a job listing and asked to analyse it against their profile.

{profile}"""

ANALYSIS_PROMPT = """Analyse this job listing against the candidate's profile above.

## Job listing
Title: {title}
Company: {company}
Location: {location}
Work type: {work_type}

{description}

Respond with **valid JSON only** — no markdown fences, no explanation outside the JSON.

{{
  "summary": ["<bullet 1>", "<bullet 2>", "<bullet 3>"],
  "match_score": <integer 0-100>,
  "green_flags": ["<reason this fits the candidate>", ...],
  "red_flags": ["<concern or mismatch>", ...],
  "keywords": ["<key term 1>", "<key term 2>", "<key term 3>"],
  "cv_suggestions": ["<where/how to add keyword 1 to CV>", "<where/how to add keyword 2>", "<where/how to add keyword 3>"],
  "salary_range": "<short salary string e.g. '€60–80k/yr' or '€4 500–5 500/mo', or null if truly unknown>",
  "salary_estimated": <true if you estimated the range because it was not stated in the posting, false if directly extracted>
}}

For "keywords": pick 3–5 specific terms or skills from the job requirements that are relevant
but not already prominently featured in the candidate's profile. Focus on terms a recruiter or
ATS would search for. Avoid generic terms already obvious in their background.

For "cv_suggestions": for each keyword, suggest the specific CV section and how to work it in
(e.g. "Add 'data governance' to the summary, or as a bullet under the most recent role").

For "salary_range": extract the stated salary/range from the posting if present. If not stated,
estimate a realistic range using local market rates for this role and seniority level in the
job's location. Always return a value unless there is genuinely no basis for an estimate. Use
annual (k/yr) or monthly (/mo) as fits the posting's convention, in the local currency. Set
"salary_estimated" to true whenever you are estimating.

Scoring guide:
- 80-100: Excellent fit — role aligns with target roles and key skills
- 60-79:  Good fit — strong overlap with some gaps
- 40-59:  Partial fit — relevant but significant gaps or mismatches
- 0-39:   Poor fit — role is outside the candidate's target area
"""

class JobSummarizer:
    """Fetches job descriptions and analyses them with the configured LLM."""

    def __init__(self, provider: Optional[LLMProvider] = None, *,
                 api_key: Optional[str] = None, model: Optional[str] = None,
                 profile_path: Optional[str] = None,
                 max_tokens: int = DEFAULT_MAX_TOKENS):
        """Build a summariser.

        Pass a ready-made `provider`, or leave it out to resolve one from the
        environment (AI_PROVIDER / AI_MODEL / API keys). `api_key` and `model`
        are overrides for that resolution.

        Raises ProviderError if the provider can't be configured, and
        ProfileNotFound if there is no candidate profile to score against.
        """
        self.provider = provider or resolve(model=model, api_key=api_key)
        self.max_tokens = max_tokens
        self.profile = load_profile(profile_path)
        self.system_prompt = SYSTEM_PROMPT_TEMPLATE.format(profile=self.profile)
        self.session = requests.Session()
        self.session.headers.update(HEADERS)

    def enrich(self, job: Job, delay: float = 0.5, force: bool = False) -> Job:
        """Fetch description + run AI analysis. Returns the enriched job.

        Checks the local cache first unless force=True, in which case the
        cache is skipped and a fresh API call is always made.
        """
        cached = None if force else get_cached(job.url)
        if cached:
            logger.info("Cache hit — skipping API call for: %s", job.title)
            job.ai_match_score    = cached["match_score"]
            job.ai_summary        = cached["summary"]
            job.ai_flags          = cached["flags"]
            job.ai_keywords         = cached.get("keywords", [])
            job.ai_cv_suggestions   = cached.get("cv_suggestions", [])
            job.ai_salary           = cached.get("salary")
            job.ai_salary_estimated = cached.get("salary_estimated", False)
            if cached.get("description") and not job.description:
                job.description = cached["description"]
            return job

        if not job.description:
            job.description = self._fetch_description(job.url)

        if not job.description:
            logger.warning("No description fetched for: %s", job.title)
            return job

        analysis = self._analyse(job)
        if analysis:
            job.ai_summary = analysis.get("summary", [])
            job.ai_match_score = analysis.get("match_score")
            job.ai_flags = (
                [f"✅ {f}" for f in analysis.get("green_flags", [])] +
                [f"⚠️ {f}" for f in analysis.get("red_flags", [])]
            )
            job.ai_keywords = analysis.get("keywords") or []
            job.ai_cv_suggestions = analysis.get("cv_suggestions") or []
            job.ai_salary = analysis.get("salary_range")
            job.ai_salary_estimated = analysis.get("salary_estimated", False)

            save_cached(job.url, job.ai_match_score, job.ai_summary,
                        job.ai_flags, job.ai_cover_letter,
                        job.ai_keywords, job.ai_cv_suggestions,
                        job.ai_salary, job.ai_salary_estimated,
                        job.description)

        time.sleep(delay)
        return job

    def enrich_batch(self, jobs: List[Job], limit: int = 10, delay: float = 1.0) -> List[Job]:
        """Enrich up to `limit` jobs. Returns all jobs (unenriched ones unchanged)."""
        from app.db.cache import get_cached as _get_cached

        to_enrich = jobs[:limit]
        rest = jobs[limit:]

        cached_count = sum(1 for j in to_enrich if _get_cached(j.url))
        new_count = len(to_enrich) - cached_count
        logger.info(
            "AI analysis: %d jobs (%d cached, %d new API calls)",
            len(to_enrich), cached_count, new_count,
        )

        enriched = []
        for i, job in enumerate(to_enrich, 1):
            logger.info("AI analysing %d/%d: %s @ %s", i, len(to_enrich), job.title, job.company)
            enriched.append(self.enrich(job, delay=delay))

        return enriched + rest

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _fetch_description(self, url: str) -> Optional[str]:
        """Fetch job description text. Tries plain requests first; falls back
        to Playwright if the response is too short (JS-rendered page).
        Returns full text (up to 20 000 chars) — callers truncate for the AI prompt."""
        text = self._fetch_with_requests(url)
        if text and len(text) >= 200:
            return text[:20000]

        # Plain requests got nothing useful — try Playwright for JS-rendered pages
        logger.debug("Plain fetch too short (%d chars) for %s — trying Playwright",
                     len(text) if text else 0, url)
        try:
            from app.scrapers.playwright_scraper import get_rendered_html
            html = get_rendered_html(url, wait_seconds=4.0)
            if html:
                text = self._extract_text(html)
                if text:
                    return text[:20000]
        except Exception as exc:
            logger.debug("Playwright fallback failed for %s: %s", url, exc)

        return text[:20000] if text else None

    def _fetch_with_requests(self, url: str) -> Optional[str]:
        try:
            resp = self.session.get(url, timeout=15)
            resp.raise_for_status()
        except requests.RequestException as exc:
            logger.warning("Failed to fetch job page %s: %s", url, exc)
            return None
        return self._extract_text(resp.text)

    def _extract_text(self, html: str) -> Optional[str]:
        soup = BeautifulSoup(html, "lxml")
        desc_el = (
            soup.select_one("div.job-body")
            or soup.select_one("div.job-description")
            or soup.select_one("[class*='description']")
            or soup.select_one("article")
            or soup.select_one("main")
        )
        if desc_el:
            for tag in desc_el(["script", "style", "nav", "header", "footer"]):
                tag.decompose()
            text = desc_el.get_text(separator="\n", strip=True)
        else:
            text = soup.get_text(separator="\n", strip=True)
        return text if text else None

    def _analyse(self, job: Job) -> Optional[dict]:
        """Ask the provider to analyse the job and return the parsed JSON."""
        prompt = ANALYSIS_PROMPT.format(
            title=job.title,
            company=job.company,
            location=job.location,
            work_type=job.work_type or "not specified",
            description=(job.description or "")[:4000],
        )

        try:
            raw = self.provider.complete(
                system=self.system_prompt,
                prompt=prompt,
                max_tokens=self.max_tokens,
            )
        except ProviderError as exc:
            logger.error("%s", exc)
            return None

        raw = _strip_code_fences(raw.strip())
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            logger.warning("%s returned invalid JSON for '%s': %s",
                           self.provider.label, job.title, exc)
            logger.debug("Raw response: %s", raw)
            return None


def _strip_code_fences(raw: str) -> str:
    """Unwrap a ```-fenced block, which models produce despite being told not to."""
    if not raw.startswith("```"):
        return raw
    parts = raw.split("```")
    if len(parts) < 3:
        # Opened but never closed — a truncated response. Leave it as-is so the
        # JSON parse fails loudly instead of silently returning a mangled body.
        return raw
    body = parts[1]
    if body.startswith("json"):
        body = body[len("json"):]
    return body.strip()
