# Job Search App

An AI-powered job search tool. Scrapes Finnish job boards, scores listings against your own profile using the AI provider of your choice, and tracks applications through a web UI you can reach from any device.

> **Important:** All job boards block cloud/datacenter IPs. Run the scraper locally on a Finnish home or office network.

---

## Setup

```bash
# 1. Install
pip install -e .

# For scraping — two of the three job boards drive a headless browser —
# add the scrape extra, then download the browser itself:
pip install -e ".[scrape]"
playwright install chromium

# Non-Anthropic AI providers also need the openai client:
pip install -e ".[openai]"

# (Extras combine: e.g. pip install -e ".[scrape,openai]")

# 2. Tell the AI who you are
cp profile.example.md profile.md
# Fill profile.md in with your background, target roles, and what to
# weight when scoring listings. It is gitignored — it stays yours.

# 3. Configure
cp .env.example .env

# Optional — somewhere local to keep the CV you're editing
cp cv.example.md cv.md
```

`profile.md` and `cv.md` are both gitignored, so your real details never enter
the repo.

`.env` keys:

| Key | Needed for |
|-----|------------|
| `AI_PROVIDER` | Which AI provider to use (default: `anthropic`) |
| `AI_MODEL` | Model id — optional for Anthropic, required elsewhere |
| `ANTHROPIC_API_KEY` (or the provider's own key var) | AI analysis |
| `PROFILE_PATH` | Optional — profile file location, defaults to `./profile.md` |
| `TRACKER_DEV` | Set to `1` to disable web-UI auth for local dev (see below) |
| `TRACKER_USER` + `TRACKER_PASS` | Web-UI Basic Auth credentials on a deployed tracker |
| `TRACKER_URL` + `TRACKER_API_KEY` | Syncing to a deployed tracker |
| `CF_CLIENT_ID` + `CF_CLIENT_SECRET` | Cloudflare Access service token, if the tracker sits behind it |

The web UI's Basic Auth is **fail-closed**: on a deployed tracker you must set
both `TRACKER_USER` and `TRACKER_PASS`, or every page returns `503` rather than
silently serving unprotected. For local runs, set `TRACKER_DEV=1` to skip auth
entirely.

---

## Bring your own AI

The analysis is not tied to one vendor. Run `job-search --list-providers` for the
full table, or pick one straight from `.env`:

```bash
AI_PROVIDER=anthropic                    # default; AI_MODEL optional
AI_PROVIDER=openai      AI_MODEL=<id>
AI_PROVIDER=google      AI_MODEL=<id>    # Gemini's OpenAI-compatible endpoint
AI_PROVIDER=openrouter  AI_MODEL=<id>    # one key, many vendors
AI_PROVIDER=groq        AI_MODEL=<id>
AI_PROVIDER=mistral     AI_MODEL=<id>
AI_PROVIDER=deepseek    AI_MODEL=<id>
AI_PROVIDER=xai         AI_MODEL=<id>
AI_PROVIDER=together    AI_MODEL=<id>
AI_PROVIDER=ollama      AI_MODEL=<id>    # local — no API key, no per-job cost
AI_PROVIDER=lmstudio    AI_MODEL=<id>    # local — no API key, no per-job cost
AI_PROVIDER=custom      AI_MODEL=<id> AI_BASE_URL=https://…/v1
```

Each provider reads its own conventional key variable (`OPENAI_API_KEY`,
`GEMINI_API_KEY`, `GROQ_API_KEY`, …); `AI_API_KEY` works as a generic fallback.
Anything speaking the OpenAI chat-completions API works via `custom` +
`AI_BASE_URL`.

Both CLIs take `--provider` and `--model` to override `.env` for a single run:

```bash
job-search --summarize --provider ollama --model <local-model>
tracker analyze --all --provider openai --model <id>
```

Only Anthropic ships a default model. Every other vendor renames and retires
model ids often enough that a baked-in default would eventually fail for no
visible reason, so `AI_MODEL` is required there — and the error message links to
that provider's current model list.

---

## 1 — Job Search CLI

Searches job boards and optionally analyses listings with AI.

```bash
# Search Duunitori (default)
job-search

# Search specific sources
job-search --source tyomarkkinatori valtiolle
job-search --source all                        # all 3 sources

# Filter by keyword or region
job-search --keyword "data manager" --region uusimaa

# AI analysis — scores top 10 against your profile.md (requires an AI provider)
job-search --summarize --top 10

# Save results to JSON
job-search --save-json results.json

# Debug — saves raw rendered HTML to ./debug_html/ for selector troubleshooting
job-search --source valtiolle --debug
```

**Sources:** `duunitori` · `tyomarkkinatori` · `valtiolle`

### Save jobs to tracker

After a search, add `--save-tracker`. You'll be prompted to pick which results to save. Jobs are POSTed to the remote tracker if `TRACKER_URL` is set, otherwise saved to the local DB.

```bash
job-search --source all --save-tracker
job-search --source all --summarize --save-tracker   # AI analysis included
```

---

## 2 — Application Tracker

### Web UI

Deploy the tracker to your own server (see `deploy/setup.md`) and it is reachable from any device — optionally behind Cloudflare Access. Point `TRACKER_URL` at it.

For local development:
```bash
tracker-web
# Open http://localhost:8000
```

The web UI shows all active applications with status filtering, applied-month filter (for TE-services reporting), bulk deactivate, keyword search (filters by title/company), and AI analysis panel per job.

### CLI

```bash
tracker                                        # list all active applications
tracker list --status applied                  # filter by status
tracker show <id>                              # full detail with AI analysis
tracker status <id> interviewing               # update status
tracker note <id> "Had a call with HR"         # add a timestamped note
tracker analyze <id>                           # AI score + summary + cover letter
tracker analyze --all                          # analyze all unscored local jobs (auto-pushes to remote)
tracker analyze --remote                       # fetch unscored from remote tracker, analyse, push back
tracker push                                   # bulk-sync local DB → remote tracker
tracker push-ai                                # push AI analysis results → remote tracker
tracker restore <id>                           # re-activate a deactivated job
```

**Status pipeline:** `bookmarked → applied → interviewing → offer / rejected / withdrawn`

Status transitions auto-stamp dates: `applied` sets `date_applied`, `interviewing/offer/rejected` sets `date_replied`.

### Typical workflow

```bash
# 1. Scrape and save jobs directly to the remote tracker
job-search --source all --save-tracker

# 2. AI-analyse the saved jobs (fetches from remote, pushes scores back)
tracker analyze --remote

# View the results at your $TRACKER_URL
```

---

## Project structure

```
app/
  main.py              # job-search CLI (scraper + --save-tracker)
  tracker.py           # tracker CLI (list, analyze, push, push-ai, …)
  scrapers/            # one file per job board
  ai/
    providers.py       # pluggable LLM backends + preset table
    profile.py         # loads your candidate profile
    summarizer.py      # scoring, summaries, keywords, salary
    markdown_export.py # writes results to results/*.md
  db/
    tracker.py         # SQLite tracker DB layer
    cache.py           # SQLite cache for raw scrape results
  models/job.py        # Job dataclass
  web/
    main.py            # FastAPI app (web UI + GET/POST/PATCH /api/jobs)
    templates/         # Jinja2 + Bootstrap 5 templates
profile.example.md     # template — copy to profile.md (gitignored)
cv.example.md          # template — copy to cv.md (gitignored)
data/
  tracker.db           # local SQLite DB (auto-created)
Dockerfile             # production container
deploy/
  docker-compose.snippet.yml
  Caddyfile.snippet
  setup.md             # optional self-hosting guide
demo/
  seed_demo.py         # seeds a throwaway DB with fake jobs
```

---

## Run tests

```bash
pytest tests/ -v
```

---

## License

MIT — see [LICENSE](LICENSE).
