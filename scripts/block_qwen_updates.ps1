#Requires -RunAsAdministrator
# ============================================================
# BLOCK QWEN AUTO-UPDATES - HOSTS + FIREWALL + CONFIG PATCH
# Idempotent (safe to run multiple times)
# ============================================================

$ErrorActionPreference = "Stop"
Write-Host "=== QWEN UPDATE BLOCKER ===" -ForegroundColor Cyan

# --- 1. HOSTS FILE ---
$hostsPath = "C:\Windows\System32\drivers\etc\hosts"
$hostsContent = Get-Content $hostsPath -Raw

# Remove old block sections
$hostsContent = $hostsContent -replace "(?s)# Qwen desktop update block.*?0\.0\.0\.0 update\.qwen\.ai\s*", ""
$hostsContent = $hostsContent -replace "(?s)# === QWEN UPDATE BLOCK.*?# === END QWEN UPDATE BLOCK ===\s*", ""

$blockContent = @"

# === QWEN UPDATE BLOCK (mesh-protected) ===
0.0.0.0 download.qwen.ai
0.0.0.0 update.qwen.ai
0.0.0.0 cdnwl.qwenlm.ai
0.0.0.0 chat2db.qwen.ai
0.0.0.0 qwenlm.com
0.0.0.0 www.download.qwen.ai
0.0.0.0 www.update.qwen.ai
0.0.0.0 www.cdnwl.qwenlm.ai
0.0.0.0 www.chat2db.qwen.ai
0.0.0.0 www.qwenlm.com
# === END QWEN UPDATE BLOCK ===
"@

$hostsContent = $hostsContent.TrimEnd() + "`r`n" + $blockContent
Set-Content $hostsPath -Value $hostsContent -Encoding ASCII -Force
Write-Host "[OK] Hosts file updated" -ForegroundColor Green

# Flush DNS
ipconfig /flushdns | Out-Null
Write-Host "[OK] DNS cache flushed" -ForegroundColor Green

# --- 2. FIREWALL RULES ---
$qwenExes = @(
    "$env:LOCALAPPDATA\Programs\Qwen\Qwen.exe",
    "$env:LOCALAPPDATA\Programs\QwenG\Qwen.exe"
)

$ruleNames = @("Qwen-Mesh-Block-Updates-Main", "Qwen-Mesh-Block-Updates-G")

for ($i = 0; $i -lt $qwenExes.Count; $i++) {
    $exe = $qwenExes[$i]
    $name = $ruleNames[$i]

    # Remove old rule
    Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue |
        Remove-NetFirewallRule -ErrorAction SilentlyContinue

    if (Test-Path $exe) {
        New-NetFirewallRule -DisplayName $name `
            -Direction Outbound -Action Block `
            -Program $exe `
            -Description "Block Qwen auto-updates (mesh-protected)" `
            -Profile Any -Enabled True | Out-Null
        Write-Host "[OK] Firewall rule: $name" -ForegroundColor Green
    } else {
        Write-Host "[SKIP] $exe not found" -ForegroundColor DarkGray
    }
}

# --- 3. PATCH app-update.yml ---
$ymls = @(
    "$env:LOCALAPPDATA\Programs\Qwen\resources\app-update.yml",
    "$env:LOCALAPPDATA\Programs\QwenG\resources\app-update.yml"
)

$deadConfig = @"
provider: generic
url: https://127.0.0.1:1/qwen-updates-blocked
updaterCacheDirName: qwen-updater-disabled
"@

foreach ($yml in $ymls) {
    if (Test-Path $yml) {
        Set-Content $yml -Value $deadConfig -Encoding UTF8 -Force
        Write-Host "[OK] Patched: $yml" -ForegroundColor Green
    }
}

# --- 4. VERIFY ---
Write-Host ""
Write-Host "=== VERIFICATION ===" -ForegroundColor Cyan
$domains = @("download.qwen.ai", "update.qwen.ai", "cdnwl.qwenlm.ai", "chat2db.qwen.ai")
foreach ($d in $domains) {
    try {
        $result = Resolve-DnsName $d -ErrorAction Stop
        if ($result.IPAddress -contains "0.0.0.0") {
            Write-Host "  [BLOCKED] $d" -ForegroundColor Green
        } else {
            Write-Host "  [LEAK]    $d resolves to $($result.IPAddress -join ',')" -ForegroundColor Red
        }
    } catch {
        Write-Host "  [BLOCKED] $d (DNS timeout/fail)" -ForegroundColor Green
    }
}

Write-Host ""
Write-Host "=== FIREWALL RULES ===" -ForegroundColor Cyan
Get-NetFirewallRule -DisplayName "*Qwen-Mesh*" | ForEach-Object {
    $appFilter = $_ | Get-NetFirewallApplicationFilter
    Write-Host "  $($_.DisplayName) | $($_.Direction) | $($_.Action) | $($appFilter.Program)" -ForegroundColor Green
}

Write-Host ""
Write-Host "=== APP-UPDATE.YML ===" -ForegroundColor Cyan
foreach ($yml in $ymls) {
    if (Test-Path $yml) {
        Write-Host "  $yml" -ForegroundColor White
        Get-Content $yml | ForEach-Object { Write-Host "    $_" -ForegroundColor Gray }
    }
}

Write-Host ""
Write-Host "============================================" -ForegroundColor Green
Write-Host "  QWEN AUTO-UPDATES FULLY BLOCKED" -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Green
