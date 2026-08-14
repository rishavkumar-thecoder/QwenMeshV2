import sqlite3, json
from pathlib import Path
from urllib.request import urlopen

DB = Path.home() / "QwenMeshV2" / "data" / "mesh_bus.db"
PORT = 9224

print("=== SCHEMA CHECK ===")
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
cur = con.cursor()
# List all tables
cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
tables = [r[0] for r in cur.fetchall()]
print("Tables:", tables)

# Show CREATE TABLE for agents
if 'agents' in tables:
    cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='agents'")
    print("agents schema:")
    print(cur.fetchone()[0])

# Dump agents rows
if 'agents' in tables:
    cur.execute("SELECT * FROM agents")
    cols = [d[0] for d in cur.description]
    print(f"\nagents rows ({len(cols)} cols: {cols}):")
    for r in cur.fetchall():
        print("  ", dict(zip(cols, r)))
con.close()

print("\n=== CDP targets ===")
try:
    with urlopen(f"http://127.0.0.1:{PORT}/json", timeout=5) as r:
        targets = json.loads(r.read().decode())
    for t in targets:
        print(f"  [{t.get('type'):>14}] {t.get('url','')[:80]}")
except Exception as e:
    print(f"CDP: {e}")
