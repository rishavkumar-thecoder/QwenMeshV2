"""Backfill the MESH BUS entry in localStorage with the real tool
schemas from the (now connected) proxy, then return to the test chat
and check the composer badge.

The renderer builds the model's tool list from LOCAL_MCP_SERVER.tools,
so the entry must carry the schemas for the model to see them.
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

PORT = 9227
CHAT_URL = "https://chat.qwen.ai/c/f858f5e7-f3e2-4e06-9dda-dc1fe6152986"
PYTHON_EXE = str(ROOT / ".venv" / "Scripts" / "python.exe")
DB_PATH = str(ROOT / "data" / "mesh_bus.db")

BACKFILL_JS = """
(async () => {
  const cfg = %s;
  const out = {};
  try {
    await window.electronAPI.mcp_client_update_config(cfg);
  } catch (e) { out.push_err = String(e); }
  await new Promise(r => setTimeout(r, 2500));
  let tools = [];
  try {
    const t = await window.electronAPI.mcp_client_tool_list("MESH BUS");
    tools = Array.isArray(t) ? t : (t && t.tools) || [];
  } catch (e) { out.tool_err = String(e); }
  out.tool_count = tools.length;
  // write schemas into the localStorage registry entry
  try {
    const KEY = "LOCAL_MCP_SERVER";
    const entries = JSON.parse(localStorage.getItem(KEY) || "[]");
    const me = entries.find(e => e.name === "MESH BUS");
    if (!me) { out.ls_err = "MESH BUS entry not found"; }
    else {
      me.tools = tools;
      me.enabled = true;
      me.connectionStatus = "available";
      me.errorMessage = "";
      localStorage.setItem(KEY, JSON.stringify(entries));
      out.ls_written = true;
      out.tool_names = tools.map(t => t.name);
    }
  } catch (e) { out.ls_err = String(e); }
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

BADGE_JS = """
(async () => {
  await new Promise(r => setTimeout(r, 5000));
  const body = document.body ? document.body.innerText : "";
  const badge = /MCP[\\s\\S]{0,30}?\\d+ tools?/m.exec(body);
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const btns = [...document.querySelectorAll("button, [role=button]")]
    .map(b => getText(b)).filter(Boolean);
  return JSON.stringify({url: location.href,
                         badge: badge ? badge[0].replace(/\\s+/g, " ") : null,
                         btns: [...new Set(btns)].slice(0, 40),
                         tail: body.slice(-500)});
})()
"""


async def main() -> int:
    cdp = CdpClient(PORT, timeout=45.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(BACKFILL_JS)
    print("=== BACKFILL ===")
    print(json.dumps(json.loads(raw), indent=1))
    await cdp.send("Page.navigate", {"url": CHAT_URL})
    state = await cdp.evaluate(BADGE_JS)
    await cdp.close()
    d = json.loads(state)
    print("\n=== CHAT STATE ===")
    print("url:", d["url"])
    print("badge:", d["badge"])
    print("buttons:", d["btns"])
    print("tail:", d["tail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
