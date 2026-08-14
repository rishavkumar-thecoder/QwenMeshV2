"""Debug 6: click MCP inside the composer '+' menu (battle mode gone)."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qwenmesh.qwen_agent import CdpClient  # noqa: E402

CLICK_MCP_JS = """
(async () => {
  const getText = el =>
    (el.getAttribute("aria-label") || el.innerText || "").trim();
  const mode = [...document.querySelectorAll("button, [role=button]")]
    .find(b => getText(b) === "Select Mode");
  if (!mode) return JSON.stringify({err: "NO_MODE_BTN"});
  mode.click();
  await new Promise(r => setTimeout(r, 800));
  const leaf = [...document.querySelectorAll("span, div, button, [role=menuitem]")]
    .filter(e => e.children.length === 0 && getText(e) === "MCP")
    .pop();
  if (!leaf) return JSON.stringify({err: "NO_MCP_LEAF"});
  const clickable = leaf.closest("button, [role=menuitem], [role=button], li, div[class*=item]") || leaf;
  clickable.click();
  await new Promise(r => setTimeout(r, 2000));
  const panels = [...document.querySelectorAll(
    "[role=dialog], [data-radix-popper-content-wrapper], [class*=modal], [class*=drawer], [class*=popover], [class*=Popover]")]
    .map(e => (e.innerText || "").trim())
    .filter(t => t.length > 3);
  const url = location.href;
  return JSON.stringify({url, panels: panels.slice(0, 6)});
})()
"""


async def main() -> int:
    cdp = CdpClient(9227, timeout=30.0)
    await cdp.attach_chat()
    raw = await cdp.evaluate(CLICK_MCP_JS)
    await cdp.close()
    try:
        data = json.loads(raw)
        if "err" in data:
            print("ERR:", data["err"])
        else:
            print("url:", data["url"])
            for i, p in enumerate(data["panels"]):
                print(f"--- panel {i} ---")
                print(p[:2500])
    except (json.JSONDecodeError, TypeError):
        print(raw)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
