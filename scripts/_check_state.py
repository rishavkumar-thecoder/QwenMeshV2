"""Check DB state with correct columns."""
import sys
sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")
from qwenmesh.mesh_bus import MessageBus

bus = MessageBus("CTRL")
conn = bus._connect()

print("=" * 60)
print("DATABASE STATE")
print("=" * 60)

print("\n[AGENTS] Registered:")
agents = conn.execute("SELECT name, role, kind, status, last_seen FROM agents ORDER BY name").fetchall()
for a in agents:
    print(f"  {a[0]}: role={a[1]}, kind={a[2]}, status={a[3]}, last_seen={a[4]}")

print("\n[TASKS] Last 10:")
tasks = conn.execute("""
    SELECT task_id, prompt, assigned_to, status, mission_id
    FROM tasks ORDER BY created_at DESC LIMIT 10
""").fetchall()
for t in tasks:
    print(f"  {t[0][:8]}.. | agent={t[2]} | status={t[3]} | mission={t[4]}")

print("\n[PENDING] Tasks not completed:")
pending = conn.execute("""
    SELECT task_id, assigned_to, status, mission_id 
    FROM tasks WHERE status NOT IN ('done','partial','failed')
""").fetchall()
print(f"  Count: {len(pending)}")
for p in pending:
    print(f"  {p[0][:8]}.. | agent={p[1]} | status={p[2]} | mission={p[3]}")

print("\n" + "=" * 60)
