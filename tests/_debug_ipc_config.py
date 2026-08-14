"""Probe v4: ask the running app (via its own preload IPC) what MCP
config + tools it currently holds. Read-only.

Uses window.electronAPI.mcp_client_get_config / mcp_client_tool_list.
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

PORT = 9227

PROBE_JS = """
(async () => {
  const api = window.electronAPI;
  if (!api) return JSON.stringify({err: "no electronAPI"});
  const out = {};
  try {
    out.config = await api.mcp_client_get_config();
  } catch (e) { out.config_err = String(e); }
  // derive server names from config (shape may vary)
  let names = [];
  const cfg = out.config;
  if (cfg && typeof cfg === "object") {
    if (cfg.mcpServers) names = Object.keys(cfg.mcpServers);
    else if (cfg.servers) names = Object.keys(cfg.servers);
    else names = Object.keys(cfg).filter(k =>
      typeof cfg[k] === "object" && cfg[k] !== null);
  }
  out.server_names = names;
  out.tools = {};
  for (const n of names) {
    try {
      const t = await api.mcp_client_tool_list(n);
      const arr = Array.isArray(t) ? t : (t && t.tools) || [];
      out.tools[n] = arr.map(x => x.name || String(x)).slice(0, 40);
      out.tools[n + "__count"] = arr.length;
    } catch (e) { out.tools[n] = "ERR: " + String(e); }
  }
  return JSON.stringify(out);
})()
"""


async def main() -> int:
    cdp = CdpClient(PORT, timeout=30.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(PROBE_JS)
    await cdp.close()
    data = json.loads(raw)
    print(json.dumps(data, indent=1, ensure_ascii=False)[:6000])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
