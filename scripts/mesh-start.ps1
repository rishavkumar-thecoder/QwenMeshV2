# mesh-start.ps1 — Launch the full Qwen Mesh v2 stack
#
# Phase 7: Headless Worker Implementation
#
# - Agent C (leader) starts with visible GUI
# - All other agents (A, B, D, F, G) start headless (QWEN_HEADLESS=1)
# - Python workers start automatically with --headless flag
#
# Usage:
#   .\scripts\mesh-start.ps1                    # Start all agents
#   .\scripts\mesh-start.ps1 -Workers C,G       # Start only C and G
#   .\scripts\mesh-start.ps1 -GuiAgents C       # Override which agents get GUI
#   .\scripts\mesh-start.ps1 -SkipPython        # Only start Qwen agents
#   .\scripts\mesh-start.ps1 -SkipQwen          # Only start Python workers
#
# Requirements:
#   - agents.csv at ~/AgentBus/agents.csv (or hardcoded fallback for agent G)
#   - QwenMeshV2 virtual environment at .venv

param(
    [string[]]$Workers = @("A","B","C","D","F","G"),
    [string[]]$GuiAgents = @("C"),       # Leader gets GUI; rest headless
    [switch]$SkipPython,
    [switch]$SkipQwen,
    [double]$PollInterval = 2.0
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
    Write-Error "Python not found at $PythonExe — run 'python -m venv .venv' first."
    exit 1
}

Write-Host "╔══════════════════════════════════════════════╗" -ForegroundColor Cyan
Write-Host "║        Qwen Mesh v2 — Starting Stack         ║" -ForegroundColor Cyan
Write-Host "╚══════════════════════════════════════════════╝" -ForegroundColor Cyan
Write-Host ""

$hostProcesses = @()

# ── 1. Start Qwen agents ─────────────────────────────────────────
if (-not $SkipQwen) {
    Write-Host "── Starting Qwen Agents ──" -ForegroundColor Yellow
    foreach ($agent in $Workers) {
        $agentUpper = $agent.ToUpper()
        $isHeadless = $GuiAgents -notcontains $agentUpper
        
        if ($isHeadless) {
            Write-Host "  [$agentUpper] HEADLESS (window hidden, anti-throttling)" -ForegroundColor DarkGray
            & $PythonExe -m qwenmesh.qwen_agent launch --agent-id $agentUpper --headless --wait --timeout 90
        } else {
            Write-Host "  [$agentUpper] GUI (visible leader)" -ForegroundColor Green
            & $PythonExe -m qwenmesh.qwen_agent launch --agent-id $agentUpper --wait --timeout 90
        }
    }
    Write-Host ""
}

# ── 2. Start Python workers ──────────────────────────────────────
if (-not $SkipPython) {
    Write-Host "── Starting Python Workers ──" -ForegroundColor Yellow
    $pw1 = Start-Process -FilePath $PythonExe `
        -ArgumentList "-m", "qwenmesh.python_agent", "--agent-id", "PW1" `
        -WorkingDirectory $ProjectRoot `
        -WindowStyle Hidden -PassThru
    Write-Host "  [PW1] started (PID $($pw1.Id))" -ForegroundColor DarkGray
    
    $pw2 = Start-Process -FilePath $PythonExe `
        -ArgumentList "-m", "qwenmesh.python_agent", "--agent-id", "PW2" `
        -WorkingDirectory $ProjectRoot `
        -WindowStyle Hidden -PassThru
    Write-Host "  [PW2] started (PID $($pw2.Id))" -ForegroundColor DarkGray
    Write-Host ""
}

# ── 3. Start Qwen worker bridges (one terminal each) ─────────────
Write-Host "── Starting Qwen Worker Bridges ──" -ForegroundColor Yellow
foreach ($agent in $Workers) {
    $agentUpper = $agent.ToUpper()
    $isHeadless = $GuiAgents -notcontains $agentUpper
    
    $headlessFlag = if ($isHeadless) { "--headless" } else { "" }
    
    $proc = Start-Process -FilePath $PythonExe `
        -ArgumentList "-m", "qwenmesh.qwen_agent", "worker", "--agent-id", $agentUpper, "--poll", $PollInterval, $headlessFlag `
        -WorkingDirectory $ProjectRoot `
        -WindowStyle Hidden -PassThru
    
    $mode = if ($isHeadless) { "HEADLESS" } else { "GUI" }
    Write-Host "  [$agentUpper worker bridge] started (PID $($proc.Id), $mode)" -ForegroundColor DarkGray
    $hostProcesses += $proc
}

# ── 4. Start Monitor ─────────────────────────────────────────────
Write-Host ""
Write-Host "── Starting Monitor ──" -ForegroundColor Yellow
$mon = Start-Process -FilePath $PythonExe `
    -ArgumentList "-m", "qwenmesh.monitor", "--interval", "15" `
    -WorkingDirectory $ProjectRoot `
    -WindowStyle Hidden -PassThru
Write-Host "  [Monitor] started (PID $($mon.Id))" -ForegroundColor DarkGray

Write-Host ""
Write-Host "╔══════════════════════════════════════════════╗" -ForegroundColor Green
Write-Host "║  Mesh running! GUI leader: $($GuiAgents -join ', ')               ║" -ForegroundColor Green
Write-Host "║  Headless workers: $(($Workers | Where-Object { $GuiAgents -notcontains $_.ToUpper() }) -join ', ')  ║" -ForegroundColor Green
Write-Host "╚══════════════════════════════════════════════╝" -ForegroundColor Green
