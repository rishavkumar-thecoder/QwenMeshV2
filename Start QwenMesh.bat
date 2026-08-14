@echo off
rem ============================================================
rem  QwenMesh V2 - START the whole mesh (idempotent, safe to re-run)
rem  Add flags after the shortcut if needed:
rem    "Start QwenMesh.bat" --restart     full restart
rem    "Start QwenMesh.bat" --clean       also kill orphans
rem    "Start QwenMesh.bat" --only C,G    subset
rem ============================================================
title QwenMesh V2 - Start
chcp 65001 >nul
cd /d "C:\Users\RAJEEV KUMAR\QwenMeshV2"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv\Scripts\python.exe not found.
    echo Create it with:  python -m venv .venv
    pause
    exit /b 1
)

".venv\Scripts\python.exe" start_mesh.py %*
set RC=%ERRORLEVEL%

echo.
echo ---------------------------------------------------------------
if %RC%==0 (
    echo Mesh startup: SUCCESS
) else (
    echo Mesh startup: finished with warnings/errors ^(exit code %RC%^)
)
echo ---------------------------------------------------------------
pause
exit /b %RC%
