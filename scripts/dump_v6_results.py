"""Dump the v6 mission results to see what was extracted from DOM."""
import sys
sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")
from qwenmesh.mesh_bus import MessageBus

bus = MessageBus("CTRL")

print("=== V6 MISSION RESULTS ===\n")

# Find the v6 mission
missions = []
with bus._connect() as conn:
    for r in conn.execute("SELECT mission_id, goal, status FROM missions ORDER BY created_at DESC LIMIT 5").fetchall():
        missions.append(dict(r))
        print(f"  {r['mission_id']:30s} | {r['status']:10s} | {r['goal'][:40]}")

# Find the latest v6 mission
v6_missions = [m for m in missions if 'v6' in m['mission_id']]
if not v6_missions:
    print("\nNo v6 missions found!")
    sys.exit(1)

latest = v6_missions[0]['mission_id']
print(f"\n=== Latest V6 Mission: {latest} ===\n")

# Get all messages for this mission
with bus._connect() as conn:
    msgs = conn.execute(
        "SELECT msg_id, from_agent, to_agent, msg_type, status, created_at, payload "
        "FROM messages WHERE mission_id=? ORDER BY id",
        (latest,)
    ).fetchall()

print(f"Messages ({len(msgs)}):\n")
for m in msgs:
    print(f"  {m['msg_id'][:12]} | {m['from_agent']:6s} -> {m['to_agent']:6s} | {m['msg_type']:8s} | {m['status']:10s}")
    if m['msg_type'] == 'result':
        import json
        payload = json.loads(m['payload'])
        print(f"    Task ID: {payload.get('task_id', '?')}")
        print(f"    Status:  {payload.get('status', '?')}")
        result = payload.get('result', {})
        if isinstance(result, dict):
            print(f"    Summary: {result.get('summary', '')[:100]}")
            print(f"    Findings: {result.get('key_findings', '')[:200]}")
        raw = payload.get('raw_output', '')
        if raw:
            print(f"    Raw output: {raw[:300]}")
    print()
