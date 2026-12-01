param(
    [int]$Port = 8000,
    [ValidateSet("none", "cloudflared", "ngrok")]
    [string]$Tunnel = "none"
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path (Join-Path $PSScriptRoot ".venv"))) {
    Write-Host "Creating virtual environment with uv..." -ForegroundColor Cyan
    uv sync
}

if (-not (Test-Path (Join-Path $PSScriptRoot "sample_data\scenarios.json"))) {
    Write-Host "Generating sample vendor PDF & image bundles..." -ForegroundColor Cyan
    uv run python scripts/generate_samples.py
}

$existing = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1

if ($Tunnel -eq "cloudflared") {
    $cf = if (Test-Path (Join-Path $PSScriptRoot "cloudflared.exe")) {
        Join-Path $PSScriptRoot "cloudflared.exe"
    } elseif (Get-Command cloudflared -ErrorAction SilentlyContinue) {
        "cloudflared"
    } else {
        $null
    }

    if (-not $cf) {
        Write-Error "cloudflared is not installed. Run: winget install Cloudflare.cloudflared"
    }

    $serverJob = $null
    if ($existing) {
        Write-Host "VeriFlow server already running on http://127.0.0.1:$Port (PID $($existing.OwningProcess)). Reusing it." -ForegroundColor Green
    } else {
        Write-Host "Starting VeriFlow on http://127.0.0.1:$Port ..." -ForegroundColor Green
        $serverJob = Start-Job -ScriptBlock {
            param($dir, $p)
            Set-Location $dir
            uv run uvicorn app.main:app --host 127.0.0.1 --port $p
        } -ArgumentList $PSScriptRoot, $Port
        Start-Sleep -Seconds 3
    }

    Write-Host "Opening Cloudflare Quick Tunnel (copy the https://*.trycloudflare.com URL below)..." -ForegroundColor Yellow
    try {
        & $cf tunnel --url "http://127.0.0.1:$Port"
    }
    finally {
        if ($serverJob) {
            Stop-Job $serverJob -ErrorAction SilentlyContinue
            Remove-Job $serverJob -ErrorAction SilentlyContinue
        }
    }
}
elseif ($Tunnel -eq "ngrok") {
    if (-not (Get-Command ngrok -ErrorAction SilentlyContinue)) {
        Write-Error "ngrok is not installed. Run: winget install ngrok.ngrok"
    }

    $serverJob = $null
    if ($existing) {
        Write-Host "VeriFlow server already running on http://127.0.0.1:$Port (PID $($existing.OwningProcess)). Reusing it." -ForegroundColor Green
    } else {
        Write-Host "Starting VeriFlow on http://127.0.0.1:$Port ..." -ForegroundColor Green
        $serverJob = Start-Job -ScriptBlock {
            param($dir, $p)
            Set-Location $dir
            uv run uvicorn app.main:app --host 127.0.0.1 --port $p
        } -ArgumentList $PSScriptRoot, $Port
        Start-Sleep -Seconds 3
    }

    Write-Host "Opening ngrok tunnel (copy the https://*.ngrok-free.app URL below)..." -ForegroundColor Yellow
    try {
        ngrok http $Port
    }
    finally {
        if ($serverJob) {
            Stop-Job $serverJob -ErrorAction SilentlyContinue
            Remove-Job $serverJob -ErrorAction SilentlyContinue
        }
    }
}
else {
    if ($existing) {
        Write-Host "VeriFlow is already running at http://127.0.0.1:$Port (PID $($existing.OwningProcess))." -ForegroundColor Green
        Write-Host "Open http://127.0.0.1:$Port in your browser, or run '.\run.ps1 -Tunnel cloudflared' to get your public link." -ForegroundColor Cyan
    } else {
        Write-Host "Starting VeriFlow on http://127.0.0.1:$Port ..." -ForegroundColor Green
        uv run uvicorn app.main:app --host 127.0.0.1 --port $Port
    }
}
