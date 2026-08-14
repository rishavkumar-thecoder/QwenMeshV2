"""Open Settings -> MCP page in the QwenG webview and dump it.

The MCP management page should list LOCAL_MCP_SERVER entries with their
connection state, and opening it may trigger connect attempts.
"""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

PORT = 9227

OPEN_AND_DUMP_JS = """
(async () => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const item = [...document.querySelectorAll(
      "div.setting-side-bar-group-content-item-title, div, span, a")]
    .filter(e => e.children.length === 0 && getText(e) === "MCP" &&
                 e.getClientRects().length > 0)
    .pop();
  if (!item) return JSON.stringify({err: "NO_MCP_SIDEBAR_ITEM"});
  (item.closest("a, [role=button], button, div[class*=item]") || item).click();
  await new Promise(r => setTimeout(r, 4500));
  const body = document.body ? document.body.innerText : "";
  // registry state after opening the page
  let ls = [];
  try {
    ls = JSON.parse(localStorage.getItem("LOCAL_MCP_SERVER") || "[]")
      .map(e => ({name: e.name, type: e.type, enabled: e.enabled,
                  status: e.connectionStatus,
                  err: (e.errorMessage || "").slice(0, 160),
                  tools: (e.tools || []).length}));
  } catch (e) {}
  let ipc = null;
  try { ipc = await window.electronAPI.mcp_client_get_config(); }
  catch (e) { ipc = "ERR " + String(e); }
  return JSON.stringify({url: location.href, ls, ipc,
                         body: body.slice(0, 2500)});
})()
"""


async def main() -> int:
    cdp = CdpClient(PORT, timeout=35.0)
    await cdp.attach_chat()
    # ensure we are on settings first
    if "settings" not in (await cdp.evaluate("location.href")):
        await cdp.send("Page.navigate",
                       {"url": "https://chat.qwen.ai/settings/general"})
        await asyncio.sleep(4.0)
    raw = await cdp.evaluate(OPEN_AND_DUMP_JS)
    await cdp.close()
    data = json.loads(raw)
    if "err" in data:
        print("ERR:", data["err"])
        return 1
    print("url:", data["url"])
    print("\n=== LOCAL MCP REGISTRY (after opening MCP page) ===")
    for e in data["ls"]:
        print(f"  {e['name']!r} type={e['type']} enabled={e['enabled']} "
              f"status={e['status']} tools={e['tools']} err={e['err']!r}")
    print("\n=== IPC CONFIG ===")
    print(json.dumps(data["ipc"], indent=1)[:1200])
    print("\n=== PAGE BODY ===")
    print(data["body"])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
