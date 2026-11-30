param(
    [int]$Port = 8000,
    [ValidateSet("none", "cloudflared", "ngrok")]
    [string]$Tunnel = "none"
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$Python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Host "Creating virtual environment with uv..." -ForegroundColor Cyan
    uv sync
}

if (-not (Test-Path (Join-Path $PSScriptRoot "sample_data\scenarios.json"))) {
    Write-Host "Generating sample vendor PDF & image bundles..." -ForegroundColor Cyan
    & $Python scripts\generate_samples.py
}

Write-Host "Starting VeriFlow on http://127.0.0.1:$Port ..." -ForegroundColor Green

if ($Tunnel -eq "cloudflared") {
    $cf = if (Test-Path (Join-Path $PSScriptRoot "cloudflared.exe")) {
        Join-Path $PSScriptRoot "cloudflared.exe"
    } elseif (Get-Command cloudflared -ErrorAction SilentlyContinue) {
        "cloudflared"
    } else {
        $null
    }

    if (-not $cf) {
        Write-Error "cloudflared is not installed. Install via: winget install Cloudflare.cloudflared"
    }
    $serverJob = Start-Job -ScriptBlock {
        param($py, $dir, $p)
        Set-Location $dir
        & $py -m uvicorn app.main:app --host 127.0.0.1 --port $p
    } -ArgumentList $Python, $PSScriptRoot, $Port

    Start-Sleep -Seconds 2
    Write-Host "Opening Cloudflare Quick Tunnel (copy the https://*.trycloudflare.com URL below)..." -ForegroundColor Yellow
    try {
        & $cf tunnel --url "http://127.0.0.1:$Port"
    }
    finally {
        Stop-Job $serverJob -ErrorAction SilentlyContinue
        Remove-Job $serverJob -ErrorAction SilentlyContinue
    }
}
elseif ($Tunnel -eq "ngrok") {
    if (-not (Get-Command ngrok -ErrorAction SilentlyContinue)) {
        Write-Error "ngrok is not installed. Install via: winget install ngrok.ngrok"
    }
    $serverJob = Start-Job -ScriptBlock {
        param($py, $dir, $p)
        Set-Location $dir
        & $py -m uvicorn app.main:app --host 127.0.0.1 --port $p
    } -ArgumentList $Python, $PSScriptRoot, $Port

    Start-Sleep -Seconds 2
    Write-Host "Opening ngrok tunnel (copy the https://*.ngrok-free.app URL below)..." -ForegroundColor Yellow
    try {
        ngrok http $Port
    }
    finally {
        Stop-Job $serverJob -ErrorAction SilentlyContinue
        Remove-Job $serverJob -ErrorAction SilentlyContinue
    }
}
else {
    & $Python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
}
