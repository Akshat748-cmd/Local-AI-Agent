param(
    [switch]$NoBrowser,
    [switch]$Dev
)

$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$DataDir = Join-Path $RootDir "data"
$LogsDir = Join-Path $DataDir "logs"
$PidFile = Join-Path $DataDir ".agent-pids.json"
$BuildIdFile = Join-Path $FrontendDir ".next\BUILD_ID"

function Test-LocalPort {
    param([int]$Port)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $async = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        $connected = $async.AsyncWaitHandle.WaitOne(350, $false)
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

# Resolve configured Ollama URL and model directly from backend Settings
$ConfiguredOllamaUrl = "http://127.0.0.1:11434"
$ConfiguredOllamaModel = ""
if (Test-Path $VenvPython) {
    try {
        Push-Location $BackendDir
        $cfgJson = & $VenvPython -c "import json; from app.config.settings import Settings; s = Settings(); print(json.dumps({'url': s.ollama_base_url, 'model': s.ollama_model}))" 2>$null
        Pop-Location
        if ($cfgJson) {
            $cfgObj = $cfgJson | ConvertFrom-Json
            if ($cfgObj.url) { $ConfiguredOllamaUrl = $cfgObj.url.TrimEnd('/') }
            if ($cfgObj.model) { $ConfiguredOllamaModel = $cfgObj.model }
        }
    }
    catch {
        if ((Get-Location).Path -eq $BackendDir) { Pop-Location }
        # Keep empty model so warning instructs operator cleanly if Settings fails to load.
    }
}

function Test-OllamaStatus {
    try {
        $tags = Invoke-RestMethod -Uri "$ConfiguredOllamaUrl/api/tags" -Method Get -TimeoutSec 3
        $hasModel = $false
        if ($tags -and $tags.models -and $ConfiguredOllamaModel) {
            foreach ($m in $tags.models) {
                if ($m.name -eq $ConfiguredOllamaModel -or $m.name -eq "$($ConfiguredOllamaModel):latest") {
                    $hasModel = $true
                    break
                }
            }
        }
        return @{ Reachable = $true; HasModel = $hasModel }
    }
    catch {
        return @{ Reachable = $false; HasModel = $false }
    }
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Local-First Personal AI Agent - Windows Startup" -ForegroundColor Cyan
Write-Host " Workspace: $RootDir" -ForegroundColor Gray
Write-Host "============================================================" -ForegroundColor Cyan

if (-not (Test-Path $VenvPython)) {
    Write-Host "[ERROR] Python 3.11 virtual environment not found at: $VenvPython" -ForegroundColor Red
    Write-Host "Run INSTALLATION.md steps first to create backend\.venv with D:\Python311\python.exe." -ForegroundColor Yellow
    exit 1
}

if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    Write-Host "[ERROR] Frontend dependencies not found at: $FrontendDir\node_modules" -ForegroundColor Red
    Write-Host "Run: cd frontend && npm install" -ForegroundColor Yellow
    exit 1
}

if (-not (Test-Path $LogsDir)) {
    New-Item -ItemType Directory -Path $LogsDir -Force | Out-Null
}

# 1. Verify Ollama connectivity
Write-Host "[1/4] Checking Ollama ($ConfiguredOllamaUrl)..."
$ollama = Test-OllamaStatus
if (-not $ollama.Reachable) {
    $ollamaExe = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama app.exe"
    $ollamaCli = Get-Command ollama -ErrorAction SilentlyContinue
    if (Test-Path $ollamaExe) {
        Write-Host "      Ollama not responding yet. Launching Ollama desktop service..." -ForegroundColor Yellow
        Start-Process -FilePath $ollamaExe | Out-Null
    }
    elseif ($ollamaCli) {
        Write-Host "      Ollama not responding yet. Starting 'ollama serve'..." -ForegroundColor Yellow
        Start-Process -FilePath $ollamaCli.Source -ArgumentList "serve" -WindowStyle Hidden | Out-Null
    }
    else {
        Write-Host "[WARN] Ollama is not reachable and executable was not found automatically." -ForegroundColor Yellow
    }

    for ($i = 0; $i -lt 15; $i++) {
        Start-Sleep -Seconds 1
        $ollama = Test-OllamaStatus
        if ($ollama.Reachable) { break }
    }
}

if ($ollama.Reachable -and $ollama.HasModel) {
    Write-Host "      [OK] Ollama reachable and model '$ConfiguredOllamaModel' is available." -ForegroundColor Green
}
elseif ($ollama.Reachable) {
    Write-Host "      [WARN] Ollama is reachable, but configured model '$ConfiguredOllamaModel' was not found. Run: ollama pull $ConfiguredOllamaModel" -ForegroundColor Yellow
}
else {
    Write-Host "      [WARN] Ollama is offline. Dashboard will open, but AI chat/planning require Ollama." -ForegroundColor Yellow
}

$pidRecord = @{
    started_at = (Get-Date).ToString("o")
    backend_pid = $null
    frontend_pid = $null
}

# 2. Start Backend (127.0.0.1:8000)
Write-Host "[2/4] Starting FastAPI backend on http://127.0.0.1:8000..."
if (Test-LocalPort -Port 8000) {
    Write-Host "      [WARN] Port 127.0.0.1:8000 is already listening; skipping duplicate backend launch." -ForegroundColor Yellow
}
else {
    $backendOut = Join-Path $LogsDir "backend.stdout.log"
    $backendErr = Join-Path $LogsDir "backend.stderr.log"
    $backendProc = Start-Process -FilePath $VenvPython `
        -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
        -WorkingDirectory $BackendDir `
        -WindowStyle Hidden `
        -RedirectStandardOutput $backendOut `
        -RedirectStandardError $backendErr `
        -PassThru
    $pidRecord.backend_pid = $backendProc.Id
}

# Wait for backend readiness
$backendReady = $false
for ($i = 0; $i -lt 30; $i++) {
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/health" -Method Get -TimeoutSec 2
        if ($health.status -eq "ok") {
            $backendReady = $true
            break
        }
    }
    catch {
        Start-Sleep -Milliseconds 500
    }
}

if (-not $backendReady) {
    Write-Host "[ERROR] FastAPI backend failed to respond on http://127.0.0.1:8000/api/health." -ForegroundColor Red
    Write-Host "Check logs: $LogsDir\backend.stderr.log" -ForegroundColor Yellow
    if ($pidRecord.backend_pid) {
        & taskkill /PID $pidRecord.backend_pid /T /F 2>$null | Out-Null
    }
    exit 1
}
Write-Host "      [OK] FastAPI backend is healthy." -ForegroundColor Green

# 3. Start Frontend (127.0.0.1:3000)
$mode = if ((-not $Dev) -and (Test-Path $BuildIdFile)) { "start" } else { "dev" }
Write-Host "[3/4] Starting Next.js dashboard (mode: $mode) on http://127.0.0.1:3000..."
if (Test-LocalPort -Port 3000) {
    Write-Host "      [WARN] Port 127.0.0.1:3000 is already listening; skipping duplicate frontend launch." -ForegroundColor Yellow
}
else {
    $frontendOut = Join-Path $LogsDir "frontend.stdout.log"
    $frontendErr = Join-Path $LogsDir "frontend.stderr.log"
    $frontendProc = Start-Process -FilePath "cmd.exe" `
        -ArgumentList "/c", "npm run $mode" `
        -WorkingDirectory $FrontendDir `
        -WindowStyle Hidden `
        -RedirectStandardOutput $frontendOut `
        -RedirectStandardError $frontendErr `
        -PassThru
    $pidRecord.frontend_pid = $frontendProc.Id
}

$frontendReady = $false
for ($i = 0; $i -lt 40; $i++) {
    try {
        $resp = Invoke-WebRequest -Uri "http://127.0.0.1:3000" -UseBasicParsing -TimeoutSec 2
        if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 500) {
            $frontendReady = $true
            break
        }
    }
    catch {
        Start-Sleep -Milliseconds 500
    }
}

if (-not $frontendReady) {
    Write-Host "[ERROR] Next.js dashboard failed to respond on http://127.0.0.1:3000." -ForegroundColor Red
    Write-Host "Check logs: $LogsDir\frontend.stderr.log" -ForegroundColor Yellow
    if ($pidRecord.frontend_pid) {
        & taskkill /PID $pidRecord.frontend_pid /T /F 2>$null | Out-Null
    }
    if ($pidRecord.backend_pid) {
        & taskkill /PID $pidRecord.backend_pid /T /F 2>$null | Out-Null
    }
    exit 1
}
Write-Host "      [OK] Next.js dashboard is ready." -ForegroundColor Green

# Persist launched PIDs for stop-agent.bat
$pidRecord | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

Write-Host "[4/4] Startup Complete!" -ForegroundColor Green
Write-Host "      Dashboard : http://127.0.0.1:3000"
Write-Host "      Backend   : http://127.0.0.1:8000/api/system/status"
Write-Host "      Logs      : $LogsDir"
Write-Host "      Stop      : stop-agent.bat"

if (-not $NoBrowser) {
    Start-Process "http://127.0.0.1:3000" | Out-Null
}
