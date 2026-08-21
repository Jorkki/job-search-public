"""
Tracker web UI — FastAPI + Jinja2.

Run:
    uvicorn app.web.main:app --reload --port 8000
    # or via the script:
    tracker-web

Auth (production):
    Browser UI is protected by HTTP Basic Auth, which is fail-closed: unless
    TRACKER_DEV=1 is explicitly set, TRACKER_USER and TRACKER_PASS MUST both be
    set or every page returns 503. This ensures a missing/typo'd env var can
    never silently leave the UI open in production.
    Set TRACKER_API_KEY to protect the POST /api/jobs endpoint used by the scraper.

Local development:
    Set TRACKER_DEV=1 in your .env to disable Basic Auth for local runs.
"""

import ipaddress
import json
import os
import secrets
import socket
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin, urlparse

from fastapi import Body, Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates

from app.db import tracker as db

app = FastAPI(title="Job Tracker")

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.filters["from_json"] = json.loads

STATUS_BADGE = {
    "bookmarked":   "secondary",
    "applied":      "primary",
    "interviewing": "warning",
    "offer":        "success",
    "rejected":     "danger",
    "withdrawn":    "light",
}

_security = HTTPBasic(auto_error=False)


def _require_auth(credentials: Optional[HTTPBasicCredentials] = Depends(_security)):
    """HTTP Basic Auth guard — fail-closed.

    Disabled only when TRACKER_DEV=1 is explicitly set (local dev). Otherwise
    TRACKER_USER and TRACKER_PASS must both be configured; if either is missing
    the guard returns 503 rather than silently serving the UI unprotected.
    """
    if os.getenv("TRACKER_DEV") == "1":
        return
    user = os.getenv("TRACKER_USER", "")
    pwd  = os.getenv("TRACKER_PASS", "")
    if not user or not pwd:
        raise HTTPException(
            status_code=503,
            detail="Auth not configured: set TRACKER_USER and TRACKER_PASS "
                   "(or TRACKER_DEV=1 for local development).",
        )
    if not credentials or not (
        secrets.compare_digest(credentials.username.encode(), user.encode()) and
        secrets.compare_digest(credentials.password.encode(), pwd.encode())
    ):
        raise HTTPException(status_code=401, headers={"WWW-Authenticate": "Basic"})


@app.get("/healthz")
async def healthz():
    """Unauthenticated liveness probe for Docker HEALTHCHECK / compose --wait."""
    return {"status": "ok"}


def _to_dict(row) -> Optional[dict]:
    return dict(row) if row else None


def _fmt_month(ym: str) -> str:
    """'2026-05' → 'May 2026'"""
    try:
        return datetime.strptime(ym, "%Y-%m").strftime("%B %Y")
    except ValueError:
        return ym


_SORT_OPTIONS = [
    ("",         "Date Added"),
    ("score",    "Score"),
    ("company",  "Company"),
    ("deadline", "Deadline"),
]


@app.get("/", response_class=HTMLResponse)
async def index(request: Request, status: str = "", month: str = "", sort: str = "",
                _=Depends(_require_auth)):
    all_rows = [_to_dict(r) for r in db.list_all()]
    counts = {s: 0 for s in db.STATUSES}
    for row in all_rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1

    jobs = [_to_dict(r) for r in db.list_all(
        status_filter=status or None,
        month_filter=month or None,
        sort=sort or None,
    )]

    applied_months = [
        {"value": m, "label": _fmt_month(m)}
        for m in db.list_applied_months()
    ]

    today = date.today().isoformat()
    deadline_warn = (date.today() + timedelta(days=3)).isoformat()

    return templates.TemplateResponse(request=request, name="index.html", context={
        "jobs": jobs,
        "statuses": db.STATUSES,
        "status_badge": STATUS_BADGE,
        "current_status": status,
        "current_month": month,
        "current_sort": sort,
        "sort_options": _SORT_OPTIONS,
        "applied_months": applied_months,
        "counts": counts,
        "total": len(all_rows),
        "today": today,
        "deadline_warn": deadline_warn,
    })


@app.get("/app/{app_id}", response_class=HTMLResponse)
async def detail(request: Request, app_id: int, _=Depends(_require_auth)):
    job = _to_dict(db.get(app_id))
    if not job:
        raise HTTPException(status_code=404, detail="Application not found")
    return templates.TemplateResponse(request=request, name="detail.html", context={
        "job": job,
        "statuses": db.STATUSES,
        "status_badge": STATUS_BADGE,
    })


@app.post("/add")
async def add_job(
    title: str = Form(...),
    company: str = Form(...),
    url: str = Form(""),
    location: str = Form(""),
    work_type: str = Form(""),
    status: str = Form("bookmarked"),
    date_deadline: str = Form(""),
    _=Depends(_require_auth),
):
    db.add(title=title, company=company, url=url, location=location,
           work_type=work_type, status=status, date_deadline=date_deadline)
    return RedirectResponse("/", status_code=303)


@app.post("/app/{app_id}/status")
async def update_status(app_id: int, status: str = Form(...), _=Depends(_require_auth)):
    try:
        db.set_status(app_id, status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return RedirectResponse(f"/app/{app_id}", status_code=303)


@app.post("/app/{app_id}/note")
async def add_note(app_id: int, note: str = Form(...), _=Depends(_require_auth)):
    db.add_note(app_id, note)
    return RedirectResponse(f"/app/{app_id}", status_code=303)


@app.post("/app/{app_id}/edit")
async def edit_job(
    app_id: int,
    title: str = Form(...),
    company: str = Form(...),
    location: str = Form(""),
    url: str = Form(""),
    work_type: str = Form(""),
    date_deadline: str = Form(""),
    _=Depends(_require_auth),
):
    db.update(app_id, title=title, company=company,
              location=location, url=url, work_type=work_type,
              date_deadline=date_deadline)
    return RedirectResponse(f"/app/{app_id}", status_code=303)


@app.post("/app/{app_id}/delete")
async def delete_job(app_id: int, redirect_to: str = Form(""), _=Depends(_require_auth)):
    db.deactivate(app_id)
    target = f"/{redirect_to}" if redirect_to else "/"
    return RedirectResponse(target, status_code=303)


@app.post("/bulk-deactivate")
async def bulk_deactivate(request: Request, _=Depends(_require_auth)):
    form = await request.form()
    ids = [int(v) for v in form.getlist("ids") if v.isdigit()]
    db.deactivate_many(ids)
    status = form.get("status", "")
    month = form.get("month", "")
    qs = "&".join(p for p in [f"status={status}" if status else "", f"month={month}" if month else ""] if p)
    return RedirectResponse(f"/?{qs}" if qs else "/", status_code=303)


# ---------------------------------------------------------------------------
# Scraper API — used by the Mac job-search CLI when TRACKER_URL is set
# ---------------------------------------------------------------------------

_API_FIELDS = {"title", "company", "location", "url", "work_type",
               "status", "score", "notes", "date_deadline",
               "ai_summary", "ai_cover_letter", "ai_keywords", "ai_cv_suggestions",
               "ai_salary", "ai_salary_estimated", "description"}


@app.post("/api/jobs", status_code=201)
async def api_add_job(request: Request, payload: dict = Body(...)):
    """Add a job from the remote scraper. Authenticated by X-API-Key header."""
    key      = request.headers.get("X-API-Key", "")
    expected = os.getenv("TRACKER_API_KEY", "")
    if not expected or not secrets.compare_digest(key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid API key")
    try:
        job_id = db.add(**{k: v for k, v in payload.items() if k in _API_FIELDS})
        return {"id": job_id}
    except sqlite3.IntegrityError:
        # URL already exists — re-activate if soft-deleted, else 409
        url = payload.get("url", "")
        job_id = db.reactivate_if_deleted(url)
        if job_id:
            return {"id": job_id}
        raise HTTPException(status_code=409, detail="URL already tracked")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/jobs")
async def api_list_jobs(request: Request, unscored: bool = False,
                        missing_salary: bool = False, incomplete: bool = False):
    """Return active jobs as JSON.

    ?unscored=true    — only jobs with no AI score
    ?missing_salary   — only jobs with no ai_salary
    ?incomplete=true  — jobs missing ai_salary OR description (use with --force)
    """
    key      = request.headers.get("X-API-Key", "")
    expected = os.getenv("TRACKER_API_KEY", "")
    if not expected or not secrets.compare_digest(key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid API key")
    rows = [_to_dict(r) for r in db.list_all()]
    if unscored:
        rows = [r for r in rows if r["score"] is None]
    if missing_salary:
        rows = [r for r in rows if not r.get("ai_salary")]
    if incomplete:
        rows = [r for r in rows if not r.get("ai_salary") or not r.get("description")]
    return rows


@app.patch("/api/jobs", status_code=200)
async def api_update_job_ai(request: Request, payload: dict = Body(...)):
    """Update AI analysis fields for an existing job, matched by URL."""
    key      = request.headers.get("X-API-Key", "")
    expected = os.getenv("TRACKER_API_KEY", "")
    if not expected or not secrets.compare_digest(key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid API key")
    url = payload.get("url")
    if not url:
        raise HTTPException(status_code=400, detail="url required")

    def _to_json_str(v):
        """Accept either a JSON string or a Python list/dict — store as JSON string."""
        if v is None or isinstance(v, str):
            return v
        return json.dumps(v)

    salary_estimated = payload.get("ai_salary_estimated")
    updated = db.update_ai_by_url(
        url,
        score=payload.get("score"),
        ai_summary=_to_json_str(payload.get("ai_summary")),
        ai_cover_letter=payload.get("ai_cover_letter"),
        ai_keywords=_to_json_str(payload.get("ai_keywords")),
        ai_cv_suggestions=_to_json_str(payload.get("ai_cv_suggestions")),
        ai_salary=payload.get("ai_salary"),
        ai_salary_estimated=int(salary_estimated) if salary_estimated is not None else 0,
        description=payload.get("description"),
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"updated": True}


# Snapshot fetches are restricted to these job-board hosts. OP/Nordea/S-ryhmä
# scrapers were removed, but older tracked jobs may still carry those URLs, so
# their domains stay on the allowlist for re-snapshotting existing rows.
_SNAPSHOT_ALLOWED_HOSTS = (
    "duunitori.fi",
    "valtiolle.fi",
    "tyomarkkinatori.fi",
    "s-ryhma.fi",
    "sok.fi",
    "op.fi",
    "nordea.com",
    "nordea.fi",
)


def _host_allowed(host: str) -> bool:
    host = host.lower().rstrip(".")
    return any(host == s or host.endswith("." + s) for s in _SNAPSHOT_ALLOWED_HOSTS)


def _is_safe_fetch_url(url: str) -> bool:
    """SSRF guard: https only, host on the job-board allowlist, and every IP
    the host resolves to must be a public address (blocks private/loopback/
    link-local/reserved ranges and Docker-internal hostnames)."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme != "https":
        return False
    host = parsed.hostname
    if not host or not _host_allowed(host):
        return False
    try:
        infos = socket.getaddrinfo(host, parsed.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return False
    for info in infos:
        try:
            addr = ipaddress.ip_address(info[4][0])
        except ValueError:
            return False
        if (addr.is_private or addr.is_loopback or addr.is_link_local
                or addr.is_reserved or addr.is_multicast or addr.is_unspecified):
            return False
    return True


def _fetch_description_text(url: str) -> Optional[str]:
    """Fetch and extract plain text from a job posting URL using requests + BS4.

    SSRF-hardened: the URL and every redirect hop must pass _is_safe_fetch_url.
    Redirects are followed manually (max 4 hops) so each target is re-validated
    before it is fetched — requests' automatic redirect following would bypass
    the guard.
    """
    import requests as _req
    from bs4 import BeautifulSoup
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "fi-FI,fi;q=0.9,en;q=0.8",
    }
    current = url
    resp = None
    for _ in range(4):
        if not _is_safe_fetch_url(current):
            return None
        try:
            resp = _req.get(current, headers=headers, timeout=15, allow_redirects=False)
        except Exception:
            return None
        if resp.is_redirect or resp.is_permanent_redirect:
            location = resp.headers.get("Location")
            if not location:
                return None
            current = urljoin(current, location)
            continue
        break
    else:
        return None  # redirect chain too long

    try:
        resp.raise_for_status()
    except Exception:
        return None
    soup = BeautifulSoup(resp.text, "lxml")
    el = (
        soup.select_one("div.job-body")
        or soup.select_one("div.job-description")
        or soup.select_one("[class*='description']")
        or soup.select_one("article")
        or soup.select_one("main")
    )
    if el:
        for tag in el(["script", "style", "nav", "header", "footer"]):
            tag.decompose()
        text = el.get_text(separator="\n", strip=True)
    else:
        text = soup.get_text(separator="\n", strip=True)
    return text[:20000] if text else None


@app.post("/app/{app_id}/snapshot")
async def fetch_snapshot(app_id: int, _=Depends(_require_auth)):
    """Fetch and store the job description text from the posting URL."""
    job = _to_dict(db.get(app_id))
    if not job or not job.get("url"):
        raise HTTPException(status_code=404, detail="Application not found or has no URL")
    text = _fetch_description_text(job["url"])
    if not text:
        raise HTTPException(status_code=422, detail="Could not fetch description from URL")
    db.update_description(app_id, text)
    return RedirectResponse(f"/app/{app_id}", status_code=303)


def run():
    import uvicorn
    uvicorn.run("app.web.main:app", host="127.0.0.1", port=8000, reload=True)
