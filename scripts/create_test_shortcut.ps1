# create_test_shortcut.ps1 - one-click shortcut for testing only A,B,C
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Ws = New-Object -ComObject WScript.Shell
$Desktop = [Environment]::GetFolderPath("Desktop")

Write-Host "Creating 'Test 3 Agents (A,B,C)' shortcut on Desktop ..." -ForegroundColor Cyan

$lnkPath = Join-Path $Desktop "Test 3 Agents (A,B,C).lnk"
$s = $Ws.CreateShortcut($lnkPath)
$s.TargetPath = Join-Path $Root "Start QwenMesh.bat"
$s.Arguments = '--only "A,B,C"'
$s.WorkingDirectory = $Root
$s.IconLocation = "$env:SystemRoot\System32\shell32.dll,137"
$s.Description = "Start only agents A, B, and C (C as leader GUI) for testing"
$s.WindowStyle = 1
$s.Save()

Write-Host "  created: $lnkPath" -ForegroundColor Green
Write-Host ""
Write-Host "Done. Double-click 'Test 3 Agents (A,B,C)' on your Desktop." -ForegroundColor Green
