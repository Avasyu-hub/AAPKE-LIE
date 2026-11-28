# Aapke Liye - start the app on this computer
#   .\start.ps1               build the frontend, then serve everything on http://localhost:8080
#   .\start.ps1 -DevFrontend  backend on :8080 + live-reload frontend on http://localhost:5173
param(
    [int]$Port = 8080,
    [switch]$DevFrontend
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " Aapke Liye - local app (backend + frontend)" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# 0. Settings files must exist
foreach ($f in @("backend\.env", "frontend\.env")) {
    if (-not (Test-Path (Join-Path $root $f))) {
        Copy-Item (Join-Path $root "$f.example") (Join-Path $root $f)
        Write-Host "Created $f from $f.example - fill in your keys there." -ForegroundColor Yellow
    }
}

# 1. Frontend: install packages on first run, then build (or start the dev server)
Push-Location "$root\frontend"
if (-not (Test-Path "node_modules")) {
    Write-Host "`nInstalling frontend packages..." -ForegroundColor Yellow
    cmd.exe /c "npm install"
}
if ($DevFrontend) {
    Start-Process cmd.exe -ArgumentList "/k", "npm run dev"
} else {
    Write-Host "`nBuilding frontend..." -ForegroundColor Yellow
    cmd.exe /c "npm run build"
}
Pop-Location

# 2. Backend: install Python packages if missing
Write-Host "`nChecking Python packages..." -ForegroundColor Yellow
& python -c "import fastapi, uvicorn, google.cloud.firestore, gtts, reportlab, PIL, cryptography, dotenv" 2>$null
if ($LASTEXITCODE -ne 0) {
    & python -m pip install -q -r "$root\backend\requirements.txt"
}

# 3. Where to open it
$appUrl = if ($DevFrontend) { "http://localhost:5173" } else { "http://localhost:$Port" }
Write-Host "`nReady!" -ForegroundColor Green
Write-Host "----------------------------------------------------------"
Write-Host "  App:                 $appUrl" -ForegroundColor White
Write-Host "  Officials dashboard: $appUrl/official" -ForegroundColor White
Write-Host "  Backend API docs:    http://localhost:$Port/docs" -ForegroundColor White
Write-Host "  Staff key:           see STAFF_API_KEYS in backend\.env" -ForegroundColor Cyan
Write-Host "----------------------------------------------------------`n"

# 4. Start the backend (keep this window open)
Push-Location "$root\backend"
& python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
Pop-Location
