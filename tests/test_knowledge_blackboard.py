"""Tests for Design Decision #12: Shared Knowledge Blackboard.

Verifies that:
1. MessageBus knowledge API works (post, get, list, delete, summary)
2. Upsert semantics (same key overwrites)
3. Owner-only delete (source protection)
4. Pattern and tag filtering
5. MCP tools are callable via build_mcp_server
"""
import json
import tempfile
from pathlib import Path

import pytest

from qwenmesh.mesh_bus import MessageBus, build_mcp_server


@pytest.fixture
def db_path():
    """Create a temporary database for each test."""
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp) / "test_mesh.db"


@pytest.fixture
def bus_a(db_path):
    return MessageBus("A", db_path=db_path)


@pytest.fixture
def bus_b(db_path):
    return MessageBus("B", db_path=db_path)


@pytest.fixture
def bus_leader(db_path):
    return MessageBus("LEADER", db_path=db_path)


class TestKnowledgeAPI:
    """Test MessageBus knowledge methods directly."""

    def test_post_and_get(self, bus_a):
        """Post an entry and retrieve it by key."""
        ok = bus_a.post_knowledge("auth_strategy", "JWT (HS256)", tags="auth,api")
        assert ok is True

        entry = bus_a.get_knowledge("auth_strategy")
        assert entry is not None
        assert entry["key"] == "auth_strategy"
        assert entry["value"] == "JWT (HS256)"
        assert entry["source"] == "A"
        assert entry["tags"] == "auth,api"
        assert entry["updated_at"]  # Should have a timestamp

    def test_get_nonexistent_key(self, bus_a):
        """Get a key that doesn't exist returns None."""
        entry = bus_a.get_knowledge("nonexistent")
        assert entry is None

    def test_upsert_semantics(self, bus_a):
        """Posting the same key twice should update the value."""
        bus_a.post_knowledge("auth_strategy", "JWT (HS256)")
        bus_a.post_knowledge("auth_strategy", "OAuth2 Bearer")

        entry = bus_a.get_knowledge("auth_strategy")
        assert entry["value"] == "OAuth2 Bearer"

        # Should still be only one entry
        entries = bus_a.list_knowledge()
        assert len(entries) == 1

    def test_list_all_entries(self, bus_a):
        """List all knowledge entries."""
        bus_a.post_knowledge("key1", "value1")
        bus_a.post_knowledge("key2", "value2")
        bus_a.post_knowledge("key3", "value3")

        entries = bus_a.list_knowledge()
        assert len(entries) == 3
        keys = {e["key"] for e in entries}
        assert keys == {"key1", "key2", "key3"}

    def test_list_with_pattern_filter(self, bus_a):
        """List entries filtered by key pattern (SQL LIKE)."""
        bus_a.post_knowledge("auth_strategy", "JWT")
        bus_a.post_knowledge("auth_endpoint", "/login")
        bus_a.post_knowledge("db_schema", "User table")

        # Pattern matching
        auth_entries = bus_a.list_knowledge(pattern="%auth%")
        assert len(auth_entries) == 2
        assert all("auth" in e["key"] for e in auth_entries)

    def test_list_with_tag_filter(self, bus_a):
        """List entries filtered by tag substring."""
        bus_a.post_knowledge("auth_strategy", "JWT", tags="auth,security")
        bus_a.post_knowledge("auth_endpoint", "/login", tags="auth,api")
        bus_a.post_knowledge("db_schema", "User table", tags="database")

        # Tag filtering
        auth_entries = bus_a.list_knowledge(tags="auth")
        assert len(auth_entries) == 2

        api_entries = bus_a.list_knowledge(tags="api")
        assert len(api_entries) == 1
        assert api_entries[0]["key"] == "auth_endpoint"

    def test_list_with_limit(self, bus_a):
        """List entries with a limit."""
        for i in range(10):
            bus_a.post_knowledge(f"key_{i}", f"value_{i}")

        entries = bus_a.list_knowledge(limit=5)
        assert len(entries) == 5

    def test_delete_by_owner(self, bus_a):
        """Owner can delete their own entries."""
        bus_a.post_knowledge("my_key", "my_value")
        ok = bus_a.delete_knowledge("my_key")
        assert ok is True

        entry = bus_a.get_knowledge("my_key")
        assert entry is None

    def test_delete_nonowner_fails(self, bus_a, bus_b):
        """Non-owner cannot delete entries without force."""
        bus_a.post_knowledge("a_key", "a_value")

        # Bus B tries to delete Bus A's entry
        ok = bus_b.delete_knowledge("a_key")
        assert ok is False

        # Entry should still exist
        entry = bus_a.get_knowledge("a_key")
        assert entry is not None
        assert entry["source"] == "A"

    def test_delete_with_force(self, bus_a, bus_leader):
        """Leader can force-delete any entry."""
        bus_a.post_knowledge("a_key", "a_value")

        # Leader force-deletes
        ok = bus_leader.delete_knowledge("a_key", force=True)
        assert ok is True

        entry = bus_a.get_knowledge("a_key")
        assert entry is None

    def test_delete_nonexistent(self, bus_a):
        """Delete a key that doesn't exist returns False."""
        ok = bus_a.delete_knowledge("nonexistent")
        assert ok is False

    def test_knowledge_summary_empty(self, bus_a):
        """Summary of empty blackboard returns empty string."""
        summary = bus_a.knowledge_summary()
        assert summary == ""

    def test_knowledge_summary_format(self, bus_a):
        """Summary should be formatted for prompt injection."""
        bus_a.post_knowledge("auth_strategy", "JWT (HS256)", tags="auth")
        bus_a.post_knowledge("db_schema", "User(id, name, email)")

        summary = bus_a.knowledge_summary()
        assert "=== SHARED KNOWLEDGE ===" in summary
        assert "auth_strategy" in summary
        assert "JWT (HS256)" in summary
        assert "db_schema" in summary
        assert "[source: A]" in summary
        assert "[tags: auth]" in summary

    def test_knowledge_summary_with_max_entries(self, bus_a):
        """Summary respects max_entries limit."""
        for i in range(10):
            bus_a.post_knowledge(f"key_{i}", f"value_{i}")

        summary = bus_a.knowledge_summary(max_entries=3)
        # Should contain only 3 entries
        assert summary.count("\n- ") == 3

    def test_knowledge_summary_with_max_chars(self, bus_a):
        """Summary respects max_chars limit."""
        bus_a.post_knowledge("big_value", "x" * 3000)

        summary = bus_a.knowledge_summary(max_chars=500)
        assert len(summary) <= 500
        assert "... (truncated)" in summary

    def test_post_empty_key_fails(self, bus_a):
        """Posting with an empty key should fail."""
        ok = bus_a.post_knowledge("", "value")
        assert ok is False

    def test_cross_agent_visibility(self, bus_a, bus_b):
        """Entries posted by one agent are visible to others."""
        bus_a.post_knowledge("shared_key", "shared_value")

        entry = bus_b.get_knowledge("shared_key")
        assert entry is not None
        assert entry["source"] == "A"
        assert entry["value"] == "shared_value"


class TestKnowledgeMCPTools:
    """Test that knowledge MCP tools are callable via build_mcp_server."""

    def test_mcp_tools_registered(self, bus_a):
        """Knowledge tools should be registered in the MCP server."""
        server = build_mcp_server(bus_a)
        # Get the list of registered tools
        tools = [t.name for t in server._tool_manager.list_tools()]
        assert "post_knowledge" in tools
        assert "read_knowledge" in tools
        assert "list_knowledge" in tools
        assert "delete_knowledge" in tools
        assert "knowledge_summary" in tools

    def test_mcp_post_and_read(self, bus_a):
        """Test post_knowledge and read_knowledge MCP tools."""
        server = build_mcp_server(bus_a)

        # Post via MCP
        post_tool = server._tool_manager.get_tool("post_knowledge")
        result = post_tool.fn(key="test_key", value="test_value", tags="test")
        data = json.loads(result)
        assert data["ok"] is True
        assert data["key"] == "test_key"

        # Read via MCP
        read_tool = server._tool_manager.get_tool("read_knowledge")
        result = read_tool.fn(key="test_key")
        entry = json.loads(result)
        assert entry["value"] == "test_value"

    def test_mcp_list_knowledge(self, bus_a):
        """Test list_knowledge MCP tool."""
        bus_a.post_knowledge("k1", "v1")
        bus_a.post_knowledge("k2", "v2")

        server = build_mcp_server(bus_a)
        list_tool = server._tool_manager.get_tool("list_knowledge")
        result = list_tool.fn(pattern="", tags="", limit=100)
        entries = json.loads(result)
        assert len(entries) == 2

    def test_mcp_knowledge_summary(self, bus_a):
        """Test knowledge_summary MCP tool."""
        bus_a.post_knowledge("k1", "v1")

        server = build_mcp_server(bus_a)
        summary_tool = server._tool_manager.get_tool("knowledge_summary")
        result = summary_tool.fn(max_entries=20, max_chars=2000)
        data = json.loads(result)
        assert data["count"] == 1
        assert "=== SHARED KNOWLEDGE ===" in data["summary"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
