# verify_shortcuts.ps1 - read back the created desktop shortcuts
$ws = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath("Desktop")
Get-ChildItem (Join-Path $desktop "*.lnk") | Where-Object { $_.Name -like "*QwenMesh*" } | ForEach-Object {
    $s = $ws.CreateShortcut($_.FullName)
    $exists = Test-Path $s.TargetPath
    Write-Host ("[{0}] {1}" -f ($(if ($exists) {"OK"} else {"MISSING TARGET"})), $_.Name)
    Write-Host ("    target:   " + $s.TargetPath)
    Write-Host ("    workdir:  " + $s.WorkingDirectory)
    Write-Host ("    icon:     " + $s.IconLocation)
}
