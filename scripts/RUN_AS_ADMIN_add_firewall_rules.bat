@echo off
:: Right-click this file and select "Run as administrator"
:: This will add firewall rules to block updates for Qwen agents B, C, D, F

echo.
echo ============================================
echo  ADDING FIREWALL RULES FOR AGENTS B/C/D/F
echo ============================================
echo.

powershell -ExecutionPolicy Bypass -File "%~dp0block_qwen_updates_agents_bcdf.ps1"

echo.
echo Press any key to exit...
pause >nul
