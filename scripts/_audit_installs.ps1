$base = "C:\Users\RAJEEV KUMAR\AppData\Local\Programs"
$installs = @("Qwen","QwenB","QwenC","QwenD","QwenF","QwenG")
foreach ($i in $installs) {
    $dir  = Join-Path $base $i
    $exe  = Join-Path $dir "Qwen.exe"
    $asar = Join-Path $dir "resources\app.asar"
    $bak  = Join-Path $dir "resources\app.asar.bak"
    $upd  = Join-Path $dir "resources\app-update.yml"
    $exeSize = if (Test-Path $exe) { (Get-Item $exe).Length } else { 0 }
    $asarSize = if (Test-Path $asar) { (Get-Item $asar).Length } else { -1 }
    $bakSize  = if (Test-Path $bak) { (Get-Item $bak).Length } else { -1 }
    $exeVer = if (Test-Path $exe) { (Get-Item $exe).VersionInfo.ProductVersion } else { "?" }
    Write-Host ("{0,-7} exe={1} v={2} asar={3} bak={4} updateYml={5}" -f $i, $exeSize, $exeVer, $asarSize, $bakSize, (Test-Path $upd))
}
