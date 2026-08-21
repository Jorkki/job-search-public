"""
Exports AI-enriched job results to a markdown file.
"""

from datetime import datetime
from pathlib import Path
from typing import List

from app.models.job import Job

WORK_TYPE_LABEL = {
    "remote_work": "Remote",
    "hybrid_work": "Hybrid",
    "on_site": "On-site",
}


def export(jobs: List[Job], keywords: List[str], region: str, output_dir: str = "results") -> Path:
    """Write enriched jobs to a timestamped markdown file. Returns the file path."""
    enriched = [j for j in jobs if j.ai_match_score is not None]
    enriched.sort(key=lambda j: j.ai_match_score or 0, reverse=True)

    Path(output_dir).mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    keyword_slug = "_".join(keywords)[:30].replace(" ", "-")
    filename = f"{output_dir}/{timestamp}_{keyword_slug}.md"
    path = Path(filename)

    lines = [
        f"# Job Search Results",
        f"",
        f"**Date**: {datetime.now().strftime('%Y-%m-%d %H:%M')}  ",
        f"**Keywords**: {', '.join(keywords)}  ",
        f"**Region**: {region or 'all Finland'}  ",
        f"**Jobs analysed**: {len(enriched)}",
        f"",
        f"---",
        f"",
    ]

    for i, job in enumerate(enriched, 1):
        score = job.ai_match_score or 0
        score_emoji = "🟢" if score >= 80 else "🟡" if score >= 60 else "🔴"
        wtype = WORK_TYPE_LABEL.get(job.work_type or "", job.work_type or "")

        lines += [
            f"## {i}. {job.title} — {score_emoji} {score}/100",
            f"",
            f"**Company**: {job.company}  ",
            f"**Location**: {job.location}  ",
            f"**Work type**: {wtype}  ",
            f"**Posted**: {job.date_posted or '—'}  ",
            f"**URL**: {job.url}",
            f"",
        ]

        if job.ai_summary:
            lines.append("### Summary")
            for bullet in job.ai_summary:
                lines.append(f"- {bullet}")
            lines.append("")

        green = [f for f in job.ai_flags if f.startswith("✅")]
        red = [f for f in job.ai_flags if f.startswith("⚠️")]

        if green or red:
            lines.append("### Match analysis")
            for f in green:
                lines.append(f)
            for f in red:
                lines.append(f)
            lines.append("")

        if job.ai_cover_letter:
            lines += [
                "### Cover letter draft",
                "",
                job.ai_cover_letter,
                "",
            ]

        lines.append("---")
        lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")
    return path
