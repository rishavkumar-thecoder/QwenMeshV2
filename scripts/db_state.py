"""Quick DB state dump — no side effects."""
import sys
sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")
from qwenmesh.mesh_bus import MessageBus

bus = MessageBus("CTRL")

print("=== AGENTS ===")
for a in bus.list_agents():
    print(f"  {a['name']:6s} | {a['status']:8s} | {a['role']:8s} | {a['kind']:8s} | last_seen={str(a.get('last_seen','?'))[:19]}")

print("\n=== RECENT TASKS (last 10) ===")
for t in bus.list_tasks()[:10]:
    print(f"  {t['task_id'][:14]} | {t['status']:12s} | to={t.get('assigned_to') or '?':6s} | {t['prompt'][:60]}")

print("\n=== MISSIONS ===")
with bus._connect() as conn:
    for r in conn.execute("SELECT mission_id, goal, status, updated_at FROM missions ORDER BY updated_at DESC LIMIT 10").fetchall():
        print(f"  {r['mission_id'][:24]:24s} | {r['status']:10s} | {r['goal'][:40]}")

print("\n=== DEAD LETTER QUEUE ===")
dl = bus.list_dead_letters(limit=5)
print(f"  {len(dl)} message(s)")
for m in dl:
    print(f"  {m['msg_id'][:12]} | to={m['to_agent']} | reason={m.get('reason','')[:40]}")
