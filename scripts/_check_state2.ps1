Write-Host "=== AGENT PROCESSES (with ports) ===" -ForegroundColor Cyan
$procs = Get-CimInstance Win32_Process -Filter "Name='Qwen.exe'" | Where-Object { $_.CommandLine -match 'remote-debugging-port' }
foreach ($p in $procs) {
    $port = if ($p.CommandLine -match 'remote-debugging-port=(\d+)') { $matches[1] } else { '?' }
    $dir = Split-Path (Split-Path $p.ExecutablePath -Parent) -Leaf
    Write-Host ("PID={0,-6} Port={1}  Dir={2}" -f $p.ProcessId, $port, $dir)
}

Write-Host ""
Write-Host "=== DB STATE ===" -ForegroundColor Cyan
$pyExe = "C:\Users\RAJEEV KUMAR\QwenMeshV2\.venv\Scripts\python.exe"
$script = @'
import sys
sys.path.insert(0, r'C:\Users\RAJEEV KUMAR\QwenMeshV2')
from qwenmesh.mesh_bus import MessageBus
bus = MessageBus('CHECK')
conn = bus._connect()
print('AGENTS:')
for row in conn.execute('SELECT name, role, status FROM agents ORDER BY name').fetchall():
    print(f'  name={row["name"]}, role={row["role"]}, status={row["status"]}')
print()
print('TASKS (last 5):')
for row in conn.execute('SELECT task_id, assigned_to, status, mission_id FROM tasks ORDER BY created_at DESC LIMIT 5').fetchall():
    print(f'  task={row["task_id"][:8]}..., agent={row["assigned_to"]}, status={row["status"]}, mission={row["mission_id"]}')
'@
& $pyExe -c $script
