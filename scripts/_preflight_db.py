"""Pre-flight check: inspect the production mesh_bus.db agents table."""
import sqlite3, sys
from pathlib import Path

DB = Path(r"C:\Users\RAJEEV KUMAR\QwenMeshV2\data\mesh_bus.db")
TARGETS = {"A", "B", "C", "D"}

if not DB.exists():
    print(f"ERROR: {DB} does not exist"); sys.exit(2)

conn = sqlite3.connect(str(DB))
conn.row_factory = sqlite3.Row
rows = conn.execute(
    "SELECT name, role, kind, status, last_seen FROM agents ORDER BY name"
).fetchall()

print("=== [5] mesh_bus.db agents table (full) ===")
for r in rows:
    flag = " <-- target" if r["name"] in TARGETS else ""
    print(f"  {r['name']:<4} role={r['role']:<8} kind={r['kind']:<8} status={r['status']:<8} last_seen={r['last_seen']}{flag}")

print()
print("=== [6] Validation for pilot (C=leader/qwen, B+D=worker/qwen) ===")
by_name = {r["name"]: r for r in rows}
checks = [
    ("C is leader/qwen", by_name.get("C", {})["role"] == "leader" and by_name.get("C", {})["kind"] == "qwen"),
    ("B is worker/qwen", by_name.get("B", {})["role"] == "worker" and by_name.get("B", {})["kind"] == "qwen"),
    ("D is worker/qwen", by_name.get("D", {})["role"] == "worker" and by_name.get("D", {})["kind"] == "qwen"),
    ("A is worker/qwen", by_name.get("A", {})["role"] == "worker" and by_name.get("A", {})["kind"] == "qwen"),
    ("No TEST_AGENT in DB", "TEST_AGENT" not in by_name),
]
all_ok = True
for desc, ok in checks:
    print(f"  {'PASS' if ok else 'FAIL'}  {desc}")
    if not ok: all_ok = False
sys.exit(0 if all_ok else 1)
