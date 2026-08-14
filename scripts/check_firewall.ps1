$rules = Get-NetFirewallRule -DisplayName "*Qwen-Mesh*" -ErrorAction SilentlyContinue
if (-not $rules) {
    Write-Host "NO QWEN FIREWALL RULES FOUND"
    exit
}
foreach ($rule in $rules) {
    $af = $rule | Get-NetFirewallApplicationFilter
    Write-Host "$($rule.DisplayName) | Direction: $($rule.Direction) | Action: $($rule.Action) | Program: $($af.Program)"
}
