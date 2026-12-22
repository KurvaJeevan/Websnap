# Starts the API, the background worker and the website in three windows. (Untested on Windows.)
$root = Split-Path $PSScriptRoot -Parent
$act = ".\.venv\Scripts\Activate.ps1"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\backend'; $act; uvicorn app.main:app --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\backend'; $act; python -m app.workers.worker"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\frontend'; npm run dev"
Write-Host "Open http://localhost:3000"
