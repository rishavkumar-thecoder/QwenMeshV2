@echo off
rem ============================================================
rem  QwenMesh V2 - STATUS (read-only health report)
rem ============================================================
title QwenMesh V2 - Status
chcp 65001 >nul
cd /d "C:\Users\RAJEEV KUMAR\QwenMeshV2"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv\Scripts\python.exe not found.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" start_mesh.py --status
echo.
pause
