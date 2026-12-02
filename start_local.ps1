# =============================================================================
# Lanceur local 1-clic (Windows PowerShell) — Backend FastAPI + Frontend Next.js
# Avantage vs Docker : le bouton Playwright "Connecter mes comptes" et le
# pré-remplissage visible fonctionnent directement depuis le dashboard !
# =============================================================================

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendVenvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"

if (-not (Test-Path $BackendVenvPython)) {
    Write-Host "Création du venv Python et installation des dépendances..." -ForegroundColor Yellow
    python -m venv (Join-Path $Root "backend\.venv")
    & (Join-Path $Root "backend\.venv\Scripts\pip.exe") install -r (Join-Path $Root "backend\requirements.txt")
    & (Join-Path $Root "backend\.venv\Scripts\playwright.exe") install chromium
}

Write-Host "Démarrage du Backend FastAPI sur http://localhost:8000 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$Root\backend'; .\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000"

Write-Host "Démarrage du Dashboard Next.js sur http://localhost:3000 ..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$Root\frontend'; npm run dev"

Start-Sleep -Seconds 3
Start-Process "http://localhost:3000"
