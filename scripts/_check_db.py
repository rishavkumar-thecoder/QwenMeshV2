import sys
sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")
from qwenmesh.mesh_bus import MessageBus

bus = MessageBus("CTRL")
con = bus._connect()

def rows_to_dicts(rows):
    return [dict(r) for r in rows]

print("=== AGENTS ===")
agents = rows_to_dicts(con.execute("SELECT name, role, kind, status FROM agents ORDER BY name").fetchall())
for a in agents:
    print(f"  {a}")

print("\n=== TASK STATUS COUNTS ===")
counts = rows_to_dicts(con.execute("SELECT status, COUNT(*) as cnt FROM tasks GROUP BY status").fetchall())
for c in counts:
    print(f"  {c}")

print("\n=== RECENT TASKS (last 5) ===")
tasks = rows_to_dicts(con.execute("SELECT task_id, status, assigned_to, mission_id FROM tasks ORDER BY created_at DESC LIMIT 5").fetchall())
for t in tasks:
    print(f"  {t}")

print("\n=== LOCKS ===")
locks = rows_to_dicts(con.execute("SELECT * FROM locks").fetchall())
print(f"  {len(locks)} locks")
