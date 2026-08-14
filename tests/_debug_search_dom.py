"""Debug 10: search DOM for our MCP server names / settings page."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

SEARCH_JS = """
(() => {
  const body = document.body ? document.body.innerText : "";
  const hits = {};
  ["MESH BUS", "DESKTOP COMMANDER", "mesh_bus", "desktop-commander",
   "Connectors", "Add server", "Allow", "settings"].forEach(k => {
    hits[k] = body.includes(k);
  });
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const btns = [...document.querySelectorAll("button, [role=button], a")]
    .map(b => getText(b)).filter(t => t && t.length < 70);
  return JSON.stringify({url: location.href, hits,
                         buttons: [...new Set(btns)].slice(0, 60),
                         body_head: body.slice(0, 1200)});
})()
"""


async def main() -> int:
    cdp = CdpClient(9227, timeout=25.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(SEARCH_JS)
    await cdp.close()
    data = json.loads(raw)
    print("url:", data["url"])
    print("hits:", data["hits"])
    print("buttons:", data["buttons"])
    print("--- body head ---")
    print(data["body_head"])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
