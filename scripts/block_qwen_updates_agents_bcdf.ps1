#Requires -RunAsAdministrator
# Add firewall rules for Qwen agents B, C, D, F
# Run this as Administrator to block outbound updates for mesh agents

$ErrorActionPreference = "Stop"
Write-Host "=== ADDING FIREWALL RULES FOR AGENTS B/C/D/F ===" -ForegroundColor Cyan

$qwenExes = @(
    "$env:LOCALAPPDATA\Programs\QwenB\Qwen.exe",
    "$env:LOCALAPPDATA\Programs\QwenC\Qwen.exe",
    "$env:LOCALAPPDATA\Programs\QwenD\Qwen.exe",
    "$env:LOCALAPPDATA\Programs\QwenF\Qwen.exe"
)

$ruleNames = @(
    "Qwen-Mesh-Block-Updates-B",
    "Qwen-Mesh-Block-Updates-C",
    "Qwen-Mesh-Block-Updates-D",
    "Qwen-Mesh-Block-Updates-F"
)

for ($i = 0; $i -lt $qwenExes.Count; $i++) {
    $exe = $qwenExes[$i]
    $name = $ruleNames[$i]

    # Remove old rule if exists
    Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue |
        Remove-NetFirewallRule -ErrorAction SilentlyContinue

    if (Test-Path $exe) {
        New-NetFirewallRule -DisplayName $name `
            -Direction Outbound -Action Block `
            -Program $exe `
            -Description "Block Qwen auto-updates (mesh-protected agent $($name.Split('-')[-1])" `
            -Profile Any -Enabled True | Out-Null
        Write-Host "[OK] Firewall rule: $name" -ForegroundColor Green
    } else {
        Write-Host "[SKIP] $exe not found" -ForegroundColor DarkGray
    }
}

Write-Host ""
Write-Host "=== VERIFICATION ===" -ForegroundColor Cyan
Get-NetFirewallRule -DisplayName "*Qwen-Mesh*" | ForEach-Object {
    $appFilter = $_ | Get-NetFirewallApplicationFilter
    Write-Host "  $($_.DisplayName) | $($_.Direction) | $($_.Action) | $($appFilter.Program)" -ForegroundColor Green
}

Write-Host ""
Write-Host "============================================" -ForegroundColor Green
Write-Host "  FIREWALL RULES ADDED FOR B/C/D/F" -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Green
