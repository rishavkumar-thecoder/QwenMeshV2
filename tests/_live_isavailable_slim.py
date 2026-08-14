"""Slim re-run of isAvailable replay: only print tool names + config keys."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

PORT = 9227
PYTHON_EXE = str(ROOT / ".venv" / "Scripts" / "python.exe")
DB_PATH = str(ROOT / "data" / "mesh_bus.db")

JS = """
(async () => {
  const cfg = %s;
  const out = {};
  try {
    await window.electronAPI.mcp_client_update_config(cfg);
    out.pushed = true;
  } catch (e) { out.push_err = String(e); }
  await new Promise(r => setTimeout(r, 2500));
  try {
    const c = await window.electronAPI.mcp_client_get_config();
    out.config_servers = Object.keys(c || {});
  } catch (e) { out.config_err = String(e); }
  try {
    const t = await window.electronAPI.mcp_client_tool_list("MESH BUS");
    const tools = Array.isArray(t) ? t : (t && t.tools) || [];
    out.tool_names = tools.map(x => x.name || String(x));
    out.tool_count = tools.length;
  } catch (e) { out.tool_err = String(e); }
  return JSON.stringify(out);
})()
""" % json.dumps({
    "MESH BUS": {
        "name": "MESH BUS",
        "command": PYTHON_EXE,
        "args": ["-m", "qwenmesh.mesh_bus",
                 "--agent-id", "G", "--db", DB_PATH],
        "cwd": str(ROOT),
        "transportType": "stdio",
    }
})


async def main() -> int:
    cdp = CdpClient(PORT, timeout=45.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(JS)
    await cdp.close()
    print(json.dumps(json.loads(raw), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
