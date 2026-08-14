"""Phase 5 E2E v2: DOM extraction approach.

Instead of relying on the model to call send_message (which requires
cloud-side MCP registration), we:
1. Inject the task as a plain text prompt
2. Wait for the model to finish generating
3. Extract the answer from the DOM
4. Have Python send the result to the bus

This bypasses the cloud API tool limitation entirely.
"""
import asyncio
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.mesh_bus import MessageBus  # noqa: E402
from qwenmesh.qwen_agent import (  # noqa: E402
    QwenWorker, approve_once, CdpClient, CdpError, get_agent,
    inject_prompt, extract_last_response, wait_for_answer)

MISSION = "QWEN_E2E_V2"
TASK_ID = "dom1"
LEADER = "LEADG"
TIMEOUT_S = 120


async def main() -> int:
    # Single-instance guard
    lock = ROOT / "data" / "test_qwen_e2e_dom.lock"
    if lock.exists():
        try:
            age = time.time() - lock.stat().st_mtime
        except OSError:
            age = 9999.0
        if age < 300:
            print(f"LOCKED: another E2E run is active ({age:.0f}s); exit")
            return 0
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(str(os.getpid()), encoding="utf-8")
    try:
        return await _run()
    finally:
        lock.unlink(missing_ok=True)


async def _run() -> int:
    spec = get_agent("G")
    leader = MessageBus(LEADER)
    leader.register(role="leader", kind="controller")

    # Drain leftovers
    for m in leader.receive(limit=50):
        leader.ack(m["msg_id"])

    gbus = MessageBus("G")
    gbus.register(role="worker", kind="qwen")
    stale = gbus.receive(limit=50)
    for m in stale:
        gbus.ack(m["msg_id"])
    if stale:
        print(f"[OK] drained {len(stale)} stale task(s) for G")

    # Send the task on the bus
    payload = {
        "task_id": TASK_ID,
        "prompt": "Answer with exactly one word: PONG.",
        "report_to": LEADER,
        "mission_id": MISSION,
    }
    msg_id = leader.send("G", json.dumps(payload), msg_type="task",
                         mission_id=MISSION)
    print(f"[OK] task on bus: {msg_id}")

    # Worker picks up and injects
    worker = QwenWorker("G")
    await worker.start()
    processed = await worker.run_once()
    assert processed == 1, f"worker should see 1 task, did {processed}"
    print("[OK] worker picked up the task and injected")

    # Wait for the model to finish generating (DOM-based)
    print("[..] waiting for model to finish generating...")
    answer = await wait_for_answer(spec.port, timeout_s=TIMEOUT_S, poll_s=2.0)
    if not answer or not answer.get("found"):
        print("[FAIL] TIMEOUT: model never produced a text answer")
        return 1

    text = answer["text"]
    print(f"[OK] model answered ({len(text)} chars): {text[:100]}")

    # Send the result to the bus via Python (not model)
    result_payload = json.dumps({
        "task_id": TASK_ID,
        "status": "done",
        "agent": "G",
        "mission_id": MISSION,
        "result": text
    })
    result_id = leader.send(
        LEADER, result_payload,
        msg_type="result", mission_id=MISSION)
    print(f"[OK] result on bus: {result_id}")

    # Verify leader received it
    found = False
    for m in leader.receive(limit=20):
        try:
            p = json.loads(m["payload"])
        except json.JSONDecodeError:
            leader.ack(m["msg_id"])
            continue
        if p.get("task_id") == TASK_ID and m["msg_type"] == "result":
            print(f"[OK] leader received result: {p.get('result', '')[:80]}")
            found = True
        leader.ack(m["msg_id"])

    assert found, "TIMEOUT: leader never received result from bus"
    print("\n[PASS] E2E DOM EXTRACTION TEST: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
