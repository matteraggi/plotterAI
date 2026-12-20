<#
.SYNOPSIS
Script rapido per avviare PlotterAI su Windows (PowerShell).

.EXAMPLE
  .\run.ps1            # Avvio All-in-One (FastAPI serve API + UI su http://localhost:8000)
  .\run.ps1 -Build     # Ricompila il frontend Angular e avvia tutto su http://localhost:8000
  .\run.ps1 -Dev       # Modalità sviluppo: backend (:8000) + Angular live-reload (:4200)
  .\run.ps1 -Port 8080 # Porta personalizzata
#>
param(
    [switch]$Dev,
    [switch]$Build,
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $ProjectRoot "backend"
$FrontendDir = Join-Path $ProjectRoot "frontend"
$VenvDir = Join-Path $BackendDir ".venv"
$PythonExe = Join-Path $VenvDir "Scripts\python.exe"
$UvicornExe = Join-Path $VenvDir "Scripts\uvicorn.exe"
$DistIndex = Join-Path $FrontendDir "dist\frontend\browser\index.html"

function Ensure-Backend {
    if (-not (Test-Path $UvicornExe)) {
        Write-Host "[Backend] Creo virtualenv e installo dipendenze in backend\.venv..."
        python -m venv $VenvDir
        & $PythonExe -m pip install --upgrade pip
        & (Join-Path $VenvDir "Scripts\pip.exe") install -r (Join-Path $BackendDir "requirements.txt")
    }
}

function Ensure-FrontendDeps {
    $nodeModules = Join-Path $FrontendDir "node_modules"
    if (-not (Test-Path $nodeModules)) {
        Write-Host "[Frontend] Installo dipendenze npm..."
        Push-Location $FrontendDir
        try {
            npm install
            if ($LASTEXITCODE -ne 0) { throw "npm install fallito" }
        } finally {
            Pop-Location
        }
    }
}

function Ensure-FrontendBuild {
    if ($Build -or -not (Test-Path $DistIndex)) {
        Ensure-FrontendDeps
        Write-Host "[Frontend] Compilo build Angular di produzione..."
        Push-Location $FrontendDir
        try {
            npm run build
            if ($LASTEXITCODE -ne 0) { throw "npm run build fallito" }
        } finally {
            Pop-Location
        }
    }
}

Ensure-Backend

if ($Dev) {
    Ensure-FrontendDeps
    Write-Host ""
    Write-Host "=== PlotterAI — Modalità Sviluppo (Windows) ===" -ForegroundColor Cyan
    Write-Host "  Frontend (live-reload): http://localhost:4200"
    Write-Host "  Backend  (API + docs) : http://localhost:$Port/docs"
    Write-Host "  Premi Ctrl+C per fermare entrambi."
    Write-Host ""

    $backProc = Start-Process -FilePath $UvicornExe `
        -ArgumentList "app.main:app", "--reload", "--host", "0.0.0.0", "--port", "$Port", "--timeout-keep-alive", "30" `
        -WorkingDirectory $BackendDir `
        -PassThru -NoNewWindow

    try {
        Push-Location $FrontendDir
        npm start
    } finally {
        Pop-Location
        if ($backProc -and -not $backProc.HasExited) {
            Write-Host "`nArresto backend..."
            Stop-Process -Id $backProc.Id -Force -ErrorAction SilentlyContinue
        }
    }
} else {
    Ensure-FrontendBuild
    Write-Host ""
    Write-Host "=== PlotterAI — All-in-One (Windows) ===" -ForegroundColor Green
    Write-Host "  App Web  : http://localhost:$Port"
    Write-Host "  API Docs : http://localhost:$Port/docs"
    Write-Host "  Premi Ctrl+C per fermare."
    Write-Host ""

    Push-Location $BackendDir
    try {
        & $UvicornExe app.main:app --reload --host 0.0.0.0 --port "$Port" --timeout-keep-alive 30
    } finally {
        Pop-Location
    }
}
