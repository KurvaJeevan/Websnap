# WedSnap

Live wedding photo sharing. Photographers upload (or a camera folder feeds in) photos, originals are stored in **your
Google Drive**, and guests scan a QR code, take a selfie, and get only the photos they appear in.

## Status: all six milestones built
| Area | State |
|---|---|
| Accounts, three role dashboards, strict backend permissions, audit log | Built, 84 automated tests |
| Weddings, QR codes (download, full screen, revoke), guest landing page | Built, tested |
| Photo upload, queue, retries, duplicates, thumbnails, gallery, downloads, zip | Built, tested with a stand-in Drive and local storage |
| Google Drive (OAuth, folders, upload, quota, reconnect) | Built; **tested against mocks only, never against real Google** |
| Face detection, templates, selfie search, consent, purge and expiry | Built; **tested with a stand-in model, real accuracy unmeasured** |
| Camera folder uploader agent | Built, tested |
| Security and privacy tests | Automated tests done; no external penetration test |
| Real-wedding testing | **Yours to do:** see `docs/REAL_WEDDING_CHECKLIST.md` |

Read `docs/ARCHITECTURE.md` (design and what differs from the brief), `docs/AI_MODELS.md` (licences, accuracy),
`docs/PRIVACY.md`, `docs/SECURITY.md`, `docs/GOOGLE_SETUP.md`, `docs/DEPLOYMENT.md`.

## Quick start on Windows (laptop)
Needs Python 3.11+ and Node.js 20 LTS. `scripts\setup.ps1` and `scripts\run-dev.ps1` do the steps below (untested on Windows,
so the manual steps are the reference).

1. **Backend**
   ```powershell
   cd backend
   python -m venv .venv ; .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   Copy-Item ..\.env.example .env      # then set SECRET_KEY (command is inside the file) and keep a copy of it
   alembic upgrade head
   python -m app.scripts.download_models
   ```
   If PowerShell blocks the activate script: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
2. **Website:** `cd frontend ; npm install`
3. **Your accounts** (password is typed at a prompt, never stored in a file):
   ```powershell
   cd backend
   python -m app.scripts.create_user --email you@example.com --role developer
   python -m app.scripts.create_user --email admin@example.com --role admin
   ```
   Use different emails. The Admin creates photographers from the Admin dashboard and shares one-time invite links.
4. **Run** (three windows): 
`.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --port 8000 --reload` and `uvicorn app.main:app --port 8000` and `.\.venv\Scripts\Activate.ps1; python -m app.workers.worker` in `backend`, then `npm run dev` in `frontend`. Open http://localhost:3000.
5. **Google Drive:** follow `docs/GOOGLE_SETUP.md`. Until then storage runs in clearly labelled **test mode** (local folder).
6. **Test on a phone:** guests' phones cannot reach `localhost`. For a quick test put the phone on the same Wi-Fi, run
   `npm run dev -- -H 0.0.0.0`, and set `GUEST_BASE_URL=http://<your-PC-IP>:3000` before creating the QR code. For real use, deploy (see `docs/DEPLOYMENT.md`).

`BACKEND_URL` (website to API address) is read when the website is **built**. Default `http://127.0.0.1:8000`.

## Tests
```powershell
cd backend ; python -m pytest -q          # 84 tests
cd ..\uploader-agent ; python -m pytest -q # 4 tests
```
Run `npm run build` in `frontend` to check the website compiles.

## Day-to-day
* Photographer: create wedding > print or show the QR code > drop photos in, or run the uploader agent.
* Photos show "Saving", "Waiting for face search", then "Ready for guests". Fix "Needs attention" with Retry.
* Developer dashboard: health check, Drive status and quota, queues, failures, backups.
* Backups: Developer dashboard > Back up now. Restore: `python -m app.scripts.restore_backup <file>` with everything stopped.

## Known gaps
No 2FA, no email sending (links are shown for you to pass on), no cover-image upload, no Canon-specific integration, no
payment or multi-tenant billing. See `docs/SECURITY.md` and `docs/ARCHITECTURE.md`.

Never commit `.env`, OAuth secrets, models' hash records you don't want public, or the `data/` folder.
