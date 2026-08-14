"""E2E proof of the registration fix: simulate exactly what Qwen
Desktop does -- register agent C as leader/qwen (QwenWorker.start),
then spawn the stdio mesh-bus MCP server for C and verify the server
startup no longer clobbers C back to worker/python.

Runs against a scratch DB; never touches the production bus.
"""
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from qwenmesh.mesh_bus import MessageBus  # noqa: E402

SCRATCH = ROOT / "data" / "proof_stdio_register.db"
PY = sys.executable


def state(db: Path) -> tuple:
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT role, kind, status FROM agents WHERE name='C'").fetchone()
    conn.close()
    return (row["role"], row["kind"], row["status"]) if row else None


def main() -> int:
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(SCRATCH) + suffix)
        if p.exists():
            p.unlink()

    # Step 1: QwenWorker.start() style registration.
    MessageBus("C", db_path=SCRATCH).register(role="leader", kind="qwen")
    print("after QwenWorker.start :", state(SCRATCH))

    # Step 2: Qwen Desktop spawns the stdio MCP server (old bug path).
    proc = subprocess.Popen(
        [PY, "-m", "qwenmesh.mesh_bus", "--agent-id", "C",
         "--db", str(SCRATCH)],
        cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    time.sleep(3.0)
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()

    final = state(SCRATCH)
    print("after stdio server start:", final)
    assert final == ("leader", "qwen", "online"), \
        f"REGRESSION: stdio server clobbered C -> {final}"
    print("\nPROOF PASSED: stdio MCP server no longer clobbers role/kind")
    return 0


if __name__ == "__main__":
    sys.exit(main())
