"""Offline tests for qwen_agent.py (no Qwen launch required)."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh import qwen_agent as qa  # noqa: E402
from qwenmesh.mesh_bus import MessageBus  # noqa: E402

NODE = shutil.which("node")


def test_registry() -> None:
    agents = qa.load_agents()
    assert "G" in agents, agents.keys()
    g = agents["G"]
    assert g.port == 9227
    assert g.exe.is_file(), f"QwenG exe missing: {g.exe}"
    assert g.profile.is_dir(), f"QwenG profile missing: {g.profile}"
    print(f"[OK] registry: {sorted(agents)} | G exe ok")


def test_mcp_config() -> None:
    cfg = qa.build_mcp_config("G")
    assert qa.MESH_BUS_NAME in cfg and qa.DC_NAME in cfg
    bus = cfg[qa.MESH_BUS_NAME]
    assert bus["transportType"] == "stdio"
    assert Path(bus["command"]).is_file(), bus["command"]
    assert "--agent-id" in bus["args"] and "G" in bus["args"]
    dc = cfg[qa.DC_NAME]
    assert Path(dc["command"]).is_file(), dc["command"]
    print("[OK] mcp config:",
          {k: v["command"] for k, v in cfg.items()})

def test_inject_config() -> None:
    """Merge/backup/stale-removal against a disposable profile copy."""
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp)
        old = {
            "mcp_config": {
                "DESKTOP COMMANDER ": {
                    "name": "DESKTOP COMMANDER ",
                    "url": "http://127.0.0.1:8080/sse",
                    "transportType": "sse"},
            },
            "app_language": "en",
        }
        settings = profile / "settings.json"
        settings.write_text(json.dumps(old), encoding="utf-8")
        spec = qa.QwenAgentSpec(name="T", port=9999,
                                exe=Path(tmp) / "fake.exe",
                                profile=profile)
        # dry run: nothing written
        res = qa.inject_mcp_config_file(spec, apply=False)
        assert not res["applied"]
        assert json.loads(settings.read_text()) == old
        # apply: merged, backed up, stale SSE removed, language kept
        res = qa.inject_mcp_config_file(spec, apply=True)
        assert res["applied"]
        written = json.loads(settings.read_text())
        assert written["app_language"] == "en"
        assert "DESKTOP COMMANDER " not in written["mcp_config"]
        assert qa.MESH_BUS_NAME in written["mcp_config"]
        assert qa.DC_NAME in written["mcp_config"]
        assert (profile / qa.SETTINGS_BACKUP).is_file()
        print("[OK] inject-config: merge + backup + stale removal")

def test_js_syntax() -> None:
    """Compile every JS snippet with Node's vm to catch escaping bugs."""
    assert NODE, "node.exe not found"
    snippets = {
        "FOCUS_JS": qa.FOCUS_JS,
        "CLEAR_JS": qa.CLEAR_JS,
        "SEND_JS": qa.SEND_JS,
        "APPROVE_JS": qa.APPROVE_JS,
        "GET_CONFIG_JS": qa.GET_CONFIG_JS,
        "fallback_insert_js": qa.fallback_insert_js("hello \"world\""),
        "push_config_js": qa.push_config_js(
            qa.build_mcp_config("G")),
        "ensure_bridge_js": qa.ensure_bridge_js(
            {qa.MESH_BUS_NAME: qa.mesh_bus_entry("G")},
            qa.MESH_BUS_NAME),
    }
    for name, src in snippets.items():
        code = ("const vm=require('vm');"
                "new vm.Script(" + json.dumps(src) + ");"
                "console.log('OK')")
        out = subprocess.run([NODE, "-e", code], capture_output=True,
                             text=True, timeout=20)
        assert out.returncode == 0, \
            f"{name} failed to compile:\n{out.stderr}"
    print(f"[OK] all {len(snippets)} JS snippets compile")


def test_task_prompt() -> None:
    task = {"task_id": "t9", "mission_id": "M1", "report_to": "CTRL",
            "prompt": "Write one haiku about SQLite."}
    text = qa.build_task_prompt(task, "G")
    for needle in ("t9", "M1", "CTRL", "send_message", qa.MESH_BUS_NAME,
                   "haiku"):
        assert needle in text, needle
    print("[OK] task prompt contains ids + reporting instructions")


def test_nack() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "bus.db"
        a, b = MessageBus("A", db), MessageBus("B", db)
        mid = a.send("B", "ping")
        got = b.receive()
        assert got and got[0]["msg_id"] == mid
        assert b.nack(mid)
        again = b.receive()
        assert again and again[0]["msg_id"] == mid
        assert b.ack(mid)
        assert not b.nack(mid)  # acked -> nack must not resurrect
    print("[OK] nack re-queues delivered messages")

def test_cdp_dead_port() -> None:
    """cdp_targets must raise CdpError, not hang, on a dead port."""
    import asyncio

    async def go():
        try:
            await qa.cdp_targets(59999, timeout=2.0)
            return False
        except qa.CdpError:
            return True
    assert asyncio.run(go())
    print("[OK] dead CDP port raises CdpError")


if __name__ == "__main__":
    test_registry()
    test_mcp_config()
    test_inject_config()
    test_js_syntax()
    test_task_prompt()
    test_nack()
    test_cdp_dead_port()
    print("\nALL OFFLINE QWEN-AGENT TESTS PASSED")
