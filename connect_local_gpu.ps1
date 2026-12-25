param(
  [Parameter(Mandatory = $true)]
  [string]$ServerUrl,

  [Parameter(Mandatory = $true)]
  [string]$Token,

  [int]$BatchSize = 2
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Py = Join-Path $Root "backend\.venv\Scripts\python.exe"

if (-not (Test-Path $Py)) {
  Write-Error "Missing local backend virtualenv at $Py. Run .\start.ps1 or install local GPU models first."
  exit 1
}

Write-Host "Connecting local GPU to Vflate VPS ($ServerUrl)..." -ForegroundColor Cyan
Set-Location (Join-Path $Root "backend")
& $Py -m app.remote_gpu_agent --server $ServerUrl --token $Token --batch-size $BatchSize
