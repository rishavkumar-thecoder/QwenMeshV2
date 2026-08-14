Get-NetFirewallRule | Where-Object { $_.DisplayName -like '*Mesh*' -or $_.DisplayName -like '*Qwen*' } |
    Select-Object DisplayName, Direction, Action, Enabled |
    Format-Table -AutoSize
