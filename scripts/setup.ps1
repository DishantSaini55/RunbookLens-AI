# Installs everything for running RunbookLens AI on Windows without Docker.
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

function Invoke-Step([string]$Name, [scriptblock]$Command) {
    Write-Host "== $Name" -ForegroundColor Cyan
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$Name failed with exit code $LASTEXITCODE." }
}

if (-not (Test-Path .venv)) {
    Invoke-Step "Create the Python environment" { py -3.11 -m venv .venv }
}
$python = ".venv\Scripts\python.exe"
Invoke-Step "Install PyTorch for CPU" {
    & $python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.16.0
}
Invoke-Step "Install the backend" { & $python -m pip install -r backend\requirements-dev.txt }
Invoke-Step "Install the frontend" { npm ci --prefix frontend --no-audit --no-fund }

if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    Write-Host "Created .env. Choose the model there."
}
Write-Host "`nReady. Pull the model once:  ollama pull qwen2.5:3b"
Write-Host "Then start the application:  powershell -ExecutionPolicy Bypass -File scripts\start.ps1"
