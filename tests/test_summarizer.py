"""
Unit tests for app.ai.summarizer.JobSummarizer.

All tests use unittest.mock — no real HTTP calls and no real LLM API calls.
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from app.ai.summarizer import JobSummarizer, _strip_code_fences
from app.models.job import Job


def _make_job(**kwargs):
    defaults = dict(
        title="Data Lead",
        company="FinnCorp",
        location="Helsinki",
        url="https://example.com/job/1",
        work_type="hybrid",
    )
    defaults.update(kwargs)
    return Job(**defaults)


def _make_summarizer():
    """Build a JobSummarizer with a stub provider and no profile file lookup."""
    s = JobSummarizer.__new__(JobSummarizer)
    s.provider = MagicMock()
    s.provider.label = "Test provider · test-model"
    s.max_tokens = 4096
    s.profile = "## Candidate Profile\nTest candidate."
    s.system_prompt = "system"
    s.session = MagicMock()
    return s


def _responds(payload: dict):
    """Make the stub provider return `payload` as JSON."""
    return json.dumps(payload)


GOOD_ANALYSIS = {
    "summary": ["Strong fit for data roles"],
    "match_score": 85,
    "green_flags": ["SQL expertise"],
    "red_flags": [],
    "keywords": ["data governance"],
    "cv_suggestions": ["Add to summary section"],
    "salary_range": "€70–90k/yr",
    "salary_estimated": False,
}


# ---------------------------------------------------------------------------
# Cache behaviour
# ---------------------------------------------------------------------------

class TestCacheBehaviour:
    @patch("app.ai.summarizer.get_cached")
    def test_cache_hit_skips_api(self, mock_get_cached):
        mock_get_cached.return_value = {
            "match_score": 80, "summary": ["Cached"], "flags": [],
            "cover_letter": None, "keywords": [], "cv_suggestions": [],
            "salary": "€60k/yr", "salary_estimated": False, "description": "desc",
        }
        s = _make_summarizer()
        job = _make_job(description="existing")
        s.enrich(job)
        s.provider.complete.assert_not_called()
        assert job.ai_match_score == 80

    @patch("app.ai.summarizer.save_cached")
    @patch("app.ai.summarizer.get_cached", return_value=None)
    def test_cache_miss_calls_api(self, mock_get_cached, mock_save):
        s = _make_summarizer()
        s.provider.complete.return_value = _responds(GOOD_ANALYSIS)
        job = _make_job(description="Some description text")
        s.enrich(job)
        s.provider.complete.assert_called_once()
        assert job.ai_match_score == 85
        mock_save.assert_called_once()

    @patch("app.ai.summarizer.save_cached")
    @patch("app.ai.summarizer.get_cached")
    def test_force_bypasses_cache(self, mock_get_cached, mock_save):
        mock_get_cached.return_value = {
            "match_score": 50, "summary": [], "flags": [],
            "cover_letter": None, "keywords": [], "cv_suggestions": [],
            "salary": None, "salary_estimated": False, "description": None,
        }
        s = _make_summarizer()
        s.provider.complete.return_value = _responds(GOOD_ANALYSIS)
        job = _make_job(description="Some description text")
        s.enrich(job, force=True)
        s.provider.complete.assert_called_once()
        assert job.ai_match_score == 85


# ---------------------------------------------------------------------------
# _analyse — JSON parsing
# ---------------------------------------------------------------------------

class TestAnalyse:
    def test_parses_salary_and_estimated_flag(self):
        s = _make_summarizer()
        s.provider.complete.return_value = _responds({
            **GOOD_ANALYSIS,
            "salary_range": "€80–100k/yr",
            "salary_estimated": True,
        })
        job = _make_job(description="text")
        result = s._analyse(job)
        assert result["salary_range"] == "€80–100k/yr"
        assert result["salary_estimated"] is True

    def test_sends_system_prompt_and_max_tokens(self):
        s = _make_summarizer()
        s.provider.complete.return_value = _responds(GOOD_ANALYSIS)
        job = _make_job(description="A job description")
        s._analyse(job)
        kwargs = s.provider.complete.call_args.kwargs
        assert kwargs["system"] == s.system_prompt
        assert kwargs["max_tokens"] == s.max_tokens
        assert "A job description" in kwargs["prompt"]

    def test_bad_json_returns_none(self):
        s = _make_summarizer()
        s.provider.complete.return_value = "not valid json {{"
        job = _make_job(description="text")
        assert s._analyse(job) is None

    def test_provider_error_returns_none(self):
        from app.ai.providers import ProviderError

        s = _make_summarizer()
        s.provider.complete.side_effect = ProviderError("provider is down")
        job = _make_job(description="text")
        assert s._analyse(job) is None

    def test_strips_markdown_fences(self):
        s = _make_summarizer()
        s.provider.complete.return_value = f"```json\n{json.dumps(GOOD_ANALYSIS)}\n```"
        job = _make_job(description="text")
        result = s._analyse(job)
        assert result is not None
        assert result["match_score"] == 85

    def test_strips_plain_fences(self):
        s = _make_summarizer()
        s.provider.complete.return_value = f"```\n{json.dumps(GOOD_ANALYSIS)}\n```"
        job = _make_job(description="text")
        result = s._analyse(job)
        assert result is not None


class TestStripCodeFences:
    def test_unfenced_text_passes_through(self):
        assert _strip_code_fences('{"a": 1}') == '{"a": 1}'

    def test_unterminated_fence_is_left_alone(self):
        # Better to fail the JSON parse than to silently mangle a truncated response.
        assert _strip_code_fences("```json") == "```json"


# ---------------------------------------------------------------------------
# enrich — missing description
# ---------------------------------------------------------------------------

class TestEnrichNoDescription:
    @patch("app.ai.summarizer.get_cached", return_value=None)
    def test_no_description_skips_analysis(self, mock_get_cached):
        s = _make_summarizer()
        s._fetch_description = MagicMock(return_value=None)
        job = _make_job()
        s.enrich(job)
        s.provider.complete.assert_not_called()
        assert job.ai_match_score is None

    @patch("app.ai.summarizer.save_cached")
    @patch("app.ai.summarizer.get_cached", return_value=None)
    def test_fetches_description_when_missing(self, mock_get_cached, mock_save):
        s = _make_summarizer()
        s._fetch_description = MagicMock(return_value="Fetched description text")
        s.provider.complete.return_value = _responds(GOOD_ANALYSIS)
        job = _make_job()
        s.enrich(job)
        s._fetch_description.assert_called_once_with(job.url)
        assert job.description == "Fetched description text"
        assert job.ai_match_score == 85
