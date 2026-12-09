$ErrorActionPreference = "Continue"

$RootDir = Split-Path -Parent $PSScriptRoot
$DataDir = Join-Path $RootDir "data"
$PidFile = Join-Path $DataDir ".agent-pids.json"

function Test-LocalPort {
    param([int]$Port)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $async = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        $connected = $async.AsyncWaitHandle.WaitOne(300, $false)
        if ($connected) {
            $client.EndConnect($async)
            return $true
        }
        return $false
    }
    catch {
        return $false
    }
    finally {
        $client.Close()
    }
}

Write-Host "Stopping Local-First Personal AI Agent..." -ForegroundColor Cyan

if (-not (Test-Path $PidFile)) {
    Write-Host "[INFO] No tracked agent PID file found at: $PidFile" -ForegroundColor Yellow
    if (Test-LocalPort -Port 8000) {
        Write-Host "[WARN] Port 127.0.0.1:8000 is still listening (started externally)." -ForegroundColor Yellow
    }
    if (Test-LocalPort -Port 3000) {
        Write-Host "[WARN] Port 127.0.0.1:3000 is still listening (started externally)." -ForegroundColor Yellow
    }
    exit 0
}

try {
    $record = Get-Content -Path $PidFile -Raw | ConvertFrom-Json
}
catch {
    Write-Host "[WARN] Could not parse PID file; removing stale file." -ForegroundColor Yellow
    Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
    exit 0
}

foreach ($entry in @(
    @{ Name = "Frontend"; PidValue = $record.frontend_pid },
    @{ Name = "Backend"; PidValue = $record.backend_pid }
)) {
    if ($entry.PidValue) {
        $proc = Get-Process -Id ([int]$entry.PidValue) -ErrorAction SilentlyContinue
        if ($proc) {
            Write-Host "Stopping $($entry.Name) (PID $($entry.PidValue))..."
            & taskkill /PID ([int]$entry.PidValue) /T /F 2>$null | Out-Null
            Write-Host "  [OK] $($entry.Name) stopped." -ForegroundColor Green
        }
        else {
            Write-Host "  [INFO] $($entry.Name) PID $($entry.PidValue) was already stopped." -ForegroundColor Gray
        }
    }
}

Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 400

if (Test-LocalPort -Port 8000) {
    Write-Host "[WARN] Port 127.0.0.1:8000 is still in use by another process." -ForegroundColor Yellow
}
if (Test-LocalPort -Port 3000) {
    Write-Host "[WARN] Port 127.0.0.1:3000 is still in use by another process." -ForegroundColor Yellow
}

Write-Host "Shutdown complete." -ForegroundColor Green
