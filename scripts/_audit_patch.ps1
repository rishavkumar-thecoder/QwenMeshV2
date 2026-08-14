$base = "C:\Users\RAJEEV KUMAR\AppData\Local\Programs"
$installs = @("Qwen","QwenB","QwenC","QwenD","QwenF","QwenG")
foreach ($i in $installs) {
    $asar = Join-Path $base "$i\resources\app.asar"
    $bytes = [System.IO.File]::ReadAllBytes($asar)
    $text = [System.Text.Encoding]::ASCII.GetString($bytes)
    $headless = $text.Contains("QWEN_HEADLESS")
    $yml = Get-Content (Join-Path $base "$i\resources\app-update.yml") -Raw -ErrorAction SilentlyContinue
    Write-Host ("{0,-6} headless_patch={1} | updateYml={2}" -f $i, $headless, ($yml -replace "`r?`n"," "))
}
