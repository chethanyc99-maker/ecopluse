@echo off
setlocal EnableExtensions

REM Restore valid Windows ComSpec inside this session
if exist "%SystemRoot%\System32\cmd.exe" (
    set "ComSpec=%SystemRoot%\System32\cmd.exe"
)

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"
set "BACKEND_DIR=%ROOT_DIR%\backend"
set "FRONTEND_DIR=%ROOT_DIR%\frontend"
set "BACKEND_PY="
set "NODE_EXE=node"

REM Find a Python environment that can actually import uvicorn and app.main
call :check_python "%BACKEND_DIR%\.venv\Scripts\python.exe"
if not defined BACKEND_PY call :check_python "%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
if not defined BACKEND_PY call :check_python "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined BACKEND_PY call :check_python "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not defined BACKEND_PY call :check_python "python"

if not defined BACKEND_PY (
    echo [EcoPulse] No ready Python environment found. Installing backend packages...
    if exist "%BACKEND_DIR%\.venv\Scripts\python.exe" (
        set "INSTALL_PY=%BACKEND_DIR%\.venv\Scripts\python.exe"
    ) else (
        set "INSTALL_PY=python"
    )
    pushd "%BACKEND_DIR%"
    "%INSTALL_PY%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [EcoPulse] Backend pip install failed. Checking import error:
        "%INSTALL_PY%" -c "import uvicorn, app.main"
        popd
        pause
        exit /b 1
    )
    popd
    call :check_python "%INSTALL_PY%"
)

if not defined BACKEND_PY (
    echo [EcoPulse] ERROR: Backend failed startup import check:
    pushd "%BACKEND_DIR%"
    python -c "import uvicorn, app.main"
    popd
    pause
    exit /b 1
)

where node >nul 2>nul
if errorlevel 1 (
    if exist "%ProgramFiles%\nodejs\node.exe" (
        set "NODE_EXE=%ProgramFiles%\nodejs\node.exe"
    )
)

if not exist "%BACKEND_DIR%\.env" if not exist "%ROOT_DIR%\.env" (
    echo [EcoPulse] Tip: Copy backend\.env.example to backend\.env to configure NASA_FIRMS_MAP_KEY.
)

if not exist "%FRONTEND_DIR%\node_modules\vite\bin\vite.js" (
    echo [EcoPulse] Installing frontend dependencies...
    pushd "%FRONTEND_DIR%"
    call npm install
    if errorlevel 1 (
        popd
        echo [EcoPulse] Failed to install frontend dependencies.
        pause
        exit /b 1
    )
    popd
)

echo [EcoPulse] Using Python: "%BACKEND_PY%"
echo [EcoPulse] Starting FastAPI Backend on http://127.0.0.1:8000 ...
start "EcoPulse Backend (FastAPI)" /D "%BACKEND_DIR%" "%SystemRoot%\System32\cmd.exe" /k "%BACKEND_PY%" -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

echo [EcoPulse] Starting Vite Frontend on http://localhost:5173 ...
start "EcoPulse Frontend (Vite)" /D "%FRONTEND_DIR%" "%SystemRoot%\System32\cmd.exe" /k "%NODE_EXE%" .\node_modules\vite\bin\vite.js

echo [EcoPulse] Waiting for backend health check (http://127.0.0.1:8000/api/health)...
set "API_READY=0"
for /L %%I in (1,1,15) do (
    "%BACKEND_PY%" -c "import urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2); exit(0 if r.status==200 else 1)" >nul 2>nul
    if not errorlevel 1 (
        set "API_READY=1"
        goto :ready
    )
    "%BACKEND_PY%" -c "import time; time.sleep(1)" >nul 2>nul
)

:ready
echo.
if "%API_READY%"=="1" (
    echo [EcoPulse] Backend and Frontend are READY!
    echo   Frontend UI : http://localhost:5173
    echo   Backend API : http://127.0.0.1:8000/api/docs
    start "" "http://localhost:5173"
) else (
    echo [EcoPulse] Backend did not respond within 15s. Check the "EcoPulse Backend" window for errors.
    echo   Frontend UI : http://localhost:5173
    echo   Backend API : http://127.0.0.1:8000/api/docs
)
echo.
exit /b 0

:check_python
set "CAND=%~1"
if "%CAND%"=="" exit /b 1
if not exist "%CAND%" (
    where "%CAND%" >nul 2>nul
    if errorlevel 1 exit /b 1
)
pushd "%BACKEND_DIR%" >nul 2>nul
"%CAND%" -c "import uvicorn, app.main" >nul 2>nul
set "RC=%ERRORLEVEL%"
popd >nul 2>nul
if "%RC%"=="0" (
    set "BACKEND_PY=%CAND%"
    exit /b 0
)
exit /b 1
