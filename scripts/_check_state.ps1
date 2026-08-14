# Check running Qwen processes and DB state
Write-Host "=== RUNNING QWEN PROCESSES ===" -ForegroundColor Cyan
$procs = Get-Process -Name Qwen -ErrorAction SilentlyContinue
foreach ($p in $procs) {
    $wmi = Get-CimInstance Win32_Process -Filter "ProcessId=$($p.Id)" -ErrorAction SilentlyContinue
    $cmd = $wmi.CommandLine
    $port = if ($cmd -match 'remote-debugging-port=(\d+)') { $matches[1] } else { '-' }
    $profile = if ($cmd -match 'user-data-dir="([^"]+)"') { Split-Path $matches[2] -Leaf } else { '-' }
    $exe = Split-Path $wmi.ExecutablePath -Leaf
    $dir = Split-Path (Split-Path $wmi.ExecutablePath -Parent) -Leaf
    Write-Host ("PID={0,-6} Port={1,-6} Dir={2,-10} Profile={3}" -f $p.Id, $port, $dir, $profile)
}

Write-Host ""
Write-Host "=== DB STATE ===" -ForegroundColor Cyan
$pyExe = "C:\Users\RAJEEV KUMAR\QwenMeshV2\.venv\Scripts\python.exe"
$script = @"
import sys
sys.path.insert(0, r'C:\Users\RAJEEV KUMAR\QwenMeshV2')
from qwenmesh.mesh_bus import MessageBus
bus = MessageBus('CHECK')
conn = bus._connect()
print('AGENTS:')
for row in conn.execute('SELECT name, role, platform, status FROM agents ORDER BY name').fetchall():
    print(f'  {row}')
print()
print('TASKS (last 10):')
for row in conn.execute('SELECT task_id, prompt, assigned_to, status, mission_id FROM tasks ORDER BY created_at DESC LIMIT 10').fetchall():
    print(f'  {row}')
"@
& $pyExe -c $script
