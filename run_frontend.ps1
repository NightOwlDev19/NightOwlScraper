# PowerShell script to start Frontend server
Write-Host "Starting NightOwlScraper Frontend (Next.js)..." -ForegroundColor Cyan
Set-Location -Path "$PSScriptRoot\frontend"

npm run dev
