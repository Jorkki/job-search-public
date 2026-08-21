"""Job listing data model."""
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional


@dataclass
class Job:
    """Represents a single job listing."""
    title: str
    company: str
    location: str
    url: str

    # Optional fields
    date_posted: Optional[str] = None
    date_deadline: Optional[str] = None  # application deadline / apply-by date
    description: Optional[str] = None
    work_type: Optional[str] = None      # remote / hybrid / on_site
    employment_type: Optional[str] = None  # full_time / part_time / contract
    salary: Optional[str] = None
    source: str = "duunitori"

    # AI-enriched fields (populated later)
    ai_summary: Optional[List[str]] = None
    ai_match_score: Optional[int] = None        # 0-100
    ai_flags: List[str] = field(default_factory=list)   # ✅/⚠️ flags
    ai_cover_letter: Optional[str] = None       # draft cover letter
    ai_keywords: Optional[List[str]] = None     # 3-5 key terms from job requirements
    ai_cv_suggestions: Optional[List[str]] = None  # where to add each keyword in CV
    ai_salary: Optional[str] = None             # e.g. "€60–80k/yr" or "€4 500–5 500/mo"
    ai_salary_estimated: bool = False            # True = AI-estimated, False = extracted from posting

    def short(self) -> str:
        """One-line summary for terminal display."""
        work = f"[{self.work_type}]" if self.work_type else ""
        date = f" · {self.date_posted}" if self.date_posted else ""
        return f"{self.title} @ {self.company} — {self.location} {work}{date}"

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "company": self.company,
            "location": self.location,
            "url": self.url,
            "date_posted": self.date_posted,
            "date_deadline": self.date_deadline,
            "work_type": self.work_type,
            "employment_type": self.employment_type,
            "salary": self.salary,
            "source": self.source,
            "ai_summary": self.ai_summary,
            "ai_match_score": self.ai_match_score,
            "ai_flags": self.ai_flags,
            "ai_cover_letter": self.ai_cover_letter,
        }
