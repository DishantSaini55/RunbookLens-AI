# Starts the backend and the frontend. Ctrl+C stops both.
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Run scripts\setup.ps1 first." }

$backend = Start-Process $python -PassThru -NoNewWindow `
    -WorkingDirectory (Join-Path $root "backend") `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--port", "8000", "--no-access-log"
try {
    Write-Host "Open http://127.0.0.1:5173" -ForegroundColor Green
    npm run dev --prefix (Join-Path $root "frontend") -- --host 127.0.0.1
}
finally {
    if (-not $backend.HasExited) { taskkill /PID $backend.Id /T /F | Out-Null }
}
