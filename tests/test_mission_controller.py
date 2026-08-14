"""E2E mission test: run sample_deterministic.yaml through the full stack.

Controller (CTRL) dispatches over the SQLite bus -> live PythonAgent PW1
executes via desktop_commander MCP -> results flow back -> report.json.
No Qwen involved.
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.config import DATA_DIR  # noqa: E402
from qwenmesh.mesh_bus import MessageBus  # noqa: E402
from qwenmesh.mission_controller import run_mission_file  # noqa: E402
from qwenmesh.python_agent import PythonAgent  # noqa: E402

SAMPLE = ROOT / "missions" / "sample_deterministic.yaml"
OUT_DIR = DATA_DIR / "sample_mission"
# Isolated bus DB for this test.  NEVER the production mesh bus --
# wiping DB_PATH here used to destroy live agent registrations.
TEST_DB = DATA_DIR / "test_mission_bus.db"


async def main() -> int:
    # Clean slate: fresh isolated bus DB + output dir
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(TEST_DB) + suffix)
        if p.exists():
            p.unlink()
    if OUT_DIR.exists():
        for f in OUT_DIR.iterdir():
            f.unlink()

    agent = PythonAgent("PW1", bus=MessageBus("PW1", db_path=TEST_DB))
    await agent.start()
    agent_task = asyncio.create_task(agent.run_forever(poll_interval=0.3))

    try:
        report = await asyncio.wait_for(
            run_mission_file(str(SAMPLE), python_agents=["PW1"],
                             db_path=TEST_DB),
            timeout=120)
    finally:
        agent_task.cancel()
        try:
            await agent_task
        except asyncio.CancelledError:
            pass
        await agent.stop()

    print("mission:", report["mission_id"],
          "success:", report["success"])
    assert report["success"], json.dumps(report["tasks"], indent=2)

    # Filesystem effects
    assert (OUT_DIR / "alpha.txt").exists()
    assert (OUT_DIR / "beta.txt").exists()
    listing = report["tasks"]["verify_both"]["result"]
    assert "alpha.txt" in listing and "beta.txt" in listing
    print("[OK] outputs:", [f.name for f in OUT_DIR.iterdir()])

    # Report persisted
    rp = Path(report["report_path"])
    assert rp.exists()
    print("[OK] report at:", rp)
    print("\nMISSION CONTROLLER E2E PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
