# WedSnap — Laptop Processor Setup Guide

This guide sets up WedSnap on your Windows laptop so you can upload and process wedding photos fast at full quality, while guests view and download their photos online at **`https://129.203.119.174.nip.io`**.

---

## Before You Start

Install these on Windows:
1. **Python 3.11+** — https://www.python.org/downloads/ *(check **"Add Python to PATH"** during install)*
2. **Node.js 20 LTS** — https://nodejs.org/
3. **Git** — https://git-scm.com/download/win

Ask the WedSnap owner to send you **privately** (never post in a public chat):
1. The pre-configured **`backend/.env`** file
2. Your **WedSnap email & password** (or invite link)

> **Important:** Only **one** background worker should run at a time. Ask the owner to confirm the VPS worker is paused (`sudo systemctl disable --now wedsnap-worker`) before you start yours.

---

## One-Time Setup

### 1. Download the project
Open **PowerShell** and run:
```powershell
git clone https://github.com/KurvaJeevan/Websnap.git
cd Websnap
```

### 2. Set up the Backend & Face Models
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m app.scripts.download_models
```
> If PowerShell blocks activation, run this once and try again:
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
> ```

### 3. Add `backend/.env`
Copy the **`backend/.env`** file the owner sent you into:
```
Websnap\backend\.env
```

Check that these settings are inside `backend/.env` (leave `DATABASE_URL`, `SECRET_KEY`, `GOOGLE_CLIENT_ID`, and `GOOGLE_CLIENT_SECRET` exactly as sent):
```env
APP_ENV=development
COOKIE_SECURE=false
FRONTEND_ORIGIN=http://localhost:3000
GUEST_BASE_URL=https://129.203.119.174.nip.io
GOOGLE_REDIRECT_URI=http://localhost:3000/api/developer/drive/callback
WORKER_EMBEDDED=false
UPLOAD_WORKERS=4
FACE_WORKERS=2
FACE_MAX_EDGE=2048
FACE_MIN_SIZE_PX=16
```

### 4. Set up the Website
Open a **new** PowerShell window:
```powershell
cd Websnap\frontend
npm install
```

---

## Running WedSnap (3 PowerShell Windows)

Every time you process photos, open **3 PowerShell windows** and leave them running:

### Window 1 — Local API
```powershell
cd Websnap\backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --port 8000
```

### Window 2 — Fast Background Worker (uploads + thumbnails + face search)
```powershell
cd Websnap\backend
.\.venv\Scripts\Activate.ps1
python -m app.workers.worker
```
Look for this line:
```
Worker started (4 upload threads + 2 face threads, work-stealing=on, lease=300s)
```

### Window 3 — Local Website
```powershell
cd Websnap\frontend
npm run dev
```

---

## Uploading & Sharing Photos with Guests

1. Open **`http://localhost:3000`** in your browser and sign in.
2. Open your wedding in the **Photographer** dashboard.
3. Drag and drop photos to upload (supports `.jpg`, `.jpeg`, `.png`, `.webp`, `.heic`, `.avif`, `.mpo`).
4. Watch the tabs update automatically:
   - **Saving to storage** → **Waiting for face search** → **Ready for guests**
   - If any file fails to upload, open **Failed uploads** and click **Retry all**.
5. **Share with guests:**
   - Download or show the **Selfie finder QR** *(guests take a selfie and get only photos they appear in)*.
   - *(Optional)* Turn on the **Full gallery QR** *(OFF by default)* if guests should browse all photos with **People** collections and **Sort**.
   - Confirm the QR link starts with **`https://129.203.119.174.nip.io/g/...`** *(never `localhost:3000`)*.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `running scripts is disabled` in PowerShell | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `The staged file is missing` error | Another worker (VPS or Render) stole the job — make sure only **your** worker is running |
| Guest selfie search returns `500` / `InvalidToken` | `SECRET_KEY` in `backend/.env` doesn't match the VPS — re-copy the owner's `backend/.env` |
| Laptop feels slow while processing | Lower `UPLOAD_WORKERS=2` and `FACE_WORKERS=1` in `backend/.env`, then restart Window 2 |
| Group photos miss small faces | Make sure `FACE_MIN_SIZE_PX=16` is in `backend/.env`, then restart Window 2 |

---

## When You're Done

1. Wait until all photos show **Ready for guests** (nothing left in **Saving to storage** or **Waiting for face search**).
2. Close all 3 PowerShell windows.
3. Let the owner know so they can turn the VPS worker back on if needed.

**Security:** Never upload `backend/.env`, passwords, or `SECRET_KEY` to GitHub, Google Docs, or public group chats.
