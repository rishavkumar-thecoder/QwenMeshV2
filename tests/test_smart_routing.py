"""Tests for Phase 8 features: Smart Routing, Retry Logic, Batch Dispatch, Queue Depth Viz."""
import json
import time
from pathlib import Path

import pytest

from qwenmesh.mesh_bus import MessageBus
from qwenmesh.leader import MeshLeader
from qwenmesh.status_panel import render_dashboard


@pytest.fixture
def bus(tmp_path: Path) -> MessageBus:
    """Create a test message bus."""
    db = tmp_path / "test_routing.db"
    return MessageBus("CTRL", db_path=db)


@pytest.fixture
def leader(bus: MessageBus) -> MeshLeader:
    """Create a leader with the test bus."""
    return MeshLeader("CTRL", bus)


@pytest.fixture
def workers(bus: MessageBus) -> list:
    """Register 3 online workers."""
    workers = []
    for name in ["PW1", "PW2", "PW3"]:
        w = MessageBus(name, db_path=bus.db_path)
        w.register(role="worker", kind="python")
        workers.append(w)
    return workers


class TestSmartRouting:
    """Test pick_worker with different strategies."""

    def test_pick_worker_least_busy(self, leader: MeshLeader, workers):
        """least_busy strategy picks worker with lowest load."""
        # Give PW1 some load by sending messages TO it
        leader.bus.send("PW1", "msg1", msg_type="task")
        leader.bus.send("PW1", "msg2", msg_type="task")
        # PW2 and PW3 have 0 load; PW2 should win alphabetically
        worker = leader.pick_worker(strategy="least_busy")
        assert worker == "PW2"

    def test_pick_worker_round_robin(self, leader: MeshLeader, workers):
        """round_robin cycles through workers."""
        picked = []
        for _ in range(6):
            w = leader.pick_worker(strategy="round_robin")
            picked.append(w)
        # Should cycle through all 3 workers twice
        assert picked == ["PW1", "PW2", "PW3", "PW1", "PW2", "PW3"]

    def test_pick_worker_random(self, leader: MeshLeader, workers):
        """random strategy picks a valid worker."""
        worker = leader.pick_worker(strategy="random")
        assert worker in ["PW1", "PW2", "PW3"]

    def test_pick_worker_with_kind_filter(self, bus: MessageBus, leader: MeshLeader, workers):
        """kind filter restricts to python or qwen agents."""
        # Add a qwen agent
        qw = MessageBus("A", db_path=bus.db_path)
        qw.register(role="worker", kind="qwen")
        
        python_worker = leader.pick_worker(kind="python")
        qwen_worker = leader.pick_worker(kind="qwen")
        
        assert python_worker in ["PW1", "PW2", "PW3"]
        assert qwen_worker == "A"

    def test_pick_worker_no_workers(self, bus: MessageBus):
        """Returns None when no workers available."""
        leader = MeshLeader("CTRL", bus)
        worker = leader.pick_worker()
        assert worker is None


class TestTaskRetry:
    """Test retry_task with feedback loop."""

    def test_retry_task_basic(self, leader: MeshLeader, workers):
        """Basic retry appends hint to prompt."""
        # Create a failed task
        task_id = leader.assign_task(
            prompt="Build feature X",
            mission_id="m1"
        )["task_id"]
        
        # Mark it as failed
        leader.bus.update_task(task_id, status="failed")
        
        # Retry with hint
        result = leader.retry_task(task_id, hint="Tests are failing")
        
        assert result["status"] == "retried"
        assert result["attempt"] == 1
        assert result["hint"] == "Tests are failing"
        
        # Check prompt was updated with feedback
        task = leader.bus.get_task(task_id)
        assert "FEEDBACK FROM PREVIOUS ATTEMPT" in task["prompt"]
        assert "Tests are failing" in task["prompt"]

    def test_retry_task_increments_attempt(self, leader: MeshLeader, workers):
        """Each retry increments the attempt counter."""
        task_id = leader.assign_task(prompt="Build feature X")["task_id"]
        leader.bus.update_task(task_id, status="failed")
        
        r1 = leader.retry_task(task_id, hint="Try 1")
        assert r1["attempt"] == 1
        
        leader.bus.update_task(task_id, status="failed")
        r2 = leader.retry_task(task_id, hint="Try 2")
        assert r2["attempt"] == 2

    def test_retry_task_max_attempts(self, leader: MeshLeader, workers):
        """Stops retrying after max_attempts."""
        task_id = leader.assign_task(prompt="Build feature X")["task_id"]
        
        # Retry 3 times (default max)
        for i in range(3):
            leader.bus.update_task(task_id, status="failed")
            result = leader.retry_task(task_id, hint=f"Try {i+1}")
            assert result["status"] == "retried"
        
        # 4th retry should fail
        leader.bus.update_task(task_id, status="failed")
        result = leader.retry_task(task_id, hint="Try 4")
        assert result["status"] == "max_retries"

    def test_retry_task_not_found(self, leader: MeshLeader):
        """Returns no_task for non-existent task."""
        result = leader.retry_task("nonexistent_task")
        assert result["status"] == "no_task"

    def test_retry_task_no_workers(self, bus: MessageBus):
        """Returns no_workers when no workers online."""
        leader = MeshLeader("CTRL", bus)
        # Record a task without registering workers
        bus.record_task("t1", "Do something", assigned_to="")
        result = leader.retry_task("t1", hint="Try again")
        assert result["status"] == "no_workers"


class TestBatchDispatch:
    """Test dispatch_batch with smart routing."""

    def test_dispatch_batch_basic(self, leader: MeshLeader, workers):
        """Batch dispatch assigns tasks to workers."""
        tasks = [
            {"prompt": "Task 1"},
            {"prompt": "Task 2"},
            {"prompt": "Task 3"},
        ]
        result = leader.dispatch_batch(tasks, mission_id="m1")
        
        assert result["total_dispatched"] == 3
        assert result["total_queued"] == 0
        assert result["total_skipped"] == 0
        assert len(result["dispatched"]) == 3

    def test_dispatch_batch_round_robin(self, leader: MeshLeader, workers):
        """Round-robin distributes evenly across workers."""
        tasks = [{"prompt": f"Task {i}"} for i in range(6)]
        result = leader.dispatch_batch(tasks, mission_id="m1", strategy="round_robin")
        
        assert result["total_dispatched"] == 6
        # Count per worker
        worker_counts = {}
        for d in result["dispatched"]:
            w = d["assigned_to"]
            worker_counts[w] = worker_counts.get(w, 0) + 1
        # Each worker should get exactly 2 tasks
        assert all(c == 2 for c in worker_counts.values())

    def test_dispatch_batch_least_busy(self, leader: MeshLeader, workers):
        """Least-busy distributes load evenly."""
        # Give PW1 some initial load
        workers[0].send("CTRL", "existing", msg_type="task")
        
        tasks = [{"prompt": f"Task {i}"} for i in range(3)]
        result = leader.dispatch_batch(tasks, mission_id="m1", strategy="least_busy")
        
        assert result["total_dispatched"] == 3
        # Should not dump all on PW1 (which already has load)
        assigned_to_pw1 = sum(1 for d in result["dispatched"] if d["assigned_to"] == "PW1")
        assert assigned_to_pw1 <= 1  # At most 1 new task to PW1

    def test_dispatch_batch_no_workers(self, bus: MessageBus):
        """Returns skipped when no workers available."""
        leader = MeshLeader("CTRL", bus)
        tasks = [{"prompt": "Task 1"}, {"prompt": "Task 2"}]
        result = leader.dispatch_batch(tasks)
        
        assert result["total_dispatched"] == 0
        assert result["total_skipped"] == 2

    def test_dispatch_batch_load_tracking(self, leader: MeshLeader, workers):
        """Tracks total load before and after batch."""
        tasks = [{"prompt": f"Task {i}"} for i in range(3)]
        result = leader.dispatch_batch(tasks)
        
        assert result["total_load_before"] == 0
        assert result["total_load_after"] >= 3  # At least 3 new tasks

    def test_dispatch_batch_file_locks(self, leader: MeshLeader, workers):
        """Tasks with locked files get queued when locked by ANOTHER agent."""
        # Have a different agent (not CTRL) lock the file
        other = MessageBus("OTHER", db_path=leader.bus.db_path)
        other.acquire_lock("src/locked.js", ttl_seconds=60)
        
        tasks = [
            {"prompt": "Task 1", "files": ["src/locked.js"]},
            {"prompt": "Task 2", "files": ["src/free.js"]},
        ]
        result = leader.dispatch_batch(tasks)
        
        assert result["total_queued"] == 1  # Task 1 queued
        assert result["total_dispatched"] == 1  # Task 2 dispatched


class TestQueueDepthVisualization:
    """Test queue depth visualization in status panel."""

    def test_dashboard_shows_queue_depth(self, bus: MessageBus, workers):
        """Dashboard shows per-agent queue breakdown."""
        # Create some messages
        bus.send("PW1", "msg1", msg_type="task")
        bus.send("PW1", "msg2", msg_type="task")
        bus.send("PW2", "msg3", msg_type="task")
        
        output = render_dashboard(bus, use_color=False)
        
        assert "QUEUE DEPTH PER AGENT" in output
        assert "PW1" in output
        assert "PW2" in output
        assert "Pending" in output

    def test_dashboard_queue_breakdown(self, bus: MessageBus, workers):
        """Dashboard shows pending/delivered/acked counts."""
        # Send and receive to create different statuses
        bus.send("PW1", "msg1", msg_type="task")
        bus.send("PW1", "msg2", msg_type="task")
        
        # PW1 receives one (becomes delivered)
        pw1 = MessageBus("PW1", db_path=bus.db_path)
        pw1.receive(limit=1)
        
        output = render_dashboard(bus, use_color=False)
        
        # Should show the breakdown
        assert "Delivered" in output or "delivered" in output.lower()
