# inspect_python.ps1 - show every python/powershell process with its cmdline
Get-CimInstance Win32_Process |
    Where-Object { $_.Name -match '^(python|powershell)\.exe$' } |
    Select-Object ProcessId, ParentProcessId, Name,
        @{n='Age(s)';e={[int]((Get-Date) - $_.CreationDate).TotalSeconds}},
        CommandLine |
    Sort-Object ProcessId |
    Format-Table -Wrap -AutoSize |
    Out-String -Width 200 | Write-Host
