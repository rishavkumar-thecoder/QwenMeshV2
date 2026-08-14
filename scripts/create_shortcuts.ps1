# create_shortcuts.ps1 - create Desktop shortcuts for QwenMesh V2
# Run:  powershell -ExecutionPolicy Bypass -File scripts\create_shortcuts.ps1
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Ws = New-Object -ComObject WScript.Shell
$Desktop = [Environment]::GetFolderPath("Desktop")

function New-MeshShortcut {
    param([string]$Name, [string]$Target, [string]$Icon, [string]$Desc)
    $lnkPath = Join-Path $Desktop $Name
    $s = $Ws.CreateShortcut($lnkPath)
    $s.TargetPath = $Target
    $s.WorkingDirectory = $Root
    $s.IconLocation = $Icon
    $s.Description = $Desc
    $s.WindowStyle = 1   # normal window
    $s.Save()
    Write-Host "  created: $lnkPath" -ForegroundColor Green
}

Write-Host "Creating QwenMesh V2 desktop shortcuts ..." -ForegroundColor Cyan
Write-Host "  project root: $Root"
Write-Host "  desktop:      $Desktop"
Write-Host ""

New-MeshShortcut "Start QwenMesh.lnk" `
    (Join-Path $Root "Start QwenMesh.bat") `
    "$env:SystemRoot\System32\shell32.dll,137" `
    "Start the QwenMesh V2 agent mesh (idempotent - safe to re-run)"

New-MeshShortcut "Stop QwenMesh.lnk" `
    (Join-Path $Root "Stop QwenMesh.bat") `
    "$env:SystemRoot\System32\shell32.dll,131" `
    "Stop the QwenMesh V2 agent mesh cleanly"

New-MeshShortcut "QwenMesh Status.lnk" `
    (Join-Path $Root "Status QwenMesh.bat") `
    "$env:SystemRoot\System32\shell32.dll,23" `
    "QwenMesh V2 health report (read-only)"

Write-Host ""
Write-Host "Done. Three shortcuts are now on your Desktop." -ForegroundColor Green
