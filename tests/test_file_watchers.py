"""Tests for Design Decision #11: File Watchers (event-driven polling).

Verifies that:
1. BusEventWaiter wakes up on DB changes (another agent writes to bus)
2. BusEventWaiter returns False on timeout when no DB changes occur
3. Start/stop lifecycle is clean
4. Integration with real MessageBus works end-to-end
5. Works correctly with the fallback polling path (no watchdog)
"""
import asyncio
import json
import os
import tempfile
import time
from pathlib import Path

import pytest

from qwenmesh.mesh_bus import MessageBus
from qwenmesh.watcher import BusEventWaiter


@pytest.fixture
def temp_db(tmp_path):
    """Create a temporary mesh bus database."""
    return tmp_path / "mesh_bus.db"


@pytest.fixture
def bus_a(temp_db):
    """MessageBus instance for agent A."""
    b = MessageBus("A", db_path=temp_db)
    b.register(role="worker", kind="python")
    return b


@pytest.fixture
def bus_b(temp_db):
    """MessageBus instance for agent B (separate agent, same DB)."""
    b = MessageBus("B", db_path=temp_db)
    b.register(role="worker", kind="python")
    return b


class TestBusEventWaiterBasics:
    """Core functionality of BusEventWaiter."""

    @pytest.mark.asyncio
    async def test_wait_returns_false_on_timeout(self, temp_db):
        """wait() should return False when no DB changes occur."""
        # Ensure the DB file exists so the watcher can stat it
        bus = MessageBus("A", db_path=temp_db)
        bus.register()

        waiter = BusEventWaiter(bus.db_path, poll_interval_ms=100)
        await waiter.start()
        try:
            # Wait with a short timeout — no DB changes, so should return False
            start = time.monotonic()
            result = await waiter.wait(timeout=0.3)
            elapsed = time.monotonic() - start
            assert result is False, "Expected False on timeout"
            assert elapsed >= 0.25, f"Waited too little: {elapsed:.3f}s"
            assert elapsed < 0.5, f"Waited too long: {elapsed:.3f}s"
        finally:
            await waiter.stop()

    @pytest.mark.asyncio
    async def test_wait_returns_true_on_db_change(self, bus_a, bus_b):
        """wait() should return True when another agent writes to the bus."""
        waiter = BusEventWaiter(bus_a.db_path, poll_interval_ms=50)
        await waiter.start()
        try:
            # Schedule a DB write from bus_b after 100ms
            async def write_after_delay():
                await asyncio.sleep(0.1)
                bus_b.send("A", json.dumps({"task": "hello"}),
                           msg_type="task", mission_id="test")

            asyncio.create_task(write_after_delay())

            # Wait for up to 2 seconds — should wake up when bus_b writes
            start = time.monotonic()
            result = await waiter.wait(timeout=2.0)
            elapsed = time.monotonic() - start

            assert result is True, "Expected True on DB change"
            # Should wake up much faster than 2s
            assert elapsed < 1.0, f"Woke up too slowly: {elapsed:.3f}s"
        finally:
            await waiter.stop()

    @pytest.mark.asyncio
    async def test_start_stop_lifecycle(self, temp_db):
        """start() and stop() should be clean and idempotent."""
        bus = MessageBus("A", db_path=temp_db)
        bus.register()

        waiter = BusEventWaiter(bus.db_path, poll_interval_ms=100)
        # Start
        await waiter.start()
        assert waiter._event is not None
        # Stop
        await waiter.stop()
        # Double stop should be safe
        await waiter.stop()

    @pytest.mark.asyncio
    async def test_wait_before_start_falls_back_to_sleep(self, temp_db):
        """wait() before start() should just sleep for the timeout."""
        bus = MessageBus("A", db_path=temp_db)
        bus.register()

        waiter = BusEventWaiter(bus.db_path, poll_interval_ms=100)
        # Don't call start() — wait() should still work (as sleep)
        start = time.monotonic()
        result = await waiter.wait(timeout=0.2)
        elapsed = time.monotonic() - start
        assert result is False
        assert elapsed >= 0.15

    @pytest.mark.asyncio
    async def test_using_watchdog_property(self, temp_db):
        """using_watchdog reflects whether the primary path is active."""
        bus = MessageBus("A", db_path=temp_db)
        bus.register()

        waiter = BusEventWaiter(bus.db_path, poll_interval_ms=100)
        await waiter.start()
        try:
            # Should be a bool
            assert isinstance(waiter.using_watchdog, bool)
        finally:
            await waiter.stop()


class TestBusEventWaiterIntegration:
    """End-to-end integration with MessageBus send/receive."""

    @pytest.mark.asyncio
    async def test_worker_wakes_on_incoming_task(self, bus_a, bus_b):
        """Worker waiter should wake when another agent sends it a task."""
        waiter = BusEventWaiter(bus_a.db_path, poll_interval_ms=50)
        await waiter.start()
        try:
            # Schedule bus_b to send a task to A after 150ms
            async def send_later():
                await asyncio.sleep(0.15)
                bus_b.send("A", json.dumps({"task": "do something"}),
                           msg_type="task", mission_id="integ")

            asyncio.create_task(send_later())

            # Wait for up to 2s
            fired = await waiter.wait(timeout=2.0)
            assert fired is True

            # Now A should have a pending message
            msgs = bus_a.receive(limit=5)
            assert len(msgs) >= 1
            assert msgs[0]["from_agent"] == "B"
            assert msgs[0]["msg_type"] == "task"
            bus_a.ack(msgs[0]["msg_id"])
        finally:
            await waiter.stop()

    @pytest.mark.asyncio
    async def test_multiple_rapid_changes(self, bus_a, bus_b):
        """Waiter should handle multiple rapid DB changes."""
        waiter = BusEventWaiter(bus_a.db_path, poll_interval_ms=50)
        await waiter.start()
        try:
            for i in range(3):
                # Write a message
                async def write(i=i):
                    await asyncio.sleep(0.05)
                    bus_b.send("A", json.dumps({"n": i}),
                               msg_type="chat", mission_id="rapid")

                asyncio.create_task(write())

                # Wait for the change
                fired = await waiter.wait(timeout=2.0)
                assert fired is True

            # All 3 messages should be pending
            msgs = bus_a.receive(limit=10)
            assert len(msgs) == 3
            for m in msgs:
                bus_a.ack(m["msg_id"])
        finally:
            await waiter.stop()


class TestBusEventWaiterEdgeCases:
    """Edge cases and robustness."""

    @pytest.mark.asyncio
    async def test_nonexistent_db_file(self, tmp_path):
        """Waiter should handle a DB file that doesn't exist yet."""
        db_path = tmp_path / "nonexistent.db"
        waiter = BusEventWaiter(db_path, poll_interval_ms=100)
        await waiter.start()
        try:
            # No DB file → stat returns (0,0) → no change → timeout
            result = await waiter.wait(timeout=0.2)
            assert result is False
        finally:
            await waiter.stop()

    @pytest.mark.asyncio
    async def test_wal_file_changes(self, bus_a, bus_b):
        """Waiter should detect WAL file changes (SQLite WAL mode)."""
        # Ensure WAL mode is active (it is by default in mesh_bus.py)
        waiter = BusEventWaiter(bus_a.db_path, poll_interval_ms=50)
        await waiter.start()
        try:
            async def write():
                await asyncio.sleep(0.1)
                bus_b.send("A", json.dumps({"wal": "test"}),
                           msg_type="task", mission_id="wal-test")

            asyncio.create_task(write())
            fired = await waiter.wait(timeout=2.0)
            assert fired is True
            # Clean up
            for m in bus_a.receive(limit=5):
                bus_a.ack(m["msg_id"])
        finally:
            await waiter.stop()

    @pytest.mark.asyncio
    async def test_poll_interval_minimum(self, temp_db):
        """poll_interval_ms below 50ms should be clamped to 50ms."""
        bus = MessageBus("A", db_path=temp_db)
        bus.register()

        waiter = BusEventWaiter(bus.db_path, poll_interval_ms=10)
        assert waiter._poll_ms == 50, f"Expected 50, got {waiter._poll_ms}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
