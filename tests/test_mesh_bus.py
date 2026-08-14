"""Test mesh_bus: in-process API + full MCP stdio round-trip."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.config import McpServerConfig, PROJECT_ROOT  # noqa: E402
from qwenmesh.mcp_manager import MCPManager  # noqa: E402
from qwenmesh.mesh_bus import MessageBus, selftest  # noqa: E402

TEST_DB = ROOT / "data" / "test_mesh_bus.db"


def test_inprocess() -> None:
    if TEST_DB.exists():
        TEST_DB.unlink()
    assert selftest(TEST_DB) == 0
    print("[PASS] in-process API")


def test_register_safe_upsert() -> None:
    """register() must never clobber stored role/kind when omitted.

    Regression guard: the stdio MCP server (spawned by Qwen Desktop)
    used to call register() with defaults on every app restart,
    overwriting kind=qwen / role=leader set by QwenWorker.start().
    """
    db = ROOT / "data" / "test_register_upsert.db"
    for suffix in ("", "-wal", "-shm"):
        p = ROOT / "data" / (db.name + suffix)
        if p.exists():
            p.unlink()

    # 1. First registration with no args -> defaults worker/python.
    bus = MessageBus("X1", db_path=db)
    bus.register()
    row = bus.list_agents()[0]
    assert (row["role"], row["kind"]) == ("worker", "python")

    # 2. Explicit registration wins (QwenWorker.start() style).
    bus.register(role="leader", kind="qwen")
    row = bus.list_agents()[0]
    assert (row["role"], row["kind"]) == ("leader", "qwen")

    # 3. Bare register() (stdio server restart) must preserve both.
    before = row["last_seen"]
    bus.register()
    row = bus.list_agents()[0]
    assert (row["role"], row["kind"]) == ("leader", "qwen"), \
        "bare register() clobbered stored role/kind"
    assert row["status"] == "online"
    assert row["last_seen"] >= before

    # 4. Partial explicit: kind given, role still preserved.
    bus.register(kind="qwen")
    row = bus.list_agents()[0]
    assert (row["role"], row["kind"]) == ("leader", "qwen")

    # 5. Fresh agent registered stdio-style -> role defaults, kind kept.
    bus2 = MessageBus("X2", db_path=db)
    bus2.register(kind="qwen")
    rows = {a["name"]: a for a in bus2.list_agents()}
    assert (rows["X2"]["role"], rows["X2"]["kind"]) == ("worker", "qwen")
    print("[PASS] register safe upsert")


import pytest


@pytest.mark.asyncio
async def test_mcp_roundtrip() -> None:
    """Spawn two mesh-bus MCP servers (P1, P2) and exchange a message."""
    for f in TEST_DB.glob("test_mcp*"):
        f.unlink()
    db = ROOT / "data" / "test_mcp_bus.db"
    if db.exists():
        db.unlink()

    def bus_cfg(name: str, agent: str) -> McpServerConfig:
        return McpServerConfig(
            name=name,
            command=sys.executable,
            args=["-m", "qwenmesh.mesh_bus",
                  "--agent-id", agent, "--db", str(db)],
            cwd=str(PROJECT_ROOT),
        )

    async with MCPManager() as mgr:
        s1 = await mgr.spawn(bus_cfg("bus_p1", "P1"))
        s2 = await mgr.spawn(bus_cfg("bus_p2", "P2"))
        print(f"[OK] spawned bus_p1 ({len(s1.tools)} tools), "
              f"bus_p2 ({len(s2.tools)} tools)")

        out = await mgr.call_tool(
            "bus_p1", "send_message",
            {"to_agent": "P2", "payload": json.dumps({"task": "hello"}),
             "mission_id": "MCPTEST"})
        assert '"sent"' in out, out
        print("[OK] P1 -> P2 sent:", out)

        inbox = await mgr.call_tool(
            "bus_p2", "receive_messages", {"limit": 5})
        assert "hello" in inbox, inbox
        msgs = json.loads(inbox)
        assert msgs[0]["from_agent"] == "P1"
        print("[OK] P2 received:", inbox[:160])

        ack = await mgr.call_tool(
            "bus_p2", "ack_message", {"msg_id": msgs[0]["msg_id"]})
        assert '"acked": true' in ack, ack

        stats = await mgr.call_tool("bus_p2", "bus_stats", {})
        assert "P2" in stats
        print("[OK] bus_stats:", stats[:160])
    print("[PASS] MCP stdio round-trip")


def cleanup() -> None:
    for name in ("test_mesh_bus.db", "test_mcp_bus.db", "selftest_bus.db",
                 "test_register_upsert.db"):
        for suffix in ("", "-wal", "-shm"):
            p = ROOT / "data" / (name + suffix)
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass


if __name__ == "__main__":
    test_inprocess()
    test_register_safe_upsert()
    asyncio.run(test_mcp_roundtrip())
    cleanup()
    print("\nALL MESH-BUS TESTS PASSED")
