# Kill all Python processes older than 2 minutes (except Desktop Commander)
Write-Host "Looking for stale Python processes..." -ForegroundColor Cyan

$cutoff = (Get-Date).AddMinutes(-2)
$killed = 0

Get-Process -Name python -ErrorAction SilentlyContinue | ForEach-Object {
    $wmi = Get-CimInstance Win32_Process -Filter "ProcessId=$($_.Id)" -ErrorAction SilentlyContinue
    $cmd = $wmi.CommandLine
    $startTime = $_.StartTime
    
    # Skip Desktop Commander MCP server (usually has "desktop_commander" in cmdline)
    if ($cmd -match 'desktop_commander') {
        Write-Host "  SKIP PID=$($_.Id) (Desktop Commander MCP)" -ForegroundColor Green
        return
    }
    
    # Kill if older than 2 minutes
    if ($startTime -lt $cutoff) {
        Write-Host "  KILL PID=$($_.Id) (started $($startTime.ToString('HH:mm:ss')), cmd: $($cmd.Substring(0, [Math]::Min(80, $cmd.Length)))...)" -ForegroundColor Red
        Stop-Process -Id $_.Id -Force
        $killed++
    } else {
        Write-Host "  KEEP PID=$($_.Id) (recent, started $($startTime.ToString('HH:mm:ss')))" -ForegroundColor Yellow
    }
}

Write-Host "`nKilled $killed processes" -ForegroundColor Cyan

# Also delete any .db-wal and .db-shm files that might be locked
$dbPath = "C:\Users\RAJEEV KUMAR\QwenMeshV2\data\mesh_bus.db"
foreach ($ext in @("-wal", "-shm")) {
    $file = $dbPath + $ext
    if (Test-Path $file) {
        Write-Host "Removing lock file: $file" -ForegroundColor Yellow
        Remove-Item $file -Force -ErrorAction SilentlyContinue
    }
}
