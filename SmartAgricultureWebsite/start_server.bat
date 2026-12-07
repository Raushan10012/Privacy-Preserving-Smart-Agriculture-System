@echo off
title SmartAgri - Unified Flask Server
cd /d "%~dp0"
echo =======================================================
echo   Starting SmartAgri Unified Flask Server (Port 5000)
echo =======================================================

set "PY_CMD="
where py >nul 2>&1
if not errorlevel 1 (
    py -3 -V >nul 2>&1
    if not errorlevel 1 set "PY_CMD=py -3"
)

if not defined PY_CMD (
    where python >nul 2>&1
    if not errorlevel 1 (
        python -V >nul 2>&1
        if not errorlevel 1 set "PY_CMD=python"
    )
)

if not defined PY_CMD (
    echo [ERROR] Python 3 was not found on this PC.
    echo Please install Python 3 from https://www.python.org/downloads/
    pause
    exit /b 1
)

start "" "http://127.0.0.1:5000/index.html"
%PY_CMD% -m backend.app
pause
