Get-CimInstance Win32_Process -Filter "Name='Qwen.exe'" |
    Where-Object { $_.CommandLine -match 'remote-debugging-port|user-data-dir' } |
    ForEach-Object {
        $exe = $_.ExecutablePath
        $ud = if ($_.CommandLine -match '--user-data-dir="?([^"\s]+)') { $Matches[1] } else { '(default)' }
        $port = if ($_.CommandLine -match '--remote-debugging-port=(\d+)') { $Matches[1] } else { '-' }
        Write-Host ("PID={0,-6} port={1,-6} exe={2} profile={3}" -f $_.ProcessId, $port, $exe, $ud)
    }
$count = (Get-CimInstance Win32_Process -Filter "Name='Qwen.exe'" | Measure-Object).Count
Write-Host "Total Qwen.exe processes (incl. children): $count"
