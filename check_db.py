import sqlite3
from pathlib import Path

db_path = Path(r"C:\Users\RAJEEV KUMAR\QwenMeshV2\data\mesh_bus.db")
print(f"Database: {db_path}")
print(f"Exists: {db_path.exists()}")
print()

if not db_path.exists():
    print("ERROR: Database not found!")
    exit(1)

conn = sqlite3.connect(str(db_path))
conn.row_factory = sqlite3.Row

# List all tables
cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
tables = cursor.fetchall()
print("=== Database Tables ===")
for t in tables:
    print(f"  - {t['name']}")

print()

# Check agents table schema first
print("=== Agents Table Schema ===")
cursor = conn.execute("PRAGMA table_info(agents)")
cols = cursor.fetchall()
col_names = [c['name'] for c in cols]
print(f"  Columns: {', '.join(col_names)}")

print("\n=== Registered Agents ===")
cursor = conn.execute("SELECT * FROM agents")
agents = cursor.fetchall()
if agents:
    for a in agents:
        agent_id = a['name']
        print(f"  {agent_id:10} | {a['role']:10} | {a['kind']:10} | {a['status']:8} | {a['last_seen']}")
    print(f"\nTotal: {len(agents)} agents")
else:
    print("  No agents registered")

print()

# Check recent messages
print("=== Recent Messages (last 10) ===")
cursor = conn.execute("SELECT from_agent, to_agent, msg_type, created_at FROM messages ORDER BY created_at DESC LIMIT 10")
messages = cursor.fetchall()
if messages:
    for m in messages:
        print(f"  {m['from_agent']:8} -> {m['to_agent']:8} [{m['msg_type']:6}] {m['created_at']}")
    print(f"\nTotal: {len(messages)} recent messages")
else:
    print("  No messages")

print()

# Check tasks
print("=== Recent Tasks (last 5) ===")
try:
    cursor = conn.execute("SELECT task_id, prompt, assigned_to, status FROM tasks ORDER BY created_at DESC LIMIT 5")
    tasks = cursor.fetchall()
    if tasks:
        for t in tasks:
            prompt_preview = t['prompt'][:50] + "..." if len(t['prompt']) > 50 else t['prompt']
            print(f"  {t['task_id']} | {t['assigned_to'] or 'unassigned':10} | {t['status']:10} | {prompt_preview}")
    else:
        print("  No tasks")
except Exception as e:
    print(f"  Error: {e}")

conn.close()
