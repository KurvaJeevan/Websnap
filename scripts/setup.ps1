# One-time setup on Windows. NOTE: written without access to a Windows machine; read it before running.
$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot\..\backend"
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) {
  Copy-Item ..\.env.example .env
  $key = & .\.venv\Scripts\python.exe -c "import secrets;print(secrets.token_urlsafe(48))"
  (Get-Content .env) -replace '^SECRET_KEY=.*', "SECRET_KEY=$key" | Set-Content .env
  Write-Host "Created backend\.env with a new SECRET_KEY. Back it up somewhere safe."
}
& .\.venv\Scripts\alembic.exe upgrade head
& .\.venv\Scripts\python.exe -m app.scripts.download_models
Set-Location ..\frontend
npm install
Write-Host "`nDone. Next: create your accounts (README step 3), then run scripts\run-dev.ps1"
