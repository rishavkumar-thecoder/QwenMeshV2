"""Dump all messages in the DB to see if results were sent."""
import sys
sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")
from qwenmesh.mesh_bus import MessageBus

bus = MessageBus("CTRL")

print("=== ALL MESSAGES (last 20) ===")
with bus._connect() as conn:
    rows = conn.execute(
        "SELECT msg_id, from_agent, to_agent, msg_type, status, created_at, payload "
        "FROM messages ORDER BY id DESC LIMIT 20"
    ).fetchall()
    for r in rows:
        payload_preview = r["payload"][:100].replace("\n", " ")
        print(f"  {r['msg_id'][:12]} | {r['from_agent']:6s} -> {r['to_agent']:6s} | "
              f"{r['msg_type']:8s} | {r['status']:10s} | {r['created_at'][:19]}")
        print(f"    payload: {payload_preview}")
