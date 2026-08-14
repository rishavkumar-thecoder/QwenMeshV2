$profiles = @("QwenAgentA","QwenAgentB","QwenAgentC","QwenAgentD","QwenAgentF","QwenAgentG")
$home = "C:\Users\RAJEEV KUMAR"
foreach ($p in $profiles) {
    $cookies = Join-Path $home "$p\Network\Cookies"
    $settings = Join-Path $home "$p\settings.json"
    $csize = if (Test-Path $cookies) { (Get-Item $cookies).Length } else { -1 }
    $mcp = $false; $bus = $false
    if (Test-Path $settings) {
        $j = Get-Content $settings -Raw | ConvertFrom-Json -ErrorAction SilentlyContinue
        if ($j.mcp_config) {
            $mcp = $true
            $names = ($j.mcp_config.PSObject.Properties.Name) -join ","
            $bus = $names -match "MESH BUS"
        } else { $names = "(none)" }
    } else { $names = "(no settings.json)" }
    Write-Host ("{0,-12} cookies={1,-8} mcp={2,-6} servers=[{3}]" -f $p, $csize, $mcp, $names)
}
