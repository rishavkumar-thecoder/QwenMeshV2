"""One-shot repair: restore agent role/kind clobbered before the
register() safe-upsert fix (2026-08-06).

The stdio mesh-bus MCP server used to call register() with defaults on
every Qwen Desktop restart, overwriting kind=qwen and C's leader role
with worker/python.  This script restores the authoritative identities
from ~/AgentBus/agents.csv (A-G are Qwen Desktop instances, C=leader).
Agents missing from the bus entirely are (re-)inserted as offline --
e.g. after test_mission_controller.py wiped the production DB (fixed
the same day to use an isolated test DB).  Also removes the TEST_AGENT
row that leaked from tests into the production bus.

Usage:  python scripts/repair_agent_registry.py
Idempotent -- safe to re-run; prints changes made.
"""
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "mesh_bus.db"


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

# Correct identity per agents.csv: all letter agents are Qwen Desktop
# instances; C is the fixed leader.
CORRECT = {
    "A": ("worker", "qwen"),
    "B": ("worker", "qwen"),
    "C": ("leader", "qwen"),
    "D": ("worker", "qwen"),
    "F": ("worker", "qwen"),
    "G": ("worker", "qwen"),
}


def main() -> int:
    if not DB.is_file():
        print(f"DB not found: {DB}")
        return 1
    conn = sqlite3.connect(str(DB), timeout=15)
    conn.row_factory = sqlite3.Row
    before = {r["name"]: (r["role"], r["kind"])
              for r in conn.execute("SELECT name, role, kind FROM agents")}
    changed = []
    with conn:
        for name, (role, kind) in CORRECT.items():
            if name not in before:
                conn.execute(
                    "INSERT INTO agents (name, role, kind, status, "
                    "last_seen, current_task, progress) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (name, role, kind, "offline", _utcnow(), None, None))
                changed.append(
                    f"{name}: inserted as ({role!r}, {kind!r}, offline)")
            elif before[name] != (role, kind):
                conn.execute(
                    "UPDATE agents SET role=?, kind=? WHERE name=?",
                    (role, kind, name))
                changed.append(f"{name}: {before[name]} -> ({role!r}, {kind!r})")
        if "TEST_AGENT" in before:
            conn.execute("DELETE FROM agents WHERE name='TEST_AGENT'")
            changed.append("TEST_AGENT: deleted (test leak)")
    after = {r["name"]: (r["role"], r["kind"])
             for r in conn.execute("SELECT name, role, kind FROM agents")}
    conn.close()
    print("BEFORE:", before)
    print("AFTER :", after)
    if changed:
        print("CHANGES:")
        for c in changed:
            print("  -", c)
    else:
        print("No changes needed (already consistent).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
