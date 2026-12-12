$ErrorActionPreference = "Stop"

$cmdExe = Join-Path $env:SystemRoot "System32\cmd.exe"
if (Test-Path $cmdExe) {
    $env:ComSpec = $cmdExe
}

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"

function Test-EcoPulsePython([string]$PyPath) {
    if (-not $PyPath) { return $false }
    if (-not (Test-Path $PyPath)) {
        if (-not (Get-Command $PyPath -ErrorAction SilentlyContinue)) { return $false }
    }
    Push-Location $BackendDir
    try {
        & $PyPath -c "import uvicorn, app.main" *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    } finally {
        Pop-Location
    }
}

$Candidates = @(
    (Join-Path $BackendDir ".venv\Scripts\python.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python314\python.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"),
    "python"
)

$PythonExe = $null
foreach ($c in $Candidates) {
    if (Test-EcoPulsePython $c) {
        $PythonExe = $c
        break
    }
}

if (-not $PythonExe) {
    $InstallPy = if (Test-Path (Join-Path $BackendDir ".venv\Scripts\python.exe")) {
        Join-Path $BackendDir ".venv\Scripts\python.exe"
    } else {
        "python"
    }
    Write-Host "[EcoPulse] Installing backend dependencies into $InstallPy..." -ForegroundColor Yellow
    Push-Location $BackendDir
    try {
        & $InstallPy -m pip install -r requirements.txt
    } finally {
        Pop-Location
    }
    if (-not (Test-EcoPulsePython $InstallPy)) {
        throw "Backend dependencies or app.main import failed."
    }
    $PythonExe = $InstallPy
}

$NodeExe = "node"
if (-not (Get-Command "node" -ErrorAction SilentlyContinue)) {
    $DefaultNode = Join-Path $env:ProgramFiles "nodejs\node.exe"
    if (Test-Path $DefaultNode) { $NodeExe = $DefaultNode }
}

if (-not (Test-Path (Join-Path $BackendDir ".env")) -and -not (Test-Path (Join-Path $RootDir ".env"))) {
    Write-Host "[EcoPulse] Tip: Copy backend\.env.example to backend\.env to configure NASA_FIRMS_MAP_KEY." -ForegroundColor Yellow
}

$ViteBin = Join-Path $FrontendDir "node_modules\vite\bin\vite.js"
if (-not (Test-Path $ViteBin)) {
    Write-Host "[EcoPulse] Installing frontend dependencies..." -ForegroundColor Cyan
    Push-Location $FrontendDir
    try {
        npm install
    } finally {
        Pop-Location
    }
}

Write-Host "[EcoPulse] Using Python: $PythonExe" -ForegroundColor Gray
Write-Host "[EcoPulse] Starting FastAPI Backend (http://127.0.0.1:8000)..." -ForegroundColor Green
Start-Process -FilePath $cmdExe -WorkingDirectory $BackendDir -ArgumentList ('/k "' + $PythonExe + '" -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000')

Write-Host "[EcoPulse] Starting Vite Frontend (http://localhost:5173)..." -ForegroundColor Cyan
Start-Process -FilePath $cmdExe -WorkingDirectory $FrontendDir -ArgumentList ('/k "' + $NodeExe + '" .\node_modules\vite\bin\vite.js')

Write-Host "[EcoPulse] Waiting for backend health check..." -ForegroundColor Gray
$Ready = $false
for ($i = 0; $i -lt 15; $i++) {
    try {
        $resp = Invoke-WebRequest -Uri "http://127.0.0.1:8000/api/health" -TimeoutSec 2 -UseBasicParsing
        if ($resp.StatusCode -eq 200) {
            $Ready = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 1
    }
}

Write-Host ""
if ($Ready) {
    Write-Host "[EcoPulse] Backend and Frontend are READY!" -ForegroundColor Green
    Start-Process "http://localhost:5173"
} else {
    Write-Host "[EcoPulse] Backend did not respond within 15s. Check the Backend console window for errors." -ForegroundColor Yellow
}
Write-Host "  Frontend UI : http://localhost:5173"
Write-Host "  Backend API : http://127.0.0.1:8000/api/docs"
