"""LIVE FIX ATTEMPT: register MESH BUS in chat.qwen.ai's own local MCP
registry (localStorage LOCAL_MCP_SERVER), disable the dead :8080 SSE
entry, reload the webview, then verify whether the app connects.

Schema cloned from existing entries:
  {id, name, description, type, params, enabled, default,
   connectionStatus, errorMessage, tools?}
"""
import asyncio
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient, cdp_targets  # noqa: E402

PORT = 9227
PYTHON_EXE = str(ROOT / ".venv" / "Scripts" / "python.exe")
DB_PATH = str(ROOT / "data" / "mesh_bus.db")

MESH_ENTRY = {
    "id": str(uuid.uuid4()),
    "name": "MESH BUS",
    "description": "QwenMeshV2 inter-agent message bus (SQLite). "
                   "Use send_message to deliver results to other agents.",
    "type": "stdio",
    "params": {
        "command": PYTHON_EXE,
        "args": ["-m", "qwenmesh.mesh_bus",
                 "--agent-id", "G", "--db", DB_PATH],
        "cwd": str(ROOT),
    },
    "enabled": True,
    "default": False,
    "connectionStatus": "available",
    "errorMessage": "",
    "tools": [],
}


async def main() -> int:
    cdp = CdpClient(PORT, timeout=25.0)
    await cdp.attach_chat()

    raw = await cdp.evaluate("localStorage.getItem('LOCAL_MCP_SERVER')")
    entries = json.loads(raw or "[]")
    print(f"before: {len(entries)} entries: "
          f"{[(e.get('name'), e.get('enabled'), e.get('type')) for e in entries]}")

    # drop any previous MESH BUS attempt, disable dead SSE entry
    entries = [e for e in entries if e.get("name") != "MESH BUS"]
    for e in entries:
        if e.get("type") == "sse" and "8080" in json.dumps(e.get("params", {})):
            e["enabled"] = False
            print(f"disabled dead SSE entry: {e.get('name')!r}")
    entries.append(MESH_ENTRY)

    payload = json.dumps(entries)
    res = await cdp.evaluate(
        f"localStorage.setItem('LOCAL_MCP_SERVER', {json.dumps(payload)}); "
        "localStorage.getItem('LOCAL_MCP_SERVER').length")
    print("localStorage written, new length:", res)

    print("reloading webview ...")
    try:
        await cdp.send("Page.reload", {"ignoreCache": False})
    except Exception as exc:  # noqa: BLE001
        print("reload note:", exc)
    await cdp.close()

    await asyncio.sleep(18.0)

    # re-attach and inspect post-reload state
    cdp2 = CdpClient(PORT, timeout=25.0)
    await cdp2.attach_chat()
    state = await cdp2.evaluate("""
(async () => {
  const out = {};
  try {
    out.ls = JSON.parse(localStorage.getItem('LOCAL_MCP_SERVER') || '[]')
      .map(e => ({name: e.name, type: e.type, enabled: e.enabled,
                  status: e.connectionStatus,
                  err: (e.errorMessage || '').slice(0, 160),
                  tools: (e.tools || []).length}));
  } catch (e) { out.ls_err = String(e); }
  try { out.ipc_config = await window.electronAPI.mcp_client_get_config(); }
  catch (e) { out.ipc_err = String(e); }
  const body = document.body ? document.body.innerText : '';
  const badge = /MCP[\\s\\S]{0,30}?\\d+ tools?/m.exec(body);
  out.badge = badge ? badge[0].replace(/\\s+/g, ' ') : null;
  out.url = location.href;
  return JSON.stringify(out);
})()
""")
    await cdp2.close()
    data = json.loads(state)
    print("\n=== POST-RELOAD LOCAL MCP REGISTRY ===")
    for e in data.get("ls", []):
        print(f"  {e['name']!r} type={e['type']} enabled={e['enabled']} "
              f"status={e['status']} tools={e['tools']} err={e['err']!r}")
    print("\n=== IPC (electron Proxy) CONFIG ===")
    print(json.dumps(data.get("ipc_config"), indent=1)[:1500])
    if data.get("ipc_err"):
        print("ipc_err:", data["ipc_err"])
    print("\nbadge:", data.get("badge"))
    print("url:", data.get("url"))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
