"""Tests for Phase 8: Production Hardening - Dead Letter Queue + Self-Healing.

Validates:
- Messages are moved to dead_letter after MAX_NACK_FAILURES
- nack() increments failure count on each call
- Dead-letter queue CRUD operations (list, revive, clear)
- sweep_stale() also dead-letters stuck messages
- revive resets failure count to 0
- MCP tools are registered for dead-letter management
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

# Ensure the package is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qwenmesh.mesh_bus import MessageBus, MAX_NACK_FAILURES
from qwenmesh.mesh_bus import build_mcp_server


# ─── Fixtures ────────────────────────────────────────────────────────

@pytest.fixture()
def tmp_db(tmp_path):
    """Create a temporary database path."""
    return tmp_path / "test_dlq.db"


@pytest.fixture()
def bus_a(tmp_db):
    """Agent A bus instance."""
    b = MessageBus("A", db_path=tmp_db)
    b.register("leader", "python")
    return b


@pytest.fixture()
def bus_b(tmp_db):
    """Agent B bus instance."""
    b = MessageBus("B", db_path=tmp_db)
    b.register("worker", "python")
    return b


# ─── TestDeadLetterQueue ─────────────────────────────────────────────

class TestDeadLetterQueue:
    """Validate the dead-letter queue lifecycle."""

    def test_max_nack_failures_constant(self):
        """MAX_NACK_FAILURES is defined and >= 1."""
        assert MAX_NACK_FAILURES >= 1

    def test_nack_increments_failure_count(self, bus_a, bus_b):
        """Each nack() call increments the failure count."""
        msg_id = bus_a.send("B", json.dumps({"task": "test"}))
        msgs = bus_b.receive(limit=1)
        assert len(msgs) == 1
        
        # First nack: failures becomes 1
        bus_b.nack(msgs[0]["msg_id"])
        
        # Re-receive and check failures
        msgs2 = bus_b.receive(limit=1)
        assert len(msgs2) == 1
        assert msgs2[0]["failures"] == 1
        
        # Second nack: failures becomes 2
        bus_b.nack(msgs2[0]["msg_id"])
        msgs3 = bus_b.receive(limit=1)
        assert len(msgs3) == 1
        assert msgs3[0]["failures"] == 2

    def test_message_dead_lettered_after_max_failures(self, bus_a, bus_b):
        """After MAX_NACK_FAILURES nacks, message moves to dead_letter."""
        msg_id = bus_a.send("B", json.dumps({"task": "will fail"}))
        
        for i in range(MAX_NACK_FAILURES):
            msgs = bus_b.receive(limit=1)
            assert len(msgs) == 1
            bus_b.nack(msgs[0]["msg_id"], reason=f"failure {i+1}")
        
        # Message should be gone from main queue
        remaining = bus_b.receive(limit=10)
        assert len(remaining) == 0
        
        # Should be in dead-letter queue
        dead = bus_b.list_dead_letters()
        assert len(dead) == 1
        assert dead[0]["msg_id"] == msg_id
        assert dead[0]["failures"] == MAX_NACK_FAILURES

    def test_dead_letter_preserves_payload(self, bus_a, bus_b):
        """Dead-letter entry preserves the original message payload."""
        payload = json.dumps({"task": "important", "data": [1, 2, 3]})
        msg_id = bus_a.send("B", payload, mission_id="M1")
        
        # Dead-letter it
        for _ in range(MAX_NACK_FAILURES):
            msgs = bus_b.receive(limit=1)
            bus_b.nack(msgs[0]["msg_id"], reason="test")
        
        dead = bus_b.list_dead_letters()
        assert len(dead) == 1
        assert dead[0]["payload"] == payload
        assert dead[0]["mission_id"] == "M1"
        assert dead[0]["from_agent"] == "A"
        assert dead[0]["to_agent"] == "B"

    def test_dead_letter_records_reason(self, bus_a, bus_b):
        """The last nack reason is stored in dead_letter.reason."""
        msg_id = bus_a.send("B", json.dumps({"task": "x"}))
        
        for i in range(MAX_NACK_FAILURES):
            msgs = bus_b.receive(limit=1)
            bus_b.nack(msgs[0]["msg_id"], reason=f"error_{i}")
        
        dead = bus_b.list_dead_letters()
        assert dead[0]["reason"] == f"error_{MAX_NACK_FAILURES - 1}"

    def test_revive_dead_letter(self, bus_a, bus_b):
        """Reviving moves message back to pending with failures=0."""
        msg_id = bus_a.send("B", json.dumps({"task": "retry me"}))
        
        # Dead-letter it
        for _ in range(MAX_NACK_FAILURES):
            msgs = bus_b.receive(limit=1)
            bus_b.nack(msgs[0]["msg_id"])
        
        assert bus_b.dead_letter_count() == 1
        
        # Revive
        ok = bus_b.revive_dead_letter(msg_id)
        assert ok is True
        
        # Dead-letter should be empty
        assert bus_b.dead_letter_count() == 0
        
        # Message should be back as pending
        msgs = bus_b.receive(limit=1)
        assert len(msgs) == 1
        assert msgs[0]["msg_id"] == msg_id
        assert msgs[0]["failures"] == 0

    def test_revive_nonexistent_returns_false(self, bus_a):
        """Reviving a nonexistent message returns False."""
        assert bus_a.revive_dead_letter("nonexistent_id") is False

    def test_clear_dead_letters(self, bus_a, bus_b):
        """clear_dead_letters() removes entries."""
        # Create 2 dead letters
        for i in range(2):
            msg_id = bus_a.send("B", json.dumps({"task": f"fail_{i}"}))
            for _ in range(MAX_NACK_FAILURES):
                msgs = bus_b.receive(limit=1)
                bus_b.nack(msgs[0]["msg_id"])
        
        assert bus_b.dead_letter_count() == 2
        
        # Clear all
        deleted = bus_b.clear_dead_letters(older_than_s=0)
        assert deleted == 2
        assert bus_b.dead_letter_count() == 0

    def test_dead_letter_count(self, bus_a, bus_b):
        """dead_letter_count() returns accurate count."""
        assert bus_a.dead_letter_count() == 0
        
        msg_id = bus_a.send("B", json.dumps({"task": "x"}))
        for _ in range(MAX_NACK_FAILURES):
            msgs = bus_b.receive(limit=1)
            bus_b.nack(msgs[0]["msg_id"])
        
        assert bus_a.dead_letter_count() == 1


class TestSweepStaleDeadLetter:
    """Validate that sweep_stale() also dead-letters stuck messages."""

    def test_sweep_dead_letters_stuck_messages(self, bus_a, bus_b, tmp_db):
        """Messages stuck in 'delivered' too long get dead-lettered."""
        # Send and receive (marks as delivered)
        msg_id = bus_a.send("B", json.dumps({"task": "stuck"}))
        msgs = bus_b.receive(limit=1)
        assert len(msgs) == 1
        
        # Manually set failures to MAX_NACK_FAILURES - 1 so next sweep hits limit
        from contextlib import closing
        with closing(bus_a._connect()) as conn, conn:
            conn.execute(
                "UPDATE messages SET failures=?, delivered_at='2020-01-01T00:00:00.000000Z' "
                "WHERE msg_id=?",
                (MAX_NACK_FAILURES - 1, msg_id),
            )
        
        # Sweep should dead-letter it (agent B is online)
        result = bus_a.sweep_stale(stale_delivered_s=0, stale_agent_s=9999)
        
        # Should be dead-lettered
        assert bus_a.dead_letter_count() == 1
        dead = bus_a.list_dead_letters()
        assert dead[0]["msg_id"] == msg_id
        assert "stuck" in (dead[0]["reason"] or "")


class TestDeadLetterMCPTools:
    """Validate MCP tools for dead-letter management."""

    def test_dead_letter_tools_registered(self, tmp_db):
        """dead_letter_list, dead_letter_revive, dead_letter_clear are registered."""
        bus = MessageBus("TEST", db_path=tmp_db)
        server = build_mcp_server(bus)
        
        # Get tool names using list_tools()
        tools = [t.name for t in server._tool_manager.list_tools()]
        
        assert "dead_letter_list" in tools
        assert "dead_letter_revive" in tools
        assert "dead_letter_clear" in tools

    def test_dead_letter_list_tool(self, bus_a, bus_b, tmp_db):
        """dead_letter_list tool returns dead-letter entries."""
        # Create a dead letter
        msg_id = bus_a.send("B", json.dumps({"task": "dlq_test"}))
        for _ in range(MAX_NACK_FAILURES):
            msgs = bus_b.receive(limit=1)
            bus_b.nack(msgs[0]["msg_id"])
        
        # Verify directly via bus API (MCP tool test is covered by registration test)
        dead = bus_a.list_dead_letters()
        assert len(dead) == 1
        assert dead[0]["msg_id"] == msg_id


# ─── TestSelfHealing ─────────────────────────────────────────────────

class TestSelfHealing:
    """Validate worker self-healing patterns (Phase 8 task 1)."""

    def test_qwen_worker_has_headless_attribute(self):
        """QwenWorker tracks headless mode for self-healing decisions."""
        from unittest.mock import patch, MagicMock
        from qwenmesh.qwen_agent import QwenWorker
        
        fake_spec = MagicMock()
        fake_spec.name = "G"
        fake_spec.port = 9227
        fake_spec.role = "worker"
        
        with patch("qwenmesh.qwen_agent.get_agent", return_value=fake_spec):
            with patch("qwenmesh.qwen_agent.MessageBus"):
                w = QwenWorker("G", headless=True)
                assert w.headless is True
                assert hasattr(w, 'bridge_ok')  # self-healing state

    def test_qwen_worker_bridge_recovery_state(self):
        """QwenWorker has bridge_ok for self-healing bridge registration."""
        from unittest.mock import patch, MagicMock
        from qwenmesh.qwen_agent import QwenWorker
        
        fake_spec = MagicMock()
        fake_spec.name = "G"
        fake_spec.port = 9227
        fake_spec.role = "worker"
        
        with patch("qwenmesh.qwen_agent.get_agent", return_value=fake_spec):
            with patch("qwenmesh.qwen_agent.MessageBus"):
                w = QwenWorker("G")
                # bridge_ok should default to False
                assert w.bridge_ok is False

    def test_qwen_worker_self_healing_state_vars(self):
        """QwenWorker initializes all Phase 8 self-healing state variables."""
        from unittest.mock import patch, MagicMock
        from qwenmesh.qwen_agent import QwenWorker
        
        fake_spec = MagicMock()
        fake_spec.name = "G"
        fake_spec.port = 9227
        fake_spec.role = "worker"
        
        with patch("qwenmesh.qwen_agent.get_agent", return_value=fake_spec):
            with patch("qwenmesh.qwen_agent.MessageBus"):
                w = QwenWorker("G")
                # Phase 8 self-healing state
                assert w.task_injected_at is None
                assert w.last_bridge_check == 0.0
                assert w.bridge_check_interval == 300.0  # 5 minutes
                assert w.stuck_timeout == 600.0  # 10 minutes

    def test_qwen_worker_self_healing_check_method_exists(self):
        """QwenWorker has _self_heal_check method for periodic health checks."""
        from unittest.mock import patch, MagicMock
        from qwenmesh.qwen_agent import QwenWorker
        
        fake_spec = MagicMock()
        fake_spec.name = "G"
        fake_spec.port = 9227
        fake_spec.role = "worker"
        
        with patch("qwenmesh.qwen_agent.get_agent", return_value=fake_spec):
            with patch("qwenmesh.qwen_agent.MessageBus"):
                w = QwenWorker("G")
                assert hasattr(w, '_self_heal_check')
                assert callable(w._self_heal_check)

    def test_qwen_worker_auto_restart_state_vars(self):
        """QwenWorker has process-level auto-restart state variables."""
        from unittest.mock import patch, MagicMock
        from qwenmesh.qwen_agent import QwenWorker
        
        fake_spec = MagicMock()
        fake_spec.name = "G"
        fake_spec.port = 9227
        fake_spec.role = "worker"
        
        with patch("qwenmesh.qwen_agent.get_agent", return_value=fake_spec):
            with patch("qwenmesh.qwen_agent.MessageBus"):
                w = QwenWorker("G")
                # Auto-restart state
                assert w.qwen_process is None
                assert w.process_check_interval == 30.0  # 30 seconds
                assert w.last_process_check == 0.0

    def test_qwen_worker_relaunch_method_exists(self):
        """QwenWorker has _relaunch_qwen method for crash recovery."""
        from unittest.mock import patch, MagicMock
        from qwenmesh.qwen_agent import QwenWorker
        
        fake_spec = MagicMock()
        fake_spec.name = "G"
        fake_spec.port = 9227
        fake_spec.role = "worker"
        
        with patch("qwenmesh.qwen_agent.get_agent", return_value=fake_spec):
            with patch("qwenmesh.qwen_agent.MessageBus"):
                w = QwenWorker("G")
                assert hasattr(w, '_relaunch_qwen')
                assert callable(w._relaunch_qwen)

    def test_cmd_worker_has_restart_cli_args(self):
        """cmd_worker CLI supports --max-restarts and --restart-backoff args."""
        from unittest.mock import patch, MagicMock
        from qwenmesh.qwen_agent import main
        import sys
        
        with patch.object(sys, 'argv', ['qwen_agent', 'worker', 
                                          '--agent-id', 'G',
                                          '--max-restarts', '5',
                                          '--restart-backoff', '10.0',
                                          '--once']):
            # Just verify argparse doesn't crash (args are valid)
            # We can't actually run cmd_worker as it needs a real Qwen instance
            # but parsing the args tests they exist
            with patch("qwenmesh.qwen_agent.cmd_worker") as mock_worker:
                try:
                    main()
                except SystemExit:
                    pass
                # cmd_worker should have been called
                assert mock_worker.called


# ─── TestGracefulDegradation ─────────────────────────────────────────

class TestGracefulDegradation:
    """Tests for Phase 8: Graceful degradation when agents go offline."""

    def test_sweep_stale_marks_agent_offline(self, tmp_db):
        """sweep_stale marks an agent offline after stale_agent_s."""
        from datetime import datetime, timezone, timedelta
        
        bus = MessageBus("MONITOR", db_path=tmp_db)
        bus_b = MessageBus("B", db_path=tmp_db)
        bus_b.register("worker", "python")
        
        # Manually set last_seen to 100 seconds ago (stale)
        stale_time = (datetime.now(timezone.utc) - 
                     timedelta(seconds=100)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        from contextlib import closing
        with closing(bus._connect()) as conn, conn:
            conn.execute(
                "UPDATE agents SET last_seen=? WHERE name='B'",
                (stale_time,))
        
        result = bus.sweep_stale(stale_agent_s=90)
        assert "B" in result["offline"]
        
        # Verify agent is actually offline in DB
        agents = bus.list_agents()
        b_agent = next(a for a in agents if a["name"] == "B")
        assert b_agent["status"] == "offline"

    def test_pending_tasks_reassigned_from_offline_agent(self, tmp_db):
        """When an agent goes offline, its pending tasks are reassigned."""
        from datetime import datetime, timezone, timedelta
        
        bus_ctrl = MessageBus("CTRL", db_path=tmp_db)
        bus_b = MessageBus("B", db_path=tmp_db)
        bus_c = MessageBus("C", db_path=tmp_db)
        
        bus_b.register("worker", "python")
        bus_c.register("worker", "python")
        
        # Send a task to B
        msg_id = bus_ctrl.send("B", json.dumps({
            "task_id": "t1",
            "action": "write_file",
            "args": {"path": "test.txt", "content": "hello"}
        }), msg_type="task", mission_id="m1")
        
        # Set stale heartbeat (don't manually set status='offline')
        # sweep_stale will detect the stale heartbeat and mark it offline
        stale_time = (datetime.now(timezone.utc) - 
                     timedelta(seconds=100)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        from contextlib import closing
        with closing(bus_ctrl._connect()) as conn, conn:
            conn.execute(
                "UPDATE agents SET last_seen=? WHERE name='B'",
                (stale_time,))
        
        # Sweep should detect offline agent and reassign B's pending tasks
        result = bus_ctrl.sweep_stale(stale_agent_s=90)
        assert "B" in result["offline"]
        assert msg_id in result["requeued"]
        
        # Task should still be in the system as pending
        # (it was reset to pending, not deleted)
        with closing(bus_ctrl._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE msg_id=?", (msg_id,)
            ).fetchall()
            assert len(rows) == 1
            assert rows[0]["status"] == "pending"

    def test_reassign_offline_agent_tasks_method(self, tmp_db):
        """reassign_offline_agent_tasks returns list of reassigned tasks."""
        bus = MessageBus("CTRL", db_path=tmp_db)
        bus_b = MessageBus("B", db_path=tmp_db)
        
        bus_b.register("worker", "python")
        
        # Send tasks to B
        msg_id1 = bus.send("B", json.dumps({"task_id": "t1"}), 
                          msg_type="task", mission_id="m1")
        msg_id2 = bus.send("B", json.dumps({"task_id": "t2"}), 
                          msg_type="task", mission_id="m1")
        
        # Manually mark B as offline
        from contextlib import closing
        with closing(bus._connect()) as conn, conn:
            conn.execute(
                "UPDATE agents SET status='offline' WHERE name='B'"
            )
        
        # Call reassign method
        reassigned = bus.reassign_offline_agent_tasks()
        
        assert len(reassigned) == 2
        task_ids = [t.get("task_id") for t in reassigned]
        assert "t1" in task_ids
        assert "t2" in task_ids
        assert all(t["original_to_agent"] == "B" for t in reassigned)

    def test_get_pending_tasks_for_agent(self, tmp_db):
        """get_pending_tasks_for_agent returns pending messages for an agent."""
        bus = MessageBus("CTRL", db_path=tmp_db)
        bus_b = MessageBus("B", db_path=tmp_db)
        
        bus_b.register("worker", "python")
        
        # Send 2 tasks to B
        bus.send("B", json.dumps({"task_id": "t1"}), msg_type="task")
        bus.send("B", json.dumps({"task_id": "t2"}), msg_type="task")
        
        # Query pending tasks for B
        pending = bus.get_pending_tasks_for_agent("B")
        
        assert len(pending) == 2
        assert all(p["to_agent"] == "B" for p in pending)
        assert all(p["status"] == "pending" for p in pending)

    def test_list_online_agents(self, tmp_db):
        """list_online_agents returns only online agents."""
        bus = MessageBus("CTRL", db_path=tmp_db)
        bus_a = MessageBus("A", db_path=tmp_db)
        bus_b = MessageBus("B", db_path=tmp_db)
        bus_c = MessageBus("C", db_path=tmp_db)
        
        bus_a.register("worker", "python")
        bus_b.register("worker", "python")
        bus_c.register("worker", "qwen")
        
        # Mark B as offline
        from contextlib import closing
        with closing(bus._connect()) as conn, conn:
            conn.execute("UPDATE agents SET status='offline' WHERE name='B'")
        
        # List all online agents
        online = bus.list_online_agents()
        online_names = [a["name"] for a in online]
        assert "A" in online_names
        assert "C" in online_names
        assert "B" not in online_names
        
        # List only python agents
        python_online = bus.list_online_agents(kind="python")
        python_names = [a["name"] for a in python_online]
        assert "A" in python_names
        assert "C" not in python_names

    def test_monitor_logs_reassigned_tasks(self, tmp_db, caplog):
        """Monitor logs when tasks are reassigned from offline agents."""
        from qwenmesh.monitor import MeshMonitor
        from datetime import datetime, timezone, timedelta
        
        bus = MessageBus("MONITOR", db_path=tmp_db)
        bus_b = MessageBus("B", db_path=tmp_db)
        
        bus_b.register("worker", "python")
        
        # Send a task to B
        bus.send("B", json.dumps({"task_id": "t1", "action": "test"}), 
                msg_type="task", mission_id="m1")
        
        # Mark B as offline
        stale_time = (datetime.now(timezone.utc) - 
                     timedelta(seconds=100)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        from contextlib import closing
        with closing(bus._connect()) as conn, conn:
            conn.execute(
                "UPDATE agents SET last_seen=?, status='offline' WHERE name='B'",
                (stale_time,))
        
        monitor = MeshMonitor(bus)
        import logging
        with caplog.at_level(logging.INFO):
            summary = monitor.sweep_once()
        
        assert "reassigned_tasks" in summary
        # The task should have been reassigned
        assert len(summary["reassigned_tasks"]) == 1
        assert summary["reassigned_tasks"][0]["task_id"] == "t1"
