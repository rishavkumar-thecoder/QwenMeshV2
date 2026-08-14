Write-Host "=== [1] agents.csv registry ==="
Get-Content "C:\Users\RAJEEV KUMAR\AgentBus\agents.csv"

Write-Host ""
Write-Host "=== [2] Filesystem: exe + profile + cookies + update-block for A,B,C,D ==="
$agents = @(
    @{n="A";p=9222},
    @{n="B";p=9223},
    @{n="C";p=9224},
    @{n="D";p=9225}
)
foreach ($a in $agents) {
    $n = $a.n
    $exe = "C:\Users\RAJEEV KUMAR\AppData\Local\Programs\Qwen$n\Qwen.exe"
    $prof = "C:\Users\RAJEEV KUMAR\QwenAgent$n"
    $ck = "$prof\Network\Cookies"
    $upd = "C:\Users\RAJEEV KUMAR\AppData\Local\Programs\Qwen$n\resources\app-update.yml"

    $exeOk = Test-Path $exe
    $profOk = Test-Path $prof
    $ckSize = if (Test-Path $ck) { (Get-Item $ck).Length } else { -1 }
    $blocked = $false
    if (Test-Path $upd) {
        $txt = Get-Content $upd -Raw
        $blocked = $txt -match '127\.0\.0\.1'
    }
    Write-Host ("Agent {0} port={1} exe={2} profile={3} cookies={4}B update_blocked={5}" -f $n, $a.p, $exeOk, $profOk, $ckSize, $blocked)
}

Write-Host ""
Write-Host "=== [3] Port availability 9222-9227 ==="
foreach ($p in 9222..9227) {
    $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
    if ($c) {
        Write-Host ("Port {0}: IN USE (PID {1})" -f $p, ($c.OwningProcess -join ","))
    } else {
        Write-Host ("Port {0}: FREE" -f $p)
    }
}

Write-Host ""
Write-Host "=== [4] Currently running Qwen.exe mains (non-renderer) ==="
$mains = Get-CimInstance Win32_Process -Filter "Name='Qwen.exe'" | Where-Object { $_.CommandLine -notmatch '--type=' }
if ($mains) {
    foreach ($m in $mains) {
        Write-Host ("PID={0} CMD={1}" -f $m.ProcessId, $m.CommandLine)
    }
} else {
    Write-Host "(none)"
}
