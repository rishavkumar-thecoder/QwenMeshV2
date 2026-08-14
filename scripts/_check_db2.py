"""DB state check v2 - correct column names."""
import sys
sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")
from qwenmesh.mesh_bus import MessageBus

bus = MessageBus("CTRL")
conn = bus._connect()

print("=" * 60)
print("DATABASE STATE")
print("=" * 60)

# Get schema first
schema = conn.execute("PRAGMA table_info(agents)").fetchall()
print("\n[SCHEMA] agents table columns:")
for col in schema:
    print(f"  {col[1]} ({col[2]})")

print("\n[AGENTS] Registered:")
agents = conn.execute("SELECT * FROM agents").fetchall()
for a in agents:
    print(f"  {a}")

print("\n[TASKS] Last 10:")
tasks = conn.execute("""
    SELECT task_id, prompt, assigned_to, status, mission_id
    FROM tasks ORDER BY created_at DESC LIMIT 10
""").fetchall()
for t in tasks:
    print(f"  {t[0][:8]}.. | agent={t[2]} | status={t[3]} | mission={t[4]}")
    print(f"         prompt: {t[1][:60]}...")

print("\n[PENDING] Tasks not completed:")
pending = conn.execute("""
    SELECT task_id, assigned_to, status, mission_id 
    FROM tasks WHERE status NOT IN ('completed','failed','done','partial')
""").fetchall()
for p in pending:
    print(f"  {p[0][:8]}.. | agent={p[1]} | status={p[2]} | mission={p[3]}")

print("\n" + "=" * 60)
