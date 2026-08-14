"""Test progress tracking implementation (Design Decision #10)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from qwenmesh.mesh_bus import MessageBus


def test_progress_tracking():
    """Verify heartbeat and progress tracking work correctly."""
    print("Testing progress tracking implementation...\n")
    
    # Create a test bus
    bus = MessageBus("TEST_AGENT")
    
    # Test 1: Register agent
    print("1. Registering agent...")
    bus.register(role="worker", kind="test")
    agents = bus.list_agents()
    test_agent = next((a for a in agents if a["name"] == "TEST_AGENT"), None)
    assert test_agent is not None, "Agent not found after registration"
    assert test_agent["status"] == "online"
    print(f"   [OK] Agent registered: {test_agent['name']} (status: {test_agent['status']})")
    
    # Test 2: Basic heartbeat
    print("\n2. Sending basic heartbeat...")
    bus.heartbeat()
    progress = bus.get_agent_progress("TEST_AGENT")
    assert progress is not None
    assert progress["status"] == "online"
    assert progress["current_task"] is None
    print(f"   [OK] Heartbeat sent (status: {progress['status']})")
    
    # Test 3: Heartbeat with task info
    print("\n3. Sending heartbeat with current task...")
    bus.heartbeat(current_task="task-123", progress="Working on it")
    progress = bus.get_agent_progress("TEST_AGENT")
    assert progress["current_task"] == "task-123"
    assert progress["progress"] == "Working on it"
    print(f"   [OK] Task tracked: {progress['current_task']}")
    print(f"   [OK] Progress: {progress['progress']}")
    
    # Test 4: Structured progress update
    print("\n4. Sending structured progress update...")
    bus.send_progress(
        task_id="task-456",
        progress_pct="65%",
        current_action="Editing auth.js line 120"
    )
    progress = bus.get_agent_progress("TEST_AGENT")
    assert progress["current_task"] == "task-456"
    assert progress["progress_parsed"] is not None
    parsed = progress["progress_parsed"]
    assert parsed["task_id"] == "task-456"
    assert parsed["progress"] == "65%"
    assert parsed["current_action"] == "Editing auth.js line 120"
    print(f"   [OK] Structured progress sent:")
    print(f"     - Task ID: {parsed['task_id']}")
    print(f"     - Progress: {parsed['progress']}")
    print(f"     - Action: {parsed['current_action']}")
    
    # Test 5: Clear progress (idle)
    print("\n5. Clearing progress (idle state)...")
    bus.heartbeat(current_task=None, progress=None)
    progress = bus.get_agent_progress("TEST_AGENT")
    assert progress["current_task"] is None
    assert progress["progress"] is None
    print(f"   [OK] Progress cleared (idle)")
    
    # Test 6: List agents with progress
    print("\n6. Listing all agents with progress info...")
    agents = bus.list_agents()
    for agent in agents:
        name = agent["name"]
        status = agent["status"]
        task = agent.get("current_task") or "-"
        progress_str = agent.get("progress") or "-"
        print(f"   - {name}: status={status}, task={task}, progress={progress_str[:50]}")
    
    print("\n[SUCCESS] All progress tracking tests passed!")
    return True


if __name__ == "__main__":
    try:
        test_progress_tracking()
        sys.exit(0)
    except AssertionError as e:
        print(f"\n[FAIL] Test failed: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n[FAIL] Unexpected error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
