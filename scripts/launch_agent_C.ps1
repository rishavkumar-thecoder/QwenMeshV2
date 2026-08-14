# Step 1: Launch Agent C (LEADER) — visible GUI, CDP on 9224
$exe        = "C:\Users\RAJEEV KUMAR\AppData\Local\Programs\QwenC\Qwen.exe"
$profileDir = "C:\Users\RAJEEV KUMAR\QwenAgentC"
$port       = 9224

# --- Pre-checks ---
if (-not (Test-Path $exe)) { Write-Host "FAIL: QwenC exe missing"; exit 1 }
$inUse = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
if ($inUse) { Write-Host "FAIL: port $port already in use (PID $($inUse.OwningProcess | Select-Object -First 1))"; exit 1 }
Write-Host "PRECHECK OK: exe present, port $port free"

# --- Launch (leader stays VISIBLE) ---
Start-Process -FilePath $exe -ArgumentList "--user-data-dir=`"$profileDir`"", "--remote-debugging-port=$port"
Write-Host "LAUNCHED QwenC -> profile QwenAgentC, CDP port $port"

# --- Wait for CDP (up to 60s) ---
$ok = $false
for ($i = 1; $i -le 30; $i++) {
    Start-Sleep -Seconds 2
    try {
        $ver = Invoke-RestMethod -Uri "http://127.0.0.1:$port/json/version" -TimeoutSec 3 -ErrorAction Stop
        Write-Host "CDP ONLINE after ~$($i*2)s  |  browser: $($ver.Browser)"
        $ok = $true
        break
    } catch { }
}
if (-not $ok) { Write-Host "FAIL: CDP did not come up within 60s"; exit 2 }

# --- Give the app a moment, then list targets ---
Start-Sleep -Seconds 5
try {
    $targets = Invoke-RestMethod -Uri "http://127.0.0.1:$port/json" -TimeoutSec 5
    Write-Host "TARGETS ($($targets.Count)):"
    foreach ($t in $targets) {
        $url = if ($t.url.Length -gt 90) { $t.url.Substring(0,90) + "..." } else { $t.url }
        Write-Host ("  [{0,-7}] {1}" -f $t.type, $url)
    }
    $chat = $targets | Where-Object { $_.url -match 'chat\.qwen\.ai' -and $_.type -eq 'page' }
    if ($chat) { Write-Host "CHAT TARGET FOUND: $($chat.id)" } else { Write-Host "CHAT TARGET: not loaded yet" }
} catch {
    Write-Host "WARN: target list failed: $_"
}
Write-Host "STEP1 DONE"
