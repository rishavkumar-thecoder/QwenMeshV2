Get-CimInstance Win32_Process -Filter "Name='Qwen.exe'" |
    Where-Object { $_.CommandLine -notmatch '--type=' } |
    ForEach-Object { Write-Host ("MAIN PID={0}" -f $_.ProcessId); Write-Host $_.CommandLine }
