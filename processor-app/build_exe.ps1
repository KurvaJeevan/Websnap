$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv")) {
  python -m venv .venv
}
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt

$models = Resolve-Path "..\backend\models"
if (-not (Test-Path "$models\face_detection_yunet_2023mar.onnx")) {
  Write-Host "Face models missing. Run: cd ..\backend ; python -m app.scripts.download_models"
  exit 1
}

pyinstaller `
  --noconfirm `
  --onefile `
  --windowed `
  --name "WedSnap-Processor" `
  --add-data "$models\face_detection_yunet_2023mar.onnx;models" `
  --add-data "$models\face_recognition_sface_2021dec.onnx;models" `
  processor_app.py

Write-Host ""
Write-Host "Done! Share this single file with your friend:"
Write-Host "  $PSScriptRoot\dist\WedSnap-Processor.exe"
