# Step 2 verification: CDP check for C (9224), B (9223), D (9225)
$ports = @(9224, 9223, 9225)
foreach ($port in $ports) {
  $ok = $false
  for ($i = 0; $i -lt 25; $i++) {
    try {
      $v = Invoke-RestMethod "http://127.0.0.1:$port/json/version" -TimeoutSec 3
      Write-Host ("PORT {0} OK  browser={1}" -f $port, $v.Browser)
      $targets = Invoke-RestMethod "http://127.0.0.1:$port/json" -TimeoutSec 5
      $chat = @($targets | Where-Object { $_.url -match 'chat\.qwen\.ai' })
      $page = @($targets | Where-Object { $_.type -eq 'page' })
      Write-Host ("   targets: pages={0} chat.qwen.ai={1}" -f $page.Count, $chat.Count)
      foreach ($c in $chat) { Write-Host ("   chat target: {0}" -f $c.url.Substring(0, [Math]::Min(80, $c.url.Length))) }
      $ok = $true
      break
    } catch { Start-Sleep -Seconds 2 }
  }
  if (-not $ok) { Write-Host ("PORT {0} FAILED - no CDP response after 50s" -f $port) }
}
Write-Host ""
Write-Host "=== Main Qwen processes (non-child) ==="
Get-CimInstance Win32_Process -Filter "Name='Qwen.exe'" |
  Where-Object { $_.CommandLine -notmatch '--type=' } |
  ForEach-Object {
    $ud = if ($_.CommandLine -match '--user-data-dir="?([^"\s]+)') { $Matches[1] } else { '(default)' }
    $pt = if ($_.CommandLine -match '--remote-debugging-port=(\d+)') { $Matches[1] } else { '-' }
    Write-Host ("PID={0,-6} port={1,-5} profile={2}" -f $_.ProcessId, $pt, $ud)
  }
