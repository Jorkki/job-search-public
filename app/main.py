"""
Job Search CLI

Usage:
  python -m app.main                             # search Duunitori (default)
  python -m app.main --source all               # search all sources
  python -m app.main --source tyomarkkinatori   # Finnish gov't job portal (Finnish IP only)
  python -m app.main --source valtiolle         # Finnish state (public sector) jobs
  python -m app.main --summarize                 # AI-analyse top 10
  python -m app.main --summarize --top 5
  python -m app.main --keyword "data engineer" --region uusimaa
  python -m app.main --remote-only
  python -m app.main --debug
"""

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console
from rich.markup import escape
from rich.table import Table
from rich.panel import Panel
from rich import box

from app.scrapers.duunitori import DuunitoriScraper, SearchParams, WorkType
from app.scrapers.tyomarkkinatori import TyomarkkinatoriScraper
from app.scrapers.valtiolle import ValtiolleScaper

ALL_SOURCES = ["duunitori", "tyomarkkinatori", "valtiolle"]

load_dotenv()

console = Console()

DEFAULT_KEYWORDS = [
    "data product owner",
    "solution owner",
    "analytics manager",
    "BI manager",
    "head of data",
    "tietojohtaja",
    "analytiikkapäällikkö",
    "tietopäällikkö",
]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="job-search",
        description="Fetch IT/data job listings from Duunitori.fi",
    )
    p.add_argument("--keyword", "-k", dest="keywords", action="append",
                   metavar="KEYWORD", help='Search keyword (repeatable). Default: "data".')
    p.add_argument("--region", "-r", default="uusimaa",
                   help="Region slug (default: uusimaa). Use empty string for all Finland.")
    p.add_argument("--remote-only", action="store_true",
                   help="Only show fully remote jobs.")
    p.add_argument("--hybrid-only", action="store_true",
                   help="Only show hybrid jobs.")
    p.add_argument("--pages", "-p", type=int, default=2,
                   help="Pages to fetch per keyword (default: 2).")
    p.add_argument("--summarize", "-s", action="store_true",
                   help="AI-analyse jobs against your profile.md (needs an AI provider configured).")
    p.add_argument("--top", type=int, default=10, metavar="N",
                   help="Number of jobs to AI-analyse when --summarize is set (default: 10).")
    p.add_argument("--provider", metavar="NAME",
                   help="AI provider to use, overriding AI_PROVIDER. See --list-providers.")
    p.add_argument("--model", metavar="ID",
                   help="Model id to use, overriding AI_MODEL.")
    p.add_argument("--list-providers", action="store_true",
                   help="List the supported AI providers and exit.")
    p.add_argument("--output", "-o", choices=["table", "json", "urls"], default="table",
                   help="Output format (default: table).")
    p.add_argument("--save-json", metavar="FILE",
                   help="Save results to a JSON file.")
    p.add_argument("--source", nargs="+", default=["duunitori"],
                   choices=ALL_SOURCES + ["all"],
                   metavar="SOURCE",
                   help=f"Sources to search. Options: {', '.join(ALL_SOURCES)}, all. Default: duunitori")
    p.add_argument("--debug", action="store_true",
                   help="Save raw HTML pages to ./debug_html/ for inspection.")
    p.add_argument("--verbose", "-v", action="store_true",
                   help="Show debug log output.")
    p.add_argument("--save-tracker", action="store_true",
                   help="After displaying results, prompt to bookmark selected jobs in the tracker DB.")
    return p


def _save_to_tracker(jobs):
    """Interactively prompt which jobs from the results list to bookmark in the tracker."""
    import sqlite3
    from app.db import tracker as db

    console.print(
        "\n[bold]Save to tracker[/bold] — enter job numbers (e.g. [cyan]1,3,5[/cyan]), "
        "[cyan]all[/cyan], or blank to skip:"
    )
    raw = input("> ").strip()
    if not raw:
        console.print("[dim]Nothing saved.[/dim]")
        return

    if raw.lower() == "all":
        indices = list(range(len(jobs)))
    else:
        try:
            indices = [int(x.strip()) - 1 for x in raw.split(",") if x.strip()]
        except ValueError:
            console.print("[red]Invalid input — nothing saved.[/red]")
            return

    tracker_url = os.getenv("TRACKER_URL", "").rstrip("/")
    api_key     = os.getenv("TRACKER_API_KEY", "")
    remote      = bool(tracker_url and api_key)

    if remote:
        console.print(f"[dim]Saving to local DB and remote tracker: {tracker_url}[/dim]")
    else:
        console.print("[dim]Saving to local DB.[/dim]")

    local_saved = local_skipped = remote_saved = remote_skipped = errors = 0
    for i in indices:
        if not (0 <= i < len(jobs)):
            continue
        job = jobs[i]
        payload = dict(
            title=job.title,
            company=job.company,
            location=job.location or "",
            url=job.url,
            work_type=job.work_type or "",
            status="bookmarked",
            score=job.ai_match_score,
            date_deadline=job.date_deadline or "",
            ai_summary=json.dumps(job.ai_summary) if job.ai_summary else None,
            ai_keywords=json.dumps(job.ai_keywords) if job.ai_keywords else None,
            ai_cv_suggestions=json.dumps(job.ai_cv_suggestions) if job.ai_cv_suggestions else None,
            ai_salary=job.ai_salary or None,
            ai_salary_estimated=int(job.ai_salary_estimated) if job.ai_salary_estimated else 0,
        )

        # Always save to local DB
        try:
            db.add(**payload)
            local_saved += 1
        except sqlite3.IntegrityError:
            local_skipped += 1

        # Also POST to remote if configured
        if remote:
            try:
                import requests as _req
                headers = {"X-API-Key": api_key}
                cf_id     = os.getenv("CF_CLIENT_ID", "")
                cf_secret = os.getenv("CF_CLIENT_SECRET", "")
                if cf_id and cf_secret:
                    headers["CF-Access-Client-Id"]     = cf_id
                    headers["CF-Access-Client-Secret"] = cf_secret
                resp = _req.post(
                    f"{tracker_url}/api/jobs",
                    json=payload,
                    headers=headers,
                    timeout=10,
                )
                if resp.status_code == 409:
                    remote_skipped += 1
                else:
                    resp.raise_for_status()
                    remote_saved += 1
            except Exception as exc:
                console.print(f"[red]Remote error for '{job.title}': {exc}[/red]")
                errors += 1

    parts = [f"[green]✓ Saved {local_saved} job(s) to local DB[/green]"]
    if local_skipped:
        parts.append(f"[dim]({local_skipped} already in local DB)[/dim]")
    if remote:
        parts.append(f"[green]+ {remote_saved} to remote[/green]")
        if remote_skipped:
            parts.append(f"[dim]({remote_skipped} already on server)[/dim]")
    if errors:
        parts.append(f"[red]({errors} remote error(s))[/red]")
    console.print(" ".join(parts))


def print_providers():
    """Print the supported AI providers and how to configure each."""
    from app.ai.providers import PRESETS

    table = Table(
        title="AI providers — set AI_PROVIDER in .env, or pass --provider",
        box=box.ROUNDED,
    )
    table.add_column("Provider", style="bold cyan")
    table.add_column("Name")
    table.add_column("API key env var", style="dim")
    # Fold rather than ellipsize — a truncated model-list URL is useless.
    table.add_column("Model", overflow="fold")

    for preset in PRESETS.values():
        if preset.default_model:
            model = f"[green]{preset.default_model}[/green] [dim](default)[/dim]"
        else:
            model = "[yellow]set AI_MODEL[/yellow]"

        table.add_row(
            preset.name,
            preset.label + (f"\n[dim]{preset.notes}[/dim]" if preset.notes else ""),
            " / ".join(preset.key_env) if preset.key_required else "[dim]not needed[/dim]",
            f"{model}\n[dim]{preset.models_url}[/dim]",
        )

    console.print(table)
    console.print(
        "[dim]Non-Anthropic providers need the openai package: "
        'pip install -e ".\\[openai]"[/dim]\n'
    )


def print_ai_results(jobs):
    """Print enriched jobs sorted by match score as rich panels."""
    enriched = [j for j in jobs if j.ai_match_score is not None]
    enriched.sort(key=lambda j: j.ai_match_score or 0, reverse=True)

    console.print(f"\n[bold cyan]AI Analysis — top {len(enriched)} results ranked by match[/bold cyan]\n")

    for job in enriched:
        score = job.ai_match_score or 0
        if score >= 80:
            score_color = "green"
        elif score >= 60:
            score_color = "yellow"
        else:
            score_color = "red"

        header = (
            f"[bold]{job.title}[/bold]  [{score_color}]{score}/100[/{score_color}]\n"
            f"[cyan]{job.company}[/cyan]  ·  {job.location}  ·  {job.work_type or ''}\n"
            f"[dim]{job.url}[/dim]"
        )

        body_lines = []
        if job.ai_summary:
            for bullet in job.ai_summary:
                body_lines.append(f"• {bullet}")
        if job.ai_flags:
            body_lines.append("")
            for flag in job.ai_flags:
                body_lines.append(flag)
        console.print(Panel(
            header + "\n\n" + "\n".join(body_lines),
            border_style=score_color,
            padding=(0, 1),
        ))


def print_table(jobs):
    """Print job listings as a rich table."""
    has_ai = any(j.ai_match_score is not None for j in jobs)

    table = Table(
        title=f"Job listings ({len(jobs)} found)",
        box=box.ROUNDED,
        show_lines=False,
    )
    table.add_column("#", style="dim", width=4)
    table.add_column("Title", style="bold white", max_width=38)
    table.add_column("Company", style="cyan", max_width=22)
    table.add_column("Location", max_width=18)
    table.add_column("Type", max_width=10)
    table.add_column("Posted", max_width=10)
    if has_ai:
        table.add_column("Match", max_width=7)

    for i, job in enumerate(jobs, 1):
        wtype_display = {
            "remote_work": "[green]remote[/green]",
            "hybrid_work": "[yellow]hybrid[/yellow]",
            "on_site": "[blue]on-site[/blue]",
        }.get(job.work_type or "", job.work_type or "")

        row = [
            str(i),
            job.title,
            job.company,
            job.location,
            wtype_display,
            job.date_posted or "",
        ]
        if has_ai:
            score = job.ai_match_score
            if score is None:
                row.append("")
            elif score >= 80:
                row.append(f"[green]{score}[/green]")
            elif score >= 60:
                row.append(f"[yellow]{score}[/yellow]")
            else:
                row.append(f"[red]{score}[/red]")

        table.add_row(*row)

    console.print(table)


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_providers:
        print_providers()
        return []

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    keywords = args.keywords or DEFAULT_KEYWORDS
    region = args.region or None

    if args.remote_only:
        work_type = WorkType.REMOTE
    elif args.hybrid_only:
        work_type = WorkType.HYBRID
    else:
        work_type = WorkType.ANY

    params = SearchParams(
        keywords=keywords,
        region=region,
        work_type=work_type,
        max_pages=args.pages,
    )

    debug_dir = Path("debug_html") if args.debug else None
    sources = ALL_SOURCES if "all" in args.source else args.source

    console.print(
        f"\n[bold cyan]Searching:[/bold cyan] {', '.join(sources)}  "
        f"keywords={keywords}  region={region}  work_type={work_type.value or 'any'}\n"
    )

    jobs = []
    seen_urls: set = set()

    def _add(new_jobs):
        for j in new_jobs:
            if j.url not in seen_urls:
                seen_urls.add(j.url)
                jobs.append(j)

    if "duunitori" in sources:
        scraper = DuunitoriScraper(debug_html_dir=debug_dir)
        _add(scraper.search(params))

    if "tyomarkkinatori" in sources:
        tmt = TyomarkkinatoriScraper(debug_html_dir=debug_dir)
        for kw in keywords:
            _add(tmt.search(keyword=kw, max_pages=args.pages))

    if "valtiolle" in sources:
        vlt = ValtiolleScaper(debug_html_dir=debug_dir)
        for kw in keywords:
            _add(vlt.search(keyword=kw, max_pages=args.pages))

    if not jobs:
        console.print("[yellow]No jobs found. Try --debug to inspect the raw HTML.[/yellow]")
        sys.exit(0)

    # --- AI enrichment ---
    if args.summarize:
        from app.ai.profile import ProfileNotFound
        from app.ai.providers import ProviderError, resolve
        from app.ai.summarizer import JobSummarizer
        from app.ai.markdown_export import export as export_md

        try:
            provider = resolve(provider=args.provider, model=args.model)
            summarizer = JobSummarizer(provider)
        except (ProviderError, ProfileNotFound) as exc:
            # escape(): these messages contain brackets rich would eat as markup.
            console.print(f"[red]{escape(str(exc))}[/red]")
            sys.exit(1)

        console.print(f"[dim]Analysing top {args.top} jobs with {provider.label}...[/dim]\n")
        jobs = summarizer.enrich_batch(jobs, limit=args.top)
        jobs.sort(key=lambda j: j.ai_match_score or 0, reverse=True)

        md_path = export_md(jobs, keywords=keywords, region=args.region or "all Finland")
        console.print(f"[green]Results saved → {md_path}[/green]\n")

    # --- Output ---
    if args.output == "json":
        print(json.dumps([j.to_dict() for j in jobs], ensure_ascii=False, indent=2))

    elif args.output == "urls":
        for job in jobs:
            print(job.url)

    else:
        print_table(jobs)
        if args.summarize:
            print_ai_results(jobs)
        if args.save_tracker:
            _save_to_tracker(jobs)

    if args.save_json:
        path = Path(args.save_json)
        path.write_text(
            json.dumps([j.to_dict() for j in jobs], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        console.print(f"\n[green]Saved {len(jobs)} jobs → {path}[/green]")

    return jobs


if __name__ == "__main__":
    main()
