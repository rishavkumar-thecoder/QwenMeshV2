@echo off
rem ============================================================
rem  QwenMesh V2 - STOP the whole mesh cleanly
rem  Optional flags:
rem    "Stop QwenMesh.bat" --agents C,G   stop a subset only
rem    "Stop QwenMesh.bat" --no-orphans   skip leftover sweep
rem ============================================================
title QwenMesh V2 - Stop
chcp 65001 >nul
cd /d "C:\Users\RAJEEV KUMAR\QwenMeshV2"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv\Scripts\python.exe not found.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" stop_mesh.py %*
set RC=%ERRORLEVEL%

echo.
pause
exit /b %RC%
