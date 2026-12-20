# تشغيل Vflate PDF Studio بالكامل محلياً (API + Worker + Frontend)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = Join-Path $root "backend\.venv\Scripts\python.exe"

if (-not (Test-Path $py)) {
    Write-Error "لم يتم العثور على البيئة الافتراضية backend\.venv — أنشئها أولاً."
}

Write-Host "Starting FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
Start-Process -FilePath $py -ArgumentList "-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8000" -WorkingDirectory (Join-Path $root "backend")

Write-Host "Starting Background Worker (CPU + GPU + Cloud) ..." -ForegroundColor Cyan
Start-Process -FilePath $py -ArgumentList "-m","app.worker","--mode","all" -WorkingDirectory (Join-Path $root "backend")

Write-Host "Starting Next.js Frontend on http://localhost:3000 ..." -ForegroundColor Green
Start-Process -FilePath "npm.cmd" -ArgumentList "run","dev" -WorkingDirectory (Join-Path $root "frontend")

Write-Host "`nVflate PDF Studio is running!" -ForegroundColor Green
Write-Host "Web Studio : http://localhost:3000"
Write-Host "API Docs   : http://127.0.0.1:8000/docs"
