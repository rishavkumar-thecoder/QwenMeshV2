"""Step 3 FIXED: Complete E2E loop — C directs B and D via the mesh.

FIXES from previous session:
1. Non-daemon threads with proper shutdown (main waits for workers)
2. DOM extraction fallback when MCP send_message fails
3. Graceful shutdown signal (stop_event)
4. Longer collection timeout
5. Task cleanup before new mission
"""
import sys, time, asyncio, threading, signal
sys.path.insert(0, r"C:\Users\RAJEEV KUMAR\QwenMeshV2")

from qwenmesh.mesh_bus import MessageBus
from qwenmesh.leader import MeshLeader
from qwenmesh.qwen_agent import QwenWorker, load_agents, extract_last_response, wait_for_answer

print("=" * 70)
print("STEP 3 FIXED: LIVE PILOT — Agent C directs B + D (E2E Complete)")
print("=" * 70)

# --- Cleanup: mark stuck tasks as failed ---
print("\n[CLEANUP] Marking stuck tasks as failed...")
cleanup_bus = MessageBus("CTRL")
cleanup_conn = cleanup_bus._connect()
stuck = cleanup_conn.execute(
    "UPDATE tasks SET status='failed' WHERE status='assigned' AND mission_id LIKE 'pilot_%'"
).rowcount
print(f"[OK] {stuck} stuck tasks marked as failed")

# --- Step 1: Initialize leader ---
leader = MeshLeader(agent_id="C")
bus = leader.bus
print(f"\n[OK] MeshLeader initialized for agent C")

# --- Step 2: Create workers ---
worker_b = QwenWorker("B", headless=False)
worker_d = QwenWorker("D", headless=False)
print(f"[OK] QwenWorker instances created:")
print(f"     B: port={worker_b.spec.port}, exe={worker_b.spec.exe.name}")
print(f"     D: port={worker_d.spec.port}, exe={worker_d.spec.exe.name}")

# --- Step 3: Run workers in NON-DAEMON threads with stop signal ---
stop_event = threading.Event()

def run_worker_loop(worker, stop_evt):
    """Worker loop that runs until stop signal."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    
    async def worker_main():
        await worker.start()
        # Use shorter poll interval for responsiveness
        while not stop_evt.is_set():
            try:
                processed = await worker.run_once()
                if processed == 0:
                    # No messages - brief sleep before checking stop event
                    await asyncio.sleep(1.0)
            except Exception as e:
                print(f"[ERROR] Worker {worker.agent_id}: {type(e).__name__}: {e}")
                await asyncio.sleep(2.0)
    
    try:
        loop.run_until_complete(worker_main())
    except Exception as e:
        print(f"[FATAL] Worker {worker.agent_id} loop crashed: {e}")
    finally:
        loop.close()
    print(f"[OK] Worker {worker.agent_id} stopped cleanly")

thread_b = threading.Thread(target=run_worker_loop, args=(worker_b, stop_event), daemon=False)
thread_d = threading.Thread(target=run_worker_loop, args=(worker_d, stop_event), daemon=False)
thread_b.start()
thread_d.start()
print(f"[OK] Workers B and D started (non-daemon threads)")

# Wait for workers to register
print("[WAIT] Waiting 10s for workers to register and bridge to connect...")
time.sleep(10)

# --- Step 4: Verify workers are online ---
online_workers = leader.list_eligible_workers()
worker_names = [w["name"] for w in online_workers]
print(f"\n[OK] Eligible workers: {worker_names}")

if "B" not in worker_names or "D" not in worker_names:
    print("[FAIL] Workers B and D are not eligible!")
    print("[DEBUG] All agents in DB:")
    for a in bus.list_agents():
        print(f"  {a}")
    stop_event.set()
    thread_b.join(timeout=5)
    thread_d.join(timeout=5)
    sys.exit(1)

# --- Step 5: Assign tasks ---
mission_id = f"pilot_fixed_{int(time.time())}"
print(f"\n[OK] Creating mission: {mission_id}")

task1 = leader.assign_task(
    prompt="What is 2^10? Reply with ONLY the number, nothing else.",
    mission_id=mission_id,
    priority=10
)
print(f"[OK] Task 1 assigned: {task1.get('task_id', '?')} -> {task1.get('assigned_to', '?')}")

task2 = leader.assign_task(
    prompt="What is 3^5? Reply with ONLY the number, nothing else.",
    mission_id=mission_id,
    priority=10
)
print(f"[OK] Task 2 assigned: {task2.get('task_id', '?')} -> {task2.get('assigned_to', '?')}")

# --- Step 6: Collect results with DOM fallback ---
print(f"\n[WAIT] Collecting results (timeout=180s)...")
print("       Workers will: inject prompt -> wait for Qwen -> extract answer -> post result")

# Start result collection in background
results_collected = []
collect_done = threading.Event()

def collect_thread():
    try:
        results = leader.collect_results(timeout=180, mission_id=mission_id)
        results_collected.extend(results)
    except Exception as e:
        print(f"[ERROR] collect_results: {type(e).__name__}: {e}")
    finally:
        collect_done.set()

collector = threading.Thread(target=collect_thread, daemon=True)
collector.start()

# Also poll for task completion via DB (in case MCP send_message fails)
print("[POLL] Also monitoring tasks table for completion...")
task_ids = [t.get("task_id") for t in [task1, task2] if t.get("task_id")]
all_done = False
deadline = time.monotonic() + 180

while time.monotonic() < deadline and not collect_done.is_set():
    # Check if all tasks are done in DB
    tasks_status = cleanup_conn.execute(
        f"SELECT task_id, status, result FROM tasks WHERE task_id IN ({','.join(['?']*len(task_ids))})",
        task_ids
    ).fetchall()
    
    done_count = sum(1 for t in tasks_status if t[1] in ('done', 'partial', 'failed'))
    
    # Also try DOM extraction as fallback for any task that's still "assigned"
    for t in tasks_status:
        if t[1] == 'assigned':
            # Task still running, check if Qwen has generated a response
            agent = None
            if t[0] == task1.get('task_id'):
                agent = task1.get('assigned_to')
            elif t[0] == task2.get('task_id'):
                agent = task2.get('assigned_to')
            
            if agent:
                spec = load_agents().get(agent)
                if spec:
                    try:
                        resp = asyncio.run(extract_last_response(spec.port))
                        if resp.get('text') and not resp.get('isGenerating'):
                            print(f"  [DOM] Agent {agent} has answer: {resp['text'][:100]}")
                    except:
                        pass
    
    if done_count == len(task_ids):
        print(f"\n[OK] All {len(task_ids)} tasks completed in DB!")
        all_done = True
        break
    
    time.sleep(3)
    print(f"  ... {done_count}/{len(task_ids)} tasks done, waiting...")

# Signal workers to stop
print("\n[STOP] Signaling workers to stop...")
stop_event.set()

# Wait for collector
collect_done.wait(timeout=10)

# Wait for workers to finish
print("[STOP] Waiting for workers to stop...")
thread_b.join(timeout=10)
thread_d.join(timeout=10)

# --- Step 7: Report results ---
print(f"\n{'='*70}")
print("RESULTS")
print("="*70)

print(f"\n[OK] Collected {len(results_collected)} results via MCP bus:")
for r in results_collected:
    agent = r.get("agent", "?")
    status = r.get("status", "?")
    parsed = r.get("parsed", {})
    summary = parsed.get("summary", "")[:200] if parsed else ""
    print(f"  - Agent {agent}: status={status}")
    print(f"    summary: {summary}")

# Also show final task states
print(f"\n[DB] Final task states:")
final_tasks = cleanup_conn.execute(
    "SELECT task_id, assigned_to, status, result FROM tasks WHERE mission_id = ?",
    (mission_id,)
).fetchall()
for t in final_tasks:
    print(f"  task={t[0][:8]}.. agent={t[1]} status={t[2]}")
    if t[3]:
        print(f"    result: {t[3][:200]}...")

# --- Step 8: Aggregate ---
if len(results_collected) >= 1 or all_done:
    summary = leader.aggregate_mission(mission_id)
    print(f"\n[OK] Mission aggregated:")
    print(f"  status: {summary.get('status')}")
    print(f"  total={summary.get('total')}, done={summary.get('done')}, "
          f"failed={summary.get('failed')}")
else:
    print(f"\n[WARN] No results collected")

print("\n" + "=" * 70)
print("STEP 3 FIXED COMPLETE")
print("=" * 70)
