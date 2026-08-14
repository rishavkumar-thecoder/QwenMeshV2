"""Live probe: does Qwen G actually connect to our stdio MCP servers?

Triggers window.electronAPI.mcp_client_tool_list for MESH BUS and
DESKTOP COMMANDER through the chat webview. Success = Qwen spawned our
Python mesh-bus process over stdio and completed the MCP handshake.
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import GET_CONFIG_JS, CdpClient  # noqa: E402

PORT = 9227


def tool_list_js(server_name: str) -> str:
    return (
        "(async () => { try {"
        " const r = await window.electronAPI.mcp_client_tool_list("
        + json.dumps(server_name) +
        "); const list = Array.isArray(r) ? r : ((r && r.tools) || []);"
        " return JSON.stringify(list.map(t => t.name));"
        " } catch (e) { return 'ERR:' + ((e && e.message) || e); } })()"
    )


async def main() -> int:
    cdp = CdpClient(PORT, timeout=45.0)
    await cdp.attach_chat()
    print("live config:", await cdp.evaluate(GET_CONFIG_JS))
    ok = True
    for name in ("MESH BUS", "DESKTOP COMMANDER"):
        out = await cdp.evaluate(tool_list_js(name))
        print(f"{name} tools:", out)
        if str(out).startswith("ERR"):
            ok = False
    await cdp.close()
    print("\nLIVE MCP BRIDGE:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
