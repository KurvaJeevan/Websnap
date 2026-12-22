# Deploying WedSnap on an always-on Linux server

**Not tested here.** These steps and the files in `deploy/` were written without access to a server. Follow them on a
fresh machine and fix anything that differs; the application code itself is tested.

## Recommended: one server for everything
An always-on VM (for example Oracle Cloud's Always Free tier, in the Mumbai or Hyderabad region; check current terms
and availability) running Caddy (HTTPS), the API, the worker and the website. This keeps cookies same-origin, avoids
pushing large photo uploads through a third-party proxy, and keeps biometric data in a region you chose.

1. Create an Ubuntu VM, open ports 80 and 443 in both the cloud firewall and `ufw`, and point a domain or subdomain at it.
2. Install: `sudo apt install python3-venv python3-dev nodejs npm caddy` (use Node 20 LTS).
3. `sudo useradd -r -m wedsnap` and put the project in `/opt/wedsnap` owned by that user.
4. Backend:
   ```
   cd /opt/wedsnap/backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   cp ../.env.example .env   # then edit
   ```
   In `.env` set `APP_ENV=production`, a new `SECRET_KEY`, `COOKIE_SECURE=true`, `GUEST_BASE_URL=https://your-domain`,
   `FRONTEND_ORIGIN=https://your-domain`, and the Google values from `docs/GOOGLE_SETUP.md`.
   Then: `.venv/bin/alembic upgrade head` and `.venv/bin/python -m app.scripts.download_models`.
   Create your accounts: `.venv/bin/python -m app.scripts.create_user --email you@example.com --role developer` (and `admin`).
5. Frontend: `cd /opt/wedsnap/frontend && npm ci && BACKEND_URL=http://127.0.0.1:8000 npm run build`
   (`BACKEND_URL` is read at build time).
6. Copy `deploy/wedsnap-*.service` to `/etc/systemd/system/`, then
   `sudo systemctl enable --now wedsnap-api wedsnap-worker wedsnap-web`.
7. Copy `deploy/Caddyfile` to `/etc/caddy/Caddyfile`, set your domain, `sudo systemctl reload caddy`.
8. Sign in as Developer, run **Health check**, connect Drive, and take a **backup**.

Run the API with **one** worker process (as in the unit file): rate limits and the face-search cache live in memory.

## Optional: website on Vercel
Possible, but not recommended until tested: I could not verify how Vercel treats large photo uploads proxied through a
rewrite. If you try it, upload a 20 MB photo through the photographer page before relying on it, and note that
Vercel's Hobby plan is for non-commercial use.

## Backups and restore
Developer dashboard > **Back up now** (also worth a nightly `cron` copy of `data/backups` off the server).
Restore with the API and worker stopped: `.venv/bin/python -m app.scripts.restore_backup data/backups/<file>`.
A restored backup is only readable with the same `SECRET_KEY`.
