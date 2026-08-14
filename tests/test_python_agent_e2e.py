"""E2E test: LEADER -> PythonAgent PW1 -> file written -> result reported.

Proves the full deterministic mission path with ZERO Qwen involvement:
bus task -> MCP desktop_commander tool call -> filesystem effect ->
result message back on the bus.
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.mesh_bus import MessageBus  # noqa: E402
from qwenmesh.python_agent import PythonAgent  # noqa: E402

TEST_DB = ROOT / "data" / "test_agent_bus.db"
OUT_FILE = ROOT / "data" / "agent_e2e_output.txt"


async def main() -> int:
    # Clean slate
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(TEST_DB) + suffix)
        if p.exists():
            p.unlink()
    if OUT_FILE.exists():
        OUT_FILE.unlink()

    leader_bus = MessageBus("LEADER", db_path=TEST_DB)
    leader_bus.register(role="leader", kind="controller")

    agent = PythonAgent("PW1", bus=MessageBus("PW1", db_path=TEST_DB))
    await agent.start()

    # 1. Leader assigns: write a file
    task = {
        "task_id": "t1",
        "action": "write_file",
        "args": {"path": str(OUT_FILE),
                 "content": "hello from PythonAgent PW1"},
        "report_to": "LEADER",
        "mission_id": "E2E1",
    }
    leader_bus.send("PW1", json.dumps(task), msg_type="task",
                    mission_id="E2E1")

    # 2. Leader assigns: echo (pure in-process action)
    leader_bus.send("PW1", json.dumps({
        "task_id": "t2", "action": "echo",
        "args": {"text": "pong"}, "report_to": "LEADER",
        "mission_id": "E2E1"}), msg_type="task", mission_id="E2E1")

    # 3. Agent drains its inbox
    processed = await agent.run_once()
    assert processed == 2, f"expected 2 tasks, got {processed}"

    # 4. Verify filesystem effect
    assert OUT_FILE.exists(), "output file not created"
    content = OUT_FILE.read_text(encoding="utf-8")
    assert "PW1" in content
    print("[OK] file written by agent:", content)

    # 5. Leader reads results
    results = leader_bus.receive(limit=10)
    assert len(results) == 2, f"expected 2 results, got {len(results)}"
    by_task = {}
    for r in results:
        payload = json.loads(r["payload"])
        by_task[payload["task_id"]] = payload
        leader_bus.ack(r["msg_id"])
    assert by_task["t1"]["status"] == "done"
    assert by_task["t2"]["result"] == "pong"
    print("[OK] leader received results:",
          {k: v["status"] for k, v in by_task.items()})

    # 6. Mission status shows full traffic
    st = leader_bus.mission_status("E2E1")
    assert st["counts"].get("acked", 0) >= 2
    print("[OK] mission E2E1 counts:", st["counts"])

    await agent.stop()
    print("\nE2E PYTHON-AGENT TEST PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
