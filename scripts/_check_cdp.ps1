$ports = @(9223, 9224, 9225)
foreach ($p in $ports) {
    try {
        $r = Invoke-RestMethod -Uri "http://localhost:$p/json/version" -TimeoutSec 5
        Write-Output "Port $p : OK - $($r.Browser)"
    } catch {
        Write-Output "Port $p : ERROR - $($_.Exception.Message)"
    }
}
