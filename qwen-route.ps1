<#
.SYNOPSIS
    Redirect qwen:// deep links to a specific Qwen agent instance.

.DESCRIPTION
    Part of QwenMesh V2.  Modifies the Windows registry key
    HKCU:\Software\Classes\qwen\shell\open\command to point the qwen://
    protocol at a chosen Qwen executable + user-data-dir.

    Used during initial agent login:
      1. Stop the mesh
      2. Run qwen-route.ps1 -Target <letter> to pick which agent should
         receive the next "Launch Qwen" click from the browser.
      3. Click the login link in the browser.
      4. Close the agent window.
      5. Restore the default with qwen-route.ps1 -Restore (or -Target A).
      6. Restart the mesh.

    Reads its agent table from ~/AgentBus/agents.csv (the single source
    of truth shared with the rest of the mesh tooling).

.PARAMETER Target
    Agent name to route to (A, B, C, D, F, G).
    Use Z for the BASE Qwen install (not an agent, just the default Qwen).
    Also accepts the special values: SHOW, RESTORE, LIST.

.PARAMETER Show
    Show the current qwen:// handler without changing it.

.PARAMETER Restore
    Restore the qwen:// handler to its original (pre-mesh) value.

.PARAMETER List
    List all registered agents with their exe/profile status.

.EXAMPLE
    .\qwen-route.ps1 -Target B       # Route qwen:// to agent B
    .\qwen-route.ps1 -Target Z       # Route qwen:// to BASE Qwen (default install)
    .\qwen-route.ps1 -Show           # Show current handler
    .\qwen-route.ps1 -Restore        # Restore original handler
    .\qwen-route.ps1 -List           # List all agents
    .\qwen-route.ps1                 # Show help + list

.NOTES
    Replaces ~/AgentBus/qwen-route.ps1.  Reads the same agents.csv.
    Keeps the same backup file for compatibility.
#>

[CmdletBinding()]
param(
    [string]$Target,
    [switch]$Show,
    [switch]$Restore,
    [switch]$List
)

$ErrorActionPreference = "Stop"

# Windows consoles default to cp1252 - make sure we can print nice unicode
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

# ----------------------------------------------------------------- paths
$User        = $env:USERPROFILE
$ProgRoot    = "$env:LOCALAPPDATA\Programs"
$AgentBus    = Join-Path $User "AgentBus"
$AgentsCsv   = Join-Path $AgentBus "agents.csv"
$BackupFile  = Join-Path $AgentBus "qwen-deeplink-backup.txt"
$RegRoot     = "HKCU:\Software\Classes\qwen"
$RegKey      = "HKCU:\Software\Classes\qwen\shell\open\command"
$DefaultExe  = "$ProgRoot\Qwen\Qwen.exe"
$DefaultCmd  = "`"$DefaultExe`" `"%1`""

# ----------------------------------------------------------------- helpers
function Write-Banner([string]$Title) {
    $w = 52
    Write-Host ""
    Write-Host ("=" * $w) -ForegroundColor Cyan
    Write-Host ("  " + $Title) -ForegroundColor Cyan
    Write-Host ("=" * $w) -ForegroundColor Cyan
    Write-Host ""
}

function Write-Check([string]$Label, [bool]$Ok, [string]$Good, [string]$Bad) {
    $icon = if ($Ok) { "[OK]" } else { "[!!]" }
    $col  = if ($Ok) { "Green" } else { "Red" }
    $text = if ($Ok) { $Good } else { $Bad }
    Write-Host "  $icon " -ForegroundColor $col -NoNewline
    Write-Host "$Label : $text"
}

function Get-CurrentHandler {
    if (-not (Test-Path $RegKey)) { return $null }
    return (Get-ItemProperty -Path $RegKey -ErrorAction SilentlyContinue).'(default)'
}

function Ensure-Backup {
    if (Test-Path $BackupFile) { return }
    $cur = Get-CurrentHandler
    if (-not $cur) {
        $cur = $DefaultCmd
    }
    Set-Content -Path $BackupFile -Value $cur -Encoding UTF8
    Write-Host "  Backed up original handler -> $BackupFile" -ForegroundColor Yellow
}

function Load-Agents {
    if (-not (Test-Path $AgentsCsv)) {
        Write-Host "  ERROR: agents.csv not found at $AgentsCsv" -ForegroundColor Red
        Write-Host "  Run add-agent.ps1 to register your agents first." -ForegroundColor Yellow
        exit 1
    }
    return Import-Csv $AgentsCsv | Where-Object { $_.Name -and $_.Name.Trim() }
}

function Show-Agents {
    $agents = Load-Agents
    Write-Banner "Registered Qwen Agents"
    $header = "{0,-5} {1,-6} {2,-7} {3,-8} {4,-8}" -f "Name","Port","Role","Exe OK","Profile OK"
    Write-Host $header -ForegroundColor Cyan
    Write-Host ("-" * 52) -ForegroundColor DarkGray
    foreach ($a in $agents) {
        $name = $a.Name.Trim().ToUpper()
        $exeOk = Test-Path $a.Exe
        $profOk = Test-Path $a.Profile
        $exeCol = if ($exeOk) { "Green" } else { "Red" }
        $profCol = if ($profOk) { "Green" } else { "Red" }

        Write-Host ("{0,-5} {1,-6} {2,-7} " -f $name, $a.Port, $a.Role) -NoNewline
        Write-Host ("{0,-8}" -f $(if($exeOk){"YES"}else{"NO"})) -ForegroundColor $exeCol -NoNewline
        Write-Host (" {0,-8}" -f $(if($profOk){"YES"}else{"NO"})) -ForegroundColor $profCol
    }
    Write-Host ""
}

function Show-Handler {
    Write-Banner "Current qwen:// Handler"
    $cur = Get-CurrentHandler
    if ($cur) {
        Write-Host "  Registry:" -ForegroundColor Cyan
        Write-Host "    $cur" -ForegroundColor White
        Write-Host ""

        # Identify which agent this belongs to
        $agents = Load-Agents
        $matched = $null
        foreach ($a in $agents) {
            $aExe = $a.Exe.Trim()
            $aProf = $a.Profile.Trim()
            if ($cur -like "*$aExe*" -or $cur -like "*$aProf*") {
                $matched = $a.Name.Trim().ToUpper()
                break
            }
        }
        if ($matched) {
            Write-Host "  -> Points at agent $matched" -ForegroundColor Green
        } elseif ($cur -eq $DefaultCmd -or ($cur -like "*\Qwen\Qwen.exe*" -and $cur -notlike "*--user-data-dir*")) {
            Write-Host "  -> Points at the DEFAULT Qwen install (base, Z)" -ForegroundColor Green
        } else {
            Write-Host "  -> Unknown target" -ForegroundColor Yellow
        }
    } else {
        Write-Host "  (no handler registered)" -ForegroundColor Yellow
    }
    Write-Host ""
    if (Test-Path $BackupFile) {
        $bak = (Get-Content $BackupFile -Raw -Encoding UTF8).Trim()
        Write-Host "  Backup (use -Restore):" -ForegroundColor Cyan
        Write-Host "    $bak" -ForegroundColor DarkGray
    }
    Write-Host ""
}

function Set-Handler([string]$Cmd) {
    # Ensure registry path exists
    if (-not (Test-Path $RegRoot)) {
        New-Item -Path $RegRoot -Force | Out-Null
        New-ItemProperty -Path $RegRoot -Name "URL Protocol" -Value "" -PropertyType String -Force | Out-Null
    }
    if (-not (Test-Path $RegKey)) {
        New-Item -Path $RegKey -Force | Out-Null
    }
    Set-ItemProperty -Path $RegKey -Name "(default)" -Value $Cmd
}

# ----------------------------------------------------------------- resolve
# Let -Target absorb SHOW/RESTORE/LIST so old muscle-memory keeps working.
$action = "HELP"
$targetName = $null

if ($Show)         { $action = "SHOW" }
elseif ($Restore)  { $action = "RESTORE" }
elseif ($List)     { $action = "LIST" }
elseif ($Target) {
    $T = $Target.Trim().ToUpper()
    switch ($T) {
        "SHOW"    { $action = "SHOW" }
        "RESTORE" { $action = "RESTORE" }
        "LIST"    { $action = "LIST" }
        default   { $action = "ROUTE"; $targetName = $T }
    }
}

# ----------------------------------------------------------------- dispatch
switch ($action) {

    "SHOW" {
        Show-Handler
        return
    }

    "LIST" {
        Show-Agents
        Show-Handler
        return
    }

    "RESTORE" {
        Write-Banner "Restoring qwen:// handler"
        Ensure-Backup
        if (Test-Path $BackupFile) {
            $cmd = (Get-Content $BackupFile -Raw -Encoding UTF8).Trim()
        } else {
            $cmd = $DefaultCmd
        }
        Set-Handler $cmd
        Write-Host "  qwen:// now points to:" -ForegroundColor Green
        Write-Host "    $cmd" -ForegroundColor White
        Write-Host ""
        return
    }

    "ROUTE" {
        # Special case: Z = base Qwen install (not an agent in agents.csv)
        if ($targetName -eq "Z") {
            $exe = $DefaultExe  # "$ProgRoot\Qwen\Qwen.exe"

            Write-Banner "Routing qwen:// to BASE Qwen (Z)"

            $exeOk = Test-Path $exe
            Write-Check "Executable" $exeOk $exe "NOT FOUND: $exe"

            if (-not $exeOk) {
                Write-Host ""
                Write-Host "  Cannot route: base Qwen executable not found." -ForegroundColor Red
                Write-Host "  Expected: $exe" -ForegroundColor Yellow
                Write-Host ""
                exit 1
            }

            Ensure-Backup

            # No --user-data-dir for base Qwen - use the default install directly
            $cmd = "`"$exe`" `"%1`""
            Set-Handler $cmd

            Write-Host ""
            Write-Host "  qwen:// now points to:" -ForegroundColor Green
            Write-Host "    $cmd" -ForegroundColor White
            Write-Host ""
            Write-Host "  NEXT: click the login link in your browser." -ForegroundColor Cyan
            Write-Host "        When the Qwen window opens, close it and run:" -ForegroundColor Cyan
            Write-Host "          .\qwen-route.ps1 -Restore" -ForegroundColor White
            Write-Host "        Then restart the mesh." -ForegroundColor Cyan
            Write-Host ""
            return
        }

        # Validate agent exists in agents.csv
        $agents = Load-Agents
        $agent = $agents | Where-Object { $_.Name.Trim().ToUpper() -eq $targetName } | Select-Object -First 1

        if (-not $agent) {
            $valid = ($agents | ForEach-Object { $_.Name.Trim().ToUpper() }) -join ", "
            Write-Banner "ERROR"
            Write-Host "  Unknown agent: $targetName" -ForegroundColor Red
            Write-Host "  Valid agents:   $valid" -ForegroundColor Yellow
            Write-Host ""
            exit 1
        }

        $exe     = $agent.Exe
        $profile = $agent.Profile
        $role    = $agent.Role
        $port    = $agent.Port

        # Validate exe and profile
        Write-Banner "Routing qwen:// to agent $targetName ($role, port $port)"

        $exeOk = Test-Path $exe
        Write-Check "Executable" $exeOk $exe "NOT FOUND: $exe"
        $profOk = Test-Path $profile
        Write-Check "Profile   " $profOk $profile "NOT FOUND: $profile"

        if (-not $exeOk -or -not $profOk) {
            Write-Host ""
            Write-Host "  Cannot route: missing files for agent $targetName." -ForegroundColor Red
            Write-Host "  Run add-agent.ps1 -Name $targetName -Port $port first." -ForegroundColor Yellow
            Write-Host ""
            exit 1
        }

        Ensure-Backup

        $cmd = "`"$exe`" --user-data-dir=`"$profile`" `"%1`""
        Set-Handler $cmd

        Write-Host ""
        Write-Host "  qwen:// now points to:" -ForegroundColor Green
        Write-Host "    $cmd" -ForegroundColor White
        Write-Host ""
        Write-Host "  NEXT: click the login link in your browser." -ForegroundColor Cyan
        Write-Host "        When the Qwen window opens, close it and run:" -ForegroundColor Cyan
        Write-Host "          .\qwen-route.ps1 -Restore" -ForegroundColor White
        Write-Host "        Then restart the mesh." -ForegroundColor Cyan
        Write-Host ""
        return
    }

    default {
        # HELP
        Write-Banner "qwen-route.ps1 - QwenMesh V2"
        Write-Host "  Redirects qwen:// deep links to a specific agent." -ForegroundColor White
        Write-Host ""
        Write-Host "  Usage:" -ForegroundColor Cyan
        Write-Host "    .\qwen-route.ps1 -Target <name>     Route qwen:// to an agent"
        Write-Host "    .\qwen-route.ps1 -Target Z          Route qwen:// to BASE Qwen"
        Write-Host "    .\qwen-route.ps1 -Restore           Restore original handler"
        Write-Host "    .\qwen-route.ps1 -Show              Show current handler"
        Write-Host "    .\qwen-route.ps1 -List              List all agents"
        Write-Host ""
        Write-Host "  Examples:" -ForegroundColor Cyan
        Write-Host "    .\qwen-route.ps1 -Target B"
        Write-Host "    .\qwen-route.ps1 -Target Z          # BASE Qwen"
        Write-Host "    .\qwen-route.ps1 -Restore"
        Write-Host ""
        Show-Agents
        Show-Handler
    }
}
