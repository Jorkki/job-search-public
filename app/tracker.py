"""
Application tracker CLI.

Commands:
  python -m app.tracker                       # list all applications
  python -m app.tracker list --status applied # filter by status
  python -m app.tracker add <url>             # add from Duunitori URL (auto-fetches title/company)
  python -m app.tracker add --title "..." --company "..." --url "..."  # add manually
  python -m app.tracker status <id> applied   # update status
  python -m app.tracker note <id> "Had a call with the recruiter"
  python -m app.tracker show <id>             # full detail view
  python -m app.tracker delete <id>
"""

import argparse
import json
import os
import sys

import requests
from bs4 import BeautifulSoup
from rich.console import Console
from rich.markup import escape
from rich.table import Table
from rich.panel import Panel
from rich import box

from app.db import tracker as db

console = Console()

STATUS_STYLE = {
    "bookmarked":  "[dim]bookmarked[/dim]",
    "applied":     "[cyan]applied[/cyan]",
    "interviewing":"[yellow]interviewing[/yellow]",
    "offer":       "[green]offer[/green]",
    "rejected":    "[red]rejected[/red]",
    "withdrawn":   "[dim]withdrawn[/dim]",
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "fi-FI,fi;q=0.9,en;q=0.8",
}


def _fetch_job_meta(url: str) -> dict:
    """Try to pull title, company, location from a Duunitori job page."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "lxml")
        title = (soup.select_one("h1.job-header__title") or
                 soup.select_one("h1") or
                 soup.select_one("title"))
        company = (soup.select_one("[class*='company']") or
                   soup.select_one("[class*='employer']"))
        location = soup.select_one("span.job-box__job-location")
        return {
            "title": title.get_text(strip=True) if title else "",
            "company": company.get_text(strip=True) if company else "",
            "location": location.get_text(strip=True).rstrip(" –") if location else "",
        }
    except Exception:
        return {"title": "", "company": "", "location": ""}


def cmd_list(args):
    rows = db.list_all(status_filter=args.status)
    if not rows:
        msg = f"No applications" + (f" with status '{args.status}'" if args.status else "")
        console.print(f"[dim]{msg}[/dim]")
        return

    table = Table(box=box.ROUNDED, show_lines=False, title=f"Applications ({len(rows)})")
    table.add_column("ID", style="dim", width=4)
    table.add_column("Title", max_width=36, style="bold white")
    table.add_column("Company", max_width=22, style="cyan")
    table.add_column("Location", max_width=18)
    table.add_column("Status", max_width=14)
    table.add_column("Score", max_width=6)
    table.add_column("Added", max_width=11)
    table.add_column("Applied", max_width=11)
    table.add_column("Deadline", max_width=11)

    for r in rows:
        table.add_row(
            str(r["id"]),
            r["title"],
            r["company"],
            r["location"] or "",
            STATUS_STYLE.get(r["status"], r["status"]),
            str(r["score"]) if r["score"] is not None else "",
            r["date_added"] or "",
            r["date_applied"] or "",
            r["date_deadline"] or "",
        )
    console.print(table)


def cmd_add(args):
    title, company, location = args.title or "", args.company or "", args.location or ""

    # Auto-fetch from URL if title/company not provided
    if args.url and (not title or not company):
        console.print(f"[dim]Fetching job info from URL...[/dim]")
        meta = _fetch_job_meta(args.url)
        title = title or meta["title"]
        company = company or meta["company"]
        location = location or meta["location"]

    if not title:
        title = console.input("[yellow]Job title: [/yellow]")
    if not company:
        company = console.input("[yellow]Company: [/yellow]")

    app_id = db.add(
        title=title,
        company=company,
        location=location,
        url=args.url or "",
        work_type=args.work_type or "",
        status=args.status or "bookmarked",
        score=args.score,
        notes=args.note or "",
        date_deadline=getattr(args, "date_deadline", None) or "",
    )
    console.print(f"[green]✓ Added #{app_id}: {title} @ {company}[/green]")


def cmd_status(args):
    try:
        ok = db.set_status(args.id, args.status)
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        sys.exit(1)
    if ok:
        console.print(f"[green]✓ #{args.id} → {args.status}[/green]")
    else:
        console.print(f"[red]No application with id {args.id}[/red]")


def cmd_note(args):
    ok = db.add_note(args.id, args.note)
    if ok:
        console.print(f"[green]✓ Note added to #{args.id}[/green]")
    else:
        console.print(f"[red]No application with id {args.id}[/red]")


def cmd_show(args):
    row = db.get(args.id)
    if not row:
        console.print(f"[red]No application with id {args.id}[/red]")
        return

    status_display = STATUS_STYLE.get(row["status"], row["status"])
    salary_display = ""
    if row["ai_salary"]:
        if row["ai_salary_estimated"]:
            salary_display = f"  |  Salary: [dim]~{row['ai_salary']} (estimated)[/dim]"
        else:
            salary_display = f"  |  Salary: {row['ai_salary']}"
    lines = [
        f"[bold]{row['title']}[/bold] @ [cyan]{row['company']}[/cyan]",
        f"Location: {row['location'] or '—'}  |  Work type: {row['work_type'] or '—'}",
        f"Status: {status_display}  |  Match score: {row['score'] or '—'}{salary_display}",
        f"Added: {row['date_added']}  |  Applied: {row['date_applied'] or '—'}  |  Replied: {row['date_replied'] or '—'}  |  Deadline: {row['date_deadline'] or '—'}",
        f"URL: [dim]{row['url'] or '—'}[/dim]",
    ]
    if row["notes"]:
        lines += ["", "[bold]Notes:[/bold]", row["notes"]]

    if row["ai_summary"]:
        summary = json.loads(row["ai_summary"]) if isinstance(row["ai_summary"], str) else row["ai_summary"]
        lines += ["", "[bold]AI Summary:[/bold]"]
        for b in summary:
            lines.append(f"  • {b}")

    if row["ai_keywords"]:
        keywords = json.loads(row["ai_keywords"]) if isinstance(row["ai_keywords"], str) else row["ai_keywords"]
        suggestions = json.loads(row["ai_cv_suggestions"]) if row["ai_cv_suggestions"] else []
        lines += ["", "[bold]CV keywords:[/bold]"]
        for kw, sug in zip(keywords, suggestions or []):
            lines.append(f"  [cyan]{kw}[/cyan] — {sug}")

    if row["ai_cover_letter"]:
        lines += ["", "[bold]Cover letter draft:[/bold]", row["ai_cover_letter"]]

    console.print(Panel("\n".join(lines), title=f"Application #{row['id']}", border_style="cyan"))


def _push_ai_rows(rows, tracker_url, headers):
    """PATCH AI fields for a list of rows to the remote tracker. Returns (updated, skipped, errors)."""
    import requests as _req
    updated = skipped = errors = 0
    for row in rows:
        if not row.get("url"):
            skipped += 1
            continue
        payload = {
            "url":                 row["url"],
            "score":               row["score"],
            "ai_summary":          row["ai_summary"],
            "ai_cover_letter":     row["ai_cover_letter"],
            "ai_keywords":         row["ai_keywords"],
            "ai_cv_suggestions":   row["ai_cv_suggestions"],
            "ai_salary":           row.get("ai_salary"),
            "ai_salary_estimated": row.get("ai_salary_estimated", 0),
            "description":         row.get("description"),
        }
        try:
            resp = _req.patch(f"{tracker_url}/api/jobs", json=payload, headers=headers, timeout=10)
            if resp.status_code == 404:
                skipped += 1
            else:
                resp.raise_for_status()
                updated += 1
        except Exception as exc:
            console.print(f"[red]  Error for '{row.get('title', row.get('url', '?'))}': {exc}[/red]")
            errors += 1
    return updated, skipped, errors


def cmd_analyze(args):
    from dotenv import load_dotenv
    load_dotenv()

    from app.models.job import Job
    from app.ai.profile import ProfileNotFound
    from app.ai.providers import ProviderError, resolve
    from app.ai.summarizer import JobSummarizer

    try:
        provider = resolve(provider=args.provider, model=args.model)
        summarizer = JobSummarizer(provider)
    except (ProviderError, ProfileNotFound) as exc:
        # escape(): these messages contain brackets rich would eat as markup.
        console.print(f"[red]{escape(str(exc))}[/red]")
        sys.exit(1)

    console.print(f"[dim]Using {provider.label}[/dim]")

    tracker_url = None
    remote_headers = None

    if args.remote:
        tracker_url = os.getenv("TRACKER_URL", "").rstrip("/")
        api_key_remote = os.getenv("TRACKER_API_KEY", "")
        if not tracker_url or not api_key_remote:
            console.print("[red]TRACKER_URL and TRACKER_API_KEY must be set in .env[/red]")
            sys.exit(1)
        remote_headers = {"X-API-Key": api_key_remote}
        cf_id     = os.getenv("CF_CLIENT_ID", "")
        cf_secret = os.getenv("CF_CLIENT_SECRET", "")
        if cf_id and cf_secret:
            remote_headers["CF-Access-Client-Id"]     = cf_id
            remote_headers["CF-Access-Client-Secret"] = cf_secret
        import requests as _req
        if args.force:
            params = {"incomplete": "true"}
            empty_msg = "No jobs with incomplete AI data on remote tracker."
            fetch_label = "incomplete"
        else:
            params = {"unscored": "true"}
            empty_msg = "No unscored applications on remote tracker."
            fetch_label = "unscored"
        try:
            resp = _req.get(f"{tracker_url}/api/jobs",
                            params=params, headers=remote_headers, timeout=10)
            resp.raise_for_status()
            rows = resp.json()
        except Exception as exc:
            console.print(f"[red]Failed to fetch jobs from remote: {exc}[/red]")
            sys.exit(1)
        if not rows:
            console.print(f"[dim]{empty_msg}[/dim]")
            return
        console.print(f"[dim]Fetched {len(rows)} {fetch_label} job(s) from {tracker_url}...[/dim]\n")
    elif args.all:
        if args.force:
            rows = [r for r in db.list_all() if not r["ai_salary"] or not r["description"]]
            if not rows:
                console.print("[dim]No applications with incomplete AI data to analyse.[/dim]")
                return
            console.print(f"[dim]Analysing {len(rows)} application(s) with incomplete AI data...[/dim]\n")
        else:
            rows = [r for r in db.list_all() if r["score"] is None]
            if not rows:
                console.print("[dim]No unscored applications to analyse.[/dim]")
                return
            console.print(f"[dim]Analysing {len(rows)} unscored application(s)...[/dim]\n")
    else:
        row = db.get(args.id)
        if not row:
            console.print(f"[red]No application with id {args.id}[/red]")
            return
        rows = [row]

    # Apply --since date filter (works for --all, --remote, and single id)
    if getattr(args, "since", None):
        before = len(rows)
        rows = [r for r in rows if (r.get("date_added") or "") >= args.since]
        filtered = before - len(rows)
        if filtered:
            console.print(f"[dim]--since {args.since}: skipped {filtered} older job(s)[/dim]")
        if not rows:
            console.print(f"[dim]No jobs added on or after {args.since}.[/dim]")
            return

    analysed_rows = []
    for row in rows:
        job = Job(
            title=row["title"],
            company=row["company"],
            location=row["location"] or "",
            url=row["url"] or "",
            work_type=row["work_type"] or "",
        )
        console.print(f"[dim]Analysing: {job.title} @ {job.company}...[/dim]")
        job = summarizer.enrich(job, force=getattr(args, "force", False))

        if job.ai_match_score is None:
            console.print(f"[yellow]  Could not analyse — no description fetched (URL may be inaccessible)[/yellow]")
            continue

        if not args.remote:
            db.update_ai(row["id"], job.ai_match_score, job.ai_summary, job.ai_cover_letter,
                         job.ai_keywords, job.ai_cv_suggestions,
                         job.ai_salary, job.ai_salary_estimated,
                         job.description)
        analysed_rows.append({
            "url":                 row["url"],
            "title":               row["title"],
            "score":               job.ai_match_score,
            "ai_summary":          job.ai_summary,
            "ai_cover_letter":     job.ai_cover_letter,
            "ai_keywords":         job.ai_keywords,
            "ai_cv_suggestions":   job.ai_cv_suggestions,
            "ai_salary":           job.ai_salary,
            "ai_salary_estimated": int(job.ai_salary_estimated),
            "description":         job.description,
        })

        score = job.ai_match_score
        color = "green" if score >= 80 else "yellow" if score >= 60 else "red"
        lines = [f"[bold]{job.title}[/bold] @ {job.company}  [{color}]{score}/100[/{color}]"]
        if job.ai_summary:
            for b in job.ai_summary:
                lines.append(f"  • {b}")
        if job.ai_flags:
            lines.append("")
            for f in job.ai_flags:
                lines.append(f"  {f}")
        if job.ai_keywords:
            lines.append("")
            lines.append("[bold]CV keywords:[/bold]")
            for kw, sug in zip(job.ai_keywords, job.ai_cv_suggestions or []):
                lines.append(f"  [cyan]{kw}[/cyan] — {sug}")
        console.print(Panel("\n".join(lines), border_style=color, padding=(0, 1)))

    # Push to remote: always for --remote; conditional on env vars for --all
    if analysed_rows and (args.remote or args.all):
        if not tracker_url:
            tracker_url = os.getenv("TRACKER_URL", "").rstrip("/")
            api_key_remote = os.getenv("TRACKER_API_KEY", "")
            if tracker_url and api_key_remote:
                remote_headers = {"X-API-Key": api_key_remote}
                cf_id     = os.getenv("CF_CLIENT_ID", "")
                cf_secret = os.getenv("CF_CLIENT_SECRET", "")
                if cf_id and cf_secret:
                    remote_headers["CF-Access-Client-Id"]     = cf_id
                    remote_headers["CF-Access-Client-Secret"] = cf_secret
        if tracker_url and remote_headers:
            console.print("\n[dim]Pushing AI results to remote tracker...[/dim]")
            updated, skipped, errors = _push_ai_rows(analysed_rows, tracker_url, remote_headers)
            parts = [f"[green]✓ Pushed {updated} job(s) to remote[/green]"]
            if skipped:
                parts.append(f"[dim]({skipped} not on server)[/dim]")
            if errors:
                parts.append(f"[red]({errors} error(s))[/red]")
            console.print(" ".join(parts))


def cmd_push(args):
    """Push all active local DB entries to the remote tracker."""
    from dotenv import load_dotenv
    load_dotenv()

    tracker_url = os.getenv("TRACKER_URL", "").rstrip("/")
    api_key     = os.getenv("TRACKER_API_KEY", "")
    if not tracker_url or not api_key:
        console.print("[red]TRACKER_URL and TRACKER_API_KEY must be set in .env[/red]")
        sys.exit(1)

    rows = db.list_all()
    if not rows:
        console.print("[dim]No applications in local DB.[/dim]")
        return

    console.print(f"[dim]Pushing {len(rows)} job(s) to {tracker_url}...[/dim]")

    headers = {"X-API-Key": api_key}
    cf_id     = os.getenv("CF_CLIENT_ID", "")
    cf_secret = os.getenv("CF_CLIENT_SECRET", "")
    if cf_id and cf_secret:
        headers["CF-Access-Client-Id"]     = cf_id
        headers["CF-Access-Client-Secret"] = cf_secret

    import requests as _req
    saved = skipped = errors = 0
    for row in rows:
        payload = {
            "title":               row["title"],
            "company":             row["company"],
            "location":            row["location"] or "",
            "url":                 row["url"] or "",
            "work_type":           row["work_type"] or "",
            "status":              row["status"],
            "score":               row["score"],
            "date_deadline":       row["date_deadline"] or "",
            "ai_summary":          row["ai_summary"],
            "ai_cover_letter":     row["ai_cover_letter"],
            "ai_keywords":         row["ai_keywords"],
            "ai_cv_suggestions":   row["ai_cv_suggestions"],
            "ai_salary":           row["ai_salary"],
            "ai_salary_estimated": row["ai_salary_estimated"] or 0,
            "description":         row["description"],
        }
        try:
            resp = _req.post(f"{tracker_url}/api/jobs", json=payload, headers=headers, timeout=10)
            if resp.status_code == 409:
                skipped += 1
            else:
                resp.raise_for_status()
                saved += 1
        except Exception as exc:
            console.print(f"[red]  Error for '{row['title']}': {exc}[/red]")
            errors += 1

    parts = [f"[green]✓ Saved {saved} job(s)[/green]"]
    if skipped:
        parts.append(f"[dim]({skipped} already on server)[/dim]")
    if errors:
        parts.append(f"[red]({errors} error(s))[/red]")
    console.print(" ".join(parts))


def cmd_push_ai(args):
    """Push AI analysis results from local DB to the remote tracker."""
    from dotenv import load_dotenv
    load_dotenv()

    tracker_url = os.getenv("TRACKER_URL", "").rstrip("/")
    api_key     = os.getenv("TRACKER_API_KEY", "")
    if not tracker_url or not api_key:
        console.print("[red]TRACKER_URL and TRACKER_API_KEY must be set in .env[/red]")
        sys.exit(1)

    rows = [r for r in db.list_all() if r["score"] is not None]
    if not rows:
        console.print("[dim]No analysed applications to push.[/dim]")
        return

    console.print(f"[dim]Pushing AI analysis for {len(rows)} job(s)...[/dim]")

    headers = {"X-API-Key": api_key}
    cf_id     = os.getenv("CF_CLIENT_ID", "")
    cf_secret = os.getenv("CF_CLIENT_SECRET", "")
    if cf_id and cf_secret:
        headers["CF-Access-Client-Id"]     = cf_id
        headers["CF-Access-Client-Secret"] = cf_secret

    updated, skipped, errors = _push_ai_rows(rows, tracker_url, headers)
    parts = [f"[green]✓ Updated {updated} job(s)[/green]"]
    if skipped:
        parts.append(f"[dim]({skipped} not on server — run 'job-search --save-tracker' first)[/dim]")
    if errors:
        parts.append(f"[red]({errors} error(s))[/red]")
    console.print(" ".join(parts))


def cmd_delete(args):
    row = db.get(args.id)
    if not row:
        console.print(f"[red]No application with id {args.id}[/red]")
        return
    if not row["is_active"]:
        console.print(f"[dim]#{args.id} is already deactivated[/dim]")
        return
    confirm = console.input(f"Deactivate #{args.id} '{row['title']} @ {row['company']}'? [y/N] ")
    if confirm.lower() == "y":
        db.deactivate(args.id)
        console.print(f"[green]Deactivated #{args.id} (URL kept so it won't be re-added by scraper)[/green]")


def cmd_restore(args):
    row = db.get(args.id)
    if not row:
        console.print(f"[red]No application with id {args.id}[/red]")
        return
    if row["is_active"]:
        console.print(f"[dim]#{args.id} is already active[/dim]")
        return
    db.restore(args.id)
    console.print(f"[green]Restored #{args.id}: {row['title']} @ {row['company']}[/green]")


def cmd_backfill_deadline(args):
    from app.scrapers.deadline_fetcher import fetch_deadline

    status = None if args.all_statuses else (args.status or "bookmarked")
    rows = [r for r in db.list_all(status_filter=status) if not r["date_deadline"] and r["url"]]

    if not rows:
        console.print("[dim]No applications to process — all have deadlines or no URL.[/dim]")
        return

    label = f"status={status}" if status else "all statuses"
    mode = "[yellow](dry run)[/yellow] " if args.dry_run else ""
    console.print(f"\n{mode}[bold]Backfilling deadlines[/bold] — {len(rows)} app(s) with no deadline ({label})\n")

    found = skipped = 0
    for r in rows:
        console.print(f"  [dim]#{r['id']}[/dim] {r['title']} @ {r['company']}", end="  ")
        deadline = fetch_deadline(r["url"])
        if deadline:
            console.print(f"[green]→ {deadline}[/green]")
            if not args.dry_run:
                db.set_deadline(r["id"], deadline)
            found += 1
        else:
            console.print("[dim]not found[/dim]")
            skipped += 1

    console.print()
    parts = [f"[green]✓ {found} deadline(s) {'would be ' if args.dry_run else ''}set[/green]"]
    if skipped:
        parts.append(f"[dim]{skipped} not found — set manually via web UI or tracker show <id>[/dim]")
    console.print("  ".join(parts))


def build_parser():
    p = argparse.ArgumentParser(prog="tracker", description="Track job applications")
    sub = p.add_subparsers(dest="cmd")

    # list
    ls = sub.add_parser("list", help="List applications")
    ls.add_argument("--status", choices=db.STATUSES, help="Filter by status")

    # add
    add_p = sub.add_parser("add", help="Add an application")
    add_p.add_argument("url", nargs="?", default="", help="Duunitori job URL (auto-fetches title/company)")
    add_p.add_argument("--title", help="Job title")
    add_p.add_argument("--company", help="Company name")
    add_p.add_argument("--location", help="Location")
    add_p.add_argument("--work-type", dest="work_type")
    add_p.add_argument("--status", choices=db.STATUSES, default="bookmarked")
    add_p.add_argument("--score", type=int, help="AI match score (0-100)")
    add_p.add_argument("--note", help="Initial note")
    add_p.add_argument("--deadline", dest="date_deadline", help="Application deadline (YYYY-MM-DD)")

    # status
    st = sub.add_parser("status", help="Update application status")
    st.add_argument("id", type=int)
    st.add_argument("status", choices=db.STATUSES)

    # note
    nt = sub.add_parser("note", help="Add a note")
    nt.add_argument("id", type=int)
    nt.add_argument("note")

    # show
    sh = sub.add_parser("show", help="Show full application detail")
    sh.add_argument("id", type=int)

    # delete (soft)
    dl = sub.add_parser("delete", help="Deactivate an application (soft delete, URL retained)")
    dl.add_argument("id", type=int)

    # restore
    rs = sub.add_parser("restore", help="Re-activate a deactivated application")
    rs.add_argument("id", type=int)

    # backfill-deadline
    bf = sub.add_parser("backfill-deadline",
                        help="Fetch and fill missing deadlines from job pages")
    bf.add_argument("--status", choices=db.STATUSES, default="bookmarked",
                    help="Status filter (default: bookmarked)")
    bf.add_argument("--all-statuses", action="store_true",
                    help="Process all statuses, not just bookmarked")
    bf.add_argument("--dry-run", action="store_true",
                    help="Show what would be set without writing to DB")

    # push
    sub.add_parser("push", help="Push all local DB entries to the remote tracker (requires TRACKER_URL + TRACKER_API_KEY)")

    # push-ai
    sub.add_parser("push-ai", help="Push AI analysis from local DB to the remote tracker (requires TRACKER_URL + TRACKER_API_KEY)")

    # analyze
    az = sub.add_parser("analyze", help="AI-analyse a tracked application against your profile")
    az_grp = az.add_mutually_exclusive_group(required=True)
    az_grp.add_argument("id", type=int, nargs="?", help="Application ID to analyse")
    az_grp.add_argument("--all", action="store_true", help="Analyse all unscored applications")
    az_grp.add_argument("--remote", action="store_true",
                        help="Fetch unscored jobs from remote tracker, analyse, and push results back")
    az.add_argument("--force", action="store_true",
                    help="Re-analyse even if already scored; bypass cache. With --all/--remote targets jobs missing salary.")
    az.add_argument("--since", metavar="DATE",
                    help="Only analyse jobs added on or after this date (YYYY-MM-DD).")
    az.add_argument("--provider", metavar="NAME",
                    help="AI provider to use, overriding AI_PROVIDER. See: job-search --list-providers")
    az.add_argument("--model", metavar="ID",
                    help="Model id to use, overriding AI_MODEL.")

    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    commands = {
        "list": cmd_list,
        "add": cmd_add,
        "status": cmd_status,
        "note": cmd_note,
        "show": cmd_show,
        "delete": cmd_delete,
        "restore": cmd_restore,
        "backfill-deadline": cmd_backfill_deadline,
        "analyze": cmd_analyze,
        "push": cmd_push,
        "push-ai": cmd_push_ai,
    }

    if args.cmd in commands:
        commands[args.cmd](args)
    else:
        # Default: show list
        args.status = None
        cmd_list(args)


if __name__ == "__main__":
    main()
