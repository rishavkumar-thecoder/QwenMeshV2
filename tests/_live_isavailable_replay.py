"""Replicate the renderer's own isAvailable() flow via CDP:

  await window.electronAPI.mcp_client_update_config({[name]: {...params, transportType}})
  const {tools} = await window.electronAPI.mcp_client_tool_list(name)

If this spawns our mesh-bus and returns tools, the Electron layer works
and only the renderer's trigger/inclusion path remains.
"""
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
    out.update = await window.electronAPI.mcp_client_update_config(cfg);
  } catch (e) { out.update_err = String(e); }
  await new Promise(r => setTimeout(r, 3000));
  try {
    out.get_config = await window.electronAPI.mcp_client_get_config();
  } catch (e) { out.get_config_err = String(e); }
  try {
    out.tool_list = await window.electronAPI.mcp_client_tool_list("MESH BUS");
  } catch (e) { out.tool_list_err = String(e); }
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
    data = json.loads(raw)
    print(json.dumps(data, indent=1, ensure_ascii=False)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
