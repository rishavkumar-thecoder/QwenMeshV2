<#
.SYNOPSIS
    Manage MCP auto-approve loops for QwenMesh V2 agents.

.DESCRIPTION
    Starts or stops Node.js approve loops that automatically click
    "Allow in this chat" buttons in Qwen Desktop agents.

.PARAMETER Start
    Start approve loops for all active mesh agents.

.PARAMETER Stop
    Stop all running approve loops.

.PARAMETER Status
    Show status of approve loops.

.EXAMPLE
    .\manage_approve_loops.ps1 -Start
    .\manage_approve_loops.ps1 -Stop
    .\manage_approve_loops.ps1 -Status
#>

param(
    [switch]$Start,
    [switch]$Stop,
    [switch]$Status
)

$ErrorActionPreference = "Stop"
$meshRoot = Split-Path -Parent $PSScriptRoot
$stateFile = Join-Path $meshRoot "data\mesh_state.json"
$approveScript = Join-Path $PSScriptRoot "approve_loop.mjs"

function Get-MeshState {
    if (-not (Test-Path $stateFile)) {
        return @{}
    }
    return Get-Content $stateFile -Raw | ConvertFrom-Json
}

function Get-ActivePorts {
    $state = Get-MeshState
    $ports = @()
    
    if ($state.PSObject.Properties.Name -contains "components") {
        foreach ($comp in $state.components.PSObject.Properties) {
            $component = $comp.Value
            if ($component.PSObject.Properties.Name -contains "cdp_port") {
                $ports += $component.cdp_port
            }
        }
    }
    
    return $ports | Sort-Object -Unique
}

function Start-ApproveLoops {
    Write-Host "Starting MCP auto-approve loops..." -ForegroundColor Cyan
    
    $ports = Get-ActivePorts
    if ($ports.Count -eq 0) {
        Write-Host "No active mesh agents found. Start the mesh first." -ForegroundColor Yellow
        return
    }
    
    Write-Host "Found $($ports.Count) active agent(s): $($ports -join ', ')" -ForegroundColor Green
    
    # Kill existing approve loops
    Get-Process node -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match 'approve_loop\.mjs' } |
        Stop-Process -Force -ErrorAction SilentlyContinue
    
    Start-Sleep 2
    
    # Start new loops
    $started = 0
    foreach ($port in $ports) {
        try {
            Start-Process -FilePath "node" `
                -ArgumentList "`"$approveScript`"", $port `
                -WindowStyle Hidden
            
            $started++
            Write-Host "  [OK] Started approve loop for port $port" -ForegroundColor Green
        } catch {
            Write-Host "  [FAIL] Could not start approve loop for port $port" -ForegroundColor Red
        }
    }
    
    Write-Host "`nStarted $started of $($ports.Count) approve loops." -ForegroundColor Cyan
}

function Stop-ApproveLoops {
    Write-Host "Stopping MCP auto-approve loops..." -ForegroundColor Cyan
    
    $loops = Get-Process node -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match 'approve_loop\.mjs' }
    
    if ($loops.Count -eq 0) {
        Write-Host "No approve loops running." -ForegroundColor Yellow
        return
    }
    
    Write-Host "Found $($loops.Count) approve loop(s), stopping..." -ForegroundColor Yellow
    
    $loops | Stop-Process -Force
    
    Write-Host "All approve loops stopped." -ForegroundColor Green
}

function Show-Status {
    Write-Host "MCP Auto-Approve Status" -ForegroundColor Cyan
    Write-Host "======================`n"
    
    $loops = Get-Process node -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match 'approve_loop\.mjs' }
    
    if ($loops.Count -eq 0) {
        Write-Host "No approve loops running." -ForegroundColor Yellow
    } else {
        Write-Host "Running approve loops:" -ForegroundColor Green
        foreach ($loop in $loops) {
            $portMatch = $loop.CommandLine -match 'approve_loop\.mjs\s+(\d+)'
            $port = if ($portMatch) { $matches[1] } else { "?" }
            Write-Host "  - Port $port (PID: $($loop.Id))" -ForegroundColor White
        }
    }
    
    Write-Host "`nActive mesh agents:" -ForegroundColor Cyan
    $ports = Get-ActivePorts
    if ($ports.Count -eq 0) {
        Write-Host "  (none)" -ForegroundColor Yellow
    } else {
        foreach ($port in $ports) {
            Write-Host "  - Port $port" -ForegroundColor White
        }
    }
}

# Main
if ($Start) {
    Start-ApproveLoops
} elseif ($Stop) {
    Stop-ApproveLoops
} elseif ($Status) {
    Show-Status
} else {
    Write-Host "Usage:" -ForegroundColor Cyan
    Write-Host "  .\manage_approve_loops.ps1 -Start   # Start approve loops"
    Write-Host "  .\manage_approve_loops.ps1 -Stop    # Stop approve loops"
    Write-Host "  .\manage_approve_loops.ps1 -Status  # Show status"
}
