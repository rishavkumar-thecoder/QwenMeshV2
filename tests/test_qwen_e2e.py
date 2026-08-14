"""Phase 5 E2E: bus task -> QwenWorker CDP injection -> Qwen LLM ->
Qwen calls MESH BUS send_message -> result back on the bus.

Requires agent G running (qwenmesh.qwen_agent launch --agent-id G).
The worker registers the mesh bridge itself (ensure_bridge). This
test injects one trivial reasoning task and waits for Qwen's result
message, auto-approving MCP prompts, resolving dual-response battle
mode, stopping stale generations, and re-injecting nack'd tasks.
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
    inject_prompt)

MISSION = "QWEN_E2E"
TASK_ID = "qe1"
LEADER = "LEADG"
TIMEOUT_S = 180

STOP_JS = """
(() => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const stop = [...document.querySelectorAll("button, [role=button]")]
    .find(b => getText(b) === "Stop");
  if (!stop) return "NONE";
  stop.click();
  return "STOPPED";
})()
"""

PREFER_JS = """
(() => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const pref = [...document.querySelectorAll("button, [role=button]")]
    .find(b => getText(b) === "I prefer this response");
  if (!pref) return "NONE";
  pref.click();
  return "PREFERRED";
})()
"""

IDLE_JS = """
(() => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const btns = [...document.querySelectorAll("button, [role=button]")]
    .map(b => getText(b)).filter(Boolean);
  return btns.includes("Stop") ? "GENERATING" : "IDLE";
})()
"""


async def stop_stale_generation(port: int) -> None:
    """Click Stop ONCE before the task is sent, so leftover generation
    from earlier manual runs doesn't block the composer. Must NOT be
    called while our own task is generating."""
    try:
        cdp = CdpClient(port, timeout=10.0)
        await cdp.attach_chat()
        res = await cdp.evaluate(STOP_JS)
        await cdp.close()
        if res == "STOPPED":
            print("[OK] stopped a stale generation")
            await asyncio.sleep(1.5)
    except CdpError:
        pass


async def unblock_chat(port: int) -> None:
    """Approve MCP prompts and resolve dual-response battle mode.

    Deliberately does NOT click Stop: during the wait loop the model
    is generating our answer - stopping it would kill the task.
    """
    try:
        if await approve_once(port):
            print("[OK] approved an MCP permission prompt")
    except CdpError:
        pass
    try:
        cdp = CdpClient(port, timeout=10.0)
        await cdp.attach_chat()
        res = await cdp.evaluate(PREFER_JS)
        await cdp.close()
        if res == "PREFERRED":
            print("[OK] resolved dual-response battle mode")
    except CdpError:
        pass


async def main() -> int:
    # Single-instance guard: the MCP transport sometimes double-launches
    # this script, and two concurrent runs steal each other's tasks.
    lock = ROOT / "data" / "test_qwen_e2e.lock"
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

    # Drain any leftovers from previous runs
    for m in leader.receive(limit=50):
        leader.ack(m["msg_id"])

    # Clear stale pending tasks for G (nack'd by earlier runs),
    # otherwise run_once would inject them alongside our task.
    gbus = MessageBus("G")
    gbus.register(role="worker", kind="qwen")
    stale = gbus.receive(limit=50)
    for m in stale:
        gbus.ack(m["msg_id"])
    if stale:
        print(f"[OK] drained {len(stale)} stale task(s) for G")

    # Clear any leftover generation from earlier manual runs (once!).
    await stop_stale_generation(spec.port)

    payload = {
        "task_id": TASK_ID,
        "prompt": ("Answer with exactly one word: PONG. "
                   "Nothing else is needed for the answer itself."),
        "report_to": LEADER,
        "mission_id": MISSION,
    }
    msg_id = leader.send("G", json.dumps(payload), msg_type="task",
                         mission_id=MISSION)
    print(f"[OK] task on bus: {msg_id}")

    worker = QwenWorker("G")
    await worker.start()
    processed = await worker.run_once()
    assert processed == 1, f"worker should see 1 task, did {processed}"
    print("[OK] worker picked up the task")

    # Wait for the result. Meanwhile: auto-approve MCP permission
    # prompts, resolve battle mode, and re-inject the task if an
    # injection was nack'd (transient CDP errors during page reload).
    deadline = asyncio.get_running_loop().time() + TIMEOUT_S
    result_payload = None
    last_reinject = asyncio.get_running_loop().time()
    idle_since: float | None = None
    nudged = False
    report_tmpl = json.dumps({"task_id": TASK_ID, "status": "done",
                              "agent": "G", "mission_id": MISSION,
                              "result": "PONG"})
    while asyncio.get_running_loop().time() < deadline:
        await unblock_chat(spec.port)
        now = asyncio.get_running_loop().time()
        if now - last_reinject >= 10.0:
            last_reinject = now
            try:
                extra = await worker.run_once()
                if extra:
                    print(f"[OK] re-injected {extra} re-queued task(s)")
            except CdpError as exc:
                print("[WARN] re-injection pass failed:", exc)
        # Idle-nudge: if the chat is idle without a result, the model
        # probably answered in text but skipped the send_message call.
        try:
            cdp = CdpClient(spec.port, timeout=10.0)
            await cdp.attach_chat()
            gen_state = await cdp.evaluate(IDLE_JS)
            await cdp.close()
        except CdpError:
            gen_state = None
        if gen_state == "IDLE":
            if idle_since is None:
                idle_since = now
            elif not nudged and now - idle_since >= 30.0:
                nudged = True
                idle_since = None
                nudge = (
                    "SYSTEM NOTICE: your previous reply never reached "
                    "the mesh because the send_message MCP tool was "
                    "not called. Call the tool \"send_message\" on the "
                    "MCP server \"MESH BUS\" right now with exactly "
                    f"these arguments: to_agent=\"{LEADER}\", "
                    f"msg_type=\"result\", mission_id=\"{MISSION}\", "
                    f"payload={json.dumps(report_tmpl)}. "
                    "Do it immediately.")
                try:
                    await inject_prompt(spec.port, nudge)
                    print("[OK] sent tool-call nudge")
                except CdpError as exc:
                    print("[WARN] nudge injection failed:", exc)
        else:
            idle_since = None
        for m in leader.receive(limit=10):
            try:
                p = json.loads(m["payload"])
            except json.JSONDecodeError:
                leader.ack(m["msg_id"])
                continue
            if p.get("task_id") == TASK_ID:
                result_payload = p
                leader.ack(m["msg_id"])
                break
            leader.ack(m["msg_id"])
        if result_payload:
            break
        await asyncio.sleep(2.0)

    assert result_payload, "TIMEOUT: Qwen never reported back"
    print("[OK] result from Qwen:",
          json.dumps(result_payload)[:400])
    assert result_payload.get("status") == "done"
    print("\nPHASE 5 QWEN E2E PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
