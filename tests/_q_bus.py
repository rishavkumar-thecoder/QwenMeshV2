"""Dump last messages + agents from the mesh bus DB."""
import sqlite3
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "data" / "mesh_bus.db"
c = sqlite3.connect(DB)
print("=== LAST 12 MESSAGES ===")
for r in c.execute(
        "SELECT id, created_at, from_agent, to_agent, msg_type, status,"
        " substr(payload, 1, 110) FROM messages ORDER BY id DESC LIMIT 12"):
    print(r)
print("=== AGENTS ===")
for r in c.execute(
        "SELECT name, role, kind, status, last_seen FROM agents"):
    print(r)
