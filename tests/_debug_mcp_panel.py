"""Debug 3: open the composer's MCP panel and dump its content."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

OPEN_MCP_JS = """
(async () => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  // open the + menu first
  const more = [...document.querySelectorAll("button, [role=button]")]
    .find(b => getText(b) === "Select Mode");
  if (more) { more.click(); await new Promise(r => setTimeout(r, 600)); }
  // click the MCP entry (leaf with exact text)
  const leaf = [...document.querySelectorAll("span, div, button, [role=menuitem]")]
    .find(e => e.children.length === 0 && getText(e) === "MCP");
  if (!leaf) return "NO_MCP_ENTRY";
  (leaf.closest("button, [role=menuitem], [role=button]") || leaf).click();
  await new Promise(r => setTimeout(r, 1200));
  const pop = [...document.querySelectorAll(
    "[role=dialog], [role=menu], [data-radix-popper-content-wrapper], [class*=popover], [class*=modal], [class*=panel]")]
    .map(e => (e.innerText || "").trim())
    .filter(t => t.length > 3);
  const btns = [...document.querySelectorAll("button, [role=button]")]
    .map(b => getText(b)).filter(t => t && t.length < 60);
  return JSON.stringify({panels: pop.slice(0, 5), buttons: btns.slice(0, 50)});
})()
"""


async def main() -> int:
    cdp = CdpClient(9227, timeout=30.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(OPEN_MCP_JS)
    await cdp.close()
    try:
        data = json.loads(raw)
        print("BUTTONS:", data["buttons"])
        for i, p in enumerate(data["panels"]):
            print(f"--- panel {i} ---")
            print(p[:2000])
    except (json.JSONDecodeError, TypeError):
        print(raw)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
