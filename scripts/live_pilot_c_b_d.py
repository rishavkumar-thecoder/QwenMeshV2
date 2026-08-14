"""Step 3: Live pilot — C directs B and D via the mesh."""
import sys, time, asyncio, threading
sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")

from qwenmesh.mesh_bus import MessageBus
from qwenmesh.leader import MeshLeader
from qwenmesh.qwen_agent import QwenWorker, load_agents

print("=" * 70)
print("STEP 3: LIVE PILOT — Agent C directs B + D")
print("=" * 70)

# Step 1: Initialize leader (creates its own bus internally)
leader = MeshLeader(agent_id="C")
bus = leader.bus  # Get the bus instance for later use
print(f"\n[OK] MeshLeader initialized for agent C")

# Step 2: Create workers for B and D
worker_b = QwenWorker("B", headless=False)
worker_d = QwenWorker("D", headless=False)
print(f"[OK] QwenWorker instances created:")
print(f"     B: port={worker_b.spec.port}, exe={worker_b.spec.exe}")
print(f"     D: port={worker_d.spec.port}, exe={worker_d.spec.exe}")

# Step 3: Start workers in background threads with asyncio event loops
def run_worker_async(worker):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(worker.start())
        loop.run_until_complete(worker.run_forever(poll_interval=2.0))
    except Exception as e:
        print(f"[ERROR] Worker {worker.agent_id} crashed: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
    finally:
        loop.close()

thread_b = threading.Thread(target=run_worker_async, args=(worker_b,), daemon=True)
thread_d = threading.Thread(target=run_worker_async, args=(worker_d,), daemon=True)
thread_b.start()
thread_d.start()
print(f"[OK] Workers B and D started in background threads")

# Wait for workers to register
print("[WAIT] Waiting 8s for workers to register and bridge to connect...")
time.sleep(8)

# Step 4: Verify workers are online
online_workers = leader.list_eligible_workers()
worker_names = [w["name"] for w in online_workers]
print(f"\n[OK] Eligible workers: {worker_names}")

if "B" not in worker_names or "D" not in worker_names:
    print("[FAIL] Workers B and D are not eligible!")
    print("[DEBUG] All agents in DB:")
    for a in bus.list_agents():
        print(f"  {a}")
    sys.exit(1)

# Step 5: Assign tasks
mission_id = f"pilot_{int(time.time())}"
print(f"\n[OK] Creating mission: {mission_id}")

task1 = leader.assign_task(
    prompt="What is 2^10? Reply with only the number.",
    mission_id=mission_id,
    priority=10
)
print(f"[OK] Task 1: {task1}")

task2 = leader.assign_task(
    prompt="What is 3^5? Reply with only the number.",
    mission_id=mission_id,
    priority=10
)
print(f"[OK] Task 2: {task2}")

# Step 6: Wait for results
print(f"\n[WAIT] Collecting results (timeout=120s)...")
print("       (Workers will inject prompts into Qwen, wait for answers, extract from DOM)")
results = leader.collect_results(timeout=120, mission_id=mission_id)
print(f"\n[OK] Collected {len(results)} results")

for r in results:
    agent = r.get("agent", "?")
    result_text = r.get("result", "")[:300]
    print(f"  - Agent {agent}: {result_text}")

# Step 7: Aggregate
if len(results) >= 1:
    summary = leader.aggregate_mission(mission_id)
    print(f"\n[OK] Mission aggregated:")
    print(f"  {summary}")
else:
    print(f"[WARN] No results collected")

print("\n" + "=" * 70)
print("STEP 3 COMPLETE")
print("=" * 70)
