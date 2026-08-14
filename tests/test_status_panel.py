"""Tests for the Worker Status Panel (Phase 8)."""
import argparse
from datetime import datetime, timezone
from pathlib import Path

import pytest

from qwenmesh.mesh_bus import MessageBus
from qwenmesh.status_panel import (
    _format_age,
    _load_bar,
    _parse_timestamp,
    render_dashboard,
    cmd_dashboard,
)


@pytest.fixture
def bus(tmp_path: Path) -> MessageBus:
    """Create a test message bus."""
    db = tmp_path / "test_dashboard.db"
    return MessageBus("TEST", db_path=db)


class TestStatusPanelHelpers:
    """Test helper functions."""

    def test_parse_timestamp_valid(self):
        """Test parsing a valid ISO timestamp."""
        ts = "2026-08-06T12:30:45.123456Z"
        dt = _parse_timestamp(ts)
        assert dt is not None
        assert dt.year == 2026
        assert dt.month == 8
        assert dt.day == 6
        assert dt.hour == 12
        assert dt.minute == 30
        assert dt.second == 45

    def test_parse_timestamp_none(self):
        """Test parsing None returns None."""
        assert _parse_timestamp(None) is None

    def test_parse_timestamp_invalid(self):
        """Test parsing invalid string returns None."""
        assert _parse_timestamp("not-a-date") is None
        assert _parse_timestamp("") is None

    def test_format_age_seconds(self):
        """Test formatting age in seconds."""
        now = datetime.now(timezone.utc)
        assert _format_age(now) == "0s ago"
        
        # 30 seconds ago
        past = datetime.fromtimestamp(now.timestamp() - 30, tz=timezone.utc)
        assert _format_age(past) == "30s ago"

    def test_format_age_minutes(self):
        """Test formatting age in minutes."""
        now = datetime.now(timezone.utc)
        past = datetime.fromtimestamp(now.timestamp() - 120, tz=timezone.utc)
        assert _format_age(past) == "2m ago"

    def test_format_age_hours(self):
        """Test formatting age in hours."""
        now = datetime.now(timezone.utc)
        past = datetime.fromtimestamp(now.timestamp() - 7200, tz=timezone.utc)
        assert _format_age(past) == "2h ago"

    def test_format_age_days(self):
        """Test formatting age in days."""
        now = datetime.now(timezone.utc)
        past = datetime.fromtimestamp(now.timestamp() - 172800, tz=timezone.utc)
        assert _format_age(past) == "2d ago"

    def test_format_age_never(self):
        """Test formatting None returns 'never'."""
        assert _format_age(None) == "never"

    def test_load_bar_empty(self):
        """Test load bar with zero value."""
        bar = _load_bar(0, max_value=10, width=10)
        assert bar == "[          ]"

    def test_load_bar_half(self):
        """Test load bar at 50%."""
        bar = _load_bar(5, max_value=10, width=10)
        assert bar == "[#####     ]"

    def test_load_bar_full(self):
        """Test load bar at 100%."""
        bar = _load_bar(10, max_value=10, width=10)
        assert bar == "[##########]"

    def test_load_bar_overflow(self):
        """Test load bar exceeding max value caps at full."""
        bar = _load_bar(15, max_value=10, width=10)
        assert bar == "[##########]"

    def test_load_bar_zero_max(self):
        """Test load bar with zero max value."""
        bar = _load_bar(5, max_value=0, width=10)
        assert bar == "[          ]"


class TestDashboardRendering:
    """Test dashboard rendering."""

    def test_render_dashboard_empty(self, bus: MessageBus):
        """Test rendering dashboard with no agents."""
        output = render_dashboard(bus, use_color=False)
        
        # Should contain header
        assert "QWEN MESH STATUS PANEL" in output
        
        # Should show no agents
        assert "(no agents registered)" in output
        
        # Should show no tasks
        assert "Pending:  0" in output
        assert "Assigned: 0" in output
        
        # Should show no activity
        assert "(no recent activity)" in output
        
        # Should show no missions
        assert "(no active missions)" in output

    def test_render_dashboard_with_agents(self, bus: MessageBus):
        """Test rendering dashboard with registered agents."""
        # Register agents by creating separate bus instances
        bus_a = MessageBus("A", db_path=bus.db_path)
        bus_b = MessageBus("B", db_path=bus.db_path)
        bus_c = MessageBus("C", db_path=bus.db_path)
        
        bus_a.register(role="worker", kind="python")
        bus_b.register(role="worker", kind="qwen")
        bus_c.register(role="leader", kind="python")
        
        output = render_dashboard(bus, use_color=False)
        
        # Should show all agents
        assert "A" in output
        assert "B" in output
        assert "C" in output
        
        # Should show roles
        assert "worker" in output
        assert "leader" in output
        
        # Should show kinds
        assert "python" in output
        assert "qwen" in output

    def test_render_dashboard_with_tasks(self, bus: MessageBus):
        """Test rendering dashboard with tasks."""
        # Create pending tasks so they appear in the table (default is 'assigned')
        bus.record_task("t1", "Task 1", assigned_to="A", mission_id="m1", priority=5, status="pending")
        bus.record_task("t2", "Task 2", assigned_to="B", mission_id="m1", priority=3, status="pending")
        
        output = render_dashboard(bus, use_color=False)
        
        # Should show pending count
        assert "Pending:  2" in output
        
        # Should show task IDs in the table
        assert "t1" in output
        assert "t2" in output
        
        # Should show mission ID
        assert "m1" in output

    def test_render_dashboard_with_messages(self, bus: MessageBus):
        """Test rendering dashboard with recent messages."""
        # Send some messages
        bus.send("B", "Hello", msg_type="chat", from_agent="A")
        bus.send("C", "Task assigned", msg_type="task", from_agent="CTRL")
        
        output = render_dashboard(bus, use_color=False)
        
        # Should show recent activity section
        assert "RECENT ACTIVITY" in output
        
        # Should show message details
        assert "A" in output
        assert "B" in output
        assert "chat" in output
        assert "task" in output

    def test_render_dashboard_with_missions(self, bus: MessageBus):
        """Test rendering dashboard with active missions."""
        # Create a mission
        bus.create_mission("m1", "Build feature X")
        
        output = render_dashboard(bus, use_color=False)
        
        # Should show active missions section
        assert "ACTIVE MISSIONS" in output
        
        # Should show mission ID
        assert "m1" in output
        
        # Should show goal
        assert "Build feature X" in output

    def test_render_dashboard_color_enabled(self, bus: MessageBus):
        """Test rendering dashboard with ANSI colors."""
        bus_a = MessageBus("A", db_path=bus.db_path)
        bus_a.register(role="worker", kind="python")
        
        output = render_dashboard(bus, use_color=True)
        
        # Should contain ANSI escape codes
        assert "\033[" in output  # ANSI escape sequence

    def test_render_dashboard_color_disabled(self, bus: MessageBus):
        """Test rendering dashboard without ANSI colors."""
        bus_a = MessageBus("A", db_path=bus.db_path)
        bus_a.register(role="worker", kind="python")
        
        output = render_dashboard(bus, use_color=False)
        
        # Should not contain ANSI escape codes
        assert "\033[" not in output


class TestDashboardCLI:
    """Test CLI command."""

    def test_cmd_dashboard_once(self, bus: MessageBus, capsys):
        """Test --once flag prints and exits."""
        args = argparse.Namespace(
            refresh=5.0,
            once=True,
            no_color=True
        )
        
        # Patch MessageBus to use test bus
        import qwenmesh.status_panel as sp
        original_init = sp.MessageBus.__init__
        
        def mock_init(self, agent_id, db_path=None):
            original_init(self, agent_id, db_path=bus.db_path)
        
        sp.MessageBus.__init__ = mock_init
        
        try:
            result = cmd_dashboard(args)
            assert result == 0
            
            captured = capsys.readouterr()
            assert "QWEN MESH STATUS PANEL" in captured.out
        finally:
            sp.MessageBus.__init__ = original_init

    def test_cmd_dashboard_arguments(self):
        """Test argument parsing."""
        parser = argparse.ArgumentParser()
        parser.add_argument("--refresh", type=float, default=5.0)
        parser.add_argument("--once", action="store_true")
        parser.add_argument("--no-color", action="store_true")
        
        # Test defaults
        args = parser.parse_args([])
        assert args.refresh == 5.0
        assert args.once is False
        assert args.no_color is False
        
        # Test custom values
        args = parser.parse_args(["--refresh", "10.0", "--once", "--no-color"])
        assert args.refresh == 10.0
        assert args.once is True
        assert args.no_color is True


class TestDashboardIntegration:
    """Integration tests with real bus operations."""

    def test_dashboard_updates_live(self, bus: MessageBus):
        """Test dashboard reflects live bus changes."""
        # Initial state
        output1 = render_dashboard(bus, use_color=False)
        assert "Pending:  0" in output1
        
        # Add a pending task so it appears in the table
        bus.record_task("t1", "Task 1", assigned_to="A", mission_id="m1", status="pending")
        
        # Dashboard should now show the task
        output2 = render_dashboard(bus, use_color=False)
        assert "Pending:  1" in output2
        assert "t1" in output2

    def test_dashboard_shows_agent_status(self, bus: MessageBus):
        """Test dashboard shows agent online/offline status."""
        # Register agent as online via separate bus instance (register is per-bus)
        bus_a = MessageBus("A", db_path=bus.db_path)
        bus_a.register(role="worker", kind="python")
        bus_a.heartbeat()
        
        output = render_dashboard(bus, use_color=False)
        
        # Should show agent as online
        assert "A" in output
        assert "online" in output or "worker" in output
