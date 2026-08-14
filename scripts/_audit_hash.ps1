$base = "C:\Users\RAJEEV KUMAR\AppData\Local\Programs"
$installs = @("Qwen","QwenB","QwenC","QwenD","QwenF","QwenG")
foreach ($i in $installs) {
    $asar = Join-Path $base "$i\resources\app.asar"
    $bak  = Join-Path $base "$i\resources\app.asar.bak"
    $h1 = (Get-FileHash $asar -Algorithm SHA256).Hash.Substring(0,12)
    $h2 = (Get-FileHash $bak -Algorithm SHA256).Hash.Substring(0,12)
    $identical = ($h1 -eq $h2)
    # case-insensitive search for headless strings in current asar
    $bytes = [System.IO.File]::ReadAllBytes($asar)
    $text = [System.Text.Encoding]::ASCII.GetString($bytes)
    $hasHl = $text.ToLower().Contains("headless")
    $hasUpdBlock = $text.Contains("updates-blocked")
    Write-Host ("{0,-6} asar={1} bak={2} same={3} has_headless_str={4}" -f $i, $h1, $h2, $identical, $hasHl)
}
