# PowerShell script to start Backend server
Write-Host "Starting NightOwlScraper Backend (FastAPI)..." -ForegroundColor Cyan
Set-Location -Path $PSScriptRoot

if (Test-Path ".\.venv\Scripts\Activate.ps1") {
    & ".\.venv\Scripts\Activate.ps1"
}

python backend/main.py
