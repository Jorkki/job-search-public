# Self-hosting the tracker (optional)

The tracker web UI can run entirely on your own machine (`tracker-web`, see
the main README) — you don't need any of this to use the app. This guide is
for anyone who wants the tracker reachable from multiple devices via a small
VPS, so you can update application statuses from your phone, etc.

Assumes a Linux server with Docker, Docker Compose, and a reverse proxy
(examples below use [Caddy](https://caddyserver.com/), which handles HTTPS
automatically).

## 1. Deploy key (optional, for private forks)

If your fork is private, generate a dedicated deploy key so the server can
pull without your personal SSH key:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/deploy_key_job_search -N ""
cat ~/.ssh/deploy_key_job_search.pub   # add to GitHub → your repo → Settings → Deploy keys
```

Add to `~/.ssh/config`:
```
Host github-job-search
    HostName github.com
    User git
    IdentityFile ~/.ssh/deploy_key_job_search
```

## 2. Clone the repo

```bash
cd ~ && git clone git@github.com:YOUR_USERNAME/job-search.git
mkdir -p ~/job-search/data
touch ~/job-search/.env
```

## 3. .env file

```bash
nano ~/job-search/.env
chmod 600 ~/job-search/.env   # owner-only; never world/group readable
```

```
TRACKER_API_KEY=<random secret>   # openssl rand -hex 32

# Required — the web UI Basic Auth is fail-closed. If these are unset the
# tracker returns 503 on every page (see app/web/main.py _require_auth).
# Do NOT set TRACKER_DEV on the server — that switch disables auth and is for
# local development only.
TRACKER_USER=youruser
TRACKER_PASS=<strong-password>
```

> **Keep your AI provider key off the server.** The AI analysis
> (`--summarize`, `tracker analyze`) runs only from the machine you scrape
> from, never in the web container. Leaving `ANTHROPIC_API_KEY` (or whichever
> provider key you use) out of the server `.env` avoids needlessly widening
> the internet-facing container's blast radius. It belongs only in the
> scraping machine's `.env` (see step 7).

> **`.env` hygiene:** the file is `chmod 600` above and is gitignored —
> confirm with `git check-ignore .env` and `git log --all -- .env` (should
> return nothing; it must never have been committed). Make sure any VPS
> backup that includes it lands somewhere trusted.

> **Non-root container:** the image runs as uid 1000, so the bind-mounted
> data dir must be writable by it:
> ```bash
> sudo chown -R 1000:1000 ~/job-search/data
> ```

## 4. Add the service to docker-compose.yml

Copy the block from `deploy/docker-compose.snippet.yml` into your server's
`docker-compose.yml`, replacing `YOUR_USER` with your actual path.

## 5. Add a reverse proxy block

Copy the block from `deploy/Caddyfile.snippet` into your Caddyfile,
replacing `YOUR_DOMAIN`, then:

```bash
sudo systemctl reload caddy
```

Point your domain's DNS at the server (an A/AAAA record, or a CNAME if
you're behind something like Cloudflare).

## 6. Deploy

```bash
docker compose up -d --build tracker
```

## 7. Local machine .env additions

On the machine(s) you run the scraper from, point it at your deployed tracker:

```
TRACKER_URL=https://YOUR_DOMAIN
TRACKER_API_KEY=<same secret as the server>
```

If you're using Cloudflare Access (or a similar edge auth layer) in front of
the tracker, also add its service-token credentials:

```
CF_CLIENT_ID=<service token client ID>
CF_CLIENT_SECRET=<service token secret>
```

## Updating

```bash
cd ~/job-search && git pull
docker compose up -d --build tracker
```

## Rotating credentials

`TRACKER_API_KEY`, `TRACKER_USER`, and `TRACKER_PASS` are static secrets with
no expiry. If one leaks (committed `.env`, shared screen, stale backup),
rotate it manually — there's no automatic invalidation:

1. **Generate** a new value (`openssl rand -hex 32` for the API key; a strong
   passphrase for `TRACKER_PASS`).
2. **Update** `~/job-search/.env` on the server and re-apply `chmod 600`.
3. **Redeploy** so the container picks up the new value:
   ```bash
   docker compose up -d --build tracker
   ```
4. **Update the scraping machine's `.env`** with the matching new
   `TRACKER_API_KEY` (and the new Basic Auth credentials in your browser /
   password manager).
5. **Confirm the old value is rejected** — an API call with the previous key
   should now return `401`:
   ```bash
   curl -s -o /dev/null -w '%{http_code}\n' -H "X-API-Key: <OLD_KEY>" \
     https://YOUR_DOMAIN/api/jobs   # expect 401
   ```

A full secrets manager (Vault, etc.) is overkill for a single-user app — env
vars are fine as long as rotation is possible and documented, which it now is.
