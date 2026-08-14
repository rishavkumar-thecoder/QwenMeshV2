"""Dump the FULL Settings->MCP page, locate the MESH BUS row in 'My MCP',
and click its toggle to trigger a real connection attempt."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

PORT = 9227

DUMP_FULL_JS = """
(() => {
  const body = document.body ? document.body.innerText : "";
  return JSON.stringify({url: location.href, body});
})()
"""

TOGGLE_JS = """
(async () => {
  // find a container that mentions MESH BUS
  const all = [...document.querySelectorAll("*")];
  const rows = all.filter(el =>
    /MESH BUS/.test(el.innerText || "") &&
    (el.innerText || "").length < 400 &&
    el.getClientRects().length > 0);
  if (!rows.length) return JSON.stringify({err: "NO_MESH_ROW"});
  // smallest container
  rows.sort((a, b) => (a.innerText || "").length - (b.innerText || "").length);
  const row = rows[0];
  // walk up a bit to catch the toggle sibling
  let scope = row;
  for (let i = 0; i < 3 && scope.parentElement; i++) {
    if (scope.querySelector("button, [role=switch], input")) break;
    scope = scope.parentElement;
  }
  const cands = [...scope.querySelectorAll(
    "button, [role=switch], input[type=checkbox], div[class*=switch], span[class*=switch]")];
  const info = cands.map(c => ({
    tag: c.tagName, role: c.getAttribute("role"),
    cls: String(c.className).slice(0, 80),
    aria: c.getAttribute("aria-checked"),
    text: (c.innerText || "").slice(0, 40)}));
  const target = cands.find(c => c.getAttribute("role") === "switch") ||
                 cands.find(c => c.tagName === "BUTTON") || cands[0];
  if (!target) return JSON.stringify({err: "NO_TOGGLE", info,
                                      rowHtml: row.outerHTML.slice(0, 900)});
  target.click();
  await new Promise(r => setTimeout(r, 8000));
  let ls = [];
  try {
    ls = JSON.parse(localStorage.getItem("LOCAL_MCP_SERVER") || "[]")
      .map(e => ({name: e.name, enabled: e.enabled,
                  status: e.connectionStatus,
                  err: (e.errorMessage || "").slice(0, 200),
                  tools: (e.tools || []).length}));
  } catch (e) {}
  let ipc = null;
  try { ipc = await window.electronAPI.mcp_client_get_config(); }
  catch (e) { ipc = "ERR " + String(e); }
  const body = document.body ? document.body.innerText : "";
  const meshIdx = body.indexOf("MESH BUS");
  return JSON.stringify({clicked: true, info, ls, ipc,
                         mesh_section: meshIdx >= 0
                           ? body.slice(Math.max(0, meshIdx - 200), meshIdx + 700)
                           : body.slice(0, 1200)});
})()
"""


async def main() -> int:
    cdp = CdpClient(PORT, timeout=40.0)
    await cdp.attach_chat()
    if "settings/mcp" not in (await cdp.evaluate("location.href")):
        await cdp.send("Page.navigate",
                       {"url": "https://chat.qwen.ai/settings/mcp"})
        await asyncio.sleep(4.0)
    raw = await cdp.evaluate(DUMP_FULL_JS)
    data = json.loads(raw)
    print("=== FULL MCP PAGE TEXT ===")
    print(data["body"][:4000])
    print("\n=== TOGGLE ATTEMPT ===")
    raw2 = await cdp.evaluate(TOGGLE_JS)
    await cdp.close()
    d2 = json.loads(raw2)
    print(json.dumps(d2, indent=1, ensure_ascii=False)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
