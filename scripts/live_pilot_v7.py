"""V7 Pilot — Test Structured Output Protocol

This pilot tests the new approach where:
1. We ask Qwen to output a structured JSON result (MESH_RESULT block)
2. We parse the JSON from the DOM response
3. We send the result via mesh bus ourselves

This is the proper fix for "Qwen cannot call local MCP tools" problem.
"""
import sys
import time
import signal
import threading
import asyncio

sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")

from qwenmesh.mesh_bus import MessageBus
from qwenmesh.leader import MeshLeader
from qwenmesh.qwen_agent import QwenWorker

print("=" * 70)
print("V7 PILOT — Structured Output Protocol Test")
print("=" * 70)
print()
print("NEW APPROACH:")
print("  1. Task prompt asks Qwen for JSON output with MESH_RESULT markers")
print("  2. Worker extracts JSON from Qwen's response text")
print("  3. Worker sends result via mesh bus (no MCP tool call needed)")
print()
print("This bypasses the limitation that Qwen's cloud model cannot")
print("call local MCP tools.")
print()

bus = MessageBus("CTRL")

# Cleanup stale tasks
stale = bus.list_tasks(status="assigned")
if stale:
    print(f"[CLEANUP] Marking {len(stale)} stale task(s) as 'failed'")
    for t in stale:
        bus.update_task(t["task_id"], status="failed", result={"reason": "pilot aborted"})

# Reset stale delivered messages
with bus._connect() as conn:
    stale_msgs = conn.execute(
        "SELECT msg_id FROM messages WHERE status='delivered'"
    ).fetchall()
    if stale_msgs:
        print(f"[CLEANUP] Resetting {len(stale_msgs)} stale message(s) to 'pending'")
        conn.execute("UPDATE messages SET status='pending', delivered_at=NULL WHERE status='delivered'")

# ---------------------------------------------------------------------------
# Initialize
# ---------------------------------------------------------------------------
print("\n[INIT] Initializing MeshLeader (agent C)...")
leader = MeshLeader(agent_id="C")

print("\n[INIT] Creating workers B and D...")
worker_b = QwenWorker("B", headless=False)
worker_d = QwenWorker("D", headless=False)

# ---------------------------------------------------------------------------
# Lifecycle management
# ---------------------------------------------------------------------------
stop_event = threading.Event()

def run_worker(worker, stop_event):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    
    async def worker_main():
        await worker.start()
        print(f"[RUN]    Worker {worker.agent_id} started")
        while not stop_event.is_set():
            try:
                await worker.run_once()
                await asyncio.sleep(2.0)
            except Exception as e:
                print(f"[WARN]   Worker {worker.agent_id} error: {e}")
                await asyncio.sleep(1)
    
    try:
        loop.run_until_complete(worker_main())
    except Exception as e:
        print(f"[ERROR]  Worker {worker.agent_id} crashed: {e}")
    finally:
        loop.close()

print("\n[START]  Launching workers...")
thread_b = threading.Thread(target=run_worker, args=(worker_b, stop_event), name="worker-B")
thread_d = threading.Thread(target=run_worker, args=(worker_d, stop_event), name="worker-D")
thread_b.start()
thread_d.start()

# Wait for workers to come online
print("\n[WAIT]   Waiting for workers to come online...")
for i in range(15):
    time.sleep(1)
    online = [a["name"] for a in leader.list_eligible_workers() if a["name"] in ("B", "D")]
    print(f"  t+{i+1:2d}s: {len(online)}/2 workers online {online}")
    if len(online) == 2:
        break

workers_ready = len([a for a in leader.list_eligible_workers() if a["name"] in ("B", "D")]) == 2

def shutdown_handler(signum, frame):
    print("\n[CTRL+C] Shutdown requested...")
    stop_event.set()

signal.signal(signal.SIGINT, shutdown_handler)

# ---------------------------------------------------------------------------
# Dispatch mission
# ---------------------------------------------------------------------------
if workers_ready:
    mission_id = f"pilot_v7_{int(time.time())}"
    print(f"\n[MISSION] Creating mission: {mission_id}")
    leader.bus.create_mission(mission_id, "V7 pilot: structured output protocol")
    
    # Task 1: Simple math (should produce structured JSON)
    t1 = leader.assign_task(
        prompt="What is 2^10? Calculate the power of 2 to the 10th.",
        mission_id=mission_id,
        priority=10,
    )
    print(f"[OK]     Task 1: {t1}")
    print(f"         -> Worker should output MESH_RESULT JSON with answer='1024'")
    
    time.sleep(0.5)
    
    # Task 2: Another simple calculation
    t2 = leader.assign_task(
        prompt="What is 7 × 8? Multiply these two numbers.",
        mission_id=mission_id,
        priority=10,
    )
    print(f"[OK]     Task 2: {t2}")
    print(f"         -> Worker should output MESH_RESULT JSON with answer='56'")
    
    # ---------------------------------------------------------------------------
    # Collect results
    # ---------------------------------------------------------------------------
    print(f"\n[WAIT]   Collecting results (timeout=180s)...")
    print("         Workers will: inject prompt -> wait -> parse JSON from DOM -> send result")
    
    try:
        results = leader.collect_results(timeout=180, mission_id=mission_id)
        print(f"\n[OK]     Collected {len(results)} result(s)")
        for r in results:
            print(f"  - Agent {r.get('agent', '?')}: status={r.get('status', '?')}")
            parsed = r.get("parsed", {})
            result_obj = parsed.get("result", {})
            print(f"    summary: {result_obj.get('summary', '')[:100]}")
            print(f"    answer: {result_obj.get('answer', '')[:100]}")
            print(f"    structured: {r.get('structured', False)}")
    except KeyboardInterrupt:
        print("\n[INT]    Interrupted")
        results = []
    except Exception as e:
        print(f"[ERROR]  Collection failed: {e}")
        import traceback
        traceback.print_exc()
        results = []
    
    # Aggregate
    if results:
        summary = leader.aggregate_mission(mission_id)
        print(f"\n[AGGREGATE] Mission summary:")
        print(f"  Status:       {summary.get('status')}")
        print(f"  Total tasks:  {summary.get('total')}")
        print(f"  Done:         {summary.get('done')}")
        print(f"  Failed:       {summary.get('failed')}")
else:
    print("[FAIL]   Not all workers came online")

# ---------------------------------------------------------------------------
# Shutdown
# ---------------------------------------------------------------------------
print("\n[SHUTDOWN] Signaling workers to stop...")
stop_event.set()
thread_b.join(timeout=15)
thread_d.join(timeout=15)

print("\n" + "=" * 70)
print("V7 PILOT COMPLETE")
print("=" * 70)
