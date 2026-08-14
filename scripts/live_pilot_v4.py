"""V4 Pilot — C directs B + D (fixed worker selection + cleanup).

Fixes from v3:
- Marks PW1 as offline so leader only picks B and D
- Clears all pending/delivered messages for B/D/PW1 to prevent old task pickup
- Removes worker.stop() call (method doesn't exist, cancellation is enough)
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

# ---------------------------------------------------------------------------
# 0. Cleanup stale tasks and fix worker selection
# ---------------------------------------------------------------------------
print("=" * 70)
print("V4 PILOT — Agent C directs B + D (clean slate)")
print("=" * 70)

bus = MessageBus("CTRL")

# Mark PW1 as offline so leader doesn't pick it
with bus._connect() as conn:
    conn.execute("UPDATE agents SET status='offline' WHERE name='PW1'")
    # Clear all pending/delivered messages for B, D, PW1 to avoid old task pickup
    conn.execute("DELETE FROM messages WHERE to_agent IN ('B', 'D', 'PW1') AND status IN ('pending', 'delivered')")
    print("[CLEANUP] Marked PW1 as offline")
    print("[CLEANUP] Cleared pending/delivered messages for B, D, PW1")

# Mark any stale assigned tasks as failed
stale = bus.list_tasks(status="assigned")
if stale:
    print(f"\n[CLEANUP] Marking {len(stale)} stale 'assigned' task(s) as 'failed':")
    for t in stale:
        print(f"  - {t['task_id'][:14]} -> {t.get('assigned_to','?')}: {t['prompt'][:50]}")
        bus.update_task(t["task_id"], status="failed", result={"reason": "pilot aborted"})

# ---------------------------------------------------------------------------
# 1. Initialize leader
# ---------------------------------------------------------------------------
print("\n[INIT] Initializing MeshLeader (agent C)...")
leader = MeshLeader(agent_id="C")
print(f"[OK]   Leader ready. Agent ID: {leader.agent_id}")

# ---------------------------------------------------------------------------
# 2. Create workers
# ---------------------------------------------------------------------------
print("\n[INIT] Creating workers B and D...")
worker_b = QwenWorker("B", headless=False)
worker_d = QwenWorker("D", headless=False)
print(f"[OK]   B: port={worker_b.spec.port}")
print(f"[OK]   D: port={worker_d.spec.port}")

# ---------------------------------------------------------------------------
# 3. Lifecycle management with stop events
# ---------------------------------------------------------------------------
stop_event = threading.Event()

async def worker_main(worker, stop_event):
    """Run a worker using run_forever, cancelling cleanly on stop."""
    await worker.start()
    print(f"[RUN]    Worker {worker.agent_id} started (bridge connected)")
    
    # Start the infinite loop as a background task
    loop_task = asyncio.create_task(worker.run_forever(poll_interval=2.0))
    
    # Monitor stop_event without blocking the event loop
    try:
        while not stop_event.is_set():
            await asyncio.sleep(1.0)
    finally:
        # Cancel the infinite loop gracefully
        loop_task.cancel()
        try:
            await loop_task
        except asyncio.CancelledError:
            pass
        print(f"[STOP]   Worker {worker.agent_id} stopped cleanly")

def run_worker(worker, stop_event):
    """Run the async worker_main in a dedicated event loop."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(worker_main(worker, stop_event))
    except Exception as e:
        print(f"[ERROR]  Worker {worker.agent_id} crashed: {type(e).__name__}: {e}")
    finally:
        loop.close()

print("\n[START]  Launching workers...")
thread_b = threading.Thread(target=run_worker, args=(worker_b, stop_event), name="worker-B")
thread_d = threading.Thread(target=run_worker, args=(worker_d, stop_event), name="worker-D")
thread_b.start()
thread_d.start()

# ---------------------------------------------------------------------------
# 4. Wait for workers to register (with progress)
# ---------------------------------------------------------------------------
print("\n[WAIT]   Waiting for workers to come online...")
for i in range(12):
    time.sleep(1)
    online = [a["name"] for a in leader.list_eligible_workers() if a["name"] in ("B", "D")]
    print(f"  t+{i+1:2d}s: {len(online)}/2 workers online {online}")
    if len(online) == 2:
        break

workers_ready = len([a for a in leader.list_eligible_workers() if a["name"] in ("B", "D")]) == 2
if not workers_ready:
    print("[FAIL]   Not all workers came online within 12s")
    online_all = [a["name"] for a in bus.list_agents()]
    print(f"  All agents in DB: {online_all}")

# ---------------------------------------------------------------------------
# 5. Graceful shutdown handler
# ---------------------------------------------------------------------------
def shutdown_handler(signum, frame):
    print("\n[CTRL+C] Shutdown requested — signaling workers to stop...")
    stop_event.set()

signal.signal(signal.SIGINT, shutdown_handler)

# ---------------------------------------------------------------------------
# 6. Dispatch mission
# ---------------------------------------------------------------------------
if workers_ready:
    mission_id = f"pilot_v4_{int(time.time())}"
    print(f"\n[MISSION] Creating mission: {mission_id}")
    leader.bus.create_mission(mission_id, "V4 pilot: prove full E2E loop with clean slate")

    # Task 1: simple math
    t1 = leader.assign_task(
        prompt="What is 2^10? Reply with ONLY the number, nothing else.",
        mission_id=mission_id,
        priority=10,
    )
    print(f"[OK]     Task 1: {t1}")

    # Small delay between assignments (reduces DB contention)
    time.sleep(0.3)

    # Task 2: simple math
    t2 = leader.assign_task(
        prompt="What is 3^5? Reply with ONLY the number, nothing else.",
        mission_id=mission_id,
        priority=10,
    )
    print(f"[OK]     Task 2: {t2}")

    # ---------------------------------------------------------------------------
    # 7. Collect results with timeout
    # ---------------------------------------------------------------------------
    print(f"\n[WAIT]   Collecting results (timeout=180s)...")
    print("         Workers will: inject prompt -> wait for Qwen -> extract answer -> post result")

    try:
        results = leader.collect_results(timeout=180, mission_id=mission_id)
        print(f"\n[OK]     Collected {len(results)} result(s)")
        for r in results:
            print(f"  - Agent {r.get('agent', '?')}: {r.get('status', '?')}")
            parsed = r.get("parsed", {})
            result_text = parsed.get("result") or parsed.get("output") or ""
            print(f"    Result: {str(result_text)[:200]}")
    except KeyboardInterrupt:
        print("\n[INT]    Collection interrupted")
        results = []
    except Exception as e:
        print(f"[ERROR]  Collection failed: {type(e).__name__}: {e}")
        results = []

    # ---------------------------------------------------------------------------
    # 8. Aggregate
    # ---------------------------------------------------------------------------
    if results:
        summary = leader.aggregate_mission(mission_id)
        print(f"\n[AGGREGATE] Mission summary:")
        print(f"  Status:       {summary.get('status')}")
        print(f"  Total tasks:  {summary.get('total')}")
        print(f"  Done:         {summary.get('done')}")
        print(f"  Failed:       {summary.get('failed')}")
        print(f"  Still running:{summary.get('assigned', 0) + summary.get('queued', 0)}")
    else:
        print("[WARN]   No results collected — workers may still be processing")
        # Show task status
        tasks = leader.bus.list_tasks(mission_id=mission_id)
        print(f"\n[DB]     Current task status:")
        for t in tasks:
            print(f"  {t['task_id'][:14]} | {t['status']:10s} | {t.get('assigned_to','?')}")

# ---------------------------------------------------------------------------
# 9. Graceful shutdown (let workers finish their current task)
# ---------------------------------------------------------------------------
print("\n[SHUTDOWN] Signaling workers to stop...")
stop_event.set()
print("[SHUTDOWN] Waiting for worker threads to exit (up to 15s)...")
thread_b.join(timeout=15)
thread_d.join(timeout=15)

if thread_b.is_alive() or thread_d.is_alive():
    print("[WARN]     Some workers did not exit cleanly")
else:
    print("[OK]       All workers stopped cleanly")

print("\n" + "=" * 70)
print("V4 PILOT COMPLETE")
print("=" * 70)
